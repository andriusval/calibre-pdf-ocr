# OCR with the PaddleOCR models in the ONNX Runtime of calibre: the lines of each page as a book model.

import collections
import hashlib
import json
import os
import re
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor


def library():
    from calibre_plugins.pdf_ocr.engines.paddle.models import onnxruntime_paths
    from ctypes.util import find_library
    # A calibre from a Linux distribution uses the library of the system, which is not in the folders of calibre.
    path = next((p for p in onnxruntime_paths() if os.path.exists(p)), None) or os.environ.get('ORT_DYLIB_PATH') or find_library('onnxruntime')
    if path is None:
        raise RuntimeError('PDF OCR: calibre has no ONNX Runtime library, so the PaddleOCR models cannot run')
    return path


# A large first letter is this many times as high as the line beside it.
FIRST_LETTER = 1.8
# The mean confidence of a text page is above 0.85 in our tests, and of an upside-down page or handwriting it is near 0.6.
TEXT_SURE = 0.7
# A pale page can have a lower confidence than other text, and its letters with errors are better than a picture.
MARKS_SURE = 0.62
# A picture can have a few marks that read as letters, so only a page with more of them is an unreadable text page.
UNREADABLE_LETTERS = 30
# A turned page counts only with this many new letters in clear lines, and with this part of its letters in them.
TURN_LETTERS, CLEAR_PART = 20, 0.7
CAPTION_LETTERS = 10
# A picture with one or two marks is no page on its side.
TURN_BOXES = 3
# The files that decide which words come out of a page image.
RULES = ('engines/paddle/reading.py', 'engines/paddle/onnx.py', 'page/ink_pictures.py')


def make_reader(plugin_path, lang, log):
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.engines.paddle.models import model_hashes, model_version, ocr_model_for, ocr_model_paths
    from calibre_plugins.pdf_ocr.engines.paddle.reading import Reader
    path, model = library(), ocr_model_for(lang)
    try:
        paths = ocr_model_paths(plugin_path, model, log)
    except OSError as e:
        raise RuntimeError(f'PDF OCR: could not download the PaddleOCR models for {model} ({e}). '
                           'Make sure that this computer can connect to huggingface.co.') from e
    search, read = (open_bytes(path) for path in paths[:2])
    out = Reader(path, search, read, open_bytes(paths[2]).decode('utf-8'), model)
    with zipfile.ZipFile(plugin_path) as z:
        # The cache keeps finished words, so a new version of these rules must read the pages again.
        rules = [z.read(name) for name in RULES]
    out.identity = ['paddle', model, out.runtime.version] + [hashlib.sha256(data).hexdigest() for data in [search, read, open_bytes(paths[2])] + rules]
    log.info(f'PDF OCR: PaddleOCR {model_version(model)} model {model} for the language {lang}, ONNX Runtime {out.runtime.version}')
    report.note('PaddleOCR', f'{model_version(model)} {model}, ONNX Runtime {out.runtime.version} at {path}')
    report.note('PaddleOCR models', model_hashes(plugin_path, model))
    return out


def open_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def _read_lines(reader, page):
    from calibre_plugins.pdf_ocr import ocr_cache
    key = ocr_cache.digest(*reader.identity, str(page.size), hashlib.sha256(page.tobytes()).hexdigest())
    data = ocr_cache.get(key)
    if data is not None:
        return json.loads(data)
    lines = reader.lines(page)
    ocr_cache.put(key, json.dumps(lines, ensure_ascii=False).encode('utf-8'))
    return lines


def _ink_rows(ink, box, inside=False):
    # The box of a line reaches into the lines above and below, so the parts of their letters at its edges do not count.
    from PIL import Image
    rows = ink.crop(box).resize((1, box[3] - box[1]), Image.Resampling.BOX).tobytes()
    runs = [m.span() for m in re.finditer(b'[^\0]+', rows)]
    if not runs:
        return box[1], box[3]
    text = max(runs, key=lambda run: sum(rows[slice(*run)]))
    if not inside:
        runs = [run for run in runs if run == text or run[0] > 0 and run[1] < len(rows)]
    return box[1] + runs[0][0], box[1] + runs[-1][1]


