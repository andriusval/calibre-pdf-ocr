# Cuts the pictures and the tables from the page image, and finds the caption of each picture.

import io
import os
import re
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.page.common import (
    BODY_MAX,
    INDENT_ZONE,
    PICTURE_JPEG_QUALITY,
    median,
    overlap,
    page_edges,
    open_image,
    render,
    is_word_line,
    beside_text,
    is_short_text,
)
from calibre_plugins.pdf_ocr.page.ink_pictures import PICTURE_EDGE

# A block with more letters than this is text that Tesseract did not read, not a picture with a few misread marks.
PICTURE_MAX_LETTERS = 20
# A text line in a picture box with this many words is body text around the picture, so the picture gets the paper colour there.
PICTURE_TEXT_WORDS = 3
# Body text has this many such lines near each other, but a long label of a map stands alone.
PICTURE_TEXT_LINES = 3
# A label of a map is smaller than this part of the body type of the page.
PICTURE_LABEL_SIZE = 0.9
# A picture box that is more than this part text is a text block that Tesseract read with low confidence.
PICTURE_MAX_TEXT = 0.75
# The paper colour covers the text line and this part of its height above and below it, so the gaps between lines go too.
PICTURE_TEXT_PAD = 0.6
# A caption is a short text at most this many line heights above or below its picture.
CAPTION_GAP = 1.5
CAPTION_WORDS = 8
CAPTION_WIDTH = 0.8
# On a page of photos, all the text covers at most this part of the area of the photos.
PHOTO_PAGE_TEXT = 0.1
# More lines for each photo are the start of a chapter under an illustration.
PHOTO_PAGE_LINES = 3
# In a text layer, the line boxes of captions can differ by a half, but a title is much larger than its text.
PHOTO_PAGE_SIZES = 1.6
TITLE_SIZE = 1.2
# A photo box can hold the names under a smaller photo at its lower edge, but text higher in the box is a label.
PHOTO_LABEL_ZONE = 0.75


def _text_cover(box, lines, snap):
    # Returns the rectangles of the body text in a picture box; each line goes to the box edge when it is near that edge.
    words = [line for line in lines if is_word_line(line[4]) and overlap(box, line[:4])]
    body = [line for line in words if len(line[4].split()) >= PICTURE_TEXT_WORDS]

    def near(line, others):
        x, y, w, _, _ = line
        return [b for b in others if b[0] < x + w and x < b[0] + b[2] and abs(b[1] - y) <= 3 * b[3]]

    def across(line):
        # A line over the edge of the box is outside the picture, and the image would show a part of it.
        x, y, w, h, _ = line
        return x < box[0] or y < box[1] or x + w > box[0] + box[2] or y + h > box[1] + box[3]
    outside = [line[3] for line in lines if len(line[4].split()) >= PICTURE_TEXT_WORDS and not overlap(box, line[:4])]
    # Without body text beside the picture, only the number of the lines tells text from labels.
    least = PICTURE_LABEL_SIZE * median(outside) if len(outside) >= PICTURE_TEXT_LINES else None
    body = [line for line in body if across(line) or (line[3] >= least if least else len(near(line, body)) >= PICTURE_TEXT_LINES)]
    out = []
    for line in words:
        x, y, w, h, _ = line
        # A short line, such as the last line of a paragraph, is body text when a body line near it has the same column.
        if not near(line, body):
            continue
        x0 = box[0] if x <= box[0] + snap else x
        x1 = box[0] + box[2] if x + w >= box[0] + box[2] - snap else x + w
        pad = round(PICTURE_TEXT_PAD * h)
        part = overlap(box, (x0, y - pad, x1 - x0, h + 2 * pad))
        if part:
            out.append(part)
    return out


def _cover_text(data, box, rects):
    # Body text around a picture is in the book as text, so the JPEG of the picture gets the paper colour there.
    from PIL import Image, ImageDraw
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert('RGB')
        local = [(x - box[0], y - box[1], x - box[0] + w - 1, y - box[1] + h - 1) for x, y, w, h in rects]
        # The paper is the most frequent colour behind the text; 16 steps a channel keep the count below 4096.
        counts = {}
        for r in local:
            for n, colour in im.crop((r[0], r[1], r[2] + 1, r[3] + 1)).point(lambda v: v & 0xF0 | 8).getcolors(4096) or ():
                counts[colour] = counts.get(colour, 0) + n
        paper = max(counts, key=counts.get) if counts else (255, 255, 255)
        draw = ImageDraw.Draw(im)
        for r in local:
            draw.rectangle(r, fill=paper)
        out = io.BytesIO()
        im.save(out, 'JPEG', quality=PICTURE_JPEG_QUALITY)
        return out.getvalue()


