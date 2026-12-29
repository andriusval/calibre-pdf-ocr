# The blocks of the book model as HTML: the paragraphs with their styles, the footnotes, the pictures and the page anchors.

import collections
import html
import itertools
import math
import re
from calibre_plugins.pdf_ocr.model.model_geometry import NOTE_START, letters_of, median

# The height of a note mark and the place of its foot as parts of the height of the words of its line.
NOTE_MARK_HEIGHT = 0.8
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
# A mark apart from its word, and the end of the word or of the quotation before it.
MARK_APART = re.compile(r'(\d{1,3}|[*†‡§])([.,;:!?…"\'`“”„‘’‚«»)\]—–-]*)')
MARK_BEFORE = re.compile(r'(?:[^\W\d_]{2}|["“”»])[.,;:!?…"\'“”’»)\]]*$')
# A raised star or digit that OCR reads as another sign at the end of a word, and a word that ends with an apostrophe.
SIGN_MARK = re.compile(r'((?:\W*|.*-)[^\W\d_]{4,}[.,;:!?…"“”»)]*)([*\'’‘^°\\]\d?)([.,;:!?…"“”»)—-]*)', re.S)
PRIME_END = re.compile(r'[^\W\d_]{2}[\'’‘]\W*$')
# An apostrophe after such letters is an elision or a soft sign more often than a mark, as in "dell' arte", "jusqu' au" or "vlast'".
PRIME_WORD = re.compile(r'(?:[bcdfghjklmnpqtvwxzčšžćńśźł]|qu)$', re.I)
# A quotation in single marks or a bracket can start this many lines before its end.
OPEN_LINES = 3
# The end of a quotation of a whole sentence, because a title in quotation marks can have a number after it.
QUOTE_CLOSED = re.compile(r'[.!?…]["“”»]$')
# A unit or an abbreviation before a number, as in "km15" or "p.15", so that the number is no misread note mark.
SHORT_WORD = re.compile(r'\W*(?:[^\W\d_]{1,2}|[^\W\d_]{1,4}\.)')


# calibre gives one class to all paragraphs of one style, so verse and a chapter start need a style that prose does not have.
VERSE_STYLE = 'text-align:left'
CHAPTER_STYLE = 'page-break-before:always'
# calibre keeps a margin of 1em above each paragraph, so an empty line needs a larger one to show.
GAP_STYLE = 'margin-top:2em'
# An inset stands apart from the text around it, in smaller type as in the print.
INSET_STYLE = 'font-size:0.9em;margin:1em 1.5em;text-align:left;text-indent:0'
# The text of scanned pages between these marks gets the OCR repairs, and the repair step removes the marks.
SCAN_START, SCAN_END = '<!--ocr-scan-->', '<!--/ocr-scan-->'

# The marks between two words that hold a bracket, as "), " or " (".
BRACKET_GAP = re.compile(r'([^\w\s]*[()\[\]][^\w\s]* +[^\w\s]*|[^\w\s]* +[^\w\s]*[()\[\]][^\w\s]*)')


def _wrap(text, style):
    # Takes plain text and gives HTML; the marks around a styled run stay outside the tag, because a mark has no style.
    if not style:
        return html.escape(text)
    parts = BRACKET_GAP.split(text) if style == 'i' else [text]
    if len(parts) > 1:
        # A bracket between two italic words is upright, as in "kelia (skaitoma kele), gražia", but a bold run keeps its brackets.
        return ''.join(html.escape(p) if k % 2 else _wrap(p, style) for k, p in enumerate(parts))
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


def _scripted(word):
    script = getattr(word, 'script', '')
    # A repair that changed the letters of the word leaves signs for other letters, so they count only at the same length.
    return bool(script.strip()) and len(script) == len(word.text)


def _script_html(word):
    out = []
    for kind, pairs in itertools.groupby(zip(word.script, word.text), key=lambda p: p[0]):
        text = html.escape(''.join(c for _, c in pairs))
        out.append(f'<sup>{text}</sup>' if kind == '^' else f'<sub>{text}</sub>' if kind == '_' else text)
    return ''.join(out)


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
        # A word with raised or lowered letters, such as "m2" or "H2O", stands alone, because its tags go inside the word.
        if _scripted(w):
            if run:
                out.append(_wrap(' '.join(run), style))
                run = []
            out.append(_wrap_tags(_script_html(w), s))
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
    top = median([b[1] for b in letters], 0)
    height = median([b[1] + b[3] for b in letters], 0) - top
    return height > 0 and word.box[3] <= NOTE_MARK_HEIGHT * height and word.box[1] + word.box[3] <= top + NOTE_FOOT * height


