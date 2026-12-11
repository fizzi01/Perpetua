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
"""Client receive streams and the client's active state."""

import asyncio

from event import BusEventType, ClientActiveEvent
from event.bus import AsyncEventBus
from model.client import ClientObj, ClientsManager
from network.connection.streams import ClientConnection, Connections, StreamWrapper
from network.data import SERVER_PEER_ID
from network.protocol.message import MessageBuilder, MessageType
from network.stream import StreamType
from network.stream.handler.client import UnidirectionalStreamHandler
from tests.unit.test_server_stream_fanin import FakeWriter, wait_until

BUILDER = MessageBuilder()


async def receiver(active_only: bool):
    reader = asyncio.StreamReader()
    bus = AsyncEventBus()
    clients = ClientsManager(client_mode=True)
    clients.add_client(ClientObj(is_connected=True, screen_position="right"))
    conn = ClientConnection(("server", 0))
    conn.add_stream(StreamType.KEYBOARD, stream=StreamWrapper(reader, FakeWriter()))
    handler = UnidirectionalStreamHandler(
        stream_type=StreamType.KEYBOARD,
        clients=clients,
        connections=Connections({SERVER_PEER_ID: conn}),
        event_bus=bus,
        sender=False,
        active_only=active_only,
    )
    got = []

    async def on(message):
        got.append(message.payload["n"])

    handler.register_receive_callback(on, MessageType.KEYBOARD)
    await handler.start()
    await bus.dispatch(BusEventType.CLIENT_ACTIVE, ClientActiveEvent(client_uid=""))
    return reader, bus, handler, got


def feed(reader, n: int) -> None:
    reader.feed_data(BUILDER.create_keyboard_message({"n": n}).to_bytes())


async def test_without_active_only_it_keeps_reading_while_inactive():
    reader, bus, handler, got = await receiver(active_only=False)
    try:
        feed(reader, 1)
        assert await wait_until(lambda: got == [1])
        await bus.dispatch(BusEventType.CLIENT_INACTIVE, None)
        feed(reader, 2)
        # Read now, not replayed at the next activation.
        assert await wait_until(lambda: got == [1, 2])
    finally:
        await handler.stop()


async def test_with_active_only_it_stops_reading_while_inactive():
    reader, bus, handler, got = await receiver(active_only=True)
    try:
        feed(reader, 1)
        assert await wait_until(lambda: got == [1])
        await bus.dispatch(BusEventType.CLIENT_INACTIVE, None)
        feed(reader, 2)
        assert not await wait_until(lambda: len(got) > 1, timeout=0.1)
    finally:
        await handler.stop()
