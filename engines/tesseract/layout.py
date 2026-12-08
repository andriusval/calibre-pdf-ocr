# The lines of all pages as pdftohtml XML, with the same margins, indents and type sizes, so calibre joins the paragraphs.

import re
from xml.sax.saxutils import escape
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.engines.tesseract.common import (
    BODY_MAX,
    BODY_MIN,
    INDENT_ZONE,
    MIN_PAGE_LINES,
    PX_TO_XML,
    _median,
    _page_edges,
)
from calibre_plugins.pdf_ocr.engines.tesseract.page_furniture import _drop_page_number, _footers, _numbered_feet
from calibre_plugins.pdf_ocr.engines.tesseract.results import JOINED_LINES, VERSE_LINES

# A picture that starts this part of the text width from a margin is at that margin, as books indent pictures a little.
PICTURE_MARGIN = 0.1
# Heading heights within this part of each other are one heading size.
HEADING_TOLERANCE = 0.15
HEADING_LEVELS = 3
INDENT_TARGET = 0.06
MIN_CLUSTER_LINES = 3
# A footnote line is smaller than the body text, and a footnote starts with a number or a sign as its mark.
NOTE_HEIGHT = 0.85
NOTE_MIN_CHARS = 8
MARK_CHARS = 3
# An invisible character that the HTML repair removes; it only keeps a picture in its place.
MARK = '\u2063'
NOTE_MARK = re.compile(r'^(\d{1,3}|[*†‡§])[ .)]*[^\W\d_]')


def _size_classes(pages):
    # A printed book uses few type sizes, so line heights become one body size, one small size and at most three heading sizes.
    heights = [line[3] for _, (_, _, lines) in pages for line in lines]
    median = _median(heights)
    if not median:
        return (lambda h: 4), 0, 4
    large = sorted((h for h in heights if h > BODY_MAX * median), reverse=True)
    levels = []
    for h in large:
        if levels and h >= levels[-1][0] * (1 - HEADING_TOLERANCE):
            levels[-1].append(h)
        else:
            levels.append([h])
    # Only the largest kinds of headings get their own size; smaller kinds share the third size.
    levels = levels[:HEADING_LEVELS - 1] + ([sum(levels[HEADING_LEVELS - 1:], [])] if len(levels) >= HEADING_LEVELS else [])
    small = _median(h for h in heights if h < BODY_MIN * median)

    def points(h):
        # A text line box is about 1.2 times the font size; pdftohtml gives the font size with its zoom of 1.5.
        return max(4, round(h * PX_TO_XML / 1.2))
    body = points(median)

    def size(h):
        if h < BODY_MIN * median:
            return max(4, min(points(small), body - 1))
        if h <= BODY_MAX * median:
            return body
        for level in levels:
            if h >= min(level):
                return max(points(_median(level)), body + 1)
        return body
    return size, median, body


def _anchor(raw, anchors, tol):
    # An anchor follows a margin that moves slowly down a skewed page; a jump larger than tol, as an indent, starts a new one.
    for anchor in anchors:
        if abs(raw - anchor[1]) <= tol:
            anchor[1] = raw
            return anchor[0]
    anchors.insert(0, [raw, raw])
    return raw


def _snap_edges(lines, median):
    # calibre joins two lines into a paragraph only if their left edges are within 2 units; OCR boxes move by a few pixels.
    tol = max(8, round(median * 0.15))
    lefts, rights, out = [], [], []
    for x, y, w, h, t in lines:
        left, right = _anchor(x, lefts, tol), _anchor(x + w, rights, tol)
        out.append((left, y, max(1, right - left), h, t))
    return out


def join_words(text, last):
    # The words, not the marks, identify a page break in the HTML, because the HTML repairs add tags and change spaces.
    words = re.findall(r'[^\W\d_]+', str(text).lower())
    return tuple(words[-2:] if last else words[:2])


