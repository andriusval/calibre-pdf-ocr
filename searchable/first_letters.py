# The large first letters that an OCR text layer lost or misread: the ink shows their places, and Tesseract reads only these letters.

import collections
import dataclasses
import difflib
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
BESIDE = 1.0
ABOVE = 0.25
# The large letter stands at most this many line heights from its line, but a drawing in the margin can be farther away.
LETTER_GAP = 1
# A line this many line heights above belongs to the same paragraph.
NEAR = 2.5
# The letter in the box of its line has an unknown width, so the read tries these widths in line heights.
WIDTHS = (1.2, 1.4, 1.6, 1.8)
# The large letter with its mark reaches this many line heights above the line top, and with three lines beside it fewer than DROP below.
RISE = 1.8
DROP = 5
# The small image has soft edges, so the read takes this part of a line height more on each side.
EDGE = 0.2
# With such lines on more than this part of the pages, the boxes of the layer do not fit the ink.
MAX_SHARE = 0.3
MIN_PAGES = 20
# Tesseract reads a letter alone with a high confidence, but an empty place gives marks with a low one.
MIN_CONF = 50
# A second read of the same word is this similar to the layer word, even when a short word has one wrong letter.
SAME_WORD = 0.5
# Fewer letters after the large letter are too weak for a word that is in no dictionary.
MIN_NAME = 3


def places(pgm, page):
    # Gives (line, left edge, top, bottom) for each line that can miss its letter; the edge is None for a letter in the line box.
    lines = [ln for ln in page.lines if ln.role == 'text' and ln.words and re.search(r'[^\W\d_]', ln.text)]
    # A script or a poem without capitals has small letters at each line start.
    if len(lines) < MIN_LINES or not any(c.isupper() for ln in lines for c in ln.text):
        return []
    height = median(ln.box[3] for ln in lines)
    starts = [ln for ln in lines if (ln.text[:1].islower() or BROKEN_START.match(ln.text)) and BODY_TYPE[0] * height <= ln.box[3] <= BODY_TYPE[1] * height]
    todo = []
    for ln in starts:
        x, y, w, h = ln.box
        column = [o for o in page.lines if o is not ln and o.box[0] < x + 2 * h and o.box[0] + o.box[2] > x - 2 * h and o.box[1] < y]
        # The lines beside a picture or a large letter start farther right, but they belong to the paragraph that goes on below.
        column += [o for o in page.lines if o.box[1] < y and x + 2 * h <= o.box[0] < x + w and o.box[0] + o.box[2] >= x + w - h]
        last = max(column, key=lambda o: o.box[1], default=None)
        near = last is not None and y - last.box[1] < NEAR * h
        # A letter belongs to the first line beside it, so a line of the same paragraph right above has it already.
        if near and (last.box[0] <= x + h / 2 or last.box[0] + last.box[2] >= x + w - h) and last.text.rstrip()[-1:] not in '.!?…':
            continue
        todo.append((ln, last, near))
    if not todo:
        return []
    wide, high, ink = scan_pages.ink_outside(pgm, scan_pages.page_parts(page, page.lines + page.pictures))
    sx, sy = wide / page.width, high / page.height

    def dark(left, top, right, bottom):
        # Gives the rows and the columns of the small image with ink in this part of the page.
        x0, x1, y0, y1 = max(0, round(left * sx)), min(wide, round(right * sx)), max(0, round(top * sy)), min(high, round(bottom * sy))
        rows = [y for y in range(y0, y1) if any(ink[y * wide + x0:y * wide + x1])]
        return rows, [x for x in range(x0, x1) if any(ink[y * wide + x] for y in rows)]
    out = []
    for ln, last, near in todo:
        x, y, _, h = ln.box
        above = last.box[1] + last.box[3] if last else 0
        top = max(y - RISE * h, above)
        rows, columns = dark(x - LETTER_WIDTH * h, top, x, y + DROP * h)
        if len(rows) >= BESIDE * h * sy:
            # A bar, a table rule or a lost column goes on below, and a letter that already belongs to the line above goes on above.
            if rows[-1] + 1 >= min(high, round((y + DROP * h) * sy)) or near and dark(x - LETTER_WIDTH * h, last.box[1], x, above)[0]:
                continue
            if x - (columns[-1] + 1) / sx > LETTER_GAP * h:
                continue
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


def _word(text):
    # Gives the letters at the start of a word without the signs before them, and the rest of the word.
    text = re.sub(r'^[\W_]+', '', text)
    core = re.match(r'[^\W\d_]*', text).group(0)
    return core, text[len(core):]


def repaired(text, letter, after, inside, known, sure=False):
    # Gives the first word with its large letter, or None when it is no known word.
    core, rest = _word(text)
    if not core or not letter:
        return None
    signs = not text[:1].isalpha()
    tails = [core]
    if known(core):
        # A known word can be right as it is, so only its own letter or equal reads can change it.
        if inside:
            tails = [core[1:]] if letter == core[0].upper() else [core] if signs else []
        elif not (sure and core in after):
            tails = []
    elif inside:
        # The layer can have a wrong letter in the place of the large one, or only signs.
        tails = [core, core[1:]] if signs else [core[1:], core]
    else:
        tails += [a for a in after if abs(len(a) - len(core)) <= 1 and difflib.SequenceMatcher(None, a.lower(), core.lower(), autojunk=False).ratio() >= SAME_WORD]
    new = next((letter + tail.lower() for tail in tails if tail and known(letter + tail.lower())), None)
    if new is None and sure and not inside and core in after and len(core) >= MIN_NAME and not known(core):
        # A name is in no dictionary, so the word needs equal reads of the letter and of the text after it.
        new = letter + core
    if new is None:
        return None
    # The first words of a chapter can be in capitals, and the second part of a word with a hyphen is not in the letters.
    return (new.upper() if len(core) > 1 and core.isupper() else new) + rest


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
    # Without Tesseract there is no read, so the dictionary needs no search and no download.
    tess = installed_tesseract(plugin.plugin_path, log)[0]
    if not tess:
        return 0
    fixer = spell_fixer(lang, re.findall(r'[^\W\d_]+', ' '.join(ln.text for p in model.pages for ln in p.lines if ln.role == 'text')), log)
    if fixer is None:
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
        after = [_word(words[0][5])[0] for (k, _), words in zip(texts, lines) if k == n and words]
        old = line.words[0].text
        new = repaired(old, letter, after, left is None, fixer.recognized, len(set(reads)) == 1)
        if new is None:
            continue
        line.words[0] = dataclasses.replace(line.words[0], text=new, script='')
        line.text = ' '.join(w.text for w in line.words)
        count += 1
    report.note('large first letters', f'{len(found)} places read, {count} letters added')
    if count:
        log.info(f'PDF OCR: {count} large first letters that the text layer lost have text from OCR')
    return count
