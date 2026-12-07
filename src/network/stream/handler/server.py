#  Perpetua - open-source and cross-platform KVM software.
#  Copyright (c) 2026 Federico Izzi.
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program.  If not, see <https://www.gnu.org/licenses/>.
#

from typing import Any, NamedTuple, Optional

from network.data import MissingTransportError
from network.data.exchange import MessageExchange, MessageExchangeConfig
from model.client import ClientsManager

from event.bus import EventBus
from event import (
    BusEventType,
    ActiveScreenChangedEvent,
    ClientDisconnectedEvent,
    ClientConnectedEvent,
    ClientStreamReconnectedEvent,
)

from utils.metrics import MetricsCollector

from . import _ServerStreamHandler


class UnidirectionalStreamHandler(_ServerStreamHandler):
    """
    A custom async stream handler for managing connection streams. (Unidirectional: Server -> Client)
    Fully async with optimized performance.
    """

    async def _on_streams_reconnected(
        self, data: Optional[ClientStreamReconnectedEvent]
    ):
        """
        Async event handler for when a client stream reconnects.
        """
        if data is None:
            return

        # Check if the reconnected stream type matches this handler's stream type
        if self.stream_type not in data.streams:
            return

        self._logger.debug("Stream reconnected", stream_type=self.stream_type)

        client_uid = data.client_uid
        if self._active_client is not None and self._active_client.uid == client_uid:
            try:
                if not await self._configure_stream_transport_for_client(
                    client=self._active_client,
                    stream_type=self.stream_type,
                    msg_exchange=self.msg_exchange,
                ):
                    # If send only, we disable the active client if no valid transport
                    if self._sender:
                        self._active_client = None
                        self._notify_send_not_ready()
                else:
                    self._notify_send_ready()
            finally:
                self._clear_buffer()

    async def _on_client_disconnected(self, data: Optional[ClientDisconnectedEvent]):
        """
        Async event handler for when a client becomes inactive.
        """
        if data is None:
            return

        client_uid = data.client_uid
        if self._active_client is not None and self._active_client.uid == client_uid:
            try:
                self._active_client = None
                self._notify_send_not_ready()
                await self.msg_exchange.set_transport(
                    send_callback=None, receive_callback=None, tr_id=client_uid
                )
            finally:
                self._clear_buffer()

    async def _on_active_screen_changed(self, data: Optional[ActiveScreenChangedEvent]):
        # data.active_screen carries the active client's UID, or None for server.
        if data is None:
            return

        try:
            active_uid = data.active_screen

            # Find corresponding client by UID
            c = self.clients.get_client(uid=active_uid)

            # Set message exchange active client
            if c is not None:
                self._clear_buffer()
                if not await self._configure_stream_transport_for_client(
                    client=c,
                    stream_type=self.stream_type,
                    msg_exchange=self.msg_exchange,
                ):
                    # If send only, we disable the active client if no valid transport
                    if self._sender:
                        self._active_client = None
                        self._notify_send_not_ready()
                else:
                    # Set active client only after successful transport configuration
                    self._active_client = c
                    self._notify_send_ready()
        finally:
            self._clear_buffer()

    def _send_clause(self) -> bool:
        return self._active_client is not None and self._active_client.is_connected


class _PerClientStreamHandler(_ServerStreamHandler):
    """
    Server handler with one transport per connected client, so it receives
    from every client at once. Subclasses decide whom to send to.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Uids of the clients whose transport is configured.
        self._attached: set[str] = set()

    def _build_exchange(
        self, metrics_collector: Optional[MetricsCollector]
    ) -> MessageExchange:
        return MessageExchange(
            conf=MessageExchangeConfig(auto_dispatch=True, multicast=True),
            id=self.handler_id,
            metrics_collector=metrics_collector,
        )

    def _bus_subscribe(self):
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_CONNECTED, callback=self._on_client_connected
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_DISCONNECTED,
            callback=self._on_client_disconnected,
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_STREAM_RECONNECTED,
            callback=self._on_streams_reconnected,
        )

    async def _attach(self, client_uid: str) -> bool:
        """Point the client's transport at its current stream."""
        client = self.clients.get_client(uid=client_uid)
        conn = client.get_connection() if client is not None else None
        stream = conn.get_stream(self.stream_type) if conn is not None else None
        if stream is None:
            return False
        await self.msg_exchange.set_transport(
            send_callback=stream.get_writer_call(),
            receive_callback=stream.get_reader_call(),
            tr_id=client_uid,
        )
        self._attached.add(client_uid)
        # Release the sender only now: earlier, a queued message would find
        # no transport and be lost.
        self._notify_send_ready()
        return True

    async def _on_client_connected(self, data: Optional[ClientConnectedEvent]):
        if data is not None:
            await self._attach(data.client_uid)

    async def _on_streams_reconnected(
        self, data: Optional[ClientStreamReconnectedEvent]
    ):
        if data is None or self.stream_type not in data.streams:
            return
        self._logger.debug("Stream reconnected", stream_type=self.stream_type)
        await self._attach(data.client_uid)

    async def _on_client_disconnected(self, data: Optional[ClientDisconnectedEvent]):
        if data is None:
            return
        self._attached.discard(data.client_uid)
        await self.msg_exchange.set_transport(
            send_callback=None, receive_callback=None, tr_id=data.client_uid
        )

    async def start(self) -> bool:
        started = await super().start()
        # Readers come and go with the clients; an idle exchange costs nothing.
        await self.msg_exchange.start()
        return started


