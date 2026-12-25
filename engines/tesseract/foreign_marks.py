# The marks of other languages in names and quotes, such as "ö" and "ł", which the model of the book language cannot read.

import collections
import os
import shutil
import tempfile
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr import report
from calibre_plugins.pdf_ocr.page.common import CORE_RE, DPI, MAX_PAGE_PIXELS, WORD_RE, word_core

# German has the diaeresis, Polish the acute on consonants and the stroke, and French the acute and the grave on vowels.
READERS = {'deu': ('diaeresis',), 'pol': ('acute', 'stroke'), 'fra': ('acute', 'grave', 'diaeresis')}
MARKS = {chr(0x308): 'diaeresis', chr(0x301): 'acute', chr(0x300): 'grave'}
STROKES = {'ł': 'l', 'Ł': 'L'}
MIN_LETTERS = 3
# A name has the same letters at each place, so a few of its places are enough.
PLACES = 3
# The band of the marks, as parts of the word height above and below the top of the word.
BAND_ABOVE, BAND_BELOW = 0.3, 0.45
MIN_POINTS = 4
# The paper and the ink of a word differ by at least this many gray levels.
MIN_CONTRAST = 60
MAX_MARK = 0.4
# An acute rises to the right and a grave falls, but a dot, a caron and a macron have no slope.
SLANT = 0.65
# A smaller part than this is a piece of a broken mark, as parts of the word height.
MIN_SLANTED = 0.18
# The two dots of a diaeresis have about the same size and height, and stand near each other.
DOT_CHANGE, DOT_GAP = 1.7, 3
# A dot is about as wide as it is high, but a macron and a quote mark are not.
MAX_DOT_SHAPE = 1.6
# A stroke goes through the letter, so the ink above shows nothing, and only a sure read of a name counts.
STROKE_CONF = 70
# The place of a letter comes from the usual widths of the letters, so a mark can be this many letters away.
PLACE_ERROR = 1.2
# A dot under an acute has almost the same place, but the dot of the next letter does not.
STACKED, STACKED_PAIR = 0.3, 0.6
NARROW, WIDE = 'fijlrtIJ', 'mwMW'
DOTTED = 'ijįėĖżŻ'
# A caron and a macron are wide marks without a slope.
WIDE_MARKS = (chr(0x30c), chr(0x304))
VOWELS = set('aeiouy')
# A letter with one of these marks is read already: the diaeresis, the acute, the grave, the double acute, the tilde and the circumflex.
READ_MARKS = {chr(0x308), chr(0x301), chr(0x300), chr(0x30b), chr(0x303), chr(0x302)}
# The French model reads an unknown vowel as an "e" too often.
SWAP_READERS = ('deu', 'pol')
PAD = 0.3
# Two forms of one name have the same start and a short ending.
MIN_STEM, MAX_ENDING = 4, 3
# The image of a word has this much room on each side, because a mark at the edge can be cut.
SIDE = 0.2
# Tesseract loads its model at each start, so one run reads this many words.
IMAGES = 40


def plain(text):
    return ''.join(STROKES.get(c, unicodedata.normalize('NFD', c)[0]) for c in text)


def mark(letter):
    return 'stroke' if letter in STROKES else MARKS.get(unicodedata.normalize('NFD', letter)[1:])


def _parts(ink):
    # Gives the point lists of the parts of the ink, from the set of its points.
    while ink:
        part, k = [ink.pop()], 0
        while k < len(part):
            x, y = part[k]
            k += 1
            near = ink.intersection((x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1))
            ink -= near
            part += near
        yield part


def _slope(part):
    # The correlation of the two places of the points; an image counts its rows from the top.
    n = len(part)
    mx, my = sum(x for x, _ in part) / n, sum(y for _, y in part) / n
    xx, yy = sum((x - mx) ** 2 for x, _ in part), sum((y - my) ** 2 for _, y in part)
    return -sum((x - mx) * (y - my) for x, y in part) / (xx * yy) ** 0.5 if xx and yy else 0


def _dot(part, width, height):
    return max(width, height) <= MAX_DOT_SHAPE * min(width, height) and abs(_slope(part)) < SLANT


