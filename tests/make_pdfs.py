#!/usr/bin/env python3
# Renders the Markdown texts of tests/corpus as book pages with scan defects, and writes scanned and searchable PDF files for the e2e test.
import argparse
import glob
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import urllib.request
import zlib

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DPI = 300
PAGE = (1748, 2480)  # A5 at 300 DPI
# The page of the book that the mixed PDF has upside down, as a scan can have.
MIXED_TURNED = 3
# The page of the mixed PDF with its body on its side, as a wide table has; the head and the page number stay upright.
MIXED_SIDEWAYS = 8
# The pages of the book without a text layer in the partial PDF, as when a user adds scans to a searchable PDF.
PARTIAL_SCANS = (2, 5)
MARGIN_IN, MARGIN_OUT, MARGIN_TOP, MARGIN_BOTTOM = 230, 180, 260, 290
PICTURE_H = 560
NOTE_LINE_H, NOTE_GAP = 44, 50
FONT_DIRS = ('/usr/share/fonts', os.path.expanduser('~/.local/share/fonts'), os.environ.get('CONDA_PREFIX', '/nonexistent') + '/fonts')
# The corpus uses a small part of Markdown: headings, paragraphs, **bold**, *italic*, pictures, tables and layout notes.
STYLE = re.compile(r'(\*\*[^*]+\*\*|\*[^*]+\*|\[\^\w+\])')
FOOTNOTE = re.compile(r'\[\^(\w+)\]:\s*(.+)$', re.S)
PICTURE = re.compile(r'!\[[^\]]*\]\(draw:([\w-]+)\)$')
NOTE = re.compile(r'<!--\s*(.*?)\s*-->$')


def find_font(name):
    for d in FONT_DIRS:
        hits = glob.glob(os.path.join(d, '**', name), recursive=True)
        if hits:
            return hits[0]
    sys.exit('Font %s not found; install fonts-liberation.' % name)


class Fonts:
    def __init__(self):
        regular, bold = find_font('LiberationSerif-Regular.ttf'), find_font('LiberationSerif-Bold.ttf')
        self.body = ImageFont.truetype(regular, 44)  # 10.5 pt
        self.small = ImageFont.truetype(regular, 34)
        self.head = ImageFont.truetype(bold, 58)
        self.bold = ImageFont.truetype(bold, 44)
        self.italic = ImageFont.truetype(find_font('LiberationSerif-Italic.ttf'), 44)
        self.mark = ImageFont.truetype(regular, 28)

    def style(self, style):
        return {'b': self.bold, 'i': self.italic, 'n': self.mark}.get(style, self.body)


def runs_of(text):
    # Splits a line into (text, style) runs; style is 'b', 'i', 'n' for a footnote mark, or ''.
    runs = []
    for part in STYLE.split(text):
        if part.startswith('[^') and part.endswith(']'):
            runs.append((part[2:-1], 'n'))
        elif part.startswith('**') and part.endswith('**') and len(part) > 4:
            runs.append((part[2:-2], 'b'))
        elif part.startswith('*') and part.endswith('*') and len(part) > 2:
            runs.append((part[1:-1], 'i'))
        elif part:
            runs.append((part, ''))
    return runs


def plain(text):
    # A footnote mark is not a word of the text that the book must have.
    return ''.join(t for t, s in runs_of(text) if s != 'n')


def words_of(text):
    # A word is a tuple of (text, style) parts, so that a comma after a bold word stays at the word.
    words, cur = [], []
    for part, style in runs_of(text):
        for piece in re.split(r'(\s+)', part):
            if piece.isspace():
                if cur:
                    words.append(tuple(cur))
                cur = []
            elif piece:
                cur.append((piece, style))
    if cur:
        words.append(tuple(cur))
    return words


