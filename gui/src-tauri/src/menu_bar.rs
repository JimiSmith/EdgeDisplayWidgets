//! The icon in the Mac's menu bar, the way back to a closed window. On Linux the backend's tray
//! icon does this.

use tauri::menu::{Menu, MenuItem, MenuItemKind, PredefinedMenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{ActivationPolicy, AppHandle, Manager};

const OPEN: &str = "open";
const CLOSE: &str = "close";
const QUIT: &str = "quit";

pub fn add_menus(app: &AppHandle) -> tauri::Result<()> {
    let (open, close, quit) = if is_german() {
        (
            "Einstellungen öffnen",
            "Einstellungen schließen",
            "Dashboard beenden",
        )
    } else {
        ("Open settings", "Close settings", "Quit dashboard")
    };
    app.on_menu_event(|app, event| match event.id().as_ref() {
        OPEN => show_window(app),
        CLOSE => hide_window(app),
        QUIT => {
            if let Err(error) = crate::stop_dashboard() {
                log::warn!("could not stop the dashboard: {error}");
            }
            app.exit(0);
        }
        _ => {}
    });
    add_icon(app, open, quit)?;
    replace_quit(app, close)
}

/// Cmd+Q closes the window like the red button. Quitting would take the icon away as well.
fn replace_quit(app: &AppHandle, label: &str) -> tauri::Result<()> {
    let menu = Menu::default(app)?;
    if let Some(MenuItemKind::Submenu(app_menu)) = menu.items()?.first() {
        // Quit is the last entry of the app's own menu.
        if let Some(last) = app_menu.items()?.len().checked_sub(1) {
            app_menu.remove_at(last)?;
        }
        app_menu.append(&MenuItem::with_id(app, CLOSE, label, true, Some("Cmd+Q"))?)?;
    }
    app.set_menu(menu)?;
    Ok(())
}

fn add_icon(app: &AppHandle, open: &str, quit: &str) -> tauri::Result<()> {
    let menu = Menu::with_items(
        app,
        &[
            &MenuItem::with_id(app, OPEN, open, true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, QUIT, quit, true, None::<&str>)?,
        ],
    )?;
    TrayIconBuilder::new()
        .icon(tauri::include_image!("icons/64x64.png"))
        .tooltip("EDGE//DASH")
        .menu(&menu)
        .build(app)?;
    Ok(())
}

pub fn show_window(app: &AppHandle) {
    let _ = app.set_activation_policy(ActivationPolicy::Regular);
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

/// Also leaves the Dock. The icon in the menu bar stays.
pub fn hide_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.hide();
    }
    let _ = app.set_activation_policy(ActivationPolicy::Accessory);
}

/// A program started from Finder has no LANG, so macOS is asked.
fn is_german() -> bool {
    std::process::Command::new("defaults")
        .args(["read", "-g", "AppleLanguages"])
        .output()
        .is_ok_and(|output| {
            String::from_utf8_lossy(&output.stdout)
                .trim_start_matches(|character: char| !character.is_alphabetic())
                .starts_with("de")
        })
}
