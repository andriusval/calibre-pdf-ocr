# Unit tests of the word repairs that need the whole book, on small books that the tests make.
import unittest
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.model import book_model, model_words


def line(text, y=100):
    words, x = [], 100
    for t in text.split():
        words.append(book_model.Word(t, (x, y, 20 * len(t), 30)))
        x += 20 * len(t) + 10
    return book_model.Line((100, y, x - 110, 30), text, words)


def book_of(*texts):
    return book_model.Book('en', pages=[book_model.Page(number=1, width=1000, height=2000, dpi=300, lines=[line(t, 100 + 40 * k) for k, t in enumerate(texts)])])


def texts(book):
    lines = [ln for page in book.pages for ln in page.lines]
    assert all(ln.text.split() == [w.text for w in ln.words] for ln in lines)
    return [ln.text for ln in lines]


class SpaceAfterMarks(unittest.TestCase):
    def repaired(self, text):
        book = book_of(text)
        model_words.space_after_marks(book)
        return texts(book)[0]

    def test_two_words_with_a_mark_between_them_get_a_space(self):
        for text, want in (('my mother.Then he', 'my mother. Then he'), ('she wants,that I', 'she wants, that I'), ('Yes,he said:Come!Now', 'Yes, he said: Come! Now'),
                           ('(to Anna).Go', '(to Anna). Go'), ('the word,a mill', 'the word, a mill'), ('ANNA.A mill', 'ANNA. A mill')):
            self.assertEqual(self.repaired(text), want)

    def test_other_marks_inside_a_word_stay(self):
        for text in ('www.mill.Org', 'J.Miller', 'e.g. the mill', 'a.m. and p.m.', 'mill.txt', 'the U.S.A.', 'NATO.EU', 'anna@mill.Com', '3,5 or 1.5', 'http://mill,river', 'word.123', 'well...yes', 'a Ph.D. here', 'EU:n', 'Lehrer:innen'):
            self.assertEqual(self.repaired(text), text)

    def test_the_parts_share_the_box_of_the_word(self):
        book = book_of('mother.Then')
        self.assertEqual(model_words.space_after_marks(book), 1)
        a, b = book.pages[0].lines[0].words
        self.assertEqual((a.box, b.box), ((100, 100, 140, 30), (240, 100, 80, 30)))


class SpacedNames(unittest.TestCase):
    PLAY = ('ANNA. The mill.', 'JOHN MILLER. The river.', 'ROSE: The road.') * 3

    def joined(self, *lines):
        book = book_of(*self.PLAY, *lines)
        model_words.join_spaced_names(book)
        return texts(book)[len(self.PLAY):]

    def test_a_name_in_pieces_gets_its_whole_form(self):
        found = self.joined('A N NA. A mill.', 'JOHN M I LLER (to Anna). A river.', 'ANNA, R O S E', 'RO SE:The road')
        self.assertEqual(found, ['ANNA. A mill.', 'JOHN MILLER (to Anna). A river.', 'ANNA, ROSE', 'ROSE:The road'])

    def test_other_capitals_stay(self):
        lines = ['A N N I. A mill.', 'I AM ANNA', 'JOHN ANNA', 'A NNA B. The mill']
        self.assertEqual(self.joined(*lines), [*lines[:3], 'ANNA B. The mill'])

    def test_a_book_with_few_names_stays(self):
        book = book_of(*('ANNA. The mill.',) * 9, 'A N NA. A mill.')
        self.assertEqual(model_words.join_spaced_names(book), 0)

    def test_the_lines_of_the_speeches(self):
        book = book_of(*self.PLAY, 'and ANNA. goes', 'ANNA goes', 'NOBODY. The mill.')
        lines = book.pages[0].lines
        self.assertEqual(model_words.speech_starts(book), {id(ln) for ln in lines[:len(self.PLAY)]})
        self.assertFalse(model_words.speech_starts(book_of(*self.PLAY, *('The river runs past the mill.',) * 400)))


if __name__ == '__main__':
    unittest.main()
