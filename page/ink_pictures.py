# The picture search in a page image: ink that is not near text is a picture.

import contextlib
import re

from calibre_plugins.pdf_ocr.page.common import DPI, beside_text, is_short_text, is_word_line, open_image, without_signs

# Tesseract marks a picture as a block without words; a smaller block is a rule, a speck or an ornament, in inches.
PICTURE_MIN_SIDE = 0.4
PICTURE_MIN_AREA = 1.0
# A block nearer than this to the page edge, in inches, or longer than this many times its width, is a scan border.
PICTURE_EDGE = 0.1
PICTURE_MAX_RATIO = 12
# A part of a drawing can be narrower than a picture, and it stands at most this far from the drawing, in inches.
PART_MIN_SIDE = 0.08
PART_GAP = 0.3
# The longest stroke of a part goes along this share of it.
PART_STROKE = 0.7
# Cells of 1/50 inch are fast, and they are small enough that a picture does not join the text near it.
INK_CELL = 1 / 50
# One dark pixel can be dust, so a cell must have this many dark pixels to have ink.
INK_MIN_PIXELS = 2
# A dark pixel is darker than the paper by this value, and never lighter than INK_MAX_GRAY.
INK_CONTRAST = 60
INK_MAX_GRAY = 140
# Ink nearer than this to a read word, in inches, belongs to the text: punctuation, accents and underlines.
INK_TEXT_MARGIN = 0.12
# Marks that Tesseract reads from a picture have a low confidence, so a word needs this confidence to be text.
INK_WORD_CONF = 40
# A scan border is a dark strip along a page edge, at most this wide in inches, with ink in this part of its length.
INK_BORDER_WIDTH = 0.6
INK_BORDER_FILL = 0.7
# Text remains and thin rules fill less of their box with ink cells than a picture does.
INK_MIN_FILL = 0.15
# A map of thin lines fills less, but this part of the area inside its edges has ink, unlike a frame around text.
LINE_MIN_FILL = 0.07
# A sketch of a few lines is small or almost empty, but two sketches side by side are a picture; the values are in inches.
SKETCH_LONG = 0.5
SKETCH_SHORT = 0.2
SKETCH_GAP = 1.0
# A lower row can be a heading that OCR did not read, and OCR reads it again later when it is no picture.
SKETCH_ROW = 0.6
# The lines of a frame are nearer than this many cells to the edge of its box.
FRAME_CELLS = 4
# A box of short lines with this mean confidence is a table with shaded cells, and it stays text.
TABLE_MIN_CONF = 85
# The lines of a table fill its height, but the names under two photos stand in one part of the box.
TABLE_MIN_HEIGHT = 0.5
# In a group of photos, at least this part of the box has solid ink, in squares of so many cells.
SOLID_CELLS = 9
SOLID_SHARE = 0.1
# At least this part of the words between the photos stands on the paper.
PAPER_WORDS = 0.8
# OCR can read marks of a photo as a few lines without a word, at most this part of the lines.
DROPPED_LINES = 0.2
# In the box of a word on the paper, at least this part of the pixels is light.
PAPER_LIGHT = 0.5

# A photo that fills a page is darker than paper and has many tones, but a coloured page has one tone.
PHOTO_MEDIAN = 195
PHOTO_LIGHT = 215
PHOTO_TONES = 40
PHOTO_SEEN = 0.05
# Paper has one tone behind its letters, and so has a black ground, but the dark sea of a photo can have one tone too.
PHOTO_EVEN = 10
PHOTO_DARK = (50, 120)


def _full_photo(page, f):
    # The sky or the water of a photo can be as light as paper, and the ink search then takes only parts of the photo.
    small = page.reduce(f)
    w, h = small.size
    dx, dy = round(w * PHOTO_SEEN), round(h * PHOTO_SEEN)
    # The edges can show the white bed of the scanner.
    values = sorted(small.crop((dx, dy, w - dx, h - dy)).tobytes())

    def level(share):
        return values[int(share * (len(values) - 1))]
    if not values or level(0.5) >= PHOTO_MEDIAN or level(0.75) >= PHOTO_LIGHT or level(0.95) - level(0.05) < PHOTO_TONES:
        return None
    middle = level(0.5)
    if not PHOTO_DARK[0] <= middle < PHOTO_DARK[1] and 2 * sum(abs(v - middle) <= PHOTO_EVEN for v in values) >= len(values):
        return None
    return (0, 0, page.width, page.height)


