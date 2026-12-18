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
"""Raw capture events -> key transitions, for every platform."""

import sys

import pytest

from input.keyboard.decode import (
    DarwinDecoder,
    DarwinRawEvent,
    EvdevDecoder,
    EvdevRawEvent,
    Win32Decoder,
    Win32RawEvent,
)
from input.keyboard.decode import darwin as d
from input.keyboard.decode import win32 as w
from input.keyboard.keys import KeyAction as A
from input.keyboard.keys import KeyTransition as T
from input.keyboard.keys import PhysicalKey as K
from input.keyboard.keys import Platform, keymap_for

SHIFT_GENERIC = 0x20000


def _flags(*device_bits: int) -> int:
    bits = 0
    for b in device_bits:
        bits |= b
    return bits | (SHIFT_GENERIC if bits & 0x06 else 0)


class TestDarwin:
    def setup_method(self):
        self.dec = DarwinDecoder(keymap_for(Platform.MAC))

    def test_key_down_up_and_repeat(self):
        assert self.dec.decode(DarwinRawEvent(d.KEY_DOWN, 0x0D)) == [T(K.KEY_W, A.DOWN)]
        assert self.dec.decode(DarwinRawEvent(d.KEY_DOWN, 0x0D, autorepeat=True)) == [
            T(K.KEY_W, A.REPEAT)
        ]
        assert self.dec.decode(DarwinRawEvent(d.KEY_UP, 0x0D)) == [T(K.KEY_W, A.UP)]

    def test_key_identity_ignores_modifier_flags(self):
        shifted = DarwinRawEvent(d.KEY_UP, 0x0D, flags=_flags(0x02))
        assert self.dec.decode(shifted) == [T(K.KEY_W, A.UP)]

    def test_both_shifts_release_the_right_side(self):
        """Releasing one Shift while the other is held is a release."""
        fc = d.FLAGS_CHANGED
        assert self.dec.decode(DarwinRawEvent(fc, 0x38, _flags(0x02))) == [
            T(K.SHIFT_LEFT, A.DOWN)
        ]
        assert self.dec.decode(DarwinRawEvent(fc, 0x3C, _flags(0x02, 0x04))) == [
            T(K.SHIFT_RIGHT, A.DOWN)
        ]
        assert self.dec.decode(DarwinRawEvent(fc, 0x38, _flags(0x04))) == [
            T(K.SHIFT_LEFT, A.UP)
        ]
        assert self.dec.decode(DarwinRawEvent(fc, 0x3C, 0)) == [T(K.SHIFT_RIGHT, A.UP)]

    def test_caps_lock_is_a_press_and_release(self):
        caps = DarwinRawEvent(d.FLAGS_CHANGED, 0x39, 0x10000)
        assert self.dec.decode(caps) == [T(K.CAPS_LOCK, A.DOWN), T(K.CAPS_LOCK, A.UP)]

    def test_generic_flags_only_fall_back_to_keycode(self):
        down = DarwinRawEvent(d.FLAGS_CHANGED, 0x3E, 0x40000)
        up = DarwinRawEvent(d.FLAGS_CHANGED, 0x3E, 0)
        assert self.dec.decode(down) == [T(K.CONTROL_RIGHT, A.DOWN)]
        assert self.dec.decode(up) == [T(K.CONTROL_RIGHT, A.UP)]

    def test_generic_bit_keeps_the_side_already_down(self):
        fc = d.FLAGS_CHANGED
        assert self.dec.decode(DarwinRawEvent(fc, 0x3B, 0x40000)) == [
            T(K.CONTROL_LEFT, A.DOWN)
        ]
        # Another Ctrl event, group bit still set: nothing changes for left.
        assert self.dec.decode(DarwinRawEvent(fc, 0x3E, 0x40000)) == [
            T(K.CONTROL_RIGHT, A.DOWN)
        ]
        assert self.dec.decode(DarwinRawEvent(fc, 0x3B, 0)) == [
            T(K.CONTROL_LEFT, A.UP),
            T(K.CONTROL_RIGHT, A.UP),
        ]

    def test_fn_flags_change_is_ignored(self):
        assert self.dec.decode(DarwinRawEvent(d.FLAGS_CHANGED, 0x3F, 0x800000)) == []

    def test_media_keys(self):
        down = (16 << 16) | (0x0A << 8)
        up = (16 << 16) | (0x0B << 8)
        sd = d.SYSTEM_DEFINED
        assert self.dec.decode(DarwinRawEvent(sd, subtype=8, data1=down)) == [
            T(K.MEDIA_PLAY_PAUSE, A.DOWN)
        ]
        assert self.dec.decode(DarwinRawEvent(sd, subtype=8, data1=up)) == [
            T(K.MEDIA_PLAY_PAUSE, A.UP)
        ]
        assert self.dec.decode(DarwinRawEvent(sd, subtype=7, data1=down)) == []

    @pytest.mark.parametrize(
        "data1, expected",
        [
            # Values recorded from an Apple keyboard.
            (0x00140A00, T(K.MEDIA_TRACK_PREVIOUS, A.DOWN)),
            (0x00140B00, T(K.MEDIA_TRACK_PREVIOUS, A.UP)),
            (0x00130A00, T(K.MEDIA_TRACK_NEXT, A.DOWN)),
            (0x00130B00, T(K.MEDIA_TRACK_NEXT, A.UP)),
            (0x00110A00, T(K.MEDIA_TRACK_NEXT, A.DOWN)),
            (0x00120A00, T(K.MEDIA_TRACK_PREVIOUS, A.DOWN)),
            (0x00020A00, T(K.BRIGHTNESS_UP, A.DOWN)),
            (0x00030B00, T(K.BRIGHTNESS_DOWN, A.UP)),
        ],
    )
    def test_apple_media_keys(self, data1, expected):
        raw = DarwinRawEvent(d.SYSTEM_DEFINED, subtype=8, data1=data1)
        assert self.dec.decode(raw) == [expected]

    def test_unknown_keycode(self):
        assert self.dec.decode(DarwinRawEvent(d.KEY_DOWN, 0x7F)) == []


