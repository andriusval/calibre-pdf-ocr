#!/usr/bin/env python3
# Converts the PDF files of make_pdfs.py to EPUB with calibre and the plugin, and compares the books with the Markdown source texts.
import argparse
import collections
import glob
import html
import html.parser
import json
import os
import posixpath
import re
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

HERE = os.path.dirname(os.path.abspath(__file__))
# A plain hyphen is not here, because a block that ends with a line-end hyphen is a split paragraph.
SENTENCE_END = re.compile(r'[.!?…:;”"»)\]–—]$')
NUMBER = re.compile(r'\b\d{1,3}\b')
HYPHEN_SPLIT = re.compile(r'\b[^\W\d_]{2,}- [^\W\d_]{2,}\b')
TEXT_KEYS = ['cer', 'wer', 'split_paragraphs', 'lost_paragraphs', 'paragraphs', 'verse_lines', 'hyphen_splits', 'headers']
BOOK_KEYS = ['headings_missing', 'headings_extra', 'toc_missing', 'toc_extra', 'extra_breaks', 'missing_breaks', 'empty_pages',
             'pictures', 'pictures_in_paragraph', 'pictures_misplaced', 'tables', 'table_errors', 'cell_cer', 'styles_kept', 'styles_extra',
             'footnotes', 'footnotes_missing', 'footnotes_mixed', 'footnotes_misplaced', 'page_list', 'page_list_errors', 'sec_per_page']
CASES = (
    ('scan', 'tesseract', []),
    ('searchable', 'tesseract', []),
    ('searchable', 'tesseract', ['--pdf-ocr-force-ocr']),
    # Without Force OCR, the plugin must find the bad text layer and read the page images.
    ('nodiac', 'tesseract', []),
    # The upside-down page and the page of handwriting test the OSD turn and a page that stays a picture.
    ('mixed', 'tesseract', []),
    # Two pages have no text layer, so OCR must read them and the other pages keep their layer.
    ('partial', 'tesseract', []),
    # Without a language, the plugin must find Lithuanian from a sample of pages.
    ('scan', 'tesseract', ['nolang']),
    # The book model and Tesseract fail on purpose, so calibre's reflow and its repairs convert the text layer.
    ('searchable', 'tesseract', ['reflow']),
)

# PaddleOCR reads the scans, and with Force OCR it reads the page images of a PDF with a text layer.
PADDLE_CASES = (
    # The layer check and the language search must work with this engine too.
    ('nodiac', 'paddle', []),
    ('scan', 'paddle', ['nolang']),
    ('scan', 'paddle', []),
    ('mixed', 'paddle', []),
    ('searchable', 'paddle', ['--pdf-ocr-force-ocr']),
    # Settings saved with 1.27.0 or older have this name of the engine.
    ('nodiac', 'pdf_oxide', ['--pdf-ocr-force-ocr']),
)


