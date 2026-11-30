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

"""Mutual TLS contexts pinned to the paired devices."""

import ssl

from utils.crypto.identity import DeviceIdentity
from utils.crypto.trust import TrustStore

# OpenSSL X509_V_FLAG_NO_CHECK_TIME, missing from ssl.VerifyFlags. Identity is
# the pinned certificate, so dates carry no meaning and skewed clocks must not
# break the handshake.
SSL_NO_CHECK_TIME = 0x200000


def build_context(
    purpose: ssl.Purpose, identity: DeviceIdentity, trust: TrustStore
) -> ssl.SSLContext:
    """Return a context that only accepts peers whose certificate is pinned."""
    context = ssl.create_default_context(purpose)
    context.check_hostname = False
    # Required on the server side: the CLIENT_AUTH default is CERT_NONE, which
    # never asks the client for a certificate.
    context.verify_mode = ssl.CERT_REQUIRED
    context.verify_flags |= SSL_NO_CHECK_TIME
    context.load_cert_chain(identity.cert_path, identity.key_path)
    pems = trust.all_pems()
    if pems:  # with no anchors every peer is rejected, which is correct
        context.load_verify_locations(cadata=b"".join(pems).decode("ascii"))
    return context
