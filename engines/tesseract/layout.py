# The page layout of OCR lines: footnote marks, OCR marks, pictures beside the text, and the line pairs of the text layer route.

import re
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.engines.tesseract.common import _median

# A picture that starts this part of the text width from a margin is at that margin, as books indent pictures a little.
PICTURE_MARGIN = 0.1
# A footnote line is smaller than the body text, and a footnote starts with a number or a sign as its mark.
NOTE_HEIGHT = 0.85
NOTE_MIN_CHARS = 8
MARK_CHARS = 3
NOTE_MARK = re.compile(r'^(\d{1,3}|[*†‡§])[ .)]*[^\W\d_]')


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

