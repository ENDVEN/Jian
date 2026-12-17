# ui/dialogs/repair_preview.py
"""数据修复预演弹窗（P5 · 只读 UI）。

当前只展示计划，不提供写盘入口：
- 用户先体检，再点「修复预演…」；
- 弹窗只显示候选、问题、需人工确认项、备份/闸门规则；
- 「开始修复」按钮禁用，等流程确认后再接 `RepairWorker`。
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QDialog,
                             QFrame, QHBoxLayout, QHeaderView, QLabel,
                             QMessageBox, QPushButton, QTableWidget,
                             QTableWidgetItem, QVBoxLayout)

from config import settings
from data.repair import RepairPlan
from ui.widgets.custom_widgets import FLAT_QSS_WIDE
from ui.theme import qcolor as theme_qcolor

_COLUMNS = ("标的", "问题", "预演结论", "风险 / 下一步")
_MAX_ROWS = 500

_TITLE_QSS = "font-size:18px; font-weight:bold; color:#1F2430;"
_SUB_QSS = "font-size:12px; color:#8A94A6;"
_STAT_NUM_QSS = "font-size:22px; font-weight:bold; color:#1F2430;"
_STAT_LBL_QSS = "font-size:11px; color:#8A94A6;"
_CARD_QSS = ("QFrame { background:#FAFBFD; border:1px solid #E7EAF0; "
             "border-radius:10px; }")
_WARN_QSS = ("font-size:12px; color:#8A4B00; background:#FFF8E1; "
             "border:1px solid #FFE082; border-radius:8px; padding:8px 10px;")
_STEP_QSS = ("font-size:12px; color:#8A94A6; padding:5px 8px; "
             "border-radius:6px; background:#F4F6FA;")
_STEP_CUR_QSS = ("font-size:12px; color:white; font-weight:bold; padding:5px 8px; "
                 "border-radius:6px; background:#1976D2;")


class RepairPreviewDialog(QDialog):
    """修复流程预演；只有用户二次确认后才发出 `start_requested`。"""

    start_requested = pyqtSignal()

    def __init__(self, report: dict, plan: RepairPlan, parent=None):
        super().__init__(parent)
        self.report = report or {}
        self.plan = plan
        self.setWindowTitle("🛠 数据修复预演")
        self.resize(860, 640)
        self._setup_ui()
        self._fill_table()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        title = QLabel("🛠 数据修复预演")
        title.setStyleSheet(_TITLE_QSS)
        root.addWidget(title)
        zone = str(self.plan.zone or self.report.get("zone") or "—")
        sub = QLabel(f"分区：{zone}　·　当前只读，不会修改任何文件")
        sub.setStyleSheet(_SUB_QSS)
        root.addWidget(sub)

        steps = QHBoxLayout()
        steps.setSpacing(6)
        for index, text in enumerate(("① 体检", "② 预演", "③ 备份", "④ 校验", "⑤ 写入")):
            lab = QLabel(text)
            lab.setStyleSheet(_STEP_CUR_QSS if index == 1 else _STEP_QSS)
            steps.addWidget(lab)
            if index < 4:
                arrow = QLabel("→")
                arrow.setStyleSheet("color:#C9CFD9;")
                steps.addWidget(arrow)
        steps.addStretch()
        root.addLayout(steps)

        warn = QLabel(
            "当前阶段只做预演：不拉取、不替换、不删除。"
            "确认流程和口径后，才会接入「开始修复」；执行时会先备份，再经过质量/体量/日期闸门。")
        warn.setWordWrap(True)
        warn.setStyleSheet(_WARN_QSS)
        root.addWidget(warn)

        stats = QHBoxLayout()
        stats.setSpacing(8)
        total = int(self.plan.total or self.report.get("bad") or 0)
        stats.addWidget(self._stat(total, "坏文件"))
        stats.addWidget(self._stat(len(self.plan.candidates), "自动候选"))
        stats.addWidget(self._stat(self.plan.review, "需人工确认"))
        stats.addWidget(self._stat(self.plan.deferred, "本批延后"))
        stats.addStretch()
        root.addLayout(stats)

        self.table = QTableWidget()
        self.table.setColumnCount(len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(True)
        self.table.setWordWrap(False)
        self.table.setStyleSheet(
            "QTableWidget { background:white; alternate-background-color:#F7F9FC; "
            "border:1px solid #E7EAF0; border-radius:8px; gridline-color:#EEF1F6; }"
            "QHeaderView::section { background:#F4F6FA; color:#5B6472; font-weight:bold; "
            "border:none; padding:8px; }")
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        backup = Path(settings.USER_DATA_DIR) / "repair_backups"
        tip = QLabel(
            f"执行时备份到：{backup}\n"
            "闸门：新数据质量不通过 / 行数低于 90% / 首末日期变短 ⇒ 拒绝覆盖；"
            "写后复检失败 ⇒ 自动恢复旧文件。")
        tip.setStyleSheet(_SUB_QSS)
        tip.setWordWrap(True)
        foot.addWidget(tip, 1)
        self.btn_copy = QPushButton("复制预演清单")
        self.btn_copy.setStyleSheet(FLAT_QSS_WIDE)
        self.btn_copy.clicked.connect(self._copy)
        foot.addWidget(self.btn_copy)
        count = len(self.plan.candidates)
        self.btn_start = QPushButton(
            f"开始修复（{count} 个）" if count else "没有自动候选")
        self.btn_start.setEnabled(bool(count))
        self.btn_start.setToolTip(
            "只修复“自动候选”；需人工确认/延后的不会动。\n"
            "执行时会备份、过闸门，失败自动恢复。")
        self.btn_start.setStyleSheet(
            "QPushButton { background:#1976D2; color:white; border:none; "
            "border-radius:8px; padding:8px 16px; font-weight:bold; }"
            "QPushButton:hover { background:#1565C0; }"
            "QPushButton:disabled { background:#E7EAF0; color:#B0B8C4; }")
        self.btn_start.clicked.connect(self._confirm_start)
        foot.addWidget(self.btn_start)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setStyleSheet(
            "QPushButton { background:#1976D2; color:white; border:none; border-radius:8px; "
            "padding:8px 20px; font-weight:bold; } QPushButton:hover { background:#1565C0; }")
        self.btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

    @staticmethod
    def _stat(value: str, label: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(_CARD_QSS)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(2)
        num = QLabel(str(value))
        num.setStyleSheet(_STAT_NUM_QSS)
        lay.addWidget(num)
        text = QLabel(label)
        text.setStyleSheet(_STAT_LBL_QSS)
        lay.addWidget(text)
        return card

    def _rows(self) -> list[tuple[str, tuple[str, ...], str, str]]:
        details = self.report.get("details") or {}
        auto = {c.symbol: c.problems for c in self.plan.candidates}
        review = set(self.plan.review_symbols)
        deferred = set(self.plan.deferred_symbols)
        blocked = set(self.plan.blocked_symbols)
        symbols = list(self.report.get("bad_symbols") or [])
        if not symbols:
            symbols = list(auto) + list(review) + list(deferred) + list(blocked)
        ordered = (list(auto) + [s for s in symbols if s in review]
                   + [s for s in symbols if s in deferred]
                   + [s for s in symbols if s in blocked]
                   + [s for s in symbols if s not in auto
                      and s not in review and s not in deferred and s not in blocked])
        seen = set()
        rows = []
        for symbol in ordered:
            if symbol in seen:
                continue
            seen.add(symbol)
            problems = tuple(self.report.get("issues", {}).get(symbol)
                             or auto.get(symbol) or ("—",))
            if symbol in auto:
                decision = "自动候选"
                risk = "先备份；过闸门后替换；复检失败自动恢复"
            elif symbol in review:
                decision = "需人工确认"
                risk = "历史孤立异常；默认不自动修，需单独指定"
            elif symbol in deferred:
                decision = "本批延后"
                risk = "超过单批 200 个上限，分批处理"
            elif symbol in blocked:
                decision = "阻断"
                risk = "问题不明或分区不支持"
            else:
                decision = "仅展示"
                risk = "不在当前计划内"
            rows.append((symbol, problems, decision, risk))
        return rows

    def _fill_table(self):
        rows = self._rows()[:_MAX_ROWS]
        self.table.setRowCount(len(rows))
        for row, (symbol, problems, decision, risk) in enumerate(rows):
            cells = (
                QTableWidgetItem(str(symbol)),
                QTableWidgetItem("；".join(problems)[:160]),
                QTableWidgetItem(decision),
                QTableWidgetItem(risk),
            )
            for col, cell in enumerate(cells):
                cell.setToolTip("；".join(problems) if col == 1 else str(cell.text()))
                self.table.setItem(row, col, cell)
            if decision == "自动候选":
                cells[2].setForeground(theme_qcolor("#2E7D32"))
            elif decision == "需人工确认":
                cells[2].setForeground(theme_qcolor("#B26A00"))
            else:
                cells[2].setForeground(theme_qcolor("#8A94A6"))
        if len(self._rows()) > _MAX_ROWS:
            self.setWindowTitle(f"🛠 数据修复预演（仅显示前 {_MAX_ROWS} 项）")

    def _copy(self):
        lines = [f"数据修复预演 · {self.plan.zone}",
                 "预演本身不会写盘；开始修复前仍需二次确认。", ""]
        for symbol, problems, decision, risk in self._rows():
            lines.append(f"{symbol}\t{'；'.join(problems)}\t{decision}\t{risk}")
        QApplication.clipboard().setText("\n".join(lines))
        self.btn_copy.setText("已复制")

    def _confirm_start(self):
        count = len(self.plan.candidates)
        if not count:
            return
        text = (
            f"将修复 {count} 个自动候选文件。\n\n"
            "执行顺序：拉取新数据 → 质量/体量/日期闸门 → 备份旧文件 → 原子替换 → 复检。\n"
            "新数据不合格、行数低于 90%、首末日期变短会拒绝覆盖；"
            "写后复检失败会自动恢复旧文件。\n\n"
            "需人工确认和本批延后的标的不会动。确定开始吗？")
        answer = QMessageBox.warning(
            self, "开始修复数据",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.start_requested.emit()
        self.accept()
