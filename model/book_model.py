# The book model of all routes: what an OCR engine or the text layer gives for each page, from which model_html makes the book.

import dataclasses
import json
import os
import re
import shutil
from calibre_plugins.pdf_ocr.page.common import DPI

# With PDF_OCR_DUMP_MODEL set to a folder, each conversion writes its model there as JSON, so that you can examine the OCR result.
DUMP_ENV = 'PDF_OCR_DUMP_MODEL'
# With PDF_OCR_LOAD_MODEL set to such a folder, a conversion takes the model and its pictures from there, without OCR.
LOAD_ENV = 'PDF_OCR_LOAD_MODEL'
VERSION = 4
# The names of the files of each route, so that the HTML repairs treat all pictures in the same way.
PICTURE_NAME = 'ocr-picture-{}-{}.jpg'
TABLE_NAME = 'ocr-table-{}-{}.jpg'
# Older models have the Tesseract code of the language, so their language gets no check; model_html finds their blocks again.
OLD_VERSIONS = (2, 3)


@dataclasses.dataclass
class Word:
    text: str
    # Left, top, width and height in pixels of the page image, or None when a repair changed the words of the line.
    box: object
    # 'b' for bold, 'i' for italic, as font_style.decide gives them.
    style: str = ''
    # The OCR confidence from 0 to 100; -1 for a word without one, such as a word of the text layer.
    conf: float = -1.0
    # One sign for each letter: '^' raised, '_' lowered, '|' a large first letter, ' ' on the line; empty when all letters are on the line.
    script: str = ''


@dataclasses.dataclass
class Line:
    box: tuple
    text: str
    words: list
    # 'text', 'running_head', 'page_number', 'marks' of a raised footnote mark, 'chapter_mark' above a chapter start, or 'section_mark', a number in a gap.
    role: str = 'text'


@dataclasses.dataclass
class Picture:
    box: tuple
    name: str
    # 'picture' or 'table'.
    kind: str = 'picture'
    caption: str = ''
    # The cell texts of a table by row, and whether the table has rules.
    rows: list = dataclasses.field(default_factory=list)
    ruled: bool = False


@dataclasses.dataclass
class Block:
    # Docling labels ('section_header', 'text', 'list_item', 'document_index', 'footnote', 'picture', 'table'), and our 'verse' and 'page_anchor' of an empty page.
    kind: str
    # The page number of the anchor at the start of the block, or None.
    anchor: object = None
    # Each line is [page number, line index on the page, join, page anchor or None]; join is 'start', 'space', 'glue', 'hyphen' or 'br'.
    lines: list = dataclasses.field(default_factory=list)
    # [page number, picture index on the page] of a picture or a table.
    picture: object = None
    # 'center' for a line in the middle of the page.
    align: str = ''
    # 1 for a chapter title and 2 for a subtitle or a subheading, for a section_header.
    level: int = 0
    # False for a chapter title right after another title, so that the book gets no file with only a title.
    page_break: bool = True
    # True for the first paragraph of a chapter without a title, which starts a file and gets its first words in the contents.
    chapter: bool = False
    # True for a chapter number of level 2 below the title of its part, which starts a file too.
    in_part: bool = False
    # True for the first paragraph after a scene break, a wide empty band or an ornament between paragraphs of one page.
    scene: bool = False
    # True for a paragraph after an empty line that is no sure scene break.
    gap: bool = False
    # The word height of a heading in points, only for the choice of the heading levels, so the saved model does not have it.
    size: float = 0.0


@dataclasses.dataclass
class Page:
    number: int
    width: int
    height: int
    dpi: int
    # '', 'turned', 'picture' or 'unreadable', as the page OCR found it.
    state: str = ''
    lines: list = dataclasses.field(default_factory=list)
    pictures: list = dataclasses.field(default_factory=list)
    # True for a page that OCR read in a book from a text layer.
    scanned: bool = False


