# Repairs OCR words after any OCR engine: small repairs from the text layer, and words that OCR merged.

import collections
import difflib
import itertools
import math
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from html import unescape
from calibre_plugins.pdf_ocr.page.common import SAME_SHAPE

# A test on 65 book pages with EPUB text and on a full book allowed only small repairs; larger ones changed names.
MAX_EDITS = 2
MAX_LENGTH_CHANGE = 1
# A short OCR word, such as a list mark or an abbreviation, is too often a correct word that the dictionary does not know.
MIN_WORD_LENGTH = 3
SHORT_WORD = 4
ABBREVIATION_LENGTH = 3
# A PDF with fewer text layer words than this gives no useful comparison.
MIN_LAYER_WORDS = 50
# A merged word splits only if the book has its two words as a pair this often, as in "Ar jis" for "Arjis".
MIN_PAIR_COUNT = 2
# The most frequent words of the book with at most this many letters can stick to the next word.
FREQUENT_WORDS = 150
FREQUENT_LENGTH = 4
# Above this share of known words with a known rest, the first part is a prefix of the language and not a word.
PREFIX_SHARE = 0.125
# OCR glues two words only by chance, so a glued word occurs at most this often in the book.
MAX_GLUED_COUNT = 2
# A text layer can merge most pairs of two short words, such as "į jį", so one right pair for this many merged ones is enough.
GLUED_SHARE = 3
# Without a second text, the right pair must be this many times as frequent as the merged word.
SURE_PAIRS = 5
# A one-letter word that sticks to the next word is one of this many most frequent words of the book.
LETTER_WORDS = 30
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


def text_layer(pdf_path):
    # The word repairs and the quality check both need the text layer, so one conversion reads it only once.
    from calibre_plugins.pdf_ocr import conversion_cache
    return conversion_cache.pdf_output('text layer', pdf_path, lambda: read_text_layer(pdf_path))


