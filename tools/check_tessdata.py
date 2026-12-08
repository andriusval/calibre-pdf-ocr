#!/usr/bin/env python3
# Makes or checks tessdata_fast.json and tessdata_best.json: each Tesseract model pinned to a commit with its SHA-256.
import ast
import hashlib
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VARIANTS = ('fast', 'best')
URL = 'https://raw.githubusercontent.com/{repo}/{rev}/{lang}.traineddata'


def repo(variant):
    return f'tesseract-ocr/tessdata_{variant}'


def manifest_path(variant):
    return os.path.join(ROOT, f'tessdata_{variant}.json')


def get(url):
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def plugin_languages():
    # binary.py imports calibre, so the language table comes from the source text.
    with open(os.path.join(ROOT, 'engines', 'tesseract', 'binary.py'), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'LANG_TO_TESS':
            # The osd model finds the script of a book without a language and the rotation of a page.
            return sorted(set(ast.literal_eval(node.value).values()) | {'osd'})
    sys.exit('engines/tesseract/binary.py has no LANG_TO_TESS')


def entry(variant, rev, lang):
    url = URL.format(repo=repo(variant), rev=rev, lang=lang)
    data = get(url)
    return {'url': url, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}


def update(variant, rev):
    langs = {lang: entry(variant, rev, lang) for lang in plugin_languages()}
    with open(manifest_path(variant), 'w', encoding='utf-8') as f:
        json.dump({'source': f'https://github.com/{repo(variant)}/tree/{rev}', 'languages': langs}, f, indent=2)
        f.write('\n')
    print(f'tessdata_{variant}.json: {len(langs)} languages from {repo(variant)}@{rev}')


def remote_size(url):
    req = urllib.request.Request(url, method='HEAD')
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers.get('Content-Length', -1))


def check(variant, full):
    # The default check reads only the sizes; --full downloads every model to check its SHA-256.
    with open(manifest_path(variant), encoding='utf-8') as f:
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
        print(f'{variant}: {e}')
    print(f"tessdata_{variant}: {len(manifest['languages'])} languages checked ({'full' if full else 'sizes'}), "
          f"{len(errors)} errors")
    return len(errors)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--update' and sys.argv[2] in VARIANTS:
        update(sys.argv[2], sys.argv[3])
    elif len(sys.argv) > 1 and sys.argv[1] == '--update':
        sys.exit('usage: check_tessdata.py --update fast|best <commit>')
    else:
        full = '--full' in sys.argv[1:]
        sys.exit(1 if sum(check(v, full) for v in VARIANTS) else 0)