def _word_boxes(line):
    # Returns the boxes of the words of a line, or None when the line has no box for each word.
    boxes = getattr(line[4], 'boxes', ())
    return boxes if boxes and len(boxes) == len(line[4].split(' ')) else None


def _keep_words(line, keep):
    # Returns the line with only the words at the indexes in keep, and a box around them.
    text = font_style.subset(line[4], keep)
    x0, y0 = min(b[0] for b in text.boxes), min(b[1] for b in text.boxes)
    x1, y1 = max(b[0] + b[2] for b in text.boxes), max(b[1] + b[3] for b in text.boxes)
    return (x0, y0, x1 - x0, y1 - y0, text)


def _caption(box, lines, height, left, width, body=None):
    # Returns the lines without the caption of the picture, which calibre puts inside a paragraph, the caption text, and the box around both.
    bx, by, bw, bh = box
    found, out = [], []
    for line in lines:
        boxes = _word_boxes(line)
        part = [i for i, (x, y, w, h) in enumerate(boxes or ()) if bx - height / 2 <= x and x + w <= bx + bw + height / 2
                and (by + bh - height / 2 <= y + h / 2 <= by + bh + CAPTION_GAP * height or by - CAPTION_GAP * height <= y + h / 2 <= by + height / 2)]
        if not part:
            out.append(line)
            continue
        rest = [i for i in range(len(boxes)) if i not in part]
        x0, x1 = min(boxes[i][0] for i in part), max(boxes[i][0] + boxes[i][2] for i in part)
        y0, y1 = min(boxes[i][1] for i in part), max(boxes[i][1] + boxes[i][3] for i in part)
        below = y0 + y1 > 2 * by + bh
        # A caption has a column gap to the text beside it, and a whole line of a paragraph starts at the margin or the indent.
        apart = all(boxes[i][0] >= x1 + 2 * height or boxes[i][0] + boxes[i][2] <= x0 - 2 * height for i in rest) if rest else x0 - left > INDENT_ZONE * width
        # The last line of the text beside a picture has more text on its picture side, but a caption has only the picture there.
        text_before = any(other is not line and is_word_line(other[4]) and other[0] < x1 and x0 < other[0] + other[2]
                          and (y0 - CAPTION_GAP * height < other[1] + other[3] <= y0 if below else y1 <= other[1] < y1 + CAPTION_GAP * height)
                          for other in lines)
        if (not apart or text_before or len(part) > CAPTION_WORDS or x1 - x0 > CAPTION_WIDTH * bw
                or not is_word_line(' '.join(line[4].split(' ')[i] for i in part)) or median([boxes[i][3] for i in part]) > BODY_MAX * height
                or body and median([boxes[i][3] for i in part]) >= TITLE_SIZE * body):
            out.append(line)
            continue
        found.append((y0, x0, ' '.join(str(line[4]).split(' ')[i] for i in part), x1, y1))
        if rest:
            out.append(_keep_words(line, rest))
    x0, y0 = min([bx] + [f[1] for f in found]), min([by] + [f[0] for f in found])
    x1, y1 = max([bx + bw] + [f[3] for f in found]), max([by + bh] + [f[4] for f in found])
    return out, ' '.join(f[2] for f in sorted(found)), (x0, y0, x1 - x0, y1 - y0)


