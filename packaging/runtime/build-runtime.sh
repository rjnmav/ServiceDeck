#!/usr/bin/env bash
# Build the installable file tree for the ServiceDeck .deb.
#
#   packaging/runtime/build-runtime.sh            # stage into build/deb/root
#   OUT=/tmp/sd packaging/runtime/build-runtime.sh
#
# Result (OUT/root mirrors the target system):
#   usr/lib/servicedeck/        private CPython (python-build-standalone) + all dependencies
#   usr/bin/servicedeck*        launchers
#   usr/share/...               desktop entry, AppStream metainfo, icons, man pages, completions
#   usr/lib/systemd/user/...    per-user backend socket + service
#   OUT/nfpm.yaml               package definition for nFPM (see packaging/nfpm.yaml)
#
# Needs: bash, curl, sha256sum, tar, rsvg-convert (librsvg2-bin), git (for the version check).
# Network: downloads Python and the locked wheels.
set -euo pipefail
export PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="${OUT:-$ROOT/build/deb}"
STAGE="$OUT/root"
CACHE="${CACHE:-$ROOT/build/cache}"
PREFIX=/usr/lib/servicedeck
APP_ID=io.github.rjnmav.ServiceDeck

# Pinned interpreter: python-build-standalone (the CPython builds uv uses).
PY_VERSION=3.12.16
PBS_TAG=20261124
PBS_FILE="cpython-${PY_VERSION}+${PBS_TAG}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${PBS_FILE//+/%2B}"
PBS_SHA256=7e1adaea26c959d13aa1120be1ae62a1ea1bb52adcb382679fffe9217e22adff

log() { printf '\033[1m==> %s\033[0m\n' "$*"; }

VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/src/servicedeck/__init__.py")"
[ -n "$VERSION" ] || { echo "cannot read __version__" >&2; exit 1; }
log "ServiceDeck $VERSION"

rm -rf "$STAGE" "$OUT/wheel"
mkdir -p "$STAGE$PREFIX" "$CACHE" "$OUT/wheel"

# --- 1. Interpreter ---------------------------------------------------------------
if [ ! -f "$CACHE/$PBS_FILE" ]; then
    log "Downloading Python $PY_VERSION"
    curl -fsSL --retry 3 -o "$CACHE/$PBS_FILE.part" "$PBS_URL"
    mv "$CACHE/$PBS_FILE.part" "$CACHE/$PBS_FILE"
fi
echo "$PBS_SHA256  $CACHE/$PBS_FILE" | sha256sum -c --quiet
tar -xzf "$CACHE/$PBS_FILE" -C "$STAGE$PREFIX" --strip-components=1
PY="$STAGE$PREFIX/bin/python3"
"$PY" -c 'import sys; assert sys.version_info[:2] == (3, 12), sys.version'

# --- 2. Dependencies (exact, hash-checked) and ServiceDeck -------------------------
log "Installing locked dependencies"
"$PY" -m pip install --quiet --no-cache-dir --no-compile --disable-pip-version-check \
    --require-hashes --only-binary=:all: -r "$ROOT/packaging/runtime/requirements.lock"

log "Building and installing ServiceDeck"
"$PY" -m pip wheel --quiet --no-deps --no-cache-dir -w "$OUT/wheel" "$ROOT"
"$PY" -m pip install --quiet --no-deps --no-cache-dir --no-compile "$OUT"/wheel/servicedeck-*.whl

# --- 3. Trim what an installed app never uses --------------------------------------
log "Trimming the runtime"
SITE="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
LIB="$(dirname "$SITE")"
# Console scripts written by pip point at the build path; the real launchers are in /usr/bin.
find "$STAGE$PREFIX/bin" -mindepth 1 ! -name 'python3*' -delete
rm -rf "$STAGE$PREFIX/include" "$STAGE$PREFIX/share"
rm -rf "$LIB"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data} \
    "$LIB"/lib-dynload/_tkinter*.so "$LIB"/config-3.12-* "$LIB"/{cgi,cgitb}.py \
    "$LIB"/ctypes/macholib/fetch_macholib "$LIB"/lib-dynload/_crypt.*.so "$LIB"/lib-dynload/_dbm.*.so
# The python3 binary is statically linked: the shared libpython (for embedding) and the
# Tcl/Tk runtime (for tkinter) are unused.
if ! ldd "$STAGE$PREFIX/bin/python3.12" | grep -q libpython; then
    rm -f "$STAGE$PREFIX"/lib/libpython3*.so*
