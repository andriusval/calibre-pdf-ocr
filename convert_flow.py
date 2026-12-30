# The conversion of one PDF: the choice of the route, the book model, OCR and the fallback to calibre's reflow.

import os
import re
import shutil

from calibre.ebooks.conversion.plugins.pdf_input import PDFInput

from calibre_plugins.pdf_ocr import OCR_PDF_ENGINES, report

# Tesseract gives most correct words a confidence above this, and most misread words a confidence below it.
UNSURE_CONF = 90


def _test_reflow():
    # The e2e test reaches calibre's reflow with this switch, because the route runs only when the book model and Tesseract both fail.
    if os.environ.get('PDF_OCR_TEST_REFLOW'):
        raise RuntimeError('the test switch PDF_OCR_TEST_REFLOW is on')


def convert(plugin, stream, options, file_ext, log, accelerators):
    from calibre_plugins.pdf_ocr import OLD_ENGINES, downloads
    engine = getattr(options, 'pdf_ocr_engine', '')
    options.pdf_ocr_engine = OLD_ENGINES.get(engine, engine)
    # Each conversion logs its setup and a summary, so that a user can send a log that explains a problem.
    report.start(plugin, options, stream.name, log)
    downloads.remove_old_library(log)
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
    from calibre_plugins.pdf_ocr.model.convert import convert as convert_model
    from calibre_plugins.pdf_ocr.route import page_engine, vote_engine

    def make(pictures):
        from calibre_plugins.pdf_ocr.model import layer_model
        model = layer_model.layer_book(stream.name, lang, log, pictures, ocr_layer is False)
        # Only OCR text can lose marks and lines, so the words of a born-digital PDF stay as they are.
        if ocr_layer is not False and not getattr(options, 'pdf_ocr_preview', False):
            from calibre_plugins.pdf_ocr.searchable import first_letters, foreign_lines, lost_lines, mark_vote
            letters = {}
            try:
                with report.part(0.4, 'Checking the lines in other languages'):
                    foreign_lines.read(model, plugin, stream.name, options, log, lang, lambda: vote_engine(options, plugin.plugin_path, lang, log))
            except Exception as e:
                log.warn(f'PDF OCR: the second read of the lines in other languages failed, so the layer lines stay as they are: {e}')
            try:
                with report.part(0.5, 'Checking the marks of the letters'):
                    mark_vote.vote(model, vote_engine(options, plugin.plugin_path, lang, log), plugin.plugin_path, stream.name, lang, log)
            except Exception as e:
                # The layer words are still a book, so a failed check keeps them.
                log.warn(f'PDF OCR: the mark check of the text layer failed, so the layer words stay: {e}')
            try:
                with report.part(0.6, 'Looking for lost lines'):
                    lost_lines.read(model, plugin, stream.name, options, log, lang, lambda: vote_engine(options, plugin.plugin_path, lang, log), pictures is not None, letters)
            except Exception as e:
                log.warn(f'PDF OCR: the search for lost lines failed, so the layer lines stay as they are: {e}')
            try:
                with report.part(0.65, 'Looking for large first letters'):
                    first_letters.read(model, letters, plugin, stream.name, lang, log)
            except Exception as e:
                # A book without a large letter is still a book, so a failed read keeps the lines.
                log.warn(f'PDF OCR: the read of the large first letters failed, so the lines stay as they are: {e}')
            if lang:
                from calibre_plugins.pdf_ocr.engines.tesseract import read_layer_names
                with report.part(0.75, 'Checking the words of other languages'):
                    read_layer_names(model, plugin, stream.name, lang, log)
        from calibre_plugins.pdf_ocr.searchable import scan_pages
        try:
            with report.part(0.95, 'Reading the pages without text'):
                scan_pages.read(model, plugin, stream.name, options, log, lang, pictures, lambda: page_engine(options, log, plugin.plugin_path, lang))
        except Exception as e:
            # The pages with a text layer are still a book, but the user must know that some pages have no text.
            log.warn(f'PDF OCR: OCR of the pages without text failed, so they stay as pictures: {e}')
            report.check('OCR of the pages without text failed, so make sure that the book has the text of all pages.')
        return model
    before = set(os.listdir(os.getcwd()))
    try:
        _test_reflow()
        result, model = convert_model(stream, options, log, lang, 'text layer', make)
        result = _finish_model(plugin, stream, options, log, lang, result, model, source)
        report.note('route', {True: 'OCR', False: 'born-digital', None: 'unknown'}[ocr_layer] + ' text layer, then the book model')
        return result
    except Exception as e:
        log.error(f'PDF OCR: the book model of the text layer failed ({e}), so Tesseract reads the pages, or calibre without Tesseract')
        _remove_new_files(before)
        report.note('text layer model error', str(e))
        plugin.layer_checks['failed'] = True
        return None


