"""Unified server API to configure and manage server components."""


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

import asyncio
import contextlib
import errno
import socket
import sys
import threading

from typing import (
    TYPE_CHECKING,
    Optional,
    Dict,
    List,
    Tuple,
    Callable,
    Awaitable,
    Collection,
)

from config import ApplicationConfig, ServerConfig
from model.client import ClientObj, ClientsManager, ScreenPosition
from model.placement import Placement
from event.bus import AsyncEventBus
from event.notification import (
    NotificationEvent,
    ClientApprovalRequestedEvent,
    ClientApprovalResolvedEvent,
    ClientRejectedEvent,
    ClientConnectedEvent as ClientConnectedNotification,
    ClientDisconnectedEvent as ClientDisconnectedNotification,
    ConfigSavedEvent,
    InputConsentEvent,
    MonitorTopologyChangedEvent,
    LayoutStatusChangedEvent,
    OtpGeneratedEvent,
    PairingRequestEvent,
    StreamEnabledEvent,
    StreamDisabledEvent,
)
from event import (
    ActiveScreenChangedEvent,
    BusEventType,
    ClientConnectedEvent,
    ClientDisconnectedEvent,
    ClientInputConsentEvent,
    ClientLayoutUpdatedEvent,
    ClientMonitorsUpdatedEvent,
    ClientStreamReconnectedEvent,
)

from network.connection.server import ConnectionHandler
from network.connection.streams import Connections
from network.stream.handler.server import (
    UnidirectionalStreamHandler,
    BidirectionalStreamHandler,
    MulticastStreamHandler,
)
from network.stream import StreamType
from network.stream.handler import StreamHandler

from command import ServerCommandHandler

from input.cursor import CursorHandlerWorker
from input.mouse import ServerMouseListener, ServerMouseController
from input.keyboard import ServerKeyboardListener
from input.clipboard import ClipboardListener, ClipboardController

from utils import BackgroundTasks
from utils.metrics import PerformanceMonitor
from utils.net import (
    is_bind_all,
    list_local_interfaces_async,
    resolve_advertise_addresses,
)
from utils.crypto.identity import DeviceIdentity
from utils.crypto.sharing import CertificateSharing
from utils.crypto.trust import ROLE_CLIENT, TrustStore

from utils.logging import get_logger

from . import ServiceDiscovery

if TYPE_CHECKING:
    from utils.screen import LayoutResolution


class ServerStartError(Exception):
    """Startup failure for a known, user-actionable reason.

    The daemon surfaces ``str(exc)`` as the CommandError message so the
    GUI shows something useful without a second notification.
    """

    def __init__(self, message: str, reason: str = "", **details):
        super().__init__(message)
        self.reason = reason
        self.details = details


