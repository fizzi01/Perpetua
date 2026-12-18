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
"""Keyboard capture on the server and injection on the client.

Both sides only wire pure components together: decoder, ``PressedKeys``,
``HotkeyMatcher`` and ``KeyForwarder`` on the server, ``KeyFollower`` on the
client. The per-OS modules provide the capture hook and its raw events.
"""

import asyncio
import os
import queue
import signal
import threading
from typing import Any, Optional

from event import (
    ActiveScreenChangedEvent,
    BusEventType,
    EventMapper,
    ForceScreenChangeCommandEvent,
    KeyboardEvent,
    ScreenSwitchCycleRequestEvent,
    ScreenSwitchDirectionalRequestEvent,
)
from event.bus import EventBus
from model.geometry import Edge
from network.protocol.message import MessageType
from network.stream.handler import StreamHandler
from utils.logging import get_logger

from .backend import BACKEND, KeyInjector, LockState
from .decode import CaptureDecoder
from .follower import KeyFollower
from .forwarder import SYNC_PERIOD, KeyForwarder
from .hotkeys import Hotkey, HotkeyMatcher
from .keys import LOCK_KEYS, KeyAction, KeyTransition
from .keys import ModifierGroup as M
from .keys import PhysicalKey as K
from .state import PressedKeys

_LOCK_KEYS = frozenset(LOCK_KEYS.values())


