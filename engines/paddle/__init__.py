# The Paddle engine: the PaddleOCR models in the ONNX Runtime of calibre, without pdf_oxide.

from calibre_plugins.pdf_ocr.engines import Engine
from calibre_plugins.pdf_ocr.engines.pdfoxide import models_installed, supported

OLD_CALIBRE = 'Paddle needs calibre 9.0 or newer'


def chosen(options):
    return (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'paddle'


def installed(plugin_path, lang_code):
    return models_installed(lang_code)


class Paddle(Engine):
    title = 'Paddle'
    source = 'paddle'
    default_model = 'the model for Latin scripts'

    def ready(self):
        return supported()

    def reader(self, plugin_path, pdf_path, lang, tmp, last, log):
        from calibre_plugins.pdf_ocr.engines.paddle.ocr import text_reader
        return text_reader(plugin_path, pdf_path, lang, tmp, last, log)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None, images=False):
        # OCR always reads the page images here, so images changes nothing.
        from calibre_plugins.pdf_ocr.engines.paddle.ocr import book
        return book(plugin, pdf_path, log, lang, picture_dir, fill, numbers)


ENGINE = Paddle
