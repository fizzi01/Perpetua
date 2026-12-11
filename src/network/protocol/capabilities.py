"""
Structured message format for improved data handling and ordering.
"""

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
"""Handshake capabilities: what a client tells the server it can do.

Flags are booleans; versioned features carry the protocol version the client
speaks. A peer that omits a key speaks the oldest version of that feature.
"""

CURSOR_FEEDBACK = "cursor_feedback"

# Physical keys, in-band focus and sync. Version 1 sent layout characters.
KEYBOARD = "keyboard"
KEYBOARD_VERSION = 2


def keyboard_version(capabilities: dict) -> int:
    """The keyboard protocol version a peer speaks."""
    value = capabilities.get(KEYBOARD, 1)
    return value if isinstance(value, int) and not isinstance(value, bool) else 1
