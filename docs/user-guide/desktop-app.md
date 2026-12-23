# The desktop app

The ServiceDeck window has three areas: the **sidebar** on the left (hosts, scope,
administrator access), the **service list** in the middle, and the **inspector** on the right
for the selected service. This page describes each of them, then notifications, preferences
and keyboard shortcuts.

<!-- Screenshot: docs/screenshots/main-window.png -->

## Starting the app

Open **ServiceDeck** from your applications menu, or run:

```bash
servicedeck gui                            # or: servicedeck-gui
servicedeck gui --url http://127.0.0.1:8000  # use a specific backend
```

The app connects to the [backend](getting-started.md#the-app-and-the-background-service):
1. If the backend answers on the per-user socket, the app uses it.
2. Otherwise the app runs `systemctl --user start servicedeck.socket`.
3. If that fails too (for example when running from source), the app starts a backend
   itself and stops it on exit. Its output goes to
   `/run/user/<uid>/servicedeck/backend.log`.

If you pass `--url` or set `SERVICEDECK_BACKEND_URL`, the app only connects to that address
and never starts a backend. If no backend can be reached, a dialog shows the reason with
**Retry** and **Close**.

## Sidebar

| Element | Purpose |
|---|---|
| **Scope** (User / System) | Choose between your user services and the machine's system services. Switching clears the search and filter. |
| **Admin Active ✕** | Shown while an administrator (sudo) session is open for the current host. Click it to end the session. |
| **Hosts** | **Local System** and your remote hosts. The dot is green when connected and grey when offline; hover for `host:port`. Click a host to switch to it. |
| Host menu (⋯ next to a remote host) | **Connect** / **Disconnect**, **Remove Host** |
| **Add Remote Host** | Opens the [add host dialog](#adding-a-remote-host) |
| **Reload Daemon** | Runs `daemon-reload` for the current host and scope |
| **Light Mode** / **Dark Mode** | Toggle the theme |
| **Preferences** | Open [Preferences](#preferences) |

The window title shows the current host ("Local System" or "Name (hostname)").

## Service list

The header shows the context (for example "User Services" or "System Timers"), a **live**
indicator, and:
- **Refresh** (F5) and **New Service** (opens the [create dialog](unit-files.md#creating-a-service));
- a **unit-type switcher** (`Services`, `Timers`, `Sockets`, `Targets`, `All Units`);
- a search box (Ctrl+F) that matches names and descriptions;
- filter chips with counts: **All**, **Active**, **Failed**, **Inactive**.

The table has three columns: **Service** (name, description, and a compact type badge for
non-service units), **Status** (active state) and **Startup** (enabled, disabled, static,
masked, …). A bell marks services you [watch](#failure-notifications).

### Live updates

The list follows systemd as it changes, locally and on remote hosts. You don't need to
refresh:

- rows update in place and the selection stays where it is;
- a changed row is highlighted for a few seconds, **blue** for a change and **red** when the
  service failed, and a failure is also announced in the status bar;
- after a bulk change (daemon-reload, enable/disable) the list is re-read and merged.

If the live connection drops, the indicator shows it and the app reconnects after 2, 5, 10,
30, then 60 seconds. Use **Refresh** to re-read the list at any time.

### Actions

Right-click a row for **Start**, **Stop**, **Restart**, **Enable**, **Disable**, **Mask**,
**Unmask** and **Notify on Failure**. **Stop**, **Disable**, **Mask** and **Unmask** ask for
confirmation first.

When an action needs administrator rights:
- **local system service:** your desktop's Polkit dialog asks for your password;
- **remote system service:** ServiceDeck first tries passwordless sudo, then asks for the sudo
  password of that host (three attempts), and repeats the action.

If you cancel or authorization is refused, the status bar shows *Permission denied*.

## Inspector

Click a service to open the inspector; press **Esc** to close it. The header shows the name,
description and state, the **Start**, **Restart** and **Stop** buttons, and a **More** menu:
**Enable at Boot** / **Disable at Boot**, **Reload Unit**, **Mask** / **Unmask**.

### Overview tab

- **Live resources** (for `.service` units): CPU, Memory, Main Process (PID), Tasks/Threads,
  Uptime, Running Since, Disk Read, Disk Write. CPU and disk values are rates computed between
  refreshes (every 2 seconds by default).
- **Timer Schedule** (for `.timer` units): Next Run, Last Trigger, Persistent, and clickable
  **Triggers** links to jump to the triggered service.
- **Socket Listeners** (for `.socket` units): Listen endpoints, Connections, Accepted, and
  clickable **Triggers** links to jump to the triggered service.
- **Health:** Restarts (how often systemd restarted it automatically, highlighted when not
  zero), Last Exit (for example `exited, status=203/EXEC` or `killed, signal=SEGV`), Result
  (`success`, `exit-code`, `signal`, `timeout`, …), and for failed services how long ago it
  failed.
- **Notify me if this service fails:** see [Failure notifications](#failure-notifications).
- **Unit details:** Sub State, Load State, Scope, Unit Path, and clickable **Triggered By**
  links when a timer or socket triggers the unit.

### Logs tab

Shows the service's journal.
- **Follow** streams new lines as they are written, like `journalctl -f`. It starts with the
  last 200 lines and keeps up to 5000 lines. Click again to pause.
- **Auto-scroll**, **Clear**, and **Filter log lines…** to show only matching lines.
- If streaming isn't available, the tab falls back to polling (every 5 seconds by default)
  and says so.

For system services, an unprivileged user may see only part of the journal. On a remote host
in an administrator session, logs are read as root and are complete.

### Unit File tab

Shows the unit file and all its drop-ins, like `systemctl cat`, with syntax highlighting.
- **Edit** opens the override editor (`<unit>.d/override.conf`).
- **Revert** deletes your overrides and returns to the vendor configuration.
- **Copy** copies the text.
- A banner warns when the files on disk changed since systemd last loaded them.

See [Unit files](unit-files.md) for how editing works.

## Adding a remote host

**Add Remote Host** opens a dialog with:

| Field | Meaning |
|---|---|
| **Host/IP** | Hostname or address (required) |
| **Display Name** | Name in the sidebar (default: the host) |
| **SSH User** | Remote account (default: your user name) |
| **Port** | SSH port (default 22) |
| **Private Key** (Advanced) | A key file to log in with. Leave empty to use your ssh-agent; on first connection ServiceDeck installs and then uses its own key. |
| **Agent Mode** (Advanced) | **Bundled** (default, nothing installed remotely), **Installed** `servicedeck-remote`, or **Auto** |

- **Test Connection** connects with a temporary entry, reports the remote user, UID and
  ServiceDeck version, and removes the entry again.
- **Add & Connect** saves the host and connects. If the connection fails, the host stays
  saved and you can connect later from its menu.

On the first connection the app walks you through verifying the host key and installing the
login key. See [Remote hosts](remote-hosts.md#first-connection).

## Failure notifications

Watch a service to be told when it fails. Use **Notify me if this service fails** in the
inspector, or **Notify on Failure** in the row's context menu.

- Watched services are remembered across restarts, per host and scope.
- ServiceDeck keeps a live connection to every host and scope that has watched services, so a
  failure on a server is noticed while you look at another host.
- Only a *transition* into `failed` is reported. Services that were already failed when the
  app started are not, and repeats within 30 seconds are suppressed.
- A failure shows a desktop notification ("nginx.service failed", with host and scope), an
  alert in the status bar, and a taskbar alert.

Watching works only while the app is running. Turn notifications off in Preferences.

## Preferences

**Preferences** (sidebar, or **Edit → Preferences**):

| Setting | Default | Range |
|---|---|---|
| Appearance theme | Dark | Dark, Light |
| Log polling interval (fallback when following isn't available) | 5 s | 1–60 s |
| Resource refresh | 2 s | 1–60 s |
| Desktop notifications when a watched service fails | On | |

Preferences, window size and layout, and watched services are saved in
`~/.config/servicedeck/preferences.json`.

## Keyboard shortcuts

| Key | Action |
|---|---|
| Ctrl+F | Focus the search box |
| F5 | Refresh the service list |
| Esc | Close the inspector |
| Alt | Show or hide the menu bar (File, Edit, Help) |

## Administrator sessions

The **Admin Active ✕** pill appears while a sudo administrator session is open for the
current host. This happens after you created or edited a local system unit file, or changed a
system service on a remote host. Click it to end the session. Local sessions also end on their
own after 15 minutes without a privileged action. Remote sessions end when you disconnect.
