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
"""Physical key identity and the native key table."""

import pytest

from input.keyboard.keys import (
    KEY_TABLE,
    MAC_SYSTEM_DEFINED,
    NativeKeymap,
    PhysicalKey as K,
    Platform,
    keymap_for,
)


class TestTable:
    def test_every_key_has_one_row(self):
        keys = [row.key for row in KEY_TABLE]
        assert len(keys) == len(set(keys))
        assert set(keys) == set(K)

    @pytest.mark.parametrize("platform", list(Platform))
    def test_native_codes_are_unique_per_platform(self, platform):
        # NativeKeymap refuses duplicates; building it is the check.
        keymap = NativeKeymap.from_table(platform)
        assert len(keymap) > 100

    @pytest.mark.parametrize("platform", list(Platform))
    def test_round_trip(self, platform):
        keymap = keymap_for(platform)
        for row in KEY_TABLE:
            code = getattr(row, platform.value)
            if code is None:
                assert keymap.to_native(row.key) is None
                continue
            assert keymap.to_native(row.key) == code
            assert keymap.to_key(code) is row.key

    @pytest.mark.parametrize("platform", list(Platform))
    def test_gaming_and_modifier_keys_exist_everywhere(self, platform):
        keymap = keymap_for(platform)
        required = [
            K.KEY_W, K.KEY_A, K.KEY_S, K.KEY_D, K.SPACE, K.ESCAPE, K.TAB,
            K.SHIFT_LEFT, K.SHIFT_RIGHT, K.CONTROL_LEFT, K.CONTROL_RIGHT,
            K.ALT_LEFT, K.ALT_RIGHT, K.META_LEFT, K.META_RIGHT, K.CAPS_LOCK,
        ]  # fmt: skip
        assert all(keymap.to_native(k) is not None for k in required)

    @pytest.mark.parametrize("platform", list(Platform))
    def test_numpad_and_digit_row_are_distinct(self, platform):
        keymap = keymap_for(platform)
        assert keymap.to_native(K.DIGIT_1) != keymap.to_native(K.NUMPAD_1)

    def test_windows_numlock_is_extended_and_pause_plain(self):
        keymap = keymap_for(Platform.WIN)
        assert keymap.to_key(0xE045) is K.NUM_LOCK
        assert keymap.to_key(0x45) is K.PAUSE

    def test_windows_fake_shift_codes_are_not_keys(self):
        """Only the plain Shift codes are keys; the decoder folds the hook's
        extended right Shift into 0x36 itself."""
        keymap = keymap_for(Platform.WIN)
        assert keymap.to_key(0xE02A) is None
        assert keymap.to_key(0xE036) is None

    def test_mac_media_keys_are_tagged(self):
        keymap = keymap_for(Platform.MAC)
        assert keymap.to_native(K.AUDIO_VOLUME_UP) == MAC_SYSTEM_DEFINED | 0
        assert keymap.to_key(MAC_SYSTEM_DEFINED | 16) is K.MEDIA_PLAY_PAUSE

    @pytest.mark.parametrize("iso", [False, True])
    def test_mac_fast_and_rewind_read_as_track_keys(self, iso):
        # Apple keyboards send NX_KEYTYPE_FAST / REWIND for the track keys.
        keymap = keymap_for(Platform.MAC, iso=iso)
        assert keymap.to_key(MAC_SYSTEM_DEFINED | 19) is K.MEDIA_TRACK_NEXT
        assert keymap.to_key(MAC_SYSTEM_DEFINED | 20) is K.MEDIA_TRACK_PREVIOUS
        # Injection keeps NX_KEYTYPE_NEXT / PREVIOUS.
        assert keymap.to_native(K.MEDIA_TRACK_NEXT) == MAC_SYSTEM_DEFINED | 17
        assert keymap.to_native(K.MEDIA_TRACK_PREVIOUS) == MAC_SYSTEM_DEFINED | 18

    def test_brightness_keys(self):
        mac = keymap_for(Platform.MAC)
        evdev = keymap_for(Platform.EVDEV)
        assert mac.to_key(MAC_SYSTEM_DEFINED | 2) is K.BRIGHTNESS_UP
        assert mac.to_key(MAC_SYSTEM_DEFINED | 3) is K.BRIGHTNESS_DOWN
        assert evdev.to_native(K.BRIGHTNESS_UP) == 225
        assert evdev.to_native(K.BRIGHTNESS_DOWN) == 224
        # No keyboard scan code on Windows: neither captured nor injected.
        assert keymap_for(Platform.WIN).to_native(K.BRIGHTNESS_UP) is None


class TestKeymap:
    def test_duplicate_native_code_is_refused(self):
        with pytest.raises(ValueError, match="maps to both"):
            NativeKeymap([(K.KEY_A, 1), (K.KEY_B, 1)])

    def test_an_alias_reads_but_never_writes(self):
        keymap = NativeKeymap([(K.KEY_A, 1)], aliases={2: K.KEY_A})
        assert keymap.to_key(2) is K.KEY_A
        assert keymap.to_native(K.KEY_A) == 1

    def test_an_alias_cannot_shadow_a_code(self):
        with pytest.raises(ValueError, match="maps to both"):
            NativeKeymap([(K.KEY_A, 1), (K.KEY_B, 2)], aliases={2: K.KEY_A})

    def test_unknown_code_maps_to_none(self):
        assert keymap_for(Platform.EVDEV).to_key(0xFFFF) is None

    def test_mac_iso_swaps_section_and_grave(self):
        ansi = keymap_for(Platform.MAC)
        iso = keymap_for(Platform.MAC, iso=True)
        assert ansi.to_native(K.BACKQUOTE) == iso.to_native(K.INTL_BACKSLASH)
        assert ansi.to_native(K.INTL_BACKSLASH) == iso.to_native(K.BACKQUOTE)
        assert ansi.to_native(K.KEY_W) == iso.to_native(K.KEY_W)

    def test_iso_flag_is_mac_only(self):
        assert keymap_for(Platform.WIN, iso=True).to_native(K.BACKQUOTE) == 0x29
