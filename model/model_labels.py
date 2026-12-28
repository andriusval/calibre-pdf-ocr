# The order of the chapter numbers and the chapter labels, which repairs the figures that OCR read as letters.

import collections
import difflib
import functools
import re
import unicodedata
from calibre_plugins.pdf_ocr.model.book_model import Word
from calibre_plugins.pdf_ocr.model.model_furniture import _roman, number_rows
from calibre_plugins.pdf_ocr.model.model_geometry import median
from calibre_plugins.pdf_ocr.page.common import CORE_RE, word_core

# A chapter number of one to three figures or letters that look like figures, with a full stop or a dash.
NUMBER_HEAD = re.compile(r'([0-9ilIjoO]{1,3})([.\-–])')
NUMBER_SHAPES = str.maketrans('ilIoO', '11100')
# The order of the chapter numbers needs this many numbers read as figures.
NUMBER_HEADS = 3
# OCR reads a number alone as one letter, as figures with a letter or as upright strokes, but not as a word.
MISREAD_NUMBER = re.compile(r'\S|(?=.*\d)\S{2,3}|[ilI|/!]{2,3}')
# A title that starts with a figure, a roman number or a chapter label has its number already.
OWN_NUMBER = re.compile(r'\W*(?:\d|[IVXLC]+\b|(?:chapter|part|book|kapitel|teil|chapitre|partie|skyrius|dalis|knyga)\b)', re.I)
# A chapter label is a roman number alone, or a number with the word for a chapter, but not a page number.
CHAPTER_LABEL = re.compile(r'\W*(?:[IVX]{1,6}|(?:\d{1,3}|[IVX]{1,6})\.?\s+(?:skyrius|dalis|knyga|chapter|part|book|kapitel|teil|chapitre|partie))\W*', re.I)
# English and other languages put the label word before the chapter number.
LABEL_FIRST = re.compile(r'\W*(?:chapter|part|book|kapitel|teil|chapitre|partie)\s+(?:\d{1,3}|[IVXLC]{1,6})\b', re.I)
# A label of the book has a short number, perhaps with an ending, and one word after it.
LABEL_WORD = re.compile(r'(\W*?)([\dIVXLOilS$]{1,5}|[\dIl$]\s[\dIOilS$]{1,2}|[IVXL]{1,5}\s[IVX]{1,3})((?:[.-]\s?[^\W\d_]{0,3})?\.?)\s+([^\W\d_]{3,})\W*')
# This step is larger than the numbers that OCR can lose between two labels.
UNREAD_STEP = 100
LABEL_SHAPES = str.maketrans('ilIoOS$', '1110055', ' ')
ORDINAL_SHAPES = str.maketrans('015', 'ois')
LABEL_PAGES = 3
_LT_ONES = ('pirm', 'antr', 'treči', 'ketvirt', 'penkt', 'šešt', 'septint', 'aštunt', 'devint')
_LT_TEENS = tuple(f'{stem}t' for stem in ('dešim', 'vienuolik', 'dvylik', 'trylik', 'keturiolik', 'penkiolik', 'šešiolik', 'septyniolik', 'aštuoniolik', 'devyniolik'))
_LT_TENS = tuple(f'{stem}dešimt' for stem in ('dvi', 'tris', 'keturias', 'penkias', 'šešias', 'septynias', 'aštuonias', 'devynias'))
# The table goes up to 99, because a printed ordinal that it does not have looks like a misread one.
_LT_ORDINALS = _LT_ONES + _LT_TEENS + tuple(stem for ten in _LT_TENS for stem in (ten, *(f'{ten} {one}' for one in _LT_ONES)))
# The ordinal words from the first one for each language, one row for each ending, such as masculine and feminine.
ORDINALS = {'lt': tuple(tuple(stem + ending for stem in _LT_ORDINALS) for ending in ('as', 'a', 'asis', 'oji'))}
ORDINALS['lit'] = ORDINALS['lt']
# A misread ordinal keeps this part of the letters of the true word, and with a number from the order a smaller part is enough.
ORDINAL_RATIO = 0.75
ORDINAL_KEPT = 0.6
# At least this part of the labels must stand in their order, so that they are chapters.
ORDERED_SHARE = 0.8
SENTENCE_MARKS = tuple('.,;:!?…')
# A label word needs this many labels to have other labels below it.
PARENT_LABELS = 2
# More labels than this on one page are a list of the chapters.
LABELS_ON_PAGE = 2
# A label inside a page has a gap of this many line steps above it.
LABEL_ABOVE = 1.7
# A number with such a word is the label of a picture or a table, not of a chapter.
FIGURE_WORD = re.compile(r'pav$|paveiksl|il$|iliustr|illustr|nuotr|foto|phot|fig|lent|tab|schem|diagr|grafik|graph|abb|afb|рис|мал$|малюн|фото|табл|rys|ryc|obr|zīm|att|joon', re.I)
# A label with a word that is not known as a chapter word has this many line steps below it too.
LABEL_BELOW = 1.4
# A title in capitals with its number before it, such as "12 THE OLD MILL".
NUMBERED_TITLE = re.compile(r'\W{0,2}(\d{1,3})[.)]?\s+(\S.*)')
# This many titles must go up in their order, because a few lines in capitals can be a list.
NUMBERED_TITLES = 5
TITLE_CAPITALS = 0.8
# A title in capitals can take this many lines.
TITLE_LINES = 3
TITLE_WORDS = 10


