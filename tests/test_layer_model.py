# Unit tests of the text layer reader on small pdftohtml XML texts that the tests make, so no PDF is necessary.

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

from calibre_plugins.pdf_ocr.engines.tesseract import layer_model  # noqa: E402

FONTS = '<fontspec id="0" size="12" family="Times" color="#000000"/><fontspec id="1" size="12" family="Times-Italic" color="#000000"/>'


def xml(*texts, width=600, height=800):
    body = ''.join(f'<text top="{t}" left="{x}" width="{w}" height="{h}" font="{f}">{s}</text>' for x, t, w, h, s, f in texts)
    return f'<pdf2xml>{FONTS}<page number="1" position="absolute" top="0" left="0" height="{height}" width="{width}">{body}</page></pdf2xml>'


def words(raw):
    return [[w[0] for w in ln[4]] for ln in layer_model.parse(raw)[1][2]]


class Lines(unittest.TestCase):
    def test_space_of_its_own_separates_two_words(self):
        # A born-digital PDF can give the space between two words as a narrow element of its own.
        found = words(xml((50, 100, 160, 18, 'he lives in Iowa,', 0), (210, 99, 2, 18, '<b> </b>', 0), (212, 100, 80, 18, 'has three', 0)))
        self.assertEqual(found, [['he', 'lives', 'in', 'Iowa,', 'has', 'three']])

    def test_soft_hyphen_ends_a_split_word(self):
        found = words(xml((50, 100, 300, 18, 'the old auto\xadmo\xad', 0), (50, 122, 300, 18, 'bile went on', 0)))
        self.assertEqual(found, [['the', 'old', 'automo-'], ['bile', 'went', 'on']])

    def test_soft_hyphen_with_a_space_after_it_ends_a_split_word(self):
        found = words(xml((50, 100, 300, 18, 'the old auto\xadmo\xad ', 0), (50, 122, 300, 18, 'bile went on', 0)))
        self.assertEqual(found, [['the', 'old', 'automo-'], ['bile', 'went', 'on']])

    def test_formulas_stay_apart_and_spaced_numbers_join(self):
        # A table cell is an element of its own, so only the single characters of one element can join.
        found = words(xml((50, 100, 300, 18, 'x = y + z', 0), (50, 122, 300, 18, 'VILNIUS 2 0 0 4', 0)))
        self.assertEqual(found, [['x', '=', 'y', '+', 'z'], ['VILNIUS', '2004']])

    def test_letter_spaced_heading_becomes_words(self):
        found = words(xml((100, 100, 300, 18, 'P A S T A N G Ų   P R A S M Ė', 0)))
        self.assertEqual(found, [['PASTANGŲ', 'PRASMĖ']])

    def test_letter_spaced_word_in_a_line_becomes_one_word(self):
        found = words(xml((100, 100, 400, 18, 'Vyras j u o d a i s drabužiais bėgo, tarė j i s .', 0)))
        self.assertEqual(found, [['Vyras', 'juodais', 'drabužiais', 'bėgo,', 'tarė', 'jis.']])

    def test_letter_spaced_word_keeps_its_marks(self):
        found = words(xml((100, 100, 400, 18, '- N e , - tarė ji. "Hey J u d e . . . " choras', 0)))
        self.assertEqual(found, [['-', 'Ne,', '-', 'tarė', 'ji.', '"Hey', 'Jude..."', 'choras']])

    def test_small_word_lower_than_its_line_stays_in_it(self):
        # Tom Sawyer: an "I" of a smaller font has its own top, but it is inside the height of its line.
        found = words(xml((46, 164, 5, 7, '"', 0), (54, 169, 3, 5, 'I', 0), (63, 167, 48, 8, 'never did', 0), (116, 168, 15, 6, 'see', 0),
                          (50, 190, 120, 8, 'She went to the door', 0)))
        self.assertEqual(found, [['"', 'I', 'never', 'did', 'see'], ['She', 'went', 'to', 'the', 'door']])

    def test_normal_short_words_stay(self):
        found = words(xml((100, 100, 300, 18, 'he is in a big old house', 0)))
        self.assertEqual(found, [['he', 'is', 'in', 'a', 'big', 'old', 'house']])

    def test_words_with_own_tops_make_one_line(self):
        # An old OCR layer gives each word its own top and height.
        found = words(xml((40, 103, 23, 10, 'Why', 0), (68, 105, 14, 5, "it's", 0), (86, 104, 41, 8, 'you', 0),
                          (132, 101, 30, 11, 'Ben', 0), (40, 121, 25, 8, 'Say', 0), (70, 118, 20, 8, 'go', 0)))
        self.assertEqual(found, [['Why', "it's", 'you', 'Ben'], ['Say', 'go']])

    def test_words_of_one_ocr_line_join_over_dirt_gaps(self):
        # An OCR program gives the words of its line the same top and height, also with wide gaps between them.
        found = words(xml((50, 100, 60, 18, 'one', 0), (118, 100, 62, 18, 'two', 0), (290, 100, 60, 18, 'three', 0),
                          (50, 130, 60, 18, 'next', 0), (115, 130, 60, 18, 'line', 0)))
        self.assertEqual(found, [['one', 'two', 'three'], ['next', 'line']])

    def test_columns_stay_apart(self):
        # pdftohtml gives each line of a column as one element, so a gap between two elements is a gutter.
        texts = []
        for k in range(8):
            texts.append((50, 100 + 20 * k, 220, 16, 'left column words of a line here', 0))
            texts.append((292, 100 + 20 * k, 220, 16, 'right column words of a line here', 0))
        lines = layer_model.parse(xml(*texts))[1][2]
        self.assertEqual(len(lines), 16)
        self.assertTrue(all(ln[2] < 250 for ln in lines))

    def test_style_comes_from_tags_and_font_name(self):
        lines = layer_model.parse(xml((50, 100, 400, 18, 'plain <b>bold</b> words', 0), (50, 122, 400, 18, 'all italic', 1)))[1][2]
        self.assertEqual([(w[0], w[3]) for w in lines[0][4]], [('plain', ''), ('bold', 'b'), ('words', '')])
        self.assertEqual([w[3] for w in lines[1][4]], ['i', 'i'])

    def test_model_lines_get_the_scale(self):
        lines = layer_model.parse(xml((50, 100, 300, 18, 'two words', 0)))[1][2]
        out = layer_model.to_lines(lines, 2, 2)
        self.assertEqual(out[0].box, (100, 200, 600, 36))
        self.assertEqual(out[0].text, 'two words')
        self.assertEqual(out[0].words[0].box[0], 100)


if __name__ == '__main__':
    unittest.main()
