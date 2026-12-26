# The route of a PDF: the text layer check, the choice of the OCR engine, the language and the preview copy.

import os
import re
from contextlib import contextmanager
from calibre_plugins.pdf_ocr import conversion_cache

# A preview converts this many pages from the middle of the PDF.
PREVIEW_PAGES = 10
# Above this share of unknown words, Tesseract reads sample pages, because an old language also has many unknown words.
LAYER_MAX_UNKNOWN = 0.10
LAYER_SAMPLE_PAGES = 3
# The OCR route is much slower, so the sample must have at most half of the unknown words of the text layer.
LAYER_GAIN = 0.5
# Usual text has 2-12 % 1-letter words; a layer of split words such as "M uham m ad" has many more.
LAYER_MAX_ONE_LETTER = 0.2
# A good layer has almost no junk characters, but a broken font map gives many.
LAYER_MAX_JUNK = 0.005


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




def _text_pages(pdf_path, log):
    # The text layer model and the word repairs read the same text again, so one run serves the whole conversion.
    from calibre_plugins.pdf_ocr import conversion_cache
    out = conversion_cache.pdf_output('pdftotext', pdf_path, lambda: _pdftotext(pdf_path, log))
    if out is None:
        return None
    pages = out.decode('utf-8', 'replace').split('\f')
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def _pdftotext(pdf_path, log):
    # calibre ships pdftotext, so the check of the text layer needs no download.
    import subprocess
    import tempfile
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT, popen
    from calibre_plugins.pdf_ocr.page.common import TOOL_TIMEOUT
    with tempfile.TemporaryDirectory() as tdir:
        try:
            # poppler on Windows cannot open a non-ASCII path, so it reads a copy with a short name, as calibre does.
            conversion_cache.place_pdf(pdf_path, tdir)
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
    return out


# Returns (use OCR, has a text layer, page texts); with no OCR, calibre's own PDF Input converts the PDF.
def ocr_decision(pdf_path, options, log, engine=None):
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
        if engine is not None and engine.ready():
            name = engine.title
            log.info(f"PDF OCR: Force OCR is on, so {name} reads the page images. The text layer fills the lines that {name} does not read and repairs some OCR words.")
            return True, True, pages
        # choose_engine already gave the warning about the missing OCR engine.
        log.info('PDF OCR: Force OCR cannot run without an OCR engine, so the book model reads the text layer.')
    return not has_layer, has_layer, pages


def _joined(text):
    # The parts of a word split at a line end are unknown words, so both texts join them before the count.
    return re.sub(r'([^\W\d_])[-\xad]\s*\n\s*(?=[^\W\d_])', r'\1', text)


