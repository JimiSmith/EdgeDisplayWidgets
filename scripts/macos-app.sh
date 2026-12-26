#!/usr/bin/env bash
# Builds build/macos/Edge Dash.app, which starts the kiosk of this checkout on a Mac.
# macOS then gives Input Monitoring to this app alone, not to a terminal and
# everything started from it.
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
echo "$app"
