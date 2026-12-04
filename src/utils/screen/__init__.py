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

from utils import backend_module
from typing import TYPE_CHECKING

from ._layout_check import (
    IssueKind,
    IssueState,
    Obstacle,
    Violation,
    describe_issue,
    find_violations,
    inactive_reason,
)
from ._monitor import (
    Edge,
    EdgeBinding,
    LayoutBinding,
    LayoutReconciliation,
    LayoutSlot,
    LayoutValidator,
    MonitorInfo,
    MonitorLayout,
    compute_edge_bindings,
    compute_intra_client_bindings,
    fit_placements,
    reconcile_bindings_with_client_monitors,
    resize_placement,
)

if TYPE_CHECKING:
    from ._base import Screen
else:
    # Load platform-specific mouse module
    _backend_module = backend_module(__name__)

    Screen = _backend_module.Screen
    del _backend_module

__all__ = [
    "Screen",
    "MonitorInfo",
    "MonitorLayout",
    "Edge",
    "LayoutSlot",
    "LayoutBinding",
    "LayoutValidator",
    "LayoutReconciliation",
    "reconcile_bindings_with_client_monitors",
    "EdgeBinding",
    "compute_edge_bindings",
    "compute_intra_client_bindings",
    "fit_placements",
    "resize_placement",
    "IssueKind",
    "IssueState",
    "Obstacle",
    "Violation",
    "describe_issue",
    "find_violations",
    "inactive_reason",
]
