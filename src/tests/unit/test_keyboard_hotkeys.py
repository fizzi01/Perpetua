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
"""HotkeyMatcher on physical keys."""

from input.keyboard.hotkeys import Hotkey, HotkeyMatcher
from input.keyboard.keys import KeyAction as A
from input.keyboard.keys import KeyTransition as T
from input.keyboard.keys import ModifierGroup as M
from input.keyboard.keys import PhysicalKey as K
from input.keyboard.state import PressedKeys


class Recorder:
    def __init__(self):
        self.fired = []

    def __call__(self, name):
        return lambda: self.fired.append(name)


def _press(matcher, pressed, *keys):
    consumed = []
    for k in keys:
        t = pressed.apply(T(k, A.DOWN))
        consumed.append(matcher.feed(t, pressed))
    return consumed


def _matcher(rec):
    return HotkeyMatcher(
        [
            Hotkey.of({M.CTRL, M.SHIFT}, {K.KEY_Q}, rec("panic")),
            Hotkey.of({M.CTRL, M.SHIFT}, {K.KEY_P, K.ESCAPE}, rec("server")),
            Hotkey.of({M.CTRL, M.SHIFT}, {K.KEY_P, K.TAB, K.DIGIT_1}, rec("cycle")),
        ]
    )


def test_fires_on_the_completing_down_and_consumes_it():
    rec, pressed = Recorder(), PressedKeys()
    consumed = _press(_matcher(rec), pressed, K.CONTROL_LEFT, K.SHIFT_LEFT, K.KEY_Q)
    assert consumed == [False, False, True]
    assert rec.fired == ["panic"]


def test_either_side_of_a_modifier():
    rec, pressed = Recorder(), PressedKeys()
    _press(_matcher(rec), pressed, K.CONTROL_RIGHT, K.SHIFT_RIGHT, K.KEY_Q)
    assert rec.fired == ["panic"]


def test_modifier_pressed_last_completes_too():
    rec, pressed = Recorder(), PressedKeys()
    consumed = _press(_matcher(rec), pressed, K.KEY_Q, K.SHIFT_LEFT, K.CONTROL_LEFT)
    assert consumed[-1] is True
    assert rec.fired == ["panic"]


def test_panic_fires_while_other_keys_are_held():
    """A game holding W must not lock the panic key out."""
    rec, pressed = Recorder(), PressedKeys()
    _press(_matcher(rec), pressed, K.KEY_W, K.CONTROL_LEFT, K.SHIFT_LEFT, K.KEY_Q)
    assert rec.fired == ["panic"]


def test_partial_combo_does_not_fire():
    rec, pressed = Recorder(), PressedKeys()
    consumed = _press(_matcher(rec), pressed, K.CONTROL_LEFT, K.KEY_P, K.ESCAPE)
    assert consumed == [False, False, False]
    assert rec.fired == []


def test_repeat_and_up_never_fire():
    rec, pressed = Recorder(), PressedKeys()
    m = _matcher(rec)
    _press(m, pressed, K.CONTROL_LEFT, K.SHIFT_LEFT, K.KEY_Q)
    assert not m.feed(T(K.KEY_Q, A.REPEAT), pressed)
    assert not m.feed(T(K.KEY_Q, A.UP), pressed)
    assert rec.fired == ["panic"]


def test_five_key_combo():
    rec, pressed = Recorder(), PressedKeys()
    keys = (K.CONTROL_LEFT, K.SHIFT_LEFT, K.KEY_P, K.TAB, K.DIGIT_1)
    _press(_matcher(rec), pressed, *keys)
    assert rec.fired == ["cycle"]
