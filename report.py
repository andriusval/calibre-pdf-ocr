# Diagnostic report of one conversion: the log gets the setup at the start and a summary at the end, for bug reports.

import os
import platform
import re
import subprocess
import sys
import time
from contextlib import contextmanager

# pdfinfo fields that help to explain a problem; the title and the author stay out of the log.
PDFINFO_FIELDS = ('Producer', 'Creator', 'Pages', 'Encrypted', 'Page size', 'Page rot', 'PDF version', 'Tagged',
                  'Form', 'Optimized')

# The text for the log, and the texts for the user about one page and about more pages.
PAGE_STATES = {
    'turned': ('turned upright',
               'was upside down or on its side; the plugin turned it, so make sure that its text, pictures and tables are in the correct order',
               'were upside down or on their side; the plugin turned them, so make sure that their text, pictures and tables are in the correct order'),
    'picture': ('not text, so they stay as pictures',
                'is not text, for example handwriting or a map, so the book shows it as a picture',
                'are not text, for example handwriting or a map, so the book shows them as pictures'),
    'unreadable': ('not text, but the book has no pictures, so they keep the OCR marks',
                   'is not text, and the book has the marks that OCR read, because the conversion makes no pictures',
                   'are not text, and the book has the marks that OCR read, because the conversion makes no pictures'),
}

# The shortest time between two progress texts of one step.
SHOW_SECONDS = 1

# A shorter part of the work does not explain a slow conversion, so the log leaves it out.
SLOW_SECONDS = 5

_current = None


class Report:

    def __init__(self):
        self.start = time.monotonic()
        self.items = {}
        self.checks = {}
        self.page_base = 0
        # The seconds of each part of the work, and the name and the start of the part that runs now.
        self.times, self.timed, self.since = {}, 'Reading the PDF', self.start
        # calibre gives a function that shows the done part and a text in the job list.
        self.send, self.text = None, ''
        self.done = self.begin = self.end = self.sent = 0
        # The steps of an inner run, such as OCR of a few pages, go into this range of the whole work.
        self.low, self.high = 0, 1

    def show(self, text):
        if self.send is None or not text:
            return
        self.sent = time.monotonic()
        try:
            self.send(self.done, text)
        except Exception:
            # The progress is only a help for the user, so its error must not stop the conversion.
            self.send = None

    def note(self, key, value):
        self.items[key] = value

    def clock(self, name):
        now = time.monotonic()
        self.times[self.timed] = self.times.get(self.timed, 0) + now - self.since
        self.timed, self.since = name, now


def note(key, value):
    # Components call this without a report too, for example in calibre-debug tests.
    if _current is not None:
        _current.note(key, value)


def step(text, end):
    # Starts a step that ends at this part of the plugin's work; the done part never goes back, also after a fallback to another route.
    if _current is not None:
        _current.clock(text)
        end = _current.low + (_current.high - _current.low) * end
        _current.text, _current.begin, _current.end = text, _current.done, max(_current.done, end)
        _current.show(text)


@contextmanager
def part(end, name=''):
    # Puts the steps of an inner run between the done part and end, so that the progress of a second OCR run still moves.
    if _current is None:
        yield
        return
    current, outer, timed = _current, (_current.low, _current.high), _current.timed
    if name:
        current.clock(name)
    current.low, current.high = current.done, max(current.done, outer[0] + (outer[1] - outer[0]) * end)
    try:
        yield
    finally:
        current.low, current.high = outer
        # The work after this part has no step of its own, so its time goes to the step around the part.
        current.clock(timed)


def advance(done, total):
    if _current is None or total <= 0:
        return
    _current.done = max(_current.done, _current.begin + (_current.end - _current.begin) * min(1, done / total))
    # The command line prints a line for each call, so a fast step does not show each page.
    if time.monotonic() - _current.sent >= SHOW_SECONDS:
        _current.show(f'{_current.text}: {done} of {total}')


def counted(items, total):
    # Gives the items of a step on and shows how many of them are done.
    done = 0
    for item in items:
        done += 1
        advance(done, total)
        yield item
        # The memory of a page is free before the next page comes.
        del item


def message(text=''):
    # Shows a wait inside a step, such as a download; without a text, it shows the text of the step again.
    if _current is not None:
        _current.show(text or _current.text)


@contextmanager
def apart():
    # An engine that reads a few pages again writes notes about them, which are wrong for the book.
    if _current is None:
        yield
        return
    items, checks = dict(_current.items), dict(_current.checks)
    try:
        yield
    finally:
        _current.items, _current.checks = items, checks


def check(text, key=None):
    # A later line with the same key replaces the earlier one, so the list gives only the final language.
    if _current is not None:
        _current.checks[key or text] = text


def set_page_base(base):
    # A preview has only some pages of the PDF, so the page numbers of the user's PDF need this offset.
    if _current is not None:
        _current.page_base = base


def pdf_page(number):
    return number + (_current.page_base if _current is not None else 0)


def page_states(title, states, whole, log):
    # The caller of some pages decides which of them stay in the book, so only a whole book gives the user a list to check.
    for state, (text, one, many) in PAGE_STATES.items():
        if states.get(state):
            numbers = ', '.join(str(pdf_page(n)) for n in sorted(states[state]))
            log.info(f'PDF OCR: {len(states[state])} pages {text}: {numbers}')
            note(f'{title} pages {state}', numbers)
            if whole:
                check(f'PDF pages {numbers} {many}.' if len(states[state]) > 1 else f'PDF page {numbers} {one}.')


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
    _current.send = getattr(plugin, 'report_progress', None)
    version = '.'.join(map(str, plugin.version))
    log.info(f'PDF OCR: {plugin.name} {version}, calibre {calibre_version}, {platform.platform()} '
             f'{platform.machine()}, Python {sys.version.split()[0]}')
    names = ('pdf_ocr_engine', 'pdf_ocr_language', 'pdf_ocr_force_ocr', 'pdf_ocr_autocorrect',
             'pdf_ocr_preview', 'pdf_engine', 'no_images', 'unwrap_factor', 'language')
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
    report.clock('')
    slow = sorted(((s, name) for name, s in report.times.items() if s >= SLOW_SECONDS), reverse=True)
    if slow:
        lines.append('  slowest parts: ' + ', '.join(f'{name} {s:.0f} s' for s, name in slow))
    log.info('PDF OCR: summary\n' + '\n'.join(lines))
    # This list comes last in the log of the plugin, before the output steps of calibre.
    if error is None:
        log.info('PDF OCR: check in the book\n' + '\n'.join(f'  - {private(c)}' for c in list(report.checks.values()) or ['nothing that the plugin found']))


def short_sha(value):
    return re.sub(r'^([0-9a-f]{12}).*$', r'\1', value or '')
