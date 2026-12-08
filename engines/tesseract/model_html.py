# The HTML book from the book model; its limits are multiples of the body text size of the book, so they fit any type size.

import html
import re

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
# A running head is rarely larger than the body type, so a repeated chapter title in larger type stays.
HEAD_MAX_SIZE = 1.1
# A running head in smaller type than the body can stand close to the body.
HEAD_SMALL = 0.8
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
    edges, seen, steps, heights = [], {}, [], []
    # The measures are in points, because a large page renders at a lower DPI than the others.
    scales = {page.number: 72 / (page.dpi or 300) for page in book.pages}
    for page in book.pages:
        text = [ln for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        tops = sorted(ln.box[1] * scales[page.number] for ln in text)
        steps += [b - a for a, b in zip(tops, tops[1:])]
        heights += [ln.box[3] * scales[page.number] for ln in text]
    # The line step of the whole book, because a page with a table or a picture has few lines.
    step, height = _median(steps, 1), _median(heights, 1)

    def small(ln, scale):
        # A chapter title or a chapter number has larger type than a running head, so a title such as "1 skyrius" stays.
        return ln.box[3] * scale < HEAD_MAX_SIZE * height

    def candidate(ln, scale):
        return _letters(ln.text) and len(ln.text.split()) <= FURNITURE_MAX_WORDS and small(ln, scale)

    for page in book.pages:
        shown = sorted((ln for ln in page.lines if ln.role != 'marks' and ln.text.strip()), key=lambda ln: ln.box[1])
        for place, ln in (('top', shown[:1]), ('foot', shown[-1:])):
            # A head that the page head search already removed counts too, so a head on few pages is found.
            for head in ln:
                if head.role == 'running_head' and _letters(head.text):
                    seen.setdefault((_letters(head.text), place), []).append(page.number)
        lines = sorted((ln for ln in shown if ln.role == 'text'), key=lambda ln: ln.box[1])
        if len(lines) < 2:
            continue
        for place, order in (('top', lines), ('foot', lines[::-1])):
            row, gap = _edge_row(order, step, scales[page.number])
            edges.append((place, row, gap > FURNITURE_GAP * step, scales[page.number]))
            # A head has a large gap to the body or smaller type, so a short line of dialogue stays text.
            for ln in row:
                apart = gap > FURNITURE_GAP * step or ln.box[3] * scales[page.number] < HEAD_SMALL * height
                if apart and candidate(ln, scales[page.number]):
                    seen.setdefault((_letters(ln.text), place), []).append(page.number)
    heads = set()
    for key, numbers in seen.items():
        numbers = sorted(set(numbers))
        # A section title or a line of dialogue on pages far apart in the book stays text.
        if any(numbers[i + REPEAT_PAGES - 1] - numbers[i] <= REPEAT_SPAN for i in range(len(numbers) - REPEAT_PAGES + 1)):
            heads.add(key)
    marked = 0
    for place, row, apart, scale in edges:
        # OCR gives one head different heights on different pages, so a known head can be taller, but not as tall as a heading.
        known = [ln for ln in row if (_letters(ln.text), place) in heads and ln.box[3] * scale < HEAD_SIZE * height]
        for ln in row:
            if ln in known:
                ln.role = 'running_head'
            # A number alone is a page number only away from the body text or beside a running head, so a year of the text stays.
            elif PAGE_NUMBER.fullmatch(ln.text.strip()) and (apart or known) and small(ln, scale):
                ln.role = 'page_number'
            else:
                continue
            marked += 1
    return marked


def _confidence(line):
    return _median([w.conf for w in line.words if w.conf >= 0], None)


def mark_noise(book):
    # A pattern or a frame that Tesseract read as text has a low confidence and repeats very few letters.
    marked = 0
    for page in book.pages:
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


class _Writer:
    def __init__(self):
        self.out = []
        self.para = None
        self.waiting = []
        self.pending = None
        self.last_text = ''

    def _take(self):
        number, self.pending = self.pending, None
        return f' id="page_{number}"' if number is not None else ''

    def page(self, number):
        if self.pending is not None:
            # A page without text keeps its anchor too, so that the page list can point to it.
            self.out.append(f'<span id="page_{self.pending}"></span>')
        self.pending = number

    def text(self, line, attrs='', glue=False, br=False):
        part = _styled(line.line.words, line.text)
        before, self.last_text = self.last_text, line.text
        if self.para is None:
            self.para = [[part], self._take() + attrs]
            return
        if br:
            # A verse line keeps its own line in the stanza.
            self.para[0].append('<br/>')
        anchor = f'<span id="page_{self.pending}"></span>' if self.pending is not None else ''
        self.pending = None
        if glue:
            # The anchor of a new page goes after the word that the page break split, so that the word stays whole.
            first, _, rest = part.partition(' ')
            self.para[0][-1] = _join(_drop_hyphen(self.para[0][-1]), first) + anchor
            if rest:
                self.para[0].append(rest)
        elif not br and SPLIT_END.search(before):
            # A compound split at its hyphen, such as "Aušvice-Birkenau", keeps the hyphen and gets no space.
            first, _, rest = part.partition(' ')
            self.para[0][-1] = _join(self.para[0][-1], first) + anchor
            if rest:
                self.para[0].append(rest)
        else:
            self.para[0].extend(p for p in (anchor, part) if p)

    def length(self):
        # The tags are not text, so only the visible characters count.
        return sum(len(re.sub(r'<[^>]*>', '', p)) for p in self.para[0]) if self.para else 0

    def close(self):
        if self.para is not None:
            parts, attrs = self.para
            text = re.sub(r'</([bi])> <\1>', ' ', ' '.join(parts))
            self.out.append(f'<p{attrs}>{text}</p>')
            self.para = None
        # Pictures and footnotes that a paragraph cut wait for its end, so that they stand between paragraphs.
        self.out.extend(self.waiting)
        self.waiting = []

    def heading(self, lines):
        self.close()
        text = ' '.join(_styled(ln.line.words, ln.text) for ln in lines)
        self.out.append(f'<h2 class="chapter"{self._take()}>{text}</h2>')

    def block(self, raw, wait):
        if wait and self.para is not None:
            self.waiting.append(raw)
        else:
            self.close()
            self.out.append(re.sub(r'^<(p|span)', lambda m: '<' + m.group(1) + self._take(), raw, count=1))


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
            return ' style="text-align:center"'
        return ''

    def goes_on(self, a, b, left, right, skip=0.0, length=0):
        # True when line b goes on with the paragraph of line a; skip is the height of the pictures between them.
        same_page = a.page is b.page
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


def _contents_pages(pages, size):
    # A printed table of contents names the headings of later pages, which have large letters there.
    titles = {}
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
        if named >= CONTENTS_LINES and 2 * named >= len(lines) - 1:
            found.add(page.number)
    return found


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
    furniture = mark_furniture(book)
    noise = mark_noise(book)
    pages = []
    for page in book.pages:
        scale = 72 / (page.dpi or 300)
        lines = [_Line(page, ln, scale) for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        # The model keeps the reading order of Tesseract, so the columns of a page stay apart.
        for a, b in zip(lines, lines[1:]):
            a.below = b.above = b.top - a.top
            a.next = b
        pictures = sorted(((p.box[1] * scale, p) for p in page.pictures), key=lambda item: item[0])
        pages.append((page, lines, pictures))
    every = [ln for _, lines, _ in pages for ln in lines]
    height, size, pitch = _stats(every)
    rules = _Rules(height, size, pitch, _vocabulary(every))
    log.info(f'PDF OCR: own HTML: body line height {height:.1f} pt, word height {size:.1f} pt, line pitch {pitch:.1f} pt, '
             f'{furniture} running heads and page numbers, {noise} noise lines')
    contents = _contents_pages(pages, size)
    w = _Writer()
    heads = notes = joins = glued = verses = 0
    last, last_verse = None, False
    for page, lines, pictures in pages:
        left, right = _edges(lines, height)
        w.page(page.number)
        if page.number in contents:
            # The lines of a printed table of contents stay lines, and its titles are not chapters.
            for ln in lines:
                w.close()
                w.text(ln)
            w.close()
            for _, p in pictures:
                w.block(_picture(p), wait=False)
            last = None
            continue
        # The footnotes are the small lines at the foot of the page, below a gap.
        notes_from = len(lines)
        for i in range(len(lines) - 1, 0, -1):
            # The line height, not the word height, shows the smaller type, because short words without tall letters are low in any type.
            if lines[i].height >= NOTE_SIZE * height:
                break
            notes_from = i
        note_lines = []
        if notes_from < len(lines) and lines[notes_from].top - lines[notes_from - 1].bottom > 0.5 * pitch:
            note_lines = lines[notes_from:]
        text_lines = lines[:len(lines) - len(note_lines)]
        verse = _verse([ln for ln in text_lines if not rules.heading(ln, left, right)], left, height)
        verses += verse
        pic = 0
        group = []

        def flush():
            nonlocal heads
            if group:
                w.heading(group)
                heads += 1
                group.clear()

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
                w.block(_picture(pictures[k][1]), wait=wait)
            # The next line of a title has a small gap above it, so it joins the title by its size and place.
            title_line = group and abs(group[-1].size - ln.size) <= 0.2 * ln.size and ln.top - group[-1].bottom < pitch and ln.size >= HEAD_SIZE * size
            if title_line or rules.heading(ln, left, right):
                # Lines of one title follow each other closely and have the same size.
                if not (group and abs(group[-1].size - ln.size) <= 0.2 * ln.size and ln.top - group[-1].bottom < pitch):
                    flush()
                group.append(ln)
                last = None
                continue
            flush()
            glue = False
            if verse:
                # A stanza ends at a gap, and a verse page keeps each line.
                stanza = last is not None and last_verse and (last.page is not ln.page or ln.top - last.top <= STANZA_GAP * pitch)
                if not stanza:
                    w.close()
                w.text(ln, ' class="verse"', br=stanza)
                last, last_verse = ln, True
                continue
            # A change between verse and prose always starts a new paragraph.
            if last is not None and (last_verse or not rules.goes_on(last, ln, left, right, skip, w.length())):
                w.close()
            elif last is not None:
                glue = rules.glue(last, ln)
                glued += glue
                joins += last.page is not ln.page
            w.text(ln, rules.align(ln, left, right), glue)
            last, last_verse = ln, False
        flush()
        while pic < len(pictures):
            w.block(_picture(pictures[pic][1]), wait=last is not None)
            pic += 1
        parts, before = [], None
        for ln in note_lines:
            notes += 1
            part = _styled(ln.line.words, ln.text)
            # A footnote starts with its mark, and a line without a mark goes on with the footnote before it.
            if parts and not NOTE_START.match(ln.text):
                # A hyphen at the line end goes only by the vocabulary rule of the body text, and a compound keeps it.
                if rules.glue(before, ln):
                    parts[-1] = _join(_drop_hyphen(parts[-1]), part)
                else:
                    parts[-1] += ('' if SPLIT_END.search(before.text) else ' ') + part
            else:
                parts.append(part)
            before = ln
        for part in parts:
            w.block(f'<p class="ocr-footnote" style="font-size:0.8em">{part}</p>', wait=True)
        # The edges of the page decide whether its last line goes on, so they stay with that line.
        if last is not None and last.page is page:
            last.edges = (left, right)
    w.close()
    w.page(None)
    log.info(f'PDF OCR: own HTML: {heads} headings, {notes} footnote lines, {joins} paragraphs joined across a page break, '
             f'{glued} words joined at a line end, {verses} verse pages')
    return _document(title, '\n'.join(w.out))
