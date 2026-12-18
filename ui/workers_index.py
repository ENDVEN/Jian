"""指数估值 · 后台刷新线程（★2.43 / INDEX-VALUATION）。

页面不直接联网、不自造 QThread：统一经 `ui.workers.IndexValuationRefreshWorker`。
"""
from __future__ import annotations

import threading

from PyQt6.QtCore import QThread, pyqtSignal

__all__ = ["IndexValuationRefreshWorker", "IndexValuationDetailWorker",
           "SelfCalcMaintenanceWorker"]

# 后台自动维护单次上限（避免一次启动打太多网络请求；手动脚本/入口不限）
AUTO_MAX_RAW_PER_RUN = 25
AUTO_MAX_DIVIDENDS_PER_RUN = 60
AUTO_MAX_REPORTS_PER_RUN = 1


class IndexValuationRefreshWorker(QThread):
    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service

    def run(self) -> None:  # noqa: D401
        try:
            res = self._service.refresh()
            self.finished.emit(res if isinstance(res, dict) else {})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc) or type(exc).__name__)


class IndexValuationDetailWorker(QThread):
    """指数详情按需补全（历史底稿 / 10Y 国债收益率 / 成分股）；仍只在 workers 层。"""

    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, service, code: str, force: bool = False, parent=None):
        super().__init__(parent)
        self._service = service
        self._code = str(code or "")
        self._force = bool(force)

    def run(self) -> None:  # noqa: D401
        try:
            res = self._service.refresh_detail(self._code, force=self._force)
            self.finished.emit(res if isinstance(res, dict) else {})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc) or type(exc).__name__)


class SelfCalcMaintenanceWorker(QThread):
    """自算数据补齐/日常维护（分红/财报/raw/成分/自算记录）；可取消且关窗等待更久。"""

    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)
    progress = pyqtSignal(str)
    cancel_wait_ms = 25000      # 单次网络请求可能较慢；关窗时给足退出时间

    def __init__(self, service, *, codes=None, auto: bool = False, parent=None):
        super().__init__(parent)
        self._service = service
        self._codes = list(codes) if codes is not None else None
        self._auto = bool(auto)
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def _on_progress(self, stage: str, info: dict) -> None:
        try:
            tag = str(stage or "")
            item = str((info or {}).get("symbol") or (info or {}).get("code") or "")
            self.progress.emit(f"{tag}: {item}".strip())
        except Exception:  # noqa: BLE001
            pass

    def run(self) -> None:  # noqa: D401
        try:
            kwargs = dict(
                codes=self._codes,
                fetch_constituents=True, fetch_reports=True, fetch_raw=True,
                refresh_dividends=True, force=False,
                record_stock_history=True, record_pilot=True,
                should_stop=self._cancel.is_set,
                progress=self._on_progress,
            )
            if self._auto:
                kwargs.update(
                    max_raw=AUTO_MAX_RAW_PER_RUN,
                    max_dividends=AUTO_MAX_DIVIDENDS_PER_RUN,
                    max_reports=AUTO_MAX_REPORTS_PER_RUN,
                )
            res = self._service.run(**kwargs)
            self.finished.emit(res if isinstance(res, dict) else {})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc) or type(exc).__name__)
