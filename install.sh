#!/usr/bin/env bash
# ============================================================================
#  install.sh — įdiegia įskiepio zip'ą į portable Calibre (iš WSL).
#
#     ./install.sh                         # naujausias dist/calibre-pdf-oxide-*.zip
#     ./install.sh dist/calibre-pdf-oxide-1.0.2.zip
#
#  Senasis „PDF Oxide Converter.zip" pasiliekamas kaip „PDF Oxide Converter.zip.bak-<versija>".
#  Atsisako, jei Calibre GUI veikia (GUI naują kodą paimtų tik po perkrovimo,
#  o keičiant zip'ą veikiančiam Calibre gali sugesti įskiepio įkėlimas).
#  Kitas kelias: CALIBRE_PLUGINS aplinkos kintamasis.
# ============================================================================
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGINS="${CALIBRE_PLUGINS:-/mnt/c/Portable/Calibre Portable/Calibre Settings/plugins}"
TARGET="$PLUGINS/PDF Oxide Converter.zip"

ZIP="${1:-$(ls -1t "$HERE"/dist/calibre-pdf-oxide-*.zip 2>/dev/null | head -1 || true)}"
if [[ -z "$ZIP" || ! -f "$ZIP" ]]; then
    echo "[KLAIDA] nerastas zip'as — pirmiausia paleisk: python3 build.py" >&2
    exit 1
fi
if [[ ! -d "$PLUGINS" ]]; then
    echo "[KLAIDA] nerastas Calibre įskiepių katalogas: $PLUGINS" >&2
    exit 1
fi
if tasklist.exe 2>/dev/null | grep -qi '^calibre\.exe'; then
    echo "[KLAIDA] Calibre GUI veikia — uždaryk jį ir paleisk iš naujo" >&2
    exit 1
fi

# Versija iš zip'o __init__.py
zip_version() {
    python3 - "$1" <<'EOF'
import re, sys, zipfile
src = zipfile.ZipFile(sys.argv[1]).read('__init__.py').decode('utf-8')
m = re.search(r'^\s*version\s*=\s*\((\d+),\s*(\d+),\s*(\d+)\)', src, re.M)
print('.'.join(m.groups()) if m else 'nezinoma')
EOF
}

NEW="$(zip_version "$ZIP")"
if [[ -f "$TARGET" ]]; then
    OLD="$(zip_version "$TARGET")"
    cp -p "$TARGET" "$TARGET.bak-$OLD"
    echo "Senoji versija $OLD → $(basename "$TARGET").bak-$OLD"
fi
cp "$ZIP" "$TARGET"
echo "Įdiegta PDF Oxide Converter $NEW → $TARGET"
