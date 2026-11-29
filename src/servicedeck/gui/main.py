"""Entrypoint for launching the ServiceDeck PySide6 desktop GUI client."""

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from servicedeck.api_client import ServiceDeckClient
from servicedeck.app_info import APP_ID, APP_NAME, __version__
from servicedeck.gui.args import parse_args
from servicedeck.gui.backend_launcher import BackendLauncher, BackendStartError
from servicedeck.gui.resources.theme import resource_path
from servicedeck.gui.views.main_window import MainWindow


def _ensure_backend(launcher: BackendLauncher) -> str | None:
    """Reach or start the backend; on failure ask Retry/Quit. None means quit."""
    while True:
        try:
            return launcher.ensure_running()
        except BackendStartError as exc:
            box = QMessageBox(
                QMessageBox.Icon.Critical,
                f"{APP_NAME} could not start",
                "Couldn't start the ServiceDeck background service.",
                QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Close,
            )
            box.setInformativeText(str(exc))
            box.setDefaultButton(QMessageBox.StandardButton.Retry)
            if box.exec() != QMessageBox.StandardButton.Retry:
                return None


def main(argv: list[str] | None = None) -> int:
    """Run the ServiceDeck PySide6 desktop application."""
    args = parse_args(argv)

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    # A fixed program name: launched as ``python -m``, argv[0] would be a file path, and
    # X11 uses it for the window class that docks match to the menu entry.
    qt_args = sys.argv[1:] if argv is None else list(argv)
    app = QApplication(["servicedeck-gui", *qt_args])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    # Matches the installed <APP_ID>.desktop, so docks and Wayland show the right icon.
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID, QIcon(str(resource_path("servicedeck.svg")))))

    launcher = BackendLauncher(args.url)
    url = _ensure_backend(launcher)
    if url is None:
        return 1
    app.aboutToQuit.connect(launcher.stop)

    client = ServiceDeckClient(base_url=url)
    window = MainWindow(client=client)
    window.show_initial()

    try:
        return app.exec()
    finally:
        launcher.stop()


if __name__ == "__main__":
    sys.exit(main())
