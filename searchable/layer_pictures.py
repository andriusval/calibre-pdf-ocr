# The pictures of a searchable PDF: calibre leaves out the page scans, so the plugin cuts the pictures from the page images.
import contextlib
import io
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor

# The OCR route uses the same names, so the HTML repairs treat these pictures in the same way.
PICTURE_NAME = 'ocr-picture-{}-{}.jpg'
# An image that covers this share of the page width and height is the page scan.
SCAN_COVER = 0.9
# On light paper, the light gray tones of a photo count as ink, so that the photo keeps its light parts.
INK_CONTRAST = 40
# A darker page, such as a colour cover, has no paper, and its light tones are not a photo.
LIGHT_PAPER = 200


def _texts(page):
    # Returns (left, top, width, height, text) of each text element, because the worker threads must not read the shared XML tree.
    return [(float(e.get('left', 0)), float(e.get('top', 0)), float(e.get('width', 0)), float(e.get('height', 0)), ''.join(e.itertext()))
            for e in page.iter('text')]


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


def _page_pictures(job):
    # Returns (page number, [(box in XML units, JPEG, caption)], [indexes of texts to remove], {text index: (left, width, text) in XML units}, blank).
    from calibre_plugins.pdf_ocr.engines.tesseract import common, ink_pictures, picture_cut
    pdftoppm, tmp, texts, number, dpi = job
    scale = dpi / (72 * common.XML_ZOOM)
    # The search needs only a gray image, which is a third of the size of a colour image, and most pages have no picture.
    common._run([pdftoppm, '-q', '-gray', '-r', str(dpi), '-singlefile', '-f', str(number), '-l', str(number), 'src.pdf', f'g{number}'],
           timeout=common.PAGE_TIMEOUT, cwd=tmp)
    path = os.path.join(tmp, f'l{number}.ppm')
    gray_path = os.path.join(tmp, f'g{number}.pgm')
    try:
        from PIL import Image
        with Image.open(gray_path) as gray:
            gray.load()
            light = ink_pictures.paper_level(gray) >= LIGHT_PAPER
            words = _words(texts, scale)
            options = {'contrast': INK_CONTRAST, 'max_gray': 250} if light else {}
            boxes = ink_pictures.ink_pictures(gray_path, words, dpi, image=gray, **options) or []
        if not boxes:
            # A light page without pictures is blank, and its scan has nothing for the book.
            return number, [], [], {}, light
        # A lossless colour image, so that each picture gets only one JPEG compression.
        common._run([pdftoppm, '-q', '-r', str(dpi), '-singlefile', '-f', str(number), '-l', str(number), 'src.pdf', f'l{number}'],
               timeout=common.PAGE_TIMEOUT, cwd=tmp)
        lines = _lines(texts, scale)
        found, gone, changed = [], [], {}
        height = common._median([line[3] for line in lines], 1)
        left, right = common._page_edges([line[:5] for line in lines]) if lines else (0, 1)
        with Image.open(path) as image:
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
        return number, found, gone, changed, False
    finally:
        for name in (path, gray_path):
            if os.path.exists(name):
                os.remove(name)


