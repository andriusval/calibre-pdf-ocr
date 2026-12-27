# The lines that an OCR text layer lost: the ink of a page shows their places, and OCR reads only these pages.

import dataclasses
import difflib
import re
from calibre_plugins.pdf_ocr.page.common import MIN_LOST_LINE_LETTERS, median
from calibre_plugins.pdf_ocr.searchable import first_letters, scan_pages
from calibre_plugins.pdf_ocr.searchable.layer_lines import LAYER_OVERLAP

# A page with fewer text lines is a title page or a picture page, where ink outside the lines is rarely a lost line.
MIN_LINES = 8
# A row of the small page image with fewer dark points is empty or has only dust.
ROW_INK = 3
# A rule between text parts is lower than this part of a line, and the letters of a lost line are higher.
BAND_HEIGHT = 0.5
# A lost line is wider than this many line heights, so a speck or an ornament needs no OCR.
BAND_WIDTH = 1.5
# Without a picture search, ink higher than this many lines is a photo or a map.
PHOTO_HEIGHT = 3
# Words below this median confidence are marks that the engine read in a drawing or a signature.
MIN_CONF = 60
# A line that the layer has at another place of the page is this similar to the OCR line, in spite of some wrong letters.
SAME_TEXT = 0.7
# With a place on more than this part of the pages, the boxes of the layer do not fit the ink.
MAX_SHARE = 0.3
MIN_PAGES = 20


def _letters(text):
    return re.sub(r'[\W_]', '', text.lower())


def bands(pgm, page, most=None):
    # Gives (top, bottom) as parts of the page for each place between the text lines with ink that no line and no picture covers.
    lines = [ln for ln in page.lines if len(_letters(ln.text)) >= MIN_LOST_LINE_LETTERS]
    if len(lines) < MIN_LINES:
        return []
    width, height, ink = scan_pages.ink_outside(pgm, scan_pages.page_parts(page, page.lines + page.pictures))
    parts = scan_pages.page_parts(page, lines)
    left, right = int(min(p[0] for p in parts) * width), int(max(p[0] + p[2] for p in parts) * width)
    top, bottom = int(min(p[1] for p in parts) * height), int(max(p[1] + p[3] for p in parts) * height)
    line_height = median(p[3] for p in parts) * height
    out, start = [], None
    for y in range(top, bottom + 1):
        dark = y < bottom and sum(ink[y * width + left:y * width + right]) >= ROW_INK
        if dark and start is None:
            start = y
        elif not dark and start is not None:
            columns = sum(1 for x in range(left, right) if any(ink[start * width + x:y * width + x:width]))
            low = most is None or y - start <= most * line_height
            if low and y - start >= BAND_HEIGHT * line_height and columns >= BAND_WIDTH * line_height:
                out.append((start / height, y / height))
            start = None
    return out


def _same(text, other):
    return difflib.SequenceMatcher(None, _letters(text), _letters(other), autojunk=False).ratio() >= SAME_TEXT


def _level(line, other):
    # Tells if two lines stand at one height.
    height = min(line.box[1] + line.box[3], other.box[1] + other.box[3]) - max(line.box[1], other.box[1])
    return height > LAYER_OVERLAP * min(line.box[3], other.box[3])


def _covers(line, other):
    return _level(line, other) and _meets(line.box, other.box)


def _meets(a, b):
    return min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0])


def _scaled(page, ocr):
    # The box of an OCR line is the ink and a layer box is the font height, but the size rules need one measure.
    sx, sy = page.width / ocr.width, page.height / ocr.height

    def ratio(boxes, ocr_boxes):
        return median([b[3] for b in boxes], 1) / max(1, median([b[3] for b in ocr_boxes], 1) * sy)

    def words(p):
        return [w.box for ln in p.lines for w in ln.words if w.box]
    line_ratio = ratio([ln.box for ln in page.lines], [ln.box for ln in ocr.lines])
    word_ratio = ratio(words(page), words(ocr)) if words(page) and words(ocr) else line_ratio

    def box(old, grow):
        x, y, w, h = old
        height = h * sy * grow
        return round(x * sx), round((y + h / 2) * sy - height / 2), round(w * sx), max(1, round(height))
    return [dataclasses.replace(ln, box=box(ln.box, line_ratio), words=[dataclasses.replace(w, box=w.box and box(w.box, word_ratio)) for w in ln.words])
            for ln in ocr.lines]


def _place(page, line):
    # A layer can give the page foot before the notes, so the nearest line above shows the place.
    above = [(ln.box[1], i, _meets(line.box, ln.box)) for i, ln in enumerate(page.lines) if ln.box[1] <= line.box[1]]
    # A caption beside the text and the lines of columns follow the line above them in their own part of the page.
    beside = any(_level(a, b) and not _meets(a.box, b.box) for a in page.lines + [line] for b in page.lines)
    column = [item for item in above if item[2]] if beside else []
    under = [(ln.box[1], i) for i, ln in enumerate(page.lines) if beside and ln.box[1] > line.box[1] and _meets(line.box, ln.box)]
    if under and not column:
        # Only a picture stands above a caption beside the text, so the caption goes before the text below it.
        return min(under)[1]
    if not above:
        return 0
    row = page.lines[max(column or above)[1]]
    # A row can have two parts at slightly different heights, and the line goes after both.
    return max(i for _, i, _ in column or above if page.lines[i].box[1] + page.lines[i].box[3] / 2 > row.box[1]) + 1


