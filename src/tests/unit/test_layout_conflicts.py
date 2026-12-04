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
"""Layout constraints after topology changes. xfail markers name the phase that fixes them."""

import asyncio
from collections import deque
from unittest.mock import AsyncMock, MagicMock

import pytest

from event import ClientMonitorsUpdatedEvent
from input.utils import EdgeDetector
from model.client import ClientObj
from model.monitor import MonitorInfo
from model.placement import Placement
from service.server import Server
from utils.screen import LayoutResolution, MonitorLayout, Screen, resize_placement

A = MonitorInfo(0, 0, 0, 1920, 1080, is_primary=True)
B = MonitorInfo(1, 1920, 0, 3840, 1080)
LAPTOP = MonitorInfo(0, 0, 0, 1440, 900, is_primary=True)
EXT = MonitorInfo(1, 1440, 0, 3360, 1080)


def _p(x, y, w, h, mid=0):
    return Placement(mid, x, y, w, h)


def _client(uid, monitors, placements):
    c = ClientObj(
        uid=uid, ip_addresses="10.0.0.2", monitors=monitors, placements=placements
    )
    c.is_connected = True
    return c


def _server(monkeypatch, monitors, clients):
    s = object.__new__(Server)
    s._logger = MagicMock()
    s.config = MagicMock()
    s.config.get_clients = lambda: list(clients)
    s.config.get_client = lambda uid=None: next(
        (c for c in clients if c.uid == uid), None
    )
    s.save_config = AsyncMock()
    s.event_bus = MagicMock(dispatch=AsyncMock())
    s._send_notification = AsyncMock()
    s._client_locks = {}
    # What Server.__init__ sets once F1c and F3 land; harmless before.
    s._layout_lock = asyncio.Lock()
    s._layout_resolution = None
    s._layout_acked_id = None
    monkeypatch.setattr(
        Screen, "get_monitors_cached", classmethod(lambda cls: list(monitors))
    )
    monkeypatch.setattr("utils.screen._base.invalidate_monitors_cache", lambda: None)
    return s


def test_seam_between_server_monitors_is_not_an_edge():
    # Documents P1-runtime: why a pushed placement is needed at all.
    history = deque([(1879 + 5 * i, 500) for i in range(9)])
    edge = EdgeDetector.is_at_edge(
        history, 1919, 500, MonitorLayout(monitors=(A, B)), False
    )
    assert edge is None


@pytest.mark.xfail(
    strict=True, reason="F3: overlap with a new server monitor is pushed out"
)
def test_new_server_monitor_pushes_client_out(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    s = _server(monkeypatch, [A, B], [c])
    asyncio.run(
        s._resolve_and_publish_layout("server_monitors", server_monitors=[A, B])
    )
    assert s._layout_resolution.effective["c1"] == [_p(3840, 0, 1920, 1080)]
    assert c.placements == [_p(1920, 0, 1920, 1080)]  # intent untouched


@pytest.mark.xfail(strict=True, reason="F3: a missing server monitor makes a ghost")
def test_unplug_replug_keeps_layout(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(3360, 0, 1920, 1080)])
    s = _server(monkeypatch, [LAPTOP], [c])
    asyncio.run(
        s._resolve_and_publish_layout("server_monitors", server_monitors=[LAPTOP])
    )
    assert c.placements and s._layout_resolution.effective["c1"] == []
    asyncio.run(
        s._resolve_and_publish_layout("server_monitors", server_monitors=[LAPTOP, EXT])
    )
    assert s._layout_resolution.effective["c1"] == [_p(3360, 0, 1920, 1080)]


@pytest.mark.xfail(strict=True, reason="F3: a grown client may not cover its neighbour")
def test_grow_over_neighbour_keeps_previous(monkeypatch):
    top = _client("c1", [MonitorInfo(0, 0, 0, 1920, 540)], [_p(1920, 0, 1920, 540)])
    bottom = _client(
        "c2", [MonitorInfo(0, 0, 0, 1920, 540)], [_p(1920, 540, 1920, 540)]
    )
    s = _server(monkeypatch, [A], [top, bottom])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[A]))
    upd = ClientMonitorsUpdatedEvent(
        client_uid="c1", monitors=[MonitorInfo(0, 0, 0, 1920, 1080).to_dict()]
    )
    asyncio.run(s._apply_client_monitors_update(top, upd))
    res = s._layout_resolution
    assert res.effective["c1"] == [_p(1920, 0, 1920, 540)]
    assert res.alert(None) == "error"


def test_resize_keeps_touching_length():
    p = resize_placement(_p(1920, -500, 1920, 1080), 1920, 400, [A])
    assert p.workspace_y == 0  # touched 580 px before, all 400 px now


@pytest.mark.xfail(strict=True, reason="F3: no routing to a monitor the client lacks")
def test_connect_skips_missing_client_monitor(monkeypatch):
    c = _client(
        "c1",
        [MonitorInfo(0, 0, 0, 1920, 1080)],
        [_p(1920, 0, 1920, 1080, 0), _p(-1920, 0, 1920, 1080, 5)],
    )
    s = _server(monkeypatch, [A], [c])
    asyncio.run(s._on_client_connected(c, []))
    ev = next(
        a.kwargs["data"]
        for a in s.event_bus.dispatch.await_args_list
        if hasattr(a.kwargs["data"], "streams")
    )
    assert {b["client_monitor_id"] for b in ev.edge_bindings} == {0}