@dataclasses.dataclass
class Book:
    # The language code of the book, such as 'lt', or None.
    lang: object
    # The printed page number is the PDF page number minus this offset, or None when the book shows no page numbers.
    page_offset: object = None
    # The last PDF page with a printed page number, or None.
    page_last: object = None
    # The size of the PDF file, so that a loaded model belongs to the same PDF.
    pdf_bytes: int = 0
    pages: list = dataclasses.field(default_factory=list)
    # The logical blocks in reading order, which model_html finds and writes as HTML.
    blocks: list = dataclasses.field(default_factory=list)
    version: int = VERSION
    # The route that made the model, so that one route does not load the model of the other route.
    source: str = 'tesseract'
    # The offset of the roman page numbers of the front matter and True for small letters, or None.
    page_roman: object = None
    # (first page, last page, offset) of each part when the offset changes in the book, for example after blank pages that the scan skips.
    page_parts: tuple = ()
    # The PDF bookmarks without a heading as (page, title, chapter), for the contents only.
    toc_extra: list = dataclasses.field(default_factory=list)
    # The words that a hyphen split at a line end before a capital, so that the word repair can join them.
    line_splits: set = dataclasses.field(default_factory=set)
    # The words of the lines in another language, so that the word repair does not give them the marks of the book language.
    foreign: set = dataclasses.field(default_factory=set)
    # The insets of each page as {page number: [lines of one inset]}, which go to blocks of their own.
    insets: dict = dataclasses.field(default_factory=dict)

    def offset_at(self, number):
        # The offset of a PDF page; the pages between two parts belong to the part before them.
        return next((offset for first, _, offset in reversed(self.page_parts) if number >= first), self.page_parts[0][2] if self.page_parts else self.page_offset)

    def lines_by_page(self):
        return {page.number: page.lines for page in self.pages}

    def unsure_words(self, limit):
        # A word that OCR read well once is a real word of the book, so only words with a low confidence at each place count.
        best, mixed = {}, self.has_scans() or not self.measured()
        for page in self.pages:
            for line in page.lines:
                for w in getattr(line, 'words', ()):
                    # The text layer has no confidence, but beside a few scanned pages or lines its words are the sure ones.
                    conf = 100.0 if mixed and w.conf < 0 and not page.scanned else w.conf
                    for token in re.findall(r'[^\W\d_]+', w.text):
                        best[token] = max(best.get(token, -1.0), conf)
        return {token for token, conf in best.items() if 0 <= conf < limit}

    def has_scans(self):
        return any(page.scanned for page in self.pages)

    def measured(self):
        # An engine that measures each word gives a confidence, and a few such pages in a text layer do not decide for the book.
        confs = [w.conf >= 0 for page in self.pages for line in page.lines for w in line.words]
        return sum(confs) * 2 > len(confs)

    def point_scales(self):
        # The measures are in points, because a large page renders at a lower DPI than the others.
        return {page.number: point_scale(page.dpi) for page in self.pages}


def point_scale(dpi):
    return 72 / (dpi or DPI)


def _words(text):
    tokens = str(text).split(' ')
    words = getattr(text, 'words', ())
    boxes = getattr(text, 'boxes', ())
    confs = getattr(text, 'confs', ())
    # A repair that changed the word count leaves the measures of the old words, so the model keeps only the measures that fit.
    style = [w[2] if len(w) > 2 else '' for w in words] if len(words) == len(tokens) else [''] * len(tokens)
    box = [tuple(b) for b in boxes] if len(boxes) == len(tokens) else [None] * len(tokens)
    conf = list(confs) if len(confs) == len(tokens) else [-1.0] * len(tokens)
    return [Word(*w) for w in zip(tokens, box, style, conf)]


def _line(line, role='text'):
    x, y, w, h, text = line[:5]
    return Line((x, y, w, h), str(text), _words(text), role)


class Placed:
    # The pictures and the tables of each page; a picture goes to the disk at once, so that it does not stay in memory.
    def __init__(self, folder, log):
        self.folder, self.log, self.count = folder, log, 0
        # The places by page number, and the tables as (rows, ruled) and the captions by picture name.
        self.places, self.tables, self.captions = {}, {}, {}

    def on(self, number):
        # calibre puts each picture before the first text below its top, so the pictures of a page go from top to bottom.
        return sorted(self.places.get(number, []), key=lambda p: (p[1], p[0]))

    def _name(self, form, number, table):
        return form.format(number, 1 + sum((name in self.tables) == table for *_, name in self.places.get(number, ())))

    def picture(self, number, box, data, caption):
        # Returns False after a file error, because the text of the page is still a book, and then the caller keeps the caption as text.
        name = self._name(PICTURE_NAME, number, False)
        try:
            with open(os.path.join(self.folder, name), 'wb') as f:
                f.write(data)
        except OSError as e:
            self.log.warn(f'PDF OCR: could not save a picture of page {number}: {e}')
            return False
        self.places.setdefault(number, []).append((*box, name))
        if caption:
            self.captions[name] = caption
        self.count += 1
        return True

    def table(self, number, box, rows, ruled):
        # The name only identifies the table in the model, because the book shows the table as HTML without a file.
        name = self._name(TABLE_NAME, number, True)
        self.places.setdefault(number, []).append((*box, name))
        self.tables[name] = (rows, ruled)


