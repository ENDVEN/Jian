"""指数详情页视觉组件与 token 化 QSS（★2.46 / INDEX-VALUATION S2）。

对齐 `design/2.45-index-valuation-detail/index.html`：
- 全部颜色从 `ui.theme.theme_tokens()` 派生（浅/深主题可读），自绘组件 paintEvent 实时读 token；
- 组件：头卡 Hero / 行情小卡 QuoteTile / 图例 LegendStrip / 关联基金占位卡；
- QSS：`build_index_detail_qss()`（页面/卡片/按钮/标签/表格/开关/滚动条）。
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QLinearGradient, QPainter,
                         QPainterPath, QPen)
from PyQt6.QtWidgets import (QApplication, QCheckBox, QDialog, QFrame,
                             QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                             QVBoxLayout, QWidget)

from core.index_valuation_detail import fmt_num
from ui.theme import ThemeTokens, theme_tokens
from ui.widgets.etf_flow_parts import qss_color, to_qcolor
from ui.widgets.index_val_parts import band_color, band_soft_qcolor

__all__ = [
    "build_index_detail_qss", "qcolor_qss", "band_pill_style",
    "IndexHeroCard", "IndexQuoteTile", "LegendStrip", "FundPlaceholderCard",
    "ChartFullscreenDialog",
]


def qcolor_qss(color) -> str:
    """QColor / token 字符串 → Qt QSS 颜色。"""
    if isinstance(color, QColor):
        if color.alpha() >= 255:
            return color.name()
        return f"rgba({color.red()},{color.green()},{color.blue()},{color.alpha()})"
    return qss_color(str(color))


def band_pill_style(band: str, tokens: ThemeTokens | None = None,
                    *, neutral: bool = False) -> str:
    t = tokens or theme_tokens()
    if neutral or str(band) == "neutral":
        return (f"background: {qss_color(t.surface_alt)}; color: {qss_color(t.text_secondary)};"
                f" border: 1px solid {qss_color(t.border)}; border-radius: 5px;"
                " padding: 2px 7px; font-size: 12px; font-weight: 700;")
    key = str(band or "na")
    soft = band_soft_qcolor(key, t)
    fg = band_color(key, t)
    return (f"background: {qcolor_qss(soft)}; color: {qss_color(fg)};"
            " border: none; border-radius: 5px; padding: 2px 7px;"
            " font-size: 12px; font-weight: 700;")


def build_index_detail_qss(tokens: ThemeTokens | None = None) -> str:
    t = tokens or theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    return f"""
QWidget#IdxDetailPage {{ background: {c['bg']}; }}
QWidget#IdxDetailBody {{ background: {c['bg']}; }}
QWidget#IdxCell {{ background: transparent; }}
QDialog#IdxFullDlg {{ background: {c['bg']}; }}
QScrollArea#IdxDetailScroll {{ background: transparent; border: none; }}
QScrollArea#IdxDetailScroll > QWidget > QWidget {{ background: {c['bg']}; }}
QScrollArea#IdxLegendScroll {{ background: transparent; border: none; }}
QScrollArea#IdxLegendScroll > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border_strong']}; border-radius: 4px; min-height: 28px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['border_strong']}; border-radius: 4px; min-width: 28px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QFrame#IdxDetailCard {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 12px; }}
QFrame#IdxHero {{ background: transparent; border: none; border-radius: 12px; }}
QLabel#IdxHeroName {{ font-size: 24px; font-weight: 750; color: {c['text']}; }}
QLabel#IdxHeroCode {{ font-size: 12px; color: {c['faint']}; }}
QLabel#IdxHeroMetrics {{ font-size: 13px; color: {c['text_secondary']}; }}
QLabel#IdxHeroDesc {{ font-size: 12px; color: {c['muted']}; }}
QLabel#IdxHeroNote {{ font-size: 12px; color: {c['text_secondary']}; }}
QFrame#IdxNoteBar {{ background: {c['accent']}; border: none; border-radius: 1px; }}
QLabel#IdxRecBadge {{ background: {c['accent_soft']}; border: 1px solid {c['accent_border']};
    color: {c['accent']}; border-radius: 5px; padding: 1px 6px; font-size: 10.5px;
    font-weight: 700; }}
