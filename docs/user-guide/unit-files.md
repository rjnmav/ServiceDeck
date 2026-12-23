# Unit files

ServiceDeck shows a service's unit file with all its drop-ins, and changes services the way
`systemctl edit` does: through a **drop-in override**, a small file that systemd applies on top
of the vendor unit. Changes are validated, systemd is reloaded, and a change systemd rejects
is rolled back automatically. You can also create new service units.

All of this works for user and system scope, on this computer and on remote hosts.

## Where ServiceDeck writes

ServiceDeck only ever writes to the administrator directory of the scope. Vendor files in
`/usr/lib/systemd` and runtime files in `/run` are never modified.

| Scope | Directory | Overrides for `nginx.service` |
|---|---|---|
| User | `~/.config/systemd/user/` | `~/.config/systemd/user/nginx.service.d/override.conf` |
| System | `/etc/systemd/system/` | `/etc/systemd/system/nginx.service.d/override.conf` |

Files are written atomically: written to a temporary file, then renamed into place.

## Viewing

- **Desktop app:** the inspector's **Unit File** tab.
- **Command line:** `servicedeck cat NAME [--system] [--host ID]`.

Both show the main unit file and every drop-in, each with its path, like `systemctl cat`. If
the files on disk changed since systemd last loaded them, a warning says so. Run
**Reload Daemon** (or `systemctl daemon-reload`) to apply them.

## Editing an override

- **Desktop app:** **Edit** in the Unit File tab. The dialog shows the current configuration
  (read-only) next to the editor for `<unit>.d/override.conf`, and checks the syntax as you
  type. **Save & Reload** applies it.
- **Command line:** `servicedeck edit NAME [--system]` opens `$VISUAL`, then `$EDITOR`, then
  `nano` or `vi` on the override. `--drop-in FILE` edits another file in `<unit>.d/` (a plain
  name ending in `.conf`). `--stdin` reads the content from standard input.

For example, to raise a service's file limit and add an environment variable:

```ini
[Service]
LimitNOFILE=65536
Environment=LOG_LEVEL=debug
```

To clear a list setting before adding to it, assign it empty first, as in any systemd drop-in
(`ExecStart=` followed by the new `ExecStart=...`).

### What happens on save

1. **Syntax check.** Lines must be `[Section]` headers, `Key=value` pairs, comments or
   continuations. Text systemd can't parse is rejected before anything is written. Unknown
   sections produce a warning. In the CLI you can then edit again or abort.
2. **Write** the drop-in atomically.
3. **Reload** systemd (`daemon-reload`).
4. **Load check.** If the unit no longer loads (`LoadState` `bad-setting` or `error`), the
   previous drop-in is restored, systemd is reloaded again, and systemd's error is shown.

systemd only logs a warning for many invalid *values* (for example `Type=bogus`), so those
pass the load check. Check the service's logs after a change.

Saving an override that contains only comments or nothing at all **deletes** it. Editing
doesn't restart the service. Restart it to apply settings that only take effect at startup.

## Reverting to the vendor configuration

- **Desktop app:** **Revert** in the Unit File tab lists the files it will delete and asks you
  to confirm.
- **Command line:** `servicedeck revert NAME [--system] [-y]`.

This deletes the `*.conf` files in the writable `<unit>.d/` directory and reloads systemd.
Vendor and runtime drop-ins are kept, and a masked unit stays masked.

## Creating a service

- **Desktop app:** **New Service** above the list. Choose **User Service** or **System Service**,
  fill in the file name, description, `ExecStart`, `Type` (simple, exec, forking, oneshot,
  dbus, notify, idle) and `Restart` policy (default `on-failure`). The form and the unit-file
  editor stay in sync, so you can also edit the text directly.
- **Command line:**

  ```bash
  cat > myapp.service <<'EOF'
  [Unit]
  Description=My application

  [Service]
  ExecStart=/usr/local/bin/myapp
  Restart=on-failure

  [Install]
  WantedBy=default.target
  EOF
  servicedeck create myapp.service -f myapp.service            # user scope
  servicedeck create myapp.service -f myapp.service --system   # system scope
  ```

Required sections depend on the unit type: `[Unit]` and `[Service]` for `.service`, `[Unit]`
and `[Timer]` for `.timer`, `[Unit]` and `[Socket]` for `.socket`, and `[Unit]` for `.target`.
The file must pass the syntax check. An existing file is not replaced unless you pass
`--overwrite`. After writing, systemd is reloaded. The new unit is **not** enabled or started;
use `enable` and `start` for that. (Use `WantedBy=multi-user.target` for system services.)

## Administrator access for system unit files

systemd's D-Bus API cannot write unit files, and the ServiceDeck backend runs as you, so
writing to `/etc/systemd/system` needs root:

- **On this computer** ServiceDeck asks for your sudo password (or uses passwordless sudo) and
  starts a short-lived administrator session, a root helper that performs only unit-file
  writes. The session ends after 15 minutes without a privileged write (configurable with
  `SERVICEDECK_LOCAL_ADMIN_IDLE_TIMEOUT`), when you click **Admin Active ✕**, or when the
  backend stops. A CLI command that had to open a session closes it again before exiting.
- **On a remote host** the same [sudo administrator session](remote-hosts.md#administrator-access-system-services)
  used for system services covers unit files too.

Starting, stopping and enabling local services still goes through Polkit, not this session.

Every create, edit and revert is recorded in the backend's security log (see
[Security model](../security/security-model.md#audit-log)).
