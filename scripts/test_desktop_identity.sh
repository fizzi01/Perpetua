#!/usr/bin/env bash
#
# Every Linux package must install its desktop entry under the app id
# (Tauri's identifier, com.federicoizzi.Perpetua). The XDG portal Registry
# accepts that id only if such an entry exists, and a Wayland client keeps
# its remote-control consent across restarts only when the id is registered.
#
# Builds the real .deb (make_deb.sh) and .rpm (make_rpm.sh) around a stub
# daemon bundle, runs the AUR PKGBUILD's package() on a stub AppImage laid out
# like make_appimage.sh's, installs each payload into Ubuntu 26.04 and checks:
# the entry's name and StartupWMClass, AppStream's launchable, that GLib
# resolves the entry, and that the real xdg-desktop-portal Registry accepts
# the id.
#
# Needs: docker. Read-only against the working tree.
#
# Usage:
#   scripts/test_desktop_identity.sh [--keep]
#
# Exit status: 0 if every assertion passed, 1 otherwise.
#
set -euo pipefail

KEEP=0
while [ $# -gt 0 ]; do
  case "$1" in
    --keep) KEEP=1; shift ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) echo "error: unknown flag $1" >&2; exit 2 ;;
  esac
done

[ -f "pyproject.toml" ] || { echo "error: run from the project root" >&2; exit 1; }
command -v docker >/dev/null || { echo "error: docker not available" >&2; exit 1; }

APP_ID="$(grep -m1 '"identifier"' src-gui/src-tauri/tauri.conf.json |
          sed -E 's/.*"identifier"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/')"
[ -n "$APP_ID" ] || { echo "error: no identifier in tauri.conf.json" >&2; exit 1; }

OUT="$(mktemp -d)"
[ "$KEEP" -eq 1 ] && echo "keeping $OUT" || trap 'rm -rf "$OUT"' EXIT

# Only what the packagers read: copying the whole tree drags in .venv,
# node_modules and cargo's target dir.
PKG_INPUTS='src="$1"; dst="$2"; mkdir -p "$dst/src-gui/src-tauri/icons"
cp "$src/pyproject.toml" "$src/CHANGELOG.md" "$dst/"
cp -a "$src/scripts" "$dst/scripts"
cp "$src/src-gui/src-tauri/tauri.conf.json" "$dst/src-gui/src-tauri/"
cp "$src/src-gui/src-tauri/icons/icon.png" "$dst/src-gui/src-tauri/icons/"'

# A stub daemon bundle where the build would put it: the packagers only copy it.
STUB='mkdir -p "$1" && printf "#!/bin/sh\nexit 0\n" > "$1/Perpetua" && chmod 755 "$1/Perpetua"'

