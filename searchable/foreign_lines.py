# The lines of another language in an OCR text layer, such as a German summary: OCR reads their pages again in that language.

import dataclasses
import difflib
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr import language
from calibre_plugins.pdf_ocr.page.common import CORE_RE, median, workers
from calibre_plugins.pdf_ocr.searchable import lost_lines

# In our test the dictionary had under 15 % of the words of another language, and over half of the words of a rare dialect.
KNOWN_SPAN = 0.35
# A line at the edge of the foreign text belongs to the book language when the dictionary has more of its words.
KNOWN_LINE = 0.5
# Text of another script has almost no word of the book language, and an old text of the book language has many.
KNOWN_SCRIPT = 0.3
# Short words such as "in" are words of many languages.
MIN_LETTERS = 3
# One or two words of a line can be a name or a part of a word, so they show no language.
LINE_WORDS = 3
# With more foreign lines than this, the language of the book itself is wrong, and only the user can correct it.
MAX_SHARE = 0.5
# Below this median confidence the new read is no better than the text layer.
MIN_CONF = 70
# A line with another length lost a word or has the text of its neighbour.
SIZE_CHANGE = 1.25
# The two reads of one line differ mostly in the marks of the letters.
SAME_TEXT = 0.6
# The dictionary of the new language has more of its words than this, and almost no word of a third language.
KNOWN_NEW = 0.4
# The same letters with other spaces are one text, and with fewer letters the new read lost a word.
SAME_CUT = 0.8
WORD = re.compile(r'[^\W\d_]+')
# A number of three digits or more is no misread letter of another script.
LONG_NUMBER = re.compile(r'(?<!\w)\d{3,}(?!\w)')
# These signs can stand inside a word of any language.
JOINS = "-'’" + chr(0x2010)
QUOTES = set('.,;:!?"„“”‘–—')
HYPHENS = '-' + chr(0xad) + chr(0xac) + chr(0x2010)


def _share(texts, known, least=1):
    # Gives the part of the longer words that the dictionary has, or None with fewer such words than least.
    words = [w for text in texts for w in WORD.findall(text) if len(w) >= MIN_LETTERS]
    return sum(map(known, words)) / len(words) if len(words) >= least else None


def spans(texts, lang, known):
    # Gives the language of each line that stands in a longer text of another language, or None.
    words = [[language.fold(w) for w in WORD.findall(text)] for text in texts]
    counts = [{code: sum(w in language.word_set(code) for w in line) for code in language.LATIN} for line in words]
    found, best = [None] * len(texts), [0.0] * len(texts)
    total, sums, end = 0, dict.fromkeys(language.LATIN, 0), 0
    for start in range(len(texts)):
        while end < len(texts) and total < language.MIN_WORDS:
            total += len(words[end])
            for code in sums:
                sums[code] += counts[end][code]
            end += 1
        if total < language.MIN_WORDS:
            break
        code, share = language.leader(sums, total)
        if code and code != lang and not any({code, lang} <= group for group in language.CLOSE) and (_share(texts[start:end], known) or 0) <= KNOWN_SPAN:
            for k in range(start, end):
                if share > best[k]:
                    found[k], best[k] = code, share
        total -= len(words[start])
        for code in sums:
            sums[code] -= counts[start][code]
    shares = [_share([text], known) if code else None for text, code in zip(texts, found)]
    own = [share is not None and share > KNOWN_LINE for share in shares]
    # A number or a short word has no share, so at the edge of the foreign text it stays with the book language.
    for order in (range(len(texts)), range(len(texts) - 1, -1, -1)):
        before = None
        for k in order:
            if own[k] or found[k] and shares[k] is None and before is None:
                found[k] = None
            before = found[k]
    return found


def _digits(text):
    return re.findall(r'\d+', text)


def _marks(text):
    return sum(unicodedata.combining(c) > 0 for c in unicodedata.normalize('NFD', text))


def _signs(text):
    return {c for c in text if not c.isalnum() and c not in JOINS}


