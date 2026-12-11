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
"""macOS key injection (Quartz) and lock state (IOKit)."""

import ctypes
import ctypes.util
from typing import Optional

from AppKit import NSEvent  # ty:ignore[unresolved-import]
from Quartz import (  # ty:ignore[unresolved-import]
    CGEventCreateKeyboardEvent,
    CGEventPost,
    CGEventSetFlags,
    CGEventSetIntegerValueField,
    CGEventSetType,
    CGEventSourceCreate,
    CGEventSourceFlagsState,
    kCGEventFlagMaskAlphaShift,
    kCGEventFlagsChanged,
    kCGEventSourceStateHIDSystemState,
    kCGHIDEventTap,
    kCGKeyboardEventAutorepeat,
)

from utils.logging import get_logger

from ..decode.darwin import (
    DEVICE_MODIFIERS,
    GENERIC_MODIFIERS,
    MEDIA_KEYS_SUBTYPE,
    SYSTEM_DEFINED,
)
from ..keys import (
    MAC_SYSTEM_DEFINED,
    KeyAction,
    KeyTransition,
    Locks,
    NativeKeymap,
    PhysicalKey,
    Platform,
    keymap_for,
)
from ..state import PressedKeys

_KB_LAYOUT_ISO = int.from_bytes(b"ISO ", "big")
_CAPS_LOCK_STATE = 1  # kIOHIDCapsLockState
_PARAM_CONNECT = 1  # kIOHIDParamConnectType


def is_iso_keyboard() -> bool:
    """True on ISO Apple keyboards, whose two keys near Shift and 1 swap codes."""
    try:
        carbon = ctypes.cdll.LoadLibrary(ctypes.util.find_library("Carbon"))
        carbon.LMGetKbdType.restype = ctypes.c_uint8
        carbon.KBGetLayoutType.restype = ctypes.c_uint32
        carbon.KBGetLayoutType.argtypes = [ctypes.c_int16]
        return carbon.KBGetLayoutType(carbon.LMGetKbdType()) == _KB_LAYOUT_ISO
    except (OSError, AttributeError):
        return False


def mac_keymap() -> NativeKeymap:
    return keymap_for(Platform.MAC, iso=is_iso_keyboard())


class _HIDSystem:
    """The IOHIDSystem connection: the only reliable way to toggle Caps Lock."""

    def __init__(self):
        iokit = ctypes.cdll.LoadLibrary(ctypes.util.find_library("IOKit"))
        libc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("c"))
        iokit.IOServiceMatching.restype = ctypes.c_void_p
        iokit.IOServiceMatching.argtypes = [ctypes.c_char_p]
        iokit.IOServiceGetMatchingService.restype = ctypes.c_uint32
        iokit.IOServiceGetMatchingService.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        iokit.IOServiceOpen.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        iokit.IOHIDGetModifierLockState.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_bool),
        ]
        iokit.IOHIDSetModifierLockState.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.c_bool,
        ]
        self._iokit = iokit
        task = ctypes.c_uint32.in_dll(libc, "mach_task_self_").value
        service = iokit.IOServiceGetMatchingService(
            0, iokit.IOServiceMatching(b"IOHIDSystem")
        )
        self._connect = ctypes.c_uint32()
        result = iokit.IOServiceOpen(
            service, task, _PARAM_CONNECT, ctypes.byref(self._connect)
        )
        iokit.IOObjectRelease(service)
        if result != 0:
            raise OSError(f"IOServiceOpen(IOHIDSystem) failed: {result:#x}")

    def caps_lock(self) -> bool:
        state = ctypes.c_bool()
        self._iokit.IOHIDGetModifierLockState(
            self._connect, _CAPS_LOCK_STATE, ctypes.byref(state)
        )
        return state.value

    def set_caps_lock(self, on: bool) -> bool:
        return (
            self._iokit.IOHIDSetModifierLockState(self._connect, _CAPS_LOCK_STATE, on)
            == 0
        )


class QuartzKeyInjector:
    """Posts key events at the HID tap, by keycode, with flags of the keys held."""

    def __init__(self, keymap: Optional[NativeKeymap] = None):
        self._keymap = keymap or mac_keymap()
        self._source = CGEventSourceCreate(kCGEventSourceStateHIDSystemState)
        self._hid: Optional[_HIDSystem] = None
        self._logger = get_logger(self.__class__.__name__)

    def inject(self, t: KeyTransition, held: PressedKeys) -> bool:
        code = self._keymap.to_native(t.key)
        if code is None:
            return False
        if code & MAC_SYSTEM_DEFINED:
            return self._media(code & ~MAC_SYSTEM_DEFINED, t.action)
        if t.key is PhysicalKey.CAPS_LOCK:
            return self._caps_lock(t.action)

        event = CGEventCreateKeyboardEvent(
            self._source, code, t.action is not KeyAction.UP
        )
        if t.key in GENERIC_MODIFIERS:
            CGEventSetType(event, kCGEventFlagsChanged)
        CGEventSetFlags(event, self._flags(held))
        if t.action is KeyAction.REPEAT:
            CGEventSetIntegerValueField(event, kCGKeyboardEventAutorepeat, 1)
        CGEventPost(kCGHIDEventTap, event)
        return True

    @staticmethod
    def _flags(held: PressedKeys) -> int:
        flags = 0
        for bit, key in DEVICE_MODIFIERS:
            if key in held:
                flags |= bit | GENERIC_MODIFIERS[key]
        if (
            CGEventSourceFlagsState(kCGEventSourceStateHIDSystemState)
            & kCGEventFlagMaskAlphaShift
        ):
            flags |= kCGEventFlagMaskAlphaShift
        return flags

    def _caps_lock(self, action: KeyAction) -> bool:
        # A posted Caps Lock event does not toggle the lock; the HID system does.
        if action is not KeyAction.DOWN:
            return True
        try:
            if self._hid is None:
                self._hid = _HIDSystem()
            return self._hid.set_caps_lock(not self._hid.caps_lock())
        except OSError as e:
            self._logger.error("Cannot toggle Caps Lock", error=str(e))
            return False

    @staticmethod
    def _media(nx_key: int, action: KeyAction) -> bool:
        state = 0x0B if action is KeyAction.UP else 0x0A
        repeat = 1 if action is KeyAction.REPEAT else 0
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            SYSTEM_DEFINED,
            (0, 0),
            state << 8,
            0,
            0,
            0,
            MEDIA_KEYS_SUBTYPE,
            (nx_key << 16) | (state << 8) | repeat,
            -1,
        )
        CGEventPost(kCGHIDEventTap, event.CGEvent())
        return True


class QuartzLockState:
    """macOS has a Caps Lock only."""

    supported = Locks.CAPS

    def read(self) -> Optional[Locks]:
        flags = CGEventSourceFlagsState(kCGEventSourceStateHIDSystemState)
        return Locks.CAPS if flags & kCGEventFlagMaskAlphaShift else Locks.NONE
