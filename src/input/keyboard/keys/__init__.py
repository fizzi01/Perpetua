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
"""Physical key identity. Pure: no OS imports, testable everywhere."""

from .native import NativeKeymap, Platform, keymap_for
from .table import KEY_TABLE, MAC_SYSTEM_DEFINED, KeyRow
from .usage import (
    LOCK_KEYS,
    KeyAction,
    KeyTransition,
    Locks,
    ModifierGroup,
    PhysicalKey,
)

__all__ = [
    "KEY_TABLE",
    "LOCK_KEYS",
    "MAC_SYSTEM_DEFINED",
    "KeyAction",
    "KeyRow",
    "KeyTransition",
    "Locks",
    "ModifierGroup",
    "NativeKeymap",
    "PhysicalKey",
    "Platform",
    "keymap_for",
]
