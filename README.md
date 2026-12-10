<div align="center">
    <img src="src-gui/src-tauri/icons/icon.png" alt="Perpetua Logo" width="128" height="128">
    <h1>Perpetua</h1>
    <p><b>One keyboard and mouse for all your devices.</b><br>macOS, Windows and Linux, over your local network.</p>

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg?style=flat-square)](https://www.gnu.org/licenses/gpl-3.0)
[![GitHub release](https://img.shields.io/github/v/release/fizzi01/Perpetua?style=flat-square&color=%234f47e4)](https://github.com/fizzi01/Perpetua/releases/latest)
[![GitHub Downloads (latest release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/latest/total?style=flat-square&logo=github&label=Latest&color=%234f47e4)](https://github.com/fizzi01/Perpetua/releases/latest)
[![GitHub Downloads (preview release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/alpha/total?style=flat-square&logo=github&label=Preview&color=%239a6700)](https://github.com/fizzi01/Perpetua/releases/tag/alpha)

<p>
    <a href="#getting-started">Download</a> ·
    <a href="#features">Features</a> ·
    <a href="#documentation">Documentation</a> ·
    <a href="docs/troubleshooting.md">Troubleshooting</a>
</p>

<img src="docs/imgs/hero.svg" alt="Three devices arranged as one monitor layout: the cursor copies text on one screen, pastes it on another, then moves a screen in the layout editor" width="100%">
</div>

Perpetua is an open-source, cross-platform KVM software that lets you share a single keyboard and mouse across multiple devices. Inspired by Apple's Universal Control, it provides seamless cursor movement between devices, keyboard sharing, and automatic clipboard synchronization. All secured with TLS encryption.

## Features

<table>
<tr>
<td width="50%"><img src="docs/imgs/feature-pairing.svg" alt="A new device pairs with the server using a one-time code" width="100%"></td>
<td width="50%">
<h3>Connect in seconds</h3>
Devices find each other on the local network. Pair a new one once with the 6-digit code shown on the server, then every reconnection is automatic. Connections use mutual TLS between paired devices only.
<br><br><a href="docs/connections.md">Pairing &amp; networking →</a>
</td>
</tr>
<tr>
<td width="50%">
<h3>One clipboard everywhere</h3>
Copy text on one device and paste it on any other: the clipboard is synced with every connected device.
</td>
<td width="50%"><img src="docs/imgs/feature-clipboard.svg" alt="A copied link reaches every connected device" width="100%"></td>
</tr>
<tr>
<td width="50%"><img src="docs/imgs/feature-layout.svg" alt="The right screen is moved in the layout editor and the real screen follows" width="100%"></td>
<td width="50%">
<h3>A real multi-monitor layout</h3>
Place every client monitor exactly where it sits on your desk: drag it next to a server monitor in the Layout Editor and it snaps to the edge. Monitors of different sizes can be chained, a saved layout applies without reconnecting, and plugging a display in or out needs no restart.
<br><br><a href="docs/multi-monitor.md">Multi-monitor &amp; layout →</a>
</td>
</tr>
</table>

<table>
<tr>
<td width="50%" valign="top">
<h4>Every system</h4>
macOS, Windows and Linux, on X11 and Wayland. See <a href="#platform-support">Platform Support</a>.
</td>
<td width="50%" valign="top">
<h4>Lightweight</h4>
Compiled with Nuitka on uvloop and winloop: about 6% CPU under heavy load.
</td>
</tr>
</table>

## Getting Started

### 1. Install

[![GitHub Downloads (latest release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/latest/total?style=for-the-badge&logo=github&label=DOWNLOAD%20LATEST&color=%234f47e4)](https://github.com/fizzi01/Perpetua/releases/latest)&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;[![GitHub Downloads (preview release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/alpha/total?style=for-the-badge&logo=github&label=DOWNLOAD%20PREVIEW&color=%239a6700)](https://github.com/fizzi01/Perpetua/releases/tag/alpha)

Install Perpetua on every device you want to connect. The preview build has the newest changes, but may be less stable.

| System | Download | Install |
|---|---|---|
| **macOS** | `.zip` | Extract it, clear the quarantine with `xattr -c Perpetua.app`, then open `Perpetua.app`. Grant Accessibility and Local Network access when asked. |
| **Windows** | archive | Extract it and run `Perpetua.exe` inside the `Perpetua` folder. |
| **Debian / Ubuntu** | `.deb` | `sudo apt install ./perpetua_*.deb` |
| **Fedora / RHEL / openSUSE** | `.rpm` | `sudo dnf install perpetua-*.rpm` |
| **Arch Linux** | AUR | Install `perpetua-bin` (see [`scripts/aur/PKGBUILD`](scripts/aur/PKGBUILD)). |
| **Any Linux** | `.AppImage` | `chmod +x Perpetua-*.AppImage`, then run it. |

> [!NOTE]
> **Linux** builds are for x86_64 and aarch64 and need `glibc >= 2.39` (Ubuntu 24.04, Fedora 40, Debian 13, Arch). On Wayland (GNOME/KDE) the `libei` library is also required, on both server and client: the `.deb`, `.rpm` and AUR packages install it for you.

### 2. First connection

The **server** is the device with the keyboard and mouse you want to share; every other device is a **client**. You do this once: afterwards they reconnect by themselves.

1. On the server, open Perpetua, choose `Server` and press the power button.
2. On each client, open Perpetua, choose `Client` and press the power button. It finds the server on the local network.
3. Type on the client the 6-digit code shown on the server, then press **Allow** on the server. See [Pairing](docs/connections.md#first-connection-and-otp-pairing).
4. The **Layout Editor** opens: drag the client's monitors where they sit on your desk and press **Save**. See [Multi-monitor & layout](docs/multi-monitor.md).

> [!TIP]
> If the cursor gets stuck on the wrong machine, press `Ctrl + Shift + Q` on the server to force-quit Perpetua. Full hotkey list in [Keyboard Shortcuts](#keyboard-shortcuts).


## Platform Support

### Server (controls other machines)

| Feature | macOS | Windows | X11 |             Wayland (GNOME)             |   Wayland (KDE)    |  Wayland (Others)   |
|---|:---:|:---:|:---:|:---------------------------------------:|:------------------:|:-------------------:|
| Mouse capture | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: |           :heavy_check_mark:            | :heavy_check_mark: |         :x:         |
| Keyboard capture | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: |           :heavy_check_mark:            | :heavy_check_mark: | :heavy_check_mark:  |
| Clipboard sync | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark:  | :heavy_check_mark: |  :heavy_check_mark: |

### Client (controlled by a server)

| Feature | macOS | Windows | X11 | Wayland (GNOME) | Wayland (KDE) | Wayland (Others) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| Mouse control | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :x: |
| Keyboard control | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: |
| Clipboard sync | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: |

Supported desktop environments: **GNOME >= 45** or **KDE Plasma >= 6.1**.

Other Wayland compositors (wlroots-based, Hyprland, Sway, etc.) are not yet supported.

> [!NOTE]
> **Linux (Wayland):** requires `libei` installed on the system.

### Known Issues

> [!Important]
> - **Windows**: You can't control a Windows client if there is no real mouse connected to the machine.


## Keyboard Shortcuts

The following hotkeys are available on the **server** machine to control input focus without moving the mouse to a screen edge.

| Shortcut | Action |
|---|---|
| `Ctrl + Shift + P + ←` | Switch focus to the **left** client |
| `Ctrl + Shift + P + →` | Switch focus to the **right** client |
| `Ctrl + Shift + P + ↑` | Switch focus to the **top** client |
| `Ctrl + Shift + P + ↓` | Switch focus to the **bottom** client |
| `Ctrl + Shift + P + 1` / `2` | **Cycle** through connected clients (prev / next) |
| `Ctrl + Shift + P + Esc` | Return focus to the **server** |
| `Ctrl + Shift + Q` | **Panic** - force-quit Perpetua |

> [!NOTE]
> Client switch hotkeys require the server to be running and at least one client to be connected. The cycle shortcut is useful in multi-monitor setups where direction-based switching becomes ambiguous (e.g. two clients placed on the same edge).


## Documentation

| Guide | What's inside |
|---|---|
| [Pairing & networking](docs/connections.md) | OTP pairing and how it is secured, managing clients and servers, listening address, firewall ports |
| [Multi-monitor & layout](docs/multi-monitor.md) | Layout Editor, hot-plug, writing placements by hand |
| [Usage](docs/usage.md) | Background (daemon) mode, system tray, launch at login |
| [Configuration](docs/configuration.md) | Config file location and every section of the JSON file |
| [Troubleshooting](docs/troubleshooting.md) | Discovery, connection, cursor and daemon problems |

## Contributing

Development setup and build instructions are in [CONTRIBUTING.md](CONTRIBUTING.md). End users can grab the prebuilt binaries from [Releases](https://github.com/fizzi01/Perpetua/releases/latest).


## Roadmap

- [X] Linux support
- [X] Multi-monitor placements
- [ ] Extended Wayland suppport
- [ ] Inter-client monitor crossing
- [ ] File transfers
- [ ] Advanced clipboard format support (including proprietary formats)

## License

This project is licensed under the [GNU General Public License v3.0](LICENSE).
