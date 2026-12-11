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
"""Linux evdev ``EV_KEY`` events -> key transitions."""

from dataclasses import dataclass

from ..keys import KeyAction, KeyTransition, NativeKeymap


@dataclass(frozen=True, slots=True)
class EvdevRawEvent:
    code: int
    value: int


class EvdevDecoder:
    """evdev values are 0 up, 1 down, 2 repeat: the same as ``KeyAction``."""

    def __init__(self, keymap: NativeKeymap):
        self._keymap = keymap

    def decode(self, raw: EvdevRawEvent) -> list[KeyTransition]:
        key = self._keymap.to_key(raw.code)
        if key is None or raw.value not in (0, 1, 2):
            return []
        return [KeyTransition(key, KeyAction(raw.value))]
