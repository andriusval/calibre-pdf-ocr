# The blocks of the book model as HTML: the paragraphs with their styles, the footnotes, the pictures and the page anchors.

import html
import re
from calibre_plugins.pdf_ocr.engines.tesseract import book_model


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


def _styled(words, fallback):
    # Words keep their bold and italic style; a run of words with one style gets one tag.
    if not words:
        return html.escape(fallback)
    out, run, style = [], [], None
    for w in words:
        s = w.style or ''
        if s != style and run:
            out.append(_wrap(' '.join(run), style))
            run = []
        style = s
        run.append(w.text)
    if run:
        out.append(_wrap(' '.join(run), style))
    return ' '.join(out)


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
            self.para = book_model.Block(kind, self._take(), [ref + ['start', None]], align=align)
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


def _paragraph(block, lines):
    return re.sub(r'</([bi])> <\1>', ' ', ' '.join(_parts(block, lines)))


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
        first, _, rest = part.partition(' ')
        # A glue join drops the hyphen of a split word, and a compound such as "Aušvice-Birkenau" keeps it, both without a space.
        parts[-1] = _join(_drop_hyphen(parts[-1]) if join == 'glue' else parts[-1], first) + _anchor(anchor)
        if rest:
            parts.append(rest)
    else:
        parts.extend(p for p in (_anchor(anchor), part) if p)


def _parts(block, lines):
    parts = []
    for number, i, join, anchor in block.lines:
        ln = lines[number][i]
        _add_part(parts, _styled(ln.words, ln.text.strip()), join, anchor)
    return parts


def _footnote(block, lines):
    text = ''
    for number, i, join, _ in block.lines:
        ln = lines[number][i]
        part = _styled(ln.words, ln.text.strip())
        if join == 'start':
            text = part
        elif join == 'glue':
            text = _join(_drop_hyphen(text), part)
        else:
            text += ('' if join == 'hyphen' else ' ') + part
    return text


def write_html(book):
    # Writes the blocks of the book model as the body of the HTML book.
    lines = {page.number: page.lines for page in book.pages}
    pictures = {page.number: page.pictures for page in book.pages}
    out = []
    in_list = False
    for b in book.blocks:
        page_id = f' id="page_{b.anchor}"' if b.anchor is not None else ''
        if in_list and b.kind != 'list_item':
            out.append('</ol>')
            in_list = False
        if b.kind == 'list_item':
            if not in_list:
                # The number stays in the text as the book prints it, so the list shows no number of its own.
                out.append('<ol class="ocr-list" style="list-style-type:none">')
                in_list = True
            out.append(f'<li{page_id}>{_paragraph(b, lines)}</li>')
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
        elif b.kind == 'footnote':
            out.append(f'<p{page_id} class="ocr-footnote" style="font-size:0.8em">{_footnote(b, lines)}</p>')
        else:
            attrs = ' class="verse"' if b.kind == 'verse' else ' style="text-align:center"' if b.align == 'center' else ''
            out.append(f'<p{page_id}{attrs}>{_paragraph(b, lines)}</p>')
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