def _boxes(ink, found):
    # Returns the pixel box of each word of the lines; the rules of the book model expect boxes that end at the ink.
    out = []
    for box, words, _ in found:
        top, bottom = _ink_rows(ink, box)
        rows = [_ink_rows(ink, (a, top, b, bottom), inside=True) for _, a, b, _ in words]
        out.append([(a, y0, b - a, y1 - y0) for (_, a, b, _), (y0, y1) in zip(words, rows)])
    return out


def _has_styles(word):
    # Bold and italics have these measures only in Latin, Greek and Cyrillic letters.
    from calibre_plugins.pdf_ocr.page import font_style
    return font_style.needs(word) and all(ord(c) < 0x530 or 0x1E00 <= ord(c) < 0x2100 for c in word)


def _find_tables(reader, page, found, boxes, dpi):
    from calibre_plugins.pdf_ocr.page import font_style, tables

    def flat(found, boxes):
        return [(*box, 100 * sure, text) for (_, words, sure), line in zip(found, boxes) for (text, *_), box in zip(words, line)]

    def read(clean):
        lines = _read_lines(reader, clean)[0]
        return flat(lines, _boxes(font_style.prepare(clean), lines))
    return tables.find(page, flat(found, boxes), dpi, read)


def _letters(found, least=0.0):
    return sum(sum(map(str.isalnum, word[0])) for _, words, sure in found if sure >= least for word in words)


def _heads(found, size):
    # The clear lines, because a running head or a caption can stay upright beside a table on its side.
    from calibre_plugins.pdf_ocr.engines.paddle.reading import CLEAR_LINE
    from calibre_plugins.pdf_ocr.page.turned import MARGIN_BAND
    out = []
    for box, words, sure in found:
        text = ' '.join(word[0] for word in words)
        edge = box[3] < MARGIN_BAND * size[1] or box[1] > (1 - MARGIN_BAND) * size[1]
        # The caption of the table can stand further from the edge, but there only a longer text is no mark.
        long = box[2] - box[0] > box[3] - box[1] and sum(map(str.isalpha, text)) >= CAPTION_LETTERS
        if sure >= CLEAR_LINE and (edge and re.search(r'[^\W\d_]{2}|^\d{1,4}$', text) or long):
            out.append(tuple(v / side for v, side in zip(box, size * 2)))
    return out


def _read_upright(reader, page):
    # Returns (lines, image, turn, readable) of a page; only a page with a bad read gets a read of its turned image.
    from calibre_plugins.pdf_ocr.engines.paddle.reading import CLEAR_LINE
    from calibre_plugins.pdf_ocr.page import turned
    found, tall, count = _read_lines(reader, page)
    letters = _letters(found)
    sure = sum(_letters([line]) * line[2] for line in found) / max(1, letters)
    if count < TURN_BOXES or sure >= TEXT_SURE and 2 * tall <= count:
        return found, page, None, True
    # A running head on an upside-down page is upside down too.
    turns = [turned.Turn(angle, _heads(found, page.size)) for angle in (90, 270)] if 2 * tall > count else [turned.Turn(180, [])]
    for turn in turns:
        try:
            image = turned.upright(page, turn)
            again = _read_lines(reader, image)[0]
        except Exception:
            # The first read of the page is better than no text.
            break
        clear = _letters(again, CLEAR_LINE)
        # The upright lines are clear in both reads, so only new clear letters show the correct turn.
        if clear >= _letters(found, CLEAR_LINE) + TURN_LETTERS and clear >= CLEAR_PART * _letters(again):
            return again, image, turn, True
    return found, page, None, sure >= MARKS_SURE or letters < UNREADABLE_LETTERS


def _inside(box, tables):
    x, y = box[0] + box[2] / 2, box[1] + box[3] / 2
    return any(t[0] <= x <= t[0] + t[2] and t[1] <= y <= t[1] + t[3] for t in tables)


# A page in XML units with the exact place of each word, and the measures of the words of each line for the styles.
PageRead = collections.namedtuple('PageRead', 'width height lines measures tables errors turn readable')


