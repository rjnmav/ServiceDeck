"""ServiceDeck PySide6 desktop GUI package.

``main`` and ``MainWindow`` are imported on first use, so modules such as
``servicedeck.gui.args`` and ``servicedeck.gui.preferences`` work without loading Qt.
"""

from typing import Any

__all__ = ["MainWindow", "main"]


def __getattr__(name: str) -> Any:
    if name == "main":
        from servicedeck.gui.main import main

        return main
    if name == "MainWindow":
        from servicedeck.gui.views.main_window import MainWindow

        return MainWindow
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
