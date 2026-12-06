# Finds the language of a text from its most frequent short words, for a book without a language in its metadata.

import re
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


def found_text(code, ocr):
    # The user must know that the language is a guess, because a wrong language gives a wrong OCR model and dictionary.
    if not code:
        return ('The book has no language, and the plugin found none, so ' + ('OCR used English' if ocr else 'the repairs used no dictionary')
                + '. Set the book language or the OCR language.')
    try:
        from calibre.utils.localization import get_language
        name = get_language(code)
    except Exception:
        name = code
    return f'The book has no language, so the plugin used {name} ({code}). If it is wrong, set the book language or the OCR language.'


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
    scores = sorted(((sum(1 for w in words if w in _SETS[code]) / len(words), code) for code in table), reverse=True)
    best, code = scores[0]
    second = next(s for s, c in scores[1:] if not any({code, c} <= group for group in CLOSE))
    if best >= MIN_SHARE and best >= MIN_LEAD * second:
        return code, best
    return None, best
