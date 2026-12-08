# OCR with PDFOxide: the OCR engine, the text of each page and the HTML book for calibre.

import os
import html as html_mod

from calibre_plugins.pdf_ocr.route import ocr_lang, spell_on

def _text_to_html(text):
    escaped = html_mod.escape(text)
    paragraphs = escaped.split('\n\n')
    return ''.join(
        f'<p>{p.replace(chr(10), "<br/>")}</p>'
        for p in paragraphs if p.strip()
    )


def _create_ocr_engine(pdf_oxide, plugin_path, log, lang_code=None):
    # Returns a PDFOxide OcrEngine, or None if this pdf_oxide build or the models cannot do OCR.
    from calibre_plugins.pdf_ocr import downloads

    if not downloads.has_ocr():
        log.warn("OCR not available in this pdf_oxide build.")
        return None

    lang_folder = downloads.ocr_model_for(lang_code)
    log.info(f"OCR language: {lang_code} → model: {lang_folder}")

    try:
        det_path, rec_path, dict_path = downloads.ocr_model_paths(plugin_path, lang_folder, log)
    except LookupError as e:
        # A missing model in ocr_models.json is a plugin error, not a network error.
        raise ValueError(str(e)) from e
    except Exception as e:
        log.error(f"Failed to download OCR models for '{lang_folder}': {e}")
        return None

    try:
        # The note only reads the manifest, and an error in it must not stop the OCR.
        from calibre_plugins.pdf_ocr import report
        manifest = downloads._ocr_manifest(plugin_path)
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


def _extract_html_ocr(doc, page_count, engine, log, correct=None):
    import time
    from calibre_plugins.pdf_ocr import report
    started = time.monotonic()
    texts = []
    failed = []
    for i in range(page_count):
        log.info(f"OCR page {i + 1}/{page_count}...")
        try:
            text = doc.extract_text_ocr(page=i, engine=engine)
        except Exception as e:
            # One bad page must not discard the OCR text of all other pages.
            log.error(f"OCR failed on page {i + 1}: {e}")
            failed.append(i + 1)
            continue
        if text.strip():
            texts.append(text)
    seconds = time.monotonic() - started
    report.note('PDFOxide pages', f"{page_count} pages, {seconds:.1f} s ({seconds / max(1, page_count):.1f} s per page), "
                f"failed: {', '.join(map(str, failed)) or 'none'}")
    if failed:
        if len(failed) == page_count:
            raise ValueError(f"PDF OCR: OCR failed on all {page_count} pages, see the log for the errors.")
        log.warn(f"OCR failed on {len(failed)} of {page_count} pages: {', '.join(map(str, failed))}")
    if correct is not None:
        texts = correct(texts)
    return '<hr/>'.join(_text_to_html(t) for t in texts)


def _page_count(doc):
    # pdf_oxide 0.3.55 and newer have page_count as an attribute; older versions have a method.
    pc = doc.page_count
    return int(pc() if callable(pc) and not hasattr(pc, '__int__') else pc)


# None means that calibre's own PDF Input converts the PDF.
def run_ocr(plugin, stream, options, log, lang_code=None):
    from calibre.ebooks.metadata.opf2 import OPFCreator
    from calibre.ebooks.metadata.meta import get_metadata
    from calibre_plugins.pdf_ocr import downloads

    if not downloads.pdf_oxide_supported():
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        raise ValueError(f'PDF OCR: the PDF needs OCR, but OCR is not available: Tesseract is missing or failed, '
                         f'and {downloads.PDF_OXIDE_OLD_CALIBRE}. ' + tesseract_install_hint())
    pdf_oxide = downloads.load_pdf_oxide(plugin, log)

    pdf_path = stream.name
    log.info(f"Parsing PDF: {pdf_path}")

    doc = pdf_oxide.PdfDocument(pdf_path)
    page_count = _page_count(doc)
    log.info(f"PDF has {page_count} pages")
    if page_count == 0:
        raise ValueError(f"PDF OCR: the PDF has no pages: {pdf_path}")

    lang_code = lang_code or ocr_lang(options, log)
    engine = _create_ocr_engine(pdf_oxide, plugin.plugin_path, log, lang_code)
    if engine is None:
        # Without OCR, a scanned PDF gives an empty book that looks like a good result.
        raise ValueError(
            "PDF OCR: the PDF has no text layer and OCR is not available. "
            "Make sure that the OCR models can download, see the log for the error.")
    correct = None
    if spell_on(options, 'pdf_oxide'):
        from functools import partial
        from calibre_plugins.pdf_ocr.repair.spelling import correct_pages
        correct = partial(correct_pages, lang_code=lang_code, log=log)
    html_body = _extract_html_ocr(doc, page_count, engine, log, correct)

    with open('index.html', 'w', encoding='utf-8') as f:
        f.write(
            '<html xmlns="http://www.w3.org/1999/xhtml">'
            '<head><title>PDF</title></head>'
            f'<body>{html_body}</body></html>'
        )

    mi = get_metadata(stream, 'pdf')
    opf = OPFCreator(os.getcwd(), mi)
    opf.create_manifest([('index.html', None)])
    opf.create_spine(['index.html'])
    with open('metadata.opf', 'wb') as opffile:
        opf.render(opffile)

    return os.path.join(os.getcwd(), 'metadata.opf')
