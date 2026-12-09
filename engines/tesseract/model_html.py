# The HTML book from the book model; its limits are multiples of the body text size of the book, so they fit any type size.

import html
import re

from calibre_plugins.pdf_ocr.engines.tesseract import book_model

# A line whose words are this many times as high as the words of the body text, with few words, is a heading.
HEAD_SIZE = 1.25
HEAD_MAX_WORDS = 15
# A heading has a gap of this many line pitches above and below it, unlike the short last line of a paragraph.
HEAD_GAP = 1.3
# A line this much below the body height at the foot of a page, after a gap, is a footnote.
NOTE_SIZE = 0.82
# A start this far right of the margin is an indent; much farther is text in the middle of the line.
INDENT_MIN = 0.8
INDENT_MAX = 6
# A line that ends this far left of the right margin ends its paragraph.
SHORT_END = 2.0
# A gap of this many line pitches between two lines is a break between paragraphs.
GAP_BREAK = 1.6
# Lines with this many words or more give the statistics of the body text.
BODY_WORDS = 4
# A first or last line whose letters repeat at the same edge of this many pages, inside the span, is a running head.
REPEAT_PAGES = 2
REPEAT_SPAN = 8
FURNITURE_MAX_WORDS = 10
FURNITURE_GAP = 1.4
EDGE_LINES = 2
EDGE_ROWS = 3
# A chapter label is a roman number alone, or a number with the word for a chapter, but not a page number.
CHAPTER_LABEL = re.compile(r'\W*(?:[IVX]{1,6}|(?:\d{1,3}|[IVX]{1,6})\.?\s+(?:skyrius|dalis|knyga|chapter|part|book|kapitel|teil|chapitre|partie))\W*', re.I)
# A running head stands within this many line steps of its usual place, so a chapter title lower on its first page stays text.
HEAD_PLACE = 3
# A printer's mark below a page number is short, such as a sheet number and the name of the author.
MARK_WORDS = 4
# A sentence ends with one of these marks, perhaps with a quote or a bracket after it.
SENTENCE_END = re.compile(r'[.!?…:]["»”’)\]]*$')
SPLIT_END = re.compile(r'([^\W\d_]+)-$')
WORD = re.compile(r'[^\W\d_]+(?:-[^\W\d_]+)*')
PAGE_NUMBER = re.compile(r'\W*\d{1,4}\W*')
NOTE_START = re.compile(r'^(\d{1,3}|[*†‡§])[ .)]*[^\W\d_]')
VERSE_MIN_LINES = 4
# Verse has no indents, so a smaller gap than in prose starts a new stanza.
STANZA_GAP = 1.3
# A page where this many lines name headings of later pages is a printed table of contents.
CONTENTS_LINES = 2
# Real text lines have a median word confidence above 70, but a frame or a pattern read as text is below 40.
NOISE_CONF = 40
# A text line of 15 letters has more than 8 different letters, but a pattern repeats a few.
NOISE_LETTERS = 15
NOISE_KINDS = 8
# An ornament between two scenes is much smaller than the text, and OCR can read it as a number such as "1134".
ORNAMENT_SIZE = 0.5
# A page with this many body lines has enough text to show its own type size.
PAGE_BODY_LINES = 5
# Body type of one book changes less than this factor from page to page, so a larger type is a page of other type.
TYPE_CHANGE = 1.25
# A running head is rarely larger than the body type, so a repeated chapter title in larger type stays.
HEAD_MAX_SIZE = 1.1
# A running head in smaller type than the body can stand close to the body.
HEAD_SMALL = 0.8
# A book has fewer chapters than half its pages; more headings than that are subheadings, unless they are this much larger than most.
HEAD_RATE = 0.5
SUBHEAD_STEP = 1.25
# A list item starts with its number, and the next item comes within this many lines.
LIST_START = re.compile(r'^\(?(\d{1,2})[.)]\s+\S')
LIST_GAP = 12
# A paragraph of this many characters is prose, not a list or verse, so a lower-case line after it goes on with it.
LONG_PARAGRAPH = 120


def _median(values, default=0.0):
    values = sorted(values)
    return values[len(values) // 2] if values else default


def _quantile(values, q, default=0.0):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))] if values else default


def _letters(text):
    return ''.join(c.lower() for c in text if c.isalpha())


