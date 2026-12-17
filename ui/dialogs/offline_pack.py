# ui/dialogs/offline_pack.py
"""离线数据包弹窗（DATA-PACK DP2）—— 导入预览/合并/覆盖/校验/回执 + 首次启动引导。

界面统一叫「离线数据包」；只做展示与 QThread 调度，读写/校验/回滚全在 data/data_pack.py。
"""
from __future__ import annotations

import os

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QFileDialog, QFrame,
                             QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QMessageBox, QProgressBar,
                             QPushButton, QRadioButton, QVBoxLayout)

from data.data_pack import installed_status
from data.pack_adapters import PackRoots
from ui.dialogs.offline_pack_first import FirstRunPackDialog  # noqa: F401 —— 兼容旧导入路径
from ui.workers import (DataPackImportWorker, DataPackInspectWorker,
                        DataPackVerifyInstalledWorker)
from ui.widgets.custom_widgets import FLAT_QSS_WIDE
from ui.widgets.offline_pack_parts import (asset_item_text, fmt_bytes,
                                           import_receipt_text, installed_text,
                                           pack_info_text, plan_summary_text,
                                           selected_asset_keys,
                                           verify_installed_text)

_CARD_QSS = "QFrame { background:#FFFFFF; border:1px solid #E4E9F0; border-radius:10px; }"
_PRIMARY_QSS = ("QPushButton { background:#1976D2; color:white; font-weight:bold; "
                "padding:8px 18px; border:none; border-radius:8px; }"
                "QPushButton:hover { background:#1565C0; }"
                "QPushButton:disabled { background:#AFC7E3; }")


