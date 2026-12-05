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
"""Placement constraints: one validator, and the resolver that keeps routing alive."""

from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha1
from typing import Mapping, Optional, Sequence

from model.geometry import Edge, bounding_box
from model.monitor import MonitorInfo
from model.placement import Placement

from ._monitor import compute_edge_bindings

#: Furthest a block may slide along its edge, as a share of its size on that axis.
MAX_SLIDE_RATIO = 0.25


class IssueKind(StrEnum):
    OVERLAP_SERVER = "overlap_server"
    OVERLAP_CLIENT = "overlap_client"
    OVERLAP_SELF = "overlap_self"
    DETACHED = "detached"
    UNKNOWN_MONITOR = "unknown_monitor"


class IssueState(StrEnum):
    ADJUSTED = "adjusted"
    ERROR = "error"
    INACTIVE = "inactive"


def describe_issue(
    kind: IssueKind,
    client_monitor_id: int,
    other: Optional[dict],
    names: Optional[Mapping[str, str]] = None,
) -> str:
    """The one text for each kind: save errors, the issue list and the logs all use it.

    ``names`` maps device ids to client names; an unnamed client shows its id.
    """
    other = other or {}
    other_uid = other.get("client_uid")
    other_client = (names or {}).get(other_uid) or other_uid
    return {
        IssueKind.OVERLAP_SELF: f"Monitor {client_monitor_id} overlaps another monitor of the same client",
        IssueKind.OVERLAP_SERVER: f"Monitor {client_monitor_id} overlaps server monitor #{other.get('server_monitor_id')}",
        IssueKind.OVERLAP_CLIENT: f"Monitor {client_monitor_id} overlaps client {other_client}",
        IssueKind.DETACHED: f"Monitor {client_monitor_id} is not adjacent to any server monitor",
        IssueKind.UNKNOWN_MONITOR: f"Monitor {client_monitor_id} is not connected to the client",
    }[kind]


def inactive_reason(
    p: Placement,
    monitor_ids: Optional[frozenset[int]],
    server_monitors: Sequence[MonitorInfo],
) -> Optional[IssueKind]:
    """Why ``p`` cannot route right now, or None. A placement that covers the server is not a ghost: it gets pushed."""
    if monitor_ids is not None and p.client_monitor_id not in monitor_ids:
        return IssueKind.UNKNOWN_MONITOR
    if (
        server_monitors
        and not compute_edge_bindings(p, server_monitors)
        and not any(p.overlaps(m) for m in server_monitors)
    ):
        return IssueKind.DETACHED
    return None


@dataclass(frozen=True)
class Obstacle:
    """A placement another one may not cover, with its owner."""

    client_uid: str
    placement: Placement


@dataclass(frozen=True)
class Violation:
    placement: Placement
    kind: IssueKind
    other: Optional[dict] = None

    def describe(self, names: Optional[Mapping[str, str]] = None) -> str:
        return describe_issue(
            self.kind, self.placement.client_monitor_id, self.other, names
        )


def find_violations(
    placements: Sequence[Placement],
    server_monitors: Sequence[MonitorInfo],
    obstacles: Sequence[Obstacle] = (),
    self_uid: Optional[str] = None,
) -> list[Violation]:
    """Every rule a set of one client's placements breaks, without stopping at the first.

    Obstacles owned by ``self_uid`` are the same client's other monitors.
    """
    out: list[Violation] = []
    for i, p in enumerate(placements):
        for q in placements[i + 1 :]:
            if p.overlaps(q):
                out.append(
                    Violation(
                        p,
                        IssueKind.OVERLAP_SELF,
                        {"client_monitor_id": q.client_monitor_id},
                    )
                )
        for m in server_monitors:
            if p.overlaps(m):
                out.append(
                    Violation(
                        p, IssueKind.OVERLAP_SERVER, {"server_monitor_id": m.monitor_id}
                    )
                )
        for o in obstacles:
            if p.overlaps(o.placement):
                mid = o.placement.client_monitor_id
                own = self_uid is not None and o.client_uid == self_uid
                out.append(
                    Violation(
                        p,
                        IssueKind.OVERLAP_SELF if own else IssueKind.OVERLAP_CLIENT,
                        {"client_monitor_id": mid}
                        if own
                        else {"client_uid": o.client_uid, "client_monitor_id": mid},
                    )
                )
        if server_monitors and not compute_edge_bindings(p, server_monitors):
            out.append(Violation(p, IssueKind.DETACHED))
    return out


@dataclass(frozen=True)
class LayoutIssue:
    client_uid: str
    client_monitor_id: int
    kind: IssueKind
    state: IssueState
    other: Optional[dict] = None
    delta: Optional[tuple[int, int]] = None

    @classmethod
    def from_violation(
        cls, uid: str, v: Violation, state: IssueState, delta=None
    ) -> "LayoutIssue":
        return cls(uid, v.placement.client_monitor_id, v.kind, state, v.other, delta)

    def to_dict(self, names: Optional[Mapping[str, str]] = None) -> dict:
        return {
            "client_uid": self.client_uid,
            "client_monitor_id": self.client_monitor_id,
            "kind": str(self.kind),
            "state": str(self.state),
            "other": self.other,
            "delta": list(self.delta) if self.delta else None,
            "message": describe_issue(
                self.kind, self.client_monitor_id, self.other, names
            ),
        }


