# Unit tests of the second read of a page where Tesseract finds no text, on TSV texts that the tests make.

import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# calibre loads the plugin as calibre_plugins.pdf_ocr, so the tests give the same package name to the repository folder.
if 'calibre_plugins.pdf_ocr' not in sys.modules:
    sys.modules['calibre_plugins'] = types.ModuleType('calibre_plugins')
    sys.modules['calibre_plugins'].__path__ = []
    sys.modules['calibre_plugins.pdf_ocr'] = types.ModuleType('calibre_plugins.pdf_ocr')
    sys.modules['calibre_plugins.pdf_ocr'].__path__ = [ROOT]

from calibre_plugins.pdf_ocr.engines.tesseract import page_ocr  # noqa: E402


def tsv(*words):
    rows = ['level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext', '1\t1\t0\t0\t0\t0\t0\t0\t1000\t1500\t-1\t']
    rows += [f'5\t1\t{n}\t1\t1\t1\t300\t{100 * n}\t400\t60\t{conf}\t{text}' for n, (text, conf) in enumerate(words, 1)]
    return '\n'.join(rows).encode()


class EmptyPage(unittest.TestCase):
    def read(self, first, second):
        modes = []

        def fake(tess, tessdata, lang, image, psm, tmp):
            modes.append(psm)
            out = {3: first, 11: second}[psm]
            if isinstance(out, Exception):
                raise out
            return out
        with mock.patch.object(page_ocr, 'tsv', fake), mock.patch.object(page_ocr, 'STYLE_ERRORS', []):
            page = page_ocr._tesseract_tsv('tesseract', None, 'eng', 'missing.pgm', ROOT)
        return [str(line[4]) for line in page.lines], [w[5] for w in page.words], modes

    def test_large_type_alone_on_a_page_is_read_again(self):
        self.assertEqual(self.read(tsv(), tsv(('SECOND', 90), ('PART', 96))), (['SECOND', 'PART'], ['SECOND', 'PART'], [3, 11]))

    def test_marks_of_a_texture_stay_out(self):
        marks = [('ai', 95), ('SEO', 8), ('42', 90), ('Kol', 65)] * 5
        self.assertEqual(self.read(tsv(), tsv(*marks)), ([], [], [3, 11]))
        self.assertEqual(self.read(tsv(), tsv(*marks, ('PART', 96)))[:2], ([], []))
        self.assertEqual(self.read(tsv(), tsv(('ai', 20), ('PART', 96)))[:2], (['PART'], ['PART']))

    def test_page_with_text_is_read_once(self):
        self.assertEqual(self.read(tsv(('text', 40)), None), (['text'], ['text'], [3]))

    def test_failed_second_read_keeps_the_empty_page(self):
        self.assertEqual(self.read(tsv(), OSError('no'))[:2], ([], []))


if __name__ == '__main__':
    unittest.main()
