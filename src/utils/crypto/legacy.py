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

"""Files of the certificate scheme used before device identities."""

import os
from pathlib import Path

LEGACY_DIR = "legacy"

# CA, signed leaves and the per-server mapping of the old scheme.
_LEGACY_PATTERNS = (
    "ca.crt",
    "ca.key",
    "ca_*.crt",
    "server.crt",
    "server.key",
    "client.crt",
    "client.key",
    "cert_mapping.json",
)


def archive_legacy_files(cert_dir: str | Path) -> list[str]:
    """Move the old scheme's files to ``legacy/`` and return their names.

    They are kept, not deleted, so going back to an older version still works.
    """
    cert_dir = Path(cert_dir)
    moved: list[str] = []
    for pattern in _LEGACY_PATTERNS:
        for path in sorted(cert_dir.glob(pattern)):
            if not path.is_file():
                continue
            target = cert_dir / LEGACY_DIR / path.name
            target.parent.mkdir(mode=0o700, exist_ok=True)
            os.replace(path, target)
            moved.append(path.name)
    return moved
