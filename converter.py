"""PDF Oxide conversion logic — text extraction, OCR, HTML generation."""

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
    log.info("No book language detected, defaulting to English.")
    return 'en'


def _text_to_html(text):
    """Convert plain OCR text to simple HTML paragraphs."""
    escaped = html_mod.escape(text)
    paragraphs = escaped.split('\n\n')
    return ''.join(
        f'<p>{p.replace(chr(10), "<br/>")}</p>'
        for p in paragraphs if p.strip()
    )


def _create_ocr_engine(pdf_oxide, log, lang_code='en'):
    """Create and return an OcrEngine, or None if unavailable."""
    from calibre_plugins.pdf_oxide import deps

    if not deps.has_ocr():
        log.warn("OCR not available in this pdf_oxide build.")
        return None

    lang_folder = deps.LANG_TO_OCR.get(lang_code, 'latin')
    log.info(f"OCR language: {lang_code} → model: {lang_folder}")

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
            config=pdf_oxide.OcrConfig(use_v5=False),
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


def _extract_html_standard(doc, page_count, options, log):
    """Standard text extraction path (no OCR)."""
    include_images = getattr(options, 'pdf_oxide_images', 'none') != 'none'
    embed_images = getattr(options, 'pdf_oxide_images', 'none') == 'embed'
    detect_headings = getattr(options, 'pdf_oxide_detect_headings', True)
    page_by_page = getattr(options, 'pdf_oxide_page_by_page', True)

    img_dir = None
    if include_images and not embed_images:
        img_dir = os.path.join(os.getcwd(), 'images')
        os.makedirs(img_dir, exist_ok=True)

    log.info(f"Options: images={getattr(options, 'pdf_oxide_images', 'none')}, "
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
            parts.append(page_html)
        return ''.join(parts)
    else:
        return doc.to_html_all(
            detect_headings=detect_headings,
            include_images=include_images,
            embed_images=embed_images,
            image_output_dir=img_dir,
        )


def _extract_html_ocr(doc, page_count, engine, log):
    """OCR extraction path."""
    html_parts = []
    for i in range(page_count):
        log.info(f"OCR page {i + 1}/{page_count}...")
        text = doc.extract_text_ocr(page=i, engine=engine)
        if text.strip():
            html_parts.append(_text_to_html(text))
    return '<hr/>'.join(html_parts)


def _postprocess_with_cleanup(doc, page_count, log):
    """Run span-based cleanup for proper paragraphs, page number removal, etc."""
    from calibre_plugins.pdf_oxide.cleanup import process_document, paragraphs_to_html
    log.info("Post-processing: building clean paragraphs from spans...")
    paragraphs, body_font_size = process_document(doc)
    log.info(f"Post-processing: {len(paragraphs)} paragraphs (body font: {body_font_size}pt)")
    html = paragraphs_to_html(paragraphs, body_font_size, title='PDF')
    # Extract just the <body> content
    import re
    m = re.search(r'<body>\s*(.*?)\s*</body>', html, re.DOTALL)
    return m.group(1) if m else html


def run_conversion(plugin, stream, options, file_ext, log):
    """Main conversion entry point — called from PDFOxidePlugin.convert()."""
    from calibre.ebooks.metadata.opf2 import OPFCreator
    from calibre.ebooks.metadata.meta import get_metadata
    from calibre_plugins.pdf_oxide import deps

    pdf_oxide = deps.load_pdf_oxide(plugin, log)

    pdf_path = stream.name
    log.info(f"Parsing PDF: {pdf_path}")

    doc = pdf_oxide.PdfDocument(pdf_path)
    page_count = doc.page_count()
    log.info(f"PDF has {page_count} pages")

    lang_code = _get_book_lang(options, log)
    force_ocr = getattr(options, 'pdf_oxide_force_ocr', False)

    has_text_layer = not _detect_needs_ocr(doc, page_count, log)
    needs_ocr = force_ocr or not has_text_layer
    ocr_used = False

    if needs_ocr:
        if force_ocr:
            log.info("Force OCR enabled.")
        else:
            log.info("Very little text detected — attempting OCR...")
        engine = _create_ocr_engine(pdf_oxide, log, lang_code)
        if engine:
            html_body = _extract_html_ocr(doc, page_count, engine, log)
            ocr_used = True
        else:
            log.warn("OCR not available — falling back to standard extraction.")
            html_body = _extract_html_standard(doc, page_count, options, log)
    else:
        log.info("Text layer detected. Using standard extraction...")
        html_body = _extract_html_standard(doc, page_count, options, log)

    # Post-process: rebuild paragraphs from the text layer's spans, remove
    # page numbers. Without a usable text layer the spans are empty, so OCR
    # output must be kept as is.
    if ocr_used and not has_text_layer:
        log.info("No usable text layer — keeping OCR output.")
    else:
        try:
            cleaned = _postprocess_with_cleanup(doc, page_count, log)
        except Exception as e:
            log.warn(f"Post-processing failed, using raw extraction: {e}")
        else:
            if cleaned.strip():
                html_body = cleaned
            else:
                log.warn("Post-processing produced no text, using raw extraction.")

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
