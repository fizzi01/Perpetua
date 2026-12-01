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

"""The channel preamble that opens every connection to the data port."""

import pytest

from utils.net.channel import (
    MAGIC,
    PREAMBLE_SIZE,
    VERSION,
    Channel,
    decode,
    encode,
)


@pytest.mark.parametrize("channel", list(Channel))
def test_round_trip(channel):
    assert len(encode(channel)) == PREAMBLE_SIZE == 4
    assert decode(encode(channel)) is channel


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"PE\x01",  # truncated
        b"XX" + bytes([VERSION, Channel.SESSION]),  # not ours
        MAGIC + bytes([VERSION + 1, Channel.SESSION]),  # another version
        MAGIC + bytes([VERSION, 99]),  # unknown channel
        b"\x16\x03\x01\x02",  # a TLS record without preamble
        b"GET ",
    ],
)
def test_anything_else_is_refused(data):
    assert decode(data) is None
