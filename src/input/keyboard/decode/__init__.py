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
"""Raw capture events -> key transitions, one decoder per platform.

Pure: each raw event is a dataclass of plain ints filled by the platform
adapter, so the decoding is tested on every OS.
"""

from typing import Protocol, TypeVar

from ..keys import KeyTransition
from .darwin import DarwinDecoder, DarwinRawEvent
from .evdev import EvdevDecoder, EvdevRawEvent
from .win32 import Win32Decoder, Win32RawEvent

RawT = TypeVar("RawT", contravariant=True)


class CaptureDecoder(Protocol[RawT]):
    def decode(self, raw: RawT) -> list[KeyTransition]: ...


__all__ = [
    "CaptureDecoder",
    "DarwinDecoder",
    "DarwinRawEvent",
    "EvdevDecoder",
    "EvdevRawEvent",
    "Win32Decoder",
    "Win32RawEvent",
]
