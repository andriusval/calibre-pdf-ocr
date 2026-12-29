# Finds the insets of a page, which are short texts in small type beside the text of the book, such as a quote.

import re
from calibre_plugins.pdf_ocr.model.model_captions import CAPTION_TYPE, TEXT_GAP
from calibre_plugins.pdf_ocr.model.model_geometry import BODY_WORDS, LineMeasures, NOTE_START, line_stats

# One small line beside the text can be a misread size, so an inset has at least this many lines.
INSET_LINES = 2
# The page numbers of a contents list, the cells of a table and the rest of a split line have fewer words.
INSET_WORDS = 6
WORD = re.compile(r'[^\W\d_]{3,}')
# A column of small type that is wider than this part of the text is a second text, such as a translation.
INSET_WIDTH = 0.5
# A line of the text this many line pitches above or below shows that the small lines belong to its column.
SAME_COLUMN = 1.2
# At least this part of the lines of an inset has text of the book beside it.
INSET_BESIDE = 0.5
# The first line with a large first letter is this much higher than the lines of the text.
INITIAL_HEIGHT = 1.4


def _groups(small, tall, pitch):
    # Gives the runs of small lines that stand one below the other, each with its first line in large type.
    out = []
    for ln in sorted(small, key=lambda ln: (ln.top, ln.left)):
        near = [g for g in out if ln.top - g[-1].top < TEXT_GAP * pitch and min(ln.right, g[-1].right) > max(ln.left, g[-1].left)]
        if near:
            near[-1].append(ln)
        else:
            out.append([ln])
    used = set()
    for group in out:
        first = group[0]
        # A large first letter makes the box of its line higher, so the line has the size of a title.
        lead = [ln for ln in tall if 0 < first.top - ln.top < TEXT_GAP * pitch + ln.height - first.height and min(ln.right, first.right) > max(ln.left, first.left) and id(ln) not in used]
        if lead:
            used.add(id(lead[-1]))
            group.insert(0, lead[-1])
    return out


def _beside(group, ln):
    # Tells if a line stands at the height of the group and has no part above or below it.
    return ln.top < group[-1].bottom and ln.bottom > group[0].top and (ln.left >= max(g.right for g in group) or ln.right <= min(g.left for g in group))


def mark_insets(book):
    # The lines of an inset cut the sentences beside it, so they become a block of their own after the paragraph.
    scales = book.point_scales()
    pages = [(page, [LineMeasures(page, ln, scales[page.number]) for ln in page.lines if ln.role == 'text' and ln.text.strip()]) for page in book.pages]
    every = [ln for _, lines in pages for ln in lines]
    book.insets = {}
    if not any(ln.words >= BODY_WORDS for ln in every):
        return 0
    height, _, pitch = line_stats(every)
    for page, lines in pages:
        small = [ln for ln in lines if ln.height <= CAPTION_TYPE * height]
        tall = [ln for ln in lines if ln.height >= INITIAL_HEIGHT * height]
        body = [ln for ln in lines if CAPTION_TYPE * height < ln.height < INITIAL_HEIGHT * height]
        if len(small) < INSET_LINES or not body:
            continue
        span = max(ln.right for ln in lines) - min(ln.left for ln in lines)
        found = []
        for group in _groups(small, tall, pitch):
            left, right = min(ln.left for ln in group), max(ln.right for ln in group)
            if len(group) < INSET_LINES or sum(len(WORD.findall(ln.text)) for ln in group) < INSET_WORDS or right - left > INSET_WIDTH * span:
                continue
            # A footnote and a title in capitals have rules of their own.
            if NOTE_START.match(group[0].text) or all(ln.text.isupper() for ln in group):
                continue
            if any(abs(ln.left - left) < 2 * height and ln.right - ln.left < SAME_COLUMN * (right - left) and (0 < group[0].top - ln.top < SAME_COLUMN * pitch or 0 < ln.top - group[-1].top < SAME_COLUMN * pitch) for ln in body):
                continue
            level = [ln for ln in body if ln.top < group[-1].bottom and ln.bottom > group[0].top]
            # A quote stands in the column of the text, so a line of the text at its height can overlap it.
            if any(not _beside(group, ln) for ln in level):
                continue
            # The names of the speakers or the first cells of a table each start in the row of a line of the text.
            if all(ln.text[:1].isupper() and any(abs(o.bottom - ln.bottom) < height / 3 for o in level) for ln in group):
                continue
            # In a book of two columns the text above or below a quote does not reach the other column.
            own = [ln for ln in body if ln.left < right and ln.right > left]
            if own and level and not any(min(a.right, b.right) > max(a.left, b.left) for a in own for b in level):
                continue
            apart = all(ln.left >= right or ln.right <= left for ln in body)
            others = [ln for ln in lines if ln not in group and _beside(group, ln)] if apart else level
            if sum(any(abs(o.top - ln.top) < pitch for o in others) for ln in group) < INSET_BESIDE * len(group):
                continue
            found.append(group)
        # A page with more small type than text has another layout, such as a table or two texts.
        if sum(len(ln.text) for g in found for ln in g) >= sum(len(ln.text) for ln in body):
            continue
        for group in found:
            for ln in group:
                ln.line.role = 'inset'
            book.insets.setdefault(page.number, []).append([ln.line for ln in group])
    return sum(map(len, book.insets.values()))
