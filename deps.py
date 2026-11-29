"""Lazy runtime dependencies: the pdf_oxide wheel, onnxruntime and OCR models.

Nothing here runs when Calibre loads the plugin; converter.py calls
load_pdf_oxide() / ocr_model_paths() during a conversion.

onnxruntime is NOT bundled: Calibre ships onnxruntime itself for its TTS and
grammar features. pdf_oxide >= 0.3.40 is built with ort's load-dynamic
feature, so it has no link-time dependency on onnxruntime and loads the
library named by ORT_DYLIB_PATH, which we point at Calibre's copy. The ORT C
API is backward compatible, so a newer Calibre onnxruntime is fine.
"""

import glob
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import urllib.request
import zipfile

# Map ISO 639-1 language codes to PaddleOCR language folders
LANG_TO_OCR = {
    'lt': 'latin', 'lv': 'latin', 'et': 'latin',
    'pl': 'latin', 'cs': 'latin', 'sk': 'latin',
    'hr': 'latin', 'sl': 'latin',
    'ro': 'latin', 'hu': 'latin',
    'de': 'latin', 'fr': 'latin', 'es': 'latin',
    'it': 'latin', 'pt': 'latin', 'nl': 'latin',
    'sv': 'latin', 'da': 'latin', 'no': 'latin', 'fi': 'latin',
    'tr': 'latin', 'vi': 'latin', 'id': 'latin', 'ms': 'latin',
    'en': 'english',
    'ru': 'eslav', 'uk': 'eslav', 'bg': 'eslav', 'sr': 'eslav', 'be': 'eslav',
    'zh': 'chinese', 'ko': 'korean', 'ar': 'arabic',
    'hi': 'hindi', 'ta': 'tamil', 'te': 'telugu',
    'th': 'thai', 'el': 'greek',
}


def ocr_model_for(lang_code):
    return LANG_TO_OCR.get((lang_code or '').lower(), 'latin')


# Wheel platform tag prefixes, per sys.platform prefix
WHEEL_PLATFORM_TAGS = {
    'win32': ('win_',),
    'darwin': ('macosx_',),
    'linux': ('manylinux', 'linux_'),
}

# Wheel tags and platform.machine() use different names for the same CPU architecture.
ARCH_ALIASES = {'amd64': 'x86_64', 'x86_64': 'x86_64', 'arm64': 'aarch64', 'aarch64': 'aarch64'}

_lock = threading.Lock()
_state = {}


STALE_LOCK_SECONDS = 600
LOCK_WAIT_SECONDS = 60


def take_lock(lock, log, what, wait=LOCK_WAIT_SECONDS):
    # Returns the open lock file, or None after wait seconds; a stale lock goes away by an atomic rename.
    import time
    end = time.monotonic() + wait
    while True:
        try:
            return os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            pass
        except OSError as e:
            log.warn(f'PDF OCR: could not make the lock file of the {what} download: {e}')
            return None
        try:
            if time.time() - os.path.getmtime(lock) > STALE_LOCK_SECONDS:
                # Only one process can rename the stale lock, so only one process removes it.
                stale = f'{lock}.stale-{os.getpid()}'
                os.replace(lock, stale)
                os.remove(stale)
                continue
        except OSError:
            continue
        if time.monotonic() > end:
            log.info(f'PDF OCR: another conversion still downloads the {what}, so this one goes on without it')
            return None
        time.sleep(1)


def release_lock(fd, lock):
    os.close(fd)
    try:
        os.remove(lock)
    except FileNotFoundError:
        pass


def deps_dir(*parts):
    from calibre.utils.config import config_dir
    path = os.path.join(config_dir, 'plugins', 'pdf_ocr_deps', *parts)
    os.makedirs(path, exist_ok=True)
    return path


# ── pdf_oxide wheel ───────────────────────────────────────────────────

PYPI_JSON = 'https://pypi.org/pypi/{name}/{version}/json'


def parse_requirements(text):
    # Only "name==version" with --hash lines, the form that Dependabot keeps in requirements.txt.
    reqs = {}
    current = None
    for raw in text.replace('\\\n', ' ').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        for part in line.split():
            if part.startswith('--hash=sha256:'):
                if current is None:
                    raise ValueError(f'requirements.txt: a hash without a package: {part}')
                reqs[current]['hashes'].add(part.split(':', 1)[1].lower())
            elif '==' in part:
                name, version = part.split('==', 1)
                current = name.lower().replace('_', '-')
                reqs[current] = {'version': version, 'hashes': set()}
            else:
                raise ValueError(f'requirements.txt: only name==version and --hash are supported: {part}')
    return reqs


