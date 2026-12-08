# Bold and italic words of a scanned page, which Tesseract does not give, found from the width and the slant of their strokes.

import operator
import re
from xml.sax.saxutils import escape

# Italic letters lean by about 12 degrees, so their strokes stand upright after a shear of this size.
SLANT = 0.22
# An italic word gives much sharper columns after the shear than before it; an upright word gives softer columns.
ITALIC_RATIO = 1.25
# A ratio between these two limits is not sure, so the word takes the style of its neighbours, as for a short word.
UPRIGHT_RATIO = 1.0
# Bold strokes are about one and a half times as wide as regular strokes of the same type size.
BOLD_RATIO = 1.3
REGULAR_RATIO = 1.15
INK_GRAY = 128
MIN_INK = 20
# A short word has too few strokes for a sure measure, so it takes the style of its two neighbours.
MIN_LETTERS = 3
# A two-letter word such as "of" can lean by the hook of its letters, so it is italic only next to an italic word.
SHORT_LETTERS = 2
# A page with few words gives a bad median of its stroke width, so it uses the median of the book.
MIN_PAGE_WORDS = 40


class Text(str):
    # The text of a line that keeps the measures, the style and the box of each word, which are in the order of its words.
    words = ()
    boxes = ()
    # The Tesseract confidence of each word, for the book model.
    confs = ()


def styled(text, words):
    out = Text(text)
    out.words = words
    return out


def same(old, new):
    # A repair that keeps the letters of each word keeps their styles, as the removal of a footnote mark after a word.
    def letters(word):
        return [c for c in word if c.isalpha()]
    tokens = new.split(' ')
    if isinstance(old, Text) and len(tokens) == len(old.words) and all(letters(t) == letters(w[0]) for t, w in zip(tokens, old.words)):
        out = styled(new, old.words)
        out.boxes, out.confs = old.boxes, old.confs
        return out
    return new


def subset(text, keep):
    # Returns the words of a line at the indexes in keep, with their measures, styles and boxes.
    tokens = text.split(' ')
    out = Text(' '.join(tokens[i] for i in keep))
    if len(text.words) == len(tokens):
        out.words = [text.words[i] for i in keep]
    if len(text.boxes) == len(tokens):
        out.boxes = [text.boxes[i] for i in keep]
    if len(text.confs) == len(tokens):
        out.confs = [text.confs[i] for i in keep]
    return out


def prepare(page):
    # The ink of the whole page in one step, because many small steps in Python hold the other page jobs.
    return page.convert('L').point([255 if v < INK_GRAY else 0 for v in range(256)])


def needs(word):
    # A word with less than two letters gets its style from its neighbours, so the measure of its box is not necessary.
    return _letters(word) >= SHORT_LETTERS


def _columns(image):
    # Returns the sum of each pixel column; one profile for the whole line costs far less than one crop for each word.
    from array import array
    from PIL import Image
    w, h = image.size
    return array('f', image.convert('F').resize((w, 1), Image.BOX).tobytes()), h


def _sharpness(columns):
    return sum(map(operator.mul, columns, columns)) / max(1e-6, sum(columns))


def measure_line(prepared, boxes, wanted):
    # Returns the stroke width and the slant ratio of each word of one line, or None for a word without a measure.
    from PIL import Image, ImageChops
    x0, y0 = min(b[0] for b in boxes) - 2, min(b[1] for b in boxes) - 2
    x1, y1 = max(b[0] + b[2] for b in boxes) + 2, max(b[1] + b[3] for b in boxes) + 2
    crop = prepared.crop((x0, y0, x1, y1))
    ink, _ = _columns(crop)
    # The ink that has no ink before it, to the left or above, is the start of a run.
    across, _ = _columns(ImageChops.subtract(crop, prepared.crop((x0 - 1, y0, x1 - 1, y1))))
    down, _ = _columns(ImageChops.subtract(crop, prepared.crop((x0, y0 - 1, x1, y1 - 1))))
    h = y1 - y0
    pad = int(SLANT * h) + 1
    sheared = {}
    for shear in (SLANT, -SLANT):
        image = crop.transform((x1 - x0 + pad, h), Image.AFFINE, (1, shear, 0 if shear < 0 else -pad, 0, 1, 0), resample=Image.NEAREST)
        sheared[shear] = _columns(image)[0]
    out = []
    for (x, _, w, _), want in zip(boxes, wanted):
        a, b = x - x0, x - x0 + w
        dark = sum(ink[a:b]) * h / 255
        if not want or dark < MIN_INK:
            out.append(None)
            continue
        # A stroke of width w and length L has L runs across it and w runs along it, so ink per run is about w.
        stroke = dark / max(1, (sum(across[a:b]) + sum(down[a:b])) * h / 255)
        # In the sheared line, the columns of a word move by at most the shear of the line height.
        lean = _sharpness(sheared[-SLANT][a:b + pad]) / max(1e-6, _sharpness(sheared[SLANT][a:b + pad]))
        out.append((stroke, lean))
    return out