def layer_needs_ocr(pdf_path, pages, lang_code, options, log, plugin_path):
    # Returns the engine when it reads clearly better than the text layer, for example a layer without diacritics.
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.language import CODE_PAGE, own_letters
    from calibre_plugins.pdf_ocr.quality import layer_signals, unknown_share
    texts = {n: t for n, t in enumerate(pages, 1) if len(''.join(t.split())) >= 50}
    from calibre_plugins.pdf_ocr.repair.word_repair import script_traits
    cased, spaced = script_traits(' '.join(texts.values()))
    # In a script without spaces or capitals, a word pattern finds phrases or names, as in the quality check.
    if not (cased and spaced):
        return None
    # Without a language, each text could select another dictionary, and OCR would use its default model.
    if not lang_code:
        report.note('text layer check', 'none, no book language')
        return None
    # The book model gives these letters too, so they are no reason for OCR.
    marked = own_letters('\n'.join(texts.values()), lang_code) != '\n'.join(texts.values())
    texts = {n: t.translate(CODE_PAGE) for n, t in texts.items()} if marked else texts
    whole = _joined(' '.join(texts.values()))
    from calibre_plugins.pdf_ocr.repair.word_repair import LETTERS_RE as WORD_RE
    from calibre_plugins.pdf_ocr.repair.spelling import find_dictionary
    # Without a dictionary, a layer without diacritics looks good, so the check downloads it once, as autocorrect does.
    d = find_dictionary(lang_code, WORD_RE.findall(whole), log, download=True)
    if d is None:
        report.note('text layer check', 'none, no spelling dictionary')
        return None
    # All counts use one dictionary, so that their comparison is fair.
    layer = unknown_share(whole, lang_code, log, d)
    one, junk = layer_signals(whole)
    # A layer of single letters has no long lower-case words, so the unknown words alone do not show it.
    split = one > LAYER_MAX_ONE_LETTER or junk > LAYER_MAX_JUNK
    signals = f'{one:.1%} 1-letter words, {junk:.2%} junk characters'
    if not split and (layer is None or layer <= LAYER_MAX_UNKNOWN):
        report.note('text layer check', ('no lower-case words' if layer is None else f'{layer:.1%} unknown words') + f', {signals}')
        return None
    engine = page_engine(options, log, plugin_path, lang_code)
    if engine is None or not engine.ready():
        report.note('text layer check', f'{layer or 0:.1%} unknown words, no OCR engine')
        return None
    # Pages from several parts of the book avoid the title pages, and one bad or good part does not decide for the whole book.
    numbers = sorted(texts)
    numbers = sorted({numbers[len(numbers) * (k + 1) // (LAYER_SAMPLE_PAGES + 1)] for k in range(LAYER_SAMPLE_PAGES)})
    try:
        ocr_text = _joined('\n'.join(t for t, _ in engine.sample(plugin_path, pdf_path, lang_code, numbers, log)))
        ocr = unknown_share(ocr_text, lang_code, log, d)
    except Exception as e:
        # The text layer is still a book, so a failed sample keeps the usual route.
        log.warn(f'PDF OCR: {engine.title} could not read the sample pages ({e}), so the book model reads the text layer')
        return None
    layer_text = _joined('\n'.join(texts[n] for n in numbers))
    sample = unknown_share(layer_text, lang_code, log, d)
    share = lambda v: 'no lower-case words' if v is None else f'{v:.1%} unknown words'
    text = f'{share(sample)} in the text layer, {share(ocr)} in the {engine.title} text of pages {", ".join(str(report.pdf_page(n)) for n in numbers)}'
    # An old language or dialect has many unknown words also in the OCR text, so only a clear gain changes the route.
    better = ocr is not None and sample is not None and ocr <= sample * LAYER_GAIN
    if split and not better:
        # Split words and junk count as errors too, because the unknown words miss the pieces of one or two letters.
        bad = sum(layer_signals(layer_text)) + (sample or 0)
        good = sum(layer_signals(ocr_text)) + (ocr or 0)
        text += f'; with the 1-letter words and the junk characters, {bad:.1%} in the text layer and {good:.1%} in the {engine.title} text'
        better = good <= bad * LAYER_GAIN
    report.note('text layer check', text + (f', so {engine.title} reads the book' if better else ''))
    if better:
        report.check(f'The text layer of the PDF had many wrong words, so {engine.title} read the page images. Force OCR is not needed.')
    log.info(f'PDF OCR: {text}, so ' + (f'{engine.title} reads the page images'
                                        if better else 'the book model reads the text layer'))
    return engine if better else None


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


def page_engine(options, log, plugin_path, lang=None):
    # A few pages of a PDF with a text layer are no reason for a large download, so only the selected engine can start it.
    from calibre_plugins.pdf_ocr.engines import paddle
    return choose_engine(options, log, plugin_path, tesseract_only=not paddle.chosen(options), lang=lang)


def vote_engine(options, plugin_path, lang_code, log):
    # The mark check only improves a good text layer, so it never downloads the models or Tesseract.
    from calibre_plugins.pdf_ocr.engines import paddle
    from calibre_plugins.pdf_ocr.engines.tesseract import Tesseract
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import installed_tesseract
    if paddle.chosen(options) and paddle.supported() and paddle.Paddle().reads(lang_code):
        return paddle.Paddle() if paddle.models_installed(lang_code) else None
    path = installed_tesseract(plugin_path, log)[0]
    return Tesseract(path, options) if path else None


def choose_engine(options, log, plugin_path=None, tesseract_only=False, lang=None):
    # Returns an Engine; Tesseract falls back to PaddleOCR only if it is not available, and with tesseract_only the answer is Tesseract or None.
    from calibre_plugins.pdf_ocr.engines import paddle
    from calibre_plugins.pdf_ocr.engines.tesseract import Tesseract
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import RECOMMENDED_VERSION, program_version, bundled_tesseract, find_tesseract
    if paddle.chosen(options):
        if paddle.supported() and paddle.Paddle().reads(lang):
            return None if tesseract_only else paddle.Paddle()
        reason = f'PaddleOCR does not have all letters of the language {lang}' if paddle.supported() else paddle.OLD_CALIBRE
        log.warn(f'PDF OCR: {reason}, so the plugin looks for Tesseract.')
    path, version, _ = find_tesseract()
    from calibre_plugins.pdf_ocr import report
    source = ''
    # An old or missing Tesseract gives way to the plugin's own build, which exists only for Windows.
    if plugin_path and (not path or version[:2] < RECOMMENDED_VERSION):
        own = bundled_tesseract(plugin_path, log)
        own_version = program_version(own) if own else None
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
        return Tesseract(path, options)
    report.note('Tesseract', 'not found')
    from calibre_plugins.pdf_ocr import tesseract_install_hint
    if tesseract_only:
        log.warn('PDF OCR: Tesseract 4 or newer is not available, so it reads no pages. ' + tesseract_install_hint())
        return None
    if not paddle.supported():
        # calibre converts a PDF with a text layer, and the PaddleOCR route stops a conversion that needs OCR.
        log.warn(f'PDF OCR: Tesseract 4 or newer is not available, and {paddle.OLD_CALIBRE}. ' + tesseract_install_hint())
        return paddle.Paddle()
    log.warn("PDF OCR: Tesseract 4 or newer is not available, so PaddleOCR reads the pages. Tesseract makes fewer "
             "word errors in Latin-script languages. " + tesseract_install_hint()
             + " Use Tesseract 5.5 or later, because older versions drop some text lines. "
             + tesseract_install_hint(upgrade=True))
    return paddle.Paddle()
