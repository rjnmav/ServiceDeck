"""Tests for multi-unit type support (services, timers, sockets, targets)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from dbus_fast.constants import MessageType
from dbus_fast.message import Message
from dbus_fast.signature import Variant
from tests.conftest import FakeSystemdAdapter

from servicedeck.api_client.models.service import Service as ClientService
from servicedeck.api_client.models.service import ServiceResources
from servicedeck.backend.app.application import create_app
from servicedeck.backend.core.service_manager import ServiceManager
from servicedeck.backend.exceptions import ServiceDeckError, ServiceOperationError
from servicedeck.backend.infrastructure.dbus.systemd import DbusSystemdAdapter
from servicedeck.backend.models.service import (
    SUPPORTED_UNIT_TYPES,
    Service,
    is_supported_unit_name,
    normalize_service_name,
    resolve_unit_types,
    unit_type_from_name,
    validate_unit_type,
)
from servicedeck.backend.models.unit_syntax import check_unit_text
from servicedeck.cli import build_parser
from servicedeck.cli_services import _cmd_list, _cmd_status
from servicedeck.remote.models import RequestMessage
from servicedeck.remote_agent.dispatcher import RequestDispatcher


def _return_msg(body: list[object]) -> Message:
    msg = MagicMock(spec=Message)
    msg.message_type = MessageType.METHOD_RETURN
    msg.body = body
    return msg


class _FakeBus:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[Message] = []
        self.connected = True

    async def call(self, msg: Message) -> Message:
        self.calls.append(msg)
        return self._handler(msg)


class _FakeConnMgr:
    def __init__(self, bus: _FakeBus) -> None:
        self._bus = bus

    async def get_bus(self, scope: str = "user") -> _FakeBus:
        return self._bus


def test_unit_name_and_type_helpers() -> None:
    assert normalize_service_name("nginx") == "nginx.service"
    assert normalize_service_name("apt-daily.timer") == "apt-daily.timer"
    assert normalize_service_name("docker.socket") == "docker.socket"
    assert normalize_service_name("multi-user.target") == "multi-user.target"

    assert unit_type_from_name("nginx.service") == "service"
    assert unit_type_from_name("apt-daily.timer") == "timer"
    assert unit_type_from_name("docker.socket") == "socket"
    assert unit_type_from_name("multi-user.target") == "target"
    assert unit_type_from_name("foo.mount") is None

    assert is_supported_unit_name("apt-daily.timer")
    assert not is_supported_unit_name("apt-daily.timer", ("service",))
    assert is_supported_unit_name("apt-daily.timer", ("timer", "socket"))

    assert validate_unit_type("TIMER") == "timer"
    assert resolve_unit_types(None) == ("service",)
    assert resolve_unit_types("all") == SUPPORTED_UNIT_TYPES
    assert resolve_unit_types("socket") == ("socket",)

    with pytest.raises(ServiceDeckError):
        validate_unit_type("bogus")

    svc = Service("backup.timer", "Backup timer", "loaded", "active", "waiting", "enabled", "user")
    assert svc.unit_type == "timer"


def test_unit_syntax_required_sections_per_type() -> None:
    timer_text = "[Unit]\nDescription=Daily backup\n\n[Timer]\nOnCalendar=daily\n"
    assert check_unit_text(timer_text, unit_type="timer").ok
    assert not check_unit_text("[Unit]\nDescription=Bad timer\n", unit_type="timer").ok

    socket_text = "[Unit]\nDescription=Demo socket\n\n[Socket]\nListenStream=/run/demo.sock\n"
    assert check_unit_text(socket_text, unit_type="socket").ok
    assert not check_unit_text("[Unit]\nDescription=Bad socket\n", unit_type="socket").ok

    target_text = "[Unit]\nDescription=Custom target\n"
    assert check_unit_text(target_text, unit_type="target").ok


async def test_dbus_list_services_filters_by_unit_types() -> None:
    units = [
        ("nginx.service", "Web", "loaded", "active", "running"),
        ("apt-daily.timer", "Daily apt", "loaded", "active", "waiting"),
        ("docker.socket", "Docker socket", "loaded", "active", "listening"),
        ("multi-user.target", "Multi-User", "loaded", "active", "active"),
        ("boot.mount", "Ignored mount", "loaded", "active", "mounted"),
    ]
    files = [
        ("/etc/systemd/system/nginx.service", "enabled"),
        ("/etc/systemd/system/backup.timer", "disabled"),
    ]

    def handler(msg: Message) -> Message:
        if msg.member == "ListUnits":
            return _return_msg([units])
        if msg.member == "ListUnitFiles":
            return _return_msg([files])
        raise AssertionError(f"Unexpected call: {msg.member}")

    adapter = DbusSystemdAdapter(
        connection_manager=_FakeConnMgr(_FakeBus(handler)),  # type: ignore[arg-type]
        settings=SimpleNamespace(allow_interactive_authorization=False),
    )

    services = await adapter.list_services(scope="system")
    assert [s.name for s in services] == ["nginx.service"]

    timers = await adapter.list_services(scope="system", unit_types=("timer",))
    assert [s.name for s in timers] == ["apt-daily.timer", "backup.timer"]

    all_units = await adapter.list_services(scope="system", unit_types=SUPPORTED_UNIT_TYPES)
    assert [s.name for s in all_units] == [
        "apt-daily.timer",
        "backup.timer",
        "docker.socket",
        "multi-user.target",
        "nginx.service",
    ]


async def test_dbus_get_resources_timer_socket_target() -> None:
    def make_bus(unit_props: dict[str, Variant], extra_iface: str, extra_props: dict[str, Variant]):
        def handler(msg: Message) -> Message:
            if msg.member in ("GetUnit", "LoadUnit"):
                return _return_msg(["/org/freedesktop/systemd1/unit/demo"])
            if msg.member == "GetAll":
                iface = msg.body[0]
                if iface == DbusSystemdAdapter.UNIT_INTERFACE:
                    return _return_msg([unit_props])
                if iface == extra_iface:
                    return _return_msg([extra_props])
                raise AssertionError(f"Unexpected GetAll interface: {iface}")
            if msg.member == "GetProcesses":
                raise AssertionError("GetProcesses must not be called for non-service units")
            raise AssertionError(f"Unexpected call: {msg.member}")

        return _FakeBus(handler)

    settings = SimpleNamespace(allow_interactive_authorization=False)

    # Timer
    timer_bus = make_bus(
        {
            "ActiveState": Variant("s", "active"),
            "Triggers": Variant("as", ["apt-daily.service"]),
            "TriggeredBy": Variant("as", []),
        },
        DbusSystemdAdapter.TIMER_INTERFACE,
        {
            "NextElapseUSecRealtime": Variant("t", 1_700_000_000_000_000),
            "LastTriggerUSec": Variant("t", 1_699_990_000_000_000),
            "Persistent": Variant("b", True),
            "Result": Variant("s", "success"),
        },
    )
    timer_adapter = DbusSystemdAdapter(_FakeConnMgr(timer_bus), settings=settings)  # type: ignore[arg-type]
    timer_res = await timer_adapter.get_service_resources("apt-daily.timer", scope="system")
    assert timer_res.triggers == ("apt-daily.service",)
    assert timer_res.next_elapse_usec_realtime == 1_700_000_000_000_000
    assert timer_res.last_trigger_usec == 1_699_990_000_000_000
    assert timer_res.persistent is True
    assert timer_res.result == "success"

    # Socket
    sock_bus = make_bus(
        {
            "ActiveState": Variant("s", "active"),
            "Triggers": Variant("as", ["docker.service"]),
            "TriggeredBy": Variant("as", []),
        },
        DbusSystemdAdapter.SOCKET_INTERFACE,
        {
            "Listen": Variant("a(ss)", [["Stream", "/run/docker.sock"]]),
            "NAccepted": Variant("u", 42),
            "NConnections": Variant("u", 3),
            "Result": Variant("s", "success"),
        },
    )
    sock_adapter = DbusSystemdAdapter(_FakeConnMgr(sock_bus), settings=settings)  # type: ignore[arg-type]
    sock_res = await sock_adapter.get_service_resources("docker.socket", scope="system")
    assert sock_res.listen == ("Stream: /run/docker.sock",)
    assert sock_res.n_accepted == 42
    assert sock_res.n_connections == 3
    assert sock_res.triggers == ("docker.service",)

    # Target (only Unit interface queried)
    target_bus = make_bus(
        {"ActiveState": Variant("s", "active")},
        "",
        {},
    )
    target_adapter = DbusSystemdAdapter(_FakeConnMgr(target_bus), settings=settings)  # type: ignore[arg-type]
    target_res = await target_adapter.get_service_resources("multi-user.target", scope="system")
    assert target_res.is_active is True
    assert target_res.cpu_usage_nsec is None


async def test_dbus_create_timer_requires_timer_section(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "servicedeck.backend.infrastructure.dbus.systemd.writable_unit_dir",
        lambda _scope: tmp_path,
    )
    adapter = DbusSystemdAdapter(
        connection_manager=_FakeConnMgr(  # type: ignore[arg-type]
            _FakeBus(lambda _msg: _return_msg([]))
        ),
        settings=SimpleNamespace(allow_interactive_authorization=False),
    )

    with pytest.raises(ServiceOperationError, match=r"\[Timer\]"):
        await adapter.create_service("bad.timer", "[Unit]\nDescription=No timer\n", scope="user")

    created = await adapter.create_service(
        "daily.timer",
        "[Unit]\nDescription=Daily\n\n[Timer]\nOnCalendar=daily\n",
        scope="user",
    )
    assert created.endswith("daily.timer")
    assert (tmp_path / "daily.timer").exists()


async def test_api_routes_filter_by_unit_type() -> None:
    adapter = FakeSystemdAdapter(
        [
            Service("app.service", "App", "loaded", "active", "running", "enabled", "user"),
            Service("app.timer", "App timer", "loaded", "active", "waiting", "enabled", "user"),
            Service("app.socket", "App socket", "loaded", "active", "listening", "enabled", "user"),
            Service("app.target", "App target", "loaded", "active", "active", "static", "user"),
        ]
    )
    app = create_app(service_manager=ServiceManager(adapter))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        default_resp = await client.get("/api/services")
        assert [s["name"] for s in default_resp.json()] == ["app.service"]

        timer_resp = await client.get("/api/services", params={"unit_type": "timer"})
        assert [s["name"] for s in timer_resp.json()] == ["app.timer"]

        all_resp = await client.get("/api/services", params={"unit_type": "all"})
        assert [s["name"] for s in all_resp.json()] == [
            "app.service",
            "app.socket",
            "app.target",
            "app.timer",
        ]


async def test_dispatcher_supports_unit_types() -> None:
    adapter = FakeSystemdAdapter(
        [
            Service("app.service", "App", "loaded", "active", "running", "enabled", "user"),
            Service("app.timer", "Timer", "loaded", "active", "waiting", "enabled", "user"),
        ]
    )
    dispatcher = RequestDispatcher(ServiceManager(adapter))

    resp = await dispatcher.dispatch(
        RequestMessage(
            id=1, method="service.list", params={"scope": "user", "unit_types": ["timer"]}
        )
    )
    assert resp.success is True
    assert [item["name"] for item in resp.result] == ["app.timer"]


def test_cli_list_type_and_status_timer(capsys) -> None:
    parser = build_parser()
    args = parser.parse_args(["list", "--type", "timer"])
    client = MagicMock()
    client.list_services.return_value = [
        ClientService("backup.timer", "Backup", "loaded", "active", "waiting", "enabled", "user")
    ]
    assert _cmd_list(client, args) == 0
    client.list_services.assert_called_once_with(scope="user", device_id=None, unit_type="timer")
    assert "backup.timer" in capsys.readouterr().out

    status_args = parser.parse_args(["status", "backup.timer", "-n", "0"])
    client.get_service.return_value = ClientService(
        "backup.timer", "Backup", "loaded", "active", "waiting", "enabled", "user"
    )
    client.get_unit_file.return_value = None
    client.get_resources.return_value = ServiceResources(
        service="backup.timer",
        active_state="active",
        scope="user",
        triggers=("backup.service",),
        next_elapse_realtime=1_700_000_000_000_000,
        persistent=True,
    )
    assert _cmd_status(client, status_args) == 0
    out = capsys.readouterr().out
    assert "Triggers" in out
    assert "backup.service" in out
    assert "Persistent" in out
