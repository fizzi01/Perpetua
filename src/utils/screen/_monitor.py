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
"""Multi-monitor data model used by the mouse listener and edge detector."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Iterable, Optional, Sequence

from model.geometry import (
    ABUTMENT_TOLERANCE_PX,
    Bounds,
    Edge,
    bounding_box,
    shared_edges,
    stretch,
    touching_sides,
)
from model.monitor import MonitorInfo
from model.placement import Placement
from utils.logging import get_logger

_logger = get_logger(__name__)


def _gap(monitor: Bounds, m: Bounds, edge: Edge) -> int:
    """How far ``m`` lies beyond ``edge`` of ``monitor``; negative when it is not beyond it."""
    if edge is Edge.LEFT:
        return monitor.min_x - m.max_x
    if edge is Edge.RIGHT:
        return m.min_x - monitor.max_x
    if edge is Edge.TOP:
        return monitor.min_y - m.max_y
    return m.min_y - monitor.max_y


@dataclass(frozen=True)
class MonitorLayout:
    """Aggregate of the connected displays.

    Edge routing is driven by the EdgeBinding cache on the mouse
    listener, not stored here.
    """

    monitors: tuple[MonitorInfo, ...] = field(default_factory=tuple)
    # (monitor_id, edge) -> stretches along that edge where another monitor sits right beyond it.
    _neighbors: dict = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        index = {}
        for monitor in self.monitors:
            for edge in Edge:
                index[(monitor.monitor_id, edge)] = [
                    (m.min_y, m.max_y) if edge.vertical else (m.min_x, m.max_x)
                    for m in self.monitors
                    if m.monitor_id != monitor.monitor_id
                    and 0 <= _gap(monitor, m, edge) <= ABUTMENT_TOLERANCE_PX
                ]
        object.__setattr__(self, "_neighbors", index)

    @classmethod
    def from_bboxes(
        cls,
        bboxes: Iterable[tuple[int, int, int, int]],
        primary_index: Optional[int] = None,
    ) -> "MonitorLayout":
        monitors: list[MonitorInfo] = []
        for idx, (min_x, min_y, max_x, max_y) in enumerate(bboxes):
            monitors.append(
                MonitorInfo(
                    monitor_id=idx,
                    min_x=int(min_x),
                    min_y=int(min_y),
                    max_x=int(max_x),
                    max_y=int(max_y),
                    is_primary=(
                        idx == 0 if primary_index is None else idx == primary_index
                    ),
                )
            )
        return cls(monitors=tuple(monitors))

    @property
    def virtual_bbox(self) -> tuple[int, int, int, int]:
        """Union rect of every monitor, or ``(0, 0, 0, 0)`` if empty."""
        return bounding_box(self.monitors)

    def find_monitor_at(self, x: float, y: float) -> Optional[MonitorInfo]:
        for m in self.monitors:
            if m.contains(x, y):
                return m
        return None

    def nearest_monitor(self, x: float, y: float) -> Optional[MonitorInfo]:
        hit = self.find_monitor_at(x, y)
        if hit is not None or not self.monitors:
            return hit
        best: Optional[MonitorInfo] = None
        best_dist: Optional[float] = None
        for m in self.monitors:
            cx = max(m.min_x, min(x, m.max_x - 1))
            cy = max(m.min_y, min(y, m.max_y - 1))
            d = (cx - x) ** 2 + (cy - y) ** 2
            if best_dist is None or d < best_dist:
                best, best_dist = m, d
        return best

    def has_neighbor(self, monitor: MonitorInfo, edge: Edge, at: float) -> bool:
        """Another monitor sits right beyond ``edge`` of ``monitor`` at ``at`` along it (hot path: a lookup)."""
        for lo, hi in self._neighbors.get((monitor.monitor_id, edge), ()):
            if lo <= at < hi:
                return True
        return False


@dataclass(frozen=True)
class LayoutSlot:
    """A reservable slice of one server-monitor edge.

    Slots carry a normalised segment range along the edge's secondary
    axis (Y for LEFT/RIGHT, X for TOP/BOTTOM) so a single edge can be
    split across multiple clients. ``LayoutValidator`` enforces that
    no two slots in a layout overlap.
    """

    monitor_id: int
    edge: Edge
    segment_start: float = 0.0
    segment_end: float = 1.0

    def __post_init__(self) -> None:
        if not (0.0 <= self.segment_start < self.segment_end <= 1.0):
            raise ValueError(
                f"LayoutSlot segment must satisfy 0 <= start < end <= 1, "
                f"got start={self.segment_start}, end={self.segment_end}"
            )

    def is_full_edge(self) -> bool:
        return self.segment_start == 0.0 and self.segment_end == 1.0

    def overlaps(self, other: "LayoutSlot") -> bool:
        # Touching at a single point (end == other.start) counts as
        # disjoint so a clean split at 0.5 is allowed.
        if self.monitor_id != other.monitor_id or self.edge != other.edge:
            return False
        return not (
            self.segment_end <= other.segment_start
            or other.segment_end <= self.segment_start
        )

    def contains_secondary(self, axis_norm: float) -> bool:
        return self.segment_start <= axis_norm < self.segment_end

    def to_dict(self) -> dict:
        return {
            "monitor_id": self.monitor_id,
            "edge": self.edge.value,
            "segment_start": self.segment_start,
            "segment_end": self.segment_end,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LayoutSlot":
        return cls(
            monitor_id=int(data["monitor_id"]),
            edge=Edge(data["edge"]),
            segment_start=float(data.get("segment_start", 0.0)),
            segment_end=float(data.get("segment_end", 1.0)),
        )


@dataclass(frozen=True)
class LayoutBinding:
    """Pairs a server-side LayoutSlot with a target client (optionally pinned to a client monitor)."""

    slot: LayoutSlot
    client_uid: str
    client_monitor_id: Optional[int] = None

    def to_dict(self) -> dict:
        return {
            "slot": self.slot.to_dict(),
            "client_uid": self.client_uid,
            "client_monitor_id": self.client_monitor_id,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LayoutBinding":
        return cls(
            slot=LayoutSlot.from_dict(data["slot"]),
            client_uid=str(data["client_uid"]),
            client_monitor_id=data.get("client_monitor_id"),
        )


@dataclass
class LayoutValidator:
    """Validates the no-overlap invariant on a list of bindings."""

    known_monitor_ids: Optional[set[int]] = None

    def validate(self, bindings: Iterable[LayoutBinding]) -> tuple[bool, list[str]]:
        """Return ``(ok, errors)`` — every conflict enumerated, no short-circuit."""
        bindings = list(bindings)
        errors: list[str] = []

        if self.known_monitor_ids is not None:
            for b in bindings:
                if b.slot.monitor_id not in self.known_monitor_ids:
                    errors.append(
                        f"Unknown monitor_id={b.slot.monitor_id} in binding "
                        f"for client {b.client_uid!r}"
                    )

        for i, a in enumerate(bindings):
            for b in bindings[i + 1 :]:
                if a.slot.overlaps(b.slot):
                    errors.append(
                        f"Overlapping slots: {a.slot} (client "
                        f"{a.client_uid!r}) intersects {b.slot} "
                        f"(client {b.client_uid!r})"
                    )

        return (not errors, errors)

    def slot_for(
        self,
        bindings: Iterable[LayoutBinding],
        monitor_id: int,
        edge: Edge,
        axis_norm: float,
    ) -> Optional[LayoutBinding]:
        """Route ``(monitor_id, edge, axis_norm)`` to its binding or ``None``."""
        for b in bindings:
            if (
                b.slot.monitor_id == monitor_id
                and b.slot.edge == edge
                and b.slot.contains_secondary(axis_norm)
            ):
                return b
        return None


@dataclass(frozen=True)
class LayoutReconciliation:
    """Result of comparing a stored layout against a client's current monitor list.

    Bindings pinned to a no-longer-present client monitor land in
    ``dropped``; the caller decides whether to fall back to "any
    monitor" or prompt the user to re-bind.
    """

    kept: tuple["LayoutBinding", ...]
    dropped: tuple["LayoutBinding", ...]
    missing_monitor_ids: frozenset[int]

    @property
    def is_clean(self) -> bool:
        return not self.dropped and not self.missing_monitor_ids


def reconcile_bindings_with_client_monitors(
    bindings: Iterable[LayoutBinding],
    client_uid: str,
    client_monitor_ids: Iterable[int],
) -> LayoutReconciliation:
    """Filter ``bindings`` against the monitors ``client_uid`` currently advertises.

    Bindings for OTHER clients are kept verbatim. Bindings with
    ``client_monitor_id=None`` survive because the client picks its
    target at landing time.
    """
    known = set(client_monitor_ids)
    kept: list[LayoutBinding] = []
    dropped: list[LayoutBinding] = []
    missing: set[int] = set()

    for b in bindings:
        if b.client_uid != client_uid or b.client_monitor_id is None:
            kept.append(b)
            continue
        if b.client_monitor_id in known:
            kept.append(b)
        else:
            dropped.append(b)
            missing.add(b.client_monitor_id)

    if dropped:
        _logger.debug(
            "dropped bindings for missing client monitors",
            client_uid=client_uid,
            dropped=len(dropped),
            missing_monitor_ids=sorted(missing),
        )

    return LayoutReconciliation(
        kept=tuple(kept),
        dropped=tuple(dropped),
        missing_monitor_ids=frozenset(missing),
    )


@dataclass(frozen=True)
class EdgeBinding:
    """One adjacency between a server monitor edge and a client monitor.

    Carries both sides of the abutment so the same record drives forward
    routing (server -> client) and reverse routing (client -> server).
    ``server_monitor_*`` are absolute OS-pixel bounds, included so the
    client can land its cursor at an absolute server pixel without
    re-syncing the server's monitor list.
    """

    server_monitor_id: int
    server_edge: Edge
    server_axis_start: float
    server_axis_end: float
    server_monitor_min_x: int
    server_monitor_min_y: int
    server_monitor_max_x: int
    server_monitor_max_y: int
    client_monitor_id: int
    client_edge: Edge
    client_axis_start: float
    client_axis_end: float

    def contains_server_axis(self, axis_norm: float) -> bool:
        return self.server_axis_start <= axis_norm < self.server_axis_end

    def contains_client_axis(self, axis_norm: float) -> bool:
        return self.client_axis_start <= axis_norm < self.client_axis_end

    def map_server_to_client_axis(self, server_axis_norm: float) -> float:
        """Linear map from server edge axis to client edge axis, clamped to [start, end]."""
        span = self.server_axis_end - self.server_axis_start
        if span <= 0:
            return self.client_axis_start
        local = (server_axis_norm - self.server_axis_start) / span
        local = max(0.0, min(1.0, local))
        return self.client_axis_start + local * (
            self.client_axis_end - self.client_axis_start
        )

    def map_client_to_server_axis(self, client_axis_norm: float) -> float:
        """Reverse of :meth:`map_server_to_client_axis`."""
        span = self.client_axis_end - self.client_axis_start
        if span <= 0:
            return self.server_axis_start
        local = (client_axis_norm - self.client_axis_start) / span
        local = max(0.0, min(1.0, local))
        return self.server_axis_start + local * (
            self.server_axis_end - self.server_axis_start
        )

    def to_dict(self) -> dict:
        return {
            "server_monitor_id": self.server_monitor_id,
            "server_edge": self.server_edge.value,
            "server_axis_start": self.server_axis_start,
            "server_axis_end": self.server_axis_end,
            "server_monitor_min_x": self.server_monitor_min_x,
            "server_monitor_min_y": self.server_monitor_min_y,
            "server_monitor_max_x": self.server_monitor_max_x,
            "server_monitor_max_y": self.server_monitor_max_y,
            "client_monitor_id": self.client_monitor_id,
            "client_edge": self.client_edge.value,
            "client_axis_start": self.client_axis_start,
            "client_axis_end": self.client_axis_end,
        }


def _along(box: Bounds, edge: Edge) -> tuple[int, int]:
    """Origin and length of ``box`` along ``edge``."""
    if edge.vertical:
        return box.min_y, box.max_y - box.min_y
    return box.min_x, box.max_x - box.min_x


def compute_edge_bindings(
    placement: Placement, server_monitors: Sequence[MonitorInfo]
) -> list[EdgeBinding]:
    """Every server-edge stretch one client placement touches.

    A placement straddling a corner between two server monitors yields
    one binding per touched edge.
    """
    out: list[EdgeBinding] = []
    for s in server_monitors:
        if s.width <= 0 or s.height <= 0:
            continue
        for edge, start, end in shared_edges(placement, s):
            s0, sl = _along(s, edge)
            p0, pl = _along(placement, edge)
            out.append(
                EdgeBinding(
                    server_monitor_id=s.monitor_id,
                    server_edge=edge.opposite,
                    server_axis_start=(start - s0) / sl,
                    server_axis_end=(end - s0) / sl,
                    server_monitor_min_x=s.min_x,
                    server_monitor_min_y=s.min_y,
                    server_monitor_max_x=s.max_x,
                    server_monitor_max_y=s.max_y,
                    client_monitor_id=placement.client_monitor_id,
                    client_edge=edge,
                    client_axis_start=(start - p0) / pl,
                    client_axis_end=(end - p0) / pl,
                )
            )
    return out


def resize_placement(
    placement: Placement,
    width: int,
    height: int,
    server_monitors: Iterable[MonitorInfo],
) -> Placement:
    """``placement`` at a new size, touching each server monitor as much as before.

    A placement left of (or above) a server monitor keeps its right (bottom)
    edge, so it does not overlap the server when it grows. Then it slides
    along each edge it touched so the touching length is kept, capped at the
    new size: a shrink must not detach it. Monitors it did not touch before
    are not hooked.
    """
    server_monitors = list(server_monitors)
    sides = {e for s in server_monitors for e in touching_sides(placement, s)}
    x = placement.max_x - width if Edge.RIGHT in sides else placement.min_x
    y = placement.max_y - height if Edge.BOTTOM in sides else placement.min_y
    for s in server_monitors:
        moved = replace(
            placement, workspace_x=x, workspace_y=y, width=width, height=height
        )
        touching = touching_sides(moved, s)
        if not touching:
            continue
        start, end = stretch(placement, s, touching[0])
        if end <= start:
            continue  # it did not touch this monitor before: no new hook
        need = min(height if touching[0].vertical else width, end - start)
        if touching[0].vertical:
            y = min(max(y, s.min_y - height + need), s.max_y - need)
        else:
            x = min(max(x, s.min_x - width + need), s.max_x - need)
    return replace(
        placement,
        workspace_x=int(x),
        workspace_y=int(y),
        width=int(width),
        height=int(height),
    )


def fit_placements(
    placements: Sequence[Placement],
    client_monitors: Iterable[MonitorInfo],
    server_monitors: Iterable[MonitorInfo],
) -> list[Placement]:
    """Each placement at its client monitor's current size; monitors the client lacks stay as they are."""
    server_monitors = list(server_monitors)
    sizes = {m.monitor_id: (m.width, m.height) for m in client_monitors}
    out: list[Placement] = []
    for p in placements:
        size = sizes.get(p.client_monitor_id)
        if size and size[0] > 0 and size[1] > 0 and (p.width, p.height) != size:
            p = resize_placement(p, size[0], size[1], server_monitors)
        out.append(p)
    return out


