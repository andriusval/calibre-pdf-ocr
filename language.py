# Finds the language of a text from its most frequent short words, for a book without a language in its metadata.

import re
import tempfile
import unicodedata

# The words are without marks, because the English model, which reads the first sample, gives no marks.
LATIN = {
    'lt': 'ir kad su jis ji bet tai kaip nuo ne buvo yra jau del apie kur kas tik man labai savo dar taip nes jo o i is per po prie as tu jie kai net cia dabar ka',
    'lv': 'un ir ka ar no par uz bet vai kas tas to vel tikai bija vins vina es mes jau lai kur ari pie',
    'et': 'ja on ei et see oli ka kui mis aga siis nii mida ning oma veel seda kes voi ta',
    'pl': 'nie sie na ze to jest do ale jak tak co po jego za juz byl od tylko jej przez byla bylo gdy tez dla przy mnie jestem',
    'cs': 'se na je to ze do jak ale by tak jsem byl jeho si uz jako pro co ktery nebo jsou jsme jste mel bylo jen kdyz tam',
    'sk': 'sa na je to ze do ako ale by tak som bol jeho si uz pre co ktory alebo aj su sme ste mal bolo len ked tam',
    'sl': 'in je se na da ne za so pa bi ki tudi kot ali sem bil smo iz od po',
    'hr': 'je se na da ne za su od sam bio kao ali sto iz ili kako koji sve bi sa',
    'de': 'der die und das nicht ist ein zu den mit sich es auf dem auch ich sie er war wie',
    'fr': 'le la les de et des un une est que il dans pas pour qui en du au ne sur avec elle',
    'es': 'el la de que en los se del las un por con no una para es lo como pero mas su',
    'it': 'il di che la per un non in una sono del si le della con ma gli lo come era anche',
    'pt': 'de que do da em um para com nao uma os no se na por mais as dos como ele',
    'ca': 'el la de que en els les es un per amb no una del al pero com mes va',
    'nl': 'de het een en van is dat niet in op te zijn ik je met die hij voor was maar aan',
    'sv': 'och att det som en pa ar av for med inte den till jag han var har de om ett',
    'da': 'og at det er en til af pa den med for ikke som de jeg han var har et men',
    'no': 'og det er en til at pa som av for med ikke den jeg han var har et men hun',
    'fi': 'ja on ei se etta oli han mutta kun niin myos tai mita kuin ole ovat joka siita nyt',
    'hu': 'az es hogy nem is egy meg de van volt csak mar ki mint el ha azt ez most',
    'ro': 'si de la in nu pe cu se un ca mai din sa care este au ce fost',
    'tr': 've bir bu da de ne icin ile gibi ama cok daha var olan sonra kadar en ben mi',
    'en': 'the and of to in is that it was he for with as his on be at by not had but',
    'ga': 'an na agus ar is ag le go ni sin bhi se si don mar ach ata',
    'la': 'et in est non ad cum quod ut sed qui quae de ex per sunt esse nec enim autem',
    'eo': 'la kaj de en estas al ne mi li si ke por kun sed estis gi unu tiu ili',
    'vi': 'va cua la co khong nguoi nhung mot duoc trong cac da cho toi khi den nay thi',
}
CYRILLIC = {
    'ru': 'и в не на что он я с как это по но его она к у же из за был так то',
    'uk': 'і в не на що він я з як це та але до його вона у же за був так й',
    'be': 'і ў не на што ён я з як гэта але да яго яна у за быў так',
    'bg': 'и в на да не се е че за с от по като но той тя това си ще бе',
    'sr': 'и у је да се на не за са а од као али што из или био кад сам',
    'mk': 'и во на да не се е дека за со од по како но тој таа ова си ќе',
}
# Each word list is a set once, because a guess counts every word of the sample.
_SETS = {code: frozenset(stop.split()) for code, stop in list(LATIN.items()) + list(CYRILLIC.items())}
# A guess needs enough words and a clear lead, because a wrong model is worse than the English model.
MIN_WORDS = 60
MIN_SHARE = 0.12
MIN_LEAD = 1.3
# Close languages share their short words, and the model of one reads the other better than the English model.
CLOSE = ({'cs', 'sk'}, {'da', 'no'}, {'hr', 'sr'}, {'ru', 'be', 'uk'})
# Letters that NFD does not split into a base letter and a mark.
SPECIAL = str.maketrans({'ł': 'l', 'ß': 'ss', 'ø': 'o', 'æ': 'ae', 'œ': 'oe', 'đ': 'd', 'þ': 'th', 'ð': 'd', 'ı': 'i'})


# OSD script names of the scripts that have one language here; Latin and Cyrillic need the frequent words.
SCRIPT_LANG = {'Greek': 'el', 'Arabic': 'ar', 'Hebrew': 'he', 'Han': 'zh', 'Japanese': 'ja', 'Hangul': 'ko',
               'Thai': 'th', 'Devanagari': 'hi', 'Tamil': 'ta', 'Telugu': 'te'}
# Below this share of frequent words of any Latin language, the sample is likely another script.
SCRIPT_CHECK_SHARE = 0.05
# The English model of Tesseract reads a Latin script with a mean confidence above 90, and another script below 60.
SCRIPT_CHECK_CONF = 75
# A turned page or a page of handwriting gives marks with a lower confidence, which are not words of any language.
MIN_CONF = 50
SAMPLE_PLACES = (0.3, 0.4, 0.5, 0.6, 0.7)
CODE_PAGE = str.maketrans('ţŢ', 'žŽ')
# The letter "ž" is about 0.8 % of a Lithuanian text, and a foreign name has one letter.
OWN_SHARE = 0.002
# Japanese text mixes kana with Han letters, and a Chinese text has no kana.
KANA_SHARE, HAN_SHARE = 0.1, 0.5


