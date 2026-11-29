# Troubleshooting

Solutions to common problems, grouped by area. When reporting a bug, include the backend log
(see [Getting diagnostic information](#getting-diagnostic-information)).

## Getting diagnostic information

```bash
servicedeck --version
systemctl --user status servicedeck.socket servicedeck.service
journalctl --user -u servicedeck -e         # backend log (packaged install)
```

For more detail, stop the packaged backend and run one in the foreground:

```bash
systemctl --user stop servicedeck.socket servicedeck.service
servicedeck backend --log-level debug
# ... reproduce the problem from another terminal or the app, then Ctrl-C
systemctl --user start servicedeck.socket
```

A backend started by the desktop app itself writes to `/run/user/<uid>/servicedeck/backend.log`.

## The backend

### The backend cannot be reached

The CLI prints an error and a hint to start the socket. The app shows *ServiceDeck could not start*.

- Start the socket: `systemctl --user start servicedeck.socket`. If the package was installed
  while you were logged in and this still fails, log out and in once.
- Check that the socket exists: `ls -l /run/user/$(id -u)/servicedeck/api.sock`.
- If you set `SERVICEDECK_BACKEND_URL` or pass `--url`, check that a backend listens at that
  address. With an explicit URL, the app does not start a backend itself.
- From source there is no socket activation. Run `servicedeck backend` in another terminal.

### "Another ServiceDeck backend is already running at …"

A backend is already running on the per-user socket, for example the packaged one while you
start a development copy. Use it, stop it (`systemctl --user stop servicedeck.socket
servicedeck.service`), or start yours with `--uds /some/other.sock` or `--port 8000`.

### The connection closes immediately when run as another user

The backend accepts connections only from the user that owns it (and root). Connections from
other users are closed at once. Each user has their own backend, so run the clients as the
same user. A backend started under `sudo` or `su` is a different user's backend.

### "Cannot connect to the user/system bus"

`/api/health` reports `degraded` or `down`. The backend needs the D-Bus system bus and your
user bus (`/run/user/<uid>/bus`). In a container, a minimal session, or under `su`, the user
bus may be missing. Log in normally (or use `machinectl shell user@`), and make sure
`systemctl --user` works in the same session.

## Permissions

### No Polkit authentication agent is available

Changing a local system service needs Polkit authorization. In a graphical session your
desktop's Polkit agent shows a password dialog. In a pure text session (a virtual console, or
SSH into this machine) there is usually no agent, and the action fails with
`PolkitAgentUnavailable` (HTTP 403).

- Use the desktop app in a graphical session; or
- run a text Polkit agent (`pkttyagent`) in that session; or
- have an administrator grant your account the systemd Polkit actions
  (`org.freedesktop.systemd1.manage-units`, `manage-unit-files`, `reload-daemon`) with a
  Polkit rule.

### "Permission denied" after cancelling a prompt

You cancelled the Polkit or sudo prompt, or the password was wrong. Repeat the action.

### Administrator access is not available

The sudo administrator session couldn't start: the account isn't allowed to use sudo, sudo
isn't installed, or sudoers sets `requiretty`.
- Add the account to the admin group (`sudo usermod -aG sudo alice`, or `wheel` on Fedora and
  Arch), then log in again.
- Remove `Defaults requiretty` for that account with `visudo`.

### The administrator session ended

Local sessions end after 15 minutes without a privileged write
(`SERVICEDECK_LOCAL_ADMIN_IDLE_TIMEOUT`). Remote sessions end when the connection closes. The
next action asks for the password again.

## Unit files

### "systemd rejected the override … The previous configuration was restored"

After writing your drop-in, the unit no longer loaded (`bad-setting`). The message includes
systemd's reason. Nothing was changed. Fix the setting and save again.

### My change has no effect

Editing reloads systemd but does not restart the service. Restart it. Also check
`servicedeck cat NAME` for a later drop-in (files are applied in name order) that sets the
same key.

### "Unit file already exists"

`create` refuses to replace a file. Pass `--overwrite`, or edit the existing unit through an
override.

## Remote hosts

### "The SSH host key of … has CHANGED"

The host presents a different key than the one you trusted. This happens after a reinstall,
or when someone intercepts the connection. ServiceDeck never replaces a changed key on its
own. Confirm the change with whoever manages the machine. Only if it's legitimate, remove the
old entry and connect again:

```bash
ssh-keygen -R 'web1' -f ~/.config/servicedeck/known_hosts      # '[web1]:2222' for other ports
ssh-keygen -R 'web1'                                            # if it's in ~/.ssh/known_hosts too
```

### SSH authentication failed / the password prompt keeps coming back

- Re-enter the password, or run `servicedeck remote setup-key <id>`.
- If ServiceDeck says the key was added but the server still refuses it, check the server's
  `/etc/ssh/sshd_config`: key login needs `PubkeyAuthentication yes`, and a custom
  `AuthorizedKeysFile` means `~/.ssh/authorized_keys` isn't used.
- If the server has `PasswordAuthentication no`, automatic setup can't log in. Install the key
  another way, for example:
  `ssh-copy-id -i ~/.config/servicedeck/ssh/id_ed25519.pub alice@web1`.

### "python3 was not found" / "python3 >= 3.10 required"

In `bundled` mode the agent runs on the remote `python3`. Install Python 3.10 or newer there,
or install ServiceDeck on the remote machine and use `--agent-mode installed`.

### "'servicedeck-remote' was not found"

The host uses agent mode `installed`, but `servicedeck-remote` is not on the remote user's
`$PATH` (for example because it's in a virtual environment). Switch to `bundled`
(`servicedeck remote add` with the same ID and `--agent-mode bundled`), or link it into the
`$PATH`:

```bash
sudo ln -s /path/to/venv/bin/servicedeck-remote /usr/local/bin/servicedeck-remote
```

### "Invalid frame length header" right after connecting

A shell startup file on the remote machine (`~/.bashrc`, `~/.profile`) prints text in
non-interactive sessions, which corrupts the agent's protocol. Print only in interactive
shells, for example by guarding the output with `[[ $- == *i* ]]`.

### Timeouts

Connecting times out after 15 seconds and a request after 30 seconds. Check that the host is
reachable (`ssh alice@web1 true`) and not overloaded.

### System scope fails on the remote host

Run `systemctl status dbus` on the remote machine. The system bus socket
`/run/dbus/system_bus_socket` must exist and be accessible.

### Remote user services are not available

The remote account needs a running user manager (`systemctl --user` must work in an SSH
session). On minimal systems, enable lingering for the account
(`sudo loginctl enable-linger alice`).

## Desktop app

### The window doesn't open (Qt platform plugin errors)

The packaged app includes Qt's X11 (`xcb`) and Wayland plugins. Over SSH or in a container
without a display, run it with a display, or use the CLI. To pick a platform explicitly, set
`QT_QPA_PLATFORM=xcb` or `QT_QPA_PLATFORM=wayland`.

### No desktop notifications

Check **Desktop Notifications** in Preferences and that the service is watched (bell icon).
Notifications need a notification server on the session bus
(`org.freedesktop.Notifications`), which every major desktop provides. Watching works only
while the app is running.