def _merge_boxes(boxes):
    # Tesseract can split one picture into blocks that overlap, so such blocks become one box around all of them.
    boxes = list(boxes)
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
                    boxes[i] = (x0, y0, max(a[0] + a[2], b[0] + b[2]) - x0, max(a[1] + a[3], b[1] + b[3]) - y0)
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    return boxes


def parse_pictures(raw, dpi=DPI):
    # Returns the boxes (left, top, width, height) in pixels of the blocks without words, which Tesseract finds for pictures, from top to bottom.
    blocks, worded, page = {}, set(), (0, 0)
    for row in raw.decode('utf-8', 'replace').splitlines()[1:]:
        cols = row.split('\t')
        if len(cols) < 12:
            continue
        key = tuple(cols[1:3])
        if cols[0] == '1':
            page = (int(cols[8]), int(cols[9]))
        elif cols[0] == '2':
            blocks[key] = tuple(int(c) for c in cols[6:10])
        elif cols[0] == '5' and cols[11].strip():
            worded.add(key)
    side, area = PICTURE_MIN_SIDE * dpi, PICTURE_MIN_AREA * dpi * dpi
    edge = PICTURE_EDGE * dpi

    def picture(box):
        # A dark scan border or a gutter shadow touches the page edge or is a long thin strip, and it is not a picture.
        at_edge = box[0] <= edge or box[1] <= edge or box[0] + box[2] >= page[0] - edge or box[1] + box[3] >= page[1] - edge
        return min(box[2], box[3]) >= side and box[2] * box[3] >= area and not at_edge and max(box[2], box[3]) <= PICTURE_MAX_RATIO * min(box[2], box[3])
    boxes = _merge_boxes([box for key, box in blocks.items() if key not in worded and picture(box)])
    # calibre puts each picture before the first text below its top, and it expects the pictures of a page in that order.
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def _text_word(word):
    # Text has letters or digits with a high confidence; marks read from a picture have neither.
    text = without_signs(word[5])
    letters = len(re.findall(r'[^\W\d_]', text))
    digits = len(re.findall(r'\d', text))
    return word[4] >= INK_WORD_CONF and letters + digits >= 0.6 * len(text) and (letters >= 2 or digits >= 2)


def _components(grid, w, h):
    # Returns (left, top, right, bottom, cells) of each group of ink cells that touch in the grid, which has one byte for each cell.
    seen = bytearray(len(grid))
    out = []
    for start in range(len(grid)):
        if not grid[start] or seen[start]:
            continue
        seen[start] = 1
        stack, cells = [start], 0
        x0 = x1 = start % w
        y0 = y1 = start // w
        while stack:
            i = stack.pop()
            cells += 1
            x, y = i % w, i // w
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for ny in (y - 1, y, y + 1):
                if 0 <= ny < h:
                    for nx in (x - 1, x, x + 1):
                        j = ny * w + nx
                        if 0 <= nx < w and grid[j] and not seen[j]:
                            seen[j] = 1
                            stack.append(j)
        out.append((x0, y0, x1 + 1, y1 + 1, cells))
    return out


def _clear_borders(grid, w, h, width):
    # A scan border or a gutter shadow joins a picture to the page edge, so the dark strips at the edges go first.
    def clear(cells):
        for i in cells:
            grid[i] = 0
    for n, size, line in ((w, h, lambda c: range(c, w * h, w)), (h, w, lambda r: range(r * w, (r + 1) * w))):
        for order in (range(0, min(width, n)), range(n - 1, max(-1, n - 1 - width), -1)):
            last = None
            for k, i in enumerate(order):
                if sum(grid[j] for j in line(i)) > INK_BORDER_FILL * size:
                    last = k
                elif last is not None or k > 3:
                    break
            if last is not None:
                for i in list(order)[:last + 2]:
                    clear(line(i))


