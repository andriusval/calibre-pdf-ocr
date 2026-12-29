# The marks and the letters that an OCR text layer lost, such as "Trise" for "Trisė", from an OCR reading of the same pages.

import collections
import difflib
import re
import tempfile
import unicodedata
from calibre_plugins.pdf_ocr.page.common import CORE_RE, word_core, workers as common_workers

# Tesseract reads these pages first, and only a layer that lost marks on them gets a Tesseract reading of all pages.
SAMPLE_PAGES = 5
# A good layer differs from Tesseract by an added mark in less than 0.1 % of the words, a layer without marks in more than 1 %.
MIN_SAMPLE_SHARE = 0.004
MIN_SAMPLE_PAIRS = 3
# A word changes only when Tesseract adds the same mark at least twice and at least at half of the places of the word.
MIN_PAIRS = 2
MIN_PAIR_SHARE = 0.5
# Pages with fewer layer words are title pages or pictures, which tell little about the text.
MIN_PAGE_WORDS = 50
# A text layer can join the parts of a date, such as "19421101" for "1942 11 01", so a digit run gets a check.
DIGIT_RUN = re.compile(r'\d{6,8}')
DIGIT_PART = re.compile(r'\d+(?:[-–.]\d+)*')


def _base(word):
    return ''.join(c for c in unicodedata.normalize('NFD', word) if not unicodedata.combining(c)).lower()


def _marks(word):
    return sum(1 for c in unicodedata.normalize('NFD', word) if unicodedata.combining(c))


def added_mark(layer, ocr):
    # True when the OCR word is the layer word with more marks, such as "Trisė" for "Trise".
    return (layer.isalpha() and ocr.isalpha() and layer.lower() != ocr.lower() and _base(layer) == _base(ocr)
            and _marks(ocr) > _marks(layer))


def stem_letter(layer, ocr):
    # True when the OCR word has an "l" where the layer has an "i", a usual misread of a text layer.
    return (layer.isalpha() and ocr.isalpha() and len(layer) == len(ocr) and layer != ocr
            and all(a == b or (a in 'iI' and b == 'l') for a, b in zip(layer, ocr)))


def lost_letter(layer, ocr):
    return added_mark(layer, ocr) or stem_letter(layer, ocr)


def pairs(layer_words, ocr_words):
    # Gives (aligned layer words, added-mark pairs) of one page; the words are cores without punctuation.
    a, b = [w.lower() for w in layer_words], [w.lower() for w in ocr_words]
    seen, found = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            seen += a[i1:i2]
        elif tag == 'replace' and i2 - i1 == j2 - j1:
            for x, y in zip(a[i1:i2], b[j1:j2]):
                seen.append(x)
                if lost_letter(x, y):
                    found.append((x, y))
    return seen, found


def digit_splits(layer_words, ocr_words):
    # Gives (layer word index, new text) where Tesseract reads the same digits of a joined digit run with spaces or a dash.
    a, b = layer_words, ocr_words
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != 'replace' or i2 - i1 != 1 or not DIGIT_RUN.fullmatch(a[i1]):
            continue
        parts = b[j1:j2]
        if (all(DIGIT_PART.fullmatch(p) for p in parts) and re.sub(r'\D', '', ''.join(parts)) == a[i1]
                and (len(parts) > 1 or parts[0] != a[i1])):
            out.append((i1, ' '.join(parts)))
    return out


def apply_splits(page, splits):
    refs = [(ln, wd) for ln in page.lines for wd in ln.words if word_core(wd.text)]
    for i, text in splits:
        ln, wd = refs[i]
        m = CORE_RE.match(wd.text)
        wd.text = m.group(1) + text + m.group(3)
        ln.text = ' '.join(w.text for w in ln.words)
    return len(splits)


def choose(seen, found):
    # Gives {layer word: OCR word} for the words that Tesseract reads with a mark at most of their places in the book.
    places, counts = collections.Counter(seen), collections.Counter(found)
    best = {}
    for (x, y), n in counts.most_common():
        if x not in best and n >= MIN_PAIRS and n >= MIN_PAIR_SHARE * places[x]:
            best[x] = y
    return best


