# Running heads, page feet and printed page numbers, which do not go into the text of the book.

import collections
import re
from calibre_plugins.pdf_ocr.engines.tesseract.common import BODY_MIN, MIN_PAGE_LINES, _median, _word_line

# A running head is short, and a book has it on many pages.
HEAD_MAX_WORDS = 10
MIN_HEADS = 3
# A running head without a readable page number has the same gap to the text as the heads with a page number.
HEAD_GAP = 0.7


def _foot_row(lines):
    # A title page can end with a year, so only the short lowest row of a full page, below a gap, is a foot.
    if len(lines) < MIN_PAGE_LINES:
        return None
    low = max(lines, key=lambda line: line[1])
    # OCR can read a foot as more lines in one row, such as the series name and the page number.
    row = [i for i, line in enumerate(lines) if abs(line[1] - low[1]) <= low[3] / 2]
    if len(row) == len(lines):
        return None
    y, h = min(lines[i][1] for i in row), max(lines[i][3] for i in row)
    text = ' '.join(str(lines[i][4]) for i in sorted(row, key=lambda i: lines[i][0]))
    above = max(line[1] + line[3] for i, line in enumerate(lines) if i not in row)
    # A page number can stand between dashes or brackets, which are tokens of their own.
    numbers = {n for n in _end_numbers(' '.join(w for w in text.split() if any(c.isalnum() for c in w))) if n < 1000}
    body = _median([line[3] for i, line in enumerate(lines) if i not in row])
    # A footnote is a sentence, so it ends with a full stop, but a foot with a series name does not.
    if above > y or y - above < body / 2 or not numbers or len(text.split()) > HEAD_MAX_WORDS or text.rstrip().endswith('.'):
        return None
    # A row of only numbers and marks below a full line gap is a page number, also when OCR misreads its digits.
    words = ' '.join(re.sub(r'\W|\d', ' ', text).split()).casefold()
    return row, y, h, numbers, not words and y - above >= body, words, text


def _numbered_feet(pages):
    # Page numbers go on from page to page with one offset, but footnote marks and other numbers do not.
    found, bare = {}, set()
    for number, (_, _, lines) in pages:
        foot = _foot_row(lines) if lines else None
        if foot:
            found[number] = ({number - n for n in foot[3]}, foot[5], foot[6])
            if foot[4]:
                bare.add(number)
    out = set(bare)
    for n, (offsets, words, _) in found.items():
        if any(m in found and offsets & found[m][0] and words == found[m][1] for m in (n - 2, n - 1, n + 1, n + 2)):
            out.add(n)
    for n, (offsets, words, text) in found.items():
        before, after = found.get(n - 1), found.get(n + 1)
        shared = before[0] & after[0] if n - 1 in out and n + 1 in out else set()
        if n in out or not shared:
            continue
        # OCR can add or drop a digit, as in 327 for 32, but a row of other digits is text.
        close = any(str(n - o) in str(n - x) or str(n - x) in str(n - o) for o in shared for x in offsets)
        # Between two page numbers, a foot with their offset is a page number, also with a chapter title, but a dialogue line is text.
        if offsets & shared and not re.search(r'^\W*[-–—]|,', text) or close and not words and not before[1] and not after[1]:
            out.add(n)
    return out


def _drop_page_number(lines, numbered, boxes=()):
    foot = _foot_row(lines) if numbered else None
    # A caption is just under its picture, and it stays.
    if not foot or foot[5] and any(by + bh <= foot[1] < by + bh + 3 * foot[2] for _, by, _, bh, _ in boxes):
        return lines
    return [line for i, line in enumerate(lines) if i not in foot[0]]


def _footers(pages):
    # A footer is the last line of a page that is only a number, or whose words without the numbers end two or more pages.
    def key(line):
        return ' '.join(re.sub(r'\d+', ' ', line[4]).split()).casefold()
    lasts = {number: max(lines, key=lambda line: line[1]) for number, (_, _, lines) in pages if lines}
    counts = collections.Counter(key(line) for line in lasts.values())
    return {number for number, line in lasts.items() if not key(line) or counts[key(line)] > 1}


