# Correction of OCR words with the spelling dictionaries (hunspell) of calibre.

import bisect
import codecs
import itertools
import os
import re
import unicodedata

# OCR models often read a letter with a mark as a different plain letter, for example ų as y.
VISUAL = {'y': 'ų', 'c': 'o', 'j': 'į'}

# Lower cost means a more probable OCR mistake; a wrong mark on the correct base letter is the most probable.
COST_OTHER_MARK = 0.1
COST_MARK_OTHER_SIDE = 0.6
COST_VISUAL = 0.3
COST_ADD_MARK = 0.4
COST_REMOVE_MARK = 0.8

MAX_CHANGES = 3

# The plugin accepts a dictionary suggestion only for a small edit; a different mark costs less than a different letter.
SUGGEST_MAX_COST = 2.0
SUGGEST_MARK_COST = 0.3
TIE = object()
MAX_CANDIDATES = 4000
# A dictionary has a few megabytes, so a download that takes longer than this is stuck.
DOWNLOAD_SECONDS = 120
# An apostrophe between letters belongs to the word (doesn't, aujourd'hui), so the parts are not checked alone.
WORD_RE = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*", re.UNICODE)
# A word, then the text up to the next word; a line break in the scan leaves "sody- bas" or "sody bas".
TOKEN_RE = re.compile(r"([^\W\d_]+(?:['\u2019][^\W\d_]+)*)([^\w]*)", re.UNICODE)
# One line break at most: an empty line between the parts is a paragraph break, not a split word.
JOIN_SEP_RE = re.compile(r'^[-\u00ac\u2010\u2011]?(?=\s)[ \t]*\n?[ \t]*\Z')
# OCR can give a not sign or a Unicode hyphen for the hyphen at the end of a line; an en dash is punctuation.
HYPHENS = set('-\u00ac\u2010\u2011')
# Polish, Czech, Portuguese and other languages repeat the hyphen of a compound on the next line: "biało- -czerwony".
REPEATED_HYPHEN_RE = re.compile(r'^-\s+-\Z')
HYPHENATED_RE = re.compile(r'[^\W\d_]+(?:-[^\W\d_]+)+')


# Letters with a stroke through them have no Unicode decomposition, so this table gives their base letter.
STROKE = {'ł': 'l', 'đ': 'd', 'ø': 'o', 'ħ': 'h', 'ŧ': 't', 'ƀ': 'b', 'ɨ': 'i', 'ƶ': 'z'}


def _base(ch):
    # Only combining marks count, because a Hangul syllable also decomposes, into letters without a mark.
    if ch in STROKE:
        return STROKE[ch]
    d = unicodedata.normalize('NFD', ch)
    return d[0] if all(unicodedata.combining(m) for m in d[1:]) else ch


def _has_mark(ch):
    if ch in STROKE:
        return True
    d = unicodedata.normalize('NFD', ch)
    return len(d) > 1 and all(unicodedata.combining(m) for m in d[1:])


# OCR keeps the side of a mark better than its shape, so these Unicode combining classes tell the side.
BELOW = {202, 218, 220, 222, 233}
ABOVE = {214, 216, 228, 230, 232, 234}


def _sides(ch):
    if ch in STROKE:
        return {'through'}
    sides = set()
    for m in unicodedata.normalize('NFD', ch)[1:]:
        ccc = unicodedata.combining(m)
        if ccc in BELOW:
            sides.add('below')
        elif ccc in ABOVE:
            sides.add('above')
    return sides


def _mark_cost(ch, other):
    # OCR sees on which side of the letter the mark is more reliably than its shape, so é gives ė before ę.
    return COST_OTHER_MARK if _sides(ch) & _sides(other) else COST_MARK_OTHER_SIDE


def _aff_encoding(raw):
    for line in raw.splitlines():
        if line.startswith(b'SET '):
            enc = line[4:].strip().decode('ascii', 'replace') or 'utf-8'
            # Hunspell uses some names that Python does not know, such as microsoft-cp1251.
            for name in (enc, enc.lower().replace('microsoft-', '')):
                try:
                    return codecs.lookup(name).name
                except LookupError:
                    pass
            break
    return 'utf-8'


