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
"""Read and write the sections of the shared config file.

One JSON document holds one section per service. Reads go through a cache
keyed on mtime; writes replace one section under a per-file lock and land
atomically through :mod:`utils.fs`.
"""

import asyncio
import os
import threading
import time
from collections import OrderedDict
from typing import Any

import msgspec

from utils.fs import atomic_write_bytes
from utils.logging import get_logger

_log = get_logger("Config")

_encoder = msgspec.json.Encoder()
_decoder = msgspec.json.Decoder()

# Sections earlier versions wrote and nothing reads any more. Dropped on the
# next save so the file shows only settings that take effect.
_OBSOLETE_SECTIONS = ("general",)


# Module-level LRU cache for parsed config files: path -> (mtime_ns, parsed_dict).
# Every section reads the same file; without a cache each one re-parses.
# Bounded to avoid unbounded growth in long-running daemons / CI parallel runs.
_CONFIG_CACHE_MAX = 32
_config_cache: "OrderedDict[str, tuple[int, dict[str, Any]]]" = OrderedDict()
# Loads run in worker threads (asyncio.to_thread), so the LRU needs a lock.
_config_cache_lock = threading.Lock()


def _cache_get(file_path: str) -> tuple[int, dict[str, Any]] | None:
    """Return the cached entry and mark it most-recently-used."""
    with _config_cache_lock:
        entry = _config_cache.get(file_path)
        if entry is not None:
            _config_cache.move_to_end(file_path)
        return entry


def _cache_put(file_path: str, value: tuple[int, dict[str, Any]]) -> None:
    """Insert (or refresh) an entry and evict the LRU one if over capacity."""
    with _config_cache_lock:
        _config_cache[file_path] = value
        _config_cache.move_to_end(file_path)
        while len(_config_cache) > _CONFIG_CACHE_MAX:
            _config_cache.popitem(last=False)


def _get_cached_or_load_sync(file_path: str) -> dict[str, Any] | None:
    """Return the parsed config dict, hitting the cache if mtime is unchanged."""
    try:
        mtime_ns = os.stat(file_path).st_mtime_ns
    except OSError:
        return None
    cached = _cache_get(file_path)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]
    with open(file_path, "rb") as f:
        parsed = _decoder.decode(f.read())
    _cache_put(file_path, (mtime_ns, parsed))
    return parsed


def invalidate_config_cache(file_path: str | None = None) -> None:
    """Drop a cached entry (or the entire cache if file_path is None)."""
    with _config_cache_lock:
        if file_path is None:
            _config_cache.clear()
        else:
            _config_cache.pop(file_path, None)


# One lock per config file, shared by every section that writes to it. A save
# is a read-modify-write of the whole document: two sections saving at once
# would otherwise drop one another's change. A threading lock, not an asyncio
# one, so it holds across event loops and for sync callers too.
_file_locks: dict[str, threading.Lock] = {}
_file_locks_guard = threading.Lock()


def file_lock(file_path: str) -> threading.Lock:
    """The lock that serialises every write to *file_path*."""
    key = os.path.abspath(file_path)
    with _file_locks_guard:
        return _file_locks.setdefault(key, threading.Lock())


def write_document(file_path: str, document: dict[str, Any]) -> None:
    """Write the whole config document atomically. Caller holds the file lock."""
    try:
        payload = msgspec.json.format(_encoder.encode(document), indent=2)
    except (msgspec.EncodeError, TypeError) as e:
        raise ValueError(f"Failed to serialize configuration ({e})") from e
    try:
        atomic_write_bytes(file_path, payload, make_parents=True)
    except OSError as e:
        raise IOError(f"Failed to save configuration: {e}") from e
    # Drop the cached parse so the next read picks up our write even if
    # mtime granularity hasn't ticked (NFS, fast SSDs).
    invalidate_config_cache(file_path)


def _read_document_for_update(file_path: str) -> dict[str, Any]:
    """Return the document a save will update. Caller holds the file lock.

    A file that is not a JSON object is moved aside, never overwritten: the
    save starts from an empty document and the old bytes stay on disk. Any
    other read error propagates, so a file we cannot open is left alone.
    """
    try:
        with open(file_path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise IOError(f"Failed to read configuration: {e}") from e
    if not raw.strip():
        return {}
    try:
        document = _decoder.decode(raw)
    except msgspec.DecodeError:
        document = None
    if isinstance(document, dict):
        return document

    backup = f"{file_path}.corrupt-{time.time_ns()}"
    os.replace(file_path, backup)
    _log.warning("Unreadable config file moved aside", path=file_path, backup=backup)
    return {}


def _write_section(file_path: str, key: str, section: msgspec.Raw) -> None:
    """Replace one section of the config file, keeping the others."""
    with file_lock(file_path):
        document = _read_document_for_update(file_path)
        for obsolete in _OBSOLETE_SECTIONS:
            document.pop(obsolete, None)
        document[key] = section
        write_document(file_path, document)


def _read_section(file_path: str, key: str) -> dict[str, Any] | None:
    """Return one section of the config file, or None if absent or unreadable."""
    try:
        document = _get_cached_or_load_sync(file_path)
    except Exception as e:
        _log.warning("Cannot read configuration", path=file_path, error=str(e))
        return None
    if not isinstance(document, dict):
        return None
    return document.get(key) or None


class ConfigSection:
    """Load and save one section of the shared config file.

    Subclasses name their section and file and provide ``to_dict`` and
    ``from_dict``. Disk work runs off the event loop; the object itself is
    only read and updated on the caller's thread.
    """

    def to_dict(self) -> dict[str, Any]:
        raise NotImplementedError

    def from_dict(self, data: dict[str, Any]) -> None:
        raise NotImplementedError

    def _section_key(self) -> str:
        raise NotImplementedError

    def _section_file(self) -> str:
        raise NotImplementedError

    def _apply_section(self, file_path: str, data: dict[str, Any] | None) -> bool:
        if not data:
            return False
        try:
            self.from_dict(data)
        except Exception as e:
            _log.warning("Cannot apply configuration", path=file_path, error=str(e))
            return False
        return True

    def sync_load(self, file_path: str | None = None) -> bool:
        """Load this section from *file_path* (default: the config file).

        Returns:
            True if the section was found and applied, False otherwise.
        """
        file_path = file_path or self._section_file()
        return self._apply_section(
            file_path, _read_section(file_path, self._section_key())
        )

    async def load(self, file_path: str | None = None) -> bool:
        """Async variant of :py:meth:`sync_load`."""
        file_path = file_path or self._section_file()
        data = await asyncio.to_thread(_read_section, file_path, self._section_key())
        return self._apply_section(file_path, data)

    async def save(self, file_path: str | None = None) -> None:
        """Write this section to *file_path*, keeping the other sections.

        Raises:
            ValueError: the section cannot be serialized.
            IOError: the file cannot be read or written.
        """
        file_path = file_path or self._section_file()
        # Encode here, on the caller's thread: the dict may share state the
        # caller keeps mutating. Only the disk work moves to a thread.
        try:
            section = msgspec.Raw(_encoder.encode(self.to_dict()))
        except Exception as e:
            raise ValueError(f"Failed to serialize configuration ({e})") from e
        await asyncio.to_thread(_write_section, file_path, self._section_key(), section)
