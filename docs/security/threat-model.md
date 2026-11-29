# Threat model

This page lists what ServiceDeck protects, the threats considered, and how each is mitigated.
The mechanisms are described in the [security model](security-model.md).

## Assets

1. **Host integrity:** the ability to start, stop, enable, mask or reconfigure services on
   this computer and on managed hosts.
2. **Credentials:** account and sudo passwords, SSH private keys, the ServiceDeck login key.
3. **Trust state:** trusted host keys, `authorized_keys` entries on managed hosts.
4. **Audit trail:** a record of privileged actions.

## Trust boundaries

| Boundary | Enforced by |
|---|---|
| Other local users ↔ the user's backend | Socket permissions, `SO_PEERCRED` same-UID check |
| User ↔ system services (local) | systemd + Polkit |
| User ↔ root (local unit files, remote system services) | sudo (PAM) |
| This computer ↔ remote host | OpenSSH (host-key verification, public-key auth) |
| Remote account ↔ remote system services | Remote systemd + Polkit, or sudo |

## Threats and mitigations

| Threat | Risk | Mitigation |
|---|---|---|
| **Network attacker reaches the API** | High | The backend listens on a per-user Unix socket by default. TCP is opt-in for development, defaults to `127.0.0.1`, and logs a warning for other hosts. Remote hosts open no port; everything uses SSH. |
| **Another local user drives someone's backend** | High | Socket `0600` in a `0700` directory owned by the user; connections from other UIDs are closed (`SO_PEERCRED`). |
| **A process running as the user abuses the API** | Medium | It gains nothing it couldn't already do: systemd and Polkit judge the same UID, and sudo still needs the password unless sudoers lets the account run without one. An open administrator session is an exception for its lifetime, which is bounded by the idle timeout locally and by the connection remotely, and visible as **Admin Active**. |
| **Arbitrary command execution as root** | Critical | No command or shell endpoints. Only typed operations on validated unit names. The root agent exposes the same typed methods. |
| **Path traversal or writes outside unit directories** | High | Writes only to the scope's writable unit directory; drop-in names must be plain `*.conf`; atomic writes. |
| **A bad unit edit breaks a service** | Medium | Syntax check before writing; `LoadState` check after `daemon-reload` with automatic rollback; vendor files are never modified, and Revert restores them. |
| **Password capture or leakage** | High | Passwords are `SecretStr`, used once (one SSH login, or one sudo prompt over the encrypted channel), and never stored, logged or included in errors. Polkit prompts come from the desktop agent, so ServiceDeck never sees those passwords. A wrong sudo password ends the attempt rather than retrying. |
| **Theft of the ServiceDeck login key** | High | `0600` in a `0700` directory; installed with `restrict` (no forwarding, no PTY); per-host revocation by deleting the `servicedeck@<host>` line; a stolen key still can't get root without the sudo password. |
| **Man-in-the-middle on SSH** | High | Host keys verified on every connection. New keys are trusted only after fingerprint confirmation and a re-check against that fingerprint; changed keys fail closed and are never replaced automatically. |
| **Malicious or compromised remote host** | Medium | The remote host only receives requests and returns data. ServiceDeck sends it no secrets beyond the login (and, if elevating, the sudo password for *that* host), and agent forwarding is disabled. Responses are parsed as framed JSON, never executed. |
| **Abuse of the remote root agent** | High | Starts only after explicit sudo authorization; must report UID 0; tied to one SSH connection; same typed methods only; ends on drop or disconnect; logged as `EVENT=remote_elevation`. |
| **Orphaned remote processes** | Low | The agent sets `PR_SET_PDEATHSIG` and exits when the SSH session or its input ends. In bundled mode nothing is written to the remote disk. |
| **Backend accidentally run as root** | High | Packaged as a user unit; the backend warns at startup when running as UID 0. |
| **Tampered packages or updates** | High | The APT repository is signed with a dedicated key (`InRelease`, `Release.gpg`, SHA-512), pinned with `Signed-By=` in the installed sources file. Release builds run in CI from tagged commits, with hash-locked dependencies and a checksum-pinned Python runtime. |
| **Silent privilege grants** | High | ServiceDeck installs no Polkit rules, sudoers entries or setuid helpers. Its only persistent change on a managed host is the `authorized_keys` line, added after the user entered the account password. |

## Residual risks

- **Unattended key.** The dedicated login key has no passphrase. Anyone who can read the
  user's files (the user, root, backups) can use it to log in as that account on managed
  hosts. Use your own passphrase-protected key with an ssh-agent (`--key`) if that matters.
- **Open administrator sessions.** While a session is open, any process running as the user
  can use it through the API. Drop sessions when you're done, and keep the local idle timeout
  short on shared machines.
- **TCP development mode** has no access control. Don't use it on multi-user machines.
- **Remote journal access** depends on the remote account's groups (`systemd-journal`, `adm`)
  unless elevated.

## Non-goals

- Protecting against root or the user themself on the local machine.
- Acting as a remote shell, an authentication provider, or an account manager.
- Exposing the backend to a network, or serving multiple users from one backend.
