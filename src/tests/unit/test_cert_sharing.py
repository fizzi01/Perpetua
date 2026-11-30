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
"""Device pairing: CPace on the OTP, then each side pins the other's certificate."""

import asyncio
import os
import struct

import pytest

from utils.crypto import CertificateManager, cpace
from utils.crypto.identity import DeviceIdentity
from utils.crypto.sharing import (
    ERR_INVALID_OTP,
    ERR_NO_ACTIVE_OTP,
    ERR_OTP_EXPIRED,
    ERR_PROTOCOL,
    ERR_SERVER_NOT_VERIFIED,
    ERR_TOO_MANY_ATTEMPTS,
    MAX_OTP_ATTEMPTS,
    PAIR_CHANNEL_ID,
    REQ_PAIR_DEVICE,
    CertificateReceiver,
    CertificateSharing,
)
from utils.crypto.trust import TrustStore


class Device:
    def __init__(self, path):
        self.identity = DeviceIdentity(path)
        self.identity.ensure()
        self.trust = TrustStore(path)
        self.id = self.identity.device_id


class LogCapture:
    """Logger stand-in that keeps every message and field."""

    def __init__(self):
        self.lines = []

    def _keep(self, msg, *_, **fields):
        self.lines.append(f"{msg} {fields}")

    log = info = warning = error = debug = exception = _keep


@pytest.fixture
def devices(tmp_path):
    return Device(tmp_path / "server"), Device(tmp_path / "client")


@pytest.fixture
async def sharing(devices):
    server = devices[0]
    paired = []

    async def on_paired(device_id, peer_ip):
        paired.append((device_id, peer_ip))

    sharing = CertificateSharing(
        server.identity,
        server.trust,
        host="127.0.0.1",
        port=0,
        timeout=10,
        paired_callback=on_paired,
        pairing_cooldown=0,
    )
    assert await sharing.start_service()
    sharing.paired = paired
    yield sharing
    await sharing.stop_sharing()


async def pair(port, client, otp):
    receiver = CertificateReceiver("127.0.0.1", port, timeout=3)
    return await receiver.pair_with_server(
        client.identity, client.trust, otp, hostname="client"
    )


def test_otp_generation():
    otps = [CertificateSharing._generate_otp() for _ in range(100)]
    assert all(len(otp) == 6 and otp.isdigit() for otp in otps)
    assert len(set(otps)) > 90


async def test_right_otp_pins_both_devices(devices, sharing):
    server, client = devices
    otp, _ = await sharing.ensure_active_otp()
    assert await pair(sharing.get_actual_port(), client, otp) == (server.id, None)
    assert client.trust.device_ids() == [server.id]
    assert server.trust.device_ids() == [client.id]
    assert server.trust.get(client.id).hostname == "client"
    assert sharing.paired == [(client.id, "127.0.0.1")]


async def test_otp_is_single_use(devices, sharing, tmp_path):
    otp, _ = await sharing.ensure_active_otp()
    port = sharing.get_actual_port()
    assert (await pair(port, devices[1], otp))[1] is None
    late = Device(tmp_path / "late")
    assert await pair(port, late, otp) == (None, ERR_NO_ACTIVE_OTP)
    assert not devices[0].trust.contains(late.id)


async def test_wrong_otp_pins_nothing(devices, sharing):
    server, client = devices
    otp, _ = await sharing.ensure_active_otp()
    wrong = f"{(int(otp) + 1) % 10**6:06d}"
    assert await pair(sharing.get_actual_port(), client, wrong) == (
        None,
        ERR_INVALID_OTP,
    )
    assert client.trust.device_ids() == []
    assert server.trust.device_ids() == []
    assert sharing.get_otp() == otp


async def test_too_many_wrong_otps_burn_it(devices, sharing):
    otp, _ = await sharing.ensure_active_otp()
    wrong = f"{(int(otp) + 1) % 10**6:06d}"
    port = sharing.get_actual_port()
    codes = [(await pair(port, devices[1], wrong))[1] for _ in range(MAX_OTP_ATTEMPTS)]
    assert codes == [ERR_INVALID_OTP] * (MAX_OTP_ATTEMPTS - 1) + [ERR_TOO_MANY_ATTEMPTS]
    assert await pair(port, devices[1], otp) == (None, ERR_NO_ACTIVE_OTP)


