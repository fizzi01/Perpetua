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
"""Bidirectional physical key <-> native code maps, one per platform column."""

from enum import Enum
from functools import lru_cache
from typing import Iterable, Mapping, Optional

from .table import KEY_TABLE, MAC_CAPTURE_ALIASES, MAC_ISO_OVERRIDES, KeyRow
from .usage import PhysicalKey


class Platform(str, Enum):
    """A column of ``KEY_TABLE``."""

    MAC = "mac"
    WIN = "win"
    EVDEV = "evdev"


class NativeKeymap:
    """Maps physical keys to one platform's native codes and back.

    ``aliases`` are extra native codes read as a key, never written.
    """

    __slots__ = ("_to_native", "_to_key")

    def __init__(
        self,
        pairs: Iterable[tuple[PhysicalKey, int]],
        aliases: Optional[Mapping[int, PhysicalKey]] = None,
    ):
        self._to_native: dict[PhysicalKey, int] = {}
        self._to_key: dict[int, PhysicalKey] = {}
        for key, code in pairs:
            self._read_as(code, key)
            self._to_native[key] = code
        for code, key in (aliases or {}).items():
            self._read_as(code, key)

    def _read_as(self, code: int, key: PhysicalKey) -> None:
        if code in self._to_key:
            raise ValueError(
                f"native code {code:#x} maps to both "
                f"{self._to_key[code].name} and {key.name}"
            )
        self._to_key[code] = key

    @classmethod
    def from_table(
        cls,
        platform: Platform,
        table: Iterable[KeyRow] = KEY_TABLE,
        overrides: Optional[Mapping[PhysicalKey, int]] = None,
        aliases: Optional[Mapping[int, PhysicalKey]] = None,
    ) -> "NativeKeymap":
        overrides = overrides or {}
        pairs = []
        for row in table:
            code = overrides.get(row.key, getattr(row, platform.value))
            if code is not None:
                pairs.append((row.key, code))
        return cls(pairs, aliases)

    def to_native(self, key: PhysicalKey) -> Optional[int]:
        return self._to_native.get(key)

    def to_key(self, code: int) -> Optional[PhysicalKey]:
        return self._to_key.get(code)

    def __len__(self) -> int:
        return len(self._to_native)


@lru_cache(maxsize=None)
def keymap_for(platform: Platform, iso: bool = False) -> NativeKeymap:
    """The keymap of a platform. ``iso`` selects the macOS ISO keyboard swap."""
    if platform is not Platform.MAC:
        return NativeKeymap.from_table(platform)
    return NativeKeymap.from_table(
        platform,
        overrides=MAC_ISO_OVERRIDES if iso else None,
        aliases=MAC_CAPTURE_ALIASES,
    )
