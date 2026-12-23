# The pictures of a PDF with an OCR text layer: its page scans hold them, so the plugin cuts them from the page images.
import io
import os

# The OCR route uses the same names, so the HTML repairs treat these pictures in the same way.
PICTURE_NAME = 'ocr-picture-{}-{}.jpg'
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
    # Returns (left, top, width, height, text, index) of each text line in pixels, with a box for each word for the caption search.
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
            words.boxes = boxes
            out.append((x, y, w, h, words, n))
    return out


def page_image(pdftoppm, tmp, number, dpi):
    from calibre_plugins.pdf_ocr.page import common
    path = os.path.join(tmp, common.render(pdftoppm, number, tmp, f'w{number}', dpi=dpi, jpeg=True))
    try:
        with open(path, 'rb') as f:
            return f.read()
    finally:
        os.remove(path)


def _page_pictures(job):
    # Returns (page number, [(box in XML units, JPEG, caption)], [indexes of texts to remove], {text index: (left, width, text) in XML units}).
    from calibre_plugins.pdf_ocr.page import common, ink_pictures, picture_cut, turned
    pdftoppm, tmp, texts, number, dpi, tables, turn = job
    scale = dpi / (72 * common.XML_ZOOM)
    # The search needs only a gray image, which is a third of the size of a colour image, and most pages have no picture.
    common.run_tool([pdftoppm, '-q', '-gray', '-r', str(dpi), '-singlefile', '-f', str(number), '-l', str(number), 'src.pdf', f'g{number}'],
           timeout=common.PAGE_TIMEOUT, cwd=tmp)
    path = os.path.join(tmp, f'l{number}.ppm')
    gray_path = os.path.join(tmp, f'g{number}.pgm')
    try:
        with common.open_image(gray_path) as gray:
            gray.load()
            if turn:
                gray = turned.upright(gray, turn)
            paper = ink_pictures.paper_level(gray)
            light = paper >= LIGHT_PAPER
            for left, top, width, height in tables:
                # The lines of a table look like a picture, and the book has the table as text.
                gray.paste(paper, tuple(round(v * scale) for v in (left, top, left + width, top + height)))
            words = _words(texts, scale)
            options = {'contrast': INK_CONTRAST, 'max_gray': 250} if light else {}
            boxes = ink_pictures.ink_pictures(gray_path, words, dpi, image=gray, **options) or []
        if not boxes:
            # Without pictures, the scan of the page has nothing for the book.
            return number, [], [], {}
        # A lossless colour image, so that each picture gets only one JPEG compression.
        common.run_tool([pdftoppm, '-q', '-r', str(dpi), '-singlefile', '-f', str(number), '-l', str(number), 'src.pdf', f'l{number}'],
               timeout=common.PAGE_TIMEOUT, cwd=tmp)
        lines = _lines(texts, scale)
        found, gone, changed = [], [], {}
        height = common.median([line[3] for line in lines], 1)
        left, right = common._page_edges([line[:5] for line in lines]) if lines else (0, 1)
        with common.open_image(path) as image:
            if turn:
                image = turned.upright(image, turn)
            for box in boxes:
                plain = [line[:5] for line in lines]
                text = sum(part[2] * part[3] for line in plain if common._word_line(line[4]) for part in [common._overlap(box, line[:4])] if part)
                # A picture box from the ink can hold the text around the picture, which stays text and gets the paper colour.
                cover = picture_cut._text_cover(box, plain, ink_pictures.PICTURE_EDGE * dpi)
                if max(text, sum(w * h for _, _, w, h in cover)) > picture_cut.PICTURE_MAX_TEXT * box[2] * box[3]:
                    continue
                data = io.BytesIO()
                crop = image.crop((box[0], box[1], box[0] + box[2], box[1] + box[3])).convert('RGB')
                if cover:
                    crop.save(data, 'PNG')
                    data = picture_cut._cover_text(data.getvalue(), box, cover)
                else:
                    crop.save(data, 'JPEG', quality=common.PICTURE_JPEG_QUALITY)
                    data = data.getvalue()
                # A caption stays text after its picture, as in the OCR route, so that the reflow does not join it to a paragraph.
                plain = [line[:5] for line in lines]
                kept, caption, _ = picture_cut._caption(box, plain, height, left, right - left)
                if caption:
                    # _caption keeps the order of the lines and gives a new line for a line that loses some words.
                    known, j, out = {id(line) for line in plain}, 0, []
                    for line, n in zip(plain, (line[5] for line in lines)):
                        if j < len(kept) and kept[j] is line:
                            out.append((*line, n))
                            j += 1
                        elif j < len(kept) and id(kept[j]) not in known:
                            rest = kept[j]
                            changed[n] = (round(rest[0] / scale), round(rest[2] / scale), str(rest[4]))
                            out.append((*rest[:5], n))
                            j += 1
                        else:
                            gone.append(n)
                    lines = out
                found.append((tuple(round(v / scale) for v in box), data, caption))
                # The OCR program reads marks in a picture as text, but a line with real words stays.
                gone += [line[5] for line in lines if not common._word_line(line[4])
                         and box[0] <= line[0] + line[2] / 2 <= box[0] + box[2] and box[1] <= line[1] + line[3] / 2 <= box[1] + box[3]]
        return number, found, gone, changed
    finally:
        for name in (path, gray_path):
            if os.path.exists(name):
                os.remove(name)
