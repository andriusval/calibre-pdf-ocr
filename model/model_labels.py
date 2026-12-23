# The order of the chapter numbers and the chapter labels, which repairs the figures that OCR read as letters.

import collections
import re
from calibre_plugins.pdf_ocr.model.model_furniture import number_rows

# A chapter number of one to three figures or letters that look like figures, with a full stop or a dash.
NUMBER_HEAD = re.compile(r'([0-9ilIjoO]{1,3})([.\-–])')
NUMBER_SHAPES = str.maketrans('ilIoO', '11100')
# The order of the chapter numbers needs this many numbers read as figures.
NUMBER_HEADS = 3
# A chapter label is a roman number alone, or a number with the word for a chapter, but not a page number.
CHAPTER_LABEL = re.compile(r'\W*(?:[IVX]{1,6}|(?:\d{1,3}|[IVX]{1,6})\.?\s+(?:skyrius|dalis|knyga|chapter|part|book|kapitel|teil|chapitre|partie))\W*', re.I)
# English and other languages put the label word before the chapter number.
LABEL_FIRST = re.compile(r'\W*(?:chapter|part|book|kapitel|teil|chapitre|partie)\s+(?:\d{1,3}|[IVXLC]{1,6})\b', re.I)
# A label of the book has a short number, perhaps with an ending, and one word after it.
LABEL_WORD = re.compile(r'(\W*?)([\dIVXLOilS$]{1,5}|[I1l$]\s[\dIOilS$]{1,2})((?:[.-]\s?[^\W\d_]{0,3})?\.?)\s+([^\W\d_]{3,})\W*')
# This step is larger than the numbers that OCR can lose between two labels.
UNREAD_STEP = 100
LABEL_SHAPES = str.maketrans('ilIoOS$', '1110055', ' ')
LABEL_PAGES = 3


def label_word(text):
    # Gives the word of a chapter label such as "3-IA SAVAITĖ"; OCR can read its old-style figures as letters.
    m = LABEL_WORD.fullmatch(text.strip())
    return m.group(4).lower() if m else None


def label_words(pages):
    # A word with a number at the top of many pages is the chapter label of this book, in any language.
    found, seen = collections.Counter(), set()
    for page, lines, _ in pages:
        if lines and page.number not in seen:
            found[label_word(lines[0].text)] += 1
        seen.add(page.number)
    return frozenset(w for w, n in found.items() if w and n >= LABEL_PAGES)


def number_order(book):
    # Old-style figures of chapter numbers can read as letters, so the order of the chapters gives the number.
    lines = book.lines_by_page()
    found = []
    for b in book.blocks:
        if b.kind != 'section_header' or b.level != 1 or not b.lines:
            continue
        n, i = b.lines[0][:2]
        ln = lines[n][i]
        m = ln.words and NUMBER_HEAD.fullmatch(ln.words[0].text)
        if m and len(ln.words) > 1:
            found.append([ln, m.group(1), m.group(2)])
    numbers = [int(t) for _, t, _ in found if t.isdigit()]
    if len(numbers) < NUMBER_HEADS:
        return 0
    seps = collections.Counter(s for _, t, s in found if t.isdigit())
    main = seps.most_common(1)[0][0]
    values = [int(t) if t.isdigit() else None for _, t, _ in found]
    changed = 0
    for k, (ln, token, sep) in enumerate(found):
        value = values[k]
        if value is None:
            before = next((v for v in reversed(values[:k]) if v is not None), None)
            after = next((v for v in values[k + 1:] if v is not None), None)
            guess = token.translate(NUMBER_SHAPES)
            guess = int(guess) if guess.isdigit() else None
            if before is not None and after is not None and after - before == 2:
                value = before + 1
            elif guess is not None and (before is None or guess == before + 1) and (after is None or guess < after):
                value = guess
            if value is None:
                continue
            values[k] = value
        if str(value) != token or sep != main:
            ln.words[0].text = f'{value}{main}'
            ln.text = ' '.join(w.text for w in ln.words)
            changed += 1
    return changed


def label_order(book, labels):
    # The numbers of the labels go up by one, so the order shows which old-style figures OCR read as letters, as in "$I-A" for "51-A".
    lines, words = book.lines_by_page(), collections.defaultdict(list)
    for b in book.blocks:
        if b.kind == 'section_header' and b.lines:
            n, i = b.lines[0][:2]
            ln = lines[n][i]
            if ln.words and label_word(ln.text) in labels:
                # Parts and chapters have their own numbers, so each label word has its own order.
                words[label_word(ln.text)].append((n, ln, LABEL_WORD.fullmatch(ln.text.strip())))
    return sum(_order_labels(found) for found in words.values())


def _order_labels(found):
    # Labels with Roman numbers have no figures, and their letters stay.
    if sum(any(c.isdigit() for c in m.group(2)) for _, _, m in found) * 2 < len(found):
        return 0
    values = [m.group(2).translate(LABEL_SHAPES) for _, _, m in found]
    # A number that falls from label to label joins no row, so a label that nobody can read takes its number only from its neighbours.
    values = [int(v) if v.isdigit() and int(v) else -UNREAD_STEP * (k + 1) for k, v in enumerate(values)]
    numbers = {}
    for row in number_rows([(v, n, ln) for v, (n, ln, _) in zip(values, found)]):
        numbers.update((k, values[k]) for k in row)
        for a, b in zip(row, row[1:]):
            # Labels between two sure numbers get theirs only when no label is lost there.
            if b - a == values[b] - values[a]:
                numbers.update((k, values[a] + k - a) for k in range(a + 1, b))
    changed = 0
    for k, number in numbers.items():
        _, ln, m = found[k]
        place = next((j for j, w in enumerate(ln.words) if m.group(4) in w.text), 0)
        if m.group(2) == str(number) or not place:
            continue
        # A Roman number can stand before the first figure of another part, so a label without figures needs both neighbours.
        beside = [numbers.get(j) == number + j - k for j in (k - 1, k + 1) if 0 <= j < len(found)]
        if not any(c.isdigit() for c in m.group(2)) and not all(beside):
            continue
        # A space inside the number, as in "I 3-A", makes two words, so the first word takes the whole number.
        ln.words[0].text = f'{m.group(1)}{number}{"".join(m.group(3).split())}'
        ln.words[1:place] = []
        ln.text = ' '.join(w.text for w in ln.words)
        changed += 1
    return changed
