# The second read of the words of other languages and scripts in a book of a Latin script, such as "Göttingen", "Inquiry" and "Москва".

import collections
import difflib
import os
import re
import tempfile
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr.page.common import CORE_RE, DPI, MAX_PAGE_PIXELS, WORD_RE, word_core

# The model of each other script, with the name of its letters in Unicode.
SCRIPTS = {'cyrillic': 'CYRILLIC', 'greek': 'GREEK'}
# The model gives a Latin letter for a letter of the same shape, also in a word of the other script.
SAME_SHAPES = {
    'cyrillic': dict(zip('ABEKMHOPCTXYaceopxyinmuk', 'АВЕКМНОРСТХУасеорхуіптик')),
    'greek': dict(zip('ABEZHIKMNOPTYXaopvuyki', 'ΑΒΕΖΗΙΚΜΝΟΡΤΥΧαορνυγκι')),
}
DOT = chr(0x307)
MIN_LETTERS = 3
# In our test, almost no word with an error had this confidence, and a quarter of the correct names did.
SURE_CONF = 95
# A name has the same letters at each place, so a few of its places are enough.
PLACES = 3
# The worst letter of a Latin word must be this sure, because the page read is mostly right.
SURE = 0.9
# The Latin model reads these letters as others, also with a high confidence, and the page read has them right.
PLAIN = {'į': 'j', 'ų': 'y'}
# The page read and the Latin model are less sure than this about a word of another script.
UNSURE_CONF, UNSURE = 80, 0.8
# The models of the other scripts are small, so a read with this confidence is good when the Latin read is not much surer.
MIN_SCRIPT, SCRIPT_PART = 0.4, 0.8
MAX_LENGTH_CHANGE, MIN_KEPT = 2, 0.5
# Two boxes show the same word when they share this part of the narrower one.
SAME_PLACE = 0.3
# The line box grows by this part of its height, so that the read sees the marks of the letters.
PAD = 0.25
# A part of a line takes this share of the gap to the next word.
GAP_PART = 0.6
# The cut beside a word with an estimated place is this many line heights away.
FAR = 2.5
NEARLY = 0.8
# In our test, almost no word below this confidence in a part of a line got a sure read from the whole line.
CLOSE = 0.5
# The letters and digits of a replaced word can change by this factor, because a larger difference means lost or foreign text.
SIZE_CHANGE = 1.7
# A read with fewer words than the page can miss a whole word, so there the letters and digits must stay almost the same.
JOIN_CHANGE = 1.2
# The page read makes these marks from a part of a letter, such as "/l" from "Л".
FALSE_LEADS = ')]}{/|' + chr(0x5c)
TEXT_MARKS = '.,;:!?()[]"«»„“”–—'
# These letters have no decomposition in Unicode, but they are a plain letter with a sign, or the model reads them as one.
PLAIN_LETTERS = {'ł': 'l', 'đ': 'd', 'ø': 'o', 'ħ': 'h', 'ŧ': 't', 'ð': 'd', 'ı': 'i', 'ß': 'b'}
NARROW = 'cfijlnrtuv1'
HYPHENS = '-' + chr(0xad) + chr(0xac) + chr(0x2010)


def _in_script(text, script):
    return all(unicodedata.name(c, '').startswith(script) for c in text if c.isalpha())


def _base(letter):
    # Python makes two characters of a small "İ", so the first one is the letter.
    letter = unicodedata.normalize('NFD', letter)[0].lower()[0]
    return PLAIN_LETTERS.get(letter, letter)


def _whole(letter):
    # Tells if a letter with a sign, such as "æ", has no plain letter in Unicode.
    return not unicodedata.normalize('NFD', letter)[0].isascii()


def _bases(text):
    return ''.join(map(_base, text))


def same_script(text, model):
    # Gives the word in the letters of the script of the model, or None when it is a word of another script.
    letters = [c for c in text if c.isalpha()]
    own = sum(_in_script(c, SCRIPTS[model]) for c in letters)
    if letters and 2 * own < len(letters):
        return None
    shapes = SAME_SHAPES[model]
    out = unicodedata.normalize('NFC', ''.join(shapes.get(c, c) for c in unicodedata.normalize('NFD', text)))
    return out if _in_script(out, SCRIPTS[model]) else None


