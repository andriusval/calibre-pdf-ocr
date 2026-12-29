# The running heads, the page numbers and the OCR noise of the book model, which do not go into the book.

import collections
import itertools
import difflib
import re
from calibre_plugins.pdf_ocr.page.common import BODY_MIN, MIN_PAGE_LINES, WORD_RE, is_word_line
from calibre_plugins.pdf_ocr.model.book_model import Book, Word, point_scale
from calibre_plugins.pdf_ocr.model.model_geometry import (
    BODY_WORDS, HEAD_MAX_WORDS, HEAD_SIZE, NOTE_START, PAGE_BODY_LINES, PAGE_NUMBER, REPEAT_SPAN, YEAR, letters_of, line_step, median)

# The number of a chapter and the marks beside it are at most this many lines above the title.
TITLE_ROW = 3
# A chapter title in display type is at least this much larger than the body.
TITLE_SIZE = 1.5
PUNCTUATION = '.,;:!?…"\'`“”„‘’‚«»()[]-–—*©'
# A first or last line whose letters repeat at the same edge of this many pages, inside the span, is a running head.
REPEAT_PAGES = 2
FURNITURE_MAX_WORDS = 10
FURNITURE_GAP = 1.4
EDGE_LINES = 2
EDGE_ROWS = 3
# A running head stands within this many line steps of its usual place, so a chapter title lower on its first page stays text.
HEAD_PLACE = 3
HEAD_LOWER = 1.5
# The gap between a head and the text is at least this many heights of the head.
HEAD_CLEAR = 1.5
# A contents line and a chapter title repeat a head in the body, so a subheading is far more often in the body.
INNER_SHARE = 2
# The first words of a head on this many pages are the author or the title of the book, perhaps with a misread letter.
LEAD_WORDS = 2
LEAD_LETTERS = 8
LEAD_PAGES = 8
LEAD_RATIO = 0.85
# The whole head with a misread letter or two, and the number of different titles below one author.
LEAD_SAME = 0.92
LEAD_TITLES = 3
# A printer's mark below a page number is short, such as a sheet number and the name of the author.
MARK_WORDS = 4
# Real text lines have a median word confidence above 70, but a frame or a pattern read as text is below 40.
NOISE_CONF = 40
# A text line of 15 letters has more than 8 different letters, but a pattern repeats a few.
NOISE_LETTERS = 15
NOISE_KINDS = 8
# An ornament between two scenes is much smaller than the text, and OCR can read it as a number such as "1134".
ORNAMENT_SIZE = 0.5
# Letters inside a drawing are smaller than the text, and OCR reads them as marks such as "1ESS -", which are no words of the book.
PICTURE_MARK_SIZE = 0.6
PICTURE_MARK_WORDS = 3
# OCR can give a raised quote mark as a small line of its own, which then cuts the paragraph of the line beside it.
QUOTE_MARKS = set('"\'`“”„‘’‚«»')
QUOTE_SIZE = 0.8
# A mark this close to a word, as a part of the line height, touches the word, so the text has no space there.
QUOTE_TOUCH = 0.25
# A running head is rarely larger than the body type, so a repeated chapter title in larger type stays.
HEAD_MAX_SIZE = 1.1
# A running head in smaller type than the body can stand close to the body.
HEAD_SMALL = 0.8
# OCR reads the small capitals of one head in many ways, such as "RPRACHEL CUSsK", and each way is this similar to the usual one.
HEAD_ALIAS_RATIO = 0.8
HEAD_ALIAS_LETTERS = 5
# OCR adds or loses a few letters of a head, but a contents line or a caption has more words around the same title.
HEAD_ALIAS_EXTRA = 3
# A head of two pages can be a repeated caption, so only a head of more pages takes the rare ways of its letters.
HEAD_ALIAS_PAGES = 3
# OCR cuts a short piece off a word, but two longer parts can be two real words.
CUT_PIECE = 2
# A line with this part of the usual line height has the size of the text, so a small part beside it proves nothing.
BODY_SIZE = 0.95
# Each word of a misread head keeps at least this part of the letters of the true word, as "ččuuskk" for "cusk".
HEAD_WORD_RATIO = 0.5
# Two reads of a chapter number that agree with their place in the order of the chapters are no chance.
CHAPTER_VOTES = 2
# A chapter number in the body type has an empty line or more above and below it, in line steps.
SECTION_GAP = 1.7
SECTION_NUMBERS = 3
# A roman number in the middle is rarely text, so in line steps it needs a smaller gap above it and nearly none below it.
ROMAN_ABOVE = 1.5
ROMAN_BELOW = 1.1
# A chapter number at the left edge of the text, as far in as an indent, needs a longer row than one in the middle.
SIDE_INDENT = 3
SIDE_NUMBERS = 5
SIDE_BELOW = 1.4
SECTION_LOST = 2
NUMERAL_RUN = 3
# At least this share of the reads of one ornament give the same number.
ORNAMENT_SHARE = 0.4
# OCR reads the digits of a page number as letters of a similar shape, such as "9l" for 91 or "H" for 11.
DIGIT_LOOKS = {'l': '1', 'I': '1', '|': '1', 'i': '1', '!': '1', 'O': '0', 'o': '0', 'D': '0', 'S': '5', 's': '5', 'A': '4', 'B': '8',
               'Z': '2', 'z': '2', 'G': '6', 'T': '7', 'H': '11', 'U': '11', 'm': '111'}
# A misread page number has at most this many characters more than the number, such as a mark of the scan edge.
MISREAD_EXTRA = 1
# A misread page number stands this many number heights from the height of the other page numbers, and it is at most this much larger.
NUMBER_PLACE = 1.5
NUMBER_SIZE = 1.5
# A page number has more space to the text than a line of the text, in line steps.
NUMBER_GAP = 1.3
# Letters are the page number only closer to its place, and when this many pages of the nearest ones have their number there.
LETTERS_PLACE = 0.6
NUMBER_NEAR = 4
NUMBERS_NEAR = 4
# A misread page number has at most this many letters.
MISREAD_WORD = 3
# One Chinese or Japanese character can be a whole word, and these scripts start here.
WORD_SIGNS = 0x2e80
VALUE = re.compile(r'[=+<>%:,²³]|\d/\d|\.$')
# The middle of a page number moves this part of the page width with the count of its digits.
NUMBER_ACROSS = 0.05
# The page numbers of a scan of two printed pages stand in this part of its width at each side.
SPREAD_EDGE = 0.2
# This many scans with numbers of one count are no chance.
SPREAD_PAGES = 5
# A turned scan moves the numbers up or down by this many number heights.
SPREAD_PLACE = 2.5
# An offset of the page numbers has this many pages and this part of the pages of the most frequent offset.
OFFSET_PAGES = 3
OFFSET_SHARE = 0.2
# A head with a new number on each page, such as "Genesis 3", stands on this many pages and on this part of its pages.
NUMBER_HEADS = 4
NUMBER_HEAD_SHARE = 0.75
# A line with the page number at the edge of this many pages is a running head, also in a tall box.
NUMBERED_EDGES = 4
# A printed sheet has this many pages, and a scan of two pages at a time has half of them.
SHEET_PAGES = (16, 32, 24, 12, 8)
# This many sheet numbers that go up by one with each sheet are no chance.
SHEET_MARKS = 3
# OCR can misread the whole title page, and then this many sheet numbers at their exact pages show the marks.
SHEET_SERIES = 4
# On the first page of a known sheet, a line at the place of the marks can be like them in this share only.
SHEET_ALIKE = 0.6
# The smallest sheet has 8 pages, and one scan can show two of them.
SHEET_STEP = 4
# A scan that skips pages has page numbers that go up by at most this many with each scan.
SKIP_PAGES = 3
# A caption such as "Fig. 3" has fewer letters than a short title, and this part of a title must stand on a title page.
SHEET_LETTERS = 5
SHEET_TITLE = 0.7
TITLE_PAGES = 8
# The sheet marks stand at one height from the page foot, and a turned scan moves them by this many body line heights.
SHEET_PLACE = 2
# Below a short page the mark can stand this many body line heights away from its usual place.
SHEET_HIGHER = 6
# The step from one line of a note to its next line, as a part of the larger line height.
NOTE_STEP = 1.8
# A page number in plain digits, because a superscript digit such as "²" is a digit for Python too.
ORDER_MARK = re.compile(r'\W*(\d{1,2})\W{1,5}(\d{3,6})\W*', re.ASCII)
ORDER_FOOT = 0.8
# A mark in type of at most this part of the text height is no line of the text, also without a gap above it.
ORDER_SMALL = 0.75
# The page number can stand in the row of the mark.
STAR_SHEET = re.compile(r'\W{0,2}(\d{1,2}) ?\*(?: +\d{1,3})?', re.ASCII)
SHEET_LEAD = re.compile(r'\W*(\d{1,2})\W+[^\W\d_]', re.ASCII)
SHEET_MARK = re.compile(r'\W*\d{1,2}\W+[^\W\d_](?:.*[^\W\d_])?')
PAGE_DIGITS = re.compile(r'\d{1,4}', re.ASCII)
# A note number or mark before a word, but not a page number that OCR read with a letter such as "3I".
NOTE_LEAD = re.compile(r'^(\d{1,3}|[*†‡§])[ .)]*[^\W\d_]{2}')


def _edge_row(order, step, scale):
    # OCR can give a running head and its page number as two lines of one row, so the row is the edge of the page.
    top = order[0].box[1] * scale
    row = [ln for ln in order if abs(ln.box[1] * scale - top) < 0.5 * step][:EDGE_LINES]
    rest = [ln for ln in order if abs(ln.box[1] * scale - top) >= 0.5 * step]
    return row, abs(rest[0].box[1] * scale - top) if rest else float('inf')


def _head_words(text):
    return [w.lower() for w in WORD_RE.findall(text)]


def _misread(words, head):
    # OCR can cut one word of the head in two, but an added word makes the line longer than the head.
    if len(words) == len(head) + 1:
        return any(min(len(words[k]), len(words[k + 1])) <= CUT_PIECE and len(words[k] + words[k + 1]) <= len(head[k]) and _misread(words[:k] + [words[k] + words[k + 1]] + words[k + 2:], head) for k in range(len(head)))
    # A misread keeps each word of the head with a few wrong letters, but a title such as "CHAPTER TWO" has another word.
    return len(words) == len(head) and all(difflib.SequenceMatcher(None, a, b).ratio() >= HEAD_WORD_RATIO for a, b in zip(words, head))


def _head_aliases(found, heads):
    # A rare way of a top head joins a similar known head, but a foot head can be a footnote such as "Ibid., p.".
    usual = [k for k in heads if k[1] == 'top' and len(set(found[k].pages)) >= HEAD_ALIAS_PAGES]
    alias = {}
    for key in sorted(found):
        letters, place = key
        if key in heads or place != 'top' or len(letters) < HEAD_ALIAS_LETTERS:
            continue
        found_here = []
        for other in usual:
            ratio = difflib.SequenceMatcher(None, letters, other[0]).ratio()
            if (abs(len(letters) - len(other[0])) <= HEAD_ALIAS_EXTRA and ratio >= HEAD_ALIAS_RATIO
                    and _misread(_head_words(found[key].text), _head_words(found[other].text))):
                found_here.append((ratio, len(set(found[other].pages)), other))
        # The most similar head wins, and its letters decide a tie, so each conversion gives the same result.
        if found_here:
            alias[key] = max(found_here)[2]
    return alias


def _lead(text, number):
    # A footnote starts with its note number, but a running head starts with the page number, which changes with the page.
    m = NOTE_LEAD.match(text.strip())
    return None if not m else 'note' if not m.group(1).isdigit() else int(m.group(1)) - number


def _footnote(leads, offsets, strong):
    # A footnote with "Ibid" can repeat on near pages, but its note number does not follow the page numbers near it.
    found = [lead for _, lead in leads if lead is not None]
    if not found or 2 * len(found) < len(leads):
        return False
    # OCR can misread a mark or a digit on a few pages, so a footnote needs most of the lines.
    numbers = [lead for lead in found if lead != 'note']
    if 2 * found.count('note') > len(found) or not numbers:
        return 2 * found.count('note') > len(found)
    # Pages without a printed number, such as plates, change the offset, so only the page numbers near the head count.
    pages = [number for number, _ in leads]
    near = {d for number, diffs in offsets.items() if min(pages) - REPEAT_SPAN <= number <= max(pages) + REPEAT_SPAN for d in diffs if d in strong}
    # Without page numbers near the head, a running head needs one offset on most of its pages.
    if not near:
        return 2 * max(numbers.count(lead) for lead in set(numbers)) <= len(numbers)
    return 2 * sum(1 for lead in numbers if lead in near) < len(numbers)


def _line_numbers(text):
    # OCR can put spaces inside a page number, as in "1 2 1", so its digits count as one number too.
    joined = re.findall(r'(?<![\d-])\d{1,2}(?: \d{1,2}){1,2}(?![\d-])', text)
    return [int(n) for n in re.findall(r'\d+', text) + [j.replace(' ', '') for j in joined]]


def _new_numbers(found, strong, inner):
    # Headings such as "Article 3" have a new number each time, but a running head repeats its number or follows the page numbers.
    if not all(found.values()) or len(set(map(tuple, found.values()))) < len(found):
        return False
    # A running head stands on nearly all pages and never in the body, also when it names another chapter on each page.
    if not inner and len(found) >= NUMBER_HEADS and len(found) >= NUMBER_HEAD_SHARE * (max(found) - min(found) + 1):
        return False
    # A scan of two book pages at a time has page numbers that go up by two, so no offset is frequent.
    leads = collections.Counter(lead for page, numbers in found.items() for lead in {(k, n - k * page) for n in numbers for k in ((1,) if strong else (1, 2))})
    follow = sum(1 for page, numbers in found.items() if any(n - page in strong for n in numbers))
    return 2 * max(leads.values()) <= len(found) and 2 * follow < len(found)


