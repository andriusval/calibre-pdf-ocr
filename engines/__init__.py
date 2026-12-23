# The interface of the OCR engines, so that the routes and the book model do not depend on the name of an engine.

import tempfile
from concurrent.futures import ThreadPoolExecutor


class Engine:
    # The name for the log and the user.
    title = ''
    # The name of the route in a saved book model.
    source = ''
    # The model that reads a book without a language, as the user sees it.
    default_model = 'English'
    # Another engine reads the book after a failure only when this one needs a program that can be missing or old.
    needs_program = False

    def __str__(self):
        return self.title

    def ready(self):
        return True

    def run(self, job, items, workers):
        # Returns the results of the page jobs in order; an engine that cannot work in threads overrides this.
        with ThreadPoolExecutor(max(1, min(workers, len(items)))) as ex:
            return list(ex.map(job, items))

    def reader(self, plugin_path, pdf_path, lang, tmp, last, log):
        # Returns read(page number), which gives the text lines and their mean confidence or None; pages go up to last.
        raise NotImplementedError

    def script(self, plugin_path, pdf_path, number, log):
        # Returns the script of a page, such as 'Cyrillic', '' for an unknown script, or None when the engine cannot find scripts.
        return None

    def sample(self, plugin_path, pdf_path, lang, numbers, log):
        # Returns the text and the confidence of a few pages, before a full OCR run.
        from calibre_plugins.pdf_ocr.page.common import MAX_WORKERS
        with tempfile.TemporaryDirectory(prefix='pdf_ocr_sample_') as tmp:
            read = self.reader(plugin_path, pdf_path, lang, tmp, max(numbers), log)
            return self.run(read, numbers, MAX_WORKERS)

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None, images=False):
        # Returns the book model of all or only these pages; fill adds text layer lines, and images reads also the pages with a text layer.
        raise NotImplementedError
