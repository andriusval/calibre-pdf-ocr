# The blocks of the book from the book model; the limits are multiples of the body text size, so they fit any type size.

import collections
import dataclasses
import html
import itertools
import re
import unicodedata
from calibre_plugins.pdf_ocr.model.model_geometry import (
    BODY_WORDS, HEAD_MAX_WORDS, HEAD_SIZE, NOTE_START, PAGE_BODY_LINES, PAGE_NUMBER, REPEAT_SPAN, SAME_TYPE, YEAR, body_edges, quantile, letters_of, LineMeasures, median, page_parts, line_stats,
    same_type)
from calibre_plugins.pdf_ocr.model import model_contents, model_outline
from calibre_plugins.pdf_ocr.model.model_captions import mark_captions
from calibre_plugins.pdf_ocr.model.model_insets import mark_insets
from calibre_plugins.pdf_ocr.model.model_separators import mark_separators
from calibre_plugins.pdf_ocr.model.model_furniture import _roman, mark_chapter_numbers, mark_furniture, mark_head_leads, mark_lone_sheet_marks, mark_misread_numbers, mark_noise, mark_numbered_edges, mark_numbered_heads, mark_order_marks, mark_section_numbers, play_names, mark_sheet_marks, mark_title_numbers
from calibre_plugins.pdf_ocr.model.model_labels import _capitals, CHAPTER_LABEL, LABEL_FIRST, label_number, label_order, label_word, label_words, nested_labels, number_order, numbered_labels, numbered_titles, ordinal_labels, restarted_labels, title_numbers
from calibre_plugins.pdf_ocr.model import book_model
from calibre_plugins.pdf_ocr.model.model_words import join_spaced_names, space_after_marks, speech_starts
from calibre_plugins.pdf_ocr.model.model_writer import _inner_cuts, html_document, write_html
from calibre_plugins.pdf_ocr.page.common import SAME_SHAPE

# A heading has a gap of this many line pitches above and below it, unlike the short last line of a paragraph.
HEAD_SPACE = 1.3
# A title in capitals has at most this many lines.
CAPS_LINES = 3
# Capitals in a type at most this part of the body type are a title, not the first words of the text.
SMALL_TITLE = 0.9
# A page with at most this many lines, all in bold capitals, has one title.
TITLE_PAGE_LINES = 4
# A page with this many full lines is a page of prose, so one centered line in capitals is a title there.
CAPS_PROSE = 5
# Fewer titles than this do not show the structure of the book.
CAPS_TITLES = 3
CAPS_APART = 1.8
# A list of names has at least this many lines, each at most this part of the column wide.
NAME_LINES = 3
NAMES_WIDTH = 0.5
NAME_LETTERS = 3
TITLE_WORD = re.compile(r'[^\W\d_]{3}')
# The step between two lines of one title in capitals, as a part of the line height.
TITLE_STEP = 1.7
# A title with an end mark is in a type this much larger than the body, such as a chapter title "Pabaiga."
SENTENCE_HEAD_SIZE = 1.5
# On a page with pictures on this part of its area, a line in small type is a caption or a label of a map.
PICTURE_PAGE = 0.3
LABEL_SIZE = 0.9
# A line in the type of the text is a caption there only without other text, and a title has larger type.
CAPTION_SIZE = 1.1
# A book with this many different titles in capitals at the right edge has its chapters there.
RIGHT_TITLES = 8
# Such a title starts this many line heights inside the text, below this many line steps.
RIGHT_TITLE_ROOM, RIGHT_TITLE_GAP = 3, 1.4
# The text follows such a title within this many line steps, but the name of an author has a gap on both sides.
RIGHT_TITLE_BELOW = 1.8
# The lines of a quoted stanza start at least this many line heights inside the text, and most of them end so far inside too.
STANZA_INSIDE = 2
# With this many lines of the text, a small bold line on such a page can be a subheading.
PICTURE_PAGE_LINES = 5
# Small letters with a stem give the top line of the stems, and small letters without a stem or a tail give the x-height.
STEM_LETTERS = set('bdfhklt')
X_LETTERS = set('acemnorsuvwxz')
# The mark of a capital rises far above the stems, but the mark of a small letter stays near them.
MARK_RISE = 0.1
# The rise of the marks needs this many real capitals after a sentence end, so one odd box does not decide.
MARK_SAMPLES = 5
INNER_WORD_RE = re.compile(r'([^\W\d_]{3,})([.,;:!?…)»“”"]*)')
# A line this much below the body height at the foot of a page, after a gap, is a footnote.
NOTE_TYPE_SCALE = 0.82
# A note in a type a little smaller than the body has lines this much lower, and closer together than the body lines.
NOTE_LINE_SCALE = 0.95
NOTE_STEP = 0.9
NOTE_FULL_STEP = 0.97
# Notes that cut a sentence have at most this many lines, below at least so many lines of the body.
NOTE_CUT_LINES = 6
NOTE_BODY_LINES = 5
NOTE_GAP = 1.3
# Small lines at least this part as high as the lines above them have the same type.
NOTE_SAME_TYPE = 0.9
# One or two lines above them can be the end of a paragraph without tall letters, so they do not show the type.
NOTE_SAME_LINES = 3
# The same short line needs this many places and letters, so that it is a repeated line and no title.
REPEAT_HEADS = 3
REPEAT_LETTERS = 3
# The first line of a note starts at most this many line heights right of the text.
NOTE_INDENT = 4
# This part of the body lines starts farther left than such rows, so one number in the margin does not count.
FAR_LINES = 2 / 3
# The numbered sections of one chapter fill less than this share of a book with at least so many other chapters.
SECTION_PAGES = 0.15
SECTION_CHAPTERS = 3
SECTION_ROW = 3
# The titles above the numbers have one type size, up to this part of it.
TITLE_TYPE = 0.1
NUMBERED_TITLE = re.compile(r'([IVX]+|\d{1,2})(?:[.)]\s*|\s+)[^\W\d_]')
# Lines below this part of the usual line height are small type, such as the imprint.
IMPRINT_SIZE = 0.8
# The part of the line box that a line fills when no letter goes below the base line.
SHORT_BOX = 0.75
DESCENDER = re.compile('[gjpqyąęįųçруфцщд]')
# OCR can lose the first chapter number of a part.
PART_FIRST = 2
# OCR reads a small raised number as a quote mark, a star or a digit.
MISREAD_MARK = re.compile(r'(?:\d{1,2}\b[.)]?|[*†‡§°^\'"“”‘’]{1,2}\.?)\s*[^\W\d_]')
QUOTES = '\'"“”‘’»«'
# Notes under the columns of a page start below this share of the page height.
NOTE_ZONE = 0.6
# The next letter or Roman number of a list shows that an "i" or an "l" beside it is no misread number.
OTHER_MARK = re.compile(r'\(?(?:[ivx]{2,}|II|11|ll|[^\W\d_]\.)(?!\w)')
MISREAD_ONE = re.compile(r'[il]\.?\s+[\'‘“„"«]?(?![a-ząčęėįšųūž])[^\W\d_]')
# The text layer glues a raised note mark to the first word of its note, as in "1Cf" or "8'Naturane".
RAISED_START = re.compile(r'(?:\d{1,3}|[*†‡§])[\'‘“„"«]?[^\W\d_]')
# A start this far right of the margin is an indent; much farther is text in the middle of the line.
INDENT_MIN = 0.8
INDENT_MAX = 6
# Two lines start at the same place when their left ends differ by less than this part of the line height.
SAME_LEFT = 0.4
# A line that ends with a mark, or with a quote or OCR noise in its place, can be the last one of its paragraph.
BLOCK_END = re.compile(
    r'(?:[.!?…:;。！？।؟](?:\s?["»”“’‹›«)\]\'])*|[^\W\d_][.!?…]["»”“’)]?\s?(?:\d{1,3}|\[\d{1,3}\]|[*†‡¹²³⁴-⁹]+)|["»”“‹›«|]|—)$')
# Verse has a capital at the start of this share of the lines that go on with a sentence.
VERSE_SHARE = 0.8
# On a whole page of verse, a few of these lines are the ends of long lines.
VERSE_PAGE = 0.6
# An item of a list or a line of dialogue starts a paragraph also after a full line.
BLOCK_ITEM = re.compile(r'[-–—•·▪*●○■‣◦]|\(?(?:\d{1,3}|[^\W\d_]|[ivxIVX]{1,5})[.)*]\s|\d{1,3}\*|\d{1,3}(?:\.\d{1,3})+\.\s')
# A line that ends this far left of the right margin ends its paragraph.
SHORT_END = 2.0
# A gap of this many line pitches between two lines is a break between paragraphs.
GAP_BREAK = 1.6
# A sentence ends with one of these marks, perhaps with a quote or a bracket after it.
SENTENCE_END = re.compile(r'[.!?…:]["»”’)\]]*$')
SPLIT_END = re.compile(r'([^\W\d_]+)-$')
# A Roman number before a dash in a title is the number of a part, as in "IV- The mill".
PART_NUMBER = re.compile('[IVXLC]+')
WORD = re.compile(r'[^\W\d_]+(?:-[^\W\d_]+)*')
VERSE_MIN_LINES = 4
# The marks that open a direct speech.
OPEN_QUOTES = tuple('"“„«»‘')
# The name of a speaker in capitals before a speech, also when no other page shows that the book is a play.
SPEECH_START = re.compile(r'((?:[^\W\d_]{2,} ){0,2}[^\W\d_]{2,})(?:[.:]| \()')
# This part of the lines of a poem starts at its two left edges, when no edge has most of them alone.
TWO_EDGES = 0.8
# In a poem between lines of prose, this part of the lines starts with a capital, also inside a sentence.
POEM_CAPITALS = 0.8
# This many lines at one indent, and then at another one, are two stanzas.
STANZA_LINES = 3
# A quoted poem starts this part of the text width right of the prose, on a page with this many full lines.
DEEP_INDENT = 0.1
DEEP_PROSE = 4
DEEP_LINES = 2
DEEP_STARTS = 0.6
DEEP_ENDS = 0.6
# A few verse lines at the paragraph indent have this gap in line steps around them, and this part of the width is free.
SET_OFF_GAP = 1.25
SET_OFF_ROOM = 0.1
SET_OFF_LINES = 12
# On a page with verse and prose, the verse lines have at most this part of the width of the prose.
PROSE_BESIDE = 0.75
SAME_WIDTH = 2
# A title has at least this part of the type size of the author above it, in at least this number of articles.
AUTHOR_TITLE = 1.5
AUTHOR_TITLES = 5
AUTHOR_SAME, AUTHOR_SHARE = 0.1, 0.5
AUTHOR_NAME = re.compile(r'[^\W\d_][^\d:;!?]*[^\W\d_.]')
SPEAKER_MARK = re.compile(r'[^\W\d_]+\.?:')
# Free verse has no capitals at the line starts, so it needs more lines, and this many that go on with a sentence.
FREE_VERSE_LINES = 6
FREE_VERSE_PAIRS = 3
# These parts of the lines start at the left edge, and end where the next word has room.
FREE_VERSE_ALIGNED = 0.7
FREE_VERSE_ROOM = 0.4
FREE_VERSE_EDGE = 0.5
# With this many pairs, and this part of them with room, the page is verse also with long lines or a few equal line ends.
FREE_VERSE_SURE = 4
FREE_VERSE_SURE_ROOM = 0.6
FREE_VERSE_SURE_EDGE = 0.7
# A book with this many verse pages, and this part of all pages, is a book of poems.
POEM_PAGES = 5
POEM_SHARE = 0.5
# In such a book, a narrow page is a poem, and a wide page needs line ends with room at different places.
POEM_NARROW = 0.6
POEM_WIDTH = 0.72
POEM_ROOM = 0.25
POEM_ENDS = 0.4
# The end of a long verse line has at least this indent as a part of the text width.
RUNOVER_INDENT = 0.2
# A page has at least this many such ends, and they are this part of its lines, so one short line is no sign.
RUNOVERS = 2
RUNOVER_SHARE = 0.12
RUNOVER_STEP = 1.5
RUNOVER_TIGHT = 0.5
RUNOVER_FULL = 0.45
PROSE_EDGE = 0.7
# A style that covers this part of the letters of a book is its normal type, so it marks no word.
BOOK_STYLE = 0.8
# This part of the letters can lose the style by an error, also inside the lines.
STYLE_NOISE = 0.03
# Below this part of the body size, a size with this part of bold words has a bold font for its normal text.
SMALL_BOLD_TYPE, SMALL_BOLD = 0.93, 0.9
# Fewer words than this in long lines that follow each other can be only the titles and captions of the book.
SMALL_BOLD_WORDS = 30
# Small bold type is normal text too when this part of its words stands in runs of at least this many lines.
BOLD_RUN_SHARE, BOLD_RUN = 0.6, 3
# Lines that cover more than this part of the page width are prose with a ragged right edge.
FREE_VERSE_WIDTH = 0.8
# Two or more empty lines between paragraphs mark a new scene, but a larger gap is the layout of a title page.
SCENE_GAP = 2.8
SCENE_MAX = 6
# One empty line is a scene break only after a paragraph of several lines and before a full line, because letters and dates are short.
SCENE_LINE = 1.7
# Lines closer than this many line pitches have no empty line between them.
PLAIN_STEP = 1.3
# With fewer paragraph starts without an empty line than this part, the empty lines are the paragraph style of the book.
PLAIN_SHARE = 0.25
# A book with more short lines than this part inside its paragraphs has a ragged right edge.
RAGGED_BOOK = 0.2
# A section number after a short mark, as in "T 2.1.4.", starts a numbered rule, not a new scene.
SECTION_NUMBER = re.compile(r'\S{0,2}\s?\d+(?:\.\d+)+\.?\s')
# A full line ends this many line heights or less before the right edge of the text.
FULL_ROOM = 2
# A scene can end with a quote, and some languages close a quote with the high left mark; a colon comes before a quote block.
SCENE_END = re.compile(r'[.!?…]["»”’“)\]]*$')
# A new scene starts with a word, a quote or a dialogue dash, but a footnote or a numbered section starts with its mark.
SCENE_START = re.compile(r'[^\W\d_]|[„"«“‘(—–-]')
# Verse has no indents, so a smaller gap than in prose starts a new stanza.
STANZA_GAP = 1.3
# A page where this many lines name headings of other pages is a printed table of contents.
CONTENTS_LINES = 2
# A contents found by its page numbers needs this many titles that agree on one page offset.
CONTENTS_OFFSET_LINES = 3
# The title at the start of a longer entry has at least this many letters.
ENTRY_START = 5
# This many titles of the contents that other rules found too give the level of all its titles.
LISTED_TITLES = 3
CHAPTER_STARTS = 0.8
# Body type of one book changes less than this factor from page to page, so a larger type is a page of other type.
TYPE_CHANGE = 1.25
# A book has fewer chapters than half its pages; more headings than that are subheadings, unless they are this much larger than most.
HEAD_RATE = 0.5
# Titles at the top of a page with this difference in type size and in place, in heights of the type, are on one level.
EVEN_TYPE = 0.08
EVEN_PLACE = 1.5
EVEN_TITLES = 4
# A part of a chapter with its number can stand at the top of a page too.
EVEN_NUMBER = re.compile(r'\W*(?:\d{1,3}|[IVXLCĮ]{1,6})[.)]')
# A file with less text than this shows an almost empty screen, so the next chapter title stays in it.
MIN_FILE_LETTERS = 40
# A line this many line heights tall holds a drop cap of two or more lines.
CAP_LINES = 2
# A page with this many short lines inside its paragraphs has no right alignment.
RAGGED_LINES = 2
# A short line inside a paragraph without right alignment still fills this share of the text width, unlike a line of dialogue or verse.
RAGGED_WIDE = 0.75
# A line at the right edge is a date or an address only when it is shorter than this share of the text width.
RIGHT_SHARE = 0.5
# In a play, this many names stand this many times alone on a line, and this part of all lines is a name.
SPEAKER = re.compile(r'([^\W\d_][^.,;:!?…«»„“”"—–]+)[.:]?')
SPEAKER_WORDS = 4
SPEECHES = 5
SPEAKERS = 5
SPEECH_SHARE = 0.05
# A speech ends with a full stop, a bracket or a dash, and OCR loses some of them.
SPEECH_END = re.compile(r'[.!?…:)–—-]["»”’“)\]]*$')
SPEECH_CUTS = 0.25
SUBHEAD_STEP = 1.25
# A list item starts with its number, and the next item comes within this many lines.
LIST_START = re.compile(r'^\(?(\d{1,2})[.)]\s+\S')
LIST_GAP = 12
# A paragraph of this many characters is prose, not a list or verse, so a lower-case line after it goes on with it.
LONG_PARAGRAPH = 120
# A verse line is rarely this wide a part of the text width, so a lower-case line after such a line goes on.
WIDE_LINE = 0.6
# Two lines of one row overlap by most of their height, and the gap between them is not wider than a few letters.
ROW_SHARE = 0.5
ROW_GAP = 2
# On a page of prose, at least this part of the body lines reach the right margin, but the lines of free verse end anywhere.
PROSE_FULL = 0.5
# One wide scan can make all pages of a PDF too wide, so a page counts as no wider than this part of its height.
PAGE_SHAPE = 0.85
# The lines around a line that give the right edge of its block of text.
FIT_LINES = 3
# A part beside a part is another column only when it is about as wide, because line numbers and side notes are narrow.
COLUMN_SHARE = 0.5
# A ragged or centered quote leaves a few type heights of room at a line end, and a verse line usually leaves more.
FIT_ROOM = 5
# The middles of two centered lines are this many type heights apart at most, because of OCR boxes.
CENTER_MIN = 2
# Centered verse has most of its lines on one middle, right of the left edge of the page.
CENTER_SHARE = 0.6
# An en dash is about as wide as a small letter, and an em dash about twice as wide.
EM_DASH_WIDTH = 1.5
DASHES = ('-', '–', '—')
CHAPTER_NUMBER = r'\W*(\d{1,3}|[IVXLC]{1,6})\W*'
# The dots between a title and its page number in a printed contents.
CONTENTS_DOTS = re.compile(r'(?:[.…·•]\s*){5,}.*\d\W*$')
# Three or more letters with a space after each, as in "P r o l o g".
SPACED_LETTERS = re.compile(r'(?<![^\W\d_])(?:[^\W\d_]\s){2,}[^\W\d_](?![^\W\d_])')
# The library codes of the imprint page.
BOOK_CODE = re.compile(r'(?:UDK|UDC|BBK|УДК|ББК|ISBN|ISSN)\b[\s:]*[\dXх]')
VOWEL = re.compile(r'[^\W\d_bcdfghjklmnpqrstvwxzčšžćńśźżłřťďňßñçбвгджзйклмнпрстфхцчшщ]', re.IGNORECASE)
# Below this confidence of its words, a title can be the marks of a drawing.
UNSURE_TITLE = 40
# A word has no letter three times in a row, but the marks of a drawing do.
TRIPLE = re.compile(r'(.)\1\1', re.IGNORECASE)
# A book has a real short word this many times.
KNOWN_WORD = 5
# OCR mixes small and capital letters in a long word, but a mark of a drawing with mixed letters is short.
MIXED_WORD = 5
# A few dashes can be marks of a table or a list, so the width of the book needs this many.
DASH_SAMPLES = 20
# A chapter without a title starts lower on a new page, by this part of the page height below the text start of most pages.
LOWERED_START = 0.12
# A smaller step down needs more pages with it, and nearly all of them must start with a new sentence.
EVEN_LOWERED, EVEN_STARTS, EVEN_OPEN = 0.07, 10, 0.9
# The chapter starts of a book have one drop, so a start needs two other pages with a near drop, in line pitches.
START_MATCH = 2
START_PAGES = 3
# Title pages and short end pages have few lines, but a chapter page has this many lines of the body.
START_LINES = 8
# A chapter label or a chapter number and the title below it have at most this many line pitches between them.
LABEL_GAP = 3


def _vocabulary(lines):
    words = {}
    for ln in lines:
        for w in WORD.findall(ln.text):
            words[w.lower()] = words.get(w.lower(), 0) + 1
    return words


