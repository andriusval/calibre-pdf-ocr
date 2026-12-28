# The unit tests of the letters that OCR misreads and the dictionary shows.

import unittest

import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.repair import word_repair

KNOWN = {'jis', 'ėjo', 'į', 'namus', 'mišką', 'grįžti', 'įvairus', 'reikia', 'eiti', 'vaikai', 'kalbate', 'jau', 'vėl', 'tada', 'ir', 'kol', 'a', 'to', 'gir', 'žvilgte', 'žvilgtelėti', 'taškai', 'senį', 'dalį', 'vardas', 'miestas'}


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
        self.assertEqual(self.fix('jis ėjo | mišką.'), 'jis ėjo į mišką.')

    def test_a_bar_beside_a_name_and_a_foreign_word_stay(self):
        for text in ('Jis | Ėjo namus.', 'jis Brill | mišką.', 'jis ėjo, j ėst'):
            self.assertEqual(self.fix(text), text)

    def test_a_foreign_word_before_the_comma_and_an_ampersand_stay(self):
        for text in ('jis vzdal, j namus', 'jis &amp; j namus'):
            self.assertEqual(self.fix(text), text)
        self.assertEqual(self.fix('&quot;ėjo&quot; j namus'), '&quot;ėjo&quot; į namus')

    def test_the_bars_of_a_table_row_and_of_a_title_stay(self):
        for text in ('vardas | miestas | namus', 'vardas | miestas'):
            self.assertEqual(self.fix(text), text)
        self.assertEqual(self.fix('jis ėjo | namus, vaikai ėjo | mišką'), 'jis ėjo į namus, vaikai ėjo į mišką')

    def test_a_letter_of_a_formula_stays(self):
        self.assertEqual(self.fix('taškai i ir j reikia'), 'taškai i ir j reikia')
        text = 'jis ėjo j namus ' * 6 + 'j = 1'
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


    def test_a_foreign_sentence_and_a_name_with_other_forms_stay(self):
        for text in ('na dolgi dalj medal', 'ėjo į Senj ir vėl Senjo'):
            self.assertEqual(word_repair.fix_hard_j(body(text), known), (body(text), 0))
        self.assertEqual(word_repair.fix_hard_j(body('jis reikia Senj'), known)[1], 1)


class ExclamationMarks(unittest.TestCase):
    def fix(self, text, recognized=known):
        return word_repair.fix_exclamations(body(text), recognized)[0][len('<html><body><p>'):-len('</p></body></html>')]

    def test_the_letter_at_a_sentence_end_is_the_mark(self):
        for old, new in (('jau reikia eitil Ir jis', 'jau reikia eiti! Ir jis'), ('jis ėjo, vaikail', 'jis ėjo, vaikai!'), ('jau kalbatel — ėjo', 'jau kalbate! — ėjo')):
            self.assertEqual(self.fix(old), new)

    def test_a_name_a_foreign_word_and_the_middle_of_a_sentence_stay(self):
        for text in ('jau reikia Vaikail Ir', 'ist eitil Ir', 'jau eitil į mišką'):
            self.assertEqual(self.fix(text), text)

    def test_a_foreign_quote_and_a_word_for_a_sudden_act_stay(self):
        for text in ('jis a girl Ir', 'jis wants to girl', 'jis jau žvilgtel — ir'):
            self.assertEqual(self.fix(text), text)

    def test_a_tag_inside_a_sentence_is_no_end(self):
        self.assertEqual(self.fix('<i>jau reikia eitil</i> į namus'), '<i>jau reikia eitil</i> į namus')
        self.assertEqual(self.fix('<i>jau reikia eitil</i> Ir jis'), '<i>jau reikia eiti!</i> Ir jis')
        self.assertEqual(self.fix('jau reikia eitil</p><p>ir jis'), 'jau reikia eiti!</p><p>ir jis')

    def test_a_language_with_many_words_in_l_stays(self):
        self.assertEqual(self.fix('jis vėl ėjo kol reikia eitil Ir'), 'jis vėl ėjo kol reikia eitil Ir')


