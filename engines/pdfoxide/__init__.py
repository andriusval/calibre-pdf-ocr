# The PDFOxide engine; the other modules call only this module and never the other files of this folder.

from calibre_plugins.pdf_ocr.engines import Engine
from calibre_plugins.pdf_ocr.engines.pdfoxide.deps import LANG_TO_OCR, OLD_CALIBRE, ocr_model_for, pdf_oxide_status, supported

__all__ = ('LANG_TO_OCR', 'OLD_CALIBRE', 'PDFOxide', 'chosen', 'ocr_model_for', 'pdf_oxide_status', 'supported')


def chosen(options):
    return (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide'


class PDFOxide(Engine):
    title = 'PDFOxide'
    source = 'pdfoxide'
    default_model = 'the model for Latin scripts'

    def ready(self):
        return supported()

    def run(self, job, items, workers):
        # pdf_oxide stops the program when another thread than its own uses the engine, so the pages come one by one.
        return [job(item) for item in items]

    def reader(self, plugin_path, pdf_path, lang, tmp, last, log):
        from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import reader
        return reader(plugin_path, pdf_path, lang, tmp, last, log)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None, images=False):
        # Without images, pdf_oxide gives the text layer of a page that has one.
        from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import book
        return book(plugin, pdf_path, options, log, lang, picture_dir, fill, numbers, images)
