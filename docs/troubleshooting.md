# Troubleshooting

> [!NOTE]
> If the cursor gets stuck on the wrong machine, press `Ctrl + Shift + Q` on the server to force-quit Perpetua.

- [The client doesn't show up on the server](#the-client-doesnt-show-up-on-the-server)
- [The client sees the server but can't connect](#the-client-sees-the-server-but-cant-connect)
- [OTP card never appears on the server](#otp-card-never-appears-on-the-server)
- [Cursor doesn't cross to the other screen](#cursor-doesnt-cross-to-the-other-screen)
- [Cursor warps to the wrong client monitor (or to no client at all)](#cursor-warps-to-the-wrong-client-monitor-or-to-no-client-at-all)
- [macOS client: mouse behaves oddly in a game](#macos-client-mouse-behaves-oddly-in-a-game)
- ["Port already in use" on server start](#port-already-in-use-on-server-start)
- [GUI can't reach the daemon](#gui-cant-reach-the-daemon)

## The client doesn't show up on the server

Auto-discovery uses mDNS. Make sure:

- The `Server` is running and `Secure connection` is enabled.
- Both machines are on the same LAN/subnet.
- UDP `5353` is not blocked by a firewall (see [Firewall ports](connections.md#firewall-ports)).

As a fallback, set the server's hostname or IP directly in the `Client > Options` section.

## The client sees the server but can't connect

Common when the server has more than one network (Wi-Fi plus a direct cable, a VPN, Hyper-V/WSL adapters). Discovery reaches the client on every interface, but the address it was given may not be routable from there.

Open `Server > Options` and check the button next to `Listen on` for the addresses being advertised. If the one the client needs is missing, stop the server and select that address (see [Listening address](connections.md#listening-address)).

On a direct cable without DHCP both machines fall back to link-local `169.254.x.x`, which is never advertised automatically. Select the address explicitly, or assign static addresses to both ends.

## OTP card never appears on the server

The OTP only appears when the `Client` actively asks to pair. Check that:

- `Secure connection` is enabled on the `Server` (it is by default).
- The server port (default `55655`) is reachable from the client (see [Firewall ports](connections.md#firewall-ports)).
- The client is actually trying to connect - its power button is green and it has discovered the server.

You can also generate the OTP manually from the `Security` section on the `Server`.

## Cursor doesn't cross to the other screen

Open `Server > Layout` and check that the client has a `placement` adjacent to a server monitor, that's what defines where the cursor crosses over. A client with **no placement** (e.g. `screen_position` `center`) is intentionally not in the mouse/keyboard layout (it still stays in clipboard sync). If the client is offline, the cursor stays on the server side.

## Cursor warps to the wrong client monitor (or to no client at all)

Open `Server > Layout` and verify that each client monitor sits adjacent to a server monitor; or to another client monitor that itself reaches the server.

After a hot-plug, placements pointing to a disconnected monitor are flagged as **orphan**. Drag them back into a valid position or delete them.

If two clients share the exact same server edge, the server picks the first one and logs a warning. Reposition one of them in the Layout Editor to disambiguate.

## macOS client: mouse behaves oddly in a game

On a macOS client, relative mouse motion is delivered through the HID system, which is what lets a game keep its own cursor lock: the game receives the movement while its pointer stays where it put it. The daemon self-tests that path at startup and logs which one is active (`mouse injection path mode=hid`).

If it can't be used, the daemon logs `mouse injection degraded to CGEvent` with the reason and keeps working through a compatibility path. Everything behaves the same there except inside games that lock the cursor, where the pointer can drift out of the game window.

You can force that compatibility path (to reproduce it, or to work around a system-level problem):

```bash
PERPETUA_MOUSE_FORCE_CGEVENT=1 Perpetua
```

## "Port already in use" on server start

The configured TCP `port` (default `55655`) is occupied by another process. Open `Server > Options` and pick a different value, then retry.

## GUI can't reach the daemon

The daemon writes its endpoint to `<config-dir>/runtime/daemon.endpoint`, and the GUI reads it on startup. You can override it with the `PERPETUA_DAEMON_ENDPOINT` environment variable:

```bash
# Linux / macOS
PERPETUA_DAEMON_ENDPOINT=unix:///tmp/my-perpetua.sock Perpetua

# Windows
PERPETUA_DAEMON_ENDPOINT=tcp://127.0.0.1:55700 Perpetua
```

Stale endpoint files left behind by a crash are harmless. The GUI falls back to the platform default and the daemon rewrites the file on next start.