class SpecksBetweenWords(unittest.TestCase):
    def fix(self, text, find=word_repair.drop_specks):
        return find(body(text), known)[0][len('<html><body><p>'):-len('</p></body></html>')]

    def test_a_mark_between_two_words_goes(self):
        end = ' eiti' * 10
        for mark in '■•^*.':
            self.assertEqual(self.fix(f'jau reikia {mark} eiti{end}'), 'jau reikia eiti' + end, mark)
        for old, new in (('jau* reikia', 'jau reikia'), ('jau^ reikia', 'jau reikia'), ('jau, • reikia', 'jau, reikia')):
            self.assertEqual(self.fix(old + end), new + end)

    def test_marks_with_a_meaning_stay(self):
        # A list in a row, a formula, a sentence end, an abbreviation, an apostrophe, a name and an unknown word.
        end = ' eiti' * 10
        for text in ('jau • reikia • eiti', 'jau ■ reikia ■ eiti', 'jau * reikia', 'x = jau * reikia' + end, 'a ^ b' + end, 'jau reikia. eiti' + end, 'jau . reikia' + end,
                     'jau &#x27; reikia' + end, 'jau • Reikia' + end, 'jau • xqzt' + end, '• jau reikia' + end):
            self.assertEqual(self.fix(text), text)
        # A book with notes under a star keeps its stars.
        for note in ('</p><p>* eiti', '</p><p><i>*</i> eiti', '</p><p>jau (* eiti)', '</p><table><tr><td>* eiti</td></tr></table><p>', '</p><p>jau: * eiti'):
            self.assertEqual(self.fix(f'jau* reikia{end}{note}'), f'jau* reikia{end}{note}')

    def test_a_speck_that_touches_a_word_or_a_dash_goes(self):
        end = ' eiti' * 10
        for old, new in (('jau •reikia' + end, 'jau reikia' + end), ('—• Ir jis', '— Ir jis'), ('•— Ir jis', '— Ir jis')):
            self.assertEqual(self.fix(old), new)
        # A name, a bullet, a list in a row, check boxes and Morse code.
        for text in ('jau •Reikia' + end, '•reikia' + end, 'jau •reikia •eiti •ir', 'jau □reikia □eiti', '—• •— •—', '•— —•'):
            self.assertEqual(self.fix(text), text)

    def test_the_other_mark_of_the_pair_repairs_a_quote(self):
        def fix(text, more='„jis“ ' * 5):
            return self.fix(more + text, lambda html, _: word_repair.repair_quotes(html))[len(more):]
        for old, new in ((',.Mano namus“ ėjo', '„Mano namus“ ėjo'), ('ėjo ,namus“', 'ėjo „namus“'), ('.Ne“', '„Ne“'), ('„Namus* ėjo', '„Namus“ ėjo'), ('„jis ėjo**.', '„jis ėjo“.')):
            self.assertEqual(fix(old), new)
        for text in ('ėjo, namus“', '.Ne', '„Namus“ ėjo* ir', '„Namus ėjo', '... .namus“', '„Jis ėjo .NET namus“', '„Jis ėjo ,jau‘ namus“', '„Jis <i>ėjo ,jau</i> namus“', 'jis .NET “jau” ėjo',
                     '„Namus* ėjo“', '„Namus*“ ėjo', '„Namus*, <i>ėjo</i>“', '„Jau namus*.txt“',
                     '„Jis „ėjo“ ir .NET namus“', '“Jis ėjo .NET namus”', '”Jis ėjo ,jau namus”', '“Jis ėjo</p><p>“Jau .NET namus”', '“<i>Jis</i> ėjo .NET namus”', '“1984 ir .NET namus”', '„Namus* ėjo' + ' ir' * 200 + '“', '„Namus* ėjo</p><p>jau“'):
            self.assertEqual(fix(text), text)
        # A paragraph with an open quote starts again after a lost end mark.
        self.assertEqual(fix('„Jis ėjo</p><p>„Jau“ ir ,.namus“'), '„Jis ėjo</p><p>„Jau“ ir „namus“')
        # A star note and a book with other quote marks show no error.
        self.assertEqual(fix('„Namus* ėjo</p><p>* eiti'), '„Namus* ėjo</p><p>* eiti')
        self.assertEqual(fix(',Mano namus“', ''), ',Mano namus“')

    def test_an_open_brace_is_the_letter_with_a_tail(self):
        def fix(text):
            return self.fix(text, lambda html, recognized: word_repair.fix_braces(html, recognized, 'į'))
        for old, new in (('jau {vairus', 'jau įvairus'), ('{vairus', 'Įvairus'), ('jau. {vairus', 'jau. Įvairus'), ('ėjo { namus', 'ėjo į namus'), ('ĖJO { NAMUS', 'ĖJO Į NAMUS'), ('{Įvairus', 'Įvairus')):
            self.assertEqual(fix(old), new)
        for text in ('jau {xqzt', 'ėjo { namus} jau', 'ėjo {Namus', 'ėjo {namus', '{eiti namus', '{ namus'):
            self.assertEqual(fix(text), text)

    def test_a_short_word_inside_a_sentence_has_a_small_letter(self):
        def fix(text, more=' ir' * 60):
            return self.fix(text + more, word_repair.lower_inner_i)[:len(text)]
        self.assertEqual(fix('jau reikia Ir eiti'), 'jau reikia ir eiti')
        # Speech can start after a comma without a quote mark.
        for text in ('jau reikia. Ir eiti', 'JAU REIKIA IR EITI', 'jau Ir Eiti', 'jis reikia, Ir eiti'):
            self.assertEqual(fix(text), text)
        # A pronoun of politeness often has its capital, also before a noun with a capital.
        self.assertEqual(fix('jau reikia Ir eiti', ' ir' * 60 + ' jau Ir Namus' * 5), 'jau reikia Ir eiti')