def _pdf_oxide_requirement(plugin_path):
    # The plugin zip has the pinned requirement, so one zip serves all platforms.
    with zipfile.ZipFile(plugin_path) as z:
        reqs = parse_requirements(z.read('requirements.txt').decode('utf-8'))
    req = reqs.get('pdf-oxide')
    if req is None or not req['hashes']:
        raise RuntimeError('PDF OCR: requirements.txt has no pdf-oxide==<version> with hashes')
    return req


def pypi_wheels(name, version):
    with urllib.request.urlopen(PYPI_JSON.format(name=name, version=version), timeout=60) as r:
        data = json.load(r)
    # The file name becomes a path on disk, so only a plain wheel name of the package is taken.
    good = re.compile(r'^' + re.escape(name.replace('-', '_')) + r'-[\w.]+-[\w.]+-[\w.]+-[\w.]+\.whl$')
    return [{'file': u['filename'], 'url': u['url'], 'sha256': u['digests']['sha256']}
            for u in data['urls'] if u['packagetype'] == 'bdist_wheel'
            and u['filename'] == os.path.basename(u['filename']) and good.match(u['filename'])]


def _installed_wheel(version):
    # A wheel that a previous run extracted needs no network, so OCR also works offline later.
    from calibre.utils.config import config_dir
    root = os.path.join(config_dir, 'plugins', 'pdf_ocr_deps')
    names = [n + '.whl' for n in (os.listdir(root) if os.path.isdir(root) else ())
             if n.startswith(f'pdf_oxide-{version}-') and os.path.exists(os.path.join(root, n, '.installed'))]
    name = _wheel_for_platform(names)
    return os.path.join(root, name[:-4]) if name else None


def pdf_oxide_status(plugin_path):
    # Returns (pinned version, folder of the installed wheel or None) without network, for the Convert dialog.
    version = _pdf_oxide_requirement(plugin_path)['version']
    return version, _installed_wheel(version)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _download_wheel(wheel, log):
    path = os.path.join(deps_dir('downloads'), wheel['file'])
    if os.path.exists(path) and _sha256(path) == wheel['sha256']:
        return path
    log.info(f"PDF OCR: download of {wheel['url']}")
    tmp = path + '.part-%d' % os.getpid()
    try:
        with urllib.request.urlopen(wheel['url'], timeout=120) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f)
        digest = _sha256(tmp)
        # The hash from requirements.txt protects against a changed or damaged download.
        if digest != wheel['sha256']:
            raise RuntimeError(f"PDF OCR: SHA-256 mismatch for {wheel['file']}: {digest}")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


def _wheel_version(name):
    # Text order puts 0.3.9 after 0.3.78, so compare the version as numbers.
    parts = os.path.basename(name).split('-')[1].split('.')
    return tuple(int(p) if p.isdigit() else 0 for p in parts)


def _wheel_matches(platform_tag, prefixes, arch):
    if not platform_tag.startswith(prefixes):
        return False
    if platform_tag.endswith('universal2'):
        return True
    tag_arch = platform_tag.rsplit('_', 1)[-1]
    tag_arch = 'x86_64' if platform_tag.endswith('x86_64') else ARCH_ALIASES.get(tag_arch, tag_arch)
    return tag_arch == arch


def _wheel_for_platform(names):
    import platform
    prefixes = next((v for k, v in WHEEL_PLATFORM_TAGS.items() if sys.platform.startswith(k)), ())
    # On Windows the process architecture counts, because x64 Calibre also runs on ARM64 under emulation.
    if sys.platform == 'win32':
        import sysconfig
        machine = sysconfig.get_platform().rsplit('-', 1)[-1].lower()
    else:
        machine = platform.machine().lower()
    arch = ARCH_ALIASES.get(machine, machine)
    for name in sorted(names, key=_wheel_version, reverse=True):
        platform_tag = os.path.basename(name)[:-4].rsplit('-', 1)[-1]
        if prefixes and _wheel_matches(platform_tag, prefixes, arch):
            return name
    return None