def _loses(old, new):
    # Tells if a part of the new word loses a letter or a mark, because a good change can hide a loss in another part.
    for kind, a, b, c, d in difflib.SequenceMatcher(None, _bases(old), _bases(new), autojunk=False).get_opcodes():
        was, now = old[a:b], new[c:d]
        # The model can pass over joined letters, such as "fi", without a lower confidence.
        if kind == 'delete':
            return True
        if kind == 'equal' and any(x.lower() != y.lower() == _base(x) for x, y in zip(was, now)):
            return True
        # One letter can look like several narrow ones, as "ü" and "ii", but not like a wide letter with its neighbour.
        if kind == 'replace' and len(now) < len(was) and any(_base(x) not in NARROW for x in was):
            return True
        if kind == 'replace' and (any(PLAIN.get(x.lower(), ' ') in now.lower() for x in was) or now.isascii() and any(_whole(x) for x in was)):
            return True
    return False


def better(old, new, conf):
    # Tells if a sure Latin read of a word is better than the word of the page read.
    if conf < SURE or not new.isalpha() or new.lower() == old.lower() or not _in_script(new, 'LATIN') or abs(len(old) - len(new)) > MAX_LENGTH_CHANGE:
        return False
    # The page read seldom invents a capital, but the model reads "J" as "l".
    if old[0].isupper() and new[0].islower() or _loses(old, new):
        return False
    from calibre_plugins.pdf_ocr.engines.tesseract.word_reread import kept_letters
    return kept_letters(old.lower(), new.lower()) >= MIN_KEPT * max(len(old), len(new))


def without_marks(old, new, known):
    # Gives the word of the new read without the letters that are marks of the page read, as in "Kairol" for "Kairo!", or None.
    (lead, core, tail), (new_lead, text, new_tail) = CORE_RE.match(old).groups(), CORE_RE.match(new).groups()
    # Only a mark of the text can turn into a letter, because the page read makes a mark such as "|" from a letter.
    before, after = (max(0, sum(c in TEXT_MARKS for c in was) - len(now)) for was, now in ((lead, new_lead), (tail, new_tail)))
    if not core or not text or not before and not after:
        return text
    more, forms = len(text) - len(core), [text]
    if more > 0:
        forms = [text[k:len(text) - more + k] for k in range(more + 1) if k <= before and more - k <= after] + forms
    # A letter beside a lost mark can be that mark, so the page read must have it too, or the dictionary must have the word.
    same = (form for form in forms if (not before or _base(form[0]) == _base(core[0])) and (not after or _base(form[-1]) == _base(core[-1])))
    return next(same, text if known(text) else None)


def shown(old, new, marks):
    # Tells if the ink shows the new mark of each vowel that had another mark; marks are (kind, part of the width).
    from calibre_plugins.pdf_ocr.engines.tesseract.foreign_marks import PLACE_ERROR, VOWELS, WIDE_MARKS, mark, places
    if len(old) != len(new):
        return True
    middles, letter = places(old)
    for k, (a, b) in enumerate(zip(old, new)):
        sign = unicodedata.normalize('NFD', b)[1:]
        kind = 'wide' if sign in WIDE_MARKS else 'dot' if sign == DOT else mark(b)
        # In our test, the read was right about the marks of plain letters and consonants, also when the small ink had no clear shape.
        if a.isascii() or a.lower() == b.lower() or _base(a) != _base(b) or _base(a) not in VOWELS or not kind:
            continue
        # The model takes the dot of "ė" for an acute, so there the shape of the ink decides.
        if not any(kind == seen and abs(place - middles[k]) <= PLACE_ERROR * letter for seen, place in marks):
            return False
    return True


def groups(old, new):
    # Joins the boxes (left, right) of two reads of a line into groups (indexes of old, indexes of new) that show the same words.
    out = []
    for n, (a, b) in enumerate(new):
        hits = [k for k, (c, d) in enumerate(old) if min(b, d) - max(a, c) >= SAME_PLACE * max(1, min(b - a, d - c))]
        if out and hits and out[-1][0] and hits[0] <= out[-1][0][-1]:
            out[-1][0].extend(k for k in hits if k > out[-1][0][-1])
            out[-1][1].append(n)
        elif hits:
            out.append((hits, [n]))
    return out