def add_lines(page, ocr, places):
    # Puts the OCR lines at these places into the page when the layer has no such line there, and gives their count.
    if page.state or ocr.state or not (page.lines and ocr.width and ocr.height):
        return 0
    lines = _scaled(page, ocr)
    # A layer line that has its own OCR line is no second copy of the lost line, so a verse line that repeats comes back.
    free = [ln for ln in page.lines if not any(_covers(ln, o) and _same(ln.text, o.text) for o in lines)]
    captions = [p.caption for p in page.pictures if p.caption]
    added = []
    for line in lines:
        confs = [w.conf for w in line.words if w.conf >= 0]
        # A footnote mark that stands alone belongs to its line, and OCR gives it only as a sign for the style rules.
        if line.role == 'marks' or len(_letters(line.text)) < MIN_LOST_LINE_LETTERS or confs and median(confs) < MIN_CONF:
            continue
        x, y, w, h = line.box
        cx, cy = x + w / 2, y + h / 2
        # Text that runs up the margin is a mark of the layout.
        if h > 2 * w:
            continue
        if not any(top * page.height <= cy <= bottom * page.height for top, bottom in places):
            continue
        if any(p.box[0] <= cx <= p.box[0] + p.box[2] and p.box[1] <= cy <= p.box[1] + p.box[3] for p in page.pictures):
            continue
        if any(_covers(line, ln) for ln in page.lines):
            continue
        # The boxes of a layer can stand far from their ink, so the height of the same text does not count.
        if any(_same(line.text, ln.text) for ln in free):
            continue
        # A caption of two lines is one text, so each of its lines is only a part of it.
        if any(_letters(line.text) in _letters(c) or _same(line.text, c) for c in captions):
            continue
        added.append(line)
    for line in added:
        page.lines.insert(_place(page, line), line)
    return len(added)


def read(model, plugin, pdf_path, options, log, lang, engine, pictures=True, letters=None):
    # engine() gives an installed OCR engine or None, because a good text layer must not start its download.
    from calibre_plugins.pdf_ocr import report
    if not lang:
        return []
    pages, errors = {p.number: p for p in model.pages if not p.state and len(p.lines) >= MIN_LINES}, []

    failures = []

    def look(n, pgm):
        # The search for lost first letters needs the same page images, and each image costs a render.
        if letters is not None:
            try:
                letters[n] = first_letters.places(pgm, pages[n])
            except Exception as e:
                # A fault in the search for letters must not stop the search for lost lines.
                failures.append(e)
        return n, bands(pgm, pages[n], None if pictures else PHOTO_HEIGHT)
    found = scan_pages.on_page_images(pdf_path, list(pages), look, errors)
    if errors:
        log.warn(f'PDF OCR: the search for lost lines failed on {len(errors)} pages, so their layer lines stay as they are: {errors[0][1]}')
    if failures:
        log.warn(f'PDF OCR: the search for large first letters failed on {len(failures)} pages: {failures[0]}')
    places = {item[0]: item[1] for item in found if item and item[1]}
    if not places:
        report.note('lost lines', 'no place without a line in the text layer')
        return []
    if len(pages) >= MIN_PAGES and len(places) > MAX_SHARE * len(pages):
        log.warn(f'PDF OCR: {len(places)} of {len(pages)} pages have ink that no layer line covers, so there is no search for lost lines')
        report.check('The lines of the text layer do not fit the page images. Compare some pages with the PDF, and use Force OCR if text is missing.')
        return []
    ocr = engine()
    if ocr is None or not ocr.ready():
        shown = ', '.join(str(report.pdf_page(n)) for n in places)
        report.check(f'The text layer can miss a line on PDF pages {shown}. No OCR engine is available, so compare these pages with the PDF.')
        return []
    log.info(f'PDF OCR: {len(places)} pages have ink that no layer line covers, so {ocr.title} reads them')
    with report.apart():
        read_pages = ocr.book_model(plugin, pdf_path, options, log, lang, None, False, list(places)).pages
    counts = {p.number: add_lines(pages[p.number], p, places[p.number]) for p in read_pages if p.number in places}
    done = [n for n, count in counts.items() if count]
    failed = [n for n in places if n not in counts]
    if failed:
        shown = ', '.join(str(report.pdf_page(n)) for n in failed)
        report.check(f'The text layer can miss a line on PDF pages {shown}, and {ocr.title} failed on them, so compare these pages with the PDF.')
    shown = ', '.join(str(report.pdf_page(n)) for n in done)
    report.note('lost lines', f'{len(places)} pages read with {ocr.title}, {sum(counts.values())} lines added on: {shown or "none"}')
    if done:
        log.info(f'PDF OCR: {sum(counts.values())} lines that the text layer lost have text from OCR, on pages {shown}')
    return done
