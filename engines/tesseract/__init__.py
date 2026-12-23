# The Tesseract engine behind the interface of the OCR engines.

from calibre_plugins.pdf_ocr.engines import Engine


def variant(options):
    return 'best' if getattr(options, 'pdf_ocr_engine', '') == 'tesseract_best' else 'fast'


class Tesseract(Engine):
    title = 'Tesseract'
    needs_program = True
    source = 'tesseract'

    def __init__(self, path, options):
        self.path, self.variant = path, variant(options)

    def __str__(self):
        return f'{self.title} ({self.path})'

    def reader(self, plugin_path, pdf_path, lang, tmp, last, log):
        from calibre_plugins.pdf_ocr.engines.tesseract import book
        return book.reader(plugin_path, self.path, pdf_path, lang, tmp, last, log, self.variant)

    def script(self, plugin_path, pdf_path, number, log):
        from calibre_plugins.pdf_ocr.engines.tesseract import book
        return book.script(plugin_path, self.path, pdf_path, number, log, self.variant)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None, images=False):
        # Tesseract reads only page images, so images changes nothing here.
        from calibre_plugins.pdf_ocr.engines.tesseract import book, line_reread, word_reread
        model = book.ocr_model(plugin.plugin_path, self.path, pdf_path, lang, log, use_layer=fill, variant=self.variant,
                               picture_dir=picture_dir, numbers=numbers)
        try:
            word_reread.reread(model, plugin.plugin_path, self.path, pdf_path, lang, log, self.variant)
        except Exception as e:
            # The words of the page read are still a book, so a failed second read keeps them.
            log.warn(f'PDF OCR: the second read of the words with digits failed, so they stay as read: {e}')
        if self.variant == 'fast':
            try:
                line_reread.reread(model, plugin.plugin_path, self.path, pdf_path, lang, log)
            except Exception as e:
                # The best model can need a download, and without it the book keeps the words of the page read.
                log.warn(f'PDF OCR: the second read of the unknown words failed, so they stay as read: {e}')
        return model