def _finish_model(plugin, stream, options, log, lang, result, model, source, engine=None):
    # With an engine, the words come from OCR of the page images, not from the text layer.
    from calibre_plugins.pdf_ocr.route import spell_on
    # Only OCR text has OCR errors, so the words of a born-digital PDF stay as they are.
    ocr = source != 'born-digital'
    spell = (ocr or model.has_scans()) and spell_on(options, source if ocr else 'scanned pages')
    index = os.path.join(os.getcwd(), 'index.html')
    report.step('Repairing the text', 1)
    from calibre_plugins.pdf_ocr.repair import structure, word_repair

    def repair(path, pdf_path=None, scans=frozenset()):
        # This repair splits merged words and repairs words from the text layer with the dictionary, so it downloads it.
        word_repair.repair_html(path, pdf_path, lang, log, line_splits=model.line_splits, foreign=model.foreign, layer_route=engine is None and pdf_path is not None,
                                unsure=model.unsure_words(UNSURE_CONF), scans=scans)
        # The width of a dash needs measured words, and the word boxes of a text layer are estimates.
        word_repair.repair_dashes(path, lang, log, model if model.measured() else None)
        if spell:
            from calibre_plugins.pdf_ocr.repair.spelling import correct_html
            correct_html(path, lang, log)
    # The scanned pages of a born-digital PDF need the repairs, but its other words are right.
    scans = word_repair.repair_scans(index, log, None if ocr else repair)
    # The model has no chapter words, so the heading repair finds the chapters that the type size does not show.
    structure.repair_html(index, log, heads=False)
    if ocr:
        repair(index, stream.name, scans)
        if engine is None:
            word_repair.repair_ellipses(index, log)
    # A preview has only some pages, so a page list of the printed numbers would point most of them to its start.
    if not getattr(options, 'pdf_ocr_preview', False):
        structure.add_page_map(result, index, model.page_offset, model.page_last, log, model.page_roman, model.page_parts)
    # The contents come last, so that they have the chapters of the heading repair too; own TOC options of the user win.
    if not any(getattr(options, name, None) for name in ('level1_toc', 'level2_toc', 'level3_toc', 'use_auto_toc')):
        structure.add_toc(result, index, log, model.toc_extra)
    from calibre_plugins.pdf_ocr import quality
    quality.check(index, lang, log, stream.name, ocr=ocr,
                  autocorrect=bool(getattr(options, 'pdf_ocr_autocorrect', False)), layer_route=engine is None)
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
    lang, share = language.of_text('\n'.join(middle))
    log.info(f"PDF OCR: the book has no language; the frequent words of the text layer give {lang or 'none'} ({share:.0%})")
    report.note('language found', f"{lang or 'none'} from the frequent words of the text layer")
    report.check(language.found_text(lang), key='language')
    plugin.found_language = lang
    return lang


