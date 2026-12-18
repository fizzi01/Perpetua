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
"""Windows low-level keyboard hook events -> key transitions."""

from dataclasses import dataclass
from typing import Callable

from ..keys import KeyAction, KeyTransition, NativeKeymap

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

LLKHF_EXTENDED = 0x01

_DOWN = frozenset({WM_KEYDOWN, WM_SYSKEYDOWN})
_UP = frozenset({WM_KEYUP, WM_SYSKEYUP})

# Keys Windows makes up, marked by bit 0x200 in the hook's scan code: the
# left Ctrl it sends with AltGr (0x21D), and the Shift release it wraps
# around a numpad navigation key while NumLock is on and a Shift is held
# (0x22A, 0x236).
SYNTHETIC_SCANS = frozenset({0x21D, 0x22A, 0x236})

# The low-level hook flags the real right Shift as extended, although its
# scan code is the plain 0x36 and the table only knows that one.
_RIGHT_SHIFT_EXTENDED = 0xE036
_RIGHT_SHIFT = 0x36


@dataclass(frozen=True, slots=True)
class Win32RawEvent:
    msg: int
    scan: int
    flags: int
    vk: int = 0


class Win32Decoder:
    """Stateless: Windows repeats a held key as more key downs, which
    ``PressedKeys`` turns into ``REPEAT``.

    Injected events are keys too: remappers, macros and the media keys
    Windows itself injects. Those may come by virtual key alone, with no scan
    code; ``scan_for_vk`` then gives the scan code (0xE0xx when extended) of
    the virtual key on the active layout, 0 when there is none.
    """

    def __init__(
        self,
        keymap: NativeKeymap,
        scan_for_vk: Callable[[int], int] = lambda vk: 0,
    ):
        self._keymap = keymap
        self._scan_for_vk = scan_for_vk

    def decode(self, raw: Win32RawEvent) -> list[KeyTransition]:
        if raw.scan in SYNTHETIC_SCANS:
            return []
        key = self._keymap.to_key(self._native_code(raw))
        if key is None:
            return []
        if raw.msg in _DOWN:
            return [KeyTransition(key, KeyAction.DOWN)]
        if raw.msg in _UP:
            return [KeyTransition(key, KeyAction.UP)]
        return []

    def _native_code(self, raw: Win32RawEvent) -> int:
        if raw.scan == 0:
            return self._scan_for_vk(raw.vk) or 0
        code = raw.scan | 0xE000 if raw.flags & LLKHF_EXTENDED else raw.scan
        if code == _RIGHT_SHIFT_EXTENDED:
            return _RIGHT_SHIFT
        return code
