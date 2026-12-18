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
"""One client monitor placed in the server's workspace."""

from dataclasses import dataclass, replace

from model.geometry import BoxMixin


@dataclass(frozen=True)
class Placement(BoxMixin):
    """One client monitor placed in the server's workspace.

    Field names match the config file and the GUI (MonitorPlacement).
    """

    client_monitor_id: int
    workspace_x: int
    workspace_y: int
    width: int
    height: int

    min_x = property(lambda self: self.workspace_x)
    min_y = property(lambda self: self.workspace_y)
    max_x = property(lambda self: self.workspace_x + self.width)
    max_y = property(lambda self: self.workspace_y + self.height)

    def moved(self, dx: int, dy: int) -> "Placement":
        return replace(
            self, workspace_x=self.workspace_x + dx, workspace_y=self.workspace_y + dy
        )

    def to_dict(self) -> dict:
        return {
            "client_monitor_id": self.client_monitor_id,
            "workspace_x": self.workspace_x,
            "workspace_y": self.workspace_y,
            "width": self.width,
            "height": self.height,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Placement":
        """Parse a stored or GUI placement; raises ValueError on a bad one."""
        try:
            p = cls(
                int(data["client_monitor_id"]),
                int(data.get("workspace_x", 0)),
                int(data.get("workspace_y", 0)),
                int(data["width"]),
                int(data["height"]),
            )
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"Invalid placement {data!r}: {e}") from None
        if p.width <= 0 or p.height <= 0:
            raise ValueError(f"Placement has non-positive size: {data!r}")
        return p

    @classmethod
    def coerce(cls, value: "Placement | dict") -> "Placement":
        return value if isinstance(value, cls) else cls.from_dict(value)
