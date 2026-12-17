"""指数详情 · 图表类标签页（★2.46 / INDEX-VALUATION S2）。

- `IndexValuationPane`：估值走势（PE/PB/股息率/风险溢价；区间；风险溢价差值/比值；
  默认叠加全关；叠加勾选；悬停；全屏）；
- `IndexRoePane`：ROE 单图（区间；均值/70日均线默认关；5 档背景带；无额外说明标注）；
- `IndexPerformancePane`：指数业绩（8 档区间；净值/回撤；区间收益/最大回撤/交易日）。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from core.index_valuation import BAND_LABELS, main_metric
from core.index_valuation_detail import (
    METRIC_META, PERFORMANCE_RANGES, RANGE_OPTIONS, fmt_num, fmt_signed,
    metric_chart_payload, metric_meta, performance_payload, tone_of,
)
from ui.theme import theme_tokens
from ui.widgets.custom_widgets import SegmentedControl
from ui.widgets.etf_flow_parts import qss_color
from ui.widgets.index_detail_charts import (
    IndexMetricChart, IndexPerformanceChart,
)
from ui.widgets.index_detail_parts import ChartFullscreenDialog, LegendStrip
from ui.widgets.index_val_parts import band_color

__all__ = ["IndexValuationPane", "IndexRoePane", "IndexPerformancePane"]

_METRIC_OPTIONS = (
    ("pe", METRIC_META["pe"]["label"]),
    ("pb", METRIC_META["pb"]["label"]),
    ("xilv", METRIC_META["xilv"]["label"]),
    ("rp", METRIC_META["rp"]["label"]),
)
_BAND_ORDER = ("extlow", "low", "mid", "high", "exthigh")


def _toggle(label: str) -> QCheckBox:
    cb = QCheckBox(label)
    cb.setObjectName("IdxToggle")
    cb.setChecked(False)
    return cb


def _fix_seg(seg: SegmentedControl) -> SegmentedControl:
    seg.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return seg


def _band_legend_items(tokens) -> list[dict]:
    items = []
    for band in _BAND_ORDER:
        items.append({"kind": "block", "color": band_color(band, tokens),
                      "text": BAND_LABELS.get(band, band)})
    return items


class IndexValuationPane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._row: dict = {}
        self._hist = None
        self._main = "pe"
        self.metric = "pe"
        self.rp_mode = "diff"
        self.range_key = "10"
        self.close_overlay = False
        self.mean_line = False
        self.std_band = False
        self.ma70 = False
        self._fullscreen_dlg: QDialog | None = None
        self.payload: dict = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.seg_metric = _fix_seg(SegmentedControl(_METRIC_OPTIONS, current="pe"))
        self.seg_metric.sigChanged.connect(self._on_metric_changed)
        head.addWidget(self.seg_metric)
        self.seg_rp = _fix_seg(SegmentedControl([("diff", "差值"), ("ratio", "比值")],
                                               current="diff"))
        self.seg_rp.setToolTip("差值：1/PE − 10Y 国债收益率（百分点）；"
                               "比值：1/PE ÷ 10Y 国债收益率（倍数）")
        self.seg_rp.sigChanged.connect(self._on_rp_changed)
        head.addWidget(self.seg_rp)
        self.seg_rp.setVisible(False)
        head.addStretch(1)
        self.seg_range = _fix_seg(SegmentedControl(RANGE_OPTIONS, current="10"))
        self.seg_range.sigChanged.connect(self._on_range_changed)
        head.addWidget(self.seg_range)
        root.addLayout(head)

        card = QFrame()
        card.setObjectName("IdxDetailCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(15, 13, 15, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.lbl_snap = QLabel("")
        self.lbl_snap.setObjectName("IdxSnap")
        self.lbl_snap.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_snap.setWordWrap(True)
        top.addWidget(self.lbl_snap, 1)
        self.chk_close = _toggle("收盘价叠加")
        self.chk_mean = _toggle("均值线")
        self.chk_std = _toggle("±1σ")
        self.chk_ma70 = _toggle("70日均线")
        for cb in (self.chk_close, self.chk_mean, self.chk_std, self.chk_ma70):
            cb.toggled.connect(self._on_toggle_changed)
            top.addWidget(cb)
        self.btn_full = QPushButton("⤢")
        self.btn_full.setObjectName("IdxIconBtn")
        self.btn_full.setFixedSize(26, 24)
        self.btn_full.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_full.setToolTip("全屏查看")
        self.btn_full.clicked.connect(self._open_fullscreen)
        top.addWidget(self.btn_full)
        lay.addLayout(top)

        self.legend = LegendStrip()
        lay.addWidget(self.legend)
        self.chart = IndexMetricChart()
        lay.addWidget(self.chart)
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("IdxChartNote")
        self.lbl_note.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_note.setWordWrap(True)
        lay.addWidget(self.lbl_note)
        root.addWidget(card)
        root.addStretch(1)

    # ---------------- context / state ----------------
    def set_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        m = main_metric(self._row)
        self._main = m if m in ("pe", "pb", "xilv") else "pe"
        self.metric = self._main
        self.rp_mode = "diff"
        self.range_key = "10"
        self.close_overlay = self.mean_line = self.std_band = self.ma70 = False
        self._sync_metric_labels()
        self.seg_metric.set_current(self.metric)
        self.seg_rp.set_current(self.rp_mode)
        self.seg_range.set_current(self.range_key)
        for cb in (self.chk_close, self.chk_mean, self.chk_std, self.chk_ma70):
            cb.blockSignals(True)
            cb.setChecked(False)
            cb.blockSignals(False)
        self.seg_rp.setVisible(self.metric == "rp")
        self.render()

    def refresh_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.render()

    def _sync_metric_labels(self) -> None:
        buttons = self.seg_metric.buttons()
        for i, (key, label) in enumerate(_METRIC_OPTIONS):
            if i >= len(buttons):
                continue
            suffix = " · 主指标" if key == self._main else ""
            buttons[i].setText(label + suffix)

    def overlays(self) -> dict:
        return {"close": bool(self.close_overlay), "mean": bool(self.mean_line),
                "std": bool(self.std_band), "ma70": bool(self.ma70)}

    def _on_metric_changed(self, key: str) -> None:
        self.metric = str(key or "pe")
        self.seg_rp.setVisible(self.metric == "rp")
        self.render()

    def _on_rp_changed(self, key: str) -> None:
        self.rp_mode = str(key or "diff")
        self.render()

    def _on_range_changed(self, key: str) -> None:
        self.range_key = str(key or "10")
        self.render()

    def _read_overlay_widgets(self) -> None:
        self.close_overlay = bool(self.chk_close.isChecked())
        self.mean_line = bool(self.chk_mean.isChecked())
        self.std_band = bool(self.chk_std.isChecked())
        self.ma70 = bool(self.chk_ma70.isChecked())

    def _on_toggle_changed(self, _checked: bool = False) -> None:
        self._read_overlay_widgets()
        self.render()

    def _on_dialog_toggle(self, key: str, checked: bool) -> None:
        cb = {"close": self.chk_close, "mean": self.chk_mean,
              "std": self.chk_std, "ma70": self.chk_ma70}.get(str(key))
        if cb is None:
            return
        cb.blockSignals(True)
        cb.setChecked(bool(checked))
        cb.blockSignals(False)
        self._read_overlay_widgets()
        self.render()

    def _on_fullscreen_closed(self, dlg) -> None:
        if self._fullscreen_dlg is dlg:
            self._fullscreen_dlg = None

    def _close_fullscreen(self) -> None:
        dlg = self._fullscreen_dlg
        if dlg is not None:
            try:
                dlg.close()
            except RuntimeError:
                pass
            self._fullscreen_dlg = None

    def _sync_fullscreen(self, payload: dict) -> None:
        dlg = self._fullscreen_dlg
        if dlg is None:
            return
        try:
            dlg.chart.set_data(payload, self.overlays())
            dlg.update_content(self.lbl_snap.text(), self.legend.items(),
                               self.lbl_note.text(), self.overlays())
        except RuntimeError:
            self._fullscreen_dlg = None

    # ---------------- render ----------------
    def render(self) -> None:
        t = theme_tokens()
        payload = metric_chart_payload(self._hist, self.metric, self.range_key,
                                       self.rp_mode)
        self.payload = payload
        meta = metric_meta(self.metric, self.rp_mode)
        label = str(meta["label"])
        digits = int(meta.get("digits") or 2)
        suffix = str(meta.get("suffix") or "")
        self.chart.set_data(payload, self.overlays() if not payload.get("empty")
                            else self.overlays())
        if payload.get("empty"):
            self.lbl_snap.setText(
                f"<span style='color:{qss_color(t.muted)}'>暂无历史数据</span>")
            self.lbl_note.setText(
                "本地暂无该指数的历史数据（可等待后台补全或检查网络后重试）；缺失不填 0。")
            self.legend.set_items([
                {"kind": "line", "color": t.accent, "text": label,
                 "text_color": t.accent, "bold": True},
                {"kind": "sep"}, {"kind": "block", "color": t.muted,
                                  "text": "分位色带"},
                *_band_legend_items(t),
            ])
            self._sync_fullscreen(payload)
            return
        rows = payload["rows"]
        latest = payload["latest"]
        pct = payload.get("pct")
        pct_text = "—" if pct is None else f"{float(pct):.2f}%"
        last_date = str(payload.get("last_date") or "")
        ma70_val = rows[-1].get("ma70") if rows else None
        parts = [
            f"<span style='color:{qss_color(t.accent)}'>●</span> "
            f"<span>{last_date}（最新）</span>",
            f"<b>{label} {fmt_num(latest, digits, suffix)}</b>",
            f"分位 <b>{pct_text}</b>",
            f"区间均值 <b>{fmt_num(payload.get('avg'), digits, suffix)}</b>",
        ]
        if ma70_val is not None:
            parts.append(f"70日均线 <b>{fmt_num(ma70_val, digits, suffix)}</b>")
        self.lbl_snap.setText(
            f"<span style='color:{qss_color(t.muted)}'> · </span>".join(parts))

        legend_items = [{"kind": "line", "color": t.accent, "text": label,
                         "text_color": t.accent, "bold": True}]
        if self.close_overlay:
            legend_items.append({"kind": "line", "color": t.faint,
                                 "text": "收盘价（右轴）", "text_color": t.faint})
        if self.mean_line:
            legend_items.append({"kind": "dash", "color": t.muted,
                                 "text": "区间均值", "text_color": t.muted})
        if self.std_band:
            legend_items.append({"kind": "block", "color": t.muted, "text": "±1σ"})
        if self.ma70:
            legend_items.append({"kind": "dash", "color": t.warning,
                                 "text": "70日均线", "text_color": t.warning})
        legend_items.extend([
            {"kind": "sep"},
            {"kind": "block", "color": t.border, "text": "分位色带",
             "text_color": t.faint},
            *_band_legend_items(t),
        ])
        self.legend.set_items(legend_items)

        band = str(payload.get("band") or "na")
        pct_word = ("股息率/风险溢价越高越便宜：高分位绿、低分位红"
                    if str(meta.get("direction")) == "high"
                    else "PE/PB 越低越便宜：低分位绿、高分位红")
        band_desc = BAND_LABELS.get(band, "—")
        if str(meta.get("direction")) == "high" and pct is not None:
            band_part = f"（按便宜方向折算档位：{band_desc}）"
        elif pct is not None:
            band_part = f"（{band_desc}）"
        else:
            band_part = ""
        note = (
            f"区间：{payload['first_date']} ~ {payload['last_date']}"
            f"（{payload['range_n']} 个交易日） · 色带按所选区间历史分位 "
            f"p10/p30/p70/p90 划分 5 档（{pct_word}）。当前 {label} 区间分位 "
            f"<b style='color:{qss_color(band_color(band, t))}'>{pct_text}</b>"
            f"{band_part}。叠加项默认关闭，可按需勾选（收盘价右轴；均值/±1σ 按区间全样本；"
            f"70日均线滚动 70 个交易日）。")
        if self.metric == "rp":
            note += (" 当前口径：比值 = 1/PE ÷ 10Y 国债收益率（倍数）。"
                     if self.rp_mode == "ratio"
                     else " 当前口径：差值 = 1/PE − 10Y 国债收益率（百分点）。")
        self.lbl_note.setText(note)
        self._sync_fullscreen(payload)

    def _open_fullscreen(self) -> None:
        self._close_fullscreen()
        meta = metric_meta(self.metric, self.rp_mode)
        title = f"{self._row.get('name', '')} · {meta['label']} · 估值走势"
        chart = IndexMetricChart()
        chart.set_data(self.payload, self.overlays())
        toggles = [
            ("close", "收盘价叠加", self.close_overlay),
            ("mean", "均值线", self.mean_line),
            ("std", "±1σ", self.std_band),
            ("ma70", "70日均线", self.ma70),
        ]
        dlg = ChartFullscreenDialog(self, title, chart, toggles=toggles,
                                    on_toggle=self._on_dialog_toggle)
        self._fullscreen_dlg = dlg
        dlg.finished.connect(lambda _code, d=dlg: self._on_fullscreen_closed(d))
        dlg.update_content(self.lbl_snap.text(), self.legend.items(),
                           self.lbl_note.text(), self.overlays())
        dlg.show()

    def refresh_theme(self) -> None:
        if self._row:
            self.render()
        self.chart.update()
        dlg = self._fullscreen_dlg
        if dlg is not None:
            try:
                dlg.refresh_theme()
            except RuntimeError:
                self._fullscreen_dlg = None


class IndexRoePane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._row: dict = {}
        self._hist = None
        self.range_key = "10"
        self.mean_line = False
        self.ma70 = False
        self._fullscreen_dlg: QDialog | None = None
        self.payload: dict = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.addStretch(1)
        self.seg_range = _fix_seg(SegmentedControl(RANGE_OPTIONS, current="10"))
        self.seg_range.sigChanged.connect(self._on_range_changed)
        head.addWidget(self.seg_range)
        root.addLayout(head)
        card = QFrame()
        card.setObjectName("IdxDetailCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(15, 13, 15, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.lbl_snap = QLabel("")
        self.lbl_snap.setObjectName("IdxSnap")
        self.lbl_snap.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_snap.setWordWrap(True)
        top.addWidget(self.lbl_snap, 1)
        self.chk_mean = _toggle("均值线")
        self.chk_ma70 = _toggle("70日均线")
        for cb in (self.chk_mean, self.chk_ma70):
            cb.toggled.connect(self._on_toggle_changed)
            top.addWidget(cb)
        self.btn_full = QPushButton("⤢")
        self.btn_full.setObjectName("IdxIconBtn")
        self.btn_full.setFixedSize(26, 24)
        self.btn_full.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_full.setToolTip("全屏查看")
        self.btn_full.clicked.connect(self._open_fullscreen)
        top.addWidget(self.btn_full)
        lay.addLayout(top)
        self.legend = LegendStrip()
        lay.addWidget(self.legend)
        self.chart = IndexMetricChart()
        lay.addWidget(self.chart)
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("IdxChartNote")
        self.lbl_note.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_note.setWordWrap(True)
        lay.addWidget(self.lbl_note)
        root.addWidget(card)
        root.addStretch(1)

    def overlays(self) -> dict:
        return {"close": False, "mean": bool(self.mean_line),
                "std": False, "ma70": bool(self.ma70)}

    def refresh_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.render()

    def set_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.range_key = "10"
        self.mean_line = self.ma70 = False
        self.seg_range.set_current("10")
        for cb in (self.chk_mean, self.chk_ma70):
            cb.blockSignals(True)
            cb.setChecked(False)
            cb.blockSignals(False)
        self.render()

    def _on_range_changed(self, key: str) -> None:
        self.range_key = str(key or "10")
        self.render()

    def _read_overlay_widgets(self) -> None:
        self.mean_line = bool(self.chk_mean.isChecked())
        self.ma70 = bool(self.chk_ma70.isChecked())

    def _on_toggle_changed(self, _checked: bool = False) -> None:
        self._read_overlay_widgets()
        self.render()

    def _on_dialog_toggle(self, key: str, checked: bool) -> None:
        cb = {"mean": self.chk_mean, "ma70": self.chk_ma70}.get(str(key))
        if cb is None:
            return
        cb.blockSignals(True)
        cb.setChecked(bool(checked))
        cb.blockSignals(False)
        self._read_overlay_widgets()
        self.render()

    def _on_fullscreen_closed(self, dlg) -> None:
        if self._fullscreen_dlg is dlg:
            self._fullscreen_dlg = None

    def _close_fullscreen(self) -> None:
        dlg = self._fullscreen_dlg
        if dlg is not None:
            try:
                dlg.close()
            except RuntimeError:
                pass
            self._fullscreen_dlg = None

    def _sync_fullscreen(self, payload: dict) -> None:
        dlg = self._fullscreen_dlg
        if dlg is None:
            return
        try:
            dlg.chart.set_data(payload, self.overlays())
            dlg.update_content(self.lbl_snap.text(), self.legend.items(),
                               self.lbl_note.text(), self.overlays())
        except RuntimeError:
            self._fullscreen_dlg = None

    def render(self) -> None:
        t = theme_tokens()
        payload = metric_chart_payload(self._hist, "roe", self.range_key)
        self.payload = payload
        self.chart.set_data(payload, self.overlays())
        name = str(self._row.get("name") or "")
        if payload.get("empty"):
            self.lbl_snap.setText(
                f"<span style='color:{qss_color(t.muted)}'>暂无 ROE 历史数据</span>")
            self.lbl_note.setText("本地暂无 ROE 历史数据；缺失显示「—」，不填 0。")
            self.legend.set_items([
                {"kind": "line", "color": t.accent, "text": "ROE",
                 "text_color": t.accent, "bold": True},
                {"kind": "sep"}, *_band_legend_items(t),
            ])
            self._sync_fullscreen(payload)
            return
        latest = payload.get("latest")
        pct = payload.get("pct")
        pct_text = "—" if pct is None else f"{float(pct):.2f}%"
        parts = [
            f"<span style='color:{qss_color(t.accent)}'>●</span> "
            f"<span>{payload.get('last_date')}（最新）</span>",
            f"<b>ROE {fmt_num(latest, 2, '%')}</b>",
            f"区间分位 <b>{pct_text}</b>",
            f"区间均值 <b>{fmt_num(payload.get('avg'), 2, '%')}</b>",
        ]
        self.lbl_snap.setText(
            f"<span style='color:{qss_color(t.muted)}'> · </span>".join(parts))
        legend_items = [{"kind": "line", "color": t.accent, "text": "ROE",
                         "text_color": t.accent, "bold": True}]
        if self.mean_line:
            legend_items.append({"kind": "dash", "color": t.muted,
                                 "text": "区间均值", "text_color": t.muted})
        if self.ma70:
            legend_items.append({"kind": "dash", "color": t.warning,
                                 "text": "70日均线", "text_color": t.warning})
        legend_items.extend([{"kind": "sep"}, *_band_legend_items(t)])
        self.legend.set_items(legend_items)
        self.lbl_note.setText(
            f"区间：{payload['first_date']} ~ {payload['last_date']}"
            f"（{payload['range_n']} 个交易日） · 当前 ROE "
            f"{fmt_num(latest, 2, '%')}，历史分位 {pct_text}。")
        self._sync_fullscreen(payload)

    def _open_fullscreen(self) -> None:
        self._close_fullscreen()
        title = f"{self._row.get('name', '')} · ROE · 估值走势"
        chart = IndexMetricChart()
        chart.set_data(self.payload, self.overlays())
        toggles = [
            ("mean", "均值线", self.mean_line),
            ("ma70", "70日均线", self.ma70),
        ]
        dlg = ChartFullscreenDialog(self, title, chart, toggles=toggles,
                                    on_toggle=self._on_dialog_toggle)
        self._fullscreen_dlg = dlg
        dlg.finished.connect(lambda _code, d=dlg: self._on_fullscreen_closed(d))
        dlg.update_content(self.lbl_snap.text(), self.legend.items(),
                           self.lbl_note.text(), self.overlays())
        dlg.show()

    def refresh_theme(self) -> None:
        if self._row:
            self.render()
        self.chart.update()
        dlg = self._fullscreen_dlg
        if dlg is not None:
            try:
                dlg.refresh_theme()
            except RuntimeError:
                self._fullscreen_dlg = None


class IndexPerformancePane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._row: dict = {}
        self._hist = None
        self.range_key = "ytd"
        self.mode = "net"
        self._fullscreen_dlg: QDialog | None = None
        self.payload: dict = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        card = QFrame()
        card.setObjectName("IdxDetailCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(15, 13, 15, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.seg_range = _fix_seg(SegmentedControl(PERFORMANCE_RANGES, current="ytd"))
        self.seg_range.sigChanged.connect(self._on_range_changed)
        top.addWidget(self.seg_range)
        top.addStretch(1)
        self.seg_mode = _fix_seg(SegmentedControl([("net", "净值走势"), ("dd", "回撤走势")],
                                                 current="net"))
        self.seg_mode.sigChanged.connect(self._on_mode_changed)
        top.addWidget(self.seg_mode)
        lay.addLayout(top)
        summary = QHBoxLayout()
        summary.setSpacing(22)
        summary.setContentsMargins(0, 4, 0, 0)
        self.lbl_big = QLabel("—")
        self.lbl_big.setObjectName("IdxBigReturn")
        self.lbl_big.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        summary.addWidget(self.lbl_big, 0, Qt.AlignmentFlag.AlignBottom)
        self.lbl_meta = QLabel("")
        self.lbl_meta.setObjectName("IdxPerfMeta")
        self.lbl_meta.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_meta.setWordWrap(True)
        summary.addWidget(self.lbl_meta, 1)
        lay.addLayout(summary)
        sub = QHBoxLayout()
        sub.setSpacing(8)
        self.lbl_pill_dd = QLabel("")
        self.lbl_pill_days = QLabel("")
        self.lbl_pill_mode = QLabel("")
        for pill in (self.lbl_pill_dd, self.lbl_pill_days, self.lbl_pill_mode):
            pill.setObjectName("IdxPerfPill")
            pill.setTextFormat(Qt.TextFormat.RichText)
            sub.addWidget(pill)
        sub.addStretch(1)
        lay.addLayout(sub)
        self.chart = IndexPerformanceChart()
        lay.addWidget(self.chart)
        self.lbl_note = QLabel("净值以区间起点归一化为 100；回撤 = 区间内任一时点相对此前高点的最大回落（负数）。"
                               "不提供多指数对比搜索（后续可选）。")
        self.lbl_note.setObjectName("IdxChartNote")
        self.lbl_note.setWordWrap(True)
        lay.addWidget(self.lbl_note)
        root.addWidget(card)
        root.addStretch(1)

    def set_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.range_key = "ytd"
        self.mode = "net"
        self.seg_range.set_current("ytd")
        self.seg_mode.set_current("net")
        self.render()

    def refresh_context(self, row: dict, history) -> None:
        self._row = dict(row or {})
        self._hist = history
        self.render()

    def _on_range_changed(self, key: str) -> None:
        self.range_key = str(key or "ytd")
        self.render()

    def _on_mode_changed(self, key: str) -> None:
        self.mode = "dd" if str(key) == "dd" else "net"
        self.render()

    def render(self) -> None:
        t = theme_tokens()
        payload = performance_payload(self._hist, self.range_key)
        self.payload = payload
        ret = payload.get("return_pct")
        tone = tone_of(ret)
        color = {"positive": t.positive, "negative": t.negative}.get(tone, t.text)
        self.lbl_big.setText(fmt_signed(ret))
        self.lbl_big.setStyleSheet(f"color: {qss_color(color)};")
        label = str(payload.get("label") or "今年来")
        start, end = payload.get("start_date") or "—", payload.get("end_date") or "—"
        base, last = payload.get("base_close"), payload.get("last_close")
        if payload.get("ok") and base is not None and last is not None:
            meta = (f"<b>{label}</b>收益率 · {start} ~ {end}<br>"
                    f"<span style='font-size:11px;color:{qss_color(t.faint)}'>"
                    f"区间涨跌：{fmt_signed(ret)} · 起止点位："
                    f"{fmt_num(base, 2)} → {fmt_num(last, 2)}</span>")
        else:
            meta = "<b>暂无收盘历史数据</b>"
        self.lbl_meta.setText(meta)
        max_dd = payload.get("max_drawdown")
        self.lbl_pill_dd.setText(
            f"最大回撤 <b style='color:{qss_color(t.negative)}'>{fmt_signed(max_dd)}</b>")
        self.lbl_pill_days.setText(f"区间交易日 <b>{int(payload.get('n_days') or 0)}</b>")
        self.lbl_pill_mode.setText(
            f"当前模式 <b>{'净值走势' if self.mode == 'net' else '回撤走势'}</b>")
        self.chart.set_data(payload.get("series") or [], self.mode, ret)

    def _open_fullscreen(self) -> None:
        payload = self.payload
        mode, ret = self.mode, payload.get("return_pct")
        title = f"{self._row.get('name', '')} · 指数业绩"
        chart = IndexPerformanceChart()
        chart.set_data(payload.get("series") or [], mode, ret)
        dlg = ChartFullscreenDialog(self, title, chart)
        self._fullscreen_dlg = dlg
        dlg.finished.connect(lambda _code, d=dlg: self._on_fullscreen_closed(d))
        dlg.update_content(self.lbl_meta.text(), [], self.lbl_note.text())
        dlg.show()

    def _on_fullscreen_closed(self, dlg) -> None:
        if self._fullscreen_dlg is dlg:
            self._fullscreen_dlg = None

    def refresh_theme(self) -> None:
        if self._row:
            self.render()
        self.chart.update()
        dlg = self._fullscreen_dlg
        if dlg is not None:
            try:
                dlg.refresh_theme()
            except RuntimeError:
                self._fullscreen_dlg = None
