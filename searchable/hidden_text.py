# The text layer checks of a PDF, and the repair of the words that calibre's reflow leaves split.

import os
import re
import subprocess
import tempfile
import time
from calibre_plugins.pdf_ocr import conversion_cache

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
    from calibre.constants import isbsd
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML, popen
    cmd = [PDFTOHTML, '-enc', 'UTF-8', '-xml', '-i', '-q', '-nodrm', 'src.pdf', 'probe.xml']
    if isbsd:
        cmd.remove('-nodrm')
    if hidden:
        # The book model of the text layer reads the same XML, so the two share one pdftohtml run.
        from calibre_plugins.pdf_ocr.page.common import hidden_xml
        try:
            return _counts(hidden_xml(pdf_path))
        except (OSError, RuntimeError):
            return None
    with tempfile.TemporaryDirectory() as tdir:
        # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
        try:
            conversion_cache.place_pdf(pdf_path, tdir)
            p = popen(cmd, cwd=tdir, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE)
            from calibre_plugins.pdf_ocr.repair.word_repair import wait
            from calibre_plugins.pdf_ocr.page.common import TOOL_TIMEOUT
            if wait(p, TOOL_TIMEOUT) != 0:
                return None
            with open(os.path.join(tdir, 'probe.xml'), 'rb') as f:
                raw = f.read()
        except OSError:
            return None
    return _counts(raw)


def _counts(raw):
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
    try:
        from calibre.utils.podofo import get_page_content_stats
    except ImportError:
        return None
    try:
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
    from calibre_plugins.pdf_ocr.page.common import TOOL_TIMEOUT, workers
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
            conversion_cache.place_pdf(pdf_path, tdir)
        except OSError:
            return False
        # pdftohtml writes each page scan as a PNG file, which is slow, so the sample pages run in parallel processes.
        with ThreadPoolExecutor(workers()) as ex:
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


class SplitWords:
    # Joins the words that a line end split; without a fixer, a word with a hyphen and a space stays.
    def __init__(self, fixer=None):
        self.fixer, self.soft, self.hyphen = fixer, 0, 0

    def join(self, html):
        # A match takes the start of the next paragraph, so a word split over three lines needs a second pass.
        for _ in range(5):
            joined = SOFT_PARA_SPLIT_RE.sub(self._soft_paragraph, html)
            if joined == html:
                break
            html = joined
        html = SOFT_SPLIT_RE.sub(self._soft, html)
        return HYPHEN_SPACE_SPLIT_RE.sub(self._hyphen, html) if self.fixer is not None else html

    def _soft(self, m):
        # A capital letter after the break shows a compound, such as Baden-Württemberg, not a split word.
        if m.group(5)[:1].isupper():
            return m.group(0)
        self.soft += 1
        return m.group(1) + _tags(m.group(2), m.group(3), m.group(4)) + m.group(5)

    def _soft_paragraph(self, m):
        # The join keeps the attributes of the first paragraph only, so a second paragraph with attributes stays.
        if m.group(4).strip() or m.group(6)[:1].isupper():
            return m.group(0)
        self.soft += 1
        return m.group(1) + _tags(m.group(2), m.group(3), m.group(5)) + m.group(6)

    def _hyphen(self, m):
        a, b, fixer = m.group(1), m.group(5), self.fixer
        if not b[:1].islower():
            return m.group(0)
        # As in calibre's reflow, the document or the dictionary must know the joined word; a compound stays.
        joined, hyphenated = fixer.doc_counts.get((a + b).lower(), 0), fixer.doc_counts.get(f'{a}-{b}'.lower(), 0)
        if joined or hyphenated:
            if joined <= hyphenated:
                return m.group(0)
        elif fixer.recognized(a) and fixer.recognized(b) or fixer.valid(a + b) is None:
            return m.group(0)
        self.hyphen += 1
        return a + _tags(m.group(2), m.group(3), m.group(4)) + b


def _fixer(html, lang_code, log):
    try:
        from calibre_plugins.pdf_ocr.repair.spelling import SpellFixer, WORD_RE, find_dictionary
        texts = re.split(r'<[^>]*>', html)
        d = find_dictionary(lang_code, [w for t in texts for w in WORD_RE.findall(t)], log)
        if d is None:
            return None
        fixer = SpellFixer(d)
        fixer.count_words(texts)
        return fixer
    except Exception as e:
        log.warn(f'PDF OCR: no spelling dictionary to decide split words: {e}')
        return None


def repair_html(path, lang_code, searchable, log, handled=False):
    # OCR programs leave words split at line ends, but calibre 9.20 joins them itself, and a second join could change a compound.
    if handled or not os.path.exists(path):
        return
    from calibre_plugins.pdf_ocr import report
    with open(path, encoding='utf-8') as f:
        html = f.read()
    # A soft hyphen is only a place to break a word, so its join is safe in any PDF; a hyphen needs a dictionary.
    if '\u00ad' not in html and not (searchable and HYPHEN_SPACE_SPLIT_RE.search(html)):
        report.note('split word repair', 'nothing to join')
        return
    words = SplitWords(_fixer(html, lang_code, log) if searchable else None)
    try:
        html = words.join(html)
    except Exception as e:
        # A bug in the repair must not cost the book that calibre gave.
        log.warn(f'PDF OCR: text layer repair failed, so the text stays as calibre gave it: {e}')
        return
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    text = f'{words.soft} soft hyphen and {words.hyphen} hyphen joins, dictionary: {words.fixer.name if words.fixer is not None else "none"}'
    report.note('split word repair', text)
    log.info(f'PDF OCR: text layer repair: {text}')
