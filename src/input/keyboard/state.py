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
"""The set of keys currently down. Not thread safe: one owner thread each."""

from typing import Iterator, Optional

from .keys import KeyAction, KeyTransition, ModifierGroup, PhysicalKey


class PressedKeys:
    """Keys down, in press order, and the transition each event really is."""

    __slots__ = ("_keys",)

    def __init__(self):
        # A dict keeps press order, so releases can run in reverse.
        self._keys: dict[PhysicalKey, None] = {}

    def apply(self, t: KeyTransition) -> Optional[KeyTransition]:
        """Record ``t`` and return its effective form.

        A down on a held key is a repeat, a repeat on a free key is a down,
        and an up on a free key is nothing.
        """
        held = t.key in self._keys
        if t.action is KeyAction.UP:
            if not held:
                return None
            del self._keys[t.key]
            return t
        if held:
            if t.action is KeyAction.REPEAT:
                return t
            return KeyTransition(t.key, KeyAction.REPEAT)
        self._keys[t.key] = None
        if t.action is KeyAction.DOWN:
            return t
        return KeyTransition(t.key, KeyAction.DOWN)

    def discard(self, key: PhysicalKey) -> None:
        self._keys.pop(key, None)

    def pop_last(self) -> Optional[PhysicalKey]:
        """Remove and return the most recently pressed key."""
        if not self._keys:
            return None
        key = next(reversed(self._keys))
        del self._keys[key]
        return key

    def any_of(self, group: ModifierGroup) -> bool:
        return any(k in self._keys for k in group.value)

    def held(self) -> tuple[PhysicalKey, ...]:
        return tuple(self._keys)

    def clear(self) -> None:
        self._keys.clear()

    def __contains__(self, key: object) -> bool:
        return key in self._keys

    def __iter__(self) -> Iterator[PhysicalKey]:
        return iter(tuple(self._keys))

    def __len__(self) -> int:
        return len(self._keys)

    def __bool__(self) -> bool:
        return bool(self._keys)