def _end_numbers(text):
    # Returns the numbers at the start and at the end of a line, where a running head has its page number.
    tokens = text.split()
    # A superscript digit is a digit for isdigit but not for int, so only plain digits count.
    return {int(d) for d in (re.sub(r'\W', '', t) for t in tokens[:1] + tokens[-1:]) if re.fullmatch(r'[0-9]{1,4}', d)}


def _capitals(text):
    # Tells whether most letters of a line are capitals, as in many running heads.
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isupper() for c in letters) * 2 > len(letters)


def _running_heads(pages):
    # Returns the pages without running heads and page numbers, the counts of removed heads and numbers, and the page offset with its last page.
    tops, numbers, ends, footers = {}, {}, {}, _footers(pages)
    for number, (_, _, lines) in pages:
        if len(lines) < MIN_PAGE_LINES:
            continue
        first = min(lines, key=lambda line: line[1])
        row = sorted((line for line in lines if line[1] < first[1] + first[3] / 2), key=lambda line: line[0])
        below = [line[1] for line in lines if line[1] >= first[1] + first[3] / 2 and _word_line(line[4])]
        text = ' '.join(str(line[4]) for line in row)
        if len(text.split()) <= HEAD_MAX_WORDS and below:
            tops[number] = (row, text, min(below) - first[1])
        last = max(lines, key=lambda line: line[1] + line[3])
        if re.fullmatch(r'\W*\d{1,4}\W*', str(last[4])):
            # A small number under the text, as the signature mark of the printer, is not text either.
            small = last[3] < BODY_MIN * _median([line[3] for line in lines])
            numbers[number] = (last, int(re.sub(r'\D', '', str(last[4]))), small)
        elif number in footers and len(str(last[4]).split()) <= HEAD_MAX_WORDS:
            # A footer that repeats, with the series name and the page number at one end, gives the offset too; a footnote does not repeat.
            ends[number] = _end_numbers(str(last[4]))
    # The printed page number differs from the page of the PDF by the same offset on all pages.
    offsets = collections.Counter([number - v for number, (_, text, _) in tops.items() for v in _end_numbers(text)]
                                  + [number - v for number, (_, v, _) in numbers.items()]
                                  + [number - v for number, found in ends.items() for v in found])
    offset, count = offsets.most_common(1)[0] if offsets else (0, 0)
    if count < MIN_HEADS:
        offset = None
    sure = {number for number, (_, text, _) in tops.items() if offset is not None and number - offset in _end_numbers(text)}
    heads, gap = set(), 0
    if offset is not None and len(sure) >= MIN_HEADS:
        y = _median([tops[n][0][0][1] for n in sure])
        height = _median([tops[n][0][0][3] for n in sure])
        gap = _median([tops[n][2] for n in sure])
        caps = _median([_capitals(tops[n][1]) for n in sure])
        # OCR can misread the small page number, so a line at the same place, gap and case as the sure heads is a head too.
        heads = sure | {n for n, (row, text, below) in tops.items()
                        if abs(row[0][1] - y) <= height and abs(row[0][3] - height) <= HEAD_GAP * height and below >= HEAD_GAP * gap and _capitals(text) == caps}
    feet = {number for number, (_, v, small) in numbers.items() if number - v == offset or small}
    out = []
    for number, (width, page_height, lines) in pages:
        if number in feet:
            lines = [line for line in lines if line is not numbers[number][0]]
        if number in heads:
            row = tops[number][0]
            # The marks just under the head, as a rule, go with it, but a short first line of text with many quotes stays.
            lines = [line for line in lines if line not in row and not (line[1] < row[0][1] + HEAD_GAP * gap and not _word_line(line[4]))]
        out.append((number, (width, page_height, lines)))
    # The page list stops at the last page with a printed number, because the back matter after it often has no numbers.
    numbered = set() if offset is None else sure | {n for n in feet if numbers[n][1] == n - offset} | {n for n, found in ends.items() if n - offset in found}
    return out, len(heads), len(feet), (offset, max(numbered, default=None))
