# The invisible text layer of OCR programs: workarounds for calibre 9.19 and older, and the OCR text check for autocorrect.

import contextlib
import os
import re
import subprocess
import tempfile
import time

# Only inline tags can be between the parts of a split word; a block tag shows a new heading, paragraph or item.
TAGS = r'((?:\s*</?(?:span|a|b|i|u|em|strong|font|small|sub|sup)\b[^>]*>)*)'
SOFT_SPLIT_RE = re.compile(r'(?<![^\W\d_])([^\W\d_]+)' + TAGS + '\u00ad' + TAGS + r'\s*' + TAGS + r'([^\W\d_]+)')
# calibre 9.19 ends a paragraph after a line with a soft hyphen, though the word continues in the next paragraph.
SOFT_PARA_SPLIT_RE = re.compile(r'(?<![^\W\d_])([^\W\d_]+)' + TAGS + '\u00ad' + TAGS + r'\s*</p>\s*<p\b([^>]*)>' + TAGS + r'([^\W\d_]+)')
HYPHEN_SPACE_SPLIT_RE = re.compile(r'(?<![^\W\d_])([^\W\d_]+)' + TAGS + '-' + TAGS + r'[ \t]+' + TAGS + r'([^\W\d_]+)')
TEXT_RE = re.compile(rb'<text[^>]*>(.*?)</text>', re.S)
# A searchable PDF has invisible text on most pages; visible page numbers or stamps are a small part of its text.
SEARCHABLE_MIN_PAGES = 0.5
SEARCHABLE_MAX_VISIBLE = 0.1
# Images of a scanned page with OCR text cover about the whole page, whatever program made the PDF.
SCAN_MIN_AREA = 0.85
SCAN_SAMPLE_PAGES = 10
SCAN_MIN_LETTERS = 50


# The spaces of the line break are in the tag groups, so a join keeps only the tags.
def _tags(*groups):
    return ''.join(re.sub(r'\s+(?=<)', '', g) for g in groups)


_has_fix = False
# The report must not name a source of italics for a PDF in which calibre found no invisible text.
hidden_pages = 0
# The numbers of these pages, from 1, because only their page scans hold pictures that calibre leaves out.
hidden_page_numbers = frozenset()


def calibre_has_fix(log=None):
    # calibre after 9.19 finds the pages with invisible text itself, with find_ocr_pages and a function of its podofo.
    global _has_fix
    if _has_fix:
        return True
    try:
        from calibre.ebooks.pdf import pdftohtml
        if not hasattr(pdftohtml, 'find_ocr_pages'):
            return False
        # The Python code can be newer than the binaries (CALIBRE_DEVELOP_FROM), and then find_ocr_pages finds nothing.
        from calibre.utils.podofo import get_podofo
        # A failure is not kept, because one error must not turn on the old workarounds for the whole session.
        _has_fix = hasattr(get_podofo().PDFDoc, 'page_content_stats')
    except Exception as e:
        if log is not None:
            log.warn(f'PDF OCR: could not check for the searchable PDF support of calibre, so the plugin uses its own: {e}')
    return _has_fix


def calibre_handles(pdf_path, engine, log):
    global hidden_pages, hidden_page_numbers
    hidden_pages, hidden_page_numbers = 0, frozenset()
    # Only the calibre engine of a newer calibre leaves out the page scans; the pdftohtml engine still extracts them.
    if engine != 'calibre' or not calibre_has_fix(log):
        return False
    from calibre.ebooks.pdf.pdftohtml import find_ocr_pages
    ocr_pages = find_ocr_pages(pdf_path)
    hidden_page_numbers = ocr_pages.hidden_text if ocr_pages is not None else frozenset()
    hidden_pages = len(hidden_page_numbers)
    # calibre gives no -hidden when podofo cannot read the PDF, so then the workaround of the plugin stays.
    if ocr_pages is None:
        log.warn('PDF OCR: calibre could not read the PDF to find invisible text, so the plugin uses its own workaround')
        return False
    return True


_stats_cache = {}


def text_stats(pdf_path, hidden):
    # Each probe reads the whole PDF, and one conversion asks for the same probe more than once.
    try:
        key = (pdf_path, hidden, os.path.getsize(pdf_path), os.path.getmtime(pdf_path))
    except OSError:
        return _text_stats(pdf_path, hidden)
    if key not in _stats_cache:
        _stats_cache[key] = _text_stats(pdf_path, hidden)
    return _stats_cache[key]


