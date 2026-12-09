# Unit tests of the rules of model_html on small book models that the tests make, so no PDF is necessary.

import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# calibre loads the plugin as calibre_plugins.pdf_ocr, so the tests give the same package name to the repository folder.
if 'calibre_plugins.pdf_ocr' not in sys.modules:
    sys.modules['calibre_plugins'] = types.ModuleType('calibre_plugins')
    sys.modules['calibre_plugins'].__path__ = []
    sys.modules['calibre_plugins.pdf_ocr'] = types.ModuleType('calibre_plugins.pdf_ocr')
    sys.modules['calibre_plugins.pdf_ocr'].__path__ = [ROOT]

from calibre_plugins.pdf_ocr.engines.tesseract import book_model, model_geometry, model_html  # noqa: E402

WIDTH, HEIGHT, DPI = 2480, 3508, 300
LEFT, RIGHT = 300, 2180
LINE, PITCH = 40, 60
WORDS = ('the river ran past the old mill and the boys watched it from the bank while the sun went down behind '
         'the hills and the wind came cold over the water').split()


class Log:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def line(x, y, text, height=LINE, width=None, style=''):
    tokens = text.split()
    width = width or max(40, 30 * len(text))
    step = width / max(1, len(tokens))
    words = [book_model.Word(t, (round(x + k * step), y, round(step * 0.9), height), style, 90.0) for k, t in enumerate(tokens)]
    return book_model.Line((x, y, width, height), text, words)


def prose(start, count, first=0, left=LEFT, right=RIGHT, height=LINE, pitch=PITCH, last_full=False):
    # Lines of one paragraph that fill the column, with a short last line that ends the sentence.
    out = []
    for k in range(count):
        words = [WORDS[(first + k * 7 + j) % len(WORDS)] for j in range(9)]
        full = k < count - 1 or last_full
        text = ' '.join(words) + ('' if full else '.')
        out.append(line(left, start + k * pitch, text, height, (right - left) if full else (right - left) // 2))
    return out


def page(number, lines, height=HEIGHT):
    return book_model.Page(number, WIDTH, height, DPI, '', lines, [])


def body_page(number, top=300, paragraphs=3, lines=8):
    out, y = [], top
    for k in range(paragraphs):
        out += prose(y, lines, first=number + k)
        y += lines * PITCH
    return page(number, out)


def classify(pages):
    book = book_model.Book('en', pages=pages)
    model_html.classify(book, Log())
    return book


def blocks(book):
    lines = {(p.number, i): ln for p in book.pages for i, ln in enumerate(p.lines)}
    return [(b.kind, b.level, ' '.join(lines[(n, i)].text for n, i, *_ in b.lines)) for b in book.blocks if b.lines]


def text_of(book):
    return ' '.join(text for _, _, text in blocks(book))


class Columns(unittest.TestCase):
    def test_columns_read_one_after_the_other(self):
        # The model has the lines from top to bottom, so the lines of the two columns alternate in it.
        left = prose(400, 20, left=200, right=1180, last_full=True)
        right = prose(400, 20, first=3, left=1300, right=2280)
        for ln in left:
            ln.text = ln.text + ' alpha'
        for ln in right:
            ln.text = ln.text + ' omega'
        mixed = sorted(left + right, key=lambda ln: (ln.box[1], ln.box[0]))
        book = classify([body_page(1), page(2, mixed), body_page(3)])
        text = text_of(book)
        middle = text[text.index('alpha'):text.rindex('omega')]
        self.assertNotIn('omega', middle[:middle.rindex('alpha')])

    def test_columns_over_a_narrow_gutter_read_one_after_the_other(self):
        # OCR boxes of two columns can touch over a narrow gutter, as in an old magazine.
        left = prose(400, 20, left=200, right=1215, last_full=True)
        right = prose(400, 20, first=3, left=1210, right=2280)
        for ln in left:
            ln.text = ln.text + ' alpha'
        for ln in right:
            ln.text = ln.text + ' omega'
        mixed = sorted(left + right, key=lambda ln: (ln.box[1], ln.box[0]))
        book = classify([body_page(1), page(2, mixed), body_page(3)])
        text = text_of(book)
        middle = text[text.index('alpha'):text.rindex('omega')]
        self.assertNotIn('omega', middle[:middle.rindex('alpha')])

    def test_text_beside_a_picture_is_not_two_columns(self):
        # The lines beside a picture touch the lines below it at the edge of the picture, but not at the same height.
        lines = prose(400, 10, left=1180, right=2280, last_full=True) + prose(400 + 10 * PITCH, 10, first=3, left=200, right=1190)
        boxes = [model_geometry._Line(None, ln, 72 / DPI) for ln in lines]
        self.assertEqual(model_geometry._gutters(boxes, 10), [])

    def test_columns_with_a_wide_gap_stay_beside_pictures(self):
        # A picture in each column leaves few lines at the same height, but a wide gutter still shows two columns.
        lines = prose(400, 12, left=200, right=1180, last_full=True) + prose(400 + 8 * PITCH, 12, first=3, left=1300, right=2280)
        boxes = [model_geometry._Line(None, ln, 72 / DPI) for ln in lines]
        self.assertEqual(len(model_geometry._gutters(boxes, 10)), 1)

    def test_contents_with_numbers_is_not_two_columns(self):
        lines = []
        for k in range(12):
            y = 400 + k * 80
            lines.append(line(LEFT, y, f'chapter title number {k} of the book', width=900))
            lines.append(line(2050, y, str(10 + 20 * k), width=80))
        self.assertEqual(model_geometry._gutters([model_geometry._Line(None, ln, 72 / DPI) for ln in lines], 10), [])


class Ornaments(unittest.TestCase):
    def test_small_number_between_scenes_goes(self):
        lines = prose(300, 8) + [line(1200, 300 + 8 * PITCH + 40, '1134', height=18, width=80)] + prose(300 + 10 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertNotIn('1134', text_of(book))

    def test_date_line_stays(self):
        lines = prose(300, 8) + [line(1100, 300 + 8 * PITCH + 40, '2002 12 25', height=18, width=280)] + prose(300 + 10 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertIn('2002 12 25', text_of(book))


class ChapterLabels(unittest.TestCase):
    def test_label_and_title_make_one_heading(self):
        lines = [line(1000, 600, '1 SKYRIUS', height=30, width=300), line(700, 720, 'Kodėl mes einame', height=80, width=1000)]
        lines += prose(1200, 10)
        book = classify([body_page(1), page(2, lines), body_page(3), body_page(4)])
        heads = [b for b in blocks(book) if b[0] == 'section_header']
        self.assertEqual(heads, [('section_header', 1, '1 SKYRIUS Kodėl mes einame')])

    def test_number_alone_is_not_a_label(self):
        self.assertIsNone(model_html.CHAPTER_LABEL.fullmatch('12'))
        self.assertIsNone(model_html.CHAPTER_LABEL.fullmatch('Vilnius'))
        self.assertIsNotNone(model_html.CHAPTER_LABEL.fullmatch('IV'))
        self.assertIsNotNone(model_html.CHAPTER_LABEL.fullmatch('4 skyrius.'))


class PageNumbers(unittest.TestCase):
    def test_page_number_at_the_foot_goes(self):
        pages = []
        for n in range(1, 7):
            p = body_page(n)
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(20 + n), width=60))
            pages.append(p)
        book = classify(pages)
        roles = [p.lines[-1].role for p in book.pages]
        self.assertEqual(roles, ['page_number'] * 6)

    def test_page_number_of_a_page_with_small_type_goes(self):
        pages = [body_page(n) for n in range(1, 7)]
        for p in pages:
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(20 + p.number), width=60))
        small = prose(300, 30, height=28, pitch=42)
        small.append(line(1200, 300 + 29 * 42 + 70, '27', height=28, width=50))
        pages.append(page(7, small))
        book = classify(pages)
        self.assertEqual(book.pages[-1].lines[-1].role, 'page_number')


