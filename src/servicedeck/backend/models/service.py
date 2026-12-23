"""Domain models representing Linux systemd services."""

import re
from dataclasses import dataclass
from typing import Literal

SERVICE_NAME_REGEX = re.compile(r"^[a-zA-Z0-9@_\.\-]+$")

ServiceScope = Literal["user", "system"]
VALID_SCOPES: tuple[str, ...] = ("user", "system")

UnitType = Literal["service", "timer", "socket", "target"]
SUPPORTED_UNIT_TYPES: tuple[str, ...] = ("service", "timer", "socket", "target")
SUPPORTED_UNIT_SUFFIXES: tuple[str, ...] = tuple(f".{t}" for t in SUPPORTED_UNIT_TYPES)
DEFAULT_UNIT_TYPE = "service"


def validate_unit_type(unit_type: str) -> str:
    """Validate that unit_type is a supported systemd unit type."""
    normalized = unit_type.strip().lower()
    if normalized not in SUPPORTED_UNIT_TYPES:
        from servicedeck.backend.exceptions import ServiceDeckError

        raise ServiceDeckError(
            f"Invalid unit type '{unit_type}'. Must be one of: {', '.join(SUPPORTED_UNIT_TYPES)}.",
            details={"unit_type": unit_type, "valid_unit_types": list(SUPPORTED_UNIT_TYPES)},
        )
    return normalized


def resolve_unit_types(unit_type: str | None) -> tuple[str, ...]:
    """Resolve an API/CLI unit_type selector ('service', 'timer', ..., 'all', or None)."""
    if unit_type is None:
        return (DEFAULT_UNIT_TYPE,)
    cleaned = unit_type.strip().lower()
    if cleaned == "all":
        return SUPPORTED_UNIT_TYPES
    return (validate_unit_type(cleaned),)


def unit_type_from_name(name: str) -> str | None:
    """Return the unit type suffix (without dot) if supported, else None."""
    for unit_type in SUPPORTED_UNIT_TYPES:
        if name.endswith(f".{unit_type}"):
            return unit_type
    return None


def is_supported_unit_name(name: str, unit_types: tuple[str, ...] | None = None) -> bool:
    """Return True if ``name`` ends with one of the requested (or all supported) suffixes."""
    allowed = SUPPORTED_UNIT_TYPES if unit_types is None else unit_types
    return any(name.endswith(f".{t}") for t in allowed)


def validate_scope(scope: str) -> str:
    """Validate that scope is either 'user' or 'system'."""
    normalized = scope.strip().lower()
    if normalized not in VALID_SCOPES:
        from servicedeck.backend.exceptions import ServiceDeckError

        raise ServiceDeckError(
            f"Invalid scope '{scope}'. Must be 'user' or 'system'.",
            details={"scope": scope, "valid_scopes": list(VALID_SCOPES)},
        )
    return normalized


def normalize_service_name(name: str) -> str:
    """Normalize a systemd unit name by stripping whitespace and defaulting to .service.

    Known unit suffixes (``.service``, ``.timer``, ``.socket``, ``.target``) are preserved;
    bare names without a supported suffix get ``.service`` appended.
    """
    cleaned = name.strip()
    if not cleaned:
        from servicedeck.backend.exceptions import InvalidServiceNameError

        raise InvalidServiceNameError(name, "Service name cannot be empty")

    if not SERVICE_NAME_REGEX.match(cleaned):
        from servicedeck.backend.exceptions import InvalidServiceNameError

        raise InvalidServiceNameError(cleaned, "Service name contains invalid characters")

    if not is_supported_unit_name(cleaned):
        cleaned = f"{cleaned}.service"

    return cleaned


@dataclass(frozen=True, slots=True)
class Service:
    """Internal domain representation of a systemd service unit.

    Systemd states are treated as external strings because systemd supports
    dynamic and varied states across different units and versions.
    """

    name: str
    description: str
    load_state: str
    active_state: str
    sub_state: str
    unit_file_state: str
    scope: str = "user"

    @property
    def is_active(self) -> bool:
        """Return True if the service active_state is 'active'."""
        return self.active_state == "active"

    @property
    def is_running(self) -> bool:
        """Return True if the service sub_state is 'running'."""
        return self.sub_state == "running"

    @property
    def is_failed(self) -> bool:
        """Return True if either active_state or sub_state is 'failed'."""
        return self.active_state == "failed" or self.sub_state == "failed"

    @property
    def unit_type(self) -> str:
        """Return the unit type derived from the name suffix (defaults to 'service')."""
        return unit_type_from_name(self.name) or DEFAULT_UNIT_TYPE

    @property
    def is_enabled(self) -> bool:
        """Return True if unit_file_state is 'enabled'."""
        return self.unit_file_state == "enabled"


ServiceEventKind = Literal["ready", "changed", "removed", "resync"]


@dataclass(frozen=True, slots=True)
class ServiceEvent:
    """A live change to the service inventory of one scope.

    ``ready``: the watch is set up; later changes will be reported.
    ``changed``: ``service`` holds the unit's new state (new units arrive this way too).
    ``removed``: the unit named ``name`` no longer exists.
    ``resync``: something changed in bulk (daemon-reload, enable/disable); re-list.
    """

    kind: ServiceEventKind
    scope: str = "user"
    name: str | None = None
    service: Service | None = None


@dataclass(frozen=True, slots=True)
class ServiceResourceUsage:
    """Resource consumption metrics for an active systemd service unit."""

    service: str
    scope: str
    is_active: bool
    cpu_usage_nsec: int | None = None
    memory_current: int | None = None
    io_read_bytes: int | None = None
    io_write_bytes: int | None = None
    tasks_current: int | None = None
    process_count: int | None = None
    active_enter_timestamp_usec: int | None = None
    main_pid: int | None = None
    # --- Health (see systemd.service(5) and org.freedesktop.systemd1(5)) ---
    #: The unit's real ActiveState (``is_active`` only says whether it is "active").
    active_state: str = "unknown"
    #: How often systemd restarted the service automatically (``NRestarts``).
    n_restarts: int | None = None
    #: Outcome of the last run: success, exit-code, signal, core-dump, timeout, ...
    result: str | None = None
    #: How the main process last ended: 1 exited, 2 killed, 3 dumped core (0: has not ended).
    exec_main_code: int | None = None
    #: Exit status (code 1) or signal number (codes 2 and 3) of the main process.
    exec_main_status: int | None = None
    exec_main_exit_timestamp_usec: int | None = None
    #: When ActiveState last changed (for a failed unit: when it failed).
    state_change_timestamp_usec: int | None = None
    # --- Unit relationships (Unit interface) ---
    #: Units triggered by this unit (e.g. a timer's or socket's target service).
    triggers: tuple[str, ...] = ()
    #: Units that trigger this unit (e.g. timers or sockets that activate a service).
    triggered_by: tuple[str, ...] = ()
    # --- Timer-specific properties (org.freedesktop.systemd1.Timer) ---
    next_elapse_usec_realtime: int | None = None
    next_elapse_usec_monotonic: int | None = None
    last_trigger_usec: int | None = None
    persistent: bool | None = None
    # --- Socket-specific properties (org.freedesktop.systemd1.Socket) ---
    listen: tuple[str, ...] = ()
    n_accepted: int | None = None
    n_connections: int | None = None
