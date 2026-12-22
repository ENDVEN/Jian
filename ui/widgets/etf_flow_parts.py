"""宽基 ETF 份额专题 · 视觉组件与 token 化 QSS（★2.30 / ETF-FLOW-TOPIC + THEME-DARK T0）。

- 所有颜色从 `ui.theme.theme_tokens()` 取；浅/深 token 均已定义；
- 信号仪表：外置标题由页面放；环内只放分数 + `/100`，避免与圆弧重叠；
- 排行榜：满宽圆角条 + 对齐数值列；暖橙 = 放量热区（与红=跌语义分离）；
- 样式稿见 `design/2.30-etf-flow-ui/`。
"""
from __future__ import annotations

import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy,
                             QVBoxLayout, QWidget)

from ui.theme import ThemeTokens, theme_tokens
from ui.widgets.styles import ui_font

__all__ = [
    "build_etf_flow_qss", "qss_color", "to_qcolor", "tone_color",
    "SignalGauge", "MiniBar", "MetricCard", "CompCard", "RankList",
    "DualTrackCard", "ElidedLabel", "make_chip",
]

_RGBA_RE = re.compile(r"^rgba\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*\)$")


def _parse_rgba(value: str):
    m = _RGBA_RE.match(str(value or "").strip())
    if not m:
        return None
    r, g, b = (int(round(float(m.group(i)))) for i in (1, 2, 3))
    a = float(m.group(4))
    if a <= 1.0:
        a = a * 255.0
    return r, g, b, max(0, min(255, int(round(a))))


def qss_color(value: str) -> str:
    """把 token 值转成 Qt QSS 可解析颜色（rgba 小数 alpha → 0–255 整数）。"""
    s = str(value or "").strip()
    parsed = _parse_rgba(s)
    if parsed:
        r, g, b, a = parsed
        return f"rgba({r},{g},{b},{a})"
    return s


def to_qcolor(value: str, fallback: str = "#000000") -> QColor:
    s = str(value or "").strip()
    parsed = _parse_rgba(s)
    if parsed:
        return QColor(*parsed)
    c = QColor(s)
    return c if c.isValid() else QColor(fallback)


def tone_color(tone: str, tokens: ThemeTokens | None = None) -> str:
    t = tokens or theme_tokens()
    return {
        "idle": t.tone_idle,
        "quiet": t.tone_quiet,
        "mild": t.tone_mild,
        "strong": t.tone_strong,
        "very_strong": t.tone_very,
        # 七态语义色（松烟·墨青；v3/v4 共用）
        "entry": t.positive,            # v2 兼容
        "exit": t.negative,             # v2 兼容
        "entry_strong": t.positive,     # 明确进场：松绿
        "exit_strong": t.negative,      # 明确离场：朱砂
        "entry_watch": t.watch_entry,   # 疑似进场：青瓷
        "exit_watch": t.watch_exit,     # 疑似离场：灰玫
        "turnover": t.turnover,         # 腾挪/做T：鸢尾
        "normal": t.normal_flow,        # 常规申赎：石板灰
        "neutral": t.muted,
    }.get(str(tone or "idle"), t.tone_idle)


