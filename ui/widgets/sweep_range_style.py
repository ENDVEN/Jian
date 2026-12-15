"""区间详情重做 · 样式与小组件（2026-12-16）。

QSS / 小工具 / 预设按钮从弹窗主文件拆出，避免 `sweep_range_dialog.py` 继续膨胀。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout

RANGE_QSS = """
QFrame#RangeWindow { background:#FDFDF9; border:1px solid #DFE3EA; border-radius:16px; }
QFrame#TitleBar { background:#FBFBF7; border-bottom:1px solid #E1E3E6;
    border-top-left-radius:16px; border-top-right-radius:16px; }
QLabel#BrandMark { background:#2856D8; color:#FFFFFF; border-radius:8px;
    font-size:15px; font-weight:700; }
QLabel#TbTitle { font-size:13px; font-weight:700; color:#18202D; }
QLabel#TbSub { font-size:11.5px; color:#8E99A6; }
QPushButton#HelpBtn { border:1px solid #D7E0F3; background:#F5F8FF; color:#2856D8;
    border-radius:8px; padding:5px 10px; font-size:12px; font-weight:600; }
QPushButton#HelpBtn:hover { background:#EDF2FF; }
QPushButton#CloseBtn { border:0; background:transparent; color:#8D99A6;
    border-radius:6px; font-size:14px; }
QPushButton#CloseBtn:hover { background:#EEF1F5; color:#334052; }
QLabel#HeroTitle { font-size:21px; font-weight:700; color:#18202D; }
QLabel#HeroSub { font-size:12.5px; color:#697281; }
QLabel#Chip { border:1px solid #DFE5EF; background:#F8FAFC; color:#5D6878;
    border-radius:11px; padding:4px 10px; font-size:11.5px; }
QLabel#ChipBlue { border:1px solid #D3DFF8; background:#EDF2FF; color:#2856D8;
    border-radius:11px; padding:4px 10px; font-size:11.5px; }
QPushButton#Tab { border:0; border-bottom:2px solid transparent; background:transparent;
    color:#6C7685; font-size:13px; font-weight:600; padding:9px 14px 10px; }
QPushButton#Tab:hover { color:#2C3A4D; }
QPushButton#Tab:checked { color:#2856D8; border-bottom-color:#2856D8; }
QFrame#Guide { background:#F4F8FF; border:1px solid #D8E2F8; border-radius:12px; }
QLabel#GuideNum { color:#FFFFFF; border-radius:11px; font-size:12px; font-weight:700; }
QLabel#GuideText { font-size:12.5px; color:#344257; }
QPushButton#GuideClose { border:0; background:transparent; color:#8D99A6;
    border-radius:5px; font-size:14px; }
QPushButton#GuideClose:hover { background:#E7EDFB; color:#36465A; }
QPushButton#GuideReopen { border:1px solid #D7E0F3; background:#F5F8FF; color:#2856D8;
    border-radius:8px; padding:4px 10px; font-size:11.5px; font-weight:600; }
QFrame#Card { background:#FFFFFF; border:1px solid #E1E3E6; border-radius:14px; }
QLabel#CardTitle { font-size:14px; font-weight:700; color:#18202D; }
QLabel#CardSub { font-size:11.5px; color:#8A94A6; }
QPushButton#MiniBtn { border:1px solid #DFE5EF; background:#FBFCFE; color:#5D6878;
    border-radius:7px; padding:4px 8px; font-size:11px; }
QPushButton#MiniBtn:hover { border-color:#B8C6DE; color:#2C3A4D; }
QPushButton#MiniBtn:checked { border-color:#C9D8FB; background:#EDF2FF; color:#2856D8;
    font-weight:600; }
QFrame#SelCardIs { background:#F5F8FF; border:1px solid #D6E1FB; border-radius:10px; }
QFrame#SelCardOos { background:#FFFAF1; border:1px solid #EFDFC6; border-radius:10px; }
QLabel#SelTitle { font-size:11.5px; font-weight:700; color:#18202D; }
QLabel#SelDates { font-size:12px; color:#334052; }
QLabel#SelSmall { font-size:10.5px; color:#8A94A6; }
QLabel#MetaLabel { font-size:11px; color:#8A94A6; }
QLabel#MetaValue { font-size:11.5px; font-weight:600; color:#334052; }
QLabel#WarnInline { background:#FBF5E8; border:1px solid #ECD9B6; border-radius:8px;
    padding:5px 9px; color:#815A22; font-size:11.5px; }
QLabel#Legend { font-size:11.5px; color:#7A8596; }
QPushButton#PresetBtn { text-align:left; border:1px solid transparent; background:transparent;
    border-radius:9px; padding:0; font-size:11.5px; color:#2C3A4D; }
