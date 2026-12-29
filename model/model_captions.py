# Finds the captions of the photos on the pages of text, and gives them to their pictures.

import re
from calibre_plugins.pdf_ocr.model.model_labels import CHAPTER_LABEL, LABEL_FIRST
from calibre_plugins.pdf_ocr.model.model_geometry import BODY_WORDS, LineMeasures, NOTE_START, letters_of, line_stats, median

# A caption is in a type at most this part of the body type.
CAPTION_TYPE = 0.96
# A smaller picture is mostly an ornament, and the text below it is no caption.
PICTURE_AREA = 0.04
# A caption stands at most this many line pitches from its picture.
PICTURE_GAP = 2.5
# The found box of a photo at the edge of the page can be too small, so its caption can be this far.
EDGE_GAP = 6
# The gap between a caption and the text is at least this many line pitches.
TEXT_GAP = 1.5
# The caption beside a picture is this near to it, in line heights.
SIDE_GAP = 3
# A longer text below a picture is an article in small type.
CAPTION_LINES = 8
# The narrow lines beside a picture make a caption of more lines, and only text of the book is longer.
SIDE_LINES = 14
VERSE_LINES = 3
# More small type this many line pitches after a caption shows an article or a letter.
ARTICLE_GAP = 3
# A page of photos has at least this part of its area in pictures, and all its lines are captions.
PLATE_AREA = 0.25
PLATE_LINES = 12
# Full lines in almost the body type are text of the book, because OCR measures the type of each page a little differently.
PLATE_TYPE = 0.85
PLATE_FULL = 0.9
# A caption such as "5 pav" with a full stop starts with its number like a footnote, so it needs a word for a figure.
NUMBERED = re.compile(r'\d{1,3}\W{1,3}(?:pav|il|iliustr|nuotr|foto|lent|fig|ill|abb|afb|рис|мал|фото|rys|ryc|obr|zīm|att|joon)\.')


def _groups(lines, pitch):
    # Gives the runs of lines without a gap between them, from the top to the foot of the page.
    out = []
    for ln in sorted(lines, key=lambda ln: (ln.top, ln.left)):
        if out and ln.top - out[-1][-1].top < TEXT_GAP * pitch:
            out[-1].append(ln)
        else:
            out.append([ln])
    return out


def _columns(lines, pitch):
    # Gives the runs of lines that stand one below the other, because the text beside a picture goes on beside its caption.
    out = []
    for ln in sorted(lines, key=lambda ln: (ln.top, ln.left)):
        near = [g for g in out if ln.top - g[-1].top < TEXT_GAP * pitch and min(ln.right, g[-1].right) > max(ln.left, g[-1].left)]
        if near:
            near[-1].append(ln)
        else:
            out.append([ln])
    return out


def _names(lines):
    # Tells if most words start with a capital, as in a list of the persons on a photo, because a verse has other words too.
    words = [w for ln in lines for w in re.findall(r'[^\W\d_]{2,}', ln.text)]
    return 2 * sum(w[0].isupper() for w in words) > len(words)


def _joined(lines):
    text = ''
    for ln in lines:
        # A hyphen before a small letter at a line end splits a word.
        text = text[:-1] + ln.text if re.search(r'\w-$', text) and ln.text[:1].islower() else f'{text} {ln.text}'.strip()
    return text


def _place(group, box, pitch, others, wide=True):
    # Tells how far a group is from a picture as (distance, side), or None when it does not stand at the picture.
    left, top, right, bottom = box
    x0, x1 = min(ln.left for ln in group), max(ln.right for ln in group)
    y0, y1 = group[0].top, max(ln.bottom for ln in group)
    height = group[0].height
    # A caption can stand below two pictures side by side, so it can be wider than each of them.
    if min(x1, right) - max(x0, left) > (min(x1 - x0, right - left) if wide else x1 - x0) / 2:
        below = y0 + y1 > top + bottom
        gap = y0 - bottom if below else top - y1
        # The other text can stand between the group and the picture, or behind the picture.
        between = any((bottom <= ln.top < y0 if below else y1 <= ln.top < top) and min(ln.right, x1) > max(ln.left, x0) for ln in others)
        behind = any(ln.top < top if below else ln.top > bottom for ln in others)
        near = -height / 2 <= gap <= (PICTURE_GAP if behind else EDGE_GAP) * pitch and not between
        return (gap, 'below' if below else 'above') if near else None
    across = max(left - x1, x0 - right)
    if -height / 2 <= across <= SIDE_GAP * height and top - height <= y0 and y1 <= bottom + height:
        return across, 'beside'
    return None