def build_etf_flow_qss(tokens: ThemeTokens | None = None) -> str:
    t = tokens or theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    return f"""
QWidget#EtfFlowPage {{ background: {c['bg']}; }}
QFrame#EtfCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QFrame#EtfHero {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 14px; }}
QFrame#EtfComp {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 9px; }}
QFrame#EtfSourceCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; }}
QFrame#EtfCallout {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QFrame#EtfTrack {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 10px; }}
QLabel#EtfTrackKick {{ font-size: 11px; font-weight: 700; color: {c['muted']}; }}
QLabel#EtfTrackBadge {{ font-size: 10px; font-weight: 700; border-radius: 7px; padding: 1px 6px;
    background: {c['surface']}; border: 1px solid {c['border']}; color: {c['muted']}; }}
QLabel#EtfTrackDate {{ font-size: 10.5px; font-weight: 700; color: {c['faint']}; }}
QLabel#EtfTrackValue {{ font-size: 25px; font-weight: 800; color: {c['text']}; }}
QLabel#EtfTrackUnit {{ font-size: 12px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfTrackSub {{ font-size: 11px; color: {c['faint']}; }}
QLabel#EtfTrackLine {{ font-size: 11.5px; color: {c['text_secondary']}; }}
QFrame#EtfCrossStrip {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 9px; }}
QLabel#EtfCrossTitle {{ font-size: 12.5px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCrossDesc {{ font-size: 12px; color: {c['text_secondary']}; }}
QFrame#EtfRankRow {{ background: transparent; border: none; border-bottom: 1px solid {c['border']}; }}
QFrame#EtfRankRow:hover {{ background: {c['row_hover']}; }}
QLabel#EtfTitle {{ font-size: 22px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfSub {{ font-size: 12px; color: {c['muted']}; }}
QLabel#EtfCardTitle {{ font-size: 13.5px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCardMeta {{ font-size: 11px; color: {c['faint']}; }}
QLabel#EtfChip {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 10px;
    padding: 3px 9px; font-size: 11px; color: {c['text_secondary']}; }}
QLabel#EtfChipBlue {{ background: {c['accent_soft']}; border: 1px solid {c['accent_border']}; border-radius: 10px;
    padding: 3px 9px; font-size: 11px; color: {c['accent']}; font-weight: 600; }}
QLabel#EtfChipWarn {{ background: {c['warning_soft']}; border: 1px solid {c['warning_border']}; border-radius: 10px;
    padding: 3px 9px; font-size: 11px; color: {c['warning']}; font-weight: 600; }}
QLabel#EtfChipSpec {{ background: {c['warning_soft']}; border: 1px solid {c['warning_border']}; border-radius: 10px;
    padding: 3px 9px; font-size: 11px; color: {c['warning']}; font-weight: 600; }}
QLabel#EtfMetricLabel {{ font-size: 11.5px; color: {c['muted']}; font-weight: 600; }}
QLabel#EtfMetricHint {{ font-size: 10.5px; color: {c['faint']}; }}
QLabel#EtfMetricValue {{ font-size: 25px; font-weight: 750; color: {c['text']}; }}
QLabel#EtfMetricUnit {{ font-size: 12px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfMetricFoot {{ font-size: 11px; color: {c['faint']}; }}
QLabel#EtfVerdict {{ font-size: 24px; font-weight: 750; color: {c['tone_mild']}; }}
QLabel#EtfDesc {{ font-size: 13px; color: {c['text_secondary']}; }}
QLabel#EtfNote {{ font-size: 11px; color: {c['faint']}; }}
QLabel#EtfEmpty {{ font-size: 12px; color: {c['muted']}; padding: 18px; }}
QLabel#EtfGaugeLabel {{ font-size: 11px; color: {c['muted']}; font-weight: 600; }}
QLabel#EtfGaugeFoot {{ font-size: 10.5px; color: {c['faint']}; }}
QLabel#EtfStateChip {{ font-size: 10.5px; font-weight: 600; border-radius: 9px; padding: 2px 7px; }}
QLabel#EtfCompName {{ font-size: 11px; color: {c['muted']}; font-weight: 600; }}
QLabel#EtfCompVal {{ font-size: 14px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCompSub {{ font-size: 10px; color: {c['faint']}; }}
QLabel#EtfRankNo {{ font-size: 10.5px; color: {c['faint']}; }}
QLabel#EtfRankName {{ font-size: 12px; font-weight: 600; color: {c['text']}; }}
QLabel#EtfRankCode {{ font-size: 10px; color: {c['faint']}; }}
QLabel#EtfRankVal {{ font-size: 13px; font-weight: 750; }}
QLabel#EtfRankLegend {{ font-size: 10.5px; color: {c['faint']}; }}
QLabel#EtfCapChip {{ background: {c['warning_soft']}; border: 1px solid {c['warning_border']}; border-radius: 6px;
    padding: 2px 7px; font-size: 10.5px; font-weight: 600; color: {c['warning']}; }}
QPushButton#EtfPrimaryBtn {{ background: {c['accent']}; color: {c['on_accent']}; border: 1px solid {c['accent']};
    border-radius: 8px; padding: 7px 12px; font-size: 12.5px; font-weight: 600; }}
QPushButton#EtfPrimaryBtn:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; }}
QPushButton#EtfPrimaryBtn:disabled {{ background: {c['border_strong']}; border-color: {c['border_strong']}; }}
QPushButton#EtfGhostBtn {{ background: {c['surface']}; color: {c['text_secondary']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 7px 12px; font-size: 12.5px; font-weight: 600; }}
QPushButton#EtfGhostBtn:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#EtfGhostBtn:checked {{ background: {c['accent_soft']}; border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#EtfGhostBtn:disabled {{ color: {c['faint']}; border-color: {c['border']}; }}
QLabel#EtfCostSnap {{ font-size: 12px; color: {c['muted']}; }}
QCheckBox#EtfCostToggle {{ color: {c['muted']}; font-size: 11.5px; spacing: 4px; }}
QCheckBox#EtfCostToggle::indicator {{ width: 13px; height: 13px; border: 1px solid {c['border_strong']};
    border-radius: 3px; background: {c['surface']}; }}
QCheckBox#EtfCostToggle::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}
QCheckBox#EtfCostToggle:disabled {{ color: {c['faint']}; }}
QLabel#IdxLegendText {{ font-size: 11px; color: {c['faint']}; }}
QPushButton#EtfLinkBtn {{ border: 0; background: transparent; color: {c['accent']}; font-size: 12px;
    font-weight: 600; padding: 4px 2px; }}
QPushButton#EtfLinkBtn:hover {{ text-decoration: underline; }}
QPushButton#EtfSegBtn {{ background: transparent; color: {c['muted']}; border: 0; border-radius: 6px;
    padding: 4px 9px; font-size: 11.5px; }}
QPushButton#EtfSegBtn:hover {{ color: {c['text']}; }}
QPushButton#EtfSegBtn:checked {{ background: {c['surface']}; color: {c['accent']}; font-weight: 700; }}
QFrame#EtfSegWrap {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 8px; }}
QLineEdit#EtfSearch {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 8px;
    padding: 5px 9px; color: {c['text']}; font-size: 12px; selection-background-color: {c['accent_soft']}; }}
QLineEdit#EtfSearch:focus {{ border-color: {c['accent_border']}; }}
QTabWidget#EtfTabs::pane {{ border: none; background: transparent; top: -1px; }}
QTabWidget#EtfTabs QTabBar {{ background: transparent; }}
QTabWidget#EtfTabs QTabBar::tab {{ background: transparent; color: {c['muted']}; font-size: 13px;
    font-weight: 600; padding: 10px 14px 11px; border: none; border-bottom: 2px solid transparent; }}
QTabWidget#EtfTabs QTabBar::tab:hover {{ color: {c['text']}; }}
QTabWidget#EtfTabs QTabBar::tab:selected {{ color: {c['accent']}; border-bottom: 2px solid {c['accent']}; }}
QTableView#EtfTable {{ background: transparent; border: none; outline: 0; gridline-color: transparent; }}
QTableView#EtfTable::item {{ border: none; }}
QTableView#EtfTable QHeaderView {{ background: {c['table_head']}; }}
QHeaderView::section {{ background: {c['table_head']}; border: none; border-bottom: 1px solid {c['border']};
    padding: 7px 10px; color: {c['muted']}; font-weight: 600; font-size: 11px; }}
QTableCornerButton::section {{ background: {c['table_head']}; border: none; }}
QScrollArea#EtfScroll {{ background: transparent; border: none; }}
QWidget#EtfScrollBody {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border_strong']}; border-radius: 4px; min-height: 28px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['border_strong']}; border-radius: 4px; min-width: 28px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
/* ---- M2 资金结构 / 资金走势 ---- */
QFrame#EtfM2Card {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-top: 3px solid {c['border']}; border-radius: 14px; }}
QFrame#EtfM2Card[tone="accent"] {{ border-top-color: {c['accent']}; }}
QFrame#EtfM2Card[tone="positive"] {{ border-top-color: {c['positive']}; }}
QFrame#EtfM2Card[tone="negative"] {{ border-top-color: {c['negative']}; }}
QLabel#EtfM2Label {{ font-size: 12px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfM2Value {{ font-size: 28px; font-weight: 800; color: {c['text']}; }}
QLabel#EtfM2Unit {{ font-size: 13px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfM2Arrow {{ font-size: 14px; font-weight: 800; }}
QLabel#EtfM2Foot {{ font-size: 11.5px; color: {c['faint']}; }}
QLabel#EtfM2Pill {{ font-size: 14px; font-weight: 800; }}
QFrame#EtfLegendItem {{ background: transparent; border: none; }}
QLabel#EtfLegendName {{ font-size: 12px; font-weight: 600; color: {c['text_secondary']}; }}
QLabel#EtfLegendValue {{ font-size: 12px; font-weight: 800; }}
QLabel#EtfM2Readout {{ font-size: 12px; color: {c['text_secondary']}; }}
QTableWidget#EtfM2Table {{ background: {c['surface']}; border: none; gridline-color: transparent; outline: 0; }}
QTableWidget#EtfM2Table::item {{ border-bottom: 1px solid {c['border']}; padding: 0 8px;
    color: {c['text_secondary']}; }}
QTableWidget#EtfM2Table QHeaderView::section {{ background: {c['table_head']}; border: none;
    border-bottom: 2px solid {c['border']}; padding: 8px 8px; color: {c['muted']};
    font-weight: 700; font-size: 11.5px; }}
QLabel#EtfM2Date {{ font-size: 12.5px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfM2LatestTag {{ background: {c['accent_soft']}; border: 1px solid {c['accent_border']};
    color: {c['accent']}; border-radius: 4px; padding: 1px 5px; font-size: 10px; font-weight: 700; }}
QLabel#EtfM2Amount {{ font-size: 12.5px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfM2NetVal {{ font-size: 13.5px; font-weight: 800; }}
QLabel#EtfM2NetArrow {{ font-size: 10px; font-weight: 700; }}
QLabel#EtfM2Ratio {{ font-size: 13px; font-weight: 800; }}
/* ---- 成本跟踪（2.53） ---- */
QFrame#EtfCostKpi {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-top: 3px solid {c['border']}; border-radius: 12px; }}
QFrame#EtfCostKpi[tone="accent"] {{ border-top-color: {c['accent']}; }}
QFrame#EtfCostKpi[tone="positive"] {{ border-top-color: {c['positive']}; }}
QFrame#EtfCostKpi[tone="negative"] {{ border-top-color: {c['negative']}; }}
QFrame#EtfCostKpi[tone="neutral"] {{ border-top-color: {c['border']}; }}
QLabel#EtfCostKpiLabel {{ font-size: 11.5px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfCostKpiHint {{ font-size: 10.5px; color: {c['faint']}; }}
QLabel#EtfCostKpiValue {{ font-size: 27px; font-weight: 800; color: {c['text']}; }}
QLabel#EtfCostKpiUnit {{ font-size: 12px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfCostKpiFoot {{ font-size: 11px; color: {c['faint']}; }}
QFrame#EtfCostCell {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 8px; }}
QLabel#EtfCostCellTag {{ font-size: 10px; font-weight: 700; color: {c['accent']};
    background: {c['accent_soft']}; border-radius: 4px; padding: 1px 4px; }}
QLabel#EtfCostCellValue {{ font-size: 19px; font-weight: 800; color: {c['text']}; }}
QLabel#EtfCostCellSub {{ font-size: 10px; color: {c['faint']}; }}
QLabel#EtfCostTag {{ font-size: 10px; font-weight: 700; border-radius: 8px; padding: 1px 6px;
    background: {c['surface_alt']}; border: 1px solid {c['border']}; color: {c['muted']}; }}
QFrame#EtfCostRoundCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#EtfCostRoundKicker {{ font-size: 10.5px; font-weight: 700; color: {c['faint']}; }}
QPushButton#EtfCostRoundBtn {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 5px 10px; color: {c['text']}; font-size: 12.5px; font-weight: 700; }}
QPushButton#EtfCostRoundBtn:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#EtfCostArrowBtn {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 7px; padding: 4px 8px; color: {c['muted']}; font-size: 15px; font-weight: 700; }}
QPushButton#EtfCostArrowBtn:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QLabel#EtfCostRoundStatus {{ font-size: 10.5px; font-weight: 700; border-radius: 5px; padding: 2px 6px; }}
QLabel#EtfCostRoundDate {{ font-size: 11.5px; font-weight: 600; color: {c['muted']}; }}
QFrame#EtfCostTableHead {{ background: {c['table_head']}; border-bottom: 1px solid {c['border']}; }}
QLabel#EtfCostTh {{ font-size: 11px; font-weight: 700; color: {c['faint']}; }}
QFrame#EtfCostRow {{ background: transparent; border-bottom: 1px solid {c['border']}; }}
QFrame#EtfCostRow:hover {{ background: {c['row_hover']}; }}
QLabel#EtfCostTd {{ font-size: 12px; color: {c['text_secondary']}; }}
QLabel#EtfCostTdStrong {{ font-size: 12.5px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCostGroupName {{ font-size: 13px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCostMemberChip {{ font-size: 10px; font-weight: 700; border-radius: 4px; padding: 1px 5px;
    background: {c['surface_alt']}; border: 1px solid {c['border']}; color: {c['muted']}; }}
QLabel#EtfCostMemberChip[full="1"] {{ background: {c['positive_soft']}; border-color: {c['positive_border']};
    color: {c['positive']}; }}
QLabel#EtfCostReadonlyNote {{ font-size: 10px; color: {c['faint']}; }}
QPushButton#EtfCostExpandBtn {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 6px; padding: 0; color: {c['muted']}; font-size: 11px; }}
QPushButton#EtfCostExpandBtn:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QLabel#EtfCostCostLine {{ font-size: 12px; font-weight: 600; color: {c['text_secondary']}; }}
QLabel#EtfCostCostSub {{ font-size: 10.5px; color: {c['faint']}; }}
QLabel#EtfCostConfScore {{ font-size: 12.5px; font-weight: 800; color: {c['text']}; }}
QFrame#EtfCostMemberPanel {{ background: {c['surface_alt']}; border-top: 1px solid {c['border']};
    border-bottom: 1px solid {c['border']}; }}
QLabel#EtfCostMemberTitle {{ font-size: 12px; font-weight: 700; color: {c['text_secondary']}; }}
QLabel#EtfCostMemberNote {{ font-size: 10.5px; color: {c['faint']}; }}
QFrame#EtfCostMemberTableWrap {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px; }}
QFrame#EtfCostMemberHead {{ background: {c['table_head']}; border-bottom: 1px solid {c['border']};
    border-top-left-radius: 8px; border-top-right-radius: 8px; }}
QLabel#EtfCostMemberHeadTd {{ font-size: 10.5px; font-weight: 700; color: {c['faint']}; }}
QFrame#EtfCostMemberRow {{ background: transparent; border-bottom: 1px solid {c['border']}; }}
QFrame#EtfCostMemberRow:hover {{ background: {c['row_hover']}; }}
QLabel#EtfCostMemberName {{ font-size: 12px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCostMemberCode {{ font-size: 10px; font-weight: 700; color: {c['muted']}; background: {c['surface_alt']};
    border: 1px solid {c['border']}; border-radius: 4px; padding: 1px 5px; }}
QLabel#EtfCostMemberTd {{ font-size: 11.5px; color: {c['text_secondary']}; }}
QLabel#EtfCostMemberTdStrong {{ font-size: 12px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCostMemberRange {{ font-size: 10.5px; color: {c['muted']}; }}
QTableWidget#EtfCostMemberTable {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 8px; gridline-color: transparent; outline: 0; }}
QLabel#EtfCostBehaviorTitle {{ font-size: 13.5px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfCostBehaviorSub {{ font-size: 11px; color: {c['muted']}; }}
QLabel#EtfCostStatLabel {{ font-size: 10.5px; font-weight: 600; color: {c['faint']}; }}
QLabel#EtfCostStatVal {{ font-size: 20px; font-weight: 800; color: {c['text']}; }}
QLabel#EtfCostObsText {{ font-size: 12px; color: {c['text_secondary']}; }}
QLabel#EtfCostDisclaimer {{ font-size: 10.5px; color: {c['faint']}; }}
/* ---- 救市监测（2.57） ---- */
QLabel#EtfRescueKicker {{ font-size: 11px; font-weight: 700; color: {c['faint']}; }}
QLabel#EtfRescueHeroRatio {{ font-size: 38px; font-weight: 800; color: {c['text']}; }}
QLabel#EtfRescueHeroUnit {{ font-size: 17px; font-weight: 700; color: {c['muted']}; }}
QLabel#EtfRescueDelta {{ font-size: 12px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfRescueStatLabel {{ font-size: 10.5px; font-weight: 650; color: {c['faint']}; }}
QLabel#EtfRescueStatValue {{ font-size: 17px; font-weight: 750; color: {c['text']}; }}
QLabel#EtfRescueStatUnit {{ font-size: 11px; font-weight: 600; color: {c['muted']}; }}
QLabel#EtfRescueStatFoot {{ font-size: 10.5px; color: {c['muted']}; }}
QLabel#EtfRescueSnap {{ font-size: 12px; color: {c['muted']}; }}
QFrame#EtfRescueTableWrap {{ background: transparent; border: none; }}
QFrame#EtfRescueTableHead {{ background: {c['table_head']}; border-top: 1px solid {c['border']};
    border-bottom: 1px solid {c['border']}; }}
QLabel#EtfRescueTh {{ font-size: 11px; font-weight: 650; color: {c['muted']}; }}
QFrame#EtfRescueRow {{ background: transparent; border-bottom: 1px solid {c['border']}; }}
QFrame#EtfRescueRow:hover {{ background: {c['row_hover']}; }}
QLabel#EtfRescueTd {{ font-size: 12px; color: {c['text_secondary']}; }}
QLabel#EtfRescueTdStrong {{ font-size: 12.5px; font-weight: 700; color: {c['text']}; }}
QLabel#EtfRescueTdSub {{ font-size: 10.5px; color: {c['faint']}; }}
QFrame#EtfRescueNotePanel {{ background: {c['surface_alt']}; border: 1px solid {c['border']};
    border-radius: 9px; }}
QLabel#EtfRescueNotesTitle {{ font-size: 11.5px; font-weight: 700; color: {c['text_secondary']}; }}
QLabel#EtfRescueNoteError {{ font-size: 11px; color: {c['negative']}; }}
QListWidget#EtfRescueNoteList {{ background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 7px; outline: 0; padding: 2px; }}
QListWidget#EtfRescueNoteList::item {{ padding: 4px 6px; color: {c['text_secondary']}; font-size: 11.5px;
    border-radius: 5px; }}
QListWidget#EtfRescueNoteList::item:hover {{ background: {c['row_hover']}; }}
QListWidget#EtfRescueNoteList::item:selected {{ background: {c['accent_soft']}; color: {c['accent']}; }}
QFrame#EtfRescueTip {{ background: {c['surface']}; border: 1px solid {c['border_strong']};
    border-radius: 9px; }}
QLabel#EtfRescueTipText {{ font-size: 11.5px; color: {c['text_secondary']}; background: transparent; }}
QDialog#EtfRescueNoteDialog {{ background: {c['surface']}; }}
QLineEdit#EtfRescueInput, QDateEdit#EtfRescueInput {{ background: {c['surface']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 7px; padding: 5px 8px; font-size: 12px; }}
QLineEdit#EtfRescueInput:focus, QDateEdit#EtfRescueInput:focus {{ border-color: {c['accent_border']}; }}
"""