def _alphabet(affpath, dicpath):
    # The TRY line of a hunspell .aff file has the letters of the language, the most frequent first.
    try:
        with open(affpath, 'rb') as f:
            raw = f.read()
    except OSError:
        return ''
    encoding = _aff_encoding(raw)
    for line in raw.decode(encoding, 'replace').splitlines():
        if line.startswith('TRY '):
            return ''.join(ch for ch in line[4:].strip() if ch.isalpha()).lower()
    return _alphabet_from_words(dicpath, encoding)


def _alphabet_from_words(dicpath, encoding, max_lines=300000):
    # Some .aff files have no TRY line (for example Serbian), so the letters of the word list give the alphabet.
    from collections import Counter
    counts = Counter()
    try:
        with open(dicpath, encoding=encoding, errors='replace') as f:
            next(f, None)
            for n, line in enumerate(f):
                if n >= max_lines:
                    break
                counts.update(ch for ch in line.split('/', 1)[0].strip().lower() if ch.isalpha())
    except OSError:
        return ''
    total = sum(counts.values()) or 1
    return ''.join(ch for ch, c in counts.most_common() if c / total >= 1e-5)


class SpellFixer:

    def __init__(self, dictionary, log):
        from calibre.spell.dictionary import load_dictionary
        self.log = log
        self.name = dictionary.name or dictionary.dicpath
        self.hyphenator = _hyphenator(dictionary.primary_locale)
        self.doc_counts = {}
        self.doc_words = []
        self.breaks_cache = {}
        obj = _shared(dictionary, 'hunspell', lambda: load_dictionary(dictionary).obj)
        self._recognized = obj.recognized
        self._suggest = obj.suggest
        # The answers of the dictionary do not change, so all fixers of one dictionary share the words that they looked up.
        self.known = _shared(dictionary, 'known words', dict)
        self.valid_cache = {}
        letters = _shared(dictionary, 'alphabet', lambda: _alphabet(dictionary.affpath, dictionary.dicpath))
        self.rank = {ch: i for i, ch in enumerate(dict.fromkeys(letters))}
        self.alternatives = self._alternatives(letters)
        self.cache = {}
        self.fixed = self.unknown = self.ambiguous = self.suggested = self.joined = self.compounds = 0

    def recognized(self, word):
        # A word with a character that the dictionary encoding cannot hold is simply unknown.
        try:
            return self._recognized(word.replace('\u2019', "'"))
        except (UnicodeError, ValueError):
            return False

    def suggest(self, word):
        try:
            return self._suggest(word)
        except (UnicodeError, ValueError):
            return ()

    def _alternatives(self, letters):
        self.groups = {}
        for ch in dict.fromkeys(letters):
            self.groups.setdefault(_base(ch), []).append(ch)
        alt = {}
        for group in self.groups.values():
            for ch in group:
                for other in group:
                    if other == ch:
                        continue
                    if _has_mark(ch):
                        # A wrong mark changes to a correct mark; the plugin never removes a mark that the language has.
                        if _has_mark(other):
                            alt.setdefault(ch, {})[other] = _mark_cost(ch, other)
                    else:
                        alt.setdefault(ch, {})[other] = COST_ADD_MARK
        for src, dst in VISUAL.items():
            if dst in self.rank:
                alt.setdefault(src, {}).setdefault(dst, COST_VISUAL)
        return alt

    def _foreign(self, ch):
        # A marked letter that the language does not have, for example é in Lithuanian, gets a mark of the language.
        group = self.groups.get(_base(ch), ())
        marked = {o: _mark_cost(ch, o) for o in group if _has_mark(o)}
        if marked:
            return marked
        # Only when the language has no marked form of this letter, the mark is certainly wrong and goes.
        return {o: COST_REMOVE_MARK for o in group}

    def _alt_for(self, ch):
        low = ch.lower()
        alt = self.alternatives.get(low)
        if alt is None:
            alt = self._foreign(low) if _has_mark(low) and low not in self.rank else {}
            self.alternatives[low] = alt
        if ch == low:
            return alt
        return {o.upper(): c for o, c in alt.items()}

    def _best(self, word):
        pos = [(i, self._alt_for(ch)) for i, ch in enumerate(word)]
        pos = [(i, a) for i, a in pos if a]
        scored = {}
        tried = 0
        for n in range(1, min(MAX_CHANGES, len(pos)) + 1):
            for combo in itertools.combinations(pos, n):
                for repl in itertools.product(*(a.items() for _, a in combo)):
                    tried += 1
                    if tried > MAX_CANDIDATES:
                        # A search that stopped early cannot know that its best candidate is the clear winner.
                        return None
                    chars = list(word)
                    cost = 0.0
                    rank = 0
                    for (i, _), (new, c) in zip(combo, repl):
                        chars[i] = new
                        cost += c
                        rank += self.rank.get(new.lower(), len(self.rank))
                    cand = ''.join(chars)
                    if self.recognized(cand):
                        key = (round(cost, 3), rank)
                        if cand not in scored or key < scored[cand]:
                            scored[cand] = key
        if not scored:
            return None
        best = sorted(scored, key=scored.get)
        if len(best) > 1 and scored[best[0]] == scored[best[1]]:
            self.ambiguous += 1
            return TIE
        return best[0]

    def _edit_cost(self, a, b):
        # Weighted Levenshtein distance: a letter with the same base letter costs SUGGEST_MARK_COST, others cost 1.
        prev = [float(j) for j in range(len(b) + 1)]
        for i, ca in enumerate(a, 1):
            cur = [float(i)]
            for j, cb in enumerate(b, 1):
                if ca == cb:
                    sub = 0.0
                elif _base(ca.lower()) == _base(cb.lower()):
                    sub = SUGGEST_MARK_COST
                else:
                    sub = 1.0
                cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + sub))
            prev = cur
        return prev[-1]

    def _suggestion(self, word):
        # Second check for a word that diacritics did not correct, for example a lost letter (silantys -> siūlantys).
        try:
            suggestions = self.suggest(word)
        except Exception:
            return None
        limit = min(SUGGEST_MAX_COST, max(1.0, len(word) / 4))
        scored = []
        for s in suggestions:
            # A split into two words, or a change of case, is not an OCR letter mistake.
            if not s.isalpha() or s.lower() == word.lower() or (s[:1].isupper() != word[:1].isupper()):
                continue
            # A word that is only unknown to the dictionary (colour in an en-US dictionary) must not change.
            if not self.doc_counts.get(s.lower()):
                continue
            cost = self._edit_cost(word, s)
            if cost <= limit:
                scored.append((cost, s))
        if not scored:
            return None
        scored.sort()
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None
        return scored[0][1]

    def fix_word(self, word):
        if word in self.cache:
            return self.cache[word]
        ans = word
        if not self.recognized(word):
            self.unknown += 1
            best = self._best(word)
            if best is None:
                best = self._suggestion(word)
                if best is not None:
                    self.suggested += 1
            if best is not None and best is not TIE:
                self.fixed += 1
                ans = best
        self.cache[word] = ans
        return ans

    def _valid(self, word):
        # A word is valid if the dictionary knows it, or if one clear change of marks makes it known.
        if word not in self.valid_cache:
            if self.recognized(word):
                ans = word
            else:
                best = self._best(word)
                ans = None if best is None or best is TIE else best
            self.valid_cache[word] = ans
        return self.valid_cache[word]

    def count_words(self, texts):
        # Like calibre's reflow, the document itself shows if a word has a hyphen or not.
        counts = {}
        for t in texts:
            for w in WORD_RE.findall(t) + HYPHENATED_RE.findall(t):
                counts[w.lower()] = counts.get(w.lower(), 0) + 1
        self.doc_counts = counts
        self.doc_words = sorted(counts)

    def _break_allowed(self, word, pos):
        # The hyphenation patterns of calibre tell if a line can break the word at this position.
        if self.hyphenator is None:
            return False
        key = word.lower()
        if key not in self.breaks_cache:
            try:
                from calibre_extensions import hyphen
                parts = hyphen.simple_hyphenate(self.hyphenator, key).split('=')
            except Exception:
                parts = [key]
            ends, n = set(), 0
            for part in parts[:-1]:
                n += len(part)
                ends.add(n)
            self.breaks_cache[key] = ends
        return pos in self.breaks_cache[key]

    def _other_form(self, a, b):
        # Another form of the word elsewhere in the text (Vilkapėdis for Vilkapė- džio) shows a split word, not a compound.
        word = (a + b).lower()
        stem = word[:max(len(a) + 1, len(word) - 3)]
        if len(stem) >= len(word) or len(stem) < 5:
            return False
        # The other form differs only in a short ending, so an unrelated longer word with the same start does not count.
        for w in self.doc_words[bisect.bisect_left(self.doc_words, stem):]:
            if not w.startswith(stem):
                break
            if len(w) - len(stem) <= 4:
                return True
        return False

    def _join(self, a, sep, b):
        # Two parts of a word that a line break split; the dictionary checks the joined word.
        if REPEATED_HYPHEN_RE.match(sep) and b[:1].isalpha():
            return self._compound(a, b)
        if not JOIN_SEP_RE.match(sep):
            return None
        hyphen = bool(HYPHENS & set(sep))
        if not b[:1].islower():
            # A capital letter after the hyphen (Baden- Württemberg) shows a compound, not a split word.
            return self._compound(a, b) if hyphen and b[:1].isupper() else None
        if not hyphen and self.recognized(a) and self.recognized(b):
            return None
        joined = self._valid(a + b)
        if not hyphen:
            # Without a hyphen, two words that are valid alone (after a change of marks) stay two words.
            if self._valid(a) and self._valid(b):
                return None
            return joined
        if joined is not None:
            return joined
        with_hyphen = self.doc_counts.get(f'{a}-{b}'.lower(), 0)
        without = self.doc_counts.get((a + b).lower(), 0)
        if with_hyphen != without:
            return a + b if without > with_hyphen else self._compound(a, b)
        if self._valid(a) and self._valid(b):
            # Two words, as in a suspended hyphen (Vor- und Nachteile), stay as OCR gave them.
            return None
        if self._other_form(a, b) or self._break_allowed(a + b, len(a)):
            return a + b
        return self._compound(a, b)

    def _compound(self, a, b):
        # A word with a hyphen, for example a compound, keeps the hyphen but loses the space of the line break.
        self.compounds += 1
        return f'{self.fix_word(a)}-{self.fix_word(b)}'

    def fix(self, text):
        out = []
        pos = 0
        tokens = [(m.start(), m.group(1), m.group(2)) for m in TOKEN_RE.finditer(text)]
        i = 0
        while i < len(tokens):
            start, word, sep = tokens[i]
            out.append(text[pos:start])
            # The next word must follow the separator directly; TOKEN_RE skips digits, which must stay.
            adjacent = i + 1 < len(tokens) and tokens[i + 1][0] == start + len(word) + len(sep)
            joined = self._join(word, sep, tokens[i + 1][1]) if adjacent else None
            if joined is not None:
                self.joined += '-' not in joined
                out.append(joined + tokens[i + 1][2])
                pos = tokens[i + 1][0] + len(tokens[i + 1][1]) + len(tokens[i + 1][2])
                i += 2
                continue
            out.append(self.fix_word(word) + sep)
            pos = start + len(word) + len(sep)
            i += 1
        out.append(text[pos:])
        return ''.join(out)


