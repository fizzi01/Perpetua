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

"""Device identity on real connections: the declared uid must be the TLS peer,
and a stream belongs to the device that proved its identity, not to its IP."""

import asyncio
import ssl

import pytest

from model.client import ClientObj, ClientsManager
from network.connection.streams import StreamWrapper
from network.connection.client import ConnectionHandler as ClientHandler
from network.connection.client import StaleCertificateError
from network.connection.server import ConnectionHandler as ServerHandler
from network.data.exchange import MessageExchange, MessageExchangeConfig
from network.protocol import capabilities
from network.protocol.message import MessageBuilder
from network.stream import StreamType
from utils.crypto.identity import DeviceIdentity
from utils.crypto.tls import build_context
from utils.crypto.trust import ROLE_CLIENT, ROLE_SERVER, TrustStore
from utils.net.channel import Channel, open_channel


class Device:
    def __init__(self, path):
        self.identity = DeviceIdentity(path)
        self.identity.ensure()
        self.trust = TrustStore(path)
        self.id = self.identity.device_id

    def client_context(self):
        return build_context(ssl.Purpose.SERVER_AUTH, self.identity, self.trust)


@pytest.fixture
def devices(tmp_path):
    server, victim, attacker = (
        Device(tmp_path / name) for name in ("server", "victim", "attacker")
    )
    for client in (victim, attacker):
        server.trust.add(client.identity.cert_pem, client.id, ROLE_CLIENT)
        client.trust.add(server.identity.cert_pem, "server", ROLE_SERVER)
    return server, victim, attacker


@pytest.fixture
async def server(devices):
    server_dev, victim, _ = devices
    clients = ClientsManager()
    clients.add_client(
        ClientObj(uid=victim.id, ip_addresses=["127.0.0.1"], hostname="victim")
    )
    rejections = []
    handler = ServerHandler(
        host="127.0.0.1",
        port=0,
        allowlist=clients,
        identity=server_dev.identity,
        trust=server_dev.trust,
        ssl_enabled=True,
        rejected_callback=lambda ip, host, uid, reason: rejections.append(reason),
    )
    assert await handler.start()
    handler.rejections = rejections
    yield handler
    await handler.stop()


CURRENT = {capabilities.KEYBOARD: capabilities.KEYBOARD_VERSION}


async def handshake(port, device, uid, hostname, tls=True, source=None, caps=CURRENT):
    """Answer the server handshake as ``device``, declaring ``uid``.

    ``hostname`` is the name in the payload, ``source`` what the frame
    claims to come from, ``caps`` its capabilities. Returns the server answer, or None when the
    connection is closed first.
    """
    context = device.client_context() if tls else None
    reader, writer = await open_channel("127.0.0.1", port, Channel.SESSION, context)
    exchange = MessageExchange(
        MessageExchangeConfig(max_chunk_size=4096, auto_chunk=True, auto_dispatch=False)
    )
    stream = StreamWrapper(reader=reader, writer=writer)
    await exchange.set_transport(stream.get_writer_call(), stream.get_reader_call())
    await exchange.start()
    try:
        if await asyncio.wait_for(exchange.get_received_message(), 5) is None:
            return None
        response = MessageBuilder().create_handshake_message(
            client_name=uid,
            screen_resolution=None,
            source=source,
            target="server",
            capabilities=caps,
        )
        response.payload["host_name"] = hostname
        await exchange._send_message(response)
        return await asyncio.wait_for(exchange.get_received_message(), 5)
    finally:
        await exchange.stop()
        writer.close()


async def test_paired_device_with_its_own_uid_is_admitted(devices, server):
    _, victim, _ = devices
    ack = await handshake(server._listener.port, victim, victim.id, "victim")
    assert ack is not None and ack.payload["ack"] is True
    assert server.rejections == []


async def test_an_admitted_device_has_its_connection_and_loses_it_on_close(
    devices, server
):
    _, victim, _ = devices
    ack = await handshake(server._listener.port, victim, victim.id, "victim")
    assert ack.payload["ack"] is True
    for _ in range(100):
        if victim.id in server.connections:
            break
        await asyncio.sleep(0.01)
    assert list(server.connections) == [victim.id]
    await server.force_disconnect_client(server.clients.get_client(uid=victim.id))
    assert server.connections == {}


