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


#: The edges a point sits on: ``(LEFT | RIGHT | None, TOP | BOTTOM | None)``.
EdgePair = tuple[Optional[Edge], Optional[Edge]]


def _edges_at(monitor, x: float, y: float, counts) -> EdgePair:
    """Edges of ``monitor`` the point sits on, filtered by ``counts(edge, at)``.

    "On" means on the inner edge pixel, still inside: ``x <= min_x`` or
    ``x >= max_x - 1``, since a monitor covers ``[min, max)``.
    """
    x_edge = None
    if x <= monitor.min_x and counts(Edge.LEFT, y):
        x_edge = Edge.LEFT
    elif x >= monitor.max_x - 1 and counts(Edge.RIGHT, y):
        x_edge = Edge.RIGHT
    y_edge = None
    if y <= monitor.min_y and counts(Edge.TOP, x):
        y_edge = Edge.TOP
    elif y >= monitor.max_y - 1 and counts(Edge.BOTTOM, x):
        y_edge = Edge.BOTTOM
    return x_edge, y_edge


def _heads_into(movement_history, edge: Edge, direction_ratio: float) -> bool:
    """Whether enough recent steps point out through ``edge``."""
    pairs = len(movement_history) - 1
    if pairs < 1:
        return False
    axis = 0 if edge in (Edge.LEFT, Edge.RIGHT) else 1
    sign = edge.outward[axis]
    agreements = sum(
        1
        for i in range(pairs)
        if (movement_history[i + 1][axis] - movement_history[i][axis]) * sign > 0
    )
    return agreements >= int(pairs * direction_ratio)


class EdgeDetector:
    """Decides which edge, if any, the cursor is leaving through.

    Two steps. A *source* lists the edges the cursor sits on: ``outer_edges``
    (a layout's outer edges, where a neighbouring monitor closes an edge) or
    ``monitor_edges`` (every edge of one monitor). A *decision* picks the
    one being left: ``voted_edge`` from the position history, ``pushed_edge``
    from the device delta. The horizontal edge wins in a corner.
    """

    @staticmethod
    def outer_edges(layout, x: float, y: float) -> EdgePair:
        """Edges of the layout's monitor nearest ``(x, y)`` with no neighbour."""
        monitor = layout.nearest_monitor(x, y)
        if monitor is None:
            return None, None
        return _edges_at(
            monitor, x, y, lambda edge, at: not layout.has_neighbor(monitor, edge, at)
        )

    @staticmethod
    def monitor_edges(monitor, x: float, y: float) -> EdgePair:
        """Every edge of ``monitor`` the point sits on, neighbours ignored."""
        if monitor is None:
            return None, None
        return _edges_at(monitor, x, y, lambda edge, at: True)

    @staticmethod
    def voted_edge(
        movement_history, edges: EdgePair, direction_ratio: float = 0.85
    ) -> Optional[Edge]:
        """The edge most recent steps of the history head out through."""
        for edge in edges:
            if edge is not None and _heads_into(
                movement_history, edge, direction_ratio
            ):
                return edge
        return None

    @staticmethod
    def pushed_edge(edges: EdgePair, dx: float, dy: float) -> Optional[Edge]:
        """The edge the device delta pushes out through.

        Where the OS clamps the cursor at a bound the position stops moving
        and the history can't vote any more; the delta still shows the push.
        """
        for edge in edges:
            if edge is not None and dx * edge.outward[0] + dy * edge.outward[1] > 0:
                return edge
        return None

    @staticmethod
    def is_at_edge(
        movement_history: deque | list,
        x: float,
        y: float,
        layout,
        is_dragging: bool,
        direction_ratio: float = 0.85,
    ) -> Optional[Edge]:
        """The outer edge of ``layout`` the history votes for; never on a drag."""
        if is_dragging:
            return None
        return EdgeDetector.voted_edge(
            movement_history, EdgeDetector.outer_edges(layout, x, y), direction_ratio
        )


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
