"""PDF OCR Converter conversion logic — text extraction, OCR, HTML generation."""

import os
import html as html_mod


def _get_book_lang(options, log):
    """Extract ISO 639-1 language code from Calibre conversion options."""
    lang = getattr(options, 'language', None)
    if not lang:
        opf_path = getattr(options, 'read_metadata_from_opf', None)
        if opf_path and os.path.exists(opf_path):
            try:
                from calibre.ebooks.metadata.opf2 import OPF
                opf = OPF(opf_path)
                # Calibre puts the interface language into the OPF when the book has no language.
                if not getattr(opf, 'languages_are_fallback', False):
                    lang = opf.language
            except Exception:
                pass
    if lang:
        lang = lang.strip().lower()
        if len(lang) > 3:
            from calibre.utils.localization import lang_as_iso639_1
            try:
                lang = lang_as_iso639_1(lang) or lang
            except Exception:
                pass
        if len(lang) == 3:
            from calibre.utils.localization import lang_as_iso639_1
            try:
                lang = lang_as_iso639_1(lang) or lang[:2]
            except Exception:
                lang = lang[:2]
        log.info(f"Book language: {lang}")
        return lang
    log.info("Book language: none in the metadata")
    return None


def _text_to_html(text):
    """Convert plain OCR text to simple HTML paragraphs."""
    escaped = html_mod.escape(text)
    paragraphs = escaped.split('\n\n')
    return ''.join(
        f'<p>{p.replace(chr(10), "<br/>")}</p>'
        for p in paragraphs if p.strip()
    )


def _create_ocr_engine(pdf_oxide, log, lang_code=None, ocr_language='auto'):
    """Create and return an OcrEngine, or None if unavailable."""
    from calibre_plugins.pdf_ocr import deps

    if not deps.has_ocr():
        log.warn("OCR not available in this pdf_oxide build.")
        return None

    lang_folder = deps.ocr_model_for(lang_code, ocr_language)
    log.info(f"OCR language: {lang_code}, setting {ocr_language} → model: {lang_folder}")

    try:
        det_path, rec_path, dict_path = deps.ocr_model_paths(lang_folder, log)
    except Exception as e:
        log.error(f"Failed to download OCR models for '{lang_folder}': {e}")
        return None

    try:
        engine = pdf_oxide.OcrEngine(
            det_model_path=det_path,
            rec_model_path=rec_path,
            dict_path=dict_path,
            config=pdf_oxide.OcrConfig(),
        )
        log.info(f"OCR engine loaded ({lang_folder}).")
        return engine
    except Exception as e:
        log.error(f"Failed to initialize OCR engine: {e}")
        return None