async def test_expired_otp_is_refused(devices, sharing):
    otp, _ = await sharing.ensure_active_otp(timeout=1)
    await asyncio.sleep(1.2)
    assert await pair(sharing.get_actual_port(), devices[1], otp) == (
        None,
        ERR_OTP_EXPIRED,
    )


async def test_no_otp_is_refused(devices, sharing):
    assert await pair(sharing.get_actual_port(), devices[1], "123456") == (
        None,
        ERR_NO_ACTIVE_OTP,
    )


class Relay:
    """TCP relay that records both directions."""

    def __init__(self, target_port):
        self.target_port, self.seen = target_port, bytearray()

    async def start(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def _pipe(self, reader, writer):
        while data := await reader.read(4096):
            self.seen += data
            writer.write(data)
            await writer.drain()
        writer.close()

    async def _handle(self, reader, writer):
        up_reader, up_writer = await asyncio.open_connection(
            "127.0.0.1", self.target_port
        )
        await asyncio.gather(
            self._pipe(reader, up_writer), self._pipe(up_reader, writer)
        )


async def test_observer_sees_neither_otp_nor_certificates(devices, sharing):
    server, client = devices
    otp, _ = await sharing.ensure_active_otp()
    relay = Relay(sharing.get_actual_port())
    port = await relay.start()
    try:
        assert (await pair(port, client, otp))[1] is None
    finally:
        relay.server.close()
    seen = bytes(relay.seen)
    assert REQ_PAIR_DEVICE.encode() in seen  # the relay did record the run
    assert otp.encode() not in seen
    for pem in (server.identity.cert_pem, client.identity.cert_pem):
        body = b"".join(pem.splitlines()[1:-1])
        assert body[:40] not in seen


async def raw_session(port):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"{REQ_PAIR_DEVICE}\n\n".encode())
    return reader, writer


async def read_frame(reader):
    (size,) = struct.unpack("!I", await reader.readexactly(4))
    return await reader.readexactly(size)


@pytest.mark.parametrize("point", [bytes(32), (1).to_bytes(32, "little")])
async def test_low_order_share_is_not_an_attempt(devices, sharing, point):
    otp, _ = await sharing.ensure_active_otp()
    reader, writer = await raw_session(sharing.get_actual_port())
    await read_frame(reader)
    writer.write(struct.pack("!I", len(point)) + point)
    assert await read_frame(reader) == b"\x01" + ERR_PROTOCOL.encode()
    writer.close()
    assert sharing._otp_attempts == 0
    assert sharing.get_otp() == otp
    assert devices[0].trust.device_ids() == []


async def test_oversized_frame_is_dropped(sharing):
    otp, _ = await sharing.ensure_active_otp()
    reader, writer = await raw_session(sharing.get_actual_port())
    await read_frame(reader)
    writer.write(struct.pack("!I", 1 << 20))
    assert await asyncio.wait_for(reader.read(), 3) == b""
    writer.close()
    assert sharing.get_otp() == otp


