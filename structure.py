# Chapter headings and running heads of an OCR book, which calibre's reflow finds only for English words.

import collections
import html
import re

from calibre_plugins.pdf_ocr.layerfix import continues, open_end, write
from calibre_plugins.pdf_ocr.tesseract import MARK

# The first text of each page in calibre's HTML: its id names the page, and calibre centres a title or a running head.
FIRST_RE = re.compile(r'<(p|h[1-6])( id="page_(\d+)"[^>]*)>(.*?)</\1>', re.S)
# A title or a running head has only letters, spaces and hyphens, as calibre's own test for English words.
TITLE_RE = re.compile(r'^[^\W\d_]+(?:[ -][^\W\d_]+)*$')
SIZE_RE = re.compile(r'font-size:([\d.]+)em')
MAX_TITLE_WORDS = 8
MIN_TITLE_LETTERS = 3
# A footnote starts with its mark, a number or a sign, and is short.
NOTE_RE = re.compile(r'^(\d{1,3}|[*†‡§])[ .)]*[^\W\d_]')
MAX_NOTE_CHARS = 600
BLOCK_RE = re.compile(r'<(p|h[1-6]|div|span)\b[^>]*>.*?</\1>', re.S)
# A running head repeats within a few pages, also with short chapters; two poems with the same title are usually further apart.
MAX_HEAD_GAP = 10
# OCR line heights vary a little, so close font sizes count as one size.
SAME_SIZE = 0.05


def _text(inner):
    # An inline tag can be inside a word, such as a large first letter, so only a line break makes a space.
    inner = re.sub(r'<br[^>]*>', ' ', inner)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', '', inner)).split())


def _size(inner):
    sizes = [float(s) for s in SIZE_RE.findall(inner)]
    return max(sizes) if sizes else 1.0


def _continues(after):
    # A text that goes on in lower case is inside a sentence, as after OCR marks of a picture or a drop capital.
    first = next((c for c in _text(re.sub(r'<[^>]*$', '', after[:400])) if c.isalpha()), '')
    return first.islower()


def _find(text):
    found = []
    for m in FIRST_RE.finditer(text):
        title = _text(m.group(4))
        if not (TITLE_RE.match(title) and len(title.split()) <= MAX_TITLE_WORDS
                and title[0].isupper() and sum(c.isalpha() for c in title) >= MIN_TITLE_LETTERS):
            continue
        # calibre aligns a centred title of a verse page to the right, but a verse line starts at the left edge of the text.
        if re.search(r'text-align:(center|right)', m.group(2)):
            found.append((m, title, _size(m.group(4))))
    return found


def _heads(found):
    # A running head is a text that starts near pages; its largest copy that starts a page is the chapter title.
    pages = collections.defaultdict(list)
    for m, title, size in found:
        pages[title.casefold()].append((int(m.group(3)), size, m.start()))
    heads = set()
    for copies in pages.values():
        near = {i for a, b in zip(copies, copies[1:]) if b[0] - a[0] <= MAX_HEAD_GAP for i in (a, b)}
        if not near:
            continue
        top = max(size for _, size, _ in copies)
        same = top - min(size for _, size, _ in copies) < SAME_SIZE
        heads |= {start for _, size, start in near if same or size < top}
    return heads


def _movable(block):
    # A picture, a footnote, a blank line or a page anchor can stand between the two parts of a cut paragraph.
    if block.startswith(('<h', '<div')):
        return False
    text = _text(block)
    if not text:
        # An empty paragraph is a blank line of calibre.
        return '<img' in block or block.startswith(('<span', '<p'))
    # A footnote starts with a capital letter after its mark, but an item of a numbered list often does not.
    mark = NOTE_RE.match(text)
    return block.startswith('<p') and '<img' not in block and bool(mark) and text[mark.end() - 1].isupper() and len(text) <= MAX_NOTE_CHARS


