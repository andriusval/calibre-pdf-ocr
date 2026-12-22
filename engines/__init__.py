# The interface of the OCR engines, so that the routes and the book model do not depend on the name of an engine.


class Engine:
    # The name for the log and the user.
    title = ''
    # The name of the route in a saved book model.
    source = ''
    # True when the engine can read sample pages, which find the language and check the text layer.
    samples = False

    def __str__(self):
        return self.title

    def ready(self):
        return True

    def find_language(self, plugin_path, pdf_path, log):
        # Returns the language of a book without one, or None when the engine cannot find it.
        return None

    def sample_text(self, plugin_path, pdf_path, lang, numbers, log):
        # Returns the OCR text of the pages with these numbers.
        raise NotImplementedError

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        # Returns the book model of all or only these pages; with fill, the text layer gives the lines that OCR did not read.
        raise NotImplementedError
