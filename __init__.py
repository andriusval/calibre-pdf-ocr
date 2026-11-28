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
               'pdf_ocr_no_spell_correction', 'pdf_ocr_page_scans')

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


# The subclass keeps calibre's options, text conversion and later steps, and only adds OCR.
class PDFOCRPlugin(PDFInput):
    name        = 'PDF OCR Converter'
    author      = 'Andrius'
    version     = (1, 16, 0)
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
            help='The OCR engine. "tesseract" runs the Tesseract program (version 4 or newer), which must be '
                 'installed; the plugin downloads its language model for the book language. "pdf_oxide" uses '
                 'PDFOxide and the ONNX Runtime of calibre, with nothing to install. "auto" uses Tesseract when '
                 'it is installed, else PDFOxide. The book from Tesseract has only the text, without images.'
        ),
        OptionRecommendation(
            name='pdf_ocr_tesseract_path',
            recommended_value='',
            help='The path of the Tesseract program or of its folder. Empty: the plugin looks in PATH and in '
                 'the usual install folders.'
        ),
        OptionRecommendation(
            name='pdf_ocr_force_ocr',
            recommended_value=False,
            help='Use OCR even if the PDF has a text layer. '
                 'Useful when the text layer is incorrect or garbled. '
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
            name='pdf_ocr_no_spell_correction',
            recommended_value=False,
            help='Do not correct OCR words with calibre\'s spelling dictionary. By default, a word '
                 'that the dictionary of the book language does not know changes to one clear '
                 'dictionary word, for example a missing or wrong accent (pradejo -> pradėjo).'
        ),
    }

    def gui_configuration_widget(self, parent, get_option_by_name, get_option_help, db, book_id=None):
        # Imported only when the Convert dialog is opened (Qt is not needed otherwise)
        from calibre_plugins.pdf_ocr.pdf_ocr_converter import PluginWidget
        return PluginWidget(parent, get_option_by_name, get_option_help, db, book_id)

    def convert(self, stream, options, file_ext, log, accelerators):
        from calibre_plugins.pdf_ocr.converter import _get_book_lang, choose_engine, ocr_decision, run_ocr
        # The engine matters only for OCR, so a PDF with a text layer does not look for Tesseract unless Force OCR is on.
        engine = tess = None
        if getattr(options, 'pdf_ocr_force_ocr', False):
            engine, tess = choose_engine(options, log)
        use_ocr, has_layer = ocr_decision(stream.name, options, log, can_force=engine == 'tesseract')
        if use_ocr and engine is None:
            engine, tess = choose_engine(options, log)
        if use_ocr and engine == 'tesseract':
            from calibre_plugins.pdf_ocr import tesseract
            log.info(f'PDF OCR: engine Tesseract ({tess})')
            before = set(os.listdir(os.getcwd()))
            try:
                result = tesseract.convert(self, stream, options, file_ext, log, accelerators, tess,
                                           _get_book_lang(options, log))
            except Exception as e:
                # PDFOxide would give the text layer twice, so a PDF with a text layer goes to calibre's conversion.
                log.error(f'PDF OCR: Tesseract failed ({e}), so ' +
                          ('calibre converts the text layer.' if has_layer else 'PDFOxide reads the pages.'))
                # calibre adds every file of the folder to the book, so the files of the failed run must go.
                for name in set(os.listdir(os.getcwd())) - before:
                    path = os.path.join(os.getcwd(), name)
                    shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
                use_ocr = not has_layer
            else:
                # calibre 9.19 keeps a word split at a line end as "Neži- nau"; the repair joins it with the dictionary.
                from calibre_plugins.pdf_ocr import textlayer
                textlayer.repair_html(os.path.join(os.getcwd(), 'index.html'), _get_book_lang(options, log), True,
                                      not getattr(options, 'pdf_ocr_no_spell_correction', False), log)
                return result
        if use_ocr:
            result = run_ocr(self, stream, options, log)
            if result is not None:
                return result
        from calibre_plugins.pdf_ocr import textlayer
        handled = textlayer.calibre_handles(stream.name, getattr(options, 'pdf_engine', 'calibre'), log)
        with textlayer.searchable_pdf(stream.name, getattr(options, 'pdf_ocr_page_scans', 'skip'), log, handled) as (searchable, remove_scans):
            result = PDFInput.convert(self, stream, options, file_ext, log, accelerators)
        if remove_scans:
            textlayer.remove_page_scans(os.getcwd(), log)
        textlayer.repair_html(os.path.join(os.getcwd(), 'index.html'), _get_book_lang(options, log), searchable,
                              not getattr(options, 'pdf_ocr_no_spell_correction', False), log, handled)
        return result
