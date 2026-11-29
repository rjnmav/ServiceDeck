# Getting started

This page explains the parts of ServiceDeck you'll meet, then walks through your first tasks
in the desktop app and on the command line. It assumes ServiceDeck is
[installed](installation.md).

## Concepts

### The app and the background service

ServiceDeck has two parts:

- **Clients:** the desktop app (`servicedeck gui`) and the command line (`servicedeck list`,
  `servicedeck restart`, …).
- **The backend:** a small background service that talks to systemd and to your servers.
  The clients talk to it.

The backend:
- runs **as you**, never as root, one copy per user;
- listens only on a private socket, `/run/user/<uid>/servicedeck/api.sock`, that no other user
  can connect to;
- is started automatically the first time a client needs it (systemd socket activation) and
  keeps running for your session.

You normally never start it yourself.

### Scope: user and system services

systemd runs two kinds of service managers, and ServiceDeck shows one of them at a time:

| Scope | What it contains | Who may change it |
|---|---|---|
| **User** | Services of your own user manager (`systemctl --user`): PipeWire, desktop helpers, your own units in `~/.config/systemd/user/` | You, without a password |
| **System** | The machine's services (`systemctl`): sshd, nginx, databases, … | Administrators. ServiceDeck asks for authorization when an action needs it. |

Reading system services (listing, status, logs, unit files) usually needs no password.
Starting, stopping, enabling and editing them does.

### How administrator rights are obtained

ServiceDeck never runs as root. When an action needs privileges, it uses the standard
mechanism for that situation:

- **Starting, stopping, enabling … a local system service:** systemd asks **Polkit**, which
  shows your desktop's normal password dialog. ServiceDeck never sees that password.
- **Editing or creating a local system unit file:** ServiceDeck asks for your **sudo**
  password and starts a short-lived administrator session. It ends after 15 minutes without
  use, or when you click **Admin Active ✕**.
- **System services on a remote host:** ServiceDeck asks for your sudo password on that host
  (or uses passwordless sudo). The session lasts until you disconnect or drop it.

Passwords are used once and never stored. See the [security model](../security/security-model.md).

### Hosts

**Local System** is this computer. You can add remote Linux hosts reached over SSH. Every
view and command works the same on them. See [Remote hosts](remote-hosts.md).

## First steps in the desktop app

1. Open **ServiceDeck** from your applications menu (or run `servicedeck gui`).
2. The window shows **User** services of **Local System**. Use the search box (Ctrl+F) or the
   **All / Active / Failed / Inactive** chips to narrow the list.
3. Click a service to open the inspector on the right. It shows live resources and health,
   the **Logs** tab, and the **Unit File** tab.
4. Use **Start**, **Restart** and **Stop** in the inspector, or right-click a row for more
   actions.
5. Switch the **Scope** toggle in the sidebar to **System** to see the machine's services.
6. Check **Notify me if this service fails** on a service you care about to get a desktop
   notification when it fails.

The [desktop app guide](desktop-app.md) describes every part of the window.

## First steps on the command line

```bash
servicedeck list                            # user services
servicedeck list --system --failed          # failed system services
servicedeck status ssh --system             # state, health, resources, recent logs
servicedeck restart ssh --system            # Polkit asks for authorization if needed
servicedeck logs ssh --system -f            # follow the journal; Ctrl-C to stop
servicedeck list --json | jq '.[].name'     # machine-readable output
```

Commands use the **user** scope unless you pass `--system`, whatever the desktop app last
showed. The [command-line guide](command-line.md) covers scripting, exit statuses and remote
hosts.

## Next steps

- [Add a remote host](remote-hosts.md)
- [Change a service's configuration with a drop-in override](unit-files.md)
- [Look up every command and option](../reference/cli.md)
