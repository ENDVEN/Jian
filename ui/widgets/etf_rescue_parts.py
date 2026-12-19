"""救市监测页组件（★2.57 / RESCUE-MONITOR，对齐 design/2.57-rescue-monitor/index.html v3）。

- 全部颜色取 `ui/theme.theme_tokens()`（浅/深主题可读）；
- Hero：大比例 + 状态 pill + 阈值条 + 3 个语义色关键统计（距敏感阈值/历史分位/20日变化）；
- 主图：4 档压力色带 + 阈值虚线 + 自动压力区段阴影 + 中证全指右轴（可选）；
  融资余额仅在悬停提示中展示；不额外开融资余额坐标轴；
- 自动压力区段表：只读，量化列随当前宽基池动态重算；
- 公开事件注记：独立本地 JSON 可选维护，不参与自动区段计算，冲突/损坏安全降级；
- 不使用 QGraphicsOpacityEffect（吸取 Qt 6.11.2 原生绘制崩溃教训）。
"""
from __future__ import annotations

import bisect
import math
from datetime import datetime

from PyQt6.QtCore import QDate, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QDateEdit, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from core.rescue_metrics import RESCUE_RULES, classify_rescue_state
from data import rescue_notes_store as notes_store
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import qss_color, to_qcolor
from ui.widgets.styles import ui_font

__all__ = [
    "RescueGaugeStrip", "RescueStatBlock", "RescueHeroCard", "RescueChart",
    "RescueEpisodeTable", "RescueNoteDialog", "RescueNotesPanel",
]


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x or not math.isfinite(x):
        return None
    return x


def _fmt(v, digits: int = 2, signed: bool = False, comma: bool = False) -> str:
    x = _num(v)
    if x is None:
        return "—"
    sign = "+" if (signed and x > 0) else ("-" if (signed and x < 0) else "")
    val = abs(x) + 1e-9  # 254.355 显示为 254.36，和样式稿/常规四舍五入一致
    txt = f"{val:,.{digits}f}" if comma else f"{val:.{digits}f}"
    return sign + txt


def _fmt_num_yi(v) -> str:
    x = _num(v)
    if x is None:
        return "—"
    return f"{_fmt(x, 2, signed=True, comma=True)} 亿"


_STATE_TONE = {
    "rescue_deep": "negative",
    "trigger_zone": "heat",
    "watch": "warning",
    "safe": "positive",
    "unknown": "neutral",
}


def _tone_color(tone: str, t) -> str:
    return {
        "negative": t.negative,
        "heat": t.heat_text,
        "warning": t.warning,
        "positive": t.positive,
        "accent": t.accent,
        "neutral": t.text,
    }.get(str(tone or "neutral"), t.text)


def _tone_pill_tokens(tone: str, t) -> tuple[str, str, str]:
    return {
        "negative": (t.negative_soft, t.negative_border, t.negative),
        "heat": (t.heat_soft, t.heat_border, t.heat_text),
        "warning": (t.warning_soft, t.warning_border, t.warning),
        "positive": (t.positive_soft, t.positive_border, t.positive),
        "neutral": (t.surface_alt, t.border, t.muted),
    }.get(str(tone or "neutral"), (t.surface_alt, t.border, t.muted))


def _percentile_tone(pct) -> str:
    x = _num(pct)
    if x is None:
        return "neutral"
    if x <= 20:
        return "negative"
    if x <= 40:
        return "heat"
    if x <= 60:
        return "warning"
    return "positive"


def _signed_tone(v, threshold: float = 1.0) -> str:
    x = _num(v)
    if x is None:
        return "neutral"
    if x >= threshold:
        return "positive"
    if x <= -threshold:
        return "negative"
    return "neutral"


def _classify_key(ratio) -> tuple[str, str]:
    st = classify_rescue_state(ratio)
    key = str(st.get("key") or "unknown")
    return key, str(st.get("label") or "数据不足")


