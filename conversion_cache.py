# Keeps the PDF tool output and the loaded spelling dictionaries of one conversion, because several steps need the same data.

import os

_store = None


def start():
    global _store
    _store = {}


def finish():
    # A calibre worker can live long, so the XML and the dictionaries of the last book must not stay in its memory.
    global _store
    _store = None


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
