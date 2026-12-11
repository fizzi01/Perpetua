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

import inspect
from typing import Optional
import enum
from collections import deque

from model.geometry import Edge


class ButtonMapping(enum.Enum):
    """Cross-platform mouse buttons remapped to a stable set."""

    unknown = 0
    left = 1
    middle = 2
    right = 3


def _check_direction(
    movement_history,
    axis: int,
    sign: int,
    direction_ratio: float,
) -> bool:
    """``True`` if recent movement consistently points along ``axis`` in ``sign``."""
    pairs = len(movement_history) - 1
    if pairs < 1:
        return False
    min_agreements = int(pairs * direction_ratio)
    agreements = 0
    for i in range(pairs):
        if (movement_history[i + 1][axis] - movement_history[i][axis]) * sign > 0:
            agreements += 1
    return agreements >= min_agreements


class EdgeDetector:
    """Detects when the cursor leaves a :class:`utils.screen.MonitorLayout`.

    Edges are per monitor: an edge counts only if no neighbouring monitor
    abuts it at the cursor's other coordinate.
    """

    @staticmethod
    def is_at_edge(
        movement_history: deque | list,
        x: float | int,
        y: float | int,
        layout,
        is_dragging: bool,
        direction_ratio: float = 0.85,
    ) -> Optional[Edge]:
        """The outer edge the cursor is on and the recent history heads into."""
        if is_dragging or len(movement_history) < 2:
            return None
        return EdgeDetector._is_at_edge_layout(
            movement_history, x, y, layout, direction_ratio
        )

    @staticmethod
    def outer_edges(layout, x: float | int, y: float | int):
        """Outer edges of the monitor under ``(x, y)`` that the point sits on.

        Returns ``(x_edge, y_edge)``. An edge counts only if no neighbouring
        monitor abuts it at the point's other coordinate.
        """
        # Cursor may sit in a dead zone (L-shaped layout) or just shy of
        # a monitor edge — snap to the closest monitor.
        monitor = layout.find_monitor_at(x, y)
        if monitor is None:
            best = None
            best_dist = None
            for m in layout.monitors:
                cx = max(m.min_x, min(x, m.max_x - 1))
                cy = max(m.min_y, min(y, m.max_y - 1))
                dist = (cx - x) ** 2 + (cy - y) ** 2
                if best_dist is None or dist < best_dist:
                    best = m
                    best_dist = dist
            monitor = best
        if monitor is None:
            return None, None

        x_edge = None
        if x <= monitor.min_x and not layout.has_neighbor(monitor, Edge.LEFT, y):
            x_edge = Edge.LEFT
        elif x >= monitor.max_x - 1 and not layout.has_neighbor(monitor, Edge.RIGHT, y):
            x_edge = Edge.RIGHT

        y_edge = None
        if y <= monitor.min_y and not layout.has_neighbor(monitor, Edge.TOP, x):
            y_edge = Edge.TOP
        elif y >= monitor.max_y - 1 and not layout.has_neighbor(
            monitor, Edge.BOTTOM, x
        ):
            y_edge = Edge.BOTTOM
        return x_edge, y_edge

    @staticmethod
    def _is_at_edge_layout(
        movement_history,
        x: float | int,
        y: float | int,
        layout,
        direction_ratio: float,
    ) -> Optional[Edge]:
        """Per-monitor variant of :meth:`is_at_edge` for MonitorLayout."""
        x_edge, y_edge = EdgeDetector.outer_edges(layout, x, y)
        if x_edge is not None and _check_direction(
            movement_history, 0, x_edge.outward[0], direction_ratio
        ):
            return x_edge
        if y_edge is not None and _check_direction(
            movement_history, 1, y_edge.outward[1], direction_ratio
        ):
            return y_edge
        return None

    @staticmethod
    def pushed_edge(
        x: float | int, y: float | int, dx: float, dy: float, layout
    ) -> Optional[Edge]:
        """The outer edge a cursor held on its bound is pushed against.

        The OS clamps the position at a bound, so the position history stalls
        there; the device delta still shows the user pushing on. Same edge
        rules as :meth:`is_at_edge`, horizontal edge first.
        """
        x_edge, y_edge = EdgeDetector.outer_edges(layout, x, y)
        if x_edge is not None and dx * x_edge.outward[0] > 0:
            return x_edge
        if y_edge is not None and dy * y_edge.outward[1] > 0:
            return y_edge
        return None


def _wrap(f, args):
    """Wrap ``f`` to accept exactly ``args`` arguments (no-op when ``f`` is None)."""
    if f is None:
        return lambda *a: None
    else:
        argspec = inspect.getfullargspec(f)
        actual = len(inspect.signature(f).parameters)
        defaults = len(argspec.defaults) if argspec.defaults else 0
        if actual - defaults > args:
            raise ValueError(f)
        elif actual >= args or argspec.varargs is not None:
            return f
        else:
            return lambda *a: f(*a[:actual])
