# Keeps the PDF tool output and the loaded spelling dictionaries of one conversion, because several steps need the same data.

import os
import shutil
import tempfile
import threading

_store = None
_copies = None
_lock = threading.Lock()


def start():
    global _store
    finish()
    _store = {}


def finish():
    # A calibre worker can live long, so the XML and the dictionaries of the last book must not stay in its memory.
    global _store, _copies
    _store = None
    if _copies is not None:
        # A virus scanner can still hold the copy, and the book is already made, so a failed delete only leaves a temporary file.
        _copies.cleanup()
        _copies = None


def place_pdf(pdf_path, folder):
    # The tools read the PDF as src.pdf, and a link to one copy of the conversion is faster than a copy for each step.
    global _copies
    target = os.path.join(folder, 'src.pdf')
    if _store is not None:
        try:
            st = os.stat(pdf_path)
            key = ('pdf copy', os.path.abspath(pdf_path), st.st_size, st.st_mtime_ns)
            # The page jobs run in threads, and a second copy to the same name would cut the file that a step reads.
            with _lock:
                if key not in _store:
                    if _copies is None:
                        _copies = tempfile.TemporaryDirectory(prefix='pdf_ocr_copy_', ignore_cleanup_errors=True)
                    copy = os.path.join(_copies.name, f'{len(_store)}.pdf')
                    shutil.copyfile(pdf_path, copy)
                    _store[key] = copy
            os.link(_store[key], target)
            return
        except OSError:
            # A file system without links, or another drive, gets a plain copy as before.
            pass
    shutil.copyfile(pdf_path, target)


def get(key, make):
    # A make that fails raises or gives None, and the store keeps neither, so the next step tries again as before.
    store = _store
    if store is None:
        return make()
    if key not in store:
        value = make()
        if value is None:
            return None
        store[key] = value
    return store[key]


def pdf_output(name, pdf_path, make):
    # A preview converts a copy with another path, and a changed file has another size or time, so each gets its own run.
    try:
        st = os.stat(pdf_path)
    except OSError:
        return make()
    return get((name, os.path.abspath(pdf_path), st.st_size, st.st_mtime_ns), make)


def text(raw):
    # The callers read these files in text mode before, which changes each \r\n and \r to \n.
    return raw.decode('utf-8', 'replace').replace('\r\n', '\n').replace('\r', '\n')