def read_page(reader, tmp, number, size, layout=True):
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr.page import common, font_style
    dpi = common.page_dpi(size)
    path = os.path.join(tmp, common.render(get_tools()[1], number, tmp, f'paddle{number}', dpi=dpi))
    try:
        page = common.open_image(path).convert('L')
    finally:
        os.remove(path)
    (found, page, turn, readable), measures, tables, errors = _read_upright(reader, page), {}, [], {}
    boxes = [[(a, y0, b - a, y1 - y0) for _, a, b, _ in words] for (_, y0, _, y1), words, _ in found]
    if layout and readable:
        # The text is a book also without its styles and tables, so an error in these searches keeps it.
        try:
            ink = font_style.prepare(page)
            boxes = _boxes(ink, found)
            measures = {n: font_style.measure_line(ink, line, [_has_styles(word[0]) for word in found[n][1]]) for n, line in enumerate(boxes)}
        except Exception as e:
            errors['bold and italic'] = e
        else:
            try:
                tables = _find_tables(reader, page, found, boxes, dpi)
            except Exception as e:
                errors['table'] = e
    unit, lines = 72 * common.XML_ZOOM / dpi, []
    for n, ((_, words, _), line) in enumerate(zip(found, boxes)):
        # The table gives its text as cells, but one line can go from the text beside a table into the table.
        kept = [k for k, box in enumerate(line) if not _inside(box, tables)]
        if not kept:
            continue
        styles = measures.get(n) or [None] * len(words)
        words, line, styles = ([items[k] for k in kept] for items in (words, line, styles))
        x0, y0 = min(b[0] for b in line), min(b[1] for b in line)
        x1, y1 = max(b[0] + b[2] for b in line), max(b[1] + b[3] for b in line)
        top, height = y0 * unit, (y1 - y0) * unit
        item = (x0 * unit, top, (x1 - x0) * unit, height, [(text, (a * unit, height), (b - a) * unit, '', (y * unit, h * unit), 100 * p) for (text, a, b, p), (_, y, _, h) in zip(words, line)])
        lines.append((item, styles))
    lines.sort(key=lambda item: (item[0][1], item[0][0]))
    return PageRead(page.width * unit, page.height * unit, [line for line, _ in lines], [m for _, m in lines],
                    [(*(v * unit for v in table[:4]), *table[4:]) for table in tables], errors, turn, readable)


def _first_letter_line(lines, letter):
    # Returns the index of the line that goes on after a large first letter, or None.
    left, top, width, height, ((text, *_), *more) = letter
    if more or len(text) != 1 or not text.isupper():
        return None
    # The box of a large letter can reach over the start of the next word, so a part of its width is enough.
    beside = [n for n, (x, y, _, h, words) in enumerate(lines)
              if height >= FIRST_LETTER * h and top <= y + h / 2 <= top + height and left + width / 3 < x <= left + width + h
              and words[0][0].isalpha() and (words[0][0].islower() or words[0][0].isupper())]
    return min(beside, key=lambda n: lines[n][1], default=None)


def _join_first_letters(pages, measures, recognized=lambda word: False):
    # PaddleOCR gives a large first letter as a line of its own, so it goes to the start of its first word.
    from calibre_plugins.pdf_ocr.page.common import WORD_RE
    counts = collections.Counter(w.lower() for *_, lines in pages for line in lines for word in line[4] for w in WORD_RE.findall(word[0]))
    joined = 0
    for (*_, lines), found in zip(pages, measures):
        for letter in list(lines):
            # A letter that took another letter before it is now another line.
            n = _first_letter_line(lines, letter) if any(line is letter for line in lines) else None
            if n is None:
                continue
            (first, (x, h), w, *rest), one = lines[n][4][0], letter[4][0]
            bare, rest_word = ''.join(WORD_RE.findall(one[0] + first)[:1]).lower(), ''.join(WORD_RE.findall(first)[:1]).lower()
            if not counts[bare] and not recognized(bare):
                # The number of a chapter can stand beside its title in capitals.
                if one[0] in 'IVX' and first.isupper():
                    continue
                # A letter that is a word of its own, as in "A boat", stays apart from the next word.
                apart = counts[one[0].lower()] > 1 and (counts[rest_word] > 1 or recognized(rest_word))
            else:
                apart = False
            start = [(one[0], (letter[0], h), max(1, min(letter[2], x - letter[0])), *rest), lines[n][4][0]] if apart else [(one[0] + first, (letter[0], h), x + w - letter[0], *rest)]
            left, top, width, height, words = lines[n]
            lines[n] = (letter[0], top, left + width - letter[0], height, start + list(words[1:]))
            found[n] = [None] * (len(start) - 1) + list(found[n])
            k = next(k for k, line in enumerate(lines) if line is letter)
            del lines[k], found[k]
            joined += 1
    return joined


