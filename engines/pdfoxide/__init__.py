# The PDFOxide engine; the other modules call only this module and never the other files of this folder.

from calibre_plugins.pdf_ocr.engines.pdfoxide.deps import LANG_TO_OCR, OLD_CALIBRE, ocr_model_for, pdf_oxide_status, supported

__all__ = ('LANG_TO_OCR', 'OLD_CALIBRE', 'book', 'chosen', 'no_force_ocr', 'ocr_model_for', 'pdf_oxide_status', 'supported')


def chosen(options):
    return (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide'


def no_force_ocr(log):
    # choose_engine already gave the warning about the missing OCR engine.
    log.info('PDF OCR: Force OCR cannot run without an OCR engine, so the book model reads the text layer.')


def book(plugin, pdf_path, options, log, lang, picture_dir, force=False):
    # Returns the book model of the PDFOxide OCR lines; the HTML step is the same as for Tesseract.
    from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import book as ocr_book
    return ocr_book(plugin, pdf_path, options, log, lang, picture_dir, force)
