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

from ..keys import KeyAction, KeyTransition, NativeKeymap

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10

_DOWN = frozenset({WM_KEYDOWN, WM_SYSKEYDOWN})
_UP = frozenset({WM_KEYUP, WM_SYSKEYUP})

# The left Ctrl Windows makes up when AltGr is pressed. The shifts it wraps
# around navigation keys while NumLock is on arrive as extended 0x2A/0x36,
# codes the table does not have, so they are dropped there.
SYNTHETIC_SCANS = frozenset({0x21D})


@dataclass(frozen=True, slots=True)
class Win32RawEvent:
    msg: int
    scan: int
    flags: int


class Win32Decoder:
    """Stateless: Windows repeats a held key as more key downs, which
    ``PressedKeys`` turns into ``REPEAT``."""

    def __init__(self, keymap: NativeKeymap):
        self._keymap = keymap

    def decode(self, raw: Win32RawEvent) -> list[KeyTransition]:
        if raw.flags & LLKHF_INJECTED or raw.scan in SYNTHETIC_SCANS:
            return []
        code = raw.scan | 0xE000 if raw.flags & LLKHF_EXTENDED else raw.scan
        key = self._keymap.to_key(code)
        if key is None:
            return []
        if raw.msg in _DOWN:
            return [KeyTransition(key, KeyAction.DOWN)]
        if raw.msg in _UP:
            return [KeyTransition(key, KeyAction.UP)]
        return []
