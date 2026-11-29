# ServiceDeck documentation

ServiceDeck manages and monitors systemd services on this computer and on remote Linux hosts
over SSH, through a desktop app, a command-line tool and a local REST API. Start with the
section that matches what you want to do.

## User guide

For anyone installing and using ServiceDeck.

| Page | Read it to |
|---|---|
| [Installation](user-guide/installation.md) | Install on Ubuntu/Debian or from source, see what is installed, uninstall |
| [Getting started](user-guide/getting-started.md) | Understand the moving parts and do the first tasks |
| [Desktop app](user-guide/desktop-app.md) | Learn every part of the window: hosts, scope, inspector, logs, notifications, preferences |
| [Command line](user-guide/command-line.md) | Manage services from a terminal and from scripts |
| [Remote hosts](user-guide/remote-hosts.md) | Add a server, trust its host key, set up key login, manage its system services |
| [Unit files](user-guide/unit-files.md) | View, override, revert and create unit files safely |
| [Troubleshooting](user-guide/troubleshooting.md) | Fix common problems |

## Reference

Exact behaviour for lookups and integrations.

| Page | Contents |
|---|---|
| [CLI reference](reference/cli.md) | Every command, option, default and exit status |
| [REST API](reference/rest-api.md) | Every endpoint, the streaming (SSE) format and error responses |
| [Configuration](reference/configuration.md) | Environment variables and settings |
| [Files and paths](reference/files-and-paths.md) | Everything ServiceDeck reads, writes and installs |
| [Remote protocol](reference/remote-protocol.md) | The wire protocol between the backend and the remote agent |

## Architecture

How ServiceDeck is built, for contributors and reviewers.

| Page | Contents |
|---|---|
| [Overview](architecture/overview.md) | Components, entry points and the request path |
| [Backend](architecture/backend.md) | Listening, the service core, D-Bus, unit-file writes, local administrator access |
| [Remote management](architecture/remote-management.md) | SSH transport, the in-memory agent, channel multiplexing, the root agent |
| [Live updates](architecture/live-updates.md) | Change watching, followed logs and Server-Sent Events |
| [Desktop app](architecture/gui.md) | GUI threading model, models, watch monitor, notifications |
| [Design decisions](architecture/design-decisions.md) | Why things are built the way they are, and what was rejected |

## Security

| Page | Contents |
|---|---|
| [Security model](security/security-model.md) | Privileges, authorization, trust, credentials and auditing |
| [Threat model](security/threat-model.md) | Assets, threats, mitigations and non-goals |

## Development

| Page | Contents |
|---|---|
| [Contributing](../CONTRIBUTING.md) | Setup, rules, and how to submit changes |
| [Testing](development/testing.md) | Test layout, fakes and fixtures |
| [Packaging](development/packaging.md) | How the `.deb` is built and tested |
| [Releasing](development/releasing.md) | The release pipeline and APT repository |
