# Chapter headings and running heads of an OCR book, which calibre's reflow finds only for English words.

import collections
import html
import re

from calibre_plugins.pdf_ocr.layerfix import write

# The first text of each page in calibre's HTML: its id names the page, and calibre centres a title or a running head.
FIRST_RE = re.compile(r'<(p|h[1-6])( id="page_(\d+)"[^>]*)>(.*?)</\1>', re.S)
# A title or a running head has only letters, spaces and hyphens, as calibre's own test for English words.
TITLE_RE = re.compile(r'^[^\W\d_]+(?:[ -][^\W\d_]+)*$')
SIZE_RE = re.compile(r'font-size:([\d.]+)em')
MAX_TITLE_WORDS = 8
MIN_TITLE_LETTERS = 3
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


def repair_html(index, log):
    try:
        with open(index, encoding='utf-8') as f:
            text = f.read()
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
        if heads or titles:
            write(index, ''.join(out))
        log.info(f'PDF OCR: {titles} chapter headings found, {heads} running heads removed')
        return titles, heads
    except Exception as e:
        # The headings only make the book easier to read, so an error keeps the HTML of calibre.
        log.warn(f'PDF OCR: chapter heading repair failed: {e}')
        return 0, 0