def marks_above(rows, height):
    # Gives (kind, middle) of each mark that stands free above the letters, from the gray rows of the band of a word.
    levels = b''.join(rows)
    if not levels or max(levels) - min(levels) < MIN_CONTRAST:
        return []
    limit = (max(levels) + min(levels)) / 2
    found = []
    for part in _parts({(x, y) for y, row in enumerate(rows) for x, v in enumerate(row) if v < limit}):
        xs, ys = [x for x, _ in part], [y for _, y in part]
        # Ink at the edge of the band is a letter or a part of another line or word.
        inside = min(ys) > 0 and max(ys) < len(rows) - 1 and min(xs) > 0 and max(xs) < len(rows[0]) - 1
        if len(part) >= MIN_POINTS and inside and max(max(xs) - min(xs), max(ys) - min(ys)) < MAX_MARK * height:
            found.append((min(xs), max(xs) + 1, min(ys), max(ys) + 1, part))
    found.sort(key=lambda b: b[0])
    out, k = [], 0
    while k < len(found):
        left, right, top, bottom, part = found[k]
        k += 1
        if k < len(found):
            left2, right2, top2, bottom2, part2 = found[k]
            size = max(right - left, right2 - left2)
            if (_dot(part, right - left, bottom - top) and _dot(part2, right2 - left2, bottom2 - top2) and max(len(part), len(part2)) <= DOT_CHANGE * min(len(part), len(part2)) and 0 < left2 - right <= DOT_GAP * size / 2
                    and min(bottom, bottom2) - max(top, top2) > (bottom - top) / 2):
                out.append(('diaeresis', (left + right2) / 2))
                k += 1
                continue
        slope = _slope(part)
        if abs(slope) >= SLANT and max(right - left, bottom - top) >= MIN_SLANTED * height:
            out.append(('acute' if slope > 0 else 'grave', (left + right) / 2))
        elif _dot(part, right - left, bottom - top):
            out.append(('dot', (left + right) / 2))
        elif max(right - left, bottom - top) >= MIN_SLANTED * height:
            out.append(('wide', (left + right) / 2))
    return out


def places(text):
    # Gives the middle of each letter of a word as a part of the word width, and the width of a usual letter.
    widths = [0.5 if c in NARROW else 1.5 if c in WIDE else 1.3 if c.isupper() else 1 for c in plain(text)]
    total, out, start = sum(widths), [], 0
    for w in widths:
        out.append((start + w / 2) / total)
        start += w
    return out, 1 / total


def _two_dots(old, k, marks):
    # The dots of two letters side by side, such as "ėj", look like a diaeresis, so the word needs two more dots.
    if not any(c in DOTTED for c in old[max(0, k - 1):k] + old[k + 1:k + 2]):
        return True
    if old[k] in DOTTED:
        return False
    dots = sum(2 if kind == 'diaeresis' else kind == 'dot' for kind, _ in marks)
    return dots >= 2 + sum(c in DOTTED for c in old[:k] + old[k + 1:])


def _own_dot(old, k, marks):
    # An "ė" with a stress mark has its dot and an acute, so it is no "é".
    if old[k] not in DOTTED:
        return False
    middles, letter = places(old)
    slanted = [place for kind, place in marks if kind in ('acute', 'grave') and abs(place - middles[k]) <= PLACE_ERROR * letter]
    # The dots of "ėj" look like one diaeresis, whose middle is farther from the acute.
    near = {'dot': STACKED, 'diaeresis': STACKED_PAIR if any(c in DOTTED for c in old[max(0, k - 1):k] + old[k + 1:k + 2]) else 0}
    return any(kind in near and abs(place - other) <= near[kind] * letter for kind, place in marks for other in slanted)


def _wide(letter):
    return unicodedata.normalize('NFD', letter)[1:] in WIDE_MARKS


def _own_mark(old, k, marks):
    # An acute beside a letter with a caron, as in "áč", is not its mark when the ink shows the caron too.
    kinds = [kind for kind, _ in marks]
    return _wide(old[k]) and kinds.count('wide') >= sum(map(_wide, old))


def _is_read(letter):
    return bool(READ_MARKS.intersection(unicodedata.normalize('NFD', letter)[1:]))


def _changes(old, new, lang):
    # Gives the number of letters that differ without their marks, or None when the two words differ too much.
    count = 0
    for a, b in zip(old.lower(), new.lower()):
        if plain(a) != plain(b):
            # OCR reads an unknown vowel as a vowel with a mark that it knows, such as "ė" for "ö".
            if lang not in SWAP_READERS or a.isascii() or _is_read(a) or not {plain(a), plain(b)} <= VOWELS or mark(b) is None:
                return None
            count += 1
    return count if len(old) == len(new) else None


