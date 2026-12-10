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
"""SHARE_CERTIFICATE reports the time a reused OTP has left, not the request."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from daemon import Daemon
from event.notification import OtpGeneratedEvent
from service.server import Server


@pytest.fixture
def daemon():
    daemon = Daemon()
    daemon._server = MagicMock()
    daemon._server.is_running = lambda: True
    daemon._notification_manager.send = AsyncMock()
    daemon._notification_manager.notify_command_error = AsyncMock()
    daemon._notification_manager.notify_command_success = AsyncMock()
    return daemon


async def test_daemon_reports_the_remaining_seconds(daemon):
    # The OTP was generated earlier and has 12 of its 30 seconds left.
    daemon._server.share_certificate = AsyncMock(return_value=("123456", 12))
    await daemon._handle_share_certificate({"timeout": 30})

    result = daemon._notification_manager.notify_command_success.await_args.kwargs[
        "result_data"
    ]
    assert result["otp"] == "123456"
    assert result["timeout"] == 12
    event = daemon._notification_manager.send.await_args.args[0]
    assert isinstance(event, OtpGeneratedEvent)
    assert event.data["timeout"] == 12


async def test_daemon_reports_an_error_without_otp(daemon):
    daemon._server.share_certificate = AsyncMock(return_value=(None, 0))
    await daemon._handle_share_certificate({"timeout": 30})

    daemon._notification_manager.notify_command_error.assert_awaited_once()
    daemon._notification_manager.notify_command_success.assert_not_awaited()


@pytest.fixture
def server(app_config, server_config):
    server_config.enable_ssl()
    server = Server(
        app_config=app_config, server_config=server_config, auto_load_config=False
    )
    server._cert_sharing = MagicMock()
    server._cert_sharing.is_active = lambda: True
    return server


async def test_server_returns_the_remaining_seconds(server):
    server._cert_sharing.ensure_active_otp = AsyncMock(return_value=("123456", 12))
    assert await server.share_certificate(timeout=30) == ("123456", 12)


async def test_server_without_sharing_returns_no_otp(server):
    server._cert_sharing.is_active = lambda: False
    assert await server.share_certificate(timeout=30) == (None, 0)