def _plain(text):
    return re.sub(r'\W', '', text).upper()


def _note_links(book, lines):
    # Gives {word id: (text before, mark, text after, name)} and {footnote id: [(mark, name or None)]} for the notes of each footnote block.
    refs, notes, used = {}, {}, set()
    text, titles = {}, set()
    for b in book.blocks:
        if b.kind in ('text', 'list_item', 'verse', 'section_header', 'inset'):
            for number, i, _, _ in b.lines:
                text.setdefault(number, []).append(lines[number][i].words)
                if b.kind == 'section_header':
                    titles.update(map(id, lines[number][i].words))
    # A name with its number comes in the text too, but only the capitals of a contents line repeat the mark of a title.
    known = {_plain(w.text) for parts in text.values() for words in parts for w in words if id(w) not in titles and not w.text.isupper()} if titles else ()
    titles = {id(w) for parts in text.values() for words in parts for w in words if id(w) in titles and _plain(w.text) not in known}
    for b in book.blocks:
        if b.kind != 'footnote' or not b.lines:
            continue
        number, i = b.lines[0][:2]
        m = NOTE_START.match(lines[number][i].text.strip())
        if not m:
            continue
        # The rest of a note can share its line with the next note, and then the mark of that note is on the later page.
        marks = [(number, m.group(1))] + [(b.lines[n][0], mark) for n, _, mark in _inner_cuts(b, lines, m.group(1))]
        notes[id(b)] = []
        for number, mark in marks:
            # A name such as "WINDOWS95" can be a title, so a mark in the text of the page comes first.
            found = _note_ref(text.get(number, ()), mark, used) or _note_ref(text.get(number, ()), mark, used, titles)
            name = None
            if found:
                name = f'note_{number}_{len(refs) + 1}'
                used.add(id(found[0]))
                refs[id(found[0])] = found[1] + (name,)
            notes[id(b)].append((mark, name))
    _order_refs(book, lines, text, refs, notes)
    _misread_refs(book, lines, text, refs, notes)
    return refs, notes


def _order_refs(book, lines, text, refs, notes):
    # OCR can lower a mark, put it apart or read it as another sign, so the order of the notes must show it.
    lost = collections.defaultdict(list)
    for b in book.blocks:
        found = notes.get(id(b), ())
        pages = [b.lines[0][0]] + [b.lines[n][0] for n, _, _ in _inner_cuts(b, lines, found[0][0])] if found else []
        for k, ((mark, name), page) in enumerate(zip(found, pages)):
            lost[page].append((b, k, mark, name))
    lost = {page: items for page, items in lost.items() if any(name is None for *_, name in items)}
    if not lost:
        return
    beside, primes = collections.Counter(), collections.Counter()
    for page, parts in text.items():
        for words in parts:
            primes[page in lost] += sum(bool(PRIME_END.search(w.text)) for w in words)
            for a, b in zip(words, words[1:]):
                if b.text[:1].isdigit():
                    beside[_plain(a.text), 'before'] += 1
                if a.text[-1:].isdigit():
                    beside[_plain(b.text), 'after'] += 1
    # A book that uses the apostrophe at the end of words has it on the pages without a lost mark too.
    signs = '*^°\\' + ("'’‘" if not primes[False] or primes[False] < primes[True] else '')
    plural = str(book.lang or '').startswith('en')
    for page, items in lost.items():
        parts = text.get(page, ())
        # The first words of a note often repeat the word that has its mark.
        named = {_plain(w.text)[:3] for b, *_ in items for w in lines[b.lines[0][0]][b.lines[0][1]].words[1:5]}
        near = {id(words): [w.text for part in parts[max(0, n - OPEN_LINES):n] for w in part] for n, words in enumerate(parts)}
        _page_refs(page, items, parts, refs, notes, lambda words, k: _apart_mark(words, k, beside, named), str.__eq__)
        _page_refs(page, items, parts, refs, notes, lambda words, k: _sign_mark(words, k, signs, near[id(words)], plural), _same_end)


