"""PDF OCR Converter — calibre's PDF Input with an OCR engine for scanned PDFs.

Loading this module must stay cheap: Calibre imports every plugin on each
start (GUI, calibre-debug, ebook-convert, every worker process). Anything
heavy — downloading the pdf_oxide wheel, loading pdf_oxide / onnxruntime,
downloading OCR models — happens in convert() via engines/pdfoxide/deps.py.
"""

import os
import re
import shutil

from calibre.customize.conversion import OptionRecommendation
from calibre.ebooks.conversion.plugins.pdf_input import PDFInput

# The recognition model folders on HuggingFace (monkt/paddleocr-onnx, languages/).
OCR_MODELS = ('latin', 'english', 'eslav', 'greek', 'arabic', 'chinese',
              'korean', 'hindi', 'tamil', 'telugu', 'thai')

# The options that this plugin adds to the options of calibre's PDF Input, in the order of the Convert dialog.
OCR_OPTIONS = ('pdf_ocr_engine', 'pdf_ocr_language', 'pdf_ocr_force_ocr', 'pdf_ocr_autocorrect', 'pdf_ocr_preview')

# The calibre PDF engines that extract text, so OCR can replace it; calibre after 9.19 adds "images", which does not.
OCR_PDF_ENGINES = ('calibre', 'pdftohtml')

# calibre shows the option help as the tool tip and in the help panel of the Convert dialog, so it is for users.
PREVIEW_HELP = ('Convert only 10 pages from the middle of the PDF, to check the OCR settings, the language and the '
                'paragraphs before a long conversion. Turn it off for the whole book.')

FORCE_HELP = ('Read the page images with OCR also for a searchable PDF, which already has invisible text from an '
              'earlier OCR (for example from ABBYY FineReader or OCRmyPDF). Use it when that text has many errors. '
              'With Tesseract, the text of the PDF fills in the lines that OCR missed, for example an underlined '
              'heading, and repairs some OCR words. Without this option, the plugin uses Tesseract itself when OCR of a few sample pages is clearly better than the text of the PDF. With PDFOxide, this option has no effect yet: the text layer goes '
              'into the book model, as without this option, and the log shows a warning.')


# The OCR engines, with the text that the Convert dialog shows for them.
OCR_ENGINES = (
    ('tesseract', 'Tesseract fast (best accuracy for Latin-script languages)'),
    ('tesseract_best', 'Tesseract best (slow)'),
    ('pdf_oxide', 'PDFOxide (better accuracy for non-Latin scripts, uses PaddleOCR models)'),
)

# Both Tesseract choices run the same program, so they share the text about it.
TESSERACT_TIP = ('Tesseract: more accurate for Latin-script languages. In our test of 65 Lithuanian book pages, it had '
                 '4.8 % character errors, against 9.8 % for PDFOxide, and it keeps marks such as ą, ė, į. It gives '
                 'each line with its position, so the plugin makes paragraphs. On Windows, the plugin downloads '
                 'Tesseract if Tesseract 5.5 or newer is not installed. On macOS and Linux, you install it.')

# The strong and weak points of each engine, for the option help and the tool tips of the Convert dialog.
ENGINE_TIPS = {
    'tesseract': ('Tesseract fast uses the tessdata_fast language models. In our test of a 364-page book with '
                  'Tesseract 5.5.5, it read about 0.6 s per page and CPU thread, and its text was as good as that '
                  'of the best models. ' + TESSERACT_TIP),
    'tesseract_best': ('Tesseract best uses the tessdata_best language models, which are larger. In the same test, '
                       'it read about 1.5 s per page and CPU thread, about 2.4 times slower than the fast models. '
                       'Try it when the fast models give too many errors. ' + TESSERACT_TIP),
    'pdf_oxide': ('PDFOxide: PaddleOCR models, also for scripts such as Cyrillic, Greek, Arabic, Chinese and Thai. '
                  'The plugin downloads it and uses the ONNX Runtime of calibre. Weak points: more '
                  'errors for Latin-script languages, it often loses marks (ą to a), each page becomes one '
                  'paragraph, and Force OCR does not work yet for a PDF with a text layer. It needs calibre 9.0 or newer.'),
}


