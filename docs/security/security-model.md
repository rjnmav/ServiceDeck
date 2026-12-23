# Security model

ServiceDeck manages system services, so it sits next to the machine's most sensitive
controls. Its design principle is to **add no new privilege boundary of its own**. The
backend runs as the user, the operating system identifies every caller, and every privileged
action is authorized by an existing Linux mechanism: Polkit, sudo or OpenSSH. This page
describes how that works. The [threat model](threat-model.md) lists threats and mitigations.

## Summary

| Area | Mechanism |
|---|---|
| Who can use the API | Per-user Unix socket (`0600`, directory `0700`) and an `SO_PEERCRED` same-UID check |
| Local service lifecycle (start, stop, enable, …) | systemd + **Polkit**, judged on the user's real UID; prompts come from the desktop's Polkit agent |
| Local system unit-file writes | **sudo** root helper (`LocalAdminSession`), password used once, idle timeout |
| Remote host access | **OpenSSH**: host-key TOFU, public-key login with a dedicated `restrict` key |
| Remote system services | **sudo** root agent per SSH connection |
| Credentials | Passwords used once, never stored or logged; no private keys leave the machine |
| Operations exposed | Typed, validated systemd operations only; no shell or command execution |
| Audit | `servicedeck.security` log events |

## The backend runs unprivileged

The backend runs as the logged-in user, never as root. The packaged `servicedeck.service` is
a systemd **user** unit. At startup the backend logs a warning if it runs as UID 0, or if it's
configured to listen on a non-loopback TCP address.

The user unit deliberately sets no `NoNewPrivileges=` or seccomp-based hardening. In a user
unit those imply `no_new_privs`, which would stop the in-app sudo from working.

## Access to the API

The API has no authentication of its own, by design. The kernel identifies the caller:

- The socket is `$XDG_RUNTIME_DIR/servicedeck/api.sock`, mode `0600`, in a `0700` directory
  that must be owned by the user.
- On every connection the backend reads the peer credentials (`SO_PEERCRED`) and closes the
  connection unless the peer is the same UID (or root). This also protects a socket passed
  in by systemd.
- So the API can only be used by processes that already run as that user, which could
  equally run `systemctl` themselves. The API grants them no extra rights.

TCP mode (`--host`/`--port`) has no peer check, and any local process can connect. It's for
development only. A non-loopback host triggers a warning, and the backend must never be
exposed to a network.

## Local authorization: Polkit

For local services, ServiceDeck calls systemd over D-Bus as the user. systemd asks Polkit to
authorize the call for that UID:

| Polkit action | Used for |
|---|---|
| `org.freedesktop.systemd1.manage-units` | `StartUnit`, `StopUnit`, `RestartUnit`, `ReloadUnit` (details include `unit` and `verb`) |
| `org.freedesktop.systemd1.manage-unit-files` | `EnableUnitFiles`, `DisableUnitFiles`, mask, unmask |
| `org.freedesktop.systemd1.reload-daemon` | `Reload` (daemon-reload) |

- Calls carry `ALLOW_INTERACTIVE_AUTHORIZATION` (setting
  `SERVICEDECK_ALLOW_INTERACTIVE_AUTHORIZATION`, default on), so Polkit may ask the desktop's
  authentication agent to show its password dialog. **ServiceDeck never sees that password.**
- User-scope services belong to the user's own manager and need no authorization.
- Without a Polkit agent (a text console, an SSH session), systemd returns
  `InteractiveAuthorizationRequired`. ServiceDeck fails fast with `PolkitAgentUnavailable`
  (403) and an actionable message, instead of hanging on an invisible prompt.
- A refusal becomes `AuthorizationDenied` (403).
- Administrators can pre-authorize accounts with ordinary Polkit rules; ServiceDeck needs no
  rules of its own.

## Administrator sessions through sudo

Two things can't be done through Polkit: writing unit files (systemd's D-Bus API has no call
for it) and changing system services over SSH (Polkit would prompt on every call, because an
SSH session is never "active"). For both, ServiceDeck starts a **root agent through
sudo**:

- It runs `sudo -k -S -p <marker> -- sh -c '<agent>'` (or `sudo -n` for passwordless sudo):
  locally as a subprocess (`LocalPrivilegedAgent`), or remotely on the existing SSH
  connection (`PrivilegedAgent`).
