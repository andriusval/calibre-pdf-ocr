# The book model from the text layer of a PDF, so that a PDF with text gets the same blocks as an OCR book.

import collections
import html
import os
import re
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr.model import book_model, model_geometry
from calibre_plugins.pdf_ocr.page.common import DPI, PAGE_XML_RE, XML_ZOOM as ZOOM, word_core
from calibre_plugins.pdf_ocr import conversion_cache
from calibre_plugins.pdf_ocr.language import own_letters

FONT_RE = re.compile(r'<fontspec id="(\d+)" size="(-?\d+)" family="([^"]*)"')
TEXT_RE = re.compile(r'<text top="(-?\d+)" left="(-?\d+)" width="(\d+)" height="(\d+)" font="(\d+)">(.*?)</text>', re.S)
TAG_RE = re.compile(r'<(/?)([bi])>|<[^>]+>|([^<]+)')
# Parts of one line overlap by this part of the lower part, and a gap of three letter heights separates two columns.
SAME_ROW = 0.5
COLUMN_GAP = 3
# A word in a gap of a line covers this part of the line height, so a line at a different height stays apart.
SAME_LINE = 0.8
# The word gaps of an old OCR layer are mostly below this part of the height.
WORD_GAP_MAX = 1.0
# A wide word gap of a justified line is at most this many times the usual wide gap of its page.
GAP_REACH = 3
# Words of one OCR line join over scan dirt, but a gap of more heights than this is a gap between columns.
TWIN_GAP = 8
# A part of a row this many times higher than its usual part is a large initial, not a line.
TALL_PART = 1.5
# The gutter search of the elements looks at bands of this many letter heights, so that a table above the columns hides no gutter.
WALL_BAND = 10
# A line can start this part of its height above the line beside it.
WALL_ROOM = 0.25
# A letter that the book has this many times as a word can stand alone before the next word.
INITIAL_WORD = 5
QUOTES_AND_COMMAS = '"\'„“”«»‚‘’(),;:!?'
# A large initial is one letter, maybe with quotes, and its line starts within this many line heights of it.
INITIAL = re.compile(r'\W*[^\W\d_]\W*')
INITIAL_GAP = 2
# The font box of a large initial can start this many line heights below the top of its first line.
INITIAL_RISE = 1.2
# The box of a large initial can reach this part of a line height into the lines beside it.
INITIAL_OVER = 0.3
# A gap this part of the height between two parts is a space between words.
WORD_GAP = 0.15


def _runs(inner, base):
    # Gives (text, style) pieces of a text element, with the style of its tags and of its font name.
    bold, italic, out = 'b' in base, 'i' in base, []
    for m in TAG_RE.finditer(inner):
        if m.group(2):
            on = not m.group(1)
            if m.group(2) == 'b':
                bold = on or 'b' in base
            else:
                italic = on or 'i' in base
        elif m.group(3):
            out.append((html.unescape(m.group(3)), ('b' if bold else '') + ('i' if italic else '')))
    return out


def _font_style(family):
    family = family.lower()
    return ('b' if re.search(r'bold|black|heavy|semibold', family) else '') + ('i' if re.search(r'italic|oblique', family) else '')


class _Box:
    # The gutter search reads the measures of a model line, so a part of a row gives them.
    def __init__(self, left, top, right, bottom, words):
        self.left, self.right, self.width, self.words = left, right, right - left, words
        self.top, self.bottom = top, bottom


def _rows(items, gap, gutters=None, twins=False, walls=(), whole=False):
    rows = []
    for left, top, w, h, runs in items:
        for row in rows:
            # Old OCR layers give each word its own top and height, so the test uses the overlap, not the top.
            over = min(row[3], top + h) - max(row[1], top)
            # Most rows of a page are above or below the part, and the cheap test skips the gap measures for them.
            if over < SAME_ROW * min(h, row[3] - row[1]):
                continue
            # A large initial covers some lines beside it, but only the first of them starts at its top.
            low = min(h, row[3] - row[1])
            if whole and max(h, row[3] - row[1]) > TALL_PART * low and abs(top - row[1]) > low:
                tall = ''.join(t for t, _ in runs) if h > row[3] - row[1] else ''.join(t for p in row[4] if p[2] > TALL_PART * low for t, _ in p[3])
                if INITIAL.fullmatch(tall.strip()):
                    continue
            # A row of a few parts can be higher than one line, so only the coarse join uses the higher of the two.
            limit = gap * (max if gutters is not None else min)(h, row[3] - row[1])
            # An OCR program gives all words of its line the same top and height, so wide gaps from scan dirt do not split the line.
            twin = twins and (top, h) in row[5]
            near = left - row[2] <= limit and row[0] - (left + w) <= limit
            far = max(left - row[2], row[0] - (left + w)) > TWIN_GAP * max(h, row[3] - row[1])
            twin = twin and not far
            # A gutter stops a join only beside the columns, so a footnote over the whole page stays one line.
            crossed = any(min(row[0], left) < x < max(row[2], left + w) and y0 <= top < y1 for x, y0, y1 in (*(gutters or ()), *walls))
            if (near or twin) and not crossed:
                row[0], row[1], row[2], row[3] = min(row[0], left), min(row[1], top), max(row[2], left + w), max(row[3], top + h)
                row[4].append((left, w, h, runs, top))
                row[5].add((top, h))
                break
        else:
            rows.append([left, top, left + w, top + h, [(left, w, h, runs, top)], {(top, h)}])
    return rows


