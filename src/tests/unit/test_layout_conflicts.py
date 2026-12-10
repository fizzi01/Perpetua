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
"""Layout constraints after topology changes, on save and in the layout in force."""

import asyncio
from collections import deque
from unittest.mock import AsyncMock, MagicMock

import pytest

from event import BusEventType, ClientMonitorsUpdatedEvent
from event.notification import LayoutStatusChangedEvent, MonitorTopologyChangedEvent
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
    s._trust = MagicMock()
    s._client_locks = {}
    s._reset_layout_state()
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


def test_new_server_monitor_pushes_client_out(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    s = _server(monkeypatch, [A, B], [c])
    asyncio.run(
        s._resolve_and_publish_layout("server_monitors", server_monitors=[A, B])
    )
    assert s._layout_resolution.effective["c1"] == [_p(3840, 0, 1920, 1080)]
    assert c.placements == [_p(1920, 0, 1920, 1080)]  # intent untouched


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


def test_start_with_a_monitor_missing_keeps_the_intent(monkeypatch):
    # P12: a laptop started with the lid closed or undocked.
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(3360, 0, 1920, 1080)])
    s = _server(monkeypatch, [LAPTOP], [c])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[LAPTOP]))
    assert c.placements == [_p(3360, 0, 1920, 1080)]
    assert s.save_config.await_count == 0


def _layout_events(s, uid):
    return [
        a.kwargs["data"]
        for a in s.event_bus.dispatch.await_args_list
        if a.kwargs["event_type"] is BusEventType.CLIENT_LAYOUT_UPDATED
        and a.kwargs["data"].client_uid == uid
    ]


def test_a_server_monitor_change_repushes_unchanged_placements(monkeypatch):
    # The placement stays, but its bindings are fractions of the server edge.
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    taller = MonitorInfo(0, 0, 0, 1920, 1200, is_primary=True)
    s = _server(monkeypatch, [A], [c])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[A]))
    before = len(_layout_events(s, "c1"))
    asyncio.run(
        s._resolve_and_publish_layout("server_monitors", server_monitors=[taller])
    )
    assert s._layout_resolution.effective["c1"] == [_p(1920, 0, 1920, 1080)]
    events = _layout_events(s, "c1")
    assert len(events) == before + 1
    assert events[-1].edge_bindings == s._bindings_for(c, [taller])[0]


def test_an_empty_intent_routes_on_the_legacy_position(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    c.screen_position = "right"
    s = _server(monkeypatch, [A], [c])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[A]))
    edge, _ = s._bindings_for(c, [A])
    assert edge
    assert edge == [eb.to_dict() for eb in c.get_edge_bindings([A])]


def test_the_layout_status_is_notified_once_per_change(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    s = _server(monkeypatch, [A, B], [c])
    for _ in range(2):
        asyncio.run(
            s._resolve_and_publish_layout("server_monitors", server_monitors=[A, B])
        )
    sent = [a.args[0] for a in s._send_notification.await_args_list]
    assert len(sent) == 1
    assert isinstance(sent[0], LayoutStatusChangedEvent)
    assert sent[0].data == s.get_layout_status()
    assert sent[0].data["layout_alert"] == "update"


def test_a_returning_ghost_yields_to_a_client_placed_meanwhile(monkeypatch):
    # c1's monitor 5 was unplugged; c2 was saved where its ghost lies.
    c1 = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080, 5)])
    c2 = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    s = _server(monkeypatch, [A], [c1, c2])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[A]))
    upd = ClientMonitorsUpdatedEvent(
        client_uid="c1",
        monitors=[
            MonitorInfo(0, 0, 0, 1920, 1080).to_dict(),
            MonitorInfo(5, 1920, 0, 3840, 1080).to_dict(),
        ],
    )
    asyncio.run(s._apply_client_monitors_update(c1, upd))
    assert s._layout_resolution.effective["c2"] == [_p(1920, 0, 1920, 1080)]
    # Blocked, it stays a ghost: not an obstacle for the next save.
    assert s._layout_resolution.inactive["c1"] == {5}
    assert c1.placements == [_p(1920, 0, 1920, 1080, 5)]


