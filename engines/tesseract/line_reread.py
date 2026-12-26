# Second read of the lines with a word that the dictionary does not have, by the best model, which reads such words better.

import collections
import dataclasses
import difflib
import time
from calibre_plugins.pdf_ocr.engines.tesseract.word_reread import kept_letters
from calibre_plugins.pdf_ocr.page.common import CORE_RE, WORD_RE, word_core
from calibre_plugins.pdf_ocr.repair.word_repair import fold

# A word that the book has this many times is a name or a term, not an OCR error.
BOOK_WORD = 3
# A line with more unknown words than this part is in another language or is no text, and a second read does not help it.
MAX_UNKNOWN = 0.5
# With more unknown words than this part, the dictionary does not fit the book.
MAX_BOOK_UNKNOWN = 0.25
# Tesseract is almost always right about an unknown word, such as a name, when its confidence is at least this.
SURE_CONF = 93
# The line box grows by this part of its height on each side, so that the read sees the marks of the letters.
PAD = 0.3
MAX_LENGTH_CHANGE = 2
SHORT_WORD = 4
MIN_KEPT = 0.5
# The hyphen, the soft hyphen, the not sign that OCR reads for it, and the Unicode hyphen.
HYPHENS = '-' + chr(0xad) + chr(0xac) + chr(0x2010)


def candidates(model, known, sure_conf=SURE_CONF):
    # Gives the unknown words as lists of parts (page, line, word index), because a hyphen at a line end cuts a word into two parts.
    rows, counts = [], collections.Counter()
    for page in model.pages:
        # The boxes of a turned page are not the places in the PDF.
        if page.state == 'turned':
            continue
        lines = [ln for ln in page.lines if ln.role == 'text' and ln.words and all(wd.box and wd.text for wd in ln.words)]
        rows += [(page, ln, lines[k + 1] if k + 1 < len(lines) else None) for k, ln in enumerate(lines)]
    for _, ln, _ in rows:
        counts.update(word_core(wd.text).lower() for wd in ln.words)

    def unknown(core):
        return core.isalpha() and len(core) > 1 and counts[core.lower()] < BOOK_WORD and not known(core)

    def sure(*words):
        return all(wd.conf >= sure_conf for wd in words)

    def whole(ln, k):
        # A drop cap is outside the line box or has a sign, as a raised letter does, and a second read would lose them.
        return ln.words[k].box[0] >= ln.box[0] and not ln.words[k].script
    out, total, unknowns, second = [], 0, 0, set()
    for page, ln, below in rows:
        found = []
        strange = 0
        for k, wd in enumerate(ln.words):
            core = word_core(wd.text)
            total += core.isalpha()
            if (id(ln), k) in second:
                continue
            if k == len(ln.words) - 1 and wd.text[-1] in HYPHENS and below is not None and below.words[0].text[:1].islower():
                second.add((id(below), 0))
                rest = word_core(below.words[0].text)
                if core.isalpha() and rest.isalpha() and not known(core + rest) and not known(f'{core}-{rest}'):
                    strange += 1
                    if not sure(wd, below.words[0]) and whole(ln, k) and whole(below, 0):
                        found.append([(page, ln, k), (page, below, 0)])
            elif unknown(core):
                strange += 1
                if not sure(wd) and whole(ln, k):
                    found.append([(page, ln, k)])
        unknowns += strange
        if strange <= max(1, MAX_UNKNOWN * len(ln.words)):
            out += found
    return (out if unknowns <= MAX_BOOK_UNKNOWN * total else []), counts


def match(old, new):
    # Gives {index of an old word: list of new words} for the words of two reads of one line, also when one read joined words.
    a, b = ''.join(old), ''.join(new)
    ends, size = {0: 0}, 0
    for n, word in enumerate(new, 1):
        size += len(word)
        ends[size] = n
    places = collections.defaultdict(set)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        places[i1].add(j1)
        places[i2].add(j2)
        if tag == 'equal':
            for k in range(i1, i2 + 1):
                places[k].add(j1 + k - i1)
    out, start = {}, 0
    for k, word in enumerate(old):
        first = [j for j in places[start] if j in ends]
        start += len(word)
        last = [j for j in places[start] if j in ends]
        # A word that only the new read has can stand at the same place, and it belongs to no old word.
        if first and last and max(first) < min(last):
            out[k] = new[ends[max(first)]:ends[min(last)]]
    return out


def _similar(old, new):
    longest = max(len(old), len(new))
    return abs(len(old) - len(new)) <= MAX_LENGTH_CHANGE and kept_letters(old.lower(), new.lower()) >= MIN_KEPT * longest


