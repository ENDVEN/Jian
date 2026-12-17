"""指数估值 · 视觉组件与 token 化 QSS（★2.43 / INDEX-VALUATION）。

样式稿：`design/2.43-index-valuation/index.html`（浅/深色）。
所有颜色从 `ui.theme.theme_tokens()` 取，浅/深主题可读；自绘组件在 paintEvent
里实时读 token，主题切换后 `update()` 即自动跟随。
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (QColor, QFontMetrics, QPainter, QPainterPath, QPen)
from PyQt6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ui.theme import ThemeTokens, theme_tokens
from ui.widgets.etf_flow_parts import qss_color, to_qcolor
from ui.widgets.styles import ui_font

__all__ = [
    "build_index_valuation_qss", "band_color", "band_soft_qcolor",
    "heat_qcolor", "PillButton", "StatusChip", "Swatch",
    "IndexSearchLineEdit", "IndexHelpDialog", "IndexPlaceholderPage",
    "re_polish",
]

# 5 档色调语义：极低绿 → 较低青 → 中性蓝 → 较高橙 → 极高红
_BAND_TOKEN = {
    "extlow": "positive",
    "low": "watch_entry",
    "mid": "accent",
    "high": "warning",
    "exthigh": "negative",
}
_BAND_HEAT_ALPHA = {
    "extlow": 0.085,
    "low": 0.050,
    "mid": 0.040,
    "high": 0.070,
    "exthigh": 0.080,
}
_BAND_SOFT_ALPHA = {
    "extlow": 0.11,
    "low": 0.10,
    "mid": 0.10,
    "high": 0.12,
    "exthigh": 0.12,
    "portfolio": 0.12,
    "watch": 0.10,
    "na": 0.10,
}


def band_color(band: str, tokens: ThemeTokens | None = None) -> str:
    """估值档位文字/色块主色。"""
    t = tokens or theme_tokens()
    key = str(band or "na")
    if key == "portfolio":
        return t.accent
    if key in _BAND_TOKEN:
        return getattr(t, _BAND_TOKEN[key])
    return t.faint


def band_soft_qcolor(band: str, tokens: ThemeTokens | None = None) -> QColor:
    """估值档位浅底（用于等级标签/图例）。"""
    t = tokens or theme_tokens()
    key = str(band or "na")
    base = to_qcolor(band_color(key, t))
    base.setAlphaF(_BAND_SOFT_ALPHA.get(key, 0.10))
    return base


def heat_qcolor(band: str, tokens: ThemeTokens | None = None) -> QColor:
    """整行热力淡底色；portfolio/watch/na 透明。"""
    t = tokens or theme_tokens()
    key = str(band or "na")
    if key not in _BAND_HEAT_ALPHA:
        return QColor(0, 0, 0, 0)
    base = to_qcolor(band_color(key, t))
    base.setAlphaF(_BAND_HEAT_ALPHA[key])
    return base


def re_polish(widget: QWidget) -> None:
    try:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()
    except Exception:  # noqa: BLE001
        pass


def build_index_valuation_qss(tokens: ThemeTokens | None = None) -> str:
    t = tokens or theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    return f"""
QWidget#IdxPage {{ background: {c['bg']}; }}
QFrame#IdxCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#IdxTitle {{ font-size: 23px; font-weight: 700; color: {c['text']}; }}
QLabel#IdxSub {{ font-size: 12px; color: {c['muted']}; }}
QPushButton#IdxPrimaryBtn {{ background: {c['accent']}; color: {c['on_accent']};
    border: 1px solid {c['accent']}; border-radius: 8px; padding: 6px 11px;
    font-size: 12px; font-weight: 600; }}
QPushButton#IdxPrimaryBtn:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; }}
QPushButton#IdxPrimaryBtn:disabled {{ background: {c['border_strong']}; border-color: {c['border_strong']}; }}
QPushButton#IdxGhostBtn {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 6px 11px;
    font-size: 12px; font-weight: 600; }}
QPushButton#IdxGhostBtn:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#IdxBackBtn {{ background: transparent; color: {c['text_secondary']}; border: none;
    padding: 4px 2px; font-size: 12.5px; font-weight: 600; text-align: left; }}