INJECTED = 0x10  # LLKHF_INJECTED

# MapVirtualKeyW(vk, MAPVK_VK_TO_VSC_EX) as recorded on Windows.
RECORDED_SCANS = {
    0xAD: 0xE020,
    0xAE: 0xE02E,
    0xAF: 0xE030,
    0xB0: 0xE019,
    0xB1: 0xE010,
    0xB2: 0xE024,
    0xB3: 0xE022,
}


class TestWin32:
    def setup_method(self):
        self.dec = Win32Decoder(keymap_for(Platform.WIN))

    def test_down_up(self):
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x11, 0)) == [
            T(K.KEY_W, A.DOWN)
        ]
        assert self.dec.decode(Win32RawEvent(w.WM_SYSKEYUP, 0x11, 0)) == [
            T(K.KEY_W, A.UP)
        ]

    def test_extended_keys(self):
        ext = w.LLKHF_EXTENDED
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x1D, ext)) == [
            T(K.CONTROL_RIGHT, A.DOWN)
        ]
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x1D, 0)) == [
            T(K.CONTROL_LEFT, A.DOWN)
        ]
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x45, ext)) == [
            T(K.NUM_LOCK, A.DOWN)
        ]

    def test_injected_events_are_keys(self):
        # Remappers, macros and on-screen keyboards inject keys on the server.
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x11, INJECTED)) == [
            T(K.KEY_W, A.DOWN)
        ]

    @pytest.mark.parametrize(
        "msg, flags, vk, expected",
        [
            # Values recorded on Windows: consumer media keys arrive injected,
            # by virtual key, with no scan code.
            (w.WM_KEYDOWN, 0x11, 0xAF, T(K.AUDIO_VOLUME_UP, A.DOWN)),
            (w.WM_KEYUP, 0x91, 0xAF, T(K.AUDIO_VOLUME_UP, A.UP)),
            (w.WM_KEYDOWN, 0x11, 0xAE, T(K.AUDIO_VOLUME_DOWN, A.DOWN)),
            (w.WM_KEYDOWN, 0x11, 0xAD, T(K.AUDIO_VOLUME_MUTE, A.DOWN)),
            (w.WM_KEYDOWN, 0x11, 0xB0, T(K.MEDIA_TRACK_NEXT, A.DOWN)),
            (w.WM_KEYDOWN, 0x11, 0xB1, T(K.MEDIA_TRACK_PREVIOUS, A.DOWN)),
            (w.WM_KEYDOWN, 0x11, 0xB2, T(K.MEDIA_STOP, A.DOWN)),
            (w.WM_KEYUP, 0x91, 0xB3, T(K.MEDIA_PLAY_PAUSE, A.UP)),
        ],
    )
    def test_a_key_without_scan_code_is_found_by_virtual_key(
        self, msg, flags, vk, expected
    ):
        dec = Win32Decoder(keymap_for(Platform.WIN), scan_for_vk=RECORDED_SCANS.get)
        assert dec.decode(Win32RawEvent(msg, 0, flags, vk)) == [expected]

    def test_a_virtual_key_with_no_scan_code_is_not_a_key(self):
        dec = Win32Decoder(keymap_for(Platform.WIN), scan_for_vk=lambda vk: 0)
        assert dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0, 0x11, 0xAF)) == []

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows API")
    def test_windows_maps_virtual_keys_to_scan_codes(self):
        from input.keyboard.backend._sendinput import scan_for_virtual_key

        for vk, scan in RECORDED_SCANS.items():
            assert scan_for_virtual_key(vk) == scan

    def test_altgr_fake_ctrl_is_dropped(self):
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x21D, 0)) == []

    def test_numlock_fake_shifts_are_dropped(self):
        # Recorded on Windows 11: Shift held, NumLock on, Numpad 7. Windows
        # releases the Shift with bit 0x200 set before sending Home.
        assert self.dec.decode(Win32RawEvent(w.WM_KEYUP, 0x22A, 0x80, 0xA0)) == []
        ext_up = w.LLKHF_EXTENDED | 0x80
        assert self.dec.decode(Win32RawEvent(w.WM_KEYUP, 0x236, ext_up, 0xA1)) == []

    def test_right_shift_arrives_extended(self):
        # Recorded on Windows 11: the hook flags the real right Shift as
        # extended (vk 0xA1, scan 0x36, flags 0x01 / 0x81).
        ext = w.LLKHF_EXTENDED
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x36, ext, 0xA1)) == [
            T(K.SHIFT_RIGHT, A.DOWN)
        ]
        assert self.dec.decode(Win32RawEvent(w.WM_KEYUP, 0x36, ext | 0x80, 0xA1)) == [
            T(K.SHIFT_RIGHT, A.UP)
        ]
        # Without the flag it is the right Shift as well.
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x36, 0)) == [
            T(K.SHIFT_RIGHT, A.DOWN)
        ]

    def test_left_shift_is_plain(self):
        assert self.dec.decode(Win32RawEvent(w.WM_KEYDOWN, 0x2A, 0, 0xA0)) == [
            T(K.SHIFT_LEFT, A.DOWN)
        ]


class TestEvdev:
    def setup_method(self):
        self.dec = EvdevDecoder(keymap_for(Platform.EVDEV))

    def test_values_map_to_actions(self):
        assert self.dec.decode(EvdevRawEvent(17, 1)) == [T(K.KEY_W, A.DOWN)]
        assert self.dec.decode(EvdevRawEvent(17, 2)) == [T(K.KEY_W, A.REPEAT)]
        assert self.dec.decode(EvdevRawEvent(17, 0)) == [T(K.KEY_W, A.UP)]

    def test_unknown_code_or_value(self):
        assert self.dec.decode(EvdevRawEvent(0x2FF, 1)) == []
        assert self.dec.decode(EvdevRawEvent(17, 7)) == []