def _keeps_old(core, other, known, known_new):
    # The new model loses the end of "18th" and gives a bracket for a "J", so the layer is better in both.
    if _digits(core) or _digits(other) or _signs(other) - _signs(core):
        return True
    same = [language.fold(''.join(WORD.findall(word))) for word in (core, other)]
    same = same[0] == same[1]
    # A word with a mark inside, such as "and/or", has no place in a dictionary.
    if _signs(core):
        return same
    if not known_new:
        # The foreign model reads a name of the book language without its marks, such as "Salkauskis".
        return same and (core[:1].isupper() or other[:1].isupper()) and known(core) and not known(other)
    # A Lithuanian word or name can stand in a German line, and its marks are right there.
    return not known_new(other) and (known(core) or _marks(core) > 0 and (core[:1].isupper() or same and _marks(other) < _marks(core)))


def _merged(old, new, known, known_new):
    # Gives the new word with the marks around it from the text layer, because an English model reads "„" as a comma.
    (lead, core, tail), (_, other, _) = CORE_RE.match(old).groups(), CORE_RE.match(new).groups()
    if not core or not other:
        return new if core or other else old
    if _keeps_old(core, other, known, known_new):
        return old
    if language.fold(core) == language.fold(other):
        return lead + other + tail
    # A new bracket or sign is a misread letter, because the model reads a capital J as one.
    return old if _signs(new) - _signs(old) - QUOTES else new


def _other_cut(old, new, known_new):
    # Gives the words of the new read when their number differs, as in "ad ferias" for "adferias", or the words of the layer.
    if not any(any(map(str.isalnum, w.text)) for w in old + new):
        return old
    text, before = (' '.join(w.text for w in words) for words in (new, old))
    share = _share([text], known_new) if known_new else 1
    letters = [language.fold(''.join(WORD.findall(t))) for t in (before, text)]
    if letters[0] and difflib.SequenceMatcher(None, *letters, autojunk=False).ratio() < SAME_CUT:
        return old
    # A read without longer words gives no sign that it is right.
    return [w for w in new if any(map(str.isalnum, w.text)) or set(w.text) <= _signs(before)] if (share or 0) >= KNOWN_LINE and not _signs(text) - _signs(before) - set(' ') else old


def _shifted(old, new):
    # Tells if a word of the pairs has the letters of its neighbour, as in "inder Nacht" for "in derNacht".
    sizes = [[sum(map(str.isalnum, text)) for text in pair] for pair in zip(old, new)]
    return len(sizes) > 1 and any(max(pair) > max(min(pair) + 1, SIZE_CHANGE * min(pair)) for pair in sizes)