def label_word(text):
    # Gives the word of a chapter label such as "3-IA SAVAITĖ"; OCR can read its old-style figures as letters.
    m = LABEL_WORD.fullmatch(text.strip())
    return m.group(4).lower() if m else None


def label_words(pages):
    # A word with a number at the top of many pages is the chapter label of this book, in any language.
    found, seen = collections.Counter(), set()
    for page, lines, _ in pages:
        if lines and page.number not in seen:
            found[label_word(lines[0].text)] += 1
        seen.add(page.number)
    return frozenset(w for w, n in found.items() if w and n >= LABEL_PAGES)


@functools.lru_cache(maxsize=4096)
def _plain(text):
    # The marks of capitals and the digits of a similar shape are the usual errors in a label, as in "SESTAS" or "5E5TAS".
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower()) if not unicodedata.combining(c)).translate(ORDINAL_SHAPES)


def _likeness(a, b):
    return difflib.SequenceMatcher(None, _plain(a), _plain(b), autojunk=False).ratio()


def _same_word(word, text):
    # A lost mark is a usual misread of a capital, but another mark can make another word, such as "pirmą" for "pirma".
    return _plain(word) == _plain(text) and all(a == b or unicodedata.normalize('NFD', b) == b for a, b in zip(word, text.lower()))


@functools.lru_cache(maxsize=4096)
def _ordinal(text, rows):
    # Gives (likeness, number, row) of the ordinal that is most similar to the text, and 1 stands only for the same word.
    best, same = (0, 0, 0), difflib.SequenceMatcher(None, '', _plain(text), autojunk=False)
    for r, row in enumerate(rows):
        for n, word in enumerate(row, 1):
            if _same_word(word, text):
                return 1, n, r
            same.set_seq1(_plain(word))
            limit = max(ORDINAL_RATIO, best[0])
            # The full comparison is slow, and most lines of a book are not similar to an ordinal.
            if same.real_quick_ratio() >= limit and same.quick_ratio() >= limit and same.ratio() > best[0]:
                best = min(0.99, same.ratio()), n, r
    return best


def _ordinal_reads(book, rows):
    # Gives {label word: [(page, line, the rest of its row or None, places of the ordinal words, likeness, number, row)]}.
    reads, most, joined = collections.defaultdict(list), max(len(word.split()) for row in rows for word in row), set()
    for page in book.pages:
        shown = [ln for ln in page.lines if ln.role == 'text' and ln.words and ln.text.strip()]
        for ln, after in zip(shown, shown[1:] + [None]):
            # Two columns can have a label each in one row, so a piece belongs to one label only.
            if id(ln) in joined:
                continue
            # A wide gap can cut a label into two lines of one row.
            beside = after is not None and len(after.words) == 1 and min(ln.box[1] + ln.box[3], after.box[1] + after.box[3]) - max(ln.box[1], after.box[1]) > ln.box[3] / 2
            for rest in (None, after) if beside else (None,):
                words = [word_core(w.text) for w in ln.words + (rest.words if rest else [])]
                # An ornament can stand before the label, but a dash starts a line of dialogue.
                first = 1 if words and not words[0] and not re.match(r'[-–—]', ln.words[0].text) else 0
                words = words[first:]
                # A label in small letters has no end mark, so a line with one is a sentence.
                if (rest or ln).text.rstrip()[-1:] in SENTENCE_MARKS and not (rest or ln).words[-1].text.isupper():
                    continue
                if not 2 <= len(words) <= most + 1 or not words[0][:1].isupper() and not words[0][:1].isdigit():
                    continue
                # The label word stands after the ordinal in some languages and before it in others.
                for places, label in ((range(len(words) - 1), words[-1]), (range(1, len(words)), words[0])):
                    if not label.isalpha() or len(label) < 3:
                        continue
                    found = _ordinal(' '.join(words[k] for k in places), rows)
                    if found[0] >= ORDINAL_RATIO:
                        joined.add(id(rest))
                        reads[label.lower()].append((page, ln, rest, range(places[0] + first, places[-1] + first + 1), *found))
                        break
    return reads