def build(lang, pages, dpis, states, placed, replace=None, junk=frozenset(), pdf_bytes=0):
    # The model finds the running heads and the page offset itself, so the OCR gives every line as text or OCR marks.
    state_of = {n: state for state, numbers in states.items() for n in numbers}
    book = Book(lang, None, None, pdf_bytes)
    for number, (width, height, lines) in pages:
        page = Page(number, width, height, dpis.get(number, 0), state_of.get(number, ''))
        for line in lines:
            # A mark above a lowered chapter start waits for the order of all chapters, which gives its number.
            role = 'chapter_mark' if getattr(line[4], 'chapter_mark', False) else 'section_mark' if getattr(line[4], 'section_mark', False) else 'marks' if id(line) in junk else 'text'
            page.lines.append(_line((replace or {}).get(id(line), line), role))
        for x, y, w, h, name in placed.on(number):
            rows, ruled = placed.tables.get(name, ([], False))
            kind = 'table' if name in placed.tables else 'picture'
            page.pictures.append(Picture((x, y, w, h), name, kind, str(placed.captions.get(name, '')), [list(map(str, r)) for r in rows], bool(ruled)))
        book.pages.append(page)
    return book


def from_dict(data):
    # The JSON of dump() gives the model again, so that a change of model_html can run without the OCR.
    pages = []
    for p in data['pages']:
        lines = [Line(tuple(ln['box']), ln['text'], [Word(w['text'], tuple(w['box']) if w['box'] else None, w['style'], w['conf'], w.get('script', ''))
                                                     for w in ln['words']], ln['role']) for ln in p['lines']]
        pictures = [Picture(tuple(x['box']), x['name'], x['kind'], x['caption'], x.get('rows', []), x.get('ruled', False)) for x in p['pictures']]
        pages.append(Page(p['number'], p['width'], p['height'], p['dpi'], p['state'], lines, pictures, p.get('scanned', False)))
    # model_html finds the blocks again in each conversion, so the saved blocks are only for a review.
    return Book(data['lang'], data['page_offset'], data.get('page_last'), data.get('pdf_bytes', 0), pages, source=data.get('source', 'tesseract'))


def to_dict(book):
    # The values that model_html finds again in each conversion stay out of the saved model.
    data = dataclasses.asdict(book)
    del data['toc_extra'], data['line_splits'], data['foreign'], data['insets']
    for block in data['blocks']:
        del block['size']
    return data


def _paths(folder, pdf_path):
    stem = os.path.join(folder, os.path.splitext(os.path.basename(pdf_path))[0])
    return stem + '.model.json', stem + '.pictures'


def dump(book, pdf_path, log, picture_dir=None):
    folder = os.environ.get(DUMP_ENV)
    if not folder:
        return None
    try:
        os.makedirs(folder, exist_ok=True)
        path, pictures = _paths(folder, pdf_path)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(to_dict(book), f, ensure_ascii=False, indent=1)
        if picture_dir:
            # The pictures go with the model, because a conversion from the model cuts no pictures.
            shutil.rmtree(pictures, ignore_errors=True)
            shutil.copytree(picture_dir, pictures)
        log.info(f'PDF OCR: book model written to {path}')
        return path
    except Exception as e:
        # The model is only for a review, so a failure must not stop the conversion.
        log.warn(f'PDF OCR: could not write the book model: {e}')
        return None


def load(pdf_path, lang, log, picture_dir=None, source='tesseract'):
    # Returns the model of an earlier conversion, or None, so that the conversion runs the OCR.
    folder = os.environ.get(LOAD_ENV)
    if not folder:
        return None
    path, pictures = _paths(folder, pdf_path)
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        # The name of the PDF finds the model, so its size and the language make sure that it is the same book.
        if data.get('version') not in OLD_VERSIONS + (VERSION,) or data.get('pdf_bytes') not in (0, None, os.path.getsize(pdf_path)) or data['version'] == VERSION and data.get('lang') != lang or data.get('source', 'tesseract') != source:
            log.warn(f'PDF OCR: the book model in {path} is for another PDF, language, version or route, so the plugin makes it again')
            return None
        if picture_dir and os.path.isdir(pictures):
            for name in os.listdir(pictures):
                shutil.copy2(os.path.join(pictures, name), os.path.join(picture_dir, name))
    except (OSError, ValueError) as e:
        log.warn(f'PDF OCR: no book model to load ({e}), so the plugin runs the OCR')
        return None
    log.info(f'PDF OCR: book model loaded from {path}, without OCR')
    book = from_dict(data)
    files = set(os.listdir(pictures)) if picture_dir and os.path.isdir(pictures) else set()
    for page in book.pages:
        # A table is HTML and needs no file, but a picture stays only with its file, so the book names no missing file.
        page.pictures = [p for p in page.pictures if p.kind == 'table' and p.rows or p.name in files]
    return book
