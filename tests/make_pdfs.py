#!/usr/bin/env python3
# Renders the texts of tests/corpus as book pages with scan defects, and writes scanned and searchable PDF files for the e2e test.
import argparse
import glob
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import urllib.request

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DPI = 300
PAGE = (1748, 2480)  # A5 at 300 DPI
MARGIN_IN, MARGIN_OUT, MARGIN_TOP, MARGIN_BOTTOM = 230, 180, 260, 290
FONT_DIRS = ('/usr/share/fonts', os.path.expanduser('~/.local/share/fonts'), os.environ.get('CONDA_PREFIX', '/nonexistent') + '/fonts')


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


def read_text(path):
    # A block is a heading ("# ") or a paragraph; a verse paragraph keeps its lines.
    blocks = []
    for chunk in open(path, encoding='utf-8').read().split('\n\n'):
        chunk = chunk.strip('\n')
        if not chunk:
            continue
        if chunk.startswith('# '):
            blocks.append(('head', [chunk[2:].strip()]))
        else:
            blocks.append(('para', chunk.split('\n')))
    return blocks


class Layout:
    def __init__(self, fonts, hyphenator, kind):
        self.f, self.hy, self.kind = fonts, hyphenator, kind
        self.width = PAGE[0] - MARGIN_IN - MARGIN_OUT
        self.line_h = 58
        self.pages = [[]]  # each item: (kind, x_offset, y, words or text, justify)
        self.y = MARGIN_TOP

    def w(self, s, font=None):
        return (font or self.f.body).getlength(s)

    def new_page(self):
        self.pages.append([])
        self.y = MARGIN_TOP

    def emit(self, item, height):
        if self.y + height > PAGE[1] - MARGIN_BOTTOM:
            self.new_page()
        self.pages[-1].append((item, self.y))
        self.y += height

    def heading(self, text):
        if self.pages[-1]:
            self.y += self.line_h
        self.emit(('center', text, self.f.head), 80)
        self.y += self.line_h

    def split_word(self, word, room):
        # The longest hyphenated start of the word that fits in the room, as a printed book has it.
        best = None
        for left, right in self.hy.iterate(word):
            if len(left) >= 2 and len(right) >= 2 and self.w(left + '-') <= room:
                best = (left + '-', right)
                break
        return best

    def wrap(self, words, first_indent):
        lines, cur, indent = [], [], first_indent
        while words:
            word = words.pop(0)
            trial = ' '.join(cur + [word])
            if self.w(trial) + indent <= self.width:
                cur.append(word)
                continue
            room = self.width - indent - self.w(' '.join(cur) + ' ') if cur else self.width - indent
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
                for indent, words, _ in self.wrap(line.split(), 0):
                    self.emit(('left', indent, words, False), self.line_h)
            self.y += self.line_h // 2
            return
        for indent, words, justify in self.wrap(' '.join(lines).split(), 66):
            self.emit(('left', indent, words, justify), self.line_h)


def draw_page(layout, items, number, header, rng):
    img = Image.new('L', PAGE, 255)
    d = ImageDraw.Draw(img)
    left = MARGIN_IN if number % 2 else MARGIN_OUT
    f = layout.f
    if number > 1:
        hw = f.small.getlength(header)
        d.text((left + (layout.width - hw) / 2, MARGIN_TOP - 120), header, font=f.small, fill=0)
    num = str(number)
    d.text((left + (layout.width - f.small.getlength(num)) / 2, PAGE[1] - MARGIN_BOTTOM + 110), num, font=f.small, fill=0)
    for item, y in items:
        if item[0] == 'center':
            _, text, font = item
            d.text((left + (layout.width - font.getlength(text)) / 2, y), text, font=font, fill=0)
            continue
        _, indent, words, justify = item
        x = left + indent
        if justify and len(words) > 1:
            gap = (layout.width - indent - sum(f.body.getlength(w) for w in words)) / (len(words) - 1)
        else:
            gap = f.body.getlength(' ')
        for w in words:
            d.text((x, y), w, font=f.body, fill=0)
            x += f.body.getlength(w) + gap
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
    os.makedirs(args.out, exist_ok=True)
    for entry in corpus:
        name = entry['file'].rsplit('.', 1)[0]
        blocks = read_text(os.path.join(args.corpus, entry['file']))
        layout = Layout(fonts, pyphen.Pyphen(lang='lt_LT') if entry['kind'] == 'prose' else None, entry['kind'])
        for kind, lines in blocks:
            layout.heading(lines[0]) if kind == 'head' else layout.paragraph(lines)
        rng = random.Random('%s-%d' % (name, args.seed))
        work = os.path.join(args.out, name)
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        pages = []
        for i, items in enumerate(layout.pages, 1):
            img = draw_page(layout, items, i, entry['author'], rng)
            path = os.path.join(work, 'p%03d.png' % i)
            img.save(path, dpi=(DPI, DPI))
            pages.append(path)
        imgs = [Image.open(p) for p in pages]
        imgs[0].save(os.path.join(args.out, name + '-scan.pdf'), save_all=True, append_images=imgs[1:], resolution=DPI)
        with open(os.path.join(work, 'pages.txt'), 'w') as f:
            f.write('\n'.join(pages) + '\n')
        subprocess.run(['tesseract', os.path.join(work, 'pages.txt'), os.path.join(args.out, name + '-searchable'),
                        '--tessdata-dir', tdir, '-l', 'lit', '-c', 'tessedit_create_pdf=1', '-c', 'tessedit_create_txt=0'],
                       check=True, capture_output=True)
        with open(os.path.join(args.out, name + '.json'), 'w', encoding='utf-8') as f:
            json.dump({'kind': entry['kind'], 'header': entry['author'], 'pages': len(pages),
                       'blocks': [{'kind': k, 'lines': ls} for k, ls in blocks]}, f, ensure_ascii=False, indent=1)
        print('%s: %d pages' % (name, len(pages)))


if __name__ == '__main__':
    main()