def label_number(text, lang):
    # Gives (label word, number) of a heading that is only a label, such as "Second scene", "ACT IV" or "3 dalis", or None.
    words = [core for core in map(word_core, text.split()) if core]
    # A speck beside a label reads as one small letter.
    while len(words) > 2 and len(words[-1]) == 1 and words[-1].islower():
        words.pop()
    if len(words) < 2:
        return None
    for label, rest in ((words[-1], words[:-1]), (words[0], words[1:])):
        if len(label) < 3 or not label.isalpha():
            continue
        number = (int(rest[0]) if rest[0].isdecimal() else _roman(rest[0]) if rest[0].isupper() else 0) if len(rest) == 1 else 0
        rows = ORDINALS.get(re.split(r'[+_-]', (lang or '').lower())[0])
        if not number and rows and len(rest) <= 2:
            likeness, value, _ = _ordinal(' '.join(rest), rows)
            number = value if likeness >= ORDINAL_RATIO else 0
        if number:
            return label.lower(), number
    return None


def restarted_labels(labels):
    # Gives the words whose numbers start again near 1, unlike the names of kings and the days of a diary.
    numbers = collections.defaultdict(list)
    for word, number in labels:
        numbers[word].append(number)
    again = {word: [b for a, b in zip(own, own[1:]) if b <= a] for word, own in numbers.items()}
    return {word for word, starts in again.items() if len(numbers[word]) >= LABEL_PAGES and starts
            and sum(b <= 2 for b in starts) >= ORDERED_SHARE * len(starts)}


def nested_labels(book):
    # Labels that start again below each label of another word, such as the scenes of the acts, go one level below it.
    lines, found, tops, seen = book.lines_by_page(), collections.defaultdict(list), set(), set()
    for k, b in enumerate(book.blocks):
        if b.kind == 'section_header' and b.lines:
            # An act and its first scene can be the lines of one heading, and then the first line gives its level.
            for j, (n, i, *_) in enumerate(b.lines):
                label = label_number(lines[n][i].text, book.lang)
                if label:
                    found[label[0]].append(((k, j), label[1], b))
            # The title of a part can stand above its first chapter.
            if b.lines[0][0] not in seen:
                tops.add(id(b))
        elif b.kind != 'page_anchor':
            seen.update(n for n, *_ in b.lines)
    changed = 0
    again = restarted_labels([(word, number) for word, own in found.items() for _, number, _ in own])
    for word, own in found.items():
        if word not in again:
            continue
        restarts = [(a[0], b[0]) for a, b in zip(own, own[1:]) if b[1] <= a[1]]
        above = [other for name, other in found.items() if name != word and PARENT_LABELS <= len(other) < len(own) and other[0][0] < own[0][0]
                 and sum(any(a < o[0] < b for o in other) for a, b in restarts) >= ORDERED_SHARE * len(restarts)]
        if not above:
            continue
        heads = [b for place, _, b in own if place[1] == 0]
        # The chapters of the parts of a novel keep their page breaks, but the scenes of a play start inside the pages.
        paged = 2 * sum(id(b) in tops for b in heads) > len(heads)
        for b in heads:
            changed += b.level != 2
            b.level, b.in_part = 2, paged
        # The labels above them are the chapters, also when their type is small.
        for other in above:
            for place, _, b in other:
                if place[1] == 0:
                    b.level = 1
    return changed


def _in_capitals(word):
    # One misread letter in a word in capitals, such as "l" for "I", does not change its type.
    return 2 * sum(map(str.isupper, word)) > sum(map(str.isalpha, word)) and len(word) > 1


