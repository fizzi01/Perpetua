#!/usr/bin/env bash
#
# Wayland portal tests in a container: the real xdg-desktop-portal frontend,
# a fake backend that plays the user (src/tests/wayland/fake_portal.py) and a
# real libeis server, with Perpetua's code on its own Python.
#
# Level 1 needs no compositor and no GPU. What it proves: the app id reaches
# the portal through the Registry, the consent is asked once and restored
# silently afterwards, refusals and unanswered dialogs end the session, the
# token rotates, and pointer input arrives at an EIS server.
#
# Needs: docker. Read-only against the working tree.
#
# Usage:
#   scripts/run_wayland_tests.sh [--level 1] [--image IMAGE] [--rebuild] [-- PYTEST_ARGS...]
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
    -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
    *) echo "error: unknown flag $1" >&2; exit 2 ;;
  esac
done

[ "$LEVEL" = 1 ] || { echo "error: only --level 1 exists so far" >&2; exit 2; }
[ -f "pyproject.toml" ] || { echo "error: run from the project root" >&2; exit 1; }
command -v docker >/dev/null || { echo "error: docker not available" >&2; exit 1; }

# The pinned pyinputcapture, so the container tests what ships.
PIC_PIN="$(sed -n 's/.*"pyinputcapture (==\([0-9.]*\)).*/\1/p' pyproject.toml)"
[ -n "$PIC_PIN" ] || { echo "error: no pyinputcapture pin in pyproject.toml" >&2; exit 1; }

TAG="perpetua-wayland-test:$(echo "$BASE" | tr ':/' '--')-pic${PIC_PIN}"
if [ "$REBUILD" -eq 1 ] || ! docker image inspect "$TAG" >/dev/null 2>&1; then
  echo "==> building $TAG"
  docker build -t "$TAG" --build-arg BASE="$BASE" --build-arg PIC="$PIC_PIN" - <<'DOCKERFILE'
ARG BASE
FROM ${BASE}
ARG PIC
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git dbus dbus-daemon xdg-desktop-portal \
      python3 python3-dbus python3-gi python3-pytest python3-pip \
      libei1 libeis1 gcc libc6-dev linux-libc-dev \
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
fi

INNER="$(mktemp)"
trap 'rm -f "$INNER"' EXIT
cat > "$INNER" <<'INNER'
set -euo pipefail
root="$(mktemp -d)"
export HOME="$root/home" XDG_RUNTIME_DIR="$root/run" XDG_CONFIG_HOME="$root/config" \
       XDG_DATA_HOME="$root/data" XDG_STATE_HOME="$root/state" XDG_CACHE_HOME="$root/cache"
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME/applications" "$XDG_STATE_HOME" "$XDG_CACHE_HOME"
mkdir -m 700 -p "$XDG_RUNTIME_DIR"

# The portal picks backends by desktop name; ours answers RemoteDesktop only.
export XDG_CURRENT_DESKTOP=perpetua-test XDG_SESSION_TYPE=wayland
export XDG_DESKTOP_PORTAL_DIR="$root/portals"
mkdir -p "$XDG_DESKTOP_PORTAL_DIR"
printf '[preferred]\ndefault=perpetua-test\n' > "$XDG_DESKTOP_PORTAL_DIR/perpetua-test-portals.conf"
printf '[portal]\nDBusName=org.freedesktop.impl.portal.PerpetuaTest\nInterfaces=org.freedesktop.impl.portal.RemoteDesktop;\n' \
  > "$XDG_DESKTOP_PORTAL_DIR/perpetua-test.portal"

# Installed like a package does: the Registry only accepts an app id that
# names a desktop file, and GLib ignores one whose Exec is not installed.
printf '[Desktop Entry]\nType=Application\nName=Perpetua\nExec=/usr/bin/true\n' \
  > "$XDG_DATA_HOME/applications/com.federicoizzi.Perpetua.desktop"

export PERPETUA_WAYLAND_LEVEL=1 PERPETUA_PY=/opt/perpetua/bin/python
export PYTHONPATH=/src/src PYTHONDONTWRITEBYTECODE=1 PYNPUT_BACKEND=dummy
cd /src/src/tests/wayland
exec dbus-run-session -- python3 -m pytest -p no:cacheprovider -c /dev/null \
  --rootdir /src/src/tests/wayland -v "$@" .
INNER

docker run --rm -v "$PWD:/src:ro" -v "$INNER:/inner.sh:ro" "$TAG" \
  bash /inner.sh "${PYTEST_ARGS[@]+"${PYTEST_ARGS[@]}"}"
