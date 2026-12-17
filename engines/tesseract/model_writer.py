# The blocks of the book model as HTML: the paragraphs with their styles, the footnotes, the pictures and the page anchors.

import html
import re
from calibre_plugins.pdf_ocr.engines.tesseract import book_model
from calibre_plugins.pdf_ocr.engines.tesseract.model_geometry import NOTE_START, _letters, _median

# The height of a note mark and the place of its foot as parts of the height of the words of its line.
NOTE_SIZE = 0.8
NOTE_FOOT = 0.7
# A number after the end of a sentence and before a word can start the next note on the same line.
NOTE_END = re.compile(r'[.!?…)»“"]$')
# A short word with a full stop, such as the page or volume abbreviation, comes before a number that is not a note.
NOTE_ABBREV = re.compile(r'[^\W\d_]{1,3}\.')
NOTE_NEXT = re.compile(r'[^\W\d_]|[„"«(]')
# A line of the printed contents can end with a leader and the page number, which its heading does not have.
CONTENTS_END = re.compile(r'[\s.…·_-]*\d{1,4}\s*$')
# A note mark follows a word and its marks, such as "word1" or "„word“2" or a star after a full stop.
NOTE_MARK = re.compile(r'(.*(?:[^\W\d_]|[)\]])[.,;:!?…"\'`“”„‘’‚«»)\]]*?)(\d{1,3}|[*†‡§])([.,;:!?…"\'`“”„‘’‚«»)\]]*)', re.S)


# calibre gives one class to all paragraphs of one style, so verse and a chapter start need a style that prose does not have.
VERSE_STYLE = 'text-align:left'
CHAPTER_STYLE = 'page-break-before:always'

def _wrap(text, style):
    # Takes plain text and gives HTML; the marks around a styled run stay outside the tag, because a mark has no style.
    if not style:
        return html.escape(text)
    m = re.fullmatch(r'([„“"(\[«]*)(.*?)([.,;:!?…"“”)\]»]*)', text, re.S)
    if m and m.group(2):
        return html.escape(m.group(1)) + _wrap_tags(html.escape(m.group(2)), style) + html.escape(m.group(3))
    return _wrap_tags(html.escape(text), style)


def _wrap_tags(text, style):
    if 'b' in (style or ''):
        text = f'<b>{text}</b>'
    if 'i' in (style or ''):
        text = f'<i>{text}</i>'
    return text


def _styled(words, fallback, refs=None):
    # Words keep their bold and italic style; a run of words with one style gets one tag.
    if not words:
        return html.escape(fallback)
    out, run, style = [], [], None
    for w in words:
        s = w.style or ''
        ref = refs.get(id(w)) if refs else None
        if (s != style or ref) and run:
            out.append(_wrap(' '.join(run), style))
            run = []
        style = s
        if ref:
            before, mark, after, name = ref
            link = f'<a class="ocr-noteref" role="doc-noteref" href="#{name}" id="ref_{name}"><sup>{html.escape(mark)}</sup></a>'
            out.append(_wrap(before, s) + link + html.escape(after) if before else link + html.escape(after))
            continue
        run.append(w.text)
    if run:
        out.append(_wrap(' '.join(run), style))
    return ' '.join(out)


def _raised(word, words):
    # A note mark is small and its foot is high in the line, but a date number stands on the line.
    letters = [w.box for w in words if w is not word and w.box and re.search(r'[^\W\d_]{2,}', w.text)]
    if not word.box or not letters:
        return False
    top = _median([b[1] for b in letters], 0)
    height = _median([b[1] + b[3] for b in letters], 0) - top
    return height > 0 and word.box[3] <= NOTE_SIZE * height and word.box[1] + word.box[3] <= top + NOTE_FOOT * height


def _note_links(book, lines):
    # Gives {word id: (text before, mark, text after, name)} and {footnote id: [(mark, name or None)]} for the notes of each footnote block.
    refs, notes, used = {}, {}, set()
    text = {}
    for b in book.blocks:
        if b.kind in ('text', 'list_item', 'verse'):
            for number, i, _, _ in b.lines:
                text.setdefault(number, []).append(lines[number][i].words)
    for b in book.blocks:
        if b.kind != 'footnote' or not b.lines:
            continue
        number, i = b.lines[0][:2]
        m = NOTE_START.match(lines[number][i].text.strip())
        if not m:
            continue
        marks = [m.group(1)] + [mark for _, _, mark in _inner_cuts(b, lines, m.group(1))]
        notes[id(b)] = []
        for mark in marks:
            found = _note_ref(text.get(number, ()), mark, used)
            name = None
            if found:
                name = f'note_{number}_{len(refs) + 1}'
                used.add(id(found[0]))
                refs[id(found[0])] = found[1] + (name,)
            notes[id(b)].append((mark, name))
    return refs, notes


