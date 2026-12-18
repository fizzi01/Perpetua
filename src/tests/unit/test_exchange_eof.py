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

"""A peer that closes the connection is reported at once, not at a timeout."""

import asyncio
import time

from network.data.exchange import MessageExchange, MessageExchangeConfig


async def test_eof_ends_the_wait_for_a_message():
    reads = 0

    async def closed(_size):
        nonlocal reads
        reads += 1
        return b""

    async def send(_data):
        return None

    exchange = MessageExchange(
        MessageExchangeConfig(max_chunk_size=4096, auto_chunk=True, auto_dispatch=False)
    )
    await exchange.set_transport(send, closed)
    await exchange.start()
    try:
        started = time.perf_counter()
        message = await asyncio.wait_for(exchange.get_received_message(), 2)
        elapsed = time.perf_counter() - started
    finally:
        await exchange.stop()

    assert message is None
    assert elapsed < 0.1
    assert reads < 10  # stopped, not spinning on empty reads
