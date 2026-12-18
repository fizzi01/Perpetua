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

"""Paired devices: one pinned certificate per device, ``peers/<device_id>.pem``."""

import re
import time
from pathlib import Path
from typing import Optional

import msgspec
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from utils.crypto.identity import device_id_from_der, device_id_from_pem
from utils.fs import atomic_write_bytes
from utils.logging import get_logger

PEERS_DIR = "peers"
ROLE_CLIENT = "client"
ROLE_SERVER = "server"

# Base32 of a SHA-256 digest without padding. Also keeps ids safe as file names.
_DEVICE_ID_RE = re.compile(r"^[A-Z2-7]{52}$")


class PeerInfo(msgspec.Struct, omit_defaults=True):
    hostname: str
    added_at: float
    # One pairing, used in either direction: a peer can be both.
    roles: list[str] = []
    # Runtime memory, not settings: where the peer last answered as a server.
    last_connected: float = 0.0
    last_address: str = ""
    last_port: int = 0
    # Records written before roles held a single one. Read only.
    role: str = ""


def is_device_id(value: str) -> bool:
    return bool(_DEVICE_ID_RE.match(value or ""))


class TrustStore:
    """Certificates of the paired devices."""

    def __init__(self, cert_dir: str | Path):
        self._dir = Path(cert_dir) / PEERS_DIR
        self._dir.mkdir(parents=True, exist_ok=True)
        self._dir.chmod(0o700)
        self._logger = get_logger(self.__class__.__name__)

    def add(self, cert_pem: bytes, hostname: str, role: str) -> str:
        """Pin a peer certificate and return its device id.

        Raises ValueError for an invalid certificate, or one whose subject is
        already used by another device: OpenSSL looks up anchors by subject.
        """
        cert = x509.load_pem_x509_certificate(cert_pem)
        device_id = device_id_from_der(cert.public_bytes(serialization.Encoding.DER))
        if self._subject_owner(cert.subject) not in (None, device_id):
            raise ValueError("another paired device has the same subject")
        # Pairing again keeps the other role and the last connection.
        info = self.get(device_id) or PeerInfo(hostname=hostname, added_at=time.time())
        info.hostname = hostname
        if role not in info.roles:
            info.roles.append(role)
        atomic_write_bytes(self._pem_path(device_id), cert_pem, mode=0o644)
        self._write(device_id, info)
        return device_id

    def grant(self, device_id: str, role: str) -> bool:
        """Add a role to a paired peer. False when the peer is not paired."""
        info = self.get(device_id)
        if info is None:
            return False
        if role not in info.roles:
            info.roles.append(role)
            self._write(device_id, info)
        return True

    def revoke(self, device_id: str, role: str) -> bool:
        """Drop a role; the last one unpins the peer. False if it was not held."""
        info = self.get(device_id)
        if info is None or role not in info.roles:
            return False
        info.roles.remove(role)
        if info.roles:
            self._write(device_id, info)
        else:
            self.remove(device_id)
        return True

    def remove(self, device_id: str) -> bool:
        if not is_device_id(device_id):
            return False
        removed = False
        for path in (self._pem_path(device_id), self._info_path(device_id)):
            try:
                path.unlink()
                removed = True
            except FileNotFoundError:
                pass
        return removed

    def contains(self, device_id: str) -> bool:
        return is_device_id(device_id) and self._pem_path(device_id).exists()

    def cert_path(self, device_id: str) -> Optional[Path]:
        """Path of a pinned certificate, or None when the device is not paired."""
        return self._pem_path(device_id) if self.contains(device_id) else None

    def get(self, device_id: str) -> Optional[PeerInfo]:
        if not self.contains(device_id):
            return None
        try:
            info = msgspec.json.decode(
                self._info_path(device_id).read_bytes(), type=PeerInfo
            )
        except (OSError, msgspec.DecodeError):
            return PeerInfo(hostname="", added_at=0.0)
        if info.role:
            if info.role not in info.roles:
                info.roles.append(info.role)
            info.role = ""
        return info

    def mark_connected(self, device_id: str, address: str, port: int) -> None:
        """Remember when and where a paired peer last answered."""
        info = self.get(device_id)
        if info is None:
            return
        info.last_connected = time.time()
        info.last_address = address
        info.last_port = port
        self._write(device_id, info)

    def peers(self, role: str) -> list[tuple[str, PeerInfo]]:
        """Paired peers holding this role, as (device id, info)."""
        return [
            (device_id, info)
            for device_id in self.device_ids()
            if (info := self.get(device_id)) and role in info.roles
        ]

    def count(self, role: str) -> int:
        """Number of paired peers with this role."""
        return len(self.peers(role))

    def device_ids(self) -> list[str]:
        return sorted(p.stem for p in self._dir.glob("*.pem") if is_device_id(p.stem))

    def all_pems(self) -> list[bytes]:
        """Certificates to load as trust anchors.

        A file whose name is not the hash of its content is skipped, so the
        listed devices are exactly the trusted ones.
        """
        pems = []
        for device_id in self.device_ids():
            data = self._pem_path(device_id).read_bytes()
            try:
                valid = device_id_from_pem(data) == device_id
            except ValueError:
                valid = False
            if valid:
                pems.append(data)
            else:
                self._logger.warning(
                    "Skipping invalid peer certificate", file=device_id
                )
        return pems

    def _subject_owner(self, subject: x509.Name) -> Optional[str]:
        for pem in self.all_pems():
            cert = x509.load_pem_x509_certificate(pem)
            if cert.subject == subject:
                return device_id_from_pem(pem)
        return None

    def _write(self, device_id: str, info: PeerInfo) -> None:
        atomic_write_bytes(
            self._info_path(device_id), msgspec.json.encode(info), mode=0o644
        )

    def _pem_path(self, device_id: str) -> Path:
        return self._dir / f"{device_id}.pem"

    def _info_path(self, device_id: str) -> Path:
        return self._dir / f"{device_id}.json"
