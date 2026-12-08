# Repairs OCR words after any OCR engine: small repairs from the text layer, and words that OCR merged.

import collections
import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

# A test on 65 book pages with EPUB text and on a full book allowed only small repairs; larger ones changed names.
MAX_EDITS = 2
MAX_LENGTH_CHANGE = 1
# A short OCR word, such as a list mark or an abbreviation, is too often a correct word that the dictionary does not know.
MIN_WORD_LENGTH = 3
# A PDF with fewer text layer words than this gives no useful comparison.
MIN_LAYER_WORDS = 50
# A merged word splits only if the book has its two words as a pair this often, as in "Ar jis" for "Arjis".
MIN_PAIR_COUNT = 2
WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)
LETTERS_RE = re.compile(r'[^\W\d_]+', re.UNICODE)


def fold(word):
    # Lower-case letters without marks, so that "pratare" and "pratarė" align as the same word.
    return ''.join(unicodedata.normalize('NFD', c.lower())[0] for c in word)


def opcodes(a, b):
    # Like difflib's get_opcodes, but words found once in each text anchor the match, so a whole book takes seconds.
    import bisect
    ca, cb = collections.Counter(a), collections.Counter(b)
    where = {w: j for j, w in enumerate(b) if cb[w] == 1}
    pairs = [(i, where[w]) for i, w in enumerate(a) if ca[w] == 1 and w in where]
    # The longest chain of anchors in the same order in both texts, as in patience diff.
    tails, links, prev = [], [], [-1] * len(pairs)
    for k, (_, j) in enumerate(pairs):
        n = bisect.bisect_left(tails, j)
        if n == len(tails):
            tails.append(j)
            links.append(k)
        else:
            tails[n], links[n] = j, k
        prev[k] = links[n - 1] if n else -1
    chain, k = [], links[-1] if links else -1
    while k >= 0:
        chain.append(pairs[k])
        k = prev[k]
    out, i0, j0 = [], 0, 0
    for i1, j1 in list(reversed(chain)) + [(len(a), len(b))]:
        # Only the short stretch between two anchors needs the slower full match.
        quick = (i1 - i0) * (j1 - j0) > MAX_EXACT_STRETCH
        for op, x1, x2, y1, y2 in difflib.SequenceMatcher(None, a[i0:i1], b[j0:j1], autojunk=quick).get_opcodes():
            out.append((op, i0 + x1, i0 + x2, j0 + y1, j0 + y2))
        if i1 < len(a):
            out.append(('equal', i1, i1 + 1, j1, j1 + 1))
        i0, j0 = i1 + 1, j1 + 1
    return out


