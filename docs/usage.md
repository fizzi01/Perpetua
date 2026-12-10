# Usage

- [Background mode](#background-mode)
- [System tray & launch at login](#system-tray--launch-at-login)

Hotkeys are listed in the [README](../README.md#keyboard-shortcuts).

## Background mode

You can run Perpetua as a background service using the daemon mode:

```bash
# Run in daemon mode
Perpetua --daemon

# Automatically start as server
Perpetua --daemon --server

# Automatically start as client
Perpetua --daemon --client
```

For a full list of available commands and options:
```bash
Perpetua --help
```

## System tray & launch at login

<div align="center">
    <img src="imgs/tray.png?raw=true" alt="Perpetua tray menu" width="300">
</div>

| Menu item | What it does |
|---|---|
| **Show** | Opens / focuses the main window. |
| **Show Logs** | Opens the log view. |
| **Quit** | Stops the service (clean shutdown if connected) and exits. |

The **Launch at login** submenu lets you pick how Perpetua starts with your session:

- **Off** : no auto-start (default).
- **As Server** : auto-start and run as **server** at login.
- **As Client** : auto-start and run as **client** at login.

When you pick *As Server* or *As Client*, Perpetua registers a native login item (macOS LaunchAgent, Windows `Run` registry key, Linux XDG autostart entry). On your next login it launches **minimized to the tray** and starts the chosen service automatically. Selecting **Off** removes the login item. This is the GUI/tray equivalent of the `--server` / `--client` flags shown in [Background mode](#background-mode).
