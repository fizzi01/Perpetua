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
"""No test may reach the real input of the machine it runs on.

A test that drives a backend without patching its OS calls moves the real
cursor, posts real keys or rewrites the clipboard. With a Perpetua daemon
running on the same machine that input goes live: a test once posted a mouse
event at the top-left corner and the running server crossed to its client.

Every call in ``REAL_INPUT`` is replaced, for the whole session, by a recorder
that does nothing, and a test that reached one fails naming it. A test that
patches the call itself replaces the recorder for its own duration.
"""

import ctypes
import importlib
import sys
from typing import Any
from unittest.mock import MagicMock

import pytest

#: Per platform, every ``(module, attribute)`` whose call reaches real input.
#: A dotted attribute names a method of a class in that module.
REAL_INPUT: dict[str, tuple[tuple[str, str], ...]] = {
    "darwin": (
        ("input.mouse._darwin", "CGWarpMouseCursorPosition"),
        ("input.mouse._darwin", "CGEventPost"),
        ("input.mouse._darwin", "CGDisplayHideCursor"),
        ("input.mouse._darwin", "CGDisplayShowCursor"),
        ("input.mouse._darwin", "CGAssociateMouseAndMouseCursorPosition"),
        ("input.mouse._darwin", "CGSetLocalEventsSuppressionInterval"),
        ("input.keyboard.backend._quartz", "CGEventPost"),
        ("input.clipboard._base", "copy"),
        ("input.clipboard._base", "paste"),
        ("input.clipboard._base", "paste_paths"),
        ("pynput.mouse._darwin", "Controller._position_set"),
        ("pynput.mouse._darwin", "Controller._press"),
        ("pynput.mouse._darwin", "Controller._release"),
        ("pynput.mouse._darwin", "Controller._scroll"),
        ("pynput.keyboard._darwin", "Controller._handle"),
        ("pynput._util", "AbstractListener.start"),
    ),
}

#: Per platform, the shared libraries whose handles reach input directly
#: (HID posts, window-server connection properties), loaded through ctypes.
REAL_INPUT_LIBRARIES: dict[str, tuple[str, ...]] = {
    "darwin": ("IOKit", "CoreGraphics"),
}


class RealInputGuard:
    """Replaces calls that reach real input with recorders, and says who called."""

    def __init__(self, calls, libraries):
        self._calls = calls
        self._libraries = libraries
        self._saved: list[tuple[Any, str, Any]] = []
        self.reached: list[str] = []

    def _recorder(self, label: str):
        def record(*args, **kwargs):
            self.reached.append(label)

        return record

    def _library_loader(self, load):
        def guarded(name, *args, **kwargs):
            if not any(lib in str(name) for lib in self._libraries):
                return load(name, *args, **kwargs)
            self.reached.append(f"ctypes.CDLL({name})")
            return MagicMock(name=str(name))

        return guarded

    def _replace(self, owner: Any, name: str, replacement: Any) -> None:
        # An inherited method is shadowed on ``owner`` and removed again on exit.
        self._saved.append((owner, name, vars(owner).get(name, _INHERITED)))
        setattr(owner, name, replacement)

    def __enter__(self) -> "RealInputGuard":
        for module, attribute in self._calls:
            owner: Any = importlib.import_module(module)
            *path, name = attribute.split(".")
            for part in path:
                owner = getattr(owner, part)
            # An entry that no longer resolves means this table is out of date.
            if not hasattr(owner, name):
                raise LookupError(f"REAL_INPUT: {module}.{attribute} does not exist")
            self._replace(owner, name, self._recorder(f"{module}.{attribute}"))
        if self._libraries:
            self._replace(ctypes, "CDLL", self._library_loader(ctypes.CDLL))
        return self

    def __exit__(self, *exc) -> None:
        for owner, name, original in reversed(self._saved):
            if original is _INHERITED:
                delattr(owner, name)
            else:
                setattr(owner, name, original)
        self._saved.clear()


_INHERITED = object()


@pytest.fixture(scope="session", autouse=True)
def _real_input_guard():
    with RealInputGuard(
        REAL_INPUT.get(sys.platform, ()), REAL_INPUT_LIBRARIES.get(sys.platform, ())
    ) as guard:
        yield guard


@pytest.fixture(autouse=True)
def _no_real_input(_real_input_guard):
    _real_input_guard.reached.clear()
    yield
    if _real_input_guard.reached:
        pytest.fail(
            "this test reached real input through "
            f"{sorted(set(_real_input_guard.reached))}: patch those calls",
            pytrace=False,
        )
