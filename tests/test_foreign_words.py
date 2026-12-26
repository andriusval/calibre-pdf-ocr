# Unit tests of the second read of the words of other languages and scripts, with readers that give fixed words.

import sys
import types
import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr import conversion_cache, report
from calibre_plugins.pdf_ocr.engines import paddle, tesseract
from calibre_plugins.pdf_ocr.engines.paddle import foreign_words, ocr
from calibre_plugins.pdf_ocr.engines.tesseract import foreign_marks
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.page import common
from calibre_plugins.pdf_ocr.repair import spelling


def line(*words, y=0):
    # Each word is (text, confidence) in a box of 100 pixels with a gap of 20.
    made = [book_model.Word(text, (120 * k, y, 100, 30), '', conf) for k, (text, conf) in enumerate(words)]
    return book_model.Line((0, y, 120 * len(made), 30), ' '.join(text for text, _ in words), made)


def read(*words):
    return [(text, 120 * k, 120 * k + 100, conf) for k, (text, conf) in enumerate(words)]


def book(*lines, **page):
    return book_model.Book('lt', pages=[book_model.Page(1, 1000, 1500, 300, lines=list(lines), **page)])


class Better(unittest.TestCase):
    def test_a_sure_read_changes_letters_and_marks(self):
        for old, new in (('Inguiry', 'Inquiry'), ('Gėttingen', 'Göttingen'), ('Wactaw', 'Wacław'), ('Weiseth', 'Weisæth'), ('Gongalves', 'Gonçalves')):
            self.assertTrue(foreign_words.better(old, new, 0.95), new)
        self.assertFalse(foreign_words.better('Inguiry', 'Inquiry', 0.8))

    def test_a_read_that_only_loses_marks_or_letters_is_worse(self):
        for old, new in (('Kakadų', 'Kakadu'), ('Uficių', 'Uicių'), ('Monė', 'Mon'), ('Kauamė', 'Kauam')):
            self.assertFalse(foreign_words.better(old, new, 0.99), new)

    def test_a_known_confusion_of_the_model_keeps_the_word(self):
        self.assertFalse(foreign_words.better('Jonumą', 'lonumą', 0.99))
        self.assertFalse(foreign_words.better('Maskarenų', 'Maskareny', 0.99))

    def test_one_good_change_does_not_hide_a_lost_mark(self):
        for old, new in (('Gėttingenų', 'Göttingenu'), ('Wacław', 'Waclaw'), ('Đorđević', 'Dordević'), ('Straßer', 'Straber'), ('Kadıköy', 'Kadiköy')):
            self.assertFalse(foreign_words.better(old, new, 0.99), new)
        self.assertTrue(foreign_words.better('Sąuare', 'Square', 0.99))

    def test_a_change_of_the_length_does_not_hide_a_loss(self):
        for old, new in (('Miillerių', 'Mülleriu'), ('Miillerių', 'Mülleriy'), ('Kakadų', 'Kakadus'), ('Šimkus', 'Sirnkus'), ('Inguiry', 'Inquir'), ('Gėring', 'Görin'),
                         ('Hėfler', 'Höler'), ('Gėttingfieldo', 'Göttingeldo'), ('Weisæth', 'Weiseth'), ('þing', 'ping'), ('Straße', 'Strase'), ('Izmirų', 'İzmiry')):
            self.assertFalse(foreign_words.better(old, new, 0.99), new)
        self.assertTrue(foreign_words.better('Miillerių', 'Müllerių', 0.99))

    def test_another_word_or_script_is_no_better_read(self):
        for new in ('Vilnius', 'Inquiry,', 'INGUIRY', 'Ιnguiry'):
            self.assertFalse(foreign_words.better('Inguiry', new, 0.99), new)


