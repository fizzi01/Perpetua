"""
Unit tests for mouse module components.
Tests EdgeDetector, ServerMouseListener, ServerMouseController, and ClientMouseController.
"""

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
from tests.unit import _MOCK_PYNPUT

import asyncio
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from event import (
    BusEventType,
    MouseEvent,
    ActiveScreenChangedEvent,
    ClientConnectedEvent,
    ClientDisconnectedEvent,
    ClientActiveEvent,
    ClientLayoutUpdatedEvent,
    CrossScreenCommandEvent,
)

from model.client import ScreenPosition
from network.stream import StreamType

_MOCK_PYNPUT()

from model.geometry import Edge  # noqa: E402
from input.mouse._base import (  # noqa: E402
    EdgeDetector,
    ServerMouseListener,
    ServerMouseController,
    ClientMouseController,
    ButtonMapping,
)
from utils.screen import MonitorLayout  # noqa: E402


def _patch_screen_geometry(w: int, h: int):
    # Patch every Screen accessor the mouse code uses so the listener
    # and controller see a single (w, h) display at origin (0, 0).
    layout = MonitorLayout.from_bboxes([(0, 0, w, h)])
    return [
        patch("input.mouse._base.Screen.get_size", return_value=(w, h)),
        patch(
            "input.mouse._base.Screen.get_virtual_bbox",
            return_value=(0, 0, w, h),
        ),
        patch(
            "input.mouse._base.Screen.get_monitor_layout",
            return_value=layout,
        ),
    ]


from contextlib import ExitStack  # noqa: E402


class _ScreenGeometry:
    def __init__(self, w: int, h: int):
        self._patches = _patch_screen_geometry(w, h)
        self._stack = ExitStack()

    def __enter__(self):
        for p in self._patches:
            self._stack.enter_context(p)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._stack.close()


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def mock_stream_handler():
    """Mock StreamHandler for testing."""
    handler = AsyncMock()
    handler.send = AsyncMock()
    handler.register_receive_callback = MagicMock()
    return handler


@pytest.fixture
def mock_mouse_listener():
    """Mock pynput MouseListener."""
    listener = MagicMock()
    listener.start = MagicMock()
    listener.stop = MagicMock()
    listener.is_alive = MagicMock(return_value=False)
    return listener


@pytest.fixture
def mock_mouse_controller():
    """Mock pynput MouseController."""
    controller = MagicMock()
    controller.position = (0, 0)
    controller.move = MagicMock()
    controller.press = MagicMock()
    controller.release = MagicMock()
    controller.scroll = MagicMock()
    return controller


@pytest.fixture
def layout():
    """A single 1920x1080 monitor at the origin."""
    return MonitorLayout.from_bboxes([(0, 0, 1920, 1080)])


# ============================================================================
# EdgeDetector Tests
# ============================================================================


class TestEdgeDetector:
    """Test EdgeDetector functionality."""

    def test_is_at_edge_left_moving_left(self, layout):
        """Test detection of left edge when moving left."""
        movement_history = [
            (10, 500),
            (8, 500),
            (6, 500),
            (4, 500),
            (2, 500),
            (0, 500),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 0, 500, layout, False)
        assert edge == Edge.LEFT

    def test_is_at_edge_right_moving_right(self, layout):
        """Test detection of right edge when moving right."""
        movement_history = [
            (1910, 500),
            (1912, 500),
            (1914, 500),
            (1916, 500),
            (1918, 500),
            (1919, 500),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 1919, 500, layout, False)
        assert edge == Edge.RIGHT

    def test_is_at_edge_top_moving_top(self, layout):
        """Test detection of top edge when moving up."""
        movement_history = [
            (500, 10),
            (500, 8),
            (500, 6),
            (500, 4),
            (500, 2),
            (500, 0),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 500, 0, layout, False)
        assert edge == Edge.TOP

    def test_is_at_edge_bottom_moving_bottom(self, layout):
        """Test detection of bottom edge when moving down."""
        movement_history = [
            (500, 1070),
            (500, 1072),
            (500, 1074),
            (500, 1076),
            (500, 1078),
            (500, 1079),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 500, 1079, layout, False)
        assert edge == Edge.BOTTOM

    def test_is_at_edge_at_left_but_moving_right(self, layout):
        """Test no detection when at left edge but moving right."""
        movement_history = [
            (0, 500),
            (2, 500),
            (4, 500),
            (6, 500),
            (8, 500),
            (10, 500),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 0, 500, layout, False)
        assert edge is None

    def test_is_at_edge_moving_left_but_not_at_edge(self, layout):
        """Test no detection when moving left but not at edge."""
        movement_history = [
            (110, 500),
            (108, 500),
            (106, 500),
            (104, 500),
            (102, 500),
            (100, 500),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 100, 500, layout, False)
        assert edge is None

    def test_is_at_edge_while_dragging(self, layout):
        """Test no detection when dragging."""
        movement_history = [
            (10, 500),
            (8, 500),
            (6, 500),
            (4, 500),
            (2, 500),
            (0, 500),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 0, 500, layout, True)
        assert edge is None

    def test_is_at_edge_erratic_movement(self, layout):
        """Test no detection with erratic movement."""
        movement_history = [
            (10, 500),
            (5, 500),
            (15, 500),
            (3, 500),
            (12, 500),
            (0, 500),
        ]
        edge = EdgeDetector.is_at_edge(movement_history, 0, 500, layout, False)
        assert edge is None

    def test_pushed_edge_needs_the_bound_and_an_outward_delta(self):
        """A clamped cursor reports its bound; only the delta says it pushes on."""
        layout = MonitorLayout.from_bboxes([(0, 0, 1920, 1080)])
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 960, 0), 0, -5)
            == Edge.TOP
        )
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 960, 1079), 0, 5)
            == Edge.BOTTOM
        )
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 0, 500), -5, 0)
            == Edge.LEFT
        )
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 1919, 500), 5, 0)
            == Edge.RIGHT
        )
        # On the bound but sliding along it, or pulling back in.
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 960, 0), 7, 0)
            is None
        )
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 960, 0), 0, 3)
            is None
        )
        # Pushing outward one pixel short of the bound.
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 960, 1), 0, -5)
            is None
        )

    def test_pushed_edge_ignores_an_edge_shared_with_a_neighbour(self):
        layout = MonitorLayout.from_bboxes([(0, 0, 1920, 1080), (1920, 0, 3840, 1080)])
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 1919, 500), 5, 0)
            is None
        )
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 3839, 500), 5, 0)
            == Edge.RIGHT
        )

    def test_pushed_edge_in_a_corner_follows_the_delta(self):
        layout = MonitorLayout.from_bboxes([(0, 0, 1920, 1080)])
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 0, 0), 0, -5)
            == Edge.TOP
        )
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 0, 0), -5, 0)
            == Edge.LEFT
        )
        # Both outward: the horizontal edge wins, as in the direction vote.
        assert (
            EdgeDetector.pushed_edge(EdgeDetector.outer_edges(layout, 0, 0), -5, -5)
            == Edge.LEFT
        )


# ============================================================================
# ServerMouseListener Tests
# ============================================================================