def read_text_layer(pdf_path):
    # pdftotext also gives invisible text, which is the usual form of an OCR text layer.
    from calibre.ebooks.pdf.pdftohtml import PDFTOTEXT
    from calibre_plugins.pdf_ocr import conversion_cache
    from calibre_plugins.pdf_ocr.page.common import run_tool

    def run():
        with tempfile.TemporaryDirectory() as tdir:
            # As calibre does, a copy with a short name avoids problems with non-ASCII paths on Windows.
            conversion_cache.place_pdf(pdf_path, tdir)
            # pdftotext gives the same bytes on its standard output and in a file, so one run serves the route and this repair.
            try:
                return run_tool([PDFTOTEXT, '-q', '-enc', 'UTF-8', 'src.pdf', '-'], cwd=tdir)
            except RuntimeError:
                return None
    raw = conversion_cache.pdf_output('pdftotext', pdf_path, run)
    if raw is None:
        return ''
    text = conversion_cache.text(raw)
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
            if (a != b and len(a) >= MIN_WORD_LENGTH and not a[0].isupper() and not (b[0].isupper() and a[0] == b[0].lower()) and abs(len(a) - len(b)) <= MAX_LENGTH_CHANGE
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



def frequent_splits(ocr, texts, layer, recognized, suggest):
    # OCR can glue a frequent short word to the next word, as in "irjausdama", and the pair can be too rare for split_repairs.
    counts = collections.Counter(w.lower() for w in ocr)
    pairs = collections.Counter(zip([w.lower() for w in ocr], [w.lower() for w in ocr[1:]]))
    common = [w for w, _ in counts.most_common(FREQUENT_WORDS)]
    firsts = {w for w in common if len(w) <= FREQUENT_LENGTH}
    known = [w for w in counts if len(w) >= 4 and recognized(w)]
    layer_words = {w.lower() for w in layer}
    shares = {}
    plain = ' '.join(texts)
    # A one-letter word, such as "o" or "į", is very frequent and stands without a period, unlike the initial of an abbreviation.
    letters = set()
    for w in common[:LETTER_WORDS]:
        if len(w) == 1:
            # The capital initial of a name counts too, because the word counts of the book are in lower case.
            bare = len(re.findall(r'(?<![\w.])' + re.escape(w) + r'(?=\s)', plain, re.I))
            if bare and bare >= 2 * len(re.findall(r'(?<![\w.])' + re.escape(w) + r'\.', plain, re.I)):
                letters.add(w)

    def prefix(part):
        # A first part that starts many known words of the book before a known rest is a prefix, such as "iš" in "išeiti".
        if part not in shares:
            starts = [w for w in known if w.startswith(part) and len(w) - len(part) >= 2]
            shares[part] = sum(recognized(w[len(part):]) for w in starts) / max(1, len(starts))
        return shares[part] >= PREFIX_SHARE
    repairs = {}
    for n, w in enumerate(ocr):
        low = w.lower()
        # A capital can start a name, and a word that the book repeats or that the text layer has is a real word.
        if (len(w) == 3 and w[0].islower() and (counts[low] <= MAX_GLUED_COUNT or GLUED_SHARE * pairs[low[0], low[1:]] >= counts[low]) and low[0] in letters and low[1:] in common
                and low not in layer_words and not recognized(w) and recognized(w[0]) and recognized(w[1:])):
            # Hunspell offers no split for a short word, so two frequent words of the book decide alone.
            repairs[n] = f'{w[0]} {w[1:]}'
            continue
        if (len(w) < 4 or not w[0].islower() or '-' in w or counts[low] > MAX_GLUED_COUNT or low in layer_words
                or recognized(w)):
            continue
        splits = [i for i in range(1, min(FREQUENT_LENGTH, len(w) - 2) + 1) if low[:i] in firsts and recognized(w[i:])]
        if len(splits) != 1:
            continue
        a, b = w[:splits[0]], w[splits[0]:]
        # The rest must stand alone in the book, and a one-letter first part goes only before a frequent word.
        if not counts[b.lower()] or len(a) < 2 and (b.lower() not in common or a.lower() not in letters) or prefix(a.lower()):
            continue
        # A real word that the dictionary does not know gets a word of one piece as its first suggestion.
        if list(suggest(w))[:1] == [f'{a} {b}']:
            repairs[n] = f'{a} {b}'
    return repairs


# Two words with a comma but no space between them; a number, an address or a one-letter mark is no such pair.
GLUED_COMMA_RE = re.compile(r'(?<![\w@/.,-])([^\W\d_]{2,}),(?=([^\W\d_]{2,})(?![\w@/]))', re.UNICODE)
# The end of a sentence without a space after it; a file name, an address and a call in code are no such pair.
GLUED_SENTENCE_RE = re.compile(r'(?<![\w@/.,-])([^\W\d_]{3,})(\.{3}|[.!?…])(?=([^\W\d_]{2,})(?![\w@/(\[]|\.\w))')
CALL_RE = re.compile(r'[^\W\d_]{2,}\.[^\W\d_]{2,}\(')
CODE_RE = re.compile(r'://|[^\W\d_]\.[^\W\d_]+\s*[=;{]')
YEAR_RANGE_RE = re.compile(r'(?<![\w.,:/–—-])(?<!\d )([12](?: ?\d){3}) ?([—–-]) ?([12](?: ?\d){3})(?! ?\d)(?!\w)', re.ASCII)
LONGEST_RANGE = 150
SLASH_RE = re.compile(r'(?<=\s)//?(?=\s)')
# The marks of italic text can stand between the "H" and the words beside it.
SLASH_H_RE = re.compile(
    r'(?<![^\W_])(?P<letter>[^\W\d_]{1,40})(?P<mark>[.,;!?…)“”"»]{0,3}(?:</(?:i|b|em|strong|span)>)*)(?P<gap>\s(?:</?(?:i|b|em|strong|span)\b[^<>]*>)*)(?P<read>H|II|ll)'
    r'(?P<after>(?:</?(?:i|b|em|strong|span)\b[^<>]*>)*\s(?:</?(?:i|b|em|strong|span)\b[^<>]*>)*(?=[„“"«]?(?P<word>[^\W\d_]{2,})))')
# The slashes of a quoted poem or of one journal repeat, so another one near the place or before the same word shows them.
SLASH_NEAR = 80
SLASH_WORD_RE = re.compile(r'(?<=\s)//\s(?:</?(?:i|b|em|strong|span)\b[^<>]*>)*[„“"«]?([^\W\d_]{3,})')
BLOCK_TAG_RE = re.compile(r'<(?:/?(?:p|div|li|td|h\d|blockquote)|br)\b')
# The word before another Roman number of the book, such as "tomas" or "act", can have its "II" too.
NUMBERED_RE = re.compile(r'(?<![^\W_])([^\W\d_]{1,40})[.,]?\s(?:I|III|IV|VI{0,3}|IX|X)(?![^\W_])')
# A source without a year repeats after this many titles, but a vitamin or a musical key has one or two words before it.
SLASH_TITLES = 3
STEM_LETTERS = 3
SOURCE_YEAR_RE = re.compile(r'(?:(?!</?(?:p|div|li|td|h\d)\b).){0,90}?[.–—-](?:</?(?:i|b|em|strong|span)\b[^<>]*>)*\s+(?:</?(?:i|b|em|strong|span)\b[^<>]*>\s*)*(?:1[89]|20)\d\d\b', re.S)
SLASH_COUNT = 3
# The book has a word this many times in small letters for each capital form that lost its mark.
CAPITAL_MARK_COUNT = 3
# More capitals with a possible mark give too many forms to test.
MARKED_CAPITALS = 6
SHEETS_RE = re.compile(r'(\b(?:[Ss][ąa]l\.\s*sp(?:aud)?|[Aa]psk\.\s*leid)\.\s*)[1IL|]([.,])(?!\d)')
# A mark alone between two words, or a star or a caret at the end of the first one.
SPECK_RE = re.compile(r'(?<![^\s„“"(«])(?P<before>[^\W\d_]{2,})(?P<comma>,?)(?:\s(?P<mark>[■□▪•^*.])|(?P<glued>[*^]))\s(?=(?P<after>[^\W\d_]{2,})(?![^\W_]))')
# A speck that touches a dash, or that touches the second of two words.
GLUED_SPECK_RE = re.compile(
    r'(?:(?P<dash>[—–])(?P<mark>[•■□^])|(?P<mark2>[•■□^])(?P<dash2>[—–]))(?=\s+[^\W\d_])'
    r'|(?<![^\s„“"(«])(?P<before>[^\W\d_]{2,})(?P<comma>,?)\s(?P<mark3>[•■□^])(?P<after>[^\W\d_]{2,})(?![^\W_])')
# A tag, a quote mark, a comma or a dot before quoted words, or a star after a word.
QUOTE_PART_RE = re.compile(
    r'<[^>]*>|[„“”]|(?<![^\s(—–>])(?<![.„]\s)(?:,\.|[,.])(?=[^\W\d_][^„“”"«»<]{0,80}(?<!\s)[“”])'
    r'|(?<=[^\W_])\*{1,2}(?![*\w]|\.\w)')
PARAGRAPH_RE = re.compile(r'<p\b[^<>]*>\Z')
OPENS_RE = re.compile(r'(?:<[^<>/][^<>]*>)*[^\W_]')
QUOTE_LENGTH = 80
QUOTE_COUNT = 5
BRACE_RE = re.compile(r'(?<![^\s„“"(«])\{(?:(?P<word>[^\W\d_]{2,})(?![^\W_])|(?=\s(?P<next>[^\W\d_]{2,})))')
# A list in a row and a formula have few words for each mark, and a sentence has many.
SPECK_WORDS = 10
# A shorter word before a lone dot can be an abbreviation.
SPECK_DOT = 4
STAR_NOTE_RE = re.compile(r'(?:<(?:p|li|div|aside|td)\b[^>]*>(?:\s|<(?!/?(?:p|li|div|aside|td)\b)[^>]*>)*|[(\[]|[.:;]\s)\*')
INNER_I_RE = re.compile(r'(?<![^\s„“"(«])(?P<before>[^\W\d_]{2,})\s(?P<word>I[^\W\d_]{1,2})(?![^\W_])')
INNER_I_SHARE = 0.02
ORDINAL_START_RE = re.compile(r'\d[-–]$')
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
# calibre joins a line that ends with a dash after a space, or the next line that starts with a dash, without a space.
SPACED_DASH_RE = re.compile(r'(\s[-–—])((?:<[^>]*>)*)(?=' + WORD + ')', re.UNICODE)
GLUED_DASH_RE = re.compile(r'([.!?…])((?:<[^>]*>)*)([-–—])(?=\s)')
# A hyphen between spaces, or before a space at the start of a paragraph or a line, is a dash in the printed book.
SPACED_HYPHEN_RE = re.compile(r'(?<=\s)[-–—](?=\s|$)')
START_HYPHEN_RE = re.compile(r'(<(?:p|li|div|h[1-6]|br)\b[^>]*>(?:\s|<(?:[bi]|span)\b[^>]*>)*)[-–—](?=\s)')
# These languages set the em dash, and most other languages, such as Lithuanian, German and Polish, set the en dash.
EM_DASH_LANGS = {'ru', 'rus', 'uk', 'ukr', 'be', 'bel', 'bg', 'bul', 'sr', 'srp', 'mk', 'mkd', 'es', 'spa', 'pt', 'por'}
CAPITAL_SPLIT_RE = re.compile(r'(?<![\w-])([^\W\d_]+)-([^\W\d_])([^\W\d_]+)(?![\w-])', re.UNICODE)
ROMAN_RE = re.compile('[IVXLCDM]+')
# A table cell, a title or a printed word list can keep the space of a line end after the hyphen.
SPACED_SPLIT_RE = re.compile(r'(?<![\w-])([^\W\d_]{2,})[' + HYPHENS + r']\s+([^\W\d_]{2,})(?![\w-])', re.UNICODE)
SYLLABLE_RE = re.compile(r'[^\W\d_][' + HYPHENS + r']\s+$', re.UNICODE)
SYLLABLE_ROOM = 10
# These capitals have the shape of their small letter too, but their accent is a part of the letter.
SAME_SHAPE_OTHER = 'ØŒ'
# A word of letters only, so that a part of a split word has no digit or hyphen.
LAYER_WORD_RE = re.compile(r'(?<![\w-])[^\W\d_]+(?![\w-])', re.UNICODE)
# Two words with one space between them, also when the second word starts the next pair.
PAIR_RE = re.compile(r'(?<![^\W\d_])([^\W\d_]+) (?=([^\W\d_]+))')
# A pair with a space this many times, and this many times as often as in one word, is the spelling of the book.
PRINTED_PAIRS, PRINTED_SHARE = 10, 5
# A split word that the book has nowhere else joins only with parts and a length that a name or a foreign phrase seldom has.
LAYER_PART_LETTERS = 3
LAYER_STEM_LETTERS = 5
LAYER_WORD_LETTERS = 6
# These characters have the shape of the copyright sign for OCR.
COPYRIGHT_LOOKS = '[O06EGCQ@]'
COPYRIGHT_WORD_RE = re.compile(r'\b((?:Copyright|COPYRIGHT)\s+)' + COPYRIGHT_LOOKS + r'(?=\s)')
COPYRIGHT_SIGNAL_RE = re.compile(r'©|\bISBN\b|\b(?:Copyright|COPYRIGHT)\b')
# The lines of a copyright page are at most this many paragraphs from a sign, an ISBN or the word Copyright.
COPYRIGHT_NEAR = 5
# A copyright line starts a paragraph, a line or the text after a year, and it has a name and ends with a year.
COPYRIGHT_LINE_RE = re.compile(r'((?:<p\b[^>]*>|<br\b[^>]*>)(?:\s*<span\b[^>]*></span>)*\s*|\d\s+)' + COPYRIGHT_LOOKS + r' (?=[^\W\d_„"«][^<©]{0,120}?,\s*(?:1[89]|20)\d\d(?:\s*<|\s+ISBN|\s+'
                               + COPYRIGHT_LOOKS + r'\s))')
# A small letter alone between two words, so that an initial, a list mark or letter-spaced text stays.
LONE_LETTER_RE = re.compile(r'(?:(?<=[^\W\d_]{2} )|(?<=[^\W\d_]{2}[,;] ))([^\W\d_]|\|)(?= [^\W\d_]{2})', re.UNICODE)
LONE_LETTER_COUNT = 20
LONE_LETTER_SHARE = 2
VARIABLE_SHARE = 5
# A line with a bar and at most this many words can be a title or a running head.
BAR_WORDS = 6
# A vowel always follows the letter "j" inside a word, so a "j" without a vowel can be a misread letter.
HARD_J_RE = re.compile(r'j(?![aeiouyąęėįųūóéáíúäöüőűôâêîăåæøœ])', re.I)
# The exclamation mark in many types looks like the letter "l", and a new sentence, a dash or a quote mark follows it.
EXCLAMATION_RE = re.compile(r'(?<=[^\W\d_][ ,])( ?)([^\W\d_]{3,})l(?=["“”»]?(?:\s*$|\s+[—–-]\s|\s+["„«]?([^\W\d_])))', re.UNICODE)
# Many words of some languages end in "l", so the rule is only for a book where almost no known word does.
L_ENDINGS = 0.005
# The capital letters of Latin and Cyrillic that have the shape of a digit.
DIGIT_LETTERS = {'0': 'OО', '1': 'IĮL', '2': 'ZŽ', '3': 'З', '4': 'AЧ', '5': 'SŠ', '6': 'GБ', '8': 'BВ'}
# A shorter word with a digit can be a code, such as "H2O" or "B2B", and more digits are a number.
CAPITAL_LETTERS = 3
CAPITAL_DIGITS = 2
FIRST_DIGITS = '02'
CAPITAL_DIGIT_RE = re.compile(r'(?<![\w.,/-])[^\W_]*\d[^\W_]*(?![\w/])')
# The pieces of a spaced title are short, so a longer piece is a word also when the dictionary does not know it.
HEADING_RE = re.compile(r'<h[1-6]\b[^>]*>.*?</h[1-6]>', re.DOTALL)
SPACED_RE = re.compile(r'(?<![\w.’\'-])[^\W\d_]+(?: [^\W\d_]+)+(?![\w’\'-])')
SPACED_WORD = 5
# The text must have a one-letter word, such as "o" or "a", this many times, and more often than the pieces of split words.
LONE_WORD_COUNT = 5
LONE_WORD_SHARE = 0.002
# A word of the dictionary that the text does not have costs this much more than a word that it has once.
UNSEEN_COST = 3.0
# The best way must be this much cheaper than the next one, about three times as probable.
CLEAR_COST = 1.0
SPACED_PIECES = 40
# The letters and digits of a run with single spaces between them.
SPACED_TEXT_RE = re.compile(r'(?<![\w.’\'-])[^\W_]+(?: [^\W_]+)+')
# Wide gaps make thin letters look alike, so these signs are one letter in the comparison with the words of the book.
SPACED_SHAPES = str.maketrans('1lj|ı058', 'iiiiiosb')
# A word of the book has this many letters and places, so that it shows how to join the pieces.
SPACED_LETTERS = 3
SPACED_COUNT = 3
# Letter pairs that OCR often mixes by their shape, so a change between them can repair a word.
SHAPE_PAIRS = ('lt', 'li', 'lf', 'ir', 'tf', 'ce', 'co', 'gq', 'gp', 'gy', 'pq', 'vy', 'un', 'nh', 'hb', 'mn')
# The repaired word must be a word of the book at other places, so that the repair has an example in the book.
SHAPE_COUNT = 2
# A stretch between two anchors this large gets difflib's quick heuristic, so that a book without anchors takes seconds.
MAX_EXACT_STRETCH = 2000 * 2000
# Old books have a thin space inside an ellipsis, and a text layer gives it as a normal space.
SPACED_DOTS_RE = re.compile(r'(?<=[^\s.…])([.!?])(?=\s|\.\s)\s?\.\s?\.(?!\s?[.…])')
# The dots of a contents line lead to its page number.
LEADERS_RE = re.compile(r'[.…]\s*\d{1,4}\s*$')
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
    body = re.split(r'<body\b[^>]*>', html, maxsplit=1)[-1]
    return unescape(re.sub(r'<[^>]*>', ' ', body))


def _split_body(html):
    # Returns the part up to the body tag and the body, because the repairs must not change the head of the HTML.
    parts = re.split(r'(<body\b[^>]*>)', html, maxsplit=1)
    return ''.join(parts[:-1]), parts[-1]


def _text_only(body, fix):
    # Only the text between tags changes, so that no attribute value or URL changes.
    return ''.join(p if p.startswith('<') else fix(p) for p in re.split(r'(<[^>]*>)', body))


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


def _space_dashes(body):
    # The repair skips the inside of tags, so that no attribute value gets a space.
    def outside(sub):
        return lambda m: m.group(0) if m.string.rfind('<', 0, m.start()) > m.string.rfind('>', 0, m.start()) else sub(m)
    body = SPACED_DASH_RE.sub(outside(lambda m: f'{m.group(1)} {m.group(2)}'), body)
    return GLUED_DASH_RE.sub(outside(lambda m: f'{m.group(1)}{m.group(2)} {m.group(3)}'), body)


def join_splits(html, recognized, inner_hyphens=True):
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
        glue = m.string[m.end(1)] == '\xad'
        if glue:
            # A soft hyphen of the text layer split this word, and calibre removes it later or removed it.
            if mark or quote or not joins(a, b):
                return m.group(0)
        # A quote can open a new paragraph, so a paragraph that starts with one stays apart.
        if quote and not glue:
            return m.group(0)
        if not glue and not (mark and mark in HYPHENS) and len(re.sub(r'<[^>]*>', '', m.string[start:m.end(1)])) < MIN_JOIN_CHARS:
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
    head, body = _split_body(html)
    # A match takes the first word of the next paragraph, so a chain of splits needs more than one pass.
    for _ in range(5):
        result = PARA_SPLIT_RE.sub(para, body)
        if result == body:
            break
        body = result
    body = _space_dashes(body)
    if not inner_hyphens:
        return head + body, counts
    return head + _text_only(body, lambda p: INNER_HYPHEN_RE.sub(inner, p)), counts


def dash_mark(lang_code):
    primary = re.split(r'[+_-]', (lang_code or '').lower())[0]
    return '—' if primary in EM_DASH_LANGS else '–'


def set_dashes(html, mark, measured=False):
    head, body = _split_body(html)
    # Without a measure of the book, a dash that OCR read stays, and only the hyphens change.
    def dash(m, start=''):
        return start + mark if measured or m.group(0)[-1] == '-' else m.group(0)
    body = START_HYPHEN_RE.sub(lambda m: dash(m, m.group(1)), body)
    return head + _text_only(body, lambda p: SPACED_HYPHEN_RE.sub(dash, p))


def fix_copyright(html):
    # OCR reads the sign as a letter or a digit of a similar shape, after "Copyright" or before a name and a year.
    head, body = _split_body(html)
    body, count = COPYRIGHT_WORD_RE.subn(lambda m: m.group(1) + '©', body)
    paras = list(re.finditer(r'<p\b[^>]*>.*?</p>', body, re.S))
    signals = [bool(COPYRIGHT_SIGNAL_RE.search(m.group(0))) for m in paras]
    out, last = [], 0
    for i, m in enumerate(paras):
        # Only the copyright page has these lines, so a poem title or a footnote with a year elsewhere stays.
        if not any(signals[max(0, i - COPYRIGHT_NEAR):i + COPYRIGHT_NEAR + 1]):
            continue
        new, n = COPYRIGHT_LINE_RE.subn(lambda x: x.group(1) + '© ', m.group(0))
        out += [body[last:m.start()], new]
        last, count = m.end(), count + n
    return head + ''.join(out) + body[last:], count


def repair_dashes(index, lang_code, log, model=None):
    # A dash only makes the text easier to read, so an error keeps the hyphens.
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        # The width of the printed dashes decides, and the language decides only for a book without measures.
        mark = None
        if model is not None:
            from calibre_plugins.pdf_ocr.model.model_html import dash_mark as measure
            mark = measure(model)
        new = set_dashes(html, mark or dash_mark(lang_code), measured=bool(mark))
        count = sum(a != b for a, b in zip(html, new))
        new, signs = fix_copyright(new)
        if new != html:
            write(index, new)
        log.info(f'PDF OCR: {count} hyphens between spaces are dashes, {signs} copyright signs repaired')
        return count
    except Exception as e:
        log.warn(f'PDF OCR: the dash repair failed, so the hyphens stay: {e}')
        return 0


def close_ellipses(html):
    # Only three marks together are an ellipsis, so a longer row of dots and a contents line stay.
    head, body = _split_body(html)
    count = 0

    def close(m):
        nonlocal count
        if LEADERS_RE.search(re.sub(r'<[^>]*>', '', m.group(0))):
            return m.group(0)
        new, found = '', 0
        for part in re.split(r'(<[^>]*>)', m.group(0)):
            part, n = (part, 0) if part.startswith('<') else SPACED_DOTS_RE.subn(r'\1..', part)
            new, found = new + part, found + n
        count += found
        return new
    return head + re.sub(r'<(p|h[1-6]|li)\b[^>]*>.*?</\1>', close, body, flags=re.S), count


def repair_ellipses(index, log):
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        new, count = close_ellipses(html)
        if count:
            write(index, new)
        log.info(f'PDF OCR: {count} ellipses with a space inside are closed')
        return count
    except Exception as e:
        # The spaces only look bad, so an error keeps them.
        log.warn(f'PDF OCR: the ellipsis repair failed, so the spaces stay: {e}')
        return 0


def join_capital_splits(html, recognized, line_splits):
    # A split word in capitals keeps its hyphen, and so does a word with a false capital that OCR read at a line start.
    count = 0
    compound = _compounds(html)

    def known(word):
        # A dictionary has names and German nouns only with a capital.
        return recognized(word.lower()) or recognized(word.capitalize())

    def capitals(a, b):
        # Two Roman numbers are a range, such as "XV-XVI".
        return len(a) > 1 and not (ROMAN_RE.fullmatch(a) and ROMAN_RE.fullmatch(b)) and known(a + b) and not (known(a) and known(b))

    def join(m):
        nonlocal count
        a, cap, rest = m.groups()
        # A hyphen inside a line belongs to a compound, such as "Schiller-Straße", so only a split at a line end can join.
        if m.group(0) not in line_splits or not cap.isupper() or recognized(m.group(0)) or compound(a, cap + rest, m.group(0)):
            return m.group(0)
        if a.isupper() and rest.isupper() and capitals(a, cap + rest):
            count += 1
            return a + cap + rest
        b = cap.lower() + rest
        # A word that the dictionary has only with its capital is a name.
        if recognized(cap + rest) and not recognized(b):
            return m.group(0)
        same = unicodedata.normalize('NFD', cap)[0] in SAME_SHAPE or cap in SAME_SHAPE_OTHER
        # Another capital is seldom an OCR error, and a lost line can be there, so no part must be a word, as in "žmo-Nių".
        if not a[-1].islower() or not rest.islower() or not recognized(a + b) or (recognized(a) and recognized(b) if same else recognized(a) or recognized(b)):
            return m.group(0)
        count += 1
        return a + b
    head, body = _split_body(html)
    return head + _text_only(body, lambda p: CAPITAL_SPLIT_RE.sub(join, p)), count


def _compounds(html):
    # Gives a test that tells if the book writes a word with its hyphen at least as often as without it, as in join_splits.
    plain = re.sub(r'<[^>]*>', ' ', html)
    words = collections.Counter(w.lower() for w in LETTERS_RE.findall(plain))
    exact = collections.Counter(m.group(0) for m in INNER_HYPHEN_RE.finditer(plain))
    hyphened = collections.Counter()
    for word, n in exact.items():
        hyphened[word.lower()] += n

    def compound(a, b, split=''):
        # The split itself is no proof of a compound.
        others = hyphened[f'{a}-{b}'.lower()] - exact[split]
        return others > 0 and others >= words[(a + b).lower()]
    return compound


def join_spaced_splits(html, recognized):
    # The lines of a table cell or a title have no join of their own, so a split word keeps its hyphen and a space.
    count = 0
    compound = _compounds(html)

    def join(m):
        nonlocal count
        a, b = m.groups()
        # A word after the hyphen can end a suspended compound, as in "kinder- en jeugdboeken", also when the first part is no word.
        if not a[-1].islower() or not b.islower() or not recognized(a + b) or recognized(b) or compound(a, b):
            return m.group(0)
        # A language book can show all syllables of a word, as in "va- ka- ras".
        if SYLLABLE_RE.search(m.string[max(0, m.start() - SYLLABLE_ROOM):m.start()]):
            return m.group(0)
        count += 1
        return a + b
    head, body = _split_body(html)
    return head + _text_only(body, lambda p: SPACED_SPLIT_RE.sub(join, p)), count


def join_spaced_titles(html, recognized):
    # A title in spaced capitals comes in pieces, such as "P IR M IE", and the words of the book show how to join them.
    head, body = _split_body(html)
    # The pieces of the titles themselves are no words, and an initial is no one-letter word.
    words = [w for w in LETTERS_RE.findall(body_text(HEADING_RE.sub(' ', body))) if len(w) > 1 or w.islower()]
    counts, joined = collections.Counter(w.lower() for w in words), 0
    total = math.log(len(words) + 1)

    def cost(word, piece):
        # A frequent word costs little, so "DER BERG RUFT" wins against "DERBER GRUFT".
        count = counts[word.lower()]
        if len(word) == 1:
            return total - math.log(count) if count >= max(LONE_WORD_COUNT, LONE_WORD_SHARE * len(words)) else None
        long = len(word) >= SPACED_WORD
        # The text can be in pieces too, so only the dictionary shows a word, but a long piece can be a name.
        if not (recognized(word.lower()) or recognized(word.capitalize()) or piece and long):
            return None
        if count:
            return total - math.log(count)
        # A short word that the text does not have, such as "ETA", is too often a chance.
        return total + UNSEEN_COST if piece or long else None

    def fix(m):
        nonlocal joined
        pieces = m.group(0).split(' ')
        letters = all(len(p) == 1 for p in pieces)
        if len(pieces) > SPACED_PIECES or not letters and not all(p.isupper() for p in pieces):
            return m.group(0)
        odd = [p for p in pieces if cost(p, True) is None]
        # One odd letter can be a number or a name, as in "KNYGA I" or "PLAN B".
        if not odd or len(odd) == 1 and len(odd[0]) == 1 or all(_roman_piece(p) for p in odd):
            return m.group(0)
        # The two cheapest ways up to each place, so that two equal ways leave the title as it is.
        ways = [[(0.0, [])]]
        for end in range(1, len(pieces) + 1):
            found = []
            for start in range(end):
                word = ''.join(pieces[start:end])
                # Two initials, as in "T S ELIOT", are no word.
                short = end - start == 2 and len(word) == 2 and not letters
                price = cost(word, end - start == 1) if ways[start] and not short else None
                if price is not None:
                    found += [(price + before, done + [word]) for before, done in ways[start]]
            ways.append(sorted(found, key=lambda way: way[0])[:2])
        best = ways[-1]
        if not best or len(best) == 2 and best[1][0] - best[0][0] < CLEAR_COST:
            return m.group(0)
        new = best[0][1]
        joins = len(pieces) - len(new)
        # One join can be chance, and single letters do not show the word ends, so the text must have these words too.
        if joins == 0 or (joins == 1 or letters and len(new) > 1) and not all(w in pieces or counts[w.lower()] for w in new):
            return m.group(0)
        joined += joins
        return ' '.join(new)
    return head + HEADING_RE.sub(lambda h: re.sub(r'(?<=>)[^<>]+', lambda t: SPACED_RE.sub(fix, t.group(0)), h.group(0)), body), joined


def _plain(word):
    return ''.join(unicodedata.normalize('NFD', c)[0] for c in word)


def _shape(letter):
    # Letters with one shape in spaced type, such as "l", "1", "i" and "j", give the same letter, and marks do not count.
    return unicodedata.normalize('NFD', letter.lower())[0].translate(SPACED_SHAPES)


def join_spaced_words(html, recognized):
    # A name in spaced type comes in pieces, such as "T e1he imas", and other places of the book show the word.
    head, body = _split_body(html)
    found = LETTERS_RE.findall(body_text(html))
    counts, known, joined = collections.Counter(w.lower() for w in found), collections.defaultdict(list), 0
    for word, n in counts.items():
        if n >= SPACED_COUNT and len(word) >= SPACED_LETTERS:
            known[''.join(map(_shape, word))].append(word)
    longest = max(map(len, known), default=0)
    forms = collections.defaultdict(collections.Counter)
    for word in found:
        if word[0].isupper() and not word.isupper():
            forms[word.lower()][word] += 1

    def usual(piece):
        if len(piece) == 1:
            return piece.isalpha() and counts[piece.lower()] >= max(LONE_WORD_COUNT, LONE_WORD_SHARE * len(found))
        return piece.isalpha() and (counts[piece.lower()] >= LONE_WORD_COUNT or recognized(piece) or recognized(piece.lower()))

    def word_known(text):
        return recognized(text) or recognized(text.lower())

    def spelled(raw, own):
        # Two names side by side have no letter alone, no digit and no capital inside a piece.
        if all(len(p) > 1 and p.isalpha() and (p.isupper() or p[1:].islower()) for p in own) and any(p[0].isupper() for p in own[1:]):
            return None
        digits = sum(map(str.isdigit, raw))
        # A move in chess or a unit is short, and the letters of an answer or of a spelled word stand alone.
        if len(raw) < SPACED_WORD and (digits or all(len(p) == 1 for p in own) and not (raw[0].isupper() and raw[1:].islower())) or 2 * digits >= len(raw):
            return None
        # A number beside a word belongs to the text, as in "P a r t 5".
        for number, rest in ((own[0], raw[len(own[0]):]), (own[-1], raw[:-len(own[-1])])):
            if number.isdigit() and (rest.lower() in counts or word_known(rest)):
                return None
        if not digits and word_known(raw):
            return raw
        # An unknown word in small letters can be an OCR error that the book has a few times.
        words = [w for w in known[''.join(map(_shape, raw))] if raw[0].isupper() or recognized(w)]
        if not words:
            return None
        word = max(words, key=lambda w: (sum(x == y for x, y in zip(w, raw.lower())), counts[w]))
        # OCR loses marks but makes only the tail of "į", and another mark on the last letter is often another case.
        seen = raw.lower().replace('į', 'i')
        if _plain(word) == _plain(seen) and (raw.isupper() or word[-1] != raw[-1].lower() != 'į' or any(x != y and x == _plain(x) for x, y in zip(word, seen))):
            return raw
        if 2 * sum(map(str.isupper, raw)) > len(raw) - digits:
            return word.upper()
        # The usual form of a name keeps its capitals, as in "MacDonald".
        return forms[word].most_common(1)[0][0] if raw[0].isupper() and forms[word] else word[0].upper() + word[1:] if raw[0].isupper() else word

    def words_from(pieces, odd):
        # Gives (number of pieces, words) of the longest row of known words that ends at the end of a piece.
        letters, ends = ''.join(pieces), list(itertools.accumulate(map(len, pieces)))
        starts = [0, *ends[:-1]]
        shape, ways, best = ''.join(map(_shape, letters)), {0: []}, None
        for a in range(len(letters)):
            # A word can start inside a piece, as in "FonT elheimas".
            if a not in ways or a not in starts and not (letters[a].isupper() and letters[a - 1].islower()):
                continue
            for b in range(a + SPACED_LETTERS, min(len(letters), a + longest) + 1):
                own = [k for k, (start, end) in enumerate(zip(starts, ends)) if start < b and end > a]
                raw = letters[a:b]
                if len(own) == 1 and len(pieces[own[0]]) == b - a:
                    word = raw if not odd[own[0]] else None
                # Two pieces that are no words show that the type is spaced, because a single one can be a misread word.
                elif shape[a:b] in known and sum(odd[k] for k in own) >= 2 and (b - a >= SPACED_WORD or len(own) >= SPACED_LETTERS or b not in ends):
                    word = spelled(raw, [pieces[k] for k in own])
                else:
                    word = None
                if word and (b not in ways or len(ways[a]) + 1 < len(ways[b])):
                    ways[b] = [*ways[a], word]
        for n, end in enumerate(ends, 1):
            if end in ways and ways[end] != pieces[:n]:
                best = n, ways[end]
        return best

    def fix(m):
        nonlocal joined
        # The last piece can be the start of a word such as "don't".
        if re.match(r"[’'-]?\w", m.string[m.end():m.end() + 2]):
            return m.group(0)
        pieces = m.group(0).split(' ')
        # A piece with a digit among letters counts as two, as in "Te1h eimas".
        odd = [0 if usual(p) else 2 if not p.isalpha() and not p.isdigit() else 1 for p in pieces]
        out, k = [], 0
        while k < len(pieces):
            # A usual word can be the first piece, as in "me l i enė", and then the next piece is no word.
            way = words_from(pieces[k:k + SPACED_PIECES], odd[k:k + SPACED_PIECES]) if sum(odd[k:k + 3]) >= 2 and any(odd[k:k + 2]) else None
            out += way[1] if way else [pieces[k]]
            joined += bool(way)
            k += way[0] if way else 1
        return ' '.join(out)
    return head + _text_only(body, lambda p: SPACED_TEXT_RE.sub(fix, p)), joined


def _roman_piece(piece):
    return set(piece) <= set('IVX')


def join_layer_splits(html, recognized, scans=frozenset()):
    # A text layer can hold a space inside a word, as in "tu ri", because its letters have their own places on the page.
    head, body = _split_body(html)
    plain = body_text(html)
    counts = collections.Counter(w.lower() for w in LETTERS_RE.findall(plain))
    pairs = collections.Counter((a.lower(), b.lower()) for a, b in PAIR_RE.findall(plain))
    joined = 0

    def printed(a, b):
        # A font can make the same error each time, as in "V ilnius", and then no part is a word or a name.
        if min(len(a), len(b)) == 1 or not (recognized(a) or recognized(b) or b[0].isupper()):
            return False
        # Other layer errors come at random, so a pair that the book nearly always has in two words is its spelling.
        n = pairs[a.lower(), b.lower()]
        return n >= PRINTED_PAIRS and n >= PRINTED_SHARE * counts[(a + b).lower()]

    def unknown_part_is_safe(part, other):
        # A part with a capital can be a name, and an unknown part beside a real word needs more letters, as in "ber tai".
        return recognized(part) or part.islower() and len(part) >= (LAYER_STEM_LETTERS if recognized(other) else LAYER_PART_LETTERS)

    def joins(a, b):
        word = a + b
        if recognized(a) and recognized(b) or printed(a, b) or not (recognized(word) or word[0].isupper() and recognized(word.lower())):
            return False
        # A word that the book has elsewhere in one piece is safe, and an unknown word only with long small-letter parts.
        return bool(counts[word.lower()]) or len(word) >= LAYER_WORD_LETTERS and unknown_part_is_safe(a, b) and unknown_part_is_safe(b, a)

    def fix(text):
        nonlocal joined
        out, last, words = [], 0, list(LAYER_WORD_RE.finditer(text))
        k = 0
        # The pairs overlap, so the walk goes word by word and skips the second part of a joined pair.
        while k < len(words) - 1:
            m, n = words[k], words[k + 1]
            # Letter-spaced text, such as "t u r i", has one-letter words on both sides, and a half join would be worse.
            spaced = (len(m.group(0)) == 1 and k and len(words[k - 1].group(0)) == 1
                      or len(n.group(0)) == 1 and k + 2 < len(words) and len(words[k + 2].group(0)) == 1)
            if text[m.end():n.start()] == ' ' and not spaced and joins(m.group(0), n.group(0)):
                out += [text[last:m.end()], n.group(0)]
                last, joined, k = n.end(), joined + 1, k + 2
            else:
                k += 1
        return ''.join(out) + text[last:]
    # OCR read the text of the scanned pages, so a space in it is a real space.
    return head + _text_only(body, lambda text: text if text in scans else fix(text)), joined


def _words_near(text, start, end, count=3):
    # Gives the words before and after a place in a piece of the HTML, without the letters of the entities.
    before = LETTERS_RE.findall(unescape(re.sub(r'^\S*', '', text[:start][-80:]) if start > 80 else text[:start]))
    after = LETTERS_RE.findall(unescape(re.sub(r'\S*$', '', text[end:][:80]) if len(text) - end > 80 else text[end:]))
    return before[-count:], after[:count]


def _between_words(m, recognized):
    # A bar can separate two names or two parts of a title, so it is a letter only between known words in small letters.
    before, after = _words_near(m.string, m.start(), m.end(), 1)
    if not before or not after or not all(w.islower() and recognized(w) for w in before + after):
        return False
    # The cells of a table row and the parts of a short title have a bar between them too, and no sentence.
    text = unescape(m.string)
    return re.search(r'[.!?,;:]', text) is not None or '|' not in m.string[:m.start()] + m.string[m.end():] and len(LETTERS_RE.findall(text)) > BAR_WORDS


def fix_lone_letters(html, recognized, alternatives):
    # OCR reads a one-letter word with a mark as a plain letter, as "j" for the Lithuanian "į", and the dictionary shows it.
    head, body = _split_body(html)
    shown = body_text(html)
    counts = collections.Counter(LETTERS_RE.findall(shown))
    fixes = {}
    for letter in {m.group(1) for m in LONE_LETTER_RE.finditer(body)}:
        if letter != '|' and (not letter.islower() or recognized(letter)):
            continue
        known = [o for o in alternatives(letter) if recognized(o)]
        # A letter in a formula is a variable of the book, so then the other letter must be much more frequent.
        share = VARIABLE_SHARE if re.search(rf'(?<![^\W_]){re.escape(letter)}\s?[=<>+]|[=<>+(]\s?{re.escape(letter)}(?![^\W_])', shown) else LONE_LETTER_SHARE
        # The other letter must be a frequent word of the book and more frequent than the letter, so that a variable stays.
        if len(known) == 1 and counts[known[0]] >= max(LONE_LETTER_COUNT, share * counts[letter]):
            fixes[letter] = known[0]
    if not fixes:
        return html, 0
    count = 0

    def fix(m):
        nonlocal count
        if m.group(1) not in fixes or m.group(1) == '|' and not _between_words(m, recognized):
            return m.group(0)
        before, after = _words_near(m.string, m.start(), m.end(), 2)
        # Two variables stand near each other, as in "i ir j".
        if m.group(1) != '|' and len(before) == 2 and len(before[0]) == 1 and before[0].islower() and not recognized(before[0]):
            return m.group(0)
        # After a comma the letter can be a part of a foreign word that has a space in it.
        if m.string[m.start() - 2] in ',;' and (m.string[:m.start()].endswith('&amp; ') or not all(map(recognized, before[-1:] + after[:1]))):
            return m.group(0)
        count += 1
        return fixes[m.group(1)]
    return head + _text_only(body, lambda p: LONE_LETTER_RE.sub(fix, p)), count


def fix_hard_j(html, recognized):
    # OCR loses the tail of the Lithuanian "į" inside a word too, as in "jvairus", and the dictionary knows only the right word.
    head, body = _split_body(html)
    names = {w for w in LETTERS_RE.findall(body_text(html)) if 'j' in w[3:] and w[:1].isupper()}
    count = 0

    def fix(m):
        nonlocal count
        word = m.group(0)
        if len(word) < 4 or not HARD_J_RE.search(word) or recognized(word):
            return word
        new = HARD_J_RE.sub(lambda j: 'į' if j.group(0) == 'j' else 'Į', word)
        if not recognized(new):
            return word
        # A name such as "Senj" keeps its letter in its other forms, such as "Senjo".
        if word[:1].isupper() and word[-1:] == 'j' and any(w != word and w.startswith(word) for w in names):
            return word
        # A word in a foreign sentence stands between other unknown words.
        near = [recognized(w) for side in _words_near(m.string, m.start(), m.end(), 2) for w in side]
        if 2 * sum(near) < len(near):
            return word
        count += 1
        return new
    return head + _text_only(body, lambda p: LETTERS_RE.sub(fix, p)), count


def _goes_on(parts, k):
    # Tells if the sentence goes on in small letters after the text piece k, because a tag can end inside a sentence.
    for part in parts[k + 1:]:
        if re.match(r'</?(?:p|li|div|h[1-6]|ol|ul|table|td|tr)\b', part):
            return False
        if not part.startswith('<') and part.strip():
            return part.lstrip()[:1].islower()
    return False


def fix_exclamations(html, recognized):
    # The word must be unknown with the letter and known without it, so that a name such as "Karl" stays.
    head, body = _split_body(html)
    known = {w for w in LETTERS_RE.findall(body_text(html)) if w.islower() and len(w) > 2 and recognized(w)}
    if sum(w.endswith('l') for w in known) > L_ENDINGS * len(known):
        return html, 0
    count = 0
    parts = re.split(r'(<[^>]*>)', body)

    def fix(m, k):
        nonlocal count
        space, word, after = m.groups()
        if not word.islower() or after and not after.isupper() or recognized(word + 'l') or not recognized(word):
            return m.group(0)
        # A foreign word stands beside other unknown words, and a dictionary can take single letters, such as "a", for words.
        before = _words_near(m.string, m.start(), m.end())[0]
        if len(before[-1:] and before[-1]) < 2 or not any(len(w) > 2 for w in before) or not all(map(recognized, before)):
            return m.group(0)
        # Lithuanian makes a word for a sudden act from a verb, such as "žvilgtel" from "žvilgtelėti".
        if recognized(word + 'lėti') or not after and not m.string[m.end():].strip('"“”» \n') and _goes_on(parts, k):
            return m.group(0)
        count += 1
        return f'{space}{word}!'
    return head + ''.join(p if p.startswith('<') else EXCLAMATION_RE.sub(lambda m: fix(m, k), p) for k, p in enumerate(parts)), count


def _shapes():
    out = {}
    for a, b in SHAPE_PAIRS:
        out.setdefault(a, set()).add(b)
        out.setdefault(b, set()).add(a)
    return out


def fix_shapes(html, recognized, unsure, alphabet):
    # Only a word with a low OCR confidence at each place changes, and the book must have one known word with one other shape.
    head, body = _split_body(html)
    counts = collections.Counter(LETTERS_RE.findall(body_text(html)))
    shapes = _shapes()
    fixes = {}
    for word in counts.keys() & unsure:
        # A capital can start a name, and the last letter is the ending, where a dictionary misses rare forms.
        if len(word) < 3 or not word.islower() or any(c not in alphabet for c in word) or recognized(word):
            continue
        found = {word[:i] + o + word[i + 1:] for i, c in enumerate(word[:-1]) for o in shapes.get(c, ())}
        found = [w for w in found if counts[w] >= SHAPE_COUNT and counts[w] > counts[word] and recognized(w)]
        if len(found) == 1:
            fixes[word] = found[0]
    if not fixes:
        return html, 0
    count = 0

    def fix(m):
        nonlocal count
        if m.group(0) not in fixes:
            return m.group(0)
        count += 1
        return fixes[m.group(0)]
    return head + _text_only(body, lambda p: LETTERS_RE.sub(fix, p)), count


def fix_capital_digits(html, recognized, alphabet):
    # OCR reads a capital letter as a digit of a similar shape, as in "2EMĖ" for "ŽEMĖ", and only one known word may fit.
    head, body = _split_body(html)
    count = 0

    def fix(m):
        nonlocal count
        word = m.group(0)
        letters = [c for c in word if c.isalpha()]
        # A digit at the end can be a note mark, as in "MIŠKA1", and "5IEMS" or "80ERS" is a number with its ending.
        if word[-1].isdigit() or word[0].isdigit() and word[0] not in FIRST_DIGITS or word[:2].isdigit() or word.isalpha() or len(letters) < CAPITAL_LETTERS or len(word) - len(letters) > CAPITAL_DIGITS or not all(c.isupper() for c in letters):
            return word
        options = [[o for o in DIGIT_LETTERS.get(c, '') if o.lower() in alphabet] if c.isdigit() else [c] for c in word]
        found = {new for new in map(''.join, itertools.product(*options)) if recognized(new.lower()) or recognized(new.capitalize())}
        # A number before a whole word, such as "1SKYRIUS", lost only its space.
        rest = word.lstrip('0123456789')
        if len(found) != 1 or recognized(rest.lower()) or recognized(rest.capitalize()):
            return word
        count += 1
        return found.pop()
    return head + _text_only(body, lambda p: CAPITAL_DIGIT_RE.sub(fix, p)), count


def _abbreviation(m):
    # A short word before a full stop inside a sentence is often an abbreviation, which the dictionary does not know.
    after = re.match(r'\.\s*(\S)', m.string[m.end():m.end() + 9])
    return len(m.group(0)) <= ABBREVIATION_LENGTH and after is not None and (after.group(1).islower() or after.group(1) in ',;:)0123456789')


def _foreign_place(m, unknown):
    # A short word between two unknown words is mostly a part of a foreign title or name, such as "Costa del Sol".
    if len(m.group(0)) > SHORT_WORD:
        return False
    before, after = re.search(r'([^\W\d_]+) $', m.string[max(0, m.start() - 40):m.start()]), re.match(r' ([^\W\d_]+)', m.string[m.end():m.end() + 40])
    return before is not None and after is not None and unknown(before.group(1)) and unknown(after.group(1))


def fix_marks(html, recognized, unsure, valid):
    # OCR can lose the mark of a letter, as in "i" for "į", so an unknown unsure word gets its clear form with other marks.
    head, body = _split_body(html)
    words = set(LETTERS_RE.findall(body_text(html)))
    fixes = {}
    for word in words & unsure:
        if len(word) < 3 or not (word.islower() or word.istitle()) or recognized(word):
            continue
        new = valid(word)
        # A name can differ from a common word only by its marks, so a word with a capital needs an example in the book.
        if new and new != word and recognized(new.lower()) and (word.islower() or new in words or new.lower() in words):
            fixes[word] = new
    if not fixes:
        return html, 0
    count = 0

    def fix(m):
        nonlocal count
        if m.group(0) not in fixes or _abbreviation(m) or _foreign_place(m, lambda word: not recognized(word) and word not in fixes):
            return m.group(0)
        count += 1
        return fixes[m.group(0)]
    return head + _text_only(body, lambda p: LETTERS_RE.sub(fix, p)), count


def write(index, text):
    # A write to a temporary file keeps the old book if the disk is full.
    tmp = index + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, index)


