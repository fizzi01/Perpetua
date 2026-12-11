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
"""Server side: what reaches the active client, and when."""

from typing import Callable, Optional

from event import (
    KeyboardEvent,
    KeyEnterEvent,
    KeyEvent,
    KeyLeaveEvent,
    KeySyncEvent,
)

from .keys import KeyAction, KeyTransition
from .ports import LockState
from .state import PressedKeys

# Period of ``sync`` while keys are held; the client lease is a few of these.
SYNC_PERIOD = 0.25


class KeyForwarder:
    """The only authority on keyboard focus.

    The stream handler opens and closes the session (``StreamFraming``), so
    keys and focus changes share one ordered stream. Only keys pressed during
    the session are released on the client: a key held on the server before
    entering never reaches it, not even as a stray release.

    Runs on the event loop thread only.
    """

    def __init__(
        self,
        send: Callable[[KeyboardEvent], object],
        locks: Optional[LockState] = None,
    ):
        self._send = send
        self._locks = locks
        self._forwarded = PressedKeys()
        self._open = False

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def holding(self) -> bool:
        """Keys pressed on the client and not released yet."""
        return bool(self._forwarded)

    # StreamFraming

    def opening(self) -> KeyEnterEvent:
        self._forwarded.clear()
        self._open = True
        state = self._locks.read() if self._locks is not None else None
        if state is None:
            return KeyEnterEvent()
        return KeyEnterEvent(int(state), int(self._locks.supported))

    def closing(self) -> Optional[KeyLeaveEvent]:
        was_open = self._open
        self._forwarded.clear()
        self._open = False
        return KeyLeaveEvent() if was_open else None

    # Input

    def on_transition(self, t: KeyTransition, consumed: bool = False) -> None:
        """Forward ``t`` if it belongs to the session."""
        if not self._open:
            return
        if t.action is KeyAction.DOWN:
            if consumed:
                return
        elif t.key not in self._forwarded:
            return
        effective = self._forwarded.apply(t)
        if effective is not None:
            self._send(KeyEvent(int(effective.key), int(effective.action)))

    def snapshot(self) -> Optional[KeySyncEvent]:
        """The ``sync`` to send now, or None when nothing is held."""
        if not self._open or not self._forwarded:
            return None
        return KeySyncEvent(tuple(int(k) for k in self._forwarded.held()))