class WithoutMarks(unittest.TestCase):
    def test_a_mark_that_reads_as_a_letter_is_no_letter_of_the_word(self):
        for old, new, core in (('Kairai!', 'Kairail', 'Kairai'), ('Baal!', 'Baall', 'Baal'), ('Inguiry?', 'Inquiry7', 'Inquiry'), ('Kairas,', 'Kairasj', 'Kairas'), ('„Kairas“', 'jKairasu', 'Kairas'),
                               ('(Inguiry', 'lInquiry', 'Inquiry'), ('Kairai!“', 'Kairail“', 'Kairai')):
            self.assertEqual(foreign_words.without_marks(old, new, lambda word: False), core, old)

    def test_a_read_with_the_marks_or_with_the_same_last_letter_stays(self):
        for old, new, core in (('Inguiry!', 'Inquiry!', 'Inquiry'), ('Inguiry', 'Inquiry', 'Inquiry'), ('Wiliam,', 'William', 'William'), ('Miillerių,', 'Müllerių', 'Müllerių'), ('Oslo', 'Oslol', 'Oslol')):
            self.assertEqual(foreign_words.without_marks(old, new, lambda word: False), core, old)

    def test_a_changed_last_letter_beside_a_lost_mark_is_not_sure(self):
        self.assertIsNone(foreign_words.without_marks('Miiller!', 'Müllerl', lambda word: False))
        self.assertIsNone(foreign_words.without_marks('„Oslo', 'Cslo', lambda word: False))
        # The dictionary shows that the new letter is a letter of the word.
        self.assertEqual(foreign_words.without_marks('namai;', 'namas', lambda word: word == 'namas'), 'namas')

    def test_a_stroke_that_is_a_misread_letter_goes(self):
        self.assertEqual(foreign_words.without_marks('Osl|', 'Oslo', lambda word: False), 'Oslo')


class Shown(unittest.TestCase):
    def test_the_ink_decides_between_two_marks_of_a_letter(self):
        place = foreign_marks.places('Tverės')[0][4]
        self.assertFalse(foreign_words.shown('Tverės', 'Tverés', [('dot', place)]))
        self.assertTrue(foreign_words.shown('Tverės', 'Tverés', [('acute', place)]))
        self.assertTrue(foreign_words.shown('Tverės', 'Tverēs', [('wide', place)]))
        self.assertFalse(foreign_words.shown('Tverės', 'Tverēs', [('dot', place)]))

    def test_a_plain_letter_and_a_consonant_need_no_ink(self):
        self.assertTrue(foreign_words.shown('Jozef', 'Józef', []))
        self.assertTrue(foreign_words.shown('miešcie', 'mieście', [('dot', 0.5)]))

    def test_a_capital_with_a_dot_is_one_letter(self):
        self.assertTrue(foreign_words.shown('İnönü', 'İnönú', [('acute', 0.9)]))

    def test_a_letter_of_another_kind_needs_no_ink(self):
        self.assertTrue(foreign_words.shown('Francois', 'François', []))
        self.assertTrue(foreign_words.shown('Gėring', 'Göring', []))


