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
"""A framed server stream opens and closes a session with each target."""

from typing import Optional

from event import BusEventType, ClientConnectedEvent, ClientDisconnectedEvent
from event.bus import AsyncEventBus
from model.client import ClientsManager
from network.stream import StreamType
from network.stream.handler.server import UnidirectionalStreamHandler
from tests.unit.test_server_stream_fanin import (
    Peer,
    activate,
    connections_of,
    wait_until,
)


class FakeFraming:
    def __init__(self, opening: Optional[dict] = None):
        self._opening = opening or {"op": "enter"}
        self.is_open = False

    def opening(self):
        self.is_open = True
        return self._opening

    def closing(self):
        self.is_open = False
        return {"op": "leave"}


def ops(peer: Peer) -> list[str]:
    return [m.payload.get("op") for m in peer.writer.messages()]


async def framed_stream(*peers: Peer, framing=None):
    bus = AsyncEventBus()
    clients = ClientsManager()
    for p in peers:
        clients.add_client(p.client)
    handler = UnidirectionalStreamHandler(
        stream_type=StreamType.KEYBOARD,
        clients=clients,
        connections=connections_of(*peers),
        event_bus=bus,
        handler_id="TestKeyboard",
    )
    handler.set_framing(framing or FakeFraming())
    await handler.start()
    return bus, handler


def keyboard_peers(*uids: str) -> list[Peer]:
    return [Peer(uid, StreamType.KEYBOARD, "right") for uid in uids]


async def test_a_new_target_gets_the_opening_first():
    (a,) = keyboard_peers("a")
    bus, handler = await framed_stream(a)
    try:
        await activate(bus, "a")
        await handler.send({"op": "key"})
        assert await wait_until(lambda: len(a.writer.frames) >= 2)
        assert ops(a) == ["enter", "key"]
    finally:
        await handler.stop()


async def test_a_switch_closes_the_old_target_and_opens_the_new():
    a, b = keyboard_peers("a", "b")
    bus, handler = await framed_stream(a, b)
    try:
        await activate(bus, "a")
        assert await wait_until(lambda: ops(a) == ["enter"])
        await activate(bus, "b")
        assert await wait_until(lambda: ops(b) == ["enter"])
        assert ops(a) == ["enter", "leave"]
    finally:
        await handler.stop()


async def test_return_to_server_closes_the_session():
    (a,) = keyboard_peers("a")
    bus, handler = await framed_stream(a)
    try:
        await activate(bus, "a")
        assert await wait_until(lambda: ops(a) == ["enter"])
        await activate(bus, None)
        assert ops(a) == ["enter", "leave"]
    finally:
        await handler.stop()


async def test_a_gone_target_closes_the_session_at_once():
    (a,) = keyboard_peers("a")
    framing = FakeFraming()
    bus, handler = await framed_stream(a, framing=framing)
    try:
        await activate(bus, "a")
        assert await wait_until(lambda: ops(a) == ["enter"])
        await bus.dispatch(
            BusEventType.CLIENT_DISCONNECTED, ClientDisconnectedEvent(client_uid="a")
        )
        assert not framing.is_open
        # Back again: the new connection starts with a fresh session.
        await bus.dispatch(
            BusEventType.CLIENT_CONNECTED, ClientConnectedEvent(client_uid="a")
        )
        await activate(bus, "a")
        assert await wait_until(lambda: len(ops(a)) >= 2)
        assert ops(a) == ["enter", "enter"]
    finally:
        await handler.stop()


async def test_stop_closes_the_session():
    (a,) = keyboard_peers("a")
    bus, handler = await framed_stream(a)
    await activate(bus, "a")
    assert await wait_until(lambda: ops(a) == ["enter"])
    await handler.stop()
    assert ops(a) == ["enter", "leave"]


async def test_a_session_is_closed_once():
    (a,) = keyboard_peers("a")
    bus, handler = await framed_stream(a)
    try:
        await activate(bus, "a")
        assert await wait_until(lambda: ops(a) == ["enter"])
        await activate(bus, None)
        await activate(bus, None)
        await handler.stop()
        assert ops(a) == ["enter", "leave"]
    finally:
        await handler.stop()