# The package command of each Linux family; a distribution names its family in ID or ID_LIKE of /etc/os-release.
LINUX_INSTALL = (
    (('debian', 'ubuntu'), 'run "sudo apt install tesseract-ocr"'),
    # RHEL and its rebuilds have Tesseract only in EPEL, and their ID_LIKE also names fedora, so they come first.
    (('rhel', 'centos'), 'run "sudo dnf install epel-release", then "sudo dnf install tesseract"'),
    (('fedora',), 'run "sudo dnf install tesseract"'),
    (('arch',), 'run "sudo pacman -S tesseract"'),
    (('suse', 'opensuse'), 'run "sudo zypper install tesseract-ocr"'),
)

# Every install text ends with this, because users often install language packages that the plugin does not use.
NO_LANGUAGE_PACKAGES = ' You do not need language packages: the plugin downloads the language models itself.'


def linux_distribution():
    # Returns the name and the ID words of the distribution, or ('Linux', set()) when os-release is missing.
    fields = {}
    # The os-release specification names /usr/lib/os-release as the fallback when /etc/os-release is missing.
    for path in ('/etc/os-release', '/usr/lib/os-release'):
        try:
            with open(path, encoding='utf-8') as f:
                for line in f:
                    key, _, value = line.strip().partition('=')
                    fields[key] = value.strip('"\'')
            break
        except OSError:
            continue
    ids = set((fields.get('ID', '') + ' ' + fields.get('ID_LIKE', '')).lower().split())
    return fields.get('NAME') or 'Linux', ids


def tesseract_install_hint(upgrade=False):
    # Only the steps of the user's system, so that the hint stays short; upgrade=True is for a Tesseract older than 5.5.
    from calibre.constants import ismacos, iswindows
    if iswindows:
        # The plugin downloads Tesseract itself on Windows, so this text helps only when the download failed.
        return ('The plugin downloads Tesseract itself; check the network if the download failed. Or install Tesseract '
                'from https://github.com/tesseract-ocr/tesseract/releases into C:\\Program Files\\Tesseract-OCR.'
                + NO_LANGUAGE_PACKAGES)
    if ismacos:
        return ('Run "brew upgrade tesseract" in a Terminal.' if upgrade else
                'To install Tesseract, install Homebrew from https://brew.sh, then run "brew install tesseract" in a '
                'Terminal.' + NO_LANGUAGE_PACKAGES)
    name, ids = linux_distribution()
    steps = next((text for family, text in LINUX_INSTALL if ids & set(family)), None)
    if upgrade:
        # The package of an older release is often older than 5.5, so the hint names a source of 5.5.
        release = name if ids else 'the distribution'
        return f'For Tesseract 5.5, run "conda install -c conda-forge tesseract", or use a newer release of {release}.'
    if steps:
        return f'To install Tesseract on {name}, {steps}.' + NO_LANGUAGE_PACKAGES
    return ('To install Tesseract, use the package manager of the distribution (package "tesseract" or '
            '"tesseract-ocr").' + NO_LANGUAGE_PACKAGES)


