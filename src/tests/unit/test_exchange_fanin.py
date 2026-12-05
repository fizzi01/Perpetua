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

"""A multicast exchange receives from every transport, each on its own."""

import asyncio
import time

import pytest

from network.data import MissingTransportError
from network.data.exchange import MessageExchange, MessageExchangeConfig
from network.protocol.message import MessageBuilder, MessageType, ProtocolMessage

BUILDER = MessageBuilder()


def frame(n: int) -> bytes:
    return BUILDER.create_command_message("probe", {"n": n}).to_bytes()


def n_of(message: ProtocolMessage) -> int:
    return message.payload["params"]["n"]


class Pipe:
    """In-memory transport: bytes fed here come out of recv."""

    def __init__(self):
        self.reader = asyncio.StreamReader()
        self.sent: list[bytes] = []

    async def recv(self, size: int) -> bytes:
        return await self.reader.read(size)

    async def send(self, data: bytes) -> None:
        self.sent.append(data)


def multicast() -> MessageExchange:
    return MessageExchange(
        MessageExchangeConfig(auto_dispatch=True, multicast=True), id="fanin"
    )


async def wait_until(predicate, timeout: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.002)
    return predicate()


async def test_idle_transports_do_not_delay_the_others():
    exchange = multicast()
    arrived: dict[int, float] = {}

    async def handler(message):
        arrived[n_of(message)] = time.perf_counter()

    exchange.register_handler(MessageType.COMMAND, handler)
    idle = [Pipe() for _ in range(8)]
    for k, pipe in enumerate(idle):
        await exchange.set_transport(pipe.send, pipe.recv, tr_id=f"idle{k}")
    busy = Pipe()
    await exchange.set_transport(busy.send, busy.recv, tr_id="busy")
    await exchange.start()
    try:
        delays = []
        for n in range(5):
            sent = time.perf_counter()
            busy.reader.feed_data(frame(n))
            assert await wait_until(lambda: n in arrived)
            delays.append(arrived[n] - sent)
            await asyncio.sleep(0.03)
    finally:
        await exchange.stop()

    # Polling the transports in turn cost up to 0.1 s per idle one.
    assert max(delays) < 0.05, delays


async def test_eof_of_one_transport_keeps_the_others_reading():
    exchange = multicast()
    got = []

    async def handler(message):
        got.append(n_of(message))

    exchange.register_handler(MessageType.COMMAND, handler)
    gone, alive = Pipe(), Pipe()
    await exchange.set_transport(gone.send, gone.recv, tr_id="gone")
    await exchange.set_transport(alive.send, alive.recv, tr_id="alive")
    await exchange.start()
    try:
        gone.reader.feed_eof()
        await asyncio.sleep(0.3)
        alive.reader.feed_data(frame(1))
        assert await wait_until(lambda: got == [1])
    finally:
        await exchange.stop()


async def test_a_replaced_transport_starts_from_an_empty_buffer():
    exchange = multicast()
    got = []

    async def handler(message):
        got.append(n_of(message))

    exchange.register_handler(MessageType.COMMAND, handler)
    old = Pipe()
    await exchange.set_transport(old.send, old.recv, tr_id="peer")
    await exchange.start()
    try:
        # The old connection dies early in a large frame: its prefix
        # announces more bytes than the next small frame carries.
        large = BUILDER.create_command_message("probe", {"n": 1, "pad": "x" * 4000})
        old.reader.feed_data(large.to_bytes()[:200])
        await asyncio.sleep(0.2)
        new = Pipe()
        await exchange.set_transport(new.send, new.recv, tr_id="peer")
        new.reader.feed_data(frame(2))
        assert await wait_until(lambda: got)
        await asyncio.sleep(0.05)
    finally:
        await exchange.stop()

    assert got == [2]


async def test_reapplying_a_transport_keeps_a_half_read_frame():
    exchange = multicast()
    pipe = Pipe()
    got = []

    async def handler(message):
        got.append(n_of(message))

    exchange.register_handler(MessageType.COMMAND, handler)
    await exchange.set_transport(pipe.send, pipe.recv, tr_id="peer")
    await exchange.start()
    try:
        data = frame(1)
        pipe.reader.feed_data(data[:10])
        await asyncio.sleep(0.05)
        # e.g. a reconfigure on an activation change, same stream.
        await exchange.set_transport(pipe.send, pipe.recv, tr_id="peer")
        pipe.reader.feed_data(data[10:])
        assert await wait_until(lambda: got == [1])
    finally:
        await exchange.stop()


async def test_a_handler_can_replace_the_transport_it_reads_from():
    exchange = multicast()
    old, new = Pipe(), Pipe()
    got, finished = [], []

    async def handler(message):
        got.append(n_of(message))
        if n_of(message) == 1:
            # Runs inside the reader of "old": it must not cancel itself.
            await exchange.set_transport(new.send, new.recv, tr_id="peer")
            finished.append(1)

    exchange.register_handler(MessageType.COMMAND, handler)
    await exchange.set_transport(old.send, old.recv, tr_id="peer")
    await exchange.start()
    try:
        old.reader.feed_data(frame(1))
        assert await wait_until(lambda: got == [1])
        new.reader.feed_data(frame(2))
        assert await wait_until(lambda: got == [1, 2])
        await asyncio.sleep(0.05)
    finally:
        await exchange.stop()

    assert finished == [1]


