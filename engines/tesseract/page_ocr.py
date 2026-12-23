# OCR of one page: Tesseract TSV, a turned or unreadable page, lost lines, tables and pictures.

import collections
import os
import re
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.engines.tesseract import ocr_cache
from calibre_plugins.pdf_ocr.page.common import BODY_MAX, BODY_MIN, DPI, MIN_LOST_LINE_LETTERS, PAGE_TIMEOUT, _median, open_image, render, _run
from calibre_plugins.pdf_ocr.page.ink_pictures import ink_pictures, parse_pictures
from calibre_plugins.pdf_ocr.page.picture_cut import _cut_pictures
from calibre_plugins.pdf_ocr.engines.tesseract.results import PICTURE_ERRORS, STYLE_ERRORS, TABLE_ERRORS

# The top and the bottom share of a page where a running head or a page number can stay upright on a turned page.
MARGIN_BAND = 0.12
# Text on its side gives marks with a low confidence, so only a clear line counts as an upright margin line.
MARGIN_MIN_CONF = 80
# A line at least this part of the widest line on the page is a full line, which gives the line pitch.
FULL_LINE = 0.6
# A gap of about two line pitches between text lines is a dropped line; a larger gap is a section break.
GAP_MIN, GAP_MAX = 1.7, 2.6
# The cut edge of a line gives marks with a low confidence, but Tesseract reads a dropped line clearly.
LOST_LINE_MIN_CONF = 60
# Most marks from the texture of an empty page are below this confidence, and large type alone on a page is far above it.
EMPTY_MIN_CONF = 80
EMPTY_MIN_LETTERS = 3
EMPTY_CLEAR_SHARE = 0.5
# A page with text words but this low mean confidence is not text: a rotated page, a map or handwriting.
UNREADABLE_CONF = 50
UNREADABLE_MIN_WORDS = 10
# Tesseract OSD gives a random rotation for a page with little text, so only a clear answer turns the page.
OSD_MIN_CONF = 5
# A drop cap stands beside the first 2 or 3 lines of a paragraph, which start this many line heights right of the column.
DROP_INDENT = 1.0
DROP_LINES = 3
# Tesseract reads a drop cap alone as one letter, also an italic one, but an empty place gives marks with a low confidence.
DROP_MIN_CONF = 50
# A chapter without a title line starts its text this far down the page, as a part of the page height.
NUMBER_START = 0.2
# A chapter page has this many full lines below its number, unlike a title page or a short end page.
NUMBER_LINES = 8
# Tesseract often skips or misreads a chapter number in large type, so a second read of the band above the text takes a short mark.
NUMBER_CHARS = 4
NUMBER_SIZE = 1.25
# A number in the body type stands in a gap of this many line pitches, or above a text that starts low on the page.
NUMBER_GAP, NUMBER_GAP_MAX = 3.0, 9.0
NUMBER_TOP = 0.15
# The read of a gap takes this many line heights on each side of the middle.
NUMBER_WIDTH = 2.5