class Book(html.parser.HTMLParser):
    # Turns one XHTML file of the EPUB into blocks: headings, paragraphs with style runs, pictures, tables and page breaks.
    BLOCK = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'blockquote', 'pre'}
    VOID = {'br', 'img', 'hr', 'meta', 'link', 'input', 'col', 'image'}

    def __init__(self, css):
        super().__init__()
        self.css = css
        self.blocks, self.runs, self.stack, self.kind = [], [], [], 'para'
        self.table = self.row = self.cell = None
        self.pic = None

    def styles(self, tag, attrs):
        a = dict(attrs)
        found = set(STYLE_TAGS.get(tag, ''))
        for cls in (a.get('class') or '').split():
            found |= self.css.get(cls, set())
        found |= css_flags(a.get('style') or '')
        return found

    def style_now(self):
        return ''.join(sorted({s for _, st in self.stack for s in st} & {'b', 'i'}))

    def flush(self):
        text = re.sub(r'[ \t ]+', ' ', ''.join(t for t, _ in self.runs)).strip(' ')
        text = '\n'.join(x.strip() for x in text.split('\n') if x.strip())
        if text:
            runs = [(re.sub(r'\s+', ' ', t), s) for t, s in self.runs if t.strip()]
            self.blocks.append({'kind': self.kind, 'text': text, 'runs': runs})
            if self.pic is not None:
                self.pic['inside'] = self.pic['before']
                self.pic = None
        self.runs, self.kind = [], 'para'

    def handle_starttag(self, tag, attrs):
        st = self.styles(tag, attrs)
        if tag not in self.VOID:
            self.stack.append((tag, st))
        if tag == 'table':
            self.flush()
            self.table = []
        elif tag == 'tr' and self.table is not None:
            self.row = []
        elif tag in ('td', 'th') and self.row is not None:
            self.cell = []
        elif tag in ('img', 'image') or (tag == 'svg' and self.table is None):
            if tag == 'svg':
                return
            before = bool(''.join(t for t, _ in self.runs).strip())
            self.blocks.append({'kind': 'pic', 'before': before, 'inside': False})
            self.pic = self.blocks[-1]
            if before:
                # The text before the picture is a part of the same paragraph; the part after it comes in the next flush.
                runs, kind = self.runs, self.kind
                self.blocks.pop()
                self.flush_runs(runs, kind)
                self.blocks.append(self.pic)
                self.runs = []
        elif tag == 'br':
            (self.cell if self.cell is not None else self.runs).append(('\n', '') if self.cell is None else ' ')
        elif tag in self.BLOCK and self.cell is None:
            if 'break_before' in st:
                self.flush()
                self.blocks.append({'kind': 'break'})
            self.flush()
            if tag[0] == 'h' and tag[1:].isdigit():
                self.kind = 'head'

    def flush_runs(self, runs, kind):
        self.runs, self.kind = runs, kind
        pic, self.pic = self.pic, None
        self.flush()
        self.pic = pic

    def handle_endtag(self, tag):
        st = set()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                st = self.stack[i][1]
                del self.stack[i:]
                break
        if tag in ('td', 'th') and self.cell is not None:
            self.row.append(re.sub(r'\s+', ' ', ''.join(self.cell)).strip())
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            if self.row:
                self.table.append(self.row)
            self.row = None
        elif tag == 'table' and self.table is not None:
            self.blocks.append({'kind': 'table', 'rows': self.table, 'text': '\n'.join(' '.join(r) for r in self.table)})
            self.table = None
        elif tag in self.BLOCK and self.cell is None:
            self.flush()
            if 'break_after' in st:
                self.blocks.append({'kind': 'break'})

    def handle_data(self, data):
        # The title, style and script elements are not book text.
        if any(t in ('head', 'title', 'style', 'script') for t, _ in self.stack):
            return
        if self.cell is not None:
            self.cell.append(data)
        else:
            self.runs.append((data.replace('\n', ' '), self.style_now()))


STYLE_TAGS = {'b': 'b', 'strong': 'b', 'i': 'i', 'em': 'i'}


def css_flags(body):
    # The CSS properties that the test checks: bold, italic and the page breaks before and after an element.
    flags = set()
    if re.search(r'font-weight\s*:\s*(bold|bolder|[6-9]00)', body):
        flags.add('b')
    if re.search(r'font-style\s*:\s*(italic|oblique)', body):
        flags.add('i')
    if re.search(r'(page-break-before|break-before)\s*:\s*(always|page|left|right)', body):
        flags.add('break_before')
    if re.search(r'(page-break-after|break-after)\s*:\s*(always|page|left|right)', body):
        flags.add('break_after')
    return flags


