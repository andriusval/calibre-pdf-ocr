# Repairs OCR words with the text layer of the PDF: a small, safe rule that works for the output of any OCR engine.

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
WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)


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


def text_layer_words(pdf_path):
    # pdftotext also gives invisible text, which is the usual form of an OCR text layer.
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT, popen
    with tempfile.TemporaryDirectory() as tdir:
        # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
        shutil.copyfile(pdf_path, os.path.join(tdir, 'src.pdf'))
        p = popen([PDFTOTEXT, '-q', '-enc', 'UTF-8', 'src.pdf', 'layer.txt'], cwd=tdir,
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        if p.wait() != 0:
            return []
        with open(os.path.join(tdir, 'layer.txt'), encoding='utf-8', errors='replace') as f:
            text = f.read()
    # A word split at a line end is one word in the OCR text after the reflow.
    text = re.sub(r'(\w)[­-]\s*\n\s*(\w)', r'\1\2', text.replace('­\n', ''))
    return WORD_RE.findall(text)


def repair_html(index, pdf_path, lang_code, log):
    # A text layer word replaces an OCR word only if the dictionary knows only the text layer word and they are close.
    try:
        layer = text_layer_words(pdf_path)
        if len(layer) < MIN_LAYER_WORDS:
            return
        with open(index, encoding='utf-8') as f:
            parts = re.split(r'(<[^>]*>)', f.read())
        places = [(i, m) for i, part in enumerate(parts) if not part.startswith('<') for m in WORD_RE.finditer(part)]
        ocr = [m.group(0) for _, m in places]
        from calibre_plugins.pdf_ocr.spellfix import SpellFixer, find_dictionary
        d = find_dictionary(lang_code, ocr, log)
        if d is None:
            log.info('PDF OCR: no spelling dictionary, so the text layer does not repair OCR words')
            return
        fixer = SpellFixer(d, log)
        known = {}

        def recognized(word):
            if word not in known:
                known[word] = fixer.recognized(word)
            return known[word]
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
        if not repairs:
            log.info('PDF OCR: the text layer repaired no OCR words')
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
        with open(index, 'w', encoding='utf-8') as f:
            f.write(''.join(parts))
    except Exception as e:
        # A failed comparison must not cost the OCR text of the book.
        log.warn(f'PDF OCR: the text layer comparison failed, so the OCR words stay: {e}')
        return
    from calibre_plugins.pdf_ocr import report
    report.note('text layer repairs', f'{len(repairs)} OCR words')
    log.info(f'PDF OCR: the text layer repaired {len(repairs)} OCR words, for example '
             + ', '.join(f'{ocr[n]} → {w}' for n, w in list(repairs.items())[:5]))
