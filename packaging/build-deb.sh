#!/bin/sh
# Build reach-poe4-simulator_<version>_all.deb (needs only dpkg-deb).
# Usage: packaging/build-deb.sh [output-dir]   (default: build/)
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$ROOT/build}
PKG=reach-poe4-simulator
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/src/poe4sim/__init__.py")
[ -n "$VERSION" ] || { echo "cannot determine version" >&2; exit 1; }

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
D="$STAGE/$PKG"

install -d "$D/DEBIAN" "$D/usr/bin" "$D/usr/lib/python3/dist-packages/poe4sim" \
    "$D/lib/systemd/system" "$D/etc/default" "$D/usr/share/doc/$PKG/examples"

for f in "$ROOT"/src/poe4sim/*.py; do
    install -m 0644 "$f" "$D/usr/lib/python3/dist-packages/poe4sim/"
done
install -m 0755 "$ROOT/packaging/debian/reach-poe4-simulator" "$D/usr/bin/$PKG"
install -m 0644 "$ROOT/packaging/debian/reach-poe4-simulator.service" "$D/lib/systemd/system/"
install -m 0644 "$ROOT/packaging/debian/default" "$D/etc/default/$PKG"
install -m 0644 "$ROOT/packaging/debian/copyright" "$D/usr/share/doc/$PKG/copyright"
install -m 0644 "$ROOT/README.md" "$D/usr/share/doc/$PKG/README.md"
install -m 0644 "$ROOT"/examples/*.json "$D/usr/share/doc/$PKG/examples/"
gzip -9n "$D/usr/share/doc/$PKG/README.md"

for s in postinst prerm postrm; do
    install -m 0755 "$ROOT/packaging/debian/$s" "$D/DEBIAN/$s"
done
echo /etc/default/$PKG > "$D/DEBIAN/conffiles"

SIZE=$(du -sk --exclude=DEBIAN "$D" | cut -f1)
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$SIZE/" \
    "$ROOT/packaging/debian/control" > "$D/DEBIAN/control"

mkdir -p "$OUT"
dpkg-deb --root-owner-group -Zgzip --build "$D" "$OUT/${PKG}_${VERSION}_all.deb" >/dev/null
echo "$OUT/${PKG}_${VERSION}_all.deb"
