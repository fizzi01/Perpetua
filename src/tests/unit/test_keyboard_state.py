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
"""PressedKeys: the one tracker of keys down."""

from input.keyboard.keys import KeyAction as A
from input.keyboard.keys import KeyTransition as T
from input.keyboard.keys import ModifierGroup
from input.keyboard.keys import PhysicalKey as K
from input.keyboard.state import PressedKeys


def test_down_then_down_is_a_repeat():
    p = PressedKeys()
    assert p.apply(T(K.KEY_W, A.DOWN)) == T(K.KEY_W, A.DOWN)
    assert p.apply(T(K.KEY_W, A.DOWN)) == T(K.KEY_W, A.REPEAT)
    assert p.apply(T(K.KEY_W, A.REPEAT)) == T(K.KEY_W, A.REPEAT)


def test_repeat_on_a_free_key_is_a_down():
    p = PressedKeys()
    assert p.apply(T(K.KEY_W, A.REPEAT)) == T(K.KEY_W, A.DOWN)
    assert K.KEY_W in p


def test_up_on_a_free_key_is_nothing():
    p = PressedKeys()
    assert p.apply(T(K.KEY_W, A.UP)) is None
    p.apply(T(K.KEY_W, A.DOWN))
    assert p.apply(T(K.KEY_W, A.UP)) == T(K.KEY_W, A.UP)
    assert not p


def test_pop_last_runs_in_reverse_press_order():
    p = PressedKeys()
    for k in (K.SHIFT_LEFT, K.KEY_W, K.KEY_A):
        p.apply(T(k, A.DOWN))
    assert [p.pop_last(), p.pop_last(), p.pop_last(), p.pop_last()] == [
        K.KEY_A,
        K.KEY_W,
        K.SHIFT_LEFT,
        None,
    ]


def test_any_of_accepts_either_side():
    p = PressedKeys()
    p.apply(T(K.SHIFT_RIGHT, A.DOWN))
    assert p.any_of(ModifierGroup.SHIFT)
    assert not p.any_of(ModifierGroup.CTRL)


def test_iteration_is_a_snapshot():
    p = PressedKeys()
    p.apply(T(K.KEY_W, A.DOWN))
    p.apply(T(K.KEY_A, A.DOWN))
    for k in p:
        p.discard(k)
    assert len(p) == 0
