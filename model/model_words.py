# The word repairs of the book model that need the whole book: spaces after marks, and names with wide letter spaces.
import collections
import dataclasses
import re

# A mark between two words, because one letter before the mark can be an initial.
CLOSED_MARK = re.compile(r'(?:(?<=[^\W\d_]{2})|(?<=\)))([.!?…]+|[,;:])(?=[„«]?[^\W\d_])')
ADDRESS = re.compile(r'[/@\\]|www\.|\d')
CAPITALS = re.compile(r'[^\W\d_]+')
NAME_LETTERS = 4
# A name must stand whole at the start of at least this many lines.
NAME_LINES = 3
# Text of this many words can have one name in pieces.
NAME_PIECES = 14
# The lines of the speeches must be at least this part of the book, with at least this many names.
SPEECH_LINES, SPEECH_NAMES = 0.05, 3


def _parts(text):
    # Gives the parts of a word that lost the spaces after its marks.
    if ADDRESS.search(text):
        return [text]
    out, start = [], 0
    for m in CLOSED_MARK.finditer(text):
        after = text[m.end():].lstrip('„«')
        # A small letter after a full stop is the rest of an abbreviation or of an address, and two capitals can be one too.
        end = m.group(1)[0] not in ',;:'
        if (after[0].isupper() and not after[1:2].isupper()) if end else (after[0].islower() or after[1:2].isalpha()):
            out.append(text[start:m.end()])
            start = m.end()
    return [*out, text[start:]]


def _split(word, parts):
    # Each part gets its share of the box, because the text layer gives only the box of the whole word.
    out, at = [], 0
    for part in parts:
        box = word.box
        if box:
            left, right = (round(box[0] + box[2] * k / len(word.text)) for k in (at, at + len(part)))
            box = (left, box[1], right - left, box[3])
        out.append(dataclasses.replace(word, text=part, box=box, script=word.script[at:at + len(part)]))
        at += len(part)
    return out


def space_after_marks(book):
    # A text layer can lose the space after a mark, as in "mother.Then", and then two words are one.
    found = 0
    for page in book.pages:
        for ln in page.lines:
            split = {w.text: parts for w in ln.words if len(parts := _parts(w.text)) > 1}
            if not split:
                continue
            words = [x for w in ln.words for x in (_split(w, split[w.text]) if w.text in split else [w])]
            text = re.sub(r'\S+', lambda m: ' '.join(split.get(m.group(0), [m.group(0)])), ln.text)
            # The line text and the words must stay the same, so a line where they differ stays.
            if text.split() == [w.text for w in words]:
                found += len(words) - len(ln.words)
                ln.text, ln.words = text, words
    return found


def _opening(words):
    # Gives the number of words in capitals at the start of a line, and their letters, up to the first mark.
    letters = []
    for k, w in enumerate(words[:NAME_PIECES]):
        m = CAPITALS.match(w.text)
        if not m or not m.group(0).isupper():
            return k, letters, ''
        letters.append(m.group(0))
        if m.end() < len(w.text):
            return k + 1, letters, w.text[m.end():]
    return len(letters), letters, ''


def _names(book):
    # Gives {letters of a name: its words} for the names in capitals before a mark at the start of the lines.
    forms = collections.defaultdict(collections.Counter)
    for page in book.pages:
        for ln in page.lines:
            _, letters, rest = _opening(ln.words)
            if letters and rest and len(''.join(letters)) >= NAME_LETTERS:
                forms[''.join(letters)][tuple(letters)] += 1
    names = {}
    for key, found in forms.items():
        # A name with a loose letter is in pieces, and most of its whole forms have the right words.
        whole = [(n, form) for form, n in found.items() if min(map(len, form)) > 1]
        if whole and max(whole)[0] >= NAME_LINES:
            names[key] = max(whole)[1]
    return names


def join_spaced_names(book):
    # A play can print its names with wide letter spaces, and a text layer gives the same name whole or in pieces.
    names, joined = _names(book), 0
    if len(names) < SPEECH_NAMES:
        return 0
    for page in book.pages:
        for ln in page.lines:
            if ln.text.split() != [w.text for w in ln.words]:
                continue
            k, words = 0, []
            while k < len(ln.words):
                name, end, rest = _name_at(ln.words, k, names)
                if name:
                    words += _whole(ln.words[k:end], name, rest)
                    joined += 1
                    k = end
                else:
                    words.append(ln.words[k])
                    k += 1
            if len(words) != len(ln.words):
                ln.words, ln.text = words, ' '.join(w.text for w in words)
    return joined


def _name_at(words, k, names):
    # Finds a name of the play in pieces from this word on; the longest one counts, because a name can start another name.
    letters, found = '', (None, k, '')
    for end in range(k, min(len(words), k + NAME_PIECES)):
        m = CAPITALS.match(words[end].text)
        if not m or not m.group(0).isupper():
            break
        letters += m.group(0)
        name, rest = names.get(letters), words[end].text[m.end():]
        if name and end + 1 - k > len(name):
            found = name, end + 1, rest
        if rest:
            break
    return found


def _whole(pieces, name, rest):
    boxes = [w.box for w in pieces]
    out, at, total = [], 0, sum(map(len, name)) + len(rest)
    for i, part in enumerate(name):
        text, box = part + (rest if i == len(name) - 1 else ''), None
        if all(boxes):
            left, right = min(b[0] for b in boxes), max(b[0] + b[2] for b in boxes)
            start, end = (round(left + (right - left) * n / total) for n in (at, at + len(text)))
            top = min(b[1] for b in boxes)
            box = (start, top, end - start, max(b[1] + b[3] for b in boxes) - top)
        out.append(dataclasses.replace(pieces[0], text=text, box=box, script=''))
        at += len(text)
    return out


def speech_starts(book):
    # Gives the ids of the lines that start a speech with a name of the play and a mark, such as a colon.
    names, found, lines = _names(book), [], 0
    for page in book.pages:
        for ln in page.lines:
            _, letters, rest = _opening(ln.words)
            lines += 1
            if names.get(''.join(letters)) and rest[:1] in ('.', ':'):
                found.append(id(ln))
    return frozenset(found) if len(names) >= SPEECH_NAMES and len(found) >= SPEECH_LINES * lines else frozenset()
