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
import time
from typing import Optional, Callable

from model.client import ClientObj
from model.connection import StreamWrapper
from network.protocol.message import MessageType, ProtocolMessage


class CallbackError(Exception):
    """Custom exception for callback invocation errors."""

    pass


class BaseConnectionHandler:
    """
    Base class for connection handlers.
    """

    # A peer that sends nothing on its command stream for this long is gone.
    # Never less than three heartbeats, for a long configured interval.
    MIN_SILENCE_TIMEOUT = 5.0
    heartbeat_interval: float

    @property
    def silence_timeout(self) -> float:
        return max(self.MIN_SILENCE_TIMEOUT, 3 * self.heartbeat_interval)

    @staticmethod
    def _heartbeat_frame(source: str) -> bytes:
        return ProtocolMessage(
            message_type=MessageType.HEARTBEAT,
            source=source,
            payload={},
            timestamp=time.time(),
            sequence_id=0,
        ).to_bytes()

    @staticmethod
    def _write_heartbeat(writer: "StreamWrapper.StreamWriter", frame: bytes) -> None:
        """Write FRAME without waiting for the peer.

        Skipped while earlier data is still pending: the peer has data in
        flight already, and one more frame would only grow the buffer.
        """
        if writer.pending() == 0:
            writer.write_nowait(frame)

    @staticmethod
    async def _invoke_callback(
        callback: Optional[Callable],
        client: Optional["ClientObj"],
        **kwargs,
    ):
        """
        Invokes a provided callback function with the given client and streams. If the callback
        is a coroutine function, it will be awaited; otherwise, it will be executed
        synchronously.

        Args:
            callback (Optional[Callable]): A function to process the client and streams.
                Can be a coroutine or a standard function.
            client (ClientObj): The client object to pass to the callback.
            streams (list[int]): A list of stream identifiers to pass to the callback.

        Raises:
            CallbackError: If an exception occurs during the execution of the callback.
        """
        if not callback:
            return

        try:
            if asyncio.iscoroutinefunction(callback):
                await callback(client, **kwargs)
            else:
                callback(client, **kwargs)
        except Exception as e:
            raise CallbackError(f"{e}") from e

    async def handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ):
        """
        Handle a new connection.

        Args:
            reader (asyncio.StreamReader): The stream reader for the connection.
            writer (asyncio.StreamWriter): The stream writer for the connection.
        """
        raise NotImplementedError("handle_connection must be implemented by subclasses")