def _cased(layer, ocr):
    # The new word keeps the capitals of the layer word, because the two have the same letters without the marks.
    out, k = [], 0
    for c in unicodedata.normalize('NFD', ocr):
        if unicodedata.combining(c):
            out.append(c)
            continue
        out.append(c.upper() if k < len(layer) and layer[k].isupper() else c.lower())
        k += 1
    return unicodedata.normalize('NFC', ''.join(out))


def apply(pages, best):
    # Changes the layer words in the model lines and gives the count of the changed words.
    count = 0
    for page in pages:
        for ln in page.lines:
            changed = False
            for wd in ln.words:
                m = CORE_RE.match(wd.text)
                core = m.group(2)
                # A word with a confidence is a second read in its own language, and the book language gives it wrong marks.
                if core.lower() in best and wd.conf < 0:
                    plain = unicodedata.normalize('NFD', core)
                    letters = ''.join(c for c in plain if not unicodedata.combining(c))
                    wd.text = m.group(1) + _cased(letters, best[core.lower()]) + m.group(3)
                    changed = True
                    count += 1
            if changed:
                ln.text = ' '.join(wd.text for wd in ln.words)
    return count


def _layer_words(page):
    return [c for ln in page.lines for c in (word_core(w.text) for w in ln.words) if c]


def vote(model, engine, plugin_path, pdf_path, lang_code, log):
    # Gives the marks that the OCR engine reads to the layer words that lost them, only when a sample shows such a loss.
    from calibre_plugins.pdf_ocr import report
    if not lang_code:
        return 0
    if engine is None:
        report.note('text layer marks', 'no check, no OCR engine on this computer')
        return 0
    pages = [p for p in model.pages if len(_layer_words(p)) >= MIN_PAGE_WORDS]
    if not pages:
        return 0
    middle = max(0, len(pages) // 2 - SAMPLE_PAGES // 2)
    sample = pages[middle:middle + SAMPLE_PAGES]
    workers = common_workers()
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_marks_') as tmp:
        read = engine.reader(plugin_path, pdf_path, lang_code, tmp, max(p.number for p in pages), log)

        def compare(page):
            layer, ocr = _layer_words(page), [c for c in map(word_core, read(page.number)[0].split()) if c]
            seen, found = pairs(layer, ocr)
            return seen, found, digit_splits(layer, ocr)
        done = dict(zip((p.number for p in sample), engine.run(compare, sample, workers)))
        words = sum(len(r[0]) for r in done.values())
        added = sum(len(r[1]) for r in done.values())
        full = added >= MIN_SAMPLE_PAIRS and added >= MIN_SAMPLE_SHARE * words
        if full:
            log.info(f'PDF OCR: the text layer lost marks on {added} of {words} sample words, so {engine.title} reads all pages for their marks')
        # A page with a joined digit run is rare, so the engine reads it also when the sample shows no lost marks.
        rest = [p for p in pages if p.number not in done and (full or any(DIGIT_RUN.fullmatch(w) for w in _layer_words(p)))]
        done.update(zip((p.number for p in rest), engine.run(compare, rest, workers, 'reads pages for their marks', 1)))
    by_number = {p.number: p for p in pages}
    splits = sum(apply_splits(by_number[n], r[2]) for n, r in done.items())
    count = 0
    if full:
        best = choose([w for r in done.values() for w in r[0]], [x for r in done.values() for x in r[1]])
        count = apply(model.pages, best)
        report.note('text layer marks', f'{count} words of {len(best)} forms got the marks or letters that {engine.title} read')
        log.info(f'PDF OCR: {count} words of {len(best)} forms got the marks or letters that {engine.title} read and the text layer lost')
    else:
        report.note('text layer marks', f'{added} of {words} sample words with a mark that the layer lost, so no change')
    if splits:
        log.info(f'PDF OCR: {splits} joined digit runs of the text layer got the spaces that {engine.title} read')
    return count + splits
