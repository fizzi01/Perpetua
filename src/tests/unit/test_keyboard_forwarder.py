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
"""KeyForwarder: the server's authority on what reaches the client."""

from event import KeyEnterEvent, KeyEvent, KeyLeaveEvent
from input.keyboard.forwarder import KeyForwarder
from input.keyboard.keys import KeyAction as A
from input.keyboard.keys import KeyTransition as T
from input.keyboard.keys import Locks
from input.keyboard.keys import PhysicalKey as K


class FakeLocks:
    def __init__(self, value, supported=Locks.CAPS | Locks.NUM | Locks.SCROLL):
        self.value = value
        self.supported = supported

    def read(self):
        return self.value


def _forwarder(locks=None):
    sent = []
    return KeyForwarder(sent.append, locks), sent


def _keys(sent):
    return [(K(e.code), A(e.action)) for e in sent if isinstance(e, KeyEvent)]


def test_nothing_is_sent_before_opening():
    f, sent = _forwarder()
    f.on_transition(T(K.KEY_W, A.DOWN))
    assert sent == []
    assert f.snapshot() is None


def test_opening_carries_the_locks_and_which_are_known():
    f, _ = _forwarder(FakeLocks(Locks.CAPS, supported=Locks.CAPS))
    enter = f.opening()
    assert isinstance(enter, KeyEnterEvent)
    assert (enter.locks, enter.known) == (int(Locks.CAPS), int(Locks.CAPS))


def test_unreadable_locks_are_unknown():
    for locks in (None, FakeLocks(None)):
        enter = _forwarder(locks)[0].opening()
        assert (enter.locks, enter.known) == (0, 0)


def test_session_keys_are_forwarded():
    f, sent = _forwarder()
    f.opening()
    f.on_transition(T(K.KEY_W, A.DOWN))
    f.on_transition(T(K.KEY_W, A.REPEAT))
    f.on_transition(T(K.KEY_W, A.UP))
    assert _keys(sent) == [(K.KEY_W, A.DOWN), (K.KEY_W, A.REPEAT), (K.KEY_W, A.UP)]


def test_key_held_before_entering_never_reaches_the_client():
    f, sent = _forwarder()
    f.opening()  # W was already down on the server
    f.on_transition(T(K.KEY_W, A.REPEAT))
    f.on_transition(T(K.KEY_W, A.UP))
    assert sent == []


def test_consumed_down_and_its_up_are_not_forwarded():
    f, sent = _forwarder()
    f.opening()
    f.on_transition(T(K.ESCAPE, A.DOWN), consumed=True)
    f.on_transition(T(K.ESCAPE, A.UP))
    assert sent == []


def test_closing_once_per_session():
    f, _ = _forwarder()
    assert f.closing() is None
    f.opening()
    assert isinstance(f.closing(), KeyLeaveEvent)
    assert f.closing() is None
    assert not f.is_open


def test_closing_forgets_forwarded_keys():
    f, sent = _forwarder()
    f.opening()
    f.on_transition(T(K.KEY_W, A.DOWN))
    f.closing()
    f.opening()
    f.on_transition(T(K.KEY_W, A.UP))
    assert _keys(sent) == [(K.KEY_W, A.DOWN)]


def test_snapshot_lists_exactly_the_forwarded_keys():
    f, _ = _forwarder()
    f.opening()
    assert f.snapshot() is None
    f.on_transition(T(K.SHIFT_LEFT, A.DOWN))
    f.on_transition(T(K.KEY_W, A.DOWN))
    f.on_transition(T(K.KEY_W, A.UP))
    assert f.holding
    assert f.snapshot().held == (int(K.SHIFT_LEFT),)