def _with_styles(pages, measures):
    # Returns the pages with the styles of the words, and the number of the bold and the italic words.
    from calibre_plugins.pdf_ocr.page import common, font_style
    texts = []
    for (number, width, height, lines), found in zip(pages, measures):
        texts.append((number, (width, height, [(*line[:4], font_style.styled(' '.join(word[0] for word in line[4]), [(word[0], m) for word, m in zip(line[4], values)]))
                                               for line, values in zip(lines, found)])))
    count = font_style.decide(texts, common.BODY_MIN, common.BODY_MAX)
    out = []
    for (number, width, height, lines), (_, (_, _, styled)) in zip(pages, texts):
        out.append((number, width, height, [(*line[:4], [(*word[:3], new[2], *word[4:]) for word, new in zip(line[4], text[4].words)]) for line, text in zip(lines, styled)]))
    return out, count


def text_reader(plugin_path, pdf_path, lang, tmp, last, log):
    # Returns read(page number), which gives the text lines; the language search has limits for Tesseract, so it gets no confidence.
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.page.common import page_sizes
    reader = make_reader(plugin_path, lang, log)
    conversion_cache.place_pdf(pdf_path, tmp)
    sizes = page_sizes(tmp, last)

    def read(number):
        lines = read_page(reader, tmp, number, sizes.get(number), layout=False).lines
        return '\n'.join(' '.join(word[0] for word in line[4]) for line in lines), None
    return read


def book(plugin, pdf_path, log, lang, picture_dir, fill=False, numbers=None):
    # Returns the book model of all or only these pages; its pictures go to picture_dir, and with no folder the book gets no pictures.
    from calibre_plugins.pdf_ocr import conversion_cache, report
    from calibre_plugins.pdf_ocr.engines.paddle.models import OLD_CALIBRE, supported
    from calibre_plugins.pdf_ocr.model import layer_model
    from calibre_plugins.pdf_ocr.page import common
    if not supported():
        from calibre_plugins.pdf_ocr import tesseract_install_hint
        raise ValueError(f'PDF OCR: the PDF needs OCR, but OCR is not available: Tesseract is missing or failed, '
                         f'and {OLD_CALIBRE}. ' + tesseract_install_hint())
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_paddle_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        whole, numbers = numbers is None, numbers or list(range(1, common.page_count(tmp) + 1))
        if not numbers:
            raise ValueError(f'PDF OCR: the PDF has no pages: {pdf_path}')
        reader = make_reader(plugin.plugin_path, lang, log)
        try:
            pages, tables, turns, marks = _read_pages(reader, tmp, numbers, lang, log)
        finally:
            reader.close()
        # The book shows handwriting or a map as a picture, and a book without pictures keeps the letters that OCR read.
        states = {'turned': list(turns), 'unreadable' if picture_dir is None else 'picture': marks}
        report.page_states('PaddleOCR', states, whole, log)
        add = (lambda pages, pictures: _fill(pdf_path, tmp, pages, pictures, turns, log)) if fill else None
        return layer_model.book_from_lines(pdf_path, lang, pages, tmp, log, picture_dir, 'paddle', add, tables, turns, states)


def _recognizer(lang, log):
    # The dictionary shows if a large first letter is a part of the next word, and without one only the words of the book decide.
    from calibre_plugins.pdf_ocr.repair.spelling import SpellFixer, find_dictionary
    try:
        dictionary = find_dictionary(lang, [], log, download=False) if lang else None
        return SpellFixer(dictionary).recognized if dictionary else lambda word: False
    except Exception as e:
        log.warn(f'PDF OCR: no spelling dictionary for the large first letters: {e}')
        return lambda word: False