def compute_intra_client_bindings(
    placements: Sequence[Placement],
    client_monitors: Optional[Iterable[MonitorInfo]] = None,
) -> list[dict]:
    """Cross-monitor warp bindings within a single client.

    For every ordered pair of placements that share an edge, emit one
    entry per shared stretch. The client uses these to enforce the
    workspace topology over its OS-level monitor adjacency: an unbound
    OS-driven transition is reverted; a bound transition is honoured
    via explicit warp.

    ``client_monitors`` carries the destination monitor's OS bbox so
    ``dst_monitor_min/max_*`` land the cursor at a real screen pixel:
    workspace coords would warp it off-screen and the OS would clamp it
    onto whichever monitor is closest in OS layout.
    """
    placements = list(placements)
    if len(placements) < 2:
        return []
    os_bbox = {m.monitor_id: m.bbox for m in client_monitors or ()}
    out: list[dict] = []
    for p in placements:
        for q in placements:
            if q.client_monitor_id == p.client_monitor_id:
                continue
            # Workspace bbox when the caller did not pass client_monitors.
            dst = os_bbox.get(q.client_monitor_id, (q.min_x, q.min_y, q.max_x, q.max_y))
            for edge, start, end in shared_edges(p, q):
                p0, pl = _along(p, edge)
                q0, ql = _along(q, edge)
                out.append(
                    {
                        "src_monitor_id": p.client_monitor_id,
                        "src_edge": edge.value,
                        "src_axis_start": (start - p0) / pl,
                        "src_axis_end": (end - p0) / pl,
                        "dst_monitor_id": q.client_monitor_id,
                        "dst_edge": edge.opposite.value,
                        "dst_axis_start": (start - q0) / ql,
                        "dst_axis_end": (end - q0) / ql,
                        "dst_monitor_min_x": dst[0],
                        "dst_monitor_min_y": dst[1],
                        "dst_monitor_max_x": dst[2],
                        "dst_monitor_max_y": dst[3],
                    }
                )
    return out