def move_blocks(text):
    # Moves the pictures and footnotes after the end of the paragraph that they cut, so that the paragraph repair joins its parts.
    blocks = list(BLOCK_RE.finditer(text))
    moved, out, pos, i = 0, [], 0, 0
    while i < len(blocks):
        a = blocks[i]
        j, note = i + 1, ''
        while j < len(blocks) and text[blocks[j - 1].end():blocks[j].start()].strip() == '':
            block = blocks[j].group(0)
            if _movable(block):
                note = _text(block) if _text(block) and '<img' not in block else ''
            elif note and block.startswith('<p') and open_end(note) and continues(note, _text(block)):
                # calibre can give each line of a long footnote as a paragraph.
                note = _text(block)
            else:
                break
            j += 1
        b = blocks[j] if j < len(blocks) else None
        if (j > i + 1 and b is not None and a.group(1) == 'p' and b.group(1) == 'p' and '<img' not in a.group(0)
                and text[blocks[j - 1].end():b.start()].strip() == '' and open_end(_text(a.group(0)))
                and continues(_text(a.group(0)), _text(b.group(0)))):
            # calibre can make each line of a page a paragraph, so the pictures and footnotes go after all lines that go on.
            k = j
            while (k + 1 < len(blocks) and blocks[k + 1].group(1) == 'p' and text[blocks[k].end():blocks[k + 1].start()].strip() == ''
                   and open_end(_text(blocks[k].group(0))) and continues(_text(blocks[k].group(0)), _text(blocks[k + 1].group(0)))):
                k += 1
            rest = text[b.start():blocks[k].end()]
            # The paragraph repair does not join a paragraph with an id, so the page anchors go after the paragraph.
            after = [f'<span {m}></span>' for m in re.findall(r'<p\b[^>]*?\s(id="page_\d+")', rest)]
            rest = re.sub(r'(<p\b[^>]*?)\sid="page_\d+"', r'\1', rest)
            out.append(text[pos:a.end()] + '\n' + rest + ''.join('\n' + m for m in after + [m.group(0) for m in blocks[i + 1:j]]))
            pos, i = blocks[k].end(), k + 1
            moved += 1
            continue
        i += 1
    out.append(text[pos:])
    return ''.join(out), moved


def _unmark(text):
    # The OCR route puts a mark between two pictures for calibre, and the mark must not stay in the book.
    def gone(m):
        page = re.search(r'\sid="page_\d+"', m.group(1))
        return f'<span{page.group(0)}></span>' if page else ''
    text = re.sub(r'<p\b([^>]*)>(?:\s|<(?!/?p\b)[^>]*>)*' + MARK + r'(?:\s|<(?!/?p\b)[^>]*>)*</p>', gone, text)
    return text.replace(MARK, '')


def repair_html(index, log, move=True):
    try:
        with open(index, encoding='utf-8') as f:
            text = f.read()
        unmarked = _unmark(text)
        changed, text = unmarked != text, unmarked
        found = _find(text)
        heads_at = _heads(found)
        heads = titles = 0
        out, pos = [], 0
        for m, title, size in found:
            out.append(text[pos:m.start()])
            pos = m.end()
            if m.start() in heads_at:
                # The id stays, because the table of contents and the links of calibre can point to the page.
                out.append(f'<span{m.group(2)}></span>')
                heads += 1
            elif not _continues(text[m.end():]) and (m.group(1) == 'p' or 'class=' not in m.group(2)):
                attrs = m.group(2) if 'class=' in m.group(2) else m.group(2) + ' class="chapter"'
                # calibre makes a page break and a table of contents entry for each heading of the class "chapter".
                out.append(f'<h2{attrs}>{m.group(4)}</h2>')
                titles += 1
            else:
                out.append(m.group(0))
        out.append(text[pos:])
        # Only a paragraph repair after this step joins the parts, so a route without it keeps the blocks in place.
        text, moved = move_blocks(''.join(out)) if move else (''.join(out), 0)
        if heads or titles or moved or changed:
            write(index, text)
        log.info(f'PDF OCR: {titles} chapter headings found, {heads} running heads removed, {moved} pictures or footnotes moved out of a paragraph')
        return titles, heads
    except Exception as e:
        # The headings only make the book easier to read, so an error keeps the HTML of calibre.
        log.warn(f'PDF OCR: chapter heading repair failed: {e}')
        return 0, 0
