//! Window frame for the settings interface.
//!
//! Deliberately thin: all the logic lives in the Python backend, which runs as
//! its own process and is reached over HTTP on 127.0.0.1 (see
//! `backend/main.py`). The same interface therefore runs unchanged in a
//! browser tab against the same backend. That is useful while developing, and it is the
//! reason the kiosk needs no part of this.

use std::collections::HashSet;
use std::io::Read;
#[cfg(target_os = "macos")]
use std::path::Path;
use std::path::PathBuf;
use std::sync::Mutex;

use tauri::{DragDropEvent, Manager};

#[cfg(target_os = "macos")]
mod menu_bar;

/// Largest file that can be dropped into the window. Plugin archives are
/// small; the limit only keeps a video dragged in by mistake from ending up
/// in memory whole. The same 64 MB the store accepts.
const MAX_DROPPED: u64 = 64 * 1024 * 1024;

/// Paths that were really dropped into the window just now.
///
/// Only these may be read by the page. Without the list, any script in the
/// window could ask for any file of the user.
#[derive(Default)]
struct Dropped(Mutex<HashSet<PathBuf>>);

fn remember_dropped(app: &tauri::AppHandle, event: &DragDropEvent) {
    if let DragDropEvent::Drop { paths, .. } = event {
        if let Some(state) = app.try_state::<Dropped>() {
            if let Ok(mut list) = state.0.lock() {
                list.clear();
                list.extend(paths.iter().cloned());
            }
        }
    }
}

/// Read a file that was dragged from the file manager into the window.
///
/// WebKitGTK does not hand a dropped file to the page, only its path as
/// `text/uri-list` (measured with Dolphin under Plasma 6, the same as in
/// DECK//SWITCH). The page cannot open a `file://` path itself, so the window
/// reads the file and returns its bytes. Only paths from the last drop, only
/// regular files up to `MAX_DROPPED`.
///
/// Errors come back as a code (`not-dropped`, `not-a-file`, `too-large`,
/// `io:…`); the page puts them into words in its own language.
// `async`: a plain command runs on the GTK main thread, and reading up to
// 64 MB there freezes the window.
#[tauri::command(async)]
fn read_dropped_file(
    path: String,
    dropped: tauri::State<'_, Dropped>,
) -> Result<tauri::ipc::Response, String> {
    let path = PathBuf::from(&path);
    let allowed = dropped
        .0
        .lock()
        .map(|mut list| list.remove(&path))
        .unwrap_or(false);
    if !allowed {
        return Err("not-dropped".into());
    }
    // Checked before opening: a named pipe would make `open` hang.
    let info = std::fs::metadata(&path).map_err(|e| format!("io:{e}"))?;
    if !info.is_file() {
        return Err("not-a-file".into());
    }
    if info.len() > MAX_DROPPED {
        return Err("too-large".into());
    }
    let file = std::fs::File::open(&path).map_err(|e| format!("io:{e}"))?;
    // Read with a ceiling: the size from a moment ago may have changed, and
    // some files report none at all.
    let mut data = Vec::new();
    file.take(MAX_DROPPED + 1)
        .read_to_end(&mut data)
        .map_err(|e| format!("io:{e}"))?;
    if data.len() as u64 > MAX_DROPPED {
        return Err("too-large".into());
    }
    Ok(tauri::ipc::Response::new(data))
}

/// What the kiosk needs from the graphical session to find its screen.
#[cfg(not(target_os = "macos"))]
const SESSION_VARS: [&str; 6] = [
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
    "XDG_CURRENT_DESKTOP",
    "XDG_SESSION_TYPE",
    "DBUS_SESSION_BUS_ADDRESS",
];

/// Units the dashboard consists of, in the order they should come up.
#[cfg(not(target_os = "macos"))]
const UNITS: [&str; 2] = ["edge-dashboard.service", "edge-kiosk.service"];

