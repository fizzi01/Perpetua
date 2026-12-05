"""
Layer responsible for handling message exchanges between network nodes, using protocol
"""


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

from asyncio.queues import Queue

import asyncio
import contextlib
from dataclasses import dataclass
from time import monotonic, time
from typing import Callable, Dict, Optional, Any, List, Coroutine

from config import ApplicationConfig
from network.data import MissingTransportError
from network.protocol.message import ProtocolMessage, MessageBuilder
from network.stream import StreamType
from utils.logging import Logger, get_logger
from utils.metrics import ConnectionMetrics, MetricsCollector

# Drop partial chunk-reassembly buffers after this many seconds without progress.
CHUNK_REASSEMBLY_TTL: float = 60.0
# How often to walk _chunk_buffer looking for stale entries (seconds).
CHUNK_GC_INTERVAL: float = 5.0


@dataclass
class MessageExchangeConfig:
    """
    Configuration settings for message exchange.

    This class encapsulates the configuration parameters needed for controlling
    the behavior of message exchange in a communication system. It allows for
    defining limits on message handling, transport mechanisms, and chunk management.

    Attributes:
        max_delay_tolerance (float): Maximum allowable delay tolerance for
            message transmission. Determines the threshold for acceptable delays
            in message exchanges.
        max_chunk_size (int): Maximum size of a single message chunk in bytes.
            Controls the amount of data that can be handled per message chunk.
        auto_chunk (bool): Flag indicating whether to automatically divide larger
            messages into chunks based on `max_chunk_size`.
        auto_dispatch (bool): Flag determining if messages should be dispatched
            automatically upon receipt. When set to True, messages are processed
            and sent without manual intervention.
        receive_buffer_size (int): Size of the receive buffer in bytes for
            handling incoming messages asynchronously.
        multicast (bool): Indicates whether multicast transport is enabled for
            message exchange.
    """

    max_delay_tolerance: float = ApplicationConfig.max_delay_tolerance
    max_chunk_size: int = ApplicationConfig.max_chunk_size  # bytes
    auto_chunk: bool = ApplicationConfig.auto_chunk
    auto_dispatch: bool = True
    receive_buffer_size: int = 65536  # bytes for asyncio receive buffer
    multicast: bool = False  # Whether to use multicast transport
    # Max messages buffered for the consumer. When full, mouse/screen frames
    # are dropped (drop-oldest); other types still block so we don't silently
    # discard control or clipboard traffic.
    message_queue_maxsize: int = 4096
    # Log a warning at most once per N puts when the queue stays above this fill ratio.
    queue_high_watermark: float = 0.8


