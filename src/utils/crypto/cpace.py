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

"""CPace-X25519-SHA512 balanced PAKE (draft-irtf-cfrg-cpace-21).

Only X25519 on an arbitrary u-coordinate is needed, which ``cryptography``
exposes as ``exchange()``. Checked against the draft test vectors.
"""

import hashlib
import hmac
import os

from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)

DSI = b"CPace255"
FIELD_BYTES = 32

_P = 2**255 - 19
_A = 486662
_Z = 2  # non-square used by Elligator2 on Curve25519
_HASH_BLOCK_BYTES = 128  # SHA-512 input block


class CPaceAbort(Exception):
    """The peer sent a low-order point."""


def prepend_len(data: bytes) -> bytes:
    """Prefix ``data`` with its LEB128 encoded length."""
    length, prefix = len(data), b""
    while True:
        prefix += bytes([length if length < 128 else (length & 0x7F) | 0x80])
        length >>= 7
        if length == 0:
            return prefix + data


def lv_cat(*args: bytes) -> bytes:
    return b"".join(prepend_len(arg) for arg in args)


def transcript_ir(ya: bytes, ada: bytes, yb: bytes, adb: bytes) -> bytes:
    """Transcript for the initiator/responder setting."""
    return lv_cat(ya, ada) + lv_cat(yb, adb)


def _generator_string(prs: bytes, ci: bytes, sid: bytes) -> bytes:
    # Zero padding fills the first hash block, so its cost does not depend on
    # the password length.
    zpad = max(0, _HASH_BLOCK_BYTES - 1 - len(prepend_len(prs)) - len(prepend_len(DSI)))
    return lv_cat(DSI, prs, bytes(zpad), ci, sid)


def _decode_u(data: bytes) -> int:
    raw = bytearray(data)
    raw[-1] &= 0x7F  # RFC 7748 ignores bit 255
    return int.from_bytes(raw, "little")


def _elligator2(r: int) -> bytes:
    # Fixed exponent inversion and no branches: the input depends on the password.
    v = (-_A * pow((1 + _Z * r * r) % _P, _P - 2, _P)) % _P
    eps = pow((v * v * v + _A * v * v + v) % _P, (_P - 1) // 2, _P)
    half_a = (_A * pow(2, _P - 2, _P)) % _P
    x = (eps * v - (1 - eps) * half_a) % _P
    return x.to_bytes(FIELD_BYTES, "little")


def calculate_generator(prs: bytes, ci: bytes, sid: bytes) -> bytes:
    digest = hashlib.sha512(_generator_string(prs, ci, sid)).digest()
    return _elligator2(_decode_u(digest[:FIELD_BYTES]))


def sample_scalar() -> bytes:
    return os.urandom(FIELD_BYTES)


def scalar_mult(scalar: bytes, point: bytes) -> bytes:
    """X25519(scalar, point). Raises CPaceAbort on the neutral element."""
    try:
        private = X25519PrivateKey.from_private_bytes(scalar)
        result = private.exchange(X25519PublicKey.from_public_bytes(point))
    except ValueError as e:  # cryptography rejects an all-zero result
        raise CPaceAbort(str(e)) from e
    if result == bytes(FIELD_BYTES):
        raise CPaceAbort("neutral element")
    return result


def session_key(sid: bytes, k: bytes, transcript: bytes) -> bytes:
    """ISK: the shared intermediate session key."""
    return hashlib.sha512(lv_cat(DSI + b"_ISK", sid, k) + transcript).digest()


def confirmation_tag(isk: bytes, sid: bytes, y: bytes, ad: bytes) -> bytes:
    """Key confirmation tag over one party's own message (draft section 10.4)."""
    mac_key = hashlib.sha512(b"CPaceMac" + sid + isk).digest()
    return hmac.new(mac_key, lv_cat(y, ad), "sha512").digest()
