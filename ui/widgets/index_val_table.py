"""指数估值 · 主表（QTableView + QAbstractTableModel + Delegate，★2.43）。

高还原 `design/2.43-index-valuation/index.html`：
- 9 列：指数 / 最新PE / PE分位(近10年) / 最新PB / PB分位 / 股息率 / 股息率分位 / ROE / 今年收益；
- 行高 62：名称+*+荐PB/荐股息；代码；等级标签+更新日/占位说明；
- 整行按主指标估值档淡底热力；分位着色**动态跟随当前排序列**；ROE/收益不着色；
- 涨跌沿用软件约定：positive=涨绿、negative=跌红；缺失「—」/「估值不适用」，不填 0；
- 默认按 PE分位(近10年) 升序；点击表头切换排序（PE/PB 默认升序，股息率/ROE/收益默认降序）。
"""
from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import (QAbstractTableModel, QModelIndex, QPointF, QRectF, Qt,
                          pyqtSignal)
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QHeaderView, QStyle,
                             QStyledItemDelegate, QTableView)

from core.index_valuation import (
    BAND_LABELS, color_anchor_for_sort, default_sort_dir, filter_rows, fmt_dividend,
    fmt_num, fmt_pct, fmt_roe, fmt_ytd, is_not_applicable, is_self_calc_row,
    main_metric, metric_cell_band, sort_rows, valuation_band,
)
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import to_qcolor
from ui.widgets.index_val_parts import band_color, band_soft_qcolor, heat_qcolor
from ui.widgets.styles import ui_font

__all__ = [
    "ColumnSpec", "COLUMNS", "IndexValuationTableModel", "IndexValDelegate",
    "IndexValHeaderView", "IndexValTableView", "format_cell", "row_tooltip",
]

ROW_HEIGHT = 62


@dataclass(frozen=True)
class ColumnSpec:
    key: str
    label: str
    align: str = "right"
    sortable: bool = True
    kind: str = "num"


COLUMNS = (
    ColumnSpec("name", "指数", "left", False, "name"),
    ColumnSpec("pe", "最新PE", "right", True, "pe"),
    ColumnSpec("pe_pct", "PE分位(近10年)", "right", True, "pe_pct"),
    ColumnSpec("pb", "最新PB", "right", True, "pb"),
    ColumnSpec("pb_pct", "PB分位", "right", True, "pb_pct"),
    ColumnSpec("xilv", "股息率", "right", True, "xilv"),
    ColumnSpec("xilv_pct", "股息率分位", "right", True, "xilv_pct"),
    ColumnSpec("roe", "ROE", "right", True, "roe"),
    ColumnSpec("ytd", "今年收益", "right", True, "ytd"),
)

# 与样式稿 colgroup 一致的列宽比例
_COL_RATIOS = (0.23, 0.085, 0.115, 0.085, 0.09, 0.085, 0.10, 0.085, 0.125)
_MIN_TABLE_WIDTH = 900


def _missing(row: dict, key: str) -> bool:
    if key == "name":
        return False
    if key == "ytd":
        return row.get("ytd") is None
    if is_not_applicable(row):
        return True
    return row.get(key) is None


def format_cell(row: dict | None, key: str) -> str:
    """纯文本（测试/无障碍/DisplayRole 用）；绘制由 delegate 负责颜色与徽标。"""
    row = row or {}
    if key == "name":
        return str(row.get("name") or row.get("code") or "—")
    if key == "pe":
        return "—" if _missing(row, "pe") else fmt_num(row.get("pe"))
    if key == "pb":
        return "—" if _missing(row, "pb") else fmt_num(row.get("pb"))
    if key == "pe_pct":
        return "—" if _missing(row, "pe_pct") else fmt_pct(row.get("pe_pct"))
    if key == "pb_pct":
        return "—" if _missing(row, "pb_pct") else fmt_pct(row.get("pb_pct"))
    if key == "xilv":
        return "—" if _missing(row, "xilv") else fmt_dividend(row.get("xilv"))
    if key == "xilv_pct":
        return "—" if _missing(row, "xilv_pct") else fmt_pct(row.get("xilv_pct"))
    if key == "roe":
        return "—" if _missing(row, "roe") else fmt_roe(row.get("roe"))
    if key == "ytd":
        return fmt_ytd(row.get("ytd"))[0]
    return "—"


