# The values and the small helpers for the pages of a PDF, which the OCR engines, the book model and the text layer use.

import os
import re
import subprocess
import unicodedata

DPI = 300
# pdftohtml XML of the text layer route gives positions in points multiplied by 1.5.
XML_ZOOM = 1.5
# A damaged PDF can make a tool hang, so a page tool stops after PAGE_TIMEOUT and a whole-book tool after TOOL_TIMEOUT.
PAGE_TIMEOUT = 120
TOOL_TIMEOUT = 600
# A PDF can give a huge page size; above this many pixels, the page renders at a lower DPI.
MAX_PAGE_PIXELS = 60_000_000
MAX_WORKERS = 8
# Specks in an empty gap give boxes with one letter or none; a short reply such as "No." has two.
MIN_LOST_LINE_LETTERS = 2
PICTURE_JPEG_QUALITY = 85
# Line heights from this part of the median to BODY_MAX of it are body text; descenders and marks change the box height.
BODY_MIN, BODY_MAX = 0.6, 1.4
# Offsets up to this part of the text width are indents; a larger offset is text in the centre or at the right.
INDENT_ZONE = 0.15
# A page with fewer lines, such as a title page, does not set the margins of the book.
MIN_PAGE_LINES = 5


# The XML of pdftohtml for one page: number, height, width and content.
PAGE_XML_RE = re.compile(r'<page number="(\d+)"[^>]*height="(\d+)" width="(\d+)">(.*?)</page>', re.S)
# A word of letters only.
WORD_RE = re.compile(r'[^\W\d_]+')
# A word with the marks before and after it.
CORE_RE = re.compile(r'^(\W*)(.*?)(\W*)$', re.S)
# The large and the small form of these letters have the same shape in Latin script, also with any accent, such as "Č" or "Ö".
SAME_SHAPE = 'COSVWXZ'


def word_core(word):
    # The letters of a word without the marks around it, as "i" in "i," and "a" in "„a".
    return CORE_RE.match(word).group(2)


def workers():
    # calibre can run more than one conversion at a time, so one conversion uses at most MAX_WORKERS processors.
    return max(1, min(MAX_WORKERS, (os.cpu_count() or 2) - 1))


def open_image(path):
    # Pillow maps a PGM file into memory, and Windows cannot delete a mapped file, so Pillow gets a copy of the bytes.
    import io
    from PIL import Image
    with open(path, 'rb') as f:
        return Image.open(io.BytesIO(f.read()))


def run_tool(cmd, timeout=TOOL_TIMEOUT, **kw):
    # calibre's popen hides the console window of a child process on Windows.
    from calibre.ebooks.pdf.pdftohtml import popen
    p = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **kw)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise RuntimeError(f'{os.path.basename(cmd[0])} took more than {timeout} s, so the plugin stopped it')
    if p.returncode != 0:
        raise RuntimeError(f"{os.path.basename(cmd[0])} failed with code {p.returncode}: "
                           f"{err.decode('utf-8', 'replace').strip()[:300]}")
    return out


def hidden_xml(pdf_path, tmp=None):
    # Returns the pdftohtml XML with the invisible text; the probe, the text layer model and the Tesseract route all read it.
    from calibre.constants import isbsd
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML
    from calibre_plugins.pdf_ocr import conversion_cache
    # OCR programs make the text layer invisible, so pdftohtml needs -hidden to give it.
    cmd = [PDFTOHTML, '-hidden', '-enc', 'UTF-8', '-xml', '-i', '-q', '-nodrm', 'src.pdf', 'layer.xml']
    if isbsd:
        cmd.remove('-nodrm')

    def run(folder):
        run_tool(cmd, cwd=folder)
        with open(os.path.join(folder, 'layer.xml'), 'rb') as f:
            return f.read()

    def make():
        if tmp is not None:
            return run(tmp)
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
            conversion_cache.place_pdf(pdf_path, folder)
            return run(folder)
    return conversion_cache.pdf_output('pdftohtml -hidden', pdf_path, make)


def render(pdftoppm, page, tmp, base, box=None, dpi=DPI, jpeg=False, colour=False):
    # Relative names avoid problems with non-ASCII paths on Windows, and PGM has no slow compression as PNG has.
    cmd = [pdftoppm, '-q', '-r', str(dpi), '-singlefile', '-f', str(page), '-l', str(page)]
    # OCR needs only gray, but a picture of the book keeps its colours.
    cmd += ['-jpeg', '-jpegopt', f'quality={PICTURE_JPEG_QUALITY}'] if jpeg else [] if colour else ['-gray']
    if box:
        cmd += ['-x', str(box[0]), '-y', str(box[1]), '-W', str(box[2]), '-H', str(box[3])]
    run_tool(cmd + ['src.pdf', base], timeout=PAGE_TIMEOUT, cwd=tmp)
    return base + ('.jpg' if jpeg else '.ppm' if colour else '.pgm')


