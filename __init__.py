"""PDF OCR Converter — calibre's PDF Input with an OCR engine for scanned PDFs.

Loading this module must stay cheap: Calibre imports every plugin on each
start (GUI, calibre-debug, ebook-convert, every worker process). Anything
heavy — downloading the pdf_oxide wheel, loading pdf_oxide / onnxruntime,
downloading OCR models — happens in convert() via deps.py.
"""

import os
import shutil

from calibre.customize.conversion import OptionRecommendation
from calibre.ebooks.conversion.plugins.pdf_input import PDFInput

# The recognition model folders on HuggingFace (monkt/paddleocr-onnx, languages/).
OCR_MODELS = ('latin', 'english', 'eslav', 'greek', 'arabic', 'chinese',
              'korean', 'hindi', 'tamil', 'telugu', 'thai')

# The options that this plugin adds to the options of calibre's PDF Input.
OCR_OPTIONS = ('pdf_ocr_engine', 'pdf_ocr_tesseract_path', 'pdf_ocr_force_ocr', 'pdf_ocr_language',
               'pdf_ocr_spell_correction', 'pdf_ocr_page_scans', 'pdf_ocr_tesseract_download')

# The choices for the Tesseract download on Windows, with the text that the Convert dialog shows for them.
TESSERACT_DOWNLOADS = (
    ('auto', 'Auto: if Tesseract 5.5 or newer is not installed'),
    ('off', 'Off: use only an installed Tesseract'),
)

# The choices for the spelling correction, with the text that the Convert dialog shows for them.
SPELL_MODES = (
    ('auto', 'Auto: off only for Tesseract text'),
    ('on', 'On'),
    ('off', 'Off'),
)

# The OCR engines, with the text that the Convert dialog shows for them.
OCR_ENGINES = (
    ('auto', 'Auto: Tesseract if installed, else PDFOxide'),
    ('tesseract', 'Tesseract'),
    ('pdf_oxide', 'PDFOxide'),
)

# The choices for the page scans of searchable PDFs, with the text that the Convert dialog shows for them.
PAGE_SCANS = (
    ('skip', 'Skip (fast, no images)'),
    ('remove', 'Remove from the book (slow, other images stay)'),
)


# The strong and weak points of each engine, for the option help and the tool tips of the Convert dialog.
ENGINE_TIPS = {
    'tesseract': ('Tesseract: more accurate. In our test of 65 Lithuanian book pages, it had 4.8 % character errors, '
                  'against 9.8 % for PDFOxide, and it keeps marks such as ą, ė, į. It gives each line with its '
                  'position, so calibre makes paragraphs. Force OCR works also for a PDF with a text layer. '
                  'Weak points: you must install it, it is about two times slower, and the book has no images.'),
    'pdf_oxide': ('PDFOxide: nothing to install, as the plugin downloads it and uses the ONNX Runtime of calibre. '
                  'It is faster. Weak points: more errors, it often loses marks (ą to a) and sometimes whole lines, '
                  'each page becomes one paragraph, and Force OCR does not work for a PDF with a text layer.'),
}


def tesseract_install_hint():
    # The steps depend on the system, and calibre.constants is cheap to import at plugin load.
    from calibre.constants import ismacos, iswindows
    if iswindows:
        # The plugin downloads Tesseract itself on Windows, so this text helps only when the download is off or fails.
        steps = ('On Windows, the plugin downloads Tesseract itself unless --pdf-ocr-tesseract-download is off; '
                 'check the network if the download failed. Or get the installer from '
                 'https://github.com/tesseract-ocr/tesseract/releases and keep the default folder '
                 'C:\\Program Files\\Tesseract-OCR, where the plugin finds it.')
    elif ismacos:
        steps = 'To install Tesseract on macOS, install Homebrew from https://brew.sh, then run "brew install tesseract" in a Terminal.'
    else:
        steps = ('To install Tesseract on Linux, use the package manager, for example "sudo apt install tesseract-ocr" '
                 '(Debian, Ubuntu), "sudo dnf install tesseract" (Fedora) or "sudo pacman -S tesseract" (Arch).')
    return (steps + ' The plugin downloads the language model itself, so you do not need language packages. '
            'Then convert again; calibre does not need a restart.')


