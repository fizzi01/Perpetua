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

"""Server selection on the client.

The address in use is runtime state: discovery never writes the settings. In
automatic mode the client follows the paired servers; a reachable target is
never touched.
"""

import asyncio

import pytest

from service import Service
from service.client import ClientAbortedError, Client
from utils.crypto.identity import DeviceIdentity
from utils.crypto.trust import ROLE_SERVER


@pytest.fixture
async def client(app_config, client_config):
    """Async on purpose: Client.__init__ builds Futures/Locks that must bind
    to the loop the test runs on."""
    client_config.set_server_connection(host="", hostname="", port=55655)
    return Client(
        app_config=app_config,
        client_config=client_config,
        auto_load_config=False,
    )


@pytest.fixture
def reachable(client, monkeypatch):
    """Make _probe_tcp answer from a set of live addresses; records the calls."""
    calls: list[tuple[str, int]] = []
    live: set[str] = set()

    async def _probe(host, port, timeout=None):
        calls.append((host, port))
        return host in live

    monkeypatch.setattr(client, "_probe_tcp", _probe)

    class _Control:
        probes = calls

        @staticmethod
        def set_live(*addresses):
            live.clear()
            live.update(addresses)

    return _Control


@pytest.fixture
def paired(client, tmp_path):
    """Pair the client with a new server and return its device id."""
    count = 0

    def _pair(address="", port=0):
        nonlocal count
        count += 1
        identity = DeviceIdentity(tmp_path / f"server{count}")
        identity.ensure()
        device_id = client._trust.add(identity.cert_pem, f"server{count}", ROLE_SERVER)
        if address:
            client._trust.mark_connected(device_id, address, port)
        return device_id

    return _pair


def _svc(uid="srv-1", addresses=("10.0.0.1",), port=5555, hostname="server-host"):
    return Service(
        f"{uid}._perpetua._tcp.local.",
        addresses[0],
        port,
        uid=uid,
        hostname=hostname,
        addresses=list(addresses),
    )


def _settings(client):
    config = client.config
    return config.get_server_host(), config.get_server_hostname()


class TestChooseServer:
    @pytest.mark.anyio
    async def test_picks_the_reachable_candidate(self, client, reachable):
        client._found_services = [_svc(addresses=("10.0.0.1", "192.168.1.20"))]
        reachable.set_live("192.168.1.20")

        assert await client.choose_server("srv-1") is True
        assert client.get_target() == ("192.168.1.20", 5555)
        assert _settings(client) == ("", "")

    @pytest.mark.anyio
    async def test_falls_back_to_preferred_when_none_answer(self, client, reachable):
        """A server still booting is the common case: keep something to retry."""
        client._found_services = [_svc(addresses=("10.0.0.1", "192.168.1.20"))]
        reachable.set_live()

        assert await client.choose_server("srv-1") is True
        assert client.get_target() == ("10.0.0.1", 5555)

    @pytest.mark.anyio
    async def test_unknown_uid_reports_failure(self, client, reachable):
        client._found_services = [_svc(uid="srv-1")]
        assert await client.choose_server("does-not-exist") is False


class TestRetarget:
    @pytest.mark.anyio
    async def test_advertised_target_costs_no_probe(self, client, reachable, paired):
        server = paired()
        client._found_services = [_svc(uid=server, addresses=("10.0.0.1", "10.0.0.2"))]
        client._set_target("10.0.0.2", 5555, server)

        await client._retarget_inner()
        assert client.get_target() == ("10.0.0.2", 5555)
        assert reachable.probes == []

    @pytest.mark.anyio
    async def test_unadvertised_but_reachable_target_is_kept(
        self, client, reachable, paired
    ):
        server = paired()
        client._found_services = [_svc(uid=server, addresses=("10.0.0.1",))]
        client._set_target("172.16.0.9", 5555, server)
        reachable.set_live("172.16.0.9", "10.0.0.1")

        await client._retarget_inner()
        assert client.get_target() == ("172.16.0.9", 5555)

    @pytest.mark.anyio
    async def test_dead_target_follows_the_server(self, client, reachable, paired):
        server = paired()
        client._found_services = [_svc(uid=server, addresses=("10.0.0.1", "10.0.0.2"))]
        client._set_target("172.16.0.9", 5555, server)
        reachable.set_live("10.0.0.2")

        await client._retarget_inner()
        assert client.get_target() == ("10.0.0.2", 5555)
        assert _settings(client) == ("", "")

    @pytest.mark.anyio
    async def test_another_paired_server_takes_over(self, client, reachable, paired):
        gone, other = paired(), paired()
        client._found_services = [_svc(uid=other, addresses=("10.0.0.7",))]
        client._set_target("172.16.0.9", 5555, gone)
        reachable.set_live("10.0.0.7")

        await client._retarget_inner()
        assert client.get_target() == ("10.0.0.7", 5555)
        assert client._target_id == other

    @pytest.mark.anyio
    async def test_nothing_reachable_leaves_the_target(self, client, reachable, paired):
        server = paired()
        client._found_services = [_svc(uid=server, addresses=("10.0.0.1",))]
        client._set_target("172.16.0.9", 5555, server)
        reachable.set_live()

        await client._retarget_inner()
        assert client.get_target() == ("172.16.0.9", 5555)

    @pytest.mark.anyio
    async def test_budget_overrun_leaves_the_target(self, client, paired, monkeypatch):
        server = paired()
        client._found_services = [_svc(uid=server, addresses=("10.0.0.1",))]
        client._set_target("172.16.0.9", 5555, server)

        async def _hang(*_a, **_k):
            await asyncio.sleep(10)

        monkeypatch.setattr(client, "_probe_tcp", _hang)
        monkeypatch.setattr(client, "RECONCILE_BUDGET", 0.1)
        await client._retarget()
        assert client.get_target() == ("172.16.0.9", 5555)


