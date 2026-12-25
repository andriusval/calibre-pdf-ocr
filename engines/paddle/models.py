# The PaddleOCR models of each language and their download, and the ONNX Runtime library of calibre.

import glob
import json
import os
import sys
import zipfile

# Map ISO 639-1 language codes to PaddleOCR language folders
LANG_TO_OCR = {
    'lt': 'latin', 'lv': 'latin', 'et': 'latin',
    'pl': 'latin', 'cs': 'latin', 'sk': 'latin',
    'hr': 'latin', 'sl': 'latin',
    'ro': 'latin', 'hu': 'latin',
    'de': 'latin', 'fr': 'latin', 'es': 'latin',
    'it': 'latin', 'pt': 'latin', 'nl': 'latin',
    'sv': 'latin', 'da': 'latin', 'no': 'latin', 'fi': 'latin',
    'tr': 'latin', 'id': 'latin', 'ms': 'latin',
    # The PP-OCRv6 file is the same for English, Chinese and Japanese, so one download is enough.
    'en': 'latin', 'zh': 'latin', 'ja': 'latin',
    'ru': 'eslav', 'uk': 'eslav', 'be': 'eslav', 'bg': 'cyrillic', 'sr': 'cyrillic',
    'ko': 'korean', 'ar': 'arabic',
    'hi': 'hindi', 'ta': 'tamil', 'te': 'telugu',
    'th': 'thai', 'el': 'greek',
}

# No PaddleOCR model has the Vietnamese letters with two marks, such as "ế", so Tesseract reads these books.
NOT_READ = ('vi',)

# calibre 8.x has ONNX Runtime 1.22, and with it the process crashes at its end after an OCR conversion.
MIN_CALIBRE = (9, 0, 0)
OLD_CALIBRE = 'PaddleOCR needs calibre 9.0 or newer'


def supported():
    from calibre.constants import numeric_version
    return numeric_version >= MIN_CALIBRE


def ocr_model_for(lang_code):
    return LANG_TO_OCR.get((lang_code or '').lower(), 'latin')


def model_version(lang_folder):
    # The Convert dialog shows the version without a read of ocr_models.json, and a unit test compares the two.
    return 'PP-OCRv6' if lang_folder == 'latin' else 'PP-OCRv5'


def onnxruntime_paths():
    if sys.platform == 'win32':
        app_dir = getattr(sys, 'app_dir', None)
        if app_dir:
            yield os.path.join(app_dir, 'app', 'bin', 'onnxruntime.dll')
    elif sys.platform == 'darwin':
        fw = getattr(sys, 'frameworks_dir', None)
        if fw:
            yield from sorted(glob.glob(os.path.join(fw, 'libonnxruntime*.dylib')))
    else:
        bases = {os.path.dirname(sys.executable)}
        for attr in ('frozen_path', 'executables_location'):
            if getattr(sys, attr, None):
                bases.add(getattr(sys, attr))
        for base in sorted(bases):
            yield from sorted(glob.glob(os.path.join(base, 'lib', 'libonnxruntime.so*')))


def _ocr_manifest(plugin_path):
    # ocr_models.json pins each model to a HuggingFace commit and a SHA-256.
    with zipfile.ZipFile(plugin_path) as z:
        return json.loads(z.read('ocr_models.json').decode('utf-8'))


def model_hashes(plugin_path, lang_folder):
    from calibre_plugins.pdf_ocr.report import short_sha
    manifest = _ocr_manifest(plugin_path)
    return f"det {short_sha(manifest['det']['sha256'])}, rec {short_sha(manifest['languages'][lang_folder]['rec']['sha256'])} (SHA-256)"


def paddle_dict(yml_text):
    # Returns the characters of character_dict in a PaddleOCR inference.yml, one for each line as in a dict.txt.
    lines = yml_text.splitlines()
    start = next(n for n, line in enumerate(lines) if line.strip() == 'character_dict:') + 1
    chars = []
    for line in lines[start:]:
        if not line.lstrip().startswith('- '):
            # The list ends at the next key; a blank line is not in the list.
            if line.strip():
                break
            continue
        value = line.lstrip()[2:]
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = json.loads(value)
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1].replace("''", "'")
        chars.append(value)
    return chars


def models_installed(lang_code):
    # Tells without network if the models of a language are on the disk.
    from calibre.utils.config import config_dir
    # The Convert dialog asks this too, so it makes no folder.
    folder = os.path.join(config_dir, 'plugins', 'pdf_ocr_deps', 'ocr_models')
    return all(os.path.exists(os.path.join(folder, *path)) for path in
               (('det.onnx',), (ocr_model_for(lang_code), 'rec.onnx'), (ocr_model_for(lang_code), 'inference.yml')))


def ocr_model_paths(plugin_path, lang_folder, log, search=True):
    # Returns the (det, rec, dict) paths and downloads a missing file.
    from calibre_plugins.pdf_ocr.downloads import download, deps_dir
    manifest = _ocr_manifest(plugin_path)
    lang = manifest['languages'].get(lang_folder)
    if lang is None:
        raise LookupError(f'PDF OCR: ocr_models.json has no OCR model for {lang_folder}')
    # A read of lines that are found already needs no search model.
    det = download(manifest['det'], os.path.join(deps_dir('ocr_models'), 'det.onnx'), log, 'a PaddleOCR model') if search else None
    lang_dir = deps_dir('ocr_models', lang_folder)
    rec = download(lang['rec'], os.path.join(lang_dir, 'rec.onnx'), log, 'a PaddleOCR model')
    # PaddlePaddle gives the characters of a model only in its inference.yml, so the plugin writes the dict.txt from it.
    yml = download(lang['dict'], os.path.join(lang_dir, 'inference.yml'), log, 'a PaddleOCR model')
    dic = os.path.join(lang_dir, 'dict.txt')
    if not os.path.exists(dic) or os.path.getmtime(dic) < os.path.getmtime(yml):
        with open(yml, encoding='utf-8') as f:
            chars = paddle_dict(f.read())
        tmp = dic + '.tmp-%d' % os.getpid()
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(chars) + '\n')
        os.replace(tmp, dic)
    return det, rec, dic

