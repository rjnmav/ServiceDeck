"""The GUI finds the backend, starts it through systemd, or starts it as a child."""

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from servicedeck import app_info
from servicedeck.gui import backend_launcher
from servicedeck.gui.backend_launcher import BackendLauncher, BackendStartError


@pytest.fixture(autouse=True)
def _default_socket(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.delenv(app_info.BACKEND_URL_ENV, raising=False)
    path = tmp_path / "servicedeck" / "api.sock"
    monkeypatch.setenv(app_info.SOCKET_ENV, str(path))
    monkeypatch.setattr(backend_launcher.shutil, "which", lambda _n: "/usr/bin/systemctl")
    return path


class Probe:
    """Answers False until ``up_after`` calls, then True."""

    def __init__(self, up_after: int | None) -> None:
        self.calls = 0
        self.up_after = up_after

    def __call__(self, url: str) -> bool:
        self.calls += 1
        return self.up_after is not None and self.calls > self.up_after


def _ok_run(*_a: Any, **_k: Any) -> SimpleNamespace:
    return SimpleNamespace(returncode=0, stderr="")


def test_running_backend_is_used_as_is(_default_socket: Path) -> None:
    run, popen = MagicMock(), MagicMock()
    launcher = BackendLauncher(probe=Probe(up_after=0), run=run, popen=popen)
    assert launcher.ensure_running() == f"unix://{_default_socket}"
    run.assert_not_called()
    popen.assert_not_called()


def test_starts_systemd_socket_first(_default_socket: Path) -> None:
    run, popen = MagicMock(side_effect=_ok_run), MagicMock()
    launcher = BackendLauncher(probe=Probe(up_after=1), run=run, popen=popen, start_timeout=2)
    launcher.ensure_running()
    assert run.call_args.args[0] == ["/usr/bin/systemctl", "--user", "start", "servicedeck.socket"]
    popen.assert_not_called()
    assert not launcher.started_child


def test_falls_back_to_child_process(_default_socket: Path) -> None:
    run = MagicMock(return_value=SimpleNamespace(returncode=1, stderr="no user session"))
    child = MagicMock()
    child.poll.return_value = None
    popen = MagicMock(return_value=child)
    launcher = BackendLauncher(probe=Probe(up_after=1), run=run, popen=popen, start_timeout=2)
    launcher.ensure_running()

    command = popen.call_args.args[0]
    assert command[1:] == ["-m", "servicedeck.backend.main", "--uds", str(_default_socket)]
    assert launcher.started_child
    launcher.stop()
    child.terminate.assert_called_once()
    assert not launcher.started_child


def test_child_that_dies_reports_its_log(_default_socket: Path) -> None:
    run = MagicMock(side_effect=FileNotFoundError("systemctl"))

    def popen(command: list[str], stdout: Any, **_k: Any) -> MagicMock:
        stdout.write(b"boom: cannot import PySide6\n")
        child = MagicMock()
        child.poll.return_value = 1
        return child

    launcher = BackendLauncher(probe=Probe(up_after=None), run=run, popen=popen, start_timeout=2)
    with pytest.raises(BackendStartError, match="cannot import PySide6") as info:
        launcher.ensure_running()
    assert "backend.log" in str(info.value)


def test_explicit_url_is_only_probed() -> None:
    run, popen = MagicMock(), MagicMock()
    launcher = BackendLauncher(
        "http://127.0.0.1:9", probe=Probe(up_after=None), run=run, popen=popen
    )
    with pytest.raises(BackendStartError, match="No ServiceDeck backend answers"):
        launcher.ensure_running()
    run.assert_not_called()
    popen.assert_not_called()


def test_env_url_counts_as_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(app_info.BACKEND_URL_ENV, "unix:///nonexistent/api.sock")
    popen = MagicMock()
    launcher = BackendLauncher(probe=Probe(up_after=None), run=MagicMock(), popen=popen)
    with pytest.raises(BackendStartError):
        launcher.ensure_running()
    popen.assert_not_called()


def test_probe_against_nothing_is_false(tmp_path: Path) -> None:
    assert backend_launcher.probe_backend(f"unix://{tmp_path}/missing.sock", timeout=0.5) is False


def test_stop_kills_a_stuck_child() -> None:
    child = MagicMock()
    child.poll.return_value = None
    child.wait.side_effect = subprocess.TimeoutExpired("backend", 5)
    launcher = BackendLauncher()
    launcher._child = child
    launcher.stop()
    child.kill.assert_called_once()