class ElidedLabel(QLabel):
    """自动省略号标签（榜单名称用；完整文本放 tooltip）。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full_text = ""
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = str(text or "")
        self.setToolTip(self._full_text)
        super().setText(self._full_text)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        fm = QFontMetrics(self.font())
        txt = fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, max(1, self.width()))
        p.setPen(self.palette().color(self.foregroundRole()))
        p.setFont(self.font())
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), txt)
        p.end()


class MiniBar(QWidget):
    """圆角条：指标卡/榜单用；颜色由 token 传入，无硬编码。"""

    def __init__(self, width: int | None = None, height: int = 8, parent=None):
        super().__init__(parent)
        self._ratio = 0.0
        self._color = QColor(theme_tokens().accent)
        self.setFixedHeight(int(height))
        if width is not None:
            self.setFixedWidth(int(width))
        else:
            self.setMinimumWidth(60)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, ratio: float, color: str | None = None) -> None:
        self._ratio = max(0.0, min(1.0, float(ratio or 0.0)))
        if color:
            self._color = to_qcolor(color, theme_tokens().accent)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        rad = r.height() / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(to_qcolor(t.track))
        p.drawRoundedRect(r, rad, rad)
        if self._ratio > 0:
            w = max(4, int(round(r.width() * self._ratio)))
            grad = QLinearGradient(0, 0, w, 0)
            base = QColor(self._color)
            grad.setColorAt(0.0, base)
            grad.setColorAt(1.0, base.lighter(112) if t.name == "light" else base.darker(108))
            p.setBrush(grad)
            p.drawRoundedRect(0, 0, min(w, r.width()), r.height(), rad, rad)
        p.end()


class SignalGauge(QWidget):
    """0–100 圆环仪表：环内仅分数 + `/100`；标题在页面外置，绝不压圆弧。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._score: float | None = None
        self._tone = "idle"
        self.setFixedSize(136, 136)

    def set_data(self, score, tone: str = "idle") -> None:
        try:
            self._score = None if score is None else float(score)
        except (TypeError, ValueError):
            self._score = None
        self._tone = tone or "idle"
        self.update()

    def _text_rects(self):
        """分数与 `/100` 的明确布局矩形（上下排列，按字体度量留间距，不重叠）。"""
        from PyQt6.QtCore import QRectF
        score_font = ui_font(34, bold=True)
        sub_font = ui_font(11)
        fm_s = QFontMetrics(score_font)
        fm_sub = QFontMetrics(sub_font)
        gap = 2.0
        score_h = float(fm_s.height())
        sub_h = float(fm_sub.height())
        total = score_h + gap + sub_h
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        top = cy - total / 2.0 - 1.0
        w = self.width() - 16.0
        score_rect = QRectF(8.0, top, w, score_h)
        sub_rect = QRectF(8.0, top + score_h + gap, w, sub_h)
        return score_rect, sub_rect

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(10, 10, -10, -10)
        # 270° 弧（底部留 90° 缺口）
        pen = QPen(to_qcolor(t.track), 10)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, int(225 * 16), int(-270 * 16))
        color_hex = tone_color(self._tone, t)
        if self._score is not None:
            frac = max(0.0, min(1.0, self._score / 100.0))
            pen = QPen(to_qcolor(color_hex), 10)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, int(225 * 16), int(-270 * 16 * frac))
        # 环内仅分数 + /100（按字体度量上下排布；不画标签）
        score_color = to_qcolor(color_hex if self._score is not None else t.muted)
        score_rect, sub_rect = self._text_rects()
        val = "—" if self._score is None else str(int(round(self._score)))
        p.setFont(ui_font(34, bold=True))
        p.setPen(QPen(score_color))
        p.drawText(score_rect, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), val)
        p.setFont(ui_font(11))
        p.setPen(QPen(to_qcolor(t.faint)))
        p.drawText(sub_rect, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), "/ 100")
        p.end()