class Scripts(unittest.TestCase):
    def test_letters_of_the_same_shape_get_the_script_of_the_word(self):
        self.assertEqual(foreign_words.same_script('Bиленcкий', 'cyrillic'), 'Виленский')
        self.assertEqual(foreign_words.same_script('γvώμη', 'greek'), 'γνώμη')

    def test_a_word_of_another_script_stays_out(self):
        self.assertIsNone(foreign_words.same_script('Vilnius', 'cyrillic'))
        self.assertIsNone(foreign_words.same_script('Мосqва', 'cyrillic'))
        self.assertEqual(foreign_words.same_script('1578', 'cyrillic'), '1578')

    def words(self, ln, latin, other, numbers=(0, 1)):
        return [(old, text) for old, text, _ in foreign_words.script_words(ln, numbers, latin, other, 'cyrillic', lambda word: word in ('ir', 'miestas'))]

    def test_a_latin_read_that_differs_does_not_keep_the_word(self):
        self.assertEqual(self.words(line(('Mocx8a', 40)), read(('Mocka', 0.94)), read(('Москва', 0.9)), (0,)), [([0], 'Москва')])

    def test_a_surer_latin_read_keeps_the_word(self):
        ln = line(('TpyMna', 40), ('TRUMPA', 40))
        other = read(('Трумпа', 0.5), ('ТРУМРА', 0.5))
        self.assertEqual(self.words(ln, read(('Tpy', 0.3), ('TRUMPA', 0.99)), other), [([0], 'Трумпа')])

    def test_a_short_word_goes_only_with_a_longer_one(self):
        ln = line(('u', 30), ('MockBa', 30), ('u', 30), ('namas', 90), ('u', 30))
        other = read(('и', 0.9), ('Москва', 0.9), ('и', 0.9), ('namas', 0.9), ('и', 0.9))
        self.assertEqual(self.words(ln, (), other), [([0], 'и'), ([1], 'Москва'), ([2], 'и')])


    def test_known_or_sure_words_in_a_group_keep_it(self):
        ln = line(('MockBa', 30), ('ir', 96), ('miestas', 96))
        self.assertEqual(self.words(ln, (), [('Москва', 0, 340, 0.9)], (0,)), [])
        self.assertEqual(self.words(line(('MockBa', 30), ('miestas', 60)), (), [('Москва', 0, 220, 0.9)], (0,)), [])

    def test_a_much_shorter_read_keeps_the_word(self):
        self.assertEqual(self.words(line(('MockBa-neTep6ypr1961', 30)), (), read(('Мос', 0.9)), (0,)), [])

    def test_a_word_that_both_latin_reads_have_stays(self):
        ln = line(('a', -1), ('MockBa', -1), ('TOMAS', 60))
        latin = read(('a', 0.99), ('Mocka', 0.6), ('TOMAS', 0.7))
        self.assertEqual(self.words(ln, latin, read(('а', 0.95), ('Москва', 0.9), ('ТОМАС', 0.7)), (1, 2)), [([1], 'Москва')])

    def test_a_group_with_fewer_words_loses_no_word_number_or_mark(self):
        for texts, new in ((('ir', 'MockBa'), 'Москва'), (('12', 'MockBa'), 'Москва'), (('MockBa1961',), 'Москва'), (('MockBa,', 'TBepb'), 'МоскваТверь'), (('MockBa', 'TBepb'), 'Москва')):
            ln = line(*[(text, -1) for text in texts])
            self.assertEqual(self.words(ln, (), [(new, 0, 220, 0.9)]), [], texts)
        ln = line(('—', -1), ('MockBa', -1), ('ir', -1))
        self.assertEqual(self.words(ln, (), [('—', 0, 90, 0.9), ('Москва', 120, 220, 0.9)], (1,)), [([1], 'Москва')])
        self.assertEqual(self.words(ln, (), [('—', 0, 130, 0.9), ('Москва', 135, 340, 0.9)], (1,)), [])
        self.assertEqual(self.words(line(('Moc', -1), ('xBa', -1)), (), [('Москва', 0, 220, 0.9)]), [([0, 1], 'Москва')])

    def test_a_mark_that_stands_alone_stays(self):
        ln = line(('—', 30), ('MockBa', 30))
        self.assertEqual(self.words(ln, (), [('—Москва', 0, 220, 0.9)], (1,)), [([1], 'Москва')])

    def test_letters_that_both_scripts_have_are_no_proof(self):
        self.assertEqual(self.words(line(('KOBAK', 60)), (), read(('КОВАК', 0.9)), (0,)), [])
        ln = line(('KOBAC', 60), ('MockBa', 30))
        other = read(('КОВАК', 0.9), ('Москва', 0.9))
        self.assertEqual(self.words(ln, read(('KOBAK', 0.97), ('Mocka', 0.5)), other), [([1], 'Москва')])
        self.assertEqual(self.words(ln, read(('KOBAK', 0.5), ('Mocka', 0.5)), other), [([0], 'КОВАК'), ([1], 'Москва')])

    def test_a_part_of_the_first_letter_is_no_mark(self):
        ln = line((')Kykos', 30), ('[erep6ypr', 30), ('(MockBa)', 30))
        self.assertEqual(self.words(ln, (), read(('Жуков', 0.9), ('Петербург', 0.9), ('Москва', 0.9)), (0, 1, 2)), [([0], 'Жуков'), ([1], 'Петербург'), ([2], '(Москва)')])

    def test_the_marks_around_the_word_and_its_hyphen_stay(self):
        self.assertEqual(self.words(line(('„MockBa“,', 30), ('Moc-', 30)), (), read(('Москва', 0.9), ('Мос', 0.9))), [([0], '„Москва“,'), ([1], 'Мос-')])