def _hyphenator(locale):
    try:
        from calibre.utils.hyphenation.hyphenate import dictionary_for_locale
        from calibre.utils.localization import lang_as_iso639_1
        lang = lang_as_iso639_1(locale.langcode) or locale.langcode
        return dictionary_for_locale(f'{lang}_{locale.countrycode}' if locale.countrycode else lang)
    except Exception:
        return None


def _locale(lang_code):
    from calibre.spell import parse_lang_code
    try:
        return parse_lang_code(lang_code)
    except Exception:
        return None


def _shared(d, name, make):
    # calibre's load_dictionary reads the whole word list at each call, and one conversion uses the same dictionary many times.
    from calibre_plugins.pdf_ocr import conversion_cache
    try:
        files = tuple((st.st_size, st.st_mtime_ns) for st in map(os.stat, (d.dicpath, d.affpath)))
    except OSError:
        return make()
    return conversion_cache.get((name, d, files), make)


def _known_count(d, sample, log):
    from calibre.spell.dictionary import load_dictionary
    try:
        # The search tries each installed dictionary without a book language, so only the chosen one stays in the cache.
        recognized = load_dictionary(d).obj.recognized
        count = 0
        for w in sample:
            try:
                count += bool(recognized(w))
            except (UnicodeError, ValueError):
                pass
        return count
    except Exception as e:
        log.warn(f'PDF OCR: could not use the spelling dictionary {d.dicpath}: {e}')
        return -1