class _Rules:
    def __init__(self, height, size, pitch, vocabulary, sections=frozenset(), strays=frozenset()):
        self.height, self.size, self.pitch, self.vocabulary = height, size, pitch, vocabulary
        # The ids of the chapter numbers in the type of the body, which their place and their order show.
        self.sections = sections
        # {id: ids of the next lines} for the first lines of the numbered titles in capitals.
        self.titled = {}
        # {line id: ids of all lines of the title}, for the titles in capitals at the right edge.
        self.right_titles = {}
        # The ids of the numbers that stand as chapter numbers but have no order, such as ornaments that OCR read as numbers.
        self.strays = strays
        # True when the book has an empty line between most paragraphs, so that it has no meaning.
        self.spaced = False
        # The usual width of the pages of prose, or 0 in a book without them.
        self.prose_width = 0
        # True when most pages of the book are verse.
        self.poems = False
        # The ids of the note lines in the body type that cut a sentence.
        self.cuts = frozenset()
        # {line id: number of the entry} for the title lines that the printed contents name.
        self.listed = {}
        # The numbers of the entries without a page number.
        self.open_entries = frozenset()
        # True for a book of poems where the ends of long lines stand at the right edge below them.
        self.runovers = False
        # The numbers of the entries that go on in the next line of the contents.
        self.long_entries = frozenset()
        # The ids of the lines with only the name of a speaker, in a play.
        self.speakers = frozenset()
        # The ids of the lines that start with the name of a speaker and a mark, in a play.
        self.speeches = frozenset()
        # The counts of the words after a hyphen at a line end, because such a part of a word is no word of the book.
        self.fragments = {}

    def indented(self, ln, left):
        return left is not None and INDENT_MIN * self.height <= ln.left - left <= INDENT_MAX * self.height

    def full(self, ln, right):
        return right is not None and ln.right >= right - SHORT_END * self.height

    def _speaks(self, ln):
        # The title of a scene repeats in each act, but it has a number or a larger type than a name.
        return id(ln.line) in self.speakers and ln.size < HEAD_SIZE * self.size and not re.search(r'\s[IVXLC]+\W*$', ln.text)

    def heading(self, ln, left, right):
        if id(ln.line) in self.sections or id(ln.line) in self.titled:
            return True
        if id(ln.line) in self.strays or self._speaks(ln):
            return False
        # A full line of the body is never a heading, even with tall letters.
        if ln.words > HEAD_MAX_WORDS:
            return False
        # The word height of a short line is unsure, so a sentence in lower case and a type near the body size is text.
        if (ln.size < SENTENCE_HEAD_SIZE * self.size and SENTENCE_END.search(ln.text) and not ln.text.rstrip().endswith(':')
                and any(c.islower() for c in ln.text) and not _bold(ln)):
            return False
        if ln.size < HEAD_SIZE * self.size:
            # A title in bold type of the body size is a heading too, when it is alone between gaps and ends without a mark.
            words = [w for w in ln.line.words if re.search(r'[^\W\d_]', w.text)]
            bold = words and all('b' in (w.style or '') for w in words) and not re.search(r'[.,;:]$', ln.text)
            # A short speech can stand in bold type, and its dash and its mark at the end show it.
            if not bold or ln.text.lstrip()[:1] in DASHES and SENTENCE_END.search(ln.text):
                return False
        if self.full(ln, right) and left is not None and ln.left - left < INDENT_MIN * self.height:
            return False
        return all(gap is None or gap >= HEAD_SPACE * self.pitch for gap in (ln.above, self._title_lines(ln)[-1].below))

    def one_title(self, a, b):
        # In the body type, a bold line above plain text is no title line of that text, so only the strict size rule joins them.
        large = min(a.size, b.size) >= HEAD_SIZE * self.size
        return abs(a.size - b.size) <= SAME_TYPE * b.size or (large or _bold(a) and _bold(b)) and same_type(a, b)

    def _title_lines(self, ln, most=None):
        # A title of several lines has a small gap between its lines, so the gap below counts after its last line.
        lines = [ln]
        while (lines[-1].next is not None and self.one_title(lines[-1].next, ln) and lines[-1].below is not None
               and lines[-1].below < HEAD_SPACE * self.pitch and (most is None or len(lines) < most)):
            lines.append(lines[-1].next)
        return lines

    def caps_title(self, ln, right):
        # Gives the lines of a title in capitals, one to three short lines between two wide gaps, or None.
        if self._speaks(ln):
            return None
        lines = self._title_lines(ln, CAPS_LINES)
        nxt = lines[-1]
        if ln.above is not None and ln.above < HEAD_SPACE * self.pitch or nxt.below is not None and nxt.below < HEAD_SPACE * self.pitch:
            return None
        for x in lines:
            letters = [c for c in x.text if c.isalpha()]
            if len(letters) < 3 or any(c.islower() for c in letters) or x.words > HEAD_MAX_WORDS or self.full(x, right):
                return None
        return lines

    def align(self, ln, left, right):
        if left is None or right is None:
            return ''
        middle = (ln.left + ln.right) / 2
        if ln.left - left > INDENT_MAX * self.height and abs(middle - (left + right) / 2) < 2 * self.height:
            return 'center'
        return ''

    def right_line(self, ln, left, right, alone=True):
        # A short line at the right edge, such as the date or the address of a letter, is a paragraph of its own.
        return (left is not None and right is not None and ln.left - left > INDENT_MAX * self.height and right - ln.right < SHORT_END * self.height
                and ln.width <= RIGHT_SHARE * (right - left) and len(re.findall(r'[^\W\d_]{2,}|\d+' if alone else r'[^\W\d_]{2,}', ln.text)) >= 2 and re.search(r'[.,]$', ln.text.rstrip()))

    def goes_on(self, a, b, left, right, skip=0.0, length=0, prose=False):
        # True when line b goes on with the paragraph of line a; skip is the height of the pictures between them.
        same_page = a.part is b.part
        # A lower-case start after a hyphen, or after a long paragraph that ends with a letter or a comma, goes on with the sentence.
        if b.text[:1].islower() and (SPLIT_END.search(a.text) or length >= LONG_PARAGRAPH and re.search(r'[^\W\d_,]$|,$', a.text)):
            return True
        # A quote with a ragged right edge has no full lines, but its sentence goes on in lower case after a wide line.
        if (prose and b.text[:1].islower() and re.search(r'[^\W\d_]$|,$', a.text) and left is not None and right is not None
                and a.width >= WIDE_LINE * (right - left) and a.part is b.part and b.top - a.top <= GAP_BREAK * self.pitch):
            return True
        a_right = right if same_page else a.edges[1]
        if self.indented(b, left):
            return False
        if a_right is not None and not self.full(a, a_right):
            return False
        if same_page:
            # The margins of a picture make a large gap, so only the indent and the line ends decide around a picture.
            return skip > 0 or b.top - a.top <= GAP_BREAK * self.pitch
        # A page break ends a paragraph after the end of a sentence, unless the next page goes on in lower case.
        return not SENTENCE_END.search(a.text) or b.text[:1].islower()

    def _double_name(self, first, second):
        # Tells if the book has the second part as a word, or the name with its hyphen, perhaps with other endings.
        def form(word, part):
            stem = part[:max(4, len(part) - 2)]
            return word == part or len(part) >= 4 and word.startswith(stem) and abs(len(word) - len(part)) <= 2
        for word, count in self.vocabulary.items():
            parts = word.split('-')
            if len(parts) == 2 and form(parts[0], first) and form(parts[1], second) or form(word, second) and count > self.fragments.get(word, 0):
                return True
        return False

    def glue(self, a, b, known=False):
        # A hyphen at a line end goes, unless the book has the same word with its hyphen more often than without it.
        m = SPLIT_END.search(a.text)
        first = WORD.match(b.text)
        if not m or not first:
            return False
        joined = (m.group(1) + first.group(0)).lower()
        hyphened = (m.group(1) + '-' + first.group(0)).lower()
        if min(len(m.group(1)), len(first.group(0))) > 1 and (m.group(1) + first.group(0)).isupper():
            # A double name in capitals can break at its own hyphen, and then its second part is mostly a word of the book too.
            if self.vocabulary.get(joined, 0) > self.vocabulary.get(hyphened, 0):
                return True
            return bool(VOWEL.search(m.group(1))) and not self._double_name(m.group(1).lower(), first.group(0).lower())
        if not b.text[:1].islower():
            return False
        # A split leaves two letters or more on a line, so one letter before the hyphen is a part of a name such as "L-aspartil".
        if len(m.group(1)) == 1:
            return False
        # A poet can end a line with a hyphen, so a verse line joins only into a word that the book has elsewhere.
        if known and not self.vocabulary.get(joined, 0):
            return False
        return self.vocabulary.get(hyphened, 0) <= self.vocabulary.get(joined, 0) or self.vocabulary.get(hyphened, 0) == 0


def _wrapped(lines, pictures, scale):
    # Gives the ids of the lines inside the box of a picture, where the text goes around the picture shape.
    out = set()
    for _, p in pictures:
        x, y, w, h = (v * scale for v in p.box)
        out.update(id(ln) for ln in lines if ln.left < x + w and ln.right > x and ln.top >= y and ln.bottom <= y + h)
    return out


def _side_edges(lines, pictures, scale, height, pitch):
    # Gives {line id: (left, right)} for the lines beside a picture, because the page edges make each of them look short.
    out = {}
    for _, p in pictures:
        x, y, w, h = (v * scale for v in p.box)
        # The text keeps a margin around the picture, so a line just above or below the picture box is beside it too.
        rows = [ln for ln in lines if ln.bottom >= y - pitch and ln.top <= y + h + pitch]
        before = [ln for ln in rows if ln.right <= x + height]
        after = [ln for ln in rows if ln.left >= x + w - height]
        # One line beside a picture is a caption or a mark, not a column of text.
        if len(before) >= 2:
            edge = quantile([ln.right for ln in before], 0.8)
            out.update((id(ln), (out.get(id(ln), (None, None))[0], edge)) for ln in before)
        if len(after) >= 2:
            edge = quantile([ln.left for ln in after], 0.2)
            out.update((id(ln), (edge, out.get(id(ln), (None, None))[1])) for ln in after)
    return out


def _centered(lines, left, height):
    # True when most lines share one middle and start right of the left edge, as centered poem lines do, but full lines do not.
    if len(lines) < 3 or left is None:
        return False
    middle = median([(ln.left + ln.right) / 2 for ln in lines], 0)
    on = [ln for ln in lines if abs((ln.left + ln.right) / 2 - middle) <= CENTER_MIN * height and ln.left - left >= INDENT_MIN * height]
    # Dialogue lines start at one indent and full lines end at one edge, but centered lines of other lengths start and end at other places.
    return (len(on) >= CENTER_SHARE * len(lines) and max(ln.left for ln in on) - min(ln.left for ln in on) > CENTER_MIN * height
            and max(ln.right for ln in on) - min(ln.right for ln in on) > CENTER_MIN * height)


def _verse(lines, left, height):
    # Most lines of verse start at the left margin with a capital letter, also inside a sentence, and few start with a dash.
    if len(lines) < VERSE_MIN_LINES or left is None:
        return False
    texts = [ln.text for ln in lines]
    starts = [re.search(r'[^\W\d_]', t) for t in texts]
    upper = sum(1 for m in starts if m and m.group(0).isupper())
    dashes = sum(1 for t in texts if t[:1] in '-–—')
    inside = sum(1 for a, m in zip(texts, starts[1:]) if m and m.group(0).isupper() and (a[-1:].isalpha() or a[-1:] in ',;'))
    aligned = sum(1 for ln in lines if ln.left - left <= height)
    n = len(lines)
    if upper * 10 < 6 * n or dashes * 5 >= n or inside * 10 < 3 * (n - 1):
        return False
    # A page of prose with a song in it has two edges too, but its lines go on in lower case.
    goes_on = [m for a, m in zip(texts, starts[1:]) if m and (a[-1:].isalpha() or a[-1:] in ',;-')]
    if aligned * 10 >= 6 * n:
        return True
    # A bibliography and an index have a hanging indent and many capitals too, but also years and page numbers.
    numbers = sum(any(c.isdigit() for c in t) for t in texts)
    return numbers * 5 < n and inside >= POEM_CAPITALS * len(goes_on) and _two_edges(lines, height) >= TWO_EDGES * n


def _two_edges(lines, height):
    # A poet can indent each second stanza or line, and then most lines start at one of two left edges.
    def largest(lefts):
        return max(([x for x in lefts if abs(x - left) <= SAME_LEFT * height] for left in set(lefts)), key=len, default=[])
    lefts = [ln.left for ln in lines]
    first = largest(lefts)
    taken = set(first)
    return len(first) + len(largest([x for x in lefts if x not in taken]))


def _deep_poems(lines, left, right, rules):
    # A poem in a page of prose stands far right of a new paragraph, with one left edge and different line ends.
    found = set()
    if left is None or right is None:
        return found
    width, near = right - left, SAME_LEFT * rules.height
    # Without some full lines of prose, the sides of the text are not known.
    if width <= 0 or sum(ln.left - left <= near and right - ln.right <= near for ln in lines) < DEEP_PROSE:
        return found

    def most(values):
        return max((sum(abs(a - b) <= near for b in values) for a in values), default=0)

    def close(run):
        n = len(run)
        if n < DEEP_LINES or any(ln.text.rstrip()[-1:] in '-¬' for ln in run[:-1]):
            return
        middles = [(ln.left + ln.right) / 2 for ln in run]
        starts, ends = most([ln.left for ln in run]), most([ln.right for ln in run[:-1]])
        # Each line of a dialogue starts with a dash or a quote mark, and short paragraphs end a sentence on most lines.
        if 5 * sum(ln.text[:1] in '-–—' for ln in run) >= n or 2 * sum(ln.text.lstrip()[:1] in OPEN_QUOTES for ln in run) > n or 2 * sum(SENTENCE_END.search(ln.text) is not None for ln in run) > n:
            return
        upper = sum(ln.text.lstrip(QUOTES + '„ ')[:1].isupper() for ln in run)
        # Without capitals, prose with a ragged edge looks the same, but there the next word never has room at the line end.
        edge, open_ = max(ln.right for ln in run), [(a, b) for a, b in zip(run, run[1:]) if not SENTENCE_END.search(a.text)]
        room = sum(edge - a.right > b.width / max(1, len(b.text)) * (len(b.text.split()[0]) + 1) for a, b in open_ if b.text.strip())
        if upper < POEM_CAPITALS * n and (not room or 4 * room < len(open_)):
            return
        # A short run can be an author with a title, or a dialogue, so it needs the end of a sentence and no speakers.
        if n < VERSE_MIN_LINES and (upper < n or not SENTENCE_END.search(run[-1].text) or any(SPEAKER_MARK.match(ln.text) or ln.text.isupper() for ln in run)):
            return
        # The lines of a title have one middle, the lines of a quote in prose have one end, and an address has numbers.
        if (starts < max(DEEP_LINES, DEEP_STARTS * n) or n > 3 and ends > DEEP_ENDS * n or most(middles) == n and starts < n
                or sum(any(c.isdigit() for c in ln.text) for ln in run) * 5 >= n):
            return
        found.update(id(ln) for ln in run)
    run = []
    for ln in lines:
        if run and (run[-1].part is not ln.part or not 0 < ln.top - run[-1].top <= SCENE_GAP * rules.pitch):
            close(run)
            run = []
        if (ln.left - left > DEEP_INDENT * width and right - ln.right > SHORT_END * rules.height and id(ln.line) not in rules.speakers
                and not BLOCK_ITEM.match(ln.text) and not rules.heading(ln, left, right)):
            run.append(ln)
        else:
            close(run)
            run = []
    close(run)
    return found


def _prose_between(lines, rules):
    # An essay can have a page with more verse than prose, and there only the lines from edge to edge show the prose.
    if not lines:
        return set(), None, None
    left, right, near = min(ln.left for ln in lines), max(ln.right for ln in lines), rules.height
    # The longest lines of free verse meet the same edge by chance, but not at the width of the prose of the book.
    if not rules.prose_width or abs(right - left - rules.prose_width) > SAME_WIDTH * near:
        return set(), None, None
    runs, run = [], []
    for ln in lines:
        full = right - ln.right <= near
        # The first line of a paragraph has an indent, and its next lines start at the left edge of the page.
        if run and ln.part is run[-1].part and right - run[-1].right <= near and ln.left - left <= SAME_LEFT * near and 0 < ln.top - run[-1].top <= SET_OFF_GAP * rules.pitch:
            run.append(ln)
            continue
        runs.append(run)
        run = [ln] if full and ln.left - left <= INDENT_MAX * near else []
    # Two lines of a play or of a poem can start with capitals, but some line of a paragraph starts in lower case.
    runs = [run for run in runs + [run] if any(ln.text[:1].islower() for ln in run[1:])]
    prose = {id(ln) for run in runs for ln in run}
    verse = [ln for ln in lines if id(ln) not in prose]
    # The lines of an index and of a bibliography have years and page numbers.
    if 5 * sum(any(c.isdigit() for c in ln.text) for ln in verse) >= len(verse) > SET_OFF_LINES:
        return set(), None, None
    # Long verse lines come near the right edge too, so the other lines must be clearly shorter and stand apart from the edge.
    if (not runs or len(verse) < DEEP_LINES
            or median([ln.width for ln in verse]) > PROSE_BESIDE * (right - left)
            or 2 * sum(ln.left - left >= INDENT_MIN * near for ln in verse) < len(verse)):
        return set(), None, None
    return prose, left, right


def _set_off_poems(lines, left, right, rules):
    # A few verse lines in an essay can start at the paragraph indent, and then only the gaps above and below show them.
    found = set()
    if left is None or right is None:
        return found
    height, gap = rules.height, SET_OFF_GAP * rules.pitch

    def verse(run, before, after):
        first, last = run[0], run[-1]
        n, below = len(run), after is not None and after.part is last.part
        if n < DEEP_LINES or n > SET_OFF_LINES or before is None or before.part is not first.part or first.top - before.top < gap:
            return False
        # The source of a poem can stand below it at the right side.
        source = below and after.left > (left + right) / 2
        if below and not source and after.top - last.top < gap or not below and not before.text.rstrip().endswith(':'):
            return False
        starts = [ln.text.lstrip(QUOTES + '„ ') for ln in run]
        if (any(ln.text[:1] in '-–—' or ln.text.isupper() or SPEAKER_MARK.match(ln.text) or SPLIT_END.search(ln.text) or ln.words < 2 for ln in run)
                or sum(text[:1].isupper() for text in starts) < POEM_CAPITALS * n or 2 * sum(ln.text.lstrip()[:1] in OPEN_QUOTES for ln in run) > n):
            return False
        # An address, a list and the lines of a table have numbers.
        if any(c.isdigit() for ln in run for c in ln.text):
            return False
        # The scene headings of a play have no mark at their end, and its speeches start with a name in capitals.
        if last.text.rstrip()[-1:].isalpha() or any((name := WORD.match(ln.text)) and len(name[0]) > 2 and name[0].isupper() for ln in run):
            return False
        # Short paragraphs end a sentence on each line, and the lines of a poem go on.
        return any(not SENTENCE_END.search(ln.text) for ln in run[:-1])
    run, before = [], None

    def close(after):
        if run and verse(run, before, after):
            found.update(id(ln) for ln in run)
        run.clear()
    last = None
    for ln in lines:
        inset = (INDENT_MIN * height <= ln.left - left <= INDENT_MAX * height and right - ln.right > SET_OFF_ROOM * (right - left)
                 and id(ln.line) not in rules.speakers and not BLOCK_ITEM.match(ln.text) and not rules.heading(ln, left, right))
        if run and not (inset and ln.part is run[-1].part and 0 < ln.top - run[-1].top < gap and abs(ln.left - run[0].left) <= SAME_LEFT * height):
            close(ln)
        if inset:
            if not run:
                before = last
            run.append(ln)
        last = ln
    close(None)
    return found


def _poem_parts(lines, left, right, rules):
    # A song in a page of prose is an indented block of short lines with capitals, and its lines must not become paragraphs.
    found, run = set(), []

    def close():
        # The line that names the speaker or the song belongs to the prose.
        while run and run[0].text.rstrip().endswith(':'):
            run.pop(0)
        # A short paragraph next to the song starts at the indent of the other paragraphs, left of the song, and is a whole sentence.
        near, ids = SAME_LEFT * rules.height, {id(ln) for ln in run}
        edge = median([ln.left for ln in run], 0) - near

        def paragraph(ln):
            return ln.left < edge and SENTENCE_END.search(ln.text) and any(abs(o.left - ln.left) <= near for o in lines if id(o) not in ids and o.part is ln.part)
        while run and paragraph(run[0]):
            run.pop(0)
        while len(run) > 1 and paragraph(run[-1]) and SENTENCE_END.search(run[-2].text):
            run.pop()
        # Each speech of a dialogue starts with a quotation mark, but a poem has it at the start of a speech only.
        quoted = sum(ln.text.lstrip()[:1] in OPEN_QUOTES for ln in run)
        inside = [b for a, b in zip(run, run[1:]) if a.text.rstrip()[-1:].isalpha() or a.text.rstrip()[-1:] in ',;']
        upper = [ln for ln in run if ln.text.lstrip(QUOTES + '„ ')[:1].isupper()]
        if (len(run) >= VERSE_MIN_LINES and 2 * quoted < len(run) and len(upper) >= POEM_CAPITALS * len(run) and 10 * len(inside) >= 3 * (len(run) - 1)
                and sum(ln in upper for ln in inside) >= POEM_CAPITALS * len(inside) and _two_edges(run, rules.height) >= TWO_EDGES * len(run)):
            found.update(id(ln) for ln in run)
        run.clear()
    if left is None or right is None:
        return found
    for ln in lines:
        if run and (run[-1].part is not ln.part or not 0 < ln.top - run[-1].top <= SCENE_GAP * rules.pitch):
            close()
        if (ln.left - left >= INDENT_MIN * rules.height and id(ln.line) not in rules.speakers and right - ln.right > SHORT_END * rules.height and not BLOCK_ITEM.match(ln.text) and not SPLIT_END.search(ln.text)
                and not ((name := SPEECH_START.match(ln.text)) and name[1].isupper())
                and not rules.heading(ln, left, right)):
            run.append(ln)
        else:
            close()
    close()
    return found


