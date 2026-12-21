# Unit tests of the removal of older download versions, in a temporary folder.

import os
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# calibre loads the plugin as calibre_plugins.pdf_ocr, so the tests give the same package name to the repository folder.
if 'calibre_plugins.pdf_ocr' not in sys.modules:
    sys.modules['calibre_plugins'] = types.ModuleType('calibre_plugins')
    sys.modules['calibre_plugins'].__path__ = []
    sys.modules['calibre_plugins.pdf_ocr'] = types.ModuleType('calibre_plugins.pdf_ocr')
    sys.modules['calibre_plugins.pdf_ocr'].__path__ = [ROOT]

from calibre_plugins.pdf_ocr import downloads  # noqa: E402


class Log:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(text)


CURRENT = 'pdf_oxide-0.3.79-'
LINUX = 'pdf_oxide-0.3.79-cp311-abi3-linux_x86_64'


def make(root, names, age):
    for name in names:
        os.makedirs(os.path.join(root, name, 'sub'))
    when = time.time() - age
    os.utime(os.path.join(root, LINUX), (when, when))


class PruneVersions(unittest.TestCase):
    def test_only_older_versions_go(self):
        with tempfile.TemporaryDirectory() as root:
            keep = [LINUX, 'pdf_oxide-0.3.79-cp311-abi3-win_amd64', LINUX + '.tmp-12', 'ocr_models', 'tesseract']
            make(root, keep + ['pdf_oxide-0.3.78-cp311-abi3-linux_x86_64', 'pdf_oxide-0.3.77-x.old-5'], 2 * downloads.PRUNE_AFTER_SECONDS)
            open(os.path.join(root, 'pdf_oxide-0.3.78-cp311-abi3-linux_x86_64.lock'), 'w').close()
            log = Log()
            removed = downloads.prune_versions(root, 'pdf_oxide-', CURRENT, os.path.join(root, LINUX), log)
            self.assertEqual(removed, 2)
            self.assertEqual(sorted(os.listdir(root)), sorted(keep + ['pdf_oxide-0.3.78-cp311-abi3-linux_x86_64.lock']))
            self.assertEqual(len(log.lines), 1)

    def test_a_new_version_keeps_the_old_one_for_a_day(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, [LINUX, 'pdf_oxide-0.3.78-cp311-abi3-linux_x86_64'], 60)
            self.assertEqual(downloads.prune_versions(root, 'pdf_oxide-', CURRENT, os.path.join(root, LINUX), Log()), 0)
            self.assertEqual(len(os.listdir(root)), 2)

    def test_missing_folder_removes_nothing(self):
        self.assertEqual(downloads.prune_versions('/no/such/folder', 'pdf_oxide-', CURRENT, '/no/such/folder/x', Log()), 0)


if __name__ == '__main__':
    unittest.main()