# Languages whose dictionary download failed in this process, so that one conversion does not try twice.
_failed_downloads = set()
FAILED_MARK_SECONDS = 24 * 3600


def _valid_dictionary(path):
    # calibre reads a dictionary folder by its locales file, so a folder without its .dic and .aff files must not stay.
    try:
        with open(os.path.join(path, 'locales'), encoding='utf-8') as f:
            locale = f.read().splitlines()[1]
        return all(os.path.getsize(os.path.join(path, locale + ext)) > 0 for ext in ('.dic', '.aff'))
    except (OSError, IndexError):
        return False


def _has_word_list(d):
    try:
        return os.path.getsize(d.dicpath) > 0 and os.path.getsize(d.affpath) > 0
    except (OSError, TypeError):
        return False


def _remove_broken(folder, nick):
    # An older version of this download could leave a folder with only its locales file.
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        try:
            with open(os.path.join(path, 'locales'), encoding='utf-8') as f:
                own = f.readline().strip() == nick
        except OSError:
            continue
        if own and not _valid_dictionary(path):
            import shutil
            shutil.rmtree(path, ignore_errors=True)


def _with_deadline(job, seconds):
    # A stalled connection can wait for hours, so the conversion goes on without the dictionary after the deadline.
    import threading
    done, error = threading.Event(), []

    def run():
        try:
            job()
        except Exception as e:
            error.append(e)
        finally:
            done.set()
    threading.Thread(target=run, daemon=True).start()
    if not done.wait(seconds):
        raise TimeoutError(f'no download after {seconds} seconds')
    if error:
        raise error[0]


