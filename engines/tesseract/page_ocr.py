# OCR of one page: Tesseract TSV, a turned or unreadable page, lost lines, tables and pictures.

import collections
import os
import re
from calibre_plugins.pdf_ocr import ocr_cache
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.downloads import file_sha256
from calibre_plugins.pdf_ocr.page.common import BODY_MAX, BODY_MIN, DPI, MIN_LOST_LINE_LETTERS, PAGE_TIMEOUT, median, open_image, render, run_tool
from calibre_plugins.pdf_ocr.page.ink_pictures import ink_pictures, parse_pictures
from calibre_plugins.pdf_ocr.page.picture_cut import cut_pictures, page_crop
from calibre_plugins.pdf_ocr.page.turned import MARGIN_BAND
from calibre_plugins.pdf_ocr.engines.page_run import note_error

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


# What the read of one page needs; osd_dir() gives the folder of the osd model, and all pages share errors, which note_error() fills.
Job = collections.namedtuple('Job', 'pdftoppm tess tessdata lang page tmp dpi pictures osd_dir errors')


def _body_line(line, height):
    # Headings and page numbers have other heights, and their gaps are part of the layout.
    return BODY_MIN * height <= line[3] <= BODY_MAX * height


def _drop_cap_places(lines):
    # Gives (line index, box) for the places of large first letters that Tesseract did not read, left of the first lines of a paragraph.
    if len(lines) < 4:
        return []
    full = max(line[2] for line in lines)
    body = [line for line in lines if line[2] >= FULL_LINE * full]
    if len(body) < 3:
        return []
    height = median(line[3] for line in body)
    left = min(line[0] for line in body)

    def start(line):
        # A part of the large letter can come as a mark before the first word, so the first word with letters gives the start.
        k = _first_word(line[4])
        return line[4].boxes[k][0] if k else line[0]
    out = []
    for i, a in enumerate(lines):
        before = lines[i - 1] if i else None
        # The first word goes on in small letters or in capitals after the large letter, such as "uran" or "URAN" for "Duran".
        first = a[4].split(' ')[_first_word(a[4])] if a[4] else ''
        if (not _body_line(a, height) or start(a) - left < DROP_INDENT * height or not first[:1].isalpha() or not (first[:1].islower() or first.isupper())
                or before is not None and a[1] - before[1] - before[3] < height):
            continue
        run = [a]
        for b in lines[i + 1:i + DROP_LINES]:
            if not (_body_line(b, height) and abs(start(b) - start(a)) <= height / 2 and b[1] - run[-1][1] - run[-1][3] < height):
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


def _touches(box, areas):
    x, y, w, h = box
    return any(a[0] < x + w and x < a[0] + a[2] and a[1] < y + h and y < a[1] + a[3] for a in areas)


def _move_boxes(text, box):
    # A read of a part of the page gives the word boxes in the image of that part, but the page needs its own places.
    if getattr(text, 'boxes', None):
        text.boxes = [(x + box[0], y + box[1], w, h) for x, y, w, h in text.boxes]


def _drop_caps(job, lines, areas=()):
    # Puts the large first letter of a paragraph before its first word, because Tesseract often skips a letter of other size.
    lines = list(lines)
    for n, (i, box) in enumerate(_drop_cap_places(lines)):
        # A picture beside the text is no letter, and a read of it can give a letter with a high confidence.
        if _touches(box, areas):
            continue
        # Mode 10 reads the image as one character.
        words, _ = _read_box(job, f'd{n}', box, 10)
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


