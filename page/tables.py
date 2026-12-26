# The tables of a scanned page: the search in the page image, the cells, and the HTML tables in the book.

import html
import re

from calibre_plugins.pdf_ocr.page import ink_pictures
from calibre_plugins.pdf_ocr.page.common import median

# Text is darker than the gray fill of a shaded table, so this limit keeps the text and removes the fill.
INK_GRAY = 120
# A ruled line is long and thin; the sizes are in inches.
RULE_MIN = 0.4
RULE_MAX_WIDTH = 0.04
# A shaded row is a long band of gray with few changes of its colour, unlike a photo.
BAND_MIN = 1.0
BAND_MIN_HEIGHT = 0.08
BAND_MAX_SPREAD = 18
BAND_PAPER = 30
# A column gap of a table is wider than a word gap, which is about a third of the word height.
COLUMN_GAP = 0.9
# Ink outside the words of a cell is a picture or lost text; this is a part of the square of the word height.
LOST_INK = 0.08
# These parts of a cell in light gray show a pale picture and the fill of a cell.
PALE_CONTRAST = 40
PALE_PICTURE = 0.05
PALE_FILL = 0.85
MAX_CELL_LINES = 8
# A grid with one or two rows is often only the head of a table whose other rows have no lines.
MIN_LAYER_ROWS = 3
MIN_ROWS = 2
MIN_PLAIN_ROWS = 3
MAX_CELL_WORDS = 3
MAX_CELL_CHARS = 30
MIN_FILLED = 0.5
# A table has only text, so most of its words have a high confidence and its area has little ink, unlike a picture.
MIN_CONF = 55
MIN_PLAIN_CONF = 60
MAX_INK = 0.12
# The outer lines of a grid go along almost all of its sides.
FRAME = 0.9
# A picture that covers this part of a table is a part of the table.
PICTURE_OVERLAP = 0.2


