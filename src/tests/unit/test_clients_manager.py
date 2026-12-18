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

"""The uid is the only client key; the name is a free label."""

import pytest

from model.client import MAX_KNOWN_IPS, MAX_NAME_LEN, ClientObj, ClientsManager
from service.client import Client


def test_update_matches_the_uid_only():
    manager = ClientsManager()
    first = ClientObj(uid="A", ip_addresses=["10.0.0.5"], hostname="same")
    other = ClientObj(uid="B", ip_addresses=["10.0.0.5"], hostname="same")
    manager.add_client(first).add_client(other)

    replacement = ClientObj(uid="B", ip_addresses=["10.0.0.5"], hostname="same")
    manager.update_client(replacement)
    assert manager.get_clients() == [first, replacement]

    with pytest.raises(ValueError):
        manager.update_client(ClientObj(uid="C", ip_addresses=["10.0.0.5"]))


def test_duplicate_uid_is_refused():
    manager = ClientsManager().add_client(ClientObj(uid="A"))
    with pytest.raises(ValueError):
        manager.add_client(ClientObj(uid="A"))


@pytest.mark.parametrize(
    "name", ["fede-ubu", "Mac di Fede", "Fede's Mac", "pc_ufficio", "x" * MAX_NAME_LEN]
)
def test_any_printable_name_is_kept(name):
    assert ClientObj(uid="A", hostname=name).host_name == name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("x" * (MAX_NAME_LEN + 30), "x" * MAX_NAME_LEN),
        ("Mac\ndi\tFede", "MacdiFede"),
        ("  spaced  ", "spaced"),
        ("   ", None),
        ("", None),
        (None, None),
    ],
)
def test_names_are_normalized_not_rejected(name, expected):
    assert ClientObj(uid="A", hostname=name).host_name == expected


async def test_client_starts_with_a_long_name(app_config, client_config):
    client_config.set_hostname("n" * (MAX_NAME_LEN + 45))
    client = Client(
        app_config=app_config, client_config=client_config, auto_load_config=False
    )
    assert client.main_client.host_name == "n" * MAX_NAME_LEN


def test_known_addresses_drop_the_oldest_first():
    client = ClientObj(uid="A", ip_addresses=["10.0.0.1"])
    for i in range(2, MAX_KNOWN_IPS + 3):
        client.add_ip(f"10.0.0.{i}")
    expected = [f"10.0.0.{i}" for i in range(3, MAX_KNOWN_IPS + 3)]
    assert client.ip_addresses == expected

    client.add_ip(expected[0])  # already known: nothing moves
    assert client.ip_addresses == expected


def test_long_saved_lists_keep_the_most_recent():
    saved = [f"10.0.1.{i}" for i in range(MAX_KNOWN_IPS + 5)]
    client = ClientObj.from_dict({"uid": "A", "ip_addresses": saved})
    assert client.ip_addresses == saved[-MAX_KNOWN_IPS:]