def _chapter_mark(job, lines, height, areas=()):
    # Reads the band above a lowered text start again as one line, because the page read often skips a large number alone.
    full = max((line[2] for line in lines), default=0)
    body = [line for line in lines if line[2] >= FULL_LINE * full]
    if len(body) < NUMBER_LINES:
        return lines
    size = median(line[3] for line in body)
    first = min(line[1] for line in body)
    above = [line for line in lines if line[1] + line[3] <= first]
    # A title or a running head above the text was read already, but a misread number is a short mark.
    if first < NUMBER_START * height or any(len(str(line[4]).replace(' ', '')) > NUMBER_CHARS for line in above):
        return lines
    left, right = min(line[0] for line in body), max(line[0] + line[2] for line in body)
    box = (left, 0, right - left, round(first - size / 2))
    if any(a[1] < box[3] and a[0] < right and left < a[0] + a[2] for a in areas):
        return lines
    # Mode 7 reads the band as one line, which reads a large digit that mode 3 skips.
    _, band = _read_box(job, 'n', box, 7)
    # An empty band gives one mark over the whole band, but a number is narrow and has white space around it.
    marks = [line for line in band if str(line[4]).strip() and 0 < line[1] and line[1] + line[3] < box[3] and line[2] < box[2] / 2]
    if len(marks) != 1 or marks[0][3] < NUMBER_SIZE * size or len(str(marks[0][4]).replace(' ', '')) > NUMBER_CHARS:
        return lines
    x, y, w, h, text = marks[0]
    _move_boxes(text, box)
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
    pitch, size = median(steps), median(line[3] for line in body)
    middle = (min(line[0] for line in body) + max(line[0] + line[2] for line in body)) / 2
    rows = sorted(lines, key=lambda line: line[1])
    ends = [(a[1] + a[3], b[1]) for a, b in zip(rows, rows[1:])]
    if rows[0][1] >= NUMBER_TOP * height:
        ends.insert(0, (max(0, rows[0][1] - NUMBER_GAP_MAX * pitch), rows[0][1]))
    # The strokes of the lines above and below stay out of the box, because they read as marks.
    return [(round(middle - NUMBER_WIDTH * size), round(top + size / 4), round(2 * NUMBER_WIDTH * size), round(bottom - top - size / 2))
            for top, bottom in ends if NUMBER_GAP * pitch <= bottom - top + 1 and bottom - top <= NUMBER_GAP_MAX * pitch]


def _section_numbers(job, lines, height, areas=()):
    # The page read often skips one digit alone in the middle, so each wide gap gets a read of its middle.
    found = []
    for n, box in enumerate(_number_places(lines, height)):
        if _touches(box, areas):
            continue
        words, band = _read_box(job, f's{n}', box, 7)
        if len(words) != 1 or len(band) != 1 or not re.fullmatch(r'\d{1,3}', str(band[0][4]).strip()) or words[0][4] < LOST_LINE_MIN_CONF:
            continue
        x, y, w, h, text = band[0]
        _move_boxes(text, box)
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


def _version(tess):
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import tesseract_output
    out = tesseract_output(tess, '--version')
    return out.splitlines()[0].strip() if out.strip() else ''


def _system_folder(tess):
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import tesseract_output
    out = tesseract_output(tess, '--list-langs')
    m = re.search(r'"(.+?)"', out.splitlines()[0] if out else '')
    # Tesseract 4 does not give the folder in this line, but TESSDATA_PREFIX often names it.
    return m.group(1) if m else os.environ.get('TESSDATA_PREFIX')


# The tsv config file is not in a downloaded tessdata folder, so the TSV output is set with variables.
TSV_OUTPUT = ['-c', 'tessedit_create_tsv=1', '-c', 'tessedit_create_txt=0']


def _cache_key(tess, tessdata, lang, image, args, tmp):
    if not ocr_cache.enabled():
        return None
    try:
        models = tessdata and os.path.join(tmp, tessdata) or _system_folder(tess)
        if not models:
            ocr_cache.off['reason'] = 'Tesseract does not give the folder of its models'
            return None
        hashes = [ocr_cache.model_sha(os.path.join(models, name + '.traineddata')) for name in lang.split('+')]
        # One joined text gives the keys of 1.27.0 and older, so an update of the plugin keeps the cache.
        return ocr_cache.digest(''.join([_version(tess), *hashes, '\0'.join(args), file_sha256(os.path.join(tmp, image))]))
    except (OSError, RuntimeError) as e:
        ocr_cache.off['reason'] = str(e)
        return None


