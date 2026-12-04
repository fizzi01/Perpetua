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
"""Box geometry shared by server monitors and client placements (server workspace coordinates)."""

from enum import StrEnum
from typing import Iterable, Optional, Protocol

#: Gap still counted as a shared edge (rounding between scaled displays).
ABUTMENT_TOLERANCE_PX = 2


class Edge(StrEnum):
    """A side of a box. The values are the strings used on the wire."""

    LEFT = "left"
    RIGHT = "right"
    TOP = "top"
    BOTTOM = "bottom"

    @classmethod
    def parse(cls, value: object) -> "Optional[Edge]":
        """The edge named by ``value``, or None when it names none."""
        try:
            return cls(value)
        except ValueError:
            return None

    @property
    def opposite(self) -> "Edge":
        return _OPPOSITE[self]

    @property
    def outward(self) -> tuple[int, int]:
        """Unit vector pointing out of the box through this side."""
        return _OUTWARD[self]

    @property
    def vertical(self) -> bool:
        """True for LEFT and RIGHT: the side runs along y."""
        return self is Edge.LEFT or self is Edge.RIGHT


_OPPOSITE = {
    Edge.LEFT: Edge.RIGHT,
    Edge.RIGHT: Edge.LEFT,
    Edge.TOP: Edge.BOTTOM,
    Edge.BOTTOM: Edge.TOP,
}
_OUTWARD = {
    Edge.LEFT: (-1, 0),
    Edge.RIGHT: (1, 0),
    Edge.TOP: (0, -1),
    Edge.BOTTOM: (0, 1),
}


class Bounds(Protocol):
    """Anything with a box: a monitor or a placement."""

    @property
    def min_x(self) -> int: ...
    @property
    def min_y(self) -> int: ...
    @property
    def max_x(self) -> int: ...
    @property
    def max_y(self) -> int: ...


def touching_sides(
    a: Bounds, b: Bounds, tolerance: int = ABUTMENT_TOLERANCE_PX
) -> list[Edge]:
    """Sides of ``a`` lying on a side of ``b``, whether or not the two stretches meet."""
    gaps = (
        (Edge.LEFT, a.min_x - b.max_x),
        (Edge.RIGHT, a.max_x - b.min_x),
        (Edge.TOP, a.min_y - b.max_y),
        (Edge.BOTTOM, a.max_y - b.min_y),
    )
    return [edge for edge, gap in gaps if abs(gap) <= tolerance]


def stretch(a: Bounds, b: Bounds, edge: Edge) -> tuple[int, int]:
    """Common stretch of ``a`` and ``b`` along ``edge``; empty when start >= end."""
    if edge.vertical:
        return max(a.min_y, b.min_y), min(a.max_y, b.max_y)
    return max(a.min_x, b.min_x), min(a.max_x, b.max_x)


def shared_edges(
    a: Bounds, b: Bounds, tolerance: int = ABUTMENT_TOLERANCE_PX
) -> list[tuple[Edge, int, int]]:
    """Sides of ``a`` that touch ``b``, each with the shared stretch ``[start, end)``."""
    out = []
    for edge in touching_sides(a, b, tolerance):
        start, end = stretch(a, b, edge)
        if end > start:
            out.append((edge, start, end))
    return out


def bounding_box(items: Iterable[Bounds]) -> tuple[int, int, int, int]:
    """Union box of ``items``, or ``(0, 0, 0, 0)`` when empty."""
    items = list(items)
    if not items:
        return 0, 0, 0, 0
    return (
        min(i.min_x for i in items),
        min(i.min_y for i in items),
        max(i.max_x for i in items),
        max(i.max_y for i in items),
    )


class BoxMixin:
    """Box predicates shared by MonitorInfo and Placement."""

    min_x: int
    min_y: int
    max_x: int
    max_y: int

    def overlaps(self, other: Bounds) -> bool:
        return (
            self.min_x < other.max_x
            and other.min_x < self.max_x
            and self.min_y < other.max_y
            and other.min_y < self.max_y
        )

    def abuts(self, other: Bounds) -> bool:
        """Shares an edge with ``other``: the same test that yields a warp or an edge binding."""
        return bool(shared_edges(self, other))
