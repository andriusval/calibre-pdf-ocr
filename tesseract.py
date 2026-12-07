# Tesseract OCR engine: calibre's pdftoppm renders each page, the Tesseract program reads it, and calibre's reflow gets its lines.

import collections
import glob
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from xml.sax.saxutils import escape

from calibre_plugins.pdf_ocr import fontstyle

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
# A damaged PDF can make a tool hang, so a page tool stops after PAGE_TIMEOUT and a whole-book tool after TOOL_TIMEOUT.
PAGE_TIMEOUT = 120
TOOL_TIMEOUT = 600
# A PDF can give a huge page size; above this many pixels, the page renders at a lower DPI.
MAX_PAGE_PIXELS = 60_000_000
MAX_WORKERS = 8
# Tesseract before 5.5 drops some text lines on each read, so on Windows the plugin prefers its own newer build.
RECOMMENDED_VERSION = (5, 5)
# The Tesseract zip is about 40 MB, so a second conversion waits longer for it than for a dictionary.
TESSERACT_LOCK_WAIT = 300
WINDOWS_DIRS = (r'C:\Program Files\Tesseract-OCR', r'C:\Program Files (x86)\Tesseract-OCR')
MAC_DIRS = ('/opt/homebrew/bin', '/usr/local/bin')
# Tesseract marks a picture as a block without words; a smaller block is a rule, a speck or an ornament, in inches.
PICTURE_MIN_SIDE = 0.4
PICTURE_MIN_AREA = 1.0
# A block with more letters than this is text that Tesseract did not read, not a picture with a few misread marks.
PICTURE_MAX_LETTERS = 20
PICTURE_JPEG_QUALITY = 85
# The top and the bottom share of a page where a running head or a page number can stay upright on a turned page.
MARGIN_BAND = 0.12
# Text on its side gives marks with a low confidence, so only a clear line counts as an upright margin line.
MARGIN_MIN_CONF = 80
# A block nearer than this to the page edge, in inches, or longer than this many times its width, is a scan border.
PICTURE_EDGE = 0.1
PICTURE_MAX_RATIO = 12
# A picture that starts this part of the text width from a margin is at that margin, as books indent pictures a little.
PICTURE_MARGIN = 0.1
# Cells of 1/50 inch are fast, and they are small enough that a picture does not join the text near it.
INK_CELL = 1 / 50
# One dark pixel can be dust, so a cell must have this many dark pixels to have ink.
INK_MIN_PIXELS = 2
# A dark pixel is darker than the paper by this value, and never lighter than INK_MAX_GRAY.
INK_CONTRAST = 60
INK_MAX_GRAY = 140
# Ink nearer than this to a read word, in inches, belongs to the text: punctuation, accents and underlines.
INK_TEXT_MARGIN = 0.12
# Marks that Tesseract reads from a picture have a low confidence, so a word needs this confidence to be text.
INK_WORD_CONF = 40
# A scan border is a dark strip along a page edge, at most this wide in inches, with ink in this part of its length.
INK_BORDER_WIDTH = 0.6
INK_BORDER_FILL = 0.7
# Text remains and thin rules fill less of their box with ink cells than a picture does.
INK_MIN_FILL = 0.15
# A box of short lines with this mean confidence is a table with shaded cells, and it stays text.
TABLE_MIN_CONF = 85
# A text line in a picture box with this many words is body text around the picture, so the picture gets the paper colour there.
PICTURE_TEXT_WORDS = 3
# A picture box that is more than this part text is a text block that Tesseract read with low confidence.
PICTURE_MAX_TEXT = 0.75
# The errors of the picture search, which the page threads add and the conversion log shows.
PICTURE_ERRORS = []
TABLE_ERRORS = []
STYLE_ERRORS = []
# The tables of the last conversion by picture name: (rows, ruled).
TABLES = {}
# The captions of the pictures by picture name; the HTML repair puts each caption after its picture.
CAPTIONS = {}
# The printed page number is the PDF page minus this offset, up to the last numbered PDF page; None when no clear offset.
PAGE_OFFSET = {'offset': None, 'last': None}
# Pairs (last words of a line, first words of the next line) where the paragraph goes on, also across a page break.
JOINED_LINES = set()
# Pairs (last words of a line, first words of the next line) of verse, where calibre must not join the lines.
VERSE_LINES = []
# The PDF pages that Tesseract turned upright or kept as pictures, by state, for the report of the pages to check.
PAGE_STATES = {}
# The paper colour covers the text line and this part of its height above and below it, so the gaps between lines go too.
PICTURE_TEXT_PAD = 0.6
# A caption is a short text at most this many line heights above or below its picture.
CAPTION_GAP = 1.5
CAPTION_WORDS = 8
CAPTION_WIDTH = 0.8
# A running head is short, and a book has it on many pages.
HEAD_MAX_WORDS = 10
MIN_HEADS = 3
# A running head without a readable page number has the same gap to the text as the heads with a page number.
HEAD_GAP = 0.7
# A line at least this part of the widest line on the page is a full line, which gives the line pitch.
FULL_LINE = 0.6
# A gap of about two line pitches between text lines is a dropped line; a larger gap is a section break.
GAP_MIN, GAP_MAX = 1.7, 2.6
# Specks in an empty gap give boxes with one letter or none; a short reply such as "No." has two.
MIN_LOST_LINE_LETTERS = 2
# The cut edge of a line gives marks with a low confidence, but Tesseract reads a dropped line clearly.
LOST_LINE_MIN_CONF = 60
# A text layer line is in the OCR text when an OCR line covers this part of its height.
LAYER_OVERLAP = 0.4
# Line heights from this part of the median to BODY_MAX of it are body text; descenders and marks change the box height.
BODY_MIN, BODY_MAX = 0.6, 1.4
# Heading heights within this part of each other are one heading size.
HEADING_TOLERANCE = 0.15
HEADING_LEVELS = 3
# Offsets up to this part of the text width are indents; a larger offset is text in the centre or at the right.
INDENT_ZONE = 0.15
INDENT_TARGET = 0.06
MIN_CLUSTER_LINES = 3
# A page with fewer lines, such as a title page, does not set the margins of the book.
MIN_PAGE_LINES = 5
# A footnote line is smaller than the body text, and a footnote starts with a number or a sign as its mark.
NOTE_HEIGHT = 0.85
NOTE_MIN_CHARS = 8
MARK_CHARS = 3
# An invisible character that the HTML repair removes; it only keeps a picture in its place.
MARK = '\u2063'
# A page with text words but this low mean confidence is not text: a rotated page, a map or handwriting.
UNREADABLE_CONF = 50
UNREADABLE_MIN_WORDS = 10
# Tesseract OSD gives a random rotation for a page with little text, so only a clear answer turns the page.
OSD_MIN_CONF = 5
# OSD script names of the scripts that have one model in LANG_TO_TESS; Latin and Cyrillic need the frequent words.
SCRIPT_LANG = {'Greek': 'el', 'Arabic': 'ar', 'Hebrew': 'he', 'Han': 'zh', 'Japanese': 'ja', 'Hangul': 'ko',
               'Thai': 'th', 'Devanagari': 'hi', 'Tamil': 'ta', 'Telugu': 'te'}
# Below this share of frequent words of any Latin language, the sample is likely another script.
SCRIPT_CHECK_SHARE = 0.05
# The English model reads a Latin script with a mean confidence above 90, and another script below 60.
SCRIPT_CHECK_CONF = 75
LANG_SAMPLE_PLACES = (0.3, 0.4, 0.5, 0.6, 0.7)
NOTE_MARK = re.compile(r'^(\d{1,3}|[*†‡§])[ .)]*[^\W\d_]')
VERSION_RE = re.compile(r'tesseract\s+v?((\d+)\.(\d+)\S*)', re.I)

_found = {}


def _run(cmd, timeout=TOOL_TIMEOUT, **kw):
    # calibre's popen hides the console window of a child process on Windows.
    from calibre.ebooks.pdf.pdftohtml import popen
    p = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **kw)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise RuntimeError(f'{os.path.basename(cmd[0])} took more than {timeout} s, so the plugin stopped it')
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


def bundled_info(plugin_path):
    # tesseract_bin.json pins the portable Windows build of the fork andriusval/tesseract to a SHA-256.
    with zipfile.ZipFile(plugin_path) as z:
        return json.loads(z.read('tesseract_bin.json').decode('utf-8'))


def pe_imports(path):
    # Returns the DLL names that a Windows program or DLL imports, from the import table of its PE header.
    import struct
    with open(path, 'rb') as f:
        data = f.read()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    sections, opt_size = struct.unpack_from('<H', data, pe + 6)[0], struct.unpack_from('<H', data, pe + 20)[0]
    opt = pe + 24
    import_rva = struct.unpack_from('<I', data, opt + (112 if struct.unpack_from('<H', data, opt)[0] == 0x20b else 96) + 8)[0]
    table = [struct.unpack_from('<8sIIII', data, opt + opt_size + i * 40) for i in range(sections)]

    def offset(rva):
        for _, vsize, vaddr, rsize, raw in table:
            if vaddr <= rva < vaddr + max(vsize, rsize):
                return rva - vaddr + raw
        raise ValueError(f'RVA {rva:#x} is in no section of {path}')
    names, pos = [], offset(import_rva)
    while True:
        name_rva = struct.unpack_from('<I', data, pos + 12)[0]
        if not name_rva:
            return names
        start = offset(name_rva)
        names.append(data[start:data.index(b'\0', start)].decode('ascii'))
        pos += 20


def prune_tesseract(folder, log):
    # The ZIP has the files of the official installer; OCR needs only tesseract.exe and its DLLs, about half of them.
    try:
        files = {name.lower(): name for name in os.listdir(folder)}
        needed, todo = {'tesseract.exe'}, ['tesseract.exe']
        while todo:
            for dll in pe_imports(os.path.join(folder, files[todo.pop()])):
                if dll.lower() in files and dll.lower() not in needed:
                    needed.add(dll.lower())
                    todo.append(dll.lower())
    except Exception as e:
        log.warn(f'PDF OCR: could not read the DLL imports of Tesseract, so all its files stay: {e}')
        return
    removed = 0
    for low, name in files.items():
        if low.endswith(('.exe', '.dll', '.html')) and low not in needed:
            os.remove(os.path.join(folder, name))
            removed += 1
    for jar in glob.glob(os.path.join(folder, 'tessdata', '*.jar')):
        # The jar files are for the ScrollView viewer of the training tools.
        os.remove(jar)
        removed += 1
    log.info(f'PDF OCR: removed {removed} files that OCR does not use from the Tesseract folder')


def bundled_tesseract(plugin_path, log, download=True):
    # Returns the path of the plugin's own Tesseract on Windows, after a download if needed, or None.
    from calibre.constants import iswindows
    if not iswindows:
        return None
    from calibre_plugins.pdf_ocr import deps
    info = bundled_info(plugin_path)
    # Only a ZIP archive can be extracted without a program; an installer would need administrator rights.
    if info.get('archive', 'zip') != 'zip':
        log.warn(f"PDF OCR: tesseract_bin.json gives the archive type {info.get('archive')}, which this plugin cannot use")
        return None
    folder = deps.deps_dir('tesseract')
    target = os.path.join(folder, info['folder'])
    exe = os.path.join(target, 'tesseract.exe')
    marker = os.path.join(target, '.pdf_ocr_sha256')

    def ready():
        try:
            with open(marker, encoding='ascii') as f:
                return f.read().strip() == info['sha256'] and os.path.isfile(exe)
        except OSError:
            return False
    if ready() or not download:
        return exe if ready() else None
    lock = os.path.join(folder, '.pdf_ocr_download.lock')
    fd = deps.take_lock(lock, log, 'Tesseract program', wait=TESSERACT_LOCK_WAIT)
    if fd is None:
        return exe if ready() else None
    archive = os.path.join(folder, info['folder'] + '.zip')
    tmp = f'{target}.part-{os.getpid()}'
    try:
        if ready():
            return exe
        log.info(f"PDF OCR: the plugin downloads Tesseract {info['version']} for Windows ({info['size'] // 1000000} MB)")
        deps._download(info, archive, log)
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        prune_tesseract(os.path.join(tmp, info['folder']), log)
        # The folder appears in one rename, so a second conversion never sees a half extracted Tesseract.
        shutil.rmtree(target, ignore_errors=True)
        os.replace(os.path.join(tmp, info['folder']), target)
        with open(marker, 'w', encoding='ascii') as f:
            f.write(info['sha256'])
        return exe
    except Exception as e:
        log.warn(f"PDF OCR: could not download Tesseract {info['version']}: {e}")
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        for path in (archive, archive + '.sha256'):
            if os.path.exists(path):
                os.remove(path)
        deps.release_lock(fd, lock)


def tess_lang(lang_code):
    return LANG_TO_TESS.get((lang_code or '').lower(), DEFAULT_LANG)


