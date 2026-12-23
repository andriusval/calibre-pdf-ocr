# Unit tests of the second read of small parts of the pages, with stand-ins for the PDF tools and Tesseract.

import os
import sys
import tempfile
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
        if area[1] >= area[3]:
            raise ValueError('outside the page')
        return mock.Mock()


class ReadParts(unittest.TestCase):
    def read(self, dpi, boxes, broken=(), size=(2480, 3508)):
        renders, areas, reads = [], [], []

        def render(tool, page, tmp, base, box=None, dpi=common.DPI):
            renders.append((box, dpi))
            return base + '.pgm'

        def tsv_list(tess, tessdata, lang, images, psm, tmp):
            reads.extend(images)
            return [None if n in broken else n for n, _ in enumerate(images, 1)]
        tools = {PDF_TOOLS.rsplit('.', n)[0]: types.ModuleType('calibre') for n in range(4)}
        tools[PDF_TOOLS].get_tools = lambda: ('pdfinfo', 'pdftoppm')
        page = book_model.Page(1, *size, dpi)
        with (mock.patch.dict(sys.modules, tools), mock.patch.object(common, 'render', render), mock.patch.object(page_ocr, 'tsv_list', tsv_list), mock.patch.object(second_read.os, 'remove') as remove,
              mock.patch.object(common, 'open_image', lambda path: PageImage(areas)), mock.patch.object(page_ocr, 'parse_words', lambda raw: raw),
              mock.patch.object(book, 'work_copy', lambda *args: 'tessdata')):
            out = second_read.read_parts([(page, box) for box in boxes], 'a.pdf', 'tesseract', None, 'eng', 7, 0.5)
        # Each part needs an image of its own, because one run reads all images of the page.
        self.assertEqual(len(set(reads)), len(reads))
        # The images of all pages of a long book would fill a small disk.
        self.assertLessEqual(set(reads), {os.path.basename(call.args[0]) for call in remove.call_args_list})
        return out, renders, areas

    def test_one_image_serves_all_parts_of_a_page(self):
        out, renders, areas = self.read(300, [(100, 200, 50, 40), (100, 300, 50, 40)])
        self.assertEqual((out, renders), ([1, 2], [(None, 300)]))
        self.assertEqual(areas, [(80, 180, 170, 260), (80, 280, 170, 360)])

    def test_parts_of_a_very_large_page_have_the_full_resolution(self):
        out, renders, areas = self.read(158, [(100, 200, 50, 40), (5, 300, 50, 40)])
        self.assertEqual((out, areas), ([1, 2], []))
        self.assertEqual(renders, [((80, 180, 90, 80), 300), ((0, 280, 90, 80), 300)])

    def test_a_very_large_page_is_not_rendered_at_the_full_resolution(self):
        _, renders, areas = self.read(300, [(100, 200, 50, 40)], size=(9930, 14040))
        self.assertEqual((renders, areas), ([((80, 180, 90, 80), 300)], []))

    def test_a_part_without_an_image_does_not_stop_the_others(self):
        self.assertEqual(self.read(300, [(100, 200, 50, 40), (100, 9000, 50, 40), (100, 300, 50, 40)])[0], [1, None, 2])

    def test_failed_part_does_not_stop_the_others(self):
        self.assertEqual(self.read(300, [(100, 200, 50, 40), (100, 300, 50, 40)], broken=(1,))[0], [None, 2])



def table(*pages):
    rows = ['level\tpage_num\ttext'] + [f'{level}\t{n}\t{text}' for n, words in enumerate(pages, 1) for level, text in [(1, '')] + [(5, w) for w in words]]
    return ('\n'.join(rows) + '\n').encode()


class TsvList(unittest.TestCase):
    def read(self, run, cached=()):
        self.calls, self.saved = [], {}

        def fake(tess, tessdata, lang, source, psm, tmp):
            self.calls.append(source)
            return run(source)
        with (tempfile.TemporaryDirectory() as tmp, mock.patch.object(page_ocr, '_run_tsv', fake),
              mock.patch.object(page_ocr, '_tsv_key', lambda tess, tessdata, lang, image, psm, tmp: image),
              mock.patch.object(page_ocr.ocr_cache, 'get', dict(cached).get), mock.patch.object(page_ocr.ocr_cache, 'put', self.saved.__setitem__)):
            out = page_ocr.tsv_list('tesseract', None, 'eng', ['a.pgm', 'b.pgm', 'c.pgm'], 7, tmp)
            self.assertEqual(os.listdir(tmp), [])
            return out

    def test_one_run_gives_the_same_output_as_a_run_for_each_image(self):
        out = self.read(lambda source: table(['one'], [], ['two', 'three']))
        self.assertEqual(out, [table(['one']), table([]), table(['two', 'three'])])
        self.assertEqual((self.calls, self.saved), (['a.pgm.txt'], dict(zip(('a.pgm', 'b.pgm', 'c.pgm'), out))))

    def test_only_the_images_that_are_not_in_the_cache_are_read(self):
        self.assertEqual(self.read(lambda source: table(['new']), {'a.pgm': b'A', 'c.pgm': b'C'}), [b'A', table(['new']), b'C'])
        self.assertEqual(self.calls, ['b.pgm'])

    def test_a_bad_image_does_not_stop_the_others(self):
        def run(source):
            if source in ('a.pgm.txt', 'b.pgm'):
                raise OSError('bad image')
            return table([source])
        self.assertEqual(self.read(run), [table(['a.pgm']), None, table(['c.pgm'])])

    def test_a_list_output_without_an_image_is_not_used(self):
        self.assertEqual(self.read(lambda source: table(['x'], ['y']) if source.endswith('.txt') else table([source])),
                         [table(['a.pgm']), table(['b.pgm']), table(['c.pgm'])])


if __name__ == '__main__':
    unittest.main()
