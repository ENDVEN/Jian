"""区间详情 · 右侧自动切块预设面板（2026-12-16）。

- 三类口径（震荡→震荡 / 上涨→下跌 / 下跌→上涨）；每类默认最近 2 条 + 「更多…」；
- 单类最多展示 10 条（`MAX_PRESETS_PER_KIND`）；
- 含「⟳ 重新切块」、切块回执 `recut_label`、缺指数时的「⬇ 下载上证指数」按钮。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

from core.index_regimes import MAX_PRESETS_PER_KIND, presets_of_kind
from ui.widgets.sweep_range_style import PresetButton, clear_layout, dot_html

_GROUP_ORDER = (
    ("sideways>sideways", "震荡 → 震荡 · 常态", "#64748b",
     "同样环境、不同时点，最贴近平时"),
    ("up>down", "上涨 → 下跌 · 压力测试", "#2f7b62",
     "牛市里赚钱的参数，熊市还灵吗"),
    ("down>up", "下跌 → 上涨 · 反转测试", "#a5453d",
     "熊市里扛住的参数，反弹时先起来吗"),
)


class PresetPanel(QFrame):
    preset_picked = pyqtSignal(object)
    recut_requested = pyqtSignal()
    fetch_index_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setFixedWidth(334)
        self._expanded: set[str] = set()
        self._presets: list = []
        self._active = None
        self._used_fn = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        ph = QHBoxLayout()
        pt = QLabel("自动切块预设")
        pt.setObjectName("CardTitle")
        ph.addWidget(pt)
        tag = QLabel("懒人直接用")
        tag.setObjectName("Chip")
        ph.addWidget(tag)
        ph.addStretch(1)
        self.btn_recut = QPushButton("⟳ 重新切块")
        self.btn_recut.setObjectName("MiniBtn")
        self.btn_recut.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_recut.clicked.connect(self.recut_requested)
        ph.addWidget(self.btn_recut)
        lay.addLayout(ph)
        self.recut_label = QLabel("")
        self.recut_label.setObjectName("Note")
        self.recut_label.setWordWrap(True)
        self.recut_label.setVisible(False)
        lay.addWidget(self.recut_label)
        self.btn_fetch_index = QPushButton("⬇ 下载上证指数")
        self.btn_fetch_index.setObjectName("MiniBtn")
        self.btn_fetch_index.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fetch_index.setVisible(False)
        self.btn_fetch_index.clicked.connect(self.fetch_index_requested)
        lay.addWidget(self.btn_fetch_index)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        self.host = QWidget()
        self.host.setStyleSheet("background: transparent;")
        self._layout = QVBoxLayout(self.host)
        self._layout.setContentsMargins(0, 0, 2, 0)
        self._layout.setSpacing(3)
        scroll.setWidget(self.host)
        lay.addWidget(scroll, 1)
        note = QLabel("点一条 = 预览；拖动图上的手柄可自由调整。"
                      "样本外若已用过会在这里提示；每类最多显示最近 10 条。")
        note.setObjectName("Note")
        note.setWordWrap(True)
        lay.addWidget(note)

    def set_recut_receipt(self, msg: str, need_index: bool) -> None:
        self.recut_label.setText(msg)
        self.recut_label.setToolTip(msg)
        self.recut_label.setVisible(True)
        self.recut_label.setStyleSheet(
            "font-size:11.5px; padding:0 2px; color: "
            + ("#C62828" if need_index else "#2E7D32"))
        self.btn_fetch_index.setVisible(bool(need_index))

    def set_fetch_enabled(self, enabled: bool) -> None:
        self.btn_fetch_index.setEnabled(bool(enabled))

    def rebuild(self, presets, active, used_fn) -> None:
        self._presets = list(presets or [])
        self._active = active
        self._used_fn = used_fn
        clear_layout(self._layout)
        for key, title, color, sub in _GROUP_ORDER:
            all_rows = presets_of_kind(self._presets, key, limit=MAX_PRESETS_PER_KIND)
            if not all_rows:
                continue
            expanded = key in self._expanded
            rows = all_rows if expanded else all_rows[:2]
            gt = QLabel(dot_html(color, title))
            gt.setObjectName("PresetGroup")
            gt.setTextFormat(Qt.TextFormat.RichText)
            self._layout.addWidget(gt)
            gs = QLabel(sub)
            gs.setObjectName("PresetGroupSub")
            gs.setWordWrap(True)
            self._layout.addWidget(gs)
            for p in rows:
                used = int(used_fn(p.oos_start, p.oos_end) or 0) if callable(used_fn) else 0
                is_active = active is not None and active is p
                c = "#2856D8" if is_active else "#2C3A4D"
                sc = "#2856D8" if is_active else "#7E8998"
                used_html = (f' <span style="color:#8A5A16">（已用 {used} 次）</span>'
                             if used > 0 else "")
                title_html = f'<span style="color:{c};font-weight:600">{p.label}</span>{used_html}'
                dates_html = (f'<span style="color:{sc}">内 {p.is_start} → {p.is_end}</span><br>'
                              f'<span style="color:{sc}">外 {p.oos_start} → {p.oos_end}</span>')
                btn = PresetButton(title_html, dates_html, is_active)
                btn.setToolTip(f"{p.label}\n{p.is_start} ~ {p.is_end} 调 → "
                               f"{p.oos_start} ~ {p.oos_end} 验")
                btn.clicked.connect(lambda _c=False, row=p: self.preset_picked.emit(row))
                self._layout.addWidget(btn)
            if len(all_rows) > 2:
                more = QPushButton("收起" if expanded else f"更多…（共 {len(all_rows)} 条）")
                more.setObjectName("PresetMore")
                more.setCursor(Qt.CursorShape.PointingHandCursor)
                more.clicked.connect(lambda _c=False, k=key: self._toggle_group(k))
                self._layout.addWidget(more)
            if len(all_rows) >= MAX_PRESETS_PER_KIND:
                note = QLabel("每类最多显示最近 10 条")
                note.setObjectName("Note")
                self._layout.addWidget(note)
        if not self._presets:
            empty = QLabel("还没有切块预设 —— 点上方「⟳ 重新切块」生成；"
                           "或把左栏口径改成「按本机数据对折」。")
            empty.setObjectName("Note")
            empty.setWordWrap(True)
            self._layout.addWidget(empty)
        self._layout.addStretch(1)

    def _toggle_group(self, key: str) -> None:
        if key in self._expanded:
            self._expanded.remove(key)
        else:
            self._expanded.add(key)
        self.rebuild(self._presets, self._active, self._used_fn)


__all__ = ["PresetPanel"]