def better_line(line, new, script, known, known_new=None):
    # Gives the words of the new read for a line of the text layer, or None when the layer line must stay.
    old, text = [w.text for w in line.words], ' '.join(w.text for w in new.words)
    # Each model reads digits well, so they do not show that the letters are right.
    confs = [w.conf for w in new.words if w.conf >= 0 and WORD.search(w.text)]
    # The new read shows no raised note mark, so a line with one keeps its words.
    if not all(old) or not old or not all(w.text for w in new.words) or not confs or median(confs) < MIN_CONF or any(w.script.strip() for w in line.words):
        return None
    # A short Polish text beside a German one has too few words for its own language, and the German model spoils it.
    share = _share([text], known_new, LINE_WORDS if script == 'Latin' else 1) if known_new else None
    if share is not None and share < KNOWN_NEW:
        return None
    sizes = [sum(map(str.isalnum, t)) for t in (line.text, text)]
    if not min(sizes) or max(sizes) > SIZE_CHANGE * min(sizes):
        return None
    if script != 'Latin':
        # The Russian model gives Russian letters for the Latin words of a list of books, so a line without a known word stays.
        own = _share([line.text], known)
        # A line that the layer has in its own script is no wrong Latin text.
        if language.script_of(line.text) == script or set(LONG_NUMBER.findall(line.text)) - set(LONG_NUMBER.findall(text)):
            return None
        if language.script_of(text) != script or known_new and share is None or own is not None and own >= KNOWN_LINE:
            return None
    elif difflib.SequenceMatcher(None, language.fold(line.text), language.fold(text), autojunk=False).ratio() < SAME_TEXT:
        return None
    words = [dataclasses.replace(w) for w in new.words]
    # Wrong Latin letters for another script have digits for letters, such as "6" for "б", so they show nothing about the new read.
    if script != 'Latin':
        return words
    out = []
    for kind, a, b, c, d in difflib.SequenceMatcher(None, old, [w.text for w in words], autojunk=False).get_opcodes():
        if kind == 'replace' and b - a == d - c and not _shifted(old[a:b], [w.text for w in words[c:d]]):
            for before, word in zip(old[a:b], words[c:d]):
                word.text = _merged(before, word.text, known, known_new)
            out += words[c:d]
        else:
            out += words[c:d] if kind == 'equal' else _other_cut([dataclasses.replace(w) for w in line.words[a:b]], words[c:d], known_new)
    words = out
    if not words:
        return None
    for word in words:
        # The later read of the foreign words can still correct a name, because no single model has the letters of all languages.
        if (not known_new(CORE_RE.match(word.text).group(2))) if known_new else word.text in old:
            word.conf = -1.0
    if _digits(line.text) != _digits(' '.join(w.text for w in words)):
        return None
    if old[-1][-1] in HYPHENS and words[-1].text[-1].isalpha():
        words[-1].text += old[-1][-1]
    return words


def _style(line, word):
    # The font of the text layer shows the style of a word, and OCR of a few pages has no measure for it.
    def shared(old):
        return min(old.box[0] + old.box[2], word.box[0] + word.box[2]) - max(old.box[0], word.box[0])
    if len({w.style for w in line.words}) == 1:
        return line.words[0].style
    return max(line.words, key=shared).style if word.box and all(w.box for w in line.words) else ''


def put(page, ocr, wanted, script, known, known_new=None):
    # Gives the better words to these lines of the page, and returns the changed lines.
    if page.state or ocr.state or not (page.lines and ocr.lines and ocr.width and ocr.height):
        return []
    news = [ln for ln in lost_lines.scaled(page, ocr) if ln.role != 'marks' and ln.words]
    changed = []
    for line in wanted:
        here = [ln for ln in news if lost_lines.covers(line, ln)]
        # Two lines at one place are a different line cut, so there is no safe pair.
        if len(here) != 1 or sum(lost_lines.covers(ln, here[0]) for ln in page.lines) != 1:
            continue
        words = better_line(line, here[0], script, known, known_new)
        if words is None:
            continue
        for word in words:
            word.style = _style(line, word)
            # The later repairs change unsure words with the dictionary of the book, which is wrong for these words.
            word.conf = 100.0 if word.conf >= 0 else word.conf
        line.words, line.text = words, ' '.join(w.text for w in words)
        changed.append(line)
    return changed


def unread(pages, found, known):
    # Gives the lines by page of each long text that is no Latin language, because an OCR program reads another script as wrong Latin letters.
    out, run = {}, []

    def close():
        texts = [ln.text for _, ln in run]
        if sum(len(WORD.findall(text)) for text in texts) >= language.MIN_WORDS and (_share(texts, known) or 0) <= KNOWN_SCRIPT:
            for number, ln in run:
                out.setdefault(number, []).append(ln)
        run.clear()
    for page in pages:
        for ln in page.lines:
            if id(ln) in found or (_share([ln.text], known, LINE_WORDS) or 0) > KNOWN_LINE:
                close()
            # A layer that has another script already read it with the right model.
            elif language.script_of(ln.text) in (None, 'Latin'):
                run.append((page.number, ln))
    close()
    return out