class MessageExchange:
    """
    High-level abstraction layer for message exchange between nodes.
    Handles protocol details, chunking, ordering, and callbacks using asyncio.
    """

    DEFAULT_TRANSPORT_ID = "default"

    def __init__(
        self,
        conf: Optional[MessageExchangeConfig] = None,
        id: str = "default",
        metrics_collector: Optional[MetricsCollector] = None,
    ):
        """
        Initialize MessageExchange layer.

        Args:
            conf: Configuration object for the exchange layer
            id: Identifier for this message exchange instance
            metrics_collector: Optional metrics collector for connection metrics
        """
        self._id = id
        self.config = conf or MessageExchangeConfig()
        self.builder = MessageBuilder()

        # Message handlers registry
        self._handlers: Dict[
            str, Callable[[ProtocolMessage], Coroutine[Any, Any, None]]
        ] = {}

        # Chunk reassembly buffer: message_id -> (chunks, monotonic_created_at)
        # Stale entries are dropped after CHUNK_REASSEMBLY_TTL to avoid leaks when
        # a sender drops mid-stream and never delivers the final chunk.
        self._chunk_buffer: Dict[
            str, tuple[list[Optional[ProtocolMessage]], float]
        ] = {}
        self._last_chunk_gc: float = 0.0

        # Transport callbacks by transport id: one per peer in multicast,
        # DEFAULT_TRANSPORT_ID otherwise. Only configured callbacks are kept.
        self._send_callbacks: Dict[str, Callable[[bytes], Any]] = {}
        self._receive_callbacks: Dict[str, Callable[[int], Any]] = {}
        self._send_async: Dict[str, bool] = {}
        # One reader task per transport with a receive callback.
        self._readers: Dict[str, asyncio.Task] = {}
        # Optional (message, transport id) -> message | None before delivery.
        self._inbound_filter: Optional[
            Callable[[ProtocolMessage, str], Optional[ProtocolMessage]]
        ] = None

        # Metrics
        self._metrics: Optional[ConnectionMetrics] = None
        self._metrics_collector: Optional[MetricsCollector] = metrics_collector

        # Asyncio components
        self._message_queue: Optional[asyncio.Queue] = None
        self._running = False

        self._missed_data = 0

        # self._lock = asyncio.Lock()

        self._logger = get_logger(f"{self.__class__.__name__}({self._id})")

    async def start(self):
        """Start reading every configured transport."""
        if self._running:
            return

        if self._metrics_collector is not None:
            self._metrics = await self._metrics_collector.register_connection(self._id)

        self._running = True
        self._message_queue: Queue[ProtocolMessage] = asyncio.Queue(
            maxsize=self.config.message_queue_maxsize
        )
        self._high_water = int(
            self.config.message_queue_maxsize * self.config.queue_high_watermark
        )
        self._last_high_water_warn: float = 0.0
        for tr_id, receive_callback in self._receive_callbacks.items():
            self._start_reader(tr_id, receive_callback)

        self._logger.debug("Started")

    # Message types that tolerate frame loss when the consumer falls behind.
    # Anything else (clipboard, command, file, ...) keeps the blocking put().
    _DROP_OLDEST_TYPES = frozenset({"mouse"})

    async def _enqueue_message(self, message: "ProtocolMessage") -> None:
        """
        Bounded put with backpressure policy:
        - lossy types (mouse) drop the oldest queued frame when full,
          so the receive loop never stalls on a slow consumer;
        - everything else awaits a slot.
        Emits a rate-limited warning when the queue stays near capacity.
        """
        q = self._message_queue
        if q is None:
            return

        if message.message_type in self._DROP_OLDEST_TYPES:
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                # Drop the oldest frame to make room and re-warn (rate-limited).
                try:
                    dropped = q.get_nowait()
                    q.task_done()
                    self._logger.warning(
                        f"Exchange queue full ({q.maxsize}); dropped oldest "
                        f"{getattr(dropped, 'message_type', '?')} frame"
                    )
                except asyncio.QueueEmpty:
                    pass
                try:
                    q.put_nowait(message)
                except asyncio.QueueFull:
                    pass
        else:
            await q.put(message)

        # Periodic backpressure warning so high fill ratios are visible
        # without spamming logs.
        if q.qsize() >= self._high_water:
            now = monotonic()
            if now - self._last_high_water_warn > 5.0:
                self._last_high_water_warn = now
                self._logger.warning(
                    f"Exchange queue high-water hit: {q.qsize()}/{q.maxsize}"
                )

    async def stop(self):
        """Stop every reader. Transports stay configured for the next start."""
        self._running = False

        readers = [t for t in self._readers.values() if t is not asyncio.current_task()]
        self._readers.clear()
        for task in readers:
            task.cancel()
        for task in readers:
            with contextlib.suppress(asyncio.CancelledError):
                await task

        self._chunk_buffer.clear()
        self._logger.debug("Stopped")

    def _start_reader(self, tr_id: str, receive_callback: Callable[[int], Any]) -> None:
        # A task per transport: a silent or closed peer never holds up another.
        self._readers[tr_id] = asyncio.create_task(
            self._read_transport(tr_id, receive_callback),
            name=f"{self._id}:{tr_id}",
        )

    def _drop_reader(self, tr_id: str) -> None:
        task = self._readers.pop(tr_id, None)
        # A handler reconfiguring the transport it was dispatched from runs
        # in that reader: it is not cancelled, it ends after the current read.
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _read_transport(
        self, tr_id: str, receive_callback: Callable[[int], Any]
    ) -> None:
        """Read one transport until EOF, an error, or replacement.

        Disconnects end only this reader; the connection layer owns teardown.
        """
        me = asyncio.current_task()
        buffer = bytearray()
        try:
            while self._readers.get(tr_id) is me:
                data = await receive_callback(self.config.receive_buffer_size)
                if not data:
                    break  # read() returns b"" only at EOF
                if self._metrics:
                    self._metrics.record_received(len(data))
                buffer.extend(data)
                for message in self._drain_frames(buffer):
                    await self._receive_message(message, tr_id)
                # One yield per read: a full buffer holds the loop for one batch.
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            raise
        except (ConnectionError, OSError) as e:
            self._logger.debug("Transport closed", transport=tr_id, error=repr(e))
        except Exception as e:
            self._logger.error("Transport read failed", transport=tr_id, error=str(e))
        finally:
            if self._readers.get(tr_id) is me:
                del self._readers[tr_id]
                self._on_transport_closed()

    def _on_transport_closed(self) -> None:
        # Wake up a pending get_received_message(): None means closed. Only
        # with a single transport: in multicast the other peers are still here.
        if not self.config.multicast and self._message_queue is not None:
            with contextlib.suppress(asyncio.QueueFull):
                self._message_queue.put_nowait(None)

    def _drain_frames(self, buffer: bytearray) -> List[ProtocolMessage]:
        """Cut every complete frame off the front of ``buffer``.

        An invalid or oversized prefix skips one byte to find the next frame;
        an incomplete frame stays for the next read.
        """
        prefix_len = ProtocolMessage.prefix_lenght
        max_msg_size = self.config.max_chunk_size * 100
        messages: List[ProtocolMessage] = []
        size = len(buffer)
        offset = 0
        # Zero-copy slices: msgspec and struct accept a memoryview.
        view = memoryview(buffer)
        try:
            while offset + prefix_len <= size:
                try:
                    length = ProtocolMessage.read_lenght_prefix(
                        view[offset : offset + prefix_len], False
                    )
                    if length > max_msg_size:
                        if self._logger.is_enabled_for(Logger.DEBUG):
                            self._logger.debug(
                                "Skipping oversized frame",
                                length=length,
                                limit=max_msg_size,
                            )
                        offset += 1
                        continue
                    end = offset + prefix_len + length
                    if end > size:
                        break
                    messages.append(
                        ProtocolMessage.from_bytes(
                            view[offset:end], validate=False, length=length
                        )
                    )
                    offset = end
                except ValueError:
                    offset += 1
                    if self._metrics:
                        self._metrics.connection_errors += 1
        finally:
            view.release()
        if offset:
            del buffer[:offset]
        return messages

    async def _receive_message(self, message: ProtocolMessage, origin: str) -> None:
        """Reassemble, filter and deliver one received message."""
        if message.timestamp and self._metrics:
            self._metrics.record_latency(time() - message.timestamp)
        if message.is_heartbeat():
            return
        if message.is_chunk:
            message = await self._handle_chunk(message)
            if message is None:
                return
        if self._inbound_filter is not None:
            message = self._filter_inbound(message, origin)
            if message is None:
                return
        if self.config.auto_dispatch:
            await self.dispatch_message(message)
        elif self._message_queue is not None:
            await self._enqueue_message(message)

    def _filter_inbound(
        self, message: ProtocolMessage, origin: str
    ) -> Optional[ProtocolMessage]:
        try:
            filtered = self._inbound_filter(message, origin)
        except Exception as e:
            self._logger.error("Inbound filter failed, message dropped", error=str(e))
            return None
        if filtered is None and self._logger.is_enabled_for(Logger.DEBUG):
            self._logger.debug(
                "Inbound message filtered",
                origin=origin,
                message_type=message.message_type,
            )
        return filtered

    def set_inbound_filter(
        self,
        inbound_filter: Optional[
            Callable[[ProtocolMessage, str], Optional[ProtocolMessage]]
        ],
    ) -> None:
        """Install ``(message, origin) -> message | None`` before every delivery.

        ``origin`` is the transport id the message was read from (the peer's
        device id in multicast), known to this side, not claimed by the peer.
        The filter may rewrite the message or drop it (``None``).
        """
        self._inbound_filter = inbound_filter

    async def set_transport(
        self,
        send_callback: Optional[Callable] = None,
        receive_callback: Optional[Callable] = None,
        tr_id: Optional[str] = None,
    ):
        """
        Sets the transport callbacks for sending and receiving messages. If the
        configuration is for a single transport, the callbacks are set to a default
        transport ID. For multicast configurations, a transport ID must be provided.

        A None callback removes that direction. A new receive callback gets a
        reader with an empty buffer; the same one keeps its reader.

        Parameters:
            send_callback: Optional[Callable]
                The callback function to handle sending messages.
            receive_callback: Optional[Callable]
                The callback function to handle receiving messages.
            tr_id: Optional[str]
                The transport ID associated with the callbacks, required in multicast
                configurations.
        """
        # Single transport if not multicast, otherwise use provided transport ID
        effective_id = tr_id if self.config.multicast else self.DEFAULT_TRANSPORT_ID
        if effective_id is None:
            raise ValueError(
                "Transport ID must be provided for multicast configuration."
            )

        if send_callback is None:
            self._send_callbacks.pop(effective_id, None)
            self._send_async.pop(effective_id, None)
        else:
            self._send_callbacks[effective_id] = send_callback
            self._send_async[effective_id] = asyncio.iscoroutinefunction(send_callback)

        if receive_callback != self._receive_callbacks.get(effective_id):
            self._drop_reader(effective_id)
        if receive_callback is None:
            self._receive_callbacks.pop(effective_id, None)
        else:
            self._receive_callbacks[effective_id] = receive_callback
            if self._running and effective_id not in self._readers:
                self._start_reader(effective_id, receive_callback)
        await asyncio.sleep(0)

    def register_handler(
        self,
        message_type: str,
        handler: Callable[[ProtocolMessage], Coroutine[Any, Any, None]],
    ):
        """
        Register a handler for a specific message type.

        Args:
            message_type: Type of message to handle (mouse, keyboard, etc.)
            handler: Async callback coroutine to process the message
        """
        self._handlers[message_type] = handler

    async def send_mouse_data(
        self,
        x: float,
        y: float,
        event: str,
        dx: float,
        dy: float,
        is_pressed: bool = False,
        source: Optional[str] = None,
        target: Optional[str] = None,
        route: Optional[str] = None,
        **kwargs,
    ):
        """Send a mouse event message."""
        message = self.builder.create_mouse_message(
            x, y, dx, dy, event, is_pressed, source=source, target=target, **kwargs
        )
        await self._send_message(message, route)

    async def send_keyboard_data(
        self,
        key: str,
        event: str,
        source: Optional[str] = None,
        target: Optional[str] = None,
        route: Optional[str] = None,
    ):
        """Send a keyboard event message."""
        message = self.builder.create_keyboard_message(
            key, event, source=source, target=target
        )
        await self._send_message(message, route)

    async def send_clipboard_data(
        self,
        content: str,
        content_type: str = "text",
        source: Optional[str] = None,
        target: Optional[str] = None,
        route: Optional[str] = None,
    ):
        """Send clipboard data message."""
        message = self.builder.create_clipboard_message(
            content, content_type, source=source, target=target
        )
        await self._send_message(message, route)

    async def send_file_data(
        self,
        command: str,
        data: Dict[str, Any],
        source: Optional[str] = None,
        target: Optional[str] = None,
        route: Optional[str] = None,
    ):
        """Send file transfer message."""
        message = self.builder.create_file_message(
            command, data, source=source, target=target
        )
        await self._send_message(message, route)

    async def send_screen_command(
        self,
        command: str,
        data: Optional[Dict[str, Any]] = None,
        source: Optional[str] = None,
        target: Optional[str] = None,
    ):
        """Send screen command message."""
        message = self.builder.create_screen_message(
            command, data, source=source, target=target
        )
        await self._send_message(message)

    async def send_command_message(
        self,
        command: str,
        params: Optional[Dict[str, Any]] = None,
        source: Optional[str] = None,
        target: Optional[str] = None,
        route: Optional[str] = None,
    ):
        """Send a generic command message."""
        message = self.builder.create_command_message(
            command, params, source=source, target=target
        )
        await self._send_message(message, route)

    async def send_handshake_message(
        self,
        client_name: Optional[str] = None,
        screen_resolution: Optional[str] = None,
        screen_position: Optional[str] = None,
        additional_params: Optional[Dict[str, Any]] = None,
        ack: bool = True,
        ssl: bool = False,
        streams: Optional[List[int]] = None,
        source: Optional[str] = None,
        target: Optional[str] = None,
        monitors: Optional[List[Dict[str, Any]]] = None,
        capabilities: Optional[Dict[str, Any]] = None,
    ):
        """Send handshake message.

        ``monitors`` carries the client's per-monitor layout. Legacy peers that don't know about it
        simply ignore the field.
        """
        message = self.builder.create_handshake_message(
            client_name,
            screen_resolution,
            screen_position,
            additional_params,
            ack=ack,
            ssl=ssl,
            streams=streams,
            source=source,
            target=target,
            monitors=monitors,
            capabilities=capabilities,
        )
        await self._send_message(message)

    async def send_stream_type_message(
        self,
        stream_type: int,
        source: Optional[str] = None,
        target: Optional[str] = None,
        route: Optional[str] = None,
        **kwargs,
    ):
        """Send stream type message.

        ``route`` picks the transport in multicast (None: all of them); the
        wire ``target`` is independent of it.
        """
        addr = {"source": source, "target": target, "route": route}
        if stream_type == StreamType.MOUSE:
            await self.send_mouse_data(**addr, **kwargs)
            return
        elif stream_type == StreamType.KEYBOARD:
            await self.send_keyboard_data(**addr, **kwargs)
            return
        elif stream_type == StreamType.CLIPBOARD:
            await self.send_clipboard_data(**addr, **kwargs)
            return
        elif stream_type == StreamType.FILE:
            await self.send_file_data(**addr, **kwargs)
            return
        elif stream_type == StreamType.COMMAND:
            await self.send_command_message(**addr, **kwargs)
            return
        else:
            self._logger.error("Unknown stream type", stream_type=stream_type)
            return

    async def send_custom_message(
        self,
        message_type: str,
        payload: Dict[str, Any],
        source: Optional[str] = None,
        target: Optional[str] = None,
    ):
        """Send a custom message with arbitrary payload."""
        # noinspection PyProtectedMember
        message = ProtocolMessage(
            message_type=message_type,
            timestamp=time(),
            sequence_id=self.builder._next_sequence_id(),
            payload=payload,
            source=source,
            target=target,
        )
        await self._send_message(message)

    async def _send_message(
        self, message: ProtocolMessage, route: Optional[str] = None
    ):
        """
        Internal method to send a message via the transport layer.
        Handles automatic chunking if enabled.

        In multicast mode ``route`` names the one transport to send through;
        without it the message goes to every transport. A route with no
        transport raises instead of falling back to a broadcast.
        """
        if self.config.multicast and route is not None:
            send_callback = self._send_callbacks.get(route)
            if send_callback is None:
                raise MissingTransportError(f"No transport for route {route!r}")
            callback_snapshot = [(route, send_callback)]
        else:
            callback_snapshot = list(self._send_callbacks.items())
        # Guard against a silent drop
        if not callback_snapshot:
            raise MissingTransportError(
                "Transport layer not configured (no send callbacks). "
                "Call set_transport() first."
            )
        for tr_id, send_callback in callback_snapshot:
            # Set target if not already set
            message.target = message.target if message.target else tr_id
            data = message.to_bytes()

            # Check if chunking is needed
            if self.config.auto_chunk and len(data) > self.config.max_chunk_size:
                chs = self.builder.create_chunked_message(
                    message, self.config.max_chunk_size
                )
                for ch in chs:
                    data = ch.to_bytes()
                    if self._metrics:
                        self._metrics.record_sent(len(data))

                    if self._send_async[tr_id]:
                        await send_callback(data)
                    else:
                        send_callback(data)
            else:
                data = message.to_bytes()
                if self._metrics:
                    self._metrics.record_sent(len(data))

                if self._send_async[tr_id]:
                    await send_callback(data)
                else:
                    send_callback(data)

            if message.target == tr_id:
                message.target = None  # Clear target for next transport if multicast

    async def get_metrics(self) -> Optional[Dict]:
        """
        Obtain current connection metrics as a dictionary.
        """
        if self._metrics:
            return self._metrics.to_dict()
        return None

    async def get_received_message(self) -> Optional[ProtocolMessage]:
        """
        Retrieve a message from the receive queue if available.
        Chunks are already handled during the receive process.

        Returns:
            Received message, or None if the queue is empty
        """
        if not self._message_queue:
            return None

        try:
            mex = await self._message_queue.get()
            return mex
        except (asyncio.TimeoutError, asyncio.QueueEmpty):
            return None

    def _gc_stale_chunks(self, now: float) -> None:
        if now - self._last_chunk_gc < CHUNK_GC_INTERVAL:
            return
        self._last_chunk_gc = now
        stale = [
            mid
            for mid, (_chunks, created) in self._chunk_buffer.items()
            if now - created > CHUNK_REASSEMBLY_TTL
        ]
        if not stale:
            return
        for mid in stale:
            del self._chunk_buffer[mid]
        self._logger.warning(
            f"Dropped {len(stale)} stale chunk-reassembly buffer(s) "
            f"older than {CHUNK_REASSEMBLY_TTL}s"
        )

    async def _handle_chunk(self, chunk: ProtocolMessage) -> Optional[ProtocolMessage]:
        """
        Handle a chunked message and reassemble when complete.

        Returns:
            Reconstructed message if all chunks received, None otherwise
        """
        message_id = chunk.message_id
        if message_id is None:
            if self._logger.is_enabled_for(Logger.DEBUG):
                self._logger.debug(
                    "Received chunk without message_id", data=chunk.to_dict()
                )
            return None

        now = monotonic()
        self._gc_stale_chunks(now)

        entry = self._chunk_buffer.get(message_id)
        if entry is None:
            entry = ([None] * chunk.total_chunks, now)  # ty:ignore[unsupported-operator]
            self._chunk_buffer[message_id] = entry
        chunks_list = entry[0]
        chunks_list[chunk.chunk_index] = chunk  # ty:ignore[invalid-assignment]

        # Check if all chunks received
        if all(c is not None for c in chunks_list):
            del self._chunk_buffer[message_id]
            return self.builder.reconstruct_from_chunks(chunks_list)

        return None

    async def dispatch_message(self, message: ProtocolMessage):
        """Dispatch message to the registered handler using asyncio."""
        handler = self._handlers.get(message.message_type)
        if handler:
            try:
                await handler(message)
            except Exception as e:
                self._logger.log(
                    f"Error in message handler for {message.message_type} ({e})",
                    Logger.ERROR,
                )
        else:
            self._logger.log(
                f"No handler registered for message type: {message.message_type}",
                Logger.DEBUG,
            )
