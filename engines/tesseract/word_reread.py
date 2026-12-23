# Words with digits among letters, such as "2y/7" for "myli", read again alone, because a page read often fails on short italic words.

import collections
import re
from calibre_plugins.pdf_ocr.page.common import CORE_RE, word_core

# A digit beside a small letter is a misread, but a code such as "LT-01102", "41B" or "1-ame" has a capital or a hyphen there.
MIXED = re.compile(r'\d[^\W\d_]|[^\W\d_]\d')
WORD_RE = re.compile(r'[^\W\d_]+')
# The word box grows by this part of its height on each side, so that the read sees the whole letters.
PAD = 0.5
# The new word must be a word that the book has this many times, because a read of a lone word can give any letters.
MIN_COUNT = 2
OPEN_MARKS = '„"“«(['
MAX_LENGTH_CHANGE = 1
MIN_KEPT = 0.5


def kept_letters(a, b):
    # The length of the longest common subsequence of a and b.
    row = [0] * (len(b) + 1)
    for x in a:
        prev = 0
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], prev + 1 if x == y else max(row[j], row[j - 1])
    return row[-1]


def candidates(model):
    out = []
    for page in model.pages:
        for ln in page.lines:
            if ln.role != 'text':
                continue
            for k, wd in enumerate(ln.words):
                core = word_core(wd.text)
                if wd.box and MIXED.search(core) and any(c.islower() for c in core):
                    out.append((page, ln, k))
    return out


def choose(old, read, before, counts, forms):
    # Gives the new text of a word from the lone read, or None when the read is no word of the book.
    tokens = sorted(read.split(), key=lambda t: sum(c.isalpha() for c in t), reverse=True)
    if not tokens:
        return None
    core = word_core(tokens[0])
    if not core.isalpha() or counts[core.lower()] < MIN_COUNT:
        return None
    old_core = word_core(old)
    letters = ''.join(c for c in old_core.lower() if c.isalpha())
    # A read that only drops the digits loses a number or a note mark, such as "1961metų" or "pridengti3".
    if core.lower() == letters:
        return None
    # A read of the same word has about its length and keeps most of its letters in order.
    if abs(len(core) - len(old_core)) > MAX_LENGTH_CHANGE or kept_letters(letters, core.lower()) < MIN_KEPT * len(letters):
        return None
    # A word inside a sentence takes the most usual form of the book, such as "labai" for a read "Labai".
    if before and not re.search(r'[.!?…:]["»”“)]*$', before):
        core = forms[core.lower()].most_common(1)[0][0]
    # The marks around the word come from the page read, because a lone read sees a part of the next letter as a mark.
    old_lead, _, old_tail = CORE_RE.match(old).groups()
    return ''.join(c for c in old_lead if c in OPEN_MARKS) + core + old_tail


def reread(model, plugin_path, tess, pdf_path, lang_code, log, variant='fast'):
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import tess_lang, tessdata_dir
    from calibre_plugins.pdf_ocr.engines.tesseract.second_read import read_parts
    found = candidates(model)
    if not found:
        return 0
    words = [w for page in model.pages for ln in page.lines if ln.role == 'text' for w in WORD_RE.findall(ln.text)]
    counts = collections.Counter(w.lower() for w in words)
    forms = collections.defaultdict(collections.Counter)
    for w in words:
        forms[w.lower()][w] += 1
    lang = tess_lang(lang_code)
    tessdata = tessdata_dir(plugin_path, tess, lang, log, variant)
    # Mode 8 reads the image as one word.
    reads = read_parts([(page, ln.words[k].box) for page, ln, k in found], pdf_path, tess, tessdata, lang, 8, PAD)
    changed = 0
    for (_, ln, k), words in zip(found, reads):
        text = ' '.join(wd[5] for wd in words or ())
        wd = ln.words[k]
        before = ' '.join(w.text for w in ln.words[:k])
        new = choose(wd.text, text, before, counts, forms)
        if new and new != wd.text:
            wd.text = new
            ln.text = ' '.join(w.text for w in ln.words)
            changed += 1
    report.note('Tesseract mixed words', f'{changed} of {len(found)} words with digits among letters read again into words of the book')
    return changed
