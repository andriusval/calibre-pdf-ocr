"""PDF OCR Converter — Calibre PDF input plugin built on pdf_oxide.

Loading this module must stay cheap: Calibre imports every plugin on each
start (GUI, calibre-debug, ebook-convert, every worker process). Anything
heavy — extracting the bundled wheel, loading pdf_oxide / onnxruntime,
downloading OCR models — happens in convert() via deps.py.
"""

from calibre.customize.conversion import InputFormatPlugin, OptionRecommendation

# The recognition model folders on HuggingFace (monkt/paddleocr-onnx, languages/).
OCR_MODELS = ('latin', 'english', 'eslav', 'greek', 'arabic', 'chinese',
              'korean', 'hindi', 'tamil', 'telugu', 'thai')


class PDFOCRPlugin(InputFormatPlugin):
    name        = 'PDF OCR Converter'
    author      = 'Andrius'
    version     = (1, 10, 0)
    description = ('Converts PDFs, including scanned ones (language-aware OCR), '
                   'to e-books. Built on PDFOxide; OCR runs on Calibre\'s onnxruntime.')
    file_types  = {'pdf'}
    supported_platforms = ['windows', 'osx', 'linux']
    minimum_calibre_version = (7, 0, 0)
    commit_name = 'pdf_ocr_input'

    options = {
        OptionRecommendation(
            name='pdf_ocr_images',
            recommended_value='none',
            choices=['none', 'embed', 'extract'],
            help='Image handling: "none" = no images (fastest, least memory), '
                 '"embed" = base64 embedded (large output), '
                 '"extract" = save as separate files.'
        ),
        OptionRecommendation(
            name='pdf_ocr_detect_headings',
            recommended_value=False,
            help='Detect headings based on font size. '
                 'Produces <h1>/<h2>/<h3> tags for larger text. Off by default: '
                 'in pdf_oxide 0.3.78 it marks many body paragraphs as headings.'
        ),
        OptionRecommendation(
            name='pdf_ocr_force_ocr',
            recommended_value=False,
            help='Force OCR even if the PDF has an extractable text layer. '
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
            name='pdf_ocr_page_by_page',
            recommended_value=False,
            help='Process pages one by one instead of all at once. '
                 'Uses less memory, but paragraphs that continue on the next '
                 'page are split at every page break.'
        ),
    }

    def gui_configuration_widget(self, parent, get_option_by_name, get_option_help, db, book_id=None):
        # Imported only when the Convert dialog is opened (Qt is not needed otherwise)
        from calibre_plugins.pdf_ocr.pdf_ocr_converter import PluginWidget
        return PluginWidget(parent, get_option_by_name, get_option_help, db, book_id)

    def convert(self, stream, options, file_ext, log, accelerators):
        from calibre_plugins.pdf_ocr.converter import run_conversion
        return run_conversion(self, stream, options, file_ext, log)
