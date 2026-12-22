# The unit tests of the language search for a book without a language, with an engine that gives fixed texts.

import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for name, path in (('calibre_plugins', []), ('calibre_plugins.pdf_ocr', [ROOT])):
    if name not in sys.modules:
        module = types.ModuleType(name)
        module.__path__ = path
        sys.modules[name] = module

from calibre_plugins.pdf_ocr import conversion_cache, language  # noqa: E402
from calibre_plugins.pdf_ocr.engines import Engine  # noqa: E402
from calibre_plugins.pdf_ocr.page import common  # noqa: E402

LT = 'ir jis buvo labai geras bet ji ne taip kaip mes jau dabar ' * 4
RU = 'и он не был так что она как его но я с это по все ' * 4
MARKS = 'xq zzv wkr pqt mnb vcx lkj hgf dsq trw ' * 8


class Fixed(Engine):
    default_model = 'a model'

    def __init__(self, first, second='', conf=None, script=None):
        self.texts, self.conf, self.found, self.langs = {'en': first, 'ru': second}, conf, script, []

    def sample(self, plugin_path, pdf_path, lang, numbers, log):
        self.langs.append(lang)
        return [(self.texts[lang], self.conf) for _ in numbers]

    def script(self, plugin_path, pdf_path, number, log):
        return self.found


class FindTest(unittest.TestCase):
    def find(self, engine):
        with mock.patch.object(conversion_cache, 'place_pdf'), mock.patch.object(common, 'page_count', lambda tmp: 100):
            return language.find(engine, '', 'book.pdf', mock.Mock())

    def test_the_frequent_words_give_a_latin_language(self):
        for conf in (None, 95.0):
            engine = Fixed(LT, conf=conf)
            self.assertEqual(self.find(engine), 'lt')
            self.assertEqual(engine.langs, ['en'])

    def test_an_engine_without_scripts_tries_cyrillic(self):
        self.assertEqual(self.find(Fixed(MARKS, RU)), 'ru')
        self.assertIsNone(self.find(Fixed(MARKS, MARKS)))

    def test_the_script_selects_the_language(self):
        self.assertEqual(self.find(Fixed(MARKS, conf=55.0, script='Greek')), 'el')
        self.assertEqual(self.find(Fixed(MARKS, MARKS, conf=55.0, script='Cyrillic')), 'ru')

    def test_an_unknown_script_gives_no_language(self):
        engine = Fixed(MARKS, RU, conf=55.0, script='')
        self.assertIsNone(self.find(engine))
        self.assertEqual(engine.langs, ['en'])

    def test_the_letters_show_japanese_and_chinese(self):
        self.assertEqual(self.find(Fixed('字のあ' * 30)), 'ja')
        self.assertEqual(self.find(Fixed('字中' * 40)), 'zh')



class LayerTextTest(unittest.TestCase):
    def test_a_text_layer_in_another_script(self):
        russian = 'он сказал что это была не его книга но она так и лежала у него на столе и я не знал как ' * 5
        self.assertEqual(language.of_text(russian)[0], 'ru')
        self.assertEqual(language.of_text('αυτό δεν ήταν το βιβλίο του ' * 20)[0], 'el')
        self.assertEqual(language.of_text('彼はそれが自分の本ではないと言った' * 9)[0], 'ja')
        self.assertIsNone(language.of_text('слово ' * 90)[0])
        self.assertEqual(language.script_of('слово'), 'Cyrillic')
        self.assertIsNone(language.script_of('12 - 3'))


if __name__ == '__main__':
    unittest.main()
