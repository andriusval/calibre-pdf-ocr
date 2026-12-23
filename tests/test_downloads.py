# Unit tests of the removal of older download versions, in a temporary folder.

import os
import tempfile
import time
import unittest
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr import downloads


class Log:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(text)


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

    def test_a_download_that_nothing_uses_goes(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, [LINUX, 'ocr_models'], 2 * downloads.PRUNE_AFTER_SECONDS)
            self.assertEqual(downloads.prune_versions(root, 'tool-', None, os.path.join(root, LINUX), Log()), 1)
            self.assertEqual(os.listdir(root), ['ocr_models'])


if __name__ == '__main__':
    unittest.main()
