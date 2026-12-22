# Scanned pages of a PDF with a text layer: OCR reads only the pages without text, so that their text is in the book.

import os
import re
import shutil
import tempfile
from calibre_plugins.pdf_ocr.page.common import _median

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


def _letters(text):
    return len(LETTER_RE.findall(text))


def candidates(model):
    # The first page of a PDF is its cover, which stays a picture; a preview has other pages first.
    from calibre_plugins.pdf_ocr.report import pdf_page
    return [p.number for p in model.pages if pdf_page(p.number) > 1 and sum(len(''.join(ln.text.split())) for ln in p.lines) < MIN_TEXT]


def is_text(page):
    # A picture with some letters in it must stay a picture, because its OCR text would replace it.
    lines = [ln for ln in page.lines if _letters(ln.text)]
    letters = sum(_letters(ln.text) for ln in lines)
    if letters < MIN_TEXT or page.state in ('picture', 'unreadable'):
        return False
    from calibre_plugins.pdf_ocr.repair.word_repair import script_traits
    spaced = script_traits(' '.join(ln.text for ln in lines))[1]
    long = [ln for ln in lines if (len(ln.text.split()) >= LINE_WORDS if spaced else _letters(ln.text) >= LINE_LETTERS)]
    if sum(_letters(ln.text) for ln in long) < LINE_SHARE * letters:
        return False
    confs = [w.conf for ln in lines for w in ln.words if w.conf >= 0]
    if confs and _median(confs) < MIN_CONF:
        return False
    left, top = min(ln.box[0] for ln in lines), min(ln.box[1] for ln in lines)
    right, bottom = max(ln.box[0] + ln.box[2] for ln in lines), max(ln.box[1] + ln.box[3] for ln in lines)
    return sum(ln.box[2] * ln.box[3] for ln in lines) >= MIN_COVER * (right - left) * (bottom - top)


def merge(model, read, picture_dir, ocr_dir):
    # Puts the pages that OCR read as text into the model with their pictures, and returns their numbers.
    done = []
    layer = {p.number: sum(_letters(ln.text) for ln in p.lines) for p in model.pages}
    # The text layer has the caption of a photo without errors, so OCR must read much more than the layer has.
    new = {p.number: p for p in read.pages if is_text(p) and sum(_letters(ln.text) for ln in p.lines) >= layer.get(p.number, 0) + MIN_TEXT}
    for i, page in enumerate(model.pages):
        if page.number not in new:
            continue
        ocr = new[page.number]
        if picture_dir is not None:
            for old in page.pictures:
                if os.path.exists(os.path.join(picture_dir, old.name)):
                    os.remove(os.path.join(picture_dir, old.name))
            for picture in ocr.pictures:
                # A table has no file, because the book shows it as HTML.
                if os.path.exists(os.path.join(ocr_dir, picture.name)):
                    shutil.move(os.path.join(ocr_dir, picture.name), os.path.join(picture_dir, picture.name))
        model.pages[i] = ocr
        done.append(page.number)
    return done


def read(model, plugin, pdf_path, options, log, lang, picture_dir, engine):
    # engine() gives the OCR engine or None, so that a book with text on each page does not look for one.
    from calibre_plugins.pdf_ocr import report
    numbers = candidates(model)
    if not numbers:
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
        done = merge(model, found, picture_dir, tmp)
    shown = ', '.join(str(report.pdf_page(n)) for n in done)
    report.note('pages without text', f'{len(numbers)} read with {ocr.title}, text on: {shown or "none"}')
    if done:
        log.info(f'PDF OCR: {len(done)} scanned pages have text from OCR: {shown}')
    return done
