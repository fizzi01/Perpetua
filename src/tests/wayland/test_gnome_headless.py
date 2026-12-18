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

"""Level 2: a real gnome-shell (headless, one 1920x1080 virtual monitor).

The portal backend forwards to Mutter without dialogs, so the frontend, the
compositor and EIS are all real: what is checked is what the compositor does
with Perpetua's input, and what it hands Perpetua when the pointer hits an
edge.
"""

import json
import os
import subprocess

from conftest import PERPETUA_SIDE, run_side, shell_pointer

WIDTH, HEIGHT = 1920, 1080


def test_client_injection_moves_the_real_cursor(fake, daemon_env):
    out = run_side("connect", "--move", env=daemon_env)

    assert out["state"] == "active"
    # Monitor geometry comes from the compositor's own EIS regions.
    assert out["regions"] == [[0, 0, WIDTH, HEIGHT, 1.0]]
    # Warps to (123, 456) then (500, 300), then move(7, -3). Mutter 50 drops an
    # axis of the first absolute event after a connect; the daemon sends one
    # per move, so the next corrects it. Every later one must be exact.
    assert shell_pointer() == (507, 297)


def test_server_capture_takes_the_pointer_at_the_edge(
    fake, daemon_env, compositor_pointer
):
    proc = subprocess.Popen(
        [os.environ["PERPETUA_PY"], str(PERPETUA_SIDE), "capture", "--duration", "4"],
        env=daemon_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Log lines share stdout; READY says the barriers are armed.
        for line in proc.stdout:
            if line.strip() in ("READY", "NOT_READY"):
                break
        assert line.strip() == "READY"
        # The user's mouse: well inside, then into the right edge and beyond.
        compositor_pointer.move(-4000, -4000)
        compositor_pointer.move(50, 25, steps=36)  # to about (1800, 900)
        compositor_pointer.move(20, 0, steps=20)  # into the barrier, then past
        stdout, stderr = proc.communicate(timeout=60)
        assert proc.returncode == 0, stderr[-3000:]
    finally:
        if proc.poll() is None:
            proc.kill()
    line = next(ln for ln in stdout.splitlines() if ln.startswith("RESULT "))
    out = json.loads(line[len("RESULT ") :])

    assert out["backend"]["mouse_listener"] == "libei"
    barriers = [e for e in out["events"] if e[0] == "barrier"]
    assert len(barriers) == 1, out["events"]
    _, edge, x, y = barriers[0]
    assert edge == "right"
    assert x >= WIDTH - 2 and 850 <= y <= 950
    # Once captured, motion past the edge reaches Perpetua, not the cursor.
    after = out["events"][out["events"].index(barriers[0]) + 1 :]
    pushed = sum(e[1] for e in after if e[0] == "move")
    assert pushed > 0, out["events"]
    assert fake.stats["ic_dialogs"] == 1
    assert fake.stats["ic_activations"] >= 1