def page_count(folder):
    # pdfinfo reads src.pdf in the folder, by its relative name.
    from calibre.ebooks.metadata.pdf import get_tools
    out = run_tool([get_tools()[0], '-enc', 'UTF-8', 'src.pdf'], cwd=folder).decode('utf-8', 'replace')
    m = re.search(r'^Pages:\s+(\d+)', out, re.M)
    if not m:
        raise RuntimeError('PDF OCR: pdfinfo gave no page count')
    return int(m.group(1))


def page_sizes(folder, count):
    # Returns {page number: (width, height)} in points; a page that pdfinfo does not list gets the usual DPI.
    from calibre.ebooks.metadata.pdf import get_tools
    try:
        out = run_tool([get_tools()[0], '-box', '-enc', 'UTF-8', '-f', '1', '-l', str(count), 'src.pdf'], cwd=folder)
    except RuntimeError:
        return {}
    sizes = {}
    # pdftoppm renders the MediaBox, and "Page size" is the CropBox, so the larger of the boxes counts.
    for n, box, x0, y0, x1, y1 in re.findall(r'^Page\s+(\d+)\s+(MediaBox|CropBox):\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)',
                                             out.decode('utf-8', 'replace'), re.M):
        w, h = abs(float(x1) - float(x0)), abs(float(y1) - float(y0))
        old = sizes.get(int(n), (0, 0))
        sizes[int(n)] = (w, h) if w * h > old[0] * old[1] else old
    return sizes


def without_signs(text):
    # The vowel signs of Indic scripts are not letters in a pattern, so a word with them looks like marks from a picture.
    return ''.join(c for c in text if not unicodedata.category(c).startswith('M'))


def is_word_line(text):
    # Real text has mostly letters and a long word, and marks that Tesseract reads from a picture have neither.
    text = without_signs(text)
    chars = re.sub(r'\s', '', text)
    letters = len(re.findall(r'[^\W\d_]', chars))
    return bool(chars) and letters >= 0.7 * len(chars) and re.search(r'[^\W\d_]{4,}', text) is not None


# Two lines of one caption can have boxes that differ by this many times, because a line can have no tall letters.
LINE_SIZES = 1.5


def is_short_text(text):
    # A short name or a number is text too, but the marks that OCR reads from a photo have more signs.
    text = re.sub(r'[\s.,:;()%„“”"\'’«»–—−$€£-]', '', without_signs(text))
    return bool(text) and text[0].isalnum() and sum(c.isalnum() for c in text) >= 0.7 * len(text)


def beside_text(line, lines):
    # Tells if a line (left, top, width, height, text) stands right above or below a line with a real word.
    x, y, w, h = line[:4]
    # A sign that OCR reads from a drawing can be much larger than the text, and its size must not make the text look near.
    return any(o is not line and is_word_line(o[4]) and x < o[0] + o[2] and o[0] < x + w
               and abs(o[1] - y) < 2 * min(max(h, o[3]), LINE_SIZES * o[3]) for o in lines)


def overlap(a, b):
    # Returns the part of box b that is in box a, as (left, top, width, height), or None.
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def page_dpi(size):
    # size is (width, height) in points; a huge page gets a lower DPI, so that its image stays below MAX_PAGE_PIXELS.
    if not size:
        return DPI
    pixels = size[0] / 72 * DPI * size[1] / 72 * DPI
    return DPI if pixels <= MAX_PAGE_PIXELS else max(1, int(DPI * (MAX_PAGE_PIXELS / pixels) ** 0.5))


def median(values, default=0):
    values = sorted(values)
    return values[len(values) // 2] if values else default


def page_edges(lines):
    # The margin is the leftmost edge of two or more lines, as the most common left on a dialogue page is the indent.
    lefts, rights = {}, {}
    for x, _, w, _, _ in lines:
        lefts[x] = lefts.get(x, 0) + 1
        rights[x + w] = rights.get(x + w, 0) + 1
    left = min([x for x, n in lefts.items() if n >= 2] or lefts)
    right = max([x for x, n in rights.items() if n >= 2] or rights)
    return left, right
