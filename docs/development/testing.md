# Testing

The test suite uses pytest with pytest-asyncio (`asyncio_mode = "auto"`). Unit tests run
without systemd, SSH, a network or a display. A small set of integration tests use the real
D-Bus and skip themselves when it isn't available.

## Running

```bash
pip install -e ".[dev]"
pytest -v                                         # everything
pytest tests/unit                                 # unit tests only
pytest tests/unit/test_protocol.py                # one file
pytest tests/unit/test_protocol.py::test_name -v  # one test
pytest -k elevation                               # by keyword
QT_QPA_PLATFORM=offscreen pytest                  # headless (CI does this)
```

Without a display, set `QT_QPA_PLATFORM=offscreen`, otherwise Qt aborts when the GUI tests
create the application. The `qapp` fixture's `--platform` argument doesn't help, because
Qt treats `argv[0]` as the program name.

pytest is configured in `pyproject.toml`: `testpaths = ["tests"]`, `pythonpath = ["src", "."]`,
function-scoped event loops.

## Layout

```
tests/
├── conftest.py              FakeSystemdAdapter, app/client fixtures
├── unit/
│   ├── conftest.py          isolates ~/.config, SSH state and the network (autouse)
│   ├── api_client/          sync/async clients, streaming, exceptions, remote client
│   ├── backend/
│   │   ├── api/             routes: services, overrides, scope, health, daemon, streams, remote, security handlers
│   │   ├── config/          settings
│   │   ├── core/            ServiceManager, LocalAdminSession
│   │   ├── infrastructure/  D-Bus adapter, live watch, health, unit overrides
│   │   ├── models/          service model, unit syntax checker
│   │   └── test_listen.py, test_polkit_error_handling.py, test_security_*.py
│   ├── gui/                 conftest (qapp), models, filters, live updates, onboarding, watch monitor, preferences, …
│   └── test_*.py            CLI, protocol, agent bundle, dispatcher, transport, remote manager, elevation, streams, …
└── integration/
    ├── test_dbus_live.py, test_api_live.py   real D-Bus (skipped without a bus)
    ├── test_key_setup_live.py                in-process asyncssh server: TOFU, key setup, bundled agent
    └── test_remote_agent.py                  spawns servicedeck-remote over stdio
```

## Fixtures and fakes

### `FakeSystemdAdapter` (`tests/conftest.py`)

An in-memory systemd implementing the adapter interface, with user services (for example
`pipewire`, `plasma-runner`) and system services (`ssh`, `nginx`, `broken`). Knobs simulate
failures:

| Attribute | Effect |
|---|---|
| `denied_operations` | Raise an authorization error for these operations |
| `failing_operations` | Raise an operation error |
| `healthy_scopes` | Scopes reported healthy by `is_healthy` |
| `stream_error` | Make streams fail |
| `bad_setting_marker` (`"BadSetting="`) | An override containing it is rejected and rolled back, like systemd's `bad-setting` |
| `watch_events`, `followed_logs` | Scripted events for live-update and log-follow tests |

Drop-ins, logs, resources and restart counts are faked too.

### App fixtures

- `fake_adapter`, `service_manager`: the fake and a `ServiceManager` around it.
- `test_settings`: `Settings` for tests.
- `app`: `create_app(settings, service_manager=...)`. Injecting the manager makes the lifespan
  skip the real D-Bus connections.
- `client`: an async `httpx.AsyncClient` on `ASGITransport(app)`, for route tests.

To test a route with a fake remote manager or local admin session, pass `remote_manager=` or
`local_admin=` to `create_app`.

### Isolation (`tests/unit/conftest.py`)

An autouse fixture redirects ServiceDeck's `known_hosts`, the OpenSSH `known_hosts` path,
the key directory and the GUI preferences path into `tmp_path`, and replaces
`asyncssh.get_server_host_key` with a function that raises. So no unit test can read or
write your real `~/.config` or `~/.ssh`, or touch the network.

### GUI (`tests/unit/gui/conftest.py`)

A session-scoped `qapp` fixture creates the `QApplication`. Tests drive widgets directly and
replace the client with stubs. Wait for background workers by looping on
`qapp.processEvents()` until a condition holds, rather than with fixed sleeps.

## Tests that guard architecture rules

| Test | Guards |
|---|---|
| `tests/unit/test_agent_bundle.py` | The agent bundle builds and runs under `python -I -S`: the agent imports only stdlib + `dbus_fast`, and `AGENT_SERVICEDECK_PATHS` is complete |
| `tests/unit/backend/test_listen.py` | Socket permissions, stale-socket handling, the same-UID check |
| `tests/unit/backend/api/test_security_handlers.py`, `tests/unit/backend/test_security_exceptions.py` | Exception → status mapping and error bodies |
| `tests/unit/test_ssh_onboarding.py` | TOFU decisions and that passwords never reach logs or details |

## Writing tests

- Put a test next to the code it covers, mirroring the `src/servicedeck` layout under
  `tests/unit`.
- Use `FakeSystemdAdapter` and `create_app` injection instead of mocking deep internals.
- Async tests are plain `async def` functions (auto mode).
- A new exception type needs a test for its HTTP status. A new agent method needs dispatcher
  and remote-manager tests.
- Never depend on the real `~/.config`, the network, or a running systemd in `tests/unit`.
  Put such tests in `tests/integration`, skipped when the resource is missing.

## Packaging tests

`packaging/tests/install-test.sh` checks the built `.deb` in clean containers. See
[Packaging](packaging.md#install-tests).
