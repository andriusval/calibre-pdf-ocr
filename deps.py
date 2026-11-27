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
import os
import shutil
import sys
import threading
import urllib.request
import zipfile

# Detection model is shared across all languages
DET_MODEL_URL = 'https://huggingface.co/deepghs/paddleocr/resolve/main/det/ch_PP-OCRv4_det/model.onnx'

# HuggingFace base for language-specific recognition models + dictionaries
HF_LANG_BASE = 'https://huggingface.co/monkt/paddleocr-onnx/resolve/main/languages'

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


def ocr_model_for(lang_code, setting='auto'):
    # A model that the user selected in the Convert dialog wins over the book language.
    if setting and setting != 'auto':
        return setting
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


def deps_dir(*parts):
    from calibre.utils.config import config_dir
    path = os.path.join(config_dir, 'plugins', 'pdf_ocr_deps', *parts)
    os.makedirs(path, exist_ok=True)
    return path


# ── pdf_oxide wheel ───────────────────────────────────────────────────

def _bundled_wheels(plugin_path):
    with zipfile.ZipFile(plugin_path) as z:
        return [n for n in z.namelist() if n.startswith('wheels/') and n.endswith('.whl')]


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


def _install_wheel(plugin_path, entry, log):
    """Extract the wheel into a versioned directory, atomically.

    A new directory per wheel version means an upgrade never has to
    overwrite a .pyd that another Calibre process still has loaded.
    """
    target = deps_dir(os.path.basename(entry)[:-4])
    marker = os.path.join(target, '.installed')
    if os.path.exists(marker):
        return target
    from calibre.utils.lock import ExclusiveFile
    # Parallel conversion workers must not delete a directory that another worker installed.
    with ExclusiveFile(target + '.lock', timeout=300):
        if os.path.exists(marker):
            return target
        log.info(f'PDF OCR: extracting {os.path.basename(entry)}...')
        tmp = target + '.tmp-%d' % os.getpid()
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(plugin_path) as pz, pz.open(entry) as wf, zipfile.ZipFile(wf) as whl:
            whl.extractall(tmp)
        with open(os.path.join(tmp, '.installed'), 'w') as f:
            f.write(entry)
        # Without the marker, the target is a partial copy from a run that stopped.
        shutil.rmtree(target, ignore_errors=True)
        os.replace(tmp, target)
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
    except Exception:
        pass


def load_pdf_oxide(plugin, log):
    """Import and return the pdf_oxide module, installing it on first use."""
    with _lock:
        if 'module' in _state:
            return _state['module']
        names = _bundled_wheels(plugin.plugin_path)
        entry = _wheel_for_platform(names)
        if entry is None:
            raise RuntimeError(
                f'PDF OCR: no pdf_oxide wheel for {sys.platform} in the plugin '
                f'(bundled: {", ".join(os.path.basename(n) for n in names) or "none"})')
        path = _install_wheel(plugin.plugin_path, entry, log)
        _preload_calibre_onnxruntime(log)
        if path not in sys.path:
            sys.path.insert(0, path)
        import pdf_oxide
        _check_onnxruntime_version(log)
        _state['module'] = pdf_oxide
        _state['has_ocr'] = hasattr(pdf_oxide, 'OcrEngine')
        if not _state['has_ocr']:
            log.warn('PDF OCR: this pdf_oxide build has no OCR support.')
        return pdf_oxide


def has_ocr():
    return _state.get('has_ocr', False)


# ── OCR models ────────────────────────────────────────────────────────

def _download(url, dest, log):
    if os.path.exists(dest):
        return dest
    log.info(f'PDF OCR: downloading {url}')
    tmp = dest + '.part-%d' % os.getpid()
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


def ocr_model_paths(lang_folder, log):
    """Return (det, rec, dict) paths, downloading missing files."""
    det = _download(DET_MODEL_URL, os.path.join(deps_dir('ocr_models'), 'det.onnx'), log)
    lang_dir = deps_dir('ocr_models', lang_folder)
    rec = _download(f'{HF_LANG_BASE}/{lang_folder}/rec.onnx', os.path.join(lang_dir, 'rec.onnx'), log)
    dic = _download(f'{HF_LANG_BASE}/{lang_folder}/dict.txt', os.path.join(lang_dir, 'dict.txt'), log)
    # pdf_oxide >= 0.3.52 appends PaddleOCR's implicit trailing space class itself
    return det, rec, dic

