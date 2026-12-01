#!/usr/bin/env bash
# Install the built .deb into a clean Debian/Ubuntu container and check that it works.
#
#   packaging/tests/install-test.sh build/servicedeck_2.0.0-1_amd64.deb [ubuntu:22.04 ...]
#
# Runs, for each image: apt install, CLI and backend over the per-user socket, the remote
# agent bundle, the Qt platform plugins' system libraries, a headless GUI start, and removal.
set -euo pipefail

DEB="$(realpath "$1")"
shift
IMAGES=("$@")
[ ${#IMAGES[@]} -gt 0 ] || IMAGES=(ubuntu:22.04 ubuntu:24.04 debian:12 debian:13)

read -r -d '' CHECKS <<'EOF' || true
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
step() { printf '\n--- %s\n' "$*"; }

step "apt install"
apt-get update -qq >/dev/null
apt-get install -y -qq /pkg/servicedeck.deb >/tmp/apt.log 2>&1 || { cat /tmp/apt.log; exit 1; }

step "files and commands"
servicedeck --version
servicedeck | grep "^usage: servicedeck" >/dev/null || { echo "bare servicedeck did not print help"; exit 1; }
for f in /usr/bin/servicedeck-gui /usr/bin/servicedeck-backend \
         /usr/share/applications/io.github.rjnmav.ServiceDeck.desktop \
         /usr/share/metainfo/io.github.rjnmav.ServiceDeck.metainfo.xml \
         /usr/share/icons/hicolor/scalable/apps/io.github.rjnmav.ServiceDeck.svg \
         /usr/lib/systemd/user/servicedeck.socket /usr/lib/systemd/user/servicedeck.service; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }
done
# Docker's minimal images tell dpkg to skip /usr/share/man, so check the package itself.
dpkg-deb -c /pkg/servicedeck.deb | grep -q 'usr/share/man/man1/servicedeck.1.gz' \
    || { echo "man page missing from the package"; exit 1; }
[ -L /etc/systemd/user/sockets.target.wants/servicedeck.socket ] \
    || { echo "servicedeck.socket not enabled globally"; exit 1; }

step "postinst byte-compiled the bundled code"
ls /usr/lib/servicedeck/lib/python3.12/site-packages/servicedeck/__pycache__/*.pyc >/dev/null

step "Qt platform plugins find all their system libraries"
QT=/usr/lib/servicedeck/lib/python3.12/site-packages/PySide6/Qt
missing="$(for so in "$QT"/plugins/platforms/libq{xcb,wayland-egl,wayland-generic}.so "$QT"/plugins/xcbglintegrations/*.so; do
    [ -e "$so" ] || continue
    ldd "$so" | grep 'not found' | sed "s#^#$(basename "$so"): #" || true
done | sort -u)"
if [ -n "$missing" ]; then echo "$missing"; exit 1; fi

step "backend on the per-user socket, client over it"
useradd -m tester
runuser -u tester -- bash -c '
    set -e
    export XDG_RUNTIME_DIR=/tmp/rt-tester; mkdir -p -m 700 $XDG_RUNTIME_DIR
    servicedeck-backend >/tmp/rt-tester-backend.log 2>&1 &
    for i in $(seq 50); do [ -S $XDG_RUNTIME_DIR/servicedeck/api.sock ] && break; sleep 0.2; done
    stat -c "%a %n" $XDG_RUNTIME_DIR/servicedeck $XDG_RUNTIME_DIR/servicedeck/api.sock
    /usr/lib/servicedeck/bin/python3 -I -c "
from servicedeck.api_client import ServiceDeckClient
h = ServiceDeckClient().health()
print(\"health:\", h.status, h.version, h.listen_address)
assert h.listen_address.startswith(\"unix:\")
"
'

step "another user cannot use it"
useradd -m other
if runuser -u other -- /usr/lib/servicedeck/bin/python3 -I -c "
from servicedeck.api_client import ServiceDeckClient
ServiceDeckClient(base_url='unix:///tmp/rt-tester/servicedeck/api.sock').health()
" 2>/dev/null; then echo "other user reached the backend"; exit 1; fi
echo "refused, as expected"

step "remote agent bundle builds from the installed sources and runs"
/usr/lib/servicedeck/bin/python3 -I -c "
import subprocess, sys
from servicedeck.backend.remote.bundle import build_payload, stage1_source
payload = build_payload(entrypoint='import servicedeck.remote_agent.main, dbus_fast.aio; print(\"BUNDLE-OK\")')
out = subprocess.run([sys.executable, '-I', '-S', '-c', stage1_source(), str(len(payload.data))],
                     input=payload.data, capture_output=True, timeout=60)
assert out.stdout.strip() == b'BUNDLE-OK', out.stderr.decode()
print('bundle ok,', len(payload.data), 'bytes')
"

step "remote agent bundle connects to D-Bus on the distro's own python3"
# A fresh remote host runs the bundle on its system python3 (3.10 on Ubuntu 22.04), not on
# our bundled 3.12. Connecting runs dbus_fast's auth path, which broke on 3.10 with
# dbus-fast 5.1+ ("module 'asyncio' has no attribute 'timeout'").
apt-get install -y -qq python3-minimal dbus >/tmp/apt-remote.log 2>&1 || { cat /tmp/apt-remote.log; exit 1; }
/usr/bin/python3 --version
DBUS_SESSION_BUS_ADDRESS="$(dbus-daemon --session --fork --print-address)" \
    /usr/lib/servicedeck/bin/python3 -I -c "
import subprocess
from servicedeck.backend.remote.bundle import build_payload, stage1_source
payload = build_payload(entrypoint='''
import asyncio, os
from dbus_fast.aio import MessageBus
async def main():
    bus = await MessageBus(bus_address=os.environ[\"DBUS_SESSION_BUS_ADDRESS\"]).connect()
    print(\"DBUS-OK\", bus.unique_name)
    bus.disconnect()
asyncio.run(main())
''')
out = subprocess.run(['/usr/bin/python3', '-I', '-S', '-c', stage1_source(), str(len(payload.data))],
                     input=payload.data, capture_output=True, timeout=60)
assert out.stdout.startswith(b'DBUS-OK'), out.stderr.decode()
print(out.stdout.decode().strip())
"

step "GUI starts headless"
runuser -u tester -- env XDG_RUNTIME_DIR=/tmp/rt-tester QT_QPA_PLATFORM=offscreen \
    /usr/lib/servicedeck/bin/python3 -I -c "
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from servicedeck.api_client import ServiceDeckClient
from servicedeck.gui.views.main_window import MainWindow
app = QApplication(['servicedeck-gui'])
win = MainWindow(client=ServiceDeckClient())
win.show()
QTimer.singleShot(1500, app.quit)
app.exec()
print('gui ok')
"

step "remove"
apt-get remove -y -qq servicedeck >/dev/null
for f in /usr/bin/servicedeck /usr/lib/servicedeck /usr/share/applications/io.github.rjnmav.ServiceDeck.desktop; do
    [ ! -e "$f" ] || { echo "left behind: $f"; exit 1; }
done
[ ! -e /etc/systemd/user/sockets.target.wants/servicedeck.socket ] || { echo "socket still enabled"; exit 1; }
echo "removed cleanly"
EOF

status=0
for image in "${IMAGES[@]}"; do
    printf '\n=== %s ===\n' "$image"
    if docker run --rm -v "$DEB":/pkg/servicedeck.deb:ro "$image" bash -c "$CHECKS"; then
        printf '=== %s: PASS ===\n' "$image"
    else
        printf '=== %s: FAIL ===\n' "$image"
        status=1
    fi
done
exit $status