def _indent_stanzas(lines, height):
    # A poet can set each second stanza further right without an empty line, so the first lines at a new indent start stanzas.
    runs = []
    for ln in lines:
        if runs and runs[-1][-1].part is ln.part and abs(runs[-1][0].left - ln.left) <= SAME_LEFT * height:
            runs[-1].append(ln)
        else:
            runs.append([ln])
    # A step inside a sentence is a step of the poet, and a turned scan moves the left edge a little.
    return {id(b[0]) for a, b in zip(runs, runs[1:]) if min(len(a), len(b)) >= STANZA_LINES and a[0].part is b[0].part
            and SENTENCE_END.search(a[-1].text) and not b[0].text[:1].islower() and abs(a[0].left - b[0].left) >= INDENT_MIN * height}


def _drop_book_style(book):
    # Some fonts of a text layer have the name of a bold or italic type for the whole book, and then the style says nothing.
    words = [wd for page in book.pages for ln in page.lines if ln.role == 'text' for wd in ln.words]
    letters = sum(len(wd.text) for wd in words)
    for style in 'bi':
        other = sum(len(wd.text) for wd in words if style not in (wd.style or ''))
        # Words of another type inside the lines stand out, so then the style of the book stays.
        inside = sum(len(wd.text) for page in book.pages for ln in page.lines if ln.role == 'text' and any(style in (wd.style or '') for wd in ln.words)
                     for wd in ln.words if style not in (wd.style or ''))
        if letters and other <= (1 - BOOK_STYLE) * letters and (inside <= STYLE_NOISE * letters or 2 * inside <= other):
            for page in book.pages:
                for ln in page.lines:
                    ln.words = [dataclasses.replace(wd, style=wd.style.replace(style, '')) if style in (wd.style or '') else wd for wd in ln.words]


def _bold_runs(book, body):
    # Quoted stanzas can be in small bold type while the notes of the same size are plain, and a title seldom takes three lines.
    words, runs = collections.Counter(), collections.Counter()
    found, stacked, place = collections.defaultdict(list), set(), {}
    for page in book.pages:
        run = []
        own = sorted((ln for ln in page.lines if ln.role == 'text' and ln.words), key=lambda ln: ln.box[1])
        scale = 72 / (page.dpi or 72)
        edge = median([ln.box[0] for ln in own], 0)
        for ln in [*own, None]:
            style = _small_bold_style(ln, page, body) if ln else None
            if run and (style != run[-1][0] or ln.box[1] - run[-1][1].box[1] >= 2 * max(ln.box[3], run[-1][1].box[3])):
                if len(run) >= BOLD_RUN:
                    runs[run[0][0]] += sum(len(x.words) for _, x in run)
                    stacked |= {id(x) for _, x in run}
                run = []
            if style:
                run.append((style, ln))
                words[style] += len(ln.words)
                found[style].append(ln)
                place[id(ln)] = scale * ln.box[3], scale * (ln.box[0] - edge)
    chosen = []
    for style, lines in found.items():
        if runs[style] < max(SMALL_BOLD_WORDS, BOLD_RUN_SHARE * words[style]):
            continue
        # A single line is a part of a stanza only with the size and the indent of the runs, because a subheading has its own.
        size, indent = (median([place[id(ln)][k] for ln in lines if id(ln) in stacked]) for k in (0, 1))
        chosen += [ln for ln in lines if id(ln) in stacked
                   or abs(place[id(ln)][0] - size) <= 0.1 * size and abs(place[id(ln)][1] - indent) <= 2 * size]
    return chosen


def _small_bold_style(ln, page, body):
    # Gives the style of a line that is all in small bold type, because a bold word in a plain line is only a stress.
    styles = [wd.style or '' for wd in ln.words if re.search(r'[^\W\d_]', wd.text)]
    if not styles or not all('b' in s for s in styles) or 72 * ln.box[3] / (page.dpi or 72) >= SMALL_BOLD_TYPE * body:
        return None
    return 'bi' if 2 * sum('i' in s for s in styles) >= len(styles) else 'b'


def _drop_small_bold(book):
    # The makers of text layers often take a bold font for all text in small type, such as the notes and the imprint.
    lines = [(round(72 * ln.box[3] / (page.dpi or 72), 1), ln) for page in book.pages for ln in page.lines if ln.role == 'text' and ln.words]
    body = median([size for size, ln in lines for _ in ln.words], 0)
    sizes = {}
    for size, ln in lines:
        if size < SMALL_BOLD_TYPE * body:
            sizes.setdefault(size, []).append(ln)
    small = {size: own for size, own in sizes.items() if sum('b' in (wd.style or '') for ln in own for wd in ln.words) >= SMALL_BOLD * sum(len(ln.words) for ln in own)}
    # A bold title or caption in small type stands alone, but the notes have such lines one below the other.
    chosen = {id(ln) for own in small.values() for ln in own if len(ln.words) >= BODY_WORDS}
    stacked = set()
    for page in book.pages:
        own = sorted((ln for ln in page.lines if ln.role == 'text' and ln.words), key=lambda ln: ln.box[1])
        for a, b in zip(own, own[1:]):
            if id(a) in chosen and id(b) in chosen and b.box[1] - a.box[1] < 2 * max(a.box[3], b.box[3]):
                stacked |= {id(a), id(b)}
    dropped = [ln for own in small.values() for ln in own]
    if sum(len(ln.words) for ln in dropped if id(ln) in stacked) < SMALL_BOLD_WORDS:
        dropped = []
    for ln in dropped + _bold_runs(book, body):
        # A short line in capitals can be the author above a title, and the heading rules need its bold type.
        if len(ln.words) <= HEAD_MAX_WORDS and ln.text.isupper():
            continue
        ln.words = [dataclasses.replace(wd, style=wd.style.replace('b', '')) if 'b' in (wd.style or '') else wd for wd in ln.words]


def _run_ends(lines, height):
    # The end of a verse line that is too long for the page stands below it at the right edge.
    if not lines:
        return [], [], 0
    left, right = min(ln.left for ln in lines), max(ln.right for ln in lines)
    width = right - left
    found = [(a, b) for a, b in zip(lines, lines[1:]) if a.part is b.part and 0 < b.top - a.top <= STANZA_GAP * RUNOVER_STEP * height
             and a.left - left <= RUNOVER_INDENT * width <= b.left - left and right - b.right <= 2 * height
             and a.right + b.width > right and not b.text[:1] in '-–—•*']
    # A capital after the end of a sentence can be the name of an author, so such a pair is no sign for the page.
    sure = [(a, b) for a, b in found if not (SENTENCE_END.search(a.text) and b.text[:1].isupper())]
    # The first word of the end has no room on the line above, but a step of the poet mostly has it.
    tight = sum(a.right + b.width * (len(b.text.split()[0]) + 1) / len(b.text) > right for a, b in sure)
    return found, sure, tight


def _book_runovers(pages, height):
    # The printer can move more words than one to the next line, so all pages together show that these ends are no steps.
    ends = [_run_ends(lines, height) for _, lines, _ in pages]
    ends = [(sure, tight) for _, sure, tight in ends if len(sure) >= RUNOVERS]
    return sum(tight for _, tight in ends) >= RUNOVER_TIGHT * max(1, sum(len(sure) for sure, _ in ends))


def _runovers(lines, height, book):
    # Gives the ends that join the line above, and True when the lines are verse, because the steps of a poet are verse too.
    found, sure, tight = _run_ends(lines, height)
    if len(sure) < max(RUNOVERS, RUNOVER_SHARE * len(lines)):
        return set(), False
    right = max(ln.right for ln in lines)
    pairs = {id(ln) for pair in found for ln in pair}
    # The lines of justified prose share one right edge, but long verse lines end at different places.
    full = sum(id(ln) not in pairs and right - ln.right <= PROSE_EDGE * height for ln in lines)
    if full >= RUNOVER_FULL * (len(lines) - len(found)):
        return set(), False
    # A clear page decides for itself, and the other pages of the book decide for a page with few sure ends.
    joins = tight >= RUNOVER_TIGHT * len(sure) or tight and book
    return {id(b) for _, b in found} if joins else set(), True


def _poem_book(pages, scales, rules, contents):
    # In a book of poems, a page of long or stepped lines is a poem too, although it alone looks like prose.
    count = verse = 0
    for page, lines, _ in pages:
        if page.number in contents:
            continue
        left, right = body_edges(lines, rules.height)
        rest = [ln for ln in _notes(lines, rules.height, rules.pitch, cuts=rules.cuts)[0] if not rules.heading(ln, left, right)]
        if len(rest) >= FREE_VERSE_LINES:
            count += 1
            verse += _verse(rest, left, rules.height) or _free_verse(rest, rules.height, page.width * scales[page.number])
    return verse >= POEM_PAGES and verse >= POEM_SHARE * count


def _free_verse(lines, height, span, before=0, poems=False):
    # A poet ends a line where the next word has room, and the end of a poem on the next page can be short.
    if len(lines) < (FREE_VERSE_PAIRS if before else FREE_VERSE_LINES):
        return False
    left, right = quantile([ln.left for ln in lines], 0.2), max(ln.right for ln in lines)
    aligned = sum(abs(ln.left - left) <= height for ln in lines)
    dashes = sum(ln.text[:1] in '-–—' for ln in lines)
    # A list and the names of a colophon have marks or numbers at the start, and prose splits words at the line ends.
    numbers = sum(ln.text[:1].isdigit() for ln in lines)
    splits = sum(bool(SPLIT_END.search(ln.text)) for ln in lines)
    if (dashes + numbers) * 5 >= len(lines) or splits * 10 >= len(lines):
        return False
    near = [(a, b) for a, b in zip(lines, lines[1:]) if a.part is b.part and 0 < b.top - a.top <= 2 * STANZA_GAP * height]
    pairs = [(a, b) for a, b in near if b.text[:1].islower()]
    wide, right = right - left > FREE_VERSE_WIDTH * span, max(right, left + before)
    # One line that sticks out must not give room to all other lines of a page of prose.
    margin = quantile([ln.right for ln in lines], 0.9)

    def edge(pairs):
        # Lines that end at one edge are justified prose in a narrow block, such as a quote or the text beside a picture.
        return max((sum(abs(a.right - o.right) <= height / 2 for a, _ in pairs) for o, _ in pairs), default=0)

    def room(pairs, right):
        return sum(right - a.right > b.width * (len(b.text.split()[0]) + 1) / len(b.text) for a, b in pairs)
    if poems and not splits:
        # The last line of a paragraph is short in prose too, so only the lines inside a sentence count.
        inner = [(a, b) for a, b in near if not SENTENCE_END.search(a.text)]
        ends = sum(abs(a.right - margin) <= height for a, _ in inner)
        if margin - left <= POEM_NARROW * span:
            return True
        if margin - left <= POEM_WIDTH * span:
            return edge(near) <= FREE_VERSE_EDGE * len(near) or room(inner, margin) >= POEM_ROOM * len(inner)
        if len(inner) >= FREE_VERSE_PAIRS and ends < POEM_ENDS * len(inner) and room(inner, margin) >= POEM_ROOM * len(inner):
            return True
    if aligned < FREE_VERSE_ALIGNED * len(lines):
        return False
    # Prose with a ragged edge has long lines too, so long lines need more line ends with room.
    if len(pairs) >= FREE_VERSE_SURE and room(pairs, margin) >= FREE_VERSE_SURE_ROOM * len(pairs) and room(near, margin) >= len(near) / 2:
        return edge(pairs) <= FREE_VERSE_SURE_EDGE * len(pairs)
    return (not wide and len(pairs) >= (1 if before else FREE_VERSE_PAIRS) and room(pairs, right) >= FREE_VERSE_ROOM * len(pairs)
            and edge(pairs) <= max(FREE_VERSE_EDGE * len(pairs), 1))


def _inside(box, area):
    # Tells if the middle of a line is in a picture.
    x, y = box[0] + box[2] / 2, box[1] + box[3] / 2
    return area[0] <= x <= area[0] + area[2] and area[1] <= y <= area[1] + area[3]


def _picture_labels(page, lines, pictures, rules, scale):
    # Gives the ids of the captions and the map labels of a page that is mostly pictures, which bold type can show as headings.
    boxes = [p.box for _, p in pictures if p.kind == 'picture']
    if sum(w * h for _, _, w, h in boxes) < PICTURE_PAGE * page.width * page.height:
        return frozenset()
    # Small type inside a large picture is a label, also on a page with much text.
    inside = frozenset(id(ln) for ln in lines if ln.size <= LABEL_SIZE * rules.size and id(ln.line) not in rules.sections and any(_inside(ln.line.box, box) for box in boxes))
    # The part can be a band above columns, so the text of the whole page counts.
    every = [LineMeasures(page, ln, scale) for ln in page.lines if ln.role == 'text' and ln.text.strip()]
    if sum(ln.words >= BODY_WORDS and ln.size > LABEL_SIZE * rules.size for ln in every) >= PICTURE_PAGE_LINES:
        return inside
    limit = CAPTION_SIZE if len(every) <= 2 else LABEL_SIZE
    # A chapter number shows its place in the order of the chapters, so its type size does not count.
    return inside | frozenset(id(ln) for ln in lines if ln.size <= limit * rules.size and id(ln.line) not in rules.sections)


# A contents line ends with a row of dots, perhaps with a number after it, or with a number after a gap or a slash.
CONTENTS_END = re.compile(r'(?<=[\s.…·_/|(])\d{1,4}$')
CONTENTS_MARK = re.compile(r'(?:[/|(…_]|\.\.|\s\s)\s?$')
CONTENTS_LEADERS = 4
CONTENTS_RUN = 6
CONTENTS_ENDS = 5
MONTH_DAYS = 31


def _leader(text):
    head = model_contents.before_dots(text)
    return bool(head and re.search(r'[^\W\d_]{3}', head))


def _end_number(text):
    # Gives the page number at the end of a contents line and the text before it, or None.
    m = CONTENTS_END.search(text)
    return (int(m.group()), text[:m.start()]) if m and any(c.isalpha() for c in text[:m.start()]) else None


def _number_column(lines, shown, page, last):
    # Tells whether the page numbers stand before the titles, or on lines of their own above or below them.
    rows, numbers = [], []
    for ln in lines:
        text = ln.text.strip()
        start = model_contents.START_NUMBER.match(text)
        if start:
            numbers.append((int(start.group(1)), [text[start.end():]]))
        elif PAGE_NUMBER.fullmatch(text):
            numbers.append((int(re.sub(r'\D', '', text)), rows[-1:]))
        elif rows and PAGE_NUMBER.fullmatch(rows[-1]):
            numbers[-1][1].append(text)
        rows.append(text)
    values = [n for n, _ in numbers]
    # The dates of a diary and the numbers of a list go up too, but their texts are not the titles of other pages.
    if len(values) < CONTENTS_ENDS or 3 * len(values) < len(lines) or values != sorted(values) or values[-1] - values[0] <= MONTH_DAYS or values[-1] > 2 * last:
        return False
    return _titles_agree({(p - n, letters_of(t), p) for n, texts in numbers for t in texts if len(letters_of(t)) >= 3 for p in shown.get(letters_of(t), ()) if p != page})


def _titles_agree(named):
    # A repeated note, such as "Ibid.", and the notes of one other page agree by chance, so different titles stand on different pages.
    near = [[(key, p) for s, key, p in named if abs(s - step) <= 1] for step in {s for s, _, _ in named}]
    return any(min(len({key for key, _ in found}), len({p for _, p in found})) >= CONTENTS_OFFSET_LINES for found in near)


def _dotted_entries(lines, shown, page):
    # Tells whether rows of dots start with the titles of other pages, because an entry can also name an author or a translator.
    texts = [ln.text.strip() for ln in lines]
    ends = [(_end_number(t), letters_of(t)) for t in texts]
    if sum(map(_leader, texts)) < CONTENTS_LEADERS or 3 * sum(bool(end or _leader(t)) for t, (end, _) in zip(texts, ends)) < 2 * len(texts):
        return False
    numbers = [end[0] for end, _ in ends if end]
    if numbers != sorted(numbers):
        return False
    return _titles_agree({(p - end[0], key, p) for end, key in ends if end for k in range(ENTRY_START, len(key) + 1) for p in shown.get(key[:k], ()) if p != page})


def _contents_pages(pages, size, head_pages):
    # A printed table of contents names the headings of other pages, after it or before it at the end of the book.
    titles = {key: list(numbers) for key, numbers in head_pages.items()}
    for page, lines, _ in pages:
        for ln in lines:
            if ln.size >= HEAD_SIZE * size and ln.words <= HEAD_MAX_WORDS and letters_of(ln.text):
                titles.setdefault(letters_of(ln.text), []).append(page.number)
    # A title in the body type, such as a poem title, is a line of the page that the number of its contents line gives.
    shown, plain = {}, {}
    for page, lines, _ in pages:
        for ln in lines:
            shown.setdefault(letters_of(ln.text), set()).add(page.number)
            if not _leader(ln.text):
                plain.setdefault(letters_of(ln.text), set()).add(page.number)
    named_on, words_on, shapes = collections.Counter(), collections.Counter(), {}
    last = max((page.number for page, _, _ in pages), default=0)
    for page, lines, _ in pages:
        entries, dotted = [], []
        for k, ln in enumerate(lines):
            # The contents name a title in the body type, so a half title in large type is not a contents line.
            if ln.size >= HEAD_SIZE * size:
                continue
            # The page number of a contents line is at its end or its start, or OCR reads it as the next line.
            end = re.search(r'[\s.…·]*(\d{1,4})\s*$', ln.text) or re.match(r'\s*(\d{1,4})[\s.…·]+(?=[^\W\d_])', ln.text)
            key = letters_of(ln.text[:end.start()] + ln.text[end.end():] if end else ln.text)
            number = int(end.group(1)) if end else None
            if number is None and k + 1 < len(lines) and PAGE_NUMBER.fullmatch(lines[k + 1].text.strip()):
                number = int(re.sub(r'\D', '', lines[k + 1].text))
            if _leader(ln.text) and len(key) >= 3:
                dotted.append((plain.get(key, set()) - {page.number}, number))
            steps = {n - number for n in shown.get(key, ()) if n != page.number} if number is not None and len(key) >= 3 else set()
            entries.append((key, number, steps, any(n > page.number for n in titles.get(key, ()))))
        # The printed page numbers differ from the pages of the PDF by one offset, so most entries agree on it.
        offsets = collections.Counter(s for _, _, steps, _ in entries for s in steps)
        offset = offsets.most_common(1)[0][0] if offsets else None
        agree = [(key, number) for key, number, steps, _ in entries if offset is not None and steps & {offset - 1, offset, offset + 1}]
        # Repeated notes, such as "Ten pat", also agree, but a contents has three or more titles in the order of their pages.
        numbers = [number for _, number in agree]
        if len({key for key, _ in agree}) < CONTENTS_OFFSET_LINES or numbers != sorted(numbers):
            agree = []
        agreed = {key for key, _ in agree}
        named = sum(1 for key, _, _, later in entries if later or key in agreed)
        # OCR can read the page numbers of the contents as lines of their own, and they do not count against the titles.
        words = [ln for ln in lines if not PAGE_NUMBER.fullmatch(ln.text.strip())]
        named_on[page.number] += named
        words_on[page.number] += len(words)
        rows = [ln.text.strip() for ln in words if ln.size < HEAD_SIZE * size]
        shape = shapes.setdefault(page.number, [0, 0, [], [], set(), 0, 0])
        shape[0] += len(rows)
        shape[1] += sum(bool(_leader(t)) for t in rows)
        # A year at the end of a line is no page number, and one scan can have two pages.
        numbered = [_end_number(t) for t in rows]
        shape[2] += [end[0] for end in numbered if end and end[0] <= 2 * last]
        shape[3] += [item for item in dotted if item[0]]
        shape[4] |= agreed
        shape[5] += sum(bool(end and CONTENTS_MARK.search(end[1])) for end in numbered)
        run = 0
        for t, end in zip(rows, numbered):
            run = 0 if end or _leader(t) else run + 1
            shape[6] = max(shape[6], run)
    # OCR can lose the page numbers after the dots, and long entries take two lines, so the shape of the lines counts too.
    shaped = {}
    for n, (rows, leaders, ends, known, agreed, marks, run) in shapes.items():
        # More lines than those of a long entry between two page numbers are prose.
        if ends != sorted(ends) or len(set(ends)) < 2 or run > CONTENTS_RUN:
            continue
        if leaders >= CONTENTS_LEADERS and 2 * leaders >= rows:
            # The rows of a table or a form can name words of other pages, but titles stand on the pages in their order.
            place, order = 0, 0
            for numbers, _ in known:
                later = [k for k in numbers if k >= place]
                if later:
                    place, order = min(later), order + 1
            steps = [{k - number for k in numbers} for numbers, number in known if number is not None]
            agree = max((sum(bool(s & {step - 1, step, step + 1}) for s in steps) for step in set().union(*steps)), default=0)
            # A few rows of a table can match by chance, so they need one page offset, but most rows of a contents are titles.
            shaped[n] = order >= 2 and 3 * order >= 2 * len(known) and (2 * order >= leaders or len(steps) < 2 or 2 * agree > len(steps))
        # The dates of a diary go up too, but without a mark before the number and only to the last day of a month.
        elif len(ends) >= CONTENTS_ENDS and 4 * len(ends) >= rows and (ends[-1] - ends[0] > MONTH_DAYS or marks >= CONTENTS_ENDS):
            shaped[n] = len(agreed) >= CONTENTS_OFFSET_LINES
    shaped.update((page.number, True) for page, lines, _ in pages if _number_column(lines, shown, page.number, last) or _dotted_entries(lines, shown, page.number))
    found = {n for n, named in named_on.items() if named >= CONTENTS_LINES and 2 * named >= words_on[n] - 1} | {n for n, sure in shaped.items() if sure}
    # A page of this shape beside a sure page of the contents is the rest of it.
    for n in sorted(shaped) + sorted(shaped, reverse=True):
        if n - 1 in found or n + 1 in found:
            found.add(n)
    return found


