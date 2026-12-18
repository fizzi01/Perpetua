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

"""Server streams hear every client; COMMAND still talks to the driven one."""

import asyncio
import time
from typing import Optional

from event import (
    ActiveScreenChangedEvent,
    BusEventType,
    ClientConnectedEvent,
    ClientDisconnectedEvent,
    ClientStreamReconnectedEvent,
    CommandEvent,
    CrossScreenCommandEvent,
    MouseEvent,
)
from event.bus import AsyncEventBus
from model.client import ClientObj, ClientsManager
from model.monitor import MonitorInfo
from network.connection.streams import ClientConnection, Connections, StreamWrapper
from network.protocol.message import MessageBuilder, MessageType, ProtocolMessage
from network.stream import StreamType
from network.stream.handler.server import (
    BidirectionalStreamHandler,
    MulticastStreamHandler,
    UnidirectionalStreamHandler,
)

BUILDER = MessageBuilder()


class FakeWriter:
    def __init__(self):
        self.frames: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.frames.append(bytes(data))

    async def drain(self) -> None:
        return None

    def is_closing(self) -> bool:
        return False

    def messages(self) -> list[ProtocolMessage]:
        return [ProtocolMessage.from_bytes(f) for f in self.frames]


class Peer:
    """A connected client with one stream backed by memory."""

    def __init__(
        self,
        uid: str,
        stream_type: int,
        position: str,
        writer: Optional[FakeWriter] = None,
    ):
        self.reader = asyncio.StreamReader()
        self.writer = writer or FakeWriter()
        self.conn = ClientConnection((uid, 0))
        self.conn.add_stream(
            stream_type, stream=StreamWrapper(self.reader, self.writer)
        )
        self.client = ClientObj(uid=uid, is_connected=True, screen_position=position)

    def say(self, command: str, to: str = "server", **params) -> None:
        self.reader.feed_data(
            BUILDER.create_command_message(
                command, params, source=self.client.uid, target=to
            ).to_bytes()
        )


def connections_of(*peers: Peer) -> Connections:
    return Connections({p.client.uid: p.conn for p in peers})


async def wait_until(predicate, timeout: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.002)
    return predicate()


async def command_stream(*peers: Peer):
    bus = AsyncEventBus()
    clients = ClientsManager()
    for p in peers:
        clients.add_client(p.client)
    handler = BidirectionalStreamHandler(
        stream_type=StreamType.COMMAND,
        clients=clients,
        connections=connections_of(*peers),
        event_bus=bus,
        handler_id="TestCommand",
        do_cleanup=False,
    )
    got: list[tuple[str, str]] = []

    async def on_command(message):
        got.append((message.source, message.payload["command"]))

    handler.register_receive_callback(on_command, MessageType.COMMAND)
    await handler.start()
    for p in peers:
        await bus.dispatch(
            BusEventType.CLIENT_CONNECTED, ClientConnectedEvent(client_uid=p.client.uid)
        )
    return bus, handler, got


async def activate(bus, uid):
    await bus.dispatch(
        BusEventType.ACTIVE_SCREEN_CHANGED, ActiveScreenChangedEvent(active_screen=uid)
    )


async def test_command_from_a_client_never_activated_arrives():
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, got = await command_stream(a, b)
    try:
        await activate(bus, "a")
        await asyncio.sleep(0.3)
        b.say(CommandEvent.CLIENT_MONITORS_UPDATE)
        assert await wait_until(lambda: got == [("b", "client_monitors_update")])
    finally:
        await handler.stop()


async def test_commands_from_every_client_arrive_after_return_to_server():
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, got = await command_stream(a, b)
    try:
        await activate(bus, "a")
        await activate(bus, "b")
        await activate(bus, None)
        # A real user stays a while: no read on "a" may still be pending.
        await asyncio.sleep(0.3)
        a.say(CommandEvent.CLIENT_MONITORS_UPDATE)
        b.say(CommandEvent.CLIENT_MONITORS_UPDATE)
        assert await wait_until(lambda: len(got) == 2)
        assert sorted(got) == [
            ("a", "client_monitors_update"),
            ("b", "client_monitors_update"),
        ]
    finally:
        await handler.stop()