class _Line:
    # A text line of the model in points, with the facts that the paragraph rules use.
    def __init__(self, page, line, scale):
        x, y, w, h = line.box
        self.page, self.line = page, line
        self.left, self.top, self.width, self.height = x * scale, y * scale, w * scale, h * scale
        self.right, self.bottom = self.left + self.width, self.top + self.height
        self.text = line.text.strip()
        self.words = len(self.text.split())
        # The median word height ignores a single tall letter, such as Į, that makes the box of a body line taller.
        heights = [wd.box[3] * scale for wd in line.words if wd.box and re.search(r'[^\W\d_]{2,}', wd.text)]
        self.size = _median(heights, self.height)
        self.edges = (None, None)
        # The part of the page, a column or a band of full lines, that the line is in.
        self.part = page
        self.above = self.below = None
        self.next = None


def _edge_row(order, step, scale):
    # OCR can give a running head and its page number as two lines of one row, so the row is the edge of the page.
    top = order[0].box[1] * scale
    row = [ln for ln in order if abs(ln.box[1] * scale - top) < 0.5 * step][:EDGE_LINES]
    rest = [ln for ln in order if abs(ln.box[1] * scale - top) >= 0.5 * step]
    return row, abs(rest[0].box[1] * scale - top) if rest else float('inf')


def mark_furniture(book):
    # Running heads repeat at the top or the foot of near pages, and a page number stands alone there.
    edges, seen, places, steps, heights, firsts, own = [], {}, {}, [], [], {}, {}
    # The measures are in points, because a large page renders at a lower DPI than the others.
    scales = {page.number: 72 / (page.dpi or 300) for page in book.pages}
    for page in book.pages:
        text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        tops = sorted(ln.box[1] * scales[page.number] for ln in text)
        # Only body lines give the step of the page, so a contents line beside its page number does not make it small.
        body = sorted(ln.box[1] * scales[page.number] for ln in text if len(ln.text.split()) >= BODY_WORDS)
        page_steps = [b - a for a, b in zip(body, body[1:])]
        page_heights = [ln.box[3] * scales[page.number] for ln in text]
        steps += [b - a for a, b in zip(tops, tops[1:])]
        heights += page_heights
        if len(page_steps) >= PAGE_BODY_LINES:
            own[page.number] = (_median(page_steps, 1), _median(page_heights, 1))
    # The line step of the whole book, because a page with a table or a picture has few lines.
    step, height = _median(steps, 1), _median(heights, 1)

    def small(ln, scale, page):
        # A chapter title has larger type than a running head, but a page of another book can have larger type with its page number.
        return ln.box[3] * scale < HEAD_MAX_SIZE * max(height, own.get(page.number, (0, 0))[1])

    def small_type(ln, scale):
        return ln.box[3] * scale < HEAD_SMALL * height

    def place_of(ln, place, page):
        # A foot head is measured from the page bottom, because pages can have different heights.
        return (ln.box[1] if place == 'top' else page.height - ln.box[1] - ln.box[3]) * scales[page.number]

    def candidate(ln, scale, page):
        return _letters(ln.text) and len(ln.text.split()) <= FURNITURE_MAX_WORDS and small(ln, scale, page)

    for page in book.pages:
        scale = scales[page.number]
        shown = sorted((ln for ln in page.lines if ln.role != 'marks' and ln.text.strip()), key=lambda ln: ln.box[1])
        for place, ln in (('top', shown[:1]), ('foot', shown[-1:])):
            # Left and right pages can have other margins, so each side of the book has its own edge.
            firsts.setdefault((place, page.number % 2), []).extend(place_of(head, place, page) for head in ln)
            # A head that the page head search already removed counts too, so a head on few pages is found.
            for head in ln:
                if head.role == 'running_head' and _letters(head.text):
                    seen.setdefault((_letters(head.text), place), []).append(page.number)
                    places.setdefault((_letters(head.text), place), []).append(place_of(head, place, page))
        lines = sorted((ln for ln in shown if ln.role == 'text'), key=lambda ln: ln.box[1])
        if len(lines) < 2:
            continue
        for place, order in (('top', lines), ('foot', lines[::-1])):
            rows, before, numbers_only = [], None, False
            # A head can stand in a few rows, such as a name in three lines or a page number above a printer's mark.
            while order and len(rows) < EDGE_ROWS:
                row, gap = _edge_row(order, step, scale)
                # A next row is a part of the head only in small type and near the row before, so a title stays text.
                if before is not None and not all((small(ln, scale, page) if PAGE_NUMBER.fullmatch(ln.text.strip()) else small_type(ln, scale))
                                                  and abs(ln.box[1] - before.box[1]) * scale < 1.5 * step
                                                  and not NOTE_START.match(ln.text) for ln in row):
                    break
                if numbers_only and not all(PAGE_NUMBER.fullmatch(ln.text.strip()) for ln in row):
                    break
                # The whole band of the row goes, so a third line beside a head is not read as the next row.
                band = order[0].box[1] * scale
                order = [ln for ln in order if abs(ln.box[1] * scale - band) >= 0.5 * step]
                # A page of smaller type than the book has smaller gaps, so its own line step counts for a line alone in its row.
                apart = gap > FURNITURE_GAP * (min(step, own.get(page.number, (step, 0))[0]) if len(row) == 1 else step)
                rows.append((row, apart))
                # A head has a large gap or smaller type, and a next row needs a longer word, so dialogue and footnotes stay text.
                heads_here = [ln for ln in row if (apart or small_type(ln, scale)) and candidate(ln, scale, page)
                              and (before is None or len(_letters(ln.text)) >= 3)]
                for ln in heads_here:
                    seen.setdefault((_letters(ln.text), place), []).append(page.number)
                    places.setdefault((_letters(ln.text), place), []).append(place_of(ln, place, page))
                # The next row is a part of the head only after a row of small head lines with letters, so the body text stays out.
                if not row or not heads_here or len(heads_here) < len(row):
                    break
                # After a line with a number at its start, such as a footnote or a printer's mark, only a page number can follow.
                numbers_only = any(NOTE_START.match(ln.text) for ln in row)
                before = row[0]
            edges.append((place, rows, page))
    # A head stands at the edge where the pages usually start or end, so a chapter label lower on its first page stays text.
    edge = {key: _median(values, 0) for key, values in firsts.items()}
    heads = set()
    for key, numbers in seen.items():
        numbers = sorted(set(numbers))
        # A section title or a line of dialogue on pages far apart in the book stays text.
        if any(numbers[i + REPEAT_PAGES - 1] - numbers[i] <= REPEAT_SPAN for i in range(len(numbers) - REPEAT_PAGES + 1)):
            heads.add(key)
    marked = 0
    for place, rows, page in edges:
        scale = scales[page.number]
        pending = []
        for row, apart in rows:
            # OCR gives one head different heights on different pages, so a known head can be taller, but not as tall as a heading.
            known = [ln for ln in row if (_letters(ln.text), place) in heads and ln.box[3] * scale < HEAD_SIZE * height
                     and abs(place_of(ln, place, page) - _median(places[(_letters(ln.text), place)], 0)) <= HEAD_PLACE * step
                     and place_of(ln, place, page) <= edge.get((place, page.number % 2), 0) + HEAD_PLACE * step]
            found = []
            for ln in row:
                if ln in known:
                    ln.role = 'running_head'
                # A number alone is a page number only away from the body text or beside a running head, so a year of the text stays.
                elif PAGE_NUMBER.fullmatch(ln.text.strip()) and (apart or known) and small(ln, scale, page):
                    ln.role = 'page_number'
                else:
                    continue
                found.append(ln)
            if found:
                # A small line outside a head or a page number, such as a printer's mark, is not text either.
                for ln in pending:
                    ln.role = 'running_head'
                marked += len(found) + len(pending)
                pending = []
            # A printer's mark repeats in the book, so a small line of text below a page number stays.
            elif not pending and row is rows[0][0] and all(small_type(ln, scale) and len(ln.text.split()) <= MARK_WORDS
                                                                  and len(set(seen.get((_letters(ln.text), place), ()))) >= 2 for ln in row):
                pending += row
            else:
                break
    return marked