def _bold(ln):
    # A short line in bold type, also one that goes on in the next line, such as the first line of a long title.
    words = [w for w in ln.line.words if re.search(r'[^\W\d_]', w.text)]
    return ln.words <= HEAD_MAX_WORDS and bool(words) and all('b' in (w.style or '') for w in words)


def _title(text):
    # A title has three letters, or it is a chapter number, such as "4" or "IV".
    return len(re.findall(r'[^\W\d_]', text)) >= 3 or re.fullmatch(CHAPTER_NUMBER, text) is not None


def _unsure(group):
    # True when Tesseract has a low confidence in the words of a title, as it has in the marks of a drawing.
    words = [(w.conf, len(w.text)) for ln in group for w in ln.line.words if w.conf >= 0 and re.search(r'\w', w.text)]
    return bool(words) and sum(c * n for c, n in words) < UNSURE_TITLE * sum(n for _, n in words)


def _readable(text, vocabulary, unsure=False):
    # OCR reads a drawing or an ornament as a few loose letters and marks, which are text of the page but no title.
    if CONTENTS_DOTS.search(text) or BOOK_CODE.match(text.strip()):
        return False
    # Some PDF files give an accent as a character of its own.
    text = ''.join(c for c in unicodedata.normalize('NFC', text) if not unicodedata.combining(c))
    # The letters of a title can have spaces between them.
    text = SPACED_LETTERS.sub(lambda m: re.sub(r'\s', '', m.group(0)), text)
    words = re.findall(r'[^\W\d_]+', text)
    letters = sum(map(len, words))
    # Numbers and the usual marks of a sentence say nothing, so the date of a diary stays a title.
    marks = len(re.findall(r'[^\w\s.,:;!?…()\'"„“”‘’«»*&/–—•-]', text)) + len(re.findall(r'[–—-](?:\s*[–—-])+', text))
    if not unsure and not marks and text.lstrip(' \'"„“”‘’«»(*•–—-')[:1].isupper() and all(w.istitle() or w.islower() or w.isupper() for w in words):
        # A short title, such as "You" or "Mr. X", has a capital letter and no odd marks.
        return True

    def known(w):
        # The letter rules fit only the Latin and the Cyrillic script.
        if any(ord(c) > 0x24f and not (0x400 <= ord(c) <= 0x52f or 0x1e00 <= ord(c) <= 0x1eff) for c in w) or len(w) > 1 and w.isupper() and _roman(w):
            return True
        if TRIPLE.search(w):
            return False
        # A short word, such as "ir" or "to", counts only when the book has it many times.
        if len(w) > (2 if unsure else 1) and vocabulary.get(w.lower(), 0) >= KNOWN_WORD:
            return True
        # A title in a decorated type has a low confidence too, but it has a longer word.
        return len(w) >= (4 if unsure else 3) and bool(VOWEL.search(w) and VOWEL.sub('', w)) and (w[1:].islower() or w.isupper() or len(w) >= MIXED_WORD)
    return 2 * sum(len(w) for w in words if known(w)) >= letters + marks


def _listed_levels(book, listed, new, poems, open_entries):
    # The titles that only the contents show get the level of the other titles there, so that equal poems are on one level.
    lines, top, text, own = book.lines_by_page(), set(), set(), set()
    # Only the headings above the first text of a page start it, so a chapter title below the title of its part counts too.
    for b in book.blocks:
        if b.lines and b.kind == 'section_header' and b.lines[0][0] not in text:
            ids = [id(lines[n][i]) for n, i, *_ in b.lines]
            # A title below a heading that has its own page number in the contents, such as an author, is a part of it.
            if b.lines[0][0] not in own:
                top.add(id(b))
            if not new.intersection(ids) and any(i in listed and listed[i] not in open_entries for i in ids):
                own.add(b.lines[0][0])
        elif b.lines and b.kind != 'page_anchor':
            text.update(n for n, *_ in b.lines)
    heads = [(b, [id(lines[n][i]) for n, i, *_ in b.lines]) for b in book.blocks if b.kind == 'section_header' and b.lines]
    fresh = [b for b, ids in heads if new.intersection(ids)]
    named = [(b, next(listed[i] for i in ids if i in listed)) for b, ids in heads if not new.intersection(ids) and any(i in listed for i in ids)]
    known = collections.Counter(b.level for b, _ in named)
    starts = sum(id(b) in top for b in fresh)
    if sum(known.values()) >= LISTED_TITLES and known.most_common(1)[0][1] * 2 > sum(known.values()):
        level = known.most_common(1)[0][0]
    else:
        # The parts of a book stand in the contents without a page number, and the new titles are below them.
        parts = known[1] > 1 or any(b.level == 1 and k in open_entries for b, k in named)
        level = 1 if not parts and 2 * starts >= len(fresh) else 2
    # In prose, a title in the middle of a page is a section, so only titles that nearly all start a page are chapters.
    if not poems and starts < CHAPTER_STARTS * len(fresh):
        level = 2
    for b in fresh:
        b.level = level
    return len(fresh)


def _author_titles(book):
    # In a collection of articles, each title has its author above it in small capitals, and both lines are one entry of the contents.
    lines, pairs = book.lines_by_page(), []
    blocks = [b for b in book.blocks if b.kind != 'page_anchor']
    for a, b in zip(blocks, blocks[1:]):
        if a.kind != 'section_header' or b.kind != 'section_header' or not a.lines or not b.lines or a.lines[0][0] != b.lines[0][0]:
            continue
        name = ' '.join(lines[ln[0]][ln[1]].text for ln in a.lines).strip()
        if b.size >= AUTHOR_TITLE * a.size and AUTHOR_NAME.fullmatch(name) and name.isupper() and not CHAPTER_LABEL.fullmatch(name):
            pairs.append((a, b))
    # A section title above an author can look like an author too, so a line that has its own title below is no title.
    owners = {id(a) for a, _ in pairs}
    pairs = [(a, b) for a, b in pairs if id(b) not in owners]
    # The name of a section stands only above its first title, but an author stands above most titles.
    usual = median([b.size for _, b in pairs], 0)
    titles = sum(b.kind == 'section_header' and abs(b.size - usual) <= AUTHOR_SAME * usual for b in blocks)
    if len(pairs) < max(AUTHOR_TITLES, AUTHOR_SHARE * titles):
        return []
    gone = set()
    for a, b in pairs:
        a.lines, a.size = a.lines + b.lines, b.size
        gone.add(id(b))
    book.blocks = [b for b in book.blocks if id(b) not in gone]
    return [a for a, _ in pairs]


def _title_pages(book):
    # Before the first page of body text, a page with several display lines is a title page, so its lines are no chapters.
    lines = book.lines_by_page()
    heads, other, labels = collections.defaultdict(int), collections.defaultdict(int), set()
    # The imprint has many lines in small type, so only lines in the type of the body start the text of the book.
    scales = book.point_scales()
    heights = {(n, i): ln.box[3] * scales[n] for n, page_lines in lines.items() for i, ln in enumerate(page_lines)}
    texts = {(n, i): ln.text for n, page_lines in lines.items() for i, ln in enumerate(page_lines)}
    used = [(n, i) for b in book.blocks if b.kind != 'section_header' for n, i, *_ in b.lines]
    usual = median([heights[ref] for ref in used if ref in heights], 0)

    def small(b):
        # A line without a letter below the base line, such as "Part One", has a lower box than other lines in the same type.
        return max(heights.get(ref, usual) / (1 if DESCENDER.search(texts.get(ref, 'g')) else SHORT_BOX)
                   for ref in ((n, i) for n, i, *_ in b.lines)) < IMPRINT_SIZE * usual
    for b in book.blocks:
        if not b.lines:
            continue
        if b.kind == 'section_header':
            heads[b.lines[0][0]] += 1
            # A chapter label, such as "CHAPTER I", shows a chapter start, also on a short page.
            page_lines = lines.get(b.lines[0][0], [])
            text = page_lines[b.lines[0][1]].text if b.lines[0][1] < len(page_lines) else ''
            if CHAPTER_LABEL.fullmatch(text.strip()) or LABEL_FIRST.match(text):
                labels.add(b.lines[0][0])
        else:
            for ln in b.lines:
                other[ln[0]] += 1
    large = collections.Counter(ref[0] for ref in used if heights.get(ref, usual) >= IMPRINT_SIZE * usual)
    body = [n for n in sorted(other) if large[n] >= PAGE_BODY_LINES]
    if not body:
        return 0
    # A chapter label shows a short first page of a chapter, which stays; an author, a translator and a publisher can fill a title page.
    first = next(n for n in sorted(other) if other[n] >= PAGE_BODY_LINES)
    front = {n for n, k in heads.items() if n < first and n not in labels and (k >= 2 or other[n])}
    # One small heading above a full page can be a preface in small type, so it stays.
    imprint = {n for n, k in heads.items() if first <= n < body[0] and n not in labels and (k >= 2 or other[n] < PAGE_BODY_LINES)} | {
        n for n in heads if n < first and n not in labels}
    # The largest display line of the front pages, or the first of equal lines, is the book title, so the first file keeps a heading.
    early = [b for b in book.blocks if b.kind == 'section_header' and b.lines and b.lines[0][0] < body[0]]
    other_titles = any(b.kind == 'section_header' and b.lines and not small(b) for b in book.blocks)
    shown = [b for b in early if b.lines[0][0] in front and (not small(b) or not other_titles)]
    title = max(shown, key=lambda b: (b.size or 0, -b.lines[0][0]), default=None)
    changed = 0
    for b in book.blocks:
        # A bold line of the imprint is no chapter, also when it stands alone on its page.
        if b.kind == 'section_header' and b.lines and b is not title and (b.lines[0][0] in front or b.lines[0][0] in imprint and small(b)):
            b.kind, b.level, b.align = 'text', 0, 'center'
            changed += 1
    return changed


def _quoted_speakers(book):
    # An essay can quote a scene, and there the same name in capitals comes back on the page, but a title does not.
    lines, pages = book.lines_by_page(), collections.defaultdict(list)
    for b in book.blocks:
        if b.kind == 'section_header' and len(b.lines) == 1:
            text = lines[b.lines[0][0]][b.lines[0][1]].text.strip()
            if text.isupper() and not any(c.isdigit() for c in text) and len(text.split()) <= SPEAKER_WORDS and not CHAPTER_LABEL.fullmatch(text):
                pages[b.lines[0][0]].append((b, letters_of(text)))
    found = 0
    for heads in pages.values():
        # The name of the other speaker stands between the two, so a title that OCR read twice stays.
        names = [name for _, name in heads]
        again = [i for i, name in enumerate(names) if name in names[i + 2:] or name in names[:max(i - 1, 0)]]
        size = median([heads[i][0].size for i in again], 0)
        # A title above the scene or below it has words that do not come back.
        for b, _ in heads[again[0]:again[-1] + 1] if again else ():
            if size and abs(b.size - size) <= AUTHOR_SAME * size:
                b.kind, b.level, b.align, b.page_break, b.in_part = 'text', 0, 'center', False, False
                found += 1
    return found


def _repeated_heads(book, size):
    # A line that comes again and again, such as "Characters" below the title of each play or "Pause", is no chapter.
    lines, heads, texts, near = book.lines_by_page(), collections.defaultdict(list), collections.Counter(), None
    seen, titles = set(), set()
    for b in book.blocks:
        if b.kind == 'page_anchor' or not b.lines:
            continue
        number, words = b.lines[0][0], ' '.join(lines[n][i].text for n, i, *_ in b.lines)
        name = re.sub(r'[\W\d_]', '', words).lower()
        label = label_number(words, book.lang) or re.fullmatch(CHAPTER_NUMBER, words)
        if b.kind == 'section_header':
            if len(name) >= REPEAT_LETTERS and not label:
                heads[name].append((b, near == number, number not in seen))
            if near != number:
                titles.add(number)
            near = number
        else:
            if len(b.lines) == 1:
                texts[name] += b.kind == 'text'
            # A heading below a sentence does not belong to the title above it.
            if len(b.lines) > 1 or SENTENCE_END.search(words):
                near = None
        seen.update(n for n, *_ in b.lines)
    changed = 0
    for name, found in heads.items():
        below = sum(under for _, under, _ in found)
        # A real heading that comes in each chapter, such as "Introduction", has larger type than the text.
        small = median([b.size or 0 for b, _, _ in found]) < size
        under_titles = small and below >= REPEAT_HEADS and 10 * below >= 8 * len(found) and 2 * below >= len(titles)
        usual = texts[name] >= max(REPEAT_HEADS, 2 * len(found))
        for b, under, top in found:
            # A title at the top of a page can be the name of a person who speaks in the text.
            if under_titles and (under or not top) or usual and not top and (b.size or 0) < HEAD_SIZE * size:
                b.kind, b.level, b.align, b.page_break, b.in_part = 'text', 0, 'center', False, False
                changed += 1
    return changed


def _too_many(book, more):
    text = sum(any(ln.role == 'text' and ln.text.strip() for ln in page.lines) for page in book.pages)
    return more + sum(b.kind == 'section_header' and b.level == 1 for b in book.blocks) > HEAD_RATE * text


def _right_titles(pages, height, pitch, contents):
    # Gives {line id: ids of all lines of the title} for a book with its titles in capitals at the right edge.
    found, texts, end = {}, set(), None
    for page, lines, _ in pages:
        order = sorted(lines, key=lambda ln: ln.top)
        previous, end = end, order[-1] if order else end
        left, right = body_edges(order, height)
        if left is None or right is None or page.number in contents:
            continue

        def at_right(ln):
            return (ln.text.isupper() and TITLE_WORD.search(ln.text) and ln.words <= HEAD_MAX_WORDS and abs(right - ln.right) <= height
                    and ln.left - left >= RIGHT_TITLE_ROOM * height)
        for is_title, run in itertools.groupby(enumerate(order), lambda item: bool(at_right(item[1]))):
            run = list(run)
            first, last = run[0][0], run[-1][0]
            if not is_title or last + 1 == len(order) or order[last + 1].text.isupper():
                continue
            before, after = order[first - 1] if first else None, order[last + 1]
            # The name of an author stands close below a text and far above the next one, and a title is the other way round.
            above, below = order[first].top - before.top if first else None, after.top - order[last].top
            # A running head can stand at the right too, and the text of the page before goes on below it.
            if above is None and (after.text[:1].islower() or previous is not None and previous.width >= PROSE_FULL * (right - left) and re.search(r'[^\W\d_][,-]?$', previous.text)):
                continue
            clear = ((above is None or above >= max(RIGHT_TITLE_GAP * pitch, 1.1 * below) and below < RIGHT_TITLE_BELOW * pitch)
                     and 2 * after.width >= PROSE_FULL * (right - left))
            # In a book with such titles, one without a gap above it still comes after a sentence and before a paragraph.
            if not clear and not ((above is None or SENTENCE_END.search(before.text)) and (above is None or below < RIGHT_TITLE_BELOW * pitch) and after.text[:1] and not after.text[:1].islower() and after.left - left < INDENT_MAX * height):
                continue
            title = []
            for _, ln in run:
                # A part and its first chapter have an empty space between them, so each of them is a title.
                if title and (ln.top - title[-1].top >= RIGHT_TITLE_GAP * pitch or len(title) == CAPS_LINES):
                    title = []
                title.append(ln)
                found.setdefault(id(title[0].line), []).append(id(ln.line))
                if clear:
                    texts.add(letters_of(ln.text))
    return found if len(texts) >= RIGHT_TITLES else {}


def _caps_levels(book, caps, indented=False):
    # Titles in capitals of the body type are chapters when the book has no other ones, or when they start pages.
    lines, own, tops, others, seen, texts = book.lines_by_page(), [], set(), 0, set(), set()
    for b in book.blocks:
        if b.kind == 'section_header' and b.lines:
            number, i = b.lines[0][0], b.lines[0][1]
            if id(lines[number][i]) in caps:
                own.append(b)
                texts.add(letters_of(lines[number][i].text))
                if number not in seen:
                    tops.add(id(b))
            else:
                others += b.level == 1
        if b.kind != 'page_anchor':
            seen.update(n for n, *_ in b.lines)
    # A repeated line, such as the end of an act, is no chapter.
    chapters = len(own) >= CAPS_TITLES and (not indented and others < CAPS_TITLES and 2 * len(texts) > len(own) or 2 * len(tops) >= len(own))
    # Lines that start most pages, such as the heads of the pages, would move all chapters one level down later.
    chapters = chapters and not (indented and _too_many(book, len(own)))
    for b in own:
        b.level = 1 if chapters or not indented and len(own) < CAPS_TITLES and id(b) in tops else 2


def _even_levels(book):
    # OCR can misread a letter of a title or of its head, but the title has the type and the place of the other chapters.
    lines, scales, tops = book.lines_by_page(), book.point_scales(), {}
    for b in book.blocks:
        if b.kind == 'section_header' and b.lines and b.size:
            number, i = b.lines[0][0], b.lines[0][1]
            y = lines[number][i].box[1]
            if number not in tops and all(ln.box[1] >= y for ln in lines[number] if ln.role == 'text' and letters_of(ln.text)):
                tops[number] = b, y * scales[number], _capitals(lines[number][i].text)
    named = [found for found in tops.values() if found[0].level == 1]
    raised = []
    for b, y, capitals in tops.values():
        alike = [n for n, top, same in named if same == capitals and abs(n.size - b.size) <= EVEN_TYPE * b.size and abs(top - y) <= EVEN_PLACE * b.size]
        # The other titles of the book must mostly look so, because a part has the chapters below it at the same place.
        if b.level == 2 and not EVEN_NUMBER.match(lines[b.lines[0][0]][b.lines[0][1]].text) and len(alike) >= EVEN_TITLES and 2 * len(alike) > len(named):
            raised.append(b)
    # Too many chapters would move all chapters one level down later.
    if _too_many(book, len(raised)):
        return 0
    # Fewer titles are misread than right, so more such titles are subheadings that start a page.
    if len(raised) > len(named):
        return 0
    for b in raised:
        b.level = 1
    return len(raised)


