# The book of one conversion from its book model: the HTML, the pictures and the OPF, in the same way for each route.

import os
import shutil
import tempfile
from calibre_plugins.pdf_ocr import report
from calibre_plugins.pdf_ocr.model import book_model, model_furniture, model_html, model_outline, model_writer


def convert(stream, options, log, lang_code, source, make):
    # Returns the OPF path and the book model; make(picture folder or None) gives the model, and source names the route in the saved model.
    from calibre.ebooks.metadata.meta import get_metadata
    from calibre.ebooks.metadata.opf2 import OPFCreator
    folder = os.getcwd()
    picture_dir = tempfile.mkdtemp(prefix='pdf_ocr_pictures_')
    try:
        pictures = None if options.no_images else picture_dir
        # A preview reads a temporary copy of some pages, so it neither loads nor writes the model of the PDF.
        preview = getattr(options, 'pdf_ocr_preview', False)
        loaded = None if preview else book_model.load(stream.name, lang_code, log, pictures, source)
        model = loaded or make(pictures)
        report.step('Finding the chapters and paragraphs', 0.96)
        # The HTML step changes roles, boxes and quote marks, but the saved model keeps the OCR result, so that new rules can use it.
        roles = [[(ln.role, ln.box, ln.text, list(ln.words), [wd.text for wd in ln.words]) for ln in page.lines] for page in model.pages]
        captions = [[p.caption for p in page.pictures] for page in model.pages]
        title = os.path.splitext(os.path.basename(stream.name))[0]
        # A preview copy has only some pages, so the bookmarks of the whole PDF point to wrong pages.
        outline = [] if preview else model_outline.useful(model_outline.read(stream.name), max((p.number for p in model.pages), default=0))
        try:
            text = model_html.render(model, title, log, outline)
        except Exception:
            # An error of the HTML step must not lose the OCR, so the book gets one paragraph for each line.
            log.exception('PDF OCR: the HTML book from the model failed, so the book has one paragraph for each OCR line')
            text = model_writer.plain(model, title)
            model.blocks = []
            try:
                # The page list needs the page offset, and the failed step possibly did not find it.
                if model.page_offset is None:
                    model_furniture.mark_numbered_heads(model)
            except Exception:
                log.exception('PDF OCR: the page offset search failed, so the book has no page list')
        if loaded is None and not preview:
            for page, page_roles, page_captions in zip(model.pages, roles, captions):
                for p, caption in zip(page.pictures, page_captions):
                    p.caption = caption
                for ln, (role, box, line_text, words, word_texts) in zip(page.lines, page_roles):
                    ln.role, ln.box, ln.text, ln.words = role, box, line_text, words
                    for wd, t in zip(words, word_texts):
                        wd.text = t
            # The model goes to the disk after the HTML step, so that it has the blocks, and before the pictures move.
            book_model.dump(model, stream.name, log, pictures)
        with open(os.path.join(folder, 'index.html'), 'wb') as f:
            f.write(text.encode('utf-8'))
        tables = {p.name for page in model.pages for p in page.pictures if p.kind == 'table' and p.rows}
        # A model of version 1.24.0 and older keeps a picture of each table, but the book shows the table as HTML.
        names = sorted(n for n in os.listdir(picture_dir) if n not in tables)
        for name in names:
            shutil.move(os.path.join(picture_dir, name), os.path.join(folder, name))
    finally:
        shutil.rmtree(picture_dir, ignore_errors=True)
    # The OPF is the same as the one of calibre's PDF Input, so the later steps of calibre see no difference.
    opf = OPFCreator(folder, get_metadata(stream, 'pdf'))
    opf.create_manifest([('index.html', None)] + [(name, None) for name in names])
    opf.create_spine(['index.html'])
    with open(os.path.join(folder, 'metadata.opf'), 'wb') as f:
        opf.render(f)
    return os.path.join(folder, 'metadata.opf'), model
