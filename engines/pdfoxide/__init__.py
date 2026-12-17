# PDFOxide gets only fixes, so the other modules call only this module and never the other files of this folder.

from calibre_plugins.pdf_ocr.engines.pdfoxide.deps import LANG_TO_OCR, OLD_CALIBRE, ocr_model_for, pdf_oxide_status, supported

__all__ = ('LANG_TO_OCR', 'OLD_CALIBRE', 'chosen', 'convert', 'no_force_ocr', 'ocr_model_for', 'pdf_oxide_status', 'supported')


def chosen(options):
    return (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide'


def no_force_ocr(log):
    # Tells why Force OCR keeps the text layer when Tesseract is not the engine.
    if not supported():
        # choose_engine already gave the warning about the missing Tesseract.
        log.info('PDF OCR: Force OCR cannot run without Tesseract, so the book model reads the text layer.')
        return
    # pdf_oxide 0.3.78 returns the text layer, or the text layer and the OCR text together, so the book gets the text twice.
    log.warn("PDF OCR: Force OCR with PDFOxide is not available yet for a PDF with a text layer, so the book "
             "model reads the text layer. Tesseract can do it, or PDFOxide after extract_text_ocr_only (issue #3335).")


def convert(plugin, stream, options, log, lang):
    # Returns the OPF of the PDFOxide book, or None when calibre must convert the PDF.
    import os
    from calibre_plugins.pdf_ocr import quality, report
    from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import run_ocr
    from calibre_plugins.pdf_ocr.repair import word_repair
    result = run_ocr(plugin, stream, options, log, lang)
    if result is None:
        return None
    report.note('route', 'PDFOxide OCR')
    # The text layer can repair the words of any OCR engine, so PDFOxide text gets the same check.
    index = os.path.join(os.getcwd(), 'index.html')
    word_repair.repair_html(index, stream.name, lang, log)
    word_repair.repair_dashes(index, lang, log)
    quality.check(index, lang, log, stream.name, ocr=True, autocorrect=bool(getattr(options, 'pdf_ocr_autocorrect', False)))
    return result