QPushButton#PresetBtn:hover { background:#F5F8FD; }
QPushButton#PresetBtn[active="true"] { background:#EDF2FF; border-color:#C9D8FB;
    color:#2856D8; font-weight:600; }
QPushButton#PresetMore { border:1px dashed #D8E0EE; background:#FBFCFE; color:#5D6878;
    border-radius:7px; padding:3px 6px; font-size:10.5px; }
QPushButton#PresetMore:hover { border-color:#B9C8E2; color:#2856D8; background:#F5F8FF; }
QLabel#PresetGroup { font-size:11.5px; font-weight:700; color:#3B4759; }
QLabel#PresetGroupSub { font-size:10.5px; color:#95A0AE; }
QLabel#PresetTitle { font-size:11.5px; }
QLabel#PresetDates { font-size:10.5px; }
QLabel#Note { font-size:11px; color:#8A94A6; }
QLabel#FootNote { font-size:11.5px; color:#7D8795; }
QFrame#Footer { background:#FBFBF7; border-top:1px solid #E1E3E6;
    border-bottom-left-radius:16px; border-bottom-right-radius:16px; }
QPushButton#PrimaryBtn { background:#2856D8; border:1px solid #2856D8; color:#FFFFFF;
    border-radius:9px; padding:8px 18px; font-size:12.5px; font-weight:600; }
QPushButton#PrimaryBtn:hover { background:#3D6CE7; }
QPushButton#GhostBtn { background:transparent; border:1px solid #D9E0EA; color:#3A4759;
    border-radius:9px; padding:8px 14px; font-size:12.5px; font-weight:600; }
QPushButton#GhostBtn:hover { border-color:#B8C6DE; }
QPushButton#LinkBtn { border:0; background:transparent; color:#2856D8; font-size:11.5px;
    font-weight:600; padding:2px 4px; }
QLabel#CompDetail { background:#F6F9FF; border:1px solid #D8E2F8; border-radius:9px;
    padding:7px 10px; color:#4C5A70; font-size:11.5px; }
QFrame#RecItem { border-top:1px solid #EEF1F5; }
QLabel#RecDate { font-size:11.5px; font-weight:700; color:#334052; }
QLabel#RecBody { font-size:11.5px; color:#5F6B7B; }
QLabel#RecNote { font-size:10.5px; color:#9AA4B0; }
QWidget#HelpOverlay { background-color: rgba(24, 32, 45, 110); }
QFrame#HelpCard { background:#FDFDF9; border:1px solid #E1E5EC; border-radius:16px; }
QLabel#HelpTitle { font-size:18px; font-weight:700; color:#18202D; }
QLabel#HelpLead { font-size:12.5px; color:#697281; }
QLabel#HelpH { font-size:13.5px; font-weight:700; color:#18202D; }
QLabel#HelpP { font-size:12.5px; color:#4C5868; }
QLabel#HelpNum { border-radius:14px; font-size:14px; font-weight:700; }
"""


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def dot_html(color: str, text: str) -> str:
    return f'<span style="color:{color};font-size:14px">●</span> {text}'


def fmt_change_items(c: dict) -> list[str]:
    out = []
    for x in c.get("moved") or []:
        try:
            delta = float(x.get("delta") or 0)
            before = float(x.get("before") or 0)
            after = float(x.get("after") or 0)
        except (TypeError, ValueError):
            continue
        name = str(x.get("name") or x.get("symbol") or "")
        out.append(f"{'增持' if delta >= 0 else '减持'} {name} "
                   f"{before:.2f}% → {after:.2f}%")
    for x in c.get("added") or []:
        out.append(f"新增 {x.get('name') or x.get('symbol')} "
                   f"{float(x.get('weight') or 0):.2f}%")
    for x in c.get("removed") or []:
        out.append(f"剔除 {x.get('name') or x.get('symbol')} "
                   f"{float(x.get('weight') or 0):.2f}%")
    c0 = float(c.get("cash_before") or 0)
    c1 = float(c.get("cash_after") or 0)
    if abs(c1 - c0) >= 0.005:
        out.append(f"现金 {c0:.2f}% → {c1:.2f}%")
    return out


class PresetButton(QPushButton):
    """自动预设行：标题（含已用次数）+ 两行日期（内/外）。"""

    def __init__(self, title_html: str, dates_html: str, active: bool, parent=None):
        super().__init__(parent)
        self.setObjectName("PresetBtn")
        self.setProperty("active", "true" if active else "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(56)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 4, 7, 4)
        lay.setSpacing(1)
        for html, obj in ((title_html, "PresetTitle"), (dates_html, "PresetDates")):
            lbl = QLabel(html)
            lbl.setObjectName(obj)
            lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setStyleSheet("background:transparent;")
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(lbl)


__all__ = ["RANGE_QSS", "clear_layout", "dot_html", "fmt_change_items", "PresetButton"]