def _install_wheel(wheel, log):
    # One directory per wheel version, so an upgrade never overwrites a .pyd that another process uses.
    target = deps_dir(wheel['file'][:-4])
    marker = os.path.join(target, '.installed')
    if os.path.exists(marker):
        return target
    from calibre.utils.lock import ExclusiveFile
    # Parallel conversion workers must not delete a directory that another worker installed.
    with ExclusiveFile(target + '.lock', timeout=600):
        if os.path.exists(marker):
            return target
        whl_path = _download_wheel(wheel, log)
        log.info(f"PDF OCR: extracting {wheel['file']}...")
        tmp = target + '.tmp-%d' % os.getpid()
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(whl_path) as whl:
            whl.extractall(tmp)
        with open(os.path.join(tmp, '.installed'), 'w') as f:
            f.write(wheel['file'])
        # Without the marker, the target is a partial copy from a run that stopped.
        shutil.rmtree(target, ignore_errors=True)
        os.replace(tmp, target)
        os.remove(whl_path)
    return target


# ── onnxruntime from Calibre ──────────────────────────────────────────

def _calibre_onnxruntime_candidates():
    if sys.platform == 'win32':
        app_dir = getattr(sys, 'app_dir', None)
        if app_dir:
            yield os.path.join(app_dir, 'app', 'bin', 'onnxruntime.dll')
    elif sys.platform == 'darwin':
        fw = getattr(sys, 'frameworks_dir', None)
        if fw:
            yield from sorted(glob.glob(os.path.join(fw, 'libonnxruntime*.dylib')))
    else:
        bases = {os.path.dirname(sys.executable)}
        for attr in ('frozen_path', 'executables_location'):
            if getattr(sys, attr, None):
                bases.add(getattr(sys, attr))
        for base in sorted(bases):
            yield from sorted(glob.glob(os.path.join(base, 'lib', 'libonnxruntime.so*')))


def _preload_calibre_onnxruntime(log):
    """Point pdf_oxide at Calibre's onnxruntime before importing it.

    ORT_DYLIB_PATH is what ort's load-dynamic reads (pdf_oxide >= 0.3.40).
    Older wheels import "onnxruntime.dll" by name instead; preloading the
    library by full path makes the OS loader reuse Calibre's copy for those.
    An ORT_DYLIB_PATH the user already set is respected.
    """
    import ctypes
    for path in _calibre_onnxruntime_candidates():
        if not os.path.exists(path):
            continue
        try:
            if sys.platform == 'win32':
                ctypes.WinDLL(path)
            else:
                ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
        except OSError as e:
            log.warn(f'PDF OCR: could not load {path}: {e}')
            continue
        os.environ.setdefault('ORT_DYLIB_PATH', path)
        return path
    log.warn('PDF OCR: onnxruntime not found in this Calibre install; OCR may be unavailable.')
    return None


def _check_onnxruntime_version(log):
    """Log which onnxruntime got loaded (Windows only, best effort)."""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        k = ctypes.WinDLL('kernel32')
        k.GetModuleHandleW.restype = ctypes.c_void_p
        h = k.GetModuleHandleW('onnxruntime.dll')
        if h:
            buf = ctypes.create_unicode_buffer(1024)
            k.GetModuleFileNameW(ctypes.c_void_p(h), buf, 1024)
            log.info(f'PDF OCR: using onnxruntime {buf.value}')
            from calibre_plugins.pdf_ocr import report
            _state['onnxruntime'] = buf.value
            report.note('onnxruntime', buf.value)
    except Exception:
        pass