def _page_refs(page, items, parts, refs, notes, read, same):
    # Links each lost note of a page that has exactly one like mark between the marks of the notes before and after it.
    marks = [mark for _, _, mark, _ in items]
    places, free = {}, []
    for at, (words, k) in enumerate((words, k) for words in parts for k in range(len(words))):
        if id(words[k]) in refs:
            places[refs[id(words[k])][3]] = at
        elif m := read(words, k):
            free.append((at, words[k], m))
    for n, (b, k, mark, name) in enumerate(items):
        if name or marks.count(mark) > 1 or not _rises(marks, n):
            continue
        after = max((places[o] for *_, o in items[:n] if o in places), default=-1)
        before = min((places[o] for *_, o in items[n + 1:] if o in places), default=math.inf)
        like = [(at, w, m) for at, w, m in free if same(m[1], mark) and after < at < before]
        # Two lost notes with one like mark between them leave it open which note has it.
        others = [o for o in range(len(items)) if o != n and not items[o][3] and same(like[0][2][1], items[o][2])] if len(like) == 1 else [n]
        # A doubtful sign or number gets no link, but it still shows that the other one is not the only one.
        if others or not like[0][2][3]:
            continue
        at, w, (head, _, tail, _) = like[0]
        name = f'note_{page}_{len(refs) + 1}'
        refs[id(w)] = (head, mark, tail, name)
        notes[id(b)][k] = (mark, name)
        places[name] = at
        items[n] = (b, k, mark, name)


def _rises(marks, n):
    # The next line of a note can start with a number too, but it does not stand between the numbers beside it.
    near = [int(m) if m.isdigit() else None for m in marks[max(0, n - 1):n + 2]]
    return not marks[n].isdigit() or all(b > a for a, b in zip(near, near[1:]) if a is not None and b is not None)


def _same_end(read, mark):
    # A sign stands for the star, for one digit or for the first digit, as in "*5" for "15", and only "^" stands for two digits.
    return mark != '0' and len(mark) <= 2 and (read[1:] == mark[1:] or read == '^')


def _sign_mark(words, k, signs, near=(), plural=False):
    # Gives (text before, sign and last digit, text after, if it is sure) of a word with a sign at its end.
    m = SIGN_MARK.fullmatch(words[k].text)
    if not m or m[2][0] not in signs:
        return None
    texts = [*near, *(w.text for w in words[:k + 1])]
    # The sign can be a misread bracket that closes an open one.
    if m[2][0] == '\\' and ' '.join(texts).rfind('(') > ' '.join(texts).rfind(')'):
        return None
    # An opened single quotation mark can have its end here.
    if m[2] in ("'", '’', '‘') and any(re.match(r"[‘‚'’]", t) or '‚' in t for t in texts):
        return None
    sure = m[2] not in ("'", '’', '‘') or not (PRIME_WORD.search(m[1]) or plural and m[1][-1:] in 'sS')
    return m[1], m[2], m[3], sure


def _apart_mark(words, k, beside, named=frozenset()):
    # Gives ('', mark, text after, if it is sure) of a mark apart from its word, but not of a count, a date or a range.
    m = MARK_APART.fullmatch(words[k].text) if k else None
    last, following = words[k - 1].text, words[k + 1].text if k + 1 < len(words) else ''
    if not m or not MARK_BEFORE.search(last) or SHORT_WORD.fullmatch(last) or re.match(r'\W*\d|[%°*†‡§]', following) or SHORT_WORD.fullmatch(following) and following.endswith('.'):
        return None
    if m[1].isdigit():
        start = ' '.join(w.text for w in words[:k])
        # A number that opens a sentence or a list item is no mark, and a mark in brackets has its bracket after it.
        if start.count('(') > start.count(')') or last.endswith(('.', ':', ';', ',')) and following[:1].islower():
            return None
        # The word before a date or the word after a count has a number at other places of the book too.
        if beside[_plain(last), 'before'] > 1 or not m[2] and beside[_plain(following), 'after'] > 1:
            return None
        # A number that stands on the line is a date or a count, but some layers give all words of a line one box.
        shapes = {w.box[1::2] for w in words if w.box}
        if last[-1:].isalpha() and len(shapes) > 1 and not _raised(words[k], words):
            return '', m[1], m[2], False
        # Without the places, a small number after a word in small letters is a count, unless the note names the word.
        if len(shapes) <= 1 and len(m[1]) == 1 and last.islower() and last[-1:].isalpha() and _plain(last)[:3] not in named:
            return '', m[1], m[2], False
    return '', m[1], m[2], True


