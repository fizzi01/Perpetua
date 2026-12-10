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

"""Tests for the device identity and the pinned peer store."""

import os
import stat
import sys

import datetime

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from utils.crypto.identity import DeviceIdentity, device_id_from_pem
from utils.crypto.trust import ROLE_CLIENT, ROLE_SERVER, TrustStore, is_device_id

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")


# ---------------------------------------------------------------------------
# DeviceIdentity
# ---------------------------------------------------------------------------
def test_ensure_creates_then_keeps(tmp_path):
    identity = DeviceIdentity(tmp_path)
    assert identity.ensure() is True
    device_id = identity.device_id
    assert is_device_id(device_id)
    assert identity.ensure() is False
    assert identity.device_id == device_id


def test_certificate_has_no_expiry(tmp_path):
    identity = DeviceIdentity(tmp_path)
    identity.ensure()
    cert = x509.load_pem_x509_certificate(identity.cert_pem)
    assert cert.not_valid_after_utc.year == 9999


def test_subject_is_unique_per_key(tmp_path):
    certs = []
    for name in ("a", "b"):
        identity = DeviceIdentity(tmp_path / name)
        identity.ensure()
        certs.append(x509.load_pem_x509_certificate(identity.cert_pem))
    assert certs[0].subject != certs[1].subject
    for cert in certs:
        key_id = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
        authority = cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier)
        assert authority.value.key_identifier == key_id.value.digest
        assert key_id.value.digest.hex() in cert.subject.rfc4514_string()


@posix_only
def test_key_is_private(tmp_path):
    identity = DeviceIdentity(tmp_path)
    identity.ensure()
    assert stat.S_IMODE(os.stat(identity.key_path).st_mode) == 0o600


def test_incomplete_identity_is_replaced(tmp_path):
    identity = DeviceIdentity(tmp_path)
    identity.ensure()
    old_id = identity.device_id
    identity.cert_path.unlink()
    assert identity.ensure() is True
    assert identity.device_id != old_id


def test_mismatched_key_is_replaced(tmp_path):
    first, second = DeviceIdentity(tmp_path / "a"), DeviceIdentity(tmp_path / "b")
    first.ensure()
    second.ensure()
    first.key_path.write_bytes(second.key_path.read_bytes())
    assert first.ensure() is True


# ---------------------------------------------------------------------------
# TrustStore
# ---------------------------------------------------------------------------
def _self_signed(subject):
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM)


@pytest.fixture
def peer_pem(tmp_path):
    identity = DeviceIdentity(tmp_path / "peer")
    identity.ensure()
    return identity.cert_pem


def test_add_contains_remove(tmp_path, peer_pem):
    store = TrustStore(tmp_path / "store")
    device_id = store.add(peer_pem, "peer", ROLE_SERVER)
    assert device_id == device_id_from_pem(peer_pem)
    assert store.contains(device_id)
    assert store.get(device_id).hostname == "peer"
    assert store.device_ids() == [device_id]
    assert store.all_pems() == [peer_pem]
    assert store.remove(device_id) is True
    assert not store.contains(device_id)
    assert store.all_pems() == []


def test_invalid_pem_writes_nothing(tmp_path):
    store = TrustStore(tmp_path)
    with pytest.raises(ValueError):
        store.add(b"not a certificate", "x", ROLE_SERVER)
    assert store.device_ids() == []


def test_renamed_file_is_not_trusted(tmp_path, peer_pem):
    store = TrustStore(tmp_path)
    fake_id = "A" * 52
    (tmp_path / "peers" / f"{fake_id}.pem").write_bytes(peer_pem)
    assert store.all_pems() == []


def test_last_connection_is_remembered(tmp_path, peer_pem):
    store = TrustStore(tmp_path)
    device_id = store.add(peer_pem, "peer", ROLE_SERVER)
    assert store.get(device_id).last_connected == 0.0

    store.mark_connected(device_id, "10.0.0.7", 55655)
    info = TrustStore(tmp_path).get(device_id)
    assert (info.last_address, info.last_port) == ("10.0.0.7", 55655)
    assert info.last_connected > 0
    assert info.hostname == "peer"

    store.mark_connected("A" * 52, "10.0.0.8", 1)  # not paired: nothing written
    assert store.device_ids() == [device_id]


