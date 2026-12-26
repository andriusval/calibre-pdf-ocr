# Scanned pages of a PDF with a text layer: OCR reads only the pages without text, so that their text is in the book.

import os
import re
import shutil
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr.page.common import median

# A page has text with this many characters, as in the text layer check of the whole PDF.
MIN_TEXT = 50
# The labels of a map or a cover have one or two words, but most lines of prose, verse and lists have more.
LINE_WORDS = 3
LINE_SHARE = 0.75
# A script without spaces has no words to count, so a line needs this many letters.
LINE_LETTERS = 10
# The lines of a text page fill at least this part of the area that they span; the labels of a map are far apart.
MIN_COVER = 0.2
# Below this median confidence, the words are marks that the engine read in a drawing.
MIN_CONF = 50
LETTER_RE = re.compile(r'[^\W\d_]')
# At this low resolution, one short text line has more dark points than the limit, and an empty page has none.
INK_DPI = 50
INK_CONTRAST = 40
MIN_INK = 40
# The image of a back cover fills the screen of a reader at this resolution, and its text is also in the book.
COVER_DPI = 150
# The logo of a publisher on a text page is smaller than this part of the page, and the pictures of a cover are larger.
COVER_PICTURES = 0.05


def _letters(text):
    return len(LETTER_RE.findall(text))


def _table_letters(page, digits=False):
    return sum(len(''.join(cell.split())) if digits else _letters(cell) for p in page.pictures if p.kind == 'table' for row in p.rows for cell in row)


def candidates(model):
    # The first page of a PDF is its cover, which stays a picture; a preview has other pages first.
    from calibre_plugins.pdf_ocr.report import pdf_page
    return [p.number for p in model.pages if pdf_page(p.number) > 1 and sum(len(''.join(ln.text.split())) for ln in p.lines) + _table_letters(p, digits=True) < MIN_TEXT]


def ink_outside(pgm, boxes=()):
    # Gives (width, height, ink) of a gray page image, with 1 for each dark point outside the boxes, which are parts of the page.
    size = re.match(rb'P5\s+(\d+)\s+(\d+)\s+255\s', pgm)
    width, height = int(size.group(1)), int(size.group(2))
    data = pgm[size.end():]
    # The paper is the most frequent level, so light text on a dark page counts too.
    paper = Counter(data).most_common(1)[0][0]
    ink = bytearray(data.translate(bytes(abs(v - paper) > INK_CONTRAST for v in range(256))))
    for left, top, w, h in boxes:
        x0, x1 = max(0, int(left * width) - 1), min(width, int((left + w) * width) + 2)
        for y in range(max(0, int(top * height) - 1), min(height, int((top + h) * height) + 2)):
            ink[y * width + x0:y * width + x1] = bytes(max(0, x1 - x0))
    return width, height, ink


def has_ink(pgm, boxes=()):
    return sum(ink_outside(pgm, boxes)[2]) >= MIN_INK


def page_parts(page, items):
    # Gives the boxes of lines or pictures as parts of the page, so that they fit an image of any resolution.
    return [(x / page.width, y / page.height, w / page.width, h / page.height) for x, y, w, h in (item.box for item in items)]


def on_page_images(pdf_path, numbers, use, errors=None):
    # Gives use(number, gray image) for each page; with an errors list, a page that fails gives None and its error goes there.
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.page import common
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_ink_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)

        def read(n):
            common.run_tool([get_tools()[1], '-q', '-gray', '-r', str(INK_DPI), '-singlefile', '-f', str(n), '-l', str(n), 'src.pdf', f'i{n}'],
                            timeout=common.PAGE_TIMEOUT, cwd=tmp)
            path = os.path.join(tmp, f'i{n}.pgm')
            with open(path, 'rb') as f:
                pgm = f.read()
            os.remove(path)
            return use(n, pgm)

        def run(n):
            try:
                return read(n)
            except Exception as e:
                if errors is None:
                    raise
                errors.append((n, e))
        with ThreadPoolExecutor(common.workers()) as ex:
            return list(ex.map(run, numbers))


def _inked(model, pdf_path, numbers, log):
    # An empty page, or a page that shows only its few layer words, needs no OCR engine, which can be a large download.
    pages = {p.number: p for p in model.pages}
    try:
        found = on_page_images(pdf_path, numbers, lambda n, pgm: has_ink(pgm, page_parts(pages[n], pages[n].lines + [p for p in pages[n].pictures if p.kind == 'table'])))
        return [n for n, ink in zip(numbers, found) if ink]
    except Exception as e:
        # Without the check, OCR reads also the empty pages, so no text is lost.
        log.warn(f'PDF OCR: the search for empty pages failed, so OCR reads all pages without text: {e}')
        return numbers


