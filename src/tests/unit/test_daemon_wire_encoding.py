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

"""What the daemon sends to the GUI.

Paths stay Path objects inside the daemon and become strings on the wire. A
payload that cannot be encoded loses that one message, never the GUI channel:
it used to clear the GUI writer, and every later reply (STATUS included) was
dropped while the socket stayed open.
"""

import asyncio
import sys
from pathlib import Path

import pytest

from daemon import Daemon
from event.notification import NotificationEvent, NotificationEventType
from service.client import Client
from utils.crypto.identity import DeviceIdentity
from utils.crypto.trust import ROLE_SERVER, TrustStore

IS_WINDOWS = sys.platform in ("win32", "cygwin")


async def connect(daemon):
    if IS_WINDOWS:
        host, port = daemon.socket_path.split(":")
        reader, writer = await asyncio.open_connection(host, int(port))
    else:
        reader, writer = await asyncio.open_unix_connection(daemon.socket_path)
    await read_frames(reader)  # welcome
    return reader, writer


async def read_frames(reader, timeout=2.0):
    """Every frame that arrives within ``timeout``."""
    frames, buff = [], bytearray()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while (left := deadline - loop.time()) > 0:
        try:
            data = await asyncio.wait_for(reader.read(65536), left)
        except asyncio.TimeoutError:
            break
        if not data:
            break
        buff.extend(data)
        parsed, used = Daemon.parse_msg_bytes(buff)
        del buff[:used]
        frames.extend(parsed)
    return frames


async def command(reader, writer, name, params=None):
    """Send a command and return its replies (success or error)."""
    writer.write(Daemon.prepare_msg_bytes({"command": name, "params": params or {}}))
    await writer.drain()
    return [
        f
        for f in await read_frames(reader)
        if (f.get("data") or {}).get("command") == name
    ]


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home" / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "home" / ".state"))

    def _make(server_pinned):
        client = Client(auto_load_config=False)
        client._identity = DeviceIdentity(tmp_path / "client")
        client._identity.ensure()
        client._trust = TrustStore(tmp_path / "client")
        client.config.ssl_enabled = True
        if server_pinned:
            server = DeviceIdentity(tmp_path / "server")
            server.ensure()
            client._trust.add(server.cert_pem, "server", ROLE_SERVER)
            client._target_id = server.device_id
        return client

    return _make


@pytest.mark.parametrize("server_pinned", [False, True], ids=["unpinned", "pinned"])
async def test_set_otp_reply_and_later_status_reach_the_gui(
    running_daemon, make_client, server_pinned
):
    """Pairing again: the server is still pinned when SET_OTP answers."""
    client = make_client(server_pinned)
    running_daemon._client = client
    reader, writer = await connect(running_daemon)
    try:
        replies = await command(reader, writer, "set_otp", {"otp": "123456"})
        assert [r["event_type"] for r in replies] == ["command_success"]
        sent = replies[0]["data"]["result"]["certificate_path"]
        if server_pinned:
            assert sent == str(client._trust.cert_path(client._target_id))
        else:
            assert sent is None

        status = await command(reader, writer, "status")
        assert [r["event_type"] for r in status] == ["command_success"]
        assert running_daemon.is_client_connected()
    finally:
        writer.close()


async def test_an_unencodable_notification_keeps_the_gui_connected(running_daemon):
    reader, writer = await connect(running_daemon)
    try:
        sent = await running_daemon._send_to_client(
            NotificationEvent(
                event_type=NotificationEventType.TEST, data={"bad": object()}
            )
        )
        assert sent is False
        assert running_daemon.is_client_connected()

        await running_daemon._send_notification(
            NotificationEvent(
                event_type=NotificationEventType.TEST, data={"message": "next"}
            )
        )
        frames = await read_frames(reader)
        assert [f["data"] for f in frames] == [{"message": "next"}]
    finally:
        writer.close()


def test_paths_travel_as_strings_and_unknown_types_still_fail(tmp_path):
    frame = Daemon.prepare_msg_bytes({"path": tmp_path / "a.pem"})
    decoded, _ = Daemon.parse_msg_bytes(frame)
    assert decoded == [{"path": str(tmp_path / "a.pem")}]

    with pytest.raises(TypeError, match="object"):
        Daemon.prepare_msg_bytes({"value": object()})


async def test_the_client_still_returns_a_path(make_client):
    """The cleanup belongs to the wire, not to the client API."""
    client = make_client(server_pinned=True)
    assert isinstance(client.get_certificate_path(), Path)


async def test_an_unpaired_client_has_no_certificate_path(make_client):
    assert make_client(server_pinned=False).get_certificate_path() is None
