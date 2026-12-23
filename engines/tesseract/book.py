# OCR of a whole PDF with Tesseract: page images, parallel page jobs, the language search, and the book model of the OCR lines.

import collections
import os
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr import conversion_cache, report
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.engines.tesseract import ocr_cache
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
# After this many pages in a row fail again, the other failed pages get no second try.
RETRY_LOST = 3
# The text for the log, and the texts for the user about one page and about more pages.
PAGE_STATES = {
    'turned': ('turned upright',
               'was upside down or on its side; the plugin turned it, so make sure that its text, pictures and tables are in the correct order',
               'were upside down or on their side; the plugin turned them, so make sure that their text, pictures and tables are in the correct order'),
    'picture': ('not text, so they stay as pictures',
                'is not text, for example handwriting or a map, so the book shows it as a picture',
                'are not text, for example handwriting or a map, so the book shows them as pictures'),
    'unreadable': ('not text, but the book has no pictures, so they keep the OCR marks',
                   'is not text, and the book has the marks that OCR read, because the conversion makes no pictures',
                   'are not text, and the book has the marks that OCR read, because the conversion makes no pictures'),
}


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


def _page_results(ex, jobs, numbers, failed, log):
    # Gives the results of the pages, and reads each failed page again alone, because a busy computer can make a page too slow.
    futures, again = [ex.submit(ocr_page, job) for job in jobs], []
    for k, n in enumerate(numbers):
        try:
            result = futures[k].result()
        except Exception as e:
            # One bad page must not discard the OCR text of all other pages.
            log.warn(f'PDF OCR: Tesseract failed on page {n}, so the plugin reads it again after the other pages: {e}')
            again.append((n, jobs[k]))
            continue
        finally:
            # A finished future keeps its result, so the list lets it go and the pictures do not stay in memory.
            futures[k] = None
        yield result
        del result
    lost = 0
    for n, job in again:
        if lost == RETRY_LOST:
            # Tesseract does not work at all then, and each more try can take the whole time limit.
            log.error(f'PDF OCR: no second try for page {n}, because the last {RETRY_LOST} pages failed again')
            failed.append(n)
            continue
        try:
            result = ocr_page(job)
        except Exception as e:
            log.error(f'PDF OCR: Tesseract failed on page {n} again: {e}')
            failed.append(n)
            lost += 1
            continue
        lost = 0
        log.info(f'PDF OCR: the second try read page {n}')
        yield result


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
        self.picture_dir, self.log = picture_dir, log
        self.pages, self.failed, self.states = [], [], {}
        # The places by page number, and the tables as (rows, ruled) and the captions by picture name.
        self.placed, self.captioned, self.tables, self.captions = {}, {}, {}, {}
        self.recovered = self.removed = 0

    def add(self, number, page, found, cut, marks, tabs, state):
        self.pages.append((number, page))
        if state:
            self.states.setdefault(state.split()[0], []).append(number)
        self.recovered += found
        self.removed += marks
        for i, picture in enumerate(cut, 1):
            self._picture(number, page, f'ocr-picture-{number}-{i}.jpg', *picture)
        for i, (x, y, w, h, rows, ruled) in enumerate(tabs, 1):
            # The name only identifies the table in the model, because the book shows the table as HTML without a file.
            name = f'ocr-table-{number}-{i}.jpg'
            self.tables[name] = (rows, ruled)
            self.placed.setdefault(number, []).append((x, y, w, h, name))
        if tabs and number in self.placed:
            # calibre puts each picture before the first text below its top, so the pictures of a page go from top to bottom.
            self.placed[number].sort(key=lambda p: (p[1], p[0]))

    def _picture(self, number, page, name, x, y, w, h, data, caption, area):
        try:
            with open(os.path.join(self.picture_dir, name), 'wb') as f:
                f.write(data)
        except OSError as e:
            # The text of the page is in the book, and only this picture is not.
            self.log.warn(f'PDF OCR: could not save a picture of page {number}: {e}')
            if caption:
                # The caption is no longer an OCR line, so it goes back as a line under the picture.
                lh = median([line[3] for line in page[2]], 1)
                page[2].append((area[0], area[1] + area[3] - lh, area[2], lh, caption))
                page[2].sort(key=lambda line: (line[1], line[0]))
            return
        self.placed.setdefault(number, []).append((x, y, w, h, name))
        if caption:
            self.captions[name] = caption
            # The text layer must not give the caption a second time where it is no longer an OCR line.
            self.captioned.setdefault(number, []).append((*area, name))

    def areas(self):
        # The places of the pictures, the tables and the captions by page number, which the text layer must not fill.
        return {n: self.placed.get(n, []) + self.captioned.get(n, []) for n in set(self.placed) | set(self.captioned)}


