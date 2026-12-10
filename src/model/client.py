"""Object representation of a client connected to the server."""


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

from enum import StrEnum

from typing import TYPE_CHECKING, Optional

from model.monitor import MonitorInfo
from model.placement import Placement

if TYPE_CHECKING:
    # Held for the network layer only: model never imports network at run time.
    from network.connection.streams import ClientConnection

# The client name is a label shown to the user, not a DNS name. The cap only
# guards against a peer sending huge strings; it matches the old hostname limit.
MAX_NAME_LEN = 255
# Addresses remembered per client, oldest dropped first. Information only:
# identity is the device id.
MAX_KNOWN_IPS = 8


class ScreenPosition(StrEnum):
    """Enumeration of screen positions."""

    CENTER = "center"
    TOP = "top"
    BOTTOM = "bottom"
    LEFT = "left"
    RIGHT = "right"
    UNKNOWN = "unknown"
    NONE = "none"

    @classmethod
    def is_valid(cls, position: Optional[str]) -> bool:
        if position is None:
            return True
        try:
            cls(position)
            return True
        except ValueError:
            return False


class ClientObj:
    """Represents a client with its metadata.

    A client can carry multiple known IP addresses (DHCP, multi-homed
    hosts) under the same uid/hostname. ``ip_addresses`` stores the
    full set; the ``ip_address`` property returns the active one.
    """

    def __init__(
        self,
        uid: Optional[str] = None,
        ip_addresses: Optional[list[str] | str] = None,
        hostname: Optional[str] = None,
        ports: Optional[dict[int, int]] = None,
        first_connection_date: Optional[str] = None,
        last_connection_date: Optional[str] = None,
        is_connected: bool = False,
        screen_position: str = ScreenPosition.CENTER,
        screen_resolution: str = "1x1",
        ssl: bool = False,
        conn_socket: Optional["ClientConnection"] = None,
        additional_params: Optional[dict] = None,
        monitors: Optional[list[dict | MonitorInfo]] = None,
        placements: Optional[list[dict | Placement]] = None,
    ):
        # Accept raw dicts so legacy config files and the network
        # ingress path round-trip without forcing call sites to convert.
        # The rest of the pipeline assumes attribute access.
        def _coerce_monitors(
            raw: Optional[list[dict | MonitorInfo]],
        ) -> list[MonitorInfo]:
            if not raw:
                return []
            out: list[MonitorInfo] = []
            for m in raw:
                if isinstance(m, MonitorInfo):
                    out.append(m)
                elif isinstance(m, dict):
                    try:
                        out.append(MonitorInfo.from_dict(m))
                    except (KeyError, TypeError, ValueError):
                        continue
            return out

        def _coerce_placements(
            raw: Optional[list[dict | Placement]],
        ) -> list[Placement]:
            out: list[Placement] = []
            for p in raw or ():
                try:
                    out.append(Placement.coerce(p))
                except ValueError:
                    continue
            return out

        self.uid = uid

        self.host_name = self.clean_name(hostname)

        # Normalize ip_addresses: accept a single str (backward compat) or a list
        if isinstance(ip_addresses, str):
            ip_addresses = [ip_addresses]
        self.ip_addresses: list[str] = (
            list(ip_addresses)[-MAX_KNOWN_IPS:] if ip_addresses else []
        )

        # Validate all IPs (only when hostname is not set as fallback)
        if not self.host_name:
            for ip in self.ip_addresses:
                if not self._check_ip(ip):
                    raise ValueError(f"Invalid IP address in ip_addresses: {ip}")

        # Current/active IP used in the connection (None when not connected)
        self._current_ip: Optional[str] = None

        self.open_streams = ports if ports is not None else {}
        self.first_connection_date = first_connection_date
        self.last_connection_date = last_connection_date

        self.screen_position = screen_position
        if not ScreenPosition.is_valid(screen_position):
            raise ValueError(f"Invalid screen position: {screen_position}")

        self.screen_resolution = screen_resolution
        # Per-monitor info advertised by the client during handshake.
        # Empty = legacy client that didn't advertise its layout;
        # fallback is ``screen_resolution``.
        self.monitors: list[MonitorInfo] = _coerce_monitors(monitors)
        # Per-monitor placements in the SERVER's virtual workspace.
        # Runtime adjacency is derived on demand via
        # :meth:`get_edge_bindings` so the source of truth stays simple.
        self.placements: list[Placement] = _coerce_placements(placements)
        self.ssl = ssl
        self.conn_socket = conn_socket
        self.is_connected = is_connected
        # Set from the handshake on every connection, never persisted: False
        # means the client can't read its cursor and the server tracks it.
        self.cursor_feedback: bool = True
        self.additional_params = (
            additional_params if additional_params is not None else {}
        )

    @property
    def ip_address(self) -> Optional[str]:
        """Current/active IP, falling back to the first known IP."""
        if self._current_ip is not None:
            return self._current_ip
        return self.ip_addresses[0] if self.ip_addresses else None

    @ip_address.setter
    def ip_address(self, value: Optional[str]) -> None:
        self._current_ip = value
        if value is not None and value not in self.ip_addresses:
            self.ip_addresses.append(value)

    def has_ip(self, ip: str) -> bool:
        return ip in self.ip_addresses

    def add_ip(self, ip: str) -> None:
        """Remember an address; past MAX_KNOWN_IPS the oldest one is dropped."""
        if ip not in self.ip_addresses:
            if not self._check_ip(ip):
                raise ValueError(f"Invalid IP address: {ip}")
            self.ip_addresses.append(ip)
            del self.ip_addresses[:-MAX_KNOWN_IPS]

    def set_connection_status(self, status: bool) -> None:
        self.is_connected = status

    def set_first_connection(self):
        if self.first_connection_date is not None:
            return
        from datetime import datetime

        self.first_connection_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def set_last_connection(self):
        from datetime import datetime

        self.last_connection_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def get_connection(self) -> Optional["ClientConnection"]:
        return self.conn_socket

    def set_connection(self, connection: Optional["ClientConnection"]) -> None:
        self.conn_socket = connection

    def get_screen_position(self) -> str:
        return self.screen_position

    def set_screen_position(self, screen_position: str) -> None:
        if not ScreenPosition.is_valid(screen_position):
            raise ValueError(f"Invalid screen position: {screen_position}")
        self.screen_position = screen_position

    @staticmethod
    def _check_ip(ip_address: str) -> bool:
        import ipaddress

        try:
            ipaddress.ip_address(ip_address)
            return True
        except ValueError:
            return False

    @staticmethod
    def clean_name(name: Optional[str]) -> Optional[str]:
        """Normalize a client name: printable text, at most MAX_NAME_LEN chars.

        The name is only a label, so it is fixed instead of rejected.
        """
        if not name:
            return None
        cleaned = "".join(ch for ch in name if ch.isprintable()).strip()
        return cleaned[:MAX_NAME_LEN].rstrip() or None

    def get_net_id(self) -> Optional[str]:
        """Readable name for logs: the client name, else the active IP. Not an identity."""
        return self.host_name if self.host_name is not None else self.ip_address

    @property
    def monitor_ids(self) -> Optional[frozenset[int]]:
        """Ids of the monitors the client reported, or None if it never reported them."""
        if not self.monitors:
            return None
        return frozenset(m.monitor_id for m in self.monitors)

    def get_effective_placements(self, server_monitors) -> list[Placement]:
        """Placements driving cross-screen routing; legacy fallback when empty."""
        if self.placements:
            return list(self.placements)
        return self._synthesize_legacy_placement(server_monitors)

    def _synthesize_legacy_placement(self, server_monitors) -> list[Placement]:
        """Single placement synthesised from ``screen_position`` for legacy clients."""
        if not server_monitors:
            return []
        primary = next(
            (m for m in server_monitors if getattr(m, "is_primary", False)),
            server_monitors[0],
        )
        pw = primary.max_x - primary.min_x
        ph = primary.max_y - primary.min_y
        if pw <= 0 or ph <= 0:
            return []
        cw, ch = pw, ph
        cm_id = 0
        if self.monitors:
            cm = next(
                (m for m in self.monitors if m.is_primary),
                self.monitors[0],
            )
            cw = max(1, cm.max_x - cm.min_x)
            ch = max(1, cm.max_y - cm.min_y)
            cm_id = cm.monitor_id

        pos = (self.screen_position or "").lower()
        if pos == ScreenPosition.LEFT:
            wx, wy = primary.min_x - cw, primary.min_y
        elif pos == ScreenPosition.RIGHT:
            wx, wy = primary.max_x, primary.min_y
        elif pos == ScreenPosition.TOP:
            wx, wy = primary.min_x, primary.min_y - ch
        elif pos == ScreenPosition.BOTTOM:
            wx, wy = primary.min_x, primary.max_y
        else:
            return []
        return [Placement(cm_id, wx, wy, cw, ch)]

    def get_edge_bindings(
        self, server_monitors, placements: Optional[list[Placement]] = None
    ) -> list:
        """Per-placement EdgeBinding list driving cross-screen routing.

        ``placements`` is the layout in force; None falls back to the intent.
        """
        # Local import to keep ``utils.screen`` out of the model layer's
        # import graph.
        if placements is None:
            placements = self.get_effective_placements(server_monitors)
        if not placements:
            return []
        from utils.screen import compute_edge_bindings

        out: list = []
        for p in placements:
            out.extend(compute_edge_bindings(p, server_monitors))
        return out

    def get_intra_client_bindings(
        self, server_monitors, placements: Optional[list[Placement]] = None
    ) -> list[dict]:
        """Intra-client warp bindings between abutting placements.

        The client uses these to override OS-level monitor adjacency;
        transitions without a binding get clamped to the source edge.
        """
        if placements is None:
            placements = self.get_effective_placements(server_monitors)
        if not placements or len(placements) < 2:
            return []
        from utils.screen import compute_intra_client_bindings

        # Pass the client's OS monitor bboxes so ``dst_monitor_min/max_*``
        # encode real screen pixels instead of workspace coords - otherwise
        # the cursor warps off-screen and the OS clamps it to whichever
        # monitor is closest in OS layout (typically the primary), not the
        # workspace target.
        return compute_intra_client_bindings(placements, self.monitors)

    def to_dict(self) -> dict:
        return self.__dict__()

    @staticmethod
    def from_dict(data: dict) -> "ClientObj":
        # Back-compat: legacy "ip_address" (str) vs "ip_addresses" (list).
        ip_addresses = data.get("ip_addresses", None)
        if ip_addresses is None:
            legacy_ip = data.get("ip_address", None)
            if isinstance(legacy_ip, str):
                ip_addresses = [legacy_ip]

        return ClientObj(
            uid=data.get("uid"),
            hostname=data.get("host_name", None),
            ip_addresses=ip_addresses,
            first_connection_date=data.get("first_connection_date", None),
            last_connection_date=data.get("last_connection_date", None),
            screen_position=data.get("screen_position", ScreenPosition.CENTER),
            screen_resolution=data.get("screen_resolution", "1x1"),
            ssl=data.get("ssl", False),
            additional_params=data.get("additional_params", {}),
            monitors=data.get("monitors", []),
            placements=data.get("placements", []),
        )

    def __dict__(self) -> dict:
        return {
            "uid": self.uid,
            "host_name": self.host_name,
            "ip_addresses": list(self.ip_addresses),
            "first_connection_date": self.first_connection_date,
            "last_connection_date": self.last_connection_date,
            "screen_position": self.screen_position,
            "screen_resolution": self.screen_resolution,
            "ssl": self.ssl,
            "is_connected": self.is_connected,
            "additional_params": self.additional_params,
            # MonitorInfo is a frozen dataclass; JSON/msgpack can't
            # serialise it directly. ``__init__`` re-parses on load.
            "monitors": [m.to_dict() for m in self.monitors],
            "placements": [p.to_dict() for p in self.placements],
        }

    def __repr__(self):
        return (
            f"ClientObj(uid={self.uid}, "
            f"host_name={self.host_name}, ip_addresses={self.ip_addresses}, "
            f"current_ip={self.ip_address}, port={self.open_streams}, "
            f"screen_position={self.screen_position}, "
            f"screen_resolution={self.screen_resolution}, "
            f"additional_params={self.additional_params})"
        )


