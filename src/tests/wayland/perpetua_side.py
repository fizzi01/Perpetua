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

"""Perpetua's own code against a live portal, one process per daemon run.

The app id is registered per D-Bus connection, so every "daemon start" is a
fresh process. Prints one JSON object on stdout.

    python perpetua_side.py connect [--consent-timeout S] [--move]
    python perpetua_side.py capture [--edge right] [--duration S]
    python perpetua_side.py probe

``capture`` prints ``READY`` once the InputCapture session is armed, so the
caller can start pushing the pointer.
"""

import argparse
import json
import sys
import time


def _probe() -> dict:
    from input import _platform, _portal
    from input.mouse import backend

    return {
        "versions": _platform.portal_versions(),
        "backend": backend.BACKEND,
        "registered": _portal._registered,
    }


def _connect(consent_timeout: float, move: bool) -> dict:
    # Importing the backend runs the production selection, portal probe first.
    from input.mouse import backend
    from input.mouse.backend import _libei
    from input._portal import REMOTE_DESKTOP, token_store

    link = _libei.remote_desktop_link()
    link.CONSENT_TIMEOUT = consent_timeout
    consent, denied = [], []
    link.add_consent_listener(consent.append)
    link.add_failure_listener(denied.append)

    controller = _libei.MouseController()  # opens the session in the background
    deadline = time.monotonic() + consent_timeout + 60
    while time.monotonic() < deadline and link.state not in (
        _libei._LinkState.ACTIVE,
        _libei._LinkState.DENIED,
    ):
        # As incoming moves do in the daemon: a due retry starts here.
        link.connection()
        time.sleep(0.05)

    regions = _libei.remote_desktop_regions()
    if move and link.state is _libei._LinkState.ACTIVE:
        controller.position = (123, 456)
        controller.position = (500, 300)
        controller.move(7, -3)
        controller.press(_libei.Button.left)
        controller.release(_libei.Button.left)
        time.sleep(0.5)  # the EIS server records asynchronously

    from input import _portal

    result = {
        "registered": _portal._registered,
        "backend": backend.BACKEND,
        "state": link.state.value,
        "denied": denied,
        "consent": consent,
        "regions": [list(r) for r in regions],
        "token": token_store().load(REMOTE_DESKTOP, None),
        "token_file": token_store().path,
    }
    _libei.shutdown_connection()
    return result


def _capture(edge: str, duration: float) -> dict:
    from input.mouse import backend
    from input.mouse.backend import _libei

    events, states = [], []
    listener = _libei.MouseListener(
        on_move=lambda dx, dy: events.append(["move", dx, dy]),
        on_click=lambda button, pressed: events.append(["click", str(button), pressed]),
        on_barrier=lambda e, x, y: events.append(["barrier", e, x, y]),
        on_state=lambda healthy, reason: states.append([healthy, reason]),
    )
    listener.start()
    # A client connecting on that edge: the production trigger for capture.
    listener.update_clients({edge: True}, requested=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not listener._has_session:
        time.sleep(0.05)
    ready = listener._has_session
    print("READY" if ready else "NOT_READY", flush=True)
    if ready:
        time.sleep(duration)
    listener.stop()
    return {
        "backend": backend.BACKEND,
        "ready": ready,
        "events": events,
        "states": states,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("connect")
    c.add_argument("--consent-timeout", type=float, default=20.0)
    c.add_argument("--move", action="store_true")
    k = sub.add_parser("capture")
    k.add_argument("--edge", default="right")
    k.add_argument("--duration", type=float, default=6.0)
    sub.add_parser("probe")
    args = parser.parse_args()

    if args.cmd == "probe":
        out = _probe()
    elif args.cmd == "capture":
        out = _capture(args.edge, args.duration)
    else:
        out = _connect(args.consent_timeout, args.move)
    print("RESULT " + json.dumps(out), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
