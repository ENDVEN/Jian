"""宽基 ETF 份额专题 · 后台刷新线程（★2.30 / ETF-FLOW-TOPIC M1）。

页面不直接联网、不自造 QThread：一律经 `ui.workers.EtfFlowRefreshWorker`。
"""
from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

from data.etf_flow_cost_service import load_cost_page_data
from data.etf_flow_feed import EtfFlowCancelled
from data.etf_flow_service import (backfill_history, backfill_range,
                                   refresh_pool)
from data.rescue_monitor_service import (load_rescue_page_data,
                                         refresh_rescue_data)

__all__ = ["EtfFlowRefreshWorker", "EtfFlowBackfillWorker",
           "EtfFlowRangeBackfillWorker", "RescueRefreshWorker",
           "CostPageLoadWorker", "RescuePageLoadWorker"]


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


class RescueRefreshWorker(QThread):
    """救市监测独立刷新：只增量刷新两融账户统计（只影响救市页数据）。"""

    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, timeout: float = 15.0, workers: int = 4, parent=None):
        super().__init__(parent)
        self._timeout = float(timeout or 15.0)
        self._workers = int(workers or 4)

    def run(self) -> None:  # noqa: D401
        try:
            res = refresh_rescue_data(timeout=self._timeout, workers=self._workers)
            self.finished.emit(res if isinstance(res, dict) else {})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class CostPageLoadWorker(QThread):
    """成本跟踪页数据后台加载（★2.59 / 交易系统性能阶段 B）。

    只做只读纯数据计算并把结果 dict 发回 GUI 线程；不触碰任何 QWidget。
    """

    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, pool=None, as_of_date=None, round_index=None, parent=None):
        super().__init__(parent)
        self._pool = list(pool) if pool is not None else None
        self._as_of = as_of_date
        self._round_index = round_index

    def run(self) -> None:  # noqa: D401
        try:
            data = load_cost_page_data(pool=self._pool, as_of_date=self._as_of,
                                       round_index=self._round_index)
            self.finished.emit(data if isinstance(data, dict) else {})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class RescuePageLoadWorker(QThread):
    """救市监测页本地数据后台加载（只读缓存计算；与联网刷新 Worker 分离）。"""

    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, as_of: str = "", parent=None):
        super().__init__(parent)
        self._as_of = str(as_of or "")

    def run(self) -> None:  # noqa: D401
        try:
            data = load_rescue_page_data(as_of=self._as_of)
            self.finished.emit(data if isinstance(data, dict) else {})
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


class EtfFlowRangeBackfillWorker(QThread):
    """批量历史回补（区间）：分块提交、断点续传、可取消。"""

    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, pool=None, start_date: str = "", end_date: str = "",
                 include_nav: bool = True, parent=None):
        super().__init__(parent)
        self._pool = pool
        self._start_date = str(start_date or "")
        self._end_date = str(end_date or "")
        self._include_nav = bool(include_nav)
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:  # noqa: D401
        try:
            res = backfill_range(
                pool=self._pool,
                start_date=self._start_date,
                end_date=self._end_date,
                include_nav=self._include_nav,
                progress_cb=lambda d, t, m: self.progress.emit(int(d), int(t), str(m)),
                cancel_cb=lambda: self._cancel,
            )
            self.finished.emit(res if isinstance(res, dict) else {})
        except EtfFlowCancelled:
            self.failed.emit("已取消批量回补")
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
