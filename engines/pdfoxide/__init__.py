# The PDFOxide engine; the other modules call only this module and never the other files of this folder.

from calibre_plugins.pdf_ocr.engines.pdfoxide.deps import LANG_TO_OCR, OLD_CALIBRE, ocr_model_for, pdf_oxide_status, supported

__all__ = ('LANG_TO_OCR', 'OLD_CALIBRE', 'book', 'chosen', 'no_force_ocr', 'ocr_model_for', 'pdf_oxide_status', 'supported')


def chosen(options):
    return (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide'


def no_force_ocr(log):
    # Tells why Force OCR keeps the text layer when Tesseract is not the engine.
    if not supported():
        # choose_engine already gave the warning about the missing Tesseract.
        log.info('PDF OCR: Force OCR cannot run without Tesseract, so the book model reads the text layer.')
        return
    # pdf_oxide gives the lines of the text layer, not OCR lines, for a page with a usable text layer.
    log.warn("PDF OCR: Force OCR with PDFOxide is not available for a PDF with a text layer, so the book "
             "model reads the text layer. Use Tesseract to replace the text layer.")


def book(plugin, pdf_path, options, log, lang, picture_dir):
    # Returns the book model of the PDFOxide OCR lines; the HTML step is the same as for Tesseract.
    from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import book as ocr_book
    return ocr_book(plugin, pdf_path, options, log, lang, picture_dir)
