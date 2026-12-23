# The page layout of OCR lines: the footnote marks and the OCR marks.

import re
from calibre_plugins.pdf_ocr.page import font_style
from calibre_plugins.pdf_ocr.page.common import median

# A footnote line is smaller than the body text, and a footnote starts with a number or a sign as its mark.
NOTE_HEIGHT = 0.85
NOTE_MIN_CHARS = 8
MARK_CHARS = 3
NOTE_MARK = re.compile(r'^(\d{1,3}|[*†‡§])[ .)]*[^\W\d_]')


def _mark_lines(lines, line_height):
    # A raised footnote mark gives a line of OCR marks with few letters, which lies on a longer text line and inside its width.
    def junk(a):
        letters, chars = sum(c.isalpha() for c in a[4]), len(a[4].replace(' ', ''))
        # The marks are single signs, so a number or a date of the text, which has two or more digits together, stays.
        return (chars <= MARK_CHARS or not re.search(r'\d{2}', a[4])) and letters * 5 < chars * 3 and any(
            b is not a and b[0] <= a[0] and a[0] + a[2] <= b[0] + b[2] and abs((b[1] + b[3] / 2) - (a[1] + a[3] / 2)) < 0.7 * line_height
            for b in lines)
    return [line for line in lines if not junk(line)]


def _char_width(line):
    return line[2] / max(1, len(line[4]))


def _note_marks(lines, line_height, footer):
    # Returns the marks of the footnotes: small lines at the page bottom, above the footer and below a gap, that start with a mark.
    lines = sorted(lines, key=lambda line: line[1])
    body = lines[:-1] if footer else lines
    # The width of a letter shows the small type better than the line height, which an accent or a descender changes.
    letter = median([_char_width(line) for line in body if len(line[4]) >= NOTE_MIN_CHARS])

    def small(line):
        if len(line[4]) >= NOTE_MIN_CHARS:
            return _char_width(line) <= NOTE_HEIGHT * letter
        return line[3] <= NOTE_HEIGHT * line_height
    i = len(body)
    while i > 0 and small(body[i - 1]):
        i -= 1
    notes = body[i:]
    while notes and not NOTE_MARK.match(notes[0][4]):
        notes = notes[1:]
    if not notes or len(notes) * 3 > len(lines) or len(body) == len(notes):
        return []
    above = body[len(body) - len(notes) - 1]
    if notes[0][1] - (above[1] + above[3]) < line_height:
        return []
    return [NOTE_MARK.match(line[4]).group(1) for line in notes if NOTE_MARK.match(line[4])]


def _strip_marks(lines, marks, opened):
    # OCR reads a raised footnote mark as a sign, a digit or a quote after the word, but a closing quote stays.
    signs = sorted(set(marks), key=len, reverse=True) + list('“”™*¹²³')
    left, out = len(marks), []
    sign_re = '|'.join(re.escape(s) for s in signs)

    def fix(m):
        nonlocal left
        c = m.group(1)
        if c in '“”' and (opened['„'] or opened['“']) or not left:
            return c
        left -= 1
        return ''
    for x, y, w, h, t in sorted(lines, key=lambda line: line[1]):
        parts = re.split(rf'((?<=[^\W\d_])(?:{sign_re})(?=[\s.,;:!?]|$))', t)
        for n, part in enumerate(parts):
            if n % 2:
                parts[n] = fix(re.match(r'(.+)', part))
                if parts[n] in '“”' and parts[n]:
                    # A quote after a word closes the last open quote.
                    for o in ('„', '“'):
                        if opened[o]:
                            opened[o] -= 1
                            break
            else:
                # An opening quote stands before a word: the Lithuanian „ and the English “.
                opened['„'] += part.count('„')
                        # A quote after a stop or a comma closes the Lithuanian quote, and OCR can read this quote as a straight quote.
                opened['„'] = max(0, opened['„'] - len(re.findall(r'(?<=[.,;:!?…])“|(?<=\S)"', part)))
                opened['“'] += len(re.findall(r'(?:^|\s)“', part))
                opened['“'] = max(0, opened['“'] - len(re.findall(r'”', part)))
        out.append((x, y, w, h, font_style.same(t, ''.join(parts))))
    return out

