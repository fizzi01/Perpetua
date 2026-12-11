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
"""What the keyboard logic needs from a platform: injecting keys, reading locks."""

from typing import Optional, Protocol

from .keys import KeyTransition, Locks
from .state import PressedKeys


class KeyInjector(Protocol):
    def inject(self, t: KeyTransition, held: PressedKeys) -> bool:
        """Send ``t`` to the OS; ``held`` already reflects it. False on failure."""
        ...


class LockState(Protocol):
    supported: Locks

    def read(self) -> Optional[Locks]:
        """Current lock state, None if it cannot be read right now."""
        ...
