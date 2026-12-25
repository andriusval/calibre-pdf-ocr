# The Paddle engine: the PaddleOCR models in the ONNX Runtime of calibre; the other modules call only this module of the folder.

from calibre_plugins.pdf_ocr.engines import Engine
from calibre_plugins.pdf_ocr.engines.paddle.models import LANG_TO_OCR, NOT_READ, OLD_CALIBRE, model_version, models_installed, ocr_model_for, supported

__all__ = ('LANG_TO_OCR', 'NOT_READ', 'OLD_CALIBRE', 'Paddle', 'chosen', 'model_version', 'models_installed', 'ocr_model_for', 'read_foreign_words', 'supported')


# PaddleOCR is often sure about a letter without its mark, so no confidence keeps an unknown word from the second read.
NEVER_SURE = 101


def chosen(options):
    return getattr(options, 'pdf_ocr_engine', '') == 'paddle'


def read_foreign_words(model, plugin, pdf_path, lang, log, title):
    # Reads the foreign words of a book in a Latin script again; returns False when this calibre or this language has no such read.
    if not supported() or lang in NOT_READ + ('zh', 'ja') or ocr_model_for(lang) != 'latin':
        return False
    from calibre_plugins.pdf_ocr.engines.paddle import foreign_words
    try:
        foreign_words.read(model, plugin.plugin_path, pdf_path, lang, log, title)
    except Exception as e:
        # The models can need a download, and without them the book keeps the words of the page read.
        log.warn(f'PDF OCR: the second read of the foreign words failed: {e}')
        return False
    return True


class Paddle(Engine):
    title = 'PaddleOCR'
    source = 'paddle'
    default_model = 'the model for Latin scripts'

    def ready(self):
        return supported()

    def reads(self, lang):
        return lang not in NOT_READ

    def reader(self, plugin_path, pdf_path, lang, tmp, last, log):
        from calibre_plugins.pdf_ocr.engines.paddle.ocr import text_reader
        return text_reader(plugin_path, pdf_path, lang, tmp, last, log)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        from calibre_plugins.pdf_ocr.engines.paddle.ocr import book
        from calibre_plugins.pdf_ocr import report
        from calibre_plugins.pdf_ocr.engines.tesseract import read_unknown_words
        from calibre_plugins.pdf_ocr.engines.tesseract.binary import LANG_TO_TESS, installed_tesseract
        model = book(plugin, pdf_path, log, lang, picture_dir, fill, numbers)
        if not self.reads(lang):
            report.check(f'PaddleOCR does not have all letters of the language {lang}, so many words are wrong. Tesseract reads such a book better.')
        # PaddleOCR reads the same wrong word again, but Tesseract makes other errors, and the user selected no download of it.
        tess, version = installed_tesseract(plugin.plugin_path, log)
        if lang not in LANG_TO_TESS:
            # Tesseract reads an unknown language as English, which loses the marks of the letters.
            report.note('Tesseract unknown words', 'no second read, because Tesseract has no model for the language of the book')
        elif tess:
            report.note('Tesseract', f'{version[2]} at {tess}, only for the second read')
            read_unknown_words(model, plugin, tess, pdf_path, lang, log, sure_conf=NEVER_SURE)
        else:
            report.note('Tesseract unknown words', 'no second read, because Tesseract is not installed')
        return model