class TestServerMouseListener:
    """Test ServerMouseListener functionality."""

    @pytest.mark.anyio
    async def test_start_creates_and_starts_listener(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Test that start() creates and starts a mouse listener."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
            mock_mouse_listener.is_alive.return_value = False

            result = listener.start()

            assert result is True
            mock_mouse_listener.start.assert_called_once()

    @pytest.mark.anyio
    async def test_stop_stops_listener(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Test that stop() stops the mouse listener."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
            listener._listener = mock_mouse_listener
            mock_mouse_listener.is_alive.return_value = True

            result = listener.stop()

            assert result is True
            mock_mouse_listener.stop.assert_called_once()

    @pytest.mark.anyio
    async def test_on_client_connected_adds_to_active_screens(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Test that client connection adds to active screens."""
        listener = ServerMouseListener(
            event_bus,
            mock_stream_handler,
            mock_stream_handler,
            filtering=False,
        )

        event = ClientConnectedEvent(
            client_uid="client1",
            streams=[StreamType.MOUSE, StreamType.KEYBOARD],
        )

        await listener._on_client_connected(event)

        assert "client1" in listener._active_clients
        assert listener._active_clients["client1"] is True

    @pytest.mark.anyio
    async def test_on_client_connected_ignores_without_mouse_stream(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Test that client without mouse stream is not added."""
        listener = ServerMouseListener(
            event_bus,
            mock_stream_handler,
            mock_stream_handler,
            filtering=False,
        )

        event = ClientConnectedEvent(
            client_uid="client1",
            streams=[StreamType.KEYBOARD],  # No MOUSE stream
        )

        await listener._on_client_connected(event)

        assert "client1" not in listener._active_clients

    @pytest.mark.anyio
    async def test_on_client_disconnected_removes_from_active_screens(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Test that client disconnection removes from active screens."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
            listener._active_clients["client1"] = True
            listener._listening = True

            event = ClientDisconnectedEvent(
                client_uid="client1",
                streams=[StreamType.MOUSE],
            )

            await listener._on_client_disconnected(event)

            assert "client1" not in listener._active_clients

    @pytest.mark.anyio
    async def test_on_client_disconnected_stops_listening_when_empty(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Test that listener flag is set to false when all clients disconnect."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
            listener._active_clients["client1"] = True
            listener._listening = True

            event = ClientDisconnectedEvent(
                client_uid="client1",
                streams=[StreamType.MOUSE],
            )

            await listener._on_client_disconnected(event)

            assert listener._listening is False

    @pytest.mark.anyio
    async def test_on_active_screen_changed_starts_listening(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Test that active screen change starts listening."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
            listener._listening = False

            event = ActiveScreenChangedEvent(
                active_screen="client1",
                source="server",
                position=(0.5, 0.5),
            )

            await listener._on_active_screen_changed(event)

            assert listener._listening is True
            assert len(listener._movement_history) == 0

    @pytest.mark.anyio
    async def test_on_active_screen_changed_stops_listening(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Test that active screen change to None stops listening."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
            listener._listening = True

            event = ActiveScreenChangedEvent(
                active_screen=None,
                source="server",
                position=(0.5, 0.5),
            )

            await listener._on_active_screen_changed(event)

            assert listener._listening is False

    @pytest.mark.anyio
    async def test_recross_guard_after_return_blocks_then_unlocks(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """After a return, re-crossing the same edge is suppressed until the
        cursor moves inward off it - the retained edge-ward history would
        otherwise re-fire on the next tick."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            with _ScreenGeometry(1920, 1080):
                listener = ServerMouseListener(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                    filtering=False,
                )
                # Return landed ~6px inside the RIGHT edge (client was off the
                # right). Arms the re-cross lock on the RIGHT edge.
                #
                # Normalised over the server bbox, which is what the client
                # sends (``_lookup_return_to_server``) and what
                # ``ServerMouseController.position_cursor`` denormalises.
                event = ActiveScreenChangedEvent(
                    active_screen=None,
                    source="server",
                    position=(1913 / 1920, 500 / 1080),
                )
                await listener._on_active_screen_changed(event)
                assert listener._edge_gate.entry == Edge.RIGHT

                # Still near the edge -> a RIGHT crossing is suppressed, while a
                # crossing through a different edge is not (and leaves the lock).
                listener._release_recross_lock(1913, 500)
                assert listener._recross_lock_blocks(Edge.RIGHT)
                assert not listener._recross_lock_blocks(Edge.LEFT)
                assert listener._edge_gate.entry == Edge.RIGHT

                # Cursor moves inward past the margin -> lock clears, RIGHT
                # crossings are allowed again.
                listener._release_recross_lock(1900, 500)
                assert not listener._recross_lock_blocks(Edge.RIGHT)
                assert listener._edge_gate.entry is None

    async def _returned_through_the_top_edge(
        self, event_bus, mock_stream_handler, mock_mouse_listener
    ):
        """A listener whose re-cross lock was armed by a real return upward."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            with _ScreenGeometry(1920, 1080):
                listener = ServerMouseListener(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                    filtering=False,
                )
        # 6px inside the top edge, the margin ``_lookup_return_to_server`` uses.
        await listener._on_active_screen_changed(
            ActiveScreenChangedEvent(
                active_screen=None, source="server", position=(0.5, 6 / 1080)
            )
        )
        assert listener._edge_gate.entry == Edge.TOP
        return listener

    @pytest.mark.anyio
    async def test_a_move_off_the_edge_releases_the_recross_lock(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Moving inward is what clears it - and that happens at no edge at all.

        Released only on an edge-detected tick, the edge the cursor returned
        through stayed uncrossable until some *other* edge was touched.
        """
        listener = await self._returned_through_the_top_edge(
            event_bus, mock_stream_handler, mock_mouse_listener
        )

        with _ScreenGeometry(1920, 1080):
            listener.on_move(960, 540)

        assert listener._edge_gate.entry is None
        assert not listener._recross_lock_blocks(Edge.TOP)

    @pytest.mark.anyio
    async def test_the_recross_gate_logs_arm_and_release(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """Both transitions must be visible, unthrottled - they are one-offs."""
        listener = await self._returned_through_the_top_edge(
            event_bus, mock_stream_handler, mock_mouse_listener
        )
        listener._logger = MagicMock()
        listener._logger.is_enabled_for.return_value = True

        with _ScreenGeometry(1920, 1080):
            listener.on_move(960, 540)

        lines = [str(c) for c in listener._logger.debug.call_args_list]
        assert any("[RECROSS_GATE] RELEASED" in line for line in lines), lines
        assert any("locked=top" in line for line in lines), lines

    @pytest.mark.anyio
    async def test_a_move_still_at_the_edge_keeps_the_recross_lock(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """The guard still does the job it exists for."""
        listener = await self._returned_through_the_top_edge(
            event_bus, mock_stream_handler, mock_mouse_listener
        )

        with _ScreenGeometry(1920, 1080):
            listener.on_move(960, 3)

        assert listener._edge_gate.entry == Edge.TOP
        assert listener._recross_lock_blocks(Edge.TOP)

    @pytest.mark.anyio
    async def test_the_return_landing_updates_the_cursor_anchor(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """The landing is the freshest server position there is after a return."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            with _ScreenGeometry(1920, 1080):
                listener = ServerMouseListener(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                    filtering=False,
                )

                await listener._on_active_screen_changed(
                    ActiveScreenChangedEvent(
                        active_screen=None,
                        source="server",
                        position=(1913 / 1920, 500 / 1080),
                    )
                )

                x, y = listener._last_server_cursor_pos
                assert x == pytest.approx(1913, abs=1)
                assert y == pytest.approx(500, abs=1)

    @pytest.mark.anyio
    async def test_a_return_without_a_landing_leaves_the_anchor(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_listener,
    ):
        """``(-1, -1)`` means "leave the cursor where it is" - anchor included."""
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            with _ScreenGeometry(1920, 1080):
                listener = ServerMouseListener(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                    filtering=False,
                )
                listener._note_server_cursor(300, 400)

                await listener._on_active_screen_changed(
                    ActiveScreenChangedEvent(active_screen=None, source="server")
                )

                assert listener._last_server_cursor_pos == (300.0, 400.0)
                assert listener._edge_gate.entry is None

    @pytest.mark.anyio
    async def test_on_click_sends_event_when_listening(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Test that click events are sent when listening."""
        Button = MagicMock()
        Button.left.name = "left"

        with _ScreenGeometry(1920, 1080):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
            listener._listening = True
            listener.on_click(100, 200, Button.left, True)

        mock_stream_handler.send.assert_called_once()
        args = mock_stream_handler.send.call_args[0]
        # Coordinates are normalized
        assert args[0].x == pytest.approx(100 / 1920)
        assert args[0].y == pytest.approx(200 / 1080)
        assert args[0].button == ButtonMapping.left.value
        assert args[0].is_pressed is True

    @pytest.mark.anyio
    async def test_on_scroll_sends_event_when_listening(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Test that scroll events are sent when listening."""
        listener = ServerMouseListener(
            event_bus,
            mock_stream_handler,
            mock_stream_handler,
            filtering=False,
        )
        listener._listening = True

        listener.on_scroll(100, 200, 1, -1)

        mock_stream_handler.send.assert_called_once()
        args = mock_stream_handler.send.call_args[0]
        # Scroll events only contain dx and dy
        assert args[0].dx == 1
        assert args[0].dy == -1
        assert args[0].action == MouseEvent.SCROLL_ACTION

    @pytest.mark.anyio
    async def test_on_move_updates_movement_history(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Test that mouse move updates movement history."""
        listener = ServerMouseListener(
            event_bus,
            mock_stream_handler,
            mock_stream_handler,
            filtering=False,
        )
        listener._listening = False

        # Stub _screen_size_valid to bypass the
        # early-return guard so on_move populates the movement history.
        listener._screen_size_valid = lambda: True  # type: ignore[method-assign]

        listener.on_move(100, 200)

        assert len(listener._movement_history) == 1
        assert listener._movement_history[0] == (100, 200)


#: A missed crossing recorded on a macOS server (top edge, 1728x1117, 124 Hz):
#: ``(x, y, dx, dy)`` per event. The cursor turns back up right after a dip, so
#: the direction vote at the first contact is 3/7, and from there on the OS
#: holds ``y`` at 0 while the device delta keeps pushing up.
_CLAMPED_TOP_PUSH = [
    (947, 114, 4, 15),
    (951, 124, 4, 10),
    (957, 148, 6, 24),
    (961, 161, 4, 14),
    (967, 174, 6, 12),
    (969, 175, 1, 1),
    (970, 172, 2, -2),
    (972, 132, 2, -39),
    (974, 73, 2, -60),
    (974, 0, 0, -78),
    (974, 0, 0, -88),
    (974, 0, 0, -33),
    (972, 0, -1, -24),
]


#: The same capture, right after a return that landed at ``(1073, 6)``: the
#: cursor dips 3 px and pushes back up. The re-cross lock still holds (it opens
#: 12 px inward) while the push against it reaches the margin.
_RETURNED_TOP_PUSH = [
    (1052, 9.5, -11, 0),
    (1044, 9.5, -7, 0),
    (1038, 6.6, -7, -3),
    (1028, 0, -9, -11),
    (1025, 0, -4, -10),
    (1024, 0, -1, -14),
    (1024, 0, 0, -13),
    (1025, 0, 0, -12),
]


class TestServerEdgePush:
    """Crossing from the server when the OS clamps the cursor at the bound."""

    W, H = 1728, 1117

    def _listener(self, event_bus, stream, *, record_crossings=True):
        """A listener whose crossings, if recorded, only report their edge."""
        with _ScreenGeometry(self.W, self.H):
            listener = ServerMouseListener(event_bus, stream, stream, filtering=False)
        listener._resolve_cross_screen_target = MagicMock(  # type: ignore[method-assign]
            return_value=("client1", {}, 0.5)
        )
        listener._apply_landing_to_event = MagicMock(  # type: ignore[method-assign]
            return_value=(None, "bottom")
        )
        crossed = []
        if record_crossings:

            def handle(edge, *_):
                crossed.append(edge)

            listener._handle_cross_screen = handle  # type: ignore[method-assign]
            listener._schedule_async = lambda _: True  # type: ignore[method-assign]
        return listener, crossed

    @pytest.mark.anyio
    async def test_a_push_held_at_a_clamped_edge_crosses(
        self, event_bus, mock_stream_handler
    ):
        listener, scheduled = self._listener(event_bus, mock_stream_handler)

        for x, y, dx, dy in _CLAMPED_TOP_PUSH:
            listener._on_server_motion(x, y, (dx, dy))

        assert scheduled == [Edge.TOP]

    @pytest.mark.anyio
    async def test_without_a_delta_the_direction_vote_alone_decides(
        self, event_bus, mock_stream_handler
    ):
        """Backends that read no delta keep exactly the old decision."""
        listener, scheduled = self._listener(event_bus, mock_stream_handler)

        for x, y, _, _ in _CLAMPED_TOP_PUSH:
            listener.on_move(x, y)

        assert scheduled == []

    @pytest.mark.anyio
    async def test_sliding_along_the_edge_does_not_cross(
        self, event_bus, mock_stream_handler
    ):
        listener, scheduled = self._listener(event_bus, mock_stream_handler)

        for x in range(400, 1000, 20):
            listener._on_server_motion(x, 0, (20, 0))

        assert scheduled == []

    @pytest.mark.anyio
    async def test_leaving_the_edge_starts_the_push_over(
        self, event_bus, mock_stream_handler
    ):
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        margin = ClientMouseController.RETURN_PUSH_MARGIN

        listener._on_server_motion(900, 0, (0, -(margin - 1)))
        listener._on_server_motion(900, 1, (0, 1))
        listener._on_server_motion(900, 0, (0, -1))
        listener._on_server_motion(900, 0, (0, -(margin - 2)))

        assert scheduled == []

    @pytest.mark.anyio
    async def test_an_inward_delta_starts_the_push_over(
        self, event_bus, mock_stream_handler
    ):
        """Still held on the bound, but the user pulled back: not a request."""
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        margin = ClientMouseController.RETURN_PUSH_MARGIN

        listener._on_server_motion(900, 0, (0, -(margin - 1)))
        listener._on_server_motion(900, 0, (3, 1))
        listener._on_server_motion(900, 0, (0, -(margin - 1)))

        assert scheduled == []

    @pytest.mark.anyio
    async def test_a_move_without_a_delta_starts_the_push_over(
        self, event_bus, mock_stream_handler
    ):
        """A position alone (our own placement) says nothing about the push."""
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        margin = ClientMouseController.RETURN_PUSH_MARGIN

        listener._on_server_motion(900, 0, (0, -(margin - 1)))
        listener._on_server_motion(900, 0)
        listener._on_server_motion(900, 0, (0, -1))

        assert scheduled == []

    @pytest.mark.anyio
    async def test_a_push_counts_only_while_held_on_an_outer_edge(
        self, event_bus, mock_stream_handler
    ):
        """Sliding onto a monitor above leaves the edge: the push is over."""
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        # The top edge is outer only left of x=960; a monitor sits above the rest.
        listener._monitor_layout = MonitorLayout.from_bboxes(
            [(0, 0, 1920, 1080), (960, -1080, 2880, 0)]
        )
        margin = ClientMouseController.RETURN_PUSH_MARGIN

        listener._on_server_motion(500, 0, (0, -(margin - 1)))
        listener._on_server_motion(1200, -200, (700, -200))

        assert scheduled == []

    @pytest.mark.anyio
    async def test_a_push_while_dragging_does_not_cross(
        self, event_bus, mock_stream_handler
    ):
        """Same rule as the direction vote: a drag never crosses."""
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        listener._is_dragging = True

        for x, y, dx, dy in _CLAMPED_TOP_PUSH:
            listener._on_server_motion(x, y, (dx, dy))

        assert scheduled == []

    @pytest.mark.anyio
    async def test_a_screen_change_starts_the_push_over(
        self, event_bus, mock_stream_handler
    ):
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        margin = ClientMouseController.RETURN_PUSH_MARGIN

        listener._on_server_motion(900, 0, (0, -(margin - 1)))
        await listener._on_active_screen_changed(
            ActiveScreenChangedEvent(active_screen="client1", source="server")
        )
        await listener._on_active_screen_changed(
            ActiveScreenChangedEvent(active_screen=None, source="server")
        )
        listener._on_server_motion(900, 0, (0, -1))

        assert scheduled == []

    async def _returned_through_the_top(self, listener, x):
        await listener._on_active_screen_changed(
            ActiveScreenChangedEvent(
                active_screen=None, source="server", position=(x / self.W, 6 / self.H)
            )
        )
        assert listener._edge_gate.entry == Edge.TOP

    @pytest.mark.anyio
    async def test_a_full_push_reopens_the_edge_it_returned_through(
        self, event_bus, mock_stream_handler
    ):
        """Same gate as the client's entry edge: a deliberate push opens it."""
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        await self._returned_through_the_top(listener, 1073)

        for x, y, dx, dy in _RETURNED_TOP_PUSH:
            listener._on_server_motion(x, y, (dx, dy))

        assert scheduled == [Edge.TOP]

    @pytest.mark.anyio
    async def test_the_recross_lock_holds_short_of_the_margin(
        self, event_bus, mock_stream_handler
    ):
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        await self._returned_through_the_top(listener, 864)
        margin = ClientMouseController.RETURN_PUSH_MARGIN

        listener._on_server_motion(864, 0, (0, -(margin - 1)))

        assert scheduled == []
        assert listener._edge_gate.entry == Edge.TOP

    @pytest.mark.anyio
    async def test_the_recross_lock_holds_against_the_vote_alone(
        self, event_bus, mock_stream_handler
    ):
        """Backends without a delta still need to move inward first."""
        listener, scheduled = self._listener(event_bus, mock_stream_handler)
        await self._returned_through_the_top(listener, 864)

        for y in (11, 9, 7, 5, 3, 1, 0, 0):
            listener.on_move(864, y)

        assert scheduled == []
        assert listener._edge_gate.entry == Edge.TOP

    @pytest.mark.anyio
    async def test_a_crossing_with_a_short_history_reaches_the_guard(
        self, event_bus, mock_stream_handler
    ):
        """A push can cross before the history is long enough for a vote."""
        listener, _ = self._listener(
            event_bus, mock_stream_handler, record_crossings=False
        )
        listener._send_activation_packets = AsyncMock()  # type: ignore[method-assign]
        listener._movement_history.append((974, 0))
        dispatched = []

        async def dispatch(event_type, data=None, **_):
            dispatched.append(event_type)

        with patch.object(event_bus, "dispatch", side_effect=dispatch):
            await listener._handle_cross_screen(
                Edge.TOP,
                MouseEvent(x=974, y=0, action=MouseEvent.POSITION_ACTION),
                "client1",
            )

        assert dispatched == [BusEventType.SCREEN_CHANGE_GUARD]
        listener._send_activation_packets.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_crossing_overtaken_by_a_switch_does_not_fire(
        self, event_bus, mock_stream_handler
    ):
        """A hotkey switch may land between scheduling and running."""
        listener, _ = self._listener(
            event_bus, mock_stream_handler, record_crossings=False
        )
        listener._send_activation_packets = AsyncMock()  # type: ignore[method-assign]
        listener._listening = True
        dispatched = []

        async def dispatch(event_type, data=None, **_):
            dispatched.append(event_type)

        with patch.object(event_bus, "dispatch", side_effect=dispatch):
            await listener._handle_cross_screen(
                Edge.TOP,
                MouseEvent(x=974, y=0, action=MouseEvent.POSITION_ACTION),
                "client1",
            )

        assert dispatched == []
        listener._send_activation_packets.assert_not_awaited()

    def _logged(self, listener):
        listener._logger = MagicMock()
        listener._logger.is_enabled_for.return_value = True
        return listener._logger.debug.call_args_list

    @staticmethod
    def _cross_gate_lines(calls):
        return [c for c in calls if c.args[0].startswith("[CROSS_GATE]")]

    @pytest.mark.anyio
    async def test_cross_gate_names_the_crossing_and_how_it_was_decided(
        self, event_bus, mock_stream_handler
    ):
        listener, _ = self._listener(event_bus, mock_stream_handler)
        calls = self._logged(listener)

        for x, y, dx, dy in _CLAMPED_TOP_PUSH:
            listener._on_server_motion(x, y, (dx, dy))

        last = self._cross_gate_lines(calls)[-1]
        assert last.args[0] == "[CROSS_GATE] CROSS edge=top"
        assert last.kwargs["vote"] is None
        assert last.kwargs["pushing"] == Edge.TOP
        margin = listener._edge_gate.margin
        assert last.kwargs["push"] == f"{margin:g}/{margin:g}"

    @pytest.mark.anyio
    async def test_cross_gate_shows_a_push_short_of_the_margin(
        self, event_bus, mock_stream_handler
    ):
        listener, crossed = self._listener(event_bus, mock_stream_handler)
        calls = self._logged(listener)

        listener._on_server_motion(900, 0, (0, -5))

        assert crossed == []
        (line,) = self._cross_gate_lines(calls)
        assert line.args[0] == "[CROSS_GATE] held"
        assert line.kwargs["push"] == f"5/{listener._edge_gate.margin:g}"

    @pytest.mark.anyio
    async def test_cross_gate_is_rate_limited_while_held(
        self, event_bus, mock_stream_handler
    ):
        listener, _ = self._listener(event_bus, mock_stream_handler)
        calls = self._logged(listener)

        listener._on_server_motion(900, 0, (0, -5))
        for x in range(901, 950):
            listener._on_server_motion(x, 0, (1, 0))

        assert [c.args[0] for c in self._cross_gate_lines(calls)] == [
            "[CROSS_GATE] held"
        ]

    @pytest.mark.anyio
    async def test_cross_gate_always_names_the_crossing(
        self, event_bus, mock_stream_handler
    ):
        """The rate limit spent on ``held`` must not hide the ``CROSS``."""
        listener, crossed = self._listener(event_bus, mock_stream_handler)
        calls = self._logged(listener)

        listener._on_server_motion(900, 0, (0, -5))
        listener._on_server_motion(900, 0, (0, -7))

        assert crossed == [Edge.TOP]
        assert [c.args[0] for c in self._cross_gate_lines(calls)] == [
            "[CROSS_GATE] held",
            "[CROSS_GATE] CROSS edge=top",
        ]

    @pytest.mark.anyio
    async def test_cross_gate_costs_nothing_above_debug(
        self, event_bus, mock_stream_handler
    ):
        listener, _ = self._listener(event_bus, mock_stream_handler)
        calls = self._logged(listener)
        listener._logger.is_enabled_for.return_value = False

        listener._on_server_motion(900, 0, (0, -5))

        assert self._cross_gate_lines(calls) == []

    @pytest.mark.anyio
    async def test_cross_gate_is_silent_off_the_edge(
        self, event_bus, mock_stream_handler
    ):
        listener, _ = self._listener(event_bus, mock_stream_handler)
        calls = self._logged(listener)

        listener._on_server_motion(900, 500, (0, -30))

        assert self._cross_gate_lines(calls) == []

    @pytest.mark.anyio
    async def test_cross_gate_names_an_edge_with_no_client(
        self, event_bus, mock_stream_handler
    ):
        listener, crossed = self._listener(event_bus, mock_stream_handler)
        listener._resolve_cross_screen_target.return_value = None
        calls = self._logged(listener)

        for x, y, dx, dy in _CLAMPED_TOP_PUSH:
            listener._on_server_motion(x, y, (dx, dy))

        assert crossed == []
        lines = [c.args[0] for c in self._cross_gate_lines(calls)]
        assert "[CROSS_GATE] NO TARGET edge=top" in lines

    @pytest.mark.anyio
    async def test_cross_gate_names_a_crossing_overtaken_by_a_switch(
        self, event_bus, mock_stream_handler
    ):
        listener, _ = self._listener(
            event_bus, mock_stream_handler, record_crossings=False
        )
        listener._listening = True
        calls = self._logged(listener)

        await listener._handle_cross_screen(
            Edge.TOP,
            MouseEvent(x=974, y=0, action=MouseEvent.POSITION_ACTION),
            "client1",
        )

        assert [c.args[0] for c in calls] == ["[CROSS_GATE] OVERTAKEN edge=top"]

    @pytest.mark.anyio
    async def test_a_crossing_runs_on_the_service_loop(
        self, event_bus, mock_stream_handler
    ):
        listener, _ = self._listener(
            event_bus, mock_stream_handler, record_crossings=False
        )
        ran = asyncio.Event()

        async def crossing():
            ran.set()

        assert listener._schedule_async(crossing())
        await asyncio.wait_for(ran.wait(), 1)

    @pytest.mark.anyio
    async def test_without_a_loop_a_crossing_is_dropped_not_leaked(
        self, event_bus, mock_stream_handler
    ):
        listener, _ = self._listener(
            event_bus, mock_stream_handler, record_crossings=False
        )
        listener._loop = None

        async def crossing():
            pass

        coro = crossing()
        assert not listener._schedule_async(coro)
        assert coro.cr_frame is None  # closed, so never "never awaited"

    @pytest.mark.anyio
    async def test_a_crossing_that_cannot_be_scheduled_frees_the_guard(
        self, event_bus, mock_stream_handler
    ):
        """Otherwise a dead loop would leave every later crossing blocked."""
        listener, _ = self._listener(
            event_bus, mock_stream_handler, record_crossings=False
        )
        listener._loop = None

        for x, y, dx, dy in _CLAMPED_TOP_PUSH:
            listener._on_server_motion(x, y, (dx, dy))

        assert not listener._handling_cross_screen


# ============================================================================
# ServerMouseController Tests
# ============================================================================


class TestServerMouseController:
    """Test ServerMouseController functionality."""

    @pytest.mark.anyio
    async def test_on_active_screen_changed_positions_cursor(
        self, event_bus, mock_mouse_controller
    ):
        """Test that cursor is positioned when active screen becomes None."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ServerMouseController(event_bus)

            event = ActiveScreenChangedEvent(
                active_screen=None,
                source="client1",
                position=(0.5, 0.3),
            )

            with _ScreenGeometry(1920, 1080):
                await controller._on_active_screen_changed(event)

            mock_mouse_controller.position = (960, 324)

    @pytest.mark.anyio
    async def test_position_cursor_sets_position(
        self, event_bus, mock_mouse_controller
    ):
        """Test that position_cursor sets the cursor position."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ServerMouseController(event_bus)

                # Coordinates are normalized (0-1 range)
                controller.position_cursor(0.5, 0.6)

                # Should denormalize to absolute coordinates
                assert mock_mouse_controller.position == (960, 648)

    @pytest.mark.anyio
    async def test_position_cursor_clamps_to_screen_bounds(
        self, event_bus, mock_mouse_controller
    ):
        """Out-of-range normalized values land at the screen edge, not past it."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ServerMouseController(event_bus)

                # Normalized 2.0 > 1.0: must clamp to last on-screen pixel
                # (w-1, h-1) rather than land off-screen at (3840, 2160).
                controller.position_cursor(2.0, 2.0)
                assert mock_mouse_controller.position == (1919, 1079)

                # Negative values clamp to (0, 0) as well.
                controller.position_cursor(-0.5, -0.5)
                assert mock_mouse_controller.position == (0, 0)


# ============================================================================
# ClientMouseController Tests
# ============================================================================


class TestClientMouseController:
    """Test ClientMouseController functionality."""

    @pytest.mark.anyio
    async def test_start_creates_worker_task(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that start() creates a worker task."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            await controller.start()

            assert controller._running is True
            assert controller._worker_task is not None
            assert not controller._worker_task.done()

            await controller.stop()

    @pytest.mark.anyio
    async def test_stop_cancels_worker_task(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that stop() cancels the worker task."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            await controller.start()
            await asyncio.sleep(0.1)
            await controller.stop()

            assert controller._running is False

    @pytest.mark.anyio
    async def test_on_client_active_starts_controller(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that client active event starts controller."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            event = ClientActiveEvent(client_uid="server")

            await controller._on_client_active(event)

            assert controller._is_active is True
            assert controller._running is True
            # No explicit landing / entry edge -> nothing locked.
            assert controller._edge_gate.entry is None
            assert controller._edge_gate.push == 0

            await controller.stop()

    @pytest.mark.anyio
    async def test_on_client_active_locks_entry_edge(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """The server-supplied entry edge locks return-to-server on activation."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            event = ClientActiveEvent(
                client_uid="server",
                position_x=0.0,
                position_y=0.5,
                entry_edge="left",
            )
            await controller._on_client_active(event)

            assert controller._edge_gate.entry == Edge.LEFT
            assert controller._edge_gate.push == 0

            await controller.stop()

    @pytest.mark.anyio
    async def test_on_client_inactive_resets_state(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that client inactive event resets state."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )
            controller._is_active = True
            controller._movement_history.append((100, 200))
            controller._edge_gate.enter(Edge.LEFT)
            controller._edge_gate.push = 5

            event = ClientActiveEvent(client_uid="server")

            await controller._on_client_inactive(event)

            assert controller._is_active is False
            assert len(controller._movement_history) == 0
            assert controller._edge_gate.entry is None
            assert controller._edge_gate.push == 0

    def _make_client(self, event_bus, mock_stream_handler, mock_mouse_controller):
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            return ClientMouseController(
                event_bus, mock_stream_handler, mock_stream_handler
            )

    def test_the_push_follows_the_request_not_the_backend(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The gate signal must not depend on what the backend reports.

        Measured at a held edge, the same physical outcome (the cursor moves
        0 px) is reported as 0 by macOS and as the full raw delta by Windows.
        A signal with two meanings is no signal, so the accumulator reads the
        REQUESTED delta and ``_inject_relative``'s answer cannot change it -
        which is exactly what this asserts, by making that answer absurd.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._edge_gate.enter(Edge.LEFT)

        for reported in ((0, 0), (-40, 0), (9999, 9999), None):
            c._edge_gate.push = 0
            with patch.object(c, "_inject_relative", return_value=reported):
                c._move_cursor(-1, -1, -4, 0)  # -X is outward for a LEFT lock
            assert c._edge_gate.push == 4, f"backend reported {reported!r}"

        # The raw delta is still cached - it is a direction hint for
        # ``EdgeDetector.pushed_edge``, not a displacement.
        assert c._last_move_delta == (-4, 0)

    def test_only_the_outward_component_counts(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Perpendicular and outward, or it does not count."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._edge_gate.enter(Edge.LEFT)

        # Pure motion along the edge asks for nothing either way.
        c._accumulate_outward_push(0, 999)
        assert c._edge_gate.push == 0

        # A diagonal counts only its outward part, however steep.
        for _ in range(3):
            c._accumulate_outward_push(-3, -50)
        assert c._edge_gate.push == 9

    def test_an_inward_move_starts_the_gesture_over(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Changing your mind resets it - there is no decay to wait out."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._edge_gate.enter(Edge.RIGHT)  # outward is +X

        c._accumulate_outward_push(8, 0)
        assert c._edge_gate.push == 8
        c._accumulate_outward_push(-1, 0)
        assert c._edge_gate.push == 0

    def test_the_push_is_capped_at_the_margin(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """A gesture detector, not an odometer."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._edge_gate.enter(Edge.TOP)  # outward is -Y

        c._accumulate_outward_push(0, -999999)
        assert c._edge_gate.push == ClientMouseController.RETURN_PUSH_MARGIN

    def test_accumulate_outward_push_noop_when_unlocked(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """No lock -> accumulation is a no-op."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._edge_gate.enter(None)
        c._accumulate_outward_push(-100, -100)
        assert c._edge_gate.push == 0

    @pytest.mark.anyio
    async def test_leaving_the_edge_resets_the_push(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The push only survives while the cursor is still held at the edge.

        This is the whole reset rule, and it is what keeps the accumulator from
        describing anything other than one continuous gesture: a tick that
        reports another edge - or none - starts it over.
        """
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            c._edge_gate.push = c.RETURN_PUSH_MARGIN - 1

            # Cursor mid-screen: no edge at all.
            c._controller.position = (900, 500)
            c._last_move_delta = (-3, 0)
            await c._check_edge()

            assert c._edge_gate.push == 0

    @pytest.mark.anyio
    async def test_a_pinned_cursor_can_still_hand_control_back(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The case the old design could not express at all.

        The cursor sits ON the entry edge and the OS refuses to move it any
        further, so every backend-reported displacement is zero (macOS) or a
        lie (Windows). The user pushes outward and must get control back.
        """
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            c._controller.position = (0, 500)  # pinned at the LEFT bound

            with patch.object(c, "_inject_relative", return_value=(0, 0)):
                for _ in range(c.RETURN_PUSH_MARGIN // 3):
                    c._move_cursor(-1, -1, -3, 0)
                    await c._check_edge()

            assert mock_stream_handler.send.called, "return-to-server never fired"

    @pytest.mark.anyio
    async def test_a_held_pointer_does_not_hand_control_back(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """A grabbed pointer mid-screen is not a push at the edge.

        Same zero displacement as the test above, but the cursor is nowhere
        near the entry edge - so every tick resets the gesture and nothing
        fires. This is the discrimination the applied displacement was
        supposed to provide and could not.
        """
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            c._controller.position = (900, 500)

            with patch.object(c, "_inject_relative", return_value=(0, 0)):
                for _ in range(50):
                    c._move_cursor(-1, -1, -3, 0)
                    await c._check_edge()

            assert not mock_stream_handler.send.called
            assert c._edge_gate.push == 0

    def test_resolve_entry_edge_prefers_server_value(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Explicit server-supplied edge wins over landing inference."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        # Coords would infer LEFT, but the server said BOTTOM -> trust it.
        assert c._resolve_entry_edge("bottom", 0.0, 0.5) == Edge.BOTTOM

    def test_resolve_entry_edge_infers_from_landing(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Old servers: infer the edge from the pinned landing axis."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        assert c._resolve_entry_edge(None, 0.0, 0.5) == Edge.LEFT
        assert c._resolve_entry_edge(None, 1.0, 0.5) == Edge.RIGHT
        assert c._resolve_entry_edge(None, 0.5, 0.0) == Edge.TOP
        assert c._resolve_entry_edge(None, 0.5, 1.0) == Edge.BOTTOM
        # No explicit landing (hotkey path) -> nothing to lock.
        assert c._resolve_entry_edge(None, -1, -1) is None

    # ---- hysteretic entry-edge return gate ----------------------------------

    _RETURN_BINDING = {
        "client_monitor_id": 0,
        "client_edge": "left",
        "client_axis_start": 0.0,
        "client_axis_end": 1.0,
        "server_edge": "right",
        "server_monitor_min_x": 0,
        "server_monitor_min_y": 0,
        "server_monitor_max_x": 1920,
        "server_monitor_max_y": 1080,
    }

    def _activate_left_entry(self, c):
        """Put ``c`` in the active state of a client entered via its LEFT edge,
        bound back to the server RIGHT edge."""
        c._is_active = True
        c._active_target_bbox = (0, 0, 1920, 1080)
        c._edge_bindings = [self._RETURN_BINDING]
        c._server_bbox = (0, 0, 1920, 1080)
        c._edge_gate.enter(Edge.LEFT)
        c._edge_gate.push = 0

    @pytest.mark.anyio
    async def test_return_straight_back_from_the_landing(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Push back out immediately after landing, having never gone inside.

        Two separate designs broke this. An arm/release latch needed a >=12 px
        *inward* trip before the return could fire at all; then an accumulator
        fed from the applied displacement made it unreachable on macOS, where
        a cursor held at the bound reports zero however hard it is pushed.
        """
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)

            # Straight back out through the entry edge, never having gone in.
            for _ in range(c.RETURN_PUSH_MARGIN):
                c._move_cursor(-1, -1, -1, 0)
            assert c._edge_gate.push == c.RETURN_PUSH_MARGIN

            c._controller.position = (0, 500)
            c._last_move_delta = (-1, 0)
            await c._check_edge()

            assert mock_stream_handler.send.called, (
                "an outward push at the entry edge must hand control back "
                "without an inward detour first"
            )

    @pytest.mark.anyio
    async def test_entry_gate_blocks_return_at_landing(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """At landing (offset 0, not armed) a reverse jitter must NOT return."""
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            c._controller.position = (0, 500)  # parked on the entry edge
            c._last_move_delta = (-3, 0)  # reverse jitter
            await c._check_edge()
            assert c._is_active is True
            assert not mock_stream_handler.send.called

    @pytest.mark.anyio
    async def test_entry_gate_blocks_fast_motion_false_return(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Fast-motion regression: an inward flick must never hand control back.

        The laggy OS read-back still reports the entry edge afterwards, and a
        single reverse delta arrives on top of it. Only a sustained outward
        push opens the gate, and an inward move has already zeroed it."""
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            # Fast inward flick: the offset is far from the outward threshold.
            for _ in range(10):
                c._move_cursor(-1, -1, 40, 0)  # +X inward for a LEFT lock
            assert c._edge_gate.push == 0
            # Laggy read-back still says the edge; a reverse delta arrives.
            c._controller.position = (0, 500)
            c._last_move_delta = (-3, 0)
            await c._check_edge()
            assert c._is_active is True
            assert not mock_stream_handler.send.called

    @pytest.mark.anyio
    async def test_entry_gate_allows_deliberate_return(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Entering and then pushing back out through the entry edge returns."""
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            # Enter, then travel back out through the LEFT edge.
            for _ in range(10):
                c._move_cursor(-1, -1, 40, 0)
            assert c._edge_gate.push == 0
            for _ in range(20):
                c._move_cursor(-1, -1, -40, 0)  # back out through the LEFT edge
            assert c._edge_gate.push == c.RETURN_PUSH_MARGIN
            # Deliberate push onto the edge.
            c._controller.position = (0, 500)
            c._last_move_delta = (-3, 0)
            await c._check_edge()
            assert mock_stream_handler.send.called  # return-to-server fired

    @pytest.mark.parametrize(
        "position",
        [(0, 500), (1919, 500), (500, 0), (500, 1079), (0, 0), (1919, 1079)],
    )
    def test_clamp_leaves_a_cursor_on_the_boundary_alone(
        self, event_bus, mock_stream_handler, mock_mouse_controller, position
    ):
        """The boundary pixel is inside the monitor, so nothing to correct.

        The OS already holds the cursor there while the user pushes outward;
        nudging it inward every tick is what made the cursor bounce off the
        edge. All four sides, and the corners.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        monitor = MonitorLayout.from_bboxes([(0, 0, 1920, 1080)]).monitors[0]

        with (
            patch.object(c, "_cursor_position", return_value=position),
            patch.object(c, "_warp_cursor") as warp,
        ):
            c._clamp_cursor_to_monitor(monitor)

        warp.assert_not_called()

    @pytest.mark.parametrize(
        "position, expected",
        [
            ((-40, 500), (0, 500)),
            ((2000, 500), (1919, 500)),
            ((500, -40), (500, 0)),
            ((500, 1200), (500, 1079)),
            ((-40, 1200), (0, 1079)),
        ],
    )
    def test_clamp_pulls_back_a_cursor_that_really_left(
        self, event_bus, mock_stream_handler, mock_mouse_controller, position, expected
    ):
        """Drift onto another monitor (or a dead zone) still gets corrected.

        Landing exactly on the nearest valid pixel, not pushed further in: the
        two sides used to be asymmetric (min+1 against max-2).
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        monitor = MonitorLayout.from_bboxes([(0, 0, 1920, 1080)]).monitors[0]

        with (
            patch.object(c, "_cursor_position", return_value=position),
            patch.object(c, "_warp_cursor") as warp,
        ):
            c._clamp_cursor_to_monitor(monitor)

        warp.assert_called_once_with(*expected)

    @pytest.mark.anyio
    async def test_pushing_at_a_void_edge_never_moves_the_cursor(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The reported bug, end to end: no warp at all while pushing outward.

        The user pushes, the OS pins the cursor at the bound, and every tick we
        used to warp it a pixel inward - at 125 Hz that is the visible bounce.
        """
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            c._is_active = True
            c._edge_bindings = []
            c._intra_client_bindings = []
            c._intra_by_src = {}
            c._intra_pairs = set()
            # Where the OS holds it while the user keeps pushing left.
            mock_mouse_controller.position = (0, 500)

            with patch.object(c, "_warp_cursor") as warp:
                for _ in range(30):
                    c._last_move_delta = (-8, 0)
                    await c._check_edge()

            warp.assert_not_called()
            mock_stream_handler.send.assert_not_called()

    def test_motion_bounds_follow_the_monitor_under_the_cursor(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Where the cursor can go is the monitor's box, not the desktop union.

        With a taller monitor alongside, the union extends well below the short
        one: judging against the union would call a cursor stuck at the bottom
        of the small screen "free to move", and a backend that measures
        displacement would then read the OS swallowing the delta as an app
        holding the pointer.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._monitor_layout = MonitorLayout.from_bboxes(
            [(0, 0, 1920, 1080), (1920, 0, 3840, 2160)]
        )
        c._cached_monitor = None
        c._screen_bbox = (0, 0, 3840, 2160)

        assert c._motion_bounds(500, 1000) == (0, 0, 1920, 1080)
        # Bottom of the SHORT monitor, pushing down: the OS will swallow it.
        assert c._motion_is_bounded(500, 1079, 0, 5) is True
        # Same y on the tall monitor: there is room, so immobility would be real.
        c._cached_monitor = None
        assert c._motion_is_bounded(2500, 1079, 0, 5) is False

    def test_motion_bounds_fall_back_to_the_desktop(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Off every monitor (L-shaped dead zone), the desktop union is the box."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._screen_bbox = (0, 0, 1920, 1080)

        with patch.object(c, "_find_monitor_for_cursor", return_value=None):
            assert c._motion_bounds(10, 10) == (0, 0, 1920, 1080)
            assert c._motion_is_bounded(0, 500, -5, 0) is True
            assert c._motion_is_bounded(50, 500, -5, 0) is False
            # A zero delta on an axis asks for nothing, so it cannot be unmet.
            assert c._motion_is_bounded(0, 500, 0, 0) is True

    def test_intra_warp_rearms_return_lock(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """An intra-client warp re-locks against the destination edge.

        The warp parks the cursor just inside ``dst_edge`` - the same
        on-the-edge situation as a fresh landing - so the offset resets to 0 and
        an outward push has to be made again before that edge can return.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._edge_gate.push = 99
        c._resolve_intra_client_warp = lambda *a, **k: (1, 300, 400, "left")
        c._monitor_layout = MonitorLayout.from_bboxes([(0, 0, 1920, 1080)])
        assert c._try_intra_client_warp_sync(Edge.RIGHT, 1919, 400, None)
        assert c._edge_gate.entry == Edge.LEFT
        assert c._edge_gate.push == 0

    def test_intra_warp_keeps_the_lock_on_an_unmapped_edge(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """An unrecognised ``dst_edge`` must NOT clear the return lock.

        ``None`` disables the entry gate entirely, so clearing it leaves the gate
        unconditionally open: the return then fires on leftover motion from the
        crossing instead of on the user's push, which is the bug the old
        "walk to the unbound edge and back" workaround was riding on.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._edge_gate.enter(Edge.TOP)
        c._resolve_intra_client_warp = lambda *a, **k: (1, 300, 400, "diagonal")
        c._monitor_layout = MonitorLayout.from_bboxes([(0, 0, 1920, 1080)])

        assert c._try_intra_client_warp_sync(Edge.RIGHT, 1919, 400, None)

        assert c._edge_gate.entry == Edge.TOP
        assert c._edge_gate.push == 0

    @pytest.mark.anyio
    async def test_no_clamp_while_pushing_out_at_the_locked_edge(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The OS already holds the cursor there; correcting it fights the user.

        On a Wayland client a warp is a real inward motion, so clamping every
        tick physically cancels the outward push - and keeps ``_outward_push``
        from ever reaching the margin that opens the return gate.
        ``input/mouse/CLAUDE.md``: never contend with the OS for the cursor at a
        desktop bound, it shows.
        """
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            # No binding covers this edge, so the tick falls through to the clamp.
            c._edge_bindings = []
            for _ in range(20):
                c._move_cursor(-1, -1, -40, 0)
            assert c._edge_gate.push > 0

            c._controller.position = (0, 500)
            c._last_move_delta = (-3, 0)
            with patch.object(c, "_clamp_cursor_to_monitor") as clamp:
                await c._check_edge()

            clamp.assert_not_called()
            assert c._pushing_out_at_edge(Edge.LEFT) is True

    @pytest.mark.anyio
    async def test_clamp_still_runs_when_not_pushing_out(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The drift/dead-zone correction the clamp exists for must survive."""
        with _ScreenGeometry(1920, 1080):
            c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
            self._activate_left_entry(c)
            c._edge_bindings = []
            c._edge_gate.enter(Edge.LEFT)
            c._edge_gate.push = 0  # nothing pushed at the locked edge

            c._controller.position = (1919, 500)
            c._last_move_delta = (3, 0)
            with patch.object(c, "_clamp_cursor_to_monitor") as clamp:
                await c._check_edge()

            clamp.assert_called_once()

    def test_return_gate_diagnostic_is_rate_limited(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """One line per interval, and none at all without a locked entry edge."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        with patch.object(c, "_logger") as log:
            c._edge_gate.enter(None)
            c._log_return_gate(Edge.LEFT, 0, 500, True)
            log.debug.assert_not_called()

            c._edge_gate.enter(Edge.LEFT)
            for _ in range(50):
                c._log_return_gate(Edge.LEFT, 0, 500, True)
            assert log.debug.call_count == 1
            assert "[RETURN_GATE]" in str(log.debug.call_args)

    @pytest.mark.anyio
    async def test_mouse_event_callback_queues_event(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that mouse event callback queues events."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )
            # Do not start worker to prevent queue consumption

            mouse_event_data = MouseEvent(
                x=100,
                y=200,
                dx=5,
                dy=10,
                button=1,
                action=MouseEvent.MOVE_ACTION,
                is_pressed=False,
            )

            message = MagicMock()
            message.payload = mouse_event_data

            controller._is_active = True

            await controller._mouse_event_callback(message)

            # Check queue has the message (not the event)
            assert controller._queue.qsize() == 1
            queued_item = await controller._queue.get()
            assert queued_item == message

    @pytest.mark.anyio
    async def test_move_cursor_absolute(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test absolute cursor movement."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )

                # Normalized coordinates
                controller._move_cursor(0.5, 0.6, 0, 0)

                # Should denormalize to absolute coordinates
                assert mock_mouse_controller.position == (960, 648)

    @pytest.mark.anyio
    async def test_move_cursor_relative(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test relative cursor movement."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )
            mock_mouse_controller.position = (100, 100)

            controller._move_cursor(-1, -1, 10, 20)

            mock_mouse_controller.move.assert_called_once_with(dx=10, dy=20)

    @pytest.mark.anyio
    async def test_click_press(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test mouse button press."""

        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            controller._click(ButtonMapping.left.value, True)

            mock_mouse_controller.press.assert_called_once()
            assert controller._pressed is True
            assert controller._is_dragging is True

    @pytest.mark.anyio
    async def test_click_release(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test mouse button release."""

        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )
            controller._pressed = True

            controller._click(ButtonMapping.left.value, False)

            mock_mouse_controller.release.assert_called_once()
            assert controller._pressed is False
            assert controller._is_dragging is False

    @pytest.mark.anyio
    async def test_rapid_clicks_all_forwarded(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """
        Regression: rapid consecutive press/release pairs must each produce a
        real press() and release() call. The previous double-click emulation
        emitted ``click(btn, 0)`` on the second fast press, dropping it.
        """
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            # Four fast press/release pairs in rapid succession.
            for _ in range(4):
                controller._click(ButtonMapping.left.value, True)
                controller._click(ButtonMapping.left.value, False)

            assert mock_mouse_controller.press.call_count == 4
            assert mock_mouse_controller.release.call_count == 4

    @pytest.mark.anyio
    async def test_consecutive_clicks_increment_click_count(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """
        Fast clicks on the same button must tag press/release with an
        increasing click_count so the OS recognises double/triple-click.
        Slow clicks must reset back to 1.
        """
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            controller._click(ButtonMapping.left.value, True)
            assert controller._click_count == 1
            controller._click(ButtonMapping.left.value, False)

            controller._click(ButtonMapping.left.value, True)
            assert controller._click_count == 2
            controller._click(ButtonMapping.left.value, False)

            controller._click(ButtonMapping.left.value, True)
            assert controller._click_count == 3
            controller._click(ButtonMapping.left.value, False)

            # Simulate a long pause beyond the multi-click window.
            controller._last_press_time -= controller.DOUBLE_CLICK_THRESHOLD + 1

            controller._click(ButtonMapping.left.value, True)
            assert controller._click_count == 1

    @pytest.mark.anyio
    async def test_different_button_resets_click_count(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Switching button within the window must reset the multi-click counter."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            controller._click(ButtonMapping.left.value, True)
            controller._click(ButtonMapping.left.value, False)
            controller._click(ButtonMapping.left.value, True)
            assert controller._click_count == 2
            controller._click(ButtonMapping.left.value, False)

            controller._click(ButtonMapping.right.value, True)
            assert controller._click_count == 1

    @pytest.mark.anyio
    async def test_scroll(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test mouse scroll."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            controller._scroll(2, -3)

            mock_mouse_controller.scroll.assert_called_once_with(2, -3)

    @pytest.mark.anyio
    async def test_check_edge_detects_left_edge(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Client LEFT edge bound to server RIGHT dispatches a return-to-server crossing."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
                controller._is_active = True
                # Server-pushed binding: client's LEFT edge of monitor 0
                # abuts the server's RIGHT edge on (0, 0, 1920, 1080).
                controller._edge_bindings = [
                    {
                        "server_monitor_id": 0,
                        "server_edge": "right",
                        "server_axis_start": 0.0,
                        "server_axis_end": 1.0,
                        "server_monitor_min_x": 0,
                        "server_monitor_min_y": 0,
                        "server_monitor_max_x": 1920,
                        "server_monitor_max_y": 1080,
                        "client_monitor_id": 0,
                        "client_edge": "left",
                        "client_axis_start": 0.0,
                        "client_axis_end": 1.0,
                    }
                ]
                controller._server_bbox = (0, 0, 1920, 1080)

                # MOVEMENT_HISTORY_N_THRESHOLD = 6: _check_edge adds the
                # current position so we need 5 in history beforehand.
                for x in range(10, 0, -2):
                    controller._movement_history.append((x, 500))
                assert len(controller._movement_history) == 5

                mock_mouse_controller.position = (0, 500)

                await controller._check_edge()

                assert controller.command_stream.send.called

    @pytest.mark.anyio
    async def test_check_edge_ignores_when_dragging(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that edge detection is ignored when dragging."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
                controller._is_active = True
                controller._is_dragging = True
                controller._current_screen = ScreenPosition.RIGHT

                # Build movement history towards left edge
                for x in range(10, -1, -2):
                    controller._movement_history.append((x, 500))

                mock_mouse_controller.position = (0, 500)

                await controller._check_edge()

                # Should not have dispatched cross-screen command
                mock_stream_handler.send.assert_not_called()

    @pytest.mark.anyio
    async def test_check_edge_uses_delta_fallback_when_clamped(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """OS-clamped cursor: the last move delta drives the crossing when history stalls."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
                controller._is_active = True
                controller._edge_bindings = [
                    {
                        "server_monitor_id": 0,
                        "server_edge": "right",
                        "server_axis_start": 0.0,
                        "server_axis_end": 1.0,
                        "server_monitor_min_x": 0,
                        "server_monitor_min_y": 0,
                        "server_monitor_max_x": 1920,
                        "server_monitor_max_y": 1080,
                        "client_monitor_id": 0,
                        "client_edge": "left",
                        "client_axis_start": 0.0,
                        "client_axis_end": 1.0,
                    }
                ]
                controller._server_bbox = (0, 0, 1920, 1080)

                # Cursor pinned at the left edge, history full of the
                # same (0, y) because previous moves all hit the bound.
                for _ in range(8):
                    controller._movement_history.append((0, 500))
                mock_mouse_controller.position = (0, 500)
                # User keeps pushing left -> last delta is leftward.
                controller._last_move_delta = (-3, 0)

                await controller._check_edge()

                assert controller.command_stream.send.called

    @pytest.mark.anyio
    async def test_check_edge_warps_intra_client(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Intra-client binding triggers an explicit warp, not a return-to-server."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            # Two-monitor layout: primary on top, secondary below.
            from utils.screen import MonitorLayout

            layout = MonitorLayout.from_bboxes(
                [(0, 0, 1920, 1080), (0, 1080, 1920, 2160)]
            )
            with (
                patch("input.mouse._base.Screen.get_size", return_value=(1920, 2160)),
                patch(
                    "input.mouse._base.Screen.get_virtual_bbox",
                    return_value=(0, 0, 1920, 2160),
                ),
                patch(
                    "input.mouse._base.Screen.get_monitor_layout",
                    return_value=layout,
                ),
            ):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
                controller._is_active = True
                # primary.BOTTOM <-> secondary.TOP intra-client binding.
                topology = [
                    {
                        "src_monitor_id": 0,
                        "src_edge": "bottom",
                        "src_axis_start": 0.0,
                        "src_axis_end": 1.0,
                        "dst_monitor_id": 1,
                        "dst_edge": "top",
                        "dst_axis_start": 0.0,
                        "dst_axis_end": 1.0,
                        "dst_monitor_min_x": 0,
                        "dst_monitor_min_y": 1080,
                        "dst_monitor_max_x": 1920,
                        "dst_monitor_max_y": 2160,
                    },
                ]
                controller._intra_client_bindings = topology
                controller._intra_by_src = {0: topology}
                controller._intra_pairs = {(0, 1)}
                controller._last_known_monitor_id = 0

                for y in range(1070, 1080):
                    controller._movement_history.append((960, y))
                mock_mouse_controller.position = (960, 1079)

                await controller._check_edge()

                # Warped onto the secondary monitor.
                warped_x, warped_y = mock_mouse_controller.position
                assert warped_x == 960
                assert 1080 <= warped_y < 1090
                mock_stream_handler.send.assert_not_called()

    @pytest.mark.anyio
    async def test_check_edge_clamps_on_void(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """An edge with no binding keeps control here - without touching the cursor.

        The cursor is sitting on the boundary pixel, which is where the OS holds
        it while the user pushes outward. Nudging it inward to restate that is
        what made the cursor visibly bounce off the edge.
        """
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
                controller._is_active = True
                # No bindings -> every outer edge is void.
                controller._edge_bindings = []
                controller._intra_client_bindings = []
                controller._intra_by_src = {}
                controller._intra_pairs = set()

                for x in range(10, 0, -2):
                    controller._movement_history.append((x, 500))
                mock_mouse_controller.position = (0, 500)

                with patch.object(controller, "_warp_cursor") as warp:
                    await controller._check_edge()

                warp.assert_not_called()
                assert mock_mouse_controller.position == (0, 500)
                mock_stream_handler.send.assert_not_called()

    @pytest.mark.anyio
    async def test_position_cursor_clamps_coordinates(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Out-of-range normalized values clamp to the last on-screen pixel."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )

                # Normalized 2.0 > 1.0: clamp to (w-1, h-1) rather than
                # land off-screen at (3840, 2160).
                await controller._position_cursor(2.0, 2.0)
                assert mock_mouse_controller.position == (1919, 1079)

                # Negative input clamps to origin.
                await controller._position_cursor(-1.0, -1.0)
                assert mock_mouse_controller.position == (0, 0)

    @pytest.mark.anyio
    async def test_worker_processes_queue_events(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that worker task processes queued events."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            # Queue a move event
            mouse_event_data = MouseEvent(
                x=100,
                y=200,
                dx=0,
                dy=0,
                button=None,
                action=MouseEvent.MOVE_ACTION,
                is_pressed=False,
            )
            await controller._queue.put(mouse_event_data)

            # Start worker
            await controller.start()
            await asyncio.sleep(0.3)  # Give time to process

            # The worker should have processed the event
            # Check that the queue is now empty (event was consumed)
            assert controller._queue.empty()

            await controller.stop()

    @pytest.mark.anyio
    async def test_movement_history_max_length(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Test that movement history maintains max length."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            controller = ClientMouseController(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
            )

            # Add more than max length
            for i in range(20):
                controller._movement_history.append((i, i))

            assert len(controller._movement_history) == 5
            # Should keep most recent
            assert controller._movement_history[-1] == (19, 19)


# ============================================================================
# Runtime monitor-change handling (hotplug)
# ============================================================================


def _two_monitor_geometry():
    """Patches for a 2-monitor layout (primary on top, secondary below)."""
    layout = MonitorLayout.from_bboxes([(0, 0, 1920, 1080), (0, 1080, 1920, 2160)])
    return [
        patch("input.mouse._base.Screen.get_size", return_value=(1920, 2160)),
        patch(
            "input.mouse._base.Screen.get_virtual_bbox",
            return_value=(0, 0, 1920, 2160),
        ),
        patch("input.mouse._base.Screen.get_monitor_layout", return_value=layout),
    ]


class TestMonitorHotplug:
    """LOCAL_MONITORS_UPDATED refresh + stranded-active recovery."""

    def test_local_monitors_updated_enum_value_is_13(self):
        """Wire-stability guard: the new event keeps value 13."""
        assert BusEventType.LOCAL_MONITORS_UPDATED == 13
        # Existing values must not have been renumbered.
        assert BusEventType.CLIENT_MONITORS_UPDATED == 12

    @pytest.mark.anyio
    async def test_server_listener_refreshes_geometry(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Server listener re-reads Screen on LOCAL_MONITORS_UPDATED."""
        with _ScreenGeometry(1920, 1080):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
        # Sanity: constructed against the single-monitor geometry.
        assert listener._screen_bbox == (0, 0, 1920, 1080)

        with ExitStack() as stack:
            for p in _two_monitor_geometry():
                stack.enter_context(p)
            await listener._on_local_monitors_updated(None)

        assert listener._screen_size == (1920, 2160)
        assert listener._screen_bbox == (0, 0, 1920, 2160)
        assert len(listener._monitor_layout.monitors) == 2

    @pytest.mark.anyio
    async def test_server_controller_refreshes_geometry(
        self,
        event_bus,
        mock_mouse_controller,
    ):
        """Server controller re-reads the virtual bbox on hotplug."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ServerMouseController(event_bus)
            assert controller._screen_bbox == (0, 0, 1920, 1080)

            with ExitStack() as stack:
                for p in _two_monitor_geometry():
                    stack.enter_context(p)
                await controller._on_local_monitors_updated(None)

        assert controller._screen_bbox == (0, 0, 1920, 2160)
        assert controller._screen_size == (1920, 2160)

    @pytest.mark.anyio
    async def test_client_controller_refreshes_geometry_and_active_target(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Client controller re-resolves _active_target_bbox to a surviving monitor."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with _ScreenGeometry(1920, 1080):
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
            # Active on monitor 1, which still exists in the new layout.
            controller._is_active = True
            controller._active_monitor_id = 1
            controller._cached_monitor = object()

            with ExitStack() as stack:
                for p in _two_monitor_geometry():
                    stack.enter_context(p)
                await controller._on_local_monitors_updated(None)

        assert controller._cached_monitor is None
        assert len(controller._monitor_layout.monitors) == 2
        # Re-resolved to monitor 1's OS bbox.
        assert controller._active_target_bbox == (0, 1080, 1920, 2160)
        # Monitor survived -> no forced return.
        assert controller._is_active is True

    @pytest.mark.anyio
    async def test_server_forces_return_when_active_client_bindings_empty(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Empty bindings for the active client -> ACTIVE_SCREEN_CHANGED(None)."""
        with _ScreenGeometry(1920, 1080):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
        listener._active_clients = {"c1": True}
        listener._active_client_uid = "c1"
        listener.event_bus.dispatch = AsyncMock()

        await listener._on_client_layout_updated(
            ClientLayoutUpdatedEvent(client_uid="c1", edge_bindings=[])
        )

        dispatched = [
            c.kwargs.get("event_type")
            for c in listener.event_bus.dispatch.call_args_list
        ]
        assert BusEventType.SCREEN_CHANGE_GUARD in dispatched

    @pytest.mark.anyio
    async def test_server_repushes_topology_when_active_client_keeps_bindings(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Non-empty bindings for the active client -> topology re-push, no return."""
        with _ScreenGeometry(1920, 1080):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
        listener._active_clients = {"c1": True}
        listener._active_client_uid = "c1"
        listener.event_bus.dispatch = AsyncMock()

        bindings = [{"server_monitor_id": 0, "client_monitor_id": 0}]
        await listener._on_client_layout_updated(
            ClientLayoutUpdatedEvent(client_uid="c1", edge_bindings=bindings)
        )

        dispatched = [
            c.kwargs.get("event_type")
            for c in listener.event_bus.dispatch.call_args_list
        ]
        assert BusEventType.SCREEN_CHANGE_GUARD not in dispatched
        mock_stream_handler.send.assert_called()

    @pytest.mark.anyio
    async def test_server_no_return_for_inactive_client(
        self,
        event_bus,
        mock_stream_handler,
    ):
        """Empty bindings for a NON-active client -> no forced return."""
        with _ScreenGeometry(1920, 1080):
            listener = ServerMouseListener(
                event_bus,
                mock_stream_handler,
                mock_stream_handler,
                filtering=False,
            )
        listener._active_clients = {"c1": True}
        listener._active_client_uid = "c1"
        listener.event_bus.dispatch = AsyncMock()

        await listener._on_client_layout_updated(
            ClientLayoutUpdatedEvent(client_uid="other", edge_bindings=[])
        )

        dispatched = [
            c.kwargs.get("event_type")
            for c in listener.event_bus.dispatch.call_args_list
        ]
        assert BusEventType.ACTIVE_SCREEN_CHANGED not in dispatched

    @pytest.mark.anyio
    async def test_client_forces_return_when_active_monitor_vanishes(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Active monitor removed on the client -> forced return-to-server."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            # Start on a 2-monitor layout, active on monitor 1.
            with ExitStack() as stack:
                for p in _two_monitor_geometry():
                    stack.enter_context(p)
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
            controller._is_active = True
            controller._active_monitor_id = 1

            # Monitor 1 disappears (single-monitor layout, only id 0).
            with _ScreenGeometry(1920, 1080):
                await controller._on_local_monitors_updated(None)

        # Return-to-server command sent + client marked inactive.
        assert mock_stream_handler.send.await_count >= 1
        sent = mock_stream_handler.send.await_args.args[0]
        assert isinstance(sent, CrossScreenCommandEvent)
        assert controller._is_active is False

    @pytest.mark.anyio
    async def test_client_no_return_when_active_monitor_survives(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
    ):
        """Active monitor still present -> no forced return."""
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            with ExitStack() as stack:
                for p in _two_monitor_geometry():
                    stack.enter_context(p)
                controller = ClientMouseController(
                    event_bus,
                    mock_stream_handler,
                    mock_stream_handler,
                )
                controller._is_active = True
                controller._active_monitor_id = 0
                await controller._on_local_monitors_updated(None)

        mock_stream_handler.send.assert_not_called()
        assert controller._is_active is True


# ============================================================================
# macOS ClientMouseController backend Tests
# ============================================================================


@pytest.mark.skipif(
    sys.platform != "darwin", reason="Quartz-backed macOS mouse backend"
)
class TestDarwinClientMouseController:
    """Regression cover for the macOS relative-injection backend."""

    def _make_client(
        self, event_bus, mock_stream_handler, mock_mouse_controller, suppress=None
    ):
        from input.mouse import _darwin

        # The controller self-tests the HID path on init (see
        # ``_HIDRelativeInjector.verify``); that must not post real events - nor
        # disable the module-wide injector - during a test run. Its init also
        # zeroes the session's local-events suppression interval: OS state,
        # so it goes to ``suppress`` instead.
        with (
            patch(
                "input.mouse._base.MouseController", return_value=mock_mouse_controller
            ),
            patch("input.mouse._darwin._hid_injector", MagicMock()),
            patch(
                "input.mouse._darwin.CGSetLocalEventsSuppressionInterval",
                suppress or MagicMock(),
            ),
        ):
            return _darwin.ClientMouseController(
                event_bus, mock_stream_handler, mock_stream_handler
            )

    # --- relative injection ------------------------------------------------
    #
    # The deltas go through IOHIDPostEvent, below
    # CGAssociateMouseAndMouseCursorPosition, so the OS decides whether the
    # cursor moves. That is what lets a game hold its pointer while typing stays
    # untouched, with no cursor-visibility guessing anywhere (three earlier
    # generations of that heuristic all froze the cursor while typing).

    def _patch_hid(self, *, ok: bool, failure=None):
        """Stand in for the module-level HID injector.

        Mirrors the real contract: ``available`` tracks the path, and
        ``take_failure`` drains the reason once so the caller reports a
        degradation per degradation, not per event.
        """
        injector = MagicMock()
        injector.post.return_value = ok
        injector.available = ok
        injector.failure = failure

        def take_failure():
            reason, injector.failure = injector.failure, None
            return reason

        injector.take_failure.side_effect = take_failure
        return patch("input.mouse._darwin._hid_injector", injector), injector

    def test_relative_motion_goes_through_the_hid_system(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The HID path is preferred, and no CGEvent is posted when it works."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        ctx, injector = self._patch_hid(ok=True)

        with (
            ctx,
            patch("input.mouse._darwin.CGEventCreateMouseEvent") as create,
            patch.object(c, "_cursor_position", return_value=(400.0, 300.0)),
        ):
            c._inject_relative(7, -5)

        from input.mouse import _darwin

        injector.post.assert_called_once_with(7, -5, _darwin._NX_MOUSEMOVED)
        create.assert_not_called()

    def test_hid_failure_falls_back_to_cgevent_and_warns_once(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """An unavailable HID path degrades to CGEvents without per-event noise."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        ctx, injector = self._patch_hid(ok=False, failure="IOServiceOpen returned 0x…")

        with (
            ctx,
            patch("input.mouse._darwin.CGEventCreateMouseEvent") as create,
            patch("input.mouse._darwin.CGEventSetIntegerValueField"),
            patch("input.mouse._darwin.CGEventPost"),
            patch.object(c, "_cursor_position", return_value=(400.0, 300.0)),
            patch.object(c._logger, "warning") as warn,
        ):
            c._inject_relative(7, -5)
            c._inject_relative(7, -5)

        assert create.call_count == 2, "both moves must still be delivered"
        # current position + delta, since the OS is not applying it for us here
        assert create.call_args.args[2] == (407.0, 295.0)
        warn.assert_called_once()

    @pytest.mark.parametrize(
        "button, expected_type",
        [
            (ButtonMapping.left.value, "_NX_LMOUSEDRAGGED"),
            (ButtonMapping.right.value, "_NX_RMOUSEDRAGGED"),
        ],
    )
    def test_drag_motion_stays_on_hid_with_the_dragged_type(
        self,
        event_bus,
        mock_stream_handler,
        mock_mouse_controller,
        button,
        expected_type,
    ):
        """A held button changes the event type, never the path.

        Falling back to a CGEvent while dragging reintroduces the absolute
        position, and that made a grabbed cursor drift again as soon as the user
        held a mouse button in a game. The HID system posts the type we ask for,
        so the drag survives on the HID path.
        """
        from input.mouse import _darwin

        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._pressed = True
        c._is_dragging = True
        c._previous_button = button
        ctx, injector = self._patch_hid(ok=True)

        with (
            ctx,
            patch("input.mouse._darwin.CGEventCreateMouseEvent") as create,
            patch.object(c, "_cursor_position", return_value=(400.0, 300.0)),
        ):
            c._inject_relative(7, -5)

        create.assert_not_called(), "no absolute position may be posted while dragging"
        injector.post.assert_called_once_with(7, -5, getattr(_darwin, expected_type))

    def test_drag_keeps_the_dragged_type_on_the_cgevent_fallback(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Without the HID path a drag must still arrive as a MouseDragged event."""
        from input.mouse import _darwin

        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._pressed = True
        c._is_dragging = True
        c._previous_button = ButtonMapping.right.value
        ctx, _ = self._patch_hid(ok=False)

        with (
            ctx,
            patch("input.mouse._darwin.CGEventCreateMouseEvent") as create,
            patch("input.mouse._darwin.CGEventSetIntegerValueField"),
            patch("input.mouse._darwin.CGEventPost"),
            patch.object(c, "_cursor_position", return_value=(400.0, 300.0)),
        ):
            c._inject_relative(7, -5)

        assert create.call_args.args[1] == _darwin.kCGEventRightMouseDragged

    def test_local_events_suppression_is_disabled_on_init(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Our own warps must not freeze our own injected motion.

        A warp suppresses local hardware events for 0.25 s, and the HID
        injection *is* local hardware input - that was the multi-second dead
        cursor at the crossing point. A failure must not stop the client.
        """
        suppress = MagicMock()
        self._make_client(
            event_bus, mock_stream_handler, mock_mouse_controller, suppress
        )
        suppress.assert_called_once_with(0.0)

        self._make_client(
            event_bus,
            mock_stream_handler,
            mock_mouse_controller,
            MagicMock(side_effect=RuntimeError("gone")),
        )

    def test_the_injection_reports_no_displacement_to_shared_code(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """No path may hand an applied displacement back to the base class.

        It used to, and the value meant two different things: pushing into a
        bound where the cursor provably moves 0 px, this backend reported 0
        while Windows reported the full raw delta. Shared code that decided
        anything from it was therefore right on at most one platform - which
        is how the return gate became unreachable here. The displacement is
        still measured, but it stays local (``_immobile_moves``).
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)

        for hid_ok in (True, False):
            ctx, _ = self._patch_hid(ok=hid_ok)
            with (
                ctx,
                patch("input.mouse._darwin.CGEventCreateMouseEvent"),
                patch("input.mouse._darwin.CGEventSetIntegerValueField"),
                patch("input.mouse._darwin.CGEventPost"),
                patch.object(c, "_find_monitor_for_cursor", return_value=None),
                patch.object(c, "_cursor_position", return_value=(100.0, 100.0)),
            ):
                assert c._inject_relative(10, -5) is None, f"hid_ok={hid_ok}"
                assert c._inject_relative(10, -5) is None, f"hid_ok={hid_ok}"

    def test_pushing_at_the_desktop_bound_is_not_a_held_pointer(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Geometric immobility must not suspend edge routing.

        A cursor against the screen edge does not move when pushed further that
        way - measured, the OS simply swallows the delta on the HID path. Read
        as "an app is holding the pointer" it would stop ``_check_edge`` exactly
        while the user pushes at the edge to hand control back to the server.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._screen_bbox = (0, 0, 1920, 1080)
        ctx, _ = self._patch_hid(ok=True)

        with (
            ctx,
            patch.object(c, "_find_monitor_for_cursor", return_value=None),
            patch.object(c, "_cursor_position", return_value=(0.0, 500.0)),
        ):
            c._inject_relative(-10, 0)  # establishes the baseline
            for _ in range(6):
                c._inject_relative(-10, 0)  # pushing left, already at x=0
                assert c._immobile_moves == 0

            # Same immobility, but with room to move: that IS a held pointer.
            with patch.object(c, "_cursor_position", return_value=(500.0, 500.0)):
                c._inject_relative(-10, 0)  # new baseline
                c._inject_relative(-10, 0)
                assert c._immobile_moves == 1

    def test_fallback_position_cannot_run_past_the_desktop(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The CGEvent fallback must not compound past the screen edge.

        A CGEvent carries an absolute location and the read-back is the location
        we posted, not where the cursor ended up: without a clamp, ``pos + delta``
        compounds every event (measured: -600 px after 30 pushes at the left
        edge, while the visible cursor sat still at 0).
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._screen_bbox = (0, 0, 1920, 1080)
        ctx, _ = self._patch_hid(ok=False)

        # The read-back follows what we post, exactly as macOS does here.
        posted = {"x": 300.0}

        with (
            ctx,
            patch("input.mouse._darwin.CGEventCreateMouseEvent") as create,
            patch("input.mouse._darwin.CGEventSetIntegerValueField"),
            patch("input.mouse._darwin.CGEventPost"),
            patch.object(c, "_find_monitor_for_cursor", return_value=None),
            patch.object(
                c, "_cursor_position", side_effect=lambda: (posted["x"], 500.0)
            ),
        ):
            for _ in range(30):
                c._inject_relative(-20, 0)
                posted["x"] = create.call_args.args[2][0]

        assert posted["x"] == 0.0, "position ran past the desktop bound"
        assert all(call.args[2][0] >= 0 for call in create.call_args_list)

    def test_immobile_cursor_counts_up_and_resets(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """A pointer the OS won't move is counted, so routing can stand down.

        While an app holds the cursor, ``EdgeDetector.pushed_edge`` would read
        "pushing at the edge" off deltas that move nothing and then clamp -
        warping the very cursor the game is keeping still.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        ctx, _ = self._patch_hid(ok=True)

        with ctx, patch.object(c, "_cursor_position", return_value=(50.0, 50.0)):
            c._inject_relative(10, 0)  # no baseline yet: unknown, not counted
            assert c._immobile_moves == 0
            for expected in (1, 2, 3, 4):
                c._inject_relative(10, 0)
                assert c._immobile_moves == expected
            assert c._immobile_moves >= c.IMMOBILE_MOVES_BEFORE_HOLD

        # A move the OS does apply clears it immediately.
        with ctx, patch.object(c, "_cursor_position", return_value=(60.0, 50.0)):
            c._inject_relative(10, 0)
        assert c._immobile_moves == 0

    @pytest.mark.anyio
    async def test_edge_routing_stands_down_while_pointer_is_held(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """The worker skips edge detection once the immobile run is long enough.

        Both directions are asserted: a moving cursor must still be routed.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._is_active = True
        move = MouseEvent(x=-1, y=-1, dx=10, dy=0, action=MouseEvent.MOVE_ACTION)

        async def pump():
            c._running = True
            await c._queue.put(MagicMock())
            worker = asyncio.create_task(c._run_worker())
            while not c._queue.empty():
                await asyncio.sleep(0.005)
            await asyncio.sleep(0.005)
            c._running = False
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

        with (
            patch("input.mouse._base.EventMapper.get_event", return_value=move),
            patch.object(c, "_move_cursor"),
            patch.object(c, "_check_edge", new=AsyncMock()) as check,
        ):
            c._immobile_moves = 0
            await pump()
            assert check.await_count == 1, "a moving cursor must still be routed"

            check.reset_mock()
            c._immobile_moves = c.IMMOBILE_MOVES_BEFORE_HOLD
            await pump()
            check.assert_not_awaited()

    def test_warp_cursor_generates_no_event(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Absolute placement uses CGWarpMouseCursorPosition.

        pynput's position setter posts a MouseMoved CGEvent; a landing repeats
        the placement ten times, which a focused game would read as camera
        movement. The warp also drops the measurement baseline - a jump is not
        travel.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        c._last_seen_pos = (1.0, 2.0)
        c._immobile_moves = 5

        with (
            patch("input.mouse._darwin.CGWarpMouseCursorPosition") as warp,
            patch("input.mouse._darwin.CGEventPost") as post,
        ):
            c._warp_cursor(640, 480)

        warp.assert_called_once_with((640.0, 480.0))
        post.assert_not_called()
        assert c._last_seen_pos is None
        assert c._immobile_moves == 0

    def test_cursor_position_reads_the_event_system(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Reads come from the event system, not from pynput's AppKit value."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        mock_mouse_controller.position = (11, 22)

        class _Loc:
            x, y = 333.0, 444.0

        with (
            patch("input.mouse._darwin.CGEventCreate", return_value="evt"),
            patch("input.mouse._darwin.CGEventGetLocation", return_value=_Loc()) as get,
        ):
            assert c._cursor_position() == (333.0, 444.0)
        get.assert_called_once_with("evt")

    @pytest.mark.anyio
    async def test_activation_retries_a_degraded_injection_path(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """A transient HID failure must not pin the whole session to CGEvents.

        Activation is the one moment where retrying costs nothing: it is not the
        move path, and control has just arrived.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        ctx, injector = self._patch_hid(ok=False, failure="IOServiceOpen returned 0x…")

        with ctx:
            await c._on_client_active(ClientActiveEvent(client_uid="server"))
            injector.retry.assert_called_once()

            # ...and it must stay off the hot path. With HID down the move
            # takes the CGEvent fallback, which must not reach the OS.
            injector.retry.reset_mock()
            with (
                patch.object(c, "_cursor_position", return_value=(1.0, 2.0)),
                patch("input.mouse._darwin.CGEventPost"),
            ):
                c._inject_relative(3, 0)
            injector.retry.assert_not_called()
        await c.stop()

    def test_no_pointer_lock_heuristic_remains(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Structural regression guard: the visibility heuristic must stay gone.

        It froze the cursor while typing in three successive shapes; macOS
        exposes no way to tell a game's grab from AppKit's text-field auto-hide,
        so any reintroduction is a bug, not a tuning problem.
        """
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        for attr in (
            "_refresh_pointer_lock",
            "_release_pointer_lock",
            "_cursor_is_hidden",
            "_reveal_transient_hide",
            "_pointer_locked",
        ):
            assert not hasattr(c, attr), attr

    def test_inject_relative_stamps_hid_deltas(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """On the CGEvent fallback the raw dx/dy still ride in the delta fields."""
        from input.mouse import _darwin

        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        ctx, _ = self._patch_hid(ok=False)

        with (
            ctx,
            patch("input.mouse._darwin.CGEventCreateMouseEvent", return_value="evt"),
            patch("input.mouse._darwin.CGEventSetIntegerValueField") as stamp,
            patch("input.mouse._darwin.CGEventPost"),
            patch.object(c, "_cursor_position", return_value=(10.0, 10.0)),
        ):
            c._inject_relative(3, -9)

        stamped = {call.args[1]: call.args[2] for call in stamp.call_args_list}
        assert stamped[_darwin.kCGMouseEventDeltaX] == 3
        assert stamped[_darwin.kCGMouseEventDeltaY] == -9

    def test_fallback_posts_a_plain_move_to_the_hid_tap(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        """Completes the fallback matrix: type, tap and source of the position."""
        from input.mouse import _darwin

        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        ctx, _ = self._patch_hid(ok=False)

        with (
            ctx,
            patch(
                "input.mouse._darwin.CGEventCreateMouseEvent", return_value="evt"
            ) as create,
            patch("input.mouse._darwin.CGEventSetIntegerValueField"),
            patch("input.mouse._darwin.CGEventPost") as post,
            patch.object(c, "_cursor_position", return_value=(10.0, 20.0)) as pos,
        ):
            c._inject_relative(3, -9)

        assert create.call_args.args[1] == _darwin.kCGEventMouseMoved
        assert create.call_args.args[2] == (13.0, 11.0)
        post.assert_called_once_with(_darwin.kCGHIDEventTap, "evt")
        assert pos.called, "the position must come from the event system"

    @pytest.mark.parametrize("failing", ["read", "post"])
    def test_fallback_of_the_fallback_is_pynput(
        self, event_bus, mock_stream_handler, mock_mouse_controller, failing
    ):
        """When even the CGEvent path can't run, the cursor must still move."""
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        ctx, _ = self._patch_hid(ok=False)
        create = patch(
            "input.mouse._darwin.CGEventCreateMouseEvent",
            side_effect=RuntimeError("no event source"),
        )
        position = patch.object(
            c,
            "_cursor_position",
            return_value=None if failing == "read" else (1.0, 2.0),
        )

        with ctx, create, position:
            assert c._inject_relative(7, -5) is None

        mock_mouse_controller.move.assert_called_once_with(dx=7, dy=-5)


# ============================================================================
# macOS HID injector Tests
# ============================================================================


@pytest.mark.skipif(sys.platform != "darwin", reason="Quartz event tap")
class TestDarwinServerMotion:
    """The server reads position and device delta off the same tap event."""

    def _listener(self, event_bus, stream):
        from input.mouse import _darwin

        with (
            _ScreenGeometry(1728, 1117),
            patch.object(_darwin, "_enable_cursor_hide_in_background"),
        ):
            listener = _darwin.ServerMouseListener(event_bus, stream, stream)
        listener._on_server_motion = MagicMock(return_value=True)  # type: ignore[method-assign]
        return listener

    @staticmethod
    def _move(x, y, dx, dy, pid=0):
        from Quartz import (
            CGEventCreateMouseEvent,
            CGEventSetIntegerValueField,
            kCGEventMouseMoved,
            kCGEventSourceUnixProcessID,
            kCGMouseEventDeltaX,
            kCGMouseEventDeltaY,
        )

        event = CGEventCreateMouseEvent(None, kCGEventMouseMoved, (x, y), 0)
        CGEventSetIntegerValueField(event, kCGMouseEventDeltaX, dx)
        CGEventSetIntegerValueField(event, kCGMouseEventDeltaY, dy)
        CGEventSetIntegerValueField(event, kCGEventSourceUnixProcessID, pid)
        return event

    @pytest.mark.anyio
    async def test_a_move_carries_its_device_delta(
        self, event_bus, mock_stream_handler
    ):
        from Quartz import kCGEventMouseMoved

        listener = self._listener(event_bus, mock_stream_handler)
        event = self._move(974, 0, 0, -78, pid=4242)

        listener.on_move(974, 0)
        passed = listener._darwin_mouse_suppress_filter(kCGEventMouseMoved, event)

        assert passed is event
        listener._on_server_motion.assert_called_once_with(974.0, 0.0, (0, -78))

    @pytest.mark.anyio
    async def test_our_own_placement_is_not_a_push(
        self, event_bus, mock_stream_handler
    ):
        """The return landing is posted by this process: a position only."""
        import os

        from Quartz import kCGEventMouseMoved

        listener = self._listener(event_bus, mock_stream_handler)
        event = self._move(974, 0, 0, -30, pid=os.getpid())

        listener.on_move(974, 0)
        listener._darwin_mouse_suppress_filter(kCGEventMouseMoved, event)

        listener._on_server_motion.assert_called_once_with(974.0, 0.0, None)

    @pytest.mark.anyio
    async def test_a_crossing_hides_the_cursor_on_the_tap_thread(
        self, event_bus, mock_stream_handler
    ):
        from Quartz import kCGEventMouseMoved

        listener = self._listener(event_bus, mock_stream_handler)

        def crossing(*_):
            listener._handling_cross_screen = True
            return True

        listener._on_server_motion.side_effect = crossing
        listener._hide_and_pin = MagicMock()  # type: ignore[method-assign]

        listener.on_move(974, 0)
        listener._darwin_mouse_suppress_filter(
            kCGEventMouseMoved, self._move(974, 0, 0, -78)
        )

        listener._hide_and_pin.assert_called_once()


@pytest.mark.skipif(sys.platform != "darwin", reason="IOKit-backed HID injection")
class TestDarwinHIDInjector:
    """The HID path must degrade to CGEvents loudly, and never silently.

    ``IOHIDPostEvent`` is deprecated, so every one of these failure modes is a
    plausible future - and the pointer of the whole macOS client rides on it.
    """

    def _injector(self, **kwargs):
        from input.mouse import _darwin

        return _darwin._HIDRelativeInjector(**kwargs)

    @staticmethod
    def _virtual_clock():
        """Time that passes only through the self-test's own ``sleep``.

        The self-test is a deadline loop. On the real clock its outcome would
        depend on how loaded the machine is, not on the logic under test.
        """
        clock = {"now": 1000.0}

        def sleep(seconds):
            clock["now"] += seconds

        return clock, (
            patch("input.mouse._darwin.monotonic", lambda: clock["now"]),
            patch("input.mouse._darwin.sleep", sleep),
        )

    def test_forced_cgevent_mode_never_opens_iokit(self, monkeypatch):
        """The escape hatch takes exactly the same path as a real failure."""
        from input.mouse import _darwin

        monkeypatch.setenv(_darwin.FORCE_CGEVENT_ENV_VAR, "1")
        injector = self._injector(forced_off=_darwin._forced_cgevent_reason())

        with patch("ctypes.CDLL") as cdll:
            assert injector.post(5, 0) is False
        cdll.assert_not_called()
        assert injector.available is False
        assert _darwin.FORCE_CGEVENT_ENV_VAR in (injector.take_failure() or "")
        # Drained: a degradation is reported once, not once per event.
        assert injector.take_failure() is None

    def test_forced_mode_is_not_retried(self, monkeypatch):
        """An explicit opt-out must survive activation retries."""
        from input.mouse import _darwin

        monkeypatch.setenv(_darwin.FORCE_CGEVENT_ENV_VAR, "1")
        injector = self._injector(forced_off=_darwin._forced_cgevent_reason())

        assert injector.retry(lambda: (0.0, 0.0)) is False
        assert injector.available is False

    def test_env_var_is_strict_about_its_value(self, monkeypatch):
        """Same convention as PERPETUA_DAEMON_FORCE_EXIT: only "1" opts in."""
        from input.mouse import _darwin

        for value in ("0", "true", "yes", ""):
            monkeypatch.setenv(_darwin.FORCE_CGEVENT_ENV_VAR, value)
            assert _darwin._forced_cgevent_reason() is None, value
        monkeypatch.setenv(_darwin.FORCE_CGEVENT_ENV_VAR, "1")
        assert _darwin._forced_cgevent_reason() is not None

    def test_self_test_disables_when_the_cursor_does_not_move(self):
        """The failure mode a deprecated API really has: a silent no-op.

        A motionless cursor is indistinguishable from an app holding the
        pointer, so without this probe the fallback would never engage and the
        cursor would just stay dead.
        """
        injector = self._injector()

        with patch.object(injector, "post", return_value=True) as post:
            assert injector.verify(lambda: (100.0, 100.0)) is False

        assert injector.available is False
        assert "did not move" in (injector.take_failure() or "")
        # It still put the probe delta back before giving up.
        assert [call.args for call in post.call_args_list] == [(1, 0), (-1, 0)]

    def test_self_test_passes_and_restores_the_cursor(self):
        """A working path stays available and leaves the cursor where it was."""
        injector = self._injector()
        positions = iter([(100.0, 100.0), (101.0, 100.0)])

        with patch.object(injector, "post", return_value=True) as post:
            assert injector.verify(lambda: next(positions)) is True

        assert injector.available is True
        assert injector.take_failure() is None
        assert [call.args for call in post.call_args_list] == [(1, 0), (-1, 0)]

    def test_self_test_waits_for_the_position_to_catch_up(self):
        """The read lags the injection, so one immediate look is not enough.

        Measured on Darwin 25.5: still unchanged 2 ms after the post, changed by
        10 ms. Judging on the first read would disable a healthy HID path and
        silently give up the game fidelity it exists for.
        """
        injector = self._injector()
        # Stale, stale, stale, then the pixel finally lands.
        positions = iter([(100.0, 100.0)] * 4 + [(101.0, 100.0)])
        _, (monotonic, sleep) = self._virtual_clock()

        with patch.object(injector, "post", return_value=True), monotonic, sleep:
            assert injector.verify(lambda: next(positions)) is True
        assert injector.available is True

    def test_self_test_gives_up_after_its_timeout(self):
        """The polling must be bounded - it runs on the loop at activation."""
        injector = self._injector()
        clock, (monotonic, sleep) = self._virtual_clock()
        started = clock["now"]

        with patch.object(injector, "post", return_value=True), monotonic, sleep:
            assert injector.verify(lambda: (100.0, 100.0)) is False

        # It stops at its deadline, give or take the one poll that crosses it.
        elapsed = clock["now"] - started
        assert injector.SELF_TEST_TIMEOUT <= elapsed < injector.SELF_TEST_TIMEOUT + 0.01
        assert "did not move" in (injector.take_failure() or "")

    def test_self_test_needs_a_readable_position(self):
        injector = self._injector()
        assert injector.verify(lambda: None) is False
        assert injector.available is False
        assert "self-test" in (injector.take_failure() or "")

    @pytest.mark.parametrize(
        "break_at, expected",
        [
            ("matching", "IOServiceMatching"),
            ("service", "service not found"),
            ("open", "IOServiceOpen returned"),
            ("raise", "IOServiceOpen failed"),
        ],
    )
    def test_every_open_failure_records_a_reason(self, break_at, expected):
        """No silent degradation: each way IOKit can fail names itself."""
        injector = self._injector()
        iokit = MagicMock()
        iokit.IOServiceMatching.return_value = 0 if break_at == "matching" else 1234
        iokit.IOServiceGetMatchingService.return_value = (
            0 if break_at == "service" else 99
        )
        iokit.IOServiceOpen.return_value = 0xE00002C1 if break_at == "open" else 0
        if break_at == "raise":
            iokit.IOServiceOpen.side_effect = RuntimeError("boom")

        # Only IOKit is faked: the libSystem lookup for mach_task_self_ is real,
        # so the failure under test is the only thing that fails.
        import ctypes as _ctypes

        real_cdll = _ctypes.CDLL

        def cdll(path, *args, **kwargs):
            if "IOKit" in str(path):
                return iokit
            return real_cdll(path, *args, **kwargs)

        with patch("ctypes.CDLL", side_effect=cdll):
            assert injector.post(1, 0) is False

        assert injector.available is False
        reason = injector.take_failure()
        assert reason and expected in reason
        assert injector.take_failure() is None

    def test_post_failure_records_a_reason(self):
        """A non-zero IOReturn, or a raising call, hands over to the fallback."""
        for setup, expected in (
            (
                lambda k: setattr(
                    k, "IOHIDPostEvent", MagicMock(return_value=0xE00002C7)
                ),
                "returned 0x",
            ),
            (
                lambda k: setattr(
                    k, "IOHIDPostEvent", MagicMock(side_effect=OSError("x"))
                ),
                "failed - OSError",
            ),
        ):
            injector = self._injector()
            injector._iokit = MagicMock()
            injector._opened = True
            injector._connect = 7
            setup(injector._iokit)

            assert injector.post(1, 0) is False
            assert injector.available is False
            assert expected in (injector.take_failure() or "")

    def test_missing_handle_degrades_with_a_reason(self):
        """The one branch that used to degrade silently.

        ``available`` was cleared without recording why, so the caller - which
        only warns when there is a reason - stayed quiet about running on the
        fallback.
        """
        injector = self._injector()
        injector._opened = True  # "already opened" but no handle: never silent
        injector._iokit = None

        assert injector.post(1, 0) is False
        assert injector.available is False
        assert injector.take_failure(), "degradation must name itself"

    def test_closed_connection_is_not_posted_to(self):
        """After close() a post must degrade, not target io_connect_t 0."""
        injector = self._injector()
        injector._iokit = MagicMock()
        injector._opened = True
        injector._connect = 7

        injector.close()

        assert injector.available is False
        assert injector._iokit is None
        assert injector.post(1, 0) is False

    def test_retry_reopens_a_degraded_path(self):
        """A transient failure at daemon start must not pin the whole session."""
        injector = self._injector()
        injector._opened = True
        injector._disable("IOServiceOpen returned 0xE00002C1")
        assert injector.available is False

        with patch.object(injector, "verify", return_value=True) as verify:
            assert injector.retry(lambda: (0.0, 0.0)) is True

        verify.assert_called_once()
        assert injector._opened is False, "a retry must re-open, not reuse the handle"
        assert injector.available is True

    def test_retry_is_a_no_op_while_the_path_works(self):
        """Nothing to recover: activation must not disturb a healthy path."""
        injector = self._injector()

        with patch.object(injector, "verify") as verify:
            assert injector.retry(lambda: (0.0, 0.0)) is True

        verify.assert_not_called()


class TestDirectionalHotkeyAnchor:
    """The hotkey resolves from the cached anchor, never from a live read.

    Constructing a ``MouseController`` to read ``.position`` was gated on a
    client being active - i.e. on the OS position being stale - and on Wayland
    it opens a RemoteDesktop portal session with its own permission dialog.
    """

    _BINDING = {
        "server_monitor_id": 0,
        "server_edge": "right",
        "server_axis_start": 0.0,
        "server_axis_end": 1.0,
        "client_monitor_id": 7,
        "client_edge": "left",
        "client_axis_start": 0.0,
        "client_axis_end": 1.0,
    }

    def _listener(self, event_bus, stream, mock_mouse_listener):
        with patch("input.mouse._base.MouseListener", return_value=mock_mouse_listener):
            with _ScreenGeometry(1920, 1080):
                listener = ServerMouseListener(
                    event_bus, stream, stream, filtering=False
                )
        listener._active_clients = {"c1": True}
        listener._edge_bindings_by_client = {"c1": [self._BINDING]}
        listener._rebuild_snapshots()
        listener.event_bus.dispatch = AsyncMock()
        return listener

    @pytest.mark.anyio
    async def test_no_controller_is_constructed(
        self, event_bus, mock_stream_handler, mock_mouse_listener
    ):
        from event import ScreenSwitchDirectionalRequestEvent

        listener = self._listener(event_bus, mock_stream_handler, mock_mouse_listener)
        # A client is active: the branch that used to read the controller.
        listener._listening = True
        listener._note_server_cursor(1919, 540)

        with patch("input.mouse.backend.MouseController") as controller_cls:
            await listener._on_hotkey_directional(
                ScreenSwitchDirectionalRequestEvent(edge=Edge.RIGHT)
            )

        controller_cls.assert_not_called()

    @pytest.mark.anyio
    async def test_the_anchor_is_what_resolves(
        self, event_bus, mock_stream_handler, mock_mouse_listener
    ):
        from event import ScreenSwitchDirectionalRequestEvent

        listener = self._listener(event_bus, mock_stream_handler, mock_mouse_listener)
        listener._note_server_cursor(1919, 540)

        await listener._on_hotkey_directional(
            ScreenSwitchDirectionalRequestEvent(edge=Edge.RIGHT)
        )

        sent = [c.args[0] for c in mock_stream_handler.send.call_args_list]
        crossings = [e for e in sent if isinstance(e, CrossScreenCommandEvent)]
        assert [e.target for e in crossings] == ["c1"]

    @pytest.mark.anyio
    async def test_an_unobserved_anchor_falls_back_to_the_desktop_centre(
        self, event_bus, mock_stream_handler, mock_mouse_listener
    ):
        # Before any observation the seed must still be a resolvable point, or
        # the first press after start is a no-op.
        listener = self._listener(event_bus, mock_stream_handler, mock_mouse_listener)

        assert listener._last_server_cursor_pos == (960.0, 540.0)
        assert listener.resolve_neighbour(Edge.RIGHT, 960.0, 540.0) == "c1"


class TestClientWithoutCursorFeedback:
    """A client that can't read its cursor executes the server's positions."""

    def _make_client(self, event_bus, mock_stream_handler, mock_mouse_controller):
        with patch(
            "input.mouse._base.MouseController", return_value=mock_mouse_controller
        ):
            c = ClientMouseController(
                event_bus, mock_stream_handler, mock_stream_handler
            )
        c.CURSOR_FEEDBACK = False
        c._is_active = True
        return c

    async def _pump(self, c, event):
        c._running = True
        await c._queue.put(MagicMock())
        with patch("input.mouse._base.EventMapper.get_event", return_value=event):
            worker = asyncio.create_task(c._run_worker())
            while not c._queue.empty():
                await asyncio.sleep(0.005)
            await asyncio.sleep(0.005)
            c._running = False
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

    @pytest.mark.anyio
    async def test_an_absolute_event_warps_to_its_pixels(
        self, event_bus, mock_stream_handler, mock_mouse_controller
    ):
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        with (
            patch.object(c, "_warp_cursor") as warp,
            patch.object(c, "_check_edge", new=AsyncMock()) as check,
        ):
            await self._pump(
                c, MouseEvent(x=640, y=400, action=MouseEvent.ABSOLUTE_ACTION)
            )
        warp.assert_called_once_with(640, 400)
        check.assert_not_awaited()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "event",
        [
            MouseEvent(x=-1, y=-1, dx=10, dy=0, action=MouseEvent.MOVE_ACTION),
            MouseEvent(x=0.0, y=0.5, action=MouseEvent.POSITION_ACTION),
        ],
        ids=["move", "position"],
    )
    async def test_no_edge_routing_on_a_position_it_cannot_see(
        self, event_bus, mock_stream_handler, mock_mouse_controller, event
    ):
        c = self._make_client(event_bus, mock_stream_handler, mock_mouse_controller)
        with (
            patch.object(c, "_move_cursor"),
            patch.object(c, "_position_cursor", new=AsyncMock()),
            patch.object(c, "_check_edge", new=AsyncMock()) as check,
        ):
            await self._pump(c, event)
        check.assert_not_awaited()