class Groups(unittest.TestCase):
    def test_words_that_one_read_joined_are_one_group(self):
        self.assertEqual(foreign_words.groups([(0, 100), (120, 220), (240, 340)], [(0, 50), (55, 100), (120, 340)]), [([0], [0, 1]), ([1, 2], [2])])

    def test_a_word_that_only_one_read_has_is_in_no_group(self):
        self.assertEqual(foreign_words.groups([(0, 100), (240, 340)], [(0, 100), (120, 220)]), [([0], [0])])


class Candidates(unittest.TestCase):
    def found(self, *lines, known=(), **page):
        return [found for _, _, found in foreign_words.candidates(book(*lines, **page), lambda word: word in known)]

    def test_known_short_and_sure_words_are_not_read(self):
        self.assertEqual(self.found(line(('namas', 80), ('ir', 80), ('Inguiry', 80), ('Rio', 99)), known=('namas',)), [[2]])

    def test_the_two_parts_of_a_known_word_are_not_read(self):
        self.assertEqual(self.found(line(('nuosta-', 80)), line(('bus', 80), ('Inguiry', 80)), known=('nuostabus',)), [[1]])

    def test_the_two_parts_of_a_known_word_can_be_on_two_pages(self):
        pages = [book(line(('nuosta-', 80))).pages[0], book(line(('bus', 80))).pages[0]]
        self.assertEqual(foreign_words.candidates(book_model.Book('lt', pages=pages), lambda word: word == 'nuostabus'), [])

    def test_a_frequent_name_is_read_at_a_few_places(self):
        rows = [line(('Inguiry', 90)) for _ in range(6)]
        self.assertEqual(len(self.found(*rows)), foreign_words.PLACES)
        self.assertEqual(len(self.found(*[line(('MockBa', 30)) for _ in range(6)])), 6)

        # A text layer has no confidence, so its words have no unsure places.
        self.assertEqual(len(self.found(*[line(('MockBa', -1)) for _ in range(6)])), foreign_words.PLACES)

    def test_words_in_another_order_and_a_large_first_letter_are_not_read(self):
        turned, large = line(('Inguiry', 80), ('Gongalves', 80)), line(('Inguiry', 80))
        turned.words.reverse()
        large.box = (50, 0, 100, 30)
        self.assertEqual(self.found(turned, large), [])

    def test_a_turned_page_gives_no_words(self):
        self.assertEqual(self.found(line(('Inguiry', 80)), state='turned'), [])


