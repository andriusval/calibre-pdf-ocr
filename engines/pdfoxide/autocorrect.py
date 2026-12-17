# The autocorrect of the PDFOxide text, which also joins the words that a line break split, because only PDFOxide gives plain page text.

import bisect
import re

from calibre_plugins.pdf_ocr.repair.spelling import WORD_RE, SpellFixer, find_dictionary

# A word, then the text up to the next word; a line break in the scan leaves "sody- bas" or "sody bas".
TOKEN_RE = re.compile(r"([^\W\d_]+(?:['\u2019][^\W\d_]+)*)([^\w]*)", re.UNICODE)
# One line break at most: an empty line between the parts is a paragraph break, not a split word.
JOIN_SEP_RE = re.compile(r'^[-\u00ac\u2010\u2011]?(?=\s)[ \t]*\n?[ \t]*\Z')
# OCR can give a not sign or a Unicode hyphen for the hyphen at the end of a line; an en dash is punctuation.
HYPHENS = set('-\u00ac\u2010\u2011')
# Polish, Czech, Portuguese and other languages repeat the hyphen of a compound on the next line: "biało- -czerwony".
REPEATED_HYPHEN_RE = re.compile(r'^-\s+-\Z')


def _hyphenator(locale):
    try:
        from calibre.utils.hyphenation.hyphenate import dictionary_for_locale
        from calibre.utils.localization import lang_as_iso639_1
        lang = lang_as_iso639_1(locale.langcode) or locale.langcode
        return dictionary_for_locale(f'{lang}_{locale.countrycode}' if locale.countrycode else lang)
    except Exception:
        return None


class PageFixer(SpellFixer):

    def __init__(self, dictionary):
        super().__init__(dictionary)
        self.hyphenator = _hyphenator(dictionary.primary_locale)
        self.breaks_cache = {}
        self.joined = self.compounds = 0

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
        fixer = PageFixer(d)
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
