# How ServiceDeck Connects to Remote Hosts, Manages SSH, and Communicates

This document provides a detailed code-level walkthrough of how the ServiceDeck host (the local backend) discovers, verifies, authenticates, launches, and communicates with remote Linux machines over SSH.

---

## Table of Contents

1. [High-Level Architecture](#1-high-level-architecture)
2. [Device Configuration & Persistence](#2-device-configuration--persistence)
3. [Host Key Trust (TOFU) & Verification](#3-host-key-trust-tofu--verification)
4. [SSH Authentication & Remote Password Auth Flows](#4-ssh-authentication--remote-password-auth-flows)
5. [Establishing the SSH Connection (`SSHTransport`)](#5-establishing-the-ssh-connection-sshtransport)
6. [Launching the Remote Agent & In-Memory Bootstrap](#6-launching-the-remote-agent--in-memory-bootstrap)
7. [Remote Agent Startup & D-Bus Bridging](#7-remote-agent-startup--d-bus-bridging)
8. [Wire Protocol & Framing](#8-wire-protocol--framing)
9. [Channel Multiplexing (`AgentChannel` & `ProtocolServer`)](#9-channel-multiplexing-agentchannel--protocolserver)
10. [Request Execution, Error Mapping & Auto-Reconnect](#10-request-execution-error-mapping--auto-reconnect)
11. [Administrator Elevation (`sudo` Root Agent)](#11-administrator-elevation-sudo-root-agent)
12. [Teardown & Process Lifetime](#12-teardown--process-lifetime)

---

## 1. High-Level Architecture

ServiceDeck manages remote systemd hosts exclusively over **SSH**. Instead of running a listening network daemon on the remote machine or shelling out to `systemctl` on every call, the local backend opens a persistent SSH connection (`asyncssh`), spawns a headless Python agent (`servicedeck-remote`) as an SSH exec process, and speaks a custom **length-prefixed JSON protocol** over the process's `stdin` and `stdout` pipes.

```mermaid
flowchart LR
    subgraph LocalHost["Local Host (ServiceDeck Backend)"]
        API["REST / SSE Routes<br/>routes/devices.py, routes/remote.py"]
        RM["RemoteManager<br/>core/remote_manager.py"]
        CM["RemoteConnectionManager<br/>remote/connection.py"]
        T["SSHTransport (asyncssh)<br/>remote/transport.py"]
        CH1["AgentChannel (normal)<br/>remote/channel.py"]
        PA["PrivilegedAgent (root)<br/>remote/privileged.py"]
        CH2["AgentChannel (root)<br/>remote/channel.py"]
        STORE["~/.config/servicedeck/<br/>remote-devices.json, known_hosts, ssh/"]

        API --> RM
        RM --> CM
        CM --> T
        T --> CH1
        T --> PA
        PA --> CH2
        STORE -.-> RM
        STORE -.-> T
    end

    subgraph RemoteHost["Remote Host (over single SSH connection)"]
        SSHD["sshd"]
        A1["Normal Agent (SSH user)<br/>remote_agent/main.py<br/>ProtocolServer + RequestDispatcher"]
        A2["Root Agent (uid 0 via sudo)<br/>remote_agent/main.py<br/>ProtocolServer + RequestDispatcher"]
        DBUS_U["User D-Bus &<br/>System D-Bus (unprivileged)"]
        DBUS_S["System D-Bus (uid 0)<br/>+ /etc/systemd/system writes"]

        SSHD -->|"SSH exec channel 1"| A1
        SSHD -->|"SSH exec channel 2 (sudo)"| A2
        A1 --> DBUS_U
        A2 --> DBUS_S
    end

    CH1 <==>|"stdin / stdout frames"| SSHD
    CH2 <==>|"stdin / stdout frames"| SSHD
```

Key design properties:
- **Zero remote network ports:** The remote agent never binds to a TCP or Unix socket; all I/O happens over SSH stdio channels.
- **Zero remote installation required (default):** In `bundled` mode, the backend streams a self-contained zlib-compressed Python bundle over SSH `stdin` and executes it directly in memory.
- **Shared business logic:** The remote agent runs the exact same `ServiceManager`, `DbusSystemdAdapter`, and `DbusConnectionManager` code used on the local machine.
- **All `asyncssh` code is isolated:** Only modules under `src/servicedeck/backend/remote/` (`transport.py`, `known_hosts.py`, `keys.py`, `key_setup.py`, `privileged.py`) import `asyncssh`.

---

## 2. Device Configuration & Persistence

Remote hosts are represented by the frozen dataclass `RemoteDevice` and managed by `DeviceConfigManager` in `src/servicedeck/backend/remote/device_config.py`.

`RemoteDevice` fields:
- `id`: Unique slug/alias (e.g., `"srv1"`).
- `display_name`: Human-readable name.
- `hostname`: IP address or DNS hostname.
- `port`: SSH port (default `22`).
- `username`: SSH login username (`None` lets `asyncssh` use the local default user).
- `ssh_key_path`: Path to the private key used to authenticate (`None` falls back to `asyncssh` default keys / `ssh-agent`).
- `agent_mode`: How the remote agent is launched—one of `AGENT_MODES = ("bundled", "installed", "auto")`, defaulting to `"bundled"`.

Configuration is persisted to `~/.config/servicedeck/remote-devices.json` (`DEFAULT_CONFIG_PATH`). Writes are performed atomically via a `.tmp` file with `0o600` permissions (`os.chmod(temp_file, 0o600)` followed by `temp_file.replace(...)`). Passwords and private key contents are **never** stored in this file.

---

## 3. Host Key Trust (TOFU) & Verification

Before an SSH session is established, ServiceDeck enforces strict host-key verification via `KnownHostsStore` (`src/servicedeck/backend/remote/known_hosts.py`).

### Trust Store Files
`KnownHostsStore.paths()` always supplies two sources to `asyncssh`:
1. `~/.ssh/known_hosts` (`OPENSSH_KNOWN_HOSTS_PATH`, read-only, if present) — so hosts already trusted via OpenSSH work out of the box.
2. `~/.config/servicedeck/known_hosts` (`DEFAULT_KNOWN_HOSTS_PATH`) — the only file ServiceDeck writes to. `_ensure_file()` creates the parent directory with mode `0o700` and creates the file with `0o600` (`os.O_WRONLY | os.O_CREAT | os.O_EXCL`).

Because the ServiceDeck file is always created before connecting, `paths()` is never empty, ensuring `asyncssh` host-key verification can never be accidentally disabled.

### Host Key Classification & TOFU Flow
1. **Fetching (`KnownHostsStore.fetch`):** Calls `asyncssh.get_server_host_key(hostname, port)` with a `15.0`s timeout (`_HOST_KEY_FETCH_TIMEOUT`).
2. **Classifying (`KnownHostsStore.classify`):** Reads the known-hosts files with `asyncssh.read_known_hosts(self.paths())` and runs `known.match(hostname, "", port)`:
   - If the key matches `revoked_keys` → `"changed"`.
   - If the key matches `host_keys` → `"trusted"`.
   - If other `host_keys` exist for that host but do not match → `"changed"`.
   - If no keys exist for that host → `"unknown"`.
3. **Handling Rejection on Connect:** When `asyncssh.connect(...)` raises `asyncssh.HostKeyNotVerifiable`, `SSHTransport._host_key_error()` calls `self._known_hosts.check(hostname, port)` and translates the status:
   - `"unknown"` → `RemoteHostKeyUnknownError` (HTTP `409 Conflict`), carrying `hostname`, `port`, `status`, `key_type`, and `fingerprint` in `details`.
   - `"changed"` → `RemoteHostKeyChangedError` (HTTP `502 Bad Gateway`). Changed keys are **never** overwritten automatically; the user must manually remove the stale entry (e.g., via `ssh-keygen -R`).
4. **Trusting (`KnownHostsStore.trust`):** Triggered via `POST /api/remote/devices/{device_id}/host-key/trust` (or CLI prompt). It **re-fetches** the server's host key, verifies `info.fingerprint == expected_fingerprint` (to prevent TOCTOU swaps), refuses if `info.status == "changed"`, and appends `<pattern> <algorithm> <blob>\n` to `~/.config/servicedeck/known_hosts` (using `hostname` for port `22`, or `[{hostname}]:{port}` otherwise).

---

## 4. SSH Authentication & Remote Password Auth Flows

ServiceDeck **never stores passwords** and **never uses password authentication for normal persistent SSH sessions**. `SSHTransport.connect()` only passes `client_keys` (if `device.ssh_key_path` is set) or lets `asyncssh` fall back to default user keys / `ssh-agent`—no `password` argument is ever passed there.

Instead, remote system passwords are used **ephemerally** in exactly two places:
1. **SSH account password authentication (one-time key setup):** Used once during onboarding (`POST /api/remote/devices/{device_id}/setup-key`) to log into the remote SSH account and install an authorized public key.
2. **Remote `sudo` password authentication (administrator elevation):** Used once per elevated session (`POST /api/remote/devices/{device_id}/elevate`) when `scope="system"` operations require root privileges (`uid 0`) and passwordless `sudo` (`sudo -n`) is not configured (covered in [Section 11](#11-administrator-elevation-sudo-root-agent)).

### Key Generation (`ServiceDeckKeyStore`)
Implemented in `src/servicedeck/backend/remote/keys.py`:
- By default, ServiceDeck generates a dedicated passphrase-less **Ed25519** key pair under `~/.config/servicedeck/ssh/` (directory `0o700`):
  - Private key: `id_ed25519` (mode `0o600`, written atomically via `_write_atomic`).
  - Public key: `id_ed25519.pub` (mode `0o644`, comment `servicedeck@<local-hostname>`).
- Dedicated keys have no passphrase so the backend can reconnect unattended without requiring an active `ssh-agent`.
- When added to the remote `authorized_keys`, a dedicated key is prefixed with the OpenSSH **`restrict`** option (`restrict ssh-ed25519 <blob> servicedeck@<host>`), disabling port forwarding, agent forwarding, X11, and PTY allocation.
- If the device specifies a user-chosen `ssh_key_path`, `load_user_key()` reads the `.pub` file first (or extracts it from the private key). If the user's private key is passphrase-protected and lacks a `.pub` sibling, `load_user_key()` raises `RemoteKeySetupError` prompting the user to generate the `.pub` file with `ssh-keygen -y`. (Note: unattended `SSHTransport.connect()` does not prompt for key passphrases, so passphrase-protected user keys require `ssh-agent` at connect time.)

### How Remote SSH Password Authentication Works (`setup_key`)
Implemented in `src/servicedeck/backend/remote/key_setup.py` (exposed via `POST /api/remote/devices/{device_id}/setup-key` and `servicedeck remote setup-key`):

```mermaid
sequenceDiagram
    participant User as User (GUI / CLI)
    participant API as Backend API / RemoteManager
    participant KS as key_setup.setup_key
    participant SSHD as Remote sshd

    User->>API: connect / operation
    API->>SSHD: SSHTransport.connect() (public-key only)
    SSHD-->>API: PermissionDenied
    API-->>User: 401 SSHAuthenticationError

    User->>API: POST /setup-key {password: SecretStr}
    API->>KS: setup_key(device, password)
    KS->>SSHD: known_hosts.check() (must be "trusted")
    KS->>SSHD: asyncssh.connect(preferred_auth="keyboard-interactive,password", client_keys=None, agent_path=None)
    Note over KS,SSHD: Authenticates via SSH password or PAM keyboard-interactive
    Note over KS: del password immediately after connect
    KS->>SSHD: conn.run("exec sh -c '<install script>'", input=blob + authorized_keys_line)
    SSHD-->>KS: exit 0 ("added" or "present")
    KS->>SSHD: close password connection

    KS->>SSHD: asyncssh.connect(preferred_auth="publickey", client_keys=[private_path], password=None, agent_path=None)
    SSHD-->>KS: publickey accepted (proves key works standalone)
    KS-->>API: KeySetupResult(device with ssh_key_path)
    API->>API: saves ssh_key_path to remote-devices.json
```

Step-by-step details:
1. **Trigger:** When `SSHTransport.connect()` encounters `asyncssh.PermissionDenied`, it raises `SSHAuthenticationError` (HTTP `401`).
2. **Client credential collection:**
   - **GUI** (`src/servicedeck/gui/views/dialogs/remote_onboarding.py`): `handle_onboarding_error()` prompts the user via `ask_password()` (`QInputDialog` in `Password` echo mode) and retries up to `MAX_PASSWORD_ATTEMPTS = 3` within `MAX_ONBOARDING_STEPS = 6` total onboarding rounds.
   - **CLI** (`src/servicedeck/cli.py`): `_remote_setup_key()` prompts via `getpass.getpass()` for up to 3 attempts, deleting the local `password` variable on retry.
   - **API schema** (`src/servicedeck/backend/schemas/remote.py`): `SetupKeyRequest` wraps `password` in Pydantic `SecretStr` so it is masked in repr/dumps, and the route (`routes/devices.py`) extracts it via `payload.password.get_secret_value()`.
3. **Host-key precondition:** `setup_key()` first runs `known_hosts.check(hostname, port)` and refuses with `RemoteHostKeyUnknownError` or `RemoteHostKeyChangedError` unless the host key is already `"trusted"`.
4. **Forced password / keyboard-interactive SSH login:** Calls `asyncssh.connect()` with a `20.0`s timeout (`_DEFAULT_TIMEOUT`) and explicit auth isolation:
   - `password=password`
   - `preferred_auth="keyboard-interactive,password"` (supports both standard SSH `password` auth and PAM-backed `keyboard-interactive` challenges)
   - `client_keys=None`, `agent_path=None`, `agent_forwarding=False` (prevents local keys or `ssh-agent` from masking password auth)
   - `known_hosts=known_hosts.paths()`
   Immediately after `_connect()` returns, `del password` drops the plaintext string from the stack frame; it is never logged or included in exception `details`.
5. **Key installation over stdin:** Executes a single-line POSIX `sh` script (`INSTALL_COMMAND = "exec sh -c '<_INSTALL_SCRIPT>'"`) and sends `f"{key.blob}\n{key.authorized_keys_line()}\n"` via `stdin` (the key never appears on the remote command line). The script sets `umask 077`, creates `~/.ssh` (`700`) and `~/.ssh/authorized_keys` (`600`), ensures a trailing newline if non-empty, checks `grep -qF -- "$blob" "$f"` to avoid duplicates, appends the line if missing, and runs `restorecon -F` if SELinux is present.
6. **Public-key verification & persistence:** Closes the password session, opens a second SSH connection with `preferred_auth="publickey"`, `client_keys=[str(key.private_path)]`, `password=None`, `agent_path=None` to verify key-only login works (raising `RemoteKeySetupError` if `sshd` rejects it), and `RemoteManager.setup_key()` saves `ssh_key_path` into `remote-devices.json`.

---

## 5. Establishing the SSH Connection (`SSHTransport`)

`RemoteConnectionManager` (`src/servicedeck/backend/remote/connection.py`) maintains a map `_transports: dict[str, SSHTransport]` (at most one active transport per `device_id`) sharing a single `KnownHostsStore`.

When `RemoteConnectionManager.connect(device, timeout=15.0)` is called:
1. **Reuse check:** If an existing `SSHTransport` is present, `existing.is_connected` is `True`, and `existing.hello` is populated, it immediately returns the cached `HelloMessage`. Any stale transport is disconnected first.
2. **SSH TCP/Handshake (`SSHTransport.connect`):** Calls `asyncio.wait_for(asyncssh.connect(**connect_kwargs), timeout=timeout)` where:
   - `host`: `device.hostname`
   - `port`: `device.port`
   - `username`: `device.username`
   - `agent_forwarding`: `False`
   - `known_hosts`: `self._known_hosts.paths()`
   - `client_keys`: `[device.ssh_key_path]` (only included if `device.ssh_key_path` is set; otherwise `asyncssh` tries default keys / `ssh-agent`)
3. **Domain exception mapping:**
   - `asyncssh.HostKeyNotVerifiable` → `RemoteHostKeyUnknownError` or `RemoteHostKeyChangedError`
   - `asyncssh.PermissionDenied` → `SSHAuthenticationError`
   - `TimeoutError` → `RemoteConnectionError`
   - `asyncssh.Error` / `OSError` → `RemoteConnectionError`

---

## 6. Launching the Remote Agent & In-Memory Bootstrap

Once the SSH connection (`self._conn`) is open, `SSHTransport.connect()` resolves how to launch the remote agent via `_resolve_launch()`.

### Launch Modes (`agent_mode`)
- **`"auto"`:** Probes whether `servicedeck-remote` exists on the remote `$PATH` by running `command -v servicedeck-remote` via `self._conn.run(..., check=False)` with a `10.0`s timeout. If exit status is `0`, selects `"installed"`; otherwise falls back to `"bundled"`.
- **`"installed"`:** Runs the command directly (`exec servicedeck-remote` / `self._remote_command`) with no stdin payload.
- **`"bundled"` (default):** Builds and streams the two-stage in-memory bundle (`src/servicedeck/backend/remote/bundle.py`).

### Two-Stage In-Memory Bundle (`bundle.py`)
Modeled after Cockpit's *beiboot*/*beipack* bootstrap, this allows ServiceDeck to run on any remote host that has `python3 >= 3.10` (`MIN_REMOTE_PYTHON`), with nothing installed on disk and guaranteed protocol version parity with the local backend:

1. **Stage 2 Construction (`build_payload`, cached with `@lru_cache(maxsize=4)`):**
   - `collect_agent_sources()` reads `.py` source files directly from the local installation for:
     - `AGENT_SERVICEDECK_PATHS`: `__init__.py`, `remote/`, `remote_agent/`, `backend/__init__.py`, `backend/exceptions.py`, `backend/models/`, `backend/core/__init__.py`, `backend/core/service_manager.py`, `backend/infrastructure/__init__.py`, `backend/infrastructure/dbus/`.
     - `dbus_fast` (excluding `glib/` and `__pycache__/`).
   - **Strict dependency boundary:** Bundled modules may only import the Python standard library and `dbus_fast`—never `pydantic`, `FastAPI`, `PySide6`, `asyncssh`, or `httpx` (which is why `DbusConnectionManager` accepts the stdlib-only `DbusSettingsLike` protocol in `backend/infrastructure/dbus/config.py`).
   - `build_stage2()` generates a Python script containing:
     - `SOURCES = {...}` (a dict mapping `"pkg/mod.py"` to source text),
     - `ARGV = [...]`,
     - `_BundleImporter` (`importlib.abc.MetaPathFinder` + `Loader`), inserted at `sys.meta_path[0]` to load modules from `SOURCES` in memory and register them in `linecache.cache` under `<servicedeck-agent>/<relpath>` for readable tracebacks,
     - Entrypoint: `from servicedeck.remote_agent.main import main; sys.exit(main(ARGV))`.
   - The UTF-8 script is compressed with `zlib.compress(stage2, level=9)` into an `AgentPayload(data, sha256, module_count, raw_size)`.

2. **Stage 1 Command (`stage1_command`):**
   - `stage1_source()` produces a small Python loader (free of f-strings/modern syntax so even ancient Python 3 interpreters can print a clean version error) that:
     - Checks `sys.version_info >= effective_min_remote_python()` (the max of `(3, 10)` and `dbus-fast`'s `Requires-Python` floor); if older, exits with `"servicedeck: remote python3 >= X.Y required, found ..."`.
     - Reads `n = int(sys.argv[1])` bytes from file descriptor `0` (`os.read(0, n - len(buf))`) in a loop until all `n` bytes arrive.
     - Decompresses with `zlib.decompress` and `exec`s Stage 2 in `{"__name__": "__main__"}`.
   - `stage1_command()` base64-encodes Stage 1 and returns a shell-safe command usable across `sh`, `bash`, `zsh`, `fish`, and `csh`:
     ```sh
     exec python3 -c 'import base64;exec(base64.b64decode("<base64>"))' <payload_len>
     ```
     Using `exec` replaces the remote login shell directly with Python so signals and `PR_SET_PDEATHSIG` reach the agent.

### Spawning & Handshake
1. `SSHTransport.connect()` spawns the remote process:
   ```python
   self._process = await self._conn.create_process(
       command,
       stdin=asyncssh.PIPE,
       stdout=asyncssh.PIPE,
       stderr=asyncssh.PIPE,
       encoding=None,
   )
   ```
2. Starts `_stderr_task` (`drain_stderr` in `channel.py`), which continuously reads `self._process.stderr` line by line so the SSH flow-control window never fills and stalls the agent. The last 20 lines (`_STDERR_TAIL_LINES = 20`) are buffered in `_stderr_tail` for diagnostics, and lines are logged locally under logger `servicedeck.remote.agent` (`WARNING` for `[ERROR]`, `[CRITICAL]`, or `Traceback`; `DEBUG` otherwise).
3. In `bundled` mode, writes `payload.data` to `self._process.stdin` and calls `await self._process.stdin.drain()`.
4. Awaits the first framed message from `self._process.stdout` via `read_message(...)` with `timeout` (`15.0`s default).
   - The first message **must** be a `HelloMessage`.
   - If the agent exits before sending `hello`, `_bootstrap_failure()` waits up to 2s for `exit_status` and 1s for stderr tail, producing specific `RemoteAgentBootstrapError` messages (e.g., Python too old, exit `127` `python3` or `servicedeck-remote` missing, or the last stderr line).

---

## 7. Remote Agent Startup & D-Bus Bridging

Inside the remote process, execution begins at `servicedeck.remote_agent.main.main()` (`src/servicedeck/remote_agent/main.py`):

1. **Parent-death signal (`_setup_pdeathsig`):** On Linux, calls `libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)` via `ctypes` so the kernel sends `SIGTERM` to the agent if its parent `sshd` session process exits, preventing orphaned agents.
2. **Signal handlers & logging:** Configures `logging` to write to `sys.stderr` (keeping `sys.stdout` exclusively for binary/JSON protocol frames) and attaches asyncio signal handlers for `SIGTERM` and `SIGINT`.
3. **Async stdio pipes:** Wraps `sys.stdin.buffer` in an `asyncio.StreamReader` (`loop.connect_read_pipe`) and `sys.stdout.buffer` in an `asyncio.StreamWriter` (`loop.connect_write_pipe`).
4. **D-Bus connections (`DbusConnectionManager`):**
   - Reads `DbusSettings.from_env()` (`SERVICEDECK_DBUS_ADDRESS`, `SERVICEDECK_ALLOW_INTERACTIVE_AUTHORIZATION`).
   - If `os.getuid() == 0` (the elevated root agent), connects only to `"system"` D-Bus; otherwise connects to both `"system"` and `"user"` D-Bus.
   - For `"user"` scope, it tries `MessageBus(bus_type=BusType.SESSION).connect()`; if that fails (common in non-graphical SSH sessions where `DBUS_SESSION_BUS_ADDRESS` is unset), it falls back to `unix:path=/run/user/{os.getuid()}/bus` if that socket exists.
5. **Protocol server loop:** Instantiates `RequestDispatcher(service_manager)` and `ProtocolServer(dispatcher, reader, writer)`, sends the initial `HelloMessage`, and enters the message loop.

---

## 8. Wire Protocol & Framing

The shared protocol layer lives in `src/servicedeck/remote/protocol.py` and `src/servicedeck/remote/models.py` (`PROTOCOL_VERSION = 1`).

### Channel Stream Separation
- **`stdout` (agent → backend):** Strictly length-prefixed protocol frames. Any stray text printed to stdout (e.g., by a noisy shell profile) causes `RemoteProtocolError`.
- **`stdin` (backend → agent):** Stage 2 zlib payload (if `bundled`) and/or sudo password (if `PrivilegedAgent`), followed strictly by length-prefixed protocol frames.
- **`stderr` (agent → backend):** Human-readable logs drained by `drain_stderr`, plus `sudo` prompt/readiness markers during elevation.

### Frame Format
Every message is encoded by `ProtocolEncoder` as:
```text
<byte_length_in_ascii>\n<compact_utf8_json>\n
```
- `<byte_length_in_ascii>`: Decimal byte length of `<compact_utf8_json>` (encoded with `json.dumps(..., separators=(",", ":"))`).
- `<compact_utf8_json>`: UTF-8 JSON object containing `"type"` and message-specific fields (for `ResponseMessage`, `"error"` is omitted when `None`).
- Trailing `\n`: Mandatory frame delimiter checked by `read_message()` and `ProtocolDecoder`.

### Message Types (`models.py`)

| `type` | Direction | Fields | Purpose |
|---|---|---|---|
| `hello` | Agent → Backend | `version`, `host`, `user`, `uid`, `servicedeck_version` | Startup handshake identifying the remote host, effective user/UID, and version. |
| `request` | Backend → Agent | `id`, `method`, `params` | RPC request with monotonically increasing integer `id`. |
| `response` | Agent → Backend | `id`, `success`, `result`, `error` | Reply matching `request.id`; on failure `error` is `ErrorDetail(code, message, details)`. |
| `event` | Agent → Backend | `stream`, `event`, `data` | Item emitted by an open `stream.*` subscription (`stream` equals opening `request.id`). |
| `cancel` | Backend → Agent | `stream` | Requests cancellation of an active `stream.*` subscription. |
| `goodbye` | Either | `reason` | Graceful termination signal (`"disconnect"`, `"drop-privileges"`, or `"shutdown"`). |
| `auth_challenge` / `auth_response` | Reserved | `id`, `challenge`/`prompt`/`echo` or `response` | Defined in `models.py` and `protocol.py` for future challenge-response auth; currently unused. |

### Supported Protocol Methods (`RequestDispatcher`)

- **One-shot RPCs:** `service.list`, `service.get`, `service.start`, `service.stop`, `service.restart`, `service.reload`, `service.enable`, `service.disable`, `service.mask`, `service.unmask`, `daemon.reload`, `service.unit_file`, `service.unit_info`, `service.override.write`, `service.override.revert`, `service.resources`, `service.logs`, `service.create`, `health.check`.
- **Streaming RPCs (`STREAM_METHODS`):**
  - `stream.services` (optional `scope`) — emits `ready`, `service`, `removed`, `resync`, and `end`.
  - `stream.logs` (`name`, `lines`, optional `scope`) — emits `ready`, `log` (`{"line": ...}`), and `end`.

---

## 9. Channel Multiplexing (`AgentChannel` & `ProtocolServer`)

After the `HelloMessage` handshake completes, `SSHTransport` lazily wraps the running `asyncssh.SSHClientProcess` in an `AgentChannel` (`src/servicedeck/backend/remote/channel.py`) on the first request or stream. A single `AgentChannel` multiplexes any number of concurrent RPCs and long-lived streams over the process's single `stdin`/`stdout` pair.

```mermaid
sequenceDiagram
    participant Caller as RemoteManager
    participant AC as AgentChannel (local)
    participant PS as ProtocolServer (remote)
    participant SM as ServiceManager / D-Bus

    Caller->>AC: open_stream(req id=1, "stream.services")
    Note over AC: Registers RemoteStream in _streams[1]<br/>and Future in _pending[1]
    AC->>PS: RequestMessage(id=1, "stream.services")
    PS->>SM: open_stream() + await anext() ("ready")
    PS-->>AC: ResponseMessage(id=1, success=true, {"stream": 1})
    Note over PS: Spawns background _pump_stream(1) task
    AC-->>Caller: returns (response, RemoteStream)

    par Concurrent RPC while stream is active
        Caller->>AC: request(req id=2, "service.restart")
        AC->>PS: RequestMessage(id=2, "service.restart")
        PS->>SM: restart_service()
        PS-->>AC: ResponseMessage(id=2, success=true)
        AC-->>Caller: resolves Future[2]
    and Streaming events
        SM-->>PS: systemd unit changed
        PS-->>AC: EventMessage(stream=1, event="service", data=...)
        Note over AC: _read_loop routes to _streams[1]._queue
        AC-->>Caller: async for yields ("service", data)
    end

    Caller->>AC: stream.aclose()
    AC->>PS: CancelMessage(stream=1)
    Note over PS: Cancels _pump_stream(1) task
    PS-->>AC: EventMessage(stream=1, event="end", data=None)
    AC-->>Caller: stream ends
```

### Local Side (`AgentChannel`)
- **Single reader task (`_read_loop`):** Continuously awaits `read_message(self.process.stdout)`.
  - `ResponseMessage`: Pops `self._pending[message.id]` and sets the result on its `asyncio.Future`.
  - `EventMessage`: Looks up `self._streams[message.stream]`. If `message.event == "end"`, pushes `_StreamEnd(data=message.data)` into the stream's `asyncio.Queue`; otherwise pushes `(message.event, message.data)`.
  - `None` (EOF) or `GoodbyeMessage`: Breaks the loop and calls `_fail_all()`, failing all pending futures and open streams with `RemoteConnectionError`.
- **Serialized writes (`_write_lock`):** All writes to `process.stdin` acquire an `asyncio.Lock` so concurrent requests and `CancelMessage` frames never interleave bytes.
- **Stream registration ordering:** `open_stream()` inserts the `RemoteStream` into `self._streams[request.id]` *before* writing the `RequestMessage` so early `EventMessage`s arriving right after the `ResponseMessage` are never dropped. If the response has `success=False`, the stream entry is immediately removed.

### Remote Side (`ProtocolServer`)
- Reads frames sequentially in `run()`.
- Ordinary `RequestMessage`s are dispatched via `await self._dispatcher.dispatch(message)` and answered immediately under `self._write_lock`.
- `stream.*` requests call `dispatcher.open_stream(...)`, await the first `"ready"` item (so setup errors become a failed `ResponseMessage`), send `success_response(request.id, {"stream": stream_id})`, and spawn an independent background task `_pump_stream(stream_id, stream)` that sends `EventMessage`s under `self._write_lock`.
- When a stream finishes or errors, `_pump_stream` closes the async iterator and emits `EventMessage(stream=stream_id, event="end", data=None | {"error": ...})`.
- On `CancelMessage`, `_cancel_stream()` cancels the background task and emits `EventMessage(..., event="end", data=None)`.

### Bridging Remote Streams to FastAPI SSE
When a client calls `/api/remote/{device_id}/events` or `/api/remote/{device_id}/services/{name}/logs/follow`, `RemoteManager.watch_services()` / `follow_service_logs()` opens the agent stream and yields items to `src/servicedeck/backend/api/sse.py`. `sse.py` primes the iterator (awaiting the first `"ready"` item before returning HTTP `200`, so failures still map to HTTP `4xx`/`5xx` JSON error responses) and emits `text/event-stream` events with `: keepalive` comments every `15.0`s (`KEEPALIVE_SECONDS`).

---

## 10. Request Execution, Error Mapping & Auto-Reconnect

`RemoteManager` (`src/servicedeck/backend/core/remote_manager.py`) coordinates all high-level remote service operations:

1. **Request ID allocation:** `_get_next_id()` assigns monotonically increasing integer IDs (`_next_request_id`) per `RemoteManager` instance.
2. **Auto-connect on demand:** If `get_transport(device_id)` returns `None`, `_execute()` (and `_ensure_transport()` for streams) automatically looks up the `RemoteDevice` and calls `RemoteConnectionManager.connect(device)`.
3. **Single-retry auto-reconnect on broken transport:** If `transport.send_request()` fails with `RemoteConnectionError` (for example, the SSH connection dropped mid-session), `SSHTransport` tears down the broken session, and `RemoteManager._execute()` disconnects the stale entry, reconnects once to the device, and retries the request once.
4. **Timeout handling:** Default request timeout is `30.0`s (`AgentChannel.request` shields the future under `asyncio.wait_for`, raising `RemoteTimeoutError` → HTTP `504 Gateway Timeout`). On any failure inside `SSHTransport.send_request()` or `open_stream()`, `SSHTransport` calls `await self.disconnect()`.
5. **Error translation (`backend/remote/errors.py`):**
   - `RequestDispatcher.error_response_for()` maps remote `ServiceDeckError` subclasses into wire error codes (`SERVICE_NOT_FOUND`, `INVALID_SERVICE_NAME`, `SERVICE_OPERATION_FAILED`, `AUTHENTICATION_REQUIRED`, `AUTHORIZATION_DENIED`, `PERMISSION_DENIED`, `SYSTEMD_CONNECTION_ERROR`, `SERVICEDECK_ERROR`, `INVALID_PARAMS`, `INTERNAL_ERROR`).
   - `exception_from_response()` reconstructs the matching local `ServiceDeckError` subclass so FastAPI's global exception handlers (`backend/app/application.py`) return the exact same HTTP status codes and payloads as local operations.

---

## 11. Administrator Elevation (`sudo` Root Agent)

Because remote SSH sessions typically lack a desktop Polkit authentication agent—and systemd's `manage-units` policy requires `auth_admin` without caching—ServiceDeck implements a Cockpit-style "superuser" elevation model using a **second** agent process running as root (`uid 0`) over the same SSH connection (`src/servicedeck/backend/remote/privileged.py`).

```mermaid
sequenceDiagram
    participant Client
    participant RM as RemoteManager
    participant NA as Normal Agent (user)
    participant PA as PrivilegedAgent
    participant RA as Root Agent (sudo)

    Client->>RM: restart nginx (scope="system")
    RM->>NA: RequestMessage(service.restart, scope="system")
    NA-->>RM: ResponseMessage(error="AUTHORIZATION_DENIED" / "AUTHENTICATION_REQUIRED")
    RM-->>Client: 403 RemoteElevationRequiredError

    Client->>RM: elevate(device_id, password_or_None)
    RM->>PA: PrivilegedAgent.start(password) on existing SSH connection
    PA->>RA: exec sudo -k -S -p "servicedeck-sudo-password:" -- sh -c "echo servicedeck-sudo-ready >&2; <agent>"
    alt password supplied
        RA-->>PA: stderr contains "servicedeck-sudo-password:"
        PA->>RA: writes "<password>\n" to stdin once
    end
    RA-->>PA: stderr contains "servicedeck-sudo-ready"
    PA->>RA: writes Stage 2 zlib payload to stdin (if bundled mode)
    RA-->>PA: HelloMessage (must have uid == 0)
    Note over PA: Wraps process in second AgentChannel ("<id>:root")

    Client->>RM: retry restart nginx (scope="system")
    RM->>RA: RequestMessage(service.restart, scope="system")
    RA-->>RM: ResponseMessage(success=True)
    RM-->>Client: 200 OK
```

### Detailed Elevation & `sudo` Password Mechanics
1. **Triggering elevation:** When a non-elevated `scope="system"` call fails with any code in `ELEVATION_CODES = {"AUTHENTICATION_REQUIRED", "AUTHORIZATION_DENIED", "PERMISSION_DENIED"}`, `RemoteManager._unwrap()` raises `RemoteElevationRequiredError` (HTTP `403`).
2. **Passwordless-first client flow (GUI & CLI):**
   - Both the GUI (`handle_elevation_error` in `remote_onboarding.py`) and CLI (`_sudo_with_password` in `cli_services.py`) **first** call `POST /api/remote/devices/{device_id}/elevate` with `password=None` (omitted in `ElevateRequest`).
   - If the remote user has `NOPASSWD` in `sudoers`, elevation succeeds with no password prompt.
   - If `sudo -n` fails with `"password is required"`, the backend returns `RemoteSudoAuthError` (HTTP `401`) with `details["password_required"] = True`. Only then do the GUI (`ask_sudo_password`) and CLI (`getpass.getpass`) prompt the user for the remote `sudo` password (allowing up to 3 attempts).
   - `ElevateRequest` wraps the password in `SecretStr`, and `routes/devices.py` deletes the local variable (`del password`) right after calling `remote_manager.elevate()`.
3. **Starting `PrivilegedAgent`:** `SSHTransport.elevate(password, timeout=30.0)` reuses the existing `asyncssh.SSHClientConnection` (`self._conn`) to spawn a second exec process (`self._conn.create_process(...)`) wrapped with `sudo_command()`:
   - **With password:** `exec sudo -k -S -p servicedeck-sudo-password: -- sh -c 'echo servicedeck-sudo-ready >&2; <agent>'`
     - `-k` invalidates any cached `sudo` timestamp so credentials are explicitly checked.
     - `-S` tells `sudo` to read the password from `stdin`.
     - `-p servicedeck-sudo-password:` forces an exact, unambiguous prompt marker (`SUDO_PROMPT`) on `stderr` without a trailing newline.
   - **Without password (`password=None`):** `exec sudo -n -- sh -c 'echo servicedeck-sudo-ready >&2; <agent>'`
4. **`sudo` password handshake (`_SudoAgent._authenticate`):**
   - Reads raw `stderr` chunks (`4096` bytes at a time) under the overall `timeout` deadline until `SUDO_READY` (`b"servicedeck-sudo-ready"`) appears or `sudo` exits.
   - If `SUDO_PROMPT` (`b"servicedeck-sudo-password:"`) appears:
     - If `password is None` or a password was already sent (`answered=True`, meaning `sudo` rejected the password and re-prompted), it immediately raises `RemoteSudoAuthError` (HTTP `401`) rather than retrying blindly.
     - Otherwise, it writes `f"{password}\n".encode()` to `stdin`, drains it, and sets `answered = True`. Because `sudo -S` reads the password **byte by byte** up to the `\n`, nothing after the newline is consumed—so the same `stdin` pipe cleanly carries the Stage 2 bundle payload next.
   - `del password` clears the credential immediately after `_authenticate` returns; the password is never logged or included in error details.
   - If `sudo` exits before `SUDO_READY`, `_sudo_failure()` strips `SUDO_PROMPT` and inspects `stderr` + `exit_status`:
     - `"password is required"` → `RemoteSudoAuthError` (`password_required=True`)
     - `"incorrect password"` or `"try again"` → `RemoteSudoAuthError` (`password_required=not password_supplied`)
     - `"not in the sudoers"`, `"may not run sudo"`, `"is not allowed to execute"`, `"a terminal is required"`, `"must have a tty"`, or exit `127` / `"sudo: not found"` → `RemoteSudoUnavailableError` (HTTP `403`).
5. **Root verification & Channel attachment:** Once `SUDO_READY` is seen, `drain_stderr` starts, the bundled payload (if `launch_mode == "bundled"`) is written to `stdin`, and the agent's `HelloMessage` is read. `_SudoAgent` strictly enforces `hello.uid == 0`; otherwise it closes the process and raises `RemoteSudoUnavailableError`. It then creates a second `AgentChannel` dedicated to the root agent.
6. **Routing & Security Guarantees:**
   - While elevated, `RemoteManager._execute()` routes all `scope="system"` requests to `transport.send_privileged_request()`, and `follow_service_logs(..., scope="system")` uses `transport.open_privileged_stream()`. User-scope calls (`scope="user"`) and `watch_services()` continue using the normal agent.
   - **Fail-closed on drop:** If the root agent exits mid-session, `RemoteManager._execute()` catches `RemoteConnectionError` and raises `RemoteElevationRequiredError` rather than silently falling back to the unprivileged agent.
   - **Audit logging:** `log_remote_elevation` (`src/servicedeck/backend/core/security_logger.py`) logs `EVENT=remote_elevation` with outcomes `granted`, `denied`, or `dropped` (never logging passwords).
   - **Dropping privileges:** `POST /api/remote/devices/{device_id}/drop-privileges` sends `GoodbyeMessage(reason="drop-privileges")` and stops the root agent while leaving the normal SSH connection intact.

---

## 12. Teardown & Process Lifetime

Clean shutdown occurs on both sides so neither local tasks nor remote processes leak:

- **Backend-initiated disconnect (`SSHTransport.disconnect`):**
  1. Drops privileges (`await self.drop_privileges()`, which sends `GoodbyeMessage(reason="drop-privileges")` to the root agent if active).
  2. Sends `GoodbyeMessage(reason="disconnect")` to the normal agent, closes `process.stdin`, and waits up to `3.0`s for exit (calling `process.terminate()` on timeout/error).
  3. Closes the `asyncssh.SSHClientConnection` (`self._conn.close()` + `await self._conn.wait_closed()`).
  4. Cancels `_stderr_task` and closes `AgentChannel` (which cancels `_read_loop` and fails any remaining futures/streams).
- **Backend shutdown:** FastAPI's `lifespan` context manager (`src/servicedeck/backend/app/application.py`) calls `await remote_manager.disconnect_all()` on shutdown.
- **Agent-side shutdown (`ProtocolServer.shutdown` & `main.py`):**
  1. Cancels all active `_pump_stream` tasks (`_cancel_all_streams()`).
  2. Sends `GoodbyeMessage(reason="shutdown")` and closes `stdout`.
  3. Disconnects `DbusConnectionManager`.
  4. If the SSH connection drops abruptly without a `GoodbyeMessage`, the agent receives either `stdin` EOF or `SIGTERM` (via `PR_SET_PDEATHSIG`) and exits cleanly.