class RescueGaugeStrip(QWidget):
    """210%~310% 压力阈值条：4 档色带 + 当前比例标记 + 阈值标签。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ratio = None
        self.setFixedHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_ratio(self, ratio) -> None:
        self._ratio = _num(ratio)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = max(10.0, float(self.width()))
        bar = QRectF(0.5, 2.0, w - 1.0, 15.0)
        rad = 7.5
        path = QPainterPath()
        path.addRoundedRect(bar, rad, rad)
        p.save()
        p.setClipPath(path)
        zones = (
            (0.0, 20.0, t.negative_soft),
            (20.0, 30.0, t.heat_soft),
            (30.0, 50.0, t.warning_soft),
            (50.0, 100.0, t.positive_soft),
        )
        for start, end, token in zones:
            x1 = bar.left() + bar.width() * start / 100.0
            x2 = bar.left() + bar.width() * end / 100.0
            p.fillRect(QRectF(x1, bar.top(), max(0.5, x2 - x1), bar.height()),
                       to_qcolor(token))
        p.restore()
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(bar, rad, rad)
        if self._ratio is not None:
            pos = max(0.0, min(100.0, (self._ratio - 210.0) / 100.0 * 100.0))
            x = bar.left() + bar.width() * pos / 100.0
            p.setPen(QPen(to_qcolor(t.text), 2.6))
            p.drawLine(QPointF(x, bar.top() - 2.0), QPointF(x, bar.bottom() + 2.0))
            p.setPen(QPen(to_qcolor(t.surface), 1.5))
            p.setBrush(to_qcolor(t.text))
            p.drawEllipse(QPointF(x, bar.top() - 2.0), 3.5, 3.5)
        # labels
        p.setFont(ui_font(9))
        gates = (
            (0.0, "210%", "", "left"),
            (20.0, "230%", "高压阈值", "center"),
            (30.0, "240%", "敏感阈值", "center"),
            (50.0, "260%", "缓冲阈值", "center"),
            (100.0, "310%", "", "right"),
        )
        fm = QFontMetrics(p.font())
        for pos, big, sub, align in gates:
            x = bar.left() + bar.width() * pos / 100.0
            bw = fm.horizontalAdvance(big)
            if align == "left":
                tx = x
            elif align == "right":
                tx = x - bw
            else:
                tx = x - bw / 2.0
            p.setPen(QPen(to_qcolor(t.text_secondary)))
            p.drawText(QPointF(tx, bar.bottom() + 14.0), big)
            if sub:
                sw = fm.horizontalAdvance(sub)
                p.setPen(QPen(to_qcolor(t.faint)))
                p.drawText(QPointF(x - sw / 2.0, bar.bottom() + 26.0), sub)
        p.end()


class RescueStatBlock(QFrame):
    """Hero 右侧关键统计：左侧语义竖条 + 语义色数值 + 脚注。"""

    def __init__(self, label: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("EtfRescueStat")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 2, 2, 2)
        lay.setSpacing(1)
        self.lbl_label = QLabel(label)
        self.lbl_label.setObjectName("EtfRescueStatLabel")
        lay.addWidget(self.lbl_label)
        vrow = QHBoxLayout()
        vrow.setSpacing(2)
        vrow.setContentsMargins(0, 0, 0, 0)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfRescueStatValue")
        vrow.addWidget(self.lbl_value, 0, Qt.AlignmentFlag.AlignBaseline)
        self.lbl_unit = QLabel("")
        self.lbl_unit.setObjectName("EtfRescueStatUnit")
        vrow.addWidget(self.lbl_unit, 0, Qt.AlignmentFlag.AlignBaseline)
        vrow.addStretch(1)
        lay.addLayout(vrow)
        self.lbl_foot = QLabel("")
        self.lbl_foot.setObjectName("EtfRescueStatFoot")
        self.lbl_foot.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_foot.setWordWrap(True)
        lay.addWidget(self.lbl_foot)
        self._tone = "neutral"
        self._value = "—"
        self._unit = ""
        self._foot = ""

    def set_data(self, label: str, value_text: str, unit: str = "",
                 foot_html: str = "", tone: str = "neutral") -> None:
        t = theme_tokens()
        tone = tone if tone in ("negative", "heat", "warning", "positive", "neutral") else "neutral"
        self._tone, self._value, self._unit, self._foot = tone, value_text, unit, foot_html
        col = _tone_color(tone, t)
        self.setStyleSheet(
            f"QFrame#EtfRescueStat {{ background: transparent; border: none;"
            f" border-left: 2px solid {qss_color(col)}; }}")
        self.lbl_label.setText(label)
        self.lbl_value.setText(str(value_text or "—"))
        self.lbl_value.setStyleSheet(f"color:{qss_color(col)};")
        self.lbl_unit.setText(str(unit or ""))
        self.lbl_unit.setVisible(bool(unit))
        self.lbl_unit.setStyleSheet(f"color:{qss_color(col)};")
        self.lbl_foot.setText(str(foot_html or ""))
        self.setToolTip("")


class RescueHeroCard(QFrame):
    """顶部 Hero：当前比例 / 分档 pill / 阈值条 + 3 个语义色统计。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfHero")
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 13, 17, 13)
        root.setSpacing(20)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.lbl_kicker = QLabel("市场平均维持担保比例")
        self.lbl_kicker.setObjectName("EtfRescueKicker")
        left.addWidget(self.lbl_kicker)
        rrow = QHBoxLayout()
        rrow.setSpacing(8)
        rrow.setContentsMargins(0, 0, 0, 0)
        self.lbl_ratio = QLabel("—")
        self.lbl_ratio.setObjectName("EtfRescueHeroRatio")
        rrow.addWidget(self.lbl_ratio, 0, Qt.AlignmentFlag.AlignBaseline)
        self.lbl_unit = QLabel("%")
        self.lbl_unit.setObjectName("EtfRescueHeroUnit")
        rrow.addWidget(self.lbl_unit, 0, Qt.AlignmentFlag.AlignBaseline)
        self.lbl_state = QLabel("数据不足")
        self.lbl_state.setObjectName("EtfRescuePill")
        rrow.addWidget(self.lbl_state, 0, Qt.AlignmentFlag.AlignVCenter)
        self.lbl_delta = QLabel("")
        self.lbl_delta.setObjectName("EtfRescueDelta")
        rrow.addWidget(self.lbl_delta, 0, Qt.AlignmentFlag.AlignVCenter)
        rrow.addStretch(1)
        left.addLayout(rrow)
        self.gauge = RescueGaugeStrip()
        left.addWidget(self.gauge)
        root.addLayout(left, 115)
        right = QHBoxLayout()
        right.setSpacing(9)
        self.stat_20 = RescueStatBlock("20日 / 5日变化")
        self.stat_dist = RescueStatBlock("距敏感阈值（240%）")
        self.stat_pct = RescueStatBlock("历史分位 · 2012 以来")
        for w in (self.stat_20, self.stat_dist, self.stat_pct):
            right.addWidget(w, 1)
        root.addLayout(right, 85)

    def set_data(self, summary: dict | None, rules: dict | None = None) -> None:
        t = theme_tokens()
        s = summary if isinstance(summary, dict) else {}
        rt = {**RESCUE_RULES, **(rules or {})}
        if not s.get("ok"):
            self.lbl_ratio.setText("—")
            self._set_state_pill("数据不足", "neutral")
            self.lbl_delta.setText("暂无两融数据")
            self.lbl_delta.setStyleSheet(f"color:{qss_color(t.muted)};")
            self.gauge.set_ratio(None)
            self.stat_20.set_data("20日 / 5日变化", "—", "pct", "数据不足", "neutral")
            self.stat_dist.set_data("距敏感阈值（240%）", "—", "pct", "数据不足", "neutral")
            self.stat_pct.set_data("历史分位 · 2012 以来", "—", "%", "数据不足", "neutral")
            return
        ratio = _num(s.get("ratio"))
        key, label = _classify_key(ratio)
        tone = _STATE_TONE.get(key, "neutral")
        self.lbl_ratio.setText(_fmt(ratio, 2))
        self.lbl_unit.setText("%")
        self._set_state_pill(label, tone)
        c1 = _num(s.get("change_1d"))
        d_tone = "positive" if (c1 is not None and c1 > 0) else (
            "negative" if (c1 is not None and c1 < 0) else "neutral")
        self.lbl_delta.setText(
            "较前日 —" if c1 is None else f"较前日 {_fmt(c1, 2, signed=True)} pct")
        self.lbl_delta.setStyleSheet(
            f"color:{qss_color(_tone_color(d_tone if d_tone != 'neutral' else 'neutral', t))};")
        self.gauge.set_ratio(ratio)

        # 20日/5日变化：上行=缓冲走强（绿），下行=压力走强（红）
        c20, c5 = _num(s.get("change_20d")), _num(s.get("change_5d"))
        tone20 = _signed_tone(c20, 1.0)
        c5_col = qss_color(_tone_color("positive" if (c5 or 0) > 0 else "negative", t)) \
            if c5 is not None and c5 != 0 else qss_color(t.muted)
        foot20 = f'5日 <b style="color:{c5_col};">{_fmt(c5, 2, signed=True)} pct</b>'
        self.stat_20.set_data("20日 / 5日变化", _fmt(c20, 2, signed=True), "pct",
                              foot20, tone20)
        # 距敏感阈值：颜色跟随当前压力分档
        trig = float(rt.get("ratio_trigger_line", 240.0))
        deep = float(rt.get("ratio_deep_line", 230.0))
        dist_trig = _num(s.get("distance_to_trigger"))
        foot_dist = ("距高压阈值（230%）<b>"
                     + _fmt(s.get("distance_to_deep"), 2, signed=True) + " pct</b>")
        self.stat_dist.set_data(
            f"距敏感阈值（{trig:.0f}%）", _fmt(dist_trig, 2, signed=True), "pct",
            foot_dist, tone)
        # 历史分位：越低=压力越强（红/橙），越高=缓冲越强（绿）
        pct = _num(s.get("percentile"))
        ptone = _percentile_tone(pct)
        days_total = _num(s.get("days_total"))
        days_le = _num(s.get("days_le_trigger"))
        pct_le = (days_le / days_total * 100.0) if (days_le is not None and days_total) else None
        pct_col = qss_color(_tone_color(ptone, t))
        foot_pct = f'≤240% 占 <b style="color:{pct_col};">{_fmt(pct_le, 2)}%</b>'
        self.stat_pct.set_data("历史分位 · 2012 以来", _fmt(pct, 2), "%",
                               foot_pct, ptone)

    def _set_state_pill(self, text: str, tone: str) -> None:
        t = theme_tokens()
        soft, border, fg = _tone_pill_tokens(tone, t)
        self.lbl_state.setText(str(text or "数据不足"))
        self.lbl_state.setStyleSheet(
            f"background:{qss_color(soft)}; border:1px solid {qss_color(border)};"
            f" color:{qss_color(fg)}; border-radius:10px; padding:2px 8px;"
            " font-size:11px; font-weight:700;")


