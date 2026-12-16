# Chapter headings and running heads of an OCR book, which calibre's reflow finds only for English words.

import collections
import html
import os
import re

from calibre_plugins.pdf_ocr.repair.word_repair import continues, open_end, write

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
# A chapter has text after its title; a half title, a copyright page or a dedication has only a few words.
MIN_CHAPTER_WORDS = 12
# A chapter without a title gets this many of its first words in the contents, as an edited book of this kind does.
OPENING_WORDS = 6
# A contents page has many lines that end with a page number after a leader, or that give the titles of the chapters.
MIN_ENTRIES = 3
# OCR can read the digits 1 and 0 as I, l or O, but a page number keeps at least one digit.
ENTRY_RE = re.compile(r'(\.{3,}|…).*\s(?=[IlO]*\d)[\dIlO]{1,4}$')
PAGE_RE = re.compile(r'<[^>]*\sid="page_(\d+)"')
HEAD_RE = re.compile(r'<(h[1-6])\b([^>]*)>(.*?)</\1>', re.S)
BLANK = r'<p\b[^>]*>(?:\s|&#160;|&nbsp;|\xa0)*</p>\s*'
# In prose, the first paragraph of a chapter can follow its title without a blank line, and calibre indents it.
INDENT = r'<p\b[^>]*style="[^"]*text-indent:\s*(?:[1-9]|0?\.\d*[1-9])'
AFTER_BLANK_RE = re.compile(r'\s*' + BLANK)
PAGE_ID_RE = re.compile(r'id="page_\d+"')
# A bold title between two blank lines can end with a question or an exclamation mark.
ASKING_TITLE_RE = re.compile(r'^[^\W\d_]+(?:[ -][^\W\d_]+)*[?!]$')
# A chapter number is a numeral, or a numeral with one word, as "IV", "7" or "Part 2".
NUMBER_RE = re.compile(r'^(?:[^\W\d_]+ )?(?:\d{1,3}|[IVXLCDM]{1,7})\.?(?: [^\W\d_]+)?$')
# A title inside a page follows a blank line of calibre and is centred; a chapter number or a part title can stand above it.
MIDDLE_RE = re.compile(r'(?P<number><h[1-6]\b(?P<numattrs>[^>]*)>(?P<numinner>(?:(?!</h[1-6]>).){1,200}?)</h[1-6]>\s*)?'
                       r'(?P<blank>' + BLANK + r')<p(?P<attrs> style="text-align:(?:center|right)")>(?P<inner>.*?)</p>'
                       r'(?=\s*(?:' + BLANK + '|' + INDENT + '))', re.S)

PICTURE_RE = re.compile(r'src="(ocr-picture-\d+-\d+\.jpg)"')
IMG_TAG_RE = re.compile(r'(<img\b[^>]*?src="(ocr-picture-\d+-\d+\.jpg)"[^>]*>)')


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


def _pages(text):
    # Returns the start of each page in the HTML, from the page ids of calibre.
    return [(int(m.group(1)), m.start()) for m in PAGE_RE.finditer(text)]


def _page_end(pages, pos, size):
    return next((start for _, start in pages if start > pos), size)


def _blocks(part):
    return [t for t in (_text(m.group(0)) for m in BLOCK_RE.finditer(part)) if t]


def _contents(blocks, titles):
    # A printed table of contents is not a chapter, because the book gets its own table of contents from the headings.
    entries = [b for b in blocks if ENTRY_RE.search(b) or b.casefold() in titles]
    # A short line above an entry, such as the chapter number, is neither an entry nor text.
    text = [b for b in blocks if b not in entries and len(b.split()) > 3]
    return len(entries) >= MIN_ENTRIES and len(entries) >= len(text)


def _not_chapters(text, found):
    # Returns the pages that are a printed contents page, or a front page with too little text after the title for a chapter.
    pages, size = _pages(text), len(text)
    titles = {title.casefold() for _, title, _ in found}
    # The first block of a contents page is its title, as "Contents", which is not an entry.
    out = {number for number, start in pages if _contents(_blocks(text[start:_page_end(pages, start, size)])[1:], titles)}
    kinds = []
    for m, _, _ in found:
        part = text[m.end():_page_end(pages, m.start(), size)]
        chapter = sum(len(b.split()) for b in _blocks(part)) >= MIN_CHAPTER_WORDS or '<img' in part
        kinds.append((chapter and int(m.group(3)) not in out, _style(m.group(4))))
    first = next((i for i, (chapter, _) in enumerate(kinds) if chapter), len(kinds))
    # A part title or a short first poem has the look of later titles, but a half title or a copyright page does not.
    later = {look for _, look in kinds[first:]}
    for (m, _, _), (_, look) in zip(found[:first], kinds):
        # A plain look says nothing, because most text has it.
        if look not in later or not (look[0] or look[1] > 1):
            out.add(int(m.group(3)))
    return out


