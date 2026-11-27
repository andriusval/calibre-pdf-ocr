#!/usr/bin/env python3
"""Įskiepio zip'ai iš git'e esančių failų: dist/calibre-pdf-ocr-<versija>-<platforma>.zip.

- Versija — iš __init__.py (version = (x, y, z)).
- Į zip'ą patenka tik `git ls-files` failai, be kūrimo įrankių ir dokumentacijos (tools/,
  .github/, docs/, build.py, install.sh, .gitignore, *.xcf). Failai — zip'o šaknyje, kaip reikalauja Calibre.
- Atsisako, jei yra necommit'intų pakeitimų (zip'as visada atitinka commit'ą),
  nebent nurodyta --allow-dirty.

Paleidimas: python3 build.py [--allow-dirty] [--platform windows|linux|macos|all]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = ''  # įskiepio katalogas repo viduje ('' — repo šaknis)
EXCLUDE_PREFIXES = ('tools/', '.github/', 'dist/', 'docs/')
EXCLUDE_FILES = {'.gitignore', 'build.py', 'install.sh', 'wheels.json'}
EXCLUDE_SUFFIXES = ('.xcf',)
REQUIRED = ('__init__.py', 'plugin-import-name-pdf_ocr.txt')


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


# Calibre names for supported_platforms, per zip platform.
CALIBRE_PLATFORMS = {'windows': 'windows', 'linux': 'linux', 'macos': 'osx'}


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def fetch_wheels(platform):
    # The wheels come from PyPI and stay out of git, so a check of the hash protects the zip.
    with open(os.path.join(ROOT, 'wheels.json'), encoding='utf-8') as f:
        spec = json.load(f)
    cache = os.path.join(ROOT, 'wheels')
    os.makedirs(cache, exist_ok=True)
    paths = []
    for w in spec['wheels']:
        if w['platform'] != platform:
            continue
        path = os.path.join(cache, w['file'])
        if not os.path.exists(path) or sha256_of(path) != w['sha256']:
            print('Downloading %s' % w['file'])
            tmp = path + '.part'
            with urllib.request.urlopen(w['url'], timeout=120) as r, open(tmp, 'wb') as f:
                f.write(r.read())
            os.replace(tmp, path)
        if sha256_of(path) != w['sha256']:
            sys.exit('SHA-256 mismatch: %s' % w['file'])
        paths.append(path)
    if not paths:
        sys.exit('wheels.json has no wheel for %s' % platform)
    return paths


def platform_init(platform):
    # A zip that declares only its own platform cannot take PDF input away from Calibre on another platform.
    with open(os.path.join(ROOT, PLUGIN_DIR, '__init__.py'), encoding='utf-8') as f:
        src = f.read()
    new, n = re.subn(r'^(\s*supported_platforms\s*=\s*)\[[^\]]*\]',
                     lambda m: "%s['%s']" % (m.group(1), CALIBRE_PLATFORMS[platform]), src, flags=re.M)
    if n != 1:
        sys.exit('__init__.py has no supported_platforms = [...] line')
    return new


def build_zip(platform, version, files):
    out = os.path.join(ROOT, 'dist', 'calibre-pdf-ocr-%s-%s.zip' % (version, platform))
    wheels = fetch_wheels(platform)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for path in files:
            if path == '__init__.py':
                z.writestr(path, platform_init(platform))
            else:
                z.write(os.path.join(ROOT, PLUGIN_DIR, path), path)
        for wheel in wheels:
            z.write(wheel, 'wheels/' + os.path.basename(wheel))
    return out, len(files) + len(wheels)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--allow-dirty', action='store_true',
                    help='leisti necommit\'intus pakeitimus (tik bandymams)')
    ap.add_argument('--platform', choices=sorted(CALIBRE_PLATFORMS) + ['all'], default='all',
                    help='the zip platform, or all for one zip per platform')
    args = ap.parse_args()

    dirty = git('status', '--porcelain', '--untracked-files=no').strip()
    if dirty and not args.allow_dirty:
        sys.exit('Yra necommit\'intų pakeitimų — commit\'ink arba naudok --allow-dirty:\n' + dirty)

    version = plugin_version()
    out_dir = os.path.join(ROOT, 'dist')
    os.makedirs(out_dir, exist_ok=True)
    files = plugin_files()
    commit = git('rev-parse', '--short', 'HEAD').strip()
    platforms = sorted(CALIBRE_PLATFORMS) if args.platform == 'all' else [args.platform]
    for platform in platforms:
        out, count = build_zip(platform, version, files)
        print('%s — %d failų, %d KB, commit %s%s' % (
            os.path.relpath(out, ROOT), count, os.path.getsize(out) // 1024, commit,
            ' (+ necommit\'inti pakeitimai)' if dirty else ''))


if __name__ == '__main__':
    main()
