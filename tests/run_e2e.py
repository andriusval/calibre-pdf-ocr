#!/usr/bin/env python3
# Converts the PDF files of make_pdfs.py with calibre and the plugin, and compares the books with the source texts.
import argparse
import glob
import html.parser
import json
import os
import re
import subprocess
import sys
import zipfile

from rapidfuzz.distance import Levenshtein

HERE = os.path.dirname(os.path.abspath(__file__))
# A plain hyphen is not here, because a block that ends with a line-end hyphen is a split paragraph.
SENTENCE_END = re.compile(r'[.!?…:;”"»)\]–—]$')
NUMBER = re.compile(r'\b\d{1,3}\b')
HYPHEN_SPLIT = re.compile(r'\b[^\W\d_]{2,}- [^\W\d_]{2,}\b')
CASES = (
    ('scan', 'tesseract', []),
    ('searchable', 'tesseract', []),
    ('searchable', 'tesseract', ['--pdf-ocr-force-ocr']),
)


class Blocks(html.parser.HTMLParser):
    # Collects the text of each block element of the book; a line break stays a newline.
    BLOCK = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'blockquote', 'pre'}

    def __init__(self):
        super().__init__()
        self.blocks, self.cur = [], []

    def flush(self):
        text = re.sub(r'[ \t ]+', ' ', ''.join(self.cur)).strip(' ')
        text = '\n'.join(x.strip() for x in text.split('\n') if x.strip())
        if text:
            self.blocks.append(text)
        self.cur = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCK:
            self.flush()
        elif tag == 'br':
            self.cur.append('\n')

    def handle_endtag(self, tag):
        if tag in self.BLOCK:
            self.flush()

    def handle_data(self, data):
        self.cur.append(data.replace('\n', ' '))


def book_blocks(htmlz):
    with zipfile.ZipFile(htmlz) as z:
        name = next(n for n in z.namelist() if n.endswith('.html'))
        p = Blocks()
        p.feed(z.read(name).decode('utf-8'))
        p.flush()
    return p.blocks


def words(text):
    # OCR reads the dash and quote marks in different forms, which are not errors of the text.
    text = re.sub('[‒–—―−]', '-', text)
    text = re.sub('[“”„‟«»]', '"', text)
    return re.sub(r'\s+', ' ', text).strip()


def metrics(expected, blocks, stem):
    exp_text = words(' '.join(' '.join(b['lines']) for b in expected['blocks']))
    header, kind = expected['header'], expected['kind']
    # calibre puts the file name as the title at the start of the book.
    blocks = [b for b in blocks if b.strip() != stem]
    body = [b for b in blocks if b.strip() != header and not re.fullmatch(r'\d{1,3}', b.strip())]
    got_text = words(' '.join(body))
    m = {
        'cer': Levenshtein.normalized_distance(exp_text, got_text) * 100,
        'wer': Levenshtein.normalized_distance(exp_text.split(), got_text.split()) * 100,
        # A page number that calibre joins into a paragraph is a number that the source text does not have.
        'headers': sum(b.count(header) for b in blocks) + max(0, len(NUMBER.findall(got_text)) - len(NUMBER.findall(exp_text))),
        'hyphen_splits': len(HYPHEN_SPLIT.findall(got_text)) - len(HYPHEN_SPLIT.findall(exp_text)),
    }
    if kind == 'prose':
        paras = [b for b in expected['blocks'] if b['kind'] == 'para']
        m['paragraphs'] = '%d/%d' % (len(body), len(expected['blocks']))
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


def main():
    ap = argparse.ArgumentParser(description='Run the e2e test of the plugin.')
    ap.add_argument('pdfs', help='the output folder of make_pdfs.py')
    ap.add_argument('--calibre', default='', help='the folder of ebook-convert, if it is not in PATH')
    ap.add_argument('--plugin', required=True, help='the plugin zip')
    ap.add_argument('--work', default='e2e-work')
    ap.add_argument('--limits', default=os.path.join(HERE, 'e2e_limits.json'))
    ap.add_argument('--report', help='append a Markdown report to this file')
    args = ap.parse_args()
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
        for variant, engine, extra in CASES:
            pdf = os.path.join(args.pdfs, '%s-%s.pdf' % (name, variant))
            case = '%s %s %s%s' % (name, variant, engine, ' force' if extra else '')
            out = os.path.join(args.work, case.replace(' ', '_') + '.htmlz')
            cmd = [tool('ebook-convert'), pdf, out, '--pdf-ocr-engine', engine, '--pdf-ocr-language', 'lt'] + extra
            r = subprocess.run(cmd, env=env, capture_output=True, text=True)
            with open(out[:-6] + '.log', 'w', encoding='utf-8') as f:
                f.write(r.stdout + r.stderr)
            if r.returncode:
                failed.append('%s: ebook-convert failed, see %s.log' % (case, out[:-6]))
                continue
            route = re.search(r'route[^\n]*', r.stdout + r.stderr, re.I)
            try:
                m = metrics(expected, book_blocks(out), os.path.basename(pdf)[:-4])
            except Exception as e:
                failed.append('%s: cannot read the book: %r' % (case, e))
                continue
            suffix = '%s%s' % (variant, ' force' if extra else '')
            # A limit for one text overrides the limit for its kind of text.
            case_limits = dict(limits.get('%s %s' % (expected['kind'], suffix), {}), **limits.get('%s %s' % (name, suffix), {}))
            bad = check(m, case_limits)
            failed += ['%s: %s' % (case, b) for b in bad]
            rows.append((case, m, route.group(0)[:60] if route else '?', 'FAIL' if bad else 'ok'))
    keys = ['cer', 'wer', 'split_paragraphs', 'lost_paragraphs', 'paragraphs', 'verse_lines', 'hyphen_splits', 'headers']
    lines = ['| Case | ' + ' | '.join(keys) + ' | Result |', '|---|' + '---|' * (len(keys) + 1)]
    for case, m, route, res in rows:
        cells = [('%.1f' % m[k]) if isinstance(m.get(k), float) else str(m.get(k, '')) for k in keys]
        lines.append('| %s | %s | %s |' % (case, ' | '.join(cells), res))
    report = '\n'.join(['## PDF OCR e2e test', ''] + lines + [''] + ['- ' + f for f in failed]) + '\n'
    print(report)
    if args.report:
        with open(args.report, 'a', encoding='utf-8') as f:
            f.write(report)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
