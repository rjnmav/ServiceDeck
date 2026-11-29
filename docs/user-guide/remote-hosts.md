# Remote hosts

ServiceDeck manages services on other Linux machines over SSH, with the same views and
commands as on this computer. Nothing has to be installed on the remote machine: on each
connection ServiceDeck streams a small agent over SSH and runs it from memory. This page
covers adding a host, the first connection, administrator access,
and revoking access.

## What a remote host needs

- Linux with systemd and D-Bus.
- An SSH server you can log in to.
- `python3` 3.10 or newer (no extra packages).
- To change **system** services: an account allowed to use `sudo`, without `requiretty`.

User services of the remote account can be managed without sudo.

## Adding a host

**Desktop app:** **Add Remote Host** in the sidebar (see
[the desktop app guide](desktop-app.md#adding-a-remote-host)).

**Command line:**

```bash
servicedeck remote add web1 192.168.1.50 --username alice
servicedeck remote add db1 db1.example.com -u admin --port 2222 --name "Database"
servicedeck remote list
servicedeck remote status web1         # show the saved settings
servicedeck remote remove web1
```

| Option | Meaning | Default |
|---|---|---|
| `ID` | Short identifier used with `--host` (for example `web1`) | required |
| `HOSTNAME` | Host name or IP address | required |
| `--port` | SSH port | 22 |
| `-u`, `--username` | Remote account | your SSH default (your local user name) |
| `-n`, `--name` | Display name | the ID |
| `-k`, `--key` | Private key to log in with | your ssh-agent and default `~/.ssh` keys; after `setup-key`, ServiceDeck's own key |
| `--agent-mode` | How the agent is started (see [below](#agent-modes)) | `bundled` |

Running `remote add` with an existing ID replaces that entry. Hosts are saved in
`~/.config/servicedeck/remote-devices.json`. No passwords or keys are stored there.

## First connection

You don't need to run `ssh` to accept the host key, or `ssh-copy-id` to install a key, first.
On the first connection ServiceDeck takes you through both:

```mermaid
sequenceDiagram
    actor You
    participant SD as ServiceDeck
    participant Host as Remote host
    SD->>Host: connect, read host key
    SD-->>You: unknown host, show SHA256 fingerprint
    You->>SD: trust (after comparing)
    SD->>Host: log in with key
    Host-->>SD: refused (no key installed yet)
    SD-->>You: ask for the account password
    You->>SD: password (used once)
    SD->>Host: log in with password, append public key to authorized_keys
    SD->>Host: log in again with the key only
    Host-->>SD: OK, later connections need no password
```

1. **Verify the host key.** ServiceDeck shows the host's key fingerprint. Compare it with the
   output of this command on the remote machine:
   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
   ```
   Trust it only if they match. Trusted keys are saved in `~/.config/servicedeck/known_hosts`.
   ServiceDeck also accepts keys already in your `~/.ssh/known_hosts`, but never writes to it.
2. **Enter the password once.** If key login doesn't work yet, ServiceDeck asks for the remote
   account's password. It's used for one SSH login, and never saved or logged.
3. **Key installed and checked.** ServiceDeck adds its public key to the remote
   `~/.ssh/authorized_keys`, then reconnects with the key alone to make sure it works.

In the desktop app this happens automatically from **Test Connection**, **Add & Connect** and
**Connect**. On the command line:

```bash
servicedeck remote setup-key web1
```

`setup-key` shows the fingerprint and asks `Trust this host key? [y/N]`, then asks for the
password (three attempts).

### Which key is installed

- **By default** ServiceDeck creates its own ed25519 key, `~/.config/servicedeck/ssh/id_ed25519`.
  It has no passphrase, so the backend can connect without an ssh-agent, and is protected by
  file permissions (`0600`). It is installed with the OpenSSH `restrict` option: no port, agent
  or X11 forwarding and no terminal. ServiceDeck needs none of these, so a stolen copy cannot
  open tunnels. Its comment is `servicedeck@<your computer>`.
- **To use your own key**, choose it as the host's key (`--key`, or **Private Key** in the
  dialog). ServiceDeck installs that key's `.pub` file instead, without `restrict`, so your
  normal `ssh` use keeps working. A key with a passphrase needs its `.pub` file next to it and
  must be loaded in your ssh-agent.

## Using a host

```bash
servicedeck list --host web1                 # user services of alice on web1
servicedeck list --host web1 --system        # system services
servicedeck status nginx --host web1 --system
servicedeck logs nginx --host web1 --system -f
```

In the desktop app, click the host in the sidebar. ServiceDeck connects automatically on the
first request, keeps the connection open, and reconnects once if it drops. Use **Disconnect**
in the host's menu to close it.

**User scope** on a remote host means the user manager of the account you log in as. It is
available while that user has a running user manager, which is normally the case during an
SSH session.

## Administrator access (system services)

Reading system services needs no special rights. To start, stop, enable or edit them on a
remote host, ServiceDeck uses `sudo`:

1. You change a system service. The remote systemd refuses: authorization required.
2. ServiceDeck tries passwordless sudo. If that isn't allowed, it asks for your sudo password
   on that host.
3. It starts a second copy of the agent as root through sudo, on the same SSH connection, and
   repeats the action.
4. From then on, system-scope requests for that host go to the root agent. User-scope requests
   keep using the normal agent.

The administrator session lasts until you click **Admin Active ✕**, disconnect, or the
connection drops. After that, the next system change asks again. A system request is never
silently retried as the normal user.

Requirements:
- the account may use sudo (for example, it's in the `sudo` or `wheel` group). `NOPASSWD`
  rules work without a prompt;
- sudoers must not set `requiretty` for the account, because the agent runs without a
  terminal.

The password answers one sudo prompt and is then dropped. A wrong password ends the attempt;
it's never retried automatically. sudo checks it through the host's PAM stack, so lockout and
audit rules still apply.

## Agent modes

| Mode | Behaviour |
|---|---|
| `bundled` (default) | Stream the agent (about 75 KB compressed) over SSH and run it from memory with the remote `python3`. Nothing is written to the remote disk, and the agent always matches your ServiceDeck version. |
| `installed` | Run `servicedeck-remote` from the remote `$PATH` (ServiceDeck installed there). |
| `auto` | Use an installed `servicedeck-remote` if one is found, otherwise `bundled`. |

With an installed agent, `servicedeck-remote --diagnose` on the remote machine prints its
identity and D-Bus connectivity, which helps debugging.

## Revoking access

- **On the remote machine** (authoritative): delete the line ending in `servicedeck@<your
  computer>` from `~/.ssh/authorized_keys`. Your own SSH keys are not affected. Later
  connections from ServiceDeck fail with an authentication error.
- **On this computer:** `servicedeck remote remove web1` (or **Remove Host**) deletes the saved
  entry and closes the connection. It doesn't remove the key from the server.
- **Forget a host key:** `ssh-keygen -R web1 -f ~/.config/servicedeck/known_hosts` (use
  `'[web1]:2222'` for a non-standard port).
- **Lost or leaked key:** remove its line on every server, then delete
  `~/.config/servicedeck/ssh/`. ServiceDeck creates a new key the next time you run
  `setup-key`.

## Troubleshooting

See [Troubleshooting: remote hosts](troubleshooting.md#remote-hosts).
