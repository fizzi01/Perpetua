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

"""A server whose start() is in progress counts as running."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from service.server import Server


def _make_server(app_config, server_config) -> Server:
    return Server(
        app_config=app_config,
        server_config=server_config,
        auto_load_config=False,
    )


def _gate_start(server: Server, result: bool = True) -> asyncio.Event:
    """Replace the real start work with one that waits for the returned gate."""
    gate = asyncio.Event()

    async def _start() -> bool:
        await gate.wait()
        if result:
            server._running = True
        return result

    server._start = _start
    return gate


async def _until(predicate, timeout: float = 2.0) -> None:
    async def _poll():
        while not predicate():
            await asyncio.sleep(0)

    await asyncio.wait_for(_poll(), timeout)


@pytest.mark.anyio
async def test_starting_server_is_running(app_config, server_config):
    server = _make_server(app_config, server_config)
    gate = _gate_start(server)

    start = asyncio.create_task(server.start())
    await _until(server._is_starting.is_set)
    assert server.is_running() is True

    gate.set()
    assert await start is True
    assert server.is_running() is True
    assert server._is_starting.is_set() is False


@pytest.mark.anyio
async def test_failed_start_is_not_running(app_config, server_config):
    server = _make_server(app_config, server_config)
    gate = _gate_start(server, result=False)

    start = asyncio.create_task(server.start())
    await _until(server._is_starting.is_set)
    gate.set()

    assert await start is False
    assert server.is_running() is False


@pytest.mark.anyio
async def test_second_start_while_starting_is_refused(app_config, server_config):
    server = _make_server(app_config, server_config)
    gate = _gate_start(server)

    first = asyncio.create_task(server.start())
    await _until(server._is_starting.is_set)

    assert await server.start() is False

    gate.set()
    assert await first is True


@pytest.mark.anyio
async def test_stop_while_starting_waits_and_stops(app_config, server_config):
    """A stop during start must not leave the server to come up afterwards."""
    server = _make_server(app_config, server_config)
    server.CLEANUP_DELAY = 0
    gate = _gate_start(server)

    start = asyncio.create_task(server.start())
    await _until(server._is_starting.is_set)

    stop = asyncio.create_task(server.stop())
    await asyncio.sleep(0.05)
    assert not stop.done()

    gate.set()
    assert await start is True
    await asyncio.wait_for(stop, 5)

    assert server.is_running() is False


@pytest.mark.anyio
async def test_abandon_clears_starting(app_config, server_config):
    server = _make_server(app_config, server_config)
    gate = _gate_start(server)

    start = asyncio.create_task(server.start())
    await _until(server._is_starting.is_set)

    server.abandon()
    assert server.is_running() is False

    gate.set()
    await start


@pytest.mark.anyio
async def test_service_choice_keeps_a_starting_server(
    daemon_instance, server_config, client_config
):
    """The GUI's default choice must not drop a server that is still starting.

    Autostart with ``--server`` starts the server while the GUI connects and
    sends its service choice. Dropping the instance then left it to finish
    starting unseen, holding the port.
    """
    daemon = daemon_instance
    daemon._server_config = server_config
    daemon._client_config = client_config
    daemon._notification_manager.notify_command_error = AsyncMock()
    daemon._notification_manager.notify_command_success = AsyncMock()

    await daemon._handle_service_choice({"service": "server"})
    server = daemon._server
    assert server is not None
    gate = _gate_start(server)

    start = asyncio.create_task(daemon._handle_start_server({}))
    await _until(server._is_starting.is_set)

    await daemon._handle_service_choice({"service": "client"})

    assert daemon._server is server
    daemon._notification_manager.notify_command_error.assert_awaited_with(
        "service_choice", "Cannot start client while server is running"
    )

    gate.set()
    await start
    assert server.is_running() is True
    server._running = False