async def test_sends_go_to_the_active_client_only():
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, _ = await command_stream(a, b)
    try:
        await activate(bus, "b")
        await handler.send(CrossScreenCommandEvent(target="b", x=1, y=2))
        assert await wait_until(lambda: b.writer.frames)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert a.writer.frames == []
    (sent,) = b.writer.messages()
    assert sent.payload["command"] == CommandEvent.CROSS_SCREEN
    assert sent.target == "right"  # legacy wire label, unchanged


async def test_a_send_after_a_switch_goes_to_the_new_client():
    # The sender is already waiting for a message when the switch happens.
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, _ = await command_stream(a, b)
    try:
        await activate(bus, "a")
        await asyncio.sleep(0.05)
        await activate(bus, "b")
        await handler.send(CrossScreenCommandEvent(target="b", x=1, y=2))
        assert await wait_until(lambda: b.writer.frames)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert a.writer.frames == []
    assert b.writer.messages()[0].target == "right"


async def test_return_to_server_keeps_talking_to_the_last_client():
    # FORCE_SCREEN_CHANGE is sent right after the switch back to the server.
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, _ = await command_stream(a, b)
    try:
        await activate(bus, "a")
        await activate(bus, None)
        for _ in range(2):
            await handler.send(CommandEvent(command=CommandEvent.FORCE_SCREEN_CHANGE))
        assert await wait_until(lambda: len(a.writer.frames) == 2)
    finally:
        await handler.stop()

    assert b.writer.frames == []


async def test_a_disconnected_client_does_not_silence_the_others():
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, got = await command_stream(a, b)
    try:
        await activate(bus, "a")
        a.reader.feed_eof()
        await bus.dispatch(
            BusEventType.CLIENT_DISCONNECTED, ClientDisconnectedEvent(client_uid="a")
        )
        b.say(CommandEvent.CLIENT_MONITORS_UPDATE)
        assert await wait_until(lambda: got == [("b", "client_monitors_update")])
    finally:
        await handler.stop()


async def test_a_rebuilt_record_still_reaches_the_connected_client():
    # Reloading the config replaces every record with a new object: the open
    # streams belong to the device, not to the object.
    b = Peer("b", StreamType.MOUSE, "right")
    bus, clients = AsyncEventBus(), ClientsManager()
    clients.add_client(b.client)
    handler = UnidirectionalStreamHandler(
        stream_type=StreamType.MOUSE,
        clients=clients,
        connections=connections_of(b),
        event_bus=bus,
        handler_id="TestMouse",
    )
    await handler.start()
    try:
        clients.update_client(
            ClientObj(uid="b", is_connected=True, screen_position="right")
        )
        await activate(bus, "b")
        await handler.send(MouseEvent(x=1, y=2, action=MouseEvent.MOVE_ACTION))
        assert await wait_until(lambda: b.writer.frames)
    finally:
        await handler.stop()


async def server_commands(*peers: Peer):
    """The server command stream and its handler, recording the bus."""
    from command import ServerCommandHandler

    bus, handler, _ = await command_stream(*peers)
    ServerCommandHandler(
        event_bus=bus, stream=handler, driven=lambda: handler.active_client_uid
    )
    seen: list[tuple[str, object]] = []

    def record(name, field):
        async def on(data):
            seen.append((name, getattr(data, field) if data is not None else None))

        return on

    for event_type, name, field in (
        (BusEventType.SCREEN_CHANGE_GUARD, "return", "client"),
        (BusEventType.CLIENT_MONITORS_UPDATED, "monitors", "client_uid"),
        (BusEventType.CLIENT_INPUT_CONSENT_CHANGED, "consent", "client_uid"),
        (BusEventType.CLIENT_ACTIVE, "active", "client_uid"),
        (BusEventType.CLIENT_INACTIVE, "inactive", "client_uid"),
        (BusEventType.CLIENT_TOPOLOGY_UPDATED, "topology", "server_bbox"),
    ):
        bus.subscribe(event_type, record(name, field))
    return bus, handler, seen


