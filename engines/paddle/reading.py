# The PaddleOCR models on a page image: the search for the text lines, and the letters of each line with their places.

import re
import struct
import threading
import unicodedata

from calibre_plugins.pdf_ocr.engines.paddle import onnx
from calibre_plugins.pdf_ocr.page.ink_pictures import INK_CONTRAST, paper_level

# The normal values of PaddleOCR for the line search.
SEARCH_SIDE = 960
MIN_INK, MIN_SCORE = 0.3, 0.6
# The lines of a magazine page become too thin at the normal size, so a large page keeps this part of its size.
SEARCH_PART = 0.4
# The memory of the search grows with the image and several pages go at the same time, so a very large page gets this limit.
SEARCH_PIXELS = 4_000_000
# PaddleOCR grows a box by 1.5, but then the model loses spaces and marks at the cut edges of the letters.
GROW = 2.0
# Signs above and below the letters of these scripts reach into the next line, so a smaller box reads them better.
GROW_TALL, TALL = 1.75, ('arabic', 'hindi', 'tamil', 'telugu', 'thai')
RIGHT_TO_LEFT = ('arabic',)
MAX_LINES = 1000
# The recognition model reads lines of this height, and a very wide line gets narrow to stay in memory.
LINE_HEIGHT, MAX_LINE_WIDTH = 48, 3200
# PaddleOCR drops the lines below this confidence, which are mostly parts of pictures.
MIN_LINE = 0.5
# A line above this confidence is clear text, and marks of turned text are below it.
CLEAR_LINE = 0.8
# A box this many times as high as wide is a line on its side.
TALL_BOX = 1.5
SEARCH_SCALES = tuple((1 / 255 / spread, -mean / spread) for mean, spread in ((0.485, 0.229), (0.456, 0.224), (0.406, 0.225)))
READ_SCALES = ((1 / 127.5, -1.0),) * 3
# This part of the box height at the top and at the bottom is mostly the margin that the search adds.
EDGE = 6
# A gap of this part of the box height, which is almost the height of the letters, is never inside a word.
WIDE_GAP = 0.6
# From this character on, the signs of Chinese, Japanese and Korean have wide margins of their own.
WIDE_SIGNS = chr(0x2E80)
# A column of a line is empty when at most 4 of 255 parts of it have ink.
EMPTY_COLUMNS = re.compile(b'[\x00-\x04]+')
# The marks inside a number, the signs after a number, and the pairs of brackets, for the reading order of a right-to-left line.
NUMBER_MARKS, NUMBER_SIGNS = '.,:/-+٫٬', '%٪‰°'
MIRROR = dict(zip('()[]{}«»<>', ')(][}{»«><'))


def characters(text, classes):
    # Returns the character of each class; the first class is the blank, and most models have a space after the dictionary.
    chars = [''] + text.split('\n')[:-1]
    if len(chars) + 1 == classes:
        chars.append(' ')
    # A wrong dictionary gives wrong letters without an error.
    if len(chars) != classes:
        raise ValueError(f'the model has {classes} characters, and its dictionary has {len(chars) - 1}')
    return chars


def _channels(image, scales):
    # The page is gray, so the three colour channels differ only in their scale.
    gray = image.convert('F')
    return b''.join(gray.point(lambda v, a=a, b=b: v * a + b).tobytes() for a, b in scales)