def _runs(img, length):
    # Rules and gray bands are long runs in a row, and a regular expression finds them much faster than a loop over the pixels.
    from PIL import Image
    w, h = img.size
    step = max(1, length // 2)
    if w < step:
        return []
    # A run of this length fills at least one cell of half its length, so only the rows with a full cell need the search.
    full = img.reduce((step, 1)).point([255 if v == 255 else 0 for v in range(256)]).resize((1, h), Image.Resampling.BOX)
    data = img.tobytes()
    pattern = re.compile(b'\xff{%d,}' % max(1, length))
    return [(y, m.start() - y * w, m.end() - y * w) for y, v in enumerate(full.tobytes()) if v for m in pattern.finditer(data, y * w, (y + 1) * w)]


def _group(runs, tol):
    # A ruled line or a band is some pixels thick, so the runs of near rows that overlap make one box.
    bands = []
    for y, x0, x1 in runs:
        for band in bands:
            if y - band[1] <= tol and x0 < band[3] and band[2] < x1:
                band[1], band[2], band[3] = y + 1, min(band[2], x0), max(band[3], x1)
                break
        else:
            bands.append([y, y + 1, x0, x1])
    return bands


def _rules(ink, dpi):
    # Returns the horizontal and the vertical ruled lines as (top, bottom, left, right) boxes.
    from PIL import Image
    length, width = round(RULE_MIN * dpi), max(2, round(RULE_MAX_WIDTH * dpi))
    across = [b for b in _group(_runs(ink, length), 1) if b[1] - b[0] <= width]
    down = [(b[2], b[3], b[0], b[1]) for b in _group(_runs(ink.transpose(Image.Transpose.TRANSPOSE), length), 1) if b[1] - b[0] <= width]
    return across, down


def _grids(across, down, dpi, least=3):
    # A grid has three or more horizontal and vertical lines that cross; a frame around a picture has only two of each.
    tol = round(0.03 * dpi)

    def cross(h, v):
        return h[2] - tol <= v[2] <= h[3] + tol and v[0] - tol <= h[0] <= v[1] + tol
    found = []
    for h in across:
        lines = [v for v in down if cross(h, v)]
        if len(lines) < least:
            continue
        hs = [g for g in across if sum(cross(g, v) for v in lines) >= 2]
        vs = [v for v in down if sum(cross(g, v) for g in hs) >= 2]
        if len(hs) >= 3 and len(vs) >= least:
            box = (min(v[2] for v in vs), min(g[0] for g in hs), max(v[3] for v in vs), max(g[1] for g in hs))
            # A diagram of boxes has lines that cross, but only a table has a frame around all its cells.
            wide = [g for g in hs if g[3] - g[2] >= FRAME * (box[2] - box[0])]
            tall = [v for v in vs if v[1] - v[0] >= FRAME * (box[3] - box[1])]
            if len(wide) < 2 or len(tall) < 2 or min(g[0] for g in wide) - box[1] > tol or box[3] - max(g[1] for g in wide) > tol:
                continue
            if box not in [f[0] for f in found]:
                found.append((box, sorted({(g[0] + g[1]) // 2 for g in hs}), sorted({(v[2] + v[3]) // 2 for v in vs})))
    return found


def _open_sides(grid, across, dpi):
    # A table without lines at its left and right sides has rows whose lines go on past the outer lines of the grid.
    box, ys, xs = grid
    tol = round(0.05 * dpi)
    lines = [g for g in across if box[1] - tol <= g[0] <= box[3] + tol and g[2] < box[2] and box[0] < g[3]]
    left, right = median([g[2] for g in lines], box[0]), median([g[3] for g in lines], box[2])
    if box[0] - left > 2 * tol:
        xs, box = [round(left), *xs], (round(left), *box[1:])
    if right - box[2] > 2 * tol:
        xs, box = [*xs, round(right)], (*box[:2], round(right), box[3])
    return box, ys, xs


def _hidden_parts(page, places, rows, rules, pad):
    # Tells if a cell has a picture or text that the layer lost, because the book would show neither of them.
    from PIL import Image, ImageChops, ImageDraw
    height = median([w[3] for row in rows for c in row for w in c], 1)
    paper = ink_pictures.paper_level(page)
    free = Image.new('L', page.size, 255)
    draw = ImageDraw.Draw(free)
    for x, y, w, h, *_ in [(l, t, r - l, b - t) for t, b, l, r in rules] + [w for row in rows for c in row for w in c]:
        draw.rectangle((x - pad, y - pad, x + w + pad, y + h + pad), fill=0)
    dark = ImageChops.multiply(page.point([255 if v < INK_GRAY else 0 for v in range(256)]), free)
    far, near = dark.copy(), 0.4 * height
    draw = ImageDraw.Draw(far)
    for x, y, w, h, *_ in [w for row in rows for c in row for w in c]:
        draw.rectangle((x - near, y - near, x + w + near, y + h + near), fill=0)
    pale = ImageChops.multiply(page.point([255 if v < paper - PALE_CONTRAST else 0 for v in range(256)]), free)

    def ink(image, box):
        return image.crop(box).histogram()[255]
    # A tilted line leaves some ink at the side of a cell, where no text stands.
    side = round(0.25 * height)
    head = next((cells for cells in rows if any(cells)), None)
    for boxes, cells in zip(places, rows):
        for box, cell in zip(boxes, cells):
            if min(box[2] - box[0], box[3] - box[1]) < height:
                continue
            # The boxes of the words are not exact, so ink beside a word counts less than one lost digit away from the words.
            inner = (box[0] + side, box[1] + side, box[2] - side, box[3] - side)
            # A head that reads upward in a narrow cell gives only misread marks, so a cell with a real word is not such a head.
            upward = cells is head and cell and not any(re.search(r'[^\W\d_]{2}', w[5]) for w in cell) and box[3] - box[1] >= 2 * (box[2] - box[0])
            if not upward and ink(far, inner) > LOST_INK * height ** 2 or ink(dark, inner) > height ** 2:
                return True
            share = ink(pale, box) / max(1, ink(free, box))
            # The gray fill of a cell covers it all, but a photo has paper around it.
            if PALE_PICTURE < share < PALE_FILL or not cell and share >= PALE_FILL and not any(
                    c and ink(pale, b) >= PALE_FILL * max(1, ink(free, b)) for b, c in zip(boxes, cells)):
                return True
    return False


def from_words(page, words, dpi):
    # Returns the ruled tables whose text the PDF has, as (left, top, width, height, rows, ruled), and the indexes of their lines.
    page = page.convert('L')
    ink = page.point([255 if v < INK_GRAY else 0 for v in range(256)])
    across, down = _rules(ink, dpi)
    out, used = [], set()
    pad = max(2, round(0.02 * dpi))
    for box, ys, xs in (_open_sides(grid, across, dpi) for grid in _grids(across, down, dpi, 2)):
        if any(_overlaps(box, (t[0], t[1], t[0] + t[2], t[1] + t[3])) for t in out):
            continue
        inside = [w for w in words if box[0] <= w[0] + w[2] / 2 < box[2] and box[1] <= w[1] + w[3] / 2 < box[3]]
        lines = {w[6] for w in inside}
        # A line that goes on outside the grid is not a row of the table, and its words must stay together.
        if len(inside) < sum(w[6] in lines for w in words):
            continue
        places = [[(x0, y0, x1, y1) for x0, x1 in zip(xs, xs[1:])] for y0, y1 in zip(ys, ys[1:])]
        rows = [[[w for w in inside if y0 <= w[1] + w[3] / 2 < y1 and x0 <= w[0] + w[2] / 2 < x1] for x0, y0, x1, y1 in row] for row in places]
        if _hidden_parts(page, places, rows, across + down, pad):
            continue
        # A thick or tilted line counts as two lines, and the narrow strip between them is no row or column.
        rows = [r for r in rows if any(r)]
        rows = [list(r) for r in zip(*(c for c in zip(*rows) if any(c)))]
        cells = [c for r in rows for c in r]
        # A word on the outer line of the grid has no cell, and it must not go out of the book.
        if sum(map(len, cells)) < len(inside) or len(rows) < MIN_LAYER_ROWS or len(rows[0]) < 2 or sum(1 for c in cells if c) < MIN_FILLED * len(cells):
            continue
        # A page with lines between its text columns has many lines of prose in one cell.
        if any(len(_rows(c)) > MAX_CELL_LINES for c in cells):
            continue
        out.append((box[0], box[1], box[2] - box[0], box[3] - box[1], [[_cell_text(c) for c in r] for r in rows], True))
        used |= lines
    return out, used


def _cell_text(words):
    lines = [' '.join(w[5] for w in line) for line in _rows(words)]
    # A narrow cell cuts many words at the line end, and the other repairs of cut words do not see the cells.
    text = ''
    for line in lines:
        text = text[:-1] + line if re.search(r'[^\W\d_]-$', text) and line[:1].islower() else f'{text} {line}'
    return text.strip()


def _bands(page, paper, dpi):
    # A shaded row is a long run of gray in each pixel row, also between the letters, unlike a text line.
    fill = page.point([255 if v < paper - BAND_PAPER else 0 for v in range(256)])
    bands = [b for b in _group(_runs(fill, round(BAND_MIN * dpi)), 1) if b[1] - b[0] >= BAND_MIN_HEIGHT * dpi]
    out = []
    for top, bottom, left, right in bands:
        # A photo has many tones in each line, but a row of a shaded table has one tone, also when two rows touch.
        step = max(1, (bottom - top) // 8)
        if median([_spread(page.crop((left, y, right, y + 1)).histogram()) for y in range(top, bottom, step)], 255) <= BAND_MAX_SPREAD:
            out.append((top, bottom, left, right))
    return out


def _spread(hist):
    gray = [(v, n) for v, n in enumerate(hist) if v >= INK_GRAY and n]
    total = sum(n for _, n in gray)
    if not total:
        return 255
    mean = sum(v * n for v, n in gray) / total
    return (sum(n * (v - mean) ** 2 for v, n in gray) / total) ** 0.5


def _shaded(bands, dpi):
    # Two or more bands with the same width, one below the other, are the rows of a shaded table; one band is a box.
    tol, found, used = round(0.05 * dpi), [], set()
    for i, a in enumerate(bands):
        if i in used:
            continue
        group = [a]
        for j, b in enumerate(bands[i + 1:], i + 1):
            last = group[-1]
            if abs(b[2] - last[2]) <= tol and abs(b[3] - last[3]) <= tol and b[0] - last[1] <= 1.5 * (last[1] - last[0]):
                group.append(b)
                used.add(j)
        if len(group) >= 2:
            found.append((min(g[2] for g in group), group[0][0], max(g[3] for g in group), group[-1][1]))
    return found


def _rows(words):
    # Words of one row have different heights, but the centres of their heights are near.
    rows, height = [], median([w[3] for w in words], 1)
    for word in sorted(words, key=lambda w: w[1] + w[3] / 2):
        mid = word[1] + word[3] / 2
        if rows and mid - rows[-1][0] <= 0.5 * height:
            rows[-1][1].append(word)
        else:
            rows.append([mid, [word]])
    return [sorted(r[1]) for r in rows]


def _gaps(words, gap, spans=False):
    # Returns the x of the middle of each gap without words that is wider than gap, or the gap itself.
    boxes = sorted((w[0], w[0] + w[2]) for w in words)
    out, right = [], boxes[0][1] if boxes else 0
    for x0, x1 in boxes[1:]:
        if x0 - right >= gap:
            out.append((right, x0) if spans else (right + x0) // 2)
        right = max(right, x1)
    return out


def _short(cells):
    return sum(1 for c in cells if c) >= 2 and all(len(c) <= MAX_CELL_WORDS and sum(len(w[5]) for w in c) <= MAX_CELL_CHARS for c in cells)


def _plain(words, ink, dpi):
    # Three or more rows of short cells in two or more columns, with the same gaps in all rows, are a table without lines.
    words = [w for w in words if re.search(r'[^\W_]', w[5])]
    height = median([w[3] for w in words], 1)
    gap, found = COLUMN_GAP * height, []
    rows = _rows(words)

    def near(a, b):
        return b[0][1] - max(w[1] + w[3] for w in a) <= 1.5 * height
    i = 0
    while i < len(rows):
        j = i
        while j + 1 < len(rows) and near(rows[j], rows[j + 1]):
            cut = _gaps([w for r in rows[i:j + 2] for w in r], gap)
            if not cut or not all(_short(_cells(r, cut)) for r in rows[i:j + 2]):
                break
            j += 1
        group = [w for r in rows[i:j + 1] for w in r]
        if j - i + 1 >= MIN_PLAIN_ROWS and _alone(rows, i, j, near, gap) and sum(w[4] for w in group) / len(group) >= MIN_PLAIN_CONF:
            box = (min(w[0] for w in group), min(w[1] for w in group), max(w[0] + w[2] for w in group), max(w[1] + w[3] for w in group))
            # The gaps between the columns of a table are empty, but a picture between two text columns is not.
            spans = _gaps(group, gap, spans=True)
            if all(_ink(ink, (x0, box[1], x1, box[3])) < 0.01 for x0, x1 in spans):
                found.append(box)
            i = j + 1
        else:
            i += 1
    return found


def _alone(rows, i, j, near, gap):
    # Text in columns goes on above or below its part that looks like a table, but a table has other text around it.
    for k in (i - 1, j + 1):
        if 0 <= k < len(rows) and near(*sorted((rows[k], rows[i if k < i else j]), key=lambda r: r[0][1])) and _gaps(rows[k], gap):
            return False
    return True


def _ink(ink, box):
    left, top, right, bottom = (round(v) for v in box)
    if right <= left or bottom <= top:
        return 0
    return ink.crop((left, top, right, bottom)).histogram()[255] / ((right - left) * (bottom - top))


def _cells(row, cuts):
    cells = [[] for _ in range(len(cuts) + 1)]
    for word in row:
        mid = word[0] + word[2] / 2
        cells[sum(1 for c in cuts if c < mid)].append(word)
    return cells


def _extend(box, words, dpi):
    # The last row of a shaded table can be white, so a row of words just below the table and inside its width joins it.
    height = median([w[3] for w in words], 1)
    left, top, right, bottom = box
    tol = round(0.05 * dpi)
    below = [w for w in words if left - tol <= w[0] and w[0] + w[2] <= right + tol and bottom <= w[1] + w[3] / 2 <= bottom + 2 * height]
    # A body line below the table has no column gap, and only one white row can follow the last band.
    if below and len(_rows(below)) == 1 and min(w[1] for w in below) - bottom <= height and _gaps(below, COLUMN_GAP * height):
        bottom = max(w[1] + w[3] for w in below) + round(0.3 * height)
    return left, top, right, bottom


def _overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def find(page, words, dpi, read):
    # Returns the tables as (left, top, width, height, rows, ruled); read(image) gives the Tesseract words of a clean table image.
    from PIL import Image, ImageDraw
    page = page.convert('L')
    hist = page.reduce(4).histogram()
    total, acc, paper = sum(hist), 0, 255
    for value, count in enumerate(hist):
        acc += count
        if acc >= 0.9 * total:
            paper = value
            break
    ink = page.point([255 if v < INK_GRAY else 0 for v in range(256)])
    across, down = _rules(ink, dpi)
    boxes = [(box, ys, xs, 'grid') for box, ys, xs in _grids(across, down, dpi)]
    for kind, found in (('shaded', _shaded(_bands(page, paper, dpi), dpi)), ('plain', _plain(words, ink, dpi))):
        for box in found:
            box = _extend(box, words, dpi)
            if not any(_overlaps(box, b[0]) for b in boxes):
                boxes.append((box, None, None, kind))
    out = []
    pad = round(0.05 * dpi)
    for (left, top, right, bottom), ys, xs, kind in boxes:
        left, top, right, bottom = max(0, left - pad), max(0, top - pad), min(page.width, right + pad), min(page.height, bottom + pad)
        clean = Image.new('L', (right - left, bottom - top), 255)
        clean.paste(0, mask=ink.crop((left, top, right, bottom)))
        draw = ImageDraw.Draw(clean)
        # The ruled lines go, because Tesseract reads them as letters and they hide the words beside them.
        for t, b, l, r in across + down:
            if _overlaps((l, t, r, b), (left, top, right, bottom)):
                draw.rectangle((l - left - 1, t - top - 1, r - left, b - top), fill=255)
        if clean.histogram()[0] > MAX_INK * clean.width * clean.height:
            continue
        if ys is not None and _light_text(page, ys, xs, paper):
            continue
        # A mark without a letter or a digit is a speck or a part of a line, and it can join two columns.
        found = [(x + left, y + top, w, h, conf, text) for x, y, w, h, conf, text, *_ in read(clean) if re.search(r'[^\W_]', text)]
        if ys is not None:
            rows = [[[w for w in found if y0 <= w[1] + w[3] / 2 < y1 and x0 <= w[0] + w[2] / 2 < x1] for x0, x1 in zip(xs, xs[1:])] for y0, y1 in zip(ys, ys[1:])]
        else:
            gap = COLUMN_GAP * median([w[3] for w in found], 1)
            cuts = _gaps(found, gap)
            rows = [_cells(r, cuts) for r in _rows(found)]
        cells = [c for r in rows for c in r]
        confs = [w[4] for w in found if len(re.findall(r'[^\W_]', w[5])) >= 2]
        if (len(rows) < (MIN_ROWS if ys is not None or kind == 'shaded' else MIN_PLAIN_ROWS) or max((len(r) for r in rows), default=0) < 2 or sum(1 for c in cells if c) < MIN_FILLED * len(cells)
                or sum(confs) / max(1, len(confs)) < MIN_CONF):
            continue
        rows = [[' '.join(w[5] for line in _rows(c) for w in line) for c in r] for r in rows]
        out.append((left, top, right - left, bottom - top, rows, ys is not None))
    return out


def _light_text(page, ys, xs, paper):
    # The clean image loses light text on a gray cell together with the fill, so such a table stays a picture.
    for y0, y1 in zip(ys, ys[1:]):
        for x0, x1 in zip(xs, xs[1:]):
            inset = max(3, (y1 - y0) // 8)
            if x1 - x0 <= 2 * inset or y1 - y0 <= 2 * inset:
                continue
            hist = page.crop((x0 + inset, y0 + inset, x1 - inset, y1 - inset)).histogram()
            total = sum(hist)
            gray = sum(hist[INK_GRAY:max(INK_GRAY, paper - BAND_PAPER)])
            light = sum(hist[max(INK_GRAY, paper - BAND_PAPER // 2):])
            if gray > 0.5 * total and light > 0.02 * total:
                return True
    return False


def without_pictures(pictures, tables):
    # A table with lines looks like line art to the picture search, so a picture box on a table goes.
    def covered(p):
        part = [max(0, min(p[0] + p[2], t[0] + t[2]) - max(p[0], t[0])) * max(0, min(p[1] + p[3], t[1] + t[3]) - max(p[1], t[1])) for t in tables]
        return max(part, default=0) > PICTURE_OVERLAP * p[2] * p[3]
    return [p for p in pictures if not covered(p)]


def to_html(rows, ruled):
    border = ';border:1px solid' if ruled else ''
    cells = ''.join('<tr>' + ''.join(f'<td style="padding:0.1em 0.5em{border}">{html.escape(c)}</td>' for c in row) + '</tr>' for row in rows)
    return f'<table class="ocr-table" style="border-collapse:collapse;margin:0.5em auto">{cells}</table>'
