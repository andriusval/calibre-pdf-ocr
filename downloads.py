# The downloads of the plugin: a file with a pinned SHA-256, the download locks and the folder of the downloads.

import hashlib
import os
import shutil
import time
import urllib.request

STALE_LOCK_SECONDS = 600
# Linux and macOS delete a folder in use, so an old version stays for a day for a conversion that still uses it.
PRUNE_AFTER_SECONDS = 24 * 3600
LOCK_WAIT_SECONDS = 60


def prune_versions(folder, prefix, current, installed, log):
    # Only folders of an older version go; current is the start of the names of this version.
    try:
        if time.time() - os.path.getmtime(installed) < PRUNE_AFTER_SECONDS:
            return 0
        names = os.listdir(folder)
    except OSError:
        return 0
    removed = 0
    for name in names:
        path = os.path.join(folder, name)
        # A lock file can be in use by an older plugin, and it is empty, so it stays.
        if not name.startswith(prefix) or name.startswith(current) or not os.path.isdir(path):
            continue
        trash = path if '.old-' in name else f'{path}.old-{os.getpid()}'
        try:
            if trash != path:
                os.rename(path, trash)
        except OSError:
            continue
        shutil.rmtree(trash, ignore_errors=True)
        removed += not os.path.exists(trash)
    if removed:
        log.info(f'PDF OCR: removed {removed} folders of older {prefix.rstrip("-")} versions')
    return removed


def remove_old_library(log):
    # Up to 1.27.0, the plugin downloaded pdf_oxide wheels, and nothing uses them now.
    root = deps_dir()
    removed = 0
    for folder in (root, os.path.join(root, 'downloads')):
        try:
            names = [n for n in os.listdir(folder) if n.startswith('pdf_oxide-')]
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
            except OSError:
                # Windows keeps a file in use, so a later conversion removes it.
                continue
            # The empty lock files are no download, so the log does not count them.
            removed += not name.endswith('.lock')
    try:
        os.rmdir(os.path.join(root, 'downloads'))
    except OSError:
        pass
    if removed:
        log.info('PDF OCR: removed the downloads of the old OCR library, which the plugin does not use now')
    return removed


def take_lock(lock, log, what, wait=LOCK_WAIT_SECONDS):
    # Returns the open lock file, or None after wait seconds; a stale lock goes away by an atomic rename.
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


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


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


def download(model, dest, log, what='a file for OCR'):
    if _verified(dest, model):
        return dest
    if os.path.exists(dest):
        if file_sha256(dest) == model['sha256']:
            _mark_verified(dest, model)
            return dest
        log.warn(f"PDF OCR: {dest} differs from the pinned SHA-256, so the plugin downloads it again.")
    log.info(f"PDF OCR: download of {model['url']}")
    from calibre_plugins.pdf_ocr import report
    report.message(f'Downloading {what}')
    tmp = dest + '.part-%d' % os.getpid()
    try:
        with urllib.request.urlopen(model['url'], timeout=60) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f)
        digest = file_sha256(tmp)
        if digest != model['sha256']:
            raise RuntimeError(f"PDF OCR: SHA-256 mismatch for {model['url']}: {digest}")
        os.replace(tmp, dest)
    finally:
        report.message()
        if os.path.exists(tmp):
            os.remove(tmp)
    _mark_verified(dest, model)
    return dest
