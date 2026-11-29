# Architecture overview

ServiceDeck is a client/server application. A per-user **backend** (FastAPI) owns every
interaction with systemd and with remote hosts. The **desktop app** (PySide6) and the
**CLI** are thin clients of its REST API. On remote hosts, a headless **agent** reached over
SSH runs the same systemd code as the local backend. This page shows how the pieces fit
together. The other architecture pages go into each part.

## Components

```mermaid
flowchart TB
    subgraph clients["Clients"]
        GUI["Desktop app<br/>servicedeck.gui"]
        CLI["CLI<br/>servicedeck.cli, cli_services"]
        EXT["Your tools<br/>servicedeck.api_client or HTTP"]
    end

    subgraph backend["Backend: one per user, unprivileged"]
        API["REST + SSE routes<br/>backend/api"]
        SM["ServiceManager<br/>backend/core"]
        RM["RemoteManager<br/>backend/core"]
        LA["LocalAdminSession<br/>backend/core"]
        AD["DbusSystemdAdapter<br/>backend/infrastructure/dbus"]
        RC["RemoteConnectionManager, SSHTransport,<br/>AgentChannel, PrivilegedAgent<br/>backend/remote"]
    end

    subgraph remote["Remote host"]
        AGENT["servicedeck-remote agent<br/>in memory, as the SSH user"]
        ROOT["root agent<br/>via sudo, optional"]
    end

    GUI -->|"HTTP over the per-user socket"| API
    CLI --> API
    EXT --> API
    API --> SM
    SM --> AD
    API --> RM
    RM --> RC
    API --> LA
    LA -->|"sudo, local subprocess"| LROOT["local root agent"]
    AD -->|"D-Bus"| SYSD["systemd, user + system"]
    AD -.->|"journalctl"| J["journal"]
    RC -->|"SSH, stdio protocol"| AGENT
    RC -->|"SSH + sudo"| ROOT
    AGENT -->|"D-Bus"| RSYSD["remote systemd"]
    ROOT -->|"D-Bus"| RSYSD
```

## Entry points

Defined in `pyproject.toml` `[project.scripts]`:

| Command | Module | Role |
|---|---|---|
| `servicedeck` | `servicedeck.cli:main` | Unified CLI; dispatches `backend` and `gui` to the other entry points, handles `remote` itself, sends service commands through `cli_services` |
| `servicedeck-backend` | `servicedeck.backend.main:main` | Runs Uvicorn with the app from `create_app()` on the per-user socket, a systemd socket, or TCP |
| `servicedeck-gui` | `servicedeck.gui.main:main` | Desktop app |
| `servicedeck-remote` | `servicedeck.remote_agent.main:main` | Remote agent speaking the protocol on stdio |

## Source layout

```
src/servicedeck/
├── __init__.py            __version__ (the only place the version is written)
├── app_info.py            APP_ID, default socket path and backend URL
├── cli.py, cli_services.py
├── api_client/            ServiceDeckClient, AsyncServiceDeckClient, models, SSE EventStream,
│                          transport (unix:// and http:// URLs)
├── backend/
│   ├── main.py            argument parsing, choosing where to listen, Uvicorn
│   ├── listen.py          per-user socket, socket activation, same-UID connection check
│   ├── app/application.py create_app(): lifespan, managers on app.state, exception handlers
│   ├── api/               router (/api), routes/*, dependencies, sse.py
│   ├── config/settings.py pydantic-settings (SERVICEDECK_*)
│   ├── core/              ServiceManager, RemoteManager, LocalAdminSession, security_logger
│   ├── infrastructure/dbus/ DbusConnectionManager, DbusSystemdAdapter, DbusSettingsLike
│   ├── models/            Service, ServiceEvent, resources, unit files, unit syntax checker
│   ├── schemas/           pydantic request/response models
│   ├── remote/            device config, SSH transport, bundle, channel, known hosts, keys,
│   │                      key setup, privileged agents, error mapping
│   └── exceptions.py      domain exceptions
├── remote/                wire protocol shared by both sides (models.py, protocol.py)
├── remote_agent/          ProtocolServer (stdio loop) and RequestDispatcher
└── gui/                   main window, views, dialogs, models, workers, watch monitor,
                           notifications, preferences, backend launcher, resources
```