class ClientsManager:
    """Manages multiple ClientObj instances."""

    def __init__(self, client_mode: bool = False):
        # client_mode = True means the manager tracks only a single main client.
        self.clients = []
        self._is_client_main = client_mode

    def update_client(self, client: "ClientObj") -> "ClientsManager":
        """Replace the record with the same uid."""
        for idx, existing_client in enumerate(self.clients):
            if existing_client.uid == client.uid:
                self.clients[idx] = client
                return self
        raise ValueError("Client not found to update.")

    def add_client(self, client: "ClientObj") -> "ClientsManager":
        """Register a client. The uid is its identity and must be unique.

        Spatial placement overlaps are checked separately in
        :meth:`Server.set_client_layout`.
        """
        if client.uid and any(c.uid == client.uid for c in self.clients):
            raise ValueError(f"Client with uid '{client.uid}' already exists.")
        self.clients.append(client)
        return self

    def remove_client(self, client: "ClientObj") -> "ClientsManager":
        self.clients = [c for c in self.clients if c is not client]
        return self

    def clear(self):
        self.clients = []

    def get_clients(self) -> list["ClientObj"]:
        return self.clients

    def get_client(self, uid: Optional[str] = None) -> Optional["ClientObj"]:
        """Look up a client by uid. In client mode returns the sole client."""
        if self._is_client_main:
            return self.clients[0] if self.clients else None
        if not uid:
            return None
        return next((c for c in self.clients if c.uid == uid), None)
