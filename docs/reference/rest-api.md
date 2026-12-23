# REST API reference

The ServiceDeck backend exposes a JSON REST API under `/api`, plus Server-Sent Events for
live updates. The desktop app and the CLI are built on it, and you can use it from your own
tools. This page lists every endpoint. Start the backend with `--port 8000` to browse the
generated OpenAPI documentation at `/docs` (Swagger UI) and `/redoc`.

## Connecting

By default the backend listens on a per-user Unix socket. Only the user who owns it (and
root) can connect:

```bash
SOCK=$XDG_RUNTIME_DIR/servicedeck/api.sock
curl --unix-socket "$SOCK" http://localhost/api/health
curl --unix-socket "$SOCK" -X POST "http://localhost/api/services/nginx/restart?scope=system"
```

For development, `servicedeck backend --port 8000` listens on `http://127.0.0.1:8000` instead,
without per-user access control.

The API has no authentication of its own. Access control is the socket's ownership and
peer-UID check, and privileged actions are authorized by Polkit or sudo. See the
[security model](../security/security-model.md).

### Python client

`servicedeck.api_client` contains a synchronous `ServiceDeckClient` (httpx) and an
`AsyncServiceDeckClient`:

```python
from servicedeck.api_client import ServiceDeckClient

client = ServiceDeckClient()                     # default backend URL
for svc in client.list_services(scope="system"):
    print(svc.name, svc.active_state)
client.restart_service("nginx", scope="system", device_id="web1")   # remote host
```

Passing `device_id` sends a call to the `/api/remote/{device_id}/...` equivalent of the local
route. `watch_services()` and `follow_logs()` return a closable `EventStream`.

## Conventions

- **Unit names** preserve supported suffixes (`.service`, `.timer`, `.socket`, `.target`); bare names default to `.service`. They are validated, and invalid characters return 400.
- **`unit_type`** is an optional query parameter on list and event-stream endpoints: `service`, `timer`, `socket`, `target`, or `all`. Defaults to `service`.
- **`scope`** is a query parameter, `user` or `system`. For local routes it defaults to the
  backend's [active scope](#scope). For remote routes it defaults to `user`.