@pytest.mark.xfail(
    strict=True, reason="F3: the legacy position is used only with an empty intent"
)
def test_ghosts_do_not_resurrect_the_legacy_position(monkeypatch):
    # P4: the only placement becomes a ghost; routing must not fall back to
    # screen_position, which lands on the other client.
    other = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1440, 0, 1920, 1080)])
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(3360, 0, 1920, 1080)])
    c.screen_position = "right"
    s = _server(monkeypatch, [LAPTOP], [c, other])
    asyncio.run(
        s._resolve_and_publish_layout("server_monitors", server_monitors=[LAPTOP])
    )
    assert c.placements == [_p(3360, 0, 1920, 1080)]
    assert s._bindings_for(c, [LAPTOP]) == ([], [])


@pytest.mark.xfail(strict=True, reason="F3: start does not drop or save the layout")
def test_start_with_a_monitor_missing_keeps_the_intent(monkeypatch):
    # P12: a laptop started with the lid closed or undocked.
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(3360, 0, 1920, 1080)])
    s = _server(monkeypatch, [LAPTOP], [c])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[LAPTOP]))
    assert c.placements == [_p(3360, 0, 1920, 1080)]
    assert s.save_config.await_count == 0


@pytest.mark.xfail(
    strict=True, reason="F6: clients saved together are validated as one picture"
)
def test_two_clients_can_swap_places(monkeypatch):
    # P6
    a = _client("c1", [MonitorInfo(0, 0, 0, 1920, 540)], [_p(1920, 0, 1920, 540)])
    b = _client("c2", [MonitorInfo(0, 0, 0, 1920, 540)], [_p(1920, 540, 1920, 540)])
    s = _server(monkeypatch, [A], [a, b])
    asyncio.run(
        s.set_layout(
            {
                "c1": [_p(1920, 540, 1920, 540).to_dict()],
                "c2": [_p(1920, 0, 1920, 540).to_dict()],
            }
        )
    )
    assert a.placements == [_p(1920, 540, 1920, 540)]
    assert b.placements == [_p(1920, 0, 1920, 540)]
    assert s.save_config.await_count == 1


def test_save_rejects_a_monitor_placed_twice(monkeypatch):
    # P11
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [c])
    with pytest.raises(ValueError, match="placed twice"):
        asyncio.run(
            s._set_client_layout_locked(
                c, [_p(1920, 0, 960, 540, 0), _p(1920, 540, 960, 540, 0)], True
            )
        )


def test_save_fits_the_monitor_size(monkeypatch):
    # P11
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [c])
    asyncio.run(s._set_client_layout_locked(c, [_p(1920, 0, 100, 100, 0)], True))
    assert c.placements == [_p(1920, 0, 1920, 1080, 0)]


def test_save_needs_the_server_monitors(monkeypatch):
    # P11: without them the adjacency check was skipped.
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [], [c])
    with pytest.raises(ValueError, match="Server monitors unknown"):
        asyncio.run(
            s._set_client_layout_locked(c, [_p(99999, 99999, 100, 100, 0)], True)
        )


def test_save_keeps_a_ghost_of_a_missing_client_monitor(monkeypatch):
    # Monitor 5 is unplugged on the client: its placement is kept as it is.
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [c])
    ghost = _p(-500, -500, 800, 600, 5)
    asyncio.run(s._set_client_layout_locked(c, [_p(1920, 0, 1920, 1080), ghost], True))
    assert c.placements == [_p(1920, 0, 1920, 1080), ghost]


def test_save_keeps_a_detached_ghost_only_as_it_was_saved(monkeypatch):
    # A server monitor is gone: the editor sends the ghost back unchanged.
    stored = _p(3360, 0, 1920, 1080)
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [stored])
    s = _server(monkeypatch, [LAPTOP], [c])
    asyncio.run(s._set_client_layout_locked(c, [stored], True))
    assert c.placements == [stored]
    with pytest.raises(ValueError, match="not adjacent"):
        asyncio.run(s._set_client_layout_locked(c, [stored.moved(100, 0)], True))


def test_save_may_not_cover_another_clients_layout_in_force(monkeypatch):
    # c2's intent is elsewhere, but the resolver moved it next to the server.
    c1 = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    c2 = _client(
        "c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, -1080, 1920, 1080)]
    )
    s = _server(monkeypatch, [A], [c1, c2])
    s._layout_resolution = LayoutResolution(
        effective={"c2": [_p(1920, 0, 1920, 1080)]}, inactive={"c2": set()}
    )
    with pytest.raises(ValueError, match="overlaps client c2"):
        asyncio.run(s._set_client_layout_locked(c1, [_p(1920, 0, 1920, 1080)], True))


def test_save_ignores_another_clients_ghost(monkeypatch):
    c1 = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    c2 = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080, 7)])
    s = _server(monkeypatch, [A], [c1, c2])
    s._layout_resolution = LayoutResolution(effective={"c2": []}, inactive={"c2": {7}})
    asyncio.run(s._set_client_layout_locked(c1, [_p(1920, 0, 1920, 1080)], True))
    assert c1.placements == [_p(1920, 0, 1920, 1080)]