fi
rm -rf "$STAGE$PREFIX"/lib/{libtcl*,libtk*,itcl*,tcl9*,tk9*,thread*,pkgconfig}
rm -f "$STAGE$PREFIX"/bin/python3*-config
"$PY" "$ROOT/packaging/runtime/trim_qt.py" "$SITE/PySide6"
find "$STAGE$PREFIX" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$STAGE$PREFIX" -type d \( -name tests -o -name test \) -path '*site-packages*' \
    ! -path '*servicedeck*' ! -path '*dbus_fast*' -prune -exec rm -rf {} +
# Debug symbols are not needed at run time (most wheels ship stripped already).
find "$STAGE$PREFIX" -type f \( -name '*.so' -o -name '*.so.*' -o -name 'python3.12' \) \
    -print0 | while IFS= read -r -d '' object; do
        strip --strip-unneeded "$object" 2>/dev/null || echo "note: could not strip $object"
    done

# The remote agent is assembled from these .py sources at run time: they must stay.
for required in servicedeck/remote_agent/main.py dbus_fast/message_bus.py; do
    [ -f "$SITE/$required" ] || { echo "missing $required" >&2; exit 1; }
done

# No .pyc files in the package (Debian policy): postinst compiles them once on the target,
# and prerm removes them again. See packaging/scripts.

# --- 4. Launchers ------------------------------------------------------------------
log "Installing launchers and desktop integration"
install -d "$STAGE/usr/bin"
launcher() {  # name module
    cat > "$STAGE/usr/bin/$1" <<EOF
#!/bin/sh
# ServiceDeck launcher: run with the bundled Python, isolated from user site-packages.
exec $PREFIX/bin/python3 -I -m $2 "\$@"
EOF
    chmod 0755 "$STAGE/usr/bin/$1"
}
launcher servicedeck servicedeck.cli
launcher servicedeck-gui servicedeck.gui.main
launcher servicedeck-backend servicedeck.backend.main
launcher servicedeck-remote servicedeck.remote_agent.main

# --- 5. Desktop integration --------------------------------------------------------
LINUX="$ROOT/packaging/linux"
install -Dm0644 "$LINUX/$APP_ID.desktop" "$STAGE/usr/share/applications/$APP_ID.desktop"
install -Dm0644 "$LINUX/$APP_ID.metainfo.xml" "$STAGE/usr/share/metainfo/$APP_ID.metainfo.xml"
ICON_SRC="$ROOT/src/servicedeck/gui/resources/servicedeck.svg"
install -Dm0644 "$ICON_SRC" "$STAGE/usr/share/icons/hicolor/scalable/apps/$APP_ID.svg"
for size in 16 24 32 48 64 128 256 512; do
    dir="$STAGE/usr/share/icons/hicolor/${size}x${size}/apps"
    install -d "$dir"
    rsvg-convert -w "$size" -h "$size" -o "$dir/$APP_ID.png" "$ICON_SRC"
done
install -Dm0644 "$LINUX/systemd/servicedeck.socket" "$STAGE/usr/lib/systemd/user/servicedeck.socket"
install -Dm0644 "$LINUX/systemd/servicedeck.service" "$STAGE/usr/lib/systemd/user/servicedeck.service"
install -Dm0644 "$LINUX/systemd/80-servicedeck.preset" \
    "$STAGE/usr/lib/systemd/user-preset/80-servicedeck.preset"

# Man pages and shell completions, generated from the real argument parsers. The tools
# are build-only: installed to a temporary directory, never into the shipped runtime.
DOCTOOLS="$OUT/doctools"
rm -rf "$DOCTOOLS"
"$PY" -m pip install --quiet --no-cache-dir --target "$DOCTOOLS" argparse-manpage shtab
PYTHONPATH="$DOCTOOLS" "$PY" "$ROOT/packaging/tools/gen_docs.py" "$STAGE"
rm -rf "$DOCTOOLS"

# pip is only needed to build; the installed app never installs packages.
rm -rf "$SITE"/pip "$SITE"/pip-*.dist-info
find "$STAGE$PREFIX" -name '__pycache__' -type d -prune -exec rm -rf {} +