def test_the_watch_loop_resolves_the_new_server_monitors(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    s = _server(monkeypatch, [A, B], [c])
    s._running = True
    s.MONITOR_WATCH_INTERVAL = 0
    s._known_monitors_signature = s._monitors_signature([A])
    monkeypatch.setattr(Screen, "get_monitors", classmethod(lambda cls: [A, B]))

    async def _notify(event):
        if isinstance(event, MonitorTopologyChangedEvent):
            s._running = False

    s._send_notification = AsyncMock(side_effect=_notify)
    asyncio.run(asyncio.wait_for(s._monitor_watch_loop(), 5))
    assert s._layout_resolution.effective["c1"] == [_p(3840, 0, 1920, 1080)]


def test_a_save_publishes_the_layout_in_force(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [c])
    asyncio.run(s.set_client_layout(c.uid, [_p(1920, 0, 1920, 1080)], True))
    assert s._layout_resolution.effective["c1"] == [_p(1920, 0, 1920, 1080)]
    event = _layout_events(s, "c1")[-1]
    assert event.edge_bindings == s._bindings_for(c, [A])[0]
    assert event.edge_bindings
    assert event.client_monitors == [m.to_dict() for m in c.monitors]


def test_an_error_in_the_layout_is_logged_as_a_warning(monkeypatch):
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
    warned = [
        c.kwargs
        for c in s._logger.warning.call_args_list
        if c.args and c.args[0] == "Layout issue"
    ]
    assert [w["state"] for w in warned] == ["error"]
    assert warned[0]["trigger"] == "client_monitors"


def test_the_ack_drops_the_update_dot_for_the_id_shown(monkeypatch):
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    s = _server(monkeypatch, [A, B], [c])
    asyncio.run(
        s._resolve_and_publish_layout("server_monitors", server_monitors=[A, B])
    )
    shown = s.get_layout_status()
    assert shown["layout_alert"] == "update"
    s._send_notification.reset_mock()

    # A stale id: newer changes arrived and still need to be seen.
    asyncio.run(s.ack_layout_update("stale"))
    assert s.get_layout_status()["layout_alert"] == "update"
    s._send_notification.assert_not_awaited()

    for _ in range(2):
        asyncio.run(s.ack_layout_update(shown["layout_resolution_id"]))
    status = s.get_layout_status()
    assert status["layout_alert"] is None
    assert status["layout_issues"] == shown["layout_issues"]
    sent = [a.args[0] for a in s._send_notification.await_args_list]
    assert len(sent) == 1
    assert isinstance(sent[0], LayoutStatusChangedEvent)
    assert sent[0].data == status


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


def test_a_rejected_client_leaves_the_whole_batch_unsaved(monkeypatch):
    a = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)])
    b = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [a, b])
    with pytest.raises(ValueError, match="not adjacent"):
        asyncio.run(
            s.set_layout(
                {
                    "c1": [_p(-1920, 0, 1920, 1080).to_dict()],
                    "c2": [_p(99999, 0, 1920, 1080).to_dict()],
                }
            )
        )
    assert a.placements == [_p(1920, 0, 1920, 1080)]
    assert b.placements == []
    assert s.save_config.await_count == 0
    s.event_bus.dispatch.assert_not_awaited()


def test_clients_of_a_batch_may_not_overlap_each_other(monkeypatch):
    a = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    b = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [a, b])
    with pytest.raises(ValueError, match="overlaps client"):
        asyncio.run(
            s.set_layout(
                {
                    "c1": [_p(1920, 0, 1920, 1080).to_dict()],
                    "c2": [_p(1920, 0, 1920, 1080).to_dict()],
                }
            )
        )
    assert a.placements == [] and b.placements == []


def test_a_ghost_moved_into_place_by_the_batch_is_an_obstacle(monkeypatch):
    # c2's placement is detached in force; the batch moves it next to the server.
    a = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    b = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(5000, 0, 1920, 1080)])
    s = _server(monkeypatch, [A], [a, b])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[A]))
    assert s._layout_resolution.inactive["c2"] == {0}
    with pytest.raises(ValueError, match="overlaps client c2"):
        asyncio.run(
            s.set_layout(
                {
                    "c1": [_p(1920, 0, 1920, 1080).to_dict()],
                    "c2": [_p(1920, 0, 1920, 1080).to_dict()],
                }
            )
        )


def test_a_batch_publishes_every_client_it_saved(monkeypatch):
    a = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    b = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    a.is_connected = b.is_connected = False
    s = _server(monkeypatch, [A], [a, b])
    asyncio.run(
        s.set_layout(
            {
                "c1": [_p(1920, 0, 1920, 1080).to_dict()],
                "c2": [_p(-1920, 0, 1920, 1080).to_dict()],
            }
        )
    )
    assert _layout_events(s, "c1") and _layout_events(s, "c2")
    assert s.save_config.await_count == 1


def test_save_rejects_a_monitor_placed_twice(monkeypatch):
    # P11
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [c])
    with pytest.raises(ValueError, match="placed twice"):
        asyncio.run(
            s.set_client_layout(
                c.uid, [_p(1920, 0, 960, 540, 0), _p(1920, 540, 960, 540, 0)], True
            )
        )