def _inner_cuts(block, lines, first):
    # Gives (line index in the block, word index, mark) where a note of a shared line starts; only the next numbers in turn count.
    if not first.isdigit():
        return []
    words = [(n, k, wd) for n, (number, i, *_) in enumerate(block.lines) for k, wd in enumerate(lines[number][i].words)]
    out, expected = [], int(first) + 1
    for j in range(1, len(words) - 1):
        before, wd, after = words[j - 1][2].text, words[j][2].text, words[j + 1][2].text
        if (wd == str(expected) and NOTE_END.search(before) and not NOTE_ABBREV.fullmatch(before) and NOTE_NEXT.match(after)):
            out.append((words[j][0], words[j][1], wd))
            expected += 1
    return out

def _note_ref(paragraphs, mark, used):
    for words in paragraphs:
        for k, w in enumerate(words):
            if id(w) in used:
                continue
            glued = NOTE_MARK.fullmatch(w.text)
            # A capital before a digit is a name such as "CO2" or "B12", but a lower-case letter or a mark is a note.
            if glued and glued.group(2) == mark and (not glued.group(1)[-1].isupper() or not mark.isdigit()):
                return w, (glued.group(1), mark, glued.group(3))
            if w.text == mark and k and re.search(r'[^\W\d_]', words[k - 1].text) and (not mark.isdigit() or _raised(w, words)):
                # A number apart from its word can be a date such as "rugsėjo 8", so it must stand above the line.
                return w, ('', mark, '')
    return None

def _join(a, b):
    # Two parts of one word in the same style get one tag, so that no reader puts a space between them.
    for tag in ('i', 'b', 'i'):
        if a.endswith(f'</{tag}>') and b.startswith(f'<{tag}>'):
            a, b = a[:-len(tag) - 3], b[len(tag) + 2:]
    return a + b


def _drop_hyphen(part):
    m = re.search(r'-((?:</[bi]>)*)$', part)
    return part[:m.start()] + m.group(1) if m else part


def _picture(p):
    if p.kind == 'table' and p.rows:
        from calibre_plugins.pdf_ocr.page import tables
        # A span carries the page anchor, because a table is not a paragraph.
        return '<span></span>' + tables.to_html(p.rows, p.ruled)
    alt = html.escape(p.caption, quote=True)
    out = f'<p><img src="{html.escape(p.name, quote=True)}" alt="{alt}"/></p>'
    if p.caption:
        # A caption stays text, so that the search and the read-aloud function find it.
        out += f'\n<div class="ocr-caption" style="text-align:center">{html.escape(p.caption)}</div>'
    return out


class _Builder:
    # Puts the lines into the blocks of the book model in reading order; it decides the structure but writes no HTML.
    def __init__(self, book):
        self.blocks = book.blocks
        self.index = {id(ln): [page.number, i] for page in book.pages for i, ln in enumerate(page.lines)}
        self.pictures = {id(p): [page.number, i] for page in book.pages for i, p in enumerate(page.pictures)}
        self.lines = {page.number: page.lines for page in book.pages}
        self.para = None
        self.waiting = []
        self.pending = None
        # The rules ask for the paragraph length at each line, so the builder keeps the parts and their visible length.
        self.parts, self.visible = [], 0
        self.scene_next = False

    def scene(self):
        self.scene_next = True

    def _take(self):
        number, self.pending = self.pending, None
        return number

    def page(self, number):
        if self.pending is not None:
            # A page without text keeps its anchor too, so that the page list can point to it.
            self.blocks.append(book_model.Block('page_anchor', self.pending))
        self.pending = number

    def text(self, line, kind='text', align='', join='space'):
        ref = self.index[id(line.line)]
        if self.para is None:
            self.para = book_model.Block(kind, self._take(), [ref + ['start', None]], align=align, scene=self.scene_next)
            self.scene_next = False
            self.parts, self.visible = [], 0
            join = 'start'
        else:
            self.para.lines.append(ref + [join, self._take()])
        number, i, join, anchor = self.para.lines[-1]
        n = len(self.parts)
        before = _visible(self.parts[-1]) if self.parts else 0
        _add_part(self.parts, _styled(line.line.words, line.text), join, anchor)
        self.visible += sum(_visible(p) for p in self.parts[max(0, n - 1):]) - before

    def length(self):
        return self.visible if self.para else 0

    def kind(self):
        return self.para.kind if self.para else None

    def close(self):
        if self.para is not None:
            self.blocks.append(self.para)
            self.para = None
        # Pictures and footnotes that a paragraph cut wait for its end, so that they stand between paragraphs.
        self.blocks.extend(self.waiting)
        self.waiting = []

    def heading(self, lines, level):
        self.close()
        block = book_model.Block('section_header', self._take(), [self.index[id(ln.line)] + ['space', None] for ln in lines], level=level)
        # The size is only for the choice of the levels, so it is not a field of the saved block.
        block.size = max(ln.size for ln in lines)
        self.blocks.append(block)

    def after_chapter(self, number):
        # True when the last block is a chapter title on this page, so that nothing stands between it and the next title.
        last = self.blocks[-1] if self.blocks and self.para is None and not self.waiting else None
        return last is not None and last.kind == 'section_header' and last.level == 1 and last.lines[0][0] == number

    def picture(self, p, wait):
        block = book_model.Block('table' if p.kind == 'table' and p.rows else 'picture', picture=self.pictures[id(p)])
        self._add(block, wait)

    def footnote(self, lines, joins, wait):
        self._add(book_model.Block('footnote', lines=[self.index[id(ln.line)] + [j, None] for ln, j in zip(lines, joins)]), wait)

    def _add(self, block, wait):
        if wait and self.para is not None:
            self.waiting.append(block)
        else:
            self.close()
            block.anchor = self._take()
            self.blocks.append(block)