def _run_tsv(tess, tessdata, lang, source, psm, tmp):
    cmd = [tess, source, 'stdout', '-l', lang, '--psm', str(psm)]
    if tessdata:
        cmd[3:3] = ['--tessdata-dir', tessdata]
    # Pages run in parallel, so each Tesseract run uses one thread.
    return run_tool(cmd + TSV_OUTPUT, timeout=PAGE_TIMEOUT, env=dict(os.environ, OMP_THREAD_LIMIT='1'), cwd=tmp)


def _tsv_key(tess, tessdata, lang, image, psm, tmp):
    return _cache_key(tess, tessdata, lang, image, ['tsv', str(psm)] + TSV_OUTPUT, tmp)


def tsv(tess, tessdata, lang, image, psm, tmp):
    k = _tsv_key(tess, tessdata, lang, image, psm, tmp)
    out = ocr_cache.get(k)
    if out is None:
        out = _run_tsv(tess, tessdata, lang, image, psm, tmp)
        ocr_cache.put(k, out)
    return out


def split_tsv(raw, count):
    # Gives the TSV of each image as a run for it alone gives it, or None when the output does not have each image.
    head, *rows = raw.splitlines(keepends=True)
    parts = [[head] for _ in range(count)]
    for row in rows:
        level, page, rest = row.split(b'\t', 2)
        parts[int(page) - 1].append(b'\t'.join((level, b'1', rest)))
    return [b''.join(part) for part in parts] if all(len(part) > 1 for part in parts) else None


def tsv_list(tess, tessdata, lang, images, psm, tmp):
    # Gives the TSV of each image, or None for an image that failed.
    keys = [_tsv_key(tess, tessdata, lang, image, psm, tmp) for image in images]
    out = [ocr_cache.get(k) for k in keys]
    missing = [n for n, raw in enumerate(out) if raw is None]
    if len(missing) > 1:
        # Tesseract loads its model at each start, so one run reads all images.
        names = images[missing[0]] + '.txt'
        with open(os.path.join(tmp, names), 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(images[n] for n in missing) + '\n')
        try:
            found = split_tsv(_run_tsv(tess, tessdata, lang, names, psm, tmp), len(missing))
        except Exception:
            # One bad image can stop the run, so each image then gets a run of its own.
            found = None
        os.remove(os.path.join(tmp, names))
        for n, raw in zip(missing, found or ()):
            out[n] = raw
            ocr_cache.put(keys[n], raw)
    for n in missing:
        if out[n] is None:
            try:
                out[n] = _run_tsv(tess, tessdata, lang, images[n], psm, tmp)
                ocr_cache.put(keys[n], out[n])
            except Exception:
                # The text of the page read stays when a second read fails.
                continue
    return out


def _page_tsv(job, image, psm):
    return tsv(job.tess, job.tessdata, job.lang, image, psm, job.tmp)


def crop_tsv(job, name, box, psm):
    # The image of a part of the page is only for this read, so it goes at once, also after an error.
    image = None
    try:
        image = render(job.pdftoppm, job.page, job.tmp, f'p{job.page}{name}', box, job.dpi)
        return _page_tsv(job, image, psm)
    finally:
        if image and os.path.exists(os.path.join(job.tmp, image)):
            os.remove(os.path.join(job.tmp, image))


def _read_box(job, name, box, psm):
    # Gives the words and the lines of a part of the page, with their places in the image of that part.
    try:
        raw = crop_tsv(job, name, box, psm)
        return parse_words(raw), parse_tsv(raw)[2]
    except Exception:
        # The page keeps the text of the first read when the read of a part fails.
        return [], []


def _styled_tsv(raw, page, errors):
    # The styles only make the book better, so a failed measure keeps the plain text.
    try:
        if isinstance(page, Exception):
            raise page
        return parse_tsv(raw, font_style.prepare(page))
    except Exception as e:
        note_error(errors, 'bold and italic', e)
        return parse_tsv(raw)


def _open_page(path):
    # The error of a failed open goes to the style measure, which then keeps the plain text and logs the reason.
    try:
        return open_image(path)
    except Exception as e:
        return e


# The read of a whole page; ink tells that the picture boxes came from the page image, not from the blocks of Tesseract.
PageRead = collections.namedtuple('PageRead', 'width height lines pictures ink words')


