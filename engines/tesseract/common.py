# The Tesseract engine: the values and the small helpers that all its parts use.

import os
import re
import subprocess

DPI = 300
# pdftohtml XML of the text layer route gives positions in points multiplied by 1.5.
XML_ZOOM = 1.5
# A damaged PDF can make a tool hang, so a page tool stops after PAGE_TIMEOUT and a whole-book tool after TOOL_TIMEOUT.
PAGE_TIMEOUT = 120
TOOL_TIMEOUT = 600
# A PDF can give a huge page size; above this many pixels, the page renders at a lower DPI.
MAX_PAGE_PIXELS = 60_000_000
MAX_WORKERS = 8
PICTURE_JPEG_QUALITY = 85
# Line heights from this part of the median to BODY_MAX of it are body text; descenders and marks change the box height.
BODY_MIN, BODY_MAX = 0.6, 1.4
# Offsets up to this part of the text width are indents; a larger offset is text in the centre or at the right.
INDENT_ZONE = 0.15
# A page with fewer lines, such as a title page, does not set the margins of the book.
MIN_PAGE_LINES = 5


def _run(cmd, timeout=TOOL_TIMEOUT, **kw):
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
        _run(cmd, cwd=folder)
        with open(os.path.join(folder, 'layer.xml'), 'rb') as f:
            return f.read()

    def make():
        if tmp is not None:
            return run(tmp)
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
            shutil.copyfile(pdf_path, os.path.join(folder, 'src.pdf'))
            return run(folder)
    return conversion_cache.pdf_output('pdftohtml -hidden', pdf_path, make)


def _render(pdftoppm, page, tmp, base, box=None, dpi=DPI, jpeg=False):
    # Relative names avoid problems with non-ASCII paths on Windows, and PGM has no slow compression as PNG has.
    cmd = [pdftoppm, '-q', '-r', str(dpi), '-singlefile', '-f', str(page), '-l', str(page)]
    # OCR needs only gray, but a picture of the book keeps its colours.
    cmd += ['-jpeg', '-jpegopt', f'quality={PICTURE_JPEG_QUALITY}'] if jpeg else ['-gray']
    if box:
        cmd += ['-x', str(box[0]), '-y', str(box[1]), '-W', str(box[2]), '-H', str(box[3])]
    _run(cmd + ['src.pdf', base], timeout=PAGE_TIMEOUT, cwd=tmp)
    return base + ('.jpg' if jpeg else '.pgm')


def _word_line(text):
    # Real text has mostly letters and a long word, and marks that Tesseract reads from a picture have neither.
    chars = re.sub(r'\s', '', text)
    letters = len(re.findall(r'[^\W\d_]', chars))
    return bool(chars) and letters >= 0.7 * len(chars) and re.search(r'[^\W\d_]{4,}', text) is not None


def _overlap(a, b):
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


def _median(values, default=0):
    values = sorted(values)
    return values[len(values) // 2] if values else default


def _page_edges(lines):
    # The margin is the leftmost edge of two or more lines, as the most common left on a dialogue page is the indent.
    lefts, rights = {}, {}
    for x, _, w, _, _ in lines:
        lefts[x] = lefts.get(x, 0) + 1
        rights[x + w] = rights.get(x + w, 0) + 1
    left = min([x for x, n in lefts.items() if n >= 2] or lefts)
    right = max([x for x, n in rights.items() if n >= 2] or rights)
    return left, right