def _join_only(index, html, recognized, log):
    # Without a dictionary, only the words of the book decide if a hyphen at a paragraph end goes, and a hyphen inside a line stays.
    html, joins = join_splits(html, recognized or (lambda word: False), inner_hyphens=recognized is not None)
    if any(joins.values()):
        write(index, html)
    from calibre_plugins.pdf_ocr import report
    text = f"{joins['paragraphs']} paragraphs joined inside a sentence, {joins['hyphens']} hyphens removed"
    report.note('OCR word repairs', text)
    log.info(f'PDF OCR: {text}')


def join_paragraphs(index, lang_code, log):
    # The text layer of an OCR program has the same page breaks inside sentences as an OCR book, so the same joins apply.
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        if not script_traits(body_text(html))[1]:
            return False, None
        from calibre_plugins.pdf_ocr.repair.spelling import SpellFixer, find_dictionary, html_words
        # The joins download the dictionary first, so that a hyphen at a page break can go on the first conversion.
        d = find_dictionary(lang_code, html_words(html), log)
        _join_only(index, html, SpellFixer(d).recognized if d is not None else None, log)
        return True, d
    except Exception as e:
        # The book keeps the paragraphs of calibre when the join fails.
        log.warn(f'PDF OCR: the paragraph join failed, so the paragraphs stay as calibre gave them: {e}')
        return False, None


