/*
Perpetua - open-source and cross-platform KVM software.
Copyright (c) 2026 Federico Izzi

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program. If not, see <https://www.gnu.org/licenses/>.
*/

#[cfg(target_os = "macos")]
use tauri::{PhysicalPosition, Position, TitleBarStyle};

#[cfg(target_os = "windows")]
use tauri::tray::{MouseButton, TrayIconEvent};

use tauri::Listener;

use tauri::{
    AppHandle, Emitter, Manager, Runtime, WebviewUrl, WebviewWindowBuilder,
    menu::{CheckMenuItem, MenuBuilder, MenuItem, SubmenuBuilder},
    tray::TrayIconBuilder,
};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

use handler::{EventHandler, Handable};
use ipc::{
    AtomicAsyncWriter,
    connection::{ConnectionError, connect},
};
use ipc::{ConnectionHandler, DataListener};
use std::{panic, sync::Mutex, time::Duration};

pub mod commands;
pub mod handler;
pub mod process;
pub mod tray_badge;

pub use process::{DaemonConfig, DaemonProcess};

#[derive(Default)]
struct AppState {
    hard_close: bool,
    connected: bool,
    /// True when the launcher was invoked with ``--start-minimized``. The
    /// connection setup uses this to skip the initial window-show so the
    /// GUI lives in the tray until the user clicks it.
    start_minimized: bool,
}

fn force_close<R>(app: &AppHandle<R>)
where
    R: Runtime,
{
    let state = app.state::<Mutex<AppState>>();
    let mut state = state
        .lock()
        .unwrap_or_else(|_| panic!("Failed to acquire lock on AppState"));
    state.hard_close = true;
    app.exit(0);
}

fn handle_critical<R>(title: &str, error: &str, app: &AppHandle<R>)
where
    R: Runtime,
{
    app.dialog()
        .message(&format!(
            "A critical error occurred.\n{}\nThe application will now close.",
            error
        ))
        .kind(MessageDialogKind::Error)
        .title(title)
        .blocking_show();

    force_close(app);
}

async fn setup_connection<'a, R>(manager: AppHandle<R>) -> Result<(), ConnectionError>
where
    R: Runtime,
{
    let start_minimized = {
        let state = manager.state::<Mutex<AppState>>();
        let s = state.lock().unwrap();
        s.start_minimized
    };

    if !start_minimized {
        show_window(&manager, "splashscreen");
    }

    let (r, w) = match connect(
        Duration::from_millis(100),
        Duration::from_secs(1),
        Duration::from_secs(45),
    )
    .await
    {
        Ok(conn) => {
            {
                let state = manager.state::<Mutex<AppState>>();
                let mut state = state
                    .lock()
                    .unwrap_or_else(|_| panic!("Failed to acquire lock on AppState"));
                state.connected = true
            }

            conn
        }
        Err(e) => {
            println!("Error connecting to daemon: {:?}", e);
            handle_critical("Service unavailable", "", &manager);
            return Err(e);
        }
    };

    // Clone the writer for use in commands
    let c_w = w.get_writer().clone();
    manager.manage(c_w);

    // Create main window
    let splash_window = manager
        .get_webview_window("splashscreen")
        .unwrap_or_else(|| {
            println!("Error getting splashscreen window");
            handle_critical("Critical error on startup", "", &manager);
            panic!("Critical error on startup");
        });

    if let Err(e) = create_main_window(&manager) {
        println!("Error during window creation {:?}", e);
        handle_critical("Critical error on startup", "", &manager);
    }

    let manager_clone = manager.clone();
    let mut handler = ConnectionHandler::new(r, w);
    tauri::async_runtime::spawn(async move {
        // Handle connection events here
        if let Err(e) = handler
            .listen(
                |msg| {
                    EventHandler::new(msg).handle(&manager);
                },
                &Duration::from_secs(1),
            )
            .await
        {
            println!("Error listening to events: {:?}", e);
            // Connection lost, close the app
            handle_critical("Service Disconnected", "", &manager);
        }
    });

    // Close splashscreen and show the main window
    if let Err(e) = splash_window.destroy() {
        println!("Error closing splashscreen window: {:?}", e);
        handle_critical("Critical error on startup", "", &manager_clone);
    }

    if !start_minimized {
        show_window(&manager_clone, "main");
    }

    // Sync the tray's "Launch at login" checkbox with the daemon-side state.
    // Fire-and-forget; the response arrives as a ``command_success``
    // notification which the tray listener picks up.
    let writer = manager_clone.state::<AtomicAsyncWriter>();
    if let Err(e) = commands::get_autostart(writer).await {
        eprintln!("Failed to query autostart state: {}", e);
    }

    // Query the OS permission state so the GUI can show the permission gate
    // immediately (e.g. macOS Accessibility) even on a manual launch.
    let writer = manager_clone.state::<AtomicAsyncWriter>();
    if let Err(e) = commands::get_permissions(writer).await {
        eprintln!("Failed to query permission state: {}", e);
    }

    Ok(())
}