def _download_dictionary(locale, log):
    # calibre's own Download dictionaries uses this catalog, function and nickname, so the result is an ordinary calibre dictionary.
    import tempfile
    import time
    from calibre.spell.dictionary import catalog_online_dictionaries, custom_dictionaries, get_dictionary
    from calibre.spell.import_from import import_from_online
    from calibre.utils.config import config_dir
    if locale.langcode in _failed_downloads:
        return None
    entries = [e for e in catalog_online_dictionaries() if e['primary_locale'].langcode == locale.langcode]
    if not entries:
        log.info(f'PDF OCR: the LibreOffice dictionaries have no dictionary for {locale.langcode}')
        return None
    entry = next((e for e in entries if e['primary_locale'].countrycode == locale.countrycode), entries[0])
    nick = 'online-' + entry['name']
    folder = os.path.join(config_dir, 'dictionaries')
    os.makedirs(folder, exist_ok=True)
    mark = os.path.join(folder, f".pdf_ocr_failed-{entry['name']}")
    if os.path.exists(mark) and time.time() - os.path.getmtime(mark) < FAILED_MARK_SECONDS:
        log.info(f"PDF OCR: the LibreOffice dictionary {entry['name']} gave no usable dictionary less than 24 hours "
                 "ago, so the plugin does not download it again yet")
        _failed_downloads.add(locale.langcode)
        return None
    lock = os.path.join(folder, '.pdf_ocr_download.lock')
    from calibre_plugins.pdf_ocr.downloads import release_lock, take_lock
    fd = take_lock(lock, log, 'spelling dictionary')
    if fd is None:
        # The other conversion installs the dictionary while this one waits, so the plugin looks for it again.
        custom_dictionaries(reread=True)
        d = get_dictionary(locale)
        return d if d is not None and _has_word_list(d) else None
    try:
        _remove_broken(folder, nick)
        custom_dictionaries(reread=True)
        d = get_dictionary(locale)
        if d is not None and _has_word_list(d):
            return d
        log.info(f"PDF OCR: the plugin downloads the spelling dictionary {entry['name']} from LibreOffice "
                 f"dictionaries ({entry['directory']}), as Edit book > Download dictionaries does")
        # calibre writes the locales file before it downloads the word list, so the download goes to a folder that calibre does not read.
        with tempfile.TemporaryDirectory(prefix='.pdf_ocr_download-', dir=folder) as tmp:
            _with_deadline(lambda: import_from_online(entry['directory'], nick, dest_dir=tmp), DOWNLOAD_SECONDS)
            good = [name for name in os.listdir(tmp) if _valid_dictionary(os.path.join(tmp, name))]
            if not good:
                with open(mark, 'w', encoding='utf-8') as f:
                    f.write(f"{entry['directory']}\n")
                log.warn(f"PDF OCR: the LibreOffice folder {entry['directory']} has no usable dictionary")
                _failed_downloads.add(locale.langcode)
                return None
            for name in good:
                os.replace(os.path.join(tmp, name), os.path.join(folder, name))
        custom_dictionaries(reread=True)
        from calibre_plugins.pdf_ocr import report
        report.note('spelling dictionary download', f"{entry['name']} from LibreOffice/dictionaries/{entry['directory']}")
    except Exception as e:
        log.warn(f'PDF OCR: could not download a spelling dictionary for {locale.langcode}: {e}')
        _failed_downloads.add(locale.langcode)
        return None
    finally:
        release_lock(fd, lock)
    d = get_dictionary(locale)
    return d if d is not None and _has_word_list(d) else None


