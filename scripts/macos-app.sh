#!/usr/bin/env bash
# Builds build/macos/Edge Dash.app, which starts the kiosk of this checkout on a Mac.
# macOS then gives Input Monitoring to this app alone, not to a terminal and
# everything started from it. Next to it goes the launchd job for the backend,
# which the settings window starts. Neither starts at login.
set -euo pipefail

project="$(cd "$(dirname "$0")/.." && pwd)"
python="$project/.venv-kiosk/bin/python"
app="$project/build/macos/Edge Dash.app"

if [[ ! -x "$python" ]]; then
    echo "No PySide6 environment at $python" >&2
    exit 1
fi

rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$project/packaging/macos/Info.plist" "$app/Contents/"
cp "$project/gui/src-tauri/icons/icon.icns" "$app/Contents/Resources/"
clang -Wall -Wextra -Werror -O2 \
    -DKIOSK_PYTHON="\"$python\"" \
    -DKIOSK_MAIN="\"$project/shell/qml_kiosk/main.py\"" \
    -o "$app/Contents/MacOS/edge-dash" "$project/packaging/macos/launcher.c"
# The hardened runtime keeps other programs from loading code into the launcher.
codesign --force --sign - --options runtime "$app"

agent="app.labratox.edgedashboard.backend"
plist="$project/build/macos/$agent.plist"
rm -f "$plist"
plutil -create xml1 "$plist"
plutil -insert Label -string "$agent" "$plist"
plutil -insert ProgramArguments -array "$plist"
for argument in "$project/.venv/bin/python" -m backend.main; do
    plutil -insert ProgramArguments -string "$argument" -append "$plist"
done
plutil -insert WorkingDirectory -string "$project" "$plist"
plutil -insert StandardErrorPath -string "$HOME/Library/Logs/edge-dashboard.log" "$plist"
echo "$app"