def repair_scans(index, log, repair=None):
    # Keeps the changes of repair(path of a book copy) only in the text of scanned pages, and returns this text as a set.
    from calibre_plugins.pdf_ocr.model.model_writer import SCAN_END, SCAN_START
    split = re.compile(f'({re.escape(SCAN_START)}.*?{re.escape(SCAN_END)})', re.S).split
    with open(index, encoding='utf-8') as f:
        pieces = split(f.read())
    if len(pieces) == 1:
        return frozenset()
    if repair is not None:
        try:
            with tempfile.TemporaryDirectory(prefix='pdf_ocr_scans_') as tmp:
                path = os.path.join(tmp, 'book.html')
                # The repairs count the words of the whole book, so they get all pages and not only the scanned ones.
                write(path, ''.join(pieces))
                repair(path)
                with open(path, encoding='utf-8') as f:
                    new = split(f.read())[1::2]
            if len(new) != len(pieces[1::2]):
                raise ValueError('the marks changed')
            changed = sum(a != b for a, b in zip(pieces[1::2], new))
            pieces[1::2] = new
            log.info(f'PDF OCR: the repairs changed {changed} of {len(new)} paragraphs of scanned pages, and the other pages keep their words')
        except Exception as e:
            # The OCR words without repairs are still the text of the book.
            log.warn(f'PDF OCR: the repair of the scanned pages failed, so their OCR words stay: {e}')
    write(index, ''.join(pieces).replace(SCAN_START, '').replace(SCAN_END, ''))
    return frozenset(t for piece in pieces[1::2] for t in re.split(r'<[^>]*>', piece) if t.strip())