def _text_lines(page):
    return [ln for ln in page.lines if ln.role == 'text' and ln.words and all(wd.text for wd in ln.words)]


def candidates(model, known):
    # Gives [(page, line, indexes of the words)] for the words that the dictionary does not have.
    out, seen, whole = [], collections.Counter(), set()
    every = [ln for page in model.pages for ln in _text_lines(page)]
    for ln, below in zip(every, every[1:]):
        # A hyphen cuts a word of the book language into two parts that no dictionary has, also at the end of a page.
        if ln.words[-1].text[-1] in HYPHENS and known(word_core(ln.words[-1].text) + word_core(below.words[0].text)):
            whole.update((id(ln.words[-1]), id(below.words[0])))
    for page in model.pages:
        # The boxes of a turned page are not the places in the PDF, and the image of a very large page takes too much memory.
        if page.state == 'turned' or page.dpi and page.dpi < DPI or page.width * page.height > MAX_PAGE_PIXELS:
            continue
        lines = [ln for ln in _text_lines(page) if all(wd.box for wd in ln.words)]
        # The places of the words join the two reads, so a line with its words in another order has no safe join.
        lines = [ln for ln in lines if all(a.box[0] <= b.box[0] for a, b in zip(ln.words, ln.words[1:]))]
        for ln in lines:
            found = []
            for k, wd in enumerate(ln.words):
                core = word_core(wd.text)
                if sum(map(str.isalpha, core)) < MIN_LETTERS or wd.script or wd.conf >= SURE_CONF or id(wd) in whole or known(core):
                    continue
                # A large first letter can stand outside the line box, and the read of the line would lose it.
                if wd.box[0] < ln.box[0]:
                    continue
                # OCR reads the same word of another script in many ways, so each unsure place counts.
                if 0 <= wd.conf < UNSURE_CONF or seen[core] < PLACES:
                    seen[core] += 1
                    found.append(k)
            if found:
                out.append((page, ln, found))
    return out


def _here(wd, words):
    x, _, w, _ = wd.box
    return [word for word in words if min(word[2], x + w) - max(word[1], x) > SAME_PLACE * w]


def _size(text):
    return sum(map(str.isalnum, text))


def can_change(wd, words):
    # Two Latin reads with the same letters are right, also when a letter has the same shape in another script.
    return wd.conf < UNSURE_CONF and not wd.script and all(word_core(text) != word_core(wd.text) for text, *_ in _here(wd, words))


def unsure(wd, words):
    # Tells if a word can be in another script, from the Latin read (text, left, right, confidence) of its line.
    here = _here(wd, words)
    return can_change(wd, words) and (not here or any(p < UNSURE or not _in_script(text, 'LATIN') for text, _, _, p in here))


def _marked(olds, text, line_text):
    # The marks around the words come from the page read, because later steps join the words by the hyphen at a line end.
    lead, core, tail = CORE_RE.match(text).groups()
    first = ''.join(c for c in CORE_RE.match(olds[0].text).group(1) if c in lead or c not in FALSE_LEADS and (c != '[' or ']' in line_text))
    return (first or lead) + core + (CORE_RE.match(olds[-1].text).group(3) or tail)


def loses_text(olds, texts, known):
    # Tells if the new words miss a number, a mark between two words or a whole word of the old words.
    new, cores = ' '.join(texts), [word_core(wd.text) for wd in olds]
    if any(run not in new for core in cores for run in ([core] if core.isdigit() else re.findall(r'\d{2,}', core))):
        return True
    ends = [CORE_RE.match(wd.text).groups() for wd in olds]
    if any(c in TEXT_MARKS and c not in new for a, b in zip(ends, ends[1:]) for c in a[2] + b[0]):
        return True
    return sum(_size(text) > 0 for text in texts) < len(olds) and (_size(''.join(cores)) > JOIN_CHANGE * _size(new) or any(_size(core) < MIN_LETTERS and known(core) for core in cores))


def has_own_letter(text, model):
    # Tells if a word has a letter that is no Latin letter in shape, because "KOBAK" alone can be a word of each script.
    return any(c.isalpha() and unicodedata.normalize('NFD', c)[0] not in SAME_SHAPES[model].values() for c in text)


