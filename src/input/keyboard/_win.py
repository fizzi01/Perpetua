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
"""Windows: decode the low-level keyboard hook's raw events."""

from . import _base
from .backend import KeyboardHook
from .backend._sendinput import scan_for_virtual_key
from .decode import Win32Decoder, Win32RawEvent
from .keys import Platform, keymap_for


class ServerKeyboardListener(_base.ServerKeyboardListener):
    def _create_decoder(self) -> Win32Decoder:
        return Win32Decoder(keymap_for(Platform.WIN), scan_for_vk=scan_for_virtual_key)

    def _create_hook(self):
        return KeyboardHook(win32_event_filter=self._filter)

    def _filter(self, msg, data):
        """Hook filter: decide suppression here, keep pynput's own decoding off."""
        keep = self._handle_raw(
            Win32RawEvent(msg, data.scanCode, data.flags, data.vkCode)
        )
        if self._hook is not None:
            self._hook._suppress = not keep
        return False


ClientKeyboardController = _base.ClientKeyboardController
