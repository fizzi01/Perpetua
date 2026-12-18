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

import asyncio
import os
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import Optional

from config import ApplicationConfig
from utils.cli import DaemonArguments
from utils.fs import atomic_write_text
from utils.logging import get_logger

IS_WINDOWS = sys.platform in ("win32", "cygwin")
IS_LINUX = sys.platform.startswith("linux")
COMPILED = "__compiled__" in globals()


class DaemonRunner:
    """
    Handles starting the daemon, writing PID file, logging, and graceful shutdown.
    """

    def __init__(self, args: Optional[Namespace] = None):
        self.main_path = ApplicationConfig.get_main_path()
        # PID and log files are runtime/state, not config — keep them out of
        # the XDG config dir on Linux. On macOS/Windows these helpers fold
        # back to ``main_path`` so the layout is unchanged.
        self.pid_file = Path(
            os.path.join(ApplicationConfig.get_runtime_path(), "daemon.pid")
        )
        # Honour --config-dir: a daemon told to live elsewhere must keep its
        # log there too, or it writes into the default install's log.
        app_config = ApplicationConfig(auto_init=False)
        if args and getattr(args, "config_dir", None):
            app_config.set_save_path(args.config_dir)
        log_file = app_config.get_default_log_file()
        self.log_file = Path(log_file) if log_file else None
        self._args = args
        # If --log-terminal, write logs to stdout only (no file)
        if self._args and self._args.log_terminal:
            self.log_file = None
        self._log = None

    @property
    def log(self):
        """Lazy initialization of logger."""
        if self._log is None:
            self._log = get_logger(
                self.__class__.__name__, verbose=True, log_file=self.log_file
            )
        return self._log

    def clean_log_file(self):
        """Clean up old log file if it exists."""
        if self.log_file and self.log_file.exists():
            try:
                self.log_file.unlink()
                self.log.info("Old log file removed", path=str(self.log_file))
            except Exception as e:
                self.log.warning(
                    "Failed to remove old log file",
                    path=str(self.log_file),
                    error=str(e),
                )

    def write_pid(self):
        """Write current PID to file."""
        atomic_write_text(
            self.pid_file, str(os.getpid()), mode=0o644, make_parents=True
        )

    def cleanup_pid(self):
        """Remove PID file."""
        self.pid_file.unlink(missing_ok=True)

    def run(self):
        """Run the daemon in this process."""
        from daemon import main as daemon_main

        self.clean_log_file()
        self.write_pid()
        self.log.info("Daemon loop started", pid=os.getpid())

        try:
            if IS_WINDOWS:
                import winloop as asyncloop  # ty:ignore[unresolved-import]
            else:
                import uvloop as asyncloop  # ty:ignore[unresolved-import]
            asyncloop.run(daemon_main())
        except ImportError:
            asyncio.run(daemon_main())
        except Exception:
            self.log.exception("Daemon failed")
            self.cleanup_pid()
            sys.exit(1)
        finally:
            try:
                self.log.info("Daemon loop stopped", pid=os.getpid())
                self.cleanup_pid()
            except Exception as e:
                print(e)


def _enable_dpi_awareness():
    """Make Windows report physical pixels. Without this, monitors with
    scaling > 100% are reported with logical sizes while the mouse hook
    delivers physical coordinates, so the layout overlaps."""
    import ctypes

    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


def _run_udev_setup() -> int:
    """Handle ``--install-udev-rules``: one-shot setup, no daemon, no GUI."""
    if not IS_LINUX:
        print("--install-udev-rules is only supported on Linux", file=sys.stderr)
        return 2

    from utils.permissions._linux import install_udev_rules

    # On a terminal the sudo fallback is legitimate.
    ok, detail = install_udev_rules(interactive=True)
    print(detail, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def main():
    parser = ArgumentParser(description="Perpetua Daemon")
    DaemonArguments(parent=parser)
    args = parser.parse_args()

    if args.install_udev_rules:
        sys.exit(_run_udev_setup())

    if IS_WINDOWS:
        _enable_dpi_awareness()

    from utils.screen import Screen

    Screen.hide_icon()

    daemon = None
    try:
        daemon = DaemonRunner(args=args)
        # Permission handling lives in the daemon now: it binds the command
        # socket first (so the GUI always connects) and drives the guided
        # permission flow over IPC. Blocking here would prevent the socket
        # from ever coming up when a permission is missing.
        daemon.run()
    except KeyboardInterrupt:
        print("Interrupted")
        sys.exit(130)
    except Exception:
        import traceback

        print(f"Fatal error: {traceback.format_exc()}")
        sys.exit(1)

    sys.exit(0)


if __name__ == "__main__":
    main()