def _detect_needs_ocr(doc, page_count, log):
    """Sample pages to determine if OCR is needed."""
    sample_pages = {0}
    if page_count > 5:
        sample_pages.add(4)
    if page_count > 10:
        sample_pages.add(page_count // 2)
    if page_count > 20:
        sample_pages.add(page_count * 3 // 4)

    preview_text = ''
    for i in sorted(sample_pages):
        preview_text += doc.extract_text(i)

    text_len = len(preview_text.strip())
    log.info(f"Text detection: {text_len} chars from {len(sample_pages)} sample pages")
    return text_len < 50


def _body_of(markup):
    """Inner <body> content if markup is a full HTML document."""
    import re
    m = re.search(r'<body[^>]*>(.*?)</body>', markup, re.DOTALL | re.IGNORECASE)
    return m.group(1) if m else markup


def _extract_html_standard(doc, page_count, options, log):
    """Standard text extraction path (no OCR)."""
    include_images = getattr(options, 'pdf_ocr_images', 'none') != 'none'
    embed_images = getattr(options, 'pdf_ocr_images', 'none') == 'embed'
    detect_headings = getattr(options, 'pdf_ocr_detect_headings', False)
    page_by_page = getattr(options, 'pdf_ocr_page_by_page', False)

    img_dir = None
    if include_images and not embed_images:
        img_dir = os.path.join(os.getcwd(), 'images')
        os.makedirs(img_dir, exist_ok=True)

    log.info(f"Options: images={getattr(options, 'pdf_ocr_images', 'none')}, "
             f"headings={detect_headings}, page_by_page={page_by_page}")

    if page_by_page:
        parts = []
        for i in range(page_count):
            log.info(f"Extracting page {i + 1}/{page_count}...")
            page_html = doc.to_html(
                i,
                detect_headings=detect_headings,
                include_images=include_images,
                embed_images=embed_images,
                image_output_dir=img_dir,
            )
            parts.append(_body_of(page_html))
        return ''.join(parts)
    else:
        return _body_of(doc.to_html_all(
            detect_headings=detect_headings,
            include_images=include_images,
            embed_images=embed_images,
            image_output_dir=img_dir,
        ))


def _extract_html_ocr(doc, page_count, engine, log):
    """OCR extraction path."""
    html_parts = []
    failed = []
    for i in range(page_count):
        log.info(f"OCR page {i + 1}/{page_count}...")
        try:
            text = doc.extract_text_ocr(page=i, engine=engine)
        except Exception as e:
            # One bad page must not discard the OCR text of all other pages.
            log.error(f"OCR failed on page {i + 1}: {e}")
            failed.append(i + 1)
            continue
        if text.strip():
            html_parts.append(_text_to_html(text))
    if failed:
        if len(failed) == page_count:
            raise ValueError(f"PDF OCR: OCR failed on all {page_count} pages, see the log for the errors.")
        log.warn(f"OCR failed on {len(failed)} of {page_count} pages: {', '.join(map(str, failed))}")
    return '<hr/>'.join(html_parts)


def _page_count(doc):
    """doc.page_count is an attribute in pdf_oxide >= 0.3.55 (int() works);
    older versions only have the doc.page_count() method."""
    pc = doc.page_count
    return int(pc() if callable(pc) and not hasattr(pc, '__int__') else pc)


def run_conversion(plugin, stream, options, file_ext, log):
    """Main conversion entry point — called from PDFOCRPlugin.convert()."""
    from calibre.ebooks.metadata.opf2 import OPFCreator
    from calibre.ebooks.metadata.meta import get_metadata
    from calibre_plugins.pdf_ocr import deps

    pdf_oxide = deps.load_pdf_oxide(plugin, log)

    pdf_path = stream.name
    log.info(f"Parsing PDF: {pdf_path}")

    doc = pdf_oxide.PdfDocument(pdf_path)
    page_count = _page_count(doc)
    log.info(f"PDF has {page_count} pages")
    if page_count == 0:
        raise ValueError(f"PDF OCR: the PDF has no pages: {pdf_path}")

    lang_code = _get_book_lang(options, log)
    force_ocr = getattr(options, 'pdf_ocr_force_ocr', False)

    needs_ocr = force_ocr or _detect_needs_ocr(doc, page_count, log)

    if needs_ocr:
        if force_ocr:
            log.info("Force OCR enabled.")
        else:
            log.info("Very little text detected — attempting OCR...")
        engine = _create_ocr_engine(pdf_oxide, log, lang_code,
                                    getattr(options, 'pdf_ocr_language', 'auto'))
        if engine:
            html_body = _extract_html_ocr(doc, page_count, engine, log)
        elif force_ocr:
            log.warn("OCR not available — falling back to standard extraction.")
            html_body = _extract_html_standard(doc, page_count, options, log)
        else:
            # Without OCR, a scanned PDF gives an empty book that looks like a good result.
            raise ValueError(
                "PDF OCR: the PDF has no text layer and OCR is not available. "
                "Make sure that the OCR models can download, see the log for the error.")
    else:
        log.info("Text layer detected. Using standard extraction...")
        html_body = _extract_html_standard(doc, page_count, options, log)

    # Write output
    with open('index.html', 'w', encoding='utf-8') as f:
        f.write(
            '<html xmlns="http://www.w3.org/1999/xhtml">'
            '<head><title>PDF</title></head>'
            f'<body>{html_body}</body></html>'
        )

    # Build manifest
    manifest = [('index.html', None)]
    img_dir = os.path.join(os.getcwd(), 'images')
    if os.path.isdir(img_dir):
        for img_name in sorted(os.listdir(img_dir)):
            manifest.append((os.path.join('images', img_name), None))

    mi = get_metadata(stream, 'pdf')
    opf = OPFCreator(os.getcwd(), mi)
    opf.create_manifest(manifest)
    opf.create_spine(['index.html'])
    with open('metadata.opf', 'wb') as opffile:
        opf.render(opffile)

    return os.path.join(os.getcwd(), 'metadata.opf')
