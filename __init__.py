"""PDF OCR Converter — calibre's PDF Input with an OCR engine for scanned PDFs.

Loading this module must stay cheap: Calibre imports every plugin on each
start (GUI, calibre-debug, ebook-convert, every worker process). Anything
heavy — downloading the pdf_oxide wheel, loading pdf_oxide / onnxruntime,
downloading OCR models — happens in convert() via deps.py.
"""

from calibre.customize.conversion import OptionRecommendation
from calibre.ebooks.conversion.plugins.pdf_input import PDFInput

# The recognition model folders on HuggingFace (monkt/paddleocr-onnx, languages/).
OCR_MODELS = ('latin', 'english', 'eslav', 'greek', 'arabic', 'chinese',
              'korean', 'hindi', 'tamil', 'telugu', 'thai')

# The options that this plugin adds to the options of calibre's PDF Input.
OCR_OPTIONS = ('pdf_ocr_force_ocr', 'pdf_ocr_language', 'pdf_ocr_no_spell_correction')


# The subclass keeps calibre's options, text conversion and later steps, and only adds OCR.
class PDFOCRPlugin(PDFInput):
    name        = 'PDF OCR Converter'
    author      = 'Andrius'
    version     = (1, 13, 0)
    description = ('calibre\'s PDF Input with OCR for scanned PDFs. PDFs with a text '
                   'layer use calibre\'s own conversion; OCR is built on PDFOxide.')
    file_types  = {'pdf'}
    supported_platforms = ['windows', 'osx', 'linux']
    minimum_calibre_version = (7, 0, 0)
    commit_name = 'pdf_ocr_input'

    options = PDFInput.options | {
        OptionRecommendation(
            name='pdf_ocr_force_ocr',
            recommended_value=False,
            help='Use OCR even if the PDF has a text layer. '
                 'Useful when the text layer is incorrect or garbled.'
        ),
        OptionRecommendation(
            name='pdf_ocr_language',
            recommended_value='auto',
            choices=('auto',) + OCR_MODELS,
            help='OCR recognition model. "auto" selects the model from the book '
                 'language (for example lt, de, pl -> latin; ru, uk -> eslav).'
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
        from calibre_plugins.pdf_ocr.converter import needs_ocr, run_ocr
        if needs_ocr(stream.name, options, log):
            result = run_ocr(self, stream, options, log)
            if result is not None:
                return result
        return PDFInput.convert(self, stream, options, file_ext, log, accelerators)