# Normal permissions: directories 0755, files 0644, executables only where they belong.
find "$STAGE" -type d -exec chmod 0755 {} +
find "$STAGE" -type f -exec chmod 0644 {} +
chmod 0755 "$STAGE"/usr/bin/* "$STAGE$PREFIX"/bin/python3.12

# Lintian findings that are expected for an app with its own private runtime.
install -Dm0644 "$ROOT/packaging/lintian-overrides" "$STAGE/usr/share/lintian/overrides/servicedeck"

# Licence and changelog in the Debian layout.
DOC="$STAGE/usr/share/doc/servicedeck"
install -d "$DOC"
{
    echo "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"
    echo "Upstream-Name: ServiceDeck"
    echo "Source: https://github.com/rjnmav/ServiceDeck"
    echo
    echo "Files: *"
    echo "Copyright: $(date -u ${SOURCE_DATE_EPOCH:+-d @$SOURCE_DATE_EPOCH} +%Y) ServiceDeck developers"
    echo "License: GPL-3.0+"
    echo
    echo "Files: usr/lib/servicedeck/*"
    echo "Copyright: Python Software Foundation and the authors of the bundled packages"
    echo "License: various"
    echo "Comment: The bundled CPython (PSF-2.0) and Python packages keep their own"
    echo " licences; see the *.dist-info/ directories under"
    echo " /usr/lib/servicedeck/lib/python3.12/site-packages/."
    echo
    echo "License: GPL-3.0+"
    echo " This program is free software: you can redistribute it and/or modify it"
    echo " under the terms of the GNU General Public License as published by the Free"
    echo " Software Foundation, either version 3 of the License, or (at your option)"
    echo " any later version."
    echo " ."
    echo " On Debian systems, the complete text of the GNU General Public License"
    echo " version 3 can be found in /usr/share/common-licenses/GPL-3."
} > "$DOC/copyright"
printf 'servicedeck (%s-1) stable; urgency=medium\n\n  * Release %s.\n\n -- ServiceDeck developers <noreply@github.com>  %s\n' \
    "$VERSION" "$VERSION" "$(date -R -u ${SOURCE_DATE_EPOCH:+-d @$SOURCE_DATE_EPOCH})" \
    | gzip -9n > "$DOC/changelog.Debian.gz"

# --- 6. Update repository (only when a signing key is configured) ------------------
# packaging/repo/servicedeck-archive-keyring.gpg is the *public* key, created once (see
# docs/RELEASING.md). Without it the package installs fine but adds no update source.
KEYRING="$ROOT/packaging/repo/servicedeck-archive-keyring.gpg"
REPO_URL="${SERVICEDECK_REPO_URL:-}"
REPO_URL="${REPO_URL:-https://rjnmav.github.io/ServiceDeck/apt}"
REPO_CONTENTS=""
if [ -f "$KEYRING" ]; then
    log "Adding the update repository ($REPO_URL)"
    install -d "$OUT/etc"
    install -m0644 "$KEYRING" "$OUT/etc/servicedeck-archive-keyring.gpg"
    sed "s#@REPO_URL@#$REPO_URL#" "$ROOT/packaging/repo/servicedeck.sources.in" \
        > "$OUT/etc/servicedeck.sources"
    # Both are configuration files: kept on "apt remove", removed on "apt purge", so the
    # source never points at a missing key.
    REPO_CONTENTS="  - src: $OUT/etc/servicedeck.sources
    dst: /etc/apt/sources.list.d/servicedeck.sources
    type: config
    file_info:
      mode: 0644
  - src: $OUT/etc/servicedeck-archive-keyring.gpg
    dst: /etc/apt/keyrings/servicedeck-archive-keyring.gpg
    type: config
    file_info:
      mode: 0644"
fi

# --- 7. nFPM definition --------------------------------------------------------------
sed -e "s#@VERSION@#$VERSION#g" -e "s#@STAGE@#$STAGE#g" -e "s#@SCRIPTS@#$ROOT/packaging/scripts#g" \
    "$ROOT/packaging/nfpm.yaml" > "$OUT/nfpm.yaml"
[ -z "$REPO_CONTENTS" ] || printf '%s\n' "$REPO_CONTENTS" >> "$OUT/nfpm.yaml"

du -sh "$STAGE$PREFIX" | awk '{print "==> runtime size: " $1}'
log "Staged in $STAGE; package definition: $OUT/nfpm.yaml"