def _walls(items):
    # Elements of whole lines show the gutters before any join, because a narrow gutter is no wider than a word gap.
    height = model_geometry.median(item[3] for item in items) if items else 0
    if not height:
        return ()
    # A table or a title over the columns crosses a gutter, so each band of the page looks for its own gutters.
    band, walls = WALL_BAND * height, []
    start, end = min(item[1] for item in items), max(item[1] for item in items) + 1
    for y0 in range(int(start), int(end), int(band)):
        y1 = y0 + int(band)
        boxes = [_Box(x, y, x + w, y + h, len(''.join(t for t, _ in runs).split())) for x, y, w, h, runs in items if y0 <= y < y1]
        found, top, bottom = model_geometry.gutter_span(boxes, height)
        walls += [(x, max(y0, top), min(y1, bottom)) for x in found]
    return tuple(walls)


def _strands(items):
    # An OCR program can write one column after the other, so words that follow each other in a row are one line.
    out = []
    for left, top, w, h, runs in items:
        last = out[-1] if out else None
        if last and min(last[1] + last[3], top + h) - max(last[1], top) >= SAME_ROW * min(h, last[3]) and left - last[0] - last[2] >= -h:
            low = max(last[1] + last[3], top + h)
            last[1] = min(last[1], top)
            last[2], last[3] = max(last[2], left + w - last[0]), low - last[1]
            last[4] = [*last[4], (' ', ''), *runs]
        else:
            out.append([left, top, w, h, list(runs)])
    return out


def _long_walls(strands):
    # A short piece of a column has too few lines for the search, so a gutter goes on to the next line that crosses it.
    walls = []
    height = model_geometry.median([strand[3] for strand in strands], 0)
    boxes = [_Box(x, y, x + w, y + h, len(''.join(t for t, _ in runs).split())) for x, y, w, h, runs in strands]
    found, top, bottom = model_geometry.gutter_span(boxes, height) if height else ([], 0, 0)
    # A column of a few lines is in no band with enough lines, so the whole page gives gutters too.
    for x, y0, y1 in (*_walls(strands), *((x, top, bottom) for x in found)):
        crossed = sorted((top, h) for left, top, w, h, _ in strands if left < x < left + w)
        # A title or a table row stays whole, also between the columns.
        starts = [float('-inf')] + [top + h / 2 for top, h in crossed]
        ends = [top - WALL_ROOM * h for top, h in crossed] + [float('inf')]
        walls += [(x, a, b) for a, b in zip(starts, ends) if a < b and a < y1 and b > y0]
    return tuple(walls)


def _inside_part(row, y):
    # A tall row can hold a large initial beside lines below its top line, so only a part of normal height takes the word.
    normal = model_geometry.median([p[2] for p in row[4]], 0)
    return any(p[4] <= y <= p[4] + p[2] and p[2] <= TALL_PART * normal for p in row[4])


def _absorb(rows):
    # A word in smaller type, such as an "I" of another font, can sit lower, but inside its line it is a part of it.
    hosts, gone = [], set()
    for r in sorted(rows, key=lambda r: r[1] - r[3]):
        text = ''.join(t for item in r[4] for t, _ in item[3]).strip()
        host = next((q for q in hosts if q[0] <= r[0] and r[2] <= q[2] and q[1] <= r[1] and r[3] <= q[3] and r[3] - r[1] < q[3] - q[1]
                     and _inside_part(q, (r[1] + r[3]) / 2)), None) if 0 < len(text) <= 3 else None
        if host is None:
            hosts.append(r)
            continue
        host[1], host[3] = min(host[1], r[1]), max(host[3], r[3])
        host[4].extend(r[4])
        host[5] |= r[5]
        gone.add(id(r))
    return [r for r in rows if id(r) not in gone]


def _fill_gaps(rows):
    # Words of one height join over a wide gap, so a word a pixel lower in this gap can stay a row of its own.
    gone = set()
    for r in rows:
        for q in rows:
            low = min(r[3] - r[1], q[3] - q[1])
            if (q is r or id(q) in gone or not q[0] < r[0] < r[2] < q[2] or min(r[3], q[3]) - max(r[1], q[1]) < SAME_LINE * low
                    or max(r[3] - r[1], q[3] - q[1]) > TALL_PART * low or any(p[0] < r[2] and r[0] < p[0] + p[1] for p in q[4])):
                continue
            q[1], q[3] = min(q[1], r[1]), max(q[3], r[3])
            q[4].extend(r[4])
            q[5] |= r[5]
            gone.add(id(r))
            break
    return [r for r in rows if id(r) not in gone]


def _part_gaps(rows):
    # Gives the gaps between the parts of each row as a part of their height.
    for row in rows:
        parts = sorted(row[4], key=lambda p: p[0])
        for a, b in zip(parts, parts[1:]):
            yield max(0, b[0] - a[0] - a[1]) / max(1, min(a[2], b[2]))


def _items(page_xml, fonts):
    # Gives (left, top, width, height, runs) of each text element.
    items = []
    for m in TEXT_RE.finditer(page_xml):
        top, left, w, h = (int(v) for v in m.groups()[:4])
        items.append((left, top, w, h, _runs(m.group(6), fonts.get(m.group(5), ''))))
    return items