def _misread(old, new):
    # The order of the labels gives the ordinal, but each word must be similar to it.
    if len(old) != len(new) or any(_likeness(a, b) < ORDINAL_KEPT for a, b in zip(old, new)):
        return False
    # In small letters a similar word can be a right one, such as "ketvirtis", so there only the marks and the digits change.
    return all(_plain(a) == _plain(b) or _in_capitals(a) or any(map(str.isdigit, a)) for a, b in zip(old, new))


def ordinal_labels(book):
    # Gives the ids of the labels such as "TREČIAS SKYRIUS" that start a chapter, and the count of the repaired labels.
    rows = ORDINALS.get(re.split(r'[+_-]', (book.lang or '').lower())[0])
    ids, changed = set(), 0
    for label, found in _ordinal_reads(book, rows).items() if rows else ():
        exact = [item for item in found if item[4] == 1]
        # One phrase can repeat as a short line, but the labels of chapters have different numbers.
        if len({item[5] for item in exact}) < LABEL_PAGES:
            continue
        numbers = _ordered([item[5] for item in found], [item[0].number for item in found], found)
        usual = collections.Counter(item[6] for item in exact).most_common(1)[0][0]
        # The head of each page can repeat the label, and a misread head can stay in the text, so no label is sure then.
        repeated = any(label in map(str.lower, re.findall(r'[^\W\d_]+', ln.text)) for page in book.pages for ln in page.lines if ln.role == 'running_head')
        # Labels that go back and forth are a device of the story, and their type and place decide about them as before.
        ordered = len(numbers) >= ORDERED_SHARE * len(found)
        on_page = collections.Counter(item[0].number for item in found)
        for k, (page, ln, rest, places, likeness, number, row) in enumerate(found):
            if likeness < 1:
                number, row = numbers.get(k), usual
                old = [word_core(w.text) for w in (ln.words + (rest.words if rest else []))[places[0]:places[-1] + 1]]
                if not number or not _misread(old, rows[row][number - 1].split()):
                    continue
            if rest:
                _join_row(ln, rest)
            changed += _put_ordinal(ln, places, rows[row][number - 1]) or bool(rest)
            if k in numbers and ordered and not repeated and on_page[page.number] <= LABELS_ON_PAGE and _starts_part(book, page, ln):
                ids.add(id(ln))
    return frozenset(ids), changed


def _numbered_label(text):
    # Gives (label word, number, whether the word is a known chapter word) of a line that is only a label, or None.
    text = text.strip()
    if text[-1:] in ',;:!?…' or len(text.split()) > 3:
        return None
    m = LABEL_WORD.fullmatch(text)
    if m:
        digits = m.group(2).translate(LABEL_SHAPES)
        number = _roman(re.sub(r'\s', '', m.group(2))) or (int(digits) if digits.isdigit() and any(map(str.isdigit, m.group(2))) else None)
        return (m.group(4).lower(), number, CHAPTER_LABEL.fullmatch(text.replace(m.group(2), re.sub(r'\s', '', m.group(2)), 1)) is not None) if number and number < 1000 else None
    m = LABEL_FIRST.match(text)
    if not m or re.search(r'\w', text[m.end():]):
        return None
    word, number = m.group(0).split()[-2:]
    number = int(number) if number.isdigit() else _roman(number)
    return (re.sub(r'\W', '', word).lower(), number, True) if number else None


def _looks_like_head(page, before, ln):
    # A running head stands beside the page number or inside a sentence that goes on from the page before.
    middle = ln.box[1] + ln.box[3] / 2
    if any(o.role == 'page_number' and o.box[1] <= middle <= o.box[1] + o.box[3] for o in page.lines):
        return True
    below = min((o for o in page.lines if o.role == 'text' and o is not ln and o.text.strip() and o.box[1] > middle), key=lambda o: o.box[1], default=None)
    last = max((o for o in before.lines if o.role == 'text' and o.text.strip()), key=lambda o: o.box[1], default=None) if before else None
    return below is not None and below.text.strip()[:1].islower() or last is not None and (last.text.rstrip()[-1:].isalpha() or last.text.rstrip()[-1:] in ',;-')


