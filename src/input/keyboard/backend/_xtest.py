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
"""X11 key injection (XTest by keycode) and lock state (keyboard LEDs)."""

from typing import Optional

from Xlib import X  # ty:ignore[unresolved-import]
from Xlib import display as xdisplay  # ty:ignore[unresolved-import]
from Xlib.ext import xtest  # ty:ignore[unresolved-import]

from ..keys import KeyAction, KeyTransition, Locks, NativeKeymap, Platform, keymap_for
from ..state import PressedKeys

# X11 keycodes are evdev codes shifted by 8.
_X_KEYCODE_OFFSET = 8
# Core protocol LED bits as set by xkb: Caps, Num, Scroll.
_LED_BITS: dict[Locks, int] = {Locks.CAPS: 0x1, Locks.NUM: 0x2, Locks.SCROLL: 0x4}


class XTestKeyInjector:
    def __init__(self, keymap: Optional[NativeKeymap] = None):
        self._keymap = keymap or keymap_for(Platform.EVDEV)
        self._display = xdisplay.Display()

    def inject(self, t: KeyTransition, held: PressedKeys) -> bool:
        code = self._keymap.to_native(t.key)
        if code is None:
            return False
        kind = X.KeyRelease if t.action is KeyAction.UP else X.KeyPress
        xtest.fake_input(self._display, kind, code + _X_KEYCODE_OFFSET)
        self._display.sync()
        return True


class XLockState:
    supported = Locks.CAPS | Locks.NUM | Locks.SCROLL

    def __init__(self):
        self._display = xdisplay.Display()

    def read(self) -> Optional[Locks]:
        mask = self._display.get_keyboard_control().led_mask
        locks = Locks.NONE
        for lock, bit in _LED_BITS.items():
            if mask & bit:
                locks |= lock
        return locks
