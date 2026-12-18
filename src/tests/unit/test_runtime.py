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
"""The daemon IPC endpoint defaults are shared with the Tauri side."""

from utils import runtime


def test_tcp_endpoint_matches_the_gui():
    # src-gui/src-tauri/ipc/src/connection.rs: DEFAULT_DAEMON_PORT
    assert runtime.DAEMON_TCP_HOST == "127.0.0.1"
    assert runtime.DEFAULT_DAEMON_PORT == 55652


def test_socket_name_matches_the_gui():
    # src-gui/src-tauri/ipc/src/paths.rs: DAEMON_SOCKET
    assert runtime.DAEMON_SOCKET_NAME == "perpetua_daemon.sock"