#[cfg(debug_assertions)]
fn prevent_default_ctxmenu() -> tauri::plugin::TauriPlugin<tauri::Wry> {
    tauri_plugin_prevent_default::debug()
}

#[cfg(not(debug_assertions))]
fn prevent_default_ctxmenu() -> tauri::plugin::TauriPlugin<tauri::Wry> {
    use tauri_plugin_prevent_default::Flags;

    tauri_plugin_prevent_default::Builder::new()
        .with_flags(Flags::all())
        .build()
}

fn tray_status_label(role: Option<&str>, result: &serde_json::Value) -> &'static str {
    match role {
        Some("server") => match result["server_info"]["running"].as_bool() {
            Some(true) => "Server: Running",
            Some(false) => "Server: Stopped",
            None => "Loading status…",
        },
        Some("client") => match result["client_info"]["running"].as_bool() {
            Some(false) => "Client: Stopped",
            Some(true) => match result["client_info"]["connected"].as_bool() {
                Some(true) => "Client: Connected",
                Some(false) => "Client: Disconnected",
                None => "Loading status…",
            },
            None => "Loading status…",
        },
        _ => "Loading status…",
    }
}

fn create_main_window<R>(app: &AppHandle<R>) -> Result<(), Box<dyn std::error::Error>>
where
    R: Runtime,
{
    let mut win_builder = WebviewWindowBuilder::new(app, "main", WebviewUrl::default())
        .title("Perpetua")
        .inner_size(435.0, 600.0)
        .resizable(false)
        .visible(false)
        .center();

    // Set macOS-specific window properties
    #[cfg(target_os = "macos")]
    {
        win_builder = win_builder
            .hidden_title(true)
            .title_bar_style(TitleBarStyle::Overlay)
            .traffic_light_position(Position::Physical(PhysicalPosition { x: 30, y: 50 }));
    }

    #[cfg(target_os = "windows")]
    {
        win_builder = win_builder.decorations(false).transparent(true);
    }

    #[cfg(target_os = "linux")]
    {
        win_builder = win_builder.decorations(true).transparent(true);
    }

    let _win = win_builder.build().unwrap();
    #[cfg(target_os = "linux")]
    {
        // credits @stenya
        // https://github.com/safing/portmaster/commit/95838b510c75fa9dde6e99a4492e1c7e34f7cf18

        // Workaround for KDE/Wayland environments on Linux:
        // On KDE with Wayland, after hiding and showing the window,
        // the title-bar buttons (close, minimize, maximize) may stop working.
        // Toggling the resizable property appears to resolve this issue.
        // Issue: https://github.com/safing/portmaster/issues/1909
        // Additional info: https://github.com/tauri-apps/tauri/issues/6162#issuecomment-1423304398
        let win_clone = _win.clone();
        _win.listen("tauri://focus", move |_| {
            let _ = win_clone.set_resizable(true);
            let _ = win_clone.set_resizable(false);
        });
    }

    let show = MenuItem::with_id(app, "show_window", "Show", true, None::<&str>)?;
    let quit_i = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    // "Launch at login" is a submenu with three mutually-exclusive modes:
    //   Off       -> no autostart entry
    //   As Server -> autostart + start the server service at login
    //   As Client -> autostart + start the client service at login
    // Checked state is hydrated asynchronously from the daemon once connected
    // (see ``hydrate_autostart_state``); start with "Off" selected.
    let autostart_off =
        CheckMenuItem::with_id(app, "autostart_off", "Off", true, true, None::<&str>)?;
    let autostart_server = CheckMenuItem::with_id(
        app,
        "autostart_server",
        "As Server",
        true,
        false,
        None::<&str>,
    )?;
    let autostart_client = CheckMenuItem::with_id(
        app,
        "autostart_client",
        "As Client",
        true,
        false,
        None::<&str>,
    )?;
    let autostart_menu = SubmenuBuilder::new(app, "Launch at login")
        .item(&autostart_off)
        .item(&autostart_server)
        .item(&autostart_client)
        .build()?;
    // A disabled header reports the last confirmed service state.
    let role_info = MenuItem::with_id(app, "role_info", "Loading status…", false, None::<&str>)?;
    // Inserted at the top while the layout has an alert (tray_badge::set_layout_status).
    let layout_alert = MenuItem::with_id(app, tray_badge::LAYOUT_ALERT_ID, "", true, None::<&str>)?;
    let mut menu = MenuBuilder::new(app);

    menu = menu.item(&role_info).separator().item(&show);

    menu = menu.item(&MenuItem::with_id(
        app,
        "show_log",
        "Show Logs",
        true,
        None::<&str>,
    )?);
    let menu = menu
        .separator()
        .item(&autostart_menu)
        .separator()
        .item(&quit_i)
        .build()?;
    app.manage(Mutex::new(tray_badge::TrayAlertMenu {
        menu: menu.clone(),
        item: layout_alert,
        shown: false,
    }));

    // Clones for the menu-event handler (user clicks) and the notification
    // listener (daemon echoes the authoritative state).
    let autostart_items_event = [
        autostart_off.clone(),
        autostart_server.clone(),
        autostart_client.clone(),
    ];
    let autostart_items_listener = [
        autostart_off.clone(),
        autostart_server.clone(),
        autostart_client.clone(),
    ];
    // Hydrate the check state from ``command_success`` notifications for
    // ``get_autostart`` / ``set_autostart``. The event handler in
    // [`handler::EventHandler`] forwards every notification as a JS-level
    // ``app.emit`` call, so we listen to the same channel from Rust.
    app.listen("command_success", move |evt| {
        // Each emitted event payload is the full ``NotificationEvent`` JSON.
        // Pull the originating command + result.mode out of ``data``.
        let payload: serde_json::Value = match serde_json::from_str(evt.payload()) {
            Ok(v) => v,
            Err(_) => return,
        };
        let data = match payload.get("data") {
            Some(d) => d,
            None => return,
        };
        let cmd = data.get("command").and_then(|v| v.as_str()).unwrap_or("");
        if cmd != "get_autostart" && cmd != "set_autostart" {
            return;
        }
        // ``mode`` is off/server/client/plain. Map it onto the three radio
        // items; "off" and the legacy "plain" leave server/client unchecked.
        let mode = data
            .get("result")
            .and_then(|r| r.get("mode"))
            .and_then(|m| m.as_str())
            .unwrap_or("off");
        // [off, server, client]
        let checks = [mode == "off", mode == "server", mode == "client"];
        for (item, checked) in autostart_items_listener.iter().zip(checks) {
            if let Err(e) = item.set_checked(checked) {
                eprintln!("Failed to update autostart tray check state: {}", e);
            }
        }
    });

    // Reuse authoritative replies already received by the GUI, including its
    // periodic STATUS snapshots. Never infer a role from an unconfirmed click.
    let confirmed_role = Mutex::new(None::<&'static str>);
    let status_handle = app.clone();
    app.listen("command_success", move |evt| {
        let Ok(payload) = serde_json::from_str::<serde_json::Value>(evt.payload()) else {
            return;
        };
        let data = &payload["data"];
        let mut role = confirmed_role.lock().unwrap();
        match data["command"].as_str() {
            Some("service_choice") => match payload["message"].as_str() {
                Some("server") => *role = Some("server"),
                Some("client") => *role = Some("client"),
                _ => return,
            },
            Some("status") => {
                let result = &data["result"];
                // No server_info (client mode) means no layout alert.
                tray_badge::set_layout_status(&status_handle, &result["server_info"]);
                let server = result["server_info"].is_object();
                let client = result["client_info"].is_object();
                if result["server_info"]["running"].as_bool() == Some(true) {
                    *role = Some("server");
                } else if result["client_info"]["running"].as_bool() == Some(true) {
                    *role = Some("client");
                } else if role.is_none() {
                    *role = match (server, client) {
                        (true, false) => Some("server"),
                        (false, true) => Some("client"),
                        _ => None,
                    };
                }
            }
            _ => return,
        }
        // A service-choice acknowledgement confirms the role, not its runtime
        // state. Wait for the next STATUS before claiming running or stopped.
        let label = tray_status_label(*role, &data["result"]);
        if let Err(err) = role_info.set_text(label) {
            eprintln!("Failed to update tray status: {}", err);
        }
    });

    // The notification arrives without waiting for the next STATUS poll,
    // which a hidden webview may slow down. Same payload as STATUS.
    let layout_handle = app.clone();
    app.listen("layout_status_changed", move |evt| {
        if let Ok(payload) = serde_json::from_str::<serde_json::Value>(evt.payload()) {
            tray_badge::set_layout_status(&layout_handle, &payload["data"]);
        }
    });

    let tray = TrayIconBuilder::with_id("main")
        .menu(&menu)
        .on_menu_event(move |app, event| match event.id.as_ref() {
            "show_window" | tray_badge::LAYOUT_ALERT_ID => {
                show_window(app, "main");
            }
            "show_log" => {
                // Logs has its own window; opening it must not reveal the main UI.
                show_window(app, "logs");
            }
            "quit" => {
                let state = app.state::<Mutex<AppState>>();
                let state = state.lock().unwrap();
                if state.connected {
                    let handle = app.clone();
                    // Call shutdown command only if connected
                    tauri::async_runtime::spawn(async move {
                        let new = handle;
                        let cur_state = new.state::<AtomicAsyncWriter>();
                        let _ = commands::shutdown(cur_state).await;
                        force_close(&new);
                    });
                } else {
                    // Just close
                    force_close(&app);
                }
            }
            id @ ("autostart_off" | "autostart_server" | "autostart_client") => {
                // Three mutually-exclusive radio items. Optimistically reflect
                // the click (the daemon echoes the authoritative state back via
                // the ``command_success`` listener, which re-syncs all three).
                let mode = match id {
                    "autostart_server" => "server",
                    "autostart_client" => "client",
                    _ => "off",
                };
                let checks = [mode == "off", mode == "server", mode == "client"];
                for (item, checked) in autostart_items_event.iter().zip(checks) {
                    let _ = item.set_checked(checked);
                }
                let handle = app.clone();
                let mode = mode.to_string();
                tauri::async_runtime::spawn(async move {
                    let writer = handle.state::<AtomicAsyncWriter>();
                    if let Err(e) = commands::set_autostart(mode, writer).await {
                        eprintln!("Failed to set autostart mode: {}", e);
                    }
                });
            }
            _ => {
                println!("menu item {:?} not handled", event.id);
            }
        });

    #[allow(unused)]
    let mut icon_data = app.default_window_icon().unwrap().clone();

    #[cfg(target_os = "macos")]
    {
        icon_data =
            tauri::image::Image::from_bytes(include_bytes!("../icons/macos/32x32_idle.png"))?;
    }

    #[allow(unused_mut)]
    let mut tray = tray.icon(icon_data);

    #[cfg(target_os = "macos")]
    {
        tray = tray.icon_as_template(true);
        tray = tray.show_menu_on_left_click(true);
    }

    #[cfg(target_os = "windows")]
    {
        let handle = app.clone();
        tray = tray.show_menu_on_left_click(false);
        tray = tray.on_tray_icon_event(move |_, event| {
            // Get an app handle
            if let TrayIconEvent::Click { button, .. } = event {
                if let MouseButton::Left = button {
                    show_window(&handle, "main");
                }
            }
        });
    }

    tray.build(app)?;

    Ok(())
}

#[allow(dead_code)]
fn create_splashscreen_window<R>(app: &AppHandle<R>) -> Result<(), Box<dyn std::error::Error>>
where
    R: Runtime,
{
    let mut splashscreen_win_builder =
        WebviewWindowBuilder::new(app, "splashscreen", WebviewUrl::App("splashscreen".into()))
            .title("Perpetua")
            .inner_size(300.0, 200.0)
            .resizable(false)
            .visible(true)
            .center();

    #[cfg(target_os = "macos")]
    {
        splashscreen_win_builder = splashscreen_win_builder
            .hidden_title(true)
            .decorations(false)
            .title_bar_style(TitleBarStyle::Transparent);
    }

    #[cfg(not(target_os = "macos"))]
    {
        splashscreen_win_builder = splashscreen_win_builder
            .decorations(false)
            .transparent(true);
    }

    splashscreen_win_builder.build()?;

    Ok(())
}

fn show_window<R>(app: &AppHandle<R>, label: &str)
where
    R: Runtime,
{
    let window = app.get_webview_window(label).unwrap_or_else(|| {
        println!("Error getting window with label {}", label);
        handle_critical("Critical error occurred", "", app);
        panic!("Critical error occurred");
    });

    window.show().unwrap_or_else(|_| {
        println!("Error showing window with label {}", label);
        handle_critical("Critical error occurred", "", app);
    });
    window.set_focus().unwrap_or_else(|_| {
        println!("Error setting focus on window with label {}", label);
        handle_critical("Critical error occurred", "", app);
    });

    #[cfg(target_os = "macos")]
    app.set_activation_policy(tauri::ActivationPolicy::Regular)
        .unwrap_or(());
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run(daemon_config: Option<DaemonConfig>, start_minimized: bool) {
    let mut app = tauri::Builder::default();

    #[cfg(desktop)]
    {
        app = app.plugin(tauri_plugin_single_instance::init(|app, _, _| {
            let _ = app
                .get_webview_window("main")
                .expect("no main window")
                .set_focus();
        }))
    }

    app = app
        .plugin(tauri_plugin_os::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(prevent_default_ctxmenu())
        .manage(Mutex::new(AppState {
            hard_close: false,
            connected: false,
            start_minimized,
        }))
        .manage(Mutex::new(tray_badge::TrayVisual::default()))
        .invoke_handler(tauri::generate_handler![
            // -- Server Commands --
            commands::start_server,
            commands::stop_server,
            commands::share_certificate,
            commands::approve_client,
            commands::deny_client,
            commands::remove_client,
            commands::set_server_config,
            commands::set_client_layout,
            commands::set_layout,
            commands::ack_layout_update,
            // -- Client Commands --
            commands::start_client,
            commands::stop_client,
            commands::set_otp,
            commands::request_pairing,
            commands::choose_server,
            commands::list_paired_servers,
            commands::unpair_server,
            commands::set_client_config,
            // -- General Commands --
            commands::status,
            commands::service_choice,
            commands::shutdown,
            // -- Stream Commands --
            commands::enable_stream,
            commands::disable_stream,
            // -- Log Commands --
            commands::read_daemon_logs,
            commands::open_daemon_log,
            commands::copy_log_text,
            commands::get_log_file_path_cmd,
            // -- UI Commands --
            commands::switch_tray_icon,
            commands::get_local_ip,
            // -- Autostart-at-login --
            commands::get_autostart,
            commands::set_autostart,
            // -- OS-level permissions (macOS gate) --
            commands::get_permissions,
            commands::request_permissions,
            // -- Network interfaces (advertise picker) --
            commands::list_network_interfaces,
        ])
        .setup(move |app| {
            // Spawn daemon (release) or create empty handle (debug)
            let daemon = match daemon_config {
                Some(config) => DaemonProcess::spawn(&config),
                None => DaemonProcess::empty(),
            };
            app.manage(daemon);

            // Initialize connection to the daemon
            tauri::async_runtime::spawn(setup_connection(app.handle().clone()));
            Ok(())
        })
        .on_window_event(|window, event| match event {
            tauri::WindowEvent::CloseRequested { api, .. } => {
                let app_handle = window.app_handle();
                let state = app_handle.state::<Mutex<AppState>>();

                let (hard_close, connected) = {
                    let s = state.lock().unwrap();
                    (s.hard_close, s.connected)
                };

                if !hard_close && window.label() == "logs" {
                    api.prevent_close();
                    let _ = window.hide();
                    return;
                }

                if !hard_close && window.label() == "layout-editor" {
                    api.prevent_close();
                    let _ = app_handle.emit("layout-editor:cancel", {});
                    let _ = window.hide();
                    return;
                }

                if !hard_close {
                    if !connected {
                        force_close(app_handle);
                    } else {
                        // Prevent the window from closing
                        api.prevent_close();
                        window.hide().unwrap();

                        #[cfg(target_os = "macos")]
                        app_handle
                            .set_activation_policy(tauri::ActivationPolicy::Accessory)
                            .unwrap_or(());
                    }
                }
            }
            // The tinted glyph under the dot follows the menu bar's theme.
            tauri::WindowEvent::ThemeChanged(_) if window.label() == "main" => {
                tray_badge::apply_tray_icon(window.app_handle());
            }
            _ => {}
        });

    let app = app
        .build(tauri::generate_context!())
        .expect("error while running tauri application");

    app.run(|_app_handle, _e| match _e {
        tauri::RunEvent::ExitRequested { api, .. } => {
            let state = _app_handle.state::<Mutex<AppState>>();

            let (hard_close, connected) = {
                let s = state.lock().unwrap();
                (s.hard_close, s.connected)
            };

            if !hard_close {
                if !connected {
                    force_close(&_app_handle);
                } else {
                    // Prevent the app from closing
                    api.prevent_exit();

                    #[cfg(target_os = "macos")]
                    {
                        let app_handle = _app_handle.clone();
                        app_handle
                            .set_activation_policy(tauri::ActivationPolicy::Accessory)
                            .unwrap_or(());
                    }
                }
            }
        }
        tauri::RunEvent::Exit => {
            // Send IPC shutdown to daemon if we have an active connection
            // and this wasn't a hard close (which already sent shutdown).
            {
                let state = _app_handle.state::<Mutex<AppState>>();
                let state = state.lock().unwrap();
                if !state.hard_close && state.connected {
                    let app_handle = _app_handle.clone();
                    tauri::async_runtime::spawn(async move {
                        let cur_state = app_handle.state::<AtomicAsyncWriter>();
                        let _ = commands::shutdown(cur_state).await;
                    });
                }
            }

            // Always terminate the daemon child process.
            let daemon = _app_handle.state::<DaemonProcess>();
            daemon.terminate();
        }
        #[cfg(target_os = "macos")]
        tauri::RunEvent::Reopen {
            has_visible_windows,
            ..
        } => {
            let state = _app_handle.state::<Mutex<AppState>>();
            let state = state.lock().unwrap();
            if !has_visible_windows && state.connected {
                show_window(&_app_handle, "main");
            }
        }
        _ => {}
    });
}

#[cfg(test)]
mod tray_status_tests {
    use super::tray_status_label;
    use serde_json::json;

    #[test]
    fn reports_confirmed_service_states() {
        for (running, connected, expected) in [
            (false, false, "Client: Stopped"),
            (false, true, "Client: Stopped"),
            (true, false, "Client: Disconnected"),
            (true, true, "Client: Connected"),
        ] {
            assert_eq!(
                tray_status_label(
                    Some("client"),
                    &json!({
                        "client_info": {"running": running, "connected": connected}
                    })
                ),
                expected
            );
        }
        for (running, expected) in [(true, "Server: Running"), (false, "Server: Stopped")] {
            assert_eq!(
                tray_status_label(
                    Some("server"),
                    &json!({
                        "server_info": {"running": running}
                    })
                ),
                expected
            );
        }
    }

    #[test]
    fn unknown_state_is_not_reported_as_stopped() {
        assert_eq!(tray_status_label(None, &json!({})), "Loading status…");
        assert_eq!(
            tray_status_label(Some("client"), &json!({})),
            "Loading status…"
        );
        assert_eq!(
            tray_status_label(Some("server"), &json!({})),
            "Loading status…"
        );
        assert_eq!(
            tray_status_label(
                Some("client"),
                &json!({
                    "client_info": {"running": true}
                })
            ),
            "Loading status…"
        );
    }
}