def row_tooltip(row: dict | None, key: str) -> str:
    row = row or {}
    if not row or row.get("kind") == "empty":
        return ""
    if key != "name":
        return ""
    lines = []
    kind = str(row.get("kind") or "index")
    if kind == "portfolio":
        if is_self_calc_row(row):
            detail = row.get("valuation_detail") or {}
            lines.append("组合估值：本地个股自算聚合（PE/PB 加权调和平均，ROE/股息率加权平均；"
                         "亏损/净资产为负成员在对应指标剔除并重新归一权重）")
            lines.append(f"PE 有效 {detail.get('pe_count', 0)} 只 · "
                         f"PB 有效 {detail.get('pb_count', 0)} 只 · "
                         f"股息率有效 {detail.get('xilv_count', 0)} 只 · "
                         f"截至 {row.get('update_time') or '—'}")
            lines.append(f"组合自算历史 {int(detail.get('history_n') or 0)} 日 · "
                         "分位按组合自身自算历史重算（≥20 个交易日后展示），不与外部指数分位混排")
        else:
            lines.append("用户自建组合：暂无本地自算估值数据（需补不复权日线、季度财报与分红底稿）")
    elif kind == "watch":
        if is_self_calc_row(row):
            detail = row.get("valuation_detail") or {}
            lines.append("自选估值：本地个股自算（PE TTM / PB LF / ROE 最新报告期 / 股息率近12月）")
            lines.append(f"估值日 {row.get('update_time') or '—'} · "
                         f"报告期 {detail.get('report_date') or '—'} · "
                         f"自算历史 {int(detail.get('history_n') or 0)} 日")
            if detail.get("reason"):
                lines.append(str(detail.get("reason")))
        else:
            lines.append("来自现有自选股列表：暂无本地自算估值数据（需补不复权日线、季度财报与分红底稿）")
    else:
        band = valuation_band(row)
        m = {"pe": "PE", "pb": "PB", "xilv": "股息率"}[main_metric(row)]
        pct_key = {"pe": "pe_pct", "pb": "pb_pct", "xilv": "xilv_pct"}[main_metric(row)]
        pct = row.get(pct_key)
        if row.get("not_applicable"):
            lines.append("该指数不适用 PE/PB 估值口径")
        elif pct is not None:
            lines.append(f"估值等级按主指标 {m} 分位 {float(pct):.2f}% 判定："
                         f"{BAND_LABELS.get(band, band)}")
        if row.get("recommand") == "pb":
            lines.append("荐PB：参考站经验标记，该行业/指数更适合看 PB")
        elif row.get("recommand") == "xilv":
            lines.append("荐股息：参考站经验标记，该指数更适合看股息率")
        if row.get("insufficient"):
            start = str(row.get("start_date") or "—")
            lines.append(f"数据不足十年，起始于 {start}")
        if row.get("stale") and row.get("update_time"):
            lines.append(f"数据陈旧：更新于 {row.get('update_time')}")
        src = row.get("pct_source")
        if isinstance(src, dict) and src:
            main = main_metric(row)
            if src.get(main) == "snapshot_fallback":
                lines.append("本地历史重算与快照分位差超限（>5pp），已回退快照分位")
            elif src.get(main) == "snapshot":
                lines.append("本地暂无可用历史，分位使用快照值")
        label = str(row.get("primary_source_label") or "").strip()
        if label:
            ps = row.get("primary_state") or {}
            line = f"主源：{label}"
            if row.get("primary_source") == "self_calc":
                line += "（本地自算提供主值，外部源每日校验/兜底；分位沿用本地历史底稿）"
            elif row.get("primary_fallback") == "auto_fallback":
                line += "（自算校验异常，已自动回退外部源）"
            elif row.get("primary_fallback") in ("self_lag", "self_missing"):
                line += "（自算最新值滞后/缺失，临时沿用外部源）"
            if ps.get("switch_date"):
                line += f" · 切换日 {ps.get('switch_date')}"
            lines.append(line)
    return "\n".join(lines)


class IndexValuationTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._columns = COLUMNS
        self._all_rows: list[dict] = []
        self._rows: list[dict] = []
        self._query = ""
        self._sort_key = "pe_pct"
        self._sort_asc = True
        self._empty_text = "尚未更新指数估值数据，请点击右上角「更新数据」"
        self._category = "jx"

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
        spec = self._columns[col]
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.ToolTipRole:
            return row_tooltip(row, spec.key)
        if role == Qt.ItemDataRole.DisplayRole:
            if row.get("kind") == "empty":
                return str(row.get("text") or "")
            return format_cell(row, spec.key)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if row.get("kind") == "empty":
                return int(Qt.AlignmentFlag.AlignCenter)
            if spec.align == "right":
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        row = self._rows[index.row()]
        if row.get("kind") == "empty":
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    # ---- accessors ----
    def columns(self) -> tuple[ColumnSpec, ...]:
        return self._columns

    def column_spec(self, col: int) -> ColumnSpec:
        return self._columns[col]

    def row_at(self, row: int) -> dict | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def data_rows(self) -> list[dict]:
        return [r for r in self._rows if r.get("kind") != "empty"]

    def all_rows(self) -> list[dict]:
        return list(self._all_rows)

    def sort_key(self) -> str:
        return self._sort_key

    def sort_asc(self) -> bool:
        return self._sort_asc

    def color_anchor(self) -> str | None:
        return color_anchor_for_sort(self._sort_key)

    def category(self) -> str:
        return self._category

    # ---- data/state API ----
    def set_category(self, key: str) -> None:
        self._category = str(key or "")

    def set_empty_text(self, text: str) -> None:
        text = str(text or "")
        if text != self._empty_text:
            self._empty_text = text
            if any(r.get("kind") == "empty" for r in self._rows):
                self._rebuild()

    def set_rows(self, rows, category: str | None = None) -> None:
        if category is not None:
            self._category = str(category or "")
        self._all_rows = [dict(r) for r in (rows or []) if isinstance(r, dict)]
        self._rebuild()

    def set_query(self, query: str) -> None:
        q = str(query or "").strip()
        if q == self._query:
            return
        self._query = q
        self._rebuild()

    def set_sort(self, key: str, ascending: bool) -> None:
        key = str(key or "pe_pct")
        ascending = bool(ascending)
        if key == self._sort_key and ascending == self._sort_asc:
            return
        valid = {c.key for c in self._columns if c.sortable}
        if key not in valid:
            return
        self._sort_key = key
        self._sort_asc = ascending
        self._rebuild()

    def _rebuild(self) -> None:
        self.beginResetModel()
        filtered = filter_rows(self._all_rows, self._query)
        ordered = sort_rows(filtered, self._sort_key, self._sort_asc)
        if not ordered:
            if self._query:
                text = "没有匹配的指数" if self._category not in ("zx", "zuhe") \
                    else "没有匹配的条目"
            else:
                text = self._empty_text
            self._rows = [{"kind": "empty", "text": text}]
        else:
            self._rows = ordered
        self.endResetModel()


