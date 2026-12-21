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


def _lines(spans, box):
    # Returns (left, top, width, height, words) in XML units, as the text layer route gives them; PDF boxes start at the page foot.
    from calibre_plugins.pdf_ocr.engines.tesseract.common import XML_ZOOM
    x0, y0, x1, y1 = box
    lines = []
    for span in spans:
        text = ' '.join(span.text.split())
        if not text:
            continue
        x, y, w, h = span.bbox
        left, top, width, height = (x - x0) * XML_ZOOM, (y1 - y - h) * XML_ZOOM, w * XML_ZOOM, h * XML_ZOOM
        # The OCR gives no word boxes, so each word gets a width from its number of letters, as in the picture search.
        step, pos, words = width / len(text), left, []
        for part in text.split(' '):
            words.append((part, (pos, top), len(part) * step, '', (top, height)))
            pos += (len(part) + 1) * step
        lines.append((left, top, width, height, words))
    lines.sort(key=lambda line: (line[1], line[0]))
    return lines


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
    from calibre_plugins.pdf_ocr.engines.tesseract.common import XML_ZOOM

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
    pages, failed = [], []
    for i in range(page_count):
        log.info(f"OCR page {i + 1}/{page_count}...")
        box = doc.page_media_box(i)
        try:
            lines = _lines(doc.extract_spans_ocr(i, engine), box)
        except Exception as e:
            # One bad page must not discard the OCR text of all other pages.
            log.error(f"OCR failed on page {i + 1}: {e}")
            failed.append(i + 1)
            lines = []
        pages.append((i + 1, (box[2] - box[0]) * XML_ZOOM, (box[3] - box[1]) * XML_ZOOM, lines))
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
        return layer_model.book_from_lines(pdf_path, tess_lang(lang_code), pages, tmp, log, picture_dir, 'pdfoxide')
