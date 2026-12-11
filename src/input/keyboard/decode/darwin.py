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
"""macOS event tap events -> key transitions."""

from dataclasses import dataclass

from ..keys import MAC_SYSTEM_DEFINED, KeyAction, KeyTransition, NativeKeymap
from ..keys import PhysicalKey as K

# CGEventType values
KEY_DOWN = 10
KEY_UP = 11
FLAGS_CHANGED = 12
SYSTEM_DEFINED = 14

MEDIA_KEYS_SUBTYPE = 8
_MEDIA_DOWN = 0x0A
_MEDIA_UP = 0x0B

# Device dependent flags (IOLLEvent.h NX_DEVICE*KEYMASK): one bit per side.
DEVICE_MODIFIERS: tuple[tuple[int, K], ...] = (
    (0x0001, K.CONTROL_LEFT),
    (0x2000, K.CONTROL_RIGHT),
    (0x0002, K.SHIFT_LEFT),
    (0x0004, K.SHIFT_RIGHT),
    (0x0020, K.ALT_LEFT),
    (0x0040, K.ALT_RIGHT),
    (0x0008, K.META_LEFT),
    (0x0010, K.META_RIGHT),
)
DEVICE_MASK = 0x2000 | 0x7F

# Side independent flags (kCGEventFlagMask*), for events without device bits.
GENERIC_MODIFIERS: dict[K, int] = {
    K.SHIFT_LEFT: 0x20000,
    K.SHIFT_RIGHT: 0x20000,
    K.CONTROL_LEFT: 0x40000,
    K.CONTROL_RIGHT: 0x40000,
    K.ALT_LEFT: 0x80000,
    K.ALT_RIGHT: 0x80000,
    K.META_LEFT: 0x100000,
    K.META_RIGHT: 0x100000,
}
GENERIC_MASK = 0x20000 | 0x40000 | 0x80000 | 0x100000


@dataclass(frozen=True, slots=True)
class DarwinRawEvent:
    kind: int
    keycode: int = 0
    flags: int = 0
    autorepeat: bool = False
    subtype: int = 0
    data1: int = 0


class DarwinDecoder:
    """Turns tap events into transitions; one instance per listener.

    Modifiers arrive as ``flagsChanged`` with the whole flag word, so press or
    release is the change of that key's device bit since the last event.
    """

    def __init__(self, keymap: NativeKeymap):
        self._keymap = keymap
        self._modifiers: frozenset[K] = frozenset()

    def decode(self, raw: DarwinRawEvent) -> list[KeyTransition]:
        if raw.kind == SYSTEM_DEFINED:
            return self._media(raw)
        if raw.kind == FLAGS_CHANGED:
            return self._flags_changed(raw)
        key = self._keymap.to_key(raw.keycode)
        if key is None or raw.kind not in (KEY_DOWN, KEY_UP):
            return []
        if raw.kind == KEY_UP:
            action = KeyAction.UP
        else:
            action = KeyAction.REPEAT if raw.autorepeat else KeyAction.DOWN
        return [KeyTransition(key, action)]

    def _flags_changed(self, raw: DarwinRawEvent) -> list[KeyTransition]:
        key = self._keymap.to_key(raw.keycode)
        if key is K.CAPS_LOCK:
            # One event per press: the lock toggles, there is no release.
            return [
                KeyTransition(key, KeyAction.DOWN),
                KeyTransition(key, KeyAction.UP),
            ]

        wanted = self._modifiers_down(raw.flags, key)
        before, self._modifiers = self._modifiers, wanted
        return [
            KeyTransition(k, KeyAction.DOWN if k in wanted else KeyAction.UP)
            for _, k in DEVICE_MODIFIERS
            if (k in wanted) != (k in before)
        ]

    def _modifiers_down(self, flags: int, key) -> frozenset[K]:
        if flags & DEVICE_MASK:
            return frozenset(k for bit, k in DEVICE_MODIFIERS if flags & bit)
        # Synthetic events may carry only side independent bits: a side stays
        # down while its group bit does, and the event's own key joins it.
        down = {k for k in self._modifiers if flags & GENERIC_MODIFIERS[k]}
        mask = GENERIC_MODIFIERS.get(key)
        if mask is not None and flags & mask:
            down.add(key)
        return frozenset(down)

    def _media(self, raw: DarwinRawEvent) -> list[KeyTransition]:
        if raw.subtype != MEDIA_KEYS_SUBTYPE:
            return []
        key = self._keymap.to_key(MAC_SYSTEM_DEFINED | ((raw.data1 >> 16) & 0xFFFF))
        state = (raw.data1 >> 8) & 0xFF
        if key is None or state not in (_MEDIA_DOWN, _MEDIA_UP):
            return []
        if state == _MEDIA_UP:
            action = KeyAction.UP
        else:
            action = KeyAction.REPEAT if raw.data1 & 0x1 else KeyAction.DOWN
        return [KeyTransition(key, action)]