/// Start the dashboard, for when this window finds nothing to talk to.
///
/// The window is normally opened from the tray icon, which only exists while
/// the backend runs, so an unreachable backend means it was stopped on
/// purpose (the tray's own Quit does exactly that) or never started. Either
/// way the useful answer is to start it rather than to explain a systemctl
/// line, so this is what the offline banner calls.
///
/// Both units together: the kiosk was taken down with the backend, and a
/// backend with a dark display is not what anyone meant by "start it".
/// `systemctl start` on a running unit does nothing, so this is safe to call
/// whenever the window cannot reach anything.
#[cfg(not(target_os = "macos"))]
#[tauri::command(async)]
fn start_dashboard() -> Result<(), String> {
    // The units only see the user manager's environment. KDE and GNOME put
    // the display there, sway, Hyprland without uwsm and plain X11 window
    // managers often do not, and then the kiosk has no screen to open. This
    // window runs inside the session, so it hands over what it has.
    let session: Vec<&str> = SESSION_VARS
        .iter()
        .copied()
        .filter(|name| std::env::var_os(name).is_some())
        .collect();
    if !session.is_empty() {
        let _ = std::process::Command::new("systemctl")
            .arg("--user")
            .arg("import-environment")
            .args(&session)
            .status();
    }

    let output = std::process::Command::new("systemctl")
        .arg("--user")
        .arg("start")
        .args(UNITS)
        .output()
        .map_err(|error| format!("systemctl could not be run: {error}"))?;

    if output.status.success() {
        return Ok(());
    }
    let message = String::from_utf8_lossy(&output.stderr).trim().to_string();
    Err(if message.is_empty() {
        "systemctl failed without a message".to_string()
    } else {
        message
    })
}

#[cfg(target_os = "macos")]
const BACKEND_AGENT: &str = "app.labratox.edgedashboard.backend";

/// How the login item starts this program: the dashboard and the icon, without the window.
/// `backend/autostart.py` writes the item.
#[cfg(target_os = "macos")]
const BACKGROUND_ARGUMENT: &str = "--background";

/// Start the dashboard on a Mac: the backend as a launchd job, the kiosk as its own app.
///
/// The two are separate because the app holds the Input Monitoring permission, which plugins in
/// the backend must not share. Does nothing to a part that already runs.
#[cfg(target_os = "macos")]
#[tauri::command(async)]
fn start_dashboard() -> Result<(), String> {
    let contents = find_bundle_contents()?;
    let domain = get_launchd_domain()?;

    // Fails when the job is already loaded. kickstart reports every other problem.
    let _ = std::process::Command::new("launchctl")
        .args(["bootstrap", &domain])
        .arg(contents.join(format!("Resources/{BACKEND_AGENT}.plist")))
        .output();
    run_to_end(
        std::process::Command::new("launchctl")
            .args(["kickstart", &format!("{domain}/{BACKEND_AGENT}")]),
    )?;
    run_to_end(
        std::process::Command::new("open")
            .arg("-g")
            .arg(contents.join("Helpers/Edge Dash.app")),
    )
}

/// Stop what `start_dashboard` started, the display first so it shows no waiting screen.
#[cfg(target_os = "macos")]
fn stop_dashboard() -> Result<(), String> {
    let kiosk = find_bundle_contents()?.join("Helpers/Edge Dash.app/Contents/MacOS/edge-dash");
    // Both fail when the part does not run, which is what this is for.
    let _ = std::process::Command::new("pkill")
        .arg("-f")
        .arg(kiosk)
        .output();
    let _ = std::process::Command::new("launchctl")
        .args([
            "bootout",
            &format!("{}/{BACKEND_AGENT}", get_launchd_domain()?),
        ])
        .output();
    Ok(())
}

#[cfg(target_os = "macos")]
fn find_bundle_contents() -> Result<PathBuf, String> {
    let program = std::env::current_exe().map_err(|error| error.to_string())?;
    program
        .ancestors()
        .nth(2)
        .filter(|contents| contents.join("Helpers").is_dir())
        .map(Path::to_path_buf)
        .ok_or_else(|| {
            "this build has no dashboard in it, run scripts/macos-install.sh".to_string()
        })
}