def is_text(page, alone=False):
    # A picture with some letters in it must stay a picture, but a page alone has no picture that the text could replace.
    lines = [ln for ln in page.lines if _letters(ln.text)]
    letters, cells = sum(_letters(ln.text) for ln in lines), _table_letters(page)
    least = LINE_LETTERS if alone else MIN_TEXT
    if page.state in ('picture', 'unreadable'):
        return False
    # The cells of a table are not in the lines, so a page that is mostly a table has little other text.
    if cells >= max(least, letters):
        return True
    if letters < least:
        return False
    confs = [w.conf for ln in lines for w in ln.words if w.conf >= 0]
    if confs and median(confs) < MIN_CONF:
        return False
    if alone:
        # The short lines of a title page look like the labels of a map, but the picture search found no map here.
        return True
    from calibre_plugins.pdf_ocr.repair.word_repair import script_traits
    spaced = script_traits(' '.join(ln.text for ln in lines))[1]
    long = [ln for ln in lines if (len(ln.text.split()) >= LINE_WORDS if spaced else _letters(ln.text) >= LINE_LETTERS)]
    if sum(_letters(ln.text) for ln in long) < LINE_SHARE * letters:
        return False
    left, top = min(ln.box[0] for ln in lines), min(ln.box[1] for ln in lines)
    right, bottom = max(ln.box[0] + ln.box[2] for ln in lines), max(ln.box[1] + ln.box[3] for ln in lines)
    return sum(ln.box[2] * ln.box[3] for ln in lines) >= MIN_COVER * (right - left) * (bottom - top)


def _fit_type(layer, scans):
    # OCR gives the ink height of the words and the text layer the higher font box, but the heading and footnote rules need one measure.
    from calibre_plugins.pdf_ocr.model.book_model import point_scale
    from calibre_plugins.pdf_ocr.model.model_geometry import BODY_WORDS, PAGE_BODY_LINES, LineMeasures, line_stats
    stats = []
    for pages in (layer, scans):
        lines = [LineMeasures(p, ln, point_scale(p.dpi)) for p in pages for ln in p.lines if ln.text.strip()]
        if sum(ln.words >= BODY_WORDS for ln in lines) < PAGE_BODY_LINES:
            return
        stats.append(line_stats(lines)[:2])
    (height, size), (ocr_height, ocr_size) = stats

    def fit(box, ratio):
        x, y, w, h = box
        return x, round(y - h * (ratio - 1) / 2), w, max(1, round(h * ratio))
    for page in scans:
        for line in page.lines:
            line.box = fit(line.box, height / ocr_height)
            for word in line.words:
                if word.box:
                    word.box = fit(word.box, size / ocr_size)


def _move_pictures(old, page, picture_dir, ocr_dir, log):
    # Only a file error of one picture can occur here, and it must not cost the text of the page.
    kept = []
    for picture in page.pictures:
        source = os.path.join(ocr_dir, picture.name)
        try:
            # A table has no file, because the book shows it as HTML.
            if os.path.exists(source):
                shutil.move(source, os.path.join(picture_dir, picture.name))
            kept.append(picture)
        except OSError as e:
            log.warn(f'PDF OCR: could not move a picture of page {page.number}: {e}')
    page.pictures = kept
    for name in {p.name for p in old} - {p.name for p in kept}:
        try:
            if os.path.exists(os.path.join(picture_dir, name)):
                os.remove(os.path.join(picture_dir, name))
        except OSError as e:
            log.warn(f'PDF OCR: could not remove the old picture of page {page.number}: {e}')


def merge(model, read, picture_dir, ocr_dir, log):
    # Puts the pages that OCR read as text into the model with their pictures, and returns their numbers and the pages with other text.
    done, missed = [], []
    found = {p.number: p for p in read.pages}
    for i, page in enumerate(model.pages):
        ocr = found.get(page.number)
        if ocr is None:
            continue
        layer, letters = (sum(_letters(ln.text) for ln in p.lines) + _table_letters(p) for p in (page, ocr))
        # A title page or the last line of a chapter has no picture and no layer text that OCR could replace.
        alone = picture_dir is not None and not page.pictures and not layer
        # The text layer has the caption of a photo without errors, so OCR must read much more than the layer has.
        if not is_text(ocr, alone) or not alone and letters < layer + MIN_TEXT:
            if letters >= layer + LINE_LETTERS and not (picture_dir and page.pictures):
                missed.append(page.number)
            continue
        ocr.scanned = True
        model.pages[i] = ocr
        done.append(page.number)
        if picture_dir is not None:
            _move_pictures(page.pictures, ocr, picture_dir, ocr_dir, log)
    _fit_type([p for p in model.pages if not p.scanned], [p for p in model.pages if p.scanned])
    return done, missed


