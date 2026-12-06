# PDF OCR Converter conversion logic: the text layer check, the engine choice and the OCR to HTML.

import os
import re
import html as html_mod
from contextlib import contextmanager

# A preview converts this many pages from the middle of the PDF.
PREVIEW_PAGES = 10
# Above this share of unknown words, Tesseract reads sample pages, because an old language also has many unknown words.
LAYER_MAX_UNKNOWN = 0.10
LAYER_SAMPLE_PAGES = 3
# The OCR route is much slower, so the sample must have at most half of the unknown words of the text layer.
LAYER_GAIN = 0.5


def book_language(options):
    # Returns the language of the book metadata as calibre gives it, or None.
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
    return lang or None


def _get_book_lang(options, log):
    lang = book_language(options)
    if lang:
        from calibre.utils.localization import lang_as_iso639_1
        # A region, as in pt-br, does not change the OCR model or the dictionary, so only the language part counts.
        lang = re.split(r'[-_]', lang.strip().lower())[0]
        if len(lang) == 3:
            try:
                code = lang_as_iso639_1(lang)
            except Exception:
                code = None
            # The first two letters of a three-letter code can name another language, so an unknown code gives none.
            if not code:
                log.info(f"Book language: {lang}, which has no two-letter code")
                return None
            lang = code
        log.info(f"Book language: {lang}")
        return lang
    log.info("Book language: none in the metadata")
    return None


def _text_to_html(text):
    escaped = html_mod.escape(text)
    paragraphs = escaped.split('\n\n')
    return ''.join(
        f'<p>{p.replace(chr(10), "<br/>")}</p>'
        for p in paragraphs if p.strip()
    )


def _create_ocr_engine(pdf_oxide, plugin_path, log, lang_code=None):
    # Returns a PDFOxide OcrEngine, or None if this pdf_oxide build or the models cannot do OCR.
    from calibre_plugins.pdf_ocr import deps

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


