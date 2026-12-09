# The blocks of the book from the book model; the limits are multiples of the body text size, so they fit any type size.

import re
from calibre_plugins.pdf_ocr.engines.tesseract.model_geometry import (
    BODY_WORDS, HEAD_MAX_WORDS, HEAD_SIZE, NOTE_START, PAGE_BODY_LINES, PAGE_NUMBER, REPEAT_SPAN, _edges, _letters, _Line, _median, _page_parts, _stats)
from calibre_plugins.pdf_ocr.engines.tesseract.model_furniture import mark_furniture, mark_noise
from calibre_plugins.pdf_ocr.engines.tesseract.model_writer import _Builder, _document, write_html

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
# A chapter label is a roman number alone, or a number with the word for a chapter, but not a page number.
CHAPTER_LABEL = re.compile(r'\W*(?:[IVX]{1,6}|(?:\d{1,3}|[IVX]{1,6})\.?\s+(?:skyrius|dalis|knyga|chapter|part|book|kapitel|teil|chapitre|partie))\W*', re.I)
# A sentence ends with one of these marks, perhaps with a quote or a bracket after it.
SENTENCE_END = re.compile(r'[.!?…:]["»”’)\]]*$')
SPLIT_END = re.compile(r'([^\W\d_]+)-$')
WORD = re.compile(r'[^\W\d_]+(?:-[^\W\d_]+)*')
VERSE_MIN_LINES = 4
# Verse has no indents, so a smaller gap than in prose starts a new stanza.
STANZA_GAP = 1.3
# A page where this many lines name headings of later pages is a printed table of contents.
CONTENTS_LINES = 2
# Body type of one book changes less than this factor from page to page, so a larger type is a page of other type.
TYPE_CHANGE = 1.25
# A book has fewer chapters than half its pages; more headings than that are subheadings, unless they are this much larger than most.
HEAD_RATE = 0.5
SUBHEAD_STEP = 1.25
# A list item starts with its number, and the next item comes within this many lines.
LIST_START = re.compile(r'^\(?(\d{1,2})[.)]\s+\S')
LIST_GAP = 12
# A paragraph of this many characters is prose, not a list or verse, so a lower-case line after it goes on with it.
LONG_PARAGRAPH = 120


def _vocabulary(lines):
    words = {}
    for ln in lines:
        for w in WORD.findall(ln.text):
            words[w.lower()] = words.get(w.lower(), 0) + 1
    return words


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
