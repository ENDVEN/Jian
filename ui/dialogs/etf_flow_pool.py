"""宽基 ETF 份额专题 · 编辑 ETF 池弹窗（★2.30 / ETF-FLOW-TOPIC）。

默认种子 20 核心 + 4 扩展观察；支持添加/删除/改分组/改名称/停用/恢复默认。
保存走 `data.etf_flow_store.save_pool`（原子写）。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                             QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                             QPushButton, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

from data.etf_flow_contracts import (GROUP_LABELS, POOL_GROUPS,
                                     default_pool, is_fund_symbol,
                                     normalize_pool)
from data.etf_flow_store import save_pool
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import qss_color

__all__ = ["PoolEditDialog"]


def _build_qss() -> str:
    t = theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    return f"""
QDialog {{ background: {c['bg']}; }}
QLabel#DlgTitle {{ font-size: 16px; font-weight: 700; color: {c['text']}; }}
QLabel#DlgHint {{ font-size: 11.5px; color: {c['muted']}; }}
QTableWidget {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px;
    gridline-color: {c['border']}; color: {c['text']}; }}
QHeaderView::section {{ background: {c['table_head']}; border: none;
    border-bottom: 1px solid {c['border']}; padding: 5px 8px; color: {c['muted']};
    font-weight: bold; font-size: 11.5px; }}
QPushButton#DlgPrimary {{ background: {c['accent']}; color: {c['on_accent']}; border: 1px solid {c['accent']};
    border-radius: 8px; padding: 7px 16px; font-size: 12.5px; font-weight: 600; }}
QPushButton#DlgGhost {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 7px 12px;
    font-size: 12.5px; font-weight: 600; }}
QPushButton#DlgGhost:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
"""


class PoolEditDialog(QDialog):
    def __init__(self, pool=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("编辑 ETF 池")
        self.setMinimumSize(760, 540)
        self.setStyleSheet(_build_qss())
        self._saved: list[dict] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        title = QLabel("编辑 ETF 池")
        title.setObjectName("DlgTitle")
        lay.addWidget(title)
        hint = QLabel("默认 20 核心 + 4 扩展观察；可继续添加/删除/改分组/停用。"
                      "国家队买入的 ETF 时刻变化，池必须保持可编辑。")
        hint.setObjectName("DlgHint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["启用", "分组", "代码", "名称", "跟踪指数"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                   QAbstractItemView.EditTrigger.EditKeyPressed)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        bar = QHBoxLayout()
        self.btn_add = QPushButton("＋ 添加")
        self.btn_del = QPushButton("－ 删除选中")
        self.btn_reset = QPushButton("恢复默认池")
        for b in (self.btn_add, self.btn_del, self.btn_reset):
            b.setObjectName("DlgGhost")
            bar.addWidget(b)
        bar.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("DlgGhost")
        self.btn_save = QPushButton("保存")
        self.btn_save.setObjectName("DlgPrimary")
        bar.addWidget(self.btn_cancel)
        bar.addWidget(self.btn_save)
        lay.addLayout(bar)
        self.btn_add.clicked.connect(lambda: self._append_row({
            "symbol": "", "name": "", "index": "", "group": "user", "enabled": True}))
        self.btn_del.clicked.connect(self._remove_selected)
        self.btn_reset.clicked.connect(self._reset)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save.clicked.connect(self._save)
        self._load_rows(pool if pool is not None else default_pool())

    def _load_rows(self, rows) -> None:
        self.table.setRowCount(0)
        for r in rows:
            self._append_row(r)

    def _append_row(self, row: dict) -> None:
        i = self.table.rowCount()
        self.table.insertRow(i)
        cb = QCheckBox()
        cb.setChecked(bool(row.get("enabled", True)))
        wrap = QWidget()
        hl = QHBoxLayout(wrap)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(cb)
        self.table.setCellWidget(i, 0, wrap)
        combo = QComboBox()
        for g in POOL_GROUPS:
            combo.addItem(GROUP_LABELS.get(g, g), g)
        grp = row.get("group") if row.get("group") in POOL_GROUPS else "user"
        combo.setCurrentIndex(POOL_GROUPS.index(grp))
        self.table.setCellWidget(i, 1, combo)
        for col, key in ((2, "symbol"), (3, "name"), (4, "index")):
            it = QTableWidgetItem(str(row.get(key) or ""))
            if key == "symbol":
                it.setToolTip("6 位场内基金代码（如 510300 / 159915）")
            self.table.setItem(i, col, it)

    def _remove_selected(self) -> None:
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        for r in rows:
            self.table.removeRow(r)

    def _reset(self) -> None:
        self._load_rows(default_pool())

    def entries(self) -> list[dict]:
        out = []
        for i in range(self.table.rowCount()):
            wrap = self.table.cellWidget(i, 0)
            cb = wrap.findChild(QCheckBox) if wrap is not None else None
            combo = self.table.cellWidget(i, 1)
            sym = (self.table.item(i, 2).text() if self.table.item(i, 2) else "").strip()
            name = (self.table.item(i, 3).text() if self.table.item(i, 3) else "").strip()
            index = (self.table.item(i, 4).text() if self.table.item(i, 4) else "").strip()
            out.append({
                "symbol": sym,
                "name": name or sym,
                "index": index or "—",
                "group": combo.currentData() if isinstance(combo, QComboBox) else "user",
                "enabled": bool(cb.isChecked()) if cb is not None else True,
            })
        return normalize_pool(out)

    def _save(self) -> None:
        bad = []
        seen = set()
        for i in range(self.table.rowCount()):
            sym = (self.table.item(i, 2).text() if self.table.item(i, 2) else "").strip()
            if not is_fund_symbol(sym):
                bad.append(sym or f"第 {i + 1} 行")
            elif sym in seen:
                bad.append(f"重复 {sym}")
            seen.add(sym)
        if bad:
            QMessageBox.warning(self, "代码有误",
                                "以下代码不是有效的 6 位场内基金代码或重复：\n"
                                + "、".join(bad[:10]))
            return
        entries = self.entries()
        if not entries:
            QMessageBox.warning(self, "池为空", "至少保留一只 ETF。")
            return
        if not save_pool(entries):
            QMessageBox.warning(self, "保存失败", "写入 etf_flow_pool.json 失败。")
            return
        self._saved = entries
        self.accept()

    def saved_entries(self) -> list[dict]:
        return list(self._saved)