def _text_pages(pdf_path, log):
    # calibre ships pdftotext, so the check of the text layer needs no pdf_oxide download.
    import shutil
    import subprocess
    import tempfile
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT, popen
    from calibre_plugins.pdf_ocr.tesseract import TOOL_TIMEOUT
    with tempfile.TemporaryDirectory() as tdir:
        try:
            # poppler on Windows cannot open a non-ASCII path, so it reads a copy with a short name, as calibre does.
            shutil.copyfile(pdf_path, os.path.join(tdir, 'src.pdf'))
            p = popen([PDFTOTEXT, '-q', '-enc', 'UTF-8', 'src.pdf', '-'], cwd=tdir,
                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            try:
                out = p.communicate(timeout=TOOL_TIMEOUT)[0]
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
                log.warn(f'PDF OCR: pdftotext took more than {TOOL_TIMEOUT} s, so the plugin cannot check the text layer.')
                return None
        except OSError as e:
            log.warn(f'PDF OCR: could not run pdftotext ({e}), so the plugin cannot check the text layer.')
            return None
    if p.returncode != 0:
        log.warn(f'PDF OCR: pdftotext failed with code {p.returncode}, so the plugin cannot check the text layer.')
        return None
    pages = out.decode('utf-8', 'replace').split('\f')
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


# Returns (use OCR, has a text layer, page texts); with no OCR, calibre's own PDF Input converts the PDF.
def ocr_decision(pdf_path, options, log, can_force=False):
    force = getattr(options, 'pdf_ocr_force_ocr', False)
    pages = _text_pages(pdf_path, log)
    if pages is None:
        # When pdftotext fails, the PDF is most likely a scan, and calibre alone would give an empty book.
        log.warn('PDF OCR: the text layer cannot be read, so the plugin reads the page images with OCR.')
        return True, False, []
    if not pages:
        if force:
            log.info("PDF OCR: Force OCR is on.")
        return force, False, []
    with_text = sum(1 for t in pages if len(''.join(t.split())) >= 50)
    log.info(f"PDF OCR: text layer on {with_text} of {len(pages)} pages")
    from calibre_plugins.pdf_ocr import report
    report.note('text layer', f'{with_text} of {len(pages)} pages with 50 or more characters')
    # A scanned book often has a text layer only on the cover or the title page.
    has_layer = with_text * 2 >= len(pages)
    if force and has_layer:
        if can_force:
            log.info("PDF OCR: Force OCR is on, so Tesseract reads the page images. The text layer fills the lines that Tesseract does not read and repairs some OCR words.")
            return True, True, pages
        from calibre_plugins.pdf_ocr.deps import pdf_oxide_supported
        if not pdf_oxide_supported():
            # choose_engine already gave the warning about the missing Tesseract.
            log.info('PDF OCR: Force OCR cannot run without Tesseract, so calibre converts the text layer.')
            return False, True, pages
        # pdf_oxide 0.3.78 returns the text layer, or the text layer and the OCR text together, so the book gets the text twice.
        log.warn("PDF OCR: Force OCR with PDFOxide is not available yet for a PDF with a text layer, so calibre "
                 "converts the text layer. Tesseract can do it, or PDFOxide after extract_text_ocr_only (issue #3335).")
    return not has_layer, has_layer, pages


def _joined(text):
    # The parts of a word split at a line end are unknown words, so both texts join them before the count.
    return re.sub(r'([^\W\d_])[-\xad]\s*\n\s*(?=[^\W\d_])', r'\1', text)


def layer_needs_ocr(pdf_path, pages, lang_code, options, log, plugin_path):
    # Returns (engine, path) when Tesseract reads clearly better than the text layer, for example a layer without diacritics.
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.quality import unknown_share
    texts = {n: t for n, t in enumerate(pages, 1) if len(''.join(t.split())) >= 50}
    from calibre_plugins.pdf_ocr.layerfix import script_traits
    cased, spaced = script_traits(' '.join(texts.values()))
    # In a script without spaces or capitals, a word pattern finds phrases or names, as in the quality check.
    if not (cased and spaced):
        return None
    # Without a language, each text could select another dictionary, and Tesseract would read English.
    if not lang_code:
        report.note('text layer check', 'none, no book language')
        return None
    whole = _joined(' '.join(texts.values()))
    # PDFOxide gives the text layer again for a PDF with a text layer, so only Tesseract can replace a bad layer.
    oxide = (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide'
    from calibre_plugins.pdf_ocr.quality import WORD_RE
    from calibre_plugins.pdf_ocr.spellfix import find_dictionary
    # Without a dictionary, a layer without diacritics looks good, so the check downloads it once, as autocorrect does.
    d = find_dictionary(lang_code, WORD_RE.findall(whole), log, download=not oxide)
    # All counts use one dictionary, so that their comparison is fair.
    layer = unknown_share(whole, lang_code, log, d) if d is not None else None
    if layer is None:
        report.note('text layer check', 'none, no spelling dictionary')
        return None
    if layer <= LAYER_MAX_UNKNOWN:
        report.note('text layer check', f'{layer:.1%} unknown words')
        return None
    if oxide:
        log.info(f'PDF OCR: {layer:.1%} of the text layer words are unknown; Force OCR with Tesseract can give a better text')
        report.note('text layer check', f'{layer:.1%} unknown words, engine PDFOxide')
        return None
    engine, tess = choose_engine(options, log, plugin_path)
    if engine != 'tesseract':
        report.note('text layer check', f'{layer:.1%} unknown words, no Tesseract')
        return None
    # Pages from the middle of the book avoid the title pages and the contents.
    numbers = sorted(texts)
    start = max(0, len(numbers) // 2 - LAYER_SAMPLE_PAGES // 2)
    numbers = numbers[start:start + LAYER_SAMPLE_PAGES]
    from calibre_plugins.pdf_ocr.tesseract import sample_text
    variant = 'best' if getattr(options, 'pdf_ocr_engine', '') == 'tesseract_best' else 'fast'
    try:
        ocr = unknown_share(_joined('\n'.join(sample_text(plugin_path, tess, pdf_path, lang_code, numbers, log, variant))), lang_code, log, d)
    except Exception as e:
        # The text layer is still a book, so a failed sample keeps the usual route.
        log.warn(f'PDF OCR: Tesseract could not read the sample pages ({e}), so calibre converts the text layer')
        return None
    sample = unknown_share(_joined('\n'.join(texts[n] for n in numbers)), lang_code, log, d)
    share = lambda v: 'no lower-case words' if v is None else f'{v:.1%} unknown words'
    text = f'{share(sample)} in the text layer, {share(ocr)} in the Tesseract text of pages {", ".join(str(report.pdf_page(n)) for n in numbers)}'
    # An old language or dialect has many unknown words also in the OCR text, so only a clear gain changes the route.
    better = ocr is not None and sample is not None and ocr <= sample * LAYER_GAIN
    report.note('text layer check', text + (', so Tesseract reads the book' if better else ''))
    if better:
        report.check('The text layer of the PDF had many wrong words, so Tesseract read the page images. Force OCR is not needed.')
    log.info(f'PDF OCR: {text}, so ' + ('Tesseract reads the page images'
                                        if better else 'calibre converts the text layer'))
    return (engine, tess) if better else None


@contextmanager
def preview_copy(pdf_path, log):
    # The middle of the book has the body text, which shows the OCR language and the paragraphs better than the title pages.
    import shutil
    import tempfile
    from calibre.utils.podofo import get_podofo
    from calibre_plugins.pdf_ocr import report
    # The copy is outside the output folder, because calibre adds each file of that folder to the book.
    tdir = tempfile.mkdtemp(prefix='pdf_ocr_preview_')
    try:
        try:
            path, first, last, count = _cut(pdf_path, tdir, get_podofo)
        except Exception as e:
            # pdftotext and pdftoppm read some PDFs that podofo cannot open, so the whole book is still a result.
            log.warn(f'PDF OCR: the preview copy failed ({e}), so the plugin converts the whole PDF')
            report.check('The preview copy failed, so this is the whole book.')
            yield pdf_path
            return
        log.info(f'PDF OCR: preview of PDF pages {first}-{last} of {count}')
        report.note('preview', f'PDF pages {first}-{last} of {count}')
        report.set_page_base(first - 1)
        report.check(f'This is a preview of PDF pages {first}-{last} only. Turn off Preview to convert the whole book.')
        yield path
    finally:
        shutil.rmtree(tdir, ignore_errors=True)


def _cut(pdf_path, tdir, get_podofo):
    # Returns the path of a copy with only the preview pages, and the first, the last and the count of the pages.
    doc = get_podofo().PDFDoc()
    doc.open(pdf_path)
    count = doc.page_count()
    first = max(1, (count - PREVIEW_PAGES) // 2 + 1)
    last = min(count, first + PREVIEW_PAGES - 1)
    if last < count:
        doc.delete_pages(last + 1, count - last)
    if first > 1:
        doc.delete_pages(1, first - 1)
    path = os.path.join(tdir, 'preview.pdf')
    doc.save(path)
    return path, first, last, count


def spell_on(options, engine):
    on = bool(getattr(options, 'pdf_ocr_autocorrect', False))
    from calibre_plugins.pdf_ocr import report
    report.note('autocorrect', f"{'on' if on else 'off'} ({engine})")
    return on


def ocr_lang(options, log):
    # Returns the language code for OCR and the dictionary: the language set in the dialog, else the book language.
    value = (getattr(options, 'pdf_ocr_language', 'auto') or 'auto').strip().lower()
    if value == 'auto':
        return _get_book_lang(options, log)
    log.info(f"OCR language: {value} (set in the Convert dialog)")
    return value


def choose_engine(options, log, plugin_path=None):
    # Returns ('tesseract', path) or ('pdf_oxide', None); Tesseract falls back to PDFOxide only if it is not available.
    from calibre_plugins.pdf_ocr.deps import PDF_OXIDE_OLD_CALIBRE, pdf_oxide_supported
    from calibre_plugins.pdf_ocr.tesseract import RECOMMENDED_VERSION, _version, bundled_tesseract, find_tesseract
    if (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide':
        if pdf_oxide_supported():
            return 'pdf_oxide', None
        log.warn(f'PDF OCR: {PDF_OXIDE_OLD_CALIBRE}, so the plugin uses Tesseract.')
    path, version, _ = find_tesseract()
    from calibre_plugins.pdf_ocr import report
    source = ''
    # An old or missing Tesseract gives way to the plugin's own build, which exists only for Windows.
    if plugin_path and (not path or version[:2] < RECOMMENDED_VERSION):
        own = bundled_tesseract(plugin_path, log)
        own_version = _version(own) if own else None
        if own_version:
            if path:
                log.info(f'PDF OCR: Tesseract {version[2]} at {path} is older than 5.5 and drops some text lines, '
                         f'so the plugin uses its own Tesseract {own_version[2]}')
            path, version, source = own, own_version, ' (downloaded by the plugin)'
        elif path:
            log.info(f'PDF OCR: Tesseract {version[2]} is older than 5.5 and drops some text lines; '
                     'the plugin reads them again, but a newer Tesseract is better')
    if path:
        report.note('Tesseract', f'{version[2]} at {path}{source}')
        return 'tesseract', path
    report.note('Tesseract', 'not found')
    from calibre_plugins.pdf_ocr import tesseract_install_hint
    if not pdf_oxide_supported():
        # calibre converts a PDF with a text layer, and run_ocr stops a conversion that needs OCR.
        log.warn(f'PDF OCR: Tesseract 4 or newer is not available, and {PDF_OXIDE_OLD_CALIBRE}. ' + tesseract_install_hint())
        return 'pdf_oxide', None
    log.warn("PDF OCR: Tesseract 4 or newer is not available, so PDFOxide reads the pages. Tesseract makes about "
             "half as many errors and keeps the paragraphs. " + tesseract_install_hint()
             + " Use Tesseract 5.5 or later, because older versions drop some text lines. "
             + tesseract_install_hint(upgrade=True))
    return 'pdf_oxide', None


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
    from calibre_plugins.pdf_ocr import deps

    if not deps.pdf_oxide_supported():
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        raise ValueError(f'PDF OCR: the PDF needs OCR, but OCR is not available: Tesseract is missing or failed, '
                         f'and {deps.PDF_OXIDE_OLD_CALIBRE}. ' + tesseract_install_hint())
    pdf_oxide = deps.load_pdf_oxide(plugin, log)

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