class Server:
    """Manages server configuration, clients, connections, SSL and cert sharing."""

    CLEANUP_DELAY = 0.5

    # How often the advertised address set is re-derived while running, so a
    # cable plugged in after start still gets announced. Matches the local-IP
    # cache TTL in utils.net.
    ADVERTISE_REFRESH_INTERVAL = 30.0

    # A single TXT string caps at 255 bytes; 15 dotted quads plus separators
    # stays well inside that with room for the key.
    MAX_TXT_ADDRESSES = 15

    def __init__(
        self,
        app_config: Optional[ApplicationConfig] = None,
        server_config: Optional[ServerConfig] = None,
        auto_load_config: bool = True,
    ):
        self.app_config = app_config or ApplicationConfig()
        self.config = server_config or ServerConfig(self.app_config)

        if auto_load_config:
            self.config.sync_load()

        self._logger = get_logger(self.__class__.__name__, level=self.config.log_level)
        self._logger.info("Logger initialized", level=self.config.log_level)

        self._load_authorized_clients()

        self._identity = DeviceIdentity(self.app_config.get_certificate_path())
        self._trust = TrustStore(self.app_config.get_certificate_path())
        self._cert_sharing: Optional[CertificateSharing] = None

        # Interface enumeration taken once per start / advertise refresh and
        # shared between the certificate SAN and the mDNS record, so the two
        # can never disagree. Set before the certificate block below, which
        # already reads it.
        self._iface_snapshot: Optional[list] = None
        # Addresses currently advertised, in preference order.
        self._advertised_addresses: List[str] = []
        self._advertise_watch_task: Optional[asyncio.Task] = None

        # The identity exists before the first start, so the GUI can show it.
        try:
            self._identity.ensure()
            self.config.uid = self._identity.device_id
        except OSError as e:
            # Construction must never fail
            self._logger.error(
                "Deferring device identity setup to server start", error=str(e)
            )

        self.event_bus = AsyncEventBus()

        self._stream_handlers: Dict[int, StreamHandler] = {}
        # Open connections by device id: the connection handler writes it,
        # the stream handlers read it. Both are rebuilt at every start; stop
        # empties it (every client is disconnected).
        self._connections: Connections = Connections()
        self._components = {}
        self._running = False
        # Set while start() is in progress, like the client's flag: a
        # starting server counts as running, so the daemon neither starts
        # it twice nor drops it for the other service halfway through.
        self._is_starting = asyncio.Event()
        # Set whenever no start() is in progress; stop() waits on it.
        self._start_settled = asyncio.Event()
        self._start_settled.set()

        self._metrics_collector = None
        self._performance_monitor = PerformanceMonitor(self._metrics_collector)

        self._mdns_service = ServiceDiscovery()

        self.connection_handler: Optional[ConnectionHandler] = None

        self._notification_callback: Optional[
            Callable[[NotificationEvent], Awaitable[None]]
        ] = None

        # Pending approvals: each unknown client awaiting admin OK
        # spawns a Future resolved via approve_pending_client /
        # deny_pending_client (or by timeout).
        self._pending_approvals: Dict[str, "asyncio.Future[Optional[ClientObj]]"] = {}
        self._pending_approval_meta: Dict[str, Dict[str, str]] = {}
        self._pending_approvals_lock = asyncio.Lock()
        self._approval_request_timeout = 60

        # Monitor-change watcher: polls the OS for the server's monitor
        # topology and reconciles stored client placements when displays
        # are added/removed or resolutions change. Stays None until
        # ``start()`` spawns the task.
        self._monitor_watch_task: Optional[asyncio.Task] = None
        self._known_monitors_signature: tuple = ()
        self.MONITOR_WATCH_INTERVAL = 2.0
        self._bg_tasks = BackgroundTasks()

        # Per-uid asyncio.Lock used to serialize the paths that mutate the
        # same client's placements/monitors: set_client_layout,
        # _on_client_monitors_updated, _on_client_connected. Locks are created
        # lazily on first access via ``_lock_for`` and dropped when the client
        # is removed.
        self._client_locks: Dict[str, asyncio.Lock] = {}
        self._reset_layout_state()

    def _reset_layout_state(self) -> None:
        """No layout in force yet: the first resolution publishes every client."""
        # ``_layout_lock`` is always taken after a per-client lock, never before.
        self._layout_lock = asyncio.Lock()
        self._layout_resolution: Optional["LayoutResolution"] = None
        self._layout_acked_id: Optional[str] = None
        # Server monitors the bindings in force were computed against.
        self._layout_monitors_signature: Optional[tuple] = None

    @property
    def clients_manager(self) -> ClientsManager:
        return self.config.clients_manager

    def _lock_for(self, uid: Optional[str]) -> asyncio.Lock:
        """Return (or create) the per-uid lock that serializes layout/monitor mutations."""
        key = uid or ""
        lock = self._client_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._client_locks[key] = lock
        return lock

    def set_notification_callback(
        self, callback: Optional[Callable[[NotificationEvent], Awaitable[None]]]
    ) -> None:
        self._notification_callback = callback

    async def _send_notification(self, event: NotificationEvent) -> None:
        if self._notification_callback:
            try:
                await self._notification_callback(event)
            except Exception as e:
                self._logger.error("Error sending notification", error=str(e))

    def _load_authorized_clients(self) -> None:
        clients = self.clients_manager.get_clients()
        if len(clients) > 0:
            self._logger.info(
                f"Loaded {len(clients)} authorized clients from configuration"
            )
        else:
            self._logger.info("No authorized clients found in configuration")

    async def save_config(self) -> bool:
        try:
            await self.config.save()
            self._logger.info("Configuration saved successfully")
            await self._send_notification(ConfigSavedEvent(config_type="server"))
            return True
        except Exception as e:
            self._logger.error("Error saving configuration", error=str(e))
            return False

    def enable_ssl(self) -> bool:
        """Enable SSL on next start. Caller must save config manually."""
        try:
            self._identity.ensure()
        except OSError:
            self.config.disable_ssl()
            self._logger.error(
                "Failed to set up the device identity, cannot enable SSL"
            )
            return False

        self.config.enable_ssl()
        self._logger.info("SSL enabled for server connections")
        return True

    def disable_ssl(self) -> None:
        """Disable SSL on next start. Caller must save config manually."""
        self.config.disable_ssl()
        self._logger.info("SSL disabled for server connections")

    def _ensure_identity(self) -> bool:
        """Create the device identity if needed. False when it cannot be stored."""
        try:
            self._identity.ensure()
        except OSError as e:
            self._logger.error("Cannot set up the device identity", error=str(e))
            return False
        return True

    async def start_pairing_service(self) -> bool:
        """Serve pairing on the data port, through its pairing channel.

        Clients send ``REQUEST_PAIRING`` (an OTP shows up on the admin GUI)
        and ``PAIR_DEVICE`` (prove the OTP and exchange device certificates).
        Needs the connection handler running in TLS mode. Idempotent.
        """
        if self.connection_handler is None or not self._ensure_identity():
            return False
        if self._cert_sharing is None:
            self._cert_sharing = CertificateSharing(
                self._identity,
                self._trust,
                pairing_request_callback=self._on_pairing_requested,
                paired_callback=self._on_device_paired,
            )
        self._cert_sharing.start()
        self.connection_handler.set_pairing_handler(self._cert_sharing.handle)
        return True

    def get_security_info(self) -> Dict[str, object]:
        """What the GUI shows in the Security section."""
        return {
            **self._identity.describe(),
            "ssl_enabled": self.config.ssl_enabled,
            "paired_clients": self._trust.count(ROLE_CLIENT),
        }

    async def _on_pairing_requested(self, info: Dict[str, str]) -> None:
        """Bridge a pairing request from CertificateSharing into notifications.

        Emits both PairingRequested (richer payload) and the legacy
        OtpGenerated event so existing GUI listeners keep working.
        """
        try:
            otp = info.get("otp", "")
            timeout_val = int(info.get("timeout", "0") or 0)
            peer_ip = info.get("peer_ip", "")
            hostname = info.get("hostname", "")
            was_active = info.get("was_active", "0") == "1"
        except Exception as e:
            self._logger.error("Malformed pairing info payload", error=str(e))
            return

        await self._send_notification(
            PairingRequestEvent(
                otp=otp,
                timeout=timeout_val,
                peer_ip=peer_ip,
                hostname=hostname,
                was_active=was_active,
            )
        )
        if otp:
            await self._send_notification(
                OtpGeneratedEvent(otp=otp, timeout=timeout_val)
            )

    async def _on_device_paired(self, device_id: str, peer_ip: str) -> None:
        """A client was pinned: the running listener must trust it now."""
        self._logger.info("Client paired", device_id=device_id, peer_ip=peer_ip)
        if self.connection_handler is not None:
            self.connection_handler.reload_trust()

    async def _on_client_rejected(
        self,
        peer_ip: str,
        hostname: str,
        uid: str,
        reason: str,
    ) -> None:
        """Surface an identity-based handshake rejection to the GUI.

        The connection handler rejects clients that fail a certificate/UID/
        hostname/IP check at handshake time; without this bridge the failure is
        invisible outside the daemon log (e.g. a re-paired client whose new UID
        no longer matches the pinned one).
        """
        await self._send_notification(
            ClientRejectedEvent(
                peer_ip=peer_ip,
                reason=reason,
                hostname=hostname,
                uid=uid,
            )
        )

    async def share_certificate(self, timeout: int = 30) -> Tuple[Optional[str], int]:
        """Show an OTP for pairing, reusing the active one if any.

        Returns the OTP and the seconds it is still valid: a reused OTP
        keeps its expiry, so the remaining time is not ``timeout``.
        """
        if self._cert_sharing is None or not self._cert_sharing.is_active():
            self._logger.warning("Pairing needs the server running with TLS")
            return None, 0
        otp, remaining = await self._cert_sharing.ensure_active_otp(timeout=timeout)
        if otp is None:
            return None, 0
        self._logger.info("OTP ready", valid_seconds=remaining)
        return otp, remaining

    async def remove_client(self, uid: str, auto_save: bool = True) -> bool:
        """Remove a client: its configuration and the client role of its pin."""
        client = self.config.get_client(uid=uid)
        if client is None:
            return False
        # Only the client role: a device that is also our server stays pinned,
        # and connecting as a client again goes through approval.
        self._trust.revoke(uid, ROLE_CLIENT)
        if self.connection_handler is not None:
            self.connection_handler.reload_trust()
            if self._running:
                await self.connection_handler.force_disconnect_client(client)
        self.config.remove_client(client=client)
        # Drop the per-uid lock so it doesn't grow unbounded across
        # add/remove cycles. Safe: no other coroutine should hold a
        # reference to this lock after remove.
        self._client_locks.pop(uid, None)

        if auto_save:
            await self.save_config()

        self._logger.info("Removed client", uid=uid)
        return True

    def get_clients(self) -> list[ClientObj]:
        return self.config.get_clients()

    def get_client(self, uid: str) -> Optional[ClientObj]:
        return self.config.get_client(uid=uid)

    async def set_client_layout(
        self,
        uid: str,
        placements: list[dict | Placement],
        auto_save: bool = True,
    ) -> ClientObj:
        """Replace the multi-monitor placements of one client: ``set_layout`` for one."""
        return (await self.set_layout({uid: placements}, auto_save))[0]

    async def set_layout(
        self, layout: dict[str, list[dict | Placement]], auto_save: bool = True
    ) -> list[ClientObj]:
        """Replace the placements of several clients, validated as the final picture.

        Each client is checked against the others of the batch in their new
        state, plus the layout in force and the intent of everyone else. All
        are committed with one save and one resolution, or none is.
        """
        from utils.screen import find_violations

        clients: list[ClientObj] = []
        for uid in sorted(layout):
            client = self.config.get_client(uid=uid)
            if not client:
                raise ValueError(f"Client {uid} not found")
            clients.append(client)

        async with contextlib.AsyncExitStack() as stack:
            # Locks in uid order, so two batches cannot deadlock.
            for client in clients:
                await stack.enter_async_context(self._lock_for(client.uid))

            server_monitors = self._server_monitors()
            if not server_monitors:
                raise ValueError("Server monitors unknown: cannot validate the layout")
            split = {
                c.uid: self._normalize_client_layout(c, layout[c.uid], server_monitors)
                for c in clients
            }
            # Ghosts are no obstacle, as in the resolver.
            batch = {uid: active for uid, (active, _) in split.items()}
            for client in clients:
                # Every active placement must share an edge with the server: a
                # chain through another client monitor has no way back.
                violations = find_violations(
                    batch[client.uid],
                    server_monitors,
                    self._layout_obstacles(client.uid, overrides=batch),
                )
                if violations:
                    raise ValueError(
                        f"{client.get_net_id()}: "
                        f"{violations[0].describe(self._client_names())}"
                    )

            # Commit.
            for client in clients:
                active, ghosts = split[client.uid]
                client.placements = active + ghosts
                self.clients_manager.update_client(client)
            self._logger.info(
                "Layout set",
                placements={
                    c.get_net_id() or c.uid: len(c.placements) for c in clients
                },
            )
            if auto_save and clients:
                await self.save_config()

            # Hot-reload the listener's routing cache so the new placements
            # take effect on the next crossing, without forcing a reconnect.
            if clients:
                await self._resolve_and_publish_layout(
                    "save", server_monitors, force_uids=[c.uid for c in clients]
                )
        return clients

    def _normalize_client_layout(
        self, client: ClientObj, placements: list[dict | Placement], server_monitors
    ) -> tuple[list[Placement], list[Placement]]:
        """Parse, check and fit one client's placements: (active, ghosts).

        The same rules as the resolver, but strict. Overlaps are checked by the caller.
        """
        from utils.screen import IssueKind, fit_placements, inactive_reason

        try:
            incoming = [Placement.coerce(raw) for raw in placements or []]
        except ValueError as e:
            raise ValueError(f"{client.get_net_id()}: {e}") from None
        ids = [p.client_monitor_id for p in incoming]
        dup = next((m for m in ids if ids.count(m) > 1), None)
        if dup is not None:
            raise ValueError(f"Monitor {dup} of {client.get_net_id()} is placed twice")

        stored = {p.client_monitor_id: p for p in client.placements}
        active: list[Placement] = []
        ghosts: list[Placement] = []
        for p in incoming:
            reason = inactive_reason(p, client.monitor_ids, server_monitors)
            # A missing client monitor is always kept; a detached one only as it was saved.
            if reason is IssueKind.UNKNOWN_MONITOR or (
                reason is IssueKind.DETACHED and stored.get(p.client_monitor_id) == p
            ):
                ghosts.append(p)
            else:
                active.append(p)
        return fit_placements(active, client.monitors, server_monitors), ghosts

    @staticmethod
    def _monitors_signature(monitors) -> tuple:
        """Hashable fingerprint of a monitor list.

        Two enumerations with the same (id, bbox, primary) tuple are
        treated as identical even if Python recreated the dataclasses;
        anything else triggers a topology-changed event.
        """
        sig = []
        for m in monitors or []:
            sig.append(
                (
                    int(getattr(m, "monitor_id", 0)),
                    int(getattr(m, "min_x", 0)),
                    int(getattr(m, "min_y", 0)),
                    int(getattr(m, "max_x", 0)),
                    int(getattr(m, "max_y", 0)),
                    bool(getattr(m, "is_primary", False)),
                )
            )
        sig.sort()
        return tuple(sig)

    async def _monitor_watch_loop(self) -> None:
        """Background poller that surfaces server-monitor topology changes.

        The OS does not expose a portable hot-plug callback at this layer
        so the poll cadence is the time-to-detect upper bound. Two
        seconds is small enough that the GUI feels reactive when the
        admin plugs/unplugs a display but cheap enough to leave running.
        """
        from utils.screen import Screen
        from utils.screen._base import invalidate_monitors_cache

        while self._running:
            try:
                await asyncio.sleep(self.MONITOR_WATCH_INTERVAL)
                if not self._running:
                    return
                try:
                    # Always query the OS here (not the cache), since this
                    # loop is the cache's source of truth for change detection.
                    monitors = Screen.get_monitors()
                except Exception as e:
                    self._logger.debug(
                        f"Monitor enumeration failed in watch loop ({e})"
                    )
                    continue
                signature = self._monitors_signature(monitors)
                if signature == self._known_monitors_signature:
                    continue
                self._known_monitors_signature = signature
                # Topology change: invalidate the cache so the next
                # cached read picks up the new layout.
                invalidate_monitors_cache()
                self._logger.info(
                    f"Server monitor topology changed: "
                    f"{len(monitors)} monitor(s) now connected"
                )
                # Refresh the mouse layer's cached local geometry BEFORE
                # resolving: the listener/controller re-read Screen, so
                # the CLIENT_LAYOUT_UPDATED the resolution dispatches
                # (and any server_bbox re-push) sees fresh monitor bounds.
                await self.event_bus.dispatch(
                    event_type=BusEventType.LOCAL_MONITORS_UPDATED,
                    data=None,
                )
                await self._resolve_and_publish_layout("server_monitors", monitors)
                try:
                    monitor_dicts = [m.to_dict() for m in monitors]
                except Exception:
                    monitor_dicts = []
                await self._send_notification(
                    MonitorTopologyChangedEvent(monitors=monitor_dicts)
                )
            except asyncio.CancelledError:
                return
            except Exception as e:
                self._logger.error("monitor watch loop failed", error=str(e))
                # Brief pause so a persistent error doesn't busy-spin.
                await asyncio.sleep(self.MONITOR_WATCH_INTERVAL)

    async def edit_client(
        self,
        uid: str,
        new_screen_position: str,
        auto_save: bool = True,
    ) -> ClientObj:
        """Change the legacy screen position of a client."""
        client = self.config.get_client(uid=uid)
        if not client:
            raise ValueError(f"Client {uid} not found")

        if client.is_connected:
            raise RuntimeError("Cannot edit a connected client's properties")

        client.screen_position = new_screen_position
        self.clients_manager.update_client(client)

        if auto_save:
            await self.save_config()

        self._logger.info("Edited client", uid=uid, screen_position=new_screen_position)
        return client

    async def clear_clients(self, auto_save: bool = True) -> None:
        """Remove all clients from authorized list."""
        self.config.clients_manager.clear()

        if auto_save:
            await self.save_config()

        self._logger.info("Cleared all clients")

    async def enable_stream(self, stream_type: int) -> None:
        if not StreamType.is_valid(stream_type):
            raise ValueError(f"Invalid stream type: {stream_type}")

        self.config.enable_stream(stream_type)
        await self.config.save()
        self._logger.info("Enabled stream", stream_type=stream_type)

        await self._send_notification(StreamEnabledEvent(stream_type=stream_type))

    async def disable_stream(self, stream_type: int) -> None:
        if not StreamType.is_valid(stream_type):
            raise ValueError(f"Invalid stream type: {stream_type}")

        if StreamType.COMMAND == stream_type:
            self._logger.warning(
                "Command stream is always enabled and cannot be disabled"
            )
            return
        self.config.disable_stream(stream_type)
        await self.config.save()
        self._logger.info("Disabled stream", stream_type=stream_type)

        await self._send_notification(StreamDisabledEvent(stream_type=stream_type))

    def is_stream_enabled(self, stream_type: int) -> bool:
        """Check if a stream is enabled"""
        return self.config.is_stream_enabled(stream_type)

    async def enable_stream_runtime(self, stream_type: int) -> bool:
        """Enable a stream at runtime"""
        if not self._running:
            await self.enable_stream(stream_type)
            return True

        if self.is_stream_enabled(stream_type):
            self._logger.warning("Stream already enabled", stream_type=stream_type)
            return True

        await self.enable_stream(stream_type)

        try:
            if stream_type == StreamType.MOUSE:
                await self._enable_mouse_stream()
            elif stream_type == StreamType.KEYBOARD:
                await self._enable_keyboard_stream()
            elif stream_type == StreamType.CLIPBOARD:
                await self._enable_clipboard_stream()
            else:
                self._logger.error("Unknown stream type", stream_type=stream_type)
                return False

            self._logger.info("Runtime enabled stream", stream_type=stream_type)
            return True
        except Exception as e:
            import traceback

            traceback.print_exc()
            await self.disable_stream(stream_type)
            self._logger.error(
                "Failed to enable stream", stream_type=stream_type, error=str(e)
            )
            raise RuntimeError(f"Failed to enable {stream_type} stream ({e})")

    async def disable_stream_runtime(self, stream_type: int) -> bool:
        """Disable a stream at runtime"""
        if not self._running or not self.is_stream_enabled(stream_type):
            await self.disable_stream(stream_type)
            return True

        await self.disable_stream(stream_type)

        try:
            if stream_type == StreamType.MOUSE:
                await self._disable_mouse_stream()
            elif stream_type == StreamType.KEYBOARD:
                await self._disable_keyboard_stream()
            elif stream_type == StreamType.CLIPBOARD:
                await self._disable_clipboard_stream()
            else:
                self._logger.error("Unknown stream type", stream_type=stream_type)
                return False

            self._logger.info("Runtime disabled stream", stream_type=stream_type)
            return True
        except Exception as e:
            self._logger.error(
                "Failed to disable stream", stream_type=stream_type, error=str(e)
            )
            raise RuntimeError(f"Failed to disable {stream_type} stream ({e})")

    async def _request_client_approval(
        self, peer_ip: str, hostname: str, uid: str
    ) -> Optional[ClientObj]:
        """Ask the admin (via GUI) whether to accept an unknown client.

        Pending requests are keyed by device id. Blocks on a Future resolved
        by approve/deny_pending_client. Returns the added ClientObj on
        approve, None on deny / timeout.
        """
        request_id = f"{uid}-{int(asyncio.get_running_loop().time() * 1000)}"

        async with self._pending_approvals_lock:
            existing = self._pending_approvals.get(uid)
            if existing is not None and not existing.done():
                # Second handshake from the same device while the admin is
                # deciding: piggy-back on the same Future.
                self._logger.info("Reusing pending approval", uid=uid)
                fut = existing
            else:
                fut = asyncio.get_running_loop().create_future()
                self._pending_approvals[uid] = fut
                self._pending_approval_meta[uid] = {
                    "peer_ip": peer_ip,
                    "hostname": hostname,
                    "uid": uid,
                    "request_id": request_id,
                }

        if existing is None or existing.done():
            await self._send_notification(
                ClientApprovalRequestedEvent(
                    peer_ip=peer_ip,
                    hostname=hostname,
                    uid=uid,
                    request_id=request_id,
                    timeout=self._approval_request_timeout,
                )
            )

        try:
            result = await asyncio.wait_for(
                asyncio.shield(fut), timeout=self._approval_request_timeout
            )
            return result
        except asyncio.TimeoutError:
            self._logger.warning("Approval request timed out, denying", uid=uid)
            await self._resolve_pending_approval(uid, None, reason="timeout")
            return None
        finally:
            # If the waiter was cancelled mid-flight the resolver may
            # never run; unconditional pop here closes the leak path.
            async with self._pending_approvals_lock:
                self._pending_approvals.pop(uid, None)
                self._pending_approval_meta.pop(uid, None)

    async def _resolve_pending_approval(
        self,
        uid: str,
        client: Optional[ClientObj],
        screen_position: str = "",
        reason: str = "",
    ) -> bool:
        """Resolve a pending approval Future. Returns True if one existed."""
        async with self._pending_approvals_lock:
            fut = self._pending_approvals.pop(uid, None)
            meta = self._pending_approval_meta.pop(uid, None) or {}
        if fut is None or fut.done():
            return False
        fut.set_result(client)
        await self._send_notification(
            ClientApprovalResolvedEvent(
                peer_ip=meta.get("peer_ip", ""),
                uid=uid,
                approved=client is not None,
                request_id=meta.get("request_id", ""),
                screen_position=screen_position,
                reason=reason,
            )
        )
        return True

    async def approve_pending_client(
        self, uid: str, screen_position: Optional[str] = None
    ) -> bool:
        """Approve a device awaiting admin OK.

        Adds the client to the allowlist before unblocking the
        handshake. ``screen_position`` is optional legacy metadata;
        omitted clients land unplaced and the GUI opens the Layout
        Editor.
        """
        async with self._pending_approvals_lock:
            meta = self._pending_approval_meta.get(uid) or {}
            fut = self._pending_approvals.get(uid)
        if fut is None or fut.done():
            self._logger.warning("No pending approval (or already resolved)", uid=uid)
            return False

        try:
            # The record is created with the device id: it is the only key.
            client = ClientObj(
                uid=uid,
                ip_addresses=meta.get("peer_ip") or None,
                hostname=meta.get("hostname"),
                screen_position=screen_position or ScreenPosition.CENTER,
            )
            self.config.add_client(client=client)
            await self.save_config()
        except Exception as e:
            self._logger.error("Failed to add approved client", uid=uid, error=str(e))
            await self._resolve_pending_approval(uid, None, reason=f"add_failed: {e}")
            return False

        await self._resolve_pending_approval(
            uid,
            client,
            screen_position=screen_position or "",
            reason="approved",
        )
        return True

    async def deny_pending_client(self, uid: str, reason: str = "denied") -> bool:
        """Deny a device awaiting approval."""
        return await self._resolve_pending_approval(uid, None, reason=reason)

    def get_pending_approvals(self) -> list[Dict[str, str]]:
        """Snapshot of currently pending approvals (for status queries)."""
        return [
            dict(self._pending_approval_meta.get(uid, {}))
            for uid, fut in self._pending_approvals.items()
            if not fut.done()
        ]

    @staticmethod
    def _probe_bind(host: str, port: int) -> Optional[str]:
        """Synchronously probe whether ``host:port`` can be bound.

        Mirrors ``asyncio.start_server``: on POSIX the loop sets
        SO_REUSEADDR by default, so TIME_WAIT sockets from a previous
        run don't block a fresh bind. On Windows SO_REUSEADDR has
        looser semantics (would let two servers steal each other's
        port) so the probe stays strict there.

        :return: ``None`` when the bind would succeed, otherwise the reason.
            The two are worth separating: a chosen address that is no longer
            on the machine used to be reported as a port conflict, which sent
            the admin changing a port that was never the problem.
        """
        bind_host = "" if is_bind_all(host) else host
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if sys.platform != "win32":
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((bind_host, port))
            return None
        except socket.gaierror:
            # Not an address at all. Config normalisation should have caught
            # this; classifying it as a port conflict would send the admin
            # after the wrong setting.
            return "address_unavailable"
        except OSError as e:
            if e.errno == errno.EADDRNOTAVAIL:
                return "address_unavailable"
            return "port_in_use"

    async def start(self) -> bool:
        """Start the server with enabled components"""
        if self._running:
            self._logger.warning("Server already running")
            return False
        if self._is_starting.is_set():
            self._logger.warning("Server already starting")
            return False

        self._is_starting.set()
        self._start_settled.clear()
        try:
            return await self._start()
        finally:
            self._is_starting.clear()
            self._start_settled.set()

    async def _start(self) -> bool:
        self._logger.info("Starting Server...")

        # Enumerate once, up front, and thread this snapshot through both the
        # certificate SAN and the mDNS record below.
        self._iface_snapshot = await list_local_interfaces_async(include_unusable=True)
        self._advertised_addresses = self._advertise_addresses(self._iface_snapshot)

        # Refuse to start if the port is taken. Unlike the pairing port, this
        # one is published over mDNS and baked into client configs — a silent
        # fallback would confuse everything. Probe the address actually being
        # bound, otherwise the check says nothing about the socket to come.
        failure = self._probe_bind(self.config.host, self.config.port)
        if failure == "address_unavailable":
            error_msg = (
                f"The address {self.config.host} is not on this machine right "
                f"now. Pick another one in Options, or choose Auto to listen "
                f"on every interface."
            )
            self._logger.error(error_msg)
            raise ServerStartError(
                error_msg,
                reason="address_unavailable",
                port=self.config.port,
                host=self.config.host,
            )
        if failure:
            error_msg = (
                f"Port {self.config.port} is already in use. "
                f"Change the port in Options and try again."
            )
            self._logger.error(error_msg)
            raise ServerStartError(
                error_msg,
                reason="port_in_use",
                port=self.config.port,
                host=self.config.host,
            )

        try:
            self._identity.ensure()
        except OSError as e:
            error_msg = f"Cannot set up the device identity: {e}"
            self._logger.error(error_msg)
            raise ServerStartError(error_msg, reason="ssl_setup_failed") from e
        # The server uid is its device id: what clients pin and find on mDNS.
        if self.config.uid != self._identity.device_id:
            self.config.uid = self._identity.device_id
            await self.save_config()

        try:
            await self._initialize_streams()
        except Exception as e:
            self._logger.error("Failed to initialize streams", error=str(e))
            await self.stop(True)
            return False

        self.connection_handler = ConnectionHandler(
            connected_callback=self._on_client_connected,
            disconnected_callback=self._on_client_disconnected,
            reconnected_callback=self._on_client_stream_reconnected,
            host=self.config.host,
            port=self.config.port,
            heartbeat_interval=self.config.heartbeat_interval,
            allowlist=self.clients_manager,
            connections=self._connections,
            identity=self._identity,
            trust=self._trust,
            ssl_enabled=self.config.ssl_enabled,
            approval_callback=self._request_client_approval,
            rejected_callback=self._on_client_rejected,
        )

        try:
            await self._initialize_components()
        except Exception as e:
            self._logger.error("Failed to initialize components", error=str(e))
            await self.stop(True)
            return False

        if not await self.connection_handler.start():
            self._logger.error("Failed to start connection handler")
            await self.stop(True)
            return False

        # Pairing rides the data port, on its own channel. Non-fatal.
        if self.config.ssl_enabled and not await self.start_pairing_service():
            self._logger.warning("Pairing is not available")

        # One enumeration, reused for the SAN check above and the record
        # below, so the certificate and the advertisement can never disagree.
        addresses = self._advertised_addresses or self._advertise_addresses(
            self._iface_snapshot
        )
        self._advertised_addresses = addresses
        extra_props = {}
        if addresses:
            # Full candidate list for clients that know to look: a client that
            # cannot reach the A record can fall back without the admin having
            # to configure anything. Old clients ignore TXT keys they don't
            # know, which is why this is a TXT and not extra A records.
            extra_props["addresses"] = ",".join(addresses[: self.MAX_TXT_ADDRESSES])
        service_task = None
        try:
            service_task = self._bg_tasks.spawn(
                self._mdns_service.register_service(
                    host=self.config.host,
                    port=self.config.port,
                    uid=self.config.uid,
                    extra_props=extra_props,
                    interface_addresses=addresses,
                ),
                name="mdns_register_service",
            )
            await service_task
        except RuntimeError as re:
            self._logger.warning("Failed to start mDNS service", error=str(re))
            # TODO: Should we stop on fail? mDNS is not critical
        except Exception as e:
            self._logger.error("Failed to start mDNS service", error=str(e))
            if service_task is not None and not service_task.done():
                service_task.cancel()
            await self.stop(True)
            return False

        self._running = True

        # Spawn the monitor watcher AFTER ``_running`` flips True so the
        # loop's start guard sees the running state. Prime the signature
        # cache with the boot-time topology so a subsequent change is
        # what triggers the first notification.
        try:
            from utils.screen import Screen

            startup_monitors = Screen.get_monitors()
            self._known_monitors_signature = self._monitors_signature(startup_monitors)
        except Exception as e:
            self._logger.debug(
                "Could not prime monitor signature at startup", error=str(e)
            )
            self._known_monitors_signature = ()
            startup_monitors = []

        # The layout in force for the boot-time monitors. The stored intent
        # is never rewritten: placements that no longer fit are only held
        # out of routing until they fit again.
        if startup_monitors:
            try:
                await self._resolve_and_publish_layout("start", startup_monitors)
            except Exception as e:
                self._logger.warning(
                    "Failed to resolve the layout at startup", error=str(e)
                )

        try:
            self._monitor_watch_task = self._bg_tasks.spawn(
                self._monitor_watch_loop(), name="monitor_watch_loop"
            )
        except Exception as e:
            self._logger.warning("Failed to start monitor watch task", error=str(e))

        try:
            self._advertise_watch_task = self._bg_tasks.spawn(
                self._advertise_watch_loop(), name="advertise_watch_loop"
            )
        except Exception as e:
            self._logger.warning("Failed to start advertise watch task", error=str(e))

        self._logger.info(
            "Server started",
            bind=self.config.host,
            advertising=self._advertised_addresses,
            port=self.config.port,
        )
        return True

    async def _advertise_watch_loop(self) -> None:
        """Re-derive the advertised addresses periodically.

        Registration happens once at start, so without this a cable plugged
        in after the server is up is never announced and never enters the
        certificate SAN - the user would have to restart to be reachable on
        an interface that already works.
        """
        while self._running:
            try:
                await asyncio.sleep(self.ADVERTISE_REFRESH_INTERVAL)
                if not self._running:
                    return
                await self.refresh_advertisement()
            except asyncio.CancelledError:
                return
            except Exception as e:  # noqa: BLE001 - a bad tick must not kill the loop
                self._logger.warning("Advertise refresh failed", error=str(e))

    def _advertise_addresses(self, interfaces: Optional[list] = None) -> list[str]:
        """Addresses to advertise over mDNS and put in the certificate SAN.

        Derived from the bind address: the server is reachable only where it
        is bound. Pass the interface snapshot so the SAN and the mDNS record
        come from the same enumeration.
        """
        return resolve_advertise_addresses(self.config.host, interfaces)

    async def refresh_advertisement(self, force: bool = False) -> None:
        """Re-resolve the advertised addresses and re-announce them."""
        interfaces = await list_local_interfaces_async(include_unusable=True)
        addresses = self._advertise_addresses(interfaces)
        if not addresses:
            self._logger.warning("No usable address to advertise; keeping previous")
            return
        if not force and addresses == self._advertised_addresses:
            return

        self._iface_snapshot = interfaces

        extra_props = {
            "addresses": ",".join(addresses[: self.MAX_TXT_ADDRESSES]),
        }

        await self._mdns_service.unregister_service()
        await self._mdns_service.register_service(
            host=self.config.host,
            port=self.config.port,
            uid=self.config.uid,
            extra_props=extra_props,
            interface_addresses=addresses,
        )

        self._logger.info(
            "Advertisement refreshed",
            previous=self._advertised_addresses,
            current=addresses,
        )
        self._advertised_addresses = addresses

    async def stop(self, force: bool = False):
        """Stop all server components.

        A stop that arrives while ``start()`` is still running waits for it
        to finish first. Tearing down halfway would leave the start to bring
        the server up after it was reported stopped, holding the port.
        ``start()`` itself cleans up with ``force=True``, which doesn't wait.
        """
        if self._is_starting.is_set() and not force:
            self._logger.info("Server is starting, stopping once it is up")
            await self._start_settled.wait()

        if not self._running and not force:
            self._logger.warning("Server not running")
            return

        self._logger.info("Stopping Server...")

        tasks: list[asyncio.Task] = []

        # Cancel pending approval prompts so the GUI clears them and
        # the futures don't leak.
        for ip, fut in list(self._pending_approvals.items()):
            if not fut.done():
                fut.set_result(None)
            self._pending_approvals.pop(ip, None)
            self._pending_approval_meta.pop(ip, None)

        # Halt the monitor watcher first - its loop body talks to
        # ``event_bus`` and ``connection_handler`` and ``cleanup`` wipes
        # those.
        if self._monitor_watch_task is not None:
            self._monitor_watch_task.cancel()
            try:
                await self._monitor_watch_task
            except (asyncio.CancelledError, Exception):
                pass
            self._monitor_watch_task = None

        if self.connection_handler:
            await self.connection_handler.stop()

        if self._cert_sharing:
            await self._cert_sharing.stop()
            self._cert_sharing = None

        for component_name, component in list(self._components.items()):
            try:
                if hasattr(component, "stop"):
                    if asyncio.iscoroutinefunction(component.stop):
                        tasks.append(asyncio.create_task(component.stop()))
                    else:
                        tasks.append(
                            asyncio.create_task(
                                self._stop_sync_component(component_name, component)
                            )
                        )
            except Exception as e:
                self._logger.error(
                    "Error stopping component",
                    component=component_name,
                    error=str(e),
                )

        for stream_type, handler in list(self._stream_handlers.items()):
            try:
                if hasattr(handler, "stop"):
                    tasks.append(asyncio.create_task(handler.stop()))
            except Exception as e:
                self._logger.error(
                    "Error stopping stream handler",
                    stream_type=stream_type,
                    error=str(e),
                )

        tasks.append(asyncio.create_task(self._performance_monitor.stop()))
        tasks.append(asyncio.create_task(self._mdns_service.unregister_service()))

        await asyncio.sleep(self.CLEANUP_DELAY)

        if len(tasks) > 0:
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            except Exception as e:
                self._logger.error("Error during shutdown tasks", error=str(e))

        self.cleanup()
        self._running = False
        self._logger.info("Server stopped")

    # A synchronous component stop that blocks longer than this is treated as
    # stuck: we log it and carry on with the rest of the shutdown rather than
    # letting one component hold the whole service (and the daemon's command
    # socket) hostage.
    SYNC_STOP_TIMEOUT = 5.0

    async def _stop_sync_component(self, component_name: str, component):
        """Run a blocking ``component.stop()`` off the event-loop thread.

        On a daemon thread, not the default executor: a stop that never
        returns (a thread joined inside a blocking portal call) would hold an
        executor worker, and ``shutdown_default_executor`` would hang exit on it.
        """
        loop = asyncio.get_running_loop()
        done: asyncio.Future = loop.create_future()

        def _settle(exc):
            if done.done():
                return
            if exc is None:
                done.set_result(None)
            else:
                done.set_exception(exc)

        def _run():
            try:
                component.stop()
            except Exception as exc:
                error = exc
            else:
                error = None
            try:
                loop.call_soon_threadsafe(_settle, error)
            except RuntimeError:
                pass  # loop already closed: nobody is waiting

        threading.Thread(
            target=_run, name=f"stop-{component_name}", daemon=True
        ).start()
        try:
            await asyncio.wait_for(done, timeout=self.SYNC_STOP_TIMEOUT)
        except asyncio.TimeoutError:
            self._logger.warning(
                "Component did not stop in time; continuing shutdown",
                component=component_name,
                timeout=self.SYNC_STOP_TIMEOUT,
            )
        except Exception as e:
            self._logger.error(
                "Error stopping component",
                component=component_name,
                error=str(e),
            )

    def cleanup(self):
        self._logger.info("Cleaning up resources...")
        self._components.clear()
        self._stream_handlers.clear()
        # Keep the bus identity stable: long-lived components hold a
        # reference to it and a replacement would leave them dispatching
        # to a dead bus.
        self.event_bus.clear_listeners()
        self._logger.info("Resources cleaned up.")

    def is_running(self) -> bool:
        """Whether the server is running or still starting."""
        return self._running or self._is_starting.is_set()

    def abandon(self) -> None:
        """Treat a stop that timed out as done.

        A cancelled ``stop()`` leaves ``_running`` set, and the daemon then
        refuses to start the other service. Whatever is still stuck is logged
        by the stop path; it can't be waited for here.
        """
        self._running = False
        self._is_starting.clear()
        try:
            self.cleanup()
        except Exception as e:
            self._logger.warning("Cleanup after abandoned stop failed", error=str(e))

    async def _initialize_streams(self):
        # All stream handlers must exist before any starts so event
        # listening and state sync work coherently.

        self._stream_handlers[StreamType.COMMAND] = BidirectionalStreamHandler(
            stream_type=StreamType.COMMAND,
            clients=self.clients_manager,
            connections=self._connections,
            event_bus=self.event_bus,
            handler_id="ServerCommandStreamHandler",
            metrics_collector=self._metrics_collector,
            do_cleanup=False,  # Command stream lives across state changes.
        )
        if not await self._stream_handlers[StreamType.COMMAND].start():
            raise RuntimeError("Failed to start command stream handler")
        if not self.is_stream_enabled(StreamType.COMMAND):
            await self.enable_stream(StreamType.COMMAND)

        self._stream_handlers[StreamType.MOUSE] = UnidirectionalStreamHandler(
            stream_type=StreamType.MOUSE,
            clients=self.clients_manager,
            connections=self._connections,
            event_bus=self.event_bus,
            handler_id="ServerMouseStreamHandler",
            sender=True,
            metrics_collector=self._metrics_collector,
            buffer_size=10000,
        )

        self._stream_handlers[StreamType.KEYBOARD] = UnidirectionalStreamHandler(
            stream_type=StreamType.KEYBOARD,
            clients=self.clients_manager,
            connections=self._connections,
            event_bus=self.event_bus,
            handler_id="ServerKeyboardStreamHandler",
            sender=True,
            metrics_collector=self._metrics_collector,
        )

        self._stream_handlers[StreamType.CLIPBOARD] = MulticastStreamHandler(
            stream_type=StreamType.CLIPBOARD,
            clients=self.clients_manager,
            connections=self._connections,
            event_bus=self.event_bus,
            handler_id="ServerClipboardStreamHandler",
            metrics_collector=self._metrics_collector,
            # Only the latest copy matters to a client that falls behind.
            client_buffer_size=1,
        )

        for stream_type, handler in self._stream_handlers.items():
            if self.is_stream_enabled(stream_type):
                if not await handler.start():
                    raise RuntimeError(f"Failed to start stream handler: {stream_type}")

    async def _initialize_components(self):
        command_stream = self._stream_handlers[StreamType.COMMAND]

        # The command stream hears every client; only the driven one steers.
        self._components["command_handler"] = ServerCommandHandler(
            event_bus=self.event_bus,
            stream=command_stream,
            driven=lambda: command_stream.active_client_uid,
        )

        # Subscribe AFTER the CommandHandler is wired so the bus has a
        # producer for ``CLIENT_MONITORS_UPDATED``. The event bus is
        # recreated by ``cleanup()`` so this needs to run on every
        # start, not just construction.
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_MONITORS_UPDATED,
            callback=self._on_client_monitors_updated,
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_INPUT_CONSENT_CHANGED,
            callback=self._on_client_input_consent,
        )

        await self._enable_mouse_stream()
        await self._enable_keyboard_stream()
        await self._enable_clipboard_stream()

    async def _ensure_stream_active(self, stream_type: int, stream_handler) -> None:
        is_enabled = self.is_stream_enabled(stream_type)
        if is_enabled and not stream_handler.is_active():
            if not await stream_handler.start():
                raise RuntimeError(f"Failed to start stream handler for {stream_type}")

    async def _enable_mouse_stream(self):
        # Get or create stream handler
        mouse_stream = self._stream_handlers.get(StreamType.MOUSE)
        if not mouse_stream:
            mouse_stream = UnidirectionalStreamHandler(
                stream_type=StreamType.MOUSE,
                clients=self.clients_manager,
                connections=self._connections,
                event_bus=self.event_bus,
                handler_id="ServerMouseStreamHandler",
                sender=True,
                buffer_size=10000,  # Higher needed for high polling rates
            )
            self._stream_handlers[StreamType.MOUSE] = mouse_stream

        # Start stream if enabled
        await self._ensure_stream_active(StreamType.MOUSE, mouse_stream)

        is_enabled = self.is_stream_enabled(StreamType.MOUSE)
        command_stream = self._stream_handlers[StreamType.COMMAND]

        cursor_handler = self._components.get("cursor_handler")
        if not cursor_handler:
            cursor_handler = CursorHandlerWorker(
                event_bus=self.event_bus, stream=mouse_stream, debug=False
            )
            if is_enabled and not await cursor_handler.start():
                raise RuntimeError("Failed to start cursor handler")
            self._components["cursor_handler"] = cursor_handler
        elif is_enabled and not cursor_handler.is_alive():
            if not await cursor_handler.start():
                await self._disable_mouse_stream()
                raise RuntimeError("Failed to start cursor handler")

        if not self._components.get("mouse_controller"):
            self._components["mouse_controller"] = ServerMouseController(
                event_bus=self.event_bus
            )

        mouse_listener = self._components.get("mouse_listener")
        if not mouse_listener:
            mouse_listener = ServerMouseListener(
                event_bus=self.event_bus,
                stream_handler=mouse_stream,
                command_stream=command_stream,
                filtering=False,
            )
            if is_enabled and not mouse_listener.start():
                await self._disable_mouse_stream()
                raise RuntimeError("Failed to start mouse listener")
            self._components["mouse_listener"] = mouse_listener
        elif is_enabled and not mouse_listener.is_alive():
            if not mouse_listener.start():
                await self._disable_mouse_stream()
                raise RuntimeError("Failed to start mouse listener")

    async def _disable_mouse_stream(self):
        mouse_listener = self._components.get("mouse_listener")
        if mouse_listener:
            mouse_listener.stop()

        mouse_stream = self._stream_handlers.get(StreamType.MOUSE)
        if mouse_stream:
            await mouse_stream.stop()

    async def _enable_keyboard_stream(self):
        keyboard_stream = self._stream_handlers.get(StreamType.KEYBOARD)
        if not keyboard_stream:
            keyboard_stream = UnidirectionalStreamHandler(
                stream_type=StreamType.KEYBOARD,
                clients=self.clients_manager,
                connections=self._connections,
                event_bus=self.event_bus,
                handler_id="ServerKeyboardStreamHandler",
                sender=True,
            )
            self._stream_handlers[StreamType.KEYBOARD] = keyboard_stream

        await self._ensure_stream_active(StreamType.KEYBOARD, keyboard_stream)

        is_enabled = self.is_stream_enabled(StreamType.KEYBOARD)
        command_stream = self._stream_handlers[StreamType.COMMAND]

        keyboard_listener = self._components.get("keyboard_listener")
        if not keyboard_listener:
            keyboard_listener = ServerKeyboardListener(
                event_bus=self.event_bus,
                stream_handler=keyboard_stream,
                command_stream=command_stream,
            )
            # The stream tells the listener when a client gains or loses focus.
            keyboard_stream.set_framing(keyboard_listener.framing)
            if is_enabled and not keyboard_listener.start():
                raise RuntimeError("Failed to start keyboard listener")
            self._components["keyboard_listener"] = keyboard_listener
        elif is_enabled and not keyboard_listener.is_alive():
            if not keyboard_listener.start():
                await self._disable_keyboard_stream()
                raise RuntimeError("Failed to start keyboard listener")

    async def _disable_keyboard_stream(self):
        keyboard_listener = self._components.get("keyboard_listener")
        if keyboard_listener:
            keyboard_listener.stop()

        keyboard_stream = self._stream_handlers.get(StreamType.KEYBOARD)
        if keyboard_stream:
            await keyboard_stream.stop()

    async def _enable_clipboard_stream(self):
        clipboard_stream = self._stream_handlers.get(StreamType.CLIPBOARD)
        if not clipboard_stream:
            clipboard_stream = MulticastStreamHandler(
                stream_type=StreamType.CLIPBOARD,
                clients=self.clients_manager,
                connections=self._connections,
                event_bus=self.event_bus,
                handler_id="ServerClipboardStreamHandler",
            )
            self._stream_handlers[StreamType.CLIPBOARD] = clipboard_stream

        await self._ensure_stream_active(StreamType.CLIPBOARD, clipboard_stream)

        is_enabled = self.is_stream_enabled(StreamType.CLIPBOARD)
        command_stream = self._stream_handlers[StreamType.COMMAND]

        clipboard_listener = self._components.get("clipboard_listener")
        if not clipboard_listener:
            clipboard_listener = ClipboardListener(
                event_bus=self.event_bus,
                stream_handler=clipboard_stream,
                command_stream=command_stream,
            )
            if is_enabled and not await clipboard_listener.start():
                raise RuntimeError("Failed to start clipboard listener")
            self._components["clipboard_listener"] = clipboard_listener
        elif is_enabled and not clipboard_listener.is_alive():
            if not await clipboard_listener.start():
                await self._disable_clipboard_stream()
                raise RuntimeError("Failed to start clipboard listener")

        if not self._components.get("clipboard_controller"):
            clipboard_controller = ClipboardController(
                event_bus=self.event_bus,
                clipboard=self._components[
                    "clipboard_listener"
                ].get_clipboard_context(),
                stream_handler=clipboard_stream,
            )

            self._components["clipboard_controller"] = clipboard_controller

    async def _disable_clipboard_stream(self):
        clipboard_listener = self._components.get("clipboard_listener")
        if clipboard_listener:
            await clipboard_listener.stop()

        clipboard_stream = self._stream_handlers.get(StreamType.CLIPBOARD)
        if clipboard_stream:
            await clipboard_stream.stop()

    async def _resolve_and_publish_layout(
        self,
        trigger: str,
        server_monitors=None,
        force_uids: Collection[str] = (),
    ) -> "LayoutResolution":
        """Recompute the layout in force and push the bindings of every client it changed.

        Never takes a per-client lock: callers may hold theirs, and this lock
        is always taken last.
        """
        from utils.screen import ClientLayoutInput, resolve_layout

        async with self._layout_lock:
            if server_monitors is None:
                server_monitors = self._server_monitors()
            prev = self._layout_resolution
            clients = [c for c in self.config.get_clients() if c.uid]
            inputs = [
                ClientLayoutInput(
                    uid=c.uid,
                    intent=tuple(c.placements),
                    monitor_ids=c.monitor_ids,
                    previous=(
                        tuple(prev.effective[c.uid])
                        if prev and c.uid in prev.effective
                        else None
                    ),
                    previous_inactive=(
                        frozenset(prev.inactive.get(c.uid, ())) if prev else frozenset()
                    ),
                )
                for c in clients
            ]
            res = resolve_layout(server_monitors, inputs)
            self._layout_resolution = res

            # Bindings depend on the server monitors too, not only on the placements.
            signature = self._monitors_signature(server_monitors)
            monitors_changed = signature != self._layout_monitors_signature
            self._layout_monitors_signature = signature
            for c in clients:
                changed = (
                    prev is None
                    or monitors_changed
                    or prev.effective.get(c.uid) != res.effective.get(c.uid)
                )
                # The caller's own clients always get their bindings, as before.
                if c.uid in force_uids or (c.is_connected and changed):
                    await self._dispatch_layout(c, server_monitors)

            if prev is None or prev.resolution_id != res.resolution_id:
                self._log_layout(res, trigger)
                await self._send_notification(
                    LayoutStatusChangedEvent(self.get_layout_status())
                )
            return res

    def _placements_in_force(self, client: ClientObj) -> Optional[list[Placement]]:
        """None lets ClientObj fall back to the legacy position; only an empty intent may."""
        if not client.placements or self._layout_resolution is None:
            return None
        return self._layout_resolution.effective.get(client.uid, [])

    def _bindings_for(
        self, client: ClientObj, server_monitors
    ) -> tuple[list[dict], list[dict]]:
        """Edge and intra-client bindings of the layout in force."""
        placements = self._placements_in_force(client)
        edge = [
            eb.to_dict() for eb in client.get_edge_bindings(server_monitors, placements)
        ]
        return edge, client.get_intra_client_bindings(server_monitors, placements)

    async def _dispatch_layout(self, client: ClientObj, server_monitors) -> None:
        """The only place that sends CLIENT_LAYOUT_UPDATED."""
        edge, intra = self._bindings_for(client, server_monitors)
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_LAYOUT_UPDATED,
            data=ClientLayoutUpdatedEvent(
                client_uid=client.uid,
                edge_bindings=edge,
                intra_client_bindings=intra,
                client_monitors=[m.to_dict() for m in client.monitors],
            ),
        )

    def _log_layout(self, res: "LayoutResolution", trigger: str) -> None:
        from utils.screen import IssueState, describe_issue

        for i in res.issues:
            log = (
                self._logger.warning
                if i.state is IssueState.ERROR
                else self._logger.info
            )
            log(
                "Layout issue",
                trigger=trigger,
                state=str(i.state),
                kind=str(i.kind),
                client=i.client_uid,
                monitor=i.client_monitor_id,
                delta=i.delta,
                detail=describe_issue(
                    i.kind, i.client_monitor_id, i.other, self._client_names()
                ),
            )
        if not res.issues:
            self._logger.info("Layout clean", trigger=trigger)

    async def ack_layout_update(self, resolution_id: str) -> None:
        """The admin saw the automatic changes of ``resolution_id``."""
        res = self._layout_resolution
        # A stale id means newer changes arrived: they still need to be seen.
        if res is None or res.resolution_id != resolution_id:
            return
        if self._layout_acked_id == resolution_id:
            return
        self._layout_acked_id = resolution_id
        await self._send_notification(
            LayoutStatusChangedEvent(self.get_layout_status())
        )

    def get_layout_status(self) -> dict:
        """Issues of the layout in force: the payload of STATUS and of the notification."""
        from utils.screen import LayoutResolution

        return (self._layout_resolution or LayoutResolution()).status(
            self._layout_acked_id, self._client_names()
        )

    def _client_names(self) -> dict[str, str]:
        """Device id to client name, for issue messages; unnamed clients keep their id."""
        return {
            c.uid: c.host_name
            for c in self.config.get_clients()
            if c.uid and c.host_name
        }

    def _layout_obstacles(
        self, exclude_uid: str, overrides: Optional[dict] = None
    ) -> list:
        """What a client may not cover: the others' layout in force and their intent, ghosts excluded.

        ``overrides`` holds the new active placements of the clients saved together:
        they replace those clients' layout in force and intent.
        """
        from utils.screen import LayoutResolution, Obstacle

        res = self._layout_resolution or LayoutResolution()
        out = []
        for other in self.config.get_clients():
            if other.uid == exclude_uid:
                continue
            if other.uid in (overrides or {}):
                out += [Obstacle(other.uid, p) for p in overrides[other.uid]]
                continue
            inactive = res.inactive.get(other.uid, set())
            in_force = res.effective.get(other.uid, [])
            mine = [p for p in other.placements if p.client_monitor_id not in inactive]
            out += [Obstacle(other.uid, p) for p in dict.fromkeys([*in_force, *mine])]
        return out

    def _server_monitors(self, fresh: bool = False) -> list:
        """Server monitors from the cache, or empty when they cannot be read."""
        from utils.screen import Screen
        from utils.screen._base import invalidate_monitors_cache

        try:
            if fresh:
                invalidate_monitors_cache()
            return Screen.get_monitors_cached()
        except Exception:
            return []

    def _fit_placements_to_monitors(self, client: ClientObj, server_monitors) -> bool:
        """Give each placement its client monitor's current size.

        A placement is sized from the monitor when the admin places it, so a
        later resolution or scale change on the client has to reach it here;
        the editor draws the stored size. The workspace position stays.
        """
        from utils.screen import fit_placements

        fitted = fit_placements(client.placements, client.monitors, server_monitors)
        changed = fitted != client.placements
        if changed:
            client.placements = fitted
            self._logger.info(
                "Placements resized to the client's monitors",
                client=client.get_net_id(),
            )
        return changed

    async def _on_client_connected(self, client: ClientObj, streams: list[int]):
        # It may have been paired the other way round, as our server.
        self._trust.grant(client.uid, ROLE_CLIENT)
        # Same binding list drives forward routing (server listener) and
        # reverse routing (pushed via the CLIENT_TOPOLOGY command).
        # Force a fresh monitor read: the watch loop only invalidates the
        # cache at its polling cadence, so a client connecting within that
        # window could otherwise get bindings computed against a stale
        # server topology. Refreshing here also repopulates the shared
        # cache for subsequent hot reads.
        server_monitors = self._server_monitors(fresh=True)
        # The handshake replaced the monitor list; sizes may have changed
        # while the client was away. save_config below persists the fit.
        async with self._lock_for(client.uid):
            if self._fit_placements_to_monitors(client, server_monitors):
                try:
                    self.clients_manager.update_client(client)
                except Exception as e:
                    self._logger.warning(
                        "Failed to update resized placements", error=str(e)
                    )
            await self._resolve_and_publish_layout("client_connected", server_monitors)
        edge_bindings, intra_client_bindings = self._bindings_for(
            client, server_monitors
        )

        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_CONNECTED,
            data=ClientConnectedEvent(
                client_uid=client.uid,
                streams=streams,
                edge_bindings=edge_bindings,
                intra_client_bindings=intra_client_bindings,
                client_monitors=[m.to_dict() for m in client.monitors],
                cursor_feedback=client.cursor_feedback,
            ),
        )
        await self.save_config()
        self._logger.info(f"Client {client.get_net_id()} connected")

        await self._send_notification(
            ClientConnectedNotification(
                client=client.to_dict(),
            )
        )

    async def _on_client_disconnected(self, client: ClientObj, streams: list[int]):
        # Hand cursor focus back to the server BEFORE announcing the
        # disconnect: if this client was active, the listener would
        # otherwise keep routing input toward a peer that's gone.
        await self.event_bus.dispatch(
            event_type=BusEventType.ACTIVE_SCREEN_CHANGED,
            data=ActiveScreenChangedEvent(active_screen=None),
        )
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_DISCONNECTED,
            data=ClientDisconnectedEvent(client_uid=client.uid, streams=streams),
        )
        await self.save_config()
        self._logger.info(f"Client {client.get_net_id()} disconnected")

        await self._send_notification(
            ClientDisconnectedNotification(
                client=client.to_dict(),
            )
        )

    async def _on_client_stream_reconnected(
        self, client: ClientObj, streams: list[int]
    ):
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_STREAM_RECONNECTED,
            data=ClientStreamReconnectedEvent(client_uid=client.uid, streams=streams),
        )

    async def _on_client_input_consent(
        self, data: Optional[ClientInputConsentEvent]
    ) -> None:
        """Show the admin, at the server, why a client isn't taking input yet."""
        if data is None or not data.client_uid:
            return
        client = self.config.get_client(uid=data.client_uid)
        if client is None:
            return
        self._logger.info(
            "Client input consent",
            client=client.get_net_id(),
            state=data.state,
            reason=data.reason,
        )
        await self._send_notification(
            InputConsentEvent(
                state=data.state,
                reason=data.reason,
                client_uid=client.uid,
                client_name=client.get_net_id(),
                source="server",
            )
        )

    async def _on_client_monitors_updated(
        self, data: Optional[ClientMonitorsUpdatedEvent]
    ):
        """React to a connected client reporting a new monitor list.

        Steps:
          1. Look up the ClientObj by UID; ignore if unknown.
          2. Parse the wire monitor dicts into MonitorInfo (drop malformed).
          3. Detect whether anything actually changed - reconnects send
             the same list, no need to recompute then.
          4. Fit the placements to the new monitor sizes. Nothing is
             dropped: a placement whose monitor went away is held out
             of routing by the resolver until the monitor comes back.
          5. Resolve the layout in force and refresh the cached edge /
             intra bindings on the listener via ``CLIENT_LAYOUT_UPDATED``
             so the next crossing uses the new topology without a reconnect.
          6. Notify the GUI so the layout editor refreshes.
        """
        if data is None or not data.client_uid:
            return

        async with self._lock_for(data.client_uid):
            # Re-fetch under the lock so a concurrent remove_client / save
            # path can't hand us a stale reference.
            client = self.config.get_client(uid=data.client_uid)
            if client is None:
                self._logger.debug(
                    f"Ignoring monitor update for unknown client uid={data.client_uid}"
                )
                return
            await self._apply_client_monitors_update(client, data)

    async def _apply_client_monitors_update(
        self, client: ClientObj, data: ClientMonitorsUpdatedEvent
    ) -> None:
        from model.monitor import MonitorInfo

        new_monitors: list[MonitorInfo] = []
        for m in data.monitors or []:
            if not isinstance(m, dict):
                continue
            try:
                new_monitors.append(MonitorInfo.from_dict(m))
            except (KeyError, TypeError, ValueError) as exc:
                self._logger.debug(
                    f"Dropping malformed monitor in update from "
                    f"{client.get_net_id()}: {exc}"
                )

        prev_signature = self._monitors_signature(client.monitors or [])
        new_signature = self._monitors_signature(new_monitors)
        if prev_signature == new_signature:
            return

        self._logger.info(
            f"Client {client.get_net_id()} monitor topology changed: "
            f"{len(new_monitors)} monitor(s) now connected"
        )

        client.monitors = new_monitors

        server_monitors = self._server_monitors()
        self._fit_placements_to_monitors(client, server_monitors)

        try:
            self.clients_manager.update_client(client)
        except Exception as e:
            self._logger.warning(
                f"Failed to update client {client.get_net_id()} after "
                f"monitor change ({e})"
            )

        try:
            await self.save_config()
        except Exception as e:
            self._logger.warning(
                f"Failed to persist client {client.get_net_id()} monitor update ({e})"
            )

        # Refresh the listener's edge-binding cache so the next
        # crossing routes against the new monitor topology.
        try:
            await self._resolve_and_publish_layout(
                "client_monitors", server_monitors, force_uids=[client.uid]
            )
        except Exception as e:
            self._logger.warning(
                f"Failed to refresh bindings for {client.get_net_id()} "
                f"after monitor change ({e})"
            )

        try:
            monitor_dicts = [m.to_dict() for m in new_monitors]
        except Exception:
            monitor_dicts = []
        # Reuse the server-side monitor-topology notification: the
        # ``source`` and ``client_uid`` fields disambiguate at the GUI.
        await self._send_notification(
            MonitorTopologyChangedEvent(
                monitors=monitor_dicts,
                source_kind="client",
                client_uid=client.uid,
                client_net_id=client.get_net_id() or "",
            )
        )

    def get_event_bus(self) -> AsyncEventBus:
        return self.event_bus

    def get_stream_handler(self, stream_type: int) -> Optional[object]:
        return self._stream_handlers.get(stream_type)

    def get_component(self, component_name: str) -> Optional[object]:
        return self._components.get(component_name)

    def get_enabled_streams(self, parse: bool = False) -> list[int] | dict[int, bool]:
        if parse:
            return [k for k, v in self.config.streams_enabled.items() if v]
        return self.config.streams_enabled

    def get_active_streams(self) -> list[int]:
        return list(self._stream_handlers.keys())

    async def start_metrics_collection(self):
        await self._performance_monitor.start()

    async def stop_metrics_collection(self):
        await self._performance_monitor.stop()
