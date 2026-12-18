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

"""Files of the old CA scheme are set aside, never deleted."""

from pathlib import Path

from utils.crypto.identity import DeviceIdentity, certificate_metadata
from utils.crypto.legacy import LEGACY_DIR, archive_legacy_files
from utils.crypto.trust import TrustStore

OLD_FILES = [
    "ca.crt",
    "ca.key",
    "ca_194c7eb6bc94909ee4ac533479684360e3896d24a00dfba9.crt",
    "server.crt",
    "server.key",
    "client.crt",
    "client.key",
    "cert_mapping.json",
]


def _old_install(ssl_dir):
    ssl_dir.mkdir(parents=True, exist_ok=True)
    for name in OLD_FILES:
        (ssl_dir / name).write_text(f"old {name}")
    (ssl_dir / "cert_bck_broken").mkdir()
    (ssl_dir / "cert_bck_broken" / "ca.crt").write_text("backup")


def test_only_the_old_files_are_archived(tmp_path):
    _old_install(tmp_path)
    identity = DeviceIdentity(tmp_path)
    identity.ensure()
    TrustStore(tmp_path)

    moved = archive_legacy_files(tmp_path)

    assert sorted(moved) == sorted(OLD_FILES)
    for name in OLD_FILES:
        assert not (tmp_path / name).exists()
        assert (tmp_path / LEGACY_DIR / name).read_text() == f"old {name}"
    assert identity.cert_path.exists() and identity.key_path.exists()
    assert (tmp_path / "peers").is_dir()
    assert (tmp_path / "cert_bck_broken" / "ca.crt").read_text() == "backup"
    assert archive_legacy_files(tmp_path) == []


async def test_the_daemon_archives_at_start(daemon_instance, app_config):
    ssl_dir = Path(app_config.get_certificate_path())
    _old_install(ssl_dir)
    await daemon_instance.start()
    assert not (ssl_dir / "ca.crt").exists()
    assert (ssl_dir / LEGACY_DIR / "ca.crt").exists()


def test_certificate_metadata_of_a_device_identity(tmp_path):
    identity = DeviceIdentity(tmp_path)
    identity.ensure()
    info = certificate_metadata(identity.cert_path)
    assert info["present"] is True and info["expired"] is False
    assert info["public_key_algorithm"] == "EC" and info["public_key_size"] == 256
    assert certificate_metadata(None) == {"present": False}
    (tmp_path / "bad.crt").write_text("not a certificate")
    assert certificate_metadata(tmp_path / "bad.crt")["present"] is False