def load_pdf_oxide(plugin, log):
    """Import and return the pdf_oxide module, installing it on first use."""
    with _lock:
        if 'module' in _state:
            from calibre_plugins.pdf_ocr import report
            report.note('pdf_oxide', _state.get('info', ''))
            if _state.get('onnxruntime'):
                report.note('onnxruntime', _state['onnxruntime'])
            return _state['module']
        req = _pdf_oxide_requirement(plugin.plugin_path)
        path = _installed_wheel(req['version'])
        if path is None:
            try:
                wheels = pypi_wheels('pdf-oxide', req['version'])
            except OSError as e:
                raise RuntimeError(
                    f"PDF OCR: could not read pdf_oxide {req['version']} from PyPI ({e}). "
                    f"Make sure that this computer can connect to pypi.org.") from e
            # Only a wheel with a hash from requirements.txt is acceptable.
            pinned = [w for w in wheels if w['sha256'] in req['hashes']]
            if wheels and not pinned:
                raise RuntimeError(
                    f"PDF OCR: no pdf_oxide {req['version']} wheel on PyPI has a hash "
                    f"from requirements.txt, so the plugin does not install it.")
            wheels = pinned
            name = _wheel_for_platform([w['file'] for w in wheels])
            if name is None:
                import platform
                raise RuntimeError(
                    f"PDF OCR: pdf_oxide {req['version']} has no wheel for {sys.platform} "
                    f"{platform.machine()} (PyPI: {', '.join(w['file'] for w in wheels)})")
            wheel = next(w for w in wheels if w['file'] == name)
            try:
                path = _install_wheel(wheel, log)
            except OSError as e:
                raise RuntimeError(
                    f"PDF OCR: could not download pdf_oxide from PyPI ({e}). "
                    f"Make sure that this computer can connect to files.pythonhosted.org.") from e
        _preload_calibre_onnxruntime(log)
        if path not in sys.path:
            sys.path.insert(0, path)
        import pdf_oxide
        _check_onnxruntime_version(log)
        _state['module'] = pdf_oxide
        from calibre_plugins.pdf_ocr import report
        _state['info'] = f"{getattr(pdf_oxide, '__version__', req['version'])} ({os.path.basename(path)})"
        report.note('pdf_oxide', _state['info'])
        _state['has_ocr'] = hasattr(pdf_oxide, 'OcrEngine')
        if not _state['has_ocr']:
            log.warn('PDF OCR: this pdf_oxide build has no OCR support.')
        return pdf_oxide


def has_ocr():
    return _state.get('has_ocr', False)


# ── OCR models ────────────────────────────────────────────────────────

def _ocr_manifest(plugin_path):
    # ocr_models.json pins each model to a HuggingFace commit and a SHA-256, like requirements.txt for the wheel.
    with zipfile.ZipFile(plugin_path) as z:
        return json.loads(z.read('ocr_models.json').decode('utf-8'))


def _verified(dest, model):
    # A marker with the size and the time of the checked file saves a hash of large models on each conversion.
    marker = dest + '.sha256'
    try:
        st = os.stat(dest)
        with open(marker, encoding='ascii') as f:
            if f.read().split() == [model['sha256'], str(st.st_size), str(st.st_mtime_ns)]:
                return True
    except OSError:
        return False
    return False


def _mark_verified(dest, model):
    st = os.stat(dest)
    with open(dest + '.sha256', 'w', encoding='ascii') as f:
        f.write(f"{model['sha256']} {st.st_size} {st.st_mtime_ns}\n")


def _download(model, dest, log):
    if _verified(dest, model):
        return dest
    if os.path.exists(dest):
        if _sha256(dest) == model['sha256']:
            _mark_verified(dest, model)
            return dest
        log.warn(f"PDF OCR: {dest} differs from the pinned SHA-256, so the plugin downloads it again.")
    log.info(f"PDF OCR: download of {model['url']}")
    tmp = dest + '.part-%d' % os.getpid()
    try:
        with urllib.request.urlopen(model['url'], timeout=60) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f)
        digest = _sha256(tmp)
        if digest != model['sha256']:
            raise RuntimeError(f"PDF OCR: SHA-256 mismatch for {model['url']}: {digest}")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    _mark_verified(dest, model)
    return dest


def ocr_model_paths(plugin_path, lang_folder, log):
    """Return (det, rec, dict) paths, downloading missing files."""
    manifest = _ocr_manifest(plugin_path)
    lang = manifest['languages'].get(lang_folder)
    if lang is None:
        raise LookupError(f'PDF OCR: ocr_models.json has no OCR model for {lang_folder}')
    det = _download(manifest['det'], os.path.join(deps_dir('ocr_models'), 'det.onnx'), log)
    lang_dir = deps_dir('ocr_models', lang_folder)
    rec = _download(lang['rec'], os.path.join(lang_dir, 'rec.onnx'), log)
    dic = _download(lang['dict'], os.path.join(lang_dir, 'dict.txt'), log)
    # pdf_oxide >= 0.3.52 appends PaddleOCR's implicit trailing space class itself
    return det, rec, dic

