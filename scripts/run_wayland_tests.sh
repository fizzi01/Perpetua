#!/usr/bin/env bash
#
# Wayland portal tests in a container: the real xdg-desktop-portal frontend,
# a fake backend that plays the user (src/tests/wayland/fake_portal.py) and a
# real libeis server, with Perpetua's code on its own Python.
#
# Level 1 needs no compositor and no GPU. What it proves: the app id reaches
# the portal through the Registry, the consent is asked once and restored
# silently afterwards, refusals and unanswered dialogs end the session, the
# latest token is kept, and pointer input arrives at an EIS server.
#
# Level 2 adds a real gnome-shell, headless with one virtual monitor and no
# GPU (a system bus with a mocked logind stands in for the seat). The backend
# forwards to Mutter without dialogs, so what it proves is what the compositor
# does: injected input moves the real cursor, and the pointer hitting an edge
# is captured and its motion handed to Perpetua.
#
# Never run in GitHub CI: too heavy. Needs: docker. Read-only against the
# working tree.
#
# Usage:
#   scripts/run_wayland_tests.sh [--level 1|2] [--image IMAGE] [--rebuild] [-- PYTEST_ARGS...]
#
# Exit status: pytest's.
#
set -euo pipefail

LEVEL=1
BASE="ubuntu:26.04"
REBUILD=0
PYTEST_ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --level) LEVEL="$2"; shift 2 ;;
    --image) BASE="$2"; shift 2 ;;
    --rebuild) REBUILD=1; shift ;;
    --) shift; PYTEST_ARGS=("$@"); break ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    *) echo "error: unknown flag $1" >&2; exit 2 ;;
  esac
done

case "$LEVEL" in 1|2) ;; *) echo "error: --level is 1 or 2" >&2; exit 2 ;; esac
[ -f "pyproject.toml" ] || { echo "error: run from the project root" >&2; exit 1; }
command -v docker >/dev/null || { echo "error: docker not available" >&2; exit 1; }

# The pinned pyinputcapture, so the container tests what ships.
PIC_PIN="$(sed -n 's/.*"pyinputcapture (==\([0-9.]*\)).*/\1/p' pyproject.toml)"
[ -n "$PIC_PIN" ] || { echo "error: no pyinputcapture pin in pyproject.toml" >&2; exit 1; }