async def test_only_the_driven_client_returns_the_cursor():
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, seen = await server_commands(a, b)
    try:
        # Nobody driven yet: nobody steers.
        a.say(CommandEvent.CROSS_SCREEN, x=0, y=0)
        await asyncio.sleep(0.1)
        await activate(bus, "a")
        # b was driven before: its stale return must not steer the server.
        b.say(CommandEvent.CROSS_SCREEN, x=0, y=0)
        a.say(CommandEvent.CROSS_SCREEN, x=0, y=0)
        b.say(CommandEvent.CLIENT_INPUT_CONSENT, client_uid="b", state="granted")
        assert await wait_until(lambda: ("consent", "b") in seen)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert sorted(seen) == [("consent", "b"), ("return", "a")]


async def test_the_server_ignores_what_only_a_server_sends():
    a = Peer("a", StreamType.COMMAND, "left")
    bus, handler, seen = await server_commands(a)
    try:
        await activate(bus, "a")
        # Even the driven client can't switch screens or push a topology.
        a.say(CommandEvent.FORCE_SCREEN_CHANGE, force=True)
        a.say(CommandEvent.CLIENT_TOPOLOGY, edge_bindings=[], server_bbox=[0, 0, 1, 1])
        a.say(CommandEvent.CROSS_SCREEN, to="b", x=0, y=0)
        a.say(CommandEvent.CLIENT_INPUT_CONSENT, client_uid="a", state="granted")
        assert await wait_until(lambda: ("consent", "a") in seen)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert [
        name for name, _ in seen if name in ("active", "inactive", "topology")
    ] == []


async def test_a_client_cannot_report_for_another():
    a, b = Peer("a", StreamType.COMMAND, "left"), Peer("b", StreamType.COMMAND, "right")
    bus, handler, seen = await server_commands(a, b)
    monitor = MonitorInfo(
        monitor_id=0, min_x=0, min_y=0, max_x=800, max_y=600
    ).to_dict()
    try:
        # b claims to be a, in the frame and in the payload.
        b.reader.feed_data(
            BUILDER.create_command_message(
                CommandEvent.CLIENT_MONITORS_UPDATE,
                {"client_uid": "a", "monitors": [monitor]},
                source="a",
            ).to_bytes()
        )
        b.say(CommandEvent.CLIENT_INPUT_CONSENT, client_uid="a", state="granted")
        a.say(CommandEvent.CLIENT_INPUT_CONSENT, client_uid="a", state="denied")
        assert await wait_until(lambda: len(seen) == 3)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert sorted(seen) == [("consent", "a"), ("consent", "b"), ("monitors", "b")]


class _Stream:
    def register_receive_callback(self, callback, message_type):
        self.callback = callback


async def test_the_client_ignores_what_only_a_client_sends():
    from command import ClientCommandHandler

    bus = AsyncEventBus()
    stream = _Stream()
    ClientCommandHandler(event_bus=bus, stream=stream)
    seen = []

    async def on(data):
        seen.append(data)

    for event_type in BusEventType:
        bus.subscribe(event_type, on)
    for command, params, target in (
        (CommandEvent.CLIENT_MONITORS_UPDATE, {"monitors": []}, "server"),
        (CommandEvent.CLIENT_INPUT_CONSENT, {"state": "granted"}, "server"),
        (CommandEvent.CROSS_SCREEN, {"x": 0, "y": 0}, "server"),
    ):
        message = BUILDER.create_command_message(command, params, target=target)
        message.source = "server"  # as the exchange stamps it
        await stream.callback(message)

    assert seen == []


