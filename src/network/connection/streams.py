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
from typing import Tuple, Dict, Optional

from network.stream import StreamType


class StreamWrapper:
    """
    Wraps an asyncio StreamReader and StreamWriter pair.
    """

    class StreamReader:
        """
        Wrapper for asyncio StreamReader.
        """

        def __init__(self, reader: asyncio.StreamReader):
            self._reader: asyncio.StreamReader = reader
            self.last_data = 0.0  # monotonic time of the last read with data

        async def recv(self, size: int) -> bytes:
            return await self._reader.read(size)

        async def _recv_marked(self, size: int) -> bytes:
            data = await self._reader.read(size)
            if data:
                self.last_data = time.monotonic()
            return data

        def mark_reads(self) -> None:
            """Keep ``last_data`` up to date from now on.

            Only the stream that tells whether the peer is alive does this:
            the others keep the plain ``recv``. Takes effect for callables
            taken from ``recv`` after this call.
            """
            self.last_data = time.monotonic()
            self.recv = self._recv_marked

        def close(self):
            self._reader.feed_eof()

        def is_closed(self) -> bool:
            return self._reader.at_eof()

    class StreamWriter:
        """
        Wrapper for asyncio StreamWriter.
        """

        # Longest wait for the peer to take what is still buffered on close.
        CLOSE_TIMEOUT = 1.0

        def __init__(self, writer: asyncio.StreamWriter):
            self._writer: asyncio.StreamWriter = writer

        async def send(self, data: bytes):
            self._writer.write(data)
            await self._writer.drain()

        def write_nowait(self, data: bytes) -> None:
            """Buffer DATA without waiting for the peer to read it."""
            self._writer.write(data)

        def pending(self) -> int:
            """Bytes written but not yet handed to the kernel."""
            return self._writer.transport.get_write_buffer_size()

        async def close(self):
            try:
                self._writer.close()
                # Shielded: a timeout must not cancel the protocol's close
                # future, or every later wait_closed() would raise.
                await asyncio.wait_for(
                    asyncio.shield(self._writer.wait_closed()), self.CLOSE_TIMEOUT
                )
            except asyncio.TimeoutError:
                # The peer does not take what is left: drop it.
                self._writer.transport.abort()
            except (
                BrokenPipeError,
                ConnectionResetError,
                ConnectionAbortedError,
                OSError,
            ):
                # If the connection is already closed, we can ignore the error
                pass

        async def is_closed(self) -> bool:
            """
            Returns True if the writer is closing or closed.

            Previously this method issued a zero-byte write+drain as a liveness
            probe, but that triggers a real protocol flush on every heartbeat.
            The transport's own `is_closing()` is sufficient - heartbeats are
            sent separately and surface actual disconnections.
            """
            return self._writer.is_closing()

        def get_sockname(self) -> Tuple[str, int]:
            return self._writer.get_extra_info("sockname", default=None)

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = self.StreamReader(reader)
        self.writer = self.StreamWriter(writer)

    def get_reader(self) -> "StreamWrapper.StreamReader":
        return self.reader

    def get_reader_call(self):
        """
        Retrieves the callable function associated with the `recv` method of the
        reader attribute.

        Returns:
            Callable: A callable function that represents the `recv` method of
            the reader attribute.
        """
        return self.reader.recv

    def get_writer(self) -> "StreamWrapper.StreamWriter":
        return self.writer

    def get_writer_call(self):
        """
        Gets the callable method of the writer object to send data.

        The method serves as an interface to retrieve the `send` method
        from the `writer` attribute. It enables the calling of the writer’s
        `send` function for dispatching data.

        Returns:
            Callable: The `send` method of the writer object.
        """
        return self.writer.send

    async def close(self):
        """
        Close both the reader and writer streams.
        """
        await self.writer.close()
        self.reader.close()

    async def is_open(self) -> bool:
        """
        Check if the writer is still open.
        """
        return not await self.writer.is_closed()

    def get_sockname(self) -> Tuple[str, int]:
        """
        Get the socket name (address) of the writer.

        Returns:
            Tuple[str, int]: The socket name as a tuple (host, port). If the socket name is not available,
            returns ("", 0).
        """
        info = self.writer.get_sockname()
        return info if info else ("", 0)