def read_epub(path):
    # Returns the blocks of the book in the reading order and the titles of the table of contents.
    with zipfile.ZipFile(path) as z:
        opf_name = re.search(r'full-path="([^"]+)"', z.read('META-INF/container.xml').decode('utf-8')).group(1)
        base = posixpath.dirname(opf_name)
        opf = ET.fromstring(z.read(opf_name))
        ns = {'o': 'http://www.idpf.org/2007/opf'}
        full = lambda href: posixpath.normpath(posixpath.join(base, urllib.parse.unquote(href)))
        items = {i.get('id'): (full(i.get('href')), i.get('media-type')) for i in opf.iterfind('.//o:manifest/o:item', ns)}
        # calibre makes a title page with the cover image, which is not a page of the book text.
        skip = {full(r.get('href').split('#')[0]) for r in opf.iterfind('.//o:guide/o:reference', ns) if r.get('type') in ('cover', 'titlepage')}
        css = {}
        for name, mt in items.values():
            if mt == 'text/css':
                for sel, body in re.findall(r'([^{}]+)\{([^}]*)\}', z.read(name).decode('utf-8', 'replace')):
                    for cls in re.findall(r'\.([\w-]+)\s*$', sel.strip()):
                        css.setdefault(cls, set()).update(css_flags(body))
        blocks, first = [], True
        for ref in opf.iterfind('.//o:spine/o:itemref', ns):
            name, _ = items.get(ref.get('idref'), (None, None))
            if not name or name in skip or ref.get('linear') == 'no':
                continue
            p = Book(css)
            p.feed(z.read(name).decode('utf-8', 'replace'))
            p.flush()
            if not first:
                blocks.append({'kind': 'break'})
            first = False
            if not any(b['kind'] in ('head', 'para', 'pic', 'table') for b in p.blocks):
                blocks.append({'kind': 'empty'})
            blocks += p.blocks
        toc = []
        for name, mt in items.values():
            if mt == 'application/x-dtbncx+xml':
                # Only the navMap is the table of contents; the pageList after it has the printed page numbers.
                ncx = z.read(name).decode('utf-8').split('<pageList', 1)[0]
                toc = [t.strip() for t in re.findall(r'<text>(.*?)</text>', ncx, re.S)][1:]
    return blocks, [html.unescape(t) for t in toc]


def page_list(path):
    # Returns the printed page labels of the NCX pageList with the PDF page of their anchors.
    with zipfile.ZipFile(path) as z:
        ncx = next((z.read(n).decode('utf-8') for n in z.namelist() if n.endswith('.ncx')), '')
    part = ncx[ncx.find('<pageList'):] if '<pageList' in ncx else ''
    return [(int(label), int(page)) for label, page in re.findall(r'<text>(\d+)</text>.*?src="[^"]*#page_(\d+)"', part, re.S)]


def to_markdown(blocks, toc):
    out = []
    for b in blocks:
        k = b['kind']
        if k == 'head':
            out.append('# ' + b['text'])
        elif k == 'para':
            out.append(''.join({'b': '**%s**', 'i': '*%s*', 'bi': '***%s***'}.get(s, '%s') % t for t, s in b['runs']).strip())
        elif k == 'note':
            out.append('[^]: ' + b['text'])
        elif k == 'pic':
            out.append('![]()' + (' <!-- inside a paragraph -->' if b['inside'] else ''))
        elif k == 'table':
            rows = b['rows']
            out.append('\n'.join(['| ' + ' | '.join(r) + ' |' for r in rows[:1]] + ['|' + '---|' * len(rows[0])] + ['| ' + ' | '.join(r) + ' |' for r in rows[1:]]))
        elif k == 'break':
            out.append('<!-- page break -->')
        elif k == 'empty':
            out.append('<!-- empty page -->')
    out.append('<!-- table of contents: %s -->' % ' / '.join(toc))
    return '\n\n'.join(out) + '\n'


def words(text):
    # OCR reads the dash and quote marks in different forms, which are not errors of the text.
    text = re.sub('[‒–—―−]', '-', text)
    text = re.sub('[“”„‟«»]', '"', text)
    return re.sub(r'\s+', ' ', text).strip()


def note_text(text):
    # A footnote starts with its mark, which OCR reads as a number or a sign.
    return re.sub(r'^\W*\d*\W*', '', text)