def add_pictures(output_dir, pdf_path, log, captions, only=None):
    # Adds the pictures of the pages without images to index.xml, which calibre's reflow places between the paragraphs.
    from lxml import etree

    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr.engines.tesseract import common, layout
    index = os.path.join(output_dir, 'index.xml')
    if not os.path.exists(index):
        return 0
    with open(index, 'rb') as f:
        root = etree.fromstring(f.read())
    pages, held = [], {}
    for page in root.iterchildren('page'):
        width, height = float(page.get('width', 0)), float(page.get('height', 0))
        images = list(page.iter('image'))
        if not all(float(i.get('width', 0)) >= SCAN_COVER * width and float(i.get('height', 0)) >= SCAN_COVER * height for i in images):
            continue
        if only is None or int(page.get('number', 0)) in only:
            for image in images:
                image.getparent().remove(image)
        elif images and not any(''.join(text.itertext()).strip() for text in page.iter('text')):
            # A scan without any text, such as a blank page or a cover, keeps its image unless the search finds pictures or a blank page.
            held[int(page.get('number', 0))] = images
        else:
            continue
        pages.append(page)
    if not pages:
        return 0
    added = 0
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_pictures_') as tmp:
        shutil.copyfile(pdf_path, os.path.join(tmp, 'src.pdf'))
        jobs, elements = [], {}
        for page in pages:
            number = int(page.get('number'))
            elements[number] = list(page.iter('text'))
            size = (float(page.get('width', 0)) / common.XML_ZOOM, float(page.get('height', 0)) / common.XML_ZOOM)
            jobs.append((get_tools()[1], tmp, _texts(page), number, common.page_dpi(size if all(size) else None)))
        by_number = {int(page.get('number')): page for page in pages}
        workers = max(1, min(common.MAX_WORKERS, (os.cpu_count() or 2) - 1))
        errors, results = [], []
        # lxml trees are not safe across threads, so the workers get copies of the text, and the XML changes after all of them end.
        with ThreadPoolExecutor(workers) as ex:
            futures = [ex.submit(_page_pictures, job) for job in jobs]
            for future in futures:
                try:
                    results.append(future.result())
                except Exception as e:
                    # A page without its pictures still has its text.
                    errors.append(f'{type(e).__name__}: {e}')
        for number, found, gone, changed, blank in results:
            if found or blank:
                for image in held.get(number, ()):
                    image.getparent().remove(image)
            if not found:
                continue
            page, own = by_number[number], elements[number]
            for i in gone:
                parent = own[i].getparent()
                if parent is not None:
                    parent.remove(own[i])
            for i, (x, w, value) in changed.items():
                text = own[i]
                for child in list(text):
                    text.remove(child)
                text.text = value
                text.set('left', str(x))
                text.set('width', str(w))
            texts = [text for text in page.iter('text') if ''.join(text.itertext()).strip()]
            lines = [(float(e.get('left', 0)), float(e.get('top', 0)), float(e.get('width', 0)), float(e.get('height', 0)), ''.join(e.itertext())) for e in texts]
            left, right = common._page_edges(lines) if lines else (0, 0)
            tol = max(3, 0.3 * common._median([line[3] for line in lines], 10))
            boxes = []
            for i, ((x, y, w, h), data, caption) in enumerate(found, 1):
                name = PICTURE_NAME.format(number, i)
                with open(os.path.join(output_dir, name), 'wb') as f:
                    f.write(data)
                if caption:
                    captions[name] = caption
                boxes.append((x, y, w, h, name))
            if lines:
                # Text beside a picture at a margin moves to the margin, so that the reflow joins it to its paragraph.
                lines, boxes = layout._around_pictures(lines, boxes, left, right, tol)
                # A picture inside a paragraph would cut it, so the rest of the paragraph moves above the picture, as in the OCR route.
                boxes = [layout._after_paragraph(box, lines, left, right, tol) for box in boxes]
            # calibre expects the pictures of a page from top to bottom, and the paragraph repair can move a picture down.
            for x, y, w, h, name in sorted(boxes, key=lambda b: (b[1], b[0])):
                image = etree.SubElement(page, 'image')
                image.set('top', str(y))
                image.set('left', str(x))
                image.set('width', str(w))
                image.set('height', str(h))
                image.set('src', name)
                added += 1
            for text, line in zip(texts, lines):
                text.set('left', str(round(line[0])))
                text.set('top', str(round(line[1])))
                text.set('width', str(round(line[2])))
    if errors:
        log.warn(f'PDF OCR: the picture search failed on {len(errors)} pages: {errors[0]}')
    with open(index, 'wb') as f:
        f.write(etree.tostring(root.getroottree(), encoding='utf-8', xml_declaration=True))
    log.info(f'PDF OCR: {added} pictures cut from the page images of {len(pages)} pages without images')
    return added


def layout_lines(output_dir):
    # Returns the joined, verse and soft hyphen line pairs from the page layout in index.xml, because the HTML of calibre has no layout.
    from lxml import etree

    from calibre_plugins.pdf_ocr.engines.tesseract import common, layout
    index = os.path.join(output_dir, 'index.xml')
    if not os.path.exists(index):
        return set(), [], set()
    with open(index, 'rb') as f:
        root = etree.fromstring(f.read())
    pages = []
    for page in root.iterchildren('page'):
        lines = _merge_fragments([line for line in _texts(page) if line[4].strip()])
        if lines:
            pages.append((lines, *common._page_edges(lines)))
    return layout.layout_lines(pages)


def _merge_fragments(texts):
    # pdftohtml starts a new text at each change of font, such as an italic word, so the parts of one line become one line again.
    from calibre_plugins.pdf_ocr.engines.tesseract import common
    tol = 0.3 * common._median([text[3] for text in texts], 10)
    lines = []
    for x, y, w, h, value in sorted(texts, key=lambda text: (text[1], text[0])):
        line = lines[-1] if lines else None
        if line and abs(y - line[0][1]) <= tol:
            line.append((x, y, w, h, value))
        else:
            lines.append([(x, y, w, h, value)])
    out = []
    for parts in lines:
        parts.sort(key=lambda part: part[0])
        left, right = parts[0][0], max(part[0] + part[2] for part in parts)
        out.append((left, parts[0][1], right - left, max(part[3] for part in parts), ' '.join(part[4].strip() for part in parts)))
    return out


@contextlib.contextmanager
def patched(pdf_path, log, on, only=None, layout=True):
    # Yields the number of the added pictures in a list, their captions, and the joined, verse and soft hyphen line pairs, after calibre writes index.xml.
    count, captions, joined, verse, soft = [0], {}, set(), [], set()
    from calibre.ebooks.pdf import pdftohtml as module
    original = module.pdftohtml

    def pdftohtml(output_dir, src, no_images, as_xml=False):
        original(output_dir, src, no_images, as_xml)
        if not as_xml:
            return
        if on and not no_images:
            try:
                count[0] += add_pictures(output_dir, pdf_path, log, captions, only)
            except Exception as e:
                # The book keeps its text when the picture search fails.
                log.warn(f'PDF OCR: the pictures of the searchable PDF were not added: {e}')
        if not layout:
            return
        try:
            # The pictures move the text beside them to the margin, so the layout check comes after them.
            pairs = layout_lines(output_dir)
            joined.update(pairs[0])
            verse.extend(pairs[1])
            soft.update(pairs[2])
        except Exception as e:
            # Without the layout, the paragraph joins use only the text.
            log.warn(f'PDF OCR: could not read the page layout for the paragraph joins: {e}')

    module.pdftohtml = pdftohtml
    try:
        yield count, captions, joined, verse, soft
    finally:
        module.pdftohtml = original
