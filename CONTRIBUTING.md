# Contributing to ServiceDeck

Thank you for helping improve ServiceDeck. This guide covers setting up a development
environment, running the tests, and the rules the codebase relies on. For how the pieces fit
together, read the [architecture overview](docs/architecture/overview.md) first.

## Development setup

You need Linux with systemd and D-Bus, Python 3.12 or newer, and git. Docker is needed only
to build the `.deb`.

```bash
git clone https://github.com/rjnmav/ServiceDeck.git
cd ServiceDeck
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

This installs the four commands (`servicedeck`, `servicedeck-backend`, `servicedeck-gui`,
`servicedeck-remote`) in editable mode, plus pytest, pytest-asyncio and ruff.

### Running from source

```bash
servicedeck backend                 # API on the per-user socket
servicedeck gui                     # finds the backend, or starts one itself
servicedeck list                    # CLI against the same backend
```

For API work, run the backend on TCP to get the interactive documentation:

```bash
servicedeck backend --port 8000 --log-level debug
# http://127.0.0.1:8000/docs (Swagger UI) and /redoc
servicedeck gui --url http://127.0.0.1:8000
```

TCP mode has no per-user access control. Use it only on a machine you trust.

If the `.deb` is installed too, its socket-activated backend already owns the default socket.
Stop it (`systemctl --user stop servicedeck.socket servicedeck.service`) or point your
development backend elsewhere with `--uds` or `--port`.

## Tests and linting

```bash
pytest -v                                         # full suite
pytest tests/unit                                 # unit tests only
pytest tests/unit/test_protocol.py::test_name -v  # a single test
QT_QPA_PLATFORM=offscreen pytest tests/unit/gui   # GUI tests without a display

ruff check src tests packaging
ruff format --check src tests packaging           # or: ruff format src tests packaging
```

- Unit tests use an in-memory fake systemd and never touch the real `~/.config`, SSH or
  the network.
- Integration tests in `tests/integration/` use the real D-Bus and skip themselves when a bus
  isn't available.
- Without a display, set `QT_QPA_PLATFORM=offscreen`, otherwise Qt aborts.

See [docs/development/testing.md](docs/development/testing.md) for the fixtures and how to
add tests. CI runs the same lint and test commands on every tagged release and on pull
requests that change packaging.

## Project layout

```
src/servicedeck/
  cli.py, cli_services.py   the `servicedeck` command
  app_info.py               app id, version, default socket and backend URL
  backend/                  FastAPI backend
    api/routes/             HTTP routes (all under /api)
    app/application.py      create_app(): app factory and exception→HTTP mapping
    core/                   ServiceManager, RemoteManager, LocalAdminSession, security log
    infrastructure/dbus/    systemd D-Bus adapter and bus connections
    models/                 domain models, unit-file models, unit syntax checker
    remote/                 SSH transport, agent bundle, TOFU, key setup, sudo agent
    listen.py               per-user socket, socket activation, same-UID check
  remote/                   wire protocol shared by backend and agent
  remote_agent/             the agent that runs on remote hosts (stdio)
  api_client/               sync and async HTTP clients and models used by the GUI and CLI
  gui/                      PySide6 desktop app
tests/unit, tests/integration
packaging/                  .deb build, systemd units, desktop files, APT repository
docs/                       this documentation
```

## Rules the code depends on

These rules aren't obvious from a single file, but breaking one breaks a feature or a
release.

- **systemd is reached over D-Bus only.** Don't add `systemctl` or other subprocesses for
  service operations. The one exception is `journalctl` for logs.
- **The remote agent stays stdlib + `dbus_fast`.** It is shipped to remote hosts as source and
  run with the remote `python3` (3.10+). It must not import pydantic, FastAPI, PySide6,
  asyncssh or httpx, even indirectly. A new module the agent imports must be added to
  `AGENT_SERVICEDECK_PATHS` in `backend/remote/bundle.py`. `tests/unit/test_agent_bundle.py`
  checks this by running the bundle under `python -I -S`. That is why D-Bus code takes
  `DbusSettingsLike` instead of the pydantic `Settings`.
- **New exceptions need an HTTP mapping.** Domain exceptions live in `backend/exceptions.py`
  and are mapped to status codes in one place, the handlers in `create_app`. A new exception
  that can cross the SSH protocol also needs an error code in the agent dispatcher and a
  mapping back in `backend/remote/errors.py`.
- **No Qt in the parser modules.** `cli.build_parser`, `gui/args.py` and
  `backend/main.build_parser` are imported at package build time to generate man pages and
  shell completions, where Qt isn't available.
- **The GUI never calls the backend on the Qt thread.** Use `gui/workers/service_worker`
  (`run_async_task`) for calls and `gui/workers/stream_worker.StreamWorker` for long-lived
  streams.
- **Passwords never reach logs, exception details or disk.** Take them as `SecretStr`, use
  them once, drop them.
- **Only the scope's writable directory is written.** That is `~/.config/systemd/user` or
  `/etc/systemd/system`. Writes are atomic and followed by `daemon-reload` and a load check.
- **The app id `io.github.rjnmav.ServiceDeck` never changes.** The version lives only in
  `src/servicedeck/__init__.py`.

## Making a change

1. Branch from `main`: `feat/<topic>`, `fix/<topic>`, `docs/<topic>`, `ci/<topic>`.
2. Keep changes focused. Add or update tests with the behaviour change.
3. Update the documentation in `docs/` when user-visible behaviour, flags, routes, settings
   or paths change.
4. Make sure `pytest`, `ruff check` and `ruff format --check` pass.
5. Write [Conventional Commits](https://www.conventionalcommits.org/) messages, with an
   optional scope: `feat(remote): ...`, `fix(gui): ...`, `docs: ...`, `ci: ...`, `chore: ...`.
6. Open a pull request against `main` describing what changed, why, and how you tested it.
   Include screenshots for GUI changes.

If you change packaging, build and install-test the package locally (needs Docker):

```bash
packaging/build-deb.sh --test
```

See [docs/development/packaging.md](docs/development/packaging.md) and
[docs/development/releasing.md](docs/development/releasing.md).

## Reporting bugs

Open an issue at <https://github.com/rjnmav/ServiceDeck/issues> with:
- your distribution and ServiceDeck version (`servicedeck --version`);
- whether the problem is local or on a remote host;
- what you did, what you expected and what happened;
- the backend log: `journalctl --user -u servicedeck`, or the output of
  `servicedeck backend --log-level debug`.

Remove host names, user names and other private details you don't want to publish. Report
security problems privately to the maintainer rather than in a public issue.

## License

By contributing you agree that your contributions are licensed under the
[GPL-3.0-or-later](LICENSE), the project's license.