def _empty_page_lines(job, image):
    # Mode 3 can find no text on a page with only a short title, but mode 11 reads it.
    try:
        raw = _page_tsv(job, image, 11)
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


def _tesseract_tsv(job, image):
    raw = _page_tsv(job, image, 3)
    path = os.path.join(job.tmp, image)
    # The style measure and the picture search share one decoded page, because a page image is large.
    page = _open_page(path)
    try:
        width, height, lines = _styled_tsv(raw, page, job.errors)
        words = parse_words(raw)
        if not words:
            lines, words = _empty_page_lines(job, image)
        # The picture search reads the whole page image, so it runs only when the book gets pictures.
        if not job.pictures:
            return PageRead(width, height, lines, [], False, words)
        # The page image shows the pictures better than the blocks of Tesseract, which cut a line picture into parts.
        try:
            boxes = ink_pictures(path, words, job.dpi, image=None if isinstance(page, Exception) else page)
        except Exception as e:
            # The blocks of Tesseract still give pictures, and the conversion log tells the reason once.
            note_error(job.errors, 'picture', e)
            boxes = None
        if boxes is None:
            return PageRead(width, height, lines, parse_pictures(raw, job.dpi), False, words)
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
    height = median(line[3] for line in body)
    left = min(line[0] for line in body)
    right = max(line[0] + line[2] for line in body)
    bands = []
    for a, b in zip(lines, lines[1:]):
        gap = b[1] - a[1] - a[3]
        # pdftoppm takes a height of 0 as the full page, and a tall box such as a drop cap leaves no real gap.
        if _body_line(a, height) and _body_line(b, height) and GAP_MIN * pitch < b[1] - a[1] < GAP_MAX * pitch and gap >= pitch / 2:
            bands.append((left, a[1] + a[3], right - left, gap))
    return bands, height


def _find_tables(job, image, words):
    # The table search needs the page image, which the page job removes after the first read.
    from calibre_plugins.pdf_ocr.page import tables as table_module
    def read(clean):
        name = image.rsplit('.', 1)[0] + 't.pgm'
        try:
            clean.save(os.path.join(job.tmp, name))
            return parse_words(_page_tsv(job, name, 6))
        finally:
            if os.path.exists(os.path.join(job.tmp, name)):
                os.remove(os.path.join(job.tmp, name))
    try:
        with open_image(os.path.join(job.tmp, image)) as page:
            return table_module.find(page, words, job.dpi, read)
    except Exception as e:
        # The table text stays as lines of the page, and the conversion log tells the reason once.
        note_error(job.errors, 'table', e)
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
    k = _cache_key(tess, tessdata, 'osd', image, ['osd'], tmp)
    out = ocr_cache.get(k)
    if out is None:
        try:
            out = run_tool(cmd, timeout=PAGE_TIMEOUT, env=dict(os.environ, OMP_THREAD_LIMIT='1'), cwd=tmp)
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
    pad = median([line[3] for line, _ in margins], 0)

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


def _turn_page(job, image, read):
    # Gives (angle, upright lines of the margins, read of the turned page) of an unreadable page, or None when no turn makes it readable.
    width, height, lines, _, _, words = read
    folder = job.osd_dir()
    rotate, conf, _, _ = osd(job.tess, folder, image, job.tmp) if folder is not False else (0, 0.0, None, 0.0)
    if not rotate or conf < OSD_MIN_CONF:
        return None
    # A running head on an upside-down page is upside down too, and an upside-down 6 can read as a clear 9.
    margins = _upright_margins(lines, words, height) if rotate != 180 else []
    _turn(job.tmp, image, rotate)
    turned_width, turned_height, turned, boxes, ink, words = _tesseract_tsv(job, image)
    if not _readable(words, boxes or ()):
        return None
    return rotate, margins, (turned_width, turned_height, _without_margins(turned, margins, rotate, (width, height)), boxes, ink, words)


def _page_picture(job, width, height):
    # The page is not text, so the book shows it as a picture instead of the marks that Tesseract read.
    name = render(job.pdftoppm, job.page, job.tmp, f'p{job.page}full', dpi=job.dpi, jpeg=True)
    try:
        with open(os.path.join(job.tmp, name), 'rb') as f:
            return [(0, 0, width, height, f.read(), None, (0, 0, width, height))]
    finally:
        os.remove(os.path.join(job.tmp, name))


