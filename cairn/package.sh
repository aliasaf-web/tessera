#!/bin/sh
# Builds cairn_<version>_all.deb. Nothing is compiled: it is Python, so the
# package is the program - which means what is tested here is what people get.

set -eu
cd "$(dirname "$0")"

VERSION="$(sed -n "s/^__version__ = \"\([^\"]*\)\".*/\1/p" cairn/__init__.py)"
[ -n "$VERSION" ] || { echo "Could not read the version from cairn/__init__.py" >&2; exit 1; }

STAGE="build/pkg"
rm -rf "$STAGE"
install -Dm 755 packaging/cairn "$STAGE/usr/bin/cairn"
install -Dm 755 packaging/cairn-window "$STAGE/usr/bin/cairn-window"
install -Dm 755 packaging/cairn-run "$STAGE/usr/bin/cairn-run"
install -Dm 644 packaging/cairn.desktop "$STAGE/usr/share/applications/cairn.desktop"
install -Dm 644 packaging/cairn-update.desktop "$STAGE/usr/share/applications/cairn-update.desktop"
install -Dm 644 README.md "$STAGE/usr/share/doc/cairn/README.md"
for file in cairn/*.py; do
	install -Dm 644 "$file" "$STAGE/usr/lib/python3/dist-packages/cairn/$(basename "$file")"
done
mkdir -p "$STAGE/DEBIAN"
sed -e "s/@VERSION@/$VERSION/" packaging/control >"$STAGE/DEBIAN/control"

NAME="cairn_${VERSION}_all.deb"
dpkg-deb --root-owner-group --build "$STAGE" "$NAME" >/dev/null
echo "$NAME"
