# OCR with PDFOxide: the OCR lines of each page with their boxes, as a book model for the HTML step of the other routes.

import os
import tempfile

from calibre_plugins.pdf_ocr.engines.pdfoxide import panics
from calibre_plugins.pdf_ocr.route import ocr_lang


def _create_ocr_engine(pdf_oxide, plugin_path, log, lang_code=None):
    # Returns a PDFOxide OcrEngine, or None if this pdf_oxide build or the models cannot do OCR.
    from calibre_plugins.pdf_ocr.engines.pdfoxide import deps

    if not deps.has_ocr():
        log.warn("OCR not available in this pdf_oxide build.")
        return None

    lang_folder = deps.ocr_model_for(lang_code)
    log.info(f"OCR language: {lang_code} → model: {lang_folder}")

    try:
        det_path, rec_path, dict_path = deps.ocr_model_paths(plugin_path, lang_folder, log)
    except LookupError as e:
        # A missing model in ocr_models.json is a plugin error, not a network error.
        raise ValueError(str(e)) from e
    except Exception as e:
        log.error(f"Failed to download OCR models for '{lang_folder}': {e}")
        return None

    try:
        # The note only reads the manifest, and an error in it must not stop the OCR.
        from calibre_plugins.pdf_ocr import report
        manifest = deps._ocr_manifest(plugin_path)
        report.note('PDFOxide models', f"{lang_folder}: det {report.short_sha(manifest['det'].get('sha256'))}, rec "
                    f"{report.short_sha(manifest['languages'][lang_folder]['rec'].get('sha256'))} (SHA-256)")
    except Exception:
        pass

    try:
        engine = pdf_oxide.OcrEngine(
            det_model_path=det_path,
            rec_model_path=rec_path,
            dict_path=dict_path,
            config=pdf_oxide.OcrConfig(),
        )
        log.info(f"OCR engine loaded ({lang_folder}).")
        return engine
    except Exception as e:
        log.error(f"Failed to initialize OCR engine: {e}")
        return None


def _frame(doc, i):
    # Returns the shown page box and its turn, because pdftoppm and pdftohtml give the shown crop box, and the OCR boxes do not turn.
    box = doc.page_crop_box(i) or doc.page_media_box(i)
    return box, doc.page_rotation(i) % 360


def _items(spans, box, turn):
    # Returns (left, top, width, height, runs) in XML units of the shown page; PDF boxes start at the page foot.
    from calibre_plugins.pdf_ocr.page.common import XML_ZOOM
    x0, y0, x1, y1 = box
    width, height = (x1 - x0) * XML_ZOOM, (y1 - y0) * XML_ZOOM
    items = []
    for span in spans:
        text = ' '.join(span.text.split())
        if not text:
            continue
        x, y, w, h = span.bbox
        left, top, w, h = (x - x0) * XML_ZOOM, (y1 - y - h) * XML_ZOOM, w * XML_ZOOM, h * XML_ZOOM
        # /Rotate turns the shown page clockwise.
        if turn == 90:
            left, top, w, h = height - top - h, left, h, w
        elif turn == 180:
            left, top = width - left - w, height - top - h
        elif turn == 270:
            left, top, w, h = top, width - left - w, h, w
        items.append((left, top, w, h, [(text, '')]))
    return items


def _lines(layer_model, items):
    # Each OCR box stays a line, because a row join adds a page number in the margin to the text line beside it.
    lines = [(left, top, w, h, layer_model._words([(left, w, h, runs, top)])) for left, top, w, h, runs in items]
    return sorted((ln for ln in lines if ln[4]), key=lambda ln: (ln[1], ln[0]))


def _size(box, turn):
    from calibre_plugins.pdf_ocr.page.common import XML_ZOOM
    width, height = (box[2] - box[0]) * XML_ZOOM, (box[3] - box[1]) * XML_ZOOM
    return (height, width) if turn in (90, 270) else (width, height)


def _page_count(doc):
    # pdf_oxide 0.3.55 and newer have page_count as an attribute; older versions have a method.
    pc = doc.page_count
    return int(pc() if callable(pc) and not hasattr(pc, '__int__') else pc)