def choose(parts, reads, known, counts):
    # Gives the new texts of the parts of a word, or None when the new read is no better.
    old = [CORE_RE.match(text).groups() for text in parts]
    cores = [[word_core(word) for word in read or ()] for read in reads]
    if not all(read and all(core.isalpha() for core in read) for read in cores):
        return None
    before, after = [core for _, core, _ in old], [''.join(read) for read in cores]
    if [[core] for core in before] == cores or not _similar(''.join(before), ''.join(after)):
        return None

    def good(core):
        # A lone letter can be a mark, so the dictionary alone does not make it a word.
        return counts[core.lower()] >= BOOK_WORD or len(core) > 1 and known(core)
    if len(parts) > 1:
        if any(len(read) > 1 for read in cores) or not good(''.join(after)):
            return None
    # A mark after a word can read as a lone letter, so only the first of joined words can have one letter.
    elif not all(good(core) for core in cores[0]) or any(len(core) < 2 for core in cores[0][1:]):
        return None
    place, same = 0, len(before[0]) == len(after[0])
    for n, core in enumerate(cores[0]):
        small, letter = core[:1].lower() + core[1:], before[0][place:place + 1]
        # A capital in place of a small letter is a part of the misread when the word in small letters is good too.
        if (n == 0 or same) and letter.islower() and core[:1].isupper() and good(small + ''.join(after[1:])):
            cores[0][n] = small
        place += len(core)
    out = []
    for n, ((lead, core, tail), read, words) in enumerate(zip(old, cores, reads)):
        # The marks come from the page read, but a mark that is a letter in the new read goes, as in "$ako" for "sako".
        if len(after[n]) > len(core):
            if after[n][:1].lower() != core[:1].lower():
                lead = CORE_RE.match(words[0]).group(1)
            # The hyphen of a split word must stay, because it joins the two parts.
            if after[n][-1:].lower() != core[-1:].lower() and n == len(parts) - 1:
                tail = CORE_RE.match(words[-1]).group(3)
        out.append(lead + ' '.join(read) + tail)
    return out


def foreign_mark(ln, k, new, known):
    # A new mark on a short word between two unknown words is wrong, because "del" in "Costa del Sol" is a foreign word.
    core = word_core(ln.words[k].text)
    beside = [word_core(wd.text) for wd in (*ln.words[max(0, k - 1):k], *ln.words[k + 1:k + 2])]
    return (len(core) <= SHORT_WORD and fold(core) == fold(word_core(new)) and len(beside) == 2
            and all(word.isalpha() and not known(word) for word in beside))


def split_words(ln):
    # Each word of a line needs its own box, because later steps find the place of a mark by the boxes of the words.
    words = []
    for wd in ln.words:
        texts = wd.text.split()
        x, y, w, h = wd.box
        step, start = w / max(1, len(wd.text)), 0
        for text in texts:
            box = wd.box if len(texts) == 1 else (round(x + start * step), y, round(len(text) * step), h)
            words.append(dataclasses.replace(wd, text=text, box=box))
            start += len(text) + 1
    ln.words = words
    ln.text = ' '.join(wd.text for wd in words)


def reread(model, plugin_path, tess, pdf_path, lang_code, log, sure_conf=SURE_CONF):
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import tess_lang, tessdata_dir
    from calibre_plugins.pdf_ocr.engines.tesseract.second_read import read_parts
    from calibre_plugins.pdf_ocr.repair.spelling import spell_fixer
    from calibre_plugins.pdf_ocr.repair.word_repair import script_traits
    text = ' '.join(ln.text for page in model.pages for ln in page.lines if ln.role == 'text')
    # A script without spaces gives phrases, not words, to the dictionary.
    if not script_traits(text)[1]:
        return 0
    fixer = spell_fixer(lang_code, WORD_RE.findall(text), log)
    if fixer is None:
        return 0
    known = fixer.recognized
    found, counts = candidates(model, known, sure_conf)
    if not found:
        return 0
    lang = tess_lang(lang_code)
    tessdata = tessdata_dir(plugin_path, tess, lang, log, 'best', 'Tesseract second read model')
    # The installed model of Tesseract can be the model of the page read, and then a second read gives nothing new.
    if tessdata is None:
        report.note('Tesseract unknown words', 'no second read, because the best model could not download')
        return 0
    lines = {id(ln): (page, ln) for parts in found for page, ln, _ in parts}
    start = time.monotonic()
    # Mode 7 reads the image as one line, and the words beside a word help the model.
    reads = read_parts([(page, ln.box) for page, ln in lines.values()], pdf_path, tess, tessdata, lang, 7, PAD)
    seconds = time.monotonic() - start
    reads = {key: match([wd.text for wd in ln.words], [wd[5] for wd in words or ()]) for (key, (_, ln)), words in zip(lines.items(), reads)}
    changed = 0
    for parts in found:
        new = choose([ln.words[k].text for _, ln, k in parts], [reads[id(ln)].get(k) for _, ln, k in parts], known, counts)
        if new and len(parts) == 1 and foreign_mark(*parts[0][1:], new[0], known):
            continue
        for (_, ln, k), word in zip(parts, new or ()):
            ln.words[k].text = word
        changed += bool(new)
    # The split comes after all changes, because it moves the places of the words.
    for _, ln in lines.values():
        split_words(ln)
    report.note('Tesseract unknown words', f'{changed} of {len(found)} words that the dictionary does not have changed, '
                f'after a second read of {len(lines)} lines with the best model, {seconds:.1f} s')
    return changed
