# The unit tests of the Paddle engine that need no model: the line search, the letters, the words and the choice of the engine.

import json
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
from calibre_plugins.pdf_ocr.engines.tesseract import binary, line_reread  # noqa: E402
from calibre_plugins.pdf_ocr.engines.paddle import ocr, onnx, reading  # noqa: E402
from calibre_plugins.pdf_ocr.model import book_model, layer_model, model_writer  # noqa: E402
from calibre_plugins.pdf_ocr.page import common, ink_pictures, tables, turned  # noqa: E402
try:
    from PIL import Image
except ImportError:
    raise unittest.SkipTest('this test needs Pillow')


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
        self.assertEqual([w[:3] for w in found], [('ab', 2, 19), ('cd', 33, 52)])

    def test_words_that_touch_split_at_the_middle(self):
        found = reading.words(line('ab cd'), columns((2, 52)))
        self.assertEqual([w[0] for w in found], ['ab', 'cd'])
        self.assertEqual(found[0][2], found[1][1])

    def test_a_right_to_left_line_keeps_the_places_of_the_words(self):
        letters = [(c, p, x) for c, p, x in reversed(line('cd ab'))]
        self.assertEqual([w[:3] for w in reading.words(letters, columns((2, 19), (33, 52)))], [('ba', 33, 52), ('dc', 2, 19)])

    def test_a_pale_word_keeps_the_places_of_its_letters(self):
        found = reading.words(line('ab cd ef'), columns((33, 52), (62, 80)))
        self.assertEqual(found[0][:3], ('ab', 5, 15))
        found = reading.words(line('ab cd'), columns((2, 19)))
        self.assertEqual(found[1][2], 46)

    def test_the_worst_letter_gives_the_confidence_of_a_word(self):
        letters = [('a', 1.0, 5), ('i', 0.6, 15), (' ', 0.3, 25), ('b', 0.9, 35)]
        self.assertEqual([w[3] for w in reading.words(letters, columns((2, 19), (33, 39)))], [0.6, 0.9])

    def test_a_very_wide_gap_is_a_space(self):
        self.assertEqual([w[0] for w in reading.words([('i', 1.0, 5), ('i', 1.0, 15), ('3', 1.0, 90)], columns((2, 20), (85, 95)), 30)], ['ii', '3'])
        self.assertEqual([w[0] for w in reading.words(line('ab'), columns((2, 8), (12, 18)), 30)], ['ab'])
        self.assertEqual([w[0] for w in reading.words([('。', 1.0, 5), ('这', 1.0, 90)], columns((2, 8), (80, 99)), 30)], ['。这'])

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
        self.assertTrue(common.is_word_line('ద్రావిడభాషా కుటుంబంలో'))
        self.assertFalse(common.is_word_line('.- |'))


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
        reader = mock.Mock(identity=['paddle', 'latin'], lines=mock.Mock(return_value=(lines, 0, 1)))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ocr_cache, 'folder', return_value=os.path.join(tmp, 'cache')):
            for page, reads in ((Image.new('L', (9, 9)), 1), (Image.new('L', (9, 9)), 1), (Image.new('L', (9, 9), 5), 2), (Image.new('L', (3, 27)), 3)):
                (box, words, sure), = ocr._read_lines(reader, page)[0]
                self.assertEqual((tuple(box), [tuple(w) for w in words], sure), lines[0])
                self.assertEqual(reader.lines.call_count, reads)
            reader.identity = ['paddle', 'eslav']
            ocr._read_lines(reader, page)
            self.assertEqual(reader.lines.call_count, 4)
            with mock.patch.dict(os.environ, {ocr_cache.ENV_SWITCH: '0'}):
                ocr._read_lines(reader, page)
            self.assertEqual(reader.lines.call_count, 5)


    def test_the_trim_removes_the_oldest_entries_of_the_folders_that_it_looks_at(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ocr_cache, 'folder', return_value=tmp):
            for name in ('00', 'ff'):
                os.mkdir(os.path.join(tmp, name))
                for age in range(4):
                    path = os.path.join(tmp, name, f'{age}.gz')
                    with open(path, 'wb') as f:
                        f.write(bytes(100))
                    os.utime(path, (1000 - age, 1000 - age))
            left = lambda: [sorted(os.listdir(os.path.join(tmp, name))) for name in ('00', 'ff')]
            ocr_cache.trim(400 * ocr_cache.FOLDERS, folders=ocr_cache.FOLDERS)
            self.assertEqual(left(), [['0.gz', '1.gz', '2.gz', '3.gz']] * 2)
            with mock.patch.object(ocr_cache.random, 'sample', return_value=[255]):
                ocr_cache.trim(250 * ocr_cache.FOLDERS)
                self.assertEqual(left(), [['0.gz', '1.gz', '2.gz', '3.gz'], ['0.gz', '1.gz']])
                ocr_cache.trim(1)
            self.assertEqual(left()[1], ['0.gz'])


