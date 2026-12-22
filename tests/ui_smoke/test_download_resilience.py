import os
import unittest
from unittest.mock import patch

import pandas as pd
from PyQt6.QtWidgets import QApplication, QWidget

from data.sync_service import ThrottlePolicy
from ui import workers as uw
from ui.workers_download import DailySnapshotWorker, SyncWorker


class TestDownloadBarCrashHardening(unittest.TestCase):
    """回归：Qt6.11 下 QGraphicsDropShadowEffect + 高频 QProgressBar.setValue
    曾触发原生栈溢出（WER: Qt6Widgets.dll c00000fd paintSiblingsRecursive）。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_progress_widgets_have_no_graphics_effect(self):
        from PyQt6.QtCore import QObject, pyqtSignal

        from ui.download_jobs import DownloadJob, STATUS_RUNNING
        from ui.widgets.download_bar import DownloadBar
        from ui.widgets.download_queue_panel import DownloadQueuePanel

        class _Hub(QObject):
            jobs_changed = pyqtSignal()
            job_progress = pyqtSignal(int, int, int, str)
            job_finished = pyqtSignal(int, object)
            activity_changed = pyqtSignal(bool)

            def __init__(self):
                super().__init__()
                self.current = DownloadJob(id=1, label="全市场 A 股 日线",
                                           symbols=["A"] * 100, status=STATUS_RUNNING)

            def next_queued(self):
                return None

            def last_finished(self):
                return None

            def pending_count(self):
                return 1

            def snapshot(self):
                return [self.current.to_dict()]

        hub = _Hub()
        bar = DownloadBar(hub)
        panel = DownloadQueuePanel(hub)
        self.assertIsNone(bar.graphicsEffect())
        card = bar.findChild(QWidget, "BarCard")
        self.assertIsNotNone(card)
        self.assertIsNone(card.graphicsEffect())
        self.assertIsNone(panel.graphicsEffect())
        # 只让真正变化的 percent 调用 setValue（高频进度不反复同步 repaint）
        calls = []
        orig = bar.bar.setValue
        bar.bar.setValue = lambda v: (calls.append(v), orig(v))
        hub.current.done = 20
        bar.refresh()
        bar.refresh()
        self.assertEqual(calls, [20])
        hub.current.done = 40
        bar.refresh()
        self.assertEqual(calls, [20, 40])
        # show_stopping 把进度条切到 busy(0,0)；refresh 必须恢复 0..100 再设值
        bar.show_stopping(1200)
        self.assertEqual(bar.bar.maximum(), 0)
        bar.refresh()
        self.assertEqual((bar.bar.minimum(), bar.bar.maximum()), (0, 100))
        self.assertEqual(bar.bar.value(), 40)
        panel._progress_timer.stop()
        panel.deleteLater()
        bar.deleteLater()
        hub.deleteLater()

    def test_queue_panel_coalesces_progress_refresh(self):
        from PyQt6.QtCore import QObject, pyqtSignal

        from ui.download_jobs import DownloadJob, STATUS_RUNNING
        from ui.widgets.download_queue_panel import DownloadQueuePanel

        class _Hub(QObject):
            jobs_changed = pyqtSignal()
            job_progress = pyqtSignal(int, int, int, str)
            job_finished = pyqtSignal(int, object)

            def __init__(self):
                super().__init__()
                self.current = DownloadJob(id=1, label="全市场 A 股 日线",
                                           symbols=["A"], status=STATUS_RUNNING)

            def snapshot(self):
                return [self.current.to_dict()]

            def pending_count(self):
                return 1

        hub = _Hub()
        panel = DownloadQueuePanel(hub)
        try:
            calls = []
            orig = panel.refresh
            panel._progress_timer.timeout.disconnect()
            panel._progress_timer.timeout.connect(lambda: (calls.append(1), orig()))
            for i in range(20):
                hub.job_progress.emit(1, i, 20, "A")
            self.assertLessEqual(len(calls), 1)      # 尚未到 120ms 不重建表
            self.assertTrue(panel._progress_timer.isActive())
        finally:
            # 必须停掉单次定时器并解绑临时 lambda：否则 120ms 后会落入后续测试的
            # processEvents，若 panel/hub 已被 GC 会抛未捕获异常并让 PyQt 直接 abort
            # （★2.63 CI 事故：崩在 test_etf_flow_ui 的 app.processEvents()）。
            panel._progress_timer.stop()
            try:
                panel._progress_timer.timeout.disconnect()
            except TypeError:
                pass
            panel.deleteLater()
            hub.deleteLater()


class _StubService:
    def __init__(self, behavior):
        self.behavior = behavior
        self.calls = []

    def refresh_one(self, symbol, **_kw):
        self.calls.append(symbol)
        kind = self.behavior(symbol)
        if kind == "ok":
            return {"ok": True, "symbol": symbol, "skipped": False, "added": 1}
        if kind == "no_data":
            return {"ok": False, "symbol": symbol, "reason": "no_data",
                    "message": "源端正常返回空", "rows": 0, "skipped": False}
        return {"ok": False, "symbol": symbol, "reason": kind,
                "message": kind, "rows": 0, "skipped": False}


class TestDownloadPolicyEastmoneyScope(unittest.TestCase):
    """★2.42：东财冷却自动降档只应作用于真会访问东财的任务（A 股日线）。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_only_eastmoney_zones_downgrade_on_cooldown(self):
        from data.sync_service import (ZONE_ETF, ZONE_FUTURES, ZONE_INDEX,
                                       ZONE_KLINE, ZONE_KLINE_RAW)
        from ui.download_hub import download_policy_from_prefs, zone_uses_eastmoney

        class _P:
            def get(self, key, default=None):
                if key == "download_prefs":
                    return {"interval": 0.4, "jitter": False,
                            "concurrency": 3, "circuit_breaker": 12}
                return default

        with patch("data.em_throttle.is_cooling", return_value=True):
            stock = download_policy_from_prefs(
                _P(), uses_eastmoney=zone_uses_eastmoney(ZONE_KLINE))
            raw = download_policy_from_prefs(
                _P(), uses_eastmoney=zone_uses_eastmoney(ZONE_KLINE_RAW))
            etf = download_policy_from_prefs(
                _P(), uses_eastmoney=zone_uses_eastmoney(ZONE_ETF))
            idx = download_policy_from_prefs(
                _P(), uses_eastmoney=zone_uses_eastmoney(ZONE_INDEX))
            fut = download_policy_from_prefs(
                _P(), uses_eastmoney=zone_uses_eastmoney(ZONE_FUTURES))
            default = download_policy_from_prefs(_P())   # 默认行为保持不变
        self.assertGreaterEqual(stock.interval, 1.2)
        self.assertEqual(stock.concurrency, 1)
        self.assertGreaterEqual(raw.interval, 1.2)
        self.assertGreaterEqual(default.interval, 1.2)
        for pol in (etf, idx, fut):
            self.assertAlmostEqual(pol.interval, 0.4)
            self.assertEqual(pol.concurrency, 3)
        self.assertTrue(zone_uses_eastmoney(ZONE_KLINE))
        self.assertTrue(zone_uses_eastmoney(ZONE_KLINE_RAW))
        self.assertFalse(zone_uses_eastmoney(ZONE_ETF))
        self.assertFalse(zone_uses_eastmoney(ZONE_INDEX))
        self.assertFalse(zone_uses_eastmoney(ZONE_FUTURES))


