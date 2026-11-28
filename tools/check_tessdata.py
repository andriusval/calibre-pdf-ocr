#!/usr/bin/env python3
# Makes or checks tessdata.json: each Tesseract language model pinned to a tessdata_best commit with its SHA-256.
import ast
import hashlib
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = 'tesseract-ocr/tessdata_best'
URL = 'https://raw.githubusercontent.com/{repo}/{rev}/{lang}.traineddata'


def get(url):
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def plugin_languages():
    # tesseract.py imports calibre, so the language table comes from the source text.
    with open(os.path.join(ROOT, 'tesseract.py'), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'LANG_TO_TESS':
            return sorted(set(ast.literal_eval(node.value).values()))
    sys.exit('tesseract.py has no LANG_TO_TESS')


def entry(rev, lang):
    url = URL.format(repo=REPO, rev=rev, lang=lang)
    data = get(url)
    return {'url': url, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}


def update(rev):
    langs = {lang: entry(rev, lang) for lang in plugin_languages()}
    with open(os.path.join(ROOT, 'tessdata.json'), 'w', encoding='utf-8') as f:
        json.dump({'source': f'https://github.com/{REPO}/tree/{rev}', 'languages': langs}, f, indent=2)
        f.write('\n')
    print(f'tessdata.json: {len(langs)} languages from {REPO}@{rev}')


def remote_size(url):
    req = urllib.request.Request(url, method='HEAD')
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers.get('Content-Length', -1))


def check(full):
    # The default check reads only the sizes; --full downloads every model (about 440 MB) to check its SHA-256.
    with open(os.path.join(ROOT, 'tessdata.json'), encoding='utf-8') as f:
        manifest = json.load(f)
    errors = [f'{lang}: no entry' for lang in plugin_languages() if lang not in manifest['languages']]
    for lang, model in sorted(manifest['languages'].items()):
        if full:
            data = get(model['url'])
            ok = hashlib.sha256(data).hexdigest() == model['sha256'] and len(data) == model['size']
        else:
            ok = remote_size(model['url']) == model['size']
        if not ok:
            errors.append(f"{lang}: {'SHA-256 or size' if full else 'size'} differs from {model['url']}")
    for e in errors:
        print(e)
    print(f"{len(manifest['languages'])} languages checked ({'full' if full else 'sizes'}), {len(errors)} errors")
    return 1 if errors else 0


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--update':
        update(sys.argv[2])
    else:
        sys.exit(check('--full' in sys.argv[1:]))
