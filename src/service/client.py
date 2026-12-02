"""
Unified Client API
Provides a clean interface to configure and manage client components.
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

import asyncio
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional, Dict, Callable, Awaitable, Tuple

from config import ApplicationConfig, ClientConfig
from model.client import ClientObj, ClientsManager
from event.bus import AsyncEventBus
from event.notification import (
    NotificationEvent,
    CertificateStaleEvent,
    ConnectingEvent,
    ConnectedEvent,
    DisconnectedEvent,
    OtpNeededEvent,
    ServerListFoundEvent,
    WarningEvent,
    ServerChoiceMadeEvent,
    ConfigSavedEvent,
    StreamEnabledEvent,
    StreamDisabledEvent,
    ServerChoiceNeededEvent,
    ServiceErrorEvent,
    InputConsentEvent,
)
from event import (
    BusEventType,
    ClientInputConsentCommandEvent,
    ClientInputConsentEvent,
    ClientMonitorsUpdateCommandEvent,
    ClientStreamReconnectedEvent,
)
from network.connection.client import ConnectionHandler
from network.stream.handler.client import (
    UnidirectionalStreamHandler,
    BidirectionalStreamHandler,
)
from network.stream import StreamType
from network.stream.handler import StreamHandler
from command import CommandHandler
from input.mouse import ClientMouseController
from input.keyboard import ClientKeyboardController
from input.clipboard import ClipboardListener, ClipboardController
from service import ServiceDiscovery, Service
from utils.crypto.identity import DeviceIdentity
from utils.crypto.tls import read_peer_device_id
from utils.crypto.trust import ROLE_SERVER, TrustStore
from utils.crypto.sharing import (
    CertificateReceiver,
    OTP_LENGTH,
    CertificateReceiveError,
    CertificateSharingError,
)
from utils import BackgroundTasks
from utils.metrics import MetricsCollector, PerformanceMonitor
from utils.screen import Screen
from utils.screen._base import invalidate_monitors_cache
from utils.logging import get_logger


class ClientAbortedError(Exception):
    """Raised when a client operation is aborted before completion."""

    pass


class Client:
    """Client-side service: OTP pairing, TLS connection, auto-reconnect, input injection.

    The daemon owns at most one ``Client`` instance and drives it through the
    GUI commands (start/stop, stream enable/disable, OTP entry). See the
    project README for the user-facing flow.
    """

    CLEANUP_DELAY = 0.5  # seconds to wait during cleanup

    def __init__(
        self,
        app_config: Optional[ApplicationConfig] = None,
        client_config: Optional[ClientConfig] = None,
        auto_load_config: bool = True,
    ):
        """Build a Client; ``auto_load_config`` syncs from disk when True."""
        # Initialize configurations
        self.app_config = app_config or ApplicationConfig()
        self.config = client_config or ClientConfig(self.app_config)

        # Try to load existing configuration if requested
        if auto_load_config:
            self.config.sync_load()

        # Set logging level
        self._logger = get_logger(self.__class__.__name__, level=self.config.log_level)

        self._identity = DeviceIdentity(self.app_config.get_certificate_path())
        self._trust = TrustStore(self.app_config.get_certificate_path())
        # The client uid is its device id: the server checks it against TLS.
        try:
            self._identity.ensure()
            self.config.set_uid(self._identity.device_id)
        except OSError as e:
            self._logger.error("Cannot set up the device identity", error=str(e))

        # Initialize core components
        self.clients_manager = ClientsManager(client_mode=True)
        self.event_bus = AsyncEventBus()

        # Add main client to clients manager
        self.main_client = ClientObj(
            uid=self.config.get_uid(),
            ip_addresses="0.0.0.0",  # Dummy, we don't need it
            hostname=self.config.get_hostname(),
            screen_resolution=Screen.get_size_str(),
        )
        self.clients_manager.add_client(self.main_client)

        # Stream handlers registry
        self._stream_handlers: Dict[int, StreamHandler] = {}

        # Components registry
        self._components = {}
        self._running = False
        self._connected = False
        # Last RemoteDesktop consent state heard from the input layer.
        self._input_consent: Optional[str] = None

        # Monitor-change watcher: polls the OS monitor list and pushes
        # the new layout to the server over the command stream when it
        # changes. Stays None until ``start()`` spawns it.
        self._monitor_watch_task: Optional[asyncio.Task] = None
        self._known_monitors_signature: Optional[tuple] = None
        self.MONITOR_WATCH_INTERVAL = 2.0

        # Metrics
        self._metrics_collector = MetricsCollector()
        self._performance_monitor = PerformanceMonitor(self._metrics_collector)

        # mDNS Service Discovery

        self._found_services: list[Service] = []
        # Snapshot of (uid, address, port) tuples last surfaced to the GUI.
        # The periodic re-discovery loop compares against this both to avoid
        # spamming notifications when nothing changed AND to detect when a
        # known UID's address shifts so the
        # persisted server config can be updated in place.
        self._last_discovery_snapshot: set[
            tuple[Optional[str], tuple[str, ...], Optional[int]]
        ] = set()

        # In-flight retargeting of the saved server. The discovery loop ticks
        # every 5s while disconnected and reconciliation may probe for up to
        # RECONCILE_BUDGET, so a guard is needed or probes would stack.
        self._reconcile_task: Optional[asyncio.Task] = None
        # Where the client connects and which device it expects there. Runtime
        # only: the server address in the settings belongs to the user.
        self._target: Optional[Tuple[str, int]] = None
        self._target_id: Optional[str] = None

        # Strong refs for fire-and-forget tasks (config saves, notifications,
        # stale-cert teardown).
        self._bg_tasks = BackgroundTasks()

        # Connection handler
        self.connection_handler: Optional[ConnectionHandler] = None

        # Notification callback (set by daemon or external controller)
        self._notification_callback: Optional[
            Callable[[NotificationEvent], Awaitable[None]]
        ] = None

        # -- Inner state --
        self._state_lock = asyncio.Lock()
        self._handler_lock = asyncio.Lock()
        self._is_starting = asyncio.Event()
        # If ssl is enabled but no cert, we will wait for it in connection, so we need to set the otp future
        self._otp_needed: asyncio.Future[bool] = asyncio.Future()
        self._otp_received: asyncio.Future[str] = asyncio.Future()
        # Set while pairing again with a server that no longer pins us: our
        # own pin of it says nothing about that.
        self._force_pairing = False
        self._repair_task: Optional[asyncio.Task] = None

        self._need_server_choice: asyncio.Future[bool] = asyncio.Future()
        self._server: asyncio.Future[Service] = (
            asyncio.Future()
        )  # We will set the result when user choose a server

    @asynccontextmanager
    async def _guarded_handler(self, check: bool = True):
        """Context manager that acquires handler_lock and checks for abort."""
        async with self._handler_lock:
            if check and not self._is_starting.is_set():
                self._logger.warning("Client start aborted")
                raise ClientAbortedError()
            yield

    # ==================== Notification Callback Management ====================

    def set_notification_callback(
        self, callback: Optional[Callable[[NotificationEvent], Awaitable[None]]]
    ) -> None:
        """
        Set callback for sending notifications about state changes.

        Args:
            callback: Async callback function that receives NotificationEvent
        """
        self._notification_callback = callback

    async def _send_notification(self, event: NotificationEvent) -> None:
        """
        Send notification to registered callback.

        Args:
            event: NotificationEvent to send
        """
        if self._notification_callback:
            try:
                await self._notification_callback(event)
            except Exception as e:
                self._logger.error("Error sending notification", error=str(e))

    # ==================== Configuration Management ====================

    async def save_config(self) -> bool:
        """
        Save current configuration to file.

        Returns:
            True if saved successfully, False otherwise
        """
        try:
            await self.config.save()
            self._logger.info("Configuration saved successfully")
            await self._send_notification(ConfigSavedEvent(config_type="client"))
            return True
        except Exception as e:
            self._logger.error("Error saving configuration", error=str(e))
            return False

    async def load_config(self) -> bool:
        """
        Load configuration from file.

        Returns:
            True if loaded successfully, False otherwise
        """
        try:
            if await self.config.load():
                self._logger.set_level(self.config.log_level)
                self._logger.info("Configuration loaded successfully")
                return True
            else:
                self._logger.warning("Configuration file not found")
                return False
        except Exception as e:
            self._logger.error("Error loading configuration", error=str(e))
            return False

    # ==================== Certificate Management ====================

    def enable_ssl(self) -> bool:
        """Enable SSL. Returns False while the server is not paired yet."""
        self.config.enable_ssl()
        if self.has_certificate():
            self._logger.info("SSL connection enabled")
            return True
        self._logger.warning("SSL enabled but the server is not paired yet")
        return False

    def disable_ssl(self) -> None:
        """Disable SSL connection"""
        self.config.disable_ssl()
        self._logger.info("SSL connection disabled")

    def has_certificate(self) -> bool:
        """True when the configured server is paired."""
        return self._trust.contains(self._server_id())

    async def otp_needed(self) -> bool:
        """
        Check if OTP is needed for certificate receiving process.

        Returns:
            True if OTP is needed, False otherwise
        """
        async with self._state_lock:
            if (
                self._otp_needed is None
                or not self._otp_needed.done()
                or self._otp_needed.cancelled()
            ):
                return False
            return await self._otp_needed

    def _pairing_port(self, explicit: Optional[int] = None) -> int:
        """Pairing runs on the server data port, on its own channel."""
        if explicit:
            return explicit
        return self._target[1] if self._target else self.config.get_server_port()

    async def request_pairing(
        self,
        server_host: Optional[str] = None,
        server_port: Optional[int] = None,
        timeout: int = 5,
    ) -> tuple[bool, int, Optional[str]]:
        """
        Ask the server to auto-generate an OTP for this client.

        The server displays the OTP on its admin GUI; the user then reads it
        and enters it on this client via :meth:`set_otp`. The OTP itself never
        travels over the network - this method only triggers generation and
        notification.

        Args:
            server_host: Server host to contact (default: configured server).
            server_port: Server data port (default: the chosen server).
            timeout: Connection/IO timeout in seconds.

        Returns:
            Tuple of (success, otp_validity_seconds, error_code). On a
            successful request, the GUI on this side can show
            ``otp_validity_seconds`` as a hint of how long the user has to
            type the OTP before it expires.
        """
        if server_host is None:
            server_host = self._target[0] if self._target else ""

        if not server_host:
            self._logger.warning("Cannot request pairing without a server host")
            return False, 0, "NO_SERVER_HOST"

        port = self._pairing_port(server_port)
        receiver = CertificateReceiver(
            server_host=server_host, server_port=port, timeout=timeout
        )
        return await receiver.request_pairing(hostname=self.config.get_hostname())

    async def set_otp(self, otp: str) -> bool:
        """
        Set the OTP for certificate receiving process.

        Args:
            otp: One-time password provided by server

        Returns:
            True if OTP is valid and set, False otherwise
        """

        if not otp or len(otp) != OTP_LENGTH or not otp.isdigit():
            self._logger.error("Invalid OTP format", expected_length=OTP_LENGTH)
            return False

        # Serialize with ``_futures_cleanup`` so a concurrent cancel-and-reset
        # cannot move the future from "not done" to "cancelled" between the
        # check and ``set_result``.
        async with self._state_lock:
            if self._otp_received.done():
                self._logger.warning("OTP has already been set")
                return False
            self._otp_received.set_result(otp)
        # Yield outside the lock so other coroutines can pick up the result.
        await asyncio.sleep(0)
        self._logger.info("OTP set successfully")
        return True

    async def receive_certificate(
        self,
        otp: str,
        server_host: Optional[str] = None,
        server_port: Optional[int] = None,
        timeout: int = 30,
    ) -> bool:
        """
        Pair with the server using the OTP shown on its screen.

        Args:
            otp: One-time password provided by server
            server_host: Server host for pairing (default: same as connection host)
            server_port: Server data port (default: the chosen server)
            timeout: Connection timeout in seconds (default: 30)

        Returns:
            True if the server is paired. Raises CertificateSharingError when
            the pairing is refused.

        Example:
        ::
            # Get OTP from server (out-of-band, e.g., displayed on server screen)
            otp = input("Enter OTP from server: ")
            success = await client.receive_certificate(otp)
            if success:
                print("Certificate received successfully!")
        """
        if not otp or len(otp) != OTP_LENGTH or not otp.isdigit():
            self._logger.error("Invalid OTP format", expected_length=OTP_LENGTH)
            return False

        # Use connection host if not specified
        if server_host is None:
            server_host = self._target[0] if self._target else ""

        port = self._pairing_port(server_port)
        self._logger.info("Pairing with server", host=server_host, port=port)

        receiver = CertificateReceiver(
            server_host=server_host, server_port=port, timeout=timeout
        )
        server_id, error = await receiver.pair_with_server(
            self._identity,
            self._trust,
            otp,
            hostname=self.config.get_hostname(),
            server_name=self._service_name(server_host) or server_host,
        )
        if server_id is None:
            raise CertificateSharingError(f"Pairing failed: {error}")
        self._target_id = server_id
        self.config.enable_ssl()
        return True

    def get_certificate_path(self) -> Optional[Path | str]:
        """Path of the pinned server certificate, or None when not paired."""
        return self._trust.cert_path(self._server_id())

    def get_security_info(self) -> Dict[str, object]:
        """What the GUI shows in the Security section."""
        server_id = self._server_id()
        peer = self._trust.get(server_id) if server_id else None
        return {
            **self._identity.describe(),
            "ssl_enabled": self.config.ssl_enabled,
            "mutual_tls_available": bool(self.config.ssl_enabled and peer),
            "paired_servers": self._trust.count(ROLE_SERVER),
            "server": {"device_id": server_id, "name": peer.hostname} if peer else None,
        }

    def get_paired_servers(self) -> list[Dict[str, object]]:
        """Paired servers for the GUI, most recently used first."""
        servers = []
        for device_id in self._trust.device_ids():
            info = self._trust.get(device_id)
            if info is None or info.role != ROLE_SERVER:
                continue
            servers.append(
                {
                    "device_id": device_id,
                    "name": info.hostname,
                    "added_at": info.added_at,
                    "last_connected": info.last_connected,
                    "last_address": info.last_address,
                    "in_use": self._connected and device_id == self._target_id,
                }
            )
        return sorted(servers, key=lambda server: -server["last_connected"])

    async def unpair_server(self, device_id: str) -> bool:
        """Forget a paired server. A session with it ends."""
        info = self._trust.get(device_id)
        if info is None or info.role != ROLE_SERVER:
            return False
        self._trust.remove(device_id)
        if self.connection_handler is not None:
            self.connection_handler.invalidate_ssl_context()
        self._logger.info("Server unpaired", device_id=device_id)
        if device_id == self._target_id:
            self._target_id = None
            if self._running:
                self._bg_tasks.spawn(self.stop(), name="stop_after_unpair")
        return True

    def connection_info(self) -> Dict[str, object]:
        """Connection data sent to GUI events, without private key material."""
        info = self.config.server_info.to_dict()
        info["uid"] = self._target_id or ""
        if self._target:
            info["host"], info["port"] = self._target
        return {**info, "security_info": self.get_security_info()}

    # ==================== Stream Management ====================

    async def enable_stream(self, stream_type: int) -> None:
        """
        Enable a specific stream type (applies before start or at runtime)

        Raises:
            ValueError: If the stream type is invalid
        """
        if not StreamType.is_valid(stream_type):
            raise ValueError(f"Invalid stream type: {stream_type}")

        self.config.enable_stream(stream_type)
        await self.config.save()
        self._logger.info("Enabled stream", stream_type=stream_type)

        await self._send_notification(StreamEnabledEvent(stream_type=stream_type))

    async def disable_stream(self, stream_type: int) -> None:
        """
        Disable a specific stream type (applies before start or at runtime)
        Raises:
            ValueError: If the stream type is invalid
        """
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
        if not self._running or not self._connected:
            await self.enable_stream(stream_type)
            return True

        if self._running and self._connected:
            self._logger.error(
                "Cannot disable streams at runtime while connected to server"
            )
            return False

        # Se già abilitato, non fare nulla
        if self.is_stream_enabled(stream_type):
            self._logger.warning("Stream already enabled", stream_type=stream_type)
            return True

        # Abilita nella configurazione
        await self.enable_stream(stream_type)

        # Inizializza e avvia i componenti per questo stream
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
            await self.disable_stream(stream_type)
            self._logger.error(
                "Failed to enable stream", stream_type=stream_type, error=str(e)
            )
            raise RuntimeError(f"Failed to enable {stream_type} stream({e})")

    async def disable_stream_runtime(self, stream_type: int) -> bool:
        """Disable a stream at runtime"""
        # If client is connected and running, we don't provide runtime enabling
        if self._running and self._connected:
            self._logger.error(
                "Cannot disable streams at runtime while connected to server"
            )
            return False

        if not self._running or not self.is_stream_enabled(stream_type):
            await self.disable_stream(stream_type)
            return True

        # Disabilita nella configurazione
        await self.disable_stream(stream_type)

        # Ferma e rimuovi i componenti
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
            raise RuntimeError(f"Failed to disable {stream_type} stream({e})")

    async def server_choice_needed(self) -> bool:
        """
        Check if we have to choose a server from discovered services.

        Returns:
            True if server choice is needed, False otherwise
        """
        async with self._state_lock:
            if (
                self._need_server_choice is None
                or not self._need_server_choice.done()
                or self._need_server_choice.cancelled()
            ):
                return False
            return await self._need_server_choice

    def get_found_servers(self) -> list[Service]:
        """
        Get the list of discovered servers.

        Returns:
            List of discovered services
        """
        return self._found_services

    async def choose_server(self, uid: str) -> bool:
        """Connect to a discovered server, for this session only.

        The address is picked by probing the advertised candidates: a
        multi-homed server announces every link it has, and only some of them
        are reachable from here. The settings are not written.
        """
        service = next((s for s in self._found_services if s.uid == uid), None)
        if service is None:
            self._logger.error("Server not found among discovered services", uid=uid)
            return False

        chosen = await self._pick_reachable(list(service.addresses), service.port)
        if chosen is None:
            # A server still booting is the common case: the retry loop will
            # keep trying the preferred address.
            chosen = service.address
            self._logger.warning(
                "No advertised address answered; using the preferred one",
                uid=uid,
                candidates=list(service.addresses),
            )
        self._set_target(chosen, service.port, uid)

        if not self._server.done():
            self._server.set_result(service)
        self._bg_tasks.spawn(
            self._send_notification(
                ServerChoiceMadeEvent(
                    server_host=chosen,
                    server_port=service.port or 0,
                    hostname=service.hostname,
                    uid=service.uid,
                )
            ),
            name="notify_server_choice",
        )
        return True

    def _server_id(self) -> str:
        """Device id of the server in use, else of the last one used."""
        if self._target_id:
            return self._target_id
        servers = [
            (info.last_connected, device_id)
            for device_id in self._trust.device_ids()
            if (info := self._trust.get(device_id)) and info.role == ROLE_SERVER
        ]
        return max(servers)[1] if servers else ""

    def get_target(self) -> Optional[Tuple[str, int]]:
        """Address the client connects to, or None before one is chosen."""
        return self._target

    def _set_target(self, host: str, port: int, server_id: Optional[str]) -> None:
        self._target = (host, port)
        self._target_id = server_id
        if self.connection_handler is not None:
            self.connection_handler.update_target(host, port)

    def _pinned_target(self) -> Optional[Tuple[str, int]]:
        """Address set by the user, or None in automatic mode."""
        host = self.config.get_server_host() or self.config.get_server_hostname()
        if not host:
            return None
        return host, self.config.get_server_port() or ClientConfig.DEFAULT_SERVER_PORT

    def _service_name(self, host: str) -> Optional[str]:
        """Name advertised over mDNS for a server address, if known."""
        for svc in self._found_services or []:
            if host in svc.addresses:
                return svc.hostname
        return None

    def _paired_candidates(self) -> list[tuple[str, list[str], int]]:
        """Paired servers to try: (device id, addresses, port).

        Discovered services, plus the last address of the others. The current
        server comes first, then the most recently used. The mDNS uid is not
        authenticated: it only orders the list, TLS verifies.
        """
        entries = {
            svc.uid: (svc.uid, list(svc.addresses), svc.port)
            for svc in self._found_services or []
            if svc.uid and svc.port and self._trust.contains(svc.uid)
        }
        for device_id in self._trust.device_ids():
            info = self._trust.get(device_id)
            if (
                device_id not in entries
                and info is not None
                and info.role == ROLE_SERVER
                and info.last_address
                and info.last_port
            ):
                entries[device_id] = (device_id, [info.last_address], info.last_port)

        def rank(entry: tuple[str, list[str], int]) -> tuple[bool, float]:
            info = self._trust.get(entry[0])
            return entry[0] != self._target_id, -(info.last_connected if info else 0)

        return sorted(entries.values(), key=rank)

    async def _connect_to_paired(self) -> bool:
        """Target the first paired server that answers."""
        for device_id, addresses, port in self._paired_candidates():
            chosen = await self._pick_reachable(addresses, port)
            if chosen is not None:
                self._set_target(chosen, port, device_id)
                return True
        return False

    async def _probe_identity(self, host: str, port: int) -> Optional[str]:
        """Device id of the server at ``host:port``: only decides whether to pair."""
        return await read_peer_device_id(host, port, self.PROBE_TIMEOUT * 2)

    DISCOVERY_REFRESH_INTERVAL = 60.0
    # While disconnected (initial connect or reconnect in progress) poll mDNS
    # far more aggressively so a server that (re)appears on a new IP is
    # re-resolved quickly and the connection loop retargeted. Backs off to
    # ``DISCOVERY_REFRESH_INTERVAL`` once connected to avoid steady-state spam.
    DISCOVERY_RETRY_INTERVAL = 5.0

    # Per-address reachability probe. Short: candidates are probed
    # concurrently and a dead one must not hold up the decision.
    PROBE_TIMEOUT = 1.5

    # Whole-reconciliation budget. Must stay under DISCOVERY_RETRY_INTERVAL
    # times the re-entrancy guard's effect: the guard skips a tick while one is
    # in flight, so overrunning only delays retargeting, never stacks probes.
    RECONCILE_BUDGET = 8.0

    async def discover_servers(self) -> None:
        """
        Discover available servers on the network using mDNS.

        Returns:
            List of discovered servers with their details
        """
        try:
            # changes: Recreate ServiceDiscovery instance to avoid stale cache
            self._found_services = await ServiceDiscovery().discover_services()

            # Snapshot keyed on the whole advertised address set, not just the
            # preferred one: a server that gains or loses a link has changed
            # even when entry 0 is the same.
            current_snapshot: set[
                tuple[Optional[str], tuple[str, ...], Optional[int]]
            ] = {
                (svc.uid, tuple(svc.addresses), svc.port)
                for svc in self._found_services
            }

            # Automatic mode follows the paired servers as they move. It needs
            # TCP probes, so it runs in its own task: discovery already blocks
            # about 5s and the loop re-ticks every 5s while disconnected.
            if (
                self._running
                and self._pinned_target() is None
                and (self._reconcile_task is None or self._reconcile_task.done())
            ):
                self._reconcile_task = self._bg_tasks.spawn(
                    self._retarget(), name="discovery_reconcile"
                )

            # Surface the list to the GUI when any (uid, addresses, port) tuple
            # changed - not just on UID set delta, so an IP change for the
            # same UID still propagates to the UI.
            if current_snapshot != self._last_discovery_snapshot:
                self._last_discovery_snapshot = current_snapshot
                servers_info = [service.as_dict() for service in self._found_services]
                await self._send_notification(
                    ServerListFoundEvent(servers=servers_info)
                )
        except Exception as e:
            self._logger.error("Error during server discovery", error=str(e))

    async def _retarget(self) -> None:
        """Automatic mode: keep the target on a reachable paired server.

        A working target is never touched. Otherwise the current server is
        followed to a new address, or another paired server takes over.
        """
        try:
            await asyncio.wait_for(self._retarget_inner(), self.RECONCILE_BUDGET)
        except asyncio.TimeoutError:
            self._logger.warning("Server retargeting timed out")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - never break the discovery loop
            self._logger.warning("Server retargeting failed", error=str(e))

    async def _retarget_inner(self) -> None:
        if self._target is not None:
            host, port = self._target
            for device_id, addresses, svc_port in self._paired_candidates():
                if device_id == self._target_id and host in addresses:
                    if svc_port != port:
                        self._set_target(host, svc_port, device_id)
                    return
            if self._connected or await self._probe_tcp(host, port):
                return
        previous = self._target
        if await self._connect_to_paired() and self._target != previous:
            self._logger.info(
                "Server target changed", previous=previous, current=self._target
            )

    @staticmethod
    def _monitors_signature(monitors) -> tuple:
        """Hashable fingerprint of a monitor list.

        Matches the server-side helper - any change in monitor id,
        bbox, or primary flag flips the signature so the watch loop
        sends an update.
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

    def _own_uid(self) -> str:
        return (
            (self.main_client.uid if self.main_client else "")
            or self.config.get_uid()
            or ""
        )

    async def _push_monitor_update(self, monitors) -> bool:
        """Send the current monitor list to the server over the command stream.

        Goes through the standard ``command_stream.send`` queue so the
        message rides the same path as every other client->server command
        (CROSS_SCREEN, FORCE_SCREEN_CHANGE). The COMMAND stream is no
        longer ``active_only`` on the client, so the queue drains while
        the cursor is on the server too.
        """
        command_stream = self._stream_handlers.get(StreamType.COMMAND)
        if command_stream is None:
            self._logger.warning(
                "Cannot push monitor update: command stream not initialized"
            )
            return False

        client_uid = self._own_uid()
        if not client_uid:
            self._logger.warning(
                "Cannot push monitor update: client uid not assigned yet"
            )
            return False

        screen_position = ""
        if self.main_client is not None:
            try:
                screen_position = self.main_client.get_screen_position() or ""
            except Exception:
                screen_position = ""

        try:
            payload_monitors = [m.to_dict() for m in monitors]
        except Exception:
            payload_monitors = []

        event = ClientMonitorsUpdateCommandEvent(
            source=screen_position,
            target="server",
            client_uid=client_uid,
            monitors=payload_monitors,
        )

        try:
            await command_stream.send(event)
            self._logger.info(
                f"Pushed monitor update to server: {len(payload_monitors)} monitor(s)"
            )
            return True
        except Exception as e:
            self._logger.warning(
                "Failed to enqueue client monitor update", error=str(e)
            )
            return False

    async def _monitor_watch_loop(self) -> None:
        """Background poller that surfaces client-side monitor topology changes.

        The OS doesn't expose a portable hot-plug callback at this
        layer so polling is the lower-common-denominator. The cadence
        matches the server-side watcher: small enough that the GUI
        feels reactive when a display is plugged/unplugged but cheap
        enough to leave running.
        """
        while self._running:
            try:
                await asyncio.sleep(self.MONITOR_WATCH_INTERVAL)
                if not self._running:
                    return
                if not self._connected:
                    continue
                try:
                    monitors = Screen.get_monitors()
                except Exception as e:
                    self._logger.debug(
                        f"Client monitor enumeration failed in watch loop ({e})"
                    )
                    continue
                signature = self._monitors_signature(monitors)
                if signature == self._known_monitors_signature:
                    continue
                prev_count = (
                    len(self._known_monitors_signature)
                    if self._known_monitors_signature is not None
                    else 0
                )
                self._known_monitors_signature = signature
                self._logger.info(
                    f"Client monitor topology changed "
                    f"({prev_count} -> {len(monitors)} monitor(s)); "
                    f"pushing update to server"
                )

                # Invalidate the process-wide monitor cache so the mouse
                # layer's LOCAL_MONITORS_UPDATED handler re-reads the fresh
                # layout via Screen.get_monitor_layout() - the server watch
                # loop already does this, but the client did not, leaving
                # the cache (and thus the refresh) stale on hotplug.
                invalidate_monitors_cache()

                # Update the local ClientObj cache so subsequent
                # introspection paths (and a possible reconnect) see
                # the fresh list.
                if self.main_client is not None:
                    self.main_client.monitors = list(monitors)
                    try:
                        self.main_client.screen_resolution = Screen.get_size_str()
                    except Exception:
                        pass

                # Refresh the client mouse controller's cached geometry
                # (and trigger stranded-active recovery if the currently
                # active monitor just vanished).
                await self.event_bus.dispatch(
                    event_type=BusEventType.LOCAL_MONITORS_UPDATED,
                    data=None,
                )

                await self._push_monitor_update(monitors)
            except asyncio.CancelledError:
                return
            except Exception as e:
                self._logger.error("Error in client monitor watch loop", error=str(e))
                await asyncio.sleep(self.MONITOR_WATCH_INTERVAL)

    async def _discovery_refresh_loop(self) -> None:
        """Periodically refresh the mDNS server list while the client is up.

        Handles network-interface changes without
        needing to plumb platform-specific listeners: the periodic poll picks
        up new server addresses transparently. Events are throttled by UID
        set so steady-state networks don't spam notifications.

        Cadence is adaptive: while disconnected (initial connect / reconnect in
        flight) it discovers immediately and polls every
        ``DISCOVERY_RETRY_INTERVAL`` so a (re)appearing server is re-resolved
        fast; once connected it relaxes to ``DISCOVERY_REFRESH_INTERVAL``.
        """
        try:
            # Discover-then-sleep: when the loop starts during an initial
            # connect with a stale/offline target, resolve the current address
            # right away instead of waiting a full interval.
            while self._running:
                try:
                    await self.discover_servers()
                except Exception as e:
                    self._logger.debug(
                        "Periodic discovery refresh failed", error=str(e)
                    )
                interval = (
                    self.DISCOVERY_REFRESH_INTERVAL
                    if self._connected
                    else self.DISCOVERY_RETRY_INTERVAL
                )
                try:
                    await asyncio.sleep(interval)
                except asyncio.CancelledError:
                    return
                if not self._running:
                    return
        except asyncio.CancelledError:
            return

    def _needs_pairing(self) -> bool:
        """True when TLS is on and the target server is not paired.

        An unknown target (not answering yet) needs pairing only when no
        server is paired at all.
        """
        if not self.config.ssl_enabled:
            return False
        if self._force_pairing:
            return True
        if self._target_id is None:
            return not self._trust.device_ids()
        return not self._trust.contains(self._target_id)

    async def _handle_certificate_check(self) -> None:
        """Pair with the server first when it is not paired yet."""
        try:
            if self._needs_pairing():
                self._otp_needed.set_result(True)
                self._logger.info(
                    "Waiting to receive certificate from server. Provide OTP to continue..."
                )

                # Best-effort: ask the server to auto-generate an OTP and
                # surface it on its admin GUI. Failures (legacy server,
                # rate-limit, network) are fine - the user can still get
                # an OTP by clicking "Share Certificate" on the server.
                try:
                    ok, ttl, err = await self.request_pairing()
                    if ok:
                        self._logger.info(f"Pairing request accepted; OTP valid {ttl}s")
                    else:
                        self._logger.info(
                            "Auto pairing not available "
                            f"({err or 'unknown'}); fall back to manual OTP"
                        )
                except Exception as e:
                    self._logger.warning("Pairing request failed", error=str(e))

                # Send notification that OTP is needed
                await self._send_notification(OtpNeededEvent(needed=True))

                otp = await self._otp_received
                await self.receive_certificate(otp=otp)
        except Exception as e:
            self._logger.error("Error during certificate check", error=str(e))
            raise CertificateReceiveError(e)
        finally:
            if not self._otp_needed.done():
                self._otp_needed.set_result(False)
            else:
                async with self._state_lock:
                    self._otp_needed = asyncio.Future()  # Reset for future use

    async def _probe_tcp(
        self, host: str, port: int, timeout: float = PROBE_TIMEOUT
    ) -> bool:
        """Can we open a TCP connection to ``host:port``?

        Deliberately lock-free: the discovery loop calls this while the start
        path may be parked inside ``_guarded_handler`` waiting on a server
        choice, so taking ``_handler_lock`` here would deadlock the two.

        It sends no channel preamble, so the server drops it at once.
        """
        if not host or not port:
            return False
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=timeout
            )
        except (asyncio.TimeoutError, ConnectionRefusedError, OSError):
            return False
        except asyncio.CancelledError:
            raise
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:  # noqa: BLE001 - the answer is already known
            pass
        return True

    async def _pick_reachable(
        self, addresses: list[str], port: Optional[int]
    ) -> Optional[str]:
        """First address that answers, probing them concurrently.

        Serial probing would cost ``len(addresses) * timeout`` on a host whose
        first candidates are dead - long enough to stall the connect path.
        """
        if not addresses or not port:
            return None

        async def _try(addr: str) -> Optional[str]:
            return addr if await self._probe_tcp(addr, port) else None

        results = await asyncio.gather(
            *(_try(a) for a in addresses), return_exceptions=True
        )
        # Preserve the advertised preference order rather than "whoever
        # answered first", so the choice is deterministic.
        for addr, result in zip(addresses, results):
            if result == addr:
                return addr
        return None

    async def _handle_server_availability(self) -> bool:
        """Choose the server to connect to.

        Fixed mode: the address set by the user, nothing else. Automatic mode:
        a reachable paired server first, otherwise one to pair with.
        """
        try:
            pinned = self._pinned_target()
            if pinned is None:
                return await self._choose_automatically()
            self._set_target(*pinned, None)
            if self.config.ssl_enabled:
                self._target_id = await self._probe_identity(*pinned)
            if self.config.do_auto_reconnect() or await self._probe_tcp(*pinned):
                return True
            self._logger.warning("Server not reachable", host=pinned[0])
            return False
        except ClientAbortedError:
            raise
        except Exception as e:
            self._logger.error("Error during server availability check", error=str(e))
            return False
        finally:
            if not self._need_server_choice.done():
                self._need_server_choice.set_result(False)
            else:
                async with self._state_lock:
                    self._need_server_choice = asyncio.Future()  # Reset for future use

    async def _choose_automatically(self) -> bool:
        """Automatic mode: a paired server, else one to pair with, else wait."""
        while True:
            if not self._is_starting.is_set():
                raise ClientAbortedError()
            if not self._found_services:
                await self.discover_servers()
            if await self._connect_to_paired():
                return True

            unpaired = [
                svc
                for svc in self._found_services
                if svc.uid and not self._trust.contains(svc.uid)
            ]
            if len(unpaired) == 1:
                async with self._guarded_handler():
                    await self.choose_server(unpaired[0].uid)
                    self._need_server_choice.set_result(False)
                return True
            if len(unpaired) > 1:
                async with self._guarded_handler():
                    servers = [svc.as_dict() for svc in unpaired]
                    self._logger.info(
                        "Multiple servers found, choose one", servers=servers
                    )
                    self._need_server_choice.set_result(True)
                    await self._send_notification(
                        ServerChoiceNeededEvent(servers=servers)
                    )
                await self._server
                return True

            if not self.config.do_auto_reconnect():
                self._logger.warning("No servers found on the network")
                return False
            # Started before the server is up: keep looking.
            self._logger.info("Waiting for a server")
            await asyncio.sleep(self.DISCOVERY_RETRY_INTERVAL)
            await self.discover_servers()

    async def start(self) -> bool:
        """Start the client and connect to server"""
        try:
            if self._running:
                self._logger.warning("Client already running")
                return False

            self._logger.info("Starting Client...")
            self._is_starting.set()

            try:
                # Initial server availability check
                if not await self._handle_server_availability():
                    return False

                async with self._guarded_handler():
                    # The check above deliberately lets an unreachable but
                    # configured server through, so the ConnectionHandler's
                    # backoff loop can pick it up once it comes online. That
                    # only works for a client that is already paired: pairing
                    # is a live exchange with the server, and the handler
                    # cannot even be built without a CA. Aiming it at a dead
                    # server would just strand the GUI on an OTP prompt that
                    # nobody can answer, so fail the start with the reason.
                    if self._needs_pairing() and not await self._probe_tcp(
                        *self._target
                    ):
                        # Explicit: the retry-loop line logged just above
                        # promised a hand-off that does not apply here.
                        self._logger.error(
                            "Pairing required but the server is unreachable; "
                            "aborting start"
                        )
                        raise CertificateReceiveError(
                            "Cannot pair with the server: it is not reachable. "
                            "Start the server, then try connecting again."
                        )

                async with self._guarded_handler():
                    # Initialize stream handlers (but don't start them yet)
                    try:
                        await self._initialize_streams()
                    except Exception as e:
                        self._logger.error("Failed to initialize streams", error=str(e))
                        return False

                    # Get enabled streams
                    enabled_streams = self._get_enabled_stream_types()

                async with self._guarded_handler():
                    if self.config.ssl_enabled:
                        self._identity.ensure()
                    await self._handle_certificate_check()

                async with self._guarded_handler():
                    # Initialize connection handler
                    self.connection_handler = ConnectionHandler(
                        connected_callback=self._on_connected,
                        disconnected_callback=self._on_disconnected,
                        reconnected_callback=self._on_streams_reconnected,
                        connecting_callback=self._on_connecting,
                        stale_cert_callback=self._on_stale_certificate,
                        rejected_callback=self._on_rejected_by_server,
                        unpaired_callback=self._on_unpaired_by_server,
                        server_changed_callback=self._on_server_changed,
                        host=self._target[0],
                        port=self._target[1],
                        heartbeat_interval=self.config.get_heartbeat_interval(),
                        clients=self.clients_manager,
                        open_streams=enabled_streams,
                        auto_reconnect=self.config.do_auto_reconnect(),
                        use_ssl=self.config.ssl_enabled,
                        identity=self._identity,
                        trust=self._trust,
                        server_id=self._target_id,
                    )

                    # Connect to server
                    if not await self.connection_handler.start():
                        self._logger.error("Failed to connect to server")
                        return False
            except ClientAbortedError:
                return False

            self._running = True
            # Keep the mDNS server list fresh in the background so the GUI
            # can react to network-interface changes without manual refresh
            self._bg_tasks.spawn(
                self._discovery_refresh_loop(), name="discovery_refresh"
            )

            # Prime the monitor signature with the boot-time topology so
            # the first change (not the initial enumeration) drives the
            # send. The handshake already carried the boot list.
            try:
                self._known_monitors_signature = self._monitors_signature(
                    Screen.get_monitors()
                )
            except Exception as e:
                self._logger.debug(
                    "Could not prime client monitor signature", error=str(e)
                )
                self._known_monitors_signature = None
            try:
                self._monitor_watch_task = self._bg_tasks.spawn(
                    self._monitor_watch_loop(), name="client_monitor_watch"
                )
            except Exception as e:
                self._logger.warning(
                    "Failed to start client monitor watch task", error=str(e)
                )

            self._logger.info("Client started", target=self._target)
            return True
        except CertificateReceiveError:
            await self.stop()
            raise
        finally:
            self._is_starting.clear()
            await self._futures_cleanup()

    async def stop(self) -> bool:
        """Stop all client components"""
        try:
            if not self._running:
                if not self._is_starting.is_set():
                    self._logger.warning("Client not running")
                    return False

            # Clear is_starting to abort pending start process
            self._is_starting.clear()
            # Force cleanup of futures to unblock any pending operations
            await self._futures_cleanup()

            self._logger.info("Stopping Client...")
            # Halt the monitor watch task before tearing down the streams
            # so its in-flight send (if any) can complete or be cancelled
            # cleanly rather than racing the disconnect.
            if self._monitor_watch_task is not None:
                self._monitor_watch_task.cancel()
                try:
                    await self._monitor_watch_task
                except (asyncio.CancelledError, Exception):
                    pass
                self._monitor_watch_task = None
            async with self._guarded_handler(check=False):
                # Stop all components
                for component_name, component in list(self._components.items()):
                    try:
                        if hasattr(component, "stop"):
                            if asyncio.iscoroutinefunction(component.stop):
                                await component.stop()
                            else:
                                component.stop()
                    except Exception as e:
                        self._logger.error(
                            f"Error stopping component {component_name}({e})"
                        )

                # Stop all stream handlers
                for stream_type, handler in list(self._stream_handlers.items()):
                    try:
                        if hasattr(handler, "stop"):
                            await handler.stop()
                    except Exception as e:
                        self._logger.error(
                            f"Error stopping stream handler {stream_type}({e})"
                        )

                # Disconnect from server
                if self.connection_handler:
                    await self.connection_handler.stop()

                # Wait a moment to ensure everything is cleaned up
                await asyncio.sleep(self.CLEANUP_DELAY)
                # Drain any in-flight fire-and-forget tasks (config saves,
                # notifications) so we don't leave them orphaned across the
                # stop boundary.
                try:
                    await asyncio.wait_for(self._bg_tasks.drain(), timeout=2.0)
                except asyncio.TimeoutError:
                    await self._bg_tasks.drain(cancel=True)
                # Cleanup resources
                self.cleanup()
                self._running = False
                self._connected = False
                self._logger.info("Client stopped")
                return True
        except Exception as e:
            self._logger.error("Error during client stop", error=str(e))
            return False
        # finally:
        # self._is_starting.clear()
        # await self._futures_cleanup()

    async def _futures_cleanup(self):
        # Cancel + reset under the same lock that ``set_otp`` (and other state
        # mutators) take. Without this the cleanup could cancel a future that
        # a concurrent ``set_otp`` has just decided to ``set_result`` on,
        # raising InvalidStateError.
        async with self._state_lock:
            for future in (
                self._otp_needed,
                self._otp_received,
                self._server,
                self._need_server_choice,
            ):
                if not future.done():
                    future.cancel()
            self._otp_needed = asyncio.Future()  # Reset for future use
            self._otp_received = asyncio.Future()  # Reset for future use
            self._server = asyncio.Future()  # Reset for future use
            self._need_server_choice = asyncio.Future()  # Reset for future use

    def cleanup(self):
        """Cleanup client resources"""
        self._logger.info("Cleaning up client resources...")
        # We cleanup component and stream handlers obj from memory
        self._components.clear()
        self._stream_handlers.clear()

        # Keep the bus identity stable: long-lived components hold a
        # reference to it and a replacement would leave them dispatching
        # to a dead bus.
        self.event_bus.clear_listeners()
        self._logger.info("Client resources cleaned up.")

    def is_running(self) -> bool:
        """Check if client is running"""
        return self._running or self._is_starting.is_set()

    def abandon(self) -> None:
        """Treat a stop that timed out as done (see ``Server.abandon``)."""
        self._is_starting.clear()
        self._running = False
        self._connected = False
        try:
            self.cleanup()
        except Exception as e:
            self._logger.warning("Cleanup after abandoned stop failed", error=str(e))

    def is_connected(self) -> bool:
        """Check if connected to server"""
        return self._connected

    # ==================== Private Initialization Methods ====================

    def _get_enabled_stream_types(self) -> list[int]:
        """Get list of enabled stream types for connection"""
        enabled: list[int] = []
        for stream_type, is_enabled in self.config.streams_enabled.items():
            if (
                is_enabled and stream_type != StreamType.COMMAND
            ):  # Command is always enabled
                enabled.append(stream_type)
        return enabled

    async def _initialize_streams(self):
        """Initialize stream handlers (don't start them yet - will start on connection)"""
        # Command stream (always required). Not gated on ``active_only``:
        # the stream carries both directional commands (CROSS_SCREEN,
        # which the mouse listener self-gates) and informational updates
        # like CLIENT_MONITORS_UPDATE that MUST flow even when the cursor
        # is on the server. Active-only would buffer the update until the
        # next activation and the server would route against stale data.
        self._stream_handlers[StreamType.COMMAND] = BidirectionalStreamHandler(
            stream_type=StreamType.COMMAND,
            clients=self.clients_manager,
            event_bus=self.event_bus,
            handler_id="ClientCommandStreamHandler",
            active_only=False,
        )
        # Force enable command stream
        await self.enable_stream(StreamType.COMMAND)

        # Mouse stream (receiver)
        self._stream_handlers[StreamType.MOUSE] = UnidirectionalStreamHandler(
            stream_type=StreamType.MOUSE,
            clients=self.clients_manager,
            event_bus=self.event_bus,
            handler_id="ClientMouseStreamHandler",
            sender=False,  # Client receives mouse data
            active_only=True,  # Only when client is active
            buffer_size=10000,  # Larger buffer for high-frequency mouse data
        )

        # Keyboard stream (receiver)
        self._stream_handlers[StreamType.KEYBOARD] = UnidirectionalStreamHandler(
            stream_type=StreamType.KEYBOARD,
            clients=self.clients_manager,
            event_bus=self.event_bus,
            handler_id="ClientKeyboardStreamHandler",
            sender=False,  # Client receives keyboard data
            active_only=True,  # Only when client is active
        )

        # Clipboard stream (bidirectional)
        self._stream_handlers[StreamType.CLIPBOARD] = BidirectionalStreamHandler(
            stream_type=StreamType.CLIPBOARD,
            clients=self.clients_manager,
            event_bus=self.event_bus,
            handler_id="ClientClipboardStreamHandler",
            active_only=False,  # Clipboard may be active even if client is inactive
        )

    async def _initialize_components(self):
        """Initialize enabled components based on configuration"""
        # ``cleanup()`` clears the bus listeners, so subscribe on every start.
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_INPUT_PERMISSION_DENIED,
            callback=self._on_input_permission_denied,
        )
        self.event_bus.subscribe(
            event_type=BusEventType.CLIENT_INPUT_CONSENT,
            callback=self._on_input_consent,
        )
        # Initialize stream components based on enabled streams
        await self._enable_command_stream()
        await self._enable_mouse_stream()
        await self._enable_keyboard_stream()
        await self._enable_clipboard_stream()

    # ==================== Runtime Enable/Disable Methods ====================

    async def _ensure_stream_active(self, stream_type: int, stream_handler) -> None:
        """Helper: Ensure stream handler is started if enabled"""
        is_enabled = self.is_stream_enabled(stream_type)
        if is_enabled and not stream_handler.is_active():
            if not await stream_handler.start():
                raise RuntimeError(f"Failed to start stream handler for {stream_type}")

    async def _enable_command_stream(self):
        """Enable command stream and components at runtime"""
        # Command stream is always enabled
        command_stream = self._stream_handlers.get(StreamType.COMMAND)
        if not command_stream:
            self._logger.error("Command stream handler not initialized")
            return

        # Start stream if connected
        if self._connected:
            await self._ensure_stream_active(StreamType.COMMAND, command_stream)

        # Command Handler - handles incoming commands from server
        command_handler = self._components.get("command_handler")
        if not command_handler:
            command_handler = CommandHandler(
                event_bus=self.event_bus, stream=command_stream
            )
            self._components["command_handler"] = command_handler

    async def _enable_mouse_stream(self):
        """Enable mouse stream and components at runtime"""
        # Get stream handler
        mouse_stream = self._stream_handlers.get(StreamType.MOUSE)
        if not mouse_stream:
            self._logger.error("Mouse stream handler not initialized")
            return

        # Start stream if enabled and connected
        if self._connected:
            await self._ensure_stream_active(StreamType.MOUSE, mouse_stream)

        is_enabled = self.is_stream_enabled(StreamType.MOUSE)
        command_stream = self._stream_handlers[StreamType.COMMAND]

        # Mouse Controller - handles incoming mouse events from server
        mouse_controller = self._components.get("mouse_controller")
        if not mouse_controller:
            mouse_controller = ClientMouseController(
                event_bus=self.event_bus,
                stream_handler=mouse_stream,
                command_stream=command_stream,
            )
            if is_enabled and self._connected:
                await mouse_controller.start()
            self._components["mouse_controller"] = mouse_controller
        elif is_enabled and self._connected and not mouse_controller.is_alive():
            await mouse_controller.start()

    async def _disable_mouse_stream(self):
        """Disable mouse stream and components at runtime"""
        # Stop mouse controller
        mouse_controller = self._components.get("mouse_controller")
        if mouse_controller:
            await mouse_controller.stop()

        # Stop stream handler
        mouse_stream = self._stream_handlers.get(StreamType.MOUSE)
        if mouse_stream:
            await mouse_stream.stop()

    async def _enable_keyboard_stream(self):
        """Enable keyboard stream and components at runtime"""
        # Get stream handler
        keyboard_stream = self._stream_handlers.get(StreamType.KEYBOARD)
        if not keyboard_stream:
            self._logger.error("Keyboard stream handler not initialized")
            return

        # Start stream if enabled and connected
        if self._connected:
            await self._ensure_stream_active(StreamType.KEYBOARD, keyboard_stream)

        is_enabled = self.is_stream_enabled(StreamType.KEYBOARD)
        command_stream = self._stream_handlers[StreamType.COMMAND]

        # Keyboard Controller - handles incoming keyboard events from server
        keyboard_controller = self._components.get("keyboard_controller")
        if not keyboard_controller:
            keyboard_controller = ClientKeyboardController(
                event_bus=self.event_bus,
                stream_handler=keyboard_stream,
                command_stream=command_stream,
            )
            if is_enabled and self._connected:
                await keyboard_controller.start()
            self._components["keyboard_controller"] = keyboard_controller
        elif is_enabled and self._connected and not keyboard_controller.is_alive():
            await keyboard_controller.start()

    async def _disable_keyboard_stream(self):
        """Disable keyboard stream and components at runtime"""
        # Stop keyboard controller
        keyboard_controller = self._components.get("keyboard_controller")
        if keyboard_controller:
            await keyboard_controller.stop()

        # Stop stream handler
        keyboard_stream = self._stream_handlers.get(StreamType.KEYBOARD)
        if keyboard_stream:
            await keyboard_stream.stop()

    async def _enable_clipboard_stream(self):
        """Enable clipboard stream and components at runtime"""
        # Get stream handler
        clipboard_stream = self._stream_handlers.get(StreamType.CLIPBOARD)
        if not clipboard_stream:
            self._logger.error("Clipboard stream handler not initialized")
            return

        # Start stream if enabled and connected
        if self._connected:
            await self._ensure_stream_active(StreamType.CLIPBOARD, clipboard_stream)

        is_enabled = self.is_stream_enabled(StreamType.CLIPBOARD)
        command_stream = self._stream_handlers[StreamType.COMMAND]

        # Clipboard Listener - monitors clipboard changes and sends to server
        clipboard_listener = self._components.get("clipboard_listener")
        if not clipboard_listener:
            clipboard_listener = ClipboardListener(
                event_bus=self.event_bus,
                stream_handler=clipboard_stream,
                command_stream=command_stream,
            )
            if is_enabled and self._connected:
                await clipboard_listener.start()
            self._components["clipboard_listener"] = clipboard_listener
        elif is_enabled and self._connected and not clipboard_listener.is_alive():
            await clipboard_listener.start()

        # Clipboard Controller - handles incoming clipboard updates from server
        clipboard_controller = self._components.get("clipboard_controller")
        if not clipboard_controller and clipboard_listener:
            clipboard_controller = ClipboardController(
                event_bus=self.event_bus,
                clipboard=clipboard_listener.get_clipboard_context(),
                stream_handler=clipboard_stream,
            )
            self._components["clipboard_controller"] = clipboard_controller

    async def _disable_clipboard_stream(self):
        """Disable clipboard stream and components at runtime"""
        # Stop clipboard listener
        clipboard_listener = self._components.get("clipboard_listener")
        if clipboard_listener:
            await clipboard_listener.stop()

        # Stop stream handler
        clipboard_stream = self._stream_handlers.get(StreamType.CLIPBOARD)
        if clipboard_stream:
            await clipboard_stream.stop()

    # ==================== Event Callbacks ====================

    async def _on_connecting(self, client: Optional[ClientObj] = None):
        """Handle a connecting/retrying phase (initial connect or reconnect).

        Fired once per connecting phase by the ConnectionHandler's core loop,
        before ``ConnectedEvent``. Surfaces an explicit "connecting" status to
        the GUI instead of leaving it to derive one from ``running && !connected``.
        """
        try:
            await self._send_notification(
                ConnectingEvent(
                    connection_data=self.connection_info(),
                )
            )
        except Exception as e:
            self._logger.debug("Failed to emit connecting notification", error=str(e))

    async def _on_connected(self, client: ClientObj):
        """Handle connection to server event"""
        self._connected = True
        handler = self.connection_handler
        if handler is not None and handler.server_id:
            self._target_id = handler.server_id
            self._trust.mark_connected(handler.server_id, handler.host, handler.port)
        # Initialize components
        try:
            await self._initialize_components()
        except RuntimeError as e:
            self._logger.error("Error initializing components", error=str(e))
            await self._send_notification(
                ServiceErrorEvent(
                    service_name="client",
                    error=str(e),
                )
            )
            return await self.stop()

        # Start all enabled stream handlers
        for stream_type, handler in self._stream_handlers.items():
            if self.is_stream_enabled(stream_type):
                if not await handler.start():
                    self._logger.error(
                        "Failed to start stream handler", stream_type=stream_type
                    )

        # Dispatch event
        await self.event_bus.dispatch(event_type=BusEventType.CLIENT_ACTIVE, data=None)

        if self._input_consent == ClientInputConsentEvent.PENDING:
            # The dialog opened before the command stream could carry it.
            await self._report_input_consent(self._input_consent)

        await self.save_config()

        self._logger.info("Connected to server", server=client.get_net_id())

        # Send connection notification
        await self._send_notification(
            ConnectedEvent(
                connection_data=self.connection_info(),
            )
        )
        return None

    async def _on_input_permission_denied(self, reason: Optional[str] = None):
        """The compositor won't let us inject input: stop, don't retry.

        Retrying would put another consent dialog on a machine that may have
        no peripherals to answer it; reconnecting from the GUI is the retry.
        """
        if not self._running:
            return
        reason = reason or "Remote input permission was denied"
        self._logger.warning(
            "Input injection not permitted, stopping client", reason=reason
        )
        self._input_consent = None
        await self._send_notification(
            ServiceErrorEvent(
                service_name="client",
                error=reason,
                reason="input_permission_denied",
            )
        )
        # stop() drops whatever is still queued: flush so the server hears why.
        await self._report_input_consent(
            ClientInputConsentEvent.DENIED, reason=reason, flush=True
        )
        await self.stop()

    async def _on_input_consent(self, state: Optional[str] = None):
        """The RemoteDesktop dialog opened on this machine, or was accepted."""
        if not self._running or state not in (
            ClientInputConsentEvent.PENDING,
            ClientInputConsentEvent.GRANTED,
        ):
            return
        self._input_consent = state
        await self._send_notification(InputConsentEvent(state=state))
        await self._report_input_consent(state)

    async def _report_input_consent(
        self, state: str, reason: Optional[str] = None, flush: bool = False
    ) -> None:
        """Tell the server, whose GUI is where the user of a KVM usually is.

        Before the command stream runs this is a no-op; ``_on_connected``
        repeats a pending state once it does.
        """
        command_stream = self._stream_handlers.get(StreamType.COMMAND)
        client_uid = self._own_uid()
        if command_stream is None or not command_stream.is_active() or not client_uid:
            return
        try:
            await command_stream.send(
                ClientInputConsentCommandEvent(
                    client_uid=client_uid, state=state, reason=reason
                )
            )
            if flush:
                await command_stream.flush()
        except Exception as e:
            self._logger.warning(
                "Failed to report input consent", state=state, error=str(e)
            )

    async def _on_disconnected(self, client: ClientObj):
        """Handle disconnection from server event"""
        self._connected = False

        # Dispatch event
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_INACTIVE, data=None
        )

        # Stop all stream handlers
        for stream_type, handler in list(self._stream_handlers.items()):
            try:
                await handler.stop()
            except Exception as e:
                self._logger.error(
                    "Error stopping stream handler",
                    stream_type=stream_type,
                    error=str(e),
                )

        # Stop all components
        for component_name, component in list(self._components.items()):
            try:
                if hasattr(component, "stop"):
                    if asyncio.iscoroutinefunction(component.stop):
                        await component.stop()
                    else:
                        component.stop()
            except Exception as e:
                self._logger.error(
                    "Error stopping component",
                    component=component_name,
                    error=str(e),
                )

        self._logger.info("Disconnected from server", server=client.get_net_id())

        # Send disconnection notification
        await self._send_notification(
            DisconnectedEvent(connection_data=self.connection_info())
        )
        return None

    async def _on_streams_reconnected(self, client: ClientObj, streams: list[int]):
        """Handle streams reconnected event"""
        self._logger.info("Streams reconnected", streams=streams)
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_STREAM_RECONNECTED,
            data=ClientStreamReconnectedEvent(client_uid=client.uid, streams=streams),
        )

    async def _on_server_changed(self, server_id: str) -> None:
        """Another paired server answered: it is the server in use now.

        Nothing is written to the settings; the last connection is recorded in
        the peer record once the handshake completes.
        """
        self._target_id = server_id

    async def _on_rejected_by_server(self, client) -> None:
        """Tell the user the server may not have paired this device."""
        await self._send_notification(
            WarningEvent(
                warning=(
                    "The server closed the connection: this device may not be "
                    "paired with it. Pair again with a new OTP."
                ),
                context="tls_not_paired",
                host=self._target[0] if self._target else "",
            )
        )

    async def _on_unpaired_by_server(self, client) -> None:
        """The server keeps refusing our certificate: it has forgotten us.

        Pair again with an OTP. Nothing is removed from the trust store: the
        server identity is not in question, only our pin on its side. The
        connection loop keeps retrying and gets in once the pairing is done.
        """
        if self._repair_task is not None and not self._repair_task.done():
            return
        self._logger.warning(
            "The server does not pin this device anymore, pairing again",
            server_uid=self._target_id or "",
        )
        # A finished pairing check leaves _otp_needed done, and set_result()
        # on a done future raises: start from fresh ones, as stop() does.
        async with self._state_lock:
            for fut in (self._otp_needed, self._otp_received):
                if not fut.done():
                    fut.cancel()
            self._otp_needed = asyncio.Future()
            self._otp_received = asyncio.Future()
            self._force_pairing = True
        self._repair_task = self._bg_tasks.spawn(self._pair_again(), name="pair_again")

    async def _pair_again(self) -> None:
        """Run the pairing while the client keeps running."""
        try:
            await self._handle_certificate_check()
            if self.connection_handler is not None:
                self.connection_handler.invalidate_ssl_context()
            self._logger.info("Paired again with the server")
        except asyncio.CancelledError:
            # stop() cancels the OTP futures; only a cancel of this task
            # itself must go on.
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise
        except Exception as e:
            self._logger.error("Pairing again failed", error=str(e))
            await self._send_notification(
                ServiceErrorEvent(
                    service_name="client",
                    error=str(e),
                    reason="pairing_failed",
                )
            )
        finally:
            self._force_pairing = False

    async def _on_stale_certificate(self) -> None:
        """The server kept presenting a certificate of no paired device.

        Nothing is deleted and no pairing starts by itself: a changed identity
        is exactly what pinning must report. Notify the GUI and stop, so the
        user decides whether to pair again.
        """
        server_uid = self._target_id or ""
        server_host = self._target[0] if self._target else ""
        self._logger.warning(
            "Server identity does not match the paired one",
            server_uid=server_uid,
            server_host=server_host,
        )

        # Force-reset the pairing futures unconditionally: in a successful
        # previous run ``_otp_needed`` ends with result False (done state),
        # but a fresh ``set_result(True)`` on a done future raises
        # InvalidStateError. Replacing them outright is safe - anyone still
        # awaiting them would have been cancelled already by the
        # disconnection that just preceded this callback.
        async with self._state_lock:
            for fut in (self._otp_needed, self._otp_received):
                if not fut.done():
                    fut.cancel()
            self._otp_needed = asyncio.Future()
            self._otp_received = asyncio.Future()

        await self._send_notification(
            CertificateStaleEvent(server_uid=server_uid, server_host=server_host)
        )

        # Tear the Client down so the GUI's Start button works again.
        # Scheduling it as a separate task avoids deadlocking the ConnectionHandler core
        # loop, which is the task currently invoking this callback.
        if self._running:
            self._bg_tasks.spawn(
                self._stop_after_stale_cert(), name="stop_after_stale_cert"
            )

    async def _stop_after_stale_cert(self) -> None:
        """Run ``stop()`` outside the ConnectionHandler's call stack.

        Errors are only logged: the notification already fired, so a clean
        stop is best-effort.
        """
        try:
            await self.stop()
        except Exception as e:
            self._logger.error("Error stopping client after stale cert", error=str(e))

    # ==================== Utility Methods ====================

    def get_event_bus(self) -> AsyncEventBus:
        """Get the event bus instance"""
        return self.event_bus

    def get_stream_handler(self, stream_type: int) -> Optional[object]:
        """Get a specific stream handler"""
        return self._stream_handlers.get(stream_type)

    def get_component(self, component_name: str) -> Optional[object]:
        """Get a specific component by name"""
        return self._components.get(component_name)

    def get_enabled_streams(self, parse: bool = False) -> list[int] | dict[int, bool]:
        """Get list of enabled stream types"""
        if parse:
            return [k for k, v in self.config.streams_enabled.items() if v]
        return self.config.streams_enabled

    def get_active_streams(self) -> list[int]:
        """Get list of currently active stream types"""
        return [
            st for st, handler in self._stream_handlers.items() if handler.is_active()
        ]

    async def start_metrics_collection(self):
        """Start metrics collection"""
        await self._performance_monitor.start()

    async def stop_metrics_collection(self):
        """Stop metrics collection"""
        await self._performance_monitor.stop()
