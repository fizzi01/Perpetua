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
"""Daemon commands of the layout in force: STATUS fields and the ack."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from daemon import Daemon
from model.placement import Placement
from utils.screen import LayoutResolution, resolve_layout
from utils.screen import ClientLayoutInput
from model.monitor import MonitorInfo

A = MonitorInfo(0, 0, 0, 1920, 1080, is_primary=True)
B = MonitorInfo(1, 1920, 0, 3840, 1080)


def _pushed() -> LayoutResolution:
    # A new server monitor B covers the client: it is pushed out, an update.
    return resolve_layout(
        [A, B],
        [ClientLayoutInput("c1", (Placement(0, 1920, 0, 1920, 1080),), frozenset({0}))],
    )


@pytest.fixture
def daemon():
    daemon = Daemon()
    daemon._server = MagicMock()
    daemon._server.ack_layout_update = AsyncMock()
    daemon._server.set_layout = AsyncMock(return_value=[])
    daemon._notification_manager.notify_command_error = AsyncMock()
    daemon._notification_manager.notify_command_success = AsyncMock()
    return daemon


async def test_status_carries_the_layout_status(daemon):
    status = _pushed().status(None)
    daemon._server_config = MagicMock(to_dict=lambda: {})
    daemon._server.get_layout_status = lambda: status
    daemon._server.get_pending_approvals = lambda: []
    await daemon._handle_status({})
    result = daemon._notification_manager.notify_command_success.await_args.kwargs[
        "result_data"
    ]
    for key, value in status.items():
        assert result["server_info"][key] == value
    assert result["server_info"]["layout_alert"] == "update"


async def test_ack_reaches_the_server(daemon):
    await daemon._handle_ack_layout_update({"resolution_id": "abc"})
    daemon._server.ack_layout_update.assert_awaited_once_with("abc")
    daemon._notification_manager.notify_command_success.assert_awaited_once()


async def test_ack_without_a_server_is_an_error(daemon):
    daemon._server = None
    await daemon._handle_ack_layout_update({"resolution_id": "abc"})
    daemon._notification_manager.notify_command_error.assert_awaited_once()
    daemon._notification_manager.notify_command_success.assert_not_awaited()


async def test_set_layout_sends_the_whole_batch(daemon):
    layout = {"c1": [Placement(0, 1920, 0, 1920, 1080).to_dict()], "c2": None}
    await daemon._handle_set_layout({"layout": layout})
    daemon._server.set_layout.assert_awaited_once_with({"c1": layout["c1"], "c2": []})
    daemon._notification_manager.notify_command_success.assert_awaited_once()


@pytest.mark.parametrize("params", [{}, {"layout": [1, 2]}])
async def test_set_layout_needs_a_map(daemon, params):
    await daemon._handle_set_layout(params)
    daemon._server.set_layout.assert_not_awaited()
    daemon._notification_manager.notify_command_error.assert_awaited_once_with(
        "set_layout", "Must provide layout"
    )


async def test_a_rejected_layout_is_reported(daemon):
    daemon._server.set_layout = AsyncMock(side_effect=ValueError("c1: overlaps"))
    await daemon._handle_set_layout({"layout": {"c1": []}})
    daemon._notification_manager.notify_command_error.assert_awaited_once_with(
        "set_layout", "c1: overlaps"
    )
    daemon._notification_manager.notify_command_success.assert_not_awaited()
