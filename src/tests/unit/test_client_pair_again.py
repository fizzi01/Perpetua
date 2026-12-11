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

"""A client removed on the server pairs again by itself.

The client still pins the server, so its own trust store says "paired". The
signal is the server: it sends its handshake request first on every session it
accepts, so a close before that request means it refused our certificate.
"""

import asyncio
import ssl
from unittest.mock import AsyncMock, MagicMock

import pytest

from event.notification import NotificationEventType
from model.client import ClientObj, ClientsManager
from network.connection.streams import StreamWrapper
from network.connection.client import ConnectionHandler as ClientHandler
from network.connection.server import ConnectionHandler as ServerHandler
from network.data.exchange import MessageExchange, MessageExchangeConfig
from network.protocol import capabilities
from service.client import Client
from utils.crypto.identity import DeviceIdentity
from utils.crypto.sharing import CertificateSharing, CertificateSharingError
from utils.crypto.tls import build_context
from utils.crypto.trust import ROLE_CLIENT, ROLE_SERVER, TrustStore
from utils.net.channel import Channel, open_channel


class Device:
    def __init__(self, path):
        self.identity = DeviceIdentity(path)
        self.identity.ensure()
        self.trust = TrustStore(path)
        self.id = self.identity.device_id


@pytest.fixture
def devices(tmp_path):
    """A server and a client that pin each other."""
    server, client = Device(tmp_path / "server"), Device(tmp_path / "client")
    server.trust.add(client.identity.cert_pem, "client", ROLE_CLIENT)
    client.trust.add(server.identity.cert_pem, "server", ROLE_SERVER)
    return server, client


@pytest.fixture
async def server(devices):
    server_dev, client = devices
    clients = ClientsManager()
    clients.add_client(
        ClientObj(uid=client.id, ip_addresses=["127.0.0.1"], hostname="client")
    )
    handler = ServerHandler(
        host="127.0.0.1",
        port=0,
        allowlist=clients,
        identity=server_dev.identity,
        trust=server_dev.trust,
        ssl_enabled=True,
    )
    assert await handler.start()
    yield handler
    await handler.stop()


def forget(server_handler, device):
    """What Server.remove_client() does to the TLS layer."""
    server_handler.trust.remove(device.id)
    server_handler.reload_trust()


async def first_message(port, device):
    """Open a session and return it with the first server message, or None."""
    context = build_context(ssl.Purpose.SERVER_AUTH, device.identity, device.trust)
    reader, writer = await open_channel("127.0.0.1", port, Channel.SESSION, context)
    exchange = MessageExchange(
        MessageExchangeConfig(max_chunk_size=4096, auto_chunk=True, auto_dispatch=False)
    )
    stream = StreamWrapper(reader=reader, writer=writer)
    await exchange.set_transport(stream.get_writer_call(), stream.get_reader_call())
    await exchange.start()
    message = await asyncio.wait_for(exchange.get_received_message(), 5)
    return exchange, writer, message


async def close(exchange, writer):
    await exchange.stop()
    writer.close()


# ---------------------------------------------------------------------------
# The server side of the signal
# ---------------------------------------------------------------------------


async def test_server_sends_its_request_first_even_to_a_duplicate(devices, server):
    """The invariant the client relies on: a duplicate session is not a
    close before the request, only a refused certificate is."""
    _, client = devices
    port = server._listener.port

    first, w1, request = await first_message(port, client)
    assert request is not None
    await first.send_handshake_message(
        ack=True,
        client_name=client.id,
        source="client",
        target="server",
        streams=[],
        capabilities={capabilities.KEYBOARD: capabilities.KEYBOARD_VERSION},
    )
    ack = await asyncio.wait_for(first.get_received_message(), 5)
    assert ack.payload["ack"] is True

    duplicate, w2, request = await first_message(port, client)
    try:
        assert request is not None, "a duplicate session must still get the request"
    finally:
        await close(duplicate, w2)
        await close(first, w1)


async def test_a_forgotten_device_is_closed_before_the_request(devices, server):
    _, client = devices
    forget(server, client)
    exchange, writer, request = await first_message(server._listener.port, client)
    await close(exchange, writer)
    assert request is None