class IndexValDelegate(QStyledItemDelegate):
    def __init__(self, view: "IndexValTableView", parent=None):
        super().__init__(parent)
        self._view = view

    # ---- paint helpers ----
    @staticmethod
    def _text(p: QPainter, rect: QRectF, text: str, font, color, align: int) -> None:
        p.setFont(font)
        p.setPen(QPen(color if isinstance(color, QColor) else to_qcolor(color)))
        p.drawText(rect, align, str(text or ""))

    @staticmethod
    def _badge(p: QPainter, rect: QRectF, text: str, *, bg: QColor, border: QColor,
               fg: QColor, font, radius: float = 4.0) -> None:
        p.setPen(QPen(border, 1))
        p.setBrush(bg)
        p.drawRoundedRect(rect, radius, radius)
        p.setFont(font)
        p.setPen(QPen(fg))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), text)

    def _paint_name(self, p: QPainter, rect: QRectF, row: dict) -> None:
        t = theme_tokens()
        kind = str(row.get("kind") or "index")
        band = valuation_band(row)
        # 行高 62：line1(6..24) / line2(25..38) / line3(40..57)
        content = rect.adjusted(14, 0, -10, 0)
        x0, w = content.left(), content.width()

        # ---- line 1: 名称 + * + 荐PB/荐股息 ----
        y1 = rect.top() + 6.0
        h1 = 19.0
        name_font = ui_font(13, bold=True)
        fm_name = QFontMetrics(name_font)
        star_text = "*" if row.get("insufficient") else ""
        star_font = ui_font(12, bold=True)
        star_w = QFontMetrics(star_font).horizontalAdvance("*") if star_text else 0
        rec_text = ""
        if row.get("recommand") == "pb":
            rec_text = "荐PB"
        elif row.get("recommand") == "xilv":
            rec_text = "荐股息"
        rec_font = ui_font(10, bold=True)
        rec_w = (QFontMetrics(rec_font).horizontalAdvance(rec_text) + 10) if rec_text else 0
        gap = 5.0
        avail = w - (star_w + 3 if star_text else 0) - (rec_w + gap if rec_text else 0)
        name = str(row.get("name") or row.get("code") or "")
        elided = fm_name.elidedText(name, Qt.TextElideMode.ElideRight, max(1, int(avail)))
        name_w = fm_name.horizontalAdvance(elided)
        self._text(p, QRectF(x0, y1, name_w + 2, h1), elided, name_font,
                   to_qcolor(t.text), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
        x = x0 + name_w + 3
        if star_text:
            self._text(p, QRectF(x, y1, star_w + 2, h1), "*", star_font,
                       to_qcolor(t.warning),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
            x += star_w + 3
        if rec_text:
            rec_bg = to_qcolor(t.accent_soft)
            rec_border = to_qcolor(t.accent_border)
            self._badge(p, QRectF(x, y1 + 2, rec_w, 15), rec_text,
                        bg=rec_bg, border=rec_border, fg=to_qcolor(t.accent), font=rec_font)

        # ---- line 2: 代码 ----
        y2 = rect.top() + 25.0
        code = str(row.get("code") or "")
        self._text(p, QRectF(x0, y2, w, 13.0), code, ui_font(10),
                   to_qcolor(t.faint),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))

        # ---- line 3: 等级标签 + 状态说明 ----
        y3 = rect.top() + 40.0
        tag_text = BAND_LABELS.get(band, band)
        tag_font = ui_font(10, bold=True)
        fm_tag = QFontMetrics(tag_font)
        tag_w = fm_tag.horizontalAdvance(tag_text) + 12.0
        tag_rect = QRectF(x0, y3, tag_w, 17.0)
        self._badge(p, tag_rect, tag_text, bg=band_soft_qcolor(band, t),
                    border=band_soft_qcolor(band, t),
                    fg=to_qcolor(band_color(band, t)), font=tag_font)
        note = ""
        note_color = t.faint
        if row.get("stale") and row.get("update_time"):
            note = f"更新于 {row.get('update_time')}"
            note_color = t.warning
        elif kind == "portfolio":
            if is_self_calc_row(row):
                detail = row.get("valuation_detail") or {}
                pct_n = int(detail.get("pe_count") or 0)
                note = f"{int(row.get('members') or 0)} 只成分 · 自算估值（PE {pct_n} 只有效）"
            else:
                note = f"{int(row.get('members') or 0)} 只成分 · 自算数据未齐"
        elif kind == "watch":
            if is_self_calc_row(row):
                note = "本地自算估值" + (f" · {row.get('update_time')}"
                                       if row.get("update_time") else "")
            else:
                note = "自算数据未齐（需不复权日线+财报）"
        if note:
            nx = x0 + tag_w + 5.0
            nw = max(1.0, content.right() - nx)
            nf = ui_font(10)
            elided_note = QFontMetrics(nf).elidedText(note, Qt.TextElideMode.ElideRight,
                                                      int(nw))
            self._text(p, QRectF(nx, y3 - 1, nw, 18.0), elided_note, nf,
                       to_qcolor(note_color),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))

    def _paint_cell(self, p: QPainter, rect: QRectF, row: dict, spec: ColumnSpec) -> None:
        t = theme_tokens()
        key = spec.key
        if spec.kind == "name":
            self._paint_name(p, rect, row)
            return
        # 右侧数值单元格
        content = rect.adjusted(6, 0, -12, 0)
        align = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        font = ui_font(12)
        color = to_qcolor(t.text_secondary)
        badge_style = None   # (bg, border, fg, font)

        if key in ("pe", "pb"):
            if _missing(row, key):
                text, color, font = "—", to_qcolor(t.faint), font
            else:
                text = fmt_num(row.get(key))
                strong = main_metric(row) == key and not is_not_applicable(row)
                font = ui_font(12, bold=strong)
                color = to_qcolor(t.text)
                badge_style = None
        elif key == "xilv":
            if _missing(row, key):
                text, color = "—", to_qcolor(t.faint)
            else:
                text = fmt_dividend(row.get(key))
                strong = main_metric(row) == "xilv" and not is_not_applicable(row)
                font = ui_font(12, bold=strong)
                color = to_qcolor(t.text)
        elif key in ("pe_pct", "pb_pct", "xilv_pct"):
            if _missing(row, key):
                text, color = "—", to_qcolor(t.faint)
            else:
                text = fmt_pct(row.get(key))
                band = metric_cell_band(row, key, self._view.model().color_anchor())
                if band:
                    color = to_qcolor(band_color(band, t))
                    font = ui_font(12, bold=True)
                else:
                    color = to_qcolor(t.text_secondary)
                    font = ui_font(12)
        elif key == "roe":
            if _missing(row, key):
                text, color = "—", to_qcolor(t.faint)
            else:
                text = fmt_roe(row.get(key))
                color = to_qcolor(t.text)
        elif key == "ytd":
            text, tone = fmt_ytd(row.get("ytd"))
            if tone == "na":
                color = to_qcolor(t.faint)
            elif tone == "up":
                color = to_qcolor(t.positive)
                font = ui_font(12, bold=True)
            elif tone == "down":
                color = to_qcolor(t.negative)
                font = ui_font(12, bold=True)
            else:
                color = to_qcolor(t.muted)
        else:
            text = "—"

        self._text(p, content, text, font, color, align)

    # ---- Qt paint ----
    def paint(self, p: QPainter, option, index) -> None:  # noqa: N802
        model = index.model()
        row = model.row_at(index.row())
        if row is None:
            return
        rect = QRectF(option.rect)
        t = theme_tokens()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if row.get("kind") == "empty":
            p.fillRect(rect, to_qcolor(t.surface))
            self._text(p, rect, str(row.get("text") or ""), ui_font(12),
                       to_qcolor(t.muted), int(Qt.AlignmentFlag.AlignCenter))
            p.restore()
            return

        band = valuation_band(row)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = (self._view is not None and
                 self._view.hover_row() == index.row())
        if selected:
            p.fillRect(rect, to_qcolor(t.row_selected))
        elif hover:
            p.fillRect(rect, to_qcolor(t.row_hover))
        else:
            heat = heat_qcolor(band, t)
            if heat.alpha() > 0:
                p.fillRect(rect, heat)

        sep = to_qcolor(t.border)
        sep.setAlphaF(0.55)
        p.setPen(QPen(sep, 1))
        p.drawLine(QPointF(rect.left(), rect.bottom()),
                   QPointF(rect.right(), rect.bottom()))
        if selected and index.column() == 0:
            p.fillRect(QRectF(rect.left(), rect.top(), 3, rect.height()),
                       to_qcolor(t.accent))

        spec = model.column_spec(index.column())
        self._paint_cell(p, rect, row, spec)
        p.restore()


