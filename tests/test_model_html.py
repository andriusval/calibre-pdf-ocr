# Unit tests of the rules of model_html on small book models that the tests make, so no PDF is necessary.

import dataclasses
import os
import re
import sys
import tempfile
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.model import book_model, model_contents, model_furniture, model_geometry, model_html, model_labels, model_outline, model_separators, model_writer
from calibre_plugins.pdf_ocr.engines import page_run
from calibre_plugins.pdf_ocr.engines.tesseract import book, page_ocr
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.repair import word_repair
from calibre_plugins.pdf_ocr.searchable import layer_lines

WIDTH, HEIGHT, DPI = 2480, 3508, 300
LEFT, RIGHT = 300, 2180
LINE, PITCH = 40, 60
WORDS = ('the river ran past the old mill and the boys watched it from the bank while the sun went down behind '
         'the hills and the wind came cold over the water').split()


class Log:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def line(x, y, text, height=LINE, width=None, style=''):
    tokens = text.split()
    width = width or max(40, 30 * len(text))
    step = width / max(1, len(tokens))
    words = [book_model.Word(t, (round(x + k * step), y, round(step * 0.9), height), style, 90.0) for k, t in enumerate(tokens)]
    return book_model.Line((x, y, width, height), text, words)


def prose(start, count, first=0, left=LEFT, right=RIGHT, height=LINE, pitch=PITCH, last_full=False):
    # Lines of one paragraph that fill the column, with a short last line that ends the sentence.
    out = []
    for k in range(count):
        words = [WORDS[(first + k * 7 + j) % len(WORDS)] for j in range(9)]
        full = k < count - 1 or last_full
        text = ' '.join(words) + ('' if full else '.')
        out.append(line(left, start + k * pitch, text, height, (right - left) if full else (right - left) // 2))
    return out


def capital(lines, word):
    # Gives the lines of a paragraph with this first word.
    if lines:
        first = lines[0]
        lines[0] = line(first.box[0], first.box[1], ' '.join([word, *first.text.split()[1:]]), first.box[3], first.box[2])
    return lines


def page(number, lines, height=HEIGHT):
    return book_model.Page(number, WIDTH, height, DPI, '', lines, [])


def body_page(number, top=300, paragraphs=3, lines=8):
    out, y = [], top
    for k in range(paragraphs):
        out += prose(y, lines, first=number + k)
        y += lines * PITCH
    return page(number, out)


def classify(pages):
    book = book_model.Book('en', pages=pages)
    model_html.classify(book, Log())
    return book


def blocks(book):
    lines = {(p.number, i): ln for p in book.pages for i, ln in enumerate(p.lines)}
    return [(b.kind, b.level, ' '.join(lines[(n, i)].text for n, i, *_ in b.lines)) for b in book.blocks if b.lines]


def text_of(book):
    return ' '.join(text for _, _, text in blocks(book))


class Columns(unittest.TestCase):
    def test_columns_read_one_after_the_other(self):
        # The model has the lines from top to bottom, so the lines of the two columns alternate in it.
        left = prose(400, 20, left=200, right=1180, last_full=True)
        right = prose(400, 20, first=3, left=1300, right=2280)
        for ln in left:
            ln.text = ln.text + ' alpha'
        for ln in right:
            ln.text = ln.text + ' omega'
        mixed = sorted(left + right, key=lambda ln: (ln.box[1], ln.box[0]))
        book = classify([body_page(1), page(2, mixed), body_page(3)])
        text = text_of(book)
        middle = text[text.index('alpha'):text.rindex('omega')]
        self.assertNotIn('omega', middle[:middle.rindex('alpha')])

    def test_columns_over_a_narrow_gutter_read_one_after_the_other(self):
        # OCR boxes of two columns can touch over a narrow gutter, as in an old magazine.
        left = prose(400, 20, left=200, right=1215, last_full=True)
        right = prose(400, 20, first=3, left=1210, right=2280)
        for ln in left:
            ln.text = ln.text + ' alpha'
        for ln in right:
            ln.text = ln.text + ' omega'
        mixed = sorted(left + right, key=lambda ln: (ln.box[1], ln.box[0]))
        book = classify([body_page(1), page(2, mixed), body_page(3)])
        text = text_of(book)
        middle = text[text.index('alpha'):text.rindex('omega')]
        self.assertNotIn('omega', middle[:middle.rindex('alpha')])

    def test_indented_quote_on_a_very_wide_page_is_one_paragraph(self):
        def quoted(extra):
            quote = [line(LEFT + 80 + 80 * (k == 0), 300 + (9 + k) * PITCH, f'{"The" if k == 0 else "and"} quote goes on in row {k} of the old letter', width=RIGHT - LEFT - 80 - 80 * (k == 0)) for k in range(5)]
            pages = [body_page(1), page(2, [*prose(300, 8), *quote, *prose(300 + 16 * PITCH, 8)]), body_page(3)]
            for p in pages:
                p.width += 2 * extra
                for ln in p.lines:
                    ln.box = (ln.box[0] + extra, *ln.box[1:])
                    for w in ln.words:
                        w.box = (w.box[0] + extra, *w.box[1:])
            return [text.count('row') for _, _, text in blocks(classify(pages)) if 'quote' in text]
        self.assertEqual((quoted(0), quoted(WIDTH // 2)), ([5], [5]))

    def test_text_beside_a_picture_is_not_two_columns(self):
        # The lines beside a picture touch the lines below it at the edge of the picture, but not at the same height.
        lines = prose(400, 10, left=1180, right=2280, last_full=True) + prose(400 + 10 * PITCH, 10, first=3, left=200, right=1190)
        boxes = [model_geometry.LineMeasures(None, ln, 72 / DPI) for ln in lines]
        self.assertEqual(model_geometry._gutters(boxes, 10), [])

    def test_columns_with_a_wide_gap_stay_beside_pictures(self):
        # A picture in each column leaves few lines at the same height, but a wide gutter still shows two columns.
        lines = prose(400, 12, left=200, right=1180, last_full=True) + prose(400 + 8 * PITCH, 12, first=3, left=1300, right=2280)
        boxes = [model_geometry.LineMeasures(None, ln, 72 / DPI) for ln in lines]
        self.assertEqual(len(model_geometry._gutters(boxes, 10)), 1)

    def test_footnotes_over_the_gutter_leave_two_columns(self):
        # Footnotes in small type go over the gutter at the foot, but the columns above them are still two.
        left = prose(400, 20, left=200, right=1180, last_full=True)
        right = prose(400, 20, first=3, left=1300, right=2280)
        foot = [line(200, 400 + 21 * PITCH + k * 60, f'{k + 1} a long note about the text that goes over the whole page', height=LINE * 0.8, width=1500)
                for k in range(8)]
        boxes = [model_geometry.LineMeasures(None, ln, 72 / DPI) for ln in left + right + foot]
        self.assertEqual(len(model_geometry._gutters(boxes, 10)), 1)

    def test_contents_with_numbers_is_not_two_columns(self):
        lines = []
        for k in range(12):
            y = 400 + k * 80
            lines.append(line(LEFT, y, f'chapter title number {k} of the book', width=900))
            lines.append(line(2050, y, str(10 + 20 * k), width=80))
        self.assertEqual(model_geometry._gutters([model_geometry.LineMeasures(None, ln, 72 / DPI) for ln in lines], 10), [])


class Ornaments(unittest.TestCase):
    def test_small_number_between_scenes_goes(self):
        lines = prose(300, 8) + [line(1200, 300 + 8 * PITCH + 40, '1134', height=18, width=80)] + prose(300 + 10 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertNotIn('1134', text_of(book))

    def test_date_line_stays(self):
        lines = prose(300, 8) + [line(1100, 300 + 8 * PITCH + 40, '2002 12 25', height=18, width=280)] + prose(300 + 10 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertIn('2002 12 25', text_of(book))


class Separators(unittest.TestCase):
    def pages(self, reads, y=1100):
        # Each page has text above and below one row in the middle, which is a list when OCR read each star alone.
        out = []
        for n, read in enumerate(reads, 1):
            row = [line(1150 + 70 * k, y, t, width=40) for k, t in enumerate(read)] if isinstance(read, list) else [line(1150, y, read, width=180)]
            out.append(page(n, prose(300, 12, first=n) + row + prose(y + 2 * PITCH, 12, first=n + 3)))
        return out

    def test_misread_rows_of_stars_are_separators(self):
        reads = ['* * *', '* * *', '♦ * *', 'X- X- X-', ['*', '*', '*'], '* x- t^-', '*', 'ss* X- X-', '* « *', '** *', 'X* X* X*']
        book = classify(self.pages(reads))
        self.assertEqual([text for _, _, text in blocks(book) if len(text) < 12], ['* * *'] * 11)
        self.assertFalse([b for b in blocks(book) if b[0] == 'section_header'])

    def test_short_lines_beside_separators_stay(self):
        # A number, a word, an omitted line of a poem and the initials of a person are no stars.
        reads = ['* * *', '* * *', '* * *', '12', 'Ah!', '— — —', 'J. K.', 'IV', '* II *', 'V. *', 'x-y = z', 'a^n = b', 'Ah- no!', 'No- no-', 'a* = b*', 'a* b*', '* V* *', 'II* *', 'A- B-', 'k- k-', 'X*', '* ?', 'a* b* *', 'p- q- *', '* -', '* a-', '* * no- in-']
        book = book_model.Book('en', pages=self.pages(reads))
        self.assertEqual(model_separators.mark_separators(book), 3)
        self.assertEqual([p.lines[12].text for p in book.pages[3:]], reads[3:])

    def test_sheet_marks_at_the_foot_are_no_separators(self):
        book = book_model.Book('en', pages=self.pages([f'{k}*' for k in range(2, 10)], y=3200))
        self.assertEqual(model_separators.mark_separators(book), 0)

    def test_misread_row_needs_sure_rows(self):
        book = book_model.Book('en', pages=self.pages(['* * *', 'X- X- X-', 'X- *']))
        self.assertEqual(model_separators.mark_separators(book), 0)

    def test_one_ornament_with_many_reads_is_a_separator(self):
        reads = ['Q^', 'C^', 'c^', 'o^', 'C^,', 'o*,']
        book = book_model.Book('en', pages=self.pages(reads))
        self.assertEqual(model_separators.mark_separators(book), 6)
        brackets = book_model.Book('en', pages=self.pages(['}', '});', '}', '|', '}', '|', '}']))
        self.assertEqual(model_separators.mark_separators(brackets), 0)
        words = book_model.Book('en', pages=self.pages(['Oh', 'Ah', 'No', 'C^', 'Yes', 'So']))
        self.assertEqual(model_separators.mark_separators(words), 0)


class SceneBreaks(unittest.TestCase):
    def scenes(self, second):
        lines = prose(300, 8) + second
        book = classify([body_page(1), page(2, lines), body_page(3)])
        return sum(b.scene for b in book.blocks)

    def test_empty_lines_between_paragraphs_are_a_scene_break(self):
        self.assertEqual(self.scenes(prose(300 + 11 * PITCH, 8, first=5)), 1)

    def test_paragraphs_without_a_gap_have_no_scene_break(self):
        self.assertEqual(self.scenes(prose(300 + 8 * PITCH, 8, first=5)), 0)

    def test_one_empty_line_before_a_full_line_is_a_scene_break(self):
        self.assertEqual(self.scenes(prose(300 + 9 * PITCH, 8, first=5)), 1)

    def test_one_empty_line_after_a_date_line_is_no_scene_break(self):
        date = [line(LEFT, 300 + 8 * PITCH, 'the third of May.', width=500)]
        lines = prose(300, 8) + date + prose(300 + 10 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertEqual(sum(b.scene for b in book.blocks), 0)

    def test_one_empty_line_after_a_quoted_line_is_no_scene_break(self):
        quote = [line(LEFT, 300 + 8 * PITCH, '"Dear David," she wrote & went.', width=700)]
        lines = prose(300, 8) + quote + prose(300 + 10 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertEqual(sum(b.scene for b in book.blocks), 0)

    def test_empty_lines_between_all_paragraphs_are_no_scene_breaks(self):
        lines = prose(300, 4) + prose(300 + 5 * PITCH, 4, first=3) + prose(300 + 10 * PITCH, 4, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertEqual(sum(b.scene for b in book.blocks), 0)

    def test_one_empty_line_before_a_short_line_is_no_scene_break(self):
        self.assertEqual(self.scenes([line(LEFT, 300 + 9 * PITCH, 'Dear David,', width=400)] + prose(300 + 10 * PITCH, 6, first=5)), 0)

    def test_one_empty_line_before_a_year_is_a_scene_break(self):
        year = line(LEFT, 300 + 9 * PITCH, 'In 1945 the river ran past the old mill and the boys watched it from the bank.', width=RIGHT - LEFT)
        self.assertEqual(self.scenes([year] + prose(300 + 10 * PITCH, 6, first=5)), 1)

    def test_one_empty_line_before_a_numbered_rule_is_no_scene_break(self):
        rule = line(LEFT, 300 + 9 * PITCH, 'T 2.1.4. the river ran past the old mill and the boys watched it from the bank.', width=RIGHT - LEFT)
        self.assertEqual(self.scenes([rule] + prose(300 + 10 * PITCH, 6, first=5)), 0)

    def test_a_numbered_line_after_a_gap_is_no_scene(self):
        self.assertEqual(self.scenes([line(LEFT, 300 + 11 * PITCH, '12 the river ran past the old mill.', width=900)] + prose(300 + 12 * PITCH, 6, first=5)), 0)

    def gaps(self, lines):
        # The other pages start their paragraphs with an indent and no empty line, as most books do.
        def indented(n):
            p = body_page(n)
            for k in (8, 16):
                x, y, w, h = p.lines[k].box
                p.lines[k].box = (x + 60, y, w - 60, h)
            return p
        return classify([indented(1), page(2, lines), indented(3), indented(4)])

    def test_several_empty_lines_of_a_page_stay_empty_lines(self):
        lines = prose(300, 4) + prose(300 + 5 * PITCH, 4, first=3) + prose(300 + 10 * PITCH, 4, first=5)
        book = self.gaps(lines)
        self.assertEqual([(b.scene, b.gap) for b in book.blocks if b.lines and b.lines[0][0] == 2], [(False, False), (False, True), (False, True)])
        self.assertEqual(model_writer.write_html(book).count('class="ocr-gap"'), 2)

    def test_empty_lines_of_a_book_without_indents_are_no_gaps(self):
        def spaced(n):
            return page(n, prose(300, 4) + prose(300 + 5 * PITCH, 4, first=n) + prose(300 + 10 * PITCH, 4, first=n + 3))
        self.assertFalse(any(b.gap for b in classify([spaced(n) for n in range(1, 5)]).blocks))

    def test_ragged_book_with_empty_lines_between_paragraphs_has_no_gaps(self):
        def ragged(n):
            lines = prose(300, 6) + prose(300 + 7 * PITCH, 6, first=n) + prose(300 + 14 * PITCH, 6, first=n + 3)
            for k, ln in enumerate(lines):
                if k % 6 in (1, 3, 4):
                    ln.box = (LEFT, ln.box[1], RIGHT - LEFT - 300, LINE)
            return page(n, lines)
        self.assertFalse(any(b.gap for b in classify([ragged(n) for n in range(1, 5)]).blocks))

    def test_scene_break_becomes_a_rule(self):
        lines = prose(300, 8) + prose(300 + 11 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertEqual(model_writer.write_html(book).count('<hr class="ocr-scene"/>'), 1)


class IndentedBlocks(unittest.TestCase):
    def page_with(self, *lines):
        # A page of prose, with these lines between two paragraphs.
        above, below = prose(300, 10), prose(300 + (10 + len(lines)) * PITCH, 10, first=3)
        block = [line(LEFT + x, 300 + (10 + k) * PITCH, text, width=w or RIGHT - LEFT - x) for k, (x, text, w) in enumerate(lines)]
        texts = [b[2] for b in blocks(classify([body_page(1), page(2, above + block + below), body_page(3)]))]
        first = next(k for k, t in enumerate(texts) if lines[0][1] in t)
        return texts[first:first + len(lines)]

    def test_the_lines_of_an_indented_block_stay_together(self):
        # The first line of the block hangs out to the left, and names and brackets start the next lines.
        lines = [(0, '1.2. The names of the towns are written with a capital, such as', 0), (60, 'London, Paris, Vilnius, Oslo, Madrid, Berlin and Prague;', 0),
                 (60, 'Geneva (Switzerland), Riga (Latvia), Tallinn (Estonia),', 0), (60, '(also) Bern.', 400)]
        self.assertEqual(self.page_with(*lines)[0], ' '.join(t for _, t, _ in lines))

    def test_a_list_item_and_dialogue_start_a_paragraph_in_the_block(self):
        for mark in ('– Where are you going now', '2. The second rule of the book', 'b) the second case', '„And who are you“', '● The next rule', '1.2. The next rule'):
            lines = [(60, 'The first rule of the book has one line that is full,', 0), (60, mark, 900)]
            texts = self.page_with((60, 'The first rule of the book has one line that is full.', 0), lines[1])
            self.assertEqual(texts[0], 'The first rule of the book has one line that is full.', mark)

    def test_a_full_line_with_an_end_mark_ends_its_paragraph(self):
        for end in ('house. »', 'house«', 'house.12', 'house.*', 'house.[12]', 'house。', 'house.)³', 'house —'):
            first = 'The old man said that he will never come back to this ' + end
            self.assertEqual(self.page_with((60, first, 0), (60, 'The man went home.', 700))[0], first)

    def test_an_indented_paragraph_after_a_full_last_line_is_new(self):
        lines = [(60, 'The man went to the river in the morning and he looked at', 0), (0, 'the water for a long time because he was so very tired', 0),
                 (60, 'Then he went home.', 600)]
        texts = self.page_with(*lines)
        self.assertEqual(texts[1], 'Then he went home.')

    def test_the_signature_of_a_letter_stays_alone(self):
        lines = [(1000, 'With all my love, your friend Pandora', 0), (60, 'P.S. I am at home', 700)]
        self.assertEqual(self.page_with(*lines)[0], lines[0][1])

    def test_verse_in_an_indented_block_keeps_its_lines(self):
        verse = ['He took the oxen to the altar on the shore and then', 'The others held the water and the holy flour for him', 'And in the water of the sea they both went down and',
                 'The king gave his old place to him and to his wife']
        texts = self.page_with(*[(60, t, 0) for t in verse])
        self.assertNotIn(' '.join(verse[:2]), ' '.join(texts[:1]))

    def test_the_title_of_a_section_can_take_two_lines(self):
        lines = [(0, '1.2. The system of the', 700), (0, 'letters and the signs', 650)]
        self.assertEqual(self.page_with(*lines)[0], '1.2. The system of the letters and the signs')

    def test_a_bold_title_can_take_two_lines(self):
        def bold(x, y, text):
            return line(x, y, text, width=700, style='b')
        lines = prose(300, 8) + [bold(LEFT, 900, 'The names of the people'), bold(LEFT, 960, 'and of the animals')] + prose(1140, 10, first=3)
        self.assertIn('The names of the people and of the animals', [b[2] for b in blocks(classify([body_page(1), page(2, lines), body_page(3)]))])
        # The items of a list in bold type are no second line of the title.
        for item in ('a) names of kings', 'river'):
            lines = prose(300, 8) + [bold(LEFT, 900, 'The names of the people'), bold(LEFT, 960, item)] + prose(1140, 10, first=3)
            self.assertIn('The names of the people', [b[2] for b in blocks(classify([body_page(1), page(2, lines), body_page(3)]))], item)


class ScriptTags(unittest.TestCase):
    def test_raised_and_lowered_letters_get_their_tags(self):
        words = [book_model.Word('area', None), book_model.Word('m2', None, '', -1.0, ' ^'), book_model.Word('H2O', None, 'i', -1.0, ' _ ')]
        self.assertEqual(model_writer._styled(words, ''), 'area m<sup>2</sup> <i>H<sub>2</sub>O</i>')

    def test_signs_of_another_length_are_left_out(self):
        self.assertEqual(model_writer._styled([book_model.Word('m2x', None, '', -1.0, ' ^')], ''), 'm2x')


class RaggedRightEdge(unittest.TestCase):
    def test_a_short_line_before_a_capital_goes_on_without_an_indent(self):
        w = RIGHT - LEFT
        lines = [line(LEFT + 80, 300, 'The boys went down to the old mill by the river and', width=w - 400),
                 line(LEFT, 300 + PITCH, 'watched the water there for a long time in the cold of', width=w - 300),
                 line(LEFT, 300 + 2 * PITCH, 'Petersburgh, and they sat on the bank of the river.', width=w - 250),
                 line(LEFT, 300 + 3 * PITCH, 'then they went home to their mother and the warm fire.', width=w - 350),
                 line(LEFT + 80, 300 + 4 * PITCH, 'The next day came with snow and wind over the old mill.', width=w - 230)]
        book = classify([body_page(1), page(2, lines), body_page(3)])
        texts = [text for kind, _, text in blocks(book) if kind == 'text' and 'boys went' in text]
        self.assertEqual(len(texts), 1)
        self.assertIn('cold of Petersburgh', texts[0])
        self.assertNotIn('next day', texts[0])


class StyledBrackets(unittest.TestCase):
    def test_a_bracket_between_styled_words_stays_upright(self):
        self.assertEqual(model_writer._wrap('kele), gražia', 'i'), '<i>kele</i>), <i>gražia</i>')
        self.assertEqual(model_writer._wrap('grožis (gr', 'i'), '<i>grožis</i> (<i>gr</i>')
        # A bracket inside a word and a comma between words keep the style of the run.
        self.assertEqual(model_writer._wrap('su(si)grūdo, pa(si)gyrė', 'i'), '<i>su(si)grūdo, pa(si)gyrė</i>')
        self.assertEqual(model_writer._wrap('573) Pulkas žuvų', 'b'), '<b>573) Pulkas žuvų</b>')


class RaisedNoteMarks(unittest.TestCase):
    def test_a_raised_mark_after_a_number_is_found_by_its_place(self):
        word = book_model.Word('1.1,', None, '', -1.0, '  ^ ')
        self.assertEqual(model_writer._raised_mark(word), ('1.', '1', ','))
        self.assertIsNone(model_writer._raised_mark(book_model.Word('m2x', None, '', -1.0, ' ^ ')))

    def test_a_last_note_line_as_high_as_the_body_stays_in_the_note(self):
        body = prose(300, 10)
        body[3].text += ' caprice.1'
        foot = 300 + 10 * PITCH + PITCH
        note = [line(LEFT, foot, '1Cf. the review of science and philosophy in the journal', height=LINE),
                line(LEFT, foot + PITCH - 10, 'of metaphysics and morals in the year of the', height=LINE - 12),
                line(LEFT, foot + 2 * PITCH - 20, 'review [Tr.]', height=LINE, width=400)]
        book = classify([body_page(1), page(2, body + note), body_page(3)])
        notes = [text for kind, _, text in blocks(book) if kind == 'footnote']
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].endswith('review [Tr.]'))


    def test_a_note_with_a_raised_mark_is_a_footnote(self):
        body = prose(300, 10)
        body[3].text += ' caprice.1'
        foot = 300 + 10 * PITCH + PITCH
        note = [line(LEFT, foot, '1Cf. the review of science and philosophy in the journal', height=LINE), line(LEFT, foot + PITCH - 10, 'of metaphysics and morals.', height=LINE - 12, width=600)]
        book = classify([body_page(1), page(2, body + note), body_page(3)])
        self.assertIn(('footnote', 0, '1Cf. the review of science and philosophy in the journal of metaphysics and morals.'), blocks(book))

    def test_a_numbered_note_of_two_lines_in_a_little_smaller_type_leaves_the_sentence(self):
        def kinds(first, step=PITCH - 14, height=LINE - 6):
            body, foot = prose(300, 20, last_full=True), 300 + 20 * PITCH + 30
            note = [line(LEFT + 60, foot, first, height=height, width=RIGHT - LEFT - 60), line(LEFT, foot + step, 'and of the town.', height=height, width=400)]
            after = [line(LEFT, 300, 'so that they all went home', width=RIGHT - LEFT)] + prose(300 + PITCH, 20, first=5)
            # Dialogue has short lines, so the page is not even prose.
            for ln in body[3:12]:
                ln.box = (*ln.box[:2], 900, ln.box[3])
            return blocks(classify([body_page(1), page(2, body + note), page(3, after), body_page(4)]))
        found = kinds('1 Mill, here a house of the river')
        self.assertIn(('footnote', 0, '1 Mill, here a house of the river and of the town.'), found)
        self.assertTrue(any('so that they all went home' in text and len(text) > 200 for kind, _, text in found if kind == 'text'))
        for more in ({'first': 'Mill, here a house of the river'}, {'first': '1 Mill, here a house', 'step': PITCH}, {'first': '1 Mill, here a house', 'height': LINE}):
            self.assertNotIn('footnote', [kind for kind, _, _ in kinds(**more)])

    def test_a_quotation_and_a_caption_with_a_number_are_no_notes(self):
        foot = 300 + 20 * PITCH + 30
        for texts in (['They stood at the door'] * 4 + ['12 men of the town went'] + ['to the house of the mill'] * 3, ['3 pav. The old mill and the river', 'in the winter.']):
            small = [line(LEFT, foot + k * (PITCH - 14), text, height=LINE - 6, width=RIGHT - LEFT) for k, text in enumerate(texts)]
            found = blocks(classify([body_page(1), page(2, prose(300, 20) + small), body_page(3)]))
            self.assertNotIn('footnote', [kind for kind, _, _ in found], texts)

    def test_a_last_line_with_a_number_and_a_capital_needs_its_mark_in_the_body(self):
        body = prose(300, 10)
        last = line(LEFT, 300 + 11 * PITCH, '3D models of the old mill were made in the town.', width=900)
        book = classify([body_page(1), page(2, body + [last]), body_page(3)])
        self.assertNotIn('footnote', [kind for kind, _, _ in blocks(book)])

    def test_a_body_line_that_starts_with_a_number_word_stays(self):
        self.assertFalse(model_html._raised_start('2nd edition of the book'))
        self.assertTrue(model_html._raised_start("8'Naturane nobis"))

    def test_note_in_the_body_type_that_cuts_a_sentence_is_a_footnote(self):
        def kinds(note, end='and then the', width=RIGHT - LEFT, first='so that they all went home', gap=20):
            body = prose(1200, 20)
            body[-1] = line(LEFT, body[-1].box[1], 'the river ran past the old mill ' + end, width=width)
            after = [line(LEFT, 300, first, width=RIGHT - LEFT)] + prose(300 + PITCH, 20, first=5)
            pages = [body_page(1), page(2, body + [line(LEFT + 60, 1200 + 20 * PITCH + gap, note, width=900)]), page(3, after), body_page(4)]
            return [kind for kind, _, text in blocks(classify(pages)) if note in text]
        for note in ('* Moonlight in French.', "' Our father in Latin.", '" Come in Latin.', '5 My soul in Latin.'):
            self.assertEqual(kinds(note), ['footnote'], note)
        # A quote with both marks, a line without a mark, and a note mark below a whole sentence or a verse line are text.
        for note, more in (('"Come in," the man said.', {}), ('Moonlight was in the room.', {}), ('* Moonlight in French.', {'end': 'and then.'}), ('* Moonlight in French.', {'width': 700}),
                           ('5 My soul in Latin.', {'first': 'The next day they went home'}), ('5 My soul in Latin.', {'gap': 0})):
            self.assertNotIn('footnote', kinds(note, **more), note)

    def test_numbered_notes_below_two_columns_are_footnotes(self):
        notes = [line(LEFT, 300 + k * (LINE - 4), f'{13 + k} The note text of this number goes here.', height=LINE - 4, width=900) for k in range(3)]
        boxes = [model_geometry.LineMeasures(None, ln, 1) for ln in notes]
        self.assertEqual(model_html._notes(boxes, LINE, PITCH, 0), ([], boxes))
        self.assertEqual(model_html._notes(boxes, LINE, PITCH, 1000), (boxes, []))


class DropCapsAndRightLines(unittest.TestCase):
    def test_lines_beside_a_drop_cap_go_on_with_its_paragraph(self):
        cap = [line(LEFT, 300, 'I t was the river that ran past the old mill and the boys watched it', height=136, width=RIGHT - LEFT)]
        beside = [line(LEFT + 75, 300 + k * PITCH, 'and the line beside the cap goes on with the old mill;', width=RIGHT - LEFT - 75) for k in (1, 2)]
        lines = cap + beside + prose(300 + 3 * PITCH, 6, first=5, last_full=True)[:1] + prose(300 + 4 * PITCH, 6, first=3)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        texts = [text for kind, _, text in blocks(book) if 'I t was' in text]
        self.assertEqual(len(texts), 1)
        self.assertEqual(texts[0].count('beside the cap'), 2)

    def test_deep_quote_lines_at_the_right_edge_stay_one_paragraph(self):
        quote = prose(300 + 9 * PITCH, 5, first=2, left=LEFT + 8 * LINE)
        book = classify([body_page(1), page(2, prose(300, 8) + quote + prose(300 + 15 * PITCH, 8, first=5)), body_page(3)])
        starts = [b for b in book.blocks if b.lines and b.lines[0][0] == 2 and 8 <= b.lines[0][1] <= 12]
        self.assertEqual(len(starts), 1)

    def test_lines_at_the_right_edge_are_paragraphs_of_their_own(self):
        head = [line(RIGHT - 600, 300, 'To Mrs. Saville, England.', width=600), line(RIGHT - 700, 300 + PITCH, 'St. Petersburgh, Dec. 11th.', width=700)]
        body = prose(300 + 2 * PITCH, 8, first=5)
        body[0].text = 'You ' + body[0].text
        book = classify([body_page(1), page(2, head + body), body_page(3)])
        texts = [text for kind, _, text in blocks(book) if kind == 'text' and ('Saville' in text or 'Petersburgh' in text)]
        self.assertEqual(texts, ['To Mrs. Saville, England.', 'St. Petersburgh, Dec. 11th.'])


class CutTitles(unittest.TestCase):
    def cut(self, *blocks, scale=0.24, start=False, level=2):
        # Each block is (kind, page anchor, texts of its lines).
        book = book_model.Book('en', pages=[book_model.Page(1, WIDTH, HEIGHT, DPI, '', [], [])])
        for kind, anchor, texts in blocks:
            first = len(book.pages[0].lines)
            book.pages[0].lines += [line(LEFT, 300 + PITCH * (first + k), text) for k, text in enumerate(texts)]
            book.blocks.append(book_model.Block(kind, anchor, [[1, first + k, 'space', None] for k in range(len(texts))], level=2 if kind == 'section_header' else 0))
        rules = model_html._Rules(10, 10, 12, {'telephone': 1, 'revolutionaries': 1}, set(), set())
        self.classifier = types.SimpleNamespace(rules=rules, _split=lambda *args: None, scales={1: scale}, starts_at={1} if start else set(), starts=0)
        for b in book.blocks:
            b.level = level if b.kind == 'section_header' else 0
        count = model_html._cut_titles(book, self.classifier)
        return count, model_writer.write_html(book)

    def test_first_line_of_a_paragraph_is_no_heading(self):
        self.assertEqual(self.cut(('section_header', 7, ['The teacher spoke about the mu-']), ('text', 8, ['seum of the town.', 'It was old.'])),
                         (1, '<p id="page_7">The teacher spoke about the museum<span id="page_8"></span> of the town. It was old.</p>'))

    def test_date_above_the_sentence_stays_a_heading(self):
        self.assertEqual(self.cut(('section_header', 7, ['Saturday, June 13', 'Bert is ill. I tele-']), ('text', None, ['phone each day.'])),
                         (1, '<h3 id="page_7">Saturday, June 13</h3>\n<p>Bert is ill. I telephone each day.</p>'))

    def test_two_parts_of_a_title_are_one_heading(self):
        self.assertEqual(self.cut(('section_header', None, ['The revolu-']), ('section_header', None, ['tionaries'])), (1, '<h3>The revolutionaries</h3>'))
        self.assertEqual(self.cut(('section_header', None, ['The revolu-', 'tionaries'])), (0, '<h3>The revolutionaries</h3>'))

    def test_label_above_a_quote_or_a_sentence_of_two_lines_stays(self):
        for lines in (['Chapter 5', '“Bert is ill and I tele-'], ['Chapter 5', '– Bert is ill and I tele-'], ['Chapter 5', 'Bert is ill', 'and I tele-']):
            count, out = self.cut(('section_header', 7, lines), ('text', None, ['phone each day.']))
            self.assertTrue(out.startswith('<h3 id="page_7">Chapter 5</h3>'), out)
            self.assertIn('and I telephone each day.', out)

    def test_large_title_with_a_full_line_stays_a_title(self):
        out = self.cut(('section_header', 7, ['The long revolu-']), ('text', 8, ['tionaries of the town', 'and the mill']), scale=1)[1]
        self.assertEqual(out, '<h3 id="page_7">The long revolutionaries<span id="page_8"></span> of the town and the mill</h3>')

    def test_large_paragraph_with_two_sentences_is_no_title(self):
        out = self.cut(('section_header', None, ['He spoke about the mu-']), ('text', None, ['seum. It was old.']), scale=1)[1]
        self.assertEqual(out, '<p>He spoke about the museum. It was old.</p>')

    def test_chapter_without_a_title_keeps_its_start(self):
        out = self.cut(('section_header', None, ['The mu-']), ('text', None, ['seum was old.']), start=True, level=1)[1]
        self.assertIn('class="chapter"', out)
        self.assertIn('The museum was old.', out)

    def test_unsure_word_of_a_title_keeps_its_hyphen(self):
        for lines, title in ((['Pre-', 'and post-war art'], 'Pre- and post-war art'), (['IV-', 'The mill'], 'IV- The mill'), (['Auschwitz-', 'Birkenau'], 'Auschwitz-Birkenau')):
            self.assertEqual(self.cut(('section_header', None, lines)), (0, f'<h3>{title}</h3>'))

    def test_bookmarked_title_keeps_the_label_above_it(self):
        book = book_model.Book('en', pages=[book_model.Page(1, WIDTH, HEIGHT, DPI, '', [line(LEFT, 300, 'First part.'), line(LEFT, 400, 'The mill')], [])])
        book.blocks = [book_model.Block('section_header', None, [[1, 0, 'space', None], [1, 1, 'start', None]], level=2)]
        self.assertEqual(model_writer.write_html(book), '<h3>First part. The mill</h3>')

    def test_other_headings_stay(self):
        for kind, text in (('text', 'Paris is far.'), ('footnote', 'seum of the town.')):
            self.assertEqual(self.cut(('section_header', None, ['The mu-']), (kind, None, [text]))[0], 0)
        self.assertEqual(self.cut(('section_header', None, ['The mill']), ('text', None, ['seum of the town.']))[0], 0)


class TitlePages(unittest.TestCase):
    def test_title_page_lines_before_the_body_are_text_but_the_title(self):
        book = book_model.Book('en', pages=[])
        author, title, chapter = (book_model.Block('section_header', None, [[n, 0, 'start', None]], level=1) for n in (1, 1, 3))
        author.size, title.size, chapter.size = 20, 40, 30
        body = book_model.Block('text', None, [[2, k, 'space', None] for k in range(model_html.PAGE_BODY_LINES)])
        book.blocks = [author, title, body, chapter]
        self.assertEqual(model_html._title_pages(book), 1)
        self.assertEqual([b.kind for b in book.blocks], ['text', 'section_header', 'text', 'section_header'])

    def test_short_chapter_page_before_the_body_stays(self):
        book = book_model.Book('en', pages=[book_model.Page(1, 100, 100, 300, '', [line(LEFT, 300, 'CHAPTER I'), line(LEFT, 400, 'The Arrival')], [])])
        label, name = (book_model.Block('section_header', None, [[1, k, 'start', None]], level=1) for k in (0, 1))
        text = book_model.Block('text', None, [[1, 2, 'space', None]])
        body = book_model.Block('text', None, [[2, k, 'space', None] for k in range(model_html.PAGE_BODY_LINES)])
        book.blocks = [label, name, text, body]
        self.assertEqual(model_html._title_pages(book), 0)

    def test_title_is_the_largest_display_line_of_the_front_pages(self):
        book = book_model.Book('en', pages=[])
        praise, author, title = (book_model.Block('section_header', None, [[n, 0, 'start', None]], level=1) for n in (1, 3, 3))
        praise.size, author.size, title.size = 30, 20, 40
        quote = book_model.Block('text', None, [[1, 1, 'space', None]])
        body = book_model.Block('text', None, [[5, k, 'space', None] for k in range(model_html.PAGE_BODY_LINES)])
        book.blocks = [praise, quote, author, title, body]
        model_html._title_pages(book)
        self.assertEqual([b.kind for b in (praise, author, title)], ['text', 'text', 'section_header'])

    def test_a_word_that_starts_like_a_roman_number_is_no_chapter_label(self):
        lines = [line(LEFT, 300, 'Vilniaus erdvės'), line(LEFT, 400, 'Menas'), line(LEFT, 500, 'Leidykla'), line(LEFT, 600, 'Vilnius'), line(LEFT, 700, '2020'), line(LEFT, 800, 'Redaktorė')]
        book = book_model.Book('en', pages=[book_model.Page(1, 100, 100, 300, '', lines, [])])
        place, title = (book_model.Block('section_header', None, [[1, k, 'start', None]], level=1) for k in (0, 1))
        place.size, title.size = 20, 40
        notes = book_model.Block('text', None, [[1, k, 'space', None] for k in range(2, 6)])
        body = book_model.Block('text', None, [[2, k, 'space', None] for k in range(model_html.PAGE_BODY_LINES)])
        book.blocks = [place, title, notes, body]
        self.assertEqual(model_html._title_pages(book), 1)
        self.assertEqual([place.kind, title.kind], ['text', 'section_header'])

    def test_one_title_alone_before_the_body_stays(self):
        book = book_model.Book('en', pages=[])
        part = book_model.Block('section_header', None, [[1, 0, 'start', None]], level=1)
        body = book_model.Block('text', None, [[2, k, 'space', None] for k in range(model_html.PAGE_BODY_LINES)])
        book.blocks = [part, body]
        self.assertEqual(model_html._title_pages(book), 0)


class ChapterNumberOrder(unittest.TestCase):
    def heads(self, titles):
        book = book_model.Book('lt', pages=[page(1, [line(LEFT, 300, t)]) for t in titles])
        book.blocks = [book_model.Block('section_header', None, [[1 + k, 0, 'start', None]], level=1) for k in range(len(titles))]
        for p in book.pages:
            p.number = book.pages.index(p) + 1
        changed = model_labels.number_order(book)
        return changed, [p.lines[0].text for p in book.pages]

    def test_letters_between_numbers_take_the_number_of_their_place(self):
        changed, texts = self.heads(['i. KGB', '3. Ray', '4- Ink', '6. Boot', 'j. Flat', '8. Ryan', '9. Koba', 'io. Collins'])
        self.assertEqual(texts, ['1. KGB', '3. Ray', '4. Ink', '6. Boot', '7. Flat', '8. Ryan', '9. Koba', '10. Collins'])
        self.assertEqual(changed, 4)

    def test_few_numbers_change_nothing(self):
        self.assertEqual(self.heads(['i. KGB', 'j. Flat', '3. Ray']), (0, ['i. KGB', 'j. Flat', '3. Ray']))


class TitleNumbers(unittest.TestCase):
    TITLES = ['Alpha Road', 'Blue River', 'Cold Water', 'Dark Forest', 'Early Train', 'First Snow', 'Green Door', 'High Tower']

    def heads(self, numbers, tops=None, titles=TITLES):
        # A number of None leaves only the title on the first page of the chapter.
        pages = []
        for k, (number, title) in enumerate(zip(numbers, titles)):
            top = (tops or {}).get(k, 420)
            lines = [line(700, top, title, height=120, width=1000)] + prose(800, 18)
            pages.append(page(10 * k + 1, ([line(1180, 300, number, height=110, width=60)] if number else []) + lines))
            pages += [body_page(10 * k + n) for n in range(2, 11)]
        return [b[2] for b in blocks(classify(pages)) if b[0] == 'section_header']

    def numbered(self, *numbers):
        return [f'{n} {t}' if n else t for n, t in zip(numbers, self.TITLES)]

    def test_a_lost_or_misread_number_comes_from_its_neighbours(self):
        self.assertEqual(self.heads(['1', '2', None, '4', 'B', '6', '1', '8']), self.numbered(1, 2, 3, 4, 5, 6, 7, 8))
        self.assertEqual(self.heads(['1', '2', None, None, '5', '6']), self.numbered(1, 2, 3, 4, 5, 6))

    def test_a_title_without_room_for_a_number_gets_none(self):
        self.assertEqual(self.heads(['1', '2', None, '4', '5'], {2: 300}), self.numbered(1, 2, None, 4, 5))

    def test_the_order_must_have_a_place_for_the_number(self):
        for numbers in (['1', '2', None, '3', '4'], ['1', '2', None, '5', '6'], [None, '2', '3', '4', None], ['1', None, '3']):
            self.assertEqual(self.heads(numbers), self.numbered(*numbers))

    def test_a_title_with_its_own_number_or_a_short_word_stays(self):
        for title in ('3 Cold Water', 'III. Cold Water', 'Chapter 3', '1984 in Town'):
            titles = [*self.TITLES[:2], title, *self.TITLES[3:5]]
            self.assertEqual(self.heads(['1', '2', None, '4', '5'], titles=titles)[2], title)
        self.assertEqual(self.heads(['1', '2', 'Eve', '4', '5'])[2], 'Eve Cold Water')

    def test_a_number_from_the_order_has_the_mark_of_the_book(self):
        self.assertEqual(self.heads(['1.', '2.', None, '4.', 'B', '6.']), [f'{k + 1}. {t}' for k, t in enumerate(self.TITLES[:6])])

    def chapter(self, number, title, *marks):
        pages = [body_page(n) for n in range(1, 60)]
        pages[49] = page(50, [*marks, number, title] + prose(800, 18))
        book = classify(pages)
        return [b[2] for b in blocks(book) if b[0] == 'section_header'], [ln.text for p in book.pages for ln in p.lines if ln.role == 'marks']

    def test_a_stray_mark_beside_the_number_goes(self):
        title = line(700, 420, 'GREEN DOOR', height=120, width=1000)
        self.assertEqual(self.chapter(line(1180, 385, '41', height=40, width=60), title, line(500, 385, 'v', height=40, width=60)), (['41 GREEN DOOR'], ['v']))

    def test_text_beside_the_number_stays(self):
        title = line(700, 420, 'GREEN DOOR', height=120, width=1000)
        for text, left in (('1941-1944', 500), ('A', 1270), ('a', 1270), ('第', 500)):
            self.assertEqual(self.chapter(line(1180, 300, '5', height=110, width=60), title, line(left, 300, text, height=110, width=60))[1], [])

    def test_a_number_above_the_count_of_the_pages_is_a_page_number(self):
        title = line(700, 420, 'GREEN DOOR', height=120, width=1000)
        self.assertEqual(self.chapter(line(1180, 385, '87', height=40, width=60), title)[0], [])

    def test_a_number_above_a_caption_at_the_foot_is_no_chapter(self):
        lines = [line(1180, 2900, '70', height=40, width=60), line(700, 2960, 'The square of the town', height=120, width=1000)]
        self.assertEqual([b[2] for b in blocks(classify([body_page(1), page(2, lines), body_page(3)])) if b[2].startswith('70') and b[0] == 'section_header'], [])

    def test_a_title_that_fills_the_line_joins_its_number(self):
        title = line(LEFT, 420, 'THE BLUE RIVER AND THE GREEN DOOR', height=120, width=RIGHT - LEFT)
        self.assertEqual(self.chapter(line((LEFT + RIGHT) // 2 - 30, 300, '5', height=110, width=60), title)[0], ['5 THE BLUE RIVER AND THE GREEN DOOR'])


class ChapterLabels(unittest.TestCase):
    def test_label_and_title_make_one_heading(self):
        lines = [line(1000, 600, '1 SKYRIUS', height=30, width=300), line(700, 720, 'Kodėl mes einame', height=80, width=1000)]
        lines += prose(1200, 10)
        book = classify([body_page(1), page(2, lines), body_page(3), body_page(4)])
        heads = [b for b in blocks(book) if b[0] == 'section_header']
        self.assertEqual(heads, [('section_header', 1, '1 SKYRIUS Kodėl mes einame')])

    def test_label_of_the_book_that_repeats_as_a_running_head_stays(self):
        # The label stands lower on the first page of its chapter than the running head with the same text on the next pages.
        pages = []
        for n in range(1, 13):
            label = f'{(n - 1) // 4 + 1}-A SAVAITĖ'
            if n % 4 == 1:
                p = page(n, [line(1000, 300, label, width=400), line(900, 400, 'MANO KNYGA', height=60, width=600)] + prose(700, 20))
            else:
                p = page(n, [line(1000, 120, label, width=400)] + prose(300, 24))
            pages.append(p)
        book = classify(pages)
        self.assertEqual([b[2] for b in blocks(book) if b[0] == 'section_header'], [f'{k}-A SAVAITĖ MANO KNYGA' for k in (1, 2, 3)])
        self.assertEqual(sum(ln.role == 'running_head' for p in book.pages for ln in p.lines), 9)

    def label_heads(self, labels):
        pages = []
        for k, label in enumerate(labels):
            pages.append(page(10 * k + 1, [line(1000, 300, label, width=400), line(900, 400, 'MANO KNYGA', height=60, width=600)] + prose(700, 20)))
            pages += [body_page(10 * k + n) for n in range(2, 11)]
        return [b[2].replace(' MANO KNYGA', '') for b in blocks(classify(pages)) if b[0] == 'section_header']

    def test_old_style_figures_of_labels_follow_their_order(self):
        self.assertEqual(self.label_heads(['9-A SAVAITĖ', 'IO-A SAVAITĖ', 'II-A SAVAITĖ', 'I 2-A SAVAITĖ', 'I3-IA SAVAITĖ', 'VX-A SAVAITĖ', 'IS-A SAVAITĖ', '16-A SAVAITĖ']),
                         [f'{n}-{"IA" if n == 13 else "A"} SAVAITĖ' for n in range(9, 17)])

    def test_roman_numbers_of_labels_stay(self):
        labels = ['I SKYRIUS', 'II SKYRIUS', 'III SKYRIUS', 'IV SKYRIUS']
        self.assertEqual(self.label_heads(labels), labels)
        labels = ['I SKYRIUS', 'II SKYRIUS', 'III SKYRIUS'] + [f'{n} SKYRIUS' for n in range(1, 5)]
        self.assertEqual(self.label_heads(labels), labels)

    def test_label_with_a_number_that_nobody_can_read_stays(self):
        for first in (['L-A SAVAITĖ'], ['V-A SAVAITĖ', '1-A SAVAITĖ']):
            labels = first + [f'{n}-A SAVAITĖ' for n in range(2, 6)]
            self.assertEqual(self.label_heads(labels), labels)

    def test_parts_and_chapters_have_their_own_order(self):
        labels = ['1 SKYRIUS', '2 SKYRIUS', '1 DALIS', '3 SKYRIUS', '2 DALIS', '5 SKYRIUS', '6 SKYRIUS', '3 DALIS', '7 SKYRIUS']
        self.assertEqual(self.label_heads(labels), labels)

    def test_running_heads_lower_on_one_side_still_go(self):
        pages = [page(n, [line(1000, 120 + 120 * (n % 2), 'The Old Mill', height=30, width=400)] + prose(420, 22)) for n in range(1, 13)]
        self.assertEqual({p.lines[0].role for p in classify(pages).pages}, {'running_head'})

    def test_number_alone_is_not_a_label(self):
        self.assertIsNone(model_labels.CHAPTER_LABEL.fullmatch('12'))
        self.assertIsNone(model_labels.CHAPTER_LABEL.fullmatch('Vilnius'))
        self.assertIsNotNone(model_labels.CHAPTER_LABEL.fullmatch('IV'))
        self.assertIsNotNone(model_labels.CHAPTER_LABEL.fullmatch('4 skyrius.'))


def lowered_page(number, lower=False):
    # A chapter without a title starts lower on its page, with a capital letter unless the test wants a sentence that goes on.
    p = body_page(number, top=1000)
    if not lower:
        first = p.lines[0]
        first.text = first.text[:1].upper() + first.text[1:]
        first.words[0].text = first.words[0].text[:1].upper() + first.words[0].text[1:]
    return p


def chapter_pages(book):
    return [b.lines[0][0] for b in book.blocks if b.chapter]


class OrdinalLabels(unittest.TestCase):
    def book(self, labels, lang='lt', top=300, gap=PITCH, heads=()):
        # Each chapter has two pages, and its label is a line of the body type right above the text.
        pages = []
        for k, texts in enumerate(labels):
            first = prose(top + gap, 20, first=k)
            parts = [line(900 + 420 * i, top, text, width=400) for i, text in enumerate(texts if isinstance(texts, tuple) else (texts,))]
            pages += [page(2 * k + 1, parts + first), body_page(2 * k + 2)]
        for n, text in heads:
            pages[n - 1].lines.insert(0, line(900, 120, text, height=30, width=400))
            pages[n - 1].lines[0].role = 'running_head'
        book = book_model.Book(lang, pages=pages)
        return book

    def heads(self, labels, **more):
        book = self.book(labels, **more)
        model_html.classify(book, Log())
        return [(level, text) for kind, level, text in blocks(book) if kind == 'section_header']

    def test_the_order_repairs_misread_ordinals(self):
        labels = ['PIRMAS SKYRIUS', 'ANTRAS SKYRIUS', 'TRECIAS SKYRIUS', 'KETVIRTAS SKYRIUS', 'PENKTAS SKYRIUS', '5E5TAS SKYRIUS', 'SEPTlNTA5 SKYRIUS', 'AŠTUNTAS SKYRIUS']
        self.assertEqual(self.heads(labels), [(1, f'{word} SKYRIUS') for word in ('PIRMAS', 'ANTRAS', 'TREČIAS', 'KETVIRTAS', 'PENKTAS', 'ŠEŠTAS', 'SEPTINTAS', 'AŠTUNTAS')])

    def test_a_feminine_label_and_small_letters_keep_their_form(self):
        self.assertEqual(self.heads(['Pirma dalis', 'Antra dalis', 'Trecia dalis', 'Ketvirta dalis']), [(1, 'Pirma dalis'), (1, 'Antra dalis'), (1, 'Trečia dalis'), (1, 'Ketvirta dalis')])

    def test_a_label_in_two_lines_of_one_row_is_one_heading(self):
        self.assertEqual(self.heads(['PIRMAS SKYRIUS', ('ANTRAS', 'SKYRIUS'), 'TREČIAS SKYRIUS', 'KETVIRTAS SKYRIUS']), [(1, f'{word} SKYRIUS') for word in ('PIRMAS', 'ANTRAS', 'TREČIAS', 'KETVIRTAS')])

    def test_numbers_of_two_words(self):
        self.assertEqual(model_labels.ORDINALS['lt'][0][20], 'dvidešimt pirmas')
        book = self.book(['DEVYNIOLIKTAS SKYRIUS', 'DVIDEŠIMTAS SKYRIUS', 'DVIDESIMT PIRMAS SKYRIUS', 'DVIDEŠIMT ANTRAS SKYRIUS'])
        ids, changed = model_labels.ordinal_labels(book)
        self.assertEqual((len(ids), changed, book.pages[4].lines[0].text), (4, 1, 'DVIDEŠIMT PIRMAS SKYRIUS'))

    def test_a_printed_ordinal_out_of_order_and_a_word_that_is_no_ordinal_stay(self):
        book = self.book(['PIRMAS SKYRIUS', 'ANTRAS SKYRIUS', 'ANTRAS SKYRIUS', 'KETVIRTAS SKYRIUS', 'NAUJAS SKYRIUS', 'PENKTAS SKYRIUS'])
        model_labels.ordinal_labels(book)
        self.assertEqual([p.lines[0].text for p in book.pages[::2]][2], 'ANTRAS SKYRIUS')
        self.assertEqual([p.lines[0].text for p in book.pages[::2]][4], 'NAUJAS SKYRIUS')

    def test_few_labels_another_language_and_running_heads_give_no_heading(self):
        labels = ['PIRMAS SKYRIUS', 'ANTRAS SKYRIUS', 'TREČIAS SKYRIUS']
        self.assertEqual(len(model_labels.ordinal_labels(self.book(labels))[0]), 3)
        self.assertEqual(model_labels.ordinal_labels(self.book(labels[:2])), (frozenset(), 0))
        self.assertEqual(model_labels.ordinal_labels(self.book(labels, lang='en')), (frozenset(), 0))
        self.assertEqual(model_labels.ordinal_labels(self.book(labels, lang=None)), (frozenset(), 0))
        self.assertEqual(model_labels.ordinal_labels(self.book(labels, heads=[(2, 'PIRMAS SKYRIUS')])), (frozenset(), 0))

    def test_an_ornament_before_the_label_stays_and_a_line_of_dialogue_is_no_label(self):
        words = ('PIRMAS', 'ANTRAS', 'TRECIAS', 'KETVIRTAS')
        self.assertEqual([text for _, text in self.heads([f'■ {word} SKYRIUS' for word in words])], [f'■ {word} SKYRIUS' for word in ('PIRMAS', 'ANTRAS', 'TREČIAS', 'KETVIRTAS')])
        book = self.book([f'— {word.capitalize()} skyrius' for word in words])
        self.assertEqual(model_labels.ordinal_labels(book), (frozenset(), 0))

    def test_labels_out_of_order_get_their_marks_but_no_heading(self):
        book = self.book([f'{word} SKYRIUS' for word in ('KETVIRTAS', 'PENKTAS', 'SESTAS', 'PIRMAS', 'SEPTINTAS', 'ANTRAS', 'TREČIAS')])
        ids, changed = model_labels.ordinal_labels(book)
        self.assertEqual((ids, changed, book.pages[4].lines[0].text), (frozenset(), 1, 'ŠEŠTAS SKYRIUS'))

    def test_printed_ordinals_above_thirty_and_similar_words_stay(self):
        labels = [f'{word.upper()} SKYRIUS' for word in model_labels.ORDINALS['lt'][0]]
        book = self.book(labels)
        ids, changed = model_labels.ordinal_labels(book)
        self.assertEqual((len(labels), len(ids), changed), (99, 99, 0))
        book = self.book(['Pirmas vaikas', 'Antras vaikas', 'Trečias vaikas', 'Ketvirtis vaikas', 'Penktas vaikas'])
        self.assertEqual(model_labels.ordinal_labels(book)[1], 0)
        labels = ['DEVYNIASDEŠIMT AŠTUNTAS SKYRIUS', 'DEVYNIASDEŠIMT DEVINTAS SKYRIUS', 'ŠIMTASIS SKYRIUS', 'ŠIMTAS PIRMAS SKYRIUS', 'ŠIMTAS ANTRAS SKYRIUS', 'PIRMAS SKYRIUS']
        self.assertEqual(model_labels.ordinal_labels(self.book(labels))[1], 0)

    def test_sentences_are_no_labels_but_capitals_can_have_a_full_stop(self):
        self.assertEqual(model_labels.ordinal_labels(self.book(['Pirmas brolis.', 'Antras brolis.', 'Trečias brolis.'])), (frozenset(), 0))
        self.assertEqual(len(model_labels.ordinal_labels(self.book(['PIRMAS SKYRIUS.', 'ANTRAS SKYRIUS.', 'TREČIAS SKYRIUS.']))[0]), 3)

    def test_labels_of_two_columns_in_one_row_keep_all_their_words(self):
        book = self.book([(word, 'SKYRIUS', word, 'SKYRIUS') for word in ('PIRMAS', 'ANTRAS', 'TREČIAS')])
        model_labels.ordinal_labels(book)
        self.assertEqual([ln.text for ln in book.pages[2].lines if ln.role == 'text'][:2], ['ANTRAS SKYRIUS'] * 2)

    def test_a_phrase_with_other_marks_stays(self):
        for labels in (['Pirmą kartą', 'Antrą kartą', 'Trečią kartą', 'Ketvirtą kartą'], ['Pirma karta', 'Pirmą kartą', 'Pirma karta', 'Pirma karta']):
            book = self.book(labels)
            self.assertEqual(model_labels.ordinal_labels(book), (frozenset(), 0))
            self.assertEqual([p.lines[0].text for p in book.pages[::2]], labels)

    def test_a_list_of_the_chapters_and_a_line_of_a_paragraph_are_no_headings(self):
        words = ('PIRMAS', 'ANTRAS', 'TRECIAS', 'KETVIRTAS')
        book = self.book([f'{word} SKYRIUS' for word in words])
        contents = page(9, [line(900, 300 + 2 * k * PITCH, f'{word} SKYRIUS', width=400) for k, word in enumerate(words)])
        book.pages.append(contents)
        ids, _ = model_labels.ordinal_labels(book)
        self.assertEqual(len(ids), 4)
        self.assertFalse(ids & {id(ln) for ln in contents.lines})
        self.assertEqual(contents.lines[2].text, 'TREČIAS SKYRIUS')
        for p in book.pages[:8:2]:
            p.lines.insert(0, line(LEFT, 300 - PITCH, 'the river ran past the old mill', width=RIGHT - LEFT))
        self.assertEqual(model_labels.ordinal_labels(book)[0], frozenset())


class ChapterStarts(unittest.TestCase):
    def test_lowered_starts_of_one_drop_start_chapters(self):
        book = classify([lowered_page(n) if n in (4, 7, 10) else body_page(n) for n in range(1, 13)])
        self.assertEqual(chapter_pages(book), [4, 7, 10])
        self.assertIn('<p id="page_4" class="chapter"', model_writer.write_html(book))

    def test_texts_of_two_pages_that_each_start_a_little_lower(self):
        # Each second page is lowered, so half of the pages of the book have the lower place.
        def pages(lower):
            out = []
            for n in range(1, 31):
                p = lowered_page(n, lower=n in lower) if n % 2 == 0 else body_page(n)
                for ln in p.lines if n % 2 == 0 else ():
                    ln.box = (ln.box[0], ln.box[1] - 1000 + 300 + HEIGHT // 10, *ln.box[2:])
                out.append(p)
            return out
        self.assertEqual(chapter_pages(classify(pages(()))), list(range(2, 30, 2)))
        # When the scan moved the left pages down, many of them go on inside a sentence.
        self.assertEqual(chapter_pages(classify(pages(range(4, 30, 8)))), [])

    def test_more_lowered_than_high_pages_are_no_chapters(self):
        # The scan can move most pages down, and then half of them go on inside a sentence.
        book = classify([body_page(n) if n % 5 < 2 else lowered_page(n, lower=n % 2 == 0) for n in range(1, 41)])
        self.assertEqual(chapter_pages(book), [])

    def test_two_lowered_pages_are_no_chapters(self):
        # A front page and an end page can have the same drop by chance.
        book = classify([lowered_page(n) if n in (2, 12) else body_page(n) for n in range(1, 13)])
        self.assertEqual(chapter_pages(book), [])

    def test_sentence_that_goes_on_is_no_chapter(self):
        book = classify([lowered_page(n, lower=n == 9) if n in (4, 7, 9) else body_page(n) for n in range(1, 13)])
        self.assertEqual(chapter_pages(book), [4, 7])

    def test_full_line_without_a_sentence_end_goes_on(self):
        pages = [lowered_page(n) if n in (4, 7, 10) else body_page(n) for n in range(1, 13)]
        last = pages[5].lines[-1]
        last.text = last.text.rstrip('.')
        last.box = (LEFT, last.box[1], RIGHT - LEFT, last.box[3])
        self.assertEqual(chapter_pages(classify(pages)), [4, 10])

    def test_title_on_the_page_before_starts_the_chapter(self):
        # A part title alone on its page already starts the chapter, so the lowered text after it gets no second break.
        title = page(6, [line(900, 1500, 'Second Part', 90, 700)])
        pages = [title if n == 6 else lowered_page(n) if n in (4, 7, 10) else body_page(n) for n in range(1, 13)]
        self.assertEqual(chapter_pages(classify(pages)), [4, 10])

    def test_second_column_of_a_chapter_page_is_no_chapter(self):
        # The first line of each column starts a part, but only the first part of the page starts the chapter.
        pages = [lowered_page(n) if n in (4, 7, 10) else body_page(n) for n in range(1, 13)]
        mid = (LEFT + RIGHT) // 2
        for ln in pages[3].lines:
            ln.box = (ln.box[0], ln.box[1], mid - 60 - LEFT, ln.box[3])
        right = [line(mid + 60, ln.box[1], ('The ' if k == 0 else '') + ln.text, width=RIGHT - mid - 60) for k, ln in enumerate(pages[3].lines)]
        pages[3].lines[-1].text += '.'
        pages[3].lines += right
        self.assertEqual(chapter_pages(classify(pages)), [4, 7, 10])

    def test_contents_entry_has_the_first_words(self):
        from calibre_plugins.pdf_ocr.repair import structure
        self.assertEqual(structure._opening('<b>Lėktuve</b> mano kaimynas buvo toks aukštas, kad niekaip'), 'Lėktuve mano kaimynas buvo toks aukštas…')


def marked_book(reads):
    # Each chapter page has a large mark above its text, as the second read of the band above the text gives it.
    pages = []
    for k, text in enumerate(reads):
        p = body_page(10 * k + 1, top=1000)
        mark = line(1200, 700, text, 150, 80)
        mark.role = 'chapter_mark'
        p.lines.insert(0, mark)
        pages.append(p)
    return pages


def section_pages(numbers, top=300, role='text'):
    # A page for each number, with the number alone in the middle between two paragraphs, and a page of text after it.
    pages = []
    for k, n in enumerate(numbers):
        mark = line(1205, top + 11 * PITCH, str(n), width=70)
        mark.role = role
        pages += [page(3 * k + 1, prose(top, 8) + [mark] + prose(top + 14 * PITCH, 8, first=5)), body_page(3 * k + 2), body_page(3 * k + 3)]
    return pages


class LayerWords(unittest.TestCase):
    def repaired(self, text, layer_route=True):
        from unittest import mock
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = set('į jį ją jos jis ji ir pažvelgė žiūrėjo plaukus namus o ne jo su per lig irą'.split())
        fixer = types.SimpleNamespace(recognized=lambda w: w.lower() in known, suggest=lambda w: [], valid=lambda w: w.lower() in known)
        # The merged word is in the layer too, as in each book of the text layer route.
        with mock.patch.object(word_repair, 'text_layer', return_value=re.sub('<[^>]+>', ' ', text)):
            return word_repair._repair_words(f'<html><body>{text}</body></html>', 'book.pdf', fixer, set(), layer_route)[0]

    def test_a_merged_word_of_the_layer_splits_when_the_book_has_the_pair_more_often(self):
        often = '<p>' + 'jis žiūrėjo į jį ir į jį ' * 10 + '</p>'
        self.assertIn('pažvelgė į jį.', self.repaired(often + '<p>ji pažvelgė įjį.</p>' * 5))
        self.assertIn('pažvelgė į jį.', self.repaired(often + '<p>ji pažvelgė įjį.</p>' * 30))
        self.assertIn('pažvelgė įjį.', self.repaired(often + '<p>ji pažvelgė įjį.</p>' * 70))
        self.assertIn('pažvelgė įjį.', self.repaired(often + '<p>ji pažvelgė įjį.</p>' * 5, layer_route=False))

    def test_the_end_of_an_ordinal_can_be_repaired_but_not_split(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        self.assertEqual(word_repair._change_words('<body><p>20-mctis</p></body>', lambda *_: {0: 'metis'})[0], '<body><p>20-metis</p></body>')
        self.assertEqual(word_repair._change_words('<body><p>45-ojo</p></body>', lambda *_: {0: 'o jo'})[0], '<body><p>45-ojo</p></body>')

    def test_an_ordinal_a_foreign_word_and_a_rare_word_do_not_split(self):
        often = '<p>' + 'jis o ne o jo su per lig namus ' * 10 + '</p>'
        for text in ('45-ojo namus', 'jis one jo', 'jis is one of', 'jis ligjo namus', 'jis Ligjis namus ' + 'Ligjis ' * 3):
            self.assertIn(text, self.repaired(often + f'<p>{text}</p>'), text)
        self.assertIn('namus irą jis namus', self.repaired('<p>' + 'irą jis namus ' * 10 + '</p><p>namus irąjis namus</p>'))

    def test_a_lost_space_after_a_comma_comes_back_between_two_words(self):
        self.assertIn('plaukus, ji', self.repaired('<p>žiūrėjo plaukus,ji ir</p>'))
        for text in ('<p>į,ji</p>', '<p>plaukus,xyz</p>', '<p>12,ji</p>', '<p>www.plaukus,ji.lt</p>', '<p title="plaukus,ji">ir</p>'):
            self.assertIn(text, self.repaired(text), text)


class Plays(unittest.TestCase):
    NAMES = ('ANNA', 'THE OLD MAN', 'Peter', 'Maria', 'John')

    def play(self, verse, names=NAMES):
        pages = []
        for n in range(1, 11):
            lines, y = [], 300
            for k in range(5):
                speech = prose(y + PITCH, 4, first=n + k) if not verse else [
                    line(LEFT, y + (1 + j) * PITCH, f'{WORDS[(n + k + 7 * j) % len(WORDS)].capitalize()} ' + ' '.join(WORDS[(3 * n + 5 * j + i) % len(WORDS)] for i in range(4)) + '.' * (j == 3), width=700 + 40 * j) for j in range(4)]
                lines += [line(LEFT, y, names[(n + k) % len(names)], width=300)] + speech
                y += 5 * PITCH
            pages.append(page(n, lines))
        return classify(pages)

    def test_each_speaker_starts_a_block(self):
        for verse in (False, True):
            texts = [text for kind, _, text in blocks(self.play(verse)) if kind in ('text', 'verse')]
            self.assertEqual(sum(text.startswith(self.NAMES) for text in texts), 50, verse)
            self.assertFalse([text for text in texts if any(f' {name}' in text for name in self.NAMES)], verse)

    def speakers(self, *texts):
        lines = [types.SimpleNamespace(text=t, words=len(t.split()), line=object()) for t in texts]
        found = model_html._speakers(lines)
        return [ln.text for ln in lines if id(ln.line) in found]

    def capital_play(self, names, speeches):
        pages, k = [], 0
        for n in range(1, 21):
            rows, top = [], 200
            for _ in range(speeches):
                rows.append(line(LEFT + 60, top, names[k % len(names)], height=22, width=200))
                rows += prose(top + 1.5 * PITCH, 3, first=k)
                top, k = top + 6 * PITCH, k + 1
            pages.append(page(n, rows))
        return pages

    def test_a_play_of_two_persons_keeps_the_names_at_the_page_top(self):
        for names in (('ANNA', 'PETER'), ('ANNA', 'PETER', 'MARIA')):
            found = blocks(classify(self.capital_play(names, 5)))
            self.assertEqual(sum(text in names for kind, _, text in found if kind == 'text'), 100, names)
            self.assertFalse([text for kind, _, text in found if kind == 'section_header'], names)

    def test_the_title_of_a_play_stays_a_running_head_when_a_person_has_that_name(self):
        pages = self.capital_play(('ANNA', 'PETER', 'MARIA'), 5)
        for p in pages:
            p.lines.insert(0, line(1000, 60, 'ANNA', height=22, width=200))
        book = classify(pages)
        self.assertEqual({p.lines[0].role for p in book.pages}, {'running_head'})
        self.assertFalse([ln for p in book.pages for ln in p.lines[1:] if ln.role != 'text'])

    def test_a_scene_title_is_a_heading_and_a_note_below_a_name_stays_a_note(self):
        pages = self.capital_play(('ANNA', 'PETER'), 3)
        for n, p in enumerate(pages):
            p.lines.append(line(900, 1500, 'SCENE ' + 'I' * (n % 3 + 1), height=52, width=400))
            p.lines += prose(1700, 4)
        pages[4].lines += [line(LEFT, 2200, 'ANNA', height=22, width=200), line(LEFT, 2300, '1. The mill burned down in the summer.', height=26)]
        found = blocks(classify(pages))
        self.assertEqual(sum(text.startswith('SCENE') for kind, _, text in found if kind == 'section_header'), 20)
        self.assertIn('1. The mill burned down in the summer.', [text for kind, _, text in found if kind == 'footnote'])

    def test_a_subheading_once_on_each_page_is_no_speaker(self):
        self.assertEqual(model_furniture.play_names(book_model.Book('en', pages=self.capital_play(('INGREDIENTS', 'METHOD'), 2))), frozenset())

    def test_few_repeated_lines_are_no_speakers(self):
        four = [t for name in ('Anna', 'Peter', 'Maria', 'John') * 10 for t in (name, 'The river ran past the mill.')]
        self.assertEqual(self.speakers(*four), [])
        five = four + ['Thomas', 'The river ran past the mill.'] * 5
        self.assertEqual(len(self.speakers(*five)), 45)
        self.assertEqual(self.speakers(*five, *['the river ran past the mill.'] * 2000), [])

    def test_refrain_and_name_at_the_end_of_a_sentence_are_no_speakers(self):
        speeches = [t for name in ('Anna', 'Peter', 'Maria', 'John', 'Thomas') * 10 for t in (name, 'The river ran past the mill.')]
        self.assertEqual(len(self.speakers(*speeches, 'and the wind came cold over', 'Anna.', 'Peter', 'The end.')), 51)
        song = [t for name in ('Oh my heart', 'Blow you wind', 'Sing with me', 'Down the hill', 'Row my boat') * 10 for t in ('The river ran past the mill', name)]
        self.assertEqual(self.speakers(*song), [])

    def test_number_at_the_end_of_a_cut_row_stays_in_its_sentence(self):
        row = [line(LEFT, 300 + 6 * PITCH, 'The river ran past the old mill on', width=1200), line(RIGHT - 300, 300 + 6 * PITCH, 'May 5,', width=300)]
        lines = prose(300, 6, last_full=True) + row + [line(LEFT, 300 + 7 * PITCH, 'Peter came home and the boys watched it from the', width=RIGHT - LEFT)] + prose(300 + 8 * PITCH, 8, first=4)
        self.assertNotIn('May 5,', [text for _, _, text in blocks(classify([page(1, lines)] + [body_page(n) for n in range(2, 6)]))])

    def test_date_of_a_letter_at_the_right_edge_is_a_paragraph(self):
        lines = prose(300, 6) + [line(RIGHT - 400, 300 + 7 * PITCH, 'Gegužės 5 d.', width=400), line(LEFT + 60, 300 + 8 * PITCH, 'The river ran past the old mill and the boys watched', width=RIGHT - LEFT - 60)] + prose(300 + 9 * PITCH, 8, first=4)
        self.assertIn('Gegužės 5 d.', [text for _, _, text in blocks(classify([page(1, lines)] + [body_page(n) for n in range(2, 6)]))])


class SectionNumbers(unittest.TestCase):
    def heads(self, pages):
        return [text for kind, level, text in blocks(classify(pages)) if kind == 'section_header']

    def test_numbers_in_order_are_chapter_titles(self):
        self.assertEqual(self.heads(section_pages([1, 2, 3, 5])), ['1', '2', '3', '5'])

    def test_misread_number_takes_the_number_of_its_place(self):
        self.assertEqual(self.heads(section_pages([9, 10, 1, 12, 13])), ['9', '10', '11', '12', '13'])

    def test_two_numbers_or_numbers_out_of_order_stay_text(self):
        self.assertEqual(self.heads(section_pages([1, 2])), [])
        self.assertEqual(self.heads(section_pages([7, 4, 1])), [])

    def test_number_with_no_empty_line_above_stays_text(self):
        pages = section_pages([1, 2, 3])
        for p in pages[::3]:
            x, y, w, h = p.lines[8].box
            p.lines[8].box = (x, 300 + 8 * PITCH, w, h)
        self.assertEqual(self.heads(pages), [])

    def test_second_read_out_of_order_is_a_mark(self):
        pages = section_pages([1, 2, 77, 3], role='section_mark')
        self.assertEqual(self.heads(pages), ['1', '2', '3'])
        self.assertEqual([p.lines[8].role for p in pages[::3]], ['text', 'text', 'marks', 'text'])

    def test_each_part_can_start_again_at_one(self):
        self.assertEqual(self.heads(section_pages([1, 2, 3, 4, 1, 2, 3])), ['1', '2', '3', '4', '1', '2', '3'])

    def test_part_with_more_chapters_than_the_part_before_keeps_its_first_numbers(self):
        self.assertEqual(self.heads(section_pages([1, 2, 3, 1, 2, 3, 4, 5])), ['1', '2', '3', '1', '2', '3', '4', '5'])

    def test_roman_numbers_in_order_are_chapter_titles(self):
        self.assertEqual(self.heads(section_pages(['I', 'II', 'III', 'IV.', 'I', 'II', 'III'])), ['I', 'II', 'III', 'IV', 'I', 'II', 'III'])

    def test_misread_roman_number_takes_its_place(self):
        self.assertEqual(self.heads(section_pages(['l', 'II', '11', 'IV', 'Vv', 'VI'])), ['I', 'II', 'III', 'IV', 'V', 'VI'])

    def test_roman_number_in_small_letters_among_capitals_gets_capitals(self):
        self.assertEqual(self.heads(section_pages(['I', 'II', 'iii', 'IV'])), ['I', 'II', 'III', 'IV'])

    def test_numbers_of_the_sections_in_one_chapter_start_no_page(self):
        def levels(chapters):
            pages = section_pages(['I', 'II', 'III'])
            for n in range(chapters):
                pages += [page(12 + 20 * n, [line(900, 300, f'The {("Old", "New", "Red", "Low", "Big")[n]} Mill', height=60, width=600)] + prose(500, 20)), body_page(13 + 20 * n)]
            pages.insert(0, page(0, [line(900, 300, 'The First Mill', height=60, width=600)] + prose(500, 20)))
            return [level for kind, level, text in blocks(classify(pages)) if kind == 'section_header' and text in ('I', 'II', 'III')]
        self.assertEqual(levels(5), [2, 2, 2])
        self.assertEqual(levels(0), [1, 1, 1])

    def parts(self, *rows):
        pages = []
        for k, numbers in enumerate(rows):
            pages.append(page(0, [line(900, 300, f'The {("Old", "New", "Red", "Low")[k]} Mill', height=60, width=600)] + prose(500, 20)))
            pages += section_pages(numbers)
        for n, p in enumerate(pages, 1):
            p.number = n
        book = classify(pages)
        return [(b.level, b.in_part) for b in book.blocks if b.kind == 'section_header'], model_writer.write_html(book)

    def test_numbers_that_start_again_below_the_titles_are_the_chapters_of_the_parts(self):
        levels, text = self.parts(['1', '2', '3'], ['1', '2', '3', '4'])
        self.assertEqual(levels, [(1, False)] + [(2, True)] * 3 + [(1, False)] + [(2, True)] * 4)
        self.assertEqual((text.count('<h2 class="chapter"'), text.count('<h3 class="chapter"')), (2, 7))
        self.assertEqual({level for level, _ in self.parts(['3', '4', '5'], ['3', '4', '5', '6'], ['4', '5', '6'])[0]}, {1, 2})

    def test_a_row_without_a_title_and_a_short_row_get_the_level_of_the_others(self):
        pages = section_pages(['1', '2', '3'])
        for numbers in (['1', '2', '3', '4'], ['1', '2', '3']):
            pages += [page(0, [line(900, 300, f'The {len(numbers)} Mill', height=60, width=600)] + prose(500, 20))] + section_pages(numbers)
        for n, p in enumerate(pages, 1):
            p.number = n
        self.assertEqual({b.level for b in classify(pages).blocks if b.in_part or len(b.lines) == 1 and b.kind == 'section_header' and b.level == 2}, {2})
        self.assertEqual(sum(b.in_part for b in classify(pages).blocks), 10)

    def authors(self, sizes, rows, extra=()):
        # Authors in a type a little larger than the body, each on a new page, with the numbers of the sections below them.
        pages = []
        for k, (size, numbers) in enumerate(zip(sizes, rows)):
            pages += [page(0, [line(LEFT, 300, ('ANNA BAKER', 'JOHN MILLER', 'PETER COOPER', 'MARIA WELLS')[k], height=size, width=500, style='b')] + prose(500, 20))]
            pages += section_pages(numbers) if numbers else [body_page(0)]
        for n, p in enumerate(pages, 1):
            p.number = n
        book = classify(pages)
        lines = book.lines_by_page()
        return {lines[b.lines[0][0]][b.lines[0][1]].text + f' {b.lines[0][0]}': b.level for b in book.blocks if b.kind == 'section_header'}

    def test_titles_of_one_type_above_numbers_that_start_again_are_the_chapters(self):
        rows = (['1', '2', '3', '4'], ['1', '2', '3'], None, ['1', '2', '3', '4'])
        levels = self.authors([46] * 4, rows)
        self.assertEqual({level for text, level in levels.items() if text[0].isalpha()}, {1}, levels)
        self.assertEqual({level for text, level in levels.items() if text[0].isdigit()}, {2}, levels)

    def test_small_type_with_a_bold_font_is_no_bold_text(self):
        def book(small):
            notes = [line(LEFT, 300 + 50 * k, 'The river ran past the old mill.', height=30, width=900, style=small) for k in range(12)]
            words = [line(LEFT, 1500, 'THE MILLER', height=30, width=300, style='b'), line(LEFT, 1800, 'The river', width=300, style='b'), line(LEFT, 2100, 'Printed by the river', height=30, width=400, style='b')]
            made = classify([body_page(1), body_page(2), page(3, notes + words), body_page(4)])
            return [''.join(sorted({w.style for w in ln.words})) for ln in made.pages[2].lines]
        self.assertEqual(book('b'), [''] * 12 + ['b', 'b', ''])
        # In small type that is mostly not bold, the bold words are real.
        self.assertEqual(book(''), [''] * 12 + ['b', 'b', 'b'])

    def test_real_bold_type_stays_bold(self):
        # Subheadings in small type stand alone, and a bold page in the body type is not small.
        titles = [line(LEFT, 300 + 400 * k, 'The names of the old river', height=36, width=700, style='b') for k in range(7)]
        texts = [ln for k in range(6) for ln in prose(400 + 400 * k, 4, first=k)]
        full = page(4, [line(LEFT, 300 + 50 * k, 'The river ran past the old mill.', height=LINE - 2, width=900, style='b') for k in range(12)])
        made = classify([body_page(1), page(2, sorted(titles + texts, key=lambda ln: ln.box[1])), page(3, sorted(titles[:6] + texts, key=lambda ln: ln.box[1])), full, body_page(5)])
        self.assertEqual(sum(w.style == 'b' for p in made.pages for ln in p.lines for w in ln.words), 13 * 6 + 12 * 7)

    def test_bold_lines_of_the_imprint_are_no_chapters(self):
        bold = lambda y, text: line(LEFT, y, text, height=19, width=400, style='b')
        small = [line(LEFT, 380 + 500 * k + 40 * j, 'the paper and the print of the book', height=26, width=600) for k in range(3) for j in range(1, 4)]
        imprint = page(1, sorted([bold(300 + 500 * k, text) for k, text in enumerate(('The Editors', 'Print House', 'Second Edition'))] + small + [line(LEFT, 1900, 'The paper of this book comes from an old mill near the river.', width=1200)], key=lambda ln: ln.box[1]))
        book = classify([imprint, page(2, [line(900, 300, 'The Old Mill', height=60, width=600)] + prose(500, 20))] + [body_page(n) for n in range(3, 8)])
        self.assertEqual([(kind, text) for kind, _, text in blocks(book) if kind == 'section_header'], [('section_header', 'The Old Mill')])

    def test_a_title_that_starts_like_a_number_ends_the_sections(self):
        for title, level in (('I came home', 1), ('12 Angry Men', 1), ('4 The Letter', 2)):
            pages = []
            for name, numbers in (('ANNA BAKER', '123'), ('JOHN MILLER', '123')):
                pages += [page(0, [line(LEFT, 300, name, height=46, width=500, style='b')] + prose(500, 20))] + section_pages(numbers)
            pages += [page(0, [line(LEFT, 300, title, height=60, width=600)] + prose(500, 20)), body_page(0)]
            for n, p in enumerate(pages, 1):
                p.number = n
            book = classify(pages)
            self.assertEqual([lv for kind, lv, text in blocks(book) if kind == 'section_header' and title in text], [level], blocks(book))

    def test_a_preface_in_small_type_and_a_label_in_capitals_stay(self):
        preface = page(2, [line(LEFT, 300, 'Preface', height=60, width=300)] + prose(500, 20, height=28))
        title = page(1, [line(900, 800, 'The Old Mill', height=90, width=700), line(900, 1100, 'a novel', width=200)])
        label = page(3, [line(LEFT, 300, 'CHAPTER I', height=29, width=300, style='b')] + prose(500, 4))
        part = page(4, [line(900, 800, 'Part One', height=29, width=300, style='b')])
        for first in ([title, preface, label], [title, page(2, []), page(3, []), part]):
            book = classify(first + [body_page(n) for n in range(len(first) + 1, 11)])
            heads = [text for kind, _, text in blocks(book) if kind == 'section_header']
            self.assertTrue({'The Old Mill'} | ({'Part One'} if part in first else {'Preface', 'CHAPTER I'}) <= set(heads), heads)

    def test_numbers_that_go_on_below_the_titles_stay_chapters(self):
        for rows in ((['1', '2', '3'], ['4', '5', '6']), (['1', '2', '3', '4', '5'],), (['1', '2', '3', '4', '5'], ['3', '4', '5'])):
            self.assertEqual({level for level, _ in self.parts(*rows)[0]}, {1}, rows)

    def test_a_number_with_a_small_gap_above_it_takes_its_place_in_the_row(self):
        for near, heads in (({3: '4'}, 6), ({3: '7'}, 5), ({5: '6'}, 5)):
            pages = []
            for k in range(6):
                gap = 1.5 * PITCH if k in near else 2 * PITCH
                pages += [page(3 * k + 1, prose(300, 8) + [line(LEFT, 300 + 7 * PITCH + gap, near.get(k, str(k + 1)), width=30)] + prose(300 + 9 * PITCH + gap, 8, first=5)), body_page(3 * k + 2), body_page(3 * k + 3)]
            self.assertEqual(len(self.heads(pages)), heads, near)

    def test_numbers_with_section_titles_between_them_stay_chapters(self):
        pages = [page(0, [line(900, 300, 'The First Mill', height=60, width=600)] + prose(500, 20))] + section_pages(['1', '2', '3'])
        for k, p in enumerate(pages[2::3]):
            p.lines = [line(900, 300, f'The {("Old", "New", "Red")[k]} Mill', height=60, width=600)] + prose(500, 20)
        pages += [body_page(n) for n in range(10, 90)]
        self.assertEqual([level for kind, level, text in blocks(classify(pages)) if kind == 'section_header' and text in ('1', '2', '3')], [1, 1, 1])

    def test_misread_one_does_not_start_a_part(self):
        for numbers in ([1, 1, 3, 4, 5], [1, 2, 1, 4, 5], [1, 2, 3, 1, 4, 5]):
            self.assertEqual([h for h in self.heads(section_pages(numbers)) if h != '1'], ['2', '3', '4', '5'])

    def test_misread_large_number_does_not_cut_a_row(self):
        for numbers in ([1, 2, 3, 4, 8, 6, 7, 8, 9], [1, 2, 8, 4, 5, 6, 7], [1, 2, 18, 3, 4, 5, 6, 7], [1, 2, 2, 3, 4, 5, 6]):
            heads = self.heads(section_pages(numbers))
            self.assertLessEqual({str(n) for n in range(1, numbers[-1] + 1)}, set(heads), numbers)

    def test_arabic_chapters_between_roman_parts_keep_their_numbers(self):
        self.assertEqual(self.heads(section_pages(['I', 8, 9, 'H', 10, 11, 12, 'III', 13, 14, 'IV', 15])),
                         ['I', '8', '9', '10', '11', '12', 'III', '13', '14', 'IV', '15'])

    def test_roman_numbers_in_small_letters_are_all_chapter_titles(self):
        self.assertEqual(self.heads(section_pages(['l', 'ii', '11', 'iv', 'v'])), ['i', 'ii', 'iii', 'iv', 'v'])

    def test_dashes_beside_a_misread_roman_number_stay(self):
        pages = section_pages(['— I —', '— II —', '— 11 —', '— IV —'])
        self.heads(pages)
        self.assertEqual([w.text for w in pages[6].lines[8].words], ['—', 'III', '—'])

    def test_last_word_of_a_paragraph_above_a_number_is_no_title(self):
        for word in ('NATO', 'BANG!', 'AMEN.'):
            pages = section_pages(['I', 'II', 'III'])
            pages[3].lines = [line(LEFT, 300, word, width=150), line(1220, 300 + 5 * PITCH, 'II', width=40)] + prose(300 + 7 * PITCH, 8)
            self.assertEqual(self.heads(pages), ['I', 'II', 'III'])

    def test_text_below_an_ornament_still_starts_a_chapter(self):
        pages = []
        for k in range(4):
            low = prose(1500, 20)
            low[0].text = 'The' + low[0].text[3:]
            pages += [page(4 * k + 1, [line(1100, 1200, 'ooo ooo!', height=60, width=280)] + low)] + [body_page(4 * k + n) for n in (2, 3, 4)]
        self.assertEqual(sum(b.chapter for b in classify(pages).blocks), 4)

    def test_code_of_the_imprint_above_a_title_leaves_the_title(self):
        code, title = line(900, 300, 'UDK 821.172-3', height=60, width=600), line(900, 380, 'The Old Mill', height=60, width=600)
        self.assertEqual(self.heads([body_page(1), page(2, [code, title] + prose(600, 20)), body_page(3)]), ['The Old Mill'])

    def test_unsure_letters_of_a_drawing_are_no_title(self):
        def heads(text, conf):
            title = line(900, 300, text, height=60, width=600)
            for w in title.words:
                w.conf = conf
            return self.heads([body_page(1), page(2, [title] + prose(500, 20)), body_page(3)])
        for text in ('TTT TSS', 'dd VMI', 'aaa S'):
            self.assertEqual(heads(text, 20.0), [], text)
        for text, conf in (('HOPE', 0.0), ('gOODBYE!', 10.0), ('The Mill', 20.0), ('VMI', 90.0), ('VMI', -1.0)):
            self.assertEqual(heads(text, conf), [text])

    def test_speck_beside_a_number_leaves_it(self):
        for numbers, texts in ((['I', '. II', '„III', 'IV.', 'V', 'VI', 'VII'], ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII']),
                               (['1', '2', '3.', '4', '5'], ['1', '2', '3', '4', '5']),
                               (['I.', 'II.', 'III', 'IV.'], ['I.', 'II.', 'III', 'IV.']),
                               (['I', 'II*', 'III', 'IV'], ['I', 'II*', 'III', 'IV'])):
            self.assertEqual(self.heads(section_pages(numbers)), texts)

    def test_speck_far_from_a_number_does_not_move_its_middle(self):
        pages = section_pages(['I', 'II', 'III', 'IV'])
        ln = pages[3].lines[8]
        x, y, w, h = ln.box
        ln.text, ln.box = '. II', (x - 300, y, w + 300, h)
        ln.words = [book_model.Word('.', (x - 300, y, 8, 8), '', 50.0), book_model.Word('II', (x, y, w, h), '', 90.0)]
        self.assertEqual(self.heads(pages), ['I', 'II', 'III', 'IV'])

    def test_marks_of_a_drawing_are_text_and_no_title(self):
        def heads(text):
            book = classify([body_page(1), page(2, [line(900, 300, text, height=60, width=600)] + prose(500, 20)), body_page(3)])
            self.assertIn(text, [t for _, _, t in blocks(book)])
            return [t for kind, _, t in blocks(book) if kind == 'section_header']
        for text in ("čfts č#'", 'ooo ooo!', '—G-C— —G-C—', '(a+b)+y=a+(b+c)', 'UDK 821.172-3', 'ISBN 978-9986-00-000-0', 'The wind ............ 285'):
            self.assertEqual(heads(text), [], text)
        for text in ('P r o l o g', 'And then......', 'Žąsys', 'KGB and NKVD', 'Vlk', 'You', 'Ch. V', 'Mr. X', 'The Old Mill', 'A K IS', '12 May 1940', 'TiMAX', 'J. R. R.', 'Smrt', 'Ἰλιάς', 'Дом', '東京物語', 'If only...', 'V—3 table'):
            self.assertEqual(heads(text), [text])

    def test_name_of_a_part_in_capitals_above_a_number_is_a_title(self):
        pages = section_pages(['I', 'II', 'III'])
        pages[0].lines = [line(1000, 300, 'SECOND BOOK', width=440), line(1220, 300 + 5 * PITCH, 'I', width=40)] + prose(300 + 7 * PITCH, 8)
        book = classify(pages)
        heads = [b for b in book.blocks if b.kind == 'section_header']
        lines = book.lines_by_page()
        self.assertEqual([(lines[b.lines[0][0]][b.lines[0][1]].text, b.page_break) for b in heads], [('SECOND BOOK', True), ('I', False), ('II', True), ('III', True)])

    def test_roman_numbers_out_of_order_stay_text(self):
        for numbers in (['I', 'II'], ['V', 'III', 'I'], ['X', 'X', 'X', 'X'], ['mill', 'river', 'wind']):
            self.assertEqual(self.heads(section_pages(numbers)), [])

    def test_two_misread_numbers_between_two_roman_numbers_stay_text(self):
        # Two reads for one free place do not show which of them is the number.
        self.assertEqual(self.heads(section_pages(['I', 'II', '11', 'Vv', 'IV', 'V'])), ['I', 'II', 'IV', 'V'])

    def test_roman_number_with_a_small_gap_below_is_a_chapter_title(self):
        pages = section_pages(['I', 'II', 'III'])
        for p in pages[::3]:
            for ln in p.lines[9:]:
                ln.box = (ln.box[0], ln.box[1] - 2 * PITCH + 20, ln.box[2], ln.box[3])
        self.assertEqual(self.heads(pages), ['I', 'II', 'III'])

    def test_roman_number_beside_the_middle_stays_text(self):
        pages = section_pages(['I', 'II', 'III'])
        for p in pages[::3]:
            p.lines[8].box = (LEFT, *p.lines[8].box[1:])
        self.assertEqual(self.heads(pages), [])

    def test_dashes_beside_a_misread_number_stay(self):
        pages = section_pages([f'— {n} —' for n in (9, 10, 1, 12, 13)])
        self.heads(pages)
        self.assertEqual([w.text for w in pages[6].lines[8].words], ['—', '11', '—'])

    def low_pages(self, numbers, low):
        # The numbers in low have a small gap below them.
        pages = section_pages(numbers)
        for k, p in enumerate(pages[::3]):
            if k in low:
                x, _, w, h = p.lines[8].box
                p.lines[8].box = (x, 300 + 12.6 * PITCH, w, h)
        return pages

    def test_a_number_with_a_small_gap_below_it_fills_its_place(self):
        self.assertEqual(self.heads(self.low_pages([1, 2, 3, 4, 5, 6], {0, 3})), ['1', '2', '3', '4', '5', '6'])
        # A number that does not fit the order stays text.
        self.assertEqual(self.heads(self.low_pages([1, 2, 3, 9, 5, 6], {3})), ['1', '2', '3', '5', '6'])

    def test_two_numbers_for_one_free_place_stay_text(self):
        self.assertEqual(self.heads(self.low_pages([1, 2, 3, 4, 4, 5, 6], {3, 4})), ['1', '2', '3', '5', '6'])

    def test_other_letters_for_a_roman_number_take_its_free_place(self):
        self.assertEqual(self.heads(section_pages(['Į', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'vm', 'IX'])), ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX'])
        self.assertEqual(self.heads(section_pages(['I', 'II', 'III', 'į', 'IV', 'V'])), ['I', 'II', 'III', 'IV', 'V'])

    def test_small_capitals_at_the_start_of_a_chapter_are_no_title(self):
        pages = section_pages([1, 2, 3, 4, 5, 6])
        for p in pages[::3]:
            first = p.lines[8].box[1] + 2 * PITCH
            p.lines[9:] = [line(LEFT, first, 'THE RIVER RAN PAST THE OLD MILL AND THE', height=33, width=RIGHT - LEFT)] + prose(first + PITCH, 8, first=5)
        self.assertEqual(self.heads(pages), ['1', '2', '3', '4', '5', '6'])

    def test_a_short_speech_in_bold_type_is_no_title(self):
        for text, heads in (('— Who is there?', []), ('— The Old Mill', ['— The Old Mill'])):
            self.assertEqual(self.heads([body_page(1), page(2, [line(LEFT + 60, 300, text, width=300, style='b')] + prose(300 + 3 * PITCH, 20)), body_page(3)]), heads, text)

    def test_the_words_of_a_title_page_in_bold_capitals_are_one_title(self):
        def heads(extra):
            words = [line(1240 - 40 * len(t), 900 + 1.6 * PITCH * k, t, width=80 * len(t), style='b') for k, t in enumerate(('THE WAY', 'TO', 'THE MILL'))]
            return self.heads([body_page(1), page(2, words + extra), body_page(3), body_page(4)])
        self.assertEqual(heads([]), ['THE WAY TO THE MILL'])
        self.assertNotIn('THE WAY TO THE MILL', heads(prose(1700, 8)))

    def test_a_list_of_names_below_a_number_goes_on_after_a_comma(self):
        pages = self.top_pages([1, 2, 3], 'ANNA, JOHN, PETER, MARIA,')
        for p in pages[::2]:
            p.lines.insert(2, line(LEFT + 100, 300 + 3 * PITCH, 'ROSE, THE OLD MILLER', width=700))
        self.assertEqual(self.heads(pages), [f'{n} ANNA, JOHN, PETER, MARIA, ROSE, THE OLD MILLER' for n in (1, 2, 3)])

    def test_a_speaker_below_the_number_of_a_scene_stays_text(self):
        names, pages = ('ANNA.', 'JOHN.', 'PETER.', 'MARIA.'), self.top_pages(['I', 'II', 'III', 'IV'], 'x')
        for k, p in enumerate(pages):
            speeches = [line(LEFT, 300 + (9 + 3 * j) * PITCH, names[(k + j) % 4], width=200) for j in range(4)]
            p.lines = sorted([ln for ln in p.lines if ln.text != 'x' and ln.box[1] not in {s.box[1] for s in speeches}] + speeches, key=lambda ln: ln.box[1])
            if k % 2 == 0:
                p.lines.insert(1, line(LEFT, 300 + 2 * PITCH, names[k // 2], width=200))
        self.assertEqual(self.heads(pages), ['I', 'II', 'III', 'IV'])

    def right_pages(self, numbers, title='THE MILL OF THE OLD RIVER', width=700):
        # The number and the title below it in capitals of a smaller type both end at the right edge of the text.
        pages = []
        for k, number in enumerate(numbers):
            top = prose(300, 8)
            right = max(ln.box[0] + ln.box[2] for ln in top)
            low = [line(right - 60, 300 + 10 * PITCH, number, width=60)] + ([line(right - width, 300 + 13 * PITCH, title, height=33, width=width)] if title else [])
            pages += [page(3 * k + 1, top + low + prose(300 + 15 * PITCH, 8, first=5)), body_page(3 * k + 2), body_page(3 * k + 3)]
        return pages

    def test_numbers_at_the_right_edge_join_their_titles(self):
        numbers = ['I', 'II', 'III', 'IV', 'V', 'VI']
        for width in (700, 1500):
            self.assertEqual(self.heads(self.right_pages(numbers, width=width)), [f'{n} THE MILL OF THE OLD RIVER' for n in numbers], width)

    def test_text_in_capitals_right_below_a_number_stays_text(self):
        # A telegram, a salutation, a speech and the first line of a chapter have no empty line below them.
        for rows in (['THE RIVER RAN PAST THE OLD MILL AND THE'], ['DEAR SIR!'], ['MOTHER ILL COME AT ONCE STOP', 'BRING THE BOYS STOP PETER'], ['ANNA (ASIDE).'], ['ANNA. NO!'], ['ANNA, JOHN,', 'ANNA.']):
            pages = []
            for k in range(1, 7):
                low = [line(1205, 300 + 10 * PITCH, str(k), width=70)] + [line(LEFT, 300 + (12 + j) * PITCH, text, width=700) for j, text in enumerate(rows)]
                pages += [page(3 * k, prose(300, 8) + low + prose(300 + (12 + len(rows)) * PITCH, 8, first=5)), body_page(3 * k + 1), body_page(3 * k + 2)]
            self.assertEqual(self.heads(pages), [str(k) for k in range(1, 7)], rows)

    def test_a_title_in_the_middle_right_above_the_text_joins_its_number(self):
        pages = []
        for k in range(1, 7):
            low = [line(1205, 300 + 10 * PITCH, str(k), width=70), line(940, 300 + 12 * PITCH, 'THE OLD MILL', width=600)]
            pages += [page(3 * k, prose(300, 8) + low + prose(300 + 13 * PITCH, 8, first=5)), body_page(3 * k + 1), body_page(3 * k + 2)]
        self.assertEqual(self.heads(pages), [f'{k} THE OLD MILL' for k in range(1, 7)])

    def test_a_title_of_three_lines_at_the_right_edge_stays_whole(self):
        names, numbers = 'MILL RIVER BANK HOUSE STORM GARDEN'.split(), ['I', 'II', 'III', 'IV', 'V', 'VI']
        titles = [[f'THE {names[k]} AND', f'THE OLD {names[(k + 1) % 6]}', f'OF THE {names[(k + 2) % 6]}'] for k in range(6)]
        pages = self.right_pages(numbers, title=None)
        for p, rows in zip(pages[::3], titles):
            p.lines = p.lines[:9] + [line(RIGHT - 700, 300 + (13 + j) * PITCH, text, height=33, width=700) for j, text in enumerate(rows)] + prose(300 + 16 * PITCH, 8, first=5)
        self.assertEqual(self.heads(pages), [f'{n} {" ".join(rows)}' for n, rows in zip(numbers, titles)])

    def test_numbers_at_the_right_edge_need_a_row(self):
        for numbers in (['12', '40', '8', '31', '7', '22'], ['1', '2', '3', '4']):
            self.assertEqual(self.heads(self.right_pages(numbers, title=None)), [], numbers)

    def test_large_number_close_above_its_title_joins_it(self):
        pages = []
        for k in range(1, 5):
            mark = line(1205, 300 + 11 * PITCH, str(k), 54, 70)
            title = line(1000, 300 + 11 * PITCH + 108, 'The Storm', 54, 480)
            pages += [page(3 * k, prose(300, 8) + [mark, title] + prose(300 + 17 * PITCH, 8, first=5)), body_page(3 * k + 1), body_page(3 * k + 2)]
        self.assertEqual(self.heads(pages), [f'{k} The Storm' for k in range(1, 5)])

    def top_pages(self, numbers, title=None, height=LINE):
        # A number high above the text of each second page, with a title below it when there is one.
        pages = []
        for k, n in enumerate(numbers):
            head = [line(1205, 300, str(n), height, 70)] + ([line(LEFT + 100, 300 + 2 * PITCH, title, width=RIGHT - LEFT - 100)] if title else [])
            pages += [page(2 * k + 1, head + prose(300 + 8 * PITCH, 12)), body_page(2 * k + 2)]
        for p in pages:
            p.lines.append(line(LEFT, 300 + 24 * PITCH + 120, str(20 + p.number), height=30, width=60))
        return pages

    def test_title_below_a_chapter_number_joins_it(self):
        self.assertEqual(self.heads(self.top_pages([1, 2, 3], 'THE LONG WAY HOME')), [f'{n} THE LONG WAY HOME' for n in (1, 2, 3)])

    def test_text_below_a_chapter_number_stays_text(self):
        self.assertEqual(self.heads(self.top_pages([1, 2, 3], 'He came home late')), ['1', '2', '3'])

    def test_ornaments_read_as_numbers_are_no_chapters(self):
        self.assertEqual(self.heads(self.top_pages([2, 4, 4, 3, 44, 4, 4, 4, 4, 5, 4, 4], height=70)), [])
        # Numbers that OCR misread are still chapters when they do not repeat.
        self.assertEqual(self.heads(self.top_pages([1, 7, 5, 20], height=70)), ['1', '7', '5', '20'])

    def test_chapters_among_ornaments_stay(self):
        numbers = [1, 4, 4, 2, 4, 4, 4, 3, 4, 4, 4, 4, 4, 4, 5, 4]
        self.assertEqual(self.heads(section_pages(numbers, role='section_mark')), ['1', '2', '3', '4', '5'])

    def test_short_parts_with_the_same_numbers_keep_their_chapters(self):
        for numbers in ([1, 2] * 4, [1, 2, 3] * 3, [1] * 4):
            self.assertEqual(self.heads(self.top_pages(numbers, height=70)), [str(n) for n in numbers])

    def test_salutation_in_capitals_below_a_chapter_number_stays_text(self):
        self.assertEqual(self.heads(self.top_pages([1, 2, 3], 'DEAR SIR,')), ['1', '2', '3'])

    def test_number_place_above_a_low_text_reaches_far_up(self):
        rows = [tuple(ln.box) + (ln.text,) for ln in prose(700, 16)]
        x, y, w, h = page_ocr._number_places(rows, HEIGHT)[0]
        self.assertTrue(y <= 700 - 5 * PITCH and y >= 0 and y + h < 700)

    def test_number_of_a_gap_does_not_cover_the_text_layer(self):
        mark = font_style.Text('72')
        mark.section_mark = True
        rows = [tuple(ln.box) + (ln.text,) for ln in prose(300, 8)] + [(1205, 960, 70, LINE, mark)] + [tuple(ln.box) + (ln.text,) for ln in prose(1140, 8)]
        out, added = layer_lines.fill_from_text_layer([(1, (WIDTH, HEIGHT, rows))], {1: (WIDTH, HEIGHT, [(1200, 955, 80, 50, '12')])})
        self.assertEqual((added, [t for *_, t in out[0][1][2] if len(t) < 3]), (1, ['12']))

    def test_number_places_are_the_wide_gaps(self):
        rows = [tuple(ln.box) + (ln.text,) for ln in prose(300, 8) + prose(300 + 14 * PITCH, 8)]
        places = page_ocr._number_places(rows, HEIGHT)
        self.assertEqual(len(places), 1)
        x, y, w, h = places[0]
        self.assertTrue(300 + 7 * PITCH + LINE < y and y + h < 300 + 14 * PITCH and x < (LEFT + RIGHT) / 2 < x + w)
        self.assertEqual(page_ocr._number_places([tuple(ln.box) + (ln.text,) for ln in prose(300, 16)], HEIGHT), [])


class TitleLines(unittest.TestCase):
    def heads(self, first, second):
        book = classify([body_page(1), page(2, [first, second] + prose(800, 10)), body_page(3), body_page(4)])
        return [(level, text) for kind, level, text in blocks(book) if kind == 'section_header']

    def test_marks_of_capitals_do_not_split_a_title(self):
        self.assertEqual(self.heads(line(LEFT, 300, 'KOVA', 76, 300), line(LEFT, 420, 'ŲŽUOLŲ', 114, 500)), [(1, 'KOVA ŲŽUOLŲ')])

    def test_small_subtitle_in_other_type_stays_apart(self):
        self.assertEqual(self.heads(line(LEFT, 300, 'Kelias', 110, 400), line(LEFT, 450, 'Pirma dalis', 60, 400)), [(1, 'Kelias'), (2, 'Pirma dalis')])

    def test_smaller_capitals_below_a_title_stay_apart(self):
        first, second = line(840, 300, 'THE LONG ROAD', 100, 800), line(920, 440, 'A WINTER JOURNEY', 70, 640)
        self.assertEqual(self.heads(first, second), [(1, 'THE LONG ROAD'), (2, 'A WINTER JOURNEY')])

    def test_chapter_title_below_a_bold_line_keeps_its_level(self):
        self.assertIn((1, 'Kelias namo'), self.heads(line(LEFT, 300, 'Jonas Jonaitis', 42, 400, 'b'), line(LEFT, 380, 'Kelias namo', 51, 400)))

    def test_bold_line_above_text_with_no_gap_is_no_title(self):
        lines = prose(300, 8) + [line(LEFT, 300 + 9 * PITCH, 'Malda', 34, 200, 'b')] + prose(300 + 10 * PITCH, 8, height=44)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        self.assertEqual([b for b in blocks(book) if b[0] == 'section_header'], [])


class PageRetry(unittest.TestCase):
    def run_pages(self, broken):
        # Gives the pages that the second try can read, the lost pages and the calls, for a reader with this many failures for each page.
        calls, failed = [], []

        def read(job):
            calls.append(job)
            if calls.count(job) <= broken.get(job, 0):
                raise RuntimeError('tesseract took more than 120 s')
            return job
        with ThreadPoolExecutor(2) as ex:
            out = [result for _, result in page_run.results(ex, read, {n: n for n in range(1, 9)}, 'Tesseract', failed, Log())]
        return out, failed, calls

    def test_failed_page_gets_a_second_try(self):
        out, failed, _ = self.run_pages({3: 1, 5: 2})
        self.assertEqual((out, failed), ([1, 2, 4, 6, 7, 8, 3], [5]))

    def test_second_tries_stop_when_all_fail(self):
        out, failed, calls = self.run_pages({n: 2 for n in range(1, 9)})
        self.assertEqual((out, failed), ([], list(range(1, 9))))
        self.assertEqual(len(calls), 8 + page_run.RETRY_LOST)


class ChapterNumbers(unittest.TestCase):
    def test_reads_that_agree_with_the_order_give_all_numbers(self):
        pages = marked_book(['|', '2', 'J', '4)', 'G'])
        model_furniture.mark_chapter_numbers(book_model.Book('lt', pages=pages))
        self.assertEqual([(p.lines[0].text, p.lines[0].role) for p in pages], [(str(n), 'text') for n in range(1, 6)])

    def test_one_read_keeps_only_the_numbers(self):
        pages = marked_book(['|', '2', 'J'])
        model_furniture.mark_chapter_numbers(book_model.Book('lt', pages=pages))
        self.assertEqual([(p.lines[0].text, p.lines[0].role) for p in pages], [('|', 'marks'), ('2', 'text'), ('J', 'marks')])

    def test_reads_out_of_order_change_no_text(self):
        pages = marked_book(['2', '5', 'J', '7'])
        model_furniture.mark_chapter_numbers(book_model.Book('lt', pages=pages))
        self.assertEqual([p.lines[0].text for p in pages], ['2', '5', 'J', '7'])
        self.assertEqual(pages[2].lines[0].role, 'marks')

    def test_number_above_a_lowered_start_is_a_chapter_title(self):
        book = classify(marked_book(['1', '2', '3']))
        self.assertEqual([(kind, text) for kind, level, text in blocks(book) if kind == 'section_header'], [('section_header', str(n)) for n in (1, 2, 3)])


class PageNumbers(unittest.TestCase):
    def test_page_number_at_the_foot_goes(self):
        pages = []
        for n in range(1, 7):
            p = body_page(n)
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(20 + n), width=60))
            pages.append(p)
        book = classify(pages)
        roles = [p.lines[-1].role for p in book.pages]
        self.assertEqual(roles, ['page_number'] * 6)

    def test_the_head_of_a_page_with_only_a_table_goes(self):
        pages = []
        for n in range(1, 8):
            p = body_page(n, top=460)
            p.lines[:0] = [line(LEFT, 200, str(20 + n), width=60), line(900, 200, 'NAME OF AUTHOR', width=500)]
            pages.append(p)
        pages[4].lines = pages[4].lines[:2]
        pages[4].pictures = [book_model.Picture((LEFT, 460, 1500, 1200), 't.html', 'table', '', [[str(n), 'word', 'other words'] for n in range(10)], True)]
        book = classify(pages)
        self.assertEqual([ln.role for ln in book.pages[4].lines], ['page_number', 'running_head'])

    def test_page_number_of_a_page_with_small_type_goes(self):
        pages = [body_page(n) for n in range(1, 7)]
        for p in pages:
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(20 + p.number), width=60))
        small = prose(300, 30, height=28, pitch=42)
        small.append(line(1200, 300 + 29 * 42 + 70, '27', height=28, width=50))
        pages.append(page(7, small))
        book = classify(pages)
        self.assertEqual(book.pages[-1].lines[-1].role, 'page_number')


    def misread_book(self, text, at=None):
        pages = []
        for n in range(1, 9):
            p = body_page(n)
            foot = 300 + 24 * PITCH + 120
            p.lines.append(line(1200, (at or foot) if n == 5 else foot, text if n == 5 else str(20 + n), width=60))
            pages.append(p)
        return classify(pages)

    def test_a_misread_number_in_a_box_of_the_text_type_goes(self):
        pages = [body_page(n) for n in range(1, 9)]
        for p in pages:
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, 'is' if p.number == 5 else str(20 + p.number), 42 if p.number == 5 else 28, 60))
        self.assertNotEqual(classify(pages).pages[4].lines[-1].role, 'text')

    def test_marks_at_the_place_of_the_page_number_go(self):
        for text in ('716', 'J57', '2Z3', 'aa', 'V', 'i U', 'io^'):
            self.assertNotEqual(self.misread_book(text).pages[4].lines[-1].role, 'text', text)
        for text in ('J.', 'x=1', '1/2', '9 d.', '3:2', '5,2', 'Amen', 'XII', 'sun', '* * *', '—', '完'):
            self.assertEqual(self.misread_book(text).pages[4].lines[-1].role, 'text', text)
        self.assertEqual(self.misread_book('716', at=300 + 24 * PITCH).pages[4].lines[-1].role, 'text')

    def test_misread_page_number_at_the_foot_goes(self):
        book = self.misread_book('2S')
        self.assertEqual(book.page_offset, -20)
        self.assertEqual(book.pages[4].lines[-1].role, 'page_number')

    def test_spaced_page_number_goes(self):
        self.assertEqual(self.misread_book('2 5').pages[4].lines[-1].role, 'page_number')

    def test_short_line_above_the_page_number_place_stays(self):
        # A short last line of the text, such as the reply "So" on page 50, stands above the place of the page numbers.
        self.assertEqual(self.misread_book('2S', at=300 + 24 * PITCH).pages[4].lines[-1].role, 'text')

    def test_word_at_the_foot_that_is_no_page_number_stays(self):
        # The nearest pages have no numbers, or the word stands a little above their place.
        far = [body_page(n) for n in range(1, 30)]
        for p in far:
            if p.number not in range(10, 21):
                p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(20 + p.number), width=60))
        far[14].lines.append(line(1200, 300 + 24 * PITCH + 120, 'Is', width=60))
        self.assertEqual(classify(far).pages[14].lines[-1].role, 'text')
        self.assertEqual(self.misread_book('Is', at=300 + 24 * PITCH + 80).pages[4].lines[-1].role, 'text')

    def lead_book(self, heads, gap=2 * PITCH, usual=lambda n: f'JOHN MILLER. The {("Old", "New", "Red", "Low")[n // 6]} River'):
        pages = []
        for n in range(1, 21):
            p = body_page(n)
            p.lines.insert(0, line(700, 300 - gap, heads.get(n, usual(n)), width=900))
            pages.append(p)
        book = classify(pages)
        return [n for n in heads if book.pages[n - 1].lines[0].role == 'text']

    def test_a_head_with_the_author_of_the_other_heads_goes(self):
        self.assertEqual(self.lead_book({5: 'JOHN MILLER. The Hills', 14: 'JOHN MILIER. Cold Water'}), [])
        self.assertEqual(self.lead_book({5: 'PETER BAKER. The Hills', 14: 'The Hills', 16: 'JOHN MILLER', 17: 'John Miller was born in Leeds'}), [5, 14, 16, 17])
        self.assertEqual(self.lead_book({5: 'INTRODUCTIUN TO LOGIC', 14: 'INTRODUCTION TO SECOND PART'}, usual=lambda n: 'INTRODUCTION TO LOGIC'), [14])

    def test_a_line_of_the_text_that_starts_with_the_author_stays(self):
        pages = [body_page(n) for n in range(1, 21)]
        for p in pages[:10]:
            p.lines.insert(0, line(700, 300 - 2 * PITCH, 'JOHN MILLER. The Old River', width=900))
        for p in pages[10:]:
            p.lines[0].text = 'John Miller went home'
        self.assertEqual({p.lines[0].role for p in classify(pages).pages[10:]}, {'text'})

    def order_book(self, marks):
        pages = [body_page(n) for n in range(1, 60)]
        for n, text in marks.items():
            pages[n - 1].lines.append(line(LEFT, 0.9 * HEIGHT, text, height=24, width=150))
        book = classify(pages)
        return [n for n in marks if book.pages[n - 1].lines[-1].role == 'text']

    def test_sheet_numbers_with_the_number_of_the_order_go(self):
        self.assertEqual(self.order_book({5: '3 — 2570', 21: '4.—2570', 53: '5. 2570'}), [])
        for marks in ({5: '3 — 2570', 21: '4 — 2570'}, {5: '3 — 2570', 21: '2 — 2570', 53: '4 — 2570'}, {5: '3 — 1941', 21: '4 — 1942', 53: '5 — 1943'},
                      {5: '3 000', 21: '5 000', 53: '12 000'}, {5: '3.1941', 6: '4.1941', 7: '5.1941'}):
            self.assertEqual(self.order_book(marks), list(marks))

    def foot_book(self, foot):
        pages = []
        for n in range(1, 7):
            p = body_page(n)
            p.lines.append(line(LEFT, 300 + 24 * PITCH + 120, foot(n), height=30, width=500))
            pages.append(p)
        return classify(pages)

    def test_repeated_footnote_at_the_foot_stays(self):
        book = self.foot_book(lambda n: f'{n % 3 + 1} Ibid., p. 84.')
        self.assertEqual([p.lines[-1].role for p in book.pages], ['text'] * 6)

    def test_running_head_with_a_chapter_number_goes(self):
        pages = []
        for n in range(1, 7):
            p = body_page(n)
            p.lines.insert(0, line(LEFT, 180, '2 Background', height=30, width=500))
            pages.append(p)
        book = classify(pages)
        self.assertEqual([p.lines[0].role for p in book.pages], ['running_head'] * 6)

    def top_roles(self, texts, inner=''):
        pages = []
        for n, text in enumerate(texts, 1):
            p = body_page(n)
            if inner and not text:
                p.lines[12] = line(LEFT, p.lines[12].box[1], inner, width=500)
            if text:
                p.lines.insert(0, line(LEFT, 180, text, height=30, width=500))
            pages.append(p)
        return [p.lines[0].role for p, text in zip(classify(pages).pages, texts) if text]

    def test_headings_with_a_new_number_at_page_tops_stay(self):
        self.assertEqual(self.top_roles(['Article 3', '', 'Article 11', 'Article 16', '', 'Article 26'], 'Article 9'), ['text'] * 4)
        self.assertEqual(self.top_roles(['3 day', '', '', '4 day', '', '', '', '6 day']), ['text'] * 3)

    def headed(self, heads):
        # Each head is the text and the place of the top line of a page.
        return [page(n, [line(LEFT, y, text, LINE, 700)] + prose(max(600, y + 200), 20, first=n)) for n, (text, y) in enumerate(heads, 1)]

    def head_roles(self, heads):
        return [p.lines[0].role for p in classify(self.headed(heads)).pages]

    def test_head_nearer_to_the_edge_on_a_cropped_page_goes(self):
        usual = [('The Old Mill', 300)] * 6
        self.assertEqual(self.head_roles(usual + [('The Old Mill', 60)]), ['running_head'] * 7)
        # The first page with the words can have the title at the edge.
        self.assertEqual(self.head_roles([('The Old Mill', 60)] + usual)[0], 'text')

    def test_repeated_line_or_similar_title_nearer_to_the_edge_stays(self):
        other = [(f'{word} river house', 300) for word in ('Red', 'Tall', 'Quiet', 'Open')]
        for y in (100, 300, 600):
            self.assertEqual(self.head_roles([('Dear friend of mine', 900), ('Dear friend of mine', 900), *other, ('Dear friend of mine', y)])[-1], 'text')
        self.assertEqual(self.head_roles([('The White River', 300)] * 6 + [('The White Rider', 60)])[-1], 'text')

    def test_cut_word_of_a_head_goes(self):
        usual = [('The Old Windmill', 300)] * 4
        self.assertEqual(self.head_roles([*usual, ('The Old Windmi l', 300)])[-1], 'running_head')
        for words, head in ((['chapter', 'v'], ['chapter']), (['the', 'old', 'windmill', 'burns'], ['the', 'old', 'windmill']), (['chapter', 'seven', 'ten'], ['chapter', 'seventeen'])):
            self.assertFalse(model_furniture._misread(words, head))

    def test_running_heads_with_numbers_that_repeat_or_follow_the_pages_go(self):
        self.assertEqual(self.top_roles(['Chapter 1', 'Chapter 1', 'Chapter 2', 'Chapter 2', 'Chapter 3']), ['running_head'] * 5)
        self.assertEqual(self.top_roles(['The Old Mill 21', '', 'The Old Mill 23', '', 'The Old Mill 25']), ['running_head'] * 3)
        self.assertEqual(self.top_roles(['Lesson 1', '', 'Lesson 2', '', 'Lesson 3', '', 'Lesson 4']), ['text'] * 4)
        # The scan has two pages of the book on each page, or the head names the first chapter of each page.
        self.assertEqual(self.top_roles([f'The Old Mill {18 + 2 * n}' for n in range(1, 9)], 'The Old Mill'), ['running_head'] * 8)
        self.assertEqual(self.top_roles(['Genesis 3', 'Genesis 5', 'Genesis 6', 'Genesis 9']), ['running_head'] * 4)

    def test_a_head_beside_a_misread_number_goes_when_its_first_page_has_the_name_lower(self):
        def head(number, digits, roles, name_top=203):
            lines = [line(LEFT, 195, digits, width=60), line(1000, name_top, 'John Miller', height=30, width=300)]
            for ln, role in zip(lines, roles):
                ln.role = role
            return page(number, lines + prose(330, 24, first=3))
        first = page(6, [line(LEFT, 1100, 'JOHN MILLER', height=30), line(LEFT, 1200, 'The River', height=80), *prose(1500, 12)])
        known = ('page_number', 'running_head')
        pages = [body_page(n) for n in range(1, 6)] + [first, body_page(7), head(8, '3»', ('text', 'text')), body_page(9), head(10, '40', known), body_page(11), head(12, '42', known), body_page(13)]
        book = book_model.Book('en', pages=pages)
        model_furniture.mark_furniture(book)
        self.assertEqual(book.pages[7].lines[1].role, 'running_head')
        self.assertEqual(book.pages[5].lines[0].role, 'text')

    def test_an_author_a_little_below_the_place_of_the_head_stays(self):
        pages = [body_page(n) for n in range(1, 16)]
        for n in (10, 12, 14):
            number, head = line(LEFT, 195, str(n), width=60), line(1000, 203, 'John Miller', height=30, width=300)
            number.role, head.role = 'page_number', 'running_head'
            pages[n - 1] = page(n, [number, head, *prose(330, 24, first=3)])
        for n, top in ((6, 1100), (8, 330)):
            pages[n - 1] = page(n, [line(LEFT, top, 'JOHN MILLER', height=30), line(LEFT, top + 100, 'The River', height=80), *prose(top + 400, 12)])
        book = book_model.Book('en', pages=pages)
        model_furniture.mark_furniture(book)
        self.assertEqual([book.pages[n - 1].lines[0].role for n in (6, 8)], ['text', 'text'])

    def test_running_heads_with_spaces_in_the_page_numbers_go(self):
        self.assertEqual(self.top_roles(['The Old Mill 1 2 1', '', 'The Old Mill 123', '', 'The Old Mill 1 25', '', 'The Old Mill 12 7'], 'The Old Mill'), ['running_head'] * 4)

    def test_chapter_number_at_the_top_of_a_page_with_a_page_number_stays(self):
        pages = []
        for n in range(1, 9):
            p = body_page(n)
            if n in (2, 5):
                p.lines.insert(0, line(1220, 180, str(n // 2), height=LINE, width=40))
            if n != 5:
                p.lines.append(line(LEFT, 300 + 24 * PITCH + 120, f'{20 + n}', height=30, width=60))
            pages.append(p)
        book = classify(pages)
        # The second chapter page has no page number of its own.
        self.assertEqual([book.pages[n].lines[0].role for n in (1, 4)], ['text'] * 2)
        self.assertEqual([p.lines[-1].role for p in book.pages if p.number != 5], ['page_number'] * 7)

    def test_numbers_of_short_chapters_on_successive_pages_stay(self):
        pages = []
        for n in range(1, 13):
            p = body_page(n)
            if 4 <= n <= 6:
                p.lines.insert(0, line(1220, 180, str(n - 3), height=30, width=40))
            p.lines.append(line(LEFT, 300 + 24 * PITCH + 120, str(20 + n), height=30, width=60))
            pages.append(p)
        self.assertEqual([p.lines[0].role for p in classify(pages).pages[3:6]], ['text'] * 3)

    def test_page_numbers_of_an_appendix_at_the_top_go(self):
        pages = []
        for n in range(1, 21):
            p = body_page(n)
            if n <= 14:
                p.lines.append(line(LEFT, 300 + 24 * PITCH + 120, str(20 + n), height=30, width=60))
            else:
                p.lines.insert(0, line(1220, 180, str(n - 14), height=30, width=40))
            pages.append(p)
        self.assertEqual([p.lines[0].role for p in classify(pages).pages[14:]], ['page_number'] * 6)

    def test_running_foot_beside_a_chapter_number_goes(self):
        # A chapter number alone at the top of one page is no page number, so it does not change the offset.
        pages = []
        for n in range(1, 7):
            p = body_page(n)
            if n == 2:
                p.lines.insert(0, line(1200, 150, '3', height=40, width=40))
            p.lines.append(line(LEFT, 300 + 24 * PITCH + 120, f'{20 + n} The Old Mill', height=30, width=500))
            pages.append(p)
        book = classify(pages)
        self.assertEqual([p.lines[-1].role for p in book.pages], ['running_head'] * 6)

    def test_running_foot_with_misread_numbers_goes(self):
        book = self.foot_book(lambda n: f'{20 + n if n % 3 else 77} The Old Mill')
        self.assertEqual([p.lines[-1].role for p in book.pages], ['running_head'] * 6)

    def test_long_running_foot_with_a_separator_and_spaced_letters_goes(self):
        book = self.foot_book(lambda n: f'| OF THE OLD MILL A N D THE RIVER BY THE WATER {20 + n}')
        self.assertEqual([p.lines[-1].role for p in book.pages], ['running_head'] * 6)

    def test_subheading_at_some_page_tops_and_in_the_body_stays_text(self):
        pages = []
        for n in range(1, 9):
            if n in (2, 3):
                p = body_page(n)
                p.lines.insert(0, line(LEFT, 180, 'Comments and notes', height=30, width=500))
            else:
                p = page(n, prose(300, 8) + [line(LEFT, 300 + 9 * PITCH, 'Comments and notes', height=30, width=500)] + prose(300 + 10 * PITCH, 8, first=5))
            pages.append(p)
        book = classify(pages)
        self.assertEqual([book.pages[n].lines[0].role for n in (1, 2)], ['text', 'text'])

    def test_head_of_a_short_chapter_with_its_title_in_the_body_goes(self):
        pages = []
        for n in range(1, 7):
            if n in (2, 3):
                p = body_page(n)
                p.lines.insert(0, line(LEFT, 180, 'The Old Mill', height=30, width=500))
            elif n in (1, 4):
                p = page(n, prose(300, 8) + [line(LEFT, 300 + 9 * PITCH, 'The Old Mill', height=30, width=500)] + prose(300 + 10 * PITCH, 8, first=5))
            else:
                p = body_page(n)
            pages.append(p)
        book = classify(pages)
        self.assertEqual([book.pages[n].lines[0].role for n in (1, 2)], ['running_head', 'running_head'])

    def test_running_foot_with_the_page_number_goes(self):
        book = self.foot_book(lambda n: f'{20 + n} The Old Mill')
        self.assertEqual([p.lines[-1].role for p in book.pages], ['running_head'] * 6)

    def tall_foot_book(self, foot, height=55, pages=8):
        out = []
        for n in range(1, pages + 1):
            p = body_page(n)
            # The even pages have a plain page number, which gives the page offset.
            p.lines.append(line(LEFT, 300 + 24 * PITCH + 120, foot(n), height=height, width=500) if n % 2 else line(LEFT, 300 + 24 * PITCH + 120, str(20 + n), width=60))
            out.append(p)
        return [p.lines[-1].role for p in classify(out).pages[::2]]

    def test_tall_running_foot_with_a_misread_mark_goes(self):
        # A black square beside the number makes the box of the line taller, and OCR reads it as a digit or a letter.
        marks = {1: '1', 3: '■ ', 5: 'I ', 7: 'B '}
        self.assertEqual(self.tall_foot_book(lambda n: f'{marks[n]}{20 + n} / the old mi{" " * (n == 7)}ll'), ['running_head'] * 4)

    def test_chapter_title_with_the_words_of_a_tall_head_stays(self):
        for y, height in ((300, 75), (330, 80), (300, 55)):
            pages = [body_page(n, top=500) for n in range(1, 19)]
            for p in pages:
                n = p.number
                p.lines.append(line(1200, 500 + 24 * PITCH + 120, str(20 + n), width=60))
                if n % 2:
                    p.lines.insert(0, line(LEFT, y, 'The Old Mill', height=height, width=500) if n == 9 else line(LEFT, 200, f'1{20 + n} / The Old Mill', height=55, width=500))
            roles = [p.lines[0].role for p in classify(pages).pages[::2]]
            self.assertEqual(roles, ['running_head'] * 4 + ['text'] + ['running_head'] * 4)

    def test_tall_foot_line_without_the_page_number_stays(self):
        self.assertEqual(self.tall_foot_book(lambda n: f'{90 - n} / the old mill'), ['text'] * 4)

    def test_tall_foot_line_on_few_pages_stays(self):
        self.assertEqual(self.tall_foot_book(lambda n: f'{20 + n} / the old mill' if n < 6 else 'The end of the day', pages=8)[:3], ['text'] * 3)

    def test_printers_mark_below_a_page_number_goes(self):
        # A printer's mark repeats only on distant pages, so it is no head, but the page number above it must still go.
        pages, marked = [], (2, 18, 34)
        for n in range(1, 37):
            p = body_page(n)
            p.lines.append(line(1150, 300 + 24 * PITCH + 120, f'{n + 10}', height=30, width=60))
            if n in marked:
                p.lines.append(line(LEFT, 300 + 24 * PITCH + 200, f'{n // 16 + 1} Zak. 512', height=20, width=200))
            pages.append(p)
        book = classify(pages)
        self.assertEqual([[ln.role for ln in book.pages[n - 1].lines[-2:]] for n in marked], [['page_number', 'running_head']] * 3)


class NumberedLabels(unittest.TestCase):
    def book(self, labels, gap=2 * PITCH, width=200, step=1):
        # Each page has text, then the label in the type of the text, then more text.
        pages = []
        for n, label in enumerate(labels, 1):
            lines = prose(300, 8, first=n)
            y = lines[-1].box[1] + 2 * gap
            lines.append(line(1100, y, label, width=width))
            pages.append(page(n * step, lines + prose(y + gap, 10, first=n + 3)))
        return classify(pages)

    def heads(self, book):
        return [text for kind, _, text in blocks(book) if kind == 'section_header']

    def test_a_label_in_the_type_of_the_text_is_a_heading(self):
        for word, step in (('{} skyrius', 1), ('Chapter {}', 1), ('{} savaitė', 2)):
            labels = [word.format(n) for n in range(1, 8 * step, step)]
            book = self.book(labels)
            self.assertEqual(self.heads(book), labels)
            self.assertEqual({b.level for b in book.blocks if b.kind == 'section_header'}, {1})

    def test_a_misread_number_gets_its_place_in_the_order(self):
        labels = [f'{n} skyrius' for n in range(21, 30)]
        labels[4], labels[6] = '2S skyrius', '2 7 skyrius'
        self.assertEqual(self.heads(self.book(labels, step=2)), [f'{n} skyrius' for n in range(21, 30)])

    def test_the_label_of_a_table_or_a_picture_is_no_chapter(self):
        for word in ('lentelė', 'pav.', 'paveikslas', 'schema'):
            self.assertEqual(self.heads(self.book([f'{n} {word}' for n in range(1, 9)])), [], word)

    def test_the_printed_contents_do_not_hide_the_labels(self):
        labels = [f'{n} skyrius' for n in range(1, 9)]
        pages = [page(1, [line(LEFT, 400 + 2 * PITCH * k, label, width=200) for k, label in enumerate(labels)])]
        for n, label in enumerate(labels, 1):
            top = prose(300, 8, first=n)
            pages.append(page(2 * n, top + [line(1100, 960, label, width=200)] + prose(1080, 10, first=n + 3)))
        book = classify(pages)
        found = {b.lines[0][0] for b in book.blocks if b.kind == 'section_header'}
        self.assertLessEqual({2 * n for n in range(1, 9)}, found)

    def test_a_number_with_a_word_in_the_text_is_no_label(self):
        for labels in (['12 kartų', '5 kartų', '40 kartų', '3 kartų', '9 kartų'], [f'{n} obuoliai,' for n in range(1, 9)]):
            self.assertEqual(self.heads(self.book(labels)), [])
        self.assertEqual(self.heads(self.book([f'{n} obuoliai' for n in range(1, 9)], gap=PITCH // 2)), [])


class NumberedTitles(unittest.TestCase):
    NAMES = ('THE OLD MILL', 'A LETTER', 'THE WINTER ROAD', 'TWO HORSES', 'THE BELLS', 'ANNA AND JOHN', 'THE RIVER', 'RED APPLES')

    def book(self, titles, gap=2 * PITCH):
        # Each page has text, a title in capitals between two gaps, and more text.
        pages = []
        for n, title in enumerate(titles, 1):
            lines = prose(300, 6, first=n)
            y = lines[-1].box[1] + gap
            for k, text in enumerate(title.split('/')):
                lines.append(line(900, y + k * PITCH, text, width=500))
            pages.append(page(n, lines + prose(y + k * PITCH + gap, 8, first=n + 3)))
        return classify(pages)

    def heads(self, book):
        return [text for kind, _, text in blocks(book) if kind == 'section_header']

    def test_titles_with_rising_numbers_are_headings_below_the_chapters(self):
        titles = [f'{n}. {name}' for n, name in enumerate(self.NAMES, 7)]
        titles[2] += '/AND THE LONG NIGHT'
        titles[4] = '11. The bells'
        book = self.book(titles)
        self.assertEqual(self.heads(book), [t.replace('/', ' ') for t in titles])
        self.assertEqual({b.level for b in book.blocks if b.kind == 'section_header'}, {2})

    def test_other_lines_in_capitals_are_no_numbered_titles(self):
        for titles in ([f'{n}. {name}' for n, name in zip((40, 3, 25, 9, 31, 2, 18, 6), self.NAMES)], [f'{n}. {name.lower()}' for n, name in enumerate(self.NAMES, 1)]):
            self.assertEqual(self.heads(self.book(titles)), [], titles)
        self.assertEqual(self.heads(self.book([f'{n}. {name}' for n, name in enumerate(self.NAMES, 1)], gap=PITCH)), [])

    def test_chapter_labels_on_near_pages_are_no_running_heads(self):
        labels = ('XIV', 'XV', 'XVI', 'XVI I', 'XVIII', 'XIX', 'XX')
        pages = []
        for k, label in enumerate(labels):
            top = [line(1000, 300, f'{label} CHAPTER', width=400), line(800, 460, self.NAMES[k], height=52, width=800), line(850, 530, 'OF THE HILLS', height=52, width=700)]
            pages += [page(4 * k + 1, top + prose(720, 18, first=k))] + [body_page(4 * k + j) for j in (2, 3, 4)]
        book = classify(pages)
        self.assertEqual(self.heads(book), [f'{label} CHAPTER {name} OF THE HILLS' for label, name in zip(labels, self.NAMES)])
        self.assertEqual({b.level for b in book.blocks if b.kind == 'section_header'}, {1})

    def test_a_head_on_one_page_of_each_chapter_is_no_label(self):
        # The head of the left pages has the name of the book, so each chapter number stands in one head only.
        for step in (2, 3, 6):
            pages = []
            for n in range(1, 43):
                label = n % step == 0
                head = line(1000 if label else 900, 160, f'CHAPTER {n // step}' if label else 'The River and the Mill', height=30, width=300 if label else 500)
                pages.append(page(n, [line(300, 160, str(n + 10), height=30, width=50), head] + prose(300, 30, first=n + 3, last_full=True)))
            book = classify(pages)
            self.assertNotIn('CHAPTER', text_of(book), step)

    def test_large_titles_with_numbers_stay_chapters(self):
        pages = []
        for k, name in enumerate(self.NAMES):
            pages += [page(4 * k + 1, [line(800, 700, f'{k + 1}. {name}', height=56, width=900)] + prose(1000, 22, first=k))] + [body_page(4 * k + j) for j in (2, 3, 4)]
        book = classify(pages)
        self.assertEqual([(b.level, b.page_break) for b in book.blocks if b.kind == 'section_header'], [(1, True)] * len(self.NAMES))

    def test_a_running_head_with_the_chapter_label_goes(self):
        pages = [page(n, [line(1000, 160, f'{(n - 1) // 6 + 1} CHAPTER', height=30, width=300)] + body_page(n).lines) for n in range(1, 43)]
        self.assertNotIn('CHAPTER', text_of(classify(pages)))


class SmallTableAtTheFoot(unittest.TestCase):
    def kinds(self, left, *rows):
        lines = prose(300, 12) + [line(left, 300 + (15 + k) * PITCH, t, height=26, width=600) for k, t in enumerate(rows)]
        return {text: kind for kind, _, text in blocks(classify([body_page(1), page(2, lines), body_page(3)]))}

    def test_rows_far_inside_the_page_are_text_and_notes_at_the_edge_stay(self):
        rows = ('18 bushes in the garden 00', 'New bushes 00')
        self.assertNotIn('footnote', self.kinds(LEFT + 6 * LINE, *rows).values())
        self.assertIn('footnote', self.kinds(LEFT + LINE, *rows).values())

    def notes(self, body, left, first='1 See the book.'):
        foot = [line(left, 300 + 15 * PITCH + 36 * k, t, height=26, width=600) for k, t in enumerate((first, '2 Ibid., p. 4.'))]
        return [text for kind, _, text in blocks(classify([body_page(1), page(2, body + foot), body_page(3)])) if kind == 'footnote']

    def test_one_line_far_left_does_not_make_the_notes_text(self):
        # The line is a number in the margin or a title left of a narrow column.
        self.assertTrue(self.notes([line(LEFT - 6 * LINE, 300 + 5 * PITCH, '5', width=30)] + prose(300, 12), LEFT))
        self.assertTrue(self.notes([line(LEFT, 120, 'The Old Mill', width=400)] + prose(300, 12, left=LEFT + 500), LEFT + 500))

    def test_a_note_in_the_middle_stays_with_a_sign_or_with_the_mark_of_its_second_line(self):
        self.assertTrue(self.notes(prose(300, 12), 900, '* See the book.'))
        body = prose(300, 12)
        body[4].text += '2'
        body[4].words[-1].text += '2'
        self.assertTrue(self.notes(body, 900, '! See the book.'))
        self.assertFalse(self.notes(prose(300, 12), 900))


class TitlesAtTheRight(unittest.TestCase):
    NAMES = ('THE MILL', 'THE RIVER', 'THE ROAD', 'THE SNOW', 'THE TOWN', 'THE HILL', 'THE BRIDGE', 'THE GARDEN', 'THE HARBOUR', 'THE ISLAND')

    def right(self, y, text, width=400):
        return line(RIGHT - width, y, text, height=30, width=width)

    def heads(self, count, foot, special=None):
        # The title stands below a sentence end and close above the next text, or the name stands close below its text.
        pages = []
        for n in range(1, count + 1):
            up, down = (90, PITCH) if not foot else (PITCH, 110)
            y = 300 + 7 * PITCH + up
            texts = special.get(n, [self.NAMES[n - 1]]) if special else [self.NAMES[n - 1]]
            names = [self.right(y + 45 * k, t) for k, t in enumerate(texts)]
            first = prose(300, 8, first=n)
            first[-1] = line(LEFT, first[-1].box[1], 'and they went home.', width=500)
            pages.append(page(n, [*first, *names, *prose(names[-1].box[1] + down, 10, first=n + 1)]))
        return [(level, text) for kind, level, text in blocks(classify(pages)) if kind == 'section_header']

    def test_titles_in_capitals_at_the_right_edge_are_chapters(self):
        self.assertEqual(self.heads(10, False), [(1, name) for name in self.NAMES])

    def test_a_title_of_two_lines_is_one_heading(self):
        found = self.heads(10, False, {4: ['THE LONG SNOW', 'AND THE COLD NIGHT']})
        self.assertEqual(found[3], (1, 'THE LONG SNOW AND THE COLD NIGHT'))
        self.assertEqual(len(found), 10)

    def heads_with_gaps(self, up, down, top=False):
        pages = []
        for n in range(1, 11):
            y = 300 if top else 300 + 7 * PITCH + round(up * PITCH)
            first = [] if top else prose(300, 8, first=n)
            pages.append(page(n, [*first, self.right(y, self.NAMES[n - 1]), *prose(y + round(down * PITCH), 12, first=n + 1)]))
        return [text for kind, _, text in blocks(classify(pages)) if kind == 'section_header']

    def test_a_name_with_the_same_gap_on_both_sides_is_no_chapter(self):
        self.assertEqual(self.heads_with_gaps(2, 2), [])
        self.assertEqual(self.heads_with_gaps(2.5, 2), [])
        self.assertEqual(len(self.heads_with_gaps(2, 1.2)), 10)

    def test_a_running_head_above_a_sentence_that_goes_on_is_no_chapter(self):
        # The text of the helper starts in lower case, so each page goes on inside a sentence.
        self.assertEqual(self.heads_with_gaps(0, 1.2, top=True), [])

    def test_the_author_of_an_epigraph_is_no_chapter_beside_real_titles(self):
        pages = []
        for n in range(1, 11):
            y = 300 + 7 * PITCH + 90
            first = prose(300, 8, first=n)
            lines = [*first, self.right(y, self.NAMES[n - 1]), *prose(y + PITCH, 6, first=n + 1)]
            if n % 2:
                y = lines[-1].box[1] + PITCH
                lines += [line(LEFT, y, 'The snow is cold.', width=500), self.right(y + PITCH, 'JOHN MILLER'), *prose(y + 3 * PITCH, 6, first=n + 2)]
                lines[-6].text = 'T' + lines[-6].text[1:]
            pages.append(page(n, lines))
        self.assertNotIn('JOHN MILLER', [text for kind, _, text in blocks(classify(pages)) if kind == 'section_header'])

    def test_few_such_lines_and_the_names_of_authors_are_no_chapters(self):
        self.assertEqual(self.heads(5, False), [])
        self.assertEqual(self.heads(10, True), [])
        self.assertEqual(self.heads(10, False, {n: ['THE END'] for n in range(1, 11)}), [])


class QuotedStanzas(unittest.TestCase):
    WORDS = ('The river ran past the mill', 'and all the boys went home', 'The snow lay on the hill', 'and nobody was alone')

    def stanza(self, y, count=4, left=LEFT + 4 * LINE, style='bi'):
        return [line(left, y + 36 * k, self.WORDS[k % 4], height=30, width=500 + 40 * (k % 2), style=style) for k in range(count)]

    def book(self, count, foot):
        # Each page has a stanza between two paragraphs, and plain notes of the same size at its foot.
        pages = []
        for n in range(1, 9):
            y = 300 + 8 * PITCH + 40
            after = y + 36 * count + 60
            notes = [line(LEFT, after + 8 * PITCH + 40 + 36 * k, f'{k + 1} See the book of the old mill and the river.', height=30, width=700) for k in range(foot)]
            pages.append(page(n, prose(300, 8, first=n) + self.stanza(y, count) + prose(after, 8, first=n + 1) + notes))
        return blocks(classify(pages))

    def test_a_stanza_in_small_bold_type_beside_plain_notes_has_no_heading(self):
        self.assertNotIn('section_header', {kind for kind, *_ in self.book(4, 3)})

    def test_single_small_bold_lines_stay_headings(self):
        self.assertIn('section_header', {kind for kind, *_ in self.book(1, 3)})

    def test_a_subheading_with_another_indent_stays_beside_the_stanzas(self):
        pages = []
        for n in range(1, 13):
            y = 300 + 8 * PITCH + 60
            head = line(LEFT, y, 'The old mill', height=30, width=260, style='b')
            after = y + 30 + 60
            stanza = self.stanza(after + 6 * PITCH + 60, left=LEFT + 8 * LINE, style='b')
            notes = [line(LEFT, 2600 + 36 * k, f'{k + 1} See the book of the old mill and the river.', height=30, width=700) for k in range(3)]
            pages.append(page(n, [*prose(300, 8, first=n), head, *prose(after, 6, first=n + 1), *stanza, *prose(after + 6 * PITCH + 260, 6, first=n + 2), *notes]))
        heads = [text for kind, _, text in blocks(classify(pages)) if kind == 'section_header']
        self.assertEqual(heads, ['The old mill'] * 12)

    def test_the_title_below_a_stanza_does_not_join_the_next_page(self):
        y = 300 + 13 * PITCH
        title = line(RIGHT - 300, y + 4 * 36 + 20, '„The Mill"', height=30, width=300)
        after = prose(300, 12)
        found = blocks(classify([body_page(1), page(2, prose(300, 12) + self.stanza(y, style='') + [title]), page(3, after), body_page(4)]))
        self.assertFalse([text for _, _, text in found if 'Mill"' in text and after[0].text in text])

    def test_a_stanza_at_the_foot_of_a_page_is_no_note(self):
        def notes(small):
            return [text for kind, _, text in blocks(classify([body_page(1), page(2, prose(300, 12) + small), body_page(3)])) if kind == 'footnote']
        y = 300 + 13 * PITCH
        self.assertEqual(notes(self.stanza(y, style='')), [])
        # The rest of a note of the page before starts at the edge of the text.
        self.assertTrue(notes(self.stanza(y, left=LEFT, style='')))
        marked = self.stanza(y, style='')
        marked[0] = line(LEFT + 4 * LINE, y, '1 The river ran past the mill', height=30, width=500)
        self.assertTrue(notes(marked))


class NoteMarkInATitle(unittest.TestCase):
    def html(self, title, body='', after='', mark='1'):
        text = prose(300 + 4 * PITCH, 12)
        if body:
            text[3].text += body
            text[3].words[-1].text += body
        if after:
            text[5].text += ' ' + after
            text[5].words.append(book_model.Word(after, (2000, text[5].box[1], 150, LINE), '', 90.0))
        lines = [line(900, 300, title, height=round(1.4 * LINE), width=700)] + text + [line(LEFT, 3200, mark + ' The old mill stood by the river.', height=28, width=800)]
        return model_writer.write_html(classify([body_page(1), page(2, lines), body_page(3)]))

    def test_a_capital_word_of_a_title_can_have_a_mark(self):
        self.assertRegex(self.html('THE OLD MILL1'), r'<h\d[^>]*>(?:<b>)?THE OLD MILL<a class="ocr-noteref"')

    def test_a_short_name_in_a_title_keeps_its_number(self):
        self.assertNotIn('ocr-noteref', self.html('THE ROAD B1'))

    def test_a_mark_in_the_text_comes_before_a_name_in_the_title(self):
        out = self.html('APOLLO11', body='11', mark='11')
        self.assertIn('>APOLLO11<', out)
        self.assertEqual(out.count('class="ocr-noteref"'), 1)

    def test_a_name_that_the_text_has_too_keeps_its_number(self):
        self.assertIn('>APOLLO11<', self.html('APOLLO11', after='Apollo11', mark='11'))

    def test_the_contents_have_the_title_without_its_mark(self):
        from calibre_plugins.pdf_ocr.repair import structure
        titles = []

        class Contents:
            def __init__(self, **kwargs):
                pass

            def add_item(self, name, anchor, title):
                titles.append(title)
                return self

            def render(self, stream, uid):
                stream.write(b'x')
        names = ('calibre', 'calibre.ebooks', 'calibre.ebooks.metadata', 'calibre.ebooks.metadata.toc')
        modules = {name: types.ModuleType(name) for name in names}
        modules[names[-1]].TOC = Contents
        mark = '<a class="ocr-noteref" role="doc-noteref" href="#n" id="r"><sup>1</sup></a>'
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, modules):
            index, opf = os.path.join(tmp, 'index.html'), os.path.join(tmp, 'a.opf')
            for path, text in ((index, f'<h2>THE OLD MILL{mark}</h2>\n<h2>The mill {mark} by the river</h2>'), (opf, '<package><manifest></manifest><spine></spine></package>')):
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text)
            self.assertEqual(structure.add_toc(opf, index, Log()), 2)
        self.assertEqual(titles, ['THE OLD MILL', 'The mill by the river'])


class HeadOfTwoParts(unittest.TestCase):
    def left(self, heights, joined=()):
        pages = []
        for n in range(1, 13):
            parts = ([line(LEFT, 100, 'A. Writer The old mill', height=heights[1], width=1500)] if n in joined
                     else [line(LEFT, 105, 'A. Writer', height=heights[0], width=200), line(1200, 100, 'The old mill', height=heights[1], width=300)])
            pages.append(page(n, parts + prose(100 + 1.35 * PITCH, 20)))
        return [text for _, _, text in blocks(classify(pages)) if 'Writer' in text or 'The old mill' in text]

    def test_a_part_with_a_higher_box_goes_with_the_small_part(self):
        self.assertEqual(self.left((round(0.78 * LINE), round(0.86 * LINE))), [])

    def rows(self, first, second, height, numbers, joined=None):
        # Only some pages start with a row of two parts, and one page can have both words in one line.
        pages = []
        for n in range(1, 13):
            top = [line(LEFT, 105, first, height=round(0.78 * LINE), width=200), line(1200, 100, second, height=height, width=500)] if n in numbers else []
            top = [line(LEFT, 100, joined, height=round(0.86 * LINE), width=600)] if joined and n == 9 else top
            pages.append(page(n, top + prose(100 + (1.35 * PITCH if top else 0), 20)))
        return [text for _, _, text in blocks(classify(pages)) if text.startswith((second, joined or second))]

    def test_text_beside_a_small_part_stays(self):
        # A table, a dialogue or a letter can have such a first row on some near pages.
        for height, numbers in ((LINE, (3, 4, 5, 6)), (round(0.86 * LINE), (3, 5))):
            self.assertTrue(self.rows('Anna', 'Yes, I know.', height, numbers), (height, numbers))

    def test_a_line_that_starts_with_two_short_head_words_stays(self):
        self.assertTrue(self.rows('Ona', 'Jonas', round(0.86 * LINE), (3, 4, 5), 'Ona, Jonas ir'))

    def test_the_two_parts_in_one_line_are_a_head(self):
        self.assertEqual(self.left((round(0.78 * LINE), round(0.86 * LINE)), joined=(5, 9)), [])


class MarginNumbers(unittest.TestCase):
    def book(self, changed, numbered=True, pages=30, offset=2):
        # The number stands in the outer margin in the row of the third line, and a bar stands in the row of the fourth line.
        made = []
        for n in range(1, pages + 1):
            left, right = (500, 2180) if n % 2 == 0 else (300, 1980)
            p = page(n, [ln for k in range(3) for ln in prose(300 + 8 * k * PITCH, 8, first=n + k, left=left, right=right)])
            number, bar, join = changed.get(n, (str(n - offset), '', False))
            for row, text in ((2, number), (3, bar)):
                ln = p.lines[row]
                if not text or not numbered and n not in changed:
                    continue
                w = book_model.Word(text, (300 if n % 2 == 0 else 2100, ln.box[1], 80, LINE), '', 90.0)
                if join:
                    ln.words = [w] + ln.words if n % 2 == 0 else ln.words + [w]
                    x = min(o.box[0] for o in ln.words)
                    ln.box, ln.text = (x, ln.box[1], max(o.box[0] + o.box[2] for o in ln.words) - x, LINE), ' '.join(o.text for o in ln.words)
                else:
                    p.lines.append(book_model.Line(w.box, text, [w]))
            made.append(p)
        return classify(made)

    def test_a_misread_number_and_its_bar_in_a_text_line_go(self):
        changed = {12: ('gg', '------', True), 13: ('!4', '-----', True), 15: ('13', '——', True), 16: ('^q', '-------', False)}
        book = self.book(changed)
        words = text_of(book).split()
        for text in ('gg', '!4', '13', '^q', '------', '-----', '——', '-------'):
            self.assertNotIn(text, words)
        self.assertEqual(book.page_offset, 2)
        clean = text_of(self.book({n: (str(n - 2), '', False) for n in changed}))
        self.assertEqual(' '.join(words), clean)

    def test_a_short_word_outside_the_text_without_numbers_in_the_margin_stays(self):
        self.assertIn('gg', text_of(self.book({12: ('gg', '------', True)}, numbered=False)).split())

    def test_the_first_word_of_an_indented_page_stays(self):
        # The numbers stand below the text here, so they are in no margin.
        made = [page(n, prose(300, 24, first=n) + [line(LEFT if n % 2 == 0 else 2100, 300 + 26 * PITCH, str(n - 2), width=80)]) for n in range(1, 31)]
        made[11] = page(12, prose(300, 14, first=5, left=500) + prose(300 + 14 * PITCH, 10, first=7) + [line(LEFT, 300 + 26 * PITCH, '10', width=80)])
        ln = made[11].lines[14]
        ln.words[0].text = 'kas'
        ln.text = ' '.join(w.text for w in ln.words)
        self.assertIn('kas', text_of(classify(made)).split())

    def test_a_word_of_the_text_or_at_another_height_stays(self):
        book = self.book({})
        self.assertEqual(text_of(book).split().count('old'), text_of(self.book({}, numbered=False)).split().count('old'))
        made = self.book({}).pages
        ln = made[11].lines[14]
        ln.words = [book_model.Word('gg', (300, ln.box[1], 80, LINE), '', 90.0)] + ln.words
        ln.box, ln.text = (300, *ln.box[1:]), 'gg ' + ln.text
        self.assertIn('gg', text_of(classify(made)).split())


class MarginText(unittest.TestCase):
    def pages(self, foot=False, mark=''):
        # The page number stands in the outer margin beside the third line, or an item number does and the page number is at the foot.
        made = []
        for n in range(1, 31):
            left, right = (500, 2180) if n % 2 == 0 else (300, 1980)
            p = page(n, [ln for k in range(3) for ln in prose(300 + 8 * k * PITCH, 8, first=n + k, left=left, right=right)])
            p.lines.append(line(300 if n % 2 == 0 else 2100, p.lines[2].box[1], str(n + 7 if foot else n - 2) + mark, width=80))
            if foot:
                p.lines.append(line(1200, 300 + 26 * PITCH, str(n - 2), width=80))
            made.append(p)
        return made

    def join(self, ln, text):
        ln.words = [book_model.Word(text, (300, ln.box[1], 80, LINE), '', 90.0)] + ln.words
        ln.box, ln.text = (300, ln.box[1], ln.box[0] + ln.box[2] - 300, LINE), text + ' ' + ln.text

    def test_a_note_and_an_item_near_the_right_number_stay(self):
        for text in ('Žr.', '205', '7)', 'Oi'):
            for alone in (True, False):
                made = self.pages()
                if alone:
                    made[11].lines.append(line(300, made[11].lines[4].box[1], text, width=80))
                else:
                    self.join(made[11].lines[4], text)
                book = classify(made)
                self.assertIn(text, text_of(book).split())
                self.assertEqual(book.page_offset, 2)

    def test_the_short_words_of_an_indented_page_stay(self):
        made = self.pages()
        made[11] = page(12, prose(300, 24, first=5, left=450))
        for row, text in ((1, 'Nori'), (3, 'kas')):
            made[11].lines[row] = prose(300 + row * PITCH, 1, first=5, left=300)[0]
            made[11].lines[row].words[0].text = text
            made[11].lines[row].text = ' '.join(w.text for w in made[11].lines[row].words)
        made[11].lines[4] = line(300, 300 + 4 * PITCH, 'Ne!', width=80)
        words = text_of(classify(made)).split()
        for text in ('Nori', 'kas', 'Ne!'):
            self.assertIn(text, words)

    def test_the_dash_of_a_speech_stays(self):
        made = self.pages()
        for row in (1, 3):
            made[11].lines[row].words[0].text = 'Nori'
            self.join(made[11].lines[row], '—')
        self.assertEqual(text_of(classify(made)).split().count('—'), 2)

    def test_item_numbers_in_the_margin_of_pages_with_a_number_at_the_foot_stay(self):
        for mark in ('', '.'):
            book = classify(self.pages(foot=True, mark=mark))
            self.assertEqual(book.page_offset, 2)
            self.assertIn('19' + mark, text_of(book).split())

    def test_the_right_number_far_from_the_usual_place_stays(self):
        made = self.pages()
        self.join(made[11].lines[15], '10')
        self.assertEqual(text_of(classify(made)).split().count('10'), 1)

    def test_a_number_of_two_words_at_the_right_goes(self):
        made = self.pages()
        ln = made[12].lines.pop()
        made[12].lines.append(book_model.Line(ln.box, '1 1', [book_model.Word('1', (2100, ln.box[1], 30, LINE), '', 90.0), book_model.Word('1', (2145, ln.box[1], 30, LINE), '', 90.0)]))
        self.assertNotIn('1', text_of(classify(made)).split())


class NotesInNearlyTheBodyType(unittest.TestCase):
    def html(self, words, notes, height=round(LINE * 0.92), step=round(PITCH * 0.89)):
        # The marks stand in one short line of the text, and each note has its lines close below each other.
        lines = prose(300, 12) + [line(LEFT, 300 + 12 * PITCH, words, width=900)]
        y = 300 + 15 * PITCH
        for note in notes:
            for text in note:
                lines.append(line(LEFT, y, text, height=height, width=900))
                y += step
        book = classify([body_page(1), page(2, lines), body_page(3)])
        return model_writer.write_html(book), [text for kind, _, text in blocks(book) if kind == 'footnote']

    def test_all_notes_of_the_page_are_notes(self):
        notes = (('1 Anna was a teacher in the town', 'and she had two sons.'), ('2 John was a farmer from the hills', 'and he had many horses.'), ('3 The mill was old.',))
        html, found = self.html('She saw Anna1 and John2 at the mill3.', notes)
        self.assertEqual(found, [' '.join(n) for n in notes])
        self.assertEqual(html.count('doc-noteref'), 3)

    def test_a_misread_digit_of_a_mark_gets_the_number_of_the_note(self):
        notes = (('24 Anna was a teacher.',), ('25 John was a farmer.',))
        html, _ = self.html('She saw Anna14 and John15.', notes)
        self.assertEqual(re.findall(r'<sup>(\d+)</sup>', html), ['24', '25'])
        self.assertNotIn('Anna14', html)

    def marks(self, words, *numbers):
        html, _ = self.html(words, [(f'{n} Anna was a teacher in the town.',) for n in numbers])
        return re.findall(r'(\w+)\W*<a class="ocr-noteref"[^>]*><sup>([^<]*)</sup>', html.replace('&quot;', '"').replace('&#x27;', "'"))

    def test_a_mark_apart_from_its_word_links_in_the_order_of_the_notes(self):
        self.assertEqual(self.marks('She saw Anna 13! He was away.', 13), [('Anna', '13')])
        self.assertEqual(self.marks('He saw "the old mill" 2, and John3 was there.', 2, 3), [('mill', '2'), ('John', '3')])
        self.assertEqual(self.marks('She saw Anna *, who was away.', '*'), [('Anna', '*')])

    def test_a_number_that_is_no_mark_apart_gets_no_link(self):
        for words in ('He saw John3 and then Anna 2 was there.', 'She had a row (of Anna 2 and John).', 'She had Anna 2 and John 2 there.', 'See the book, Nr. 2 of it.', 'It has Anna 2 5 and more.',
                      'It was on September 2 and September 5 there.', 'She had 5 horses, and Anna 2 horses.', '2 Anna saw the mill.'):
            self.assertNotIn('2', [mark for _, mark in self.marks(words, 2, 3)], words)
        self.assertEqual(self.marks('He saw Anna 2, and John was there.', 8, 2), [])

    def test_a_sign_at_the_end_of_a_word_is_the_misread_mark(self):
        for words, number in (("She saw the teacher'5. He was away.", 15), ('She saw the teacher"*4, who was away.', 14), ("She saw the teacher' and John.", '*'), ('She saw the teacher^ and John.', 16), ('She saw the teacher* and John.', 1)):
            self.assertEqual(self.marks(words, number), [('teacher', str(number))], words)

    def test_a_sign_that_is_no_misread_mark_stays(self):
        for words, number in (("She saw the teacher'5. He was away.", 16), ('She saw the teacher* and John.', 16), ("She saw 'the old teacher' and John.", '*'), ('She saw (the old teacher\\ and John.', 1), ("The teacher' and the farmers' house.", '*'), ('The x>teacher* was away.', 1)):
            self.assertEqual(self.marks(words, number), [], words)

    def test_an_apostrophe_of_the_word_stays(self):
        for words in ("It was the commedia dell' arte of the town.", "He read it jusqu' au bout.", "It was the farmers' house."):
            self.assertEqual(self.marks(words, 1), [], words)

    def test_a_date_an_address_or_a_count_gets_no_link(self):
        for words in ('It was the day of May 2, and John was there.', 'He lived at Baker Street 2, near the mill.', 'It is in chapter 2. Then he left.'):
            lines = prose(300, 12) + [line(LEFT, 300 + 12 * PITCH, words, width=900), line(LEFT, 300 + 15 * PITCH, '2 Anna was a teacher in the town.', height=round(LINE * 0.92), width=900)]
            for w in lines[12].words:
                # The digits are lower than the capitals and stand on the line.
                w.box = (w.box[0], w.box[1] + 10, w.box[2], 30) if w.text[0] == '2' else w.box
            self.assertNotIn('doc-noteref', model_writer.write_html(classify([body_page(1), page(2, lines), body_page(3)])), words)

    def test_a_book_with_apostrophes_at_the_end_of_words_keeps_them(self):
        lines = prose(300, 12) + [line(LEFT, 300 + 12 * PITCH, "She saw the farmers' house.", width=900), line(LEFT, 300 + 15 * PITCH, '* Anna was a teacher in the town.', height=round(LINE * 0.92), width=900)]
        other = body_page(3)
        other.lines.append(line(LEFT, 300 + 24 * PITCH, "It was the boys' boat.", width=900))
        self.assertIn('farmers&#x27; house', model_writer.write_html(classify([body_page(1), page(2, lines), other])))

    def test_a_list_in_small_type_at_the_foot_is_no_note(self):
        rows = (('1. Take the red apples', 'and wash them well.'), ('2. Put them in the pot', 'and wait for an hour.'), ('3. Eat the apples.',))
        lines, y = prose(300, 13), 300 + 15 * PITCH
        for row in rows:
            for k, text in enumerate(row):
                lines.append(line(LEFT, y, text, height=37, width=900))
                y += 53 if k + 1 < len(row) else 57
        for marks, kinds in (('', {'list_item'}), ('1', {'footnote'})):
            lines[12] = line(LEFT, 300 + 12 * PITCH, f'She saw the mill{marks}.', width=900)
            book = classify([body_page(1), page(2, lines), body_page(3)])
            self.assertEqual({kind for kind, _, text in blocks(book) if text[:2] in ('1.', '2.', '3.')}, kinds)

    def test_a_number_that_is_no_mark_keeps_its_digits(self):
        note = (('25 Anna was a teacher.',),)
        for words in ('It was 120 km15 to the town.', 'See the book, p.15 of it.', 'See Nr.15 of the list.', 'See (str.15) of it.'):
            self.assertNotIn('<sup>', self.html(words, note)[0], words)

    def test_a_misread_number_of_a_note_does_not_change_the_mark(self):
        notes = (('13 Anna was a teacher.',), ('24 John was a farmer.',), ('15 Mary was a singer.',))
        html, _ = self.html('She saw Anna13 and John14 and Mary15.', notes)
        self.assertEqual(re.findall(r'<sup>(\d+)</sup>', html), ['13', '15'])
        self.assertIn('John14', html)

    def test_an_unsure_misread_mark_stays(self):
        for words, notes in (('She saw Anna14 and John34.', (('24 Anna was a teacher.',),)), ('She saw Anna14 at home.', (('24 Anna was a teacher.',), ('15 John was a farmer.',))),
                             ('She saw the lamp B14 at home.', (('24 Anna was a teacher.',),))):
            self.assertNotIn('<sup>', self.html(words, notes)[0], words)


class PhotoPages(unittest.TestCase):
    def book(self, captions, height=1800):
        pages = [body_page(n) for n in range(1, 7)]
        pages[2].lines[-1] = line(LEFT, pages[2].lines[-1].box[1], 'the river ran past the old mill and the boys', width=RIGHT - LEFT)
        pages[4].lines[0] = line(LEFT, 300, 'watched it from the bank while the sun went down', width=RIGHT - LEFT)
        pages[3] = page(4, captions)
        pages[3].pictures = [book_model.Picture((300, 300, 1800, height), 'p.jpg')]
        return classify(pages)

    def test_the_sentence_goes_on_after_a_page_of_photos(self):
        for y, texts in ((2160, ['The mill of the old town', 'in the winter of 1960']), (2600, ['the lower bridge'])):
            book = self.book([line(900, y + 40 * k, text, 28, 500, 'bi') for k, text in enumerate(texts)])
            self.assertIn('and the boys watched it', text_of(book))
            self.assertEqual(book.pages[3].pictures[0].caption, ' '.join(texts))

    def test_text_and_verse_below_a_photo_are_no_captions(self):
        text = prose(2200, 10, height=38)
        verse = [line(900, 2200 + 40 * k, text, 28, 500) for k, text in enumerate(('The river ran', 'Past the old mill', 'The boys watched', 'And the wind came'))]
        for lines in (text, verse):
            self.assertEqual(self.book(lines).pages[3].pictures[0].caption, '')

    def test_the_end_of_a_chapter_above_a_picture_stays_text(self):
        book = self.book([line(LEFT, 200, 'to the market.', LINE, 400)])
        self.assertIn('to the market.', text_of(book))


class NumbersInTheSideMargin(unittest.TestCase):
    def side_page(self, n, mark, apart=False, first=None):
        # The number stands in the outer margin beside the first line, in one line with it or alone.
        p = body_page(n)
        top = p.lines[0]
        if first:
            top = p.lines[0] = line(LEFT, 300, first, width=RIGHT - LEFT)
        right = n % 2 == 0
        words = [book_model.Word(t, ((RIGHT + 90 if right else 60) + 50 * k, 300, 40, LINE), '', 90.0) for k, t in enumerate(mark.split())]
        if apart:
            p.lines.insert(0, book_model.Line((words[0].box[0], 306, 50 * len(words), LINE), mark, words))
        else:
            every = top.words + words if right else words + top.words
            left = min(w.box[0] for w in every)
            p.lines[0] = book_model.Line((left, 300, max(w.box[0] + w.box[2] for w in every) - left, LINE), ' '.join(w.text for w in every), every)
        return p

    def firsts(self, book):
        return [min((ln for ln in p.lines if ln.role == 'text'), key=lambda ln: ln.box[1]).text for p in book.pages]

    def test_only_the_number_and_its_bar_go(self):
        for apart in (False, True):
            pages = [self.side_page(n, f'| {n + 20}' if n % 2 == 0 else f'{n + 20} |', apart) for n in range(1, 13)]
            book = classify(pages)
            self.assertEqual(self.firsts(book), [body_page(n).lines[0].text for n in range(1, 13)])
            self.assertEqual(book.page_offset, -20)
            self.assertNotRegex(text_of(book), r'\d')

    def test_a_bar_read_as_a_digit_or_a_letter_goes_too(self):
        marks = {2: '122', 3: '231', 4: 'I 24', 6: '| 2', 8: '| 23'}
        book = classify([self.side_page(n, marks.get(n, f'| {n + 20}')) for n in range(1, 13)])
        self.assertEqual(self.firsts(book), [body_page(n).lines[0].text for n in range(1, 13)])
        self.assertNotRegex(text_of(book), r'\d')

    def test_a_number_beside_the_last_line_goes_too(self):
        def foot_page(n, value):
            p = body_page(n)
            last, right = p.lines[-1], n % 2 == 0
            mark = book_model.Word(value, (RIGHT + 90 if right else 60, last.box[1], 40, LINE), '', 90.0)
            every = last.words + [mark] if right else [mark] + last.words
            left = min(w.box[0] for w in every)
            p.lines[-1] = book_model.Line((left, last.box[1], max(w.box[0] + w.box[2] for w in every) - left, LINE), ' '.join(w.text for w in every), every)
            return p
        book = classify([foot_page(n, str(n + 20)) for n in range(1, 13)])
        self.assertNotRegex(text_of(book), r'\d')
        self.assertEqual(text_of(book), text_of(classify([body_page(n) for n in range(1, 13)])))
        # An item that goes up with the pages stays when the head has the page number, and so does a year.
        for first, add in ((41, 60), (0, 1900)):
            pages = [foot_page(n, str(n + add)) for n in range(1, 13)]
            for p in pages if first else ():
                p.lines.insert(0, line(LEFT, 200, f'Pictures of the Town {p.number + first}', LINE, 600))
            text = text_of(classify(pages)).split()
            self.assertEqual([n for n in range(1, 13) if str(n + add) not in text], [], first)
        # The numbers of a table or of notes do not go up with the pages.
        values = [str(n * n % 90 + 5) for n in range(1, 13)]
        text = text_of(classify([foot_page(n, v) for n, v in enumerate(values, 1)]))
        self.assertEqual([v for v in values if v not in text.split()], [])

    def test_a_number_above_a_hundred_keeps_its_first_digit(self):
        book = classify([self.side_page(n, str(n + 108)) for n in range(1, 24)])
        self.assertEqual(book.page_offset, -108)

    def test_a_number_that_does_not_go_up_with_the_pages_stays(self):
        book = classify([self.side_page(n, str(n * n % 90 + 5)) for n in range(1, 13)])
        self.assertEqual(sum(ln.role == 'page_number' for p in book.pages for ln in p.lines), 0)

    def test_the_number_of_an_item_beside_the_first_line_stays(self):
        pages = []
        for n in range(1, 13):
            p = self.side_page(n, f'{n + 40} |')
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(n), width=60))
            pages.append(p)
        book = classify(pages)
        self.assertEqual(book.page_offset, 0)
        for n in range(1, 13):
            self.assertIn(str(n + 40), text_of(book))
        text = text_of(classify([self.side_page(n, f'§ {n + 40}') for n in range(1, 13)]))
        self.assertEqual(text.count('§'), 12)

    def test_the_first_line_can_have_a_number_of_its_own(self):
        book = classify([self.side_page(n, f'{n + 20} |' if n % 2 else f'| {n + 20}', first='In 1968 the river ran past the old mill of the town') for n in range(1, 3)]
                        + [self.side_page(n, f'{n + 20} |' if n % 2 else f'| {n + 20}') for n in range(3, 13)])
        self.assertEqual(text_of(book).count('1968'), 2)

    def test_a_running_head_beside_the_number_still_goes(self):
        pages = []
        for n in range(1, 13):
            p = self.side_page(n, f'{n + 20} |' if n % 2 else f'| {n + 20}', first='Pictures of the Town')
            for ln in p.lines[1:]:
                ln.box = (ln.box[0], ln.box[1] + 80, *ln.box[2:])
            pages.append(p)
        self.assertNotIn('Pictures', text_of(classify(pages)))

    def test_the_last_short_line_of_a_note_is_no_running_foot(self):
        pages = []
        for n in range(1, 13):
            p = body_page(n)
            p.lines += [line(LEFT, 1840, f'{n} John Smith, The river and the mill of the old town, London:', 28, RIGHT - LEFT), line(LEFT, 1882, f'p. {n * 7 + 40}-{n * 7 + 52}.', 28, 180)]
            pages.append(p)
        self.assertEqual(text_of(classify(pages)).count('p. '), 12)


class ProseBetweenPoems(unittest.TestCase):
    ROWS = ('The river sings its song,', 'And lets the small birds go.', 'The mill stands in the snow,', 'And nights are cold and long.')

    def kinds(self, after=(), rows=ROWS, width=None, right=RIGHT):
        # One page has four stanzas and one paragraph of two and a half lines between them.
        lines, y = [], 300
        for k in range(4):
            lines += [line(LEFT + 70, y + n * PITCH, t, width=width) for n, t in enumerate(rows)]
            y += 5 * PITCH
            if k == 1:
                lines += after or [line(LEFT + 70, y, 'The poet wrote these lines in the old town where the winter', width=right - LEFT - 70),
                                   line(LEFT, y + PITCH, 'was long and the road to the mill was closed for all of the', width=right - LEFT), line(LEFT, y + 2 * PITCH, 'people of the river, and he goes on:', width=900)]
                y += 4 * PITCH
        return [(kind, text) for kind, _, text in blocks(classify([body_page(1), body_page(2), page(3, lines), body_page(4)]))]

    def test_a_paragraph_on_a_page_of_verse_is_prose(self):
        found = self.kinds()
        self.assertEqual([kind for kind, text in found if 'poet wrote' in text and 'goes on:' in text], ['text'])
        self.assertEqual(sum(kind == 'verse' and self.ROWS[0] in text for kind, text in found), 4)

    def test_a_narrow_page_long_verse_lines_and_an_index_stay_verse(self):
        index = [*self.ROWS[:3], 'The mill of the river, 12']
        for case in ({'right': RIGHT - 300}, {'width': 1500}, {'rows': index}):
            self.assertEqual({kind for kind, text in self.kinds(**case) if 'poet wrote' in text or 'goes on:' in text}, {'verse'}, case)

    def test_two_long_verse_lines_stay_verse(self):
        rows = [line(LEFT + 70, 300 + 10 * PITCH, 'The poet wrote these lines in the old town of the winter', width=RIGHT - LEFT - 70), line(LEFT, 300 + 11 * PITCH, 'And he goes on:', width=900)]
        self.assertFalse([text for kind, text in self.kinds(rows) if 'poet wrote' in text and kind != 'verse'])


class QuotedSpeakers(unittest.TestCase):
    def heads_of(self, *names):
        lines, y = [], 300
        for name in names:
            lines += [line(1050, y + PITCH, name, style='b'), *prose(y + 3 * PITCH, 4)]
            y += 8 * PITCH
        return [text for kind, _, text in blocks(classify([body_page(1), page(2, lines), body_page(3)])) if kind == 'section_header']

    def test_names_that_come_back_on_a_page_are_no_titles(self):
        self.assertEqual(self.heads_of('ANNA', 'JOHN', 'ANNA'), [])
        self.assertEqual(self.heads_of('THE LAST NIGHT', 'ANNA', 'JOHN', 'ANNA'), ['THE LAST NIGHT'])
        self.assertEqual(self.heads_of('ANNA', 'JOHN', 'ANNA', 'THE LAST NIGHT'), ['THE LAST NIGHT'])

    def test_other_titles_of_a_page_stay(self):
        for names in (['ANNA', 'JOHN', 'THE MILL'], ['ANNA', 'ANNA'], ['Anna', 'John', 'Anna']):
            self.assertEqual(self.heads_of(*names), names)


class Speeches(unittest.TestCase):
    def test_each_speech_of_a_play_is_a_paragraph(self):
        # A full line at the left edge before a name does not show the end of the speech.
        names, lines = ('ANNA', 'JOHN', 'ROSE'), []
        for k in range(12):
            lines += [line(LEFT, 300 + 2 * k * PITCH, f'{names[k % 3]}. The river runs past the old mill and the road to', width=RIGHT - LEFT),
                      line(LEFT, 300 + (2 * k + 1) * PITCH, 'the town is long and full of snow and the night is cold.', width=RIGHT - LEFT)]
        found = [text for kind, _, text in blocks(classify([page(n, [dataclasses.replace(ln, words=list(ln.words)) for ln in lines]) for n in (1, 2, 3)])) if kind == 'text']
        self.assertEqual([text.split()[0] for text in found], [f'{names[k % 3]}.' for k in range(12)] * 3)


class ArticleAuthors(unittest.TestCase):
    def titles(self, count, name='JOHN MILLER', scale=2):
        pages = [body_page(1)]
        for n in range(count):
            title = line(600, 330, 'The River and the Mill', height=int(scale * LINE))
            pages.append(page(2 + 2 * n, [line(600, 200, name + 'ABCDE'[n], style='b'), title, *prose(330 + 5 * PITCH, 20)]))
            pages.append(body_page(3 + 2 * n))
        return [(level, text) for kind, level, text in blocks(classify(pages)) if kind == 'section_header']

    def test_the_author_above_a_title_goes_into_its_heading(self):
        self.assertEqual(self.titles(5), [(1, f'JOHN MILLER{x} The River and the Mill') for x in 'ABCDE'])

    def test_the_contents_without_authors_link_to_a_title_of_two_lines(self):
        # The titles of one line show that the page is a contents page.
        titles, pages = [['Green Fields'], ['Quiet Water'], ['Narrow Roads'], ['Distant Hills'], ['Golden Leaves'], ['The Old Mill', 'and the River']], [body_page(1)]
        for n, title in enumerate(titles):
            top = [line(600, 200, 'JOHN MILLER' + 'ABCDEF'[n], style='b')] + [line(600, 330 + 110 * k, t, height=2 * LINE) for k, t in enumerate(title)]
            pages += [page(2 + 2 * n, top + prose(440 + 5 * PITCH, 18)), body_page(3 + 2 * n)]
        index = [line(1000, 300, 'Turinys', height=60, width=300)]
        index += [line(LEFT, 520 + n * 180, f"{' '.join(title)} {2 + 2 * n}", width=1800) for n, title in enumerate(titles)]
        out = model_writer.write_html(classify([*pages, page(14, index)]))
        self.assertEqual([f'<a href="#page_{2 + 2 * n}">{title[0]}' in out for n, title in enumerate(titles)], [True] * 6)

    def test_no_line_is_lost_when_three_titles_stand_together(self):
        pages = [body_page(1)]
        for n in range(6):
            title = [line(600, 150, 'ANNA BAKER' + 'ABCDEF'[n], height=30, style='b'), line(600, 230, 'THE OLD MILL', height=50), line(600, 330, 'Green Fields', height=80)]
            pages += [page(2 + 2 * n, title + prose(330 + 5 * PITCH, 20)), body_page(3 + 2 * n)]
        text = text_of(classify(pages))
        self.assertEqual([text.count(t) for t in ('ANNA BAKER', 'THE OLD MILL', 'Green Fields')], [6, 6, 6])

    def test_a_section_name_above_its_first_title_is_no_author(self):
        pages = [body_page(1)]
        for n in range(18):
            name = [line(600, 200, 'FIRST DAYS' + 'ABCDEF'[n // 3], style='b')] if n % 3 == 0 else []
            pages += [page(2 + 2 * n, [*name, line(600, 330, 'The River and the Mill', height=2 * LINE), *prose(330 + 5 * PITCH, 20)]), body_page(3 + 2 * n)]
        self.assertFalse([text for kind, _, text in blocks(classify(pages)) if kind == 'section_header' and 'DAYS' in text and 'Mill' in text])

    def test_other_lines_above_a_title_keep_their_own_heading(self):
        for args in ((4,), (5, 'PLACE 2'), (5, 'JOHN MILLER', 1.3)):
            self.assertEqual({len(text.split()) for _, text in self.titles(*args)}, {2, 5}, args)


class PoemsInProse(unittest.TestCase):
    SONG = ('The river sings its song', 'Of hills and winter snow,', 'A mother hears the bells', 'And lets the small birds go.')
    SECOND = ('Red apples in the grass', 'Lie where the horses sleep,', 'The windmill turns away', 'From wells both cold and deep.')

    def verses(self, rows):
        # Each row is (its left edge, its text) below one paragraph of prose, and one more paragraph follows the rows.
        lines = prose(300, 6)
        lines += [line(x, 300 + (6 + k) * PITCH, text) for k, (x, text) in enumerate(rows)]
        lines += prose(300 + (6 + len(rows)) * PITCH, 6, first=3)
        book = classify([body_page(1), page(2, lines), body_page(3)])
        return [text for kind, _, text in blocks(book) if kind == 'verse'], text_of(book)

    def test_a_song_between_two_paragraphs_keeps_its_lines(self):
        for left in (LEFT + 150, LEFT + 600):
            found, text = self.verses([(left, t) for t in self.SONG])
            self.assertEqual(found, [' '.join(self.SONG)], left)

    def test_a_stanza_at_another_indent_is_a_block_of_its_own(self):
        found, _ = self.verses([(LEFT + 150, t) for t in self.SONG] + [(LEFT + 250, t) for t in self.SECOND])
        self.assertEqual(found, [' '.join(self.SONG), ' '.join(self.SECOND)])
        rows = [(LEFT + 150, t) for t in self.SONG[:3]] + [(LEFT + 250, t) for t in (self.SONG[3],) + self.SECOND]
        self.assertEqual(self.verses(rows)[0], [' '.join(self.SONG + self.SECOND)])
        steps = [(LEFT + 150 + 100 * (k % 2), t) for k, t in enumerate(self.SONG + self.SECOND)]
        self.assertEqual(self.verses(steps)[0], [' '.join(self.SONG + self.SECOND)])

    def test_the_line_that_names_the_song_is_prose(self):
        found, text = self.verses([(LEFT + 150, 'Then Anna sang:')] + [(LEFT + 150, t) for t in self.SONG])
        self.assertEqual(found, [' '.join(self.SONG)])
        self.assertIn('Then Anna sang:', text)

    def test_other_short_indented_lines_are_no_verse(self):
        for rows in (('- Where is the river?', '- Behind the hills,', '- Is it cold,', '- It is Winter,', '- Then go.'),
                     ('He came home.', 'She was not there.', 'The house was cold.', 'Nobody spoke.', 'It was late.'),
                     ('of the river that goes', 'past the old mill and', 'down to the sea, where', 'the ships wait for'),
                     self.SONG[:3]):
            self.assertEqual(self.verses([(LEFT + 150, t) for t in rows])[0], [], rows)

    def test_a_poem_far_right_of_the_prose_needs_fewer_lines_and_no_capitals(self):
        for rows in (('The river sings its song,', 'And lets the small birds go.'), ('of the river that goes', 'past the old mill and', 'down to the', 'cold sea')):
            self.assertEqual(self.verses([(LEFT + 400, t) for t in rows])[0], [' '.join(rows)], rows)
        for rows in (('Anna Hill', 'The river and the mill'), ('A.: Where is the river', 'B.: Behind the hills.'), ('- Where is it?', '- It is there.'), self.SONG[:1],
                     ('“Where is the river?”', '“Behind the hills.”', '“Are you sure?”', '“Yes, I am.”'), ('He sat down.', 'Nobody came.', 'The night was long.'),
                     ('„Where is the river...“', '„Behind the hills...“', '„Are you sure, my boy...“', '„Yes, of course...“'),
                     ('The man who came from the town', 'brought a letter with him and', 'put it on the table where we', 'could see it from the window')):
            self.assertEqual(self.verses([(LEFT + 400, t) for t in rows])[0], [], rows)

    def test_a_few_verse_lines_at_the_paragraph_indent_with_gaps(self):
        def found(*rows, gap=PITCH // 2, tail=(), end='sang:'):
            first = prose(300, 6)
            first[-1] = line(LEFT, first[-1].box[1], f'and the old man {end}', width=700)
            y = 300 + 6 * PITCH + gap
            verse = [line(LEFT + 60, y + k * PITCH, t) for k, t in enumerate(rows)]
            y += len(rows) * PITCH + (0 if tail else gap)
            after = [line(LEFT + 1300, y, t, width=200) for t in tail]
            rest = [line(LEFT + 60, y + len(tail) * (PITCH + gap), 'Then the river ran past the old mill and the', width=RIGHT - LEFT - 60), *prose(y + len(tail) * (PITCH + gap) + PITCH, 6, first=3)]
            book = classify([body_page(1), page(2, first + verse + after + rest), body_page(3)])
            return [text for kind, _, text in blocks(book) if kind == 'verse']
        song = ('The river sings its song,', 'And lets the small birds go.')
        self.assertEqual(found(*song), [' '.join(song)])
        self.assertEqual(found(*song, tail=('(p. 12)',)), [' '.join(song)])
        self.assertEqual(found(*song, gap=0), [])
        for rows in (('Where is the river?', 'It is there.'), ('- The river sings,', '- And the birds go.'), ('The square of the town', 'Anna and the old man'), ('ANNA. The river sings', 'JOHN. And the birds go.'),
                     ('The Mill Street 12', 'London, the old town.'), ('The river sings its song,', 'and lets the birds go.'), ('The river sings its so-', 'Ngs to the small birds.'),
                     ('The river sings its song all day long, and the birds hear it from the tall trees of the wood', 'And lets the small birds go.')):
            self.assertEqual(found(*rows), [], rows)

    def test_a_whole_page_of_verse_with_two_edges(self):
        rows = [(LEFT + 600 + 80 * (k // 4 % 2), t) for k, t in enumerate((self.SONG + self.SECOND) * 3)]
        book = classify([body_page(1), page(2, [line(x, 300 + k * PITCH, t) for k, (x, t) in enumerate(rows)]), body_page(3)])
        self.assertEqual([text for kind, _, text in blocks(book) if kind == 'verse'], [' '.join(self.SONG), ' '.join(self.SECOND)] * 3)

    def test_a_short_paragraph_beside_the_song_is_prose(self):
        song = [(LEFT + 150, t) for t in self.SONG]
        for before, after in (([(LEFT + 70, 'Anna sang aloud.')], []), ([], [(LEFT + 70, 'He stopped here.'), (LEFT + 70, 'She went home.')])):
            lines = prose(300, 6) + prose(300 + 6 * PITCH, 6, first=2)
            lines[6] = line(LEFT + 70, lines[6].box[1], lines[6].text, width=RIGHT - LEFT - 70)
            lines += [line(x, 300 + (12 + k) * PITCH, t) for k, (x, t) in enumerate(before + song + after)]
            book = classify([body_page(1), page(2, lines + prose(300 + 18 * PITCH, 6, first=3)), body_page(3)])
            self.assertEqual([text for kind, _, text in blocks(book) if kind == 'verse'], [' '.join(self.SONG)])

    def test_a_poem_can_have_its_first_line_further_left(self):
        rows = [(LEFT + 100, 'The river sings its song...')] + [(LEFT + 200, t) for t in self.SONG[1:] + self.SECOND]
        self.assertEqual(self.verses(rows)[0], [' '.join(t for _, t in rows)])

    def test_speeches_and_references_are_no_verse(self):
        speeches = ('“Where is it,” asked Anna', '“Behind the hills,” he said,', '“Is it cold,” she asked,', '“Yes,” said John')
        names = ('Anna and John', 'ANNA (sings). How cold it is', 'JOHN. Where', 'ANNA. Behind the hills')
        for rows in (speeches, names):
            self.assertEqual(self.verses([(LEFT + 70, t) for t in rows])[0], [], rows)
        rows = ['Smith, John, The River and the Mill,', 'London, Oxford University Press, 1987,', 'Second Edition'] * 6
        lines = [line(LEFT + (80 if k % 3 else 0), 300 + k * PITCH, t) for k, t in enumerate(rows)]
        self.assertNotIn('verse', [kind for kind, _, _ in blocks(classify([body_page(1), page(2, lines), body_page(3)]))])

    def test_a_chapter_can_start_with_a_poem(self):
        pages = []
        for n in range(1, 61):
            rows = [line(LEFT + 700, 1100 + k * PITCH, t) for k, t in enumerate(self.SONG)]
            pages.append(page(n, rows + prose(1100 + 4 * PITCH, 14, first=n)) if n % 12 == 0 else body_page(n))
        book = classify(pages)
        self.assertEqual([b.kind for b in book.blocks if b.chapter], ['verse'] * 4)
        self.assertEqual(model_writer.write_html(book).count('class="chapter"'), 4)


class YearsBelowPoems(unittest.TestCase):
    def pages(self, years, numbers=True, size=LINE, first=1):
        out = []
        for n in range(first, first + 12):
            lines = prose(300, 12, first=n)
            if n in years:
                lines.append(line(LEFT, 300 + 14 * PITCH, years[n], size, 130))
            if numbers:
                lines.append(line(1200, 3300, str(n), LINE, 60))
            out.append(page(n, lines))
        return classify(out)

    def roles(self, book, text):
        return [ln.role for p in book.pages for ln in p.lines if ln.text == text]

    def test_a_year_above_the_page_number_stays_text(self):
        # The years of poems in their order go up with the pages, as page numbers do.
        years = {3: '[1915]', 6: '1921', 7: '1922', 8: '1923', 9: '1924'}
        book = self.pages(years)
        for text in years.values():
            self.assertEqual(self.roles(book, text), ['text'])
            self.assertIn(text, text_of(book))
        self.assertEqual(self.roles(book, '7'), ['page_number'])

    def test_a_year_stays_on_a_page_without_a_number_and_in_small_type(self):
        self.assertEqual(self.roles(self.pages({4: '1921'}, numbers=False), '1921'), ['text'])
        book = self.pages({4: '1921'}, numbers=False, size=24)
        self.assertEqual(self.roles(book, '1921'), ['text'])
        self.assertIn(('text', 0, '1921'), blocks(book))

    def test_a_poem_after_the_year_of_the_last_one_is_a_new_block(self):
        def poem(n):
            return [line(600, 300 + k * PITCH, WORDS[(n + k) % len(WORDS)].capitalize() + ' the river ran', width=640 + k % 4 * 50) for k in range(12)]
        book = classify([page(n, poem(n) + [line(600, 300 + 14 * PITCH, '1921', width=130), line(1200, 3300, str(n), LINE, 60)]) for n in range(1, 13)])
        self.assertEqual(sum(text.endswith('1921') for _, _, text in blocks(book)), 12)

    def numbered(self, values):
        # Each page has full text and its number at the foot.
        return classify([page(n, body_page(n).lines + [line(1200, 3300, value, LINE, 90)]) for n, value in enumerate(values, 1)])

    def left(self, book):
        return [p.lines[-1].text for p in book.pages if p.lines[-1].role == 'text']

    def test_the_numbers_of_a_part_and_of_a_scan_that_skips_pages_go(self):
        self.assertEqual(self.left(self.numbered([str(n) for n in [*range(1, 41), *range(1501, 1509)]])), [])
        self.assertEqual(self.left(self.numbered([str(n) for n in range(1501, 1561) if n % 3])), [])

    def test_one_wrong_digit_is_a_misread_page_number(self):
        values = [str(n) for n in range(1601, 1641)]
        values[9], values[19] = '1670', '1920'
        self.assertEqual(self.left(self.numbered(values)), [])

    def test_the_page_numbers_of_a_thick_volume_still_go(self):
        for numbers in ({n: str(1500 + n) for n in range(1, 13)}, {n: str(n) for n in range(1500, 1512)}):
            book = self.pages(numbers, numbers=False, first=min(numbers))
            self.assertEqual({p.lines[-1].role for p in book.pages}, {'page_number'})


class SheetMarks(unittest.TestCase):
    FOOT = 300 + 24 * PITCH + 120

    def kept(self, marks, pages=70, number=lambda n: str(n + 10), title='The River and the Mill'):
        # Each mark is (its texts beside each other) on its page, in the row of the page number.
        made = []
        for n in range(1, pages + 1):
            p = body_page(n)
            p.lines += [line(LEFT + 400 * k, self.FOOT, text, height=24, width=300 if len(text) > 2 else 20) for k, text in enumerate(marks.get(n, ()))]
            if number(n):
                p.lines.append(line(2100, self.FOOT, number(n), height=30, width=60))
            made.append(p)
        if title:
            made[0].lines.insert(0, line(900, 120, title, height=60, width=600))
        book = classify(made)
        return [n for n in marks if any(text in text_of(book) for text in marks[n])]

    def test_a_sheet_number_with_the_short_title_goes(self):
        marks = {n: (f'{k} The river and the mill',) for k, n in enumerate(range(19, 68, 16), 2)}
        self.assertEqual(self.kept(marks), [])
        self.assertEqual(self.kept(marks, number=lambda n: ''), [])
        for size in (8, 12, 24, 32):
            self.assertEqual(self.kept({3 + size * (k - 1): (f'{k} The river and the mill',) for k in (1, 2, 3)}), [], size)

    def test_a_misread_or_a_lost_number_and_a_misread_title_go_with_the_sure_marks(self):
        marks = {19: ('2 The river and the mill',), 35: ('3 The river and tbe mill',), 51: ('.. The river and the mill',), 67: ('5', 'The river and the mill'), 83: ('6 The river and the mill',), 99: ('1 The river and the mill',)}
        self.assertEqual(self.kept(marks, pages=100), [])

    def test_a_small_line_without_the_step_of_the_sheets_stays(self):
        for marks in ({19: ('The river and the mill 2',), 35: ('The river and the mill 3',)},
                      {19: ('1 The same work of the year',), 35: ('1 The same work of the year',), 51: ('2 The same work of the year',), 67: ('1 The same work of the year',)},
                      {19: ('The river and the mill 2',), 35: ('3 The hills in the winter',), 51: ('4 An old letter from home',)},
                      {19: ('River and mill 2',), 34: ('River and mill 3',), 51: ('River and mill 4',)}):
            self.assertEqual(self.kept(marks), list(marks))

    def feet(self, marks, up=0, height=24, foot=FOOT):
        # The mark is the last line of its page, and the first one can stand higher.
        made = [page(n, body_page(n).lines, height=self.FOOT + 150) for n in range(1, 84)]
        for n, text in marks.items():
            made[n - 1].lines.append(line(LEFT, foot - (up if n == min(marks) else 0), text, height=height, width=200))
        made[0].lines.insert(0, line(900, 120, 'The River and the Mill', height=60, width=600))
        book = classify(made)
        return [n for n, text in marks.items() if text in text_of(book)]

    def test_a_mark_that_stands_higher_goes_with_its_exact_number_only(self):
        marks = {n: f'{k}. The river and the mill' for k, n in enumerate(range(17, 82, 16), 2)}
        self.assertEqual(self.feet(marks, up=90), [])
        for text in ('9. The river and the mill', '2. An old letter from home'):
            self.assertEqual(self.feet({**marks, 17: text}, up=90), [17], text)

    def test_a_number_with_a_star_goes_when_the_numbers_go_up_with_the_sheets(self):
        marks = {n: f'{k}* {n + 4}' for k, n in enumerate(range(19, 84, 16), 2)}
        self.assertEqual(self.feet(marks), [])
        # OCR can misread one number, and the others are still the marks.
        self.assertEqual(self.feet({**marks, 51: '9* 55'}), [51])
        for few in ({19: '2* 23', 35: '3* 39'}, {19: '2* 23', 20: '3* 24', 21: '4* 25'}):
            self.assertEqual(self.feet(few), list(few))

    def test_a_small_order_mark_goes_without_a_gap_above_it(self):
        marks = {n: f'{k}.-746' for k, n in enumerate(range(17, 82, 16), 2)}
        below = 300 + 24 * PITCH
        self.assertEqual(self.feet(marks, height=22, foot=below), [])
        self.assertEqual(self.feet(marks, height=LINE, foot=below), list(marks))

    def test_text_that_looks_like_a_mark_stays(self):
        # The pages of these numbers do not fit one sheet size.
        values = {10: '3* 45', 37: '5* 12', 61: '8* 30'}
        self.assertEqual(self.feet(values), list(values))
        titled = {n: f'{k}. The river and the mill' for k, n in enumerate(range(17, 82, 16), 2)}
        self.assertEqual(self.feet({**titled, 17: '2. The river and the mill, p. 12.'}, up=90), [17])

    def test_the_last_line_of_a_small_note_is_no_order_mark(self):
        marks = {13: '3, 1941.', 37: '5, 1941.', 61: '8, 1941.'}
        made = [page(n, body_page(n).lines, height=self.FOOT + 150) for n in range(1, 70)]
        for n, text in marks.items():
            made[n - 1].lines += [line(LEFT, self.FOOT - 30, 'The Letters of the Old Town of London, Nr.', height=24, width=900), line(LEFT, self.FOOT, text, height=24, width=120)]
        shown = text_of(classify(made))
        self.assertEqual([n for n, text in marks.items() if text not in shown], [])

    def test_three_marks_with_the_title_go_in_the_row_of_the_page_number_only(self):
        marks = {19: ('2 The river and the mill',), 34: ('3 The river and the mill',), 51: ('4 The river and the mill',)}
        self.assertEqual(self.kept(marks), [])
        self.assertEqual(self.kept(marks, number=lambda n: ''), list(marks))
        for text in ('1 Smith, History of Rome, p. 45.', '12 May 1987, Vilnius', '1. Ibid., p. 12'):
            self.assertEqual(self.kept({4: (text,)}), [4], text)
        for text in ('1 The River and the Mill, p. 5', '1 mother', '2 Kaunas'):
            self.assertEqual(self.kept({20: (text,), 5: ('Kaunas my mother',)}), [20, 5], text)
        self.assertEqual(self.kept({20: ('2 The River and the Mill',)}), [])
        self.assertEqual(self.kept({20: ('1 river',)}), [20])
        self.assertEqual(self.kept({20: ('1 mother',), 31: ('3 mother',), 5: ('Kaunas my mother',)}), [20, 31, 5])

    def test_captions_and_notes_with_numbers_in_order_stay(self):
        for texts in (('1 pav.', '2 pav.', '3 pav.'), ('Fig. 1', 'Fig. 2', 'Fig. 3'), ('1 Ibid., p. 5', '1 Ibid., p. 6', '2 Ibid., p. 7'), ('1 The hills in winter', '2 The hills in winter', '3 The hills in winter')):
            marks = {n: (text,) for n, text in zip((10, 26, 42), texts)}
            self.assertEqual(self.kept(marks), [10, 26, 42], texts)

    def test_a_series_of_sheets_needs_no_title(self):
        for words in ('J. Smith', 'Order No. 2819'):
            marks = {n: (f'{k} {words}',) for k, n in enumerate(range(19, 84, 16), 2)}
            self.assertEqual(self.kept(marks, title='Tbe Bjver'), [], words)
        marks = {19: ('2 Order No. 2819',), 35: ('3 Order No. 2819',), 51: ('8 Oider Nc. 28I9',), 67: ('5 Order No. 2819',), 83: ('6 Order No. 2819',), 91: ('7 Order No',)}
        self.assertEqual(self.kept(marks, pages=100, title=None), [])

    def test_a_series_without_the_title_needs_its_exact_pages(self):
        for pages in ((19, 35, 51), (19, 34, 52, 67), (19, 35, 51, 70)):
            marks = {n: (f'{k} The hills in winter',) for k, n in enumerate(pages, 2)}
            self.assertEqual(self.kept(marks, title=None), list(marks), pages)
        marks = {n: (f'The hills in winter {k}',) for k, n in enumerate(range(19, 84, 16), 2)}
        self.assertEqual(self.kept(marks, pages=90, title=None), list(marks))
        marks = {n: (f'{k} J. Smith',) for k, n in enumerate(range(19, 84, 16), 2)} | {99: ('1 Smith, History of Rome',), 60: ('A word of the text',)}
        self.assertEqual(self.kept(marks, pages=110, title=None), [99, 60])

    def test_a_note_or_a_list_with_the_words_of_the_mark_stays(self):
        # Each note has a line of small type close above its last line, on the first page of a sheet or on another page.
        def book(words, page_number, rows):
            pages = [body_page(n) for n in range(1, 101)]
            for k, n in enumerate(range(19, 100, 16), 2):
                if n != page_number:
                    pages[n - 1].lines.append(line(LEFT, self.FOOT, f'{k} {words}', height=24, width=300))
            pages[page_number - 1].lines += [line(LEFT, self.FOOT - 36 * (len(rows) - 1 - k), text, height=26, width=900) for k, text in enumerate(rows)]
            return text_of(classify(pages))
        note = '1 a long note about the text that goes to the next line of'
        for words, page_number, rows in (('J. Smith', 67, (note, 'Smith, 1952.')), ('J. Smith', 67, (note, '2 J. Smith, Rome.')), ('J. Smith', 60, ('1 J. Smith',)),
                                         ('The river and the mill', 60, ('1 See The River and the Mill',)),
                                         ('The river and the mill', 96, ('3 Winter Bells', '4 The River and the Mill', '5 The Horses'))):
            text = book(words, page_number, rows)
            self.assertEqual([row for row in rows if row not in text], [], (words, page_number))

    def test_a_similar_line_at_another_place_stays(self):
        pages = []
        for n in range(1, 70):
            p = body_page(n) if n != 3 else page(3, [line(900, 900, 'Anna Smith', height=60), line(900, 1700, 'The river and the mill', height=24, width=500)])
            if n in (19, 35, 51, 67):
                p.lines.append(line(LEFT, self.FOOT, f'{(n - 3) // 16 + 1} The river and the mill', height=24, width=300))
            pages.append(p)
        self.assertEqual(text_of(classify(pages)).count('The river and the mill'), 1)


class Dashes(unittest.TestCase):
    def test_a_spaced_ellipsis_closes(self):
        from calibre_plugins.pdf_ocr.repair import word_repair

        def close(text):
            return word_repair.close_ellipses(f'<html><body><p>{text}</p></body></html>')[0][15:-18]
        for old, new in (('The shop. .. And', 'The shop... And'), ('home.. . And', 'home... And'), ('home. . . And', 'home... And'), ('No! .. Go? ..— Oh?! ..“', 'No!.. Go?..— Oh?!..“'), ('<i>So. ..</i> it', '<i>So...</i> it')):
            self.assertEqual(close(old), new)
        for text in ('The end. ... And', 'The mill . . . . . 12', 'The mill. .. 12', 'The mill. .. <a href="#a. ..">12</a>', 'So... it. And', 'the end. . And', 'one .. two', 'home . .. and'):
            self.assertEqual(close(text), text)

    def test_spaced_hyphens_are_dashes_of_the_language(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        html = '<html><body>\n<p id="page_3">- Labas, - tarė jis. Gerai -</p>\n<p><i>- Ne</i> a-b <a href="x - y">x - y</a></p><p>-1 laipsnis</p>'
        self.assertEqual(word_repair.set_dashes(html, word_repair.dash_mark('lit')),
                         '<html><body>\n<p id="page_3">– Labas, – tarė jis. Gerai –</p>\n<p><i>– Ne</i> a-b <a href="x - y">x – y</a></p><p>-1 laipsnis</p>')

    def test_wide_hyphens_are_em_dashes(self):
        pages = [body_page(n) for n in range(1, 4)]
        letter = model_html.median([w.box[2] / len(w.text) for p in pages for ln in p.lines for w in ln.words
                                     if len(w.text) >= 4 and w.text.isalpha() and w.text.islower()])
        for p in pages:
            for ln in p.lines:
                ln.words.append(book_model.Word('-', (ln.box[0] + ln.box[2], ln.box[1], round(2 * letter), ln.box[3]), '', 90.0))
        self.assertEqual(model_html.dash_mark(book_model.Book('en', pages=pages)), '—')
        for p in pages:
            for ln in p.lines:
                ln.words[-1].box = (ln.box[0], ln.box[1], round(letter), ln.box[3])
        self.assertEqual(model_html.dash_mark(book_model.Book('en', pages=pages)), '–')
        self.assertIsNone(model_html.dash_mark(book_model.Book('en', pages=pages[:0])))

    def test_measured_dash_also_replaces_dashes_of_ocr(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        html = '<body><p>— Taip — tarė.</p>'
        self.assertEqual(word_repair.set_dashes(html, '–', measured=True), '<body><p>– Taip – tarė.</p>')
        self.assertEqual(word_repair.set_dashes(html, '–'), html)

    def test_split_word_with_a_capital_of_the_same_shape_is_joined(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'pamačiau', 'anti', 'semitic', 'różne'}.__contains__
        html = '<body><p>Aš pama-Čiau, ró-Żne, anti-Semitic, Scamell-Katz ir pama-Kiau.</p>'
        splits = {'pama-Čiau', 'ró-Żne', 'anti-Semitic', 'Scamell-Katz', 'pama-Kiau'}
        self.assertEqual(word_repair.join_capital_splits(html, lambda w: known(w.lower()) or known(w), splits),
                         ('<body><p>Aš pamačiau, różne, anti-Semitic, Scamell-Katz ir pama-Kiau.</p>', 2))

    def test_split_word_in_capitals_or_with_a_wrong_capital_is_joined(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'gresnė', 'viii', 'kar', 'tų', 'kartų', 'žmonių', 'goethe', 'goethehaus', 'smurtai', 'tai'}.__contains__
        joins = {'G-RESNĖ': 'G-RESNĖ', 'GR-ESNĖ': 'GRESNĖ', 'V-III': 'V-III', 'VI-II': 'VI-II', 'KAR-TŲ': 'KAR-TŲ', 'žmo-Nių': 'žmonių', 'smur-Tai': 'smur-Tai', 'Goethe-Haus': 'Goethe-Haus', 'žmo-NIŲ': 'žmo-NIŲ'}
        for old, new in joins.items():
            self.assertEqual(word_repair.join_capital_splits(f'<body><p>{old}</p>', lambda w: known(w.lower()), {old}), (f'<body><p>{new}</p>', int(old != new)))

    def test_split_word_with_a_space_is_joined_in_a_table_cell(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'nenorėtumėte', 'makro', 'nei', 'vor', 'und', 'jaunas', 'jau', 'nas'}.__contains__
        html = '<body><table><tr><td>kaip neno- rėtumėte</td><td>makro- nei, Vor- und, jau- nas, neno- Rėtumėte</td></tr></table>'
        self.assertEqual(word_repair.join_spaced_splits(html, lambda w: known(w.lower())), (html.replace('neno- rėtumėte', 'nenorėtumėte'), 1))

    def test_hyphen_of_a_compound_or_a_name_stays(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'kinderen', 'en', 'Goethe', 'Haus', 'Goethehaus', 'unchristian', 'Christian', 'karas', 'vakaras', 'prewar'}.__contains__
        for text in ('kinder- en jeugdboeken', 'va- ka- ras', 'pre-war, pre- war'):
            self.assertEqual(word_repair.join_spaced_splits(f'<body><p>{text}</p>', known), (f'<body><p>{text}</p>', 0))
        for text in ('GOETHE-HAUS', 'un-Christian', 'pre-war, PRE-WAR'):
            self.assertEqual(word_repair.join_capital_splits(f'<body><p>{text}</p>', known, {text.split()[-1]}), (f'<body><p>{text}</p>', 0))
        self.assertEqual(word_repair.join_capital_splits('<body><p>PRE-WAR</p>', known, {'PRE-WAR'}), ('<body><p>PREWAR</p>', 1))

    def test_hyphen_join_does_not_hide_the_ocr_text_from_the_space_repair(self):
        from unittest import mock
        from calibre_plugins.pdf_ocr.repair import spelling, word_repair
        text = 'Jie nenorė tumėte matyti, kaip neno- rėtumėte.'
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, 'a.html')
        word_repair.write(path, f'<html><body><p>{text}</p></body></html>')
        fixer = mock.Mock(recognized=lambda w: w.lower() in ('nenorėtumėte', 'jie', 'matyti', 'kaip'), rank={})
        with mock.patch.object(spelling, 'spell_fixer', return_value=fixer), mock.patch.object(word_repair, '_repair_words', side_effect=lambda html, *_: (html, 0, 0, 0)):
            word_repair.repair_html(path, None, 'lt', mock.Mock(), layer_route=True, scans=frozenset({text}))
        with open(path, encoding='utf-8') as f:
            self.assertIn('Jie nenorė tumėte matyti, kaip nenorėtumėte.', f.read())

    def test_name_in_capitals_loses_the_hyphen_of_a_line_end(self):
        def joins(*texts, extra=''):
            rows = prose(300, 2, last_full=True)
            rows += [line(LEFT, 300 + (2 + k) * PITCH, text, width=RIGHT - LEFT) for k, text in enumerate(texts)]
            return [ref[2] for b in classify([page(1, rows + prose(300 + 12 * PITCH, 5) + [line(LEFT, 2000, extra or 'the end of the day')])]).blocks for ref in b.lines[1:]]
        self.assertIn('glue', joins('and the river ran past the mill of LO-', 'TOSAS and the boys watched it from the bank'))
        # The second part is a word of the book, or the book has the name with its hyphen.
        self.assertNotIn('glue', joins('and the river ran past the mill of KENT-', 'SUSSEX and the boys watched it from the bank', extra='the road to Sussex'))
        self.assertNotIn('glue', joins('and the river ran past the mill of KENT-', 'SUSSEX and the boys watched it from the bank', extra='the road to Kent-Sussex'))
        self.assertNotIn('glue', joins('and the river ran past the mill of KENT-', 'SUSSEX and the boys watched it from the bank', extra='the Kents-Sussexes'))
        self.assertNotIn('glue', joins('and the river ran past the mill of DVD-', 'ROM and the boys watched it from the bank'))
        self.assertNotIn('glue', joins('and the river ran past the mill of L-', 'TOSAS and the boys watched it from the bank'))

    def test_compound_inside_a_line_keeps_its_hyphen(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        html = '<body><p>Die Schiller-Straße.</p>'
        self.assertEqual(word_repair.join_capital_splits(html, lambda w: w.lower() == 'schillerstraße', set()), (html, 0))

    def test_split_at_a_line_end_with_a_capital_is_noted(self):
        lines = prose(300, 8)
        lines[2].text = lines[2].text.rsplit(' ', 1)[0] + ' pama-'
        lines[3].text = 'Čiau ' + lines[3].text
        book = classify([page(1, lines)])
        self.assertIn('pama-Čiau', book.line_splits)

    def test_frequent_word_glued_to_a_rare_word_splits(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'ir', 'jausdama', 'iš', 'eiti', 'išeiti', 'svirduliavęs', 'kur', 'šių'}
        ocr = ['ir'] * 5 + ['iš'] * 5 + ['kur'] * 5 + ['jausdama', 'eiti', 'išeiti', 'svirduliavęs', 'šių',
                                                           'irjausdama', 'išsvirduliavęs', 'kuršių', 'Irjausdama']
        suggest = {'irjausdama': ['ir jausdama'], 'išsvirduliavęs': ['iš svirduliavęs'], 'kuršių': ['Kuršių', 'kur šių']}
        repairs = word_repair.frequent_splits(ocr, [' '.join(ocr)], [], known.__contains__, lambda w: suggest.get(w, []))
        self.assertEqual(repairs, {ocr.index('irjausdama'): 'ir jausdama'})

    def test_one_letter_word_glued_to_a_frequent_word_splits(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'o', 'aš', 'p', 'ar', 'jis'}
        ocr = ['o'] * 5 + ['aš'] * 5 + ['ar'] * 5 + ['p'] * 5 + ['jis'] * 5 + ['oaš', 'par']
        text = 'o aš ar p. jis ' * 5 + 'oaš par'
        repairs = word_repair.frequent_splits(ocr, [text], [], known.__contains__, lambda w: [])
        self.assertEqual(repairs, {ocr.index('oaš'): 'o aš'})

    def test_initial_of_a_name_does_not_split(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'j', 'jis', 'ar'}
        ocr = ['j'] * 5 + ['ar'] * 5 + ['jis'] * 5 + ['jar', 'jjis']
        text = 'J. Jonaitis ar jis ' * 5 + 'jar jjis'
        repairs = word_repair.frequent_splits(ocr, [text], [], known.__contains__, lambda w: ['j jis'])
        self.assertEqual(repairs, {})

    def test_text_layer_word_with_a_space_joins(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'turi', 'tu', 'nesąmonės', 'dar', 'kai', 'imamą', 'mamą', 'ona', 'tai', 'bertai'}
        html = '<body><p>Jis tu ri. Tai nesąm onės. Dar es Salamas, i mamą, On a, ber tai.</p><p>Jis turi.</p>'
        out, joined = word_repair.join_layer_splits(html, known.__contains__)
        self.assertEqual(word_repair.join_layer_splits('<body><p>Jis t u r i, tu.</p>', known.__contains__)[1], 0)
        self.assertEqual((out, joined), ('<body><p>Jis turi. Tai nesąmonės. Dar es Salamas, i mamą, On a, ber tai.</p><p>Jis turi.</p>', 2))

    def test_two_words_that_the_book_prints_apart_stay_apart(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'maybe', 'be', 'turi', 'tu'}

        def joined(apart, together, text='May be'):
            pair = text.replace(' ', '')
            html = '<body>' + f'<p>{text}, he goes.</p>' * apart + f'<p>{pair}, he goes.</p>' * together + '</body>'
            return word_repair.join_layer_splits(html, known.__contains__)[1]
        self.assertEqual(joined(12, 1), 0)
        self.assertEqual(joined(50, 10), 0)
        # A layer error comes at random, so the book has the whole word often too, or the error only a few times.
        self.assertEqual(joined(12, 6), 12)
        self.assertEqual(joined(5, 1), 5)
        self.assertEqual(joined(12, 6, 'Tu ri'), 12)

    def test_a_layer_error_at_one_place_in_a_word_joins_each_time(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'todėl', 'vilnius', 'turbūt', 'būt', 'donžuanas', 'don'}

        def joined(text):
            pair = text.replace(' ', '')
            html = '<body>' + f'<p>Ir {text} eina.</p>' * 40 + f'<p>Ir {pair} eina.</p>' * 3 + '</body>'
            return word_repair.join_layer_splits(html, known.__contains__)[1]
        # One letter alone or two parts that are no words show an error of the font.
        self.assertEqual([joined(t) for t in ('t odėl', 'vil nius')], [40, 40])
        self.assertEqual([joined(t) for t in ('tur būt', 'don Žuanas')], [0, 0])

    def test_copyright_sign_that_ocr_misread_is_repaired(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        html = ('<body><p>Copyright 6 2018, Rachel Cusk</p><p>O Eglė Kirlytė, viršelio dizainas, 2023 G Leidykla „Alma littera“, 2025</p>'
                '<p>6 Urban W. Kryžiaus karas, Vilnius, 2005, p. 179.</p><p>O man 45-eri, 2004.</p>' + '<p>Tekstas.</p>' * 6
                + '<p>O tėvyne mano, 1918</p><p>6 Jonas Jonaitis. Raštai, Vilnius, 2005</p>')
        self.assertEqual(word_repair.fix_copyright(html), (
            '<body><p>Copyright © 2018, Rachel Cusk</p><p>© Eglė Kirlytė, viršelio dizainas, 2023 © Leidykla „Alma littera“, 2025</p>'
            '<p>6 Urban W. Kryžiaus karas, Vilnius, 2005, p. 179.</p><p>O man 45-eri, 2004.</p>' + '<p>Tekstas.</p>' * 6
            + '<p>O tėvyne mano, 1918</p><p>6 Jonas Jonaitis. Raštai, Vilnius, 2005</p>', 3))

    def test_unsure_word_with_one_shape_change_is_repaired(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'mintys', 'tada', 'lolo', 'eina', 'jos', 'ir', 'gema', 'gena'}
        html = '<body><p>' + 'Jos mintys eina, tada gena. ' * 3 + 'Jos minlys eina, lada gema, Minlys ir lolo.</p>'
        out, count = word_repair.fix_shapes(html, known.__contains__, {'minlys', 'Minlys', 'lada', 'gema', 'lolo'}, set('abcdefghijlmnoprstuvyz'))
        # A known word, a capital and a change of the last letter stay, but "lada" goes to "tada".
        self.assertEqual((out[-47:], count), ('Jos mintys eina, tada gema, Minlys ir lolo.</p>', 2))
        sure, _ = word_repair.fix_shapes(html, known.__contains__, set(), set('abcdefghijlmnoprstuvyz'))
        self.assertEqual(sure, html)

    def test_pieces_of_a_spaced_title_join_into_words(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = set('pirmieji metai kareivis kare iv perka knygą susitiks sus it jie dar akis ir mes karas taika ne darbas nedarbas knyga knygai apsakymai '
                    'der berg ruft derber gruft we are all one areal lone a away way out eta plan bora or b'.split())

        def join(title, text=''):
            out, _ = word_repair.join_spaced_titles(f'<body><h2>{title}</h2><p>{text}</p></body>', known.__contains__)
            return re.search('<h2>(.*?)</h2>', out).group(1)
        lt = 'Jie ir mes, kareivis, akis ir karas ir taika. '
        for title, text, joined in (('P IR M IE J I METAI', '', 'PIRMIEJI METAI'), ('KARE IV IS PERKA KNYGĄ', lt, 'KAREIVIS PERKA KNYGĄ'),
                                    ('JIE DAR SUS IT IK S', lt, 'JIE DAR SUSITIKS'), ('MES IR A K IS', lt, 'MES IR AKIS'),
                                    ('K a r a s i r t a i k a', lt, 'Karas ir taika'), ('D E R B E R G R U F T', 'Der Berg ruft. ', 'DER BERG RUFT'),
                                    ('W E A R E A L L O N E', 'We are all one. ', 'WE ARE ALL ONE')):
            self.assertEqual(join(title, text), joined)
        # Whole words, one odd letter, initials and unknown pieces stay, and so does a word that the text does not have.
        for title in ('NE DARBAS', 'KNYGA I', 'KNYGA V', 'J. K. AKIS', 'X QR KNYGA', 'Ne dar bas', 'A WAY OUT', 'PLAN B OR A', 'E T A HOFFMANN', 'I T KARAS', 'D E R B E R G R U F T'):
            self.assertEqual(join(title), title)
        # One join needs an example of the word in the text.
        self.assertEqual([join('APSAKYM AI'), join('APSAKYM AI', 'Šie apsakymai yra trumpi.')], ['APSAKYM AI', 'APSAKYMAI'])
        self.assertIn('<p>P IR M IE J I', word_repair.join_spaced_titles('<body><p>P IR M IE J I METAI</p></body>', known.__contains__)[0])

    def test_digit_in_a_word_in_capitals_becomes_a_letter(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'žmogus', 'žemė', 'išmuštas', 'veidrodžio', 'skyrius', 'įskyrius', 'miškai', 'sala', 'šala', 'covidas', 'šiems', 'loten'}
        words = {'2MOGUS': 'ŽMOGUS', 'I5MU5TAS': 'IŠMUŠTAS', 'VEIDROD2IO': 'VEIDRODŽIO', '„2EMĖ“': '„ŽEMĖ“'}
        # A number before a word, a note mark, a code, small letters and two known words stay.
        same = ['1SKYRIUS', 'MIŠKA1', 'COVID19', 'H2O', '2emė', '5ALA', '5IEMS', '10TEN', '1941', 'A4', '2-MOGUS', '15.2MOGUS']
        out, count = word_repair.fix_capital_digits('<body><p>' + ' '.join([*words, *same]) + '</p>', known.__contains__, set('abcdefghijklmnoprstuvyzžšįėą'))
        self.assertEqual((out, count), ('<body><p>' + ' '.join([*words.values(), *same]) + '</p>', 4))

    def test_unsure_word_without_its_mark_is_repaired(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'žodis', 'rašyti', 'įtaka', 'metų', 'marą'}
        clear = {'Mara': 'Marą', 'zodis': 'žodis', 'Itaka': 'Įtaka', 'Rasyti': 'Rašyti', 'metų': 'metų'}
        html = '<body><p>Itaka ir zodis, Rasyti metų nežinia, įtaka. Mara.</p>'
        out, count = word_repair.fix_marks(html, known.__contains__, {'zodis', 'Itaka', 'metų', 'nežinia', 'Mara'}, clear.get)
        # A word that OCR read well, a known word, a word without a clear form and a possible name stay.
        self.assertEqual((out, count), ('<body><p>Įtaka ir žodis, Rasyti metų nežinia, įtaka. Mara.</p>', 2))

    def test_short_word_before_a_full_stop_keeps_its_letters(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        html = '<body><p>Zr. op. ost., p. 5, ost ir ost. Jis</p>'
        out, count = word_repair.fix_marks(html, {'ošt'}.__contains__, {'ost'}, {'ost': 'ošt'}.get)
        # At the end of a sentence, a short word is a usual word.
        self.assertEqual((out, count), ('<body><p>Zr. op. ost., p. 5, ošt ir ošt. Jis</p>', 2))

    def test_short_word_of_a_foreign_title_keeps_its_letters(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        html = '<body><p>Costa del Sol, jis del jo, del Sol</p>'
        out, count = word_repair.fix_marks(html, {'dėl', 'jis', 'jo'}.__contains__, {'del'}, {'del': 'dėl'}.get)
        self.assertEqual((out, count), ('<body><p>Costa del Sol, jis dėl jo, dėl Sol</p>', 2))

    def test_text_layer_word_with_a_new_capital_does_not_replace_a_word(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'jis', 'Kure', 'kūrė', 'namus', 'Išėjo'}
        # OCR can read the capital "I" as a small "l", and that word takes the capital back.
        self.assertEqual(word_repair.layer_repairs(['jis', 'kurė', 'namuss', 'lšėjo'], ['jis', 'Kure', 'namus', 'Išėjo'], known.__contains__), {2: 'namus', 3: 'Išėjo'})

    def test_lost_mark_is_repaired_before_the_word_splits(self):
        from types import SimpleNamespace
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'tak', 'ze', 'także', 'jest'}
        fixer = SimpleNamespace(recognized=known.__contains__, valid={'takze': 'także'}.get, suggest=lambda w: [])
        html = '<body><p>' + 'jest tak ze jest ' * 5 + 'jest takze jest</p></body>'
        out, _, marks, splits = word_repair._repair_words(html, None, fixer, {'takze'})
        self.assertEqual((out.count('także'), marks, splits), (1, 1, 0))

    def test_lone_letter_that_ocr_misread_is_repaired(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        known = {'į', 'namus', 'x', 'eina'}
        html = '<body><p>' + 'Jis eina į namus. ' * 20 + 'Jis eina j namus, o x eina, J. Jonaitis.</p>' + '<p>ir x eina</p>' * 5
        out, count = word_repair.fix_lone_letters(html, known.__contains__, lambda c: {'j': ['į', 'ĵ'], 'x': ['į']}.get(c, []))
        self.assertEqual((out[-44 - 5 * len('<p>ir x eina</p>'):-5 * len('<p>ir x eina</p>')], count), ('Jis eina į namus, o x eina, J. Jonaitis.</p>', 1))

    def test_small_letter_read_as_a_capital_is_repaired(self):
        # The mark of the small "ž" stays at the top of the stems, but the mark of the capital "Ž" rises above them.
        def row(y, words):
            boxes = [book_model.Word(t, (300 + 200 * k, y - rise, 180, 40 + rise), '', 90.0) for k, (t, rise) in enumerate(words)]
            return book_model.Line((300, y, 200 * len(words), 40), ' '.join(t for t, _ in words), boxes)
        small = row(300, [('mano', -10), ('tik', 0), ('dabar', 0), ('Žmonės', 0), ('ir', 0)])
        capital = row(400, [('mano', -10), ('tik', 0), ('dabar', 0), ('Žmonės', 12), ('ir', 0)])
        start = row(500, [('Žmonės', 0), ('tik', 0), ('dabar', 0), ('žmonės', 0), ('ir', 0)])
        common = row(600, [('žmonės', 0)] * 16)
        sure = [row(900 + 100 * k, [('tik.', 0), ('Šalia', 12), ('dabar', 0)]) for k in range(5)]
        twice = row(700, [('Žmonės', 12), ('tik', 0), ('dabar', 0), ('Žmonės', 0), ('ir', 0)])
        below = row(800, [('mano', -10), ('tik', 0), ('dabar', 0), ('Şimdi', 0), ('ir', 0), ('şimdi', 0), ('şimdi', 0)])
        book = book_model.Book('lt', pages=[page(1, [small, capital, start, common, twice, below] + sure)])
        self.assertEqual(model_html._inner_capitals(book), 2)
        self.assertEqual(twice.text, 'Žmonės tik dabar žmonės ir')
        self.assertEqual(below.words[3].text, 'Şimdi')
        self.assertEqual((small.text, small.words[3].text), ('mano tik dabar žmonės ir', 'žmonės'))
        self.assertEqual((capital.words[3].text, start.words[0].text), ('Žmonės', 'Žmonės'))

    def test_russian_gets_the_em_dash(self):
        from calibre_plugins.pdf_ocr.repair import word_repair
        self.assertEqual(word_repair.dash_mark('rus'), '—')
        self.assertEqual(word_repair.dash_mark('lit+eng'), '–')


class PageOffset(unittest.TestCase):
    def test_heads_with_page_numbers_give_the_offset(self):
        pages = []
        for n in range(1, 7):
            p = body_page(n, top=400)
            head = f'{n + 10} THE BOOK TITLE' if n % 2 == 0 else f'CHAPTER ONE {n + 10}'
            p.lines.insert(0, line(LEFT, 250, head, height=30, width=700))
            pages.append(p)
        book = classify(pages)
        self.assertEqual((book.page_offset, book.page_last), (-10, 6))
        self.assertEqual([p.lines[0].role for p in book.pages], ['running_head'] * 6)

    def test_page_numbers_between_marks_give_the_offset(self):
        pages = []
        for n in range(1, 7):
            p = body_page(n, top=400)
            head = f'— {n + 10} —' if n % 2 == 0 else f'< {n + 10} >'
            p.lines.insert(0, line(1100, 250, head, height=30, width=200))
            pages.append(p)
        book = classify(pages)
        self.assertEqual((book.page_offset, book.page_last), (-10, 6))
        self.assertEqual([p.lines[0].role for p in book.pages], ['page_number'] * 6)

    def test_chapter_numbers_at_the_indent_are_headings(self):
        def book(numbers, x=LEFT + 60):
            pages = [page(n, prose(300, 8, first=n) + [line(x, 300 + 10 * PITCH, t, width=30)] + prose(300 + 12 * PITCH, 8, first=n + 3)) for n, t in zip(range(1, 60, 3), numbers)]
            return [text for kind, _, text in blocks(classify(pages)) if kind == 'section_header']
        # The second part starts at 2, because OCR lost its first number.
        parts = [str(n) for n in (2, 3, 4, 5, 6, 2, 3, 4, 5, 6, 7, 8, 9)]
        self.assertEqual(book(parts), parts)
        roman = ['I', 'II', 'III', 'IV', 'v', 'VI', 'VII']
        self.assertEqual(book(roman), [t.upper() for t in roman])
        self.assertEqual(book(['1', '2', '3']), [])
        self.assertEqual(book(parts, x=LEFT + 600), [])
        both = [str(n) for n in (1, 2, 3, 4, 5, 6, 2, 3, 4, 5, 6, 7, 8, 9)]
        self.assertEqual(book(both), both)
        self.assertEqual(book([str(3 * n) for n in range(1, 9)]), [])
        self.assertEqual(book([f'{n})' for n in range(1, 9)]), [])

    def test_exercises_of_a_textbook_page_are_no_chapters(self):
        def exercises(n):
            return page(n, [ln for k in range(6) for ln in [line(LEFT, 300 + 8 * k * PITCH, str(k + 1), width=30)] + prose(300 + (8 * k + 2) * PITCH, 4, first=n + k)])
        self.assertEqual([b for b in blocks(classify([exercises(n) for n in range(1, 13)])) if b[0] == 'section_header'], [])

    def test_roman_section_numbers_at_the_top_of_pages_stay(self):
        def opened(number, head):
            return page(number, [line(LEFT, 150, head, width=40)] + prose(300, 12))
        sections = ['II', 'III', 'IV', 'II', 'III', 'IV', 'V', 'II', 'III']
        book = classify([opened(n, head) for n, head in enumerate(sections, 1)])
        self.assertEqual([p.lines[0].role for p in book.pages], ['text'] * 9)
        mixed = ['II', 'III', 'IV', 'V', 'VI', 'VII'] + ['II'] * 5
        book = classify([opened(n, head) for n, head in enumerate(mixed, 1)])
        self.assertEqual([p.lines[0].role for p in book.pages], ['text'] * 6 + ['running_head'] * 5)
        parts = ['II'] * 5 + ['III'] * 5 + ['IV'] * 5
        book = classify([opened(n, head) for n, head in enumerate(parts, 1)])
        self.assertEqual({p.lines[0].role for p in book.pages}, {'running_head'})

    def test_running_head_of_three_rows_in_the_type_of_the_text(self):
        # A name in three rows at the corner repeats on each page, so its rows go also where they have the size of the text.
        pages = []
        for n in range(1, 9):
            size = 25 if n <= 4 else LINE
            p = body_page(n, top=320)
            p.lines[:0] = [line(40, 120, 'EDGAR', size, 130), line(40, 180, 'ALLAN', size, 130), line(40, 240, 'POE', size, 70)]
            pages.append(p)
        book = classify(pages)
        self.assertEqual([ln.role for p in book.pages for ln in p.lines[:3]], ['running_head'] * 24)
        self.assertEqual({p.lines[3].role for p in book.pages}, {'text'})

    def test_head_with_ocr_errors_is_the_known_head(self):
        # OCR reads the small capitals of one head in other ways on a few pages, and a taller misread is still the head.
        pages = []
        for n in range(1, 13):
            p = body_page(n, top=320)
            text = {5: 'RPRACHEL CUSsK', 9: 'RACHEĖL CUuUsK'}.get(n, 'RACHEL CUSK')
            p.lines.insert(0, line(900, 120, text, 38 if n in (5, 9) else 25, 500))
            pages.append(p)
        book = classify(pages)
        self.assertEqual([p.lines[0].role for p in book.pages], ['running_head'] * 12)

    def test_title_with_another_word_than_the_head_stays_text(self):
        # A line on one page with another word than the head, such as the next chapter title, is not a misread of the head.
        pages = []
        for n in range(1, 13):
            p = body_page(n, top=320)
            p.lines.insert(0, line(900, 120, 'CHAPTER TWO' if n == 12 else 'CHAPTER ONE', 25, 500))
            pages.append(p)
        book = classify(pages)
        self.assertEqual(book.pages[11].lines[0].role, 'text')

    def test_contents_line_with_a_head_title_stays_text(self):
        # A line with more words around the title of a head, such as a contents line, is not a misread of the head.
        pages = []
        for n in range(1, 13):
            p = body_page(n, top=320)
            p.lines.insert(0, line(900, 120, 'III KNYGA. RACHEL CUSK' if n == 5 else 'RACHEL CUSK', 25, 500))
            pages.append(p)
        book = classify(pages)
        self.assertEqual(book.pages[4].lines[0].role, 'text')

    def test_notes_group_title_below_the_notes_head(self):
        # A chapter head of other pages can stand below the notes head as the title of a notes group, and it stays text.
        pages = [body_page(n, top=320) for n in range(1, 25)]
        for n in (3, 5, 7, 9):
            pages[n - 1].lines.insert(0, line(900, 120, 'FIRST CHAPTER', 25, 500))
        for n in range(20, 24):
            pages[n - 1].lines.insert(0, line(1000, 120, 'NOTES', LINE, 300))
        pages[20].lines.insert(1, line(900, 180, 'FIRST CHAPTER', LINE, 500))
        book = classify(pages)
        self.assertEqual([ln.role for ln in book.pages[20].lines[:2]], ['running_head', 'text'])

    def test_title_below_a_head_of_the_whole_book(self):
        # A story head of other pages that never stood below the book head is the title of the story here, and it stays text.
        pages = []
        for n in range(1, 13):
            p = body_page(n, top=320)
            p.lines.insert(0, line(300, 120, 'EDGAR ALLAN POE', 25 if n != 2 else LINE, 500))
            if n in (3, 5, 7, 9):
                p.lines.insert(1, line(1500, 120, 'THE RAVEN', 25, 400))
            pages.append(p)
        pages[1].lines.insert(1, line(900, 180, 'THE RAVEN', LINE, 400))
        book = classify(pages)
        self.assertEqual([ln.role for ln in book.pages[1].lines[:2]], ['running_head', 'text'])

    def test_head_rows_stop_at_a_body_line_beside_a_head(self):
        # A body line in the band of a head shows that the page text starts there, so the rows below stay text.
        pages = []
        for n in range(1, 9):
            p = body_page(n, top=320)
            p.lines[:0] = [line(40, 120, 'EDGAR', 25 if n <= 4 else LINE, 130), line(40, 180, 'ALLAN', 25, 130)]
            pages.append(p)
        pages[6].lines.insert(1, line(900, 120, 'the river ran past the old mill and the boys', LINE, 1200))
        book = classify(pages)
        self.assertEqual(book.pages[6].lines[2].role, 'text')

    def test_roman_numbers_of_the_front_matter(self):
        # OCR reads a small i as l, so "ili" is page iii, but a chapter number on a later page is not a page number.
        pages = [page(n, prose(300, 6)) for n in range(1, 3)]
        for n, mark in ((3, 'ili'), (4, 'iv'), (5, 'v'), (6, 'vi')):
            pages.append(page(n, prose(300, 20) + [line(1200, 300 + 21 * PITCH, mark, width=60)]))
        for n in range(7, 13):
            p = body_page(n)
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(n - 6), width=60))
            pages.append(p)
        pages[8].lines.insert(0, line(1200, 150, 'II', width=60))
        # A part title page has only its large number, which is a heading.
        pages[0] = page(1, [line(1000, 1200, 'I', height=90, width=80)])
        pages[1] = page(2, [line(1000, 1200, 'II', height=90, width=80)])
        book = classify(pages)
        self.assertEqual((book.page_offset, book.page_last, book.page_roman), (6, 12, (0, True)))
        self.assertEqual([p.lines[-1].role for p in book.pages[2:6]], ['page_number'] * 4)
        self.assertEqual(book.pages[8].lines[0].role, 'text')
        self.assertEqual([p.lines[0].role for p in book.pages[:2]], ['text', 'text'])

    def marks(self, *parts):
        return {page: {offset} for first, last, offset in parts for page in range(first, last + 1)}

    def test_parts_of_a_book_with_blank_pages_that_the_scan_skips(self):
        marks = self.marks((5, 40, 4), (43, 80, 2), (81, 90, 1))
        del marks[60]
        self.assertEqual(model_furniture.offset_parts(marks), ((5, 40, 4), (43, 80, 2), (81, 90, 1)))

    def test_misread_page_numbers_make_no_part(self):
        # The digit 2 of nine pages reads as 9, so their numbers are higher than the numbers after them.
        self.assertEqual(model_furniture.offset_parts(self.marks((1, 120, 0), (121, 129, -70), (130, 180, 0))), ((1, 180, 0),))
        self.assertEqual(model_furniture.offset_parts(self.marks((1, 60, 0), (61, 63, -5))), ((1, 60, 0),))
        self.assertEqual(model_furniture.offset_parts(self.marks((1, 120, 0), (121, 129, -70), (130, 135, 0))), ((1, 135, 0),))
        self.assertEqual(model_furniture.offset_parts(self.marks((1, 29, 0), (30, 39, -50))), ((1, 29, 0),))
        self.assertEqual(model_furniture.offset_parts(self.marks((1, 120, 0), (121, 129, -5), (130, 134, 0))), ((1, 134, 0),))

    def test_a_second_number_on_the_pages_makes_no_part(self):
        # Each page has a year that goes up too, and page 30 lost its page number.
        marks = {n: {0, -1900} for n in range(1, 61)}
        marks[30] = {-1900}
        self.assertEqual(model_furniture.offset_parts(marks), ((1, 60, 0),))

    def test_a_preface_with_its_own_numbers_is_no_part(self):
        self.assertEqual(model_furniture.offset_parts(self.marks((5, 8, 4), (9, 100, 8))), ((9, 100, 8),))

    def test_pages_that_the_scan_has_twice_start_a_part(self):
        self.assertEqual(model_furniture.offset_parts(self.marks((8, 75, -2), (76, 93, 0))), ((8, 75, -2), (76, 93, 0)))

    def test_a_book_with_two_offsets_marks_all_page_numbers(self):
        pages = []
        for n in range(1, 25):
            p = body_page(n)
            p.lines.append(line(1200, 300 + 24 * PITCH + 120, str(n + 10 if n <= 12 else n + 13), width=60))
            pages.append(p)
        book = classify(pages)
        self.assertEqual((book.page_parts, book.page_last), (((1, 12, -10), (13, 24, -13)), 24))
        self.assertEqual((book.offset_at(12), book.offset_at(13)), (-10, -13))
        self.assertEqual([p.lines[-1].role for p in book.pages], ['page_number'] * 24)

    def spreads(self, first=11):
        pages = []
        for n in range(1, 13):
            p = page(n, prose(300, 20))
            p.width, p.height = 3600, 2400
            p.lines = [line(x, 300 + k * PITCH, 'the river ran past the old mill and the boys', width=1300) for x in (200, 2050) for k in range(24)]
            y = 300 + 24 * PITCH + 90
            p.lines += [line(200, y, str(first + 2 * n), width=60), line(3290, y, str(first + 2 * n + 1), width=60)]
            pages.append(p)
        return pages

    def test_two_page_numbers_of_a_spread_are_no_text(self):
        pages = self.spreads()
        # OCR misread two numbers, a table has a number at the edge, and a short last line of text has a year.
        pages[4].lines[-1].text, pages[5].lines[-2].text = '27', '2S)'
        pages[6].lines[30].text = '1960'
        pages[7].lines[-1] = line(3290, 300 + 24 * PITCH + 90, '1984', width=60)
        book = classify(pages)
        self.assertEqual([[ln.role for ln in p.lines[-2:]] for k, p in enumerate(book.pages) if k != 7], [['page_number'] * 2] * 11)
        self.assertEqual([book.pages[6].lines[30].role, book.pages[7].lines[-1].role, book.page_offset], ['text', 'text', None])

    def test_numbers_in_a_wide_table_stay(self):
        # The rows and the quantities stand at the edges, and the page number stands in the middle of the foot.
        pages = []
        for n in range(1, 16):
            p = page(n, [line(x, 300 + k * PITCH, str(v), width=60) for k in range(20) for x, v in ((200, k + 1), (3290, 1 + (k * 7 + n) % 30))])
            p.width, p.height = 3600, 2400
            p.lines.append(line(1780, 2200, str(n + 10), width=60))
            pages.append(p)
        self.assertEqual(model_furniture.mark_spread_numbers(book_model.Book('en', pages=pages)), 0)

    def test_two_numbered_items_on_a_wide_page_stay(self):
        pages = self.spreads()
        for n, p in enumerate(pages):
            p.lines.append(line(1780, 2350, str(n + 5), width=60))
        self.assertEqual(model_furniture.mark_spread_numbers(book_model.Book('en', pages=pages)), 0)

    def test_numbers_that_go_up_by_one_are_no_spread(self):
        pages = self.spreads()
        for n, p in enumerate(pages):
            p.lines[-2:] = [line(200, 300 + 24 * PITCH + 90, str(n + 5), width=60)]
        self.assertEqual(model_furniture.mark_spread_numbers(book_model.Book('en', pages=pages)), 0)

    def test_printed_pages_of_the_parts(self):
        from calibre_plugins.pdf_ocr.repair.structure import _printed_pages
        found = dict(_printed_pages(1, -4, 20, ((1, 10, -4), (13, 20, -6))))
        # The printed pages 15 to 18 stand between the parts.
        self.assertEqual([found[n] for n in (14, 15, 16, 17, 18, 19, 26)], [10, 11, 11, 12, 12, 13, 20])
        # Two printed pages on each PDF page give two entries to it.
        spread = dict(_printed_pages(1, 0, 60, ((1, 10, 0), (30, 60, -20))))
        self.assertEqual((spread[30], spread[50]), (20, 30))
        # A page that the scan has twice gets one entry.
        self.assertEqual([p for p, _ in _printed_pages(1, -2, 20, ((1, 10, -2), (11, 20, 0)))], list(range(1, 21)))

    def test_page_map_with_roman_pages(self):
        import tempfile
        from calibre_plugins.pdf_ocr.repair import structure
        with tempfile.TemporaryDirectory() as folder:
            index, opf = os.path.join(folder, 'index.html'), os.path.join(folder, 'content.opf')
            def run(names):
                with open(index, 'w', encoding='utf-8') as f:
                    f.write(''.join(f'<p id="page_{n}">x</p>' for n in range(1, 13)))
                with open(opf, 'w', encoding='utf-8') as f:
                    f.write('<package><manifest></manifest><spine></spine></package>')
                structure._page_names = lambda: names
                structure.add_page_map(opf, index, 6, 12, Log(), (0, True))
                with open(os.path.join(folder, 'page-map.xml'), encoding='utf-8') as f:
                    return re.findall(r'name="([^"]+)" href="index.html#page_(\d+)"', f.read())
            names = structure._page_names
            try:
                # calibre 9.20 numbers the EPUB 3 page list by place, so the list starts at page 1 there.
                self.assertEqual(run(False)[0], ('1', '7'))
                self.assertEqual(run(True)[:7], [('i', '1'), ('ii', '2'), ('iii', '3'), ('iv', '4'), ('v', '5'), ('vi', '6'), ('1', '7')])
            finally:
                structure._page_names = names

    def test_page_map_of_a_pdf_that_starts_at_a_later_page(self):
        import tempfile
        from calibre_plugins.pdf_ocr.repair import structure
        with tempfile.TemporaryDirectory() as folder:
            index, opf = os.path.join(folder, 'index.html'), os.path.join(folder, 'content.opf')
            def run(names):
                with open(index, 'w', encoding='utf-8') as f:
                    f.write(''.join(f'<p id="page_{n}">x</p>' for n in range(1, 13)))
                with open(opf, 'w', encoding='utf-8') as f:
                    f.write('<package><manifest></manifest><spine></spine></package>')
                structure._page_names = lambda: names
                structure.add_page_map(opf, index, -49, 12, Log())
                with open(os.path.join(folder, 'page-map.xml'), encoding='utf-8') as f:
                    return re.findall(r'name="([^"]+)" href="index.html#page_(\d+)"', f.read())
            names = structure._page_names
            try:
                # The first PDF page has the printed number 50, so pages 1 to 49 are not in the PDF.
                self.assertEqual(run(False)[:2], [('1', '1'), ('2', '1')])
                self.assertEqual(run(True), [(str(n), str(n - 49)) for n in range(50, 62)])
            finally:
                structure._page_names = names

    def test_dialogue_line_gives_no_page_number(self):
        # A dialogue line starts with a dash, so its number is a word of the text, not a page number.
        self.assertEqual(model_furniture._end_numbers('— 45 metai praėjo, — tarė jis.'), set())
        self.assertEqual(model_furniture._end_numbers('— 12 —'), {12})
        self.assertEqual(model_furniture._end_numbers('< 30 >'), {30})


class PictureLabels(unittest.TestCase):
    def heads(self, lines, share=0.6):
        photo = page(2, lines)
        photo.pictures = [book_model.Picture((0, 0, WIDTH, round(share * HEIGHT)), 'photo.jpg')]
        return [text for kind, _, text in blocks(classify([body_page(1), photo, body_page(3), body_page(4)])) if kind == 'section_header']

    def test_a_bold_caption_of_a_photo_is_no_heading(self):
        caption = line(900, 2600, 'The keeper of the lighthouse', style='b')
        self.assertEqual(self.heads([caption]), [])
        self.assertEqual(self.heads([caption], share=0.05), ['The keeper of the lighthouse'])

    def test_a_part_title_with_a_picture_stays_a_heading(self):
        self.assertEqual(self.heads([line(900, 2600, 'The long journey', height=round(1.5 * LINE))]), ['The long journey'])

    def test_small_labels_of_a_map_are_no_headings(self):
        labels = [line(300 + 200 * k, 200 + 250 * k, name, height=round(0.7 * LINE), style='b') for k, name in enumerate(('NORTH SEA', 'OLD HARBOUR', 'SALT ISLAND'))]
        self.assertEqual(self.heads(labels), [])

    def test_a_label_inside_a_picture_beside_much_text_is_no_heading(self):
        label = line(900, 400, 'NORTH SEA', height=round(0.6 * LINE), style='b')
        self.assertEqual(self.heads([label] + prose(1400, 12), share=0.35), [])

    def test_a_label_in_a_small_ornament_stays_a_heading(self):
        label = line(900, 200, 'CHAPTER FIVE', height=round(0.8 * LINE), style='b')
        self.assertEqual(self.heads([label] + prose(1000, 14), share=0.12), ['CHAPTER FIVE'])

    def test_titles_in_small_type_stay_headings(self):
        # A chapter label, and a subheading on a page with text.
        small = round(0.8 * LINE)
        self.assertEqual(self.heads([line(900, 2600, 'Chapter 5', height=small, style='b')]), ['Chapter 5'])
        lines = prose(1400, 6) + [line(900, 1400 + 8 * PITCH, 'The old harbour', height=small, style='b')] + prose(1400 + 11 * PITCH, 6)
        self.assertEqual(self.heads(lines, share=0.35), ['The old harbour'])

    def test_a_bold_title_between_text_stays_a_heading(self):
        lines = [line(900, 2000, 'The old harbour', style='b')] + prose(2000 + 4 * PITCH, 8)
        self.assertEqual(self.heads(lines), ['The old harbour'])


class Insets(unittest.TestCase):
    SMALL = round(0.93 * LINE)

    def book(self, inset, height=SMALL, width=500, beside=True):
        # The text is a narrow column, and the inset stands at the right of it.
        text = [dataclasses.replace(ln, box=(LEFT, ln.box[1], 1200, ln.box[3])) for ln in prose(300, 24, last_full=True)]
        if not beside:
            text = [ln for ln in text if ln.box[1] < 300 + 8 * PITCH or ln.box[1] > 300 + 15 * PITCH]
        small = [line(1600, 300 + 8.4 * PITCH + 0.9 * PITCH * k, t, height=height, width=width) for k, t in enumerate(inset)]
        return classify([body_page(1), page(2, sorted(text + small, key=lambda ln: ln.box[1])), body_page(3), body_page(4)])

    def insets(self, book):
        return [text for kind, _, text in blocks(book) if kind == 'inset']

    def test_an_inset_goes_after_the_paragraph(self):
        book = self.book(['The old mill stands', 'on the river bank', 'and no one lives there.'])
        self.assertEqual(self.insets(book), ['The old mill stands on the river bank and no one lives there.'])
        found = [(kind, text) for kind, _, text in blocks(book)]
        k = next(k for k, (kind, _) in enumerate(found) if kind == 'inset')
        self.assertTrue(found[k - 1][1].rstrip().endswith('.'), found[k - 1])
        self.assertIn('class="ocr-inset"', model_writer.write_html(book))
        self.assertIn('The old mill stands', model_writer.plain(book, 'Title'))

    def test_a_line_with_a_large_first_letter_belongs_to_the_inset(self):
        text = [dataclasses.replace(ln, box=(LEFT, ln.box[1], 1200, ln.box[3])) for ln in prose(300, 24)]
        small = [line(1600, 300 + 8 * PITCH, 'The old mill', height=round(1.8 * LINE), width=500), line(1600, 300 + 9.5 * PITCH, 'stands on the river', height=self.SMALL, width=500),
                 line(1600, 300 + 10.4 * PITCH, 'bank.', height=self.SMALL, width=150)]
        book = classify([body_page(1), page(2, sorted(text + small, key=lambda ln: ln.box[1])), body_page(3), body_page(4)])
        self.assertEqual(self.insets(book), ['The old mill stands on the river bank.'])

    def test_other_lines_are_no_insets(self):
        rows = ['The old mill stands', 'on the river bank', 'and no one lives there.']
        # The type of the text, one line, and lines without text beside them.
        for other in (self.book(rows, height=LINE), self.book(rows[:1]), self.book(rows, beside=False), self.book(['23', '24', '26', '31']), self.book(['mill', 'river.']),
                     self.book(['* ' + rows[0]] + rows[1:]), self.book([t.upper() for t in rows])):
            self.assertEqual(self.insets(other), [])

    def column(self, x, y, *texts, step=0.9, width=500):
        return [line(x, round(y + step * PITCH * k), t, height=self.SMALL, width=width) for k, t in enumerate(texts)]

    def second(self, lines):
        return classify([body_page(1), page(2, sorted(lines, key=lambda ln: ln.box[1])), body_page(3), body_page(4)])

    def test_an_inset_beside_the_first_line_stays_below_the_title(self):
        text = prose(520, 20, right=1500)
        title = line(LEFT, 300, 'THE OLD HARBOUR', height=70, width=900, style='b')
        found = [kind for kind, _, _ in blocks(self.second([title] + text + self.column(1600, 515, 'The old mill stands', 'on the river bank', 'and no one lives there.')))]
        self.assertLess(found.index('section_header'), found.index('inset'))

    def test_names_and_cells_beside_their_lines_stay(self):
        names = self.column(LEFT, 300, *['Anna Miller', 'Peter Miller'] * 10, step=1, width=260)
        speeches = [line(LEFT + 320, 300 + k * PITCH, 'We went to the river and the mill was there.', width=1500) for k in range(20)]
        self.assertEqual(self.insets(self.second(names + speeches)), [])

    def test_a_quote_in_one_of_two_columns_stays_in_its_place(self):
        for x in (LEFT, LEFT + 980):
            columns = [ln for left in (LEFT, LEFT + 980) for ln in prose(300, 30, left=left, right=left + 900) if left != x or not 9 <= (ln.box[1] - 300) / PITCH <= 14]
            quote = self.column(x + 100, 300 + 11 * PITCH, 'The wind came over the hill', 'and the boys went home', 'to sleep in the mill.', width=700)
            self.assertEqual(self.insets(self.second(columns + quote)), [], x)

    def test_a_large_first_line_goes_to_one_inset(self):
        lines = prose(300, 24, right=1500) + [line(1560, 300 + 8 * PITCH, 'The Old', height=72, width=600)]
        lines += self.column(1560, 300 + 9.6 * PITCH, 'The old mill stands', 'on the river bank', 'and no one', width=280)
        lines += self.column(1870, 300 + 9.6 * PITCH, 'She came home', 'to the big river', 'and saw the boat.', width=290)
        self.assertEqual(' '.join(self.insets(self.second(lines))).count('The Old'), 1)

    def test_a_note_mark_in_an_inset_has_a_link(self):
        inset = self.column(1600, 700, 'The old mill stands', 'on the river bank1', 'and no one lives there.')
        note = line(LEFT, 300 + 22 * PITCH, '1 The book of the mill.', height=28, width=900)
        out = model_writer.write_html(self.second(prose(300, 20, right=1500) + inset + [note]))
        self.assertIn('class="ocr-inset"', out)
        self.assertIn('href="#note_', out)

    def test_a_second_text_in_a_wide_column_stays(self):
        text = [dataclasses.replace(ln, box=(LEFT, ln.box[1], 900, ln.box[3])) for ln in prose(300, 24)]
        other = [dataclasses.replace(ln, box=(LEFT + 950, ln.box[1], 930, self.SMALL)) for ln in prose(300, 24)]
        book = classify([body_page(1), page(2, sorted(text + other, key=lambda ln: ln.box[1])), body_page(3), body_page(4)])
        self.assertEqual(self.insets(book), [])


class PhotoCaptions(unittest.TestCase):
    SMALL = round(0.9 * LINE)

    def photo_book(self, caption, box, before=6, after=8, after_top=2300):
        # A sentence goes on around the photo and its caption.
        top = prose(300, before, last_full=True)
        rest = prose(after_top, after, first=3) if after else []
        photo = page(2, top + caption + rest)
        photo.pictures = [book_model.Picture(box, 'photo.jpg')]
        book = classify([body_page(1), photo, body_page(3), body_page(4)])
        return photo.pictures[0].caption, book

    def small(self, y, *texts, x=LEFT, height=SMALL):
        return [line(x, y + 50 * k, text, height=height, width=700) for k, text in enumerate(texts)]

    def test_a_caption_below_a_photo_leaves_the_sentence(self):
        text, book = self.photo_book(self.small(2000, 'The keepers of the light-', 'house in the summer.'), (LEFT, 900, 1800, 1050))
        self.assertEqual(text, 'The keepers of the lighthouse in the summer.')
        self.assertNotIn('keepers', text_of(book))
        self.assertEqual([b.kind for b in book.blocks if b.kind == 'picture'], ['picture'])

    def test_a_caption_above_and_beside_a_photo(self):
        self.assertEqual(self.photo_book(self.small(900, 'The keepers of the lighthouse'), (LEFT, 1000, 1800, 1100))[0], 'The keepers of the lighthouse')
        beside = [line(LEFT, 1000 + 50 * k, text, height=self.SMALL, width=300) for k, text in enumerate(('The keepers', 'of the old', 'lighthouse'))]
        self.assertEqual(self.photo_book(beside, (640, 950, 1500, 1200))[0], 'The keepers of the old lighthouse')

    def test_a_poem_a_list_and_a_table_beside_a_photo_stay_in_the_text(self):
        def beside(*texts):
            return self.small(1000, *texts, x=LEFT + 940)
        photo = (LEFT, 900, 900, 1100)
        self.assertEqual(self.photo_book(beside('The river runs below', 'And all the boys are gone', 'The mill is old and slow', 'The wind came with the dawn'), photo)[0], '')
        self.assertEqual(self.photo_book(beside('1. Wash the wheel of the mill', '2. Close the gate of the river', '3. Call the boys'), photo)[0], '')
        rows = [ln for k in range(4) for ln in (line(LEFT + 940, 1000 + 50 * k, 'Mill house', height=self.SMALL, width=300),
                                                line(LEFT + 1340, 1000 + 50 * k, str(120 + k), width=90))]
        self.assertEqual(self.photo_book(rows, photo)[0], '')

    def test_a_quote_and_a_verse_in_the_full_width_below_a_photo_stay_in_the_text(self):
        quote = self.small(2060, 'The boys who came to the river in the summer of that year were', 'all from the old town and they said that the mill was theirs.')
        for ln in quote:
            ln.box = (LEFT, ln.box[1], 1880, self.SMALL)
        self.assertEqual(self.photo_book(quote, (LEFT + 1200, 900, 680, 1080))[0], '')
        verse = self.small(2020, 'The river runs below the town and all the boys are gone', 'And all the boys are gone', 'The mill is old and slow', 'The wind came with the dawn')
        verse[0].box = (LEFT, 2020, 1750, self.SMALL)
        self.assertEqual(self.photo_book(verse, (LEFT, 900, 1800, 1080), after_top=2400)[0], '')

    def test_a_caption_beside_a_photo_can_be_long_and_start_with_a_number_or_names(self):
        def beside(texts):
            return self.photo_book([line(LEFT, 1000 + 50 * k, text, height=self.SMALL, width=300) for k, text in enumerate(texts)], (640, 950, 1500, 1200))[0]
        long = ['The keepers'] + ['of the old mill'] * 10
        for texts in (long, ['1. The keepers', 'of the mill'], ['Anna Baker', 'John Miller', 'Peter Cooper']):
            self.assertEqual(beside(texts), ' '.join(texts))
        self.assertEqual(beside(['The keepers'] + ['of the old mill'] * 20), '')
        # A letter beside a photo has a second paragraph.
        letter = [line(LEFT, 1000 + 50 * k + 60 * (k > 10), text, height=self.SMALL, width=300) for k, text in enumerate(long + ['The river', 'is cold.'])]
        self.assertEqual(self.photo_book(letter, (640, 950, 1500, 1200))[0], '')

    def test_a_caption_below_a_photo_with_the_text_beside_them(self):
        # The text goes on in a narrow column beside the photo and beside its caption.
        text = [line(1300, 900 + PITCH * k, 'the river runs past the old mill', width=RIGHT - 1300) for k in range(18)]
        caption = self.small(1650, 'The keepers of the light-', 'house in the summer.')
        photo = page(2, sorted(prose(300, 8) + text + caption + prose(900 + 18 * PITCH, 8, first=3), key=lambda ln: ln.box[1]))
        photo.pictures = [book_model.Picture((LEFT, 900, 900, 700), 'photo.jpg')]
        classify([body_page(1), photo, body_page(3), body_page(4)])
        self.assertEqual(photo.pictures[0].caption, 'The keepers of the lighthouse in the summer.')
        self.assertEqual(sum(ln.role == 'text' for ln in photo.lines), 8 + 18 + 8)

    def test_a_table_in_small_type_below_a_photo_stays_in_the_text(self):
        rows = [ln for k in range(3) for ln in (self.small(2000 + 50 * k, 'The old mill')[0], self.small(2000 + 50 * k, 'The river', x=LEFT + 900)[0])]
        self.assertEqual(self.photo_book(rows, (LEFT, 900, 1800, 1050))[0], '')

    def test_a_wide_caption_below_two_photos(self):
        photo = page(2, prose(300, 6) + self.small(2000, 'The keepers of the lighthouse in the summer') + prose(2300, 8))
        photo.lines[6].box = (LEFT, 2000, 1800, self.SMALL)
        photo.pictures = [book_model.Picture((LEFT + 900 * k, 900, 800, 1050), f'photo{k}.jpg') for k in (0, 1)]
        classify([body_page(1), photo, body_page(3), body_page(4)])
        self.assertEqual(sorted(p.caption for p in photo.pictures), ['', 'The keepers of the lighthouse in the summer'])

    def test_a_caption_between_two_photos_belongs_to_the_upper_one(self):
        photo = page(2, prose(300, 6) + self.small(1370, 'The keepers of the lighthouse') + self.small(2020, 'The river in the winter') + prose(2300, 8))
        photo.pictures = [book_model.Picture((LEFT, y, 1200, h), f'photo{y}.jpg') for y, h in ((750, 550), (1440, 540))]
        classify([body_page(1), photo, body_page(3), body_page(4)])
        self.assertEqual([p.caption for p in photo.pictures], ['The keepers of the lighthouse', 'The river in the winter'])

    def test_a_far_caption_belongs_only_to_a_photo_at_the_end_of_the_page(self):
        caption = self.small(900, 'The keepers of the lighthouse')
        self.assertEqual(self.photo_book(caption, (LEFT, 1200, 1800, 2200), after=0)[0], 'The keepers of the lighthouse')
        self.assertEqual(self.photo_book(caption, (LEFT, 1200, 1800, 1000))[0], '')

    def test_other_text_at_a_photo_stays_in_the_text(self):
        box = (LEFT, 900, 1800, 1050)
        for caption in (self.small(2000, 'The keepers of the lighthouse', height=LINE), self.small(2000, '1 The keepers of the lighthouse'), self.small(2000, 'THE OLD LIGHTHOUSE'),
                        self.small(2000, 'and the keepers of the lighthouse'), self.small(2000, 'The keepers', 'Of the light', 'Went home')):
            text, book = self.photo_book(caption, box)
            self.assertEqual(text, '')
            self.assertIn(caption[0].text, ' '.join(ln.text for ln in book.pages[1].lines if ln.role == 'text'))
        self.assertEqual(self.photo_book(self.small(2000, 'The keepers of the lighthouse'), (1100, 1850, 100, 100))[0], '')

    def test_an_article_below_a_photo_stays_whole(self):
        article = self.small(2000, 'The keepers of the light', 'live near the sea.') + self.small(2150, 'They have two boats', 'and an old dog.')
        text, book = self.photo_book(article, (LEFT, 900, 1800, 1050), after=0)
        self.assertEqual(text, '')
        self.assertIn('live near the sea. They have two boats', text_of(book))

    def test_a_note_below_a_photo_is_no_caption_but_a_figure_number_is(self):
        box = (LEFT, 900, 1800, 1050)
        for note in ('2 Ibid. p. 14 of the old book', '2 cf. Smith, The old book'):
            self.assertEqual(self.photo_book(self.small(2000, note), box, after=0)[0], '')
        self.assertEqual(self.photo_book(self.small(2000, '5 pav. Senas švyturys'), box)[0], '5 pav. Senas švyturys')

    def test_a_caption_stays_in_the_plain_text_of_a_book_without_blocks(self):
        _, book = self.photo_book(self.small(2000, 'The keepers of the lighthouse'), (LEFT, 900, 1800, 1050))
        self.assertIn('The keepers of the lighthouse', model_writer.plain(book, 'Title'))

    def test_a_title_that_another_page_names_is_no_caption(self):
        contents = page(5, [line(LEFT, 300, 'The old lighthouse 2')] + prose(500, 8))
        photo = page(2, prose(300, 6) + self.small(2000, 'The old lighthouse') + prose(2300, 8))
        photo.pictures = [book_model.Picture((LEFT, 900, 1800, 1050), 'photo.jpg')]
        classify([body_page(1), photo, body_page(3), contents])
        self.assertEqual(photo.pictures[0].caption, '')


class HeadsOfMovedPages(unittest.TestCase):
    def roles(self, heads, count=14, height=30):
        # The heads give (y, text) by page, and the other pages have a plain page number at the foot, which gives the page offset.
        pages = []
        for n in range(1, count + 1):
            p = body_page(n, top=500)
            y, text = heads.get(n, (None, None))
            if text:
                p.lines[:0] = [line(900 + 700 * k, y, part, height=height, width=600) for k, part in enumerate(text.split('  '))]
            p.lines.append(line(1200, 500 + 24 * PITCH + 120, str(20 + n), width=60))
            pages.append(p)
        book = classify(pages)
        return [n for n in heads if any(ln.role == 'text' for ln in book.pages[n - 1].lines if ln.box[1] < 480)]

    def test_heads_at_another_height_go(self):
        heads = {n: (200, f'The Old Mill {20 + n} |') for n in (3, 5, 7, 9)}
        self.assertEqual(self.roles({**heads, 11: (380, 'The Old Mill 31 |'), 13: (60, 'The Old Mill  33 |')}), [])

    def test_the_title_of_the_chapter_stays(self):
        heads = {n: (200, f'The Old Mill {20 + n} |') for n in (3, 5, 7, 9)}
        self.assertEqual(self.roles({**heads, 1: (380, 'The Old Mill')}), [1])

    def test_a_chapter_number_in_the_size_of_the_heads_stays(self):
        heads = {n: (200 + 12 * n, f'Chapter {n // 4 + 1} {20 + n} |') for n in (3, 5, 7, 9, 11, 13)}
        self.assertEqual(self.roles({**heads, 15: (420, 'Chapter 5'), 19: (420, 'Chapter 6')}, count=24, height=50), [15, 19])


class TypeSize(unittest.TestCase):
    def short_line_between_gaps(self, text, height):
        lines = prose(300, 8) + [line(LEFT, 300 + 11 * PITCH, text, height=height, width=400)] + prose(300 + 14 * PITCH, 8, first=5)
        book = classify([body_page(1), page(2, lines), body_page(3), body_page(4)])
        return [b[2] for b in blocks(book) if b[0] == 'section_header']

    def test_a_short_sentence_near_the_body_size_is_no_heading(self):
        self.assertEqual(self.short_line_between_gaps('Poor William.', 52), [])

    def test_a_title_in_capitals_with_a_full_stop_stays_a_heading(self):
        self.assertEqual(self.short_line_between_gaps('PREFACE.', 52), ['PREFACE.'])

    def test_a_title_in_capitals_on_two_lines_is_one_heading(self):
        lines = [line(700, 600, 'PIERRE MENARD,', height=34, width=500), line(680, 660, 'AUTHOR OF THE QUIXOTE', height=36, width=600)]
        lines += prose(1000, 10)
        book = classify([body_page(1), page(2, lines), body_page(3), body_page(4)])
        heads = [b[2] for b in blocks(book) if b[0] == 'section_header']
        self.assertEqual(heads, ['PIERRE MENARD, AUTHOR OF THE QUIXOTE'])

    def test_page_with_larger_type_has_no_headings(self):
        big = prose(300, 6, height=70, pitch=100) + prose(300 + 7 * 100, 6, first=4, height=70, pitch=100)
        book = classify([body_page(n) for n in range(1, 5)] + [page(5, big)] + [body_page(6)])
        self.assertFalse([b for b in blocks(book) if b[0] == 'section_header'])

    def test_page_of_less_large_type_among_large_pages_has_no_headings(self):
        # The large pages raise the median of the first pass, so only the second pass finds the page of medium type.
        def mixed(number, height):
            heights = [round(height * f) for f in (0.85, 0.92, 1.0, 1.08, 1.15)]
            words = [' '.join(WORDS[(number + k * 7 + j) % len(WORDS)] for j in range(9)) for k in range(20)]
            return page(number, [line(LEFT, 300 + k * round(1.5 * height), w, heights[k % 5], RIGHT - LEFT) for k, w in enumerate(words)])
        talk = ['— And is there food there? - asked the wolf.', '- Three times a day, - said the policeman.', '— Then it is not so bad, - said the wolves.']
        medium = prose(300, 6, height=52, pitch=83) + [line(LEFT + 80, 300 + (6 + k) * 83, t, height=52, width=1100) for k, t in enumerate(talk)]
        pages = [mixed(n, 40) for n in range(1, 6)] + [mixed(n, 80) for n in range(6, 9)] + [page(9, medium), mixed(10, 40)]
        self.assertFalse([b for b in blocks(classify(pages)) if b[0] == 'section_header'])


class Contents(unittest.TestCase):
    def test_contents_page_with_number_lines(self):
        titles = ['Pirmas skyrius', 'Antras skyrius', 'Trečias skyrius']
        lines = [line(1000, 300, 'Turinys', height=60, width=300)]
        # Each title has a part label above it, and OCR reads each page number as a line of its own.
        for k, t in enumerate(titles):
            lines.append(line(LEFT, 450 + k * 180, f'{k + 1} DALIS', width=300))
            lines.append(line(LEFT, 520 + k * 180, t, width=500))
            lines.append(line(2050, 525 + k * 180, str(5 + 4 * k), width=60))
        pages = [body_page(1), page(2, lines)]
        for k, t in enumerate(titles):
            pages.append(page(3 + 2 * k, [line(700, 400, t, height=90, width=900)] + prose(700, 10)))
            pages.append(body_page(4 + 2 * k))
        book = classify(pages)
        index = [text for kind, _, text in blocks(book) if kind == 'document_index']
        # The number goes on with the title in the same row.
        self.assertEqual(len(index), len(lines) - len(titles))
        self.assertIn('Pirmas skyrius 5', index)
        heads = [(level, text) for kind, level, text in blocks(book) if kind == 'section_header']
        self.assertEqual(heads, [(1, t) for t in titles])
        # Each title of the contents links to its heading, but a part label has no link.
        out = model_writer.write_html(book)
        for k, t in enumerate(titles):
            self.assertIn(f'<p><a href="#page_{3 + 2 * k}">{t} {5 + 4 * k}</a></p>', out)
            self.assertIn(f'<h2 class="chapter" id="page_{3 + 2 * k}">{t}</h2>', out)
        self.assertNotIn('>1 DALIS</a>', out)

    def test_contents_page_at_the_end_of_the_book(self):
        # Many Lithuanian books print the contents after the last chapter, so the titles are on earlier pages.
        titles = ['Pirmas skyrius', 'Antras skyrius', 'Trečias skyrius']
        pages = [body_page(1)]
        for k, t in enumerate(titles):
            pages.append(page(2 + 2 * k, [line(700, 400, t, height=90, width=900)] + prose(700, 10)))
            pages.append(body_page(3 + 2 * k))
        lines = [line(1000, 300, 'Turinys', height=60, width=300)]
        lines += [line(LEFT, 520 + k * 180, f'{t} {2 + 2 * k}', width=1800) for k, t in enumerate(titles)]
        pages.append(page(8, lines))
        book = classify(pages)
        index = [text for kind, _, text in blocks(book) if kind == 'document_index']
        self.assertEqual(index, ['Turinys'] + [f'{t} {2 + 2 * k}' for k, t in enumerate(titles)])
        heads = [(level, text) for kind, level, text in blocks(book) if kind == 'section_header']
        self.assertEqual(heads, [(1, t) for t in titles])
        out = model_writer.write_html(book)
        for k, t in enumerate(titles):
            self.assertIn(f'<p><a href="#page_{2 + 2 * k}">{t} {2 + 2 * k}</a></p>', out)

    def test_title_page_and_repeated_notes_are_not_contents(self):
        # A colophon repeats the large title of the first page, and notes repeat "Ten pat.", but neither is a contents page.
        first = page(1, [line(700, 400, 'Rudens vakarai', height=90, width=900), line(700, 600, 'Jonas Jonaitis', height=90, width=900)])
        colophon = page(6, [line(LEFT, 300, 'Rudens vakarai'), line(LEFT, 400, 'Jonas Jonaitis'), line(LEFT, 500, 'Romanas'), line(LEFT, 600, 'ISBN 978-9986')])
        notes = page(5, prose(300, 2) + [line(LEFT, 500, '1 Ten pat.'), line(LEFT, 560, '2 Ten pat.')])
        pages = [first, body_page(2), page(3, prose(300, 20) + [line(LEFT, 1600, '1 Ten pat.')]), body_page(4), notes, colophon]
        self.assertFalse([b for b in blocks(classify(pages)) if b[0] == 'document_index'])

    def test_links_of_a_short_and_a_full_contents(self):
        # A short contents at the start links forward, and a full contents at the end links back to the same chapters.
        titles = ['Pirmas skyrius', 'Antras skyrius', 'Trečias skyrius']
        short = page(2, [line(1000, 300, 'Turinys', height=60, width=300)] + [line(LEFT, 520 + k * 180, f'{t} {3 + 2 * k}', width=1800) for k, t in enumerate(titles)])
        pages = [body_page(1), short]
        for k, t in enumerate(titles):
            pages.append(page(3 + 2 * k, [line(700, 400, t, height=90, width=900)] + prose(700, 10)))
            pages.append(body_page(4 + 2 * k))
        pages.append(page(9, [line(1000, 300, 'Turinys', height=60, width=300)] + [line(LEFT, 520 + k * 180, f'{t} {3 + 2 * k}', width=1800) for k, t in enumerate(titles)]))
        out = model_writer.write_html(classify(pages))
        for k, t in enumerate(titles):
            self.assertEqual(out.count(f'<a href="#page_{3 + 2 * k}">{t} {3 + 2 * k}</a>'), 2)

    def test_contents_of_titles_in_the_body_type(self):
        # Poem titles in the body type are not headings by size, but each one is a line of the page that its number gives.
        titles = ['Žiema', 'Vienas rytas', 'Pasnigus', 'Paukščių kalba']
        pages = [body_page(1)]
        for k, t in enumerate(titles):
            pages.append(page(2 + k, [line(LEFT, 300, t, width=400)] + prose(300 + 2 * PITCH, 12, first=k)))
        lines = [line(1000, 300, 'Turinys', height=60, width=300)]
        lines += [line(LEFT, 450 + k * PITCH, f'{t} {k + 4}', width=600) for k, t in enumerate(titles)]
        pages.append(page(6, lines))
        index = [text for kind, _, text in blocks(classify(pages)) if kind == 'document_index']
        self.assertEqual(index, ['Turinys'] + [f'{t} {k + 4}' for k, t in enumerate(titles)])

    def poems(self, entries, dots=' ..... '):
        # Each entry is (contents text, lines above the poem, first line of the poem); the contents stand at the end of the book.
        pages = [body_page(1)]
        for k, (_, above, first) in enumerate(entries):
            lines = [line(LEFT, 300 + j * 2 * PITCH, t, width=30 * len(t)) for j, t in enumerate(above)]
            top = 300 + 2 * PITCH * len(above)
            rows = [first] + [f'{w.capitalize()} the {v} by {w}' for w, v in zip(WORDS[k:k + 11], WORDS[k + 5:])]
            pages.append(page(2 + k, lines + [line(LEFT, top + j * PITCH, t, width=500 + 60 * (j % 4)) for j, t in enumerate(rows)]))
        lines = [line(1000, 300, 'Turinys', height=60, width=300)]
        lines += [line(LEFT, 450 + k * PITCH, f'{t}{dots}{k + 5}', width=1500) for k, (t, _, _) in enumerate(entries)]
        return pages + [page(2 + len(entries), lines)]

    def test_titles_in_the_body_type_that_the_contents_name_are_headings(self):
        entries = [('Žiema', ['ŽIEMA'], 'white is the hill'), ('Vienas rytas', ['Vienas rytas'], 'cold was the wind'),
                   ('Laimė', ['Laime'], 'warm is the mill'), ('Paukščių kalba', ['Paukščiu kalba', 'for a friend'], 'who sings there'),
                   ('(The boats went home...)', [], 'The boats went home at night'), ('II Pasnigus', ['II', 'Pasnigus'], 'snow on the river'),
                   ('Malūnas', ['Malūnas'], 'old is the wheel'), ('Kelias namo', ['Kelias namo'], 'long was the way')]
        book = classify(self.poems(entries))
        self.assertEqual([text for kind, _, text in blocks(book) if kind == 'section_header'], ['ŽIEMA', 'Vienas rytas', 'Laime', 'Paukščiu kalba', 'II Pasnigus', 'Malūnas', 'Kelias namo'])
        # The first words of a poem without a title stay in the poem, and the contents of the book show them.
        self.assertEqual([(number, text) for number, text, _ in book.toc_extra], [(6, '(The boats went home...)')])
        self.assertIn('The boats went home at night', text_of(book))
        self.assertIn('for a friend', text_of(book))

    def test_page_numbers_that_do_not_agree_name_no_titles(self):
        entries = [(t, [t], 'white is the hill') for t in ('Žiema', 'Vienas rytas', 'Pasnigus', 'Paukščių kalba', 'Upė ir malūnas')]
        pages = self.poems(entries)
        for ln, number in zip(pages[-1].lines[1:], (61, 12, 48, 33, 90)):
            ln.text = re.sub(r'\d+$', str(number), ln.text)
        self.assertEqual([text for kind, _, text in blocks(classify(pages)) if kind == 'section_header'], ['Turinys'])

    def test_entries_of_the_printed_contents(self):
        rows = ['Turinys', 'Pirma dalis', 'Vienas rytas / 7', 'Pasnigus ( 12', '15 Upė ir malūnas', 'Ilgas pavadinimas, kuris nesibaigia ir už-', 'eina toliau .... 21', 'Vakaras', '30']
        lines = [model_geometry.LineMeasures(None, line(LEFT, 300 + k * PITCH, t), 72 / DPI) for k, t in enumerate(rows)]
        found = model_contents.read_entries([(page(4, []), lines, [])], {4})
        self.assertEqual([(e.text, e.number) for e in found], [
            ('Turinys', None), ('Pirma dalis', None), ('Vienas rytas', 7), ('Pasnigus', 12), ('Upė ir malūnas', 15),
            ('Ilgas pavadinimas, kuris nesibaigia ir už-', None), ('eina toliau', 21), ('Vakaras', 30)])
        self.assertEqual(found[6].long, 'ilgaspavadinimaskurisnesibaigiairužeinatoliau')

    def chapters(self, titles, rows, height=64, middle=()):
        # Each chapter has two pages, and the title of a chapter in the middle set stands below text.
        lines = [line(1000, 300, 'Contents', height=60, width=300)]
        lines += [line(LEFT, 450 + k * PITCH, t, width=1500) for k, t in enumerate(rows)]
        pages = [body_page(1), page(2, lines), body_page(3)]
        for k, title in enumerate(titles):
            n = 4 + 2 * k
            above = prose(300, 10, first=n) if k in middle else []
            top = 300 + 10 * PITCH + 60 if k in middle else 300
            head = [line(LEFT + 300, top + j * 90, t, height=height, width=36 * len(t)) for j, t in enumerate(title)]
            pages += [page(n, above + head + prose(top + 90 * len(title) + 60, 10, first=n + 1)), body_page(n + 1)]
        return pages

    def heads(self, pages, outline=()):
        book = book_model.Book('en', pages=pages)
        model_html.classify(book, Log(), outline)
        return [(level, text) for kind, level, text in blocks(book) if kind == 'section_header' and text != 'Contents']

    PLAIN = ('The Winter', 'The Forest', 'The Mill', 'The Hills', 'The Coast', 'The Harbour')

    def test_long_title_on_two_lines_of_the_contents_is_one_heading(self):
        titles = [['The Long History of the Great', 'European War in the North']] + [[t] for t in self.PLAIN]
        rows = [r for k, t in enumerate(titles) for r in t[:-1] + [f'{t[-1]} ..... {1 + 2 * k}']]
        self.assertEqual(self.heads(self.chapters(titles, rows))[0], (1, 'The Long History of the Great European War in the North'))

    def test_number_of_a_chapter_label_is_no_page_number(self):
        titles = [[f'Chapter {k}', t] for k, t in enumerate(self.PLAIN, 1)]
        rows = [r for k, t in enumerate(titles) for r in (t[0], f'{t[1]} ..... {1 + 2 * k}')]
        self.assertEqual(self.heads(self.chapters(titles, rows)), [(1, ' '.join(t)) for t in titles])

    def test_new_titles_in_the_middle_of_pages_are_sections(self):
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(self.PLAIN)]
        titles = [[t] for t in self.PLAIN]
        self.assertEqual(self.heads(self.chapters(titles, rows, height=40)), [(1, t) for t in self.PLAIN])
        self.assertEqual(self.heads(self.chapters(titles, rows, height=40, middle=(1, 3, 4))), [(2, t) for t in self.PLAIN])

    def test_titles_after_plates_without_a_number_are_headings(self):
        names = self.PLAIN + ('The Garden', 'The Island', 'The Bridge', 'The Market')
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(names)]
        pages = self.chapters([[t] for t in names], rows, height=40)
        for p in pages[13:]:
            p.number += 4
        pages[13:13] = [body_page(n) for n in range(14, 18)]
        self.assertEqual([text for _, text in self.heads(pages)], list(names))

    def test_year_in_a_title_is_no_page_number(self):
        names = ('The War 1941', 'The Peace 1945') + self.PLAIN
        rows = [r for k, t in enumerate(names) for r in (t, str(1 + 2 * k))]
        self.assertEqual([text for _, text in self.heads(self.chapters([[t] for t in names], rows, height=40))], list(names))

    def test_end_of_a_paragraph_is_no_title(self):
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(self.PLAIN)]
        pages = self.chapters([[t] for t in self.PLAIN], rows)
        # The story ends with the words of the next title, which stands in large type below them.
        end = prose(300, 9, first=3) + [line(LEFT, 300 + 9 * PITCH, 'the mill.', width=250)]
        pages[7].lines = end + [line(LEFT + 300, 300 + 12 * PITCH, 'The Mill', height=64, width=300)] + prose(300 + 15 * PITCH, 10, first=6)
        self.assertEqual([text for _, text in self.heads(pages)], list(self.PLAIN))

    def test_title_of_a_part_does_not_join_the_first_chapter(self):
        titles = [['Autumn Days', 'The Winter']] + [[t] for t in self.PLAIN[1:]]
        pages = self.chapters(titles, ['Autumn Days'] + [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(self.PLAIN)])
        pages[1].lines[1].box = (LEFT, 450, 400, pages[1].lines[1].box[3])
        self.assertEqual([text for _, text in self.heads(pages)][:2], ['Autumn Days', 'The Winter'])

    def test_chapter_title_below_the_title_of_its_part_is_a_chapter(self):
        titles = [['Part of Snow', 'The Winter'], ['The Forest'], ['The Mill'], ['Part of Water', 'The Hills'], ['The Coast'], ['The Harbour']]
        rows = [r for k, t in enumerate(titles) for r in t[:-1] + [f'{t[-1]} ..... {1 + 2 * k}']]
        pages = self.chapters(titles, rows, height=40)
        for k in (0, 3):
            pages[3 + 2 * k].lines[0].box = (LEFT + 300, 180, 430, 40)
        for ln in pages[1].lines[1:]:
            if '.....' not in ln.text:
                ln.box = (LEFT, ln.box[1], 400, ln.box[3])
        self.assertEqual({level for level, _ in self.heads(pages)}, {1})

    def test_chapter_numbers_in_their_own_column_are_no_page_numbers(self):
        rows = [r for k, t in enumerate(self.PLAIN) for r in (str(k + 1), f'{t} {1 + 2 * k}')]
        self.assertEqual([text for _, text in self.heads(self.chapters([[t] for t in self.PLAIN], rows, height=40))], list(self.PLAIN))

    def test_steps_of_the_poet_stay_lines(self):
        # The second half of each line starts where the first half ends, so its first word has room above.
        def poem(n, steps):
            rows = []
            for k in range(14):
                second = steps and k % 2
                rows.append(line(RIGHT - 900 if second else LEFT, 300 + k * PITCH, f'{WORDS[(n + k) % len(WORDS)]} {n} {k} went over the hill', width=900 if second else 1000))
                if not second:
                    rows[-1].text = rows[-1].text.capitalize()
            return page(n, rows)
        book = classify([poem(n, n in (5, 6)) for n in range(1, 13)])
        self.assertFalse([ref for b in book.blocks if b.kind == 'verse' for ref in b.lines if ref[2] == 'space'])

    def test_authors_at_the_right_edge_below_quotations_make_no_verse(self):
        poems = [page(n, [line(LEFT, 300 + k * PITCH, f'{WORDS[(n + k) % len(WORDS)].capitalize()} {n} {k} went over the hill', width=1000 + 40 * (k % 5)) for k in range(14)]) for n in range(1, 12)]
        rows = []
        for q in range(5):
            top = 300 + q * 5 * PITCH
            rows += [line(LEFT, top + k * PITCH, t, width=RIGHT - LEFT) for k, t in enumerate(['The river ran past the old mill and the boys watched it', 'from the bank while the sun went down behind the hills', 'and the wind came cold over the water of the lake.'])]
            rows.append(line(RIGHT - 400, top + 3 * PITCH, f'John Hill, {1900 + q}', width=400))
        book = classify(poems[:5] + [page(12, rows)] + poems[5:])
        lines = book.lines_by_page()
        self.assertEqual({b.kind for b in book.blocks for ref in b.lines or [] if 'John Hill' in lines[ref[0]][ref[1]].text}, {'text'})

    def test_long_title_below_the_margin_of_the_parts_is_one_heading(self):
        titles = [['The Long History of the Great', 'European War in the North']] + [[t] for t in self.PLAIN]
        rows = ['Part One'] + [r for k, t in enumerate(titles) for r in t[:-1] + [f'{t[-1]} ..... {1 + 2 * k}']]
        pages = self.chapters(titles, rows)
        for ln in pages[1].lines[2:]:
            ln.box = (LEFT + 250, ln.box[1], 1250, ln.box[3])
        pages[1].lines[1].box = (LEFT, 450, 300, 40)
        self.assertEqual(self.heads(pages)[0][1], 'The Long History of the Great European War in the North')

    def test_poem_of_long_lines_with_different_ends_is_verse(self):
        def poem(n, long):
            rows, y = [], 300
            for k in range(13):
                over = long and k % 5 == 0
                width = RIGHT - LEFT - 20 if over else RIGHT - LEFT - 30 - 13 * (k % 5) if long else 1000 + 40 * (k % 5)
                rows.append(line(LEFT, y, f'the {WORDS[(n + k) % len(WORDS)]} {n} {k} went over the long white hill', width=width))
                y += PITCH
                if over:
                    rows.append(line(RIGHT - 350, y, f'at night{k}', width=350))
                    y += PITCH
            return page(n, rows)
        pages = [poem(n, n == 6) for n in range(1, 13)]
        for p in pages:
            if p.number != 6:
                for ln in p.lines:
                    ln.text = ln.text.capitalize()
        book = classify(pages)
        self.assertEqual({b.kind for b in book.blocks for ref in b.lines or [] if ref[0] == 6}, {'verse'})

    def test_contents_with_lost_page_numbers_name_the_titles(self):
        names = self.PLAIN + ('The Garden', 'The Island', 'The Bridge', 'The Market')
        rows = [f'{k + 1}. {t} ................{f" {1 + 2 * k}" if k in (0, 1, 7, 8, 9) else ""}' for k, t in enumerate(names)]
        pages = self.chapters([[f'{k + 1}. {t.upper()}'] for k, t in enumerate(names)], rows, height=40)
        self.assertEqual([text for _, text in self.heads(pages)], [f'{k + 1}. {t.upper()}' for k, t in enumerate(names)])

    def test_entries_on_two_lines_with_a_slash_make_a_contents_page(self):
        titles = [[f'{t} and the old', f'people of the {w}'] for t, w in zip(self.PLAIN, WORDS)] + [['Birds'], ['Fishes'], ['Horses']]
        rows = [r for k, t in enumerate(titles) for r in t[:-1] + [f'{t[-1]} / {1 + 2 * k}']]
        found = [text for _, text in self.heads(self.chapters(titles, rows, height=40))]
        self.assertEqual(found, [' '.join(t) for t in titles])

    def test_years_in_titles_after_the_page_numbers_keep_all_titles(self):
        names = ('The Winter', 'The Forest of 1914', 'The Mill', 'The Hills', 'The Coast of 1905', 'The Harbour')
        rows = [f'{1 + 2 * k} {t}' for k, t in enumerate(names)]
        self.assertEqual([text for _, text in self.heads(self.chapters([[t] for t in names], rows, height=40))], list(names))

    def test_page_with_prose_and_a_table_beside_the_contents_is_text(self):
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(self.PLAIN)]
        pages = self.chapters([[t] for t in self.PLAIN], rows)
        table = [line(LEFT, 1100 + k * PITCH, f'{t} .... {4 + 3 * k}', width=1000) for k, t in enumerate(('Latvia', 'Estonia', 'Poland', 'Finland', 'Sweden', 'Norway'))]
        pages[2] = page(3, prose(300, 12) + table)
        book = classify(pages)
        self.assertEqual({ref[0] for b in book.blocks if b.kind == 'document_index' for ref in b.lines}, {2})

    def test_two_tables_with_the_same_rows_are_no_contents(self):
        names = ('Latvia', 'Estonia', 'Poland', 'Finland', 'Sweden', 'Norway')
        tables = [page(n, [line(LEFT, 300 + k * PITCH, f'{t} .......... {step * (k + 1)}', width=1500) for k, t in enumerate(names)] + prose(900, 5)) for n, step in ((3, 2), (6, 4))]
        book = classify([body_page(1), body_page(2), tables[0], body_page(4), body_page(5), tables[1], body_page(7)])
        self.assertFalse([b for b in book.blocks if b.kind == 'document_index'])

    def test_long_rows_of_dots_are_fast(self):
        rows = [line(LEFT, 300 + k * PITCH, 'Answer ' + '.' * 400 + ' (2 points)' + '_' * 400 + ' l2', width=1500) for k in range(20)]
        start = time.monotonic()
        classify([page(n, [dataclasses.replace(ln) for ln in rows]) for n in range(1, 11)])
        self.assertLess(time.monotonic() - start, 5)

    def test_letters_with_numbers_stay_headings(self):
        letters = [f'Letter {k}. The {w} on the hill' for k, w in enumerate(WORDS[:5], 1)]
        titles = list(self.PLAIN) + letters
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(titles)]
        self.assertEqual([text for _, text in self.heads(self.chapters([[t] for t in titles], rows))], titles)

    def test_list_of_figures_makes_no_headings(self):
        for form in ('Figure {}. The {} on the hill', '{} pav. The {} on the hill'):
            with self.subTest(form):
                self.figures(form)

    def test_captions_low_on_a_page_without_text_are_no_headings(self):
        figures = [f'Figure {k}. The {w} on the hill' for k, w in enumerate(WORDS[:5], 1)]
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(self.PLAIN)] + [f'{t} ..... {2 + 2 * k}' for k, t in enumerate(figures)]
        pages = self.chapters([[t] for t in self.PLAIN], rows)
        for k, t in enumerate(figures):
            pages[4 + 2 * k] = page(5 + 2 * k, [line(LEFT + 200, 1900, t, width=900)] + prose(2200, 8, first=k))
        self.assertEqual([text for _, text in self.heads(pages)], list(self.PLAIN))

    def test_equal_captions_do_not_stop_the_book(self):
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(self.PLAIN)] + [f'Figure {k + 1}. View of the old town ..... {2 + 2 * (k // 2)}' for k in range(4)]
        pages = self.chapters([[t] for t in self.PLAIN], rows)
        for k in range(2):
            caption = [line(LEFT + 200, 300 + 10 * PITCH, 'a', width=40), line(LEFT + 200, 300 + 11 * PITCH, f'Figure {2 * k + 1}. View of the old town', width=900)]
            pages[4 + 2 * k] = page(5 + 2 * k, prose(300, 8, first=k) + caption + prose(300 + 14 * PITCH, 8, first=k + 2))
        self.assertEqual([text for _, text in self.heads(pages)], list(self.PLAIN))

    def figures(self, form):
        figures = [form.format(k, w) for k, w in enumerate(WORDS[:5], 1)]
        rows = [f'{t} ..... {1 + 2 * k}' for k, t in enumerate(self.PLAIN)] + [f'{t} ..... {2 + 2 * k}' for k, t in enumerate(figures)]
        pages = self.chapters([[t] for t in self.PLAIN], rows)
        for k, t in enumerate(figures):
            pages[4 + 2 * k] = page(5 + 2 * k, prose(300, 8, first=k) + [line(LEFT + 200, 300 + 10 * PITCH, t, width=900)] + prose(300 + 13 * PITCH, 8, first=k + 2))
        self.assertEqual([text for _, text in self.heads(pages)], list(self.PLAIN))

    def test_dates_of_a_diary_are_no_contents(self):
        days = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday')
        week = page(4, [ln for k, d in enumerate(days) for ln in (line(LEFT, 300 + 4 * k * PITCH, f'{d}, July {20 + k}', width=500), *prose(300 + (4 * k + 1) * PITCH, 2, first=k))])
        other = [page(n, [line(LEFT, 300, f'{days[(n - 24) % 5]}, July {n - 4}', width=500)] + prose(400, 20, first=n)) for n in range(24, 29)]
        book = classify([body_page(n) for n in range(1, 4)] + [week] + [body_page(n) for n in range(5, 24)] + other)
        self.assertFalse([b for b in book.blocks if b.kind == 'document_index'])

    def test_rows_of_dots_in_an_exercise_are_no_contents(self):
        exercise = page(3, [line(LEFT, 300 + k * PITCH, f'Write the {w} here ....................', width=1500) for k, w in enumerate(WORDS[:12])])
        book = classify([body_page(1), body_page(2), exercise] + [body_page(n) for n in range(4, 8)])
        self.assertFalse([b for b in book.blocks if b.kind == 'document_index'])

    def test_title_below_a_listed_author_is_no_chapter(self):
        titles = [[f'{t} Hill', f'A story about {w}'] for t, w in zip(('John', 'Mary', 'Anna', 'Peter', 'Ruth', 'Paul'), WORDS)]
        pages = self.chapters(titles, [f'{t} ..... {1 + 2 * k}' for k, pair in enumerate(titles) for t in pair])
        for p in pages[3::2]:
            title = p.lines[1]
            title.box = (LEFT + 300, title.box[1] + 50, 600, 40)
        self.assertEqual([level for level, _ in self.heads(pages)], [1, 2] * 6)

    def test_few_words_in_another_type_keep_the_style_of_the_book(self):
        pages = [body_page(n) for n in range(1, 5)]
        for p in pages:
            for ln in p.lines:
                ln.words = [book_model.Word(t, ln.box, '' if k == 3 else 'i') for k, t in enumerate(ln.text.split())]
        classify(pages)
        self.assertEqual({w.style for p in pages for ln in p.lines for w in ln.words}, {'', 'i'})

    def test_style_of_the_whole_book_marks_no_word(self):
        pages = [body_page(n) for n in range(1, 5)]
        for p in pages:
            for ln in p.lines:
                ln.words = [book_model.Word(t, ln.box, 'bi' if p.number == 2 else 'b') for t in ln.text.split()]
        classify(pages)
        self.assertEqual([{w.style for ln in p.lines for w in ln.words} for p in pages], [{''}, {'i'}, {''}, {''}])

    def test_end_of_a_long_verse_line_joins_it(self):
        def poem(n, over):
            rows, y = [], 300
            for k in range(12):
                rows.append(line(LEFT, y, f'{WORDS[(n + k) % len(WORDS)].capitalize()} {n} {k} went over the long white hill', width=RIGHT - LEFT - 60 if over and k % 3 == 0 else 1100))
                y += PITCH
                if over and k % 3 == 0:
                    rows.append(line(RIGHT - 350, y, f'at night{k}', width=350))
                    y += PITCH
            return page(n, rows)
        book = classify([poem(n, n in (5, 6)) for n in range(1, 13)])
        joins = [ref[2] for b in book.blocks if b.kind == 'verse' for ref in b.lines if 'at night' in book.lines_by_page()[ref[0]][ref[1]].text]
        self.assertEqual(joins, ['space'] * 8)


class Paragraphs(unittest.TestCase):
    def test_lines_beside_a_picture_make_one_paragraph(self):
        # The lines beside the picture end at its edge, so the page edge must not make each of them a short line.
        y = 300 + 7 * PITCH
        beside = [line(LEFT, y + k * PITCH, f'beside{k} the river ran past the old mill and the boys', width=1000) for k in range(7)]
        beside.append(line(LEFT, y + 7 * PITCH, 'beside7 the end.', width=400))
        p = page(2, prose(300, 6) + beside + prose(y + 9 * PITCH, 6, first=5))
        p.pictures.append(book_model.Picture((1400, y, 700, 8 * PITCH), 'p.jpg'))
        book = classify([body_page(1), p, body_page(3)])
        texts = [text for kind, _, text in blocks(book) if 'beside0' in text]
        self.assertEqual(len(texts), 1)
        self.assertIn('beside7 the end.', texts[0])

    def test_text_around_a_picture_of_free_shape_is_one_paragraph(self):
        # Each row starts at another place around the picture, so only a step to the right is an indent.
        y = 300 + 6 * PITCH
        around = [line(x, y + k * PITCH, f'Around{k} the river ran past', width=RIGHT - x) for k, x in enumerate([540, 500, 460, 420, 380, 340])]
        around.append(line(340, y + 6 * PITCH, 'Around6 the end.', width=500))
        p = page(2, prose(300, 6) + around + prose(y + 8 * PITCH, 6, first=5))
        p.pictures.append(book_model.Picture((LEFT - 200, y, 600, 7 * PITCH), 'p.jpg'))
        texts = [text for kind, _, text in blocks(classify([body_page(1), p, body_page(3)])) if 'Around' in text]
        self.assertEqual(len(texts), 1)
        self.assertIn('Around6 the end.', texts[0])

    def test_narrow_lines_beside_a_missed_picture_go_on(self):
        # The picture search missed the picture, so these rows end early, and a split word shows that they are prose.
        y = 300 + 6 * PITCH + 150
        narrow = [line(LEFT + 80, y, '— We can go to the river,', width=700), line(LEFT, y + PITCH, 'cut a hole and catch the fish.', width=750),
                  line(LEFT + 80, y + 2 * PITCH, '— The old man will watch us from the riv-', width=880), line(LEFT, y + 3 * PITCH, 'er bank, said the wolf.', width=600)]
        book = classify([body_page(1), page(2, prose(300, 6) + narrow), body_page(3)])
        texts = [text for kind, _, text in blocks(book) if kind == 'text']
        self.assertIn('— We can go to the river, cut a hole and catch the fish.', texts)
        self.assertIn('— The old man will watch us from the riv- er bank, said the wolf.', texts)

    def test_short_lines_on_a_prose_page_stay_apart(self):
        # A split word shows prose, but the next word fits at the edge of the full lines, so these short lines end their paragraphs.
        y = 300 + 6 * PITCH
        full = [line(LEFT, y, 'the boys watched it from the bank while the riv-', width=RIGHT - LEFT), line(LEFT, y + PITCH, 'er ran past the old mill.', width=700)]
        short = [line(LEFT + 80, y + 2 * PITCH, '— We are here,', width=400), line(LEFT, y + 3 * PITCH, 'and the boys sat down,', width=600),
                 line(LEFT, y + 4 * PITCH, 'the wind came cold,', width=520), line(LEFT, y + 5 * PITCH, 'the sun went down.', width=500)]
        book = classify([body_page(1), page(2, prose(300, 6) + full + short + prose(y + 7 * PITCH, 6, first=2)), body_page(3)])
        texts = [text for kind, _, text in blocks(book) if kind in ('text', 'verse')]
        self.assertFalse([t for t in texts if 'We are here, and' in t or 'sat down, the wind' in t])

    def test_quote_with_a_ragged_edge_goes_on_in_lower_case(self):
        quote = [line(LEFT + 150, 300 + 7 * PITCH + k * PITCH, t, width=w) for k, (t, w) in enumerate(
            [('Quote the river ran past the old mill and the', 1500), ('boys watched it from the bank while', 1400), ('the sun went down.', 600)])]
        p = page(2, prose(300, 6) + quote + prose(300 + 11 * PITCH, 8, first=4))
        book = classify([body_page(1), p, body_page(3)])
        texts = [text for kind, _, text in blocks(book) if 'Quote' in text]
        self.assertEqual(len(texts), 1)
        self.assertIn('the sun went down.', texts[0])

    def test_verse_quote_on_a_prose_page_keeps_its_lines(self):
        # Each verse line has room for the first word of the next line, so the poet, not the edge, ended it.
        verse = [('Quote the river ran past the old mill', 1200), ('and the boys watched it from the bank', 1700), ('while the sun went down', 1000),
                 ('behind the hills and the wind came', 1350)]
        quote = [line(LEFT + 150, 300 + 7 * PITCH + k * PITCH, t, width=w) for k, (t, w) in enumerate(verse)]
        p = page(2, prose(300, 6) + quote + prose(300 + 12 * PITCH, 8, first=4))
        book = classify([body_page(1), p, body_page(3)])
        texts = [text for kind, _, text in blocks(book) if 'Quote' in text]
        self.assertEqual(len(texts), 1)
        self.assertNotIn('and the boys', texts[0])

    def test_quote_in_a_column_goes_on_in_lower_case(self):
        quote = [line(300, 400 + 7 * PITCH + k * PITCH, t, width=w) for k, (t, w) in enumerate(
            [('Quote the river ran past the old', 830), ('mill and the boys watched it', 800), ('from the bank.', 300)])]
        left = prose(400, 6, left=200, right=1180, last_full=True) + quote + prose(400 + 11 * PITCH, 8, first=4, left=200, right=1180, last_full=True)
        right = prose(400, 20, first=3, left=1300, right=2280, last_full=True)
        book = classify([body_page(1), page(2, sorted(left + right, key=lambda ln: ln.box[1])), body_page(3)])
        texts = [text for kind, _, text in blocks(book) if 'Quote' in text]
        self.assertEqual(len(texts), 1)
        self.assertIn('from the bank.', texts[0])

    def test_one_letter_before_a_line_end_hyphen_keeps_the_hyphen(self):
        rules = model_html._Rules(9.6, 9.6, 14.4, {'laspartil': 3})
        a = model_geometry.LineMeasures(None, line(LEFT, 400, 'the acid L-', width=1400), 72 / DPI)
        b = model_geometry.LineMeasures(None, line(LEFT, 400 + PITCH, 'aspartil of the mill.', width=600), 72 / DPI)
        self.assertFalse(rules.glue(a, b))

    def test_lower_case_after_a_wide_line_goes_on_only_in_prose(self):
        # Free verse has lower-case lines without marks too, so only a page of prose joins them.
        rules = model_html._Rules(9.6, 9.6, 14.4, {})
        a = model_geometry.LineMeasures(None, line(LEFT, 400, 'the river ran past the old mill and', width=1400), 72 / DPI)
        b = model_geometry.LineMeasures(None, line(LEFT, 400 + PITCH, 'the boys watched it.', width=600), 72 / DPI)
        a.part = b.part = 'page'
        left, right = LEFT * 72 / DPI, RIGHT * 72 / DPI
        self.assertFalse(rules.goes_on(a, b, left, right))
        self.assertTrue(rules.goes_on(a, b, left, right, prose=True))
    def test_quote_mark_line_goes_into_its_row(self):
        # OCR gave the raised quote mark as a line of its own, so the paragraph broke after it.
        lines = prose(300, 8)
        mark = line(LEFT + 640, 300 + 3 * PITCH - 8, '"', height=20, width=14)
        p = page(2, lines[:3] + [mark] + lines[3:])
        book = classify([body_page(1), p, body_page(3)])
        texts = [b for b in book.blocks if b.lines and b.lines[0][0] == 2]
        self.assertEqual(len(texts), 1)
        self.assertEqual(mark.role, 'marks')
        self.assertEqual(lines[3].text.count('"'), 1)

    def test_ragged_quote_on_a_page_of_dialogue_goes_on(self):
        # The page has few full lines, but the wide quote line had no room for the next word.
        talk = [line(LEFT + 90, 300 + (3 + k) * PITCH, f'The boys ran home {WORDS[k]} and sat down.', width=700) for k in range(8)]
        quote = [line(LEFT + 150, 300 + (12 + k) * PITCH, t, width=w) for k, (t, w) in enumerate(
            [('Quote the river ran past the old mill and', 1350), ('watched it from the bank while the sun went', 1400), ('down behind the hills.', 500)])]
        p = page(2, prose(300, 3) + talk + quote)
        book = classify([body_page(1), p, body_page(3)])
        texts = [text for _, _, text in blocks(book) if 'Quote' in text]
        self.assertEqual(len(texts), 1)
        self.assertIn('down behind the hills.', texts[0])

    def test_free_verse_in_lower_case_keeps_its_lines(self):
        verse = [('The river ran past', 700), ('the old mill', 450), ('and the boys watched it', 900), ('from the bank', 500),
                 ('while the sun went down', 880), ('behind', 250), ('the hills.', 380)]
        poem = page(2, [line(LEFT + 200, 300 + k * PITCH, t, width=w) for k, (t, w) in enumerate(verse)])
        book = classify([body_page(1), poem, body_page(3)])
        self.assertEqual([text for kind, _, text in blocks(book) if kind == 'verse'], [' '.join(t for t, _ in verse)])
        # The end of the poem on the next page has only some lines.
        end = page(3, [line(LEFT + 200, 300 + k * PITCH, t, width=w) for k, (t, w) in enumerate([('and the wind', 480), ('came cold', 350), ('over the water', 520)])])
        book = classify([body_page(1), poem, end, body_page(4)])
        self.assertIn('and the wind came cold over the water', ' '.join(text for kind, _, text in blocks(book) if kind == 'verse'))

    def test_wide_poem_on_a_square_page_keeps_its_lines(self):
        verse = [('The river ran past', 1400), ('the old mill', 900), ('And the boys watched it', 1800), ('from the bank', 1000),
                 ('While the sun went down', 1760), ('Behind', 500), ('the hills.', 760)]
        poem = page(2, [line(LEFT, 300 + k * PITCH, t, width=w) for k, (t, w) in enumerate(verse)], WIDTH)
        book = classify([page(1, prose(300, 20), WIDTH), poem, page(3, prose(300, 20), WIDTH)])
        self.assertEqual([text for kind, _, text in blocks(book) if kind == 'verse'], [' '.join(t for t, _ in verse)])

    def test_a_poem_title_on_the_next_page_starts_a_block(self):
        verse = ['The River ran past the Mill', 'And the Boys watched it', 'While the Sun went down', 'Behind the Hills of Home', 'And the Wind came cold.']

        def poem(number, *texts):
            return page(number, [line(LEFT, 300 + k * PITCH, t, width=30 * len(t)) for k, t in enumerate(texts)])
        book = classify([body_page(1), poem(2, *verse), poem(3, 'THE MILL', *verse), body_page(4)])
        found = [text for kind, _, text in blocks(book) if kind in ('verse', 'section_header')]
        self.assertFalse([t for t in found if 'cold. THE MILL' in t])

    def test_prose_with_a_ragged_edge_is_no_free_verse(self):
        # Each line ends where the next word has no room.
        text = [('The river ran past the old mill and the', 1100), ('boys watched it from the bank while the', 1080), ('sun went down behind the hills and the', 1120),
                ('wind came cold over the water and the', 1090), ('boys ran past the old mill to the', 1040), ('river and watched it.', 600)]
        book = classify([body_page(1), page(2, [line(LEFT, 300 + k * PITCH, t, width=w) for k, (t, w) in enumerate(text)]), body_page(3)])
        self.assertFalse([text for kind, _, text in blocks(book) if kind == 'verse'])

    def test_a_poem_with_long_lines_is_verse_in_a_book_of_poems(self):
        def poem(number, texts, wide):
            return page(number, [line(LEFT, 300 + k * PITCH, t, width=wide[k % len(wide)]) for k, t in enumerate(texts)])
        short = ['The river ran past the mill', 'and the boys watched it', 'while the sun went down', 'behind the hills', 'and the wind came', 'cold over the water', 'to the old house.']
        long = ['The river ran past the mill.', 'The boys watched it from there', 'And the sun went down.', 'The hills stood behind them', 'all night.', 'The wind came over the water.', 'The house was old.']
        poems = [poem(n, short, (700, 420, 390, 300, 350, 460, 320)) for n in range(1, 7)]
        self.assertIn('verse', [kind for kind, _, _ in blocks(classify(poems + [poem(7, long, (1500, 1430, 1290, 1360))]))[-1:]])
        alone = classify([body_page(1), poem(2, long, (1500, 1430, 1290, 1360)), body_page(3)])
        self.assertNotIn('verse', [kind for kind, _, _ in blocks(alone)])

    def test_prose_in_a_book_of_poems_stays_prose(self):
        short = ['The river ran past the mill', 'and the boys watched it', 'while the sun went down', 'behind the hills', 'and the wind came', 'cold over the water', 'to the old house.']
        poems = [page(n, [line(LEFT, 300 + k * PITCH, t, width=w) for k, (t, w) in enumerate(zip(short, (700, 420, 390, 300, 350, 460, 320)))]) for n in range(1, 9)]
        prose = ['the men of the village went to the river again and they', 'did not know that the water was high on that long day', 'and the road was closed.']
        for widths in ((1860, 1860, 700), (1860, 1790, 1830)):
            lines = [line(LEFT, 300 + k * PITCH, prose[k % 3], width=widths[k % 3]) for k in range(15)]
            self.assertEqual({kind for kind, _, text in blocks(classify(poems + [page(9, lines)])) if 'village' in text}, {'text'})

    def test_one_long_line_does_not_make_ragged_prose_verse(self):
        prose = ['the men of the village went to the river again and they', 'did not know that the water was high on that long day', 'and the road to the mill was closed for the whole week']
        lines = [line(LEFT, 300 + k * PITCH, prose[k % 3], width=(1860, 1780, 1820, 1750)[k % 4] + 260 * (k == 5)) for k in range(18)]
        self.assertNotIn('verse', [kind for kind, _, _ in blocks(classify([body_page(1), page(2, lines), body_page(3)]))])

    def test_justified_lines_in_a_narrow_block_are_no_free_verse(self):
        lines = ['The river ran past the old', 'mill and the boys watched', 'it from the bank while the', 'sun went down behind the', 'hills and the wind came', 'cold over the water and']
        beside = [line(LEFT, 300 + k * PITCH, t, width=800) for k, t in enumerate(lines)]
        wide = [line(LEFT, 300 + (6 + k) * PITCH, t, width=1450) for k, t in enumerate(['the boys ran past the old mill to the river and', 'watched it from the bank while the sun went down', 'behind the hills.'])]
        quote = [line(LEFT + 300, 300 + (1 + k) * PITCH, t, width=1000) for k, t in enumerate(lines + ['the ' + t.lower() for t in lines])]
        for lines in (beside + wide, prose(300, 1) + quote):
            book = classify([body_page(1), page(2, lines), body_page(3)])
            self.assertFalse([text for kind, _, text in blocks(book) if kind == 'verse'])

    def test_split_word_on_a_verse_page_joins(self):
        # The colophon of a verse page keeps its lines, but a word split at a line end is one word.
        verse = ['The River ran past the Mill', 'And the Boys watched it,', 'While the Sun went down', 'Behind the Hills of the siste-',
                 'mos of the Wind,', 'And the Wind came cold', 'Over the sistemos and the Mill,', 'The Crow-', 'black Water,', 'When the Boys went home,', 'And the Sun went down']
        lines = [line(LEFT, 300 + k * PITCH, t, width=40 * len(t)) for k, t in enumerate(verse)]
        book = classify([body_page(1), page(2, lines), body_page(3)])
        texts = [text for kind, _, text in blocks(book) if kind == 'verse']
        self.assertTrue(texts)
        out = model_writer.write_html(book)
        self.assertIn('sistemos of the Wind', out)
        self.assertIn('<br/> And the Wind', out)
        # A poet can end a line with a hyphen, and the joined word is not a word of the book.
        self.assertIn('Crow- <br/> black', out)

    def test_centered_verse_keeps_its_lines(self):
        # Each line of a centered poem has the same middle, and the poet ended each line.
        verse = [('Quote the river ran past the old mill', 1400), ('and the boys watched it', 900), ('from the bank while the sun went down', 1500),
                 ('behind the hills', 800), ('and the wind came cold over the water', 1300)]
        lines = [line((LEFT + RIGHT - w) // 2, 300 + (5 + k) * PITCH, t, width=w) for k, (t, w) in enumerate(verse)]
        book = classify([body_page(1), page(2, prose(300, 3) + lines), body_page(3)])
        texts = [text for _, _, text in blocks(book) if 'Quote' in text]
        self.assertEqual(len(texts), 1)
        self.assertNotIn('and the boys', texts[0])

    def test_closing_quote_goes_onto_the_nearer_word(self):
        # The mark touches the word before it, and the next word is only a narrow space away.
        boxes = [('he', 300, 60), ('said,', 380, 120), ('and', 512, 80), ('went', 610, 100), ('home', 730, 100)]
        host = book_model.Line((300, 300, 530, 40), 'he said, and went home', [book_model.Word(t, (x, 300, w, 40), '', 90.0) for t, x, w in boxes])
        mark = line(500, 296, chr(0x201d), height=14, width=8)
        self.assertTrue(model_furniture._attach_quote(mark, [host, mark], 40))
        self.assertEqual(host.text, 'he said,' + chr(0x201d) + ' and went home')

    def test_spaced_quote_marks_keep_one_word(self):
        # OCR can give two marks with a space, but the line keeps one word for each token, so a second mark line can attach too.
        host = line(LEFT, 300, 'the river ran past the old mill', width=1400)
        mark = line(LEFT + 1405, 296, chr(0x201c) + ' ' + chr(0x201d), height=14, width=30)
        self.assertTrue(model_furniture._attach_quote(mark, [host, mark], 40))
        self.assertEqual(len(host.text.split()), len(host.words))


class Outline(unittest.TestCase):
    def test_bookmarks_of_the_scans_are_no_chapters(self):
        # A scan program can add one bookmark for each page, or the same title many times.
        pages = [(0, f'C:/scans/page {n}.tif', n) for n in range(1, 41)]
        self.assertEqual(model_outline.useful(pages, 40), [])
        blank = [(0, 'Blank Page', n) for n in (1, 20, 39)]
        self.assertEqual(model_outline.useful(blank, 40), [])
        chapters = [(0, 'The river', 3), (0, 'The mill', 20), (0, 'Contents', 99)]
        self.assertEqual(model_outline.useful(chapters, 40), chapters[:2])
        numbers = [(0, str(n), 3 * n) for n in range(1, 10)] + [(0, f'Chapter {n}', 3 * n + 1) for n in range(1, 4)]
        self.assertEqual(model_outline.useful(numbers, 40), numbers)
        # Many section bookmarks below few chapters are a detailed outline, not the bookmarks of the scans.
        sections = [(0, f'Part {n}', 10 * n) for n in range(1, 4)] + [(1, f'Section {n}', n) for n in range(1, 31)]
        self.assertEqual(model_outline.useful(sections, 40), sections)

    def test_bookmark_finds_its_heading_or_makes_one(self):
        # The second chapter title is in body type, so only its bookmark shows that it is a heading.
        def chapter(number, title):
            return page(number, [line(LEFT, 300, title, height=80, width=600)] + prose(500, 8, first=number))
        quiet = page(4, [line(LEFT, 300, 'The mill', width=300)] + prose(500, 8, first=4))
        book = classify([chapter(2, 'The river'), body_page(3), quiet, body_page(5), chapter(6, 'The bank')])
        lines = book.lines_by_page()
        found = model_outline.apply(book, [(0, 'The river', 2), (0, 'The mill', 4), (0, 'Behind the hills', 5), (0, '3', 6)])
        self.assertEqual(found, (2, 1, 1))
        heads = [' '.join(lines[n][i].text for n, i, *_ in b.lines) for b in book.blocks if b.kind == 'section_header']
        self.assertEqual(heads, ['The river', 'The mill', 'The bank'])
        self.assertEqual(book.toc_extra, [(5, 'Behind the hills', True)])

    def test_bookmark_with_words_does_not_take_another_heading(self):
        # Only a bookmark with a number and no words takes a heading with other text, and each bookmark stays on its own page.
        def chapter(number, title):
            return page(number, [line(LEFT, 300, title, height=80, width=600)] + prose(500, 8, first=number))
        book = classify([body_page(1), chapter(2, 'Xqzt Vvk'), chapter(3, 'Chapter Six'), chapter(4, 'The bank')])
        found = model_outline.apply(book, [(0, 'Chapter Five', 2), (0, 'Chapter Six', 3), (0, 'Introduction', 4)])
        self.assertEqual(found, (1, 0, 2))
        self.assertEqual(book.toc_extra, [(2, 'Chapter Five', True), (4, 'Introduction', True)])

    def test_short_bookmark_finds_its_heading_with_a_chapter_number(self):
        self.assertTrue(model_outline._same('Home', '1 HOME'))
        self.assertFalse(model_outline._same('Home', '1 RAIN'))
        self.assertFalse(model_outline._same('3', '4'))

    def test_a_bookmark_of_a_title_with_a_year_can_lack_the_chapter_number(self):
        title = [line(1180, 300, '7', height=110, width=60), line(700, 420, '1984 in the City', height=120, width=1000)]
        for name, found in (('1984 in the City', (1, 0, 0)), ('1985 in the City', (0, 0, 1))):
            book = classify([body_page(n) if n != 9 else page(9, title + prose(800, 18)) for n in range(1, 12)])
            self.assertEqual(model_outline.apply(book, [(0, name, 9)]), found)

    def test_part_label_goes_into_the_new_heading(self):
        # The part label stays above its chapter title, so the chapter keeps its page break.
        quiet = page(3, [line(LEFT, 300, 'PART TWO', width=300), line(LEFT, 400, 'The mill', width=300)] + prose(500, 8, first=3))
        book = classify([body_page(1), body_page(2), quiet, body_page(4)])
        self.assertEqual(model_outline.apply(book, [(0, 'The mill', 3)]), (0, 1, 0))
        lines = book.lines_by_page()
        heads = [(' '.join(lines[n][i].text for n, i, *_ in b.lines), b.page_break) for b in book.blocks if b.kind == 'section_header']
        self.assertEqual(heads, [('PART TWO The mill', True)])


class ShortFiles(unittest.TestCase):
    def breaks(self, *parts):
        # Each part is (kind, text); a title is a chapter title with its own file.
        lines, blocks = {1: []}, []
        for kind, text in parts:
            block = book_model.Block(kind, level=int(kind == 'section_header'))
            if text:
                block.lines = [[1, len(lines[1]), 'start', None]]
                lines[1].append(line(LEFT, 300, text))
            blocks.append(block)
        model_html._short_files(blocks, lines)
        return [b.page_break for b in blocks if b.kind == 'section_header']

    def test_a_title_after_a_few_words_starts_no_file(self):
        title, few, prose = ('section_header', 'The mill'), ('text', 'by A. Writer'), ('text', ' '.join(WORDS))
        self.assertEqual(self.breaks(title, few, title, prose, title), [True, False, True])
        self.assertEqual(self.breaks(few, title, prose), [False])
        # The first title of a book has nothing before it to share the screen with.
        self.assertEqual(self.breaks(('page_anchor', ''), title, prose), [True])

    def test_short_texts_add_up(self):
        title, few = ('section_header', 'A song'), ('text', 'one short line of the song')
        self.assertEqual(self.breaks(title, few, title, few, title, few), [True, False, True])

    def test_a_picture_fills_its_screen(self):
        title = ('section_header', 'The mill')
        self.assertEqual(self.breaks(title, ('picture', ''), title), [True, True])

    def test_a_short_contents_page_keeps_its_screen(self):
        self.assertEqual(self.breaks(('text', 'CONTENTS'), ('document_index', 'The mill'), ('section_header', 'The mill')), [True])
        # A contents page in the type of the body is plain text, but its lines name the chapters.
        contents = [('section_header', 'CONTENTS'), ('text', 'The mill'), ('text', 'The river')]
        self.assertEqual(self.breaks(*contents, ('section_header', 'The mill')), [True, True])


class SpacedLists(unittest.TestCase):
    # The sayings fill the line, and every sixth one goes on in a close second line.
    def sayings(self, number, head):
        out, y = [line(900, 180, head, 34, 700)], 300
        for k in range(18):
            out.append(line(LEFT, y, f'Saying {" ".join(WORDS[(number * 5 + k + j) % len(WORDS)] for j in range(8))}.', width=RIGHT - LEFT))
            if k % 6 == 0:
                out[-1].text = out[-1].text[:-1]
                y += 55
                out.append(line(LEFT, y, 'to market.', width=200))
            y += 120
        return page(number, out)

    def test_each_saying_is_a_paragraph_and_the_head_near_them_goes(self):
        book = classify([self.sayings(n, 'THE OLD MILL SAYINGS') for n in range(1, 9)])
        self.assertEqual({p.lines[0].role for p in book.pages}, {'running_head'})
        texts = [text for kind, _, text in blocks(book) if kind == 'text']
        self.assertEqual(len(texts), 8 * 18)
        self.assertEqual(sum(text.endswith('to market.') for text in texts), 8 * 3)

    def test_the_wide_step_stays_the_step_of_a_typescript_with_close_notes(self):
        def step_of(wide, close, size=42):
            return model_geometry.line_step([(120, text, 42, n) for n in range(15) for text in wide] + [(55, close, size, n) for n in range(15)], 42)
        self.assertIsNone(step_of(['the river ran', 'and the boys', 'The mill'] * 2, 'of the works'))
        # A script without small letters does not show which lines go on.
        self.assertIsNone(step_of(['川'] * 6, '山'))
        self.assertEqual(step_of(['Saying'] * 6, 'the bank'), 55)
        self.assertIsNone(step_of(['Saying'] * 6, 'the bank', size=30))
        self.assertIsNone(model_geometry.line_step([], 42))

    def poem(self, number, notes=0):
        out = [line(600, 300 + k * PITCH + k // 6 * PITCH, WORDS[(number + k) % len(WORDS)].capitalize() + ' the river ran', width=640 + k % 4 * 50) for k in range(18)]
        out += [line(LEFT, 1700 + k * 36, '1 The river ran past the old mill' if k == 0 else 'and the boys watched it from', 26, RIGHT - LEFT) for k in range(notes)]
        return page(number, out)

    def test_poems_with_close_notes_or_a_few_pages_of_prose_keep_their_stanzas(self):
        plain = [text for kind, _, text in blocks(classify([self.poem(n) for n in range(1, 31)])) if kind == 'text']
        noted = [text for kind, _, text in blocks(classify([self.poem(n, notes=3) for n in range(1, 31)])) if kind == 'text']
        self.assertEqual(noted, plain)
        after = [page(n, prose(300, 40, first=n, height=36, pitch=38)) for n in (31, 32)]
        mixed = [text for kind, _, text in blocks(classify([self.poem(n) for n in range(1, 31)] + after)) if kind == 'text']
        self.assertEqual(mixed[:len(plain)], plain)

    def test_the_number_and_the_author_of_an_item_at_the_page_edge_stay(self):
        pages = []
        for n in range(1, 21):
            out, y = [], 300
            for k in range(6):
                out.append(line(1200, y, str((n - 1) * 6 + k + 1), width=60))
                out.append(line(LEFT, y + 120, f'Saying {WORDS[(n * 6 + k) % len(WORDS)]} of the old mill and the boys', width=RIGHT - LEFT))
                out.append(line(LEFT, y + 175, 'by the bank.', width=400))
                y += 295
            pages.append(page(n, out + [line(LEFT, y, 'Matthew' if n % 2 else 'Old saying', width=300)]))
        book = classify(pages)
        self.assertEqual({ln.role for p in book.pages for ln in p.lines}, {'text'})


class DropCaps(unittest.TestCase):
    def test_place_of_a_drop_cap(self):
        # The first two lines start right of the column and the first word lost its large letter.
        rows = [(300, 100, 600, 80, 'CHAPTER THREE')] + [(380, 300 + 60 * k, 1500, 40, t) for k, t in enumerate(['uran Duran sang loud', 'in the car on the road'])]
        rows += [(300, 420 + 60 * k, 1580, 40, 'the river ran past the old mill and the boys') for k in range(4)]
        places = page_ocr._drop_cap_places(rows)
        self.assertEqual([i for i, _ in places], [1])
        x, y, w, h = places[0][1]
        self.assertTrue(x < 300 and x + w < 380 and y < 300 and y + h >= 400)

    def test_indented_block_with_capitals_is_no_place(self):
        # The first word of an indented quote starts with a capital, so no letter is lost.
        rows = [(300, 300 + 60 * k, 1580, 40, 'the river ran past the old mill and the boys') for k in range(3)]
        rows += [(380, 520 + 60 * k, 1500, 40, t) for k, t in enumerate(['Quote of the river', 'and the boys watched'])]
        rows += [(300, 700, 1580, 40, 'the river ran past the old mill and the boys')]
        self.assertEqual(page_ocr._drop_cap_places(rows), [])

    def test_marks_before_the_first_word_give_its_start(self):
        # A part of the large letter came as a mark "„" before "uran", so the start is the box of "uran".
        text = font_style.Text('„ uran Duran')
        text.boxes = [(310, 300, 20, 40), (380, 300, 100, 40), (500, 300, 100, 40)]
        self.assertEqual(page_ocr._first_word(text), 1)

    def test_words_of_the_book_choose_the_letter(self):
        # An ornate "K" can read as "X", and only "keista" is a word of the book.
        def text(t, cap=False):
            out = font_style.Text(t)
            out.drop_cap = cap
            return out
        lines = [(0, 0, 10, 10, text('Xeista, bet gerai', True)), (0, 20, 10, 10, text('Labai keista, keista diena')),
                 (0, 40, 10, 10, text('Dora came', True)), (0, 60, 10, 10, text('kora')), (0, 80, 10, 10, text('TI think', True)), (0, 100, 10, 10, text('I am, I go'))]
        self.assertEqual(book._drop_cap_words([(1, (100, 100, lines))]), (3, 2))
        self.assertEqual([str(ln[4]) for ln in lines[::2]], ['Keista, bet gerai', 'Dora came', 'I think'])


class SplitRows(unittest.TestCase):
    def test_two_lines_of_one_row_are_one_paragraph(self):
        # OCR cut the row "Presently she stopped, and said to herself:" into two lines.
        lines = prose(300, 6) + [line(LEFT, 700, 'Presently she stopped,', width=600), line(LEFT + 640, 690, 'and said to herself:', width=560)]
        lines += prose(760, 6, first=3)
        kinds = [(kind, text) for kind, _, text in blocks(classify([page(1, lines)]))]
        self.assertIn(('text', 'Presently she stopped, and said to herself:'), kinds)

    def test_small_marks_in_a_drawing_go(self):
        # Letters in a drawing read as "1ESS -", but the label "NATURAL" and a web address stay.
        pic = types.SimpleNamespace(box=(300, 1000, 900, 800))
        words = model_furniture.collections.Counter({'river': 5})
        marks = [book_model.Line((450, 1400, 100, 20), t, []) for t in ('1ESS -', "'TflEASU", '_^', 'NATURAL', 'klausykla.lt', 'river 12', '1934 m.', 'McCartney', "O'Brien")]
        self.assertEqual([model_furniture._picture_mark(ln, [pic], 40, words) for ln in marks], [True, True, True] + [False] * 6)


class NotesAcrossPages(unittest.TestCase):
    def notes(self, first, second):
        def with_notes(n, texts):
            foot = [line(LEFT, 300 + 15 * PITCH + 36 * k, t, height=28, width=RIGHT - LEFT) for k, t in enumerate(texts)]
            return page(n, prose(300, 12, first=n) + foot)
        book = classify([body_page(1), with_notes(2, first), with_notes(3, second), body_page(4)])
        self.html = model_html.write_html(book)
        return [text for kind, _, text in blocks(book) if kind == 'footnote']

    def test_a_note_goes_on_at_the_foot_of_the_next_page(self):
        found = self.notes(['1 See the book of the mill, which the boys took and'], ['carried to the river.', '2 See the road.'])
        self.assertEqual(found, ['1 See the book of the mill, which the boys took and carried to the river.', '2 See the road.'])
        self.assertIn('took and carried to the river.</p>', self.html)

    def test_a_split_word_of_a_note_gets_whole(self):
        self.notes(['1 See the book of the mill and the long ri-'], ['ver in the town.', '2 See the road.'])
        self.assertIn('the long river in the town.', self.html)

    def test_a_name_goes_on_only_before_the_next_number(self):
        first = ['1 See the book of the mill that belongs to']
        self.assertEqual(len(self.notes(first, ['John Miller and the boys.', '2 See the road.'])), 2)
        self.assertEqual(len(self.notes(first, ['John Miller and the boys.', '5 See the road.'])), 3)

    def test_a_note_that_shares_a_line_with_the_rest_links_on_its_own_page(self):
        first, second = prose(300, 12, first=2), prose(300, 12, first=3)
        for body in (first, second):
            body[4].text += '2'
            body[4].words[-1].text += '2'
        foot = [line(LEFT, 300 + 15 * PITCH, t, height=28, width=RIGHT - LEFT) for t in ('1 See the book of the mill, which the boys took and', 'carried to the river. 2 See the road.')]
        book = classify([body_page(1), page(2, [*first, foot[0]]), page(3, [*second, foot[1]]), body_page(4)])
        refs, _ = model_writer._note_links(book, book.lines_by_page())
        self.assertIn(id(second[4].words[-1]), refs)
        self.assertNotIn(id(first[4].words[-1]), refs)

    def test_a_note_with_a_lost_number_does_not_join(self):
        # The numbers 109 and 111 show that the block between them is the note 110.
        self.assertEqual(len(self.notes(['109 See the archive of the town, p. 178'], ['no John Miller, The Mill, p. 5.', '111 See the road.'])), 3)

    def test_a_name_does_not_join_when_each_page_starts_again_with_one(self):
        def foot(*texts):
            return [line(LEFT, 300 + 15 * PITCH + 36 * k, t, height=28, width=RIGHT - LEFT) for k, t in enumerate(texts)]
        pages = [page(1, prose(300, 12) + foot('1 See the town.')), page(2, prose(300, 12, first=2) + foot('1 See the archive of the town, p. 5')),
                 page(3, prose(300, 12, first=3) + foot('Miller, The Old Mill, p. 7.', '2 See the road.'))]
        self.assertEqual(len([1 for kind, *_ in blocks(classify(pages)) if kind == 'footnote']), 4)

    def test_the_last_note_of_a_shared_line_goes_on(self):
        found = self.notes(['1 See the mill. 2 See the archive of the town of'], ['Miller, The Old Mill, p. 7.', '3 See the road.'])
        self.assertEqual(len(found), 2)

    def test_other_notes_stay_apart(self):
        self.assertEqual(len(self.notes(['1 See the book of the mill.'], ['carried to the river.', '2 See the road.'])), 3)
        self.assertEqual(len(self.notes(['1 See the book of the mill and'], ['2 See the road of the river.'])), 2)


class NoteNumbersAfterAQuotation(unittest.TestCase):
    def linked(self, text):
        words = line(LEFT, 300, text).words
        found = model_writer._note_ref([words], '2', set())
        return found and found[0].text

    def test_a_number_on_the_line_after_a_quoted_sentence_is_the_mark(self):
        self.assertEqual(self.linked('„the river ran past the mill..." 2 and the boys'), '2')

    def test_a_surer_mark_of_the_page_goes_before_a_count(self):
        self.assertEqual(self.linked('„Go home!" 2 boys came to the old mill.2 Then'), 'mill.2')

    def test_a_number_after_a_word_or_a_quoted_title_is_no_mark(self):
        for text in ('on the day of May 2 the boys', 'they read „The Mill" 2 times'):
            self.assertIsNone(self.linked(text))


class NoteMarks(unittest.TestCase):
    def test_a_note_can_start_with_a_year(self):
        self.assertEqual(model_geometry.NOTE_START.match('41 1938 m. kovo 11 d.').group(1), '41')
        self.assertIsNone(model_geometry.NOTE_START.match('1938 m. kovo 11 d.'))

    def test_a_mark_can_follow_a_bracket(self):
        self.assertEqual(model_writer.NOTE_MARK.fullmatch('31)15.').group(2), '15')
        self.assertEqual(model_writer.NOTE_MARK.fullmatch('žmonių152.').group(2), '152')


class FootOfPage(unittest.TestCase):
    def note_lines(self, body, notes):
        return [ln.text for ln in model_html._notes(body + notes, LINE, PITCH)[1]]

    def lines(self, heights):
        return [model_geometry.LineMeasures(None, line(LEFT, 2000 + k * 40, f'{k + 1} note text', height=h), 1.0) for k, h in enumerate(heights)]

    def test_a_note_before_the_last_body_lines_is_found_by_its_place(self):
        body = [model_geometry.LineMeasures(None, ln, 1.0) for ln in prose(300, 10)]
        notes = self.lines([30, 30])
        self.assertEqual([ln.text for ln in model_html._notes(body[:5] + notes + body[5:], LINE, PITCH)[1]], ['1 note text', '2 note text'])

    def test_a_higher_note_line_in_the_small_line_step_stays_a_note(self):
        body = [model_geometry.LineMeasures(None, ln, 1.0) for ln in prose(300, 10)]
        self.assertEqual(self.note_lines(body, self.lines([30, 36, 30])), ['1 note text', '2 note text', '3 note text'])

    def test_wide_notes_do_not_move_the_margins_of_the_text(self):
        notes = [line(LEFT - 50, 1000 + k * 40, 'a note in small type that is wider than the text', height=28, width=RIGHT - LEFT + 100) for k in range(14)]
        lines = [model_geometry.LineMeasures(None, ln, 1.0) for ln in prose(300, 10) + notes]
        self.assertEqual(model_geometry.body_edges(lines, LINE), (LEFT, RIGHT))

    def test_verse_does_not_give_the_margins_of_the_small_text_below_it(self):
        verse = [line(700, 300 + k * PITCH, 'The river ran past the mill', width=600 + k % 3 * 100) for k in range(8)]
        lines = [model_geometry.LineMeasures(None, ln, 1.0) for ln in verse + prose(300 + 9 * PITCH, 24, height=33)]
        self.assertEqual(model_geometry.body_edges(lines, LINE)[1], RIGHT)

    def test_an_italian_article_and_a_list_are_no_misread_number(self):
        for body, texts in (('mill1', ['1 La famiglia dei signori di Firenze e', 'i Medici erano padroni della terra']), ('mill', ['h. The mill', 'i. The river', 'j. The hill'])):
            notes = [line(LEFT, 300 + 13 * PITCH + k * 90, text, height=32) for k, text in enumerate(texts)]
            lines = prose(300, 11) + [line(LEFT, 300 + 11 * PITCH, f'the river ran past the old {body} and the boys', width=RIGHT - LEFT)] + notes
            found = classify([body_page(1), page(2, lines), body_page(3)])
            self.assertEqual([ln.text for ln in found.pages[1].lines[-len(texts):]], texts)

    def test_a_list_in_small_type_with_even_steps_is_no_note(self):
        lines = [line(LEFT, 300 + n * 208 + k * 56, text, height=36, width=RIGHT - LEFT) for n in range(5)
                 for k, text in enumerate((f'{n + 1}. The river ran past the old mill and the boys', 'watched it from the bank while the sun', 'went down behind the hills'))]
        found = blocks(classify([body_page(1), body_page(2), page(3, lines), body_page(4)]))
        self.assertNotIn('footnote', [kind for kind, _, _ in found])

    def test_a_first_mark_read_as_a_letter_is_a_number_again(self):
        def first(note, mark='', gap=2 * PITCH, more=()):
            lines = prose(300, 10)
            lines[4] = line(LEFT, 300 + 4 * PITCH, 'the river ran past the old mill' + mark + ' and the boys', width=RIGHT - LEFT)
            lines += [line(LEFT, 300 + 9 * PITCH + gap + k * 45, text, height=32) for k, text in enumerate((note, *more))]
            parts = [model_geometry.LineMeasures(None, ln, 1.0) for ln in lines]
            model_html._repair_note_marks([(None, parts, None)], LINE, PITCH)
            return lines[10].text
        self.assertEqual(first('i. The mill burned down.'), '1. The mill burned down.')
        self.assertEqual(first('l The mill burned down.', '1', PITCH), '1 The mill burned down.')
        for args in (('l The mill burned down.',), ('i. The mill burned down.', '', PITCH), ('i. the mill', '1'), ('i. The mill', '', 2 * PITCH, ('ii. The river',))):
            self.assertEqual(first(*args), args[0])

    def test_an_uneven_line_step_does_not_end_the_notes(self):
        body = [model_geometry.LineMeasures(None, ln, 1.0) for ln in prose(300, 10)]
        notes = [model_geometry.LineMeasures(None, line(LEFT, y, text, height=35), 1.0)
                 for y, text in ((1000, '1. The mill burned down'), (1045, 'in the summer.'), (1102, 'Nobody knew it.'))]
        self.assertEqual(len(self.note_lines(body, notes)), 3)

    def test_body_lines_in_the_body_step_are_no_notes(self):
        body = [model_geometry.LineMeasures(None, ln, 1.0) for ln in prose(300, 10)]
        self.assertEqual(self.note_lines(body, []), [])


class Notes(unittest.TestCase):
    def test_a_page_in_small_type_is_text_and_keeps_its_order(self):
        small = [dataclasses.replace(ln, box=(*ln.box[:3], round(0.78 * LINE))) for ln in prose(300, 20)]
        note = line(LEFT, 300 + 23 * PITCH, '1 The old book of the mill.', height=round(0.7 * LINE), width=700)
        for extra, notes in (([], []), ([note], ['1 The old book of the mill.'])):
            lines = [dataclasses.replace(ln, words=list(ln.words)) for ln in small] + extra
            found = blocks(classify([body_page(n) for n in range(1, 5)] + [page(5, lines), body_page(6)]))
            self.assertEqual([text for kind, _, text in found if kind == 'footnote'], notes)

    def test_a_numbered_or_quoted_paragraph_after_a_gap_in_small_type_is_text(self):
        for start in ('2. The mill and the river', '“The mill and the river'):
            lines = [dataclasses.replace(ln, box=(*ln.box[:3], round(0.78 * LINE)), words=list(ln.words)) for ln in prose(300, 8) + prose(300 + 10 * PITCH, 12)]
            lines[8] = line(LEFT, 300 + 10 * PITCH, start, height=round(0.78 * LINE), width=RIGHT - LEFT)
            found = blocks(classify([body_page(n) for n in range(1, 5)] + [page(5, lines), body_page(6)]))
            self.assertNotIn('footnote', [kind for kind, _, _ in found], start)

    def test_note_mark_before_a_quote_mark(self):
        # A raised quote mark can come after the note mark, and the word keeps its note.
        for quote in (chr(0x2019), "'", chr(0xab)):
            with self.subTest(quote=quote):
                self.assertEqual(model_writer.NOTE_MARK.fullmatch('said1' + quote).group(2), '1')

    def test_note_mark_links_to_its_footnote(self):
        lines = prose(300, 8)
        lines.append(line(LEFT, 300 + 8 * PITCH, 'the boys watched the mill1 from the bank.', width=900))
        lines.append(line(LEFT, 3200, '1 The old mill stood by the river.', height=28, width=800))
        book = classify([body_page(1), page(2, lines), body_page(3)])
        from calibre_plugins.pdf_ocr.model import model_writer
        out = model_writer.write_html(book)
        self.assertIn('mill<a class="ocr-noteref" role="doc-noteref" href="#note_2_1" id="ref_note_2_1"><sup>1</sup></a>', out)
        self.assertIn('<a href="#ref_note_2_1" id="note_2_1" role="doc-backlink">1</a> The old mill', out)

    def test_note_link_after_a_hyphen_join_stays_whole(self):
        from calibre_plugins.pdf_ocr.model import model_writer
        parts = ['the wind-']
        link = '<a class="ocr-noteref" href="#n" id="ref_n"><sup>1</sup></a>'
        model_writer._add_part(parts, f'mill{link} from the bank', 'glue', 7)
        self.assertEqual(parts, [f'the windmill{link}<span id="page_7"></span>', 'from the bank'])

    def test_names_and_scene_marks_are_not_note_marks(self):
        lines = prose(300, 8)
        lines.append(line(LEFT, 300 + 8 * PITCH, 'the CO2 of the mill rose.', width=900))
        lines.append(line(1000, 300 + 10 * PITCH, '* * *', width=200))
        lines.append(line(LEFT, 3200, '2 The old mill stood by the river.', height=28, width=800))
        lines.append(line(LEFT, 3240, '* A note of the translator.', height=28, width=800))
        book = classify([body_page(1), page(2, lines), body_page(3)])
        from calibre_plugins.pdf_ocr.model import model_writer
        self.assertNotIn('ocr-noteref', model_writer.write_html(book))

    def test_raised_number_apart_is_a_mark_and_a_date_is_not(self):
        lines = prose(300, 8)
        mill = line(LEFT, 300 + 8 * PITCH, 'the boys saw the mill 1 and on May 2 the river rose.', width=1500)
        for w in mill.words:
            # The words of the line stand on one base line, and the note mark is small and high.
            w.box = (w.box[0], w.box[1], w.box[2], 15) if w.text == '1' else (w.box[0], w.box[1] + 10, w.box[2], 30) if w.text == '2' else w.box
        lines.append(mill)
        lines.append(line(LEFT, 3200, '1 The old mill stood by the river.', height=28, width=800))
        lines.append(line(LEFT, 3240, '2 A note on the river.', height=28, width=800))
        book = classify([body_page(1), page(2, lines), body_page(3)])
        from calibre_plugins.pdf_ocr.model import model_writer
        out = model_writer.write_html(book)
        self.assertIn('<sup>1</sup>', out)
        self.assertNotIn('<sup>2</sup>', out)

    def test_two_notes_on_one_line_get_two_paragraphs(self):
        lines = prose(300, 8)
        lines.append(line(LEFT, 300 + 8 * PITCH, 'the mill1 and the river2 rose.', width=900))
        lines.append(line(LEFT, 3200, '1 Ibid., p. 182. 2 The old mill stood by the river.', height=28, width=1500))
        book = classify([body_page(1), page(2, lines), body_page(3)])
        from calibre_plugins.pdf_ocr.model import model_writer
        out = model_writer.write_html(book)
        self.assertIn('href="#note_2_2"', out)
        self.assertIn('p. 182.</p>\n<p class="ocr-footnote" style="font-size:0.8em"><a href="#ref_note_2_2" id="note_2_2" role="doc-backlink">2</a> The old', out)

    def test_shared_note_line_in_italics_and_after_a_quote_stays_whole(self):
        lines = prose(300, 8)
        lines.append(line(LEFT, 300 + 8 * PITCH, 'the mill1 and the river2 and the bank3 rose.', width=1200))
        lines.append(line(LEFT, 3200, '1 Ibid., p. 182. 2 He said "No." 3 The old mill.', height=28, width=1500, style='i'))
        book = classify([body_page(1), page(2, lines), body_page(3)])
        from calibre_plugins.pdf_ocr.model import model_writer
        out = model_writer.write_html(book)
        import xml.dom.minidom
        xml.dom.minidom.parseString('<body>' + out.replace('&', '&amp;').replace('&amp;amp;', '&amp;') + '</body>')
        for n in (1, 2, 3):
            self.assertIn(f'id="note_2_{n}"', out)
        self.assertEqual(out.count('class="ocr-footnote"'), 3)

    def test_volume_number_does_not_start_a_note(self):
        lines = prose(300, 8)
        lines.append(line(LEFT, 300 + 8 * PITCH, 'the mill1 and the river2 rose.', width=900))
        lines.append(line(LEFT, 3200, '1 Smith, vol. 2 of the works.', height=28, width=800))
        lines.append(line(LEFT, 3240, '2 The old mill stood by the river.', height=28, width=800))
        book = classify([body_page(1), page(2, lines), body_page(3)])
        from calibre_plugins.pdf_ocr.model import model_writer
        out = model_writer.write_html(book)
        self.assertIn('id="note_2_2" role="doc-backlink">2</a> The old mill', out)


class SpacedWords(unittest.TestCase):
    KNOWN = {'the', 'old', 'mill', 'velnias', 'price', 'and'}

    def join(self, line_, others=('Telheimas', 'Ramelienė', 'Fon', 'velnias', 'Batistą', 'Henrikas', 'price')):
        text = ' '.join(f'{word}. {word}! {word}?' for word in others)
        html, count = word_repair.join_spaced_words(f'<body><p>{text}</p><p>{line_}</p></body>', self.KNOWN.__contains__)
        return re.findall(r'<p>(.*?)</p>', html)[1], count

    def test_name_in_pieces_gets_the_letters_of_the_other_places(self):
        for pieces, joined in (('T e1he imas', 'Telheimas'), ('R a m e 1 i e n ė.', 'Ramelienė.'), ('F onTe1h e i ma s, the old mill', 'Fon Telheimas, the old mill'),
                               ('The old v e 1 n i a s', 'The old velnias'), ('T E L H E I M A S', 'TELHEIMAS'), ('H e n r į k a s', 'Henrikas')):
            self.assertEqual(self.join(pieces)[0], joined)

    def test_other_text_stays(self):
        self.assertEqual(self.join('T e l h e i m a s’ and')[0], 'Telheimas’ and')
        for text in ('the old mill', 'v e l n i a s’t', 'T. E. Lawrence', 'x y z', 'Price 1', '1 1 1', 'Telheimas a n d the mill', 'Fon Telheimas', 'v ė l i n ė s'):
            self.assertEqual(self.join(text), (text, 0))

    def test_right_word_stays_when_the_book_has_a_similar_one(self):
        for pieces, other, joined in (('w ü r d e', 'wurde', 'würde'), ('M ü l l e r', 'Muller', 'Müller'), ('Α Ν Θ Ρ Ω Π Ο Ι', 'άνθρωποι', 'ΑΝΘΡΩΠΟΙ'),
                                      ('M a c D o n a l d', 'MacDonald', 'MacDonald')):
            html, _ = word_repair.join_spaced_words(f'<body><p>{other}. {other}. {other}.</p><p>{pieces}</p></body>', {'würde', 'wurde'}.__contains__)
            self.assertIn(f'<p>{joined}</p>', html)

    def test_numbers_moves_and_shown_letters_stay(self):
        known = {'chapter', 'chapters', 'das', 'cat', 'bad', 'eats', 'seats'}
        for text, other in (('C h a p t e r 5', 'chapters'), ('D a 5', 'das'), ('c a t', 'cat'), ('B A D C', 'bad'), ('5 e a t s', 'seats'), ('Mari Anna came', 'Marianna')):
            html = f'<body><p>{other}. {other}. {other}.</p><p>{text}</p></body>'
            self.assertNotIn(f'<p>{other}', word_repair.join_spaced_words(html, known.__contains__)[0].split('</p>', 1)[1].lower(), text)

    def test_last_mark_can_be_another_case(self):
        self.assertEqual(self.join('B a t i s t a')[0], 'Batista')

    def test_word_needs_three_other_places(self):
        self.assertEqual(self.join('N o r a s', ('Noras',))[0], 'Noras')
        html = '<body><p>Noras. Noras!</p><p>N o r a s</p></body>'
        self.assertEqual(word_repair.join_spaced_words(html, self.KNOWN.__contains__), (html, 0))

    def test_word_of_the_book_that_is_no_known_word_stays_in_pieces(self):
        self.assertEqual(self.join('n a j e', ('naje',))[0], 'n a j e')


class PlayHeadings(unittest.TestCase):
    def book(self, rows):
        # Each row is (page, kind, level, text), and each text is one line of its page.
        texts = {}
        blocks_ = []
        for number, kind, level, text in rows:
            own = texts.setdefault(number, [])
            blocks_.append(book_model.Block(kind, None, [[number, len(own) + k, 'space', None] for k in range(len(text.split(' / ')))], level=level, size=10))
            own += text.split(' / ')
        book = book_model.Book('en', pages=[page(n, [line(LEFT, 300 + 80 * k, t) for k, t in enumerate(own)]) for n, own in texts.items()])
        book.blocks = blocks_
        return book

    def heads(self, book):
        return [(level, text) for kind, level, text in blocks(book) if kind == 'section_header']

    def test_label_with_a_number(self):
        for text, lang, found in (('Pirmoji scena', 'lt', ('scena', 1)), ('ACT IV', 'en', ('act', 4)), ('3 dalis', 'lt', ('dalis', 3)), ('The old mill', 'en', None),
                                  ('SCENE', 'en', None), ('My life', 'en', None), ('Year 12 of the war', 'en', None)):
            self.assertEqual(model_labels.label_number(text, lang), found, text)

    def test_scenes_that_start_again_go_below_the_acts(self):
        rows, n = [], 1
        for act in (1, 2, 3):
            for scene in (1, 2, 3):
                if scene == 1:
                    rows.append((n, 'section_header', 1, f'ACT {act}'))
                rows += [(n, 'section_header', 1, f'SCENE {scene}'), (n, 'text', 0, 'The river ran past / the old mill.')]
                n += 1
        book = self.book(rows)
        model_labels.nested_labels(book)
        self.assertEqual({(level, text.split()[0]) for level, text in self.heads(book)}, {(1, 'ACT'), (2, 'SCENE')})

    def test_labels_without_other_labels_above_them_keep_their_level(self):
        for numbers in ((1, 2, 3, 4), (1, 2, 1, 2)):
            book = self.book([(n, 'section_header', 1, f'CHAPTER {k}') for n, k in enumerate(numbers, 1)])
            self.assertEqual(model_labels.nested_labels(book), 0)
            self.assertEqual({level for level, _ in self.heads(book)}, {1})

    def test_repeated_line_below_the_titles_is_no_heading(self):
        rows = [row for n, title in enumerate(('The Mill', 'The River', 'The Bank'), 1)
                for row in ((n, 'section_header', 1, title), (n, 'text', 0, 'A play'), (n, 'section_header', 2, 'CHARACTERS'), (n, 'text', 0, 'Anna / Bert'))]
        book = self.book(rows)
        self.assertEqual(model_html._repeated_heads(book, 12), 3)
        self.assertEqual([text for _, text in self.heads(book)], ['The Mill', 'The River', 'The Bank'])
        self.assertIn('CHARACTERS', text_of(book))

        # A heading in the type of the text or larger, such as "Introduction", is a part of its chapter.
        self.assertEqual(model_html._repeated_heads(self.book(rows), 9), 0)

    def test_repeated_heading_below_a_paragraph_stays(self):
        rows = [row for n, title in enumerate(('The Mill', 'The River', 'The Bank'), 1)
                for row in ((n, 'section_header', 1, title), (n, 'text', 0, 'The river ran past / the old mill.'), (n, 'section_header', 2, 'NOTES'))]
        self.assertEqual(model_html._repeated_heads(self.book(rows), 12), 0)

    def test_line_that_is_usually_text_is_no_heading(self):
        rows = [(n, 'text', 0, text) for n in range(1, 5) for text in ('The river ran past / the old mill.', 'Pause')]
        book = self.book([*rows, (5, 'text', 0, 'The wind came / cold.'), (5, 'section_header', 2, 'Pause')])
        self.assertEqual(model_html._repeated_heads(book, 12), 1)
        # A title at the top of a page can be the name of a person who speaks.
        self.assertEqual(model_html._repeated_heads(self.book([(5, 'section_header', 1, 'Pause'), *((n + 5, *row) for n, *row in rows)]), 12), 0)

    def test_days_and_kings_do_not_start_again(self):
        self.assertEqual(model_labels.restarted_labels([('scene', 1), ('scene', 2), ('scene', 1), ('henry', 5), ('march', 3), ('march', 7), ('march', 4)]), {'scene'})

    def levels(self, rows):
        # Each row has the headings of one page, with prose below each.
        pages = [body_page(1)]
        for heads in rows:
            lines, y = [], 300
            for text, height in heads:
                lines.append(line(900, y, text, height, 60 * len(text), 'b'))
                lines += prose(y + 250, 6)
                y += 900
            pages += [page(len(pages) + 1, lines), body_page(len(pages) + 2)]
        book = classify(pages)
        lines = book.lines_by_page()
        return [(lines[b.lines[0][0]][b.lines[0][1]].text, b.level, b.in_part) for b in book.blocks if b.kind == 'section_header'], model_writer.write_html(book)

    def test_chapters_that_start_again_go_below_the_parts(self):
        found, html = self.levels([head for k in ('I', 'II', 'III') for head in ([(f'PART {k}', 60)], [('CHAPTER 1', 60)], [('CHAPTER 2', 60)], [('CHAPTER 3', 60)])])
        self.assertEqual({(text.split()[0], level, in_part) for text, level, in_part in found}, {('PART', 1, False), ('CHAPTER', 2, True)})
        self.assertEqual((html.count('<h2'), html.count('<h3 class="chapter"')), (3, 9))

    def test_titles_above_the_scenes_of_short_plays_are_chapters(self):
        for height in (44, 60):
            found, _ = self.levels([head for title in ('THE MILL', 'THE RIVER', 'THE BANK') for head in ([(title, height), ('SCENE 1', 80)], [('SCENE 2', 80)], [('SCENE 3', 80)])])
            self.assertEqual({(text.split()[0], level) for text, level, _ in found}, {('THE', 1), ('SCENE', 2)}, height)

    def test_line_in_capitals_above_prose_is_a_title(self):
        def middle(text, below, first):
            return page(2, [*prose(300, 8), line(1100, 960, text, width=300), *capital(prose(1160, below), first)])
        # A sign inside a sentence, a line of a script without capital letters and an open line are no titles.
        for text, below, first, found in (('THE BANK', 8, 'Then', True), ('The bank', 8, 'Then', False), ('THE BANK', 0, 'Then', False), ('NO ENTRY', 8, 'then', False),
                                          ('הלך אל הנהר', 8, 'Then', False), ('TO ANNA,', 8, 'Then', False), ('A B C', 8, 'Then', False)):
            heads = [b[2] for b in blocks(classify([body_page(1), middle(text, below, first), body_page(3), body_page(4)])) if b[0] == 'section_header']
            self.assertEqual(heads, [text] if found else [], (text, below))

    def test_line_in_capitals_at_the_paragraph_indent_is_a_title(self):
        def heads(left, above, below, text='THE BANK'):
            top = 300 + 7 * PITCH + round(above * PITCH)
            middle = page(2, [*prose(300, 8), line(left, top, text, width=300), *capital(prose(top + round(below * PITCH), 8), 'Then')])
            return [b[2] for b in blocks(classify([body_page(1), middle, body_page(3), body_page(4)])) if b[0] == 'section_header']
        self.assertEqual(heads(LEFT + 80, 2, 2), ['THE BANK'])
        # A smaller gap on one side, the left edge of the text and a line at the right are no titles.
        for left, above, below in ((LEFT + 80, 1.5, 2), (LEFT + 80, 2, 1.5), (LEFT, 2, 2), (RIGHT - 400, 2, 2)):
            self.assertEqual(heads(left, above, below), [], (left, above, below))
        # The lines of an address with empty lines between them stay text.
        address = [line(LEFT + 80, 300 + (9 + 2 * k) * PITCH, text, width=400) for k, text in enumerate(('JOHN MILLER', 'OLD MILL ROAD', 'THE BANK'))]
        book = classify([body_page(1), page(2, [*prose(300, 8), *address, *capital(prose(300 + 15 * PITCH, 8), 'Then')]), body_page(3), body_page(4)])
        self.assertNotIn('section_header', [b.kind for b in book.blocks])

    def test_titles_at_the_paragraph_indent_that_start_pages_are_chapters(self):
        pages = []
        for k, title in enumerate(('THE BANK', 'THE MILL', 'A LONG WAY', 'THE SUN')):
            pages += [page(2 * k + 1, [line(LEFT + 80, 300, title, width=300), *capital(prose(300 + 2 * PITCH, 12), 'Then')]), body_page(2 * k + 2)]
        self.assertEqual([(level, text) for kind, level, text in blocks(classify(pages)) if kind == 'section_header'], [(1, 'THE BANK'), (1, 'THE MILL'), (1, 'A LONG WAY'), (1, 'THE SUN')])

    def test_page_heads_at_the_paragraph_indent_do_not_move_the_chapters(self):
        def titled(x, y, text, height=LINE, width=300):
            pages.append(page(len(pages) + 1, [line(x, y, text, height, width), *capital(prose(y + 300 if x > 900 else y + 2 * PITCH, 12), 'Then')]))
        pages = []
        titled(950, 300, 'Part one', 90, 500)
        for name in ('BANK', 'MILL', 'WINTER', 'RIVER'):
            titled(1100, 300, f'{name} TITLE')
            for other in ('RED', 'TALL', 'QUIET'):
                titled(LEFT + 80, 300, f'{other} {name}')
        levels = {text: level for kind, level, text in blocks(classify(pages)) if kind == 'section_header'}
        self.assertEqual({level for text, level in levels.items() if text.endswith('TITLE')}, {1})
        self.assertEqual({level for text, level in levels.items() if text.startswith(('RED', 'TALL', 'QUIET'))}, {2})

    def test_signs_at_the_paragraph_indent_do_not_move_the_chapters(self):
        pages = []
        for k in range(4):
            pages.append(page(3 * k + 1, [line(1100, 300, f'{("BANK", "MILL", "WINTER", "RIVER")[k]} TITLE', width=300), *capital(prose(600, 10), 'Then')]))
            pages.append(page(3 * k + 2, [*prose(300, 8), line(LEFT + 80, 300 + 9 * PITCH, 'TELEGRAM', width=300), *capital(prose(300 + 11 * PITCH, 8), 'Then')]))
            pages.append(body_page(3 * k + 3))
        levels = [(text, level) for kind, level, text in blocks(classify(pages)) if kind == 'section_header']
        self.assertEqual({level for text, level in levels if text.endswith('TITLE')}, {1})
        self.assertEqual({level for text, level in levels if text == 'TELEGRAM'}, {2})

    def test_title_like_the_other_chapters_gets_their_level(self):
        def level(text='THE BANK', y=300, size=12, others=4, speck='', prose_pages=2, more=0, alike=1):
            pages, found = [], []
            for k in range(others + more + alike):
                last = k >= others + more
                own = line(LEFT, y if last else 300 if k < others else 900, text if last else 'THE MILL', width=300)
                pages.append(page(len(pages) + 1, [own, *([line(LEFT, 100, speck, width=20)] if last and speck else []), *prose(1200, 8)]))
                found.append(book_model.Block('section_header', lines=[[len(pages), 0, 'start', None]], level=2 if last else 1, size=size if last else 12))
                pages += [body_page(len(pages) + 1 + n) for n in range(prose_pages)]
            book = book_model.Book('en', pages=pages, blocks=found)
            self.assertEqual(model_html._even_levels(book), found[-1].level == 1)
            return found[-1].level
        self.assertEqual((level(), level(speck='/')), (1, 1))
        # Another type, place, case or number, few chapters, chapters of another kind, a line above, too many chapters and many subheadings.
        for change in ({'size': 10}, {'y': 700}, {'text': 'The bank'}, {'text': 'II. THE BANK'}, {'others': 3}, {'more': 5}, {'speck': 'the text goes on'}, {'prose_pages': 0}, {'alike': 5}):
            self.assertEqual(level(**change), 2, change)

    def test_titles_in_capitals_are_chapters_only_without_other_ones(self):
        def book(large, titles=('THE BANK', 'THE MILL', 'A LONG WAY', 'THE SUN')):
            pages = [page(2 * k + 1, [*([line(900, 200, 'Mill River Hill Wind'.split()[k], 90, 500)] if large else []), *prose(400, 8), line(1100, 1060, title, width=300),
                                      *capital(prose(1260, 12), 'Then')]) for k, title in enumerate(titles)]
            found = classify([p for own in pages for p in (own, body_page(own.number + 1))])
            return {level for kind, level, text in blocks(found) if text in titles and kind == 'section_header'}
        self.assertEqual((book(False), book(True)), ({1}, {2}))
        # A repeated line, such as the end of an act, starts no chapter.
        self.assertEqual(book(False, ['CURTAIN'] * 4), {2})

    def test_contents_with_the_page_numbers_first(self):
        titles = ['The mill', 'Long way', 'Our river', 'Wind', 'Sun and hills', 'The bank']
        places = [3, 13, 23, 33, 43, 53]

        def found(numbers, alone=False, names=titles):
            rows = []
            for title, number in zip(names, numbers):
                rows += [str(number), title] if alone else [f'{number} {title}']
            contents = page(1, [line(600, 300 + 80 * k, text, 34, 30 * len(text)) for k, text in enumerate(rows)])
            chapters = [page(n + 1, [line(900, 300, title, 70, 600), *prose(600, 20)]) for title, n in zip(titles, places)]
            return [b[2] for b in blocks(classify([contents, *chapters, body_page(60), body_page(61)])) if b[0] == 'document_index']
        self.assertEqual(found(places), [f'{n} {t}' for n, t in zip(places, titles)])
        self.assertEqual(found(places, alone=True), [x for n, t in zip(places, titles) for x in (str(n), t)])
        # The number at the right edge of the same row goes on with its title.
        rows = [x for k, (title, n) in enumerate(zip(titles, places)) for x in (line(300, 300 + 80 * k, title, 34, 30 * len(title)), line(2000, 300 + 80 * k, str(n), 34, 50))]
        chapters = [page(n + 1, [line(900, 300, title, 70, 600), *prose(600, 20)]) for title, n in zip(titles, places)]
        joined = [b[2] for b in blocks(classify([page(1, rows), *chapters, body_page(60), body_page(61)])) if b[0] == 'document_index']
        self.assertEqual(joined, [f'{t} {n}' for n, t in zip(places, titles)])
        # A word that is split at the end of a contents line joins again.
        long = [line(300, 300, 'The mill', 34, 300), line(2000, 300, '3', 34, 50), line(300, 380, 'The long story of the ri-', 34, 900), line(300, 440, 'ver', 34, 90), line(2000, 440, '13', 34, 50), *rows[4:]]
        self.assertIn('The long story of the river 13', re.sub(r'<[^>]+>', '', model_writer.write_html(classify([page(1, long), *chapters, body_page(60), body_page(61)]))))
        # Entries with dots and rising page numbers are a contents, also when they have more words than the titles.
        def dotted(numbers, others):
            texts = [f'{t} by Anna Miller ' + '.' * 40 + f' {n}' for t, n in zip(titles, numbers)]
            pages = [page(1, [line(300, 300 + 80 * k, t, 34, 1700) for k, t in enumerate(texts)]), *others]
            return sum(b[0] == 'document_index' for b in blocks(classify(pages)))
        self.assertEqual((dotted(places, [*chapters, body_page(60)]), dotted(places[::-1], [*chapters, body_page(60)])), (6, 0))
        # A list of prices or distances has dots and rising numbers too, but its rows are no titles of the book.
        self.assertEqual(dotted(places, [body_page(n) for n in range(2, 62)]), 0)
        # The numbers of a list are not the pages of the titles.
        self.assertEqual(found(places, names=['Bread', 'Milk', 'Six eggs', 'Butter', 'Some salt', 'Tea']), [])

    def test_stage_directions_at_the_page_top_are_no_chapters(self):
        from calibre_plugins.pdf_ocr.repair import structure
        prose_ = '<p>The river ran past the old mill and the boys watched it from the bank while the sun went down.</p>'
        center = '<p%s style="text-align:center">%s</p>'

        def heads(inside, kind='p', reflow=False):
            html = '<body>' + ''.join(center % (f' id="page_{n}"', f'Anna goes {word}') + prose_ + (center % ('', 'Bert sits down') + prose_) * inside
                                      for n, word in enumerate(('out', 'away', 'home'), 1)) + center % (' id="page_4"', 'THE BANK') + prose_ + '</body>'
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, 'index.html')
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(html.replace('<p>', '<p class="verse">') if kind == 'verse' else html)
                structure.repair_html(path, Log(), heads=reflow)
                with open(path, encoding='utf-8') as f:
                    return re.findall(r'<h2[^>]*>([^<]*)</h2>', f.read())
        self.assertEqual(heads(4), ['THE BANK'])
        self.assertIn('Anna goes out', heads(0))
        # Real titles are as many as the centered lines inside the pages.
        self.assertIn('Anna goes out', heads(3))
        self.assertIn('Anna goes out', heads(4, 'verse'))
        self.assertIn('Anna goes out', heads(4, reflow=True))

    def test_names_of_a_list_stay_on_their_lines(self):
        def book(names, height=LINE):
            rows = [line(900, 1200 + 80 * i, text, height, len(text) * 18) for i, text in enumerate(names)]
            return [b[:3:2] for b in blocks(classify([body_page(1), page(2, rows), page(3, capital(prose(300, 20), 'Then'))])) if len(b[2]) < 60]
        names = ['ANNA MILLER', 'Driver', 'JOHN', 'BERT THE SMITH', 'CARL']
        for height in (LINE, 30):
            self.assertEqual(book(names, height), [('text', name) for name in names], height)
        self.assertNotIn(('text', 'The mill'), book(['The mill', 'The river', 'The bank'], 30))

    def test_wide_names_of_a_list_on_a_square_page_stay_on_their_lines(self):
        names = ['ANNA MILLER, the wife of the miller', 'JOHN, his son and the driver', 'BERT, the smith from the old mill', 'CARL, the boy from the bank']
        rows = prose(300, 12, right=LEFT + 1100) + [line(LEFT, 300 + (12 + i) * PITCH, text, width=1100) for i, text in enumerate(names)]
        found = [text for _, _, text in blocks(classify([page(1, prose(300, 20), WIDTH), page(2, rows, WIDTH), page(3, capital(prose(300, 20), 'Then'), WIDTH)]))]
        self.assertEqual([t for t in found if t in names], names)

    def test_names_below_prose_are_notes_that_lost_their_marks(self):
        notes = [line(LEFT, 2700 + 45 * k, text, 28, 20 * len(text)) for k, text in enumerate(('MILLER, The old mill, p. 4.', 'SMITH, The river, p. 12.', 'BERG, The bank, p. 7.'))]
        found = blocks(classify([body_page(1), page(2, [*prose(300, 20, last_full=True), *notes]), body_page(3), body_page(4)]))
        self.assertTrue(all(b[0] == 'footnote' for b in found if 'MILLER' in b[2] or 'BERG' in b[2]))

    def test_repeated_notes_are_no_contents(self):
        def kinds(texts, others):
            rows = [line(400, 300 + 70 * k, f'{k * 7 + 1} {text}', 34, 30 * len(text)) for k, text in enumerate(texts)]
            pages = [page(k + 2, [*prose(300, 8), line(400, 1000, text, 40, 300), *prose(1200, 8)]) for k, text in enumerate(others)]
            return {b[0] for b in blocks(classify([page(1, rows), *pages, *(body_page(n) for n in range(len(pages) + 2, 40))]))}
        texts = ['Miller, river', 'Ibid.', 'Ibid.', 'Ibid.', 'Smith, bank', 'Berg, hills', 'Long, wind']
        self.assertNotIn('document_index', kinds(texts, ['Ibid.'] * 24))

    def test_sign_of_two_lines_inside_a_sentence_starts_no_chapter(self):
        def levels(first):
            pages = [page(2 * k + 1, [*prose(300, 8), line(1100, 960, a, width=300), line(1000, 1030, 'BY THE TOWN', width=500), *capital(prose(1230, 12), first)])
                     for k, a in enumerate(('NO ENTRY', 'KEEP OUT', 'STOP HERE', 'GO BACK'))]
            return {b[1] for b in blocks(classify([p for own in pages for p in (own, body_page(own.number + 1))])) if b[0] == 'section_header'}
        self.assertEqual((levels('then'), levels('Then')), ({2}, {1}))

    def test_page_in_one_small_type_has_no_notes(self):
        def lines(step, height, text):
            return [types.SimpleNamespace(top=k * step, height=height, text=text) for k in range(5)]
        body = lines(20, 10, 'the old mill')
        self.assertTrue(model_html._small_page(body, lines(20, 10, 'the river')))
        for small in (lines(20, 8, 'the river'), lines(15, 10, 'the river'), lines(20, 10, '1 The river'), lines(20, 10, 'the river')[:1]):
            self.assertFalse(model_html._small_page(body, small))
        self.assertFalse(model_html._small_page(body[:2], lines(20, 10, 'the river')))

    def test_lines_below_a_gap_in_the_type_of_the_page_are_text(self):
        for height, step, kind in ((32, 48, 'text'), (32, 40, 'footnote')):
            lines = prose(300, 10, height=35, pitch=52) + prose(960, 6, height=height, pitch=step)
            book = classify([body_page(1), body_page(2), body_page(3), page(4, lines), body_page(5), body_page(6), body_page(7)])
            self.assertEqual({b.kind for b in book.blocks if b.lines and b.lines[-1][0] == 4 and b.lines[-1][1] >= 10}, {kind}, height)


if __name__ == '__main__':
    unittest.main()