def _bold(ln):
    return bool(ln.line.words) and all('b' in w.style for w in ln.line.words)


def _plate_text(lines, size, pitch, width):
    # True for the text of the book, a poem, a letter or a table in small type on a page with a photo.
    rows = sum(abs(b.top - a.top) < a.height / 2 for a, b in zip(lines, lines[1:]))
    for group in _groups(lines, pitch):
        full = all(ln.right - ln.left >= PLATE_FULL * width for ln in group[:-1]) and median([ln.size for ln in group]) > PLATE_TYPE * size
        if len(group) >= VERSE_LINES and (rows >= VERSE_LINES or len(group) > CAPTION_LINES or full or all(ln.text[:1].isupper() for ln in group)):
            return True
    return False


def _plate(page, lines, pictures, size):
    # A page with photos and a few lines in small type has no text of the book, but a title is no caption.
    area = sum(p.box[2] * p.box[3] for p, _ in pictures)
    return (bool(lines) and len(lines) <= PLATE_LINES and area >= PLATE_AREA * page.width * page.height
            and all(ln.size <= CAPTION_TYPE * size and not NOTE_START.match(ln.text) and not ln.text.isupper()
                    and not CHAPTER_LABEL.fullmatch(ln.text) and not LABEL_FIRST.match(ln.text) for ln in lines)
            # Captions can be bold, but a bold line above the photos, with other lines in normal type, is a title.
            and not (_bold(lines[0]) and not all(map(_bold, lines)) and lines[0].bottom <= min(box[1] for _, box in pictures)))


def _plate_captions(lines, pictures, pitch):
    # Each group of lines goes to the nearest photo of the page, so the sentence goes on after the page.
    groups = []
    for ln in sorted(lines, key=lambda ln: (ln.top, ln.left)):
        near = next((g for g in groups if ln.top - g[-1].top < TEXT_GAP * pitch and min(ln.right, g[-1].right) > max(ln.left, g[-1].left)), None)
        if near:
            near.append(ln)
        else:
            groups.append([ln])
    for group in groups:
        def away(item):
            left, top, right, bottom = item[1]
            x, y = (group[0].left + group[0].right) / 2, (group[0].top + group[-1].bottom) / 2
            return max(left - x, x - right, 0) + max(top - y, y - bottom, 0)
        picture = min(pictures, key=away)[0]
        picture.caption = f'{picture.caption} {_joined(group)}'.strip()
        for ln in group:
            ln.line.role = 'caption'
    return len(groups)