def _paragraph(m):
    # A heading with chapter text after it, as a chapter that starts below the end of the contents, stays a heading.
    after = _blocks(m.string[m.end():])
    if sum(len(b.split()) for b in after) >= MIN_CHAPTER_WORDS and not any(ENTRY_RE.search(b) for b in after):
        return m.group(0)
    attrs = re.sub(r'\s*class="chapter"', '', m.group(2))
    return f'<p{attrs}>{m.group(3)}</p>'


def _demote(text, numbers):
    # calibre makes a chapter of each heading, so the headings of a contents page become paragraphs.
    pages, out, pos = _pages(text), [], 0
    for number, start in pages:
        if number not in numbers:
            continue
        end = _page_end(pages, start, len(text))
        part = HEAD_RE.sub(_paragraph, text[start:end])
        out.append(text[pos:start] + part)
        pos = end
    out.append(text[pos:])
    return ''.join(out)


def _style(inner):
    # The look of a title: whether all of it is bold, and its font size.
    bold = '<b>' in inner and not _text(re.sub(r'<b>.*?</b>', '', inner, flags=re.S))
    return bold, round(_size(inner), 2)


def _middle_titles(text, looks, skip):
    # A title inside a page, as the next poem title, is a chapter only if it looks like the titles at the page tops.
    count, pages = 0, _pages(text)

    def title(m):
        nonlocal count
        number, blank, attrs, inner = m.group('number') or '', m.group('blank'), m.group('attrs'), m.group('inner')
        name, start = _text(inner), m.start('blank')
        page = next((n for n, s in reversed(pages) if s < start), None)
        look = _style(inner)
        # In prose, an indented paragraph follows the title, so any look of the page top titles of this book is enough.
        prose = not AFTER_BLANK_RE.match(text, m.end())
        plain = not (look[0] or look[1] > 1)
        known = look in looks and (prose or not plain)
        # A plain line of one word, as a place name or a signature, is a title only in capitals.
        if plain and len(name.split()) < 2 and not name.isupper():
            known = False
        titled = TITLE_RE.match(name) or (look[0] and not prose and ASKING_TITLE_RE.match(name))
        if not (page not in skip and known and titled and len(name.split()) <= MAX_TITLE_WORDS
                and name[0].isupper() and not _continues(text[m.end():m.end() + 400])):
            return m.group(0)
        # The page anchors of the removed blocks stay, because the page list and the links point to them.
        kept = ''.join(f'<span {a}></span>' for a in PAGE_ID_RE.findall(blank))
        numattrs = m.group('numattrs') or ''
        if number and 'class="chapter"' in numattrs and (prose or look != _style(m.group('numinner'))):
            # A subtitle below a part title joins it, because the part title alone would make a file without text.
            return f'<h2{numattrs}>{m.group("numinner")}<br/> {inner}</h2>{kept}'
        if number and 'class="chapter"' not in numattrs and NUMBER_RE.match(_text(m.group('numinner'))):
            # The page break comes before the chapter number, so the number and the title stay together.
            count += 1
            moved = ''.join(f'<span {a}></span>' for a in PAGE_ID_RE.findall(numattrs))
            return f'{moved}{kept}<h2{attrs} class="chapter">{m.group("numinner")}<br/> {inner}</h2>'
        if prose and number:
            return m.group(0)
        count += 1
        return f'{number}{blank}<h2{attrs} class="chapter">{inner}</h2>'
    return MIDDLE_RE.sub(title, text), count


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