def mark_notes(expected, blocks):
    # A paragraph of the book that is a footnote of the source is a footnote block, so that the text checks skip it.
    notes = [b['lines'][0] for b in expected['blocks'] if b['kind'] == 'note']
    for b in blocks:
        if b['kind'] == 'para' and any(similar(n, note_text(b['text'])) for n in notes):
            b['kind'] = 'note'
    return blocks


def metrics(expected, blocks, stem):
    # structure() checks the footnotes, because a reader can find them at the page end or at the chapter end.
    exp_text = words(' '.join(' '.join(b['lines']) for b in expected['blocks'] if b['kind'] != 'note'))
    header, footer, kind = expected['header'], expected.get('footer', ''), expected['kind']
    # calibre puts the file name as the title at the start of the book.
    blocks = [b for b in blocks if b.strip() != stem]
    clutter = [x for x in (header, footer) if x]
    body = [b for b in blocks if b.strip() not in clutter and not re.fullmatch(r'\d{1,3}', b.strip())]
    got_text = words(' '.join(body))
    m = {
        'cer': Levenshtein.normalized_distance(exp_text, got_text) * 100,
        'wer': Levenshtein.normalized_distance(exp_text.split(), got_text.split()) * 100,
        # A page number that calibre joins into a paragraph is a number that the source text does not have.
        'headers': sum(b.count(x) for b in blocks for x in clutter) + max(0, len(NUMBER.findall(got_text)) - len(NUMBER.findall(exp_text))),
        'hyphen_splits': len(HYPHEN_SPLIT.findall(got_text)) - len(HYPHEN_SPLIT.findall(exp_text)),
    }
    if kind in ('prose', 'book'):
        paras = [b for b in expected['blocks'] if b['kind'] == 'para']
        m['paragraphs'] = '%d/%d' % (len(body), len([b for b in expected['blocks'] if b['kind'] != 'note']))
        # A block that ends inside a sentence, followed by a block that starts with a lower-case letter, is a split paragraph.
        m['split_paragraphs'] = sum(1 for a, b in zip(body, body[1:]) if not SENTENCE_END.search(a) and b[:1].islower())
        starts = {words(' '.join(words(b).split()[:4])) for b in body}
        m['lost_paragraphs'] = sum(1 for p in paras if words(' '.join(' '.join(p['lines']).split()[:4])) not in starts)
    else:
        got_lines = {words(x) for b in body for x in b.split('\n')}
        exp_lines = [words(x) for b in expected['blocks'] if b['kind'] == 'para' for x in b['lines']]
        hits = sum(1 for x in exp_lines if x in got_lines or any(Levenshtein.normalized_distance(x, g) < 0.1 for g in got_lines))
        m['verse_lines'] = hits * 100 / max(1, len(exp_lines))
    return m


def check(m, limits):
    bad = []
    for key, limit in limits.items():
        name, _, bound = key.rpartition('_')
        if name not in m:
            continue
        if bound == 'max' and m[name] > limit or bound == 'min' and m[name] < limit:
            bad.append('%s %.1f (%s %s)' % (name, m[name], bound, limit))
    return bad


def similar(a, b, limit=0.25):
    return Levenshtein.normalized_distance(words(a).lower(), words(b).lower()) <= limit


def contains(text, part):
    # OCR errors and joined paragraphs make an exact search fail, so a part matches with 80 % similarity.
    return bool(part) and fuzz.partial_ratio(words(part).lower(), words(text).lower()) >= 80