QLabel#IdxChip {{ background: {c['surface']}; border: 1px solid {c['border']};
    color: {c['muted']}; border-radius: 12px; padding: 4px 10px; font-size: 11px; }}
QFrame#IdxQTile {{ background: {c['surface_alt']}; border: 1px solid {c['border']};
    border-radius: 9px; }}
QLabel#IdxQTileLabel {{ font-size: 11px; color: {c['faint']}; }}
QLabel#IdxQTileValue {{ font-size: 20px; font-weight: 750; color: {c['text']}; }}
QLabel#IdxQTileSub {{ font-size: 11px; color: {c['faint']}; }}
QPushButton#IdxOutlineBtn {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 6px 11px;
    font-size: 12px; font-weight: 600; }}
QPushButton#IdxOutlineBtn:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#IdxOutlineBtn:disabled {{ color: {c['faint']}; }}
QPushButton#IdxDtab {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 15px; padding: 6px 13px;
    font-size: 12.5px; font-weight: 600; }}
QPushButton#IdxDtab:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#IdxDtab[active="true"] {{ background: {c['accent']}; border-color: {c['accent']};
    color: {c['on_accent']}; }}
QPushButton#IdxIconBtn {{ background: {c['surface']}; color: {c['muted']};
    border: 1px solid {c['border']}; border-radius: 6px; font-size: 12px; }}
QPushButton#IdxIconBtn:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#IdxMoreBtn {{ background: {c['surface']}; color: {c['accent']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 5px 14px;
    font-size: 12px; font-weight: 600; }}
QPushButton#IdxMoreBtn:hover {{ border-color: {c['accent_border']}; background: {c['accent_soft']}; }}
QCheckBox#IdxToggle {{ color: {c['muted']}; font-size: 11.5px; spacing: 4px; }}
QCheckBox#IdxToggle::indicator {{ width: 13px; height: 13px; border: 1px solid {c['border_strong']};
    border-radius: 3px; background: {c['surface']}; }}
QCheckBox#IdxToggle::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}
QLabel#IdxCardTitle {{ font-size: 14px; font-weight: 700; color: {c['text']}; }}
QLabel#IdxCardSubTitle {{ font-size: 12px; font-weight: 600; color: {c['text_secondary']}; }}
QLabel#IdxHint {{ font-size: 11px; color: {c['faint']}; }}
QLabel#IdxMuted {{ font-size: 12px; color: {c['muted']}; }}
QLabel#IdxSnap {{ font-size: 12px; color: {c['muted']}; }}
QLabel#IdxChartNote {{ font-size: 11px; color: {c['faint']}; }}
QLabel#IdxLegendText {{ font-size: 11px; color: {c['muted']}; }}
QLabel#IdxStatusBar {{ font-size: 11.5px; border-radius: 8px; padding: 7px 10px; }}
QLabel#IdxStatusBar[tone="info"] {{ background: {c['accent_soft']}; color: {c['accent']};
    border: 1px solid {c['accent_border']}; }}
QLabel#IdxStatusBar[tone="warn"] {{ background: {c['warning_soft']}; color: {c['warning']};
    border: 1px solid {c['warning_border']}; }}
QLabel#IdxStatusBar[tone="error"] {{ background: {c['negative_soft']}; color: {c['negative']};
    border: 1px solid {c['negative_border']}; }}
QLabel#IdxBigReturn {{ font-size: 27px; font-weight: 800; color: {c['text']}; }}
QLabel#IdxPerfMeta {{ font-size: 12px; color: {c['muted']}; }}
QLabel#IdxPerfPill {{ background: {c['surface_alt']}; border: 1px solid {c['border']};
    color: {c['muted']}; border-radius: 6px; padding: 3px 8px; font-size: 11.5px; }}