def _marked(letter):
    return len(unicodedata.normalize('NFD', letter)) > 1


def _sure_splits(repairs, ocr, recognized):
    # Without a second text, a foreign word, a name or a rare word looks like a merged word, so a split needs more signs.
    low = [w.lower() for w in ocr]
    counts, pairs = collections.Counter(low), collections.Counter(zip(low, low[1:]))
    common = {w for w, _ in counts.most_common(FREQUENT_WORDS)}
    sure = {}
    for n, new in repairs.items():
        a, b = new.lower().split(' ')
        # An unknown small word beside it shows a phrase of another language, but that word can be merged too.
        if any(0 <= k < len(ocr) and k not in repairs and ocr[k][0].islower() and not recognized(ocr[k]) for k in (n - 1, n + 1)):
            continue
        # The scan loses the space after a letter with a mark, such as "ą", or before a very frequent word.
        often = b in common and (counts[low[n]] <= MAX_GLUED_COUNT if ocr[n][0].isupper() else pairs[a, b] >= SURE_PAIRS * counts[low[n]])
        if _marked(a[-1]) or often and len(low[n]) > 3:
            sure[n] = new
    return sure


def fix_braces(html, recognized, letter):
    # OCR reads a letter with a tail, such as the Lithuanian "į", as an open brace, and a real brace has a closing one.
    head, body = _split_body(html)
    if '}' in body or not recognized(letter):
        return html, 0
    count = 0

    def fix(m):
        nonlocal count
        word, before = m.group('word') or '', m.string[:m.start()]
        first = not before.strip('„“"(«')
        if word[:1].lower() == letter:
            new = word
        elif word and not (word.islower() and recognized(letter + word)) or first and (not word or recognized(word)):
            # At the start of a text, a brace alone or before a whole word can be a bracket, as in a stage direction.
            return m.group(0)
        else:
            capital = first or before.rstrip().endswith(('.', '!', '?')) or (m.group('next') or '').isupper()
            new = (letter.upper() if capital else letter) + word
        count += 1
        return new
    return head + _text_only(body, lambda text: BRACE_RE.sub(fix, text)), count


