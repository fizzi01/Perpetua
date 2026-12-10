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
"""Where the application keeps its files on each OS.

- macOS: ``~/Library/Caches/Perpetua``
- Windows: ``%LOCALAPPDATA%\\Perpetua``
- Linux: the XDG dirs (``$XDG_CONFIG_HOME/perpetua`` for config,
  ``$XDG_STATE_HOME/perpetua`` for logs, ``$XDG_RUNTIME_DIR/perpetua`` for the
  socket). A legacy ``~/.perpetua`` tree is moved there on first use.
"""

import os
import shutil
import sys

APP_NAME = "Perpetua"
CONFIG_SUBDIR = "config/"
CONFIG_FILE = "config.json"
LOG_FILE = "daemon.log"

# Track whether the one-shot Linux ``~/.perpetua`` -> XDG migration has been
# attempted in this process. It is idempotent (no-op when source is absent or
# destination already exists), but skipping the disk check after the first call
# avoids repeated stat() in hot paths like ``main_dir``.
_legacy_linux_migration_done = False


def _linux_xdg_dirs() -> tuple[str, str, str | None]:
    """Return the XDG ``(config, state, runtime)`` directories for the app.

    The runtime entry is ``None`` when ``$XDG_RUNTIME_DIR`` is unset, which
    happens on non-systemd systems and when running outside a logind
    session; callers must fall back to the state dir in that case.
    """
    home = os.path.expanduser("~")
    app = APP_NAME.lower()

    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    state_home = os.environ.get("XDG_STATE_HOME") or os.path.join(
        home, ".local", "state"
    )
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or None

    return (
        os.path.join(config_home, app),
        os.path.join(state_home, app),
        os.path.join(runtime_dir, app) if runtime_dir else None,
    )


def migrate_legacy_linux_layout(new_config_dir: str, state_dir: str) -> None:
    """Move ``~/.perpetua/`` contents into the XDG dirs once.

    Idempotent and best-effort: any failure is reported via ``print`` (the
    structured logger is not initialised yet at this point) and leaves the
    legacy directory in place so the user can recover manually.
    """
    global _legacy_linux_migration_done
    if _legacy_linux_migration_done:
        return
    _legacy_linux_migration_done = True

    legacy = os.path.join(os.path.expanduser("~"), f".{APP_NAME.lower()}")
    if not os.path.isdir(legacy):
        return
    # If the new config dir already exists with a config file, assume
    # migration already happened (or the user intentionally created the
    # new layout) and leave the legacy tree untouched.
    if os.path.exists(os.path.join(new_config_dir, CONFIG_SUBDIR, CONFIG_FILE)):
        return

    try:
        legacy_config = os.path.join(legacy, "config")
        if os.path.isdir(legacy_config):
            os.makedirs(new_config_dir, exist_ok=True)
            dest = os.path.join(new_config_dir, "config")
            if not os.path.exists(dest):
                shutil.move(legacy_config, dest)

        legacy_log = os.path.join(legacy, LOG_FILE)
        if os.path.isfile(legacy_log):
            os.makedirs(state_dir, exist_ok=True)
            dest_log = os.path.join(state_dir, os.path.basename(legacy_log))
            if not os.path.exists(dest_log):
                shutil.move(legacy_log, dest_log)

        # Drop the legacy directory if nothing of value remains. Stale
        # ``runtime/`` files are recreated on the next bind so we can
        # discard them.
        stale_runtime = os.path.join(legacy, "runtime")
        if os.path.isdir(stale_runtime):
            shutil.rmtree(stale_runtime, ignore_errors=True)
        try:
            os.rmdir(legacy)
        except OSError:
            # Non-empty (user-added files): leave it.
            pass
    except Exception as e:  # pragma: no cover - best-effort migration
        print(f"Warning: failed to migrate legacy Perpetua config from {legacy}: {e}")


def main_dir() -> str:
    """Return the directory holding ``config.json`` and the device identity.

    On Linux this is the XDG config dir (``$XDG_CONFIG_HOME/perpetua``);
    on macOS and Windows it remains the historical per-OS app cache dir.
    """
    p = sys.platform
    if p == "win32":
        base_path = os.path.join(os.path.expanduser("~"), "AppData", "Local", APP_NAME)
    elif p == "darwin":
        home = os.getenv("HOME")
        if not home:
            raise EnvironmentError("HOME environment variable not set on macOS")
        base_path = os.path.join(home, "Library", "Caches", APP_NAME)
    else:  # Linux and other XDG-following systems
        config_dir, state_dir, _ = _linux_xdg_dirs()
        migrate_legacy_linux_layout(config_dir, state_dir)
        base_path = config_dir

    os.makedirs(base_path, exist_ok=True)
    return base_path


def default_state_dir() -> str:
    """The directory for logs and the endpoint file, absent a save path."""
    if sys.platform.startswith("linux"):
        _, state_dir, _ = _linux_xdg_dirs()
        os.makedirs(state_dir, exist_ok=True)
        return state_dir
    return main_dir()


def runtime_dir() -> str:
    """Return the directory for ephemeral runtime files (unix socket).

    Prefers ``$XDG_RUNTIME_DIR/perpetua`` on Linux (tmpfs, cleaned at
    logout). Falls back to :py:func:`default_state_dir` when the env var is
    absent or the dir cannot be created, common on non-systemd installs and
    inside sandboxes.
    """
    if sys.platform.startswith("linux"):
        _, _, runtime = _linux_xdg_dirs()
        if runtime is not None:
            try:
                os.makedirs(runtime, exist_ok=True)
                return runtime
            except OSError:
                pass
        return default_state_dir()
    return main_dir()