async def test_a_started_exchange_without_transports_does_not_spin():
    exchange = multicast()
    await exchange.start()
    try:
        cpu = time.process_time()
        await asyncio.sleep(0.5)
        cpu = time.process_time() - cpu
    finally:
        await exchange.stop()

    # An idle loop sleeps in the selector; spinning shows up as CPU.
    assert cpu < 0.02, cpu


async def test_route_sends_to_that_transport_only():
    exchange = multicast()
    a, b = Pipe(), Pipe()
    await exchange.set_transport(a.send, a.recv, tr_id="a")
    await exchange.set_transport(b.send, b.recv, tr_id="b")

    await exchange.send_stream_type_message(
        stream_type=0, command="cross_screen", target="left", route="b"
    )

    assert a.sent == []
    assert len(b.sent) == 1
    # The wire target is the caller's, not the routing key.
    assert ProtocolMessage.from_bytes(b.sent[0]).target == "left"


async def test_a_route_without_transport_raises_instead_of_broadcasting():
    exchange = multicast()
    a = Pipe()
    await exchange.set_transport(a.send, a.recv, tr_id="a")

    with pytest.raises(MissingTransportError):
        await exchange.send_stream_type_message(
            stream_type=0, command="cross_screen", route="gone"
        )
    assert a.sent == []


async def test_broadcast_skips_a_removed_transport():
    exchange = multicast()
    a, b = Pipe(), Pipe()
    await exchange.set_transport(a.send, a.recv, tr_id="a")
    await exchange.set_transport(b.send, b.recv, tr_id="b")
    await exchange.set_transport(None, None, tr_id="a")

    await exchange.send_clipboard_data(content="hello")

    assert a.sent == []
    assert len(b.sent) == 1


async def test_a_message_carries_the_transport_it_was_read_from():
    exchange = multicast()
    got = []

    async def handler(message):
        got.append((n_of(message), message.source))

    exchange.register_handler(MessageType.COMMAND, handler)
    a, b = Pipe(), Pipe()
    await exchange.set_transport(a.send, a.recv, tr_id="a")
    await exchange.set_transport(b.send, b.recv, tr_id="b")
    await exchange.start()
    try:
        # b claims to be a: the claim is not what the receiver sees.
        b.reader.feed_data(
            BUILDER.create_command_message("probe", {"n": 1}, source="a").to_bytes()
        )
        a.reader.feed_data(frame(2))
        assert await wait_until(lambda: len(got) == 2)
    finally:
        await exchange.stop()

    assert sorted(got) == [(1, "b"), (2, "a")]


async def test_a_queued_message_carries_its_transport_too():
    exchange = MessageExchange(MessageExchangeConfig(auto_dispatch=False))
    pipe = Pipe()
    await exchange.set_transport(pipe.send, pipe.recv, tr_id="server")
    await exchange.start()
    try:
        pipe.reader.feed_data(
            BUILDER.create_command_message("probe", {"n": 1}, source="x").to_bytes()
        )
        message = await asyncio.wait_for(exchange.get_received_message(), 1)
    finally:
        await exchange.stop()

    assert (n_of(message), message.source) == (1, "server")


def chunks_of(n: int, message_id: str, source: str) -> list[bytes]:
    message = BUILDER.create_command_message(
        "probe", {"n": n, "pad": str(n) * 3000}, source=source
    )
    chunks = BUILDER.create_chunked_message(message, 1024)
    assert len(chunks) > 2
    for chunk in chunks:
        chunk.message_id = message_id
    return [chunk.to_bytes() for chunk in chunks]


async def test_chunks_from_two_transports_do_not_mix():
    exchange = multicast()
    got = []

    async def handler(message):
        params = message.payload["params"]
        got.append((message.source, params["n"], params["pad"]))

    exchange.register_handler(MessageType.COMMAND, handler)
    a, b = Pipe(), Pipe()
    await exchange.set_transport(a.send, a.recv, tr_id="a")
    await exchange.set_transport(b.send, b.recv, tr_id="b")
    await exchange.start()
    try:
        # Same message id from two peers, chunks interleaved: b also
        # claims a's name, so only the transport tells them apart.
        from_a = chunks_of(1, "same", source="a")
        from_b = chunks_of(2, "same", source="a")
        for chunk_a, chunk_b in zip(from_a, from_b):
            a.reader.feed_data(chunk_a)
            await asyncio.sleep(0.01)
            b.reader.feed_data(chunk_b)
            await asyncio.sleep(0.01)
        assert await wait_until(lambda: len(got) == 2)
        await asyncio.sleep(0.05)
    finally:
        await exchange.stop()

    assert sorted(got) == [("a", 1, "1" * 3000), ("b", 2, "2" * 3000)]


async def test_a_single_transport_is_replaced_by_the_next_peer():
    exchange = MessageExchange(MessageExchangeConfig(auto_dispatch=True))
    got = []

    async def handler(message):
        got.append((n_of(message), message.source))

    exchange.register_handler(MessageType.COMMAND, handler)
    old, new = Pipe(), Pipe()
    await exchange.set_transport(old.send, old.recv, tr_id="old")
    await exchange.start()
    try:
        await exchange.set_transport(new.send, new.recv, tr_id="new")
        old.reader.feed_data(frame(1))
        new.reader.feed_data(frame(2))
        assert await wait_until(lambda: got)
        await asyncio.sleep(0.05)
        await exchange.send_command_message(command="probe")
    finally:
        await exchange.stop()

    assert got == [(2, "new")]
    assert old.sent == [] and len(new.sent) == 1