class ReadLine(unittest.TestCase):
    def read(self, ln, numbers, **models):
        asked = []

        def words(model, image, box):
            asked.append(model)
            return models.get(model, ())
        with mock.patch.object(foreign_marks, 'word_marks', return_value=[]):
            found = foreign_words._read_line(types.SimpleNamespace(line=words), types.SimpleNamespace(width=2000, height=3000), ln, numbers, lambda word: False)
        return found, asked

    def test_a_sure_latin_line_needs_no_other_model(self):
        (one, other), asked = self.read(line(('Inguiry', 60)), [0], latin=read(('Inquiry', 0.99)))
        self.assertEqual((one, other, asked), ({0: 'Inquiry'}, [], ['latin']))

    def test_a_mark_after_the_word_adds_no_letter(self):
        for text, new, form in (('Kairai!', 'Kairail', 'Kairai'), ('Inguiry!', 'Inquiryl', 'Inquiry'), ('Miiller!', 'Müllerl', 'Miiller')):
            (one, _), _ = self.read(line((text, -1)), [0], latin=read((new, 0.99)))
            self.assertEqual(one, {0: form}, text)

    def test_the_surest_script_wins_and_a_joined_word_loses_no_text(self):
        ln = line(('namas', 95), ('Moc', 30), ('xBa,', 30))
        cyrillic = [('namas', 0, 100, 0.9), ('Москва,', 120, 340, 0.9)]
        (_, other), asked = self.read(ln, [1, 2], latin=read(('namas', 0.9)), cyrillic=cyrillic, greek=[('Μοσκβα', 120, 340, 0.5)])
        self.assertEqual(asked, ['latin', 'cyrillic', 'greek'])
        foreign_words._put(ln, other)
        self.assertEqual(ln.text, 'namas Москва,')
        self.assertEqual(ln.words[1].box, (120, 0, 220, 30))


    def test_only_the_word_and_its_neighbours_go_to_the_model(self):
        ln, box = line(*[('namas', 90 + k) for k in range(8)]), (0, 0, 960, 37)
        self.assertEqual(foreign_words._parts(ln, [4], box), [(352, 707)])
        self.assertEqual(foreign_words._parts(ln, [0, 1, 7], box), [(0, 347), (712, 960)])
        self.assertEqual(foreign_words._parts(ln, [1, 3, 6], box), [(0, 960)])

    def test_a_line_with_estimated_places_is_cut_far_from_the_word(self):
        box = (0, 0, 960, 37)
        # A text layer gives no confidence, and the parts of a split word have the same one.
        for conf in ([90, 91, -1, 93, 94, 95, 96, 97], [90, 91, 92, 93, 94, 95, 97, 97]):
            ln = line(*[('namas', c) for c in conf])
            self.assertEqual(foreign_words._parts(ln, [4], box), [(387, 672)])
            self.assertEqual(foreign_words._parts(ln, [1, 6], box), [(27, 312), (627, 912)])
            self.assertEqual(foreign_words._parts(ln, [1, 4, 7], box), [(0, 960)])
            self.assertEqual(foreign_words._parts(ln, [7], (0, 0, 300, 37)), [(0, 300)])

    def test_a_word_inside_the_box_of_another_does_not_cut_it(self):
        ln = line(*[('namas', 90 + k) for k in range(5)])
        ln.words[1].box, ln.words[2].box = (100, 0, 200, 30), (120, 0, 50, 30)
        self.assertEqual(foreign_words._parts(ln, [1], (0, 0, 600, 37)), [(0, 307)])

    def test_only_a_line_with_a_word_of_another_script_is_read_as_a_whole(self):
        ln = line(*[('namas', 90 + k) for k in range(5)], ('MockBa', 30))
        _, asked = self.read(ln, [5])
        self.assertEqual(asked, ['latin', 'cyrillic', 'greek'])
        (_, other), asked = self.read(ln, [5], cyrillic=[('Москва', 600, 700, 0.9)])
        self.assertEqual(asked, ['latin', 'cyrillic', 'greek'] * 2)
        self.assertEqual([text for _, text, _ in other], ['Москва'])

    def test_a_part_with_an_unsure_better_word_gets_a_read_of_the_whole_line(self):
        for part, conf, asked, form in (('Inquiry', 0.7, 2, 'Inquiry'), ('Inquiry', 0.95, 1, 'Inquiry'), ('Inquiry', 0.3, 1, 'Inguiry'), ('Inguiry', 0.7, 1, 'Inguiry')):
            ln, boxes = line(*[('namas', -1) for _ in range(9)], ('Inguiry', -1)), []

            def words(model, image, box):
                boxes.append(box)
                # The whole line starts at the left edge of the page.
                return [('Inquiry', 1080, 1180, 0.99)] if box[0] == 0 else [(part, 1080, 1180, conf)]
            with mock.patch.object(foreign_marks, 'word_marks', return_value=[]), mock.patch.object(foreign_words, 'unsure', return_value=False):
                found, _ = foreign_words._read_line(types.SimpleNamespace(line=words), types.SimpleNamespace(width=2000, height=3000), ln, [9], lambda word: False)
            self.assertEqual((len(boxes), found), (asked, {9: form}), (part, conf))

    def test_a_line_outside_the_page_is_not_read(self):
        self.assertEqual(self.read(line(('Inguiry', 60), y=-90), [0]), (({}, []), []))


