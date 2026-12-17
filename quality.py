# Measures the text of the finished book for the log; it changes nothing, so it can show what the repairs left.

import re
from calibre_plugins.pdf_ocr.repair.word_repair import LETTERS_RE

# A list item of the own HTML is a paragraph too.
PARA_RE = re.compile(r'<(p|li)\b[^>]*>(.*?)</\1>', re.S | re.I)
# Above these limits, the log suggests another setting; below them, the book is usually good.
MAX_SPLIT_SHARE = 0.02
MIN_LAYER_AGREEMENT = 0.75
# An old text has 5-7 % unknown words with a good OCR, and a wrong model has more than 30 %.
MAX_UNKNOWN = 0.10
# A short book has few paragraphs, so a few splits are no reason for advice.
MIN_SPLITS_FOR_ADVICE = 10
EXAMPLES = 3
# A broken font map gives replacement or private-use characters instead of letters.
JUNK_RE = re.compile('[' + chr(0xfffd) + chr(0xe000) + '-' + chr(0xf8ff) + ']')


def plain(fragment):
    # Inline tags can split a word ("Prolo<span>gas</span>"), so only a line break gives a space.
    from html import unescape
    import unicodedata
    fragment = re.sub(r'<br\b[^>]*>', ' ', fragment, flags=re.I)
    # Some PDFs give a letter and its mark as two characters, which a word pattern takes as two words.
    return unicodedata.normalize('NFC', ' '.join(unescape(re.sub(r'<[^>]*>', '', fragment)).split()))


def check(index, lang_code, log, pdf_path=None, ocr=False, autocorrect=False, layer_route=False):
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        paras = [p for p in (plain(m[1]) for m in PARA_RE.findall(html)) if p]
        if not paras:
            return
        notes = []
        from calibre_plugins.pdf_ocr.repair.word_repair import HYPHENS, continues, open_end, script_traits
        text = ' '.join(paras)
        cased, spaced = script_traits(text)
        # The plugin joins no paragraphs in a script without spaces, so a count of splits there would only alarm.
        if spaced:
            # A page number or a heading number closes a paragraph; a letter, a comma or a hyphen leaves it open.
            where = [i for i, (a, b) in enumerate(zip(paras, paras[1:])) if open_end(a) and continues(a, b)]
            splits = [(paras[i], paras[i + 1]) for i in where]
            h = '[' + re.escape(HYPHENS) + ']'
            hyphens = len(re.findall(r'[^\W\d_]' + h + r' [^\W\d_]', text)) + len(re.findall(r'[^\W\d_]' + h + '</p>', html))
            # A log goes into public bug reports, so it gives the places of the splits, not the text of the book.
            places = ', '.join(f'{100 * i // len(paras)} %' for i in where[:EXAMPLES])
            notes.append(f'{len(splits)} of {len(paras)} paragraphs end inside a sentence'
                         + (f', first at {places} of the book' if places else '') + f'; {hyphens} words still split with a hyphen')
        else:
            splits = []
        # In a script without spaces, a word pattern finds phrases, so the word measures say nothing.
        unknown = unknown_share(text, lang_code, log) if spaced and cased else None
        if unknown is not None:
            notes.append(f'{unknown:.1%} of the lower-case words are unknown to the dictionary')
        if not spaced:
            notes.append('no split count and no word measures, as the script puts no spaces between words')
        if not cased:
            # Without capitals, only a comma or a hyphen at the end shows a split, so the count can be too low.
            notes.append('the split count has only paragraphs that end with a comma or a hyphen, as the script has no capitals')
        agreement = layer_agreement(text, pdf_path) if ocr and pdf_path and spaced else None
        # On the text layer route, the book text comes from the text layer, so a low agreement shows text that the model lost.
        name = 'book text' if layer_route else 'OCR text'
        if agreement is not None:
            notes.append(f'{agreement:.1%} of the text layer words are also in the {name}')
        advice = []
        if unknown is not None and unknown > MAX_UNKNOWN:
            # The advice names only the settings that the conversion did not use yet.
            if ocr:
                advice.append('many unknown words: check the OCR language, or try Tesseract best'
                              + ('' if autocorrect else ' or autocorrect'))
            else:
                advice.append('many unknown words: check the book language; if the text layer is bad, try Force OCR')
        if len(splits) >= MIN_SPLITS_FOR_ADVICE and len(splits) > MAX_SPLIT_SHARE * len(paras):
            advice.append('many paragraphs end inside a sentence: check the paragraphs of the book')
        if agreement is not None and agreement < MIN_LAYER_AGREEMENT:
            advice.append(f'the {name} and the text layer differ much: one of them can be of another edition or bad')
    except Exception as e:
        # The check only reports, so an error in it must not stop the conversion.
        log.warn(f'PDF OCR: the quality check failed: {e}')
        return
    from calibre_plugins.pdf_ocr import report
    report.note('quality', '; '.join(notes))
    if advice:
        report.note('advice', '; '.join(advice))
        for a in advice:
            report.check(a[0].upper() + a[1:] + '.')
    log.info('PDF OCR: quality: ' + '; '.join(notes + advice))


def unknown_share(text, lang_code, log, dictionary=None):
    # A capital letter can start a name, which the dictionary does not know, so only lower-case words count.
    words = [w for w in LETTERS_RE.findall(text) if len(w) > 2 and w[0].islower()]
    if not words:
        return None
    from calibre_plugins.pdf_ocr.repair.spelling import SpellFixer, find_dictionary
    d = dictionary or find_dictionary(lang_code, words, log, download=False)
    if d is None:
        return None
    fixer = SpellFixer(d)
    known = fixer.known
    for w in words:
        if w not in known:
            known[w] = fixer.recognized(w)
    return sum(not known[w] for w in words) / len(words)


def layer_signals(text):
    # Returns the share of 1-letter words and of junk characters, which split words and broken font maps make high.
    import unicodedata
    # A letter with a separate accent or an elision such as "l'homme" is not a 1-letter word.
    text = re.sub(r"(?<=[^\W\d_])['’](?=[^\W\d_])", '', unicodedata.normalize('NFC', text))
    words = LETTERS_RE.findall(text)
    one = sum(1 for w in words if len(w) == 1) / len(words) if words else 0.0
    chars = len(re.sub(r'\s', '', text))
    return one, len(JUNK_RE.findall(text)) / chars if chars else 0.0


def layer_agreement(text, pdf_path):
    from calibre_plugins.pdf_ocr.repair.word_repair import MIN_LAYER_WORDS, fold, text_layer
    layer = [fold(w) for w in LETTERS_RE.findall(text_layer(pdf_path))]
    if len(layer) < MIN_LAYER_WORDS:
        return None
    ocr = [fold(w) for w in LETTERS_RE.findall(text)]
    from calibre_plugins.pdf_ocr.repair.word_repair import opcodes
    return sum(i2 - i1 for op, i1, i2, _, _ in opcodes(layer, ocr) if op == 'equal') / len(layer)
