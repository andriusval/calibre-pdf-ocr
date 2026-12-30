# The unit tests of the lines of another language in an OCR text layer, on small models and with an engine that gives fixed lines.

import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.repair import spelling, word_repair
from calibre_plugins.pdf_ocr.searchable import foreign_lines, mark_vote

OWN = ['Kai jis atėjo į namus, buvo jau vėlu ir labai tamsu', 'bet ji dar nemiegojo ir laukė prie lango su žvake',
       'tai buvo sena moteris, kuri savo gyvenime matė daug', 'ir apie viską galėjo kalbėti taip, kad kiti klausė',
       'jie sėdėjo prie stalo ir ilgai tylėjo, nes nieko nebuvo', 'kas galėtų pasakyti, kur dabar yra tas jaunas žmogus']
LAYER = ['Das Haus war alt und die Tūr war nicht zu', 'als er mit dem Kind in den Garten ging und', 'sie auf ihn wartete, denn es war schon spät',
         'Er sagte nicht, wie es ihm auf dem Weg ging', 'und auch sie war mūde und wollte nicht mit', 'ihm ūber das Geld und die Arbeit sprechen',
         'Es ist nicht das erste Mal, daB er so spät', 'zu dem Haus dės Vaters kommt, sagte sie']
READ = [text.replace('ū', 'ü').replace('daB', 'daß').replace('dės', 'des') for text in LAYER]
RUSSIAN = ['Он сказал, что это было не так и что он', 'не знает, как они жили в этом доме, но', 'она уже давно не была там и за всё время',
           'только один раз он видел, как из сада', 'вышел человек и пошёл по дороге к реке', 'так было и в тот год, когда он приехал',
           'и это всё, что он мог сказать о них там', 'но у него был ещё один вопрос к ней']
WRONG = [''.join(dict(zip('оаенирстлвкмдпуяыьгзбчйхжшюцщэфъё', 'oaeHHpcTJBKM4nyRblr36yHxxwuWe0be')).get(c, 'O' if c.isupper() else c) for c in text) for text in RUSSIAN]
OWN_WORDS = {w.lower() for text in OWN for w in foreign_lines.WORD.findall(text)} | {'dės'}


def known(word):
    return word.lower() in OWN_WORDS


def line(row, text, conf=-1.0, scale=1, style='', script=''):
    words, x = [], 100
    for token in text.split():
        words.append(book_model.Word(token, (x * scale, (100 + 60 * row) * scale, 20 * len(token) * scale, 40 * scale), style, conf, script))
        x += 20 * len(token) + 20
    return book_model.Line((100 * scale, (100 + 60 * row) * scale, (x - 120) * scale, 40 * scale), text, words)


def page(texts, number=2, conf=-1.0, scale=1, **kw):
    return book_model.Page(number, 1200 * scale, 1600 * scale, 300, lines=[line(i, t, conf, scale) for i, t in enumerate(texts)], **kw)


class Reader:
    title = 'Reader'

    def __init__(self, reads, script=''):
        self.found, self.page_script, self.asked = reads, script, []

    def ready(self):
        return True

    def reads(self, lang):
        return True

    def script(self, plugin_path, pdf_path, number, log):
        return self.page_script

    def book_model(self, plugin, pdf_path, options, log, lang, picture_dir, fill, numbers=None):
        self.asked.append((lang, numbers))
        if isinstance(self.found[lang], Exception):
            raise self.found[lang]
        return book_model.Book(lang, pages=[self.found[lang]])


def read(model, engine, new=None, lang='lt'):
    def fixer(code, words, log, download=True):
        return mock.Mock(recognized=known) if code == 'lt' else new and mock.Mock(recognized=new)
    with mock.patch.object(spelling, 'spell_fixer', fixer):
        return foreign_lines.read(model, mock.Mock(), 'book.pdf', None, mock.Mock(), lang, lambda: engine)


def texts(model, k=0):
    return [ln.text for ln in model.pages[k].lines]


class SpansTest(unittest.TestCase):
    def test_only_the_lines_of_the_other_language_count(self):
        self.assertEqual(foreign_lines.spans(OWN + LAYER + OWN, 'lt', known), [None] * 6 + ['de'] * 8 + [None] * 6)

    def test_a_text_that_the_dictionary_knows_is_no_other_language(self):
        self.assertEqual(set(foreign_lines.spans(LAYER, 'lt', lambda word: True)), {None})

    def test_a_short_quote_is_no_long_text(self):
        self.assertEqual(set(foreign_lines.spans(OWN + LAYER[:2] + OWN, 'lt', known)), {None})

    def test_a_number_at_the_edge_belongs_to_the_book(self):
        self.assertEqual(foreign_lines.spans(OWN + ['12'] + LAYER + ['13'] + OWN, 'lt', known), [None] * 7 + ['de'] * 8 + [None] * 7)