def _lost_lines(job, lines, areas):
    # Gives the lines that the page read dropped, from a second read of the gaps between the lines.
    found = []
    bands, line_height = _missing_line_bands(lines)
    # The gap of a cut picture is like a dropped line, but a second read of it gives only marks.
    bands = [b for b in bands if not any(a[1] < b[1] + b[3] and b[1] < a[1] + a[3] for a in areas)]
    for n, box in enumerate(bands):
        # Mode 6 reads the band as one block, so it also reads a line that mode 3 did not read.
        words, band = _read_box(job, f'b{n}', box, 6)
        # A speck in an empty gap has few letters, and a box of another height is not a text line.
        for x, y, w, h, t in band:
            if (len(re.findall(r'\w', t)) >= MIN_LOST_LINE_LETTERS and _body_line((x, y, w, h), line_height)
                    and _line_confidence((x, y, w, h), words) >= LOST_LINE_MIN_CONF):
                _move_boxes(t, box)
                found.append((x + box[0], y + box[1], w, h, t))
    return found


def _to_full_dpi(factor, lines, pictures, tables):
    # The XML takes pixels at DPI, so the boxes of a page read at a lower DPI grow to that scale.
    def grow(box):
        return tuple(round(v * factor) for v in box)
    return ([(*grow(line[:4]), line[4]) for line in lines],
            [(*grow(p[:4]), *p[4:6], grow(p[6])) for p in pictures],
            [(*grow(t[:4]), *t[4:]) for t in tables])


def ocr_page(job):
    from calibre_plugins.pdf_ocr.page import tables as table_module
    image = render(job.pdftoppm, job.page, job.tmp, f'p{job.page}', dpi=job.dpi)
    state, turn, upright = '', 0, None
    try:
        read = _tesseract_tsv(job, image)
        if _unreadable(read[5], read[3] or ()):
            turned = _turn_page(job, image, read)
            if turned:
                upright = turned[1], read[:2]
                turn, _, read = turned
                state = f'turned {turn}'
            else:
                state = 'picture' if job.pictures else 'unreadable'
        width, height, lines, boxes, ink, words = read
        # A table is HTML in the book, so a book without pictures gets its tables too.
        tables = _find_tables(job, image, words) if not state or turn else []
    finally:
        os.remove(os.path.join(job.tmp, image))
    pictures, removed, found = [], 0, []
    if state == 'picture':
        lines, boxes, pictures = [], [], _page_picture(job, width, height)
    for x, y, w, h, _, _ in tables:
        # The table gives its text as cells, so the text lines inside its area go.
        lines = [line for line in lines if not (x <= line[0] + line[2] / 2 <= x + w and y <= line[1] + line[3] / 2 <= y + h)]
    boxes = table_module.without_pictures(boxes, tables)
    if job.pictures and boxes:
        failed = []
        lines, pictures, removed = cut_pictures(page_crop(job.pdftoppm, job.page, job.tmp, job.dpi, turn), job.dpi, boxes, lines, failed, ink)
        if failed:
            note_error(job.errors, 'picture', failed[0])
    # The gaps of a turned page are in the turned image, but a second read crops the page as it is in the PDF.
    if not state:
        areas = [pic[6] for pic in pictures] + [t[:4] for t in tables]
        found = _lost_lines(job, lines, areas)
        if found:
            lines = sorted(lines + found, key=lambda line: (line[1], line[0]))
        lines = _chapter_mark(job, lines, height, areas)
        lines = _section_numbers(job, lines, height, areas)
        lines = _drop_caps(job, lines, areas)
    if upright and upright[0]:
        lines, pictures, tables, height = _add_margins(lines, pictures, tables, *upright, (width, height))
    if job.dpi != DPI:
        factor = DPI / job.dpi
        width, height = round(width * factor), round(height * factor)
        lines, pictures, tables = _to_full_dpi(factor, lines, pictures, tables)
    return job.page, (width, height, lines), len(found), pictures, removed, tables, state