def _start_counts():
    # The counts and the errors of the last conversion must not go into the log of this one.
    ocr_cache.counts.update(hit=0, miss=0)
    ocr_cache.off.clear()
    PICTURE_ERRORS.clear()
    TABLE_ERRORS.clear()
    STYLE_ERRORS.clear()


def _log_read(log):
    if ocr_cache.counts['hit']:
        log.info(f"PDF OCR: {ocr_cache.counts['hit']} of {sum(ocr_cache.counts.values())} Tesseract runs came from the OCR cache "
                 f"({ocr_cache.folder()}); set {ocr_cache.ENV_SWITCH}=0 to read all pages again")
    elif ocr_cache.off and ocr_cache.enabled():
        log.info(f"PDF OCR: no OCR cache for this conversion: {ocr_cache.off['reason']}")
    if TABLE_ERRORS:
        log.warn(f'PDF OCR: the table search failed on {len(TABLE_ERRORS)} pages, so their tables stay text: {TABLE_ERRORS[0]}')
    if PICTURE_ERRORS:
        log.warn(f'PDF OCR: the picture search failed on {len(PICTURE_ERRORS)} pages, so they use the blocks of Tesseract: '
                 f'{PICTURE_ERRORS[0]}')


def _report_states(states, whole, log):
    # The caller of some pages decides which of them stay in the book, so only a whole book gives the user a list to check.
    for state, (text, one, many) in PAGE_STATES.items():
        if states.get(state):
            numbers = ', '.join(str(report.pdf_page(n)) for n in sorted(states[state]))
            log.info(f'PDF OCR: {len(states[state])} pages {text}: {numbers}')
            report.note(f'Tesseract pages {state}', numbers)
            if whole:
                report.check(f'PDF pages {numbers} {many}.' if len(states[state]) > 1 else f'PDF page {numbers} {one}.')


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
        jobs = [Job(get_tools()[1], tess, tessdata, lang, n, tmp, dpis[n], picture_dir is not None, osd_dir) for n in numbers]
        _start_counts()
        results = _Results(picture_dir, log)
        started = time.monotonic()
        with ThreadPoolExecutor(workers) as ex:
            for result in _page_results(ex, jobs, numbers, results.failed, log):
                results.add(*result)
                # The pictures are on the disk now, so the memory of the page is free before the next page comes.
                del result
        # A page of the second try comes after all other pages, but the book needs the page order.
        results.pages.sort(key=lambda p: p[0])
        seconds = time.monotonic() - started
        _log_read(log)
        # The limit applies after the OCR, so that a large cache does not delay the first page.
        ocr_cache.trim()
        layer = text_layer_lines(pdf_path, tmp) if use_layer else {}
        # The text layer of a turned page has the coordinates of the page as it is in the PDF.
        for number in results.states.get('turned', []):
            layer.pop(number, None)
    report.note('Tesseract pages', f"{len(numbers)} pages with {workers} parallel runs, {seconds:.1f} s "
                f"({seconds / max(1, len(numbers)):.1f} s per page), failed: {', '.join(map(str, results.failed)) or 'none'}")
    return results, dpis, layer


def ocr_model(plugin_path, tess, pdf_path, lang_code, log, use_layer=False, variant='fast', picture_dir=None, numbers=None):
    # Returns the book model of all or only these pages; its pictures go to picture_dir, and with no folder the book gets no pictures.
    read, dpis, layer = _read_pages(plugin_path, tess, pdf_path, lang_code, log, use_layer, variant, picture_dir, numbers)
    report.note('Tesseract lost lines', f'{read.recovered} read again from the gaps they left')
    _report_states(read.states, numbers is None, log)
    report.note('Tesseract tables', f'{len(read.tables)} found')
    if picture_dir is not None:
        pages_with = sum(1 for items in read.placed.values() if any(name not in read.tables for *_, name in items))
        report.note('Tesseract pictures', f'{sum(map(len, read.placed.values())) - len(read.tables)} cut from {pages_with} pages, '
                    f'{read.removed} lines of marks in them removed')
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
    if read.failed and len(read.failed) == len(dpis):
        raise ValueError(f'PDF OCR: Tesseract failed on all {len(dpis)} pages, see the log for the errors.')
    if read.failed:
        log.warn(f"PDF OCR: Tesseract failed on {len(read.failed)} of {len(dpis)} pages: {', '.join(map(str, read.failed))}")
        report.check(f"Tesseract failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in read.failed)}, so their text is not in the book.")
    replace, junk = _clean_lines(text_pages)
    # The styles are on the line objects, so the model has them too, and the model finds the running heads itself.
    return book_model.build(lang_code, pages, dpis, read.states, read.placed, read.captions, read.tables, replace, junk, os.path.getsize(pdf_path))