def repair_html(index, log, move=True, heads=True):
    try:
        with open(index, encoding='utf-8') as f:
            text = f.read()
        changed = False
        found = _find(text)
        # The book model removed its running heads already, so a repeated title on its route stays text.
        heads_at = _heads(found) if heads else set()
        skip = _not_chapters(text, [f for f in found if f[0].start() not in heads_at])
        heads = titles = 0
        out, pos, looks = [], 0, set()
        for m, title, size in found:
            out.append(text[pos:m.start()])
            pos = m.end()
            if m.start() in heads_at:
                # The id stays, because the table of contents and the links of calibre can point to the page.
                out.append(f'<span{m.group(2)}></span>')
                heads += 1
            elif int(m.group(3)) in skip:
                out.append(m.group(0))
            elif not _continues(text[m.end():]) and (m.group(1) == 'p' or 'class=' not in m.group(2)):
                looks.add(_style(m.group(4)))
                attrs = m.group(2) if 'class=' in m.group(2) else m.group(2) + ' class="chapter"'
                # calibre makes a page break and a table of contents entry for each heading of the class "chapter".
                out.append(f'<h2{attrs}>{m.group(4)}</h2>')
                titles += 1
            else:
                out.append(m.group(0))
        out.append(text[pos:])
        text, middle = _middle_titles(_demote(''.join(out), skip), looks, skip)
        titles += middle
        # Only a paragraph repair after this step joins the parts, so a route without it keeps the blocks in place.
        text, moved = move_blocks(text) if move else (text, 0)
        if heads or titles or moved or changed or skip:
            write(index, text)
        log.info(f'PDF OCR: {titles} chapter headings found, {heads} running heads removed, {moved} pictures or footnotes moved out of a paragraph')
        return titles, heads
    except Exception as e:
        # The headings only make the book easier to read, so an error keeps the HTML of calibre.
        log.warn(f'PDF OCR: chapter heading repair failed: {e}')
        return 0, 0


def add_captions(index, captions, log):
    # A caption stays text, so that the search and the read-aloud function find it; it goes after its picture and into its alt text.
    if not captions:
        return 0
    try:
        with open(index, encoding='utf-8') as f:
            text = f.read()
        done = set()

        def alt(m):
            if m.group(2) not in captions:
                return m.group(0)
            return re.sub(r'\salt="[^"]*"', '', m.group(1)).replace('<img', f'<img alt="{html.escape(captions[m.group(2)], quote=True)}"', 1)

        def para(m):
            names = [n for n in PICTURE_RE.findall(m.group(0)) if n in captions]
            if not names:
                return m.group(0)
            done.update(names)
            # A div is not a paragraph, so the paragraph repair does not join the caption to the text after it.
            return IMG_TAG_RE.sub(alt, m.group(0)) + ''.join(f'\n<div class="ocr-caption" style="text-align:center">{html.escape(captions[n])}</div>' for n in names)
        text = re.sub(r'<p\b[^>]*>.*?</p>', para, text, flags=re.S)

        def alone(m):
            if m.group(2) not in captions or m.group(2) in done:
                return m.group(0)
            done.add(m.group(2))
            return alt(m) + f'\n<div class="ocr-caption" style="text-align:center">{html.escape(captions[m.group(2)])}</div>'
        # calibre can also give a picture outside a paragraph, and its caption goes after it there.
        text = IMG_TAG_RE.sub(alone, text)
        write(index, text)
        log.info(f'PDF OCR: {len(done)} picture captions kept as text')
        return len(done)
    except Exception as e:
        # The captions only move text to a better place, so an error keeps the HTML as it is.
        log.warn(f'PDF OCR: caption repair failed: {e}')
        return 0


def book_title(options, opf, source):
    # The order is the user title, the calibre library title, the PDF title, and last the file name.
    title = (getattr(options, 'title', None) or '').strip()
    for path in (getattr(options, 'read_metadata_from_opf', None), opf):
        if title:
            break
        try:
            with open(path, encoding='utf-8') as f:
                m = re.search(r'<dc:title[^>]*>([^<]*)</dc:title>', f.read())
        except Exception:
            continue
        found = html.unescape(m.group(1)).strip() if m else ''
        # calibre writes "Unknown" for a PDF without a title, which is not better than the file name.
        if found and found not in ('Unknown', _unknown()):
            title = found
    return title or os.path.splitext(os.path.basename(source))[0]


def _unknown():
    # calibre puts its translation function into builtins, and a test without calibre has none.
    import builtins
    translate = getattr(builtins, '_', None)
    return translate('Unknown') if translate else 'Unknown'


