# A second read of small parts of the pages, for the words and the lines that the page read can have wrong.

import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr import report


def read_parts(parts, pdf_path, tess, tessdata, lang, psm, pad):
    # Gives the words of each part (page, box) as parse_words gives them, or None for a part that failed.
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre_plugins.pdf_ocr.engines.tesseract.book import work_copy
    from calibre_plugins.pdf_ocr.engines.tesseract.page_ocr import parse_words, tsv_list
    from calibre_plugins.pdf_ocr.page.common import DPI, MAX_PAGE_PIXELS, open_image, render, workers
    pages = {}
    for n, (page, box) in enumerate(parts):
        pages.setdefault(page.number, (page, []))[1].append((n, box))
    out = [None] * len(parts)
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_parts_') as tmp:
        folder = work_copy(tmp, pdf_path, tessdata, lang)

        def crops(page, boxes):
            # Gives the image name of each part by its place in parts, without the parts that fail.
            names, image = {}, None
            # A very large page takes too much memory at the full DPI, but a small part of it can have the full DPI.
            if (not page.dpi or page.dpi >= DPI) and page.width * page.height <= MAX_PAGE_PIXELS:
                # One image of the page serves all its parts, because each render decodes the whole scan again.
                path = os.path.join(tmp, render(get_tools()[1], page.number, tmp, f'r{page.number}'))
                image = open_image(path)
                os.remove(path)
            for n, (x, y, w, h) in boxes:
                edge, name = pad * h, f'r{page.number}_{n}'
                try:
                    if image:
                        area = (max(0, int(x - edge)), max(0, int(y - edge)), min(image.width, int(x + w + edge)), min(image.height, int(y + h + edge)))
                        image.crop(area).save(os.path.join(tmp, name + '.pgm'))
                        names[n] = name + '.pgm'
                    else:
                        edge = int(edge)
                        area = (max(0, x - edge), max(0, y - edge), w + 2 * edge, h + 2 * edge)
                        names[n] = render(get_tools()[1], page.number, tmp, name, area, DPI)
                except Exception:
                    # The other parts of the page can still have a good image.
                    continue
            return names

        def read(job):
            names = {}
            try:
                names = crops(*job)
                for n, raw in zip(names, tsv_list(tess, folder, lang, list(names.values()), psm, tmp)):
                    out[n] = parse_words(raw) if raw is not None else None
            except Exception:
                # The parts of this page keep the text of the page read when its image fails.
                return
            finally:
                # The images of all pages of a long book would fill a small disk.
                for name in names.values():
                    os.remove(os.path.join(tmp, name))
        report.step('Reading unsure words again', 0.8)
        with ThreadPoolExecutor(workers()) as ex:
            list(report.counted(ex.map(read, pages.values()), len(pages)))
    return out
