"""Reduces PySide6 to what the kiosk and its widgets use, for this Mac's processor only.

    python macos-trim-qt.py <site-packages> [--with-web]

The lists below name the starting points. The libraries they link to are found with otool, so a
new Qt version that links differently needs no change here.
"""

from __future__ import annotations

import argparse
import platform
import re
import shutil
import subprocess
from pathlib import Path

MODULES = {"QtCore", "QtDBus", "QtGui", "QtNetwork", "QtQml", "QtTest", "QtWebSockets", "QtWidgets"}
WEB_MODULES = {"QtPrintSupport", "QtWebChannel", "QtWebEngineCore", "QtWebEngineQuick",
               "QtWebEngineWidgets"}

#: QML imports open to widgets, also those from the store.
QML = {"Qt", "Qt5Compat", "QtCore", "QtMultimedia", "QtNetwork", "QtQml", "QtQuick", "QtWebSockets"}
WEB_QML = {"QtWebChannel", "QtWebEngine"}
UNUSED_QML = ("QtQuick/Pdf", "QtQuick/Scene2D", "QtQuick/Scene3D", "QtQuick/Timeline",
              "QtQuick/VirtualKeyboard", "QtQuick/tooling", "QtQuick/Controls/FluentWinUI3",
              "QtQuick/Controls/Imagine", "QtQuick/Controls/Material", "QtQuick/Controls/Universal",
              "QtQuick/Controls/designer", "QtQuick/Controls/iOS")

PLUGINS = ("iconengines/*", "imageformats/*", "multimedia/*", "networkinformation/*",
           "platforms/libqcocoa.dylib", "styles/*", "tls/*")
#: Brings the whole PDF library along.
UNUSED_PLUGIN = "libqpdf.dylib"

TRANSLATIONS = ("qt_en.qm", "qt_de.qm", "qtbase_en.qm", "qtbase_de.qm")
UNUSED_FILES = ("Headers", "*.prl", "*.qmltypes", "*.pyi", "qtwebengine_devtools_resources.pak",
                f"v8_context_snapshot.{'x86_64' if platform.machine() == 'arm64' else 'arm64'}.bin")

LINKED = re.compile(r"^\t@(?:rpath|loader_path|executable_path)/(\S+)", re.M)


def list_binaries(folder: Path) -> list[Path]:
    """All Mach-O files below a folder, without the links to them."""
    magic_numbers = {b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe"}
    binaries = []
    for path in folder.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as file:
            if file.read(4) in magic_numbers:
                binaries.append(path)
    return binaries


def find_library(qt_libraries: Path, linked: str) -> Path | None:
    """The framework or file in Qt/lib that a link such as `@rpath/QtGui.framework/…` names."""
    parts = Path(linked).parts
    frameworks = [part for part in parts if part.endswith(".framework")]
    library = qt_libraries / (frameworks[0] if frameworks else parts[-1])
    return library if library.exists() else None


def list_linked_libraries(roots: list[Path], qt_libraries: Path) -> set[Path]:
    found: set[Path] = set()
    pending = list(roots)
    while pending:
        output = subprocess.run(["otool", "-L", str(pending.pop())], check=True,
                                capture_output=True, text=True).stdout
        for linked in LINKED.findall(output):
            library = find_library(qt_libraries, linked)
            if library is None or library in found:
                continue
            found.add(library)
            pending += list_binaries(library) if library.is_dir() else [library.resolve()]
            found.add(library.resolve())
    return found


def delete(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def delete_unused(pyside: Path, with_web: bool) -> None:
    modules = MODULES | (WEB_MODULES if with_web else set())
    qml = QML | (WEB_QML if with_web else set())
    qt = pyside / "Qt"

    for path in list(pyside.iterdir()):
        is_kept_module = path.name.split(".")[0] in modules and path.suffix == ".so"
        is_support = path.suffix == ".py" or path.name.startswith("libpyside6") or path.name == "support"
        if not (is_kept_module or is_support or path == qt):
            delete(path)
    for path in list(qt.iterdir()):
        if path.name not in {"lib", "plugins", "qml", "translations"}:
            delete(path)

    for path in list((qt / "qml").iterdir()):
        if path.is_dir() and path.name not in qml:
            delete(path)
    for name in UNUSED_QML:
        delete(qt / "qml" / name)

    kept_plugins = {path for pattern in PLUGINS for path in (qt / "plugins").glob(pattern)
                    if path.name != UNUSED_PLUGIN}
    for path in list((qt / "plugins").glob("*/*")):
        if path not in kept_plugins:
            delete(path)

    for path in list((qt / "translations").iterdir()):
        if path.name not in TRANSLATIONS and not (with_web and path.is_dir()):
            delete(path)

    roots = [path for path in list_binaries(pyside) if qt / "lib" not in path.parents]
    kept_libraries = list_linked_libraries(roots, qt / "lib")
    for path in list((qt / "lib").iterdir()):
        if path not in kept_libraries:
            delete(path)

    for pattern in UNUSED_FILES:
        for path in list(pyside.rglob(pattern)):
            delete(path)


def thin(binary: Path) -> None:
    """Keeps one processor type of a file that holds several. Its signature stays valid."""
    architectures = subprocess.run(["lipo", "-archs", str(binary)], check=True,
                                   capture_output=True, text=True).stdout.split()
    if len(architectures) < 2:
        return
    thinned = binary.with_name(binary.name + ".thin")
    subprocess.run(["lipo", str(binary), "-thin", platform.machine(), "-output", str(thinned)], check=True)
    thinned.chmod(binary.stat().st_mode)
    thinned.replace(binary)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("site_packages", type=Path)
    parser.add_argument("--with-web", action="store_true")
    arguments = parser.parse_args()

    delete_unused(arguments.site_packages / "PySide6", arguments.with_web)
    for binary in list_binaries(arguments.site_packages):
        thin(binary)


if __name__ == "__main__":
    main()
