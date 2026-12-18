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
"""The one table from physical keys to native key codes.

Columns:
    mac   ``kVK_*`` from HIToolbox ``Events.h`` (ANSI positions).
    win   scan code set 1 as the low-level hook reports it: ``0xE0xx`` for
          extended keys. NumLock is the extended ``0x45`` and Pause the plain
          one, which is how Windows itself tells them apart.
    evdev ``KEY_*`` from ``input-event-codes.h``; X11 keycodes are evdev + 8.

A key with no code on a platform is ``None`` there: it can be neither
captured nor injected on that platform.
"""

from dataclasses import dataclass
from typing import Optional

from .usage import PhysicalKey as K

# Media keys reach macOS as NSSystemDefined events carrying an NX_KEYTYPE,
# not a keycode. Tagging them keeps them in the same column without clashes.
MAC_SYSTEM_DEFINED = 0x1000


@dataclass(frozen=True, slots=True)
class KeyRow:
    key: K
    mac: Optional[int]
    win: Optional[int]
    evdev: Optional[int]


KEY_TABLE: tuple[KeyRow, ...] = (
    # Letters
    KeyRow(K.KEY_A, 0x00, 0x1E, 30),
    KeyRow(K.KEY_B, 0x0B, 0x30, 48),
    KeyRow(K.KEY_C, 0x08, 0x2E, 46),
    KeyRow(K.KEY_D, 0x02, 0x20, 32),
    KeyRow(K.KEY_E, 0x0E, 0x12, 18),
    KeyRow(K.KEY_F, 0x03, 0x21, 33),
    KeyRow(K.KEY_G, 0x05, 0x22, 34),
    KeyRow(K.KEY_H, 0x04, 0x23, 35),
    KeyRow(K.KEY_I, 0x22, 0x17, 23),
    KeyRow(K.KEY_J, 0x26, 0x24, 36),
    KeyRow(K.KEY_K, 0x28, 0x25, 37),
    KeyRow(K.KEY_L, 0x25, 0x26, 38),
    KeyRow(K.KEY_M, 0x2E, 0x32, 50),
    KeyRow(K.KEY_N, 0x2D, 0x31, 49),
    KeyRow(K.KEY_O, 0x1F, 0x18, 24),
    KeyRow(K.KEY_P, 0x23, 0x19, 25),
    KeyRow(K.KEY_Q, 0x0C, 0x10, 16),
    KeyRow(K.KEY_R, 0x0F, 0x13, 19),
    KeyRow(K.KEY_S, 0x01, 0x1F, 31),
    KeyRow(K.KEY_T, 0x11, 0x14, 20),
    KeyRow(K.KEY_U, 0x20, 0x16, 22),
    KeyRow(K.KEY_V, 0x09, 0x2F, 47),
    KeyRow(K.KEY_W, 0x0D, 0x11, 17),
    KeyRow(K.KEY_X, 0x07, 0x2D, 45),
    KeyRow(K.KEY_Y, 0x10, 0x15, 21),
    KeyRow(K.KEY_Z, 0x06, 0x2C, 44),
    # Digit row
    KeyRow(K.DIGIT_1, 0x12, 0x02, 2),
    KeyRow(K.DIGIT_2, 0x13, 0x03, 3),
    KeyRow(K.DIGIT_3, 0x14, 0x04, 4),
    KeyRow(K.DIGIT_4, 0x15, 0x05, 5),
    KeyRow(K.DIGIT_5, 0x17, 0x06, 6),
    KeyRow(K.DIGIT_6, 0x16, 0x07, 7),
    KeyRow(K.DIGIT_7, 0x1A, 0x08, 8),
    KeyRow(K.DIGIT_8, 0x1C, 0x09, 9),
    KeyRow(K.DIGIT_9, 0x19, 0x0A, 10),
    KeyRow(K.DIGIT_0, 0x1D, 0x0B, 11),
    # Editing and punctuation
    KeyRow(K.ENTER, 0x24, 0x1C, 28),
    KeyRow(K.ESCAPE, 0x35, 0x01, 1),
    KeyRow(K.BACKSPACE, 0x33, 0x0E, 14),
    KeyRow(K.TAB, 0x30, 0x0F, 15),
    KeyRow(K.SPACE, 0x31, 0x39, 57),
    KeyRow(K.MINUS, 0x1B, 0x0C, 12),
    KeyRow(K.EQUAL, 0x18, 0x0D, 13),
    KeyRow(K.BRACKET_LEFT, 0x21, 0x1A, 26),
    KeyRow(K.BRACKET_RIGHT, 0x1E, 0x1B, 27),
    KeyRow(K.BACKSLASH, 0x2A, 0x2B, 43),
    KeyRow(K.SEMICOLON, 0x29, 0x27, 39),
    KeyRow(K.QUOTE, 0x27, 0x28, 40),
    KeyRow(K.BACKQUOTE, 0x32, 0x29, 41),
    KeyRow(K.COMMA, 0x2B, 0x33, 51),
    KeyRow(K.PERIOD, 0x2F, 0x34, 52),
    KeyRow(K.SLASH, 0x2C, 0x35, 53),
    KeyRow(K.INTL_BACKSLASH, 0x0A, 0x56, 86),
    # Locks
    KeyRow(K.CAPS_LOCK, 0x39, 0x3A, 58),
    KeyRow(K.NUM_LOCK, 0x47, 0xE045, 69),
    KeyRow(K.SCROLL_LOCK, None, 0x46, 70),
    # Function keys
    KeyRow(K.F1, 0x7A, 0x3B, 59),
    KeyRow(K.F2, 0x78, 0x3C, 60),
    KeyRow(K.F3, 0x63, 0x3D, 61),
    KeyRow(K.F4, 0x76, 0x3E, 62),
    KeyRow(K.F5, 0x60, 0x3F, 63),
    KeyRow(K.F6, 0x61, 0x40, 64),
    KeyRow(K.F7, 0x62, 0x41, 65),
    KeyRow(K.F8, 0x64, 0x42, 66),
    KeyRow(K.F9, 0x65, 0x43, 67),
    KeyRow(K.F10, 0x6D, 0x44, 68),
    KeyRow(K.F11, 0x67, 0x57, 87),
    KeyRow(K.F12, 0x6F, 0x58, 88),
    KeyRow(K.F13, 0x69, 0x64, 183),
    KeyRow(K.F14, 0x6B, 0x65, 184),
    KeyRow(K.F15, 0x71, 0x66, 185),
    KeyRow(K.F16, 0x6A, 0x67, 186),
    KeyRow(K.F17, 0x40, 0x68, 187),
    KeyRow(K.F18, 0x4F, 0x69, 188),
    KeyRow(K.F19, 0x50, 0x6A, 189),
    KeyRow(K.F20, 0x5A, 0x6B, 190),
    KeyRow(K.F21, None, 0x6C, 191),
    KeyRow(K.F22, None, 0x6D, 192),
    KeyRow(K.F23, None, 0x6E, 193),
    KeyRow(K.F24, None, 0x76, 194),
    # Navigation
    KeyRow(K.PRINT_SCREEN, None, 0xE037, 99),
    KeyRow(K.PAUSE, None, 0x45, 119),
    KeyRow(K.INSERT, 0x72, 0xE052, 110),
    KeyRow(K.HOME, 0x73, 0xE047, 102),
    KeyRow(K.PAGE_UP, 0x74, 0xE049, 104),
    KeyRow(K.DELETE, 0x75, 0xE053, 111),
    KeyRow(K.END, 0x77, 0xE04F, 107),
    KeyRow(K.PAGE_DOWN, 0x79, 0xE051, 109),
    KeyRow(K.ARROW_RIGHT, 0x7C, 0xE04D, 106),
    KeyRow(K.ARROW_LEFT, 0x7B, 0xE04B, 105),
    KeyRow(K.ARROW_DOWN, 0x7D, 0xE050, 108),
    KeyRow(K.ARROW_UP, 0x7E, 0xE048, 103),
    KeyRow(K.CONTEXT_MENU, 0x6E, 0xE05D, 127),
    # Numpad
    KeyRow(K.NUMPAD_DIVIDE, 0x4B, 0xE035, 98),
    KeyRow(K.NUMPAD_MULTIPLY, 0x43, 0x37, 55),
    KeyRow(K.NUMPAD_SUBTRACT, 0x4E, 0x4A, 74),
    KeyRow(K.NUMPAD_ADD, 0x45, 0x4E, 78),
    KeyRow(K.NUMPAD_ENTER, 0x4C, 0xE01C, 96),
    KeyRow(K.NUMPAD_1, 0x53, 0x4F, 79),
    KeyRow(K.NUMPAD_2, 0x54, 0x50, 80),
    KeyRow(K.NUMPAD_3, 0x55, 0x51, 81),
    KeyRow(K.NUMPAD_4, 0x56, 0x4B, 75),
    KeyRow(K.NUMPAD_5, 0x57, 0x4C, 76),
    KeyRow(K.NUMPAD_6, 0x58, 0x4D, 77),
    KeyRow(K.NUMPAD_7, 0x59, 0x47, 71),
    KeyRow(K.NUMPAD_8, 0x5B, 0x48, 72),
    KeyRow(K.NUMPAD_9, 0x5C, 0x49, 73),
    KeyRow(K.NUMPAD_0, 0x52, 0x52, 82),
    KeyRow(K.NUMPAD_DECIMAL, 0x41, 0x53, 83),
    KeyRow(K.NUMPAD_EQUAL, 0x51, 0x59, 117),
    KeyRow(K.NUMPAD_COMMA, 0x5F, 0x7E, 121),
    # International
    KeyRow(K.INTL_RO, 0x5E, 0x73, 89),
    KeyRow(K.KANA_MODE, None, 0x70, 93),
    KeyRow(K.INTL_YEN, 0x5D, 0x7D, 124),
    KeyRow(K.CONVERT, None, 0x79, 92),
    KeyRow(K.NON_CONVERT, None, 0x7B, 94),
    KeyRow(K.LANG1, 0x68, 0x72, 122),
    KeyRow(K.LANG2, 0x66, 0x71, 123),
    # Modifiers
    KeyRow(K.CONTROL_LEFT, 0x3B, 0x1D, 29),
    KeyRow(K.SHIFT_LEFT, 0x38, 0x2A, 42),
    KeyRow(K.ALT_LEFT, 0x3A, 0x38, 56),
    KeyRow(K.META_LEFT, 0x37, 0xE05B, 125),
    KeyRow(K.CONTROL_RIGHT, 0x3E, 0xE01D, 97),
    KeyRow(K.SHIFT_RIGHT, 0x3C, 0x36, 54),
    KeyRow(K.ALT_RIGHT, 0x3D, 0xE038, 100),
    KeyRow(K.META_RIGHT, 0x36, 0xE05C, 126),
    # Media (macOS NX_KEYTYPE_* behind the tag)
    KeyRow(K.MEDIA_TRACK_NEXT, MAC_SYSTEM_DEFINED | 17, 0xE019, 163),
    KeyRow(K.MEDIA_TRACK_PREVIOUS, MAC_SYSTEM_DEFINED | 18, 0xE010, 165),
    KeyRow(K.MEDIA_STOP, None, 0xE024, 166),
    KeyRow(K.MEDIA_PLAY_PAUSE, MAC_SYSTEM_DEFINED | 16, 0xE022, 164),
    KeyRow(K.AUDIO_VOLUME_MUTE, MAC_SYSTEM_DEFINED | 7, 0xE020, 113),
    KeyRow(K.AUDIO_VOLUME_UP, MAC_SYSTEM_DEFINED | 0, 0xE030, 115),
    KeyRow(K.AUDIO_VOLUME_DOWN, MAC_SYSTEM_DEFINED | 1, 0xE02E, 114),
    # No keyboard scan code on Windows: brightness goes through the display.
    KeyRow(K.BRIGHTNESS_UP, MAC_SYSTEM_DEFINED | 2, None, 225),
    KeyRow(K.BRIGHTNESS_DOWN, MAC_SYSTEM_DEFINED | 3, None, 224),
)

# ISO Apple keyboards report the key left of 1 as kVK_ISO_Section and the key
# right of left Shift as kVK_ANSI_Grave: the reverse of the ANSI positions.
MAC_ISO_OVERRIDES: dict[K, int] = {
    K.BACKQUOTE: 0x0A,
    K.INTL_BACKSLASH: 0x32,
}

# Native codes read as a key but never written. Apple keyboards send
# NX_KEYTYPE_FAST / REWIND for the track keys; injection keeps NEXT / PREVIOUS.
MAC_CAPTURE_ALIASES: dict[int, K] = {
    MAC_SYSTEM_DEFINED | 19: K.MEDIA_TRACK_NEXT,
    MAC_SYSTEM_DEFINED | 20: K.MEDIA_TRACK_PREVIOUS,
}