def merge(old, reads, marks):
    # Gives the word with the marks of the reads (language, text, confidence) that the ink also shows; marks are (kind, part of the width).
    middles, letter = places(old)
    out = list(old)
    # Each mark that the word has already explains one mark of the ink.
    shown_kinds, own_kinds = [kind for kind, _ in marks], [mark(c) for c in old]
    fits = [(-count, conf, lang, text) for lang, text, conf in reads for count in [_changes(old, text, lang)] if count is not None]
    # The read with the same letters comes last, and then the surest one, because the last read decides.
    for _, conf, lang, text in sorted(fits):
        seen, strokes, other = {}, [], False
        for k, new in enumerate(text):
            kind = mark(new)
            if new.lower() == old[k].lower() or _is_read(old[k]):
                continue
            if kind == 'stroke':
                strokes.append(k)
            elif (kind in READERS[lang] and shown_kinds.count(kind) > own_kinds.count(kind) and any(kind == shown and abs(place - middles[k]) <= PLACE_ERROR * letter for shown, place in marks)
                  and not _own_mark(old, k, marks) and (_two_dots(old, k, marks) if kind == 'diaeresis' else not _own_dot(old, k, marks))):
                seen[k] = new
            else:
                other = True
        # A read with a wrong mark can have a wrong stroke too.
        if old[0].isupper() and conf >= STROKE_CONF and not other:
            seen.update((k, text[k]) for k in strokes)
        for k, new in seen.items():
            out[k] = new.upper() if old[k].isupper() else new.lower()
    return ''.join(out)


def readers(word, marks, own):
    # Gives the languages whose model can read the marks above a word, or a stroke that can be in a name.
    return [lang for lang, kinds in READERS.items() if lang != own and (
        any(kind in kinds for kind, _ in marks) or 'stroke' in kinds and word[0].isupper() and 'l' in word.lower())]


def word_marks(image, box):
    # Gives (kind, part of the word width) of each mark above a word of a page image.
    x, y, w, h = box
    left, right = max(0, int(x - SIDE * h)), min(image.width, int(x + w + SIDE * h))
    top, bottom = max(0, int(y - BAND_ABOVE * h)), min(image.height, int(y + BAND_BELOW * h))
    data, width = image.crop((left, top, right, bottom)).tobytes(), right - left
    above = marks_above([data[k:k + width] for k in range(0, len(data), width)], h)
    return [(kind, (left + middle - x) / w) for kind, middle in above]


def _look(found, own, tmp, errors):
    # Gives the marks above each word, or None after a failure, and saves the images of the words for the readers of {language: [index]}.
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr.page.common import open_image, render, workers
    pages, marks, chosen = {}, [None] * len(found), collections.defaultdict(list)
    for n, (_, page, _) in enumerate(found):
        pages.setdefault(page.number, (page, []))[1].append(n)

    def look(job):
        page, numbers = job
        try:
            path = os.path.join(tmp, render(get_tools()[1], page.number, tmp, f'f{page.number}'))
            image = open_image(path)
            os.remove(path)
            for n in numbers:
                core, _, (x, y, w, h) = found[n]
                above = word_marks(image, (x, y, w, h))
                if readers(core, above, own):
                    edge = PAD * h
                    area = (max(0, int(x - edge)), max(0, int(y - edge)), min(image.width, int(x + w + edge)), min(image.height, int(y + h + edge)))
                    image.crop(area).save(os.path.join(tmp, f'w{n}.pgm'))
                marks[n] = above
        except Exception as e:
            # The words of this page keep their letters when its image fails.
            errors.append(e)
    report.step('Checking the marks of foreign names', 0.93)
    with ThreadPoolExecutor(workers()) as ex:
        list(report.counted(ex.map(look, pages.values()), len(pages)))
    for n, (core, *_) in enumerate(found):
        for lang in readers(core, marks[n], own) if marks[n] is not None else ():
            chosen[lang].append(n)
    return marks, chosen


def _read_words(numbers, tess, tessdata, lang, tmp):
    # Gives {index: (text, confidence)} for the word images that one model reads as one word.
    from calibre_plugins.pdf_ocr.engines.tesseract.page_ocr import parse_words, tsv_list
    from calibre_plugins.pdf_ocr.page.common import workers
    folder = None
    if tessdata:
        # The model folder can have a non-ASCII path, so Tesseract gets a copy.
        folder = 'tess_' + lang
        os.makedirs(os.path.join(tmp, folder))
        shutil.copyfile(os.path.join(tessdata, lang + '.traineddata'), os.path.join(tmp, folder, lang + '.traineddata'))

    def run(part):
        # Mode 8 reads the image as one word.
        return zip(part, tsv_list(tess, folder, lang, [f'w{n}.pgm' for n in part], 8, tmp))
    out = {}
    with ThreadPoolExecutor(workers()) as ex:
        for part in ex.map(run, [numbers[k:k + IMAGES] for k in range(0, len(numbers), IMAGES)]):
            for n, raw in part:
                words = parse_words(raw) if raw is not None else ()
                if len(words) == 1:
                    out[n] = word_core(words[0][5]), words[0][4]
    return out