def _confidence(line):
    return _median([w.conf for w in line.words if w.conf >= 0], None)


def mark_noise(book):
    # A pattern or a frame that Tesseract read as text has a low confidence and repeats very few letters.
    marked = 0
    height = _median([ln.box[3] for page in book.pages for ln in page.lines if ln.role == 'text' and ln.text.strip()])
    for page in book.pages:
        texts = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        middle = _median([ln.box[0] + ln.box[2] / 2 for ln in texts], page.width / 2)
        for ln in texts:
            # A small line without letters in the middle of the text column is an ornament, not a word of the book.
            alone = not any(o is not ln and o.box[1] < ln.box[1] + ln.box[3] and ln.box[1] < o.box[1] + o.box[3] for o in texts)
            if (alone and not any(c.isalpha() or c.isspace() for c in ln.text.strip()) and ln.box[3] < ORNAMENT_SIZE * height
                    and abs(ln.box[0] + ln.box[2] / 2 - middle) < ln.box[3]):
                ln.role = 'marks'
                marked += 1
        for ln in page.lines:
            conf = _confidence(ln)
            letters = [c.lower() for c in ln.text if c.isalpha()]
            if ln.role == 'text' and conf is not None and conf < NOISE_CONF and len(letters) >= NOISE_LETTERS and len(set(letters)) <= NOISE_KINDS:
                ln.role = 'marks'
                marked += 1
    return marked