def _restore_labels(book):
    # Short chapters have their labels on near pages, and these look like a running head, but a head repeats its number.
    reads = collections.defaultdict(list)
    for before, page in zip([None] + book.pages, book.pages):
        for ln in page.lines:
            label = _numbered_label(ln.text) if ln.role in ('text', 'running_head') else None
            if label and label[2]:
                reads[label[0]].append((ln, label[1], page.number, _looks_like_head(page, before, ln)))
    for found in reads.values():
        # The printed contents repeat the labels, but they are no head.
        on_page = collections.Counter(page for _, _, page, _ in found)
        found = [(ln, number, head) for ln, number, page, head in found if on_page[page] <= LABELS_ON_PAGE]
        if (len(found) >= LABEL_PAGES and len({number for _, number, _ in found}) >= ORDERED_SHARE * len(found)
                and 2 * sum(head for _, _, head in found) < len(found)):
            for ln, _, _ in found:
                ln.role = 'text'


def numbered_titles(book):
    # Gives {id of the first line: ids of its next lines} of the titles such as "12 THE OLD MILL", when their numbers go up.
    found = []
    for page in book.pages:
        lines = sorted((o for o in page.lines if o.role == 'text' and o.text.strip()), key=lambda o: o.box[1])
        for k, ln in enumerate(lines):
            m = NUMBERED_TITLE.fullmatch(ln.text.strip())
            if not m or (_numbered_label(ln.text) or (0, 0, False))[2]:
                continue
            more, small = [], not _capitals(m[2])
            for a, b in () if small else zip(lines[k:], lines[k + 1:k + TITLE_LINES]):
                if not _capitals(b.text) or NUMBERED_TITLE.fullmatch(b.text.strip()) or not 0 < b.box[1] - a.box[1] < LABEL_ABOVE * a.box[3]:
                    break
                more.append(id(b))
            clear = _starts_part(book, page, ln)
            if not small or clear and len(m[2].split()) <= TITLE_WORDS and m[2][-1:] not in SENTENCE_MARKS:
                found.append((page, ln, int(m[1]), more, clear and not small, small))
    clear = [item for item in found if item[4]]
    numbers = _ordered([item[2] for item in clear], [0] * len(clear), clear)
    if len(numbers) < max(NUMBERED_TITLES, ORDERED_SHARE * len(clear)):
        return {}
    titles, last = [], None
    for k, item in enumerate(found):
        if item[4]:
            last = item[2]
            titles.append(item)
            continue
        after = next((o[2] for o in found[k + 1:] if o[4]), 0)
        # A title without a gap above it needs a number between its neighbours, and one in small letters must be the only lost one.
        if last is not None and last < item[2] < after and (not item[5] or after - last == 2):
            titles.append(item)
    return {id(item[1]): item[3] for item in titles}


def _capitals(text):
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 3 and sum(map(str.isupper, letters)) >= TITLE_CAPITALS * len(letters)


def numbered_labels(book):
    # Gives the ids and the words of the labels such as "12 skyrius" in the type of the text, when their numbers go up.
    _restore_labels(book)
    reads = collections.defaultdict(list)
    for page in book.pages:
        for ln in page.lines:
            label = _numbered_label(ln.text) if ln.role == 'text' else None
            if label and (label[2] or not FIGURE_WORD.match(label[0])):
                reads[label[0]].append((page, ln, label[1], label[2]))
    ids, words = set(), set()
    for word, found in reads.items():
        # The printed contents list the labels of the chapters once more, and they are no sign against the labels in the text.
        on_page = collections.Counter(item[0].number for item in found)
        alone = {item[2] for item in found if on_page[item[0].number] <= LABELS_ON_PAGE}
        found = [item for item in found if on_page[item[0].number] <= LABELS_ON_PAGE or item[2] not in alone]
        # Another word with a number on each page can be a page number, but short chapters can have one page each.
        places = [0 if item[3] else item[0].number for item in found]
        numbers = _ordered([item[2] for item in found], places, found) if len(found) >= LABEL_PAGES else {}
        on_page = collections.Counter(item[0].number for item in found)
        good = [k for k in numbers if on_page[found[k][0].number] <= LABELS_ON_PAGE and _starts_part(book, *found[k][:2], 0 if found[k][3] else LABEL_BELOW)]
        # A number with a word can end a paragraph a few times, but nearly all labels of chapters stand apart and in their order.
        if len({numbers[k] for k in good}) < LABEL_PAGES or len(good) < ORDERED_SHARE * len(found):
            continue
        if any(word in map(str.lower, re.findall(r'[^\W\d_]+', ln.text)) for page in book.pages for ln in page.lines if ln.role == 'running_head'):
            continue
        ids.update(id(found[k][1]) for k in good)
        # A misread number can repeat the next one, but a known chapter word alone between two gaps is still a chapter.
        ids.update(id(item[1]) for item in found if item[3] and on_page[item[0].number] <= LABELS_ON_PAGE and _starts_part(book, *item[:2], LABEL_BELOW))
        words.add(word)
    return frozenset(ids), frozenset(words)