def clean_titles(folder, title, log):
    # Each HTML file gets the title of the book, because pdftohtml writes the PDF path and the spell check reads the title.
    name = html.escape(title, quote=False)
    changed = 0
    for root, _, files in os.walk(folder):
        for f in files:
            if not f.lower().endswith(('.html', '.xhtml', '.htm')):
                continue
            path = os.path.join(root, f)
            try:
                with open(path, encoding='utf-8') as fh:
                    text = fh.read()
                new, n = re.subn(r'<title>[^<]*</title>', lambda m: f'<title>{name}</title>', text, count=1)
                if n and new != text:
                    write(path, new)
                    changed += 1
            except Exception as e:
                # A title only names the file for a reader, so an error keeps the file as calibre made it.
                log.warn(f'PDF OCR: cannot set the book title in {f}: {e}')
    if changed:
        log.info(f'PDF OCR: the book title is now the title of {changed} HTML files')


def set_language(opf, lang, log):
    # The plugin writes a language only for a book without one, so the language in the OPF is the default of calibre.
    try:
        with open(opf, encoding='utf-8') as f:
            text = f.read()
        text = re.sub(r'\s*<dc:language>[^<]*</dc:language>', '', text)
        # calibre would still treat the language as a guess while this mark stays.
        text = re.sub(r'\s*<meta\b[^>]*name="calibre:fallback_language"[^>]*/>', '', text)
        text, found = re.subn(r'(</(?:opf:)?metadata>)', lambda m: f'<dc:language>{lang}</dc:language>' + m.group(1), text, count=1)
        if not found:
            return False
        write(opf, text)
        log.info(f'PDF OCR: book language {lang} in the metadata')
        return True
    except Exception as e:
        # The language only helps a reader, so an error keeps the book without it.
        log.warn(f'PDF OCR: the book language was not written: {e}')
        return False


def _opening(inner):
    words = html.unescape(re.sub(r'<[^>]*>', '', inner)).split()
    return ' '.join(words[:OPENING_WORDS]).rstrip(',;:–—-') + ('…' if len(words) > OPENING_WORDS else '')


def add_toc(opf, index, log, extra=()):
    # A table of contents of two levels: chapters (h2) start a file, and subheadings (h3) go below their chapter without a break.
    try:
        from calibre.ebooks.metadata.toc import TOC
        with open(index, encoding='utf-8') as f:
            text = f.read()
        heads = [(m.start(), 0, m) for m in re.finditer(r'<(h[23])\b([^>]*)>(.*?)</\1>', text, re.S)]
        heads += [(m.start(), 0, m) for m in re.finditer(r'<(p)\b([^>]*\sclass="chapter"[^>]*)>(.*?)</p>', text, re.S)]
        anchors = [(int(m.group(1)), m.start()) for m in re.finditer(r'\sid="page_(\d+)"', text)]
        for page, title, top in extra:
            # A PDF bookmark without a heading points to the start of its page, or of the next page with an anchor.
            at = next(((n, start) for n, start in anchors if n >= page), None)
            if at is not None:
                heads.append((at[1], 1, (f'page_{at[0]}', title, top)))
        heads.sort(key=lambda h: h[:2])
        marked = {m[0] for _, bookmark, m in heads if bookmark}
        if not heads:
            return 0
        name = os.path.basename(index)
        toc, chapter, out, pos, count = TOC(base_path=os.path.dirname(opf)), None, [], 0, 0
        for _, bookmark, m in heads:
            if bookmark:
                anchor, title, top = m
                # A bookmark without a heading stays out of the chapter order, so the subheadings after it stay below their chapter.
                (chapter if not top and chapter is not None else toc).add_item(name, anchor, title)
                count += 1
                continue
            title = _opening(m.group(3)) if m.group(1) == 'p' else html.unescape(re.sub(r'<[^>]*>', '', m.group(3))).strip()
            if not title:
                continue
            found = re.search(r'\sid="([^"]+)"', m.group(2))
            if m.group(1) == 'p' and found and found.group(1) in marked:
                # A bookmark of the PDF names this chapter already, so its first words would be a second entry for one place.
                continue
            anchor = found.group(1) if found else f'pdf_ocr_toc_{count}'
            if not found:
                # A heading without an id gets one, so that the contents can point to it.
                out.append(text[pos:m.start()] + f'<{m.group(1)} id="{anchor}"{m.group(2)}>{m.group(3)}</{m.group(1)}>')
                pos = m.end()
            # A book without chapters has its subheadings on the first level of the contents.
            top = m.group(1) in ('h2', 'p') or 'ocr-title' in m.group(2)
            parent = chapter if not top and chapter is not None else toc
            entry = parent.add_item(name, anchor, title)
            chapter = entry if top else chapter
            count += 1
        if not count:
            return 0
        write(index, ''.join(out) + text[pos:])
        folder = os.path.dirname(opf)
        with open(os.path.join(folder, 'toc.ncx'), 'wb') as f:
            toc.render(f, 'pdf-ocr')
        with open(opf, encoding='utf-8') as f:
            opf_text = f.read()
        item = '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        opf_text, found = re.subn(r'(</(?:opf:)?manifest>)', lambda m: item + m.group(1), opf_text, count=1)
        # The spine attribute names the contents, as calibre's own OPF writer does, so calibre does not make its own.
        opf_text, spine = re.subn(r'<((?:opf:)?spine)\b(?![^>]*\stoc=)', r'<\1 toc="ncx"', opf_text, count=1)
        if not found or not spine:
            os.remove(os.path.join(folder, 'toc.ncx'))
            return 0
        write(opf, opf_text)
        log.info(f'PDF OCR: contents with {count} entries in two levels')
        return count
    except Exception as e:
        # Without the file, calibre makes the contents from the chapters, so an error keeps the book.
        log.warn(f'PDF OCR: the contents of two levels failed: {e}')
        return 0