class OfflinePackDialog(QDialog):
    """离线数据包：安装状态 / 选择包 / 预览差异 / 默认合并或覆盖所选分区 / 进度回执。"""
    imported = pyqtSignal(object)
    export_requested = pyqtSignal()

    def __init__(self, parent=None, *, roots: PackRoots = None):
        super().__init__(parent)
        self._roots = roots or PackRoots.default()
        self._pack_path = ""
        self._verify = None
        self._plan = None
        self._plan_error = ""
        self._worker = None
        self._worker_kind = ""
        self._busy = False
        self._close_when_done = False
        self._imported_report = None
        self.setWindowTitle("离线数据包")
        self.setModal(False)
        self.resize(760, 640)
        self._build_ui()
        self._refresh_installed()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)
        title = QLabel("📦 离线数据包")
        title.setStyleSheet("font-size:20px; font-weight:bold; color:#212121;")
        root.addWidget(title)
        intro = QLabel(
            "离线数据包 = 预置历史数据（股票/ETF/指数/期货/财报等），装好即用。\n"
            "导入前会校验完整性、列合约与是否被篡改；默认「缺则补、旧则更新」，不删本地自有数据。")
        intro.setWordWrap(True)
        intro.setStyleSheet("font-size:12.5px; color:#5B6472;")
        root.addWidget(intro)

        st_card = QFrame()
        st_card.setStyleSheet(_CARD_QSS)
        st_lay = QHBoxLayout(st_card)
        st_lay.setContentsMargins(12, 10, 12, 10)
        self.lbl_installed = QLabel("尚未安装离线数据包")
        self.lbl_installed.setWordWrap(True)
        self.lbl_installed.setStyleSheet("font-size:12.5px; color:#1F2430;")
        st_lay.addWidget(self.lbl_installed, 1)
        self.btn_verify = QPushButton("校验完整性")
        self.btn_verify.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_verify.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_verify.setToolTip("核对本地已导入文件与安装清单（缺失 / 被改动分开报）")
        self.btn_verify.clicked.connect(self._start_verify_installed)
        st_lay.addWidget(self.btn_verify)
        root.addWidget(st_card)

        pick = QHBoxLayout()
        self.btn_choose = QPushButton("选择离线数据包…")
        self.btn_choose.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_choose.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_choose.clicked.connect(self._choose_pack)
        pick.addWidget(self.btn_choose)
        self.lbl_file = QLabel("尚未选择数据包")
        self.lbl_file.setStyleSheet("font-size:12.5px; color:#5B6472;")
        self.lbl_file.setWordWrap(True)
        pick.addWidget(self.lbl_file, 1)
        self.btn_open_export = QPushButton("导出本机数据包…")
        self.btn_open_export.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_open_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_export.setToolTip("把本机数据湖的公共数据导出为 .jianpack（可选资产 / 测试抽样）")
        self.btn_open_export.clicked.connect(self.export_requested.emit)
        pick.addWidget(self.btn_open_export)
        root.addLayout(pick)
        self.lbl_pack_info = QLabel("")
        self.lbl_pack_info.setWordWrap(True)
        self.lbl_pack_info.setStyleSheet("font-size:12.5px; color:#1F2430;")
        root.addWidget(self.lbl_pack_info)

        self.asset_list = QListWidget()
        self.asset_list.setStyleSheet(
            "QListWidget { font-size:12.5px; border:1px solid #E4E9F0; border-radius:8px; }"
            "QListWidget::item { padding:4px 2px; }")
        self.asset_list.setMinimumHeight(150)
        self.asset_list.itemChanged.connect(self._on_asset_changed)
        root.addWidget(self.asset_list, 1)

        mode_row = QHBoxLayout()
        self.radio_merge = QRadioButton("默认合并：缺则补 · 旧则更新 · 不删本地自有")
        self.radio_merge.setChecked(True)
        self.radio_merge.setToolTip("按文件比较：本地缺失则补；包内更新/历史更长才更新；不删除本地文件")
        self.radio_overwrite = QRadioButton("覆盖所选分区：先备份本地，再整区替换")
        self.radio_overwrite.setToolTip("对勾选的资产：先把本地文件备份到 data_pack_backups，再清空并替换为包内文件")
        self._mode_group = QButtonGroup(self)
        self._mode_group.addButton(self.radio_merge)
        self._mode_group.addButton(self.radio_overwrite)
        self.radio_merge.toggled.connect(self._on_mode_toggled)
        mode_row.addWidget(self.radio_merge)
        mode_row.addWidget(self.radio_overwrite)
        mode_row.addStretch()
        root.addLayout(mode_row)

        self.lbl_plan = QLabel("请选择数据包并等待校验。")
        self.lbl_plan.setWordWrap(True)
        self.lbl_plan.setStyleSheet("font-size:12.5px; color:#1F2430;")
        root.addWidget(self.lbl_plan)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.hide()
        root.addWidget(self.progress)

        self.lbl_status = QLabel("就绪")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#1976D2;")
        root.addWidget(self.lbl_status)

        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_cancel_import = QPushButton("取消导入")
        self.btn_cancel_import.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_cancel_import.setEnabled(False)
        self.btn_cancel_import.clicked.connect(self._cancel_import)
        btns.addWidget(self.btn_cancel_import)
        self.btn_import = QPushButton("开始导入")
        self.btn_import.setStyleSheet(_PRIMARY_QSS)
        self.btn_import.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self._start_import)
        btns.addWidget(self.btn_import)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_close.clicked.connect(self.reject)
        btns.addWidget(self.btn_close)
        root.addLayout(btns)

    def _refresh_installed(self):
        st = installed_status(self._roots)
        self.lbl_installed.setText(installed_text(st))
        self.btn_verify.setEnabled(bool(st.get("packs")))

    def _current_mode(self) -> str:
        return "overwrite" if self.radio_overwrite.isChecked() else "merge"

    def _set_busy(self, busy: bool, kind: str = ""):
        self._busy = bool(busy)
        self._worker_kind = str(kind or "") if busy else ""
        for w in (self.btn_choose, self.btn_open_export, self.btn_verify,
                  self.asset_list, self.radio_merge, self.radio_overwrite):
            w.setEnabled(not busy)
        self.btn_import.setEnabled((not busy) and bool(selected_asset_keys(self.asset_list))
                                   and bool(self._verify and self._verify.get("ok")))
        self.btn_cancel_import.setEnabled(bool(busy and kind in ("import", "verify")))
        self.btn_close.setEnabled(not busy)
        if busy and kind in ("import", "verify"):
            self.progress.setRange(0, 0)
            self.progress.show()
        elif not busy:
            self.progress.hide()

    def _choose_pack(self):
        if self._worker is not None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择离线数据包", "", "离线数据包 (*.jianpack);;所有文件 (*)")
        if path:
            self.load_pack(path)

    def load_pack(self, path: str):
        if self._worker is not None:
            return
        self._pack_path = str(path or "")
        self._verify = None
        self._plan = None
        self._plan_error = ""
        self._imported_report = None
        self.lbl_file.setText(self._pack_path or "尚未选择数据包")
        self.lbl_pack_info.setText("")
        self.asset_list.clear()
        self.lbl_plan.setText("正在校验并计算导入预览…")
        self._start_inspect()

    def _start_inspect(self):
        if not self._pack_path or self._worker is not None:
            return
        self._set_busy(True, "inspect")
        self.progress.setRange(0, 0)
        self.progress.show()
        self.lbl_status.setText("正在校验数据包并计算导入预览（不会改动本地数据）…")
        w = DataPackInspectWorker(self._pack_path, roots=self._roots,
                                  mode=self._current_mode(), parent=self)
        w.finished_ok.connect(self._on_inspect_ok)
        w.failed.connect(self._on_inspect_failed)
        w.finished.connect(self._on_worker_finished)
        self._worker = w
        w.start()

    def _on_inspect_ok(self, res: dict):
        self.progress.hide()
        self._verify = (res or {}).get("verify") or {}
        self._plan = (res or {}).get("plan")
        self._plan_error = str((res or {}).get("plan_error") or "")
        ok = bool(self._verify.get("ok"))
        if not ok:
            self.asset_list.clear()
            self.lbl_plan.setText("校验未通过，无法导入。")
            errs = self._verify.get("errors") or []
            self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
            self.lbl_status.setText("校验失败：" + "；".join(errs[:4]))
            self._set_busy(False)
            self._update_plan_summary()
            return
        manifest = self._verify.get("manifest") or {}
        self.lbl_pack_info.setText(
            pack_info_text(manifest, self._verify.get("warnings") or []))
        self._populate_assets()
        self._set_busy(False)
        if self._plan_error:
            self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
            self.lbl_status.setText("导入计划计算失败：" + self._plan_error)
        else:
            self.lbl_status.setStyleSheet("font-size:12.5px; color:#1976D2;")
            self.lbl_status.setText("校验通过。预览差异后点「开始导入」。")
        self._update_plan_summary()

    def _on_inspect_failed(self, msg: str):
        self.progress.hide()
        self._verify = None
        self._plan = None
        self.asset_list.clear()
        self.lbl_plan.setText("请选择一个有效的 .jianpack 文件。")
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
        self.lbl_status.setText("读取数据包失败：" + str(msg))
        self._set_busy(False)
        self.btn_import.setEnabled(False)

    def _populate_assets(self):
        self.asset_list.blockSignals(True)
        self.asset_list.clear()
        plan_assets = (self._plan or {}).get("assets") or {}
        verify_assets = (self._verify or {}).get("assets") or {}
        for key, a in plan_assets.items():
            item = QListWidgetItem(asset_item_text(key, a))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip("取消勾选可跳过该资产")
            self.asset_list.addItem(item)
        for key, a in verify_assets.items():
            if a.get("compatible"):
                continue
            item = QListWidgetItem(
                f"⚠ {key} · {a.get('display_name') or key} —— 已跳过：{a.get('reason') or '当前版本不支持'}")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setToolTip("数据包内包含当前版本不支持的数据类型；升级软件后重新导入即可")
            self.asset_list.addItem(item)
        self.asset_list.blockSignals(False)

    def _on_asset_changed(self, *_args):
        self._update_plan_summary()

    def _update_plan_summary(self):
        if not self._plan:
            if self._verify and not self._verify.get("ok"):
                self.btn_import.setEnabled(False)
            return
        keys = selected_asset_keys(self.asset_list)
        overwrite = self._current_mode() == "overwrite"
        self.lbl_plan.setText(plan_summary_text(self._plan, keys, overwrite))
        busy = self._busy
        self.btn_import.setEnabled(bool(not busy and keys and self._verify
                                        and self._verify.get("ok") and not self._plan_error))

    def _on_mode_toggled(self, _checked=False):
        if not self._pack_path or self._worker is not None:
            return
        QTimer.singleShot(0, self._start_inspect_after_mode)

    def _start_inspect_after_mode(self):
        if not self._pack_path or self._worker is not None:
            return
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#1976D2;")
        self.lbl_status.setText("正在按新的导入方式重新计算预览…")
        self.lbl_plan.setText("正在重新计算导入计划…")
        self._start_inspect()

    def _start_import(self):
        if not self._pack_path or self._worker is not None:
            return
        keys = selected_asset_keys(self.asset_list)
        if not keys or not self._verify or not self._verify.get("ok"):
            return
        mode = self._current_mode()
        if mode == "overwrite":
            reply = QMessageBox.question(
                self, "确认覆盖所选分区",
                "「覆盖所选分区」会先把所选资产的本地文件备份到 data_pack_backups，\n"
                "再清空这些分区并替换为包内文件（包外文件会被移除）。\n\n确定继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._set_busy(True, "import")
        self._imported_report = None
        self.progress.setRange(0, 0)
        self.progress.show()
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#1976D2;")
        self.lbl_status.setText("正在导入离线数据包…")
        w = DataPackImportWorker(self._pack_path, roots=self._roots, mode=mode,
                                 asset_keys=keys, parent=self)
        w.progress.connect(self._on_import_progress)
        w.finished_ok.connect(self._on_import_ok)
        w.failed.connect(self._on_import_failed)
        w.cancelled.connect(self._on_import_cancelled)
        w.finished.connect(self._on_worker_finished)
        self._worker = w
        w.start()

    def _on_import_progress(self, done: int, total: int, msg: str):
        total = max(1, int(total or 1))
        self.progress.setRange(0, total)
        self.progress.setValue(max(0, min(total, int(done or 0))))
        self.lbl_status.setText(f"正在导入 {done}/{total} · {msg}")

    def _on_import_ok(self, report: dict):
        self._imported_report = report or {}
        rep = self._imported_report
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#2E7D32;")
        self.lbl_status.setText(import_receipt_text(rep))
        self._refresh_installed()
        self._set_busy(False)
        self.imported.emit(rep)

    def _on_import_failed(self, msg: str):
        self._set_busy(False)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
        self.lbl_status.setText("导入失败（已回滚）：" + str(msg))
        self._refresh_installed()

    def _on_import_cancelled(self, msg: str):
        self._set_busy(False)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#E65100;")
        self.lbl_status.setText("已取消导入：已回滚已写入文件。" + str(msg or ""))
        self._refresh_installed()

    def _cancel_import(self):
        w = self._worker
        if w is not None and hasattr(w, "cancel"):
            w.cancel()
            self.lbl_status.setText("正在取消并回滚已写入文件…")

    def _start_verify_installed(self):
        if self._worker is not None:
            return
        self._set_busy(True, "verify")
        self.progress.setRange(0, 0)
        self.progress.show()
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#1976D2;")
        self.lbl_status.setText("正在校验已安装文件…")
        w = DataPackVerifyInstalledWorker(roots=self._roots, parent=self)
        w.progress.connect(lambda d, t, m: self.lbl_status.setText(f"正在校验 {d} · {m}"))
        w.finished_ok.connect(self._on_verify_installed_ok)
        w.failed.connect(self._on_verify_installed_failed)
        w.finished.connect(self._on_worker_finished)
        self._worker = w
        w.start()

    def _on_verify_installed_ok(self, rep: dict):
        self._set_busy(False)
        text, ok_all = verify_installed_text(rep)
        self.lbl_status.setStyleSheet(
            "font-size:12.5px; color:" + ("#2E7D32" if ok_all else "#E65100") + ";")
        self.lbl_status.setText(text)

    def _on_verify_installed_failed(self, msg: str):
        self._set_busy(False)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
        self.lbl_status.setText("校验已安装文件失败：" + str(msg))

    def _on_worker_finished(self):
        w = self.sender()
        if w is not None and w is self._worker:
            self._worker = None
            if isinstance(w, (DataPackImportWorker, DataPackVerifyInstalledWorker)):
                # 结果信号先到，这里只负责清状态；若结果处理漏了 busy 兜底一次
                self._set_busy(False)
            if not self._busy:
                self._update_plan_summary()
            w.deleteLater()
        if self._close_when_done:
            self._close_when_done = False
            self.close()

    def shutdown(self):
        w = self._worker
        if w is not None and w.isRunning():
            if hasattr(w, "cancel"):
                w.cancel()
            w.wait(5000)

    def closeEvent(self, event):  # noqa: N802
        if self._worker is not None and self._worker.isRunning():
            self._close_when_done = True
            if hasattr(self._worker, "cancel"):
                self._worker.cancel()
            event.ignore()
            return
        super().closeEvent(event)
