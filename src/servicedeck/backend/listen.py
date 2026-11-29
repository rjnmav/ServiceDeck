"""Where the backend listens: a private per-user Unix socket (or TCP for development).

Installed, the backend runs once per user and is started by systemd socket activation
(``servicedeck.socket`` in the user's systemd instance). systemd creates
``$XDG_RUNTIME_DIR/servicedeck/api.sock`` and passes it as fd 3. Started by hand, the
backend binds that socket itself. Either way the socket is ``0600`` inside a ``0700``
directory, and every connection is also checked with ``SO_PEERCRED``: only the user who
runs the backend may talk to it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import stat
import struct
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: First file descriptor passed by systemd socket activation (``SD_LISTEN_FDS_START``).
SD_LISTEN_FDS_START = 3


class ListenError(RuntimeError):
    """The backend cannot listen where it was asked to."""


def systemd_listen_fd(*, unset_environment: bool = True) -> int | None:
    """The socket systemd passed us (``sd_listen_fds``), or None if not socket-activated.

    The ``LISTEN_*`` variables are removed afterwards so processes we start (journalctl,
    the sudo root agent) do not think the socket was meant for them.
    """
    try:
        pid = int(os.environ.get("LISTEN_PID", ""))
        count = int(os.environ.get("LISTEN_FDS", ""))
    except ValueError:
        return None
    finally:
        if unset_environment:
            for name in ("LISTEN_PID", "LISTEN_FDS", "LISTEN_FDNAMES"):
                os.environ.pop(name, None)
    if pid != os.getpid() or count < 1:
        return None
    if count > 1:
        logger.warning("systemd passed %d sockets; using the first one", count)
    return SD_LISTEN_FDS_START


def _ensure_private_dir(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.stat()
    if info.st_uid != os.getuid():
        raise ListenError(f"{directory} belongs to another user; refusing to listen there.")
    if stat.S_IMODE(info.st_mode) & 0o077:
        os.chmod(directory, 0o700)


def _socket_in_use(path: Path) -> bool:
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(1.0)
        probe.connect(str(path))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def bind_unix_socket(path: Path) -> socket.socket:
    """Create the listening socket at ``path`` (``0600``, parent ``0700``).

    A leftover socket from a crashed backend is replaced; a socket that another backend
    is still serving is not.
    """
    _ensure_private_dir(path.parent)
    if path.exists() or path.is_symlink():
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise ListenError(f"{path} exists and is not a socket; refusing to replace it.")
        if _socket_in_use(path):
            raise ListenError(f"Another ServiceDeck backend is already running at {path}.")
        path.unlink()

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old_umask = os.umask(0o177)  # the socket file is created 0600 from the start
    try:
        sock.bind(str(path))
    except OSError as exc:
        sock.close()
        raise ListenError(f"Cannot listen on {path}: {exc}") from exc
    finally:
        os.umask(old_umask)
    os.chmod(path, 0o600)
    sock.set_inheritable(True)
    return sock


def peer_uid(transport: Any) -> int | None:
    """UID of the process at the other end of a Unix-socket connection (else None)."""
    sock = transport.get_extra_info("socket") if transport is not None else None
    if sock is None or getattr(sock, "family", None) != socket.AF_UNIX:
        return None
    try:
        creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    except OSError:
        return None
    _pid, uid, _gid = struct.unpack("3i", creds)
    return uid


def same_user_protocol(base: type[asyncio.Protocol]) -> type[asyncio.Protocol]:
    """``base`` (uvicorn's HTTP protocol), closing Unix connections from other users."""
    owner = os.getuid()

    class SameUserProtocol(base):  # type: ignore[valid-type, misc]
        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            uid = peer_uid(transport)
            self._servicedeck_refused = uid is not None and uid not in (owner, 0)
            if self._servicedeck_refused:
                logger.warning("Refused a connection from uid %d (backend runs as %d)", uid, owner)
                transport.close()
                return
            super().connection_made(transport)  # type: ignore[arg-type]

        def connection_lost(self, exc: Exception | None) -> None:
            # A refused connection never reached the base class's bookkeeping.
            if getattr(self, "_servicedeck_refused", False):
                return
            super().connection_lost(exc)

        def data_received(self, data: bytes) -> None:
            if getattr(self, "_servicedeck_refused", False):
                return
            super().data_received(data)

    SameUserProtocol.__name__ = f"SameUser{base.__name__}"
    return SameUserProtocol


__all__ = [
    "ListenError",
    "bind_unix_socket",
    "peer_uid",
    "same_user_protocol",
    "systemd_listen_fd",
]