def found_text(code, model=None):
    # The user must know that the language is a guess, because a wrong language gives a wrong OCR model and dictionary.
    if not code:
        return ('The book has no language, and the plugin found none, so ' + (f'OCR used {model}' if model else 'the repairs used no dictionary')
                + '. Set the book language or the OCR language.')
    try:
        from calibre.utils.localization import get_language
        name = get_language(code)
    except Exception:
        name = code
    return f'The book has no language, so the plugin used {name} ({code}). If it is wrong, set the book language or the OCR language.'


def own_letters(text, lang):
    # A font with the wrong code page shows a Romanian letter for "ž", and Lithuanian and Latvian do not have that letter.
    wrong = sum(map(text.count, 'ţŢ')) if (lang or '')[:2] in ('lt', 'lv') else 0
    if wrong <= sum(map(text.count, 'žŽ')):
        return text
    # The text can be XML, and its tags are no text of the book.
    letters = sum(c.isalpha() for c in re.sub(r'<[^>]*>', '', text))
    return text.translate(CODE_PAGE) if wrong > OWN_SHARE * letters else text


def fold(word):
    word = unicodedata.normalize('NFD', word.lower().translate(SPECIAL))
    return ''.join(c for c in word if not unicodedata.combining(c))


def guess(text, table=None):
    # Returns (language code, share of its words) or (None, best share); a Cyrillic table keeps the marks, which are letters there.
    table = LATIN if table is None else table
    folded = table is LATIN
    words = [fold(w) if folded else w.lower() for w in re.findall(r'[^\W\d_]+', text)]
    if len(words) < MIN_WORDS:
        return None, 0.0
    return leader({code: sum(w in _SETS[code] for w in words) for code in table}, len(words))


def word_set(code):
    return _SETS[code]


def leader(counts, total):
    # Returns (language code, share) of the language with the most frequent words when its lead is clear, or (None, share).
    scores = sorted(((count / total, code) for code, count in counts.items()), reverse=True)
    best, code = scores[0]
    second = next(s for s, c in scores[1:] if not any({code, c} <= group for group in CLOSE))
    if best >= MIN_SHARE and best >= MIN_LEAD * second:
        return code, best
    return None, best


def of_letters(text):
    # Returns the language that the letters alone show, because one model can read Latin, Han and kana letters.
    letters = [unicodedata.name(c, '') for c in text if c.isalpha()]
    if len(letters) < MIN_WORDS:
        return None
    kana = sum(name.startswith(('HIRAGANA', 'KATAKANA')) for name in letters) / len(letters)
    han = sum(name.startswith('CJK') for name in letters) / len(letters)
    return 'ja' if kana >= KANA_SHARE else 'zh' if han >= HAN_SHARE else None


def script_of(text):
    # Returns the script of most letters as OSD names it, such as 'Cyrillic', or None for a text without letters.
    names = [unicodedata.name(c, '').split(' ')[0].split('-')[0] for c in text if c.isalpha()]
    if not names:
        return None
    first = max(set(names), key=names.count)
    return {'CJK': 'Han', 'HIRAGANA': 'Japanese', 'KATAKANA': 'Japanese'}.get(first, first.capitalize())


def of_text(text):
    # Returns (language code or None, share of its frequent words) of a text layer in any script.
    code, share = guess(text)
    if code is None and script_of(text) == 'Cyrillic':
        return guess(text, CYRILLIC)
    return code or of_letters(text) or SCRIPT_LANG.get(script_of(text)), share


def find(engine, plugin_path, pdf_path, log):
    # Returns the language of a book without one from the OCR of a few pages, or None, which keeps the default model.
    from calibre_plugins.pdf_ocr import conversion_cache, report
    from calibre_plugins.pdf_ocr.page.common import page_count
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_lang_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        count = page_count(tmp)
    # Pages across the middle of the book avoid the title pages, and one blank or turned page does not decide.
    numbers = sorted({min(count, max(1, round(count * f))) for f in SAMPLE_PLACES})
    # The English model reads the letters of most Latin languages without their marks, and the frequent words need no marks.
    found = engine.sample(plugin_path, pdf_path, 'en', numbers, log)
    text = '\n'.join(t for t, c in found if c is None or c >= MIN_CONF)
    code, share = guess(text)
    source, script = 'the frequent words', None
    if code is None and of_letters(text):
        code, source = of_letters(text), 'the letters'
    # An engine without a confidence gives no sign of another script, so each failed guess gets the script check.
    conf = max((c or 0.0 for t, c in found if t.strip()), default=0.0)
    if code is None and (share < SCRIPT_CHECK_SHARE or conf < SCRIPT_CHECK_CONF):
        # The page with the most marks shows the script best, and a blank page gives OSD nothing.
        fullest = max(range(len(found)), key=lambda i: len(found[i][0]))
        script = engine.script(plugin_path, pdf_path, numbers[fullest], log)
        if script in ('Cyrillic', None):
            cyrillic = engine.sample(plugin_path, pdf_path, 'ru', numbers, log)
            code = guess('\n'.join(t for t, _ in cyrillic), CYRILLIC)[0] or ('ru' if script else None)
        else:
            code = SCRIPT_LANG.get(script)
        source = 'the script ' + script if script else source
    text = f"{code or 'none'} from {source} of pages {', '.join(str(report.pdf_page(n)) for n in numbers)}"
    log.info(f'PDF OCR: the book has no language, so the plugin found one: {text}')
    report.note('language found', text)
    report.check(found_text(code, engine.default_model), key='language')
    return code
