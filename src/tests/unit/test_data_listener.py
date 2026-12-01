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

"""Tests for the data listener: admission, failure classification, robustness.

Connection counts are kept small: each closed loopback connection holds an
ephemeral port for about 30 s.
"""

import asyncio
import errno
import ssl
import sys
import time

import pytest

import network.connection.listener as listener_module
from network.connection.listener import DataListener
from utils.crypto.identity import DeviceIdentity
from utils.crypto.tls import build_context
from utils.crypto.trust import ROLE_CLIENT, ROLE_SERVER, TrustStore
from utils.net.channel import Channel, open_channel


class Recorder:
    """Logger stand-in that keeps (level, message)."""

    def __init__(self):
        self.rows = []

    def debug(self, message, **_):
        self.rows.append(("DEBUG", message))

    def info(self, message, **_):
        self.rows.append(("INFO", message))

    def warning(self, message, **_):
        self.rows.append(("WARNING", message))

    def error(self, message, **_):
        self.rows.append(("ERROR", message))

    def levels(self):
        return {level for level, _ in self.rows}


class Device:
    def __init__(self, path):
        self.identity = DeviceIdentity(path)
        self.identity.ensure()
        self.trust = TrustStore(path)

    def context(self, purpose):
        return build_context(purpose, self.identity, self.trust)


@pytest.fixture
def devices(tmp_path):
    client, server = Device(tmp_path / "c"), Device(tmp_path / "s")
    client.trust.add(server.identity.cert_pem, "server", ROLE_SERVER)
    server.trust.add(client.identity.cert_pem, "client", ROLE_CLIENT)
    stranger = Device(tmp_path / "x")
    stranger.trust.add(server.identity.cert_pem, "server", ROLE_SERVER)
    return client, server, stranger


class Harness:
    def __init__(self, server, handshake_timeout=None, tls=True):
        self.sessions, self.rejections = [], []
        self.listener = DataListener(
            "127.0.0.1",
            0,
            server.context(ssl.Purpose.CLIENT_AUTH) if tls else None,
            self._on_connection,
            self._on_rejected,
        )
        if handshake_timeout:
            self.listener.HANDSHAKE_TIMEOUT = handshake_timeout
        self.log = Recorder()
        self.listener._logger = self.log

    async def _on_connection(self, reader, writer, peer_id, addr):
        self.sessions.append(peer_id)
        writer.write(b"ok\n")
        await writer.drain()
        writer.close()

    async def _on_rejected(self, addr, reason):
        self.rejections.append(reason)

    @property
    def port(self):
        return self.listener.port


@pytest.fixture
async def harness(devices):
    h = Harness(devices[1])
    await h.listener.start()
    yield h
    await h.listener.stop()


async def tls_request(port, context, local_addr=None):
    try:
        reader, writer = await asyncio.wait_for(
            open_channel("127.0.0.1", port, Channel.SESSION, context, local_addr),
            4,
        )
        data = await asyncio.wait_for(reader.readline(), 4)
        writer.close()
        return data
    except (OSError, asyncio.TimeoutError):
        return b""


async def probe(port, local_addr=None):
    """Same as Client._probe_tcp: open the data port and close it."""
    _, writer = await asyncio.open_connection("127.0.0.1", port, local_addr=local_addr)
    writer.close()
    await writer.wait_closed()


async def test_paired_client_gets_a_session(devices, harness):
    client = devices[0]
    assert (
        await tls_request(harness.port, client.context(ssl.Purpose.SERVER_AUTH))
        == b"ok\n"
    )
    assert harness.sessions == [client.identity.device_id]


@pytest.mark.parametrize("burst", [1, 5, 10])
async def test_probes_never_block_the_real_connection(devices, harness, burst):
    context = devices[0].context(ssl.Purpose.SERVER_AUTH)
    for _ in range(15):
        await asyncio.gather(*(probe(harness.port) for _ in range(burst)))
        assert await tls_request(harness.port, context) == b"ok\n"
    assert harness.log.levels() <= {"DEBUG"}


async def test_unpaired_device_is_rejected_and_reported(devices, harness):
    stranger = devices[2]
    assert (
        await tls_request(harness.port, stranger.context(ssl.Purpose.SERVER_AUTH))
        == b""
    )
    await asyncio.sleep(0.2)
    assert harness.rejections == ["untrusted device"]
    assert harness.log.levels() == {"WARNING"}
    assert harness.sessions == []


async def test_client_without_identity_is_logged_at_info(devices, harness):
    bare = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    bare.check_hostname = False
    bare.load_verify_locations(cadata=devices[1].identity.cert_pem.decode())
    assert await tls_request(harness.port, bare) == b""
    await asyncio.sleep(0.2)
    assert harness.log.levels() == {"INFO"}
    assert harness.rejections == []


async def test_non_tls_traffic_is_logged_at_debug(harness):
    _, writer = await asyncio.open_connection("127.0.0.1", harness.port)
    writer.write(b"GET / HTTP/1.1\r\n\r\n")
    await writer.drain()
    await asyncio.sleep(0.3)
    writer.close()
    assert harness.log.levels() == {"DEBUG"}


