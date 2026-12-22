# The lines of the text layer of a PDF, which fill the lines that an OCR engine did not read.

import re
from html import unescape
from calibre_plugins.pdf_ocr.page.common import MIN_LOST_LINE_LETTERS, _median

# A text layer line is in the OCR text when an OCR line covers this part of its height.
LAYER_OVERLAP = 0.4
TEXT_RE = re.compile(r'<text top="(-?\d+)" left="(-?\d+)" width="(\d+)" height="(\d+)"[^>]*>(.*?)</text>', re.S)
PAGE_RE = re.compile(r'<page number="(\d+)"[^>]*height="(\d+)" width="(\d+)">(.*?)</page>', re.S)


def text_layer_lines(pdf_path, tmp):
    # Returns {page number: (width, height, lines)} of the text layer in pdftohtml units, or {} when pdftohtml fails.
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.page.common import hidden_xml
    try:
        raw = conversion_cache.text(hidden_xml(pdf_path, tmp))
    except Exception:
        return {}
    pages = {}
    for page in PAGE_RE.finditer(raw):
        rows = []
        for m in TEXT_RE.finditer(page.group(4)):
            top, left, w, h = (int(v) for v in m.groups()[:4])
            text = unescape(re.sub(r'<[^>]+>', '', m.group(5))).strip()
            if not text:
                continue
            # Parts of one line have about the same top; a wide gap between them separates two columns.
            for row in rows:
                if abs(row[1] - top) <= h / 4 and left - row[2] <= 3 * h and row[0] - (left + w) <= 3 * h:
                    row[0], row[2], row[3] = min(row[0], left), max(row[2], left + w), max(row[3], top + h)
                    row[4].append((left, text))
                    break
            else:
                rows.append([left, top, left + w, top + h, [(left, text)]])
        lines = [(x0, y0, x1 - x0, y1 - y0, ' '.join(t for _, t in sorted(parts))) for x0, y0, x1, y1, parts in rows]
        pages[int(page.group(1))] = (int(page.group(3)), int(page.group(2)), lines)
    return pages


def fill_from_text_layer(pages, layer, pictures=None):
    # A text layer line where OCR found no line is text that Tesseract did not read, such as underlined words.
    out, added = [], 0
    pictures = pictures or {}
    for number, (width, height, lines) in pages:
        layer_width, layer_height, layer_lines = layer.get(number, (0, 0, []))
        # On a page with no OCR text, such as a photo, the text layer can only be old OCR of the picture.
        if not (width and height and layer_width and layer_height and lines):
            out.append((number, (width, height, lines)))
            continue
        sx, sy = width / layer_width, height / layer_height
        # The text layer box is the full font height; an added line gets the height of the OCR lines of the page.
        line_height = _median(line[3] for line in lines)
        found = []
        # A number that the engine read in a gap is unsure, so it does not cover the line of the text layer.
        sure = [line for line in lines if not getattr(line[4], 'section_mark', False)]
        for x, y, w, h, text in layer_lines:
            x0, y0, x1, y1 = x * sx, y * sy, (x + w) * sx, (y + h) * sy
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            # The text layer of a picture is old OCR of its labels, and the picture itself is in the book.
            if any(px <= cx <= px + pw and py <= cy <= py + ph for px, py, pw, ph, _ in pictures.get(number, ())):
                continue
            # A line of small letters has a low OCR box, so the overlap uses the lower box.
            over = [t for lx, ly, lw, lh, t in sure
                    if min(y1, ly + lh) - max(y0, ly) > LAYER_OVERLAP * min(y1 - y0, lh) and min(x1, lx + lw) > max(x0, lx)]
            letters = len(re.findall(r'\w', text))
            # Marks read from an underline also overlap the line, so OCR text covers it only with half of its letters.
            covered = len(re.findall(r'\w', ' '.join(over))) * 2 >= letters
            # A lost line is between text lines; text near the edge of a page is more often a picture or a mark.
            between = any(ly + lh <= y0 for _, ly, _, lh, _ in lines) and any(ly >= y1 for _, ly, _, _, _ in lines)
            if covered or not between or letters < MIN_LOST_LINE_LETTERS:
                continue
            # OCR programs end a split word with a soft hyphen, and calibre joins words only at a hyphen.
            text = re.sub(r'\s+', ' ', text.replace('\xad', '-'))
            top = round((y0 + y1 - line_height) / 2)
            found.append((round(x0), top, round(x1 - x0), line_height, text))
        added += len(found)

        def inside(line):
            # An OCR box inside an added line is a misread part of it, such as marks read from an underline.
            cy = line[1] + line[3] / 2
            return any(fx - fh / 2 <= line[0] and line[0] + line[2] <= fx + fw + fh / 2 and fy <= cy <= fy + fh
                       for fx, fy, fw, fh, _ in found)
        lines = sorted([line for line in lines if not inside(line)] + found, key=lambda line: (line[1], line[0])) if found else lines
        out.append((number, (width, height, lines)))
    return out, added