def edits(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def wait(p, timeout):
    # A damaged PDF can make a tool hang, so it stops after timeout and counts as failed.
    try:
        return p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        return -1


_layer_cache = {}


def text_layer(pdf_path):
    # The word repairs and the quality check both need the text layer, so it is read once for each PDF.
    st = os.stat(pdf_path)
    key = (os.path.abspath(pdf_path), st.st_size, st.st_mtime_ns)
    if key not in _layer_cache:
        _layer_cache.clear()
        _layer_cache[key] = read_text_layer(pdf_path)
    return _layer_cache[key]


def read_text_layer(pdf_path):
    # pdftotext also gives invisible text, which is the usual form of an OCR text layer.
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT, popen
    with tempfile.TemporaryDirectory() as tdir:
        # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
        shutil.copyfile(pdf_path, os.path.join(tdir, 'src.pdf'))
        p = popen([PDFTOTEXT, '-q', '-enc', 'UTF-8', 'src.pdf', 'layer.txt'], cwd=tdir,
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        from calibre_plugins.pdf_ocr.engines.tesseract.common import TOOL_TIMEOUT
        if wait(p, TOOL_TIMEOUT) != 0:
            return ''
        with open(os.path.join(tdir, 'layer.txt'), encoding='utf-8', errors='replace') as f:
            text = f.read()
    # Some PDFs give a letter and its mark as two characters, which a word pattern takes as two words.
    text = re.sub('­\\s*\n\\s*', '', unicodedata.normalize('NFC', text))
    # The reflowed OCR text joins a word split at a line end, so the text layer must too; a capital starts a compound name.
    return re.sub(r'([^\W\d_])-\s*\n\s*([^\W\d_])',
                  lambda m: m.group(0) if m.group(2).isupper() else m.group(1) + m.group(2), text)


def body_parts(html):
    # Returns the parts of the HTML and the indexes of the text parts in the body, outside entities.
    parts = re.split(r'(<[^>]*>|&[#\w]+;)', html)
    start = next((i for i, p in enumerate(parts) if re.match(r'<body\b', p, re.I)), -1)
    end = next((i for i, p in enumerate(parts) if re.match(r'</body\b', p, re.I)), len(parts))
    return parts, [i for i in range(start + 1, end) if parts[i] and not parts[i].startswith(('<', '&'))]


def layer_repairs(ocr, layer, recognized):
    # A text layer word at the same place replaces an OCR word only if the dictionary knows only the text layer word.
    repairs = {}
    for op, i1, i2, j1, j2 in opcodes([fold(w) for w in ocr], [fold(w) for w in layer]):
        # Only words at the same place count; other splits of the words can be merged words or names.
        if op not in ('equal', 'replace') or i2 - i1 != j2 - j1:
            continue
        for k in range(i2 - i1):
            a, b = ocr[i1 + k], layer[j1 + k]
            # A capital letter can start a name, which the dictionary does not know.
            if (a != b and len(a) >= MIN_WORD_LENGTH and not a[0].isupper() and abs(len(a) - len(b)) <= MAX_LENGTH_CHANGE
                    and edits(a, b) <= MAX_EDITS and not recognized(a) and recognized(b)):
                repairs[i1 + k] = b
    return repairs


def split_repairs(ocr, texts, layer_text, recognized):
    # An unknown word splits into two known words only if the book has them as a pair more often than the merged word.
    def counts(sources):
        pairs, words = collections.Counter(), collections.Counter()
        for text in sources:
            tokens = [t.lower() for t in LETTERS_RE.findall(text)]
            words.update(tokens)
            pairs.update(zip(tokens, tokens[1:]))
        return pairs, words
    ocr_pairs, ocr_words = counts(texts)
    layer_pairs, layer_words = counts([layer_text])
    repairs = {}
    for n, w in enumerate(ocr):
        if len(w) < 4 or '-' in w or recognized(w):
            continue
        low = w.lower()
        splits = []
        for i in range(1, len(w) - 1):
            # The text layer and the OCR text hold the same sentences, so the larger count counts, not the sum.
            pair = max(ocr_pairs[(low[:i], low[i:])], layer_pairs[(low[:i], low[i:])])
            # A name that the book repeats more often than the pair stays one word.
            if pair >= MIN_PAIR_COUNT and pair > ocr_words[low] and recognized(w[:i]) and recognized(w[i:]):
                splits.append((w[:i], w[i:]))
        # A merged word that the text layer has as one word is a real word, such as a name.
        if len(splits) == 1 and not layer_words[low]:
            repairs[n] = ' '.join(splits[0])
    return repairs


# Every comma of every script, such as the Arabic and the ideographic comma, leaves a sentence open.
COMMAS = ''.join(c for c in map(chr, range(sys.maxunicode + 1))
                 if unicodedata.category(c) == 'Po' and 'COMMA' in unicodedata.name(c, ''))
# A hyphen at a line end splits a word; a dash, as at the end of an interrupted line of dialogue, does not.
HYPHENS = '-\u2010'
# These scripts put no spaces between words, so a word pattern finds phrases, not words.
NO_SPACE_SCRIPTS = ('CJK', 'HIRAGANA', 'KATAKANA', 'HALFWIDTH KATAKANA', 'THAI', 'LAO', 'KHMER', 'MYANMAR', 'TIBETAN')
# Many scripts, such as Devanagari, end a word with a vowel sign, which Python's word pattern does not take as a letter.
MARKS = ''.join(c for c in map(chr, range(sys.maxunicode + 1)) if unicodedata.category(c) in ('Mn', 'Mc'))
WORD = r'(?:[^\W\d_]|[' + re.escape(MARKS) + r'])+'
# A paragraph that ends inside a sentence, and the next one that starts with a word, maybe with bold and italic tags between them.
SEPARATOR = '([' + re.escape(HYPHENS + COMMAS) + '])?'
# The empty page anchors of the HTML repairs can stand between the two paragraphs.
PARA_SPLIT_RE = re.compile('(' + WORD + ')\xad?' + SEPARATOR + r'((?:</(?:[bi]|span)>)*)' + SEPARATOR
                           + r'</p>((?:\s*<span id="page_\d+"></span>)*)\s*<p\b([^>]*)>(\s*)((?:<(?:[bi]|span\b[^>]*)>)*)([„“"«]?)(' + WORD + ')',
                           re.UNICODE)
# A dash after a space ends a line inside a sentence too, as before the words that name the speaker after a line of dialogue.
DASH_SPLIT_RE = re.compile(r'(\s[-–—])((?:</(?:[bi]|span)>)*)</p>((?:\s*<span id="page_\d+"></span>)*)\s*<p\b([^>]*)>(\s*)((?:<(?:[bi]|span\b[^>]*)>)*)(' + WORD + ')',
                           re.UNICODE)
# calibre joins a line that ends with a dash after a space, or the next line that starts with a dash, without a space.
SPACED_DASH_RE = re.compile(r'(\s[-–—])((?:<[^>]*>)*)(?=' + WORD + ')', re.UNICODE)
GLUED_DASH_RE = re.compile(r'([.!?…])((?:<[^>]*>)*)([-–—])(?=\s)')
# A stretch between two anchors this large gets difflib's quick heuristic, so that a book without anchors takes seconds.
MAX_EXACT_STRETCH = 2000 * 2000
INNER_HYPHEN_RE = re.compile(r'(?<![\w-])([^\W\d_]+)-([^\W\d_]+)(?![\w-])', re.UNICODE)
# Verse lines, list items and captions are short; a page break splits a long paragraph of prose.
MIN_JOIN_CHARS = 120
SAMPLE_LETTERS = 20000


def open_end(text):
    # A paragraph that ends with a letter, a mark, a comma or a hyphen did not end its sentence.
    text = text.rstrip()
    return bool(text) and (unicodedata.category(text[-1])[0] in 'LM' or text[-1] in COMMAS + HYPHENS)


def continues(end, start):
    # A lower-case start continues a sentence; a script without capitals needs a comma or a hyphen at the end instead.
    first = start[:1]
    if first.islower():
        return True
    tail = end.rstrip()[-1:]
    return bool(first and tail) and first.isalpha() and not first.isupper() and tail in COMMAS + HYPHENS


def body_text(html):
    # All checks of the script read the same text: the body without tags and with the entities decoded.
    from html import unescape
    body = re.split(r'<body\b[^>]*>', html, maxsplit=1)[-1]
    return unescape(re.sub(r'<[^>]*>', ' ', body))


def script_traits(text):
    # Names keep their text only by a capital letter, and word repairs need spaces, so both depend on the script.
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True, True
    # Letters from the whole book, so that a long foreign preface does not decide for the book.
    letters = letters[::max(1, len(letters) // SAMPLE_LETTERS)]
    # Georgian has only lower-case letters in its text, so a script counts as cased only with some capitals.
    cased = (sum(c.isupper() or c.islower() for c in letters) >= 0.5 * len(letters)
             and sum(c.isupper() for c in letters) >= 0.01 * len(letters))
    unspaced = sum(unicodedata.name(c, '').startswith(NO_SPACE_SCRIPTS) for c in letters)
    return cased, unspaced < 0.3 * len(letters)


def _words(text, last):
    # The same words as the joined lines of the page layout, from the text without tags and entities.
    from html import unescape
    words = re.findall(r'[^\W\d_]+', unescape(re.sub(r'<[^>]*>', ' ', text)).lower())
    return tuple(words[-2:] if last else words[:2])


def _space_dashes(body):
    # The repair skips the inside of tags, so that no attribute value gets a space.
    def outside(sub):
        return lambda m: m.group(0) if m.string.rfind('<', 0, m.start()) > m.string.rfind('>', 0, m.start()) else sub(m)
    body = SPACED_DASH_RE.sub(outside(lambda m: f'{m.group(1)} {m.group(2)}'), body)
    return GLUED_DASH_RE.sub(outside(lambda m: f'{m.group(1)}{m.group(2)} {m.group(3)}'), body)


def join_splits(html, recognized, inner_hyphens=True, joined=frozenset(), verse=frozenset(), soft=frozenset()):
    # calibre's reflow can end a paragraph inside a sentence, often at a page break, and keep the hyphen of a split word.
    counts = {'paragraphs': 0, 'hyphens': 0}
    plain = re.sub(r'<[^>]*>', ' ', html)
    words = collections.Counter(w.lower() for w in LETTERS_RE.findall(plain))
    hyphenated = collections.Counter(m.group(0).lower() for m in INNER_HYPHEN_RE.finditer(plain))

    def joins(a, b):
        # The rule of calibre's dehyphenator: the document or the dictionary must know the joined word.
        if hyphenated[f'{a}-{b}'.lower()] > 1 and hyphenated[f'{a}-{b}'.lower()] >= words[(a + b).lower()]:
            # The book writes the word with the hyphen at least as often, so it is a compound such as e-mail.
            return False
        return words[(a + b).lower()] > 0 or recognized(a + b)

    def para(m):
        a, sep, close, after, spans, attrs, space, opened, quote, b = m.groups()
        # A styled word keeps a comma after it outside its tags, as in <i>word</i>, but a hyphen stays inside them.
        if (sep and after) or (after and after in HYPHENS):
            return m.group(0)
        mark = sep or after or ''
        # A join removes the link target of the second paragraph, so only a page anchor of calibre can move, into an empty span.
        targets = re.findall(r'\b(id|name)\s*=\s*"([^"]*)"', attrs)
        if not continues(a + mark, b) or (targets and not (len(targets) == 1 and re.fullmatch(r'page_\d+', targets[0][1]) and targets[0][0] == 'id')):
            return m.group(0)
        anchors = re.findall(r'page_\d+', spans or '') + [t[1] for t in targets]
        anchor = ''.join(f'<span id="{n}"></span>' for n in anchors)
        start = m.string.rfind('<p', 0, m.start())
        # The page layout shows a paragraph that goes on, so a short first part, such as a line of dialogue, joins too.
        rest = m.string[m.start(9):m.start(9) + 200].split('</p>', 1)[0]
        pair = (_words(m.string[start:m.end(1)], True), _words(rest, False))
        # Verse lines stay apart, also when a line ends inside a sentence.
        if pair in verse:
            return m.group(0)
        sure = pair in joined
        glue = m.string[m.end(1)] == '\xad' or (pair in soft and not mark)
        if glue:
            # A soft hyphen of the text layer split this word, and calibre removes it later or removed it.
            if mark or quote or not (pair in soft or joins(a, b)):
                return m.group(0)
            sure = True
        # A quote can open a new paragraph, so only the page layout joins a paragraph that starts with one.
        if quote and not sure:
            return m.group(0)
        if not sure and not (mark and mark in HYPHENS) and len(re.sub(r'<[^>]*>', '', m.string[start:m.end(1)])) < MIN_JOIN_CHARS:
            return m.group(0)
        counts['paragraphs'] += 1
        same = not after and re.findall(r'</(\w+)>', close) == re.findall(r'<(\w+)[^>]*>', opened)[::-1]
        if same and 'span' in close:
            # calibre puts each line into a span, and a span of the same class goes on, so the joined word is one text.
            last = re.findall(r'<span\b[^>]*>', m.string[start:m.start()])
            same = opened.count('<span') == 1 and bool(last) and last[-1] in opened
        if same:
            # The same style goes on in the next paragraph, so the joined text keeps one tag.
            close = opened = ''
        # The anchor goes after the joined word, because the later repairs read each text between two tags as separate words.
        if glue:
            return f'{a}{close}{opened}{b}{anchor}'
        if mark and mark in HYPHENS:
            return f'{a}{close}{opened}{quote}{b}{anchor}' if joins(a, b) and not quote else f'{a}-{close}{opened}{quote}{b}{anchor}'
        return f'{a}{sep or ""}{close}{after or ""} {anchor}{opened}{quote}{b}'

    def inner(m):
        a, b = m.groups()
        # Two words that the dictionary knows can be a compound, so their hyphen stays.
        if not b[0].islower() or not joins(a, b) or (recognized(a) and recognized(b)):
            return m.group(0)
        counts['hyphens'] += 1
        return a + b
    parts = re.split(r'(<body\b[^>]*>)', html, maxsplit=1)
    body = parts[-1]
    # A match takes the first word of the next paragraph, so a chain of splits needs more than one pass.
    for _ in range(5):
        result = PARA_SPLIT_RE.sub(para, body)
        if result == body:
            break
        body = result
    def dash(m):
        mark, close, spans, attrs, space, opened, b = m.groups()
        targets = re.findall(r'\b(id|name)\s*=\s*"([^"]*)"', attrs)
        if not b[:1].islower() or any(t[0] != 'id' or not re.fullmatch(r'page_\d+', t[1]) for t in targets):
            return m.group(0)
        start = m.string.rfind('<p', 0, m.start())
        rest = m.string[m.start(7):m.start(7) + 200].split('</p>', 1)[0]
        # Only the page layout tells a dash inside a sentence from a dash at the end of a verse line.
        if (_words(m.string[start:m.start()], True), _words(rest, False)) not in joined:
            return m.group(0)
        counts['paragraphs'] += 1
        anchor = ''.join(f'<span id="{n}"></span>' for n in re.findall(r'page_\d+', spans or '') + [t[1] for t in targets])
        return f'{mark}{close} {anchor}{opened}{b}'
    if joined:
        body = DASH_SPLIT_RE.sub(dash, body)
    body = _space_dashes(body)
    if not inner_hyphens:
        return ''.join(parts[:-1]) + body, counts
    # Only text between tags changes, so that no attribute value loses a hyphen.
    body = ''.join(p if p.startswith('<') else INNER_HYPHEN_RE.sub(inner, p) for p in re.split(r'(<[^>]*>)', body))
    return ''.join(parts[:-1]) + body, counts


# Each verse pair can match only near the last match, so that the same words elsewhere in the book get no line break.
VERSE_WINDOW = 20


def _text_words(piece, offset):
    # Returns (word, start, end) with the places in the HTML source; an entity counts as its character, as in the text of the book.
    from html import unescape
    chars, places = [], []
    for m in re.finditer(r'&[#\w]+;|[^&]+|&', piece):
        value = m.group(0)
        if len(value) > 1 and value[0] == '&':
            char = unescape(value)
            chars.append(char if len(char) == 1 else ' ')
            places.append((offset + m.start(), offset + m.end()))
        else:
            chars.extend(value)
            places.extend((offset + m.start() + n, offset + m.start() + n + 1) for n in range(len(value)))
    text = ''.join(chars)
    return [(w.group(0).lower(), places[w.start()][0], places[w.end() - 1][1]) for w in re.finditer(r'[^\W\d_]+', text)]


def split_verse(index, verse, log):
    # calibre makes one paragraph of long lines of verse, so a line break goes back between two lines of a verse page.
    if not verse:
        return 0
    from html import unescape
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        parts = re.split(r'(<body\b[^>]*>)', html, maxsplit=1)
        body = parts[-1]
        # None marks the end of a block, because a line break cannot go there.
        tokens = []
        for m in re.finditer(r'<[^>]*>|[^<]+', body):
            piece = m.group(0)
            if piece.startswith('<'):
                if re.match(r'</?(p|div|h\d|li|td|th|table|br)\b', piece):
                    tokens.append(None)
                continue
            tokens += _text_words(piece, m.start())
        places, at = [], 0
        for i in range(len(tokens) - 1):
            if at >= len(verse):
                break
            if tokens[i] is None or tokens[i + 1] is None:
                continue
            ends = [(tokens[i][0],)] + ([(tokens[i - 1][0], tokens[i][0])] if i and tokens[i - 1] else [])
            starts = [(tokens[i + 1][0],)] + ([(tokens[i + 1][0], tokens[i + 2][0])] if i + 2 < len(tokens) and tokens[i + 2] else [])
            found = next((k for k in range(at, min(len(verse), at + VERSE_WINDOW)) if verse[k][0] in ends and verse[k][1] in starts), None)
            if found is None:
                continue
            at = found + 1
            gap, inside, place = body[tokens[i][2]:tokens[i + 1][1]], False, 0
            for n, c in enumerate(gap):
                inside = True if c == '<' else False if c == '>' else inside
                # The break goes before the first space outside a tag, so that the marks after the word stay on its line.
                entity = re.match(r'&[#\w]+;', gap[n:]) if c == '&' else None
                if not inside and (c.isspace() or (entity and unescape(entity.group(0)).isspace())):
                    place = n
                    break
            places.append(tokens[i][2] + place)
        for start in reversed(places):
            # The space stays, so that the text of the book keeps the two words apart.
            body = body[:start] + '<br/>' + body[start:]
        if places:
            write(index, ''.join(parts[:-1]) + body)
        log.info(f'PDF OCR: {len(places)} line breaks put back between verse lines')
        return len(places)
    except Exception as e:
        # The verse stays as calibre gave it when the repair fails.
        log.warn(f'PDF OCR: the verse line repair failed: {e}')
        return 0


def write(index, text):
    # A write to a temporary file keeps the old book if the disk is full.
    tmp = index + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, index)


def _recognizer(fixer):
    # A book asks for the same words many times, and each dictionary lookup is slow.
    known = {}

    def recognized(word):
        if word not in known:
            known[word] = fixer.recognized(word)
        return known[word]
    return recognized


def _join_only(index, html, recognized, log, joined=frozenset(), verse=frozenset(), soft=frozenset()):
    # Without a dictionary, only the words of the book decide if a hyphen at a paragraph end goes, and a hyphen inside a line stays.
    html, joins = join_splits(html, recognized or (lambda word: False), inner_hyphens=recognized is not None, joined=joined, verse=verse, soft=soft)
    if any(joins.values()):
        write(index, html)
    from calibre_plugins.pdf_ocr import report
    report.note('OCR word repairs', f"{joins['paragraphs']} paragraphs joined inside a sentence, {joins['hyphens']} hyphens removed")
    log.info(f"PDF OCR: {joins['paragraphs']} paragraphs joined inside a sentence, {joins['hyphens']} hyphens removed")
    return joins


def join_paragraphs(index, lang_code, log, download=False, joined=frozenset(), verse=frozenset(), soft=frozenset()):
    # The text layer of an OCR program has the same page breaks inside sentences as an OCR book, so the same joins apply.
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        if not script_traits(body_text(html))[1]:
            return False, None
        from calibre_plugins.pdf_ocr.repair.spelling import SpellFixer, find_dictionary
        # The joins download the dictionary first, so that a hyphen at a page break can go on the first conversion.
        d = find_dictionary(lang_code, WORD_RE.findall(re.sub(r'<[^>]*>', ' ', html)), log, download)
        _join_only(index, html, _recognizer(SpellFixer(d, log)) if d is not None else None, log, joined, verse, soft)
        return True, d
    except Exception as e:
        # The book keeps the paragraphs of calibre when the join fails.
        log.warn(f'PDF OCR: the paragraph join failed, so the paragraphs stay as calibre gave them: {e}')
        return False, None


def repair_html(index, pdf_path, lang_code, log, download=False, joined=frozenset(), verse=frozenset(), join_paragraphs=True):
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        cased, spaced = script_traits(body_text(html))
        if not spaced:
            log.info('PDF OCR: the script puts no spaces between words, so the plugin does not repair OCR words')
            return
        from calibre_plugins.pdf_ocr.repair.spelling import SpellFixer, find_dictionary
        # A download that failed leaves no dictionary, and then these repairs only join the paragraphs.
        d = find_dictionary(lang_code, WORD_RE.findall(re.sub(r'<[^>]*>', ' ', html)), log, download)
        if d is None:
            log.info('PDF OCR: no spelling dictionary' + ('' if download else ' installed') + ', so the plugin only joins split paragraphs')
            if join_paragraphs:
                _join_only(index, html, None, log, joined, verse)
            return
        recognized = _recognizer(SpellFixer(d, log))
        # The book model already made the paragraphs and joined the split words, so its route skips these joins.
        html, joins = join_splits(html, recognized, joined=joined, verse=verse) if join_paragraphs else (html, {'paragraphs': 0, 'hyphens': 0})
        parts, texts = body_parts(html)
        places = [(i, m) for i in texts for m in WORD_RE.finditer(parts[i])]
        ocr = [m.group(0) for _, m in places]
        layer_text = text_layer(pdf_path)
        layer = WORD_RE.findall(layer_text)
        # Without capital letters, nothing marks a name, so the repairs that can change a name do not run.
        from_layer = layer_repairs(ocr, layer, recognized) if cased and len(layer) >= MIN_LAYER_WORDS else {}
        merged = split_repairs(ocr, [parts[i] for i in texts], layer_text, recognized) if cased else {}
        if not cased:
            log.info('PDF OCR: the script has no capital letters, so the text layer repairs and word splits do not run')
        repairs = {**merged, **from_layer}
        if not repairs and not any(joins.values()):
            log.info('PDF OCR: no OCR words to repair')
            return
        by_part = {}
        for n, new in repairs.items():
            i, m = places[n]
            by_part.setdefault(i, []).append((m.start(), m.end(), new))
        for i, items in by_part.items():
            text = parts[i]
            for start, end, new in sorted(items, reverse=True):
                text = text[:start] + new + text[end:]
            parts[i] = text
        write(index, ''.join(parts))
    except Exception as e:
        # A failed comparison must not cost the OCR text of the book.
        log.warn(f'PDF OCR: the repair of OCR words failed, so the OCR words stay: {e}')
        return
    from calibre_plugins.pdf_ocr import report
    report.note('OCR word repairs', f"{len(from_layer)} from the text layer, {len(merged)} merged words split, "
                f"{joins['paragraphs']} paragraphs joined inside a sentence, {joins['hyphens']} hyphens removed")
    # A log goes into public bug reports, so it gives the counts, not words of the book.
    log.info(f"PDF OCR: {joins['paragraphs']} paragraphs joined inside a sentence, {joins['hyphens']} hyphens removed, "
             f"{len(merged)} merged words split, {len(from_layer)} OCR words repaired from the text layer")
