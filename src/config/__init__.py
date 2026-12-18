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
"""Configuration: one JSON file with a section per service.

``ApplicationConfig`` holds the constants and the directories; ``ServerConfig``
and ``ClientConfig`` each load and save their own section of the file.
"""

from config.application import ApplicationConfig
from config.client import ClientConfig, ServerInfo
from config.server import ServerConfig
from config.store import invalidate_config_cache

__all__ = [
    "ApplicationConfig",
    "ClientConfig",
    "ServerConfig",
    "ServerInfo",
    "invalidate_config_cache",
]
