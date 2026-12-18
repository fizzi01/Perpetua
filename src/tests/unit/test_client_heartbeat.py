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

"""The client heartbeat: it goes on the command stream only, never waits on
the server, and a silent server means disconnection."""

import asyncio
import time

import pytest

from network.connection.client import ConnectionHandler as ClientHandler
from network.connection.streams import Connections
from network.data import SERVER_PEER_ID
from network.stream import StreamType

INTERVAL = 0.01
# Wide enough for a CI runner that stalls the loop for a while.
SILENCE = 1.0


class FakeWriter:
    """Records writes. A stuck one never takes data: it piles up pending."""

    def __init__(self, stuck: bool = False):
        self.stuck = stuck
        self.writes = 0
        self.closed = False
        self._pending = 0

    async def send(self, data: bytes) -> None:
        self.writes += 1
        if self.stuck:
            await asyncio.Event().wait()

    def write_nowait(self, data: bytes) -> None:
        self.writes += 1
        if self.stuck:
            self._pending += len(data)

    def pending(self) -> int:
        return self._pending

    async def close(self) -> None:
        self.closed = True

    async def is_closed(self) -> bool:
        return self.closed


class FakeReader:
    def __init__(self):
        self.ended = False

    def is_closed(self) -> bool:
        return self.ended


class FakeConnection:
    """Streams to the server; LAST is when its command stream last read data."""

    def __init__(self, streams, stuck=()):
        self.writers = {s: FakeWriter(s in stuck) for s in streams}
        self.readers = {s: FakeReader() for s in streams}
        self.last = time.monotonic()
        self.closed = False

    async def is_open(self) -> bool:
        return not self.closed

    def has_stream(self, stream_type) -> bool:
        return stream_type in self.writers

    def get_reader(self, stream_type):
        return self.readers.get(stream_type)

    def get_writer(self, stream_type):
        return self.writers.get(stream_type)

    def silent_for(self, now: float) -> float:
        return now - self.last

    async def wait_closed(self) -> None:
        self.closed = True


class FakeClient:
    is_connected = True


class FakeClients:
    def update_client(self, client):
        pass


DATA = (StreamType.MOUSE, StreamType.KEYBOARD, StreamType.CLIPBOARD)


@pytest.fixture
def heartbeat():
    """Run the client heartbeat over CONN; yields what it recorded."""
    tasks = []

    async def start(conn: FakeConnection):
        seen = {"disconnected": 0, "reopened": [], "connections": Connections()}

        def disconnected(client):
            seen["disconnected"] += 1

        handler = ClientHandler(
            heartbeat_interval=INTERVAL,
            clients=FakeClients(),
            connections=seen["connections"],
            open_streams=[s for s in DATA if conn.has_stream(s)],
            disconnected_callback=disconnected,
        )
        handler.MIN_SILENCE_TIMEOUT = SILENCE
        handler.STREAM_CONN_DELAY_GUARD = 0

        async def reopen(streams):
            seen["reopened"].append(list(streams))
            return True

        handler._open_additional_streams = reopen
        handler._command_stream = conn
        handler.connections[SERVER_PEER_ID] = conn
        handler._client_obj = FakeClient()
        handler._running = handler._connected = True
        tasks.append((handler, asyncio.ensure_future(handler._heartbeat_loop())))
        return seen

    yield start
    for handler, task in tasks:
        handler._running = False
        task.cancel()


async def server_talks(conn: FakeConnection, seconds: float) -> None:
    """The server sends something on the command stream every interval."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        conn.last = time.monotonic()
        await asyncio.sleep(INTERVAL)


async def test_a_server_that_does_not_read_does_not_stop_the_heartbeat(heartbeat):
    conn = FakeConnection((StreamType.COMMAND, *DATA), stuck=(StreamType.COMMAND,))
    seen = await heartbeat(conn)
    await server_talks(conn, 0.05)
    # The loop goes on: it still notices a stream that closes.
    conn.readers[StreamType.MOUSE].ended = True
    await server_talks(conn, 0.1)
    assert [StreamType.MOUSE] in seen["reopened"]


async def test_nothing_more_is_written_while_data_is_pending(heartbeat):
    conn = FakeConnection((StreamType.COMMAND, *DATA), stuck=(StreamType.COMMAND,))
    await heartbeat(conn)
    await server_talks(conn, 0.3)
    assert conn.writers[StreamType.COMMAND].writes == 1


async def test_the_heartbeat_goes_on_the_command_stream_even_alone(heartbeat):
    conn = FakeConnection((StreamType.COMMAND,))
    await heartbeat(conn)
    await server_talks(conn, 0.3)
    assert conn.writers[StreamType.COMMAND].writes >= 3


async def test_no_heartbeat_on_the_data_streams(heartbeat):
    conn = FakeConnection((StreamType.COMMAND, *DATA))
    await heartbeat(conn)
    await server_talks(conn, 0.3)
    assert [conn.writers[s].writes for s in DATA] == [0, 0, 0]


async def test_a_closed_stream_without_heartbeat_is_still_reopened(heartbeat):
    conn = FakeConnection((StreamType.COMMAND, *DATA))
    seen = await heartbeat(conn)
    conn.readers[StreamType.MOUSE].ended = True
    await server_talks(conn, 0.1)
    assert [StreamType.MOUSE] in seen["reopened"]


async def test_a_silent_server_means_disconnection(heartbeat):
    conn = FakeConnection((StreamType.COMMAND, *DATA))
    seen = await heartbeat(conn)
    await asyncio.sleep(SILENCE * 2.5)
    assert seen["disconnected"] == 1
    assert conn.closed


async def test_a_disconnection_leaves_no_connection_behind(heartbeat):
    conn = FakeConnection((StreamType.COMMAND, *DATA))
    seen = await heartbeat(conn)
    await asyncio.sleep(SILENCE * 2.5)
    assert seen["disconnected"] == 1
    assert seen["connections"] == {}


async def test_a_server_that_talks_keeps_the_connection(heartbeat):
    conn = FakeConnection((StreamType.COMMAND, *DATA))
    seen = await heartbeat(conn)
    await server_talks(conn, SILENCE * 2.5)
    assert seen["disconnected"] == 0
