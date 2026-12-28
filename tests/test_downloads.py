# Unit tests of the removal of older download versions, in a temporary folder.

import os
import tempfile
import time
import unittest
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr import downloads
from calibre_plugins.pdf_ocr.repair import spelling


class Log:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(text)


class Busy(Exception):
    def __init__(self, code):
        self.code = code


class Retries(unittest.TestCase):
    def run_job(self, *answers):
        tries = []

        def job(folder):
            tries.append(os.listdir(folder))
            os.mkdir(os.path.join(folder, 'part'))
            if isinstance(answers[len(tries) - 1], Busy):
                raise answers[len(tries) - 1]
        with mock.patch('time.sleep'), tempfile.TemporaryDirectory() as root:
            try:
                got = os.listdir(spelling._with_deadline(lambda: spelling._with_retries(job, root), 60))
            except Busy as e:
                got = e.code
        self.assertFalse(any(tries))
        return got, len(tries)

    def test_a_busy_server_gets_a_new_request(self):
        self.assertEqual(self.run_job(Busy(503), 'done'), (['part'], 2))
        self.assertEqual(self.run_job(Busy(503), Busy(502), Busy(503)), (503, 3))
        self.assertEqual(self.run_job(Busy(404), 'done'), (404, 1))

    def test_a_late_try_makes_no_folder(self):
        job = mock.Mock()
        with tempfile.TemporaryDirectory() as root:
            gone = os.path.join(root, 'gone')
            with self.assertRaises(OSError):
                spelling._with_retries(job, gone)
            self.assertEqual(os.listdir(root), [])
        job.assert_not_called()


CURRENT = 'tool-0.3.79-'
LINUX = 'tool-0.3.79-linux_x86_64'


def make(root, names, age):
    for name in names:
        os.makedirs(os.path.join(root, name, 'sub'))
    when = time.time() - age
    os.utime(os.path.join(root, LINUX), (when, when))


class PruneVersions(unittest.TestCase):
    def test_only_older_versions_go(self):
        with tempfile.TemporaryDirectory() as root:
            keep = [LINUX, 'tool-0.3.79-win_amd64', LINUX + '.tmp-12', 'ocr_models', 'tesseract']
            make(root, keep + ['tool-0.3.78-linux_x86_64', 'tool-0.3.77-x.old-5'], 2 * downloads.PRUNE_AFTER_SECONDS)
            open(os.path.join(root, 'tool-0.3.78-linux_x86_64.lock'), 'w').close()
            log = Log()
            removed = downloads.prune_versions(root, 'tool-', CURRENT, os.path.join(root, LINUX), log)
            self.assertEqual(removed, 2)
            self.assertEqual(sorted(os.listdir(root)), sorted(keep + ['tool-0.3.78-linux_x86_64.lock']))
            self.assertEqual(len(log.lines), 1)

    def test_a_new_version_keeps_the_old_one_for_a_day(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, [LINUX, 'tool-0.3.78-linux_x86_64'], 60)
            self.assertEqual(downloads.prune_versions(root, 'tool-', CURRENT, os.path.join(root, LINUX), Log()), 0)
            self.assertEqual(len(os.listdir(root)), 2)

    def test_missing_folder_removes_nothing(self):
        self.assertEqual(downloads.prune_versions('/no/such/folder', 'tool-', CURRENT, '/no/such/folder/x', Log()), 0)

    def test_the_old_library_goes(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(downloads, 'deps_dir', return_value=root):
            for name in ('pdf_oxide-0.3.79-cp311-abi3-win_amd64/pdf_oxide', 'ocr_models', 'downloads'):
                os.makedirs(os.path.join(root, name))
            for name in ('pdf_oxide-0.3.79-cp311-abi3-win_amd64.lock', 'downloads/pdf_oxide-0.3.79-cp311-abi3-win_amd64.whl'):
                open(os.path.join(root, name), 'w').close()
            log = Log()
            self.assertEqual(downloads.remove_old_library(log), 2)
            self.assertEqual(os.listdir(root), ['ocr_models'])
            self.assertEqual((downloads.remove_old_library(log), len(log.lines)), (0, 1))


if __name__ == '__main__':
    unittest.main()
