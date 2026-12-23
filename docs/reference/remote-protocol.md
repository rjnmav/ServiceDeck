# Remote protocol reference

The backend and the remote agent (`servicedeck-remote`) talk over the standard input and
output of a process started through SSH. This page specifies that protocol. The shared
implementation is in `src/servicedeck/remote/` (`models.py`, `protocol.py`). The agent side
is `src/servicedeck/remote_agent/`.

Current version: `PROTOCOL_VERSION = 1`.

## Transport

- **stdout** (agent → backend) carries only protocol frames.
- **stdin** (backend → agent) carries only protocol frames, after the optional bootstrap
  (below).
- **stderr** carries the agent's log output. The backend logs it under
  `servicedeck.remote.agent`. During privileged start-up it also carries sudo's prompt and
  ready markers.

Anything else printed on stdout, such as a shell startup file writing text, breaks framing,
and the connection fails with `RemoteProtocolError`.

## Framing

Every message is one frame:

```
<length>\n<json>\n
```

- `<length>` is the byte length of `<json>` in ASCII decimal.
- `<json>` is a compact UTF-8 JSON object with a `type` field.
- The trailing newline is required.

A bad length header or a missing trailing newline is a protocol error.

## Bootstrap (bundled mode)

In the default `bundled` agent mode, the backend runs the agent from memory without
installing anything:

1. It executes `exec python3 -c '<loader>' <N>` over SSH. The loader is small, base64-encoded
   and stdlib-only.
2. The loader checks that Python is 3.10 or newer, reads exactly `N` bytes from stdin,
   decompresses them with zlib, and executes the payload.
3. The payload contains the agent's module sources (an allowlisted subset of `servicedeck`
   plus pure-Python `dbus_fast`), installs an in-memory importer, and runs the agent.
4. From then on stdin/stdout carry frames.

In `installed` mode the backend runs `exec servicedeck-remote` instead. `auto` checks for an
installed agent with `command -v servicedeck-remote` first.

## Messages

| `type` | Direction | Fields |
|---|---|---|
| `hello` | agent → backend, first message | `version`, `host`, `user`, `uid`, `servicedeck_version` |
| `request` | backend → agent | `id`, `method`, `params` |
| `response` | agent → backend | `id`, `success`, `result`, `error` (`{code, message, details}`, only on failure) |
| `event` | agent → backend | `stream`, `event`, `data` |
| `cancel` | backend → agent | `stream` |
| `goodbye` | either | `reason` |
| `auth_challenge`, `auth_response` | | Reserved, currently unused |

The `hello` identifies the remote account and is reported by the connect and status
endpoints. A root agent must report `uid` 0.

## Methods

Every method accepts `scope` (`user` or `system`) in `params`.

| Method | Params | Result |
|---|---|---|
| `service.list` | `scope`, optional `unit_types` | list of units |
| `service.get` | `name` | service |
| `service.start`, `.stop`, `.restart`, `.reload`, `.enable`, `.disable`, `.mask`, `.unmask` | `name` | operation result |
| `daemon.reload` | | |
| `service.resources` | `name` | resource usage and health |
| `service.logs` | `name`, `lines` (200) | `{"logs"}` |
| `service.unit_file` | `name` | `{"path", "content"}` |
| `service.unit_info` | `name` | unit file with drop-ins |
| `service.override.write` | `name`, `content`, `drop_in` | override result |
| `service.override.revert` | `name` | `{"removed": [paths]}` |
| `service.create` | `name`, `content`, `overwrite` | `{"path"}` |
| `health.check` | | `{"healthy"}` |
| `stream.services` | `scope`, optional `unit_types` | stream (see below) |
| `stream.logs` | `name`, `lines` | stream |

An unknown method returns `INVALID_PARAMS`.

## Streams

A `stream.*` request is answered immediately with `{"stream": <request id>}`. The agent then
sends `event` messages with that `stream` id:

- `stream.services`: `ready`, `service` (data: a service), `removed` (data: `{name, scope}`),
  `resync`;
- `stream.logs`: `ready`, `log` (data: `{"line"}`).

The last event of every stream is `end`, with `data` `null` on a normal end or
`{"error": {code, message, details}}`. The backend sends `cancel` with the stream id to stop a
stream; the agent answers with `end`. Requests and streams are multiplexed, and any number
can be open at once.

## Error codes

| Code | Mapped to |
|---|---|
| `SERVICE_NOT_FOUND` | `ServiceNotFoundError` (404) |
| `INVALID_SERVICE_NAME` | `InvalidServiceNameError` (400) |
| `SERVICE_OPERATION_FAILED` | `ServiceOperationError` (400) |
| `AUTHENTICATION_REQUIRED` | Polkit agent unavailable / authentication required |
| `AUTHORIZATION_DENIED` | `AuthorizationDeniedError` (403) |
| `PERMISSION_DENIED` | `PermissionDeniedError` (403) |
| `SYSTEMD_CONNECTION_ERROR` | `SystemdConnectionError` (503) |
| `INVALID_PARAMS` | Bad parameters or unknown method |
| `SERVICEDECK_ERROR`, `INTERNAL_ERROR` | `ServiceDeckError` (500) |

For a `system`-scope call made through the normal (unprivileged) agent,
`AUTHENTICATION_REQUIRED`, `AUTHORIZATION_DENIED` and `PERMISSION_DENIED` become
`RemoteElevationRequiredError` (403), so the client can offer administrator access. The
mapping lives in `src/servicedeck/backend/remote/errors.py`.

## Privileged (root) agent

To get administrator access, the backend runs the same agent through sudo on the existing SSH
connection:

```
exec sudo -k -S -p servicedeck-sudo-password: -- sh -c 'echo servicedeck-sudo-ready >&2; <agent command>'
```

(With `-n` instead of `-k -S -p …` for passwordless sudo.)

1. If the prompt marker `servicedeck-sudo-password:` appears on stderr, the backend writes the
   password once on stdin. A second prompt means it was wrong (`RemoteSudoAuthError`).
2. When `servicedeck-sudo-ready` appears, the bootstrap (bundled mode) and then the frames
   follow as above.
3. The `hello` must report `uid` 0.

sudo failures such as *not in sudoers*, *requiretty* or *command not found* map to
`RemoteSudoUnavailableError`. On drop, the backend sends `goodbye` with reason
`drop-privileges`.

The local equivalent (`LocalPrivilegedAgent`, for system unit files on this computer) runs the
same handshake on a local `/bin/sh` subprocess with the backend's own Python.

## Agent process lifetime

The agent sets `PR_SET_PDEATHSIG` to `SIGTERM`, so it ends when its parent (the SSH session)
ends. It handles `SIGTERM` and `SIGINT`, exits on end of input, and listens on no port.
