# The entries of the printed table of contents, and the title lines that they name on the pages of the book.

import collections
import difflib
import itertools
import re
import unicodedata
from calibre_plugins.pdf_ocr.model.model_geometry import BODY_WORDS, HEAD_MAX_WORDS, letters_of, median

# The page number of an entry stands at its end, after a leader, a slash or a bracket.
END_NUMBER = re.compile(r'[\s.…·_/|()\[\]–—-]+(\d{1,4})\W*$')
START_NUMBER = re.compile(r'\s*(\d{1,4})[\s.…·]+(?=[^\W\d_])')
LEADER = re.compile(r'(?:[\s.…·_/|(\[–—-]{2,}|[\s/|(\[]+)$')
# This row of dots stands before a page number, also when OCR lost the number.
DOT_ROWS = re.compile(r'[.…·_]{5}')
DOTTED_ENTRIES = 4
# An entry without a page number stands on one of the pages between its neighbours, which are mostly this near.
NEAR_PAGES = 8
# An entry can start with its number in a cycle, such as "II" or "3.", which stands on its own line above the title.
NUMBERED = re.compile(r'\s*(?:[IVXLivxl]{1,5}|\d{1,2})[.)]?\s+(?=\S)')
# The entries must agree on one step from the printed number to the page of the PDF this many times.
AGREE_ENTRIES = 4
LABEL = re.compile(r'\W*(?:[^\W\d_]{3,}\W{1,2}(?:\d{1,2}|[IVXL]+)|(?:\d{1,2}|[IVXL]+)\W{1,2}[^\W\d_]{3,})\W*')
LABELS = 3
CAPTION_ENTRY = re.compile(r'\W*(?:([^\W\d_]{3,})\W{1,3}\d{1,3}(?:[.:–—-]\d{1,3})*\b|\d{1,3}(?:[.:–—-]\d{1,3})*\W{1,3}([^\W\d_]{3,})[.:])')
# A chapter starts its page, so its title stands in this upper part of it.
PAGE_TOP = 0.4
CHAPTER_WORD = re.compile(r'chapter|part|book|lesson|unit|kapitel|teil|buch|chapitre|partie|skyrius|dalis|knyga|pamoka|глава|часть|rozdział|część', re.I)
# The first line of a long entry is this part of the width of the contents, and the title of a part is mostly shorter.
FULL_ENTRY = 0.7
# The title of a part can stand in the centre, so a long entry starts where most entries start.
ENTRY_INDENT = 0.1
# A page of the contents has this many page numbers.
NUMBERED_ENTRIES = 2
# An entry and its title differ only by a few OCR errors, and a short text must be equal.
SAME_ENTRY = 0.85
SAME_MIN = 6
# A title has at most this many lines, and an entry goes on in at most this many lines.
TITLE_LINES = 3
# The lines of one title have about the same size, unlike a title and the first subtitle below it.
TITLE_TYPE = 1.25
# The gap below a title is this many times the usual step of the lines on its page, when the page has enough lines.
TITLE_SPACE = 1.3
PAGE_STEPS = 6
# The first words of a poem must have this many letters to show their line.
FIRST_LETTERS = 8


def before_dots(text):
    # Gives the text before a row of dots at the end of the line, or None, because one regular expression is slow on long rows.
    text = text.rstrip()
    for _ in range(4):
        if text[-1:].isdigit():
            text = text[:-1]
    head = text.rstrip(' \t\xa0.…·_')
    return head if DOT_ROWS.search(text, len(head)) else None


def _first_words(text):
    # The entry of a poem without a title has its first words in brackets or with dots at the end.
    text = text.strip()
    end = len(text)
    while end and not (text[end - 1].isalnum() or text[end - 1] == '_'):
        end -= 1
    return text.startswith('(') and text.endswith(')') or '…' in text[end:] or '..' in text[end:]


class Entry:
    def __init__(self, text, number, before='', full=False, dots=False):
        self.text, self.number = LEADER.sub('', text).strip(), number
        # OCR can lose a page number of a page with rows of dots, so such an entry can stand on any page between its neighbours.
        self.dots = dots
        # A line without a page number that fills the width of the contents goes on in the next line.
        self.goes_on = number is None and full and before_dots(text) is None
        self.first = _first_words(self.text) or _first_words(re.sub(r'\s*[\s./|_-]*\d+\W*$', '', text))
        texts = [self.text, NUMBERED.sub('', self.text)]
        # A long entry starts on the line before, which has no page number, but a capital mostly starts another title.
        self.long = letters_of(f'{before} {self.text}') if before and (self.text[:1].islower() or before.endswith('-')) else ''
        self.keys = list(dict.fromkeys(k for k in map(letters_of, texts) if len(k) >= 2))