def find_dictionary(lang_code, sample_words, log, download=True):
    # The book language selects the dictionary; without it, the dictionary that knows most of the text wins.
    from calibre.spell.dictionary import builtin_dictionaries, custom_dictionaries, get_dictionary
    sample = [w for w in dict.fromkeys(sample_words) if len(w) > 2][:200]
    if lang_code:
        locale = _locale(lang_code)
        d = get_dictionary(locale) if locale is not None else None
        if d is not None and not _has_word_list(d):
            # A dictionary without its word list knows no word, so the plugin replaces it as if it were not there.
            log.warn(f'PDF OCR: the spelling dictionary {d.name} has no word list, so the plugin '
                     + ('downloads it again' if download else 'does not use it'))
            d = None
        # The quality check of the finished book only reads an installed dictionary, and the repairs before it download one.
        if d is None and locale is not None and download:
            d = _download_dictionary(locale, log)
        if d is None:
            log.info(f"PDF OCR: no spelling dictionary for the book language {lang_code}")
            return None
        # A language can have one dictionary per script (Serbian), so the text selects among them.
        same = [x for x in list(custom_dictionaries()) + list(builtin_dictionaries())
                if x.primary_locale.langcode == locale.langcode]
        if len(same) > 1 and sample:
            # The chosen dictionary stays unless another one knows clearly more words, as for another script.
            counts = {x: _known_count(x, sample, log) for x in same}
            other = max(same, key=counts.get)
            # calibre can give a dictionary that matches only by a second locale, which is not in this list.
            if counts[other] - counts.get(d, -1) > 0.1 * len(sample):
                return other
        return d
    if not sample:
        return None
    best, best_count = None, len(sample) // 2
    for d in list(custom_dictionaries()) + list(builtin_dictionaries()):
        count = _known_count(d, sample, log)
        if count > best_count:
            best, best_count = d, count
    return best