def _is_cover(page):
    # A turned page has upright cut pictures, but its image in the PDF lies on its side.
    area = sum(p.box[2] * p.box[3] for p in page.pictures if p.kind == 'picture')
    return not page.state and area >= COVER_PICTURES * page.width * page.height


def _cover_image(page, pdf_path, picture_dir, log):
    # The cut pictures of a back cover do not show the whole cover, so its page image stands above its text.
    try:
        from calibre.ebooks.metadata.pdf import get_tools
        from calibre_plugins.pdf_ocr import conversion_cache
        from calibre_plugins.pdf_ocr.model import book_model
        from calibre_plugins.pdf_ocr.page import common
        name = f'ocr-cover-{page.number}.jpg'
        # A huge page has a lower DPI in the model, so its image stays small too.
        dpi = max(1, min(COVER_DPI, page.dpi // 2))
        with tempfile.TemporaryDirectory(prefix='pdf_ocr_cover_') as tmp:
            conversion_cache.place_pdf(pdf_path, tmp)
            common.run_tool([get_tools()[1], '-q', '-jpeg', '-r', str(dpi), '-singlefile', '-f', str(page.number), '-l', str(page.number), 'src.pdf', 'cover'],
                            timeout=common.PAGE_TIMEOUT, cwd=tmp)
            shutil.move(os.path.join(tmp, 'cover.jpg'), os.path.join(picture_dir, name))
    except Exception as e:
        log.warn(f'PDF OCR: the image of the back cover failed, so its cut pictures stay: {e}')
        return
    cut = [p for p in page.pictures if p.kind == 'picture']
    # The box is a page above the first line, so the image comes first and no rule takes the text for marks in a drawing.
    top = min([0] + [ln.box[1] for ln in page.lines]) - page.height
    # The caption of a cut picture is not in the lines of the page, so the new image takes it.
    caption = ' '.join(p.caption for p in cut if p.caption)
    page.pictures = [book_model.Picture((0, top, page.width, 1), name, caption=caption)] + [p for p in page.pictures if p.kind != 'picture']
    for picture in cut:
        try:
            os.remove(os.path.join(picture_dir, picture.name))
        except OSError as e:
            log.warn(f'PDF OCR: could not remove a cut picture of page {page.number}: {e}')


def read(model, plugin, pdf_path, options, log, lang, picture_dir, engine):
    # engine() gives the OCR engine or None, so that a book with text on each page does not look for one.
    from calibre_plugins.pdf_ocr import report
    numbers = candidates(model)
    numbers = numbers and _inked(model, pdf_path, numbers, log)
    if not numbers:
        return []
    from calibre_plugins.pdf_ocr import language
    if not lang and language.script_of(''.join(ln.text for p in model.pages for ln in p.lines)) not in ('Latin', None):
        # The default model reads another script as wrong Latin letters, and that text would replace the picture of the page.
        shown = ', '.join(str(report.pdf_page(n)) for n in numbers)
        log.warn(f'PDF OCR: {len(numbers)} pages have no text, and the language of the book is unknown, so OCR does not read them')
        report.check(f'PDF pages without text: {shown}. Set the book language, so that OCR can read them.')
        return []
    ocr = engine()
    if ocr is None or not ocr.ready():
        log.warn(f'PDF OCR: {len(numbers)} pages have no text, and no OCR engine can read them')
        shown = ', '.join(str(report.pdf_page(n)) for n in numbers)
        report.check(f'PDF pages without text: {shown}. No OCR engine is available, so make sure that they have only pictures.')
        return []
    log.info(f'PDF OCR: {len(numbers)} pages have no text, so {ocr.title} reads them')
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_scan_pages_') as tmp:
        found = ocr.book_model(plugin, pdf_path, options, log, lang, None if picture_dir is None else tmp, False, numbers)
        done, missed = merge(model, found, picture_dir, tmp, log)
    last = model.pages[-1]
    # The last page of a preview is a page from the middle of the book.
    whole = picture_dir is not None and len(model.pages) > 1 and not getattr(options, 'pdf_ocr_preview', False)
    if whole and last.number in done and _is_cover(last):
        _cover_image(last, pdf_path, picture_dir, log)
    if missed:
        report.check(f"OCR found some letters on PDF pages {', '.join(str(report.pdf_page(n)) for n in missed)}, but they do not look like text, "
                     'so the book does not have them. Make sure that no text is missing.')
    shown = ', '.join(str(report.pdf_page(n)) for n in done)
    report.note('pages without text', f'{len(numbers)} read with {ocr.title}, text on: {shown or "none"}')
    if done:
        log.info(f'PDF OCR: {len(done)} scanned pages have text from OCR: {shown}')
    return done
