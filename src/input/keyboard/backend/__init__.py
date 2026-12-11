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
"""Picks the capture hook, the key injector and the lock reader per platform."""

from input._platform import (
    BackendRule,
    is_darwin,
    is_linux,
    is_wayland,
    is_windows,
    resolve_backend,
)

_RULES = [
    # Linux: capture from evdev, X11 and Wayland alike
    BackendRule(
        condition=is_linux,
        module="._uinput",
        symbols={"KeyboardHook": "KeyboardHook"},
        names={"keyboard_listener": "uinput"},
    ),
    BackendRule(
        condition=lambda: is_linux() and is_wayland(),
        module="._uinput",
        symbols={"KeyInjector": "UinputKeyInjector", "LockState": "EvdevLockState"},
        names={"keyboard_controller": "uinput"},
    ),
    BackendRule(
        condition=lambda: is_linux() and not is_wayland(),
        module="._xtest",
        symbols={"KeyInjector": "XTestKeyInjector", "LockState": "XLockState"},
        names={"keyboard_controller": "xtest"},
    ),
    BackendRule(
        condition=is_darwin,
        module="._quartz",
        symbols={"KeyInjector": "QuartzKeyInjector", "LockState": "QuartzLockState"},
        names={"keyboard_controller": "quartz"},
    ),
    BackendRule(
        condition=is_windows,
        module="._sendinput",
        symbols={"KeyInjector": "SendInputKeyInjector", "LockState": "Win32LockState"},
        names={"keyboard_controller": "sendinput"},
    ),
    # macOS and Windows: pynput hosts the event tap / low-level hook only;
    # the raw events are decoded by input.keyboard.decode.
    BackendRule(
        condition=None,
        module="pynput.keyboard",
        symbols={"KeyboardHook": "Listener"},
        names={"keyboard_listener": "pynput"},
    ),
]

BACKEND, _symbols = resolve_backend(__name__, _RULES)

KeyboardHook = _symbols["KeyboardHook"]
KeyInjector = _symbols["KeyInjector"]
LockState = _symbols["LockState"]

__all__ = ["BACKEND", "KeyboardHook", "KeyInjector", "LockState"]
