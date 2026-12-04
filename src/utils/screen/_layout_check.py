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
"""Placement constraints: one validator for every path that touches the layout."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Optional, Sequence

from model.monitor import MonitorInfo
from model.placement import Placement

from ._monitor import compute_edge_bindings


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
    kind: IssueKind, client_monitor_id: int, other: Optional[dict]
) -> str:
    """The one text for each kind: save errors, the issue list and the logs all use it."""
    other = other or {}
    return {
        IssueKind.OVERLAP_SELF: f"Monitor {client_monitor_id} overlaps another monitor of the same client",
        IssueKind.OVERLAP_SERVER: f"Monitor {client_monitor_id} overlaps server monitor #{other.get('server_monitor_id')}",
        IssueKind.OVERLAP_CLIENT: f"Monitor {client_monitor_id} overlaps client {other.get('client_uid')}",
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

    def describe(self) -> str:
        return describe_issue(self.kind, self.placement.client_monitor_id, self.other)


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