def script_words(ln, numbers, latin, words, model, known):
    # Gives [(indexes of the old words, new text, confidence)] for the words of the line in the script of the model.
    places = [(wd.box[0], wd.box[0] + wd.box[2]) for wd in ln.words]
    found = []
    for old, new in groups(places, [(a, b) for _, a, b, _ in words]):
        # A mark that stands alone beside the words stays as it is.
        alone = [k for k in old if not _size(ln.words[k].text)]
        old = [k for k in old if k not in alone or old[0] < k < old[-1]]
        texts = [same_script(words[n][0], model) for n in new]
        if not old or not all(texts):
            continue
        conf = min(words[n][3] for n in new)
        olds = [ln.words[k] for k in old]
        if any(k < old[0] for k in alone):
            texts[0] = texts[0].lstrip(TEXT_MARKS + HYPHENS)
        if any(k > old[-1] for k in alone):
            texts[-1] = texts[-1].rstrip(TEXT_MARKS + HYPHENS)
        sure = max((p for wd in olds for _, _, _, p in _here(wd, latin)), default=0)
        size = _size(''.join(wd.text for wd in olds)), _size(''.join(texts))
        # The new text replaces each old word of the group, so one word that is known, sure or lost keeps them all.
        if (any(c.isalpha() for text in texts for c in text) and conf >= max(MIN_SCRIPT, SCRIPT_PART * sure)
                and all(can_change(ln.words[k], latin) and (k in numbers or _size(ln.words[k].text) < MIN_LETTERS) for k in old)
                and size[0] <= SIZE_CHANGE * size[1] and size[1] <= SIZE_CHANGE * size[0] and not loses_text(olds, texts, known)):
            found.append((old, _marked(olds, ' '.join(filter(None, texts)), ln.text), conf))
    if not any(has_own_letter(text, model) for _, text, _ in found):
        return []
    out, near = [], []
    for old, text, conf in found:
        if sum(map(str.isalpha, text)) >= MIN_LETTERS and any(k in numbers for k in old):
            if not has_own_letter(text, model) and not all(unsure(ln.words[k], latin) for k in old):
                continue
            if near and near[-1][0][-1] == old[0] - 1:
                out += near
            out.append((old, text, conf))
            near = []
        # A short word counts only beside a longer word of its script.
        elif out and out[-1][0][-1] == old[0] - 1:
            out.append((old, text, conf))
        else:
            near = [(old, text, conf)]
    return out


class Readers:
    # The recognition models, which load only when a line needs them.
    def __init__(self, plugin_path, log):
        self.plugin_path, self.log, self.lock, self.found = plugin_path, log, threading.Lock(), {}

    def load(self, model):
        from calibre_plugins.pdf_ocr.engines.paddle.ocr import line_reader
        self.found[model] = line_reader(self.plugin_path, model, self.log)

    def line(self, model, image, box):
        with self.lock:
            if model not in self.found:
                try:
                    self.load(model)
                except Exception as e:
                    # A book can do without one script, and a second try would wait for the network again.
                    self.found[model] = None
                    self.log.warn(f'PDF OCR: no second read with the PaddleOCR model {model}: {e}')
        reader = self.found[model]
        try:
            return (reader.line(image, box) or ((), 0))[0] if reader else ()
        except Exception as e:
            # The Latin read of the line is still good without the other script.
            if model == 'latin':
                raise
            self.log.debug(f'PDF OCR: a line has no read with the PaddleOCR model {model}: {e}')
            return ()

    def close(self):
        for reader in filter(None, self.found.values()):
            reader.close()