QPushButton#IdxBackBtn:hover {{ color: {c['accent']}; }}
QLineEdit#IdxSearch {{ background: {c['surface']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 0 8px 0 27px;
    font-size: 12px; selection-background-color: {c['accent_soft']};
    selection-color: {c['text']}; }}
QLineEdit#IdxSearch:focus {{ border-color: {c['accent']}; }}
QFrame#IdxHLine {{ background: {c['border']}; border: none; max-height: 1px; min-height: 1px; }}
QWidget#IdxToolbar {{ background: transparent; }}
QLabel#IdxToolbarTitle {{ font-size: 11.5px; font-weight: 600; color: {c['text_secondary']}; }}
QLabel#IdxToolbarNote {{ font-size: 11.5px; color: {c['muted']}; }}
QLabel#IdxToolbarRight {{ font-size: 11.5px; color: {c['faint']}; }}
QLabel#IdxLegendTitle {{ font-size: 11px; font-weight: 600; color: {c['muted']}; }}
QLabel#IdxLegendText {{ font-size: 11px; color: {c['faint']}; }}
QLabel#IdxFootNote {{ font-size: 11px; color: {c['faint']}; }}
QLabel#IdxStatusBar {{ font-size: 11.5px; border-radius: 8px; padding: 7px 10px; }}
QLabel#IdxStatusBar[tone="info"] {{ background: {c['accent_soft']}; color: {c['accent']};
    border: 1px solid {c['accent_border']}; }}
QLabel#IdxStatusBar[tone="warn"] {{ background: {c['warning_soft']}; color: {c['warning']};
    border: 1px solid {c['warning_border']}; }}
QLabel#IdxStatusBar[tone="error"] {{ background: {c['negative_soft']}; color: {c['negative']};
    border: 1px solid {c['negative_border']}; }}
QLabel#IdxCardMeta {{ font-size: 11px; color: {c['faint']}; }}
QLabel#IdxPlaceholderTitle {{ font-size: 18px; font-weight: 700; color: {c['text']}; }}
QLabel#IdxPlaceholderBody {{ font-size: 12.5px; color: {c['muted']}; }}
QFrame#IdxPlaceholderCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QDialog#IdxHelpDlg {{ background: {c['bg']}; }}
QFrame#IdxHelpCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 14px; }}
QLabel#IdxHelpTitle {{ font-size: 16px; font-weight: 700; color: {c['text']}; }}
QLabel#IdxHelpText {{ font-size: 12px; color: {c['text_secondary']}; }}
QLabel#IdxHelpRisk {{ font-size: 12px; color: {c['negative']}; font-weight: 600; }}
QPushButton#IdxHelpClose {{ background: transparent; border: none; color: {c['faint']};
    font-size: 15px; padding: 2px 6px; border-radius: 6px; }}