## The local request path

A local request, for example restarting a system service from the desktop app:

```mermaid
sequenceDiagram
    participant GUI as Desktop app (worker thread)
    participant API as routes/services.py
    participant SM as ServiceManager
    participant AD as DbusSystemdAdapter
    participant SD as systemd
    participant PK as Polkit
    GUI->>API: POST /api/services/nginx/restart?scope=system
    API->>SM: restart_service(nginx, system)
    SM->>AD: restart_service(...)
    AD->>SD: RestartUnit(nginx.service, replace) with ALLOW_INTERACTIVE_AUTHORIZATION
    SD->>PK: check manage-units for the caller's UID
    PK-->>SD: authorized (possibly after the desktop agent's prompt)
    SD-->>AD: job path
    AD-->>API: result
    API-->>GUI: 200, success true
```

- **Routes** (`backend/api/routes/*`) validate input, resolve the scope, call a manager, and
  convert domain objects to pydantic schemas.
- **`ServiceManager`** (`backend/core/service_manager.py`) is the service core. It holds the
  mutable default scope (`/api/scope`) and delegates to an adapter. It has no FastAPI or
  pydantic dependency, so the remote agent can reuse it.
- **`DbusSystemdAdapter`** (`backend/infrastructure/dbus/systemd.py`) implements every
  operation as systemd D-Bus calls with `dbus-fast`: listing, properties, lifecycle jobs,
  enable/disable, mask, unit files, change watching. Logs are the one exception, read
  with `journalctl`.
- **`DbusConnectionManager`** keeps one connection to the user bus and one to the system bus.

Remote requests take the same route shape under `/api/remote/{device_id}/...` and go through
`RemoteManager` to the agent. See [Remote management](remote-management.md).

## App factory and dependency injection

`create_app(settings, service_manager, remote_manager, local_admin)` in
`backend/app/application.py` builds the FastAPI app:

- The managers are stored on `app.state` and read back by the dependencies in
  `backend/api/dependencies.py`.
- If a manager is passed in (as tests do with fakes), the lifespan uses it and skips the real
  D-Bus connections. Otherwise the lifespan connects both buses (failures are logged and
  reported by `/api/health`) and builds the real adapter.
- At startup it logs a security warning if the backend runs as root, or if it's configured
  for a non-loopback TCP host.

## Error handling

Domain exceptions (`backend/exceptions.py`, `remote/exceptions.py`) are mapped to HTTP status
codes in one place, the exception handlers in `create_app`. Every error returns
`{"error", "message", "details"}`. The client library turns them back into typed exceptions
(`api_client/exceptions.py`), so the GUI and CLI can react, for example by asking for a sudo
password on `RemoteElevationRequiredError`.

| Category | Status |
|---|---|
| Invalid names, failed operations | 400 |
| SSH login refused, wrong sudo password | 401 |
| Polkit denied or unavailable, elevation required, sudo unavailable | 403 |
| Unknown service | 404 |
| Unknown host key | 409 |
| Remote connection, protocol, key setup, changed host key | 502 |
| systemd unreachable | 503 |
| Remote timeout | 504 |

The full table is in the [REST API reference](../reference/rest-api.md#errors). Across SSH,
the agent sends error *codes* that `backend/remote/errors.py` maps back to the same
exceptions.

## Further reading

- [Backend](backend.md): listening, the D-Bus adapter, unit-file writes, local admin
- [Remote management](remote-management.md): SSH transport, bundle, channel, root agent
- [Live updates](live-updates.md): watching systemd and Server-Sent Events
- [Desktop app](gui.md): GUI structure and threading
- [Design decisions](design-decisions.md): why it's built this way