def _text_stats(pdf_path, hidden):
    # Returns (pages, pages with text, letters of text); the probe extracts no images, so it is fast.
    import shutil
    from calibre.constants import isbsd
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML, popen
    cmd = [PDFTOHTML, '-enc', 'UTF-8', '-xml', '-i', '-q', '-nodrm', 'src.pdf', 'probe.xml']
    if isbsd:
        cmd.remove('-nodrm')
    if hidden:
        cmd.insert(1, '-hidden')
    with tempfile.TemporaryDirectory() as tdir:
        # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
        try:
            shutil.copyfile(pdf_path, os.path.join(tdir, 'src.pdf'))
            p = popen(cmd, cwd=tdir, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE)
            from calibre_plugins.pdf_ocr.repair.word_repair import wait
            from calibre_plugins.pdf_ocr.engines.tesseract.common import TOOL_TIMEOUT
            if wait(p, TOOL_TIMEOUT) != 0:
                return None
            with open(os.path.join(tdir, 'probe.xml'), 'rb') as f:
                raw = f.read()
        except OSError:
            return None
    pages = re.split(rb'<page\b', raw)[1:]
    letters = [sum(len(re.sub(rb'<[^>]*>|\s', b'', t)) for t in TEXT_RE.findall(page)) for page in pages]
    return len(pages), sum(1 for n in letters if n), sum(letters)


def is_searchable(pdf_path):
    from concurrent.futures import ThreadPoolExecutor
    # The two probes are separate processes, so they run at the same time.
    with ThreadPoolExecutor(2) as ex:
        hidden, visible = ex.map(lambda h: text_stats(pdf_path, h), (True, False))
    if not hidden or not hidden[2] or hidden[1] < SEARCHABLE_MIN_PAGES * hidden[0]:
        return False
    return visible is not None and visible[2] < SEARCHABLE_MAX_VISIBLE * hidden[2]


def page_content_stats(pdf_path, log=None):
    # calibre 9.20 and newer read the text and the image area of each page with podofo, which decodes no images.
    if not calibre_has_fix():
        return None
    try:
        from calibre.utils.podofo import get_page_content_stats
        return get_page_content_stats(pdf_path)
    except Exception as e:
        # Then pdftohtml does the slow check, and the log must give the reason.
        if log is not None:
            log.warn(f'PDF OCR: could not read the PDF with podofo, so the OCR text check uses pdftohtml: {e}')
        return None


