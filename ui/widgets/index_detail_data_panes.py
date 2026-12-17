"""指数详情 · 数据类标签页（★2.46 / INDEX-VALUATION S2）。

- `IndexInfoPane`：估值信息 6 行表；
- `IndexStagePane`：阶段涨幅（阶段/月度/季度/年度；默认 6 行 + 展开全部）；
- `IndexConstituentsPane`：成分股行业穿透（首期仅申万行业环图 + 成分股表 +
  关联基金「后续接入」占位，不抓取基金列表）。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from core.index_valuation_detail import (
    fmt_num, info_payload, stage_payload,
)
from ui.theme import theme_tokens
from ui.widgets.custom_widgets import SegmentedControl
from ui.widgets.etf_flow_parts import qss_color
from ui.widgets.index_detail_charts import IndexDonutChart, detail_palette
from ui.widgets.index_detail_parts import FundPlaceholderCard
from ui.widgets.index_detail_tables import (
    IndexInfoTable, IndexStageTable, IndexStockTable,
)
from ui.widgets.index_val_parts import Swatch

__all__ = ["IndexInfoPane", "IndexStagePane", "IndexConstituentsPane"]


def _fix_seg(seg: SegmentedControl) -> SegmentedControl:
    seg.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return seg


class IndexInfoPane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._row: dict = {}
        self._hist = None
        self.rows: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        card = QFrame()
        card.setObjectName("IdxDetailCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(15, 13, 15, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("估值信息")
        title.setObjectName("IdxCardTitle")
        head.addWidget(title)
        head.addStretch(1)
        hint = QLabel("近 10 年窗口 · 分位按所选指标历史排序；股息率/风险溢价方向反向；"
                      "收盘价不计算分位")
        hint.setObjectName("IdxHint")
        hint.setWordWrap(False)
        head.addWidget(hint)
        lay.addLayout(head)
        self.table = IndexInfoTable()
        lay.addWidget(self.table)
        note = QLabel(
            "口径：PE(TTM) / PB(LF) / 股息率按近 12 个月现金分红 / 风险溢价 = 1/PE − "
            "中国 10 年期国债收益率（差值，百分点）/ ROE 为净资产收益率。均值与分位按 "
            "10 年窗口历史计算；数据不足 10 年按全部历史并标 *。缺失显示「—」，不填 0。")
        note.setObjectName("IdxChartNote")
        note.setWordWrap(True)
        lay.addWidget(note)
        root.addWidget(card)
        root.addStretch(1)

    def set_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.render()

    def refresh_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.render()

    def render(self) -> None:
        self.rows = info_payload(self._hist, self._row)
        self.table.set_rows(self.rows)

    def refresh_theme(self) -> None:
        if self._row:
            self.render()


class IndexStagePane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._row: dict = {}
        self._hist = None
        self.kind = "stage"
        self.expanded = False
        self.rows: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        card = QFrame()
        card.setObjectName("IdxDetailCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(15, 13, 15, 12)
        lay.setSpacing(8)
        self.seg = _fix_seg(SegmentedControl(
            [("stage", "阶段涨幅"), ("month", "月度涨幅"),
             ("quarter", "季度涨幅"), ("year", "年度涨幅")], current="stage"))
        self.seg.sigChanged.connect(self._on_kind_changed)
        head = QHBoxLayout()
        head.addWidget(self.seg)
        head.addStretch(1)
        lay.addLayout(head)
        self.table = IndexStageTable()
        lay.addWidget(self.table)
        self.more_wrap = QWidget()
        more_lay = QHBoxLayout(self.more_wrap)
        more_lay.setContentsMargins(0, 6, 0, 0)
        more_lay.addStretch(1)
        self.btn_more = QPushButton("")
        self.btn_more.setObjectName("IdxMoreBtn")
        self.btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_more.clicked.connect(self._toggle_expanded)
        more_lay.addWidget(self.btn_more)
        more_lay.addStretch(1)
        lay.addWidget(self.more_wrap)
        note = QLabel(
            "阶段涨跌幅按区间收盘价计算（区间起点取前一交易日收盘）；上涨/下跌天数按区间内"
            "每日收盘涨跌统计；涨跌色沿用本软件约定（绿涨红跌）。")
        note.setObjectName("IdxChartNote")
        note.setWordWrap(True)
        lay.addWidget(note)
        root.addWidget(card)
        root.addStretch(1)

    def set_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.kind = "stage"
        self.expanded = False
        self.seg.set_current("stage")
        self.render()

    def refresh_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.render()

    def _on_kind_changed(self, key: str) -> None:
        self.kind = str(key or "stage")
        self.expanded = False
        self.render()

    def _toggle_expanded(self) -> None:
        self.expanded = not self.expanded
        self.render()

    def render(self) -> None:
        rows = stage_payload(self._hist, self.kind)
        self.rows = rows
        shown = rows if self.expanded else rows[:6]
        self.table.set_rows(shown)
        if len(rows) <= 6:
            self.more_wrap.setVisible(False)
        else:
            self.more_wrap.setVisible(True)
            self.btn_more.setText("收起 ▴" if self.expanded else f"展开全部 {len(rows)} 条 ▾")

    def refresh_theme(self) -> None:
        if self._row:
            self.render()


class IndexConstituentsPane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: dict = {}
        self._loading = False
        self._legend_rows: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        head = QHBoxLayout()
        self.seg_ind = _fix_seg(SegmentedControl([("sw", "申万行业")], current="sw"))
        head.addWidget(self.seg_ind)
        head.addStretch(1)
        self.lbl_asof = QLabel("成分与权重来自参考站公开接口 · 数据截至 —")
        self.lbl_asof.setObjectName("IdxHint")
        head.addWidget(self.lbl_asof)
        root.addLayout(head)

        grid = QHBoxLayout()
        grid.setSpacing(12)
        donut_card = QFrame()
        donut_card.setObjectName("IdxDetailCard")
        donut_card.setMinimumWidth(290)
        donut_card.setMaximumWidth(340)
        dlay = QVBoxLayout(donut_card)
        dlay.setContentsMargins(14, 13, 14, 12)
        dlay.setSpacing(8)
        dhead = QHBoxLayout()
        dt = QLabel("行业权重分布")
        dt.setObjectName("IdxCardTitle")
        dhead.addWidget(dt)
        dhead.addStretch(1)
        dh = QLabel("申万一级")
        dh.setObjectName("IdxHint")
        dhead.addWidget(dh)
        dlay.addLayout(dhead)
        drow = QHBoxLayout()
        drow.addStretch(1)
        self.donut = IndexDonutChart()
        drow.addWidget(self.donut)
        drow.addStretch(1)
        dlay.addLayout(drow)
        self.lbl_donut_empty = QLabel("暂无行业分布数据")
        self.lbl_donut_empty.setObjectName("IdxHint")
        self.lbl_donut_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_donut_empty.setVisible(False)
        dlay.addWidget(self.lbl_donut_empty)
        self.legend_scroll = QScrollArea()
        self.legend_scroll.setObjectName("IdxLegendScroll")
        self.legend_scroll.setWidgetResizable(True)
        self.legend_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.legend_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.legend_scroll.setMaximumHeight(330)
        self.legend_box = QWidget()
        self.legend_box.setObjectName("IdxCell")
        self.legend_lay = QVBoxLayout(self.legend_box)
        self.legend_lay.setContentsMargins(0, 2, 0, 2)
        self.legend_lay.setSpacing(6)
        self.legend_scroll.setWidget(self.legend_box)
        dlay.addWidget(self.legend_scroll)
        grid.addWidget(donut_card, 0)

        table_card = QFrame()
        table_card.setObjectName("IdxDetailCard")
        tlay = QVBoxLayout(table_card)
        tlay.setContentsMargins(0, 13, 0, 0)
        tlay.setSpacing(8)
        thead = QHBoxLayout()
        thead.setContentsMargins(14, 0, 14, 0)
        tt = QLabel("成分股")
        tt.setObjectName("IdxCardTitle")
        thead.addWidget(tt)
        thead.addStretch(1)
        self.lbl_count = QLabel("共 0 只 · 按占比降序 · 支持滚动查看")
        self.lbl_count.setObjectName("IdxHint")
        thead.addWidget(self.lbl_count)
        tlay.addLayout(thead)
        self.table = IndexStockTable()
        tlay.addWidget(self.table)
        self.lbl_empty = QLabel("暂无成分股数据（可等待后台刷新）")
        self.lbl_empty.setObjectName("IdxHint")
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty.setContentsMargins(0, 40, 0, 48)
        self.lbl_empty.setVisible(False)
        tlay.addWidget(self.lbl_empty)
        grid.addWidget(table_card, 1)
        root.addLayout(grid)

        self.funds_card = FundPlaceholderCard()
        root.addWidget(self.funds_card)
        root.addStretch(1)

    def set_data(self, data: dict | None, loading: bool = False) -> None:
        self._data = dict(data or {})
        self._loading = bool(loading)
        self._render()

    def legend_rows(self) -> list[dict]:
        return list(self._legend_rows)

    def _render(self) -> None:
        t = theme_tokens()
        data = self._data or {}
        fetched = str(data.get("fetched_at") or "")
        date = fetched[:10] if fetched else "—"
        self.lbl_asof.setText(
            f"成分与权重来自参考站公开接口 · 数据截至 {date}")
        industries = data.get("industries") or []
        stocks = data.get("stocks") or []
        self.donut.set_data(industries)
        self.lbl_donut_empty.setVisible(not bool(self.donut.items()))
        self.legend_scroll.setVisible(bool(self.donut.items()))
        self._rebuild_legend(industries, t)
        self.table.set_rows(stocks)
        self.lbl_count.setText(
            f"共 {len(stocks)} 只 · 按占比降序 · 支持滚动查看" if stocks else "暂无成分股数据")
        self.table.setVisible(bool(stocks))
        self.lbl_empty.setVisible(not bool(stocks))
        if not stocks:
            self.lbl_empty.setText("正在加载成分股…" if self._loading
                                   else "暂无成分股数据（可等待后台刷新或检查网络）")

    def _rebuild_legend(self, industries: list[dict], tokens) -> None:
        while self.legend_lay.count():
            it = self.legend_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        palette = detail_palette(tokens)
        self._legend_rows = []
        for i, item in enumerate(industries or []):
            name = str(item.get("name") or "—")
            weight = item.get("weight_pct")
            row = QWidget()
            row.setObjectName("IdxCell")
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)
            sw = Swatch(palette[i % len(palette)], 9)
            lay.addWidget(sw)
            lbl_name = QLabel(name)
            lbl_name.setObjectName("IdxLegendText")
            lbl_name.setStyleSheet(
                f"color: {qss_color(tokens.text_secondary)}; font-size: 11.5px;")
            lay.addWidget(lbl_name, 1)
            val_text = fmt_num(weight, 2, "%")
            lbl_val = QLabel(val_text)
            lbl_val.setObjectName("IdxLegendText")
            lbl_val.setStyleSheet(
                f"color: {qss_color(tokens.muted)}; font-size: 11.5px;")
            lay.addWidget(lbl_val, 0)
            self.legend_lay.addWidget(row)
            self._legend_rows.append({"name": name, "weight_text": val_text,
                                      "color": palette[i % len(palette)]})
        self.legend_lay.addStretch(1)

    def refresh_theme(self) -> None:
        self._render()
        self.funds_card.refresh_theme()
        self.donut.update()
