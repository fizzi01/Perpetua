# Configuration

Perpetua uses JSON to define client and server settings. The configuration file is automatically generated on first launch with sensible defaults, requiring minimal manual intervention for most use cases.

- [Location](#location)
- [Server section](#server-section)
- [Client section](#client-section)
- [General section](#general-section)
- [File structure](#file-structure)

## Location

The configuration file lives at:
- macOS: `$HOME/Library/Caches/Perpetua`
- Windows: `%LOCALAPPDATA%\Perpetua`
- Linux: `$XDG_CONFIG_HOME/perpetua` (default `$HOME/.config/perpetua`); the daemon also writes log and runtime files under `$XDG_STATE_HOME/perpetua` (default `$HOME/.local/state/perpetua`) and `$XDG_RUNTIME_DIR/perpetua`. A legacy `~/.perpetua` directory is migrated on first launch.

The configuration [json file](#file-structure) is split into three sections: `server`, `client`, and `general`.

## Server section

`streams_enabled` controls what the server will manage on each connected client:
- `1`: Mouse
- `4`: Keyboard
- `12`: Clipboard
- `0`: Command (internal control channel, always on)

`log_level` sets the logging verbosity:
- `0`: Debug (detailed logs)
- `1`: Info (standard logs)

`host` is the address the server listens on. `0.0.0.0` (the default) listens on every interface and advertises all of them; any other value must be an IPv4 address present on the machine, and is the only one advertised. Anything that is not an IPv4 address falls back to `0.0.0.0` and a warning is logged. See [Listening address](connections.md#listening-address).

`uid`: the server's Device ID (derived from its certificate, see [How it is secured](connections.md#first-connection-and-otp-pairing)). Set automatically.

`port`: the only port, for both data and pairing.

`authorized_clients`: the allowed clients, keyed by `uid` (each client's Device ID). Editable by hand:

- `placements` *(optional)*: where the client's monitors sit in the server's layout (see [Manual placements](multi-monitor.md#manual-placements)). Omit it for **clipboard-only** sync.
- `screen_position` *(optional, legacy)*: single-monitor fallback when `placements` is empty: `left`/`right`/`top`/`bottom`, or `center` for no position.

Everything else is filled in automatically; `host_name` and `ip_addresses` (last 8) are only for reference.

## Client section

Same field names, same meaning as in the server section. `server_info`: leave `host` and `hostname` empty for the automatic choice, or set one to always use that server. Paired servers live in the `peers` folder next to the device identity, not here.

## General section

These parameters affect the application's internal behavior. Only modify them if you know what you're doing.

## File structure

```json
{
    "server": {
        "uid": "OHI3XN4KE5T3QZJDA2V7NWLSIZ6YXGCQB4PKF2MRJ7TUE5VADLQA",
        "host": "0.0.0.0",
        "port": 55655,
        "heartbeat_interval": 1,
        "streams_enabled": {
            "1": true,
            "4": true,
            "12": true,
            "0": true
        },
        "ssl_enabled": true,
        "log_level": 1,
        "authorized_clients": [
            {
                "uid": "Q7RZK2C4FMXW6NTPJ3E5HYVLBD2AOUGI5S4KMXQF7WZ3CRPEYLTA",
                "host_name": "MYCLIENT",
                "ip_addresses": [
                    "192.168.1.66"
                ],
                "first_connection_date": "2026-02-02 19:09:00",
                "last_connection_date": "2026-02-02 19:16:12",
                "screen_position": "center",
                "screen_resolution": "1920x1080",
                "ssl": true,
                "is_connected": false,
                "additional_params": {},
                "monitors": [
                    {
                        "monitor_id": 0,
                        "min_x": 0,
                        "min_y": 0,
                        "max_x": 1920,
                        "max_y": 1080,
                        "is_primary": true,
                        "name": "",
                        "scaling_factor": 1.0
                    }
                ],
                "placements": [
                    {
                        "client_monitor_id": 0,
                        "workspace_x": 1920,
                        "workspace_y": 0,
                        "width": 1920,
                        "height": 1080
                    }
                ]
            }
        ]
    },
    "client": {
        "server_info": {
            "host": "",
            "hostname": null,
            "port": 55655,
            "heartbeat_interval": 1,
            "auto_reconnect": true,
            "ssl": true,
            "additional_params": {}
        },
        "client_hostname": null,
        "streams_enabled": {},
        "ssl_enabled": true,
        "log_level": 1
    },
    "general": {
        "default_host": "0.0.0.0",
        "default_port": 55655,
        "default_daemon_port": 55652
    }
}
```