class PageOffset(unittest.TestCase):
    def test_heads_with_page_numbers_give_the_offset(self):
        pages = []
        for n in range(1, 7):
            p = body_page(n, top=400)
            head = f'{n + 10} THE BOOK TITLE' if n % 2 == 0 else f'CHAPTER ONE {n + 10}'
            p.lines.insert(0, line(LEFT, 250, head, height=30, width=700))
            pages.append(p)
        book = classify(pages)
        self.assertEqual((book.page_offset, book.page_last), (-10, 6))
        self.assertEqual([p.lines[0].role for p in book.pages], ['running_head'] * 6)


class TypeSize(unittest.TestCase):
    def test_page_with_larger_type_has_no_headings(self):
        big = prose(300, 6, height=70, pitch=100) + prose(300 + 7 * 100, 6, first=4, height=70, pitch=100)
        book = classify([body_page(n) for n in range(1, 5)] + [page(5, big)] + [body_page(6)])
        self.assertFalse([b for b in blocks(book) if b[0] == 'section_header'])


class Contents(unittest.TestCase):
    def test_contents_page_with_number_lines(self):
        titles = ['Pirmas skyrius', 'Antras skyrius', 'Trečias skyrius']
        lines = [line(1000, 300, 'Turinys', height=60, width=300)]
        # Each title has a part label above it, and OCR reads each page number as a line of its own.
        for k, t in enumerate(titles):
            lines.append(line(LEFT, 450 + k * 180, f'{k + 1} DALIS', width=300))
            lines.append(line(LEFT, 520 + k * 180, t, width=500))
            lines.append(line(2050, 525 + k * 180, str(5 + 4 * k), width=60))
        pages = [body_page(1), page(2, lines)]
        for k, t in enumerate(titles):
            pages.append(page(3 + 2 * k, [line(700, 400, t, height=90, width=900)] + prose(700, 10)))
            pages.append(body_page(4 + 2 * k))
        book = classify(pages)
        index = [text for kind, _, text in blocks(book) if kind == 'document_index']
        self.assertEqual(len(index), len(lines))
        self.assertIn('Pirmas skyrius', index)
        heads = [(level, text) for kind, level, text in blocks(book) if kind == 'section_header']
        self.assertEqual(heads, [(1, t) for t in titles])


if __name__ == '__main__':
    unittest.main()