class ClientConnection:
    """
    Represents a client connection managing multiple streams.

    This class provides functionality to manage streams associated
    with a client connection. Streams can be added, retrieved, or
    checked for availability based on their type. Additionally, this
    class handles determining if the connection is still open and
    ensures proper cleanup of streams when necessary. Intended for
    use in asynchronous network-based applications.

    Attributes:
        client_addr (Tuple[str, int]): The address of the client in
            the form of a tuple containing the host and port.
        wrappers (Dict[int, StreamWrapper]): A dictionary mapping
            stream types to their associated StreamWrapper instances.
        _is_closed (bool): Indicates whether the client connection
            has been closed.
    """

    # The stream whose reads tell that the peer is alive.
    LIVENESS_STREAM = StreamType.COMMAND

    def __init__(self, client_addr: Tuple[str, int]):
        self.client_addr = client_addr
        self.wrappers: Dict[int, StreamWrapper] = {}
        self._is_closed = False

    def add_stream(
        self,
        stream_type: int,
        reader: Optional[asyncio.StreamReader] = None,
        writer: Optional[asyncio.StreamWriter] = None,
        stream: Optional[StreamWrapper] = None,
    ) -> None:
        """
        Add a stream of the given type. If a stream is already present, it will be replaced.

        Args:
            stream_type (int): The type of the stream
            reader (Optional[asyncio.StreamReader]): The StreamReader for the stream
            writer (Optional[asyncio.StreamWriter]): The StreamWriter for the stream
            stream (Optional[StreamWrapper]): The StreamWrapper for the stream

        Raises:
            ValueError: If neither stream nor both reader and writer are provided
        """
        if stream:
            self.wrappers[stream_type] = stream
        elif reader and writer:
            self.wrappers[stream_type] = StreamWrapper(reader, writer)
        else:
            raise ValueError("Either stream or both reader and writer must be provided")
        if stream_type == self.LIVENESS_STREAM:
            self.wrappers[stream_type].get_reader().mark_reads()

    def silent_for(self, now: float) -> float:
        """Seconds up to NOW (monotonic) without data from the peer."""
        stream = self.wrappers.get(self.LIVENESS_STREAM)
        if stream is None:
            return float("inf")
        return now - stream.get_reader().last_data

    def get_reader(self, stream_type: int) -> Optional[StreamWrapper.StreamReader]:
        """
        Get reader for stream type

        Args:
            stream_type (int): The type of the stream

        Returns:
            Optional[StreamWrapper.StreamReader]: The StreamReader if exists, else None
        """
        st = self.wrappers.get(stream_type)
        return st.get_reader() if st else None

    def get_writer(self, stream_type: int) -> Optional[StreamWrapper.StreamWriter]:
        """
        Get writer for stream type

        Args:
            stream_type (int): The type of the stream

        Returns:
            Optional[StreamWrapper.StreamWriter]: The StreamWriter if exists, else None
        """
        st = self.wrappers.get(stream_type)
        return st.get_writer() if st and st.get_writer() else None

    def get_stream(self, stream_type: int) -> Optional[StreamWrapper]:
        """Get both reader and writer for stream type"""
        return self.wrappers.get(stream_type)

    def has_stream(self, stream_type: int) -> bool:
        """Check if stream type exists"""
        return stream_type in self.wrappers

    def get_available_stream_types(self) -> list[int]:
        """Get list of available stream types"""
        return list(self.wrappers.keys())

    async def is_open(self) -> bool:
        """
        Check if connection is still open by checking if any writer is not closing.

        Returns:
            True if at least one stream is open
        """
        # If no streams exist, return False
        if not self.wrappers:
            return False

        # Check if any writer is not closing
        for stream in self.wrappers.values():
            if await stream.is_open():
                return True

        return False

    # def close(self):
    #     """Close all streams"""
    #     for writer in self.writers.values():
    #         if writer and not writer.is_closing():
    #             writer.close()
    #
    #     for reader in self.readers.values():
    #         if reader:
    #             reader.feed_eof()

    async def wait_closed(self):
        """
        Closes all open streams and marks the connection as closed.

        This asynchronous method ensures that all stream wrappers are properly
        closed before marking the connection as closed. It collects the closing
        tasks for all active streams and waits for their completion. Once all
        tasks are finished or if there are no active streams, it clears the
        stream wrappers and updates the internal state to indicate that the
        connection is closed.

        Raises:
            Exception: If an error occurs while closing any of the streams, an
                exception is raised with additional context.
        """
        if self._is_closed:
            return

        try:
            tasks = []
            for stream in self.wrappers.values():
                tasks.append(stream.close())

            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

                self.wrappers.clear()

            self._is_closed = True
        except asyncio.CancelledError:
            pass
        except Exception as e:
            raise Exception(f"Error while closing connection ({e})") from e


# Open connections by peer id: the device id on the server, SERVER_PEER_ID on
# the client. The service creates one and shares it: the connection handler
# writes it, the stream handlers read it.
Connections = dict[str, ClientConnection]
