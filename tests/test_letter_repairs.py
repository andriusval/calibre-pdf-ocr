# The unit tests of the letters that OCR misreads and the dictionary shows.

import unittest

import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.repair import word_repair

KNOWN = {'jis', 'ėjo', 'į', 'namus', 'mišką', 'grįžti', 'įvairus', 'reikia', 'eiti', 'vaikai', 'kalbate', 'jau', 'vėl', 'tada', 'ir', 'kol'}


def known(word):
    return word.lower() in KNOWN


def body(text):
    return f'<html><body><p>{text}</p></body></html>'


class LoneLetters(unittest.TestCase):
    def fix(self, text, others=20):
        html = body(text) + '<p>' + 'ėjo į namus ' * others + '</p>'
        return word_repair.fix_lone_letters(html, known, lambda c: ['į'] if c in 'j|' else [])[0].split('</p>')[0].split('<p>')[1]

    def test_a_letter_after_a_comma_and_a_bar_are_repaired(self):
        self.assertEqual(self.fix('jis ėjo, j namus'), 'jis ėjo, į namus')
        self.assertEqual(self.fix('jis ėjo | mišką'), 'jis ėjo į mišką')

    def test_a_bar_beside_a_name_and_a_foreign_word_stay(self):
        for text in ('Jis | Ėjo namus', 'jis Brill | mišką', 'jis ėjo, j ėst'):
            self.assertEqual(self.fix(text), text)

    def test_a_frequent_variable_stays(self):
        self.assertEqual(self.fix('jis ėjo j namus ' * 15), 'jis ėjo j namus ' * 15)


class LetterJWithoutAVowel(unittest.TestCase):
    def test_an_unknown_word_gets_its_letter(self):
        for old, new in (('grjžti', 'grįžti'), ('Jvairus', 'Įvairus')):
            self.assertEqual(word_repair.fix_hard_j(body(old), known), (body(new), 1))

    def test_a_known_word_and_an_unknown_name_stay(self):
        for text in ('jau', 'Kodj', 'Fjordas'):
            self.assertEqual(word_repair.fix_hard_j(body(text), known), (body(text), 0))


class ExclamationMarks(unittest.TestCase):
    def fix(self, text, recognized=known):
        return word_repair.fix_exclamations(body(text), recognized)[0][len('<html><body><p>'):-len('</p></body></html>')]

    def test_the_letter_at_a_sentence_end_is_the_mark(self):
        for old, new in (('jau reikia eitil Ir jis', 'jau reikia eiti! Ir jis'), ('jis ėjo, vaikail', 'jis ėjo, vaikai!'), ('jau kalbatel — ėjo', 'jau kalbate! — ėjo')):
            self.assertEqual(self.fix(old), new)

    def test_a_name_a_foreign_word_and_the_middle_of_a_sentence_stay(self):
        for text in ('jau reikia Vaikail Ir', 'ist eitil Ir', 'jau eitil į mišką'):
            self.assertEqual(self.fix(text), text)

    def test_a_language_with_many_words_in_l_stays(self):
        self.assertEqual(self.fix('jis vėl ėjo kol reikia eitil Ir'), 'jis vėl ėjo kol reikia eitil Ir')


if __name__ == '__main__':
    unittest.main()
