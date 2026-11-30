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

from model.client import MAX_NAME_LEN, ClientObj, ClientsManager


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
def test_any_printable_name_is_accepted(name):
    assert ClientObj(uid="A", hostname=name).host_name == name


@pytest.mark.parametrize("name", ["", "a\nb", "x" * (MAX_NAME_LEN + 1)])
def test_unprintable_or_long_names_are_refused(name):
    with pytest.raises(ValueError):
        ClientObj(uid="A", hostname=name)