def _join_row(ln, rest):
    ln.words = ln.words + rest.words
    ln.text = ' '.join(w.text for w in ln.words)
    x, y = min(ln.box[0], rest.box[0]), min(ln.box[1], rest.box[1])
    ln.box = (x, y, max(ln.box[0] + ln.box[2], rest.box[0] + rest.box[2]) - x, max(ln.box[1] + ln.box[3], rest.box[1] + rest.box[3]) - y)
    rest.role = 'marks'


def _put_ordinal(ln, places, ordinal):
    # Each word keeps its marks and its capitals.
    changed, new = False, ordinal.split()
    if len(new) != len(places):
        return False
    for k, text in zip(places, new):
        lead, core, tail = CORE_RE.match(ln.words[k].text).groups()
        text = text.upper() if _in_capitals(core) else text.capitalize() if core[:1].isupper() else text
        if text != core:
            ln.words[k].text, changed = lead + text + tail, True
    if changed:
        ln.text = ' '.join(w.text for w in ln.words)
    return changed


def _starts_part(book, page, ln, below=0):
    # A chapter label is the first line of its page or has a gap above it, unlike a short last line of a paragraph.
    lines = sorted((o for o in page.lines if o.role == 'text' and o.text.strip()), key=lambda o: o.box[1])
    k = next(k for k, o in enumerate(lines) if o is ln)
    steps = [b.box[1] - a.box[1] for a, b in zip(lines, lines[1:]) if b.box[1] - a.box[1] > ln.box[3] / 2]
    if below and k + 1 < len(lines) and lines[k + 1].box[1] - ln.box[1] < below * median(steps, 0):
        return False
    return k == 0 or ln.box[1] - lines[k - 1].box[1] >= LABEL_ABOVE * median(steps, 0)


def number_order(book):
    # Old-style figures of chapter numbers can read as letters, so the order of the chapters gives the number.
    lines = book.lines_by_page()
    found = []
    for b in book.blocks:
        if b.kind != 'section_header' or b.level != 1 or not b.lines:
            continue
        n, i = b.lines[0][:2]
        ln = lines[n][i]
        m = ln.words and NUMBER_HEAD.fullmatch(ln.words[0].text)
        if m and len(ln.words) > 1:
            found.append([ln, m.group(1), m.group(2)])
    numbers = [int(t) for _, t, _ in found if t.isdigit()]
    if len(numbers) < NUMBER_HEADS:
        return 0
    seps = collections.Counter(s for _, t, s in found if t.isdigit())
    main = seps.most_common(1)[0][0]
    values = [int(t) if t.isdigit() else None for _, t, _ in found]
    changed = 0
    for k, (ln, token, sep) in enumerate(found):
        value = values[k]
        if value is None:
            before = next((v for v in reversed(values[:k]) if v is not None), None)
            after = next((v for v in values[k + 1:] if v is not None), None)
            guess = token.translate(NUMBER_SHAPES)
            guess = int(guess) if guess.isdigit() else None
            if before is not None and after is not None and after - before == 2:
                value = before + 1
            elif guess is not None and (before is None or guess == before + 1) and (after is None or guess < after):
                value = guess
            if value is None:
                continue
            values[k] = value
        if str(value) != token or sep != main:
            ln.words[0].text = f'{value}{main}'
            ln.text = ' '.join(w.text for w in ln.words)
            changed += 1
    return changed