def _anchor(number):
    return f'<span id="page_{number}"></span>' if number is not None else ''


def _paragraph(block, lines, refs=None):
    return re.sub(r'</([bi])> <\1>', ' ', ' '.join(_parts(block, lines, refs)))


def _visible(part):
    # The tags are not text, so only the visible characters count.
    return len(re.sub(r'<[^>]*>', '', part))


def _add_part(parts, part, join, anchor):
    # Adds one line to the parts of a paragraph; a page anchor goes after the word that the page break split.
    if join == 'start':
        parts[:] = [part]
        return
    if join == 'br':
        # A verse line keeps its own line in the stanza.
        parts.append('<br/>')
    if join in ('glue', 'hyphen'):
        # A space inside a tag, such as the attributes of a note link, does not end the first word.
        m = re.match(r'(?:<[^>]*>|[^ <])*', part)
        first, rest = m.group(0), part[m.end():].lstrip(' ')
        # A glue join drops the hyphen of a split word, and a compound such as "Aušvice-Birkenau" keeps it, both without a space.
        parts[-1] = _join(_drop_hyphen(parts[-1]) if join == 'glue' else parts[-1], first) + _anchor(anchor)
        if rest:
            parts.append(rest)
    else:
        parts.extend(p for p in (_anchor(anchor), part) if p)


def _parts(block, lines, refs=None):
    parts = []
    for number, i, join, anchor in block.lines:
        ln = lines[number][i]
        _add_part(parts, _styled(ln.words, ln.text.strip(), refs), join, anchor)
    return parts


def _footnote(block, lines, notes=None):
    first, *inner = notes or [(None, None)]
    cuts = {(n, k): note for (n, k, _), note in zip(_inner_cuts(block, lines, first[0]) if first[0] else [], inner)}
    notes_html, text = [], ''
    for n, (number, i, join, _) in enumerate(block.lines):
        ln = lines[number][i]
        # Each note of a shared line gets its own paragraph, so the words are cut before their styles become tags.
        starts = [k for k in range(len(ln.words)) if (n, k) in cuts]
        pieces = [(0, ln.words[:starts[0]] if starts else ln.words)] + [(k, ln.words[k:e]) for k, e in zip(starts, starts[1:] + [len(ln.words)])]
        for p, (k, words) in enumerate(pieces):
            part = _styled(words, ln.text.strip()) if words or not ln.words else ''
            if p:
                notes_html.append(text)
                text = _back_link(part, *cuts[(n, k)])
                continue
            if not part:
                continue
            if join == 'start':
                # The mark of the note links back to its place in the text, so that a reader can go back.
                text = _back_link(part, *first)
            elif join == 'glue':
                text = _join(_drop_hyphen(text), part)
            else:
                text += ('' if join == 'hyphen' or not text else ' ') + part
    return '</p>\n<p class="ocr-footnote" style="font-size:0.8em">'.join(notes_html + [text])


def _back_link(part, mark, name):
    if not name:
        return part
    part, n = re.subn('^((?:<[bi]>)*)' + re.escape(html.escape(mark)), lambda m: m.group(1) + f'<a href="#ref_{name}" id="{name}" role="doc-backlink">{html.escape(mark)}</a>', part, count=1)
    # A mark in a style tag cannot link back, but the link from the text still needs its target.
    return part if n else f'<a id="{name}"></a>' + part