def _photo_page(boxes, lines, body=None):
    # A caption alone with its photo on a page is no part of the sentence that goes over the page.
    texts = [line for line in lines if is_word_line(line[4])]
    if not boxes or not texts or sum(w * h for _, _, w, h, _ in texts) > PHOTO_PAGE_TEXT * sum(w * h for _, _, w, h in boxes):
        return None
    first = min(boxes, key=lambda b: b[1])
    # A title stands above the picture or has only capital letters, and it stays a line for the headings.
    if any(line[1] < first[1] + first[3] / 2 or str(line[4]).isupper() for line in texts):
        return None
    # A title below a drawing at the start of a chapter is larger than the text of the book.
    if body and median([line[3] for line in texts]) >= TITLE_SIZE * body:
        return None
    if len(texts) > PHOTO_PAGE_LINES * len(boxes) or max(line[3] for line in texts) > PHOTO_PAGE_SIZES * min(line[3] for line in texts):
        return None
    if any(x < bx + bw and bx < x + w and by <= y + h / 2 <= by + PHOTO_LABEL_ZONE * bh for x, y, w, h, _ in texts for bx, by, bw, bh in boxes):
        return None
    top = min(line[1] for line in texts)
    height = median([line[3] for line in texts])
    out = {}

    def tail(x, y, w, h, text):
        # The last line of a caption can have only the end of a word or a year, but a short number is a page number.
        return (len(text.split()) <= 2 and bool(re.search(r'\w', text)) and not re.fullmatch(r'\W*\d{1,3}\W*', text)
                and any(0 < y - o[1] < 2 * height and x < o[0] + o[2] and o[0] < x + w for o in texts))
    for line in sorted((line for line in lines if line[1] >= top - height / 2), key=lambda line: (line[1], line[0])):
        x, y, w, h, text = line
        if not is_word_line(text) and not tail(x, y, w, h, str(text)):
            continue

        def distance(n):
            px, py, pw, ph = boxes[n]
            across = max(px - (x + w), x - (px + pw), 0)
            # A caption is below its picture more often than above it.
            return across + (y - (py + ph) if y >= py + ph else 2 * max(py - (y + h), 0))
        out.setdefault(min(range(len(boxes)), key=distance), []).append(line)
    return out


def _caption_of(box, own):
    # Returns the text of the caption lines, and the box around them and the picture.
    caption = ''
    for line in own:
        text = str(line[4])
        caption = caption[:-1] + text if re.search(r'\w-$', caption) and text[:1].islower() else f'{caption} {text}'.strip()
    x0, y0 = min([box[0]] + [line[0] for line in own]), min([box[1]] + [line[1] for line in own])
    x1, y1 = max([box[0] + box[2]] + [line[0] + line[2] for line in own]), max([box[1] + box[3]] + [line[1] + line[3] for line in own])
    return caption, (x0, y0, x1 - x0, y1 - y0)


def caption_line(area, lines):
    # Returns the box of a caption line under its picture, for a picture that the plugin could not save.
    height = median([line[3] for line in lines], 1)
    return area[0], area[1] + area[3] - height, area[2], height


def _without_marks(line, box):
    # Tesseract can join the marks of a picture and the text beside it in one line, so the marks inside the picture go.
    boxes = _word_boxes(line)
    if not boxes:
        return line
    # A mark can stand a little outside the box, which is cut close to the ink.
    inside = [i for i, (x, y, w, h) in enumerate(boxes) if box[0] - h / 2 <= x + w / 2 <= box[0] + box[2] + h / 2 and box[1] - h / 2 <= y + h / 2 <= box[1] + box[3] + h / 2]
    if not inside or len(inside) == len(boxes) or is_word_line(' '.join(line[4].split(' ')[i] for i in inside)):
        return line
    keep = [i for i in range(len(boxes)) if i not in inside]
    # Picture marks are at one end of the line and apart from the text, but words inside the line are text across the box.
    ends = inside == list(range(len(inside))) or inside == list(range(len(boxes) - len(inside), len(boxes)))
    a, b = (boxes[inside[-1]], boxes[keep[0]]) if inside[0] == 0 else (boxes[keep[-1]], boxes[inside[0]])
    if not ends or b[0] - (a[0] + a[2]) < median([h for _, _, _, h in boxes]):
        return line
    return _keep_words(line, keep)