def _spaces(items):
    # A born-digital PDF can give a space as an element of its own, so the next part of the row starts with that space.
    out, space = [], None
    for left, top, w, h, runs in items:
        text = ''.join(t for t, _ in runs)
        if text and not text.strip():
            space = (left, top)
            continue
        # The space element can stand a pixel higher or lower than the words of its row.
        if space and abs(top - space[1]) <= h / 2 and 0 <= left - space[0] <= h and not text[:1].isspace():
            w, left, runs = w + left - space[0], space[0], [(' ', runs[0][1] if runs else '')] + list(runs)
        space = None
        out.append((left, top, w, h, runs))
    return out


def _large_initials(items):
    # Gives the large letters that stand beside two or more lines, because a join would mix the words of these lines.
    height = model_geometry.median([item[3] for item in items], 0)
    out = []
    for cap in items:
        left, top, w, h, runs = cap
        if h <= TALL_PART * height or not INITIAL.fullmatch(''.join(t for t, _ in runs).strip()):
            continue
        tops = [item[1] for item in items if item is not cap and item[3] <= TALL_PART * height
                and -INITIAL_OVER * height <= item[0] - left - w < INITIAL_GAP * height and top - INITIAL_RISE * height <= item[1] < top + h]
        if tops and max(tops) - min(tops) > height / 2:
            out.append(cap)
    return out


def _page_lines(items):
    items = [item for item in _spaces(items) if ''.join(t for t, _ in item[4]).strip() and item[2] > 0]
    # A layer with an element for each word comes from an OCR program, which gives the words of a line the same top and height.
    twins = model_geometry.median(len(''.join(t for t, _ in item[4]).split()) for item in items) <= 1
    # Only in a layer of whole lines, a large initial stands beside its lines.
    walls = _long_walls(_strands(items)) if twins else _walls(items)
    initials = _large_initials(items) if twins else []
    items = [item for item in items if item not in initials]
    # Parts close together are one line of a column, and the gutters between them stop the wider joins.
    near = _rows(items, WORD_GAP_MAX, walls=walls, whole=not twins)
    height = model_geometry.median(r[3] - r[1] for r in near) if near else 0
    boxes = [_Box(r[0], r[1], r[2], r[3], sum(len(''.join(t for t, _ in p[3]).split()) for p in r[4])) for r in near]
    # pdftohtml joins the words of a normal line, so the word gaps of the page set how far the wider join goes.
    gaps = sorted(_part_gaps(near))
    reach = min(COLUMN_GAP, GAP_REACH * gaps[int(0.9 * (len(gaps) - 1))]) if gaps else 0
    found, top, bottom = model_geometry.gutter_span(boxes, height) if height else ([], 0, 0)
    # The walls of a layer of words already know which lines cross a gutter.
    gutters = [(x, top, bottom) for x in found if not twins or all(abs(x - wall[0]) > height for wall in walls)]
    rows = _fill_gaps(_absorb(_rows(items, max(reach, WORD_GAP_MAX), gutters, twins, walls, not twins) if reach > WORD_GAP_MAX or twins else near))
    for left, top, w, h, runs in initials:
        # The letter goes before the lines beside it, and later into the first word of the first of them.
        place = next((n for n, r in enumerate(rows) if r[0] >= left + w - INITIAL_OVER * height and r[1] >= top - INITIAL_RISE * height), len(rows))
        rows.insert(place, [left, top, left + w, top + h, [(left, w, h, runs, top)], {(top, h)}])
    lines = [(x0, y0, x1 - x0, y1 - y0, line_words(parts)) for x0, y0, x1, y1, parts, _ in rows]
    return [ln for ln in lines if ln[4]]


def xml_pages(raw, inside=False):
    # Gives (number, width, height, items) of each page of the pdftohtml XML.
    fonts = {m.group(1): _font_style(m.group(3)) for m in FONT_RE.finditer(raw)}
    pages = [(int(p.group(1)), int(p.group(3)), int(p.group(2)), _items(p.group(4), fonts)) for p in PAGE_XML_RE.finditer(raw)]
    if not inside:
        return pages
    # A printer note outside the trim of a born-digital page is not shown, but an OCR layer follows the scan, which can be larger.
    return [(n, w, h, [it for it in items if it[0] < w and it[0] + it[2] > 0 and it[1] < h and it[1] + it[3] > 0]) for n, w, h, items in pages]


def _read(raw, texts, inside=False):
    # Gives the pages as (number, width, height, lines) and the count of the soft hyphen joins.
    pages = [(number, width, height, _page_lines(items)) for number, width, height, items in xml_pages(raw, inside)]
    joins = _soft_joins(pages, texts) if texts else 0
    _initials(pages)
    return pages, joins


def _soft_words(text):
    # Gives each word with a soft hyphen inside and the places of its soft hyphens, because pdftotext keeps them where pdftohtml can put a space.
    found = {}
    for w in text.split():
        if '\xad' not in w.rstrip('\xad' + SOFT_TAIL):
            continue
        parts = w.rstrip('\xad').split('\xad')
        cuts = {sum(len(p) for p in parts[:k]) for k in range(1, len(parts))}
        found.setdefault(''.join(parts), set()).update(cuts)
    return found


# A soft hyphen before the end marks of a word is a line end, not a place inside the word.
SOFT_TAIL = '.,;:!?…"“”»)]’\''


