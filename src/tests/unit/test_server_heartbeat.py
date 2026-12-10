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

"""The server heartbeat: one client never stalls it for the others, and a
client silent on its command stream is disconnected."""

import asyncio
import time

import pytest

from network.connection.server import ConnectionHandler as ServerHandler
from network.connection.streams import Connections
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
    def is_closed(self) -> bool:
        return False


class FakeConnection:
    """Streams of one client; LAST is when its command stream last read data."""

    def __init__(self, streams, stuck: bool = False):
        self.writers = {s: FakeWriter(stuck) for s in streams}
        self.last = time.monotonic()
        self.closed = False

    async def is_open(self) -> bool:
        return not self.closed

    def get_stream(self, stream_type):
        return self.writers.get(stream_type)

    def get_reader(self, stream_type):
        return FakeReader() if stream_type in self.writers else None

    def get_writer(self, stream_type):
        return self.writers.get(stream_type)

    def get_available_stream_types(self):
        return list(self.writers)

    def silent_for(self, now: float) -> float:
        return now - self.last

    async def wait_closed(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(self, uid, conn):
        self.uid = uid
        self.is_connected = True
        self.conn = conn

    def get_net_id(self):
        return self.uid

    def set_last_connection(self):
        pass


class FakeClients:
    def __init__(self, *clients):
        self.clients = list(clients)

    def get_clients(self):
        return self.clients

    def update_client(self, client):
        pass


STREAMS = (StreamType.COMMAND, StreamType.MOUSE, StreamType.CLIPBOARD)


@pytest.fixture
def heartbeat():
    """Run the server heartbeat over the given clients.

    Yields the disconnections and the open connections by uid.
    """
    tasks = []

    async def start(*clients):
        disconnected = []
        connections = Connections({c.uid: c.conn for c in clients})
        handler = ServerHandler(
            heartbeat_interval=INTERVAL,
            allowlist=FakeClients(*clients),
            connections=connections,
            disconnected_callback=lambda client, streams: disconnected.append(
                client.uid
            ),
        )
        handler.MIN_SILENCE_TIMEOUT = SILENCE
        handler._running = True
        tasks.append((handler, asyncio.ensure_future(handler._heartbeat_loop())))
        return disconnected, connections

    yield start
    for handler, task in tasks:
        handler._running = False
        task.cancel()


async def keep_talking(conn: FakeConnection, seconds: float) -> None:
    """The client sends something on its command stream every interval."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        conn.last = time.monotonic()
        await asyncio.sleep(INTERVAL)


async def test_a_stuck_client_does_not_stop_the_heartbeat_of_the_others(heartbeat):
    stuck = FakeConnection(STREAMS, stuck=True)
    fine = FakeConnection(STREAMS)
    await heartbeat(FakeClient("stuck", stuck), FakeClient("fine", fine))
    await asyncio.sleep(0.3)
    assert fine.writers[StreamType.MOUSE].writes >= 3


async def test_nothing_more_is_written_while_data_is_pending(heartbeat):
    stuck = FakeConnection(STREAMS, stuck=True)
    await heartbeat(FakeClient("stuck", stuck))
    await asyncio.sleep(0.3)
    assert stuck.writers[StreamType.MOUSE].writes == 1


async def test_the_heartbeat_also_goes_on_the_command_stream(heartbeat):
    fine = FakeConnection(STREAMS)
    await heartbeat(FakeClient("fine", fine))
    await asyncio.sleep(0.3)
    assert fine.writers[StreamType.COMMAND].writes >= 3


async def test_a_client_silent_on_its_command_stream_is_disconnected(heartbeat):
    silent = FakeConnection(STREAMS)
    talking = FakeConnection(STREAMS)
    disconnected, _ = await heartbeat(
        FakeClient("silent", silent), FakeClient("talking", talking)
    )
    await keep_talking(talking, SILENCE * 2.5)
    assert disconnected == ["silent"]
    assert silent.closed and not talking.closed


async def test_a_client_that_talks_only_on_the_command_stream_stays(heartbeat):
    only_command = FakeConnection((StreamType.COMMAND,))
    disconnected, _ = await heartbeat(FakeClient("c", only_command))
    await keep_talking(only_command, SILENCE * 2.5)
    assert disconnected == []


async def test_a_disconnected_client_leaves_the_open_connections(heartbeat):
    silent = FakeConnection(STREAMS)
    talking = FakeConnection(STREAMS)
    disconnected, connections = await heartbeat(
        FakeClient("silent", silent), FakeClient("talking", talking)
    )
    await keep_talking(talking, SILENCE * 2.5)
    assert disconnected == ["silent"]
    assert connections == {"talking": talking}


def test_silence_waits_at_least_three_heartbeats():
    assert ServerHandler(heartbeat_interval=1).silence_timeout == 5
    assert ServerHandler(heartbeat_interval=4).silence_timeout == 12