def _read_pages(reader, tmp, numbers, lang, log):
    # Returns the pages as (number, width, height, lines) in XML units, and tables and turns by page number, and the unreadable pages.
    import time
    from calibre_plugins.pdf_ocr import ocr_cache, report
    from calibre_plugins.pdf_ocr.page import common
    ocr_cache.start()
    started, sizes = time.monotonic(), common.page_sizes(tmp, numbers[-1])
    pages, measures, tables, turns, marks, errors, failed = [], [], {}, {}, [], {}, []

    def read(number):
        try:
            return read_page(reader, tmp, number, sizes.get(number)), None
        except Exception as e:
            # One bad page must not discard the text of all other pages.
            return None, e
    with ThreadPoolExecutor(common.workers()) as ex:
        for number, (page, error) in zip(numbers, ex.map(read, numbers)):
            if error is not None:
                log.error(f'OCR failed on page {number}: {error}')
                failed.append(number)
                width, height = (side * common.XML_ZOOM for side in sizes.get(number, (0, 0)))
                page = PageRead(width, height, [], [], [], {}, None, True)
            else:
                log.info(f'OCR page {number}/{numbers[-1]}...')
            pages.append((number, *page[:3]))
            measures.append(page.measures)
            tables[number] = page.tables
            if page.turn:
                turns[number] = page.turn
            if not page.readable:
                marks.append(number)
            for what, e in page.errors.items():
                errors.setdefault(what, []).append(f'{type(e).__name__}: {e}')
    seconds = time.monotonic() - started
    ocr_cache.finish(log, 'PaddleOCR')
    report.note('PaddleOCR pages', f"{len(numbers)} pages, {seconds:.1f} s ({seconds / len(numbers):.1f} s per page), "
                f"failed: {', '.join(map(str, failed)) or 'none'}")
    if len(failed) == len(numbers):
        raise ValueError(f'PDF OCR: OCR failed on all {len(numbers)} pages, see the log for the errors.')
    if failed:
        report.check(f"PaddleOCR failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in failed)}, so their text is not in the book.")
    for what, found in errors.items():
        log.warn(f'PDF OCR: the {what} search failed on {len(found)} pages, so their text has none: {found[0]}')
    letters = _join_first_letters(pages, measures, _recognizer(lang, log))
    pages, count = _with_styles(pages, measures)
    report.note('PaddleOCR styles', f"{count['b']} bold and {count['i']} italic words")
    report.note('PaddleOCR drop caps', f'{letters} large first letters joined to their words')
    report.note('PaddleOCR tables', f'{sum(map(len, tables.values()))} found')
    return pages, tables, turns, marks


def _fill(pdf_path, tmp, pages, pictures, turns, log):
    # The text layer fills the lines that OCR did not read, with the same rules as for Tesseract.
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.model import layer_model
    from calibre_plugins.pdf_ocr.searchable import layer_lines

    def text(words):
        return ' '.join(word[0] for word in words)
    plain = [(n, (w, h, [(*ln[:4], text(ln[4])) for ln in lines])) for n, w, h, lines in pages]
    # The text layer of a turned page has the coordinates of the page as it is in the PDF.
    layer = {n: page for n, page in layer_lines.text_layer_lines(pdf_path, tmp).items() if n not in turns}
    filled, added = layer_lines.fill_from_text_layer(plain, layer, pictures)
    out = []
    for (n, w, h, lines), (_, (_, _, new)) in zip(pages, filled):
        own = {(*ln[:4], text(ln[4])): ln for ln in lines}
        out.append((n, w, h, [own.get(ln) or (*ln[:4], layer_model._words([(ln[0], ln[2], ln[3], [(ln[4], '')], ln[1])])) for ln in new]))
    log.info(f'PDF OCR: the text layer filled {added} lines that PaddleOCR did not read')
    report.note('PaddleOCR text layer lines', f'{added} added')
    return out