@dataclass(frozen=True)
class ClientLayoutInput:
    uid: str
    intent: tuple[Placement, ...]
    monitor_ids: Optional[
        frozenset[int]
    ]  # None: the client never reported its monitors
    previous: Optional[tuple[Placement, ...]] = (
        None  # in force before this event; None at startup
    )
    previous_inactive: frozenset[int] = frozenset()


class LayoutAlert(StrEnum):
    """The dot shown by the GUI and the tray; mirrored there, decided only here."""

    ERROR = "error"
    UPDATE = "update"


@dataclass
class LayoutResolution:
    effective: dict[str, list[Placement]] = field(default_factory=dict)
    inactive: dict[str, set[int]] = field(default_factory=dict)
    issues: list[LayoutIssue] = field(default_factory=list)

    @property
    def resolution_id(self) -> str:
        key = "|".join(sorted(repr(sorted(i.to_dict().items())) for i in self.issues))
        return sha1(key.encode()).hexdigest()[:12]

    def alert(self, acked_id: Optional[str]) -> Optional[LayoutAlert]:
        states = {i.state for i in self.issues}
        if IssueState.ERROR in states:
            return LayoutAlert.ERROR
        if IssueState.ADJUSTED in states and self.resolution_id != acked_id:
            return LayoutAlert.UPDATE
        return None

    def summary(self, acked_id: Optional[str]) -> Optional[str]:
        """One line for the dot tooltip, the toast and the tray menu."""
        alert = self.alert(acked_id)
        if alert is LayoutAlert.ERROR:
            n = sum(1 for i in self.issues if i.state is IssueState.ERROR)
            return f"{n} layout error{'s' if n != 1 else ''}: open the Layout Editor"
        if alert is LayoutAlert.UPDATE:
            return "Layout adjusted automatically: open the Layout Editor to review"
        return None

    def status(
        self, acked_id: Optional[str], names: Optional[Mapping[str, str]] = None
    ) -> dict:
        """What STATUS and the change notification carry, built in one place.

        ``names`` only changes the messages: the resolution id stays the same.
        """
        alert = self.alert(acked_id)
        return {
            "layout_issues": [i.to_dict(names) for i in self.issues],
            "layout_alert": str(alert) if alert else None,
            "layout_summary": self.summary(acked_id),
            "layout_resolution_id": self.resolution_id,
            # What the editor draws: where each placement routes, and the ghosts.
            "layout_in_force": {
                uid: [p.to_dict() for p in ps] for uid, ps in self.effective.items()
            },
            "layout_inactive": {
                uid: sorted(mids) for uid, mids in self.inactive.items()
            },
        }


@dataclass(frozen=True)
class _Block:
    """Placements of one client joined by shared edges: they move, or fall back, together."""

    client: ClientLayoutInput
    placements: tuple[Placement, ...]

    @property
    def mids(self) -> frozenset[int]:
        return frozenset(p.client_monitor_id for p in self.placements)

    @property
    def previous(self) -> Optional[list[Placement]]:
        if self.client.previous is None:
            return None
        return [p for p in self.client.previous if p.client_monitor_id in self.mids]


def resolve_layout(
    server_monitors: Sequence[MonitorInfo],
    clients: Sequence[ClientLayoutInput],
) -> LayoutResolution:
    """Layout in force for every client: intent, else bounded accommodation, else the previous state."""
    server_monitors = list(server_monitors)
    res = LayoutResolution()
    blocks: list[_Block] = []
    returning: list[tuple[ClientLayoutInput, Placement]] = []

    for c in clients:
        res.inactive[c.uid] = set()
        res.effective[c.uid] = []
        active: list[Placement] = []
        for p in c.intent:
            mid = p.client_monitor_id
            reason = inactive_reason(p, c.monitor_ids, server_monitors)
            if reason is not None:
                res.inactive[c.uid].add(mid)
                res.issues.append(LayoutIssue(c.uid, mid, reason, IssueState.INACTIVE))
            elif mid in c.previous_inactive:
                # A ghost coming back yields to what is in force.
                returning.append((c, p))
            else:
                active.append(p)
        blocks += [_Block(c, tuple(b)) for b in _blocks(active)]

    # Fixed order for determinism. What keeps a valid block in place is that the
    # blocks before it treat its previous state as taken (pending).
    blocks.sort(key=lambda b: (b.client.uid, min(b.mids)))
    placed: list[Obstacle] = []
    for idx, b in enumerate(blocks):
        pending = [
            Obstacle(o.client.uid, p)
            for o in blocks[idx + 1 :]
            for p in (o.previous or ())
        ]
        fallback = b.previous or []  # no valid state yet: out of routing until fixed
        eff, issues = _resolve_block(
            b.client.uid,
            list(b.placements),
            server_monitors,
            placed + pending,
            fallback,
        )
        res.effective[b.client.uid] += eff
        res.issues += issues
        placed += [Obstacle(b.client.uid, p) for p in eff]

    for c, p in returning:
        eff, issues = _resolve_block(c.uid, [p], server_monitors, placed, [])
        res.issues += issues
        if eff:
            res.effective[c.uid] += eff
            placed += [Obstacle(c.uid, q) for q in eff]
        else:
            res.inactive[c.uid].add(p.client_monitor_id)

    for uid in res.effective:
        res.effective[uid].sort(key=lambda p: p.client_monitor_id)
    return res