def _parts(ln, numbers, box):
    # Gives the parts (left, right) of the line that have the words of numbers and the text on each side, which helps the model.
    words, runs = ln.words, []
    # The places in a text layer and in a split word (equal height and confidence) are estimates, so the cut stays far from the word.
    if any(wd.conf < 0 for wd in words) or any((a.box[1], a.box[3], a.conf) == (b.box[1], b.box[3], b.conf) for a, b in zip(words, words[1:])):
        far = FAR * (box[3] - box[1])
        for k in sorted(numbers):
            x0, x1 = max(box[0], int(words[k].box[0] - far)), min(box[2], int(words[k].box[0] + words[k].box[2] + far))
            if runs and x0 <= runs[-1][1]:
                runs[-1][1] = max(x1, runs[-1][1])
            elif x1 > x0:
                runs.append([x0, x1])
        # An estimated place can be outside the line, and then only the whole line has the word.
        if not runs:
            return [(box[0], box[2])]
        # A read of nearly the whole line costs as much as the read of all of it.
        return [(box[0], box[2])] if sum(b - a for a, b in runs) >= NEARLY * (box[2] - box[0]) else [tuple(run) for run in runs]
    for k in sorted({near for k in numbers for near in (k - 1, k, k + 1) if 0 <= near < len(words)}):
        if runs and runs[-1][1] == k - 1:
            runs[-1][1] = k
        else:
            runs.append([k, k])
    out = []
    for a, b in runs:
        left, right = words[a].box[0], max(wd.box[0] + wd.box[2] for wd in words[a:b + 1])
        # The part ends inside the gap, so that no ink of the next word gives a false letter.
        x0 = box[0] if a == 0 else left - min(PAD * ln.box[3], GAP_PART * max(0, left - words[a - 1].box[0] - words[a - 1].box[2]))
        x1 = box[2] if b == len(words) - 1 else right + min(PAD * ln.box[3], GAP_PART * max(0, words[b + 1].box[0] - right))
        x0, x1 = max(box[0], int(x0)), min(box[2], int(x1))
        if x1 > x0:
            out.append((x0, x1))
    return out


def _read_line(readers, image, ln, numbers, known):
    # Gives the better or the same form of each word of numbers by its index, and the words of another script.
    from calibre_plugins.pdf_ocr.engines.tesseract.foreign_marks import word_marks
    x, y, w, h = ln.box
    box = (max(0, int(x - PAD * h)), max(0, int(y - PAD * h)), min(image.width, int(x + w + PAD * h)), min(image.height, int(y + h + PAD * h)))
    # An OCR layer can have a line outside the page.
    if box[2] <= box[0] or box[3] <= box[1]:
        return {}, []
    parts = _parts(ln, numbers, box)
    whole = parts == [(box[0], box[2])]
    latin = [word for x0, x1 in parts for word in readers.line('latin', image, (x0, box[1], x1, box[3]))]
    others = []
    if any(unsure(ln.words[k], latin) for k in numbers):
        def scripts(parts):
            for model in SCRIPTS:
                words = [word for x0, x1 in parts for word in readers.line(model, image, (x0, box[1], x1, box[3]))]
                found = script_words(ln, numbers, latin, words, model, known)
                others.append((sum(conf * len(text) for _, text, conf in found), found))
        scripts(parts)
        # The words of another script can stand beside each other, so their choice needs the reads of the whole line.
        if not whole and any(found for _, found in others):
            whole, latin, others = True, readers.line('latin', image, box), []
            scripts([(box[0], box[2])])
    other = max(others, key=lambda item: item[0])[1] if others else []
    places = [(wd.box[0], wd.box[0] + wd.box[2]) for wd in ln.words]
    taken = {k for old, _, _ in other for k in old}

    def choose(latin):
        # Gives the forms of the words, and tells if a read that is not sure shows a better form.
        forms, close = {}, False
        for old, new in groups(places, [(a, b) for _, a, b, _ in latin]):
            k = old[0]
            core = word_core(ln.words[k].text)
            if len(old) == len(new) == 1 and k in numbers and k not in taken and core.isalpha():
                text, _, _, conf = latin[new[0]]
                text = without_marks(ln.words[k].text, text, known)
                good = conf >= CLOSE and text and better(core, text, max(conf, SURE)) and shown(core, text, word_marks(image, ln.words[k].box))
                forms[k] = text if good and conf >= SURE else core
                close = close or bool(good) and conf < SURE
        return forms, close
    forms, close = choose(latin)
    if close and not whole:
        # The model is surer about a word when it sees the whole line, so a part that shows another word gets a second read.
        try:
            again = choose(readers.line('latin', image, box))[0]
        except Exception:
            # The sure words of the parts are still good.
            again = {}
        for k, new in again.items():
            if forms.get(k, word_core(ln.words[k].text)) == word_core(ln.words[k].text):
                forms[k] = new
    return forms, other


