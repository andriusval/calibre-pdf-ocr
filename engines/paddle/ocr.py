# OCR with the PaddleOCR models in the ONNX Runtime of calibre: the lines of each page as a book model.

import hashlib
import json
import os
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor


def library():
    from calibre_plugins.pdf_ocr.engines.paddle.models import onnxruntime_paths
    from ctypes.util import find_library
    # A calibre from a Linux distribution uses the library of the system, which is not in the folders of calibre.
    path = next((p for p in onnxruntime_paths() if os.path.exists(p)), None) or os.environ.get('ORT_DYLIB_PATH') or find_library('onnxruntime')
    if path is None:
        raise RuntimeError('PDF OCR: calibre has no ONNX Runtime library, so the PaddleOCR models cannot run')
    return path


# The files that decide which words come out of a page image.
RULES = ('engines/paddle/reading.py', 'engines/paddle/onnx.py', 'page/ink_pictures.py')


def make_reader(plugin_path, lang, log):
    from calibre_plugins.pdf_ocr import downloads, report
    from calibre_plugins.pdf_ocr.engines.paddle.models import model_hashes, ocr_model_for, ocr_model_paths
    from calibre_plugins.pdf_ocr.engines.paddle.reading import Reader
    path, model = library(), ocr_model_for(lang)
    try:
        paths = ocr_model_paths(plugin_path, model, log)
    except OSError as e:
        raise RuntimeError(f'PDF OCR: could not download the PaddleOCR models for {model} ({e}). '
                           'Make sure that this computer can connect to huggingface.co.') from e
    # Up to 1.27.0, the plugin downloaded pdf_oxide, and nothing uses its folders now.
    downloads.prune_versions(downloads.deps_dir(), 'pdf_oxide-', None, paths[0], log)
    search, read = (open_bytes(path) for path in paths[:2])
    out = Reader(path, search, read, open_bytes(paths[2]).decode('utf-8'), model)
    with zipfile.ZipFile(plugin_path) as z:
        # The cache keeps finished words, so a new version of these rules must read the pages again.
        rules = [z.read(name) for name in RULES]
    out.identity = ['paddle', model, out.runtime.version] + [hashlib.sha256(data).hexdigest() for data in [search, read, open_bytes(paths[2])] + rules]
    log.info(f'PDF OCR: PaddleOCR model {model} for the language {lang}, ONNX Runtime {out.runtime.version}')
    report.note('PaddleOCR', f'{model}, ONNX Runtime {out.runtime.version} at {path}')
    report.note('PaddleOCR models', model_hashes(plugin_path, model))
    return out


def open_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def _read_lines(reader, page, path):
    from calibre_plugins.pdf_ocr import downloads, ocr_cache
    key = ocr_cache.digest(*reader.identity, downloads.file_sha256(path))
    data = ocr_cache.get(key)
    if data is not None:
        return json.loads(data)
    lines = reader.lines(page)
    ocr_cache.put(key, json.dumps(lines, ensure_ascii=False).encode('utf-8'))
    return lines


def page_lines(reader, tmp, number, size):
    # Returns (width, height, lines) of a page in XML units, with the exact place of each word.
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr.page import common
    dpi = common.page_dpi(size)
    path = os.path.join(tmp, common.render(get_tools()[1], number, tmp, f'paddle{number}', dpi=dpi))
    try:
        page = common.open_image(path).convert('L')
        found = _read_lines(reader, page, path)
    finally:
        os.remove(path)
    unit = 72 * common.XML_ZOOM / dpi
    lines = []
    for (x0, y0, x1, y1), words, _ in found:
        top, height = y0 * unit, (y1 - y0) * unit
        lines.append((x0 * unit, top, (x1 - x0) * unit, height,
                      [(text, (a * unit, height), (b - a) * unit, '', (top, height)) for text, a, b in words]))
    return page.width * unit, page.height * unit, sorted(lines, key=lambda ln: (ln[1], ln[0]))


