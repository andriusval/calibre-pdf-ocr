# Tesseract OCR engine: calibre's pdftoppm renders each page, the Tesseract program reads it, and calibre's reflow gets its lines.

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from xml.sax.saxutils import escape

# Book language (ISO 639-1) to the Tesseract language model.
LANG_TO_TESS = {
    'lt': 'lit', 'lv': 'lav', 'et': 'est', 'pl': 'pol', 'cs': 'ces', 'sk': 'slk', 'sl': 'slv',
    'hr': 'hrv', 'sr': 'srp', 'bs': 'bos', 'mk': 'mkd', 'bg': 'bul', 'ru': 'rus', 'uk': 'ukr',
    'be': 'bel', 'de': 'deu', 'fr': 'fra', 'es': 'spa', 'it': 'ita', 'pt': 'por', 'ca': 'cat',
    'nl': 'nld', 'sv': 'swe', 'da': 'dan', 'no': 'nor', 'nb': 'nor', 'nn': 'nor', 'fi': 'fin',
    'is': 'isl', 'hu': 'hun', 'ro': 'ron', 'tr': 'tur', 'el': 'ell', 'en': 'eng', 'ga': 'gle',
    'la': 'lat', 'eo': 'epo', 'vi': 'vie', 'ar': 'ara', 'he': 'heb', 'hi': 'hin', 'ta': 'tam',
    'te': 'tel', 'th': 'tha', 'zh': 'chi_sim', 'ja': 'jpn', 'ko': 'kor',
}
DEFAULT_LANG = 'eng'
DPI = 300
# pdftohtml XML, which calibre's reflow reads, gives positions in points multiplied by 1.5.
XML_ZOOM = 1.5
PX_TO_XML = 72 / DPI * XML_ZOOM
MIN_VERSION = 4
WINDOWS_DIRS = (r'C:\Program Files\Tesseract-OCR', r'C:\Program Files (x86)\Tesseract-OCR')
MAC_DIRS = ('/opt/homebrew/bin', '/usr/local/bin')
VERSION_RE = re.compile(r'tesseract\s+v?((\d+)\.(\d+)\S*)', re.I)

_found = {}


def _run(cmd, **kw):
    # calibre's popen hides the console window of a child process on Windows.
    from calibre.ebooks.pdf.pdftohtml import popen
    p = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **kw)
    out, err = p.communicate()
    if p.returncode != 0:
        raise RuntimeError(f"{os.path.basename(cmd[0])} failed with code {p.returncode}: "
                           f"{err.decode('utf-8', 'replace').strip()[:300]}")
    return out


def _version(path):
    try:
        out = _run([path, '--version'])
    except (OSError, RuntimeError):
        return None
    m = VERSION_RE.search(out.decode('utf-8', 'replace'))
    # The full version, for example 5.4.0.20240606, goes into the report of the conversion.
    return (int(m.group(2)), int(m.group(3)), m.group(1)) if m else None


def _candidates(setting):
    from calibre.constants import ismacos, iswindows
    exe = 'tesseract.exe' if iswindows else 'tesseract'
    if setting:
        # A bare program name, such as "tesseract", is looked up in PATH.
        setting = os.path.expanduser(setting)
        if os.path.isdir(setting):
            setting = os.path.join(setting, exe)
        yield shutil.which(setting) or setting
    found = shutil.which('tesseract')
    if found:
        yield found
    dirs = ()
    if iswindows:
        local = os.environ.get('LOCALAPPDATA', '')
        dirs = WINDOWS_DIRS + ((os.path.join(local, 'Programs', 'Tesseract-OCR'),) if local else ())
    elif ismacos:
        dirs = MAC_DIRS
    for d in dirs:
        yield os.path.join(d, exe)


def find_tesseract(setting=''):
    # Returns (path, version, from_setting) of a Tesseract program of version 4 or newer, or (None, None, False).
    if setting in _found:
        return _found[setting]
    for i, path in enumerate(_candidates(setting)):
        if os.path.isfile(path):
            version = _version(path)
            if version and version[0] >= MIN_VERSION:
                # Only a found program stays, so that a Tesseract installed later is found without a restart.
                _found[setting] = (path, version, bool(setting) and i == 0)
                return _found[setting]
    return None, None, False