def _median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else 0


def _letters(word):
    return sum(c.isalpha() for c in word)


def decide(pages, body_min, body_max):
    # Gives each measured word of the book its style; pages: list of (number, (width, height, lines)).
    found = {'b': 0, 'i': 0}
    all_strokes = []
    page_strokes = {}
    for number, (_, _, lines) in pages:
        heights = _median([line[3] for line in lines])
        strokes = [m[0] for line in lines if isinstance(line[4], Text) and body_min * heights <= line[3] <= body_max * heights
                   for word, m in line[4].words if m and _letters(word) >= MIN_LETTERS]
        page_strokes[number] = strokes
        all_strokes += strokes
    book = _median(all_strokes)
    for number, (_, _, lines) in pages:
        strokes = page_strokes[number]
        regular = _median(strokes) if len(strokes) >= MIN_PAGE_WORDS else book
        heights = _median([line[3] for line in lines])
        for line in lines:
            text = line[4]
            if not isinstance(text, Text):
                continue
            body = body_min * heights <= line[3] <= body_max * heights
            styles = []
            for word, m in text.words:
                bold = italic = None
                if m is not None and body and regular and _letters(word) >= MIN_LETTERS:
                    bold = True if m[0] >= BOLD_RATIO * regular else False if m[0] < REGULAR_RATIO * regular else None
                # The diagonal strokes of capitals such as A, V and W give a false slant.
                if m is not None and _letters(word) >= SHORT_LETTERS and not word.isupper():
                    italic = True if m[1] >= ITALIC_RATIO else False if m[1] < UPRIGHT_RATIO else None
                    if italic and _letters(word) < MIN_LETTERS:
                        italic = 'short'
                styles.append([bold, italic])
            for i, s in enumerate(styles):
                if s[1] == 'short':
                    near = [styles[j][1] for j in (i - 1, i + 1) if 0 <= j < len(styles)]
                    s[1] = True in near
            for k in (0, 1):
                # A short word or a sign between two words of one style has that style too.
                for i, s in enumerate(styles):
                    if s[k] is None:
                        before = next((t[k] for t in reversed(styles[:i]) if t[k] is not None), False)
                        after = next((t[k] for t in styles[i + 1:] if t[k] is not None), False)
                        s[k] = before and after
            text.words = [(word, m, ('b' if s[0] else '') + ('i' if s[1] else '')) for (word, m), s in zip(text.words, styles)]
            for s in styles:
                found['b'] += bool(s[0])
                found['i'] += bool(s[1])
    return found


def markup(text):
    # Returns the escaped text of a line with the b and i tags of calibre's pdftohtml XML.
    styles = [w[2] if len(w) > 2 else '' for w in text.words] if isinstance(text, Text) else ()
    tokens = text.split(' ')
    if len(styles) != len(tokens) or not any(styles):
        return escape(text)
    out, run, style = [], [], ''
    for token, s in zip(tokens + [None], styles + [None]):
        if token is None or s != style:
            if run:
                # The marks around a styled run stay outside its tags, as in the source text of most books.
                lead, core, tail = re.match(r'^(\W*)(.*?)(\W*)$', ' '.join(run), re.S).groups()
                if tail.endswith('-'):
                    # calibre joins a word split at the line end only if the hyphen is inside the tags, as in <i>kriau-</i>.
                    core, tail = core + tail, ''
                part = escape(core)
                for tag in style if core else '':
                    part = f'<{tag}>{part}</{tag}>'
                out.append(escape(lead) + part + escape(tail))
            run, style = [], s
        if token is not None:
            run.append(token)
    return ' '.join(out)
