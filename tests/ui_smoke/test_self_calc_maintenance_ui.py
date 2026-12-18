"""自算后台维护 Worker 冒烟（★2.52 / INDEX-VALUATION S3 收尾）。"""
import time
import unittest

from PyQt6.QtWidgets import QApplication

from ui.workers import SelfCalcMaintenanceWorker
from ui.workers_index import (AUTO_MAX_DIVIDENDS_PER_RUN,
                              AUTO_MAX_RAW_PER_RUN)


class _FakeService:
    def __init__(self, wait_cancel=False):
        self.wait_cancel = wait_cancel
        self.kwargs = None
        self.progress_called = False

    def run(self, **kwargs):
        self.kwargs = dict(kwargs)
        stop = kwargs.get("should_stop")
        prog = kwargs.get("progress")
        if callable(prog):
            prog("dividends", {"symbol": "600519"})
            self.progress_called = True
        if self.wait_cancel:
            for _ in range(100):
                if callable(stop) and stop():
                    kwargs["cancelled"] = True
                    return {"ok": False, "cancelled": True}
                time.sleep(0.01)
            return {"ok": True, "cancelled": False}
        return {"ok": True, "cancelled": False,
                "max_raw": kwargs.get("max_raw")}


class TestSelfCalcMaintenanceWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_worker_auto_limits_and_progress(self):
        svc = _FakeService()
        progress = []
        got = []
        w = SelfCalcMaintenanceWorker(svc, auto=True)
        w.progress.connect(progress.append)
        w.finished.connect(got.append)
        w.start()
        self.assertTrue(w.wait(3000))
        self.app.processEvents()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["ok"])
        self.assertEqual(svc.kwargs["max_raw"], AUTO_MAX_RAW_PER_RUN)
        self.assertEqual(svc.kwargs["max_dividends"], AUTO_MAX_DIVIDENDS_PER_RUN)
        self.assertTrue(callable(svc.kwargs["should_stop"]))
        self.assertTrue(svc.progress_called)
        self.assertTrue(any("dividends" in str(x) for x in progress))
        self.assertGreaterEqual(int(getattr(w, "cancel_wait_ms", 0)), 10000)

    def test_worker_cancel_cooperative(self):
        svc = _FakeService(wait_cancel=True)
        got = []
        w = SelfCalcMaintenanceWorker(svc, auto=False)
        w.finished.connect(got.append)
        w.start()
        time.sleep(0.05)
        w.cancel()
        self.assertTrue(w.wait(3000))
        self.app.processEvents()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["cancelled"])


if __name__ == "__main__":
    unittest.main()