def _rising_numerals(book):
    # The same section number opens pages of many chapters, but a running head has one part number on page after page.
    found = []
    for page in book.pages:
        shown = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        top = min(shown, key=lambda ln: ln.box[1], default=None)
        value = _roman(re.sub(r'\W', '', top.text)) if top and len(shown) > 1 else None
        if value:
            found.append((value, id(top)))
    follow = sum(1 for (a, _), (b, _) in zip(found, found[1:]) if b == a + 1)
    same = sum(1 for (a, _), (b, _) in zip(found, found[1:]) if b == a)
    if follow < SECTION_NUMBERS - 1 or follow <= same:
        return frozenset()
    # A part of the book can have a running head with its number, and that number stands on many pages in a row.
    runs = [list(run) for _, run in itertools.groupby(found, key=lambda item: item[0])]
    return frozenset(i for run in runs if len(run) < NUMERAL_RUN for _, i in run)

# In a play, this many names in capitals stand this often alone on a line, and this part of all lines is a name.
PLAY_NAMES = 2
PLAY_SPEECHES = 5
PLAY_SHARE = 0.08
# A person speaks more than once on many pages, but a subheading such as "INGREDIENTS" stands once on its page.
PLAY_AGAIN = 0.1
PLAY_GAP = 1.5


def play_names(book):
    # The name of a speaker can be the first line of a page, but unlike a running head it stands mostly inside the pages.
    found, total = collections.defaultdict(list), 0
    for page in book.pages:
        lines = sorted((ln for ln in page.lines if ln.role == 'text' and ln.text.strip()), key=lambda ln: ln.box[1])
        total += len(lines)
        for k, ln in enumerate(lines):
            gap = lines[k + 1].box[1] - ln.box[1] if k + 1 < len(lines) else 0
            if ln.text.isupper() and len(ln.text.split()) <= MARK_WORDS and len(letters_of(ln.text)) >= 3 and not re.search(r'\d', ln.text):
                found[letters_of(ln.text)].append((page.number, EDGE_LINES <= k < len(lines) - EDGE_LINES, ln, gap, k))
    names = [rows for rows in found.values() if len(rows) >= PLAY_SPEECHES and 2 * sum(inner for _, inner, *_ in rows) >= len(rows)]
    count = sum(map(len, names))
    again = count - sum(len({number for number, *_ in rows}) for rows in names)
    if len(names) < PLAY_NAMES or count < PLAY_SHARE * total or again < PLAY_AGAIN * count:
        return frozenset()
    # A stage direction, such as "PAUSE", repeats too, but it often stands at the foot of a page.
    names = [rows for rows in found.values() if len(rows) >= PLAY_SPEECHES and sum(inner for _, inner, *_ in rows) >= 2]
    # The title of a play can be a person too, and as a running head it stands farther from the text than from a speech.
    return frozenset(id(ln) for rows in names for _, _, ln, gap, k in rows
                     if k or gap <= PLAY_GAP * median([g for _, inner, _, g, _ in rows if inner]))


class _Head:
    # One text at one edge of the pages, with the pages, the places and the note numbers where it stands.
    def __init__(self, text):
        self.text, self.pages, self.places, self.leads, self.numbers = text, [], [], [], {}
        # The places on the left and on the right pages, because a scan can cut the two sides at different heights.
        self.sides = ([], [])


