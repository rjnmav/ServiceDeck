# Remote management

Remote hosts are managed over SSH only. The local backend opens an
SSH connection, starts the ServiceDeck agent as a process on the remote host, and exchanges
length-prefixed JSON messages with it over the process's stdin and stdout. The agent
reuses the backend's `ServiceManager` and D-Bus adapter, so remote operations behave exactly
like local ones. Nothing listens on the network on the remote side, and by default nothing
is installed there.

```mermaid
flowchart LR
    subgraph local["This computer: backend"]
        R["routes/remote.py<br/>routes/devices.py"] --> RM["RemoteManager"]
        RM --> CM["RemoteConnectionManager"]
        CM --> T["SSHTransport<br/>asyncssh"]
        T --> CH1["AgentChannel"]
        T --> PA["PrivilegedAgent"]
        PA --> CH2["AgentChannel"]
        CFG["remote-devices.json<br/>known_hosts<br/>ssh/id_ed25519"] -.-> CM
    end
    subgraph host["Remote host"]
        A["agent, as the SSH user<br/>ProtocolServer, RequestDispatcher,<br/>ServiceManager, D-Bus"]
        RA["root agent via sudo<br/>same code, uid 0"]
    end
    CH1 ==>|"SSH channel: python3 -c loader"| A
    CH2 ==>|"SSH channel: sudo, then python3 -c loader"| RA
```

## Components

| Module | Responsibility |
|---|---|
| `backend/remote/device_config.py` | `RemoteDevice` (`id`, `display_name`, `hostname`, `port`, `username`, `ssh_key_path`, `agent_mode`) and `DeviceConfigManager`, which stores them in `~/.config/servicedeck/remote-devices.json` (`0600`, atomic). Never stores credentials. |
| `backend/remote/transport.py` | `SSHTransport`: the asyncssh connection, launching the agent (by agent mode), the handshake, and the root agent. All asyncssh imports and exception translation are confined to this file. |
| `backend/remote/bundle.py` | Builds the in-memory agent bundle and its loader |
| `backend/remote/channel.py` | `AgentChannel`: owns an agent's stdout after the handshake, multiplexes requests and streams. `drain_stderr` collects agent logs. |
| `backend/remote/connection.py` | `RemoteConnectionManager`: one transport per device; connect, elevate, drop, disconnect |
| `backend/remote/known_hosts.py` | `KnownHostsStore`: trust-on-first-use host key verification |
| `backend/remote/keys.py`, `key_setup.py` | `ServiceDeckKeyStore` (dedicated key) and the one-time password login that installs it |
| `backend/remote/privileged.py` | `PrivilegedAgent` (remote root agent through sudo) and `LocalPrivilegedAgent` |
| `backend/remote/errors.py` | Agent error codes → domain exceptions (shared with `LocalAdminSession`) |
| `core/remote_manager.py` | `RemoteManager`: mirrors the `ServiceManager` API for a device, routes calls to the right agent, retries once on a broken transport |
| `remote/models.py`, `remote/protocol.py` | Wire messages and framing, shared with the agent |
| `remote_agent/server.py`, `dispatcher.py`, `main.py` | The agent: stdio loop, method dispatch onto a local `ServiceManager`, streams |

## Connecting