def mark_captions(book):
    # The lines of a caption cut the sentence that goes on around the photo, so they go to the picture and out of the text.
    scales = book.point_scales()
    pages = [(page, [LineMeasures(page, ln, scales[page.number]) for ln in page.lines if ln.role == 'text' and ln.text.strip()]) for page in book.pages]
    body = [ln for _, lines in pages for ln in lines if ln.words >= BODY_WORDS]
    if not body or not any(page.pictures for page in book.pages):
        return 0
    _, size, pitch = line_stats([ln for _, lines in pages for ln in lines])
    width = median([ln.right - ln.left for ln in body])
    places = {}
    for page, lines in pages:
        for ln in lines:
            places.setdefault(letters_of(re.sub(r'\W*\d+\W*$', '', ln.text)), set()).add(page.number)
    found = 0
    for page, lines in pages:
        scale = scales[page.number]
        pictures = [(p, (p.box[0] * scale, p.box[1] * scale, (p.box[0] + p.box[2]) * scale, (p.box[1] + p.box[3]) * scale)) for p in page.pictures
                    if p.kind == 'picture' and p.box[2] * p.box[3] >= PICTURE_AREA * page.width * page.height]
        if pictures and _plate(page, lines, pictures, size) and not _plate_text(lines, size, pitch, width):
            found += _plate_captions(lines, pictures, pitch)
            continue
        # On a page without text in the body type, small type is the text of the page.
        if not pictures or not any(ln.words >= BODY_WORDS and ln.size > CAPTION_TYPE * size for ln in lines):
            continue
        groups = _columns(lines, pitch)

        def place(group):
            others = [ln for ln in lines if ln not in group]
            x0, x1 = min(ln.left for ln in group), max(ln.right for ln in group)
            # A block in the full width of the text below one narrow photo is a quote or a note, not its caption.
            wide = x1 - x0 < PLATE_FULL * width or sum(min(x1, box[2]) > max(x0, box[0]) for _, box in pictures) > 1
            # Between two photos a caption belongs to the upper one, because most books print captions below.
            return min(((*spot, n) for n, (_, box) in enumerate(pictures) for spot in [_place(group, box, pitch, others, wide)] if spot),
                       key=lambda spot: (spot[1] == 'above', spot[0]), default=None)

        def small(group):
            return median([ln.size for ln in group]) <= CAPTION_TYPE * size

        for k, group in enumerate(groups):
            text, spot = _joined(group), place(group)
            beside = spot is not None and spot[1] == 'beside'
            if (len(group) > (SIDE_LINES if beside else CAPTION_LINES) or not small(group) or text.isupper() or CHAPTER_LABEL.fullmatch(text) or not re.search(r'[^\W\d_]{3}', text)
                    or all('b' in w.style for ln in group for w in ln.line.words) or NOTE_START.match(text) and not NUMBERED.match(text) and not beside):
                continue
            # A list has more numbers than one, and a footnote has no text below it.
            if NOTE_START.match(text) and not NUMBERED.match(text) and (sum(bool(NOTE_START.match(ln.text)) for ln in group) > 1 or not any(ln.top > group[-1].top for ln in lines)):
                continue
            # The numbers of a table can be in the body type, but a column of text beside a caption has few short lines.
            if 2 * sum(any(o.words < BODY_WORDS and abs(o.top - ln.top) < ln.height / 2 for o in lines if o not in group) for ln in group) > max(len(group), 2):
                continue
            # Text in lower case goes on from other text, and two parts of one row are columns or a table.
            if text[:1].islower() or any(small([o]) and abs(o.top - ln.top) < ln.height / 2 for ln in group for o in lines if o is not ln):
                continue
            # A title in small type repeats in the contents or in the heads, and verse has a capital in each line.
            verse = len(group) >= VERSE_LINES and all(ln.text[:1].isupper() for ln in group) and not all(ln.right - ln.left >= PLATE_FULL * width for ln in group[:-1])
            if len(places.get(letters_of(text), ())) > 1 or verse and not (beside and _names(group)):
                continue
            if not spot:
                continue
            _, side, n = spot
            near = groups[k + 1:k + 2] if side != 'above' else groups[max(0, k - 1):k]
            if any(small(g) and not place(g) and max(g[0].top - group[-1].top, group[0].top - g[-1].top) < ARTICLE_GAP * pitch for g in near):
                continue
            # A letter or an article beside a photo has more paragraphs in the same column.
            column = [g for g in groups if beside and small(g) and min(g[0].right, group[0].right) > max(g[0].left, group[0].left)]
            if len(column) > 1 and sum(map(len, column)) > CAPTION_LINES:
                continue
            picture = pictures[n][0]
            if picture.caption and side != 'below':
                continue
            picture.caption = f'{picture.caption} {text}'.strip()
            for ln in group:
                ln.line.role = 'caption'
            found += 1
    return found
