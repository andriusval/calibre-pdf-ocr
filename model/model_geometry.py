# The measures of the book model in points: the lines, the line steps, the margins and the columns of a page.

import collections
import functools
import re
import unicodedata

from calibre_plugins.pdf_ocr.page.common import median

# A line whose words are this many times as high as the words of the body text, with few words, is a heading.
HEAD_SIZE = 1.25
HEAD_MAX_WORDS = 15
# Lines with this many words or more give the statistics of the body text.
BODY_WORDS = 4
REPEAT_SPAN = 8
PAGE_NUMBER = re.compile(r'\W*\d{1,4}\W*')
# The year alone below a poem can be in small type, but it is no footnote and no signature mark of the printer.
YEAR = re.compile(r'\W*(?:1[5-9]|20)\d\d\W*', re.ASCII)
NOTE_START = re.compile(r'^(\d{1,3}|[*†‡§])(?:[ .)]*[\'‘“„"«]?[^\W\d_]|\s+[\d(„"«])')
# A page with this many body lines has enough text to show its own type size.
PAGE_BODY_LINES = 5
EDGE_TYPE = 0.9
# In a list with space between its items, the lines inside an item have at most this part of the usual step.
CLOSE_STEP = 0.65
CLOSE_LINES = 10
# Notes are in smaller type than this part of the body type, so they are no lines of an item.
CLOSE_TYPE = 0.8
CLOSE_SHARE = 0.02
# At least this part of the close lines go on in lower case, and at most this part of the lines after a wide step.
CLOSE_LOWER = 0.5
WIDE_LOWER = 0.15
# The lines over a gutter at the foot or the top of a page are at most this part of its body lines.
EDGE_RUN_PART = 4
# The type of those lines differs from the body type by at least this part of it.
BAND_SIZE = 0.06
# The ends of an OCR line box can go this part of the line height into a narrow gutter.
EDGE_SHARE = 0.75
# A mark above a capital or a tail below the line makes the word box taller by about this part of the capital height.
MARK_EXTENT = 0.25
# A word of small letters without stems has about this part of the capital height.
SMALL_EXTENT = 0.72
SMALL_LETTERS = set('acemnorsuvwxząęų')
TAIL_LETTERS = set('gjpqyąęįųĄĘĮŲÇŞçşQ,;')
# Two lines of one title differ less than this part in type size, but capitals with swashes differ more.
SAME_TYPE = 0.2
SWASH_TYPE = 1.5
# Swashes make a word taller but not wider, so the letters of one title have about the same width.
SWASH_WIDTH = 1.25
NARROW_LETTERS, WIDE_LETTERS = set('IĮJ'), set('MW')
# At least this part of the lines of the shorter column stand beside a line of the other column.
SIDE_SHARE = 0.5


def quantile(values, q, default=0.0):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))] if values else default


def letters_of(text):
    return ''.join(c.lower() for c in text if c.isalpha())


# The rules measure the same words again and again.
@functools.lru_cache(maxsize=100000)
def _extent(text):
    # Gives the height of the word box as a part of the capital height, from the letters of the word.
    top = SMALL_EXTENT if set(text) <= SMALL_LETTERS | set('.,;-') else 1.0
    if any(c.isupper() and any(unicodedata.combining(m) == 230 for m in unicodedata.normalize('NFD', c)) for c in text):
        top += MARK_EXTENT
    return top + (MARK_EXTENT if TAIL_LETTERS & set(text) else 0)


def _letter_width(ln):
    # Gives the mean width of a capital letter of the line, where a narrow letter or a space counts as a part of a letter.
    return ln.width / max(1, sum(0.35 if not c.isalpha() else 0.5 if c in NARROW_LETTERS else 1.3 if c in WIDE_LETTERS else 1 for c in ln.text))


