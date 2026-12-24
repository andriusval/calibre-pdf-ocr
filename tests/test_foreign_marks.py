# Unit tests of the marks of other languages in names, on small images that the tests draw.

import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr import conversion_cache, report
from calibre_plugins.pdf_ocr.engines.tesseract import binary, foreign_marks
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.repair import spelling

HEIGHT = 40
DOT = [(x, y) for x in range(5) for y in range(5)]
ACUTE = [(x + k, 7 - x) for x in range(8) for k in range(2)]
GRAVE = [(x + k, x) for x in range(8) for k in range(2)]
CARON = [(x + k, x if x < 6 else 11 - x) for x in range(12) for k in range(2)]
MACRON = [(x, y) for x in range(13) for y in range(4)]


def band(*marks, width=100, rows=30):
    # Draws the marks (points, left, top) in dark ink on light paper.
    image = [bytearray([240] * width) for _ in range(rows)]
    for points, left, top in marks:
        for x, y in points:
            image[top + y][left + x] = 10
    return [bytes(row) for row in image]


def kinds(*marks):
    return [kind for kind, _ in foreign_marks.marks_above(band(*marks), HEIGHT)]


class MarksAbove(unittest.TestCase):
    def test_the_shape_gives_the_kind(self):
        self.assertEqual(kinds((DOT, 30, 10), (DOT, 38, 10)), ['diaeresis'])
        self.assertEqual(kinds((ACUTE, 30, 10)), ['acute'])
        self.assertEqual(kinds((GRAVE, 30, 10)), ['grave'])
        self.assertEqual(kinds((DOT, 30, 10)), ['dot'])
        self.assertEqual(kinds((CARON, 30, 10)), ['wide'])
        self.assertEqual(kinds((MACRON, 30, 10)), ['wide'])

    def test_dots_of_two_letters_are_no_diaeresis(self):
        self.assertEqual(kinds((DOT, 30, 10), (DOT, 50, 10)), ['dot', 'dot'])
        self.assertEqual(kinds((DOT, 30, 10), (MACRON, 38, 10)), ['dot', 'wide'])

    def test_ink_at_the_edge_is_no_mark(self):
        self.assertEqual(kinds((ACUTE, 0, 10)), [])
        self.assertEqual(kinds((ACUTE, 30, 0)), [])
        self.assertEqual(kinds((ACUTE, 30, 22)), [])

    def test_an_empty_band_has_no_marks(self):
        self.assertEqual(kinds(), [])
        self.assertEqual(foreign_marks.marks_above([], HEIGHT), [])