def _soft_joins(pages, texts):
    # Joins the parts of a word that pdftohtml split at its soft hyphens, only where pdftotext gives the same parts as one word.
    count = 0
    for number, _, _, lines in pages:
        known = _soft_words(texts[number - 1]) if 0 < number <= len(texts) else set()
        if not known:
            continue
        longest = max(len(cuts) for cuts in known.values()) + 1

        def fits(parts, first, last):
            # pdftohtml can keep some soft hyphens of a word and put a space at others, so each space must be at a soft hyphen.
            joined = ''.join(w[0] for w in parts)
            ends = {sum(len(w[0]) for w in parts[:k]) for k in range(1, len(parts))}
            if joined in known:
                return ends <= known[joined]
            # pdftotext joins a word over a line end, so the line has only the start or the end of that word.
            if last and joined.endswith('-'):
                head = joined[:-1]
                return any(word.startswith(head) and ends <= cuts for word, cuts in known.items())
            if first:
                return any(word.endswith(joined) and {len(word) - len(joined) + e for e in ends} <= cuts for word, cuts in known.items())
            return False
        for k, ln in enumerate(lines):
            words, out, i = ln[4], [], 0
            while i < len(words):
                size = next((n for n in range(min(longest, len(words) - i), 1, -1)
                             if fits(words[i:i + n], i == 0, i + n == len(words))), 0)
                if not size:
                    out.append(words[i])
                    i += 1
                    continue
                parts = words[i:i + size]
                first, last = parts[0], parts[-1]
                styles = [set(w[3]) for w in parts]
                style = ''.join(s for s in 'bi' if all(s in st for st in styles))
                top = min(w[4][0] for w in parts)
                bottom = max(w[4][0] + w[4][1] for w in parts)
                out.append((''.join(w[0] for w in parts), (first[1][0], max(w[1][1] for w in parts)),
                            last[1][0] + last[2] - first[1][0], style, (top, bottom - top)))
                count += size - 1
                i += size
            if len(out) != len(words):
                lines[k] = ln[:4] + (out,)
    return count


def _starts(letter, rest, counts):
    joined, rest = (letter + rest).lower(), rest.lower()
    # A letter that is not a word of the book cannot stand alone, so it starts the next word.
    if counts[letter.lower()] < INITIAL_WORD:
        return True
    # A letter that is a word, such as "A", joins only into a more frequent word; the rest counts its own place too.
    return counts[joined] > counts[rest] - 1


def _initials(pages):
    # A large initial is a line of one letter beside its paragraph, and the words of the book tell if it starts the first word.
    counts = collections.Counter(t for _, _, _, lines in pages for ln in lines for w in ln[4] for t in re.findall(r'[^\W\d_]+', w[0].lower())
                                 # A letter with a period, such as "p.", is an abbreviation, and a letter alone in its line can be a large initial.
                                 if len(t) > 1 or len(ln[4]) > 1 and w[0].lower().strip(QUOTES_AND_COMMAS) == t)
    for _, _, _, lines in pages:
        height = model_geometry.median([ln[3] for ln in lines], 0)
        for k, ln in enumerate(lines):
            words = ln[4]
            # A large initial close to its line is the first word of that line, with a gap after it.
            if len(words) > 1 and re.fullmatch(r'[^\W\d_]', words[0][0]) and words[0][1][1] > TALL_PART * model_geometry.median([w[1][1] for w in words[1:]], 0):
                rest = re.match(r'[^\W\d_]+', words[1][0])
                if rest and (rest.group(0).islower() or rest.group(0).isupper()) and _starts(words[0][0], rest.group(0), counts):
                    joined = (words[0][0] + words[1][0], (words[0][1][0], words[1][1][1]), words[1][1][0] + words[1][2] - words[0][1][0]) + tuple(words[1][3:])
                    lines[k] = ln[:4] + ([joined] + list(words[2:]),)
        for cap in [ln for ln in lines if len(ln[4]) == 1 and re.fullmatch(r'[^\W\d_]', ln[4][0][0]) and ln[3] > TALL_PART * height]:
            right = cap[0] + cap[2]
            # The text of a large initial starts close to it, and a line of the next column is farther away.
            beside = [ln for ln in lines if ln is not cap and ln[4] and -INITIAL_OVER * height <= ln[0] - right < INITIAL_GAP * height and cap[1] - INITIAL_RISE * height <= ln[1] < cap[1] + cap[3]]
            if not beside:
                continue
            line = min(beside, key=lambda ln: ln[1])
            first = line[4][0]
            word = re.match(r'[^\W\d_]+', first[0])
            if not word or not (word.group(0).islower() or word.group(0).isupper()) or not _starts(cap[4][0][0], word.group(0), counts):
                continue
            joined = (cap[4][0][0] + first[0], (cap[0], first[1][1]), first[1][0] + first[2] - cap[0]) + tuple(first[3:])
            lines[lines.index(line)] = (cap[0], line[1], line[0] + line[2] - cap[0], line[3], [joined] + list(line[4][1:]))
            lines.remove(cap)


def _kept(text):
    # Letter-spaced words have one space between letters and wider gaps between words, so the single spaces go away.
    keep = [True] * len(text)
    for m in re.finditer(r'\S+(?: \S+){2,}', text):
        tokens = m.group(0).split(' ')
        # A formula has short tokens too, but a letter-spaced heading has no math signs.
        if re.search(r'[=+*/<>]', m.group(0)):
            continue
        if sum(len(t) == 1 for t in tokens) * 4 >= len(tokens) * 3 and max(len(t) for t in tokens) <= 2:
            for i in range(m.start(), m.end()):
                if text[i] == ' ':
                    keep[i] = False
    # A letter-spaced word or number inside a line of normal words is a run of single letters or digits, with its quotes and end marks.
    for m in re.finditer(r'(?<!\S)(?:["„“(] )?[^\W_](?: [^\W_])+(?: [.,;:!?…"“”)])*(?!\S)', text):
        if m.group(0).count(' ') < 2:
            continue
        for i in range(m.start(), m.end()):
            if text[i] == ' ':
                keep[i] = False
    return keep


