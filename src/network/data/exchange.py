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

        # Transport layer callbacks
        # We support multiple transports for multicast scenarios
        self._send_callbacks: Dict[str, Optional[Callable[[bytes], Any]]] = {}
        self._receive_callbacks: Dict[str, Optional[Callable[[int], Any]]] = {}
        self._send_async: Dict[str, bool] = {}

        # Metrics
        self._metrics: Optional[ConnectionMetrics] = None
        self._metrics_collector: Optional[MetricsCollector] = metrics_collector

        # Asyncio components
        self._receive_task: Optional[asyncio.Task] = None
        self._message_queue: Optional[asyncio.Queue] = None
        self._running = False

        self._missed_data = 0

        # self._lock = asyncio.Lock()

        self._logger = get_logger(f"{self.__class__.__name__}({self._id})")

    async def start(self):
        """Start asyncio task for incoming messages."""
        if self._running:
            return

        # if not self._receive_callback:
        #     raise RuntimeError("Transport layer not configured. Call set_transport() first.")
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
        self._receive_task = asyncio.create_task(self._receive_loop())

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
        """Cleanup and shutdown the message exchange layer."""
        self._running = False

        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass

        self._chunk_buffer.clear()
        self._logger.debug("Stopped")

    async def _receive_logic(
        self,
        receive_callback: Optional[Callable[[int], Any]],
        persistent_buffer: bytearray,
        prefix_len: int,
        max_msg_size: int,
    ) -> None:
        # Round-robin
        if receive_callback is None:
            await asyncio.sleep(0)
            return

        try:
            # Receive new data in a non-blocking way
            # async with self._lock:
            try:
                new_data = await asyncio.wait_for(
                    receive_callback(self.config.receive_buffer_size),
                    timeout=0.1,
                )
            except asyncio.TimeoutError:
                # await asyncio.sleep(0)
                return

            if not new_data:
                # read() returns b"" only at EOF: stop instead of spinning.
                raise ConnectionResetError("peer closed the connection")

            if self._metrics:
                self._metrics.record_received(len(new_data))

            persistent_buffer.extend(new_data)
            buffer_len = len(persistent_buffer)
            offset = 0

            # Wrap the buffer once in a memoryview so prefix/body slicing
            # below stays zero-copy. msgspec and struct.unpack* accept
            # memoryview directly, avoiding a `bytes()` alloc per message
            # (hot on mouse-stream at high event rates).
            buffer_view = memoryview(persistent_buffer)

            # Process all complete messages in the buffer
            while offset + prefix_len <= buffer_len:
                try:
                    # If prefix is invalid, this will raise ValueError and we will skip 1 byte
                    msg_length = ProtocolMessage.read_lenght_prefix(
                        buffer_view[offset : offset + prefix_len], False
                    )

                    if msg_length > max_msg_size:
                        if self._logger.is_enabled_for(Logger.DEBUG):
                            self._logger.debug(
                                f"Received message length {msg_length} exceeds maximum allowed {max_msg_size}. Skipping."
                            )
                        # Message too large, seek next marker
                        offset += 1
                        # await asyncio.sleep(0)
                        continue

                    total_length = prefix_len + msg_length

                    # Check if we have the complete message
                    if offset + total_length > buffer_len:
                        # Incomplete message, keep from offset onwards
                        # await asyncio.sleep(0)
                        if self._logger.is_enabled_for(Logger.DEBUG):
                            self._logger.debug(
                                f"Incomplete message received. Expected length: {total_length}, current buffer length: {buffer_len - offset}. Waiting for more data."
                            )
                        break

                    # Extract and process the complete message (zero-copy slice).
                    message = ProtocolMessage.from_bytes(
                        buffer_view[offset : offset + total_length],
                        validate=False,
                        length=msg_length,
                    )
                    # message.timestamp = time()
                    if message.timestamp:
                        receive_latency = time() - message.timestamp
                        if self._metrics:
                            self._metrics.record_latency(receive_latency)

                    if message.is_heartbeat():
                        # Ignore heartbeat messages
                        offset += total_length
                        continue

                    # Handle chunk/normal message
                    if message.is_chunk:
                        reconstructed = await self._handle_chunk(message)
                        if reconstructed:
                            if self.config.auto_dispatch:
                                await self.dispatch_message(reconstructed)
                            elif self._message_queue:
                                await self._enqueue_message(reconstructed)
                    else:
                        if self.config.auto_dispatch:
                            await self.dispatch_message(message)
                        elif self._message_queue:
                            await self._enqueue_message(message)

                    offset += total_length
                    # print(f"Received message of type {message.message_type}, length {msg_length} bytes")
                    # print(f"Current buffer length: {len(persistent_buffer) - offset} bytes")
                    # print(f"Next offset: {offset}")
                    await asyncio.sleep(0)
                    # return

                except ValueError:
                    # Invalid prefix, advance by 1 byte
                    offset += 1
                    if self._metrics:
                        self._metrics.connection_errors += 1
                    await asyncio.sleep(0)
                    continue

            # Release the memoryview
            buffer_view.release()

            # Remove processed data from buffer
            if offset > 0:
                del persistent_buffer[:offset]

            await asyncio.sleep(0)

        except asyncio.CancelledError:
            pass
        except AttributeError:
            # Transport layer disconnected
            self._logger.log(
                "Transport layer disconnected, stopping receive loop.",
                Logger.WARNING,
            )
            self._running = False
            raise
        except RuntimeError as e:
            self._logger.critical(
                "Error in receive loop", exchange_id=self._id, error=str(e)
            )
            self._running = False
            raise e
        except Exception as e:
            # Catch broken pipe or connection reset errors
            if isinstance(
                e,
                (
                    ConnectionResetError,
                    BrokenPipeError,
                    ConnectionError,
                    ConnectionAbortedError,
                ),
            ):
                self._logger.error("Connection error in receive loop", error=str(e))
                self._running = False
                raise e
            # Avoid infinite loop if no receive callback is set
            if receive_callback is None:
                self._logger.debug("Receive callback is None, stopping receive loop.")
                self._running = False
                raise e

            self._logger.error(
                "Error in receive loop", exchange_id=self._id, error=str(e)
            )
            await asyncio.sleep(0)
            return

    async def _receive_loop(self):
        """
        Core loop for receiving and processing incoming messages.
        Handles chunk reassembly and dispatching to registered handlers.

        Network-level disconnect exceptions are swallowed at the loop
        boundary so the task does not surface "Task exception was never
        retrieved" - the connection layer is responsible for handling
        teardown; this loop just stops cleanly.
        """
        buffers: Dict[str, bytearray] = {}
        prefix_len = ProtocolMessage.prefix_lenght
        max_msg_size = self.config.max_chunk_size * 100

        try:
            while self._running:
                await asyncio.sleep(0)
                callbacks_snapshot = list(self._receive_callbacks.items())
                for tr_id, receive_callback in callbacks_snapshot:
                    if tr_id not in buffers:
                        buffers[tr_id] = bytearray()
                    await self._receive_logic(
                        receive_callback,
                        buffers[tr_id],
                        prefix_len,
                        max_msg_size,
                    )
                    await asyncio.sleep(0)
        except asyncio.CancelledError:
            raise
        except (
            ConnectionResetError,
            ConnectionAbortedError,
            BrokenPipeError,
            ConnectionError,
            OSError,
        ) as e:
            self._logger.log(
                f"Receive loop {self._id} ended on disconnect "
                f"(exc_type={type(e).__name__}, exc={e!r})",
                Logger.DEBUG,
            )
            self._running = False
            # Wake up a pending get_received_message(): None means closed.
            if self._message_queue is not None:
                self._message_queue.put_nowait(None)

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

        self._send_callbacks[effective_id] = send_callback
        self._receive_callbacks[effective_id] = receive_callback
        self._send_async[effective_id] = asyncio.iscoroutinefunction(send_callback)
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
        **kwargs,
    ):
        """Send a mouse event message."""
        message = self.builder.create_mouse_message(
            x, y, dx, dy, event, is_pressed, source=source, target=target, **kwargs
        )
        await self._send_message(message)

    async def send_keyboard_data(
        self,
        key: str,
        event: str,
        source: Optional[str] = None,
        target: Optional[str] = None,
    ):
        """Send a keyboard event message."""
        message = self.builder.create_keyboard_message(
            key, event, source=source, target=target
        )
        await self._send_message(message)

    async def send_clipboard_data(
        self,
        content: str,
        content_type: str = "text",
        source: Optional[str] = None,
        target: Optional[str] = None,
    ):
        """Send clipboard data message."""
        message = self.builder.create_clipboard_message(
            content, content_type, source=source, target=target
        )
        await self._send_message(message)

    async def send_file_data(
        self,
        command: str,
        data: Dict[str, Any],
        source: Optional[str] = None,
        target: Optional[str] = None,
    ):
        """Send file transfer message."""
        message = self.builder.create_file_message(
            command, data, source=source, target=target
        )
        await self._send_message(message)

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
    ):
        """Send a generic command message."""
        message = self.builder.create_command_message(
            command, params, source=source, target=target
        )
        await self._send_message(message)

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
        server_uid: Optional[str] = None,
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
            server_uid=server_uid,
            monitors=monitors,
            capabilities=capabilities,
        )
        await self._send_message(message)

    async def send_stream_type_message(
        self,
        stream_type: int,
        source: Optional[str] = None,
        target: Optional[str] = None,
        **kwargs,
    ):
        """Send stream type message."""

        if stream_type == StreamType.MOUSE:
            await self.send_mouse_data(source=source, target=target, **kwargs)
            return
        elif stream_type == StreamType.KEYBOARD:
            await self.send_keyboard_data(source=source, target=target, **kwargs)
            return
        elif stream_type == StreamType.CLIPBOARD:
            await self.send_clipboard_data(source=source, target=target, **kwargs)
            return
        elif stream_type == StreamType.FILE:
            await self.send_file_data(source=source, target=target, **kwargs)
            return
        elif stream_type == StreamType.COMMAND:
            await self.send_command_message(source=source, target=target, **kwargs)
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

    async def _send_message(self, message: ProtocolMessage):
        """
        Internal method to send a message via the transport layer.
        If multicast is enabled, sends via all configured transports.
        Handles automatic chunking if enabled.

        In multicast mode, ``message.target`` is treated as a routing key:
        when it matches a configured ``tr_id`` the send is unicast to
        that peer only. Targets that don't match any tr_id fall back to
        broadcast (legacy semantics for routes that label the wire with
        a peer-defined string like ``"server"``).
        """
        # Cycle through all send callbacks
        callback_snapshot = list(self._send_callbacks.items())
        # Guard against a silent drop
        if not callback_snapshot:
            raise MissingTransportError(
                "Transport layer not configured (no send callbacks). "
                "Call set_transport() first."
            )
        if self.config.multicast and message.target:
            matched = [(tr, cb) for tr, cb in callback_snapshot if tr == message.target]
            if matched:
                callback_snapshot = matched
        for tr_id, send_callback in callback_snapshot:  # Round-robin
            if not send_callback:
                raise MissingTransportError(
                    "Transport layer not configured. Call set_transport() first."
                )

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