class ServerKeyboardListener:
    """Captures the server keyboard and forwards the active client's session.

    The capture hook runs on its own thread: decoding, the physical key state
    and hotkeys live there, so the panic key works whatever the loop does.
    Forwarding runs on the event loop.
    """

    def __init__(
        self,
        event_bus: EventBus,
        stream_handler: StreamHandler,
        command_stream: StreamHandler,
        filtering: bool = True,
    ):
        self.stream = stream_handler
        self.command_stream = command_stream
        self.event_bus = event_bus
        self._filtering = filtering
        self._logger = get_logger(self.__class__.__name__)
        self._logger.info(
            "keyboard listener backend selected",
            backend=BACKEND.get("keyboard_listener", "unknown"),
        )

        self._forwarder = KeyForwarder(self._send, self._create_lock_state())
        self._hotkeys = HotkeyMatcher(self._build_hotkeys())
        self._pressed = PressedKeys()  # hook thread only
        self._decoder: CaptureDecoder = self._create_decoder()
        self._hook: Optional[Any] = None
        self._sync_timer: Optional[asyncio.TimerHandle] = None
        try:
            self._loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

    @property
    def framing(self) -> KeyForwarder:
        """Opens and closes the session; installed on the keyboard stream."""
        return self._forwarder

    # Platform hooks

    def _create_decoder(self) -> CaptureDecoder:
        raise NotImplementedError

    def _create_hook(self) -> Any:
        raise NotImplementedError

    def _create_lock_state(self) -> Optional[LockState]:
        try:
            return LockState()
        except Exception as e:
            self._logger.warning("Lock state unavailable", error=str(e))
            return None

    # Lifecycle

    LISTENER_JOIN_TIMEOUT = 2.0  # sec

    def start(self) -> bool:
        # A previous start() may have cached a loop that is closed by now.
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            self._logger.warning(
                "No event loop running when starting keyboard listener"
            )

        if not self.is_alive():
            self._pressed.clear()
            self._decoder = self._create_decoder()
            self._hook = self._create_hook()
            self._hook.start()
        self._logger.debug("Started.")
        return True

    def stop(self) -> bool:
        if self._sync_timer is not None:
            self._sync_timer.cancel()
            self._sync_timer = None
        if self._hook is not None and self.is_alive():
            self._hook.stop()
            try:
                self._hook.join(timeout=self.LISTENER_JOIN_TIMEOUT)
            except RuntimeError:
                pass
            if self._hook.is_alive():
                self._logger.warning(
                    "Keyboard hook thread still alive, proceeding without join",
                    timeout=self.LISTENER_JOIN_TIMEOUT,
                )
        self._logger.debug("Stopped.")
        return True

    def is_alive(self) -> bool:
        return self._hook.is_alive() if self._hook is not None else False

    # Hook thread

    def _handle_raw(self, raw: Any) -> bool:
        """Process one raw event; True lets the server's own OS have it.

        During a session the server sees releases and lock keys only: a key
        let down on the client never sticks on the server, and both sides
        toggle their locks together.
        """
        keep = True
        swallowing = self._filtering and self._forwarder.is_open
        for t in self._decoder.decode(raw):
            if swallowing and t.action is not KeyAction.UP and t.key not in _LOCK_KEYS:
                keep = False
            effective = self._pressed.apply(t)
            if effective is None:
                continue
            consumed = self._hotkeys.feed(effective, self._pressed)
            self._post(effective, consumed)
        return keep

    def _post(self, t: KeyTransition, consumed: bool) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._forward, t, consumed)
        except RuntimeError:
            pass  # loop closing

    # Event loop

    def _forward(self, t: KeyTransition, consumed: bool) -> None:
        self._forwarder.on_transition(t, consumed)
        if self._forwarder.holding and self._sync_timer is None and self._loop:
            self._sync_timer = self._loop.call_later(SYNC_PERIOD, self._sync)

    def _sync(self) -> None:
        self._sync_timer = None
        snapshot = self._forwarder.snapshot()
        if snapshot is None or self._loop is None:
            return
        self._send(snapshot)
        self._sync_timer = self._loop.call_later(SYNC_PERIOD, self._sync)

    def _send(self, event: KeyboardEvent) -> None:
        if not self.stream.send_nowait(event):
            self._logger.warning("Keyboard queue full, message dropped", op=event.OP)

    # Hotkeys

    def _build_hotkeys(self) -> list[Hotkey]:
        """Ctrl+Shift+P+<action>, avoiding Option/Alt issues on macOS."""

        def run(coro_fn, *args):
            return lambda: self._schedule_async(coro_fn(*args))

        cs = {M.CTRL, M.SHIFT}
        return [
            Hotkey.of(cs, {K.KEY_Q}, run(self._hotkey_panic)),
            Hotkey.of(cs, {K.KEY_P, K.ARROW_LEFT}, run(self._hotkey_switch_direction, Edge.LEFT)),
            Hotkey.of(cs, {K.KEY_P, K.ARROW_RIGHT}, run(self._hotkey_switch_direction, Edge.RIGHT)),
            Hotkey.of(cs, {K.KEY_P, K.ARROW_UP}, run(self._hotkey_switch_direction, Edge.TOP)),
            Hotkey.of(cs, {K.KEY_P, K.ARROW_DOWN}, run(self._hotkey_switch_direction, Edge.BOTTOM)),
            # Cycle through every active client regardless of layout, for
            # clients the directional hotkeys can't reach.
            Hotkey.of(cs, {K.KEY_P, K.TAB, K.DIGIT_1}, run(self._hotkey_cycle_client, 1)),
            Hotkey.of(cs, {K.KEY_P, K.TAB, K.DIGIT_2}, run(self._hotkey_cycle_client, -1)),
            Hotkey.of(cs, {K.KEY_P, K.ESCAPE}, run(self._hotkey_switch_to_server)),
        ]  # fmt: skip

    def _schedule_async(self, coro) -> None:
        """Run ``coro`` on the event loop from the hook thread."""
        loop = self._loop
        if loop is None or loop.is_closed():
            coro.close()
            self._logger.warning("Event loop not running, hotkey ignored")
            return
        asyncio.run_coroutine_threadsafe(coro, loop)

    async def _hotkey_switch_direction(self, edge: Edge) -> None:
        """Spatial client switch. The mouse listener resolves the target."""
        try:
            await self.event_bus.dispatch(
                event_type=BusEventType.SCREEN_SWITCH_DIRECTIONAL_REQUEST,
                data=ScreenSwitchDirectionalRequestEvent(edge=edge),
            )
        except Exception as e:
            self._logger.error("Error dispatching directional hotkey", error=str(e))

    async def _hotkey_cycle_client(self, direction: int) -> None:
        """Cycle the active client forward (1) or back (-1)."""
        try:
            self._logger.debug("Hotkey cycle client", direction=direction)
            await self.event_bus.dispatch(
                event_type=BusEventType.SCREEN_SWITCH_CYCLE_REQUEST,
                data=ScreenSwitchCycleRequestEvent(direction=direction),
            )
        except Exception as e:
            self._logger.error("Error dispatching cycle hotkey", error=str(e))

    async def _hotkey_switch_to_server(self) -> None:
        """Release any active client and return focus to the server."""
        if not self._forwarder.is_open:
            self._logger.debug("Hotkey switch-to-server ignored: already on server.")
            return
        try:
            await self.event_bus.dispatch(
                event_type=BusEventType.SCREEN_CHANGE_GUARD,
                data=ActiveScreenChangedEvent(active_screen=None),
            )
            await self.command_stream.send(ForceScreenChangeCommandEvent())
        except Exception as e:
            self._logger.error("Error during hotkey switch-to-server", error=str(e))

    async def _hotkey_panic(self) -> None:
        """Panic button: SIGTERM, then SIGKILL if still alive after a second."""
        self._logger.warning("Panic hotkey triggered: sending SIGTERM to self.")
        os.kill(os.getpid(), signal.SIGTERM)

        async def _fallback_kill() -> None:
            await asyncio.sleep(1)
            if self.is_alive():
                self._logger.warning(
                    "Process still alive after SIGTERM, sending SIGKILL."
                )
                os.kill(os.getpid(), signal.SIGKILL)

        asyncio.ensure_future(_fallback_kill())


