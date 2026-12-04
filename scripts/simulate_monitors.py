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
"""
Run the daemon on simulated monitors, editable while it runs.

A real resolution change or hotplug reaches the layout code only through
``Screen.get_monitors()``, which the server and client watch loops poll every
2 s. This wrapper starts the normal daemon with that call (and the size and
bbox derived from it) answered by a JSON file, so editing the file walks the
very same path: watch loop, resolver, LayoutStatusChanged, GUI dot, tray.
No production code is changed.

    # terminal 1: the daemon, in place of `python src/launcher.py`
    python scripts/simulate_monitors.py run [launcher args...]

    # terminal 2: change the monitors at runtime
    python scripts/simulate_monitors.py set 1920x1080 1920x1080+1920+0
    python scripts/simulate_monitors.py show
    python scripts/simulate_monitors.py clear     # back to the real monitors

A monitor is ``[ID:]WxH[+X+Y]``, as xrandr writes geometry. The first is the
primary; a monitor without an id takes the lowest free one; a monitor without
``+X+Y`` goes to the right of all the previous ones. Without the file (or
with an invalid one) the real monitors are used.

The simulated geometry is what the whole daemon sees, edge detection
included: the cursor crosses at the simulated edges. Use it to exercise the
layout, not for real KVM use. On a client it simulates the client's own
monitors (CLIENT_MONITORS_UPDATE to the server).

The file is ``$PERPETUA_SIM_MONITORS``, default
``<tmp>/perpetua_sim_monitors.json``; both commands must see the same one.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Optional

SRC = Path(__file__).resolve().parent.parent / "src"
# Offsets: +X, -X or +-X (the last two both mean a negative coordinate).
_SPEC = re.compile(r"^(?:(\d+):)?(\d+)x(\d+)(?:([+-]-?\d+)([+-]-?\d+))?$")


def sim_path() -> Path:
    env = os.environ.get("PERPETUA_SIM_MONITORS")
    return (
        Path(env) if env else Path(tempfile.gettempdir()) / "perpetua_sim_monitors.json"
    )


def parse_specs(specs: list[str]) -> list[dict]:
    """``[ID:]WxH[+X+Y]`` strings to MonitorInfo dicts; the first is primary."""
    matches = []
    for spec in specs:
        m = _SPEC.match(spec.strip())
        if not m:
            raise ValueError(f"bad monitor {spec!r}: expected [ID:]WxH[+X+Y]")
        matches.append((spec, m.groups()))
    explicit = [int(g[0]) for _, g in matches if g[0] is not None]
    if len(set(explicit)) != len(explicit):
        raise ValueError(f"monitor ids must be unique: {explicit}")
    free = (i for i in range(len(specs) + len(explicit)) if i not in explicit)

    out: list[dict] = []
    next_x = 0
    for idx, (spec, (mid, w, h, x, y)) in enumerate(matches):
        w, h = int(w), int(h)
        if w <= 0 or h <= 0:
            raise ValueError(f"bad monitor {spec!r}: size must be positive")
        x = int(x.removeprefix("+")) if x is not None else next_x
        y = int(y.removeprefix("+")) if y is not None else 0
        out.append(
            {
                "monitor_id": int(mid) if mid is not None else next(free),
                "min_x": x,
                "min_y": y,
                "max_x": x + w,
                "max_y": y + h,
                "is_primary": idx == 0,
            }
        )
        next_x = max(next_x, x + w)
    return out


def read_simulated(path: Path) -> Optional[list]:
    """The simulated MonitorInfo list, or None to use the real monitors."""
    from model.monitor import MonitorInfo

    try:
        data = json.loads(path.read_text())
        monitors = [MonitorInfo.from_dict(d) for d in data]
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return monitors or None


def install(path: Path) -> None:
    """Answer Screen's monitor queries from ``path`` while it holds a valid list."""
    from utils.screen import Screen

    real_monitors = Screen.get_monitors
    real_bbox = Screen.get_virtual_bbox
    real_size = Screen.get_size

    def get_monitors(cls):
        return read_simulated(path) or real_monitors()

    def get_virtual_bbox(cls):
        monitors = read_simulated(path)
        if not monitors:
            return real_bbox()
        return (
            min(m.min_x for m in monitors),
            min(m.min_y for m in monitors),
            max(m.max_x for m in monitors),
            max(m.max_y for m in monitors),
        )

    def get_size(cls):
        monitors = read_simulated(path)
        if not monitors:
            return real_size()
        primary = next((m for m in monitors if m.is_primary), monitors[0])
        return primary.max_x - primary.min_x, primary.max_y - primary.min_y

    Screen.get_monitors = classmethod(get_monitors)
    Screen.get_virtual_bbox = classmethod(get_virtual_bbox)
    Screen.get_size = classmethod(get_size)


def _describe(monitors: list[dict]) -> str:
    return "\n".join(
        f"  #{d['monitor_id']}{' (primary)' if d.get('is_primary') else ''}: "
        f"{d['max_x'] - d['min_x']}x{d['max_y'] - d['min_y']}"
        f"{d['min_x']:+d}{d['min_y']:+d}"
        for d in monitors
    )


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    path = sim_path()
    if cmd == "set":
        if not rest:
            print("set needs at least one monitor", file=sys.stderr)
            return 2
        try:
            monitors = parse_specs(rest)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        # Write then rename: the daemon never reads half a file.
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(monitors, indent=2))
        tmp.replace(path)
        print(f"{path}: the daemon sees it within ~2 s\n{_describe(monitors)}")
        return 0
    if cmd == "show":
        if not path.exists():
            print(f"{path}: absent, the real monitors are used")
            return 0
        try:
            print(f"{path}:\n{_describe(json.loads(path.read_text()))}")
        except (ValueError, KeyError) as e:
            print(f"{path}: invalid ({e}), the real monitors are used")
        return 0
    if cmd == "clear":
        path.unlink(missing_ok=True)
        print(f"{path}: removed, back to the real monitors")
        return 0
    if cmd == "run":
        sys.path.insert(0, str(SRC))
        install(path)
        print(f"Simulated monitors from {path} (absent: real monitors)", flush=True)
        import launcher

        sys.argv = [str(SRC / "launcher.py"), *rest]
        launcher.main()
        return 0
    print(f"unknown command {cmd!r}: run, set, show, clear", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
