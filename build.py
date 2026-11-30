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

import argparse
import os
import shutil
import subprocess
import sys
import platform
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent / "src"))
from utils.logging import get_logger
from config import ApplicationConfig

GUI_EXECUTABLE = ApplicationConfig.app_name.lower()
DAEMON_EXECUTABLE = f"_{GUI_EXECUTABLE}"
APP_NAME = ApplicationConfig.app_name


class Builder:
    def __init__(
        self,
        project_root: Path,
        skip_gui: bool = False,
        skip_daemon: bool = False,
        clean: bool = False,
        release: bool = True,
        target: Optional[str] = None,
        nuitka_args: Optional[list[str]] = None,
        gui_external: bool = False,
    ):
        self.system = sys.platform
        self.is_macos = self.system == "darwin"
        self.is_windows = self.system == "win32"
        self.is_linux = self.system == "linux"

        self.project_root = project_root
        self.skip_gui = skip_gui
        self.gui_external = gui_external
        self.skip_daemon = skip_daemon
        self.clean = clean
        self.release = release
        self.target = target
        if not self.target:
            self.target = self.architecture.lower()

        self.nuitka_args = nuitka_args or []
        self.log = get_logger("build", verbose=True)

        self.gui_dir = project_root / "src-gui"
        self.build_type = "release" if release else "debug"
        self.icons_dir = self.gui_dir / "src-tauri" / "icons"

        parsed_target = self.parse_target(gui=True)
        if parsed_target:
            self.build_type = Path(parsed_target) / self.build_type

        self.tauri_target = self.gui_dir / "src-tauri" / "target" / self.build_type
        self.gui_exe = self.tauri_target / GUI_EXECUTABLE
        self.src_dir = project_root / "src"
        self.build_dir = project_root / ".build" / self.build_type

        # OS-specific adjustments
        if self.is_windows:
            self.gui_exe = self.gui_exe.with_suffix(".exe")

        if self.is_macos:
            self.icons_dir /= "macos"

        self._version = self._get_version()

    @property
    def version(self):
        return self._version

    @property
    def architecture(self) -> str:
        return platform.machine()

    def parse_target(self, gui: bool) -> Optional[str]:
        """
        Maps the user-specified target architecture to the appropriate target.
        Returns None if no target is specified.
        """
        target_map = {
            "darwin": {
                "x86_64": "x86_64-apple-darwin",
                "aarch64": "aarch64-apple-darwin",
                "arm64": "aarch64-apple-darwin",
                "i686": "i686-apple-darwin",
            },
            "win32": {
                "amd64": "x86_64-pc-windows-msvc",
                "x86_64": "x86_64-pc-windows-msvc",
                "aarch64": "aarch64-pc-windows-msvc",
                "arm64": "aarch64-pc-windows-msvc",
                "i686": "i686-pc-windows-msvc",
            },
            "linux": {
                "x86_64": "x86_64-unknown-linux-gnu",
                "amd64": "x86_64-unknown-linux-gnu",
                "aarch64": "aarch64-unknown-linux-gnu",
                "arm64": "aarch64-unknown-linux-gnu",
                "i686": "i686-unknown-linux-gnu",
            },
        }

        platform_map = target_map.get(self.system, {})
        return platform_map.get(self.target)

    @staticmethod
    def _get_version():
        import tomllib

        pyproject_path = Path(__file__).parent / "pyproject.toml"
        with open(pyproject_path, "rb") as f:
            pyproject_data = tomllib.load(f)
        return pyproject_data["project"]["version"]

    def _run(
        self, cmd: list[str], cwd: Optional[Path] = None, print_cmd: bool = True
    ) -> subprocess.CompletedProcess:
        cwd = cwd or self.project_root
        if print_cmd:
            self.log.debug(f"$ {' '.join(cmd)}")
        return subprocess.run(
            cmd,
            cwd=cwd,
            check=True,
            capture_output=False,
            shell=self.is_windows,
            text=True,
        )

    def _clean(self):
        self.log.info("Cleaning build artifacts")

        if self.build_dir.exists():
            self.log.debug(f"Removing {self.build_dir}")
            shutil.rmtree(self.build_dir)

        gui_dist = self.gui_dir / "dist"
        if gui_dist.exists():
            self.log.debug(f"Removing {gui_dist}")
            shutil.rmtree(gui_dist)

        if self.tauri_target.exists():
            response = input("Remove Tauri target? [y/N]: ")
            if response.lower() == "y":
                shutil.rmtree(self.tauri_target)

    def _build_gui(self) -> int:
        if self.skip_gui:
            return 0

        self.log.info("Building GUI")

        try:
            subprocess.run(
                ["npm", "--version"],
                shell=self.is_windows,
                check=True,
                capture_output=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            self.log.error("npm not found")
            return 1

        try:
            subprocess.run(
                ["cargo", "--version"],
                shell=self.is_windows,
                check=True,
                capture_output=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            self.log.error("cargo not found")
            return 1

        self._run(["npm", "install"], cwd=self.gui_dir)

        # Check if tauri is installed
        try:
            subprocess.run(
                ["cargo", "tauri", "--version"],
                shell=self.is_windows,
                check=True,
                capture_output=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            self.log.info("Installing Tauri CLI")
            res = self._run(
                ["cargo", "install", "tauri-cli", "--version", "^2.0.0", "--locked"],
                cwd=self.gui_dir,
            )
            if res.returncode != 0:
                self.log.error("Failed to install Tauri CLI")
                return res.returncode

        build_cmd = ["cargo", "tauri", "build"]
        if not self.release:
            build_cmd.append("--debug")

        target = self.parse_target(gui=True)
        if target:
            build_cmd.extend(["--target", target])

        return self._run(build_cmd, cwd=self.gui_dir).returncode

    def _clean_gui_artifacts(self):
        self.log.info("Cleaning GUI build artifacts")

        artifacts = self.tauri_target / "bundle"
        if artifacts.exists():
            self.log.debug(f"Removing {artifacts}")
            shutil.rmtree(artifacts)

    def _clean_data_files(self):
        try:
            output_exe = self.build_dir / self.gui_exe.name
            if output_exe.exists():
                output_exe.unlink()
        except Exception as e:
            self.log.error(f"Failed to clean data files: {e}")
            return 1
        return 0

    def _copy_data_files(self):
        try:
            output_exe = self.build_dir / self.gui_exe.name
            output_exe.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.gui_exe, output_exe)
            shutil.copystat(self.gui_exe, output_exe)
        except Exception as e:
            self.log.error(f"Failed to copy data files: {e}")
            return 1
        return 0

    def _build_daemon(self) -> int:
        if self.skip_daemon:
            return 0

        self.log.info("Building daemon")

        try:
            subprocess.run(
                [sys.executable, "-m", "nuitka", "--version"],
                check=True,
                capture_output=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            self.log.info("Installing Nuitka")
            res = subprocess.run(
                [sys.executable, "-m", "pip", "install", "nuitka"], check=True
            )
            if res.returncode != 0:
                self.log.error("Failed to install Nuitka")
                return res.returncode

        launcher_py = self.project_root / "src" / "launcher.py"
        output_exe = self.gui_exe

        # Check that the GUI executable exists
        if not output_exe.exists() and (self.gui_external or not self.skip_gui):
            # Try to copy data files
            self.log.error("GUI executable not found, build GUI first")
            return -1

        nuitka_cmd = [
            sys.executable,
            "-m",
            "nuitka",
            f"--product-name={APP_NAME}",
            f"--file-version={self.version}",
            f"--product-version={self.version}",
            f"--output-dir={self.build_dir}",
            f"--output-filename={APP_NAME}",
            f"--output-folder-name={APP_NAME}",
            "--include-package=utils",
            "--include-package=input",
            "--python-flag=no_docstrings",
            "--no-prefer-source-code",
        ]

        if not self.skip_gui or self.gui_external:
            nuitka_cmd.append(f"--include-data-files={output_exe}=_{self.gui_exe.name}")

        if self.is_macos:
            nuitka_cmd.extend(
                [
                    "--macos-create-app-bundle",
                    f"--macos-app-version={self.version}",
                    "--macos-prohibit-multiple-instances",
                    # Pinned to Tauri's identifier by test_portal_identity.
                    f"--macos-signed-app-name={ApplicationConfig.app_id}",
                    f"--macos-app-name={APP_NAME}",
                    f"--macos-app-icon={self.icons_dir / 'icon.icns'}",
                    "--macos-app-mode=gui",
                ]
            )

        if self.is_windows:
            nuitka_cmd.extend(
                [
                    "--standalone",
                    "--windows-console-mode=attach",
                    f"--windows-icon-from-ico={self.icons_dir / 'icon.ico'}",
                ]
            )

        if self.is_linux:
            nuitka_cmd.extend(
                [
                    "--standalone",
                    "--include-package-data=wayland",
                    f"--linux-icon={self.icons_dir / 'icon.png'}",
                ]
            )

        nuitka_cmd.extend(self.nuitka_args)
        nuitka_cmd.append(str(launcher_py))
        return self._run(nuitka_cmd, cwd=self.src_dir, print_cmd=False).returncode

    def _get_executables_dir(self) -> Path:
        """Return the directory where both executables must live side-by-side."""
        if self.is_macos:
            return self.build_dir / f"{APP_NAME}.app" / "Contents" / "MacOS"
        else:
            # Windows/Linux standalone folder produced by Nuitka
            return self.build_dir / f"{APP_NAME}.dist"

    def _swap_executables(self) -> int:
        """
        After Nuitka builds the bundle with the daemon named ``Perpetua``,
        rename it to ``_perpetua`` and copy the GUI binary as ``Perpetua``.
        """
        exe_dir = self._get_executables_dir()

        ext = ".exe" if self.is_windows else ""
        nuitka_exe = exe_dir / f"{APP_NAME}{ext}"
        daemon_dst = exe_dir / f"{DAEMON_EXECUTABLE}{ext}"
        gui_dst = exe_dir / f"{APP_NAME}{ext}"
        tmp = exe_dir / f"{APP_NAME}_tmp{ext}"

        if not nuitka_exe.exists():
            self.log.error(f"Nuitka executable not found, cannot swap: {nuitka_exe}")
            return 1

        if not self.gui_exe.exists():
            self.log.error(f"GUI executable not found, build GUI first: {self.gui_exe}")
            return 1

        nuitka_exe.rename(tmp)
        daemon_dst.rename(nuitka_exe)
        tmp.rename(daemon_dst)

        # Ensure executable permission on Unix
        if not self.is_windows:
            gui_dst.chmod(gui_dst.stat().st_mode | 0o111)
            daemon_dst.chmod(daemon_dst.stat().st_mode | 0o111)

        return 0

    def _sign_bundle(self):
        if not self.is_macos:
            return

        # Signing identity resolution: the ``PERPETUA_MACOS_SIGN_IDENTITY`` env
        # var carries the certificate common-name (a self-signed keychain cert
        # locally / in CI). When unset we fall back to a proper ad-hoc signature
        # (``-``) so local/debug builds without a cert stay reproducible. We must
        # NOT pass ``APP_NAME`` here: codesign would treat it as a keychain
        # identity lookup and silently sign with whatever (or nothing) matches.
        #
        # Ad-hoc is forbidden for *release* builds: an ad-hoc signature has no
        # certificate, so macOS TCC binds Accessibility grants to the binary's
        # cdhash (which changes every build) and users must re-grant permissions
        # on every new version. Fail loudly rather than ship a broken release.
        identity = os.environ.get("PERPETUA_MACOS_SIGN_IDENTITY") or "-"
        ad_hoc = identity == "-"
        if ad_hoc and self.release:
            raise RuntimeError(
                "No signing identity for release build "
                "(PERPETUA_MACOS_SIGN_IDENTITY unset); refusing to sign ad-hoc"
            )
        self.log.info(
            "Signing macOS app bundle",
            identity="ad-hoc" if ad_hoc else identity,
        )

        app_bundle = self.build_dir / f"{APP_NAME}.app"
        if not app_bundle.is_dir():
            self.log.error(f"App bundle not found, cannot sign: {app_bundle}")
            return

        # Nuitka ad-hoc-signs the bundle during build, but ``_swap_executables``
        # renames binaries afterwards (invalidating those seals) and, crucially,
        # signing only the two executables would leave the ~100 nested Mach-O
        # libraries (all the ``.so``/``.dylib`` and ``Contents/MacOS/Python``)
        # unsigned. So we re-sign *every* nested Mach-O (and any embedded
        # ``.app``/``.framework``) explicitly, then the outer bundle last.
        # ``--deep`` is deprecated for distribution signing, so we drive the
        # coverage and order ourselves.
        signables = self._iter_signables(app_bundle)

        # The two top-level executables (``_perpetua`` daemon + ``Perpetua`` GUI
        # main executable) load all the nested ``.so`` libraries, so they must
        # be signed *after* those libraries — sign them last, right before the
        # outer bundle. Pull them out of the depth-sorted set so the tiebreak
        # can't reorder them ahead of the libraries.
        macos_dir = app_bundle / "Contents" / "MacOS"
        main_execs = [
            p
            for p in (macos_dir / DAEMON_EXECUTABLE, macos_dir / APP_NAME)
            if p.exists()
        ]
        signables = [p for p in signables if p not in main_execs]

        # Sign deepest-first: a file must be signed before the subfolders in the
        # same folder, and embedded code containers (``.framework``/``.app``)
        # before the library that encloses them — otherwise codesign fails with
        # "In subcomponent: .../Helpers/....app". Sorting by path depth
        # (descending), reverse-lexical as tiebreak, guarantees this. A plain
        # reverse-lexical sort does not (see beeware/briefcase#1891).
        signables.sort(key=lambda p: (len(p.parts), str(p)), reverse=True)

        # Libraries first, then the two executables that depend on them.
        for target in [*signables, *main_execs]:
            self._run(["codesign", "--force", "--sign", identity, str(target)])

        # Bundle last: seals the (now-signed) contents into CodeResources.
        self._run(["codesign", "--force", "--sign", identity, str(app_bundle)])

        self._verify_signature(app_bundle)

    def _iter_signables(self, app_bundle: Path) -> list[Path]:
        """Collect every Mach-O binary and embedded code container to sign.

        Mach-O files are detected with ``file`` (matches the ``Mach-O`` marker
        in its output) rather than by extension, so extension-less binaries
        (``Contents/MacOS/Python``) and any future ``.so`` Nuitka adds are
        covered. ``.app``/``.framework`` directories are included as embedded
        code containers (none in the current Nuitka layout, but kept as
        insurance should wx/Qt ship frameworks).
        """
        signables: list[Path] = []
        contents = app_bundle / "Contents"
        for path in contents.rglob("*"):
            if path.is_symlink():
                continue
            if path.is_dir():
                if path.suffix in (".app", ".framework"):
                    signables.append(path)
                continue
            if self._is_macho(path):
                signables.append(path)
        return signables

    def _is_macho(self, path: Path) -> bool:
        try:
            result = subprocess.run(
                ["file", "--brief", str(path)],
                check=True,
                capture_output=True,
                text=True,
            )
        except (subprocess.CalledProcessError, OSError):
            return False
        return "Mach-O" in result.stdout

    def _verify_signature(self, app_bundle: Path):
        # Hard verification: fail the build if the signature is broken.
        self._run(
            [
                "codesign",
                "--verify",
                "--deep",
                "--strict",
                "--verbose=2",
                str(app_bundle),
            ]
        )
        # Informational: log the effective identity/authority chain.
        self._run(["codesign", "-dvvv", str(app_bundle)])
        # Gatekeeper assessment. With a self-signed (non-notarized) cert this is
        # EXPECTED to be rejected, so it must not fail the build — just surface
        # it. See the Gatekeeper note in the release docs.
        result = subprocess.run(
            ["spctl", "-a", "-vv", str(app_bundle)],
            cwd=self.project_root,
            check=False,
            capture_output=False,
            text=True,
        )
        if result.returncode != 0:
            self.log.warning(
                "Gatekeeper assessment rejected the bundle (expected without "
                "Apple notarization); users must right-click > Open or clear the "
                "quarantine attribute",
                returncode=result.returncode,
            )

    def _summary(self):
        build_type = "Release" if self.release else "Debug"
        self.log.info(
            f"Platform: {self.system} {self.architecture}, Build: {build_type}, Output: {self.build_dir}"
        )

        if self.build_dir.exists():
            for item in sorted(self.build_dir.iterdir()):
                if item.is_file():
                    size_mb = item.stat().st_size / (1024 * 1024)
                    self.log.info(f"  {item.name} ({size_mb:.2f} MB)")
                else:
                    # Directory size
                    total_size = sum(
                        f.stat().st_size for f in item.rglob("*") if f.is_file()
                    )
                    size_mb = total_size / (1024 * 1024)
                    self.log.info(f"  {item.name}/ ({size_mb:.2f} MB)")

    def build(self):
        try:
            self.log.info(
                f"Build started ({self.system} {self.architecture}) - Version {self.version}"
            )

            if self.clean:
                self._clean()

            if self._build_gui() != 0:
                raise RuntimeError("GUI build failed")
            if self._build_daemon() != 0:
                raise RuntimeError("Daemon build failed")
            elif not self.skip_daemon:
                if self._swap_executables() != 0:
                    raise RuntimeError("Executable swap failed")
                self._sign_bundle()
            self._summary()

            self.log.info("Build completed")

        except Exception as e:
            self.log.exception(f"Build failed: {e}")
            sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Build script")
    parser.add_argument(
        "--skip-gui", "-d", action="store_true", help="Skip GUI build (Daemon only)"
    )
    parser.add_argument(
        "--gui-external",
        action="store_true",
        help="Use external GUI build (skip GUI build)",
    )
    parser.add_argument(
        "--skip-daemon", "-g", action="store_true", help="Skip daemon build (GUI only)"
    )
    parser.add_argument("--clean", "-c", action="store_true", help="Clean before build")
    parser.add_argument("--debug", action="store_true", help="Debug build")
    parser.add_argument(
        "--target",
        type=str,
        help="Target architecture",
        choices=["x86_64", "amd64", "aarch64", "arm64", "i686"],
    )
    parser.add_argument(
        "--nuitka-args",
        "-n",
        nargs=argparse.REMAINDER,
        default=[],
        help="Extra arguments for Nuitka",
    )
    args = parser.parse_args()

    builder = Builder(
        project_root=Path(__file__).parent.resolve(),
        skip_gui=args.skip_gui,
        skip_daemon=args.skip_daemon,
        clean=args.clean,
        release=not args.debug,
        nuitka_args=args.nuitka_args,
        target=args.target,
        gui_external=args.gui_external,
    )
    builder.build()


if __name__ == "__main__":
    main()