def is_ocr_text_layer(pdf_path, log=None):
    # True when images cover most sample pages with text: the text layer is then OCR text of scans.
    stats = page_content_stats(pdf_path, log)
    first = max(0, len(stats) // 2 - SCAN_SAMPLE_PAGES // 2 - 1) if stats else 0
    window = stats[first:first + SCAN_SAMPLE_PAGES] if stats else []
    # A page that podofo cannot read leaves the decision to pdftohtml.
    if stats is not None and None not in window:
        sample = [s for s in window if s[0] + s[1] >= SCAN_MIN_LETTERS]
        # podofo adds the areas of all images, so only invisible text shows a scan; several photos can also cover a page.
        scans = sum(1 for s in sample if s[2] >= SCAN_MIN_AREA and s[1] > s[0])
        unclear = any(s[2] >= SCAN_MIN_AREA and s[1] <= s[0] for s in sample)
        if not unclear:
            return bool(sample) and scans * 2 >= len(sample)
    import shutil
    from calibre.constants import isbsd
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML, popen
    stats = text_stats(pdf_path, True)
    if not stats or not stats[0]:
        return False
    # Pages from the middle of the book avoid the cover and the title pages; only these pages give their images.
    first = max(1, stats[0] // 2 - SCAN_SAMPLE_PAGES // 2)
    last = min(stats[0], first + SCAN_SAMPLE_PAGES - 1)
    cmd = [PDFTOHTML, '-hidden', '-enc', 'UTF-8', '-xml', '-q', '-nodrm']
    if isbsd:
        cmd.remove('-nodrm')
    from concurrent.futures import ThreadPoolExecutor
    from calibre_plugins.pdf_ocr.repair.word_repair import wait
    from calibre_plugins.pdf_ocr.engines.tesseract.common import MAX_WORKERS, TOOL_TIMEOUT
    deadline = time.monotonic() + TOOL_TIMEOUT

    def sample_page(number):
        # A page that pdftohtml cannot read gives no XML, and the other sample pages still decide.
        try:
            p = popen(cmd + ['-f', str(number), '-l', str(number), 'src.pdf', f's{number}.xml'], cwd=tdir,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE)
            if wait(p, max(1, deadline - time.monotonic())) != 0:
                return b''
            with open(os.path.join(tdir, f's{number}.xml'), 'rb') as f:
                return f.read()
        except OSError:
            return b''

    with tempfile.TemporaryDirectory() as tdir:
        try:
            shutil.copyfile(pdf_path, os.path.join(tdir, 'src.pdf'))
        except OSError:
            return False
        # pdftohtml writes each page scan as a PNG file, which is slow, so the sample pages run in parallel processes.
        workers = max(1, min(MAX_WORKERS, (os.cpu_count() or 2) - 1))
        with ThreadPoolExecutor(workers) as ex:
            raw = b''.join(ex.map(sample_page, range(first, last + 1)))
    text_pages = scans = 0
    for page in re.finditer(rb'<page\b[^>]*height="(\d+)" width="(\d+)"[^>]*>(.*?)</page>', raw, re.S):
        if sum(len(re.sub(rb'<[^>]*>|\s', b'', t)) for t in TEXT_RE.findall(page.group(3))) < SCAN_MIN_LETTERS:
            continue
        text_pages += 1
        area = int(page.group(1)) * int(page.group(2))
        images = re.findall(rb'<image\b[^>]*width="(\d+)" height="(\d+)"', page.group(3))
        if area and any(int(w) * int(h) >= SCAN_MIN_AREA * area for w, h in images):
            scans += 1
    return bool(text_pages) and scans * 2 >= text_pages


@contextlib.contextmanager
def searchable_pdf(pdf_path, keep_illustrations, log, handled=False, searchable=None, pictures=False):
    # Yields (searchable, remove_scans): remove_scans is True when the page scans must go from the book.
    if handled:
        # calibre uses the invisible text itself and does not extract the page scans, so the option has no effect.
        if keep_illustrations:
            log.info('PDF OCR: this calibre converts searchable PDFs itself, without page scans, so "Keep '
                     'illustrations" has no effect')
        yield False, False
        return
    if searchable is None:
        searchable = is_searchable(pdf_path)
    extra = []
    if searchable:
        # Without -hidden, pdftohtml leaves out invisible text; calibre's own fix adds it only with no visible text at all.
        extra.append('-hidden')
        if not keep_illustrations:
            # Each page is one scanned image, and its extraction takes most of the conversion time.
            extra.append('-i')
            if pictures:
                log.info('PDF OCR: a searchable PDF, so pdftohtml skips the page scans, and the plugin cuts the '
                         'pictures from the page images.')
            else:
                log.warn('PDF OCR: a searchable PDF, so the book has no images: illustrations are part of the '
                         'page scans. To keep them, turn on "Keep illustrations of searchable PDFs".')
        log.info(f"PDF OCR: a searchable PDF, keep illustrations: {keep_illustrations}, pdftohtml gets {' '.join(extra) or 'nothing extra'}")
        from calibre_plugins.pdf_ocr import report
        report.note('searchable PDF workaround', f"keep illustrations {keep_illustrations}, pdftohtml gets {' '.join(extra) or 'nothing extra'}")
    if not extra:
        yield searchable, searchable and keep_illustrations
        return
    from calibre.ebooks.pdf import pdftohtml
    original = pdftohtml.popen

    def popen(cmd, **kw):
        if cmd and os.path.basename(cmd[0]).lower().startswith('pdftohtml'):
            cmd = [cmd[0]] + [x for x in extra if x not in cmd] + list(cmd[1:])
        return original(cmd, **kw)

    pdftohtml.popen = popen
    try:
        yield searchable, searchable and keep_illustrations
    finally:
        pdftohtml.popen = original


def remove_page_scans(folder, log):
    # pdftohtml's index.xml has the size of each image, so an image that covers its page can go from the book.
    xml = os.path.join(folder, 'index.xml')
    if not os.path.exists(xml):
        log.warn('PDF OCR: "Remove" for page scans works only with the calibre PDF engine, so the page scans stay')
        return
    try:
        from lxml import etree
        root = etree.parse(xml).getroot()
    except Exception as e:
        log.warn(f'PDF OCR: could not read index.xml to find page scans: {e}')
        return
    scans = set()
    for page in root.iter('page'):
        pw, ph = float(page.get('width', 0)), float(page.get('height', 0))
        for img in page.iter('image'):
            if pw and ph and float(img.get('width', 0)) >= 0.9 * pw and float(img.get('height', 0)) >= 0.9 * ph:
                scans.add(os.path.basename(img.get('src', '')))
    path = os.path.join(folder, 'index.html')
    if not scans or not os.path.exists(path):
        return
    with open(path, encoding='utf-8') as f:
        html = f.read()
    removed = [0]

    def drop(m):
        if os.path.basename(m.group(1)) in scans:
            removed[0] += 1
            return ''
        return m.group(0)

    html = re.sub(r'<img\s[^>]*?src="([^"]+)"[^>]*>', drop, html)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    log.info(f'PDF OCR: removed {removed[0]} page scans from the book, other images stay')


def repair_html(path, lang_code, searchable, use_dictionary, log, handled=False, download=True):
    # OCR programs end lines with a soft hyphen or with spaces after the hyphen, which calibre leaves as broken words.
    if handled or not os.path.exists(path):
        return
    with open(path, encoding='utf-8') as f:
        html = f.read()
    # A soft hyphen is only a place to break a word, so its join is safe in any PDF; a hyphen needs a dictionary.
    use_dictionary = use_dictionary and searchable
    if '\u00ad' not in html and not (use_dictionary and HYPHEN_SPACE_SPLIT_RE.search(html)):
        from calibre_plugins.pdf_ocr import report
        report.note('split word repair', 'nothing to join')
        return
    fixer = None
    if use_dictionary:
        try:
            from calibre_plugins.pdf_ocr.repair.spelling import SpellFixer, WORD_RE, find_dictionary
            texts = re.split(r'<[^>]*>', html)
            d = find_dictionary(lang_code, [w for t in texts for w in WORD_RE.findall(t)], log, download)
            if d is not None:
                fixer = SpellFixer(d, log)
                fixer.count_words(texts)
        except Exception as e:
            log.warn(f'PDF OCR: no spelling dictionary to decide split words: {e}')
    counts = {'soft': 0, 'hyphen': 0}

    def join_soft(m):
        # A capital letter after the break shows a compound, such as Baden-Württemberg, not a split word.
        if m.group(5)[:1].isupper():
            return m.group(0)
        counts['soft'] += 1
        return m.group(1) + _tags(m.group(2), m.group(3), m.group(4)) + m.group(5)

    def join_soft_para(m):
        # The join keeps the attributes of the first paragraph only, so a second paragraph with attributes stays.
        if m.group(4).strip() or m.group(6)[:1].isupper():
            return m.group(0)
        counts['soft'] += 1
        return m.group(1) + _tags(m.group(2), m.group(3), m.group(5)) + m.group(6)

    def join_hyphen(m):
        a, b = m.group(1), m.group(5)
        if not b[:1].islower():
            return m.group(0)
        # As in calibre's reflow, the document or the dictionary must know the joined word; a compound stays.
        joined, hyphenated = fixer.doc_counts.get((a + b).lower(), 0), fixer.doc_counts.get(f'{a}-{b}'.lower(), 0)
        if joined or hyphenated:
            if joined <= hyphenated:
                return m.group(0)
        elif fixer.recognized(a) and fixer.recognized(b) or fixer._valid(a + b) is None:
            return m.group(0)
        counts['hyphen'] += 1
        return a + _tags(m.group(2), m.group(3), m.group(4)) + b

    try:
        fixed = html
        # A match takes the start of the next paragraph, so a word split over three lines needs a second pass.
        for _ in range(5):
            joined = SOFT_PARA_SPLIT_RE.sub(join_soft_para, fixed)
            if joined == fixed:
                break
            fixed = joined
        fixed = SOFT_SPLIT_RE.sub(join_soft, fixed)
        if fixer is not None:
            fixed = HYPHEN_SPACE_SPLIT_RE.sub(join_hyphen, fixed)
    except Exception as e:
        # A bug in the repair must not cost the book that calibre gave.
        log.warn(f'PDF OCR: text layer repair failed, so the text stays as calibre gave it: {e}')
        return
    with open(path, 'w', encoding='utf-8') as f:
        f.write(fixed)
    from calibre_plugins.pdf_ocr import report
    report.note('split word repair', f"{counts['soft']} soft hyphen and {counts['hyphen']} hyphen joins, dictionary: "
                f"{fixer.name if fixer is not None else 'none'}")
    log.info(f"PDF OCR: text layer repair: {counts['soft']} words with a soft hyphen and "
             f"{counts['hyphen']} words with a hyphen and a space joined")