# An OCR run after a failed one gets the rest of the progress, so that it does not stand still.
@report.part(1)
def _ocr(plugin, stream, options, log, report, engine, lang, fill, has_layer, backup=None):
    # Returns the book, or None after a failure that leaves the text layer or the backup engine; it removed the files of the failed run.
    from calibre_plugins.pdf_ocr.model.convert import convert as convert_model
    log.info(f'PDF OCR: engine {engine}')
    before = set(os.listdir(os.getcwd()))
    # An engine that cannot run gives its install hint in the next step, so the search must not download it first.
    if lang is None and engine.ready():
        # The default model reads a book in another language badly, so a sample of pages selects the model.
        from calibre_plugins.pdf_ocr import language
        try:
            lang = plugin.found_language = language.find(engine, plugin.plugin_path, stream.name, log)
        except Exception as e:
            log.warn(f'PDF OCR: the language search failed ({e}), so {engine.title} uses {engine.default_model}')
            report.check(language.found_text(None, engine.default_model), key='language')
        if not engine.reads(lang):
            from calibre_plugins.pdf_ocr.route import choose_engine
            other = choose_engine(options, log, plugin.plugin_path, lang=lang)
            if other.reads(lang):
                # A book with some wrong letters is better than no book, so this engine is the backup of the other one.
                result = _ocr(plugin, stream, options, log, report, other, lang, fill, has_layer, engine)
                if result is not None or has_layer:
                    return result
    try:
        result, model = convert_model(stream, options, log, lang, engine.source, lambda pictures: engine.book_model(
            plugin, stream.name, options, log, lang, pictures, fill))
    except Exception as e:
        if not has_layer and backup is None:
            raise
        # The text layer is still a book, so a PDF with a text layer goes back to it and not to the backup engine.
        log.error(f'PDF OCR: {engine.title} failed ({e}), so ' +
                  ('the plugin uses the text layer.' if has_layer else
                   f'{backup.title} reads the pages.' if backup.ready() else 'the conversion stops.'))
        _remove_new_files(before)
        report.note(f'{engine.title} error', str(e))
        return None
    report.note('route', f'OCR with {engine.title}, then the book model')
    return _finish_model(plugin, stream, options, log, lang, result, model, engine.source, engine)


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
    report.step('Converting the text layer', 0.8)
    result = PDFInput.convert(plugin, stream, options, file_ext, log, accelerators)
    report.step('Repairing the text', 1)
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
        found = word_repair.join_paragraphs(index, lang, log)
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
    # calibre sets these only in PDFInput.convert, and the OCR routes skip it, so a reused plugin keeps old values.
    plugin.is_image_collection, plugin.pages_input = False, None
    plugin.found_language = None
    plugin.layer_checks = {}
    pdf_engine = getattr(options, 'pdf_engine', 'calibre')
    if pdf_engine not in OCR_PDF_ENGINES:
        return _pass_through(plugin, pdf_engine, stream, options, file_ext, log, accelerators, report)
    from calibre_plugins.pdf_ocr.route import book_language, choose_engine, layer_needs_ocr, ocr_decision, ocr_lang
    # The engine matters only for OCR, so a PDF with a text layer does not look for Tesseract unless Force OCR is on.
    engine, lang = None, ocr_lang(options, log)
    asked = lang
    if getattr(options, 'pdf_ocr_force_ocr', False):
        engine = choose_engine(options, log, plugin.plugin_path, lang=lang)
    use_ocr, has_layer, pages = ocr_decision(stream.name, options, log, engine)
    fill = has_layer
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
            engine, asked = found, lang
            # A bad text layer gives wrong lines where Tesseract found none, such as the OCR marks of a picture.
            use_ocr, fill = True, False
    # The routes in order: the book model of the text layer, Tesseract, PaddleOCR, the book model again, calibre's reflow.
    if has_layer and not use_ocr:
        result = _layer_model(plugin, stream, options, log, lang)
        if result is not None:
            return result
        if plugin.layer_checks.get('failed') and engine is None:
            # calibre's reflow of an OCR text layer gives a worse book than OCR, so Tesseract reads the page images.
            try:
                _test_reflow()
                engine = choose_engine(options, log, plugin.plugin_path, tesseract_only=True, lang=lang)
            except Exception as e:
                log.warn(f'PDF OCR: no Tesseract for the failed text layer model ({e}), so calibre converts the text layer')
                engine = None
            use_ocr = engine is not None
    if use_ocr:
        from calibre_plugins.pdf_ocr.engines.paddle import Paddle
        # The text layer can show the language only after the choice of the engine.
        if engine is None or asked != lang and not engine.reads(lang):
            engine = choose_engine(options, log, plugin.plugin_path, lang=lang)
        # PaddleOCR needs no installed program, so it is the last engine for a PDF without a text layer.
        backup = None if has_layer or not engine.needs_program else Paddle()
        result = _ocr(plugin, stream, options, log, report, engine, lang, fill, has_layer, backup)
        # A failed engine keeps the language that it found, so the next routes use it too.
        lang = lang or plugin.found_language
        if result is None and backup is not None:
            result = _ocr(plugin, stream, options, log, report, backup, lang, fill, has_layer)
        if result is not None:
            return result
    if has_layer and 'tried' not in plugin.layer_checks:
        # Tesseract failed on a PDF with a text layer, and the book model of that layer is still better than calibre's reflow.
        result = _layer_model(plugin, stream, options, log, lang)
        if result is not None:
            return result
    return _reflow(plugin, stream, options, file_ext, log, accelerators, report, pdf_engine, lang, has_layer)