class LayoutTest(unittest.TestCase):
    def ink(self, *boxes, size=(200, 60)):
        image = Image.new('L', size)
        for box in boxes:
            image.paste(255, box)
        return image

    def test_a_word_box_ends_at_its_ink(self):
        # The ink at the edges of the line box belongs to the lines above and below.
        ink = self.ink((10, 0, 60, 6), (10, 20, 60, 40), (30, 14, 34, 17), (80, 28, 120, 40), (10, 55, 60, 60))
        found = [((5, 0, 130, 60), [('Šone', 10, 60, 0.9), ('mano', 80, 120, 0.9)], 0.9)]
        self.assertEqual(ocr._boxes(ink, found), [[(10, 14, 50, 26), (80, 28, 40, 12)]])

    def test_a_line_without_ink_keeps_its_box(self):
        self.assertEqual(ocr._boxes(self.ink(), [((0, 5, 90, 50), [('a', 0, 90, 0.9)], 0.9)]), [[(0, 5, 90, 45)]])

    def test_only_scripts_with_italics_have_styles(self):
        self.assertTrue(all(map(ocr._has_styles, ('žodis', 'слово', 'λέξη'))))
        self.assertFalse(any(map(ocr._has_styles, ('العدد', '世界人权', 'ข้อความ', '12'))))

    def test_the_styles_go_to_the_words(self):
        words = [(f'žodis{n}', (n * 50, 20), 40, '', (0, 20)) for n in range(50)]
        measures = [(6.0 if n == 7 else 4.0, 1.5 if n == 9 else 0.8) for n in range(50)]
        (page,), count = ocr._with_styles([(1, 900, 900, [(0, 0, 800, 20, words)])], [[measures]])
        self.assertEqual({n: w[3] for n, w in enumerate(page[3][0][4]) if w[3]}, {7: 'b', 9: 'i'})
        self.assertEqual([w[0] for w in page[3][0][4]], [w[0] for w in words])
        self.assertEqual(count, {'b': 1, 'i': 1})

    def test_the_lines_of_a_grid_go_before_the_read(self):
        page = Image.new('L', (900, 500), 255)
        for x in (50, 300, 550, 800):
            page.paste(0, (x, 50, x + 4, 404))
        for y in (50, 167, 284, 400):
            page.paste(0, (50, y, 804, y + 4))
        clean = []
        tables.find(page, [], 300, lambda image: clean.append(image) or [])
        self.assertEqual([image.histogram()[0] for image in clean], [0])

    def test_only_the_words_in_the_table_leave_a_line(self):
        page, found = Image.new('L', (900, 500), 255), [((0, 20, 900, 60), [('text', 10, 100, 0.7), ('cell', 500, 600, 0.9)], 0.9), ((490, 80, 700, 120), [('more', 500, 600, 0.9)], 0.9)]
        table = (450, 0, 400, 400, [['cell'], ['more']], True)
        calibre = {name: mock.MagicMock() for name in ('calibre', 'calibre.ebooks', 'calibre.ebooks.metadata', 'calibre.ebooks.metadata.pdf')}
        with (tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, calibre), mock.patch.object(common, 'render', return_value='p.pgm'), mock.patch.object(common, 'open_image', return_value=page),
                mock.patch.object(ocr, '_read_lines', return_value=(found, 0, 2)), mock.patch.object(ocr, '_find_tables', return_value=[table])):
            open(os.path.join(tmp, 'p.pgm'), 'w').close()
            out = ocr.read_page(None, tmp, 1, (216, 120))
        self.assertEqual([[(w[0], w[5]) for w in ln[4]] for ln in out.lines], [[('text', 70)]])
        self.assertEqual(([len(m) for m in out.measures], len(out.tables), out.errors), ([1], 1, {}))


