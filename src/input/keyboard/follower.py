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
"""Client side: applies the server's keyboard session to the local OS."""

import time
from typing import Callable, Optional

from event import (
    KeyboardEvent,
    KeyEnterEvent,
    KeyEvent,
    KeyLeaveEvent,
    KeySyncEvent,
)
from utils.logging import get_logger

from .forwarder import SYNC_PERIOD
from .keys import LOCK_KEYS, KeyAction, KeyTransition, Locks, PhysicalKey
from .ports import KeyInjector, LockState
from .state import PressedKeys

# Keys held with no word from the server for this long are released.
LEASE = 4 * SYNC_PERIOD


class KeyFollower:
    """Follows the server: keys only between ``enter`` and ``leave``.

    Every key it presses is in ``held``, so a release always hits the native
    key its press did, and ``release_all`` leaves nothing down. A ``sync``
    only ever releases; pressing late would be worse than missing a key.

    Not thread safe: one owner thread.
    """

    def __init__(
        self,
        injector: KeyInjector,
        locks: Optional[LockState] = None,
        clock: Callable[[], float] = time.monotonic,
        lease: float = LEASE,
    ):
        self._injector = injector
        self._locks = locks
        self._clock = clock
        self._lease = lease
        self._held = PressedKeys()
        self._open = False
        self._deadline = 0.0
        self._unknown: set[int] = set()
        self._logger = get_logger(self.__class__.__name__)

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def held(self) -> tuple[PhysicalKey, ...]:
        return self._held.held()

    def handle(self, event: KeyboardEvent) -> None:
        if isinstance(event, KeyEnterEvent):
            self.release_all()
            self._align_locks(Locks(event.locks), Locks(event.known))
            self._open = True
        elif isinstance(event, KeyLeaveEvent):
            self.release_all()
            self._open = False
        elif not self._open:
            return
        elif isinstance(event, KeyEvent):
            self._on_key(event)
        elif isinstance(event, KeySyncEvent):
            self._on_sync(event)
        self._deadline = self._clock() + self._lease

    def lease_remaining(self) -> Optional[float]:
        """Seconds before the held keys expire, None when nothing is held."""
        if not self._held:
            return None
        return self._deadline - self._clock()

    def expire_lease(self) -> None:
        if self._held:
            self._logger.warning(
                "No word from the server, releasing keys",
                keys=[k.name for k in self._held],
            )
        self.release_all()

    def release_all(self) -> None:
        while (key := self._held.pop_last()) is not None:
            self._inject(KeyTransition(key, KeyAction.UP))

    def _on_key(self, event: KeyEvent) -> None:
        key = self._known(event.code)
        if key is None:
            return
        try:
            action = KeyAction(event.action)
        except ValueError:
            return
        effective = self._held.apply(KeyTransition(key, action))
        if effective is None:
            return
        if not self._inject(effective) and effective.action is KeyAction.DOWN:
            # Never pressed: nothing to release later.
            self._held.discard(key)

    def _on_sync(self, event: KeySyncEvent) -> None:
        keep = set(event.held)
        for key in self._held:
            if int(key) not in keep:
                self._held.discard(key)
                self._inject(KeyTransition(key, KeyAction.UP))

    def _align_locks(self, wanted: Locks, known: Locks) -> None:
        if self._locks is None:
            return
        known &= self._locks.supported
        current = self._locks.read() if known else None
        if current is None:
            return
        for lock, key in LOCK_KEYS.items():
            if lock & known and bool(wanted & lock) != bool(current & lock):
                self._inject(KeyTransition(key, KeyAction.DOWN))
                self._inject(KeyTransition(key, KeyAction.UP))

    def _inject(self, t: KeyTransition) -> bool:
        try:
            return self._injector.inject(t, self._held)
        except Exception as e:
            self._logger.error("Key injection failed", key=t.key.name, error=str(e))
            return False

    def _known(self, code: int) -> Optional[PhysicalKey]:
        try:
            return PhysicalKey(code)
        except ValueError:
            if code not in self._unknown:
                self._unknown.add(code)
                self._logger.warning("Unknown key code from server", code=code)
            return None