def _padded(image, step):
    from PIL import Image
    size = tuple(-(-side // step) * step for side in image.size)
    if size == image.size:
        return image
    out = Image.new('L', size, 0)
    out.paste(image, (0, 0))
    return out


def _connected(data, width):
    # Returns the boxes (left, top, right, bottom) of the connected areas of a mask, with the last column and row in the box.
    parent, runs = [], []

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    before, now, row = [], [], -1
    for m in re.finditer(b'\xff+', data):
        start, end = m.span()
        # The mask has no row ends, so a run can go on into the next row.
        while start < end:
            y = start // width
            stop = min(end, (y + 1) * width)
            left, right = start - y * width, stop - y * width
            if y != row:
                before, now, row = (now if y == row + 1 else []), [], y
            k = len(parent)
            parent.append(k)
            for a, b, other in before:
                if a < right and left < b:
                    parent[root(k)] = root(other)
            now.append((left, right, k))
            runs.append((left, y, right - 1))
            start = stop
    boxes = {}
    for k, (left, y, right) in enumerate(runs):
        box = boxes.setdefault(root(k), [left, y, right, y])
        box[0], box[2], box[3] = min(box[0], left), max(box[2], right), y
    return [tuple(box) for box in boxes.values()]


def line_boxes(chance, part=GROW):
    # Returns the boxes of the text lines from the map of the search model, a gray image where white is text.
    mask = chance.point([255 if v > MIN_INK * 255 else 0 for v in range(256)]).tobytes()
    out = []
    for x0, y0, x1, y1 in _connected(mask, chance.width):
        w, h = x1 - x0, y1 - y0
        if w < 1 or h < 1:
            continue
        # Only the pixels of text count, because a long line that is not quite level has much paper in its box.
        counts = [n if v > MIN_INK * 255 else 0 for v, n in enumerate(chance.crop((x0, y0, x1 + 1, y1 + 1)).histogram())]
        if sum(v * n for v, n in enumerate(counts)) / sum(counts) < MIN_SCORE * 255:
            continue
        # The model marks only the middle of a line, so the box grows on each side.
        grow = w * h * part / (2 * (w + h))
        out.append((x0 - grow, y0 - grow, x1 + grow, y1 + grow))
    return out[:MAX_LINES]


def decode(best, sure, chars):
    # Returns (character, confidence, step) of a line; a character that goes over some steps counts once.
    out, last = [], 0
    for step, (k, p) in enumerate(zip(best, sure)):
        if k and k != last:
            out.append((chars[k], p, step))
        last = k
    return out


def _direction(char):
    kind = unicodedata.bidirectional(char)
    return {'L': 'left', 'EN': 'number', 'AN': 'number', 'R': 'right', 'AL': 'right'}.get(kind)


def _run_end(kinds, chars, start):
    # Returns the end of the number or the Latin words from start, which people read from left to right also in an Arabic line.
    end = start + 1
    for k in range(start + 1, len(chars)):
        if kinds[k] == 'right':
            break
        gap = chars[end:k]
        # Two numbers with a space between them are two words of the Arabic line, and a mark such as a comma is inside one number.
        if kinds[k] == 'left' and (kinds[end - 1] == 'left' or not gap) or kinds[k] == 'number' and (
                kinds[end - 1] == 'left' or not gap or len(gap) == 1 and gap in NUMBER_MARKS):
            end = k + 1
    text = chars[start:end]
    if end < len(chars) and any(chars[end] == close and text.count(opening) > text.count(close) for opening, close in ('()', '[]', '{}')):
        end += 1
    return end


def logical(letters):
    # Turns the letters of a line from their places on the page into the reading order, if the line has right-to-left letters.
    chars = ''.join(letter[0] for letter in letters)
    kinds = [_direction(char) for char in chars]
    if 'right' not in kinds:
        return letters
    parts, k = [], 0
    while k < len(letters):
        end = _run_end(kinds, chars, k) if kinds[k] in ('left', 'number') else k + 1
        while end < len(letters) and kinds[end - 1] == 'number' and chars[end] in NUMBER_SIGNS:
            end += 1
        # A bracket has the shape that the page shows, and in the reading order it is the other one of the pair.
        parts.append(letters[k:end] if kinds[k] in ('left', 'number') else [(MIRROR.get(chars[k], chars[k]), *letters[k][1:])])
        k = end
    return [letter for part in reversed(parts) for letter in part]


def _gap(columns, low, high):
    return max((m.end() - m.start() for m in EMPTY_COLUMNS.finditer(columns[low:high])), default=0)


def words(letters, columns, wide=None):
    # Returns (text, left, right, confidence) of the words of a line; columns has the ink of each pixel column of the line image.
    parts, cur = [], []
    for char, p, x in letters + [(' ', 1.0, 0)]:
        # The model can miss the space in a very wide gap, for example before a page number.
        split = wide and cur and max(char, cur[-1][0]) < WIDE_SIGNS and not char.isspace() and _gap(columns, *sorted((int(cur[-1][1]), int(x)))) >= wide
        if not char.isspace() and not split:
            cur.append((char, x, p))
        elif cur:
            # One wrong letter makes a wrong word, so the worst letter gives the confidence of the word.
            parts.append((''.join(c for c, _, _ in cur), min(x for _, x, _ in cur), max(x for _, x, _ in cur), min(p for _, _, p in cur)))
            cur = [(char, x, p)] if split else []
    ink = [x for x, v in enumerate(columns) if v > 4]
    if not ink or not parts:
        return [(text, int(a), int(b) + 1, p) for text, a, b, p in parts]
    order = sorted(range(len(parts)), key=lambda k: parts[k][1])
    # Ink that starts only after the first word belongs to other words, so a pale word keeps the places of its letters.
    first, last = parts[order[0]], parts[order[-1]]
    edges = [ink[0] if ink[0] <= first[2] else int(first[1])]
    for a, b in zip(order, order[1:]):
        # The model knows where a space is only by its step, and the widest gap there gives the edges of both words.
        low, high = int(parts[a][2]), int(parts[b][1]) + 1
        gaps = [(m.end() - m.start(), m.start() + low, m.end() + low) for m in EMPTY_COLUMNS.finditer(columns[low:high])]
        edges += max(gaps)[1:] if gaps else [(low + high) // 2] * 2
    edges.append(ink[-1] + 1 if ink[-1] >= last[1] else int(last[2]) + 1)
    places = {k: (edges[2 * n], edges[2 * n + 1]) for n, k in enumerate(order)}
    return [(text, places[k][0], max(places[k]), p) for k, (text, _, _, p) in enumerate(parts)]


class Reader:
    def __init__(self, library, search, read, dictionary, model):
        self.runtime = onnx.Runtime(library)
        self.right_to_left = model in RIGHT_TO_LEFT
        self.grow = GROW_TALL if model in TALL else GROW
        self.dictionary, self.chars = dictionary, None
        self.models, self.lock = (search, read, onnx.best_model()), threading.Lock()
        self.search = self.read = self.best = self.error = None

    def close(self):
        self.runtime.close()

    def load(self):
        # A book that comes from the cache needs no models, so the first page that needs them loads them.
        with self.lock:
            if self.models:
                models, self.models = self.models, None
                try:
                    self.search, self.read, self.best = (self.runtime.load(model) if model else None for model in models)
                except Exception as e:
                    # Another try would load the first model again for each page, so all pages get this error.
                    self.error = e
                    self.runtime.close()
            if self.error:
                raise RuntimeError(f'the PaddleOCR models could not load: {self.error}')

    def lines(self, page):
        # Returns [(box, words, confidence)] of a gray page image, the count of its upright boxes without a clear read, and of all boxes.
        self.load()
        out, tall, boxes = [], 0, self._boxes(page)
        for box in boxes:
            found = self._line(page, box)
            if found and found[1] >= MIN_LINE:
                out.append((box, *found))
            # The letters of a line on its side can read as marks.
            if box[3] - box[1] > TALL_BOX * (box[2] - box[0]) and (not found or found[1] < CLEAR_LINE):
                tall += 1
        return out, tall, len(boxes)

    def line(self, page, box):
        # Returns (words, confidence) of one line that another read found, or None.
        self.load()
        return self._line(page, box)

    def _boxes(self, page):
        from PIL import Image
        scale = min(1.0, max(SEARCH_PART, SEARCH_SIDE / max(page.size)), (SEARCH_PIXELS / (page.width * page.height)) ** 0.5)
        small = page if scale == 1 else page.resize([max(1, int(side * scale)) for side in page.size], Image.Resampling.LANCZOS)
        small = _padded(small, 32)
        shape, data = self.runtime.run(self.search, _channels(small, SEARCH_SCALES), (1, 3, small.height, small.width))
        if shape != (1, 1, small.height, small.width):
            raise ValueError(f'the search model gave the shape {shape}')
        chance = Image.frombytes('F', small.size, data).point(lambda v: v * 255 + 0.5).convert('L')
        boxes = [[round(v / scale) for v in box] for box in line_boxes(chance, self.grow)]
        boxes = [(max(0, a), max(0, b), min(page.width, c), min(page.height, d)) for a, b, c, d in boxes]
        return [box for box in boxes if box[2] > box[0] and box[3] > box[1]]

    def _line(self, page, box):
        from PIL import Image
        crop = page.crop(box)
        width = min(MAX_LINE_WIDTH, max(1, int(crop.width * LINE_HEIGHT / crop.height)))
        image = _padded(crop.resize((width, LINE_HEIGHT), Image.Resampling.LANCZOS), 4)
        shape, sure, best = self.runtime.run(self.read, _channels(image, READ_SCALES), (1, 3, LINE_HEIGHT, image.width), self.best)
        if len(shape) != 3 or shape[0] != 1:
            raise ValueError(f'the text model gave the shape {shape}')
        if self.chars is None:
            self.chars = characters(self.dictionary, shape[2])
        letters = decode(struct.unpack(f'<{shape[1]}q', best), struct.unpack(f'<{shape[1]}f', sure), self.chars)
        if not letters:
            return None
        pixel = image.width / shape[1] * crop.width / width
        letters = [(char, p, (step + 0.5) * pixel) for char, p, step in letters]
        dark = paper_level(crop) - INK_CONTRAST
        # The edges of the box can have ink of other lines or of a gray band, which hides the gaps between the words.
        edge = crop.height // EDGE
        middle = crop.crop((0, edge, crop.width, crop.height - edge))
        columns = middle.point([255 if v < dark else 0 for v in range(256)]).resize((crop.width, 1), Image.Resampling.BOX).tobytes()
        if self.right_to_left:
            letters = logical(letters)
        found = [(text, box[0] + a, box[0] + b, p) for text, a, b, p in words(letters, columns, WIDE_GAP * crop.height)]
        return (found, sum(p for _, p, _ in letters) / len(letters)) if found else None