# ---------------------------------------------------------------------------
# ConnectionHandler: the streak
# ---------------------------------------------------------------------------


def client_handler(port, device, unpaired):
    handler = ClientHandler(
        host="127.0.0.1",
        port=port,
        identity=device.identity,
        trust=device.trust,
        use_ssl=True,
        wait=0,
        open_streams=[],
        unpaired_callback=lambda client: unpaired.append(client),
        clients=ClientsManager(client_mode=True),
    )
    handler._client_obj = ClientObj(uid=device.id, hostname="client")
    return handler


async def attempt(handler):
    """One connect + handshake, as one turn of the core loop does."""
    assert await handler._connect()
    try:
        return await handler._handshake()
    finally:
        await handler._close_all_streams()


async def test_one_close_is_not_enough(devices, server):
    _, client = devices
    forget(server, client)
    unpaired = []
    handler = client_handler(server._listener.port, client, unpaired)

    assert await attempt(handler) is False
    assert unpaired == []

    assert await attempt(handler) is False
    assert len(unpaired) == 1

    # Once per streak, not once per close.
    assert await attempt(handler) is False
    assert len(unpaired) == 1
    assert await attempt(handler) is False
    assert len(unpaired) == 2


async def test_a_request_from_the_server_resets_the_streak(devices, server):
    server_dev, client = devices
    unpaired = []
    handler = client_handler(server._listener.port, client, unpaired)

    forget(server, client)
    assert await attempt(handler) is False

    server_dev.trust.add(client.identity.cert_pem, "client", ROLE_CLIENT)
    server.reload_trust()
    await attempt(handler)  # the request arrives, the outcome does not matter

    forget(server, client)
    assert await attempt(handler) is False
    assert unpaired == []


async def test_the_core_loop_reports_every_streak_and_keeps_retrying(devices, server):
    _, client = devices
    forget(server, client)
    unpaired = []
    handler = client_handler(server._listener.port, client, unpaired)
    handler.clients.add_client(ClientObj(uid=client.id, hostname="client"))

    assert await handler.start()
    try:
        for _ in range(200):
            if len(unpaired) >= 2:
                break
            await asyncio.sleep(0.05)
        assert len(unpaired) >= 2
        assert handler._running, "the loop must keep retrying"
    finally:
        await handler.stop()


# ---------------------------------------------------------------------------
# Client service: pairing again while running
# ---------------------------------------------------------------------------


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / ".state"))

    def _make(device, port=55655, server_id=None):
        client = Client(auto_load_config=False)
        client._identity = device.identity
        client._trust = device.trust
        client.config.ssl_enabled = True
        client._target = ("127.0.0.1", port)
        client._target_id = server_id
        client._running = True
        events = []
        client._notification_callback = AsyncMock(
            side_effect=lambda e: events.append(e)
        )
        client.request_pairing = AsyncMock(return_value=(True, 60, None))
        client.events = events
        return client

    return _make


def event_types(client):
    return [e.event_type for e in client.events]


async def wait_for(predicate, timeout=5.0):
    for _ in range(int(timeout / 0.02)):
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met")


async def test_a_pinned_server_asks_for_the_otp_again(devices, make_client):
    server_dev, device = devices
    client = make_client(device, server_id=server_dev.id)
    client.receive_certificate = AsyncMock(return_value=True)
    client.connection_handler = MagicMock()
    # Start-up already checked once: the future is done.
    await client._handle_certificate_check()
    assert client._needs_pairing() is False

    await client._on_unpaired_by_server(None)
    assert client._needs_pairing() is True
    await wait_for(lambda: NotificationEventType.OTP_NEEDED in event_types(client))
    client.request_pairing.assert_awaited_once()

    assert await client.set_otp("123456")
    await asyncio.wait_for(client._repair_task, 5)
    client.receive_certificate.assert_awaited_once_with(otp="123456")
    client.connection_handler.invalidate_ssl_context.assert_called_once()
    assert client._needs_pairing() is False
    # Nothing was removed from our trust store.
    assert device.trust.contains(server_dev.id)


