# The unit tests of the lines that an OCR text layer lost, on small models and page images that the tests make.

import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr import report
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.searchable import lost_lines, scan_pages

LOST = 'these letters stand only in the picture'
ROWS = ['the first line of the page', 'a second row with other words', 'some more text in the block', 'the river was wide and cold',
        'nobody came home that night', LOST, 'a lamp burned near the door', 'she wrote a long letter', 'the train left before noon', 'he closed the old book']


def line(row, text, left=100, width=800, conf=-1.0, scale=1):
    box = (left * scale, (100 + 100 * row) * scale, width * scale, 50 * scale)
    return book_model.Line(box, text, [book_model.Word(w, box, '', conf) for w in text.split()])


def page(rows, number=2, conf=-1.0, scale=1, **kw):
    lines = [line(i, t, conf=conf, scale=scale) for i, t in enumerate(ROWS) if i in rows]
    return book_model.Page(number, 1000 * scale, 1500 * scale, 300, lines=lines, **kw)


def image(rows, left=100, width=800, height=50):
    # One point of the small image is ten points of the page.
    data = [bytearray(b'\xff' * 100) for _ in range(150)]
    for row in rows:
        for y in range(10 + 10 * row, 10 + 10 * row + height // 10):
            data[y][left // 10:(left + width) // 10] = bytes(width // 10)
    return b'P5\n100 150\n255\n' + b''.join(data)


class Reader:
    title = 'Reader'

    def __init__(self, *pages):
        self.pages, self.numbers = list(pages), None

    def ready(self):
        return True

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        self.numbers = numbers
        return book_model.Book('en', pages=self.pages)


KEPT = [i for i in range(len(ROWS)) if i != 5]


class LostLinesTest(unittest.TestCase):
    def read(self, model, images, engine, lang='en'):
        with mock.patch.object(scan_pages, 'on_page_images', lambda pdf, numbers, use, errors: [use(n, images[n]) if n in images else errors.append((n, 'bad page')) for n in numbers]):
            return lost_lines.read(model, None, 'book.pdf', None, mock.Mock(), lang, engine)

    def test_a_lost_line_comes_back_at_its_place(self):
        model = book_model.Book('en', pages=[page(range(10), 1), page(KEPT, 2)])
        reader = Reader(page(range(10), 2, conf=90.0, scale=2))
        self.assertEqual(self.read(model, {1: image(range(10)), 2: image(range(10))}, lambda: reader), [2])
        self.assertEqual(reader.numbers, [2])
        self.assertEqual([ln.text for ln in model.pages[1].lines], ROWS)
        self.assertEqual(model.pages[1].lines[5].box, (100, 600, 800, 50))

    def test_a_layer_with_all_lines_looks_for_no_engine(self):
        def engine():
            raise AssertionError('no page lost a line')
        self.assertEqual(self.read(book_model.Book('en', pages=[page(range(10))]), {2: image(range(10))}, engine), [])

    def test_a_rule_and_a_speck_are_no_lost_line(self):
        self.assertTrue(lost_lines.bands(image(range(10)), page(KEPT)))
        self.assertEqual(lost_lines.bands(image([5], height=10), page(KEPT)), [])
        self.assertEqual(lost_lines.bands(image([5], width=50), page(KEPT)), [])

    def test_ink_in_a_picture_is_no_lost_line(self):
        picture = book_model.Picture((50, 580, 900, 100), 'photo.jpg')
        self.assertEqual(lost_lines.bands(image(range(10)), page(KEPT, pictures=[picture])), [])

    def add(self, text, conf=90.0, **kw):
        found = page(KEPT, **kw)
        ocr = page(range(10), conf=90.0)
        ocr.lines[5] = line(5, text, conf=conf)
        return lost_lines.add_lines(found, ocr, [(0.39, 0.45)])

    def test_marks_and_known_text_stay_out(self):
        self.assertEqual(self.add(LOST), 1)
        self.assertEqual(self.add(LOST, conf=30.0), 0)
        self.assertEqual(self.add('~ .'), 0)
        caption = book_model.Picture((100, 1300, 300, 100), 'photo.jpg', caption='These letters stand only in the picturc')
        self.assertEqual(self.add(LOST, pictures=[caption]), 0)

    def test_a_lost_line_can_share_words_with_its_page(self):
        self.assertEqual(self.add('the first line of the morning letter'), 1)

    def test_a_line_that_the_layer_has_stays_single(self):
        found = page(KEPT)
        self.assertEqual(lost_lines.add_lines(found, page(range(10), conf=90.0), [(0.0, 1.0)]), 1)
        self.assertEqual(len(found.lines), 10)

    def test_a_lost_line_of_the_left_column_stays_in_its_column(self):
        lines = [line(i, f'left {t}', 100, 350) for i, t in enumerate(ROWS) if i != 5] + [line(i, f'right {t}', 550, 350) for i, t in enumerate(ROWS)]
        found = book_model.Page(2, 1000, 1500, 300, lines=lines)
        ocr = book_model.Page(2, 1000, 1500, 300, lines=[line(5, 'quiet zebras jump', 100, 350, 90.0)])
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.45)]), 1)
        self.assertEqual(found.lines[5].text, 'quiet zebras jump')

    def test_one_bad_page_keeps_the_search(self):
        model = book_model.Book('en', pages=[page(range(10), 1), page(KEPT, 2)])
        self.assertEqual(self.read(model, {2: image(range(10))}, lambda: Reader(page(range(10), 2, conf=90.0))), [2])

    def test_a_layer_with_boxes_beside_the_ink_starts_no_engine(self):
        def engine():
            raise AssertionError('the places tell nothing')
        model = book_model.Book('en', pages=[page(KEPT, n) for n in range(1, 31)])
        self.assertEqual(self.read(model, {n: image(range(10)) for n in range(1, 31)}, engine), [])

    def test_a_verse_line_that_repeats_comes_back(self):
        found = page(KEPT)
        found.lines[4].text = LOST
        ocr = page(range(10), conf=90.0)
        ocr.lines[4].text = LOST
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.45)]), 1)

    def test_a_layer_line_beside_its_ink_stays_single(self):
        found = page(KEPT)
        found.lines.insert(5, line(5, 'these letlers stond only in the pictura'))
        for top in (545, 1300):
            found.lines[5].box = (100, top, 800, 50)
            self.assertEqual(lost_lines.add_lines(found, page(range(10), conf=90.0), [(0.39, 0.45)]), 0)

    def test_a_lost_title_keeps_its_size_and_a_footnote_mark_stays_out(self):
        found, ocr = page(KEPT), page(range(10), conf=90.0, scale=2)
        ocr.lines[5].box = (400, 1180, 800, 180)
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.46)]), 1)
        self.assertEqual(found.lines[5].box[3], 90)
        found = page(KEPT)
        ocr.lines[5].role = 'marks'
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.46)]), 0)

    def test_a_short_line_at_the_right_goes_after_the_line_above(self):
        found = page(KEPT)
        found.lines[4].box = (100, 500, 200, 50)
        ocr = book_model.Page(2, 1000, 1500, 300, lines=[line(5, 'the old signature', 600, 300, 90.0)])
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.45)]), 1)
        self.assertEqual(found.lines[5].text, 'the old signature')

    def test_a_caption_beside_the_text_does_not_cut_the_text(self):
        found = page(range(10))
        for ln in found.lines[3:]:
            ln.box = (100, ln.box[1], 400, 50)
        found.lines.insert(0, line(-1, 'a wide line above', 100, 800))
        ocr = book_model.Page(2, 1000, 1500, 300, lines=[line(5, 'the old mill', 600, 300, 90.0)])
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.45)]), 1)
        self.assertEqual(found.lines[4].text, 'the old mill')

    def test_a_caption_under_a_picture_beside_the_text_goes_below_the_text(self):
        found = page(range(10))
        for ln in found.lines[:7]:
            ln.box = (100, ln.box[1], 400, 50)
        ocr = book_model.Page(2, 1000, 1500, 300, lines=[line(5, 'the old mill', 600, 300, 90.0)])
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.45)]), 1)
        self.assertEqual(found.lines[7].text, 'the old mill')
        # The caption can also stand at a height between two lines of the text.
        del found.lines[7]
        ocr.lines[0].box = (600, 630, 300, 45)
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.46)]), 1)
        self.assertEqual(found.lines[7].text, 'the old mill')

    def test_text_that_runs_up_the_margin_stays_out(self):
        found, ocr = page(KEPT), page(range(10), conf=90.0)
        ocr.lines[5].box = (980, 600, 10, 60)
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.45)]), 0)

    def test_a_line_goes_after_both_parts_of_a_row(self):
        found = page(KEPT)
        found.lines[4:5] = [line(4, 'nobody came', 100, 300), line(4, 'home that night', 500, 400)]
        found.lines[5].box = (500, 497, 400, 50)
        self.assertEqual(lost_lines.add_lines(found, page(range(10), conf=90.0), [(0.39, 0.45)]), 1)
        self.assertEqual(found.lines[6].text, LOST)

    def test_without_a_picture_search_high_ink_is_a_photo(self):
        found = page((0, 1, 2, 7, 8, 9))
        found.lines += [line(10 + i, f'a last row {i}') for i in range(3)]
        photo = image([0, 1, 2, 7, 8, 9])
        size = photo.index(b'255\n') + 4
        data = bytearray(photo[size:])
        for y in range(42, 75):
            data[y * 100 + 20:y * 100 + 80] = bytes(60)
        photo = photo[:size] + bytes(data)
        self.assertTrue(lost_lines.bands(photo, found))
        self.assertEqual(lost_lines.bands(photo, found, lost_lines.PHOTO_HEIGHT), [])

    def test_a_failed_page_goes_into_the_check_list(self):
        with mock.patch.object(report, 'check') as check:
            self.read(book_model.Book('en', pages=[page(KEPT)]), {2: image(range(10))}, lambda: Reader())
        self.assertIn('failed on them', check.call_args[0][0])

    def test_the_words_of_the_layer_stay_sure(self):
        model = book_model.Book('en', pages=[page(KEPT)])
        model.pages[0].lines.insert(5, line(5, 'nobody misreed', conf=60.0))
        self.assertEqual(model.unsure_words(90), {'misreed'})

    def test_the_notes_of_a_few_pages_do_not_stay(self):
        with mock.patch.object(report, '_current', report.Report()) as current:
            report.note('pages', 1)
            with report.apart():
                report.note('pages', 2)
                report.check('a page failed')
            self.assertEqual((current.items, current.checks), ({'pages': 1}, {}))

    def test_a_page_foot_before_the_notes_does_not_move_the_line(self):
        found = page(KEPT)
        found.lines.insert(3, found.lines.pop())
        ocr = book_model.Page(2, 1000, 1500, 300, lines=[line(5, LOST, conf=90.0)])
        self.assertEqual(lost_lines.add_lines(found, ocr, [(0.39, 0.45)]), 1)
        texts = [ln.text for ln in found.lines]
        self.assertEqual(texts.index(LOST), texts.index(ROWS[4]) + 1)

    def test_without_an_engine_the_user_gets_the_pages(self):
        with mock.patch.object(report, 'check') as check:
            self.assertEqual(self.read(book_model.Book('en', pages=[page(KEPT)]), {2: image(range(10))}, lambda: None), [])
        self.assertIn('PDF pages 2.', check.call_args[0][0])


if __name__ == '__main__':
    unittest.main()