def test_save_fits_the_monitor_size(monkeypatch):
    # P11
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [c])
    asyncio.run(s.set_client_layout(c.uid, [_p(1920, 0, 100, 100, 0)], True))
    assert c.placements == [_p(1920, 0, 1920, 1080, 0)]


def test_save_needs_the_server_monitors(monkeypatch):
    # P11: without them the adjacency check was skipped.
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [], [c])
    with pytest.raises(ValueError, match="Server monitors unknown"):
        asyncio.run(s.set_client_layout(c.uid, [_p(99999, 99999, 100, 100, 0)], True))


def test_save_keeps_a_ghost_of_a_missing_client_monitor(monkeypatch):
    # Monitor 5 is unplugged on the client: its placement is kept as it is.
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [c])
    ghost = _p(-500, -500, 800, 600, 5)
    asyncio.run(s.set_client_layout(c.uid, [_p(1920, 0, 1920, 1080), ghost], True))
    assert c.placements == [_p(1920, 0, 1920, 1080), ghost]


def test_save_keeps_a_detached_ghost_only_as_it_was_saved(monkeypatch):
    # A server monitor is gone: the editor sends the ghost back unchanged.
    stored = _p(3360, 0, 1920, 1080)
    c = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [stored])
    s = _server(monkeypatch, [LAPTOP], [c])
    asyncio.run(s.set_client_layout(c.uid, [stored], True))
    assert c.placements == [stored]
    with pytest.raises(ValueError, match="not adjacent"):
        asyncio.run(s.set_client_layout(c.uid, [stored.moved(100, 0)], True))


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
        asyncio.run(s.set_client_layout(c1.uid, [_p(1920, 0, 1920, 1080)], True))


def test_save_ignores_another_clients_ghost(monkeypatch):
    c1 = _client("c1", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    c2 = _client("c2", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080, 7)])
    s = _server(monkeypatch, [A], [c1, c2])
    s._layout_resolution = LayoutResolution(effective={"c2": []}, inactive={"c2": {7}})
    asyncio.run(s.set_client_layout(c1.uid, [_p(1920, 0, 1920, 1080)], True))
    assert c1.placements == [_p(1920, 0, 1920, 1080)]


def _named(uid, name, monitors, placements):
    c = _client(uid, monitors, placements)
    c.host_name = name
    return c


def test_a_save_error_names_the_other_client(monkeypatch):
    a = _named("c1", "laptop", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    b = _named("c2", "desk", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [a, b])
    with pytest.raises(ValueError) as err:
        asyncio.run(
            s.set_layout(
                {
                    "c1": [_p(1920, 0, 1920, 1080).to_dict()],
                    "c2": [_p(1920, 0, 1920, 1080).to_dict()],
                }
            )
        )
    assert "overlaps client laptop" in str(err.value) or "overlaps client desk" in str(
        err.value
    )
    assert "c1" not in str(err.value).split(":", 1)[1]
    assert "c2" not in str(err.value).split(":", 1)[1]


def test_the_layout_status_and_log_name_the_other_client(monkeypatch):
    top = _named(
        "c1", "laptop", [MonitorInfo(0, 0, 0, 1920, 1080)], [_p(1920, 0, 1920, 1080)]
    )
    bottom = _named(
        "c2", "desk", [MonitorInfo(0, 0, 0, 1920, 540)], [_p(1920, 540, 1920, 540)]
    )
    s = _server(monkeypatch, [A], [top, bottom])
    asyncio.run(s._resolve_and_publish_layout("start", server_monitors=[A]))
    overlaps = [
        i
        for i in s.get_layout_status()["layout_issues"]
        if i["kind"] == "overlap_client"
    ]
    assert overlaps
    for i in overlaps:
        other = i["other"]["client_uid"]
        assert {"c1": "laptop", "c2": "desk"}[other] in i["message"]
        assert other not in i["message"]
    logged = [
        c.kwargs.get("detail", "")
        for c in s._logger.warning.call_args_list + s._logger.info.call_args_list
        if c.args and c.args[0] == "Layout issue"
    ]
    assert any(
        "overlaps client laptop" in d or "overlaps client desk" in d for d in logged
    )


def test_a_batch_save_is_logged_once(monkeypatch):
    a = _named("c1", "laptop", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    b = _named("c2", "desk", [MonitorInfo(0, 0, 0, 1920, 1080)], [])
    s = _server(monkeypatch, [A], [a, b])
    asyncio.run(
        s.set_layout(
            {
                "c1": [_p(1920, 0, 1920, 1080).to_dict()],
                "c2": [],
            }
        )
    )
    saved = [
        c for c in s._logger.info.call_args_list if c.args and c.args[0] == "Layout set"
    ]
    assert len(saved) == 1
    assert saved[0].kwargs["placements"] == {"laptop": 1, "desk": 0}
