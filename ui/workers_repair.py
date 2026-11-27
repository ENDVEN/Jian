# ui/workers_repair.py
"""数据修复 Worker（P5）。线程只做调度，闸门/备份/替换全在 data/repair.py。"""
from __future__ import annotations

import logging

from PyQt6.QtCore import QThread, pyqtSignal

from data.market_db import get_lake
from data.repair import RepairPlan, apply_plan
from data.sync_service import MarketSyncService

logger = logging.getLogger(__name__)


class RepairWorker(QThread):
    """执行 RepairPlan；取消只在当前标的结束后生效。"""

    progress = pyqtSignal(int, int, str)   # done, total, symbol
    finished = pyqtSignal(object, bool)    # results, cancelled
    failed = pyqtSignal(str)

    def __init__(self, plan: RepairPlan, lake=None, parent=None):
        super().__init__(parent)
        self._plan = plan
        self._lake = lake or get_lake()
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        service = MarketSyncService()

        def _fetch(symbol: str, zone: str):
            return service.fetch_for_repair(symbol, zone)

        try:
            results = apply_plan(
                self._lake, self._plan, _fetch,
                progress=self.progress.emit,
                should_stop=lambda: self._cancel)
            self.finished.emit(results, self._cancel)
        except Exception as e:  # noqa: BLE001 —— 线程边界必须回包
            logger.exception("数据修复异常: %s", e)
            self.failed.emit(f"{type(e).__name__}: {e}")