def _contents_links(book, lines):
    # Gives {contents block id: heading id} and {heading block id: its id}, so that a reader can go from the printed contents to a chapter.
    heads = []
    for k, b in enumerate(book.blocks):
        if b.kind == 'section_header':
            texts = [lines[n][i].text for n, i, *_ in b.lines]
            name = f'page_{b.anchor}' if b.anchor is not None else f'heading_{k}'
            heads.append((k, b, name, {_letters(' '.join(texts))} | {_letters(t) for t in texts}))
    entries = []
    for k, b in enumerate(book.blocks):
        if b.kind != 'document_index' or not b.lines:
            continue
        key = _letters(CONTENTS_END.sub('', ' '.join(lines[n][i].text for n, i, *_ in b.lines)))
        if len(key) >= 3:
            entries.append((k, b.lines[0][0], key))
    # The entries of near pages are one contents, because a book can have a short contents and a full one.
    runs = []
    for entry in entries:
        if runs and entry[1] - runs[-1][-1][1] <= 1:
            runs[-1].append(entry)
        else:
            runs.append([entry])
    links, targets = {}, {}
    for run in runs:
        first = run[0][0]
        after = sum(any(pos > first and key in keys for pos, _, _, keys in heads) for _, _, key in run)
        before = sum(any(pos < first and key in keys for pos, _, _, keys in heads) for _, _, key in run)
        # Most entries show if the contents is before its chapters or after them, so one direction applies to the whole contents.
        pool = [h for h in heads if (h[0] > first if after >= before else h[0] < first)]
        start = 0
        for k, _, key in run:
            # The entries come in the order of the chapters, so the search starts after the heading of the entry before.
            for j in range(start, len(pool)):
                _, head, name, keys = pool[j]
                if key in keys:
                    links[id(book.blocks[k])], targets[id(head)], start = name, name, j + 1
                    break
    return links, targets


def write_html(book):
    # Writes the blocks of the book model as the body of the HTML book.
    lines = {page.number: page.lines for page in book.pages}
    pictures = {page.number: page.pictures for page in book.pages}
    out = []
    in_list = False
    refs, notes = _note_links(book, lines)
    links, targets = _contents_links(book, lines)
    for b in book.blocks:
        page_id = f' id="page_{b.anchor}"' if b.anchor is not None else f' id="{targets[id(b)]}"' if id(b) in targets else ''
        if in_list and b.kind != 'list_item':
            out.append('</ol>')
            in_list = False
        if b.kind == 'list_item':
            if not in_list:
                # The number stays in the text as the book prints it, so the list shows no number of its own.
                out.append('<ol class="ocr-list" style="list-style-type:none">')
                in_list = True
            out.append(f'<li{page_id}>{_paragraph(b, lines, refs)}</li>')
        elif b.kind == 'page_anchor':
            out.append(_anchor(b.anchor))
        elif b.kind == 'section_header':
            text = ' '.join(_styled(lines[n][i].words, lines[n][i].text.strip()) for n, i, _, _ in b.lines)
            # Only a chapter starts a new file and a contents entry, so a subtitle is an h3 without the chapter class.
            if b.level == 1 and b.page_break:
                out.append(f'<h2 class="chapter"{page_id}>{text}</h2>')
            else:
                # calibre breaks the page before each h2, so a chapter title without a break is an h3 that the contents put on the first level.
                title = ' class="ocr-title"' if b.level == 1 else ''
                out.append(f'<h3{title}{page_id}>{text}</h3>')
        elif b.kind in ('picture', 'table'):
            raw = _picture(pictures[b.picture[0]][b.picture[1]])
            out.append(re.sub(r'^<(p|span)', lambda m: '<' + m.group(1) + page_id, raw, count=1))
        elif b.kind == 'document_index' and id(b) in links:
            out.append(f'<p{page_id}><a href="#{links[id(b)]}">{_paragraph(b, lines, refs)}</a></p>')
        elif b.kind == 'footnote':
            out.append(f'<p{page_id} class="ocr-footnote" style="font-size:0.8em">{_footnote(b, lines, notes.get(id(b)))}</p>')
        else:
            # calibre breaks the page before each block of the class "chapter", and the contents give its first words.
            attrs = (f' class="verse" style="{VERSE_STYLE}"' if b.kind == 'verse' else f' class="chapter" style="{CHAPTER_STYLE}"' if b.chapter
                     else ' style="text-align:center"' if b.align == 'center' else '')
            if b.scene:
                out.append('<hr class="ocr-scene"/>')
            out.append(f'<p{page_id}{attrs}>{_paragraph(b, lines, refs)}</p>')
    if in_list:
        out.append('</ol>')
    return '\n'.join(out)


def plain(book, title):
    # One paragraph per text line, for a book whose own HTML failed, so that the OCR text stays in the book.
    body = []
    for page in book.pages:
        texts = [html.escape(ln.text) for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        body.append(f'<span id="page_{page.number}"></span>' + ''.join(f'\n<p>{t}</p>' for t in texts))
    return _document(title, '\n'.join(body))


def _document(title, body):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml">\n<head>\n'
            f'<title>{html.escape(title)}</title>\n<meta content="PDF OCR own HTML" name="generator"/>\n</head>\n<body>\n'
            f'{body}\n</body>\n</html>\n')
