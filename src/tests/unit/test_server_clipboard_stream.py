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

"""How the server sets up its clipboard stream."""

import service.server as server_module
from network.stream import StreamType
from service.server import Server


async def build_streams(app_config, server_config, monkeypatch) -> dict:
    """Run the server's stream setup; returns {stream type: (class, kwargs)}."""
    built = {}

    def recording(cls):
        class Recorded:
            def __init__(self, stream_type, **kwargs):
                built[stream_type] = (cls, kwargs)

            async def start(self):
                return True

        return Recorded

    for name in (
        "BidirectionalStreamHandler",
        "UnidirectionalStreamHandler",
        "MulticastStreamHandler",
    ):
        monkeypatch.setattr(
            server_module, name, recording(getattr(server_module, name))
        )
    server = Server(
        app_config=app_config, server_config=server_config, auto_load_config=False
    )
    monkeypatch.setattr(server, "is_stream_enabled", lambda stream_type: True)

    await server._initialize_streams()
    return built


async def test_a_client_late_on_the_clipboard_gets_only_the_last_copy(
    app_config, server_config, monkeypatch
):
    built = await build_streams(app_config, server_config, monkeypatch)
    _, kwargs = built[StreamType.CLIPBOARD]
    assert kwargs.get("client_buffer_size") == 1
