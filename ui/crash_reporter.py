# ui/crash_reporter.py
"""崩溃报告：把“软件突然没了”变成可复制的诊断文件。

覆盖三类：
1. 主线程未捕获异常（Qt 槽里的异常也走这里）；
2. Python 子线程未捕获异常；
3. 原生崩溃（faulthandler 捕获 SIGSEGV / SIGABRT 的 C 栈）。

产物都在 `<USER_DATA_DIR>/logs/`：
- `crash_YYYY...txt`：Python 栈 + 版本 + 最近日志尾部；
- `crash_native_*.log`：上次原生崩溃的 faulthandler 栈。

⚠ 不记录 Cookie / 口令 / 环境变量；日志尾部只取 app.log 的文本。
"""
from __future__ import annotations

import faulthandler
import logging
import os
import platform
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QMessageBox

from config import settings

logger = logging.getLogger(__name__)

MAX_REPORTS = 20
MAX_DETAIL_CHARS = 14000


def _gui_available() -> bool:
    if QApplication.instance() is None:
        return False
    return str(os.environ.get("QT_QPA_PLATFORM", "")).lower() != "offscreen"


class CrashReporter(QObject):
    """安装 hooks + 生成报告 + 在主线程弹一次可复制的错误窗。"""

    report_ready = pyqtSignal(str, str)          # (path, report)

    def __init__(self, app, log_dir: str | None = None, show_dialog: bool = True):
        super().__init__(app)
        self._app = app
        self._log_dir = Path(log_dir or os.path.join(settings.USER_DATA_DIR, "logs"))
        self._show_dialog = bool(show_dialog)
        self._fault_path = self._log_dir / "crash_fault.log"
        self._fault_file = None
        self._previous_native: Path | None = None
        self._last_dialog = 0.0
        self._lock = threading.Lock()
        self._installed = False
        self.report_ready.connect(self._show_report, Qt.ConnectionType.QueuedConnection)

    # ==========================================
    # 安装 / 退出清理
    # ==========================================
    def install(self) -> "CrashReporter":
        if self._installed:
            return self
        self._installed = True
        try:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            self._prepare_previous_native()
            # faulthandler 要二进制文件；退出时正常删掉空文件，异常退出就留下给下次启动。
            self._fault_file = open(self._fault_path, "wb", buffering=0)
            faulthandler.enable(file=self._fault_file, all_threads=True)
        except Exception as e:                      # noqa: BLE001 —— 报告器失败不拦启动
            logger.warning("faulthandler 安装失败（不影响使用）: %s", e)

        sys.excepthook = self._sys_hook
        try:
            threading.excepthook = self._thread_hook
        except Exception:                           # noqa: BLE001
            pass
        try:
            self._app.aboutToQuit.connect(self._on_quit)
        except Exception:                           # noqa: BLE001
            pass
        if self._previous_native is not None:
            QTimer.singleShot(250, self._show_previous_native)
        return self

    def _prepare_previous_native(self) -> None:
        """上次原生崩溃的 fault 文件先归档；正常退出时 fault 文件为空会删除。"""
        if not self._fault_path.exists() or self._fault_path.stat().st_size <= 0:
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self._log_dir / f"crash_native_{stamp}_{os.getpid()}.log"
        try:
            os.replace(self._fault_path, target)
            self._previous_native = target
        except OSError as e:
            logger.warning("归档上次原生崩溃日志失败: %s", e)

    def _on_quit(self) -> None:
        try:
            faulthandler.disable()
        except Exception:                           # noqa: BLE001
            pass
        try:
            if self._fault_file is not None:
                self._fault_file.close()
            if self._fault_path.exists() and self._fault_path.stat().st_size == 0:
                self._fault_path.unlink()
        except OSError:
            pass

    # ==========================================
    # hooks
    # ==========================================
    def _sys_hook(self, exc_type, exc_value, exc_tb) -> None:
        self._handle("main", exc_type, exc_value, exc_tb)

    def _thread_hook(self, args) -> None:
        self._handle("thread", args.exc_type, args.exc_value, args.exc_traceback)

    def _handle(self, source: str, exc_type, exc_value, exc_tb) -> None:
        try:
            traceback.print_exception(exc_type, exc_value, exc_tb, file=sys.stderr)
        except Exception:                           # noqa: BLE001
            pass
        try:
            path, report = self.write_exception(exc_type, exc_value, exc_tb,
                                               source=source)
        except Exception as e:                      # noqa: BLE001 —— 绝不能因报告失败再炸
            logger.warning("崩溃报告写入失败: %s", e)
            return
        try:
            if threading.current_thread() is threading.main_thread():
                # 主线程异常（含启动/槽函数）直接弹，避免事件循环尚未起来时提示丢失；
                # 子线程异常仍走队列，绝不在 worker 线程碰 Qt Widgets。
                self._show_report(str(path), report)
            else:
                self.report_ready.emit(str(path), report)
        except Exception:                           # noqa: BLE001
            pass

    # ==========================================
    # 报告
    # ==========================================
    def write_exception(self, exc_type, exc_value, exc_tb,
                        source: str = "main") -> tuple[Path, str]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        self._log_dir.mkdir(parents=True, exist_ok=True)
        path = self._log_dir / f"crash_{stamp}_{os.getpid()}.txt"
        report = self._format_report(source, exc_type, exc_value, exc_tb)
        path.write_text(report, encoding="utf-8")
        self._prune_reports()
        return path, report

    def _format_report(self, source: str, exc_type, exc_value, exc_tb) -> str:
        now = datetime.now().astimezone()
        lines = [
            "Jian 崩溃/异常诊断报告",
            f"时间: {now.isoformat(timespec='seconds')}",
            f"版本: {settings.APP_NAME} v{settings.APP_VERSION}",
            f"来源: {source}",
            f"平台: {platform.platform()}  Python {sys.version.split()[0]}",
            f"进程: {os.getpid()}",
            "",
            "===== 异常栈 =====",
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)).rstrip(),
            "",
            "===== 最近日志（末尾 80 行；不含凭据） =====",
            self._log_tail(80),
            "",
            "===== 说明 =====",
            "此文件可直接复制给开发者定位；若为原生崩溃，同目录 crash_native_*.log 含 C 栈。",
        ]
        return "\n".join(lines)

    @staticmethod
    def _log_tail(n: int) -> str:
        try:
            log = Path(settings.USER_DATA_DIR) / "logs" / "app.log"
            if not log.exists():
                return "（无 app.log）"
            data = log.read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(data[-n:]) or "（空日志）"
        except Exception as e:                      # noqa: BLE001
            return f"（读取日志失败：{type(e).__name__}: {e}）"

    def _prune_reports(self) -> None:
        try:
            files = sorted(self._log_dir.glob("crash_*.txt"),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[MAX_REPORTS:]:
                old.unlink(missing_ok=True)
        except Exception:                           # noqa: BLE001
            pass

    # ==========================================
    # 弹窗（统一回到主线程）
    # ==========================================
    def _show_report(self, path: str, report: str) -> None:
        if not (self._show_dialog and _gui_available()):
            return
        now = time.monotonic()
        if now - self._last_dialog < 1.0:            # 连环异常只弹一次，避免刷屏
            return
        self._last_dialog = now
        try:
            box = QMessageBox()
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("程序遇到了一个错误（已生成诊断报告）")
            box.setText("这一步出错了，程序已把详细信息保存下来；其余功能通常还能继续使用。")
            box.setInformativeText(f"诊断文件：\n{path}\n\n可点「复制报告」后直接发给开发者。")
            box.setDetailedText(report[-MAX_DETAIL_CHARS:])
            copy_btn = box.addButton("复制报告", QMessageBox.ButtonRole.ActionRole)
            open_btn = box.addButton("打开日志目录", QMessageBox.ButtonRole.ActionRole)
            box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is copy_btn:
                QApplication.clipboard().setText(report)
            elif box.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_dir)))
        except Exception as e:                      # noqa: BLE001 —— 弹窗失败只影响提示
            logger.warning("崩溃提示窗失败: %s", e)

    def _show_previous_native(self) -> None:
        if self._previous_native is None or not (self._show_dialog and _gui_available()):
            return
        try:
            text = self._previous_native.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = "（无法读取原生崩溃日志）"
        try:
            box = QMessageBox()
            box.setIcon(QMessageBox.Icon.Critical)
            box.setWindowTitle("上次运行异常退出")
            box.setText("检测到上次运行发生了原生崩溃。日志已保存，可复制反馈。")
            box.setInformativeText(str(self._previous_native))
            box.setDetailedText(text[-MAX_DETAIL_CHARS:])
            copy_btn = box.addButton("复制日志", QMessageBox.ButtonRole.ActionRole)
            open_btn = box.addButton("打开日志目录", QMessageBox.ButtonRole.ActionRole)
            box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is copy_btn:
                QApplication.clipboard().setText(text)
            elif box.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_dir)))
        except Exception as e:                      # noqa: BLE001
            logger.warning("上次崩溃提示窗失败: %s", e)


_REPORTER: CrashReporter | None = None


def install_crash_reporter(app, log_dir: str | None = None,
                           show_dialog: bool = True) -> CrashReporter:
    """进程级安装一次；重复调用直接返回已有实例。"""
    global _REPORTER
    if _REPORTER is None:
        _REPORTER = CrashReporter(app, log_dir=log_dir, show_dialog=show_dialog)
        _REPORTER.install()
    return _REPORTER