def structure(expected, blocks, toc, stem):
    # The reader checks: headings and table of contents, page breaks, empty pages, pictures, tables, bold and italics.
    exp = expected['blocks']
    ignore = {stem, expected['header'], expected.get('footer', '')}
    content = [b for b in blocks if b['kind'] != 'head' or b['text'].strip() not in ignore]
    exp_heads = [b['lines'][0] for b in exp if b['kind'] == 'head']
    got_heads = [b['text'] for b in content if b['kind'] == 'head']
    toc = [t for t in toc if t.strip() not in ignore]
    m = {
        'headings_missing': sum(1 for h in exp_heads if not any(similar(h, g) for g in got_heads)),
        'headings_extra': sum(1 for g in got_heads if not any(similar(h, g) for h in exp_heads)),
        'toc_missing': sum(1 for h in exp_heads if not any(similar(h, t) for t in toc)),
        'toc_extra': sum(1 for t in toc if not any(similar(h, t) for h in exp_heads)),
        'empty_pages': sum(1 for b in content if b['kind'] == 'empty'),
    }
    real = [b for b in content if b['kind'] not in ('break', 'empty')]
    # A page break is right only before a chapter heading of the source.
    extra = 0
    for i, b in enumerate(content):
        if b['kind'] == 'break':
            nxt = next((c for c in content[i + 1:] if c['kind'] not in ('break', 'empty')), None)
            if nxt and not (nxt['kind'] == 'head' and any(similar(h, nxt['text']) for h in exp_heads)):
                extra += 1
    m['extra_breaks'] = extra
    if expected['kind'] == 'book':
        missing = 0
        for h in exp_heads:
            i = next((i for i, b in enumerate(content) if b['kind'] == 'head' and similar(h, b['text'])), None)
            if i is None:
                continue
            prev = [c for c in content[:i] if c['kind'] != 'empty']
            if prev and prev[-1]['kind'] != 'break':
                missing += 1
        m['missing_breaks'] = missing
    exp_pics = [i for i, b in enumerate(exp) if b['kind'] == 'pic']
    got_pics = [i for i, b in enumerate(real) if b['kind'] == 'pic']
    m['pictures'] = '%d/%d' % (len(got_pics), len(exp_pics))
    m['pictures_missing'] = max(0, len(exp_pics) - len(got_pics))
    m['pictures_extra'] = max(0, len(got_pics) - len(exp_pics))
    texts = lambda seq: [b for b in seq if b['kind'] in ('para', 'head')]
    inside = 0
    for i in got_pics:
        before = texts(real[:i])[-1:]
        after = texts(real[i + 1:])[:1]
        cut = before and after and before[0]['kind'] == 'para' and after[0]['kind'] == 'para' and \
            not SENTENCE_END.search(before[0]['text']) and after[0]['text'][:1].islower()
        inside += bool(real[i]['inside'] or cut)
    m['pictures_in_paragraph'] = inside
    # A picture is in its place when the paragraph before or after it in the book is the one beside it in the source.
    misplaced = 0
    for e, g in zip(exp_pics, got_pics):
        near = [p for p in (texts(exp[:e])[-1:] + texts(exp[e + 1:])[:1])]
        got_near = texts(real[:g])[-1:] + texts(real[g + 1:])[:1]
        ok = any(contains(gn['text'], ' '.join(' '.join(p['lines']).split()[:6])) or
                 contains(gn['text'], ' '.join(' '.join(p['lines']).split()[-6:])) for p in near for gn in got_near)
        misplaced += not ok
    m['pictures_misplaced'] = misplaced
    exp_tables = [b['rows'] for b in exp if b['kind'] == 'table']
    got_tables = [b['rows'] for b in real if b['kind'] == 'table']
    if exp_tables:
        shape = cer = 0
        for k, rows in enumerate(exp_tables):
            got = got_tables[k] if k < len(got_tables) else None
            if not got or len(got) != len(rows) or max(map(len, got)) != max(map(len, rows)):
                shape += 1
            exp_cells = words(' '.join(c for r in rows for c in r))
            got_cells = words(' '.join(c for r in got for c in r)) if got else ''
            cer += Levenshtein.normalized_distance(exp_cells, got_cells) * 100
        m['tables'] = '%d/%d' % (len(got_tables), len(exp_tables))
        m['table_errors'] = shape
        m['cell_cer'] = cer / len(exp_tables)
    exp_styled = [(t, s) for b in exp if b['kind'] == 'para' for t, s in b.get('styled', [])]
    heads = [b['text'] for b in real if b['kind'] == 'head'] + exp_heads
    got_runs = [(t, s) for b in real if b['kind'] == 'para' and not any(similar(b['text'], h) for h in heads) for t, s in b['runs'] if s]
    if exp_styled:
        kept = sum(1 for t, s in exp_styled if any(s in gs and contains(gt, t) for gt, gs in got_runs))
        m['styles_kept'] = kept * 100 / len(exp_styled)
    exp_words = collections.Counter(w.lower() for t, _ in exp_styled for w in words(t).split())
    # A paragraph that the source does not have, as the title of a printed contents page, has no style errors.
    source = {w.lower() for b in exp if b['kind'] == 'para' for w in words(' '.join(b['lines'])).split()}
    in_source = [b for b in real if b['kind'] == 'para' and sum(w.lower() in source for w in words(b['text']).split()) * 2 > len(words(b['text']).split())]
    got_runs = [(t, s) for t, s in got_runs if any(t in b['text'] for b in in_source)]
    got_words = collections.Counter(w.lower() for t, _ in got_runs for w in words(t).split())
    m['styles_extra'] = sum((got_words - exp_words).values())
    m.update(footnotes(exp, real))
    return m