1. **Host key.** `SSHTransport` connects with asyncssh using `known_hosts` files from
   `KnownHostsStore.paths()` (`~/.ssh/known_hosts` read-only, plus ServiceDeck's own file).
   An unknown key raises `RemoteHostKeyUnknownError` (409, fingerprint in `details`). A key
   that differs from a stored one raises `RemoteHostKeyChangedError` and is never overwritten.
2. **Authentication.** Public-key only: the device's `ssh_key_path` if set, otherwise the
   ssh-agent and default keys. Agent forwarding is off. A refusal raises
   `SSHAuthenticationError` (401), which clients answer with key setup.
3. **Agent launch** by `agent_mode`:
   - `bundled`: `exec python3 -c '<loader>' <length>`, then the compressed bundle on stdin;
   - `installed`: `exec servicedeck-remote`;
   - `auto`: `command -v servicedeck-remote` (10 s), then one of the two.
4. **Handshake.** The agent sends `hello` (host, user, uid, versions). The transport then
   hands the process to an `AgentChannel`.

Timeouts: 15 s to connect, 30 s per request. `RemoteManager` connects on first use, and if a
request fails because the transport broke, reconnects and retries it once.

## The in-memory agent bundle

`bundle.py` builds a two-stage in-memory bootstrap, so remote hosts need only `python3`:

- **Stage 1** is a short stdlib-only loader passed on the command line (base64). It checks
  the Python version (3.10+), reads exactly `<length>` bytes from stdin, decompresses them
  with zlib and executes them.
- **Stage 2** is the payload: the sources of the agent's modules plus pure-Python
  `dbus_fast`, with a `sys.meta_path` importer that serves them from memory. Source names
  appear as `<servicedeck-agent>/…` in tracebacks. The payload is about 75 KB compressed.

The modules included are listed in `AGENT_SERVICEDECK_PATHS`:

```
__init__.py, remote/, remote_agent/, backend/__init__.py, backend/exceptions.py,
backend/models/, backend/core/__init__.py, backend/core/service_manager.py,
backend/infrastructure/__init__.py, backend/infrastructure/dbus/
```

**Constraint:** everything the agent imports must be stdlib or `dbus_fast`. No pydantic,
FastAPI, PySide6, asyncssh or httpx. That's why the D-Bus code takes `DbusSettingsLike`
rather than the pydantic `Settings`. `tests/unit/test_agent_bundle.py` builds the bundle and
runs it under `python -I -S` to enforce this. The packaged `.deb` keeps the `.py` sources
installed because the bundle is built from them at run time.

## The agent

`remote_agent/main.py` sets `PR_SET_PDEATHSIG` (so it dies with the SSH session), logs to
stderr, connects the system bus (and the user bus unless running as root), and runs
`ProtocolServer`:

- reads frames from stdin, sends `hello`, then dispatches each `request` concurrently;
- `RequestDispatcher` maps method names (`service.list`, `service.restart`,
  `service.override.write`, …) onto the local `ServiceManager` and converts exceptions to
  error codes;
- `stream.*` requests return `{"stream": <id>}` and then run as background tasks emitting
  `event` messages until they finish or the backend sends `cancel`. The last event is always
  `end`.

See the [remote protocol reference](../reference/remote-protocol.md) for messages, methods and
error codes.

## Multiplexing: AgentChannel

After the handshake, one `AgentChannel` per agent process owns its stdout:

- a single reader task decodes frames, resolves the pending request with the matching `id`,
  and routes `event` messages to the `RemoteStream` with the matching stream id;
- writes are serialized with a lock;
- any number of requests can be in flight, alongside open streams (the live service list,
  followed logs, the GUI's watch monitor);
- when the process ends or a frame is invalid, every pending request and stream fails with
  `RemoteConnectionError`, and the transport is torn down.

## Administrator access: the root agent

Remote system services are changed through a second agent running as root, started
through sudo:

```mermaid
sequenceDiagram
    participant C as Client
    participant RM as RemoteManager
    participant A as Agent (alice)
    participant PA as PrivilegedAgent
    participant RA as Root agent
    C->>RM: restart nginx (system)
    RM->>A: service.restart
    A-->>RM: AUTHORIZATION_DENIED or AUTHENTICATION_REQUIRED
    RM-->>C: 403 RemoteElevationRequiredError
    C->>RM: POST .../elevate with password
    RM->>PA: start on the same SSH connection
    PA->>RA: exec sudo -k -S -p PROMPT -- sh -c (print READY, run agent)
    RA-->>PA: PROMPT marker on stderr
    PA->>RA: password (once)
    RA-->>PA: READY marker on stderr
    PA->>RA: bundle, then frames
    RA-->>PA: hello, uid 0
    C->>RM: restart nginx (system), retried
    RM->>RA: service.restart
    RA-->>C: 200
```

- While a device is elevated, `RemoteManager._execute` sends every `scope="system"` call to
  the root agent. User-scope calls stay with the normal agent.
- If the root agent ends, the next system call raises `RemoteElevationRequiredError` again.
  It is never silently retried as the normal user.
- For a non-elevated system call, the agent's permission-type error codes become
  `RemoteElevationRequiredError` (403). The GUI (`remote_onboarding.handle_elevation_error`)
  and the CLI then try passwordless sudo (`sudo -n`), and ask for the password if needed.
- A second password prompt means the password was wrong (`RemoteSudoAuthError`, 401). sudo
  refusals (not in sudoers, `requiretty`, not installed) become `RemoteSudoUnavailableError`
  (403). The hello must report uid 0.
- `drop-privileges` sends `goodbye` and stops the root agent. Disconnecting stops both agents.
- The password is a `SecretStr`, written once to sudo's stdin and never logged or stored.
  Events are logged as `EVENT=remote_elevation`.

## Onboarding: trust and key setup

These replace running `ssh` and `ssh-copy-id` by hand:

- **`KnownHostsStore`** (TOFU) reads `~/.ssh/known_hosts` and ServiceDeck's
  `~/.config/servicedeck/known_hosts`, and writes only the latter. Its status for a host is
  `trusted`, `unknown` or `changed` (a revoked key counts as changed). `trust(fingerprint)`
  fetches the key again and refuses if it no longer matches the fingerprint the user
  confirmed, or if the host is `changed`.
- **`ServiceDeckKeyStore`** creates `~/.config/servicedeck/ssh/id_ed25519` (no passphrase,
  `0600`, comment `servicedeck@<host>`).
- **`key_setup.setup_key`** requires a trusted host key, logs in once with the password, and
  runs a small `sh` script that receives the public key on stdin and appends it to
  `~/.ssh/authorized_keys` (creating `~/.ssh` `0700` and the file `0600`, running
  `restorecon` when available). The dedicated key gets the `restrict` option; a user-chosen
  key is installed as is. It then verifies a key-only login and saves `ssh_key_path` on the
  device.

The GUI drives this from `gui/views/dialogs/remote_onboarding.py` (`connect_with_onboarding`,
with at most six onboarding steps per attempt). The CLI uses `servicedeck remote setup-key`.
