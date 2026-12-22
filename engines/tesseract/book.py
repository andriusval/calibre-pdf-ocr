# OCR of a whole PDF with Tesseract: page images, parallel page jobs, the language search, and the book model of the OCR lines.

import collections
import os
import re
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr import conversion_cache
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.engines.tesseract import ocr_cache
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.engines.tesseract.binary import tess_lang, tessdata_dir
from calibre_plugins.pdf_ocr.page.common import BODY_MAX, BODY_MIN, DPI, MAX_WORKERS, _median, render, page_count, page_dpi, page_sizes
from calibre_plugins.pdf_ocr.engines.tesseract.layout import _mark_lines, _note_marks, _strip_marks
from calibre_plugins.pdf_ocr.model.model_furniture import _footers, numbered_lines
from calibre_plugins.pdf_ocr.engines.tesseract.page_ocr import UNREADABLE_CONF, _crop_tsv, ocr_page, osd, parse_words, with_first_letter
from calibre_plugins.pdf_ocr.searchable.layer_lines import fill_from_text_layer, text_layer_lines
from calibre_plugins.pdf_ocr.engines.tesseract.results import (
    PICTURE_ERRORS,
    STYLE_ERRORS,
    TABLE_ERRORS,
)

# OSD script names of the scripts that have one model in LANG_TO_TESS; Latin and Cyrillic need the frequent words.
SCRIPT_LANG = {'Greek': 'el', 'Arabic': 'ar', 'Hebrew': 'he', 'Han': 'zh', 'Japanese': 'ja', 'Hangul': 'ko',
               'Thai': 'th', 'Devanagari': 'hi', 'Tamil': 'ta', 'Telugu': 'te'}
# Below this share of frequent words of any Latin language, the sample is likely another script.
SCRIPT_CHECK_SHARE = 0.05
# The English model reads a Latin script with a mean confidence above 90, and another script below 60.
SCRIPT_CHECK_CONF = 75
LANG_SAMPLE_PLACES = (0.3, 0.4, 0.5, 0.6, 0.7)
WORD_RE = re.compile(r'[^\W\d_]+')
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


def sample_text(plugin_path, tess, pdf_path, lang_code, numbers, log, variant='fast', with_conf=False):
    # Returns the OCR text of a few pages, so that the plugin can compare it with the text layer before a full OCR run.
    from calibre.ebooks.metadata.pdf import get_tools
    lang = tess_lang(lang_code)
    tessdata = tessdata_dir(plugin_path, tess, lang, log, variant)
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_sample_') as tmp:
        tessdata = work_copy(tmp, pdf_path, tessdata, lang)
        sizes = page_sizes(tmp, max(numbers))

        def read(n):
            lines, confs = {}, []
            for word in parse_words(_crop_tsv(get_tools()[1], tess, tessdata, lang, n, tmp, page_dpi(sizes.get(n)), f's{n}', None, 3)):
                lines.setdefault(word[6], []).append(word[5])
                confs.append(word[4])
            return '\n'.join(' '.join(line) for line in lines.values()), confs

        with ThreadPoolExecutor(min(len(numbers), MAX_WORKERS)) as ex:
            found = list(ex.map(read, numbers))
    # With the confidences, each page gives its text and its mean confidence, so that a caller can leave out a page of marks.
    return [(text, sum(confs) / len(confs) if confs else 0.0) for text, confs in found] if with_conf else [text for text, _ in found]