def _in_turn(number, marks, k):
    # Tells if the number is next to the number of the note before or after the place k.
    return k > 0 and marks[k - 1].isdigit() and number == int(marks[k - 1]) + 1 or k + 1 < len(marks) and marks[k + 1].isdigit() and number == int(marks[k + 1]) - 1


def _one_digit_off(a, b):
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


def _misread_refs(book, lines, text, refs, notes):
    # OCR misreads a digit of a small raised number, as in "18" for "28", and the note at the page foot has the right one.
    lost, every = collections.defaultdict(list), collections.defaultdict(list)
    for b in book.blocks:
        found = notes.get(id(b), ())
        pages = [b.lines[0][0]] + [b.lines[n][0] for n, _, _ in _inner_cuts(b, lines, found[0][0])] if found else []
        for k, ((mark, name), page) in enumerate(zip(found, pages)):
            every[page].append(mark)
            if name is None and mark.isdigit() and len(mark) > 1:
                lost[page].append((b, k, mark, len(every[page]) - 1))
    for number, items in lost.items():
        marks = [(w, m) for words in text.get(number, ()) for w in words if id(w) not in refs and (m := NOTE_MARK.fullmatch(w.text)) and not m[1][-1].isupper() and not SHORT_WORD.fullmatch(m[1])]
        for b, k, mark, at in items:
            like = [(w, m) for w, m in marks if _one_digit_off(m[2], mark)]
            # Only one number on the page can be the misread one, and it must not be like another lost note.
            if len(like) != 1 or sum(_one_digit_off(like[0][1][2], other) for _, _, other, _ in items) != 1:
                continue
            w, m = like[0]
            # The number of the note can be the misread one, and then the number in the text has its place in the order.
            if _in_turn(int(m[2]), every[number], at) and not _in_turn(int(mark), every[number], at):
                continue
            name = f'note_{number}_{len(refs) + 1}'
            refs[id(w)] = (m[1], mark, m[3], name)
            notes[id(b)][k] = (mark, name)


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

def _raised_mark(word):
    # Gives (text before, raised letters, text after) of a word with one raised run at its end, before its end marks.
    if not _scripted(word):
        return None
    m = re.fullmatch(r'( *[^^]*?)(\^+)( *)', word.script)
    if not m or not m.group(1) or not re.fullmatch(r'[^\w]*', word.text[m.end(2):]):
        return None
    return word.text[:m.end(1)], word.text[m.start(2):m.end(2)], word.text[m.end(2):]


def _note_ref(paragraphs, mark, used, titles=frozenset()):
    quoted = None
    for words in paragraphs:
        for k, w in enumerate(words):
            if id(w) in used:
                continue
            raised = _raised_mark(w)
            # The text layer shows a raised mark after any sign, as in "γ + 1.1", so its place decides.
            if raised and raised[1] == mark:
                return w, raised
            glued = NOTE_MARK.fullmatch(w.text)
            # A capital before a digit is a name such as "CO2" or "B12", but a lower-case letter or a mark is a note.
            capital = glued and glued.group(1)[-1].isupper()
            # A long word of a title in capitals is no such name.
            if capital and id(w) in titles and re.search(r'[^\W\d_]{4}$', glued.group(1)) and k == len(words) - 1:
                capital = False
            if glued and glued.group(2) == mark and (not capital or not mark.isdigit()):
                return w, (glued.group(1), mark, glued.group(3))
            if w.text == mark and k and re.search(r'[^\W\d_]', words[k - 1].text) and (not mark.isdigit() or _raised(w, words)):
                # A number apart from its word can be a date such as "rugsėjo 8", so it must stand above the line.
                return w, ('', mark, '')
            if quoted is None and w.text == mark and k and QUOTE_CLOSED.search(words[k - 1].text):
                # The number after a quoted sentence can be a count, so each surer mark of the page goes first.
                quoted = w, ('', mark, '')
    return quoted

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


def _anchor(number):
    return f'<span id="page_{number}"></span>' if number is not None else ''


