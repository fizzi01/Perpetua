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
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from config import ApplicationConfig, ClientConfig, ServerConfig
from model.client import ClientObj
from network.connection.server import ConnectionHandler
from service.client import Client
from service.server import Server
from utils.crypto.tls import build_context
from utils.crypto.trust import ROLE_CLIENT, ROLE_SERVER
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
    rejections = []
    server.connection_handler = ConnectionHandler(
        host="127.0.0.1",
        port=0,
        allowlist=server.config.clients_manager,
        identity=server._identity,
        trust=server._trust,
        ssl_enabled=True,
        rejected_callback=lambda *args: rejections.append(args),
    )
    assert await server.connection_handler.start()
    assert await server.start_pairing_service()
    server.rejections = rejections
    yield server, client
    await server.connection_handler.stop()


def data_port(server):
    return server.connection_handler._listener.port


async def pair(server, client):
    otp, _ = await server._cert_sharing.ensure_active_otp()
    return await client.receive_certificate(
        otp, server_host="127.0.0.1", server_port=data_port(server)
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
    port = data_port(server)
    assert await first_byte(port, client) == b""
    assert await pair(server, client) is True
    assert await first_byte(port, client) != b""


async def test_pairing_needs_only_the_server_address(services):
    """No mDNS and no port: pairing rides the data port of the chosen server."""
    server, client = services
    client._found_services = []
    client._set_target("127.0.0.1", data_port(server), None)
    otp, _ = await server._cert_sharing.ensure_active_otp()
    assert await client.receive_certificate(otp) is True
    assert client._target_id == server._identity.device_id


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
    assert await pair(server, client) is True
    device_id = client._identity.device_id
    server.config.add_client(client=ClientObj(uid=device_id))
    port = data_port(server)
    assert await first_byte(port, client) != b""

    assert await server.remove_client(uid=device_id, auto_save=False)
    assert not server._trust.contains(device_id)
    assert await first_byte(port, client) == b""


async def test_identity_probe_reads_the_server_without_alerting_it(services):
    server, client = services
    port = data_port(server)
    assert await client._probe_identity("127.0.0.1", port) == server._identity.device_id
    await asyncio.sleep(0.2)
    assert server.rejections == []
    await server.connection_handler.stop()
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


# ---------------------------------------------------------------------------
# Roles swapped: one pairing, used the other way round
# ---------------------------------------------------------------------------


async def test_a_client_turned_server_is_listed_once_connected(services, monkeypatch):
    """The old server connects to its old client: the Servers list shows it."""
    server, client = services
    peer_id = client._trust.add(server._identity.cert_pem, "old-client", ROLE_CLIENT)
    assert client.get_paired_servers() == []
    for name in ("_initialize_components", "save_config", "_send_notification"):
        monkeypatch.setattr(client, name, AsyncMock())
    client.connection_handler = SimpleNamespace(
        server_id=peer_id, host="10.0.0.7", port=55655
    )

    await client._on_connected(ClientObj(uid=client._identity.device_id))

    [listed] = client.get_paired_servers()
    assert listed["device_id"] == peer_id and listed["in_use"] is True
    assert client.get_security_info()["server"]["device_id"] == peer_id
    assert sorted(client._trust.get(peer_id).roles) == [ROLE_CLIENT, ROLE_SERVER]


async def test_a_server_turned_client_is_counted_once_connected(services, monkeypatch):
    server, client = services
    peer_id = server._trust.add(client._identity.cert_pem, "old-server", ROLE_SERVER)
    assert server.get_security_info()["paired_clients"] == 0
    for name in ("save_config", "_send_notification"):
        monkeypatch.setattr(server, name, AsyncMock())

    await server._on_client_connected(ClientObj(uid=peer_id), streams=[])

    assert server.get_security_info()["paired_clients"] == 1
    assert sorted(server._trust.get(peer_id).roles) == [ROLE_CLIENT, ROLE_SERVER]


async def test_removing_a_client_keeps_it_as_our_server(services):
    """Only the client role goes: connecting as a client needs approval again."""
    server, client = services
    peer_id = server._trust.add(client._identity.cert_pem, "peer", ROLE_SERVER)
    server._trust.grant(peer_id, ROLE_CLIENT)
    server.config.add_client(client=ClientObj(uid=peer_id))

    assert await server.remove_client(uid=peer_id, auto_save=False)
    assert server._trust.get(peer_id).roles == [ROLE_SERVER]
    assert server.config.get_client(uid=peer_id) is None


async def test_unpairing_a_server_forgets_it_in_both_roles(services):
    server, client = services
    peer_id = client._trust.add(server._identity.cert_pem, "peer", ROLE_SERVER)
    client._trust.grant(peer_id, ROLE_CLIENT)

    assert await client.unpair_server(peer_id) is True
    assert not client._trust.contains(peer_id)


async def test_a_peer_that_was_only_our_client_cannot_be_unpaired_as_server(services):
    server, client = services
    peer_id = client._trust.add(server._identity.cert_pem, "peer", ROLE_CLIENT)
    assert await client.unpair_server(peer_id) is False
    assert client._trust.contains(peer_id)


async def test_security_info_before_and_after_pairing(services):
    server, client = services
    before = server.get_security_info()
    assert before["device_id"] == server._identity.device_id == server.config.uid
    assert (before["key_algorithm"], before["key_size"]) == ("EC", 256)
    assert before["paired_clients"] == 0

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