def cut_pictures(crop, dpi, boxes, lines, failed, ink=True, marks=True, body=None):
    # Returns the lines without captions and picture marks, the pictures as (left, top, width, height, JPEG, caption, caption area), and the removed lines.
    def inside(line, box):
        cx, cy = line[0] + line[2] / 2, line[1] + line[3] / 2
        return box[0] <= cx <= box[0] + box[2] and box[1] <= cy <= box[1] + box[3]
    pictures, removed = [], 0
    height = median([line[3] for line in lines], 1)
    left, right = page_edges(lines) if lines else (0, 1)
    photo_page = _photo_page(boxes, lines, body) if ink else None
    if photo_page is not None:
        cut = []
        for n, box in enumerate(boxes):
            own = photo_page.get(n, [])
            try:
                pictures.append((*box, crop(box, False), *_caption_of(box, own)))
            except Exception as e:
                failed.append(e)
                continue
            cut.append(box)
            lines = [line for line in lines if not any(line is other for other in own)]
        # The marks that OCR read in the pictures go, but a page number stays for the search of the page numbers.
        kept = [line for line in lines if is_word_line(line[4]) or not any(inside(line, box) for box in cut)]
        return kept, pictures, len(lines) - len(kept)
    for box in boxes:
        if ink:
            # A box with mostly text lines in it is a text block, such as a heading that OCR read with a low confidence.
            text = sum(part[2] * part[3] for line in lines if is_word_line(line[4]) for part in [overlap(box, line[:4])] if part)
            # A picture box from the ink can hold the text that goes around the picture, as at the start of a chapter.
            cover = _text_cover(box, lines, PICTURE_EDGE * dpi)
            if max(text, sum(w * h for _, _, w, h in cover)) > PICTURE_MAX_TEXT * box[2] * box[3]:
                continue
        # Text in the box means that Tesseract did not read a text block, so the box stays text.
        elif sum(len(re.findall(r'\w', line[4])) for line in lines if inside(line, box)) > PICTURE_MAX_LETTERS:
            continue
        before = lines
        # Only exact word boxes show a mark beside a word, and a text layer does not have them.
        if marks:
            # The marks go first, because a line of marks and text between a picture and its caption looks like text before the caption.
            lines = [_without_marks(line, box) for line in lines]
        # The book has the caption as text, so its letters go out of the picture too.
        cover = _text_cover(box, lines, PICTURE_EDGE * dpi) if ink else []
        lines, caption, area = _caption(box, lines, height, left, right - left, body)
        try:
            data = crop(box, bool(cover))
            pictures.append((*box, _cover_text(data, box, cover) if cover else data, caption, area))
        except Exception as e:
            # The text of the page is more important than one picture, so its caption and its marks stay as lines.
            failed.append(e)
            lines = before
            continue
        # A heading in an ornament frame is in the box too, so only the lines without real words go.
        near = (area[0] - height / 2, area[1] - height / 2, area[2] + height, area[3] + height)
        # Next to the picture, only a speck goes, because a short line such as a section break is text.
        kept = [line for line in lines if is_word_line(line[4]) or is_short_text(line[4]) and beside_text(line, lines)
                or not (inside(line, box) or marks and inside(line, near) and len(re.sub(r'\s', '', str(line[4]))) <= 2)]
        removed += len(lines) - len(kept)
        lines = kept
    return lines, pictures, removed


def page_crop(pdftoppm, page, tmp, dpi, rotate=0):
    # Returns crop() for a page of the PDF; pdftoppm renders only the box, because the image of a whole page in colour is large.
    turned = []

    def crop(box, lossless):
        name = _render_box(pdftoppm, page, tmp, f'p{page}i', box, dpi, rotate, turned)
        try:
            with open(os.path.join(tmp, name), 'rb') as f:
                return f.read()
        finally:
            os.remove(os.path.join(tmp, name))
    return crop


def image_crop(image):
    # Returns crop() for an open page image.
    def crop(box, lossless):
        out = io.BytesIO()
        part = image.crop((box[0], box[1], box[0] + box[2], box[1] + box[3])).convert('RGB')
        part.save(out, 'PNG' if lossless else 'JPEG', **({} if lossless else {'quality': PICTURE_JPEG_QUALITY}))
        return out.getvalue()
    return crop


def _render_box(pdftoppm, page, tmp, base, box, dpi, rotate, turned):
    # The boxes of a turned page are in the turned image, so the colour image of the whole page turns before the crop.
    if not rotate:
        return render(pdftoppm, page, tmp, base, box, dpi, jpeg=True)
    if not turned:
        full = render(pdftoppm, page, tmp, f'p{page}colour', None, dpi, jpeg=True)
        try:
            with open_image(os.path.join(tmp, full)) as img:
                turned.append(img.rotate(-rotate, expand=True, fillcolor='white'))
        finally:
            os.remove(os.path.join(tmp, full))
    turned[0].crop((box[0], box[1], box[0] + box[2], box[1] + box[3])).save(os.path.join(tmp, base + '.jpg'), quality=PICTURE_JPEG_QUALITY)
    return base + '.jpg'
