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

"""Wayland portal tests: only inside ``scripts/run_wayland_tests.sh``.

That script provides the D-Bus session, the real xdg-desktop-portal, the
portal config pointing at ``fake_portal.py`` and ``PERPETUA_PY``, a Python
that can import Perpetua. Anywhere else this directory is not collected.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

LEVEL = int(os.environ.get("PERPETUA_WAYLAND_LEVEL") or 0)
if LEVEL == 0:
    collect_ignore_glob = ["*"]
elif LEVEL == 1:
    collect_ignore_glob = ["test_gnome_*.py"]
else:
    # Level 2 forwards to gnome-shell: the recording EIS server is not there.
    collect_ignore_glob = ["test_remote_desktop_portal.py"]

HERE = Path(__file__).parent
FAKE_PORTAL = HERE / "fake_portal.py"
PERPETUA_SIDE = HERE / "perpetua_side.py"


def run_side(*args, env=None, timeout=60) -> dict:
    """Run ``perpetua_side.py`` as a fresh "daemon" and return its result."""
    proc = subprocess.run(
        [os.environ["PERPETUA_PY"], str(PERPETUA_SIDE), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT "):
            return json.loads(line[len("RESULT ") :])
    raise AssertionError(
        f"perpetua_side {args} gave no result (rc={proc.returncode})\n"
        f"--- stdout\n{proc.stdout}\n--- stderr\n{proc.stderr[-4000:]}"
    )


def start_fake_portal(*args, env=None) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, str(FAKE_PORTAL), *args],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    line = proc.stdout.readline()
    if line.strip() != "ready":
        proc.kill()
        raise AssertionError(f"fake portal did not start: {line!r}")
    return proc


@pytest.fixture(scope="session")
def portal():
    """The fake backend behind the session's real xdg-desktop-portal."""
    import dbus

    proc = start_fake_portal(*(["--mutter"] if LEVEL >= 2 else []))
    bus = dbus.SessionBus()
    obj = bus.get_object(
        "org.freedesktop.impl.portal.PerpetuaTest", "/org/freedesktop/portal/desktop"
    )
    control = dbus.Interface(obj, "org.perpetua.Test")
    yield control
    proc.terminate()
    proc.wait(timeout=5)


class Portal:
    def __init__(self, control):
        self._control = control

    def behave(self, behavior: str):
        self._control.SetBehavior(behavior)

    def revoke_all(self):
        self._control.RevokeAll()

    def fail_eis(self, fails: bool = True):
        self._control.FailEis(fails)

    @property
    def stats(self) -> dict:
        return json.loads(str(self._control.Stats()))


@pytest.fixture
def fake(portal):
    portal.Reset()
    return Portal(portal)


@pytest.fixture
def daemon_env(tmp_path):
    """Environment of one Perpetua install: its own state dir, so its own token."""
    env = dict(os.environ)
    env["XDG_STATE_HOME"] = str(tmp_path / "state")
    return env


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def shell_pointer() -> tuple[int, int]:
    """Where gnome-shell has the cursor (level 2, --unsafe-mode)."""
    import dbus

    shell = dbus.Interface(
        dbus.SessionBus().get_object("org.gnome.Shell", "/org/gnome/Shell"),
        "org.gnome.Shell",
    )
    ok, value = shell.Eval("global.get_pointer()")
    assert ok, value
    x, y, _mods = json.loads(str(value))
    return x, y


class CompositorPointer:
    """A RemoteDesktop session straight on Mutter: the user's own mouse."""

    def __init__(self):
        import dbus

        bus = dbus.SessionBus()
        rd = dbus.Interface(
            bus.get_object(
                "org.gnome.Mutter.RemoteDesktop", "/org/gnome/Mutter/RemoteDesktop"
            ),
            "org.gnome.Mutter.RemoteDesktop",
        )
        path = rd.CreateSession()
        self._session = dbus.Interface(
            bus.get_object("org.gnome.Mutter.RemoteDesktop", path),
            "org.gnome.Mutter.RemoteDesktop.Session",
        )
        self._session.Start()

    def move(self, dx: float, dy: float, steps: int = 1, pause: float = 0.01):
        for _ in range(steps):
            self._session.NotifyPointerMotionRelative(float(dx), float(dy))
            time.sleep(pause)

    def close(self):
        self._session.Stop()


@pytest.fixture
def compositor_pointer():
    pointer = CompositorPointer()
    yield pointer
    pointer.close()
