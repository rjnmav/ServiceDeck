# Configuration reference

ServiceDeck is configured with environment variables. There is no system-wide configuration
file. User data (remote hosts, GUI preferences) is kept in `~/.config/servicedeck/`; see
[Files and paths](files-and-paths.md).

## Backend settings

The backend reads its settings with pydantic-settings, from environment variables with the
prefix `SERVICEDECK_` (case-insensitive) and from a `.env` file in the working directory.
Command-line options take precedence for the listening address and log level.

| Variable | Default | Description |
|---|---|---|
| `SERVICEDECK_HOST` | `127.0.0.1` | TCP address, used only in TCP mode (`--host`/`--port`). A non-loopback value logs a security warning. |
| `SERVICEDECK_PORT` | `8000` | TCP port, used only in TCP mode |
| `SERVICEDECK_LOG_LEVEL` | `INFO` | Log level |
| `SERVICEDECK_DEBUG` | `false` | Debug mode |
| `SERVICEDECK_ALLOW_INTERACTIVE_AUTHORIZATION` | `true` | Let Polkit prompt for authorization (sets D-Bus `ALLOW_INTERACTIVE_AUTHORIZATION`). With `false`, unauthorized system actions fail at once. |
| `SERVICEDECK_LOCAL_ADMIN_IDLE_TIMEOUT` | `900` | Seconds without a privileged write before the local administrator session ends; `0` never ends it |
| `SERVICEDECK_DBUS_ADDRESS` | unset | Override the D-Bus address (advanced, mostly for tests) |
| `SERVICEDECK_SYSTEMD_BUS_NAME` | `org.freedesktop.systemd1` | systemd's bus name |
| `SERVICEDECK_SYSTEMD_OBJECT_PATH` | `/org/freedesktop/systemd1` | systemd's object path |
| `SERVICEDECK_APP_NAME` | `ServiceDeck Backend` | Name shown by `/` and in logs |

To set them for the packaged backend, use a drop-in for the user unit:

```bash
systemctl --user edit servicedeck.service
#   [Service]
#   Environment=SERVICEDECK_LOCAL_ADMIN_IDLE_TIMEOUT=300
systemctl --user restart servicedeck.service
```

## Client settings

Used by the desktop app, the CLI and `servicedeck-backend` to find the backend.

| Variable | Default | Description |
|---|---|---|
| `SERVICEDECK_BACKEND_URL` | the per-user socket | Backend URL: `unix:///path/api.sock` or `http://host:port`. Overridden by `--url`. When set, the app won't start a backend itself. |
| `SERVICEDECK_SOCKET` | `$XDG_RUNTIME_DIR/servicedeck/api.sock` | Per-user socket path |
| `XDG_RUNTIME_DIR` | `/run/user/<uid>` | Base of the socket path |
| `XDG_CONFIG_HOME` | `~/.config` | Base of the GUI preferences file |
| `VISUAL`, `EDITOR` | `nano`, then `vi` | Editor for `servicedeck edit` |
| `NO_COLOR` | unset | Disable colour in CLI output |
| `QT_QPA_PLATFORM` | automatic | Qt platform (`xcb`, `wayland`, `offscreen`) |

## Remote agent

The agent reads only `SERVICEDECK_DBUS_ADDRESS` and `SERVICEDECK_ALLOW_INTERACTIVE_AUTHORIZATION`
from its environment on the remote host. Booleans accept `1/true/yes/on` and `0/false/no/off`.

## Per-host settings

Remote hosts are configured with `servicedeck remote add` or the desktop app, not environment
variables. See [Remote hosts](../user-guide/remote-hosts.md#adding-a-host). Their fields
(`id`, `display_name`, `hostname`, `port`, `username`, `ssh_key_path`, `agent_mode`) are
stored in `~/.config/servicedeck/remote-devices.json`.

## GUI preferences

Set in the app's Preferences dialog and stored in `$XDG_CONFIG_HOME/servicedeck/preferences.json`:

| Key | Default | Description |
|---|---|---|
| `theme` | `dark` | `dark` or `light` |
| `log_refresh_interval` | `5` | Log polling interval in seconds (1–60), used when following isn't available |
| `resource_refresh_interval` | `2` | Inspector resource refresh in seconds (1–60) |
| `notify_on_failure` | `true` | Desktop notification when a watched service fails |
| `watched_services` | `[]` | `{"device_id", "scope", "name"}` entries; `device_id` `null` means this computer |
| `window_maximized`, `window_geometry`, `splitter_sizes` | | Window layout, saved on exit |

An invalid value falls back to its default without discarding the other keys.

## Timeouts and limits

These are fixed in the code:

| What | Value |
|---|---|
| SSH connect | 15 s |
| Remote request | 30 s |
| Host-key fetch for trust | 15 s |
| One-time password login for key setup | 20 s |
| SSE keepalive | every 15 s |
| `logs` lines | 1–5000 (follow: 0–2000 initial lines) |
| GUI log buffer | 5000 lines |
| Desktop app backend start wait | 15 s |