async def test_a_second_report_does_not_start_another_pairing(devices, make_client):
    server_dev, device = devices
    client = make_client(device, server_id=server_dev.id)
    client.receive_certificate = AsyncMock(return_value=True)

    await client._on_unpaired_by_server(None)
    task = client._repair_task
    await wait_for(lambda: NotificationEventType.OTP_NEEDED in event_types(client))
    await client._on_unpaired_by_server(None)
    assert client._repair_task is task
    assert event_types(client).count(NotificationEventType.OTP_NEEDED) == 1

    assert await client.set_otp("123456")
    await asyncio.wait_for(task, 5)


async def test_a_failed_pairing_is_reported_and_can_be_retried(devices, make_client):
    server_dev, device = devices
    client = make_client(device, server_id=server_dev.id)
    client.receive_certificate = AsyncMock(
        side_effect=CertificateSharingError("Pairing failed: INVALID_OTP")
    )

    await client._on_unpaired_by_server(None)
    await wait_for(lambda: NotificationEventType.OTP_NEEDED in event_types(client))
    assert await client.set_otp("000000")
    await asyncio.wait_for(client._repair_task, 5)

    errors = [
        e for e in client.events if e.event_type == NotificationEventType.SERVICE_ERROR
    ]
    assert len(errors) == 1
    assert errors[0].data["reason"] == "pairing_failed"
    assert "INVALID_OTP" in errors[0].data["error"]
    assert client._force_pairing is False

    # The next streak asks again.
    await client._on_unpaired_by_server(None)
    await wait_for(
        lambda: event_types(client).count(NotificationEventType.OTP_NEEDED) == 2
    )
    client._otp_received.cancel()
    await asyncio.wait_for(client._repair_task, 5)


async def test_stop_while_waiting_for_the_otp_ends_quietly(devices, make_client):
    server_dev, device = devices
    client = make_client(device, server_id=server_dev.id)
    client.receive_certificate = AsyncMock(return_value=True)

    await client._on_unpaired_by_server(None)
    await wait_for(lambda: NotificationEventType.OTP_NEEDED in event_types(client))
    await client._futures_cleanup()  # what stop() does first
    await asyncio.wait_for(client._repair_task, 5)

    assert not client._repair_task.cancelled()
    assert client._repair_task.exception() is None
    assert client._force_pairing is False
    client.receive_certificate.assert_not_awaited()
    assert NotificationEventType.SERVICE_ERROR not in event_types(client)


# ---------------------------------------------------------------------------
# The whole story on real sockets
# ---------------------------------------------------------------------------


async def test_removed_client_pairs_again_and_reconnects(devices, server, make_client):
    """Paired, removed on the server, asked for the OTP, paired, connected:
    without a restart and without touching the client trust store."""
    server_dev, device = devices

    async def on_paired(device_id, peer_ip):
        server.reload_trust()

    sharing = CertificateSharing(
        server_dev.identity,
        server_dev.trust,
        timeout=30,
        paired_callback=on_paired,
        pairing_cooldown=0,
    )
    sharing.start()
    server.set_pairing_handler(sharing.handle)
    port = server._listener.port

    client = make_client(device, port=port, server_id=server_dev.id)
    del client.request_pairing  # the real one, over the pairing channel
    connected = asyncio.Event()

    handler = ClientHandler(
        host="127.0.0.1",
        port=port,
        identity=device.identity,
        trust=device.trust,
        use_ssl=True,
        wait=0,
        open_streams=[],
        unpaired_callback=client._on_unpaired_by_server,
        connected_callback=lambda _client: connected.set(),
        clients=ClientsManager(client_mode=True),
    )
    handler.clients.add_client(ClientObj(uid=device.id, hostname="client"))
    client.connection_handler = handler

    forget(server, device)
    assert await handler.start()
    try:
        await wait_for(
            lambda: NotificationEventType.OTP_NEEDED in event_types(client), 10
        )
        otp, _ = await sharing.ensure_active_otp()
        assert await client.set_otp(otp)
        await asyncio.wait_for(client._repair_task, 10)
        assert server_dev.trust.contains(device.id)

        await asyncio.wait_for(connected.wait(), 15)
        assert device.trust.contains(server_dev.id)
        assert NotificationEventType.SERVICE_ERROR not in event_types(client)
    finally:
        await handler.stop()
        await sharing.stop()
