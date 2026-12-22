"""宽基 ETF 份额专题 · 专业明细表（QTableView + QAbstractTableModel + Delegate）。

设计语言见 `design/2.30-etf-flow-ui/`：
- 无竖线网格、吸顶表头、44/46px 行高、hover/选中行、分组行可折叠；
- 成分名称 + 代码徽标；数字右对齐；内联微条（较20日均 / 份额净申购）；
- 正负语义色（绿正/红负），放量热区用暖橙；缺失 `—`、时滞「旧」徽标；
- 颜色全部来自 `ui.theme.theme_tokens()`，浅/深色均可读。
"""
from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSize, Qt
from PyQt6.QtGui import QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QHeaderView, QStyle,
                             QStyledItemDelegate, QTableView)

from data.etf_flow_contracts import GROUP_LABELS
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import to_qcolor
from ui.widgets.styles import ui_font

__all__ = [
    "ColumnSpec", "DETAIL_COLUMNS", "SNAPSHOT_COLUMNS",
    "EtfFlowTableModel", "EtfFlowDelegate", "EtfFlowTableView", "EtfHeaderView",
    "format_cell",
]


@dataclass(frozen=True)
class ColumnSpec:
    key: str
    label: str
    width: int | None = None
    align: str = "left"
    kind: str = "text"


DETAIL_COLUMNS = (
    ColumnSpec("etf", "成分", None, "left", "etf"),
    ColumnSpec("index", "跟踪指数", 96, "left", "index"),
    ColumnSpec("mktcap", "规模(亿)", 86, "right", "num"),
    ColumnSpec("amount", "成交额(亿)", 86, "right", "num"),
    ColumnSpec("ratio", "较20日均", 128, "right", "ratio"),
    ColumnSpec("active", "主动净买入(亿)", 116, "right", "active"),
    ColumnSpec("em_main", "主力净流入·代(亿)", 132, "right", "em_flow"),
    ColumnSpec("pct", "涨跌", 78, "right", "pct"),
    ColumnSpec("shares", "份额(亿份)", 96, "right", "num"),
    ColumnSpec("flow", "份额净申购(亿)", 132, "right", "flow"),
    ColumnSpec("date", "数据日期", 92, "right", "date"),
)

SNAPSHOT_COLUMNS = (
    ColumnSpec("etf", "成分", None, "left", "etf"),
    ColumnSpec("amount", "成交额(亿)", 86, "right", "num"),
    ColumnSpec("ratio", "较20日均", 128, "right", "ratio"),
    ColumnSpec("flow", "份额净申购(亿)", 132, "right", "flow"),
    ColumnSpec("pct", "涨跌", 78, "right", "pct"),
    ColumnSpec("shares", "份额(亿份)", 96, "right", "num"),
    ColumnSpec("date", "数据日期", 92, "right", "date"),
)

_GROUP_ORDER = ("core", "extended", "user")


def _num(v) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _fmt(v, digits: int = 1, signed: bool = False, suffix: str = "") -> str:
    x = _num(v)
    if x is None:
        return "—"
    sign = "+" if signed and x > 0 else ""
    return f"{sign}{x:,.{digits}f}{suffix}"


def _date_short(v) -> str:
    s = str(v or "")
    return s[5:10] if len(s) >= 10 else s


def format_cell(item: dict, spec: ColumnSpec) -> str:
    """表格单元格纯文本（辅助/测试/无障碍用）。"""
    k = spec.key
    if k == "etf":
        return f"{item.get('name') or item.get('symbol') or ''}（{item.get('symbol') or ''}）"
    if k == "index":
        return str(item.get("index") or "—")
    if k == "mktcap":
        return _fmt(item.get("mktcap_yi"), 1)
    if k == "amount":
        return _fmt(item.get("amount_yi"), 1)
    if k == "ratio":
        r = _num(item.get("volume_ratio"))
        return "—" if r is None else f"{r:.2f}×"
    if k == "active":
        v = item.get("quote_active_net_buy_yi")
        if v is None:
            v = item.get("active_net_buy_yi")
        return _fmt(v, 2, signed=True)
    if k == "em_main":
        return _fmt(item.get("em_main_net_yi"), 2, signed=True)
    if k == "pct":
        return _fmt(item.get("pct"), 2, signed=True, suffix="%")
    if k == "shares":
        if _num(item.get("shares_yi")) is None and item.get("share_pending"):
            return "待披露"
        return _fmt(item.get("shares_yi"), 2)
    if k == "flow":
        if _num(item.get("net_subscription_yi")) is None and item.get("share_pending"):
            return "待披露"
        return _fmt(item.get("net_subscription_yi"), 2, signed=True)
    if k == "date":
        d = item.get("share_date") or item.get("data_date") or ""
        short = _date_short(d) or "—"
        return f"{short} · 旧" if item.get("stale") else short
    return "—"


