<div align="center">
    <img src="src-gui/src-tauri/icons/icon.png" alt="Perpetua Logo" width="128" height="128">
    <h1>Perpetua</h1>

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg?style=flat-square)](https://www.gnu.org/licenses/gpl-3.0)
[![GitHub release](https://img.shields.io/github/v/release/fizzi01/Perpetua?style=flat-square&color=%234f47e4)](https://github.com/fizzi01/Perpetua/releases/latest)
[![GitHub Downloads (latest release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/latest/total?style=flat-square&logo=github&label=Latest&color=%234f47e4)](https://github.com/fizzi01/Perpetua/releases/latest)
[![GitHub Downloads (preview release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/alpha/total?style=flat-square&logo=github&label=Preview&color=%239a6700)](https://github.com/fizzi01/Perpetua/releases/tag/alpha)
</div>

Perpetua is an open-source, cross-platform KVM software that lets you share a single keyboard and mouse across multiple devices. Inspired by Apple's Universal Control, it provides seamless cursor movement between devices, keyboard sharing, and automatic clipboard synchronization. All secured with TLS encryption.

Built with Python using uvloop (macOS/Linux) and winloop (Windows) as event loops and compiled with Nuitka, for low-latency and responsive input handling. This results in very high performance with just ~6% CPU usage under heavy load.


<div align="center">
    <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/imgs/dark.png?raw=true">
        <source media="(prefers-color-scheme: light)" srcset="docs/imgs/light.png?raw=true">
        <img alt="Perpetua Server View" srcset="docs/imgs/dark.png" width="450">
    </picture>
</div>


## Table of Contents

- [Getting Started](#getting-started)
- [Platform Support](#platform-support)
- [Keyboard Shortcuts](#keyboard-shortcuts)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [Roadmap](#roadmap)
- [License](#license)


## Getting Started

[![GitHub Downloads (latest release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/latest/total?style=for-the-badge&logo=github&label=DOWNLOAD%20LATEST&color=%234f47e4)](https://github.com/fizzi01/Perpetua/releases/latest)&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;[![GitHub Downloads (preview release)](https://img.shields.io/github/downloads/fizzi01/Perpetua/alpha/total?style=for-the-badge&logo=github&label=DOWNLOAD%20PREVIEW&color=%239a6700)](https://github.com/fizzi01/Perpetua/releases/tag/alpha)

- **macOS**: Extract the `.zip`, then launch `Perpetua.app`. Clear the quarantine with `xattr -c Perpetua.app` before launching.
- **Windows**: Extract the archive and run `Perpetua.exe` inside the `Perpetua` folder.
- **Linux** (x86_64 / aarch64), pick one:
  - **Debian / Ubuntu**: `sudo dpkg -i perpetua_*.deb` (or `sudo apt install ./perpetua_*.deb`).
  - **Fedora / RHEL / openSUSE**: `sudo dnf install perpetua-*.rpm` (or `sudo rpm -i`).
  - **Arch Linux**: install `perpetua-bin` from the AUR (see [`scripts/aur/PKGBUILD`](scripts/aur/PKGBUILD)).
  - **Any distro**: download the `Perpetua-*.AppImage`, `chmod +x`, and run it.

  Baseline: `glibc >= 2.39` (Ubuntu 24.04, Fedora 40, Debian 13, Arch). The `libei` runtime library is required on Wayland (GNOME/KDE), on both the server (capture) and the client (input injection); the `.deb` declares it as `Depends:`, the `.rpm` and the AUR package mirror this.

The GUI will guide you through choosing server or client mode and the initial configuration.

> [!NOTE]
> **macOS:** Perpetua requires Accessibility permissions and Local Network access (Privacy & Security). At first launch, macOS will show prompts to grant these permissions. You can also manage permissions manually in System Settings > Privacy & Security.

### First-Time Setup

Install Perpetua on both machines, then run through these steps once. After this, every reconnection is automatic.

`Server` is the machine with the physical keyboard and mouse you want to share. `Client` is the machine you want to control with them.

1. On the machine that owns the keyboard and mouse, open Perpetua and pick `Server`. Press the power button to start it.
2. On the other machine, open Perpetua and pick `Client`. Press the power button. The client auto-discovers the server on the local network.
3. Pair the two machines using the one-time code shown on the server, then allow the client on the server. The full flow is described in [First Connection and OTP Pairing](docs/connections.md#first-connection-and-otp-pairing).
4. After approval, the server opens the **Layout Editor**: drag each client monitor next to your server monitors and press **Save**. Details and edge cases in [Multi-monitor & layout](docs/multi-monitor.md).
5. Done!

> [!NOTE]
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
