# The conversion of one PDF: the choice of the route, the book model, OCR and the fallback to calibre's reflow.

import os
import re
import shutil

from calibre.ebooks.conversion.plugins.pdf_input import PDFInput

from calibre_plugins.pdf_ocr import OCR_PDF_ENGINES

# Tesseract gives most correct words a confidence above this, and most misread words a confidence below it.
UNSURE_CONF = 90


def _test_reflow():
    # The e2e test reaches calibre's reflow with this switch, because the route runs only when the book model and Tesseract both fail.
    if os.environ.get('PDF_OCR_TEST_REFLOW'):
        raise RuntimeError('the test switch PDF_OCR_TEST_REFLOW is on')


def convert(plugin, stream, options, file_ext, log, accelerators):
    # Each conversion logs its setup and a summary, so that a user can send a log that explains a problem.
    from calibre_plugins.pdf_ocr import report
    report.start(plugin, options, stream.name, log)
    from calibre_plugins.pdf_ocr import conversion_cache
    conversion_cache.start()
    try:
        if getattr(options, 'pdf_ocr_preview', False):
            from calibre_plugins.pdf_ocr.route import preview_copy
            with preview_copy(stream.name, log) as path, open(path, 'rb') as preview:
                result = _convert(plugin, preview, options, file_ext, log, accelerators, report)
        else:
            result = _convert(plugin, stream, options, file_ext, log, accelerators, report)
        from calibre_plugins.pdf_ocr.repair import structure
        opf = result if isinstance(result, str) and result.endswith('.opf') else None
        structure.clean_titles(os.getcwd(), structure.book_title(options, opf, stream.name), log)
        if plugin.found_language and isinstance(result, str) and result.endswith('.opf'):
            structure.set_language(result, plugin.found_language, log)
    except Exception as e:
        report.finish(log, e)
        raise
    finally:
        conversion_cache.finish()
    report.finish(log)
    return result


def _layer_model(plugin, stream, options, log, lang):
    # The text layer of an OCR program goes into the book model, which finds the blocks of the book better than calibre's reflow.
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.searchable import hidden_text
    plugin.layer_checks['tried'] = True
    try:
        # The reflow route needs the same answers when this route gives up, so they stay on the plugin.
        plugin.layer_checks['searchable'] = hidden_text.is_searchable(stream.name)
        ocr_layer = plugin.layer_checks['searchable']
        if not ocr_layer:
            plugin.layer_checks['ocr'] = ocr_layer = hidden_text.is_ocr_text_layer(stream.name, log)
    except Exception as e:
        log.warn(f'PDF OCR: the text layer check failed ({e}), so the book model reads the text layer and keeps its words')
        # The type of the layer is unknown, so the book keeps all its text, and the reflow route gets plain answers instead of the error.
        plugin.layer_checks.setdefault('searchable', False)
        plugin.layer_checks.setdefault('ocr', False)
        ocr_layer = None
    # A born-digital PDF has the words right, but the book model still joins its split words and finds its page numbers.
    source = 'text layer' if ocr_layer else 'born-digital'
    from calibre_plugins.pdf_ocr.engines.tesseract import book
    before = set(os.listdir(os.getcwd()))
    try:
        _test_reflow()
        result, model = book.convert(plugin, stream, options, log, None, lang, layer=True, born_digital=ocr_layer is False)
        result = _finish_model(plugin, stream, options, log, lang, result, model, source)
        report.note('route', {True: 'OCR', False: 'born-digital', None: 'unknown'}[ocr_layer] + ' text layer, then the book model')
        return result
    except Exception as e:
        log.error(f'PDF OCR: the book model of the text layer failed ({e}), so Tesseract reads the pages, or calibre without Tesseract')
        _remove_new_files(before)
        report.note('text layer model error', str(e))
        plugin.layer_checks['failed'] = True
        return None


# The models of these routes come from OCR of the page images, not from a text layer.
OCR_SOURCES = ('tesseract', 'pdfoxide')


