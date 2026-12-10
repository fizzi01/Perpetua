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
"""The ``server`` section: bind address, streams, TLS and paired clients."""

from typing import Any

from config.application import ApplicationConfig
from config.store import ConfigSection
from model.client import ClientObj, ClientsManager
from utils.logging import get_logger
from utils.net import normalize_bind_host, resolve_advertise_addresses

_log = get_logger("Config")


class ServerConfig(ConfigSection):
    """Server settings, persisted under the ``server`` key."""

    DEFAULT_HOST = ApplicationConfig.DEFAULT_HOST
    DEFAULT_PORT = ApplicationConfig.DEFAULT_PORT
    DEFAULT_HEARTBEAT_INTERVAL = ApplicationConfig.DEFAULT_HEARTBEAT_INTERVAL
    DEFAULT_LOG_LEVEL = ApplicationConfig.DEFAULT_LOG_LEVEL

    def __init__(
        self,
        app_config: ApplicationConfig | None = None,
        config_file: str | None = None,
    ):
        """
        Args:
            app_config: The application configuration instance.
            config_file: Path to the config file. Defaults to app_config's.
        """
        self.app_config = app_config or ApplicationConfig()
        self.config_file = config_file or self.app_config.get_config_file()

        # ``host`` is the address the listeners bind. "0.0.0.0" - the default -
        # binds every interface; a concrete address binds only that one, which
        # is also what restricts who can reach the server.
        self.host: str = self.DEFAULT_HOST
        self.port: int = self.DEFAULT_PORT
        self.heartbeat_interval: int = self.DEFAULT_HEARTBEAT_INTERVAL
        self.streams_enabled: dict[int, bool] = {}
        # The device identity lives in the ssl directory.
        self.ssl_enabled: bool = True
        self.log_level: int = self.DEFAULT_LOG_LEVEL
        self.clients_manager: ClientsManager = ClientsManager()
        self.uid: str | None = None

    def get_advertise_addresses(self, interfaces: list | None = None) -> list[str]:
        """Addresses to advertise over mDNS and put in the certificate SAN.

        Derived from ``host``: the server is reachable only where it is bound.
        "0.0.0.0" (the default) expands to every usable address on the machine.

        :param interfaces: snapshot from ``utils.net.list_local_interfaces``.
            Pass one so the SAN and the mDNS record are derived from the same
            enumeration and cannot diverge across a link flap.
        :return: never raises; [] means "no usable address right now", which
            callers treat as "skip, retry later".
        """
        return resolve_advertise_addresses(self.host, interfaces)

    # SSL
    def enable_ssl(self) -> None:
        self.ssl_enabled = True

    def disable_ssl(self) -> None:
        self.ssl_enabled = False

    # Streams
    def enable_stream(self, stream_type: int) -> None:
        self.streams_enabled[stream_type] = True

    def disable_stream(self, stream_type: int) -> None:
        self.streams_enabled[stream_type] = False

    def is_stream_enabled(self, stream_type: int) -> bool:
        return self.streams_enabled.get(stream_type, False)

    # Connection
    def set_connection_params(
        self,
        host: str | None = None,
        port: int | None = None,
        heartbeat_interval: int | None = None,
    ) -> None:
        """Update the given connection parameters, leaving the others."""
        if host is not None:
            self.host = host
        if port is not None:
            self.port = port
        if heartbeat_interval is not None:
            self.heartbeat_interval = heartbeat_interval

    def set_logging(self, level: int | None = None) -> None:
        if level is not None:
            self.log_level = level

    # Paired clients
    def add_client(self, client: ClientObj) -> ClientObj:
        self.clients_manager.add_client(client)
        return client

    def remove_client(self, client: ClientObj) -> None:
        self.clients_manager.remove_client(client)

    def get_client(self, uid: str) -> ClientObj | None:
        """The client with this device id, if any."""
        return self.clients_manager.get_client(uid=uid)

    def get_clients(self) -> list[ClientObj]:
        return self.clients_manager.get_clients()

    # Serialization
    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "host": self.host,
            "port": self.port,
            "heartbeat_interval": self.heartbeat_interval,
            "streams_enabled": self.streams_enabled,
            "ssl_enabled": self.ssl_enabled,
            "log_level": self.log_level,
            "authorized_clients": [
                client.to_dict() for client in self.clients_manager.get_clients()
            ],
        }

    def from_dict(self, data: dict[str, Any]) -> None:
        self.uid = data.get("uid", self.uid)

        host = data.get("host", self.host)
        # Anything that is not an IPv4 literal falls back to the wildcard: a
        # botched manual edit must leave a server that still starts.
        self.host = normalize_bind_host(host if isinstance(host, str) else None)
        self.port = data.get("port", self.port)
        self.heartbeat_interval = data.get(
            "heartbeat_interval", self.heartbeat_interval
        )

        # JSON object keys are strings; stream types are ints.
        streams = data.get("streams_enabled", {})
        self.streams_enabled = {int(k): v for k, v in streams.items()}

        self.ssl_enabled = data.get("ssl_enabled", self.ssl_enabled)
        self.log_level = data.get("log_level", self.log_level)

        self.clients_manager = ClientsManager()
        for client_data in data.get("authorized_clients", []):
            try:
                self.clients_manager.add_client(ClientObj.from_dict(client_data))
            except Exception as e:
                _log.warning("Skipping unreadable paired client", error=str(e))

    # Persistence
    def _section_key(self) -> str:
        return self.app_config.server_key

    def _section_file(self) -> str:
        return self.config_file
