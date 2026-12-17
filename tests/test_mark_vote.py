# Unit tests of the mark vote between an OCR text layer and Tesseract, on word lists that the tests make.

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

from calibre_plugins.pdf_ocr.engines.tesseract import book_model  # noqa: E402
from calibre_plugins.pdf_ocr.searchable import mark_vote  # noqa: E402


class Vote(unittest.TestCase):
    def test_added_mark_needs_the_same_letters(self):
        self.assertTrue(mark_vote.added_mark('Trise', 'Trisė'))
        self.assertTrue(mark_vote.added_mark('Romeris', 'Römeris'))
        self.assertFalse(mark_vote.added_mark('Trisė', 'Trise'))
        self.assertFalse(mark_vote.added_mark('lada', 'tada'))
        self.assertFalse(mark_vote.added_mark('12', '12'))

    def test_a_joined_date_gets_the_spaces_of_tesseract(self):
        layer = 'rašė 19421101 ir 19401943 bet 2021 metais 123456'.split()
        ocr = 'rašė 1942 11 01 ir 1940-1943 bet 2021 metais 123 457'.split()
        self.assertEqual(mark_vote.digit_splits(layer, ocr), [(1, '1942 11 01'), (3, '1940-1943')])

    def test_stem_letter_is_only_an_l_for_an_i(self):
        self.assertTrue(mark_vote.stem_letter('vai', 'val'))
        self.assertTrue(mark_vote.stem_letter('Kari', 'Karl'))
        self.assertFalse(mark_vote.stem_letter('val', 'vai'))
        self.assertFalse(mark_vote.stem_letter('vai', 'vat'))
        self.assertFalse(mark_vote.stem_letter('vai', 'vail'))

    def test_a_word_changes_only_when_most_of_its_places_get_the_mark(self):
        layer = 'Trise sakė ji eina . Trise ir ji . Trise ji'.split()
        ocr = 'Trisė sakė jį eina . Trisė ir ji . Trise ji'.split()
        seen, found = mark_vote.pairs(layer, ocr)
        best = mark_vote.choose(seen, found)
        # "ji" got a mark at one of three places, so it stays; "Trise" got it at two of three.
        self.assertEqual(best, {'trise': 'trisė'})

    def test_apply_keeps_the_capitals_and_the_punctuation(self):
        words = [book_model.Word('„TRISE,', None), book_model.Word('trise.', None)]
        page = book_model.Page(1, 100, 100, 300, lines=[book_model.Line((0, 0, 10, 10), '„TRISE, trise.', words)])
        self.assertEqual(mark_vote.apply([page], {'trise': 'trisė'}), 2)
        self.assertEqual(page.lines[0].text, '„TRISĖ, trisė.')


if __name__ == '__main__':
    unittest.main()