QLabel#IdxFundPlaceholder {{ border: 1px dashed {c['border']}; border-radius: 9px;
    background: {c['surface_alt']}; color: {c['faint']}; font-size: 12px; padding: 18px 14px; }}
QLabel#IdxInfoName {{ font-size: 12.5px; font-weight: 700; color: {c['text']}; }}
QLabel#IdxInfoHint {{ font-size: 10.5px; color: {c['faint']}; }}
QLabel#IdxStockName {{ font-size: 12px; font-weight: 600; color: {c['text']}; }}
QLabel#IdxStockCode {{ font-size: 10.5px; color: {c['faint']}; }}
QTableWidget#IdxDetailTable {{ background: transparent; border: none; outline: 0;
    gridline-color: transparent; selection-background-color: transparent; }}
QTableWidget#IdxDetailTable::item {{ border: none; padding: 0 10px; color: {c['text_secondary']};
    font-size: 12px; }}
QTableWidget#IdxDetailTable QHeaderView::section {{ background: {c['table_head']};
    color: {c['muted']}; font-size: 11px; font-weight: 600; border: none;
    border-bottom: 1px solid {c['border']}; padding: 8px 10px; }}
QTableWidget#IdxDetailTable QTableCornerButton::section {{ background: {c['table_head']};
    border: none; }}