def _blocks(placements: list[Placement]) -> list[list[Placement]]:
    """Split one client's placements into blocks joined by shared edges."""
    parent = list(range(len(placements)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(placements)):
        for j in range(i + 1, len(placements)):
            if placements[i].abuts(placements[j]):
                parent[root(i)] = root(j)
    groups: dict[int, list[Placement]] = {}
    for i, p in enumerate(placements):
        groups.setdefault(root(i), []).append(p)
    return list(groups.values())


def _resolve_block(uid, block, server_monitors, obstacles, fallback):
    if not block:
        return [], []
    violations = find_violations(block, server_monitors, obstacles, self_uid=uid)
    if not violations:
        return list(block), []
    # Overlaps inside the block cannot be undone by moving it as a whole.
    inside = {p.client_monitor_id for p in block}
    split = any(
        v.kind is IssueKind.OVERLAP_SELF
        and (v.other or {}).get("client_monitor_id") in inside
        for v in violations
    )
    if not split:
        push = any(v.kind is IssueKind.OVERLAP_SERVER for v in violations)
        delta = _accommodate(uid, block, server_monitors, obstacles, push)
        if delta is not None:
            return [p.moved(*delta) for p in block], [
                LayoutIssue.from_violation(uid, v, IssueState.ADJUSTED, delta)
                for v in violations
            ]
    return list(fallback), [
        LayoutIssue.from_violation(uid, v, IssueState.ERROR) for v in violations
    ]


def _accommodate(
    uid, block, server_monitors, obstacles, push: bool
) -> Optional[tuple[int, int]]:
    side = _anchor_side(block, server_monitors)
    if side is None:
        return None
    along_y = side.vertical
    x0, y0, x1, y1 = bounding_box(block)
    limit = int(((y1 - y0) if along_y else (x1 - x0)) * MAX_SLIDE_RATIO)
    bases = [(0, 0)]
    if push:
        bases.append(_push_vector(block, server_monitors, side))
    for bx, by in bases:
        for t in _slides(block, bx, by, along_y, server_monitors, obstacles, limit):
            delta = (bx, by + t) if along_y else (bx + t, by)
            if delta == (0, 0):
                continue
            if not find_violations(
                [p.moved(*delta) for p in block],
                server_monitors,
                obstacles,
                self_uid=uid,
            ):
                return delta
    return None


def _anchor_side(block, server_monitors) -> Optional[Edge]:
    """Server side the block hangs from: its push goes out through that side."""
    counts: dict[Edge, int] = {}
    for p in block:
        for b in compute_edge_bindings(p, server_monitors):
            counts[b.server_edge] = counts.get(b.server_edge, 0) + 1
    if not counts:
        return None
    return max(
        (Edge.RIGHT, Edge.LEFT, Edge.BOTTOM, Edge.TOP), key=lambda e: counts.get(e, 0)
    )


def _push_vector(block, server_monitors, side: Edge) -> tuple[int, int]:
    """One step out through ``side``: rest on the far side of the server monitors that cover the block."""
    covering = [m for m in server_monitors if any(p.overlaps(m) for p in block)]
    if not covering:
        return 0, 0
    cx0, cy0, cx1, cy1 = bounding_box(covering)
    bx0, by0, bx1, by1 = bounding_box(block)
    return {
        Edge.RIGHT: (cx1 - bx0, 0),
        Edge.LEFT: (cx0 - bx1, 0),
        Edge.BOTTOM: (0, cy1 - by0),
        Edge.TOP: (0, cy0 - by1),
    }[side]


def _slides(block, bx, by, along_y, server_monitors, obstacles, limit) -> list[int]:
    x0, y0, x1, y1 = bounding_box(p.moved(bx, by) for p in block)
    lo, hi = (y0, y1) if along_y else (x0, x1)
    cuts = {0}
    for o in [*server_monitors, *(o.placement for o in obstacles)]:
        a, b = (o.min_y, o.max_y) if along_y else (o.min_x, o.max_x)
        cuts.update({a - hi, b - lo})
    return sorted((t for t in cuts if abs(t) <= limit), key=lambda t: (abs(t), t > 0))
