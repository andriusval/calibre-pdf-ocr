#!/usr/bin/env bash
# Installs the plugin zip into a calibre plugins folder, for development; users load the zip in calibre instead.
#
#     CALIBRE_PLUGINS="/path/to/Calibre Settings/plugins" ./install.sh               # newest dist/calibre-pdf-ocr-*.zip
#     CALIBRE_PLUGINS="/path/to/Calibre Settings/plugins" ./install.sh dist/calibre-pdf-ocr-1.18.1.zip
#
# The old "PDF OCR Converter.zip" stays as "PDF OCR Converter.zip.bak-<version>".
# It stops if the calibre GUI runs, because a running calibre loads the new code only after a restart.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGINS="${CALIBRE_PLUGINS:?set CALIBRE_PLUGINS to the plugins folder of the calibre settings}"
TARGET="$PLUGINS/PDF OCR Converter.zip"

ZIP="${1:-$(ls -1t "$HERE"/dist/calibre-pdf-ocr-*.zip 2>/dev/null | head -1 || true)}"
if [[ -z "$ZIP" || ! -f "$ZIP" ]]; then
    echo "[ERROR] no plugin zip; run python3 build.py first" >&2
    exit 1
fi
if [[ ! -d "$PLUGINS" ]]; then
    echo "[ERROR] no calibre plugins folder: $PLUGINS" >&2
    exit 1
fi
if tasklist.exe 2>/dev/null | grep -qi '^calibre\.exe'; then
    echo "[ERROR] the calibre GUI runs; close it and run again" >&2
    exit 1
fi

# The version from __init__.py in the zip.
zip_version() {
    python3 - "$1" <<'PY'
import re, sys, zipfile
src = zipfile.ZipFile(sys.argv[1]).read('__init__.py').decode('utf-8')
m = re.search(r'^\s*version\s*=\s*\((\d+),\s*(\d+),\s*(\d+)\)', src, re.M)
print('.'.join(m.groups()) if m else 'unknown')
PY
}

NEW="$(zip_version "$ZIP")"
if [[ -f "$TARGET" ]]; then
    OLD="$(zip_version "$TARGET")"
    cp -p "$TARGET" "$TARGET.bak-$OLD"
    echo "Old version $OLD -> $(basename "$TARGET").bak-$OLD"
fi
# Up to 1.8.0 the plugin was "PDF Oxide Converter"; its old zip moves aside, so that calibre loads only one PDF input plugin.
LEGACY="$PLUGINS/PDF Oxide Converter.zip"
if [[ -f "$LEGACY" ]]; then
    LOLD="$(zip_version "$LEGACY")"
    mv "$LEGACY" "$LEGACY.bak-$LOLD"
    echo "Old \"PDF Oxide Converter\" $LOLD -> $(basename "$LEGACY").bak-$LOLD"
fi
cp "$ZIP" "$TARGET"
echo "Installed PDF OCR Converter $NEW -> $TARGET"