QTableWidget#IdxDetailTable QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
"""


class IndexHeroCard(QFrame):
    """指数头卡：淡色渐变底随估值等级变化 + 名称/代码/角标/等级/主指标/中性说明/状态 chips。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IdxHero")
        self._band = "na"
        self._data: dict = {}
        root = QHBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(0)
        line1 = QHBoxLayout()
        line1.setSpacing(8)
        self.lbl_name = QLabel("—")
        self.lbl_name.setObjectName("IdxHeroName")
        self.lbl_code = QLabel("")
        self.lbl_code.setObjectName("IdxHeroCode")
        self.lbl_rec = QLabel("")
        self.lbl_rec.setObjectName("IdxRecBadge")
        self.lbl_level = QLabel("—")
        self.lbl_level.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line1.addWidget(self.lbl_name)
        line1.addWidget(self.lbl_code, 0, Qt.AlignmentFlag.AlignBottom)
        line1.addWidget(self.lbl_rec, 0, Qt.AlignmentFlag.AlignVCenter)
        line1.addWidget(self.lbl_level, 0, Qt.AlignmentFlag.AlignVCenter)
        line1.addStretch(1)
        left.addLayout(line1)
        self.lbl_metrics = QLabel("")
        self.lbl_metrics.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_metrics.setObjectName("IdxHeroMetrics")
        self.lbl_metrics.setContentsMargins(0, 10, 0, 0)
        left.addWidget(self.lbl_metrics)
        self.lbl_desc = QLabel("")
        self.lbl_desc.setObjectName("IdxHeroDesc")
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setContentsMargins(0, 7, 0, 0)
        left.addWidget(self.lbl_desc)
        note_row = QHBoxLayout()
        note_row.setContentsMargins(0, 9, 0, 0)
        note_row.setSpacing(10)
        self.note_bar = QFrame()
        self.note_bar.setObjectName("IdxNoteBar")
        self.note_bar.setFixedWidth(3)
        self.note_bar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("IdxHeroNote")
        self.lbl_note.setWordWrap(True)
        note_row.addWidget(self.note_bar)
        note_row.addWidget(self.lbl_note, 1)
        left.addLayout(note_row)
        root.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.chip_date = QLabel("")
        self.chip_source = QLabel("")
        self.chip_metric = QLabel("")
        for chip in (self.chip_date, self.chip_source, self.chip_metric):
            chip.setObjectName("IdxChip")
            chip.setTextFormat(Qt.TextFormat.RichText)
            chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
            right.addWidget(chip, 0, Qt.AlignmentFlag.AlignRight)
        root.addLayout(right, 0)

    def band(self) -> str:
        return self._band

    def data(self) -> dict:
        return dict(self._data)

    def set_data(self, data: dict | None) -> None:
        d = dict(data or {})
        self._data = d
        t = theme_tokens()
        band = str(d.get("band") or "na")
        self._band = band
        self.lbl_name.setText(str(d.get("name") or "—"))
        self.lbl_code.setText(str(d.get("code") or ""))
        rec_label = str(d.get("recommand_label") or "")
        self.lbl_rec.setVisible(bool(rec_label))
        self.lbl_rec.setText(rec_label)
        level = str(d.get("level") or "—")
        self.lbl_level.setText(level)
        soft = band_soft_qcolor(band, t)
        self.lbl_level.setStyleSheet(
            f"background: {qcolor_qss(soft)}; color: {qss_color(band_color(band, t))};"
            " border-radius: 5px; padding: 2px 8px; font-size: 10.5px; font-weight: 700;")
        short = str(d.get("metric_label") or "")
        raw_val = d.get("value")
        unit = str(d.get("unit") or "")
        digits = 2
        val_text = (fmt_num(raw_val, digits, unit) if short else "—")
        pct = d.get("pct")
        pct_text = "—" if pct is None else f"{float(pct):.2f}%"
        src_note = ""
        if d.get("pct_source") == "snapshot_fallback":
            src_note = " · 已回退快照分位"
        elif d.get("pct_source") == "snapshot":
            src_note = " · 快照分位"
        window = "近10年" if not d.get("insufficient") else "全部历史"
        self.lbl_metrics.setText(
            f"当前 <b>{short} {val_text}</b> <span style='color:{qss_color(t.muted)}'>·</span> "
            f"分位 <b>{pct_text}</b> "
            f"<span style='color:{qss_color(t.faint)};font-size:11.5px'>"
            f"（{window} · 主指标 {short}{src_note}）</span>")
        self.lbl_desc.setText(str(d.get("desc") or ""))
        self.lbl_note.setText(str(d.get("note") or ""))
        date_text = str(d.get("update_time") or "—")
        self.chip_date.setText(
            f"<span style='color:{qss_color(t.positive)}'>●</span> 数据截至 <b>{date_text}</b>")
        source_raw = str(d.get("source") or "")
        source_label = "参考站接口" if "参考站" in source_raw else (source_raw or "本地缓存")
        state = "陈旧" if d.get("stale") else "最新"
        self.chip_source.setText(f"来源 <b>{source_label} · {state}</b>")
        rec = str(d.get("recommand_label") or "")
        metric_text = f"{short}（{rec}）" if rec else short
        self.chip_metric.setText(f"主指标 <b>{metric_text}</b>")
        self.chip_source.setToolTip(
            f"数据源：{source_raw or '—'}\n数据截至：{date_text}\n"
            f"分位来源：{d.get('pct_source') or '—'}")
        self.update()

    def refresh_theme(self) -> None:
        if self._data:
            self.set_data(self._data)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 12.0, 12.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(to_qcolor(t.surface))
        p.drawPath(path)
        p.save()
        p.setClipPath(path)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        soft = QColor(band_soft_qcolor(self._band, t))
        grad.setColorAt(0.0, soft)
        grad.setColorAt(0.72, to_qcolor(t.surface))
        grad.setColorAt(1.0, to_qcolor(t.surface))
        p.fillRect(r, grad)
        p.restore()
        border = to_qcolor(t.accent_border if self._band == "mid" else t.border)
        p.setPen(QPen(border, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class IndexQuoteTile(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IdxQTile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(0)
        self.lbl_label = QLabel("")
        self.lbl_label.setObjectName("IdxQTileLabel")
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("IdxQTileValue")
        self.lbl_sub = QLabel("")
        self.lbl_sub.setObjectName("IdxQTileSub")
        lay.addWidget(self.lbl_label)
        lay.addSpacing(3)
        lay.addWidget(self.lbl_value)
        lay.addSpacing(2)
        lay.addWidget(self.lbl_sub)

    def set_data(self, label: str, value: str, sub: str = "",
                 tone: str = "flat", *, small: bool = False) -> None:
        t = theme_tokens()
        self.lbl_label.setText(str(label))
        self.lbl_value.setText(str(value))
        self.lbl_sub.setText(str(sub))
        color = {"positive": t.positive, "negative": t.negative}.get(str(tone), t.text)
        self.lbl_value.setStyleSheet(
            f"font-size: {17 if small else 20}px; font-weight: 750; color: {qss_color(color)};")


class _LegendSwatch(QWidget):
    def __init__(self, kind: str, color: str, parent=None):
        super().__init__(parent)
        self._kind = kind
        self._color = color
        self.setFixedSize(14 if kind in ("line", "dash", "sep") else 9,
                          1 if kind == "sep" else (12 if kind == "block" else 10))

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = to_qcolor(self._color)
        if self._kind == "block":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(self.rect()), 2.0, 2.0)
        else:
            pen = QPen(c, 2)
            if self._kind == "dash":
                pen.setStyle(Qt.PenStyle.DashLine)
                pen.setDashPattern([4, 3])
            p.setPen(pen)
            y = self.height() / 2.0
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
        p.end()


class LegendStrip(QWidget):
    """图例条：支持折线/虚线/色块/分隔线 + 文本。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(12)
        self._items: list[dict] = []
        self._lay.addStretch(1)

    def items(self) -> list[dict]:
        return list(self._items)

    def set_items(self, items: list[dict] | None) -> None:
        while self._lay.count():
            it = self._lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._items = [dict(x) for x in (items or []) if isinstance(x, dict)]
        t = theme_tokens()
        for item in self._items:
            kind = str(item.get("kind") or "block")
            if kind == "sep":
                sep = _LegendSwatch("sep", t.border)
                self._lay.addWidget(sep)
                continue
            color = str(item.get("color") or t.muted)
            sw = _LegendSwatch(kind, color)
            self._lay.addWidget(sw)
            lbl = QLabel(str(item.get("text") or ""))
            lbl.setObjectName("IdxLegendText")
            if item.get("bold"):
                f = lbl.font()
                f.setBold(True)
                lbl.setFont(f)
            style = f"color: {qss_color(str(item.get('text_color') or t.muted))};"
            if item.get("bold"):
                style += " font-weight: 600;"
            lbl.setStyleSheet(style)
            self._lay.addWidget(lbl)
        self._lay.addStretch(1)


class ChartFullscreenDialog(QDialog):
    """图表卡片放大窗口：保留快照/图例/说明/叠加开关 + 自适应尺寸与最大化。

    对齐样式稿：放大的是整张图卡（`chart-top` 快照与开关、图例、图表、底部说明），
    不是只拿一个纯图；窗口可拖拽缩放/最大化，图表随窗口宽高实时重绘，
    坐标刻度随空间自适应（日期标签数量/纵轴网格/字号）。
    """

    def __init__(self, parent, title: str, chart: QWidget, *,
                 toggles: list[tuple[str, str, bool]] | None = None,
                 on_toggle=None):
        super().__init__(parent.window() if parent is not None else None)
        self.setObjectName("IdxFullDlg")
        self.setWindowTitle(str(title or "图表"))
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setStyleSheet(build_index_detail_qss())
        self._on_toggle = on_toggle
        self._toggles: dict[str, QCheckBox] = {}
        self.chart = chart
        if hasattr(chart, "set_expandable"):
            chart.set_expandable(True)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(0)
        card = QFrame()
        card.setObjectName("IdxDetailCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 13, 16, 14)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.lbl_snap = QLabel("")
        self.lbl_snap.setObjectName("IdxSnap")
        self.lbl_snap.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_snap.setWordWrap(True)
        top.addWidget(self.lbl_snap, 1)
        for key, label, checked in (toggles or []):
            cb = QCheckBox(str(label))
            cb.setObjectName("IdxToggle")
            cb.setChecked(bool(checked))
            cb.toggled.connect(lambda chk, k=str(key): self._toggle_changed(k, chk))
            top.addWidget(cb)
            self._toggles[str(key)] = cb
        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("IdxIconBtn")
        self.btn_close.setFixedSize(26, 24)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setToolTip("退出放大 (Esc)")
        self.btn_close.clicked.connect(self.close)
        top.addWidget(self.btn_close)
        lay.addLayout(top)
        self.legend = LegendStrip()
        lay.addWidget(self.legend)
        lay.addWidget(chart, 1)
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("IdxChartNote")
        self.lbl_note.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_note.setWordWrap(True)
        lay.addWidget(self.lbl_note)
        root.addWidget(card, 1)
        self._fit_to_screen(parent)

    def _fit_to_screen(self, reference) -> None:
        screen = None
        if reference is not None:
            try:
                screen = reference.screen()
            except Exception:  # noqa: BLE001
                screen = None
        if screen is None and QApplication.instance() is not None:
            screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        if avail is not None:
            sw, sh = int(avail.width()), int(avail.height())
        else:
            sw, sh = 1600, 900
            avail = None
        min_w = min(880, max(560, sw - 60))
        min_h = min(560, max(440, sh - 90))
        self.setMinimumSize(min_w, min_h)
        w = min(max(920, int(sw * 0.9)), max(min_w, sw - 32))
        h = min(max(640, int(sh * 0.88)), max(min_h, sh - 48))
        self.resize(max(min_w, w), max(min_h, h))
        if avail is not None:
            fg = self.frameGeometry()
            fg.moveCenter(avail.center())
            self.move(fg.topLeft())

    def _toggle_changed(self, key: str, checked: bool) -> None:
        if callable(self._on_toggle):
            self._on_toggle(str(key), bool(checked))

    def toggle_states(self) -> dict[str, bool]:
        return {k: bool(cb.isChecked()) for k, cb in self._toggles.items()}

    def update_content(self, snap_html: str, legend_items: list[dict] | None,
                       note_html: str, toggle_states: dict | None = None) -> None:
        """同步快照行/图例/说明/开关状态（主卡片与放大窗口保持一致）。"""
        self.lbl_snap.setText(str(snap_html or ""))
        self.legend.set_items(legend_items or [])
        self.lbl_note.setText(str(note_html or ""))
        if toggle_states:
            for key, cb in self._toggles.items():
                if key in toggle_states:
                    cb.blockSignals(True)
                    cb.setChecked(bool(toggle_states[key]))
                    cb.blockSignals(False)
        self.updateGeometry()

    def refresh_theme(self) -> None:
        self.setStyleSheet(build_index_detail_qss())
        if hasattr(self.chart, "update"):
            self.chart.update()
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)


class FundPlaceholderCard(QFrame):
    """关联基金占位（首期保留入口显示「后续接入」，不抓取基金列表）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IdxDetailCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(15, 13, 15, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("关联基金")
        title.setObjectName("IdxCardTitle")
        head.addWidget(title)
        head.addStretch(1)
        badge = QLabel("后续接入")
        badge.setObjectName("IdxRecBadge")
        head.addWidget(badge)
        lay.addLayout(head)
        placeholder = QLabel("首期先上线「申万行业环图 + 成分股表」；关联基金区块保留入口，显示“后续接入”。")
        placeholder.setObjectName("IdxFundPlaceholder")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder.setWordWrap(True)
        lay.addWidget(placeholder)
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("IdxChartNote")
        self.lbl_note.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_note.setWordWrap(True)
        lay.addWidget(self.lbl_note)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.lbl_note.setText(
            "接入后（数据会持续变化，需定期联网刷新，不纳入离线静态包）：热门 / 全部 / 场内 / 场外列表；"
            f"双击 <b>场内 ETF / LOF</b> 弹出小窗，可「加入自选」并跳转市场行情查看具体行情；"
            "场外基金不显示这些操作。A/C 份额合并口径届时统一。")
        self.update()