class RescueChart(QWidget):
    """市场平均担保比例日线：4 档压力色带 + 自动区段阴影 + 中证全指可选右轴。"""

    _RANGE_YEARS = {"1y": 1, "3y": 3, "5y": 5, "10y": 10, "all": 0}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._series: list[dict] = []
        self._bench: dict = {}
        self._episodes: list[dict] = []
        self._range = "5y"
        self._bench_on = True
        self._episodes_on = True
        self._hover = -1
        self._plot: QRectF | None = None
        self._last_rows: list[dict] = []
        self.setFixedHeight(356)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip("悬停查看当日担保比例、中证全指、融资余额与压力区段")
        self._tip = QFrame(self)
        self._tip.setObjectName("EtfRescueTip")
        self._tip.setVisible(False)
        self._tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        tl = QVBoxLayout(self._tip)
        tl.setContentsMargins(9, 7, 9, 7)
        tl.setSpacing(0)
        self._tip_lbl = QLabel("")
        self._tip_lbl.setObjectName("EtfRescueTipText")
        self._tip_lbl.setTextFormat(Qt.TextFormat.RichText)
        self._tip_lbl.setWordWrap(True)
        self._tip_lbl.setMinimumWidth(150)
        self._tip_lbl.setMaximumWidth(230)
        tl.addWidget(self._tip_lbl)

    def set_data(self, series, benchmark=None, episodes=None) -> None:
        pts = []
        for r in (series or []):
            if not isinstance(r, dict):
                continue
            d = str(r.get("date") or "")[:10]
            if not d:
                continue
            pts.append({
                "date": d,
                "ratio": _num(r.get("ratio")),
                "fin_balance": _num(r.get("fin_balance")),
            })
        pts.sort(key=lambda x: x["date"])
        self._series = pts
        self._bench = dict(benchmark) if isinstance(benchmark, dict) else {}
        self._episodes = [dict(e) for e in (episodes or []) if isinstance(e, dict)]
        self._hover = -1
        self._tip.setVisible(False)
        self.update()

    def set_range(self, r: str) -> None:
        if r in self._RANGE_YEARS:
            self._range = r
            self._hover = -1
            self._tip.setVisible(False)
            self.update()

    def set_benchmark_enabled(self, on: bool) -> None:
        self._bench_on = bool(on)
        self.update()

    def set_episodes_enabled(self, on: bool) -> None:
        self._episodes_on = bool(on)
        self.update()

    def has_benchmark(self) -> bool:
        return bool(self._bench.get("series"))

    def _bench_map(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for rec in (self._bench.get("series") or []):
            if not isinstance(rec, dict):
                continue
            d = str(rec.get("date") or "")[:10]
            v = _num(rec.get("close"))
            if d and v is not None and v > 0:
                out[d] = float(v)
        return out

    def _cutoff(self) -> str:
        if not self._series:
            return ""
        years = self._RANGE_YEARS.get(self._range, 5)
        if not years:
            return "0000-00-00"
        last = self._series[-1]["date"]
        try:
            dt = datetime.strptime(last, "%Y-%m-%d")
            dt = dt.replace(year=dt.year - years)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            # 2 月 29 日等边界：退回 2 月 28 日
            try:
                dt = datetime.strptime(last, "%Y-%m-%d")
                dt = dt.replace(year=dt.year - years, day=28)
                return dt.strftime("%Y-%m-%d")
            except Exception:  # noqa: BLE001
                return "0000-00-00"

    def _rows(self) -> list[dict]:
        cutoff = self._cutoff()
        rows = [r for r in self._series if not cutoff or r["date"] >= cutoff]
        if len(rows) < 2:
            rows = list(self._series)
        return rows

    def _plot_rect(self) -> QRectF:
        r = QRectF(self.rect())
        show_bench = bool(self._bench_on and self.has_benchmark())
        right_pad = 62.0 if show_bench else 20.0
        return QRectF(52.0, 22.0, max(20.0, r.width() - 52.0 - right_pad),
                      max(20.0, r.height() - 22.0 - 32.0))

    def _tooltip_html(self, idx: int) -> str:
        rows = self._last_rows or self._rows()
        if idx < 0 or idx >= len(rows):
            return ""
        r = rows[idx]
        t = theme_tokens()
        ratio = r.get("ratio")
        st = classify_rescue_state(ratio)
        tone = _STATE_TONE.get(str(st.get("key")), "neutral")
        col = qss_color(_tone_color(tone, t))
        lines = [f"<b>{r['date']}</b>"]
        lines.append(
            f"平均担保比例 <b>{'数据缺失' if ratio is None else _fmt(ratio, 2) + '%'}</b>")
        lines.append(
            f"状态 <b style='color:{col};'>{st.get('label') or '数据不足'}</b>")
        ben = self._bench_map()
        if self._bench_on and ben:
            avail = [d for d in ben if d <= r["date"]]
            if avail:
                lines.append(f"中证全指 <b>{_fmt(ben[max(avail)], 2)}</b>")
        fin = r.get("fin_balance")
        if fin is not None:
            lines.append(f"融资余额 <b>{_fmt(fin, 2, comma=True)} 亿</b>")
        ep = self._episode_at(r["date"])
        if ep:
            lines.append(
                f"<span style='color:{qss_color(t.heat_text)};'>压力区段："
                f"{ep.get('start')} ~ {ep.get('end')}<br>"
                f"最低 {_fmt(ep.get('min_ratio'), 2)}%（{ep.get('min_date')}）"
                f" · {ep.get('days')} 个交易日</span>")
        return "<br>".join(lines)

    def _episode_at(self, date: str) -> dict | None:
        for ep in self._episodes:
            if str(ep.get("start") or "") <= date <= str(ep.get("end") or ""):
                return ep
        return None

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(to_qcolor(t.surface_alt))
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
        rows = self._rows()
        self._last_rows = rows
        plot = self._plot_rect()
        self._plot = plot
        if len(rows) < 2 or not any(r.get("ratio") is not None for r in rows):
            p.setFont(ui_font(12))
            p.setPen(QPen(to_qcolor(t.muted)))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter,
                       "暂无两融数据（点击「刷新两融数据」）")
            p.end()
            return
        dates = [x["date"] for x in rows]
        ratios = [x.get("ratio") for x in rows]
        valid = [v for v in ratios if v is not None]
        r_min = min(min(valid), 230.0)
        r_max = max(max(valid), 260.0)
        y_min = max(190.0, math.floor((r_min - 4.0) / 10.0) * 10.0)
        y_max = min(340.0, math.ceil((r_max + 4.0) / 10.0) * 10.0)
        n = len(rows)
        x_of = lambda i: plot.left() + (i / max(1, n - 1)) * plot.width()
        y_of = lambda v: plot.top() + (y_max - v) / max(1e-9, y_max - y_min) * plot.height()

        p.save()
        p.setClipRect(plot)
        # 4 档压力色带
        def band(lo: float, hi: float, token: str) -> None:
            a, b = max(y_min, lo), min(y_max, hi)
            if b <= a:
                return
            y1, y2 = y_of(b), y_of(a)
            p.fillRect(QRectF(plot.left(), y1, plot.width(), y2 - y1),
                       to_qcolor(token))
        band(260.0, y_max, t.positive_soft)
        band(240.0, 260.0, t.warning_soft)
        band(230.0, 240.0, t.heat_soft)
        band(y_min, 230.0, t.negative_soft)
        # 自动压力区段竖向浅阴影
        if self._episodes_on:
            ep_col = to_qcolor(t.heat)
            ep_col.setAlphaF(0.08)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ep_col)
            for ep in self._episodes:
                s, e = str(ep.get("start") or ""), str(ep.get("end") or "")
                if not s or not e or e < dates[0] or s > dates[-1]:
                    continue
                i0 = bisect.bisect_left(dates, s)
                i1 = bisect.bisect_right(dates, e) - 1
                if i0 < 0:
                    i0 = 0
                if i1 >= n:
                    i1 = n - 1
                if i1 < i0:
                    i1 = i0
                x0, x1 = x_of(i0), x_of(i1)
                p.drawRect(QRectF(x0, plot.top(), max(1.5, x1 - x0), plot.height()))
        # 网格（文字刻度在裁剪区外绘制，避免被 clip 裁掉）
        y_tick_labels: list[tuple[float, str]] = []
        step = 10.0
        while (y_max - y_min) / step > 7:
            step += 10.0
        v = y_min
        while v <= y_max + 1e-6:
            y = y_of(v)
            p.setPen(QPen(to_qcolor(t.border), 1, Qt.PenStyle.DashLine if abs(v - y_min) > 1e-6
                          else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            y_tick_labels.append((y, f"{v:.0f}%"))
            v += step
        # 阈值虚线
        for val, token, alpha in ((230.0, t.negative, 0.5), (240.0, t.heat_text, 0.55),
                                  (260.0, t.positive, 0.5)):
            if val <= y_min or val >= y_max:
                continue
            col = to_qcolor(token)
            col.setAlphaF(alpha)
            p.setPen(QPen(col, 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y_of(val)), QPointF(plot.right(), y_of(val)))
        # 比例曲线
        path = QPainterPath()
        pen_down = False
        for i, rv in enumerate(ratios):
            if rv is None:
                pen_down = False
                continue
            pt = QPointF(x_of(i), y_of(rv))
            if pen_down:
                path.lineTo(pt)
            else:
                path.moveTo(pt)
                pen_down = True
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(to_qcolor(t.accent), 2.0, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if not path.isEmpty():
            p.drawPath(path)
        # 中证全指叠加（右轴）
        bench_axis: list[tuple[float, str]] = []
        if self._bench_on and self.has_benchmark():
            ben = self._bench_map()
            sorted_b = sorted(ben.items())
            bptr = 0
            last_close = None
            bpts: list[tuple[int, float]] = []
            for i, d in enumerate(dates):
                while bptr < len(sorted_b) and sorted_b[bptr][0] <= d:
                    last_close = sorted_b[bptr][1]
                    bptr += 1
                if last_close is not None and d >= sorted_b[0][0]:
                    bpts.append((i, last_close))
            if len(bpts) >= 2:
                bmin = min(v for _i, v in bpts)
                bmax = max(v for _i, v in bpts)
                if bmax - bmin < 1e-6:
                    bmax += 1.0
                pad = (bmax - bmin) * 0.08
                bmin -= pad
                bmax += pad
                by_of = lambda v: plot.top() + (bmax - v) / max(1e-9, bmax - bmin) * plot.height()
                bpath = QPainterPath()
                for k, (i, v) in enumerate(bpts):
                    pt = QPointF(x_of(i), by_of(v))
                    if k == 0:
                        bpath.moveTo(pt)
                    else:
                        bpath.lineTo(pt)
                p.setPen(QPen(to_qcolor(t.positive), 1.6, Qt.PenStyle.SolidLine,
                              Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.drawPath(bpath)
                for j, v in enumerate((bmax, (bmax + bmin) / 2.0, bmin)):
                    yy = plot.top() + plot.height() * j / 2.0
                    txt = f"{v:,.0f}" if v >= 1000 else f"{v:.2f}"
                    bench_axis.append((yy, txt))
        p.restore()
        # 左轴刻度（裁剪区外）
        p.setFont(ui_font(9))
        fm = QFontMetrics(p.font())
        p.setPen(QPen(to_qcolor(t.faint)))
        for yy, txt in y_tick_labels:
            p.drawText(QPointF(plot.left() - 7.0 - fm.horizontalAdvance(txt), yy + 3.5), txt)
        # 右轴标签画在裁剪区外，避免被 plot clip 裁掉
        if bench_axis:
            p.setFont(ui_font(9))
            p.setPen(QPen(to_qcolor(t.positive)))
            for yy, txt in bench_axis:
                p.drawText(QPointF(plot.right() + 7.0, yy + 3.5), txt)

        # X 轴
        p.setFont(ui_font(9))
        fm = QFontMetrics(p.font())
        x_count = min(7, max(3, int(plot.width() / 150)))
        for k in range(x_count):
            i = int(round((n - 1) * k / max(1, x_count - 1)))
            x = x_of(i)
            p.setPen(QPen(to_qcolor(t.border_strong), 1))
            p.drawLine(QPointF(x, plot.bottom()), QPointF(x, plot.bottom() + 4.0))
            txt = dates[i][:7]
            p.setPen(QPen(to_qcolor(t.faint)))
            p.drawText(QPointF(x - fm.horizontalAdvance(txt) / 2.0,
                               self.height() - 11.0), txt)
        # 悬停十字线
        if 0 <= self._hover < n:
            x = x_of(self._hover)
            p.setPen(QPen(to_qcolor(t.border_strong), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        p.end()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        rows = self._rows()
        plot = self._plot
        if not rows or plot is None or len(rows) < 2:
            self._tip.setVisible(False)
            return
        pos = event.position()
        if not plot.contains(pos):
            self._hover = -1
            self._tip.setVisible(False)
            self.update()
            return
        ratio_x = (pos.x() - plot.left()) / max(1e-9, plot.width())
        idx = max(0, min(len(rows) - 1, int(round(ratio_x * (len(rows) - 1)))))
        self._hover = idx
        self._last_rows = rows
        html = self._tooltip_html(idx)
        self._tip_lbl.setText(html)
        self._tip.adjustSize()
        tw, th = self._tip.width(), self._tip.height()
        x = plot.left() + idx / max(1, len(rows) - 1) * plot.width() + 14.0
        if x + tw > self.width() - 4.0:
            x = x - tw - 28.0
        y = float(pos.y()) - th - 12.0
        if y < 4.0:
            y = float(pos.y()) + 16.0
        x = max(4.0, min(float(self.width() - tw - 4.0), x))
        y = max(4.0, min(float(self.height() - th - 4.0), y))
        self._tip.move(int(x), int(y))
        self._tip.setVisible(True)
        self._tip.raise_()
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = -1
        self._tip.setVisible(False)
        self.update()
        super().leaveEvent(event)


class RescueEpisodeTable(QWidget):
    """自动压力区段只读表：时间范围/最低比例/持续交易日/后20日全池净流入/成交额放大。"""

    _COLS = (
        ("时间范围", 1.40, "left"),
        ("最低担保比例", 0.95, "left"),
        ("持续交易日", 0.75, "right"),
        ("后 20 日全池净流入", 1.15, "right"),
        ("成交额放大", 0.75, "right"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfRescueTableWrap")
        self._episodes: list[dict] = []
        self._rows: list[dict] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QFrame()
        head.setObjectName("EtfRescueTableHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 8, 10, 8)
        hl.setSpacing(8)
        for text, stretch, align in self._COLS:
            lb = QLabel(text)
            lb.setObjectName("EtfRescueTh")
            lb.setAlignment(
                (Qt.AlignmentFlag.AlignRight if align == "right" else Qt.AlignmentFlag.AlignLeft)
                | Qt.AlignmentFlag.AlignVCenter)
            lb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            hl.addWidget(lb, int(stretch * 100))
        lay.addWidget(head)
        self._rows_host = QWidget()
        self._rows_lay = QVBoxLayout(self._rows_host)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(0)
        lay.addWidget(self._rows_host)
        self.lbl_empty = QLabel("暂无自动压力区段（两融数据不足或尚未刷新）")
        self.lbl_empty.setObjectName("EtfEmpty")
        self.lbl_empty.setVisible(False)
        lay.addWidget(self.lbl_empty)

    def row_count(self) -> int:
        return len(self._rows)

    def rows_data(self) -> list[dict]:
        return [dict(r) for r in self._rows]

    def set_data(self, episodes, pool_count: int = 0) -> None:
        self._episodes = [dict(e) for e in (episodes or []) if isinstance(e, dict)]
        self._rows = []
        self._clear()
        self.lbl_empty.setVisible(not self._episodes)
        for ep in self._episodes:
            row = self._build_row(ep)
            self._rows_lay.addWidget(row)
        self._rows_lay.addStretch(1)

    def _clear(self) -> None:
        while self._rows_lay.count():
            it = self._rows_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    @staticmethod
    def _cell(text: str, align: str = "left", object_name: str = "EtfRescueTd") -> QLabel:
        lb = QLabel(text)
        lb.setObjectName(object_name)
        lb.setAlignment(
            (Qt.AlignmentFlag.AlignRight if align == "right" else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignVCenter)
        lb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        return lb

    def _build_row(self, ep: dict) -> QWidget:
        t = theme_tokens()
        row = QFrame()
        row.setObjectName("EtfRescueRow")
        hl = QHBoxLayout(row)
        hl.setContentsMargins(10, 8, 10, 8)
        hl.setSpacing(8)
        self._rows.append(ep)
        # 1 时间范围（含最低点/进行中）
        w0 = QWidget()
        v0 = QVBoxLayout(w0)
        v0.setContentsMargins(0, 0, 0, 0)
        v0.setSpacing(1)
        range_txt = f"{ep.get('start') or '—'} ~ {ep.get('end') or '—'}"
        if ep.get("active"):
            range_txt += "（进行中）"
        r_lbl = QLabel(range_txt)
        r_lbl.setObjectName("EtfRescueTdStrong")
        v0.addWidget(r_lbl)
        sub_lbl = QLabel(f"最低点 {ep.get('min_date') or '—'}")
        sub_lbl.setObjectName("EtfRescueTdSub")
        v0.addWidget(sub_lbl)
        w0.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        hl.addWidget(w0, int(self._COLS[0][1] * 100))
        # 2 最低担保比例
        hl.addWidget(self._cell(f"{_fmt(ep.get('min_ratio'), 2)}%", "left", "EtfRescueTdStrong"),
                     int(self._COLS[1][1] * 100))
        # 3 持续交易日
        hl.addWidget(self._cell(f"{int(ep.get('days') or 0)} 天", "right"),
                     int(self._COLS[2][1] * 100))
        # 4 后 20 日净流入
        net = _num(ep.get("net_20d_yi"))
        net_txt = "—" if net is None else _fmt(net, 2, signed=True, comma=True) + " 亿"
        net_lbl = self._cell(net_txt, "right", "EtfRescueTdStrong" if net is not None else "EtfRescueTd")
        if net is not None:
            col = t.positive if net >= 0 else t.negative
            net_lbl.setStyleSheet(f"color:{qss_color(col)};")
        hl.addWidget(net_lbl, int(self._COLS[3][1] * 100))
        # 5 成交额放大
        amtx = _num(ep.get("amount_x"))
        hl.addWidget(self._cell("—" if amtx is None else f"{amtx:.2f}×", "right"),
                     int(self._COLS[4][1] * 100))
        return row


class RescueNoteDialog(QDialog):
    """添加/编辑公开事件注记（本地可选）。"""

    def __init__(self, parent=None, note: dict | None = None,
                 default_date: str = ""):
        super().__init__(parent)
        self.setObjectName("EtfRescueNoteDialog")
        self.setWindowTitle("编辑注记" if note else "添加注记")
        self.setModal(True)
        self.resize(380, 270)
        self._result: dict = {}
        form = QFormLayout()
        form.setContentsMargins(14, 12, 14, 10)
        form.setSpacing(8)
        self.edit_date = QDateEdit()
        self.edit_date.setObjectName("EtfRescueInput")
        self.edit_date.setCalendarPopup(True)
        self.edit_date.setDisplayFormat("yyyy-MM-dd")
        d = str((note or {}).get("date") or default_date or "")[:10]
        qd = QDate.fromString(d, "yyyy-MM-dd")
        self.edit_date.setDate(qd if qd.isValid() else QDate.currentDate())
        form.addRow("日期", self.edit_date)
        self.edit_title = QLineEdit(str((note or {}).get("title") or ""))
        self.edit_title.setObjectName("EtfRescueInput")
        self.edit_title.setMaxLength(120)
        self.edit_title.setPlaceholderText("如：汇金公告买入 ETF")
        form.addRow("标题", self.edit_title)
        self.edit_source = QLineEdit(str((note or {}).get("source") or ""))
        self.edit_source.setObjectName("EtfRescueInput")
        self.edit_source.setMaxLength(120)
        self.edit_source.setPlaceholderText("如：公开公告 / 个人记录")
        form.addRow("来源", self.edit_source)
        self.edit_note = QLineEdit(str((note or {}).get("note") or ""))
        self.edit_note.setObjectName("EtfRescueInput")
        self.edit_note.setMaxLength(500)
        self.edit_note.setPlaceholderText("可选备注")
        form.addRow("备注", self.edit_note)
        self.lbl_error = QLabel("")
        self.lbl_error.setObjectName("EtfRescueNoteError")
        self.lbl_error.setVisible(False)
        form.addRow("", self.lbl_error)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("EtfGhostBtn")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        btns.addWidget(self.btn_cancel)
        self.btn_ok = QPushButton("保存")
        self.btn_ok.setObjectName("EtfPrimaryBtn")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self._on_accept)
        btns.addWidget(self.btn_ok)
        form.addRow("", btns)
        self.setLayout(form)

    def _on_accept(self) -> None:
        title = self.edit_title.text().strip()
        if not title:
            self.lbl_error.setText("请填写标题")
            self.lbl_error.setVisible(True)
            self.edit_title.setFocus()
            return
        qd = self.edit_date.date()
        date_txt = qd.toString("yyyy-MM-dd")
        self.lbl_error.setVisible(False)
        self._result = {
            "date": date_txt,
            "title": title,
            "source": self.edit_source.text().strip(),
            "note": self.edit_note.text().strip(),
        }
        self.accept()

    def values(self) -> dict:
        return dict(self._result)


class RescueNotesPanel(QFrame):
    """可选本地公开事件注记面板（与自动压力区段完全独立）。"""

    notesChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfRescueNotePanel")
        self._notes: list[dict] = []
        self._default_date = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 9, 14, 10)
        lay.setSpacing(5)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("公开事件注记（可选，本地维护）")
        title.setObjectName("EtfRescueNotesTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.btn_add = QPushButton("添加注记")
        self.btn_edit = QPushButton("编辑")
        self.btn_delete = QPushButton("删除")
        for b in (self.btn_add, self.btn_edit, self.btn_delete):
            b.setObjectName("EtfLinkBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            head.addWidget(b)
        self.btn_edit.setEnabled(False)
        self.btn_delete.setEnabled(False)
        self.btn_add.clicked.connect(self._on_add)
        self.btn_edit.clicked.connect(self._on_edit)
        self.btn_delete.clicked.connect(self._on_delete)
        lay.addLayout(head)
        self.lbl_error = QLabel("")
        self.lbl_error.setObjectName("EtfRescueNoteError")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setVisible(False)
        lay.addWidget(self.lbl_error)
        self.lbl_empty = QLabel(
            "暂无本地注记；可自行记录公开事件（如汇金买入 ETF），"
            "系统自动压力区段不依赖注记完整性。")
        self.lbl_empty.setObjectName("EtfNote")
        self.lbl_empty.setWordWrap(True)
        lay.addWidget(self.lbl_empty)
        self.list = QListWidget()
        self.list.setObjectName("EtfRescueNoteList")
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.setMinimumHeight(30)
        self.list.setMaximumHeight(112)
        self.list.setVisible(False)
        self.list.itemSelectionChanged.connect(self._update_buttons)
        self.list.itemDoubleClicked.connect(lambda _item: self._on_edit())
        lay.addWidget(self.list)

    def notes(self) -> list[dict]:
        return [dict(n) for n in self._notes]

    def selected_note(self) -> dict | None:
        row = self.list.currentRow()
        if row < 0 or row >= len(self._notes):
            return None
        return self._notes[row]

    def set_notes(self, notes, error: str = "", default_date: str = "") -> None:
        self._notes = [dict(n) for n in (notes or []) if isinstance(n, dict)]
        self._default_date = str(default_date or "")[:10]
        self.lbl_error.setVisible(bool(error))
        self.lbl_error.setText(str(error or ""))
        self.list.blockSignals(True)
        self.list.clear()
        for note in self._notes:
            txt = f"{note.get('date', '')} · {note.get('title', '')}"
            src = str(note.get("source") or "").strip()
            if src:
                txt += f" · {src}"
            item = QListWidgetItem(txt)
            item.setData(Qt.ItemDataRole.UserRole, note.get("id"))
            tip = note.get("note") or ""
            item.setToolTip(tip if tip else txt)
            self.list.addItem(item)
        self.list.blockSignals(False)
        has = bool(self._notes)
        self.list.setVisible(has)
        self.lbl_empty.setVisible(not has)
        if has:
            self.list.setCurrentRow(0)
        self._update_buttons()

    def _update_buttons(self) -> None:
        has_sel = self.selected_note() is not None
        self.btn_edit.setEnabled(has_sel)
        self.btn_delete.setEnabled(has_sel)

    def _on_add(self) -> None:
        dlg = RescueNoteDialog(self, default_date=self._default_date)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        res = notes_store.add_note(
            vals.get("date"), vals.get("title"),
            vals.get("note", ""), vals.get("source", ""))
        if res is None:
            self.lbl_error.setText("保存失败：请检查日期/标题后重试")
            self.lbl_error.setVisible(True)
            return
        self.notesChanged.emit()

    def _on_edit(self) -> None:
        note = self.selected_note()
        if not note:
            return
        dlg = RescueNoteDialog(self, note=note)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        res = notes_store.update_note(
            str(note.get("id") or ""), **vals)
        if res is None:
            self.lbl_error.setText("保存失败：注记可能已被删除或输入不合法")
            self.lbl_error.setVisible(True)
            return
        self.notesChanged.emit()

    def _on_delete(self) -> None:
        note = self.selected_note()
        if not note:
            return
        ok = notes_store.delete_note(str(note.get("id") or ""))
        if not ok:
            self.lbl_error.setText("删除失败：注记不存在或文件不可写")
            self.lbl_error.setVisible(True)
            return
        self.notesChanged.emit()
