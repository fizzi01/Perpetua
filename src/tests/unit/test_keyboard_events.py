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
"""Keyboard stream messages: payload round trip and the event mapper."""

import pytest

from event import (
    EventMapper,
    KeyboardEvent,
    KeyEnterEvent,
    KeyEvent,
    KeyLeaveEvent,
    KeySyncEvent,
)
from network.protocol.message import MessageBuilder, ProtocolMessage

EVENTS = [
    KeyEnterEvent(3, 7),
    KeyEnterEvent(),
    KeyEvent(0x7001A, 1),
    KeySyncEvent((0x7001A, 0x700E1)),
    KeySyncEvent(()),
    KeyLeaveEvent(),
]


@pytest.mark.parametrize("event", EVENTS, ids=lambda e: type(e).__name__)
def test_round_trip_through_the_wire(event):
    msg = MessageBuilder().create_keyboard_message(event.to_dict())
    decoded = EventMapper.get_event(ProtocolMessage.from_bytes(msg.to_bytes()))
    assert type(decoded) is type(event)
    assert decoded.to_dict() == event.to_dict()


@pytest.mark.parametrize(
    "payload",
    [
        {"key": "w", "event": "press"},  # the character protocol
        {"op": "teleport"},
        {"op": "key", "code": "w", "action": 1},
        {"op": "key", "code": 1},
        {"op": "sync", "held": 5},
    ],
)
def test_unknown_or_malformed_payload_is_none(payload):
    assert KeyboardEvent.from_payload(payload) is None
