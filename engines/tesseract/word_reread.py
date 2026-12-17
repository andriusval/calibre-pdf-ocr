# Words with digits among letters, such as "2y/7" for "myli", read again alone, because a page read often fails on short italic words.

import collections
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor

# A digit beside a small letter is a misread, but a code such as "LT-01102", "41B" or "1-ame" has a capital or a hyphen there.
MIXED = re.compile(r'\d[^\W\d_]|[^\W\d_]\d')
CORE_RE = re.compile(r'^(\W*)(.*?)(\W*)$', re.S)
WORD_RE = re.compile(r'[^\W\d_]+')
# The word box grows by this part of its height on each side, so that the read sees the whole letters.
PAD = 0.5
# The new word must be a word that the book has this many times, because a read of a lone word can give any letters.
MIN_COUNT = 2
OPEN_MARKS = '„"“«(['
MAX_LENGTH_CHANGE = 1
MIN_KEPT = 0.5


def _kept(a, b):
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
                core = CORE_RE.match(wd.text).group(2)
                if wd.box and MIXED.search(core) and any(c.islower() for c in core):
                    out.append((page, ln, k))
    return out


def choose(old, read, before, counts, forms):
    # Gives the new text of a word from the lone read, or None when the read is no word of the book.
    tokens = sorted(read.split(), key=lambda t: sum(c.isalpha() for c in t), reverse=True)
    if not tokens:
        return None
    core = CORE_RE.match(tokens[0]).group(2)
    if not core.isalpha() or counts[core.lower()] < MIN_COUNT:
        return None
    old_core = CORE_RE.match(old).group(2)
    letters = ''.join(c for c in old_core.lower() if c.isalpha())
    # A read that only drops the digits loses a number or a note mark, such as "1961metų" or "pridengti3".
    if core.lower() == letters:
        return None
    # A read of the same word has about its length and keeps most of its letters in order.
    if abs(len(core) - len(old_core)) > MAX_LENGTH_CHANGE or _kept(letters, core.lower()) < MIN_KEPT * len(letters):
        return None
    # A word inside a sentence takes the most usual form of the book, such as "labai" for a read "Labai".
    if before and not re.search(r'[.!?…:]["»”“)]*$', before):
        core = forms[core.lower()].most_common(1)[0][0]
    # The marks around the word come from the page read, because a lone read sees a part of the next letter as a mark.
    old_lead, _, old_tail = CORE_RE.match(old).groups()
    return ''.join(c for c in old_lead if c in OPEN_MARKS) + core + old_tail


def reread(model, plugin_path, tess, pdf_path, lang_code, log, variant='fast'):
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import tess_lang, tessdata_dir
    from calibre_plugins.pdf_ocr.engines.tesseract.book import _work_copy
    from calibre_plugins.pdf_ocr.engines.tesseract.common import DPI, MAX_WORKERS, _render
    from calibre_plugins.pdf_ocr.engines.tesseract.page_ocr import _tsv, parse_words
    found = candidates(model)
    if not found:
        return 0
    words = [w for page in model.pages for ln in page.lines if ln.role == 'text' for w in WORD_RE.findall(ln.text)]
    counts = collections.Counter(w.lower() for w in words)
    forms = collections.defaultdict(collections.Counter)
    for w in words:
        forms[w.lower()][w] += 1
    lang = tess_lang(lang_code)
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_words_') as tmp:
        tessdata = _work_copy(tmp, pdf_path, tessdata_dir(plugin_path, tess, lang, log, variant), lang)

        def read(job):
            n, (page, ln, k) = job
            x, y, w, h = ln.words[k].box
            pad = int(PAD * h)
            box = (max(0, x - pad), max(0, y - pad), w + 2 * pad, h + 2 * pad)
            image = _render(get_tools()[1], page.number, tmp, f'w{n}', box, DPI)
            try:
                # Mode 8 reads the image as one word.
                return ' '.join(wd[5] for wd in parse_words(_tsv(tess, tessdata, lang, image, 8, tmp)))
            except Exception:
                return ''
            finally:
                os.remove(os.path.join(tmp, image))
        workers = max(1, min(MAX_WORKERS, (os.cpu_count() or 2) - 1))
        with ThreadPoolExecutor(workers) as ex:
            reads = list(ex.map(read, enumerate(found)))
    changed = 0
    for (page, ln, k), text in zip(found, reads):
        wd = ln.words[k]
        before = ' '.join(w.text for w in ln.words[:k])
        new = choose(wd.text, text, before, counts, forms)
        if new and new != wd.text:
            wd.text = new
            ln.text = ' '.join(w.text for w in ln.words)
            changed += 1
    report.note('Tesseract mixed words', f'{changed} of {len(found)} words with digits among letters read again into words of the book')
    return changed
