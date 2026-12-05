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

import random

import pytest

from model.monitor import MonitorInfo
from model.placement import Placement
from utils.screen import (
    ClientLayoutInput,
    IssueKind,
    IssueState,
    LayoutAlert,
    LayoutResolution,
    Obstacle,
    Violation,
    compute_edge_bindings,
    describe_issue,
    find_violations,
    inactive_reason,
    resolve_layout,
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

    def test_the_other_client_is_named_when_its_name_is_known(self):
        other = {"client_uid": "c2", "client_monitor_id": 0}
        names = {"c2": "desk"}
        text = "Monitor 2 overlaps client desk"
        assert describe_issue(IssueKind.OVERLAP_CLIENT, 2, other, names) == text
        v = Violation(_p(0, 0, mid=2), IssueKind.OVERLAP_CLIENT, other)
        assert v.describe(names) == text
        # Unknown name: the device id is the only label there is.
        assert describe_issue(IssueKind.OVERLAP_CLIENT, 2, other, {}) == (
            "Monitor 2 overlaps client c2"
        )


# --- Resolver ---


def P(x, y, w, h, mid=0):
    return Placement(mid, x, y, w, h)


def C(uid, intent, mids=(0,), previous=None, prev_inactive=()):
    return ClientLayoutInput(
        uid,
        tuple(intent),
        frozenset(mids) if mids is not None else None,
        tuple(previous) if previous is not None else None,
        frozenset(prev_inactive),
    )


def states(res):
    return sorted((i.client_uid, i.kind.value, i.state.value) for i in res.issues)


def test_clean_layout_has_no_issues():
    res = resolve_layout([A], [C("c1", [P(1920, 0, 1920, 1080)])])
    assert res.effective["c1"] == [P(1920, 0, 1920, 1080)] and res.issues == []
    assert res.alert(None) is None


def test_push_out_of_new_server_monitor():
    res = resolve_layout(
        [A, B], [C("c1", [P(1920, 0, 1920, 1080)], previous=[P(1920, 0, 1920, 1080)])]
    )
    print(res.effective, states(res))
    assert res.effective["c1"] == [P(3840, 0, 1920, 1080)]
    assert compute_edge_bindings(res.effective["c1"][0], [A, B])
    assert res.alert(None) == "update" and res.alert(res.resolution_id) is None


def test_push_half_covering_monitor():
    b_half = MonitorInfo(1, 1920, 0, 3840, 540)
    res = resolve_layout(
        [A, b_half],
        [C("c1", [P(1920, 0, 1920, 1080)], previous=[P(1920, 0, 1920, 1080)])],
    )
    print("half:", res.effective, states(res))
    eff = res.effective["c1"][0]
    assert compute_edge_bindings(eff, [A, b_half])
    assert {i.state for i in res.issues} == {IssueState.ADJUSTED}


def test_push_blocked_by_other_client_keeps_previous():
    other = C(
        "c0", [P(3840, 0, 1920, 1080)], previous=[P(3840, 0, 1920, 1080)]
    )  # sits right of B
    c = C("c1", [P(1920, 0, 1920, 1080)], previous=[P(1920, 0, 1920, 1080)])
    res = resolve_layout([A, B], [other, c])
    print("blocked:", res.effective, states(res))
    assert res.effective["c1"] == [P(1920, 0, 1920, 1080)]
    assert res.alert(None) == "error"


def test_slide_within_limit():
    top = C("c1", [P(1920, 0, 1920, 600)], previous=[P(1920, 0, 1920, 540)])
    bottom = C("c2", [P(1920, 540, 1920, 540)], previous=[P(1920, 540, 1920, 540)])
    tall = MonitorInfo(0, 0, -200, 1920, 1080, is_primary=True)
    res = resolve_layout([tall], [top, bottom])
    print("slide:", res.effective, states(res))
    assert res.effective["c1"] == [P(1920, -60, 1920, 600)]
    assert res.effective["c2"] == [P(1920, 540, 1920, 540)]


def test_slide_beyond_limit_is_error_with_previous():
    top = C("c1", [P(1920, 0, 1920, 1080)], previous=[P(1920, 0, 1920, 540)])
    bottom = C("c2", [P(1920, 540, 1920, 540)], previous=[P(1920, 540, 1920, 540)])
    res = resolve_layout([A], [top, bottom])
    print("beyond:", res.effective, states(res))
    assert res.effective["c1"] == [P(1920, 0, 1920, 540)]
    assert res.alert(None) == "error"


def test_slide_exact_limit_boundary():
    # group 400 tall -> limit 100. Needs exactly 100 vs 101.
    server = MonitorInfo(0, 0, -1000, 1920, 2000, is_primary=True)
    other = C("c2", [P(1920, 300, 1920, 500)], previous=[P(1920, 300, 1920, 500)])
    ok = C("c1", [P(1920, 0, 1920, 400)], previous=[P(1920, -200, 1920, 400)])
    res = resolve_layout([server], [other, ok])
    print("exact:", res.effective["c1"], states(res))
    assert res.effective["c1"] == [P(1920, -100, 1920, 400)]
    bad = C("c1", [P(1920, 1, 1920, 400)], previous=[P(1920, -200, 1920, 400)])
    res2 = resolve_layout([server], [other, bad])
    print("exact+1:", res2.effective["c1"], states(res2))
    assert res2.alert(None) == "error"


def test_self_overlap_is_error():
    c = C(
        "c1",
        [P(1920, 0, 1000, 1080, 0), P(1920, 500, 1000, 580, 1)],
        mids=(0, 1),
        previous=[P(1920, 0, 1000, 500, 0), P(1920, 500, 1000, 580, 1)],
    )
    res = resolve_layout([A], [c])
    assert res.alert(None) == "error" and res.effective["c1"] == list(c.previous)


def test_ghost_unknown_monitor_and_reactivation():
    c = C("c1", [P(1920, 0, 1920, 540, 0), P(1920, 540, 1920, 540, 1)], mids=(0,))
    res = resolve_layout([A], [c])
    assert res.inactive["c1"] == {1} and res.alert(None) is None
    back = C(
        "c1",
        c.intent,
        mids=(0, 1),
        previous=res.effective["c1"],
        prev_inactive=res.inactive["c1"],
    )
    res2 = resolve_layout([A], [back])
    print("reactivated:", res2.effective, states(res2))
    assert len(res2.effective["c1"]) == 2 and res2.issues == []


def test_ghost_yields_when_space_taken():
    c = C(
        "c1",
        [P(1920, 0, 1920, 540, 0), P(1920, 540, 1920, 540, 1)],
        mids=(0, 1),
        previous=[P(1920, 0, 1920, 540, 0)],
        prev_inactive=(1,),
    )
    intruder = C("c2", [P(1920, 540, 1920, 540)], previous=[P(1920, 540, 1920, 540)])
    res = resolve_layout([A], [c, intruder])
    print("ghost yields:", res.effective, res.inactive, states(res))
    assert res.effective["c2"] == [P(1920, 540, 1920, 540)]
    assert 1 in res.inactive["c1"] and res.alert(None) == "error"


def test_detached_ghost_and_return():
    laptop = MonitorInfo(0, 0, 0, 1440, 900, is_primary=True)
    ext = MonitorInfo(1, 1440, 0, 3360, 1080)
    c = C("c1", [P(3360, 0, 1920, 1080)])
    res = resolve_layout([laptop], [c])
    assert (
        res.effective["c1"] == []
        and res.inactive["c1"] == {0}
        and res.alert(None) is None
    )
    back = C("c1", c.intent, previous=[], prev_inactive=res.inactive["c1"])
    res2 = resolve_layout([laptop, ext], [back])
    assert res2.effective["c1"] == [P(3360, 0, 1920, 1080)] and res2.issues == []


def test_startup_without_previous_uses_intent():
    top = C("c1", [P(1920, 0, 1920, 1080)], previous=None)
    bottom = C("c2", [P(1920, 540, 1920, 540)], previous=None)
    res = resolve_layout([A], [top, bottom])
    print("startup:", res.effective, states(res))
    assert res.alert(None) in ("error", "update")


def test_deterministic_over_input_order():
    cs = [
        C(
            f"c{i}",
            [P(1920, 270 * i, 1920, 300)],
            previous=[P(1920, 270 * i, 1920, 270)],
        )
        for i in range(4)
    ]
    ref = resolve_layout([A], cs)
    for _ in range(10):
        random.shuffle(cs)
        r = resolve_layout([A], cs)
        assert r.effective == ref.effective and r.resolution_id == ref.resolution_id


def test_legacy_client_without_monitors():
    res = resolve_layout([A], [C("c1", [P(1920, 0, 1920, 1080, 3)], mids=None)])
    assert res.effective["c1"] == [P(1920, 0, 1920, 1080, 3)]


# --- Blocks: only the block that needs it moves ---


TALL = MonitorInfo(0, 0, -1000, 1920, 3000, is_primary=True)


def block_states(res):
    return sorted(
        (i.client_uid, i.client_monitor_id, i.kind.value, i.state.value)
        for i in res.issues
    )


def test_push_moves_only_the_covered_monitor():
    L, R = P(-1920, 0, 1920, 1080, 0), P(1920, 0, 1920, 1080, 1)
    res = resolve_layout([A, B], [C("c1", [L, R], (0, 1), previous=[L, R])])
    print(res.effective, block_states(res))
    assert res.effective["c1"] == [L, P(3840, 0, 1920, 1080, 1)]


def test_joined_monitors_slide_together():
    T, Bt = P(1920, 0, 1920, 540, 0), P(1920, 540, 1920, 540, 1)
    grown = P(1920, 540, 1920, 600, 1)
    y = C(
        "y", [P(1920, 1140 - 60, 1920, 500)], (0,), previous=[P(1920, 1080, 1920, 500)]
    )
    y = C("y", [P(1920, 1080, 1920, 500)], (0,), previous=[P(1920, 1080, 1920, 500)])
    c = C("c1", [T, grown], (0, 1), previous=[T, Bt])
    res = resolve_layout([TALL], [c, y])
    print(res.effective, block_states(res))
    assert res.effective["c1"] == [
        P(1920, -60, 1920, 540, 0),
        P(1920, 480, 1920, 600, 1),
    ]
    assert res.effective["y"] == [P(1920, 1080, 1920, 500)]


def test_resized_monitor_slides_alone_when_not_joined():
    L, R = P(-1920, 0, 1920, 1080, 0), P(1920, 0, 1920, 540, 1)
    z = C("z", [P(1920, 540, 1920, 540)], (0,), previous=[P(1920, 540, 1920, 540)])
    c = C("c1", [L, P(1920, 0, 1920, 600, 1)], (0, 1), previous=[L, R])
    res = resolve_layout([TALL], [c, z])
    print(res.effective, block_states(res))
    assert res.effective["c1"] == [L, P(1920, -60, 1920, 600, 1)]


def test_own_monitor_grown_into_sibling_slides_back():
    T, Bt = P(1920, 0, 1920, 540, 0), P(1920, 540, 1920, 540, 1)
    c = C("c1", [P(1920, 0, 1920, 600, 0), Bt], (0, 1), previous=[T, Bt])
    res = resolve_layout([TALL], [c])
    print(res.effective, block_states(res))
    assert res.effective["c1"] == [P(1920, -60, 1920, 600, 0), Bt]
    assert {i.state for i in res.issues} == {IssueState.ADJUSTED}


def test_overlap_inside_a_block_is_error():
    p0, p1 = P(1920, 0, 1000, 700, 0), P(1920, 700, 1000, 700, 1)
    p2 = P(
        1920, 1399, 1000, 761, 2
    )  # joined to p1 by the 2 px tolerance, and overlapping it by 1 px
    prev2 = P(1920, 1400, 1000, 760, 2)
    c = C("c1", [p0, p1, p2], (0, 1, 2), previous=[p0, p1, prev2])
    res = resolve_layout([TALL], [c])
    print(res.effective, block_states(res))
    assert res.alert(None) == "error"
    assert res.effective["c1"] == [p0, p1, prev2]


def test_fallback_is_per_block():
    L_old, L_new = P(-1920, 0, 1920, 1080, 0), P(-1920, 100, 1920, 1080, 0)
    R = P(1920, 0, 1920, 1080, 1)
    blocker = C("c0", [P(3840, 0, 1920, 1080)], (0,), previous=[P(3840, 0, 1920, 1080)])
    c = C("c1", [L_new, R], (0, 1), previous=[L_old, R])
    res = resolve_layout([A, B], [blocker, c])
    print(res.effective, block_states(res))
    assert res.effective["c1"] == [
        L_new,
        R,
    ]  # left follows its intent, right keeps the previous state
    assert ("c1", 1, "overlap_server", "error") in block_states(res)


# --- Status and texts ---


def test_inactive_reason_rules():
    assert (
        inactive_reason(Placement(5, 1920, 0, 100, 100), frozenset({0}), [A])
        is IssueKind.UNKNOWN_MONITOR
    )
    assert (
        inactive_reason(Placement(0, 5000, 0, 100, 100), frozenset({0}), [A])
        is IssueKind.DETACHED
    )
    assert (
        inactive_reason(Placement(0, 1000, 0, 1920, 1080), frozenset({0}), [A]) is None
    )  # covers: pushed, not ghost
    assert inactive_reason(Placement(0, 1920, 0, 100, 100), None, [A]) is None


def test_issue_message_is_the_save_error_text():
    p = Placement(0, 1920, 0, 1920, 1080)
    v = find_violations([p], [A, B])[0]
    res = resolve_layout([A, B], [C("c1", [p], previous=[p])])
    assert res.issues and res.issues[0].to_dict()["message"] == v.describe()


def test_status_and_summary():
    p = Placement(0, 1920, 0, 1920, 1080)
    res = resolve_layout([A, B], [C("c1", [p], previous=[p])])
    st = res.status(None)
    assert st["layout_alert"] == LayoutAlert.UPDATE == "update"
    assert st["layout_summary"].startswith("Layout adjusted")
    assert st["layout_resolution_id"] == res.resolution_id and len(
        st["layout_issues"]
    ) == len(res.issues)
    acked = res.status(res.resolution_id)
    assert acked["layout_alert"] is None and acked["layout_summary"] is None
    empty = LayoutResolution().status(None)
    assert (
        empty["layout_issues"] == []
        and empty["layout_alert"] is None
        and empty["layout_summary"] is None
    )


def test_status_carries_the_layout_in_force_and_the_ghosts():
    p = Placement(0, 1920, 0, 1920, 1080)
    ghost = Placement(5, -1920, 0, 1920, 1080)
    res = resolve_layout([A, B], [C("c1", [p, ghost], previous=[p])])
    st = res.status(None)
    assert st["layout_in_force"] == {"c1": [p.moved(1920, 0).to_dict()]}
    assert st["layout_inactive"] == {"c1": [5]}


def test_error_summary_counts_errors():
    top = C(
        "c1",
        [Placement(0, 1920, 0, 1920, 1080)],
        previous=[Placement(0, 1920, 0, 1920, 540)],
    )
    bottom = C(
        "c2",
        [Placement(0, 1920, 540, 1920, 540)],
        previous=[Placement(0, 1920, 540, 1920, 540)],
    )
    res = resolve_layout([A], [top, bottom])
    n = sum(1 for i in res.issues if i.state == "error")
    assert res.status(None)["layout_alert"] == "error"
    assert res.summary(None).startswith(f"{n} layout error")


# --- Rules found by the random search, pinned ---


def start(servers, intents):
    return resolve_layout(
        servers,
        [
            ClientLayoutInput(
                u, tuple(v), frozenset(p.client_monitor_id for p in v), None
            )
            for u, v in intents.items()
        ],
    )


def event(servers, intents, r0):
    return resolve_layout(
        servers,
        [
            ClientLayoutInput(
                u,
                tuple(v),
                frozenset(p.client_monitor_id for p in v),
                tuple(r0.effective[u]),
                frozenset(r0.inactive[u]),
            )
            for u, v in intents.items()
        ],
    )


def no_overlap_in_force(res, servers):
    ps = [p for v in res.effective.values() for p in v]
    return not any(p.overlaps(m) for p in ps for m in servers) and not any(
        p.overlaps(q) for i, p in enumerate(ps) for q in ps[i + 1 :]
    )


def test_startup_conflict_keeps_the_loser_out_of_routing():
    c0, c1 = Placement(0, 960, 1080, 1280, 540), Placement(0, 1920, 540, 1280, 800)
    r0 = start([A], {"c0": [c0], "c1": [c1]})
    assert r0.effective == {"c0": [c0], "c1": []}
    assert {(i.client_uid, i.state) for i in r0.issues} == {("c1", IssueState.ERROR)}
    assert no_overlap_in_force(r0, [A])


def test_event_of_the_loser_does_not_move_a_valid_client():
    c0, c1 = Placement(0, 960, 1080, 1280, 540), Placement(0, 1920, 540, 1280, 800)
    r0 = start([A], {"c0": [c0], "c1": [c1]})
    r1 = event([A], {"c0": [c0], "c1": [Placement(0, 1920, 540, 1280, 1070)]}, r0)
    assert r1.effective["c0"] == [c0]
    assert no_overlap_in_force(r1, [A])


def test_error_recovers_when_the_space_frees_up():
    r0 = start(
        [A],
        {
            "c0": [Placement(0, 1920, 810, 1920, 800)],
            "c1": [Placement(0, 1920, 270, 1920, 800)],
        },
    )
    assert r0.effective["c1"] == []
    r1 = event(
        [A],
        {
            "c0": [Placement(0, 1920, 870, 1920, 800)],
            "c1": [Placement(0, 1920, 270, 1920, 800)],
        },
        r0,
    )
    assert r1.effective["c0"] == [Placement(0, 1920, 870, 1920, 800)]
    assert r1.effective["c1"] == [Placement(0, 1920, 70, 1920, 800)]
    assert {i.state for i in r1.issues} == {IssueState.ADJUSTED}


def test_valid_neighbour_holds_its_place_when_a_smaller_uid_grows_into_it():
    top, bottom = Placement(0, 1920, 0, 1920, 540), Placement(0, 1920, 540, 1920, 540)
    r0 = start([A], {"a": [top], "b": [bottom]})
    r1 = event([A], {"a": [Placement(0, 1920, 0, 1920, 1080)], "b": [bottom]}, r0)
    assert r1.effective == {"a": [top], "b": [bottom]}
    assert {(i.client_uid, i.state) for i in r1.issues} == {("a", IssueState.ERROR)}


# --- Properties on random layouts (fixed seed) ---

_EXTRA = [
    MonitorInfo(1, 1920, 0, 3840, 1080),
    MonitorInfo(1, 0, 1080, 1920, 2160),
    MonitorInfo(1, -1440, 0, 0, 900),
    MonitorInfo(1, 1920, 300, 3200, 1100),
]
_SLOTS = (
    [(1920, y) for y in range(-1080, 1081, 270)]
    + [(x, 1080) for x in range(-1920, 1921, 480)]
    + [(-1280, y) for y in range(-800, 1081, 270)]
    + [(x, -800) for x in range(-1280, 1921, 640)]
)


def _random_start(rng):
    servers = [A] + ([rng.choice(_EXTRA)] if rng.random() < 0.4 else [])
    intents = {
        f"c{ci}": [
            Placement(
                m, *rng.choice(_SLOTS), rng.choice([1280, 1920]), rng.choice([540, 800])
            )
            for m in range(rng.randint(1, 2))
        ]
        for ci in range(rng.randint(2, 4))
    }
    mids = {u: frozenset(range(len(v))) for u, v in intents.items()}
    r0 = resolve_layout(
        servers,
        [ClientLayoutInput(u, tuple(v), mids[u], None) for u, v in intents.items()],
    )
    return servers, intents, mids, r0


def _event(servers, intents, mids, r0):
    return resolve_layout(
        servers,
        [
            ClientLayoutInput(
                u, tuple(v), mids[u], tuple(r0.effective[u]), frozenset(r0.inactive[u])
            )
            for u, v in intents.items()
        ],
    )


def _placement_overlaps(res):
    ps = [p for v in res.effective.values() for p in v]
    return [(p, q) for i, p in enumerate(ps) for q in ps[i + 1 :] if p.overlaps(q)]


def test_property_nothing_overlaps_in_force_at_startup():
    rng = random.Random(7)
    for _ in range(3000):
        servers, _, _, r0 = _random_start(rng)
        assert _placement_overlaps(r0) == []
        assert not any(
            p.overlaps(m) for v in r0.effective.values() for p in v for m in servers
        )


def test_property_placements_never_overlap_after_an_event():
    # Only a blocked push may leave a placement over a server monitor.
    rng = random.Random(8)
    for _ in range(3000):
        servers, intents, mids, r0 = _random_start(rng)
        if rng.random() < 0.5:
            servers = [A] + ([rng.choice(_EXTRA)] if len(servers) == 1 else [])
            new = intents
        else:
            y = rng.choice(sorted(intents))
            grow = rng.choice([0, 100, 270, 540])
            new = dict(intents)
            new[y] = [
                Placement(
                    p.client_monitor_id,
                    p.workspace_x,
                    p.workspace_y,
                    p.width,
                    p.height + grow,
                )
                for p in intents[y]
            ]
        assert _placement_overlaps(_event(servers, new, mids, r0)) == []


def test_property_a_client_event_never_moves_another_valid_client():
    rng = random.Random(9)
    for _ in range(3000):
        servers, intents, mids, r0 = _random_start(rng)
        y = rng.choice(sorted(intents))
        new = dict(intents)
        new[y] = [
            Placement(
                p.client_monitor_id,
                p.workspace_x,
                p.workspace_y,
                p.width,
                p.height + rng.choice([0, 100, 270, 540]),
            )
            if rng.random() < 0.7
            else p.moved(0, rng.choice([-60, 60]))
            for p in intents[y]
        ]
        r = _event(servers, new, mids, r0)
        for uid in intents:
            valid = not any(i.client_uid == uid for i in r0.issues)
            if uid != y and valid:
                assert set(r.effective[uid]) == set(r0.effective[uid]), (uid, y)


def test_status_names_the_other_client_without_changing_the_resolution_id():
    top = C(
        "c1",
        [Placement(0, 1920, 0, 1920, 1080)],
        previous=[Placement(0, 1920, 0, 1920, 540)],
    )
    bottom = C(
        "c2",
        [Placement(0, 1920, 540, 1920, 540)],
        previous=[Placement(0, 1920, 540, 1920, 540)],
    )
    res = resolve_layout([A], [top, bottom])
    named = res.status(None, {"c1": "laptop", "c2": "desk"})
    messages = [
        i["message"] for i in named["layout_issues"] if i["kind"] == "overlap_client"
    ]
    assert messages and all("c1" not in m and "c2" not in m for m in messages)
    assert any("desk" in m or "laptop" in m for m in messages)
    assert named["layout_resolution_id"] == res.status(None)["layout_resolution_id"]
