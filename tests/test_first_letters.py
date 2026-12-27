# The unit tests of the large first letters that an OCR text layer lost, on small models and page images that the tests make.

import unittest

import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.searchable import first_letters

KNOWN = {'Per', 'Kad', 'Vagie', 'Radinys', 'Žadinys', 'Labai'}


def line(y, text, left=100, height=50):
    box = (left, y, 800, height)
    return book_model.Line(box, text, [book_model.Word(w, box, '', -1.0) for w in text.split()])


def page(first, second=None):
    # The first line stands after a gap below a title, and the other lines go on below it.
    lines = [line(100, 'A TITLE'), first] + ([second] if second else [])
    return book_model.Page(2, 1000, 1500, 300, lines=lines + [line(600 + 70 * k, f'The line number {k} of the text') for k in range(8)])


def image(*boxes):
    # One point of the small image is ten points of the page.
    data = [bytearray(b'\xff' * 100) for _ in range(150)]
    for x, y, w, h in boxes:
        for row in range(y // 10, (y + h) // 10):
            data[row][x // 10:(x + w) // 10] = bytes(w // 10)
    return b'P5\n100 150\n255\n' + b''.join(data)


class Places(unittest.TestCase):
    def find(self, first, *ink, second=None):
        return [(p[0].text, p[1] is None) for p in first_letters.places(image(*ink), page(first, second))]

    def test_a_letter_beside_the_line_is_found(self):
        self.assertEqual(self.find(line(400, 'er the river', 200), (110, 380, 70, 120)), [('er the river', False)])

    def test_a_letter_in_the_box_of_the_line_is_found_above_it(self):
        self.assertEqual(self.find(line(400, '^/er the river'), (100, 350, 40, 90)), [('^/er the river', True)])

    def test_a_line_without_ink_and_a_speck_have_no_letter(self):
        self.assertEqual(self.find(line(400, 'er the river', 200)), [])
        self.assertEqual(self.find(line(400, 'er the river', 200), (150, 420, 20, 20)), [])

    def test_a_line_that_starts_with_a_capital_has_its_letter(self):
        self.assertEqual(self.find(line(400, 'Per the river', 200), (110, 380, 70, 120)), [])

    def test_the_second_line_beside_a_letter_has_no_place(self):
        first, second = line(400, 'Per the river', 110), line(470, 'and the wood', 200)
        self.assertEqual(self.find(first, (110, 380, 70, 140), second=second), [])


class Words(unittest.TestCase):
    def test_the_letter_must_make_a_known_word(self):
        for text, letter, after, inside, new in (('er', 'P', [], False, 'Per'), ('er', 'D', [], False, None), ('er', '', [], False, None), ('id', 'K', ['ad'], False, 'Kad'),
                                                 ('^/adinys', 'Ž', [], True, 'Žadinys'), ('labai', 'L', [], True, 'Labai'), ('^', 'P', [], True, None)):
            self.assertEqual(first_letters.repaired(text, letter, after, inside, KNOWN.__contains__), new, text)

    def test_a_name_needs_equal_reads(self):
        for after, sure, new in ((['ršakas'], True, 'Aršakas'), (['ršakas'], False, None), (['rsakas'], True, None)):
            self.assertEqual(first_letters.repaired('ršakas', 'A', after, False, KNOWN.__contains__, sure), new)

    def test_most_reads_decide_the_letter(self):
        self.assertEqual(first_letters._winner(['Ž', 'R', 'Ž', '']), 'Ž')
        self.assertEqual(first_letters._winner(['Ž', 'R']), '')

    def test_a_small_letter_in_the_line_box_is_the_usual_start(self):
        word = [(0, 0, 9, 9, 90.0, 's', ('1',) * 4)]
        self.assertEqual((first_letters._letter(word, True), first_letters._letter(word, False), first_letters._letter(None, False)), ('', 'S', ''))


if __name__ == '__main__':
    unittest.main()