async def test_the_client_follows_what_the_server_sends():
    from command import ClientCommandHandler

    bus = AsyncEventBus()
    stream = _Stream()
    ClientCommandHandler(event_bus=bus, stream=stream)
    seen = []

    def record(event_type):
        async def on(data):
            seen.append(event_type)

        return on

    for event_type in (
        BusEventType.CLIENT_ACTIVE,
        BusEventType.CLIENT_INACTIVE,
        BusEventType.CLIENT_TOPOLOGY_UPDATED,
    ):
        bus.subscribe(event_type, record(event_type))
    for command, params, target in (
        (CommandEvent.CROSS_SCREEN, {"x": 0.5, "y": 0.5}, "me"),
        (CommandEvent.FORCE_SCREEN_CHANGE, {"force": True}, "me"),
        (CommandEvent.CLIENT_TOPOLOGY, {"edge_bindings": []}, "me"),
    ):
        message = BUILDER.create_command_message(command, params, target=target)
        message.source = "server"
        await stream.callback(message)

    assert seen == [
        BusEventType.CLIENT_ACTIVE,
        BusEventType.CLIENT_INACTIVE,
        BusEventType.CLIENT_TOPOLOGY_UPDATED,
    ]


async def test_clipboard_keeps_reaching_a_client_after_another_disconnects():
    a = Peer("a", StreamType.CLIPBOARD, "left")
    b = Peer("b", StreamType.CLIPBOARD, "right")
    bus, clients = AsyncEventBus(), ClientsManager()
    clients.add_client(a.client)
    clients.add_client(b.client)
    handler = MulticastStreamHandler(
        stream_type=StreamType.CLIPBOARD,
        clients=clients,
        connections=connections_of(a, b),
        event_bus=bus,
        handler_id="TestClipboard",
    )
    got = []

    async def on_clip(message):
        got.append(message.payload["content"])

    handler.register_receive_callback(on_clip, MessageType.CLIPBOARD)
    await handler.start()
    try:
        for uid in ("a", "b"):
            await bus.dispatch(
                BusEventType.CLIENT_CONNECTED, ClientConnectedEvent(client_uid=uid)
            )
        a.reader.feed_eof()
        await bus.dispatch(
            BusEventType.CLIENT_DISCONNECTED, ClientDisconnectedEvent(client_uid="a")
        )
        await handler.send({"content": "out", "content_type": "text"})
        assert await wait_until(lambda: b.writer.frames)
        b.reader.feed_data(BUILDER.create_clipboard_message("in").to_bytes())
        assert await wait_until(lambda: got == ["in"])
    finally:
        await handler.stop()

    assert [m.payload["content"] for m in b.writer.messages()] == ["out"]


class GatedWriter(FakeWriter):
    """A client that stops reading until ``gate`` is set."""

    def __init__(self):
        super().__init__()
        self.gate = asyncio.Event()

    async def drain(self) -> None:
        await self.gate.wait()


class BrokenWriter(FakeWriter):
    """A client whose connection resets on every write."""

    def write(self, data: bytes) -> None:
        raise ConnectionResetError("peer reset")


async def clipboard_hub(*peers: Peer, start: bool = True, **options):
    """The server's clipboard stream; returns it and what it delivered locally.

    OPTIONS go to the handler.
    """
    bus, clients = AsyncEventBus(), ClientsManager()
    for p in peers:
        clients.add_client(p.client)
    handler = MulticastStreamHandler(
        stream_type=StreamType.CLIPBOARD,
        clients=clients,
        connections=connections_of(*peers),
        event_bus=bus,
        handler_id="TestClipboard",
        **options,
    )
    handler.bus = bus
    delivered: list[str] = []

    async def on_clip(message):
        delivered.append(message.payload["content"])

    handler.register_receive_callback(on_clip, MessageType.CLIPBOARD)
    if start:
        await handler.start()
    for p in peers:
        await bus.dispatch(
            BusEventType.CLIENT_CONNECTED, ClientConnectedEvent(client_uid=p.client.uid)
        )
    return handler, delivered


def copy_on(peer: Peer, content: str, content_type: str = "text") -> None:
    peer.reader.feed_data(
        BUILDER.create_clipboard_message(content, content_type).to_bytes()
    )


def received(peer: Peer) -> list[dict]:
    return [m.payload for m in peer.writer.messages()]