def repair_quotes(html):
    # OCR reads the low quote mark as a comma or a dot, and the high one as a star; the other mark shows it.
    head, body = _split_body(html)
    if body.count('„') < QUOTE_COUNT:
        return html, 0
    stars = STAR_NOTE_RE.search(body) is not None
    # The book shows its own end mark, because each language has another one.
    end_mark = max('“”', key=body.count)
    parts = list(QUOTE_PART_RE.finditer(body))
    following, after = '', {}
    for m in reversed(parts):
        after[m.start()] = following
        following = m.group(0) if m.group(0) in '„“”' else following
    # An inner quote is one level deeper, so its end does not end the outer one.
    count, depth, start = 0, 0, None

    def fix(m):
        nonlocal count, depth, start
        part = new = m.group(0)
        if part[0] == '<':
            start = None
        elif part == '„':
            # A paragraph with a quote mark at its start begins again, so one lost end mark does not stop the repairs.
            depth, start = 1 if PARAGRAPH_RE.search(body, max(0, m.start() - 200), m.start()) else depth + 1, m.end()
        elif part in '“”':
            first = PARAGRAPH_RE.search(body, max(0, m.start() - 200), m.start())
            opens = OPENS_RE.match(body, m.end()) and (first or not depth and (not m.start() or body[m.start() - 1] in ' \n>([—–'))
            depth, start = 1 if opens else max(0, depth - 1), None
        elif part[0] != '*' and not depth:
            new, depth, start = '„', 1, m.end()
        elif part[0] == '*' and depth and not stars and start is not None and m.start() - start <= QUOTE_LENGTH and after[m.start()] in ('', '„'):
            new, depth, start = end_mark, depth - 1, None
        count += new != part
        return new
    return head + QUOTE_PART_RE.sub(fix, body), count


