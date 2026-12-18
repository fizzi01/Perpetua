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
"""Linux: decode evdev events from the grabbed keyboards."""

from . import _base
from .backend import KeyboardHook
from .decode import EvdevDecoder, EvdevRawEvent
from .keys import Platform, keymap_for


class ServerKeyboardListener(_base.ServerKeyboardListener):
    def _create_decoder(self) -> EvdevDecoder:
        return EvdevDecoder(keymap_for(Platform.EVDEV))

    def _create_hook(self):
        return KeyboardHook(on_event=self._on_event)

    def _on_event(self, event) -> bool:
        return self._handle_raw(EvdevRawEvent(event.code, event.value))


ClientKeyboardController = _base.ClientKeyboardController
