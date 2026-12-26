# The rows of stars between two scenes or above a poem without a title, which OCR often reads as letters.

import dataclasses
import re

STARS = '*✱✲⁎∗♦◆❖•■'
SEPARATOR = '* * *'
# A row has two to five stars, and a star that OCR misread has at most this many characters.
ROW_STARS = (2, 5)
STAR_LENGTH = 3
# A book uses its separator more than twice, so a misread row counts only beside this many sure rows.
SURE_ROWS = 3
# A misread row is this near to the place of a sure row, as a part of the page size.
ROW_PLACE = 0.05
TOP_PLACE = 0.02
# One ornament at one place on this many pages is a separator too, when most of its reads are signs and not words.
ORNAMENT_PAGES = 5
ORNAMENT_READS = 0.8
ORNAMENT_SIGN = re.compile(r'\W?[^\W\d]?[\^~*]\W?')
# OCR reads a star as a sign, perhaps after one or two letters, but a word, a number or a formula is no star.
MISREAD_STAR = re.compile(r'[^\w=+<>?!]|\*{2,3}|[^\W\d_]{0,2}\^?[-^*]')
SURE_STAR = re.compile(r'[*✱✲⁎∗♦◆❖•■]{1,3}|[xX]\^?[-^*]')
ROMAN_STAR = re.compile(r'(?!X\*)[IVXLC]+\*')


def _middle(page, ln):
    return (ln.box[0] + ln.box[2] / 2) / page.width


def _rows(page):
    # Gives the rows of short lines, because OCR can read each star of a row as a line of its own.
    lines = sorted((ln for ln in page.lines if ln.role == 'text' and ln.text.strip()), key=lambda ln: ln.box[1])
    rows = []
    for ln in lines:
        if rows and any(ln.box[1] < o.box[1] + o.box[3] / 2 or abs(ln.box[1] - o.box[1]) < o.box[3] / 2 for o in rows[-1]):
            rows[-1].append(ln)
        else:
            rows.append([ln])
    return [sorted(row, key=lambda ln: ln.box[0]) for row in rows if all(len(ln.text.strip()) <= ROW_STARS[1] * (STAR_LENGTH + 1) for ln in row)]


def _write(row):
    # The first line of the row takes the whole separator, and the other stars are only marks.
    ln, rest = row[0], row[1:]
    right = max(o.box[0] + o.box[2] for o in row)
    top, bottom = min(o.box[1] for o in row), max(o.box[1] + o.box[3] for o in row)
    ln.box = (ln.box[0], top, right - ln.box[0], bottom - top)
    ln.text = SEPARATOR
    if ln.words:
        ln.words = [dataclasses.replace(ln.words[0], text='*', box=ln.box, style='') for _ in SEPARATOR.split()]
    for o in rest:
        o.role = 'marks'


def mark_separators(book):
    # A misread separator, such as "X- X- X-", becomes a heading, or a running head that leaves the text.
    if not all(page.width > 0 and page.height > 0 for page in book.pages):
        return 0
    rows = [(page, row, ' '.join(ln.text for ln in row).split()) for page in book.pages for row in _rows(page)]
    least, most = ROW_STARS
    sure = [(page, row) for page, row, tokens in rows if least <= len(tokens) <= most and all(len(t) == 1 and t in STARS for t in tokens)]
    found = []
    if len(sure) >= SURE_ROWS:
        found = [row for _, row in sure]
        taken = {id(row) for row in found}
        places = [((row[0].box[0] + row[-1].box[0] + row[-1].box[2]) / 2 / page.width, row[0].box[1] / page.height) for page, row in sure]
        for page, row, tokens in rows:
            if id(row) in taken or len(tokens) > most or not all(MISREAD_STAR.fullmatch(t) for t in tokens) or not re.search(r'[^\W\d_]|[*#]', ''.join(tokens)):
                continue
            # A letter with a sign can be speech, a formula or a chapter number, so most of the row must be sure stars.
            stars = sum(bool(SURE_STAR.fullmatch(t)) for t in tokens)
            if 2 * stars <= len(tokens) or any(ROMAN_STAR.fullmatch(t) for t in tokens) or tokens in (['X*'], ['x*']):
                continue
            x, y = (row[0].box[0] + row[-1].box[0] + row[-1].box[2]) / 2 / page.width, row[0].box[1] / page.height
            # One star alone can be the mark of a note, and letters can be text, so they need the height of the other rows too.
            free = len(tokens) > 1 and not any(c.isalpha() for t in tokens if not SURE_STAR.fullmatch(t) for c in t)
            near = any(abs(x - a) <= ROW_PLACE and (free or abs(y - b) <= TOP_PLACE) for a, b in places)
            if near:
                found.append(row)
    else:
        found += _ornaments(rows)
    for row in found:
        _write(row)
    return len(found)


def _ornaments(rows):
    # An ornament has no letters, so OCR reads it as another short sign on each page.
    short = [(page, row) for page, row, tokens in rows if len(row) == 1 and len(tokens) == 1 and len(tokens[0]) <= STAR_LENGTH and row[0].text.strip()]
    if len(short) < ORNAMENT_PAGES:
        return []
    out, used = [], set()
    signs = [(page, row) for page, row in short if ORNAMENT_SIGN.fullmatch(row[0].text.strip())]
    for page, row in signs:
        if id(row[0]) in used:
            continue
        x, y = _middle(page, row[0]), row[0].box[1] / page.height
        group = [(p, r) for p, r in short if abs(_middle(p, r[0]) - x) <= TOP_PLACE and abs(r[0].box[1] / p.height - y) <= TOP_PLACE]
        reads = [r for p, r in group if ORNAMENT_SIGN.fullmatch(r[0].text.strip())]
        pages = {p.number for p, _ in group}
        # An ornament stands once on a page and at one place, but a sign of the text stands at any height.
        if len(pages) >= ORNAMENT_PAGES and len(pages) == len(group) and 2 * len(reads) > len(signs) and len(reads) >= ORNAMENT_READS * len(group):
            used.update(id(r[0]) for r in reads)
            out += reads
    return out