async def test_client_rejects_a_server_without_the_otp(devices):
    """A fake server that answers like the real one but never knew the OTP."""

    async def impostor(reader, writer):
        await reader.readuntil(b"\n\n")
        sid = os.urandom(16)
        writer.write(struct.pack("!I", 17) + b"\x00" + sid)
        await read_frame(reader)
        generator = cpace.calculate_generator(b"000000", PAIR_CHANNEL_ID, sid)
        yb = cpace.scalar_mult(cpace.sample_scalar(), generator)
        writer.write(struct.pack("!I", 33) + b"\x00" + yb)
        await read_frame(reader)
        reply = b"\x00" + os.urandom(64 + 12 + 300)
        writer.write(struct.pack("!I", len(reply)) + reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(impostor, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        assert await pair(port, devices[1], "123456") == (
            None,
            ERR_SERVER_NOT_VERIFIED,
        )
        assert devices[1].trust.device_ids() == []
    finally:
        server.close()


async def test_otp_is_never_logged(devices, sharing):
    server_log, client_log = LogCapture(), LogCapture()
    sharing._logger = server_log
    port = sharing.get_actual_port()
    receiver = CertificateReceiver("127.0.0.1", port, timeout=3)
    receiver._logger = client_log
    assert (await receiver.request_pairing(hostname="client"))[0]
    otp = sharing.get_otp()
    await receiver.pair_with_server(devices[1].identity, devices[1].trust, otp)
    assert server_log.lines and client_log.lines
    for line in server_log.lines + client_log.lines:
        assert otp not in line


async def test_callback_failure_invalidates_the_otp(devices):
    async def boom(_info):
        raise RuntimeError("GUI not reachable")

    server = devices[0]
    sharing = CertificateSharing(
        server.identity,
        server.trust,
        host="127.0.0.1",
        port=0,
        pairing_request_callback=boom,
    )
    assert await sharing.start_service()
    try:
        receiver = CertificateReceiver("127.0.0.1", sharing.get_actual_port(), 3)
        assert await receiver.request_pairing(hostname="client") == (
            False,
            0,
            "CALLBACK_FAILED",
        )
        assert sharing.get_otp() is None
    finally:
        await sharing.stop_sharing()


async def test_one_shot_sharing_lifecycle(devices):
    server = devices[0]
    sharing = CertificateSharing(
        server.identity, server.trust, host="127.0.0.1", port=0, timeout=1
    )
    ok, otp = await sharing.start_sharing()
    assert ok and sharing.get_otp() == otp
    assert await sharing.start_sharing() == (False, None)
    await asyncio.sleep(1.5)
    assert not sharing.is_sharing_active()
    assert sharing.get_otp() is None


async def test_unreachable_server(devices):
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    assert await pair(port, devices[1], "123456") == (None, "CONNECTION_REFUSED")


async def test_silent_server_times_out(devices, monkeypatch):
    import utils.crypto.sharing as sharing_module

    monkeypatch.setattr(sharing_module, "_READ_TIMEOUT", 0.3)

    async def silent(reader, writer):
        await asyncio.sleep(2)
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        assert await pair(port, devices[1], "123456") == (None, ERR_PROTOCOL)
    finally:
        server.close()


# ---------------------------------------------------------------------------
# CertificateManager atomic writes (was TestCertificateManagerAtomicWrites)
# ---------------------------------------------------------------------------
@pytest.fixture
def cert_manager(tmp_path):
    """A bare CertificateManager rooted at an isolated temp directory."""
    return CertificateManager(tmp_path)


@pytest.mark.skipif(os.name == "nt", reason="POSIX-only chmod semantics")
def test_generate_ca_sets_key_mode_0o600(cert_manager):
    import stat

    assert cert_manager.generate_ca()
    mode = stat.S_IMODE(os.stat(cert_manager.ca_key_path).st_mode)
    assert mode == 0o600, f"CA private key has perms {oct(mode)}, expected 0o600"


@pytest.mark.skipif(os.name == "nt", reason="POSIX-only chmod semantics")
def test_generate_ca_sets_cert_mode_0o644(cert_manager):
    import stat

    assert cert_manager.generate_ca()
    mode = stat.S_IMODE(os.stat(cert_manager.ca_cert_path).st_mode)
    assert mode == 0o644, f"CA cert has perms {oct(mode)}, expected 0o644"


@pytest.mark.skipif(os.name == "nt", reason="POSIX-only chmod semantics")
def test_generate_server_cert_sets_key_mode_0o600(cert_manager):
    import stat

    assert cert_manager.generate_ca()
    assert cert_manager.generate_server_certificate(
        hostname="test.local", ip_addresses=["127.0.0.1"]
    )
    mode = stat.S_IMODE(os.stat(cert_manager.server_key_path).st_mode)
    assert mode == 0o600, f"server private key has perms {oct(mode)}, expected 0o600"


def test_atomic_write_preserves_old_cert_on_crash(cert_manager):
    """A failing rename leaves the previous CA on disk intact (atomicity)."""
    import unittest.mock as mock

    # First successful generation as a baseline.
    assert cert_manager.generate_ca()
    original_key = cert_manager.ca_key_path.read_bytes()

    # Force a regeneration; mock os.replace to fail mid-flight on the key.
    original_replace = os.replace
    ca_key_str = str(cert_manager.ca_key_path)

    def failing_replace(src, dst):
        if str(dst) == ca_key_str:
            raise OSError("simulated rename failure")
        return original_replace(src, dst)

    with mock.patch("utils.fs.os.replace", side_effect=failing_replace):
        ok = cert_manager.generate_ca(force=True)
        assert not ok, "generate_ca should report failure"

    # Old key is intact, no torn temp left behind.
    assert cert_manager.ca_key_path.read_bytes() == original_key
    leftovers = [p for p in cert_manager.cert_dir.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == [], f"temp files leaked: {leftovers}"
