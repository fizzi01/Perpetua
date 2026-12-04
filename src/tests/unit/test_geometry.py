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
"""One geometry for server monitors and client placements (model.geometry, model.placement)."""

import dataclasses
import random
import timeit

import pytest

from model.client import ClientObj
from model.geometry import Edge, bounding_box, shared_edges
from model.monitor import MonitorInfo
from model.placement import Placement
from utils.screen import (
    MonitorLayout,
    compute_edge_bindings,
    compute_intra_client_bindings,
    fit_placements,
    resize_placement,
)

SERVER = MonitorInfo(0, 0, 0, 1920, 1080, is_primary=True)

# Expected values below were produced by the dict-based code on master before
# the refactor, so these tables pin today's behaviour.
EDGE_CASES = [
    ((1920, 0, 1280, 1080), [("right", 0.0, 1.0, "left", 0.0, 1.0)]),
    (
        (1921, 200, 1280, 720),
        [("right", 0.18518518518518517, 0.8518518518518519, "left", 0.0, 1.0)],
    ),
    ((1922, 0, 1280, 1080), [("right", 0.0, 1.0, "left", 0.0, 1.0)]),
    ((1923, 0, 1280, 1080), []),
    (
        (-1280, -100, 1280, 800),
        [("left", 0.0, 0.6481481481481481, "right", 0.125, 1.0)],
    ),
    ((0, -800, 1280, 800), [("top", 0.0, 0.6666666666666666, "bottom", 0.0, 1.0)]),
    (
        (320, 1080, 1280, 720),
        [("bottom", 0.16666666666666666, 0.8333333333333334, "top", 0.0, 1.0)],
    ),
    ((1919, 0, 100, 100), [("right", 0.0, 0.09259259259259259, "left", 0.0, 1.0)]),
    ((1920, 1080, 100, 100), []),
    ((1920, -100, 800, 100), []),
    (
        (-1280, 1078, 1280, 800),
        [("left", 0.9981481481481481, 1.0, "right", 0.0, 0.0025)],
    ),
    ((500, 500, 100, 100), []),
    (
        (1920, 500, 1280, 1080),
        [("right", 0.46296296296296297, 1.0, "left", 0.0, 0.5370370370370371)],
    ),
]
INTRA_CASES = [
    (
        (0, 0, 1920, 1080),
        (1920, 0, 1280, 720),
        [
            (0, "right", 0.0, 0.6666666666666666, "left", 0.0, 1.0),
            (1, "left", 0.0, 1.0, "right", 0.0, 0.6666666666666666),
        ],
    ),
    (
        (0, 0, 1080, 1920),
        (0, 1921, 1080, 1920),
        [
            (0, "bottom", 0.0, 1.0, "top", 0.0, 1.0),
            (1, "top", 0.0, 1.0, "bottom", 0.0, 1.0),
        ],
    ),
    (
        (0, 0, 1920, 1080),
        (1922, 500, 800, 600),
        [
            (0, "right", 0.46296296296296297, 1.0, "left", 0.0, 0.9666666666666667),
            (1, "left", 0.0, 0.9666666666666667, "right", 0.46296296296296297, 1.0),
        ],
    ),
    ((0, 0, 1920, 1080), (1923, 0, 800, 600), []),
    ((0, 0, 1920, 1080), (-800, -600, 800, 600), []),
    (
        (0, 0, 1920, 1080),
        (100, -600, 800, 600),
        [
            (0, "top", 0.052083333333333336, 0.46875, "bottom", 0.0, 1.0),
            (1, "bottom", 0.0, 1.0, "top", 0.052083333333333336, 0.46875),
        ],
    ),
]
RESIZE_CASES = [
    ((-1280, 0, 1280, 800), (1440, 900), (-1440, 0, 1440, 900)),
    ((1920, 100, 1280, 800), (960, 600), (1920, 100, 960, 600)),
    ((0, -800, 1280, 800), (1440, 900), (0, -900, 1440, 900)),
    ((0, 1080, 1280, 800), (1440, 900), (0, 1080, 1440, 900)),
    ((-1279, -801, 1280, 800), (640, 480), (-639, -481, 640, 480)),
    ((3000, 3000, 100, 100), (50, 50), (3000, 3000, 50, 50)),
]


