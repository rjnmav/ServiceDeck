# Releasing

A release is a version tag. CI (`.github/workflows/release.yml`) tests, builds, install-tests
and publishes it. This page describes the pipeline, the release steps, and the one-time
setup of the signed APT repository.

## Pipeline

```mermaid
flowchart LR
    T["test"] --> B["build"]
    B --> I["install-test<br/>Ubuntu 22.04, 24.04<br/>Debian 12, 13"]
    B --> L["lintian"]
    I --> R["release<br/>tags only"]
    L --> R
    R --> P["publish-apt<br/>tags only, needs key"]
```

| Job | What it does |
|---|---|
| `test` | Ubuntu 24.04, Python 3.12: `ruff check`, `ruff format --check`, `pytest` (offscreen), `desktop-file-validate`, `appstreamcli validate`. On a tag, checks that `v<__version__>` equals the tag. |
| `build` | Embeds the repository's public key (if the signing key is configured), runs `packaging/build-deb.sh`, writes `SHA256SUMS`, uploads the `.deb` |
| `install-test` | `packaging/tests/install-test.sh` on each supported release |
| `lintian` | `lintian --fail-on error,warning` on Debian 13 |
| `release` | Creates the GitHub Release with the `.deb`, `SHA256SUMS` and generated notes |
| `publish-apt` | Adds the package to the APT repository on the `gh-pages` branch (see below); skipped with a notice if no signing key is configured |

**Triggers:** tags `v*` (full pipeline), pull requests that change `packaging/**`,
`pyproject.toml` or the workflow (test, build, install-test, lintian), and manual runs.

## Making a release

```bash
# 1. Bump the version (the only place it is written)
$EDITOR src/servicedeck/__init__.py          # __version__ = "2.1.0"
# 2. Add a <release> entry at the top of <releases>
$EDITOR packaging/linux/io.github.rjnmav.ServiceDeck.metainfo.xml
git commit -am "Release 2.1.0"
# 3. Tag and push
git tag v2.1.0
git push origin main v2.1.0
```

CI refuses to release if the tag and `__version__` differ. Watch the run in the repository's
**Actions** tab. When it finishes, the release page has the `.deb`, and installed copies
update through APT.

## The APT repository

`packaging/repo/publish.sh REPO_DIR KEY_ID DEB...` maintains a signed repository:

- suite `stable`, component `main`, architecture `amd64`, Origin and Label `ServiceDeck`;
- `pool/main/s/servicedeck/*.deb`, `dists/stable/{Release,InRelease,Release.gpg}`,
  `dists/stable/main/binary-amd64/Packages{,.gz}`;
- AppStream (DEP-11) data in `dists/stable/main/dep11/`, so GNOME Software and KDE Discover
  show the app;
- `servicedeck-archive-keyring.gpg` and `servicedeck.sources` at the top level;
- signed with SHA-512 (`InRelease` clearsigned, `Release.gpg` detached);
- keeps the newest 3 versions (`SERVICEDECK_REPO_KEEP`), because GitHub Pages sites are limited
  to about 1 GB.

CI publishes it to `https://rjnmav.github.io/ServiceDeck/apt`, with a short install page
(`packaging/repo/index.html`) at `https://rjnmav.github.io/ServiceDeck/`. The `gh-pages`
branch is rewritten as a single commit each time.

The package itself installs `/etc/apt/sources.list.d/servicedeck.sources` (deb822, with
`Signed-By: /etc/apt/keyrings/servicedeck-archive-keyring.gpg`), so every installation
subscribes to updates.

## One-time setup

Until this is done, CI performs every step except `publish-apt`. The `.deb` on the release
page works, but installed copies get no automatic updates.

### 1. Create the signing key

Use a dedicated key for the repository only. Create it on your own computer, so the private
key never leaves your hands except into the GitHub secret:

```bash
export GNUPGHOME="$(mktemp -d)"
gpg --batch --passphrase '' --quick-gen-key \
    "ServiceDeck APT repository <you@example.com>" ed25519 sign 5y
gpg --armor --export-secret-keys > servicedeck-apt-signing-key.asc   # the PRIVATE key
gpg --list-keys
```

Keep `servicedeck-apt-signing-key.asc` somewhere safe, such as a password manager. Without it
you can't publish updates that existing installations accept. To protect the key with a
passphrase, drop `--passphrase ''` and add the passphrase as a second secret.

### 2. Add it to GitHub

**Settings → Secrets and variables → Actions → New repository secret**:

| Name | Value |
|---|---|
| `APT_SIGNING_KEY` | The full contents of `servicedeck-apt-signing-key.asc` |
| `APT_SIGNING_PASSPHRASE` | Only if the key has a passphrase |

You don't need to commit the public key. CI derives it from the secret, builds it into the
package and publishes it with the repository.

### 3. Turn on GitHub Pages

After the first release has run, CI has created the `gh-pages` branch. Then set
**Settings → Pages → Build and deployment → Source: Deploy from a branch → `gh-pages` /
(root)**.

### 4. Store page details

- **Screenshots:** add 2–3 PNGs (for example under `docs/screenshots/`, 1248×702 or larger)
  and list them in the commented `<screenshots>` block of
  `packaging/linux/io.github.rjnmav.ServiceDeck.metainfo.xml`.
- Name, summary and description are in the same file. The app ID
  `io.github.rjnmav.ServiceDeck` must stay the same once released.