class ReadBook(unittest.TestCase):
    def read(self, *lines, **reads):
        def reader(plugin_path, model, log):
            if isinstance(reads.get(model), Exception):
                raise reads[model]

            def words(image, box):
                found = reads.get(model, {}).get(box[1] // 100, ())
                if isinstance(found, Exception):
                    raise found
                return found, 1
            return types.SimpleNamespace(line=words, close=lambda: None)
        image = mock.Mock(width=2000, height=3000)
        calibre = {name: mock.MagicMock() for name in ('calibre', 'calibre.ebooks', 'calibre.ebooks.metadata', 'calibre.ebooks.metadata.pdf')}
        with (mock.patch.dict(sys.modules, calibre), mock.patch.object(ocr, 'line_reader', reader), mock.patch.object(spelling, 'spell_fixer', return_value=mock.Mock(recognized=lambda word: word == 'namas')),
              mock.patch.object(common, 'render', return_value='a.pgm'), mock.patch.object(common, 'open_image', return_value=image), mock.patch.object(foreign_words.os, 'remove'),
              mock.patch.object(conversion_cache, 'place_pdf'), mock.patch.object(foreign_marks, 'word_marks', return_value=[]), mock.patch.object(report, 'note')):
            foreign_words.read(book(*lines), 'p.zip', 'a.pdf', 'lt', mock.Mock())
        return [ln.text for ln in lines]

    def test_a_failed_line_or_script_keeps_the_other_lines(self):
        lines = line(('Inguiry', 60), ('MockBa', 30), y=110), line(('Gongalves', 60), y=210)
        latin = {1: read(('Inquiry', 0.99)), 2: OSError('bad line')}
        self.assertEqual(self.read(*lines, latin=latin, cyrillic=OSError('no model')), ['Inquiry MockBa', 'Gongalves'])
        self.assertEqual(lines[0].words[0].conf, 90)

    def test_one_unsure_place_does_not_change_the_sure_places(self):
        lines = [line(('law', 60), y=110)] + [line(('law', 99), y=210 + 100 * n) for n in range(3)]
        self.assertEqual(self.read(*lines, latin={1: read(('ław', 0.95))}), ['law'] * 4)

    def test_without_the_latin_model_the_caller_gets_the_error(self):
        with self.assertRaises(OSError):
            self.read(line(('Inguiry', 60), y=110), latin=OSError('no model'))
        with self.assertRaises(OSError):
            self.read(line(('Inguiry', 60), y=110), latin={1: OSError('bad read')})

    def test_a_raised_mark_keeps_its_place_after_a_longer_word(self):
        ln = line(('Fuhrer*', 60))
        ln.words[0].script = '      ^'
        foreign_marks.change(book(ln), {'Fuhrer': 'Fuehrer'})
        self.assertEqual((ln.text, ln.words[0].script), ('Fuehrer*', '       ^'))


class Fallback(unittest.TestCase):
    def names(self, lang='lt', supported=True, error=None):
        plugin, log = types.SimpleNamespace(plugin_path='p.zip'), mock.Mock()
        with (mock.patch.object(paddle, 'supported', return_value=supported), mock.patch.object(foreign_words, 'read', side_effect=error) as new,
              mock.patch.object(tesseract, 'read_foreign_names') as old):
            tesseract.read_foreign_words('model', plugin, 'tesseract', 'a.pdf', lang, log)
        return new.call_count, old.call_count

    def test_the_marks_of_tesseract_are_only_the_second_choice(self):
        self.assertEqual(self.names(), (1, 0))
        self.assertEqual(self.names(error=OSError('no network')), (1, 1))
        self.assertEqual(self.names(supported=False), (0, 1))
        self.assertEqual(self.names(lang='vi'), (0, 1))
        self.assertEqual(self.names(lang='ru'), (0, 1))


if __name__ == '__main__':
    unittest.main()