class TestSyncWorkerNoData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _run(self, symbols, behavior, policy):
        stub = _StubService(behavior)
        out, failed = [], []
        with patch.object(uw, "MarketSyncService", lambda *_a, **_k: stub), \
             patch.object(uw, "load_or_fetch", lambda *_a, **_k: None):
            w = SyncWorker(symbols, policy=policy)
            w.finished.connect(lambda s: out.append(s))
            w.failed.connect(lambda s, r: failed.append((s, r)))
            w.run()
        return (out[0] if out else {}), failed, stub

    def test_serial_no_data_not_counted_as_failure_or_circuit(self):
        syms = [f"D{i:02d}" for i in range(12)] + ["OK1"]
        stats, failed, stub = self._run(
            syms, lambda s: "ok" if s == "OK1" else "no_data",
            ThrottlePolicy(interval=0.0, jitter=0.0, circuit_breaker=3))
        self.assertFalse(stats.get("aborted"))
        self.assertEqual(stats.get("no_data"), 12)
        self.assertEqual(stats.get("fail"), 0)
        self.assertEqual(stats.get("ok"), 1)
        self.assertEqual(stats.get("symbols_failed"), [])
        self.assertTrue(all(s.startswith("D") for s in stats.get("symbols_no_data", [])))
        self.assertEqual(failed, [])
        self.assertEqual(len(stub.calls), 13)

    def test_pool_no_data_not_counted_as_failure_or_circuit(self):
        syms = [f"D{i:02d}" for i in range(12)] + ["OK1"]
        stats, failed, _stub = self._run(
            syms, lambda s: "ok" if s == "OK1" else "no_data",
            ThrottlePolicy(interval=0.0, jitter=0.0, concurrency=3,
                           circuit_breaker=3))
        self.assertFalse(stats.get("aborted"))
        self.assertEqual(stats.get("no_data"), 12)
        self.assertEqual(stats.get("fail"), 0)
        self.assertEqual(stats.get("ok"), 1)
        self.assertEqual(failed, [])

    def test_no_data_does_not_reset_real_failure_streak(self):
        syms = ["N1", "N2", "D1", "N3", "N4"]
        stats, _failed, _stub = self._run(
            syms, lambda s: "no_data" if s == "D1" else "network",
            ThrottlePolicy(interval=0.0, jitter=0.0, circuit_breaker=3))
        self.assertTrue(stats.get("aborted"))
        self.assertEqual(stats.get("aborted_by"), "circuit")
        self.assertEqual(stats.get("fail"), 3)
        self.assertEqual(stats.get("no_data"), 1)

    def test_serial_data_quality_failures_do_not_trip_circuit(self):
        # ★2.42：数据质量拒收（源端数据异常）计入失败清单，但不重试、不计连续失败熔断
        syms = [f"Q{i:02d}" for i in range(15)]
        stats, failed, stub = self._run(
            syms, lambda s: "data_quality",
            ThrottlePolicy(interval=0.0, jitter=0.0, circuit_breaker=3))
        self.assertFalse(stats.get("aborted"))
        self.assertEqual(stats.get("fail"), 15)
        self.assertEqual(stats.get("data_quality"), 15)
        self.assertEqual(len(stats.get("symbols_data_quality", [])), 15)
        self.assertEqual(len(failed), 15)
        self.assertEqual(len(stub.calls), 15)

    def test_pool_data_quality_failures_do_not_trip_circuit(self):
        syms = [f"Q{i:02d}" for i in range(15)]
        stats, failed, _stub = self._run(
            syms, lambda s: "data_quality",
            ThrottlePolicy(interval=0.0, jitter=0.0, concurrency=3,
                           circuit_breaker=3))
        self.assertFalse(stats.get("aborted"))
        self.assertEqual(stats.get("fail"), 15)
        self.assertEqual(stats.get("data_quality"), 15)
        self.assertEqual(len(stats.get("symbols_data_quality", [])), 15)


class TestDailySnapshotCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_snapshot_run_records_catalog_without_name_error(self):
        class _FakeLake:
            def __init__(self):
                self.saved = []

            def load_data(self, zone, key):
                return pd.DataFrame()

            def save_data(self, zone, key, df):
                self.saved.append((zone, key, len(df)))
                return True

        class _FakeService:
            def __init__(self):
                self.lake = _FakeLake()

            def fetch_spot_snapshot(self, symbols, allow_fallback=False):
                return {s: {"symbol": s, "open": 10.0, "high": 10.5,
                            "low": 9.5, "close": 10.0, "volume": 100.0,
                            "amount": 1000.0, "prev_close": 9.9}
                        for s in symbols}

        class _FakeCatalog:
            recorded = []

            def record_many(self, dataset, items, source=""):
                _FakeCatalog.recorded.append((dataset, list(items), source))

        svc = _FakeService()
        out = []
        with patch.object(uw, "MarketSyncService", lambda *_a, **_k: svc), \
             patch("ui.workers_download._load_calendar_safely", lambda: None), \
             patch("ui.workers_download.write_snapshot", lambda *_a, **_k: "snap.parquet"), \
             patch("data.catalog.Catalog", _FakeCatalog), \
             patch.dict(os.environ, {"JIAN_CATALOG": "1"}):
            w = DailySnapshotWorker(["600000", "000001"],
                                    policy=ThrottlePolicy(interval=0.0, jitter=0.0))
            w.finished.connect(lambda s: out.append(s))
            w.run()
        stats = out[0] if out else {}
        self.assertFalse(stats.get("aborted"))
        self.assertEqual(stats.get("ok"), 2)
        self.assertEqual(stats.get("fail"), 0)
        self.assertEqual(len(_FakeCatalog.recorded), 1)
        self.assertEqual(len(_FakeCatalog.recorded[0][1]), 2)
        self.assertEqual(len(svc.lake.saved), 2)


if __name__ == "__main__":
    unittest.main()