def read_entries(pages, contents, below=True, numbered_chapters=True):
    # Gives the entries in their order with the page number or None; below takes a number on the next line before one in the text.
    out, before = [], ''
    # A title page can name the headings of the book too, but it has no page numbers.
    numbered = collections.Counter(page.number for page, lines, _ in pages if page.number in contents
                                   for ln in lines if END_NUMBER.search(ln.text) or START_NUMBER.match(ln.text) or re.fullmatch(r'\W*\d{1,4}\W*', ln.text))
    # One word with other numbers on many lines, such as "Chapter 1", is the label of a chapter, and its number is no page.
    labels = collections.Counter(letters_of(ln.text) for page, lines, _ in pages if page.number in contents for ln in lines if LABEL.fullmatch(ln.text.strip()))
    for page, lines, _ in pages:
        if numbered[page.number] < NUMBERED_ENTRIES:
            continue
        left, right = min(ln.left for ln in lines), max(ln.right for ln in lines)
        # Most lines are chapters, which can stand to the right of the titles of the parts.
        margin = median([ln.left for ln in lines if letters_of(ln.text)], left)
        texts = [ln.text.strip() for ln in lines]
        # When entries have a number at both ends, the first one is the number of the chapter.
        chapters = numbered_chapters and sum(bool(START_NUMBER.match(t) and END_NUMBER.search(t)) for t in texts) >= NUMBERED_ENTRIES
        dots = sum(before_dots(t) is not None for t in texts) >= DOTTED_ENTRIES
        for k, ln in enumerate(lines):
            text = ln.text.strip()
            if not letters_of(text) or LABEL.fullmatch(text) and labels[letters_of(text)] >= LABELS:
                continue
            alone = re.fullmatch(r'\W*(\d{1,4})\W*', lines[k + 1].text.strip()) if k + 1 < len(lines) else None
            end, start = END_NUMBER.search(text), START_NUMBER.match(text)
            number = int(end.group(1)) if end else None
            if start and end and not numbered_chapters:
                # In this reading, the page numbers stand first, and a number at the end is a part of the title.
                number, text = int(start.group(1)), text[start.end():]
            elif alone and (not end or below and end.group(0)[:end.start(1) - end.start()].isspace()):
                # OCR reads the page number as the next line, so a number in the text, such as a year, stays in the title.
                number = int(alone.group(1))
            elif end:
                text = text[:end.start(1)]
            elif start and not chapters:
                number, text = int(start.group(1)), text[start.end():]
            entry = Entry(text, number, before, min(abs(ln.left - margin), ln.left - left) <= ENTRY_INDENT * (right - left) and ln.right - left >= FULL_ENTRY * (right - left), dots)
            if entry.keys:
                out.append(entry)
            before = '' if number is not None else entry.text
    return out


def _caption(text):
    # Gives the word of a caption with a number, such as "Figure 1" or "1 pav.", but not the word of a chapter.
    m = CAPTION_ENTRY.match(text)
    word = m and letters_of(m.group(1) or m.group(2))
    return word if word and not CHAPTER_WORD.fullmatch(word) else None


def _plain(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text) if not unicodedata.combining(c))


def _likeness(key, text):
    # Gives 0 for another text; OCR often loses the marks of the letters, also in a word that is too short for the ratio.
    if _plain(key) == _plain(text):
        return 1.0
    if min(len(key), len(text)) < SAME_MIN or abs(len(key) - len(text)) > (1 - SAME_ENTRY) * 2 * len(key):
        return 0.0
    match = difflib.SequenceMatcher(None, key, text, autojunk=False)
    # The cheap limits come first, because long contents compare each entry with many lines.
    if match.real_quick_ratio() < SAME_ENTRY or match.quick_ratio() < SAME_ENTRY:
        return 0.0
    ratio = match.ratio()
    return ratio if ratio >= SAME_ENTRY else 0.0