def title_numbers(book):
    # A chapter number above a title can be lost or misread, and the numbers of the chapters before and after give it.
    lines, pages = book.lines_by_page(), {p.number: p for p in book.pages}
    heads = [[lines[ln[0]][ln[1]] for ln in b.lines] for b in book.blocks if b.kind == 'section_header' and b.level == 1 and b.lines]
    places = [b.lines[0][0] for b in book.blocks if b.kind == 'section_header' and b.level == 1 and b.lines]
    reads = [re.fullmatch(r'\W*(\d{1,3})\W*', head[0].text.strip()) if len(head) > 1 else None for head in heads]
    values = [int(m.group(1)) if m else -UNREAD_STEP * (k + 1) for k, m in enumerate(reads)]
    numbers = _ordered(values, places, heads)
    sure = [k for k in numbers if reads[k] and values[k] == numbers[k]]
    if len(sure) < NUMBER_HEADS:
        return 0
    # The numbers of the book can have a mark, such as a full stop, and a number from the order gets the same mark.
    shown = collections.Counter(re.sub(r'\d+', '#', heads[k][0].text.strip()) for k in sure).most_common(1)[0][0]
    top = median([heads[k][0].box[1] / pages[places[k]].height for k in sure])
    title_top = median([heads[k][1].box[1] / pages[places[k]].height for k in sure])
    changed = 0
    for k, number in numbers.items():
        if values[k] == number:
            continue
        first, page = heads[k][0], pages[places[k]]
        near, text = first.box[3] / page.height / 2, shown.replace('#', str(number))
        if len(heads[k]) > 1 and MISREAD_NUMBER.fullmatch(first.text.strip()) and abs(first.box[1] / page.height - top) <= near:
            first.words[:] = [Word(text, first.box, first.words[0].style if first.words else '')]
        elif not OWN_NUMBER.match(first.text) and abs(first.box[1] / page.height - title_top) <= near and title_top - top > near:
            # The title stands as low as the titles under a number, so the page has a number above it.
            first.words.insert(0, Word(text, None, first.words[0].style if first.words else ''))
        else:
            continue
        first.text = ' '.join(w.text for w in first.words)
        changed += 1
    return changed


def _ordered(values, places, items):
    # Gives {index: number} for the numbers that go up in their order, and for those between two sure numbers when none is lost there.
    numbers = {}
    for row in number_rows([(v, n, item) for v, n, item in zip(values, places, items)]):
        numbers.update((k, values[k]) for k in row)
        for a, b in zip(row, row[1:]):
            if b - a == values[b] - values[a]:
                numbers.update((k, values[a] + k - a) for k in range(a + 1, b))
    return numbers


def label_order(book, labels):
    # The numbers of the labels go up by one, so the order shows which old-style figures OCR read as letters, as in "$I-A" for "51-A".
    lines, words = book.lines_by_page(), collections.defaultdict(list)
    for b in book.blocks:
        if b.kind == 'section_header' and b.lines:
            n, i = b.lines[0][:2]
            ln = lines[n][i]
            if ln.words and label_word(ln.text) in labels:
                # Parts and chapters have their own numbers, so each label word has its own order.
                words[label_word(ln.text)].append((n, ln, LABEL_WORD.fullmatch(ln.text.strip())))
    return sum(_order_labels(found) for found in words.values())


def _order_labels(found):
    # Labels with Roman numbers have no figures, and their letters stay.
    if sum(any(c.isdigit() for c in m.group(2)) for _, _, m in found) * 2 < len(found):
        return 0
    values = [m.group(2).translate(LABEL_SHAPES) for _, _, m in found]
    # A number that falls from label to label joins no row, so a label that nobody can read takes its number only from its neighbours.
    values = [int(v) if v.isdigit() and int(v) else -UNREAD_STEP * (k + 1) for k, v in enumerate(values)]
    numbers = _ordered(values, [n for n, _, _ in found], found)
    changed = 0
    for k, number in numbers.items():
        _, ln, m = found[k]
        place = next((j for j, w in enumerate(ln.words) if m.group(4) in w.text), 0)
        if m.group(2) == str(number) or not place:
            continue
        # A Roman number can stand before the first figure of another part, so a label without figures needs both neighbours.
        beside = [numbers.get(j) == number + j - k for j in (k - 1, k + 1) if 0 <= j < len(found)]
        if not any(c.isdigit() for c in m.group(2)) and not all(beside):
            continue
        # A space inside the number, as in "I 3-A", makes two words, so the first word takes the whole number.
        ln.words[0].text = f'{m.group(1)}{number}{"".join(m.group(3).split())}'
        ln.words[1:place] = []
        ln.text = ' '.join(w.text for w in ln.words)
        changed += 1
    return changed
