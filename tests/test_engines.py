# The unit tests of the engine routes: which engine reads the pages after an engine fails.

import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for name, path in (('calibre_plugins', []), ('calibre_plugins.pdf_ocr', [ROOT])):
    if name not in sys.modules:
        module = types.ModuleType(name)
        module.__path__ = path
        sys.modules[name] = module

# The flow needs only the name of calibre's PDF Input here, and the other tests must not see this stand-in.
CALIBRE = 'calibre.ebooks.conversion.plugins.pdf_input'
stand_in = {CALIBRE.rsplit('.', n)[0]: types.ModuleType('calibre') for n in range(5)}
stand_in[CALIBRE].PDFInput = object
with mock.patch.dict(sys.modules, stand_in), mock.patch.object(sys.modules['calibre_plugins.pdf_ocr'], 'OCR_PDF_ENGINES', (), create=True):
    from calibre_plugins.pdf_ocr import convert_flow  # noqa: E402
from calibre_plugins.pdf_ocr import language, report  # noqa: E402
from calibre_plugins.pdf_ocr.engines import Engine, pdfoxide, tesseract  # noqa: E402
from calibre_plugins.pdf_ocr.model import book_model  # noqa: E402
from calibre_plugins.pdf_ocr.model import convert as model_convert  # noqa: E402


class Failing(Engine):
    title = 'Failing'
    source = 'failing'

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None, images=False):
        raise ValueError('no pages')


class Reading(Failing):
    title = 'Reading'
    source = 'reading'

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None, images=False):
        self.images = images
        return lang, fill


class OcrRouteTest(unittest.TestCase):
    def run_ocr(self, engine, has_layer=False, backup=None, lang=None):
        self.plugin = types.SimpleNamespace(plugin_path='', found_language=None)
        stream = types.SimpleNamespace(name='book.pdf')
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                with mock.patch.object(model_convert, 'convert', lambda stream, options, log, lang, source, make: (source, make(None))), \
                        mock.patch.object(language, 'find', lambda *a: 'lt'), \
                        mock.patch.object(convert_flow, '_finish_model', lambda *a: (a[5], a[6])):
                    return convert_flow._ocr(self.plugin, stream, None, mock.Mock(), report, engine, lang, has_layer, has_layer, backup)
            finally:
                os.chdir(old)

    def test_engine_reads_with_the_found_language(self):
        self.assertEqual(self.run_ocr(Reading()), ('reading', ('lt', False)))
        self.assertEqual(self.plugin.found_language, 'lt')

    def test_an_engine_that_cannot_run_gets_no_language_search(self):
        engine = Reading()
        engine.ready = lambda: False
        self.assertEqual(self.run_ocr(engine), ('reading', (None, False)))

    def test_a_rust_panic_is_an_error_that_the_routes_catch(self):
        panic = type('PanicException', (BaseException,), {})
        with self.assertRaises(RuntimeError), pdfoxide.panics('page 1'):
            raise panic('left == right')
        with self.assertRaises(KeyboardInterrupt), pdfoxide.panics('page 1'):
            raise KeyboardInterrupt

    def test_a_rejected_text_layer_gives_the_page_images(self):
        for has_layer in (False, True):
            engine = Reading()
            self.run_ocr(engine, has_layer=has_layer)
            self.assertEqual(engine.images, has_layer)

    def test_failure_with_a_text_layer_leaves_the_layer(self):
        self.assertIsNone(self.run_ocr(Failing(), has_layer=True))

    def test_failure_with_a_backup_leaves_the_backup(self):
        self.assertIsNone(self.run_ocr(Failing(), backup=Reading()))

    def test_failure_of_the_last_engine_stops_the_conversion(self):
        with self.assertRaises(ValueError):
            self.run_ocr(Failing())


class EngineTest(unittest.TestCase):
    def test_each_engine_has_the_interface(self):
        options = types.SimpleNamespace(pdf_ocr_engine='tesseract_best')
        engines = [tesseract.Tesseract('/bin/tesseract', options), pdfoxide.PDFOxide()]
        self.assertEqual([e.source for e in engines], ['tesseract', 'pdfoxide'])
        self.assertEqual(engines[0].variant, 'best')
        for engine in engines:
            self.assertIsNot(type(engine).book_model, Engine.book_model)
            self.assertIsNot(type(engine).reader, Engine.reader)

    def test_pdfoxide_reads_in_the_thread_of_its_engine(self):
        own = threading.get_ident()
        self.assertEqual(pdfoxide.PDFOxide().run(lambda n: (n, threading.get_ident() == own), [1, 2], 8), [(1, True), (2, True)])

    def test_only_words_with_a_confidence_are_measured(self):
        def book(conf):
            line = types.SimpleNamespace(words=[book_model.Word('a', None, 0, conf)])
            return types.SimpleNamespace(pages=[types.SimpleNamespace(lines=[line])])
        self.assertTrue(book_model.Book.measured(book(0.0)))
        self.assertFalse(book_model.Book.measured(book(-1.0)))


if __name__ == '__main__':
    unittest.main()