class Merge(unittest.TestCase):
    def merge(self, old, *reads, marks=()):
        middles, _ = foreign_marks.places(old)
        return foreign_marks.merge(old, reads, [(kind, middles[k]) for kind, k in marks])

    def test_the_ink_decides_between_two_marks(self):
        reads = ('deu', 'Görski', 92), ('pol', 'Górski', 90)
        self.assertEqual(self.merge('Gorski', *reads, marks=[('acute', 1)]), 'Górski')
        self.assertEqual(self.merge('Gorski', *reads, marks=[('diaeresis', 1)]), 'Görski')
        self.assertEqual(self.merge('Gorski', *reads), 'Gorski')

    def test_two_models_can_give_one_word(self):
        reads = ('deu', 'Günterow', 60), ('pol', 'Gunterów', 60)
        self.assertEqual(self.merge('Gunterow', *reads, marks=[('diaeresis', 1), ('acute', 6)]), 'Günterów')

    def test_the_marks_of_the_book_language_stay(self):
        self.assertEqual(self.merge('Šimkūnas', ('deu', 'Simkünas', 95), ('pol', 'Śimkunas', 95), marks=[('wide', 0), ('wide', 4)]), 'Šimkūnas')
        # The caron stands beside the acute, so the acute is not the mark of the letter with the caron.
        self.assertEqual(self.merge('Kabačas', ('pol', 'Kabaćas', 90), marks=[('acute', 3), ('wide', 4)]), 'Kabačas')
        self.assertEqual(self.merge('Mošcicki', ('pol', 'Mościcki', 90), marks=[('acute', 2), ('dot', 4), ('dot', 7)]), 'Mościcki')

    def test_the_dots_of_two_letters_side_by_side_are_no_diaeresis(self):
        self.assertEqual(self.merge('Egėjo', ('fra', 'Egëjo', 90), marks=[('diaeresis', 2)]), 'Egėjo')
        self.assertEqual(self.merge('Bjornas', ('deu', 'Björnas', 90), marks=[('dot', 1), ('diaeresis', 2)]), 'Björnas')
        self.assertEqual(self.merge('Bjornas', ('deu', 'Björnas', 90), marks=[('diaeresis', 2)]), 'Bjornas')

    def test_a_dotted_letter_with_a_stress_mark_stays(self):
        middles, letter = foreign_marks.places('Arėnė')
        stressed = [('acute', middles[2]), ('dot', middles[2] + 0.1 * letter)]
        self.assertEqual(foreign_marks.merge('Arėnė', [('fra', 'Arénė', 90)], stressed), 'Arėnė')
        middles, letter = foreign_marks.places('Kainėjas')
        stressed = [('dot', middles[2]), ('acute', middles[4]), ('diaeresis', middles[4] + 0.45 * letter)]
        self.assertEqual(foreign_marks.merge('Kainėjas', [('fra', 'Kainéjas', 90)], stressed), 'Kainėjas')
        self.assertEqual(self.merge('Previtė', ('fra', 'Previté', 90), marks=[('dot', 4), ('acute', 6)]), 'Previté')
        self.assertEqual(self.merge('Astėrijas', ('fra', 'Astèrijas', 90), marks=[('grave', 3), ('dot', 5), ('dot', 6)]), 'Astèrijas')
        # The dots of another letter or of a sign after the word are not the dot of the letter.
        self.assertEqual(self.merge('Löwė', ('fra', 'Löwé', 90), marks=[('diaeresis', 1), ('acute', 3)]), 'Löwé')
        self.assertEqual(foreign_marks.merge('Renė', [('fra', 'René', 90)], [('acute', foreign_marks.places('Renė')[0][3]), ('dot', 1.1)]), 'René')

    def test_a_stroke_needs_a_sure_name(self):
        self.assertEqual(self.merge('Milosz', ('pol', 'Miłosz', 90)), 'Miłosz')
        self.assertEqual(self.merge('Milosz', ('pol', 'Miłosz', 50)), 'Milosz')
        self.assertEqual(self.merge('lumos', ('pol', 'łumos', 90)), 'lumos')
        # A read with another wrong mark is not sure.
        self.assertEqual(self.merge('Slavočin', ('pol', 'Słavoćin', 90), marks=[('wide', 5)]), 'Slavočin')

    def test_a_vowel_with_an_unknown_mark_can_change(self):
        self.assertEqual(self.merge('Gėring', ('deu', 'Göring', 90), marks=[('diaeresis', 1), ('dot', 3)]), 'Göring')
        self.assertEqual(self.merge('Gėring', ('deu', 'Göring', 90), marks=[('dot', 1), ('dot', 3)]), 'Gėring')
        # The read with the same letter is better.
        self.assertEqual(self.merge('mėtro', ('pol', 'mótro', 95), ('fra', 'métro', 60), marks=[('acute', 1)]), 'métro')
        self.assertEqual(self.merge('Kohūtas', ('pol', 'Kohńtas', 95), marks=[('acute', 3)]), 'Kohūtas')

    def test_a_correct_foreign_letter_stays(self):
        # The Polish model reads each vowel with an acute as "ó".
        self.assertEqual(self.merge('Cézanne', ('pol', 'Cózanne', 90), marks=[('acute', 1)]), 'Cézanne')
        self.assertEqual(self.merge('Gálvez', ('pol', 'Gólvez', 90), marks=[('acute', 1)]), 'Gálvez')
        self.assertEqual(self.merge('Erdős', ('pol', 'Erdós', 90), marks=[('acute', 3)]), 'Erdős')
        self.assertEqual(self.merge('Ibáñez', ('pol', 'Ibáńez', 90), marks=[('acute', 2)]), 'Ibáñez')
        # The acute of a letter beside the caron is not a second acute.
        self.assertEqual(self.merge('Kukučín', ('pol', 'Kukućín', 90), marks=[('acute', 5)]), 'Kukučín')

    def test_a_capital_stays_a_capital(self):
        self.assertEqual(self.merge('LOWE', ('deu', 'LöWE', 90), marks=[('diaeresis', 1)]), 'LÖWE')