def read_text(path):
    # "lines" of a block has the plain text that the book must have; a note in a comment changes the layout of the next block.
    blocks, note = [], ''
    for chunk in open(path, encoding='utf-8').read().split('\n\n'):
        chunk = chunk.strip('\n')
        if not chunk:
            continue
        m = NOTE.match(chunk)
        if FOOTNOTE.match(chunk):
            mark, text = FOOTNOTE.match(chunk).groups()
            blocks.append({'kind': 'note', 'mark': mark, 'lines': [' '.join(text.split())]})
        elif m and m.group(1) in ('blank page', 'contents page'):
            blocks.append({'kind': m.group(1), 'lines': []})
        elif m:
            note = m.group(1)
            continue
        elif chunk.startswith('# '):
            blocks.append({'kind': 'head', 'lines': [chunk[2:].strip()]})
        elif PICTURE.match(chunk):
            blocks.append({'kind': 'pic', 'lines': [], 'name': PICTURE.match(chunk).group(1),
                           'inside': note == 'picture inside the next paragraph'})
        elif chunk.startswith('|'):
            rows = [[c.strip() for c in line.strip().strip('|').split('|')] for line in chunk.split('\n')]
            rows = [r for r in rows if not all(c and set(c) <= set('-: ') for c in r)]
            style = note.split(':', 1)[1].strip() if note.startswith('table:') else 'grid'
            blocks.append({'kind': 'table', 'lines': [' '.join(r) for r in rows], 'rows': rows, 'style': style})
        else:
            raw = chunk.split('\n')
            styled = [[t, s] for line in raw for t, s in runs_of(line) if s in ('b', 'i')]
            marks = [t for line in raw for t, s in runs_of(line) if s == 'n']
            blocks.append({'kind': 'para', 'lines': [plain(x) for x in raw], 'raw': raw, 'styled': styled, 'marks': marks})
        note = ''
    return blocks


class Layout:
    def __init__(self, fonts, hyphenator, kind, notes=None):
        self.f, self.hy, self.kind = fonts, hyphenator, kind
        self.notes = notes or {}
        self.page_notes = [[]]  # the footnotes at the bottom of each page: (mark, wrapped lines)
        self.notes_h = 0
        self.width = PAGE[0] - MARGIN_IN - MARGIN_OUT
        self.line_h = 58
        self.pages = [[]]  # each item: (kind, x_offset, y, words or text, justify)
        self.y = MARGIN_TOP
        self.chapters = []  # (title, page number) for the contents page
        self.inside = None  # a picture that goes inside the next paragraph

    def w(self, s, font=None):
        return (font or self.f.body).getlength(s)

    def ww(self, word):
        return sum(self.f.style(s).getlength(t) for t, s in word)

    def lw(self, words, space=False):
        # Plain words keep the old measure, so that the pages of the plain texts stay the same.
        if all(len(w) == 1 and not w[0][1] for w in words):
            return self.w(' '.join(w[0][0] for w in words) + (' ' if space else ''))
        return sum(self.ww(w) for w in words) + self.w(' ') * (len(words) - (0 if space else 1))

    def new_page(self):
        self.pages.append([])
        self.page_notes.append([])
        self.notes_h = 0
        self.y = MARGIN_TOP

    def note_lines(self, mark, text):
        # A footnote starts with its mark and has the small type, as in a printed book.
        lines, cur = [], mark + ' '
        for word in text.split():
            if self.f.small.getlength(cur + word) > self.width and cur.strip():
                lines.append(cur.rstrip())
                cur = ''
            cur += word + ' '
        return lines + [cur.rstrip()]

    def emit(self, item, height, marks=()):
        notes = [(m, self.note_lines(m, self.notes[m])) for m in marks if m in self.notes]
        # The footnotes go to the page of their mark, so the text of that page is shorter by their height.
        extra = sum(NOTE_LINE_H * len(lines) for _, lines in notes) + (NOTE_GAP if notes and not self.page_notes[-1] else 0)
        if self.y + height > PAGE[1] - MARGIN_BOTTOM - self.notes_h - extra:
            self.new_page()
            extra = sum(NOTE_LINE_H * len(lines) for _, lines in notes) + (NOTE_GAP if notes else 0)
        self.page_notes[-1] += notes
        self.notes_h += extra
        self.pages[-1].append((item, self.y))
        self.y += height

    def heading(self, text):
        if self.kind == 'book':
            # A chapter of a printed book starts on a new page, lower than the text of the other pages.
            if self.pages[-1]:
                self.new_page()
            self.y += 240
            self.emit(('chapter', text, self.f.head), 80)
            self.chapters.append((text, len(self.pages)))
            self.y += 2 * self.line_h
            return
        if self.pages[-1]:
            self.y += self.line_h
        self.emit(('center', text, self.f.head), 80)
        self.y += self.line_h

    def picture(self, name, inside):
        if inside:
            self.inside = name
            return
        self.y += self.line_h // 2
        self.emit(('pic', name), PICTURE_H)
        self.y += self.line_h // 2

    def table(self, rows, style):
        pad, row_h = 24, self.line_h + 16
        cols = [max(self.w(r[i]) for r in rows if i < len(r)) + 2 * pad for i in range(max(len(r) for r in rows))]
        self.y += self.line_h // 2
        self.emit(('table', rows, style, cols, row_h), row_h * len(rows))
        self.y += self.line_h // 2

    def blank(self):
        if self.pages[-1]:
            self.new_page()
        self.pages[-1].append((('blank',), MARGIN_TOP))
        self.new_page()

    def contents(self):
        if self.pages[-1]:
            self.new_page()
        self.pages[-1].append((('contents',), MARGIN_TOP))
        self.new_page()

    def split_word(self, word, room):
        # The longest hyphenated start of the word that fits in the room, as a printed book has it.
        if len(word) != 1:
            return None
        text, style = word[0]
        for left, right in self.hy.iterate(text):
            if len(left) >= 2 and len(right) >= 2 and self.w(left + '-', self.f.style(style)) <= room:
                return ((left + '-', style),), ((right, style),)
        return None

    def wrap(self, words, first_indent):
        lines, cur, indent = [], [], first_indent
        while words:
            word = words.pop(0)
            if self.lw(cur + [word]) + indent <= self.width:
                cur.append(word)
                continue
            room = self.width - indent - self.lw(cur, space=True) if cur else self.width - indent
            parts = self.split_word(word, room) if self.hy else None
            if parts:
                cur.append(parts[0])
                words.insert(0, parts[1])
            elif cur:
                words.insert(0, word)
            else:
                # A word that is wider than the line goes on a line of its own, else the loop never ends.
                cur.append(word)
            lines.append((indent, cur, True))
            cur, indent = [], 0
        if cur:
            lines.append((indent, cur, False))
        return lines

    def paragraph(self, lines):
        if self.kind == 'verse':
            for line in lines:
                for indent, words, _ in self.wrap(words_of(line), 0):
                    self.emit(('left', indent, words, False), self.line_h)
            self.y += self.line_h // 2
            return
        wrapped = self.wrap(words_of(' '.join(lines)), 66)
        # A picture in the middle of a paragraph, as in many printed books: the paragraph goes on below the picture.
        cut = len(wrapped) // 2 if self.inside else len(wrapped)
        for n, (indent, words, justify) in enumerate(wrapped):
            if n == cut:
                self.y += self.line_h // 2
                self.emit(('pic', self.inside), PICTURE_H)
                self.y += self.line_h // 2
                self.inside = None
            self.emit(('left', indent, words, justify), self.line_h, [t for w in words for t, s in w if s == 'n'])