#[cfg(target_os = "macos")]
fn get_launchd_domain() -> Result<String, String> {
    use std::os::unix::fs::MetadataExt;

    let home = std::env::var_os("HOME").ok_or("HOME is not set")?;
    let user_id = std::fs::metadata(home)
        .map_err(|error| error.to_string())?
        .uid();
    Ok(format!("gui/{user_id}"))
}

#[cfg(target_os = "macos")]
fn run_to_end(command: &mut std::process::Command) -> Result<(), String> {
    let program = command.get_program().to_string_lossy().into_owned();
    let output = command
        .output()
        .map_err(|error| format!("{program} could not be run: {error}"))?;
    if output.status.success() {
        return Ok(());
    }
    Err(format!(
        "{program}: {}",
        String::from_utf8_lossy(&output.stderr).trim()
    ))
}

#[cfg(target_os = "macos")]
const LINK_OPENER: &str = "open";
#[cfg(not(target_os = "macos"))]
const LINK_OPENER: &str = "xdg-open";

/// Open a link in the user's browser.
///
/// A plain `<a href>` in this window would navigate the webview itself, which
/// would replace the settings UI with a web page and no way back. The URL is
/// checked here rather than trusted: the page is ours, but `xdg-open` acts on
/// whatever scheme it is handed, and `file://` or a desktop entry would be a
/// very different thing to open.
#[tauri::command(async)]
fn open_url(url: String) -> Result<(), String> {
    if !(url.starts_with("https://") || url.starts_with("http://")) {
        return Err("only http and https links can be opened".into());
    }
    let mut child = std::process::Command::new(LINK_OPENER)
        .arg(&url)
        .spawn()
        .map_err(|error| format!("could not open the link: {error}"))?;
    // Reaped in the background, or every click leaves a zombie behind.
    std::thread::spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(Dropped::default())
        // Whether a drop is reported on the window or on the webview depends
        // on how the window is built. Both remember the paths.
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::DragDrop(drop) = event {
                remember_dropped(window.app_handle(), drop);
            }
            #[cfg(target_os = "macos")]
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                menu_bar::hide_window(window.app_handle());
            }
        })
        .on_webview_event(|webview, event| {
            if let tauri::WebviewEvent::DragDrop(drop) = event {
                remember_dropped(webview.app_handle(), drop);
            }
        })
        // Single instance, because the tray icon is the normal way in: every
        // click on it runs this binary, and without this each click would
        // stack up another window. The second process hands its argv to the
        // first one and exits; the first one shows itself instead.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            #[cfg(target_os = "macos")]
            menu_bar::show_window(app);
            #[cfg(not(target_os = "macos"))]
            if let Some(window) = app.get_webview_window("main") {
                // `show` before `unminimize`: a window closed to the tray is
                // hidden, not minimised, and unminimising a hidden window
                // does nothing visible.
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .setup(|app| {
            if cfg!(debug_assertions) {
                app.handle().plugin(
                    tauri_plugin_log::Builder::default()
                        .level(log::LevelFilter::Info)
                        .build(),
                )?;
            }
            #[cfg(target_os = "macos")]
            {
                menu_bar::add_menus(app.handle())?;
                if std::env::args().any(|argument| argument == BACKGROUND_ARGUMENT) {
                    menu_bar::hide_window(app.handle());
                    std::thread::spawn(|| {
                        if let Err(error) = start_dashboard() {
                            eprintln!("could not start the dashboard: {error}");
                        }
                    });
                } else {
                    menu_bar::show_window(app.handle());
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            start_dashboard,
            open_url,
            read_dropped_file
        ])
        .build(tauri::generate_context!())
        .expect("could not start the settings window")
        .run(|_app, _event| {
            // Opened again, from Finder, Spotlight or the Dock, while it runs.
            #[cfg(target_os = "macos")]
            if let tauri::RunEvent::Reopen { .. } = _event {
                menu_bar::show_window(_app);
            }
        });
}