DOCKERFILE_PATH="$(mktemp)"
INNER="$(mktemp)"
trap 'rm -f "$INNER" "$DOCKERFILE_PATH"' EXIT
cat > "$DOCKERFILE_PATH" <<'DOCKERFILE'
ARG BASE
FROM ${BASE}
ARG PIC
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git dbus dbus-daemon xdg-desktop-portal \
      python3 python3-dbus python3-gi python3-pytest python3-pip \
      libei1 libeis1 gcc libc6-dev linux-libc-dev \
      gnome-shell mutter python3-dbusmock libglib2.0-bin \
 && rm -rf /var/lib/apt/lists/*
# snegg for the fake EIS server (system Python).
RUN pip install --break-system-packages --no-cache-dir "git+https://gitlab.freedesktop.org/whot/snegg"
# Perpetua's side: its own supported Python.
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh \
 && uv python install 3.12 \
 && uv venv -p 3.12 /opt/perpetua \
 && VIRTUAL_ENV=/opt/perpetua uv pip install --no-cache \
      "pyinputcapture==${PIC}" "git+https://gitlab.freedesktop.org/whot/snegg" \
      structlog msgspec aiofiles evdev pynput attrs
DOCKERFILE

# The tag follows the recipe, so an edited Dockerfile is never served stale.
RECIPE="$(cat "$DOCKERFILE_PATH" | shasum | cut -c1-12)"
TAG="perpetua-wayland-test:$(echo "$BASE" | tr ':/' '--')-pic${PIC_PIN}-${RECIPE}"
if [ "$REBUILD" -eq 1 ] || ! docker image inspect "$TAG" >/dev/null 2>&1; then
  echo "==> building $TAG"
  docker build -t "$TAG" --build-arg BASE="$BASE" --build-arg PIC="$PIC_PIN" - < "$DOCKERFILE_PATH"
fi

cat > "$INNER" <<'INNER'
set -euo pipefail
root="$(mktemp -d)"
export HOME="$root/home" XDG_RUNTIME_DIR="$root/run" XDG_CONFIG_HOME="$root/config" \
       XDG_DATA_HOME="$root/data" XDG_STATE_HOME="$root/state" XDG_CACHE_HOME="$root/cache"
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME/applications" "$XDG_STATE_HOME" "$XDG_CACHE_HOME"
mkdir -m 700 -p "$XDG_RUNTIME_DIR"

# The portal picks backends by desktop name. Level 1 answers RemoteDesktop
# only; level 2 forwards InputCapture to Mutter as well.
interfaces="org.freedesktop.impl.portal.RemoteDesktop;"
[ "$LEVEL" -ge 2 ] && interfaces="${interfaces}org.freedesktop.impl.portal.InputCapture;"
export XDG_CURRENT_DESKTOP=perpetua-test XDG_SESSION_TYPE=wayland
export XDG_DESKTOP_PORTAL_DIR="$root/portals"
mkdir -p "$XDG_DESKTOP_PORTAL_DIR"
printf '[preferred]\ndefault=perpetua-test\n' > "$XDG_DESKTOP_PORTAL_DIR/perpetua-test-portals.conf"
printf '[portal]\nDBusName=org.freedesktop.impl.portal.PerpetuaTest\nInterfaces=%s\n' "$interfaces" \
  > "$XDG_DESKTOP_PORTAL_DIR/perpetua-test.portal"

# Installed like a package does: the Registry only accepts an app id that
# names a desktop file, and GLib ignores one whose Exec is not installed.
printf '[Desktop Entry]\nType=Application\nName=Perpetua\nExec=/usr/bin/true\n' \
  > "$XDG_DATA_HOME/applications/com.federicoizzi.Perpetua.desktop"

export PERPETUA_WAYLAND_LEVEL="$LEVEL" PERPETUA_PY=/opt/perpetua/bin/python
export PYTHONPATH=/src/src PYTHONDONTWRITEBYTECODE=1 PYNPUT_BACKEND=dummy

if [ "$LEVEL" -ge 2 ]; then
  # gnome-shell wants logind on a system bus; Ubuntu's own bus config names
  # users the container lacks, so a minimal permissive one.
  mkdir -p /run/dbus
  cat > "$root/system.conf" <<'CONF'
<busconfig><type>system</type><listen>unix:path=/run/dbus/system_bus_socket</listen>
<auth>EXTERNAL</auth><policy context="default"><allow user="*"/><allow own="*"/>
<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>
CONF
  dbus-daemon --config-file="$root/system.conf" --fork --nopidfile
  python3 -m dbusmock --system --template logind >"$root/logind.log" 2>&1 &
fi

cat > "$root/session.sh" <<'SESSION'
set -euo pipefail
if [ "$PERPETUA_WAYLAND_LEVEL" -ge 2 ]; then
  gnome-shell --headless --unsafe-mode --wayland --no-x11 \
    --virtual-monitor 1920x1080 >"$HOME/shell.log" 2>&1 &
  for _ in $(seq 1 60); do
    gdbus call --session -d org.gnome.Shell -o /org/gnome/Shell \
      -m org.gnome.Shell.Eval "global.get_pointer()" >/dev/null 2>&1 && break
    sleep 1
  done
  gdbus call --session -d org.gnome.Shell -o /org/gnome/Shell \
    -m org.gnome.Shell.Eval "global.get_pointer()" >/dev/null \
    || { echo "gnome-shell did not come up"; tail -30 "$HOME/shell.log"; exit 1; }
  export WAYLAND_DISPLAY=wayland-0
fi
cd /src/src/tests/wayland
exec python3 -m pytest -p no:cacheprovider -c /dev/null \
  --rootdir /src/src/tests/wayland -v "$@" .
SESSION
exec dbus-run-session -- bash "$root/session.sh" "$@"
INNER

docker run --rm -e LEVEL="$LEVEL" -v "$PWD:/src:ro" -v "$INNER:/inner.sh:ro" "$TAG" \
  bash /inner.sh "${PYTEST_ARGS[@]+"${PYTEST_ARGS[@]}"}"
