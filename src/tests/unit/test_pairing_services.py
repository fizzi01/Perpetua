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

"""Pairing through the services: the client pins the server, and the running
server trusts the client without a restart."""

import asyncio
import ssl
from unittest.mock import AsyncMock

import pytest

from config import ApplicationConfig, ClientConfig, ServerConfig
from model.client import ClientObj
from model.client import ClientsManager
from network.connection.server import ConnectionHandler
from service.client import Client
from service.server import Server
from utils.crypto.tls import build_context
from utils.net.channel import Channel, open_channel


def _app_config(path):
    config = ApplicationConfig()
    config.set_save_path(str(path))
    return config


@pytest.fixture
async def services(tmp_path):
    server_app, client_app = _app_config(tmp_path / "s"), _app_config(tmp_path / "c")
    server = Server(
        app_config=server_app,
        server_config=ServerConfig(server_app),
        auto_load_config=False,
    )
    client = Client(
        app_config=client_app,
        client_config=ClientConfig(client_app),
        auto_load_config=False,
    )
    assert await server.start_pairing_service(host="127.0.0.1", port=0)
    yield server, client
    await server.stop_cert_sharing()


async def pair(server, client):
    otp, _ = await server._cert_sharing.ensure_active_otp()
    return await client.receive_certificate(
        otp, server_host="127.0.0.1", server_port=server.get_pairing_actual_port()
    )


async def first_byte(port, client):
    """What the server sends after TLS, or b"" when it refuses the client."""
    context = build_context(ssl.Purpose.SERVER_AUTH, client._identity, client._trust)
    try:
        reader, writer = await open_channel("127.0.0.1", port, Channel.SESSION, context)
    except (OSError, ssl.SSLError):
        return b""
    try:
        return await asyncio.wait_for(reader.read(1), 3)
    except (OSError, ssl.SSLError):
        return b""
    finally:
        writer.close()


async def test_client_pins_the_server_and_uses_its_device_id(services):
    server, client = services
    client.config.ssl_enabled = False
    assert client._needs_pairing() is False
    client.config.ssl_enabled = True
    assert client._needs_pairing() is True

    assert await pair(server, client) is True
    assert client._target_id == server._identity.device_id
    assert "uid" not in client.config.server_info.to_dict()
    assert client.has_certificate() and not client._needs_pairing()
    assert client.config.get_uid() == client._identity.device_id
    assert server._trust.device_ids() == [client._identity.device_id]


async def test_running_server_trusts_a_new_pairing(services):
    server, client = services
    handler = ConnectionHandler(
        host="127.0.0.1",
        port=0,
        allowlist=ClientsManager(),
        identity=server._identity,
        trust=server._trust,
        ssl_enabled=True,
    )
    assert await handler.start()
    server.connection_handler = handler
    try:
        port = handler._listener.port
        assert await first_byte(port, client) == b""
        assert await pair(server, client) is True
        assert await first_byte(port, client) != b""
    finally:
        server.connection_handler = None
        await handler.stop()


@pytest.mark.parametrize("host", ["", "10.0.0.5"])
async def test_server_change_leaves_the_address_settings_alone(services, host):
    server, client = services
    server_id = client._trust.add(server._identity.cert_pem, "server-host", "server")
    client.config.set_server_connection(host=host, hostname="", port=55655)

    await client._on_server_changed(server_id)

    assert client._target_id == server_id
    assert client.config.get_server_host() == host
    assert client.config.get_server_hostname() == ""
    assert client.config.get_server_port() == 55655


async def test_approved_client_is_stored_with_its_device_id(services):
    server, client = services
    device_id = client._identity.device_id
    request = asyncio.ensure_future(
        server._request_client_approval("10.0.0.9", "Mac di Fede", device_id)
    )
    for _ in range(50):
        if server._pending_approvals:
            break
        await asyncio.sleep(0.01)
    assert await server.approve_pending_client(device_id)
    record = await asyncio.wait_for(request, 3)
    assert record.uid == device_id
    assert record.host_name == "Mac di Fede"
    assert server.config.get_client(uid=device_id) is record