def tess_lang(lang_code):
    return LANG_TO_TESS.get((lang_code or '').lower(), DEFAULT_LANG)


def _system_langs(tess):
    try:
        out = _run([tess, '--list-langs']).decode('utf-8', 'replace')
    except (OSError, RuntimeError):
        return set()
    return {line.strip() for line in out.splitlines()[1:] if line.strip()}


def tessdata_dir(plugin_path, tess, lang, log):
    # Returns the tessdata folder for the language: the pinned tessdata_best download, or None for Tesseract's own folder.
    from calibre_plugins.pdf_ocr import deps
    with zipfile.ZipFile(plugin_path) as z:
        manifest = json.loads(z.read('tessdata.json').decode('utf-8'))
    model = manifest['languages'].get(lang)
    if model is not None:
        folder = deps.deps_dir('tessdata')
        try:
            deps._download(model, os.path.join(folder, lang + '.traineddata'), log)
        except Exception as e:
            log.warn(f'PDF OCR: could not download the Tesseract model {lang}: {e}')
        else:
            from calibre_plugins.pdf_ocr import report
            commit = re.search(r'/([0-9a-f]{40})/', model.get('url', ''))
            report.note('Tesseract model', f"{lang} from tessdata_best@{commit.group(1)[:7] if commit else '?'}, "
                        f"SHA-256 {report.short_sha(model.get('sha256'))}")
            return folder
    if lang in _system_langs(tess):
        log.info(f'PDF OCR: Tesseract uses its own installed model {lang}')
        from calibre_plugins.pdf_ocr import report
        report.note('Tesseract model', f'{lang} installed with Tesseract')
        return None
    raise LookupError(f'PDF OCR: no Tesseract model for {lang}: the download failed and Tesseract has no such model')


def parse_tsv(raw):
    # Returns (image width, image height, lines); each line is (left, top, width, height, text) in pixels.
    width = height = 0
    lines = {}
    for row in raw.decode('utf-8', 'replace').splitlines()[1:]:
        cols = row.split('\t')
        if len(cols) < 12:
            continue
        level = cols[0]
        left, top, w, h = (int(c) for c in cols[6:10])
        if level == '1':
            width, height = max(width, left + w), max(height, top + h)
            continue
        text = cols[11].strip()
        if level != '5' or not text:
            continue
        key = tuple(int(c) for c in cols[1:5])
        line = lines.setdefault(key, [left, top, left + w, top + h, []])
        line[0], line[1] = min(line[0], left), min(line[1], top)
        line[2], line[3] = max(line[2], left + w), max(line[3], top + h)
        line[4].append(text)
    out = [(x0, y0, x1 - x0, y1 - y0, ' '.join(words)) for x0, y0, x1, y1, words in lines.values()]
    out.sort(key=lambda line: (line[1], line[0]))
    return width, height, out


def _ocr_page(job):
    pdftoppm, tess, tessdata, lang, page, tmp = job
    # Relative names in the temporary folder avoid problems with non-ASCII paths on Windows, as calibre does for pdftohtml.
    base = f'p{page}'
    _run([pdftoppm, '-q', '-r', str(DPI), '-gray', '-png', '-singlefile', '-f', str(page), '-l', str(page),
          'src.pdf', base], cwd=tmp)
    cmd = [tess, base + '.png', 'stdout', '-l', lang, '--psm', '3']
    if tessdata:
        cmd[3:3] = ['--tessdata-dir', tessdata]
    # Pages run in parallel, so each Tesseract run uses one thread.
    env = dict(os.environ, OMP_THREAD_LIMIT='1')
    # The tsv config file is not in a downloaded tessdata folder, so the TSV output is set with variables.
    cmd += ['-c', 'tessedit_create_tsv=1', '-c', 'tessedit_create_txt=0']
    try:
        return page, parse_tsv(_run(cmd, env=env, cwd=tmp))
    finally:
        os.remove(os.path.join(tmp, base + '.png'))


