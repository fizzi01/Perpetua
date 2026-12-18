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
"""macOS: decode the event tap's raw events."""

from AppKit import NSEvent  # ty:ignore[unresolved-import]
from Quartz import (  # ty:ignore[unresolved-import]
    CGEventGetFlags,
    CGEventGetIntegerValueField,
    kCGKeyboardEventAutorepeat,
    kCGKeyboardEventKeycode,
)

from . import _base
from .backend import KeyboardHook
from .backend._quartz import mac_keymap
from .decode import DarwinDecoder, DarwinRawEvent
from .decode.darwin import SYSTEM_DEFINED


class ServerKeyboardListener(_base.ServerKeyboardListener):
    def _create_decoder(self) -> DarwinDecoder:
        return DarwinDecoder(mac_keymap())

    def _create_hook(self):
        return KeyboardHook(darwin_intercept=self._intercept)

    def _intercept(self, event_type, event):
        """Tap callback: return the event to pass it on, None to swallow it."""
        if event_type == SYSTEM_DEFINED:
            ns_event = NSEvent.eventWithCGEvent_(event)
            raw = DarwinRawEvent(
                kind=event_type, subtype=ns_event.subtype(), data1=ns_event.data1()
            )
        else:
            raw = DarwinRawEvent(
                kind=event_type,
                keycode=CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode),
                flags=CGEventGetFlags(event),
                autorepeat=bool(
                    CGEventGetIntegerValueField(event, kCGKeyboardEventAutorepeat)
                ),
            )
        return event if self._handle_raw(raw) else None


ClientKeyboardController = _base.ClientKeyboardController
