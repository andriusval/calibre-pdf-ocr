# The runtime dependencies of PDFOxide: the pdf_oxide wheel from PyPI, calibre's onnxruntime and the PaddleOCR models.

import glob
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
    # The PP-OCRv6 file is the same for English, Chinese and Japanese, so one download is enough.
    'en': 'latin', 'zh': 'latin', 'ja': 'latin',
    'ru': 'eslav', 'uk': 'eslav', 'be': 'eslav', 'bg': 'cyrillic', 'sr': 'cyrillic',
    'ko': 'korean', 'ar': 'arabic',
    'hi': 'hindi', 'ta': 'tamil', 'te': 'telugu',
    'th': 'thai', 'el': 'greek',
}

# calibre 8.x has ONNX Runtime 1.22, and with it the process crashes at its end after a PDFOxide conversion.
MIN_CALIBRE = (9, 0, 0)
OLD_CALIBRE = 'PDFOxide needs calibre 9.0 or newer'


def supported():
    from calibre.constants import numeric_version
    return numeric_version >= MIN_CALIBRE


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


def _download_wheel(wheel, log):
    from calibre_plugins.pdf_ocr.downloads import file_sha256, deps_dir
    path = os.path.join(deps_dir('downloads'), wheel['file'])
    if os.path.exists(path) and file_sha256(path) == wheel['sha256']:
        return path
    log.info(f"PDF OCR: download of {wheel['url']}")
    tmp = path + '.part-%d' % os.getpid()
    try:
        with urllib.request.urlopen(wheel['url'], timeout=120) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f)
        digest = file_sha256(tmp)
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
    from calibre_plugins.pdf_ocr.downloads import deps_dir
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
        with open(os.path.join(tmp, '.installed'), 'w', encoding='ascii') as f:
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
    # pdf_oxide reads ORT_DYLIB_PATH, and older wheels load onnxruntime by name, so a preload by full path serves both.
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


def load_pdf_oxide(plugin_path, log):
    with _lock:
        if 'module' in _state:
            from calibre_plugins.pdf_ocr import report
            report.note('pdf_oxide', _state.get('info', ''))
            if _state.get('onnxruntime'):
                report.note('onnxruntime', _state['onnxruntime'])
            return _state['module']
        req = _pdf_oxide_requirement(plugin_path)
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
        from calibre_plugins.pdf_ocr.downloads import prune_versions
        prune_versions(os.path.dirname(path), 'pdf_oxide-', f"pdf_oxide-{req['version']}-", path, log)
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


def paddle_dict(yml_text):
    # Returns the characters of character_dict in a PaddleOCR inference.yml, one for each line as in a dict.txt.
    lines = yml_text.splitlines()
    start = next(n for n, line in enumerate(lines) if line.strip() == 'character_dict:') + 1
    chars = []
    for line in lines[start:]:
        if not line.lstrip().startswith('- '):
            # The list ends at the next key; a blank line is not in the list.
            if line.strip():
                break
            continue
        value = line.lstrip()[2:]
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = json.loads(value)
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1].replace("''", "'")
        chars.append(value)
    return chars


def models_installed(lang_code):
    # Tells without network if the models of a language are on the disk.
    from calibre_plugins.pdf_ocr.downloads import deps_dir
    folder = deps_dir('ocr_models')
    return all(os.path.exists(os.path.join(folder, *path)) for path in
               (('det.onnx',), (ocr_model_for(lang_code), 'rec.onnx'), (ocr_model_for(lang_code), 'inference.yml')))


def ocr_model_paths(plugin_path, lang_folder, log):
    # Returns the (det, rec, dict) paths and downloads a missing file.
    from calibre_plugins.pdf_ocr.downloads import download, deps_dir
    manifest = _ocr_manifest(plugin_path)
    lang = manifest['languages'].get(lang_folder)
    if lang is None:
        raise LookupError(f'PDF OCR: ocr_models.json has no OCR model for {lang_folder}')
    det = download(manifest['det'], os.path.join(deps_dir('ocr_models'), 'det.onnx'), log)
    lang_dir = deps_dir('ocr_models', lang_folder)
    rec = download(lang['rec'], os.path.join(lang_dir, 'rec.onnx'), log)
    # PaddlePaddle gives the characters of a model only in its inference.yml, so the plugin writes the dict.txt from it.
    yml = download(lang['dict'], os.path.join(lang_dir, 'inference.yml'), log)
    dic = os.path.join(lang_dir, 'dict.txt')
    if not os.path.exists(dic) or os.path.getmtime(dic) < os.path.getmtime(yml):
        with open(yml, encoding='utf-8') as f:
            chars = paddle_dict(f.read())
        tmp = dic + '.tmp-%d' % os.getpid()
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(chars) + '\n')
        os.replace(tmp, dic)
    return det, rec, dic

