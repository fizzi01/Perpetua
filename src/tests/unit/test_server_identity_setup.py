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

"""The server device identity does not depend on the network or the hostname."""

import pytest

from service import server as server_module
from service.server import Server
from utils import net as net_module
from utils.crypto.trust import is_device_id


@pytest.fixture
def offline(monkeypatch):
    """A machine with no usable network interface."""
    monkeypatch.setattr(net_module, "list_local_interfaces", lambda *_a, **_k: [])
    monkeypatch.setattr(server_module.socket, "gethostname", lambda: "test-host.local")


def _make_server(app_config, server_config) -> Server:
    server_config.enable_ssl()
    return Server(
        app_config=app_config,
        server_config=server_config,
        auto_load_config=False,
    )


def test_identity_is_created_without_network(offline, app_config, server_config):
    server = _make_server(app_config, server_config)
    assert is_device_id(server._identity.device_id)
    assert server_config.ssl_enabled is True


def test_identity_survives_an_unusable_hostname(
    offline, app_config, server_config, monkeypatch
):
    monkeypatch.setattr(server_module.socket, "gethostname", lambda: "bad host_name")
    server = _make_server(app_config, server_config)
    assert is_device_id(server._identity.device_id)


def test_identity_is_stable_across_restarts(offline, app_config, server_config):
    first = _make_server(app_config, server_config)._identity.device_id
    second = _make_server(app_config, server_config)._identity.device_id
    assert first == second
