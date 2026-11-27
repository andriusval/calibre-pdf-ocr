#!/usr/bin/env python3
# CI check for ocr_models.json: each pinned file exists with its SHA-256, and each OCR language has a model.
import ast
import hashlib
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL_RE = re.compile(r'^https://huggingface\.co/(?P<repo>[^/]+/[^/]+)/resolve/(?P<rev>[0-9a-f]{40})/(?P<path>.+)$')


def get(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def ocr_models_of_plugin():
    # __init__.py imports calibre, so the tuple comes from the source text.
    with open(os.path.join(ROOT, '__init__.py'), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'OCR_MODELS':
            return ast.literal_eval(node.value)
    sys.exit('__init__.py has no OCR_MODELS')


def check(model, trees, heads):
    m = URL_RE.match(model['url'])
    if not m:
        return f"not pinned to a commit: {model['url']}"
    repo, rev, path = m['repo'], m['rev'], m['path']
    folder = path.rsplit('/', 1)[0] if '/' in path else ''
    key = (repo, rev, folder)
    if key not in trees:
        url = f'https://huggingface.co/api/models/{repo}/tree/{rev}' + (f'/{folder}' if folder else '')
        trees[key] = {f['path']: f for f in json.loads(get(url))}
    entry = trees[key].get(path)
    if entry is None:
        return f'missing at {rev[:7]}: {repo}/{path}'
    # Large files are in Git LFS, whose oid is the SHA-256, so only small files need a download.
    digest = entry['lfs']['oid'] if entry.get('lfs') else hashlib.sha256(get(model['url'])).hexdigest()
    if digest != model['sha256']:
        return f'SHA-256 mismatch: {repo}/{path}'
    size = entry['lfs']['size'] if entry.get('lfs') else entry['size']
    if size != model.get('size'):
        return f"size mismatch: {repo}/{path}: {size} on HuggingFace, {model.get('size')} in ocr_models.json"
    if repo not in heads:
        heads[repo] = json.loads(get(f'https://huggingface.co/api/models/{repo}'))['sha']
    return None


def main():
    with open(os.path.join(ROOT, 'ocr_models.json'), encoding='utf-8') as f:
        manifest = json.load(f)
    errors, trees, heads = [], {}, {}
    missing = sorted(set(ocr_models_of_plugin()) - set(manifest['languages']))
    if missing:
        errors.append(f"OCR_MODELS without an entry in ocr_models.json: {', '.join(missing)}")
    models = [('det', manifest['det'])]
    models += [(f'{lang}/{kind}', model) for lang, files in sorted(manifest['languages'].items())
               for kind, model in sorted(files.items())]
    for name, model in models:
        problem = check(model, trees, heads)
        print(f"{name:16} {'OK' if problem is None else problem}")
        if problem:
            errors.append(problem)
    for repo, head in sorted(heads.items()):
        pinned = {URL_RE.match(m['url'])['rev'] for _, m in models if f'/{repo}/' in m['url']}
        if head not in pinned:
            print(f'::notice::{repo} has new commits on main ({head[:7]}); the plugin keeps {", ".join(r[:7] for r in sorted(pinned))}')
    if errors:
        sys.exit('\n'.join(errors))


if __name__ == '__main__':
    main()
