<h1 align="center">ServiceDeck</h1>

<p align="center">
  <strong>Manage and monitor systemd services on this computer and on your Linux servers,<br>
  from a desktop app or the command line.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: GPL-3.0-or-later" src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue">
  <img alt="Platform: Linux with systemd" src="https://img.shields.io/badge/platform-Linux%20%7C%20systemd-informational">
</p>

<!-- Screenshot: add docs/screenshots/main-window.png and uncomment.
<p align="center"><img src="docs/screenshots/main-window.png" alt="ServiceDeck main window" width="900"></p>
-->

ServiceDeck lets you start, stop, enable and inspect services, follow their logs live, and
edit their unit files safely. It works the same way for your own user services, for system
services, and for services on remote machines reached over SSH. It talks to systemd directly
over D-Bus and asks for administrator rights only when an action needs them.

## Why ServiceDeck

- **One tool for every machine.** The desktop app and the `servicedeck` command manage this
  computer and any number of SSH-reachable Linux hosts, with the same views and commands.
- **Nothing to install on servers.** ServiceDeck streams a small agent over
  SSH and runs it from memory. A remote host needs only `sshd` and `python3`.
- **Native, not a shell wrapper.** Every operation is a typed systemd D-Bus call, never a
  `systemctl` subprocess or a remote shell command.
- **Safe by default.** The background service runs as you, listens only on a private
  per-user socket, and gets administrator rights through Polkit or sudo. Passwords are never
  stored or logged.

## Features

| Area | What you get |
|---|---|
| **Service control** | Start, stop, restart, reload, enable, disable, mask and unmask user and system services, timers, sockets and targets, with confirmation for disruptive actions |
| **Live monitoring** | The service list follows systemd change signals and updates in place; changed rows are highlighted and crashes are reported |
| **Health and resources** | CPU, memory, disk I/O, tasks, main PID, uptime, restart count, last exit status and result, plus timer schedules, socket listeners and trigger links |
| **Logs** | Recent journal lines, or a `journalctl -f` style follow view with pause, auto-scroll and filtering |
| **Failure notifications** | Watch services on any host and get a desktop notification when one fails |
| **Unit files** | View the unit with its drop-ins, edit overrides like `systemctl edit` (validated, rolled back automatically if systemd rejects them), revert to vendor, create new services |
| **Remote hosts** | SSH host-key verification on first use, one-time password login that installs a restricted SSH key, and sudo-based administrator access for system services |
| **Command line** | `list`, `status`, `logs -f`, the lifecycle verbs, `cat`, `edit`, `revert`, `create`, with `--host`, `--system` and `--json` for scripting |

## Installation

**Ubuntu 22.04+ and Debian 12+ (64-bit PC).** Download `servicedeck_<version>_amd64.deb`
from the [latest release](https://github.com/rjnmav/ServiceDeck/releases/latest) and open it,
or run:

```bash
sudo apt install ./servicedeck_*_amd64.deb
```

The package brings its own Python runtime and adds the signed ServiceDeck APT repository,
so updates arrive with your normal system updates.

**From source** (any systemd distribution, Python 3.12+):

```bash
git clone https://github.com/rjnmav/ServiceDeck.git
cd ServiceDeck
pip install -e .
```

See the [installation guide](docs/user-guide/installation.md) for the repository-only
setup, what gets installed, and uninstalling.

## Quick start

Open **ServiceDeck** from your applications menu, or run `servicedeck gui`.

From a terminal:

```bash
servicedeck list                          # your user services
servicedeck list --system --failed        # failed system services
servicedeck status nginx --system         # state, resources, health, recent logs
servicedeck restart nginx --system        # asks for authorization if needed
servicedeck logs nginx -f --system        # follow the journal (Ctrl-C to stop)
servicedeck edit nginx --system           # drop-in override, like systemctl edit
```

Manage a server over SSH:

```bash
servicedeck remote add web1 192.168.1.50 --username alice
servicedeck remote setup-key web1         # verify the host key, enter the password once
servicedeck list --host web1 --system
servicedeck restart nginx --host web1 --system
```

Continue with [Getting started](docs/user-guide/getting-started.md).

## How it works

```mermaid
flowchart LR
    GUI["Desktop app"] --> SOCK
    CLI["servicedeck CLI"] --> SOCK
    SOCK["Per-user Unix socket<br/>/run/user/UID/servicedeck/api.sock"] --> BE["Backend<br/>runs as you"]
    BE -->|"D-Bus"| SD["systemd<br/>user + system"]
    BE -->|"SSH"| AG["In-memory agent<br/>on the remote host"]
    AG -->|"D-Bus"| RSD["remote systemd"]
```

A small backend runs once per user, started on demand by systemd socket activation. The
desktop app and the CLI are clients of its REST API. For remote hosts, the backend opens an
SSH connection and runs the ServiceDeck agent there. The agent uses the same systemd code as
the local backend. Read the [architecture overview](docs/architecture/overview.md) for details.

## Documentation

| | |
|---|---|
| **[User guide](docs/user-guide/)** | [Installation](docs/user-guide/installation.md) · [Getting started](docs/user-guide/getting-started.md) · [Desktop app](docs/user-guide/desktop-app.md) · [Command line](docs/user-guide/command-line.md) · [Remote hosts](docs/user-guide/remote-hosts.md) · [Unit files](docs/user-guide/unit-files.md) · [Troubleshooting](docs/user-guide/troubleshooting.md) |
| **[Reference](docs/reference/)** | [CLI](docs/reference/cli.md) · [REST API](docs/reference/rest-api.md) · [Configuration](docs/reference/configuration.md) · [Files and paths](docs/reference/files-and-paths.md) · [Remote protocol](docs/reference/remote-protocol.md) |
| **[Architecture](docs/architecture/)** | [Overview](docs/architecture/overview.md) · [Backend](docs/architecture/backend.md) · [Remote management](docs/architecture/remote-management.md) · [Live updates](docs/architecture/live-updates.md) · [Desktop app](docs/architecture/gui.md) · [Design decisions](docs/architecture/design-decisions.md) |
| **[Security](docs/security/)** | [Security model](docs/security/security-model.md) · [Threat model](docs/security/threat-model.md) |
| **[Development](docs/development/)** | [Testing](docs/development/testing.md) · [Packaging](docs/development/packaging.md) · [Releasing](docs/development/releasing.md) |

## Requirements

- **To run ServiceDeck:** Linux with systemd and D-Bus. The `.deb` supports Ubuntu 22.04,
  24.04 and Debian 12, 13 (and derivatives) on amd64. From source, Python 3.12 or newer.
- **To manage a remote host:** an SSH server, `python3` 3.10 or newer, and `sudo` rights if
  you want to change system services there. ServiceDeck itself does not have to be installed.

## Security

The backend runs unprivileged and accepts connections only from your own user. Changes to
system services are authorized by Polkit (locally) or by sudo in a session you unlock with
your password (for unit files and remote hosts). The password is used once and never stored.
See the [security model](docs/security/security-model.md).

## Contributing

Bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the
development setup, tests and conventions.

## License

ServiceDeck is free software, licensed under the
[GNU General Public License v3.0 or later](LICENSE).
