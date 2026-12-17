# ui/dialogs/offline_pack_export.py
"""离线数据包 · 导出本机数据弹窗（DATA-PACK DP3）。

把当前用户数据湖里**登记表白名单内的公共数据**导出为 `.jianpack`：
可选资产 / full 或 test 抽样 / 输出路径 / 后台构建（可取消）/ 回执含 SHA256。
不打包私有/凭据/派生缓存（由 data/pack_registry.py 白名单保证）。
"""
from __future__ import annotations

import os
from datetime import datetime

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QFileDialog, QFrame,
                             QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox,
                             QProgressBar, QPushButton, QRadioButton,
                             QSpinBox, QVBoxLayout)

from data import pack_adapters as ad
from data.pack_registry import default_asset_keys, packable_assets
from ui.workers import DataPackBuildWorker
from ui.widgets.custom_widgets import FLAT_QSS_WIDE
from ui.widgets.offline_pack_parts import (
    export_asset_text, export_asset_tooltip, export_receipt_text,
    export_summary_text, selected_asset_keys,
)

_CARD_QSS = "QFrame { background:#FFFFFF; border:1px solid #E4E9F0; border-radius:10px; }"
_PRIMARY_QSS = ("QPushButton { background:#1976D2; color:white; font-weight:bold; "
                "padding:8px 18px; border:none; border-radius:8px; }"
                "QPushButton:hover { background:#1565C0; }"
                "QPushButton:disabled { background:#AFC7E3; }")

__all__ = ["OfflinePackExportDialog"]