# Byte tables that map each nonzero cell to 1 or to 255 in one C step instead of a Python loop over the cells.
ONE = bytes([0] + [1] * 255)
FULL = bytes([0] + [255] * 255)


def paper_level(page):
    # Returns the gray level of the paper, because most of a page is paper, and the paper is lighter than 90 % of the pixels.
    hist = page.reduce(4).histogram()
    total, acc = sum(hist), 0
    for value, count in enumerate(hist):
        acc += count
        if acc >= 0.9 * total:
            return value
    return 255


def _line_picture(grid, w, x0, y0, x1, y1):
    # Tells if the box has lines inside, and not only around its text.
    left, top, right, bottom = x0 + FRAME_CELLS, y0 + FRAME_CELLS, x1 - FRAME_CELLS, y1 - FRAME_CELLS
    if right <= left or bottom <= top:
        return False
    return sum(sum(grid[y * w + left:y * w + right]) for y in range(top, bottom)) >= LINE_MIN_FILL * (right - left) * (bottom - top)


def _photo_group(cells, solid, text, words, dark, f):
    # Tells if a box has large dark areas and its words stand beside them, unlike the words in the shaded cells of a table.
    x0, y0, x1, y1 = cells
    if solid.crop(cells).histogram()[255] < SOLID_SHARE * (x1 - x0) * (y1 - y0):
        return False

    def inside(found):
        return [word for word in found if x0 * f <= word[0] + word[2] / 2 <= x1 * f and y0 * f <= word[1] + word[3] / 2 <= y1 * f]
    parts, lines = {}, []
    for word in inside(words):
        parts.setdefault(word[6], []).append(word)
    for line in parts.values():
        left, top = min(word[0] for word in line), min(word[1] for word in line)
        lines.append((left, top, max(word[0] + word[2] for word in line) - left, max(word[1] + word[3] for word in line) - top, ' '.join(word[5] for word in line)))
    # The cut of a picture drops a line without a real word, so a number or a lone short name keeps the box as text.
    dropped = [line for line in lines if re.search(r'[^\W_]', line[4]) and not is_word_line(line[4]) and not (is_short_text(line[4]) and beside_text(line, lines))]
    if any(is_short_text(line[4]) for line in dropped) or len(dropped) > DROPPED_LINES * len(lines):
        return False
    light = [dark.crop((x, y, x + w, y + h)).histogram()[0] >= PAPER_LIGHT * w * h for x, y, w, h, *_ in inside(text)]
    return sum(light) >= PAPER_WORDS * len(light)


def _sketch_rows(parts, boxes, words, dpi):
    # Returns the boxes around the sketches that stand side by side, because one alone can also be a mark or the rest of a stamp.
    def empty(box):
        return not any(box[0] < x + w and x < box[0] + box[2] and box[1] < y + h and y < box[1] + box[3] for x, y, w, h, *_ in words)

    def beside(a, b):
        gap = max(a[0], b[0]) - min(a[0] + a[2], b[0] + b[2])
        common = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
        return gap <= SKETCH_GAP * dpi and common >= 0.5 * min(a[3], b[3])
    rows = []
    for box in sorted(box for box in parts if empty(box)):
        near = [row for row in rows if any(beside(box, other) for other in row)]
        rows = [row for row in rows if not any(row is other for other in near)] + [sum(near, []) + [box]]
    out = []
    for row in rows:
        # A sketch beside a found picture is a part of the same row.
        row = row + [other for other in boxes if any(beside(box, other) for box in row)]
        x0, y0 = min(b[0] for b in row), min(b[1] for b in row)
        box = (x0, y0, max(b[0] + b[2] for b in row) - x0, max(b[1] + b[3] for b in row) - y0)
        if len(row) > 1 and box[3] >= SKETCH_ROW * dpi and box[2] * box[3] >= PICTURE_MIN_AREA * dpi * dpi and empty(box):
            out.append(box)
    return out


