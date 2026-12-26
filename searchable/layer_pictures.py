# The pictures of a PDF with an OCR text layer: its page scans hold them, so the plugin cuts them from the page images.
import os

# On light paper, the light gray tones of a photo count as ink, so that the photo keeps its light parts.
INK_CONTRAST = 40
# A darker page, such as a colour cover, has no paper, and its light tones are not a photo.
LIGHT_PAPER = 200


def _words(texts, scale):
    # Returns the words of the text lines as Tesseract words, because the picture search keeps the ink near text out of the pictures.
    out = []
    for n, (left, top, width, height, line) in enumerate(texts):
        line = line.strip()
        if not line:
            continue
        top, left, width, height = top * scale, left * scale, width * scale, height * scale
        # The text layer has no word boxes in the XML, so each word gets a width from its number of letters.
        step = width / max(1, len(line))
        x = left
        for part in line.split():
            out.append((round(x), round(top), max(1, round(len(part) * step)), max(1, round(height)), 99.0, part, (n,)))
            x += (len(part) + 1) * step
    return out


def _lines(texts, scale):
    # Returns (left, top, width, height, text) of each text line in pixels, with a box for each word for the caption search.
    from calibre_plugins.pdf_ocr.page.font_style import Text
    out = []
    for n, (left, top, width, height, value) in enumerate(texts):
        line = ' '.join(value.split())
        if line:
            x, y, w, h = round(left * scale), round(top * scale), round(width * scale), round(height * scale)
            words, step, pos = Text(line), w / max(1, len(line)), x
            boxes = []
            for part in line.split(' '):
                boxes.append((round(pos), y, max(1, round(len(part) * step)), h))
                pos += (len(part) + 1) * step
            words.boxes, words.source = boxes, n
            out.append((x, y, w, h, words))
    return out


def page_image(pdftoppm, tmp, number, dpi):
    from calibre_plugins.pdf_ocr.page import common
    path = os.path.join(tmp, common.render(pdftoppm, number, tmp, f'w{number}', dpi=dpi, jpeg=True))
    try:
        with open(path, 'rb') as f:
            return f.read()
    finally:
        os.remove(path)


def _layer_tables(gray, cells, scale, dpi, failed):
    # The text of a page stays as lines when the table search fails.
    from calibre_plugins.pdf_ocr.page import tables
    if not cells:
        return [], set()
    try:
        found, used = tables.from_words(gray, [(*(round(v * scale) for v in box), 99.0, text, n) for n, box, text in cells], dpi)
    except Exception as e:
        failed.append(e)
        return [], set()
    return [(*(v / scale for v in table[:4]), *table[4:]) for table in found], used


def page_pictures(job, failed):
    # Returns (page number, [(box, JPEG, caption, caption area)], [indexes of texts to remove], {text index: (left, width)}, tables) in XML units; errors go to failed.
    from calibre_plugins.pdf_ocr.page import common, ink_pictures, picture_cut, turned
    pdftoppm, tmp, texts, number, dpi, tables, turn, body, cells = job
    scale = dpi / (72 * common.XML_ZOOM)
    # The search needs only a gray image, which is a third of the size of a colour image, and most pages have no picture.
    gray_path = os.path.join(tmp, common.render(pdftoppm, number, tmp, f'g{number}', dpi=dpi))
    path = os.path.join(tmp, f'l{number}.ppm')
    try:
        with common.open_image(gray_path) as gray:
            gray.load()
            if turn:
                gray = turned.upright(gray, turn)
            paper = ink_pictures.paper_level(gray)
            light = paper >= LIGHT_PAPER
            new_tables, used = _layer_tables(gray, cells, scale, dpi, failed)
            for left, top, width, height in [*tables, *(table[:4] for table in new_tables)]:
                # The lines of a table look like a picture, and the book has the table as text.
                gray.paste(paper, tuple(round(v * scale) for v in (left, top, left + width, top + height)))
            # The words in a table count for the picture search, but the caption search must not take them.
            words = _words(texts, scale)
            options = {'contrast': INK_CONTRAST, 'max_gray': 250} if light else {}
            boxes = ink_pictures.ink_pictures(gray_path, words, dpi, image=gray, **options) or []
        if not boxes:
            # Without pictures, the scan of the page has nothing for the book.
            return number, [], sorted(used), {}, new_tables
        # A lossless colour image, so that each picture gets only one JPEG compression.
        common.render(pdftoppm, number, tmp, f'l{number}', dpi=dpi, colour=True)
        lines = [line for line in _lines(texts, scale) if line[4].source not in used]
        with common.open_image(path) as image:
            if turn:
                image = turned.upright(image, turn)
            # The words of a text line have no exact boxes here, so no mark beside a word goes.
            kept, pictures, _ = picture_cut.cut_pictures(picture_cut.image_crop(image), dpi, boxes, lines, failed, marks=False, body=body and body * scale)

        def units(box):
            return tuple(round(v / scale) for v in box)
        found = [(units(box), data, caption, units(area)) for *box, data, caption, area in pictures]
        left = {line[4].source: line for line in kept}
        # A line that lost its caption words is a new object.
        changed = {line[4].source: (round(left[line[4].source][0] / scale), round(left[line[4].source][2] / scale))
                   for line in lines if left.get(line[4].source, line) is not line}
        return number, found, [line[4].source for line in lines if line[4].source not in left] + sorted(used), changed, new_tables
    finally:
        for name in (path, gray_path):
            if os.path.exists(name):
                os.remove(name)
