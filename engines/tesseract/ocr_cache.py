# A disk cache of Tesseract output, so that a second conversion of the same pages does not run the OCR again.

import gzip
import hashlib
import os
import re
import threading
import uuid

# About 10 KB of compressed TSV per page, so the cache keeps the OCR of about 30,000 pages.
MAX_BYTES = 300 * 1024 * 1024
# Set PDF_OCR_CACHE=0 to measure the speed of the OCR itself, or to look for a cache fault.
ENV_SWITCH = 'PDF_OCR_CACHE'
# A test bench that converts many books again sets a larger limit in MB, so that the cache keeps all its pages.
ENV_SIZE = 'PDF_OCR_CACHE_MB'

_lock = threading.Lock()
_memo = {}
# The conversion log shows the number of Tesseract runs that came from the cache.
counts = {'hit': 0, 'miss': 0}
# The reason why the cache cannot work with this Tesseract, for the conversion log.
off = {}


def enabled():
    return os.environ.get(ENV_SWITCH, '1') != '0'


def folder():
    from calibre_plugins.pdf_ocr import downloads
    return downloads.deps_dir('ocr_cache')


def _memoized(key, make):
    with _lock:
        if key in _memo:
            return _memo[key]
    value = make()
    with _lock:
        _memo[key] = value
    return value


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _model_sha(path):
    # Only the model files keep their hash in memory, because the plugin writes new page images with the same name.
    st = os.stat(path)
    return _memoized(('model', os.path.realpath(path), st.st_size, st.st_mtime_ns), lambda: _sha(path))


def _version(tess):
    from calibre_plugins.pdf_ocr.engines.tesseract.common import _run

    def make():
        out = _run([tess, '--version']).decode('utf-8', 'replace')
        return out.splitlines()[0].strip() if out.strip() else ''
    return _memoized(('version', tess), make)


def _system_folder(tess):
    from calibre_plugins.pdf_ocr.engines.tesseract.common import _run

    def make():
        out = _run([tess, '--list-langs']).decode('utf-8', 'replace')
        m = re.search(r'"(.+?)"', out.splitlines()[0] if out else '')
        # Tesseract 4 does not give the folder in this line, but TESSDATA_PREFIX often names it.
        return m.group(1) if m else os.environ.get('TESSDATA_PREFIX')
    return _memoized(('langs', tess), make)


def key(tess, tessdata, lang, image, args, tmp):
    # The key holds the page image, the model files and the Tesseract version, so a change of any of them reads the page again.
    if not enabled():
        return None
    try:
        models = tessdata and os.path.join(tmp, tessdata) or _system_folder(tess)
        if not models:
            off['reason'] = 'Tesseract does not give the folder of its models'
            return None
        h = hashlib.sha256()
        h.update(_version(tess).encode('utf-8'))
        for name in lang.split('+'):
            h.update(_model_sha(os.path.join(models, name + '.traineddata')).encode('ascii'))
        h.update('\0'.join(args).encode('utf-8'))
        h.update(_sha(os.path.join(tmp, image)).encode('ascii'))
        return h.hexdigest()
    except (OSError, RuntimeError) as e:
        off['reason'] = str(e)
        return None


def _path(k):
    return os.path.join(folder(), k[:2], k + '.gz')


def get(k):
    if not k:
        return None
    path = _path(k)
    try:
        with gzip.open(path, 'rb') as f:
            data = f.read()
    except FileNotFoundError:
        return None
    except Exception:
        # A damaged file gives zlib or gzip errors, so Tesseract reads the page again and its output replaces the file.
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    try:
        # A read marks the entry as new, so that trim() removes the entries that nobody read for the longest time.
        os.utime(path)
    except OSError:
        pass
    with _lock:
        counts['hit'] += 1
    return data


def put(k, data):
    if not k:
        return
    with _lock:
        counts['miss'] += 1
    path = _path(k)
    # Parallel conversions can write the same entry, so each one writes its own file and then replaces the entry.
    part = f'{path}.{uuid.uuid4().hex}.part'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with gzip.open(part, 'wb', compresslevel=6) as f:
            f.write(data)
        os.replace(part, path)
    except OSError:
        try:
            os.remove(part)
        except OSError:
            pass


def limit():
    try:
        return max(1, int(os.environ[ENV_SIZE])) * 1024 * 1024
    except (KeyError, ValueError):
        return MAX_BYTES


def trim(max_bytes=None):
    # Removes the oldest entries when the cache is too large; a failure only leaves the cache larger.
    if not enabled():
        return
    max_bytes = max_bytes or limit()
    entries = []
    try:
        root = folder()
        for sub in os.scandir(root):
            if sub.is_dir():
                for e in os.scandir(sub.path):
                    st = e.stat()
                    entries.append((st.st_mtime, st.st_size, e.path))
    except OSError:
        return
    total = sum(size for _, size, _ in entries)
    for _, size, path in sorted(entries):
        if total <= max_bytes:
            break
        try:
            os.remove(path)
            total -= size
        except OSError:
            pass