async def test_two_devices_from_one_address_get_two_prompts(services):
    server, _ = services
    first, second = "A" * 52, "B" * 52
    requests = [
        asyncio.ensure_future(server._request_client_approval("10.0.0.9", name, uid))
        for name, uid in (("first", first), ("second", second))
    ]
    for _ in range(50):
        if len(server._pending_approvals) == 2:
            break
        await asyncio.sleep(0.01)
    assert {p["uid"] for p in server.get_pending_approvals()} == {first, second}

    assert await server.deny_pending_client(second)
    assert await server.approve_pending_client(first)
    approved, denied = await asyncio.wait_for(asyncio.gather(*requests), 3)
    assert approved.uid == first and denied is None


async def test_removed_client_is_refused_by_tls(services):
    server, client = services
    handler = ConnectionHandler(
        host="127.0.0.1",
        port=0,
        allowlist=server.config.clients_manager,
        identity=server._identity,
        trust=server._trust,
        ssl_enabled=True,
    )
    assert await handler.start()
    server.connection_handler = handler
    try:
        assert await pair(server, client) is True
        device_id = client._identity.device_id
        server.config.add_client(client=ClientObj(uid=device_id))
        port = handler._listener.port
        assert await first_byte(port, client) != b""

        assert await server.remove_client(uid=device_id, auto_save=False)
        assert not server._trust.contains(device_id)
        assert await first_byte(port, client) == b""
    finally:
        server.connection_handler = None
        await handler.stop()


async def test_identity_probe_reads_the_server_without_alerting_it(services):
    server, client = services
    rejections = []
    handler = ConnectionHandler(
        host="127.0.0.1",
        port=0,
        allowlist=ClientsManager(),
        identity=server._identity,
        trust=server._trust,
        ssl_enabled=True,
        rejected_callback=lambda *args: rejections.append(args),
    )
    assert await handler.start()
    try:
        port = handler._listener.port
        assert await client._probe_identity("127.0.0.1", port) == (
            server._identity.device_id
        )
        await asyncio.sleep(0.2)
        assert rejections == []
    finally:
        await handler.stop()
    assert await client._probe_identity("127.0.0.1", port) is None


async def test_paired_servers_are_listed_and_can_be_unpaired(services):
    server, client = services
    assert await pair(server, client) is True
    server_id = server._identity.device_id

    [listed] = client.get_paired_servers()
    assert listed["device_id"] == server_id and listed["in_use"] is False

    assert await client.unpair_server(server_id) is True
    assert client.get_paired_servers() == []
    assert client._needs_pairing() is True
    assert await client.unpair_server(server_id) is False


async def test_unpairing_the_server_in_use_ends_the_session(services, monkeypatch):
    server, client = services
    assert await pair(server, client) is True
    stop = AsyncMock()
    monkeypatch.setattr(client, "stop", stop)
    client._running = True

    assert await client.unpair_server(server._identity.device_id) is True
    await asyncio.sleep(0)
    stop.assert_awaited_once()


async def test_security_info_before_and_after_pairing(services):
    server, client = services
    before = server.get_security_info()
    assert before["device_id"] == server._identity.device_id == server.config.uid
    assert (before["key_algorithm"], before["key_size"]) == ("EC", 256)
    assert before["paired_clients"] == 0
    assert before["pairing_port"] == server.get_pairing_actual_port()

    info = client.get_security_info()
    assert info["device_id"] == client._identity.device_id
    assert info["paired_servers"] == 0 and info["server"] is None
    assert info["mutual_tls_available"] is False

    assert await pair(server, client) is True
    assert server.get_security_info()["paired_clients"] == 1
    info = client.get_security_info()
    assert info["paired_servers"] == 1
    assert info["server"]["device_id"] == server._identity.device_id
    assert info["mutual_tls_available"] is True
