#!/usr/bin/env bash
# Builds EdgeDash.app from this checkout and puts it into ~/Applications. The app holds everything it
# needs and runs from any folder, on any Mac with the same processor type. Run it again after an
# update.
#
#   --no-install only builds, and leaves build/macos/EdgeDash.app and EdgeDash.zip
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
install=yes
for option in "$@"; do
    case "$option" in
        --with-web) with_web=(--with-web) ;;
        --no-install) install=no ;;
        *) echo "usage: $0 [--with-web] [--no-install]" >&2; exit 2 ;;
    esac
done

project="$(cd "$(dirname "$0")/.." && pwd)"
installed="$HOME/Applications/EdgeDash.app"
staged="$project/build/macos/EdgeDash.app"
archive="$project/build/macos/EdgeDash.zip"
agent="app.labratox.edgedashboard.backend"

for tool in uv npm cargo clang; do
    command -v "$tool" >/dev/null || { echo "$tool is missing" >&2; exit 1; }
done

# Without it, clang and uv build for the macOS version of this Mac.
MACOSX_DEPLOYMENT_TARGET="$(plutil -extract bundle.macOS.minimumSystemVersion raw \
    "$project/gui/src-tauri/tauri.macos.conf.json")"
export MACOSX_DEPLOYMENT_TARGET
case "$(uname -m)" in
    arm64) python_platform=aarch64-apple-darwin ;;
    *) python_platform=x86_64-apple-darwin ;;
esac

echo "Settings window"
(
    cd "$project/gui"
    [[ -d node_modules ]] || npm ci
    npm run tauri build
)
rm -rf "$staged" "$archive"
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
    --python-platform "$python_platform" --only-binary :all: \
    --requirements "$project/build/macos/requirements.txt" PySide6
"$python" -I -B "$project/scripts/macos-trim-qt.py" "$library/site-packages" ${with_web[@]+"${with_web[@]}"}

# The packages' own commands, which name this checkout as their Python.
find "$resources/python/bin" -mindepth 1 ! -name python3.13 -delete

echo "Dashboard"
mkdir "$resources/dashboard"
rsync -a --exclude __pycache__ \
    "$project"/{backend,shell,frontend,widgets,config.yaml,LICENSE} "$resources/dashboard/"
# Relative to site-packages, makes the backend and the kiosk importable.
printf '%s\n' ../../../../dashboard ../../../../dashboard/shell \
    > "$library/site-packages/edge_dashboard.pth"
# Now, because a file that Python writes later would break the signature. Unchecked, because a copy
# of the app can have other file times.
"$python" -I -m compileall -q -f -j 0 --invalidation-mode unchecked-hash -s "$staged" \
    "$library" "$resources/dashboard"

# build_helper <app> <Info.plist> <Python module to run>
build_helper() {
    local app="$staged/Contents/Helpers/$1" info="$2" module="$3"
    mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
    cp "$project/packaging/macos/$info" "$app/Contents/Info.plist"
    cp "$project/gui/src-tauri/icons/icon.icns" "$app/Contents/Resources/"
    clang -Wall -Wextra -Werror -O2 \
        -DLAUNCHER_MODULE="\"$module\"" \
        -o "$app/Contents/MacOS/edge-dash" "$project/packaging/macos/launcher.c"
    # The hardened runtime keeps other programs from loading code into the launcher.
    codesign --force --sign - --options runtime "$app"
}
build_helper "Edge Dash.app" Info.plist qml_kiosk.main
build_helper "Edge Dash Backend.app" Backend-Info.plist backend.main

codesign --force --sign - "$staged"
codesign --verify --strict "$staged"
"$python" -I -B -c "import backend.main, PySide6.QtQml, PySide6.QtTest, PySide6.QtWebSockets"

if [[ $install == no ]]; then
    ditto -c -k --keepParent "$staged" "$archive"
    echo
    du -sh "$staged" "$archive"
    exit
fi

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
echo "Open it from there, or move it to another folder first. Start at login is a switch in it, under System."