def _vocabulary(lines):
    words = {}
    for ln in lines:
        for w in WORD.findall(ln.text):
            words[w.lower()] = words.get(w.lower(), 0) + 1
    return words


def _stats(lines):
    body = [ln for ln in lines if ln.words >= BODY_WORDS]
    height = _median([ln.height for ln in body], 10.0)
    size = _median([ln.size for ln in body], height)
    pitches = []
    for a, b in zip(body, body[1:]):
        step = b.top - a.top
        if a.page is b.page and 0 < step < 3 * height:
            pitches.append(step)
    return height, size, _median(pitches, 1.4 * height)


def _gutters(lines, height):
    # A gutter is a gap between columns that no body line crosses, and each column beside it has body lines of its own.
    body = [ln for ln in lines if ln.words >= BODY_WORDS]
    if len(body) < 2 * PAGE_BODY_LINES:
        return []
    start, end = min(ln.left for ln in body), max(ln.right for ln in body)
    steps = int(end - start) + 1
    cover = [0] * steps
    for ln in body:
        for x in range(int(ln.left - start), int(ln.right - start)):
            cover[x] += 1
    # A title or a long line over two columns crosses the gutter, so a few lines may cross it.
    limit = max(1, len(body) // 20)
    gaps, x = [], 0
    while x < steps:
        if cover[x] <= limit:
            y = x
            while y < steps and cover[y] <= limit:
                y += 1
            if x > 0 and y < steps and y - x >= 0.5 * height:
                gaps.append(start + (x + y) / 2)
            x = y
        x += 1
    edges = [start - 1] + gaps + [end + 1]
    # A column of page numbers or of short words, as in a table of contents, is not a column of text.
    while len(edges) > 2:
        counts = [sum(1 for ln in body if a <= ln.left and ln.right <= b) for a, b in zip(edges, edges[1:])]
        if min(counts) >= PAGE_BODY_LINES:
            break
        k = counts.index(min(counts))
        del edges[k if k == len(counts) - 1 else k + 1]
    return edges[1:-1]


def _page_parts(page, lines, pictures, height):
    # Gives the parts of a page in reading order: a band of lines over all columns, then each column below it.
    gutters = _gutters(lines, height)
    if not gutters:
        return [(page, lines, pictures)]
    parts, run = [], []

    def column(ln):
        return sum(1 for g in gutters if ln.left + ln.width / 2 > g)

    def close_run():
        for k in range(len(gutters) + 1):
            part = [ln for ln in run if column(ln) == k]
            if part:
                parts.append(part)
        run.clear()
    wide = []
    for ln in sorted(lines, key=lambda ln: ln.top):
        if any(ln.left < g < ln.right for g in gutters):
            close_run()
            wide.append(ln)
            continue
        if wide:
            parts.append(wide)
            wide = []
        run.append(ln)
    close_run()
    if wide:
        parts.append(wide)
    out = []
    for part in parts:
        token = object()
        for a, b in zip(part, part[1:]):
            a.below = b.above = b.top - a.top
            a.next = b
        for ln in part:
            ln.part = token
        part[-1].next = None
        out.append([page, part, []])
    for item in pictures:
        # A picture goes with the part that has its middle in its width and is nearest to its top.
        p = item[1]
        scale = 72 / (page.dpi or 300)
        middle, top = (p.box[0] + p.box[2] / 2) * scale, item[0]
        near = [o for o in out if min(ln.left for ln in o[1]) <= middle <= max(ln.right for ln in o[1])] or out
        best = min(near, key=lambda o: 0 if o[1][0].top <= top <= o[1][-1].bottom else min(abs(o[1][0].top - top), abs(o[1][-1].bottom - top)))
        best[2].append(item)
    return [(page, part, sorted(pics, key=lambda item: item[0])) for page, part, pics in out]


def _edges(lines, height):
    # The margins of a page are the edges of most of its body lines, so a short or a centred line does not move them.
    body = [ln for ln in lines if ln.words >= BODY_WORDS]
    if len(body) < 3:
        return None, None
    return _quantile([ln.left for ln in body], 0.2), _quantile([ln.right for ln in body], 0.8)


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


class _Rules:
    def __init__(self, height, size, pitch, vocabulary):
        self.height, self.size, self.pitch, self.vocabulary = height, size, pitch, vocabulary

    def indented(self, ln, left):
        return left is not None and INDENT_MIN * self.height <= ln.left - left <= INDENT_MAX * self.height

    def full(self, ln, right):
        return right is not None and ln.right >= right - SHORT_END * self.height

    def heading(self, ln, left, right):
        # A full line of the body is never a heading, even with tall letters.
        if ln.words > HEAD_MAX_WORDS:
            return False
        if ln.size < HEAD_SIZE * self.size:
            # A title in bold type of the body size is a heading too, when it is alone between gaps and ends without a mark.
            words = [w for w in ln.line.words if re.search(r'[^\W\d_]', w.text)]
            bold = words and all('b' in (w.style or '') for w in words) and not re.search(r'[.,;:]$', ln.text)
            if not bold:
                return False
        if self.full(ln, right) and left is not None and ln.left - left < INDENT_MIN * self.height:
            return False
        # A title of two lines has a small gap between its lines, so the gap below counts after its last line.
        nxt = ln
        while nxt.next is not None and abs(nxt.next.size - ln.size) <= 0.2 * ln.size and nxt.below is not None and nxt.below < HEAD_GAP * self.pitch:
            nxt = nxt.next
        return all(gap is None or gap >= HEAD_GAP * self.pitch for gap in (ln.above, nxt.below))

    def align(self, ln, left, right):
        if left is None or right is None:
            return ''
        middle = (ln.left + ln.right) / 2
        if ln.left - left > INDENT_MAX * self.height and abs(middle - (left + right) / 2) < 2 * self.height:
            return 'center'
        return ''

    def goes_on(self, a, b, left, right, skip=0.0, length=0):
        # True when line b goes on with the paragraph of line a; skip is the height of the pictures between them.
        same_page = a.part is b.part
        # A lower-case start after a hyphen, or after a long paragraph that ends with a letter or a comma, goes on with the sentence.
        if b.text[:1].islower() and (SPLIT_END.search(a.text) or length >= LONG_PARAGRAPH and re.search(r'[^\W\d_,]$|,$', a.text)):
            return True
        a_right = right if same_page else a.edges[1]
        if self.indented(b, left):
            return False
        if a_right is not None and not self.full(a, a_right):
            return False
        if same_page:
            # The margins of a picture make a large gap, so only the indent and the line ends decide around a picture.
            return skip > 0 or b.top - a.top <= GAP_BREAK * self.pitch
        # A page break ends a paragraph after the end of a sentence, unless the next page goes on in lower case.
        return not SENTENCE_END.search(a.text) or b.text[:1].islower()

    def glue(self, a, b):
        # A hyphen at a line end goes, unless the book has the same word with its hyphen more often than without it.
        m = SPLIT_END.search(a.text)
        first = WORD.match(b.text)
        if not m or not first or not b.text[:1].islower():
            return False
        joined = (m.group(1) + first.group(0)).lower()
        hyphened = (m.group(1) + '-' + first.group(0)).lower()
        return self.vocabulary.get(hyphened, 0) <= self.vocabulary.get(joined, 0) or self.vocabulary.get(hyphened, 0) == 0


def _verse(lines, left, height):
    # Most lines of verse start at the left margin with a capital letter, also inside a sentence, and few start with a dash.
    if len(lines) < VERSE_MIN_LINES or left is None:
        return False
    texts = [ln.text for ln in lines]
    starts = [re.search(r'[^\W\d_]', t) for t in texts]
    upper = sum(1 for m in starts if m and m.group(0).isupper())
    dashes = sum(1 for t in texts if t[:1] in '-–—')
    inside = sum(1 for a, m in zip(texts, starts[1:]) if m and m.group(0).isupper() and (a[-1:].isalpha() or a[-1:] in ',;'))
    aligned = sum(1 for ln in lines if ln.left - left <= height)
    n = len(lines)
    return upper * 10 >= 6 * n and dashes * 5 < n and inside * 10 >= 3 * (n - 1) and aligned * 10 >= 6 * n


def _contents_pages(pages, size, head_pages):
    # A printed table of contents names the headings of later pages, which have large letters or the same text as a running head.
    titles = {key: list(numbers) for key, numbers in head_pages.items()}
    for page, lines, _ in pages:
        for ln in lines:
            if ln.size >= HEAD_SIZE * size and ln.words <= HEAD_MAX_WORDS and _letters(ln.text):
                titles.setdefault(_letters(ln.text), []).append(page.number)
    found = set()
    for page, lines, _ in pages:
        named = 0
        for ln in lines:
            # A line of the contents can end with its page number, which the title does not have.
            key = _letters(re.sub(r'[\s.…·]*\d{1,4}\s*$', '', ln.text))
            # The contents name a title in the body type, so a half title in large type is not a contents line.
            named += ln.size < HEAD_SIZE * size and any(n > page.number for n in titles.get(key, ()))
        # OCR can read the page numbers of the contents as lines of their own, and they do not count against the titles.
        words = [ln for ln in lines if not PAGE_NUMBER.fullmatch(ln.text.strip())]
        if named >= CONTENTS_LINES and 2 * named >= len(words) - 1:
            found.add(page.number)
    return found


def _bold(ln):
    # A short line in bold type, also one that goes on in the next line, such as the first line of a long title.
    words = [w for w in ln.line.words if re.search(r'[^\W\d_]', w.text)]
    return ln.words <= HEAD_MAX_WORDS and bool(words) and all('b' in (w.style or '') for w in words)


def _title(text):
    # A title has three letters, or it is a chapter number, such as "4" or "IV".
    return len(re.findall(r'[^\W\d_]', text)) >= 3 or re.fullmatch(r'\W*(\d{1,3}|[IVXLC]{1,6})\W*', text) is not None


def _levels(blocks, pages):
    # Chapters are rare, so headings on most pages, such as the dates of a diary, are subheadings below the largest titles.
    chapters = [b for b in blocks if b.kind == 'section_header' and b.level == 1]
    if len(chapters) <= HEAD_RATE * pages:
        return 0
    top = SUBHEAD_STEP * _median([b.size for b in chapters])
    if not any(b.size >= top for b in chapters):
        # Titles of one size on most pages, such as the poems of a collection, all stay chapters.
        return 0
    demoted = 0
    for b in chapters:
        if b.size < top:
            b.level = 2
            demoted += 1
    return demoted


def _runs(blocks):
    # In titles without text between them, such as a part title and the first chapter, only the first title starts a file.
    run = []
    for b in blocks + [None]:
        if b is not None and b.kind == 'page_anchor':
            continue
        if b is not None and b.kind == 'section_header':
            run.append(b)
            continue
        if any(h.level == 1 for h in run):
            run[0].level = 1
            for h in run[1:]:
                h.page_break = False
        run = []


def _notes(lines, height, pitch):
    # The footnotes are the small lines at the foot of the page, below a gap; returns the text lines and the note lines.
    notes_from = len(lines)
    for i in range(len(lines) - 1, 0, -1):
        # The line height, not the word height, shows the smaller type, because short words without tall letters are low in any type.
        if lines[i].height >= NOTE_SIZE * height:
            break
        notes_from = i
    if notes_from < len(lines) and lines[notes_from].top - lines[notes_from - 1].bottom > 0.5 * pitch:
        return lines[:notes_from], lines[notes_from:]
    return lines, []


def _list_items(lines):
    # A numbered line is a list item only in a run 1, 2, 3 of near lines, so a lone year stays text.
    found = [(k, int(m.group(1))) for k, ln in enumerate(lines) for m in [LIST_START.match(ln.text)] if m]
    items = set()
    for start, (k, n) in enumerate(found):
        if n != 1:
            continue
        run, want = [k], 2
        for k2, n2 in found[start + 1:]:
            # Only numbers in order make a list, so another number between them ends the run.
            if k2 - run[-1] > LIST_GAP or n2 != want:
                break
            run.append(k2)
            want += 1
        if len(run) >= 2:
            items.update(id(lines[i]) for i in run)
    return items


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


def render(book, title, log):
    classify(book, log)
    return _document(title, write_html(book))


def classify(book, log):
    # Finds the logical blocks of the book: headings, paragraphs, verse, contents, footnotes, pictures and tables.
    book.blocks = []
    furniture = mark_furniture(book)
    noise = mark_noise(book)
    scales = {page.number: 72 / (page.dpi or 300) for page in book.pages}
    every = [_Line(page, ln, scales[page.number]) for page in book.pages for ln in page.lines if ln.role == 'text' and ln.text.strip()]
    size = _stats(every)[1]
    for page in book.pages:
        own = [ln.size for ln in every if ln.page is page and ln.words >= BODY_WORDS]
        ratio = size / _median(own, size)
        # A page from another book, or a scan with a wrong resolution, has larger type, and its body lines are not headings.
        if len(own) >= PAGE_BODY_LINES and ratio < 1 / TYPE_CHANGE:
            scales[page.number] *= ratio
    pages = []
    for page in book.pages:
        scale = scales[page.number]
        lines = [_Line(page, ln, scale) for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        for a, b in zip(lines, lines[1:]):
            a.below = b.above = b.top - a.top
            a.next = b
        pages.append((page, lines, sorted(((p.box[1] * scale, p) for p in page.pictures), key=lambda item: item[0])))
    height = _stats([ln for _, lines, _ in pages for ln in lines])[0]
    # The model has the lines of a page from top to bottom, so the lines of each column must come together again.
    pages = [part for page, lines, pictures in pages for part in _page_parts(page, lines, pictures, height)]
    every = [ln for _, lines, _ in pages for ln in lines]
    height, size, pitch = _stats(every)
    rules = _Rules(height, size, pitch, _vocabulary(every))
    log.info(f'PDF OCR: own HTML: body line height {height:.1f} pt, word height {size:.1f} pt, line pitch {pitch:.1f} pt, '
             f'{furniture} running heads and page numbers, {noise} noise lines')
    head_pages = {}
    for page in book.pages:
        for ln in page.lines:
            # Only a head above the text names a chapter, because a footnote can repeat at the foot of near pages.
            if ln.role == 'running_head' and _letters(ln.text) and not NOTE_START.match(ln.text) and ln.box[1] < page.height / 2:
                head_pages.setdefault(_letters(ln.text), []).append(page.number)
    contents = _contents_pages(pages, size, head_pages)
    body = []
    for page, lines, _ in pages:
        if page.number not in contents:
            left, right = _edges(lines, height)
            # Only body lines make a list, so a footnote or a heading with a number does not complete a run.
            body += [ln for ln in _notes(lines, height, pitch)[0] if not rules.heading(ln, left, right)]
    items = _list_items(body)
    item_left = None
    w = _Builder(book)
    heads = notes = joins = glued = verses = 0
    last, last_verse = None, False
    shown = None
    for page, lines, pictures in pages:
        left, right = _edges(lines, height)
        # A page with columns comes as several parts, and only its first part starts the page.
        if page is not shown:
            w.page(page.number)
            shown = page
        if page.number in contents:
            # The lines of a printed table of contents stay lines, and its titles are not chapters.
            for ln in lines:
                w.close()
                w.text(ln, 'document_index')
            w.close()
            for _, p in pictures:
                w.picture(p, wait=False)
            last = None
            continue
        text_lines, note_lines = _notes(lines, height, pitch)
        verse = _verse([ln for ln in text_lines if not rules.heading(ln, left, right)], left, height)
        verses += verse
        pic = 0
        group = []
        # 1 for a group of large title lines, 2 for a group of bold lines in the body type.
        group_level = [1]
        # True while the group starts with a chapter label at the top of the page.
        label_group = [False]

        def flush():
            nonlocal heads
            if not group:
                return
            if not _title(' '.join(ln.text for ln in group)):
                # A large mark of a picture, such as "*" or "Nd", is text, not a heading.
                for ln in group:
                    w.close()
                    w.text(ln, 'text', rules.align(ln, left, right))
                w.close()
            else:
                # A large title right after a chapter title on the same page is its subtitle, but a chapter label always starts a chapter.
                subtitle = group_level[0] == 2 or w.after_chapter(page.number)
                w.heading(group, 2 if subtitle and not label_group[0] else 1)
                heads += 1
            group.clear()
            label_group[0] = False

        for ln in text_lines:
            skip = 0.0
            if pic < len(pictures) and pictures[pic][0] <= ln.top:
                # A title above the picture comes before it.
                flush()
            start = pic
            while pic < len(pictures) and pictures[pic][0] <= ln.top:
                skip += pictures[pic][1].box[3] * 72 / (page.dpi or 300)
                pic += 1
            # The gap of a picture is not a paragraph break, so a paragraph goes on around the picture.
            wait = last is not None and rules.goes_on(last, ln, left, right, skip)
            for k in range(start, pic):
                w.picture(pictures[k][1], wait=wait)
            # The next line of a title has a small gap and a similar size, but a full body line after a title is text.
            title_line = (group and abs(group[-1].size - ln.size) <= 0.2 * ln.size and ln.top - group[-1].bottom < pitch
                          and ln.size >= HEAD_SIZE * size and ln.words <= HEAD_MAX_WORDS and not rules.full(ln, right))
            # A chapter label at the top of a page goes into one heading with the title after it, but a page number before text stays.
            if (ln is text_lines[0] and not group and ln.words <= 3 and CHAPTER_LABEL.fullmatch(ln.text.strip()) and len(text_lines) > 1
                    and text_lines[1].top - ln.bottom < 3 * pitch
                    and (text_lines[1].size >= HEAD_SIZE * size or rules.heading(text_lines[1], left, right) or _bold(text_lines[1]))):
                group_level[0] = 1
                label_group[0] = True
                group.append(ln)
                last = None
                continue
            if label_group[0] and len(group) == 1 and ln is text_lines[1]:
                # The title that made the label a label joins it, also when no other heading rule takes it.
                group.append(ln)
                last = None
                continue
            # A title in small capitals has the text of the running head of the next pages, but the end of a paragraph does not.
            named = ln.words <= HEAD_MAX_WORDS and _title(ln.text) and not ln.text.rstrip().endswith('.') and (
                last is None or bool(SENTENCE_END.search(last.text))) and any(
                page.number < n <= page.number + REPEAT_SPAN for n in head_pages.get(_letters(ln.text), ()))
            if not named and not title_line and ln.size < HEAD_SIZE * size and rules.heading(ln, left, right) and _title(ln.text):
                # A bold line in the body type between gaps is a subheading, which goes into the contents below its chapter.
                if not (group and group_level[0] == 2 and ln.top - group[-1].bottom < pitch):
                    flush()
                group_level[0] = 2
                group.append(ln)
                last = None
                continue
            if title_line or named or rules.heading(ln, left, right):
                # Lines of one title follow each other closely and have the same size.
                if not (group and group_level[0] == 1 and abs(group[-1].size - ln.size) <= 0.2 * ln.size and ln.top - group[-1].bottom < pitch):
                    flush()
                group_level[0] = 1
                group.append(ln)
                last = None
                continue
            flush()
            glue = False
            if verse:
                # A stanza ends at a gap, and a verse page keeps each line.
                stanza = last is not None and last_verse and (last.part is not ln.part or ln.top - last.top <= STANZA_GAP * pitch)
                if not stanza:
                    w.close()
                w.text(ln, 'verse', join='br')
                last, last_verse = ln, True
                continue
            # A number in a sentence that goes on from the line before is not the start of a list.
            in_sentence = (last is not None and w.kind() != 'list_item' and (SPLIT_END.search(last.text) or not SENTENCE_END.search(last.text))
                           and rules.goes_on(last, ln, left, right, skip, w.length()))
            if id(ln) in items and not in_sentence:
                # Each item of a numbered list is a block of its own, and its next lines go on with it.
                w.close()
                w.text(ln, 'list_item')
                last, last_verse, item_left = ln, False, ln.left
                continue
            # A change between verse and prose always starts a new paragraph.
            join = 'space'
            near = last is not None and skip == 0 and (last.part is not ln.part or ln.top - last.top <= GAP_BREAK * pitch)
            # A list item goes on in a near line with a hanging indent, or with a lower-case start after an item without an end mark.
            item_goes_on = near and w.kind() == 'list_item' and (
                ln.left > item_left + 0.5 * height or ln.text[:1].islower() and not re.search(r'[.;!?]["»”)]*$', last.text))
            if last is not None and not item_goes_on and (last_verse or not rules.goes_on(last, ln, left, right, skip, w.length())):
                w.close()
            elif last is not None:
                glue = rules.glue(last, ln)
                glued += glue
                joins += last.page is not ln.page
                # A compound split at its hyphen, such as "Aušvice-Birkenau", keeps the hyphen and gets no space.
                join = 'glue' if glue else 'hyphen' if SPLIT_END.search(last.text) else 'space'
            w.text(ln, 'text', rules.align(ln, left, right), join)
            last, last_verse = ln, False
        flush()
        while pic < len(pictures):
            w.picture(pictures[pic][1], wait=last is not None)
            pic += 1
        notes_found, before = [], None
        for ln in note_lines:
            notes += 1
            # A footnote starts with its mark, and a line without a mark goes on with the footnote before it.
            if notes_found and not NOTE_START.match(ln.text):
                # A hyphen at the line end goes only by the vocabulary rule of the body text, and a compound keeps it.
                join = 'glue' if rules.glue(before, ln) else 'hyphen' if SPLIT_END.search(before.text) else 'space'
                notes_found[-1][0].append(ln)
                notes_found[-1][1].append(join)
            else:
                notes_found.append(([ln], ['start']))
            before = ln
        for note, note_joins in notes_found:
            w.footnote(note, note_joins, wait=True)
        # The edges of the page decide whether its last line goes on, so they stay with that line.
        if last is not None and lines and last.part is lines[0].part:
            last.edges = (left, right)
    w.close()
    w.page(None)
    demoted = _levels(book.blocks, len({p[0].number for p in pages if p[1]}))
    _runs(book.blocks)
    log.info(f'PDF OCR: own HTML: {demoted} frequent small headings are subheadings')
    log.info(f'PDF OCR: own HTML: {heads} headings, {notes} footnote lines, {joins} paragraphs joined across a page break, '
             f'{glued} words joined at a line end, {verses} verse pages')
