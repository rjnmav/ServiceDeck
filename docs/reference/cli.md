# CLI reference

ServiceDeck installs four commands. This page lists every command, option, default and exit
status. For task-oriented examples see the [command-line guide](../user-guide/command-line.md).

| Command | Purpose |
|---|---|
| [`servicedeck`](#servicedeck) | The unified command: service management, unit files, remote hosts, and launching the backend or GUI |
| [`servicedeck-backend`](#servicedeck-backend) | The backend server |
| [`servicedeck-gui`](#servicedeck-gui) | The desktop app |
| [`servicedeck-remote`](#servicedeck-remote) | The remote agent (normally started by ServiceDeck over SSH) |

## servicedeck

```
servicedeck [--version] [-h] COMMAND [options]
```

With no command, `servicedeck` prints this usage summary. Use `servicedeck backend` to run
the backend in the foreground.

| Command | Description |
|---|---|
| [`backend`](#servicedeck-backend-1) | Run the backend server |
| [`gui`](#servicedeck-gui-1) | Start the desktop app |
| [`list`](#list) | List services |
| [`status`](#status) | Show a service's state, resources, health and recent logs |
| [`start`, `stop`, `restart`, `reload`, `enable`, `disable`, `mask`, `unmask`](#lifecycle-commands) | Change service state |
| [`logs`](#logs) | Show or follow a service's journal |
| [`cat`](#cat) | Show the unit file and drop-ins |
| [`edit`](#edit) | Edit a drop-in override |
| [`revert`](#revert) | Remove drop-in overrides |
| [`create`](#create) | Install a new unit file |
| [`remote`](#remote) | Manage remote host configuration |

### Common options for service commands

Every command from `list` to `create` accepts:

| Option | Description | Default |
|---|---|---|
| `--host DEVICE` | Remote device ID (see `servicedeck remote list`) | this machine |
| `--scope {user,system}` | Service scope | `user` |
| `--system` | Same as `--scope system` (mutually exclusive with `--scope`) | |
| `--url URL` | Backend URL, `unix:///path/api.sock` or `http://host:port` | `$SERVICEDECK_BACKEND_URL`, else `unix://$XDG_RUNTIME_DIR/servicedeck/api.sock` |
| `--json` | Print JSON instead of text | |

The default scope is always `user`. It doesn't follow the backend's active scope, so scripts
behave the same whatever the desktop app shows. Supported unit suffixes (`.service`, `.timer`,
`.socket`, `.target`) are preserved; bare names default to `.service`. Unknown options are
rejected.

**Administrator access.** When the backend reports that elevation is needed (a remote
system-scope change, or a local system unit-file write), the command tries passwordless sudo,
then asks for the sudo password on the terminal (three attempts) and retries. A local
administrator session opened by a command is closed again before it exits.

### list

```
servicedeck list [pattern] [-t TYPE] [--failed | --active] [common options]
```

| Argument / option | Description |
|---|---|
| `pattern` | Only units whose name matches this shell glob, with or without a supported suffix (for example `'ng*'`) |
| `-t`, `--type TYPE` | Unit type to list: `service`, `timer`, `socket`, `target`, or `all` (default: `service`) |
| `--failed` | Only failed units |
| `--active` | Only active units |

Text output is a table with the columns `UNIT`, `ACTIVE`, `SUB`, `ENABLED`, `DESCRIPTION`,
and a count. `--json` prints an array of service objects (`name`, `description`,
`load_state`, `active_state`, `sub_state`, `unit_file_state`, `scope`).

### status

```
servicedeck status NAME [-n LINES] [common options]
```

| Option | Description | Default |
|---|---|---|
| `-n`, `--lines LINES` | Recent log lines to show; `0` shows none | 10 |

Shows Loaded, Active (with since when), Scope, and for an active service Main PID, Tasks,
Memory and CPU time. Also shows `Triggers` and `Triggered by` when present, timer schedule
details (`Next run`, `Last trigger`, `Persistent`) for `.timer` units, and socket listener
details (`Listen`, `Connections`, `Accepted`) for `.socket` units. Health rows follow when they
apply: Failed (result and since when), Last exit, Restarts. `--json` prints
`{"service", "unit_file_path", "resources", "logs"}`.

| Exit status | Meaning |
|---|---|
| 0 | Service is active |
| 3 | Service is not active |
| 4 | No such service |
| 1 | Other error |

### Lifecycle commands

```
servicedeck {start|stop|restart|reload|enable|disable|mask|unmask} NAME... [common options]
```

The services are handled in turn. Each success prints `<name>: started` (or `stopped`,
`enabled`, …). Each failure prints an error and processing continues. `--json` prints an
array of `{"service", "success", "message"}`. Exit status: 0 if all succeeded, 1 otherwise.

### logs

```
servicedeck logs NAME [-n LINES] [-f] [common options]
```

| Option | Description | Default |
|---|---|---|
| `-n`, `--lines LINES` | Number of lines (before following, with `-f`) | 200 |
| `-f`, `--follow` | Keep printing new lines until Ctrl-C | |

With `--json` and `-f`, each line is printed as `{"line": "..."}`.

### cat

```
servicedeck cat NAME [common options]
```

Prints the main unit file and each drop-in, each headed by `# <path>`, like `systemctl cat`.
Warns on standard error when systemd needs a daemon-reload to pick up changed files.

### edit

```
servicedeck edit NAME [--drop-in FILE] [--stdin] [common options]
```

| Option | Description | Default |
|---|---|---|
| `--drop-in FILE` | Drop-in file name in `<unit>.d/` (a plain name ending in `.conf`) | `override.conf` |
| `--stdin` | Read the new drop-in content from standard input instead of an editor | |

Opens `$VISUAL`, `$EDITOR`, `nano` or `vi` (the first one found) on a temporary copy of the
drop-in, with a commented template. Lines starting with `###` are removed. The result is
syntax-checked; on errors you choose `[e]dit again or [a]bort`. Then the backend writes it,
reloads systemd, and restores the previous file if the unit no longer loads. Content with
only comments removes the drop-in. If nothing changed, prints `No changes.`

Exit status 1 when there is no terminal and no `--stdin`, the editor fails, you abort, or the
write is rejected.

### revert

```
servicedeck revert NAME [-y] [common options]
```

| Option | Description |
|---|---|
| `-y`, `--yes` | Don't ask for confirmation (required without a terminal) |

Lists and deletes the `*.conf` files in the writable `<unit>.d/` directory, then reloads
systemd. Vendor and runtime drop-ins are kept, and the unit isn't unmasked. Exit status 0
also when there's nothing to remove.

### create

```
servicedeck create NAME -f PATH [--overwrite] [common options]
```

| Option | Description |
|---|---|
| `-f`, `--file PATH` | Unit file to install; `-` reads standard input (required) |
| `--overwrite` | Replace an existing unit file |

Writes `~/.config/systemd/user/NAME` (user) or `/etc/systemd/system/NAME` (system) and
reloads systemd. Required sections depend on the unit type: `[Unit]` and `[Service]` for
`.service`, `[Unit]` and `[Timer]` for `.timer`, `[Unit]` and `[Socket]` for `.socket`, and
`[Unit]` for `.target`. The unit is not enabled or started.

### remote

```
servicedeck remote {add|list|remove|setup-key|status} ...
```

These commands edit the local host list directly and don't need a running backend.

#### remote add

```
servicedeck remote add ID HOSTNAME [--port PORT] [-u USER] [-n NAME] [-k KEY]
                       [--agent-mode {bundled,installed,auto}]
```

| Argument / option | Description | Default |
|---|---|---|
| `ID` | Device identifier, used with `--host` | |
| `HOSTNAME` | Host name or IP address | |
| `--port PORT` | SSH port | 22 |
| `-u`, `--username USER` | SSH user name | SSH default (local user name) |
| `-n`, `--name NAME` | Display name | `ID` |
| `-k`, `--key KEY` | Private key file | ssh-agent and default keys |
| `--agent-mode MODE` | `bundled` streams the agent over SSH (nothing installed remotely); `installed` runs `servicedeck-remote`; `auto` uses an installed agent when present | `bundled` |

An existing device with the same ID is replaced.

#### remote list

Prints a table of `ID`, `HOSTNAME`, `PORT`, `USER`, `NAME`.

#### remote remove

`servicedeck remote remove ID` deletes the device. Exit status 1 if it doesn't exist.

#### remote setup-key

`servicedeck remote setup-key ID` verifies the host key (asks `Trust this host key? [y/N]`
for an unknown key, refuses a changed key), asks for the account password (three attempts),
installs the ServiceDeck key (or the device's `--key`) in the remote `authorized_keys`,
checks a key-only login, and saves the key path on the device. Exit status 1 on any failure
or refusal.

#### remote status

`servicedeck remote status ID` prints the saved settings: ID, name, host and port, user, key
(or `ssh-agent`) and agent mode.

### servicedeck backend

```
servicedeck backend [--uds PATH] [--systemd-socket] [--host HOST] [--port PORT]
                    [--log-level {debug,info,warning,error}] [--debug]
```

Same options as [`servicedeck-backend`](#servicedeck-backend).

### servicedeck gui

```
servicedeck gui [--url URL]
```

Same options as [`servicedeck-gui`](#servicedeck-gui).

### Exit status (all commands)

| Status | Meaning |
|---|---|
| 0 | Success |
| 1 | Error, including an unreachable backend (with a hint to start `servicedeck.socket`) |
| 2 | Invalid command line |
| 3, 4 | `status` only: not active, not found |
| 130 | Interrupted (Ctrl-C) |

## servicedeck-backend

```
servicedeck-backend [--uds PATH] [--systemd-socket] [--host HOST] [--port PORT]
                    [--log-level {debug,info,warning,error}] [--debug]
```

| Option | Description |
|---|---|
| `--uds PATH` | Listen on this Unix socket (default: the per-user socket, `$XDG_RUNTIME_DIR/servicedeck/api.sock`) |
| `--systemd-socket` | Use the socket passed by systemd socket activation (`LISTEN_FDS`); fails if none was passed |
| `--host HOST` | Listen on TCP at this address instead (development only) |
| `--port PORT` | Listen on TCP at this port instead |
| `--log-level LEVEL` | Logging level |
| `--debug` | Enable debug mode |

Where it listens: the systemd socket if one was passed, otherwise TCP if `--host` or `--port`
is given (defaults `127.0.0.1` and `8000`), otherwise the Unix socket. TCP mode has no
per-user access control. On TCP, interactive API docs are at `/docs` and `/redoc`.

Exit status 0 on a normal stop, 1 if it cannot listen (for example, another backend is
already running on the socket) or on a fatal error.

## servicedeck-gui

```
servicedeck-gui [--url URL]
```

| Option | Description |
|---|---|
| `--url URL` | Backend URL, `unix:///path/api.sock` or `http://host:port` (default: `$SERVICEDECK_BACKEND_URL`, else the per-user socket) |

Without `--url` the app starts the backend if needed (see
[Starting the app](../user-guide/desktop-app.md#starting-the-app)). Exit status 1 if no
backend can be reached and you choose **Close**.

## servicedeck-remote

```
servicedeck-remote [--log-level {DEBUG,INFO,WARNING,ERROR,CRITICAL}] [--diagnose]
```

The remote agent. ServiceDeck starts it over SSH and talks to it on standard input and
output using the [remote protocol](remote-protocol.md). It opens no network port and exits
when the SSH session ends.

| Option | Description | Default |
|---|---|---|
| `--log-level LEVEL` | Logging level; logs go to standard error | `INFO` |
| `--diagnose` | Print the UID, GID, user name, PID, D-Bus addresses, `XDG_RUNTIME_DIR`, and system/user bus health, then exit | |

You only run it yourself with `--diagnose`, or with `--agent-mode installed` hosts.
