"""Application identity and where the per-user backend listens (stdlib only).

``APP_ID`` is the reverse-DNS id shared by the desktop entry, icon, AppStream metainfo and
desktop notifications. The backend runs once per user and listens on a private Unix socket
in ``$XDG_RUNTIME_DIR`` (``/run/user/<uid>``), so other local users cannot reach it.
"""

from __future__ import annotations

import os
from pathlib import Path

from servicedeck import __version__

APP_ID = "io.github.rjnmav.ServiceDeck"
APP_NAME = "ServiceDeck"
APP_SUMMARY = "Manage systemd services on this computer and your servers"
HOMEPAGE_URL = "https://github.com/rjnmav/ServiceDeck"

#: Environment variables that override the defaults below.
BACKEND_URL_ENV = "SERVICEDECK_BACKEND_URL"
SOCKET_ENV = "SERVICEDECK_SOCKET"

SOCKET_DIR_NAME = "servicedeck"
SOCKET_FILE_NAME = "api.sock"


def runtime_dir() -> Path:
    """The user's runtime directory (``$XDG_RUNTIME_DIR``, else ``/run/user/<uid>``)."""
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg:
        return Path(xdg)
    return Path(f"/run/user/{os.getuid()}")


def default_socket_path() -> Path:
    """The backend's Unix socket for this user."""
    override = os.environ.get(SOCKET_ENV, "").strip()
    if override:
        return Path(override)
    return runtime_dir() / SOCKET_DIR_NAME / SOCKET_FILE_NAME


def default_backend_url() -> str:
    """Where clients connect: ``$SERVICEDECK_BACKEND_URL``, else the user's socket.

    Values are ``unix:///path/to/api.sock`` or ``http://host:port`` (development).
    """
    override = os.environ.get(BACKEND_URL_ENV, "").strip()
    if override:
        return override
    return f"unix://{default_socket_path()}"


__all__ = [
    "APP_ID",
    "APP_NAME",
    "APP_SUMMARY",
    "BACKEND_URL_ENV",
    "HOMEPAGE_URL",
    "SOCKET_ENV",
    "__version__",
    "default_backend_url",
    "default_socket_path",
    "runtime_dir",
]