def same_type(a, b):
    # True when two title lines have one type size; the marks of capitals such as "Ė" do not count.
    if abs(a.size - b.size) <= SAME_TYPE * b.size or abs(a.capital - b.capital) <= SAME_TYPE * b.capital:
        return True
    # Capitals with long strokes make some words much taller, so lines in capitals with one edge or one middle are one title.
    lined = abs(a.left - b.left) <= b.height / 2 or abs(a.left + a.right - b.left - b.right) <= b.height
    wide, narrow = sorted((_letter_width(a), _letter_width(b)), reverse=True)
    return (a.text.isupper() and b.text.isupper() and lined and wide <= SWASH_WIDTH * narrow
            and max(a.capital, b.capital) <= SWASH_TYPE * min(a.capital, b.capital))


class LineMeasures:
    # A text line of the model in points, with the facts that the paragraph rules use.
    def __init__(self, page, line, scale):
        x, y, w, h = line.box
        self.page, self.line = page, line
        self.left, self.top, self.width, self.height = x * scale, y * scale, w * scale, h * scale
        self.right, self.bottom = self.left + self.width, self.top + self.height
        self.text = line.text.strip()
        self.words = len(self.text.split())
        # The median word height ignores a single tall letter, such as Į, that makes the box of a body line taller.
        heights = [wd.box[3] * scale for wd in line.words if wd.box and re.search(r'[^\W\d_]{2,}', wd.text)]
        self.size = median(heights, self.height)
        words = [wd for wd in line.words if wd.box and re.search(r'[^\W\d_]{2,}', wd.text)]
        # A text layer gives each word the box of its line, so then the letters of the whole line count.
        whole = len({(wd.box[1], wd.box[3]) for wd in words}) == 1
        self.capital = median([wd.box[3] * scale / _extent(self.text if whole else wd.text) for wd in words], self.size)
        self.edges = (None, None)
        # The part of the page, a column or a band of full lines, that the line is in.
        self.part = page
        self.above = self.below = None
        self.next = None


def line_step(steps, height):
    # A list of sayings has more space between the items than inside them; gives the step inside, or None for other books.
    usual = median([step for step, *_ in steps], 1.4 * height)
    near = [item for item in steps if 0.5 * height < item[0] <= CLOSE_STEP * usual]
    # A page with mostly close lines is prose beside poems, such as a preface, and shows no space between items.
    count, inside = (collections.Counter(page for *_, page in items) for items in (steps, near))
    close = [(step, text) for step, text, size, page in near if size >= CLOSE_TYPE * height and 2 * inside[page] <= count[page]]
    if len(close) < max(CLOSE_LINES, CLOSE_SHARE * len(steps)):
        return None
    # In a typescript with double spaces and close notes, the text goes on in lower case after a wide step too.
    wide = [text for step, text, *_ in steps if step > CLOSE_STEP * usual]
    if _lower_share([text for _, text in close]) < CLOSE_LOWER or _lower_share(wide) > WIDE_LOWER:
        return None
    return median([step for step, _ in close])


def _lower_share(texts):
    return sum(text[:1].islower() for text in texts) / max(1, len(texts))


def line_stats(lines):
    body = [ln for ln in lines if ln.words >= BODY_WORDS]
    height = median([ln.height for ln in body], 10.0)
    size = median([ln.size for ln in body], height)
    pitches = []
    for a, b in zip(body, body[1:]):
        step = b.top - a.top
        if a.page is b.page and 0 < step < 3 * height:
            pitches.append(step)
    # The last line of an item is often one word, so the search for close lines uses the short lines too.
    steps = [(b.top - a.top, b.text, b.height, b.page.number) for a, b in zip(lines, lines[1:]) if a.page is b.page and 0 < b.top - a.top < 3 * height]
    return height, size, line_step(steps, height) or median(pitches, 1.4 * height)


def _gutters(lines, height):
    return gutter_span(lines, height)[0]


