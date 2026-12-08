#!/usr/bin/env python3
# CI check for requirements.txt: each calibre platform gets a pinned wheel, and the Linux wheel has OCR.
import hashlib
import importlib.util
import os
import platform
import subprocess
import sys
import sysconfig
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The OS and CPU pairs that calibre ships builds for.
TARGETS = [
    ('win32', 'win-amd64', 'AMD64'),
    ('linux', 'linux-x86_64', 'x86_64'),
    ('linux', 'linux-aarch64', 'aarch64'),
    ('darwin', 'macosx-11.0-universal2', 'x86_64'),
    ('darwin', 'macosx-11.0-universal2', 'arm64'),
]


def load_deps():
    # deps.py imports calibre and the plugin only inside functions, so plain Python can load it.
    spec = importlib.util.spec_from_file_location('deps', os.path.join(ROOT, 'engines', 'pdfoxide', 'deps.py'))
    deps = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(deps)
    return deps


def select(deps, names, sys_platform, sysconfig_platform, machine):
    saved = sys.platform, sysconfig.get_platform, platform.machine
    sys.platform = sys_platform
    sysconfig.get_platform = lambda: sysconfig_platform
    platform.machine = lambda: machine
    try:
        return deps._wheel_for_platform(names)
    finally:
        sys.platform, sysconfig.get_platform, platform.machine = saved


def main():
    deps = load_deps()
    with open(os.path.join(ROOT, 'requirements.txt'), encoding='utf-8') as f:
        req = deps.parse_requirements(f.read())['pdf-oxide']
    wheels = [w for w in deps.pypi_wheels('pdf-oxide', req['version']) if w['sha256'] in req['hashes']]
    print(f"pdf-oxide {req['version']}: {len(wheels)} pinned wheels on PyPI")
    names = [w['file'] for w in wheels]
    failed = False
    for target in TARGETS:
        name = select(deps, names, *target)
        print(f'{target[0]:7} {target[2]:8} -> {name}')
        failed |= name is None
    if failed:
        sys.exit('A calibre platform has no pinned wheel')

    name = select(deps, names, 'linux', 'linux-x86_64', 'x86_64')
    wheel = next(w for w in wheels if w['file'] == name)
    sys.stdout.flush()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, name)
        urllib.request.urlretrieve(wheel['url'], path)
        with open(path, 'rb') as f:
            if hashlib.sha256(f.read()).hexdigest() != wheel['sha256']:
                sys.exit(f'SHA-256 mismatch: {name}')
        target = os.path.join(tmp, 'site')
        with zipfile.ZipFile(path) as z:
            z.extractall(target)
        code = (f'import sys; sys.path.insert(0, {target!r}); import pdf_oxide; '
                'assert hasattr(pdf_oxide, "OcrEngine"), "no OCR"; print("import ok, OcrEngine present")')
        subprocess.run([sys.executable, '-I', '-c', code], check=True)


if __name__ == '__main__':
    main()