async def test_what_a_client_copies_reaches_the_other_clients():
    a = Peer("a", StreamType.CLIPBOARD, "left")
    b = Peer("b", StreamType.CLIPBOARD, "right")
    c = Peer("c", StreamType.CLIPBOARD, "top")
    handler, delivered = await clipboard_hub(a, b, c)
    try:
        copy_on(a, "https://example.com", "url")
        assert await wait_until(lambda: received(b) and received(c))
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    sent = {"content": "https://example.com", "content_type": "url"}
    assert received(b) == [sent]
    assert received(c) == [sent]
    assert received(a) == []
    assert delivered == ["https://example.com"]


async def test_forwarding_keeps_the_order_of_the_server_sends():
    b_writer = GatedWriter()
    a = Peer("a", StreamType.CLIPBOARD, "left")
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=b_writer)
    handler, _ = await clipboard_hub(a, b)
    try:
        await handler.send({"content": "s1", "content_type": "text"})
        assert await wait_until(lambda: len(b_writer.frames) == 1)
        await handler.send({"content": "s2", "content_type": "text"})
        copy_on(a, "from-a")
        await asyncio.sleep(0.05)
        b_writer.gate.set()
        assert await wait_until(lambda: len(b_writer.frames) == 3)
    finally:
        await handler.stop()

    assert [p["content"] for p in received(b)] == ["s1", "s2", "from-a"]


async def test_a_client_that_stops_reading_does_not_deafen_the_server():
    a = Peer("a", StreamType.CLIPBOARD, "left")
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    handler, delivered = await clipboard_hub(a, b)
    try:
        copy_on(a, "one")
        assert await wait_until(lambda: delivered == ["one"])
        copy_on(a, "two")
        assert await wait_until(lambda: delivered == ["one", "two"])
    finally:
        await handler.stop()


async def test_a_client_that_resets_does_not_stop_forwarding_to_the_others():
    a = Peer("a", StreamType.CLIPBOARD, "left")
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=BrokenWriter())
    c = Peer("c", StreamType.CLIPBOARD, "top")
    handler, _ = await clipboard_hub(a, b, c)
    try:
        copy_on(a, "from-a")
        assert await wait_until(lambda: received(c))
        await handler.send({"content": "from-server", "content_type": "text"})
        assert await wait_until(lambda: len(received(c)) == 2)
    finally:
        await handler.stop()

    assert [p["content"] for p in received(c)] == ["from-a", "from-server"]
    assert [p["content"] for p in received(a)] == ["from-server"]


def contents(peer: Peer) -> list[str]:
    return [p["content"] for p in received(peer)]


async def server_copies(handler, *texts: str) -> None:
    for text in texts:
        await handler.send({"content": text, "content_type": "text"})


async def test_a_client_that_stops_reading_does_not_stop_the_others():
    a = Peer("a", StreamType.CLIPBOARD, "left")
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    c = Peer("c", StreamType.CLIPBOARD, "top")
    handler, delivered = await clipboard_hub(a, b, c)
    expected = []
    try:
        for i in range(50):
            await server_copies(handler, f"s{i}")
            copy_on(a, f"a{i}")
            expected += [f"s{i}", f"a{i}"]
            # Each copy is read before the next, as a user copies.
            assert await wait_until(lambda: len(delivered) == i + 1)
        assert await wait_until(lambda: len(received(c)) == 100)
    finally:
        await handler.stop()

    assert contents(c) == expected
    assert delivered == [f"a{i}" for i in range(50)]


async def test_the_reader_never_waits_for_a_client_that_does_not_read():
    a = Peer("a", StreamType.CLIPBOARD, "left")
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    handler, delivered = await clipboard_hub(a, b, buffer_size=4)
    try:
        for i in range(20):
            copy_on(a, f"a{i}")
            assert await wait_until(lambda: len(delivered) == i + 1)
    finally:
        await handler.stop()


def alive_senders(name: str) -> list[asyncio.Task]:
    return [t for t in asyncio.all_tasks() if t.get_name() == name and not t.done()]


async def stuck_after_first(handler, b: Peer, *texts: str) -> None:
    """The server copies TEXTS; B takes the first, then stops reading."""
    await server_copies(handler, texts[0])
    assert await wait_until(lambda: len(b.writer.frames) == 1)
    await server_copies(handler, *texts[1:])