class _Furniture:
    # Running heads repeat at the top or the foot of near pages, and a page number stands alone there.
    def __init__(self, book, names=frozenset()):
        self.book, self.scales, self.names = book, book.point_scales(), names
        self.found, self.edges, self.firsts, self.own, self.offsets, self.removed = {}, [], {}, {}, {}, {}
        # The pairs of head rows that stand one below the other, so a next row of a head is known by its place.
        self.below = {}
        # The pairs of head parts that stand in one row, because a layer can give both parts as one line on some pages.
        self.beside = collections.Counter()
        # The pages where only the small part beside it shows that a line is a head.
        self.weak = collections.Counter()
        # The pages where a line stands far from the page edges, because a running head never stands in the body of a page.
        self.inner = collections.Counter()
        steps, heights, after = [], [], []
        for page in book.pages:
            scale = self.scales[page.number]
            text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
            edge = EDGE_ROWS * EDGE_LINES
            self.inner.update({letters_of(ln.text) for ln in sorted(text, key=lambda ln: ln.box[1])[edge:-edge]})
            tops = sorted(ln.box[1] * scale for ln in text)
            order = sorted(text, key=lambda ln: ln.box[1])
            after += [((b.box[1] - a.box[1]) * scale, b.text.strip(), b.box[3] * scale, page.number) for a, b in zip(order, order[1:])]
            # Only body lines give the step of the page, so a contents line beside its page number does not make it small.
            body = sorted(ln.box[1] * scale for ln in text if len(ln.text.split()) >= BODY_WORDS)
            page_steps = [b - a for a, b in zip(body, body[1:])]
            page_heights = [ln.box[3] * scale for ln in text]
            steps += [b - a for a, b in zip(tops, tops[1:])]
            heights += page_heights
            if len(page_steps) >= PAGE_BODY_LINES:
                self.own[page.number] = (median(page_steps, 1), median(page_heights, 1))
        self.numerals = _rising_numerals(book)
        # The line step of the whole book, because a page with a table or a picture has few lines.
        self.height = median(heights, 1)
        self.usual = median(steps, 1)
        self.step = line_step(after, self.height) or self.usual

    def small(self, ln, scale, page):
        # A chapter title has larger type than a running head, but a page of another book can have larger type with its page number.
        return ln.box[3] * scale < HEAD_MAX_SIZE * max(self.height, self.own.get(page.number, (0, 0))[1])

    def small_type(self, ln, scale):
        return ln.box[3] * scale < HEAD_SMALL * self.height

    def below_body(self, ln, scale):
        return ln.box[3] * scale < BODY_SIZE * self.height

    def place_of(self, ln, place, page):
        # A foot head is measured from the page bottom, because pages can have different heights.
        return (ln.box[1] if place == 'top' else page.height - ln.box[1] - ln.box[3]) * self.scales[page.number]

    def candidate(self, ln, scale, page):
        # Only words of two letters or more count, because a separator, a page number and a spaced word add short tokens.
        return (id(ln) not in self.numerals and id(ln) not in self.names and letters_of(ln.text) and sum(len(w) >= 2 for w in WORD_RE.findall(ln.text)) <= FURNITURE_MAX_WORDS
                and len(ln.text.split()) <= 2 * FURNITURE_MAX_WORDS and self.small(ln, scale, page))

    def pages_of(self, ln, place):
        head = self.found.get((letters_of(ln.text), place))
        return head.pages if head else ()

    def note(self, ln, place, page, lead=False):
        head = self.found.setdefault((letters_of(ln.text), place), _Head(ln.text))
        head.pages.append(page.number)
        head.numbers[page.number] = _line_numbers(ln.text)
        if lead:
            # Footnotes stand only at the foot, and a top head can start with a fixed chapter number.
            head.leads.append((page.number, _lead(ln.text, page.number) if place == 'foot' else None))
        head.places.append(self.place_of(ln, place, page))
        head.sides[page.number % 2].append(head.places[-1])

    def collect(self):
        step = self.step
        for page in self.book.pages:
            scale = self.scales[page.number]
            # Only a page number alone at the page edge gives the offset, so a note number or a year in the text does not.
            shown_lines = [ln for ln in page.lines if ln.role in ('text', 'page_number') and ln.text.strip()]
            edge_lines = [ln for ln in shown_lines if ln.role == 'page_number'] + sorted(shown_lines, key=lambda ln: ln.box[1])[:1] + sorted(shown_lines, key=lambda ln: ln.box[1])[-1:]
            self.offsets[page.number] = {int(ln.text.strip()) - page.number for ln in edge_lines if PAGE_DIGITS.fullmatch(ln.text.strip())}
            shown = sorted((ln for ln in page.lines if ln.role != 'marks' and ln.text.strip()), key=lambda ln: ln.box[1])
            for place, ln in (('top', shown[:1]), ('foot', shown[-1:])):
                # Left and right pages can have other margins, so each side of the book has its own edge.
                self.firsts.setdefault((place, page.number % 2), []).extend(self.place_of(head, place, page) for head in ln)
                # A head that the page head search already removed counts too, so a head on few pages is found.
                for head in ln:
                    if head.role == 'running_head' and letters_of(head.text):
                        self.note(head, place, page)
            # A page number a little higher than its head hides that head here, but the place of the head still counts.
            for head in shown[1:2]:
                if head.role == 'running_head' and shown[0].role == 'page_number' and (head.box[1] - shown[0].box[1]) * scale < step:
                    self.removed.setdefault((letters_of(head.text), 'top'), []).append((page.number % 2, self.place_of(head, 'top', page)))
            lines = sorted((ln for ln in shown if ln.role == 'text'), key=lambda ln: ln.box[1])
            if len(lines) < 2:
                continue
            for place, order in (('top', lines), ('foot', lines[::-1])):
                rows, before, numbers_only = [], None, False
                # A head can stand in a few rows, such as a name in three lines or a page number above a printer's mark.
                while order and len(rows) < EDGE_ROWS:
                    row, gap = _edge_row(order, step, scale)
                    # A next row is a part of the head only in small type and near the row before, so a title stays text.
                    if before is not None and not all((self.small(ln, scale, page) if PAGE_NUMBER.fullmatch(ln.text.strip()) else self.small_type(ln, scale))
                                                      and abs(ln.box[1] - before.box[1]) * scale < 1.5 * step
                                                      and not NOTE_START.match(ln.text) for ln in row):
                        break
                    if numbers_only and not all(PAGE_NUMBER.fullmatch(ln.text.strip()) for ln in row):
                        break
                    # The whole band of the row goes, so a third line beside a head is not read as the next row.
                    band = order[0].box[1] * scale
                    order = [ln for ln in order if abs(ln.box[1] * scale - band) >= 0.5 * step]
                    # A page of smaller type than the book has smaller gaps, so its own line step counts for a line alone in its row.
                    apart = gap > FURNITURE_GAP * (min(step, self.own.get(page.number, (step, 0))[0]) if len(row) == 1 else step)
                    # The number of an item or the name of an author can stand alone at the page edge, with the usual space of the list.
                    if place == 'foot' or all(PAGE_NUMBER.fullmatch(ln.text.strip()) for ln in row):
                        apart = apart and gap > FURNITURE_GAP * min(self.usual, self.own.get(page.number, (self.usual, 0))[0])
                    rows.append((row, apart))
                    # A head has a large gap or smaller type in a part, and a next row needs a longer word, so dialogue and footnotes stay.
                    small_row = place == 'top' and len(row) > 1 and any(self.small_type(ln, scale) for ln in row)
                    heads_here = [ln for ln in row if (apart or self.small_type(ln, scale) or small_row and self.below_body(ln, scale)) and self.candidate(ln, scale, page)
                                  and (before is None or len(letters_of(ln.text)) >= 3)
                                  # The last line of a note can be only a page of a book, which repeats on many pages as a head does.
                                  and (place == 'top' or apart or len(letters_of(ln.text)) >= 3)]
                    if place == 'top' and len(heads_here) == 2:
                        self.beside[tuple(letters_of(ln.text) for ln in sorted(heads_here, key=lambda ln: ln.box[0]))] += 1
                    for ln in heads_here:
                        self.weak[letters_of(ln.text), place] += not apart and not self.small_type(ln, scale)
                        self.note(ln, place, page, lead=True)
                        if before is not None:
                            self.below.setdefault((letters_of(before.text), letters_of(ln.text), place), set()).add(page.number)
                    # The next row is a part of the head only after a row of small head lines with letters, so the body text stays out.
                    if not row or not heads_here or len(heads_here) < len(row):
                        break
                    # After a line with a number at its start, such as a footnote or a printer's mark, only a page number can follow.
                    numbers_only = any(NOTE_START.match(ln.text) for ln in row)
                    before = row[0]
                self.edges.append((place, rows, page, order))

    def decide(self):
        # A head stands at the edge where the pages usually start or end, so a chapter label lower on its first page stays text.
        self.edge = {key: median(values, 0) for key, values in self.firsts.items()}
        # The page numbers give one offset on many pages, but a chapter or a picture number gives another offset on each page.
        counts = collections.Counter(d for diffs in self.offsets.values() for d in diffs)
        strong = {d for d, n in counts.items() if n >= max(OFFSET_PAGES, max(counts.values()) * OFFSET_SHARE)}
        numbers = [ln.box[1] > page.height / 2 for page in self.book.pages for ln in page.lines if ln.role == 'page_number']
        self.at_foot = len(numbers) >= MIN_HEADS and 2 * sum(numbers) > len(numbers)
        self.heads = set()
        for key, head in self.found.items():
            numbers = sorted(set(head.pages))
            # The same words can start two near pages of a table or a dialogue, so a part that is not small needs more pages.
            if self.weak[key] >= len(head.pages) and len(numbers) < HEAD_ALIAS_PAGES:
                continue
            # A section title or dialogue on pages far apart stays text, and so does a subheading that is mostly in the body.
            if (any(numbers[i + REPEAT_PAGES - 1] - numbers[i] <= REPEAT_SPAN for i in range(len(numbers) - REPEAT_PAGES + 1))
                    and not _footnote(head.leads, self.offsets, strong)
                    and not _new_numbers(head.numbers, strong, self.inner[key[0]]) and self.inner[key[0]] <= INNER_SHARE * len(numbers)):
                self.heads.add(key)
        self.alias = _head_aliases(self.found, self.heads)
        for key, usual in self.alias.items():
            self.found[usual].places = self.found[usual].places + self.found[key].places
            self.found[usual].sides = tuple(a + b for a, b in zip(self.found[usual].sides, self.found[key].sides))
        # Two short words can also start a line of the text, so a pair needs more letters and a second page.
        pairs = sorted((a, b) for (a, b), count in self.beside.items() if count >= REPEAT_PAGES and len(a + b) >= 2 * HEAD_ALIAS_LETTERS
                       and {(a, 'top'), (b, 'top')} <= self.heads)
        for place, rows, page, _ in self.edges:
            if place != 'top' or not rows or len(rows[0][0]) != 1 or not self.below_body(rows[0][0][0], self.scales[page.number]):
                continue
            key = letters_of(rows[0][0][0].text), place
            if key not in self.heads and key not in self.alias:
                both = next((b for a, b in pairs if abs(len(a + b) - len(key[0])) <= HEAD_ALIAS_EXTRA
                             and difflib.SequenceMatcher(None, key[0], a + b).ratio() >= HEAD_ALIAS_RATIO), None)
                if both:
                    self.alias[key] = both, place

    def known_of(self, row, place, page, scale):
        # OCR gives one head different heights on different pages, so a known head can be taller, but not as tall as a heading.
        def key(ln):
            return self.alias.get((letters_of(ln.text), place), (letters_of(ln.text), place))
        step = self.step

        def opens(ln):
            # A head lower than its own place on the other pages is the label or the title of the chapter itself.
            side = sorted(self.found[key(ln)].sides[page.number % 2] + [at for odd, at in self.removed.get(key(ln), ()) if odd == page.number % 2])
            # With an even count, the higher of the two middle places counts, because half of the pages of one side can start short chapters.
            return place == 'top' and bool(side) and self.place_of(ln, place, page) > side[(len(side) - 1) // 2] + HEAD_LOWER * step

        def placed(ln):
            usual = median(self.found[key(ln)].places + [at for _, at in self.removed.get(key(ln), ())], 0)
            away = self.place_of(ln, place, page) - usual
            if abs(away) <= HEAD_PLACE * step:
                return True
            # A cropped page can have its head nearer to the edge, but a similar title or a salutation in the text has another usual place.
            edge = self.edge.get((place, page.number % 2), 0)
            if (place != 'top' or away > 0 or key(ln)[0] != letters_of(ln.text) or self.place_of(ln, place, page) > edge
                    or usual > edge + HEAD_LOWER * step):
                return False
            # The first page with these words can have the title at the edge.
            return any(0 < page.number - n <= REPEAT_SPAN for n in self.found[key(ln)].pages)
        return [ln for ln in row if key(ln) in self.heads and id(ln) not in self.numerals and id(ln) not in self.names and not opens(ln) and ln.box[3] * scale < HEAD_SIZE * self.height
                and placed(ln)
                and self.place_of(ln, place, page) <= self.edge.get((place, page.number % 2), 0) + HEAD_PLACE * step]

    def numbered_elsewhere(self, ln, page):
        # A chapter can start with its number at the top of a page, and the page then has its own number at another place.
        if self.book.page_offset is None:
            return False
        want = page.number - self.book.offset_at(page.number)
        if want in _end_numbers(ln.text):
            return False
        if any(o is not ln and o.role in ('page_number', 'running_head') and want in _end_numbers(o.text) for o in page.lines):
            return True
        # A short last page of a chapter can have no page number, but the other pages show that the numbers stand at the foot.
        if not self.at_foot:
            return False
        # An appendix can have page numbers of its own at the top, which go up with each page.
        near = [diffs for number, diffs in self.offsets.items() if abs(number - page.number) <= REPEAT_SPAN]
        return not any(sum(n - page.number in diffs for diffs in near) >= OFFSET_PAGES for n in _end_numbers(ln.text))

    def year(self, ln, page):
        # The year below a poem stands alone above the page number, but it is not the number that the page must have.
        digits = re.sub(r'\D', '', ln.text)
        if not YEAR.fullmatch(ln.text):
            return False
        if self.book.page_offset is not None:
            want = str(page.number - self.book.offset_at(page.number))
            if digits == want:
                return False
            if any(o is not ln and re.sub(r'\D', '', o.text) == want and PAGE_NUMBER.fullmatch(o.text.strip()) for o in page.lines):
                return True
            # One wrong digit is a misread page number.
            if _near_number(digits, want):
                return False
        # A part with its own page numbers, or a scan that skips pages, has numbers that go up with the pages near them.
        near = [(number - page.number, d + number - int(digits)) for number, diffs in self.offsets.items() for d in diffs
                if number != page.number and abs(number - page.number) <= REPEAT_SPAN]
        same = sum(a == b for a, b in near)
        up = sum(1 <= b / a <= SKIP_PAGES for a, b in near)
        return same < OFFSET_PAGES - 1 and up < OFFSET_PAGES

    def mark(self):
        step, marked = self.step, 0
        for place, rows, page, rest in self.edges:
            scale = self.scales[page.number]
            pending, last = [], None
            for row, apart in rows:
                known = self.known_of(row, place, page, scale)
                found = []
                for ln in row:
                    if ln in known:
                        ln.role = 'running_head'
                    # A number alone is a page number only away from the body text or beside a running head, so a year of the text stays.
                    elif (PAGE_NUMBER.fullmatch(ln.text.strip()) and (apart or known) and self.small(ln, scale, page)
                          and not self.year(ln, page) and not (place == 'top' and self.numbered_elsewhere(ln, page))):
                        ln.role = 'page_number'
                    else:
                        continue
                    found.append(ln)
                if found:
                    # A small line outside a head or a page number, such as a printer's mark, is not text either.
                    for ln in pending:
                        ln.role = 'running_head'
                    marked += len(found) + len(pending)
                    # Only a row that is all head can go on, so a body line beside a head or a footnote stops the head.
                    whole = len(found) == len(row) and not any(NOTE_START.match(ln.text) for ln in row)
                    pending, last = [], known[0] if known and whole else None
                # A printer's mark repeats in the book, so a small line of text below a page number stays.
                elif not pending and row is rows[0][0] and all(self.small_type(ln, scale) and len(ln.text.split()) <= MARK_WORDS
                                                                      and len(set(self.pages_of(ln, place))) >= 2 for ln in row):
                    pending += row
                    last = None
                else:
                    last = None
                    break
            # A name in a few rows at the corner is a known head in each row, also where it has the size of the text.
            left = EDGE_ROWS - len(rows)
            while last is not None and rest and left > 0:
                row, _ = _edge_row(rest, step, scale)
                # A row goes on the head only where it stood below the same row on other pages, so a title below a head stays text.
                if (len(self.known_of(row, place, page, scale)) < len(row) or abs(row[0].box[1] - last.box[1]) * scale >= 1.5 * step
                        or not all(self.below.get((letters_of(last.text), letters_of(ln.text), place), set()) - {page.number} for ln in row)
                        or any(NOTE_START.match(ln.text) for ln in row)):
                    break
                for ln in row:
                    ln.role = 'running_head'
                marked += len(row)
                band, last, left = rest[0].box[1] * scale, row[0], left - 1
                rest = [ln for ln in rest if abs(ln.box[1] * scale - band) >= 0.5 * step]
        return marked


def mark_furniture(book, names=frozenset()):
    # The search first collects the edge lines of all pages, because a head is known only by its repeats on other pages.
    furniture = _Furniture(book, names)
    furniture.collect()
    furniture.decide()
    return furniture.mark()


def _head_lead(text):
    # Gives the letters of the first two words, such as the name of the author, or None for a shorter start.
    words = _head_words(text)[:LEAD_WORDS]
    return ''.join(words) if len(words) == LEAD_WORDS and min(map(len, words)) > 1 and sum(map(len, words)) >= LEAD_LETTERS else None


def _alike(a, b, ratio):
    return a == b or difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= ratio


def _capital_lead(text):
    return all(w.isupper() for w in WORD_RE.findall(text)[:LEAD_WORDS])


def mark_head_leads(book):
    # A head with the title of a short text can stand on one page only, but its author stands on many pages.
    scales, leads = book.point_scales(), collections.defaultdict(list)
    for page in book.pages:
        heads = [ln for ln in page.lines if ln.role == 'running_head' and ln.box[1] < page.height / 2 and _head_lead(ln.text)]
        for ln in heads[:1]:
            leads[_head_lead(ln.text)].append((ln.box[1] * scales[page.number], ln.box[3] * scales[page.number], ln.text))
    usual = {}
    for lead, at in leads.items():
        if len(at) >= LEAD_PAGES:
            texts = collections.Counter(letters_of(text) for _, _, text in at)
            # Only an author in capitals above different titles is sure, because a chapter title can start as the title of the book.
            author = len([t for t, n in texts.items() if n > 1]) >= LEAD_TITLES and 2 * sum(_capital_lead(text) for _, _, text in at) > len(at)
            usual[lead] = (median([y for y, _, _ in at]), median([h for _, h, _ in at]), texts.most_common(1)[0][0], author)
    marked = 0
    for page in book.pages if usual else ():
        shown = sorted((ln for ln in page.lines if ln.role != 'marks' and ln.text.strip()), key=lambda ln: ln.box[1])
        lead = _head_lead(shown[0].text) if len(shown) > PAGE_BODY_LINES and shown[0].role == 'text' else None
        if not lead or len(_head_words(shown[0].text)) > FURNITURE_MAX_WORDS:
            continue
        ln, scale, letters = shown[0], scales[page.number], letters_of(shown[0].text)
        steps = [b.box[1] - a.box[1] for a, b in zip(shown[1:], shown[2:]) if b.box[1] - a.box[1] > ln.box[3] / 2]
        # The first line of the text has the step of the page below it, also when it starts with the same name.
        if shown[1].box[1] - ln.box[1] < FURNITURE_GAP * median(steps, ln.box[3]):
            continue
        for known, (y, height, text, author) in usual.items():
            titled = author and len(letters) > len(lead) and _capital_lead(ln.text) and _alike(lead, known, LEAD_RATIO)
            if (titled or _alike(letters, text, LEAD_SAME)) and abs(ln.box[1] * scale - y) <= height and ln.box[3] * scale <= HEAD_MAX_SIZE * height:
                ln.role = 'running_head'
                marked += 1
                break
    return marked


def mark_numbered_edges(book):
    # A line whose words repeat at one edge and whose number is mostly the page number is a running head of any type size.
    if book.page_offset is None:
        return 0
    found, scales, heights = {}, book.point_scales(), collections.defaultdict(list)
    for page in book.pages:
        text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        for ln in page.lines:
            if ln.role == 'running_head':
                heights['top' if ln.box[1] < page.height / 2 else 'foot'].append(ln.box[3] * scales[page.number])
        if len(text) < 2:
            continue
        for place, edge in (('top', min(text, key=lambda ln: ln.box[1])), ('foot', max(text, key=lambda ln: ln.box[1]))):
            # A wide gap can cut the number off its head, so the whole row counts.
            row = sorted((ln for ln in text if abs(ln.box[1] - edge.box[1]) <= edge.box[3] / 2), key=lambda ln: ln.box[0])
            top, bottom = min(ln.box[1] for ln in row), max(ln.box[1] + ln.box[3] for ln in row)
            joined = ' '.join(ln.text for ln in row)
            # A mark beside the number, such as a black square, can be a letter in the text, so the key starts at a longer word.
            words = _head_words(joined)
            long = [k for k, w in enumerate(words) if len(w) > 1]
            if not long or len(long) > FURNITURE_MAX_WORDS:
                continue
            want, digits = str(page.number - book.offset_at(page.number)), re.sub(r'[^0-9]', '', joined)
            follows = digits.endswith(want) and len(digits) <= len(want) + MISREAD_EXTRA
            gap = min((max(ln.box[1] - bottom, top - ln.box[1] - ln.box[3]) for ln in text if ln not in row), default=0)
            y = (edge.box[1] if place == 'top' else page.height - edge.box[1] - edge.box[3]) * scales[page.number]
            # The page number stands alone at one end of the head, not inside a word or a date.
            ends = joined.strip(SPECKS).split()
            sure = bool(ends) and want in (ends[0], ends[-1])
            found.setdefault((place, ''.join(words[long[0]:long[-1] + 1])), []).append(
                (follows, sure, y, edge.box[3] * scales[page.number], gap >= HEAD_CLEAR * edge.box[3], row))
    marked = 0
    # The usual size of the heads that the other rules found counts too, but one odd head does not.
    heights = collections.defaultdict(list, {place: [median(sizes)] for place, sizes in heights.items() if len(sizes) >= NUMBERED_EDGES})

    def mark(row):
        for ln in row:
            ln.role = 'running_head'
        return 1
    for (place, _), reads in found.items():
        good = [(y, h) for follows, _, y, h, *_ in reads if follows]
        if len(good) < NUMBERED_EDGES or 2 * len(good) < len(reads):
            continue
        usual, height = median([y for y, _ in good]), median([h for _, h in good])
        heights[place].append(height)
        for follows, _, y, h, clear, row in reads:
            same = abs(h - height) <= (HEAD_MAX_SIZE - 1) * height
            # The title of a chapter can have the words of the head, so a line without the page number needs the same place and size.
            if follows and abs(y - usual) <= HEAD_PLACE * height or abs(y - usual) <= height / 2 and h <= HEAD_MAX_SIZE * height:
                marked += mark(row)
            # The crop of a scan can move the whole page, but the size of the head and the gap beside it stay.
            elif same and clear and follows:
                marked += mark(row)
    # A short chapter has its head on a few pages only, so the page number and the size of the other heads show it.
    for (place, _), reads in found.items():
        for _, sure, _, h, clear, row in reads:
            if sure and clear and row[0].role == 'text' and any(abs(h - height) <= (HEAD_MAX_SIZE - 1) * height for height in heights[place]):
                marked += mark(row)
    return marked


def _foot_mark(page, height):
    # Gives (line, the numbers beside it, its distance from the page foot) for a last row in small type with a few words, or None.
    shown = [ln for ln in page.lines if ln.role in ('text', 'page_number') and ln.text.strip()]
    text = [ln for ln in shown if ln.role == 'text' and not PAGE_NUMBER.fullmatch(ln.text.strip())]
    if len(text) < 2:
        return None
    ln = max(text, key=lambda ln: ln.box[1] + ln.box[3])
    row = [o for o in shown if min(o.box[1] + o.box[3], ln.box[1] + ln.box[3]) > max(o.box[1], ln.box[1])]
    # A line above the page number can be the end of the text, so the mark must be in the last row of the page.
    if (len(letters_of(ln.text)) < SHEET_LETTERS or len(_head_words(ln.text)) > FURNITURE_MAX_WORDS or ln.box[3] >= HEAD_SMALL * height
            or any(o.box[1] >= ln.box[1] + ln.box[3] for o in shown) or any(o is not ln and o in text for o in row)):
        return None
    return ln, [o for o in row if o is not ln], page.height - ln.box[1] - ln.box[3]


def _title_texts(book):
    # Gives the letters of the short lines of each of the first pages, because the title can stand in more than one line.
    return [letters_of(' '.join(ln.text for ln in page.lines if ln.text.strip() and len(_head_words(ln.text)) <= FURNITURE_MAX_WORDS)) for page in book.pages[:TITLE_PAGES]]


def _shared_letters(letters, title):
    return difflib.SequenceMatcher(None, letters, title, autojunk=False).find_longest_match(0, len(letters), 0, len(title)).size


def mark_sheet_marks(book):
    # The first page of each printed sheet has the sheet number with the short title at its foot, for the bookbinder.
    scales = book.point_scales()
    height = median([ln.box[3] * scales[page.number] for page in book.pages for ln in page.lines if ln.role == 'text' and len(ln.text.split()) >= BODY_WORDS], 0)
    found = []
    for page in book.pages:
        mark = _foot_mark(page, height / scales[page.number])
        if mark:
            found.append((page, *mark, letters_of(mark[0].text)))
    groups, titles = [], _title_texts(book)
    # OCR misreads a letter of the title on some pages, so the most frequent text collects the similar ones.
    for letters, _ in collections.Counter(item[4] for item in found).most_common():
        titled = any(_shared_letters(letters, title) >= SHEET_TITLE * len(letters) for title in titles)
        same = difflib.SequenceMatcher(None, '', letters, autojunk=False)
        group = []
        for item in found:
            same.set_seq1(item[4])
            if same.quick_ratio() >= HEAD_ALIAS_RATIO and same.ratio() >= HEAD_ALIAS_RATIO:
                group.append(item)
        found = [item for item in found if not any(item is taken for taken in group)]
        groups.append((group, titled))
    return sum(_mark_sheets(book, group, height, scales, titled) for group, titled in groups if len(group) >= SHEET_MARKS)


def mark_lone_sheet_marks(book):
    # A sheet number with the title in the row of a sure page number is a sheet mark, also when only one page has it.
    scales = book.point_scales()
    height = median([ln.box[3] * scales[page.number] for page in book.pages for ln in page.lines if ln.role == 'text' and len(ln.text.split()) >= BODY_WORDS], 0)
    # A note can have a word of any short line, so one mark needs the title in large type.
    large = []
    for page in book.pages[:TITLE_PAGES]:
        shown = [letters_of(ln.text) for ln in page.lines if ln.box[3] * scales[page.number] >= TITLE_SIZE * height and letters_of(ln.text)]
        large += [(page, ''.join(shown[a:b])) for a in range(len(shown)) for b in range(a + 1, min(a + TITLE_ROW, len(shown)) + 1)]
    found = []
    for page in book.pages:
        mark = _foot_mark(page, height / scales[page.number])
        if not mark or not SHEET_MARK.fullmatch(mark[0].text.strip()) or not any(o.role == 'page_number' for o in mark[1]):
            continue
        found.append((page, mark[0], letters_of(mark[0].text)))
    counts, short = collections.Counter(letters for _, _, letters in found), list(zip(book.pages, _title_texts(book)))
    marked = 0
    for page, ln, letters in found:
        # The whole title must stand in the mark, and OCR can misread a letter, but the author of many marks can lack the first name.
        named = any(p is not page and _shared_letters(letters, title) >= max(len(letters), len(title)) - 1 for p, title in large)
        if named or counts[letters] >= SHEET_MARKS and any(p is not page and _shared_letters(letters, title) >= len(letters) - 1 for p, title in short):
            ln.role = 'running_head'
            marked += 1
    return marked


def mark_order_marks(book):
    # The printer puts the sheet number and the number of the order at the foot of the first page of each sheet.
    found = collections.defaultdict(list)
    for page in book.pages:
        text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        last = max(text, key=lambda ln: ln.box[1], default=None)
        mark = ORDER_MARK.fullmatch(last.text.strip()) if last and len(text) > 1 and last.box[1] >= ORDER_FOOT * page.height else None
        if mark:
            tops = sorted(ln.box[1] for ln in text)
            steps = [b - a for a, b in zip(tops, tops[1:]) if b - a > last.box[3] / 2]
            # The last line of a paragraph and a table cell have the step and the type of the text.
            height = median([ln.box[3] for ln in text if len(ln.text.split()) >= BODY_WORDS], 0)
            # The last line of a note or of a small table has lines of the same small type close above it.
            small = last.box[3] <= ORDER_SMALL * height and not _ends_note(page, last, HEAD_SMALL * height, None)
            if (small or last.box[1] - tops[-2] >= NUMBER_GAP * median(steps, last.box[3])) and int(mark.group(2)):
                found[mark.group(2)].append((int(mark.group(1)), page.number, last))
    marked = 0
    for marks in found.values():
        # Each sheet has many pages, so numbers that go up faster are values or dates of the text.
        if len(marks) >= SHEET_MARKS and all(0 < SHEET_STEP * (b[0] - a[0]) <= b[1] - a[1] for a, b in zip(marks, marks[1:])):
            for _, _, ln in marks:
                ln.role = 'running_head'
            marked += len(marks)
    return marked + _mark_star_sheets(book)


def _mark_star_sheets(book):
    # The third page of a sheet has only its number with a star, such as "4*", and the other rules see only some of them.
    found = []
    for page in book.pages:
        shown = [ln for ln in page.lines if ln.text.strip()]
        last = max(shown, key=lambda ln: ln.box[1], default=None)
        mark = STAR_SHEET.fullmatch(last.text.strip()) if last and len(shown) > 1 and last.box[1] >= ORDER_FOOT * page.height else None
        # A cell of a table has words beside it, but a mark has only the page number.
        beside = mark and any(o is not last and len(letters_of(o.text)) > 1 and min(o.box[1] + o.box[3], last.box[1] + last.box[3]) > max(o.box[1], last.box[1]) for o in shown)
        if mark and not beside:
            found.append((int(mark.group(1)), page.number, last))
    # OCR can misread a number, so the longest row of numbers that go up with the sheets counts.
    rows = []
    for item in found:
        before = [row for row in rows if 0 < SHEET_STEP * (item[0] - row[-1][0]) <= item[1] - row[-1][1]]
        rows.append([*max(before, key=len, default=[]), item])
    best = max(rows, key=len, default=[])
    if len(best) < SHEET_MARKS or 2 * len(best) <= len(found):
        return 0
    # All sheets have the same number of pages, and values or exercises with a star come at any distance.
    starts = collections.Counter((size, number - (book.offset_at(number) or 0) - size * n) for n, number, _ in best for size in SHEET_PAGES)
    if starts.most_common(1)[0][1] < SHEET_MARKS:
        return 0
    lines = [ln for _, _, ln in best if ln.role == 'text']
    for ln in lines:
        ln.role = 'running_head'
    return len(lines)


def _lowest(page, scale, foot, room):
    # Only the last row can be a mark, and a line of a letter or two can be a misread page number beside it.
    shown = [ln for ln in page.lines if ln.role == 'page_number' or ln.role == 'text' and len(letters_of(ln.text)) >= 3]
    text = [ln for ln in shown if ln.role == 'text' and abs((page.height - ln.box[1] - ln.box[3]) * scale - foot) <= room]
    ln = max(text, key=lambda ln: ln.box[1] + ln.box[3], default=None)
    return None if ln is None or any(o.box[1] >= ln.box[1] + ln.box[3] for o in shown) else ln


def _ends_note(page, ln, height, number):
    # A line close below another small line ends a note or a list, but the exact number of the sheet shows a mark.
    lead = SHEET_LEAD.match(ln.text)
    return not (lead and int(lead[1]) == number) and any(
        o is not ln and o.role == 'text' and o.text.strip() and o.box[3] < height and 0 < ln.box[1] - o.box[1] <= NOTE_STEP * max(o.box[3], ln.box[3])
        and o.box[0] < ln.box[0] + ln.box[2] and ln.box[0] < o.box[0] + o.box[2] for o in page.lines)


def _next_sheet(number, at, known):
    # A sheet has some pages, so the number of a note, which starts again at one, is no next number of the series.
    before = max((page for page in known if page < at), default=None)
    last, start = (known[before], before) if before is not None else (1, 0)
    return 0 < number - last <= max(1, (at - start) / SHEET_STEP)


def _mark_sheets(book, group, height, scales, titled):
    def printed(page):
        # A scan can skip blank pages, but the printed page numbers count them.
        return page.number - (book.offset_at(page.number) or 0)
    starts = collections.Counter()
    for page, ln, beside, *_ in group:
        # A caption or a note can have numbers that go up too, so a mark without the title must have its number before its words.
        lead = SHEET_LEAD.match(ln.text)
        numbers = {n for text in [ln.text] + [o.text for o in beside] for n in _line_numbers(text)} if titled else {int(lead[1])} if lead else set()
        starts.update({(size, printed(page) - size * n) for size in SHEET_PAGES for n in numbers if n})
    (size, start), votes = starts.most_common(1)[0] if starts else ((0, 0), 0)
    if votes < (SHEET_MARKS if titled else SHEET_SERIES):
        return 0
    foot = median([place * scales[page.number] for page, _, _, place, _ in group if (printed(page) - start) % size == 0])
    there = [item for item in group if abs(item[3] * scales[item[0].number] - foot) <= SHEET_PLACE * height]
    sheets = [item for item in there if (printed(item[0]) - start) % size == 0]
    # A line that also stands on many other pages is no sheet mark.
    if 2 * len(sheets) <= len(there):
        return 0
    marked = 0
    for page, ln, beside, *_ in sheets:
        number = str((printed(page) - start) // size)
        if _ends_note(page, ln, height / scales[page.number], int(number)):
            continue
        for o in [ln] + [o for o in beside if o.role == 'text' and re.sub(r'\D', '', o.text) == number]:
            o.role = 'running_head'
            marked += 1
    # A misread page number beside the mark or a larger box hides some marks, but the known sheets give their pages.
    letters = collections.Counter(item[4] for item in sheets).most_common(1)[0][0]
    known = {printed(item[0]): (printed(item[0]) - start) // size for item in sheets}
    done = {item[0].number for item in sheets}
    same = difflib.SequenceMatcher(None, '', letters, autojunk=False)
    for page in book.pages:
        if page.number in done:
            continue
        at, scale = printed(page), scales[page.number]
        first = (at - start) % size == 0 and at > start
        near = _lowest(page, scale, foot, SHEET_PLACE * height)
        # The mark stands higher below a short page, and then its exact number and its words show it.
        ln = near or (_lowest(page, scale, foot, SHEET_HIGHER * height) if first else None)
        if ln is None or ln.box[3] * scale >= height or not letters_of(ln.text):
            continue
        lead = SHEET_LEAD.match(ln.text)
        if near is None and not (lead and int(lead[1]) == (at - start) // size and _alike(letters_of(ln.text), letters, HEAD_ALIAS_RATIO)
                                 and not re.search(r'[,.]\s*(?:\w{1,3}\.\s*)?\d+\W*$', ln.text)):
            continue
        if _ends_note(page, ln, height / scale, (at - start) // size if first else None):
            continue
        same.set_seq1(letters_of(ln.text))
        alike = same.ratio() if same.quick_ratio() >= SHEET_ALIKE else 0
        # The last sheets of a book can be shorter, so the same words after the next number are a mark on each page.
        if alike >= SHEET_ALIKE and first or alike >= HEAD_ALIAS_RATIO and SHEET_MARK.fullmatch(ln.text.strip()) and lead and _next_sheet(int(lead[1]), at, known):
            ln.role = 'running_head'
            marked += 1
    return marked


def _as_digits(text):
    return ''.join(DIGIT_LOOKS.get(c, c) for c in re.sub(r'[^\w|!]', '', text))


def mark_misread_numbers(book):
    # A short line at the place of the page numbers that reads as the expected number after the shape changes is that page number.
    if book.page_offset is None:
        return 0
    numbers = [(page, ln) for page in book.pages for ln in page.lines if ln.role == 'page_number']
    if len(numbers) < MIN_HEADS:
        return 0
    foot = 2 * sum(ln.box[1] > page.height / 2 for page, ln in numbers) > len(numbers)
    numbers = [(page, ln) for page, ln in numbers if (ln.box[1] > page.height / 2) == foot]
    # The page numbers of a book stand at one height, and at one place across the page for the odd and for the even pages.
    middle = median([(ln.box[1] + ln.box[3] / 2) / page.height for page, ln in numbers])
    size = median([ln.box[3] / page.height for page, ln in numbers])
    numbered = {page.number for page, _ in numbers}
    middles = {side: [(ln.box[0] + ln.box[2] / 2) / page.width for page, ln in numbers if page.number % 2 == side] for side in (0, 1)}
    # A book with numbers only on one side of the spread gives that place to the other side too.
    across = {side: median(middles[side] or middles[1 - side]) for side in (0, 1)}
    words = collections.Counter(w.lower() for page in book.pages for ln in page.lines if ln.role == 'text' for w in WORD_RE.findall(ln.text))
    marked = 0
    for page in book.pages:
        want = str(page.number - book.offset_at(page.number))
        text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        # The back matter after the last numbered page has no page numbers.
        if (page.number - book.offset_at(page.number) < 1 or not text or any(ln.role == 'page_number' for ln in page.lines)
                or book.page_last is not None and page.number > book.page_last):
            continue
        # Only the edge where the book prints its page numbers counts, so a chapter number at the other edge stays.
        ln = text[-1] if foot else text[0]
        alone = not any(o is not ln and o.box[1] < ln.box[1] + ln.box[3] and ln.box[1] < o.box[1] + o.box[3] for o in text)
        # A short line of the text or a chapter title stands at another place or is larger than the page numbers.
        away = abs((ln.box[1] + ln.box[3] / 2) / page.height - middle) / size
        there = (away <= NUMBER_PLACE and ln.box[3] / page.height <= NUMBER_SIZE * size + 1e-9
                 and abs((ln.box[0] + ln.box[2] / 2) / page.width - across[page.number % 2]) <= NUMBER_ACROSS)
        if not alone or not there or len(re.sub(r'\s', '', ln.text)) > len(want) + MISREAD_EXTRA or YEAR.fullmatch(ln.text) and len(want) < 4 and want not in ln.text:
            continue
        steps = [b.box[1] - a.box[1] for a, b in zip(text, text[1:]) if b.box[1] - a.box[1] > ln.box[3] / 2]
        beside = text[-2] if foot and len(text) > 1 else text[1] if len(text) > 1 else None
        # A few characters apart from the text at the place of the page number are the number, also when no digit is right.
        apart = beside is not None and abs(ln.box[1] - beside.box[1]) >= NUMBER_GAP * median(steps, 0)
        # Letters can be a word or a chapter number, so they go only where the nearest pages have their number.
        near = sum(n in numbered for n in range(page.number - NUMBER_NEAR, page.number + NUMBER_NEAR + 1)) >= NUMBERS_NEAR
        plain = re.sub(r'\W', '', ln.text)
        # A longer word of the book or a Roman number can be the end of the text, such as "Yes" or "XII".
        word = len(plain) > MISREAD_WORD or len(plain) == MISREAD_WORD and words[plain.lower()] > 1 or len(plain) > 1 and ROMAN.fullmatch(plain) and plain.isupper()
        letters = near and away <= LETTERS_PLACE and foot and any(map(str.isalpha, plain)) and not word and all(ord(c) < WORD_SIGNS for c in ln.text)
        # A full stop or a sign can show a value or the end of a sentence.
        sign = (letters or any(c.isdigit() for c in ln.text)) and not VALUE.search(ln.text.strip())
        if _as_digits(ln.text) == want or apart and sign and len(text) >= PAGE_BODY_LINES:
            ln.role = 'page_number' if _as_digits(ln.text) == want else 'marks'
            marked += 1
    return marked


def _chapter_number(text):
    m = re.fullmatch(r'\W*(\d{1,3})\W*', text.strip())
    return int(m.group(1)) if m else None


def mark_chapter_numbers(book):
    # The numbers of the chapters go up by one, so reads that agree with their place give the numbers that OCR misread.
    marks = [ln for page in book.pages for ln in page.lines if ln.role == 'chapter_mark']
    reads = [_chapter_number(ln.text) for ln in marks]
    steps = collections.Counter(n - k for k, n in enumerate(reads) if n is not None)
    step, votes = steps.most_common(1)[0] if steps else (0, 0)
    # A read out of order shows a gap, such as a chapter with a title line, so the order gives no numbers then.
    order = votes >= CHAPTER_VOTES and votes == sum(steps.values())
    for k, (ln, n) in enumerate(zip(marks, reads)):
        if order:
            ln.text = str(k + step)
            ln.words = [Word(ln.text, ln.box, ln.words[0].style if ln.words else '', ln.words[0].conf if ln.words else -1.0)]
        # A mark without a number, such as "J" for a large 3, is no text of the book.
        ln.role = 'text' if order or n is not None else 'marks'
    return len(marks) if order else sum(n is not None for n in reads)


def mark_title_numbers(book):
    # Gives the ids of the chapter numbers right above a title in large type, and removes the marks beside them.
    height = median([ln.box[3] for page in book.pages for ln in page.lines if ln.role == 'text' and len(ln.text.split()) >= BODY_WORDS], 0)
    found = set()
    for page in book.pages:
        shown = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        k = next((k for k, ln in enumerate(shown[:TITLE_ROW + 1]) if sum(c.isalpha() for c in ln.text) > 1), 0)
        top, title = shown[:k], shown[k] if shown else None
        numbers = [ln for ln in top if _chapter_number(ln.text)]
        if len(numbers) != 1 or not height or title.box[3] < TITLE_SIZE * height or len(title.text.split()) > HEAD_MAX_WORDS:
            continue
        number, (left, y, width, h) = numbers[0], title.box
        x, number_top, w, number_height = number.box
        # A number at a corner, far above the title or in the lower half of the page is no chapter number.
        if y > page.height / 2 or abs(x + w / 2 - left - width / 2) > h or not 0 < y - number_top <= h:
            continue
        # Without a known offset, a number above the count of the pages so far can only be a page number.
        value = _chapter_number(number.text)
        if value > page.number if book.page_offset is None else value == page.number - book.offset_at(page.number):
            continue
        others = [ln for ln in top if ln is not number]
        # A stray mark is a small letter in the row of the number but far from it, because "5 A" or a year is text.
        if not all(re.fullmatch(r'\W*\w?\W*', ln.text) and not re.search(r'\d', ln.text) and ln.text.lower() == ln.text and ln.text.isascii()
                   and min(ln.box[1] + ln.box[3], number_top + number_height) > max(ln.box[1], number_top)
                   and max(ln.box[0] - x - w, x - ln.box[0] - ln.box[2]) > h for ln in others):
            continue
        for ln in others:
            ln.role = 'marks'
        if number_height < h / 2:
            # A text layer can give a number in large type a small box on its title, and the number then looks like body text.
            number.box = (x, y - h, w, h)
        found.add(id(number))
    return frozenset(found)


def number_rows(found):
    # Gives the rows of rising numbers as lists of places, and the numbers 1 and 2 start a new part of the book.
    values = [n for n, _, _ in found]
    starts = [0]
    for k in range(1, len(found) - 1):
        # OCR can lose the 1 of a part, so three numbers in order start a part when the part before has them.
        again = values[k] < values[k - 1] and values[k] in values[starts[-1]:k] and values[k:k + 3] == list(range(values[k], values[k] + 3))
        if values[k:k + 2] == [1, 2] or again:
            starts.append(k)
    starts.append(len(found))
    return [[k + a for k in row] for a, b in zip(starts, starts[1:]) for row in _part_rows(found[a:b])]


def _part_rows(found):
    # The longest row comes first, and the numbers before and after it can make rows of their own.
    best = []
    for k, (n, _, _) in enumerate(found):
        # OCR can lose a number or two between two chapters.
        before = max((best[j] for j in range(k) if 1 <= n - found[j][0] <= SECTION_LOST + 1), key=len, default=[])
        best.append(before + [k])
    chain = max(best, key=len, default=[])
    if len(chain) < SECTION_NUMBERS:
        return []
    first, last = chain[0], chain[-1] + 1
    # A page number goes up with its page, but the chapters have more than one page.
    offsets = collections.Counter(found[k][0] - found[k][1] for k in chain)
    rows = [chain] if max(offsets.values()) * 2 <= len(chain) else []
    return rows + _part_rows(found[:first]) + [[k + last for k in row] for row in _part_rows(found[last:])]


def _bare_numbers(lines):
    # When most chapter numbers of a row have no marks, a dot or a quote mark beside another number is a speck.
    if 2 * sum(1 for ln in lines if ln.text.strip().isalnum()) <= len(lines):
        return
    for ln in lines:
        text = ln.text.strip(SPECKS)
        if text != ln.text and text.isalnum():
            ln.text = text
            style = next((w.style for w in ln.words if re.search(r'\w', w.text)), '')
            ln.words = [Word(text, _number_box(ln), style, max((w.conf for w in ln.words), default=-1.0))]


def _number_box(ln):
    # A speck beside a number is a word too, and it moves the middle of the line.
    boxes = [w.box for w in ln.words if w.box and re.search(r'\w', w.text)]
    if not boxes or len(boxes) == len(ln.words):
        return ln.box
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return (x, y, max(b[0] + b[2] for b in boxes) - x, max(b[1] + b[3] for b in boxes) - y)


def _roman_sections(alone):
    # Gives the ids of the roman chapter numbers in order, from the short lines alone between wide gaps.
    reads, arabic = [], {_chapter_number(ln.text) for _, ln in alone}
    for page, ln in alone:
        token, number = re.sub(r'\W', '', ln.text), _chapter_number(ln.text)
        # A book with roman parts can have arabic chapters, so a number with a neighbour in the book is no misread.
        if (ROMAN_LOOKS.fullmatch(token) or ROMAN_MISREAD.fullmatch(token)) and not (number and arabic & {number - 1, number + 1}):
            # A single "l" is a misread "I", and mixed letters such as "Vv" are a misread number.
            reads.append((_roman(token) if token != 'l' and ROMAN_LOOKS.fullmatch(token) and (token.isupper() or token.islower()) else None, page, ln))
    known = [k for k, read in enumerate(reads) if read[0]]
    ids, end = set(), -1

    def give(ln, number):
        # The marks beside a number, such as dashes, stay.
        ln.text = re.sub(r'\w+(?:\W+\w+)*', number, ln.text)
        parts = [w for w in ln.words if re.search(r'\w', w.text)]
        if len(parts) == 1:
            parts[0].text = re.sub(r'\w+(?:\W+\w+)*', number, parts[0].text)
        else:
            ln.words = [Word(ln.text, ln.box, ln.words[0].style if ln.words else '', ln.words[0].conf if ln.words else -1.0)]
    for chain in number_rows([reads[k] for k in known]):
        chain = [known[k] for k in chain]
        ids |= {id(reads[k][2]) for k in chain}
        small = [k for k in chain if reads[k][2].text.islower()]
        # OCR reads a few numbers in small letters, but a book can also print all its numbers so.
        capitals = 2 * len(small) < len(chain)
        for k in small if capitals else []:
            give(reads[k][2], roman_text(reads[k][0]))
        # A number that OCR misread, such as "11" for "III", takes the only free place in the order.
        gaps = [(b, reads[b][0] - 1, range(a + 1, b)) for a, b in zip(chain, chain[1:]) if reads[b][0] - reads[a][0] == 2]
        if reads[chain[0]][0] == 2 and chain[0] - 1 > end:
            gaps.append((chain[0], 1, range(chain[0] - 1, chain[0])))
        for _, value, between in gaps:
            lost = [reads[k][2] for k in between if not reads[k][0]]
            if len(lost) == 1:
                give(lost[0], roman_text(value) if capitals else roman_text(value).lower())
                ids.add(id(lost[0]))
        _bare_numbers([ln for _, _, ln in reads[chain[0]:chain[-1] + 1] if id(ln) in ids])
        end = chain[-1]
    return ids


def mark_section_numbers(book):
    # Gives the ids of the chapter numbers alone between wide gaps, and the ids of the ornaments that OCR read as numbers.
    steps = [b.box[1] - a.box[1] for page in book.pages for a, b in zip(page.lines, page.lines[1:])
             if len(a.text.split()) >= BODY_WORDS and len(b.text.split()) >= BODY_WORDS and b.box[1] > a.box[1]]
    found, reads, tops, places, close = [], [], [], [], []
    # The numbers at the left edge and at the right edge, first with a wide gap above them and then with a smaller one.
    sides = [(([], []), ([], [])) for _ in range(2)]
    step = median(steps, 0)
    for page in book.pages:
        shown = sorted((ln for ln in page.lines if ln.role in ('text', 'section_mark') and ln.text.strip()), key=lambda ln: ln.box[1])
        reads += [ln for ln in shown if ln.role == 'section_mark']
        first = _chapter_number(shown[0].text) if len(shown) > 1 else None
        # A page number that stays in the text is no sign of an ornament.
        if first and (book.page_offset is None or first != page.number - book.offset_at(page.number)):
            tops.append(shown[0])
        body = [ln for ln in shown if len(ln.text.split()) >= BODY_WORDS]
        if not body or not step:
            continue
        left = min(ln.box[0] for ln in body)
        right = max(ln.box[0] + ln.box[2] for ln in body)
        middle = (left + right) / 2
        for k, ln in enumerate(shown[:-1]):
            n = _chapter_number(ln.text)
            # The last line of a page can be its page number, so a chapter number has text below it.
            box = _number_box(ln) if n or ROMAN_LOOKS.fullmatch(re.sub(r'\W', '', ln.text)) else ln.box
            below, above = shown[k + 1].box[1] - ln.box[1], ln.box[1] - shown[k - 1].box[1] if k else float('inf')
            if min(abs(b[0] + b[2] / 2 - middle) for b in (box, ln.box)) > ln.box[3]:
                edge = next((e for e, off in enumerate((ln.box[0] - left, ln.box[0] + ln.box[2] - right)) if abs(off) <= SIDE_INDENT * step), None)
                if ln.role == 'text' and edge is not None and below >= SIDE_BELOW * step and above >= SIDE_BELOW * step:
                    rows = sides[edge][above < SECTION_GAP * step]
                    if n:
                        rows[0].append((n, page.number, ln))
                    elif box is not ln.box or ROMAN_LOOKS.fullmatch(ln.text.strip()):
                        rows[1].append((_roman(ln.text.strip().upper()), page.number, ln))
                continue
            if n and below >= SECTION_GAP * step and above >= SECTION_GAP * step:
                found.append((n, page.number, ln))
            elif n and ln.role == 'text' and below >= ROMAN_BELOW * step and above >= ROMAN_ABOVE * step:
                close.append((n, page.number, ln))
            if ln.role == 'text' and below >= ROMAN_BELOW * step and above >= ROMAN_ABOVE * step:
                places.append((page.number, ln))
    # An order of roman numbers can take an arabic read such as "11", so it comes first.
    roman = _roman_sections(places)
    for rows, others in (pair for wide, near in sides for pair in zip(wide, near)):
        # Chapter numbers at the edge stand under each other, and the numbers of a list or of an exercise make short rows.
        rows = [item for item in rows if item[0]]
        for chain in number_rows(rows):
            lines, numbers = [rows[k][2] for k in chain], [rows[k][0] for k in chain]
            # The exercises of a textbook stand on one page or have a step or a bracket, unlike most chapters.
            if (len(chain) < SIDE_NUMBERS or 2 * len({rows[k][1] for k in chain}) <= len(chain) or 2 * sum(b - a == 1 for a, b in zip(numbers, numbers[1:])) < len(chain)
                    or 2 * sum(ln.text.strip(' .').isalnum() for ln in lines) <= len(lines)):
                continue
            # A number with a smaller gap above it is sure when it is the only one that the order lacks between two pages.
            for a, b in zip(chain, chain[1:]):
                lost = [ln for n, number, ln in others if n == rows[a][0] + 1 == rows[b][0] - 1
                        and (rows[a][1], rows[a][2].box[1]) < (number, ln.box[1]) < (rows[b][1], rows[b][2].box[1])]
                lines += lost if len(lost) == 1 else []
            roman |= set(map(id, lines))
            # OCR reads a "V" as a small letter, but a book can also print all its numbers so.
            if 2 * sum(ln.text.islower() for ln in lines) < len(lines):
                for item in [x for ln in lines if ln.text.islower() for x in [ln, *ln.words]]:
                    item.text = item.text.upper()
    found = [f for f in found if id(f[2]) not in roman]
    ids, chance, end = set(), set(), (0, 0)
    for chain in number_rows(found):
        row = {id(found[k][2]) for k in chain}
        start, places = end, [(found[k][0], (found[k][1], found[k][2].box[1])) for k in chain]
        end = places[-1][1]
        # A number with a small gap below it is sure when it is the only one that the order lacks at its place.
        first = [ln for n, number, ln in close if n == 1 and places[0][0] == 2 and start < (number, ln.box[1]) < places[0][1]]
        for lost in [first] + [[ln for n, number, ln in close if n == a + 1 == b - 1 and low < (number, ln.box[1]) < high]
                               for (a, low), (b, high) in zip(places, places[1:])]:
            row |= {id(ln) for ln in lost if len(lost) == 1}
        ids |= row
        # The chapters of a book or a part start at 1, so another row can be a chance among the numbers of an ornament.
        if found[chain[0]][0] > 1 and len(first) != 1:
            chance |= row
        for a, b in zip(chain, chain[1:]):
            # One misread number between two neighbours, such as "1" for "11", takes the number that the order lacks.
            if b - a == 2 and found[b][0] - found[a][0] == 2:
                ln, number = found[a + 1][2], str(found[a][0] + 1)
                ln.text = re.sub(r'\d+', number, ln.text)
                for word in ln.words:
                    # The dashes beside a number are words too, and they stay.
                    word.text = re.sub(r'\d+', number, word.text)
                ids.add(id(ln))
        if id(found[chain[0]][2]) not in chance:
            _bare_numbers([found[k][2] for k in range(chain[0], chain[-1] + 1) if id(found[k][2]) in ids])
    for ln in reads:
        # A second read of a gap can be a speck, so only a number in its order is text.
        ln.role = 'text' if id(ln) in ids else 'marks'
    # OCR reads one ornament mostly as the same number, but a part of a book with a chapter 2 has a chapter 1 too.
    alone = {id(ln): _chapter_number(ln.text) for ln in [f[2] for f in found] + tops if ln.role == 'text'}
    counts = collections.Counter(alone.values())
    count = max(counts.values(), default=0)
    ornament = count >= SECTION_NUMBERS and count >= ORNAMENT_SHARE * len(alone) and count > 2 * counts[1]
    stray = set(alone) - (ids - chance) if ornament else set()
    return frozenset(ids - stray | roman), frozenset(stray)


def _confidence(line):
    return median([w.conf for w in line.words if w.conf >= 0], None)


def mark_noise(book):
    # A pattern or a frame that Tesseract read as text has a low confidence and repeats very few letters.
    marked = 0
    height = median([ln.box[3] for page in book.pages for ln in page.lines if ln.role == 'text' and ln.text.strip()])
    words = collections.Counter(w.lower() for page in book.pages for ln in page.lines if ln.role == 'text' for w in WORD_RE.findall(ln.text))
    for page in book.pages:
        for ln in page.lines:
            if ln.role == 'text' and ln.text.strip() and _picture_mark(ln, page.pictures, height, words):
                ln.role = 'marks'
                marked += 1
        texts = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        middle = median([ln.box[0] + ln.box[2] / 2 for ln in texts], page.width / 2)
        for ln in texts:
            if _attach_quote(ln, texts, height):
                ln.role = 'marks'
                marked += 1
                continue
            # A small line without letters in the middle of the text column is an ornament, not a word of the book.
            alone = not any(o is not ln and o.box[1] < ln.box[1] + ln.box[3] and ln.box[1] < o.box[1] + o.box[3] for o in texts)
            if (alone and not any(c.isalpha() or c.isspace() for c in ln.text.strip()) and ln.box[3] < ORNAMENT_SIZE * height
                    and abs(ln.box[0] + ln.box[2] / 2 - middle) < ln.box[3]):
                ln.role = 'marks'
                marked += 1
        for ln in page.lines:
            conf = _confidence(ln)
            letters = [c.lower() for c in ln.text if c.isalpha()]
            if ln.role == 'text' and conf is not None and conf < NOISE_CONF and len(letters) >= NOISE_LETTERS and len(set(letters)) <= NOISE_KINDS:
                ln.role = 'marks'
                marked += 1
    return marked


def _picture_mark(ln, pictures, height, words):
    # A small line in a drawing or on its edge goes only when no word of it is a word that the book has again.
    x, y, w, h = ln.box
    if h >= PICTURE_MARK_SIZE * height or len(ln.text.split()) > PICTURE_MARK_WORDS:
        return False
    near = any(px - height <= x and x + w <= px + pw + height and py - height <= y and y + h <= py + ph + height for px, py, pw, ph in (p.box for p in pictures))
    # A web address of a logo is text too, so its parts count as words.
    return near and not any(_plain_word(t, words) for t in re.split(r'[\s./#@]+', ln.text))


def _plain_word(token, words):
    # A label such as "NATURAL", "McCartney" or "1934" has the form of a word or a number, but a misread mark mixes them.
    t = token.strip(PUNCTUATION)
    if words[t.lower()] > 1 or re.fullmatch(r'\d+(?:[.,/–-]\d+)*', t):
        return True
    parts = re.split(r"['’]", t)
    cases = [''.join('U' if c.isupper() else 'l' for c in p) for p in parts]
    return len(t) >= 2 and all(p.isalpha() for p in parts) and all(re.fullmatch(r'(?:U?l+)+|U+', c) for c in cases)


def _attach_quote(ln, texts, height):
    # Puts a small line of quote marks into the text line of its row, at its place among the words, and returns True.
    marks = ''.join(ln.text.split())
    if not marks or not set(marks) <= QUOTE_MARKS or len(marks) > 3 or ln.box[3] >= QUOTE_SIZE * height:
        return False
    x, y, w, h = ln.box
    middle = x + w / 2

    def overlap(o):
        return min(y + h, o.box[1] + o.box[3]) - max(y, o.box[1])
    hosts = [o for o in texts if o is not ln and o.role == 'text' and any(c.isalnum() for c in o.text) and overlap(o) > 0
             and o.box[0] - 2 * h <= middle <= o.box[0] + o.box[2] + 2 * h]
    if not hosts:
        return False
    host = max(hosts, key=overlap)
    tokens = host.text.split()
    # A repaired line has no word boxes, so nothing gives the place of the mark.
    if len(tokens) != len(host.words) or not all(wd.box for wd in host.words):
        return False
    k = sum(1 for wd in host.words if wd.box[0] + wd.box[2] / 2 < middle)
    touch = QUOTE_TOUCH * host.box[3]
    after = host.words[k].box[0] - (x + w) if k < len(tokens) else touch
    before = x - (host.words[k - 1].box[0] + host.words[k - 1].box[2]) if k > 0 else touch
    # A mark after a word can be near the next word too, so the mark goes onto the nearer word.
    if after < touch and after <= before:
        host.words[k].text = tokens[k] = marks + tokens[k]
    elif before < touch:
        host.words[k - 1].text = tokens[k - 1] = tokens[k - 1] + marks
    else:
        host.words.insert(k, Word(marks, ln.box, '', ln.words[0].conf if ln.words else -1.0))
        tokens.insert(k, marks)
    host.text = ' '.join(tokens)
    return True


# A running head with a page number is short, and a book has it on many pages.
NUMBERED_HEAD_WORDS = 10
MIN_HEADS = 3
# A part number or a list mark can repeat on two pages by chance, but this many roman page numbers have one offset.
MIN_ROMAN_PAGES = 3
# A part of the book with its own page offset shows it on this many of so many pages, because some pages have no number.
PART_PAGES = 4
PART_SPAN = 10
# A scan can have a few pages twice, so the printed numbers of the next part can start this many pages lower.
PART_REPEAT = 4
# A scan skips at most this many printed pages between two parts, because one misread digit moves the numbers by ten or more.
PART_SKIP = 7
ROMAN = re.compile(r'[^\w\s]*\s*([ivxlcIVXLC]{1,7})\s*[^\w\s]*')
ROMAN_VALUES = (('M', 1000), ('CM', 900), ('D', 500), ('CD', 400), ('C', 100), ('XC', 90), ('L', 50), ('XL', 40),
                ('X', 10), ('IX', 9), ('V', 5), ('IV', 4), ('I', 1))
# The letters and the shapes that OCR gives for a roman number alone in its line.
ROMAN_LOOKS = re.compile(r'[IVXLCivxlc1]{1,7}')
# OCR reads "I" as "Į" and "VIII" as "vm", and only a free place in the order shows such a number.
ROMAN_MISREAD = re.compile(r'(?=.*[Įįm])[IVXivx1lĮįm]{1,5}')
# The marks that a speck beside a number gives, but not "*", which can be a footnote mark.
SPECKS = ' .,:;|_~`\'"„“”‘’‚•·'
# A running head without a readable page number has the same gap to the text as the heads with a page number.
HEAD_MATCH = 0.7


def find_footers(pages):
    # A footer is the last line of a page that is only a number, or whose words without the numbers end two or more pages.
    def key(line):
        return ' '.join(re.sub(r'\d+', ' ', line[4]).split()).casefold()
    lasts = {number: max(lines, key=lambda line: line[1]) for number, (_, _, lines) in pages if lines}
    counts = collections.Counter(key(line) for line in lasts.values())
    return {number for number, line in lasts.items() if not key(line) or counts[key(line)] > 1}


def _end_numbers(text):
    # Returns the numbers at the ends of a line, or a number alone between marks as in "— 12 —", but a dialogue dash does not count.
    alone = re.fullmatch(r'[^\w\s]*\s*([0-9]{1,4})\s*[^\w\s]*', text.strip())
    if alone:
        return {int(alone.group(1))}
    tokens = text.split()
    # A superscript digit is a digit for isdigit but not for int, so only plain digits count.
    return {int(d) for d in (re.sub(r'\W', '', t) for t in tokens[:1] + tokens[-1:]) if re.fullmatch(r'[0-9]{1,4}', d)}


def roman_text(value):
    out = ''
    for letters, step in ROMAN_VALUES:
        count, value = divmod(value, step)
        out += letters * count
    return out


def _roman(token):
    # Only the normal form counts, so that a word of capitals such as "CIVIL" is not a number.
    value, rest = 0, token.upper()
    for letters, step in ROMAN_VALUES:
        while rest.startswith(letters):
            value, rest = value + step, rest[len(letters):]
    return value if value and not rest and roman_text(value) == token.upper() else None


def roman_values(text):
    # Returns the values of a line that is only a roman number; OCR often reads a small i as l, so that reading counts too.
    m = ROMAN.fullmatch(text.strip())
    if not m:
        return set()
    token = m.group(1)
    return {v for v in (_roman(token), _roman(token.replace('l', 'i'))) if v}


def _capitals(text):
    # Tells whether most letters of a line are capitals, as in many running heads.
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isupper() for c in letters) * 2 > len(letters)


def _next_part(before, after):
    # Tells if the printed numbers can go on from one part to the next, and not only by a misread digit.
    end, start = before[1] - before[2], after[0] - after[2]
    if start <= end:
        # A main text that starts at page 1 after a preface with its own numbers is no repeat of pages.
        return start > end - PART_REPEAT and start > PART_REPEAT
    # A page of the PDF can have two printed pages, and a scan can skip a few blank pages.
    return start - end <= 2 * (after[0] - before[1]) + PART_SKIP


def offset_parts(marks):
    # Gives (first page, last page, offset) of each part of the book with its own offset, from {page: the offsets that its numbers give}.
    order, runs = sorted(marks), []
    for k, page in enumerate(order):
        if runs and runs[-1][2] in marks[page]:
            runs[-1][1], runs[-1][3] = page, runs[-1][3] + 1
            continue
        near = collections.Counter(d for other in order[k:k + PART_SPAN] if other < page + PART_SPAN for d in marks[other])
        # One page without its number ends no part, also when another number on the pages goes up with them.
        if runs and near[runs[-1][2]] >= PART_PAGES:
            continue
        offset, count = max(((d, near[d]) for d in marks[page]), key=lambda item: item[1], default=(0, 0))
        if count >= PART_PAGES:
            runs.append([page, page, offset, 1])
    total = collections.Counter()
    for _, _, offset, count in runs:
        total[offset] += count
    # An offset that comes back shows that the pages between are misread.
    runs = [r for r in runs if not any(a[2] == b[2] != r[2] and a[1] < r[0] and r[1] < b[0] and total[a[2]] > r[3] for a in runs for b in runs)]
    # The printed numbers only go up in a book, so the parts with the most pages in such an order win over chance numbers.
    best = []
    for run in runs:
        before = max((b for b in best if b[1][-1][2] == run[2] or _next_part(b[1][-1], run)), key=lambda b: b[0], default=(0, []))
        best.append((before[0] + run[3], before[1] + [tuple(run[:3])]))
    out = []
    for first, last, offset in max(best, key=lambda b: b[0], default=(0, []))[1]:
        if out and out[-1][2] == offset:
            out[-1] = (out[-1][0], last, offset)
        else:
            out.append((first, last, offset))
    return tuple(out)


# A page number in the side margin, with the bar beside it, which OCR can read as a letter or as the digit 1.
SIDE_NUMBER = re.compile(r'(?!.*[§№])[^\w\s]*\s*[IĮl]?\W*(\d{1,5})\W*[IĮl]?\W*', re.ASCII)
# This many near pages have their number at the same place, with numbers that go up with the pages.
SIDE_PAGES = 3
# The first line of the text has at most this many usual line steps to the next line, but a running head has more.
SIDE_STEP = 1.35
# This many numbers that stand alone at one side show the place of the page numbers in the margin.
MARGIN_PAGES = 8
# A page with fewer full lines does not show the edges of its text.
MARGIN_LINES = 5
MARGIN_NUMBER = re.compile(r'\W*(\d{1,4})\W*', re.ASCII)
# A misread number has as many letters as a number, and OCR reads the bar as signs without letters.
MARGIN_LETTERS = 4
MARGIN_BAR = re.compile(r'[\W_]+')
# The bar and the number stand at most this many line heights above and below the usual height of the numbers.
MARGIN_ABOVE, MARGIN_BELOW = 2, 3
# The gap between the text and the margin is at least this part of the line height.
MARGIN_GAP = 0.75
# A plain number, a list mark or a plain word can be text, so it needs the bar as a second sign.
MARGIN_PLAIN = re.compile(r'[(\[„“"«]*(?:\d+|[^\W\d_]+)[.,;:!?)\]“”"»]*')
MARGIN_DASH = re.compile(r'[-–—]')
# This part of the other lines leaves the margin free.
SIDE_FREE = 0.9


def _side_values(digits):
    # The bar beside the number can be read as the digit 1, so the number without it counts too.
    return {int(d) for d in (digits, digits[1:] if digits[0] == '1' else '', digits[:-1] if digits[-1] == '1' else '') if 0 < len(d) <= 4}


def _side_number(page, foot=False):
    # Gives the digits of a number in the margin beside the first or last line, its (line, words) and the row text, or None.
    text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
    if len(text) <= PAGE_BODY_LINES or not all(w.box for ln in text for w in ln.words):
        return None
    first = max(text, key=lambda ln: ln.box[1]) if foot else min(text, key=lambda ln: ln.box[1])
    height = median([ln.box[3] for ln in text])
    row = [ln for ln in text if abs(ln.box[1] - first.box[1]) < 0.75 * height]
    rest = sorted((ln for ln in text if ln not in row), key=lambda ln: ln.box[1])
    if len(rest) < PAGE_BODY_LINES or any(ln.text.split() != [w.text for w in ln.words] for ln in row):
        return None
    steps = [b.box[1] - a.box[1] for a, b in zip(rest, rest[1:]) if b.box[1] - a.box[1] > height / 2]
    # Many small notes make the usual step small, so the step below the next line counts too.
    gap = min(ln.box[1] for ln in row) - rest[-1].box[1] if foot else rest[0].box[1] - max(ln.box[1] for ln in row)
    if gap > SIDE_STEP * max(median(steps, height), steps[-1 if foot else 0] if steps else 0):
        return None
    lefts, rights = sorted(ln.box[0] for ln in rest), sorted(ln.box[0] + ln.box[2] for ln in rest)
    k = int((1 - SIDE_FREE) * len(rest))
    left, right = lefts[k] - height / 2, rights[-1 - k] + height / 2
    for outside in (lambda w: w.box[0] + w.box[2] <= left, lambda w: w.box[0] >= right):
        cut = [(ln, [w for w in ln.words if outside(w)]) for ln in row]
        words = sorted((w for _, found in cut for w in found), key=lambda w: w.box[0])
        kept = ' '.join(w.text for ln, found in cut for w in ln.words if not any(w is f for f in found))
        m = SIDE_NUMBER.fullmatch(' '.join(w.text for w in words))
        if m and WORD_RE.search(kept):
            return m.group(1), [(ln, found) for ln, found in cut if found], letters_of(kept)
    return None


def _end_offsets(book, foot):
    # Gives {page: offset} of the page numbers in the last or the first line, where near pages have the same offset.
    offsets = {}
    for page in book.pages:
        text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        last = max(text, key=lambda ln: ln.box[1] + ln.box[3], default=None) if foot else min(text, key=lambda ln: ln.box[1], default=None)
        if last is not None and len(last.text.split()) <= NUMBERED_HEAD_WORDS and not YEAR.fullmatch(last.text):
            offsets[page.number] = {page.number - v for v in _end_numbers(last.text)}
    out = {}
    for page in book.pages:
        near = collections.Counter(d for n in range(page.number - REPEAT_SPAN, page.number + REPEAT_SPAN + 1) for d in offsets.get(n, ()))
        best, count = max(near.items(), key=lambda item: item[1], default=(None, 0))
        # The count has the page itself too.
        if count > SIDE_PAGES:
            out[page.number] = best
    return out


def cut_side_numbers(book):
    # A page number in the side margin can be in one line with the text, so only the number goes; returns {page: number}.
    found = {page.number: side for page in book.pages if (side := _side_number(page))}
    # A year below a text is no page number.
    low = {page.number: side for page in book.pages if page.number not in found and (side := _side_number(page, foot=True)) and not YEAR.fullmatch(side[0])}
    found.update(low)
    # A running head repeats, so its line is no text beside a number.
    heads = collections.Counter(letters for _, _, letters in found.values())
    found = {number: side for number, side in found.items() if heads[side[2]] < SIDE_PAGES}
    offsets = {number: {number - v for v in _side_values(side[0])} for number, side in found.items()}
    count = {number: collections.Counter(d for other, diffs in offsets.items() if other != number and abs(other - number) <= REPEAT_SPAN for d in diffs)
             for number in found}
    # The digits 121 can be 21 with a bar, and the offset of most pages of the book shows the right number.
    whole = collections.Counter(d for diffs in offsets.values() for d in diffs)
    sure = {number: max((d for d in diffs if count[number][d] >= SIDE_PAGES), key=lambda d: (count[number][d], whole[d], -d), default=None) for number, diffs in offsets.items()}
    out, feet, heads = {}, _end_offsets(book, True), _end_offsets(book, False)
    for number, (digits, cut, _) in found.items():
        offset = sure[number]
        # The last line can end with the item itself, so the number of the head counts first there.
        known = heads.get(number, feet.get(number)) if number in low else feet.get(number)
        if known is not None and offset != known:
            # The page has its number at another place, so the number in the margin is an item, a poem or a year of the text.
            out[number] = number - known
            continue
        if offset is None:
            # A misread number keeps most of its digits, and the pages near it give the true one.
            near = [d for other, d in sure.items() if d is not None and abs(other - number) <= REPEAT_SPAN and (other in low) == (number in low)]
            offset = next((d for d, n in collections.Counter(near).most_common() if n >= SIDE_PAGES
                           and any(_near_number(str(v), str(number - d)) or str(number - d).startswith(str(v)) for v in _side_values(digits))), None)
        if offset is None:
            continue
        out[number] = number - offset
        for ln, words in cut:
            if len(words) == len(ln.words):
                ln.text = str(number - offset)
            _cut_words(ln, words, 'page_number')
    return _cut_margin_rest(book, out)


def _cut_margin_rest(book, out):
    # The numbers that stand alone in the margin show its place, and there a misread number and the bar below it are no text.
    scales, edges, found = book.point_scales(), {}, []
    for page in book.pages:
        full = [ln.box for ln in page.lines if len(ln.words) >= BODY_WORDS]
        if len(full) < MARGIN_LINES:
            continue
        scale = scales[page.number]
        left, right, height = median([b[0] for b in full]) * scale, median([b[0] + b[2] for b in full]) * scale, median([b[3] for b in full]) * scale
        edges[page.number] = left, right, height
        for ln in page.lines:
            m = MARGIN_NUMBER.fullmatch(ln.text)
            x, y, w, _ = (v * scale for v in ln.box)
            # A number above or below the text is in no margin, because the text has lines on both sides of its height.
            if m and ln.role in ('text', 'page_number') and (x + w <= left - height / 2 or x >= right + height / 2) and min(b[1] for b in full) * scale < y - height / 2 < max(b[1] for b in full) * scale - 2 * height:
                found.append((page.number, page.number - int(m[1]), x >= right, x, x + w, y))
    # A page with its number at the top or at the foot has an item or a verse number in the margin.
    feet, heads = _end_offsets(book, True), _end_offsets(book, False)
    found = [item for item in found if heads.get(item[0], feet.get(item[0], item[1])) == item[1]]
    count = collections.Counter(item[:2] for item in found)
    # Only numbers that go up with the pages near them are page numbers.
    found = [item for item in found if sum(count[item[0] + d, item[1]] for d in range(-REPEAT_SPAN, REPEAT_SPAN + 1) if d) >= SIDE_PAGES]
    first = {}
    for item in found:
        first.setdefault(item[0], item)
    places = {side: [median([item[k] for item in found if item[2] == side]) for k in (3, 4, 5)] for side in (False, True) if sum(item[2] == side for item in found) >= MARGIN_PAGES}
    for page in book.pages if places else ():
        if page.number not in edges:
            continue
        offset = _nearest(first, page.number, 1)[1]
        # The outer margin changes its side with each page, and at the other side only an indented page has words outside.
        outer = _nearest(first, page.number, 2)[2]
        cuts = [(ln, side, words, number) for ln in page.lines if ln.role in ('text', 'page_number') and all(w.box for w in ln.words) for side, place in places.items() if side == outer
                for words, number in [_margin_words(ln, side, place, edges[page.number], scales[page.number], str(page.number - offset))] if words]
        # A cropped page has its number at another height, and the bar stands close below it.
        height, usual = edges[page.number][2], places[outer][2] if outer in places else 0
        def beside(ln, at):
            return -MARGIN_ABOVE * height <= ln.box[1] * scales[page.number] - at <= MARGIN_BELOW * height
        # The same number can stand in the text far from the usual place.
        exact = [cut for cut in cuts if cut[3]]
        exact = [cut for cut in exact if beside(cut[0], usual)] or exact
        cuts = [cut for cut in cuts if any(beside(cut[0], at) for at in [ln.box[1] * scales[page.number] for ln, _, _, _ in exact] or [usual])]
        texts = [''.join(w.text for w in (words[::-1] if side else words)) for _, side, words, _ in cuts]
        bars = any(len(text) > 1 and MARGIN_BAR.fullmatch(text) for text in texts)
        # A page has one number, so with the right number or with a second candidate the other words are text.
        rest = [] if exact or page.number in out else [k for k, text in enumerate(texts) if not MARGIN_BAR.fullmatch(text) and (bars or not MARGIN_PLAIN.fullmatch(text))]
        rest = min(rest, key=lambda k: abs(cuts[k][0].box[1] * scales[page.number] - usual), default=None)
        for k, (ln, side, words, number) in enumerate(cuts):
            # A dash before a capital letter starts a speech.
            speech = MARGIN_DASH.fullmatch(texts[k]) and not side and len(ln.words) > 1 and ln.words[1].text.lstrip('„“"«(')[:1].isupper()
            if speech or not number and k != rest and not MARGIN_BAR.fullmatch(texts[k]):
                continue
            _cut_words(ln, words, 'page_number' if number else 'running_head')
            out.setdefault(page.number, page.number - offset)
    return out


def _nearest(items, number, step):
    # Gives the item of the nearest page, with step 2 only from pages on the same side of the sheet.
    last = max(abs(n - number) for n in items)
    return next((items[n] for d in range(0, last + 1, step) for n in (number - d, number + d) if n in items), (0, 0, None))


def _margin_words(ln, side, place, edges, scale, want):
    # Gives the words at one end of the line that stand in the margin, and if they are the number of the page.
    left, right, height = edges
    words = []
    for k, w in enumerate(ln.words[::-1] if side else ln.words):
        x, end = w.box[0] * scale, (w.box[0] + w.box[2]) * scale
        outside = (x + end) / 2 > right if side else (x + end) / 2 < left
        # A piece of the bar can stand closer to the text, and after a hyphen it is no dash.
        piece = side and MARGIN_BAR.fullmatch(w.text) and k + 1 < len(ln.words) and ln.words[-k - 2].text.endswith('-')
        there = piece or x <= place[1] + height / 2 and end >= place[0] - height / 2
        if not outside or not there or not (len(w.text) <= MARGIN_LETTERS or MARGIN_BAR.fullmatch(w.text)):
            break
        words.append(w)
    rest = [w.box for w in ln.words if not any(w is o for o in words)]
    if words and rest:
        near = words[-1].box
        gap = near[0] - max(b[0] + b[2] for b in rest) if side else min(b[0] for b in rest) - near[0] - near[2]
        text, outer = ''.join(w.text for w in (words[::-1] if side else words)), ln.words[-1].box if side else ln.words[0].box
        # A word of the text stands closer to the next word, and its outer edge is at another place than the edge of the numbers.
        exact = abs((outer[0] + outer[2] if side else outer[0]) * scale - place[side]) <= height / 2 and not (len(text) == 1 and MARGIN_BAR.fullmatch(text))
        bar = MARGIN_BAR.fullmatch(text) and (len(text) > 1 or side and ln.words[-2].text.endswith('-'))
        if gap * scale < MARGIN_GAP * height and not exact and not bar and text != want:
            return [], False
    # The words of the right margin come from the outer end, so a number in two pieces needs the reading order.
    text = ''.join(w.text for w in (words[::-1] if side else words))
    # The mark of a list after the number, as in "12)", shows an item and not the number of the page.
    return words, text == want or re.fullmatch(r'[\W_]+%s[^\w.)]*|%s[^\w.)]+' % (want, want), text) is not None


def _cut_words(ln, words, role):
    if len(words) == len(ln.words):
        ln.role = role
        return
    # The word list of the line is a new one, because the saved model keeps the old one.
    ln.words = [w for w in ln.words if not any(w is f for f in words)]
    left, right = min(w.box[0] for w in ln.words), max(w.box[0] + w.box[2] for w in ln.words)
    ln.box, ln.text = (left, ln.box[1], right - left, ln.box[3]), ' '.join(w.text for w in ln.words)


def _numbered_heads(pages, known=None):
    # Returns the lines of the running heads and page numbers, the counts of heads and numbers, and the page offset with its last page.
    known = known or {}
    tops, numbers, ends, footers = {}, {}, {number: {value} for number, value in known.items()}, find_footers(pages)
    for number, (_, _, lines) in pages:
        if len(lines) < MIN_PAGE_LINES:
            continue
        first = min(lines, key=lambda line: line[1])
        row = sorted((line for line in lines if line[1] < first[1] + first[3] / 2), key=lambda line: line[0])
        below = [line[1] for line in lines if line[1] >= first[1] + first[3] / 2 and is_word_line(line[4])]
        text = ' '.join(str(line[4]) for line in row)
        # The first line beside a known number is text of the page, also when it ends with a number.
        if len(text.split()) <= NUMBERED_HEAD_WORDS and below and number not in known:
            tops[number] = (row, text, min(below) - first[1])
        last = max(lines, key=lambda line: line[1] + line[3])
        if re.fullmatch(r'\W*\d{1,4}\W*', str(last[4])):
            # A small number under the text, as the signature mark of the printer, is not text either.
            small = last[3] < BODY_MIN * median([line[3] for line in lines]) and not YEAR.fullmatch(str(last[4]))
            numbers[number] = (last, int(re.sub(r'\D', '', str(last[4]))), small)
        elif number in footers and number not in known and len(str(last[4]).split()) <= NUMBERED_HEAD_WORDS:
            # A footer that repeats, with the series name and the page number at one end, gives the offset too; a footnote does not repeat.
            ends[number] = _end_numbers(str(last[4]))
    # The printed page number differs from the page of the PDF by the same offset on all pages of a part.
    marks = {number: {number - v for v in _end_numbers(text)} for number, (_, text, _) in tops.items()}
    for number, values in [(number, {v}) for number, (_, v, _) in numbers.items()] + list(ends.items()):
        marks[number] = marks.get(number, set()) | {number - v for v in values}
    offsets = collections.Counter([number - v for number, (_, text, _) in tops.items() for v in _end_numbers(text)]
                                  + [number - v for number, (_, v, _) in numbers.items()]
                                  + [number - v for number, found in ends.items() for v in found])
    offset, count = offsets.most_common(1)[0] if offsets else (0, 0)
    if count < MIN_HEADS:
        offset = None
    parts = offset_parts(marks) if offset is not None else ()
    # A book with one offset keeps the most frequent one, which also counts pages far from the others.
    parts = parts if len(parts) > 1 else ()
    at = Book(None, offset, page_parts=parts).offset_at
    sure = {number for number, (_, text, _) in tops.items() if offset is not None and number - at(number) in _end_numbers(text)}
    heads, gap = set(), 0
    if offset is not None and len(sure) >= MIN_HEADS:
        y = median([tops[n][0][0][1] for n in sure])
        height = median([tops[n][0][0][3] for n in sure])
        gap = median([tops[n][2] for n in sure])
        caps = median([_capitals(tops[n][1]) for n in sure])
        # OCR can misread the small page number, so a line at the same place, gap and case as the sure heads is a head too.
        heads = sure | {n for n, (row, text, below) in tops.items()
                        if abs(row[0][1] - y) <= height and abs(row[0][3] - height) <= HEAD_MATCH * height and below >= HEAD_MATCH * gap and _capitals(text) == caps}
    feet = {number for number, (_, v, small) in numbers.items() if offset is not None and number - v == at(number) or small}
    out = []
    for number, (_, _, lines) in pages:
        if number in feet:
            out.append(numbers[number][0])
        if number in heads:
            row = tops[number][0]
            # The marks just under the head, as a rule, go with it, but a short first line of text with many quotes stays.
            out += [line for line in lines if any(line is r for r in row) or line[1] < row[0][1] + HEAD_MATCH * gap and not is_word_line(line[4])]
    # The page list stops at the last page with a printed number, because the back matter after it often has no numbers.
    numbered = set() if offset is None else sure | {n for n in feet if numbers[n][1] == n - at(n)} | {n for n, found in ends.items() if n - at(n) in found}
    romans, roman = _front_numbers(pages, min(numbered, default=None))
    return out + [line for line, _ in romans.values()], len(heads), len(feet), (offset, max(numbered, default=None), roman, parts)


def _front_numbers(pages, first):
    # The front matter before the first arabic page number can have roman numbers, alone at the foot or at the top of a page.
    found = {}
    for number, (_, _, lines) in pages:
        # A part title page has few lines, and its large number is a heading, so only a page of text with a small number counts.
        if first is None or number >= first or len(lines) < MIN_PAGE_LINES:
            continue
        height = median([line[3] for line in lines])
        for line in (min(lines, key=lambda line: line[1]), max(lines, key=lambda line: line[1] + line[3])):
            values = roman_values(str(line[4]))
            if values and line[3] <= height:
                found[number] = (line, values)
    offsets = collections.Counter(number - v for number, (_, values) in found.items() for v in values)
    offset, count = offsets.most_common(1)[0] if offsets else (None, 0)
    if count < MIN_ROMAN_PAGES:
        return {}, None
    found = {number: item for number, item in found.items() if number - offset in item[1]}
    lower = sum(ROMAN.fullmatch(str(line[4]).strip()).group(1).islower() for line, _ in found.values()) * 2 >= len(found)
    return found, (offset, lower)


def numbered_lines(pages, dpis, known=None):
    # Large pages render at a lower DPI, so the search gets the boxes in points, and it gives back the lines of the caller.
    views = []
    for number, (width, height, lines) in pages:
        scale = point_scale(dpis.get(number))
        # The rounding keeps equal pixel places equal, so the choice of the last line does not change.
        views.append((number, (width * scale, height * scale, [(*(round(v * scale, 3) for v in line[:4]), line[4], line) for line in lines])))
    found, heads, feet, offset = _numbered_heads(views, known)
    return [view[5] for view in found], heads, feet, offset


def _spread_corners(page):
    # Gives (edge, side, line) for the outermost line of each half of the scan, when it stands alone in its row at the outer edge.
    lines = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
    for side in (0, 1):
        half = [ln for ln in lines if (ln.box[0] + ln.box[2] / 2 > page.width / 2) == bool(side)]
        for edge in ('top', 'foot') if len(half) > 1 else ():
            ln = min(half, key=lambda ln: ln.box[1]) if edge == 'top' else max(half, key=lambda ln: ln.box[1] + ln.box[3])
            middle = (ln.box[0] + ln.box[2] / 2) / page.width
            alone = not any(o is not ln and o.box[1] < ln.box[1] + ln.box[3] and ln.box[1] < o.box[1] + o.box[3] for o in half)
            if alone and (middle > 1 - SPREAD_EDGE if side else middle < SPREAD_EDGE):
                yield edge, side, ln


def _near_number(text, want):
    # One wrong digit of two or more is a misread number, but a year or a chapter number differs more.
    digits = _as_digits(text)
    return digits == want or len(digits) == len(want) > 1 and sum(a != b for a, b in zip(digits, want)) == 1


def mark_spread_numbers(book):
    # A scan of two printed pages has two numbers that go up by two, so one offset for the book does not find them.
    wide = [page for page in book.pages if page.width > page.height > 0]
    if 2 * len(wide) < len(book.pages):
        return 0
    corners = [(page, *corner) for page in wide for corner in _spread_corners(page)]
    starts, singles = collections.defaultdict(set), collections.defaultdict(set)
    reads = [(page, edge, side, ln, int(re.sub(r'\D', '', ln.text))) for page, edge, side, ln in corners if re.fullmatch(r'\W*[0-9]{1,4}\W*', ln.text)]
    for page, edge, side, _, value in reads:
        starts[edge, side, value - side - 2 * page.number].add(page.number)
    for page in wide:
        for ln in page.lines:
            if re.fullmatch(r'\W*[0-9]{1,4}\W*', ln.text):
                singles[int(re.sub(r'\D', '', ln.text)) - page.number].add(page.number)
    # Pages that the scan skips change the start, but chance numbers do not give one start on both sides of many pages.
    good = {(edge, start) for edge, _, start in starts if all(len(starts.get((edge, side, start), ())) >= SPREAD_PAGES for side in (0, 1))}
    sure = [(page, edge, side, ln, value - side - 2 * page.number) for page, edge, side, ln, value in reads if (edge, value - side - 2 * page.number) in good]
    if not sure:
        return 0
    edge = collections.Counter(item[1] for item in sure).most_common(1)[0][0]
    sure = [item for item in sure if item[1] == edge]
    found = {item[0].number for item in sure}
    # Numbers that go up by one with the scans are the page numbers, so the others count something else, such as exercises.
    if 2 * len(found) < len(wide) or 2 * max(map(len, singles.values())) >= len(found):
        return 0
    size = median([ln.box[3] / page.height for page, _, _, ln, _ in sure])
    places = [median([(ln.box[1] + ln.box[3] / 2) / page.height for page, _, s, ln, _ in sure if s == side]) for side in (0, 1)]
    across = [median([(ln.box[0] + ln.box[2] / 2) / page.width for page, _, s, ln, _ in sure if s == side]) for side in (0, 1)]
    marked, outer = 0, {id(ln) for _, at, _, ln in corners if at == edge}
    for page, side, ln in [(page, side, ln) for page in wide for ln in page.lines if ln.role == 'text' and ln.text.strip() for side in (0, 1)]:
        there = (abs((ln.box[1] + ln.box[3] / 2) / page.height - places[side]) <= SPREAD_PLACE * size
                 and abs((ln.box[0] + ln.box[2] / 2) / page.width - across[side]) <= NUMBER_ACROSS and ln.box[3] / page.height <= NUMBER_SIZE * size)
        if not there:
            continue
        start = min(sure, key=lambda item: abs(item[0].number - page.number))[4]
        want = str(start + side + 2 * page.number)
        # A mark of the scan edge can stand below the number, so the expected number counts there too, but a misread one does not.
        if _as_digits(ln.text) == want or id(ln) in outer and _near_number(ln.text, want):
            ln.role = 'page_number'
            marked += 1
    return marked


def _table_lines(page):
    # The rows of a table are text of the page, so a page with only a table is no short page.
    out = []
    for table in page.pictures:
        x, y, w, h = table.box
        # The numbers of the cells are no page numbers.
        out += [(x, y + k * h // len(table.rows), w, h // len(table.rows), re.sub(r'\d', '', ' '.join(row)), None) for k, row in enumerate(table.rows or ())]
    return out


def mark_numbered_heads(book):
    # The heads with the printed page number give the page offset, so the page list of the book points to printed pages.
    for page in book.pages:
        for ln in page.lines:
            # A loaded model can have the roles of an older version, so this search starts again from the text.
            if ln.role in ('running_head', 'page_number'):
                ln.role = 'text'
    side = cut_side_numbers(book)
    spread = mark_spread_numbers(book)
    pages = [(page.number, (page.width, page.height, [(*ln.box, ln.text, ln) for ln in page.lines if ln.role != 'page_number'] + _table_lines(page))) for page in book.pages]
    found, heads, feet, (book.page_offset, book.page_last, book.page_roman, book.page_parts) = numbered_lines(pages, {page.number: page.dpi for page in book.pages}, side)
    if spread:
        # A page of the PDF has two printed pages here, so an offset is only chance and gives a wrong page list.
        book.page_offset, book.page_last, book.page_roman, book.page_parts = None, None, None, ()
    for line in found:
        ln = line[5]
        if ln is not None and ln.role == 'text':
            ln.role = 'page_number' if PAGE_NUMBER.fullmatch(ln.text) or roman_values(ln.text) else 'running_head'
    return len(side) + spread + heads + feet
