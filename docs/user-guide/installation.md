# Installation

ServiceDeck is distributed as a `.deb` package for Ubuntu and Debian, with its own Python
runtime and a signed APT repository for updates. On other distributions you can install it
from source.

## Supported systems

| | Supported |
|---|---|
| **Package** | Ubuntu 22.04, 24.04 and newer; Debian 12, 13 and newer; distributions based on them (Linux Mint, Pop!_OS, elementary OS, …) |
| **Architecture** | 64-bit PC (amd64) only |
| **From source** | Any Linux distribution with systemd, D-Bus and Python 3.12 or newer |

Remote hosts you manage don't need ServiceDeck installed. See
[Remote hosts](remote-hosts.md#what-a-remote-host-needs).

## Install the package

### Download and open

1. Download `servicedeck_<version>_amd64.deb` from the
   [latest release](https://github.com/rjnmav/ServiceDeck/releases/latest).
2. Open the file. Your software center (App Center, GNOME Software, KDE Discover) shows
   ServiceDeck. Click **Install** and enter your password.
3. ServiceDeck appears in your applications.

### From the terminal

Install the downloaded file:

```bash
sudo apt install ./servicedeck_*_amd64.deb
```

Or add the repository first and install from it:

```bash
sudo install -d /etc/apt/keyrings
sudo curl -fsSLo /etc/apt/keyrings/servicedeck-archive-keyring.gpg \
  https://rjnmav.github.io/ServiceDeck/apt/servicedeck-archive-keyring.gpg
sudo curl -fsSLo /etc/apt/sources.list.d/servicedeck.sources \
  https://rjnmav.github.io/ServiceDeck/apt/servicedeck.sources
sudo apt update
sudo apt install servicedeck
```

Once the repository is configured, GNOME Software and KDE Discover also find ServiceDeck by
search. Ubuntu's App Center searches Snap packages first, but installs the `.deb` without
problems.

### Updates

Installing the package (either way) adds the ServiceDeck repository,
`https://rjnmav.github.io/ServiceDeck/apt` (suite `stable`, component `main`). Its packages
are signed with the key in `/etc/apt/keyrings/servicedeck-archive-keyring.gpg`. New versions
arrive through Software Updater and `apt upgrade` like any other package. An upgrade restarts
the running background service of every logged-in user.

### What the package installs

| Location | Contents |
|---|---|
| `/usr/lib/servicedeck/` | ServiceDeck with a private Python 3.12 and all its libraries. It never touches the system Python. |
| `/usr/bin/servicedeck`, `servicedeck-gui`, `servicedeck-backend`, `servicedeck-remote` | The commands |
| `/usr/lib/systemd/user/servicedeck.socket`, `servicedeck.service` | The per-user background service, started on demand |
| `/usr/lib/systemd/user-preset/80-servicedeck.preset` | Enables the socket for every user |
| `/usr/share/applications/io.github.rjnmav.ServiceDeck.desktop` | Applications-menu entry |
| `/usr/share/metainfo/io.github.rjnmav.ServiceDeck.metainfo.xml` | Software-center page |
| `/usr/share/icons/hicolor/*/apps/io.github.rjnmav.ServiceDeck.*` | App icon (SVG and PNG sizes) |
| `/usr/share/man/man1/servicedeck*.1.gz` | Man pages for all four commands |
| `/usr/share/bash-completion/completions/servicedeck`, `/usr/share/zsh/vendor-completions/_servicedeck` | Shell completion for `servicedeck` |
| `/etc/apt/sources.list.d/servicedeck.sources`, `/etc/apt/keyrings/servicedeck-archive-keyring.gpg` | The update repository and its signing key |

The package depends on `sudo`, `systemd`, `dbus` and the X11/Wayland libraries Qt needs, and
recommends `openssh-client`. During installation it enables `servicedeck.socket` for all
users and starts it for users who are logged in.

## Install from source

```bash
git clone https://github.com/rjnmav/ServiceDeck.git
cd ServiceDeck
python3 -m venv .venv && . .venv/bin/activate
pip install -e .            # add ".[dev]" for the test and lint tools
```

You get the same four commands. Without the packaged systemd units, nothing starts the
backend on demand, so:

- `servicedeck gui` starts a backend itself as a child process and stops it when you quit;
- the CLI service commands need a running backend. Start one with `servicedeck backend` in
  another terminal.

To get socket activation from source, copy `packaging/linux/systemd/servicedeck.socket` and
`servicedeck.service` to `~/.config/systemd/user/`, change `ExecStart=` to the path of your
`servicedeck-backend`, then run `systemctl --user enable --now servicedeck.socket`.

Python dependencies: FastAPI, Uvicorn, pydantic, pydantic-settings, dbus-fast, httpx,
PySide6-Essentials (6.8+) and asyncssh.

## Check the installation

```bash
servicedeck --version
systemctl --user status servicedeck.socket
servicedeck list
```

If `servicedeck list` cannot reach the backend, see
[Troubleshooting](troubleshooting.md#the-backend-cannot-be-reached).

## Uninstall

```bash
sudo apt remove servicedeck      # remove the app; stops and disables the per-user service
sudo apt purge servicedeck       # also remove the update repository entry and key
```

Your own data is left in place: settings, remote hosts, trusted host keys and the ServiceDeck
SSH key in `~/.config/servicedeck/`. Delete that folder to remove them. To revoke the
ServiceDeck key on your servers, see
[Remote hosts](remote-hosts.md#revoking-access).