class PagesTest(unittest.TestCase):
    def read(self, broken):
        # Page 2 fails this many times.
        calls, line = [], (10, 20, 300, 12, [('words', (10, 12), 300, '', (20, 12), 90)])

        def read_page(reader, tmp, number, size):
            calls.append(number)
            if number == 2 and calls.count(2) <= broken:
                raise RuntimeError('memory')
            return ocr.PageRead(600, 800, [line], [[None]], [], {}, None, True)
        with (mock.patch.object(ocr, 'read_page', read_page), mock.patch.object(common, 'page_sizes', return_value={n: (400, 500) for n in (1, 2, 3)}),
                mock.patch.object(ocr, '_recognizer', return_value=lambda word: False), mock.patch.object(ocr_cache, 'start'), mock.patch.object(ocr_cache, 'finish')):
            return ocr._read_pages(None, '', [1, 2, 3], 'en', mock.Mock())[0]

    def test_a_failed_page_gets_a_second_try_at_its_place(self):
        self.assertEqual([(page[0], len(page[3])) for page in self.read(1)], [(1, 1), (2, 1), (3, 1)])

    def test_a_lost_page_stays_without_text(self):
        self.assertEqual([(page[0], page[1], len(page[3])) for page in self.read(2)], [(1, 600, 1), (2, 600, 0), (3, 600, 1)])


class FirstLetterTest(unittest.TestCase):
    def join(self, letter, *others, known=()):
        # Each line is (left, top, width, height, text), and its words have the same width.
        lines = []
        for x, y, w, h, text in (letter, *others):
            step = w / len(text.split())
            lines.append((x, y, w, h, [(t, (x + k * step, h), step, '', (y, h)) for k, t in enumerate(text.split())]))
        measures = [[n] * len(ln[4]) for n, ln in enumerate(lines)]
        ocr._join_first_letters([(1, 900, 900, lines)], [measures], set(known).__contains__)
        self.assertEqual([len(m) for m in measures], [len(ln[4]) for ln in lines])
        return [' '.join(w[0] for w in ln[4]) for ln in lines], lines

    def test_a_large_letter_joins_the_first_line_beside_it(self):
        texts, lines = self.join((10, 10, 50, 60, 'D'), (55, 12, 400, 20, 'egti buvo'), (65, 40, 400, 20, 'malonu ir'), (10, 80, 400, 20, 'gera'))
        self.assertEqual(texts, ['Degti buvo', 'malonu ir', 'gera'])
        self.assertEqual((lines[0][0], lines[0][2], lines[0][4][0][1][0]), (10, 445, 10))

    def test_a_letter_that_is_a_word_stays_apart(self):
        self.assertEqual(self.join((10, 10, 50, 60, 'A'), (65, 12, 400, 20, 'boat came'), (10, 80, 400, 20, 'a boat'))[0][0], 'A boat came')
        # The dictionary knows a word that the book has only once.
        rare = (10, 10, 50, 60, 'A'), (65, 12, 400, 20, 'gentleman came'), (10, 80, 400, 20, 'a boat')
        self.assertEqual(self.join(*rare, known=['gentleman'])[0][0], 'A gentleman came')
        self.assertEqual(self.join((10, 10, 50, 60, 'A'), (65, 12, 400, 20, 'lice came'), (10, 80, 400, 20, 'a boat'), known=['alice', 'lice'])[0][0], 'Alice came')

    def test_a_roman_number_beside_a_title_in_capitals_stays_a_line(self):
        title = (10, 10, 50, 60, 'V'), (65, 30, 400, 20, 'KELIONĖ NAMO')
        self.assertEqual(self.join(*title)[0], ['V', 'KELIONĖ NAMO'])
        self.assertEqual(self.join((10, 10, 50, 60, 'V'), (65, 30, 400, 20, 'AKARAS NAMIE'), known=['vakaras'])[0], ['VAKARAS NAMIE'])

    def test_two_large_letters_in_a_row_do_not_stop_the_book(self):
        self.assertEqual(self.join((10, 10, 60, 100, 'T'), (75, 30, 30, 40, 'H'), (110, 45, 200, 15, 'e old mill'))[0], ['TH', 'e old mill'])

    def test_a_letter_above_the_text_or_of_its_size_stays_a_line(self):
        self.assertEqual(self.join((200, 10, 50, 60, 'I'), (10, 100, 400, 20, 'the text'))[0], ['I', 'the text'])
        self.assertEqual(self.join((10, 10, 20, 20, 'I'), (35, 10, 400, 20, 'was there'))[0], ['I', 'was there'])


