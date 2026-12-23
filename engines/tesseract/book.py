# OCR of a whole PDF with Tesseract: page images, parallel page jobs, the language search, and the book model of the OCR lines.

import collections
import os
import shutil
import tempfile
import threading
from calibre_plugins.pdf_ocr import conversion_cache, report
from calibre_plugins.pdf_ocr.engines import page_run
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.engines.tesseract.binary import tess_lang, tessdata_dir
from calibre_plugins.pdf_ocr.page.common import BODY_MAX, BODY_MIN, DPI, WORD_RE, median, render, page_count, page_dpi, page_sizes, workers as common_workers
from calibre_plugins.pdf_ocr.engines.tesseract.layout import _mark_lines, _note_marks, _strip_marks
from calibre_plugins.pdf_ocr.model.model_furniture import _footers, numbered_lines
from calibre_plugins.pdf_ocr.engines.tesseract.page_ocr import Job, _crop_tsv, ocr_page, osd, parse_words, with_first_letter
from calibre_plugins.pdf_ocr.searchable.layer_lines import fill_from_text_layer, text_layer_lines
from calibre_plugins.pdf_ocr.engines.tesseract.results import (
    PICTURE_ERRORS,
    STYLE_ERRORS,
    TABLE_ERRORS,
)

# A word that the book has twice or more is a word, but one use can be the OCR error itself.
DROP_SWAP_MIN = 2


def work_copy(tmp, pdf_path, tessdata, lang):
    # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
    conversion_cache.place_pdf(pdf_path, tmp)
    if not tessdata:
        return None
    # The model folder is in the calibre settings, which can have a non-ASCII path, so Tesseract gets a copy.
    os.makedirs(os.path.join(tmp, 'tessdata'))
    shutil.copyfile(os.path.join(tessdata, lang + '.traineddata'), os.path.join(tmp, 'tessdata', lang + '.traineddata'))
    return 'tessdata'


def reader(plugin_path, tess, pdf_path, lang_code, tmp, last, log, variant='fast'):
    # Returns read(page number), which gives the text lines of a page and their mean confidence, without the book model.
    from calibre.ebooks.metadata.pdf import get_tools
    lang = tess_lang(lang_code)
    tessdata = work_copy(tmp, pdf_path, tessdata_dir(plugin_path, tess, lang, log, variant), lang)
    sizes = page_sizes(tmp, last)

    def read(n):
        lines, confs = {}, []
        job = Job(get_tools()[1], tess, tessdata, lang, n, tmp, page_dpi(sizes.get(n)), False, None)
        for word in parse_words(_crop_tsv(job, 's', None, 3)):
            lines.setdefault(word[6], []).append(word[5])
            confs.append(word[4])
        return '\n'.join(' '.join(line) for line in lines.values()), sum(confs) / len(confs) if confs else 0.0
    return read


def script(plugin_path, tess, pdf_path, number, log, variant='fast'):
    from calibre.ebooks.metadata.pdf import get_tools
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_script_') as tmp:
        folder = work_copy(tmp, pdf_path, tessdata_dir(plugin_path, tess, 'osd', log, variant), 'osd')
        return osd(tess, folder, render(get_tools()[1], number, tmp, 'script'), tmp)[2] or ''


def _drop_cap_words(pages):
    # An ornate large letter can read as another letter, such as "Xeista" for "Keista", so the words of the book choose the letter.
    counts = collections.Counter(w.lower() for _, (_, _, lines) in pages for line in lines for w in WORD_RE.findall(str(line[4])))
    letters = {w[0] for w in counts}
    caps = changed = 0
    for _, (_, _, lines) in pages:
        for k, (x, y, w, h, text) in enumerate(lines):
            if not getattr(text, 'drop_cap', False):
                continue
            caps += 1
            found = WORD_RE.match(str(text))
            if not found or len(found.group(0)) < 2:
                continue
            rest = found.group(0)[1:].lower()
            # Each word counts once for its own line, so only another use in the book confirms the letter as read.
            if counts[found.group(0).lower()] > 1:
                continue
            read = found.group(0)[0].lower()
            ranked = sorted(letters - {read}, key=lambda c: counts[c + rest], reverse=True) or [read]
            best, second = counts[ranked[0] + rest], counts[ranked[1] + rest] if len(ranked) > 1 else 0
            plain = font_style.Text(str(text)[1:])
            plain.words, plain.boxes, plain.confs = list(text.words), list(text.boxes), text.confs
            if plain.words:
                plain.words[0] = (plain.words[0][0][1:],) + tuple(plain.words[0][1:])
            # A rare name keeps the letter as read, so only a word that the book has more often, and one letter alone, change it.
            if best >= DROP_SWAP_MIN and best > second:
                lines[k] = (x, y, w, h, with_first_letter(plain, ranked[0].upper()))
                changed += 1
            elif counts[rest] >= DROP_SWAP_MIN:
                # The line was a word of the book without the letter, so the letter came from a speck and not from a drop cap.
                lines[k] = (x, y, w, h, plain)
                changed += 1
    return caps, changed


