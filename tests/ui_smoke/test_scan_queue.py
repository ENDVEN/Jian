import time
import unittest

from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from ui.views.data_manager import DataManagerView


class _SlowLake:
    def inventory(self, _zone):
        time.sleep(0.25)
        return []


class TestScanQueue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _view(self):
        view = DataManagerView.__new__(DataManagerView)
        QWidget.__init__(view)
        view._current_zone = "kline_daily"
        view._scan_worker = None
        view._scan_pending_zone = None
        view.lake = _SlowLake()
        view.lbl_zone_title = QLabel()
        view.lbl_status = QLabel()
        view._on_scanned = lambda *_a, **_k: None
        return view

    def test_switch_zone_queues_instead_of_overlapping(self):
        view = self._view()
        view._scan_current_zone()
        first = view._scan_worker
        self.assertIsNotNone(first)
        self.assertTrue(first.isRunning())

        view._current_zone = "etf_daily"
        view._scan_current_zone()
        self.assertIs(view._scan_worker, first)
        self.assertEqual(view._scan_pending_zone, "etf_daily")
        self.assertTrue(first.isRunning())

        self.assertTrue(first.wait(2000))
        self.app.processEvents()
        self.assertIsNotNone(view._scan_worker)
        self.assertIsNot(view._scan_worker, first)
        self.assertIsNone(view._scan_pending_zone)
        view._scan_worker.wait(2000)

    def test_shutdown_clears_pending_and_cancels(self):
        view = self._view()
        view._scan_current_zone()
        view._scan_pending_zone = "futures_daily"
        view.shutdown()
        self.assertIsNone(view._scan_pending_zone)
        self.assertTrue(view._scan_worker.wait(2000))


if __name__ == "__main__":
    unittest.main()
