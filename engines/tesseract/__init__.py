# The Tesseract engine behind the interface of the OCR engines.

from calibre_plugins.pdf_ocr.engines import Engine


def variant(options):
    return 'best' if getattr(options, 'pdf_ocr_engine', '') == 'tesseract_best' else 'fast'


class Tesseract(Engine):
    title = 'Tesseract'
    source = 'tesseract'
    samples = True

    def __init__(self, path, options):
        self.path, self.variant = path, variant(options)

    def __str__(self):
        return f'{self.title} ({self.path})'

    def find_language(self, plugin_path, pdf_path, log):
        from calibre_plugins.pdf_ocr.engines.tesseract import book
        return book.detect_language(plugin_path, self.path, pdf_path, log, self.variant)

    def sample_text(self, plugin_path, pdf_path, lang, numbers, log):
        from calibre_plugins.pdf_ocr.engines.tesseract import book
        return book.sample_text(plugin_path, self.path, pdf_path, lang, numbers, log, self.variant)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        from calibre_plugins.pdf_ocr.engines.tesseract import book, word_reread
        model = book.ocr_model(plugin.plugin_path, self.path, pdf_path, lang, log, use_layer=fill, variant=self.variant,
                               picture_dir=picture_dir, numbers=numbers)
        try:
            word_reread.reread(model, plugin.plugin_path, self.path, pdf_path, lang, log, self.variant)
        except Exception as e:
            # The words of the page read are still a book, so a failed second read keeps them.
            log.warn(f'PDF OCR: the second read of the words with digits failed, so they stay as read: {e}')
        return model
