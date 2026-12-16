"""宽基 ETF 份额专题 · 后台刷新线程（★2.30 / ETF-FLOW-TOPIC M1）。

页面不直接联网、不自造 QThread：一律经 `ui.workers.EtfFlowRefreshWorker`。
"""
from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

from data.etf_flow_feed import EtfFlowCancelled
from data.etf_flow_service import backfill_history, refresh_pool

__all__ = ["EtfFlowRefreshWorker", "EtfFlowBackfillWorker"]


class EtfFlowRefreshWorker(QThread):
    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, pool=None, lookback: int = 120, parent=None):
        super().__init__(parent)
        self._pool = pool
        self._lookback = int(lookback or 120)
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:  # noqa: D401
        try:
            res = refresh_pool(
                pool=self._pool,
                lookback=self._lookback,
                progress_cb=lambda d, t, m: self.progress.emit(int(d), int(t), str(m)),
                cancel_cb=lambda: self._cancel,
            )
            self.finished.emit(res if isinstance(res, dict) else {})
        except EtfFlowCancelled:
            self.failed.emit("已取消刷新")
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class EtfFlowBackfillWorker(QThread):
    """历史回看 C：按需回补所选日期附近的历史份额/净值。"""

    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, pool=None, target_date: str = "", lookback: int = 45, parent=None):
        super().__init__(parent)
        self._pool = pool
        self._target_date = str(target_date or "")
        self._lookback = int(lookback or 45)
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:  # noqa: D401
        try:
            res = backfill_history(
                pool=self._pool,
                target_date=self._target_date,
                lookback=self._lookback,
                progress_cb=lambda d, t, m: self.progress.emit(int(d), int(t), str(m)),
                cancel_cb=lambda: self._cancel,
            )
            self.finished.emit(res if isinstance(res, dict) else {})
        except EtfFlowCancelled:
            self.failed.emit("已取消历史回补")
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