def line_words(parts):
    # The letters of a part share its width, so each word gets a box from the place of its letters.
    chars, end = [], None
    for left, w, h, runs, top in sorted(parts, key=lambda p: p[0]):
        text = ''.join(t for t, _ in runs)
        if end is not None and left - end > WORD_GAP * h and chars and not chars[-1][0].isspace() and not text[:1].isspace():
            chars.append((' ', left, 0, h, '', top))
        step = w / max(1, len(text))
        keep, k = _kept(text), 0
        for t, style in runs:
            for c in t:
                # OCR programs end a split word with a soft hyphen, and the model joins words only at a hyphen.
                end = c == '\xad' and not text[k + 1:].strip()
                if keep[k] and (c != '\xad' or end):
                    chars.append(('-' if c == '\xad' else c, left + k * step, step, h, style, top))
                k += 1
        end = left + w
    words, cur = [], []
    for ch in chars + [(' ', 0, 0, 0, '', 0)]:
        if ch[0].isspace():
            if cur:
                x0, x1 = cur[0][1], cur[-1][1] + cur[-1][2]
                styles = [c[4] for c in cur if c[0].isalnum()] or [cur[0][4]]
                style = ('b' if all('b' in s for s in styles) else '') + ('i' if all('i' in s for s in styles) else '')
                top = min(c[5] for c in cur)
                words.append((''.join(c[0] for c in cur), (x0, max(c[3] for c in cur)), x1 - x0, style, (top, max(c[5] + c[3] for c in cur) - top)))
                cur = []
        else:
            cur.append(ch)
    return words


# Some fonts print an accent as a spacing sign after a vowel, but an apostrophe, as in "don`t" and "O´Brien", stays.
SPACING_ACCENT = re.compile('(?<=[^\\W\\d_])˜|(?<=[aeiouyąęėįųūAEIOUYĄĘĖĮŲŪ])[`´ˋˊ](?=[a-ząčęėįšųūž]|\\W|$)')
COMBINING = {'`': '\u0300', 'ˋ': '\u0300', '´': '\u0301', 'ˊ': '\u0301', '˜': '\u0303'}


def _accents(text):
    return unicodedata.normalize('NFC', SPACING_ACCENT.sub(lambda m: COMBINING[m.group(0)], text))


# A raised note mark has its own place in the line, and the other words keep the line box, so that the type size stays.
NOTE_ONLY = re.compile(r'[\d*†‡§]{1,3}')


def to_lines(lines, sx, sy):
    # Gives model lines in the pixels of the page image, so the pictures and the lines of OCR pages use one scale.
    out = []
    for x, y, w, h, words in lines:
        model_words = [book_model.Word(_accents(t), (round(x0 * sx), round(own[0] * sy if NOTE_ONLY.fullmatch(t) else y * sy), max(1, round(ww * sx)),
                                           round(own[1] * sy if NOTE_ONLY.fullmatch(t) else h * sy)), style, *(conf or [-1.0]))
                       for t, (x0, _), ww, style, own, *conf in words]
        text = ' '.join(wd.text for wd in model_words)
        out.append(book_model.Line((round(x * sx), round(y * sy), round(w * sx), round(h * sy)), text, model_words))
    return out


def _pictures(job):
    # The picture search reads the plain text of each element, and a failed search leaves the page without pictures.
    from calibre_plugins.pdf_ocr.searchable import layer_pictures
    pdftoppm, tmp, tables, turn, whole, body, search, number, width, height, lines = job
    from calibre_plugins.pdf_ocr.page import common
    size = (width / ZOOM, height / ZOOM)
    # The search measures the text near a picture by its lines, as in the reflow route, so it gets whole lines.
    texts = [(left, top, w, h, ' '.join(word[0] for word in words)) for left, top, w, h, words in lines]
    try:
        if whole:
            data = layer_pictures.page_image(pdftoppm, tmp, number, common.page_dpi(size if all(size) else None))
            return (number, [((0, 0, width, height), data, '', (0, 0, width, height))], range(len(lines)), {}, []), None
        failed = []
        # The place of each word shows its cell, because one line of the layer can go across the columns.
        cells = [(n, (word[1][0], word[4][0], word[2], word[4][1]), word[0]) for n, line in enumerate(lines) for word in line[4]] if search else []
        found = layer_pictures.page_pictures((pdftoppm, tmp, texts, number, common.page_dpi(size if all(size) else None), [table[:4] for table in tables], turn, body, cells), failed)
        return found, f'{type(failed[0]).__name__}: {failed[0]}' if failed else None
    except Exception as e:
        return (number, [], [], {}, []), f'{type(e).__name__}: {e}'


def _plain_pages(pdf_path, tmp, log):
    # The plain text of each page; a failed run only leaves the words that pdftohtml split at a soft hyphen.
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT
    from calibre_plugins.pdf_ocr.page import common
    try:
        out = conversion_cache.pdf_output('pdftotext', pdf_path, lambda: common.run_tool([PDFTOTEXT, '-q', '-enc', 'UTF-8', 'src.pdf', '-'], cwd=tmp))
    except Exception as e:
        log.warn(f'PDF OCR: pdftotext failed, so the words with a soft hyphen can stay split: {e}')
        return []
    return out.decode('utf-8', 'replace').split('\f')


