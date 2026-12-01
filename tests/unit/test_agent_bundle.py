"""Tests for the self-contained remote agent bundle (beiboot-style bootstrap).

The key guarantee: the bundle runs under ``python -I -S`` — no site-packages, so neither
the installed servicedeck nor pydantic/dbus_fast are importable — exactly like a bare
remote host that has only ``python3``.
"""

import asyncio
import base64
import os
import re
import shlex
import shutil
import subprocess
import sys
import zlib

import pytest

from servicedeck.backend.remote import bundle
from servicedeck.backend.remote.bundle import (
    MIN_REMOTE_PYTHON,
    PYTHON_TOO_OLD_MARKER,
    build_payload,
    collect_agent_sources,
    dbus_fast_python_floor,
    effective_min_remote_python,
    get_agent_payload,
    stage1_command,
    stage1_source,
)
from servicedeck.remote.models import HelloMessage
from servicedeck.remote.protocol import read_message

_FORBIDDEN_IMPORT = re.compile(
    r"^\s*(?:from|import)\s+(pydantic|pydantic_settings|pydantic_core|fastapi|PySide6|asyncssh|httpx)\b",
    re.MULTILINE,
)


#: APIs newer than MIN_REMOTE_PYTHON (3.10). dbus-fast 5.1+ calling ``asyncio.timeout`` broke
#: every Ubuntu 22.04 remote, so check the bundled sources directly (comments ignored).
_NEWER_THAN_310 = re.compile(
    r"asyncio\.(?:timeout|timeout_at|TaskGroup|Runner)\b|\bExceptionGroup\b|\bexcept\s*\*"
    r"|^\s*import\s+tomllib\b|\bStrEnum\b|\bdatetime\.UTC\b|typing\s+import\b[^\n]*\bSelf\b",
    re.MULTILINE,
)


