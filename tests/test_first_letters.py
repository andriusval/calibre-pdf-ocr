# The unit tests of the large first letters that an OCR text layer lost, on small models and page images that the tests make.

import unittest
from unittest import mock

import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.searchable import first_letters, lost_lines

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

    def test_a_letter_with_three_lines_beside_it_is_found_whole(self):
        found = first_letters.places(image((110, 380, 70, 190)), page(line(400, 'er the river', 200)))
        self.assertEqual([round(p[3]) for p in found], [580])

    def test_ink_that_is_no_large_letter_has_no_place(self):
        # The parts are a margin bar, a list mark of the text size and a drawing far from the line.
        for left, ink in ((100, (70, 300, 10, 500)), (200, (150, 410, 30, 40)), (200, (80, 380, 50, 120))):
            self.assertEqual(self.find(line(400, 'er the river', left), ink), [], ink)

    def test_the_letter_of_the_line_above_is_not_for_the_next_line(self):
        # An abbreviation at the end of the first line looks like the end of a sentence.
        first, second = line(400, 'Per the river in 1410 a.', 200), line(470, 'as the wood', 200)
        self.assertEqual(self.find(first, (110, 380, 70, 140), second=second), [])

    def test_a_line_below_the_lines_beside_a_picture_goes_on_with_their_text(self):
        first, second = line(400, 'The river goes', 300), line(470, 'and the wood')
        first.box = (300, 400, 600, 50)
        self.assertEqual(self.find(first, (100, 380, 60, 80), second=second), [])

    def test_a_page_without_capitals_has_no_place(self):
        p = page(line(400, 'er the river', 200))
        for ln in p.lines:
            ln.text = ln.text.lower()
        self.assertEqual(first_letters.places(image((110, 380, 70, 120)), p), [])


class Words(unittest.TestCase):
    def test_the_letter_must_make_a_known_word(self):
        for text, letter, after, inside, new in (('er', 'P', [], False, 'Per'), ('er', 'D', [], False, None), ('er', '', [], False, None), ('id', 'K', ['ad'], False, 'Kad'),
                                                 ('^/adinys', 'Ž', [], True, 'Žadinys'), ('labai', 'L', [], True, 'Labai'), ('^', 'P', [], True, None)):
            self.assertEqual(first_letters.repaired(text, letter, after, inside, KNOWN.__contains__), new, text)

    def test_a_known_word_needs_equal_reads(self):
        known = {'ir', 'Tir', 'tai', 'Kai', 'Tai'}.__contains__
        for text, letter, after, inside, sure, new in (('ir', 'T', ['ir'], False, False, None), ('ir', 'T', ['tr'], False, True, None), ('ir', 'T', ['ir'], False, True, 'Tir'),
                                                       ('tai', 'K', [], True, True, None), ('tai', 'T', [], True, False, 'Tai'), ('/tai', 'T', [], True, False, 'Tai')):
            self.assertEqual(first_letters.repaired(text, letter, after, inside, known, sure), new, (text, letter, after))

    def test_the_rest_of_the_word_and_its_capitals_stay(self):
        for text, new in (('er-to', 'Per-to'), ('er,to', 'Per,to'), ("er'9", "Per'9"), ('er,', 'Per,'), ('^ER,', 'PER,')):
            self.assertEqual(first_letters.repaired(text, 'P', [], False, KNOWN.__contains__), new)

    def test_a_read_of_another_word_does_not_replace_the_word(self):
        self.assertIsNone(first_letters.repaired('girią', 'P', ['er'], False, KNOWN.__contains__))

    def test_a_name_needs_equal_reads(self):
        for after, sure, new in ((['ršakas'], True, 'Aršakas'), (['ršakas'], False, None), (['rsakas'], True, None)):
            self.assertEqual(first_letters.repaired('ršakas', 'A', after, False, KNOWN.__contains__, sure), new)

    def test_most_reads_decide_the_letter(self):
        self.assertEqual(first_letters._winner(['Ž', 'R', 'Ž', '']), 'Ž')
        self.assertEqual(first_letters._winner(['Ž', 'R']), '')

    def test_a_small_letter_in_the_line_box_is_the_usual_start(self):
        word = [(0, 0, 9, 9, 90.0, 's', ('1',) * 4)]
        self.assertEqual((first_letters._letter(word, True), first_letters._letter(word, False), first_letters._letter(None, False)), ('', 'S', ''))



class LostLines(unittest.TestCase):
    def test_a_fault_in_the_letters_does_not_stop_the_search_for_lost_lines(self):
        model, log, seen = mock.Mock(pages=[page(line(400, 'er the river', 200))]), mock.Mock(), []

        def images(pdf, numbers, use, errors):
            seen.extend(use(n, image()) for n in numbers)
            return seen
        with mock.patch.object(first_letters, 'places', side_effect=ValueError('x')), mock.patch.object(lost_lines.scan_pages, 'on_page_images', images):
            self.assertEqual(lost_lines.read(model, None, '', None, log, 'en', None, letters={}), [])
        self.assertEqual((seen, log.warn.call_count), ([(2, [])], 1))


if __name__ == '__main__':
    unittest.main()
