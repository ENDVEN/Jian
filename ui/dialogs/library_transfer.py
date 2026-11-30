# ui/dialogs/library_transfer.py
"""函数总库导出/导入的用户确认对话框（P2/P3）。

只做选择、范围、密码和预览，不读文件、不写库；真正的文件 IO 在 `data/library_io.py`，
密码算法在 `data/library_crypto.py`。
"""
from __future__ import annotations

from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QFrame, QLabel, QLineEdit, QVBoxLayout)

from data.library_crypto import MIN_PASSWORD_CHARS
from data.library_transfer import BundleReport, ImportPlan


class LibraryExportDialog(QDialog):
    """选择导出 section + 范围；可选密码加密。"""

    def __init__(self, parent, function_count: int, filtered_count: int,
                 selected_label: str, backtest_count: int, scan_count: int):
        super().__init__(parent)
        self.setWindowTitle('导出函数库')
        self.setMinimumWidth(460)
        root = QVBoxLayout(self)
        tip = QLabel('一个文件同时带走函数和方案；两个 section 在文件内互相独立。')
        tip.setWordWrap(True)
        root.addWidget(tip)

        self.cb_functions = QCheckBox(f'函数（{function_count} 条）')
        self.cb_functions.setChecked(function_count > 0)
        self.cb_functions.setEnabled(function_count > 0)
        root.addWidget(self.cb_functions)
        self.cb_plans = QCheckBox(
            f'方案（单股回测 {backtest_count} 条 / 筛选方案 {scan_count} 条）')
        self.cb_plans.setChecked((backtest_count + scan_count) > 0)
        self.cb_plans.setEnabled((backtest_count + scan_count) > 0)
        root.addWidget(self.cb_plans)

        scope = QLabel('导出范围')
        scope.setStyleSheet('font-size:12px; color:#616B7A;')
        root.addWidget(scope)
        self.cmb_scope = QComboBox()
        self.cmb_scope.addItem(f'全部函数（{function_count} 条）', 'all')
        self.cmb_scope.addItem(f'当前筛选结果（{filtered_count} 条）', 'filtered')
        self.cmb_scope.addItem(
            f'当前选中（{selected_label or "未选中"}）', 'selected')
        selected_ok = bool(selected_label)
        self.cmb_scope.model().item(2).setEnabled(selected_ok)
        if not selected_ok:
            self.cmb_scope.setToolTip('先在左侧列表选中一条函数')
        root.addWidget(self.cmb_scope)

        note = QLabel('方案只带定义，不带回测 results 档案。'
                      '按选中/筛选导出时，方案仍全量导出。')
        note.setStyleSheet('color:#8A94A6; font-size:12px;')
        note.setWordWrap(True)
        root.addWidget(note)

        self.cb_encrypt = QCheckBox('使用密码加密（可选）')
        root.addWidget(self.cb_encrypt)
        self.ed_password = QLineEdit()
        self.ed_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_password.setPlaceholderText(f'密码（至少 {MIN_PASSWORD_CHARS} 位）')
        self.ed_confirm = QLineEdit()
        self.ed_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_confirm.setPlaceholderText('再输入一次密码')
        for widget in (self.ed_password, self.ed_confirm):
            widget.setEnabled(False)
            root.addWidget(widget)
        self.cb_encrypt.toggled.connect(self._toggle_password)

        warn = QLabel('忘记密码无法恢复；加密只防文件被直接读取，'
                      '不能阻止买家解密后转卖。')
        warn.setStyleSheet('color:#B26A00; font-size:12px;')
        warn.setWordWrap(True)
        root.addWidget(warn)
        self.lbl_error = QLabel('')
        self.lbl_error.setStyleSheet('color:#B00020; font-size:12px;')
        self.lbl_error.setWordWrap(True)
        root.addWidget(self.lbl_error)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept_if_valid)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)

    def _toggle_password(self, enabled: bool):
        self.ed_password.setEnabled(bool(enabled))
        self.ed_confirm.setEnabled(bool(enabled))

    def _accept_if_valid(self):
        include_f, include_p, _scope, password = self.selection()
        if not include_f and not include_p:
            self.lbl_error.setText('至少选择函数或方案。')
            return
        if self.cb_encrypt.isChecked():
            if len(password) < MIN_PASSWORD_CHARS:
                self.lbl_error.setText(f'密码至少 {MIN_PASSWORD_CHARS} 位。')
                return
            if password != self.ed_confirm.text():
                self.lbl_error.setText('两次输入的密码不一致。')
                return
        self.accept()

    def selection(self) -> tuple[bool, bool, str, str]:
        return (bool(self.cb_functions.isChecked()),
                bool(self.cb_plans.isChecked()),
                str(self.cmb_scope.currentData() or 'all'),
                self.ed_password.text() if self.cb_encrypt.isChecked() else '')


class LibraryImportDialog(QDialog):
    """双 section 预览；函数/方案分别勾选，校验失败的 section 不可勾选。"""

    def __init__(self, parent, report: BundleReport, plan: ImportPlan):
        super().__init__(parent)
        self.setWindowTitle('导入函数库')
        self.setMinimumWidth(480)
        self._report = report
        root = QVBoxLayout(self)
        tip = QLabel('导入前先看校验结果；两个 section 互相独立，坏一个不会连累另一个。')
        tip.setWordWrap(True)
        root.addWidget(tip)

        self.cb_functions, fbox = self._section_box(
            root, '函数', report.section('functions'),
            plan.functions, plan.skipped_functions)
        self.cb_plans, pbox = self._section_box(
            root, '方案', report.section('plans'),
            plan.plans, plan.skipped_plans)

        if plan.warnings:
            warn = QLabel('；'.join(plan.warnings[:4]))
            warn.setWordWrap(True)
            warn.setStyleSheet('color:#B26A00; font-size:12px;')
            root.addWidget(warn)
        if report.error:
            err = QLabel(f'⚠ {report.error}')
            err.setWordWrap(True)
            err.setStyleSheet('color:#B00020; font-size:12px;')
            root.addWidget(err)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('确认导入')
        self.buttons.accepted.connect(self._accept_if_any)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)
        self._sync_enabled()

    def _section_box(self, root, title: str, section, items, skipped: int):
        box = QFrame()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        cb = QCheckBox(title)
        status = '可导入' if section.ok else '已跳过'
        if not section.present:
            status = '文件内没有这个 section'
        elif not section.compatible:
            status = '版本/结构不兼容'
        elif not section.checksum_ok:
            status = 'checksum 不一致'
        cb.setText(f'{title}：{len(items)} 条 · {status}'
                   + (f' · 已跳过 {skipped} 条' if skipped else ''))
        cb.setEnabled(bool(section.ok))
        cb.setChecked(bool(section.ok))
        lay.addWidget(cb)
        if section.issues:
            detail = '；'.join(i.message for i in section.issues[:3])
            line = QLabel(detail)
            line.setWordWrap(True)
            line.setStyleSheet('color:#B00020; font-size:12px;')
            lay.addWidget(line)
        root.addWidget(box)
        return cb, box

    def _accept_if_any(self):
        if self.selection() != (False, False):
            self.accept()

    def _sync_enabled(self):
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(self.selection() != (False, False))

    def selection(self) -> tuple[bool, bool]:
        return bool(self.cb_functions.isChecked()), bool(self.cb_plans.isChecked())
