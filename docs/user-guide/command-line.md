# The command line

The `servicedeck` command lists, inspects and controls services, follows logs, and edits unit
files on this computer or on a remote host. This page shows how to use it. The
[CLI reference](../reference/cli.md) lists every option.

Service commands talk to the ServiceDeck backend. Installed from the package, it starts on
its own. From source, run `servicedeck backend` first.

## Choosing what to act on

Every service command takes the same options to choose the target:

| Option | Meaning | Default |
|---|---|---|
| `--system` or `--scope system` | System services | User services (`--scope user`) |
| `--host DEVICE` | A configured [remote host](remote-hosts.md) | This computer |
| `--json` | Machine-readable output | Text |
| `--url URL` | A specific backend (`unix:///path` or `http://host:port`) | `$SERVICEDECK_BACKEND_URL`, else the per-user socket |

The scope is always explicit: commands use the user scope unless you pass `--system`, whatever
the desktop app shows. Supported unit suffixes (`.service`, `.timer`, `.socket`, `.target`) are
preserved; bare names default to `.service`.

## Listing and inspecting

```bash
servicedeck list                         # all user services
servicedeck list --system                # all system services
servicedeck list --type timer --system   # system timers (also: socket, target, all)
servicedeck list 'ng*' --system          # glob filter on the name
servicedeck list --system --failed       # only failed (or --active)
servicedeck status nginx --system        # details, health and the last 10 log lines
servicedeck status apt-daily.timer --system -n 0  # timer schedule and triggered unit
servicedeck status nginx --system -n 50  # ... the last 50 lines (0: none)
```

`list` prints a table with `UNIT`, `ACTIVE`, `SUB`, `ENABLED` and `DESCRIPTION`. `status`
prints a `systemctl status` style summary: **Loaded** (load state, unit path, startup state),
**Active** (state and since when), **Scope**, and for a running service **Main PID**,
**Tasks**, **Memory** and **CPU**. For timers and sockets it shows schedule or listener details
plus **Triggers** / **Triggered by** relationships. It adds health rows when they apply:
**Failed** (result and since when), **Last exit** and **Restarts**. The recent log lines come
last.

## Controlling services

```bash
servicedeck start nginx --system
servicedeck restart nginx php8.2-fpm --system      # several at once
servicedeck stop|reload|enable|disable|mask|unmask NAME... [--system]
```

Each service is handled in turn. The command exits with 1 if any of them failed.

On this computer, system actions are authorized by Polkit. A graphical session shows your
desktop's password dialog. In a pure text session without a Polkit agent the action fails
with *no Polkit authentication agent is available*
(see [Troubleshooting](troubleshooting.md#no-polkit-authentication-agent-is-available)).

## Logs

```bash
servicedeck logs nginx --system           # last 200 lines
servicedeck logs nginx --system -n 50     # last 50 lines
servicedeck logs nginx --system -f        # follow, like journalctl -f (Ctrl-C to stop)
```

## Unit files

```bash
servicedeck cat nginx --system            # the unit and its drop-ins, like systemctl cat
servicedeck edit nginx --system           # edit <unit>.d/override.conf in $EDITOR
servicedeck revert nginx --system         # delete your overrides (asks first; -y to skip)
servicedeck create myapp.service -f myapp.service           # install a user unit
servicedeck create myapp.service -f myapp.service --system  # install a system unit
```

Editing and creating system units asks for your sudo password. See [Unit files](unit-files.md).

## Remote hosts

Add the host once, then use `--host` with any command:

```bash
servicedeck remote add web1 web1.example.com --username alice
servicedeck remote setup-key web1             # verify host key, enter password once
servicedeck list --host web1 --system --failed
servicedeck restart nginx --host web1 --system
servicedeck logs nginx --host web1 --system -f
```

When a remote system-service command needs administrator rights, the CLI tries passwordless
sudo first, then asks for the sudo password of that host (`[sudo] password for alice@web1:`)
up to three times. See [Remote hosts](remote-hosts.md).

## Scripting

### Exit status

| Command | Exit status |
|---|---|
| `status` | `0` active, `3` not active, `4` no such service, `1` error (as `systemctl status`) |
| Lifecycle verbs | `0` all succeeded, `1` at least one failed |
| All commands | `1` backend unreachable or request error, `2` invalid arguments, `130` interrupted |

```bash
if ! servicedeck status myapp --system >/dev/null; then
    servicedeck restart myapp --system
fi
```

### JSON output

`--json` prints the data the backend returned:

```bash
servicedeck list --system --failed --json | jq -r '.[].name'
servicedeck status nginx --system --json | jq '.resources.memory_current_bytes'
servicedeck restart a b --json           # [{"service": ..., "success": ..., "message": ...}]
servicedeck logs nginx -f --json         # one {"line": "..."} object per line
```

### Non-interactive use

- `edit --stdin` reads the new drop-in from standard input instead of opening an editor.
- `revert --yes` skips the confirmation. Without a terminal, `revert` refuses to run without
  `--yes`.
- `create -f -` reads the unit file from standard input.
- Password prompts read from the terminal. Scripts that change system unit files or remote
  system services should run where passwordless sudo is configured.
- Colour is used only on a terminal and is turned off by `NO_COLOR`.

```bash
printf '[Service]\nEnvironment=LOG_LEVEL=debug\n' | servicedeck edit myapp --stdin
```

## Managing the backend and the GUI

```bash
servicedeck                       # with no command: run the backend in the foreground
servicedeck backend [--port 8000] # run the backend (see the reference for options)
servicedeck gui [--url URL]       # start the desktop app
servicedeck --version
```

Shell completion for bash and zsh is installed with the package. Man pages: `man servicedeck`,
`man servicedeck-gui`, `man servicedeck-backend`, `man servicedeck-remote`.
