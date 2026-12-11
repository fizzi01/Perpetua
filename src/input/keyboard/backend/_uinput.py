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
"""Linux keyboard capture and injection through evdev and uinput.

The only keyboard path that does not depend on pynput, so Wayland sessions
work even where pynput cannot load.
"""

import asyncio
import threading
from typing import Callable, Optional

import evdev
import uvloop
from evdev import UInput, ecodes

from utils.logging import get_logger

from ..keys import KEY_TABLE, KeyTransition, Locks, NativeKeymap, Platform, keymap_for
from ..state import PressedKeys

KEY_MAX = 767  # kernel KEY_MAX; codes above this are rejected by uinput

_LEDS: dict[Locks, int] = {
    Locks.CAPS: ecodes.LED_CAPSL,
    Locks.NUM: ecodes.LED_NUML,
    Locks.SCROLL: ecodes.LED_SCROLLL,
}


def find_keyboards(devices: Optional[list[str]] = None) -> list[evdev.InputDevice]:
    """Return all /dev/input/eventX devices that look like keyboards."""
    result = []
    for path in evdev.list_devices():
        if devices and path not in devices:
            continue
        try:
            dev = evdev.InputDevice(path)
            caps = dev.capabilities()
            keys = caps.get(ecodes.EV_KEY, [])
            if ecodes.KEY_A in keys and ecodes.KEY_SPACE in keys:
                result.append(dev)
            else:
                dev.close()
        except (PermissionError, OSError):
            pass
    return result


def make_uinput(keyboards: list[evdev.InputDevice]) -> UInput:
    """Create a UInput device that mirrors the union of all keyboard keys."""
    all_keys: set[int] = set()
    for dev in keyboards:
        caps = dev.capabilities()
        for code in caps.get(ecodes.EV_KEY, []):
            if isinstance(code, int) and code <= KEY_MAX:
                all_keys.add(code)
    return UInput(
        name="perpetua-keyboard",
        events={ecodes.EV_KEY: sorted(all_keys)},
    )


class UinputKeyInjector:
    """Writes evdev codes to a virtual keyboard declaring every table key."""

    def __init__(self, keymap: Optional[NativeKeymap] = None):
        self._keymap = keymap or keymap_for(Platform.EVDEV)
        codes = sorted(
            row.evdev
            for row in KEY_TABLE
            if row.evdev is not None and row.evdev <= KEY_MAX
        )
        self._dev = UInput(name="perpetua-keyboard", events={ecodes.EV_KEY: codes})

    def inject(self, t: KeyTransition, held: PressedKeys) -> bool:
        code = self._keymap.to_native(t.key)
        if code is None:
            return False
        try:
            self._dev.write(ecodes.EV_KEY, code, int(t.action))
        finally:
            self._dev.syn()
        return True

    def __del__(self):
        dev = getattr(self, "_dev", None)
        if dev is not None:
            dev.close()


class EvdevLockState:
    """Lock state from the LEDs of the first readable physical keyboard."""

    supported = Locks.CAPS | Locks.NUM | Locks.SCROLL

    def read(self) -> Optional[Locks]:
        keyboards = find_keyboards()
        try:
            if not keyboards:
                return None
            leds = set(keyboards[0].leds())
        finally:
            for dev in keyboards:
                dev.close()
        locks = Locks.NONE
        for lock, led in _LEDS.items():
            if led in leds:
                locks |= lock
        return locks


class KeyboardHook(threading.Thread):
    """Grabs the physical keyboards and reports every key event.

    ``on_event(event)`` returns True to let the event through to the local
    session (re-emitted on a uinput device), False to swallow it.
    """

    def __init__(
        self,
        on_event: Callable[[evdev.InputEvent], bool],
        devices: Optional[list[str]] = None,
    ):
        super().__init__(daemon=True)
        self._logger = get_logger(self.__class__.__name__)
        self._on_event = on_event
        self._running = threading.Event()
        self._cleanup_done = threading.Event()
        self._devices = find_keyboards(devices)
        self._ui = make_uinput(self._devices)
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def run(self):
        self._running.set()
        try:
            for dev in self._devices:
                dev.grab()
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
            asyncio.set_event_loop(self._loop)
            tasks = [self._forward(dev) for dev in self._devices]
            self._loop.run_until_complete(asyncio.gather(*tasks))
        except asyncio.CancelledError:
            pass
        except RuntimeError as e:
            if "Event loop is closed" not in str(e):
                self._logger.error("Error in thread", error=str(e))
        except Exception as e:
            self._logger.error("Error in thread", error=str(e))
        finally:
            for dev in self._devices:
                self._logger.debug("Ungrab device", path=dev.path, name=dev.name)
                try:
                    dev.ungrab()
                except Exception:
                    pass
            self._ui.close()
            self._cleanup_done.set()

    async def _forward(self, dev: evdev.InputDevice):
        async for event in dev.async_read_loop():
            if not self._running.is_set():
                break
            if event.type != ecodes.EV_KEY:
                continue
            try:
                passthrough = self._on_event(event)
            except Exception as e:
                self._logger.error("Error in key event handler", error=str(e))
                passthrough = True
            if passthrough:
                self._ui.write_event(event)
                self._ui.syn()

    def is_alive(self):
        return self._running.is_set() and super().is_alive()

    def stop(self):
        self._running.clear()
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)

    def join(self, timeout=None):
        self._cleanup_done.wait(timeout)