class MetricCard(QFrame):
    def __init__(self, title: str, hint: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 11)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(4)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("EtfMetricLabel")
        top.addWidget(self.lbl_title)
        top.addStretch(1)
        self.lbl_hint = QLabel(hint)
        self.lbl_hint.setObjectName("EtfMetricHint")
        top.addWidget(self.lbl_hint)
        lay.addLayout(top)
        vrow = QHBoxLayout()
        vrow.setSpacing(4)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfMetricValue")
        vrow.addWidget(self.lbl_value, 0, Qt.AlignmentFlag.AlignBaseline)
        self.lbl_unit = QLabel("")
        self.lbl_unit.setObjectName("EtfMetricUnit")
        vrow.addWidget(self.lbl_unit, 0, Qt.AlignmentFlag.AlignBaseline)
        vrow.addStretch(1)
        lay.addLayout(vrow)
        self.lbl_foot = QLabel("—")
        self.lbl_foot.setObjectName("EtfMetricFoot")
        lay.addWidget(self.lbl_foot)
        self.bar = MiniBar(height=5)
        lay.addWidget(self.bar)

    def set_data(self, value_text: str, unit: str = "", foot_text: str = "—",
                 bar_ratio: float | None = None, color: str | None = None,
                 tone: str | None = None) -> None:
        t = theme_tokens()
        self.lbl_value.setText(value_text)
        self.lbl_unit.setText(unit)
        self.lbl_foot.setText(foot_text)
        tone_color_map = {"pos": t.positive, "neg": t.negative, "muted": t.muted}
        vcolor = tone_color_map.get(tone or "", t.text)
        self.lbl_value.setStyleSheet(f"color:{qss_color(vcolor)};")
        if bar_ratio is None:
            self.bar.set_value(0.0, t.track)
        else:
            self.bar.set_value(bar_ratio, color or t.accent)


class CompCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfComp")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 7, 9, 7)
        lay.setSpacing(3)
        top = QHBoxLayout()
        self.lbl_name = QLabel("")
        self.lbl_name.setObjectName("EtfCompName")
        top.addWidget(self.lbl_name)
        top.addStretch(1)
        self.lbl_val = QLabel("0")
        self.lbl_val.setObjectName("EtfCompVal")
        top.addWidget(self.lbl_val)
        lay.addLayout(top)
        self.bar = MiniBar(height=4)
        lay.addWidget(self.bar)
        self.lbl_sub = QLabel("")
        self.lbl_sub.setObjectName("EtfCompSub")
        lay.addWidget(self.lbl_sub)

    def set_data(self, name: str, value: float | None, weight: str, color: str) -> None:
        self.lbl_name.setText(name)
        if value is None:
            self.lbl_val.setText("—")
            ratio = 0.0
            tip = f"分项缺失，权重 {weight}"
        else:
            self.lbl_val.setText(f"{float(value):.0f}")
            ratio = 0.0 if float(value) <= 0 else max(0.02, min(1.0, float(value) / 100.0))
            tip = f"分项贡献 {float(value):.0f}/100，权重 {weight}"
        self.lbl_sub.setText(f"权重 {weight}")
        self.bar.set_value(ratio, color)
        self.setToolTip(tip)


