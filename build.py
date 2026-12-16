#!/usr/bin/env python3
"""Makes the plugin zip from the files in git: dist/calibre-pdf-ocr-<version>.zip.

- The version comes from __init__.py (version = (x, y, z)).
- One zip serves all systems: the plugin downloads the pdf_oxide wheel from PyPI at the first OCR (requirements.txt).
- The zip has only the files from `git ls-files`, without the development tools and docs (tools/, tests/,
  .github/, docs/, build.py, install.sh, .gitignore, *.xcf). The zip keeps the folders of the repository, and
  __init__.py is at its root, as calibre needs.
- It stops if there are changes that are not committed (the zip always matches a commit),
  unless --allow-dirty is given.

Usage: python3 build.py [--allow-dirty]
"""
import argparse
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = ''  # The plugin folder inside the repository; '' is the root.
EXCLUDE_PREFIXES = ('tools/', 'tests/', '.github/', 'dist/', 'docs/')
EXCLUDE_FILES = {'.gitignore', 'build.py', 'install.sh', 'AGENTS.md', 'CLAUDE.md', 'CONTRIBUTING.md', 'SECURITY.md'}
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
        sys.exit('__init__.py has no version = (x, y, z)')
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
        sys.exit('Required files are missing: %s' % ', '.join(missing))
    return sorted(files)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--allow-dirty', action='store_true',
                    help='allow changes that are not committed (for tests only)')
    args = ap.parse_args()

    dirty = git('status', '--porcelain', '--untracked-files=no').strip()
    if dirty and not args.allow_dirty:
        sys.exit('There are changes that are not committed; commit them or use --allow-dirty:\n' + dirty)

    version = plugin_version()
    out_dir = os.path.join(ROOT, 'dist')
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, 'calibre-pdf-ocr-%s.zip' % version)
    files = plugin_files()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(os.path.join(ROOT, PLUGIN_DIR, path), path)
    commit = git('rev-parse', '--short', 'HEAD').strip()
    print('%s: %d files, %d KB, commit %s%s' % (
        os.path.relpath(out, ROOT), len(files), os.path.getsize(out) // 1024, commit,
        ' (+ changes that are not committed)' if dirty else ''))


if __name__ == '__main__':
    main()
