# Unit tests of the second read of small parts of the pages, with stand-ins for the PDF tools and Tesseract.

import sys
import types
import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.engines.tesseract import book, page_ocr, second_read
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.page import common

PDF_TOOLS = 'calibre.ebooks.metadata.pdf'


class PageImage:
    width, height = 2480, 3508

    def __init__(self, areas):
        self.areas = areas

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def crop(self, area):
        self.areas.append(area)
        return mock.Mock()


class ReadParts(unittest.TestCase):
    def read(self, dpi, boxes, broken=()):
        renders, areas, reads = [], [], []

        def render(tool, page, tmp, base, box=None, dpi=common.DPI):
            renders.append((box, dpi))
            return base + '.pgm'

        def tsv(*args):
            reads.append(args)
            if len(reads) in broken:
                raise OSError('no')
            return len(reads)
        tools = {PDF_TOOLS.rsplit('.', n)[0]: types.ModuleType('calibre') for n in range(4)}
        tools[PDF_TOOLS].get_tools = lambda: ('pdfinfo', 'pdftoppm')
        page = book_model.Page(1, 2480, 3508, dpi)
        with (mock.patch.dict(sys.modules, tools), mock.patch.object(common, 'render', render), mock.patch.object(page_ocr, 'tsv', tsv),
              mock.patch.object(common, 'open_image', lambda path: PageImage(areas)), mock.patch.object(page_ocr, 'parse_words', lambda raw: raw),
              mock.patch.object(book, 'work_copy', lambda *args: 'tessdata')):
            out = second_read.read_parts([(page, box) for box in boxes], 'a.pdf', 'tesseract', None, 'eng', 7, 0.5)
        return out, renders, areas

    def test_one_image_serves_all_parts_of_a_page(self):
        out, renders, areas = self.read(300, [(100, 200, 50, 40), (100, 300, 50, 40)])
        self.assertEqual((out, renders), ([1, 2], [(None, 300)]))
        self.assertEqual(areas, [(80, 180, 170, 260), (80, 280, 170, 360)])

    def test_parts_of_a_very_large_page_have_the_full_resolution(self):
        out, renders, areas = self.read(158, [(100, 200, 50, 40), (5, 300, 50, 40)])
        self.assertEqual((out, areas), ([1, 2], []))
        self.assertEqual(renders, [((80, 180, 90, 80), 300), ((0, 280, 90, 80), 300)])

    def test_failed_part_does_not_stop_the_others(self):
        self.assertEqual(self.read(300, [(100, 200, 50, 40), (100, 300, 50, 40)], broken=(1,))[0], [None, 2])


if __name__ == '__main__':
    unittest.main()