def _raise_titles(book, sections):
    # Numbers that start again below titles of one type at the top of a page show that these titles are the chapters.
    lines, heads, text = book.lines_by_page(), [], set()
    for b in book.blocks:
        if b.kind == 'section_header' and b.lines:
            ln = lines[b.lines[0][0]][b.lines[0][1]]
            number = len(b.lines) == 1 and id(ln) in sections and re.fullmatch(CHAPTER_NUMBER, ln.text) is not None
            heads.append((b, _number_value(ln.text) if number else None, b.lines[0][0] not in text))
        # Only the first heading of a page is at its top.
        if b.kind != 'page_anchor':
            text.update(n for n, *_ in b.lines)
    labels = all(value is None for _, value, _ in heads)
    if labels:
        # The scenes of several short plays have labels in place of numbers.
        found = [label_number(lines[b.lines[0][0]][b.lines[0][1]].text, book.lang) for b, _, _ in heads]
        again = restarted_labels([label for label in found if label])
        heads = [(b, label[1] if label and label[0] in again else None, top) for (b, _, top), label in zip(heads, found)]
    rows = []
    for b, value, top in heads:
        if value is None:
            if top:
                rows.append((b, []))
        elif rows and b.level == 1:
            rows[-1][1].append(value)
    named = [title for title, values in rows if len(values) >= SECTION_ROW and values[0] <= PART_FIRST and values == sorted(values)]
    low = [b for b in named if b.level == 2]
    # A title of another type can be the head of a part, so the titles above the numbers must have one size.
    if labels and len(named) >= 2 and not low:
        # The titles are chapters already, and only their scenes go one level down.
        low = named[:1]
    elif len(low) < 2 or 2 * len(low) <= len(named) or max(b.size for b in low) - min(b.size for b in low) > TITLE_TYPE * low[0].size:
        return 0
    raised = {id(b) for b, value, top in heads if value is None and top and b.level == 2 and abs(b.size - low[0].size) <= TITLE_TYPE * low[0].size}
    # Too many chapters would move all chapters one level down later.
    if len(raised) + sum(b.level == 1 and value is None for b, value, _ in heads) > HEAD_RATE * len(text):
        return 0
    below, last, pages, found = False, 0, 0, []
    ends = [b.lines[0][0] for b, _, _ in heads[1:]] + [max(text)]
    for (b, value, top), end in zip(heads, ends):
        if id(b) in raised:
            b.level, below, last = 1, True, 0
        elif b.level == 1:
            # A number can have a title beside it, such as "V From a Diary" after IV, but "I came home" is a title.
            m = NUMBERED_TITLE.match(' '.join(lines[n][i].text for n, i, *_ in b.lines)) if value is None and last else None
            # OCR can lose one number before it.
            if m and last < _number_value(m[1]) <= last + 2:
                value = _number_value(m[1])
            if value is None:
                below, last = labels and any(b is title for title in named), 0
            elif below:
                last = value
                found.append(b)
                pages += end - b.lines[0][0]
    for b in found:
        # The sections of a few short texts start no page.
        b.level, b.in_part = 2, pages >= SECTION_PAGES * (max(text) - min(text) + 1)
    return len(raised)


def _number_value(text):
    text = re.sub(r'\W', '', text)
    return int(text) if text.isdigit() else _roman(text.upper()) or 0


def _section_levels(book, sections):
    # A row of numbers in a small part of a book with other chapters gives the sections of one chapter, which start no new page.
    lines = book.lines_by_page()
    tops = [(b, lines[b.lines[0][0]][b.lines[0][1]]) for b in book.blocks if b.kind == 'section_header' and b.level == 1 and b.lines]
    numbers = [len(b.lines) == 1 and id(ln) in sections and re.fullmatch(CHAPTER_NUMBER, ln.text) is not None for b, ln in tops]
    used = [ln[0] for b in book.blocks for ln in b.lines]
    if not any(numbers):
        return
    starts = [b.lines[0][0] for b, _ in tops] + [max(used)]
    rows, k = [], 0
    while k < len(tops):
        end = next((i for i in range(k, len(tops)) if numbers[i] != numbers[k]), len(tops))
        # Numbers with other titles between them are chapters with their own sections, and a row needs a title above it.
        if numbers[k] and k and end - k >= SECTION_ROW:
            rows.append((k, end))
        k = end
    small = numbers.count(False) >= SECTION_CHAPTERS and sum(starts[end] - starts[k] for k, end in rows) < SECTION_PAGES * (max(used) - min(used) + 1)
    # Numbers that start again below each title are the chapters of the parts, and they keep their page breaks.
    values = [[_number_value(ln.text) for _, ln in tops[k:end]] for k, end in rows]
    if len(rows) > 1 and all(row[0] < before[-1] and (row[0] <= PART_FIRST or len(rows) > PART_FIRST) for before, row in zip(values, values[1:])):
        if not small:
            # All numbers go below the titles, so that the contents have one level for them.
            for (b, _), number in zip(tops, numbers):
                b.level, b.in_part = (2, True) if number else (b.level, False)
            return
    if small:
        for k, end in rows:
            for b, _ in tops[k:end]:
                b.level = 2


def _levels(blocks, pages):
    # Chapters are rare, so headings on most pages, such as the dates of a diary, are subheadings below the largest titles.
    chapters = [b for b in blocks if b.kind == 'section_header' and b.level == 1]
    if len(chapters) <= HEAD_RATE * pages:
        return 0
    top = SUBHEAD_STEP * median([b.size for b in chapters])
    if not any(b.size >= top for b in chapters):
        # Titles of one size on most pages, such as the poems of a collection, all stay chapters.
        return 0
    demoted = 0
    for b in chapters:
        if b.size < top:
            b.level = 2
            demoted += 1
    return demoted


def _runs(blocks):
    # In titles without text between them, such as a part title and the first chapter, only the first title starts a file.
    run = []
    for b in blocks + [None]:
        if b is not None and b.kind == 'page_anchor':
            continue
        if b is not None and b.kind == 'section_header':
            run.append(b)
            continue
        if any(h.level == 1 for h in run):
            run[0].level = 1
            for h in run[1:]:
                h.page_break = False
        run = []


def _short_files(blocks, lines):
    # A title page or a part title with a few words shares the screen with the next title, which stays in the contents.
    letters, joined, named = None, 0, set()
    for b in blocks:
        texts = [lines[n][i].text for n, i, *_ in b.lines]
        if b.kind == 'section_header' and (b.level == 1 or b.in_part) and b.page_break:
            # A line with the same words as the next title is a line of a short printed contents, which keeps its own screen.
            if letters is not None and letters < MIN_FILE_LETTERS and letters_of(' '.join(texts)) not in named:
                b.page_break = False
                joined += 1
            else:
                letters, named = 0, set()
            continue
        if b.chapter:
            letters = 0
        if b.kind in ('picture', 'table', 'document_index'):
            # The printed contents of a short book has few letters, but the first chapter does not belong to its page.
            letters = MIN_FILE_LETTERS
        elif b.kind not in ('page_anchor', 'section_header'):
            letters = (letters or 0) + sum(c.isalpha() for text in texts for c in text)
            named.update(map(letters_of, texts))
    return joined


def _raised_start(text):
    # A capital after the mark shows the start of a note, so a body word such as "2nd" is no note.
    m = RAISED_START.match(text)
    return m is not None and text[m.end() - 1].isupper()


def _has_mark(lines, note):
    # A body word with the same mark after it, as in "caprice.1", shows that a line such as "3D model" is no note.
    mark = re.match(r'\d{1,3}|[*†‡§]', note).group(0)
    end = re.compile(r'[^\W\d_][.,;:!?…"\'“”’)\]]*' + re.escape(mark) + r'(?![\d])')
    raised = '^' * len(mark)
    # A mark after a number, as in "γ + 1.1", shows only by its raised place.
    return any(end.search(ln.text) or any(w.text.rstrip('.,;:!?)').endswith(mark) and (w.script or '').rstrip().endswith(raised)
                                          for w in getattr(ln.line, 'words', ())) for ln in lines)


def _lone_mark(order, k, pitch):
    # The mark in the body can be misread too, and then a wide gap shows the note; a list goes on with "ii".
    return order[k].text[1] == '.' and order[k].top - order[k - 1].top >= NOTE_GAP * pitch and not any(OTHER_MARK.match(o.text) for o in order[k + 1:] + order[k - 1:k])


def _repair_note_marks(pages, height, pitch):
    # OCR often reads the "1" of the first note as "i" or "l", and the mark in the body shows the right sign.
    count = 0
    for _, lines, _ in pages:
        order = sorted(lines, key=lambda ln: ln.top)
        # A page has only one note with this number, so an "i" beside a real "1" is a word.
        if any(re.match(r'1(?!\d)', o.text) and o.height < NOTE_LINE_SCALE * height for o in order):
            continue
        for k in range(1, len(order)):
            ln, words = order[k], getattr(order[k].line, 'words', ())
            if (MISREAD_ONE.match(ln.text) and words and words[0].text in ('i', 'l', 'i.', 'l.') and all(o.height < NOTE_LINE_SCALE * height for o in order[k:])
                    and ln.top - order[k - 1].top >= NOTE_STEP * pitch and (_has_mark(order[:k], '1') or _lone_mark(order, k, pitch))):
                words[0].text = '1' + words[0].text[1:]
                ln.text = '1' + ln.text[1:]
                ln.line.text = ln.line.text.replace(ln.line.text.strip(), ln.text, 1)
                count += 1
                break
    return count


def _numbered_note(order, height, pitch):
    # Gives the place of the first line of a note with a number and more lines in a type a little smaller than the body.
    k, starts = len(order) - 1, []

    def first():
        # A list or a table in small type has numbers too, so several notes need the mark of one of them in the body.
        sure = len(starts) > 1 and any(_has_mark(order[:starts[-1]], order[i].text) for i in starts)
        return starts[-1 if sure else 0] if starts else len(order)
    while k > 0 and order[k].height < NOTE_LINE_SCALE * height:
        gap, text = order[k].top - order[k - 1].top, order[k].text
        # The lines of the notes have no equal steps, so a line without a mark ends the search only after a full line step.
        if gap >= NOTE_FULL_STEP * pitch or gap >= NOTE_STEP * pitch and NOTE_START.match(text):
            # A quotation or a caption can start with "12 men", so a small letter after the number needs the mark in the body.
            small = text.lstrip('0123456789*†‡§ .)')[:1].islower()
            # Lines that all have almost the body step are text in small type, not notes with one uneven step.
            steps = [b.top - a.top for a, b in zip(order[k:], order[k + 1:])]
            uneven = not steps or min(steps) < NOTE_STEP * pitch
            if not (uneven and NOTE_START.match(text) and (not small or _has_mark(order[:k], text))):
                return first()
            # A page can have several notes, so a note close below another small line is not the first one.
            starts.append(k)
            if gap >= NOTE_GAP * pitch:
                return first()
        k -= 1
    return first()


def _far_inside(body, small, height):
    # Notes start near the left edge of the text or of their column, so small rows far inside need a mark in the body.
    edge = min(ln.left for ln in small) - NOTE_INDENT * height
    left = sum(ln.left < edge for ln in body)
    # Rows without any mark are a caption or an imprint more often than the rest of a note of the page before.
    if not left or left < FAR_LINES * len(body) and any(NOTE_START.match(ln.text) for ln in small):
        return False
    # A note with a sign such as an asterisk is a note also when OCR lost the small sign in the body.
    return not any(NOTE_START.match(ln.text) and (not ln.text[0].isdigit() or _has_mark(body, ln.text)) for ln in small)


def _stanza(body, small, height):
    # A quoted stanza at the page foot has no mark, and its lines start inside the text, but a note starts at the edge.
    if len(small) < 2 or any(NOTE_START.match(ln.text) or MISREAD_MARK.match(ln.text) for ln in small):
        return False
    left, right = (median([getattr(ln, side) for ln in body]) for side in ('left', 'right'))
    # One long verse line or the title at the right can come near the right edge.
    short = sum(right - ln.right >= STANZA_INSIDE * height for ln in small)
    return 2 * short > len(small) and all(ln.left - left >= STANZA_INSIDE * height for ln in small)


def _small_page(body, small):
    # A part of the book in smaller type, such as an afterword, has no larger text above its lines, so they are no notes.
    if len(body) < NOTE_SAME_LINES or len(small) < 2 or any(NOTE_START.match(ln.text) or MISREAD_MARK.match(ln.text) for ln in small):
        return False
    # Notes have a smaller line step than the text above them, also when the boxes of both are equal.
    steps = [median([b.top - a.top for a, b in zip(part, part[1:])], 0) for part in (body, small)]
    return (median([ln.height for ln in small]) >= NOTE_SAME_TYPE * median([ln.height for ln in body])
            and steps[1] >= NOTE_STEP * steps[0])


def _small_text(order, start):
    # An introduction can be in small type from its first line, so only smaller type with a note mark after a gap shows its notes.
    step = median([b.top - a.top for a, b in zip(order, order[1:])], 0)
    if (len(order) - start < NOTE_BODY_LINES or order[start].top - order[start - 1].top >= NOTE_GAP * step or NOTE_START.match(order[start].text)
            or max(ln.height for ln in order[:start]) * NOTE_SAME_TYPE > median([ln.height for ln in order[start:]])):
        return start
    return next((k for k in range(start + 1, len(order)) if order[k].top - order[k - 1].top >= NOTE_GAP * step
                 and median([ln.height for ln in order[k:]]) < NOTE_LINE_SCALE * median([ln.height for ln in order[:k]])
                 and (NOTE_START.match(order[k].text) or MISREAD_MARK.match(order[k].text))), len(order))


def _notes(lines, height, pitch, foot=None, cuts=frozenset()):
    # The footnotes are the small lines at the foot of the page, below a gap; returns the text lines and the note lines.
    order = sorted(lines, key=lambda ln: ln.top)
    # Notes under two columns come as a part of their own, so their numbers and their smaller type show them without a gap above.
    starts = sum(NOTE_START.match(ln.text) is not None for ln in order)
    if (foot is not None and order and order[0].top >= foot and NOTE_START.match(order[0].text) and 2 * starts >= len(order)
            and all(ln.height < NOTE_LINE_SCALE * height for ln in order)):
        return [], order
    # The foot of the page comes from the line places, because a text layer can give a footnote before the last body lines.
    notes_from, note = len(order), _numbered_note(order, height, pitch)
    for i in range(len(order) - 1, 0, -1):
        # The line height, not the word height, shows the smaller type, because short words without tall letters are low in any type.
        small = order[i].height < NOTE_TYPE_SCALE * height
        # A quote mark makes a note line higher, but the small line step of the notes keeps the line in them.
        close = notes_from == i + 1 and notes_from < len(order) and order[i].height < height and order[notes_from].top - order[i].top < NOTE_TYPE_SCALE * pitch
        # A note in a type a little smaller than the body starts with its number, so the number and the line height decide.
        numbered = (order[i].height < NOTE_LINE_SCALE * height and NOTE_START.match(order[i].text) is not None
                    and (i == len(order) - 1 or notes_from == i + 1 and order[notes_from].top - order[i].top < NOTE_STEP * pitch))
        # A raised mark makes the first note line as high as a body line, but the note lines follow it closely after a gap.
        raised = _raised_start(order[i].text) and order[i].top - order[i - 1].bottom > 0.5 * pitch and _has_mark(order[:i], order[i].text)
        # A note of one line can be the last line of the page.
        first = raised and (i == len(order) - 1 or notes_from == i + 1 and order[i].height <= height and order[notes_from].top - order[i].top < pitch)
        # Brackets can make the last note line as high as a body line, but it goes on in lower case below a note line.
        tail = (i == len(order) - 1 and order[i].height <= height and order[i - 1].height < NOTE_TYPE_SCALE * height
                and order[i].top - order[i - 1].top < pitch and order[i].text[:1].islower())
        if not (small or close or first or numbered or tail or i >= note):
            break
        notes_from = i
        if first:
            break
    if notes_from == len(order) - 1 and YEAR.fullmatch(order[-1].text):
        return lines, []
    if NOTE_BODY_LINES <= notes_from < len(order) - 1 and (_far_inside(order[:notes_from], order[notes_from:], height) or _stanza(order[:notes_from], order[notes_from:], height)):
        notes_from = len(order)
    if foot is not None and _small_page(order[:notes_from], order[notes_from:]):
        notes_from = len(order)
    if notes_from < min(NOTE_SAME_LINES, len(order)):
        notes_from = _small_text(order, notes_from)
    if notes_from < len(order) and order[notes_from].top - order[notes_from - 1].bottom > 0.5 * pitch:
        notes = set(map(id, order[notes_from:]))
        return [ln for ln in lines if id(ln) not in notes], order[notes_from:]
    if any(id(ln) in cuts for ln in lines):
        return [ln for ln in lines if id(ln) not in cuts], [ln for ln in order if id(ln) in cuts]
    return lines, []


