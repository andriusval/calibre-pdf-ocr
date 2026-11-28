# Diagnostic report of one conversion: the log gets the setup at the start and a summary at the end, for bug reports.

import os
import platform
import re
import subprocess
import sys
import time

# pdfinfo fields that help to explain a problem; the title and the author stay out of the log.
PDFINFO_FIELDS = ('Producer', 'Creator', 'Pages', 'Encrypted', 'Page size', 'Page rot', 'PDF version', 'Tagged',
                  'Form', 'Optimized')

_current = None


class Report:

    def __init__(self):
        self.start = time.monotonic()
        self.items = {}

    def note(self, key, value):
        self.items[key] = value


def note(key, value):
    # Components call this without a report too, for example in calibre-debug tests.
    if _current is not None:
        _current.note(key, value)


def _pdf_info(pdf_path):
    import shutil
    import tempfile
    from calibre.ebooks.metadata.pdf import get_tools
    from calibre.ebooks.pdf.pdftohtml import popen
    with tempfile.TemporaryDirectory(prefix='pdf_ocr_info_') as tmp:
        # pdfinfo on Windows cannot open a non-ASCII path, so it reads a copy with a short name, as calibre does.
        name = pdf_path
        if not pdf_path.isascii():
            name = os.path.join(tmp, 'src.pdf')
            shutil.copyfile(pdf_path, name)
        try:
            p = popen([get_tools()[0], '-enc', 'UTF-8', os.path.basename(name)], cwd=os.path.dirname(name) or None,
                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            out = p.communicate(timeout=30)[0].decode('utf-8', 'replace')
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            return 'pdfinfo took more than 30 s'
        except OSError as e:
            return f'pdfinfo could not run ({e})'
    fields = {}
    for line in out.splitlines():
        key, _, value = line.partition(':')
        if key in PDFINFO_FIELDS:
            fields[key] = ' '.join(value.split())
    return ', '.join(f'{k}: {fields[k]}' for k in PDFINFO_FIELDS if k in fields) or f'pdfinfo gave no data (code {p.returncode})'


def private(text):
    # A bug report is often public, so the home folder, which has the user name, becomes ~.
    home = os.path.expanduser('~')
    if not home or home == '~':
        return str(text)
    return re.sub(re.escape(home), '~', str(text), flags=re.I if sys.platform == 'win32' else 0)


def start(plugin, options, pdf_path, log):
    # The report is only diagnostics, so an error in it must not stop the conversion.
    try:
        _start(plugin, options, pdf_path, log)
    except Exception as e:
        log.warn(f'PDF OCR: the diagnostic report failed: {e}')


def _start(plugin, options, pdf_path, log):
    global _current
    from calibre.constants import __version__ as calibre_version
    _current = Report()
    version = '.'.join(map(str, plugin.version))
    log.info(f'PDF OCR: {plugin.name} {version}, calibre {calibre_version}, {platform.platform()} '
             f'{platform.machine()}, Python {sys.version.split()[0]}')
    names = ('pdf_ocr_engine', 'pdf_ocr_tesseract_path', 'pdf_ocr_force_ocr', 'pdf_ocr_language',
             'pdf_ocr_spell_correction', 'pdf_ocr_no_spell_correction', 'pdf_ocr_page_scans', 'pdf_ocr_tesseract_download', 'pdf_engine', 'no_images', 'unwrap_factor', 'language')
    # The OCR model option and the book language have similar names, so the log names them apart.
    labels = {'pdf_ocr_language': 'ocr_language', 'language': 'book_language'}
    values = ', '.join(f'{labels.get(n, n.replace("pdf_ocr_", ""))}={getattr(options, n, None)!r}' for n in names)
    log.info(f'PDF OCR: options {private(values)}')
    try:
        size = os.path.getsize(pdf_path)
    except OSError:
        size = -1
    # Only the file name: a full path can show the user name.
    log.info(f'PDF OCR: PDF {os.path.basename(pdf_path)}, {size / 1e6:.1f} MB, {_pdf_info(pdf_path)}')
    return _current


def finish(log, error=None):
    try:
        _finish(log, error)
    except Exception as e:
        log.warn(f'PDF OCR: the diagnostic report failed: {e}')


def _finish(log, error):
    global _current
    report, _current = _current, None
    if report is None:
        return
    seconds = time.monotonic() - report.start
    lines = [f'  {k}: {private(v)}' for k, v in report.items.items()]
    if error is not None:
        lines.append(f'  error: {type(error).__name__}: {private(error)}')
    lines.append(f'  plugin time: {seconds:.1f} s')
    log.info('PDF OCR: summary\n' + '\n'.join(lines))


def short_sha(value):
    return re.sub(r'^([0-9a-f]{12}).*$', r'\1', value or '')