class TestDiscovery:
    @pytest.mark.anyio
    async def test_discover_returns_before_probes_finish(
        self, client, paired, monkeypatch
    ):
        """Probing inline would nearly triple the discovery period."""
        server = paired()
        client._running = True
        client._set_target("172.16.0.9", 5555, server)
        release = asyncio.Event()

        async def _blocked(*_a, **_k):
            await release.wait()
            return True

        monkeypatch.setattr(client, "_probe_tcp", _blocked)
        monkeypatch.setattr(
            "service.client.ServiceDiscovery",
            lambda *a, **k: _StubDiscovery([_svc(uid=server, addresses=("10.0.0.1",))]),
        )

        await asyncio.wait_for(client.discover_servers(), timeout=1.0)
        first = client._reconcile_task
        assert first is not None and not first.done()
        await client.discover_servers()
        assert client._reconcile_task is first  # one in flight at a time
        release.set()
        await first

    @pytest.mark.anyio
    async def test_fixed_address_is_never_retargeted(self, client, monkeypatch):
        client._running = True
        client.config.set_server_connection(host="10.0.0.9")
        monkeypatch.setattr(
            "service.client.ServiceDiscovery",
            lambda *a, **k: _StubDiscovery([_svc()]),
        )
        await client.discover_servers()
        assert client._reconcile_task is None


class TestAutomaticChoice:
    @pytest.mark.anyio
    async def test_paired_server_comes_before_unpaired_ones(
        self, client, reachable, paired
    ):
        server = paired()
        client._found_services = [
            _svc(uid="stranger", addresses=("10.0.0.3",)),
            _svc(uid=server, addresses=("10.0.0.4",)),
        ]
        reachable.set_live("10.0.0.3", "10.0.0.4")
        client._is_starting.set()

        assert await client._choose_automatically() is True
        assert client.get_target() == ("10.0.0.4", 5555)
        assert client._needs_pairing() is False

    @pytest.mark.anyio
    async def test_last_known_address_works_without_mdns(
        self, client, reachable, paired, monkeypatch
    ):
        server = paired("10.0.0.8", 55655)
        monkeypatch.setattr(
            "service.client.ServiceDiscovery", lambda *a, **k: _StubDiscovery([])
        )
        reachable.set_live("10.0.0.8")
        client._is_starting.set()

        assert await client._choose_automatically() is True
        assert client.get_target() == ("10.0.0.8", 55655)
        assert client._target_id == server

    @pytest.mark.anyio
    async def test_most_recent_server_wins(self, client, reachable, paired):
        older = paired("10.0.0.5", 5555)
        newer = paired("10.0.0.6", 5555)
        reachable.set_live("10.0.0.5", "10.0.0.6")
        client._found_services = [
            _svc(uid=older, addresses=("10.0.0.5",)),
            _svc(uid=newer, addresses=("10.0.0.6",)),
        ]
        client._is_starting.set()

        assert await client._choose_automatically() is True
        assert client._target_id == newer

    @pytest.mark.anyio
    async def test_a_single_unpaired_server_is_paired_with(self, client, reachable):
        client._found_services = [_svc(uid="stranger", addresses=("10.0.0.3",))]
        reachable.set_live("10.0.0.3")
        client._is_starting.set()

        assert await client._choose_automatically() is True
        assert client.get_target() == ("10.0.0.3", 5555)
        assert client._needs_pairing() is True

    @pytest.mark.anyio
    async def test_waits_for_a_server_until_stopped(self, client, monkeypatch):
        monkeypatch.setattr(
            "service.client.ServiceDiscovery", lambda *a, **k: _StubDiscovery([])
        )
        monkeypatch.setattr(client, "DISCOVERY_RETRY_INTERVAL", 0.05)
        client.config.set_server_connection(auto_reconnect=True)
        client._is_starting.set()

        waiting = asyncio.ensure_future(client._choose_automatically())
        await asyncio.sleep(0.2)
        assert not waiting.done()
        client._is_starting.clear()
        with pytest.raises(ClientAbortedError):
            await asyncio.wait_for(waiting, 1)


class _StubDiscovery:
    def __init__(self, services):
        self._services = services

    async def discover_services(self):
        return list(self._services)