class Titles:
    # The title lines of the book that the printed contents name.
    def __init__(self):
        # {line id: number of its entry} for the lines of the titles, and the entries that show only the first words of a text.
        self.lines, self.first = {}, []
        # The numbers of the entries without a page number, which are the parts of the book, and of the first lines of long titles.
        self.open, self.long = set(), set()

    def find(self, pages, contents, gap):
        by_page, keys = collections.defaultdict(list), collections.defaultdict(set)
        for page, lines, _ in pages:
            if page.number not in contents:
                by_page[page.number].append(lines)
                for i in range(len(lines)):
                    # A title can take more lines on its page than in the contents.
                    for count in range(1, TITLE_LINES + 1):
                        keys[letters_of(' '.join(ln.text for ln in lines[i:i + count]))].add(page.number)
        entries, steps = [], collections.Counter()
        # A year in a title or a chapter number in its own column looks like a page number, so the reading that agrees better counts.
        for below, chapters in itertools.product((True, False), repeat=2):
            read = read_entries(pages, contents, below, chapters)
            count = collections.Counter(s for e in read if e.number is not None for s in {n - e.number for key in e.keys for n in keys.get(key, ())})
            if max(count.values(), default=0) > max(steps.values(), default=0):
                entries, steps = read, count
        if not steps or steps.most_common(1)[0][1] < AGREE_ENTRIES:
            return self
        step = steps.most_common(1)[0][0]
        self.open = {k for k, e in enumerate(entries) if e.number is None}
        self.long = {k for k, e in enumerate(entries) if e.goes_on}
        # Plates without a page number change the step inside the book, so each frequent step counts for the pages after the last title.
        others = [s for s, count in steps.most_common() if count >= AGREE_ENTRIES - 1 and abs(s - step) > 1]
        last, used, done, captions = min(by_page, default=0), set(), set(), collections.defaultdict(list)
        for k, entry in enumerate(entries):
            if k in done:
                continue
            after = entries[k + 1] if k + 1 < len(entries) else None
            if entry.number is None and after is not None and after.long and after.number is not None:
                # A long entry has two lines in the contents, and its whole title comes before a match of its first line.
                found = next((f for d in (0, 1, -1) for f in [self._on_page([after.long], by_page.get(after.number + step + d, ()), used, gap)] if f), None)
                if found:
                    done.add(k + 1)
                    used.update(id(ln.line) for ln in found)
                    self.lines.update((id(ln.line), k) for ln in found)
                    last = found[0].page.number
                    continue
            if entry.number is not None:
                numbers = [entry.number + step + d for d in (0, 1, -1)] + [entry.number + s for s in others if entry.number + s >= last]
            else:
                # The title of a part has no number, so it stands between the entries around it.
                after = next((e.number + step for e in entries[k + 1:] if e.number is not None), last)
                numbers = list(range(last, after + 1)) if after - last <= NEAR_PAGES or entry.dots else []
            # OCR lost the page number after the dots, so in a long row of pages only an equal title counts.
            exact = entry.number is None and len(numbers) > NEAR_PAGES + 1
            found = next((f for n in numbers for f in [self._on_page(entry.keys, by_page.get(n, ()), used, gap, exact)] if f), None)
            if found:
                used.update(id(ln.line) for ln in found)
                self.lines.update((id(ln.line), k) for ln in found)
                last = found[0].page.number
                captions[_caption(entry.text)].append(found)
                if entry.number is not None and last - entry.number in others:
                    others = [step] + [s for s in others if s != last - entry.number]
                    step = last - entry.number
                continue
            page = next((n for n in numbers for lines in by_page.get(n, ()) for ln in lines if id(ln.line) not in used and self._starts(entry, ln)), None)
            if page is not None and len(letters_of(entry.text)) >= FIRST_LETTERS:
                self.first.append((page, entry.text))
                last = page
        for word, places in captions.items():
            # Letters or lessons start their pages, but the figures of a list stand below text or pictures.
            low = sum(self._low(found[0], by_page) for found in places)
            if word and len(places) >= LABELS and 2 * low > len(places):
                for ln in itertools.chain(*places):
                    # Two equal captions can share a line.
                    self.lines.pop(id(ln.line), None)
        return self

    def _low(self, ln, by_page):
        return ln.line.box[1] > PAGE_TOP * ln.page.height or any(o.top < ln.top and o.words >= BODY_WORDS for lines in by_page[ln.page.number] for o in lines)

    def _starts(self, entry, ln):
        text = letters_of(ln.text)
        return any(len(key) >= FIRST_LETTERS and (text.startswith(key) or _likeness(key, text[:len(key)])) for key in entry.keys)

    def _on_page(self, keys, parts, used, gap, exact=False):
        best, title = (0.0, False, 0, 0.0), None
        for lines in parts:
            # Verse can have wider steps than the prose of the book, so the gap of a title follows the lines of its page.
            steps = [ln.below for ln in lines if ln.below is not None]
            space = max(gap, TITLE_SPACE * median(steps)) if len(steps) >= PAGE_STEPS else gap
            for i, ln in enumerate(lines):
                if id(ln.line) in used or not letters_of(ln.text):
                    continue
                apart = i == 0 or ln.above is None or ln.above >= space
                for count in range(1, TITLE_LINES + 1):
                    group = lines[i:i + count]
                    if len(group) < count or sum(x.words for x in group) > HEAD_MAX_WORDS:
                        break
                    sizes = [x.size for x in group if len(letters_of(x.text)) >= SAME_MIN]
                    if len(sizes) > 1 and max(sizes) > TITLE_TYPE * min(sizes):
                        break
                    # The first words of a poem are no title, so the title must stand alone.
                    if group[-1].below is not None and group[-1].below < space:
                        continue
                    like = max((_likeness(key, letters_of(' '.join(x.text for x in group))) for key in keys), default=0.0)
                    # A title with its number on the line above is better than the title alone.
                    score = (like, apart, sum(bool(letters_of(x.text)) for x in group), ln.size)
                    # A mark of the scan can stand just above a title, but below a line of text, the words are the end of its paragraph.
                    if score > best and like and (like == 1.0 or not exact) and (apart or like == 1.0 and lines[i - 1].words < BODY_WORDS):
                        best, title = score, group
        return title