def _cutting_notes(pages, scales, height, pitch):
    # A few marked lines below a gap are notes of any type size when the sentence above them goes on on the next page.
    cuts, parts = set(), [(page, sorted(lines, key=lambda ln: ln.top)) for page, lines, _ in pages if lines]
    for (page, order), (_, after) in zip(parts, parts[1:]):
        k = next((i for i in range(len(order) - 1, 0, -1) if order[i].top - order[i - 1].top >= NOTE_GAP * pitch), None)
        if (k is None or k < NOTE_BODY_LINES or len(order) - k > NOTE_CUT_LINES or not MISREAD_MARK.match(order[k].text)
                or order[k].top < NOTE_ZONE * page.height * scales[page.number] or not after[0].text[:1].islower()):
            continue
        last, right = order[k - 1], sorted(ln.right for ln in order[:k])[k // 2]
        text = ' '.join(ln.text for ln in order[k:])
        # Verse lines end at different places, and a quote that has its end mark is a quote.
        prose = 3 * sum(abs(ln.right - right) <= height for ln in order[:k]) >= 2 * k and abs(last.right - right) <= height
        quote = text[0] in QUOTES and any(c in QUOTES for c in text[1:])
        same = max(ln.size for ln in order[k:]) <= HEAD_SIZE * sorted(ln.size for ln in order[:k])[k // 2]
        if prose and same and not quote and not SCENE_END.search(last.text) and not last.text.endswith(';') and SENTENCE_END.search(text):
            cuts |= {id(ln) for ln in order[k:]}
    return cuts


def _list_items(lines):
    # A numbered line is a list item only in a run 1, 2, 3 of near lines, so a lone year stays text.
    found = [(k, int(m.group(1))) for k, ln in enumerate(lines) for m in [LIST_START.match(ln.text)] if m]
    items = set()
    for start, (k, n) in enumerate(found):
        if n != 1:
            continue
        run, want = [k], 2
        for k2, n2 in found[start + 1:]:
            # Only numbers in order make a list, so another number between them ends the run.
            if k2 - run[-1] > LIST_GAP or n2 != want:
                break
            run.append(k2)
            want += 1
        if len(run) >= 2:
            items.update(id(lines[i]) for i in run)
    return items


def render(book, title, log, outline=()):
    classify(book, log, outline)
    return html_document(title, write_html(book))


def _plain(text):
    return unicodedata.normalize('NFD', text) == text


def _marked_capital(word):
    # Only a mark above the letter rises above the stems, so a capital such as "Ş" or "Ç" does not count.
    parts = unicodedata.normalize('NFD', word[:1])
    return (word[:1].isupper() and word[1:].islower() and len(parts) > 1 and parts[0] in SAME_SHAPE
            and all(unicodedata.combining(c) == 230 for c in parts[1:]))


def _inner_capitals(book):
    # OCR reads a small "ž", "č" or "š" inside a sentence as a capital of the same shape, and only the height of the mark shows it.
    counts = collections.Counter(t for p in book.pages for ln in p.lines for t in re.findall(r'[^\W\d_]+', ln.text))
    found, sure = [], []
    for page in book.pages:
        # A line can have no word of small letters only, so the page gives the x-height.
        x = median([w.box[3] for ln in page.lines for w in ln.words if w.box and w.text.strip('.,;:!?…()«»„“”"').isalpha()
                     and set(w.text.strip('.,;:!?…()«»„“”"')) <= X_LETTERS], 0)
        for ln in page.lines:
            words = [w for w in ln.words if w.box and w.text]
            bare = [w.text.strip('.,;:!?…()«»„“”"') for w in words]
            tops = [w.box[1] for w, t in zip(words, bare) if t.isalpha() and t.islower() and _plain(t) and STEM_LETTERS & set(t)]
            # A text layer gives each word the box of its line, and then the boxes do not show the marks.
            if ln.role != 'text' or not tops or not x or any(w.conf < 0 for w in words) or len({w.box[1] for w in words}) == 1:
                continue
            top = median(tops, 0)
            for before, w in zip(words, words[1:]):
                m = INNER_WORD_RE.fullmatch(w.text)
                if not m or not _marked_capital(m.group(1)):
                    continue
                rise = (top - w.box[1]) / x
                # A capital after the end of a sentence is a real capital, so it shows how high the marks of this book rise.
                if re.search(r'[.!?…]["»”)]*$', before.text):
                    sure.append(rise)
                elif re.search(r'[^\W\d_,;]$|[,;]$', before.text):
                    found.append((ln, w, m, rise))
    # OCR can leave a mark out of the word box, and then a real capital does not rise either.
    if len(sure) < MARK_SAMPLES or median(sure, 0) < 2 * MARK_RISE:
        return 0
    fixed = 0
    for ln, w, m, rise in found:
        word = m.group(1)
        # A book can use a capital on purpose, as "Žmonių" for a people, and then the capital form is more frequent.
        low = word[0].lower() + word[1:]
        if counts[low] <= counts[word] or rise >= MARK_RISE:
            continue
        # The same word can stand earlier in the line, so the change goes to the match of this word.
        pattern = r'(?<![^\W\d_])' + re.escape(word) + r'(?![^\W\d_])'
        places = list(re.finditer(pattern, ln.text))
        n = len(re.findall(pattern, ' '.join(x.text for x in ln.words[:ln.words.index(w)])))
        # The line text and the words must stay the same, so a word without its place in the line stays.
        if n < len(places):
            ln.text = ln.text[:places[n].start()] + low + ln.text[places[n].end():]
            w.text = low + m.group(2)
            fixed += 1
    return fixed


def classify(book, log, outline=()):
    # Finds the logical blocks of the book: headings, paragraphs, verse, contents, footnotes, pictures and tables.
    book.blocks = []
    separators = mark_separators(book)
    _drop_book_style(book)
    _drop_small_bold(book)
    pieces = join_spaced_names(book)
    closed = space_after_marks(book)
    names = play_names(book)
    numbered = mark_numbered_heads(book)
    furniture = numbered + mark_sheet_marks(book) + mark_furniture(book, names) + mark_numbered_edges(book) + mark_head_leads(book)
    noise = mark_noise(book)
    furniture += mark_order_marks(book) + mark_misread_numbers(book) + mark_lone_sheet_marks(book)
    numbers = mark_chapter_numbers(book)
    titled = mark_title_numbers(book)
    sections, strays = mark_section_numbers(book)
    sections |= titled - strays
    ordinals, repaired = ordinal_labels(book)
    labels, label_names = numbered_labels(book)
    sections |= ordinals | labels
    capitals = _inner_capitals(book)
    captions = mark_captions(book)
    insets = mark_insets(book)
    pages, scales = _book_parts(book)
    every = [ln for _, lines, _ in pages for ln in lines]
    height, size, pitch = line_stats(every)
    marks = _repair_note_marks(pages, height, pitch)
    rules = _Rules(height, size, pitch, _vocabulary(every), sections, strays)
    rules.titled = numbered_titles(book)
    rules.spaced = _spaced_book(pages, rules)
    rules.speakers = _speakers(every) | names
    rules.speeches = speech_starts(book)
    parts = [WORD.match(b.text) for a, b in zip(every, every[1:]) if SPLIT_END.search(a.text)]
    rules.fragments = collections.Counter(m.group(0).lower() for m in parts if m)
    log.info(f'PDF OCR: own HTML: body line height {height:.1f} pt, word height {size:.1f} pt, line pitch {pitch:.1f} pt, '
             f'{furniture} running heads and page numbers, {noise} noise lines, {separators} separators, {captions} photo captions, {insets} insets, {numbers} chapter numbers, {pieces} names joined from pieces, {closed} spaces after marks, {capitals} small letters read as capitals, {marks} note marks repaired')
    head_pages = _head_pages(book)
    contents = _contents_pages(pages, size, head_pages)
    rules.right_titles = _right_titles(pages, height, pitch, contents)
    rules.cuts = _cutting_notes(pages, scales, height, pitch)
    body, widths = [], []
    for page, lines, _ in pages:
        if page.number not in contents:
            left, right = body_edges(lines, height)
            if left is not None and 2 * sum(rules.full(ln, right) for ln in lines) > len(lines):
                widths.append(right - left)
            # Only body lines make a list, so a footnote or a heading with a number does not complete a run.
            body += [ln for ln in _notes(lines, height, pitch, cuts=rules.cuts)[0] if not rules.heading(ln, left, right)]
    rules.prose_width = median(widths, 0)
    rules.poems = _poem_book(pages, scales, rules, contents)
    rules.runovers = rules.poems and _book_runovers(pages, rules.height)
    titles_of = model_contents.Titles().find(pages, contents, HEAD_SPACE * pitch)
    rules.listed, rules.open_entries, rules.long_entries = titles_of.lines, titles_of.open, titles_of.long
    starts = _lowered_starts(pages, scales, pitch)
    c = _Classifier(book, rules, head_pages, _list_items(body), scales, starts)
    c.labels = label_words(pages) | label_names
    for page, lines, pictures in pages:
        # The parts beside a part are the other columns, so a column is a part of the page width.
        columns = sum(1 for p, other, _ in pages if p is page and other and lines and other[0].top < lines[-1].bottom and lines[0].top < other[-1].bottom
                      and _span(other) >= COLUMN_SHARE * _span(lines))
        c.part(page, lines, pictures, page.number in contents, max(1, columns))
    c.w.close()
    c.w.page(None)
    # The word repair joins a word with a capital after its hyphen only where the hyphen was at a line end.
    book.line_splits = c.line_splits
    cut = _cut_titles(book, c)
    notes = _cut_notes(book, c)
    authors = _author_titles(book)
    titles = _title_pages(book)
    repeated = _quoted_speakers(book) + _repeated_heads(book, size)
    _caps_levels(book, c.caps_titles)
    # A sign or a telegram can stand at the indent, so these lines are chapters only when most of them start pages.
    _caps_levels(book, c.indented_titles, indented=True)
    even = _even_levels(book)
    nested = nested_labels(book)
    raised = _raise_titles(book, sections)
    _section_levels(book, sections)
    demoted = _levels(book.blocks, len({p[0].number for p in pages if p[1]}))
    listed = _listed_levels(book, rules.listed, c.new_titles, rules.poems, rules.open_entries)
    # The size and the contents see the author on one page and the title on another, so all articles get one level here.
    for b in authors:
        b.level = 1
    # A poem without a title has only its first words in the contents, so the reader finds it there, but it gets no heading.
    headed = {b.lines[0][0] for b in book.blocks if b.kind == 'section_header' and b.lines}
    book.toc_extra = [(page, text, not book_has_chapters(book)) for page, text in titles_of.first if page not in headed] if rules.poems else []
    if outline:
        first_words = book.toc_extra
        found, made, extra = model_outline.apply(book, outline)
        # A bookmark and the printed contents can name one place, and then the bookmark stays.
        named = {page for page, _, _ in book.toc_extra}
        book.toc_extra += [item for item in first_words if item[0] not in named]
        log.info(f'PDF OCR: own HTML: of {len(outline)} PDF bookmarks, {found} are headings, {made} made new headings and {extra} go only to the contents')
    _runs(book.blocks)
    short = _short_files(book.blocks, book.lines_by_page())
    numbered = repaired + number_order(book) + title_numbers(book) + label_order(book, c.labels)
    log.info(f'PDF OCR: own HTML: the printed contents show {listed} more titles and the first words of {len(titles_of.first)} texts')
    log.info(f'PDF OCR: own HTML: {even} titles get the level of the chapters like them, {titles} title page lines and {repeated} repeated lines are text, {demoted} frequent small headings are subheadings, {raised} titles above numbers are chapters, {nested} labels go below other labels, '
             f'{numbered} chapter numbers repaired by their order, {cut} titles joined to the rest of a split word, {short} titles share the screen of a short text')
    log.info(f'PDF OCR: own HTML: {c.heads} headings, {c.notes} footnote lines, {notes} notes joined across a page break, {c.joins} paragraphs joined across a page break, '
             f'{c.glued} words joined at a line end, {c.verses} verse pages, {c.starts} chapters without a title, {c.scenes} scene breaks, {c.gaps} other empty lines')


def book_has_chapters(book):
    return any(b.kind == 'section_header' and b.level == 1 for b in book.blocks)


def _cut_titles(book, classifier):
    # A heading that ends inside a word is the first line of a paragraph or of a longer title, so it joins the next block.
    lines, blocks, count, rules = book.lines_by_page(), [], 0, classifier.rules
    pages = {page.number: page for page in book.pages}

    def at(ref):
        return lines[ref[0]][ref[1]]

    def join(a, b):
        # In a title, only a word that the book has elsewhere is sure, because "Pre-" and "and post-war" are two words.
        a, b = at(a), at(b)
        m = SPLIT_END.search(a.text)
        capital = m and len(m.group(1)) > 1 and not PART_NUMBER.fullmatch(m.group(1)) and b.text[:1].isupper()
        how = 'glue' if rules.glue(a, b, known=True) else 'hyphen' if capital else 'space'
        classifier._split(a, b, how)
        return how

    def starts_sentence(ref):
        first = re.search(r'\w', at(ref).text)
        return bool(first) and (first.group(0).isupper() or first.group(0).isdigit())

    def large(a, b):
        a, b = (LineMeasures(pages[ref[0]], at(ref), classifier.scales[ref[0]]) for ref in (a, b))
        return min(a.size, b.size) >= HEAD_SIZE * rules.size and rules.one_title(a, b)
    for b in book.blocks:
        if b.kind == 'section_header':
            for a, line in zip(b.lines, b.lines[1:]):
                line[2] = join(a, line)
        head = blocks[-1] if blocks and blocks[-1].kind == 'section_header' and blocks[-1].lines else None
        if head is None or not b.lines or b.kind not in ('text', 'section_header') or not SPLIT_END.search(at(head.lines[-1]).text) or not at(b.lines[0]).text[:1].islower():
            blocks.append(b)
            continue
        count += 1
        if b.kind == 'section_header':
            head.level, head.size = min(head.level, b.level), max(head.size, b.size)
            head.lines += [[*b.lines[0][:2], join(head.lines[-1], b.lines[0]), b.anchor]] + b.lines[1:]
            continue
        size = next((k for k, ref in enumerate(b.lines) if not large(head.lines[-1], ref)), len(b.lines))
        words = ' '.join(at(ref).text for ref in head.lines + b.lines[:size])
        # The last line of a large title can fill the page as a line of text does, but a sentence end inside shows a paragraph.
        if size and len(words.split()) <= HEAD_MAX_WORDS and not re.search(r'[.!?…]\W*\s', words):
            anchor, b.anchor = b.anchor, None
            title, b.lines = b.lines[:size], b.lines[size:]
            for ref in title:
                head.lines.append([*ref[:2], join(head.lines[-1], ref), anchor if anchor is not None else ref[3]])
                anchor = None
            if b.lines:
                b.anchor, b.lines[0][2], b.lines[0][3] = b.lines[0][3], 'start', None
                blocks.append(b)
            continue
        # The lines before the sentence, such as a chapter number or the date in a diary, are still a title.
        k = next((k for k in range(len(head.lines) - 1, 0, -1) if starts_sentence(head.lines[k])), 0)
        cut = head.lines[k:]
        how = 'glue' if rules.glue(at(cut[-1]), at(b.lines[0])) else 'hyphen'
        b.lines, b.align = cut + [[*b.lines[0][:2], how, b.anchor]] + b.lines[1:], ''
        b.lines[0][2], b.anchor = 'start', None
        if k:
            head.lines = head.lines[:k]
        else:
            blocks.pop()
            b.anchor = head.anchor
            number, i = cut[0][:2]
            # A page that starts low starts a chapter without a title, as in the classifier.
            b.chapter = head.level == 1 and number in classifier.starts_at and not any(ln.role == 'text' and ln.text.strip() for ln in pages[number].lines[:i])
            classifier.starts += b.chapter
        blocks.append(b)
    book.blocks = blocks
    return count


def _cut_notes(book, classifier):
    # A long note goes on at the foot of the next page without a mark, and a reader has to get it as one note.
    lines, count, last, kept = book.lines_by_page(), 0, None, []
    firsts, seen = {}, set()
    notes = [b for b in book.blocks if b.kind == 'footnote' and b.lines]
    for b, after in zip(notes, [*notes[1:], None]):
        if b.lines[0][0] not in seen:
            seen.add(b.lines[0][0])
            firsts[id(b)] = after

    def at(ref):
        return lines[ref[0]][ref[1]]

    def number(b):
        m = NOTE_START.match(at(b.lines[0]).text.strip()) if b else None
        return int(m.group(1)) if m and m.group(1).isdigit() else None
    # With numbers that start again on each page, the block before a note 2 can be a note 1 without its mark.
    again = sum(number(b) == 1 for b in notes) > 1
    for b in book.blocks:
        if b.kind != 'footnote' or not b.lines:
            kept.append(b)
            continue
        a, b_line = at(last.lines[-1]) if last else None, at(b.lines[0])
        start = b_line.text.strip()
        goes_on = (id(b) in firsts and last is not None and last.lines[-1][0] == b.lines[0][0] - 1 and NOTE_START.match(at(last.lines[0]).text.strip())
                   and not NOTE_START.match(start) and not SENTENCE_END.search(a.text.strip()))
        own, after = (number(last), number(firsts[id(b)])) if goes_on else (None, None)
        if own is not None:
            # A line can hold two notes, and the last one of them goes on.
            own += len(_inner_cuts(last, lines, str(own)))
        # A gap of one number shows a note between them with a misread mark, such as "no" for "110".
        if goes_on and own is not None and after == own + 2:
            goes_on = False
        # A name can start the rest of a note, and then the number of the note after it shows that no note is between them.
        if goes_on and (start[:1].islower() or own is not None and after == own + 1 and not (own == 1 and again)):
            join = 'glue' if classifier.rules.glue(a, b_line) else 'hyphen' if SPLIT_END.search(a.text) else 'space'
            classifier._split(a, b_line, join)
            last.lines += [[*b.lines[0][:2], join, None]] + b.lines[1:]
            count += 1
            if b.anchor is not None:
                kept.append(book_model.Block('page_anchor', b.anchor))
            continue
        last = b
        kept.append(b)
    book.blocks = kept
    return count


def dash_mark(book):
    # The printed dash is as wide as the book measures it, because OCR reads both dashes as any of the three marks.
    widths, letters = [], []
    for page in book.pages:
        for ln in page.lines:
            if ln.role != 'text':
                continue
            for w in ln.words:
                if not w.box:
                    continue
                if w.text in DASHES:
                    widths.append(w.box[2])
                elif len(w.text) >= 4 and w.text.isalpha() and w.text.islower():
                    letters.append(w.box[2] / len(w.text))
    if len(widths) < DASH_SAMPLES or not letters:
        return None
    return '—' if median(widths) >= EM_DASH_WIDTH * median(letters) else '–'


def _span(lines):
    return max(ln.right for ln in lines) - min(ln.left for ln in lines)


def _book_parts(book):
    # A page of other type gets its own scale here, so the parts and the scales go together to the later steps.
    scales = book.point_scales()
    # Many pages of larger type raise the median, so the size of the book comes again after each scale change.
    for _ in range(3):
        every = [LineMeasures(page, ln, scales[page.number]) for page in book.pages for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        size, changed = line_stats(every)[1], False
        for page in book.pages:
            own = [ln.size for ln in every if ln.page is page and ln.words >= BODY_WORDS]
            ratio = size / median(own, size)
            # A page from another book, or a scan with a wrong resolution, has larger type, and its body lines are not headings.
            if len(own) >= PAGE_BODY_LINES and ratio < 1 / TYPE_CHANGE:
                scales[page.number] *= ratio
                changed = True
        if not changed:
            break
    pages = []
    for page in book.pages:
        scale = scales[page.number]
        lines = [LineMeasures(page, ln, scale) for ln in page.lines if ln.role == 'text' and ln.text.strip()]
        for a, b in zip(lines, lines[1:]):
            a.below = b.above = b.top - a.top
            a.next = b
        pages.append((page, lines, sorted(((p.box[1] * scale, p) for p in page.pictures), key=lambda item: item[0])))
    height = line_stats([ln for _, lines, _ in pages for ln in lines])[0]
    # The model has the lines of a page from top to bottom, so the lines of each column must come together again.
    return [part for page, lines, pictures in pages for part in page_parts(page, lines, pictures, height, scales[page.number])], scales


def _speakers(lines):
    # In a play, the names of a few persons stand alone on many lines, and each one starts a speech.
    named = collections.defaultdict(list)
    for before, ln in zip([None, *lines], lines):
        name = SPEAKER.fullmatch(ln.text.strip())
        if not name or ln.words > SPEAKER_WORDS or ln.text.strip()[0].islower():
            continue
        inside = before is not None and not SPEECH_END.search(before.text.rstrip())
        # A name with a full stop below an open line is the last word of a sentence.
        if not inside or ln.text.strip() == name.group(1):
            named[name.group(1)].append((ln, inside))
    named = [found for found in named.values() if len(found) >= SPEECHES]
    count, cut = sum(map(len, named)), sum(inside for found in named for _, inside in found)
    # The refrain of a song repeats too, but it stands inside the sentences.
    if len(named) < SPEAKERS or count < SPEECH_SHARE * len(lines) or cut > SPEECH_CUTS * count:
        return frozenset()
    return frozenset(id(ln.line) for found in named for ln, _ in found)


def _spaced_book(pages, rules):
    # Compares the paragraphs that follow the line before without a gap with the paragraphs after an empty line.
    indents = ends = apart = inside = ragged = 0
    for _, lines, _ in pages:
        left, right = body_edges(lines, rules.height)
        for a, b in zip(lines, lines[1:]):
            step = b.top - a.top
            short = right is not None and not rules.full(a, right)
            if 0 < step < PLAIN_STEP * rules.pitch:
                # A line that goes on in lower case is inside a paragraph, so it shows if the right edge is ragged.
                goes_on = b.text[:1].islower()
                inside += goes_on
                ragged += goes_on and short
                indented = rules.indented(b, left)
                indents += indented
                ends += short and not indented and not goes_on
            apart += SCENE_LINE * rules.pitch <= step <= SCENE_MAX * rules.pitch
    # With a ragged edge, a short line does not show the end of a paragraph.
    plain = indents + (ends if ragged <= RAGGED_BOOK * inside else 0)
    return plain < PLAIN_SHARE * (plain + apart)


def _lowered_starts(pages, scales, pitch):
    # Gives the pages whose text starts much lower than on most pages, with no picture above it.
    found = {}
    for page, lines, pictures in pages:
        if not lines or page.number in found:
            continue
        found[page.number] = None
        every = [ln for p, other, _ in pages if p is page for ln in other]
        full = page.height * scales[page.number]
        first = min(ln.top for ln in every)
        if sum(ln.words >= BODY_WORDS for ln in every) >= START_LINES and not any(top < first for top, _ in pictures):
            opens = min(every, key=lambda ln: ln.top).text.lstrip(QUOTES + '„–—- ')[:1]
            found[page.number] = first / full, pitch / full, not opens.islower()
    # The last page of a book with text is its colophon, not a chapter.
    found.pop(max(found, default=None), None)
    tops = [v[0] for v in found.values() if v]
    # When most texts take two pages, half of the pages are lowered, so the higher pages give the usual place.
    usual, middle = (sorted(tops)[len(tops) // 4], median(tops)) if tops else (0, 0)
    low = sorted((v[0], n, *v[1:]) for n, v in found.items() if v and v[0] - usual >= EVEN_LOWERED)
    starts = set()
    for top, n, step, _ in low:
        near = [opens for t, _, _, opens in low if abs(t - top) <= START_MATCH * step]
        # The scan can move all left pages down, and then many of them go on inside a sentence.
        if len(near) >= START_PAGES and (top - middle >= LOWERED_START or len(near) >= EVEN_STARTS and sum(near) >= EVEN_OPEN * len(near)):
            starts.add(n)
    return starts


def _head_pages(book):
    # Gives the pages of each head text, because a chapter title with the same text starts a chapter.
    head_pages = {}
    for page in book.pages:
        for ln in page.lines:
            # Only a head above the text names a chapter, because a footnote can repeat at the foot of near pages.
            if ln.role == 'running_head' and letters_of(ln.text) and not NOTE_START.match(ln.text) and ln.box[1] < page.height / 2:
                head_pages.setdefault(letters_of(ln.text), []).append(page.number)
    return head_pages


def _name_lists(lines, span, height):
    # Gives the lines of a list of names in capitals, such as the persons of a play: short lines with one left edge.
    def name(ln):
        return ln.text[:1].isupper() and ln.width <= NAMES_WIDTH * span

    def capitals(ln):
        word = WORD.match(ln.text)
        return bool(word) and len(word.group(0)) >= NAME_LETTERS and word.group(0).isupper()
    found, run = set(), []
    for ln in [*lines, None]:
        if ln is not None and name(ln) and (not run or run[-1].part is ln.part and ln.top > run[-1].top and abs(ln.left - run[0].left) <= SAME_LEFT * height):
            run.append(ln)
            continue
        if len(run) >= NAME_LINES and 2 * sum(map(capitals, run)) > len(run):
            found |= {id(x) for x in run}
        run = [ln] if ln is not None and name(ln) else []
    return found


class _Builder:
    # Puts the lines into the blocks of the book model in reading order; it decides the structure but writes no HTML.
    def __init__(self, book):
        self.book, self.blocks = book, book.blocks
        self.index = {id(ln): [page.number, i] for page in book.pages for i, ln in enumerate(page.lines)}
        self.pictures = {id(p): [page.number, i] for page in book.pages for i, p in enumerate(page.pictures)}
        self.para = None
        self.waiting = []
        self.pending = None
        # The rules ask for the paragraph length at each line, and a glue join drops the hyphen at the end of the line before.
        self.visible, self.hyphen_end = 0, False
        self.scene_next = self.gap_next = False

    def scene(self):
        self.scene_next = True

    def gap(self):
        self.gap_next = True

    def _take(self):
        number, self.pending = self.pending, None
        return number

    def page(self, number):
        if self.pending is not None:
            # A page without text keeps its anchor too, so that the page list can point to it.
            self.blocks.append(book_model.Block('page_anchor', self.pending))
        self.pending = number

    def text(self, line, kind='text', align='', join='space'):
        ref = self.index[id(line.line)]
        if self.para is None:
            self.para = book_model.Block(kind, self._take(), [ref + ['start', None]], align=align, scene=self.scene_next, gap=self.gap_next)
            self.scene_next = self.gap_next = False
            self.visible = 0
            join = 'start'
        else:
            self.para.lines.append(ref + [join, self._take()])
        # The long paragraph limit uses the length of the escaped text, as the writer gives it, so the count stays the same.
        text = html.escape(' '.join(w.text for w in line.line.words) if line.line.words else line.text)
        self.visible += len(text) - (join == 'glue' and self.hyphen_end)
        self.hyphen_end = text.endswith('-')

    def length(self):
        return self.visible if self.para else 0

    def lines(self):
        return len(self.para.lines) if self.para else 0

    def kind(self):
        return self.para.kind if self.para else None

    def close(self):
        if self.para is not None:
            self.blocks.append(self.para)
            self.para = None
        # Pictures and footnotes that a paragraph cut wait for its end, so that they stand between paragraphs.
        self.blocks.extend(self.waiting)
        self.waiting = []

    def heading(self, lines, level):
        self.close()
        block = book_model.Block('section_header', self._take(), [self.index[id(ln.line)] + ['space', None] for ln in lines], level=level)
        block.size = max(ln.size for ln in lines)
        self.blocks.append(block)

    def after_chapter(self, number):
        # True when the last block is a chapter title on this page, so that nothing stands between it and the next title.
        last = self.blocks[-1] if self.blocks and self.para is None and not self.waiting else None
        return last is not None and last.kind == 'section_header' and last.level == 1 and last.lines[0][0] == number

    def picture(self, p, wait):
        block = book_model.Block('table' if p.kind == 'table' and p.rows else 'picture', picture=self.pictures[id(p)])
        self._add(block, wait)

    def footnote(self, lines, joins, wait):
        self._add(book_model.Block('footnote', lines=[self.index[id(ln.line)] + [j, None] for ln, j in zip(lines, joins)]), wait)

    def inset(self, lines, joins):
        self._add(book_model.Block('inset', lines=[self.index[id(ln)] + [j, None] for ln, j in zip(lines, joins)]), wait=True)

    def _add(self, block, wait):
        if wait and self.para is not None:
            self.waiting.append(block)
        else:
            self.close()
            block.anchor = self._take()
            self.blocks.append(block)


class _Classifier:
    # Goes through the parts of the pages in reading order, and gives each line to a heading, a paragraph, verse, a list or a footnote.
    def __init__(self, book, rules, head_pages, items, scales, starts=frozenset()):
        self.w, self.scales, self.starts_at = _Builder(book), scales, starts
        self.rules, self.head_pages, self.items = rules, head_pages, items
        self.heads = self.notes = self.joins = self.glued = self.verses = self.starts = self.scenes = self.gaps = 0
        # The last line with a drop cap, because the lines beside the cap stand below its top.
        self.cap = None
        self.line_splits = set()
        self.labels = frozenset()
        # The ids of the first lines of the titles that no other rule finds.
        self.new_titles = set()
        # The ids of the lines in capitals of the body type that stand alone as titles.
        self.caps_titles, self.indented_titles = set(), set()
        # The names of the lists on this part of the page and on the part before it.
        self.names, self.names_before, self.part_page = set(), set(), None
        self.insets = []
        self.last, self.last_verse, self.item_left, self.shown = None, False, None, None
        self.verse_width = 0

    def part(self, page, lines, pictures, contents, columns=1):
        rules, w = self.rules, self.w
        self.page, self.pictures, self.pic = page, pictures, 0
        self.left, self.right = body_edges(lines, rules.height)
        self.side = _side_edges(lines, pictures, self.scales[page.number], rules.height, rules.pitch)
        self.wrapped = _wrapped(lines, pictures, self.scales[page.number])
        body = [ln for ln in lines if ln.words >= BODY_WORDS]
        # The poem and name rules need the real width, because the lines of a poem on a square page would look wide.
        full = page.width * self.scales[page.number] / columns
        self.span = min(full, PAGE_SHAPE * page.height * self.scales[page.number])
        # Short verse lines can share one right edge too, but they cover only a narrow part of the page or of its column.
        wide = self.left is not None and self.right - self.left >= PROSE_FULL * self.span
        self.prose = wide and sum(rules.full(ln, self.right) for ln in body) >= PROSE_FULL * len(body)
        # A page with columns comes as several parts, and only its first part starts the page or a chapter.
        self.first_part = page is not self.shown
        if page is not self.shown:
            w.page(page.number)
            self.shown = page
            self.insets = sorted(w.book.insets.get(page.number, ()), key=lambda group: group[0].box[1])
        if contents:
            self._contents(lines)
            self._insets_before()
            return
        self.text_lines, note_lines = _notes(lines, rules.height, rules.pitch, NOTE_ZONE * page.height * self.scales[page.number], rules.cuts)
        self.names_before = self.names if self.part_page in (page.number, page.number - 1) else set()
        self.names, self.small, self.part_page = _name_lists(lines, full, rules.height), set(), page.number
        # Below a page of prose, a list of names in small type is more likely the notes that lost their marks.
        cast = bool(note_lines) and id(note_lines[0]) in self.names and sum(rules.full(ln, self.right) for ln in self.text_lines) < CAPS_PROSE
        if note_lines and (id(note_lines[0].line) in rules.speakers or cast):
            # A speech, a stage direction or a list of names in small type at the foot is no note.
            k = next((i for i, ln in enumerate(note_lines) if NOTE_START.match(ln.text)), len(note_lines))
            # The small lines of an imprint are no titles either.
            self.small = {id(ln) for ln in note_lines[:k]} if cast else set()
            self.text_lines, note_lines = self.text_lines + note_lines[:k], note_lines[k:]
        self.picture_labels = _picture_labels(page, lines, pictures, rules, self.scales[page.number])
        # The year at the right edge below a text does not show if the text is verse.
        poem = [ln for ln in self.text_lines if not YEAR.fullmatch(ln.text)]
        self.centered = _centered(poem, self.left, rules.height)
        self.ragged = self._ragged(self.text_lines)
        rest = [ln for ln in poem if not rules.heading(ln, self.left, self.right)]
        self.verse = _verse(rest, self.left, rules.height) or _free_verse(rest, rules.height, full, self.verse_width if self.last_verse else 0, rules.poems)
        self.over, long_lines = _runovers(rest, rules.height, rules.runovers) if rules.poems else (set(), False)
        self.verse = self.verse or long_lines
        self.verse_width = max(ln.right for ln in rest) - min(ln.left for ln in rest) if self.verse else 0
        self.poem = set()
        between, left, right = _prose_between(rest, rules) if self.verse and not rules.poems else (set(), None, None)
        if between:
            # The page is prose with poems, so its paragraphs get their joins, and all other lines stay verse.
            self.verse, self.left, self.right = False, left, right
            self.poem = {id(ln) for ln in rest if id(ln) not in between}
        if not (self.verse or self.centered or between):
            # The text beside a picture has a far left edge and ragged ends too.
            deep = _deep_poems(self.text_lines, self.left, self.right, rules) - set(self.side) - self.wrapped
            set_off = _set_off_poems(self.text_lines, self.left, self.right, rules) - set(self.side) - self.wrapped if self.prose else set()
            self.poem = _poem_parts(self.text_lines, self.left, self.right, rules) | deep | set_off
        self.stanzas = _indent_stanzas([ln for ln in rest if self.verse or id(ln) in self.poem], rules.height)
        # A page with empty lines between all paragraphs uses them as layout, so a one-line scene break needs the only such gap.
        self.line_gaps = sum(SCENE_LINE * rules.pitch <= b.top - a.top <= SCENE_MAX * rules.pitch for a, b in zip(self.text_lines, self.text_lines[1:]))
        if self.verse:
            self.names = set()
        self.verses += self.verse
        self.group = []
        self.caps_next = set()
        # 1 for a group of large title lines, 2 for a group of bold lines in the body type.
        self.group_level = 1
        # True while the group starts with a chapter label at the top of the page.
        self.label_group = False
        # True after an ornament at the top of the page, so that the text below it can start a chapter.
        self.mark_first = False
        for ln in self.text_lines:
            # An inset beside a title or the first line below it waits, so that the title stays with its text.
            if not self.group and w.para is not None:
                self._insets_before(ln)
            skip = self._pictures_before(ln)
            self.after_picture = skip > 0
            if self._heading(ln):
                continue
            self._flush()
            # A lowered start without a title starts a chapter, but a sentence that goes on from the page before does not.
            start = (self.first_part and (ln is self.text_lines[0] or self.mark_first) and page.number in self.starts_at and not self.verse and id(ln.line) not in rules.speakers and not ln.text[:1].islower()
                     and not self._sentence_goes_on() and not self._after_title())
            self.mark_first = False
            if start:
                w.close()
                self.last = None
            self._body(ln, skip)
            self._insets_before(ln)
            # A chapter can start with a short poem before its text.
            if start and w.kind() in ('text', 'verse'):
                w.para.chapter = True
                self.starts += 1
        self._flush()
        while self.pic < len(pictures):
            w.picture(pictures[self.pic][1], wait=self.last is not None)
            self.pic += 1
        self._insets_before()
        self._footnotes(note_lines)
        # The edges of the page decide whether its last line goes on, so they stay with that line.
        if self.last is not None and lines and self.last.part is lines[0].part:
            self.last.edges = (self.left, self.right)

    def _sentence_goes_on(self):
        # A sentence that fills the last line and has no end goes on, so the lower text of the next page starts no chapter.
        last = self.last
        # Only a paragraph of prose goes on, and a verse line, such as an epigraph, can reach the right edge.
        if last is None or self.w.kind() != 'text':
            return False
        edges = getattr(last, 'edges', None)
        return bool(SPLIT_END.search(last.text)) or (not SENTENCE_END.search(last.text) and edges is not None and self.rules.full(last, edges[1]))

    def _after_title(self):
        # A title before the lowered text starts its chapter already, so a second break would leave a file with only the title.
        if self.w.para is not None:
            return False
        last = next((b for b in reversed(self.w.blocks) if b.kind not in ('page_anchor', 'picture', 'table', 'footnote', 'inset')), None)
        return last is not None and last.kind == 'section_header'

    def _contents(self, lines):
        # The lines of a printed table of contents stay lines, and its titles are not chapters.
        before = None
        for ln in lines:
            # OCR reads the title and its page number at the other edge as two lines of one row.
            row = (before is not None and bool(PAGE_NUMBER.fullmatch(before.text.strip())) != bool(PAGE_NUMBER.fullmatch(ln.text.strip())) and ln.left >= before.right
                   and min(before.bottom, ln.bottom) - max(before.top, ln.top) >= ROW_SHARE * min(before.height, ln.height))
            split = before is not None and bool(SPLIT_END.search(before.text)) and ln.text[:1].islower()
            if not row and not split:
                self.w.close()
            join = 'space' if not split else 'glue' if self.rules.glue(before, ln) else 'hyphen'
            self.w.text(ln, 'document_index', join=join)
            before = None if row else ln
        self.w.close()
        for _, p in self.pictures:
            self.w.picture(p, wait=False)
        self.last = None

    def _insets_before(self, ln=None):
        # The insets above the line, or all the others at the end of the page, wait for the end of the paragraph.
        while self.insets and (ln is None or self.insets[0][0].box[1] <= ln.line.box[1]):
            group, joins = self.insets.pop(0), ['start']
            for a, b in zip(group, group[1:]):
                joins.append('glue' if self.rules.glue(a, b) else 'hyphen' if SPLIT_END.search(a.text) else 'space')
            self.w.inset(group, joins)

    def _pictures_before(self, ln):
        # The height of the pictures above the line is not a paragraph gap, so the paragraph rules get it apart.
        skip, pictures = 0.0, self.pictures
        if self.pic < len(pictures) and pictures[self.pic][0] <= ln.top:
            # A title above the picture comes before it.
            self._flush()
        start = self.pic
        while self.pic < len(pictures) and pictures[self.pic][0] <= ln.top:
            skip += pictures[self.pic][1].box[3] * self.scales[self.page.number]
            self.pic += 1
        # The gap of a picture is not a paragraph break, so a paragraph goes on around the picture.
        wait = self.pic > start and self.last is not None and self._goes_on(self.last, ln, skip)
        for k in range(start, self.pic):
            self.w.picture(pictures[k][1], wait=wait)
        return skip

    def _heading(self, ln):
        if id(ln) in self.small:
            return False
        rules, group, text_lines, left, right = self.rules, self.group, self.text_lines, self.left, self.right
        size, pitch = rules.size, rules.pitch
        if BOOK_CODE.match(ln.text.strip()):
            return False
        below = ln.next
        # A large number close above its title goes into one heading with it, so only the other numbers stand alone.
        titled = (below is not None and below.top - ln.bottom < pitch and below.size >= HEAD_SIZE * size and below.words <= HEAD_MAX_WORDS
                  and rules.one_title(ln, below) and not rules.full(below, right))
        # A chapter number and the title below it can both stand at the right edge, and they are one heading.
        if id(ln.line) in rules.right_titles and id(ln.line) not in rules.sections and id(ln) not in self.caps_next:
            self._flush()
            self.group_level = 2
            self.caps_titles.add(id(ln.line))
            more = set(rules.right_titles[id(ln.line)][1:])
            self.caps_next = {id(x) for x in text_lines if id(x.line) in more}
            return self._join_group(ln)
        if id(ln.line) in rules.titled and ln.size < HEAD_SIZE * size and id(ln.line) not in rules.listed:
            # Many short texts have such a title in the type of the text, but a title in large type can start a chapter.
            self._flush()
            self.group_level = 2
            more = set(rules.titled[id(ln.line)])
            self.caps_next = {id(x) for x in text_lines if id(x.line) in more}
            return self._join_group(ln)
        if id(ln.line) in rules.sections and not titled:
            # A chapter number starts a heading, also right below the title of a part, and the title after it joins.
            self._flush()
            self.group_level, self.label_group = 1, True
            self._join_group(ln)
            # A long title in capitals can fill the line, and the number above it shows that it is a title.
            whole = below is not None and not re.search(r'[,;:]$', below.text.strip())
            # A list of names can go on in the next line, but the line after a salutation is text.
            goes_on = below is not None and below.text.rstrip().endswith(',') and below.next is not None and _capitals(below.next.text) and rules.one_title(below.next, below)
            # In a play, a name alone below the number of a scene starts the first speech, but a list of names is the title.
            speech = below is not None and (id(below.line) in rules.speakers or id(below.line) in rules.speeches) and re.fullmatch(r'[^.,:]+[.:]?\W*', below.text) is not None
            caps = rules.caps_title(below, None) if whole else None
            more = set(rules.right_titles.get(id(below.line), ())) if below is not None else set()
            title = [x for x in text_lines if id(x.line) in more] or list(caps or [below] if below is not None else [])
            # A title in large type has more space between its lines than the text has.
            while (title and not more and len(title) < CAPS_LINES and (after := title[-1].next) is not None and id(after.line) not in rules.titled and _capitals(title[-1].text)
                   and _capitals(after.text) and rules.one_title(after, title[-1]) and 0 < after.top - title[-1].top < TITLE_STEP * title[-1].height):
                title.append(after)
            # The first words of a chapter can be in small capitals, and then the next line goes on at the left edge in small letters.
            after = title[-1].next if title else None
            runs_on = after is not None and left is not None and after.left - left < INDENT_MIN * rules.height and after.text[:1].islower()
            # A telegram, a salutation or a speech starts with capitals too, but the text goes on right below them in the same type.
            apart = bool(title) and (title[-1].below is None or title[-1].below >= HEAD_SPACE * pitch or max(x.size for x in title) <= SMALL_TITLE * size and not runs_on or all(rules.align(x, left, right) == 'center' for x in title))
            if below is not None and below.top - ln.bottom < LABEL_GAP * pitch and (
                    caps or more or id(below.line) in rules.listed or (whole or goes_on) and apart and not speech and _capitals(below.text) or below.size >= HEAD_SIZE * size and rules.heading(below, left, right)):
                self.caps_next = {id(x) for x in title}
            else:
                self._flush()
            return True
        # The next line of a title has a small gap and a similar size, but a full body line after a title is text.
        title_line = (group and rules.one_title(group[-1], ln) and ln.top - group[-1].bottom < pitch
                      and ln.size >= HEAD_SIZE * size and ln.words <= HEAD_MAX_WORDS and not rules.full(ln, right))
        # A bold title of the body size goes on in the next bold line when that line starts in lower case.
        title_line = title_line or bool(group) and (
            _bold(group[-1]) and _bold(ln) and ln.text[:1].islower() and len(group) < CAPS_LINES and not rules.full(ln, right)
            and not BLOCK_ITEM.match(ln.text) and not re.search(r'[.:;]$', ln.text)
            and (ln.words > 1 or SECTION_NUMBER.match(group[0].text)) and not SENTENCE_END.search(group[-1].text)
            and group[-1].part is ln.part and ln.top - group[-1].top <= PLAIN_STEP * pitch)
        # The words of a title can stand one below the other on a page of their own.
        title_line = title_line or bool(group) and len(text_lines) <= TITLE_PAGE_LINES and ln.top - group[-1].bottom < pitch and all(
            _bold(x) and x.text.isupper() for x in text_lines)
        # The name of a part in capitals above its first chapter number is a title in any type size.
        if (ln is text_lines[0] and not group and below is not None and id(below.line) in rules.sections and rules.caps_title(ln, right)
                and rules.align(ln, left, right) == 'center' and ln.text.strip()[0] not in DASHES):
            self.group_level = 1
            self._join_group(ln)
            self._flush()
            return True
        # A chapter label at the top of a page goes into one heading with the title after it, but a page number before text stays.
        if (ln is text_lines[0] and not group and ln.words <= 3 and (CHAPTER_LABEL.fullmatch(ln.text.strip()) or label_word(ln.text) in self.labels)
                and len(text_lines) > 1
                and text_lines[1].top - ln.bottom < LABEL_GAP * pitch
                and (text_lines[1].size >= HEAD_SIZE * size or rules.heading(text_lines[1], left, right) or _bold(text_lines[1])
                     or rules.caps_title(text_lines[1], right))):
            self.group_level, self.label_group = 1, True
            return self._join_group(ln)
        if self.label_group and len(group) == 1 and ln is text_lines[1]:
            # The title that made the label a label joins it, also when no other heading rule takes it.
            return self._join_group(ln)
        # A title in small capitals has the text of the running head of the next pages, but the end of a paragraph does not.
        page = self.page.number
        named = ln.words <= HEAD_MAX_WORDS and _title(ln.text) and not ln.text.rstrip().endswith('.') and (
            self.last is None or bool(SENTENCE_END.search(self.last.text))) and any(
            page < n <= page + REPEAT_SPAN for n in self.head_pages.get(letters_of(ln.text), ()))
        listed = rules.listed.get(id(ln.line))
        if listed is not None and id(ln) not in self.picture_labels:
            before = rules.listed.get(id(group[-1].line)) if group else None
            # A chapter label and the second line of a long title join as in other titles, but two titles of the contents stay apart.
            joins = group and (before == listed or id(ln) in self.caps_next
                               or title_line and (before is None or ln.text[:1].islower() or listed == before + 1 and before in rules.long_entries))
            if not joins:
                self._flush()
                # A title that only the contents show gets its level after all pages, from the other titles.
                new = not named and not rules.heading(ln, left, right) and not rules.caps_title(ln, right)
                self.group_level = 1 if named or ln.size >= HEAD_SIZE * size and not new else 2
                if new:
                    self.new_titles.add(id(ln.line))
            return self._join_group(ln)
        if self.verse and group and id(group[-1].line) in rules.listed:
            self._flush()
            if id(ln.line) not in rules.sections:
                # The contents give the whole title, so the next line on a page of verse is a dedication or the first verse line.
                return False
        if id(ln) in self.caps_next:
            return self._join_group(ln)
        # The text of a chapter label or of a running head shows a title in any type size.
        if id(ln) in self.picture_labels and not (
                named or CHAPTER_LABEL.fullmatch(ln.text.strip()) or LABEL_FIRST.match(ln.text) or label_word(ln.text) in self.labels):
            return False
        caps = None if named or title_line or ln.size >= HEAD_SIZE * size else rules.caps_title(ln, right)
        if caps and len(caps) > 1:
            # The lines of a title in capitals have small gaps between them, so the gap rule sees only the first line.
            self._flush()
            self.group_level = 2
            if self._alone_title(ln, caps[-1]):
                self.caps_titles.add(id(ln.line))
            self.caps_next = {id(x) for x in caps[1:]}
            return self._join_group(ln)
        if not named and not title_line and ln.size < HEAD_SIZE * size and rules.heading(ln, left, right) and _title(ln.text):
            # A bold line in the body type between gaps is a subheading, which goes into the contents below its chapter.
            if not (group and self.group_level == 2 and ln.top - group[-1].bottom < pitch):
                self._flush()
            self.group_level = 2
            return self._join_group(ln)
        if title_line or named or rules.heading(ln, left, right):
            # Lines of one title follow each other closely and have the same size, but a chapter title below a bold line starts its own heading.
            if not (group and (self.group_level == 1 or title_line and ln.capital < HEAD_SIZE * size) and rules.one_title(group[-1], ln) and ln.top - group[-1].bottom < pitch):
                self._flush()
                self.group_level = 1
            return self._join_group(ln)
        # One line in capitals needs the middle or two empty lines, and prose below it, because an imprint and a sign have such lines too.
        middle = rules.align(ln, left, right) == 'center'
        if caps and _roman(ln.text.strip(' .')) is None and (middle or self._indented_title(ln)) and self._alone_title(ln):
            self._flush()
            self.group_level = 2
            (self.caps_titles if middle else self.indented_titles).add(id(ln.line))
            return self._join_group(ln)
        return False

    def _indented_title(self, ln):
        # Some books start their titles where the paragraphs start, but three or more such lines are an address.
        runs = [list(run) for capitals, run in itertools.groupby(self.text_lines, lambda x: x.text.isupper() and len(letters_of(x.text)) > 2) if capitals]
        return (self.rules.indented(ln, self.left) and all(gap is None or gap >= CAPS_APART * self.rules.pitch for gap in (ln.above, ln.below))
                and not any(ln in run and len(run) > 2 for run in runs))

    def _alone_title(self, ln, last=None):
        lines, rules, right = self.text_lines, self.rules, self.right
        k, end = lines.index(ln), lines.index(last or ln)
        # A script without capital letters has no titles in capitals, and a name below a picture is its caption.
        if self.verse or not ln.text.isupper() or not TITLE_WORD.search(ln.text) or lines[end].text.rstrip()[-1:] in ',;:' or self.after_picture or end + 1 == len(lines):
            return False
        # A sign or an inscription stands inside a sentence of the prose.
        if lines[end + 1].text[:1].islower() and not rules.indented(lines[end + 1], self.left) or k and lines[k - 1].text.rstrip()[-1:] in ',;:-–—':
            return False
        return sum(rules.full(x, right) for x in lines) >= CAPS_PROSE and any(rules.full(x, right) for x in lines[end + 1:])

    def _join_group(self, ln):
        self.group.append(ln)
        self.last = None
        return True

    def _flush(self):
        # A title in two or more lines is one heading, so its lines wait in a group until the next line of another kind.
        group, w = self.group, self.w
        if not group:
            return
        title = ' '.join(ln.text for ln in group)
        if not any(id(ln.line) in known for known in (self.rules.sections, self.rules.listed, self.rules.titled) for ln in group) and not (
                _title(title) and (re.fullmatch(CHAPTER_NUMBER, title) or _readable(title, self.rules.vocabulary, _unsure(group)))):
            # A large mark of a picture, such as "*" or "Nd", is text, not a heading.
            for ln in group:
                w.close()
                w.text(ln, 'text', self.rules.align(ln, self.left, self.right))
            w.close()
            self.mark_first = group[0] is self.text_lines[0]
        else:
            # A large title right after a chapter title on the same page is its subtitle, but a chapter label always starts a chapter.
            subtitle = self.group_level == 2 or w.after_chapter(self.page.number)
            w.heading(group, 2 if subtitle and not self.label_group else 1)
            self.heads += 1
        group.clear()
        self.label_group = False

    def _body(self, ln, skip):
        rules, w, last = self.rules, self.w, self.last
        left, right = self.left, self.right
        if self.verse or id(ln) in self.poem:
            # A stanza ends at a gap, and a verse page keeps each line.
            over_page = last is not None and last.part is not ln.part and not SENTENCE_END.search(last.text) and not YEAR.fullmatch(last.text) and not ln.text.isupper()
            stanza = last is not None and self.last_verse and id(ln) not in self.stanzas and id(ln.line) not in rules.speakers and (over_page or last.part is ln.part and ln.top - last.top <= STANZA_GAP * rules.pitch)
            if not stanza:
                w.close()
            wide = stanza and self.left is not None and self.right is not None and last.width >= WIDE_LINE * (self.right - self.left)
            # A wide line had no room for the next word, as in a colophon, but a short verse line needs a word of the book.
            glue = stanza and last.part is ln.part and rules.glue(last, ln, known=not wide)
            self.glued += glue
            w.text(ln, 'verse', join='glue' if glue else 'space' if stanza and id(ln) in self.over else 'br')
            self.last, self.last_verse = ln, True
            return
        # A number in a sentence that goes on from the line before is not the start of a list.
        in_sentence = (id(ln) in self.items and last is not None and w.kind() != 'list_item' and (SPLIT_END.search(last.text) or not SENTENCE_END.search(last.text))
                       and self._goes_on(last, ln, skip, w.length()))
        if id(ln) in self.items and not in_sentence:
            # Each item of a numbered list is a block of its own, and its next lines go on with it.
            w.close()
            w.text(ln, 'list_item')
            self.last, self.last_verse, self.item_left = ln, False, ln.left
            return
        # A change between verse and prose always starts a new paragraph.
        join = 'space'
        near = last is not None and skip == 0 and (last.part is not ln.part or ln.top - last.top <= GAP_BREAK * rules.pitch)
        # A list item goes on in a near line with a hanging indent, or with a lower-case start after an item without an end mark.
        item_goes_on = near and w.kind() == 'list_item' and (
            ln.left > self.item_left + 0.5 * rules.height or ln.text[:1].islower() and not re.search(r'[.;!?]["»”)]*$', last.text))
        if last is not None and not item_goes_on and (self.last_verse or not self._goes_on(last, ln, skip, w.length())):
            lines = w.lines() if w.kind() == 'text' else 0
            w.close()
            if self._scene(last, ln, skip, lines) and not self._after_heading():
                w.scene()
                self.scenes += 1
            elif self._gap(last, ln, skip) and not self._after_heading():
                w.gap()
                self.gaps += 1
        elif last is not None:
            glue = rules.glue(last, ln)
            self.glued += glue
            self.joins += last.page is not ln.page
            # A compound split at its hyphen, such as "Aušvice-Birkenau", keeps the hyphen and gets no space.
            join = 'glue' if glue else 'hyphen' if SPLIT_END.search(last.text) else 'space'
            self._split(last, ln, join)
        w.text(ln, 'text', rules.align(ln, left, right), join)
        self.last, self.last_verse = ln, False

    def _scene(self, a, b, skip, lines=0):
        # Only body text with a sentence end before the gap has a scene break, and the gap can cut the page into two parts.
        rules = self.rules
        gap = b.top - a.top
        line = (SCENE_LINE * rules.pitch <= gap and lines >= 2 and self.line_gaps == 1 and not SECTION_NUMBER.match(b.text)
                and self.right is not None and self.right - b.right <= FULL_ROOM * rules.height)
        return (skip == 0 and not self.last_verse and a.page is b.page and len(self.text_lines) >= PAGE_BODY_LINES
                and (SCENE_GAP * rules.pitch <= gap or line) and gap <= SCENE_MAX * rules.pitch and bool(SCENE_END.search(a.text))
                and bool(SCENE_START.match(b.text)) and not _bold(b)
                and 'center' not in (rules.align(a, self.left, self.right), rules.align(b, self.left, self.right)))

    def _gap(self, a, b, skip):
        # An empty line that is no sure scene break stays an empty line, as in a diary, a letter or a list.
        rules = self.rules
        return (skip == 0 and not rules.spaced and not self.last_verse and a.part is b.part and len(self.text_lines) >= PAGE_BODY_LINES
                and SCENE_LINE * rules.pitch <= b.top - a.top <= SCENE_MAX * rules.pitch)

    def _after_heading(self):
        # The line right below a title, such as the years of a person, closes no scene, so its gap is the layout of the title.
        blocks = [b for b in self.w.blocks if b.kind not in ('page_anchor', 'picture', 'table', 'footnote', 'inset')]
        return len(blocks) >= 2 and blocks[-2].kind == 'section_header'

    def _split(self, a, b, join):
        first = WORD.match(b.text)
        if join == 'hyphen' and first and first.group(0)[:1].isupper():
            self.line_splits.add(SPLIT_END.search(a.text).group(1) + '-' + first.group(0).split('-')[0])

    def _ragged(self, lines):
        # A page without right alignment has short lines inside its paragraphs, so lines that go on in lower case after a short line show it.
        rules = self.rules
        if self.left is None or self.right is None or not any(rules.indented(ln, self.left) for ln in lines):
            return False
        wide = RAGGED_WIDE * (self.right - self.left)
        short = sum(a.part is b.part and b.text[:1].islower() and not rules.indented(b, self.left) and not rules.full(a, self.right) and a.width >= wide
                    and not SPLIT_END.search(a.text) and id(a) not in self.side and id(a) not in self.wrapped for a, b in zip(lines, lines[1:]))
        return short >= RAGGED_LINES

    def _goes_on(self, a, b, skip=0.0, length=0):
        rules = self.rules
        if id(a.line) in rules.speakers or id(b.line) in rules.speakers or id(b.line) in rules.speeches:
            return False
        # The title of a quoted poem stands in small type at the right below it, and the next page starts new text.
        if (a.part is not b.part and a.edges[0] is not None and a.left - a.edges[0] > INDENT_MAX * rules.height
                and a.height < NOTE_TYPE_SCALE * rules.height and not SPLIT_END.search(a.text)):
            return False
        # Each name of a list stands on its own line, and only a line in lower case goes on with the name above it.
        if not b.text[:1].islower() and (id(a) in self.names_before or a.part is b.part and {id(a), id(b)} & self.names):
            return False
        # A drop cap is a tall letter at the left edge, and the lines beside it start further right but go on with its paragraph.
        if (a.height >= CAP_LINES * rules.height and self.left is not None and a.left - self.left < INDENT_MIN * rules.height
                and len(a.text.split()[0]) <= 2 and not rules.heading(a, self.left, self.right)):
            self.cap = a
        cap = self.cap
        if (cap is not None and not self.verse and not self.centered and cap.part is a.part is b.part and cap.top <= a.top
                and b.top < cap.bottom and b.left - cap.left >= INDENT_MIN * rules.height):
            return True
        # The lines beside a picture have their own edges, so the check for a line at the right edge uses only body lines.
        if (a.part is b.part and not {id(a), id(b)} & (set(self.side) | self.wrapped)
                and not b.text[:1].islower() and any(rules.right_line(ln, self.left, self.right, self._alone(ln)) for ln in (a, b))):
            return False
        # OCR can cut one row into two lines, so a line just right of the end of the line before goes on with it.
        if (a.part is b.part and not self.verse and not self.centered and b.text[:1].islower()
                and not SENTENCE_END.search(a.text) and not a.text.rstrip()[-1:].isdigit() and min(a.bottom, b.bottom) - max(a.top, b.top) >= ROW_SHARE * min(a.height, b.height)
                and 0 <= b.left - a.right <= ROW_GAP * self.rules.height):
            return True
        # A line beside a picture ends at the picture, so its own edges decide whether it is full or indented.
        left = self.side.get(id(b), (None, None))[0]
        right = self.side.get(id(a), (None, None))[1]
        # Text around a picture of free shape starts at another place in each row, so only a step right is an indent.
        if (left is None and id(a) in self.wrapped and id(b) in self.wrapped
                and self.rules.goes_on(a, b, min(a.left, b.left), self.right if right is None else right, skip, length)):
            return True
        block = self._block(a, b)
        fits = block is not None and self._fits(a, b, block, right)
        # A ragged quote breaks a sentence at a wide line only when the next word has no room, and centered verse keeps its lines.
        if (block is not None and not fits and b.text[:1].islower() and re.search(r'[^\W\d_]$|,$', a.text) and skip == 0
                and b.left - min(ln.left for ln in block) < INDENT_MIN * self.rules.height
                and not self.centered and (self.prose or max(ln.right for ln in block) - min(ln.left for ln in block) >= PROSE_FULL * self.span)
                and a.part is b.part and b.top - a.top <= GAP_BREAK * self.rules.pitch
                and a.width >= WIDE_LINE * (max(ln.right for ln in block) - min(ln.left for ln in block))):
            return True
        # Text beside a picture that the search missed ends early in each row, so the room at the edge of the nearby lines decides.
        near = self._near(a) if (block is None and self.right is not None and a.part is b.part and a in self.text_lines) else []
        # The edge comes from the other lines, because the longest line of a stanza is no sign of a narrow column.
        others = [ln for ln in near if ln is not a]
        # Verse lines also end early, but only prose splits a word at a long line end and goes on in lower case, unlike a dash.
        edge = max((ln.right for ln in others), default=0) - SHORT_END * self.rules.height
        ids = {id(ln) for ln in near}
        # The gap limit keeps a picture beside the two lines, so a picture between them still ends the paragraph.
        if (others and b.text[:1].islower() and re.search(r'(?:[^\W\d_]|,)(?:\s+\|)?$', a.text)
                and not self.verse and not self.centered and b.top - a.top <= GAP_BREAK * self.rules.pitch
                and a.left - self.left <= INDENT_MAX * self.rules.height and b.left - self.left < INDENT_MIN * self.rules.height
                and any(id(x) in ids and id(y) in ids and x.right >= edge and SPLIT_END.search(x.text) and y.text[:1].islower()
                        for x, y in zip(self.text_lines, self.text_lines[1:]))
                and not self._fits(a, b, others, right)):
            return True
        # On a page without right alignment only an indent starts a paragraph, so a short line does not end one.
        if (self.ragged and left is None and right is None and a.part is b.part and not self.verse and not self.centered and skip == 0
                and not self.rules.indented(b, self.left) and b.top - a.top <= GAP_BREAK * self.rules.pitch
                and a.width >= RAGGED_WIDE * (self.right - self.left)):
            return True
        # The title of a section in body type can take two lines, and the second one goes on in lower case.
        if (self.w.lines() == 1 and SECTION_NUMBER.match(a.text) and b.text[:1].islower() and re.search(r'[^\W\d_]$|,$', a.text) and not self.verse
                and a.part is b.part and skip == 0 and abs(a.left - b.left) <= SAME_LEFT * rules.height and b.top - a.top <= PLAIN_STEP * rules.pitch):
            return True
        if left is None and self._in_block(a, b, skip, right):
            return True
        # Only an indented quote gets the fit check, because the lines of the body keep the join rule of a wide line.
        return self.rules.goes_on(a, b, self.left if left is None else left, self.right if right is None else right, skip, length,
                                  self.prose and not fits)

    def _alone(self, ln):
        # OCR can cut one row into two lines, and then a number at the right edge is the end of a sentence.
        return not any(o is not ln and min(o.bottom, ln.bottom) - max(o.top, ln.top) >= ROW_SHARE * min(o.height, ln.height) for o in self.text_lines)

    def _in_block(self, a, b, skip, right):
        # An indented block, such as the examples of a rule, has its own left edge, so a start there is no indent.
        rules, same = self.rules, a.part is b.part
        edge = (self.right if right is None else right) if same else a.edges[1]
        if (self.verse or self.centered or not self.prose or skip or id(b) in self.wrapped or not rules.indented(b, self.left) or edge is None
                or not rules.full(a, edge) or same and b.top - a.top > GAP_BREAK * rules.pitch or BLOCK_ITEM.match(b.text)):
            return False
        # A line that starts far to the right is a side note or the signature of a letter.
        if a.left - (self.left if same else a.edges[0] or 0) > INDENT_MAX * rules.height:
            return False
        # After an abbreviation, a lower-case line further left than the first line goes on with it.
        ended = BLOCK_END.search(a.text) and (not b.text[:1].islower() or a.text[-1:] in '.!?…' and b.left > a.left - SAME_LEFT * rules.height)
        if ended and b.text[:1] in '"„«»“‘‹›' and not a.text.endswith(';') or not b.text[:1].islower() and self._capital_lines(a):
            return False
        if self.w.lines() >= 2:
            # The later lines of a paragraph show its left edge, and at a page break each page has its own margin.
            return abs(a.left - b.left) <= SAME_LEFT * rules.height if same else not ended and rules.indented(a, a.edges[0])
        # A first line that is full and ends inside a sentence goes on in the next line.
        return not ended

    def _capital_lines(self, a):
        # Verse has a capital at the start of each line, also inside a sentence, and prose has one there only now and then.
        def share(lines):
            inside = [y.text[:1].isupper() for x, y in zip(lines, lines[1:]) if not SENTENCE_END.search(x.text)]
            return sum(inside) / len(inside) if len(inside) >= 2 else 0
        near = sorted(self._near(a, indented=True), key=lambda ln: ln.top) if a in self.text_lines else []
        return share(near) >= VERSE_SHARE or share(self.text_lines) >= VERSE_PAGE

    def _block(self, a, b):
        # Gives the lines of the indented block of a and b, without the lines after a paragraph gap, or None for body lines.
        height = self.rules.height
        if self.left is None or min(a.left, b.left) - self.left < INDENT_MIN * height or a not in self.text_lines:
            return None
        return self._near(a, indented=True)

    def _near(self, a, indented=False):
        # Gives a and its near lines without a paragraph gap, because their right ends show the text edge in this part of the page.
        lines, height, pitch = self.text_lines, self.rules.height, self.rules.pitch
        k = lines.index(a)
        near = [a]
        for step in (-1, 1):
            j = k
            while (0 <= j + step < len(lines) and abs(j + step - k) <= FIT_LINES + 1 and lines[j + step].part is a.part
                   and (not indented or lines[j + step].left - self.left >= INDENT_MIN * height)
                   and abs(lines[j + step].top - lines[j].top) <= GAP_BREAK * pitch):
                j += step
                near.append(lines[j])
        return near

    def _fits(self, a, b, block, right=None):
        # A prose line breaks only when the next word has no room at its end, but a verse line ends where the poet wants.
        # A line beside a picture ends at the picture, even when the lines below it are wider.
        edge = min(max(ln.right for ln in block), right if right is not None else self.right)
        # A dash or an opening quote is not the word that had no room.
        words = [w for w in b.line.words if re.search(r'\w', w.text)]
        first = words[0].box[2] * b.width / b.line.box[2] if words and words[0].box and b.line.box[2] else len(b.text.split()[0]) * b.size / 2
        return a.right + first + FIT_ROOM * b.size <= edge

    def _footnotes(self, note_lines):
        found, before = [], None
        for ln in note_lines:
            self.notes += 1
            # A footnote starts with its mark, and a line without a mark goes on with the footnote before it.
            if found and not NOTE_START.match(ln.text):
                # A hyphen at the line end goes only by the vocabulary rule of the body text, and a compound keeps it.
                join = 'glue' if self.rules.glue(before, ln) else 'hyphen' if SPLIT_END.search(before.text) else 'space'
                self._split(before, ln, join)
                found[-1][0].append(ln)
                found[-1][1].append(join)
            else:
                found.append(([ln], ['start']))
            before = ln
        for note, joins in found:
            self.w.footnote(note, joins, wait=True)