class OfflinePackExportDialog(QDialog):
    """导出本机公共数据为离线数据包（`.jianpack`）。"""
    exported = pyqtSignal(object)

    def __init__(self, parent=None, *, roots: ad.PackRoots = None):
        super().__init__(parent)
        self._roots = roots or ad.PackRoots.default()
        self._stats: dict = {}
        self._worker = None
        self._busy = False
        self._close_when_done = False
        self._result = None
        self.setWindowTitle("导出离线数据包")
        self.setModal(False)
        self.resize(800, 680)
        self._build_ui()
        self._load_assets()
        self._set_busy(False)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)
        title = QLabel("📤 导出离线数据包")
        title.setStyleSheet("font-size:20px; font-weight:bold; color:#212121;")
        root.addWidget(title)
        intro = QLabel(
            "把当前本机的公共数据（行情/参考数据）导出为 `.jianpack`，可拷到另一台机器用「📦 离线数据包」导入。\n"
            "只导出代码登记表内的公共资产，不含偏好/组合/凭据/回测/派生缓存；包内自动附带来源说明与许可文件。")
        intro.setWordWrap(True)
        intro.setStyleSheet("font-size:12.5px; color:#5B6472;")
        root.addWidget(intro)

        card = QFrame()
        card.setStyleSheet(_CARD_QSS)
        grid = QGridLayout(card)
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        default_version = datetime.now().strftime("%Y%m%d")
        self.edit_pack_id = QLineEdit("jian-market")
        self.edit_pack_id.setToolTip("数据包逻辑 ID（用于导入记录/后续更新识别）")
        self.edit_version = QLineEdit(default_version)
        self.edit_version.setToolTip("版本号；可写季度如 2026Q4 或日期 20261217")
        grid.addWidget(QLabel("包 ID"), 0, 0)
        grid.addWidget(self.edit_pack_id, 0, 1)
        grid.addWidget(QLabel("版本"), 0, 2)
        grid.addWidget(self.edit_version, 0, 3)
        self.radio_full = QRadioButton("正式包 full（全部已有数据）")
        self.radio_full.setChecked(True)
        self.radio_test = QRadioButton("测试包 test（抽样验证导入）")
        self._type_group = QButtonGroup(self)
        self._type_group.addButton(self.radio_full)
        self._type_group.addButton(self.radio_test)
        self.radio_test.toggled.connect(self._on_mode_changed)
        grid.addWidget(QLabel("导出类型"), 1, 0)
        type_row = QHBoxLayout()
        type_row.addWidget(self.radio_full)
        type_row.addWidget(self.radio_test)
        type_row.addStretch()
        grid.addLayout(type_row, 1, 1, 1, 3)
        self.spin_limit = QSpinBox()
        self.spin_limit.setRange(0, 1000000)
        self.spin_limit.setValue(20)
        self.spin_limit.setSuffix(" 个/资产")
        self.spin_limit.setToolTip("test 包每个资产只取前 N 个主文件；0=不限制")
        self.edit_symbols = QLineEdit("")
        self.edit_symbols.setPlaceholderText("可选：指定标的，如 600519,000001（仅 test 包生效）")
        grid.addWidget(QLabel("测试抽样"), 2, 0)
        grid.addWidget(self.spin_limit, 2, 1)
        grid.addWidget(self.edit_symbols, 2, 2, 1, 2)
        self.edit_out = QLineEdit(os.path.join(
            self._roots.user_data_dir, "exports",
            f"jian-market-{default_version}.jianpack"))
        self.edit_out.setToolTip("输出 .jianpack 文件路径（默认在用户数据目录 exports/ 下）")
        self.btn_browse = QPushButton("浏览…")
        self.btn_browse.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_browse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_browse.clicked.connect(self._on_browse)
        grid.addWidget(QLabel("输出文件"), 3, 0)
        grid.addWidget(self.edit_out, 3, 1, 1, 2)
        grid.addWidget(self.btn_browse, 3, 3)
        root.addWidget(card)
        hint = QLabel(
            "发布策略/来源说明由 `data/pack_registry.py` 固定；导出后请用「校验完整性」/重新导入确认，再按需上传 GitHub Releases。")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size:12px; color:#5B6472;")
        root.addWidget(hint)

        self.asset_list = QListWidget()
        self.asset_list.setStyleSheet(
            "QListWidget { font-size:12.5px; border:1px solid #E4E9F0; border-radius:8px; }"
            "QListWidget::item { padding:3px 2px; }")
        self.asset_list.setMinimumHeight(140)
        self.asset_list.itemChanged.connect(self._on_asset_changed)
        root.addWidget(self.asset_list, 1)
        pick_row = QHBoxLayout()
        self.btn_all = QPushButton("全选有数据")
        self.btn_all.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_all.clicked.connect(lambda: self._set_checks(all_checked=True))
        self.btn_default = QPushButton("恢复默认")
        self.btn_default.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_default.clicked.connect(lambda: self._set_checks(default_only=True))
        pick_row.addWidget(self.btn_all)
        pick_row.addWidget(self.btn_default)
        pick_row.addStretch()
        root.addLayout(pick_row)
        self.lbl_summary = QLabel("")
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setStyleSheet("font-size:12.5px; color:#1F2430;")
        root.addWidget(self.lbl_summary)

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
        self.btn_open_folder = QPushButton("打开所在文件夹")
        self.btn_open_folder.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._open_folder)
        btns.addWidget(self.btn_open_folder)
        btns.addStretch()
        self.btn_cancel_export = QPushButton("取消导出")
        self.btn_cancel_export.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_cancel_export.setEnabled(False)
        self.btn_cancel_export.clicked.connect(self._cancel_export)
        btns.addWidget(self.btn_cancel_export)
        self.btn_export = QPushButton("开始导出")
        self.btn_export.setStyleSheet(_PRIMARY_QSS)
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.clicked.connect(self._start_export)
        btns.addWidget(self.btn_export)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_close.clicked.connect(self.reject)
        btns.addWidget(self.btn_close)
        root.addLayout(btns)

    def _load_assets(self):
        self.asset_list.blockSignals(True)
        self.asset_list.clear()
        default_keys = set(default_asset_keys())
        for key, asset in packable_assets().items():
            stats = ad.local_asset_summary(asset, self._roots)
            self._stats[key] = stats
            item = QListWidgetItem(export_asset_text(key, asset, stats))
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(export_asset_tooltip(asset))
            if int(stats.get("data_files") or 0) > 0:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if key in default_keys
                                   else Qt.CheckState.Unchecked)
            else:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.asset_list.addItem(item)
        self.asset_list.blockSignals(False)
        self._update_summary()

    def _selected_keys(self) -> list:
        return selected_asset_keys(self.asset_list)

    def _set_checks(self, *, all_checked: bool = False, default_only: bool = False):
        if self._busy:
            return
        default_keys = set(default_asset_keys())
        self.asset_list.blockSignals(True)
        for i in range(self.asset_list.count()):
            item = self.asset_list.item(i)
            if not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                continue
            key = str(item.data(Qt.ItemDataRole.UserRole) or "")
            checked = all_checked or (default_only and key in default_keys)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.asset_list.blockSignals(False)
        self._update_summary()

    def _update_summary(self):
        keys = self._selected_keys()
        self.lbl_summary.setText(export_summary_text(keys, self._stats))
        self.btn_export.setEnabled(bool(not self._busy and keys))

    def _on_asset_changed(self, *_args):
        self._update_summary()

    def _on_mode_changed(self, _checked=False):
        is_test = self.radio_test.isChecked()
        self.spin_limit.setEnabled(bool(not self._busy and is_test))
        self.edit_symbols.setEnabled(bool(not self._busy and is_test))

    def _on_browse(self):
        if self._busy:
            return
        current = self.edit_out.text().strip() or os.path.join(
            self._roots.user_data_dir, "exports")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出离线数据包", current, "离线数据包 (*.jianpack)")
        if path:
            if not path.lower().endswith(".jianpack"):
                path += ".jianpack"
            self.edit_out.setText(path)

    def _set_busy(self, busy: bool):
        self._busy = bool(busy)
        for w in (self.edit_pack_id, self.edit_version, self.radio_full,
                  self.radio_test, self.asset_list, self.btn_browse,
                  self.btn_all, self.btn_default, self.btn_export,
                  self.progress):
            w.setEnabled(not busy)
        is_test = self.radio_test.isChecked()
        self.spin_limit.setEnabled(bool(not busy and is_test))
        self.edit_symbols.setEnabled(bool(not busy and is_test))
        self.btn_cancel_export.setEnabled(bool(busy))
        self.btn_close.setEnabled(not busy)
        self.btn_open_folder.setEnabled(bool((not busy) and self._result))
        if busy:
            self.progress.show()
        else:
            self.progress.hide()
            self._update_summary()

    def _start_export(self):
        if self._busy:
            return
        keys = self._selected_keys()
        if not keys:
            self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
            self.lbl_status.setText("请至少勾选一个有本地数据的资产。")
            return
        out = self.edit_out.text().strip()
        if not out:
            self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
            self.lbl_status.setText("请填写输出文件路径。")
            return
        if not out.lower().endswith(".jianpack"):
            out = out + ".jianpack"
            self.edit_out.setText(out)
        if os.path.exists(out):
            reply = QMessageBox.question(
                self, "确认覆盖输出文件",
                f"输出文件已存在：\n{out}\n\n要覆盖它吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return
        is_test = self.radio_test.isChecked()
        pack_id = self.edit_pack_id.text().strip() or "jian-market"
        version = self.edit_version.text().strip() or None
        self._result = None
        self._set_busy(True)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#1976D2;")
        self.lbl_status.setText("正在扫描并构建离线数据包（不会修改本机数据）…")
        w = DataPackBuildWorker(
            out, roots=self._roots, asset_keys=keys,
            pack_type="test" if is_test else "full", pack_id=pack_id,
            pack_version=version,
            symbols=(self.edit_symbols.text().strip() or None) if is_test else None,
            limit_symbols=int(self.spin_limit.value()) if is_test else 0,
            overwrite=True, parent=self)
        w.progress.connect(self._on_progress)
        w.finished_ok.connect(self._on_export_ok)
        w.failed.connect(self._on_export_failed)
        w.cancelled.connect(self._on_export_cancelled)
        w.finished.connect(self._on_worker_finished)
        self._worker = w
        w.start()

    def _on_progress(self, done: int, total: int, msg: str):
        total = int(total or 0)
        if total > 0:
            done = max(0, min(total, int(done or 0)))
            self.progress.setRange(0, total)
            self.progress.setValue(done)
            self.lbl_status.setText(f"{msg}（{done}/{total}）")
        else:
            self.progress.setRange(0, 0)
            self.lbl_status.setText(str(msg or "正在导出…"))

    def _on_export_ok(self, result: dict):
        self._result = result or {}
        self._set_busy(False)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#2E7D32;")
        self.lbl_status.setText(export_receipt_text(self._result))
        self.btn_open_folder.setEnabled(True)
        self.exported.emit(self._result)

    def _on_export_failed(self, msg: str):
        self._set_busy(False)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#C62828;")
        self.lbl_status.setText("导出失败：" + str(msg))

    def _on_export_cancelled(self, _msg: str):
        self._set_busy(False)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#E65100;")
        self.lbl_status.setText("已取消导出：未生成数据包（临时文件已清理）。")

    def _cancel_export(self):
        w = self._worker
        if w is not None and hasattr(w, "cancel"):
            w.cancel()
            self.lbl_status.setText("正在取消导出…")

    def _open_folder(self):
        path = (self._result or {}).get("out_path") or self.edit_out.text().strip()
        folder = os.path.dirname(path) if path else ""
        if folder and os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
            return
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#E65100;")
        self.lbl_status.setText("输出目录尚不存在（完成一次导出后即可打开）。")

    def _on_worker_finished(self):
        w = self.sender()
        if w is not None and w is self._worker:
            self._worker = None
            if isinstance(w, DataPackBuildWorker) and self._busy:
                self._set_busy(False)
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