QPushButton#IdxHelpClose:hover {{ background: {c['surface_alt']}; color: {c['text']}; }}
"""


class PillButton(QWidget):
    """分类胶囊按钮：名称 + 小号数量，active 时主题 accent 实底（高还原样式稿）。"""

    clicked = pyqtSignal(str)

    def __init__(self, key: str, text: str, count: int = 0, parent=None):
        super().__init__(parent)
        self.key = str(key)
        self._text = str(text)
        self._count = int(count or 0)
        self._active = False
        self._hover = False
        self.setObjectName("IdxCatPill")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{text} {count}")

    def sizeHint(self) -> QSize:  # noqa: N802
        name_font = ui_font(12, bold=True)
        cnt_font = ui_font(11)
        w = 24 + QFontMetrics(name_font).horizontalAdvance(self._text) + 6
        if self._count is not None:
            w += QFontMetrics(cnt_font).horizontalAdvance(str(self._count))
        return QSize(int(w), 27)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def set_count(self, count: int) -> None:
        count = int(count or 0)
        if count != self._count:
            self._count = count
            self.updateGeometry()
            self.update()

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if self._active != active:
            self._active = active
            self.update()

    def is_active(self) -> bool:
        return self._active

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._active:
            bg, border = to_qcolor(t.accent), to_qcolor(t.accent)
            name_fg = to_qcolor(t.on_accent)
            cnt_fg = to_qcolor(t.on_accent)
            cnt_fg.setAlphaF(0.72)
        else:
            bg = to_qcolor(t.accent_soft if self._hover else t.surface)
            border = to_qcolor(t.accent_border if self._hover else t.border)
            name_fg = to_qcolor(t.accent if self._hover else t.text_secondary)
            cnt_fg = to_qcolor(t.faint)
        p.setPen(QPen(border, 1))
        p.setBrush(bg)
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)

        x = 12.0
        cy = r.center().y()
        name_font = ui_font(12, bold=True)
        fm_name = QFontMetrics(name_font)
        p.setFont(name_font)
        p.setPen(name_fg)
        nw = fm_name.horizontalAdvance(self._text)
        p.drawText(QRectF(x, r.top(), nw + 2, r.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._text)
        x += nw + 6
        cnt_font = ui_font(11)
        fm_cnt = QFontMetrics(cnt_font)
        p.setFont(cnt_font)
        p.setPen(cnt_fg)
        cnt_text = str(self._count)
        cw = fm_cnt.horizontalAdvance(cnt_text)
        p.drawText(QRectF(x, r.top(), cw + 2, r.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), cnt_text)
        p.end()


class StatusChip(QWidget):
    """页头状态胶囊：可选绿点 + label + 加粗 value（高还原样式稿）。"""

    def __init__(self, label: str = "", value: str = "", *, dot: bool = False, parent=None):
        super().__init__(parent)
        self._label = str(label or "")
        self._value = str(value or "")
        self._dot = bool(dot)
        self.setObjectName("IdxStatusChip")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_text(self, label: str = None, value: str = None) -> None:
        if label is not None:
            self._label = str(label)
        if value is not None:
            self._value = str(value)
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return " ".join(x for x in (self._label, self._value) if x)

    def sizeHint(self) -> QSize:  # noqa: N802
        f = ui_font(11)
        fb = ui_font(11, bold=True)
        fm, fmb = QFontMetrics(f), QFontMetrics(fb)
        w = 20
        if self._dot:
            w += 12
        if self._label:
            w += fm.horizontalAdvance(self._label)
            if self._value:
                w += 5
        if self._value:
            w += fmb.horizontalAdvance(self._value)
        return QSize(int(w), 24)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.setBrush(to_qcolor(t.surface))
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        x = 10.0
        cy = r.center().y()
        if self._dot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(to_qcolor(t.positive))
            p.drawEllipse(QPointF(x + 3, cy), 3.0, 3.0)
            x += 12
        f = ui_font(11)
        fb = ui_font(11, bold=True)
        fm, fmb = QFontMetrics(f), QFontMetrics(fb)
        if self._label:
            p.setFont(f)
            p.setPen(to_qcolor(t.muted))
            lw = fm.horizontalAdvance(self._label)
            p.drawText(QRectF(x, r.top(), lw + 2, r.height()),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       self._label)
            x += lw
            if self._value:
                x += 5
        if self._value:
            p.setFont(fb)
            p.setPen(to_qcolor(t.text_secondary))
            vw = fmb.horizontalAdvance(self._value)
            p.drawText(QRectF(x, r.top(), vw + 2, r.height()),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       self._value)
        p.end()


class Swatch(QWidget):
    """图例小色块（8×8 圆角）。"""

    def __init__(self, color: str | QColor, size: int = 8, parent=None):
        super().__init__(parent)
        self._color = QColor(to_qcolor(color)) if isinstance(color, str) else QColor(color)
        self._size = int(size)
        self.setFixedSize(self._size, self._size)

    def set_color(self, color: str | QColor) -> None:
        self._color = QColor(to_qcolor(color)) if isinstance(color, str) else QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawRoundedRect(QRectF(self.rect()), 2.0, 2.0)
        p.end()


class IndexSearchLineEdit(QLineEdit):
    """带矢量放大镜图标的搜索框（与样式稿一致）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IdxSearch")
        self.setPlaceholderText("搜索指数名称 / 代码")
        self.setClearButtonEnabled(True)
        self.setFixedHeight(32)
        self.setFixedWidth(224)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        t = theme_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(to_qcolor(t.faint), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = 14.0, self.height() / 2.0 - 0.5
        p.drawEllipse(QPointF(cx - 1.5, cy - 1.5), 4.0, 4.0)
        p.drawLine(QPointF(cx + 1.4, cy + 1.4), QPointF(cx + 4.4, cy + 4.4))
        p.end()


class IndexHelpDialog(QDialog):
    """口径说明弹窗（非阻塞模态；内容与样式稿一致，中性表述）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IdxHelpDlg")
        self.setWindowTitle("指数估值口径说明")
        self.setModal(True)
        self.setMinimumWidth(680)
        self.setStyleSheet(build_index_valuation_qss())
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(0)
        card = QFrame()
        card.setObjectName("IdxHelpCard")
        root.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("指数估值口径说明")
        title.setObjectName("IdxHelpTitle")
        head.addWidget(title)
        head.addStretch(1)
        btn_close = QPushButton("✕")
        btn_close.setObjectName("IdxHelpClose")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.close)
        head.addWidget(btn_close)
        lay.addLayout(head)

        self._texts: list[QLabel] = []

        def add_para(html: str, *, risk: bool = False):
            lbl = QLabel(html)
            lbl.setWordWrap(True)
            lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setObjectName("IdxHelpRisk" if risk else "IdxHelpText")
            self._texts.append(lbl)
            lay.addWidget(lbl)

        add_para("本页数据计算窗口默认为<b>最近 10 年</b>；名称后带 "
                 "<span style='color:#8A5300;font-weight:700'>*</span> 的指数为成立不足 10 年，"
                 "计算窗口取<b>全部历史</b>。")

        # 5 档色块
        bands = QHBoxLayout()
        bands.setSpacing(6)
        t = theme_tokens()
        specs = [
            ("extlow", "极低", "≤ 10%"), ("low", "较低", "10%–30%"),
            ("mid", "中性", "30%–70%"), ("high", "较高", "70%–90%"),
            ("exthigh", "极高", "≥ 90%"),
        ]
        for band, name, rng in specs:
            chip = QLabel(f"<b>{name}</b><br><span style='font-size:10px'>{rng}</span>")
            chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chip.setTextFormat(Qt.TextFormat.RichText)
            soft = band_soft_qcolor(band, t)
            chip.setStyleSheet(
                f"background: rgba({soft.red()},{soft.green()},{soft.blue()},{soft.alpha()});"
                f" color: {qss_color(band_color(band, t))}; border-radius: 7px;"
                " padding: 6px 7px; font-size: 11px; font-weight: 600;")
            bands.addWidget(chip, 1)
        lay.addLayout(bands)

        add_para("默认排序：按 <b>PE 分位(近10年)</b> 从低到高（与参考站一致）；"
                 "点击表头可切换排序，<b>分位着色动态跟随当前排序列</b>：")
        add_para("① 点击「最新PE / PE分位」→ PE分位按“低分位绿、高分位红”着色；"
                 "点击「最新PB / PB分位」→ 切换为 PB分位着色（PE分位回归普通文字）；"
                 "点击「股息率 / 股息率分位」→ 按“越高越便宜”反向着色（高分位绿、低分位红）；"
                 "点击 ROE / 今年收益则清除分位着色。共识是<b>越便宜越绿、越贵越红</b>。")
        add_para("<b>主指标与角标</b>：列表与详情的估值等级、状态说明统一按「主指标」判定——"
                 "带「荐PB」角标用 PB 分位，带「荐股息」角标用股息率分位，其余用 PE 分位；"
                 "角标沿用参考站的经验归属。PE 指市盈率（TTM），PB 指市净率（LF）。")
        add_para("<b>分位口径</b>：主列表与详情头卡默认近 10 年分位按<b>本地历史重算</b>；"
                 "若与快照接口分位相差超过 5 个百分点，或本地历史缺失/样本不足/滞后于快照，"
                 "则回退使用快照分位（行悬停可见来源提示）。详情切换 3 / 5 年区间按对应历史窗口重算。")
        add_para("<b>星号 *</b>：指数成立不足 10 年，分位与均值按全部历史计算（悬停可见起始日）。"
                 "陈旧数据行内标注「更新于 YYYY-MM-DD」；无数据或不适用的指标显示「—」或"
                 "「估值不适用」，不填 0。涨跌沿用本软件约定（绿涨红跌）。")
        add_para("<b>自选 / 组合</b>：自选复用现有自选股列表，组合复用用户自建组合；"
                 "PE/PB/ROE 来自本地个股自算（分位自启用日积累，≥20 个交易日后展示）。"
                 "自选股当前保留空白占位页（后续接入价值投资 F10 详情页）；"
                 "组合双击/点击直接跳转到「组合」页对应组合详情。")
        add_para("重要提示：估值数据仅供内部研究参考，不构成任何投资建议。"
                 "投资有风险，决策需独立判断。", risk=True)
        lay.addStretch(1)


class IndexPlaceholderPage(QWidget):
    """详情页占位（用户拍板：主列表先拍板，详情页内容后续单独建设）。"""

    back_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IdxPage")
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 8, 4)
        root.setSpacing(10)
        top = QHBoxLayout()
        self.btn_back = QPushButton("← 返回指数估值")
        self.btn_back.setObjectName("IdxBackBtn")
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.clicked.connect(self.back_requested.emit)
        top.addWidget(self.btn_back)
        top.addStretch(1)
        root.addLayout(top)

        card = QFrame()
        card.setObjectName("IdxPlaceholderCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(28, 26, 28, 26)
        card_lay.setSpacing(8)
        self.lbl_title = QLabel("详情页后续建设")
        self.lbl_title.setObjectName("IdxPlaceholderTitle")
        card_lay.addWidget(self.lbl_title)
        self.lbl_name = QLabel("—")
        self.lbl_name.setObjectName("IdxPlaceholderBody")
        card_lay.addWidget(self.lbl_name)
        self.lbl_body = QLabel(
            "按计划书：主列表拍板后再单独开启详情页内容——"
            "估值走势（PE/PB/股息率/风险溢价）、估值信息、指数业绩、阶段涨幅、ROE、"
            "成分股行业穿透（含关联基金）。同时按拍板不做：盈利预测、相关性分析、分时行情。")
        self.lbl_body.setObjectName("IdxPlaceholderBody")
        self.lbl_body.setWordWrap(True)
        card_lay.addWidget(self.lbl_body)
        root.addWidget(card)
        root.addStretch(1)

    def show_item(self, row: dict | None, label: str = "") -> None:
        row = row or {}
        name = str(row.get("name") or "—")
        code = str(row.get("code") or "")
        kind = str(row.get("kind") or "index")
        tag = {"portfolio": "自建组合", "watch": "自选"}.get(kind, "指数")
        if kind == "watch":
            self.lbl_title.setText(f"{name} · 自选股详情（价值投资 F10 后续建设）")
            self.lbl_name.setText(
                f"{tag} · {code}（当前保留空白占位页，不跳转行情页）")
            self.lbl_body.setText(
                "自选股后续将统一接入「价值投资 F10 详情页」；按用户拍板，当前"
                "保留空白占位页、不跳转行情工作台，待 F10 详情页开发完成后"
                "直接从这里跳转到对应标的 F10。返回列表可继续浏览。")
        elif kind == "portfolio":
            self.lbl_title.setText(f"{name} · 组合详情")
            self.lbl_name.setText(
                f"{tag} · 未找到主窗口，无法跳转到「组合」页对应详情")
            self.lbl_body.setText(
                "组合应直接跳转到「组合」页对应组合详情；当前未找到主窗口"
                "（或跳转失败），返回列表可继续浏览。")
        else:
            self.lbl_title.setText(f"{name} · 详情页后续建设")
            self.lbl_name.setText(f"{tag} · {code}（当前仅占位窗口，返回列表可继续浏览）")
            self.lbl_body.setText(
                "指数行点击可进入完整指数详情页；返回列表可继续浏览。")
        self.lbl_body.setVisible(True)

    def apply_theme(self) -> None:
        self.setStyleSheet(build_index_valuation_qss())
