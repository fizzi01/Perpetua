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
"""Keyboard capture (server) -> injection (client) across the bridge."""

import pytest

from input.keyboard.keys import KeyAction, KeyTransition
from input.keyboard.keys import PhysicalKey as K

from tests.integration.harness import build_bridge


def _down(key):
    return KeyTransition(key, KeyAction.DOWN)


def _up(key):
    return KeyTransition(key, KeyAction.UP)


def _injected(injector):
    return [call.args[0] for call in injector.inject.call_args_list]


async def _open_session(h):
    # The server stream frames the session on focus changes.
    await h._s_kbd.send(h.server.kbd_listener.framing.opening())
    await h.settle()


@pytest.mark.anyio
async def test_server_keypress_injected_on_client():
    """A physical press and release on the server are injected on the client."""
    h = await build_bridge()
    try:
        await _open_session(h)
        kbd = h.client.kbd_mock

        h.server.kbd_listener._handle_raw(_down(K.KEY_W))
        h.server.kbd_listener._handle_raw(_up(K.KEY_W))
        assert await h.wait_until(lambda: len(_injected(kbd)) >= 2)
        assert _injected(kbd) == [_down(K.KEY_W), _up(K.KEY_W)]
    finally:
        await h.stop()


@pytest.mark.anyio
async def test_keyboard_not_forwarded_without_a_session():
    """With no session open, keystrokes never cross the bridge."""
    h = await build_bridge()
    try:
        kbd = h.client.kbd_mock
        h.server.kbd_listener._handle_raw(_down(K.KEY_A))
        h.server.kbd_listener._handle_raw(_up(K.KEY_A))
        await h.settle(30)
        assert not kbd.inject.called
    finally:
        await h.stop()


@pytest.mark.anyio
async def test_focus_leaving_releases_a_held_key():
    """A key held when focus leaves the client is released there."""
    h = await build_bridge()
    try:
        await _open_session(h)
        kbd = h.client.kbd_mock

        h.server.kbd_listener._handle_raw(_down(K.KEY_W))
        assert await h.wait_until(lambda: _down(K.KEY_W) in _injected(kbd))

        await h._s_kbd.send(h.server.kbd_listener.framing.closing())
        assert await h.wait_until(lambda: _up(K.KEY_W) in _injected(kbd))
    finally:
        await h.stop()