def _clean_lines(pages):
    # Returns the lines without the raised footnote marks by line id, and the ids of the lines of OCR marks.
    line_height = median([line[3] for _, (_, _, lines) in pages for line in lines])
    # The open quotes go from page to page, because a quote can close on the next page.
    footers, quotes, replace, junk = _footers(pages), {'„': 0, '“': 0}, {}, set()
    for number, (_, _, lines) in pages:
        if not lines:
            continue
        kept = _mark_lines(lines, line_height)
        junk.update(id(line) for line in lines if not any(line is k for k in kept))
        ordered = sorted(kept, key=lambda line: line[1])
        for old, new in zip(ordered, _strip_marks(ordered, _note_marks(ordered, line_height, number in footers), quotes)):
            replace[id(old)] = new
    return replace, junk


def _osd_finder(plugin_path, tess, tmp, log, variant):
    # Returns osd_dir(), which gives the folder of the osd model in tmp, None for the folder of Tesseract, or False without a model.
    lock, found = threading.Lock(), {}

    def osd_dir():
        # Only a page that Tesseract cannot read needs the osd model, so the first such page downloads it.
        with lock:
            if 'dir' not in found:
                try:
                    folder = tessdata_dir(plugin_path, tess, 'osd', log, variant)
                    if folder:
                        os.makedirs(os.path.join(tmp, 'osd'))
                        shutil.copyfile(os.path.join(folder, 'osd.traineddata'), os.path.join(tmp, 'osd', 'osd.traineddata'))
                    found['dir'] = folder and 'osd'
                except Exception as e:
                    # Without the model, an unreadable page stays a picture, which is still better than its marks.
                    log.warn(f'PDF OCR: no Tesseract osd model, so the plugin cannot turn the pages: {e}')
                    found['dir'] = False
            return found['dir']
    return osd_dir


class _Results:
    # Collects the results of the pages for the book model, and writes the pictures at once, so that they do not stay in memory.
    def __init__(self, picture_dir, log):
        self.placed = book_model.Placed(picture_dir, log)
        self.pages, self.states, self.captioned = [], {}, {}
        self.recovered = self.removed = 0

    def add(self, number, page, found, cut, marks, tabs, state):
        self.pages.append((number, page))
        if state:
            self.states.setdefault(state.split()[0], []).append(number)
        self.recovered += found
        self.removed += marks
        for x, y, w, h, data, caption, area in cut:
            if self.placed.picture(number, (x, y, w, h), data, caption):
                if caption:
                    # The text layer must not give the caption a second time where it is no longer an OCR line.
                    self.captioned.setdefault(number, []).append((*area, ''))
            elif caption:
                # The caption is no longer an OCR line, so it goes back as a line under the picture.
                lh = median([line[3] for line in page[2]], 1)
                page[2].append((area[0], area[1] + area[3] - lh, area[2], lh, caption))
                page[2].sort(key=lambda line: (line[1], line[0]))
        for x, y, w, h, rows, ruled in tabs:
            self.placed.table(number, (x, y, w, h), rows, ruled)

    def areas(self):
        # The places of the pictures, the tables and the captions by page number, which the text layer must not fill.
        return {n: self.placed.on(n) + self.captioned.get(n, []) for n, _ in self.pages}


def _start_counts():
    # The counts and the errors of the last conversion must not go into the log of this one.
    PICTURE_ERRORS.clear()
    TABLE_ERRORS.clear()
    STYLE_ERRORS.clear()


def _log_read(log):
    if TABLE_ERRORS:
        log.warn(f'PDF OCR: the table search failed on {len(TABLE_ERRORS)} pages, so their tables stay text: {TABLE_ERRORS[0]}')
    if PICTURE_ERRORS:
        log.warn(f'PDF OCR: the picture search failed on {len(PICTURE_ERRORS)} pages, so they use the blocks of Tesseract: '
                 f'{PICTURE_ERRORS[0]}')