echo "==> building the .deb (ubuntu:26.04)"
docker run --rm -e STUB="$STUB" -e PKG_INPUTS="$PKG_INPUTS" -v "$PWD:/src:ro" -v "$OUT:/out" ubuntu:26.04 bash -euc '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends \
    dpkg-dev fakeroot >/dev/null
  sh -c "$PKG_INPUTS" _ /src /work && cd /work
  target="$(dpkg --print-architecture | sed "s/amd64/x86_64/;s/arm64/aarch64/")-unknown-linux-gnu"
  sh -c "$STUB" _ ".build/$target/release/Perpetua.dist"
  bash scripts/make_deb.sh >/tmp/deb.log 2>&1 || { tail -40 /tmp/deb.log; exit 1; }
  cp .build/*.deb /out/perpetua.deb'

echo "==> building the .rpm (fedora:42)"
docker run --rm -e STUB="$STUB" -e PKG_INPUTS="$PKG_INPUTS" -v "$PWD:/src:ro" -v "$OUT:/out" fedora:42 bash -euc '
  dnf -y -q install rpm-build >/dev/null
  sh -c "$PKG_INPUTS" _ /src /work && cd /work
  target="$(uname -m)-unknown-linux-gnu"
  sh -c "$STUB" _ ".build/$target/release/Perpetua.dist"
  bash scripts/make_rpm.sh >/tmp/rpm.log 2>&1 || { tail -40 /tmp/rpm.log; exit 1; }
  cp "$(find .build/rpmbuild/RPMS -name "*.rpm" | head -1)" /out/perpetua.rpm'

echo "==> checking each payload against the real portal (ubuntu:26.04)"
cat > "$OUT/check.sh" <<'CHECK'
set -uo pipefail
APP_ID="$1"
fails=0
check() {  # name, command
  if bash -c "$2" >/dev/null 2>&1; then echo "  ok    $1"; else echo "  FAIL  $1"; fails=$((fails+1)); fi
}

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null
apt-get install -y -qq --no-install-recommends xdg-desktop-portal dbus dbus-daemon \
  libglib2.0-bin python3-gi gir1.2-glib-2.0 rpm2cpio cpio appstream >/dev/null

install_payload() {  # kind -> unpacks into / (no maintainer scripts: udev is not the point)
  # Each payload on a clean slate, so none passes on another's leftovers.
  rm -rf /opt/Perpetua /usr/bin/perpetua /usr/share/applications/* /usr/share/metainfo/* \
         /usr/share/pixmaps/perpetua.png /usr/lib/systemd/user/perpetua-daemon.service
  case "$1" in
    deb) dpkg-deb -x /out/perpetua.deb / ;;
    rpm) (cd / && rpm2cpio /out/perpetua.rpm | cpio -idm --quiet) ;;
    aur) cp -a /out/aur/pkg/. / ;;
  esac
}

for kind in deb rpm aur; do
  echo "-- $kind"
  install_payload "$kind"
  entry="/usr/share/applications/${APP_ID}.desktop"
  check "entry is named after the app id" "test -f '$entry'"
  check "no entry under the old name" "! test -e /usr/share/applications/perpetua.desktop"
  check "StartupWMClass is the app id" "grep -qx 'StartupWMClass=${APP_ID}' '$entry'"
  metainfo="/usr/share/metainfo/${APP_ID}.metainfo.xml"
  check "AppStream metainfo is named after the app id" "test -f '$metainfo'"
  check "AppStream launchable is the entry" \
    "grep -q '<launchable type=\"desktop-id\">${APP_ID}.desktop</launchable>' '$metainfo'"
  # The AUR payload carries the stub's metainfo, not a real one.
  if [ "$kind" != aur ]; then
    check "appstreamcli accepts the metainfo" "appstreamcli validate --no-net '$metainfo'"
  fi
  # The Exec target must exist or GLib (and so the portal) ignores the entry.
  check "GLib resolves the entry" \
    "python3 -c 'import gi,sys; from gi.repository import Gio; sys.exit(Gio.DesktopAppInfo.new(\"${APP_ID}.desktop\") is None)'"
  check "the portal Registry accepts the app id" \
    "XDG_CURRENT_DESKTOP=test dbus-run-session -- gdbus call --session \
       -d org.freedesktop.portal.Desktop -o /org/freedesktop/portal/desktop \
       -m org.freedesktop.host.portal.Registry.Register '${APP_ID}' '{}'"
done
echo "$fails failure(s)"
exit $((fails > 0))
CHECK

echo "==> running the AUR package() on a stub AppImage"
# The stub mirrors make_appimage.sh's root entry; fail if that ever moves.
grep -q 'cat > "$APPDIR/${APP_ID}.desktop"' scripts/make_appimage.sh || {
  echo "FAIL  make_appimage.sh no longer writes \${APP_ID}.desktop at the AppDir root"; exit 1; }
grep -q 'cat > "$APPDIR/usr/share/metainfo/${APP_ID}.appdata.xml"' scripts/make_appimage.sh || {
  echo "FAIL  make_appimage.sh no longer writes \${APP_ID}.appdata.xml"; exit 1; }
cat > "$OUT/aur.sh" <<'AUR'
set -euo pipefail
APP_ID="$1"
srcdir=/out/aur/src pkgdir=/out/aur/pkg CARCH="$(uname -m)"
mkdir -p "$srcdir" "$pkgdir"
source /src/scripts/aur/PKGBUILD
# Lays out squashfs-root the way make_appimage.sh does.
cat > "$srcdir/Perpetua-${pkgver}-${CARCH}.AppImage" <<STUB
#!/bin/sh
r=squashfs-root
mkdir -p \$r/usr/lib/Perpetua \$r/usr/share/icons/hicolor/256x256/apps \$r/usr/share/metainfo
printf '#!/bin/sh\nexit 0\n' > \$r/usr/lib/Perpetua/Perpetua
touch \$r/usr/share/icons/hicolor/256x256/apps/perpetua.png
printf '[Desktop Entry]\nType=Application\nName=Perpetua\nExec=perpetua\nIcon=perpetua\nStartupWMClass=${APP_ID}\n' > \$r/${APP_ID}.desktop
printf '<component><launchable type="desktop-id">${APP_ID}.desktop</launchable></component>\n' > \$r/usr/share/metainfo/${APP_ID}.appdata.xml
STUB
cd "$srcdir"
package
AUR
docker run --rm -v "$PWD:/src:ro" -v "$OUT:/out" ubuntu:26.04 bash /out/aur.sh "$APP_ID"

docker run --rm -v "$OUT:/out" ubuntu:26.04 bash /out/check.sh "$APP_ID"
