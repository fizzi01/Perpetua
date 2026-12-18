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
"""Keyboard wiring: the server's capture rule and the client's worker."""

import asyncio
import threading
import time
from unittest.mock import MagicMock

import pytest

from event import (
    BusEventType,
    KeyEnterEvent,
    KeyEvent,
    KeyLeaveEvent,
    KeySyncEvent,
)
from input.keyboard import _base
from input.keyboard.follower import KeyFollower
from input.keyboard.keys import KeyAction as A
from input.keyboard.keys import KeyTransition as T
from input.keyboard.keys import PhysicalKey as K
from network.protocol.message import MessageBuilder

BUILDER = MessageBuilder()


class FakeStream:
    def __init__(self):
        self.sent = []
        self.callback = None

    def send_nowait(self, event) -> bool:
        self.sent.append(event)
        return True

    def register_receive_callback(self, callback, message_type):
        self.callback = callback


class FakeInjector:
    def __init__(self):
        self.calls = []
        self.changed = threading.Event()

    def inject(self, t, held):
        self.calls.append((t.key, t.action))
        self.changed.set()
        return True


class Listener(_base.ServerKeyboardListener):
    """Raw events are transitions; no OS hook, no OS locks."""

    panics = 0

    def _create_decoder(self):
        return MagicMock(decode=lambda raw: (raw,))

    def _create_hook(self):
        return MagicMock()

    def _create_lock_state(self):
        return None

    async def _hotkey_panic(self):
        type(self).panics += 1


def keys(events):
    return [(e.code, e.action) for e in events if isinstance(e, KeyEvent)]


@pytest.fixture
async def listener():
    Listener.panics = 0
    lst = Listener(MagicMock(), FakeStream(), MagicMock())
    yield lst
    lst.stop()


async def drain():
    for _ in range(5):
        await asyncio.sleep(0)


class TestCaptureRule:
    async def test_without_a_session_the_server_keeps_every_key(self, listener):
        for t in (T(K.KEY_W, A.DOWN), T(K.KEY_W, A.REPEAT), T(K.KEY_W, A.UP)):
            assert listener._handle_raw(t) is True
        await drain()
        assert listener.stream.sent == []

    async def test_in_a_session_the_server_sees_only_releases(self, listener):
        listener.framing.opening()
        assert listener._handle_raw(T(K.KEY_W, A.DOWN)) is False
        assert listener._handle_raw(T(K.KEY_W, A.REPEAT)) is False
        assert listener._handle_raw(T(K.KEY_W, A.UP)) is True

    async def test_lock_keys_reach_both_sides(self, listener):
        listener.framing.opening()
        assert listener._handle_raw(T(K.CAPS_LOCK, A.DOWN)) is True
        await drain()
        assert keys(listener.stream.sent) == [(K.CAPS_LOCK, A.DOWN)]

    async def test_without_filtering_the_server_keeps_every_key(self):
        lst = Listener(MagicMock(), FakeStream(), MagicMock(), filtering=False)
        lst.framing.opening()
        assert lst._handle_raw(T(K.KEY_W, A.DOWN)) is True

    async def test_session_keys_are_forwarded_in_order(self, listener):
        listener.framing.opening()
        for t in (T(K.SHIFT_LEFT, A.DOWN), T(K.KEY_W, A.DOWN), T(K.SHIFT_LEFT, A.UP)):
            listener._handle_raw(t)
        await drain()
        assert keys(listener.stream.sent) == [
            (K.SHIFT_LEFT, A.DOWN),
            (K.KEY_W, A.DOWN),
            (K.SHIFT_LEFT, A.UP),
        ]

    async def test_the_panic_key_works_in_a_session_and_is_not_forwarded(
        self, listener
    ):
        listener.framing.opening()
        for key in (K.CONTROL_LEFT, K.SHIFT_LEFT, K.KEY_Q):
            listener._handle_raw(T(key, A.DOWN))
        assert await asyncio.wait_for(_until(lambda: Listener.panics == 1), 2)
        assert (K.KEY_Q, A.DOWN) not in keys(listener.stream.sent)