class _FollowerWorker(threading.Thread):
    """Owns the follower: applies events in order and enforces its lease.

    OS injection calls may block, so they stay off the event loop.
    """

    _STOP = object()

    def __init__(self, follower: KeyFollower):
        super().__init__(name="KeyFollower", daemon=True)
        self._follower = follower
        self._queue: queue.SimpleQueue = queue.SimpleQueue()

    def submit(self, event: KeyboardEvent) -> None:
        self._queue.put(event)

    def shutdown(self) -> None:
        self._queue.put(self._STOP)

    def run(self) -> None:
        follower = self._follower
        while True:
            remaining = follower.lease_remaining()
            try:
                item = self._queue.get(
                    timeout=None if remaining is None else max(remaining, 0.0)
                )
            except queue.Empty:
                follower.expire_lease()
                continue
            if item is self._STOP:
                follower.release_all()
                return
            follower.handle(item)


class ClientKeyboardController:
    """Applies the server's keyboard session on the client."""

    STOP_TIMEOUT = 1.0  # sec

    def __init__(self, event_bus: EventBus, stream_handler: StreamHandler):
        self.stream = stream_handler
        self.event_bus = event_bus
        self._logger = get_logger(self.__class__.__name__)
        self._logger.info(
            "keyboard controller backend selected",
            backend=BACKEND.get("keyboard_controller", "unknown"),
        )
        self._follower = KeyFollower(self._create_injector(), self._create_lock_state())
        self._worker: Optional[_FollowerWorker] = None
        self._outdated_reported = False

        self.stream.register_receive_callback(
            self._on_message, message_type=MessageType.KEYBOARD
        )

    def _create_injector(self) -> KeyInjector:
        return KeyInjector()

    def _create_lock_state(self) -> Optional[LockState]:
        try:
            return LockState()
        except Exception as e:
            self._logger.warning("Lock state unavailable", error=str(e))
            return None

    async def start(self):
        if not self.is_alive():
            self._worker = _FollowerWorker(self._follower)
            self._worker.start()
            self._logger.debug("Worker started.")

    async def stop(self):
        worker, self._worker = self._worker, None
        if worker is None:
            return
        worker.shutdown()  # releases every key on its way out
        await asyncio.to_thread(worker.join, self.STOP_TIMEOUT)
        self._logger.debug("Worker stopped.")

    def is_alive(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    async def _on_message(self, message) -> None:
        event = EventMapper.get_event(message)
        if event is None:
            await self._on_unknown(message)
            return
        if not self.is_alive():
            await self.start()
        if self._worker is not None:
            self._worker.submit(event)

    async def _on_unknown(self, message) -> None:
        payload = getattr(message, "payload", None) or {}
        if "op" in payload or self._outdated_reported:
            self._logger.debug("Unknown keyboard message ignored", op=payload.get("op"))
            return
        # Character-based keyboard messages: the server predates physical keys.
        self._outdated_reported = True
        self._logger.error("The server uses an older keyboard protocol: update it")
        await self.event_bus.dispatch(
            event_type=BusEventType.PEER_OUTDATED, data="keyboard"
        )
