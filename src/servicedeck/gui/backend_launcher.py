"""Find the user's backend, or start it, before the main window opens.

Installed, the backend is started by systemd socket activation: the first connection to
``$XDG_RUNTIME_DIR/servicedeck/api.sock`` starts ``servicedeck.service``. This module only
needs to step in when that is not set up:

1. The backend answers: use it.
2. Using the default socket and it is missing: ``systemctl --user start servicedeck.socket``
   (for example right after installing, before the user logged out and in again).
3. Still nothing: start the backend ourselves as a child process (systems without a
   systemd user instance, e.g. WSL or containers) and stop it when the GUI quits.

A URL the user chose explicitly (``--url`` / ``$SERVICEDECK_BACKEND_URL``) is only probed.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from servicedeck.api_client.transport import resolve_endpoint
from servicedeck.app_info import BACKEND_URL_ENV, default_backend_url

logger = logging.getLogger(__name__)

PROBE_TIMEOUT = 2.0
START_TIMEOUT = 15.0
SOCKET_UNIT = "servicedeck.socket"


class BackendStartError(RuntimeError):
    """The backend could not be reached or started; ``str()`` is shown to the user."""


def probe_backend(url: str, timeout: float = PROBE_TIMEOUT) -> bool:
    """True if a ServiceDeck backend answers ``GET /api/health`` at ``url``."""
    base, socket_path = resolve_endpoint(url)
    transport = httpx.HTTPTransport(uds=socket_path) if socket_path else None
    try:
        with httpx.Client(base_url=base, timeout=timeout, transport=transport) as client:
            response = client.get("/api/health")
    except (httpx.HTTPError, OSError):
        return False
    return bool(response.status_code)  # any HTTP answer means the backend is up


class BackendLauncher:
    """Makes sure a backend is reachable; owns it if it had to start one."""

    def __init__(
        self,
        url: str | None = None,
        *,
        probe: Callable[[str], bool] = probe_backend,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
        start_timeout: float = START_TIMEOUT,
    ) -> None:
        self._explicit = bool(url) or bool(os.environ.get(BACKEND_URL_ENV, "").strip())
        self.url = url or default_backend_url()
        self._probe = probe
        self._run = run
        self._popen = popen
        self._start_timeout = start_timeout
        self._child: subprocess.Popen[bytes] | None = None
        self.log_path: Path | None = None

    @property
    def started_child(self) -> bool:
        return self._child is not None

    def ensure_running(self) -> str:
        """Return the URL of a running backend, starting one if needed."""
        if self._probe(self.url):
            return self.url
        if self._explicit:
            raise BackendStartError(
                f"No ServiceDeck backend answers at {self.url}.\n\n"
                "Check the address, or start the backend there."
            )

        _base, socket_path = resolve_endpoint(self.url)
        if socket_path is None:
            raise BackendStartError(f"No ServiceDeck backend answers at {self.url}.")

        if self._start_with_systemd() and self._wait_ready():
            logger.info("Backend started through systemd socket activation")
            return self.url

        self._start_child(Path(socket_path))
        if self._wait_ready(child=True):
            logger.info("Backend started as a child process (pid %s)", self._child_pid)
            return self.url
        reason = self._child_failure()
        self.stop()
        raise BackendStartError(
            "The ServiceDeck background service could not be started.\n\n" + reason
        )

    @property
    def _child_pid(self) -> int | None:
        return self._child.pid if self._child is not None else None

    def _start_with_systemd(self) -> bool:
        systemctl = shutil.which("systemctl")
        if systemctl is None:
            return False
        try:
            result = self._run(
                [systemctl, "--user", "start", SOCKET_UNIT],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.info("systemctl --user is not available: %s", exc)
            return False
        if result.returncode != 0:
            logger.info("Could not start %s: %s", SOCKET_UNIT, (result.stderr or "").strip())
            return False
        return True

    def _start_child(self, socket_path: Path) -> None:
        log_dir = socket_path.parent
        with contextlib.suppress(OSError):
            log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.log_path = log_dir / "backend.log"
        try:
            log = open(self.log_path, "ab")  # handed to the child; closed below
        except OSError:
            log = subprocess.DEVNULL  # type: ignore[assignment]
        command = [sys.executable, "-m", "servicedeck.backend.main", "--uds", str(socket_path)]
        try:
            self._child = self._popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                close_fds=True,
            )
        except OSError as exc:
            raise BackendStartError(f"Could not run the ServiceDeck backend: {exc}") from exc
        finally:
            if log is not subprocess.DEVNULL:
                log.close()

    def _wait_ready(self, *, child: bool = False) -> bool:
        deadline = time.monotonic() + self._start_timeout
        while time.monotonic() < deadline:
            if self._probe(self.url):
                return True
            if child and self._child is not None and self._child.poll() is not None:
                return False
            time.sleep(0.1)
        return False

    def _child_failure(self) -> str:
        lines: list[str] = []
        if self.log_path is not None:
            with contextlib.suppress(OSError):
                lines = self.log_path.read_text(errors="replace").strip().splitlines()[-5:]
        detail = "\n".join(lines) if lines else "It exited without an error message."
        where = f"\n\nFull log: {self.log_path}" if self.log_path else ""
        return detail + where

    def stop(self) -> None:
        """Stop the backend if this launcher started it."""
        child, self._child = self._child, None
        if child is None or child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()


__all__ = ["BackendLauncher", "BackendStartError", "probe_backend"]
