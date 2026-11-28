"""PDF OCR Converter conversion logic — text layer check and OCR to HTML."""

import os
import html as html_mod


def _get_book_lang(options, log):
    """Extract ISO 639-1 language code from Calibre conversion options."""
    lang = getattr(options, 'language', None)
    if not lang:
        opf_path = getattr(options, 'read_metadata_from_opf', None)
        if opf_path and os.path.exists(opf_path):
            try:
                from calibre.ebooks.metadata.opf2 import OPF
                opf = OPF(opf_path)
                # Calibre puts the interface language into the OPF when the book has no language.
                if not getattr(opf, 'languages_are_fallback', False):
                    lang = opf.language
            except Exception:
                pass
    if lang:
        lang = lang.strip().lower()
        if len(lang) > 3:
            from calibre.utils.localization import lang_as_iso639_1
            try:
                lang = lang_as_iso639_1(lang) or lang
            except Exception:
                pass
        if len(lang) == 3:
            from calibre.utils.localization import lang_as_iso639_1
            try:
                lang = lang_as_iso639_1(lang) or lang[:2]
            except Exception:
                lang = lang[:2]
        log.info(f"Book language: {lang}")
        return lang
    log.info("Book language: none in the metadata")
    return None


def _text_to_html(text):
    """Convert plain OCR text to simple HTML paragraphs."""
    escaped = html_mod.escape(text)
    paragraphs = escaped.split('\n\n')
    return ''.join(
        f'<p>{p.replace(chr(10), "<br/>")}</p>'
        for p in paragraphs if p.strip()
    )


def _create_ocr_engine(pdf_oxide, plugin_path, log, lang_code=None, ocr_language='auto'):
    """Create and return an OcrEngine, or None if unavailable."""
    from calibre_plugins.pdf_ocr import deps

    if not deps.has_ocr():
        log.warn("OCR not available in this pdf_oxide build.")
        return None

    lang_folder = deps.ocr_model_for(lang_code, ocr_language)
    log.info(f"OCR language: {lang_code}, setting {ocr_language} → model: {lang_folder}")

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