class _RankRow(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, rank_no: int, symbol: str, name: str, value_text: str,
                 ratio: float, color: str, value_color: str, parent=None):
        super().__init__(parent)
        self._symbol = symbol
        self.setObjectName("EtfRankRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{name}（{symbol}）")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(8)
        no = QLabel(f"{rank_no:02d}")
        no.setObjectName("EtfRankNo")
        no.setFixedWidth(20)
        no.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(no)
        name_box = QVBoxLayout()
        name_box.setSpacing(0)
        name_box.setContentsMargins(0, 0, 0, 0)
        nm = ElidedLabel(name)
        nm.setObjectName("EtfRankName")
        nm.setFixedWidth(150)
        name_box.addWidget(nm)
        cd = QLabel(symbol)
        cd.setObjectName("EtfRankCode")
        name_box.addWidget(cd)
        lay.addLayout(name_box)
        self.bar = MiniBar(height=10)
        self.bar.set_value(ratio, color)
        lay.addWidget(self.bar, 1)
        val = QLabel(value_text)
        val.setObjectName("EtfRankVal")
        val.setMinimumWidth(64)
        val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        val.setStyleSheet(f"color:{qss_color(value_color)};")
        lay.addWidget(val)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._symbol)
        super().mousePressEvent(event)


class RankList(QFrame):
    row_clicked = pyqtSignal(str)

    def __init__(self, title: str, meta: str = "", legend: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.setSpacing(4)
        head = QHBoxLayout()
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("EtfCardTitle")
        head.addWidget(self.lbl_title)
        head.addStretch(1)
        if legend:
            self.lbl_legend = QLabel(f"● {legend}")
            self.lbl_legend.setObjectName("EtfRankLegend")
            self.lbl_legend.setStyleSheet(f"color:{qss_color(theme_tokens().heat_text)};")
            head.addWidget(self.lbl_legend)
        self.lbl_meta = QLabel(meta)
        self.lbl_meta.setObjectName("EtfCardMeta")
        head.addWidget(self.lbl_meta)
        lay.addLayout(head)
        self._body = QVBoxLayout()
        self._body.setSpacing(0)
        lay.addLayout(self._body)
        lay.addStretch(1)

    def set_header(self, title: str | None = None, meta: str | None = None) -> None:
        """动态切换榜单标题/口径（同一数据日下随份额/明线口径变化）。"""
        if title is not None:
            self.lbl_title.setText(str(title))
        if meta is not None:
            self.lbl_meta.setText(str(meta))

    def _clear(self) -> None:
        while self._body.count():
            item = self._body.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def set_rows(self, rows, *, formatter, diverging: bool = False,
                 hot: float | None = None, empty_text: str = "暂无数据") -> None:
        t = theme_tokens()
        self._clear()
        rows = list(rows or [])
        if not rows:
            lbl = QLabel(empty_text)
            lbl.setObjectName("EtfEmpty")
            self._body.addWidget(lbl)
            return
        max_abs = max(abs(float(r.get("value") or 0)) for r in rows) or 1.0
        if not diverging and hot is not None:
            max_abs = max(max_abs, float(hot) * 1.35)
        for idx, r in enumerate(rows):
            sym = str(r.get("symbol") or "")
            name = str(r.get("name") or sym)
            val = float(r.get("value") or 0)
            if diverging:
                bar_color = t.positive if val >= 0 else t.negative
                val_color = bar_color
            else:
                is_hot = hot is not None and val >= hot
                bar_color = t.heat if is_hot else t.accent
                val_color = t.heat_text if is_hot else t.accent
            ratio = max(0.04, abs(val) / max_abs)
            row = _RankRow(idx + 1, sym, name, formatter(val), ratio,
                           bar_color, val_color)
            row.clicked.connect(self.row_clicked)
            self._body.addWidget(row)


def _tone_palette(tone: str, t: ThemeTokens) -> tuple[str, str, str]:
    """tone -> (背景, 边框, 文字)；未知 tone 回落中性 token。"""
    key = str(tone or "muted")
    table = {
        "pos": (t.positive_soft, t.positive_border, t.positive),
        "neg": (t.negative_soft, t.negative_border, t.negative),
        "warn": (t.warning_soft, t.warning_border, t.warning),
        "accent": (t.accent_soft, t.accent_border, t.accent),
        "muted": (t.surface_alt, t.border, t.muted),
    }
    return table.get(key, (t.surface_alt, t.border, t.muted))


class _TrackPanel(QFrame):
    """明暗双轨中的单轨面板（左明线 / 右暗线）。"""

    def __init__(self, kicker: str, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfTrack")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.lbl_kick = QLabel(kicker)
        self.lbl_kick.setObjectName("EtfTrackKick")
        head.addWidget(self.lbl_kick)
        self.lbl_badge = QLabel("")
        self.lbl_badge.setObjectName("EtfTrackBadge")
        head.addWidget(self.lbl_badge)
        head.addStretch(1)
        self.lbl_date = QLabel("—")
        self.lbl_date.setObjectName("EtfTrackDate")
        head.addWidget(self.lbl_date)
        lay.addLayout(head)
        vrow = QHBoxLayout()
        vrow.setSpacing(4)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("EtfTrackValue")
        vrow.addWidget(self.lbl_value, 0, Qt.AlignmentFlag.AlignBaseline)
        self.lbl_unit = QLabel("亿")
        self.lbl_unit.setObjectName("EtfTrackUnit")
        vrow.addWidget(self.lbl_unit, 0, Qt.AlignmentFlag.AlignBaseline)
        vrow.addStretch(1)
        lay.addLayout(vrow)
        self.lbl_sub = QLabel("—")
        self.lbl_sub.setObjectName("EtfTrackSub")
        self.lbl_sub.setWordWrap(True)
        lay.addWidget(self.lbl_sub)
        self.lbl_line = QLabel("")
        self.lbl_line.setObjectName("EtfTrackLine")
        self.lbl_line.setWordWrap(True)
        lay.addWidget(self.lbl_line)
        self.lbl_top = QLabel("")
        self.lbl_top.setObjectName("EtfTrackSub")
        self.lbl_top.setWordWrap(True)
        lay.addWidget(self.lbl_top)

    def set_data(self, d: dict) -> None:
        t = theme_tokens()
        d = d or {}
        tone = str(d.get("tone") or "muted")
        bg, bd, fg = _tone_palette(tone, t)
        self.lbl_date.setText(str(d.get("date_text") or "—"))
        badge = str(d.get("badge") or "")
        self.lbl_badge.setText(badge)
        self.lbl_badge.setVisible(bool(badge))
        self.lbl_badge.setStyleSheet(
            f"background:{qss_color(bg)}; border:1px solid {qss_color(bd)};"
            f" color:{qss_color(fg)};")
        self.lbl_value.setText(str(d.get("value_text") or "—"))
        self.lbl_unit.setText(str(d.get("unit") or "亿"))
        v_color = {"pos": t.positive, "neg": t.negative,
                   "warn": t.warning, "accent": t.accent,
                   "muted": t.muted}.get(tone, t.text)
        self.lbl_value.setStyleSheet(f"color:{qss_color(v_color)};")
        self.lbl_sub.setText(str(d.get("sub") or "—"))
        line = str(d.get("line") or "")
        self.lbl_line.setText(line)
        self.lbl_line.setVisible(bool(line))
        top = str(d.get("top") or "")
        self.lbl_top.setText(top)
        self.lbl_top.setVisible(bool(top))


class DualTrackCard(QFrame):
    """明暗对照卡：左=明线（二级市场盘面·行情日），右=暗线（一级申赎·份额日），底部判读条。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("EtfCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("明暗对照")
        title.setObjectName("EtfCardTitle")
        head.addWidget(title)
        meta = QLabel("同一数据日：明线 = 二级市场盘面（外盘−内盘/量价） · 暗线 = 一级市场申赎（份额净申购）；缺失显示待披露/—")
        meta.setObjectName("EtfCardMeta")
        head.addWidget(meta)
        head.addStretch(1)
        lay.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.panel_market = _TrackPanel("明线 · 二级市场买盘")
        self.panel_share = _TrackPanel("暗线 · 一级市场申赎")
        row.addWidget(self.panel_market, 1)
        row.addWidget(self.panel_share, 1)
        lay.addLayout(row)
        strip = QFrame()
        strip.setObjectName("EtfCrossStrip")
        sl = QVBoxLayout(strip)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(3)
        self.lbl_cross_title = QLabel("—")
        self.lbl_cross_title.setObjectName("EtfCrossTitle")
        self.lbl_cross_title.setWordWrap(True)
        sl.addWidget(self.lbl_cross_title)
        self.lbl_cross_desc = QLabel("")
        self.lbl_cross_desc.setObjectName("EtfCrossDesc")
        self.lbl_cross_desc.setWordWrap(True)
        sl.addWidget(self.lbl_cross_desc)
        lay.addWidget(strip)

    def set_data(self, light: dict, dark: dict, cross: dict) -> None:
        t = theme_tokens()
        self.panel_market.set_data(light or {})
        self.panel_share.set_data(dark or {})
        cross = cross or {}
        tone = str(cross.get("tone") or "muted")
        color = {
            "positive": t.positive, "negative": t.negative,
            "warning": t.warning, "accent": t.accent,
            "muted": t.muted, "pos": t.positive, "neg": t.negative,
            "warn": t.warning,
        }.get(tone, t.muted)
        self.lbl_cross_title.setText(str(cross.get("title") or "—"))
        self.lbl_cross_title.setStyleSheet(f"color:{qss_color(color)};")
        desc = str(cross.get("desc") or "")
        self.lbl_cross_desc.setText(desc)
        self.lbl_cross_desc.setVisible(bool(desc))


def make_chip(text: str, kind: str = "normal") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName({
        "normal": "EtfChip", "blue": "EtfChipBlue",
        "warn": "EtfChipWarn", "spec": "EtfChipSpec",
    }.get(kind, "EtfChip"))
    lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return lbl