def _put(ln, other):
    # Puts the words of another script into the line, and one box holds all old words of a group.
    from calibre_plugins.pdf_ocr.engines.tesseract.line_reread import split_words
    gone = set()
    for old, text, conf in other:
        first, boxes = ln.words[old[0]], [ln.words[k].box for k in old]
        x, y = min(box[0] for box in boxes), min(box[1] for box in boxes)
        right, bottom = max(box[0] + box[2] for box in boxes), max(box[1] + box[3] for box in boxes)
        first.text, first.box = text, (x, y, right - x, bottom - y)
        # A word without a confidence, such as a word of a text layer, stays without one.
        first.conf = max(first.conf, 100 * conf) if first.conf >= 0 else first.conf
        gone.update(old[1:])
    ln.words = [wd for k, wd in enumerate(ln.words) if k not in gone]
    split_words(ln)


def read(model, plugin_path, pdf_path, lang_code, log, title='foreign words'):
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr import conversion_cache, report
    from calibre_plugins.pdf_ocr.engines.tesseract.foreign_marks import change, choose
    from calibre_plugins.pdf_ocr.page.common import open_image, render, workers
    from calibre_plugins.pdf_ocr.repair.spelling import spell_fixer
    words = WORD_RE.findall(' '.join(ln.text for page in model.pages for ln in page.lines if ln.role == 'text'))
    # A book in another script has its foreign words in the Latin script, which this read does not look for.
    if 2 * sum(_in_script(w, 'LATIN') for w in words) <= len(words):
        return 0
    fixer = spell_fixer(lang_code, words, log)
    if fixer is None:
        return 0
    start = time.monotonic()
    found = candidates(model, fixer.recognized)
    if not found:
        return 0
    pages = collections.defaultdict(list)
    for page, ln, numbers in found:
        pages[page.number].append((ln, numbers))
    readers, errors = Readers(plugin_path, log), []

    def look(job):
        number, lines = job
        try:
            path = os.path.join(tmp, render(get_tools()[1], number, tmp, f'w{number}'))
            image = open_image(path)
            os.remove(path)
        except Exception as e:
            # The words of this page stay as read when its image fails.
            errors.append(e)
            return []
        out = []
        for ln, numbers in lines:
            try:
                out.append((ln, *_read_line(readers, image, ln, numbers, fixer.recognized)))
            except Exception as e:
                # One bad line must not cost the other lines of the page.
                errors.append(e)
        return out
    try:
        # Without the Latin model there is no read at all, so its error goes to the caller.
        readers.load('latin')
        with tempfile.TemporaryDirectory(prefix='pdf_ocr_words_') as tmp:
            conversion_cache.place_pdf(pdf_path, tmp)
            report.step('Reading the words of other languages', 0.93)
            with ThreadPoolExecutor(workers()) as ex:
                reads = [read for some in report.counted(ex.map(look, pages.items()), len(pages)) for read in some]
    finally:
        readers.close()
    if errors and not reads:
        raise errors[0]
    if errors:
        log.warn(f'PDF OCR: {len(errors)} pages or lines got no second read of the foreign words: {errors[0]}')
    forms, others = collections.defaultdict(list), 0
    for ln, some, _ in reads:
        for k, new in some.items():
            forms[word_core(ln.words[k].text)].append(new)
    # A page read with a high confidence is also a vote, because the new form goes to each place of the word.
    for core in (word_core(wd.text) for page in model.pages for ln in page.lines if ln.role == 'text' for wd in ln.words if wd.conf >= SURE_CONF):
        if core in forms:
            forms[core].append(core)
    best = {core: new for core, new in ((core, choose(core, some)) for core, some in forms.items()) if new}
    for ln, _, other in reads:
        if other:
            _put(ln, other)
            others += len(other)
    changed = change(model, best, 100 * SURE)
    report.note(title, f'{changed} words of {len(best)} forms and {others} words of another script changed, '
                f'after a second read of {len(reads)} lines, {time.monotonic() - start:.1f} s')
    return changed + others