def _text_pages(pdf_path, log):
    # calibre ships pdftotext, so the check of the text layer needs no pdf_oxide download.
    import subprocess
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT, popen
    try:
        p = popen([PDFTOTEXT, '-q', '-enc', 'UTF-8', pdf_path, '-'],
                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        out = p.communicate()[0]
    except OSError as e:
        log.warn(f"PDF OCR: could not run pdftotext ({e}), so calibre converts the text layer.")
        return None
    if p.returncode != 0:
        log.warn(f"PDF OCR: pdftotext failed with code {p.returncode}, so calibre converts the PDF.")
        return None
    pages = out.decode('utf-8', 'replace').split('\f')
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


# Returns (use OCR, has a text layer); with no OCR, calibre's own PDF Input converts the PDF.
def ocr_decision(pdf_path, options, log, can_force=False):
    force = getattr(options, 'pdf_ocr_force_ocr', False)
    pages = _text_pages(pdf_path, log)
    if not pages:
        if force:
            log.info("PDF OCR: Force OCR is on.")
        return force, False
    with_text = sum(1 for t in pages if len(''.join(t.split())) >= 50)
    log.info(f"PDF OCR: text layer on {with_text} of {len(pages)} pages")
    from calibre_plugins.pdf_ocr import report
    report.note('text layer', f'{with_text} of {len(pages)} pages with 50 or more characters')
    # A scanned book often has a text layer only on the cover or the title page.
    has_layer = with_text * 2 >= len(pages)
    if force and has_layer:
        if can_force:
            log.info("PDF OCR: Force OCR is on, so Tesseract reads the page images. The text layer only fills lines that Tesseract does not read.")
            return True, True
        # pdf_oxide 0.3.78 returns the text layer, or the text layer and the OCR text together, so the book gets the text twice.
        log.warn("PDF OCR: Force OCR with PDFOxide is not available yet for a PDF with a text layer, so calibre "
                 "converts the text layer. Tesseract can do it, or PDFOxide after extract_text_ocr_only (issue #3335).")
    return not has_layer, has_layer


def spell_on(options, engine):
    # "auto" corrects PDFOxide text and the text layer, but not Tesseract text, which the correction did not improve.
    mode = getattr(options, 'pdf_ocr_spell_correction', 'auto') or 'auto'
    if getattr(options, 'pdf_ocr_no_spell_correction', False):
        mode = 'off'
    on = mode == 'on' or (mode == 'auto' and engine != 'tesseract')
    from calibre_plugins.pdf_ocr import report
    report.note('spelling correction', f"{'on' if on else 'off'} (setting {mode}, {engine})")
    return on


def choose_engine(options, log, plugin_path=None):
    # Returns ('tesseract', path) or ('pdf_oxide', None); "auto" uses Tesseract when it is installed or downloaded.
    from calibre_plugins.pdf_ocr.tesseract import RECOMMENDED_VERSION, _version, bundled_tesseract, find_tesseract
    setting = getattr(options, 'pdf_ocr_engine', 'auto') or 'auto'
    if setting == 'pdf_oxide':
        return 'pdf_oxide', None
    setting_path = (getattr(options, 'pdf_ocr_tesseract_path', '') or '').strip()
    path, version, from_setting = find_tesseract(setting_path)
    if setting_path and path and not from_setting:
        log.warn(f'PDF OCR: the Tesseract path {setting_path} does not give Tesseract 4 or newer, so the plugin uses {path}')
    from calibre_plugins.pdf_ocr import report
    source = ''
    download = (getattr(options, 'pdf_ocr_tesseract_download', 'auto') or 'auto') != 'off'
    # A path that the user set always wins; otherwise an old or missing Tesseract gives way to the plugin's own build.
    # With "off", the plugin uses only an installed Tesseract, also when it downloaded its own one before.
    if plugin_path and download and not from_setting and (not path or version[:2] < RECOMMENDED_VERSION):
        own = bundled_tesseract(plugin_path, log)
        own_version = _version(own) if own else None
        if own_version:
            if path:
                log.info(f'PDF OCR: Tesseract {version[2]} at {path} is older than 5.5 and drops some text lines, '
                         f'so the plugin uses its own Tesseract {own_version[2]}')
            path, version, source = own, own_version, ' (downloaded by the plugin)'
        elif path:
            from calibre.constants import iswindows
            log.info(f'PDF OCR: Tesseract {version[2]} is older than 5.5 and drops some text lines; '
                     'the plugin reads them again, but a newer Tesseract is better'
                     + ('' if iswindows else ' (see the install steps in the README)'))
    if path:
        report.note('Tesseract', f'{version[2]} at {path}{source}' + ('' if not setting_path or from_setting else
                                                                                 f' (the set path {setting_path} does not work)'))
        return 'tesseract', path
    report.note('Tesseract', 'not found')
    from calibre_plugins.pdf_ocr import tesseract_install_hint
    # With "auto", PDFOxide is the usual second choice, so the hint is information; a chosen Tesseract that is not there is a warning.
    message = ("PDF OCR: Tesseract 4 or newer is not found, so PDFOxide reads the pages. Tesseract makes about "
               "half as many errors and keeps the paragraphs. "
               + tesseract_install_hint() + " Or set its path in the Convert dialog (--pdf-ocr-tesseract-path).")
    (log.warn if setting == 'tesseract' else log.info)(message)
    return 'pdf_oxide', None


def _extract_html_ocr(doc, page_count, engine, log, correct=None):
    """OCR extraction path."""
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
    """doc.page_count is an attribute in pdf_oxide >= 0.3.55 (int() works);
    older versions only have the doc.page_count() method."""
    pc = doc.page_count
    return int(pc() if callable(pc) and not hasattr(pc, '__int__') else pc)


# None means that calibre's own PDF Input converts the PDF.
def run_ocr(plugin, stream, options, log):
    from calibre.ebooks.metadata.opf2 import OPFCreator
    from calibre.ebooks.metadata.meta import get_metadata
    from calibre_plugins.pdf_ocr import deps

    pdf_oxide = deps.load_pdf_oxide(plugin, log)

    pdf_path = stream.name
    log.info(f"Parsing PDF: {pdf_path}")

    doc = pdf_oxide.PdfDocument(pdf_path)
    page_count = _page_count(doc)
    log.info(f"PDF has {page_count} pages")
    if page_count == 0:
        raise ValueError(f"PDF OCR: the PDF has no pages: {pdf_path}")

    lang_code = _get_book_lang(options, log)
    engine = _create_ocr_engine(pdf_oxide, plugin.plugin_path, log, lang_code,
                                getattr(options, 'pdf_ocr_language', 'auto'))
    if engine is None:
        # Without OCR, a scanned PDF gives an empty book that looks like a good result.
        raise ValueError(
            "PDF OCR: the PDF has no text layer and OCR is not available. "
            "Make sure that the OCR models can download, see the log for the error.")
    correct = None
    if spell_on(options, 'pdf_oxide'):
        from functools import partial
        from calibre_plugins.pdf_ocr.spellfix import correct_pages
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
