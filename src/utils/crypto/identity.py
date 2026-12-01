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

"""Device identity: one key pair and self-signed certificate per machine.

The identity is the SHA-256 of the certificate, not its subject. The subject
is still unique per key: OpenSSL looks up trust anchors by name.
"""

import base64
import datetime
import hashlib
import ssl
from pathlib import Path
from typing import Any, Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from utils.fs import atomic_write_bytes
from utils.logging import get_logger

DEVICE_CERT_FILE = "device.crt"
DEVICE_KEY_FILE = "device.key"
COMMON_NAME_PREFIX = "perpetua-"

# RFC 5280 4.1.2.5: no well-defined expiration date. Trust ends when the peer
# is removed from the trust store, not at a date.
_NOT_AFTER = datetime.datetime(9999, 12, 31, 23, 59, 59, tzinfo=datetime.timezone.utc)
_BACKDATE = datetime.timedelta(days=1)


def device_id_from_der(der: bytes) -> str:
    """Return the device id of a DER encoded certificate."""
    digest = hashlib.sha256(der).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=")


def device_id_from_pem(pem: bytes) -> str:
    """Return the device id of a PEM encoded certificate."""
    cert = x509.load_pem_x509_certificate(pem)
    return device_id_from_der(cert.public_bytes(serialization.Encoding.DER))


def certificate_metadata(cert_path: Optional[str | Path]) -> dict[str, Any]:
    """UI-safe details of a certificate file, without paths or key material."""
    if not cert_path or not Path(cert_path).exists():
        return {"present": False}
    try:
        cert = x509.load_pem_x509_certificate(Path(cert_path).read_bytes())
    except (OSError, ValueError):
        return {"present": False, "error": "unreadable"}

    def common_name(name: x509.Name) -> Optional[str]:
        attrs = name.get_attributes_for_oid(NameOID.COMMON_NAME)
        return str(attrs[0].value) if attrs else None

    key = cert.public_key()
    return {
        "present": True,
        "subject_common_name": common_name(cert.subject),
        "issuer_common_name": common_name(cert.issuer),
        "valid_from": cert.not_valid_before_utc.isoformat(),
        "valid_until": cert.not_valid_after_utc.isoformat(),
        # Dates carry no meaning: the pinned certificate is the identity.
        "expired": False,
        "sha256_fingerprint": cert.fingerprint(hashes.SHA256()).hex().upper(),
        "public_key_algorithm": type(key).__name__.replace("PublicKey", "").lstrip("_"),
        "public_key_size": getattr(key, "key_size", None),
    }


class DeviceIdentity:
    """This machine's key pair and self-signed certificate."""

    def __init__(self, cert_dir: str | Path):
        cert_dir = Path(cert_dir)
        self.cert_path = cert_dir / DEVICE_CERT_FILE
        self.key_path = cert_dir / DEVICE_KEY_FILE
        self._logger = get_logger(self.__class__.__name__)

    @property
    def cert_pem(self) -> bytes:
        return self.cert_path.read_bytes()

    @property
    def device_id(self) -> str:
        return device_id_from_pem(self.cert_pem)

    def describe(self) -> dict[str, Any]:
        """Device id and key type for the GUI; empty when there is no identity."""
        info = certificate_metadata(self.cert_path)
        if not info["present"]:
            return {"device_id": "", "key_algorithm": "", "key_size": None}
        return {
            "device_id": self.device_id,
            "key_algorithm": info["public_key_algorithm"],
            "key_size": info["public_key_size"],
        }

    def ensure(self) -> bool:
        """Create the identity if it is missing or unusable.

        Returns True when a new identity was created.
        """
        if self.cert_path.exists() and self.key_path.exists():
            if self._is_valid_pair():
                return False
            self._logger.warning("Device certificate and key do not match, replacing")
        elif self.cert_path.exists() or self.key_path.exists():
            self._logger.warning("Incomplete device identity, replacing")
        self._generate()
        self._logger.info("Device identity created", device_id=self.device_id)
        return True

    def _is_valid_pair(self) -> bool:
        # OSError (unreadable file) propagates: replacing would lose a good key.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        try:
            context.load_cert_chain(self.cert_path, self.key_path)
        except ssl.SSLError:
            return False
        return True

    def _generate(self) -> None:
        self.cert_path.parent.mkdir(parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        key_id = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
        cn = COMMON_NAME_PREFIX + key_id.digest.hex()
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - _BACKDATE)
            .not_valid_after(_NOT_AFTER)
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .add_extension(key_id, critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(key_id),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        # Key first: an interrupted run leaves a key without certificate,
        # which ensure() replaces on the next start.
        atomic_write_bytes(self.key_path, key_pem, mode=0o600)
        atomic_write_bytes(
            self.cert_path, cert.public_bytes(serialization.Encoding.PEM), mode=0o644
        )