# A raised or lowered sign is smaller than the word before it, and it follows that word without a space.
SCRIPT_SIZE = 0.8
SCRIPT_GAP = 0.15
# The foot of a raised sign is this share of the word height above the word foot, and a lowered foot is below it.
SCRIPT_RISE = 0.2
SCRIPT_DROP = 0.1
# A drop cap is much higher than the other words, so the small letters after it are no raised signs.
SCRIPT_WORD_MAX = 1.3
# A raised or lowered sign is a short number, letter or mark, as in "m2", "10–15", "x′" or a note star.
SCRIPT_SIGN = re.compile(r'[\w+\-−–′″*†‡§]{1,3}')
# A gap this part of the usual word gap of the page is a gap between spaced letters.
SPACED_GAP = 0.8
# The gaps inside one spaced word differ by less than this factor.
SPACED_EVEN = 1.5
# A gap in points below this is no gap, so the factor does not split a word at a kerned pair.
SPACED_MIN_GAP = 0.3
# A short spaced word stands this many usual word gaps from the spaced word beside it.
SPACED_NEAR = 3
# A spaced word has this many letters alone, because normal text rarely has three one-letter words in a row.
SPACED_LETTERS = 3
# Kerning keeps some pairs of spaced capitals together, as "TA" in "R A Š TA S".
SPACED_PART = re.compile(r'[^\W\d_]{1,3}')
BBOX_WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>')


def _script_signs(raw):
    # Gives {page number: [(word before, sign, '^' or '_')]} from the word boxes of pdftotext, because pdftohtml joins the sign to its word.
    out = {}
    for number, page in enumerate(raw.split('<page ')[1:], 1):
        words = [(float(a), float(b), float(c), float(d), html.unescape(t)) for a, b, c, d, t in BBOX_WORD.findall(page)]
        usual = model_geometry.median([w[3] - w[1] for w in words], 0)
        k = 0
        while k < len(words) - 1:
            (_, y0, x1, y1, before), (u0, v0, u1, v1, sign) = words[k], words[k + 1]
            k += 1
            h = y1 - y0
            if not before or h <= 0 or h > SCRIPT_WORD_MAX * usual or v1 - v0 > SCRIPT_SIZE * h or not 0 <= u0 - x1 <= SCRIPT_GAP * h:
                continue
            kind = '^' if v1 <= y1 - SCRIPT_RISE * h else '_' if v1 >= y1 + SCRIPT_DROP * h else ''
            # The next small word at the same foot goes on with the sign, as the "1" after the minus of "10–1".
            while k < len(words) - 1 and 0 <= words[k + 1][0] - u1 <= SCRIPT_GAP * h and abs(words[k + 1][3] - v1) <= SCRIPT_DROP * h and words[k + 1][3] - words[k + 1][1] <= SCRIPT_SIZE * h:
                sign, u1 = sign + words[k + 1][4], words[k + 1][2]
                k += 1
            # A lone minus or plus is a part of an exponent whose number stands on the line, so it gets no tag.
            if kind and SCRIPT_SIGN.fullmatch(sign) and not re.fullmatch(r'[+\-−–]+', sign):
                out.setdefault(number, []).append((before, sign, kind))
    return out


def _sign_place(text, key, whole):
    # Gives the place of key in the word, where a short word starts the key and the sign ends its number or word.
    for m in re.finditer(re.escape(key), text):
        at, end = m.start(), m.end()
        if whole and at and text[at - 1].isalnum():
            continue
        if end < len(text) and (text[end].isdigit() and key[-1].isdigit() or text[end].isalpha() and key[-1].isalpha()):
            continue
        return at
    return -1


def _mark_scripts(book, signs):
    # Marks the letters of each sign in the model word that holds the end of the word before it and the sign.
    count = 0
    for page in book.pages:
        used = set()
        words = [w for ln in page.lines for w in ln.words]
        for before, sign, kind in signs.get(page.number, ()):
            key = _accents(before[-3:] + sign)
            start = len(_accents(before[-3:]))
            for w in words:
                at = _sign_place(w.text, key, len(before) <= 3)
                if at < 0 or (id(w), at) in used:
                    continue
                used.add((id(w), at))
                marks = list(w.script or ' ' * len(w.text))
                marks[at + start:at + len(key)] = kind * (len(key) - start)
                w.script = ''.join(marks)
                count += 1
                break
    return count


def _bbox_words(pdf_path, tmp, log):
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT
    from calibre_plugins.pdf_ocr.page import common
    try:
        out = conversion_cache.pdf_output('pdftotext-bbox', pdf_path, lambda: common.run_tool([PDFTOTEXT, '-q', '-bbox', '-enc', 'UTF-8', 'src.pdf', '-'], cwd=tmp))
    except Exception as e:
        log.warn(f'PDF OCR: pdftotext -bbox failed, so the raised and lowered signs stay on the line and spaced letters stay apart: {e}')
        return ''
    return out.decode('utf-8', 'replace')


def _even_parts(chain):
    # Spaced letters stand at even gaps, but some text layers give a short word close to the letters of the next word, as "į j o".
    gaps = [b[0] - a[2] for a, b in zip(chain, chain[1:])]
    if not gaps:
        return [chain]
    # A kerned pair has almost no gap, so only real gaps set the even gap.
    least = min([g for g in gaps if g >= SPACED_MIN_GAP] or [SPACED_MIN_GAP])
    parts, part = [], [chain[0]]
    for gap, w in zip(gaps, chain[1:]):
        if gap > SPACED_EVEN * least:
            parts.append(part)
            part = []
        part.append(w)
    return parts + [part]


