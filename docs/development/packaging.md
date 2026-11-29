# Packaging

ServiceDeck ships as one `.deb` for Ubuntu 22.04+ and Debian 12+ on amd64. The package is
self-contained: it bundles its own Python 3.12 and hash-locked dependencies in
`/usr/lib/servicedeck`, so it doesn't depend on the distribution's Python or PySide6. This
page explains how it's built and tested. Releasing it is covered in
[Releasing](releasing.md).

## Building

```bash
packaging/build-deb.sh          # -> build/servicedeck_<version>-1_amd64.deb (needs Docker)
packaging/build-deb.sh --test   # ... and install-test it on every supported release
```

`build-deb.sh`:
1. runs `packaging/runtime/build-runtime.sh` inside an `ubuntu:22.04` container (the oldest
   supported release, so the bundled binaries run on every newer one), passing
   `SOURCE_DATE_EPOCH` (default: the last commit's time) for reproducible output and
   `SERVICEDECK_REPO_URL`;
2. packs the result with [nFPM](https://nfpm.goreleaser.com) (`goreleaser/nfpm`) using the
   generated `build/deb/nfpm.yaml`.

## Files

| File | Purpose |
|---|---|
| `packaging/build-deb.sh` | Build entry point (Docker) |
| `packaging/runtime/build-runtime.sh` | Builds the staged file tree |
| `packaging/runtime/requirements.lock` | Exact dependency versions with hashes |
| `packaging/runtime/trim_qt.py` | Removes unused Qt parts and verifies nothing still needs them |
| `packaging/nfpm.yaml` | Package metadata and dependencies (template) |
| `packaging/scripts/postinst`, `prerm`, `postrm` | Maintainer scripts |
| `packaging/linux/` | Desktop entry, AppStream metainfo, systemd user units |
| `packaging/tools/gen_docs.py` | Generates man pages and shell completions from the argparse parsers |
| `packaging/lintian-overrides` | Justified lintian overrides |
| `packaging/repo/publish.sh`, `servicedeck.sources.in`, `index.html` | APT repository publishing |
| `packaging/tests/install-test.sh` | Container install tests |

## What `build-runtime.sh` does

Inputs: `OUT` (default `build/deb`), `CACHE` (default `build/cache`), `SERVICEDECK_REPO_URL`
(default `https://rjnmav.github.io/ServiceDeck/apt`).

1. Downloads python-build-standalone CPython 3.12 (version, release tag and SHA-256 pinned in
   the script) and verifies the checksum.
2. Installs the dependencies with
   `pip install --require-hashes --only-binary=:all: -r requirements.lock`.
3. Builds and installs the ServiceDeck wheel.
4. Trims the runtime: `trim_qt.py` keeps only QtCore, QtGui, QtWidgets, QtSvg, QtSvgWidgets,
   QtDBus and QtNetwork and the `xcb`, `wayland`, `offscreen` and `minimal` platform plugins,
   then checks every remaining library with `ldd` and fails if something needed was removed.
   tkinter, the test suite, idlelib, pip and other unused parts are removed. No `.pyc` files
   are shipped.
5. Writes the launchers in `/usr/bin`: `exec /usr/lib/servicedeck/bin/python3 -I -m <module>`.
   `-I` isolates them from the user's environment and site-packages.
6. Installs the desktop entry, metainfo, the icon (SVG plus PNGs at 16–512 px rendered with
   `rsvg-convert`), the systemd user units and preset, man pages and bash/zsh completions.
7. Writes `copyright` (DEP-5) and `changelog.Debian.gz`.
8. If `packaging/repo/servicedeck-archive-keyring.gpg` exists (CI writes it from the signing
   key), adds the APT source and keyring as configuration files.
9. Checks that the `.py` sources the remote agent bundle needs are still present, and writes
   the nFPM definition.

> **Keep `.py` sources installed.** The remote agent bundle is built from the installed
> sources at run time. Removing them, or shipping only bytecode, breaks remote management.
> The modules imported to generate man pages (`cli.build_parser`, `gui/args.py`,
> `backend/main.build_parser`) must not import Qt.

## Package contents and behaviour

The installed files are listed in [Files and paths](../reference/files-and-paths.md#installed-by-the-package).

- **Depends:** `sudo`, `systemd`, `dbus`, `libc6 (>= 2.35)`, and the X11/xcb, Wayland, EGL/GL,
  fontconfig, freetype, GLib and xkbcommon libraries Qt needs. **Recommends:**
  `openssh-client`.
- **systemd user units:** `servicedeck.socket` (`ListenStream=%t/servicedeck/api.sock`,
  `SocketMode=0600`, `DirectoryMode=0700`, `RemoveOnStop=yes`) and `servicedeck.service`
  (`servicedeck-backend --systemd-socket`, `Restart=on-failure`). The service deliberately has
  no `NoNewPrivileges=`/seccomp options, which would break in-app sudo.
- **postinst:** byte-compiles the runtime (`compileall --invalidation-mode unchecked-hash`),
  runs `systemctl --global enable servicedeck.socket`, starts the socket for every logged-in
  user (UID ≥ 1000), restarts running backends on upgrade, and refreshes the desktop and icon
  caches.
- **prerm:** removes `__pycache__`; on removal, disables the socket globally and stops it for
  logged-in users.
- **postrm:** reloads user managers and refreshes caches.
- The APT source and keyring are configuration files: kept on `apt remove`, deleted on
  `apt purge`.

## App identity

The app ID `io.github.rjnmav.ServiceDeck` (`app_info.APP_ID`) names the desktop file, icon,
metainfo and notifications, and is set as the Qt desktop file name. **It must never change
after a release.** The version lives only in `src/servicedeck/__init__.py`.

## Install tests

```bash
packaging/tests/install-test.sh build/servicedeck_*.deb                 # all default images
packaging/tests/install-test.sh build/servicedeck_*.deb ubuntu:24.04    # one image
```

Default images: `ubuntu:22.04`, `ubuntu:24.04`, `debian:12`, `debian:13`. In each clean
container the script checks that:
1. `apt install` succeeds;
2. `servicedeck --version` works and the expected files are present (including man pages);
3. the socket is enabled globally;
4. postinst created bytecode;
5. the Qt platform plugins find all their system libraries (`ldd`);
6. the backend starts on the per-user socket and the client gets `health` over `unix:`;
7. another user is refused;
8. the remote agent bundle builds and runs;
9. a headless `MainWindow` starts (`QT_QPA_PLATFORM=offscreen`);
10. `apt remove` leaves nothing behind and disables the socket.

CI also runs `lintian --fail-on error,warning` on Debian 13 and validates the desktop file
and metainfo (`desktop-file-validate`, `appstreamcli validate`).

## Updating dependencies

```bash
uv pip compile pyproject.toml --upgrade --generate-hashes --python-version 3.12 \
    --python-platform x86_64-manylinux_2_35 --no-header -o packaging/runtime/requirements.lock
packaging/build-deb.sh --test
```

`x86_64-manylinux_2_35` matches Ubuntu 22.04's glibc.

## Updating the bundled Python

Pick a newer `cpython-3.12.*-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz` from the
[python-build-standalone releases](https://github.com/astral-sh/python-build-standalone/releases),
then update `PY_VERSION`, `PBS_TAG` and `PBS_SHA256` (from that release's `SHA256SUMS`) in
`packaging/runtime/build-runtime.sh`.

## Not yet packaged

Arch (AUR), arm64 and `.rpm` builds are not available yet.