def reader(plugin_path, pdf_path, lang, tmp, last, log):
    # Returns read(page number), which gives the text lines of the page image; PDFOxide gives no confidence.
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.engines.pdfoxide import deps
    from calibre_plugins.pdf_ocr.model import layer_model
    from calibre_plugins.pdf_ocr.page.common import page_sizes
    pdf_oxide = deps.load_pdf_oxide(plugin_path, log)
    engine = _create_ocr_engine(pdf_oxide, plugin_path, log, lang)
    if engine is None:
        raise ValueError('PDF OCR: the PDFOxide models are not available')
    conversion_cache.place_pdf(pdf_path, tmp)
    sizes, doc = page_sizes(tmp, last), pdf_oxide.PdfDocument(pdf_path)

    def read(n):
        with panics(f'page {n}'):
            spans, image = _image_spans(pdf_oxide, doc, engine, get_tools()[1], tmp, n, sizes.get(n))
        return '\n'.join(' '.join(word[0] for word in line[4]) for line in _lines(layer_model, _items(spans, image, 0))), None
    return read


def book(plugin, pdf_path, options, log, lang_code, picture_dir, fill=False, numbers=None, images=False):
    # Returns the book model of all or only these pages; its pictures go to picture_dir, and with no folder the book gets no pictures.
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.engines.pdfoxide import deps
    from calibre_plugins.pdf_ocr.model import layer_model

    if not deps.supported():
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        raise ValueError(f'PDF OCR: the PDF needs OCR, but OCR is not available: Tesseract is missing or failed, '
                         f'and {deps.OLD_CALIBRE}. ' + tesseract_install_hint())
    pdf_oxide = deps.load_pdf_oxide(plugin.plugin_path, log)
    if not hasattr(pdf_oxide.PdfDocument, 'extract_spans_ocr'):
        raise ValueError('PDF OCR: this pdf_oxide build gives no OCR lines, so PDFOxide cannot read the pages.')
    doc = pdf_oxide.PdfDocument(pdf_path)
    page_count = _page_count(doc)
    if page_count == 0:
        raise ValueError(f"PDF OCR: the PDF has no pages: {pdf_path}")
    lang_code = lang_code or ocr_lang(options, log)
    engine = _create_ocr_engine(pdf_oxide, plugin.plugin_path, log, lang_code)
    if engine is None:
        # Without OCR, a scanned PDF gives an empty book that looks like a good result.
        raise ValueError(
            "PDF OCR: the PDF has no text layer and OCR is not available. "
            "Make sure that the OCR models can download, see the log for the error.")
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_oxide_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        pages, native = _read_pages(pdf_oxide, doc, engine, numbers or list(range(1, page_count + 1)), tmp, log, images, numbers is not None)
        if native:
            pages = _layer_pages(pdf_path, tmp, pages, native, log)
        add = (lambda pages, pictures: _fill(pdf_path, tmp, pages, pictures, log)) if fill else None
        return layer_model.book_from_lines(pdf_path, lang_code, pages, tmp, log, picture_dir, 'pdfoxide', add)


def _read_pages(pdf_oxide, doc, engine, numbers, tmp, log, images, textless):
    # Returns the pages as (number, width, height, lines) in XML units, and the numbers of the pages with a text layer.
    import time
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.model import layer_model
    from calibre_plugins.pdf_ocr.page.common import XML_ZOOM
    started = time.monotonic()
    pages, failed, native = [], [], []
    count, last = len(numbers), numbers[-1]
    for i in (n - 1 for n in numbers):
        log.info(f"OCR page {i + 1}/{last}...")
        box = None
        try:
            with panics(f'page {i + 1}'):
                box, turn = _frame(doc, i)
                spans = None if images else doc.extract_spans_ocr(i, engine)
            width, height = _size(box, turn)
            # A page that needs OCR can have a few words in its text layer, and then pdf_oxide gives only them.
            if images or textless and any(span.font_name != 'OCR' for span in spans):
                with panics(f'page {i + 1}'):
                    spans, image = _image_spans(pdf_oxide, doc, engine, get_tools()[1], tmp, i + 1, (width / XML_ZOOM, height / XML_ZOOM))
                items = _scaled(_items(spans, image, 0), width / ((image[2] - image[0]) * XML_ZOOM), height / ((image[3] - image[1]) * XML_ZOOM))
            else:
                # pdf_oxide gives the text layer of a page that has a usable one, and pdftohtml reads that layer better.
                if any(span.font_name != 'OCR' for span in spans):
                    native.append(i + 1)
                items = _items(spans, box, turn)
            lines = _lines(layer_model, items)
        except Exception as e:
            # One bad page must not discard the OCR text of all other pages.
            log.error(f"OCR failed on page {i + 1}: {e}")
            failed.append(i + 1)
            # A page without its own box takes the size of the page before it.
            width, height = _size(box, turn) if box else pages[-1][1:3] if pages else (0, 0)
            lines = []
        pages.append((i + 1, width, height, lines))
    seconds = time.monotonic() - started
    report.note('PDFOxide pages', f"{count} pages, {seconds:.1f} s ({seconds / max(1, count):.1f} s per page), "
                f"failed: {', '.join(map(str, failed)) or 'none'}")
    if len(failed) == count:
        raise ValueError(f"PDF OCR: OCR failed on all {count} pages, see the log for the errors.")
    if failed:
        log.warn(f"OCR failed on {len(failed)} of {count} pages: {', '.join(map(str, failed))}")
        report.check(f"PDFOxide failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in failed)}, so their text is not in the book.")
    return pages, native