def _drop_cap_places(lines):
    # Gives (line index, box) for the places of large first letters that Tesseract did not read, left of the first lines of a paragraph.
    if len(lines) < 4:
        return []
    full = max(line[2] for line in lines)
    body = [line for line in lines if line[2] >= FULL_LINE * full]
    if len(body) < 3:
        return []
    height = _median(line[3] for line in body)
    left = min(line[0] for line in body)

    def text_line(line):
        return BODY_MIN * height <= line[3] <= BODY_MAX * height

    def start(line):
        # A part of the large letter can come as a mark before the first word, so the first word with letters gives the start.
        k = _first_word(line[4])
        return line[4].boxes[k][0] if k else line[0]
    out = []
    for i, a in enumerate(lines):
        before = lines[i - 1] if i else None
        # The first word goes on in small letters or in capitals after the large letter, such as "uran" or "URAN" for "Duran".
        first = a[4].split(' ')[_first_word(a[4])] if a[4] else ''
        if (not text_line(a) or start(a) - left < DROP_INDENT * height or not first[:1].isalpha() or not (first[:1].islower() or first.isupper())
                or before is not None and a[1] - before[1] - before[3] < height):
            continue
        run = [a]
        for b in lines[i + 1:i + DROP_LINES]:
            if not (text_line(b) and abs(start(b) - start(a)) <= height / 2 and b[1] - run[-1][1] - run[-1][3] < height):
                break
            run.append(b)
        # A large letter is as tall as two or three lines, and only the read of its place shows whether it is there.
        if len(run) < 2:
            continue
        top = max(0, a[1] - height // 2)
        x = max(0, left - height // 2)
        # The large letter can reach close to the first word, so the box ends just before that word.
        out.append((i, (x, top, start(a) - height // 8 - x, run[-1][1] + run[-1][3] - top)))
    return out


def _first_word(text):
    # Gives the index of the first token with a letter or a digit, when each token has its box, else 0.
    boxes = getattr(text, 'boxes', ())
    tokens = str(text).split(' ')
    if len(boxes) != len(tokens):
        return 0
    return next((k for k, t in enumerate(tokens) if re.search(r'\w', t)), 0)


def _drop_caps(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, lines, areas=()):
    # Puts the large first letter of a paragraph before its first word, because Tesseract often skips a letter of other size.
    lines = list(lines)
    for n, (i, box) in enumerate(_drop_cap_places(lines)):
        # A picture beside the text is no letter, and a read of it can give a letter with a high confidence.
        if any(a[0] < box[0] + box[2] and box[0] < a[0] + a[2] and a[1] < box[1] + box[3] and box[1] < a[1] + a[3] for a in areas):
            continue
        try:
            # Mode 10 reads the image as one character.
            words = parse_words(_crop_tsv(pdftoppm, tess, tessdata, lang, page, tmp, dpi, f'{base}d{n}', box, 10))
        except Exception:
            # The line keeps the text of the first read when the read of the letter fails.
            continue
        # The edge of the next letter can come with the large letter as a mark, such as "D)".
        letter = re.sub(r'[\W\d_]', '', ''.join(w[5] for w in words))
        if len(words) != 1 or len(letter) != 1 or words[0][4] < DROP_MIN_CONF:
            continue
        # A large letter alone has no line to show its size, so "P" can read as "p", but a drop cap is always a capital.
        letter = letter.upper()
        x, y, w, h, text = lines[i]
        k = _first_word(text)
        if k:
            # The marks before the first word are parts of the large letter, so the letter takes their place.
            rest = font_style.Text(' '.join(str(text).split(' ')[k:]))
            rest.words, rest.boxes, rest.confs = list(text.words)[k:], list(text.boxes)[k:], list(text.confs)[k:]
            text = rest
        new = with_first_letter(text, letter, box[0])
        # The book vocabulary checks the letter later, because an ornate letter can read as another letter.
        new.drop_cap = True
        lines[i] = (x, y, w, h, new)
    return lines


def _chapter_mark(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, lines, height, areas=()):
    # Reads the band above a lowered text start again as one line, because the page read often skips a large number alone.
    full = max((line[2] for line in lines), default=0)
    body = [line for line in lines if line[2] >= FULL_LINE * full]
    if len(body) < NUMBER_LINES:
        return lines
    size = _median(line[3] for line in body)
    first = min(line[1] for line in body)
    above = [line for line in lines if line[1] + line[3] <= first]
    # A title or a running head above the text was read already, but a misread number is a short mark.
    if first < NUMBER_START * height or any(len(str(line[4]).replace(' ', '')) > NUMBER_CHARS for line in above):
        return lines
    left, right = min(line[0] for line in body), max(line[0] + line[2] for line in body)
    box = (left, 0, right - left, round(first - size / 2))
    if any(a[1] < box[3] and a[0] < right and left < a[0] + a[2] for a in areas):
        return lines
    try:
        # Mode 7 reads the band as one line, which reads a large digit that mode 3 skips.
        _, _, band = parse_tsv(_crop_tsv(pdftoppm, tess, tessdata, lang, page, tmp, dpi, f'{base}n', box, 7))
    except Exception:
        return lines
    # An empty band gives one mark over the whole band, but a number is narrow and has white space around it.
    marks = [line for line in band if str(line[4]).strip() and 0 < line[1] and line[1] + line[3] < box[3] and line[2] < box[2] / 2]
    if len(marks) != 1 or marks[0][3] < NUMBER_SIZE * size or len(str(marks[0][4]).replace(' ', '')) > NUMBER_CHARS:
        return lines
    x, y, w, h, text = marks[0]
    if getattr(text, 'boxes', None):
        text.boxes = [(bx + box[0], by + box[1], bw, bh) for bx, by, bw, bh in text.boxes]
    # The model reads the number of each mark from the order of the chapters, because the read of one large digit is often wrong.
    text.chapter_mark = True
    kept = [line for line in lines if line not in above]
    return sorted(kept + [(x + box[0], y + box[1], w, h, text)], key=lambda line: (line[1], line[0]))


def _number_places(lines, height):
    # Gives the boxes in the middle of the wide gaps where a chapter number alone can stand, also above the first line of the page.
    full = max((line[2] for line in lines), default=0)
    body = [line for line in lines if line[2] >= FULL_LINE * full]
    steps = [b[1] - a[1] for a, b in zip(body, body[1:]) if 0 < b[1] - a[1] <= 1.6 * a[3]]
    if len(body) < NUMBER_LINES or len(steps) < 3:
        return []
    pitch, size = _median(steps), _median(line[3] for line in body)
    middle = (min(line[0] for line in body) + max(line[0] + line[2] for line in body)) / 2
    rows = sorted(lines, key=lambda line: line[1])
    ends = [(a[1] + a[3], b[1]) for a, b in zip(rows, rows[1:])]
    if rows[0][1] >= NUMBER_TOP * height:
        ends.insert(0, (max(0, rows[0][1] - NUMBER_GAP_MAX * pitch), rows[0][1]))
    # The strokes of the lines above and below stay out of the box, because they read as marks.
    return [(round(middle - NUMBER_WIDTH * size), round(top + size / 4), round(2 * NUMBER_WIDTH * size), round(bottom - top - size / 2))
            for top, bottom in ends if NUMBER_GAP * pitch <= bottom - top + 1 and bottom - top <= NUMBER_GAP_MAX * pitch]


def _section_numbers(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, lines, height, areas=()):
    # The page read often skips one digit alone in the middle, so each wide gap gets a read of its middle.
    found = []
    for n, box in enumerate(_number_places(lines, height)):
        if any(a[0] < box[0] + box[2] and box[0] < a[0] + a[2] and a[1] < box[1] + box[3] and box[1] < a[1] + a[3] for a in areas):
            continue
        try:
            raw = _crop_tsv(pdftoppm, tess, tessdata, lang, page, tmp, dpi, f'{base}s{n}', box, 7)
            words = parse_words(raw)
            _, _, band = parse_tsv(raw)
        except Exception:
            # The page keeps the lines of the first read when the read of a gap fails.
            continue
        if len(words) != 1 or len(band) != 1 or not re.fullmatch(r'\d{1,3}', str(band[0][4]).strip()) or words[0][4] < LOST_LINE_MIN_CONF:
            continue
        x, y, w, h, text = band[0]
        if getattr(text, 'boxes', None):
            text.boxes = [(bx + box[0], by + box[1], bw, bh) for bx, by, bw, bh in text.boxes]
        # The model keeps the number only when it has its place in the order of the chapters.
        text.section_mark = True
        found.append((x + box[0], y + box[1], w, h, text))
    return sorted(lines + found, key=lambda line: (line[1], line[0])) if found else lines


def with_first_letter(text, letter, left=None):
    # Puts a letter before the first word of a line and keeps the styles, the boxes and the confidences of the words.
    new = font_style.Text(letter + text)
    if text.words:
        new.words = [(letter + text.words[0][0],) + tuple(text.words[0][1:])] + list(text.words[1:])
    boxes = list(text.boxes)
    if boxes and left is not None:
        boxes[0] = (left, boxes[0][1], boxes[0][0] + boxes[0][2] - left, boxes[0][3])
    new.boxes, new.confs = boxes, text.confs
    return new


def parse_tsv(raw, page=None):
    # Returns (image width, image height, lines); each line is (left, top, width, height, text) in pixels.
    width = height = 0
    lines = {}
    for row in raw.decode('utf-8', 'replace').splitlines()[1:]:
        cols = row.split('\t')
        if len(cols) < 12:
            continue
        level = cols[0]
        left, top, w, h = (int(c) for c in cols[6:10])
        if level == '1':
            width, height = max(width, left + w), max(height, top + h)
            continue
        text = cols[11].strip()
        if level != '5' or not text:
            continue
        key = tuple(int(c) for c in cols[1:5])
        line = lines.setdefault(key, [left, top, left + w, top + h, []])
        line[0], line[1] = min(line[0], left), min(line[1], top)
        line[2], line[3] = max(line[2], left + w), max(line[3], top + h)
        try:
            conf = float(cols[10])
        except ValueError:
            conf = -1.0
        line[4].append((text, (left, top, w, h), conf))
    out = []
    for x0, y0, x1, y1, words in lines.values():
        text = ' '.join(t for t, _, _ in words)
        if page is not None:
            found = font_style.measure_line(page, [box for _, box, _ in words], [font_style.needs(t) for t, _, _ in words])
            text = font_style.styled(text, [(t, m) for (t, _, _), m in zip(words, found)])
        else:
            text = font_style.Text(text)
        # The word boxes show the caption and the marks of a picture inside a line of text.
        text.boxes = [box for _, box, _ in words]
        text.confs = [conf for _, _, conf in words]
        out.append((x0, y0, x1 - x0, y1 - y0, text))
    out.sort(key=lambda line: (line[1], line[0]))
    return width, height, out


def parse_words(raw):
    # Returns the words as (left, top, width, height, confidence, text, line key) in pixels.
    out = []
    for row in raw.decode('utf-8', 'replace').splitlines()[1:]:
        cols = row.split('\t')
        if len(cols) < 12 or cols[0] != '5' or not cols[11].strip():
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        out.append((*(int(c) for c in cols[6:10]), conf, cols[11].strip(), tuple(cols[1:5])))
    return out


def tsv(tess, tessdata, lang, image, psm, tmp):
    cmd = [tess, image, 'stdout', '-l', lang, '--psm', str(psm)]
    if tessdata:
        cmd[3:3] = ['--tessdata-dir', tessdata]
    # Pages run in parallel, so each Tesseract run uses one thread.
    env = dict(os.environ, OMP_THREAD_LIMIT='1')
    # The tsv config file is not in a downloaded tessdata folder, so the TSV output is set with variables.
    cmd += ['-c', 'tessedit_create_tsv=1', '-c', 'tessedit_create_txt=0']
    k = ocr_cache.key(tess, tessdata, lang, image, ['tsv', str(psm)] + cmd[cmd.index('-c'):], tmp)
    out = ocr_cache.get(k)
    if out is None:
        out = _run(cmd, timeout=PAGE_TIMEOUT, env=env, cwd=tmp)
        ocr_cache.put(k, out)
    return out


def _crop_tsv(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, box, psm):
    # The image of a part of the page is only for this read, so it goes at once, also after an error.
    image = None
    try:
        image = render(pdftoppm, page, tmp, base, box, dpi)
        return tsv(tess, tessdata, lang, image, psm, tmp)
    finally:
        if image and os.path.exists(os.path.join(tmp, image)):
            os.remove(os.path.join(tmp, image))


def _styled_tsv(raw, page):
    # The styles only make the book better, so a failed measure keeps the plain text.
    try:
        if isinstance(page, Exception):
            raise page
        return parse_tsv(raw, font_style.prepare(page))
    except Exception as e:
        STYLE_ERRORS.append(f'{type(e).__name__}: {e}')
        return parse_tsv(raw)


def _open_page(path):
    # The error of a failed open goes to the style measure, which then keeps the plain text and logs the reason.
    try:
        return open_image(path)
    except Exception as e:
        return e


# The read of a whole page; ink tells that the picture boxes came from the page image, not from the blocks of Tesseract.
PageRead = collections.namedtuple('PageRead', 'width height lines pictures ink words')


def _empty_page_lines(tess, tessdata, lang, image, tmp):
    # Mode 3 can find no text on a page with only a short title, but mode 11 reads it.
    try:
        raw = tsv(tess, tessdata, lang, image, 11, tmp)
    except Exception:
        # The page stays empty, as in the first read, when its second read fails.
        return [], []
    words = parse_words(raw)
    lines = [line for line in parse_tsv(raw)[2]
             if len(re.findall(r'[^\W\d_]', line[4])) >= EMPTY_MIN_LETTERS and _line_confidence(line[:4], words) >= EMPTY_MIN_CONF]
    # The marks of the texture must not make the page unreadable, so only the words of the clear lines stay.
    inside = [w for w in words if any(x <= w[0] + w[2] / 2 <= x + lw and y <= w[1] + w[3] / 2 <= y + lh for x, y, lw, lh, _ in lines)]
    # Thousands of marks from a texture can have a clear one by chance, but on a title page almost all words are clear.
    return (lines, inside) if len(inside) >= EMPTY_CLEAR_SHARE * len(words) else ([], [])


def _tesseract_tsv(tess, tessdata, lang, image, tmp, picture_dpi=None):
    raw = tsv(tess, tessdata, lang, image, 3, tmp)
    path = os.path.join(tmp, image)
    # The style measure and the picture search share one decoded page, because a page image is large.
    page = _open_page(path)
    try:
        width, height, lines = _styled_tsv(raw, page)
        words = parse_words(raw)
        if not words:
            lines, words = _empty_page_lines(tess, tessdata, lang, image, tmp)
        if not picture_dpi:
            return PageRead(width, height, lines, [], False, words)
        # The page image shows the pictures better than the blocks of Tesseract, which cut a line picture into parts.
        try:
            boxes = ink_pictures(path, words, picture_dpi, image=None if isinstance(page, Exception) else page)
        except Exception as e:
            # The blocks of Tesseract still give pictures, and the conversion log tells the reason once.
            PICTURE_ERRORS.append(f'{type(e).__name__}: {e}')
            boxes = None
        if boxes is None:
            return PageRead(width, height, lines, parse_pictures(raw, picture_dpi), False, words)
        return PageRead(width, height, lines, boxes, True, words)
    finally:
        if not isinstance(page, Exception):
            page.close()


def _missing_line_bands(lines):
    # Tesseract sometimes drops a whole line in a block of text; a gap of about two line pitches then shows its place.
    if len(lines) < 4:
        return [], 0
    full = max(line[2] for line in lines)
    body = [line for line in lines if line[2] >= FULL_LINE * full]
    pitches = sorted(b[1] - a[1] for a, b in zip(body, body[1:]) if 0 < b[1] - a[1] <= 1.6 * a[3])
    if len(pitches) < 3:
        return [], 0
    pitch = pitches[len(pitches) // 2]
    height = _median(line[3] for line in body)
    left = min(line[0] for line in body)
    right = max(line[0] + line[2] for line in body)

    def text_line(line):
        # Headings and page numbers have other heights, and their gaps are part of the layout.
        return BODY_MIN * height <= line[3] <= BODY_MAX * height
    bands = []
    for a, b in zip(lines, lines[1:]):
        gap = b[1] - a[1] - a[3]
        # pdftoppm takes a height of 0 as the full page, and a tall box such as a drop cap leaves no real gap.
        if text_line(a) and text_line(b) and GAP_MIN * pitch < b[1] - a[1] < GAP_MAX * pitch and gap >= pitch / 2:
            bands.append((left, a[1] + a[3], right - left, gap))
    return bands, height


def _find_tables(tess, tessdata, lang, image, tmp, words, dpi):
    # The table search needs the page image, which the page job removes after the first read.
    from calibre_plugins.pdf_ocr.page import tables as table_module
    def read(clean):
        name = image.rsplit('.', 1)[0] + 't.pgm'
        try:
            clean.save(os.path.join(tmp, name))
            return parse_words(tsv(tess, tessdata, lang, name, 6, tmp))
        finally:
            if os.path.exists(os.path.join(tmp, name)):
                os.remove(os.path.join(tmp, name))
    try:
        with open_image(os.path.join(tmp, image)) as page:
            return table_module.find(page, words, dpi, read)
    except Exception as e:
        # The table text stays as lines of the page, and the conversion log tells the reason once.
        TABLE_ERRORS.append(f'{type(e).__name__}: {e}')
        return []


def _line_confidence(line, words):
    # Returns the mean confidence of the words whose centres are in the box of the line.
    x, y, w, h = line
    confs = [c for wx, wy, ww, wh, c, _, _ in words if x <= wx + ww / 2 <= x + w and y <= wy + wh / 2 <= y + h]
    return sum(confs) / len(confs) if confs else 0.0


def _word_confidence(words, boxes=()):
    # Returns the count and the mean confidence of the words outside the picture boxes, whose marks are not text.
    def outside(word):
        cx, cy = word[0] + word[2] / 2, word[1] + word[3] / 2
        return not any(b[0] <= cx <= b[0] + b[2] and b[1] <= cy <= b[1] + b[3] for b in boxes)
    text = [word for word in words if re.search(r'[^\W\d_]{2}', word[5]) and outside(word)]
    return len(text), sum(word[4] for word in text) / len(text) if text else 0.0


def _unreadable(words, boxes=()):
    # A blank page or a picture with a few marks has few words, and the picture search handles it.
    count, mean = _word_confidence(words, boxes)
    return count >= UNREADABLE_MIN_WORDS and mean < UNREADABLE_CONF


def _readable(words, boxes=()):
    # A turned page counts only with enough clear words, because a read that lost the text also has few bad words.
    count, mean = _word_confidence(words, boxes)
    return count >= UNREADABLE_MIN_WORDS and mean >= UNREADABLE_CONF


def osd(tess, tessdata, image, tmp):
    # A page with too little text gives no OSD answer, so the defaults mean no turn and no script.
    cmd = [tess, image, 'stdout', '--psm', '0', '-l', 'osd']
    if tessdata:
        cmd[3:3] = ['--tessdata-dir', tessdata]
    k = ocr_cache.key(tess, tessdata, 'osd', image, ['osd'], tmp)
    out = ocr_cache.get(k)
    if out is None:
        try:
            out = _run(cmd, timeout=PAGE_TIMEOUT, env=dict(os.environ, OMP_THREAD_LIMIT='1'), cwd=tmp)
        except (OSError, RuntimeError):
            return 0, 0.0, None, 0.0
        ocr_cache.put(k, out)
    out = out.decode('utf-8', 'replace')

    def value(key, kind, default):
        m = re.search(rf'^{key}:\s*(\S+)', out, re.M)
        try:
            return kind(m.group(1)) if m else default
        except ValueError:
            return default
    return (value('Rotate', int, 0), value('Orientation confidence', float, 0.0),
            value('Script', str, None), value('Script confidence', float, 0.0))


def _turn(tmp, image, rotate):
    # OSD gives the clockwise turn that makes the page upright, and Pillow turns counter-clockwise.
    path = os.path.join(tmp, image)
    with open_image(path) as page:
        turned = page.rotate(-rotate, expand=True, fillcolor=255)
    turned.save(path)


def _turn_box(box, rotate, width, height):
    # The same clockwise turn as _turn, for a box (left, top, width, height) of the page as it is in the PDF.
    x, y, w, h = box[:4]
    if rotate == 90:
        return height - y - h, x, h, w
    if rotate == 180:
        return width - x - w, height - y - h, w, h
    if rotate == 270:
        return y, width - x - w, h, w
    return x, y, w, h


def _upright_margins(lines, words, height):
    # Returns the clear lines at the top and the bottom, because a running head and a page number can stay upright on a turned map.
    out = []
    for line in lines:
        top, bottom = line[1] + line[3] < MARGIN_BAND * height, line[1] > (1 - MARGIN_BAND) * height
        if not (top or bottom):
            continue
        inside = [w for w in words if line[0] <= w[0] + w[2] / 2 <= line[0] + line[2] and line[1] <= w[1] + w[3] / 2 <= line[1] + line[3]]
        # A mark of text on its side can read as one clear letter, so only words and a page number count.
        inside = [w for w in inside if re.search(r'[^\W\d_]{2}', w[5]) or re.fullmatch(r'\d{1,4}', w[5])]
        if inside and sum(w[4] for w in inside) / len(inside) >= MARGIN_MIN_CONF:
            out.append((line, top))
    rows = []
    # A page number and a footer in one row are one line in a normal read, so the page number search finds them there too.
    for line, top in sorted(out, key=lambda item: (not item[1], item[0][1], item[0][0])):
        row = rows[-1] if rows and rows[-1][1] == top and abs(rows[-1][0][1] - line[1]) < line[3] else None
        if row is None:
            rows.append((line, top))
            continue
        a, b = sorted((row[0], line), key=lambda part: part[0])
        x, y = a[0], min(a[1], b[1])
        rows[-1] = ((x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y, f'{a[4]} {b[4]}'), top)
    return rows


def _without_margins(lines, margins, rotate, size):
    # The upright lines are marks in the turned read, so they go out, and the first read gives them.
    places = [_turn_box(line[:4], rotate, *size) for line, _ in margins]
    pad = _median([line[3] for line, _ in margins], 0)

    def near(line):
        cx, cy = line[0] + line[2] / 2, line[1] + line[3] / 2
        return any(x - pad <= cx <= x + w + pad and y - pad <= cy <= y + h + pad for x, y, w, h in places)
    return [line for line in lines if not near(line)]


def _add_margins(lines, pictures, tables, margins, size, turned_size):
    # The running head search takes the first and the last line, so the upright lines go above and below the turned page.
    width, height = size
    turned_width, turned_height = turned_size
    top = [line for line, up in margins if up]
    bottom = [line for line, up in margins if not up]
    shift = max((line[1] + line[3] for line in top), default=0)
    start = min((line[1] for line in bottom), default=height)
    # The vertical fit uses the text limits of the whole book, so a page lower than the others would lose its last lines.
    new_height = max(height, shift + turned_height + max((line[1] + line[3] - start for line in bottom), default=0))
    # The x keeps the distance from the page centre here, and the XML puts the line in the book margins later.
    move = (turned_width - width) // 2
    upright = [(line[0] + move, line[1], *line[2:]) for line in top]
    # A footer that repeats is found at the same place on each page, so it keeps its distance from the page bottom.
    upright += [(line[0] + move, max(shift + turned_height + line[1] - start, new_height - height + line[1]), *line[2:]) for line in bottom]
    out = [(x, y + shift, *rest) for x, y, *rest in lines] + upright
    pictures = [(x, y + shift, w, h, data, caption, (area[0], area[1] + shift, *area[2:])) for x, y, w, h, data, caption, area in pictures]
    tables = [(x, y + shift, *rest) for x, y, *rest in tables]
    return sorted(out, key=lambda line: (line[1], line[0])), pictures, tables, new_height


def ocr_page(job):
    from calibre_plugins.pdf_ocr.page import tables as table_module
    pdftoppm, tess, tessdata, lang, page, tmp, dpi, with_pictures, osd_dir = job
    base = f'p{page}'
    image = render(pdftoppm, page, tmp, base, dpi=dpi)
    state, upright = '', None
    try:
        # The picture search reads the whole page image, so it runs only when the book gets pictures.
        width, height, lines, boxes, ink, words = _tesseract_tsv(tess, tessdata, lang, image, tmp, picture_dpi=dpi if with_pictures else None)
        if _unreadable(words, boxes or ()):
            folder = osd_dir()
            rotate, conf, _, _ = osd(tess, folder, image, tmp) if folder is not False else (0, 0.0, None, 0.0)
            if rotate and conf >= OSD_MIN_CONF:
                # A running head on an upside-down page is upside down too, and an upside-down 6 can read as a clear 9.
                margins = _upright_margins(lines, words, height) if rotate != 180 else []
                _turn(tmp, image, rotate)
                turned_width, turned_height, turned, turned_boxes, turned_ink, turned_words = _tesseract_tsv(
                    tess, tessdata, lang, image, tmp, picture_dpi=dpi if with_pictures else None)
                if _readable(turned_words, turned_boxes or ()):
                    lines, upright = _without_margins(turned, margins, rotate, (width, height)), (margins, (width, height))
                    width, height, boxes, ink, words, state = turned_width, turned_height, turned_boxes, turned_ink, turned_words, f'turned {rotate}'
            if not state:
                state = 'picture' if with_pictures else 'unreadable'
        # A table is HTML in the book, so a book without pictures gets its tables too.
        tables = _find_tables(tess, tessdata, lang, image, tmp, words, dpi) if not state or state.startswith('turned') else []
    finally:
        os.remove(os.path.join(tmp, image))
    pictures, removed = [], 0
    turn = int(state.split()[1]) if state.startswith('turned') else 0
    # The pictures and the tables of a turned page share one turned colour image.
    colour = {}
    if state == 'picture':
        # The page is not text, so the book shows it as a picture instead of the marks that Tesseract read.
        name = render(pdftoppm, page, tmp, f'{base}full', dpi=dpi, jpeg=True)
        try:
            with open(os.path.join(tmp, name), 'rb') as f:
                pictures = [(0, 0, width, height, f.read(), None, (0, 0, width, height))]
        finally:
            os.remove(os.path.join(tmp, name))
        lines, boxes = [], []
    for x, y, w, h, _, _ in tables:
        # The table gives its text as cells, so the text lines inside its area go.
        lines = [line for line in lines if not (x <= line[0] + line[2] / 2 <= x + w and y <= line[1] + line[3] / 2 <= y + h)]
    boxes = table_module.without_pictures(boxes, tables)
    if with_pictures and boxes:
        lines, pictures, removed = _cut_pictures(pdftoppm, page, tmp, dpi, boxes, lines, ink, turn, colour)
    found = []
    # The gaps of a turned page are in the turned image, but a band read crops the page as it is in the PDF.
    bands, line_height = _missing_line_bands(lines) if not state else ([], 0)
    # The gap of a cut picture is like a dropped line, but a second read of it gives only marks.
    bands = [b for b in bands if not any(p[1] < b[1] + b[3] and b[1] < p[1] + p[3] for p in [pic[6] for pic in pictures] + tables)]
    for n, box in enumerate(bands):
        try:
            # Mode 6 reads the band as one block, so it also reads a line that mode 3 did not read.
            raw = _crop_tsv(pdftoppm, tess, tessdata, lang, page, tmp, dpi, f'{base}b{n}', box, 6)
            _, _, band = parse_tsv(raw)
            words = parse_words(raw)
        except Exception:
            # The text of the first read stays when the second read of a gap fails.
            continue
        # A speck in an empty gap has few letters, and a box of another height is not a text line.
        for x, y, w, h, t in band:
            if (len(re.findall(r'\w', t)) >= MIN_LOST_LINE_LETTERS and BODY_MIN * line_height <= h <= BODY_MAX * line_height
                    and _line_confidence((x, y, w, h), words) >= LOST_LINE_MIN_CONF):
                # The word boxes of a band read are in the band image, but the drop cap search needs them on the page.
                if getattr(t, 'boxes', None):
                    t.boxes = [(bx + box[0], by + box[1], bw, bh) for bx, by, bw, bh in t.boxes]
                found.append((x + box[0], y + box[1], w, h, t))
    if found:
        lines = sorted(lines + found, key=lambda line: (line[1], line[0]))
    if not state:
        lines = _chapter_mark(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, lines, height, [pic[6] for pic in pictures] + [t[:4] for t in tables])
        lines = _section_numbers(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, lines, height, [pic[6] for pic in pictures] + [t[:4] for t in tables])
        lines = _drop_caps(pdftoppm, tess, tessdata, lang, page, tmp, dpi, base, lines, [pic[6] for pic in pictures] + [t[:4] for t in tables])
    if upright and upright[0]:
        lines, pictures, tables, height = _add_margins(lines, pictures, tables, *upright, (width, height))
    if dpi != DPI:
        # The XML takes pixels at DPI, so the boxes of a page read at a lower DPI grow to that scale.
        f = DPI / dpi
        width, height = round(width * f), round(height * f)
        lines = [(round(x * f), round(y * f), round(w * f), round(h * f), t) for x, y, w, h, t in lines]
        pictures = [(round(x * f), round(y * f), round(w * f), round(h * f), data, caption, tuple(round(v * f) for v in area))
                    for x, y, w, h, data, caption, area in pictures]
        tables = [(round(x * f), round(y * f), round(w * f), round(h * f), *rest) for x, y, w, h, *rest in tables]
    return page, (width, height, lines), len(found), pictures, removed, tables, state
