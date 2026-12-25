# The Tesseract program and its language models: the search, the Windows download and the model download.

import glob
import json
import os
import re
import shutil
import zipfile
from calibre_plugins.pdf_ocr.page.common import run_tool

# Book language (ISO 639-1) to the Tesseract language model.
LANG_TO_TESS = {
    'lt': 'lit', 'lv': 'lav', 'et': 'est', 'pl': 'pol', 'cs': 'ces', 'sk': 'slk', 'sl': 'slv',
    'hr': 'hrv', 'sr': 'srp', 'bs': 'bos', 'mk': 'mkd', 'bg': 'bul', 'ru': 'rus', 'uk': 'ukr',
    'be': 'bel', 'de': 'deu', 'fr': 'fra', 'es': 'spa', 'it': 'ita', 'pt': 'por', 'ca': 'cat',
    'nl': 'nld', 'sv': 'swe', 'da': 'dan', 'no': 'nor', 'nb': 'nor', 'nn': 'nor', 'fi': 'fin',
    'is': 'isl', 'hu': 'hun', 'ro': 'ron', 'tr': 'tur', 'el': 'ell', 'en': 'eng', 'ga': 'gle',
    'la': 'lat', 'eo': 'epo', 'vi': 'vie', 'ar': 'ara', 'he': 'heb', 'hi': 'hin', 'ta': 'tam',
    'te': 'tel', 'th': 'tha', 'zh': 'chi_sim', 'ja': 'jpn', 'ko': 'kor',
}
DEFAULT_LANG = 'eng'
MIN_VERSION = 4
# Tesseract before 5.5 drops some text lines on each read, so on Windows the plugin prefers its own newer build.
RECOMMENDED_VERSION = (5, 5)
# The Tesseract zip is about 40 MB, so a second conversion waits longer for it than for a dictionary.
TESSERACT_LOCK_WAIT = 300
WINDOWS_DIRS = (r'C:\Program Files\Tesseract-OCR', r'C:\Program Files (x86)\Tesseract-OCR')
MAC_DIRS = ('/opt/homebrew/bin', '/usr/local/bin')
VERSION_RE = re.compile(r'tesseract\s+v?((\d+)\.(\d+)\S*)', re.I)
_found = {}
_outputs = {}


def tesseract_output(tess, flag):
    # The engine choice, the model search and the OCR cache all ask for the version and the models, and the answer stays the same.
    if (tess, flag) not in _outputs:
        _outputs[(tess, flag)] = run_tool([tess, flag]).decode('utf-8', 'replace')
    return _outputs[(tess, flag)]


def program_version(path):
    try:
        out = tesseract_output(path, '--version')
    except (OSError, RuntimeError):
        return None
    m = VERSION_RE.search(out)
    # The full version, for example 5.4.0.20240606, goes into the report of the conversion.
    return (int(m.group(2)), int(m.group(3)), m.group(1)) if m else None


def _candidates(setting):
    from calibre.constants import ismacos, iswindows
    exe = 'tesseract.exe' if iswindows else 'tesseract'
    if setting:
        # A bare program name, such as "tesseract", is looked up in PATH.
        setting = os.path.expanduser(setting)
        if os.path.isdir(setting):
            setting = os.path.join(setting, exe)
        yield shutil.which(setting) or setting
    found = shutil.which('tesseract')
    if found:
        yield found
    dirs = ()
    if iswindows:
        local = os.environ.get('LOCALAPPDATA', '')
        dirs = WINDOWS_DIRS + ((os.path.join(local, 'Programs', 'Tesseract-OCR'),) if local else ())
    elif ismacos:
        dirs = MAC_DIRS
    for d in dirs:
        yield os.path.join(d, exe)


