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

Simulated client, on this same machine, for a server started as usual:

    python scripts/simulate_monitors.py client [NAME] [--server HOST[:PORT]] [--verbose]
    python scripts/simulate_monitors.py set --client NAME 1920x1080 2560x1440

``client`` runs a second, real daemon in client mode (default NAME ``sim``,
server ``127.0.0.1`` on the default port) with its own config dir, device
identity, trust store and command socket under ``<tmp>/perpetua_sim_clients/
NAME``, so it pairs and is approved like any other machine. The first time it
asks for the OTP the server GUI shows; the pairing is kept for later runs.
Its monitors come from ``monitors.json`` in that directory (default one
1920x1080), changed with ``set/show/clear --client NAME``. Nothing reaches the
OS: the cursor is virtual and clamped to the simulated monitors, so crossing
into the client and back works; keys and clicks are printed; the clipboard is
a no-op. ``--verbose`` logs to the terminal instead of ``daemon.log``.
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


# Last parse per file, keyed by mtime: the simulated client's pointer asks on
# every move.
_read_cache: dict[Path, tuple[int, Optional[list]]] = {}


def read_simulated(path: Path) -> Optional[list]:
    """The simulated MonitorInfo list, or None to use the real monitors."""
    from model.monitor import MonitorInfo

    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    cached = _read_cache.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        data = json.loads(path.read_text())
        monitors = [MonitorInfo.from_dict(d) for d in data] or None
    except (OSError, ValueError, TypeError, KeyError):
        monitors = None
    _read_cache[path] = (mtime, monitors)
    return monitors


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


def client_dir(name: str) -> Path:
    """Config, identity, trust, log and monitors of the simulated client ``name``."""
    return Path(tempfile.gettempdir()) / "perpetua_sim_clients" / name


class VirtualPointer:
    """pynput-like mouse that moves a cursor over the simulated monitors.

    Like an OS cursor it never leaves the desktop: a move that would end
    outside every monitor is clamped to the monitor it started on, a warp to
    the nearest monitor. So edge detection and the return to the server run
    as on a real client.
    """

    def __init__(self, name: str):
        self._name = name
        self._source = None
        self._layout = None
        self._monitor_id = None
        self.x, self.y = self._centre()

    def _current_layout(self):
        from utils.screen import Screen
        from utils.screen._monitor import MonitorLayout

        monitors = Screen.get_monitors()
        if monitors is not self._source:
            self._source = monitors
            self._layout = MonitorLayout(monitors=tuple(monitors))
        return self._layout

    def _centre(self) -> tuple[float, float]:
        layout = self._current_layout()
        primary = next((m for m in layout.monitors if m.is_primary), None)
        m = primary or layout.monitors[0]
        return (m.min_x + m.max_x) / 2, (m.min_y + m.max_y) / 2

    @staticmethod
    def _clamp(m, x: float, y: float) -> tuple[float, float]:
        return max(m.min_x, min(x, m.max_x - 1)), max(m.min_y, min(y, m.max_y - 1))

    def _set(self, x: float, y: float, home) -> None:
        layout = self._current_layout()
        if layout.find_monitor_at(x, y) is None:
            m = home or layout.nearest_monitor(x, y)
            x, y = self._clamp(m, x, y)
        self.x, self.y = x, y
        m = layout.find_monitor_at(x, y)
        if m is not None and m.monitor_id != self._monitor_id:
            self._monitor_id = m.monitor_id
            print(
                f"[{self._name}] cursor on monitor #{m.monitor_id} at ({x:.0f}, {y:.0f})",
                flush=True,
            )

    @property
    def position(self) -> tuple[float, float]:
        return self.x, self.y

    @position.setter
    def position(self, value) -> None:
        self._set(float(value[0]), float(value[1]), None)

    def move(self, dx: int, dy: int) -> None:
        home = self._current_layout().find_monitor_at(self.x, self.y)
        self._set(self.x + dx, self.y + dy, home)

    def press(self, button) -> None:
        print(
            f"[{self._name}] press {getattr(button, 'name', button)} at ({self.x:.0f}, {self.y:.0f})",
            flush=True,
        )

    def release(self, button) -> None:
        pass

    def scroll(self, dx: int, dy: int) -> None:
        pass


class _KeyPrinter:
    """pynput-like keyboard that prints instead of typing."""

    def __init__(self, name: str):
        self._name = name

    def press(self, key) -> None:
        print(f"[{self._name}] key {key}", flush=True)

    def release(self, key) -> None:
        pass


class _NullClipboard:
    """Clipboard backend that never touches the real clipboard."""

    def __init__(self, on_change=None, content_types=None, **_kw):
        self._listening = False

    def is_listening(self) -> bool:
        return self._listening

    async def start(self):
        self._listening = True

    async def stop(self):
        self._listening = False

    async def set_clipboard(self, content) -> bool:
        return True