def _old_has_neighbor(layout, monitor, edge, at):
    """The four has_neighbor_* methods as they were on master."""
    for m in layout.monitors:
        if m.monitor_id == monitor.monitor_id:
            continue
        if edge is Edge.LEFT:
            if m.max_x <= monitor.min_x and m.min_y <= at < m.max_y:
                if monitor.min_x - m.max_x <= 2:
                    return True
        elif edge is Edge.RIGHT:
            if m.min_x >= monitor.max_x and m.min_y <= at < m.max_y:
                if m.min_x - monitor.max_x <= 2:
                    return True
        elif edge is Edge.TOP:
            if m.max_y <= monitor.min_y and m.min_x <= at < m.max_x:
                if monitor.min_y - m.max_y <= 2:
                    return True
        elif m.min_y >= monitor.max_y and m.min_x <= at < m.max_x:
            if m.min_y - monitor.max_y <= 2:
                return True
    return False


def _old_has_neighbor_right(layout, monitor, y):
    for m in layout.monitors:
        if m.monitor_id == monitor.monitor_id:
            continue
        if m.min_x >= monitor.max_x and m.min_y <= y < m.max_y:
            if m.min_x - monitor.max_x <= 2:
                return True
    return False


def _rand_monitors(rng):
    mons = []
    for i in range(rng.randint(1, 4)):
        w, h = rng.choice([800, 1440, 1920]), rng.choice([600, 900, 1080])
        x = rng.choice([0, 1920, -w, rng.randint(-2000, 2000)]) + rng.randint(-3, 3)
        y = rng.choice([0, 1080, -h, rng.randint(-1200, 1200)]) + rng.randint(-3, 3)
        mons.append(MonitorInfo(i, x, y, x + w, y + h))
    return tuple(mons)


def _rand_pair(rng):
    small = rng.random() < 0.5
    if small:
        dims = [rng.randint(1, 6) for _ in range(4)]
    else:
        dims = [rng.choice([100, 800, 1080, 1920]) for _ in range(4)]
    w1, h1, w2, h2 = dims
    x2 = rng.choice([w1, -w2, rng.randint(-w2, w1)]) + rng.randint(-3, 3)
    y2 = rng.choice([h1, -h2, rng.randint(-h2, h1)]) + rng.randint(-3, 3)
    return Placement(0, 0, 0, w1, h1), Placement(1, x2, y2, w2, h2)


class TestTypes:
    def test_mixin_adds_no_fields_to_monitor_info(self):
        assert [f.name for f in dataclasses.fields(MonitorInfo)] == [
            "monitor_id",
            "min_x",
            "min_y",
            "max_x",
            "max_y",
            "is_primary",
            "name",
            "scaling_factor",
        ]

    def test_monitor_and_placement_share_geometry(self):
        p = Placement(0, 1920, 0, 1920, 1080)
        assert SERVER.abuts(p) and p.abuts(SERVER) and not SERVER.overlaps(p)
        assert p.moved(-1, 0).overlaps(SERVER)
        assert bounding_box([SERVER, p]) == (0, 0, 3840, 1080)

    def test_placement_roundtrip_hash_and_frozen(self):
        d = {
            "client_monitor_id": 2,
            "workspace_x": -5,
            "workspace_y": 7,
            "width": 10,
            "height": 20,
        }
        p = Placement.from_dict(d)
        assert p.to_dict() == d
        assert Placement.coerce(p) is p
        assert len({p, Placement.from_dict(d)}) == 1
        with pytest.raises(dataclasses.FrozenInstanceError):
            p.workspace_x = 1

    @pytest.mark.parametrize(
        "bad",
        [
            {"client_monitor_id": 0, "width": 0, "height": 5},
            {"client_monitor_id": 0, "width": 5, "height": -1},
            {"client_monitor_id": 0, "height": 5},
            {"width": 5, "height": 5},
            {"client_monitor_id": "x", "width": 5, "height": 5},
            {"client_monitor_id": 0, "width": None, "height": 5},
        ],
    )
    def test_from_dict_rejects(self, bad):
        with pytest.raises(ValueError):
            Placement.from_dict(bad)

    def test_client_drops_a_bad_stored_placement_like_a_bad_monitor(self):
        good = Placement(1, 1920, 0, 1280, 800)
        c = ClientObj(
            uid="c1",
            ip_addresses="10.0.0.2",
            placements=[
                good.to_dict(),
                {"client_monitor_id": 2, "width": 0, "height": 5},
            ],
        )
        assert c.placements == [good]
        assert ClientObj.from_dict(c.to_dict()).placements == [good]

    def test_client_monitor_ids(self):
        c = ClientObj(uid="c1", ip_addresses="10.0.0.2")
        assert c.monitor_ids is None
        c.monitors = [MonitorInfo(3, 0, 0, 10, 10), MonitorInfo(5, 10, 0, 20, 10)]
        assert c.monitor_ids == frozenset({3, 5})