def _run_stage1(
    payload: bytes,
    stdin_extra: bytes = b"",
    timeout: float = 30.0,
    python: str = sys.executable,
):
    """Run stage 1 the way the remote shell would, but with site-packages disabled."""
    return subprocess.run(
        [python, "-I", "-S", "-c", stage1_source(), str(len(payload))],
        input=payload + stdin_extra,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def test_sources_have_no_compiled_only_dependencies() -> None:
    sources = collect_agent_sources()
    assert "servicedeck/remote_agent/main.py" in sources
    assert "dbus_fast/aio/__init__.py" in sources
    assert not any(path.startswith("dbus_fast/glib/") for path in sources)
    offenders = {path for path, src in sources.items() if _FORBIDDEN_IMPORT.search(src)}
    assert offenders == set()


def test_bundle_imports_agent_without_site_packages() -> None:
    payload = build_payload(
        entrypoint=(
            "import servicedeck, servicedeck.remote_agent.main, dbus_fast.aio\n"
            "assert servicedeck.__spec__.origin.startswith('<servicedeck-agent>/')\n"
            "try:\n"
            "    import pydantic\n"
            "except ImportError:\n"
            "    pass\n"
            "else:\n"
            "    raise SystemExit('pydantic unexpectedly importable')\n"
            "print('BUNDLE-OK')\n"
        )
    )
    result = _run_stage1(payload.data)
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout.decode().strip() == "BUNDLE-OK"


def test_stage1_reads_exactly_payload_length() -> None:
    """Bytes after the payload must stay on stdin for the protocol (no over-read)."""
    payload = build_payload(
        entrypoint="import os\nprint(os.read(0, 100).decode(), end='')\n",
    )
    result = _run_stage1(payload.data, stdin_extra=b"FIRST-FRAME")
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout.decode() == "FIRST-FRAME"


def test_stage1_reports_truncated_payload() -> None:
    data = get_agent_payload().data
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", stage1_source(), str(len(data))],
        input=data[:100],
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode != 0
    assert b"bootstrap payload truncated (100/" in result.stderr


def test_stage1_rejects_old_python(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle, "MIN_REMOTE_PYTHON", (99, 0))
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", stage1_source(), "0"],
        input=b"",
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 1
    assert PYTHON_TOO_OLD_MARKER.encode() in result.stderr
    assert b">= 99.0 required" in result.stderr


def test_bundled_dbus_fast_supports_min_remote_python() -> None:
    """The dbus-fast we ship to remotes must run on MIN_REMOTE_PYTHON (pyproject caps it)."""
    floor = dbus_fast_python_floor()
    assert floor is None or floor <= MIN_REMOTE_PYTHON, (
        f"dbus-fast requires Python >= {floor}, but remote hosts may have "
        f"{MIN_REMOTE_PYTHON}: keep the dbus-fast cap in pyproject.toml"
    )
    assert effective_min_remote_python() == MIN_REMOTE_PYTHON


def test_bundled_sources_avoid_apis_newer_than_min_remote_python() -> None:
    offenders = []
    for path, src in collect_agent_sources().items():
        code = "\n".join(line.split("#", 1)[0] for line in src.splitlines())
        offenders += [f"{path}: {m.group(0)}" for m in _NEWER_THAN_310.finditer(code)]
    assert offenders == []


def test_stage1_enforces_dbus_fast_python_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dbus-fast needing a newer Python than ours raises the floor stage 1 reports."""
    monkeypatch.setattr(bundle, "dbus_fast_python_floor", lambda: (99, 1))
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", stage1_source(), "0"],
        input=b"",
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 1
    assert b">= 99.1 required" in result.stderr


def _min_remote_python() -> str | None:
    """An interpreter at exactly MIN_REMOTE_PYTHON (e.g. ``python3.10``), if installed."""
    return shutil.which("python{}.{}".format(*MIN_REMOTE_PYTHON))


@pytest.mark.skipif(
    _min_remote_python() is None,
    reason="python{}.{} not installed".format(*MIN_REMOTE_PYTHON),
)
def test_bundle_runs_on_min_remote_python() -> None:
    """The bundle imports and connects its D-Bus code paths on the oldest supported Python."""
    payload = build_payload(
        entrypoint=(
            "import servicedeck.remote_agent.main, dbus_fast.aio.message_bus\nprint('BUNDLE-OK')\n"
        )
    )
    result = _run_stage1(payload.data, python=_min_remote_python())
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout.decode().strip() == "BUNDLE-OK"


def test_stage1_command_is_single_shell_safe_line() -> None:
    cmd = stage1_command(1234)
    assert "\n" not in cmd
    argv = shlex.split(cmd)
    assert argv[:3] == ["exec", "python3", "-c"]
    assert argv[4] == "1234"
    encoded = re.fullmatch(
        r'import base64;exec\(base64\.b64decode\("([A-Za-z0-9+/=]+)"\)\)', argv[3]
    )
    assert encoded is not None
    assert base64.b64decode(encoded.group(1)).decode() == stage1_source()


def test_payload_is_cached_and_hashed() -> None:
    first = get_agent_payload()
    assert get_agent_payload() is first
    assert len(first.sha256) == 64
    assert zlib.decompress(first.data).decode().startswith("SOURCES = {")


def _user_bus_available() -> bool:
    return bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS")) or os.path.exists(
        f"/run/user/{os.getuid()}/bus"
    )


@pytest.mark.skipif(not _user_bus_available(), reason="No user D-Bus session available")
async def test_bundled_agent_sends_hello() -> None:
    """Full agent from the bundle completes the protocol handshake over a pipe."""
    payload = get_agent_payload()
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-S",
        "-c",
        stage1_source(),
        str(len(payload.data)),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        proc.stdin.write(payload.data)
        await proc.stdin.drain()
        message = await asyncio.wait_for(read_message(proc.stdout), timeout=15)
        assert isinstance(message, HelloMessage)
        assert message.uid == os.getuid()
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except TimeoutError:
            proc.kill()
            await proc.wait()
