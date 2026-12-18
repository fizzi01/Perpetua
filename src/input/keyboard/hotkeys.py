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
"""Hotkeys on physical keys: no layout or shift normalization needed."""

from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

from .keys import KeyAction, KeyTransition, ModifierGroup, PhysicalKey
from .state import PressedKeys


@dataclass(frozen=True, slots=True)
class Hotkey:
    """Fires when all of its modifiers (either side) and keys are held."""

    modifiers: frozenset[ModifierGroup]
    keys: frozenset[PhysicalKey]
    action: Callable[[], None]

    @classmethod
    def of(
        cls,
        modifiers: Iterable[ModifierGroup],
        keys: Iterable[PhysicalKey],
        action: Callable[[], None],
    ) -> "Hotkey":
        return cls(frozenset(modifiers), frozenset(keys), action)

    def involves(self, key: PhysicalKey) -> bool:
        return key in self.keys or any(key in g.value for g in self.modifiers)

    def matches(self, pressed: PressedKeys) -> bool:
        return all(pressed.any_of(g) for g in self.modifiers) and all(
            k in pressed for k in self.keys
        )


class HotkeyMatcher:
    """Checks each key down against the hotkeys, first match wins.

    Like a chord, a hotkey fires on the down that completes it, whichever key
    that is; other keys held at the same time do not prevent it.
    """

    def __init__(self, hotkeys: Sequence[Hotkey]):
        self._hotkeys = tuple(hotkeys)

    def feed(self, t: KeyTransition, pressed: PressedKeys) -> bool:
        """Run the hotkey ``t`` completes, if any; True means ``t`` is consumed.

        ``pressed`` must already include ``t``.
        """
        if t.action is not KeyAction.DOWN:
            return False
        for hotkey in self._hotkeys:
            if hotkey.involves(t.key) and hotkey.matches(pressed):
                hotkey.action()
                return True
        return False