def _find_styles(pages, log):
    try:
        found = font_style.decide(pages, BODY_MIN, BODY_MAX)
        report.note('Tesseract styles', f"{found['b']} bold and {found['i']} italic words")
    except Exception as e:
        # The words keep their text without styles, which is the same book as before this step.
        STYLE_ERRORS.append(f'{type(e).__name__}: {e}')
    if STYLE_ERRORS:
        log.warn(f'PDF OCR: the bold and italic search failed {len(STYLE_ERRORS)} times, so those words have no style: {STYLE_ERRORS[0]}')


def _read_pages(plugin_path, tess, pdf_path, lang_code, log, use_layer, variant, picture_dir, numbers):
    # Reads all or only these pages and gives their results, their DPI by page number and the text layer lines.
    from calibre.ebooks.metadata.pdf import get_tools
    lang, workers = tess_lang(lang_code), common_workers()
    tessdata = tessdata_dir(plugin_path, tess, lang, log, variant)
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_tess_') as tmp:
        tessdata = work_copy(tmp, pdf_path, tessdata, lang)
        total = page_count(tmp)
        numbers = list(range(1, total + 1)) if numbers is None else numbers
        log.info(f'PDF OCR: Tesseract ({lang}) reads {len(numbers)} pages with {workers} parallel runs')
        sizes = page_sizes(tmp, total)
        dpis = {n: page_dpi(sizes.get(n)) for n in numbers}
        low = [n for n, d in dpis.items() if d < DPI]
        if low:
            log.warn(f"PDF OCR: {len(low)} pages are very large, so they render at less than {DPI} DPI: "
                     + ', '.join(map(str, low[:10])) + ('…' if len(low) > 10 else ''))
        osd_dir = _osd_finder(plugin_path, tess, tmp, log, variant)
        jobs = {n: Job(get_tools()[1], tess, tessdata, lang, n, tmp, dpis[n], picture_dir is not None, osd_dir) for n in numbers}
        _start_counts()
        results = _Results(picture_dir, log)
        page_run.run(ocr_page, jobs, 'Tesseract', lambda n, result: results.add(*result), log)
        # A page of the second try comes after all other pages, but the book needs the page order.
        results.pages.sort(key=lambda p: p[0])
        _log_read(log)
        layer = text_layer_lines(pdf_path, tmp) if use_layer else {}
        # The text layer of a turned page has the coordinates of the page as it is in the PDF.
        for number in results.states.get('turned', []):
            layer.pop(number, None)
    return results, dpis, layer


def ocr_model(plugin_path, tess, pdf_path, lang_code, log, use_layer=False, variant='fast', picture_dir=None, numbers=None):
    # Returns the book model of all or only these pages; its pictures go to picture_dir, and with no folder the book gets no pictures.
    read, dpis, layer = _read_pages(plugin_path, tess, pdf_path, lang_code, log, use_layer, variant, picture_dir, numbers)
    report.note('Tesseract lost lines', f'{read.recovered} read again from the gaps they left')
    report.page_states('Tesseract', read.states, numbers is None, log)
    placed = read.placed
    report.note('Tesseract tables', f'{len(placed.tables)} found')
    if picture_dir is not None:
        report.note('Tesseract pictures', f'{placed.count} cut from the page images, {read.removed} lines of marks in them removed')
    pages, added = fill_from_text_layer(read.pages, layer, read.areas())
    caps, changed = _drop_cap_words(pages)
    report.note('Tesseract drop caps', f'{caps} large first letters read, {changed} of them changed to make a word of the book')
    # The model marks the heads again later, but the style and the footnote mark statistics must not count them.
    numbered, heads, feet, _ = numbered_lines(pages, dpis)
    report.note('Tesseract running heads', f'{heads} heads and {feet} page numbers with the printed page number')
    skip = {id(line) for line in numbered}
    text_pages = [(number, (width, height, [line for line in lines if id(line) not in skip])) for number, (width, height, lines) in pages]
    _find_styles(text_pages, log)
    if any(lines for _, _, lines in layer.values()):
        report.note('text layer lines', f'{added} added where Tesseract found no line')
    replace, junk = _clean_lines(text_pages)
    # The styles are on the line objects, so the model has them too, and the model finds the running heads itself.
    return book_model.build(lang_code, pages, dpis, read.states, placed, replace, junk, os.path.getsize(pdf_path))