def drop_specks(html, recognized):
    # A speck of the paper gives a mark between two words of a sentence, as in "su • jais" or "jau* eina".
    head, body = _split_body(html)
    # A book with notes under a star has real stars at its words.
    stars = STAR_NOTE_RE.search(body) is not None
    count = 0

    def words(m):
        return all(w.islower() and recognized(w) for w in m.group('before', 'after'))

    def fix(text):
        size = len(LETTERS_RE.findall(text)) if SPECK_RE.search(text) or GLUED_SPECK_RE.search(text) else 0
        marks = collections.Counter(text)

        def drop(m):
            nonlocal count
            mark = m.group('mark') or m.group('glued')
            if stars and mark == '*' or mark == '.' and len(m.group('before')) < SPECK_DOT or mark in '*^' and '=' in text or not words(m):
                return m.group(0)
            if mark != '.' and size < SPECK_WORDS * marks[mark]:
                return m.group(0)
            count += 1
            return m.group('before') + m.group('comma') + ' '

        def drop_glued(m):
            nonlocal count
            mark = m.group('mark') or m.group('mark2') or m.group('mark3')
            dash = m.group('dash') or m.group('dash2')
            # A row of such marks is a list or a line of check boxes.
            if marks[mark] > 1 if dash else size < SPECK_WORDS * marks[mark] or not words(m):
                return m.group(0)
            count += 1
            return dash or m.group('before') + m.group('comma') + ' ' + m.group('after')
        return SPECK_RE.sub(drop, GLUED_SPECK_RE.sub(drop_glued, text))
    return head + _text_only(body, fix), count


def lower_inner_i(html, recognized):
    # OCR reads the small "i" of a short word as a capital, as in "jis Ir ji", and other places show the small letter.
    head, body = _split_body(html)
    counts = collections.Counter(LETTERS_RE.findall(body_text(html)))
    inner = collections.Counter(m.group('word') for m in INNER_I_RE.finditer(body) if m.group('before').islower())
    # A pronoun of politeness has its capital often, and an error is rare beside the small letters.
    fixes = {w for w, n in inner.items() if w[1:].islower() and recognized(w.lower()) and n <= INNER_I_SHARE * counts[w.lower()]}
    count = 0

    def fix(m):
        nonlocal count
        after = m.string[m.end():m.end() + 2]
        if m.group('word') not in fixes or not m.group('before').islower() or not recognized(m.group('before')) or not (after[:1].isspace() and after[1:].islower()):
            return m.group(0)
        count += 1
        return m.group(0)[:-len(m.group('word'))] + m.group('word').lower()
    return head + _text_only(body, lambda text: INNER_I_RE.sub(fix, text)), count


def restore_slashes(html):
    # OCR reads "//" between a title and its journal, or between two stanzas in one line, as one "H" or as "II".
    head, body = _split_body(html)
    # Only a book that has slashes of its own shows them, because a lone H can be an initial, a key or a vitamin.
    if len(SLASH_RE.findall(body)) < SLASH_COUNT:
        return html, 0

    known = set(SLASH_WORD_RE.findall(body))

    numbered = {w.lower()[:STEM_LETTERS] for w in NUMBERED_RE.findall(body)}

    def near(m):
        before, after = BLOCK_TAG_RE.split(body[max(0, m.start() - SLASH_NEAR):m.start('read')])[-1], BLOCK_TAG_RE.split(body[m.end():m.end() + SLASH_NEAR])[0]
        found = [s for text in (before, after) for s in SLASH_RE.findall(re.sub(r'<[^<>]*>', '', text))]
        # One slash can stand in a measure beside a Roman number.
        return bool(found) and (m.group('read') == 'H' or len(found) > 1 or '//' in found)

    def shaped(m):
        if m.group('read') == 'II' and (len(m.group('letter')) < 3 or m.group('letter')[:STEM_LETTERS] in numbered):
            return False
        return m.group('letter')[0].islower() and m.group('letter')[-1].islower() and m.group('word').istitle()

    def slashes(m):
        # A comma can show a list of names, and "II" can be a number, so these need the year or a known journal.
        return shaped(m) and bool(m.group('mark') and near(m) or len(m.group('word')) > 2 and (m.group('read') == 'H' and m.group('mark').strip(',;') or m.group('word') in known or SOURCE_YEAR_RE.match(body, m.end())))
    sure = [m for m in SLASH_H_RE.finditer(body) if slashes(m)]
    if len(sure) < SLASH_COUNT:
        return html, 0
    # One volume or one king can have its "II" many times, but the titles before a journal are different.
    twos = len({m.group('letter')[:STEM_LETTERS] for m in sure if m.group('read') == 'II'}) >= SLASH_TITLES
    befores = collections.defaultdict(set)
    for m in SLASH_H_RE.finditer(body):
        if shaped(m) and len(m.group('word')) > 3:
            befores[m.group('word')].add(m.group('letter')[:STEM_LETTERS])
    count = 0

    def fix(m):
        nonlocal count
        if not (slashes(m) and (twos or m.group('read') != 'II') or m.group('read') == 'H' and shaped(m) and len(befores[m.group('word')]) >= SLASH_TITLES and ',' not in m.group('mark')):
            return m.group(0)
        count += 1
        return m.group('letter') + m.group('mark') + m.group('gap') + '//' + m.group('after')
    return head + SLASH_H_RE.sub(fix, body), count


def join_year_digits(html):
    # OCR puts spaces between the digits of spaced type, as in "19 0 4—1 973", and two years with a dash show the numbers.
    head, body = _split_body(html)
    count = 0

    def fix(m):
        nonlocal count
        years = [m.group(n).replace(' ', '') for n in (1, 3)]
        # Numbers such as 1 200–1 300 have the space of the thousands, and 10 00–11 00 can be times or phone numbers.
        usual = {tuple(map(len, m.group(n).split())) for n in (1, 3)} <= {(4,), (1, 3)}
        times = all(tuple(map(len, m.group(n).split())) == (2, 2) for n in (1, 3))
        if usual or times or not 0 <= int(years[1]) - int(years[0]) <= LONGEST_RANGE:
            return m.group(0)
        count += 1
        return years[0] + m.group(2) + years[1]
    return head + _text_only(body, lambda text: YEAR_RANGE_RE.sub(fix, text)), count


def _short_capitals(word):
    return word.isupper() and len(word) <= ABBREVIATION_LENGTH


def fix_marked_capitals(html, recognized, alphabet):
    # OCR loses the mark of a capital more often, as in "Sis" for "Šis", and the same word in small letters shows it.
    head, body = _split_body(html)
    counts = collections.Counter(LETTERS_RE.findall(body_text(html)))
    marked = collections.defaultdict(list)
    for c in alphabet:
        if _plain(c) != c:
            marked[_plain(c).upper()].append(c.upper())
    fixes = {}
    for word in counts:
        if len(word) < 2 or not (word.isupper() or word.istitle()) or not any(c in marked for c in word) or recognized(word) or recognized(word.lower()):
            continue
        if sum(c in marked for c in word) > MARKED_CAPITALS:
            continue
        found = {new for new in map(''.join, itertools.product(*[[c, *marked.get(c, ())] for c in word])) if new != word and recognized(new.lower())}
        # A name such as "Silas" must stay, so the book has the word in small letters many times more than this form.
        if len(found) == 1 and counts[min(found).lower()] >= CAPITAL_MARK_COUNT * counts[word]:
            fixes[word] = found.pop()
    text = body_text(html)
    for m in LETTERS_RE.finditer(text):
        word = m.group(0)
        # A short name such as "CIA" also stands beside small letters, and then its headings must keep it too.
        if word in fixes and _short_capitals(word) and not any(w.isupper() for w in sum(_words_near(text, m.start(), m.end(), 1), [])):
            del fixes[word]
    count = 0

    def piece(m):
        # A hyphen, a digit or a tag beside a word shows a code, a part of a word or a spelled name.
        before, after = m.string[:m.start()], m.string[m.end():]
        if len(m.group(0)) <= ABBREVIATION_LENGTH and any(c in HYPHENS for c in before[-1:] + after[:1]) or before[-1:].isdigit() or after[:1].isdigit():
            return True
        # A name can stand inside a sentence, so only the first word of a sentence is a common word with a capital.
        return m.group(0).istitle() and (not after or before == ' ' or bool(re.search(r'[\w,]\s*$', before)))

    def fix(m):
        nonlocal count
        word = m.group(0)
        if word not in fixes or piece(m):
            return word
        near = sum(_words_near(m.string, m.start(), m.end(), 1), [])
        # A short Latin or foreign word can stand before one word that the dictionary knows.
        if len(word) == 2 and not all(recognized(w) or recognized(w.lower()) or w in fixes for w in _words_near(m.string, m.start(), m.end(), 2)[1]):
            return word
        # A short form in a foreign text or beside initials is no word of the book language.
        if not near or not all(len(w) > 1 and (recognized(w) or recognized(w.lower()) or w in fixes) for w in near):
            return word
        # A short word in capitals alone in a sentence is mostly the name of a model or a company.
        if _short_capitals(word) and not any(w.isupper() for w in near):
            return word
        count += 1
        return fixes[word]
    return head + _text_only(body, lambda text: LETTERS_RE.sub(fix, text)), count


