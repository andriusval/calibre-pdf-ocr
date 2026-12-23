# A second read of small parts of the pages, for the words and the lines that the page read can have wrong.

import os
import tempfile
from concurrent.futures import ThreadPoolExecutor


def read_parts(parts, pdf_path, tess, tessdata, lang, psm, pad):
    # Gives the words of each part (page, box) as parse_words gives them, or None for a part that failed.
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr.engines.tesseract.book import work_copy
    from calibre_plugins.pdf_ocr.engines.tesseract.page_ocr import parse_words, tsv
    from calibre_plugins.pdf_ocr.page.common import DPI, open_image, render, workers
    pages = {}
    for n, (page, box) in enumerate(parts):
        pages.setdefault(page.number, (page, []))[1].append((n, box))
    out = [None] * len(parts)
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_parts_') as tmp:
        folder = work_copy(tmp, pdf_path, tessdata, lang)

        def crops(page, boxes):
            # Gives (place in parts, image name), and each image takes the place of the image before it.
            name = f'r{page.number}'
            if page.dpi and page.dpi < DPI:
                # A very large page renders at a lower DPI, but a small part of it can have the full DPI.
                for n, (x, y, w, h) in boxes:
                    edge = int(pad * h)
                    yield n, render(get_tools()[1], page.number, tmp, name, (max(0, x - edge), max(0, y - edge), w + 2 * edge, h + 2 * edge), DPI)
                return
            # One image of the page serves all its parts, because each render decodes the whole scan again.
            name = render(get_tools()[1], page.number, tmp, name)
            image = open_image(os.path.join(tmp, name))
            with image:
                for n, (x, y, w, h) in boxes:
                    edge = pad * h
                    area = (max(0, int(x - edge)), max(0, int(y - edge)), min(image.width, int(x + w + edge)), min(image.height, int(y + h + edge)))
                    image.crop(area).save(os.path.join(tmp, name))
                    yield n, name

        def read(job):
            try:
                for n, name in crops(*job):
                    try:
                        out[n] = parse_words(tsv(tess, folder, lang, name, psm, tmp))
                    except Exception:
                        # The text of the page read stays when a second read fails.
                        continue
            except Exception:
                # The other parts of the page keep the text of the page read when an image fails.
                return
        with ThreadPoolExecutor(workers()) as ex:
            list(ex.map(read, pages.values()))
    return out
