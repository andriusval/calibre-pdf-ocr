# A disk cache of the OCR output of each page, for all engines, so that a second conversion of the same pages does not run the OCR again.

import gzip
import hashlib
import os
import random
import threading
import uuid
from calibre_plugins.pdf_ocr.downloads import file_sha256

# About 10 KB of compressed Tesseract output per page, so the cache keeps the OCR of about 30,000 pages.
MAX_BYTES = 300 * 1024 * 1024
# Set PDF_OCR_CACHE=0 to measure the speed of the OCR itself, or to look for a cache fault.
ENV_SWITCH = 'PDF_OCR_CACHE'
# A test bench that converts many books again sets a larger limit in MB, so that the cache keeps all its pages.
ENV_SIZE = 'PDF_OCR_CACHE_MB'

# The first two letters of a key name its folder, so the folders have equal parts of the cache.
FOLDERS = 256
# A full cache has hundreds of thousands of files, so each run looks at a few folders only.
TRIM_FOLDERS = 8

_lock = threading.Lock()
_memo = {}
# The conversion log shows the number of reads that came from the cache.
counts = {'hit': 0, 'miss': 0}
# The reason why the cache cannot work, for the conversion log.
off = {}


def enabled():
    return os.environ.get(ENV_SWITCH, '1') != '0'


def start():
    # The counts of the last conversion must not go into the log of this one.
    counts.update(hit=0, miss=0)
    off.clear()


def finish(log, title):
    if counts['hit']:
        log.info(f"PDF OCR: {counts['hit']} of {sum(counts.values())} {title} reads came from the OCR cache "
                 f"({folder()}); set {ENV_SWITCH}=0 to read all pages again")
    elif off and enabled():
        log.info(f"PDF OCR: no OCR cache for this conversion: {off['reason']}")
    # The limit applies after the OCR, so that a large cache does not delay the first page.
    trim()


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


def model_sha(path):
    # Only the model files keep their hash in memory, because the plugin writes new page images with the same name.
    st = os.stat(path)
    return _memoized(('model', os.path.realpath(path), st.st_size, st.st_mtime_ns), lambda: file_sha256(path))


def digest(*parts):
    # The parts are all that the output depends on, so a change of any of them reads the page again.
    return hashlib.sha256('\0'.join(parts).encode('utf-8')).hexdigest() if enabled() else None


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
        # A damaged file gives zlib or gzip errors, so the engine reads the page again and its output replaces the file.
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


def trim(max_bytes=None, folders=TRIM_FOLDERS):
    # Removes the oldest entries of some folders when these are too large; a failure only leaves the cache larger.
    if not enabled():
        return
    share = (max_bytes or limit()) / FOLDERS
    for n in random.sample(range(FOLDERS), folders):
        try:
            with os.scandir(os.path.join(folder(), f'{n:02x}')) as found:
                entries = [(st.st_mtime, st.st_size, e.path) for e in found for st in (e.stat(),)]
        except OSError:
            continue
        total = sum(size for _, size, _ in entries)
        # A small limit gives a folder less than one entry, and the newest one can be of this book.
        for _, size, path in sorted(entries)[:-1]:
            if total <= share:
                break
            try:
                os.remove(path)
                total -= size
            except OSError:
                pass