class Candidates(unittest.TestCase):
    def test_a_turned_or_very_large_page_gives_no_words(self):
        line = book_model.Line((0, 0, 140, HEIGHT), 'Romeris', [book_model.Word('Romeris', (0, 0, 140, HEIGHT))])
        pages = [book_model.Page(1, 1000, 1500, 300, lines=[line]), book_model.Page(2, 1000, 1500, 100, lines=[line]), book_model.Page(3, 14000, 20000, 300, lines=[line])]
        found = foreign_marks.candidates(book_model.Book('lt', pages=pages), lambda word: False)
        self.assertEqual([page.number for page, _ in found['Romeris']], [1])


class Choose(unittest.TestCase):
    def test_half_of_the_places_are_enough(self):
        self.assertEqual(foreign_marks.choose('Romer', ['Römer', 'Romer']), 'Römer')
        self.assertIsNone(foreign_marks.choose('Romer', ['Römer', 'Romer', 'Romer']))
        self.assertIsNone(foreign_marks.choose('Romer', ['Romer']))


class Family(unittest.TestCase):
    def test_another_form_of_a_name_gives_its_marks(self):
        best = {'Romeris': 'Römeris'}
        self.assertEqual(list(foreign_marks.family('Romerį', best)), ['Römerį'])
        self.assertEqual(list(foreign_marks.family('Romėnai', best)), [])
        self.assertEqual(list(foreign_marks.family('Romeriškiausias', best)), [])


class Read(unittest.TestCase):
    def read(self, marks, words, lang='lt', fail=()):
        texts = ['Romeris', 'atvyko', 'ir', 'Romeris,', 'kalbėjo']
        line = book_model.Line((0, 0, 900, HEIGHT), ' '.join(texts), [book_model.Word(t, (150 * k, 0, 140, HEIGHT)) for k, t in enumerate(texts)])
        model = book_model.Book(lang, pages=[book_model.Page(1, 1000, 1500, 300, lines=[line])])
        langs, log = [], mock.Mock()

        def tessdata_dir(plugin, tess, code, *args):
            if code in fail:
                raise LookupError('no model')
            return 'folder'

        def read_words(numbers, tess, tessdata, code, tmp):
            langs.append(code)
            return {n: words[code] for n in numbers if code in words}

        def look(found, own, tmp, errors):
            chosen = {}
            errors += [OSError('no image')] if marks is None else []
            for n, (core, *_) in enumerate(found):
                for code in foreign_marks.readers(core, marks or (), own) if marks is not None else ():
                    chosen.setdefault(code, []).append(n)
            return [marks] * len(found), chosen
        fixer = mock.Mock(recognized=lambda word: word != 'Romeris')
        with (mock.patch.object(foreign_marks, '_look', look), mock.patch.object(foreign_marks, '_read_words', read_words), mock.patch.object(binary, 'tessdata_dir', tessdata_dir),
              mock.patch.object(spelling, 'spell_fixer', lambda *args: fixer), mock.patch.object(conversion_cache, 'place_pdf'), mock.patch.object(report, 'note')):
            count = foreign_marks.read(model, 'plugin.zip', 'tesseract', 'a.pdf', lang, log)
        return count, line.text, langs, log

    def test_each_place_of_a_name_gets_its_mark(self):
        place = foreign_marks.places('Romeris')[0][1]
        count, text, langs, _ = self.read([('diaeresis', place)], {'deu': ('Römeris', 90)})
        self.assertEqual((count, text), (2, 'Römeris atvyko ir Römeris, kalbėjo'))
        # No model of Polish, because the ink shows no mark of it.
        self.assertEqual(langs, ['deu', 'fra'])

    def test_the_model_of_the_book_language_reads_nothing_again(self):
        self.assertEqual(self.read([('diaeresis', 0.2)], {}, lang='de')[2], ['fra'])

    def test_a_failed_page_or_model_keeps_the_words(self):
        count, text, _, log = self.read(None, {})
        self.assertEqual((count, text), (0, 'Romeris atvyko ir Romeris, kalbėjo'))
        self.assertIn('no image', log.warn.call_args[0][0])
        place = foreign_marks.places('Romeris')[0][1]
        count, _, _, log = self.read([('diaeresis', place)], {'deu': ('Römeris', 90)}, fail=('fra',))
        self.assertEqual(count, 2)
        log.warn.assert_called_once()


if __name__ == '__main__':
    unittest.main()
