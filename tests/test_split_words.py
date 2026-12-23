# Unit tests of the joins of words that a line end split in calibre's reflow of a text layer.

import collections
import unittest
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.searchable.hidden_text import SplitWords


class Fixer:
    def __init__(self, known, book=()):
        self.known, self.doc_counts = set(known), collections.Counter(book)

    def recognized(self, word):
        return word in self.known

    def valid(self, word):
        return word if word in self.known else None


class SplitWordsTest(unittest.TestCase):
    def test_soft_hyphen_joins_but_a_compound_stays(self):
        words = SplitWords()
        self.assertEqual(words.join('<p>the ri\u00ad ver and <i>mor\u00ad</i> <i>ning</i></p>'), '<p>the river and <i>mor</i><i>ning</i></p>')
        self.assertEqual(words.join('<p>Baden-\u00ad Baden, North\u00ad West</p>'), '<p>Baden-\u00ad Baden, North\u00ad West</p>')
        self.assertEqual((words.soft, words.hyphen), (2, 0))

    def test_word_over_three_paragraphs_is_one_word(self):
        words = SplitWords()
        self.assertEqual(words.join('<p>un\u00ad</p> <p>der\u00ad</p> <p>stand it</p>'), '<p>understand it</p>')
        html = '<p>un\u00ad</p> <p class="note">der</p>'
        self.assertEqual(words.join(html), html)

    def test_hyphen_needs_the_dictionary_or_the_book(self):
        html = '<p>mor- ning, well- known, low- cost</p>'
        self.assertEqual(SplitWords().join(html), html)
        words = SplitWords(Fixer({'morning', 'well', 'known'}, ['low-cost']))
        self.assertEqual(words.join(html), '<p>morning, well- known, low- cost</p>')
        self.assertEqual(words.hyphen, 1)


if __name__ == '__main__':
    unittest.main()
