# The large first letters that an OCR text layer lost or misread: the ink shows their places, and Tesseract reads only these letters.

import collections
import dataclasses
import re
from calibre_plugins.pdf_ocr.page.common import median
from calibre_plugins.pdf_ocr.searchable import scan_pages

# A page with fewer text lines is a title page or a picture page.
MIN_LINES = 8
# These signs at a line start are parts of a large letter that the layer has wrong.
BROKEN_START = re.compile(r'[\^/\\|_~<>{}\[\]]+[^\W\d_]')
# The height of a line in the type of the text, as parts of the median height.
BODY_TYPE = (0.7, 1.4)
# The large letter is at most this many line heights wide, and its ink beside the line or above it has at least this height.
LETTER_WIDTH = 2.5
BESIDE = 0.6
ABOVE = 0.25
# A line this many line heights above belongs to the same paragraph.
NEAR = 2.5
# The letter in the box of its line has an unknown width, so the read tries these widths in line heights.
WIDTHS = (1.2, 1.4, 1.6, 1.8)
# The large letter with its mark reaches this many line heights above the line top, and with two lines beside it this many below.
RISE = 1.8
DROP = 3
# The small image has soft edges, so the read takes this part of a line height more on each side.
EDGE = 0.2
# With such lines on more than this part of the pages, the boxes of the layer do not fit the ink.
MAX_SHARE = 0.3
MIN_PAGES = 20
# Tesseract reads a letter alone with a high confidence, but an empty place gives marks with a low one.
MIN_CONF = 50


def places(pgm, page):
    # Gives (line, left edge, top, bottom) for each line that can miss its letter; the edge is None for a letter in the line box.
    lines = [ln for ln in page.lines if ln.role == 'text' and ln.words and re.search(r'[^\W\d_]', ln.text)]
    if len(lines) < MIN_LINES:
        return []
    height = median(ln.box[3] for ln in lines)
    starts = [ln for ln in lines if (ln.text[:1].islower() or BROKEN_START.match(ln.text)) and BODY_TYPE[0] * height <= ln.box[3] <= BODY_TYPE[1] * height]
    if not starts:
        return []
    wide, high, ink = scan_pages.ink_outside(pgm, scan_pages.page_parts(page, page.lines + page.pictures))
    sx, sy = wide / page.width, high / page.height

    def dark(left, top, right, bottom):
        # Gives the rows and the columns of the small image with ink in this part of the page.
        x0, x1, y0, y1 = max(0, round(left * sx)), min(wide, round(right * sx)), max(0, round(top * sy)), min(high, round(bottom * sy))
        rows = [y for y in range(y0, y1) if any(ink[y * wide + x0:y * wide + x1])]
        return rows, [x for x in range(x0, x1) if any(ink[y * wide + x] for y in rows)]
    out = []
    for ln in starts:
        x, y, _, h = ln.box
        column = [o for o in page.lines if o is not ln and o.box[0] < x + 2 * h and o.box[0] + o.box[2] > x - 2 * h and o.box[1] < y]
        last = max(column, key=lambda o: o.box[1], default=None)
        # A letter belongs to the first line beside it, so a line of the same paragraph right above has it already.
        if last is not None and y - last.box[1] < NEAR * h and last.box[0] <= x + h / 2 and last.text.rstrip()[-1:] not in '.!?…':
            continue
        above = last.box[1] + last.box[3] if last else 0
        top = max(y - RISE * h, above)
        rows, columns = dark(x - LETTER_WIDTH * h, top, x, y + DROP * h)
        if len(rows) >= BESIDE * h * sy:
            out.append((ln, columns[0] / sx - EDGE * h, rows[0] / sy - EDGE * h, (rows[-1] + 1) / sy + EDGE * h))
            continue
        rows, _ = dark(x, top, x + h, y) if y - above >= h else ([], [])
        if len(rows) >= ABOVE * h * sy:
            out.append((ln, None, rows[0] / sy - EDGE * h, y + h))
    return out


def _parts(place):
    # Gives the boxes of the letter to read, and the boxes of the text after it when the letter stands beside its line.
    line, left, top, bottom = place
    x, y, w, h = line.box
    if left is None:
        edge = round(EDGE * h)
        return [(x - edge, round(top), round(k * h) + edge, round(bottom - top)) for k in WIDTHS], []
    # The foot of the large letter can reach below the next letter, so the second box is a little narrower.
    return [(round(left), round(top), max(1, round(right - left)), round(bottom - top)) for right in (x, x - EDGE * h, x - 2 * EDGE * h)], [line.box, (round(x - 1.5 * EDGE * h), y, round(w + 1.5 * EDGE * h), h)]


