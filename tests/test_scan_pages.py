# The unit tests of the pages without text in a PDF with a text layer, on small models that the tests make.

import os
import sys
import tempfile
import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr import conversion_cache
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.page import common
from calibre_plugins.pdf_ocr.searchable import scan_pages

TEXT = 'a line of the body text with some words'


def page(number, count, height=40, state='', picture=None, text=TEXT):
    lines = [book_model.Line((100, 100 + 60 * i, 900, height), text, []) for i in range(count)]
    pictures = [book_model.Picture((0, 0, 1000, 1500), picture)] if picture else []
    return book_model.Page(number, 1000, 1500, 300, state, lines, pictures)


def book(*pages):
    return book_model.Book('en', pages=list(pages))


class Reader:
    title = 'Reader'

    def __init__(self, found):
        self.found, self.numbers = found, None

    def ready(self):
        return True

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        self.numbers = numbers
        for p in self.found.pages:
            for picture in p.pictures:
                with open(os.path.join(picture_dir, picture.name), 'w') as f:
                    f.write('ocr')
        return self.found


class ScanPagesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name

    def read(self, model, engine, options=None):
        return scan_pages.read(model, None, 'book.pdf', options, mock.Mock(), 'en', self.folder, lambda: engine)

    def test_only_the_pages_without_text_go_to_ocr(self):
        model = book(page(1, 20), page(2, 0), page(3, 20))
        reader = Reader(book(page(2, 18)))
        self.assertEqual(self.read(model, reader), [2])
        self.assertEqual(reader.numbers, [2])
        self.assertEqual([len(p.lines) for p in model.pages], [20, 18, 20])

    def test_a_book_with_text_on_each_page_looks_for_no_engine(self):
        def engine():
            raise AssertionError('no page needs OCR')
        self.assertEqual(scan_pages.read(book(page(1, 20)), None, 'book.pdf', None, mock.Mock(), 'en', None, engine), [])

    def test_the_cover_stays_a_picture(self):
        model = book(page(1, 0, picture='cover.jpg'), page(2, 20))
        self.assertEqual(self.read(model, Reader(book(page(1, 9)))), [])
        self.assertEqual(model.pages[0].pictures[0].name, 'cover.jpg')

    def test_a_caption_of_the_layer_stays(self):
        model = book(page(1, 20), page(2, 1, text='The portrait of a woman'))
        self.assertEqual(self.read(model, Reader(book(page(2, 2)))), [])
        self.assertEqual(model.pages[1].lines[0].text, 'The portrait of a woman')

    def test_a_map_with_labels_stays_a_picture(self):
        labels = page(2, 20, text='Aegean Sea')
        self.assertFalse(scan_pages.is_text(labels))
        far = page(2, 4)
        for i, line in enumerate(far.lines):
            line.box = (100 + 200 * i, 100 + 400 * i, 200, 40)
        self.assertFalse(scan_pages.is_text(far))

    def test_a_page_that_is_a_table_is_text(self):
        found = page(2, 1)
        found.pictures = [book_model.Picture((0, 100, 1000, 900), 'ocr-table-2-1.jpg', 'table', rows=[['some words of a cell', 'more words']] * 4)]
        model = book(page(1, 20), page(2, 0, picture='old.jpg'), page(3, 20))
        self.assertEqual(self.read(model, Reader(book(found))), [2])
        self.assertEqual([p.kind for p in model.pages[1].pictures], ['table'])

    def test_a_small_table_among_labels_is_no_text(self):
        labels = page(2, 20, text='two labels')
        labels.pictures = [book_model.Picture((0, 100, 100, 90), 'ocr-table-2-1.jpg', 'table', rows=[['some words', 'more words']] * 4)]
        self.assertFalse(scan_pages.is_text(labels))

    def test_verse_with_short_lines_is_text(self):
        self.assertTrue(scan_pages.is_text(page(2, 8, text='the wind is low')))

    def test_a_script_without_spaces_is_text(self):
        self.assertTrue(scan_pages.is_text(page(2, 8, text='字' * 20)))
        self.assertFalse(scan_pages.is_text(page(2, 20, text='字' * 4)))

    def test_marks_with_a_low_confidence_are_no_text(self):
        marks = page(2, 9)
        for line in marks.lines:
            line.words = [book_model.Word(w, None, '', 20.0) for w in line.text.split()]
        self.assertFalse(scan_pages.is_text(marks))

    def test_a_photo_with_few_letters_stays_a_picture(self):
        model = book(page(1, 20), page(2, 0, picture='photo.jpg'))
        self.assertEqual(self.read(model, Reader(book(page(2, 1)))), [])
        self.assertEqual(self.read(model, Reader(book(page(2, 9, state='picture')))), [])

    def test_the_picture_of_the_scan_goes_and_the_pictures_in_it_stay(self):
        with open(os.path.join(self.folder, 'ocr-picture-2-1.jpg'), 'w') as f:
            f.write('scan')
        with open(os.path.join(self.folder, 'ocr-picture-2-2.jpg'), 'w') as f:
            f.write('scan')
        old = page(2, 0, picture='ocr-picture-2-1.jpg')
        old.pictures.append(book_model.Picture((0, 0, 9, 9), 'ocr-picture-2-2.jpg'))
        self.assertEqual(self.read(book(page(1, 20), old, page(3, 20)), Reader(book(page(2, 9, picture='ocr-picture-2-1.jpg')))), [2])
        self.assertEqual(os.listdir(self.folder), ['ocr-picture-2-1.jpg'])
        with open(os.path.join(self.folder, 'ocr-picture-2-1.jpg')) as f:
            self.assertEqual(f.read(), 'ocr')

    def cover(self, error=None, options=None, state='', box=(0, 0, 1000, 1500), dpi=300):
        # A book whose last page has a cut picture with a caption and a table, and the last page after the read.
        def cut(command, **options):
            if error:
                raise error
            self.dpi = command[command.index('-r') + 1]
            with open(os.path.join(options['cwd'], 'cover.jpg'), 'w') as f:
                f.write('cover')
        scan = page(2, 9, picture='ocr-picture-2-1.jpg', state=state)
        scan.dpi, scan.pictures[0].box, scan.pictures[0].caption = dpi, box, 'The writer'
        scan.pictures.append(book_model.Picture((0, 0, 9, 9), 'table', 'table'))
        scan.lines[0].box = (100, -20, 900, 40)
        model = book(page(1, 20), page(2, 0))
        tools = mock.Mock(get_tools=lambda: ('pdfinfo', 'pdftoppm'))
        with mock.patch.dict(sys.modules, {'calibre.ebooks.metadata.pdf': tools}), mock.patch.object(common, 'run_tool', cut), \
                mock.patch.object(conversion_cache, 'place_pdf', lambda *a: None), mock.patch.object(scan_pages, '_inked', lambda m, p, numbers, log: numbers):
            self.assertEqual(self.read(model, Reader(book(scan)), options), [2])
        return model.pages[1]

    def test_a_back_cover_keeps_its_image_and_its_text(self):
        last = self.cover()
        self.assertEqual([(p.name, p.kind, p.caption) for p in last.pictures], [('ocr-cover-2.jpg', 'picture', 'The writer'), ('table', 'table', '')])
        # The image comes before the first line, also when the line box starts above the page.
        self.assertLess(last.pictures[0].box[1] + last.pictures[0].box[3], last.lines[0].box[1])
        self.assertEqual(self.dpi, '150')
        self.assertEqual(len(last.lines), 9)
        self.assertNotIn('ocr-picture-2-1.jpg', os.listdir(self.folder))

    def test_other_last_pages_keep_their_cut_pictures(self):
        # A failed image, a page of a preview, a turned page and a text page with a logo.
        for case in ({'error': OSError('no tool')}, {'options': mock.Mock(pdf_ocr_preview=True)}, {'state': 'turned'}, {'box': (0, 0, 200, 150)}):
            with self.subTest(case=case):
                self.assertEqual([p.name for p in self.cover(**case).pictures], ['ocr-picture-2-1.jpg', 'table'])

    def test_the_image_of_a_huge_cover_is_small(self):
        self.cover(dpi=72)
        self.assertEqual(self.dpi, '36')

    def test_ocr_lines_get_the_type_size_of_the_layer(self):
        model = book(page(1, 20, height=52), page(2, 0), page(3, 20, height=52))
        scan = page(2, 18, height=40)
        scan.lines[0].box = (100, 40, 500, 60)
        self.read(model, Reader(book(scan)))
        self.assertEqual([ln.box[3] for ln in model.pages[1].lines[:2]], [78, 52])
        # The middle of a line stays in its place, so the steps between the lines do not change.
        self.assertEqual(model.pages[1].lines[1].box[1], 160 - 6)

    def test_layer_words_are_sure_beside_a_scanned_page(self):
        model = book(page(1, 20, text='a rare wordd in the layer'), page(2, 0))
        for line in model.pages[0].lines:
            line.words = [book_model.Word(w, None) for w in line.text.split()]
        scan = page(2, 18, text='one wordd and an odd misreed')
        for line in scan.lines:
            line.words = [book_model.Word(w, None, '', 70.0) for w in line.text.split()]
        self.read(model, Reader(book(scan)))
        self.assertTrue(model.pages[1].scanned)
        self.assertIn('misreed', model.unsure_words(90))
        self.assertNotIn('wordd', model.unsure_words(90))

    def test_ink(self):
        def image(rows):
            return b'P5\n100 100\n255\n' + b''.join(rows)
        blank, text = b'\xff' * 100, b'\xff' * 20 + b'\x00' * 60 + b'\xff' * 20
        self.assertFalse(scan_pages.has_ink(image([blank] * 100)))
        self.assertTrue(scan_pages.has_ink(image([blank] * 50 + [text] * 2 + [blank] * 48)))
        self.assertFalse(scan_pages.has_ink(image([blank] * 50 + [text] * 2 + [blank] * 48), [(0.2, 0.5, 0.6, 0.02)]))
        # Light text on a dark page is ink too.
        self.assertTrue(scan_pages.has_ink(image([b'\x00' * 100] * 98 + [b'\x00' * 40 + b'\xff' * 60] * 2)))

    def test_empty_pages_look_for_no_engine(self):
        def engine():
            raise AssertionError('no page has ink')
        with mock.patch.object(scan_pages, '_inked', lambda *a: []):
            self.assertEqual(scan_pages.read(book(page(1, 20), page(2, 0)), None, 'book.pdf', None, mock.Mock(), 'en', None, engine), [])

    def test_only_the_text_of_scanned_pages_gets_the_repairs(self):
        from calibre_plugins.pdf_ocr.model import model_writer
        from calibre_plugins.pdf_ocr.repair import word_repair
        model = book(page(1, 1), page(2, 1), page(3, 1))
        model.pages[1].scanned = True
        block = lambda *pages: book_model.Block('text', lines=[[n, 0, 'start' if k == 0 else 'space', None] for k, n in enumerate(pages)])
        model.blocks = [block(1), block(2), block(2, 3)]
        path = os.path.join(self.folder, 'index.html')

        def repair(part):
            with open(part, encoding='utf-8') as f:
                text = f.read()
            with open(part, 'w', encoding='utf-8') as f:
                f.write(text.replace('body', 'BODY').replace('<BODY>', '<body>').replace('</BODY>', '</body>'))
        for job, counts in ((repair, [0, 1, 0]), (None, [0, 0, 0]), (lambda part: 1 / 0, [0, 0, 0])):
            with open(path, 'w', encoding='utf-8') as f:
                f.write('<html><body>' + model_writer.write_html(model) + '</body></html>')
            word_repair.repair_scans(path, mock.Mock(), job)
            with open(path, encoding='utf-8') as f:
                text = f.read()
            self.assertNotIn('ocr-scan', text)
            self.assertEqual([p.count('BODY') for p in text.split('</p>')[:3]], counts)

    def test_a_short_text_on_a_page_without_a_picture_is_in_the_book(self):
        model = book(page(1, 20), page(2, 0), page(3, 0, picture='photo.jpg'))
        self.assertEqual(self.read(model, Reader(book(page(2, 1), page(3, 1)))), [2])

    def test_a_title_page_is_in_the_book_when_it_has_no_picture(self):
        def title(conf):
            found = page(2, 4, text='Two Words')
            for i, line in enumerate(found.lines):
                line.box = (100, 100 + 350 * i, 400, 40)
                line.words = [book_model.Word(w, None, '', conf) for w in line.text.split()]
            return Reader(book(found))
        self.assertEqual(self.read(book(page(1, 20), page(2, 0)), title(90.0)), [2])
        self.assertEqual(self.read(book(page(1, 20), page(2, 0)), title(20.0)), [])
        self.assertEqual(self.read(book(page(1, 20), page(2, 0, picture='map.jpg')), title(90.0)), [])

    def test_the_user_hears_about_letters_that_are_not_in_the_book(self):
        from calibre_plugins.pdf_ocr import report
        model = book(page(1, 20), page(2, 0))
        with mock.patch.object(report, 'check') as check:
            scan_pages.read(model, None, 'book.pdf', None, mock.Mock(), 'en', None, lambda: Reader(book(page(2, 1))))
        self.assertIn('pages 2,', check.call_args[0][0])

    def test_a_file_error_keeps_the_text(self):
        model = book(page(1, 20), page(2, 0, picture='old.jpg'), page(3, 0, picture='old3.jpg'))
        with mock.patch.object(scan_pages.shutil, 'move', side_effect=PermissionError('in use')):
            self.assertEqual(self.read(model, Reader(book(page(2, 9, picture='new.jpg'), page(3, 9)))), [2, 3])
        self.assertEqual([len(p.lines) for p in model.pages], [20, 9, 9])
        self.assertEqual(model.pages[1].pictures, [])

    def test_an_unknown_language_in_another_script_keeps_the_pages(self):
        def engine():
            raise AssertionError('the default model cannot read this script')
        model = book(page(1, 20, text='слова на неизвестном языке'), page(2, 0))
        self.assertEqual(scan_pages.read(model, None, 'book.pdf', None, mock.Mock(), None, None, engine), [])

    def test_the_repairs_see_the_whole_book_and_give_the_scanned_text(self):
        from calibre_plugins.pdf_ocr.model.model_writer import SCAN_END, SCAN_START
        from calibre_plugins.pdf_ocr.repair import word_repair
        path = os.path.join(self.folder, 'index.html')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(f'<html><body><p>layer</p>{SCAN_START}<p>an <i>o cr</i></p>{SCAN_END}</body></html>')
        seen = []

        def repair(copy):
            with open(copy, encoding='utf-8') as f:
                seen.append(f.read())
        scans = word_repair.repair_scans(path, mock.Mock(), repair)
        self.assertIn('<p>layer</p>', seen[0])
        self.assertEqual(scans, {'an ', 'o cr'})
        known = lambda w: w.lower() in ('ocr', 'cr')
        html = '<html><body><p>the ocr</p><p>an <i>o cr</i></p></body></html>'
        self.assertEqual(word_repair.join_layer_splits(html, known, scans)[1], 0)

    def test_without_an_engine_the_pages_stay(self):
        model = book(page(1, 20), page(2, 0))
        self.assertEqual(self.read(model, None), [])
        self.assertEqual(len(model.pages[1].lines), 0)


class TablePages(unittest.TestCase):
    def test_a_page_with_only_a_table_has_text(self):
        def page(number, rows):
            return book_model.Page(number, 1000, 1500, 300, '', [], [book_model.Picture((100, 100, 800, 900), 't.html', 'table', '', rows, True)])
        book = book_model.Book('en', None, None, 0)
        book.pages = [page(n, rows) for n, rows in ((1, []), (2, [['1960', '1970000']] * 10), (3, []))]
        self.assertEqual(scan_pages.candidates(book), [3])


if __name__ == '__main__':
    unittest.main()