def restore_sheets(html):
    # OCR reads the letter "l" of the printed sheets as a digit or a capital, and no number stands alone after these words.
    head, body = _split_body(html)
    count = 0

    def fix(m):
        nonlocal count
        count += 1
        return m.group(1) + 'l' + m.group(2)
    return head + _text_only(body, lambda text: SHEETS_RE.sub(fix, text)), count


def _space_commas(html, recognized):
    # The text layer of an OCR program can lose the space after a comma or a sentence, and the dictionary knows both words.
    def fix(m):
        return f'{m.group(1)}, ' if recognized(m.group(1)) and recognized(m.group(2)) else m.group(0)

    def fix_sentence(m):
        word, end, new = m.groups()
        # A name in code or an address stands more than once, before a sign, or in a book with calls.
        if end == '.' and (calls or pairs[word, new] > 1 or CODE_RE.search(m.string)):
            return m.group(0)
        return f'{word}{end} ' if word.islower() and new.istitle() and recognized(word) and recognized(new) else m.group(0)
    parts, texts = body_parts(html)
    pairs = collections.Counter((m.group(1), m.group(3)) for i in texts for m in GLUED_SENTENCE_RE.finditer(parts[i]))
    calls = any(CALL_RE.search(parts[i]) for i in texts)
    count = 0
    for i in texts:
        new = GLUED_SENTENCE_RE.sub(fix_sentence, GLUED_COMMA_RE.sub(fix, parts[i]))
        count += len(new) - len(parts[i])
        parts[i] = new
    return ''.join(parts), count


def _repair_words(html, pdf_path, fixer, unsure, layer_route=False, foreign=frozenset()):
    # Repairs words from the text layer, then their lost marks, and splits merged words; returns the HTML and the number of each.
    recognized = fixer.recognized
    # The scanned pages of a born-digital PDF have no layer text of their own, so there is no path and no comparison.
    layer_text = text_layer(pdf_path) if pdf_path else ''
    layer = WORD_RE.findall(layer_text)

    def from_layer(ocr, _):
        found = layer_repairs(ocr, layer, recognized) if len(layer) >= MIN_LAYER_WORDS else {}
        # The layer has "dės" for the German "des", and a Lithuanian dictionary knows only the wrong word.
        return {n: new for n, new in found.items() if ocr[n] not in foreign}

    def merged(ocr, texts):
        # On the text layer route, the book has the words of the layer, so a merged word there is no sign of a real word.
        words, text = ([], '') if layer_route else (layer, layer_text)
        found = {**frequent_splits(ocr, texts, words, recognized, fixer.suggest), **split_repairs(ocr, texts, text, recognized)}
        return _sure_splits(found, ocr, recognized) if layer_route else found
    html, repaired = _change_words(html, from_layer)
    # The text layer shows the true word, so a guess of the lost marks comes after it, but a split needs the repaired words.
    html, marks = fix_marks(html, recognized, unsure, fixer.valid) if unsure else (html, 0)
    html, splits = _change_words(html, merged)
    html, commas = _space_commas(html, recognized) if layer_route else (html, 0)
    return html, repaired, marks, splits + commas


def _change_words(html, find):
    # The function find gives the new words by their places in the list of all words.
    parts, texts = body_parts(html)
    places = [(i, m) for i in texts for m in WORD_RE.finditer(parts[i])]
    changes = find([m.group(0) for _, m in places], [parts[i] for i in texts])
    # The places of a text part stay correct only when its last word changes first.
    for n, new in sorted(changes.items(), reverse=True):
        i, m = places[n]
        # The letters after a number and a hyphen are the end of an ordinal, such as "45-ojo".
        if ' ' in new and ORDINAL_START_RE.search(parts[i], 0, m.start()):
            continue
        parts[i] = parts[i][:m.start()] + new + parts[i][m.end():]
    return ''.join(parts), len(changes)


def repair_html(index, pdf_path, lang_code, log, line_splits=frozenset(), layer_route=False, unsure=frozenset(), scans=frozenset(), foreign=frozenset()):
    counts = {}
    try:
        with open(index, encoding='utf-8') as f:
            html = f.read()
        cased, spaced = script_traits(body_text(html))
        if not spaced:
            log.info('PDF OCR: the script puts no spaces between words, so the plugin does not repair OCR words')
            return
        from calibre_plugins.pdf_ocr.repair.spelling import VISUAL, has_mark, html_words, spell_fixer
        fixer = spell_fixer(lang_code, html_words(html), log)
        if fixer is None:
            log.info('PDF OCR: no spelling dictionary, so the plugin does not repair OCR words')
            return
        recognized = fixer.recognized
        html, spaced_titles = join_spaced_titles(html, recognized)
        # Only a text layer puts spaces inside words, and it runs first because it finds the OCR text by its unchanged words.
        html, counts['spaces'] = join_layer_splits(html, recognized, scans) if layer_route else (html, 0)
        # The signs of one shape are Latin, and a script without capital letters has no names in spaced type.
        html, spaced_words = join_spaced_words(html, recognized) if cased else (html, 0)
        counts['spaces'] += spaced_titles + spaced_words
        html, counts['hyphens'] = join_capital_splits(html, recognized, line_splits)
        html, spaced_splits = join_spaced_splits(html, recognized)
        counts['hyphens'] += spaced_splits
        # Only a lost mark counts, because a plain letter, such as the Polish "i" or a variable "c", can be a word.
        marks = {c: o for c, o in VISUAL.items() if has_mark(o)}
        html, counts['letters'] = fix_lone_letters(html, recognized, lambda c: [marks['j']] if c == '|' else [marks[c]] if c in marks else [])
        html, braces = fix_braces(html, recognized, marks['j']) if 'j' in marks else (html, 0)
        html, inner = fix_hard_j(html, recognized)
        html, exclamations = fix_exclamations(html, recognized)
        counts['letters'] += inner + exclamations + braces
        html, counts['shapes'] = fix_shapes(html, recognized, unsure, fixer.rank) if unsure else (html, 0)
        counts['layer'] = counts['merged'] = 0
        html, counts['digits'] = fix_capital_digits(html, recognized, fixer.rank)
        if cased:
            html, counts['layer'], counts['marks'], counts['merged'] = _repair_words(html, pdf_path, fixer, unsure, layer_route, foreign)
        else:
            html, counts['marks'] = fix_marks(html, recognized, unsure, fixer.valid) if unsure else (html, 0)
            # Without capital letters, nothing marks a name, so the repairs that can change a name do not run.
            log.info('PDF OCR: the script has no capital letters, so the text layer repairs and word splits do not run')
        html, years = join_year_digits(html)
        counts['spaces'] = counts.get('spaces', 0) + years
        html, slashes = restore_slashes(html)
        html, sheets = restore_sheets(html)
        counts['shapes'] += slashes + sheets
        if cased:
            # A star can be a closing quote, so the quotes come before the specks.
            html, quotes = repair_quotes(html)
            html, counts['specks'] = drop_specks(html, recognized)
            counts['shapes'] += quotes
            html, inner_i = lower_inner_i(html, recognized)
            html, capitals = fix_marked_capitals(html, recognized, fixer.rank)
            counts['letters'] += inner_i
            counts['shapes'] += capitals
        if not any(counts.values()):
            log.info('PDF OCR: no OCR words to repair')
            return
        write(index, html)
    except Exception as e:
        # A failed comparison must not cost the OCR text of the book.
        log.warn(f'PDF OCR: the repair of OCR words failed, so the OCR words stay: {e}')
        return
    from calibre_plugins.pdf_ocr import report
    # A log goes into public bug reports, so it gives the counts, not words of the book.
    text = (f"{counts['layer']} OCR words repaired from the text layer, {counts['merged']} merged words split, {counts['hyphens']} hyphens removed, "
            f"{counts['spaces']} words with a space joined, {counts['letters']} one-letter words repaired, {counts['digits']} digits in capital words repaired, {counts['shapes'] + counts['marks']} unsure OCR words repaired, {counts.get('specks', 0)} specks between words removed")
    report.note('OCR word repairs', text)
    log.info(f'PDF OCR: {text}')