def layout_lines(pages):
    # pages: [(lines, left, right)] in reading order; joined pairs make one paragraph, and the verse pairs stay in the reading order for the HTML repair.
    joined, verse, soft, before, last_verse, hyphen = set(), [], set(), None, None, False
    letters = re.compile(r'[^\W\d_]')
    # The letter height of the whole book, because the footnotes of one page make the median of that page too small.
    height = _median([line[3] for lines, _, _ in pages for line in lines if letters.search(str(line[4]))], 1)
    tol = max(3, 0.3 * height)
    texts = []
    for lines, left, right in pages:
        body = [line for line in lines if letters.search(str(line[4]))]
        # A footnote, a page number and a running head have smaller letters than the text lines, or no letters.
        kept = [i for i, line in enumerate(body) if line[3] >= 0.7 * height]
        # A running head is a short line away from the left margin at the page top.
        if len(kept) > 1 and abs(body[kept[0]][0] - left) > tol and body[kept[0]][2] < 0.6 * (right - left):
            kept = kept[1:]
        # The footnotes at the page end stand between the last text line and the next page.
        notes = [i for n, i in enumerate(kept) if n >= len(kept) * 2 // 3 and body[i][3] < 0.9 * height and NOTE_MARK.match(str(body[i][4]).strip())]
        if notes:
            kept = [i for i in kept if i < notes[0]]
        full = {i for i in kept if abs(body[i][0] + body[i][2] - right) <= tol and body[i][2] >= 0.8 * (right - left)}
        texts.append((body, kept, full, left, right))
    for body, kept, full, left, right in texts:
        if not kept:
            continue
        lines = [str(body[i][4]).strip() for i in kept]
        starts = [letters.search(line) for line in lines]
        upper = sum(1 for m in starts if m and m.group(0).isupper())
        dashes = sum(1 for line in lines if line[:1] in '-–—')
        # A verse line starts with a capital letter also inside a sentence, but in prose a capital letter comes after the end of a sentence.
        inside = sum(1 for a, m in zip(lines, starts[1:]) if m and m.group(0).isupper() and (a[-1:].isalpha() or a[-1:] in ',;'))
        # A title page has its lines in the centre, but verse starts its lines at the left margin.
        aligned = sum(1 for i in kept if body[i][0] - left <= 3 * tol)
        # Most lines of verse start with a capital letter, and few start with a dash, as the lines of dialogue do.
        if len(lines) >= 4 and upper * 10 >= 6 * len(lines) and dashes * 5 < len(lines) and inside * 10 >= 3 * (len(lines) - 1) and aligned * 10 >= 6 * len(lines):
            before = None
            for a, b, m in zip([last_verse] + lines[:-1], lines, starts):
                if a is None:
                    continue
                pair = (join_words(a, True), join_words(b, False))
                # A lower-case start goes on with the sentence, and a pair of two single words is too common in other text.
                if len(pair[0]) + len(pair[1]) >= 3 and m and m.group(0).isupper():
                    verse.append(pair)
            last_verse = lines[-1]
            continue
        last_verse = None
        # A dialogue page has many short lines, but in ragged text few lines end at the same right edge.
        justified = len(kept) >= 3 and len(full) * 3 >= len(kept)
        # A page without a right margin shows a paragraph start by its indent, so a line at the left margin goes on with the paragraph.
        indents = [i for i in kept if body[i][0] - left > tol]
        # A paragraph starts with a capital letter, a dash or a quote, so an indented line in lower case is verse or an index entry.
        lower = any((first := letters.search(str(body[i][4]).strip())) and first.start() == 0 and first.group(0).islower() for i in indents)
        indented = len(kept) >= 3 and bool(indents) and not lower and sum(1 for i in kept if abs(body[i][0] - left) <= tol) * 2 >= len(kept)
        if not justified and not indented:
            before = None
            continue
        before_x = None
        for i in range(min(kept), max(kept) + 1):
            if i not in kept:
                # A small line between two text lines breaks the pair, because the two lines are not neighbours.
                before = None
                continue
            words = str(body[i][4]).strip()
            first = letters.search(words)
            # After a dialogue line with a deeper indent, the next line goes back to the indent of the narration.
            back = before_x is not None and left - tol <= body[i][0] < before_x - tol
            if before is not None and (abs(body[i][0] - left) <= tol or back) and first and first.group(0).islower():
                joined.add((before, join_words(words, False)))
                if hyphen:
                    soft.add((before, join_words(words, False)))
            # A soft hyphen at the line end splits a word, and calibre 9.20 removes it, so the two parts must become one word again.
            hyphen = words.endswith('\xad')
            words = words.rstrip('\xad')
            # A line at the right margin goes on if it ends with a letter, a comma, or a dash after a space.
            open_end = words and (words[-1].isalpha() or words[-1] == ',' or re.search(r'\s[-–—]$', words))
            before = join_words(words, True) if open_end and (i in full or hyphen or indented) else None
            before_x = body[i][0]
    return joined, verse, soft


def _clusters(counts, tol):
    # Offsets join the most common offset near them, so that each kind of indent gets one center.
    centers = []
    for value, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        for center in centers:
            if abs(value - center[0]) <= tol:
                center[1] += n
                break
        else:
            centers.append([value, n])
    return centers


def _indent_map(pages, width, tol):
    # Returns a function that gives each left offset from the margin its offset in the XML, the same on all pages.
    counts = {}
    for left, _, lines in pages:
        for line in lines:
            d = line[0] - left
            if tol < d <= INDENT_ZONE * width:
                counts[d] = counts.get(d, 0) + 1
    centers = [c for c in _clusters(counts, tol) if c[1] >= MIN_CLUSTER_LINES]
    if not centers:
        # Without a common indent, wide indents still become narrower than calibre's limit; their order stays.
        widest = max(counts, default=0)
        factor = min(1, INDENT_TARGET * width / widest) if widest else 1
        return lambda d: 0 if abs(d) <= tol else round(d * factor) if 0 < d <= INDENT_ZONE * width else d
    indent = max(centers, key=lambda c: c[1])[0]
    # calibre takes an indent of more than 0.10 of the text width as no indent.
    target = min(indent, round(INDENT_TARGET * width))
    # A block quote has its own margin and its own indent; its lines become body text, so calibre joins them.
    blocks = [c[0] for c in centers if c[0] != indent and not any(abs(c[0] - b[0] - indent) <= tol for b in centers)]
    block_indents = [b + indent for b in blocks]

    def offset(d):
        if abs(d) <= tol or any(abs(d - b) <= tol for b in blocks):
            return 0
        if abs(d - indent) <= tol or any(abs(d - b) <= tol for b in block_indents):
            return target
        if 0 < d <= INDENT_ZONE * width:
            return round(d * target / indent)
        return d
    return offset


def _vertical_limits(pages, pitch):
    # calibre takes the lowest line of the whole book as the page bottom, so one low cover line breaks every page.
    tops = [min(line[1] for line in lines) for _, _, lines in pages if len(lines) >= MIN_PAGE_LINES]
    bottoms = [max(line[1] + line[3] for line in lines) for _, _, lines in pages if len(lines) >= MIN_PAGE_LINES]
    if not tops:
        return None
    return _median(tops) - 2 * pitch, _median(bottoms) + 2 * pitch


def _fit_vertically(lines, limits, boxes=()):
    # The boxes of the pictures move with the text, but only the text sets the scale, so that the line spacing stays.
    top, bottom = min(line[1] for line in lines), max(line[1] + line[3] for line in lines)
    if limits[0] <= top and bottom <= limits[1]:
        return lines, list(boxes)
    if bottom - top <= limits[1] - limits[0]:
        # A page that fits moves as a whole, because calibre takes a smaller line spacing on one page as the normal paragraph spacing.
        shift = limits[0] - top if top < limits[0] else limits[1] - bottom
        return ([(x, y + shift, w, h, t) for x, y, w, h, t in lines],
                [(x, y + shift, w, h, name) for x, y, w, h, name in boxes])
    low, high = max(top, limits[0]), min(bottom, limits[1])
    if high <= low:
        return lines, list(boxes)
    scale = (high - low) / (bottom - top)
    # Heights get the same scale, so that the lines of a squeezed page do not overlap.
    return ([(x, low + round((y - top) * scale), w, max(1, round(h * scale)), t) for x, y, w, h, t in lines],
            [(x, low + round((y - top) * scale), w, h, name) for x, y, w, h, name in boxes])


def _smooth_sizes(lines, sizes, body):
    # A line between two body lines of the same block is body text, whatever its height.
    out = list(sizes)
    for i in range(1, len(lines) - 1):
        a, b, c = lines[i - 1], lines[i], lines[i + 1]
        if sizes[i - 1] == body == sizes[i + 1] and b[1] - a[1] <= 2 * a[3] and c[1] - b[1] <= 2 * b[3]:
            out[i] = body
    return out


def _below_text(box, lines, beside):
    # calibre starts a paragraph at the top of a picture, so the picture starts after the text beside it.
    bx, by, bw, bh, name = box
    top = min(max(lines[i][1] + lines[i][3] for i in beside) + 1, by + bh - 1)
    # The bottom stays, because calibre does not join a sentence over a page end when a picture is lower than the text.
    return (bx, top, bw, by + bh - top, name)


def _around_pictures(lines, boxes, left, right, snap):
    # Text beside a picture at a margin moves by the picture width, so that the reflow joins it and keeps its indents.
    tol = max(snap, PICTURE_MARGIN * (right - left))
    out, moved = list(lines), []
    for box in boxes:
        bx, by, bw, bh, _ = box
        moved.append(box)
        beside = [i for i, line in enumerate(out) if by < line[1] + line[3] and line[1] < by + bh]
        if bx <= left + tol:
            near = [i for i in beside if out[i][0] >= bx + bw - tol]
            if not near:
                continue
            # The median start is the column edge, because a stray mark or an indent moves the start of one line.
            edge = _median(out[i][0] for i in near)
            for i in near:
                x, y, w, h, t = out[i]
                # A line near the column edge starts at the margin, as calibre allows only a small difference in the left.
                nx = left if abs(x - edge) <= 2 * snap else x - edge + left
                # A line that ends at the right margin still ends there, and a short last line stays short.
                out[i] = (nx, y, w + x - nx if x + w >= right - snap else w, h, t)
            moved[-1] = _below_text(box, out, beside)
        elif bx + bw >= right - tol:
            near = [i for i in beside if out[i][0] + out[i][2] <= bx + tol]
            if not near:
                continue
            edge = _median(out[i][0] + out[i][2] for i in near)
            for i in near:
                x, y, w, h, t = out[i]
                out[i] = (x, y, right - x if abs(x + w - edge) <= 2 * snap else w + right - edge, h, t)
            moved[-1] = _below_text(box, out, beside)
    # The order of the pictures by top can change, and calibre expects them from top to bottom.
    return out, sorted(moved, key=lambda b: (b[1], b[0]))


def _after_paragraph(image, lines, left, right, tol):
    # A picture between a full line and a line at the margin is inside a paragraph, so the rest of the paragraph moves above it.
    x, y, w, h, name = image
    if any(ly < y + h and y < ly + lh for _, ly, _, lh, _ in lines):
        return image
    above = sorted((i for i, line in enumerate(lines) if line[1] + line[3] <= y), key=lambda i: lines[i][1])
    below = sorted((i for i, line in enumerate(lines) if line[1] >= y + h), key=lambda i: lines[i][1])
    if not above or not below:
        return image
    last = lines[above[-1]]
    if last[0] + last[2] < right - tol or abs(lines[below[0]][0] - left) > tol:
        return image
    # The rest keeps the line pitch of the paragraph, because calibre takes a larger gap as the end of a paragraph.
    pitch = last[1] - lines[above[-2]][1] if len(above) > 1 else 0
    if not last[3] / 2 < pitch <= 2 * last[3]:
        pitch = round(1.7 * last[3])
    rest = [below[0]]
    for i in below[1:]:
        # A larger gap ends the paragraph, as above a footnote.
        if lines[rest[-1]][0] + lines[rest[-1]][2] < right - tol or abs(lines[i][0] - left) > tol or lines[i][1] - lines[rest[-1]][1] > 1.5 * pitch:
            break
        rest.append(i)
    # calibre joins a paragraph across pages only if no picture is below the last line, so that picture stays.
    if not any(line[1] > lines[rest[-1]][1] for line in lines):
        return image
    shift = lines[rest[0]][1] - (last[1] + pitch)
    if shift <= 0:
        return image
    for i in rest:
        lx, ly, lw, lh, t = lines[i]
        lines[i] = (lx, ly - shift, lw, lh, t)
    end = lines[rest[-1]]
    # calibre puts a picture before the first text below its top, so a top below the last line of the paragraph is enough.
    return (x, end[1] + end[3] + 1, w, h, name)


def _mark_lines(lines, median):
    # A raised footnote mark gives a line of OCR marks with few letters, which lies on a longer text line and inside its width.
    def junk(a):
        letters, chars = sum(c.isalpha() for c in a[4]), len(a[4].replace(' ', ''))
        # The marks are single signs, so a number or a date of the text, which has two or more digits together, stays.
        return (chars <= MARK_CHARS or not re.search(r'\d{2}', a[4])) and letters * 5 < chars * 3 and any(
            b is not a and b[0] <= a[0] and a[0] + a[2] <= b[0] + b[2] and abs((b[1] + b[3] / 2) - (a[1] + a[3] / 2)) < 0.7 * median
            for b in lines)
    return [line for line in lines if not junk(line)]


def _char_width(line):
    return line[2] / max(1, len(line[4]))


def _note_marks(lines, median, footer):
    # Returns the marks of the footnotes: small lines at the page bottom, above the footer and below a gap, that start with a mark.
    lines = sorted(lines, key=lambda line: line[1])
    body = lines[:-1] if footer else lines
    # The width of a letter shows the small type better than the line height, which an accent or a descender changes.
    letter = _median([_char_width(line) for line in body if len(line[4]) >= NOTE_MIN_CHARS])

    def small(line):
        if len(line[4]) >= NOTE_MIN_CHARS:
            return _char_width(line) <= NOTE_HEIGHT * letter
        return line[3] <= NOTE_HEIGHT * median
    i = len(body)
    while i > 0 and small(body[i - 1]):
        i -= 1
    notes = body[i:]
    while notes and not NOTE_MARK.match(notes[0][4]):
        notes = notes[1:]
    if not notes or len(notes) * 3 > len(lines) or len(body) == len(notes):
        return []
    above = body[len(body) - len(notes) - 1]
    if notes[0][1] - (above[1] + above[3]) < median:
        return []
    return [NOTE_MARK.match(line[4]).group(1) for line in notes if NOTE_MARK.match(line[4])]


def _strip_marks(lines, marks, opened):
    # OCR reads a raised footnote mark as a sign, a digit or a quote after the word, but a closing quote stays.
    signs = sorted(set(marks), key=len, reverse=True) + list('“”™*¹²³')
    left, out = len(marks), []
    sign_re = '|'.join(re.escape(s) for s in signs)

    def fix(m):
        nonlocal left
        c = m.group(1)
        if c in '“”' and (opened['„'] or opened['“']) or not left:
            return c
        left -= 1
        return ''
    for x, y, w, h, t in sorted(lines, key=lambda line: line[1]):
        parts = re.split(rf'((?<=[^\W\d_])(?:{sign_re})(?=[\s.,;:!?]|$))', t)
        for n, part in enumerate(parts):
            if n % 2:
                parts[n] = fix(re.match(r'(.+)', part))
                if parts[n] in '“”' and parts[n]:
                    # A quote after a word closes the last open quote.
                    for o in ('„', '“'):
                        if opened[o]:
                            opened[o] -= 1
                            break
            else:
                # An opening quote stands before a word: the Lithuanian „ and the English “.
                opened['„'] += part.count('„')
                        # A quote after a stop or a comma closes the Lithuanian quote, and OCR can read this quote as a straight quote.
                opened['„'] = max(0, opened['„'] - len(re.findall(r'(?<=[.,;:!?…])“|(?<=\S)"', part)))
                opened['“'] += len(re.findall(r'(?:^|\s)“', part))
                opened['“'] = max(0, opened['“'] - len(re.findall(r'”', part)))
        out.append((x, y, w, h, font_style.same(t, ''.join(parts))))
    return out


def to_xml(pages, pictures=None, upright=None):
    # pages: list of (page number, (width, height, lines)); pictures: {page number: [(left, top, width, height, name)]}.
    pictures = pictures or {}
    size_of, median, body = _size_classes(pages)
    tol = max(8, round(median * 0.3))
    prepared, widths = [], []
    # The open quotes go from page to page, because a quote can close on the next page.
    footers, quotes, marked = _footers(pages), {'„': 0, '“': 0}, []
    for number, (width, height, lines) in pages:
        if lines:
            # The footnotes stay in their place; the HTML repair moves them out of a paragraph that a page break cuts.
            lines = _mark_lines(lines, median)
            lines = _strip_marks(lines, _note_marks(lines, median, number in footers), quotes)
        marked.append((number, (width, height, lines)))
    # calibre cuts all pages below the page number of one page, so the plugin removes a page number that the head search left.
    feet = _numbered_feet(marked)
    for number, (width, height, lines) in marked:
        lines = _snap_edges(_drop_page_number(lines, number in feet, pictures.get(number, ())), median) if lines else []
        left, right = _page_edges(lines) if lines else (0, width)
        if pictures.get(number):
            lines, pictures[number] = _around_pictures(lines, pictures[number], left, right, tol)
        if len(lines) >= MIN_PAGE_LINES:
            widths.append(right - left)
        prepared.append((number, width, height, lines, left, right))
    # Each book gets its own pairs, also when one process converts more books.
    joined, verse, _ = layout_lines([(p[3], p[4], p[5]) for p in prepared])
    JOINED_LINES.clear()
    JOINED_LINES.update(joined)
    VERSE_LINES[:] = verse
    text_width = _median(widths) or max((p[5] - p[4] for p in prepared), default=0)
    offset = _indent_map([(p[4], p[5], p[3]) for p in prepared], text_width, tol)
    limits = _vertical_limits([(p[4], p[5], p[3]) for p in prepared], median * 1.3)
    # A short page, such as a title page, takes the margin of the book on its side, so that its centred text stays centred.
    sides = {}
    for p in prepared:
        if len(p[3]) >= MIN_PAGE_LINES:
            sides.setdefault(p[0] % 2, []).append(p[4])
    book_left = {side: _median(lefts) for side, lefts in sides.items()}
    # All pages get the same margins, so that calibre finds one margin and one indent for the whole book.
    margin = round(text_width * 0.15)
    fonts, out = {}, ['<?xml version="1.0" encoding="UTF-8"?>', '<pdf2xml producer="calibre-pdf-ocr tesseract">']
    for number, width, height, lines, left, right in prepared:
        short = len(lines) < MIN_PAGE_LINES
        if short:
            left = book_left.get(number % 2, book_left.get(1 - number % 2, left))
        # The size comes from the height before the vertical fit, which can make a line box smaller.
        heights = [line[3] for line in lines]
        boxes = list(pictures.get(number, ()))
        # An upright head of a turned page keeps its place in the book margins, so that calibre sees it centred.
        kept = (upright or {}).get(number, {})
        fixed = [kept.get(line[1]) for line in lines]
        if lines and limits:
            # calibre places a picture by its top among the text tops, so the pictures move with the text.
            lines, boxes = _fit_vertically(lines, limits, boxes)
        placed = []
        side = book_left.get(number % 2, book_left.get(1 - number % 2))
        for (x, y, w, h, t), original in zip(lines, fixed):
            if original is not None and side is not None:
                placed.append((max(0, margin + original - side), y, w, h, t))
                continue
            line_right = x + w
            # Lines that end at the right margin of a page end at the same right margin on all pages.
            if not short and abs(line_right - right) <= tol:
                line_right = left + text_width
            x = max(0, margin + (x - left if short else offset(x - left)))
            placed.append((x, y, max(1, margin + line_right - left - x), h, t))
        # A wide picture does not change the page width, because all pages must have the same margins.
        page_width = max([2 * margin + text_width] + [x + w + margin for x, _, w, _, _ in placed])
        # A picture moves with the left margin of its page, as the text does.
        images = [(min(max(0, margin + x - left), page_width - 1), y, w, h, name) for x, y, w, h, name in boxes]
        # calibre finds a centred picture from its margins, so a picture must not go past the page width.
        images = [(x, y, max(1, min(w, page_width - x)), h, name) for x, y, w, h, name in images]
        images = sorted((_after_paragraph(i, placed, margin, margin + text_width, tol) for i in images), key=lambda i: (i[1], i[0]))
        out.append(f'<page number="{number}" position="absolute" top="0" left="0" '
                   f'height="{round(height * PX_TO_XML)}" width="{round(page_width * PX_TO_XML)}">')
        sizes = _smooth_sizes(placed, [size_of(h) for h in heights], body)
        specs, texts = [], []
        for (x, y, w, h, text), size in zip(placed, sizes):
            if size not in fonts:
                fonts[size] = len(fonts)
                specs.append(f'<fontspec id="{fonts[size]}" size="{size}" family="Times" color="#000000"/>')
            # calibre 7.20 divides by the width of each text, so a narrow text must not round to zero.
            texts.append(f'<text top="{round(y * PX_TO_XML)}" left="{round(x * PX_TO_XML)}" '
                         f'width="{max(1, round(w * PX_TO_XML))}" height="{size}" '
                         f'font="{fonts[size]}">{font_style.markup(text)}</text>')
        # calibre puts at most one picture before each text, so an empty mark between two pictures keeps the second picture in its place.
        tops = [round(y * PX_TO_XML) for _, y, _, _, _ in placed]
        for a, b in zip(images, images[1:]):
            top_a, top_b = round(a[1] * PX_TO_XML), round(b[1] * PX_TO_XML)
            if top_b > top_a and not any(top_a <= t < top_b for t in tops):
                size = max(set(sizes), key=sizes.count) if sizes else 10
                if size not in fonts:
                    fonts[size] = len(fonts)
                    specs.append(f'<fontspec id="{fonts[size]}" size="{size}" family="Times" color="#000000"/>')
                texts.append(f'<text top="{top_b - 1}" left="{round(margin * PX_TO_XML)}" width="1" height="{size}" font="{fonts[size]}">{MARK}</text>')
        out.extend(specs + texts)
        out.extend(f'<image top="{round(y * PX_TO_XML)}" left="{round(x * PX_TO_XML)}" width="{max(1, round(w * PX_TO_XML))}" '
                   f'height="{max(1, round(h * PX_TO_XML))}" src="{escape(name)}"/>' for x, y, w, h, name in images)
        out.append('</page>')
    out.append('</pdf2xml>')
    return '\n'.join(out).encode('utf-8')