def correct_html(path, lang_code, log, found=(False, None)):
    # Tesseract text is in calibre's HTML after the reflow, so only the text between the tags changes.
    with open(path, encoding='utf-8') as f:
        html = f.read()
    from calibre_plugins.pdf_ocr.repair.word_repair import body_text, script_traits
    # A script without spaces gives phrases, not words, to the dictionary.
    if not script_traits(body_text(html))[1]:
        log.info('PDF OCR: the script puts no spaces between words, so autocorrect does not run')
        return
    # An entity such as &amp; is markup too, so its letters must not change.
    parts = re.split(r'(<[^>]*>|&[#\w]+;)', html)
    texts = [p for p in parts if not p.startswith(('<', '&'))]
    try:
        # The paragraph joins sometimes found the dictionary already, and a second search is slow and logs again.
        d = found[1] if found[0] else find_dictionary(lang_code, [w for t in texts for w in WORD_RE.findall(t)], log)
        if d is None:
            log.info("PDF OCR: no spelling dictionary, so the OCR text has no spelling correction")
            return
        fixer = SpellFixer(d, log)
        fixer.count_words(texts)
        parts = [p if p.startswith(('<', '&')) else WORD_RE.sub(lambda m: fixer.fix_word(m.group(0)), p) for p in parts]
    except Exception as e:
        # A bug in the correction must not cost the OCR text of the book.
        log.warn(f"PDF OCR: spelling correction failed, so the OCR text stays as it is: {e}")
        return
    with open(path, 'w', encoding='utf-8') as f:
        f.write(''.join(parts))
    from calibre_plugins.pdf_ocr import report
    report.note('spelling dictionary (OCR words)', f'{fixer.name}: {fixer.fixed} of {fixer.unknown} unknown words corrected')
    log.info(f"PDF OCR: spelling dictionary {fixer.name}: {fixer.unknown} unknown words, {fixer.fixed} corrected")


# Without a suitable dictionary, the pages stay as OCR gave them.
def correct_pages(pages, lang_code, log):
    from calibre_plugins.pdf_ocr.repair.word_repair import script_traits
    # A script without spaces gives phrases, not words, to the dictionary.
    if not script_traits(' '.join(pages))[1]:
        log.info('PDF OCR: the script puts no spaces between words, so autocorrect does not run')
        return pages
    words = [w for p in pages for w in WORD_RE.findall(p)]
    try:
        d = find_dictionary(lang_code, words, log)
        if d is None:
            log.info("PDF OCR: no spelling dictionary, so the OCR text has no spelling correction")
            return pages
        fixer = SpellFixer(d, log)
    except Exception as e:
        log.warn(f"PDF OCR: spelling correction is not available: {e}")
        return pages
    try:
        fixer.count_words(pages)
        out = [fixer.fix(p) for p in pages]
    except Exception as e:
        # A bug in the correction must not cost the OCR text of the book.
        log.warn(f"PDF OCR: spelling correction failed, so the OCR text stays as it is: {e}")
        return pages
    from calibre_plugins.pdf_ocr import report
    report.note('spelling dictionary (OCR words)', f'{fixer.name}: {fixer.fixed} of {fixer.unknown} unknown words corrected')
    log.info(f"PDF OCR: spelling dictionary {fixer.name}: {fixer.unknown} unknown words, "
             f"{fixer.fixed} corrected ({fixer.suggested} from dictionary suggestions), "
             f"{fixer.joined} split words joined, {fixer.compounds} words kept with a hyphen, "
             f"{fixer.ambiguous} left because of equal candidates")
    return out
