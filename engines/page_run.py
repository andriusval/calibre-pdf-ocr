# The page jobs of an OCR run, for each engine: parallel reads, a second try of a failed page, and the failures in the log.

import time
from concurrent.futures import ThreadPoolExecutor
from calibre_plugins.pdf_ocr import ocr_cache, report
from calibre_plugins.pdf_ocr.page import common

# After this many pages in a row fail again, the other failed pages get no second try.
RETRY_LOST = 3


def results(ex, read, jobs, title, failed, log):
    # Gives (page number, result) of each job; a busy computer can make a page too slow, so a failed page gets a second read alone.
    futures, again = {n: ex.submit(read, job) for n, job in jobs.items()}, []
    for n in jobs:
        try:
            # A finished future keeps its result, so it leaves the list and the pictures do not stay in memory.
            result = futures.pop(n).result()
        except Exception as e:
            # One bad page must not discard the OCR text of all other pages.
            log.warn(f'PDF OCR: {title} failed on page {n}, so the plugin reads it again after the other pages: {e}')
            again.append(n)
            continue
        yield n, result
        del result
    lost = 0
    for n in again:
        if lost == RETRY_LOST:
            # The engine does not work at all then, and each more try can take the whole time limit.
            log.error(f'PDF OCR: no second try for page {n}, because the last {RETRY_LOST} pages failed again')
            failed.append(n)
            continue
        try:
            result = read(jobs[n])
        except Exception as e:
            log.error(f'PDF OCR: {title} failed on page {n} again: {e}')
            failed.append(n)
            lost += 1
            continue
        lost = 0
        log.info(f'PDF OCR: the second try read page {n}')
        yield n, result
        del result


# What the book lacks after a failed search of a page.
EFFECTS = {'table': 'their tables stay text', 'picture': 'some of their pictures can be missing', 'bold and italic': 'their words have no style'}


def note_error(errors, what, e):
    # The text of a page is a book also without tables, pictures and styles, so an error of these searches only goes to the log.
    errors.setdefault(what, []).append(f'{type(e).__name__}: {e}')


def log_errors(errors, log):
    for what, found in errors.items():
        log.warn(f'PDF OCR: the {what} search failed on {len(found)} pages, so {EFFECTS[what]}: {found[0]}')


def run(read, jobs, title, add, log):
    # Calls add(page number, result) for each page; a page of the second try comes after all other pages.
    failed, workers, started = [], common.workers(), time.monotonic()
    ocr_cache.start()
    report.step(f'{title} reads the pages', 0.7)
    with ThreadPoolExecutor(workers) as ex:
        for number, result in report.counted(results(ex, read, jobs, title, failed, log), len(jobs)):
            add(number, result)
            # The memory of the page is free before the next page comes.
            del result
    seconds = time.monotonic() - started
    ocr_cache.finish(log, title)
    report.note(f'{title} pages', f"{len(jobs)} pages with {workers} parallel runs, {seconds:.1f} s "
                f"({seconds / max(1, len(jobs)):.1f} s per page), failed: {', '.join(map(str, failed)) or 'none'}")
    if failed and len(failed) == len(jobs):
        raise ValueError(f'PDF OCR: {title} failed on all {len(jobs)} pages, see the log for the errors.')
    if failed:
        log.warn(f"PDF OCR: {title} failed on {len(failed)} of {len(jobs)} pages: {', '.join(map(str, failed))}")
        report.check(f"{title} failed on PDF pages {', '.join(str(report.pdf_page(n)) for n in failed)}, so their text is not in the book.")
