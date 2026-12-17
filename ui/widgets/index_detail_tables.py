"""指数详情页数据表（★2.46 / INDEX-VALUATION S2）。

三类表：估值信息（6 行）/ 阶段涨幅（6/12/21… 行，可展开）/ 成分股（可滚动）。
统一 `QTableWidget` + token 化 QSS（见 `index_detail_parts`）；数值右对齐；
涨跌沿用软件约定（positive=绿、negative=红）；缺失显示「—」不填 0。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core.index_valuation_detail import fmt_num, fmt_signed, tone_of
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import to_qcolor
from ui.widgets.index_detail_parts import band_pill_style
from ui.widgets.styles import ui_font

__all__ = ["IndexInfoTable", "IndexStageTable", "IndexStockTable", "IndexFundTable"]

_LEFT = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
_RIGHT = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


class _BaseTable(QTableWidget):
    RATIOS: tuple = ()
    MIN_WIDTH = 320
    ROW_HEIGHT = 40

    def __init__(self, columns: list[tuple[str, str]], parent=None):
        super().__init__(0, len(columns), parent)
        self.setObjectName("IdxDetailTable")
        self._columns = list(columns)
        self.setHorizontalHeaderLabels([c[0] for c in columns])
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setFixedHeight(34)
        self.horizontalHeader().setStretchLastSection(False)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setMinimumWidth(self.MIN_WIDTH)
        for i, (_label, align) in enumerate(columns):
            item = self.horizontalHeaderItem(i)
            if item is not None:
                item.setTextAlignment(_RIGHT if align == "right" else _LEFT)
            self.horizontalHeader().setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setDefaultSectionSize(self.ROW_HEIGHT)
        self._apply_widths()

    def _apply_widths(self) -> None:
        n = self.columnCount()
        if not self.RATIOS or n <= 0:
            return
        total = max(float(self.MIN_WIDTH), float(self.viewport().width() or 0))
        acc = 0
        for i in range(n):
            ratio = self.RATIOS[i] if i < len(self.RATIOS) else 1.0 / n
            if i == n - 1:
                w = int(total - acc)
            else:
                w = int(total * ratio)
                acc += w
            self.setColumnWidth(i, max(48, w))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_widths()

    def _finish_height(self, row_h: int, *, cap: int | None = None) -> None:
        h = 34 + max(1, self.rowCount()) * row_h + 2
        if cap is not None:
            h = min(int(cap), h)
        self.setFixedHeight(h)

    def _cell_widget(self) -> QWidget:
        w = QWidget()
        w.setObjectName("IdxCell")
        return w

    @staticmethod
    def _item(text: str, align: str = "left", color: str | None = None,
              bold: bool = False, px: int = 12) -> QTableWidgetItem:
        it = QTableWidgetItem(str(text))
        it.setFont(ui_font(px, bold=bold))
        it.setTextAlignment(_RIGHT if align == "right" else _LEFT)
        if color:
            it.setForeground(QBrush(to_qcolor(color)))
        it.setFlags(Qt.ItemFlag.ItemIsEnabled)
        return it


class IndexInfoTable(_BaseTable):
    RATIOS = (0.44, 0.20, 0.18, 0.18)
    MIN_WIDTH = 360
    ROW_HEIGHT = 50

    def __init__(self, parent=None):
        super().__init__(
            [("指标", "left"), ("平均值（近10年）", "right"),
             ("最新值", "right"), ("当前百分位", "right")], parent)
        self._data: list[dict] = []

    def data(self) -> list[dict]:
        return list(self._data)

    def set_rows(self, items: list[dict] | None) -> None:
        t = theme_tokens()
        rows = [dict(x) for x in (items or []) if isinstance(x, dict)]
        self._data = rows
        self.clearContents()
        self.setRowCount(len(rows))
        for r, item in enumerate(rows):
            self.setRowHeight(r, self.ROW_HEIGHT)
            cell = self._cell_widget()
            lay = QVBoxLayout(cell)
            lay.setContentsMargins(10, 4, 10, 4)
            lay.setSpacing(1)
            name = QLabel(str(item.get("name") or "—"))
            name.setObjectName("IdxInfoName")
            hint = QLabel(str(item.get("hint") or ""))
            hint.setObjectName("IdxInfoHint")
            hint.setWordWrap(False)
            lay.addWidget(name)
            lay.addWidget(hint)
            self.setCellWidget(r, 0, cell)

            suffix = str(item.get("suffix") or "")
            self.setItem(r, 1, self._item(
                fmt_num(item.get("avg"), 2, suffix), "right", t.text_secondary))
            it_val = self._item(
                fmt_num(item.get("latest"), 2, suffix), "right", t.text, bold=True)
            self.setItem(r, 2, it_val)

            pct_cell = self._cell_widget()
            hlay = QHBoxLayout(pct_cell)
            hlay.setContentsMargins(0, 0, 12, 0)
            hlay.setSpacing(0)
            hlay.addStretch(1)
            pct = item.get("pct")
            pill = QLabel("—" if pct is None else f"{float(pct):.2f}%")
            pill.setObjectName("IdxPctPill")
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            style_kind = str(item.get("pct_style") or "band")
            pill.setStyleSheet(band_pill_style(
                str(item.get("band") or "na"), t,
                neutral=(style_kind == "neutral")))
            hlay.addWidget(pill)
            self.setCellWidget(r, 3, pct_cell)
        self._finish_height(self.ROW_HEIGHT)


class IndexStageTable(_BaseTable):
    RATIOS = (0.34, 0.22, 0.22, 0.22)
    MIN_WIDTH = 360
    ROW_HEIGHT = 38

    def __init__(self, parent=None):
        super().__init__(
            [("周期", "left"), ("涨跌幅", "right"),
             ("上涨天数", "right"), ("下跌天数", "right")], parent)
        self._data: list[dict] = []

    def data(self) -> list[dict]:
        return list(self._data)

    def set_rows(self, rows: list[dict] | None) -> None:
        t = theme_tokens()
        items = [dict(x) for x in (rows or []) if isinstance(x, dict)]
        self._data = items
        self.clearContents()
        self.setRowCount(len(items))
        for r, row in enumerate(items):
            self.setRowHeight(r, self.ROW_HEIGHT)
            self.setItem(r, 0, self._item(
                str(row.get("label") or "—"), "left", t.text, bold=True))
            pct = row.get("pct")
            tone = tone_of(pct)
            color = {"positive": t.positive, "negative": t.negative}.get(tone, t.muted)
            self.setItem(r, 1, self._item(fmt_signed(pct), "right", color, bold=True))
            self.setItem(r, 2, self._item(str(int(row.get("up") or 0)), "right", t.muted))
            self.setItem(r, 3, self._item(str(int(row.get("down") or 0)), "right", t.muted))
        self._finish_height(self.ROW_HEIGHT, cap=490)


class IndexStockTable(_BaseTable):
    RATIOS = (0.22, 0.12, 0.13, 0.12, 0.22, 0.19)
    MIN_WIDTH = 420
    ROW_HEIGHT = 44

    def __init__(self, parent=None):
        super().__init__(
            [("股票名称", "left"), ("现价", "right"), ("涨跌幅", "right"),
             ("占比", "right"), ("申万行业", "left"), ("总市值", "right")], parent)
        self._data: list[dict] = []

    def data(self) -> list[dict]:
        return list(self._data)

    def set_rows(self, rows: list[dict] | None) -> None:
        t = theme_tokens()
        items = [dict(x) for x in (rows or []) if isinstance(x, dict)]
        self._data = items
        self.clearContents()
        self.setRowCount(len(items))
        for r, stock in enumerate(items):
            self.setRowHeight(r, self.ROW_HEIGHT)
            cell = self._cell_widget()
            lay = QVBoxLayout(cell)
            lay.setContentsMargins(10, 4, 10, 4)
            lay.setSpacing(0)
            name = QLabel(str(stock.get("name") or "—"))
            name.setObjectName("IdxStockName")
            code = QLabel(str(stock.get("code") or ""))
            code.setObjectName("IdxStockCode")
            lay.addWidget(name)
            lay.addWidget(code)
            self.setCellWidget(r, 0, cell)
            self.setItem(r, 1, self._item(
                fmt_num(stock.get("price"), 2), "right", t.text_secondary))
            chg = stock.get("change_pct")
            tone = tone_of(chg)
            color = {"positive": t.positive, "negative": t.negative}.get(tone, t.muted)
            self.setItem(r, 2, self._item(fmt_signed(chg), "right", color))
            self.setItem(r, 3, self._item(
                fmt_num(stock.get("weight_pct"), 2, "%"), "right", t.text_secondary))
            self.setItem(r, 4, self._item(
                str(stock.get("sw_industry") or "—"), "left", t.text_secondary))
            self.setItem(r, 5, self._item(
                str(stock.get("scale") or "—"), "right", t.text_secondary))
        self._finish_height(self.ROW_HEIGHT, cap=455)


class IndexFundTable(_BaseTable):
    """关联基金表：基金名称/代码、近1月收益率、规模（热门=合并规模，其余=基金规模）。"""

    RATIOS = (0.56, 0.20, 0.24)
    MIN_WIDTH = 420
    ROW_HEIGHT = 44

    def __init__(self, parent=None):
        super().__init__(
            [("基金名称", "left"), ("近1月收益率", "right"),
             ("基金规模", "right")], parent)
        self._data: list[dict] = []

    def data(self) -> list[dict]:
        return list(self._data)

    def set_scale_label(self, label: str) -> None:
        item = self.horizontalHeaderItem(2)
        if item is not None:
            item.setText(str(label or "基金规模"))

    def set_rows(self, rows: list[dict] | None, *, scale_label: str = "基金规模") -> None:
        t = theme_tokens()
        items = [dict(x) for x in (rows or []) if isinstance(x, dict)]
        self._data = items
        self.set_scale_label(scale_label)
        self.clearContents()
        self.setRowCount(len(items))
        for r, item in enumerate(items):
            self.setRowHeight(r, self.ROW_HEIGHT)
            cell = self._cell_widget()
            lay = QVBoxLayout(cell)
            lay.setContentsMargins(10, 4, 10, 4)
            lay.setSpacing(0)
            name = QLabel(str(item.get("fund_name") or "—"))
            name.setObjectName("IdxStockName")
            code = str(item.get("fund_code") or "")
            sub = QLabel(code + (" · 场内" if item.get("exchange") else " · 场外"))
            sub.setObjectName("IdxStockCode")
            lay.addWidget(name)
            lay.addWidget(sub)
            cell.setToolTip("双击：加入自选 / 查看K线图" if item.get("exchange")
                            else "场外基金不提供双击加自选/看K线操作")
            self.setCellWidget(r, 0, cell)
            zf = item.get("zf")
            tone = tone_of(zf)
            color = {"positive": t.positive, "negative": t.negative}.get(tone, t.muted)
            self.setItem(r, 1, self._item(fmt_signed(zf), "right", color, bold=True))
            self.setItem(r, 2, self._item(
                str(item.get("scale_text") or "—"), "right", t.text_secondary))
        self._finish_height(self.ROW_HEIGHT, cap=360)
