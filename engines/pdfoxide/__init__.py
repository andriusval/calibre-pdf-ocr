# The PDFOxide engine; the other modules call only this module and never the other files of this folder.

import contextlib

from calibre_plugins.pdf_ocr.engines import Engine
from calibre_plugins.pdf_ocr.engines.pdfoxide.deps import (LANG_TO_OCR, OLD_CALIBRE, models_installed, ocr_model_for, ocr_model_paths,
                                                          onnxruntime_paths, pdf_oxide_status, supported)

__all__ = ('LANG_TO_OCR', 'OLD_CALIBRE', 'PDFOxide', 'chosen', 'fill_lines', 'models_installed', 'ocr_model_for', 'ocr_model_paths', 'onnxruntime_paths',
           'pdf_oxide_status', 'supported')


def chosen(options):
    return (getattr(options, 'pdf_ocr_engine', 'tesseract') or 'tesseract') == 'pdf_oxide'


def installed(plugin_path, lang_code):
    return bool(pdf_oxide_status(plugin_path)[1]) and models_installed(lang_code)


@contextlib.contextmanager
def panics(what):
    # A Rust panic is not an Exception, so without this no caller could go on with the text layer or the other pages.
    try:
        yield
    except BaseException as e:
        if type(e).__name__ != 'PanicException':
            raise
        raise RuntimeError(f'pdf_oxide failed on {what}: {e}') from e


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
        with panics('the start of the OCR'):
            return reader(plugin_path, pdf_path, lang, tmp, last, log)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None, images=False):
        # Without images, pdf_oxide gives the text layer of a page that has one.
        from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import book
        with panics('the PDF'):
            return book(plugin, pdf_path, options, log, lang, picture_dir, fill, numbers, images)


def fill_lines(*args):
    from calibre_plugins.pdf_ocr.engines.pdfoxide.ocr import _fill
    return _fill(*args)


ENGINE = PDFOxide
