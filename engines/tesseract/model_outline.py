# The bookmarks of the PDF, which give the chapter titles and their pages, against the headings of the book model.

import collections
import difflib
import os
import re
import shutil
import tempfile
from calibre_plugins.pdf_ocr.engines.tesseract.common import _run

# A book has fewer chapters than half its pages, so a bookmark on most pages marks the scans, not the chapters.
CHAPTER_RATE = 0.5
# A title and a heading that differ only by a few OCR errors are the same text.
SAME_TEXT = 0.8
# A heading can have a chapter label or a subtitle that its bookmark does not have, so only most of the shorter text must match.
PART_TEXT = 0.6
PART_MIN = 6
# A bookmark title is short, so a block of more lines is a paragraph that starts with the same words.
TITLE_LINES = 3
# Only these blocks can be a heading that the type size did not show.
TEXT_KINDS = ('text', 'verse', 'list_item')


def read(pdf_path):
    # Returns the bookmarks as (depth, title, PDF page) in their order, or [] when the PDF has none or pdftohtml fails.
    from calibre.constants import isbsd
    from calibre.ebooks.pdf.pdftohtml import PDFTOHTML
    from calibre.utils.xml_parse import safe_xml_fromstring
    tmp = tempfile.mkdtemp(prefix='pdf_ocr_outline_')
    try:
        path = os.path.abspath(pdf_path)
        # On Windows, pdftohtml cannot open some non-ASCII paths, so it gets a copy with a short name, as in calibre.
        if not path.isascii():
            shutil.copyfile(path, os.path.join(tmp, 'src.pdf'))
            path = 'src.pdf'
        # The outline comes with the first page, so pdftohtml reads only one page and no images.
        cmd = [PDFTOHTML, '-f', '1', '-l', '1', '-xml', '-i', '-enc', 'UTF-8', '-noframes', '-nomerge', '-nodrm', '-q', path, 'outline']
        if isbsd:
            cmd.remove('-nodrm')
        _run(cmd, cwd=tmp)
        with open(os.path.join(tmp, 'outline.xml'), 'rb') as f:
            raw = f.read()
        found = re.search(rb'<outline>.*</outline>', raw, re.S)
        if not found:
            return []
        out = []

        def walk(node, depth):
            for child in node:
                if child.tag == 'item' and child.get('page', '').isdigit():
                    out.append((depth, ' '.join(''.join(child.itertext()).split()), int(child.get('page'))))
                elif child.tag == 'outline':
                    walk(child, depth + 1)
        walk(safe_xml_fromstring(found.group(0)), 0)
        return out
    except Exception:
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _key(text):
    return ' '.join(re.findall(r'\w+', text.casefold()))


def useful(items, pages):
    # Scan programs can add a bookmark to each page, with the file name or one text, so such bookmarks are no chapters.
    items = [(d, t, p) for d, t, p in items if _key(t) and 1 <= p <= pages]
    top = min((d for d, _, _ in items), default=0)
    if sum(1 for d, _, _ in items if d == top) > CHAPTER_RATE * pages:
        return []
    kinds = collections.Counter(_key(t) for _, t, _ in items)
    if len(items) > 1 and kinds.most_common(1)[0][1] * 2 > len(items):
        return []
    return items


def _same(title, text, part=True):
    a, b = _key(title), _key(text)
    if not a or not b:
        return False
    # A short title, such as the chapter number "V", must be the whole text.
    if min(len(a), len(b)) < PART_MIN:
        return a == b
    if difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= SAME_TEXT:
        return True
    match = difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b))
    return part and match.size >= PART_TEXT * min(len(a), len(b))


def _numbers(text):
    return set(re.findall(r'\d+', text))


def apply(book, items):
    # Finds the heading of each bookmark, makes a short text block with its title a heading, and gives the rest to the contents.
    lines = {page.number: page.lines for page in book.pages}

    def text(block):
        return ' '.join(lines[n][i].text for n, i, *_ in block.lines)
    starts = collections.defaultdict(list)
    after, before = {}, {}
    for a, b in zip(book.blocks, book.blocks[1:]):
        after[id(a)], before[id(b)] = b, a
    for b in book.blocks:
        if b.lines:
            starts[b.lines[0][0]].append(b)

    def head_text(b):
        # A long title can go on in a short block below its heading, so the bookmark can have the text of both.
        nxt = after.get(id(b))
        return text(b) + (' ' + text(nxt) if nxt is not None and nxt.kind in TEXT_KINDS and len(nxt.lines) <= TITLE_LINES else '')

    def same(title, block, part):
        # Other numbers are another chapter, such as "Chapter 5" and "Chapter 6", also when the other words are the same.
        texts = (text(block), head_text(block)) if block.kind == 'section_header' else (text(block),)
        return any(_same(title, t, part) and not (_numbers(title) and _numbers(t) and _numbers(title) != _numbers(t)) for t in texts)
    found = [[depth, title, page, None, False] for depth, title, page in items]
    used = set()

    def take(item, test, step, new=False):
        block = next((b for b in starts.get(item[2] + step, []) if id(b) not in used and test(b)), None)
        if block is not None:
            used.add(id(block))
            item[3], item[4] = block, new
    # The own page comes before the next page, and a whole match before a part match, so a bookmark does not take the next chapter.
    for step in (0, 1):
        for part in (False, True):
            for item in found:
                if item[3] is None:
                    take(item, lambda b: b.kind == 'section_header' and same(item[1], b, part), step)
    for step in (0, 1):
        for item in found:
            if item[3] is None:
                take(item, lambda b: b.kind in TEXT_KINDS and len(b.lines) <= TITLE_LINES and same(item[1], b, False), step, True)
    # A bookmark can name a chapter by its number only, so it takes a heading of its page that no other bookmark has.
    for step in (0, 1):
        for item in found:
            if item[3] is None and not re.search(r'[^\W\d_]', item[1]):
                take(item, lambda b: b.kind == 'section_header', step)
    # The depth of the bookmarks of the chapters that the book model found sets the level of the other bookmarks.
    depths = collections.Counter(d for d, _, _, b, made in found if b is not None and not made and b.level == 1)
    top = depths.most_common(1)[0][0] if depths else min((d for d, *_ in found), default=0)
    made, extra, gone = 0, [], set()
    for depth, title, page, block, new in found:
        if block is not None and not new and depth <= top:
            # The bookmarks name the chapters, so a heading of a chapter bookmark starts a chapter, also in small type.
            block.level = 1
        if new:
            prev = before.get(id(block))
            # A short line above the title at the page top is a part label, so it goes into the same heading.
            if (prev is not None and prev.kind in TEXT_KINDS and len(prev.lines) <= TITLE_LINES and id(prev) not in used
                    and prev.lines[0][0] == block.lines[0][0] and starts[prev.lines[0][0]][0] is prev):
                block.lines = [ln[:2] + ['space', None] for ln in prev.lines] + block.lines
                block.anchor = prev.anchor if prev.anchor is not None else block.anchor
                gone.add(id(prev))
            block.kind, block.level, block.page_break = 'section_header', 1 if depth <= top else 2, True
            made += 1
        elif block is None:
            extra.append((page, title, depth <= top))
    book.blocks[:] = [b for b in book.blocks if id(b) not in gone]
    book.toc_extra = extra
    return len(found) - made - len(extra), made, len(extra)
