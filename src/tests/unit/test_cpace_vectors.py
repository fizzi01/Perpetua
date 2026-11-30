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

"""CPace against the official draft-irtf-cfrg-cpace-21 test vectors."""

import hashlib
import json
from pathlib import Path

import pytest

from utils.crypto import cpace

VECTORS = json.loads(
    (Path(__file__).parent / "data" / "cpace_x25519_vectors.json").read_text()
)
TV = {k: bytes.fromhex(v) for k, v in VECTORS["protocol"].items()}
LOW = VECTORS["low_order"]


def test_prepend_len():
    assert cpace.prepend_len(b"").hex() == "00"
    assert cpace.prepend_len(b"1234").hex() == "0431323334"
    assert cpace.prepend_len(bytes(range(127)))[:1].hex() == "7f"
    assert cpace.prepend_len(bytes(range(128)))[:2].hex() == "8001"


def test_lv_cat_and_transcript():
    assert cpace.lv_cat(b"1234", b"5", b"", b"678").hex() == "043132333401350003363738"
    assert (
        cpace.transcript_ir(b"123", b"PartyA", b"234", b"PartyB").hex()
        == "03313233065061727479410332333406506172747942"
    )


def test_generator():
    assert cpace.calculate_generator(TV["PRS"], TV["CI"], TV["sid"]) == TV["g"]


def test_protocol_run():
    g = TV["g"]
    ya_pub = cpace.scalar_mult(TV["ya"], g)
    yb_pub = cpace.scalar_mult(TV["yb"], g)
    assert ya_pub == TV["Ya"]
    assert yb_pub == TV["Yb"]

    k = cpace.scalar_mult(TV["ya"], yb_pub)
    assert k == cpace.scalar_mult(TV["yb"], ya_pub) == TV["K"]

    transcript = cpace.transcript_ir(ya_pub, TV["ADa"], yb_pub, TV["ADb"])
    assert cpace.session_key(TV["sid"], k, transcript) == TV["ISK_IR"]
    sid_output = hashlib.sha512(b"CPaceSidOutput" + transcript).digest()
    assert sid_output == TV["sid_output_ir"]


@pytest.mark.parametrize("point", LOW["points"], ids=lambda p: "u" + p["name"])
def test_low_order_points(point):
    scalar, u = bytes.fromhex(LOW["scalar"]), bytes.fromhex(point["u"])
    if point["name"] in LOW["must_abort"]:
        with pytest.raises(cpace.CPaceAbort):
            cpace.scalar_mult(scalar, u)
    else:
        assert cpace.scalar_mult(scalar, u).hex() == point["q"]


def test_generator_depends_on_every_input():
    g = TV["g"]
    assert cpace.calculate_generator(b"Passwore", TV["CI"], TV["sid"]) != g
    assert cpace.calculate_generator(TV["PRS"], TV["CI"] + b"x", TV["sid"]) != g
    assert cpace.calculate_generator(TV["PRS"], TV["CI"], TV["sid"][:-1] + b"\0") != g


def test_confirmation_tags_bind_both_parties():
    isk, sid = TV["ISK_IR"], TV["sid"]
    tag_a = cpace.confirmation_tag(isk, sid, TV["Ya"], TV["ADa"])
    assert tag_a == cpace.confirmation_tag(isk, sid, TV["Ya"], TV["ADa"])
    assert tag_a != cpace.confirmation_tag(isk, sid, TV["Yb"], TV["ADb"])
    assert tag_a != cpace.confirmation_tag(bytes(64), sid, TV["Ya"], TV["ADa"])
