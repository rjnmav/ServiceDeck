"""Remove the parts of the PySide6-Essentials wheel ServiceDeck never loads.

ServiceDeck uses QtCore, QtGui, QtWidgets and QtSvg (plus what Qt itself needs to draw on
X11 and Wayland). Everything else (QML/Quick, Designer, SQL, ...) is about two thirds of the
wheel. Afterwards every remaining shared object is checked with ldd: if it needs a Qt or ICU
library that was removed, the build fails instead of shipping a broken app.

    python trim_qt.py /path/to/site-packages/PySide6
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

#: Python binding modules that stay (PySide6/<name>.abi3.so and .pyi).
KEEP_BINDINGS = {"QtCore", "QtGui", "QtWidgets", "QtSvg", "QtSvgWidgets", "QtDBus", "QtNetwork"}

#: Qt libraries that stay (PySide6/Qt/lib/libQt6<name>.so*), plus ICU.
KEEP_LIBS = {
    "Core",
    "Gui",
    "Widgets",
    "Svg",
    "SvgWidgets",
    "DBus",
    "Network",
    "OpenGL",
    "XcbQpa",
    "WaylandClient",
    "WlShellIntegration",
}

#: Plugin directories that stay (PySide6/Qt/plugins/<dir>).
KEEP_PLUGIN_DIRS = {
    "platforms",
    "platformthemes",
    "platforminputcontexts",
    "imageformats",
    "iconengines",
    "xcbglintegrations",
    "wayland-decoration-client",
    "wayland-graphics-integration-client",
    "wayland-shell-integration",
    "generic",
    "tls",
    "networkinformation",
}
#: Platform plugins that stay: real desktops, plus offscreen/minimal for headless checks.
KEEP_PLATFORMS = re.compile(r"libq(xcb|wayland.*|offscreen|minimal)\.so$")

#: Plugins (and helper libraries) that only serve modules removed above.
DROP_FILES = (
    "plugins/imageformats/libqpdf.so",
    "plugins/platforminputcontexts/libqtvirtualkeyboardplugin.so",
)
DROP_PYSIDE_FILES = re.compile(r"^libpyside6qml\.")

TOOLS = ("designer", "linguist", "lupdate", "lrelease", "assistant", "qml", "balsam", "uic", "rcc")


def remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def trim(pyside: Path) -> None:
    qt = pyside / "Qt"
    for name in ("examples", "include", "typesystems", "glue", "doc", "scripts"):
        remove(pyside / name)
    for name in ("qml", "metatypes", "libexec", "resources/qtwebengine"):
        remove(qt / name)

    for item in pyside.iterdir():
        if item.is_file() and item.name.startswith(TOOLS):
            remove(item)
        binding = item.name.split(".", 1)[0]
        if item.suffix in (".so", ".pyi") and binding.startswith("Qt"):
            if binding not in KEEP_BINDINGS:
                remove(item)

    for lib in (qt / "lib").iterdir():
        match = re.match(r"libQt6(\w+?)\.so", lib.name)
        if match and match.group(1) not in KEEP_LIBS:
            remove(lib)

    plugins = qt / "plugins"
    for directory in plugins.iterdir():
        if directory.name not in KEEP_PLUGIN_DIRS:
            remove(directory)
    for plugin in (plugins / "platforms").iterdir():
        if not KEEP_PLATFORMS.search(plugin.name):
            remove(plugin)

    for relative in DROP_FILES:
        remove(qt / relative)
    for item in pyside.iterdir():
        if DROP_PYSIDE_FILES.match(item.name):
            remove(item)

    translations = qt / "translations"
    if translations.is_dir():
        for qm in translations.iterdir():
            if not qm.name.startswith("qtbase_"):
                remove(qm)


def check(pyside: Path) -> list[str]:
    """Qt/ICU libraries that remaining binaries need but that are gone."""
    problems: list[str] = []
    for obj in sorted(pyside.rglob("*.so*")):
        if not obj.is_file() or obj.is_symlink():
            continue
        out = subprocess.run(["ldd", str(obj)], capture_output=True, text=True).stdout
        for line in out.splitlines():
            if "not found" in line and re.search(r"lib(Qt6|icu|pyside6|shiboken6)", line):
                problems.append(f"{obj.relative_to(pyside)}: {line.strip()}")
    return problems


def main(argv: list[str]) -> int:
    pyside = Path(argv[1])
    before = sum(f.stat().st_size for f in pyside.rglob("*") if f.is_file())
    trim(pyside)
    after = sum(f.stat().st_size for f in pyside.rglob("*") if f.is_file())
    print(f"PySide6: {before / 2**20:.0f} MB -> {after / 2**20:.0f} MB")
    problems = check(pyside)
    for problem in problems:
        print(f"missing after trim: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
