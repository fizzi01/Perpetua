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

"""Level 1: the client's RemoteDesktop session through the real portal frontend.

Everything but the backend is real: xdg-desktop-portal (token handling,
Registry, permission store), pyinputcapture, libei and Perpetua's own code.
The backend plays the user and records what reaches the "compositor".
"""

import pytest

from conftest import run_side

APP_ID = "com.federicoizzi.Perpetua"
BTN_LEFT = 0x110


def test_the_first_start_asks_once_under_perpetuas_app_id(fake, daemon_env):
    out = run_side("connect", env=daemon_env)

    assert out["state"] == "active"
    assert out["consent"] == ["pending", "granted"]
    stats = fake.stats
    assert stats["dialogs"] == 1
    # Register reached the portal: the grant is Perpetua's, not the shell's.
    assert stats["app_ids"] == [APP_ID]
    assert stats["persist_modes"] == [2]
    assert out["token"], "the restore token was saved"


def test_restarts_are_silent_because_the_latest_token_is_kept(fake, daemon_env):
    # The backend spends its restore data on every restore, so a third start
    # is silent only if the second one saved the token it was handed.
    runs = [run_side("connect", env=daemon_env) for _ in range(3)]

    assert [r["state"] for r in runs] == ["active"] * 3
    assert [r["consent"] for r in runs[1:]] == [[], []], "no dialog announced"
    stats = fake.stats
    assert (stats["dialogs"], stats["restores"]) == (1, 2)
    assert stats["app_ids"] == [APP_ID] * 3


def test_another_install_is_asked_again(fake, daemon_env, tmp_path):
    run_side("connect", env=daemon_env)
    other = dict(daemon_env, XDG_STATE_HOME=str(tmp_path / "other"))
    run_side("connect", env=other)
    assert fake.stats["dialogs"] == 2


def test_a_refusal_stops_asking_and_forgets_the_token(fake, daemon_env):
    run_side("connect", env=daemon_env)
    fake.revoke_all()  # the saved token no longer restores anything
    fake.behave("deny")

    out = run_side("connect", env=daemon_env)

    assert out["state"] == "denied"
    assert out["denied"] == ["Remote input permission was denied"]
    assert out["token"] is None
    assert fake.stats["dialogs"] == 2, "one dialog, no retries after the no"


def test_an_unanswered_dialog_times_out_and_is_taken_down(fake, daemon_env):
    fake.behave("ignore")

    out = run_side("connect", "--consent-timeout", "3", env=daemon_env)

    assert out["state"] == "denied"
    assert out["consent"] == ["pending"]
    assert "not answered" in out["denied"][0]
    assert fake.stats["sessions_closed"] >= 1, "the portal session was closed"


def test_pointer_input_reaches_the_compositor(fake, daemon_env):
    out = run_side("connect", "--move", env=daemon_env)

    assert out["regions"] == [[0, 0, 1920, 1080, 1.0]]
    events = fake.stats["events"]
    assert {"kind": "absolute", "x": 123.0, "y": 456.0} in events
    assert {"kind": "motion", "dx": 7.0, "dy": -3.0} in events
    buttons = [e for e in events if e["kind"] == "button"]
    assert buttons == [
        {"kind": "button", "button": BTN_LEFT, "pressed": True},
        {"kind": "button", "button": BTN_LEFT, "pressed": False},
    ]


def test_the_backend_follows_what_the_portal_offers(fake, daemon_env):
    out = run_side("probe", env=daemon_env)

    assert out["versions"]["remote_desktop"] >= 2
    assert out["versions"]["input_capture"] == 0  # this backend has none
    assert out["backend"]["mouse_controller"] == "libei"
    assert out["backend"]["mouse_listener"] == "dummy"


@pytest.mark.xfail(
    strict=True,
    reason="setup() loses the granted token when ConnectToEIS fails, so each "
    "retry opens a new dialog (5 measured)",
)
def test_a_backend_without_eis_asks_once_and_gives_up_with_a_reason(fake, daemon_env):
    # The probe cannot tell: the frontend says RemoteDesktop v2 whatever the
    # backend implements, so this is how a v1 backend shows up.
    fake.fail_eis()

    out = run_side("connect", env=daemon_env, timeout=180)

    assert out["state"] == "denied"
    assert out["denied"] == ["Could not open a remote input session after 5 attempts"]
    assert fake.stats["dialogs"] == 1, "a retry must not ask again"