class ReadTest(unittest.TestCase):
    def test_a_german_text_gets_its_letters(self):
        model = book_model.Book('lt', pages=[page(OWN, 1), page(OWN + LAYER)])
        engine = Reader({'de': page(OWN + READ, conf=92.0, scale=2)})
        self.assertEqual(read(model, engine), 8)
        self.assertEqual(engine.asked, [('de', [2])])
        self.assertEqual(texts(model, 1), OWN + READ)
        self.assertIn('des', model.foreign)
        self.assertEqual({w.conf for ln in model.pages[1].lines[6:] for w in ln.words if w.text in ('Tür', 'des')}, {100.0})

    def test_the_lines_keep_their_boxes_and_styles(self):
        model = book_model.Book('lt', pages=[page(OWN + OWN + LAYER)])
        for word in model.pages[0].lines[12].words:
            word.style = 'i'
        boxes = [ln.box for ln in model.pages[0].lines]
        read(model, Reader({'de': page(OWN + OWN + READ, conf=92.0)}))
        self.assertEqual([ln.box for ln in model.pages[0].lines], boxes)
        self.assertEqual({w.style for w in model.pages[0].lines[12].words}, {'i'})
        self.assertEqual({w.style for w in model.pages[0].lines[13].words}, {''})

    def test_an_unsure_read_changes_nothing(self):
        model = book_model.Book('lt', pages=[page(OWN + OWN + LAYER)])
        self.assertEqual(read(model, Reader({'de': page(OWN + OWN + READ, conf=50.0)})), 0)
        self.assertEqual(texts(model), OWN + OWN + LAYER)

    def test_a_read_with_words_of_a_third_language_changes_nothing(self):
        model = book_model.Book('lt', pages=[page(OWN + OWN + LAYER)])
        self.assertEqual(read(model, Reader({'de': page(OWN + OWN + READ, conf=92.0)}), new=lambda word: False), 0)

    def test_a_line_that_the_read_lost_stays(self):
        model = book_model.Book('lt', pages=[page(OWN + OWN + LAYER)])
        new = page(OWN + OWN + READ, conf=92.0)
        del new.lines[13]
        self.assertEqual(read(model, Reader({'de': new})), 7)
        self.assertEqual(texts(model)[13], LAYER[1])

    def test_a_failed_read_keeps_the_lines(self):
        model = book_model.Book('lt', pages=[page(OWN + OWN + LAYER)])
        self.assertEqual(read(model, Reader({'de': OSError('no network')})), 0)
        self.assertEqual(texts(model), OWN + OWN + LAYER)

    def test_a_book_with_a_wrong_language_stays(self):
        model = book_model.Book('lt', pages=[page(LAYER + LAYER)])
        engine = Reader({'de': page(READ + READ, conf=92.0)})
        self.assertEqual(read(model, engine), 0)
        self.assertEqual(engine.asked, [])

    def test_a_russian_text_in_latin_letters_gets_its_script(self):
        model = book_model.Book('lt', pages=[page(OWN * 2, 1), page(WRONG)])
        self.assertEqual(read(model, Reader({'ru': page(RUSSIAN, conf=92.0)}, 'Cyrillic')), 8)
        self.assertEqual(texts(model, 1), RUSSIAN)

    def test_a_russian_text_beside_a_russian_page_gets_its_script(self):
        model = book_model.Book('lt', pages=[page(OWN, 1), page(WRONG, 2), page(OWN + WRONG, 3), page(OWN, 4), page(OWN + WRONG, 5)])
        engine = Reader({'ru': page(RUSSIAN, 2, conf=92.0)})
        with mock.patch.object(engine, 'script', lambda plugin_path, pdf_path, number, log: 'Cyrillic' if number == 2 else 'Latin'):
            read(model, engine)
        self.assertEqual(engine.asked, [('ru', [2, 3])])

    def test_a_latin_page_without_a_language_stays(self):
        model = book_model.Book('lt', pages=[page(OWN, 1), page(WRONG)])
        engine = Reader({'ru': page(RUSSIAN, conf=92.0)}, 'Latin')
        self.assertEqual(read(model, engine), 0)
        self.assertEqual(engine.asked, [])

    def test_a_text_layer_with_the_right_script_needs_no_read(self):
        model = book_model.Book('lt', pages=[page(OWN * 2, 1), page(RUSSIAN)])
        engine = Reader({'ru': page(RUSSIAN, conf=92.0)}, 'Cyrillic')
        self.assertEqual(read(model, engine), 0)
        self.assertEqual(engine.asked, [])

    def test_a_failed_page_does_not_stop_the_script_search(self):
        def script(plugin_path, pdf_path, number, log):
            if number == 3:
                raise OSError('bad page')
            return 'Cyrillic'
        found = foreign_lines._scripts({n: [n] for n in (2, 3, 4)}, mock.Mock(script=script), '', '', mock.Mock())
        self.assertEqual(found, {('Cyrillic', 'ru'): {2: [2], 4: [4]}})

    def test_a_failed_script_search_keeps_the_other_languages(self):
        model = book_model.Book('lt', pages=[page(OWN * 4, 1), page(OWN + LAYER), page(OWN, 3), page(WRONG, 4)])
        engine = Reader({'de': page(OWN + READ, conf=92.0)})
        with mock.patch.object(engine, 'script', side_effect=OSError('no network')):
            self.assertEqual(read(model, engine), 8)

    def test_a_book_in_another_script_needs_the_right_language(self):
        model = book_model.Book('lt', pages=[page(WRONG, n) for n in range(1, 6)])
        engine = Reader({'ru': page(RUSSIAN, 1, conf=92.0)}, 'Cyrillic')
        self.assertEqual(read(model, engine), 0)
        self.assertEqual(engine.asked, [])

    def test_the_mark_search_does_not_change_the_new_words(self):
        model = book_model.Book('lt', pages=[page(OWN * 2, 1), page(LAYER)])
        read(model, Reader({'de': page(READ, conf=92.0)}))
        mark_vote.apply(model.pages, {'des': 'dės'})
        self.assertEqual(texts(model, 1), READ)