def test_records_without_the_new_fields_still_load(tmp_path, peer_pem):
    store = TrustStore(tmp_path)
    device_id = store.add(peer_pem, "peer", ROLE_SERVER)
    (tmp_path / "peers" / f"{device_id}.json").write_text(
        '{"hostname": "old", "role": "server", "added_at": 1.0}'
    )
    info = store.get(device_id)
    assert (info.hostname, info.last_address, info.last_port) == ("old", "", 0)


def test_a_single_role_record_reads_as_roles(tmp_path, peer_pem):
    store = TrustStore(tmp_path)
    device_id = store.add(peer_pem, "peer", ROLE_SERVER)
    (tmp_path / "peers" / f"{device_id}.json").write_text(
        '{"hostname": "old", "role": "client", "added_at": 1.0}'
    )
    assert store.get(device_id).roles == [ROLE_CLIENT]
    assert store.count(ROLE_CLIENT) == 1 and store.count(ROLE_SERVER) == 0


def test_pairing_in_the_other_role_keeps_both(tmp_path, peer_pem):
    store = TrustStore(tmp_path)
    device_id = store.add(peer_pem, "peer", ROLE_SERVER)
    store.mark_connected(device_id, "10.0.0.7", 55655)
    store.add(peer_pem, "renamed", ROLE_CLIENT)
    info = TrustStore(tmp_path).get(device_id)
    assert sorted(info.roles) == [ROLE_CLIENT, ROLE_SERVER]
    assert info.hostname == "renamed"
    assert (info.last_address, info.last_port) == ("10.0.0.7", 55655)


def test_a_role_is_granted_only_to_a_paired_peer(tmp_path, peer_pem):
    store = TrustStore(tmp_path)
    device_id = store.add(peer_pem, "peer", ROLE_CLIENT)
    assert [d for d, _ in store.peers(ROLE_SERVER)] == []
    assert store.grant(device_id, ROLE_SERVER) is True
    assert store.grant(device_id, ROLE_SERVER) is True  # already held
    assert TrustStore(tmp_path).get(device_id).roles == [ROLE_CLIENT, ROLE_SERVER]
    assert [d for d, _ in store.peers(ROLE_SERVER)] == [device_id]

    assert store.grant("A" * 52, ROLE_SERVER) is False
    assert store.device_ids() == [device_id]


def test_the_last_revoked_role_unpins_the_peer(tmp_path, peer_pem):
    store = TrustStore(tmp_path)
    device_id = store.add(peer_pem, "peer", ROLE_CLIENT)
    store.grant(device_id, ROLE_SERVER)

    assert store.revoke(device_id, ROLE_CLIENT) is True
    assert TrustStore(tmp_path).get(device_id).roles == [ROLE_SERVER]
    assert store.all_pems() == [peer_pem]
    assert store.revoke(device_id, ROLE_CLIENT) is False

    assert store.revoke(device_id, ROLE_SERVER) is True
    assert not store.contains(device_id)
    assert store.revoke(device_id, ROLE_SERVER) is False


def test_subject_of_another_device_is_refused(tmp_path, peer_pem):
    store = TrustStore(tmp_path / "store")
    store.add(peer_pem, "peer", ROLE_SERVER)
    store.add(peer_pem, "peer", ROLE_SERVER)  # the same device pairs again
    peer = x509.load_pem_x509_certificate(peer_pem)
    with pytest.raises(ValueError):
        store.add(_self_signed(peer.subject), "twin", ROLE_SERVER)
    assert store.all_pems() == [peer_pem]


@pytest.mark.parametrize("bad_id", ["", "../device", "a" * 52, "A" * 51])
def test_malformed_ids_are_rejected(tmp_path, bad_id):
    store = TrustStore(tmp_path)
    assert not store.contains(bad_id)
    assert store.remove(bad_id) is False
    assert store.get(bad_id) is None