class IndexValHeaderView(QHeaderView):
    """自定义表头：数字右对齐、当前排序列 accent 高亮 + ▲/▼、无竖线。"""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        self.setFixedHeight(34)

    def paintSection(self, painter: QPainter, rect, logicalIndex: int) -> None:  # noqa: N802
        t = theme_tokens()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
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
        if spec is None:
            painter.restore()
            return
        sorted_col = False
        asc = True
        if hasattr(model, "sort_key"):
            try:
                sorted_col = model.sort_key() == spec.key
                asc = bool(model.sort_asc())
            except Exception:  # noqa: BLE001
                sorted_col, asc = False, True
        font = ui_font(11, bold=sorted_col)
        fm = QFontMetrics(font)
        label = spec.label
        label_w = fm.horizontalAdvance(label)
        arrow = ""
        arrow_font = ui_font(9, bold=True)
        arrow_w = 0.0
        if sorted_col and spec.sortable:
            arrow = "▲" if asc else "▼"
            arrow_w = QFontMetrics(arrow_font).horizontalAdvance(arrow) + 2
        align_right = spec.align == "right"
        color = to_qcolor(t.accent if sorted_col else t.muted)
        if align_right:
            total = label_w + arrow_w
            x = rect.right() - 12.0 - total
            if x < rect.left() + 4:
                x = rect.left() + 4
            painter.setFont(font)
            painter.setPen(QPen(color))
            painter.drawText(QRectF(x, rect.top(), label_w + 2, rect.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             label)
            if arrow:
                painter.setFont(arrow_font)
                painter.setPen(QPen(to_qcolor(t.accent)))
                painter.drawText(QRectF(x + label_w + 2, rect.top(), arrow_w + 2, rect.height()),
                                 int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                                 arrow)
        else:
            painter.setFont(font)
            painter.setPen(QPen(color))
            painter.drawText(QRectF(rect.left() + 14, rect.top(),
                                    rect.width() - 18, rect.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             label)
        painter.restore()


class IndexValTableView(QTableView):
    row_clicked = pyqtSignal(dict)
    sort_changed = pyqtSignal(str, bool)

    def __init__(self, model: IndexValuationTableModel, parent=None):
        super().__init__(parent)
        self._hover_row = -1
        self.setObjectName("IdxTable")
        self.setShowGrid(False)
        self.setFrameShape(QTableView.Shape.NoFrame)
        self.setHorizontalHeader(IndexValHeaderView(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(False)
        for i in range(model.columnCount()):
            self.horizontalHeader().setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
        self.setItemDelegate(IndexValDelegate(self, self))
        self.setModel(model)
        self.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self.clicked.connect(self._on_clicked)
        model.modelReset.connect(self._after_reset)
        self.setMinimumHeight(320)
        self.setStyleSheet("QTableView#IdxTable { background: transparent; border: none;"
                           " outline: 0; gridline-color: transparent; }"
                           "QTableView#IdxTable::item { border: none; }")
        self._apply_col_widths()
        self._after_reset()

    def _on_header_clicked(self, col: int) -> None:
        model = self.model()
        try:
            spec = model.column_spec(col)
        except Exception:  # noqa: BLE001
            return
        if not spec.sortable:
            return
        if model.sort_key() == spec.key:
            asc = not model.sort_asc()
        else:
            asc = default_sort_dir(spec.key)
        model.set_sort(spec.key, asc)
        self.sort_changed.emit(spec.key, asc)

    def _on_clicked(self, index) -> None:
        if not index.isValid():
            return
        row = self.model().row_at(index.row())
        if not row or row.get("kind") == "empty":
            return
        self.row_clicked.emit(dict(row))

    def _after_reset(self) -> None:
        model = self.model()
        self.clearSpans()
        total_h = 0
        for r in range(model.rowCount()):
            row = model.row_at(r) or {}
            if row.get("kind") == "empty":
                self.setRowHeight(r, 56)
                self.setSpan(r, 0, 1, model.columnCount())
                total_h += 56
            else:
                self.setRowHeight(r, ROW_HEIGHT)
                total_h += ROW_HEIGHT
        self._hover_row = -1
        self.horizontalHeader().viewport().update()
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

    def viewportEvent(self, event) -> bool:  # noqa: N802
        return super().viewportEvent(event)

    def _apply_col_widths(self) -> None:
        model = self.model()
        if model is None:
            return
        total = max(float(_MIN_TABLE_WIDTH), float(self.viewport().width() or 0))
        widths = []
        acc = 0
        for i, ratio in enumerate(_COL_RATIOS):
            if i == len(_COL_RATIOS) - 1:
                w = int(total - acc)
            else:
                w = int(total * ratio)
                acc += w
            widths.append(max(40, w))
        for i, w in enumerate(widths):
            if i < model.columnCount():
                self.setColumnWidth(i, int(w))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_col_widths()

    def refresh_views(self) -> None:
        self.horizontalHeader().viewport().update()
        self.viewport().update()

    def refresh_page(self) -> None:
        self.refresh_views()