class TurnedPageTest(unittest.TestCase):
    TEXT = [((10, 20 + 30 * n, 400, 45 + 30 * n), [('eilutė', 10, 200), ('teksto', 210, 400)], 0.97) for n in range(10)]
    MARKS = [(box, [('a|ə', 10, 200)], 0.6) for box, _, _ in TEXT]
    HEAD = ((10, 5, 200, 25), [('Skyrius', 10, 200)], 0.95)

    def read(self, first, *turned_reads):
        page = Image.new('L', (500, 700), 255)
        with mock.patch.object(ocr, '_read_lines', side_effect=[first] + [(found, 0, len(found)) for found in turned_reads]) as asked:
            found, image, turn, readable = ocr._read_upright(None, page)
        return found, turn and turn.angle, image.size, asked.call_count, readable

    def test_a_clear_page_has_one_read(self):
        self.assertEqual(self.read((self.TEXT, 0, 10)), (self.TEXT, None, (500, 700), 1, True))
        # A picture with a few marks and an empty page are no turned pages.
        self.assertEqual(self.read(([], 0, 2))[1:], (None, (500, 700), 1, True))

    def test_an_upside_down_page_turns(self):
        self.assertEqual(self.read((self.MARKS, 0, 10), self.TEXT), (self.TEXT, 180, (500, 700), 2, True))

    def test_a_page_on_its_side_tries_both_turns_and_keeps_its_head(self):
        found, angle, size, reads, _ = self.read(([self.HEAD], 10, 11), [self.HEAD] + self.MARKS, [self.HEAD] + self.TEXT)
        self.assertEqual((len(found), angle, size, reads), (11, 270, (700, 525), 3))

    def test_a_page_that_no_turn_makes_clear_is_no_text(self):
        marks = [(box, words * 3, sure) for box, words, sure in self.MARKS]
        self.assertEqual(self.read((marks, 0, 10), marks), (marks, None, (500, 700), 2, False))
        # A few marks in a picture do not make the whole page a picture.
        self.assertEqual(self.read((self.MARKS[:3], 0, 3), self.MARKS[:3])[4], True)

    def test_a_pale_page_keeps_its_text(self):
        pale = [(box, words, 0.66) for box, words, _ in self.TEXT]
        self.assertEqual(self.read((pale, 0, 10), self.MARKS)[1:], (None, (500, 700), 2, True))

    def test_an_error_in_the_second_read_keeps_the_first_read(self):
        page = Image.new('L', (500, 700), 255)
        with mock.patch.object(ocr, '_read_lines', side_effect=[(self.MARKS, 0, 10), RuntimeError('memory')]):
            self.assertEqual(ocr._read_upright(None, page)[0], self.MARKS)

    def test_an_upright_caption_below_the_margin_stays(self):
        caption = (100, 150, 400, 170), [('Lentelės', 100, 200), ('pavadinimas', 210, 400)], 0.96
        mark = (100, 300, 130, 320), [('ab', 100, 130)], 0.9
        self.assertEqual(ocr._heads([caption, mark], (500, 700)), [(0.2, 150 / 700, 0.8, 170 / 700)])

    def test_the_upright_image_keeps_the_colour_of_the_paper(self):
        for mode, paper in (('L', 200), ('RGB', (200, 200, 200))):
            out = turned.upright(Image.new(mode, (100, 200), paper), turned.Turn(90, [(0.2, 0.02, 0.4, 0.05)]))
            self.assertEqual(out.getcolors(), [(out.width * out.height, paper)])

    def test_the_upright_image_keeps_the_places_of_the_margins(self):
        page = Image.new('L', (100, 200), 255)
        page.paste(0, (20, 4, 40, 10))
        page.paste(50, (20, 190, 40, 196))
        page.paste(100, (90, 50, 100, 60))
        out = turned.upright(page, turned.Turn(90, [(0.2, 0.02, 0.4, 0.05), (0.2, 0.95, 0.4, 0.98)]))
        self.assertEqual(out.size, (200, 10 + 100 + 10))
        self.assertEqual((out.getpixel((75, 6)), out.getpixel((75, 112)), out.getpixel((145, 105))), (0, 50, 100))
        self.assertEqual(out.histogram()[0], 120)