def _spaced_words(raw):
    # Gives {page number: [(letters, box in points)]} of the spaced words, which pdftotext gives as one word for each letter.
    out = {}
    for number, page in enumerate(raw.split('<page ')[1:], 1):
        words = [(float(a), float(b), float(c), float(d), _accents(html.unescape(t))) for a, b, c, d, t in BBOX_WORD.findall(page)]
        rows, row = [], 0
        for a, b in zip([None] + words, words):
            row += a is not None and (abs(a[3] - b[3]) > SAME_ROW * (b[3] - b[1]) or b[0] < a[2])
            rows.append(row)
        place = {id(w): r for w, r in zip(words, rows)}
        # The usual word gap comes from the gaps between real words, so many spaced letters do not lower it.
        normal = collections.defaultdict(list)
        for a, b in zip(words, words[1:]):
            if place[id(a)] == place[id(b)] and len(word_core(a[4])) >= 2 and len(word_core(b[4])) >= 2:
                normal[place[id(a)]].append(b[0] - a[2])
        height = model_geometry.median([w[3] - w[1] for w in words], 0)
        usual = model_geometry.median([g for gaps in normal.values() for g in gaps], WORD_GAP * height)
        chains, chain = [], []
        for a, b in zip(words, words[1:] + [None]):
            if not chain:
                chain = [a]
            # A mark after the letters ends the word, and a mark before them can only start it.
            close = (b is not None and place[id(a)] == place[id(b)] and 0 <= b[0] - a[2] <= SPACED_GAP * usual
                     and SPACED_PART.fullmatch(word_core(a[4])) and SPACED_PART.fullmatch(word_core(b[4]))
                     and word_core(a[4]) == a[4].lstrip('„“"\'«(') and word_core(b[4]) == b[4].rstrip('.,;:!?…"“”»)\''))
            if close:
                chain.append(b)
            else:
                chains += _even_parts(chain)
                chain = []
        def spaced(c):
            ones = sum(len(word_core(w[4])) == 1 for w in c)
            gaps = [b[0] - a[2] for a, b in zip(c, c[1:])]
            line = normal.get(place[id(c[0])])
            # The gaps of spaced letters are clearly smaller than the word gaps of the same line, unlike labels such as "A B C".
            return (ones >= SPACED_LETTERS and 2 * ones >= len(c) and gaps
                    and (not line or max(gaps) <= SPACED_GAP * model_geometry.median(line, usual)))
        found = [c for c in chains if spaced(c)]
        # A short word of a spaced line, such as "I R" in a spaced head, stands close beside a spaced word in the same row.
        first = {id(c[0]) for c in found}
        extra = []
        for k, c in enumerate(chains):
            if id(c[0]) in first or len(c) < 2 or not all(len(word_core(w[4])) == 1 for w in c):
                continue
            for j in (k - 1, k + 1):
                if 0 <= j < len(chains) and id(chains[j][0]) in first and place[id(chains[j][0])] == place[id(c[0])]:
                    gap = c[0][0] - chains[j][-1][2] if j < k else chains[j][0][0] - c[-1][2]
                    if 0 <= gap <= SPACED_NEAR * usual:
                        extra.append(c)
                        break
        found += extra
        letters = collections.Counter()
        inside = {id(w) for c in found for w in c}
        for w in words:
            letters[place[id(w)], id(w) in inside] += len(re.findall(r'[^\W\d_]', w[4]))
        # Only emphasis in a line of mostly normal words joins, because pdftohtml joins a spaced head, and many words make it no running head.
        found = [c for c in found if letters[place[id(c[0])], False] > letters[place[id(c[0])], True]]
        if found:
            out[number] = [(''.join(word_core(w[4]) for w in c), (c[0][0], min(w[1] for w in c), c[-1][2], max(w[3] for w in c))) for c in found]
    return out


def _join_spaced(book, spaced):
    # Joins the model words that hold the letters of a spaced word at its place on the page.
    count = 0
    for page in book.pages:
        scale = (page.dpi or DPI) / 72
        for letters, (x0, y0, x1, y1) in spaced.get(page.number, ()):
            box = (x0 * scale, y0 * scale, x1 * scale, y1 * scale)
            for line in page.lines:
                words = line.words
                inside = [k for k, w in enumerate(words) if w.box and box[0] - 2 <= w.box[0] + w.box[2] / 2 <= box[2] + 2
                          and box[1] - 2 <= w.box[1] + w.box[3] / 2 <= box[3] + 2]
                if len(inside) < 2 or inside != list(range(inside[0], inside[-1] + 1)):
                    continue
                part = [words[k] for k in inside]
                # The words between the first and the last are bare letters, so no mark inside the word is lost.
                if any(word_core(w.text) != w.text for w in part[1:-1]) or ''.join(word_core(w.text) for w in part) != letters:
                    continue
                head = part[0].text[:part[0].text.index(word_core(part[0].text))]
                last = part[-1].text
                tail = last[last.index(word_core(last)) + len(word_core(last)):]
                boxes = [w.box for w in part]
                left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
                joined = (left, top, max(b[0] + b[2] for b in boxes) - left, max(b[1] + b[3] for b in boxes) - top)
                words[inside[0]:inside[-1] + 1] = [book_model.Word(head + letters + tail, joined, part[0].style, -1.0)]
                line.text = ' '.join(w.text for w in words)
                count += 1
                break
    return count


