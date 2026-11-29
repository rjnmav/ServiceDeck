"""Per-user Unix socket: creation, permissions, socket activation, same-user check, client."""

import asyncio
import os
import socket
import stat
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import uvicorn

from servicedeck import app_info
from servicedeck.api_client import ServiceDeckClient
from servicedeck.api_client.transport import UNIX_BASE_URL, resolve_endpoint
from servicedeck.backend import listen
from servicedeck.backend.listen import (
    ListenError,
    bind_unix_socket,
    peer_uid,
    same_user_protocol,
    systemd_listen_fd,
)


@pytest.fixture
def short_dir() -> Iterator[Path]:
    """AF_UNIX paths are limited to 108 bytes; pytest's tmp_path can be longer."""
    with tempfile.TemporaryDirectory(prefix="sd-", dir="/tmp") as directory:
        yield Path(directory)


# --- Defaults ---


def test_default_socket_and_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(app_info.SOCKET_ENV, raising=False)
    monkeypatch.delenv(app_info.BACKEND_URL_ENV, raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/4242")
    assert app_info.default_socket_path() == Path("/run/user/4242/servicedeck/api.sock")
    assert app_info.default_backend_url() == "unix:///run/user/4242/servicedeck/api.sock"

    monkeypatch.setenv(app_info.SOCKET_ENV, "/tmp/x.sock")
    assert app_info.default_backend_url() == "unix:///tmp/x.sock"
    monkeypatch.setenv(app_info.BACKEND_URL_ENV, "http://127.0.0.1:9000")
    assert app_info.default_backend_url() == "http://127.0.0.1:9000"


def test_resolve_endpoint() -> None:
    assert resolve_endpoint("unix:///run/user/1/servicedeck/api.sock") == (
        UNIX_BASE_URL,
        "/run/user/1/servicedeck/api.sock",
    )
    assert resolve_endpoint("/tmp/a.sock") == (UNIX_BASE_URL, "/tmp/a.sock")
    assert resolve_endpoint("http://127.0.0.1:8000/") == ("http://127.0.0.1:8000", None)
    with pytest.raises(ValueError):
        resolve_endpoint("unix://")


# --- Binding ---


def test_bind_creates_private_socket(short_dir: Path) -> None:
    path = short_dir / "servicedeck" / "api.sock"
    sock = bind_unix_socket(path)
    try:
        assert stat.S_ISSOCK(path.stat().st_mode)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    finally:
        sock.close()


def test_bind_replaces_stale_socket_but_not_live_one(short_dir: Path) -> None:
    path = short_dir / "api.sock"
    stale = bind_unix_socket(path)
    stale.close()  # file left behind, nobody listening
    live = bind_unix_socket(path)
    live.listen(1)
    try:
        with pytest.raises(ListenError, match="already running"):
            bind_unix_socket(path)
    finally:
        live.close()


def test_bind_refuses_to_replace_a_regular_file(short_dir: Path) -> None:
    path = short_dir / "api.sock"
    path.write_text("not a socket")
    with pytest.raises(ListenError, match="not a socket"):
        bind_unix_socket(path)


def test_bind_tightens_loose_directory(short_dir: Path) -> None:
    directory = short_dir / "loose"
    directory.mkdir(mode=0o755)
    sock = bind_unix_socket(directory / "api.sock")
    sock.close()
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700


# --- Socket activation ---


def test_systemd_listen_fd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LISTEN_PID", str(os.getpid()))
    monkeypatch.setenv("LISTEN_FDS", "1")
    monkeypatch.setenv("LISTEN_FDNAMES", "servicedeck.socket")
    assert systemd_listen_fd() == 3
    # Cleared, so child processes (journalctl, sudo) do not inherit them.
    assert "LISTEN_FDS" not in os.environ and "LISTEN_PID" not in os.environ


@pytest.mark.parametrize(("pid_offset", "fds"), [(1, "1"), (0, "0"), (0, "")])
def test_systemd_listen_fd_ignores_foreign_or_empty(
    monkeypatch: pytest.MonkeyPatch, pid_offset: int, fds: str
) -> None:
    monkeypatch.setenv("LISTEN_PID", str(os.getpid() + pid_offset))
    monkeypatch.setenv("LISTEN_FDS", fds)
    assert systemd_listen_fd() is None


def test_backend_main_requires_systemd_socket_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    from servicedeck.backend import main as backend_main

    monkeypatch.delenv("LISTEN_FDS", raising=False)
    run = MagicMock()
    monkeypatch.setattr(backend_main.uvicorn, "run", run)
    assert backend_main.main(["--systemd-socket"]) == 1
    run.assert_not_called()


def test_backend_main_serves_own_socket_by_default(
    monkeypatch: pytest.MonkeyPatch, short_dir: Path
) -> None:
    from servicedeck.backend import main as backend_main

    monkeypatch.delenv("LISTEN_FDS", raising=False)
    monkeypatch.setenv(app_info.SOCKET_ENV, str(short_dir / "sd" / "api.sock"))
    run = MagicMock()
    monkeypatch.setattr(backend_main.uvicorn, "run", run)
    assert backend_main.main([]) == 0
    kwargs = run.call_args.kwargs
    assert "fd" in kwargs and "host" not in kwargs
    assert kwargs["http"].__name__.startswith("SameUser")


def test_backend_main_tcp_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    from servicedeck.backend import main as backend_main

    monkeypatch.delenv("LISTEN_FDS", raising=False)
    run = MagicMock()
    monkeypatch.setattr(backend_main.uvicorn, "run", run)
    assert backend_main.main(["--port", "8123"]) == 0
    assert run.call_args.kwargs["port"] == 8123
    assert "fd" not in run.call_args.kwargs


# --- Same-user check ---


def _transport_for(sock: Any) -> Any:
    transport = MagicMock()
    transport.get_extra_info.side_effect = lambda name: sock if name == "socket" else None
    return transport


def test_peer_uid_of_a_real_connection() -> None:
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        assert peer_uid(_transport_for(left)) == os.getuid()
    finally:
        left.close()
        right.close()


def test_peer_uid_is_none_for_tcp() -> None:
    tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        assert peer_uid(_transport_for(tcp)) is None
    finally:
        tcp.close()


class _Base(asyncio.Protocol):
    def __init__(self) -> None:
        self.made = False
        self.lost = False

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.made = True

    def connection_lost(self, exc: Exception | None) -> None:
        self.lost = True


def test_other_users_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    protocol_cls = same_user_protocol(_Base)

    monkeypatch.setattr(listen, "peer_uid", lambda _t: os.getuid() + 1)
    refused = protocol_cls()
    transport = MagicMock()
    refused.connection_made(transport)
    transport.close.assert_called_once()
    refused.connection_lost(None)
    assert not refused.made and not refused.lost

    monkeypatch.setattr(listen, "peer_uid", lambda _t: os.getuid())
    accepted = protocol_cls()
    accepted.connection_made(MagicMock())
    assert accepted.made


# --- End to end: client over a real Unix socket ---


def test_client_talks_to_backend_over_unix_socket(
    short_dir: Path, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uvicorn.protocols.http.auto import AutoHTTPProtocol

    path = short_dir / "sd" / "api.sock"
    sock = bind_unix_socket(path)
    config = uvicorn.Config(
        app, fd=sock.fileno(), log_level="warning", http=same_user_protocol(AutoHTTPProtocol)
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            threading.Event().wait(0.05)
        client = ServiceDeckClient(base_url=f"unix://{path}")
        try:
            assert client.base_url == f"unix://{path}"
            assert client.health().status in ("ok", "degraded", "down")
            assert any(s.name == "pipewire.service" for s in client.list_services(scope="user"))
            events = client.watch_services(scope="user")
            try:
                assert next(iter(events)).kind == "ready"  # SSE over the socket
            finally:
                events.close()
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