# The subclass keeps calibre's options, text conversion and later steps, and only adds OCR.
class PDFOCRPlugin(PDFInput):
    name        = 'PDF OCR Converter'
    author      = 'Andrius'
    version     = (1, 17, 0)
    description = ('calibre\'s PDF Input with OCR for scanned PDFs. PDFs with a text '
                   'layer use calibre\'s own conversion; OCR uses Tesseract when it is installed, else PDFOxide.')
    file_types  = {'pdf'}
    supported_platforms = ['windows', 'osx', 'linux']
    minimum_calibre_version = (7, 0, 0)
    commit_name = 'pdf_ocr_input'

    options = PDFInput.options | {
        OptionRecommendation(
            name='pdf_ocr_page_scans',
            recommended_value='skip',
            choices=[k for k, _ in PAGE_SCANS],
            help='What to do with the scanned pages of a searchable PDF. OCR programs such as ABBYY '
                 'FineReader and OCRmyPDF make such PDFs: each page is one scanned image with invisible '
                 'text over it. The setting applies only to a PDF that has no visible text.\n'
                 '"skip": do not extract the images. The conversion is about ten times faster and the '
                 'book has only the text. Illustrations are lost too, as they are part of the page scans.\n'
                 '"remove": extract the images, but remove the images that cover a full page from the '
                 'book. Smaller images stay. The conversion is slow, as calibre extracts every page scan. '
                 'This works only with the calibre PDF engine.\n'
                 'With the calibre engine, calibre after 9.19 converts searchable PDFs itself, without '
                 'the page scans, so there this setting has no effect. The pdftohtml engine still uses it.'
        ),
        OptionRecommendation(
            name='pdf_ocr_engine',
            recommended_value='auto',
            choices=[k for k, _ in OCR_ENGINES],
            help='The OCR engine. "auto" uses Tesseract when it is installed, else PDFOxide. "tesseract" runs '
                 'the Tesseract program (version 4 or newer), and the plugin downloads its language model for the '
                 'book language. "pdf_oxide" uses PDFOxide.\n' + ENGINE_TIPS['tesseract'] + '\n'
                 + ENGINE_TIPS['pdf_oxide'] + '\n' + tesseract_install_hint()
        ),
        OptionRecommendation(
            name='pdf_ocr_tesseract_path',
            recommended_value='',
            help='The path of the Tesseract program or of its folder. Empty: the plugin looks in PATH and in '
                 'the usual install folders. ' + tesseract_install_hint()
        ),
        OptionRecommendation(
            name='pdf_ocr_tesseract_download',
            recommended_value='auto',
            choices=[k for k, _ in TESSERACT_DOWNLOADS],
            help='Windows only. "auto": if Tesseract 5.5 or newer is not installed, the plugin downloads its own '
                 'Tesseract once (about 40 MB, from github.com/andriusval/tesseract, checked with SHA-256) into '
                 'the calibre settings. Older Tesseract versions drop some text lines. A path set with '
                 '--pdf-ocr-tesseract-path always wins. "off": the plugin downloads no program.'
        ),
        OptionRecommendation(
            name='pdf_ocr_force_ocr',
            recommended_value=False,
            help='Use OCR even if the PDF has a text layer. '
                 'Useful when the text layer is incorrect or garbled. '
                 'With Tesseract, a line of the text layer goes into the book only where Tesseract read no line. '
                 'Tesseract can do this. With PDFOxide 0.3.78 it is not available yet: a PDF with a text '
                 'layer still goes to calibre\'s conversion, and the log shows a warning.'
        ),
        OptionRecommendation(
            name='pdf_ocr_language',
            recommended_value='auto',
            choices=('auto',) + OCR_MODELS,
            help='PDFOxide OCR recognition model. "auto" selects the model from the book '
                 'language (for example lt, de, pl -> latin; ru, uk -> eslav). Tesseract always uses '
                 'the model of the book language.'
        ),
        OptionRecommendation(
            name='pdf_ocr_spell_correction',
            recommended_value='auto',
            choices=[k for k, _ in SPELL_MODES],
            help='Correct OCR words with the spelling dictionary of the book language that is installed in '
                 'calibre. A word that the dictionary does not know changes to one clear dictionary word, for '
                 'example a missing or wrong accent (pradejo -> pradėjo). The dictionary also joins words that '
                 'a line end split. "auto": on for PDFOxide, which often loses accents, and for a PDF with a '
                 'text layer; off for Tesseract, whose errors the correction did not reduce in our test. '
                 '"on" and "off" apply to all of them. '
                 'If calibre has no dictionary for the book language, the plugin downloads it once, when the '
                 'correction is on, from the LibreOffice dictionaries, as Edit book > Tools > Spelling > '
                 'Download dictionaries does. calibre then keeps it with its other dictionaries. Choose "off" to '
                 'download nothing.'
        ),
        OptionRecommendation(
            name='pdf_ocr_no_spell_correction',
            recommended_value=False,
            help='Old option, kept for scripts: the same as --pdf-ocr-spell-correction off.'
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
        try:
            result = self._convert(stream, options, file_ext, log, accelerators, report)
        except Exception as e:
            report.finish(log, e)
            raise
        report.finish(log)
        return result

    def _convert(self, stream, options, file_ext, log, accelerators, report):
        from calibre_plugins.pdf_ocr.converter import _get_book_lang, choose_engine, ocr_decision, run_ocr
        # The engine matters only for OCR, so a PDF with a text layer does not look for Tesseract unless Force OCR is on.
        engine = tess = None
        if getattr(options, 'pdf_ocr_force_ocr', False):
            engine, tess = choose_engine(options, log, self.plugin_path)
        use_ocr, has_layer = ocr_decision(stream.name, options, log, can_force=engine == 'tesseract')
        if use_ocr and engine is None:
            engine, tess = choose_engine(options, log, self.plugin_path)
        if use_ocr and engine == 'tesseract':
            from calibre_plugins.pdf_ocr import tesseract
            log.info(f'PDF OCR: engine Tesseract ({tess})')
            before = set(os.listdir(os.getcwd()))
            try:
                # Only Force OCR on a PDF with a text layer can fill the lines that Tesseract did not read.
                result = tesseract.convert(self, stream, options, file_ext, log, accelerators, tess,
                                           _get_book_lang(options, log), use_layer=has_layer)
            except Exception as e:
                # PDFOxide would give the text layer twice, so a PDF with a text layer goes to calibre's conversion.
                log.error(f'PDF OCR: Tesseract failed ({e}), so ' +
                          ('calibre converts the text layer.' if has_layer else 'PDFOxide reads the pages.'))
                # calibre adds every file of the folder to the book, so the files of the failed run must go.
                for name in set(os.listdir(os.getcwd())) - before:
                    path = os.path.join(os.getcwd(), name)
                    shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
                report.note('Tesseract error', str(e))
                use_ocr = not has_layer
            else:
                report.note('route', 'Tesseract OCR, then calibre reflow')
                # calibre 9.19 keeps a word split at a line end as "Neži- nau"; the repair joins it with the dictionary.
                from calibre_plugins.pdf_ocr import textlayer
                from calibre_plugins.pdf_ocr.converter import spell_on
                spell = spell_on(options, 'tesseract')
                index = os.path.join(os.getcwd(), 'index.html')
                textlayer.repair_html(index, _get_book_lang(options, log), True, spell, log)
                if spell:
                    from calibre_plugins.pdf_ocr.spellfix import correct_html
                    correct_html(index, _get_book_lang(options, log), log)
                return result
        if use_ocr:
            result = run_ocr(self, stream, options, log)
            if result is not None:
                report.note('route', 'PDFOxide OCR')
                return result
        from calibre_plugins.pdf_ocr import textlayer
        handled = textlayer.calibre_handles(stream.name, getattr(options, 'pdf_engine', 'calibre'), log)
        report.note('calibre fix for searchable PDFs', f'{textlayer.calibre_has_fix()}, used: {handled}')
        with textlayer.searchable_pdf(stream.name, getattr(options, 'pdf_ocr_page_scans', 'skip'), log, handled) as (searchable, remove_scans):
            result = PDFInput.convert(self, stream, options, file_ext, log, accelerators)
        report.note('route', f"calibre text layer, engine {getattr(options, 'pdf_engine', 'calibre')}"
                    + (', searchable PDF' if searchable else ''))
        if remove_scans:
            textlayer.remove_page_scans(os.getcwd(), log)
        from calibre_plugins.pdf_ocr.converter import spell_on
        textlayer.repair_html(os.path.join(os.getcwd(), 'index.html'), _get_book_lang(options, log), searchable,
                              spell_on(options, 'text layer'), log, handled)
        return result
