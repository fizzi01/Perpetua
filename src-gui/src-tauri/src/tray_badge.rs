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

//! The tray icon: active/idle glyph plus the layout alert dot.
//!
//! The icon is always rebuilt from [`TrayVisual`], so changing one half
//! (service running, layout alert) never clears the other.

use std::sync::Mutex;

use tauri::{
    image::Image,
    menu::{Menu, MenuItem},
    AppHandle, Manager, Runtime, Theme,
};

/// Menu id of the layout alert entry.
pub const LAYOUT_ALERT_ID: &str = "layout_alert";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AlertLevel {
    Error,
    Update,
}

impl AlertLevel {
    /// Same colours as ALERT_COLOR in the GUI (alert-dot.tsx).
    fn rgb(self) -> [u8; 3] {
        match self {
            AlertLevel::Error => [0xEF, 0x44, 0x44],
            AlertLevel::Update => [0x3B, 0x82, 0xF6],
        }
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct TrayVisual {
    pub active: bool,
    pub alert: Option<AlertLevel>,
}

/// The alert entry of the tray menu, present only while there is an alert.
pub struct TrayAlertMenu<R: Runtime> {
    pub menu: Menu<R>,
    pub item: MenuItem<R>,
    pub shown: bool,
}

/// Alert and summary from a LayoutStatus payload (STATUS's server_info or the notification data).
pub fn layout_status_from(status: &serde_json::Value) -> (Option<AlertLevel>, Option<String>) {
    let alert = match status["layout_alert"].as_str() {
        Some("error") => Some(AlertLevel::Error),
        Some("update") => Some(AlertLevel::Update),
        _ => None,
    };
    (alert, status["layout_summary"].as_str().map(str::to_owned))
}

/// Paint the glyph one solid colour, keeping alpha: a non-template icon on macOS.
pub fn tint_glyph(rgba: &mut [u8], dark_bar: bool) {
    let v = if dark_bar { 255 } else { 0 };
    for px in rgba.chunks_exact_mut(4) {
        if px[3] > 0 {
            px[0] = v;
            px[1] = v;
            px[2] = v;
        }
    }
}

/// A filled dot in the top-right corner, with a transparent ring around it.
pub fn draw_dot(rgba: &mut [u8], w: u32, h: u32, color: [u8; 3]) {
    let r = (w.min(h) as f32 * 0.175).max(2.0);
    let (cx, cy) = (w as f32 - r - 1.0, r + 1.0);
    for y in 0..h {
        for x in 0..w {
            let d = ((x as f32 + 0.5 - cx).powi(2) + (y as f32 + 0.5 - cy).powi(2)).sqrt();
            let i = ((y * w + x) * 4) as usize;
            if d <= r {
                rgba[i..i + 4].copy_from_slice(&[color[0], color[1], color[2], 255]);
            } else if d <= r + 1.0 {
                rgba[i + 3] = 0;
            }
        }
    }
}

/// The glyph without the dot: active/idle on macOS, the app icon elsewhere (as before).
fn base_icon<R: Runtime>(app: &AppHandle<R>, active: bool) -> Option<Image<'static>> {
    #[cfg(target_os = "macos")]
    {
        let _ = app;
        let bytes: &[u8] = if active {
            include_bytes!("../icons/macos/32x32.png")
        } else {
            include_bytes!("../icons/macos/32x32_idle.png")
        };
        Image::from_bytes(bytes).ok()
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = active;
        app.default_window_icon()
            .map(|i| Image::new_owned(i.rgba().to_vec(), i.width(), i.height()))
    }
}

fn menu_bar_is_dark<R: Runtime>(app: &AppHandle<R>) -> bool {
    app.get_webview_window("main").and_then(|w| w.theme().ok()) == Some(Theme::Dark)
}

/// Rebuild the tray icon from the current [`TrayVisual`].
pub fn apply_tray_icon<R: Runtime>(app: &AppHandle<R>) {
    let visual = *app.state::<Mutex<TrayVisual>>().lock().unwrap();
    let Some(tray) = app.tray_by_id("main") else {
        return;
    };
    let Some(base) = base_icon(app, visual.active) else {
        return;
    };
    let (w, h) = (base.width(), base.height());
    let icon = match visual.alert {
        None => base,
        Some(level) => {
            let mut rgba = base.rgba().to_vec();
            if cfg!(target_os = "macos") {
                // A template icon is recoloured by the system, dot included.
                tint_glyph(&mut rgba, menu_bar_is_dark(app));
            }
            draw_dot(&mut rgba, w, h, level.rgb());
            Image::new_owned(rgba, w, h)
        }
    };
    if let Err(e) = tray.set_icon(Some(icon)) {
        eprintln!("Failed to set tray icon: {}", e);
    }
    #[cfg(target_os = "macos")]
    if let Err(e) = tray.set_icon_as_template(visual.alert.is_none()) {
        eprintln!("Failed to set tray icon as template: {}", e);
    }
}

/// Show the layout status on the tray: the dot, and the summary as a menu entry.
pub fn set_layout_status<R: Runtime>(app: &AppHandle<R>, status: &serde_json::Value) {
    let (alert, summary) = layout_status_from(status);
    let changed = {
        let state = app.state::<Mutex<TrayVisual>>();
        let mut visual = state.lock().unwrap();
        let changed = visual.alert != alert;
        visual.alert = alert;
        changed
    };
    if let Some(state) = app.try_state::<Mutex<TrayAlertMenu<R>>>() {
        let mut entry = state.lock().unwrap();
        if alert.is_some() {
            let _ = entry.item.set_text(summary.unwrap_or_default());
            if !entry.shown && entry.menu.insert(&entry.item, 0).is_ok() {
                entry.shown = true;
            }
        } else if entry.shown && entry.menu.remove(&entry.item).is_ok() {
            entry.shown = false;
        }
    }
    if changed {
        apply_tray_icon(app);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn the_dot_is_opaque_inside_and_ringed_by_transparency() {
        let (w, h) = (32u32, 32u32);
        let mut rgba = vec![200u8; (w * h * 4) as usize];
        draw_dot(&mut rgba, w, h, AlertLevel::Error.rgb());
        let r = w as f32 * 0.175;
        let (fx, fy) = (w as f32 - r - 1.0, r + 1.0);
        let at = |x: u32, y: u32| ((y * w + x) * 4) as usize;
        let (cx, cy) = (fx as u32, fy as u32);
        assert_eq!(&rgba[at(cx, cy)..at(cx, cy) + 4], &[0xEF, 0x44, 0x44, 255]);
        // Every pixel whose centre lies in the ring (r, r + 1] is transparent.
        let ring: Vec<_> = (0..h)
            .flat_map(|y| (0..w).map(move |x| (x, y)))
            .filter(|&(x, y)| {
                let d = ((x as f32 + 0.5 - fx).powi(2) + (y as f32 + 0.5 - fy).powi(2)).sqrt();
                d > r && d <= r + 1.0
            })
            .collect();
        assert!(!ring.is_empty());
        assert!(ring.iter().all(|&(x, y)| rgba[at(x, y) + 3] == 0));
        // The opposite corner is untouched.
        assert_eq!(&rgba[at(0, h - 1)..at(0, h - 1) + 4], &[200, 200, 200, 200]);
    }

    #[test]
    fn tinting_keeps_alpha_and_skips_transparent_pixels() {
        let mut rgba = vec![10, 20, 30, 128, 10, 20, 30, 0];
        tint_glyph(&mut rgba, true);
        assert_eq!(rgba, vec![255, 255, 255, 128, 10, 20, 30, 0]);
        tint_glyph(&mut rgba, false);
        assert_eq!(rgba, vec![0, 0, 0, 128, 10, 20, 30, 0]);
    }

    #[test]
    fn layout_status_reads_status_and_notification_alike() {
        let summary = "1 layout error: open the Layout Editor";
        let server_info =
            json!({"running": true, "layout_alert": "error", "layout_summary": summary});
        assert_eq!(
            layout_status_from(&server_info),
            (Some(AlertLevel::Error), Some(summary.to_owned()))
        );
        let notification = json!({"event_type": "layout_status_changed",
            "data": {"layout_alert": "update", "layout_summary": "adjusted"}});
        assert_eq!(
            layout_status_from(&notification["data"]),
            (Some(AlertLevel::Update), Some("adjusted".to_owned()))
        );
        let clean = json!({"layout_alert": null, "layout_summary": null});
        assert_eq!(layout_status_from(&clean), (None, None));
        // Client mode: STATUS has no server_info at all.
        assert_eq!(layout_status_from(&json!({})["server_info"]), (None, None));
    }
}
