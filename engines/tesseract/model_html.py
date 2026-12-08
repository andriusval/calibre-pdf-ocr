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
REPEAT_PAGES = 3
REPEAT_SPAN = 8
FURNITURE_MAX_WORDS = 10
FURNITURE_GAP = 1.4
# A sentence ends with one of these marks, perhaps with a quote or a bracket after it.
SENTENCE_END = re.compile(r'[.!?…:]["»”’)\]]*$')
SPLIT_END = re.compile(r'([^\W\d_]+)-$')
WORD = re.compile(r'[^\W\d_]+(?:-[^\W\d_]+)*')
PAGE_NUMBER = re.compile(r'\W*\d{1,4}\W*')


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


def mark_furniture(book):
    # Running heads repeat at the top or the foot of near pages, and a page number stands alone there.
    edges = []
    for page in book.pages:
        lines = sorted((ln for ln in page.lines if ln.role == 'text' and ln.text.strip()), key=lambda ln: ln.box[1])
        if len(lines) < 4:
            continue
        # Only a line with a large gap to the body can be a running head, so a short line of dialogue stays text.
        steps = sorted(b.box[1] - a.box[1] for a, b in zip(lines, lines[1:]))
        step = steps[len(steps) // 2]
        if lines[1].box[1] - lines[0].box[1] > FURNITURE_GAP * step:
            edges.append((page.number, 'top', lines[0]))
        if lines[-1].box[1] - lines[-2].box[1] > FURNITURE_GAP * step:
            edges.append((page.number, 'foot', lines[-1]))
    seen = {}
    for number, place, ln in edges:
        if _letters(ln.text) and len(ln.text.split()) <= FURNITURE_MAX_WORDS:
            seen.setdefault((_letters(ln.text), place), []).append(number)
    heads = set()
    for key, numbers in seen.items():
        # A section title or a line of dialogue on pages far apart in the book stays text.
        if any(numbers[i + REPEAT_PAGES - 1] - numbers[i] <= REPEAT_SPAN for i in range(len(numbers) - REPEAT_PAGES + 1)):
            heads.add(key)
    marked = 0
    for number, place, ln in edges:
        if PAGE_NUMBER.fullmatch(ln.text.strip()):
            ln.role = 'page_number'
            marked += 1
        elif (_letters(ln.text), place) in heads:
            ln.role = 'running_head'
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
        run.append(html.escape(w.text))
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


class _Writer:
    def __init__(self):
        self.out = []
        self.para = None
        self.waiting = []
        self.pending = None

    def _take(self):
        number, self.pending = self.pending, None
        return f' id="page_{number}"' if number is not None else ''

    def page(self, number):
        if self.pending is not None:
            # A page without text keeps its anchor too, so that the page list can point to it.
            self.out.append(f'<span id="page_{self.pending}"></span>')
        self.pending = number

    def text(self, line, attrs='', glue=False):
        part = _styled(line.line.words, line.text)
        if self.para is None:
            self.para = [[part], self._take() + attrs]
            return
        anchor = f'<span id="page_{self.pending}"></span>' if self.pending is not None else ''
        self.pending = None
        if glue:
            # The anchor of a new page goes after the word that the page break split, so that the word stays whole.
            first, _, rest = part.partition(' ')
            self.para[0][-1] = _join(_drop_hyphen(self.para[0][-1]), first) + anchor
            if rest:
                self.para[0].append(rest)
        else:
            self.para[0].extend(p for p in (anchor, part) if p)

    def close(self):
        if self.para is not None:
            parts, attrs = self.para
            self.out.append(f'<p{attrs}>' + ' '.join(parts) + '</p>')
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
            self.out.append(raw.replace('<p', '<p' + self._take(), 1))


class _Rules:
    def __init__(self, height, size, pitch, vocabulary):
        self.height, self.size, self.pitch, self.vocabulary = height, size, pitch, vocabulary

    def indented(self, ln, left):
        return left is not None and INDENT_MIN * self.height <= ln.left - left <= INDENT_MAX * self.height

    def full(self, ln, right):
        return right is not None and ln.right >= right - SHORT_END * self.height

    def heading(self, ln, left, right):
        # A full line of the body is never a heading, even with tall letters.
        if ln.size < HEAD_SIZE * self.size or ln.words > HEAD_MAX_WORDS:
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

    def goes_on(self, a, b, left, right):
        # True when line b goes on with the paragraph of line a.
        same_page = a.page is b.page
        a_right = right if same_page else a.edges[1]
        if self.indented(b, left):
            return False
        if a_right is not None and not self.full(a, a_right):
            return False
        if same_page:
            return b.top - a.top <= GAP_BREAK * self.pitch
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


def render(book, title, log):
    furniture = mark_furniture(book)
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
             f'{furniture} running heads and page numbers')
    w = _Writer()
    heads = notes = joins = glued = 0
    last = None
    for page, lines, pictures in pages:
        left, right = _edges(lines, height)
        w.page(page.number)
        # The footnotes are the small lines at the foot of the page, below a gap.
        notes_from = len(lines)
        for i in range(len(lines) - 1, 0, -1):
            if lines[i].size >= NOTE_SIZE * size:
                break
            notes_from = i
        note_lines = []
        if notes_from < len(lines) and lines[notes_from].top - lines[notes_from - 1].bottom > 0.5 * pitch:
            note_lines = lines[notes_from:]
        text_lines = lines[:len(lines) - len(note_lines)]
        pic = 0
        group = []

        def flush():
            nonlocal heads
            if group:
                w.heading(group)
                heads += 1
                group.clear()

        for ln in text_lines:
            if pic < len(pictures) and pictures[pic][0] <= ln.top:
                # A title above the picture comes before it.
                flush()
            while pic < len(pictures) and pictures[pic][0] <= ln.top:
                raw = f'<p><img src="{html.escape(pictures[pic][1].name)}" alt=""/></p>'
                w.block(raw, wait=last is not None and rules.goes_on(last, ln, left, right))
                pic += 1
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
            if last is not None and not rules.goes_on(last, ln, left, right):
                w.close()
            elif last is not None:
                glue = rules.glue(last, ln)
                glued += glue
                joins += last.page is not ln.page
            w.text(ln, rules.align(ln, left, right), glue)
            last = ln
        flush()
        while pic < len(pictures):
            w.block(f'<p><img src="{html.escape(pictures[pic][1].name)}" alt=""/></p>', wait=last is not None)
            pic += 1
        for ln in note_lines:
            notes += 1
            w.block(f'<p class="ocr-footnote" style="font-size:0.8em">{_styled(ln.line.words, ln.text)}</p>', wait=True)
        # The edges of the page decide whether its last line goes on, so they stay with that line.
        if last is not None and last.page is page:
            last.edges = (left, right)
    w.close()
    w.page(None)
    log.info(f'PDF OCR: own HTML: {heads} headings, {notes} footnote lines, {joins} paragraphs joined across a page break, '
             f'{glued} words joined at a line end')
    body = '\n'.join(w.out)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml">\n<head>\n'
            f'<title>{html.escape(title)}</title>\n<meta content="PDF OCR own HTML" name="generator"/>\n</head>\n<body>\n'
            f'{body}\n</body>\n</html>\n')
