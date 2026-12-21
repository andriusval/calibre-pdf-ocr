# OCR with PDFOxide: the OCR lines of each page with their boxes, as a book model for the HTML step of the other routes.

import tempfile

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
    from calibre_plugins.pdf_ocr.engines.tesseract.common import XML_ZOOM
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
    from calibre_plugins.pdf_ocr.engines.tesseract.common import XML_ZOOM
    width, height = (box[2] - box[0]) * XML_ZOOM, (box[3] - box[1]) * XML_ZOOM
    return (height, width) if turn in (90, 270) else (width, height)


def _page_count(doc):
    # pdf_oxide 0.3.55 and newer have page_count as an attribute; older versions have a method.
    pc = doc.page_count
    return int(pc() if callable(pc) and not hasattr(pc, '__int__') else pc)


def book(plugin, pdf_path, options, log, lang_code, picture_dir):
    # Returns the book model; the pictures that it names go to picture_dir, and with no folder the book gets no pictures.
    import time
    from calibre_plugins.pdf_ocr import conversion_cache, report
    from calibre_plugins.pdf_ocr.engines.pdfoxide import deps
    from calibre_plugins.pdf_ocr.engines.tesseract import layer_model
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import tess_lang

    if not deps.supported():
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        raise ValueError(f'PDF OCR: the PDF needs OCR, but OCR is not available: Tesseract is missing or failed, '
                         f'and {deps.OLD_CALIBRE}. ' + tesseract_install_hint())
    pdf_oxide = deps.load_pdf_oxide(plugin, log)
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
    started = time.monotonic()
    pages, failed, native = [], [], []
    for i in range(page_count):
        log.info(f"OCR page {i + 1}/{page_count}...")
        box = None
        try:
            box, turn = _frame(doc, i)
            spans = doc.extract_spans_ocr(i, engine)
            # pdf_oxide gives the text layer of a page that has a usable one, and pdftohtml reads that layer better.
            if any(span.font_name != 'OCR' for span in spans):
                native.append(i + 1)
            width, height = _size(box, turn)
            lines = _lines(layer_model, _items(spans, box, turn))
        except Exception as e:
            # One bad page must not discard the OCR text of all other pages.
            log.error(f"OCR failed on page {i + 1}: {e}")
            failed.append(i + 1)
            # A page without its own box takes the size of the page before it.
            width, height = _size(box, turn) if box else pages[-1][1:3] if pages else (0, 0)
            lines = []
        pages.append((i + 1, width, height, lines))
    seconds = time.monotonic() - started
    report.note('PDFOxide pages', f"{page_count} pages, {seconds:.1f} s ({seconds / max(1, page_count):.1f} s per page), "
                f"failed: {', '.join(map(str, failed)) or 'none'}")
    if len(failed) == page_count:
        raise ValueError(f"PDF OCR: OCR failed on all {page_count} pages, see the log for the errors.")
    if failed:
        log.warn(f"OCR failed on {len(failed)} of {page_count} pages: {', '.join(map(str, failed))}")
        report.check(f"PDFOxide failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in failed)}, so their text is not in the book.")
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_oxide_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        if native:
            pages = _layer_pages(pdf_path, tmp, pages, native, log)
        return layer_model.book_from_lines(pdf_path, tess_lang(lang_code), pages, tmp, log, picture_dir, 'pdfoxide')


def _layer_pages(pdf_path, tmp, pages, native, log):
    # The pages with a text layer get the lines of pdftohtml, as in the text layer route; pdf_oxide gives them as single runs.
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.engines.tesseract import common, layer_model
    try:
        layer = layer_model.parse(conversion_cache.text(common.hidden_xml(pdf_path, tmp)))
    except Exception as e:
        log.warn(f'PDF OCR: pdftohtml failed, so the {len(native)} pages with a text layer keep the runs of pdf_oxide: {e}')
        return pages
    log.info(f'PDF OCR: {len(native)} pages have a text layer, so the book takes their lines from pdftohtml')
    return [(n, *layer[n]) if n in native and n in layer else (n, w, h, lines) for n, w, h, lines in pages]