def _system_langs(tess):
    try:
        out = _run([tess, '--list-langs']).decode('utf-8', 'replace')
    except (OSError, RuntimeError):
        return set()
    return {line.strip() for line in out.splitlines()[1:] if line.strip()}


def tessdata_dir(plugin_path, tess, lang, log, variant='fast'):
    # Returns the tessdata folder for the language: the pinned download of the variant, or None for Tesseract's own folder.
    from calibre_plugins.pdf_ocr import deps
    with zipfile.ZipFile(plugin_path) as z:
        manifest = json.loads(z.read(f'tessdata_{variant}.json').decode('utf-8'))
    model = manifest['languages'].get(lang)
    if model is not None:
        # Each variant has its own folder, as the models of both variants have the same file names.
        folder = deps.deps_dir(f'tessdata_{variant}')
        try:
            deps._download(model, os.path.join(folder, lang + '.traineddata'), log)
        except Exception as e:
            log.warn(f'PDF OCR: could not download the Tesseract model {lang}: {e}')
        else:
            from calibre_plugins.pdf_ocr import report
            source = re.search(r'/(tessdata\w*)/([0-9a-f]{40})/', model.get('url', ''))
            report.note('Tesseract OSD model' if lang == 'osd' else 'Tesseract model', f"{lang} from {source.group(1) + '@' + source.group(2)[:7] if source else '?'}, "
                        f"SHA-256 {report.short_sha(model.get('sha256'))}")
            return folder
    if lang in _system_langs(tess):
        log.info(f'PDF OCR: Tesseract uses its own installed model {lang}')
        from calibre_plugins.pdf_ocr import report
        report.note('Tesseract model', f'{lang} installed with Tesseract')
        return None
    raise LookupError(f'PDF OCR: no Tesseract model for {lang}: the download failed and Tesseract has no such model')


def parse_tsv(raw, page=None):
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
        line[4].append((text, (left, top, w, h)))
    out = []
    for x0, y0, x1, y1, words in lines.values():
        text = ' '.join(t for t, _ in words)
        if page is not None:
            found = fontstyle.measure_line(page, [box for _, box in words], [fontstyle.needs(t) for t, _ in words])
            text = fontstyle.styled(text, [(t, m) for (t, _), m in zip(words, found)])
        else:
            text = fontstyle.Text(text)
        # The word boxes show the caption and the marks of a picture inside a line of text.
        text.boxes = [box for _, box in words]
        out.append((x0, y0, x1 - x0, y1 - y0, text))
    out.sort(key=lambda line: (line[1], line[0]))
    return width, height, out


def _merge_boxes(boxes):
    # Tesseract can split one picture into blocks that overlap, so such blocks become one box around all of them.
    boxes = list(boxes)
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
                    boxes[i] = (x0, y0, max(a[0] + a[2], b[0] + b[2]) - x0, max(a[1] + a[3], b[1] + b[3]) - y0)
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    return boxes


def parse_pictures(raw, dpi=DPI):
    # Returns the boxes (left, top, width, height) in pixels of the blocks without words, which Tesseract finds for pictures, from top to bottom.
    blocks, worded, page = {}, set(), (0, 0)
    for row in raw.decode('utf-8', 'replace').splitlines()[1:]:
        cols = row.split('\t')
        if len(cols) < 12:
            continue
        key = tuple(cols[1:3])
        if cols[0] == '1':
            page = (int(cols[8]), int(cols[9]))
        elif cols[0] == '2':
            blocks[key] = tuple(int(c) for c in cols[6:10])
        elif cols[0] == '5' and cols[11].strip():
            worded.add(key)
    side, area = PICTURE_MIN_SIDE * dpi, PICTURE_MIN_AREA * dpi * dpi
    edge = PICTURE_EDGE * dpi

    def picture(box):
        # A dark scan border or a gutter shadow touches the page edge or is a long thin strip, and it is not a picture.
        at_edge = box[0] <= edge or box[1] <= edge or box[0] + box[2] >= page[0] - edge or box[1] + box[3] >= page[1] - edge
        return min(box[2], box[3]) >= side and box[2] * box[3] >= area and not at_edge and max(box[2], box[3]) <= PICTURE_MAX_RATIO * min(box[2], box[3])
    boxes = _merge_boxes([box for key, box in blocks.items() if key not in worded and picture(box)])
    # calibre puts each picture before the first text below its top, and it expects the pictures of a page in that order.
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def parse_words(raw):
    # Returns the words as (left, top, width, height, confidence, text, line key) in pixels.
    out = []
    for row in raw.decode('utf-8', 'replace').splitlines()[1:]:
        cols = row.split('\t')
        if len(cols) < 12 or cols[0] != '5' or not cols[11].strip():
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        out.append((*(int(c) for c in cols[6:10]), conf, cols[11].strip(), tuple(cols[1:5])))
    return out


def _text_word(word):
    # Text has letters or digits with a high confidence; marks read from a picture have neither.
    text = word[5]
    letters = len(re.findall(r'[^\W\d_]', text))
    digits = len(re.findall(r'\d', text))
    return word[4] >= INK_WORD_CONF and letters + digits >= 0.6 * len(text) and (letters >= 2 or digits >= 2)


def _components(grid, w, h):
    # Returns (left, top, right, bottom, cells) of each group of ink cells that touch in the grid, which has one byte for each cell.
    seen = bytearray(len(grid))
    out = []
    for start in range(len(grid)):
        if not grid[start] or seen[start]:
            continue
        seen[start] = 1
        stack, cells = [start], 0
        x0 = x1 = start % w
        y0 = y1 = start // w
        while stack:
            i = stack.pop()
            cells += 1
            x, y = i % w, i // w
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for ny in (y - 1, y, y + 1):
                if 0 <= ny < h:
                    for nx in (x - 1, x, x + 1):
                        j = ny * w + nx
                        if 0 <= nx < w and grid[j] and not seen[j]:
                            seen[j] = 1
                            stack.append(j)
        out.append((x0, y0, x1 + 1, y1 + 1, cells))
    return out


def _clear_borders(grid, w, h, width):
    # A scan border or a gutter shadow joins a picture to the page edge, so the dark strips at the edges go first.
    def clear(cells):
        for i in cells:
            grid[i] = 0
    for n, size, line in ((w, h, lambda c: range(c, w * h, w)), (h, w, lambda r: range(r * w, (r + 1) * w))):
        for order in (range(0, min(width, n)), range(n - 1, max(-1, n - 1 - width), -1)):
            last = None
            for k, i in enumerate(order):
                if sum(grid[j] for j in line(i)) > INK_BORDER_FILL * size:
                    last = k
                elif last is not None or k > 3:
                    break
            if last is not None:
                for i in list(order)[:last + 2]:
                    clear(line(i))


def paper_level(page):
    # Returns the gray level of the paper, because most of a page is paper, and the paper is lighter than 90 % of the pixels.
    hist = page.reduce(4).histogram()
    total, acc = sum(hist), 0
    for value, count in enumerate(hist):
        acc += count
        if acc >= 0.9 * total:
            return value
    return 255


