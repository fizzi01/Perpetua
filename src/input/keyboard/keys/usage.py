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
"""Physical key identity: what travels on the wire, independent of OS and layout."""

from dataclasses import dataclass
from enum import Enum, IntEnum, IntFlag

_KEYBOARD_PAGE = 0x07 << 16
_CONSUMER_PAGE = 0x0C << 16


class PhysicalKey(IntEnum):
    """A key position as a HID usage (``page << 16 | id``).

    Names follow the W3C ``KeyboardEvent.code`` values. The page leaves room
    for more usage pages without changing the wire format.
    """

    KEY_A = _KEYBOARD_PAGE | 0x04
    KEY_B = _KEYBOARD_PAGE | 0x05
    KEY_C = _KEYBOARD_PAGE | 0x06
    KEY_D = _KEYBOARD_PAGE | 0x07
    KEY_E = _KEYBOARD_PAGE | 0x08
    KEY_F = _KEYBOARD_PAGE | 0x09
    KEY_G = _KEYBOARD_PAGE | 0x0A
    KEY_H = _KEYBOARD_PAGE | 0x0B
    KEY_I = _KEYBOARD_PAGE | 0x0C
    KEY_J = _KEYBOARD_PAGE | 0x0D
    KEY_K = _KEYBOARD_PAGE | 0x0E
    KEY_L = _KEYBOARD_PAGE | 0x0F
    KEY_M = _KEYBOARD_PAGE | 0x10
    KEY_N = _KEYBOARD_PAGE | 0x11
    KEY_O = _KEYBOARD_PAGE | 0x12
    KEY_P = _KEYBOARD_PAGE | 0x13
    KEY_Q = _KEYBOARD_PAGE | 0x14
    KEY_R = _KEYBOARD_PAGE | 0x15
    KEY_S = _KEYBOARD_PAGE | 0x16
    KEY_T = _KEYBOARD_PAGE | 0x17
    KEY_U = _KEYBOARD_PAGE | 0x18
    KEY_V = _KEYBOARD_PAGE | 0x19
    KEY_W = _KEYBOARD_PAGE | 0x1A
    KEY_X = _KEYBOARD_PAGE | 0x1B
    KEY_Y = _KEYBOARD_PAGE | 0x1C
    KEY_Z = _KEYBOARD_PAGE | 0x1D
    DIGIT_1 = _KEYBOARD_PAGE | 0x1E
    DIGIT_2 = _KEYBOARD_PAGE | 0x1F
    DIGIT_3 = _KEYBOARD_PAGE | 0x20
    DIGIT_4 = _KEYBOARD_PAGE | 0x21
    DIGIT_5 = _KEYBOARD_PAGE | 0x22
    DIGIT_6 = _KEYBOARD_PAGE | 0x23
    DIGIT_7 = _KEYBOARD_PAGE | 0x24
    DIGIT_8 = _KEYBOARD_PAGE | 0x25
    DIGIT_9 = _KEYBOARD_PAGE | 0x26
    DIGIT_0 = _KEYBOARD_PAGE | 0x27
    ENTER = _KEYBOARD_PAGE | 0x28
    ESCAPE = _KEYBOARD_PAGE | 0x29
    BACKSPACE = _KEYBOARD_PAGE | 0x2A
    TAB = _KEYBOARD_PAGE | 0x2B
    SPACE = _KEYBOARD_PAGE | 0x2C
    MINUS = _KEYBOARD_PAGE | 0x2D
    EQUAL = _KEYBOARD_PAGE | 0x2E
    BRACKET_LEFT = _KEYBOARD_PAGE | 0x2F
    BRACKET_RIGHT = _KEYBOARD_PAGE | 0x30
    BACKSLASH = _KEYBOARD_PAGE | 0x31
    SEMICOLON = _KEYBOARD_PAGE | 0x33
    QUOTE = _KEYBOARD_PAGE | 0x34
    BACKQUOTE = _KEYBOARD_PAGE | 0x35
    COMMA = _KEYBOARD_PAGE | 0x36
    PERIOD = _KEYBOARD_PAGE | 0x37
    SLASH = _KEYBOARD_PAGE | 0x38
    CAPS_LOCK = _KEYBOARD_PAGE | 0x39
    F1 = _KEYBOARD_PAGE | 0x3A
    F2 = _KEYBOARD_PAGE | 0x3B
    F3 = _KEYBOARD_PAGE | 0x3C
    F4 = _KEYBOARD_PAGE | 0x3D
    F5 = _KEYBOARD_PAGE | 0x3E
    F6 = _KEYBOARD_PAGE | 0x3F
    F7 = _KEYBOARD_PAGE | 0x40
    F8 = _KEYBOARD_PAGE | 0x41
    F9 = _KEYBOARD_PAGE | 0x42
    F10 = _KEYBOARD_PAGE | 0x43
    F11 = _KEYBOARD_PAGE | 0x44
    F12 = _KEYBOARD_PAGE | 0x45
    PRINT_SCREEN = _KEYBOARD_PAGE | 0x46
    SCROLL_LOCK = _KEYBOARD_PAGE | 0x47
    PAUSE = _KEYBOARD_PAGE | 0x48
    INSERT = _KEYBOARD_PAGE | 0x49
    HOME = _KEYBOARD_PAGE | 0x4A
    PAGE_UP = _KEYBOARD_PAGE | 0x4B
    DELETE = _KEYBOARD_PAGE | 0x4C
    END = _KEYBOARD_PAGE | 0x4D
    PAGE_DOWN = _KEYBOARD_PAGE | 0x4E
    ARROW_RIGHT = _KEYBOARD_PAGE | 0x4F
    ARROW_LEFT = _KEYBOARD_PAGE | 0x50
    ARROW_DOWN = _KEYBOARD_PAGE | 0x51
    ARROW_UP = _KEYBOARD_PAGE | 0x52
    NUM_LOCK = _KEYBOARD_PAGE | 0x53
    NUMPAD_DIVIDE = _KEYBOARD_PAGE | 0x54
    NUMPAD_MULTIPLY = _KEYBOARD_PAGE | 0x55
    NUMPAD_SUBTRACT = _KEYBOARD_PAGE | 0x56
    NUMPAD_ADD = _KEYBOARD_PAGE | 0x57
    NUMPAD_ENTER = _KEYBOARD_PAGE | 0x58
    NUMPAD_1 = _KEYBOARD_PAGE | 0x59
    NUMPAD_2 = _KEYBOARD_PAGE | 0x5A
    NUMPAD_3 = _KEYBOARD_PAGE | 0x5B
    NUMPAD_4 = _KEYBOARD_PAGE | 0x5C
    NUMPAD_5 = _KEYBOARD_PAGE | 0x5D
    NUMPAD_6 = _KEYBOARD_PAGE | 0x5E
    NUMPAD_7 = _KEYBOARD_PAGE | 0x5F
    NUMPAD_8 = _KEYBOARD_PAGE | 0x60
    NUMPAD_9 = _KEYBOARD_PAGE | 0x61
    NUMPAD_0 = _KEYBOARD_PAGE | 0x62
    NUMPAD_DECIMAL = _KEYBOARD_PAGE | 0x63
    INTL_BACKSLASH = _KEYBOARD_PAGE | 0x64
    CONTEXT_MENU = _KEYBOARD_PAGE | 0x65
    NUMPAD_EQUAL = _KEYBOARD_PAGE | 0x67
    F13 = _KEYBOARD_PAGE | 0x68
    F14 = _KEYBOARD_PAGE | 0x69
    F15 = _KEYBOARD_PAGE | 0x6A
    F16 = _KEYBOARD_PAGE | 0x6B
    F17 = _KEYBOARD_PAGE | 0x6C
    F18 = _KEYBOARD_PAGE | 0x6D
    F19 = _KEYBOARD_PAGE | 0x6E
    F20 = _KEYBOARD_PAGE | 0x6F
    F21 = _KEYBOARD_PAGE | 0x70
    F22 = _KEYBOARD_PAGE | 0x71
    F23 = _KEYBOARD_PAGE | 0x72
    F24 = _KEYBOARD_PAGE | 0x73
    AUDIO_VOLUME_MUTE = _KEYBOARD_PAGE | 0x7F
    AUDIO_VOLUME_UP = _KEYBOARD_PAGE | 0x80
    AUDIO_VOLUME_DOWN = _KEYBOARD_PAGE | 0x81
    NUMPAD_COMMA = _KEYBOARD_PAGE | 0x85
    INTL_RO = _KEYBOARD_PAGE | 0x87
    KANA_MODE = _KEYBOARD_PAGE | 0x88
    INTL_YEN = _KEYBOARD_PAGE | 0x89
    CONVERT = _KEYBOARD_PAGE | 0x8A
    NON_CONVERT = _KEYBOARD_PAGE | 0x8B
    LANG1 = _KEYBOARD_PAGE | 0x90
    LANG2 = _KEYBOARD_PAGE | 0x91
    CONTROL_LEFT = _KEYBOARD_PAGE | 0xE0
    SHIFT_LEFT = _KEYBOARD_PAGE | 0xE1
    ALT_LEFT = _KEYBOARD_PAGE | 0xE2
    META_LEFT = _KEYBOARD_PAGE | 0xE3
    CONTROL_RIGHT = _KEYBOARD_PAGE | 0xE4
    SHIFT_RIGHT = _KEYBOARD_PAGE | 0xE5
    ALT_RIGHT = _KEYBOARD_PAGE | 0xE6
    META_RIGHT = _KEYBOARD_PAGE | 0xE7

    BRIGHTNESS_UP = _CONSUMER_PAGE | 0x6F
    BRIGHTNESS_DOWN = _CONSUMER_PAGE | 0x70
    MEDIA_TRACK_NEXT = _CONSUMER_PAGE | 0xB5
    MEDIA_TRACK_PREVIOUS = _CONSUMER_PAGE | 0xB6
    MEDIA_STOP = _CONSUMER_PAGE | 0xB7
    MEDIA_PLAY_PAUSE = _CONSUMER_PAGE | 0xCD


