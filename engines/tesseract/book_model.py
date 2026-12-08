# The book model of the Tesseract route: what the OCR found on each page, before the layout for calibre's reflow.

import dataclasses
import json
import os
import re

# With PDF_OCR_DUMP_MODEL set to a folder, each conversion writes its model there as JSON, so that you can examine the OCR result.
DUMP_ENV = 'PDF_OCR_DUMP_MODEL'
VERSION = 1


@dataclasses.dataclass
class Word:
    text: str
    # Left, top, width and height in pixels of the page image, or None when a repair changed the words of the line.
    box: object
    # 'b' for bold, 'i' for italic, as font_style.decide gives them.
    style: str = ''
    # The Tesseract confidence from 0 to 100; -1 for a word without one, such as a word of the text layer.
    conf: float = -1.0


@dataclasses.dataclass
class Line:
    box: tuple
    text: str
    words: list
    # 'text', 'running_head' or 'page_number'.
    role: str = 'text'


@dataclasses.dataclass
class Picture:
    box: tuple
    name: str
    # 'picture' or 'table'.
    kind: str = 'picture'
    caption: str = ''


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


@dataclasses.dataclass
class Book:
    lang: str
    # The printed page number is the PDF page number minus this offset, or None when the book shows no page numbers.
    page_offset: object = None
    pages: list = dataclasses.field(default_factory=list)
    version: int = VERSION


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


def build(lang, all_pages, kept_pages, dpis, states, placed, captions, tables, offset):
    # all_pages has the lines before the removal of running heads and page numbers, and kept_pages the lines after it.
    state_of = {n: state for state, numbers in states.items() for n in numbers}
    kept = {number: {id(line) for line in lines} for number, (_, _, lines) in kept_pages}
    book = Book(lang, offset)
    for number, (width, height, lines) in all_pages:
        page = Page(number, width, height, dpis.get(number, 0), state_of.get(number, ''))
        for line in lines:
            role = 'text'
            if id(line) not in kept.get(number, set()):
                role = 'page_number' if re.fullmatch(r'\W*\d{1,4}\W*', str(line[4])) else 'running_head'
            page.lines.append(_line(line, role))
        for x, y, w, h, name in placed.get(number, []):
            kind = 'table' if name in tables else 'picture'
            page.pictures.append(Picture((x, y, w, h), name, kind, str(captions.get(name, ''))))
        book.pages.append(page)
    return book


def to_dict(book):
    return dataclasses.asdict(book)


def dump(book, pdf_path, log):
    folder = os.environ.get(DUMP_ENV)
    if not folder:
        return None
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, os.path.splitext(os.path.basename(pdf_path))[0] + '.model.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(to_dict(book), f, ensure_ascii=False, indent=1)
        log.info(f'PDF OCR: book model written to {path}')
        return path
    except Exception as e:
        # The model is only for a review, so a failure must not stop the conversion.
        log.warn(f'PDF OCR: could not write the book model: {e}')
        return None
