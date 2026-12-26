#!/usr/bin/env bash
# Builds ~/Applications/EdgeDash.app from this checkout. The app holds everything it needs, so the
# checkout can go afterwards. Run it again after an update.
#
#   --with-web   adds Qt's web engine (about 340 MB), for the YouTube player and
#                for store widgets that show a web page
#
#   EdgeDash.app/Contents/
#     MacOS/edgedash                  the settings window and the menu bar icon, starts the rest
#     Helpers/Edge Dash.app           starts the kiosk, asks for Input Monitoring
#     Helpers/Edge Dash Backend.app   starts the backend, asks for the local network
#     Resources/python, dashboard     Python with all packages, and the code
#
# The helpers are two apps because plugins run in the backend and must not read the keyboard. The
# code is outside of them, so an update of it does not change what macOS gave the permission to.
set -euo pipefail

with_web=()
case "${1:-}" in
    "") ;;
    --with-web) with_web=(--with-web) ;;
    *) echo "usage: $0 [--with-web]" >&2; exit 2 ;;
esac

project="$(cd "$(dirname "$0")/.." && pwd)"
installed="$HOME/Applications/EdgeDash.app"
staged="$project/build/macos/EdgeDash.app"
agent="app.labratox.edgedashboard.backend"

for tool in uv npm cargo clang; do
    command -v "$tool" >/dev/null || { echo "$tool is missing" >&2; exit 1; }
done

echo "Settings window"
(
    cd "$project/gui"
    [[ -d node_modules ]] || npm ci
    npm run tauri build
)
rm -rf "$staged"
mkdir -p "$(dirname "$staged")"
cp -Rp "$project/gui/src-tauri/target/release/bundle/macos/EdgeDash.app" "$staged"
resources="$staged/Contents/Resources"

echo "Python and packages"
uv python install --quiet 3.13
source_python="$(uv python find --managed-python --no-project 3.13)"
cp -Rp "$(dirname "$(dirname "$(realpath "$source_python")")")" "$resources/python"
library="$resources/python/lib/python3.13"
python="$resources/python/bin/python3.13"
rm -rf "$library/EXTERNALLY-MANAGED" "$library"/{idlelib,ensurepip,tkinter,turtledemo,test} \
    "$resources/python"/{include,share} "$resources/python"/lib/{tcl,tk,itcl,thread,pkgconfig,libtcl,libtk}* \
    "$resources/python"/lib/libpython*.dylib "$library"/lib-dynload/_tkinter*
uv export --quiet --project "$project" --frozen --no-dev --no-emit-project \
    --output-file "$project/build/macos/requirements.txt"
uv pip install --quiet --python "$python" --link-mode copy \
    --requirements "$project/build/macos/requirements.txt" PySide6
"$python" -I -B "$project/scripts/macos-trim-qt.py" "$library/site-packages" ${with_web[@]+"${with_web[@]}"}

# The packages' own commands, which name this checkout as their Python.
find "$resources/python/bin" -mindepth 1 ! -name python3.13 -delete

echo "Dashboard"
mkdir "$resources/dashboard"
rsync -a --exclude __pycache__ \
    "$project"/{backend,shell,frontend,widgets,config.yaml,LICENSE} "$resources/dashboard/"
# Relative to site-packages, makes the folder importable.
echo "../../../../dashboard" > "$library/site-packages/edge_dashboard.pth"
# Now, because a file that Python writes later would break the signature.
"$python" -I -m compileall -q -f -j 0 -s "$staged" -p "$installed" "$library" "$resources/dashboard"

# build_helper <app> <Info.plist> <what Python runs, as C strings>
build_helper() {
    local app="$staged/Contents/Helpers/$1" info="$2" target="$3"
    mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
    cp "$project/packaging/macos/$info" "$app/Contents/Info.plist"
    cp "$project/gui/src-tauri/icons/icon.icns" "$app/Contents/Resources/"
    clang -Wall -Wextra -Werror -O2 \
        -DLAUNCHER_PYTHON="\"$installed/Contents/Resources/python/bin/python3.13\"" \
        -DLAUNCHER_TARGET="$target" \
        -o "$app/Contents/MacOS/edge-dash" "$project/packaging/macos/launcher.c"
    # The hardened runtime keeps other programs from loading code into the launcher.
    codesign --force --sign - --options runtime "$app"
}
build_helper "Edge Dash.app" Info.plist \
    "\"$installed/Contents/Resources/dashboard/shell/qml_kiosk/main.py\""
build_helper "Edge Dash Backend.app" Backend-Info.plist '"-m", "backend.main"'

plist="$resources/$agent.plist"
plutil -create xml1 "$plist"
plutil -insert Label -string "$agent" "$plist"
plutil -insert ProgramArguments -array "$plist"
plutil -insert ProgramArguments -string \
    "$installed/Contents/Helpers/Edge Dash Backend.app/Contents/MacOS/edge-dash" -append "$plist"
plutil -insert StandardErrorPath -string "$HOME/Library/Logs/edge-dashboard.log" "$plist"
# launchd's own PATH has only the system's folders. Quick actions and plugins need the others.
plutil -insert EnvironmentVariables -dictionary "$plist"
plutil -insert EnvironmentVariables.PATH -string \
    "$HOME/.local/bin:$(dirname "$(command -v uv)"):/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
    "$plist"

codesign --force --sign - "$staged"
codesign --verify --strict "$staged"
"$python" -I -B -c "import backend.main, PySide6.QtQml, PySide6.QtTest, PySide6.QtWebSockets"

echo "Install"
was_running=no
if pkill -f "EdgeDash.app/Contents/MacOS/edgedash"; then was_running=yes; fi
pkill -f "Edge Dash.app/Contents/MacOS/edge-dash" || true
launchctl bootout "gui/$(id -u)/$agent" 2>/dev/null || true
sleep 2
mkdir -p "$HOME/Applications"
rm -rf "$installed"
mv "$staged" "$installed"
if [[ $was_running == yes ]]; then open -g "$installed" --args --background; fi

echo
du -sh "$installed"
echo "Open it from there. Start at login is a switch in it, under System."