def find_tesseract(setting=''):
    # Returns (path, version, from_setting) of a Tesseract program of version 4 or newer, or (None, None, False).
    if setting in _found:
        return _found[setting]
    for i, path in enumerate(_candidates(setting)):
        if os.path.isfile(path):
            version = program_version(path)
            if version and version[0] >= MIN_VERSION:
                # Only a found program stays, so that a Tesseract installed later is found without a restart.
                _found[setting] = (path, version, bool(setting) and i == 0)
                return _found[setting]
    return None, None, False


def bundled_info(plugin_path):
    # tesseract_bin.json pins the portable Windows build of the fork andriusval/tesseract to a SHA-256.
    with zipfile.ZipFile(plugin_path) as z:
        return json.loads(z.read('tesseract_bin.json').decode('utf-8'))


def pe_imports(path):
    # Returns the DLL names that a Windows program or DLL imports, from the import table of its PE header.
    import struct
    with open(path, 'rb') as f:
        data = f.read()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    sections, opt_size = struct.unpack_from('<H', data, pe + 6)[0], struct.unpack_from('<H', data, pe + 20)[0]
    opt = pe + 24
    import_rva = struct.unpack_from('<I', data, opt + (112 if struct.unpack_from('<H', data, opt)[0] == 0x20b else 96) + 8)[0]
    table = [struct.unpack_from('<8sIIII', data, opt + opt_size + i * 40) for i in range(sections)]

    def offset(rva):
        for _, vsize, vaddr, rsize, raw in table:
            if vaddr <= rva < vaddr + max(vsize, rsize):
                return rva - vaddr + raw
        raise ValueError(f'RVA {rva:#x} is in no section of {path}')
    names, pos = [], offset(import_rva)
    while True:
        name_rva = struct.unpack_from('<I', data, pos + 12)[0]
        if not name_rva:
            return names
        start = offset(name_rva)
        names.append(data[start:data.index(b'\0', start)].decode('ascii'))
        pos += 20


def prune_tesseract(folder, log):
    # The ZIP has the files of the official installer; OCR needs only tesseract.exe and its DLLs, about half of them.
    try:
        files = {name.lower(): name for name in os.listdir(folder)}
        needed, todo = {'tesseract.exe'}, ['tesseract.exe']
        while todo:
            for dll in pe_imports(os.path.join(folder, files[todo.pop()])):
                if dll.lower() in files and dll.lower() not in needed:
                    needed.add(dll.lower())
                    todo.append(dll.lower())
    except Exception as e:
        log.warn(f'PDF OCR: could not read the DLL imports of Tesseract, so all its files stay: {e}')
        return
    removed = 0
    for low, name in files.items():
        if low.endswith(('.exe', '.dll', '.html')) and low not in needed:
            os.remove(os.path.join(folder, name))
            removed += 1
    for jar in glob.glob(os.path.join(folder, 'tessdata', '*.jar')):
        # The jar files are for the ScrollView viewer of the training tools.
        os.remove(jar)
        removed += 1
    log.info(f'PDF OCR: removed {removed} files that OCR does not use from the Tesseract folder')