async def test_silent_peer_times_out(devices):
    h = Harness(devices[1], handshake_timeout=0.3)
    await h.listener.start()
    try:
        _, writer = await asyncio.open_connection("127.0.0.1", h.port)
        await asyncio.sleep(0.6)
        writer.close()
        assert h.log.levels() == {"DEBUG"}
        assert not h.listener._pending
    finally:
        await h.listener.stop()


async def test_per_ip_state_is_released(devices, harness):
    context = devices[0].context(ssl.Purpose.SERVER_AUTH)
    await asyncio.gather(*(tls_request(harness.port, context) for _ in range(5)))
    await asyncio.sleep(0.2)
    assert not harness.listener._pending
    assert not harness.listener._slots
    assert harness.listener._pending_total == 0


async def test_new_context_applies_to_next_handshake(devices, harness):
    client, server, _ = devices
    context = client.context(ssl.Purpose.SERVER_AUTH)
    assert await tls_request(harness.port, context) == b"ok\n"
    server.trust.remove(client.identity.device_id)
    harness.listener.set_ssl_context(server.context(ssl.Purpose.CLIENT_AUTH))
    assert await tls_request(harness.port, context) == b""


async def test_stop_closes_the_listener(devices):
    h = Harness(devices[1])
    await h.listener.start()
    port = h.port
    await h.listener.stop()
    assert h.listener._accept_task.done()
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", port)


class _FlakyLoop:
    """Loop proxy whose sock_accept fails with EMFILE a few times."""

    def __init__(self, loop, failures):
        self._loop, self._failures = loop, failures

    def __getattr__(self, name):
        return getattr(self._loop, name)

    async def sock_accept(self, sock):
        if self._failures:
            self._failures -= 1
            raise OSError(errno.EMFILE, "Too many open files")
        return await self._loop.sock_accept(sock)


async def test_accept_errors_do_not_end_the_loop(devices, monkeypatch):
    loop = asyncio.get_running_loop()
    flaky = _FlakyLoop(loop, failures=2)
    monkeypatch.setattr(listener_module.asyncio, "get_running_loop", lambda: flaky)
    monkeypatch.setattr(listener_module, "ACCEPT_RETRY_DELAY", 0.05)
    h = Harness(devices[1])
    await h.listener.start()
    try:
        context = devices[0].context(ssl.Purpose.SERVER_AUTH)
        assert await tls_request(h.port, context) == b"ok\n"
        assert ("WARNING", "Out of resources on accept") in h.log.rows
    finally:
        await h.listener.stop()


@pytest.mark.skipif(sys.platform != "linux", reason="needs distinct loopback addresses")
async def test_flood_from_one_host_does_not_block_others(devices, harness):
    silent = [
        (
            await asyncio.open_connection(
                "127.0.0.1", harness.port, local_addr=("127.0.0.2", 0)
            )
        )[1]
        for _ in range(60)
    ]
    try:
        context = devices[0].context(ssl.Purpose.SERVER_AUTH)
        start = time.perf_counter()
        results = await asyncio.gather(
            *(
                tls_request(harness.port, context, (f"127.0.1.{i + 1}", 0))
                for i in range(5)
            )
        )
        assert results == [b"ok\n"] * 5
        assert time.perf_counter() - start < DataListener.WAIT_BUDGET
    finally:
        for writer in silent:
            writer.close()


async def test_pairing_channel_reaches_its_handler_in_plaintext(harness):
    received = []

    async def on_pairing(reader, writer):
        received.append(await reader.readline())
        writer.write(b"pairing-ok\n")
        await writer.drain()
        writer.close()

    harness.listener.on_pairing = on_pairing
    reader, writer = await open_channel("127.0.0.1", harness.port, Channel.PAIRING)
    writer.write(b"REQUEST_PAIRING\n")
    await writer.drain()
    assert await asyncio.wait_for(reader.readline(), 3) == b"pairing-ok\n"
    writer.close()
    assert received == [b"REQUEST_PAIRING\n"]
    assert harness.sessions == []


async def test_pairing_is_refused_without_a_handler(harness):
    reader, writer = await open_channel("127.0.0.1", harness.port, Channel.PAIRING)
    assert await asyncio.wait_for(reader.read(), 3) == b""
    writer.close()
    assert harness.log.levels() <= {"DEBUG"}


async def test_tls_without_preamble_gets_no_session(devices, harness):
    """A peer of the previous version opens TLS straight away."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(
                "127.0.0.1",
                harness.port,
                ssl=devices[0].context(ssl.Purpose.SERVER_AUTH),
                server_hostname="peer",
            ),
            4,
        )
        writer.close()
    except (OSError, asyncio.TimeoutError):
        pass
    await asyncio.sleep(0.2)
    assert harness.sessions == []
    assert harness.log.levels() <= {"DEBUG"}


async def test_without_tls_sessions_stay_plaintext_behind_the_preamble(devices):
    harness = Harness(devices[1], tls=False)
    await harness.listener.start()
    try:
        assert await tls_request(harness.port, None) == b"ok\n"
        assert harness.sessions == [None]

        _, writer = await asyncio.open_connection("127.0.0.1", harness.port)
        writer.write(b"no preamble\n")
        await writer.drain()
        writer.close()
        await asyncio.sleep(0.2)
        assert harness.sessions == [None]
    finally:
        await harness.listener.stop()