- ServiceDeck first tries `sudo -n`, which succeeds only when sudo needs no password (for
  example a `NOPASSWD` rule). Otherwise it asks the user, and the password attempt uses `-k`
  so sudo's cached credentials are ignored. The password is written once to sudo's stdin. sudo checks it through PAM, so the
  host's lockout, logging and policy apply. A second prompt means the password was wrong, and
  the attempt ends instead of retrying.
- The root agent must report UID 0. It exposes only the same typed methods as the normal
  agent, never a shell. Locally, it's used only for unit-file writes.
- **Lifetime:** a remote session lasts until the user drops it, disconnects, or the
  connection ends. A local session also ends after `SERVICEDECK_LOCAL_ADMIN_IDLE_TIMEOUT`
  (default 900 s) without a privileged write. A system-scope call is never silently retried
  without privileges.
- Requirements and limits: the account must be in sudoers, and `requiretty` blocks it (the
  agent has no terminal).

## Remote trust

Remote access is SSH only. The remote host runs no ServiceDeck daemon and opens no port.

1. **Host authentication (TOFU).** Every connection verifies the host key against
   `~/.ssh/known_hosts` (read-only) and `~/.config/servicedeck/known_hosts`. An unknown host
   is trusted only after the user confirms its SHA-256 fingerprint. The key is fetched again
   and compared with that fingerprint before it's saved. A changed key fails closed
   (`RemoteHostKeyChangedError`) and is never replaced automatically.
2. **User authentication.** Public-key only, with agent forwarding disabled. On first
   connection the user enters the account password once. ServiceDeck uses it for a single
   login that appends its public key to `~/.ssh/authorized_keys`, then verifies a key-only
   login and drops the password.
3. **The ServiceDeck key** (`~/.config/servicedeck/ssh/id_ed25519`) has no passphrase so the
   backend can reconnect unattended. It's protected by `0600` permissions in a `0700`
   directory, and installed with `restrict` (no port, agent or X11 forwarding, no PTY). A
   user-chosen key is installed without `restrict`.
4. **Identity.** The agent runs as the SSH user, and remote systemd and Polkit judge that
   user's UID, exactly as for a local login. The remote agent dies with its SSH session
   (`PR_SET_PDEATHSIG`).
5. **Revocation** is authoritative on the remote host: delete the `servicedeck@<host>` line
   from `authorized_keys`. Removing the device in ServiceDeck only forgets it locally.

## Credentials

- Passwords (SSH key setup, sudo) are received as `SecretStr`, used once and discarded. They
  are never written to settings, device files, logs or error details.
- `remote-devices.json` holds connection metadata only (`0600`). It stores a key *path*,
  never key material.
- Private keys never leave the machine, and SSH agent forwarding is off.
- Unit tests isolate `~/.config` and the network so tests can't touch real credentials.

## What the API exposes

- Only typed operations on validated unit names (letters, digits, `@`, `_`, `.`, `-`;
  supported suffixes `.service`, `.timer`, `.socket`, `.target` are preserved, and bare names
  default to `.service`). There is no endpoint that runs commands, and none will be added.
- Unit-file writes go only to `~/.config/systemd/user` or `/etc/systemd/system`, with
  validated drop-in names (no path traversal), atomic writes and a load check with rollback.
- Error responses never include tracebacks.

## Audit log

Security-relevant events are written to the `servicedeck.security` logger, which the systemd
user unit sends to the journal (`journalctl --user -u servicedeck | grep EVENT=`):

| Event | Recorded |
|---|---|
| `EVENT=service_operation` | Operation, service, scope, outcome, caller (including unit-file create, edit, revert) |
| `EVENT=authorization_denied` | Operation, service, scope, reason |
| `EVENT=polkit_agent_unavailable` | Operation, service, scope |
| `EVENT=scope_change` | Old and new default scope |
| `EVENT=remote_elevation` | Outcome (granted, denied, dropped), device, host, reason |
| `EVENT=local_elevation` | Outcome, reason |

Passwords never appear in these events.

## Non-goals

- ServiceDeck is **not a remote shell** and will never offer command execution.
- It is **not an authentication provider**. Identity is OpenSSH's and the kernel's;
  authorization is Polkit's and sudo's.
- It **doesn't manage accounts or permissions**. Who may administer a host stays in sudoers,
  Polkit rules and `authorized_keys`.
- It isn't designed for multi-user or network-exposed deployment of the backend.
