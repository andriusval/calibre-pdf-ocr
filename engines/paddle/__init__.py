# The Paddle engine: the PaddleOCR models in the ONNX Runtime of calibre; the other modules call only this module of the folder.

from calibre_plugins.pdf_ocr.engines import Engine
from calibre_plugins.pdf_ocr.engines.paddle.models import LANG_TO_OCR, OLD_CALIBRE, model_version, models_installed, ocr_model_for, supported

__all__ = ('LANG_TO_OCR', 'OLD_CALIBRE', 'Paddle', 'chosen', 'model_version', 'models_installed', 'ocr_model_for', 'supported')


def chosen(options):
    return getattr(options, 'pdf_ocr_engine', '') == 'paddle'


class Paddle(Engine):
    title = 'PaddleOCR'
    source = 'paddle'
    default_model = 'the model for Latin scripts'

    def ready(self):
        return supported()

    def reader(self, plugin_path, pdf_path, lang, tmp, last, log):
        from calibre_plugins.pdf_ocr.engines.paddle.ocr import text_reader
        return text_reader(plugin_path, pdf_path, lang, tmp, last, log)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        from calibre_plugins.pdf_ocr.engines.paddle.ocr import book
        return book(plugin, pdf_path, log, lang, picture_dir, fill, numbers)