def detect_language(plugin_path, tess, pdf_path, log, variant='fast'):
    # Returns the language of a book without one from the OCR of a few pages, or None, which keeps the English model.
    from calibre_plugins.pdf_ocr import language, report
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_lang_') as tmp:
        conversion_cache.place_pdf(pdf_path, tmp)
        count = page_count(tmp)
        # Pages across the middle of the book avoid the title pages, and one blank or turned page does not decide.
        numbers = sorted({min(count, max(1, round(count * f))) for f in LANG_SAMPLE_PLACES})
        # The English model reads the letters of most Latin languages without their marks, and the frequent words need no marks.
        found = sample_text(plugin_path, tess, pdf_path, 'en', numbers, log, variant, with_conf=True)
        # A turned page or a page of handwriting gives marks with a low confidence, which are not words of any language.
        code, share = language.guess('\n'.join(text for text, c in found if c >= UNREADABLE_CONF))
        conf = max((c for text, c in found if text.strip()), default=0.0)
        script = None
        # The English model reads another script as Latin marks with a low confidence, and some of them look like frequent words.
        if code is None and (share < SCRIPT_CHECK_SHARE or conf < SCRIPT_CHECK_CONF):
            from calibre.ebooks.metadata.pdf import get_tools
            # The page with the most marks shows the script best, and a blank page gives OSD nothing.
            fullest = max(range(len(found)), key=lambda i: len(found[i][0]))
            image = render(get_tools()[1], numbers[fullest], tmp, 'script')
            folder = tessdata_dir(plugin_path, tess, 'osd', log, variant)
            folder = work_copy(tmp, pdf_path, folder, 'osd')
            _, _, script, conf = osd(tess, folder, image, tmp)
            if script == 'Cyrillic':
                code = language.guess('\n'.join(sample_text(plugin_path, tess, pdf_path, 'ru', numbers, log, variant)), language.CYRILLIC)[0] or 'ru'
            else:
                code = SCRIPT_LANG.get(script)
    text = f"{code or 'none'} from {'the script ' + script if script else 'the frequent words'} of pages {', '.join(str(report.pdf_page(n)) for n in numbers)}"
    log.info(f'PDF OCR: the book has no language, so the plugin found one: {text}')
    report.note('language found', text)
    report.check(language.found_text(code, ocr=True), key='language')
    return code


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
    median = _median([line[3] for _, (_, _, lines) in pages for line in lines])
    # The open quotes go from page to page, because a quote can close on the next page.
    footers, quotes, replace, junk = _footers(pages), {'„': 0, '“': 0}, {}, set()
    for number, (_, _, lines) in pages:
        if not lines:
            continue
        kept = _mark_lines(lines, median)
        junk.update(id(line) for line in lines if not any(line is k for k in kept))
        ordered = sorted(kept, key=lambda line: line[1])
        for old, new in zip(ordered, _strip_marks(ordered, _note_marks(ordered, median, number in footers), quotes)):
            replace[id(old)] = new
    return replace, junk


