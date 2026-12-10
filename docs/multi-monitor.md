# Multi-monitor & layout

Perpetua supports multi-monitor setups on both the server and the client. Instead of saying "the client is on the right", you tell Perpetua exactly **where each client monitor sits** next to your server. This lets you arrange a laptop with an external display, two laptops side by side, or any mix you like.

- [The Layout Editor](#the-layout-editor)
- [Hot-plug](#hot-plug)
- [Backwards compatibility](#backwards-compatibility)
- [Manual placements](#manual-placements)

## The Layout Editor

After a client is approved (or any time you open `Server > Layout`), the server shows a grid with your server monitors on one side and the client's monitors on the other. **Drag each client monitor to where you want the cursor to enter that screen**, then press **Save**. Subsequent reconnections of the same client skip the editor and reuse the saved layout.

<div align="center">
    <picture>
        <source media="(prefers-color-scheme: dark)" srcset="imgs/layout-dark.png?raw=true">
        <source media="(prefers-color-scheme: light)" srcset="imgs/layout-light.png?raw=true">
        <img alt="Perpetua Layout Editor" srcset="imgs/layout-dark.png" width="450">
    </picture>
</div>

> [!TIP]
> At least one client monitor must touch a server monitor (sharing an edge). Without that, the cursor has no way to cross over. The editor refuses to save a layout that breaks this rule, and explains why.

## Hot-plug

Plugging or unplugging a display on either machine is detected automatically, no restart needed. If a monitor disappears, the placements that pointed to it become **orphaned**: the GUI marks them so you can either remove them or drag them somewhere valid. The cursor keeps working for the monitors that are still there.

## Backwards compatibility

Older configurations that use a single `screen_position` (`top` / `bottom` / `left` / `right`) keep working as a fallback when a client has no explicit `placements`: the server synthesizes a single placement next to its primary monitor. This is a single-monitor fallback only, for multi-monitor setups use `placements`. A `screen_position` of `center` (the default) produces no placement, so the client is not in the mouse/keyboard layout (but still receives clipboard sync). The first time you open the Layout Editor for a legacy client and save, the configuration is upgraded to explicit `placements` automatically.

If you prefer to skip the GUI and edit the JSON config file directly, see [Manual placements](#manual-placements) below.

## Manual placements

> If you're using the GUI's [Layout Editor](#the-layout-editor) you can skip this section, since the editor writes the same JSON for you. Read on only if you want to edit the config file by hand or prepare a configuration before the client ever connects.

### The idea, in one paragraph

Imagine all your screens laid out on a giant virtual canvas. The server's own monitors sit at fixed positions on this canvas (top-left of the primary monitor is `(0, 0)`, just like the OS does). A **placement** is a rectangle on the same canvas that says: "client monitor X is positioned **here**". When the cursor walks off the edge of a server monitor and finds a placement on the other side, it crosses over to that client monitor.

That's it. Everything below is just how to write that idea down in the config file.

### Anatomy of a placement

A placement is a JSON object with five fields, living inside a client's entry in `authorized_clients` (see the example in [Configuration file structure](configuration.md#file-structure)):

```json
{
  "client_monitor_id": 0,
  "workspace_x": 1920,
  "workspace_y": 0,
  "width": 1920,
  "height": 1080
}
```

| Field | What it means |
|---|---|
| `client_monitor_id` | The ID the **client's OS** assigned to one of its monitors. The client reports its monitors at connect time, and the IDs show up in the GUI's Layout Editor (or, if you must, in the client's logs at INFO level). If in doubt, start with `0` (that's almost always the primary). |
| `workspace_x` | Where the **left edge** of this client monitor sits on the canvas (pixels). |
| `workspace_y` | Where the **top edge** of this client monitor sits on the canvas (pixels). |
| `width` | How wide the placement rectangle is (pixels). Usually the client monitor's actual width. |
| `height` | How tall the placement rectangle is (pixels). Usually the client monitor's actual height. |

### Rules the server enforces

1. A placement can't **overlap** any server monitor.
2. A placement can't **overlap** another client's placement (or another of its own placements).
3. Every placement must **touch** a server monitor on at least one edge, either directly or through a chain of placements on the same client. The cursor needs a way home.
4. `width` and `height` must be greater than zero.

If any rule fails, the save is rejected with a clear error message. Nothing is half-written.

### A worked example

Setup:
- The **server** has a single 1920×1080 monitor. Its canvas goes from `(0, 0)` to `(1920, 1080)`.
- The **client** is a laptop with two monitors: the built-in screen (1920×1080, monitor id `0`) and an external (2560×1440, monitor id `1`).
- You want the laptop's built-in screen **to the right** of the server, and the external **to the right of the laptop**.

The `placements` block, inside that client's entry in `authorized_clients`:

```json
"placements": [
  {
    "client_monitor_id": 0,
    "workspace_x": 1920,
    "workspace_y": 0,
    "width": 1920,
    "height": 1080
  },
  {
    "client_monitor_id": 1,
    "workspace_x": 3840,
    "workspace_y": 0,
    "width": 2560,
    "height": 1440
  }
]
```

Reading the canvas left-to-right:
- `0 → 1920` is your server monitor.
- `1920 → 3840` is the client's built-in screen. Its left edge touches the server's right edge → moving the cursor right off the server enters this monitor.
- `3840 → 6400` is the external. Its left edge touches the laptop's right edge → moving the cursor right off the laptop enters the external. From here, going left walks back through the laptop and then back to the server.

### Tips

- **Clipboard-only client**: leave `placements` empty (`[]`) and `screen_position` at `center`. The client won't take mouse/keyboard, but it stays in clipboard sync like every other connected client.
- **Single monitor**: write one placement that touches the chosen server edge (left, right, top or bottom). Use the client monitor's native width and height.
- **Stacking vertically**: change `workspace_y` instead of `workspace_x`.
- **Two clients on the same side**: allowed, as long as their placements don't overlap. Put them at different `workspace_y` values, or one above the other. If two placements end up sharing the exact same entry edge, the server picks the first one and logs a warning. Just move one of them to disambiguate.
- **Easiest way**: open the Layout Editor in the GUI, drag the boxes where you want them, then look at the JSON the editor saved. Copy it as a starting point.
