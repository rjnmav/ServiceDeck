# Desktop app architecture

The desktop app (`src/servicedeck/gui/`) is a PySide6 Widgets application. It is a pure
client of the backend's REST API through `ServiceDeckClient`, and never talks to systemd
directly. This page describes its structure and its threading rules.

## Startup

`gui/main.py`:
1. parses arguments (`gui/args.py`, which has no Qt imports because man pages are generated
   from it);
2. creates the `QApplication` with the program name `servicedeck-gui` and the desktop file
   name `io.github.rjnmav.ServiceDeck`, so the window matches its menu entry and icon;
3. runs `BackendLauncher(url).ensure_running()`. On failure it shows a Retry/Close dialog;
4. builds `ServiceDeckClient(base_url=url)` and `MainWindow`, and stops a launcher-started
   backend on quit.

`gui/backend_launcher.py` probes `GET /api/health` (2 s timeout). For the default socket it
then tries `systemctl --user start servicedeck.socket`, then spawns
`python -m servicedeck.backend.main --uds <socket>` with output in `backend.log`, waiting up to
15 s. With an explicit URL it only probes.

## Structure

| Module | Role |
|---|---|
| `views/main_window.py` | `MainWindow`: owns the client, the current host and scope, live streams, actions, elevation handling, preferences |
| `views/host_sidebar.py` | `HostSidebar`: scope toggle, admin pill, host list and menus, theme, preferences |
| `views/service_toolbar.py` | `ServiceToolbar`: title, live badge, refresh, new service, search, filter chips |
| `views/service_detail_panel.py` | `ServiceDetailPanel`: inspector with Overview, Logs and Unit File tabs and their timers |
| `views/service_delegate.py` | Two-line rows and status/startup pills |
| `views/unit_highlighter.py` | Syntax highlighting for unit files |
| `views/dialogs/*` | Add host, manage hosts, create service, edit override, preferences; `remote_onboarding.py` (functions for host-key trust, key setup and elevation prompts) |
| `models/service_model.py` | `ServiceTableModel`: rows, state counts, in-place updates, highlights, watched names |
| `models/service_filter_model.py` | `ServiceFilterModel`: search on name and description, state filter |
| `workers/service_worker.py` | `ServiceWorker` / `run_async_task`: one-off calls on `QThreadPool` |
| `workers/stream_worker.py` | `StreamWorker`: long-lived streams on their own threads |
| `watch_monitor.py` | `ServiceWatchMonitor`: failure detection for watched services |
| `notifications.py` | `DesktopNotifier`: `org.freedesktop.Notifications` via dbus-fast |
| `preferences.py` | `GuiPreferences` and its JSON store (no Qt) |
| `resources/` | `theme.py` (palette tokens, stylesheet loading), `icon_helper.py` (inline SVG icons), `.qss` themes, app icon |

## Threading rules

The backend is reached over HTTP and may be slow (Polkit prompts, SSH, sudo), so the Qt
thread never makes a backend call.

- **One-off calls** (list, start, unit file, …) go through `run_async_task`. A `ServiceWorker`
  (`QRunnable`) runs the call on the global `QThreadPool` and emits `finished(result)` or
  `error(exception)` back on the Qt thread.
- **Streams** (live service list, followed logs, watch monitor) use `StreamWorker`, a daemon
  `threading.Thread` per stream. Long-lived streams therefore never hold pool slots. Each
  worker's signals carry a token, and receivers drop events whose token is no longer current
  (after a host or scope switch).
- Exceptions arrive as typed `api_client` exceptions, which drive the UI: elevation errors
  open the sudo prompt, host-key and SSH errors open onboarding, and permission errors show
  *Permission denied*.

## Updating the list in place

`MainWindow` keeps one event stream for the current (host, scope) and never resets the model
for a change:

- `ServiceTableModel.apply_service_change` updates or inserts one row and marks it
  highlighted (blue, or red when it became `failed`) for 4 s. `removed` deletes the row.
- On `ready` and `resync` it re-lists after 300 ms and `merge_services` reconciles rows, which
  keeps the selection and scroll position.
- After an action the list is merged in place (or re-listed when live updates aren't
  connected).

## Watch monitor and notifications

`ServiceWatchMonitor` keeps one stream per (device, scope) that has watched services
(`GuiPreferences.watched_services`), independent of what's on screen:

- current states are learned from a list on `ready`/`resync`, so services that were already
  failed aren't reported;
- `service_failed(key, service)` is emitted only on a transition into `failed`, at most once
  per 30 s per service;
- it reconnects with backoff (5, 15, 60, 300 s).

`MainWindow` reacts with a status-bar alert, `QApplication.alert()`, and, if
`notify_on_failure` is on, `DesktopNotifier.notify`. That sends a critical-urgency
notification with the app icon through dbus-fast on a worker thread; failures are only
logged.

## Elevation and onboarding

`views/dialogs/remote_onboarding.py` contains the flows shared by every place that connects
or acts:

- `connect_with_onboarding`: on `RemoteHostKeyUnknownError` show the fingerprint and offer
  **Trust and Connect**; on `SSHAuthenticationError` ask for the password and call
  `setup_key`; on `RemoteHostKeyChangedError` show an error with no override; then retry. At
  most six steps per attempt, to prevent loops.
- `handle_elevation_error`: for `RemoteElevationRequiredError` or
  `LocalElevationRequiredError`, try passwordless sudo, then ask for the password (three
  attempts), call `elevate_device` or `elevate_local`, and retry the action.

The sidebar's **Admin Active ✕** pill reflects `elevated` for the current host and drops the
session (`drop_device_privileges` / `drop_local_elevation`).

## Preferences and themes

`gui/preferences.py` stores `GuiPreferences` in `$XDG_CONFIG_HOME/servicedeck/preferences.json`.
It writes atomically and recovers field by field (an invalid key falls back to its default).
Window geometry and splitter sizes are saved on close.

`resources/theme.py` defines `DARK_PALETTE` and `LIGHT_PALETTE` tokens, builds a full
`QPalette` (so the OS palette doesn't bleed through), and loads `dark_theme.qss` or
`light_theme.qss`, rewriting resource URLs to package files. No compiled Qt resource module is
used.

## Testing

GUI tests use a session `qapp` fixture (`tests/unit/gui/conftest.py`) and need
`QT_QPA_PLATFORM=offscreen` without a display. See [Testing](../development/testing.md).