def bundled_tesseract(plugin_path, log, download=True):
    # Returns the path of the plugin's own Tesseract on Windows, after a download if needed, or None.
    from calibre.constants import iswindows
    if not iswindows:
        return None
    from calibre_plugins.pdf_ocr import downloads
    info = bundled_info(plugin_path)
    # Only a ZIP archive can be extracted without a program; an installer would need administrator rights.
    if info.get('archive', 'zip') != 'zip':
        log.warn(f"PDF OCR: tesseract_bin.json gives the archive type {info.get('archive')}, which this plugin cannot use")
        return None
    folder = downloads.deps_dir('tesseract')
    target = os.path.join(folder, info['folder'])
    exe = os.path.join(target, 'tesseract.exe')
    marker = os.path.join(target, '.pdf_ocr_sha256')

    def ready():
        try:
            with open(marker, encoding='ascii') as f:
                return f.read().strip() == info['sha256'] and os.path.isfile(exe)
        except OSError:
            return False
    if ready():
        # The Convert dialog only asks for the path, so only a conversion removes the old versions.
        if download:
            downloads.prune_versions(folder, 'tesseract-ocr-w64-portable-', info['folder'], target, log)
        return exe
    if not download:
        return None
    lock = os.path.join(folder, '.pdf_ocr_download.lock')
    fd = downloads.take_lock(lock, log, 'Tesseract program', wait=TESSERACT_LOCK_WAIT)
    if fd is None:
        return exe if ready() else None
    archive = os.path.join(folder, info['folder'] + '.zip')
    tmp = f'{target}.part-{os.getpid()}'
    try:
        if ready():
            return exe
        log.info(f"PDF OCR: the plugin downloads Tesseract {info['version']} for Windows ({info['size'] // 1000000} MB)")
        downloads.download(info, archive, log, 'Tesseract')
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        prune_tesseract(os.path.join(tmp, info['folder']), log)
        # The folder appears in one rename, so a second conversion never sees a half extracted Tesseract.
        shutil.rmtree(target, ignore_errors=True)
        os.replace(os.path.join(tmp, info['folder']), target)
        with open(marker, 'w', encoding='ascii') as f:
            f.write(info['sha256'])
        downloads.prune_versions(folder, 'tesseract-ocr-w64-portable-', info['folder'], target, log)
        return exe
    except Exception as e:
        log.warn(f"PDF OCR: could not download Tesseract {info['version']}: {e}")
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        for path in (archive, archive + '.sha256'):
            if os.path.exists(path):
                os.remove(path)
        downloads.release_lock(fd, lock)


def installed_tesseract(plugin_path, log):
    # Returns (path, version) without a download; the plugin's own build is better than an old Tesseract, as in route.choose_engine.
    path, version, _ = find_tesseract()
    if not path or version[:2] < RECOMMENDED_VERSION:
        own = bundled_tesseract(plugin_path, log, download=False)
        own_version = program_version(own) if own else None
        if own_version:
            return own, own_version
    return path, version


def tess_lang(lang_code):
    return LANG_TO_TESS.get((lang_code or '').lower(), DEFAULT_LANG)


def _system_langs(tess):
    try:
        out = tesseract_output(tess, '--list-langs')
    except (OSError, RuntimeError):
        return set()
    return {line.strip() for line in out.splitlines()[1:] if line.strip()}


def tessdata_dir(plugin_path, tess, lang, log, variant='fast', title='Tesseract model'):
    # Returns the tessdata folder for the language: the pinned download of the variant, or None for Tesseract's own folder.
    from calibre_plugins.pdf_ocr import downloads
    with zipfile.ZipFile(plugin_path) as z:
        manifest = json.loads(z.read(f'tessdata_{variant}.json').decode('utf-8'))
    model = manifest['languages'].get(lang)
    if model is not None:
        # Each variant has its own folder, as the models of both variants have the same file names.
        folder = downloads.deps_dir(f'tessdata_{variant}')
        try:
            downloads.download(model, os.path.join(folder, lang + '.traineddata'), log, 'a Tesseract language model')
        except Exception as e:
            log.warn(f'PDF OCR: could not download the Tesseract model {lang}: {e}')
        else:
            from calibre_plugins.pdf_ocr import report
            source = re.search(r'/(tessdata\w*)/([0-9a-f]{40})/', model.get('url', ''))
            report.note('Tesseract OSD model' if lang == 'osd' else title, f"{lang} from {source.group(1) + '@' + source.group(2)[:7] if source else '?'}, "
                        f"SHA-256 {report.short_sha(model.get('sha256'))}")
            return folder
    if lang in _system_langs(tess):
        log.info(f'PDF OCR: Tesseract uses its own installed model {lang}')
        from calibre_plugins.pdf_ocr import report
        report.note(title, f'{lang} installed with Tesseract')
        return None
    raise LookupError(f'PDF OCR: no Tesseract model for {lang}: the download failed and Tesseract has no such model')