# The large cells show a gray or small text line that the small cells miss, and most of the measured scans stay below both limits.
COMPARE = ((8, 95), (32, 14))


def _page_image(doc, number, drawn):
    # Returns the image that the PDF has for the page, or the drawn page when that image does not show the same page.
    import io
    from calibre_plugins.pdf_ocr.page.common import MAX_PAGE_PIXELS
    try:
        from PIL import Image, ImageChops
        with panics(f'the image of page {number}'):
            images = doc.extract_image_bytes(number - 1)
        if len(images) != 1 or images[0]['width'] * images[0]['height'] > MAX_PAGE_PIXELS:
            return drawn
        data = bytes(images[0]['data'])
        with Image.open(io.BytesIO(drawn)) as page, Image.open(io.BytesIO(data)) as image:
            # A small copy hides the noise of the JPEG, but a turn, a cut edge or a text line over the image still shows.
            both = [im.convert('L') for im in (page, image)]
            for scale, limit in COMPARE:
                size = max(1, page.width // scale), max(1, page.height // scale)
                if ImageChops.difference(*(im.resize(size, Image.Resampling.BOX) for im in both)).getextrema()[1] > limit:
                    return drawn
        return data
    except Exception:
        # The drawn page is always right, so an image that Pillow or pdf_oxide cannot read is no error.
        return drawn


def _image_spans(pdf_oxide, doc, engine, pdftoppm, tmp, number, size):
    # Returns the OCR spans and the box of the page image; a PDF of the image alone has no text layer to give instead.
    from calibre_plugins.pdf_ocr.page import common
    name = f'oxide{number}'
    common.run_tool([pdftoppm, '-q', '-gray', '-jpeg', '-r', str(common.page_dpi(size)), '-singlefile', '-f', str(number), '-l', str(number),
                 'src.pdf', name], timeout=common.PAGE_TIMEOUT, cwd=tmp)
    path = os.path.join(tmp, name + '.jpg')
    try:
        with open(path, 'rb') as f:
            data = f.read()
    finally:
        os.remove(path)
    data = _page_image(doc, number, data)
    image = pdf_oxide.PdfDocument.from_bytes(pdf_oxide.Pdf.from_image_bytes(data).to_bytes())
    x, y, w, h = image.extract_images(0)[0]['bbox']
    return image.extract_spans_ocr(0, engine), (x, y, x + w, y + h)


def _scaled(items, sx, sy):
    return [(left * sx, top * sy, w * sx, h * sy, runs) for left, top, w, h, runs in items]


def _fill(pdf_path, tmp, pages, pictures, log, title='PDFOxide'):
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
    log.info(f'PDF OCR: the text layer filled {added} lines that {title} did not read')
    report.note(f'{title} text layer lines', f'{added} added')
    return out


def _layer_pages(pdf_path, tmp, pages, native, log):
    # The pages with a text layer get the lines of pdftohtml, as in the text layer route; pdf_oxide gives them as single runs.
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.model import layer_model
    from calibre_plugins.pdf_ocr.page import common
    try:
        layer = layer_model.parse(conversion_cache.text(common.hidden_xml(pdf_path, tmp)))
    except Exception as e:
        log.warn(f'PDF OCR: pdftohtml failed, so the {len(native)} pages with a text layer keep the runs of pdf_oxide: {e}')
        return pages
    log.info(f'PDF OCR: {len(native)} pages have a text layer, so the book takes their lines from pdftohtml')
    return [(n, *layer[n]) if n in native and n in layer else (n, w, h, lines) for n, w, h, lines in pages]
