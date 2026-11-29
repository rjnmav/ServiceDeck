# Files and paths

Everything ServiceDeck reads, writes or installs.

## Per-user runtime files

| Path | Description |
|---|---|
| `$XDG_RUNTIME_DIR/servicedeck/` (`/run/user/<uid>/servicedeck/`) | Runtime directory, mode `0700`, must be owned by the user |
| `…/servicedeck/api.sock` | Backend socket, mode `0600`. A stale socket is replaced; a live one makes a second backend refuse to start. Removed on exit. Override with `SERVICEDECK_SOCKET`. |
| `…/servicedeck/backend.log` | Output of a backend started by the desktop app itself (not the packaged service) |

## Per-user configuration (`~/.config/servicedeck/`)

| Path | Mode | Description |
|---|---|---|
| `remote-devices.json` | `0600` | Remote hosts (`{"devices": [...]}`). No passwords or keys. Written atomically. |
| `known_hosts` | `0600` | SSH host keys you trusted in ServiceDeck (OpenSSH format) |
| `ssh/id_ed25519` | `0600` | ServiceDeck's login key (no passphrase), created on first key setup |
| `ssh/id_ed25519.pub` | `0644` | Its public key, comment `servicedeck@<host>` |
| `preferences.json` | | GUI preferences, window layout and watched services (under `$XDG_CONFIG_HOME` if set) |

The directory is created `0700`. Deleting it resets ServiceDeck for that user.

## Files ServiceDeck reads

| Path | Use |
|---|---|
| `~/.ssh/known_hosts` | Accepted as trusted host keys (never written) |
| `~/.ssh/id_*`, ssh-agent | Default SSH keys when a host has no key configured |
| `./.env` | Optional backend settings (working directory) |
| systemd unit directories | Through systemd's D-Bus properties (`FragmentPath`, `DropInPaths`) |
| The journal | Through `journalctl` |

## Files ServiceDeck writes outside its own directories

| Path | When |
|---|---|
| `~/.config/systemd/user/<unit>` and `<unit>.d/*.conf` | Creating or editing user units |
| `/etc/systemd/system/<unit>` and `<unit>.d/*.conf` | Creating or editing system units (as root, through the administrator session) |
| `$TMPDIR/servicedeck-*.conf` | Temporary file for `servicedeck edit`, deleted afterwards |
| Remote `~/.ssh/authorized_keys` (`~/.ssh` `0700`, file `0600`) | Key setup appends one line; SELinux context restored with `restorecon` when available |

Vendor (`/usr/lib/systemd`) and runtime (`/run/systemd`) unit files are never written.

## Installed by the package

| Path | Description |
|---|---|
| `/usr/lib/servicedeck/` | Private Python 3.12 runtime with ServiceDeck and its dependencies |
| `/usr/bin/servicedeck`, `servicedeck-gui`, `servicedeck-backend`, `servicedeck-remote` | Launchers (`exec /usr/lib/servicedeck/bin/python3 -I -m …`) |
| `/usr/lib/systemd/user/servicedeck.socket` | Socket unit: `ListenStream=%t/servicedeck/api.sock`, `SocketMode=0600`, `DirectoryMode=0700` |
| `/usr/lib/systemd/user/servicedeck.service` | Service unit: `servicedeck-backend --systemd-socket`, `Restart=on-failure` |
| `/usr/lib/systemd/user-preset/80-servicedeck.preset` | `enable servicedeck.socket` |
| `/usr/share/applications/io.github.rjnmav.ServiceDeck.desktop` | Menu entry |
| `/usr/share/metainfo/io.github.rjnmav.ServiceDeck.metainfo.xml` | AppStream metadata |
| `/usr/share/icons/hicolor/{scalable,16x16,…,512x512}/apps/io.github.rjnmav.ServiceDeck.*` | Icons |
| `/usr/share/man/man1/servicedeck{,-gui,-backend,-remote}.1.gz` | Man pages |
| `/usr/share/bash-completion/completions/servicedeck`, `/usr/share/zsh/vendor-completions/_servicedeck` | Shell completion |
| `/usr/share/doc/servicedeck/copyright`, `changelog.Debian.gz` | Package documentation |
| `/etc/apt/sources.list.d/servicedeck.sources` | APT repository (configuration file, removed on purge) |
| `/etc/apt/keyrings/servicedeck-archive-keyring.gpg` | Repository signing key (configuration file, removed on purge) |

## Remote hosts

In the default `bundled` agent mode nothing is written on the remote host except the one
`authorized_keys` line added during key setup. The agent runs from memory.