def _page_names():
    # calibre 9.20 labels the EPUB 3 page list with the place of each entry, and 9.21 takes the page names.
    from calibre.constants import numeric_version
    return numeric_version >= (9, 21, 0)


def add_page_map(opf, index, offset, last, log, roman=None):
    # A page list lets a reader go to a printed page, so that a citation of page 214 still works after the reflow.
    if offset is None or last is None:
        return 0
    try:
        with open(index, encoding='utf-8') as f:
            anchors = sorted({int(n) for n in re.findall(r'\sid="page_(\d+)"', f.read())})
        if not anchors:
            return 0
        name = os.path.basename(index)
        # A page without an anchor continues the paragraph of an earlier page, or has no text; a page before the PDF goes to its start.
        pages = [(str(printed), printed + offset) for printed in range(1, last - offset + 1)]
        note = ''
        if roman is not None and _page_names():
            from calibre_plugins.pdf_ocr.engines.tesseract.model_furniture import roman_text
            front, lower = roman
            # The roman pages of the front matter come before page 1, from the first PDF page that has a roman number by the offset.
            names = [(roman_text(k), k + front) for k in range(max(1, 1 - front), offset + 1 - front)]
            pages = [(text.lower() if lower else text, page) for text, page in names] + pages
            note = f', {len(names)} roman pages with offset {front}'
        out = []
        for printed, page in pages:
            target = next((n for n in reversed(anchors) if n <= page), anchors[0])
            out.append(f'<page name="{printed}" href="{name}#page_{target}"/>')
        if not out:
            return 0
        folder = os.path.dirname(opf)
        with open(os.path.join(folder, 'page-map.xml'), 'w', encoding='utf-8') as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<page-map xmlns="http://www.idpf.org/2007/opf">\n' + '\n'.join(out) + '\n</page-map>\n')
        with open(opf, encoding='utf-8') as f:
            text = f.read()
        item = '<item id="pdf-ocr-page-map" href="page-map.xml" media-type="application/oebps-page-map+xml"/>'
        text, found = re.subn(r'(</(?:opf:)?manifest>)', lambda m: item + m.group(1), text, count=1)
        # The spine attribute names the page map, as calibre's own OPF writer does.
        text, spine = re.subn(r'<((?:opf:)?spine)\b(?![^>]*page-map=)', r'<\1 page-map="pdf-ocr-page-map"', text, count=1)
        if not found or not spine:
            os.remove(os.path.join(folder, 'page-map.xml'))
            return 0
        write(opf, text)
        log.info(f'PDF OCR: page list of {len(out)} printed pages, offset {offset}{note}')
        return len(out)
    except Exception as e:
        # The page list only helps the navigation, so an error keeps the book without it.
        log.warn(f'PDF OCR: page list failed: {e}')
        return 0
