# Unit tests of the second read of lines with unknown words, on lines that the tests make.

import collections
import unittest
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.engines.tesseract import line_reread
from calibre_plugins.pdf_ocr.model import book_model

WORDS = set('jis ėjo gatve gatvė kas tada bus namo lygiame šalikelėje kelyje labai toli nuo miesto policininkas'.split())


def known(word):
    return word.lower() in WORDS


def model(*texts, state=''):
    lines = [book_model.Line((0, 60 * n, 900, 40), t, [book_model.Word(w, (100 * k, 60 * n, 90, 40)) for k, w in enumerate(t.split())])
             for n, t in enumerate(texts)]
    return book_model.Book('lt', pages=[book_model.Page(1, 1000, 1000, 300, state, lines, [])])


def found(*texts, **kw):
    out, _ = line_reread.candidates(model(*texts, **kw), known)
    return [[ln.words[k].text for _, ln, k in parts] for parts in out]


class Candidates(unittest.TestCase):
    def test_only_unknown_words_are_read_again(self):
        self.assertEqual(found('Jis ėjo garve namo labai toli nuo miesto'), [['garve']])

    def test_word_that_the_book_repeats_is_a_name(self):
        self.assertEqual(found('Jis ėjo Otto namo labai', 'toli Otto nuo miesto Otto', 'jis ėjo labai toli namo'), [])

    def test_word_with_a_high_confidence_stays(self):
        m = model('Jis ėjo garve namo labai toli nuo miesto')
        m.pages[0].lines[0].words[2].conf = 95.0
        self.assertEqual(line_reread.candidates(m, known)[0], [])

    def test_an_engine_can_read_the_sure_words_again_too(self):
        m = model('Jis ėjo garve namo labai toli nuo miesto')
        m.pages[0].lines[0].words[2].conf = 100.0
        self.assertEqual(len(line_reread.candidates(m, known, 101)[0]), 1)

    def test_word_with_a_restored_drop_cap_stays(self):
        m = model('Garve ėjo jis namo labai toli nuo miesto')
        m.pages[0].lines[0].box = (30, 0, 870, 40)
        self.assertEqual(line_reread.candidates(m, known)[0], [])

    def test_split_word_is_one_candidate_with_two_parts(self):
        self.assertEqual(found('jis ėjo namo labai toli poli-', 'cininkos jis ėjo namo labai toli'), [['poli-', 'cininkos']])
        self.assertEqual(found('jis ėjo namo labai toli poli-', 'cininkas jis ėjo namo labai toli'), [])

    def test_line_in_another_language_and_a_turned_page_are_left_out(self):
        self.assertEqual(found('the river ran past the mill', *['jis ėjo namo labai toli nuo miesto'] * 5), [])
        self.assertEqual(found('jis ėjo garve namo labai toli', state='turned'), [])

    def test_dictionary_of_another_language_reads_nothing(self):
        self.assertEqual(found(*['jis upas ėjo rotas namo'] + ['jis ėjo wx yz' + chr(97 + n) for n in range(6)]), [])


class Match(unittest.TestCase):
    def test_words_match_by_their_letters(self):
        self.assertEqual(line_reread.match(['jis', 'ėjo', 'garve.'], ['jis', 'ėjo', 'gatve.']), {0: ['jis'], 1: ['ėjo'], 2: ['gatve.']})

    def test_joined_words_come_apart(self):
        self.assertEqual(line_reread.match(['Okastadabus', 'namo'], ['O', 'kas', 'tada', 'bus', 'namo'])[0], ['O', 'kas', 'tada', 'bus'])

    def test_a_word_that_only_the_new_read_has_belongs_to_no_word(self):
        self.assertEqual(line_reread.match(['jis', 'namo'], ['jis', 'ėjo', 'namo']), {0: ['jis'], 1: ['namo']})


class ForeignMarks(unittest.TestCase):
    def test_a_short_word_between_foreign_words_gets_no_new_mark(self):
        def wrong(text, k, new):
            return line_reread.foreign_mark(model(text).pages[0].lines[0], k, new, known)
        self.assertTrue(wrong('jis Costa jo Sol', 2, 'jõ'))
        self.assertFalse(wrong('jis Costa jo namo', 2, 'jõ'))
        self.assertFalse(wrong('jis Costa jx Sol', 2, 'jo'))
        self.assertFalse(wrong('jis Costa gatve Sol', 2, 'gatvė'))


class Choose(unittest.TestCase):
    def choose(self, parts, reads, book=''):
        return line_reread.choose(parts, reads, known, collections.Counter(book.lower().split()))

    def test_a_dictionary_word_replaces_an_unknown_word_and_keeps_its_marks(self):
        self.assertEqual(self.choose(['„garve“,'], [['garve']]), None)
        self.assertEqual(self.choose(['„garve“,'], [['gatve.']]), ['„gatve“,'])

    def test_an_unknown_new_word_needs_the_book(self):
        self.assertEqual(self.choose(['Orto'], [['Otto']]), None)
        self.assertEqual(self.choose(['Orto'], [['Otto']], 'Otto Otto Otto'), ['Otto'])

    def test_a_read_that_loses_letters_is_refused(self):
        self.assertEqual(self.choose(['Okastadabus'], [['bus']]), None)
        self.assertEqual(self.choose(['Xlvnamo'], [['namo']]), None)
        self.assertEqual(self.choose(['garve'], [None]), None)

    def test_joined_words_need_a_lone_letter_that_the_book_has(self):
        self.assertEqual(self.choose(['Okastadabus?'], [['O', 'kas', 'tada', 'bus?']]), None)
        self.assertEqual(self.choose(['Okastadabus?'], [['O', 'kas', 'tada', 'bus?']], 'o o o'), ['O kas tada bus?'])

    def test_a_split_word_is_good_only_as_a_whole(self):
        self.assertEqual(self.choose(['poli-', 'cininkos'], [['poli-'], ['cininkas']]), ['poli-', 'cininkas'])
        self.assertEqual(self.choose(['poli-', 'cininkos'], [['poli-'], ['cininkes']]), None)

    def test_a_small_first_letter_stays_small(self):
        self.assertEqual(self.choose(['salikelėje'], [['Šalikelėje']]), ['šalikelėje'])
        self.assertEqual(self.choose(['tadabus'], [['tada', 'Bus']]), ['tada bus'])

    def test_a_mark_that_was_a_letter_goes(self):
        self.assertEqual(self.choose(['$oli'], [['toli']]), ['toli'])
        self.assertEqual(self.choose(['„oli“'], [['„toli“']]), ['„toli“'])
        self.assertEqual(self.choose(['lab!'], [['labai']]), ['labai'])
        self.assertEqual(self.choose(['polic-', 'ninkas'], [['polici'], ['ninkas']]), ['polici-', 'ninkas'])

    def test_joined_words_get_their_own_boxes(self):
        ln = model('tadabus namo').pages[0].lines[0]
        ln.words[0].text = 'tada bus'
        line_reread.split_words(ln)
        self.assertEqual([(wd.text, wd.box[0]) for wd in ln.words], [('tada', 0), ('bus', 56), ('namo', 100)])
        self.assertEqual(ln.text, 'tada bus namo')

    def test_a_lone_letter_after_a_word_is_a_mark(self):
        self.assertEqual(self.choose(['Busd'], [['Bus', 'd']], 'd d d'), None)


if __name__ == '__main__':
    unittest.main()
