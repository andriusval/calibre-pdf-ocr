#!/usr/bin/env python3
"""Įskiepio zip'as iš git'e esančių failų: dist/calibre-pdf-ocr-<versija>.zip.

- Versija — iš __init__.py (version = (x, y, z)).
- Vienas zip'as visoms sistemoms: pdf_oxide wheel'ą įskiepis atsisiunčia iš PyPI per pirmą konvertavimą (requirements.txt).
- Į zip'ą patenka tik `git ls-files` failai, be kūrimo įrankių ir dokumentacijos (tools/,
  .github/, docs/, build.py, install.sh, .gitignore, *.xcf). Failai — zip'o šaknyje, kaip reikalauja Calibre.
- Atsisako, jei yra necommit'intų pakeitimų (zip'as visada atitinka commit'ą),
  nebent nurodyta --allow-dirty.

Paleidimas: python3 build.py [--allow-dirty]
"""
import argparse
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = ''  # įskiepio katalogas repo viduje ('' — repo šaknis)
EXCLUDE_PREFIXES = ('tools/', '.github/', 'dist/', 'docs/')
EXCLUDE_FILES = {'.gitignore', 'build.py', 'install.sh'}
EXCLUDE_SUFFIXES = ('.xcf',)
REQUIRED = ('__init__.py', 'plugin-import-name-pdf_ocr.txt', 'requirements.txt', 'ocr_models.json', 'tessdata_fast.json',
            'tessdata_best.json', 'tesseract_bin.json')


def git(*args):
    return subprocess.run(('git',) + args, cwd=ROOT, check=True, capture_output=True,
                          text=True).stdout


def plugin_version():
    with open(os.path.join(ROOT, PLUGIN_DIR, '__init__.py'), encoding='utf-8') as f:
        m = re.search(r'^\s*version\s*=\s*\((\d+),\s*(\d+),\s*(\d+)\)', f.read(), re.M)
    if not m:
        sys.exit('__init__.py nerasta version = (x, y, z)')
    return '.'.join(m.groups())


def plugin_files():
    files = []
    prefix = PLUGIN_DIR + '/' if PLUGIN_DIR else ''
    for path in git('ls-files', '-z').split('\0'):
        if not path or not path.startswith(prefix):
            continue
        path = path[len(prefix):]
        if (path.startswith(EXCLUDE_PREFIXES) or path in EXCLUDE_FILES
                or path.endswith(EXCLUDE_SUFFIXES)):
            continue
        files.append(path)
    missing = [r for r in REQUIRED if r not in files]
    if missing:
        sys.exit('Trūksta privalomų failų: %s' % ', '.join(missing))
    return sorted(files)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--allow-dirty', action='store_true',
                    help='leisti necommit\'intus pakeitimus (tik bandymams)')
    args = ap.parse_args()

    dirty = git('status', '--porcelain', '--untracked-files=no').strip()
    if dirty and not args.allow_dirty:
        sys.exit('Yra necommit\'intų pakeitimų — commit\'ink arba naudok --allow-dirty:\n' + dirty)

    version = plugin_version()
    out_dir = os.path.join(ROOT, 'dist')
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, 'calibre-pdf-ocr-%s.zip' % version)
    files = plugin_files()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(os.path.join(ROOT, PLUGIN_DIR, path), path)
    commit = git('rev-parse', '--short', 'HEAD').strip()
    print('%s — %d failų, %d KB, commit %s%s' % (
        os.path.relpath(out, ROOT), len(files), os.path.getsize(out) // 1024, commit,
        ' (+ necommit\'inti pakeitimai)' if dirty else ''))


if __name__ == '__main__':
    main()
