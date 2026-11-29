# Repairs OCR words after any OCR engine: small repairs from the text layer, and words that OCR merged.

import collections
import difflib
import os
import re
import shutil
import subprocess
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


def edits(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def text_layer(pdf_path):
    # pdftotext also gives invisible text, which is the usual form of an OCR text layer.
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT, popen
    with tempfile.TemporaryDirectory() as tdir:
        # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
        shutil.copyfile(pdf_path, os.path.join(tdir, 'src.pdf'))
        p = popen([PDFTOTEXT, '-q', '-enc', 'UTF-8', 'src.pdf', 'layer.txt'], cwd=tdir,
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        if p.wait() != 0:
            return ''
        with open(os.path.join(tdir, 'layer.txt'), encoding='utf-8', errors='replace') as f:
            text = f.read()
    # Only a soft hyphen surely marks a break inside a word; a hard hyphen can be part of a compound.
    return re.sub('­\\s*\n\\s*', '', text)


def body_parts(html):
    # Returns the parts of the HTML and the indexes of the text parts in the body, outside entities.
    parts = re.split(r'(<[^>]*>|&[#\w]+;)', html)
    start = next((i for i, p in enumerate(parts) if re.match(r'<body\b', p, re.I)), -1)
    end = next((i for i, p in enumerate(parts) if re.match(r'</body\b', p, re.I)), len(parts))
    return parts, [i for i in range(start + 1, end) if parts[i] and not parts[i].startswith(('<', '&'))]


def layer_repairs(ocr, layer, recognized):
    # A text layer word at the same place replaces an OCR word only if the dictionary knows only the text layer word.
    repairs = {}
    sm = difflib.SequenceMatcher(None, [fold(w) for w in ocr], [fold(w) for w in layer], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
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
    # An unknown word splits into two known words only if the book has them as a pair, and never the merged form.
    pairs = collections.Counter()
    for text in texts + [layer_text]:
        tokens = [t.lower() for t in LETTERS_RE.findall(text)]
        pairs.update(zip(tokens, tokens[1:]))
    words = collections.Counter(t.lower() for t in LETTERS_RE.findall(layer_text))
    repairs = {}
    for n, w in enumerate(ocr):
        if len(w) < 4 or '-' in w or recognized(w):
            continue
        splits = [(w[:i], w[i:]) for i in range(1, len(w) - 1)
                  if pairs[(w[:i].lower(), w[i:].lower())] >= MIN_PAIR_COUNT and recognized(w[:i]) and recognized(w[i:])]
        # A merged word that the text layer has as one word is a real word, such as a name.
        if len(splits) == 1 and not words[w.lower()]:
            repairs[n] = ' '.join(splits[0])
    return repairs


# A paragraph that ends inside a sentence, and the next paragraph that starts with a lower-case letter.
PARA_SPLIT_RE = re.compile(r'([^\W\d_]+)(-?|,)</p>\s*<p\b[^>]*>(\s*)([^\W\d_]+)', re.UNICODE)
INNER_HYPHEN_RE = re.compile(r'(?<![\w-])([^\W\d_]+)-([^\W\d_]+)(?![\w-])', re.UNICODE)


def join_splits(html, recognized):
    # calibre's reflow can end a paragraph inside a sentence, often at a page break, and keep the hyphen of a split word.
    counts = {'paragraphs': 0, 'hyphens': 0}
    words = set(w.lower() for w in LETTERS_RE.findall(re.sub(r'<[^>]*>', ' ', html)))

    def joins(a, b):
        # The rule of calibre's dehyphenator: the document or the dictionary must know the joined word.
        return (a + b).lower() in words or recognized(a + b)

    def join_words(a, b):
        return a + b if joins(a, b) else f'{a}-{b}'

    def para(m):
        a, sep, space, b = m.groups()
        if not b[0].islower():
            return m.group(0)
        counts['paragraphs'] += 1
        if sep == '-':
            return join_words(a, b)
        return f'{a}{sep} {b}'

    def inner(m):
        a, b = m.groups()
        # Two words that the dictionary knows can be a compound, so their hyphen stays.
        if not b[0].islower() or not joins(a, b) or (recognized(a) and recognized(b)):
            return m.group(0)
        counts['hyphens'] += 1
        return a + b
    parts = re.split(r'(<body\b[^>]*>)', html, maxsplit=1)
    body = PARA_SPLIT_RE.sub(para, parts[-1])
    # Only text between tags changes, so that no attribute value loses a hyphen.
    body = ''.join(p if p.startswith('<') else INNER_HYPHEN_RE.sub(inner, p) for p in re.split(r'(<[^>]*>)', body))
    return ''.join(parts[:-1]) + body, counts


def write(index, text):
    # A write to a temporary file keeps the old book if the disk is full.
    tmp = index + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, index)


def repair_html(index, pdf_path, lang_code, log):
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        from calibre_plugins.pdf_ocr.spellfix import SpellFixer, find_dictionary
        # Only autocorrect downloads a dictionary, so these repairs use an installed one or do nothing.
        d = find_dictionary(lang_code, WORD_RE.findall(re.sub(r'<[^>]*>', ' ', html)), log, download=False)
        if d is None:
            log.info('PDF OCR: no installed spelling dictionary, so the plugin does not repair OCR words')
            return
        fixer = SpellFixer(d, log)
        known = {}

        def recognized(word):
            if word not in known:
                known[word] = fixer.recognized(word)
            return known[word]
        html, joins = join_splits(html, recognized)
        parts, texts = body_parts(html)
        places = [(i, m) for i in texts for m in WORD_RE.finditer(parts[i])]
        ocr = [m.group(0) for _, m in places]
        layer_text = text_layer(pdf_path)
        layer = WORD_RE.findall(layer_text)
        from_layer = layer_repairs(ocr, layer, recognized) if len(layer) >= MIN_LAYER_WORDS else {}
        merged = split_repairs(ocr, [parts[i] for i in texts], layer_text, recognized)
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
    examples = ', '.join(f'{ocr[n]} → {w}' for n, w in list(repairs.items())[:6])
    log.info(f'PDF OCR: {len(from_layer)} OCR words repaired from the text layer, {len(merged)} merged words split, '
             f'for example {examples}')
