# The unit tests of the pages without text in a PDF with a text layer, on small models that the tests make.

import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for name, path in (('calibre_plugins', []), ('calibre_plugins.pdf_ocr', [ROOT])):
    if name not in sys.modules:
        module = types.ModuleType(name)
        module.__path__ = path
        sys.modules[name] = module

from calibre_plugins.pdf_ocr.model import book_model  # noqa: E402
from calibre_plugins.pdf_ocr.searchable import scan_pages  # noqa: E402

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

    def read(self, model, engine):
        return scan_pages.read(model, None, 'book.pdf', None, mock.Mock(), 'en', self.folder, lambda: engine)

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
        self.assertEqual(self.read(book(page(1, 20), old), Reader(book(page(2, 9, picture='ocr-picture-2-1.jpg')))), [2])
        self.assertEqual(os.listdir(self.folder), ['ocr-picture-2-1.jpg'])
        with open(os.path.join(self.folder, 'ocr-picture-2-1.jpg')) as f:
            self.assertEqual(f.read(), 'ocr')

    def test_without_an_engine_the_pages_stay(self):
        model = book(page(1, 20), page(2, 0))
        self.assertEqual(self.read(model, None), [])
        self.assertEqual(len(model.pages[1].lines), 0)


if __name__ == '__main__':
    unittest.main()
