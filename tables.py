# calibre's reflow joins the cells of a table into lines, so calibre gets a table picture, and the plugin puts an HTML table there.

import html
import os
import re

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
NAME_RE = re.compile(r'ocr-table-\d+-\d+\.jpg')
IMG_RE = re.compile(r'<img\s[^>]*?src="(' + NAME_RE.pattern + r')"[^>]*>')


def _median(values, default=0):
    values = sorted(values)
    return values[len(values) // 2] if values else default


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


def _grids(across, down, dpi):
    # A grid has three or more horizontal and vertical lines that cross; a frame around a picture has only two of each.
    tol = round(0.03 * dpi)

    def cross(h, v):
        return h[2] - tol <= v[2] <= h[3] + tol and v[0] - tol <= h[0] <= v[1] + tol
    found = []
    for h in across:
        lines = [v for v in down if cross(h, v)]
        if len(lines) < 3:
            continue
        hs = [g for g in across if sum(cross(g, v) for v in lines) >= 2]
        vs = [v for v in down if sum(cross(g, v) for g in hs) >= 2]
        if len(hs) >= 3 and len(vs) >= 3:
            box = (min(v[2] for v in vs), min(g[0] for g in hs), max(v[3] for v in vs), max(g[1] for g in hs))
            # A diagram of boxes has lines that cross, but only a table has a frame around all its cells.
            wide = [g for g in hs if g[3] - g[2] >= FRAME * (box[2] - box[0])]
            tall = [v for v in vs if v[1] - v[0] >= FRAME * (box[3] - box[1])]
            if len(wide) < 2 or len(tall) < 2 or min(g[0] for g in wide) - box[1] > tol or box[3] - max(g[1] for g in wide) > tol:
                continue
            if box not in [f[0] for f in found]:
                found.append((box, sorted({(g[0] + g[1]) // 2 for g in hs}), sorted({(v[2] + v[3]) // 2 for v in vs})))
    return found


def _bands(page, paper, dpi):
    # A shaded row is a long run of gray in each pixel row, also between the letters, unlike a text line.
    fill = page.point([255 if v < paper - BAND_PAPER else 0 for v in range(256)])
    bands = [b for b in _group(_runs(fill, round(BAND_MIN * dpi)), 1) if b[1] - b[0] >= BAND_MIN_HEIGHT * dpi]
    out = []
    for top, bottom, left, right in bands:
        # A photo has many tones in each line, but a row of a shaded table has one tone, also when two rows touch.
        step = max(1, (bottom - top) // 8)
        if _median([_spread(page.crop((left, y, right, y + 1)).histogram()) for y in range(top, bottom, step)], 255) <= BAND_MAX_SPREAD:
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
    rows, height = [], _median([w[3] for w in words], 1)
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
    height = _median([w[3] for w in words], 1)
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
    height = _median([w[3] for w in words], 1)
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
        for t, b, l, r in across + [(v[2], v[3], v[0], v[1]) for v in down]:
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
            gap = COLUMN_GAP * _median([w[3] for w in found], 1)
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


def repair_html(index, tables, log):
    # Puts the HTML tables in the place of their pictures, and removes the pictures from the book.
    if not tables:
        return 0
    try:
        with open(index, encoding='utf-8') as f:
            text = f.read()
        done = set()

        def table(name):
            done.add(name)
            return to_html(*tables[name])

        def para(m):
            names = [n for n in IMG_RE.findall(m.group(2)) if n in tables]
            if not names:
                return m.group(0)
            parts = re.split(IMG_RE, m.group(2))
            if any('<' in part for part in parts[::2]):
                # An inline tag around the picture cannot be split, so the tables go after the paragraph.
                rest = IMG_RE.sub(lambda i: '' if i.group(1) in tables else i.group(0), m.group(2))
                return (f'<p{m.group(1)}>{rest}</p>\n' if rest.strip() else '') + '\n'.join(table(n) for n in names)
            out, attrs, tags = [], m.group(1), IMG_RE.findall(m.group(2))
            whole = [t.group(0) for t in IMG_RE.finditer(m.group(2))]
            for n, part in enumerate(parts):
                if n % 2:
                    name = tags[n // 2]
                    out.append(table(name) if name in tables else whole[n // 2])
                elif part.strip():
                    # Only the first part keeps the id, because an id must be unique.
                    out.append(f'<p{attrs}>{part}</p>')
                    attrs = re.sub(r'\s+id="[^"]*"', '', attrs)
            return '\n'.join(out)
        text = re.sub(r'<p\b([^>]*)>(.*?)</p>', para, text, flags=re.S)
        # calibre can also give a picture outside a paragraph, and a table can stand in its place there.
        text = IMG_RE.sub(lambda m: table(m.group(1)) if m.group(1) in tables else m.group(0), text)
        from calibre_plugins.pdf_ocr.layerfix import write
        write(index, text)
        folder = os.path.dirname(index)
        opf = os.path.join(folder, 'metadata.opf')
        if done and os.path.exists(opf):
            with open(opf, encoding='utf-8') as f:
                manifest = f.read()
            for name in done:
                manifest = re.sub(r'\s*<item\b[^>]*href="' + re.escape(name) + r'"[^>]*/>', '', manifest)
            write(opf, manifest)
        xml = os.path.join(folder, 'index.xml')
        if done and os.path.exists(xml):
            # calibre also reads the links of index.xml, which is in the book, so the removed pictures go from it too.
            with open(xml, encoding='utf-8') as f:
                raw = f.read()
            write(xml, re.sub(r'<image\b[^>]*src="(' + NAME_RE.pattern + r')"[^>]*/>', lambda m: '' if m.group(1) in done else m.group(0), raw))
        for name in done:
            if os.path.exists(os.path.join(folder, name)):
                os.remove(os.path.join(folder, name))
        log.info(f'PDF OCR: {len(done)} tables made from {len(tables)} found')
        return len(done)
    except Exception as e:
        # A table picture is still in the book, so an error keeps the HTML of calibre.
        log.warn(f'PDF OCR: table repair failed: {e}')
        return 0