- **Errors** return a JSON body:

  ```json
  {"error": "PolkitAgentUnavailable", "message": "…", "details": {"action": "restart", "service": "nginx.service", "scope": "system"}}
  ```

  `error` is the exception name (see [Errors](#errors)). Request validation errors return
  FastAPI's standard 422 body.

## Root and health

| Method | Path | Description |
|---|---|---|
| GET | `/` | Name, version, `"status": "running"`, and links to the docs and main endpoints |
| GET | `/api/health` | Backend and systemd connection health |

`/api/health` response:

| Field | Description |
|---|---|
| `status` | `ok` (both buses connected), `degraded` (one), `down` (none) |
| `systemd_connected`, `systemd_user_connected`, `systemd_system_connected` | Bus connection state |
| `active_scope` | Current default scope |
| `version` | ServiceDeck version |
| `listen_address` | Where the backend listens (socket path or `host:port`) |
| `allow_interactive_authorization` | Whether Polkit may prompt interactively |

## Scope

| Method | Path | Body | Description |
|---|---|---|---|
| GET | `/api/scope` | | `{"active_scope", "available_scopes": ["user", "system"]}` |
| POST | `/api/scope` | `{"scope": "system"}` | Change the default scope for local routes (recorded in the security log) |

## Local services

All under `/api/services`. All accept `?scope=`.

| Method | Path | Description | Response |
|---|---|---|---|
| GET | `/api/services` | List units (`?unit_type=service\|timer\|socket\|target\|all`, default `service`) | array of [Service](#service) |
| GET | `/api/services/{name}` | One service | [Service](#service) |
| POST | `/api/services/{name}/start` | Start | [Operation](#operation) |
| POST | `/api/services/{name}/stop` | Stop | Operation |
| POST | `/api/services/{name}/restart` | Restart | Operation |
| POST | `/api/services/{name}/reload` | Reload | Operation |
| POST | `/api/services/{name}/enable` | Enable | Operation |
| POST | `/api/services/{name}/disable` | Disable | Operation |
| POST | `/api/services/{name}/mask` | Mask | Operation |
| POST | `/api/services/{name}/unmask` | Unmask | Operation |
| GET | `/api/services/{name}/resources` | Resource usage and health | [Resources](#resources) |
| GET | `/api/services/{name}/logs?lines=200` | Recent journal lines (`lines` 1–5000) | `{"service", "logs", "scope", "lines"}` |
| GET | `/api/services/{name}/logs/follow?lines=200` | **SSE**: follow the journal (`lines` 0–2000 sent first) | [Log stream](#log-stream) |
| GET | `/api/services/{name}/unit-file` | Unit file and drop-ins | [Unit file](#unit-file) |
| PUT | `/api/services/{name}/override` | Write a drop-in. Body `{"content", "drop_in": "override.conf"}` | [Override result](#override-result) |
| DELETE | `/api/services/{name}/override` | Revert to vendor configuration | `{"success", "service", "scope", "removed_paths"}` |
| POST | `/api/services/create` | Create a unit file. Body `{"name", "content", "scope"?, "overwrite": false}`. Returns **201** | `{"success", "service", "path", "scope"}` |

Writing an override validates the text, writes it atomically, runs `daemon-reload`, and
restores the previous file if the unit no longer loads (400 with systemd's error). Content
with only comments removes the drop-in (`"removed": true`). System-scope writes (override,
revert, create) need [local administrator access](#local-administrator-access) and otherwise
return 403 `LocalElevationRequiredError`.

## Events and daemon

| Method | Path | Description |
|---|---|---|
| GET | `/api/events?scope=&unit_type=` | **SSE**: unit changes. See [Service event stream](#service-event-stream) |
| POST | `/api/daemon/reload?scope=` | `daemon-reload`. Returns `{"success", "scope", "message"}` |

## Local administrator access

A sudo-started root helper for system unit-file writes on this computer.

| Method | Path | Body | Description |
|---|---|---|---|
| GET | `/api/elevation` | | `{"elevated", "idle_timeout"}` |
| POST | `/api/elevation` | `{"password": "…"}` or `{}` for passwordless sudo | Start the session. 401 `RemoteSudoAuthError` for a wrong password, 403 `RemoteSudoUnavailableError` if sudo can't be used |
| DELETE | `/api/elevation` | | End the session |

The session ends by itself after `SERVICEDECK_LOCAL_ADMIN_IDLE_TIMEOUT` seconds without a
privileged write.

## Remote devices

Configuration and connection of remote hosts, under `/api/remote/devices`.

| Method | Path | Body | Description |
|---|---|---|---|
| GET | `/api/remote/devices` | | List devices, each with `connected` |
| POST | `/api/remote/devices` | [Device](#device) | Add or replace a device. Returns **201** |
| DELETE | `/api/remote/devices/{id}` | | Remove. Returns **204**, or 404 |
| POST | `/api/remote/devices/{id}/connect` | | Open SSH and start the agent. Returns `{"device_id", "connected", "remote_host", "remote_user", "remote_uid", "remote_version", "elevated"}` |
| POST | `/api/remote/devices/{id}/disconnect` | | Close the connection (and the root agent) |
| GET | `/api/remote/devices/{id}/status` | | Live connection state, agent identity, `elevated` |
| GET | `/api/remote/devices/{id}/host-key` | | `{"hostname", "port", "status", "key_type", "fingerprint"}`; `status` is `trusted`, `unknown` or `changed` |
| POST | `/api/remote/devices/{id}/host-key/trust` | `{"fingerprint": "SHA256:…"}` | Trust the key. Refused if the key no longer matches the fingerprint, or has changed |
| POST | `/api/remote/devices/{id}/setup-key` | `{"password": "…"}` | Install the login key (one password login). Returns `{"device", "key_path", "key_fingerprint", "added"}` |
| POST | `/api/remote/devices/{id}/elevate` | `{"password": "…"}` or `{}` | Start the root agent through sudo. Returns `{"device_id", "elevated"}` |
| POST | `/api/remote/devices/{id}/drop-privileges` | | Stop the root agent; the normal connection stays open |

A typical first connection: `connect` → 409 `RemoteHostKeyUnknownError` (fingerprint in
`details`) → `host-key/trust` → `connect` → 401 `SSHAuthenticationError` → `setup-key` →
`connect`. A system-scope change then returns 403 `RemoteElevationRequiredError` → `elevate` →
retry.

## Remote services

Under `/api/remote/{device_id}`. These mirror the local routes and take `?scope=` (default
`user`). The first request to a device connects it automatically.

| Method | Path |
|---|---|
| GET | `/services`, `/services/{name}` (`?unit_type=` on list) |
| POST | `/services/{name}/{start,stop,restart,reload,enable,disable,mask,unmask}` |
| GET | `/services/{name}/resources` |
| GET | `/services/{name}/logs?lines=`, `/services/{name}/logs/follow?lines=` (SSE) |
| GET | `/services/{name}/unit-file` |
| PUT, DELETE | `/services/{name}/override` |
| POST | `/services/create` (returns **200**, unlike the local 201) |
| POST | `/daemon/reload` |
| GET | `/events` (SSE; accepts `?unit_type=`) |
| GET | `/health` → `{"device_id", "healthy", "scope"}` |

While the device is elevated, system-scope requests go to the root agent.

## Server-Sent Events

Streaming endpoints return `text/event-stream`. Each message is:

```
event: <name>
data: <json>

```

A `: keepalive` comment is sent every 15 seconds while idle. The stream is set up before the
response starts, so a failure to start (unknown service, permission, connection) returns a
normal HTTP error status instead of a stream. The last event is `end`, or `error` with
`{"error": "<type>", "message": "…"}`.

### Service event stream

`GET /api/events` and `GET /api/remote/{id}/events`:

| Event | Data | Meaning |
|---|---|---|
| `ready` | `{"scope"}` | Watching has started; later changes will be reported |
| `service` | [Service](#service) | A service changed or appeared |
| `removed` | `{"name", "scope"}` | A unit no longer exists |
| `resync` | `{"scope"}` | Something changed in bulk (daemon-reload, enable/disable); re-list |
| `end` / `error` | | The stream finished |

### Log stream

`GET /api/services/{name}/logs/follow` and the remote equivalent:

| Event | Data |
|---|---|
| `ready` | `{"service", "scope"}` |
| `log` | `{"line": "…"}` |
| `end` / `error` | |

```bash
curl -N --unix-socket "$SOCK" "http://localhost/api/services/nginx/logs/follow?scope=system&lines=10"
```

## Objects

### Service

| Field | Example |
|---|---|
| `name` | `nginx.service` |
| `description` | `A high performance web server` |
| `load_state` | `loaded`, `not-found`, `masked`, `bad-setting` |
| `active_state` | `active`, `inactive`, `failed`, `activating`, `deactivating` |
| `sub_state` | `running`, `dead`, `exited`, … |
| `unit_file_state` | `enabled`, `disabled`, `static`, `masked`, … |
| `scope` | `user` or `system` |

### Operation

`{"success", "service", "operation", "scope", "message"}`

### Resources

| Field | Description |
|---|---|
| `service`, `scope`, `active_state` | |
| `cpu_usage_nsec` | Total CPU time |
| `memory_current_bytes` | Current memory |
| `disk_read_bytes`, `disk_write_bytes` | Total I/O |
| `tasks_current`, `main_pid` | |
| `active_enter_timestamp` | When it became active (µs since epoch) |
| `n_restarts` | Automatic restarts (`NRestarts`) |
| `result` | `success`, `exit-code`, `signal`, `core-dump`, `timeout`, … |
| `exec_main_code`, `exec_main_status` | How the main process last ended: 1 exited, 2 killed, 3 dumped core, with the status or signal |
| `exec_main_exit_timestamp`, `state_change_timestamp` | µs since epoch |
| `triggers`, `triggered_by` | Related unit names (e.g. a timer or socket and the service it triggers) |
| `next_elapse_realtime`, `next_elapse_monotonic`, `last_trigger_timestamp`, `persistent` | Timer schedule fields (`.timer` units only) |
| `listen`, `n_accepted`, `n_connections` | Socket listener endpoints and connection counts (`.socket` units only) |

Fields are `null` when systemd doesn't report them (for example for an inactive unit).

### Unit file

`{"service", "scope", "fragment_path", "content", "drop_ins": [{"path", "content", "editable"}], "override_path", "need_daemon_reload"}`.
`editable` is true for drop-ins in the writable directory. `override_path` is where an
override would be written.

### Override result

`{"success", "service", "scope", "path", "removed", "load_state", "warnings"}`

### Device

| Field | Required | Default |
|---|---|---|
| `id` | yes | |
| `display_name` | yes | |
| `hostname` | yes | |
| `port` | | 22 (1–65535) |
| `username` | | `null` (SSH default) |
| `ssh_key_path` | | `null` (ssh-agent) |
| `agent_mode` | | `bundled` (`installed`, `auto`) |

## Errors

| Status | `error` values | Typical cause |
|---|---|---|
| 400 | `InvalidServiceNameError`, `ServiceOperationError` | Bad name, systemd rejected the operation, invalid unit text, override rolled back |
| 401 | `AuthenticationRequired`, `SSHAuthenticationError`, `RemoteSudoAuthError` | SSH key refused (set up key login), wrong sudo password |
| 403 | `AuthorizationDenied`, `PolkitAgentUnavailable`, `PermissionDeniedError` | Polkit denied, no Polkit agent to ask, filesystem permission |
| 403 | `RemoteElevationRequiredError`, `LocalElevationRequiredError` | Administrator access needed: call `elevate` or `/api/elevation` and retry |
| 403 | `RemoteSudoUnavailableError` | Account can't use sudo, or `requiretty` |
| 403 | `RemoteDeviceNotTrustedError`, `RemoteDeviceRevokedError`, `RemoteAuthorizationMissingError` | Device trust problems |
| 404 | `ServiceNotFoundError` | No such unit (and `DELETE` of an unknown device) |
| 409 | `RemoteHostKeyUnknownError` | First connection; `details` holds the fingerprint to confirm |
| 500 | `ServiceDeckError` | Unexpected error |
| 502 | `RemoteHostKeyChangedError` | The host key changed; never overridden |
| 502 | `RemoteConnectionError`, `RemoteProtocolError`, `RemoteKeySetupError` | Unknown device, SSH or agent failure, key installation failed |
| 503 | `SystemdConnectionError` | D-Bus or systemd unreachable |
| 504 | `RemoteTimeoutError` | SSH connect (15 s) or request (30 s) timeout |

`AuthenticationRequired` responses include the header `WWW-Authenticate: Bearer`.