async def test_without_tls_the_same_listener_serves_plaintext(devices):
    server_dev, victim, _ = devices
    clients = ClientsManager()
    clients.add_client(
        ClientObj(uid=victim.id, ip_addresses=["127.0.0.1"], hostname="victim")
    )
    handler = ServerHandler(
        host="127.0.0.1",
        port=0,
        allowlist=clients,
        identity=server_dev.identity,
        trust=server_dev.trust,
        ssl_enabled=False,
    )
    assert await handler.start()
    try:
        handler.reload_trust()
        ack = await handshake(
            handler._listener.port, victim, victim.id, "victim", False
        )
        assert ack is not None and ack.payload["ack"] is True
    finally:
        await handler.stop()


@pytest.mark.parametrize(
    "caps",
    [{}, {capabilities.KEYBOARD: 1}, {capabilities.KEYBOARD: "2"}],
    ids=["none", "v1", "malformed"],
)
async def test_a_client_with_the_old_keyboard_protocol_is_rejected(
    devices, server, caps
):
    _, victim, _ = devices
    ack = await handshake(server._listener.port, victim, victim.id, "victim", caps=caps)
    assert ack is None or ack.payload["ack"] is False
    assert server.rejections == ["client outdated: update Perpetua on this device"]
    assert server.connections == {}


async def test_declaring_another_uid_is_rejected(devices, server):
    _, victim, attacker = devices
    ack = await handshake(server._listener.port, attacker, victim.id, "victim")
    assert ack is None
    assert server.rejections == ["device identity mismatch"]


async def test_stream_from_another_device_at_the_same_ip_is_refused(devices, server):
    _, victim, attacker = devices
    pending = asyncio.get_running_loop().create_future()
    server._pending_streams[victim.id] = {StreamType.MOUSE: pending}

    port = server._listener.port
    writers = []
    try:
        for device in (attacker, victim):
            _, writer = await open_channel(
                "127.0.0.1", port, Channel.SESSION, device.client_context()
            )
            writers.append(writer)
            await asyncio.sleep(0.3)
            if device is attacker:
                assert not pending.done()
        await asyncio.wait_for(pending, 3)
    finally:
        for writer in writers:
            writer.close()
        if pending.done() and not pending.cancelled():
            pending.result()[1].close()


async def test_new_pairing_applies_to_the_running_server(devices, server, tmp_path):
    newcomer = Device(tmp_path / "newcomer")
    newcomer.trust.add(devices[0].identity.cert_pem, "server", ROLE_SERVER)
    port = server._listener.port

    assert await handshake(port, newcomer, newcomer.id, "newcomer") is None

    devices[0].trust.add(newcomer.identity.cert_pem, newcomer.id, ROLE_CLIENT)
    server.reload_trust()
    # TLS now succeeds: the server answers (and denies it, being unknown).
    assert await handshake(port, newcomer, newcomer.id, "newcomer") is not None


async def test_client_reports_a_server_rejection_once(devices, tmp_path):
    server_dev, _, _ = devices
    stranger = Device(tmp_path / "stranger")
    stranger.trust.add(server_dev.identity.cert_pem, "server", ROLE_SERVER)
    server = ServerHandler(
        host="127.0.0.1",
        port=0,
        identity=server_dev.identity,
        trust=server_dev.trust,
        ssl_enabled=True,
    )
    await server.start()
    reports = []
    client = ClientHandler(
        host="127.0.0.1",
        port=server._listener.port,
        identity=stranger.identity,
        trust=stranger.trust,
        server_id=server_dev.id,
        use_ssl=True,
        rejected_callback=lambda client_obj: reports.append(client_obj),
    )
    try:
        for _ in range(2):
            assert await client._connect()
            assert await client._handshake() is False
        assert len(reports) == 1
    finally:
        await server.stop()


async def test_client_follows_another_paired_server(devices, server, tmp_path):
    """The server id comes from the certificate, not from what the server says."""
    _, victim, _ = devices
    changes = []
    client = ClientHandler(
        host="127.0.0.1",
        port=server._listener.port,
        identity=victim.identity,
        trust=victim.trust,
        server_id="A" * 52,
        use_ssl=True,
        server_changed_callback=changes.append,
    )
    try:
        for _ in range(2):
            assert await client._connect()
            await client._command_stream.close()
        assert changes == [devices[0].id]
        assert client.server_id == devices[0].id
    finally:
        await client._command_stream.close()


