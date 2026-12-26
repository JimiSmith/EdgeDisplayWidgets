#!/usr/bin/env bash
# Builds what the settings window starts on a Mac into build/macos:
#
#   Edge Dash.app          the kiosk, which asks for Input Monitoring
#   Edge Dash Backend.app  the backend, which asks for the local network
#   ….backend.plist        the launchd job that runs the backend
#
# Two apps, because plugins run in the backend and must not read the keyboard.
# The settings window starts both, also at login.
set -euo pipefail

project="$(cd "$(dirname "$0")/.." && pwd)"
build="$project/build/macos"
kiosk="$build/Edge Dash.app"
backend="$build/Edge Dash Backend.app"

# build_app <app> <Info.plist> <python> <what Python runs, as C strings>
build_app() {
    local app="$1" info="$2" python="$3" target="$4"
    if [[ ! -x "$python" ]]; then
        echo "No Python environment at $python" >&2
        exit 1
    fi
    rm -rf "$app"
    mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
    cp "$project/packaging/macos/$info" "$app/Contents/Info.plist"
    cp "$project/gui/src-tauri/icons/icon.icns" "$app/Contents/Resources/"
    clang -Wall -Wextra -Werror -O2 \
        -DLAUNCHER_PYTHON="\"$python\"" \
        -DLAUNCHER_TARGET="$target" \
        -o "$app/Contents/MacOS/edge-dash" "$project/packaging/macos/launcher.c"
    # The hardened runtime keeps other programs from loading code into the launcher.
    codesign --force --sign - --options runtime "$app"
    echo "$app"
}

build_app "$kiosk" Info.plist "$project/.venv-kiosk/bin/python" \
    "\"$project/shell/qml_kiosk/main.py\""
build_app "$backend" Backend-Info.plist "$project/.venv/bin/python" '"-m", "backend.main"'

agent="app.labratox.edgedashboard.backend"
plist="$build/$agent.plist"
rm -f "$plist"
plutil -create xml1 "$plist"
plutil -insert Label -string "$agent" "$plist"
plutil -insert ProgramArguments -array "$plist"
plutil -insert ProgramArguments -string "$backend/Contents/MacOS/edge-dash" -append "$plist"
plutil -insert WorkingDirectory -string "$project" "$plist"
plutil -insert StandardErrorPath -string "$HOME/Library/Logs/edge-dashboard.log" "$plist"
# launchd's own PATH has only the system's folders. Quick actions and plugins need the others.
plutil -insert EnvironmentVariables -dictionary "$plist"
plutil -insert EnvironmentVariables.PATH -string \
    "$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" "$plist"