class BidirectionalStreamHandler(_PerClientStreamHandler):
    """
    Server <-> Client stream: hears every connected client, talks to the
    active one. Back on the server it keeps talking to the last active
    client (FORCE_SCREEN_CHANGE goes out right after that switch).
    """

    def __init__(
        self,
        stream_type: int,
        clients: ClientsManager,
        event_bus: EventBus,
        handler_id: Optional[str] = None,
        source: str = "server",
        metrics_collector: Optional[MetricsCollector] = None,
        buffer_size: int = 1000,
        do_cleanup: bool = True,
    ):
        """
        Args:
            stream_type: (int): Represents the type of the stream being managed.
            clients: (ClientsManager): Instance managing client connections and their state.
            event_bus: (EventBus): Centralized event bus for subscribing and broadcasting events.
            handler_id: (Optional[str]): Unique identifier for the handler; defaults to a derived
                value based on class name and stream type if not provided.
            source: (str): Identifier indicating the origin of the handler, defaulting to "server".
            metrics_collector: (Optional[MetricsCollector]): Optional metrics collector.
            buffer_size: (int): Size of the internal buffer for managing outgoing messages.
            do_cleanup: (bool): Flag indicating whether to perform cleanup operations on state changes.
        """
        super().__init__(
            stream_type=stream_type,
            clients=clients,
            event_bus=event_bus,
            handler_id=handler_id,
            source=source,
            sender=True,
            metrics_collector=metrics_collector,
            buffer_size=buffer_size,
        )

        self._do_cleanup = do_cleanup

    def _clear_buffer(self):
        if self._do_cleanup:
            super()._clear_buffer()

    def _bus_subscribe(self):
        super()._bus_subscribe()
        self.event_bus.subscribe(
            event_type=BusEventType.ACTIVE_SCREEN_CHANGED,
            callback=self._on_active_screen_changed,
        )

    async def _on_client_disconnected(self, data: Optional[ClientDisconnectedEvent]):
        await super()._on_client_disconnected(data)
        if data is not None and data.client_uid == self.active_client_uid:
            self._active_client = None
            self._notify_send_not_ready()

    async def _on_active_screen_changed(self, data: Optional[ActiveScreenChangedEvent]):
        # data.active_screen carries the active client's UID, or None for server.
        if data is None:
            return
        self._clear_buffer()
        client = self.clients.get_client(uid=data.active_screen)
        if client is None:
            return  # back to the server: the last client stays the peer
        self._active_client = client
        self._notify_send_ready()

    def _send_clause(self) -> bool:
        return self.active_client_uid in self._attached


class _Outgoing(NamedTuple):
    data: Any
    exclude: Optional[str] = None  # the client it came from


class MulticastStreamHandler(_PerClientStreamHandler):
    """
    Broadcasts to every connected client (not only the active one) and
    receives from any of them. It is a hub: what a client sends also goes
    out to the other clients.
    """

    def __init__(
        self,
        stream_type: int,
        clients: ClientsManager,
        event_bus: EventBus,
        handler_id: Optional[str] = None,
        source: str = "server",
        metrics_collector: Optional[MetricsCollector] = None,
        buffer_size: int = 1000,
    ):
        """
        Args:
            stream_type (int): The type of stream being used.
            clients (ClientsManager): Manager for handling clients in the
                system.
            event_bus (EventBus): EventBus instance for subscribing to and
                publishing events.
            handler_id (Optional[str]): Optional ID for the handler. If not
                provided, an ID is generated using the handler class name and
                stream type.
            source (str): Identifier specifying the source of the stream,
                defaults to "server".
        """
        super().__init__(
            stream_type=stream_type,
            clients=clients,
            event_bus=event_bus,
            handler_id=handler_id,
            source=source,
            sender=True,
            metrics_collector=metrics_collector,
            buffer_size=buffer_size,
        )

    async def _on_client_disconnected(self, data: Optional[ClientDisconnectedEvent]):
        await super()._on_client_disconnected(data)
        if not self._attached:
            # Nobody left: don't hand stale data to the next client.
            self._notify_send_not_ready()
            self._clear_buffer()

    def register_receive_callback(self, receive_callback, message_type: str):
        async def forward_and_deliver(message):
            # Queued, not written here: a slow client must not stall this
            # reader, and forwards keep their order with the server's sends.
            await self._send_queue.put(_Outgoing(message.payload, message.source))
            await receive_callback(message)

        super().register_receive_callback(forward_and_deliver, message_type)

    async def send(self, data: Any):
        await super().send(_Outgoing(data))

    def send_nowait(self, data: Any) -> bool:
        return super().send_nowait(_Outgoing(data))

    def _send_clause(self) -> bool:
        return bool(self._attached)

    async def _send_logic(self):
        item = await self._send_queue.get()
        data = item.data
        if not isinstance(data, dict) and hasattr(data, "to_dict"):
            data = data.to_dict()
        # One client failing must not cost the others their copy.
        for uid in sorted(self._attached - {item.exclude}):
            try:
                await self.msg_exchange.send_stream_type_message(
                    stream_type=self.stream_type,
                    source=self.source,
                    route=uid,
                    **data,
                )
            except (MissingTransportError, ConnectionError) as e:
                self._logger.debug("Client skipped", client=uid, error=repr(e))
