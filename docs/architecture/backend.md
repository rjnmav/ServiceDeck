# Backend

The backend is a FastAPI application served by Uvicorn, one instance per user. This page
covers where it listens and how it restricts access, the systemd D-Bus adapter, how unit files
are written, and local administrator access.

## Where the backend listens

`backend/main.py` picks the listener in this order:

1. **systemd socket activation** (`--systemd-socket`): the packaged `servicedeck.socket` owns
   `%t/servicedeck/api.sock` and passes it in `LISTEN_FDS`. `listen.py` validates
   `LISTEN_PID`, takes the descriptor, and removes the variables from the environment so child
   processes don't inherit them.
2. **TCP** if `--host` or `--port` is given (development only; default `127.0.0.1:8000`).
3. **The per-user Unix socket** otherwise: `--uds PATH`, else `app_info.default_socket_path()`
   (`$SERVICEDECK_SOCKET`, else `$XDG_RUNTIME_DIR/servicedeck/api.sock`, else
   `/run/user/<uid>/servicedeck/api.sock`).

When it binds the socket itself, `listen.py`:
- creates the directory `0700` and refuses a directory owned by another user;
- refuses to replace a path that isn't a socket, and refuses to start if another backend
  answers on it, but replaces a stale socket;
- binds with a restrictive umask so the socket is `0600`, and removes it on exit.

### Same-user check

File permissions already keep other users out. As a second layer, `listen.py` wraps
Uvicorn's HTTP protocol (`same_user_protocol`). On every new connection it reads the peer's
credentials with `SO_PEERCRED` and closes the connection unless the UID is the backend's own
or root. This also covers a socket passed by systemd, whose mode the backend doesn't control.

TCP mode has no such check. Any local process can reach `127.0.0.1:8000`, so it's for
development only.

### How clients find it

`app_info.default_backend_url()` (`$SERVICEDECK_BACKEND_URL`, else `unix://<socket>`) is the
default everywhere. `api_client/transport.resolve_endpoint` turns a `unix://` or `http://`
URL into an httpx transport and base URL. The desktop app's `gui/backend_launcher.py` probes
the socket, then tries `systemctl --user start servicedeck.socket`, then spawns
`python -m servicedeck.backend.main --uds <socket>` as a child process.

## The systemd adapter

`DbusSystemdAdapter` (`backend/infrastructure/dbus/systemd.py`) is the only code that talks to
systemd. It uses `dbus-fast` and never shells out to `systemctl`.

| Operation | D-Bus |
|---|---|
| List | `ListUnits` / `ListUnitFiles` on the manager, filtered to `.service` |
| Details, resources, health | `LoadUnit` then `org.freedesktop.DBus.Properties.GetAll` on the unit and service interfaces (`MemoryCurrent`, `CPUUsageNSec`, `IOReadBytes`, `TasksCurrent`, `MainPID`, `NRestarts`, `Result`, `ExecMain*`, `StateChangeTimestamp`, …) |
| Start/stop/restart/reload | `StartUnit`, `StopUnit`, `RestartUnit`, `ReloadUnit` |
| Enable/disable, mask/unmask | `EnableUnitFiles`, `DisableUnitFiles`, `MaskUnitFiles`, `UnmaskUnitFiles` |
| Daemon reload | `Reload` |
| Unit file info | `FragmentPath`, `DropInPaths`, `NeedDaemonReload` properties, then the files are read |
| Watching | `Subscribe`, match rules, and `GetUnit` + `GetAll` per changed unit (see [Live updates](live-updates.md)) |
| Logs | `journalctl -u NAME` / `--user-unit NAME` (`-n`, `--follow`) |

Every call that can change state is sent with `ALLOW_INTERACTIVE_AUTHORIZATION` when
`SERVICEDECK_ALLOW_INTERACTIVE_AUTHORIZATION` is true (the default), so Polkit may ask the
desktop's authentication agent. D-Bus errors are translated into domain exceptions:

| D-Bus error | Exception |
|---|---|
| `org.freedesktop.systemd1.NoSuchUnit`, `UnknownObject` | `ServiceNotFoundError` |
| `org.freedesktop.DBus.Error.InteractiveAuthorizationRequired` | `PolkitAgentUnavailableError` |
| `…AccessDenied`, `…AuthorizationFailed` (Polkit refused) | `AuthorizationDeniedError` |
| Others | `ServiceOperationError` |

`infrastructure/dbus/config.DbusSettingsLike` is a small protocol for the settings the
adapter needs. The backend passes its pydantic `Settings`. The remote agent passes a
stdlib-only object built from environment variables, which keeps pydantic out of the agent.

## Unit files

Unit-file work lives in the adapter (`get_unit_info`, `write_override`, `revert_overrides`,
`create_service`). The models and the stdlib syntax checker are in `backend/models/unit_files.py`
and `unit_syntax.py`, which are bundled into the agent and also used by the GUI and CLI for
validation as you type.

- **Only the writable directory** is written: `~/.config/systemd/user` (user) or
  `/etc/systemd/system` (system), via `writable_unit_dir()`. Drop-in names must be plain
  `*.conf` file names.
- **Atomic writes:** a temporary file in the same directory (`.<name>.servicedeck-tmp`, mode
  `0644`), then `os.replace` into place.
- **Override:** syntax check → write `<unit>.d/<drop_in>` → `daemon-reload` → read `LoadState`.
  On `bad-setting` or `error` the previous content is restored (or the new file removed), the
  daemon reloaded again, and `ServiceOperationError` raised with systemd's `LoadError`.
  Content with only comments removes the drop-in.
- **Revert** deletes the `*.conf` files in the writable `<unit>.d/` (never vendor or `/run`
  drop-ins), removes the directory if empty, and reloads.
- **Create** requires `[Unit]` and `[Service]`, refuses to replace an existing file without
  `overwrite`, writes, and reloads. It doesn't enable or start the unit.

Create, edit and revert are written to the security log by the routes (`_audited`).

## Local administrator access

systemd's D-Bus API can't write unit files, and the backend runs unprivileged, so writes under
`/etc/systemd/system` need a root process. `core/local_admin.LocalAdminSession` (on
`app.state.local_admin`; `create_app(local_admin=...)` in tests) provides one:

```mermaid
sequenceDiagram
    participant C as Client
    participant R as Route
    participant LA as LocalAdminSession
    participant A as Adapter (as user)
    participant RA as Local root agent
    C->>R: PUT /api/services/nginx/override?scope=system
    R->>LA: run_system_write(...)
    LA->>A: write (not elevated)
    A-->>LA: AuthorizationDeniedError / PermissionDenied
    LA-->>C: 403 LocalElevationRequiredError
    C->>R: POST /api/elevation {"password"}
    R->>LA: elevate(password)
    LA->>RA: sudo -k -S … sh -c '<agent>' (LocalPrivilegedAgent)
    RA-->>LA: hello uid=0
    C->>R: PUT … (retry)
    R->>LA: run_system_write(...)
    LA->>RA: service.override.write
    RA-->>C: 200
```

- `run_system_write` sends system-scope writes (`service.create`, `service.override.write`,
  `service.override.revert`) to the root agent while elevated. Otherwise it runs them as the
  user and turns a permission failure into `LocalElevationRequiredError`.
- `LocalPrivilegedAgent` (`backend/remote/privileged.py`) is the remote root agent's sudo
  handshake on a local `/bin/sh` subprocess, with the bundled agent run by the backend's own
  Python.
- The session ends after `SERVICEDECK_LOCAL_ADMIN_IDLE_TIMEOUT` seconds (default 900) without
  a privileged request, on `DELETE /api/elevation`, or on shutdown.
- Lifecycle operations (start, stop, enable, …) never use this session. They stay with
  Polkit.

Grants, denials and drops are logged as `EVENT=local_elevation`.

## Settings and logging

Settings are pydantic-settings (`backend/config/settings.py`, prefix `SERVICEDECK_`); see the
[configuration reference](../reference/configuration.md). `backend/logging.py` configures
logging to standard error, which the systemd user unit sends to the journal
(`journalctl --user -u servicedeck`). Security events go to the `servicedeck.security`
logger.