class EtfFlowTableModel(QAbstractTableModel):
    def __init__(self, columns, grouped: bool = True, parent=None):
        super().__init__(parent)
        self._columns = tuple(columns)
        self._grouped = bool(grouped)
        self._items: list[dict] = []
        self._rows: list[dict] = []
        self._filter_group = "all"
        self._query = ""
        self._collapsed: set[str] = set()
        self._max_flow = 1.0

    # ---- Qt model interface ----
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self._columns):
            spec = self._columns[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return spec.label
            if role == Qt.ItemDataRole.TextAlignmentRole:
                if spec.align == "right":
                    return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.ToolTipRole:
            if row.get("kind") == "data":
                it = row["item"]
                base = f"{it.get('name')}（{it.get('symbol')}）"
                spec = self._columns[col]
                if spec.key == "active":
                    d = str(it.get("active_net_buy_date") or it.get("quote_date") or "")
                    if d:
                        base += (f"\n主动净买入：数据日 {d}（外盘−内盘推算；"
                                 "历史日优先本地快照归档，无归档时显示 —）")
                    else:
                        base += "\n主动净买入：该数据日无外盘−内盘数据（历史日可用东财主力资金代理列参考）"
                elif spec.key == "em_main":
                    base += ("\n主力净流入·代：东财超大单+大单净流入（订单拆分口径，"
                             "非外盘−内盘；明线历史代理）")
                elif spec.key in ("flow", "shares"):
                    if it.get("share_pending"):
                        base += "\n份额/净值尚未披露（交易所通常 T+1），显示待披露，不借用前一交易日"
                    else:
                        sd = str(it.get("share_date") or it.get("data_date") or "")
                        if sd:
                            base += f"\n份额数据日：{sd}"
                return base
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            if row.get("kind") == "data":
                return format_cell(row["item"], self._columns[col])
            if row.get("kind") == "group":
                return f"{row.get('label', '')}（{row.get('count', 0)} 只）"
            return str(row.get("text") or "")
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if row.get("kind") == "data" and self._columns[col].align == "right":
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        row = self._rows[index.row()]
        if row.get("kind") == "data":
            return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        return Qt.ItemFlag.ItemIsEnabled

    # ---- helpers ----
    def columns(self) -> tuple[ColumnSpec, ...]:
        return self._columns

    def column_spec(self, col: int) -> ColumnSpec:
        return self._columns[col]

    def row_at(self, row: int) -> dict | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def max_flow(self) -> float:
        return self._max_flow or 1.0

    def items(self) -> list[dict]:
        return list(self._items)

    def group_counts(self) -> dict:
        counts = {"all": len(self._items), "core": 0, "extended": 0, "user": 0}
        for it in self._items:
            g = str(it.get("group") or "user")
            if g in counts:
                counts[g] += 1
        return counts

    def data_row_count(self) -> int:
        return sum(1 for r in self._rows if r.get("kind") == "data")

    def visible_items(self) -> list[dict]:
        return [r["item"] for r in self._rows if r.get("kind") == "data"]

    def is_group_collapsed(self, group: str) -> bool:
        return group in self._collapsed

    # ---- data/filter API ----
    def set_items(self, items) -> None:
        self._items = [dict(x) for x in (items or []) if isinstance(x, dict)]
        flows = [abs(_num(it.get("net_subscription_yi")) or 0.0) for it in self._items
                 if _num(it.get("net_subscription_yi")) is not None]
        self._max_flow = max(flows) if flows else 1.0
        self._rebuild()

    def set_filter(self, group: str = "all", query: str = "") -> None:
        g = str(group or "all")
        if g not in ("all", "core", "extended", "user"):
            g = "all"
        q = str(query or "").strip().lower()
        if g == self._filter_group and q == self._query:
            return
        self._filter_group = g
        self._query = q
        self._rebuild()

    def toggle_group(self, group: str) -> bool:
        g = str(group or "")
        if g not in _GROUP_ORDER:
            return False
        if g in self._collapsed:
            self._collapsed.discard(g)
        else:
            self._collapsed.add(g)
        self._rebuild()
        return g in self._collapsed

    def _matches(self, item: dict) -> bool:
        g = str(item.get("group") or "user")
        if self._filter_group != "all" and g != self._filter_group:
            return False
        if not self._query:
            return True
        hay = " ".join(str(item.get(k) or "") for k in ("name", "symbol", "index")).lower()
        return self._query in hay

    def _rebuild(self) -> None:
        self.beginResetModel()
        filtered = [it for it in self._items if self._matches(it)]
        rows: list[dict] = []
        if self._grouped:
            for g in _GROUP_ORDER:
                if self._filter_group not in ("all", g):
                    continue
                grows = [it for it in filtered if str(it.get("group") or "user") == g]
                if not grows and not (self._filter_group == g or (g == "core" and not filtered)):
                    continue
                amt = sum(_num(it.get("amount_yi")) or 0.0 for it in grows)
                flow_vals = [_num(it.get("net_subscription_yi")) for it in grows]
                has_flow = any(v is not None for v in flow_vals)
                any_pending = any(it.get("share_pending") for it in grows)
                if not grows:
                    summary = "暂无成分"
                elif has_flow:
                    flow = sum(v for v in flow_vals if v is not None)
                    summary = f"成交额 {amt:,.1f} 亿 · 份额净申购 {flow:+,.1f} 亿"
                elif any_pending:
                    summary = f"成交额 {amt:,.1f} 亿 · 份额待披露"
                else:
                    summary = f"成交额 {amt:,.1f} 亿 · 份额净申购 —"
                rows.append({
                    "kind": "group", "group": g,
                    "label": GROUP_LABELS.get(g, g),
                    "count": len(grows), "summary": summary,
                    "collapsed": g in self._collapsed,
                })
                if g in self._collapsed:
                    continue
                for it in grows:
                    rows.append({"kind": "data", "item": it})
        else:
            for it in filtered:
                rows.append({"kind": "data", "item": it})
        if not any(r.get("kind") == "data" for r in rows):
            rows.append({"kind": "empty", "text": "没有匹配的成分，试试其他关键词或分组。"})
        self._rows = rows
        self.endResetModel()


class EtfFlowDelegate(QStyledItemDelegate):
    def __init__(self, view: "EtfFlowTableView", compact: bool = False, parent=None):
        super().__init__(parent or view)
        self._view = view
        self._compact = bool(compact)

    def sizeHint(self, option, index):  # noqa: N802
        model = index.model()
        row = model.row_at(index.row())
        h = 34 if (row and row.get("kind") == "group") else (
            48 if (row and row.get("kind") == "empty") else (38 if self._compact else 46))
        spec = model.column_spec(index.column())
        return QSize(spec.width or 140, h)

    # ---- paint helpers ----
    @staticmethod
    def _draw_text(p: QPainter, rect, text: str, font, color: str, align: int) -> None:
        p.setFont(font)
        p.setPen(QPen(to_qcolor(color)))
        p.drawText(rect, align, str(text or ""))

    def _draw_badge(self, p: QPainter, rect, text: str, *, bg: str, border: str,
                    fg: str, font, radius: float = 5.0) -> None:
        p.setPen(QPen(to_qcolor(border), 1))
        p.setBrush(to_qcolor(bg))
        p.drawRoundedRect(QRectF(rect), radius, radius)
        p.setFont(font)
        p.setPen(QPen(to_qcolor(fg)))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), text)

    def _paint_micro_bar(self, p: QPainter, rect, ratio: float, color: str) -> None:
        t = theme_tokens()
        r = QRectF(rect)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(to_qcolor(t.track))
        p.drawRoundedRect(r, 2.5, 2.5)
        w = max(3.0, r.width() * max(0.0, min(1.0, ratio)))
        p.setBrush(to_qcolor(color))
        p.drawRoundedRect(QRectF(r.left(), r.top(), min(w, r.width()), r.height()), 2.5, 2.5)

    def _paint_cell(self, p: QPainter, rect, item: dict, spec: ColumnSpec) -> None:
        t = theme_tokens()
        k = spec.kind
        right = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        left = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        cy = rect.center().y()
        if k == "etf":
            name = str(item.get("name") or item.get("symbol") or "")
            code = str(item.get("symbol") or "")
            code_font = ui_font(10)
            code_w = QFontMetrics(code_font).horizontalAdvance(code) + 10
            badge = QRectF(rect.right() - code_w, cy - 9, code_w, 18)
            name_rect = rect.adjusted(0, 0, -(int(code_w) + 7), 0)
            font = ui_font(12, bold=True)
            fm = QFontMetrics(font)
            elided = fm.elidedText(name, Qt.TextElideMode.ElideRight, max(1, name_rect.width()))
            self._draw_text(p, name_rect, elided, font, t.text, left)
            if code:
                self._draw_badge(p, badge, code, bg=t.surface_alt, border=t.border,
                                 fg=t.muted, font=code_font)
            return
        if k == "index":
            font = ui_font(11)
            fm = QFontMetrics(font)
            txt = fm.elidedText(str(item.get("index") or "—"), Qt.TextElideMode.ElideRight,
                                max(1, rect.width()))
            self._draw_text(p, rect, txt, font, t.muted, left)
            return
        if k == "num":
            key = spec.key
            val = item.get("mktcap_yi" if key == "mktcap" else
                           ("amount_yi" if key == "amount" else "shares_yi"))
            if key == "shares" and val is None and item.get("share_pending"):
                self._draw_text(p, rect, "待披露", ui_font(11), t.warning, right)
                return
            digits = 2 if key == "shares" else 1
            txt = _fmt(val, digits)
            color = t.text if val is not None else t.faint
            self._draw_text(p, rect, txt, ui_font(12, bold=val is not None), color, right)
            return
        if k == "ratio":
            r = _num(item.get("volume_ratio"))
            if r is None:
                self._draw_text(p, rect, "—", ui_font(12), t.faint, right)
                return
            hot = r >= 1.8
            bar_w = 46
            bar_rect = QRectF(rect.right() - bar_w, cy - 2.5, bar_w, 5)
            val_rect = rect.adjusted(0, 0, -(bar_w + 6), 0)
            self._draw_text(p, val_rect, f"{r:.2f}×", ui_font(12, bold=hot),
                            t.heat_text if hot else t.text_secondary, right)
            self._paint_micro_bar(p, bar_rect, min(1.0, r / 2.5),
                                  t.heat if hot else t.accent)
            return
        if k == "active":
            v = _num(item.get("quote_active_net_buy_yi"))
            if v is None:
                v = _num(item.get("active_net_buy_yi"))
            if v is None:
                self._draw_text(p, rect, "—", ui_font(12), t.faint, right)
                return
            color = t.positive if v >= 0 else t.negative
            self._draw_text(p, rect, _fmt(v, 2, signed=True), ui_font(12, bold=True), color, right)
            return
        if k == "em_flow":
            v = _num(item.get("em_main_net_yi"))
            if v is None:
                self._draw_text(p, rect, "—", ui_font(12), t.faint, right)
                return
            color = t.positive if v >= 0 else t.negative
            self._draw_text(p, rect, _fmt(v, 2, signed=True), ui_font(11, bold=False),
                            t.text_secondary, right)
            return
        if k == "pct":
            v = _num(item.get("pct"))
            if v is None:
                self._draw_text(p, rect, "—", ui_font(12), t.faint, right)
                return
            color = t.positive if v > 0 else (t.negative if v < 0 else t.muted)
            self._draw_text(p, rect, _fmt(v, 2, signed=True, suffix="%"),
                            ui_font(12, bold=True), color, right)
            return
        if k == "flow":
            v = _num(item.get("net_subscription_yi"))
            if v is None:
                if item.get("share_pending"):
                    self._draw_text(p, rect, "待披露", ui_font(11), t.warning, right)
                    return
                self._draw_text(p, rect, "—", ui_font(12), t.faint, right)
                return
            color = t.positive if v >= 0 else t.negative
            bar_w = 46
            bar_rect = QRectF(rect.right() - bar_w, cy - 2.5, bar_w, 5)
            val_rect = rect.adjusted(0, 0, -(bar_w + 6), 0)
            self._draw_text(p, val_rect, _fmt(v, 2, signed=True), ui_font(12, bold=True), color, right)
            model = self._view.model()
            max_flow = model.max_flow() if hasattr(model, "max_flow") else 1.0
            self._paint_micro_bar(p, bar_rect, abs(v) / max(1.0, max_flow), color)
            return
        if k == "date":
            d = _date_short(item.get("share_date") or item.get("data_date"))
            if not d:
                self._draw_text(p, rect, "—", ui_font(11), t.faint, right)
                return
            stale = bool(item.get("stale"))
            txt = f"{d} · 旧" if stale else d
            font = ui_font(10, bold=stale)
            fm = QFontMetrics(font)
            w = fm.horizontalAdvance(txt) + 12
            badge = QRectF(rect.right() - w, cy - 9, w, 18)
            self._draw_badge(p, badge, txt,
                             bg=t.warning_soft if stale else t.surface_alt,
                             border=t.warning_border if stale else t.border,
                             fg=t.warning if stale else t.muted, font=font)
            return
        self._draw_text(p, rect, str(item.get(spec.key) or "—"),
                        ui_font(12), t.text, left)

    # ---- Qt paint ----
    def paint(self, p: QPainter, option, index) -> None:  # noqa: N802
        t = theme_tokens()
        model = index.model()
        row = model.row_at(index.row())
        if row is None:
            return
        rect = option.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        kind = row.get("kind")
        if kind == "group":
            p.fillRect(rect, to_qcolor(t.group_bg))
            p.setPen(QPen(to_qcolor(t.border), 1))
            p.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
            p.drawLine(rect.left(), rect.top(), rect.right(), rect.top())
            p.fillRect(rect.left(), rect.top(), 2, rect.height(), to_qcolor(t.accent))
            content = rect.adjusted(12, 0, -12, 0)
            cy = content.center().y()
            chev = "▾" if not row.get("collapsed") else "▸"
            f_chev = ui_font(11)
            self._draw_text(p, content.adjusted(0, 0, 0, 0), chev, f_chev, t.muted,
                            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
            chev_w = QFontMetrics(f_chev).horizontalAdvance("▾ ") + 2
            label_rect = content.adjusted(chev_w, 0, 0, 0)
            f_label = ui_font(11, bold=True)
            label_txt = f"{row.get('label', '')}  {row.get('count', 0)} 只"
            self._draw_text(p, label_rect, label_txt, f_label, t.text_secondary,
                            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
            summary = str(row.get("summary") or "")
            if summary:
                self._draw_text(p, content, summary, ui_font(11), t.muted,
                                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            p.restore()
            return
        if kind == "empty":
            p.fillRect(rect, to_qcolor(t.surface))
            self._draw_text(p, rect, str(row.get("text") or ""), ui_font(12), t.muted,
                            int(Qt.AlignmentFlag.AlignCenter))
            p.restore()
            return
        item = row.get("item") or {}
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = (self._view is not None and
                 getattr(self._view, "hover_row", lambda: -1)() == index.row())
        if selected:
            p.fillRect(rect, to_qcolor(t.row_selected))
        elif hover:
            p.fillRect(rect, to_qcolor(t.row_hover))
        p.setPen(QPen(to_qcolor(t.border), 1))
        p.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        if selected and index.column() == 0:
            p.fillRect(rect.left(), rect.top(), 3, rect.height(), to_qcolor(t.accent))
        spec = model.column_spec(index.column())
        content = rect.adjusted(10, 0, -10, 0)
        self._paint_cell(p, content, item, spec)
        p.restore()


class EtfHeaderView(QHeaderView):
    """自定义表头：按列对齐（数字右对齐）、token 化背景/文字、无竖线。"""

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setSectionsClickable(False)
        self.setHighlightSections(False)
        self.setFixedHeight(32)

    def paintSection(self, painter: QPainter, rect, logicalIndex: int) -> None:  # noqa: N802
        t = theme_tokens()
        painter.save()
        painter.fillRect(rect, to_qcolor(t.table_head))
        painter.setPen(QPen(to_qcolor(t.border), 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        model = self.model()
        spec = None
        if model is not None and hasattr(model, "column_spec"):
            try:
                spec = model.column_spec(logicalIndex)
            except Exception:  # noqa: BLE001
                spec = None
        label = spec.label if spec is not None else ""
        right = spec is not None and spec.align == "right"
        align = int((Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
                    | Qt.AlignmentFlag.AlignVCenter)
        painter.setFont(ui_font(11))
        painter.setPen(QPen(to_qcolor(t.muted)))
        painter.drawText(rect.adjusted(10, 0, -10, 0), align, label)
        painter.restore()


class EtfFlowTableView(QTableView):
    def __init__(self, model: EtfFlowTableModel, compact: bool = False, parent=None):
        super().__init__(parent)
        self._compact = bool(compact)
        self._hover_row = -1
        self.setObjectName("EtfTable")
        self.setShowGrid(False)
        self.setFrameShape(QTableView.Shape.NoFrame)
        self.setHorizontalHeader(EtfHeaderView(Qt.Orientation.Horizontal, self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setStretchLastSection(False)
        self.setItemDelegate(EtfFlowDelegate(self, compact=compact))
        self.setModel(model)
        self._configure_columns()
        self.clicked.connect(self._on_clicked)
        model.modelReset.connect(self._after_reset)
        self._after_reset()

    def _configure_columns(self) -> None:
        model = self.model()
        hh = self.horizontalHeader()
        for i, spec in enumerate(model.columns()):
            if spec.width is None:
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            else:
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                self.setColumnWidth(i, spec.width)
        if self._compact:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        else:
            self.setMinimumHeight(320)

    def _after_reset(self) -> None:
        model = self.model()
        self.clearSpans()
        total_h = 0
        for r in range(model.rowCount()):
            row = model.row_at(r)
            kind = (row or {}).get("kind")
            if kind == "group":
                self.setRowHeight(r, 34)
                self.setSpan(r, 0, 1, model.columnCount())
                total_h += 34
            elif kind == "empty":
                self.setRowHeight(r, 48)
                self.setSpan(r, 0, 1, model.columnCount())
                total_h += 48
            else:
                h = 38 if self._compact else 46
                self.setRowHeight(r, h)
                total_h += h
        self._hover_row = -1
        if self._compact:
            header_h = max(30, self.horizontalHeader().sizeHint().height())
            self.setFixedHeight(header_h + total_h + 2)
        self.viewport().update()

    def hover_row(self) -> int:
        return self._hover_row

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        idx = self.indexAt(event.pos())
        row = idx.row() if idx.isValid() else -1
        if row != self._hover_row:
            self._hover_row = row
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover_row != -1:
            self._hover_row = -1
            self.viewport().update()
        super().leaveEvent(event)

    def _on_clicked(self, index) -> None:
        model = self.model()
        row = model.row_at(index.row())
        if not row:
            return
        if row.get("kind") == "group":
            model.toggle_group(row.get("group"))
            self.clearSelection()
            self.viewport().update()

    def select_symbol(self, symbol: str) -> bool:
        model = self.model()
        for r in range(model.rowCount()):
            row = model.row_at(r)
            if row and row.get("kind") == "data" and row["item"].get("symbol") == symbol:
                self.selectRow(r)
                self.scrollTo(model.index(r, 0), QAbstractItemView.ScrollHint.PositionAtCenter)
                return True
        return False

    def selected_symbol(self) -> str:
        idx = self.currentIndex()
        if not idx.isValid():
            return ""
        row = self.model().row_at(idx.row())
        if row and row.get("kind") == "data":
            return str(row["item"].get("symbol") or "")
        return ""
