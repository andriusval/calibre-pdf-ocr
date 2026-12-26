# The entries of the printed table of contents, and the title lines that they name on the pages of the book.

import collections
import difflib
import re
import unicodedata
from calibre_plugins.pdf_ocr.model.model_geometry import HEAD_MAX_WORDS, letters_of

# The page number of an entry stands at its end, after a leader, a slash or a bracket.
END_NUMBER = re.compile(r'[\s.…·_/|()\[\]–—-]+(\d{1,4})\W*$')
START_NUMBER = re.compile(r'\s*(\d{1,4})[\s.…·]+(?=[^\W\d_])')
LEADER = re.compile(r'(?:[\s.…·_/|(\[–—-]{2,}|[\s/|(\[]+)$')
# An entry can start with its number in a cycle, such as "II" or "3.", which stands on its own line above the title.
NUMBERED = re.compile(r'\s*(?:[IVXLivxl]{1,5}|\d{1,2})[.)]?\s+(?=\S)')
# The entry of a poem without a title has its first words in brackets or with dots at the end.
FIRST_WORDS = re.compile(r'\s*\(.*\)\s*$|.*(?:…|\.\.+)\W*$')
# The entries must agree on one step from the printed number to the page of the PDF this many times.
AGREE_ENTRIES = 4
# A page of the contents has this many page numbers.
NUMBERED_ENTRIES = 2
# An entry and its title differ only by a few OCR errors, and a short text must be equal.
SAME_ENTRY = 0.85
SAME_MIN = 6
# A title has at most this many lines, and an entry goes on in at most this many lines.
TITLE_LINES = 3
# The lines of one title have about the same size, unlike a title and the first subtitle below it.
TITLE_TYPE = 1.25
# The first words of a poem must have this many letters to show their line.
FIRST_LETTERS = 8


class Entry:
    def __init__(self, text, number, before=''):
        self.text, self.number = LEADER.sub('', text).strip(), number
        self.first = bool(FIRST_WORDS.match(self.text)) or bool(FIRST_WORDS.match(re.sub(r'\s*[\s./|_-]*\d+\W*$', '', text)))
        texts = [self.text, NUMBERED.sub('', self.text)]
        # A long entry starts on the line before, which has no page number, but a capital mostly starts another title.
        self.long = letters_of(f'{before} {self.text}') if before and (self.text[:1].islower() or before.endswith('-')) else ''
        self.keys = list(dict.fromkeys(k for k in map(letters_of, texts) if len(k) >= 2))


def read_entries(pages, contents):
    # Gives the entries of the contents pages in their order, with the page number or None.
    out, before = [], ''
    # A title page can name the headings of the book too, but it has no page numbers.
    numbered = collections.Counter(page.number for page, lines, _ in pages if page.number in contents
                                   for ln in lines if END_NUMBER.search(ln.text) or START_NUMBER.match(ln.text) or re.fullmatch(r'\W*\d{1,4}\W*', ln.text))
    for page, lines, _ in pages:
        if numbered[page.number] < NUMBERED_ENTRIES:
            continue
        for k, ln in enumerate(lines):
            text = ln.text.strip()
            if not letters_of(text):
                continue
            end, start = END_NUMBER.search(text), START_NUMBER.match(text)
            number = int(end.group(1)) if end else None
            if end:
                text = text[:end.start(1)]
            elif k + 1 < len(lines) and re.fullmatch(r'\W*\d{1,4}\W*', lines[k + 1].text.strip()):
                number = int(re.sub(r'\D', '', lines[k + 1].text))
            elif start:
                number, text = int(start.group(1)), text[start.end():]
            entry = Entry(text, number, before)
            if entry.keys:
                out.append(entry)
            before = '' if number is not None else entry.text
    return out


def _plain(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text) if not unicodedata.combining(c))


def _likeness(key, text):
    # Gives 0 for another text; OCR often loses the marks of the letters, also in a word that is too short for the ratio.
    if _plain(key) == _plain(text):
        return 1.0
    if min(len(key), len(text)) < SAME_MIN or abs(len(key) - len(text)) > (1 - SAME_ENTRY) * 2 * len(key):
        return 0.0
    ratio = difflib.SequenceMatcher(None, key, text, autojunk=False).ratio()
    return ratio if ratio >= SAME_ENTRY else 0.0


class Titles:
    # The title lines of the book that the printed contents name.
    def __init__(self):
        # {line id: number of its entry} for the lines of the titles, and the entries that show only the first words of a text.
        self.lines, self.first = {}, []

    def find(self, pages, contents, gap):
        entries = read_entries(pages, contents)
        by_page, keys = collections.defaultdict(list), collections.defaultdict(set)
        for page, lines, _ in pages:
            if page.number not in contents:
                by_page[page.number].append(lines)
                for ln in lines:
                    keys[letters_of(ln.text)].add(page.number)
        steps = collections.Counter(s for e in entries if e.number is not None for s in {n - e.number for key in e.keys for n in keys.get(key, ())})
        if not steps or steps.most_common(1)[0][1] < AGREE_ENTRIES:
            return self
        step = steps.most_common(1)[0][0]
        last, used, done = min(by_page, default=0), set(), set()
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
                numbers = [entry.number + step + d for d in (0, 1, -1)]
            else:
                # The title of a part has no number, so it stands between the entries around it.
                after = next((e.number + step for e in entries[k + 1:] if e.number is not None), last)
                numbers = list(range(last, after + 1)) if after - last <= 8 else []
            found = next((f for n in numbers for f in [self._on_page(entry.keys, by_page.get(n, ()), used, gap)] if f), None)
            if found:
                used.update(id(ln.line) for ln in found)
                self.lines.update((id(ln.line), k) for ln in found)
                last = found[0].page.number
                continue
            page = next((n for n in numbers for lines in by_page.get(n, ()) for ln in lines if id(ln.line) not in used and self._starts(entry, ln)), None)
            if page is not None and len(letters_of(entry.text)) >= FIRST_LETTERS:
                self.first.append((page, entry.text))
                last = page
        return self

    def _starts(self, entry, ln):
        text = letters_of(ln.text)
        return any(len(key) >= FIRST_LETTERS and (text.startswith(key) or _likeness(key, text[:len(key)])) for key in entry.keys)

    def _on_page(self, keys, parts, used, gap):
        best, title = 0.0, None
        for lines in parts:
            for i, ln in enumerate(lines):
                if id(ln.line) in used or not letters_of(ln.text):
                    continue
                for count in range(1, TITLE_LINES + 1):
                    group = lines[i:i + count]
                    if len(group) < count or sum(x.words for x in group) > HEAD_MAX_WORDS:
                        break
                    sizes = [x.size for x in group if len(letters_of(x.text)) >= SAME_MIN]
                    if len(sizes) > 1 and max(sizes) > TITLE_TYPE * min(sizes):
                        break
                    # The first words of a poem are no title, so the title must stand alone.
                    if group[-1].below is not None and group[-1].below < gap:
                        continue
                    like = max((_likeness(key, letters_of(' '.join(x.text for x in group))) for key in keys), default=0.0)
                    # A mark of the scan can stand just above a title, so only an equal text needs no gap there.
                    if like > best and (like == 1.0 or ln is lines[0] or ln.above is None or ln.above >= gap):
                        best, title = like, group
        return title