def candidates(model, known):
    # Gives {word: its first places (page, box)} for the words that the dictionary does not have.
    out = collections.defaultdict(list)
    for page in model.pages:
        # The boxes of a turned page are not the places in the PDF, and the image of a very large page takes too much memory.
        if page.state == 'turned' or page.dpi and page.dpi < DPI or page.width * page.height > MAX_PAGE_PIXELS:
            continue
        for ln in page.lines:
            for wd in ln.words if ln.role == 'text' else ():
                core = word_core(wd.text)
                if len(core) >= MIN_LETTERS and core.isalpha() and wd.box and not wd.script and len(out[core]) < PLACES and not known(core):
                    out[core].append((page, wd.box))
    return {core: found for core, found in out.items() if found}


def choose(old, words):
    # Gives the new form of a word when at least half of its places have it.
    form, count = max(collections.Counter(w for w in words if w != old).items(), key=lambda item: item[1], default=(None, 0))
    return form if 2 * count >= len(words) else None


def family(core, best):
    # Gives the word with the marks of another form of the same name, such as "Römerį" from "Römeris".
    for old, new in best.items():
        n = len(os.path.commonprefix((core, old)))
        if n >= MIN_STEM and max(len(core), len(old)) - n <= MAX_ENDING and old[n:] == new[n:] and core != old:
            yield new[:n] + core[n:]


def change(model, forms, conf=-1.0):
    # A sure second read raises the confidence of a word, so that later repairs do not change it again.
    count = 0
    for page in model.pages:
        for ln in page.lines:
            changed = False
            for wd in ln.words:
                lead, core, tail = CORE_RE.match(wd.text).groups()
                if core in forms:
                    # Each letter has its sign in script, and a raised letter inside the word has no safe new place.
                    end = len(lead) + len(core)
                    if wd.script[len(lead):end].strip():
                        continue
                    if wd.script:
                        wd.script = wd.script[:len(lead)] + ' ' * len(forms[core]) + wd.script[end:]
                    if wd.conf >= 0:
                        wd.conf = max(wd.conf, conf)
                    wd.text, changed = lead + forms[core] + tail, True
                    count += 1
            if changed:
                ln.text = ' '.join(wd.text for wd in ln.words)
    return count


def read(model, plugin_path, tess, pdf_path, lang_code, log, title='foreign names'):
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import tess_lang, tessdata_dir
    from calibre_plugins.pdf_ocr.repair.spelling import spell_fixer
    words = WORD_RE.findall(' '.join(ln.text for page in model.pages for ln in page.lines if ln.role == 'text'))
    # The marks belong to the Latin script, and a book in another script has its foreign names in that script.
    if 2 * sum(plain(w).isascii() for w in words) <= len(words):
        return 0
    fixer = spell_fixer(lang_code, words, log)
    if fixer is None:
        return 0
    start, count = time.monotonic(), 0
    found = [(core, page, box) for core, some in candidates(model, fixer.recognized).items() for page, box in some]
    if not found:
        return 0
    reads = [[] for _ in found]
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_foreign_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        errors = []
        marks, chosen = _look(found, tess_lang(lang_code), tmp, errors)
        if errors:
            log.warn(f'PDF OCR: no search for foreign names on {len(errors)} pages, because their images failed: {errors[0]}')
        for lang, numbers in chosen.items():
            try:
                tessdata = tessdata_dir(plugin_path, tess, lang, log, 'fast', f'Tesseract model for foreign names, {lang}')
                got = _read_words(numbers, tess, tessdata, lang, tmp)
            except Exception as e:
                # One language without its model must not stop the others.
                log.warn(f'PDF OCR: no read of the foreign names with the model {lang}: {e}')
                continue
            count += len(numbers)
            for n, (text, conf) in got.items():
                reads[n].append((lang, text, conf))
    forms = collections.defaultdict(list)
    for (core, *_), texts, above in zip(found, reads, marks):
        if above is not None:
            new = merge(core, texts, above)
            # A place with a mark that no model read tells nothing about the word.
            if new != core or all(kind in ('dot', 'wide') for kind, _ in above):
                forms[core].append(new)
    best = {core: new for core, new in ((core, choose(core, some)) for core, some in forms.items() if some) if new}
    more = collections.defaultdict(list)
    for (core, *_), above in zip(found, marks):
        if core not in best and above:
            # The read has no confidence, so a stroke, which the ink does not show, stays out.
            reads_of_name = [(lang, text, 0) for text in family(core, best) for lang in READERS]
            more[core].append(merge(core, reads_of_name, above))
    best.update((core, new) for core, new in ((core, choose(core, some)) for core, some in more.items()) if new)
    changed = change(model, best)
    report.note(title, f'{changed} words of {len(best)} forms got a mark of another language, after {count} reads of {len(found)} unknown words, '
                f'{time.monotonic() - start:.1f} s')
    return changed