class LoadTest(unittest.TestCase):
    def reader(self, load):
        with mock.patch.object(reading.onnx, 'Runtime') as runtime:
            runtime.return_value.load = load
            return reading.Reader('', b'1', b'2', 'a\n', 'latin')

    def test_the_models_load_for_the_first_page_only(self):
        load = mock.Mock()
        reader = self.reader(load)
        self.assertEqual(load.call_count, 0)
        reader.load()
        reader.load()
        self.assertEqual(load.call_count, 3)

    def test_a_model_that_cannot_load_gives_one_error_for_all_pages(self):
        load = mock.Mock(side_effect=[1, MemoryError('full')])
        reader = self.reader(load)
        for _ in range(3):
            with self.assertRaisesRegex(RuntimeError, 'full'):
                reader.load()
        self.assertEqual(load.call_count, 2)
        reader.runtime.close.assert_called_once()


class SecondReadTest(unittest.TestCase):
    def read(self, found, bundled=None, error=None, version=(5, 5, '5.5.5'), lang='lt'):
        self.log = mock.Mock()
        with (mock.patch.object(ocr, 'book', return_value='model'), mock.patch.object(binary, 'find_tesseract', return_value=(found, version, False)),
              mock.patch.object(binary, 'program_version', return_value=(5, 5, '5.5.5')),
              mock.patch.object(binary, 'bundled_tesseract', return_value=bundled) as own, mock.patch.object(line_reread, 'reread', side_effect=error) as reread):
            model = paddle.Paddle().book_model(types.SimpleNamespace(plugin_path='p.zip'), 'a.pdf', None, self.log, lang, None, False)
        self.assertEqual(model, 'model')
        # The user selected PaddleOCR, so the second read must not download the Tesseract program.
        self.assertTrue(all(call.kwargs == {'download': False} for call in own.call_args_list))
        return [call.args[2] for call in reread.call_args_list]

    def test_tesseract_reads_the_unknown_words_again(self):
        self.assertEqual(self.read('/bin/tesseract', 'own.exe'), ['/bin/tesseract'])
        self.assertEqual(self.read(None, 'own.exe'), ['own.exe'])

    def test_the_own_tesseract_is_better_than_an_old_one(self):
        self.assertEqual(self.read('old.exe', 'own.exe', version=(4, 1, '4.1.0')), ['own.exe'])
        self.assertEqual(self.read('old.exe', None, version=(4, 1, '4.1.0')), ['old.exe'])

    def test_a_language_without_a_tesseract_model_gets_no_second_read(self):
        self.assertEqual([self.read('/bin/tesseract', lang=lang) for lang in (None, 'id')], [[], []])

    def test_the_book_needs_no_tesseract(self):
        self.assertEqual(self.read(None), [])

    def test_a_large_first_letter_is_not_read_again(self):
        def words(*texts):
            return [(text, (55 + 80 * n, 20), 70, '', (12, 20), 95.0) for n, text in enumerate(texts)]

        def found(lines):
            page = book_model.Page(1, 900, 900, 300, '', layer_model.to_lines(lines, 1, 1), [])
            parts, _ = line_reread.candidates(book_model.Book('lt', pages=[page]), lambda word: word != 'Duran', 101)
            return page.lines[0].words, len(parts)
        lines = [(10, 10, 50, 60, [('D', (10, 60), 50, '', (10, 60), 99.0)]), (55, 12, 400, 20, words('uran', 'buvo', 'labai', 'toli', 'namo'))]
        ocr._join_first_letters([(1, 900, 900, lines)], [[[None], [None] * 5]], {'duran'}.__contains__)
        joined, count = found(lines)
        self.assertEqual((model_writer._styled(joined, ''), count), ('Duran buvo labai toli namo', 0))
        self.assertEqual(found([(55, 12, 400, 20, words('Duran', 'buvo', 'labai', 'toli', 'namo'))])[1], 1)

    def test_a_failed_second_read_keeps_the_book(self):
        self.read('/bin/tesseract', error=OSError('no network'))
        self.log.warn.assert_called_once()