def ink_pictures(image_path, words, dpi=DPI, contrast=INK_CONTRAST, max_gray=INK_MAX_GRAY):
    # Returns the picture boxes (left, top, width, height) in pixels from the ink of the page that is not text, or None without Pillow.
    try:
        from PIL import Image, ImageChops, ImageDraw, ImageFilter
    except ImportError:
        return None
    with Image.open(image_path) as page:
        page = page.convert('L')
        f = max(1, round(dpi * INK_CELL))
        w, h = page.width // f, page.height // f
        if w < 3 or h < 3:
            return []
        paper = paper_level(page)
        limit = min(max_gray, paper - contrast)
        dark = page.crop((0, 0, w * f, h * f)).point([255 if v < limit else 0 for v in range(256)])
    # reduce() gives the mean of each cell, so the mean shows the number of dark pixels in it.
    least = 255 * INK_MIN_PIXELS // (f * f)
    ink = dark.reduce(f).point([255 if v >= least else 0 for v in range(256)])
    grid = bytearray(1 if v else 0 for v in ink.tobytes())
    _clear_borders(grid, w, h, round(INK_BORDER_WIDTH * dpi / f))
    edge = max(1, round(PICTURE_EDGE * dpi / f))
    for y in range(h):
        if y < edge or y >= h - edge:
            grid[y * w:(y + 1) * w] = bytes(w)
        else:
            grid[y * w:y * w + edge] = bytes(edge)
            grid[(y + 1) * w - edge:(y + 1) * w] = bytes(edge)
    text = [word for word in words if _text_word(word)]
    near = Image.new('L', (w, h), 0)
    draw = ImageDraw.Draw(near)
    for x, y, ww, hh, *_ in text:
        draw.rectangle((x // f - 1, y // f - 1, (x + ww) // f + 1, (y + hh) // f + 1), fill=255)
    margin = round(INK_TEXT_MARGIN * dpi / f)
    if margin:
        near = near.filter(ImageFilter.MaxFilter(2 * margin + 1))
    core = ImageChops.subtract(Image.frombytes('L', (w, h), bytes(255 if v else 0 for v in grid)), near)
    # A small dilation and erosion join the strokes of a line picture, but they do not join a picture to the text.
    core = core.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    side, area = PICTURE_MIN_SIDE * dpi, PICTURE_MIN_AREA * dpi * dpi
    boxes = []
    for x0, y0, x1, y1, cells in _components(bytearray(1 if v else 0 for v in core.tobytes()), w, h):
        box = (x0 * f, y0 * f, (x1 - x0) * f, (y1 - y0) * f)
        if min(box[2], box[3]) < side or box[2] * box[3] < area or max(box[2], box[3]) > PICTURE_MAX_RATIO * min(box[2], box[3]):
            continue
        if cells < INK_MIN_FILL * (x1 - x0) * (y1 - y0) or _table(box, text):
            continue
        boxes.append(box)
    # Two parts of one picture that do not touch can have boxes that overlap, and the book must not show that area twice.
    boxes = _merge_boxes(boxes)
    # calibre puts each picture before the first text below its top, and it expects the pictures of a page in that order.
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def _table(box, words):
    # Shaded table cells are ink, but all their lines are short, and Tesseract reads their text words with a high confidence.
    lines = {}
    for word in words:
        if box[0] <= word[0] + word[2] / 2 <= box[0] + box[2] and box[1] <= word[1] + word[3] / 2 <= box[1] + box[3]:
            lines.setdefault(word[6], []).append(word[4])
    confs = [c for line in lines.values() for c in line]
    return len(lines) >= 2 and all(len(line) <= 3 for line in lines.values()) and sum(confs) / len(confs) >= TABLE_MIN_CONF


def _tsv(tess, tessdata, lang, image, psm, tmp):
    cmd = [tess, image, 'stdout', '-l', lang, '--psm', str(psm)]
    if tessdata:
        cmd[3:3] = ['--tessdata-dir', tessdata]
    # Pages run in parallel, so each Tesseract run uses one thread.
    env = dict(os.environ, OMP_THREAD_LIMIT='1')
    # The tsv config file is not in a downloaded tessdata folder, so the TSV output is set with variables.
    cmd += ['-c', 'tessedit_create_tsv=1', '-c', 'tessedit_create_txt=0']
    return _run(cmd, timeout=PAGE_TIMEOUT, env=env, cwd=tmp)


def _styled_tsv(raw, image_path):
    # The styles only make the book better, so a failed measure keeps the plain text.
    try:
        from PIL import Image
        with Image.open(image_path) as page:
            return parse_tsv(raw, fontstyle.prepare(page))
    except Exception as e:
        STYLE_ERRORS.append(f'{type(e).__name__}: {e}')
        return parse_tsv(raw)


def _tesseract_tsv(tess, tessdata, lang, image, psm, tmp, picture_dpi=None, styles=False, with_words=False):
    raw = _tsv(tess, tessdata, lang, image, psm, tmp)
    lines = _styled_tsv(raw, os.path.join(tmp, image)) if styles else parse_tsv(raw)
    if not picture_dpi:
        return lines + (parse_words(raw),) if with_words else lines
    # The page image shows the pictures better than the blocks of Tesseract, which cut a line picture into parts.
    try:
        boxes = ink_pictures(os.path.join(tmp, image), parse_words(raw), picture_dpi)
    except Exception as e:
        # The blocks of Tesseract still give pictures, and the conversion log tells the reason once.
        PICTURE_ERRORS.append(f'{type(e).__name__}: {e}')
        boxes = None
    return lines + ((parse_pictures(raw, picture_dpi), False) if boxes is None else (boxes, True)) + (parse_words(raw),)


def _render(pdftoppm, page, tmp, base, box=None, dpi=DPI, jpeg=False):
    # Relative names avoid problems with non-ASCII paths on Windows, and PGM has no slow compression as PNG has.
    cmd = [pdftoppm, '-q', '-r', str(dpi), '-singlefile', '-f', str(page), '-l', str(page)]
    # OCR needs only gray, but a picture of the book keeps its colours.
    cmd += ['-jpeg', '-jpegopt', f'quality={PICTURE_JPEG_QUALITY}'] if jpeg else ['-gray']
    if box:
        cmd += ['-x', str(box[0]), '-y', str(box[1]), '-W', str(box[2]), '-H', str(box[3])]
    _run(cmd + ['src.pdf', base], timeout=PAGE_TIMEOUT, cwd=tmp)
    return base + ('.jpg' if jpeg else '.pgm')


def _word_line(text):
    # Real text has mostly letters and a long word, and marks that Tesseract reads from a picture have neither.
    chars = re.sub(r'\s', '', text)
    letters = len(re.findall(r'[^\W\d_]', chars))
    return bool(chars) and letters >= 0.7 * len(chars) and re.search(r'[^\W\d_]{4,}', text) is not None


def _overlap(a, b):
    # Returns the part of box b that is in box a, as (left, top, width, height), or None.
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def _text_cover(box, lines, snap):
    # Returns the rectangles of the body text in a picture box; each line goes to the box edge when it is near that edge.
    words = [line for line in lines if _word_line(line[4]) and _overlap(box, line[:4])]
    body = [line for line in words if len(line[4].split()) >= PICTURE_TEXT_WORDS]
    out = []
    for x, y, w, h, _ in words:
        # A short line, such as the last line of a paragraph, is body text when a body line near it has the same column.
        if not any(b[0] < x + w and x < b[0] + b[2] and abs(b[1] - y) <= 3 * b[3] for b in body):
            continue
        x0 = box[0] if x <= box[0] + snap else x
        x1 = box[0] + box[2] if x + w >= box[0] + box[2] - snap else x + w
        pad = round(PICTURE_TEXT_PAD * h)
        part = _overlap(box, (x0, y - pad, x1 - x0, h + 2 * pad))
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
    text = fontstyle.subset(line[4], keep)
    x0, y0 = min(b[0] for b in text.boxes), min(b[1] for b in text.boxes)
    x1, y1 = max(b[0] + b[2] for b in text.boxes), max(b[1] + b[3] for b in text.boxes)
    return (x0, y0, x1 - x0, y1 - y0, text)


def _caption(box, lines, height, left, width):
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
        text_before = any(other is not line and _word_line(other[4]) and other[0] < x1 and x0 < other[0] + other[2]
                          and (y0 - CAPTION_GAP * height < other[1] + other[3] <= y0 if below else y1 <= other[1] < y1 + CAPTION_GAP * height)
                          for other in lines)
        if (not apart or text_before or len(part) > CAPTION_WORDS or x1 - x0 > CAPTION_WIDTH * bw
                or not _word_line(' '.join(line[4].split(' ')[i] for i in part)) or _median([boxes[i][3] for i in part]) > BODY_MAX * height):
            out.append(line)
            continue
        found.append((y0, x0, ' '.join(str(line[4]).split(' ')[i] for i in part), x1, y1))
        if rest:
            out.append(_keep_words(line, rest))
    x0, y0 = min([bx] + [f[1] for f in found]), min([by] + [f[0] for f in found])
    x1, y1 = max([bx + bw] + [f[3] for f in found]), max([by + bh] + [f[4] for f in found])
    return out, ' '.join(f[2] for f in sorted(found)), (x0, y0, x1 - x0, y1 - y0)


def _without_marks(line, box):
    # Tesseract can join the marks of a picture and the text beside it in one line, so the marks inside the picture go.
    boxes = _word_boxes(line)
    if not boxes:
        return line
    # A mark can stand a little outside the box, which is cut close to the ink.
    inside = [i for i, (x, y, w, h) in enumerate(boxes) if box[0] - h / 2 <= x + w / 2 <= box[0] + box[2] + h / 2 and box[1] - h / 2 <= y + h / 2 <= box[1] + box[3] + h / 2]
    if not inside or len(inside) == len(boxes) or _word_line(' '.join(line[4].split(' ')[i] for i in inside)):
        return line
    keep = [i for i in range(len(boxes)) if i not in inside]
    # Picture marks are at one end of the line and apart from the text, but words inside the line are text across the box.
    ends = inside == list(range(len(inside))) or inside == list(range(len(boxes) - len(inside), len(boxes)))
    a, b = (boxes[inside[-1]], boxes[keep[0]]) if inside[0] == 0 else (boxes[keep[-1]], boxes[inside[0]])
    if not ends or b[0] - (a[0] + a[2]) < _median([h for _, _, _, h in boxes]):
        return line
    return _keep_words(line, keep)


def _cut_pictures(pdftoppm, page, tmp, dpi, boxes, lines, ink=False, rotate=0, cache=None):
    # Returns the lines without the marks of a picture, the pictures as (left, top, width, height, JPEG, caption, caption area), and the removed lines.
    def inside(line, box):
        cx, cy = line[0] + line[2] / 2, line[1] + line[3] / 2
        return box[0] <= cx <= box[0] + box[2] and box[1] <= cy <= box[1] + box[3]
    pictures, removed = [], 0
    height = _median([line[3] for line in lines], 1)
    left, right = _page_edges(lines) if lines else (0, 1)
    for n, box in enumerate(boxes):
        within = [line for line in lines if inside(line, box)]
        cover = []
        if ink:
            # A box with mostly text lines in it is a text block, such as a heading that Tesseract read with a low confidence.
            text = sum(part[2] * part[3] for line in lines if _word_line(line[4]) for part in [_overlap(box, line[:4])] if part)
            # A picture box from the ink can hold the text that goes around the picture, as at the start of a chapter.
            cover = _text_cover(box, lines, PICTURE_EDGE * dpi)
            if max(text, sum(w * h for _, _, w, h in cover)) > PICTURE_MAX_TEXT * box[2] * box[3]:
                continue
        # Text in the box means that Tesseract did not read a text block, so the box stays text.
        elif sum(len(re.findall(r'\w', line[4])) for line in within) > PICTURE_MAX_LETTERS:
            continue
        before = lines
        # The marks go first, because a line of marks and text between a picture and its caption looks like text before the caption.
        lines = [_without_marks(line, box) for line in lines]
        lines, caption, area = _caption(box, lines, height, left, right - left)
        if ink:
            cover = _text_cover(box, lines, PICTURE_EDGE * dpi)
        name = None
        try:
            name = _render_box(pdftoppm, page, tmp, f'p{page}i{n}', box, dpi, rotate, cache)
            with open(os.path.join(tmp, name), 'rb') as f:
                data = f.read()
            pictures.append((*box, _cover_text(data, box, cover) if cover else data, caption, area))
        except Exception:
            # The text of the page is more important than one picture, so its caption and its marks stay as lines.
            lines = before
            continue
        finally:
            if name and os.path.exists(os.path.join(tmp, name)):
                os.remove(os.path.join(tmp, name))
        # A heading in an ornament frame is in the box too, so only the lines without real words go.
        near = (area[0] - height / 2, area[1] - height / 2, area[2] + height, area[3] + height)
        # Next to the picture, only a speck goes, because a short line such as a section break is text.
        kept = [line for line in lines if _word_line(line[4]) or not (inside(line, box) or inside(line, near) and len(re.sub(r'\s', '', str(line[4]))) <= 2)]
        removed += len(lines) - len(kept)
        lines = kept
    return lines, pictures, removed


def page_dpi(size):
    # size is (width, height) in points; a huge page gets a lower DPI, so that its image stays below MAX_PAGE_PIXELS.
    if not size:
        return DPI
    pixels = size[0] / 72 * DPI * size[1] / 72 * DPI
    return DPI if pixels <= MAX_PAGE_PIXELS else max(1, int(DPI * (MAX_PAGE_PIXELS / pixels) ** 0.5))


def _missing_line_bands(lines):
    # Tesseract sometimes drops a whole line in a block of text; a gap of about two line pitches then shows its place.
    if len(lines) < 4:
        return [], 0
    full = max(line[2] for line in lines)
    body = [line for line in lines if line[2] >= FULL_LINE * full]
    pitches = sorted(b[1] - a[1] for a, b in zip(body, body[1:]) if 0 < b[1] - a[1] <= 1.6 * a[3])
    if len(pitches) < 3:
        return [], 0
    pitch = pitches[len(pitches) // 2]
    height = _median(line[3] for line in body)
    left = min(line[0] for line in body)
    right = max(line[0] + line[2] for line in body)

    def text_line(line):
        # Headings and page numbers have other heights, and their gaps are part of the layout.
        return BODY_MIN * height <= line[3] <= BODY_MAX * height
    bands = []
    for a, b in zip(lines, lines[1:]):
        gap = b[1] - a[1] - a[3]
        # pdftoppm takes a height of 0 as the full page, and a tall box such as a drop cap leaves no real gap.
        if text_line(a) and text_line(b) and GAP_MIN * pitch < b[1] - a[1] < GAP_MAX * pitch and gap >= pitch / 2:
            bands.append((left, a[1] + a[3], right - left, gap))
    return bands, height


def _find_tables(tess, tessdata, lang, image, tmp, words, dpi):
    # The table search needs the page image, which the page job removes after the first read.
    from calibre_plugins.pdf_ocr import tables as table_module
    def read(clean):
        name = image.rsplit('.', 1)[0] + 't.pgm'
        try:
            clean.save(os.path.join(tmp, name))
            return parse_words(_tsv(tess, tessdata, lang, name, 6, tmp))
        finally:
            if os.path.exists(os.path.join(tmp, name)):
                os.remove(os.path.join(tmp, name))
    try:
        from PIL import Image
        with Image.open(os.path.join(tmp, image)) as page:
            return table_module.find(page, words, dpi, read)
    except Exception as e:
        # The table text stays as lines of the page, and the conversion log tells the reason once.
        TABLE_ERRORS.append(f'{type(e).__name__}: {e}')
        return []


def _cut_tables(pdftoppm, page, tmp, dpi, tables, lines, rotate=0, cache=None):
    # Returns the lines outside the tables, and the tables with the JPEG of their area, which calibre places as a picture.
    out = []
    for n, (x, y, w, h, rows, ruled) in enumerate(tables):
        name = None
        try:
            name = _render_box(pdftoppm, page, tmp, f'p{page}t{n}', (x, y, w, h), dpi, rotate, cache)
            with open(os.path.join(tmp, name), 'rb') as f:
                out.append((x, y, w, h, f.read(), rows, ruled))
        except Exception:
            # Without its picture, the table stays as text lines.
            continue
        finally:
            if name and os.path.exists(os.path.join(tmp, name)):
                os.remove(os.path.join(tmp, name))
        lines = [line for line in lines if not (x <= line[0] + line[2] / 2 <= x + w and y <= line[1] + line[3] / 2 <= y + h)]
    return lines, out


def _line_confidence(line, words):
    # Returns the mean confidence of the words whose centres are in the box of the line.
    x, y, w, h = line
    confs = [c for wx, wy, ww, wh, c, _, _ in words if x <= wx + ww / 2 <= x + w and y <= wy + wh / 2 <= y + h]
    return sum(confs) / len(confs) if confs else 0.0


def _word_confidence(words, boxes=()):
    # Returns the count and the mean confidence of the words outside the picture boxes, whose marks are not text.
    def outside(word):
        cx, cy = word[0] + word[2] / 2, word[1] + word[3] / 2
        return not any(b[0] <= cx <= b[0] + b[2] and b[1] <= cy <= b[1] + b[3] for b in boxes)
    text = [word for word in words if re.search(r'[^\W\d_]{2}', word[5]) and outside(word)]
    return len(text), sum(word[4] for word in text) / len(text) if text else 0.0


def _unreadable(words, boxes=()):
    # A blank page or a picture with a few marks has few words, and the picture search handles it.
    count, mean = _word_confidence(words, boxes)
    return count >= UNREADABLE_MIN_WORDS and mean < UNREADABLE_CONF


def _readable(words, boxes=()):
    # A turned page counts only with enough clear words, because a read that lost the text also has few bad words.
    count, mean = _word_confidence(words, boxes)
    return count >= UNREADABLE_MIN_WORDS and mean >= UNREADABLE_CONF


def _osd(tess, tessdata, image, tmp):
    # A page with too little text gives no OSD answer, so the defaults mean no turn and no script.
    cmd = [tess, image, 'stdout', '--psm', '0', '-l', 'osd']
    if tessdata:
        cmd[3:3] = ['--tessdata-dir', tessdata]
    try:
        out = _run(cmd, timeout=PAGE_TIMEOUT, env=dict(os.environ, OMP_THREAD_LIMIT='1'), cwd=tmp).decode('utf-8', 'replace')
    except (OSError, RuntimeError):
        return 0, 0.0, None, 0.0

    def value(key, kind, default):
        m = re.search(rf'^{key}:\s*(\S+)', out, re.M)
        try:
            return kind(m.group(1)) if m else default
        except ValueError:
            return default
    return (value('Rotate', int, 0), value('Orientation confidence', float, 0.0),
            value('Script', str, None), value('Script confidence', float, 0.0))


def _turn(tmp, image, rotate):
    # OSD gives the clockwise turn that makes the page upright, and Pillow turns counter-clockwise.
    from PIL import Image
    path = os.path.join(tmp, image)
    with Image.open(path) as page:
        turned = page.rotate(-rotate, expand=True, fillcolor=255)
    turned.save(path)


def _turn_box(box, rotate, width, height):
    # The same clockwise turn as _turn, for a box (left, top, width, height) of the page as it is in the PDF.
    x, y, w, h = box[:4]
    if rotate == 90:
        return height - y - h, x, h, w
    if rotate == 180:
        return width - x - w, height - y - h, w, h
    if rotate == 270:
        return y, width - x - w, h, w
    return x, y, w, h


def _upright_margins(lines, words, height):
    # Returns the clear lines at the top and the bottom, because a running head and a page number can stay upright on a turned map.
    out = []
    for line in lines:
        top, bottom = line[1] + line[3] < MARGIN_BAND * height, line[1] > (1 - MARGIN_BAND) * height
        if not (top or bottom):
            continue
        inside = [w for w in words if line[0] <= w[0] + w[2] / 2 <= line[0] + line[2] and line[1] <= w[1] + w[3] / 2 <= line[1] + line[3]]
        # A mark of text on its side can read as one clear letter, so only words and a page number count.
        inside = [w for w in inside if re.search(r'[^\W\d_]{2}', w[5]) or re.fullmatch(r'\d{1,4}', w[5])]
        if inside and sum(w[4] for w in inside) / len(inside) >= MARGIN_MIN_CONF:
            out.append((line, top))
    rows = []
    # A page number and a footer in one row are one line in a normal read, so the page number search finds them there too.
    for line, top in sorted(out, key=lambda item: (not item[1], item[0][1], item[0][0])):
        row = rows[-1] if rows and rows[-1][1] == top and abs(rows[-1][0][1] - line[1]) < line[3] else None
        if row is None:
            rows.append((line, top))
            continue
        a, b = sorted((row[0], line), key=lambda part: part[0])
        x, y = a[0], min(a[1], b[1])
        rows[-1] = ((x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y, f'{a[4]} {b[4]}'), top)
    return rows


def _without_margins(lines, margins, rotate, size):
    # The upright lines are marks in the turned read, so they go out, and the first read gives them.
    places = [_turn_box(line[:4], rotate, *size) for line, _ in margins]
    pad = _median([line[3] for line, _ in margins], 0)

    def near(line):
        cx, cy = line[0] + line[2] / 2, line[1] + line[3] / 2
        return any(x - pad <= cx <= x + w + pad and y - pad <= cy <= y + h + pad for x, y, w, h in places)
    return [line for line in lines if not near(line)]


def _add_margins(lines, pictures, tables, margins, size, turned_size):
    # The running head search takes the first and the last line, so the upright lines go above and below the turned page.
    width, height = size
    turned_width, turned_height = turned_size
    top = [line for line, up in margins if up]
    bottom = [line for line, up in margins if not up]
    shift = max((line[1] + line[3] for line in top), default=0)
    start = min((line[1] for line in bottom), default=height)
    # The vertical fit uses the text limits of the whole book, so a page lower than the others would lose its last lines.
    new_height = max(height, shift + turned_height + max((line[1] + line[3] - start for line in bottom), default=0))
    # The x keeps the distance from the page centre here, and the XML puts the line in the book margins later.
    move = (turned_width - width) // 2
    upright = [(line[0] + move, line[1], *line[2:]) for line in top]
    # A footer that repeats is found at the same place on each page, so it keeps its distance from the page bottom.
    upright += [(line[0] + move, max(shift + turned_height + line[1] - start, new_height - height + line[1]), *line[2:]) for line in bottom]
    marks = [(placed[1], line[0]) for placed, line in zip(upright, top + bottom)]
    out = [(x, y + shift, *rest) for x, y, *rest in lines] + upright
    pictures = [(x, y + shift, w, h, data, caption, (area[0], area[1] + shift, *area[2:])) for x, y, w, h, data, caption, area in pictures]
    tables = [(x, y + shift, *rest) for x, y, *rest in tables]
    return sorted(out, key=lambda line: (line[1], line[0])), pictures, tables, new_height, marks


def _render_box(pdftoppm, page, tmp, base, box, dpi, rotate=0, cache=None):
    # The boxes of a turned page are in the turned image, so the colour image of the whole page turns before the crop.
    if not rotate:
        return _render(pdftoppm, page, tmp, base, box, dpi, jpeg=True)
    cache = {} if cache is None else cache
    if 'turned' not in cache:
        from PIL import Image
        full = _render(pdftoppm, page, tmp, f'p{page}colour', None, dpi, jpeg=True)
        try:
            with Image.open(os.path.join(tmp, full)) as img:
                cache['turned'] = img.rotate(-rotate, expand=True, fillcolor='white')
        finally:
            os.remove(os.path.join(tmp, full))
    cache['turned'].crop((box[0], box[1], box[0] + box[2], box[1] + box[3])).save(os.path.join(tmp, base + '.jpg'), quality=PICTURE_JPEG_QUALITY)
    return base + '.jpg'


def _ocr_page(job):
    from calibre_plugins.pdf_ocr import tables as table_module
    pdftoppm, tess, tessdata, lang, page, tmp, dpi, with_pictures, osd_dir = job
    base = f'p{page}'
    image = _render(pdftoppm, page, tmp, base, dpi=dpi)
    state, upright = '', None
    try:
        # The picture search reads the whole page image, so it runs only when the book gets pictures.
        width, height, lines, *found = _tesseract_tsv(tess, tessdata, lang, image, 3, tmp, picture_dpi=dpi if with_pictures else None,
                                                      styles=True, with_words=True)
        boxes, ink, words = found if len(found) == 3 else ([], False, found[0])
        if _unreadable(words, boxes or ()):
            folder = osd_dir()
            rotate, conf, _, _ = _osd(tess, folder, image, tmp) if folder is not False else (0, 0.0, None, 0.0)
            if rotate and conf >= OSD_MIN_CONF:
                # A running head on an upside-down page is upside down too, and an upside-down 6 can read as a clear 9.
                margins = _upright_margins(lines, words, height) if rotate != 180 else []
                _turn(tmp, image, rotate)
                turned_width, turned_height, turned, *more = _tesseract_tsv(tess, tessdata, lang, image, 3, tmp, picture_dpi=dpi if with_pictures else None,
                                                                            styles=True, with_words=True)
                turned_boxes, turned_ink, turned_words = more if len(more) == 3 else ([], False, more[0])
                if _readable(turned_words, turned_boxes or ()):
                    lines, upright = _without_margins(turned, margins, rotate, (width, height)), (margins, (width, height))
                    width, height, boxes, ink, words, state = turned_width, turned_height, turned_boxes, turned_ink, turned_words, f'turned {rotate}'
            if not state:
                state = 'picture' if with_pictures else 'unreadable'
        # The tables come to calibre as pictures, so a book without pictures keeps the text of its tables.
        tables = _find_tables(tess, tessdata, lang, image, tmp, words, dpi) if with_pictures and (not state or state.startswith('turned')) else []
    finally:
        os.remove(os.path.join(tmp, image))
    pictures, removed = [], 0
    turn = int(state.split()[1]) if state.startswith('turned') else 0
    # The pictures and the tables of a turned page share one turned colour image.
    colour = {}
    if state == 'picture':
        # The page is not text, so the book shows it as a picture instead of the marks that Tesseract read.
        name = _render(pdftoppm, page, tmp, f'{base}full', dpi=dpi, jpeg=True)
        try:
            with open(os.path.join(tmp, name), 'rb') as f:
                pictures = [(0, 0, width, height, f.read(), None, (0, 0, width, height))]
        finally:
            os.remove(os.path.join(tmp, name))
        lines, boxes = [], []
    if tables:
        lines, tables = _cut_tables(pdftoppm, page, tmp, dpi, tables, lines, turn, colour)
        # Only a table that has its picture takes the place of a picture box.
        boxes = table_module.without_pictures(boxes, tables)
    if with_pictures and boxes:
        lines, pictures, removed = _cut_pictures(pdftoppm, page, tmp, dpi, boxes, lines, ink, turn, colour)
    found = []
    # The gaps of a turned page are in the turned image, but a band read crops the page as it is in the PDF.
    bands, line_height = _missing_line_bands(lines) if not state else ([], 0)
    # The gap of a cut picture is like a dropped line, but a second read of it gives only marks.
    bands = [b for b in bands if not any(p[1] < b[1] + b[3] and b[1] < p[1] + p[3] for p in [pic[6] for pic in pictures] + tables)]
    for n, box in enumerate(bands):
        image = None
        try:
            image = _render(pdftoppm, page, tmp, f'{base}b{n}', box, dpi)
            # Mode 6 reads the band as one block, so it also reads a line that mode 3 did not read.
            _, _, band, words = _tesseract_tsv(tess, tessdata, lang, image, 6, tmp, with_words=True)
        except Exception:
            # The text of the first read stays when the second read of a gap fails.
            continue
        finally:
            if image and os.path.exists(os.path.join(tmp, image)):
                os.remove(os.path.join(tmp, image))
        # A speck in an empty gap has few letters, and a box of another height is not a text line.
        found += [(x + box[0], y + box[1], w, h, t) for x, y, w, h, t in band
                  if len(re.findall(r'\w', t)) >= MIN_LOST_LINE_LETTERS and BODY_MIN * line_height <= h <= BODY_MAX * line_height
                  and _line_confidence((x, y, w, h), words) >= LOST_LINE_MIN_CONF]
    if found:
        lines = sorted(lines + found, key=lambda line: (line[1], line[0]))
    marks = []
    if upright and upright[0]:
        lines, pictures, tables, height, marks = _add_margins(lines, pictures, tables, *upright, (width, height))
    if dpi != DPI:
        # The XML takes pixels at DPI, so the boxes of a page read at a lower DPI grow to that scale.
        f = DPI / dpi
        width, height = round(width * f), round(height * f)
        lines = [(round(x * f), round(y * f), round(w * f), round(h * f), t) for x, y, w, h, t in lines]
        pictures = [(round(x * f), round(y * f), round(w * f), round(h * f), data, caption, tuple(round(v * f) for v in area))
                    for x, y, w, h, data, caption, area in pictures]
        tables = [(round(x * f), round(y * f), round(w * f), round(h * f), *rest) for x, y, w, h, *rest in tables]
        marks = [(round(y * f), round(x * f)) for y, x in marks]
    return page, (width, height, lines), len(found), pictures, removed, tables, (state, marks)


def _median(values, default=0):
    values = sorted(values)
    return values[len(values) // 2] if values else default


def _size_classes(pages):
    # A printed book uses few type sizes, so line heights become one body size, one small size and at most three heading sizes.
    heights = [line[3] for _, (_, _, lines) in pages for line in lines]
    median = _median(heights)
    if not median:
        return (lambda h: 4), 0, 4
    large = sorted((h for h in heights if h > BODY_MAX * median), reverse=True)
    levels = []
    for h in large:
        if levels and h >= levels[-1][0] * (1 - HEADING_TOLERANCE):
            levels[-1].append(h)
        else:
            levels.append([h])
    # Only the largest kinds of headings get their own size; smaller kinds share the third size.
    levels = levels[:HEADING_LEVELS - 1] + ([sum(levels[HEADING_LEVELS - 1:], [])] if len(levels) >= HEADING_LEVELS else [])
    small = _median(h for h in heights if h < BODY_MIN * median)

    def points(h):
        # A text line box is about 1.2 times the font size; pdftohtml gives the font size with its zoom of 1.5.
        return max(4, round(h * PX_TO_XML / 1.2))
    body = points(median)

    def size(h):
        if h < BODY_MIN * median:
            return max(4, min(points(small), body - 1))
        if h <= BODY_MAX * median:
            return body
        for level in levels:
            if h >= min(level):
                return max(points(_median(level)), body + 1)
        return body
    return size, median, body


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


def join_words(text, last):
    # The words, not the marks, identify a page break in the HTML, because the HTML repairs add tags and change spaces.
    words = re.findall(r'[^\W\d_]+', str(text).lower())
    return tuple(words[-2:] if last else words[:2])


def layout_lines(pages):
    # pages: [(lines, left, right)] in reading order; joined pairs make one paragraph, and the verse pairs stay in the reading order for the HTML repair.
    joined, verse, soft, before, last_verse, hyphen = set(), [], set(), None, None, False
    letters = re.compile(r'[^\W\d_]')
    # The letter height of the whole book, because the footnotes of one page make the median of that page too small.
    height = _median([line[3] for lines, _, _ in pages for line in lines if letters.search(str(line[4]))], 1)
    tol = max(3, 0.3 * height)
    texts = []
    for lines, left, right in pages:
        body = [line for line in lines if letters.search(str(line[4]))]
        # A footnote, a page number and a running head have smaller letters than the text lines, or no letters.
        kept = [i for i, line in enumerate(body) if line[3] >= 0.7 * height]
        # A running head is a short line away from the left margin at the page top.
        if len(kept) > 1 and abs(body[kept[0]][0] - left) > tol and body[kept[0]][2] < 0.6 * (right - left):
            kept = kept[1:]
        # The footnotes at the page end stand between the last text line and the next page.
        notes = [i for n, i in enumerate(kept) if n >= len(kept) * 2 // 3 and body[i][3] < 0.9 * height and NOTE_MARK.match(str(body[i][4]).strip())]
        if notes:
            kept = [i for i in kept if i < notes[0]]
        full = {i for i in kept if abs(body[i][0] + body[i][2] - right) <= tol and body[i][2] >= 0.8 * (right - left)}
        texts.append((body, kept, full, left, right))
    for body, kept, full, left, right in texts:
        if not kept:
            continue
        lines = [str(body[i][4]).strip() for i in kept]
        starts = [letters.search(line) for line in lines]
        upper = sum(1 for m in starts if m and m.group(0).isupper())
        dashes = sum(1 for line in lines if line[:1] in '-–—')
        # A verse line starts with a capital letter also inside a sentence, but in prose a capital letter comes after the end of a sentence.
        inside = sum(1 for a, m in zip(lines, starts[1:]) if m and m.group(0).isupper() and (a[-1:].isalpha() or a[-1:] in ',;'))
        # A title page has its lines in the centre, but verse starts its lines at the left margin.
        aligned = sum(1 for i in kept if body[i][0] - left <= 3 * tol)
        # Most lines of verse start with a capital letter, and few start with a dash, as the lines of dialogue do.
        if len(lines) >= 4 and upper * 10 >= 6 * len(lines) and dashes * 5 < len(lines) and inside * 10 >= 3 * (len(lines) - 1) and aligned * 10 >= 6 * len(lines):
            before = None
            for a, b, m in zip([last_verse] + lines[:-1], lines, starts):
                if a is None:
                    continue
                pair = (join_words(a, True), join_words(b, False))
                # A lower-case start goes on with the sentence, and a pair of two single words is too common in other text.
                if len(pair[0]) + len(pair[1]) >= 3 and m and m.group(0).isupper():
                    verse.append(pair)
            last_verse = lines[-1]
            continue
        last_verse = None
        # A dialogue page has many short lines, but in ragged text few lines end at the same right edge.
        justified = len(kept) >= 3 and len(full) * 3 >= len(kept)
        # A page without a right margin shows a paragraph start by its indent, so a line at the left margin goes on with the paragraph.
        indents = [i for i in kept if body[i][0] - left > tol]
        # A paragraph starts with a capital letter, a dash or a quote, so an indented line in lower case is verse or an index entry.
        lower = any((first := letters.search(str(body[i][4]).strip())) and first.start() == 0 and first.group(0).islower() for i in indents)
        indented = len(kept) >= 3 and bool(indents) and not lower and sum(1 for i in kept if abs(body[i][0] - left) <= tol) * 2 >= len(kept)
        if not justified and not indented:
            before = None
            continue
        before_x = None
        for i in range(min(kept), max(kept) + 1):
            if i not in kept:
                # A small line between two text lines breaks the pair, because the two lines are not neighbours.
                before = None
                continue
            words = str(body[i][4]).strip()
            first = letters.search(words)
            # After a dialogue line with a deeper indent, the next line goes back to the indent of the narration.
            back = before_x is not None and left - tol <= body[i][0] < before_x - tol
            if before is not None and (abs(body[i][0] - left) <= tol or back) and first and first.group(0).islower():
                joined.add((before, join_words(words, False)))
                if hyphen:
                    soft.add((before, join_words(words, False)))
            # A soft hyphen at the line end splits a word, and calibre 9.20 removes it, so the two parts must become one word again.
            hyphen = words.endswith('\xad')
            words = words.rstrip('\xad')
            # A line at the right margin goes on if it ends with a letter, a comma, or a dash after a space.
            open_end = words and (words[-1].isalpha() or words[-1] == ',' or re.search(r'\s[-–—]$', words))
            before = join_words(words, True) if open_end and (i in full or hyphen or indented) else None
            before_x = body[i][0]
    return joined, verse, soft


def _page_edges(lines):
    # The margin is the leftmost edge of two or more lines, as the most common left on a dialogue page is the indent.
    lefts, rights = {}, {}
    for x, _, w, _, _ in lines:
        lefts[x] = lefts.get(x, 0) + 1
        rights[x + w] = rights.get(x + w, 0) + 1
    left = min([x for x, n in lefts.items() if n >= 2] or lefts)
    right = max([x for x, n in rights.items() if n >= 2] or rights)
    return left, right


def _clusters(counts, tol):
    # Offsets join the most common offset near them, so that each kind of indent gets one center.
    centers = []
    for value, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        for center in centers:
            if abs(value - center[0]) <= tol:
                center[1] += n
                break
        else:
            centers.append([value, n])
    return centers


def _indent_map(pages, width, tol):
    # Returns a function that gives each left offset from the margin its offset in the XML, the same on all pages.
    counts = {}
    for left, _, lines in pages:
        for line in lines:
            d = line[0] - left
            if tol < d <= INDENT_ZONE * width:
                counts[d] = counts.get(d, 0) + 1
    centers = [c for c in _clusters(counts, tol) if c[1] >= MIN_CLUSTER_LINES]
    if not centers:
        # Without a common indent, wide indents still become narrower than calibre's limit; their order stays.
        widest = max(counts, default=0)
        factor = min(1, INDENT_TARGET * width / widest) if widest else 1
        return lambda d: 0 if abs(d) <= tol else round(d * factor) if 0 < d <= INDENT_ZONE * width else d
    indent = max(centers, key=lambda c: c[1])[0]
    # calibre takes an indent of more than 0.10 of the text width as no indent.
    target = min(indent, round(INDENT_TARGET * width))
    # A block quote has its own margin and its own indent; its lines become body text, so calibre joins them.
    blocks = [c[0] for c in centers if c[0] != indent and not any(abs(c[0] - b[0] - indent) <= tol for b in centers)]
    block_indents = [b + indent for b in blocks]

    def offset(d):
        if abs(d) <= tol or any(abs(d - b) <= tol for b in blocks):
            return 0
        if abs(d - indent) <= tol or any(abs(d - b) <= tol for b in block_indents):
            return target
        if 0 < d <= INDENT_ZONE * width:
            return round(d * target / indent)
        return d
    return offset


def _vertical_limits(pages, pitch):
    # calibre takes the lowest line of the whole book as the page bottom, so one low cover line breaks every page.
    tops = [min(line[1] for line in lines) for _, _, lines in pages if len(lines) >= MIN_PAGE_LINES]
    bottoms = [max(line[1] + line[3] for line in lines) for _, _, lines in pages if len(lines) >= MIN_PAGE_LINES]
    if not tops:
        return None
    return _median(tops) - 2 * pitch, _median(bottoms) + 2 * pitch


def _fit_vertically(lines, limits, boxes=()):
    # The boxes of the pictures move with the text, but only the text sets the scale, so that the line spacing stays.
    top, bottom = min(line[1] for line in lines), max(line[1] + line[3] for line in lines)
    if limits[0] <= top and bottom <= limits[1]:
        return lines, list(boxes)
    if bottom - top <= limits[1] - limits[0]:
        # A page that fits moves as a whole, because calibre takes a smaller line spacing on one page as the normal paragraph spacing.
        shift = limits[0] - top if top < limits[0] else limits[1] - bottom
        return ([(x, y + shift, w, h, t) for x, y, w, h, t in lines],
                [(x, y + shift, w, h, name) for x, y, w, h, name in boxes])
    low, high = max(top, limits[0]), min(bottom, limits[1])
    if high <= low:
        return lines, list(boxes)
    scale = (high - low) / (bottom - top)
    # Heights get the same scale, so that the lines of a squeezed page do not overlap.
    return ([(x, low + round((y - top) * scale), w, max(1, round(h * scale)), t) for x, y, w, h, t in lines],
            [(x, low + round((y - top) * scale), w, h, name) for x, y, w, h, name in boxes])


def _foot_row(lines):
    # A title page can end with a year, so only the short lowest row of a full page, below a gap, is a foot.
    if len(lines) < MIN_PAGE_LINES:
        return None
    low = max(lines, key=lambda line: line[1])
    # OCR can read a foot as more lines in one row, such as the series name and the page number.
    row = [i for i, line in enumerate(lines) if abs(line[1] - low[1]) <= low[3] / 2]
    if len(row) == len(lines):
        return None
    y, h = min(lines[i][1] for i in row), max(lines[i][3] for i in row)
    text = ' '.join(str(lines[i][4]) for i in sorted(row, key=lambda i: lines[i][0]))
    above = max(line[1] + line[3] for i, line in enumerate(lines) if i not in row)
    # A page number can stand between dashes or brackets, which are tokens of their own.
    numbers = {n for n in _end_numbers(' '.join(w for w in text.split() if any(c.isalnum() for c in w))) if n < 1000}
    body = _median([line[3] for i, line in enumerate(lines) if i not in row])
    # A footnote is a sentence, so it ends with a full stop, but a foot with a series name does not.
    if above > y or y - above < body / 2 or not numbers or len(text.split()) > HEAD_MAX_WORDS or text.rstrip().endswith('.'):
        return None
    # A row of only numbers and marks below a full line gap is a page number, also when OCR misreads its digits.
    words = ' '.join(re.sub(r'\W|\d', ' ', text).split()).casefold()
    return row, y, h, numbers, not words and y - above >= body, words, text


def _numbered_feet(pages):
    # Page numbers go on from page to page with one offset, but footnote marks and other numbers do not.
    found, bare = {}, set()
    for number, (_, _, lines) in pages:
        foot = _foot_row(lines) if lines else None
        if foot:
            found[number] = ({number - n for n in foot[3]}, foot[5], foot[6])
            if foot[4]:
                bare.add(number)
    out = set(bare)
    for n, (offsets, words, _) in found.items():
        if any(m in found and offsets & found[m][0] and words == found[m][1] for m in (n - 2, n - 1, n + 1, n + 2)):
            out.add(n)
    for n, (offsets, words, text) in found.items():
        before, after = found.get(n - 1), found.get(n + 1)
        shared = before[0] & after[0] if n - 1 in out and n + 1 in out else set()
        if n in out or not shared:
            continue
        # OCR can add or drop a digit, as in 327 for 32, but a row of other digits is text.
        close = any(str(n - o) in str(n - x) or str(n - x) in str(n - o) for o in shared for x in offsets)
        # Between two page numbers, a foot with their offset is a page number, also with a chapter title, but a dialogue line is text.
        if offsets & shared and not re.search(r'^\W*[-–—]|,', text) or close and not words and not before[1] and not after[1]:
            out.add(n)
    return out


def _drop_page_number(lines, numbered, boxes=()):
    foot = _foot_row(lines) if numbered else None
    # A caption is just under its picture, and it stays.
    if not foot or foot[5] and any(by + bh <= foot[1] < by + bh + 3 * foot[2] for _, by, _, bh, _ in boxes):
        return lines
    return [line for i, line in enumerate(lines) if i not in foot[0]]


def _smooth_sizes(lines, sizes, body):
    # A line between two body lines of the same block is body text, whatever its height.
    out = list(sizes)
    for i in range(1, len(lines) - 1):
        a, b, c = lines[i - 1], lines[i], lines[i + 1]
        if sizes[i - 1] == body == sizes[i + 1] and b[1] - a[1] <= 2 * a[3] and c[1] - b[1] <= 2 * b[3]:
            out[i] = body
    return out


def _below_text(box, lines, beside):
    # calibre starts a paragraph at the top of a picture, so the picture starts after the text beside it.
    bx, by, bw, bh, name = box
    top = min(max(lines[i][1] + lines[i][3] for i in beside) + 1, by + bh - 1)
    # The bottom stays, because calibre does not join a sentence over a page end when a picture is lower than the text.
    return (bx, top, bw, by + bh - top, name)


def _around_pictures(lines, boxes, left, right, snap):
    # Text beside a picture at a margin moves by the picture width, so that the reflow joins it and keeps its indents.
    tol = max(snap, PICTURE_MARGIN * (right - left))
    out, moved = list(lines), []
    for box in boxes:
        bx, by, bw, bh, _ = box
        moved.append(box)
        beside = [i for i, line in enumerate(out) if by < line[1] + line[3] and line[1] < by + bh]
        if bx <= left + tol:
            near = [i for i in beside if out[i][0] >= bx + bw - tol]
            if not near:
                continue
            # The median start is the column edge, because a stray mark or an indent moves the start of one line.
            edge = _median(out[i][0] for i in near)
            for i in near:
                x, y, w, h, t = out[i]
                # A line near the column edge starts at the margin, as calibre allows only a small difference in the left.
                nx = left if abs(x - edge) <= 2 * snap else x - edge + left
                # A line that ends at the right margin still ends there, and a short last line stays short.
                out[i] = (nx, y, w + x - nx if x + w >= right - snap else w, h, t)
            moved[-1] = _below_text(box, out, beside)
        elif bx + bw >= right - tol:
            near = [i for i in beside if out[i][0] + out[i][2] <= bx + tol]
            if not near:
                continue
            edge = _median(out[i][0] + out[i][2] for i in near)
            for i in near:
                x, y, w, h, t = out[i]
                out[i] = (x, y, right - x if abs(x + w - edge) <= 2 * snap else w + right - edge, h, t)
            moved[-1] = _below_text(box, out, beside)
    # The order of the pictures by top can change, and calibre expects them from top to bottom.
    return out, sorted(moved, key=lambda b: (b[1], b[0]))


def _after_paragraph(image, lines, left, right, tol):
    # A picture between a full line and a line at the margin is inside a paragraph, so the rest of the paragraph moves above it.
    x, y, w, h, name = image
    if any(ly < y + h and y < ly + lh for _, ly, _, lh, _ in lines):
        return image
    above = sorted((i for i, line in enumerate(lines) if line[1] + line[3] <= y), key=lambda i: lines[i][1])
    below = sorted((i for i, line in enumerate(lines) if line[1] >= y + h), key=lambda i: lines[i][1])
    if not above or not below:
        return image
    last = lines[above[-1]]
    if last[0] + last[2] < right - tol or abs(lines[below[0]][0] - left) > tol:
        return image
    # The rest keeps the line pitch of the paragraph, because calibre takes a larger gap as the end of a paragraph.
    pitch = last[1] - lines[above[-2]][1] if len(above) > 1 else 0
    if not last[3] / 2 < pitch <= 2 * last[3]:
        pitch = round(1.7 * last[3])
    rest = [below[0]]
    for i in below[1:]:
        # A larger gap ends the paragraph, as above a footnote.
        if lines[rest[-1]][0] + lines[rest[-1]][2] < right - tol or abs(lines[i][0] - left) > tol or lines[i][1] - lines[rest[-1]][1] > 1.5 * pitch:
            break
        rest.append(i)
    # calibre joins a paragraph across pages only if no picture is below the last line, so that picture stays.
    if not any(line[1] > lines[rest[-1]][1] for line in lines):
        return image
    shift = lines[rest[0]][1] - (last[1] + pitch)
    if shift <= 0:
        return image
    for i in rest:
        lx, ly, lw, lh, t = lines[i]
        lines[i] = (lx, ly - shift, lw, lh, t)
    end = lines[rest[-1]]
    # calibre puts a picture before the first text below its top, so a top below the last line of the paragraph is enough.
    return (x, end[1] + end[3] + 1, w, h, name)


def _mark_lines(lines, median):
    # A raised footnote mark gives a line of OCR marks with few letters, which lies on a longer text line and inside its width.
    def junk(a):
        letters, chars = sum(c.isalpha() for c in a[4]), len(a[4].replace(' ', ''))
        # The marks are single signs, so a number or a date of the text, which has two or more digits together, stays.
        return (chars <= MARK_CHARS or not re.search(r'\d{2}', a[4])) and letters * 5 < chars * 3 and any(
            b is not a and b[0] <= a[0] and a[0] + a[2] <= b[0] + b[2] and abs((b[1] + b[3] / 2) - (a[1] + a[3] / 2)) < 0.7 * median
            for b in lines)
    return [line for line in lines if not junk(line)]


def _char_width(line):
    return line[2] / max(1, len(line[4]))


def _footers(pages):
    # A footer is the last line of a page that is only a number, or whose words without the numbers end two or more pages.
    def key(line):
        return ' '.join(re.sub(r'\d+', ' ', line[4]).split()).casefold()
    lasts = {number: max(lines, key=lambda line: line[1]) for number, (_, _, lines) in pages if lines}
    counts = collections.Counter(key(line) for line in lasts.values())
    return {number for number, line in lasts.items() if not key(line) or counts[key(line)] > 1}


def _end_numbers(text):
    # Returns the numbers at the start and at the end of a line, where a running head has its page number.
    tokens = text.split()
    # A superscript digit is a digit for isdigit but not for int, so only plain digits count.
    return {int(d) for d in (re.sub(r'\W', '', t) for t in tokens[:1] + tokens[-1:]) if re.fullmatch(r'[0-9]{1,4}', d)}


def _capitals(text):
    # Tells whether most letters of a line are capitals, as in many running heads.
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isupper() for c in letters) * 2 > len(letters)


def _running_heads(pages):
    # Returns the pages without running heads and page numbers, the counts of removed heads and numbers, and the page offset with its last page.
    tops, numbers, ends, footers = {}, {}, {}, _footers(pages)
    for number, (_, _, lines) in pages:
        if len(lines) < MIN_PAGE_LINES:
            continue
        first = min(lines, key=lambda line: line[1])
        row = sorted((line for line in lines if line[1] < first[1] + first[3] / 2), key=lambda line: line[0])
        below = [line[1] for line in lines if line[1] >= first[1] + first[3] / 2 and _word_line(line[4])]
        text = ' '.join(str(line[4]) for line in row)
        if len(text.split()) <= HEAD_MAX_WORDS and below:
            tops[number] = (row, text, min(below) - first[1])
        last = max(lines, key=lambda line: line[1] + line[3])
        if re.fullmatch(r'\W*\d{1,4}\W*', str(last[4])):
            # A small number under the text, as the signature mark of the printer, is not text either.
            small = last[3] < BODY_MIN * _median([line[3] for line in lines])
            numbers[number] = (last, int(re.sub(r'\D', '', str(last[4]))), small)
        elif number in footers and len(str(last[4]).split()) <= HEAD_MAX_WORDS:
            # A footer that repeats, with the series name and the page number at one end, gives the offset too; a footnote does not repeat.
            ends[number] = _end_numbers(str(last[4]))
    # The printed page number differs from the page of the PDF by the same offset on all pages.
    offsets = collections.Counter([number - v for number, (_, text, _) in tops.items() for v in _end_numbers(text)]
                                  + [number - v for number, (_, v, _) in numbers.items()]
                                  + [number - v for number, found in ends.items() for v in found])
    offset, count = offsets.most_common(1)[0] if offsets else (0, 0)
    if count < MIN_HEADS:
        offset = None
    sure = {number for number, (_, text, _) in tops.items() if offset is not None and number - offset in _end_numbers(text)}
    heads, gap = set(), 0
    if offset is not None and len(sure) >= MIN_HEADS:
        y = _median([tops[n][0][0][1] for n in sure])
        height = _median([tops[n][0][0][3] for n in sure])
        gap = _median([tops[n][2] for n in sure])
        caps = _median([_capitals(tops[n][1]) for n in sure])
        # OCR can misread the small page number, so a line at the same place, gap and case as the sure heads is a head too.
        heads = sure | {n for n, (row, text, below) in tops.items()
                        if abs(row[0][1] - y) <= height and abs(row[0][3] - height) <= HEAD_GAP * height and below >= HEAD_GAP * gap and _capitals(text) == caps}
    feet = {number for number, (_, v, small) in numbers.items() if number - v == offset or small}
    out = []
    for number, (width, page_height, lines) in pages:
        if number in feet:
            lines = [line for line in lines if line is not numbers[number][0]]
        if number in heads:
            row = tops[number][0]
            # The marks just under the head, as a rule, go with it, but a short first line of text with many quotes stays.
            lines = [line for line in lines if line not in row and not (line[1] < row[0][1] + HEAD_GAP * gap and not _word_line(line[4]))]
        out.append((number, (width, page_height, lines)))
    # The page list stops at the last page with a printed number, because the back matter after it often has no numbers.
    numbered = set() if offset is None else sure | {n for n in feet if numbers[n][1] == n - offset} | {n for n, found in ends.items() if n - offset in found}
    return out, len(heads), len(feet), (offset, max(numbered, default=None))


def _note_marks(lines, median, footer):
    # Returns the marks of the footnotes: small lines at the page bottom, above the footer and below a gap, that start with a mark.
    lines = sorted(lines, key=lambda line: line[1])
    body = lines[:-1] if footer else lines
    # The width of a letter shows the small type better than the line height, which an accent or a descender changes.
    letter = _median([_char_width(line) for line in body if len(line[4]) >= NOTE_MIN_CHARS])

    def small(line):
        if len(line[4]) >= NOTE_MIN_CHARS:
            return _char_width(line) <= NOTE_HEIGHT * letter
        return line[3] <= NOTE_HEIGHT * median
    i = len(body)
    while i > 0 and small(body[i - 1]):
        i -= 1
    notes = body[i:]
    while notes and not NOTE_MARK.match(notes[0][4]):
        notes = notes[1:]
    if not notes or len(notes) * 3 > len(lines) or len(body) == len(notes):
        return []
    above = body[len(body) - len(notes) - 1]
    if notes[0][1] - (above[1] + above[3]) < median:
        return []
    return [NOTE_MARK.match(line[4]).group(1) for line in notes if NOTE_MARK.match(line[4])]


def _strip_marks(lines, marks, opened):
    # OCR reads a raised footnote mark as a sign, a digit or a quote after the word, but a closing quote stays.
    signs = sorted(set(marks), key=len, reverse=True) + list('“”™*¹²³')
    left, out = len(marks), []
    sign_re = '|'.join(re.escape(s) for s in signs)

    def fix(m):
        nonlocal left
        c = m.group(1)
        if c in '“”' and (opened['„'] or opened['“']) or not left:
            return c
        left -= 1
        return ''
    for x, y, w, h, t in sorted(lines, key=lambda line: line[1]):
        parts = re.split(rf'((?<=[^\W\d_])(?:{sign_re})(?=[\s.,;:!?]|$))', t)
        for n, part in enumerate(parts):
            if n % 2:
                parts[n] = fix(re.match(r'(.+)', part))
                if parts[n] in '“”' and parts[n]:
                    # A quote after a word closes the last open quote.
                    for o in ('„', '“'):
                        if opened[o]:
                            opened[o] -= 1
                            break
            else:
                # An opening quote stands before a word: the Lithuanian „ and the English “.
                opened['„'] += part.count('„')
                        # A quote after a stop or a comma closes the Lithuanian quote, and OCR can read this quote as a straight quote.
                opened['„'] = max(0, opened['„'] - len(re.findall(r'(?<=[.,;:!?…])“|(?<=\S)"', part)))
                opened['“'] += len(re.findall(r'(?:^|\s)“', part))
                opened['“'] = max(0, opened['“'] - len(re.findall(r'”', part)))
        out.append((x, y, w, h, fontstyle.same(t, ''.join(parts))))
    return out


def to_xml(pages, pictures=None, upright=None):
    # pages: list of (page number, (width, height, lines)); pictures: {page number: [(left, top, width, height, name)]}.
    pictures = pictures or {}
    size_of, median, body = _size_classes(pages)
    tol = max(8, round(median * 0.3))
    prepared, widths = [], []
    # The open quotes go from page to page, because a quote can close on the next page.
    footers, quotes, marked = _footers(pages), {'„': 0, '“': 0}, []
    for number, (width, height, lines) in pages:
        if lines:
            # The footnotes stay in their place; the HTML repair moves them out of a paragraph that a page break cuts.
            lines = _mark_lines(lines, median)
            lines = _strip_marks(lines, _note_marks(lines, median, number in footers), quotes)
        marked.append((number, (width, height, lines)))
    # calibre cuts all pages below the page number of one page, so the plugin removes a page number that the head search left.
    feet = _numbered_feet(marked)
    for number, (width, height, lines) in marked:
        lines = _snap_edges(_drop_page_number(lines, number in feet, pictures.get(number, ())), median) if lines else []
        left, right = _page_edges(lines) if lines else (0, width)
        if pictures.get(number):
            lines, pictures[number] = _around_pictures(lines, pictures[number], left, right, tol)
        if len(lines) >= MIN_PAGE_LINES:
            widths.append(right - left)
        prepared.append((number, width, height, lines, left, right))
    # Each book gets its own pairs, also when one process converts more books.
    joined, verse, _ = layout_lines([(p[3], p[4], p[5]) for p in prepared])
    JOINED_LINES.clear()
    JOINED_LINES.update(joined)
    VERSE_LINES[:] = verse
    text_width = _median(widths) or max((p[5] - p[4] for p in prepared), default=0)
    offset = _indent_map([(p[4], p[5], p[3]) for p in prepared], text_width, tol)
    limits = _vertical_limits([(p[4], p[5], p[3]) for p in prepared], median * 1.3)
    # A short page, such as a title page, takes the margin of the book on its side, so that its centred text stays centred.
    sides = {}
    for p in prepared:
        if len(p[3]) >= MIN_PAGE_LINES:
            sides.setdefault(p[0] % 2, []).append(p[4])
    book_left = {side: _median(lefts) for side, lefts in sides.items()}
    # All pages get the same margins, so that calibre finds one margin and one indent for the whole book.
    margin = round(text_width * 0.15)
    fonts, out = {}, ['<?xml version="1.0" encoding="UTF-8"?>', '<pdf2xml producer="calibre-pdf-ocr tesseract">']
    for number, width, height, lines, left, right in prepared:
        short = len(lines) < MIN_PAGE_LINES
        if short:
            left = book_left.get(number % 2, book_left.get(1 - number % 2, left))
        # The size comes from the height before the vertical fit, which can make a line box smaller.
        heights = [line[3] for line in lines]
        boxes = list(pictures.get(number, ()))
        # An upright head of a turned page keeps its place in the book margins, so that calibre sees it centred.
        kept = (upright or {}).get(number, {})
        fixed = [kept.get(line[1]) for line in lines]
        if lines and limits:
            # calibre places a picture by its top among the text tops, so the pictures move with the text.
            lines, boxes = _fit_vertically(lines, limits, boxes)
        placed = []
        side = book_left.get(number % 2, book_left.get(1 - number % 2))
        for (x, y, w, h, t), original in zip(lines, fixed):
            if original is not None and side is not None:
                placed.append((max(0, margin + original - side), y, w, h, t))
                continue
            line_right = x + w
            # Lines that end at the right margin of a page end at the same right margin on all pages.
            if not short and abs(line_right - right) <= tol:
                line_right = left + text_width
            x = max(0, margin + (x - left if short else offset(x - left)))
            placed.append((x, y, max(1, margin + line_right - left - x), h, t))
        # A picture moves with the left margin of its page, as the text does.
        # A wide picture does not change the page width, because all pages must have the same margins.
        page_width = max([2 * margin + text_width] + [x + w + margin for x, _, w, _, _ in placed])
        images = [(min(max(0, margin + x - left), page_width - 1), y, w, h, name) for x, y, w, h, name in boxes]
        # calibre finds a centred picture from its margins, so a picture must not go past the page width.
        images = [(x, y, max(1, min(w, page_width - x)), h, name) for x, y, w, h, name in images]
        images = sorted((_after_paragraph(i, placed, margin, margin + text_width, tol) for i in images), key=lambda i: (i[1], i[0]))
        out.append(f'<page number="{number}" position="absolute" top="0" left="0" '
                   f'height="{round(height * PX_TO_XML)}" width="{round(page_width * PX_TO_XML)}">')
        sizes = _smooth_sizes(placed, [size_of(h) for h in heights], body)
        specs, texts = [], []
        for (x, y, w, h, text), size in zip(placed, sizes):
            if size not in fonts:
                fonts[size] = len(fonts)
                specs.append(f'<fontspec id="{fonts[size]}" size="{size}" family="Times" color="#000000"/>')
            # calibre 7.20 divides by the width of each text, so a narrow text must not round to zero.
            texts.append(f'<text top="{round(y * PX_TO_XML)}" left="{round(x * PX_TO_XML)}" '
                         f'width="{max(1, round(w * PX_TO_XML))}" height="{size}" '
                         f'font="{fonts[size]}">{fontstyle.markup(text)}</text>')
        # calibre puts at most one picture before each text, so an empty mark between two pictures keeps the second picture in its place.
        tops = [round(y * PX_TO_XML) for _, y, _, _, _ in placed]
        for a, b in zip(images, images[1:]):
            top_a, top_b = round(a[1] * PX_TO_XML), round(b[1] * PX_TO_XML)
            if top_b > top_a and not any(top_a <= t < top_b for t in tops):
                size = max(set(sizes), key=sizes.count) if sizes else 10
                if size not in fonts:
                    fonts[size] = len(fonts)
                    specs.append(f'<fontspec id="{fonts[size]}" size="{size}" family="Times" color="#000000"/>')
                texts.append(f'<text top="{top_b - 1}" left="{round(margin * PX_TO_XML)}" width="1" height="{size}" font="{fonts[size]}">{MARK}</text>')
        out.extend(specs + texts)
        out.extend(f'<image top="{round(y * PX_TO_XML)}" left="{round(x * PX_TO_XML)}" width="{max(1, round(w * PX_TO_XML))}" '
                   f'height="{max(1, round(h * PX_TO_XML))}" src="{escape(name)}"/>' for x, y, w, h, name in images)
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


def page_sizes(folder, count):
    # Returns {page number: (width, height)} in points; a page that pdfinfo does not list gets the usual DPI.
    from calibre.ebooks.metadata.pdf import get_tools
    try:
        out = _run([get_tools()[0], '-box', '-enc', 'UTF-8', '-f', '1', '-l', str(count), 'src.pdf'], cwd=folder)
    except RuntimeError:
        return {}
    sizes = {}
    # pdftoppm renders the MediaBox, and "Page size" is the CropBox, so the larger of the boxes counts.
    for n, box, x0, y0, x1, y1 in re.findall(r'^Page\s+(\d+)\s+(MediaBox|CropBox):\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)',
                                             out.decode('utf-8', 'replace'), re.M):
        w, h = abs(float(x1) - float(x0)), abs(float(y1) - float(y0))
        old = sizes.get(int(n), (0, 0))
        sizes[int(n)] = (w, h) if w * h > old[0] * old[1] else old
    return sizes


TEXT_RE = re.compile(r'<text top="(-?\d+)" left="(-?\d+)" width="(\d+)" height="(\d+)"[^>]*>(.*?)</text>', re.S)
PAGE_RE = re.compile(r'<page number="(\d+)"[^>]*height="(\d+)" width="(\d+)">(.*?)</page>', re.S)


def text_layer_lines(tmp):
    # Returns {page number: (width, height, lines)} of the text layer in pdftohtml units, or {} when pdftohtml fails.
    from calibre.constants import isbsd
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML
    # OCR programs make the text layer invisible, so pdftohtml needs -hidden to give it.
    cmd = [PDFTOHTML, '-hidden', '-enc', 'UTF-8', '-xml', '-i', '-q', '-nodrm', 'src.pdf', 'layer.xml']
    if isbsd:
        cmd.remove('-nodrm')
    try:
        _run(cmd, cwd=tmp)
        with open(os.path.join(tmp, 'layer.xml'), encoding='utf-8', errors='replace') as f:
            raw = f.read()
    except Exception:
        return {}
    pages = {}
    for page in PAGE_RE.finditer(raw):
        rows = []
        for m in TEXT_RE.finditer(page.group(4)):
            top, left, w, h = (int(v) for v in m.groups()[:4])
            text = unescape(re.sub(r'<[^>]+>', '', m.group(5))).strip()
            if not text:
                continue
            # Parts of one line have about the same top; a wide gap between them separates two columns.
            for row in rows:
                if abs(row[1] - top) <= h / 4 and left - row[2] <= 3 * h and row[0] - (left + w) <= 3 * h:
                    row[0], row[2], row[3] = min(row[0], left), max(row[2], left + w), max(row[3], top + h)
                    row[4].append((left, text))
                    break
            else:
                rows.append([left, top, left + w, top + h, [(left, text)]])
        lines = [(x0, y0, x1 - x0, y1 - y0, ' '.join(t for _, t in sorted(parts))) for x0, y0, x1, y1, parts in rows]
        pages[int(page.group(1))] = (int(page.group(3)), int(page.group(2)), lines)
    return pages


def fill_from_text_layer(pages, layer, pictures=None):
    # A text layer line where OCR found no line is text that Tesseract did not read, such as underlined words.
    out, added = [], 0
    pictures = pictures or {}
    for number, (width, height, lines) in pages:
        layer_width, layer_height, layer_lines = layer.get(number, (0, 0, []))
        # On a page with no OCR text, such as a photo, the text layer can only be old OCR of the picture.
        if not (width and height and layer_width and layer_height and lines):
            out.append((number, (width, height, lines)))
            continue
        sx, sy = width / layer_width, height / layer_height
        # The text layer box is the full font height; an added line gets the height of the OCR lines of the page.
        line_height = _median(line[3] for line in lines)
        found = []
        for x, y, w, h, text in layer_lines:
            x0, y0, x1, y1 = x * sx, y * sy, (x + w) * sx, (y + h) * sy
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            # The text layer of a picture is old OCR of its labels, and the picture itself is in the book.
            if any(px <= cx <= px + pw and py <= cy <= py + ph for px, py, pw, ph, _ in pictures.get(number, ())):
                continue
            # A line of small letters has a low OCR box, so the overlap uses the lower box.
            over = [t for lx, ly, lw, lh, t in lines
                    if min(y1, ly + lh) - max(y0, ly) > LAYER_OVERLAP * min(y1 - y0, lh) and min(x1, lx + lw) > max(x0, lx)]
            letters = len(re.findall(r'\w', text))
            # Marks read from an underline also overlap the line, so OCR text covers it only with half of its letters.
            covered = len(re.findall(r'\w', ' '.join(over))) * 2 >= letters
            # A lost line is between text lines; text near the edge of a page is more often a picture or a mark.
            between = any(ly + lh <= y0 for _, ly, _, lh, _ in lines) and any(ly >= y1 for _, ly, _, _, _ in lines)
            if covered or not between or letters < MIN_LOST_LINE_LETTERS:
                continue
            # OCR programs end a split word with a soft hyphen, and calibre joins words only at a hyphen.
            text = re.sub(r'\s+', ' ', text.replace('\xad', '-'))
            top = round((y0 + y1 - line_height) / 2)
            found.append((round(x0), top, round(x1 - x0), line_height, text))
        added += len(found)

        def inside(line):
            # An OCR box inside an added line is a misread part of it, such as marks read from an underline.
            cy = line[1] + line[3] / 2
            return any(fx - fh / 2 <= line[0] and line[0] + line[2] <= fx + fw + fh / 2 and fy <= cy <= fy + fh
                       for fx, fy, fw, fh, _ in found)
        lines = sorted([line for line in lines if not inside(line)] + found, key=lambda line: (line[1], line[0])) if found else lines
        out.append((number, (width, height, lines)))
    return out, added


def _work_copy(tmp, pdf_path, tessdata, lang):
    # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
    shutil.copyfile(pdf_path, os.path.join(tmp, 'src.pdf'))
    if not tessdata:
        return None
    # The model folder is in the calibre settings, which can have a non-ASCII path, so Tesseract gets a copy.
    os.makedirs(os.path.join(tmp, 'tessdata'))
    shutil.copyfile(os.path.join(tessdata, lang + '.traineddata'), os.path.join(tmp, 'tessdata', lang + '.traineddata'))
    return 'tessdata'


def sample_text(plugin_path, tess, pdf_path, lang_code, numbers, log, variant='fast', with_conf=False):
    # Returns the OCR text of a few pages, so that the plugin can compare it with the text layer before a full OCR run.
    from calibre.ebooks.metadata.pdf import get_tools
    lang = tess_lang(lang_code)
    tessdata = tessdata_dir(plugin_path, tess, lang, log, variant)
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_sample_') as tmp:
        tessdata = _work_copy(tmp, pdf_path, tessdata, lang)
        sizes = page_sizes(tmp, max(numbers))

        def read(n):
            image = _render(get_tools()[1], n, tmp, f's{n}', dpi=page_dpi(sizes.get(n)))
            try:
                lines, confs = {}, []
                for word in parse_words(_tsv(tess, tessdata, lang, image, 3, tmp)):
                    lines.setdefault(word[6], []).append(word[5])
                    confs.append(word[4])
                return '\n'.join(' '.join(line) for line in lines.values()), confs
            finally:
                os.remove(os.path.join(tmp, image))

        with ThreadPoolExecutor(min(len(numbers), MAX_WORKERS)) as ex:
            found = list(ex.map(read, numbers))
    # With the confidences, each page gives its text and its mean confidence, so that a caller can leave out a page of marks.
    return [(text, sum(confs) / len(confs) if confs else 0.0) for text, confs in found] if with_conf else [text for text, _ in found]


def detect_language(plugin_path, tess, pdf_path, log, variant='fast'):
    # Returns the language of a book without one from the OCR of a few pages, or None, which keeps the English model.
    from calibre_plugins.pdf_ocr import language, report
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_lang_') as tmp:
        shutil.copyfile(pdf_path, os.path.join(tmp, 'src.pdf'))
        count = page_count(tmp)
        # Pages across the middle of the book avoid the title pages, and one blank or turned page does not decide.
        numbers = sorted({min(count, max(1, round(count * f))) for f in LANG_SAMPLE_PLACES})
        # The English model reads the letters of most Latin languages without their marks, and the frequent words need no marks.
        found = sample_text(plugin_path, tess, pdf_path, 'en', numbers, log, variant, with_conf=True)
        # A turned page or a page of handwriting gives marks with a low confidence, which are not words of any language.
        code, share = language.guess('\n'.join(text for text, c in found if c >= UNREADABLE_CONF))
        conf = max((c for text, c in found if text.strip()), default=0.0)
        script = None
        # The English model reads another script as Latin marks with a low confidence, and some of them look like frequent words.
        if code is None and (share < SCRIPT_CHECK_SHARE or conf < SCRIPT_CHECK_CONF):
            from calibre.ebooks.metadata.pdf import get_tools
            # The page with the most marks shows the script best, and a blank page gives OSD nothing.
            fullest = max(range(len(found)), key=lambda i: len(found[i][0]))
            image = _render(get_tools()[1], numbers[fullest], tmp, 'script')
            folder = tessdata_dir(plugin_path, tess, 'osd', log, variant)
            folder = _work_copy(tmp, pdf_path, folder, 'osd')
            _, _, script, conf = _osd(tess, folder, image, tmp)
            if script == 'Cyrillic':
                code = language.guess('\n'.join(sample_text(plugin_path, tess, pdf_path, 'ru', numbers, log, variant)), language.CYRILLIC)[0] or 'ru'
            else:
                code = SCRIPT_LANG.get(script)
    text = f"{code or 'none'} from {'the script ' + script if script else 'the frequent words'} of pages {', '.join(str(report.pdf_page(n)) for n in numbers)}"
    log.info(f'PDF OCR: the book has no language, so the plugin found one: {text}')
    report.note('language found', text)
    report.check(language.found_text(code, ocr=True), key='language')
    return code


def ocr_xml(plugin_path, tess, pdf_path, lang_code, log, workers=None, use_layer=False, variant='fast', picture_dir=None):
    # Returns the pdftohtml XML; the pictures that it names go to picture_dir, and with no folder the book gets no pictures.
    pictures = picture_dir is not None
    from calibre.ebooks.metadata.pdf import get_tools
    lang = tess_lang(lang_code)
    tessdata = tessdata_dir(plugin_path, tess, lang, log, variant)
    # calibre can run more than one conversion at a time, so one conversion uses at most MAX_WORKERS processors.
    workers = workers or max(1, min(MAX_WORKERS, (os.cpu_count() or 2) - 1))
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_tess_') as tmp:
        tessdata = _work_copy(tmp, pdf_path, tessdata, lang)
        count = page_count(tmp)
        log.info(f'PDF OCR: Tesseract ({lang}) reads {count} pages with {workers} parallel runs')
        sizes = page_sizes(tmp, count)
        dpis = {n: page_dpi(sizes.get(n)) for n in range(1, count + 1)}
        low = [n for n, d in dpis.items() if d < DPI]
        if low:
            log.warn(f"PDF OCR: {len(low)} pages are very large, so they render at less than {DPI} DPI: "
                     + ', '.join(map(str, low[:10])) + ('…' if len(low) > 10 else ''))
        osd_lock, osd = threading.Lock(), {}

        def osd_dir():
            # Only a page that Tesseract cannot read needs the osd model, so the first such page downloads it.
            with osd_lock:
                if 'dir' not in osd:
                    try:
                        folder = tessdata_dir(plugin_path, tess, 'osd', log, variant)
                        if folder:
                            os.makedirs(os.path.join(tmp, 'osd'))
                            shutil.copyfile(os.path.join(folder, 'osd.traineddata'), os.path.join(tmp, 'osd', 'osd.traineddata'))
                        osd['dir'] = folder and 'osd'
                    except Exception as e:
                        # Without the model, an unreadable page stays a picture, which is still better than its marks.
                        log.warn(f'PDF OCR: no Tesseract osd model, so the plugin cannot turn the pages: {e}')
                        osd['dir'] = False
                return osd['dir']

        jobs = [(get_tools()[1], tess, tessdata, lang, n, tmp, dpis[n], pictures, osd_dir) for n in range(1, count + 1)]
        PICTURE_ERRORS.clear()
        TABLE_ERRORS.clear()
        STYLE_ERRORS.clear()
        TABLES.clear()
        CAPTIONS.clear()
        JOINED_LINES.clear()
        VERSE_LINES.clear()
        PAGE_OFFSET.update(offset=None, last=None)
        pages, failed, recovered, placed, removed, captioned = [], [], 0, {}, 0, {}
        states, uprights = {}, {}
        started = time.monotonic()
        with ThreadPoolExecutor(workers) as ex:
            futures = [ex.submit(_ocr_page, job) for job in jobs]
            for n in range(1, len(futures) + 1):
                try:
                    number, page, found, cut, marks, tabs, (state, upright) = futures[n - 1].result()
                except Exception as e:
                    # One bad page must not discard the OCR text of all other pages.
                    log.error(f'PDF OCR: Tesseract failed on page {n}: {e}')
                    failed.append(n)
                    continue
                finally:
                    # A finished future keeps its result, so the list lets it go and the pictures do not stay in memory.
                    futures[n - 1] = None
                pages.append((number, page))
                if upright:
                    uprights[number] = dict(upright)
                if state:
                    states.setdefault(state.split()[0], []).append(number)
                recovered += found
                removed += marks
                for i, (x, y, w, h, data, caption, area) in enumerate(cut, 1):
                    name = f'ocr-picture-{number}-{i}.jpg'
                    try:
                        with open(os.path.join(picture_dir, name), 'wb') as f:
                            f.write(data)
                    except OSError as e:
                        # The text of the page is in the book, and only this picture is not.
                        log.warn(f'PDF OCR: could not save a picture of page {number}: {e}')
                        if caption:
                            # The caption is no longer an OCR line, so it goes back as a line under the picture.
                            lh = _median([line[3] for line in page[2]], 1)
                            page[2].append((area[0], area[1] + area[3] - lh, area[2], lh, caption))
                            page[2].sort(key=lambda line: (line[1], line[0]))
                        continue
                    placed.setdefault(number, []).append((x, y, w, h, name))
                    if caption:
                        CAPTIONS[name] = caption
                        # The text layer must not give the caption a second time where it is no longer an OCR line.
                        captioned.setdefault(number, []).append((*area, name))
                for i, (x, y, w, h, data, rows, ruled) in enumerate(tabs, 1):
                    name = f'ocr-table-{number}-{i}.jpg'
                    try:
                        with open(os.path.join(picture_dir, name), 'wb') as f:
                            f.write(data)
                    except OSError as e:
                        log.warn(f'PDF OCR: could not save a table of page {number}: {e}')
                        continue
                    TABLES[name] = (rows, ruled)
                    placed.setdefault(number, []).append((x, y, w, h, name))
                if tabs and number in placed:
                    # calibre puts each picture before the first text below its top, so the pictures of a page go from top to bottom.
                    placed[number].sort(key=lambda p: (p[1], p[0]))
                del cut, tabs
        seconds = time.monotonic() - started
        if TABLE_ERRORS:
            log.warn(f'PDF OCR: the table search failed on {len(TABLE_ERRORS)} pages, so their tables stay text: {TABLE_ERRORS[0]}')
        if PICTURE_ERRORS:
            log.warn(f'PDF OCR: the picture search failed on {len(PICTURE_ERRORS)} pages, so they use the blocks of Tesseract: '
                     f'{PICTURE_ERRORS[0]}')
        layer = text_layer_lines(tmp) if use_layer else {}
        # The text layer of a turned page has the coordinates of the page as it is in the PDF.
        for number in states.get('turned', []):
            layer.pop(number, None)
    from calibre_plugins.pdf_ocr import report
    report.note('Tesseract pages', f"{count} pages with {workers} parallel runs, {seconds:.1f} s "
                f"({seconds / max(1, count):.1f} s per page), failed: {', '.join(map(str, failed)) or 'none'}")
    report.note('Tesseract lost lines', f'{recovered} read again from the gaps they left')
    PAGE_STATES.clear()
    PAGE_STATES.update(states)
    checks = {'turned': ('was upside down or on its side; the plugin turned it, so make sure that its text, pictures and tables are in the correct order',
                         'were upside down or on their side; the plugin turned them, so make sure that their text, pictures and tables are in the correct order'),
              'picture': ('is not text, for example handwriting or a map, so the book shows it as a picture', 'are not text, for example handwriting or a map, so the book shows them as pictures'),
              'unreadable': ('is not text, and the book has the marks that OCR read, because the conversion makes no pictures', 'are not text, and the book has the marks that OCR read, because the conversion makes no pictures')}
    for state, text in (('turned', 'turned upright'), ('picture', 'not text, so they stay as pictures'),
                        ('unreadable', 'not text, but the book has no pictures, so they keep the OCR marks')):
        if states.get(state):
            numbers = ', '.join(str(report.pdf_page(n)) for n in sorted(states[state]))
            log.info(f'PDF OCR: {len(states[state])} pages {text}: {numbers}')
            report.note(f'Tesseract pages {state}', numbers)
            many = len(states[state]) > 1
            report.check(f"PDF page{'s' if many else ''} {numbers} {checks[state][many]}.")
    if pictures:
        report.note('Tesseract tables', f'{len(TABLES)} found')
        pages_with = sum(1 for items in placed.values() if any(name not in TABLES for *_, name in items))
        report.note('Tesseract pictures', f'{sum(map(len, placed.values())) - len(TABLES)} cut from {pages_with} pages, '
                    f'{removed} lines of marks in them removed')
    pages, added = fill_from_text_layer(pages, layer, {n: placed.get(n, []) + captioned.get(n, []) for n in set(placed) | set(captioned)})
    # The text layer can give the head again, so the heads go after the fill.
    pages, heads, feet, (PAGE_OFFSET['offset'], PAGE_OFFSET['last']) = _running_heads(pages)
    report.note('Tesseract running heads', f'{heads} heads and {feet} page numbers removed')
    try:
        found = fontstyle.decide(pages, BODY_MIN, BODY_MAX)
        report.note('Tesseract styles', f"{found['b']} bold and {found['i']} italic words")
    except Exception as e:
        # The words keep their text without styles, which is the same book as before this step.
        STYLE_ERRORS.append(f'{type(e).__name__}: {e}')
    if STYLE_ERRORS:
        log.warn(f'PDF OCR: the bold and italic search failed {len(STYLE_ERRORS)} times, so those words have no style: {STYLE_ERRORS[0]}')
    if any(lines for _, _, lines in layer.values()):
        report.note('text layer lines', f'{added} added where Tesseract found no line')
    if failed and len(failed) == count:
        raise ValueError(f'PDF OCR: Tesseract failed on all {count} pages, see the log for the errors.')
    if failed:
        log.warn(f"PDF OCR: Tesseract failed on {len(failed)} of {count} pages: {', '.join(map(str, failed))}")
        report.check(f"Tesseract failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in failed)}, so their text is not in the book.")
    return to_xml(pages, placed, uprights)


def convert(plugin, stream, options, file_ext, log, accelerators, tess, lang_code, use_layer=False):
    # calibre's PDF Input reflows the OCR lines as it reflows the XML of pdftohtml, with the calibre engine.
    from calibre.ebooks.conversion.plugins.pdf_input import PDFInput
    from calibre.ebooks.pdf import pdftohtml as pdftohtml_module
    variant = 'best' if getattr(options, 'pdf_ocr_engine', '') == 'tesseract_best' else 'fast'
    picture_dir = tempfile.mkdtemp(prefix='pdf_ocr_pictures_')
    try:
        xml = ocr_xml(plugin.plugin_path, tess, stream.name, lang_code, log, use_layer=use_layer, variant=variant,
                      picture_dir=None if options.no_images else picture_dir)
    except BaseException:
        shutil.rmtree(picture_dir, ignore_errors=True)
        raise
    original, engine = pdftohtml_module.pdftohtml, options.pdf_engine

    def ocr_pdftohtml(output_dir, pdf_path, no_images, as_xml=False):
        with open(os.path.join(output_dir, 'index.xml'), 'wb') as f:
            f.write(xml)
        for name in os.listdir(picture_dir):
            shutil.move(os.path.join(picture_dir, name), os.path.join(output_dir, name))

    pdftohtml_module.pdftohtml = ocr_pdftohtml
    options.pdf_engine = 'calibre'
    try:
        return PDFInput.convert(plugin, stream, options, file_ext, log, accelerators)
    finally:
        pdftohtml_module.pdftohtml = original
        options.pdf_engine = engine
        shutil.rmtree(picture_dir, ignore_errors=True)
