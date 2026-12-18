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

"""Client commands of the daemon take the device id only."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from daemon import Daemon


@pytest.fixture
def daemon():
    daemon = Daemon()
    daemon._server = MagicMock()
    daemon._server.remove_client = AsyncMock(return_value=True)
    daemon._server.set_client_layout = AsyncMock(return_value=MagicMock())
    daemon._server.edit_client = AsyncMock()
    daemon._notification_manager.notify_command_error = AsyncMock()
    daemon._notification_manager.notify_command_success = AsyncMock()
    return daemon


@pytest.mark.parametrize(
    ("handler", "server_call", "extra"),
    [
        ("_handle_remove_client", "remove_client", {}),
        ("_handle_set_client_layout", "set_client_layout", {"placements": []}),
        ("_handle_edit_client", "edit_client", {"new_screen_position": "left"}),
    ],
)
async def test_hostname_or_ip_is_not_a_client_key(daemon, handler, server_call, extra):
    await getattr(daemon, handler)(
        {"hostname": "laptop", "ip_address": "10.0.0.5", **extra}
    )
    daemon._notification_manager.notify_command_error.assert_awaited_once()
    getattr(daemon._server, server_call).assert_not_awaited()

    await getattr(daemon, handler)({"client_uid": "A" * 52, **extra})
    getattr(daemon._server, server_call).assert_awaited_once()