def gutter_span(lines, height):
    # Gives the gutters and the top and bottom of the lines between them, because a band over the columns has no gutter.
    found = _gutter_search(lines, height)
    if found:
        # A few lines over the gutter at the top or the foot, such as a title or a footnote, are outside the columns.
        body = sorted((ln for ln in lines if ln.words >= BODY_WORDS), key=lambda ln: ln.top)
        inside = [any(ln.left < g < ln.right for g in found) for ln in body]
        top = next((k for k, c in enumerate(inside) if not c), len(body))
        foot = len(body) - next((k for k, c in enumerate(reversed(inside)) if not c), len(body))
        if top >= foot:
            return found, float('-inf'), float('inf')
        return (found, body[top].top if top else float('-inf'),
                max(ln.bottom for ln in body[top:foot]) if foot < len(body) else float('inf'))
    none = ([], float('-inf'), float('inf'))
    # Footnotes or a title across the whole page cross the gutter, but only as a run of lines at the foot or the top.
    body = sorted((ln for ln in lines if ln.words >= BODY_WORDS and ln.left + EDGE_SHARE * height < ln.right - EDGE_SHARE * height), key=lambda ln: ln.top)
    if len(body) < 2 * PAGE_BODY_LINES:
        return none
    start, end, edge = min(ln.left for ln in body), max(ln.right for ln in body), EDGE_SHARE * height
    cover = [0] * (int(end - start) + 1)
    for ln in body:
        for x in range(int(ln.left + edge - start), int(ln.right - edge - start)):
            cover[x] += 1
    inner = range(len(cover) // 5, len(cover) - len(cover) // 5)
    if not inner:
        return none
    low = min(cover[k] for k in inner)
    first = next(k for k in inner if cover[k] == low)
    last = next((k for k in range(first, inner.stop) if cover[k] != low), inner.stop)
    # The middle of the lowest run is clear of the line ends at both sides of the gutter.
    x = start + (first + last) / 2
    crossed = [k for k, ln in enumerate(body) if ln.left + edge < x < ln.right - edge]
    half = len(body) / 2
    # A short footnote among the long ones does not cross, so the whole band from the first crossed line to the edge goes.
    top = max((k + 1 for k in crossed if k < half), default=0)
    foot = min((k for k in crossed if k >= half), default=len(body))
    if not crossed or top + len(body) - foot > len(body) // EDGE_RUN_PART:
        return none
    band, rest = body[:top] + body[foot:], body[top:foot]
    # Footnotes have smaller type and a title larger type, but text below a picture has the type of the body.
    size = lambda lines: median([getattr(ln, 'size', ln.bottom - ln.top) for ln in lines], 0)
    if not rest or abs(size(band) - size(rest)) < BAND_SIZE * size(rest):
        return none
    edges = {id(ln) for ln in band}
    return _gutter_search([ln for ln in lines if id(ln) not in edges], height), rest[0].top, max(ln.bottom for ln in rest)


def _gutter_search(lines, height):
    # A gutter is a gap between columns that no body line crosses, and each column beside it has body lines of its own.
    body = [ln for ln in lines if ln.words >= BODY_WORDS]
    if len(body) < 2 * PAGE_BODY_LINES:
        return []
    start, end = min(ln.left for ln in body), max(ln.right for ln in body)
    steps = int(end - start) + 1
    cover, boxes = [0] * steps, [0] * steps
    # OCR boxes of two columns can touch over a narrow gutter, so only the middle of each line covers the page.
    edge = EDGE_SHARE * height
    body = [ln for ln in body if ln.left + edge < ln.right - edge]
    for ln in body:
        for x in range(int(ln.left + edge - start), int(ln.right - edge - start)):
            cover[x] += 1
        for x in range(int(ln.left - start), int(ln.right - start)):
            boxes[x] += 1
    # A title or a long line over two columns crosses the gutter, so a few lines may cross it.
    limit = max(1, len(body) // 20)
    gaps, touch, x = [], [], 0
    while x < steps:
        if cover[x] <= limit:
            y = x
            while y < steps and cover[y] <= limit:
                y += 1
            if x > 0 and y < steps and y - x >= 0.5 * height:
                gaps.append(start + (x + y) / 2)
                touch.append(min(boxes[x:y]) > limit)
            x = y
        x += 1
    edges = [start - 1] + gaps + [end + 1]
    # A column of page numbers or of short words, as in a table of contents, is not a column of text.
    while len(edges) > 2:
        columns = [[ln for ln in body if a <= ln.left + edge and ln.right - edge <= b] for a, b in zip(edges, edges[1:])]
        counts = [len(c) for c in columns]
        if min(counts) < PAGE_BODY_LINES:
            k = counts.index(min(counts))
            k = k if k == len(counts) - 1 else k + 1
        else:
            # Text that goes around a picture can touch at a gap too, but the lines of two columns are at the same height.
            apart = [k for k in range(len(columns) - 1) if touch[k] and _side_by_side(columns[k], columns[k + 1]) < SIDE_SHARE * min(counts[k], counts[k + 1])]
            if not apart:
                break
            k = apart[0] + 1
        del edges[k]
        del touch[k - 1]
    return edges[1:-1]


def _side_by_side(left, right):
    # A tall line can stand beside two short lines, so the side with fewer such lines gives the count.
    def beside(one, other):
        return sum(1 for a in one if any(min(a.bottom, b.bottom) > max(a.top, b.top) for b in other))
    return min(beside(left, right), beside(right, left))


def page_parts(page, lines, pictures, height, scale):
    # Gives the parts of a page in reading order: a band of lines over all columns, then each column below it.
    gutters = _gutters(lines, height)
    if not gutters:
        return [(page, lines, pictures)]
    edge = EDGE_SHARE * height
    parts, run = [], []

    def column(ln):
        return sum(1 for g in gutters if ln.left + ln.width / 2 > g)

    def close_run():
        for k in range(len(gutters) + 1):
            part = [ln for ln in run if column(ln) == k]
            if part:
                parts.append(part)
        run.clear()
    wide = []
    for ln in sorted(lines, key=lambda ln: ln.top):
        if any(ln.left + edge < g < ln.right - edge for g in gutters):
            close_run()
            wide.append(ln)
            continue
        if wide:
            parts.append(wide)
            wide = []
        run.append(ln)
    close_run()
    if wide:
        parts.append(wide)
    out = []
    for part in parts:
        token = object()
        for a, b in zip(part, part[1:]):
            a.below = b.above = b.top - a.top
            a.next = b
        for ln in part:
            ln.part = token
        part[-1].next = None
        out.append([page, part, []])
    for item in pictures:
        # A picture goes with the part that has its middle in its width and is nearest to its top.
        p = item[1]
        middle, top = (p.box[0] + p.box[2] / 2) * scale, item[0]
        near = [o for o in out if min(ln.left for ln in o[1]) <= middle <= max(ln.right for ln in o[1])] or out
        best = min(near, key=lambda o: 0 if o[1][0].top <= top <= o[1][-1].bottom else min(abs(o[1][0].top - top), abs(o[1][-1].bottom - top)))
        best[2].append(item)
    return [(page, part, sorted(pics, key=lambda item: item[0])) for page, part, pics in out]


def body_edges(lines, height):
    # The margins of a page are the edges of most of its body lines, so a short or a centred line does not move them.
    body = [ln for ln in lines if ln.words >= BODY_WORDS]
    if len(body) < 3:
        return None, None
    # The notes at the foot can be wider than the text and have more lines, but a poem in small type inside the text counts.
    full = [ln for ln in body if ln.height >= EDGE_TYPE * height]
    right = quantile([ln.right for ln in full], 0.8) if full else 0
    # Verse and titles have no common right edge, so they do not give the margins of the text below them.
    if len(full) >= PAGE_BODY_LINES and 2 * sum(abs(ln.right - right) <= height for ln in full) >= len(full):
        foot = max(ln.top for ln in full)
        body = [ln for ln in body if ln.top <= foot]
    return quantile([ln.left for ln in body], 0.2), quantile([ln.right for ln in body], 0.8)