class TestEdge:
    def test_values_are_the_wire_strings(self):
        assert [e.value for e in Edge] == ["left", "right", "top", "bottom"]
        assert Edge("left") is Edge.LEFT and Edge.LEFT == "left"

    def test_parse(self):
        assert Edge.parse("top") is Edge.TOP and Edge.parse(Edge.TOP) is Edge.TOP
        assert Edge.parse(None) is None and Edge.parse("") is None
        assert Edge.parse("diagonal") is None and Edge.parse(3) is None

    def test_opposite_outward_vertical(self):
        assert all(e.opposite.opposite is e and e.opposite is not e for e in Edge)
        for e in Edge:
            dx, dy = e.outward
            assert (dx != 0) == e.vertical and abs(dx) + abs(dy) == 1
            ox, oy = e.opposite.outward
            assert (ox, oy) == (-dx, -dy)


class TestSharedEdges:
    @pytest.mark.parametrize("box, expected", EDGE_CASES)
    def test_edge_bindings_match_master(self, box, expected):
        got = [
            (
                b.server_edge.value,
                b.server_axis_start,
                b.server_axis_end,
                b.client_edge.value,
                b.client_axis_start,
                b.client_axis_end,
            )
            for b in compute_edge_bindings(Placement(3, *box), [SERVER])
        ]
        assert got == expected

    @pytest.mark.parametrize("a, b, expected", INTRA_CASES)
    def test_intra_bindings_match_master(self, a, b, expected):
        got = [
            (
                d["src_monitor_id"],
                d["src_edge"],
                d["src_axis_start"],
                d["src_axis_end"],
                d["dst_edge"],
                d["dst_axis_start"],
                d["dst_axis_end"],
            )
            for d in compute_intra_client_bindings([Placement(0, *a), Placement(1, *b)])
        ]
        assert got == expected

    @pytest.mark.parametrize("box, size, expected", RESIZE_CASES)
    def test_resize_matches_master(self, box, size, expected):
        r = resize_placement(Placement(0, *box), *size, [SERVER])
        assert (r.workspace_x, r.workspace_y, r.width, r.height) == expected

    def test_abuts_is_exactly_an_intra_warp(self):
        rng = random.Random(3)
        for _ in range(20000):
            a, b = _rand_pair(rng)
            warp = bool(compute_intra_client_bindings([a, b]))
            assert a.abuts(b) == warp == b.abuts(a) == bool(shared_edges(a, b))


class TestMonitorLayout:
    def test_has_neighbor_and_bbox_match_master(self):
        rng = random.Random(9)
        for _ in range(5000):
            mons = _rand_monitors(rng)
            layout = MonitorLayout(monitors=mons)
            assert layout.virtual_bbox == (
                min(m.min_x for m in mons),
                min(m.min_y for m in mons),
                max(m.max_x for m in mons),
                max(m.max_y for m in mons),
            )
            for m in mons:
                for e in Edge:
                    at = rng.randint(-2500, 2500)
                    assert layout.has_neighbor(m, e, at) == _old_has_neighbor(
                        layout, m, e, at
                    )

    def test_empty_layout(self):
        assert MonitorLayout().virtual_bbox == (0, 0, 0, 0)

    def test_has_neighbor_costs_no_more_than_master(self):
        mons = tuple(
            MonitorInfo(i, 1920 * i, 0, 1920 * (i + 1), 1080) for i in range(3)
        )
        layout = MonitorLayout(monitors=mons)
        t_old = min(
            timeit.repeat(
                lambda: _old_has_neighbor_right(layout, mons[0], 500),
                number=20000,
                repeat=7,
            )
        )
        t_new = min(
            timeit.repeat(
                lambda: layout.has_neighbor(mons[0], Edge.RIGHT, 500),
                number=20000,
                repeat=7,
            )
        )
        assert t_new <= t_old * 1.1


class TestFitPlacements:
    def test_each_placement_takes_its_monitor_size(self):
        client_monitors = [
            MonitorInfo(0, 0, 0, 2560, 1440),
            MonitorInfo(1, 2560, 0, 4480, 1080),
        ]
        ps = [
            Placement(0, 1920, 0, 1920, 1080),
            Placement(1, 3840, 0, 1920, 1080),
            Placement(7, -1920, 0, 1920, 1080),
        ]
        out = fit_placements(ps, client_monitors, [SERVER])
        assert out[0] == resize_placement(ps[0], 2560, 1440, [SERVER])
        # Same size, and a monitor the client lacks: unchanged.
        assert out[1] == ps[1] and out[2] == ps[2]

    def test_a_zero_size_monitor_is_ignored(self):
        ps = [Placement(0, 1920, 0, 1920, 1080)]
        assert fit_placements(ps, [MonitorInfo(0, 0, 0, 0, 0)], [SERVER]) == ps
