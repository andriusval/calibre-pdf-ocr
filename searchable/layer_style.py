# Italics and whole lines for the invisible OCR text of calibre 9.20, which takes this text from pdftotext without styles.

import contextlib
import os
import subprocess
from bisect import bisect_left, bisect_right
from collections import namedtuple

# calibre also puts pages that are at most this many pages apart into one run of pdftohtml.
MAX_PAGE_GAP = 10
# The parts of one line can have a different bottom, but a large initial letter must not go into the second line.
ROW_TOLERANCE = 0.3
# In a justified line, the text of most other rows crosses the wide spaces, but it does not cross a column gutter.
JOIN_MIN_CROSSINGS = 0.5
STYLES_XML = 'ocr-text-styles.xml'

StyleRun = namedtuple('StyleRun', 'top bottom left right italic bold')
Word = namedtuple('Word', 'left top right bottom text')


def needed():
    # A calibre with the fix of calibre PR 3532 gives styles to set_text_from_pdftotext, so its arguments are no longer three.
    try:
        from calibre.ebooks.pdf import pdftohtml
        # inspect.signature() reads the annotations, which fail in Python 3.14 for this calibre module.
        return hasattr(pdftohtml, 'convert_ocr_pages') and pdftohtml.set_text_from_pdftotext.__code__.co_argcount == 3
    except Exception:
        return False


class State:
    # The report must tell what the plugin did, not only that it was ready to do it.

    def __init__(self):
        self.pages = self.styled_pages = 0


@contextlib.contextmanager
def patched(log, handled):
    # Yields a State when the conversion can get the italics and the whole lines of this module, else None.
    if not handled or not needed():
        yield None
        return
    from calibre.ebooks.pdf import pdftohtml
    original = pdftohtml.convert_ocr_pages
    state = State()

    def convert_ocr_pages(pdf_path, index, ocr_pages, run):
        styles = None
        plain = pdftohtml.set_text_from_pdftotext

        def set_text_from_pdftotext(page, text_page, fonts):
            nonlocal styles
            if styles is None:
                # calibre calls this only after its pdftotext worked, so a failed pdftotext costs no pdftohtml run.
                styles = page_styles(pdf_path, ocr_pages.hidden_text, log)
            page_style = styles.get(int(page.get('number')))
            try:
                set_text(page, text_page, fonts, page_style or PageStyles([]))
            except Exception as e:
                # calibre's own text of the page is better than a failed conversion.
                log.warn(f'PDF OCR: could not join the lines of page {page.get("number")}: {e}')
                plain(page, text_page, fonts)
                return
            state.pages += 1
            state.styled_pages += page_style is not None

        pdftohtml.set_text_from_pdftotext = set_text_from_pdftotext
        try:
            return original(pdf_path, index, ocr_pages, run)
        finally:
            pdftohtml.set_text_from_pdftotext = plain

    pdftohtml.convert_ocr_pages = convert_ocr_pages
    try:
        yield state
    finally:
        pdftohtml.convert_ocr_pages = original


def page_styles(pdf_path, pages, log):
    # pdftotext gives no font, so the italics come from pdftohtml, which decodes all images and is slow for JPEG 2000.
    from calibre.constants import isbsd
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML, page_ranges, popen
    from calibre.utils.cleantext import clean_ascii_chars
    from calibre.utils.xml_parse import safe_xml_fromstring
    from calibre_plugins.pdf_ocr.engines.tesseract.common import TOOL_TIMEOUT
    ans = {}
    try:
        for first, last in page_ranges(pages, MAX_PAGE_GAP):
            # These are the options of calibre's own run, so that the positions agree with its output.
            cmd = [PDFTOHTML, '-enc', 'UTF-8', '-noframes', '-p', '-nomerge', '-nodrm', '-xml', '-hidden', '-i',
                   '-f', str(first), '-l', str(last), pdf_path, STYLES_XML]
            if isbsd:
                cmd.remove('-nodrm')
            p = popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.PIPE)
            try:
                err = p.communicate(timeout=TOOL_TIMEOUT)[1]
            except subprocess.TimeoutExpired:
                # A damaged PDF can make pdftohtml run without end, and the text without italics is still correct.
                p.kill()
                p.communicate()
                raise RuntimeError(f'pdftohtml took more than {TOOL_TIMEOUT} s')
            if p.returncode != 0:
                raise RuntimeError(f"pdftohtml failed with code {p.returncode}: {err.decode('utf-8', 'replace').strip()}")
            with open(STYLES_XML, 'rb') as f:
                root = safe_xml_fromstring(clean_ascii_chars(f.read()))
            for page in root.iterchildren('page'):
                ans[int(page.get('number'))] = PageStyles(style_runs(page))
    except Exception as e:
        log.warn(f'PDF OCR: could not find the italics of the invisible text: {e}')
        return {}
    finally:
        if os.path.exists(STYLES_XML):
            os.remove(STYLES_XML)
    return ans


def style_parts(elem, italic, bold, parts):
    # A <text> element of pdftohtml can have <i> and <b> inside, also nested, so the walk is recursive.
    italic = italic or elem.tag == 'i'
    bold = bold or elem.tag == 'b'
    if elem.text:
        parts.append((elem.text, italic, bold))
    for child in elem:
        style_parts(child, italic, bold, parts)
        if child.tail:
            parts.append((child.tail, italic, bold))