def ocr_model(plugin_path, tess, pdf_path, lang_code, log, use_layer=False, variant='fast', picture_dir=None, numbers=None):
    # Returns the book model of all or only these pages; its pictures go to picture_dir, and with no folder the book gets no pictures.
    pictures = picture_dir is not None
    # The caller of some pages decides which of them stay in the book, so only a whole book gives the user a list to check.
    whole = numbers is None
    from calibre.ebooks.metadata.pdf import get_tools
    lang = tess_lang(lang_code)
    tessdata = tessdata_dir(plugin_path, tess, lang, log, variant)
    # calibre can run more than one conversion at a time, so one conversion uses at most MAX_WORKERS processors.
    workers = max(1, min(MAX_WORKERS, (os.cpu_count() or 2) - 1))
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_tess_') as tmp:
        tessdata = work_copy(tmp, pdf_path, tessdata, lang)
        total = page_count(tmp)
        numbers = list(range(1, total + 1)) if whole else numbers
        count = len(numbers)
        log.info(f'PDF OCR: Tesseract ({lang}) reads {count} pages with {workers} parallel runs')
        sizes = page_sizes(tmp, total)
        dpis = {n: page_dpi(sizes.get(n)) for n in numbers}
        low = [n for n, d in dpis.items() if d < DPI]
        if low:
            log.warn(f"PDF OCR: {len(low)} pages are very large, so they render at less than {DPI} DPI: "
                     + ', '.join(map(str, low[:10])) + ('…' if len(low) > 10 else ''))
        osd_lock, osd = threading.Lock(), {}

        def osd_dir():
            # Only a page that Tesseract cannot read needs the osd model, so the first such page downloads it.
            with osd_lock:
                if 'dir' not in osd:
                    try:
                        folder = tessdata_dir(plugin_path, tess, 'osd', log, variant)
                        if folder:
                            os.makedirs(os.path.join(tmp, 'osd'))
                            shutil.copyfile(os.path.join(folder, 'osd.traineddata'), os.path.join(tmp, 'osd', 'osd.traineddata'))
                        osd['dir'] = folder and 'osd'
                    except Exception as e:
                        # Without the model, an unreadable page stays a picture, which is still better than its marks.
                        log.warn(f'PDF OCR: no Tesseract osd model, so the plugin cannot turn the pages: {e}')
                        osd['dir'] = False
                return osd['dir']

        jobs = [(get_tools()[1], tess, tessdata, lang, n, tmp, dpis[n], pictures, osd_dir) for n in numbers]
        ocr_cache.counts.update(hit=0, miss=0)
        ocr_cache.off.clear()
        PICTURE_ERRORS.clear()
        TABLE_ERRORS.clear()
        STYLE_ERRORS.clear()
        pages, failed, recovered, placed, removed, captioned = [], [], 0, {}, 0, {}
        # The tables by picture name as (rows, ruled), and the captions by picture name, for the book model.
        tables, captions = {}, {}
        states = {}
        started = time.monotonic()
        with ThreadPoolExecutor(workers) as ex:
            futures = [ex.submit(ocr_page, job) for job in jobs]
            for k, n in enumerate(numbers):
                try:
                    number, page, found, cut, marks, tabs, state = futures[k].result()
                except Exception as e:
                    # One bad page must not discard the OCR text of all other pages.
                    log.error(f'PDF OCR: Tesseract failed on page {n}: {e}')
                    failed.append(n)
                    continue
                finally:
                    # A finished future keeps its result, so the list lets it go and the pictures do not stay in memory.
                    futures[k] = None
                pages.append((number, page))
                if state:
                    states.setdefault(state.split()[0], []).append(number)
                recovered += found
                removed += marks
                for i, (x, y, w, h, data, caption, area) in enumerate(cut, 1):
                    name = f'ocr-picture-{number}-{i}.jpg'
                    try:
                        with open(os.path.join(picture_dir, name), 'wb') as f:
                            f.write(data)
                    except OSError as e:
                        # The text of the page is in the book, and only this picture is not.
                        log.warn(f'PDF OCR: could not save a picture of page {number}: {e}')
                        if caption:
                            # The caption is no longer an OCR line, so it goes back as a line under the picture.
                            lh = _median([line[3] for line in page[2]], 1)
                            page[2].append((area[0], area[1] + area[3] - lh, area[2], lh, caption))
                            page[2].sort(key=lambda line: (line[1], line[0]))
                        continue
                    placed.setdefault(number, []).append((x, y, w, h, name))
                    if caption:
                        captions[name] = caption
                        # The text layer must not give the caption a second time where it is no longer an OCR line.
                        captioned.setdefault(number, []).append((*area, name))
                for i, (x, y, w, h, rows, ruled) in enumerate(tabs, 1):
                    # The name only identifies the table in the model, because the book shows the table as HTML without a file.
                    name = f'ocr-table-{number}-{i}.jpg'
                    tables[name] = (rows, ruled)
                    placed.setdefault(number, []).append((x, y, w, h, name))
                if tabs and number in placed:
                    # calibre puts each picture before the first text below its top, so the pictures of a page go from top to bottom.
                    placed[number].sort(key=lambda p: (p[1], p[0]))
                del cut, tabs
        seconds = time.monotonic() - started
        if ocr_cache.counts['hit']:
            log.info(f"PDF OCR: {ocr_cache.counts['hit']} of {sum(ocr_cache.counts.values())} Tesseract runs came from the OCR cache "
                     f"({ocr_cache.folder()}); set {ocr_cache.ENV_SWITCH}=0 to read all pages again")
        elif ocr_cache.off and ocr_cache.enabled():
            log.info(f"PDF OCR: no OCR cache for this conversion: {ocr_cache.off['reason']}")
        # The limit applies after the OCR, so that a large cache does not delay the first page.
        ocr_cache.trim()
        if TABLE_ERRORS:
            log.warn(f'PDF OCR: the table search failed on {len(TABLE_ERRORS)} pages, so their tables stay text: {TABLE_ERRORS[0]}')
        if PICTURE_ERRORS:
            log.warn(f'PDF OCR: the picture search failed on {len(PICTURE_ERRORS)} pages, so they use the blocks of Tesseract: '
                     f'{PICTURE_ERRORS[0]}')
        layer = text_layer_lines(pdf_path, tmp) if use_layer else {}
        # The text layer of a turned page has the coordinates of the page as it is in the PDF.
        for number in states.get('turned', []):
            layer.pop(number, None)
    from calibre_plugins.pdf_ocr import report
    report.note('Tesseract pages', f"{count} pages with {workers} parallel runs, {seconds:.1f} s "
                f"({seconds / max(1, count):.1f} s per page), failed: {', '.join(map(str, failed)) or 'none'}")
    report.note('Tesseract lost lines', f'{recovered} read again from the gaps they left')
    checks = {'turned': ('was upside down or on its side; the plugin turned it, so make sure that its text, pictures and tables are in the correct order',
                         'were upside down or on their side; the plugin turned them, so make sure that their text, pictures and tables are in the correct order'),
              'picture': ('is not text, for example handwriting or a map, so the book shows it as a picture', 'are not text, for example handwriting or a map, so the book shows them as pictures'),
              'unreadable': ('is not text, and the book has the marks that OCR read, because the conversion makes no pictures', 'are not text, and the book has the marks that OCR read, because the conversion makes no pictures')}
    for state, text in (('turned', 'turned upright'), ('picture', 'not text, so they stay as pictures'),
                        ('unreadable', 'not text, but the book has no pictures, so they keep the OCR marks')):
        if states.get(state):
            numbers = ', '.join(str(report.pdf_page(n)) for n in sorted(states[state]))
            log.info(f'PDF OCR: {len(states[state])} pages {text}: {numbers}')
            report.note(f'Tesseract pages {state}', numbers)
            many = len(states[state]) > 1
            if whole:
                report.check(f"PDF page{'s' if many else ''} {numbers} {checks[state][many]}.")
    report.note('Tesseract tables', f'{len(tables)} found')
    if pictures:
        pages_with = sum(1 for items in placed.values() if any(name not in tables for *_, name in items))
        report.note('Tesseract pictures', f'{sum(map(len, placed.values())) - len(tables)} cut from {pages_with} pages, '
                    f'{removed} lines of marks in them removed')
    pages, added = fill_from_text_layer(pages, layer, {n: placed.get(n, []) + captioned.get(n, []) for n in set(placed) | set(captioned)})
    caps, changed = _drop_cap_words(pages)
    report.note('Tesseract drop caps', f'{caps} large first letters read, {changed} of them changed to make a word of the book')
    # The model marks the heads again later, but the style and the footnote mark statistics must not count them.
    numbered, heads, feet, _ = numbered_lines(pages, dpis)
    report.note('Tesseract running heads', f'{heads} heads and {feet} page numbers with the printed page number')
    skip = {id(line) for line in numbered}
    text_pages = [(number, (width, height, [line for line in lines if id(line) not in skip])) for number, (width, height, lines) in pages]
    try:
        found = font_style.decide(text_pages, BODY_MIN, BODY_MAX)
        report.note('Tesseract styles', f"{found['b']} bold and {found['i']} italic words")
    except Exception as e:
        # The words keep their text without styles, which is the same book as before this step.
        STYLE_ERRORS.append(f'{type(e).__name__}: {e}')
    if STYLE_ERRORS:
        log.warn(f'PDF OCR: the bold and italic search failed {len(STYLE_ERRORS)} times, so those words have no style: {STYLE_ERRORS[0]}')
    if any(lines for _, _, lines in layer.values()):
        report.note('text layer lines', f'{added} added where Tesseract found no line')
    if failed and len(failed) == count:
        raise ValueError(f'PDF OCR: Tesseract failed on all {count} pages, see the log for the errors.')
    if failed:
        log.warn(f"PDF OCR: Tesseract failed on {len(failed)} of {count} pages: {', '.join(map(str, failed))}")
        report.check(f"Tesseract failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in failed)}, so their text is not in the book.")
    replace, junk = _clean_lines(text_pages)
    # The styles are on the line objects, so the model has them too, and the model finds the running heads itself.
    model = book_model.build(lang_code, pages, dpis, states, placed, captions, tables, replace, junk, os.path.getsize(pdf_path))
    return model
