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
"""KeyFollower: the client's keyboard session state machine."""

import pytest

from event import KeyEnterEvent, KeyEvent, KeyLeaveEvent, KeySyncEvent
from input.keyboard.follower import KeyFollower
from input.keyboard.keys import KeyAction as A
from input.keyboard.keys import Locks
from input.keyboard.keys import PhysicalKey as K


class FakeInjector:
    """Records what reaches the OS, with the held set seen at that moment."""

    def __init__(self, fail=()):
        self.calls: list[tuple[K, A]] = []
        self.held_seen: list[tuple[K, ...]] = []
        self._fail = set(fail)

    def inject(self, t, held):
        if t.key in self._fail:
            return False
        self.calls.append((t.key, t.action))
        self.held_seen.append(held.held())
        return True


class FakeLocks:
    def __init__(self, value, supported=Locks.CAPS | Locks.NUM | Locks.SCROLL):
        self.value = value
        self.supported = supported

    def read(self):
        return self.value


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def key(k, a):
    return KeyEvent(int(k), int(a))


def _follower(**kw):
    inj = FakeInjector(kw.pop("fail", ()))
    clock = Clock()
    f = KeyFollower(inj, clock=clock, lease=1.0, **kw)
    return f, inj, clock


def test_release_hits_the_key_the_press_did_across_shift():
    """The stuck WASD bug: W, Shift, release W must release W."""
    f, inj, _ = _follower()
    f.handle(KeyEnterEvent())
    f.handle(key(K.KEY_W, A.DOWN))
    f.handle(key(K.SHIFT_LEFT, A.DOWN))
    f.handle(key(K.KEY_W, A.UP))
    f.handle(key(K.SHIFT_LEFT, A.UP))
    assert inj.calls == [
        (K.KEY_W, A.DOWN),
        (K.SHIFT_LEFT, A.DOWN),
        (K.KEY_W, A.UP),
        (K.SHIFT_LEFT, A.UP),
    ]
    assert f.held == ()


def test_injector_sees_held_set_including_the_transition():
    f, inj, _ = _follower()
    f.handle(KeyEnterEvent())
    f.handle(key(K.SHIFT_LEFT, A.DOWN))
    f.handle(key(K.SHIFT_LEFT, A.UP))
    assert inj.held_seen == [(K.SHIFT_LEFT,), ()]


def test_keys_before_enter_are_dropped():
    f, inj, _ = _follower()
    f.handle(key(K.KEY_W, A.DOWN))
    f.handle(KeySyncEvent(()))
    assert inj.calls == []


def test_keys_after_leave_are_dropped():
    """A key in flight behind the leave must not be injected."""
    f, inj, _ = _follower()
    f.handle(KeyEnterEvent())
    f.handle(key(K.KEY_W, A.DOWN))
    f.handle(KeyLeaveEvent())
    f.handle(key(K.KEY_A, A.DOWN))
    assert inj.calls == [(K.KEY_W, A.DOWN), (K.KEY_W, A.UP)]
    assert not f.is_open


def test_enter_releases_leftovers():
    f, inj, _ = _follower()
    f.handle(KeyEnterEvent())
    f.handle(key(K.KEY_W, A.DOWN))
    f.handle(KeyEnterEvent())
    assert inj.calls[-1] == (K.KEY_W, A.UP)
    assert f.is_open


def test_sync_releases_what_the_server_no_longer_holds_and_never_presses():
    f, inj, _ = _follower()
    f.handle(KeyEnterEvent())
    f.handle(key(K.KEY_W, A.DOWN))
    f.handle(key(K.SHIFT_LEFT, A.DOWN))
    f.handle(KeySyncEvent((int(K.SHIFT_LEFT), int(K.KEY_D))))
    assert inj.calls[-1] == (K.KEY_W, A.UP)
    assert f.held == (K.SHIFT_LEFT,)


def test_lease_expires_without_word_from_the_server():
    f, inj, clock = _follower()
    f.handle(KeyEnterEvent())
    assert f.lease_remaining() is None
    f.handle(key(K.KEY_W, A.DOWN))
    clock.now += 0.6
    assert f.lease_remaining() == pytest.approx(0.4)
    f.handle(KeySyncEvent((int(K.KEY_W),)))  # renews
    clock.now += 0.9
    assert f.lease_remaining() > 0
    clock.now += 0.2
    assert f.lease_remaining() <= 0
    f.expire_lease()
    assert inj.calls[-1] == (K.KEY_W, A.UP)
    assert f.is_open, "the session stays open: later keys still work"


def test_release_all_in_reverse_order():
    f, inj, _ = _follower()
    f.handle(KeyEnterEvent())
    for k in (K.SHIFT_LEFT, K.KEY_W, K.KEY_A):
        f.handle(key(k, A.DOWN))
    f.release_all()
    assert inj.calls[-3:] == [(K.KEY_A, A.UP), (K.KEY_W, A.UP), (K.SHIFT_LEFT, A.UP)]


def test_failed_press_is_not_released_later():
    f, inj, _ = _follower(fail={K.KEY_W})
    f.handle(KeyEnterEvent())
    f.handle(key(K.KEY_W, A.DOWN))
    assert f.held == ()
    f.release_all()
    assert inj.calls == []


def test_unknown_code_and_action_are_ignored():
    f, inj, _ = _follower()
    f.handle(KeyEnterEvent())
    f.handle(KeyEvent(0x7FFFFF, 1))
    f.handle(KeyEvent(int(K.KEY_W), 9))
    assert inj.calls == []


def test_enter_aligns_locks_by_tapping_lock_keys():
    f, inj, _ = _follower(locks=FakeLocks(Locks.NUM))
    f.handle(KeyEnterEvent(int(Locks.CAPS | Locks.NUM), int(Locks.CAPS | Locks.NUM)))
    assert inj.calls == [(K.CAPS_LOCK, A.DOWN), (K.CAPS_LOCK, A.UP)]
    assert f.held == ()


def test_locks_unknown_to_the_server_are_left_alone():
    """A macOS server has no NumLock: a Windows client keeps its own."""
    f, inj, _ = _follower(locks=FakeLocks(Locks.NUM))
    f.handle(KeyEnterEvent(int(Locks.NONE), int(Locks.CAPS)))
    assert inj.calls == []


def test_locks_unknown_to_the_client_are_left_alone():
    f, inj, _ = _follower(locks=FakeLocks(Locks.NONE, supported=Locks.CAPS))
    f.handle(KeyEnterEvent(int(Locks.NUM), int(Locks.CAPS | Locks.NUM)))
    assert inj.calls == []


def test_unreadable_lock_state_skips_alignment():
    f, inj, _ = _follower(locks=FakeLocks(None))
    f.handle(KeyEnterEvent(int(Locks.CAPS), int(Locks.CAPS)))
    f2, inj2, _ = _follower()
    f2.handle(KeyEnterEvent(int(Locks.CAPS), int(Locks.CAPS)))
    assert inj.calls == [] and inj2.calls == []
