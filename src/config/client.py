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
"""The ``client`` section: the server to reach, streams, TLS and hostname."""

from typing import Any

from config.application import ApplicationConfig
from config.store import ConfigSection


class ServerInfo:
    """The server the client connects to, as the user set it."""

    DEFAULT_HOST = ""  # Empty: pick a server automatically
    DEFAULT_PORT = ApplicationConfig.DEFAULT_PORT
    DEFAULT_HEARTBEAT_INTERVAL = ApplicationConfig.DEFAULT_HEARTBEAT_INTERVAL

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        hostname: str | None = None,
        port: int = DEFAULT_PORT,
        heartbeat_interval: int = DEFAULT_HEARTBEAT_INTERVAL,
        auto_reconnect: bool = True,
        ssl: bool = True,
        additional_params: dict[str, Any] | None = None,
    ):
        self.host = host
        self.hostname = hostname
        self.port = port
        self.heartbeat_interval = heartbeat_interval
        self.auto_reconnect = auto_reconnect
        self.ssl = ssl
        self.additional_params = additional_params or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "hostname": self.hostname,
            "port": self.port,
            "heartbeat_interval": self.heartbeat_interval,
            "auto_reconnect": self.auto_reconnect,
            "ssl": self.ssl,
            "additional_params": self.additional_params,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ServerInfo":
        return cls(
            host=data.get("host", cls.DEFAULT_HOST),
            hostname=data.get("hostname"),
            port=data.get("port", cls.DEFAULT_PORT),
            heartbeat_interval=data.get(
                "heartbeat_interval", cls.DEFAULT_HEARTBEAT_INTERVAL
            ),
            auto_reconnect=data.get("auto_reconnect", True),
            # Encryption is forced (mutual TLS): a server_info block missing the
            # 'ssl' key must default to True, consistent with ClientConfig.ssl_enabled
            # and ServerInfo.__init__ - never silently load as insecure.
            ssl=data.get("ssl", True),
            additional_params=data.get("additional_params", {}),
        )


class ClientConfig(ConfigSection):
    """Client settings, persisted under the ``client`` key."""

    DEFAULT_SERVER_HOST = ServerInfo.DEFAULT_HOST
    DEFAULT_SERVER_PORT = ServerInfo.DEFAULT_PORT
    DEFAULT_HEARTBEAT_INTERVAL = ServerInfo.DEFAULT_HEARTBEAT_INTERVAL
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

        self.server_info = ServerInfo()
        self.client_hostname: str | None = None
        # The client UID is derived from the Common Name of the client
        # certificate and kept in memory only - never persisted to config.json.
        self.uid: str | None = None
        self.streams_enabled: dict[int, bool] = {}
        # The device identity lives in the ssl directory.
        self.ssl_enabled: bool = True
        self.log_level: int = self.DEFAULT_LOG_LEVEL

    def get_uid(self) -> str | None:
        """The in-memory client UID (derived from the client certificate)."""
        return self.uid

    def set_uid(self, uid: str) -> None:
        """Set the in-memory client UID (runtime only, never persisted)."""
        self.uid = uid

    def set_hostname(self, hostname: str) -> None:
        self.client_hostname = hostname

    def get_hostname(self) -> str | None:
        return self.client_hostname

    # Streams
    def enable_stream(self, stream_type: int) -> None:
        self.streams_enabled[stream_type] = True

    def disable_stream(self, stream_type: int) -> None:
        self.streams_enabled[stream_type] = False

    def is_stream_enabled(self, stream_type: int) -> bool:
        return self.streams_enabled.get(stream_type, False)

    # Server connection
    def get_server_info(self) -> ServerInfo:
        return self.server_info

    def set_server_connection(
        self,
        host: str | None = None,
        hostname: str | None = None,
        port: int | None = None,
        heartbeat_interval: int | None = None,
        auto_reconnect: bool | None = None,
        ssl: bool | None = None,
        additional_params: dict[str, Any] | None = None,
    ) -> None:
        """Update the given server connection parameters, leaving the others."""
        if host is not None:
            self.server_info.host = host
        if hostname is not None:
            self.server_info.hostname = hostname
        if port is not None:
            self.server_info.port = port
        if heartbeat_interval is not None:
            self.server_info.heartbeat_interval = heartbeat_interval
        if auto_reconnect is not None:
            self.server_info.auto_reconnect = auto_reconnect
        if ssl is not None:
            self.server_info.ssl = ssl
        if additional_params is not None:
            self.server_info.additional_params.update(additional_params)

    def get_server_host(self) -> str:
        return self.server_info.host

    def get_server_hostname(self) -> str | None:
        return self.server_info.hostname

    def get_server_port(self) -> int:
        return self.server_info.port

    def get_heartbeat_interval(self) -> int:
        return self.server_info.heartbeat_interval

    def do_auto_reconnect(self) -> bool:
        return self.server_info.auto_reconnect

    # SSL
    def enable_ssl(self) -> None:
        self.ssl_enabled = True
        self.server_info.ssl = True

    def disable_ssl(self) -> None:
        self.ssl_enabled = False
        self.server_info.ssl = False

    def set_logging(self, level: int | None = None) -> None:
        if level is not None:
            self.log_level = level

    # Serialization
    def to_dict(self) -> dict[str, Any]:
        return {
            "server_info": self.server_info.to_dict(),
            "client_hostname": self.client_hostname,
            "streams_enabled": self.streams_enabled,
            "ssl_enabled": self.ssl_enabled,
            "log_level": self.log_level,
        }

    def from_dict(self, data: dict[str, Any]) -> None:
        if "server_info" in data:
            self.server_info = ServerInfo.from_dict(data["server_info"])

        # The UID is intentionally NOT read from config: its single source of
        # truth is the client certificate Common Name. A stray "uid" left in an
        # existing file is ignored and dropped on the next save.
        self.client_hostname = data.get("client_hostname", self.client_hostname)

        # JSON object keys are strings; stream types are ints.
        streams = data.get("streams_enabled", {})
        self.streams_enabled = {int(k): v for k, v in streams.items()}

        self.ssl_enabled = data.get("ssl_enabled", self.ssl_enabled)
        self.log_level = data.get("log_level", self.log_level)

    # Persistence
    def _section_key(self) -> str:
        return self.app_config.client_key

    def _section_file(self) -> str:
        return self.config_file