# The subclass keeps calibre's options, text conversion and later steps, and only adds OCR.
class PDFOCRPlugin(PDFInput):
    name        = 'PDF OCR Converter'
    author      = 'Andrius'
    version     = (1, 24, 0)
    description = ('calibre\'s PDF Input with OCR for scanned PDFs. A PDF with a text layer goes into the same '
                   'book model as an OCR book; OCR uses Tesseract or PDFOxide.')
    file_types  = {'pdf'}
    supported_platforms = ['windows', 'osx', 'linux']
    # calibre 7.20 is the first version with the pdf_engine option; PDFOxide checks for calibre 9.0 itself.
    minimum_calibre_version = (7, 20, 0)
    commit_name = 'pdf_ocr_input'

    options = PDFInput.options | {
        OptionRecommendation(
            name='pdf_ocr_engine',
            recommended_value='tesseract',
            choices=[k for k, _ in OCR_ENGINES],
            help='The OCR engine. "tesseract": Tesseract with the fast models, best accuracy for Latin-script '
                 'languages. "tesseract_best": Tesseract with the best models, slow. "pdf_oxide": better accuracy '
                 'for non-Latin scripts, uses PaddleOCR models.\n' + ENGINE_TIPS['tesseract'] + '\n'
                 + ENGINE_TIPS['tesseract_best'] + '\n' + ENGINE_TIPS['pdf_oxide']
        ),
        OptionRecommendation(
            name='pdf_ocr_language',
            recommended_value='auto',
            help='The OCR language as an ISO 639-1 code, for example lt, de or ru. "auto": the language of the '
                 'book. Tesseract uses the model of this language. PDFOxide uses the model of its script, for '
                 'example latin for lt and de, eslav for ru and uk.'
        ),
        OptionRecommendation(
            name='pdf_ocr_force_ocr',
            recommended_value=False,
            help=FORCE_HELP
        ),
        OptionRecommendation(
            name='pdf_ocr_preview',
            recommended_value=False,
            help=PREVIEW_HELP
        ),
        OptionRecommendation(
            name='pdf_ocr_autocorrect',
            recommended_value=False,
            help='Autocorrect the words with the spelling dictionary of the OCR language. A word that the '
                 'dictionary does not know changes to one clear dictionary word, for example a missing accent mark '
                 '(pradejo -> pradėjo). Recommended for PDFOxide, which often loses accent marks. It works also for '
                 'Tesseract and, without Force OCR, for the text layer of a searchable PDF. In our test, it did '
                 'not reduce the errors of Tesseract. If calibre has no dictionary for the language, the plugin '
                 'downloads it once from the LibreOffice dictionaries, and calibre keeps it.'
        ),
    }

    def gui_configuration_widget(self, parent, get_option_by_name, get_option_help, db, book_id=None):
        # Imported only when the Convert dialog is opened (Qt is not needed otherwise)
        from calibre_plugins.pdf_ocr.pdf_ocr_converter import PluginWidget
        return PluginWidget(parent, get_option_by_name, get_option_help, db, book_id)

    def convert(self, stream, options, file_ext, log, accelerators):
        # Each conversion logs its setup and a summary, so that a user can send a log that explains a problem.
        from calibre_plugins.pdf_ocr import report
        report.start(self, options, stream.name, log)
        from calibre_plugins.pdf_ocr import conversion_cache
        conversion_cache.start()
        try:
            if getattr(options, 'pdf_ocr_preview', False):
                from calibre_plugins.pdf_ocr.route import preview_copy
                with preview_copy(stream.name, log) as path, open(path, 'rb') as preview:
                    result = self._convert(preview, options, file_ext, log, accelerators, report)
            else:
                result = self._convert(stream, options, file_ext, log, accelerators, report)
            from calibre_plugins.pdf_ocr.repair import structure
            opf = result if isinstance(result, str) and result.endswith('.opf') else None
            structure.clean_titles(os.getcwd(), structure.book_title(options, opf, stream.name), log)
            if self.found_language and isinstance(result, str) and result.endswith('.opf'):
                structure.set_language(result, self.found_language, log)
        except Exception as e:
            report.finish(log, e)
            raise
        finally:
            conversion_cache.finish()
        report.finish(log)
        return result

    def _layer_model(self, stream, options, log, lang):
        # The text layer of an OCR program goes into the book model, which finds the blocks of the book better than calibre's reflow.
        from calibre_plugins.pdf_ocr import report
        from calibre_plugins.pdf_ocr.searchable import hidden_text
        self.layer_checks['tried'] = True
        try:
            # The reflow route needs the same answers when this route gives up, so they stay on the plugin.
            self.layer_checks['searchable'] = hidden_text.is_searchable(stream.name)
            ocr_layer = self.layer_checks['searchable']
            if not ocr_layer:
                self.layer_checks['ocr'] = ocr_layer = hidden_text.is_ocr_text_layer(stream.name, log)
        except Exception as e:
            log.warn(f'PDF OCR: the text layer check failed ({e}), so the book model reads the text layer and keeps its words')
            # The type of the layer is unknown, so the book keeps all its text, and the reflow route gets plain answers instead of the error.
            self.layer_checks.setdefault('searchable', False)
            self.layer_checks.setdefault('ocr', False)
            ocr_layer = None
        # A born-digital PDF has the words right, but the book model still joins its split words and finds its page numbers.
        source = 'text layer' if ocr_layer else 'born-digital'
        from calibre_plugins.pdf_ocr.engines.tesseract import book
        before = set(os.listdir(os.getcwd()))
        try:
            result, model = book.convert(self, stream, options, log, None, lang, layer=True, born_digital=ocr_layer is False)
            result = self._finish_model(stream, options, log, lang, result, model, source)
            report.note('route', {True: 'OCR', False: 'born-digital', None: 'unknown'}[ocr_layer] + ' text layer, then the book model')
            return result
        except Exception as e:
            log.error(f'PDF OCR: the book model of the text layer failed ({e}), so Tesseract reads the pages, or calibre without Tesseract')
            # calibre adds every file of the folder to the book, so the files of the failed run must go.
            for name in set(os.listdir(os.getcwd())) - before:
                path = os.path.join(os.getcwd(), name)
                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
            report.note('text layer model error', str(e))
            self.layer_checks['failed'] = True
            return None

    def _finish_model(self, stream, options, log, lang, result, model, source):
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
                                    line_splits=model.line_splits, layer_route=source != 'tesseract')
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
                      autocorrect=bool(getattr(options, 'pdf_ocr_autocorrect', False)), layer_route=source != 'tesseract')
        return result

    def _pass_through(self, pdf_engine, stream, options, file_ext, log, accelerators, report):
        # An engine that extracts no text, such as "images", gives OCR nothing to replace, so calibre converts alone.
        text = f'PDF OCR: the calibre PDF engine "{pdf_engine}" extracts no text, so the plugin does no OCR and no repairs'
        ignored = [name for name in ('pdf_ocr_force_ocr', 'pdf_ocr_autocorrect') if getattr(options, name, False)]
        if ignored:
            log.warn(text + '. Ignored options: ' + ', '.join('--' + name.replace('_', '-') for name in ignored))
        else:
            log.info(text)
        report.note('route', f'calibre PDF engine {pdf_engine}, no OCR')
        return PDFInput.convert(self, stream, options, file_ext, log, accelerators)

    def _convert(self, stream, options, file_ext, log, accelerators, report):
        # calibre sets these only in PDFInput.convert, and the PDFOxide route skips it, so a reused plugin keeps old values.
        self.is_image_collection, self.pages_input = False, None
        self.found_language = None
        self.layer_checks = {}
        pdf_engine = getattr(options, 'pdf_engine', 'calibre')
        if pdf_engine not in OCR_PDF_ENGINES:
            return self._pass_through(pdf_engine, stream, options, file_ext, log, accelerators, report)
        from calibre_plugins.pdf_ocr.engines import pdfoxide
        from calibre_plugins.pdf_ocr.route import choose_engine, ocr_decision, ocr_lang
        # The engine matters only for OCR, so a PDF with a text layer does not look for Tesseract unless Force OCR is on.
        engine = tess = None
        if getattr(options, 'pdf_ocr_force_ocr', False):
            engine, tess = choose_engine(options, log, self.plugin_path)
        use_ocr, has_layer, pages = ocr_decision(stream.name, options, log, can_force=engine == 'tesseract')
        fill = has_layer
        lang = ocr_lang(options, log)
        from calibre_plugins.pdf_ocr.route import book_language
        if lang and re.fullmatch(r'[a-z]{2}', lang) and not book_language(options):
            # calibre would write its interface language into a book without one, so the OCR language from the dialog goes there.
            self.found_language = lang
        if lang is None and has_layer:
            # The repairs and the text layer check need a language, and the text layer shows it without OCR.
            from calibre_plugins.pdf_ocr import language
            # Pages from the middle are enough for the guess, and a large book stays fast.
            middle = pages[max(0, len(pages) // 2 - 10):len(pages) // 2 + 10]
            lang, share = language.guess('\n'.join(middle))
            log.info(f"PDF OCR: the book has no language; the frequent words of the text layer give {lang or 'none'} ({share:.0%})")
            report.note('language found', f"{lang or 'none'} from the frequent words of the text layer")
            report.check(language.found_text(lang, ocr=False), key='language')
            self.found_language = lang
        if has_layer and not use_ocr and engine is None:
            # A text layer with many errors, for example without diacritics, gives a worse book than OCR of the page images.
            from calibre_plugins.pdf_ocr.route import layer_needs_ocr
            try:
                found = layer_needs_ocr(stream.name, pages, lang, options, log, self.plugin_path)
            except Exception as e:
                # The check only chooses the route, so an error in it keeps the conversion of the text layer.
                log.warn(f'PDF OCR: the text layer check failed ({e}), so calibre converts the text layer')
                found = None
            if found:
                engine, tess = found
                # A bad text layer gives wrong lines where Tesseract found none, such as the OCR marks of a picture.
                use_ocr, fill = True, False
        if has_layer and not use_ocr:
            result = self._layer_model(stream, options, log, lang)
            if result is not None:
                return result
            if self.layer_checks.get('failed') and engine is None:
                # calibre's reflow of an OCR text layer gives a worse book than OCR, so Tesseract reads the page images.
                try:
                    engine, tess = choose_engine(options, log, self.plugin_path, oxide=False)
                except Exception as e:
                    log.warn(f'PDF OCR: no Tesseract for the failed text layer model ({e}), so calibre converts the text layer')
                    engine = tess = None
                use_ocr = engine == 'tesseract'
        if use_ocr and engine is None:
            engine, tess = choose_engine(options, log, self.plugin_path)
        if use_ocr and engine == 'tesseract':
            from calibre_plugins.pdf_ocr.engines.tesseract import book
            log.info(f'PDF OCR: engine Tesseract ({tess})')
            before = set(os.listdir(os.getcwd()))
            if lang is None:
                # The English model reads a book in another language badly, so a sample of pages selects the model.
                try:
                    variant = 'best' if getattr(options, 'pdf_ocr_engine', '') == 'tesseract_best' else 'fast'
                    lang = self.found_language = book.detect_language(self.plugin_path, tess, stream.name, log, variant)
                except Exception as e:
                    log.warn(f'PDF OCR: the language search failed ({e}), so Tesseract uses the English model')
                    from calibre_plugins.pdf_ocr import language
                    report.check(language.found_text(None, ocr=True), key='language')
            try:
                # Only a PDF with a text layer can fill the lines that Tesseract did not read.
                result, model = book.convert(self, stream, options, log, tess, lang, use_layer=fill)
            except Exception as e:
                # PDFOxide would give the text layer twice, so a PDF with a text layer goes back to the book model of its text layer.
                log.error(f'PDF OCR: Tesseract failed ({e}), so ' +
                          ('the plugin uses the text layer.' if has_layer else
                           'PDFOxide reads the pages.' if pdfoxide.supported() else 'the conversion stops.'))
                # calibre adds every file of the folder to the book, so the files of the failed run must go.
                for name in set(os.listdir(os.getcwd())) - before:
                    path = os.path.join(os.getcwd(), name)
                    shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
                report.note('Tesseract error', str(e))
                use_ocr = not has_layer
            else:
                report.note('route', 'Tesseract OCR, then the book model')
                return self._finish_model(stream, options, log, lang, result, model, 'tesseract')
        if use_ocr:
            result = pdfoxide.convert(self, stream, options, log, lang)
            if result is not None:
                return result
        if has_layer and 'tried' not in self.layer_checks:
            # Tesseract failed on a PDF with a text layer, and the book model of that layer is still better than calibre's reflow.
            result = self._layer_model(stream, options, log, lang)
            if result is not None:
                return result
        from calibre_plugins.pdf_ocr.searchable import hidden_text
        if has_layer and 'searchable' not in self.layer_checks:
            self.layer_checks['searchable'] = hidden_text.is_searchable(stream.name)
        searchable = bool(self.layer_checks.get('searchable'))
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
        result = PDFInput.convert(self, stream, options, file_ext, log, accelerators)
        report.note('route', f"calibre text layer, engine {pdf_engine}" + (', searchable PDF' if searchable else ''))
        from calibre_plugins.pdf_ocr.route import spell_on
        index = os.path.join(os.getcwd(), 'index.html')
        spell = spell_on(options, 'text layer')
        # A join of a word split with a hyphen changes no letters, so it uses the dictionary also without autocorrect.
        hidden_text.repair_html(index, lang, searchable, log, handled)
        ocr_layer = searchable or (self.layer_checks['ocr'] if 'ocr' in self.layer_checks else hidden_text.is_ocr_text_layer(stream.name, log))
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