async def test_identity_failures_stop_after_the_limit(server, monkeypatch, tmp_path):
    stranger = Device(tmp_path / "stranger")  # trusts no server
    stale = []
    client = ClientHandler(
        host="127.0.0.1",
        port=server._listener.port,
        identity=stranger.identity,
        trust=stranger.trust,
        use_ssl=True,
        stale_cert_callback=lambda: stale.append(True),
        clients=ClientsManager(client_mode=True),
    )
    client.clients.add_client(ClientObj(uid=stranger.id, hostname="stranger"))
    monkeypatch.setattr(client, "MAX_IDENTITY_FAILURES", 3)
    monkeypatch.setattr(client._backoff, "get_next_delay", lambda: 0.01)
    attempts = 0
    connect = client._connect

    async def counted_connect():
        nonlocal attempts
        attempts += 1
        return await connect()

    monkeypatch.setattr(client, "_connect", counted_connect)
    assert await client.start()
    await asyncio.wait_for(client._core_task, 5)
    assert attempts == 3
    assert stale == [True]


async def test_two_devices_behind_the_same_address_connect(devices, server):
    """No IP or name decides anything: both get their own session."""
    _, victim, attacker = devices
    server.clients.add_client(
        ClientObj(uid=attacker.id, ip_addresses=["127.0.0.1"], hostname="victim")
    )
    port = server._listener.port
    acks = await asyncio.gather(
        handshake(port, victim, victim.id, "victim"),
        handshake(port, attacker, attacker.id, "victim"),
    )
    assert [ack.payload["ack"] for ack in acks] == [True, True]


async def test_a_renamed_device_from_a_new_address_is_admitted(devices, server):
    _, victim, _ = devices
    record = server.clients.get_client(uid=victim.id)
    record.ip_addresses = ["10.9.9.9"]
    ack = await handshake(server._listener.port, victim, victim.id, "Mac di Fede")
    assert ack.payload["ack"] is True
    assert record.host_name == "Mac di Fede"
    assert record.has_ip("127.0.0.1")


async def test_the_name_comes_from_the_payload_not_from_the_frame(devices, server):
    _, victim, _ = devices
    record = server.clients.get_client(uid=victim.id)
    ack = await handshake(
        server._listener.port, victim, victim.id, "laptop", source="impostor"
    )
    assert ack.payload["ack"] is True
    assert record.host_name == "laptop"


async def test_client_refuses_a_stream_that_reaches_another_server(
    devices, server, tmp_path
):
    """R9, client side: every stream must reach the server of the command one."""
    server_dev, victim, _ = devices
    other = Device(tmp_path / "other")
    other.trust.add(victim.identity.cert_pem, victim.id, ROLE_CLIENT)
    victim.trust.add(other.identity.cert_pem, "other", ROLE_SERVER)
    other_server = ServerHandler(
        host="127.0.0.1",
        port=0,
        identity=other.identity,
        trust=other.trust,
        ssl_enabled=True,
    )
    assert await other_server.start()
    client = ClientHandler(
        host="127.0.0.1",
        port=other_server._listener.port,
        identity=victim.identity,
        trust=victim.trust,
        server_id=server_dev.id,
        use_ssl=True,
    )
    client._client_obj = ClientObj(uid=victim.id, hostname="victim")
    try:
        with pytest.raises(StaleCertificateError):
            await client._open_additional_streams([StreamType.MOUSE])
    finally:
        await other_server.stop()


async def test_server_never_hands_a_stream_to_an_unpaired_device(
    devices, server, tmp_path
):
    """R9, server side: the TLS listener rejects it before any stream matching."""
    _, victim, _ = devices
    stranger = Device(tmp_path / "stranger")
    stranger.trust.add(devices[0].identity.cert_pem, "server", ROLE_SERVER)
    pending = asyncio.get_running_loop().create_future()
    server._pending_streams[victim.id] = {StreamType.MOUSE: pending}

    try:
        _, writer = await open_channel(
            "127.0.0.1",
            server._listener.port,
            Channel.SESSION,
            stranger.client_context(),
        )
        await asyncio.sleep(0.3)
        writer.close()
    except (ConnectionError, ssl.SSLError):
        pass
    assert not pending.done()
    assert server.rejections == ["untrusted device"]
    pending.cancel()