async def _until(predicate):
    while not predicate():
        await asyncio.sleep(0.005)
    return True


class TestSync:
    async def test_a_held_key_arms_the_sync(self, listener):
        listener.framing.opening()
        listener._handle_raw(T(K.KEY_W, A.DOWN))
        await drain()
        assert listener._sync_timer is not None
        listener._sync()
        assert listener.stream.sent[-1].to_dict() == KeySyncEvent((K.KEY_W,)).to_dict()
        assert listener._sync_timer is not None

    async def test_the_sync_stops_once_nothing_is_held(self, listener):
        listener.framing.opening()
        listener._handle_raw(T(K.KEY_W, A.DOWN))
        listener._handle_raw(T(K.KEY_W, A.UP))
        await drain()
        sent = len(listener.stream.sent)
        listener._sync()
        assert len(listener.stream.sent) == sent
        assert listener._sync_timer is None


class Controller(_base.ClientKeyboardController):
    def _create_injector(self):
        return FakeInjector()

    def _create_lock_state(self):
        return None


def wait_for(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


class TestFollowerWorker:
    def test_a_silent_session_releases_its_keys_when_the_lease_runs_out(self):
        injector = FakeInjector()
        worker = _base._FollowerWorker(KeyFollower(injector, lease=0.05))
        worker.start()
        try:
            worker.submit(KeyEnterEvent())
            worker.submit(KeyEvent(int(K.KEY_W), int(A.DOWN)))
            assert wait_for(lambda: (K.KEY_W, A.UP) in injector.calls)
        finally:
            worker.shutdown()
            worker.join(1)

    def test_shutdown_releases_every_key(self):
        injector = FakeInjector()
        worker = _base._FollowerWorker(KeyFollower(injector, lease=60))
        worker.start()
        worker.submit(KeyEnterEvent())
        worker.submit(KeyEvent(int(K.KEY_W), int(A.DOWN)))
        worker.shutdown()
        worker.join(1)
        assert injector.calls == [(K.KEY_W, A.DOWN), (K.KEY_W, A.UP)]

    def test_after_leave_nothing_is_injected(self):
        injector = FakeInjector()
        worker = _base._FollowerWorker(KeyFollower(injector, lease=60))
        worker.start()
        for event in (
            KeyEnterEvent(),
            KeyLeaveEvent(),
            KeyEvent(int(K.KEY_W), int(A.DOWN)),
        ):
            worker.submit(event)
        worker.shutdown()
        worker.join(1)
        assert injector.calls == []


class TestController:
    async def test_messages_reach_the_follower(self):
        stream = FakeStream()
        ctl = Controller(MagicMock(), stream)
        try:
            for event in (KeyEnterEvent(), KeyEvent(int(K.KEY_A), int(A.DOWN))):
                await stream.callback(BUILDER.create_keyboard_message(event.to_dict()))
            injector = ctl._follower._injector
            assert await asyncio.to_thread(
                wait_for, lambda: injector.calls == [(K.KEY_A, A.DOWN)]
            )
        finally:
            await ctl.stop()
        assert injector.calls[-1] == (K.KEY_A, A.UP)

    async def test_an_old_server_is_reported_once(self):
        bus = MagicMock()
        bus.dispatch = MagicMock(side_effect=lambda **kw: asyncio.sleep(0))
        stream = FakeStream()
        Controller(bus, stream)
        legacy = BUILDER.create_keyboard_message({"key": "w", "event": "press"})
        await stream.callback(legacy)
        await stream.callback(legacy)
        assert [c.kwargs for c in bus.dispatch.call_args_list] == [
            {"event_type": BusEventType.PEER_OUTDATED, "data": "keyboard"}
        ]

    async def test_an_unknown_op_is_not_an_old_server(self):
        bus = MagicMock()
        stream = FakeStream()
        Controller(bus, stream)
        await stream.callback(BUILDER.create_keyboard_message({"op": "future"}))
        bus.dispatch.assert_not_called()