def ink_pictures(image_path, words, dpi=DPI, contrast=INK_CONTRAST, max_gray=INK_MAX_GRAY, image=None):
    # Returns the picture boxes (left, top, width, height) in pixels from the ink of the page that is not text, or None without Pillow.
    try:
        from PIL import Image, ImageChops, ImageDraw, ImageFilter
    except ImportError:
        return None
    # A caller that has the decoded page gives it, and then the function ignores image_path and does not read the large file again.
    with (contextlib.nullcontext(image) if image is not None else open_image(image_path)) as page:
        page = page if page.mode == 'L' else page.convert('L')
        f = max(1, round(dpi * INK_CELL))
        w, h = page.width // f, page.height // f
        if w < 3 or h < 3:
            return []
        photo = None if words else _full_photo(page, f)
        if photo:
            return [photo]
        paper = paper_level(page)
        limit = min(max_gray, paper - contrast)
        dark = page.crop((0, 0, w * f, h * f)).point([255 if v < limit else 0 for v in range(256)])
    # reduce() gives the mean of each cell, so the mean shows the number of dark pixels in it.
    least = 255 * INK_MIN_PIXELS // (f * f)
    ink = dark.reduce(f).point([255 if v >= least else 0 for v in range(256)])
    grid = bytearray(ink.tobytes().translate(ONE))
    _clear_borders(grid, w, h, round(INK_BORDER_WIDTH * dpi / f))
    edge = max(1, round(PICTURE_EDGE * dpi / f))
    for y in range(h):
        if y < edge or y >= h - edge:
            grid[y * w:(y + 1) * w] = bytes(w)
        else:
            grid[y * w:y * w + edge] = bytes(edge)
            grid[(y + 1) * w - edge:(y + 1) * w] = bytes(edge)
    text = [word for word in words if _text_word(word)]
    near = Image.new('L', (w, h), 0)
    draw = ImageDraw.Draw(near)
    # A larger box is the same as a dilation of the boxes, and it costs much less than a large MaxFilter.
    margin = round(INK_TEXT_MARGIN * dpi / f) + 1
    for x, y, ww, hh, *_ in text:
        draw.rectangle((x // f - margin, y // f - margin, (x + ww) // f + margin, (y + hh) // f + margin), fill=255)
    core = ImageChops.subtract(Image.frombytes('L', (w, h), bytes(grid).translate(FULL)), near)
    # A small dilation and erosion join the strokes of a line picture, but they do not join a picture to the text.
    core = core.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    side, area = PICTURE_MIN_SIDE * dpi, PICTURE_MIN_AREA * dpi * dpi
    boxes, sketches, parts = [], [], []
    solid = core.filter(ImageFilter.MinFilter(SOLID_CELLS))
    cells_of_page = bytearray(core.tobytes().translate(ONE))
    for x0, y0, x1, y1, cells in _components(cells_of_page, w, h):
        box = (x0 * f, y0 * f, (x1 - x0) * f, (y1 - y0) * f)
        # A shadow of the scanner is also long and almost empty, but it is much narrower than a sketch.
        if SKETCH_LONG * dpi <= max(box[2], box[3]) <= PICTURE_MAX_RATIO * min(box[2], box[3]) and min(box[2], box[3]) >= SKETCH_SHORT * dpi:
            sketches.append(box)
        # A rule is thinner than a strip or a seam of a drawing, and a speck is shorter.
        if max(box[2], box[3]) >= side and min(box[2], box[3]) >= PART_MIN_SIDE * dpi:
            parts.append(box)
        if min(box[2], box[3]) < side or box[2] * box[3] < area or max(box[2], box[3]) > PICTURE_MAX_RATIO * min(box[2], box[3]):
            continue
        if cells < INK_MIN_FILL * (x1 - x0) * (y1 - y0) and not _line_picture(cells_of_page, w, x0, y0, x1, y1) or (
                _table(box, text, words) and not _photo_group((x0, y0, x1, y1), solid, text, words, dark, f)):
            continue
        boxes.append(box)
    # A chapter number can be one sign, and it can stand between two ornaments.
    signs = [word for word in words if word[4] >= INK_WORD_CONF and re.search(r'[^\W_]', word[5])]
    boxes += _sketch_rows([box for box in sketches if box not in boxes], boxes, signs, dpi)
    # Two parts of one picture that do not touch can have boxes that overlap, and the book must not show that area twice.
    boxes = _merge_boxes(_with_parts(_merge_boxes(boxes), [box for box in parts if box not in boxes], words, PART_GAP * dpi, lambda box: _printed(dark, box)))
    # calibre puts each picture before the first text below its top, and it expects the pictures of a page in that order.
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def _printed(dark, box):
    # Letters and words are short pieces, but one stroke goes along most of a strip, a seam or a frame.
    part = dark.crop((box[0], box[1], box[0] + box[2], box[1] + box[3])).reduce(2).point([0] + [1] * 255)
    longest = max((max(x1 - x0, y1 - y0) for x0, y0, x1, y1, _ in _components(bytearray(part.tobytes()), *part.size)), default=0)
    return 2 * longest < PART_STROKE * max(box[2], box[3])


def _with_parts(boxes, parts, words, gap, printed=lambda box: False):
    # A long strip or an empty frame is no picture alone, but beside a drawing it is a part of it.
    real = [w for w in words if re.search(r'[^\W_]', w[5]) and not re.fullmatch(r'[Il|\W_]+', w[5])]

    def texts(box):
        return sum(box[0] <= w[0] + w[2] / 2 <= box[0] + box[2] and box[1] <= w[1] + w[3] / 2 <= box[1] + box[3] for w in real)

    def near(a, b):
        return max(a[0], b[0]) - min(a[0] + a[2], b[0] + b[2]) <= gap and max(a[1], b[1]) - min(a[1] + a[3], b[1] + b[3]) <= gap
    parts, found = [box for box in parts if not texts(box)], True
    while found:
        found = False
        for part in parts:
            # The search for lost lines must still see print that nobody read, and only a part near a picture needs this slow check.
            if any(near(box, part) for box in boxes) and printed(part):
                parts, found = [p for p in parts if p is not part], True
                break
            for box in boxes:
                if not near(box, part):
                    continue
                # The larger box can also meet other pictures, and no text may stand between any of them.
                joined = _merge_boxes([(min(box[0], part[0]), min(box[1], part[1]), max(box[0] + box[2], part[0] + part[2]) - min(box[0], part[0]),
                                        max(box[1] + box[3], part[1] + part[3]) - min(box[1], part[1]))] + [b for b in boxes if b is not box])
                if sum(map(texts, joined)) == sum(map(texts, boxes)):
                    boxes, parts, found = joined, [p for p in parts if p is not part], True
                    break
            if found:
                break
    return boxes


def _table(box, words, marks=()):
    # Shaded table cells are ink, but all their lines are short, and Tesseract reads their text words with a high confidence.
    lines, tops, bottoms = {}, [], []
    for word in words:
        if box[0] <= word[0] + word[2] / 2 <= box[0] + box[2] and box[1] <= word[1] + word[3] / 2 <= box[1] + box[3]:
            lines.setdefault(word[6], []).append(word[4])
    # A row of single digits has no text word, but it is a part of the height of the table.
    for word in (*words, *marks):
        if box[0] <= word[0] + word[2] / 2 <= box[0] + box[2] and box[1] <= word[1] + word[3] / 2 <= box[1] + box[3]:
            tops.append(word[1])
            bottoms.append(word[1] + word[3])
    confs = [c for line in lines.values() for c in line]
    return (len(lines) >= 2 and all(len(line) <= 3 for line in lines.values()) and sum(confs) / len(confs) >= TABLE_MIN_CONF
            and max(bottoms) - min(tops) >= TABLE_MIN_HEIGHT * box[3])