def _finish_model(plugin, stream, options, log, lang, result, model, source):
    from calibre_plugins.pdf_ocr.route import spell_on
    # Only OCR text has OCR errors, so the words of a born-digital PDF stay as they are.
    ocr = source != 'born-digital'
    spell = ocr and spell_on(options, source)
    index = os.path.join(os.getcwd(), 'index.html')
    from calibre_plugins.pdf_ocr.repair import structure, word_repair
    # The model has no chapter words, so the heading repair finds the chapters that the type size does not show.
    structure.repair_html(index, log, heads=False)
    if ocr:
        # This repair splits merged words and repairs words from the text layer with the dictionary, so it downloads it.
        word_repair.repair_html(index, stream.name, lang, log, download=True, join_paragraphs=False,
                                line_splits=model.line_splits, layer_route=source not in OCR_SOURCES,
                                unsure=model.unsure_words(UNSURE_CONF) if source == 'tesseract' else frozenset())
        # A text layer can hold both dashes right, so only the dashes of Tesseract get the measured mark.
        word_repair.repair_dashes(index, lang, log, model if source == 'tesseract' else None)
    if spell:
        from calibre_plugins.pdf_ocr.repair.spelling import correct_html
        correct_html(index, lang, log)
    # A preview has only some pages, so a page list of the printed numbers would point most of them to its start.
    if not getattr(options, 'pdf_ocr_preview', False):
        structure.add_page_map(result, index, model.page_offset, model.page_last, log, model.page_roman)
    # The contents come last, so that they have the chapters of the heading repair too; own TOC options of the user win.
    if not any(getattr(options, name, None) for name in ('level1_toc', 'level2_toc', 'level3_toc', 'use_auto_toc')):
        structure.add_toc(result, index, log, model.toc_extra)
    from calibre_plugins.pdf_ocr import quality
    quality.check(index, lang, log, stream.name, ocr=ocr,
                  autocorrect=bool(getattr(options, 'pdf_ocr_autocorrect', False)), layer_route=source not in OCR_SOURCES)
    return result


def _pass_through(plugin, pdf_engine, stream, options, file_ext, log, accelerators, report):
    # An engine that extracts no text, such as "images", gives OCR nothing to replace, so calibre converts alone.
    text = f'PDF OCR: the calibre PDF engine "{pdf_engine}" extracts no text, so the plugin does no OCR and no repairs'
    ignored = [name for name in ('pdf_ocr_force_ocr', 'pdf_ocr_autocorrect') if getattr(options, name, False)]
    if ignored:
        log.warn(text + '. Ignored options: ' + ', '.join('--' + name.replace('_', '-') for name in ignored))
    else:
        log.info(text)
    report.note('route', f'calibre PDF engine {pdf_engine}, no OCR')
    return PDFInput.convert(plugin, stream, options, file_ext, log, accelerators)


def _remove_new_files(before):
    # calibre adds every file of the folder to the book, so the files of the failed run must go.
    for name in set(os.listdir(os.getcwd())) - before:
        path = os.path.join(os.getcwd(), name)
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)