def _paragraph(block, lines, refs=None):
    return re.sub(r'</([bi])> <\1>', ' ', ' '.join(_parts(block, lines, refs)))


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
            # The contents can print a title of two lines without the author above it.
            heads.append((k, b, name, {letters_of(' '.join(texts[i:])) for i in range(len(texts))} | {letters_of(t) for t in texts}))
    entries = []
    for k, b in enumerate(book.blocks):
        if b.kind != 'document_index' or not b.lines:
            continue
        key = letters_of(CONTENTS_END.sub('', ' '.join(lines[n][i].text for n, i, *_ in b.lines)))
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


def _mark_scan(out, start, block, scans):
    # A paragraph that also has text layer lines gets no marks, because the repairs must not change the words of the layer.
    if len(out) > start and block.lines and all(line[0] in scans for line in block.lines):
        out[start] = SCAN_START + out[start]
        out[-1] += SCAN_END


def write_html(book):
    # Writes the blocks of the book model as the body of the HTML book.
    lines = book.lines_by_page()
    pictures = {page.number: page.pictures for page in book.pages}
    out = []
    in_list = False
    refs, notes = _note_links(book, lines)
    links, targets = _contents_links(book, lines)
    scans = {page.number for page in book.pages if page.scanned}
    for b in book.blocks:
        start = len(out)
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
            # Only a split word joins without a space, because a title can come from a paragraph or a verse with other joins.
            parts = []
            for number, i, join, anchor in b.lines:
                _add_part(parts, _styled(lines[number][i].words, lines[number][i].text.strip(), refs), join if parts and join in ('glue', 'hyphen') else 'space', anchor)
            text = ' '.join(parts)
            # Only a chapter starts a new file and a contents entry, so a subtitle is an h3 without the chapter class.
            if b.level == 1 and b.page_break:
                out.append(f'<h2 class="chapter"{page_id}>{text}</h2>')
            else:
                # calibre breaks the page before each h2, so a chapter title without a break is an h3 that the contents put on the first level.
                title = ' class="ocr-title"' if b.level == 1 else ' class="chapter"' if b.in_part and b.page_break else ''
                out.append(f'<h3{title}{page_id}>{text}</h3>')
        elif b.kind in ('picture', 'table'):
            raw = _picture(pictures[b.picture[0]][b.picture[1]])
            out.append(re.sub(r'^<(p|span)', lambda m: '<' + m.group(1) + page_id, raw, count=1))
        elif b.kind == 'document_index' and id(b) in links:
            out.append(f'<p{page_id}><a href="#{links[id(b)]}">{_paragraph(b, lines, refs)}</a></p>')
        elif b.kind == 'footnote':
            out.append(f'<p{page_id} class="ocr-footnote" style="font-size:0.8em">{_footnote(b, lines, notes.get(id(b)))}</p>')
        elif b.kind == 'inset':
            out.append(f'<p{page_id} class="ocr-inset" style="{INSET_STYLE}">{_paragraph(b, lines, refs)}</p>')
        else:
            # calibre breaks the page before each block of the class "chapter", and the contents give its first words.
            attrs = (f' class="chapter" style="{CHAPTER_STYLE}"' if b.chapter else f' class="verse" style="{VERSE_STYLE}"' if b.kind == 'verse'
                     else ' style="text-align:center"' if b.align == 'center' else f' class="ocr-gap" style="{GAP_STYLE}"' if b.gap else '')
            if b.scene:
                out.append('<hr class="ocr-scene"/>')
            out.append(f'<p{page_id}{attrs}>{_paragraph(b, lines, refs)}</p>')
        _mark_scan(out, start, b, scans)
    if in_list:
        out.append('</ol>')
    return '\n'.join(out)


def plain(book, title):
    # One paragraph per text line, for a book whose own HTML failed, so that the OCR text stays in the book.
    body = []
    for page in book.pages:
        texts = [html.escape(ln.text) for ln in page.lines if ln.role in ('text', 'caption', 'inset') and ln.text.strip()]
        body.append(f'<span id="page_{page.number}"></span>' + ''.join(f'\n<p>{t}</p>' for t in texts))
    return html_document(title, '\n'.join(body))


def html_document(title, body):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml">\n<head>\n'
            f'<title>{html.escape(title)}</title>\n<meta content="PDF OCR own HTML" name="generator"/>\n</head>\n<body>\n'
            f'{body}\n</body>\n</html>\n')