def layer_book(pdf_path, lang, log, picture_dir=None, born_digital=False):
    # Returns the book model of a PDF with an OCR text layer, with the pictures from the page images, without OCR.
    from calibre_plugins.pdf_ocr.page import common
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_layer_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        raw = own_letters(conversion_cache.text(common.hidden_xml(pdf_path, tmp)), lang)
        pages, joins = _read(raw, _plain_pages(pdf_path, tmp, log), born_digital)
        bbox = own_letters(_bbox_words(pdf_path, tmp, log), lang)
        signs, spaced = _script_signs(bbox), _spaced_words(bbox)
        if joins:
            log.info(f'PDF OCR: {joins} word parts joined at a soft hyphen of the text layer')
        book = book_from_lines(pdf_path, lang, pages, tmp, log, picture_dir, 'text layer')
    joined = _join_spaced(book, spaced)
    if joined:
        log.info(f'PDF OCR: {joined} words with spaced letters joined')
    scripts = _mark_scripts(book, signs)
    if scripts:
        log.info(f'PDF OCR: {scripts} raised or lowered signs of the text layer')
    return book


def _filled(pages, found, fill, tables):
    # The fill gets the picture and table boxes, so that it adds no line in them; the kept lines are the same objects.
    pictures = {n: [(*box, '') for box, *_ in found.get(n, ((),))[0]] + [(*table[:4], '') for table in tables.get(n, ())] for n, *_ in pages}
    new = fill(pages, pictures)
    out = {}
    for (number, _, _, old), (_, _, _, lines) in zip(pages, new):
        cut, gone, changed = found.get(number, ((), set(), {}))
        at = {id(line): i for i, line in enumerate(lines)}
        out[number] = (cut, {at[id(old[i])] for i in gone if id(old[i]) in at},
                       {at[id(old[i])]: v for i, v in changed.items() if id(old[i]) in at})
    return new, out


def book_from_lines(pdf_path, lang, pages, tmp, log, picture_dir, source, fill=None, tables=None, turns=None, states=None):
    # The lines and the tables (left, top, width, height, rows, ruled) of a page have XML units, on a turned page in its upright image.
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.page import common
    from calibre_plugins.pdf_ocr.page.picture_cut import caption_line
    # An OCR engine finds its tables itself, but the text layer has only the words.
    search = tables is None
    found, errors, tables, turns, states = {}, [], dict(tables or {}), turns or {}, states or {}
    if picture_dir is not None:
        with ThreadPoolExecutor(common.workers()) as ex:
            # The body type of the book shows which line below a picture is a title.
            body = model_geometry.median([line[3] for _, _, _, lines in pages for line in lines if len(line[4]) >= model_geometry.BODY_WORDS], 0) or None
            jobs = [(get_tools()[1], tmp, tables.get(page[0], ()), turns.get(page[0]), page[0] in states.get('picture', ()), body, search, *page) for page in pages]
            report.step('Looking for pictures', 0.1)
            for (number, cut, gone, changed, new_tables), error in report.counted(ex.map(_pictures, jobs), len(jobs)):
                found[number] = (cut, set(gone), changed)
                if new_tables:
                    tables[number] = new_tables
                if error:
                    errors.append(error)
    if errors:
        log.warn(f'PDF OCR: the picture search failed on {len(errors)} pages, so some of their pictures can be missing: {errors[0]}')
    if fill is not None:
        pages, found = _filled(pages, found, fill, tables)
    # The model rules use the pixels of a page image, so the XML places get the scale of the OCR route.
    scale = common.DPI / (72 * ZOOM)
    placed, out = book_model.Placed(picture_dir, log), []
    for number, width, height, lines in pages:
        cut, gone, changed = found.get(number, ((), (), {}))
        kept = []
        for n, (left, top, w, h, words) in enumerate(lines):
            if n in gone:
                continue
            if n in changed:
                # The caption search took some words of this line, so it keeps the words in the rest.
                start, end = changed[n][0], changed[n][0] + changed[n][1]
                words = [word for word in words if start <= word[1][0] + word[2] / 2 <= end]
                if not words:
                    continue
                left = min(word[1][0] for word in words)
                w = max(word[1][0] + word[2] for word in words) - left
            kept.append((left, top, w, h, words))
        for box, data, caption, area in cut:
            if not placed.picture(number, [round(v * scale) for v in box], data, caption) and caption:
                # The caption is no longer a line, so it goes back as a line under the picture.
                x, y, w, h = caption_line(area, lines)
                kept.insert(next((n for n, line in enumerate(kept) if line[1] >= y), len(kept)), (x, y, w, h, line_words([(x, w, h, [(caption, '')], y)])))
        for table in tables.get(number, ()):
            placed.table(number, [round(v * scale) for v in table[:4]], *table[4:])
        out.append((number, (round(width * scale), round(height * scale), kept)))
    book = book_model.build(lang, [(number, (w, h, [])) for number, (w, h, _) in out], {number: common.DPI for number, _ in out},
                            states, placed, pdf_bytes=os.path.getsize(pdf_path))
    book.source = source
    for page, (_, (_, _, lines)) in zip(book.pages, out):
        page.lines = to_lines(lines, scale, scale)
    report.note(f'{source} pictures', f'{placed.count} cut from the page images')
    if search:
        log.info(f'PDF OCR: {len(placed.tables)} tables with lines found in the page images')
    return book
