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
"""One validator and one ghost rule for every path that touches the layout."""

import pytest

from model.monitor import MonitorInfo
from model.placement import Placement
from utils.screen import (
    IssueKind,
    Obstacle,
    Violation,
    describe_issue,
    find_violations,
    inactive_reason,
)

A = MonitorInfo(0, 0, 0, 1920, 1080, is_primary=True)
B = MonitorInfo(1, 1920, 0, 3840, 1080)


def _p(x, y, w=1920, h=1080, mid=0):
    return Placement(mid, x, y, w, h)


def _kinds(violations):
    return [(v.placement.client_monitor_id, v.kind, v.other) for v in violations]


class TestFindViolations:
    def test_a_clean_layout_has_none(self):
        assert find_violations([_p(1920, 0), _p(-1920, 0, mid=1)], [A]) == []

    def test_two_placements_of_the_list_overlap(self):
        out = find_violations([_p(1920, 0), _p(1920, 500, mid=1)], [A])
        assert _kinds(out) == [(0, IssueKind.OVERLAP_SELF, {"client_monitor_id": 1})]

    def test_a_placement_covers_a_server_monitor(self):
        out = find_violations([_p(1920, 0)], [A, B])
        assert (0, IssueKind.OVERLAP_SERVER, {"server_monitor_id": 1}) in _kinds(out)

    def test_another_clients_placement_is_a_client_overlap(self):
        other = Obstacle("c2", _p(1920, 500, mid=3))
        out = find_violations([_p(1920, 0)], [A], [other], self_uid="c1")
        assert _kinds(out) == [
            (0, IssueKind.OVERLAP_CLIENT, {"client_uid": "c2", "client_monitor_id": 3})
        ]

    def test_an_obstacle_of_the_same_client_is_a_self_overlap(self):
        mine = Obstacle("c1", _p(1920, 500, mid=3))
        out = find_violations([_p(1920, 0)], [A], [mine], self_uid="c1")
        assert _kinds(out) == [(0, IssueKind.OVERLAP_SELF, {"client_monitor_id": 3})]

    def test_a_placement_touching_no_server_monitor_is_detached(self):
        out = find_violations([_p(5000, 0)], [A])
        assert _kinds(out) == [(0, IssueKind.DETACHED, None)]

    def test_without_server_monitors_nothing_is_detached(self):
        assert find_violations([_p(5000, 0)], []) == []

    def test_every_rule_is_reported_not_just_the_first(self):
        other = Obstacle("c2", _p(1800, 0, 200, 200, mid=3))
        out = find_violations(
            [_p(1900, 0, 100, 100), _p(1950, 50, 100, 100, mid=1)], [A], [other], "c1"
        )
        assert {k for _, k, _ in _kinds(out)} == {
            IssueKind.OVERLAP_SELF,
            IssueKind.OVERLAP_SERVER,
            IssueKind.OVERLAP_CLIENT,
            IssueKind.DETACHED,
        }
        # Monitor 1 covers neither the server nor its edge.
        assert (1, IssueKind.DETACHED, None) in _kinds(out)

    def test_touching_is_not_overlapping(self):
        other = Obstacle("c2", _p(1920, 1080, mid=0))
        assert find_violations([_p(1920, 0)], [A], [other], "c1") == []


class TestInactiveReason:
    def test_a_monitor_the_client_lacks(self):
        assert (
            inactive_reason(_p(1920, 0, mid=5), frozenset({0}), [A])
            is IssueKind.UNKNOWN_MONITOR
        )

    def test_unknown_monitors_wins_over_detached(self):
        assert (
            inactive_reason(_p(5000, 0, mid=5), frozenset({0}), [A])
            is IssueKind.UNKNOWN_MONITOR
        )

    def test_a_client_that_never_reported_its_monitors_has_no_unknown_ones(self):
        assert inactive_reason(_p(1920, 0, mid=5), None, [A]) is None

    def test_a_placement_far_from_the_server(self):
        assert inactive_reason(_p(5000, 0), frozenset({0}), [A]) is IssueKind.DETACHED

    def test_a_placement_covering_the_server_is_not_a_ghost(self):
        # It gets pushed out instead. Inside B, it touches no server edge.
        inside_b = _p(2000, 100, 800, 600)
        assert inactive_reason(inside_b, frozenset({0}), [A, B]) is None

    def test_an_adjacent_placement_routes(self):
        assert inactive_reason(_p(1920, 0), frozenset({0}), [A]) is None

    def test_without_server_monitors_nothing_is_detached(self):
        assert inactive_reason(_p(5000, 0), frozenset({0}), []) is None


class TestDescribe:
    @pytest.mark.parametrize(
        "kind, other, text",
        [
            (
                IssueKind.OVERLAP_SELF,
                {"client_monitor_id": 1},
                "Monitor 2 overlaps another monitor of the same client",
            ),
            (
                IssueKind.OVERLAP_SERVER,
                {"server_monitor_id": 1},
                "Monitor 2 overlaps server monitor #1",
            ),
            (
                IssueKind.OVERLAP_CLIENT,
                {"client_uid": "c2", "client_monitor_id": 0},
                "Monitor 2 overlaps client c2",
            ),
            (
                IssueKind.DETACHED,
                None,
                "Monitor 2 is not adjacent to any server monitor",
            ),
            (
                IssueKind.UNKNOWN_MONITOR,
                None,
                "Monitor 2 is not connected to the client",
            ),
        ],
    )
    def test_one_text_per_kind(self, kind, other, text):
        assert describe_issue(kind, 2, other) == text
        assert Violation(_p(0, 0, mid=2), kind, other).describe() == text

    def test_every_kind_has_a_text(self):
        assert all(describe_issue(k, 0, {}) for k in IssueKind)
