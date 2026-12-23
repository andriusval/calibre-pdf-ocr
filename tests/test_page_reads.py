# Unit tests of the second reads of a page: the lost lines, the large first letters and the scale of the boxes.

import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.engines.tesseract import page_ocr
from calibre_plugins.pdf_ocr.page import font_style

JOB = page_ocr.Job('pdftoppm', 'tesseract', None, 'eng', 7, 'tmp', 300, True, None)


def rows(count, top=300, left=300, text='the river ran past the old mill'):
    return [(left, top + 60 * k, 1880 - left, 40, font_style.Text(text)) for k in range(count)]


class PageReads(unittest.TestCase):
    def read(self, call, *words):
        # Each word is (left, top, width, height, confidence, text) in the image of the box.
        asked = []

        def fake(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, box, psm):
            asked.append((page, dpi, base, psm))
            return '\n'.join(['header'] + ['5\t1\t1\t1\t1\t1\t' + '\t'.join(map(str, w)) for w in words]).encode()
        with mock.patch.object(page_ocr, '_crop_tsv', fake):
            return call(), asked

    def test_a_lost_line_comes_back_at_its_place_on_the_page(self):
        lines = rows(5) + rows(4, top=660)
        found, asked = self.read(lambda: page_ocr._lost_lines(JOB, lines, []), (10, 25, 800, 40, 95, 'and the boys watched'))
        self.assertEqual([(*line[:4], str(line[4])) for line in found], [(310, 605, 800, 40, 'and the boys watched')])
        self.assertEqual(found[0][4].boxes, [(310, 605, 800, 40)])
        self.assertEqual(asked, [(7, 300, 'p7b0', 6)])

    def test_marks_and_the_gap_of_a_picture_give_no_line(self):
        lines = rows(5) + rows(4, top=660)
        self.assertEqual(self.read(lambda: page_ocr._lost_lines(JOB, lines, []), (10, 25, 800, 40, 20, 'watched'))[0], [])
        self.assertEqual(self.read(lambda: page_ocr._lost_lines(JOB, lines, [(300, 590, 900, 60)]), (10, 25, 800, 40, 95, 'watched')), ([], []))

    def test_a_large_first_letter_goes_before_its_word(self):
        lines = rows(2, left=380, text='uran Duran sang') + rows(4, top=420)
        for line in lines:
            line[4].boxes = [(line[0], line[1], 100, 40)]
        out, asked = self.read(lambda: page_ocr._drop_caps(JOB, lines), (5, 5, 60, 90, 90, 'd'))
        self.assertEqual(str(out[0][4]), 'Duran Duran sang')
        self.assertEqual([a[2:] for a in asked], [('p7d0', 10)])

    def test_boxes_of_a_low_dpi_page_grow(self):
        lines, pictures, tables = page_ocr._to_full_dpi(2, [(1, 2, 3, 4, 'text')], [(1, 2, 3, 4, b'jpeg', 'caption', (5, 6, 7, 8))], [(1, 2, 3, 4, ['rows'], True)])
        self.assertEqual(lines, [(2, 4, 6, 8, 'text')])
        self.assertEqual(pictures, [(2, 4, 6, 8, b'jpeg', 'caption', (10, 12, 14, 16))])
        self.assertEqual(tables, [(2, 4, 6, 8, ['rows'], True)])


if __name__ == '__main__':
    unittest.main()
