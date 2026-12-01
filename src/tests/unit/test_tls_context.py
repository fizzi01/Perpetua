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

"""Mutual TLS between pinned devices, over real handshakes."""

import asyncio
import datetime
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from utils.crypto.identity import DeviceIdentity, device_id_from_der
from utils.crypto.tls import build_context
from utils.crypto.trust import ROLE_CLIENT, ROLE_SERVER, TrustStore


class Device:
    def __init__(self, path):
        self.identity = DeviceIdentity(path)
        self.identity.ensure()
        self.trust = TrustStore(path)

    def trust_peer(self, other, role):
        self.trust.add(other.identity.cert_pem, "peer", role)

    def server_context(self):
        return build_context(ssl.Purpose.CLIENT_AUTH, self.identity, self.trust)

    def client_context(self):
        return build_context(ssl.Purpose.SERVER_AUTH, self.identity, self.trust)


def paired(tmp_path):
    client, server = Device(tmp_path / "c"), Device(tmp_path / "s")
    client.trust_peer(server, ROLE_SERVER)
    server.trust_peer(client, ROLE_CLIENT)
    return client, server


async def exchange(server_ctx, client_ctx):
    """Return (bytes read by the client, device id seen by the server)."""
    seen = []

    async def handle(reader, writer):
        der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        seen.append(device_id_from_der(der))
        writer.write(b"ok\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=server_ctx)
    port = server.sockets[0].getsockname()[1]
    try:
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=client_ctx, server_hostname="peer"
        )
        try:
            data = await asyncio.wait_for(reader.readline(), 3)
        except (ConnectionError, ssl.SSLError):  # TLS 1.3 rejects after the handshake
            data = b""
        writer.close()
    finally:
        server.close()
        await server.wait_closed()
    return data, (seen[0] if seen else None)


async def test_paired_devices_connect(tmp_path):
    client, server = paired(tmp_path)
    data, seen = await exchange(server.server_context(), client.client_context())
    assert data == b"ok\n"
    assert seen == client.identity.device_id


async def test_one_identity_many_servers(tmp_path):
    # Pairing with a second server must not break the first one.
    client = Device(tmp_path / "c")
    servers = [Device(tmp_path / name) for name in ("s1", "s2")]
    for server in servers:
        client.trust_peer(server, ROLE_SERVER)
        server.trust_peer(client, ROLE_CLIENT)
    for server in servers:
        data, _ = await exchange(server.server_context(), client.client_context())
        assert data == b"ok\n"


async def test_many_pinned_peers_are_told_apart(tmp_path):
    # Anchors are looked up by subject: each one must match only its own peer.
    clients = [Device(tmp_path / f"c{i}") for i in range(4)]
    servers = [Device(tmp_path / f"s{i}") for i in range(4)]
    for client in clients:
        for server in servers:
            client.trust_peer(server, ROLE_SERVER)
            server.trust_peer(client, ROLE_CLIENT)
    for client in clients:
        for server in servers:
            data, seen = await exchange(
                server.server_context(), client.client_context()
            )
            assert data == b"ok\n"
            assert seen == client.identity.device_id


async def test_unpaired_client_is_rejected(tmp_path):
    client, server = paired(tmp_path)
    stranger = Device(tmp_path / "x")
    stranger.trust_peer(server, ROLE_SERVER)
    data, seen = await exchange(server.server_context(), stranger.client_context())
    assert data == b""
    assert seen is None


async def test_unpaired_server_is_rejected(tmp_path):
    client, server = paired(tmp_path)
    impostor = Device(tmp_path / "x")
    impostor.trust_peer(client, ROLE_CLIENT)
    with pytest.raises(ssl.SSLCertVerificationError):
        await exchange(impostor.server_context(), client.client_context())


async def test_client_without_certificate_is_rejected(tmp_path):
    _client, server = paired(tmp_path)
    bare = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    bare.check_hostname = False
    bare.load_verify_locations(cadata=server.identity.cert_pem.decode())
    data, seen = await exchange(server.server_context(), bare)
    assert data == b""
    assert seen is None


async def test_empty_trust_store_rejects_everyone(tmp_path):
    client, server = paired(tmp_path)
    server.trust.remove(client.identity.device_id)
    data, _ = await exchange(server.server_context(), client.client_context())
    assert data == b""


def _write_dated_identity(path, not_before, not_after):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "dated")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .sign(key, hashes.SHA256())
    )
    identity = DeviceIdentity(path)
    path.mkdir(parents=True)
    identity.key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    identity.cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


@pytest.mark.parametrize("offset_days", [30, -400], ids=["clock_ahead", "expired"])
async def test_dates_do_not_matter(tmp_path, offset_days):
    now = datetime.datetime.now(datetime.timezone.utc)
    start = now + datetime.timedelta(days=offset_days)
    _write_dated_identity(tmp_path / "c", start, start + datetime.timedelta(days=1))
    client, server = Device(tmp_path / "c"), Device(tmp_path / "s")
    client.trust_peer(server, ROLE_SERVER)
    server.trust_peer(client, ROLE_CLIENT)
    data, _ = await exchange(server.server_context(), client.client_context())
    assert data == b"ok\n"