def _scripts(lines, engine, plugin_path, pdf_path, log):
    # Gives the lines by page of each other script, with the language of that script.
    out, plain, numbers = {}, {}, list(lines)

    def look(number):
        try:
            return engine.script(plugin_path, pdf_path, number, log)
        except Exception as e:
            log.warn(f'PDF OCR: the script of page {number} is not known, so its lines stay as they are: {e}')
            return None
    # The first page alone downloads the script model; after its error, or with an engine that finds no scripts, the other pages have none too.
    scripts = [look(n) for n in numbers[:1]]
    if None not in scripts:
        with ThreadPoolExecutor(workers()) as ex:
            scripts += ex.map(look, numbers[1:])
    for (number, some), script in zip(lines.items(), scripts):
        if script is None:
            continue
        code = 'ru' if script == 'Cyrillic' else language.SCRIPT_LANG.get(script)
        if code:
            out.setdefault((script, code), {})[number] = some
        else:
            plain[number] = some
    # The script of a page is the script of most of its text, so one paragraph gets a try with the script beside it.
    for some in out.values():
        some.update({n: plain[n] for n in plain if n - 1 in some or n + 1 in some})
    return out


def read(model, plugin, pdf_path, options, log, lang, engine):
    # engine() gives an installed OCR engine or None, because a good text layer must not start its download.
    from calibre_plugins.pdf_ocr import report
    from calibre_plugins.pdf_ocr.repair.spelling import spell_fixer
    if lang not in language.LATIN:
        return 0
    pages = [p for p in model.pages if not p.state and p.lines]
    lines = [ln for p in pages for ln in p.lines]
    fixer = spell_fixer(lang, WORD.findall(' '.join(ln.text for ln in lines)), log)
    if fixer is None:
        return 0
    cache = {}

    def known(word):
        if word not in cache:
            cache[word] = bool(fixer.recognized(word))
        return cache[word]
    found = {id(ln): code for ln, code in zip(lines, spans([ln.text for ln in lines], lang, known)) if code}
    other = unread(pages, found, known)
    if not found and not other:
        return 0
    count = len(found) + sum(map(len, other.values()))
    if count > MAX_SHARE * len(lines):
        log.warn(f'PDF OCR: {count} of {len(lines)} lines are not in the language of the book ({lang}), so they stay as they are')
        report.check(f'Most of the text is not in the language of the book ({lang}). Set the correct book language.')
        return 0
    ocr = engine()
    if ocr is None or not ocr.ready():
        report.note('text layer languages', f'{len(found)} lines in other languages, and no OCR engine can read them again')
        return 0
    jobs = {}
    for page in pages:
        for line in page.lines:
            if id(line) in found:
                jobs.setdefault(('Latin', found[id(line)]), {}).setdefault(page.number, []).append(line)
    if other:
        jobs.update(_scripts(other, ocr, plugin.plugin_path, pdf_path, log))
    by_number, done, total = {p.number: p for p in pages}, [], 0
    for (script, code), wanted in jobs.items():
        if not ocr.reads(code):
            continue
        try:
            with report.apart():
                read_pages = ocr.book_model(plugin, pdf_path, options, log, code, None, False, sorted(wanted)).pages
        except Exception as e:
            # The model of one language can fail to download, and the other languages must not wait for it.
            log.warn(f'PDF OCR: the lines in the language {code} got no second read, so they stay as they are: {e}')
            continue
        spelling = spell_fixer(code, WORD.findall(' '.join(ln.text for p in read_pages for ln in p.lines)), log)
        changed = [ln for p in read_pages if p.number in wanted
                   for ln in put(by_number[p.number], p, wanted[p.number], script, known, spelling and spelling.recognized)]
        model.foreign.update(word for ln in changed for word in WORD.findall(ln.text))
        count = len(changed)
        total += count
        done.append(f'{count} of {sum(map(len, wanted.values()))} lines in {code} on {len(wanted)} pages')
    report.note('text layer languages', (', '.join(done) or 'no other language') + f' changed after a second read with {ocr.title}')
    return total