class KeyAction(IntEnum):
    """Same values as evdev key events."""

    UP = 0
    DOWN = 1
    REPEAT = 2


@dataclass(frozen=True, slots=True)
class KeyTransition:
    key: PhysicalKey
    action: KeyAction


class ModifierGroup(Enum):
    """A modifier regardless of side: a hotkey on Ctrl accepts either Ctrl."""

    CTRL = frozenset({PhysicalKey.CONTROL_LEFT, PhysicalKey.CONTROL_RIGHT})
    SHIFT = frozenset({PhysicalKey.SHIFT_LEFT, PhysicalKey.SHIFT_RIGHT})
    ALT = frozenset({PhysicalKey.ALT_LEFT, PhysicalKey.ALT_RIGHT})
    META = frozenset({PhysicalKey.META_LEFT, PhysicalKey.META_RIGHT})


class Locks(IntFlag):
    """Lock state as sent in ``enter``."""

    NONE = 0
    CAPS = 1
    NUM = 2
    SCROLL = 4


LOCK_KEYS: dict[Locks, PhysicalKey] = {
    Locks.CAPS: PhysicalKey.CAPS_LOCK,
    Locks.NUM: PhysicalKey.NUM_LOCK,
    Locks.SCROLL: PhysicalKey.SCROLL_LOCK,
}