def draw_picture(name, size):
    # A picture made from its name, so that the test needs no picture files: line art with hatching, or a grayscale picture.
    rng = random.Random(name)
    w, h = size
    img = Image.new('L', size, 255)
    d = ImageDraw.Draw(img)
    if name.startswith('gray'):
        for y in range(h):
            d.line([(0, y), (w, y)], fill=230 - 110 * y // h)
        for _ in range(5):
            x, r = rng.randint(0, w), rng.randint(h // 6, h // 2)
            d.ellipse([x - r, h - r // 2, x + r, h + r], fill=rng.randint(60, 140))
        d.ellipse([w * 3 // 4, h // 8, w * 3 // 4 + h // 5, h // 8 + h // 5], fill=250)
        return img.filter(ImageFilter.GaussianBlur(4))
    hatch = Image.new('L', size, 255)
    hd = ImageDraw.Draw(hatch)
    for x in range(-h, w, 9):
        hd.line([(x, h), (x + h, 0)], fill=0, width=2)
    mask = Image.new('L', size, 0)
    md = ImageDraw.Draw(mask)
    hills = [(0, h)] + [(x, h * 2 // 3 + rng.randint(-h // 6, h // 6)) for x in range(0, w + 1, w // 6)] + [(w, h)]
    md.polygon(hills, fill=255)
    hx = rng.randint(w // 5, w // 2)
    md.rectangle([hx, h // 3, hx + w // 6, h * 2 // 3], fill=255)
    img.paste(hatch, (0, 0), mask)
    d.polygon([(hx - 20, h // 3), (hx + w // 12, h // 8), (hx + w // 6 + 20, h // 3)], outline=0, width=5)
    d.line(hills[1:-1], fill=0, width=4)
    d.ellipse([w * 3 // 4, h // 10, w * 3 // 4 + h // 5, h // 10 + h // 5], outline=0, width=4)
    d.rectangle([0, 0, w - 1, h - 1], outline=0, width=4)
    return img


def draw_table(d, f, item, left, width, y):
    _, rows, style, cols, row_h = item
    x0 = left + (width - sum(cols)) / 2
    for r, row in enumerate(rows):
        top = y + r * row_h
        if style == 'shaded':
            d.rectangle([x0, top, x0 + sum(cols), top + row_h], fill=150 if r == 0 else (195 if r % 2 else 255))
        x = x0
        for c, cell in enumerate(row):
            d.text((x + 24, top + 8), cell, font=f.body, fill=0)
            if style == 'grid':
                d.rectangle([x, top, x + cols[c], top + row_h], outline=0, width=2)
            x += cols[c]


def draw_contents(d, layout, left, y):
    f = layout.f
    d.text((left + (layout.width - f.head.getlength('TURINYS')) / 2, y + 200), 'TURINYS', font=f.head, fill=0)
    for n, (title, page) in enumerate(layout.chapters):
        ty = y + 400 + n * 2 * layout.line_h
        num = str(page)
        nx = left + layout.width - f.body.getlength(num)
        d.text((left, ty), title, font=f.body, fill=0)
        d.text((nx, ty), num, font=f.body, fill=0)
        dots = '.' * int((nx - left - f.body.getlength(title) - 40) / f.body.getlength('.'))
        d.text((left + f.body.getlength(title) + 20, ty), dots, font=f.body, fill=0)


def draw_notes(d, layout, notes, left):
    f = layout.f
    lines = [line for _, ls in notes for line in ls]
    top = PAGE[1] - MARGIN_BOTTOM - NOTE_LINE_H * len(lines)
    d.line([(left, top - NOTE_GAP // 2), (left + layout.width // 3, top - NOTE_GAP // 2)], fill=0, width=2)
    for n, line in enumerate(lines):
        d.text((left, top + n * NOTE_LINE_H), line, font=f.small, fill=0)


def sideways_body(img):
    # The body turns, and the strips of the running head and the page number stay as they are.
    top, bottom = MARGIN_TOP - 40, img.height - MARGIN_BOTTOM + 60
    body = img.crop((0, top, img.width, bottom)).rotate(90, expand=True, fillcolor=255)
    scale = min(img.width / body.width, (bottom - top) / body.height)
    body = body.resize((round(body.width * scale), round(body.height * scale)), Image.LANCZOS)
    out = img.copy()
    out.paste(255, (0, top, img.width, bottom))
    out.paste(body, ((img.width - body.width) // 2, top + (bottom - top - body.height) // 2))
    return out


def scribble_page(rng):
    # Lines of strokes without letters, as a page of handwriting, which OCR cannot read and the book keeps as a picture.
    img = Image.new('L', PAGE, 255)
    d = ImageDraw.Draw(img)
    for row in range(22):
        y, x = 260 + row * 90, 180
        while x < PAGE[0] - 220:
            pts = [(x + i * 6, y + rng.randint(-25, 25)) for i in range(rng.randint(5, 25))]
            d.line(pts, fill=0, width=4)
            x = pts[-1][0] + rng.randint(20, 60)
    return img


def draw_page(layout, items, number, header, rng, notes=(), footer=''):
    img = Image.new('L', PAGE, 255)
    d = ImageDraw.Draw(img)
    left = MARGIN_IN if number % 2 else MARGIN_OUT
    f = layout.f
    kinds = {item[0] for item, _ in items}
    # A chapter start, a contents page and a blank page have no running head; a blank page and the contents have no page number.
    if number > 1 and not kinds & {'chapter', 'contents', 'blank'}:
        hw = f.small.getlength(header)
        d.text((left + (layout.width - hw) / 2, MARGIN_TOP - 120), header, font=f.small, fill=0)
    if not kinds & {'contents', 'blank'}:
        num, foot_y = str(number), PAGE[1] - MARGIN_BOTTOM + 110
        if footer:
            # A footer with the series name and the page number at the outer edge, as some printed series have.
            fw, nw = f.small.getlength(footer), f.small.getlength(num)
            if number % 2:
                d.text((left + layout.width - nw, foot_y), num, font=f.small, fill=0)
                d.text((left + layout.width - nw - 60 - fw, foot_y), footer, font=f.small, fill=0)
            else:
                d.text((left, foot_y), num, font=f.small, fill=0)
                d.text((left + nw + 60, foot_y), footer, font=f.small, fill=0)
        else:
            d.text((left + (layout.width - f.small.getlength(num)) / 2, foot_y), num, font=f.small, fill=0)
    if notes:
        draw_notes(d, layout, notes, left)
    for item, y in items:
        if item[0] in ('center', 'chapter'):
            _, text, font = item
            d.text((left + (layout.width - font.getlength(text)) / 2, y), text, font=font, fill=0)
        elif item[0] == 'pic':
            img.paste(draw_picture(item[1], (int(layout.width), PICTURE_H - 60)), (left, y + 30))
        elif item[0] == 'table':
            draw_table(d, f, item, left, layout.width, y)
        elif item[0] == 'contents':
            draw_contents(d, layout, left, y)
        elif item[0] == 'left':
            _, indent, words, justify = item
            x = left + indent
            if justify and len(words) > 1:
                gap = (layout.width - indent - sum(layout.ww(w) for w in words)) / (len(words) - 1)
            else:
                gap = f.body.getlength(' ')
            for w in words:
                for text, style in w:
                    # A footnote mark stands above the line.
                    d.text((x, y - 10 if style == 'n' else y), text, font=f.style(style), fill=0)
                    x += f.style(style).getlength(text)
                x += gap
    # A scan is a little rotated, blurred and noisy; all random values come from the seed, so each run is the same.
    img = img.rotate(rng.uniform(-0.6, 0.6), resample=Image.BICUBIC, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 0.9)))
    noise = Image.frombytes('L', PAGE, rng.randbytes(PAGE[0] * PAGE[1])).point(lambda v: 96 + v // 4)
    img = Image.blend(img, noise, 0.12)
    return img.point(lambda v: 255 if v > 200 else v)


def tessdata(lang, cache):
    # The same pinned model that the plugin downloads, so that the searchable PDF has a realistic text layer.
    with open(os.path.join(ROOT, 'tessdata_fast.json'), encoding='utf-8') as f:
        data = json.load(f)
    entry = data['languages'][lang]
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, lang + '.traineddata')
    if not os.path.exists(path):
        urllib.request.urlretrieve(entry['url'], path + '.part')
        os.replace(path + '.part', path)
    with open(path, 'rb') as f:
        if hashlib.sha256(f.read()).hexdigest() != entry['sha256']:
            sys.exit('SHA-256 of %s does not match tessdata_fast.json' % path)
    return cache


def without_text(data, pages):
    # Removes the text layer of these pages of a Tesseract PDF; each stream keeps its length, so the offsets of the file stay right.
    count = 0

    def page(m):
        nonlocal count
        start, size = m.end(), int(m.group(1))
        try:
            content = zlib.decompress(data[start:start + size])
        except zlib.error:
            return
        # Each page draws its scan first; an empty page has no text after it.
        if b'/Im1 Do Q\n' not in content:
            return
        count += 1
        if count in pages and b'\nBT\n' in content:
            new = zlib.compress(content[:content.index(b'\nBT\n') + 1], 9)
            out[start:start + size] = new + b'\n' * (size - len(new))
    out = bytearray(data)
    for m in re.finditer(rb'/Length (\d+)[^>]*>>\s*stream\n', data):
        page(m)
    return bytes(out), count


def main():
    ap = argparse.ArgumentParser(description='Make the PDF files of the e2e test.')
    ap.add_argument('out')
    ap.add_argument('--corpus', default=os.path.join(HERE, 'corpus'))
    ap.add_argument('--tessdata-cache', default=os.path.expanduser('~/.cache/pdf-ocr-e2e/tessdata'))
    ap.add_argument('--seed', type=int, default=7)
    args = ap.parse_args()
    import pyphen
    fonts = Fonts()
    with open(os.path.join(args.corpus, 'corpus.json'), encoding='utf-8') as f:
        corpus = json.load(f)['texts']
    tdir = tessdata('lit', args.tessdata_cache)
    tessdata('eng', args.tessdata_cache)
    os.makedirs(args.out, exist_ok=True)
    for entry in corpus:
        name = entry['file'].rsplit('.', 1)[0]
        blocks = read_text(os.path.join(args.corpus, entry['file']))
        notes = {b['mark']: b['lines'][0] for b in blocks if b['kind'] == 'note'}
        layout = Layout(fonts, pyphen.Pyphen(lang='lt_LT') if entry['kind'] != 'verse' else None, entry['kind'], notes)
        header, footer = entry.get('header', entry['author']), entry.get('footer', '')
        for b in blocks:
            kind = b['kind']
            if kind == 'head':
                layout.heading(b['lines'][0])
            elif kind == 'para':
                layout.paragraph(b['raw'])
            elif kind == 'pic':
                layout.picture(b['name'], b['inside'])
            elif kind == 'table':
                layout.table(b['rows'], b['style'])
            elif kind == 'blank page':
                layout.blank()
            elif kind == 'contents page':
                layout.contents()
        if not layout.pages[-1]:
            layout.pages.pop()
            layout.page_notes.pop()
        rng = random.Random('%s-%d' % (name, args.seed))
        work = os.path.join(args.out, name)
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        pages = []
        for i, items in enumerate(layout.pages, 1):
            img = draw_page(layout, items, i, header, rng, layout.page_notes[i - 1], footer)
            path = os.path.join(work, 'p%03d.png' % i)
            img.save(path, dpi=(DPI, DPI))
            pages.append(path)
        imgs = [Image.open(p) for p in pages]
        imgs[0].save(os.path.join(args.out, name + '-scan.pdf'), save_all=True, append_images=imgs[1:], resolution=DPI)
        with open(os.path.join(work, 'pages.txt'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(pages) + '\n')
        subprocess.run(['tesseract', os.path.join(work, 'pages.txt'), os.path.join(args.out, name + '-searchable'),
                        '--tessdata-dir', tdir, '-l', 'lit', '-c', 'tessedit_create_pdf=1', '-c', 'tessedit_create_txt=0'],
                       check=True, capture_output=True)
        if entry['kind'] == 'book':
            # A turned page and a page of handwriting at the end, so that the page numbers stay the same.
            turns = {MIXED_TURNED: lambda img: img.rotate(180, fillcolor=255), MIXED_SIDEWAYS: sideways_body}
            mixed = [turns.get(i, lambda img: img)(img) for i, img in enumerate(imgs, 1)]
            mixed.append(scribble_page(rng))
            mixed[0].save(os.path.join(args.out, name + '-mixed.pdf'), save_all=True, append_images=mixed[1:], resolution=DPI)
            with open(os.path.join(args.out, name + '-searchable.pdf'), 'rb') as f:
                partial, count = without_text(f.read(), PARTIAL_SCANS)
            # Another format of the Tesseract PDF would leave the text, and the test would then check nothing.
            if count != len(pages):
                sys.exit('%d page scans in the searchable PDF, but the book has %d pages' % (count, len(pages)))
            with open(os.path.join(args.out, name + '-partial.pdf'), 'wb') as f:
                f.write(partial)
            # An old library scan often has a text layer from an English OCR model, without the Lithuanian letters.
            subprocess.run(['tesseract', os.path.join(work, 'pages.txt'), os.path.join(args.out, name + '-nodiac'),
                            '--tessdata-dir', tdir, '-l', 'eng', '-c', 'tessedit_create_pdf=1', '-c', 'tessedit_create_txt=0'],
                           check=True, capture_output=True)
        with open(os.path.join(args.out, name + '.json'), 'w', encoding='utf-8') as f:
            json.dump({'kind': entry['kind'], 'header': header, 'footer': footer, 'pages': len(pages), 'chapters': [t for t, _ in layout.chapters],
                       'blocks': [{k: v for k, v in b.items() if k != 'raw'} for b in blocks if b['kind'] in ('head', 'para', 'pic', 'table', 'note')]},
                      f, ensure_ascii=False, indent=1)
        shutil.copyfile(os.path.join(args.corpus, entry['file']), os.path.join(args.out, name + '.md'))
        print('%s: %d pages' % (name, len(pages)))


if __name__ == '__main__':
    main()
