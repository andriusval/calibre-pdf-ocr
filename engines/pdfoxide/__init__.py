# The PDFOxide engine; the other modules call only this module and never the other files of this folder.

from calibre_plugins.pdf_ocr.engines import Engine
from calibre_plugins.pdf_ocr.engines.pdfoxide.deps import LANG_TO_OCR, OLD_CALIBRE, ocr_model_for, pdf_oxide_status, supported

__all__ = ('LANG_TO_OCR', 'OLD_CALIBRE', 'PDFOxide', 'chosen', 'ocr_model_for', 'pdf_oxide_status', 'supported')


def chosen(options):
    return (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide'


class PDFOxide(Engine):
    title = 'PDFOxide'
    source = 'pdfoxide'

    def ready(self):
        return supported()

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import book
        return book(plugin, pdf_path, options, log, lang, picture_dir, fill, numbers)
