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
"""Application-wide constants and the directories derived from them."""

import os
from dataclasses import dataclass, field
from typing import ClassVar

from config import paths
from config.store import file_lock, write_document
from utils.logging import Logger, get_logger

_log = get_logger("Config")


@dataclass
class ApplicationConfig:
    """Application-wide constants, and where this instance keeps its files.

    Only ``mainpath`` (set by :py:meth:`set_save_path`) varies per instance;
    everything else is a class-level constant.
    """

    service_name: ClassVar[str] = paths.APP_NAME
    app_name: ClassVar[str] = paths.APP_NAME
    # The Tauri identifier: the .desktop name and the key of portal grants.
    app_id: ClassVar[str] = "com.federicoizzi.Perpetua"
    version: ClassVar[str] = "1.0.0"

    ssl_path: ClassVar[str] = "ssl/"
    config_file: ClassVar[str] = paths.CONFIG_FILE
    # Overridden per instance by ``--debug``.
    config_path: ClassVar[str] = paths.CONFIG_SUBDIR

    server_key: ClassVar[str] = "server"
    client_key: ClassVar[str] = "client"

    # Data exchange params
    max_chunk_size: ClassVar[int] = 1024  # 1 KB
    max_delay_tolerance: ClassVar[float] = 0.1
    auto_chunk: ClassVar[bool] = True

    DEFAULT_HOST: ClassVar[str] = "0.0.0.0"
    DEFAULT_PORT: ClassVar[int] = 55655
    DEFAULT_DAEMON_PORT: ClassVar[int] = DEFAULT_PORT - 3
    DEFAULT_HEARTBEAT_INTERVAL: ClassVar[int] = 1
    DEFAULT_LOG_LEVEL: ClassVar[int] = Logger.INFO

    DEFAULT_UNIX_SOCK_NAME: ClassVar[str] = f"{service_name.lower()}_daemon.sock"
    # None logs to the terminal only (``--log-terminal``).
    DEFAULT_LOG_FILE: ClassVar[str | None] = paths.LOG_FILE

    mainpath: str = ""  # Explicit save path; empty means the per-OS default
    auto_init: bool = field(default=True, repr=False)

    def __post_init__(self):
        """Create the config file with defaults if missing and auto_init is set."""
        if self.auto_init:
            self.init_config_file()

    @property
    def main_path(self) -> str:
        return self.mainpath or self.get_main_path()

    def set_save_path(self, path: str) -> None:
        """Keep this instance's files under *path* (``--config-dir``, tests)."""
        os.makedirs(path, exist_ok=True)
        self.mainpath = path

    def get_save_path(self) -> str:
        return self.main_path

    def get_config_dir(self) -> str:
        return os.path.join(self.get_save_path(), self.config_path)

    def get_config_file(self) -> str:
        return os.path.join(self.get_config_dir(), self.config_file)

    def get_certificate_path(self) -> str:
        return os.path.join(self.get_config_dir(), self.ssl_path)

    @classmethod
    def get_main_path(cls) -> str:
        """The per-OS directory holding ``config.json`` and the device identity."""
        return paths.main_dir()

    def get_state_path(self) -> str:
        """Return the directory for log files and the daemon endpoint file.

        Honours an explicit ``set_save_path`` so a daemon started with
        ``--config-dir`` - and every test daemon - keeps its runtime files to
        itself. It used to be a classmethod resolving to the *production*
        location regardless: running the test suite rewrote the real endpoint
        file with a test socket path, which pointed a live GUI at a socket
        that kept appearing and vanishing.

        On Linux the default is ``$XDG_STATE_HOME/perpetua`` (default
        ``~/.local/state/perpetua``); on macOS/Windows it folds back to
        :py:meth:`get_main_path` so existing layouts are unchanged.
        """
        return self.mainpath or self.get_default_state_path()

    @classmethod
    def get_default_state_path(cls) -> str:
        """The state directory for a config with no explicit save path."""
        return paths.default_state_dir()

    @classmethod
    def get_runtime_path(cls) -> str:
        """The directory for ephemeral runtime files (unix socket, PID file)."""
        return paths.runtime_dir()

    @classmethod
    def set_log_file(cls, log_file: str | None) -> None:
        cls.DEFAULT_LOG_FILE = log_file

    def get_default_log_file(self) -> str | None:
        """Log file path, under this config's own state directory.

        Instance-aware for the same reason as :py:meth:`get_state_path`: the
        test suite was appending to the user's production daemon.log, which
        made the real log unreadable for diagnosis.
        """
        if self.DEFAULT_LOG_FILE is None:
            return None
        return os.path.join(self.get_state_path(), self.DEFAULT_LOG_FILE)

    def init_config_file(self) -> bool:
        """Create the config file with default server and client sections.

        Returns:
            True if the file was created, False if it already existed or
            could not be written.
        """
        # The sections import this module for their defaults.
        from config.client import ClientConfig
        from config.server import ServerConfig

        config_file = self.get_config_file()
        if os.path.exists(config_file):
            return False

        default_config = {
            self.server_key: ServerConfig(self).to_dict(),
            self.client_key: ClientConfig(self).to_dict(),
        }
        try:
            with file_lock(config_file):
                if os.path.exists(config_file):
                    return False
                write_document(config_file, default_config)
            return True
        except Exception as e:
            _log.error("Cannot create config file", path=config_file, error=str(e))
            return False
