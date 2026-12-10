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

"""StreamWrapper and ClientConnection on real loopback sockets: closing never
waits on a peer that does not read, and the command stream tells how long
the peer has been silent."""

import asyncio
import datetime
import ssl
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from network.connection.streams import ClientConnection, StreamWrapper
from network.stream import StreamType

CHUNK = 64 * 1024


@pytest.fixture(scope="module")
def tls_contexts(tmp_path_factory):
    """Server and client contexts around one self-signed certificate."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    base = tmp_path_factory.mktemp("tls")
    cert_path, key_path = base / "cert.pem", base / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    server = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server.load_cert_chain(cert_path, key_path)
    client = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=cert_path)
    return server, client


@pytest.fixture(params=["tcp", "tls"])
async def pair(request, tls_contexts):
    """(wrapper, peer reader, peer writer): the wrapper is our side."""
    server_ctx, client_ctx = tls_contexts if request.param == "tls" else (None, None)
    accepted = asyncio.get_running_loop().create_future()

    async def on_accept(reader, writer):
        accepted.set_result((reader, writer))

    server = await asyncio.start_server(on_accept, "127.0.0.1", 0, ssl=server_ctx)
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection(
        "127.0.0.1",
        port,
        ssl=client_ctx,
        server_hostname="localhost" if client_ctx else None,
    )
    peer_reader, peer_writer = await asyncio.wait_for(accepted, 5)
    yield StreamWrapper(reader, writer), peer_reader, peer_writer
    for transport in (writer.transport, peer_writer.transport):
        if not transport.is_closing():
            transport.abort()
    server.close()


# More than the kernels of both sides can take, autotuning included (8 MB
# on macOS): the rest has to stay pending here.
STUCK = 16 * 1024 * 1024


async def fill(wrapper: StreamWrapper) -> int:
    """Write until the peer, which does not read, leaves STUCK bytes pending.

    Straight on the asyncio writer, so this does not depend on the API under
    test. Returns the bytes written.
    """
    writer = wrapper.get_writer()._writer
    block = b"x" * (1024 * 1024)
    written = 0
    while writer.transport.get_write_buffer_size() < STUCK:
        writer.write(block)
        written += len(block)
        await asyncio.sleep(0)
        if written > 4 * STUCK:
            pytest.fail("the peer took everything")
    return written


async def read_until_closed(reader: asyncio.StreamReader) -> int:
    """Bytes read until the connection ends, cleanly or by reset."""
    total = 0
    try:
        while chunk := await reader.read(CHUNK):
            total += len(chunk)
    except (ConnectionError, ssl.SSLError):
        pass
    return total


async def closes_in_time(wrapper: StreamWrapper, closing) -> None:
    """CLOSING ends within the close timeout, plus a margin.

    Timed by the clock: a close that swallows its cancellation would let
    wait_for return normally at the deadline.
    """
    # A generous margin: CI runners stall. A close that waits on the peer
    # never ends, so this still tells it apart.
    limit = wrapper.get_writer().CLOSE_TIMEOUT + 1.0
    start = time.monotonic()
    await asyncio.wait_for(closing, limit + 1)
    assert time.monotonic() - start < limit


class TestClose:
    async def test_close_does_not_wait_on_a_peer_that_does_not_read(self, pair):
        wrapper, peer_reader, _ = pair
        await fill(wrapper)
        await closes_in_time(wrapper, wrapper.get_writer().close())
        # The connection is gone, nothing left waiting to be flushed. Not
        # checked through the bytes the peer got: how much the kernels take
        # depends on the OS (Windows took all 18 MB on CI).
        await asyncio.wait_for(wrapper.get_writer()._writer.wait_closed(), 1)
        await asyncio.wait_for(read_until_closed(peer_reader), 5)

    async def test_close_delivers_everything_to_a_peer_that_reads(self, pair):
        wrapper, peer_reader, _ = pair
        payload = 1024 * 1024
        reading = asyncio.ensure_future(read_until_closed(peer_reader))
        wrapper.get_writer().write_nowait(b"x" * payload)
        await asyncio.wait_for(wrapper.get_writer().close(), 5)
        assert await asyncio.wait_for(reading, 5) == payload

    async def test_close_of_a_connection_with_a_silent_peer_does_not_hang(self, pair):
        wrapper, _, _ = pair
        await fill(wrapper)
        conn = ClientConnection(("127.0.0.1", 0))
        conn.add_stream(StreamType.COMMAND, stream=wrapper)
        await closes_in_time(wrapper, conn.wait_closed())


class TestPending:
    async def test_write_nowait_returns_with_a_full_buffer(self, pair):
        wrapper, _, _ = pair
        await fill(wrapper)
        start = time.monotonic()
        wrapper.get_writer().write_nowait(b"y" * CHUNK)
        assert time.monotonic() - start < 0.5
        assert wrapper.get_writer().pending() >= STUCK

    async def test_pending_is_zero_once_the_peer_has_read(self, pair):
        wrapper, peer_reader, _ = pair
        await fill(wrapper)
        reading = asyncio.ensure_future(read_until_closed(peer_reader))
        deadline = time.monotonic() + 5
        while wrapper.get_writer().pending() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert wrapper.get_writer().pending() == 0
        reading.cancel()


class TestSilence:
    async def test_silence_grows_without_data_and_resets_on_data(self, pair):
        wrapper, _, peer_writer = pair
        conn = ClientConnection(("127.0.0.1", 0))
        conn.add_stream(StreamType.COMMAND, stream=wrapper)
        recv = conn.get_stream(StreamType.COMMAND).get_reader_call()
        start = time.monotonic()
        assert conn.silent_for(start + 10) >= 10

        await asyncio.sleep(1.0)
        peer_writer.write(b"hb")
        assert await asyncio.wait_for(recv(CHUNK), 5) == b"hb"
        assert conn.silent_for(time.monotonic()) < 0.5

    async def test_end_of_stream_is_not_a_sign_of_life(self, pair):
        wrapper, _, peer_writer = pair
        conn = ClientConnection(("127.0.0.1", 0))
        conn.add_stream(StreamType.COMMAND, stream=wrapper)
        recv = conn.get_stream(StreamType.COMMAND).get_reader_call()
        later = time.monotonic() + 10
        peer_writer.close()
        assert await asyncio.wait_for(recv(CHUNK), 5) == b""
        assert conn.silent_for(later) >= 10

    async def test_without_a_command_stream_the_peer_is_silent(self):
        conn = ClientConnection(("127.0.0.1", 0))
        assert conn.silent_for(time.monotonic()) == float("inf")

    async def test_data_streams_read_as_before(self, pair):
        # Only the command stream marks its reads: data streams pay nothing.
        wrapper, _, _ = pair
        conn = ClientConnection(("127.0.0.1", 0))
        conn.add_stream(StreamType.MOUSE, stream=wrapper)
        reader = conn.get_reader(StreamType.MOUSE)
        assert "recv" not in vars(reader)