def _font_sizes(pages):
    # Body lines vary in height with descenders and marks, so lines near the median height share one size and stay one paragraph style.
    heights = sorted(line[3] for _, (_, _, lines) in pages for line in lines)
    median = heights[len(heights) // 2] if heights else 0

    def size(h):
        ratio = h / median if median else 1
        h = median if 0.8 <= ratio <= 1.25 else h
        # A text line box is about 1.2 times the font size; pdftohtml gives the font size with its zoom of 1.5.
        return max(4, round(h * PX_TO_XML / 1.2))
    return size, median


def _anchor(raw, anchors, tol):
    # An anchor follows a margin that moves slowly down a skewed page; a jump larger than tol, as an indent, starts a new one.
    for anchor in anchors:
        if abs(raw - anchor[1]) <= tol:
            anchor[1] = raw
            return anchor[0]
    anchors.insert(0, [raw, raw])
    return raw


def _snap_edges(lines, median):
    # calibre joins two lines into a paragraph only if their left edges are within 2 units; OCR boxes move by a few pixels.
    tol = max(8, round(median * 0.15))
    lefts, rights, out = [], [], []
    for x, y, w, h, t in lines:
        left, right = _anchor(x, lefts, tol), _anchor(x + w, rights, tol)
        out.append((left, y, max(1, right - left), h, t))
    return out


def _compress_indents(lines):
    # calibre takes an indent of more than 0.10 of the text width as no indent, so wide indents become 0.06; their order stays.
    counts = {}
    for line in lines:
        counts[line[0]] = counts.get(line[0], 0) + 1
    common = [x for x, n in counts.items() if n >= 2] or list(counts)
    margin = min(common)
    width = max(line[0] + line[2] for line in lines) - margin
    indents = [x - margin for x in counts if 0 < x - margin <= 0.15 * width]
    if width <= 0 or not indents or max(indents) <= 0.08 * width:
        return lines
    factor = 0.06 * width / max(indents)

    def move(x):
        return margin + round((x - margin) * factor) if 0 < x - margin <= 0.15 * width else x
    # The right edge stays, so that a full line still reaches the right margin.
    return [(move(x), y, x + w - move(x), h, t) for x, y, w, h, t in lines]


def to_xml(pages):
    # pages: list of (page number, (width, height, lines)); the result is pdftohtml XML for calibre's reflow.
    size_of, median = _font_sizes(pages)
    fonts, out = {}, ['<?xml version="1.0" encoding="UTF-8"?>', '<pdf2xml producer="calibre-pdf-ocr tesseract">']
    for number, (width, height, lines) in pages:
        lines = _snap_edges(lines, median)
        if lines:
            lines = _compress_indents(lines)
        # calibre joins only lines wider than 0.45 of the page, so the page of a scan with wide margins is cut to its text.
        offset, right = 0, width
        if lines:
            x0, x1 = min(line[0] for line in lines), max(line[0] + line[2] for line in lines)
            # A printed page has margins of about 15 % of the text width, and the last line of a paragraph must stay short.
            margin = round((x1 - x0) * 0.15)
            offset = max(0, x0 - margin)
            right = min(width, x1 + margin)
        out.append(f'<page number="{number}" position="absolute" top="0" left="0" '
                   f'height="{round(height * PX_TO_XML)}" width="{round((right - offset) * PX_TO_XML)}">')
        specs, texts = [], []
        for left, top, w, h, text in lines:
            left -= offset
            size = size_of(h)
            if size not in fonts:
                fonts[size] = len(fonts)
                specs.append(f'<fontspec id="{fonts[size]}" size="{size}" family="Times" color="#000000"/>')
            texts.append(f'<text top="{round(top * PX_TO_XML)}" left="{round(left * PX_TO_XML)}" '
                         f'width="{round(w * PX_TO_XML)}" height="{size}" '
                         f'font="{fonts[size]}">{escape(text)}</text>')
        out.extend(specs + texts)
        out.append('</page>')
    out.append('</pdf2xml>')
    return '\n'.join(out).encode('utf-8')


def page_count(folder):
    # pdfinfo reads src.pdf in the folder, by its relative name.
    from calibre.ebooks.metadata.pdf import get_tools
    out = _run([get_tools()[0], '-enc', 'UTF-8', 'src.pdf'], cwd=folder).decode('utf-8', 'replace')
    m = re.search(r'^Pages:\s+(\d+)', out, re.M)
    if not m:
        raise RuntimeError('PDF OCR: pdfinfo gave no page count')
    return int(m.group(1))


def ocr_xml(plugin_path, tess, pdf_path, lang_code, log, workers=None):
    from calibre.ebooks.metadata.pdf import get_tools
    lang = tess_lang(lang_code)
    tessdata = tessdata_dir(plugin_path, tess, lang, log)
    workers = workers or max(1, min(4, (os.cpu_count() or 2) - 1))
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_tess_') as tmp:
        # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
        shutil.copyfile(pdf_path, os.path.join(tmp, 'src.pdf'))
        if tessdata:
            # The model folder is in the calibre settings, which can have a non-ASCII path, so Tesseract gets a copy.
            os.makedirs(os.path.join(tmp, 'tessdata'))
            shutil.copyfile(os.path.join(tessdata, lang + '.traineddata'), os.path.join(tmp, 'tessdata', lang + '.traineddata'))
            tessdata = 'tessdata'
        count = page_count(tmp)
        log.info(f'PDF OCR: Tesseract ({lang}) reads {count} pages with {workers} parallel runs')
        jobs = [(get_tools()[1], tess, tessdata, lang, n, tmp) for n in range(1, count + 1)]
        pages, failed = [], []
        started = time.monotonic()
        with ThreadPoolExecutor(workers) as ex:
            futures = [ex.submit(_ocr_page, job) for job in jobs]
            for n, fut in enumerate(futures, 1):
                try:
                    pages.append(fut.result())
                except Exception as e:
                    # One bad page must not discard the OCR text of all other pages.
                    log.error(f'PDF OCR: Tesseract failed on page {n}: {e}')
                    failed.append(n)
    from calibre_plugins.pdf_ocr import report
    seconds = time.monotonic() - started
    report.note('Tesseract pages', f"{count} pages with {workers} parallel runs, {seconds:.1f} s "
                f"({seconds / max(1, count):.1f} s per page), failed: {', '.join(map(str, failed)) or 'none'}")
    if failed and len(failed) == count:
        raise ValueError(f'PDF OCR: Tesseract failed on all {count} pages, see the log for the errors.')
    if failed:
        log.warn(f"PDF OCR: Tesseract failed on {len(failed)} of {count} pages: {', '.join(map(str, failed))}")
    return to_xml(pages)


def convert(plugin, stream, options, file_ext, log, accelerators, tess, lang_code):
    # calibre's PDF Input reflows the OCR lines as it reflows the XML of pdftohtml, with the calibre engine.
    from calibre.ebooks.conversion.plugins.pdf_input import PDFInput
    from calibre.ebooks.pdf import pdftohtml as pdftohtml_module
    xml = ocr_xml(plugin.plugin_path, tess, stream.name, lang_code, log)
    original, engine = pdftohtml_module.pdftohtml, options.pdf_engine

    def ocr_pdftohtml(output_dir, pdf_path, no_images, as_xml=False):
        with open(os.path.join(output_dir, 'index.xml'), 'wb') as f:
            f.write(xml)

    pdftohtml_module.pdftohtml = ocr_pdftohtml
    options.pdf_engine = 'calibre'
    try:
        return PDFInput.convert(plugin, stream, options, file_ext, log, accelerators)
    finally:
        pdftohtml_module.pdftohtml = original
        options.pdf_engine = engine
