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

import asyncio
from time import monotonic
from typing import Any, Optional, Protocol

from event import (
    BusEventType,
    ActiveScreenChangedEvent,
    ClientStreamReconnectedEvent,
    ClientDisconnectedEvent,
    ClientConnectedEvent,
    ClientActiveEvent,
)
from event.bus import EventBus
from model.client import ClientsManager, ClientObj
from network.connection.streams import Connections
from network.data import SERVER_PEER_ID, MissingTransportError
from network.data.exchange import MessageExchange, MessageExchangeConfig
from utils.logging import get_logger
from utils.metrics import MetricsCollector


class StreamFraming(Protocol):
    """Messages that open and close a stream session with one target.

    ``opening`` goes first to a new target, ``closing`` last to the one being
    left, both in band with the data; None means nothing to send.
    """

    def opening(self) -> Any | None: ...

    def closing(self) -> Any | None: ...


class StreamHandler:
    """
    A generic async stream handler class for managing network streams.
    """

    def __init__(
        self,
        stream_type: int,
        clients: ClientsManager,
        connections: Connections,
        event_bus: EventBus,
        sender: bool = True,
        buffer_size: int = 1000,
    ):
        """
        Attributes:
            stream_type (int): The type of stream (e.g., mouse, keyboard, command).
            clients (ClientsManager): Manager for connected clients.
            connections (Connections): Open connections by peer id, read only.
            event_bus (EventBus): Event bus for handling events.
            sender (bool): If True, the stream sends data.
        """
        self.stream_type = stream_type
        self.clients = clients
        self.connections = connections
        self.event_bus = event_bus
        self._send_queue: asyncio.Queue = asyncio.Queue(maxsize=buffer_size)
        self._active = False
        self._sender_task = None

        self._sender = sender

        self._waiting_time = 0  # Time to wait in loops to prevent busy waiting

        self._logger = get_logger(self.__class__.__name__)
        # Monotonic timestamp of the last transport-loss warning, for the
        # rate limit in ``_log_transport_loss``.
        self._last_transport_warning = 0.0

    # Minimum pause after an error in the sender loop. ``_waiting_time`` is 0
    # for the happy path, and reusing it on error turned every failure into a
    # zero-delay spin: the queue keeps being drained, each item fails the same
    # way, and the loop burns a core while flooding the log. Small enough to
    # stay responsive once the transport comes back.
    _error_backoff = 0.05
    # One transport-loss warning per this many seconds. The condition persists
    # for as long as the peer is gone, and one line per queued event says
    # nothing the first line didn't.
    _TRANSPORT_WARNING_INTERVAL = 5.0

    def _log_transport_loss(self, message: str):
        """Warn about a lost transport, at most once per interval."""
        now = monotonic()
        if now - self._last_transport_warning < self._TRANSPORT_WARNING_INTERVAL:
            return
        self._last_transport_warning = now
        self._logger.warning(message, stream_type=self.stream_type)

    def register_receive_callback(self, receive_callback, message_type: str):
        """
        Register a callback function for receiving messages of a specific type.
        This is now handled by MessageExchange directly.
        """
        raise NotImplementedError

    async def start(self) -> bool:
        """
        Starts the stream handler.
        """
        if self._active:
            return True

        self._active = True
        if self._sender:
            self._sender_task = asyncio.create_task(self._core_sender())

        self._logger.debug("StreamHandler started", stream_type=self.stream_type)
        return True

    async def stop(self) -> bool:
        """
        Stops the stream handler.
        """
        self._active = False
        if self._sender_task and self._sender:
            try:
                self._sender_task.cancel()
                try:
                    await asyncio.wait_for(self._sender_task, timeout=2.0)
                except asyncio.CancelledError:
                    pass
                except asyncio.TimeoutError:
                    self._logger.warning(
                        "StreamHandler sender task did not stop in time",
                        stream_type=self.stream_type,
                    )
            except Exception as e:
                self._logger.error(
                    "Error stopping StreamHandler",
                    stream_type=self.stream_type,
                    error=str(e),
                )
                return False

        self._logger.debug("StreamHandler stopped", stream_type=self.stream_type)
        return True

    def is_active(self) -> bool:
        """
        Returns whether the stream handler is active.
        """
        return self._active

    async def send(self, data: Any):
        """
        Queues data to be sent over the stream.
        """
        await self._send_queue.put(data)

    def send_nowait(self, data: Any) -> bool:
        """
        Synchronous, non-blocking enqueue from the event-loop thread.

        Skips the coroutine + task overhead of ``send`` on hot paths (raw
        mouse deltas etc.). Returns False when the queue is saturated, so
        the caller can drop or coalesce instead of blocking.
        """
        try:
            self._send_queue.put_nowait(data)
            return True
        except asyncio.QueueFull:
            return False

    async def flush(self, timeout: float = 1.0) -> bool:
        """Wait until the send queue is empty; False if ``timeout`` ran out first.

        For a last message before ``stop()``, which drops whatever is queued.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while not self._send_queue.empty():
            if not self._active or loop.time() >= deadline:
                return False
            await asyncio.sleep(0.01)
        # The sender has dequeued the last item; let it reach the transport.
        await asyncio.sleep(0.05)
        return True

    def _clear_buffer(self):
        """
        Clears the send queue.
        """
        while not self._send_queue.empty():
            try:
                self._send_queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    async def _core_sender(self):
        """
        Core loop for handling sending data.
        """
        raise NotImplementedError

    def _peer_id(self, client: ClientObj) -> str:
        """Transport id of the peer that ``client`` stands for."""
        raise NotImplementedError

    async def _configure_stream_transport_for_client(
        self,
        client: ClientObj,
        stream_type: int,
        msg_exchange: MessageExchange,
    ) -> bool:
        """
        Configures the transport settings for a client stream and manages the
        message exchange based on the client's connection and stream state.

        This method verifies the validity of the client's connection and stream
        availability. It ensures that appropriate send and receive callbacks
        are set up for the message exchange, and manages the lifecycle of the
        message exchange process.

        Args:
            client: The client object whose stream transport needs to be configured.
            stream_type: The type of the stream (represented as an integer)
                to be checked for the client.
            msg_exchange: The message exchange object responsible for managing
                communication with the client.

        Returns:
            bool: True if the transport was successfully configured, False otherwise.
        """
        transport_id = self._peer_id(client)
        cl_conn = self.connections.get(transport_id)
        if cl_conn is None:
            self._logger.debug(
                f"No valid stream for active client {client.screen_position}"
            )
            await msg_exchange.set_transport(
                send_callback=None,
                receive_callback=None,
                tr_id=transport_id,
            )
            await msg_exchange.stop()
            return False

        cl_stream = cl_conn.get_stream(stream_type)
        if cl_stream is None:
            await msg_exchange.set_transport(
                send_callback=None,
                receive_callback=None,
                tr_id=transport_id,
            )
            await msg_exchange.stop()
            await asyncio.sleep(0)
            return False

        if cl_stream.get_writer() is None:
            self._logger.debug("No writer available for active client")
            return False

        if cl_stream.get_reader() is None:
            self._logger.debug("No reader available for active client")
            await msg_exchange.set_transport(
                send_callback=cl_stream.get_writer_call(),
                receive_callback=None,
                tr_id=transport_id,
            )
            await msg_exchange.stop()
            return False

        await msg_exchange.set_transport(
            send_callback=cl_stream.get_writer_call(),
            receive_callback=cl_stream.get_reader_call(),
            tr_id=transport_id,
        )
        await msg_exchange.start()
        return True


class _ServerStreamHandler(StreamHandler):
    """
    Base class for server-side stream handlers.
    """

    def __init__(
        self,
        stream_type: int,
        clients: ClientsManager,
        connections: Connections,
        event_bus: EventBus,
        handler_id: Optional[str] = None,
        source: str = "server",
        sender: bool = True,
        metrics_collector: Optional[MetricsCollector] = None,
        buffer_size: int = 1000,
    ):
        """
        Initializes and configures an instance responsible for managing the interaction between
        a specified stream type, connected clients, and event-driven communication. This
        initialization involves creating necessary message exchange components, setting up logging,
        and subscribing to specific events.

        Args:
            stream_type (int): Represents the type of the stream being managed.
            clients (ClientsManager): Instance managing client connections and their state.
            connections (Connections): Open connections by peer id, read only.
            event_bus (EventBus): Centralized event bus for subscribing and broadcasting events.
            handler_id (Optional[str]): Unique identifier for the handler; defaults to a derived
                value based on class name and stream type if not provided.
            source (str): Identifier indicating the origin of the handler, defaulting to "server".
            sender (bool): Determines whether the handler acts as a sender, default is True.
            metrics_collector (Optional[MetricsCollector]): Optional metrics collector for
                gathering performance data.
            buffer_size (int): Size of the internal buffer for managing outgoing messages.

        Attributes:
            _active_client (Optional[ClientObj]): The currently active client being handled or
                None if no client is active.
            handler_id (str): Unique identifier derived or assigned to the handler for its operation.
            source (str): Identifier for the handler's origin, allowing differentiation based on
                source type.
            msg_exchange (MessageExchange): Facilitates the exchange of messages with auto-dispatch
                configuration enabled.
            _logger (Logger): Logger instance for logging events and data specific to this handler.

        Configurations:
            Automatically dispatches messages using the MessageExchange component.
            Subscribes to events via the event bus for handling client lifecycle and screen-related
            actions, such as:
                - ACTIVE_SCREEN_CHANGED
                - CLIENT_DISCONNECTED
                - CLIENT_STREAM_RECONNECTED
        """
        super().__init__(
            stream_type=stream_type,
            clients=clients,
            connections=connections,
            event_bus=event_bus,
            sender=sender,
            buffer_size=buffer_size,
        )

        self._active_client: Optional[ClientObj] = None
        self._outbound_filter = None
        self._send_ready: asyncio.Event = asyncio.Event()
        self.handler_id = (
            handler_id
            if handler_id
            else f"{self.__class__.__name__}-{self.stream_type}"
        )
        self._logger = get_logger(self.handler_id)

        self.source = source

        self.msg_exchange = self._build_exchange(metrics_collector=metrics_collector)

        self._bus_subscribe()

    def _bus_subscribe(self):
        """
        Subscribe to relevant events on the event bus.

        Redefine in subclasses if needed.
        """
        self.event_bus.subscribe(
            event_type=BusEventType.ACTIVE_SCREEN_CHANGED,
            callback=self._on_active_screen_changed,
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_DISCONNECTED,
            callback=self._on_client_disconnected,
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_STREAM_RECONNECTED,
            callback=self._on_streams_reconnected,
        )

        # self.event_bus.subscribe(
        #     event_type=EventType.SCREEN_CHANGE_GUARD,
        #     callback=self._on_active_screen_change_guard,
        # )

    def register_receive_callback(self, receive_callback, message_type: str):
        """
        Register a callback function for receiving messages of a specific type.
        This is delegated to MessageExchange which handles async dispatch automatically.
        """
        self.msg_exchange.register_handler(message_type, receive_callback)

    def _build_exchange(
        self, metrics_collector: Optional[MetricsCollector]
    ) -> MessageExchange:
        """
        Create a MessageExchange instance for the stream handler.
        """
        return MessageExchange(
            conf=MessageExchangeConfig(auto_dispatch=True),
            id=self.handler_id,
            metrics_collector=metrics_collector,
        )

    async def _on_active_screen_change_guard(
        self, data: Optional[ActiveScreenChangedEvent]
    ):
        """
        Async event handler for the screen change guard.
        """
        # This can avoid sending data (to wrong target) during screen change transitions.
        # By default, we invalidate the active client on screen change
        self._active_client = None

    async def _on_active_screen_changed(self, data: Optional[ActiveScreenChangedEvent]):
        """
        Async event handler for when the active screen changes.
        """
        pass

    async def _on_streams_reconnected(
        self, data: Optional[ClientStreamReconnectedEvent]
    ):
        """
        Async event handler for when a client stream reconnects.
        """
        pass

    async def _on_client_disconnected(self, data: Optional[ClientDisconnectedEvent]):
        """
        Async event handler for when a client disconnect.
        """
        pass

    async def _on_client_connected(self, data: Optional[ClientConnectedEvent]):
        """
        Async event handler for when a client connects.
        """
        pass

    def set_outbound_filter(self, outbound_filter) -> None:
        """Install ``async (data, client) -> data | None`` before every send.

        It may rewrite an event for the target client or drop it (``None``).
        """
        self._outbound_filter = outbound_filter

    @property
    def active_client_uid(self) -> Optional[str]:
        """Uid of the client this stream sends to, or None."""
        return self._active_client.uid if self._active_client is not None else None

    async def _send_logic(self):
        """
        Core sending logic for the stream handler.

        Can be overridden in subclasses for custom behavior.
        """
        if self._active_client is None:
            raise AttributeError("Client is not active")

        client = self._active_client  # Before the first await
        data = await self._send_queue.get()
        if self._outbound_filter is not None:
            # Runs in the one sender task, so it sees events in send order.
            data = await self._outbound_filter(data, client)
            if data is None:
                return
        # Retake the client in case it changed during await; if it went to
        # None (screen A -> None -> screen B) keep the one we had.
        if self._active_client is not None:
            client = self._active_client
        if not isinstance(data, dict) and hasattr(data, "to_dict"):
            data = data.to_dict()
        await self.msg_exchange.send_stream_type_message(
            stream_type=self.stream_type,
            source=self.source,
            target=client.get_screen_position(),
            route=self._peer_id(client),
            **data,
        )

    def _peer_id(self, client: ClientObj) -> str:
        return client.uid

    def _send_clause(self) -> bool:
        """
        Determine if sending is allowed.

        Must be implemented in subclasses.

        Returns:
            True if sending is allowed, False otherwise.
        """
        raise NotImplementedError("_send_clause must be implemented in subclasses.")

    def _notify_send_ready(self):
        """
        Signal that sending conditions may have changed.
        Call this whenever _send_clause() result might become True
        (e.g., active client set, client connected).
        """
        self._send_ready.set()

    def _notify_send_not_ready(self):
        """
        Clear the send-ready signal.
        Call this whenever _send_clause() result becomes False
        (e.g., active client disconnected / set to None).
        """
        self._send_ready.clear()

    async def _core_sender(self):
        while self._active:
            if not self._send_clause():
                # Suspend until signaled instead of busy-waiting
                self._send_ready.clear()
                await self._send_ready.wait()
                continue

            try:
                await self._send_logic()
            except asyncio.TimeoutError:
                await asyncio.sleep(self._waiting_time)
                continue
            except AttributeError:
                # Active client became None during await
                self._active_client = None
                self._notify_send_not_ready()
                await asyncio.sleep(0)  # yield control
            except (BrokenPipeError, ConnectionResetError) as e:
                self._logger.warning("Connection error", error=str(e))
                # Set active client to None on connection errors
                self._active_client = None
                self._notify_send_not_ready()
                await asyncio.sleep(0)  # yield control
            except MissingTransportError:
                # The active client's transport is gone. Treat it exactly like
                # a connection error: standing down is what stops this loop
                # spinning. Keeping ``_active_client`` set here meant every
                # queued event re-raised immediately, at zero delay, logging a
                # warning per iteration - a hot loop that pegged a core and
                # buried the log while the service looked merely "noisy".
                self._log_transport_loss("Missing transport")
                self._active_client = None
                self._notify_send_not_ready()
                await asyncio.sleep(self._error_backoff)
            except RuntimeError as e:
                # uv/winloop runtime error on closed tcp transport
                if "closed=True" in str(e):
                    self._log_transport_loss("Transport closed")
                    await asyncio.sleep(self._error_backoff)
                else:
                    self._logger.error("Runtime error in core loop", error=str(e))
                    await asyncio.sleep(self._error_backoff)
                self._active_client = None
                self._notify_send_not_ready()
            except Exception as e:
                self._logger.error("Error in core loop", error=str(e))
                await asyncio.sleep(self._error_backoff)

    async def stop(self):
        self._send_ready.set()  # Unblock _core_sender so it can exit
        await super().stop()
        await self.msg_exchange.stop()


class _ClientStreamHandler(StreamHandler):
    """
    Base class for client stream handlers.
    """

    def __init__(
        self,
        stream_type: int,
        clients: ClientsManager,
        connections: Connections,
        event_bus: EventBus,
        handler_id: Optional[str] = None,
        sender: bool = True,
        active_only: bool = False,
        metrics_collector: Optional[MetricsCollector] = None,
        buffer_size: int = 1000,
    ):
        """
        It handles stream management and event subscription for the client.

        Args:
            stream_type (int): Identifier for the type of stream used.
            clients (ClientsManager): Object responsible for managing client connections (just one in client mode).
            connections (Connections): Open connections by peer id, read only.
            event_bus (EventBus): A bus that broadcasts events and enables subscriptions to events.
            handler_id (Optional[str]): Unique identifier for the handler, autogenerated if not provided.
            sender (bool): Indicates if the instance should initiate sending operations. Defaults to True.
            active_only (bool): Determines if only an active client should be managed. Defaults to False.
            metrics_collector (Optional[MetricsCollector]): Collector for gathering metrics data. Defaults to None.
            buffer_size (int): Size of the internal buffer for sending messages. Defaults to 1000.
        """
        super().__init__(
            stream_type=stream_type,
            clients=clients,
            connections=connections,
            event_bus=event_bus,
            sender=sender,
            buffer_size=buffer_size,
        )

        self._is_active = False  # Track if current client is active
        self._send_ready: asyncio.Event = asyncio.Event()

        self.handler_id = (
            handler_id
            if handler_id
            else f"{self.__class__.__name__}-{self.stream_type}"
        )
        self._active_only = active_only
        self._main_client: Optional[ClientObj] = self.clients.get_client()

        self._logger = get_logger(self.handler_id)

        self.msg_exchange = self._build_exchange(metrics_collector=metrics_collector)

        self._bus_subscribe()

    def _build_exchange(
        self, metrics_collector: Optional[MetricsCollector]
    ) -> MessageExchange:
        """
        Create a MessageExchange instance for the stream handler.
        """
        return MessageExchange(
            conf=MessageExchangeConfig(auto_dispatch=True),
            id=self.handler_id,
            metrics_collector=metrics_collector,
        )

    def _bus_subscribe(self):
        """
        Subscribe to relevant events on the event bus.

        Redefine in subclasses if needed.
        """
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_ACTIVE, callback=self._on_client_active
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_INACTIVE, callback=self._on_client_inactive
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_STREAM_RECONNECTED,
            callback=self._on_streams_reconnected,
        )

    async def _on_client_active(self, data: Optional[ClientActiveEvent]):
        """
        Async event handler for when a client becomes active.
        Redefine in subclasses.
        """
        pass

    async def _on_client_inactive(self, data: Optional[ClientActiveEvent]):
        """
        Async event handler for when a client becomes inactive.
        Redefine in subclasses.
        """
        pass

    async def _on_streams_reconnected(
        self, data: Optional[ClientStreamReconnectedEvent]
    ):
        """
        Async event handler for when a client's streams are reconnected.
        Redefine in subclasses.
        """
        pass

    async def _send_logic(self):
        """
        Core sending logic for the stream handler.

        Can be overridden in subclasses for custom behavior.
        """
        screen = ""
        if self._main_client is not None:
            screen = self._main_client.get_screen_position()

        # Get data from queue
        data = await self._send_queue.get()
        if not isinstance(data, dict) and hasattr(data, "to_dict"):
            data = data.to_dict()
        await self.msg_exchange.send_stream_type_message(
            stream_type=self.stream_type,
            source=screen,
            target="server",
            **data,
        )

    def _peer_id(self, client: ClientObj) -> str:
        # The client's own object: its only peer is the server.
        return SERVER_PEER_ID

    def _send_clause(self) -> bool:
        """
        Determine if sending is allowed.

        Must be implemented in subclasses.

        Returns:
            True if sending is allowed, False otherwise.
        """
        return self._active_only and not self._is_active

    def _notify_send_ready(self):
        """
        Signal that sending conditions may have changed.
        Call this whenever _send_clause() result might become True
        (e.g., client becomes active, streams reconnected).
        """
        self._send_ready.set()

    def _notify_send_not_ready(self):
        """
        Clear the send-ready signal.
        Call this whenever _send_clause() result becomes False
        (e.g., client becomes inactive, disconnection).
        """
        self._send_ready.clear()

    async def _handle_disconnection(self):
        """
        Handle disconnection logic for the client stream handler.
        """
        self._is_active = False
        self._notify_send_not_ready()
        await self.msg_exchange.stop()
        self._clear_buffer()
        # try to close client stream
        if self._main_client is not None:
            cl_conn = self.connections.get(self._peer_id(self._main_client))
            if cl_conn is not None:
                cl_stream = cl_conn.get_stream(self.stream_type)
                if cl_stream is not None:
                    await cl_stream.close()

    async def _core_sender(self):
        while self._active:
            if self._send_clause():
                # Suspend until signaled instead of busy-waiting
                self._send_ready.clear()
                await self._send_ready.wait()
                continue

            try:
                await self._send_logic()
            except asyncio.TimeoutError:
                await asyncio.sleep(self._waiting_time)
                continue
            except MissingTransportError:
                # Same reasoning as the server handler: without a real pause
                # this is a zero-delay spin for as long as the peer is gone.
                # No ``_active_client`` to clear on this side - the client's
                # own reconnect logic owns recovery.
                self._log_transport_loss("Missing transport")
                await asyncio.sleep(self._error_backoff)
            except (ConnectionResetError, BrokenPipeError) as e:
                self._logger.error("Connection error", error=str(e))
                # if connection lost error, close the stream
                if "connection lost" in str(e).lower() or self._active_only:
                    await self._handle_disconnection()
                await asyncio.sleep(self._error_backoff)
            except RuntimeError as e:
                # uv/winloop runtime error on closed tcp transport
                if "closed=True" in str(e):
                    self._log_transport_loss("Transport closed")
                    await asyncio.sleep(self._error_backoff)
                else:
                    self._logger.error("Runtime error in core loop", error=str(e))
                    await asyncio.sleep(self._error_backoff)
                if self._active_only:
                    self._is_active = False
                    self._notify_send_not_ready()
                    await self.msg_exchange.stop()
                    self._clear_buffer()
            except Exception as e:
                self._logger.error("Error in core loop", error=str(e))
                await asyncio.sleep(self._waiting_time)

    def register_receive_callback(self, receive_callback, message_type: str):
        """
        Register a callback function for receiving messages of a specific type.
        This is delegated to MessageExchange which handles async dispatch automatically.
        """
        self.msg_exchange.register_handler(message_type, receive_callback)

    async def stop(self):
        self._send_ready.set()  # Unblock _core_sender so it can exit
        # Reset _is_active so a subsequent _on_client_active() actually
        # reconfigures the transport. Without this, the early-return guard
        # `if self._is_active: return` swallowed the post-reconnect setup
        # for BidirectionalStreamHandlers with active_only=False (clipboard),
        # leaving msg_exchange stopped and recv_loop never restarted.
        self._is_active = False
        self._notify_send_not_ready()
        await super().stop()
        await self.msg_exchange.stop()
