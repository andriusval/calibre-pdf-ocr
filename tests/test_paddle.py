# The unit tests of the Paddle engine that need no model: the line search, the letters, the words and the choice of the engine.

import os
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_engines  # noqa: E402,F401
from calibre_plugins.pdf_ocr import ocr_cache, route  # noqa: E402
from calibre_plugins.pdf_ocr.engines import paddle, tesseract  # noqa: E402
from calibre_plugins.pdf_ocr.engines.tesseract import binary  # noqa: E402
from calibre_plugins.pdf_ocr.engines.paddle import ocr, onnx, reading  # noqa: E402
from calibre_plugins.pdf_ocr.page import common, ink_pictures  # noqa: E402


def line(text, step=10):
    return [(c, 1.0, n * step + step / 2) for n, c in enumerate(text)]


def columns(*ink, width=200):
    out = bytearray(width)
    for a, b in ink:
        out[a:b] = b'\xff' * (b - a)
    return bytes(out)


class ConnectedTest(unittest.TestCase):
    def boxes(self, *rows):
        return sorted(reading._connected(b''.join(bytes(255 if c == '#' else 0 for c in row) for row in rows), len(rows[0])))

    def test_two_arms_that_meet_below_are_one_area(self):
        self.assertEqual(self.boxes('#..#', '#..#', '####'), [(0, 0, 3, 2)])

    def test_areas_that_touch_only_at_a_corner_stay_apart(self):
        self.assertEqual(self.boxes('#...', '.##.'), [(0, 0, 0, 0), (1, 1, 2, 1)])

    def test_a_run_ends_at_the_row_end(self):
        self.assertEqual(self.boxes('..##', '....', '##..'), [(0, 2, 1, 2), (2, 0, 3, 0)])
        self.assertEqual(self.boxes('..##', '##..'), [(0, 1, 1, 1), (2, 0, 3, 0)])


class LetterTest(unittest.TestCase):
    CHARS = ['', 'a', 'b', ' ']

    def test_a_repeated_step_is_one_letter_and_a_blank_step_starts_a_new_one(self):
        found = reading.decode([1, 1, 0, 1, 2, 2], [.9, .8, 1, .7, .6, .5], self.CHARS)
        self.assertEqual(found, [('a', .9, 0), ('a', .7, 3), ('b', .6, 4)])

    def test_the_dictionary_must_have_the_size_of_the_model(self):
        self.assertEqual(reading.characters('a\nb\n', 4), self.CHARS)
        self.assertEqual(reading.characters('a\nb\n', 3), self.CHARS[:3])
        with self.assertRaises(ValueError):
            reading.characters('a\nb\n', 5)

    def test_right_to_left_text_keeps_the_order_of_a_number(self):
        # The left side has the characters from left to right on the page, and the right side has them as people read them.
        for page, text in (('12 גבא', 'אבג 12'), ('גבא 12,345 ד', 'ד 12,345 אבג'), ('גבא ١٩٤٥ ד', 'ד ١٩٤٥ אבג'), ('%15 אב', 'בא 15%'), ('15% אב', 'בא 15%'),
                           ('1914 - 1918 א', 'א 1918 - 1914')):
            with self.subTest(text=text):
                self.assertEqual(self.logical(page), text)

    def logical(self, page):
        return ''.join(c for c, _, _ in reading.logical([(c, 1.0, n) for n, c in enumerate(page)]))

    def test_right_to_left_text_keeps_latin_words(self):
        for page, text in (('א Café Zürich ב', 'ב Café Zürich א'), ('ב (Hello world) א', 'א (Hello world) ב'), ('ב world (John Smith) א', 'א world (John Smith) ב'),
                           ('א (ב) ג', 'ג (ב) א'), ('.אב', 'בא.')):
            with self.subTest(text=text):
                self.assertEqual(self.logical(page), text)

    def test_a_latin_line_of_the_model_for_arabic_stays(self):
        self.assertEqual(self.logical('Hello, world (John Smith)'), 'Hello, world (John Smith)')


class WordTest(unittest.TestCase):
    def test_the_gap_in_the_ink_gives_the_edges(self):
        found = reading.words(line('ab cd'), columns((2, 19), (33, 52)))
        self.assertEqual(found, [('ab', 2, 19), ('cd', 33, 52)])

    def test_words_that_touch_split_at_the_middle(self):
        found = reading.words(line('ab cd'), columns((2, 52)))
        self.assertEqual([w[0] for w in found], ['ab', 'cd'])
        self.assertEqual(found[0][2], found[1][1])

    def test_a_right_to_left_line_keeps_the_places_of_the_words(self):
        letters = [(c, p, x) for c, p, x in reversed(line('cd ab'))]
        self.assertEqual(reading.words(letters, columns((2, 19), (33, 52))), [('ba', 33, 52), ('dc', 2, 19)])

    def test_a_pale_word_keeps_the_places_of_its_letters(self):
        found = reading.words(line('ab cd ef'), columns((33, 52), (62, 80)))
        self.assertEqual(found[0], ('ab', 5, 15))
        found = reading.words(line('ab cd'), columns((2, 19)))
        self.assertEqual(found[1][2], 46)

    def test_a_line_without_dark_ink_keeps_its_words(self):
        self.assertEqual([w[0] for w in reading.words(line('ab cd'), columns())], ['ab', 'cd'])
        self.assertEqual(reading.words([], columns((2, 5))), [])