class LostAndExtraSpaces(unittest.TestCase):
    def test_a_sentence_gets_its_space(self):
        def fix(text):
            return word_repair._space_commas(body(text), known)[0][len('<html><body><p>'):-len('</p></body></html>')]
        for old, new in (('jau reikia.Vaikai ėjo', 'jau reikia. Vaikai ėjo'), ('ėjo namus?Jau', 'ėjo namus? Jau'), ('ėjo namus...Jau', 'ėjo namus... Jau')):
            self.assertEqual(fix(old), new)
        # A file name, a call in code, an address, an abbreviation and an unknown word.
        for text in ('namus.vaikai', 'namus.Vaikai(ėjo)', 'www.namus.Vaikai', 'namus.Vaikai.jau', 'to.Vaikai', 'namus.Xqzt', 'Namus.Vaikai', 'ėjo namus.Vaikai ir namus.Vaikai', 'namus.Vaikai = jau', 'http://jau namus.Vaikai', 'namus.Vaikai ir jis.eiti()'):
            self.assertEqual(fix(text), text)

    def test_a_lone_h_between_a_title_and_a_journal_is_two_slashes(self):
        def fix(text, more='</p><p>jau / ir / kol / jau' + ' jau. H Upės' * 3 + ' dieną II Upės. – 1929, metai II Upės. – 1929, namus II Upės. – 1929'):
            return word_repair.restore_slashes(body(text + more))[0][len('<html><body><p>'):][:len(text)]
        for old, new in (('į mišką. H Vaikai', 'į mišką. // Vaika'), ('<i>mišką</i> H <i>Vaikai</i>', '<i>mišką</i> // <i>Vaikai</i'), ('mišką“ H „Namai“', 'mišką“ // „Namai'), ('mišką H Vaikai. – 1929', 'mišką // Vaikai. – 192')):
            self.assertEqual(fix(old), new)
        # An initial, a vitamin, a number of an index and a letter in a row.
        for text in ('Kai H. Vaikai', 'Kai H B Vaikai', 'jau H vitaminas', '74 H Hadas', 'A. H Hadas', 'G H Hadas', 'jau. H VAIKAI', 'in H Dur', 'Anna H Miller', 'vitamin H Biotin', 'jau. H šuo', 'Š H Namai', 'слово H слово', 'jis, H Vaikai', 'Jis H Vaikai (1890)', 'jis H Vaikai 1749', 'vitamin H Biotin was found in 1927'):
            self.assertEqual(fix(text), text)
        for old, new in (('mišką II Vaikai. – 1929', 'mišką // Vaikai. – 1929'), ('mišką ll Vaikai.</i> <i>1929', 'mišką // Vaikai.</i> <i>1929'), ('mišką, H Kitas ėjo / jau', 'mišką, // Kitas ėjo / ja'), ('jau, II Ir ėjo / jau / ir', 'jau, // Ir ėjo / jau / ir'), ('jau / ėjo, H Kitas', 'jau / ėjo, // Kita'),
                         ('jau // Kitas ir jis II Kitas', 'jau // Kitas ir jis // Kitas'), ('jau H Printed ir jis H Printed, mišką H Printed', 'jau // Printed ir jis // Printed, mišką // Prin')):
            self.assertEqual(fix(old), new)
        # A number, a slash in another paragraph and a word that repeats after one word only.
        for text in ('karo II Dalis', 'jau. II Dalis', 'Paulius II Vaikai. – 1929', 'jis II Kitas / jau', 'jis, II Kitas</p><p>jau / jau', 'vitaminas H Biotin, vitamino H Biotin, vitaminui H Biotin', 'jau, H Printed, jis, H Printed, mišką, H Printed',
                     'tomas I ir tomo II Vilnius. – 1965', 't. II Vilnius. – 1965', 'opera Il Trovatore. – 1853', 'mišką, II Vaikai 5 / 6', '<img alt="a / b / c"/>jau, II Vaikai', 'jau / ir / kol<br/>jau, II Vaikai', 'jis II Printed, jau II Printed, mišką II Printed'):
            self.assertEqual(fix(text), text)
        # The "II" of one volume stays, and so does a book without slashes or with few such places.
        self.assertEqual(fix('tomas II Vilnius. – 1965', '</p><p>jau / ir / kol / jau' + ' jau. H Upės' * 3 + ' tomo II Upės. – 1929'), 'tomas II Vilnius. – 1965')
        self.assertEqual(fix('mišką. H Vaikai', ' jau. H Vaikai' * 5), 'mišką. H Vaikai')
        self.assertEqual(fix('mišką. H Vaikai', ' / jau / ir / kol'), 'mišką. H Vaikai')

    def test_a_capital_gets_its_lost_mark(self):
        words = {'šis', 'aš', 'iš', 'miškas', 'čia', 'šilas', 'jau', 'ėjo', 'namus'}

        def fix(text, more=' šis aš iš miškas čia' * 6):
            return word_repair.fix_marked_capitals(body(text + more), lambda w: w.lower() in words, 'aąbcčeęėiįsšuųūzž')[0][len('<html><body><p>'):][:len(text)]
        for old, new in (('jau. Sis ėjo', 'jau. Šis ėjo'), ('Cia jau', 'Čia jau'), ('JAU MISKAS ĖJO', 'JAU MIŠKAS ĖJO'), ('JAU AS ĖJO', 'JAU AŠ ĖJO')):
            self.assertEqual(fix(old), new)
        # A name, a word that is rare in small letters, foreign text, a model in capitals, an initial and an inner letter.
        for text in ('jau. Silas ėjo', 'jau. Sis Xqzt', 'Xqzt. Sis jau', 'jau IS ėjo', 'jau S. ėjo', 'jau Is ėjo', 'jau sis ėjo'):
            self.assertEqual(fix(text), text)
        # A part of a name, a code, a word that a tag cuts, a name inside a sentence and Latin.
        for text in ('JAU AS-ĖJO', 'jau. Sis-126 ėjo', 'jau. Sis28 ėjo', 'jau. Sis<i>jau</i>', 'jau Sis ėjo', 'jau, Sis ėjo', '<i>jau</i> Sis ėjo', 'Is jau xqzt'):
            self.assertEqual(fix(text), text)
        self.assertEqual(fix('jau. Sis ėjo', ' jau. Sis ėjo šis šis šis šis'), 'jau. Sis ėjo')
        # The same short form beside small letters is a name.
        self.assertEqual(fix('JAU CIA ĖJO'), 'JAU ČIA ĖJO')
        self.assertEqual(fix('JAU CIA ĖJO', ' jau CIA ėjo' + ' čia' * 9), 'JAU CIA ĖJO')

    def test_the_letter_of_the_printed_sheets(self):
        def fix(text):
            return word_repair.restore_sheets(body(text))[0][len('<html><body><p>'):-len('</p></body></html>')]
        for old, new in (('13,39 sąl. sp. 1. 15,95', '13,39 sąl. sp. l. 15,95'), ('5,1 apsk. leid. L, jau', '5,1 apsk. leid. l, jau'), ('sal. sp. I. 8', 'sal. sp. l. 8')):
            self.assertEqual(fix(old), new)
        for text in ('2 leid. 1. Vaikai', 'jau sp. 1. 8', 'sąl. sp. 12. 8', 'sąl. sp. l. 8', 'sąl. sp. 1,5 l.'):
            self.assertEqual(fix(text), text)

    def test_the_digits_of_two_years_join(self):
        def fix(text):
            return word_repair.join_year_digits(body(text))[0][len('<html><body><p>'):-len('</p></body></html>')]
        for old, new in (('19 0 4—1 973', '1904—1973'), ('(1 940— 1 9 66)', '(1940—1966)'), ('1947-19 51 m.', '1947-1951 m.')):
            self.assertEqual(fix(old), new)
        # Right years, a sum, a range that goes down, a longer number and a phone number.
        for text in ('1904 — 1973', '1 000—2 000', '1 200–1 300', '1 200–1300', '10 00–11 00', '22 15-22 40', '1 973—1 904', '5 1 904—1 973', '1 904—1 973 000', '8-1 904—1 973'):
            self.assertEqual(fix(text), text)


if __name__ == '__main__':
    unittest.main()
