#!/usr/bin/env bash
# Add .deb files to the signed ServiceDeck APT repository and regenerate its indexes.
#
#   packaging/repo/publish.sh REPO_DIR KEY_ID path/to/servicedeck_X_amd64.deb...
#
# REPO_DIR is the published tree (in CI: the gh-pages branch, served by GitHub Pages):
#
#   REPO_DIR/
#     servicedeck-archive-keyring.gpg   public key (binary), for manual setup
#     servicedeck.sources               deb822 source file, for manual setup
#     pool/main/s/servicedeck/*.deb     every published version
#     dists/stable/{Release,InRelease,Release.gpg}
#     dists/stable/main/binary-amd64/Packages{,.gz}
#     dists/stable/main/dep11/          AppStream data: lets GNOME Software / KDE Discover
#                                       find and show ServiceDeck before it is installed
#
# Keeps the newest $SERVICEDECK_REPO_KEEP versions (default 3) in the pool.
# Needs (Debian/Ubuntu): apt-utils, gnupg, appstream, appstream-compose, dpkg-dev.
# The signing key must already be in the GnuPG keyring; set GPG_PASSPHRASE if it has one.
set -euo pipefail

REPO="$(realpath -m "$1")"
KEY_ID="$2"
shift 2
[ $# -gt 0 ] || { echo "usage: $0 REPO_DIR KEY_ID DEB..." >&2; exit 2; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SUITE=stable
COMPONENT=main
ARCH=amd64
ORIGIN=servicedeck
REPO_URL="${SERVICEDECK_REPO_URL:-https://rjnmav.github.io/ServiceDeck/apt}"
DIST="$REPO/dists/$SUITE"
POOL="$REPO/pool/$COMPONENT/s/servicedeck"

mkdir -p "$POOL" "$DIST/$COMPONENT/binary-$ARCH" "$DIST/$COMPONENT/dep11"
for deb in "$@"; do
    cp -f "$deb" "$POOL/"
done
# Keep the newest few versions (GitHub Pages sites are limited to about 1 GB).
KEEP="${SERVICEDECK_REPO_KEEP:-3}"
ls -v "$POOL"/servicedeck_*_"$ARCH".deb | head -n -"$KEEP" | xargs -r rm -f --

cd "$REPO"

# --- Packages index ----------------------------------------------------------------
apt-ftparchive packages "pool/$COMPONENT" > "$DIST/$COMPONENT/binary-$ARCH/Packages"
gzip -9nkf "$DIST/$COMPONENT/binary-$ARCH/Packages"

# --- AppStream (DEP-11) from the newest package --------------------------------------
newest="$(ls -v "$POOL"/servicedeck_*_"$ARCH".deb | tail -1)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
dpkg-deb -x "$newest" "$work/unpacked"
appstreamcli compose --no-color --origin="$ORIGIN" --components="io.github.rjnmav.ServiceDeck" \
    --media-baseurl="$REPO_URL/dists/$SUITE/$COMPONENT/dep11/media" \
    --result-root="$work/out" --prefix=/usr "$work/unpacked" >/dev/null
catalog="$(find "$work/out" -path '*/swcatalog/xml/*' -name "$ORIGIN.xml.gz" | head -1)"
[ -n "$catalog" ] || { echo "appstreamcli compose produced no catalog" >&2; exit 1; }
# apt's AppStream hook reads DEP-11 YAML; compose writes the XML catalog format.
gunzip -c "$catalog" > "$work/catalog.xml"
appstreamcli convert --no-color --format=yaml "$work/catalog.xml" "$work/Components.yml" >/dev/null
# The header names the origin, which ties the icon tarballs below to this catalog.
if ! grep -q '^Origin:' "$work/Components.yml"; then
    awk -v origin="$ORIGIN" -v media="$REPO_URL/dists/$SUITE/$COMPONENT/dep11/media" '
        { print }
        /^File: DEP-11$/ && !done { print "Origin: " origin; print "MediaBaseUrl: " media; done = 1 }
    ' "$work/Components.yml" > "$work/Components.tmp" && mv "$work/Components.tmp" "$work/Components.yml"
fi
cp "$work/Components.yml" "$DIST/$COMPONENT/dep11/Components-$ARCH.yml"
gzip -9nc "$work/Components.yml" > "$DIST/$COMPONENT/dep11/Components-$ARCH.yml.gz"
# Icons, in the per-size tarballs apt's AppStream hook downloads. apt looks entries up by
# their uncompressed name in Release, so both forms are published (as for Packages).
rm -f "$DIST/$COMPONENT/dep11"/icons-*.tar*
for size_dir in "$(dirname "$(dirname "$catalog")")/icons/$ORIGIN"/*; do
    [ -d "$size_dir" ] || continue
    size="$(basename "$size_dir")"
    tar -C "$size_dir" -cf "$DIST/$COMPONENT/dep11/icons-$size.tar" --owner=0 --group=0 .
    gzip -9nkf "$DIST/$COMPONENT/dep11/icons-$size.tar"
done
rm -rf "$DIST/$COMPONENT/dep11/media"
if [ -d "$work/out/media" ]; then
    cp -r "$work/out/media" "$DIST/$COMPONENT/dep11/media"
fi

# --- Release file, signed ------------------------------------------------------------
apt-ftparchive \
    -o APT::FTPArchive::Release::Origin="ServiceDeck" \
    -o APT::FTPArchive::Release::Label="ServiceDeck" \
    -o APT::FTPArchive::Release::Suite="$SUITE" \
    -o APT::FTPArchive::Release::Codename="$SUITE" \
    -o APT::FTPArchive::Release::Architectures="$ARCH" \
    -o APT::FTPArchive::Release::Components="$COMPONENT" \
    -o APT::FTPArchive::Release::Description="ServiceDeck releases" \
    release "$DIST" > "$work/Release"
mv "$work/Release" "$DIST/Release"

gpg_sign() {
    gpg --batch --yes --pinentry-mode loopback ${GPG_PASSPHRASE:+--passphrase "$GPG_PASSPHRASE"} \
        --local-user "$KEY_ID" "$@"
}
gpg_sign --clearsign --digest-algo SHA512 -o "$DIST/InRelease" "$DIST/Release"
gpg_sign --armor --detach-sign --digest-algo SHA512 -o "$DIST/Release.gpg" "$DIST/Release"

# --- Files for manual setup ------------------------------------------------------------
gpg --batch --yes --export "$KEY_ID" > "$REPO/servicedeck-archive-keyring.gpg"
sed "s#@REPO_URL@#$REPO_URL#" "$ROOT/packaging/repo/servicedeck.sources.in" > "$REPO/servicedeck.sources"

echo "Published $(ls "$POOL" | wc -l) package(s) to $REPO (newest: $(basename "$newest"))"
