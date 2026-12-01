# Design decisions

This page records the main architectural decisions, the alternatives that were considered,
and why they were rejected. Read it before proposing a change to one of these areas.

## 1. Talk to systemd over D-Bus, not `systemctl`

**Decision.** All service operations are typed D-Bus calls to `org.freedesktop.systemd1`
using the asynchronous `dbus-fast` library. The only subprocess is `journalctl`, for logs.

**Why.**
- Structured results and errors (`NoSuchUnit`, `InteractiveAuthorizationRequired`) instead of
  parsing text output.
- Change signals for live updates, which `systemctl` can't provide.
- Polkit authorization applies to the caller's D-Bus identity exactly as for `systemctl`, with
  interactive prompts through `ALLOW_INTERACTIVE_AUTHORIZATION`.
- No shell, so no command injection. The API only accepts validated unit names.
- `dbus-fast` is pure Python, so the remote agent can carry it.

## 2. One unprivileged backend per user, on a private Unix socket

**Decision.** The backend runs as the desktop user, started by systemd socket activation, and
listens on `$XDG_RUNTIME_DIR/servicedeck/api.sock` (`0600`, directory `0700`) with an
`SO_PEERCRED` same-UID check. TCP is used only when asked for explicitly, for development.

**Rejected.**
- *A shared system daemon on `127.0.0.1:8000`* (the original design). Any local user could
  reach it, it had no per-user identity, and it would have needed its own authentication.
- *A root daemon.* That would make ServiceDeck a privilege boundary that it would have to
  defend itself, instead of relying on Polkit and sudo.

**Consequences.** The API needs no authentication of its own: the kernel identifies the
caller, and systemd and Polkit judge the caller's real UID.

## 3. Remote access: an SSH-launched agent over stdio

**Decision.** For a remote host, the local backend opens SSH and starts the ServiceDeck agent
as a process. They exchange framed JSON over stdin/stdout. The agent runs as the SSH user and
reuses `ServiceManager` and the D-Bus adapter.

| Option | Verdict |
|---|---|
| **A. SSH-launched agent over stdio** | **Chosen.** Keeps the real remote UID as the D-Bus caller, opens no remote port, runs no persistent remote daemon, and ends with the SSH session. One SSH connection carries everything. |
| B. SSH tunnel to a remote FastAPI server | Rejected. The remote API would run as a service account rather than the SSH user, have no authentication of its own, and be reachable by every local process on the remote host. |
| C. A third-party remote-administration bridge | Rejected as a dependency: a much larger, general-purpose, root-capable API than typed service operations need. |
| D. Remote root daemon, or running `systemctl` over SSH | Rejected. A broad root command interface, loses the identity boundary and typed operations. |

The protocol uses length-prefixed framing (`<length>\n<json>\n`) with strict separation of
stdout (frames only) and stderr (logs).

## 4. Nothing installed on remote hosts (bundled agent)

**Decision.** By default (`agent_mode="bundled"`) the backend streams the agent's sources and
pure-Python `dbus_fast` (about 75 KB compressed) to a tiny `python3 -c` loader and runs it
from memory.

**Why.** Managing a server shouldn't require installing software on it first. The agent
always matches the local version, so there's no protocol version skew, and nothing is left
behind. `installed` and `auto` modes remain for hosts that prefer an installed agent.

**Cost.** The agent's import graph must stay stdlib + `dbus_fast`, enforced by a test that
runs the bundle under `python -I -S`. Remote hosts need Python 3.10+.
The bundled `dbus_fast` runs on the remote's own `python3`, so it is capped below 5.1
(which needs 3.11 for `asyncio.timeout`) for as long as 3.10 is supported: Ubuntu 22.04
ships 3.10. Tests check dbus-fast's `Requires-Python` and scan the bundled sources for newer
APIs, and the stage-1 loader raises its version check to dbus-fast's floor if the two drift.

## 5. Remote administrator access through a sudo root agent, not Polkit forwarding

**Decision.** To change system services on a remote host, the backend starts a second copy
of the agent as root through `sudo -S` on the existing SSH connection, answers the password
prompt once, and sends system-scope calls to it while elevated.

**Rejected: forwarding Polkit prompts to the client.** An earlier design relayed Polkit
authentication challenges over the protocol (the unused `auth_challenge`/`auth_response`
messages are left over from it). It doesn't work well over SSH. systemd's `manage-units`
action is `auth_admin` for inactive sessions, and an SSH session is never "active", so every
single start, stop or enable would prompt again, with no caching. It would also need a
custom Polkit agent on the remote host.

**Rejected: persistent Polkit rules or pairing.** Having administrators install Polkit rules
granting `manage-units`/`manage-unit-files` to an account (with a pairing workflow) worked
without prompts. But it needed manual setup on every host, and `manage-unit-files` can't be
scoped per unit, so it grants broad rights permanently.

**Why sudo.** It's already how administrators authorize root on Linux servers. It's checked by
PAM (lockout and auditing apply), works with `NOPASSWD`, is scoped to one connection, and
ends on disconnect.

## 6. Local unit-file writes through the same root agent

**Decision.** systemd's D-Bus API cannot write unit files, and the backend is unprivileged.
Writes to `/etc/systemd/system` therefore go through `LocalAdminSession`, which runs the
same sudo handshake as the remote root agent on a local subprocess. The session times out
when idle (15 min by default). Lifecycle operations keep using Polkit.

**Rejected.** A setuid helper or a custom privileged D-Bus service would be a new privileged
component to audit and package. Running the whole backend as root was ruled out by
decision 2.

## 7. Trust on first use, with a dedicated restricted key

**Decision.** ServiceDeck verifies SSH host keys itself (TOFU). It reads
`~/.ssh/known_hosts` but writes only its own `known_hosts`, and fails closed on a changed key.
For login it installs a dedicated ed25519 key with the OpenSSH `restrict` option after one
password login, then verifies a key-only login.

**Why.** Users shouldn't need `ssh` and `ssh-copy-id` beforehand, but trust decisions stay
explicit (fingerprint confirmation), and ServiceDeck never modifies the user's own SSH files.
The key has no passphrase so the backend can reconnect unattended. `restrict` limits a stolen
copy to command execution as that user, without forwarding. Revoking is one line in
`authorized_keys`.

## 8. Drop-in overrides with automatic rollback

**Decision.** Existing units are changed only through drop-ins in the scope's writable
directory, like `systemctl edit`. Each write is validated, applied atomically, followed by
`daemon-reload` and a `LoadState` check, and rolled back if systemd rejects it.

**Why.** Vendor files stay pristine, so package upgrades still apply and **Revert** is
trivial. The rollback makes a typo unable to leave a unit unloadable. The syntax checker is
stdlib-only, so the backend, agent, CLI and GUI all share it.

## 9. Live updates as Server-Sent Events

**Decision.** Change streams are async iterators whose first item means "ready", served as
SSE with keepalives. The first item is awaited inside the route, so setup failures return
normal HTTP errors.

**Why.** SSE runs over plain HTTP on the Unix socket, needs no extra dependency on either
side, and fits one-directional streams. Priming the stream keeps error handling in the same
exception handlers as every other route.

## 10. A self-contained `.deb` with its own Python

**Decision.** The package bundles python-build-standalone 3.12 and hash-locked dependencies
in `/usr/lib/servicedeck`, built on Ubuntu 22.04 (the oldest supported release).

**Why.** Ubuntu 22.04 and Debian 12 ship older Pythons and lack the needed PySide6, so
depending on distribution packages would rule out the supported releases. One build runs on
every supported release, and the install test checks that in clean containers.