def install_client(name: str) -> None:
    """Make the client service drive the virtual devices and ask for the OTP here.

    The client shares this machine with the server, so it must not inject
    into the real cursor, keyboard or clipboard.
    """
    import asyncio
    import functools
    import threading

    import service.client as client_mod
    from event.notification import OtpNeededEvent
    from input.clipboard._base import ClipboardListener
    from input.keyboard._base import ClientKeyboardController
    from input.mouse._base import ClientMouseController

    class SimMouseController(ClientMouseController):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._controller = VirtualPointer(name)

    class SimKeyboardController(ClientKeyboardController):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._controller = _KeyPrinter(name)

    # Nothing reaches the OS, so no input permission is needed either.
    import daemon as daemon_mod

    daemon_mod.Daemon._current_missing_permissions = lambda self, checker: []
    daemon_mod.Daemon._start_permission_watchdog = lambda self: None

    client_mod.ClientMouseController = SimMouseController
    client_mod.ClientKeyboardController = SimKeyboardController
    client_mod.ClipboardListener = functools.partial(
        ClipboardListener, clipboard=_NullClipboard
    )

    real_notify = client_mod.Client._send_notification

    def ask_otp(client, loop) -> None:
        while True:
            otp = input(f"[{name}] OTP shown by the server GUI: ").strip()
            done = asyncio.run_coroutine_threadsafe(client.set_otp(otp), loop)
            if done.result():
                return
            print(
                f"[{name}] not accepted: 6 digits, and only while pairing", flush=True
            )

    async def send_notification(self, event) -> None:
        if isinstance(event, OtpNeededEvent) and event.data.get("needed"):
            loop = asyncio.get_running_loop()
            threading.Thread(target=ask_otp, args=(self, loop), daemon=True).start()
        await real_notify(self, event)

    client_mod.Client._send_notification = send_notification


def write_client_config(cfg_dir: Path, name: str, host: str, port: int) -> None:
    """Point the simulated client at the server; its name is the label the server shows."""
    import asyncio

    from config import ApplicationConfig, ClientConfig

    app = ApplicationConfig(auto_init=False)
    app.set_save_path(str(cfg_dir))
    config = ClientConfig(app)
    config.sync_load()
    config.set_server_connection(host=host, port=port)
    config.set_hostname(name)
    asyncio.run(config.save())


def run_client(name: str, server: str, verbose: bool) -> int:
    from config import ApplicationConfig

    base = client_dir(name)
    cfg_dir = base / "config"
    monitors = base / "monitors.json"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    if read_simulated(monitors) is None:
        write_monitors(monitors, parse_specs(["1920x1080"]))

    host, _, port = server.rpartition(":") if ":" in server else (server, "", "")
    port = int(port) if port else ApplicationConfig.DEFAULT_PORT
    write_client_config(cfg_dir, name, host, port)

    install(monitors)
    install_client(name)
    # Its own command socket, so the real daemon and its GUI are untouched.
    socket = "127.0.0.1:55662" if sys.platform == "win32" else str(base / "daemon.sock")
    argv = ["--config-dir", str(cfg_dir), "--socket", socket, "--client"]
    if verbose:
        argv.append("--log-terminal")
    print(
        f"[{name}] simulated client of {host}:{port}\n"
        f"  state:    {base}\n"
        f"  monitors:\n{_describe(json.loads(monitors.read_text()))}\n"
        f"  change:   {Path(sys.argv[0]).name} set --client {name} 1920x1080 ...\n"
        f"  log:      {'terminal' if verbose else 'daemon.log under ' + str(base)}",
        flush=True,
    )
    import asyncio
    import socket as _socket
    import time

    import daemon

    # A client that starts with the server down gives up and waits for its
    # GUI, which this one has not.
    waiting = False
    sys.argv = ["daemon.py", *argv]
    try:
        while True:
            try:
                _socket.create_connection((host, port), timeout=1).close()
                break
            except OSError:
                if not waiting:
                    print(
                        f"[{name}] waiting for the server on {host}:{port}...",
                        flush=True,
                    )
                    waiting = True
                time.sleep(1)
        asyncio.run(daemon.main())
    except KeyboardInterrupt:
        pass
    return 0


def write_monitors(path: Path, monitors: list[dict]) -> None:
    # Write then rename: the daemon never reads half a file.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(monitors, indent=2))
    tmp.replace(path)


def _describe(monitors: list[dict]) -> str:
    return "\n".join(
        f"  #{d['monitor_id']}{' (primary)' if d.get('is_primary') else ''}: "
        f"{d['max_x'] - d['min_x']}x{d['max_y'] - d['min_y']}"
        f"{d['min_x']:+d}{d['min_y']:+d}"
        for d in monitors
    )


def _take_option(args: list[str], flag: str) -> tuple[Optional[str], list[str]]:
    """``flag VALUE`` removed from ``args``: (VALUE or None, the rest)."""
    if flag not in args:
        return None, args
    i = args.index(flag)
    if i + 1 >= len(args):
        raise ValueError(f"{flag} needs a value")
    return args[i + 1], args[:i] + args[i + 2 :]


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    try:
        if cmd == "client":
            server, rest = _take_option(rest, "--server")
            verbose = "--verbose" in rest
            rest = [a for a in rest if a != "--verbose"]
            if len(rest) > 1 or (rest and rest[0].startswith("-")):
                raise ValueError(f"client takes one NAME, got {rest}")
            sys.path.insert(0, str(SRC))
            return run_client(
                rest[0] if rest else "sim", server or "127.0.0.1", verbose
            )
        name, rest = _take_option(rest, "--client")
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    path = client_dir(name) / "monitors.json" if name else sim_path()
    if cmd == "set":
        if not rest:
            print("set needs at least one monitor", file=sys.stderr)
            return 2
        try:
            monitors = parse_specs(rest)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        write_monitors(path, monitors)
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
    print(f"unknown command {cmd!r}: run, client, set, show, clear", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
