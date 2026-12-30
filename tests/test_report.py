# Unit tests of the progress that calibre shows in its job list.

import gc
import unittest
import weakref
from unittest import mock
import load_plugin  # noqa: F401
from calibre_plugins.pdf_ocr import report


class Progress(unittest.TestCase):
    def setUp(self):
        self.shown, self.now = [], 0
        current = report.Report()
        current.send = lambda done, text: self.shown.append((round(done, 3), text))
        for patch in (mock.patch.object(report, '_current', current), mock.patch.object(report.time, 'monotonic', lambda: self.now)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_step_shows_its_text_and_its_pages_once_a_second(self):
        report.step('Read', 0.5)
        for n in report.counted(range(4), 4):
            self.now += 0.5
        self.assertEqual(self.shown, [(0, 'Read'), (0.375, 'Read: 3 of 4')])

    def test_the_progress_never_goes_back(self):
        report.step('Read', 0.6)
        self.now = 5
        report.advance(1, 1)
        report.step('Read with another engine', 0.3)
        self.now = 10
        report.advance(1, 2)
        self.assertEqual([done for done, _ in self.shown], [0, 0.6, 0.6, 0.6])

    def test_the_summary_names_the_slow_parts(self):
        report.step('Read', 0.5)
        self.now += 20
        with report.part(0.6, 'Look for lost lines'):
            self.now += 90
        report.step('Repair', 1)
        self.now += 2
        log = mock.Mock()
        report.finish(log)
        text = log.info.call_args_list[0].args[0]
        self.assertIn('slowest parts: Look for lost lines 90 s, Read 20 s', text)
        self.assertNotIn('Repair', text)

    def test_the_time_after_a_part_belongs_to_the_step_around_it(self):
        report.step('Read', 0.5)
        with report.part(0.6, 'Look for lost lines'):
            report.step('Read the pages', 0.7)
            self.now += 10
        self.now += 30
        log = mock.Mock()
        report.finish(log)
        self.assertIn('slowest parts: Read 30 s, Read the pages 10 s', log.info.call_args_list[0].args[0])

    def test_a_message_does_not_end_the_step(self):
        report.step('Read', 0.5)
        report.message('Downloading a file')
        self.now = 5
        report.advance(1, 5)
        self.assertEqual(self.shown[1:], [(0, 'Downloading a file'), (0.1, 'Read: 1 of 5')])

    def test_the_steps_of_an_inner_run_stay_in_their_part(self):
        for end in (0.4, 0.6):
            with report.part(end):
                report.step('Read', 0.7)
                self.now += 5
                report.advance(1, 1)
        report.step('Repair', 1)
        self.now += 5
        report.advance(1, 1)
        self.assertEqual([done for done, _ in self.shown], [0, 0.28, 0.28, 0.504, 0.504, 1])

    def test_a_finished_page_does_not_stay_in_memory(self):
        class Page:
            pass
        alive = []

        def pages():
            for _ in range(3):
                alive.append(sum(old() is not None for old in seen))
                page = Page()
                seen.append(weakref.ref(page))
                yield page
                del page
        seen = []
        for page in report.counted(pages(), 3):
            del page
            gc.collect()
        self.assertEqual(alive, [0, 0, 0])

    def test_an_error_of_the_job_list_does_not_stop_the_conversion(self):
        report._current.send = mock.Mock(side_effect=OSError('closed'))
        report.step('Read', 0.5)
        report.step('Repair', 1)
        self.assertIsNone(report._current.send)

    def test_without_a_report_the_items_still_come(self):
        with mock.patch.object(report, '_current', None):
            report.step('Read', 0.5)
            report.message('Downloading a file')
            self.assertEqual(list(report.counted('ab', 2)), ['a', 'b'])


if __name__ == '__main__':
    unittest.main()
