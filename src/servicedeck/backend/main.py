"""Executable entrypoint for the ServiceDeck backend server.

By default the backend listens on the user's private Unix socket
(``$XDG_RUNTIME_DIR/servicedeck/api.sock``). Installed, systemd starts it on demand through
socket activation (``servicedeck.socket``, ``--systemd-socket``). ``--host``/``--port``
switch to TCP, for development only: TCP has no per-user access control.
"""

import argparse
import socket
import sys
from pathlib import Path

import uvicorn

from servicedeck.app_info import default_socket_path
from servicedeck.backend.app.application import create_app
from servicedeck.backend.config.settings import Settings
from servicedeck.backend.listen import (
    ListenError,
    bind_unix_socket,
    same_user_protocol,
    systemd_listen_fd,
)
from servicedeck.backend.logging import get_logger, setup_logging

logger = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """The `servicedeck-backend` argument parser."""
    parser = argparse.ArgumentParser(
        prog="servicedeck-backend",
        description="ServiceDeck 2.0 systemd service management backend",
    )
    listen = parser.add_argument_group("where to listen (default: the user's Unix socket)")
    listen.add_argument(
        "--uds",
        metavar="PATH",
        default=None,
        help=f"Unix socket path (default: {default_socket_path()})",
    )
    listen.add_argument(
        "--systemd-socket",
        action="store_true",
        help="Use the socket passed by systemd socket activation (servicedeck.socket)",
    )
    listen.add_argument(
        "--host",
        type=str,
        default=None,
        help="Listen on TCP at this address instead (development only; default 127.0.0.1)",
    )
    listen.add_argument(
        "--port",
        type=int,
        default=None,
        help="Listen on TCP at this port instead (development only; default 8000)",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        choices=["debug", "info", "warning", "error"],
        default=None,
        help="Logging level (default: info)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="Enable debug mode and reload",
    )
    return parser


def parse_args(args: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    return build_parser().parse_args(args)


def _listen_socket(
    args: argparse.Namespace, settings: Settings
) -> tuple[socket.socket | None, int | None]:
    """Pick the socket: systemd's (fd), the user's Unix socket, or None for TCP.

    Returns ``(owned_socket, fd)``. ``fd`` is what uvicorn serves; ``owned_socket`` keeps a
    socket we created alive (None for systemd's or TCP).
    """
    fd = systemd_listen_fd()
    if args.systemd_socket and fd is None:
        raise ListenError("--systemd-socket given, but systemd passed no socket (LISTEN_FDS).")
    if fd is not None:
        passed = socket.socket(fileno=fd)
        name = passed.getsockname()
        passed.detach()  # uvicorn serves the fd; this object must not close it
        settings.listen_address = f"unix:{name}" if isinstance(name, str) else str(name)
        return None, fd
    if args.host or args.port:
        settings.listen_address = f"{settings.host}:{settings.port}"
        return None, None
    path = Path(args.uds) if args.uds else default_socket_path()
    sock = bind_unix_socket(path)
    settings.listen_address = f"unix:{path}"
    return sock, sock.fileno()


def main(argv: list[str] | None = None) -> int:
    """Start the ServiceDeck backend server."""
    args = parse_args(argv)

    # Base settings from environment
    settings = Settings()

    # Override with CLI args if specified
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    if args.log_level:
        settings.log_level = args.log_level.upper()
    if args.debug:
        settings.debug = True

    setup_logging(log_level=settings.log_level, debug=settings.debug)

    try:
        owned_socket, fd = _listen_socket(args, settings)
    except ListenError as exc:
        logger.critical("%s", exc)
        return 1

    logger.info(
        "Starting %s on %s (debug=%s)",
        settings.app_name,
        settings.listen_address,
        settings.debug,
    )

    app = create_app(settings=settings)
    from uvicorn.protocols.http.auto import AutoHTTPProtocol

    listen_kwargs: dict[str, object] = (
        {"fd": fd} if fd is not None else {"host": settings.host, "port": settings.port}
    )
    try:
        uvicorn.run(
            app,
            log_level=settings.log_level.lower(),
            http=same_user_protocol(AutoHTTPProtocol),
            **listen_kwargs,  # type: ignore[arg-type]
        )
        return 0
    except KeyboardInterrupt:
        logger.info("ServiceDeck backend stopped by user.")
        return 0
    except Exception as exc:
        logger.critical("Fatal error running ServiceDeck backend: %s", exc)
        return 1
    finally:
        if owned_socket is not None:
            path = settings.listen_address.removeprefix("unix:") if settings.listen_address else ""
            owned_socket.close()
            if path:
                Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