async def test_a_client_that_falls_behind_loses_only_the_oldest():
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    handler, _ = await clipboard_hub(b, client_buffer_size=3)
    try:
        await stuck_after_first(handler, b, *(f"s{i}" for i in range(10)))
        b.writer.gate.set()
        assert await wait_until(lambda: len(b.writer.frames) == 4)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert contents(b) == ["s0", "s7", "s8", "s9"]


async def test_with_room_for_one_a_late_client_gets_only_the_last():
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    handler, _ = await clipboard_hub(b, client_buffer_size=1)
    try:
        await stuck_after_first(handler, b, *(f"s{i}" for i in range(10)))
        b.writer.gate.set()
        assert await wait_until(lambda: len(b.writer.frames) == 2)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert contents(b) == ["s0", "s9"]


async def test_a_disconnected_client_gets_nothing_of_what_was_waiting():
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    c = Peer("c", StreamType.CLIPBOARD, "top")
    handler, _ = await clipboard_hub(b, c)
    try:
        await stuck_after_first(handler, b, "s0", "s1", "s2")
        await handler.bus.dispatch(
            BusEventType.CLIENT_DISCONNECTED, ClientDisconnectedEvent(client_uid="b")
        )
        await server_copies(handler, "s3")
        await asyncio.sleep(0)
        # Nothing keeps running for a client that is gone.
        assert alive_senders("TestClipboard:b") == []
        b.writer.gate.set()
        assert await wait_until(lambda: len(received(c)) == 4)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert contents(b) == ["s0"]
    assert contents(c) == ["s0", "s1", "s2", "s3"]


async def test_a_reopened_stream_starts_clean():
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    handler, _ = await clipboard_hub(b)
    try:
        await stuck_after_first(handler, b, "s0", "s1", "s2")
        await handler.bus.dispatch(
            BusEventType.CLIENT_STREAM_RECONNECTED,
            ClientStreamReconnectedEvent(
                client_uid="b", streams=[StreamType.CLIPBOARD]
            ),
        )
        b.writer.gate.set()
        await server_copies(handler, "s3")
        assert await wait_until(lambda: len(b.writer.frames) == 2)
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert contents(b) == ["s0", "s3"]


async def test_flush_waits_for_every_client():
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    c = Peer("c", StreamType.CLIPBOARD, "top")
    handler, _ = await clipboard_hub(b, c)
    try:
        await server_copies(handler, "s0")
        assert await handler.flush(timeout=0.2) is False
        b.writer.gate.set()
        assert await handler.flush(timeout=1.0) is True
        assert contents(b) == contents(c) == ["s0"]
    finally:
        await handler.stop()


async def test_stop_leaves_no_sender_behind():
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=GatedWriter())
    handler, _ = await clipboard_hub(b)
    await stuck_after_first(handler, b, "s0", "s1")
    await handler.stop()
    # The handler names its senders after itself.
    left = [t.get_name() for t in asyncio.all_tasks() if not t.done()]
    assert [n for n in left if n.startswith("TestClipboard")] == []


class FailingOnceWriter(FakeWriter):
    """A client whose first write fails; the later ones go through."""

    def __init__(self):
        super().__init__()
        self.failed = False

    def write(self, data: bytes) -> None:
        if not self.failed:
            self.failed = True
            raise ConnectionResetError("peer reset")
        super().write(data)


async def test_a_failed_send_does_not_hold_back_what_follows():
    b = Peer("b", StreamType.CLIPBOARD, "right", writer=FailingOnceWriter())
    handler, _ = await clipboard_hub(b)
    try:
        await server_copies(handler, "s0", "s1")
        assert await wait_until(lambda: contents(b) == ["s1"])
    finally:
        await handler.stop()


async def test_a_hub_not_started_sends_nothing():
    b = Peer("b", StreamType.CLIPBOARD, "right")
    handler, _ = await clipboard_hub(b, start=False)
    try:
        assert handler.send_nowait({"content": "s0", "content_type": "text"}) is False
        await asyncio.sleep(0.05)
    finally:
        await handler.stop()

    assert received(b) == []