def _layer_language(plugin, log, report, pages):
    # The repairs and the text layer check need a language, and the text layer shows it without OCR.
    from calibre_plugins.pdf_ocr import language
    # Pages from the middle are enough for the guess, and a large book stays fast.
    middle = pages[max(0, len(pages) // 2 - 10):len(pages) // 2 + 10]
    lang, share = language.guess('\n'.join(middle))
    log.info(f"PDF OCR: the book has no language; the frequent words of the text layer give {lang or 'none'} ({share:.0%})")
    report.note('language found', f"{lang or 'none'} from the frequent words of the text layer")
    report.check(language.found_text(lang, ocr=False), key='language')
    plugin.found_language = lang
    return lang


def _tesseract(plugin, stream, options, log, report, tess, lang, fill, has_layer):
    # Returns the book, or None after a failure, which removed the files of the failed run.
    from calibre_plugins.pdf_ocr.engines import pdfoxide
    from calibre_plugins.pdf_ocr.engines.tesseract import book
    log.info(f'PDF OCR: engine Tesseract ({tess})')
    before = set(os.listdir(os.getcwd()))
    if lang is None:
        # The English model reads a book in another language badly, so a sample of pages selects the model.
        try:
            variant = 'best' if getattr(options, 'pdf_ocr_engine', '') == 'tesseract_best' else 'fast'
            lang = plugin.found_language = book.detect_language(plugin.plugin_path, tess, stream.name, log, variant)
        except Exception as e:
            log.warn(f'PDF OCR: the language search failed ({e}), so Tesseract uses the English model')
            from calibre_plugins.pdf_ocr import language
            report.check(language.found_text(None, ocr=True), key='language')
    try:
        # Only a PDF with a text layer can fill the lines that Tesseract did not read.
        result, model = book.convert(plugin, stream, options, log, tess, lang, use_layer=fill)
    except Exception as e:
        # PDFOxide would give the text layer twice, so a PDF with a text layer goes back to the book model of its text layer.
        log.error(f'PDF OCR: Tesseract failed ({e}), so ' +
                  ('the plugin uses the text layer.' if has_layer else
                   'PDFOxide reads the pages.' if pdfoxide.supported() else 'the conversion stops.'))
        _remove_new_files(before)
        report.note('Tesseract error', str(e))
        return None
    report.note('route', 'Tesseract OCR, then the book model')
    return _finish_model(plugin, stream, options, log, lang, result, model, 'tesseract')


def _pdfoxide(plugin, stream, options, log, report, lang, fill=False):
    # PDFOxide is the last OCR engine, so its errors stop the conversion, but with Force OCR the text layer is still there.
    from calibre_plugins.pdf_ocr.engines.tesseract import book
    log.info('PDF OCR: engine PDFOxide')
    before = set(os.listdir(os.getcwd()))
    try:
        result, model = book.convert(plugin, stream, options, log, None, lang, use_layer=fill, oxide=True)
    except Exception as e:
        if not fill:
            raise
        log.error(f'PDF OCR: PDFOxide failed ({e}), so the plugin uses the text layer.')
        _remove_new_files(before)
        report.note('PDFOxide error', str(e))
        return None
    report.note('route', 'PDFOxide OCR, then the book model')
    return _finish_model(plugin, stream, options, log, lang, result, model, 'pdfoxide')


def _reflow(plugin, stream, options, file_ext, log, accelerators, report, pdf_engine, lang, has_layer):
    # The last route: calibre converts the text layer, and the plugin repairs the headings, the paragraphs and the split words.
    from calibre_plugins.pdf_ocr.searchable import hidden_text
    if has_layer and 'searchable' not in plugin.layer_checks:
        plugin.layer_checks['searchable'] = hidden_text.is_searchable(stream.name)
    searchable = bool(plugin.layer_checks.get('searchable'))
    handled = False
    if searchable:
        from calibre.ebooks.pdf import pdftohtml
        # Only the calibre engine of calibre 9.20 and newer reads invisible text, and the plugin has no own workaround any more.
        handled = pdf_engine == 'calibre' and hasattr(pdftohtml, 'find_ocr_pages')
        if handled:
            text = ('PDF OCR: calibre converts this searchable PDF without its page scans, so the book has no pictures. '
                    'Install Tesseract to get them.')
        else:
            text = ('PDF OCR: the pdftohtml engine and calibre 9.19 and older do not read the invisible text of a searchable PDF, '
                    'so the book can be empty. Install Tesseract, or use the calibre engine of calibre 9.20 or newer.')
        log.warn(text)
        report.check(text[len('PDF OCR: '):])
    result = PDFInput.convert(plugin, stream, options, file_ext, log, accelerators)
    report.note('route', f"calibre text layer, engine {pdf_engine}" + (', searchable PDF' if searchable else ''))
    from calibre_plugins.pdf_ocr.route import spell_on
    index = os.path.join(os.getcwd(), 'index.html')
    spell = spell_on(options, 'text layer')
    # A join of a word split with a hyphen changes no letters, so it uses the dictionary also without autocorrect.
    hidden_text.repair_html(index, lang, searchable, log, handled)
    ocr_layer = searchable or (plugin.layer_checks['ocr'] if 'ocr' in plugin.layer_checks else hidden_text.is_ocr_text_layer(stream.name, log))
    found = (False, None)
    if ocr_layer:
        # The text layer of an OCR program has the same headings as an OCR book; a born-digital PDF stays as calibre makes it.
        from calibre_plugins.pdf_ocr.repair import structure, word_repair
        structure.repair_html(index, log)
        # calibre ends a paragraph at a page break when the next page starts with an indent.
        found = word_repair.join_paragraphs(index, lang, log, download=True)
    # Only an OCR text layer has OCR errors; the text of a born-digital PDF stays as it is.
    if spell and ocr_layer:
        from calibre_plugins.pdf_ocr.repair.spelling import correct_html
        correct_html(index, lang, log, found)
    elif spell:
        log.info('PDF OCR: the text layer is not OCR text, so autocorrect does not change it')
    from calibre_plugins.pdf_ocr import quality
    quality.check(index, lang, log)
    return result


def _convert(plugin, stream, options, file_ext, log, accelerators, report):
    # calibre sets these only in PDFInput.convert, and the PDFOxide route skips it, so a reused plugin keeps old values.
    plugin.is_image_collection, plugin.pages_input = False, None
    plugin.found_language = None
    plugin.layer_checks = {}
    pdf_engine = getattr(options, 'pdf_engine', 'calibre')
    if pdf_engine not in OCR_PDF_ENGINES:
        return _pass_through(plugin, pdf_engine, stream, options, file_ext, log, accelerators, report)
    from calibre_plugins.pdf_ocr.route import book_language, choose_engine, layer_needs_ocr, ocr_decision, ocr_lang
    # The engine matters only for OCR, so a PDF with a text layer does not look for Tesseract unless Force OCR is on.
    engine = tess = None
    if getattr(options, 'pdf_ocr_force_ocr', False):
        engine, tess = choose_engine(options, log, plugin.plugin_path)
    use_ocr, has_layer, pages = ocr_decision(stream.name, options, log, engine)
    fill = has_layer
    lang = ocr_lang(options, log)
    if lang and re.fullmatch(r'[a-z]{2}', lang) and not book_language(options):
        # calibre would write its interface language into a book without one, so the OCR language from the dialog goes there.
        plugin.found_language = lang
    if lang is None and has_layer:
        lang = _layer_language(plugin, log, report, pages)
    if has_layer and not use_ocr and engine is None:
        # A text layer with many errors, for example without diacritics, gives a worse book than OCR of the page images.
        try:
            found = layer_needs_ocr(stream.name, pages, lang, options, log, plugin.plugin_path)
        except Exception as e:
            # The check only chooses the route, so an error in it keeps the text layer.
            log.warn(f'PDF OCR: the text layer check failed ({e}), so the book model reads the text layer')
            found = None
        if found:
            engine, tess = found
            # A bad text layer gives wrong lines where Tesseract found none, such as the OCR marks of a picture.
            use_ocr, fill = True, False
    # The routes in order: the book model of the text layer, Tesseract, PDFOxide, the book model again, calibre's reflow.
    if has_layer and not use_ocr:
        result = _layer_model(plugin, stream, options, log, lang)
        if result is not None:
            return result
        if plugin.layer_checks.get('failed') and engine is None:
            # calibre's reflow of an OCR text layer gives a worse book than OCR, so Tesseract reads the page images.
            try:
                _test_reflow()
                engine, tess = choose_engine(options, log, plugin.plugin_path, oxide=False)
            except Exception as e:
                log.warn(f'PDF OCR: no Tesseract for the failed text layer model ({e}), so calibre converts the text layer')
                engine = tess = None
            use_ocr = engine == 'tesseract'
    if use_ocr and engine is None:
        engine, tess = choose_engine(options, log, plugin.plugin_path)
    if use_ocr and engine == 'tesseract':
        result = _tesseract(plugin, stream, options, log, report, tess, lang, fill, has_layer)
        if result is not None:
            return result
        # Tesseract keeps the language that it found, so the next routes use it too.
        lang = lang or plugin.found_language
        use_ocr = not has_layer
    if use_ocr:
        result = _pdfoxide(plugin, stream, options, log, report, lang, fill)
        if result is not None:
            return result
    if has_layer and 'tried' not in plugin.layer_checks:
        # Tesseract failed on a PDF with a text layer, and the book model of that layer is still better than calibre's reflow.
        result = _layer_model(plugin, stream, options, log, lang)
        if result is not None:
            return result
    return _reflow(plugin, stream, options, file_ext, log, accelerators, report, pdf_engine, lang, has_layer)