def style_runs(page):
    # pdftohtml gives no position for a part of a <text> element, so its width is a share by the number of characters.
    from calibre.ebooks.pdf.pdftohtml import coordinate
    ans = []
    for text in page.iterchildren('text'):
        top, left = coordinate(text, 'top'), coordinate(text, 'left')
        bottom, width = top + coordinate(text, 'height'), coordinate(text, 'width')
        parts = []
        style_parts(text, False, False, parts)
        total = sum(len(p[0]) for p in parts) or 1
        for part, italic, bold in parts:
            right = left + width * len(part) / total
            ans.append(StyleRun(top, bottom, left, right, italic, bold))
            left = right
    return ans


class PageStyles:
    # A sort of the runs by their top makes the search for the run of each word fast on a large page.

    def __init__(self, runs):
        self.runs = sorted(runs, key=lambda r: r.top)
        self.tops = [r.top for r in self.runs]
        self.max_height = max((r.bottom - r.top for r in self.runs), default=0)

    def style_at(self, x, y):
        for run in self.runs[bisect_left(self.tops, y - self.max_height):bisect_right(self.tops, y)]:
            if run.top <= y <= run.bottom and run.left <= x <= run.right:
                return run.italic, run.bold
        return False, False


def height(line):
    heights = sorted(w.bottom - w.top for w in line)
    return heights[len(heights) // 2]


def plain_line(line):
    # Rotated or right-to-left text keeps the words and lines of pdftotext, because a join by position would mix them.
    return (all(a.left <= b.left for a, b in zip(line, line[1:]))
            and max(w.bottom for w in line) - min(w.top for w in line) <= 2 * height(line))


def rows_of_lines(lines):
    # pdftotext splits a line at large gaps, so the lines at about the same height go into one row first.
    def bottom(line):
        return max(w.bottom for w in line)

    rows = []
    first_bottom = first_height = 0.0
    for line in sorted(lines, key=bottom):
        if rows and bottom(line) - first_bottom <= ROW_TOLERANCE * min(height(line), first_height):
            rows[-1].append(line)
        else:
            rows.append([line])
            first_bottom, first_height = bottom(line), height(line)
    for row in rows:
        row.sort(key=lambda line: line[0].left)
    return rows


def join_row(index, rows):
    # Only the rows with text on both sides of a gap show if it is a wide space or a column gutter.
    row = rows[index]

    def spans(r, x):
        return r[0][0].left < x < max(line[-1].right for line in r)

    def crosses(r, x):
        return any(line[0].left <= x <= line[-1].right for line in r)

    def crossed(x):
        spanning = [r for i, r in enumerate(rows) if i != index and spans(r, x)]
        return bool(spanning) and sum(1 for r in spanning if crosses(r, x)) >= JOIN_MIN_CROSSINGS * len(spanning)

    ans = [list(row[0])]
    for line in row[1:]:
        right = max(w.right for w in ans[-1])
        if line[0].left <= right or crossed((right + line[0].left) / 2):
            ans[-1].extend(line)
        else:
            ans.append(list(line))
    return ans


def set_text(page, text_page, fonts, styles):
    # The reflow makes each <text> element a paragraph, so each line of the page must be one element.
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML_ZOOM, coordinate, local_name
    lines = []
    for line in text_page.iter():
        if local_name(line) != 'line':
            continue
        words = [Word(coordinate(w, 'xMin'), coordinate(w, 'yMin'), coordinate(w, 'xMax'), coordinate(w, 'yMax'), (w.text or '').strip())
                 for w in line if local_name(w) == 'word' and (w.text or '').strip()]
        if words:
            lines.append(words)
    rows = rows_of_lines([line for line in lines if plain_line(line)])
    # All lines are ready before the page changes, so an error leaves the page as calibre made it.
    parts = [words for i in range(len(rows)) for words in join_row(i, rows)] + [line for line in lines if not plain_line(line)]
    for text in page.xpath('descendant::text'):
        parent = text.getparent()
        if parent is not None:
            parent.remove(text)
    for words in parts:
        add_text(page, words, fonts, styles, PDFTOHTML_ZOOM)


def add_text(page, words, fonts, styles, z):
    from lxml import etree
    # The height of the words gives the font size, because the height of the line includes the space between the lines.
    size = max(1, round(height(words) * z))
    left = min(w.left for w in words) * z
    text = etree.SubElement(page, 'text')
    text.set('top', str(round(max(w.bottom for w in words) * z - size)))
    text.set('left', str(round(left)))
    text.set('width', str(round(max(w.right for w in words) * z - left)))
    text.set('height', str(size))
    text.set('font', fonts.number((('color', '#000000'), ('family', 'OCRText'), ('size', str(size))), page))
    groups = []
    for w in words:
        style = styles.style_at((w.left + w.right) / 2 * z, (w.top + w.bottom) / 2 * z)
        if groups and groups[-1][0] == style:
            groups[-1][1].append(w.text)
        else:
            groups.append((style, [w.text]))
    last = None
    for i, ((italic, bold), group) in enumerate(groups):
        s = ' '.join(group) + (' ' if i < len(groups) - 1 else '')
        if not italic and not bold:
            if last is None:
                text.text = (text.text or '') + s
            else:
                last.tail = (last.tail or '') + s
            continue
        last = etree.SubElement(text, 'b' if bold else 'i')
        inner = etree.SubElement(last, 'i') if italic and bold else last
        inner.text = s
