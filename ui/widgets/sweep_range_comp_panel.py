"""区间详情 · 组合成分页（2026-12-16）。

左侧：摘要 chips + 图例 + 选中详情条 + 成分时间轴；
右侧：调仓记录列表（旧记录缺年份诚实标注）。
数据装载/覆盖计算由弹窗调用 `core.portfolio_coverage` 后传入。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel,
                             QScrollArea, QVBoxLayout, QWidget)

from ui.widgets.sweep_comp_timeline import CompositionTimeline
from ui.widgets.sweep_range_style import clear_layout, dot_html, fmt_change_items


class RangeCompPanel(QWidget):
    member_selected = pyqtSignal(str)
    only_missing_toggled = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 10, 22, 8)
        lay.setSpacing(12)
        # 左卡
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 10)
        cl.setSpacing(6)
        head = QHBoxLayout()
        hv = QVBoxLayout()
        hv.setSpacing(2)
        t = QLabel("组合成分时间轴")
        t.setObjectName("CardTitle")
        hv.addWidget(t)
        s = QLabel("当前成分快照 · 横条 = 本机日线覆盖 · 叠加当前样本内/外区间")
        s.setObjectName("CardSub")
        hv.addWidget(s)
        head.addLayout(hv, 1)
        self.chk_only_missing = QCheckBox("只看区间内缺数据")
        self.chk_only_missing.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_only_missing.toggled.connect(self.only_missing_toggled)
        head.addWidget(self.chk_only_missing, 0, Qt.AlignmentFlag.AlignTop)
        cl.addLayout(head)
        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self.comp_chips: dict[str, QLabel] = {}
        for key in ("组合", "成分", "现金", "权重", "创建", "调仓"):
            lbl = QLabel(f"{key} —")
            lbl.setObjectName("Chip")
            self.comp_chips[key] = lbl
            chips_row.addWidget(lbl)
        chips_row.addStretch(1)
        cl.addLayout(chips_row)
        self.comp_legend = QLabel("")
        self.comp_legend.setObjectName("Legend")
        cl.addWidget(self.comp_legend)
        self.comp_detail = QLabel("")
        self.comp_detail.setObjectName("CompDetail")
        self.comp_detail.setWordWrap(True)
        self.comp_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.comp_detail.setVisible(False)
        cl.addWidget(self.comp_detail)
        self.comp_timeline = CompositionTimeline()
        self.comp_timeline.member_selected.connect(self.member_selected)
        cl.addWidget(self.comp_timeline, 1)
        note = QLabel("诚实边界：只展示当前成分快照与本地日线覆盖，不还原历史权重；"
                      "旧调仓记录只有月-日、缺年份，不强行画到多年时间轴上。"
                      "横条为红色斜纹 = 区间内缺数据（不补 0）。")
        note.setObjectName("Note")
        note.setWordWrap(True)
        cl.addWidget(note)
        lay.addWidget(card, 1)
        # 右卡：调仓记录
        rec_card = QFrame()
        rec_card.setObjectName("Card")
        rec_card.setFixedWidth(300)
        rl = QVBoxLayout(rec_card)
        rl.setContentsMargins(12, 10, 12, 10)
        rl.setSpacing(6)
        rh = QHBoxLayout()
        rt = QLabel("调仓记录")
        rt.setObjectName("CardTitle")
        rh.addWidget(rt)
        self.lbl_rec_count = QLabel("—")
        self.lbl_rec_count.setObjectName("Chip")
        rh.addWidget(self.lbl_rec_count)
        rh.addStretch(1)
        rl.addLayout(rh)
        rscroll = QScrollArea()
        rscroll.setWidgetResizable(True)
        rscroll.setFrameShape(QFrame.Shape.NoFrame)
        rscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rscroll.setStyleSheet("QScrollArea { background: transparent; }")
        self.rec_host = QWidget()
        self.rec_host.setStyleSheet("background: transparent;")
        self.rec_layout = QVBoxLayout(self.rec_host)
        self.rec_layout.setContentsMargins(0, 0, 2, 0)
        self.rec_layout.setSpacing(6)
        rscroll.setWidget(self.rec_host)
        rl.addWidget(rscroll, 1)
        lay.addWidget(rec_card)

    def only_missing(self) -> bool:
        return bool(self.chk_only_missing.isChecked())

    def update_meta(self, portfolio) -> None:
        p = portfolio if isinstance(portfolio, dict) else {}
        members = p.get("members") or []
        changes = p.get("changes") or []
        vals = {
            "组合": f"组合 {p.get('name') or '—'}",
            "成分": f"成分 {len(members)} 只",
            "现金": f"现金 {float(p.get('cash') or 0):g}%",
            "权重": f"权重 {p.get('weight_mode') or '—'}",
            "创建": f"创建 {str(p.get('created_at') or '—')[:10]}",
            "调仓": f"调仓 {len(changes)} 条",
        }
        for k, lbl in self.comp_chips.items():
            lbl.setText(vals.get(k, k))

    def set_view(self, rows, calendar, events, selection, selected=None) -> None:
        self._last = (rows, calendar, events, selection)
        self.comp_timeline.set_data(rows, calendar, events, selection)
        self.comp_timeline.set_selected(selected)

    def set_legend(self, text: str) -> None:
        self.comp_legend.setText(text)

    def set_selected(self, symbol) -> None:
        self.comp_timeline.set_selected(symbol)

    def set_detail(self, text: str, visible: bool) -> None:
        self.comp_detail.setText(text)
        self.comp_detail.setVisible(bool(visible))

    def set_records(self, changes) -> None:
        clear_layout(self.rec_layout)
        self.lbl_rec_count.setText(f"{len(changes)} 条")
        for c in reversed(changes):
            item = QFrame()
            item.setObjectName("RecItem")
            lay = QVBoxLayout(item)
            lay.setContentsMargins(0, 7, 0, 7)
            lay.setSpacing(2)
            stamp = str(c.get("at_iso") or "")[:16] if c.get("dated") else str(c.get("at") or "—")
            title = "从自选股组导入" if c.get("kind") == "import" else "编辑成分"
            tag = " · 旧记录 · 缺年份" if c.get("legacy") else ""
            date_lbl = QLabel(f"{stamp}{tag}")
            date_lbl.setObjectName("RecDate")
            lay.addWidget(date_lbl)
            items = fmt_change_items(c)
            body_txt = f"<b>{title}</b>" + (f"<br>{' · '.join(items)}" if items else "")
            body = QLabel(body_txt)
            body.setObjectName("RecBody")
            body.setWordWrap(True)
            body.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(body)
            if c.get("legacy"):
                note = QLabel("旧版只保存月-日；未强行放到多年时间轴上（不猜年份）。")
                note.setObjectName("RecNote")
                note.setWordWrap(True)
                lay.addWidget(note)
            self.rec_layout.addWidget(item)
        if not changes:
            empty = QLabel("还没有调仓记录")
            empty.setObjectName("Note")
            self.rec_layout.addWidget(empty)
        self.rec_layout.addStretch(1)


__all__ = ["RangeCompPanel"]
