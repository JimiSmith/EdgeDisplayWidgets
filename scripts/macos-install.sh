#!/usr/bin/env bash
# Installs the dashboard of this checkout on a Mac: the Python environments,
# the kiosk and the backend in build/macos, and the settings window as
# ~/Applications/EdgeDash.app. The checkout has to stay where it is.
# Run it again after an update.
set -euo pipefail

project="$(cd "$(dirname "$0")/.." && pwd)"
app="$HOME/Applications/EdgeDash.app"

for tool in uv npm cargo clang; do
    command -v "$tool" >/dev/null || { echo "$tool is missing" >&2; exit 1; }
done

cd "$project"
uv sync --frozen
[[ -x .venv-kiosk/bin/python ]] || uv venv --python 3.13 .venv-kiosk
uv pip install --quiet --python .venv-kiosk/bin/python PySide6 pyyaml
scripts/macos-app.sh

cd gui
[[ -d node_modules ]] || npm ci
npm run tauri build
mkdir -p "$HOME/Applications"
rm -rf "$app"
cp -R src-tauri/target/release/bundle/macos/EdgeDash.app "$app"

echo
echo "Open $app. Start at login is a switch in there, under System."