class ChoiceTest(unittest.TestCase):
    def options(self, engine):
        return types.SimpleNamespace(pdf_ocr_engine=engine)

    def choose(self, engine, supported=True, **options):
        with mock.patch.object(paddle, 'supported', return_value=supported), mock.patch.object(binary, 'bundled_tesseract', return_value=None), \
                mock.patch.object(binary, 'find_tesseract', return_value=('/bin/tesseract', (5, 5, '5.5.5'), None)):
            return route.choose_engine(self.options(engine), mock.Mock(), **options)

    def test_the_selected_engine(self):
        self.assertIsInstance(self.choose('paddle'), paddle.Paddle)
        self.assertIsNone(self.choose('paddle', tesseract_only=True))
        self.assertIsInstance(self.choose('tesseract_best'), tesseract.Tesseract)

    def test_a_language_without_its_letters_goes_to_tesseract(self):
        self.assertIsInstance(self.choose('paddle', lang='vi'), tesseract.Tesseract)
        self.assertIsInstance(self.choose('paddle', lang='vi', tesseract_only=True), tesseract.Tesseract)
        for lang in ('lt', None):
            self.assertIsInstance(self.choose('paddle', lang=lang), paddle.Paddle)

    def test_no_tesseract_leaves_paddle_for_each_language(self):
        with mock.patch.object(paddle, 'supported', return_value=True), mock.patch.object(binary, 'find_tesseract', return_value=(None, None, None)), \
                mock.patch.object(sys.modules['calibre_plugins.pdf_ocr'], 'tesseract_install_hint', lambda **k: 'hint', create=True):
            self.assertIsInstance(route.choose_engine(self.options('paddle'), mock.Mock(), lang='vi'), paddle.Paddle)

    def test_the_dialog_shows_the_version_of_the_models(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ocr_models.json'), encoding='utf-8') as f:
            models = json.load(f)['languages']
        for name, model in models.items():
            self.assertIn(paddle.model_version(name), model['rec']['url'])

    def test_an_old_calibre_uses_tesseract(self):
        self.assertIsInstance(self.choose('paddle', supported=False), tesseract.Tesseract)

    def test_the_mark_check_downloads_no_models(self):
        with mock.patch.object(paddle, 'supported', return_value=True):
            for installed, engine in ((True, paddle.Paddle), (False, type(None))):
                with mock.patch.object(paddle, 'models_installed', return_value=installed):
                    self.assertIsInstance(route.vote_engine(self.options('paddle'), '', 'lt', mock.Mock()), engine)

    def test_the_layer_checks_use_the_tesseract_of_the_plugin_without_a_download(self):
        with mock.patch.object(binary, 'find_tesseract', return_value=(None, None, None)), mock.patch.object(binary, 'program_version', return_value=(5, 5, '5.5.5')), \
                mock.patch.object(binary, 'bundled_tesseract', return_value='own.exe') as own:
            engine = route.vote_engine(self.options('tesseract'), 'plugin.zip', 'lt', mock.Mock())
        self.assertEqual(engine.path, 'own.exe')
        self.assertIs(own.call_args.kwargs['download'], False)


if __name__ == '__main__':
    unittest.main()