def footnotes(exp, real):
    # A footnote must stay as its own block after the paragraph of its mark and before the next chapter.
    notes = [b for b in exp if b['kind'] == 'note']
    if not notes:
        return {}
    alone = mixed = misplaced = 0
    for note in notes:
        text = note['lines'][0]
        at = next((i for i, b in enumerate(real) if b['kind'] == 'note' and similar(text, note_text(b['text']))), None)
        if at is None:
            mixed += any(b['kind'] in ('para', 'head') and contains(b['text'], text) for b in real)
            continue
        alone += 1
        ref = next((b for b in exp if b['kind'] == 'para' and note['mark'] in b.get('marks', [])), None)
        start = ref and ' '.join(' '.join(ref['lines']).split()[:6])
        para = next((i for i, b in enumerate(real) if ref and b['kind'] == 'para' and contains(b['text'], start)), None)
        nxt = next((i for i, b in enumerate(real) if b['kind'] == 'head' and para is not None and i > para), len(real))
        misplaced += para is None or not para < at < nxt
    return {'footnotes': '%d/%d' % (alone, len(notes)), 'footnotes_missing': len(notes) - alone - mixed,
            'footnotes_mixed': mixed, 'footnotes_misplaced': misplaced}


def main():
    ap = argparse.ArgumentParser(description='Run the e2e test of the plugin.')
    ap.add_argument('pdfs', help='the output folder of make_pdfs.py')
    ap.add_argument('--calibre', default='', help='the folder of ebook-convert, if it is not in PATH')
    ap.add_argument('--plugin', required=True, help='the plugin zip')
    ap.add_argument('--work', default='e2e-work')
    ap.add_argument('--limits', default=os.path.join(HERE, 'e2e_limits.json'))
    ap.add_argument('--report', help='append a Markdown report to this file')
    ap.add_argument('--engine', choices=['tesseract', 'paddle'], default='tesseract',
                    help='paddle: the scans, and Force OCR on the PDFs with a text layer')
    args = ap.parse_args()
    cases = CASES if args.engine == 'tesseract' else PADDLE_CASES
    tool = lambda name: os.path.join(args.calibre, name) if args.calibre else name
    env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=os.path.abspath(os.path.join(args.work, 'config')))
    os.makedirs(args.work, exist_ok=True)
    subprocess.run([tool('calibre-customize'), '-a', args.plugin], env=env, check=True, capture_output=True)
    with open(args.limits, encoding='utf-8') as f:
        limits = json.load(f)
    rows, failed = [], []
    with open(os.path.join(HERE, 'corpus', 'corpus.json'), encoding='utf-8') as f:
        texts = len(json.load(f)['texts'])
    found = sorted(glob.glob(os.path.join(args.pdfs, '*.json')))
    # The test fails for a wrong folder, because it then checks no text.
    if len(found) != texts:
        failed.append('%s has %d of the %d texts of corpus.json' % (args.pdfs, len(found), texts))
    for exp_path in found:
        name = os.path.basename(exp_path)[:-5]
        with open(exp_path, encoding='utf-8') as f:
            expected = json.load(f)
        for variant, engine, extra in cases:
            pdf = os.path.join(args.pdfs, '%s-%s.pdf' % (name, variant))
            # make_pdfs.py writes a PDF with a layer without diacritics only for the book.
            if variant in ('nodiac', 'mixed', 'partial') and not os.path.exists(pdf) or extra == ['nolang'] and expected['kind'] != 'book':
                continue
            label = {'--pdf-ocr-force-ocr': ' force', 'nolang': ' nolang', 'reflow': ' reflow'}.get(extra[0], '') if extra else ''
            case = '%s %s %s%s' % (name, variant, engine, label)
            out = os.path.join(args.work, case.replace(' ', '_') + '.epub')
            lang = [] if extra == ['nolang'] else ['--pdf-ocr-language', 'lt']
            cmd = [tool('ebook-convert'), pdf, out, '--pdf-ocr-engine', engine] + lang + [x for x in extra if x not in ('nolang', 'reflow')]
            started = time.monotonic()
            r = subprocess.run(cmd, env=dict(env, PDF_OCR_TEST_REFLOW='1') if 'reflow' in extra else env, capture_output=True, text=True)
            seconds = time.monotonic() - started
            with open(out[:-5] + '.log', 'w', encoding='utf-8') as f:
                f.write(r.stdout + r.stderr)
            if r.returncode:
                failed.append('%s: ebook-convert failed, see %s.log' % (case, out[:-5]))
                continue
            route = re.search(r'route[^\n]*', r.stdout + r.stderr, re.I)
            stem = os.path.basename(pdf)[:-4]
            try:
                blocks, toc = read_epub(out)
                blocks = mark_notes(expected, blocks)
                with open(out[:-5] + '.md', 'w', encoding='utf-8') as f:
                    f.write(to_markdown(blocks, toc))
                text = [b['text'] for b in blocks if b['kind'] in ('head', 'para', 'table')]
                m = metrics(expected, text, stem)
                m.update(structure(expected, blocks, toc, stem))
                m['sec_per_page'] = seconds / expected['pages']
                pages = page_list(out)
                m['page_list'] = len(pages)
                # The corpus PDF starts at printed page 1, so an anchor after its printed page is wrong.
                m['page_list_errors'] = sum(1 for label, page in pages if page > label)
            except Exception as e:
                failed.append('%s: cannot read the book: %r' % (case, e))
                continue
            # PaddleOCR makes other errors than Tesseract, so it has its own limits.
            suffix = variant + label + ('' if engine.startswith('tesseract') else ' paddle')
            # A limit for one text overrides the limit for its kind of text.
            case_limits = dict(limits.get('%s %s' % (expected['kind'], suffix), {}), **limits.get('%s %s' % (name, suffix), {}))
            bad = check(m, case_limits)
            if not engine.startswith('tesseract') and 'engine PaddleOCR' not in r.stdout + r.stderr:
                bad.append('PaddleOCR did not read the pages')
            failed += ['%s: %s' % (case, b) for b in bad]
            rows.append((case, m, route.group(0)[:60] if route else '?', 'FAIL' if bad else 'ok'))
    report = ['## PDF OCR e2e test', '']
    for title, keys in (('Text', TEXT_KEYS), ('Book structure', BOOK_KEYS)):
        report += ['### ' + title, '', '| Case | ' + ' | '.join(keys) + ' | Result |', '|---|' + '---|' * (len(keys) + 1)]
        for case, m, route, res in rows:
            cells = [('%.1f' % m[k]) if isinstance(m.get(k), float) else str(m.get(k, '')) for k in keys]
            report.append('| %s | %s | %s |' % (case, ' | '.join(cells), res))
        report.append('')
    report = '\n'.join(report + ['- ' + f for f in failed]) + '\n'
    print(report)
    if args.report:
        with open(args.report, 'a', encoding='utf-8') as f:
            f.write(report)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
