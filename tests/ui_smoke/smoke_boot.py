"""UI smoke 子集：离屏启动主窗口 + 惰性建页 + 组合页首次可见。

只依赖 tests/seed_data.py 的临时数据湖；不读 ~/.jian_data、不联网。
CI 用它替代“全量 16k 行冒烟”的高成本路径；全量冒烟仍是发布前本地必跑。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("JIAN_AUTO_DAILY", "0")
os.environ.setdefault("JIAN_AUTO_BACKFILL", "0")
os.environ.setdefault("JIAN_CATALOG", "0")
os.environ.setdefault("JIAN_SCHEDULER", "0")

for _stream in (sys.stdout, sys.stderr):
    _reconf = getattr(_stream, "reconfigure", None)
    if callable(_reconf):
        try:
            _reconf(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    from config import settings

    root = tempfile.mkdtemp(prefix="jian_ui_smoke_")
    settings.USER_DATA_DIR = root
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool) -> None:
        checks.append((name, bool(ok)))

    try:
        from tests.seed_data import seed_lake
        seed_lake(root)

        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])

        from core.preferences import preferences
        preferences.path = os.path.join(root, "preferences.json")

        # 崩溃报告器：UI 冒烟只验“能生成可复制报告”，不弹窗、不安装全局 hook。
        from ui.crash_reporter import CrashReporter
        _cr = CrashReporter(app, log_dir=os.path.join(root, "logs"),
                            show_dialog=False)
        try:
            raise ValueError("ui-smoke-crash-probe")
        except ValueError:
            _cr_path, _cr_text = _cr.write_exception(*sys.exc_info(), source="ui_smoke")
        check("崩溃报告能落盘且包含版本/异常栈",
              _cr_path.exists() and "ui-smoke-crash-probe" in _cr_text
              and "ValueError" in _cr_text and "v" in _cr_text)

        from ui import main_window as mw

        class _NoUpdate:
            class _Signal:
                def connect(self, *_a, **_k):
                    pass

            def __init__(self, *args, **kwargs):
                self.update_available = self._Signal()

            def start(self):
                pass

        mw.UpdateCheckerThread = _NoUpdate
        win = mw.JianMainWindow()
        win.show()
        app.processEvents()

        check("主窗口只建首屏，懒加载未失效",
              set(win._built_pages) == {"overview"})
        check("组合页构造期不渲染",
              win.page_portfolio._loaded is False)
        win.switch_to("portfolio")
        app.processEvents()
        check("首次切到组合页才渲染",
              win.page_portfolio._loaded is True
              and win.content_area.currentWidget() is win.page_portfolio)
        win.switch_to("market")
        app.processEvents()
        check("行情页可切换", win.content_area.currentWidget() is win.page_market)
        check("页面栈仍只有已访问的页面",
              set(win._built_pages) == {"overview", "portfolio", "market"})
        from pathlib import Path
        _main_src = (Path(ROOT) / "main.py").read_text(encoding="utf-8")
        check("main.py 先装崩溃报告器，再导入主窗口",
              _main_src.find("install_crash_reporter") <
              _main_src.find("from ui.main_window import JianMainWindow"))
        win.close()
        app.processEvents()

        # P5 修复 Worker：临时湖 + 假服务，验证“执行 → 备份 → 回读”链路。
        import pandas as _pd
        from unittest.mock import patch as _patch
        from data.market_db import DataLakeManager as _Lake
        from data.repair import (RepairCandidate as _RC,
                                 RepairPlan as _RP)
        from data.sync_service import ZONE_KLINE as _ZK
        from ui.workers_repair import RepairWorker as _RW

        _repair_root = tempfile.mkdtemp(prefix="jian_ui_repair_")
        _old_root = settings.USER_DATA_DIR
        settings.USER_DATA_DIR = _repair_root
        try:
            _lake = _Lake()
            _dates = _pd.bdate_range("2026-01-05", periods=10)
            _old = _pd.DataFrame({
                "date": _dates, "open": 10.0, "high": 10.1,
                "low": 9.9, "close": 10.0, "volume": 1000.0})
            _new = _old.copy()
            _new["open"] = 12.0
            _new["high"] = 12.1
            _new["low"] = 11.9
            _new["close"] = 12.0
            _lake.save_data(_ZK, "600000", _old)
            _plan = _RP(zone=_ZK, total=1,
                        candidates=[_RC("600000", ("非正价",))])
            _got = []
            _worker = _RW(_plan, lake=_lake)
            _worker.finished.connect(
                lambda results, cancelled: _got.append((results, cancelled)))

            class _FakeService:
                def fetch_for_repair(self, _symbol, _zone):
                    return _new

            with _patch("ui.workers_repair.MarketSyncService",
                        return_value=_FakeService()):
                _worker.run()
            _res = _got[0][0] if _got else []
            check("P5 修复 Worker 执行/备份/回读",
                  len(_res) == 1 and _res[0].status == "ok"
                  and bool(_res[0].backup)
                  and abs(float(_lake.load_data(_ZK, "600000")["close"].iloc[0]) - 12.0) < 1e-9)
        finally:
            settings.USER_DATA_DIR = _old_root
            shutil.rmtree(_repair_root, ignore_errors=True)
    except Exception:
        traceback.print_exc()
        shutil.rmtree(root, ignore_errors=True)
        return 1
    finally:
        shutil.rmtree(root, ignore_errors=True)

    ok = sum(1 for _n, v in checks if v)
    bad = [n for n, v in checks if not v]
    for name, passed in checks:
        print(("[OK] " if passed else "[FAIL] ") + name)
    print(f"===== UI_SMOKE 通过 {ok} · 失败 {len(bad)} =====")
    sys.stdout.flush()
    # QThread/Qt 卸载期可能拖住 ExitProcess；结果已打印，硬退出即可。
    os._exit(0 if not bad else 1)


if __name__ == "__main__":
    raise SystemExit(main())
