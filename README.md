# ServiceDeck

ServiceDeck is a modern Linux system service management and monitoring platform. It provides a FastAPI REST backend communicating directly with `systemd` via D-Bus, paired with a PySide6 desktop GUI and a unified CLI.

---

## Key Features

- **Direct D-Bus Integration**: Asynchronous communication with `org.freedesktop.systemd1` using `dbus-fast` (no shell or `systemctl` subprocesses).
- **Polkit Aware**: Supports interactive desktop authorization prompts for privileged operations and maps access errors cleanly.
- **FastAPI Backend**: Type-safe REST API with automatic OpenAPI documentation.
- **PySide6 Desktop Client**: Responsive GUI for inspecting, starting, stopping, restarting, enabling, and disabling user and system services.
- **Live Updates**: The service list follows systemd's D-Bus change signals (locally and on remote hosts), updating rows in place and highlighting state changes such as a crash.
- **Followed Logs**: `journalctl -f` style log view with pause, auto-scroll and filtering.
- **Unified CLI**: Single entry point to launch the backend or GUI, and to list, inspect, control and tail services from scripts and terminals.

---

## Installation

### Ubuntu and Debian (recommended)

Download `servicedeck_<version>_amd64.deb` from the
[latest release](https://github.com/rjnmav/ServiceDeck/releases/latest) and open it, or:

```bash
sudo apt install ./servicedeck_*_amd64.deb
```

That installs everything, including its own Python runtime: the ServiceDeck menu entry,
the `servicedeck` command and a per-user background service. Updates then arrive with the
normal system updates. Supported: Ubuntu 22.04+ and Debian 12+ (64-bit PC). See
[docs/INSTALL.md](docs/INSTALL.md) for details, the terminal-only setup, and uninstalling.

### From source (development)

Requires Linux with systemd and D-Bus, and Python 3.12+:

```bash
git clone https://github.com/rjnmav/ServiceDeck.git
cd ServiceDeck
pip install -e ".[dev]"
```

---

## Usage

### 1. Unified CLI

Launch any component using the `servicedeck` command:

```bash
# Start backend server
servicedeck backend

# Start desktop GUI client
servicedeck gui
```

Manage services straight from the terminal (the backend must be running; installed from
the package, it starts on its own). `--host <device>`
targets a configured remote machine, `--scope system` (or `--system`) the system services,
and `--json` gives machine-readable output:

```bash
servicedeck list                       # all user services
servicedeck list --system --failed     # failed system services
servicedeck list 'pipewire*' --json    # glob filter, JSON output
servicedeck status nginx --host srv1 --system
servicedeck restart nginx php-fpm --host srv1 --system
servicedeck enable --system nginx
servicedeck logs nginx -n 50 --system  # last 50 journal lines
servicedeck logs nginx -f --system     # follow, like journalctl -f (Ctrl-C to stop)
```

`status` exits with 0 when the service is active, 3 when it is not, and 4 when it does not
exist (as `systemctl status` does). If a remote system-service command needs administrator
access, the CLI tries passwordless sudo and otherwise asks for the sudo password once.

### 2. Standalone Entry Points

You can also run the components independently:

**Backend Server:**

The backend runs once per user and listens on a private Unix socket,
`$XDG_RUNTIME_DIR/servicedeck/api.sock` (only that user can connect). Installed from the
package, systemd starts it on demand (`servicedeck.socket`), and the GUI starts it itself
when needed. To run it by hand:

```bash
servicedeck-backend                      # on the per-user socket
servicedeck-backend --port 8000          # development: TCP on 127.0.0.1 (no per-user access control)
```
With `--port`, interactive API documentation is at
[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) (Swagger UI) and `/redoc`.

**Desktop GUI:**
```bash
servicedeck-gui                                  # finds or starts the backend
servicedeck-gui --url http://127.0.0.1:8000      # a specific backend
```
`SERVICEDECK_BACKEND_URL` (`unix:///path/api.sock` or `http://host:port`) sets the backend
for the GUI and the CLI.

**Remote Management:**
```bash
# Add a remote machine configuration
servicedeck remote add srv1 192.168.1.50 --username alice

# List configured remote machines
servicedeck remote list

# See complete remote guide:
# docs/remote_connection_guide.md
```

---

## Development & Testing

Run the test suite:
```bash
pytest -v
```

Check code formatting and linting:
```bash
ruff check src tests packaging
ruff format --check src tests packaging
```

Build the `.deb` and test-install it on every supported release (needs Docker):
```bash
packaging/build-deb.sh --test
```
Releasing is described in [docs/RELEASING.md](docs/RELEASING.md).

---
