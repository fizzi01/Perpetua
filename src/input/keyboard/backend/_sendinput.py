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
"""Windows key injection (SendInput by scan code), lock state, scan lookup."""

import ctypes
from typing import Optional

from pynput._util.win32 import INPUT, INPUT_union, KEYBDINPUT, SendInput

from ..keys import (
    KeyAction,
    KeyTransition,
    Locks,
    NativeKeymap,
    PhysicalKey,
    Platform,
    keymap_for,
)
from ..state import PressedKeys

# NumLock and Pause share scan code 0x45 and differ only by prefixes that
# SendInput cannot express; their virtual keys are unambiguous.
_BY_VIRTUAL_KEY: dict[PhysicalKey, int] = {
    PhysicalKey.NUM_LOCK: 0x90,
    PhysicalKey.PAUSE: 0x13,
}

_LOCK_VIRTUAL_KEYS: dict[Locks, int] = {
    Locks.CAPS: 0x14,
    Locks.NUM: 0x90,
    Locks.SCROLL: 0x91,
}

_GetKeyState = ctypes.windll.user32.GetKeyState  # ty:ignore[unresolved-attribute]

_MAPVK_VK_TO_VSC_EX = 4
_MapVirtualKeyW = ctypes.windll.user32.MapVirtualKeyW  # ty:ignore[unresolved-attribute]
_MapVirtualKeyW.argtypes = (ctypes.c_uint, ctypes.c_uint)
_MapVirtualKeyW.restype = ctypes.c_uint


def scan_for_virtual_key(vk: int) -> int:
    """Scan code of ``vk`` on the active layout, 0xE0xx when extended, 0 if none."""
    return _MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC_EX)


class SendInputKeyInjector:
    """Scan codes, so games reading raw input see the same keys as apps."""

    def __init__(self, keymap: Optional[NativeKeymap] = None):
        self._keymap = keymap or keymap_for(Platform.WIN)

    def inject(self, t: KeyTransition, held: PressedKeys) -> bool:
        up = KEYBDINPUT.KEYUP if t.action is KeyAction.UP else 0
        vk = _BY_VIRTUAL_KEY.get(t.key)
        if vk is not None:
            return self._send(KEYBDINPUT(wVk=vk, wScan=0, dwFlags=up))

        code = self._keymap.to_native(t.key)
        if code is None:
            return False
        flags = KEYBDINPUT.SCANCODE | up
        if code & 0xFF00 == 0xE000:
            flags |= KEYBDINPUT.EXTENDEDKEY
        return self._send(KEYBDINPUT(wVk=0, wScan=code & 0xFF, dwFlags=flags))

    @staticmethod
    def _send(ki: KEYBDINPUT) -> bool:
        event = INPUT(type=INPUT.KEYBOARD, value=INPUT_union(ki=ki))
        return SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT)) == 1


class Win32LockState:
    supported = Locks.CAPS | Locks.NUM | Locks.SCROLL

    def read(self) -> Optional[Locks]:
        locks = Locks.NONE
        for lock, vk in _LOCK_VIRTUAL_KEYS.items():
            if _GetKeyState(vk) & 1:
                locks |= lock
        return locks