class BetterLineTest(unittest.TestCase):
    def better(self, old, new, has=None, to='Latin', **kw):
        words = foreign_lines.better_line(line(0, old, **kw), line(0, new, 92.0), to, known, has and (lambda word: word.lower() in has.split()))
        return words and ' '.join(w.text for w in words)

    def test_a_number_of_the_layer_stays(self):
        self.assertEqual(self.better('Er kam im Jahr 1918 ūber die Grenze', 'Er kam im Jahr 1913 über die Grenze'), 'Er kam im Jahr 1918 über die Grenze')

    def test_a_lost_number_keeps_the_line(self):
        self.assertIsNone(self.better('Er kam im Jahr 1918 ūber die Grenze', 'Er kam im Jahre über die Grenze'))

    def test_a_name_of_the_book_language_keeps_its_marks(self):
        with mock.patch.dict(globals(), OWN_WORDS=OWN_WORDS | {'šalkauskis'}):
            self.assertEqual(self.better('schrieb Šalkauskis ūber die Kultur', 'schrieb Salkauskis über die Kultur'), 'schrieb Šalkauskis über die Kultur')

    def test_the_quotation_marks_of_the_layer_stay(self):
        self.assertEqual(self.better('Interview with Mann, „Der Tūr und", in: Film', 'Interview with Mann, ,Der Tür und“, in: Film _—'),
                         'Interview with Mann, „Der Tür und", in: Film')

    def test_a_name_that_the_new_dictionary_does_not_have_keeps_its_marks(self):
        has = 'the films of made in'
        self.assertEqual(self.better('the films of Forgács made in Pėris', 'the films of Forgacs made in Paris', has + ' paris'), 'the films of Forgács made in Paris')

    def test_a_word_of_the_book_language_in_a_foreign_line_stays(self):
        has = 'that is what he said about the man'
        self.assertEqual(self.better('that is namus what Dilytė said ąbout the man', 'that is $amus what Dilyté said about the man', has),
                         'that is namus what Dilytė said about the man')

    def test_a_merged_word_gets_its_space(self):
        self.assertEqual(self.better('the history ofthe film and gyvenimo matė', 'the history of the film and gyven£mo ma té', 'the history of film and'),
                         'the history of the film and gyvenimo matė')

    def test_a_letter_read_as_a_bracket_stays(self):
        self.assertEqual(self.better('der Text von D.L.J. Rhesa ist ūber', 'der Text von D.L.]. Rhesa ist über'), 'der Text von D.L.J. Rhesa ist über')

    def test_the_later_read_can_change_a_word_that_stays(self):
        words = foreign_lines.better_line(line(0, 'the Enųuiry of the man'), line(0, 'the Enquiry of the man', 92.0), 'Latin', known, lambda word: word in 'the of man'.split())
        self.assertEqual([(w.text, w.conf) for w in words], [('the', 92.0), ('Enųuiry', -1.0), ('of', 92.0), ('the', 92.0), ('man', 92.0)])
        words = foreign_lines.better_line(line(0, 'dės Mannes Forgacs'), line(0, 'des Mannes Forgács', 92.0), 'Latin', known, lambda word: word in ('des', 'Mannes'))
        self.assertEqual([(w.text, w.conf) for w in words], [('des', 92.0), ('Mannes', 92.0), ('Forgács', -1.0)])

    def test_an_ordinal_stays(self):
        self.assertEqual(self.better('in the 18th century he ūsed it', 'in the 18" century he used it', 'the century used'), 'in the 18th century he used it')

    def test_a_latin_line_in_russian_letters_stays_as_it_is(self):
        self.assertIsNone(self.better('Weis, Elisabeth 62, 314', 'Меез, Мизатт 62, 314', 'он сказал', 'Cyrillic'))
        self.assertIsNone(self.better('Namus, Odeta 159, 324', 'Матиз, сказал 159, 324', 'он сказал', 'Cyrillic'))
        self.assertIsNone(self.better('vol. 58, 2008, p. 85', 'у. 58, 2008, р. 85', 'он сказал', 'Cyrillic'))

    def test_a_hyphen_at_the_line_end_stays(self):
        self.assertEqual(self.better('das Haus und die Universi-', 'das Haus und die Universi'), 'das Haus und die Universi-')

    def test_a_line_with_a_note_mark_stays(self):
        self.assertIsNone(self.better('das Haus und die Tūr', 'das Haus und die Tür', script='^'))

    def test_another_line_at_the_same_place_changes_nothing(self):
        self.assertIsNone(self.better('das Haus und die Tūr', 'wer kommt heute mit uns'))

    def test_a_word_that_the_new_read_lost_stays(self):
        self.assertEqual(self.better('das alte Haus und die Tūr war', 'das Haus und die Tür war'), 'das alte Haus und die Tür war')
        has = 'die tür war sehr gute und sie kam'
        self.assertEqual(self.better('die Tūr war sehr gūte und sie kam', 'die Tür war gute und sie kam', has), 'die Tür war sehr gūte und sie kam')

    def test_words_with_another_cut_give_no_mixed_text(self):
        with mock.patch.dict(globals(), OWN_WORDS=OWN_WORDS | {'man'}):
            self.assertIn('kann', self.better('und man kanndas nicht zu ihm ging', 'und mankann das nicht zu ihm ging', 'und das nicht zu ihm ging'))

    def test_a_dash_at_a_new_space_stays(self):
        self.assertEqual(self.better('das alte –und neue Land', 'das alte – und neue Land', 'das alte und neue land'), 'das alte – und neue Land')

    def test_the_numbers_do_not_make_a_wrong_script_sure(self):
        new = line(0, 'НИисвсоск, АШгеа 42, 85, 92, 116', 96.0)
        for word in new.words[:2]:
            word.conf = 20.0
        self.assertIsNone(foreign_lines.better_line(line(0, 'Hitchcock, Alfred 42, 85, 92, 116'), new, 'Cyrillic', known))

    def test_a_year_and_a_right_script_stay(self):
        has = 'году родился и умер'
        self.assertIsNone(self.better('B 1918 roAy poAHACR H yMep', 'В 1913 году родился и умер', has, 'Cyrillic'))
        self.assertIsNone(self.better('В году родился и умер', 'В году родился и умср', has, 'Cyrillic'))

    def test_an_empty_word_gives_no_error(self):
        old = line(0, 'das Haus und die Tūr')
        old.words[-1].text = ''
        self.assertIsNone(foreign_lines.better_line(old, line(0, 'das Haus und die Tür', 92.0), 'Latin', known))


class LayerRepairTest(unittest.TestCase):
    def test_the_word_repair_keeps_the_words_of_the_other_language(self):
        words = 'eins zwei des drei'.split() * 30
        with mock.patch.object(word_repair, 'text_layer', lambda path: ' '.join(words).replace('des', 'dės')):
            fixer = mock.Mock(recognized=known)
            html = '<body><p>' + ' '.join(words) + '</p></body>'
            self.assertIn('dės', word_repair._repair_words(html, 'book.pdf', fixer, (), True)[0])
            self.assertNotIn('dės', word_repair._repair_words(html, 'book.pdf', fixer, (), True, {'des'})[0])


if __name__ == '__main__':
    unittest.main()