def text_reader(plugin_path, pdf_path, lang, tmp, last, log):
    # Returns read(page number), which gives the text lines; the limits of the confidence are for Tesseract, so it gives none.
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.page.common import page_sizes
    reader = make_reader(plugin_path, lang, log)
    conversion_cache.place_pdf(pdf_path, tmp)
    sizes = page_sizes(tmp, last)

    def read(number):
        lines = page_lines(reader, tmp, number, sizes.get(number))[2]
        return '\n'.join(' '.join(word[0] for word in line[4]) for line in lines), None
    return read


def book(plugin, pdf_path, log, lang, picture_dir, fill=False, numbers=None):
    # Returns the book model of all or only these pages; its pictures go to picture_dir, and with no folder the book gets no pictures.
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.engines.paddle.models import OLD_CALIBRE, supported
    from calibre_plugins.pdf_ocr.model import layer_model
    from calibre_plugins.pdf_ocr.page import common
    if not supported():
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        raise ValueError(f'PDF OCR: the PDF needs OCR, but OCR is not available: Tesseract is missing or failed, '
                         f'and {OLD_CALIBRE}. ' + tesseract_install_hint())
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_paddle_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        numbers = numbers or list(range(1, common.page_count(tmp) + 1))
        if not numbers:
            raise ValueError(f'PDF OCR: the PDF has no pages: {pdf_path}')
        reader = make_reader(plugin.plugin_path, lang, log)
        try:
            pages = _read_pages(reader, tmp, numbers, log)
        finally:
            reader.close()
        add = (lambda pages, pictures: _fill(pdf_path, tmp, pages, pictures, log)) if fill else None
        return layer_model.book_from_lines(pdf_path, lang, pages, tmp, log, picture_dir, 'paddle', add)


def _read_pages(reader, tmp, numbers, log):
    # Returns the pages as (number, width, height, lines) in XML units.
    import time
    from calibre_plugins.pdf_ocr import ocr_cache, report
    from calibre_plugins.pdf_ocr.page import common
    ocr_cache.start()
    started, sizes = time.monotonic(), common.page_sizes(tmp, numbers[-1])
    pages, failed = [], []

    def read(number):
        try:
            return page_lines(reader, tmp, number, sizes.get(number)), None
        except Exception as e:
            # One bad page must not discard the text of all other pages.
            return None, e
    with ThreadPoolExecutor(common.workers()) as ex:
        for number, (page, error) in zip(numbers, ex.map(read, numbers)):
            if error is not None:
                log.error(f'OCR failed on page {number}: {error}')
                failed.append(number)
                width, height = (side * common.XML_ZOOM for side in sizes.get(number, (0, 0)))
                page = width, height, []
            else:
                log.info(f'OCR page {number}/{numbers[-1]}...')
            pages.append((number, *page))
    seconds = time.monotonic() - started
    ocr_cache.finish(log, 'PaddleOCR')
    report.note('PaddleOCR pages', f"{len(numbers)} pages, {seconds:.1f} s ({seconds / len(numbers):.1f} s per page), "
                f"failed: {', '.join(map(str, failed)) or 'none'}")
    if len(failed) == len(numbers):
        raise ValueError(f'PDF OCR: OCR failed on all {len(numbers)} pages, see the log for the errors.')
    if failed:
        report.check(f"PaddleOCR failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in failed)}, so their text is not in the book.")
    return pages


def _fill(pdf_path, tmp, pages, pictures, log):
    # The text layer fills the lines that OCR did not read, with the same rules as for Tesseract.
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.model import layer_model
    from calibre_plugins.pdf_ocr.searchable import layer_lines

    def text(words):
        return ' '.join(word[0] for word in words)
    plain = [(n, (w, h, [(*ln[:4], text(ln[4])) for ln in lines])) for n, w, h, lines in pages]
    filled, added = layer_lines.fill_from_text_layer(plain, layer_lines.text_layer_lines(pdf_path, tmp), pictures)
    out = []
    for (n, w, h, lines), (_, (_, _, new)) in zip(pages, filled):
        own = {(*ln[:4], text(ln[4])): ln for ln in lines}
        out.append((n, w, h, [own.get(ln) or (*ln[:4], layer_model._words([(ln[0], ln[2], ln[3], [(ln[4], '')], ln[1])])) for ln in new]))
    log.info(f'PDF OCR: the text layer filled {added} lines that PaddleOCR did not read')
    report.note('PaddleOCR text layer lines', f'{added} added')
    return out