def _letter(words, inside):
    letter = re.sub(r'[\W\d_]', '', ''.join(w[5] for w in words or ()))
    # A letter alone has no line to show its size, but in the line box a small letter can be the usual line start.
    return '' if len(letter) != 1 or words[0][4] < MIN_CONF or inside and not letter.isupper() else letter.upper()


def _winner(letters):
    # The boxes have different widths, so the letter that most of them give is the right one.
    counts = collections.Counter(filter(None, letters)).most_common(2)
    return '' if not counts or len(counts) > 1 and counts[0][1] == counts[1][1] else counts[0][0]


def repaired(text, letter, after, inside, known, sure=False):
    # Gives the first word with its large letter, or None when it is no known word.
    start = re.match(r'[^\W\d_]+', re.sub(r'^[\W_]+', '', text))
    if not start or not letter:
        return None
    core = start.group(0)
    if inside:
        # The layer can have a wrong letter in the place of the large one, or only signs.
        tails = [core[1:], core] if text[:1].isalpha() else [core, core[1:]]
    else:
        tails = [core, *after]
    new = next((letter + tail.lower() for tail in tails if tail and known(letter + tail.lower())), None)
    if new is None and sure and not inside and core in after and not known(core):
        # A name is in no dictionary, so the word needs equal reads of the letter and of the text after it.
        return letter + core
    return new


def read(model, places, plugin, pdf_path, lang, log):
    # Puts the lost large first letters into the lines of the model, and gives their count.
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.engines.tesseract.binary import installed_tesseract, tess_lang, tessdata_dir
    from calibre_plugins.pdf_ocr.engines.tesseract.second_read import read_parts
    from calibre_plugins.pdf_ocr.repair.spelling import spell_fixer
    pages = {p.number: p for p in model.pages}
    found = [(pages[n], place) for n, items in sorted(places.items()) for place in items]
    if not found or len(places) >= MIN_PAGES and sum(map(bool, places.values())) > MAX_SHARE * len(places):
        return 0
    fixer = spell_fixer(lang, re.findall(r'[^\W\d_]+', ' '.join(ln.text for p in model.pages for ln in p.lines if ln.role == 'text')), log)
    tess = installed_tesseract(plugin.plugin_path, log)[0] if fixer else None
    if not tess:
        return 0
    language = tess_lang(lang)
    tessdata = tessdata_dir(plugin.plugin_path, tess, language, log, 'best', 'Tesseract second read model')
    if tessdata is None:
        return 0
    boxes = [_parts(place) for _, place in found]
    letters = [(n, (page, box)) for n, ((page, _), (own, _)) in enumerate(zip(found, boxes)) for box in own]
    # The next letter can start above the foot of the large letter, so the second read of the text starts a little earlier.
    texts = [(n, (page, box)) for n, ((page, _), (_, after)) in enumerate(zip(found, boxes)) for box in after]
    # Mode 10 reads the image as one character, and mode 7 as one line.
    single = read_parts([part for _, part in letters], pdf_path, tess, tessdata, language, 10, 0)
    lines = read_parts([part for _, part in texts], pdf_path, tess, tessdata, language, 7, 0) if texts else []
    count = 0
    for n, (_, (line, left, _, _)) in enumerate(found):
        reads = [_letter(words, left is None) for (k, _), words in zip(letters, single) if k == n]
        letter = _winner(reads)
        after = [re.sub(r'[\W\d_]', '', words[0][5]) for (k, _), words in zip(texts, lines) if k == n and words]
        old = line.words[0].text
        new = repaired(old, letter, after, left is None, fixer.recognized, len(set(reads)) == 1)
        if new is None:
            continue
        end = re.search(r'[\W\d_]*$', old).group(0)
        line.words[0] = dataclasses.replace(line.words[0], text=new + end, script='')
        line.text = ' '.join(w.text for w in line.words)
        count += 1
    report.note('large first letters', f'{len(found)} places read, {count} letters added')
    if count:
        log.info(f'PDF OCR: {count} large first letters that the text layer lost have text from OCR')
    return count