class LineBoxTest(unittest.TestCase):
    def setUp(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('this test needs Pillow')
        self.chance = Image.new('L', (200, 60), 0)

    def test_a_line_that_is_not_level_stays(self):
        # Such a line fills less than half of its box.
        for x in range(10, 190):
            y = 10 + x // 20
            self.chance.paste(230, (x, y, x + 1, y + 6))
        self.assertEqual(len(reading.line_boxes(self.chance)), 1)

    def test_an_area_that_the_model_is_not_sure_about_goes(self):
        self.chance.paste(100, (10, 10, 190, 20))
        self.assertEqual(reading.line_boxes(self.chance), [])

    def test_the_box_grows(self):
        self.chance.paste(230, (50, 20, 150, 30))
        (x0, y0, x1, y1), = reading.line_boxes(self.chance)
        self.assertTrue(x0 < 50 and y0 < 20 and x1 > 149 and y1 > 29)


class SignTest(unittest.TestCase):
    def test_a_word_with_vowel_signs_is_text(self):
        self.assertTrue(ink_pictures._text_word((0, 0, 90, 30, 99.0, 'తెలుగు', (0,))))
        self.assertTrue(common._word_line('ద్రావిడభాషా కుటుంబంలో'))
        self.assertFalse(common._word_line('.- |'))


class OnnxTest(unittest.TestCase):
    def test_an_unknown_library_version_is_an_error(self):
        base = types.SimpleNamespace(GetVersionString=lambda: b'0.1', GetApi=lambda version: None)
        library = mock.Mock()
        library.OrtGetApiBase.return_value.contents = base
        with mock.patch.object(onnx.ctypes, 'CDLL', return_value=library), self.assertRaises(RuntimeError):
            onnx.Runtime('library')

    def test_the_data_must_fill_the_shape(self):
        runtime = onnx.Runtime.__new__(onnx.Runtime)
        runtime.sessions, runtime.memory, runtime.env = [], None, None
        with self.assertRaises(ValueError):
            runtime.run(None, struct.pack('<3f', 1, 2, 3), (1, 4))


class PageImageTest(unittest.TestCase):
    def test_a_page_file_is_not_mapped(self):
        # Windows does not delete a mapped file, and then the page has no pictures.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'page.pgm')
            with open(path, 'wb') as f:
                f.write(b'P5 800 1200 255\n' + bytes(800 * 1200))
            image = common.open_image(path)
            image.load()
            self.assertIsNone(getattr(image, 'map', None))
            self.assertEqual(image.size, (800, 1200))


class CacheTest(unittest.TestCase):
    def test_a_second_read_of_a_page_uses_no_model(self):
        # The words come back from JSON as lists, and the page model takes them in the same way.
        lines = [((1, 2, 30, 12), [('žodis', 1, 30)], 0.9)]
        reader = mock.Mock(identity=['paddle', 'latin'], lines=mock.Mock(return_value=lines))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ocr_cache, 'folder', return_value=os.path.join(tmp, 'cache')):
            path = os.path.join(tmp, 'page')
            for data, reads in ((b'one', 1), (b'one', 1), (b'two', 2)):
                with open(path, 'wb') as f:
                    f.write(data)
                (box, words, sure), = ocr._read_lines(reader, None, path)
                self.assertEqual((tuple(box), [tuple(w) for w in words], sure), lines[0])
                self.assertEqual(reader.lines.call_count, reads)
            reader.identity = ['paddle', 'eslav']
            ocr._read_lines(reader, None, path)
            self.assertEqual(reader.lines.call_count, 3)
            with mock.patch.dict(os.environ, {ocr_cache.ENV_SWITCH: '0'}):
                ocr._read_lines(reader, None, path)
            self.assertEqual(reader.lines.call_count, 4)


class ChoiceTest(unittest.TestCase):
    def options(self, engine):
        return types.SimpleNamespace(pdf_ocr_engine=engine)

    def choose(self, engine, supported=True, **options):
        with mock.patch.object(paddle, 'supported', return_value=supported), mock.patch.object(binary, 'bundled_tesseract', return_value=None), \
                mock.patch.object(binary, 'find_tesseract', return_value=('/bin/tesseract', (5, 5, '5.5.5'), None)):
            return route.choose_engine(self.options(engine), mock.Mock(), **options)

    def test_the_selected_engine(self):
        # The settings of a book can have the old name of the engine.
        for name in ('paddle', 'pdf_oxide'):
            self.assertIsInstance(self.choose(name), paddle.Paddle)
            self.assertIsNone(self.choose(name, tesseract_only=True))
        self.assertIsInstance(self.choose('tesseract_best'), tesseract.Tesseract)

    def test_an_old_calibre_uses_tesseract(self):
        self.assertIsInstance(self.choose('paddle', supported=False), tesseract.Tesseract)

    def test_the_mark_check_downloads_no_models(self):
        with mock.patch.object(paddle, 'supported', return_value=True):
            for installed, engine in ((True, paddle.Paddle), (False, type(None))):
                with mock.patch.object(paddle, 'models_installed', return_value=installed):
                    self.assertIsInstance(route.vote_engine(self.options('paddle'), '', 'lt'), engine)


if __name__ == '__main__':
    unittest.main()
