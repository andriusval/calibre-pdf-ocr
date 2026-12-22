# Unit tests of the second read of words with digits among letters, on words that the tests make.

import collections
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

from calibre_plugins.pdf_ocr.engines.tesseract import word_reread  # noqa: E402
from calibre_plugins.pdf_ocr.model import book_model  # noqa: E402


def vocabulary(text):
    words = text.split()
    forms = collections.defaultdict(collections.Counter)
    for w in words:
        forms[w.lower()][w] += 1
    return collections.Counter(w.lower() for w in words), forms


class Reread(unittest.TestCase):
    def test_only_digits_beside_small_letters_are_candidates(self):
        words = [book_model.Word(t, (0, 0, 10, 10)) for t in ('2y/7', 'niek6', 'LT-01102', '41B', '1-ame', 'CO2', '1944')]
        page = book_model.Page(1, 100, 100, 300, '', [book_model.Line((0, 0, 10, 10), '', words)], [])
        found = word_reread.candidates(book_model.Book('lt', pages=[page]))
        self.assertEqual([page.lines[0].words[k].text for _, _, k in found], ['2y/7', 'niek6'])

    def test_a_read_becomes_a_word_of_the_book(self):
        counts, forms = vocabulary('labai labai labai Labai myli myli')
        self.assertEqual(word_reread.choose('/Zz2bai', 'Labai:', 'buvo tikrai', counts, forms), 'labai')
        self.assertEqual(word_reread.choose('2y/7', '| myli |', 'mane', counts, forms), 'myli')
        self.assertEqual(word_reread.choose('Sa4s?“', 'Sakė“', 'kaip', counts, forms), None)
        self.assertEqual(word_reread.choose('/Zz2bai', 'Labai', 'pasakė.', counts, forms), 'Labai')

    def test_a_read_that_loses_digits_or_letters_is_refused(self):
        counts, forms = vocabulary('metų metų ir ir ba ba labai labai')
        self.assertEqual(word_reread.choose('1961metų', 'metų', 'jau', counts, forms), None)
        self.assertEqual(word_reread.choose('7i', 'ba', 'jau', counts, forms), None)
        self.assertEqual(word_reread.choose('1r', 'ir', 'jau', counts, forms), 'ir')
        self.assertEqual(word_reread.choose('PpygF7FSbai', 'labai', 'jau', counts, forms), None)


if __name__ == '__main__':
    unittest.main()
