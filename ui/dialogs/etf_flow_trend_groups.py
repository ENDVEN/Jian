"""国家队跟踪 · 资金走势分组编辑弹窗（M2 ②）。

分组构成必须用户可选、可增删改，并持久化到 `etf_flow_trend_groups.json`：
- 每个分组可改名、删除、勾选/取消池内 ETF 成分；
- 支持新建分组与恢复默认；颜色/线型按 token 循环分配（预留后续自定义扩展）。
"""
from __future__ import annotations

import copy

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QMessageBox, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

from data.etf_flow_contracts import (TREND_GROUP_COLORS, TREND_GROUP_DASHES,
                                     default_trend_groups,
                                     normalize_trend_groups)
from data.etf_flow_store import save_trend_groups
from ui.theme import theme_tokens
from ui.widgets.etf_flow_parts import qss_color

__all__ = ["TrendGroupEditDialog", "build_trend_groups_qss"]


def build_trend_groups_qss(tokens=None) -> str:
    t = tokens or theme_tokens()
    c = {k: qss_color(v) for k, v in t.as_dict().items() if isinstance(v, str)}
    return f"""
QDialog {{ background: {c['bg']}; }}
QLabel#TrendDlgTitle {{ font-size: 16px; font-weight: 700; color: {c['text']}; }}
QLabel#TrendDlgHint {{ font-size: 11.5px; color: {c['muted']}; }}
QFrame#TrendGroupCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLineEdit#TrendGroupName {{ background: {c['surface_alt']}; border: 1px solid {c['border']};
    border-radius: 7px; padding: 4px 8px; font-size: 12px; font-weight: 700; color: {c['text']}; }}
QLineEdit#TrendGroupName:focus {{ border-color: {c['accent_border']}; }}
QPushButton#TrendCodeChip {{ background: {c['surface']}; color: {c['muted']}; border: 1px solid {c['border']};
    border-radius: 6px; padding: 3px 7px; font-size: 11px; font-weight: 600; }}
QPushButton#TrendCodeChip:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QPushButton#TrendCodeChip:checked {{ background: {c['accent_soft']}; color: {c['accent']};
    border: 1px solid {c['accent_border']}; font-weight: 700; }}
QPushButton#TrendDlgPrimary {{ background: {c['accent']}; color: {c['on_accent']}; border: 1px solid {c['accent']};
    border-radius: 8px; padding: 7px 16px; font-size: 12.5px; font-weight: 600; }}
QPushButton#TrendDlgPrimary:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; }}
QPushButton#TrendDlgGhost {{ background: {c['surface']}; color: {c['text_secondary']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 6px 12px;
    font-size: 12px; font-weight: 600; }}
QPushButton#TrendDlgGhost:hover {{ border-color: {c['accent_border']}; color: {c['accent']}; }}
QScrollArea#TrendScroll {{ background: transparent; border: none; }}
QWidget#TrendScrollBody {{ background: transparent; }}
"""


class TrendGroupEditDialog(QDialog):
    def __init__(self, groups=None, pool=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("编辑资金走势分组")
        self.setMinimumSize(760, 600)
        self.setStyleSheet(build_trend_groups_qss())
        self._pool = [dict(e) for e in (pool or []) if isinstance(e, dict)
                      and e.get("symbol")]
        raw = groups if groups is not None else default_trend_groups()
        self._groups = normalize_trend_groups(copy.deepcopy(raw))
        self._saved: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)
        title = QLabel("编辑资金走势分组")
        title.setObjectName("TrendDlgTitle")
        root.addWidget(title)
        hint = QLabel(
            "分组构成由用户决定：点击代码切换成分，可改名/删除/新建分组；"
            "保存后写入 etf_flow_trend_groups.json，图表按新配置实时重算。")
        hint.setObjectName("TrendDlgHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("TrendScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.host = QWidget()
        self.host.setObjectName("TrendScrollBody")
        self.list_lay = QVBoxLayout(self.host)
        self.list_lay.setContentsMargins(0, 0, 4, 0)
        self.list_lay.setSpacing(8)
        self.scroll.setWidget(self.host)
        root.addWidget(self.scroll, 1)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_add = QPushButton("＋ 新建分组")
        self.btn_reset = QPushButton("恢复默认")
        for b in (self.btn_add, self.btn_reset):
            b.setObjectName("TrendDlgGhost")
            bar.addWidget(b)
        bar.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("TrendDlgGhost")
        self.btn_save = QPushButton("保存")
        self.btn_save.setObjectName("TrendDlgPrimary")
        bar.addWidget(self.btn_cancel)
        bar.addWidget(self.btn_save)
        root.addLayout(bar)
        self.btn_add.clicked.connect(self._add_group)
        self.btn_reset.clicked.connect(self._reset)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save.clicked.connect(self._save)
        self._rebuild()

    def _clear(self) -> None:
        while self.list_lay.count():
            item = self.list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _rebuild(self) -> None:
        t = theme_tokens()
        self._clear()
        if not self._groups:
            empty = QLabel("暂无分组，点击「新建分组」开始；也可点「恢复默认」。")
            empty.setObjectName("TrendDlgHint")
            self.list_lay.addWidget(empty)
        for g in self._groups:
            card = QFrame()
            card.setObjectName("TrendGroupCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(7)
            head = QHBoxLayout()
            head.setSpacing(8)
            dot = QLabel()
            dot.setFixedSize(10, 10)
            color = getattr(t, str(g.get("color_token") or "chart_1"), t.chart_1)
            dot.setStyleSheet(
                f"background:{qss_color(color)}; border-radius:5px; border:none;")
            head.addWidget(dot)
            name_edit = QLineEdit(str(g.get("name") or ""))
            name_edit.setObjectName("TrendGroupName")
            name_edit.setMinimumWidth(160)
            name_edit.setMaximumWidth(240)
            name_edit.setToolTip("分组名称（可修改）")
            head.addWidget(name_edit)
            cnt = QLabel(f"{len(g.get('codes') or [])} 只")
            cnt.setObjectName("TrendDlgHint")
            head.addWidget(cnt)
            head.addStretch(1)
            btn_del = QPushButton("删除分组")
            btn_del.setObjectName("TrendDlgGhost")
            head.addWidget(btn_del)
            cl.addLayout(head)

            grid_wrap = QWidget()
            grid = QGridLayout(grid_wrap)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(5)
            codes = list(g.get("codes") or [])
            for idx, p in enumerate(self._pool):
                code = str(p.get("symbol") or "")
                btn = QPushButton(code)
                btn.setObjectName("TrendCodeChip")
                btn.setCheckable(True)
                btn.setChecked(code in codes)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setToolTip(f"{code} {p.get('name') or ''}")
                grid.addWidget(btn, idx // 6, idx % 6)
                btn.toggled.connect(
                    lambda checked, gg=g, c=code, lbl=cnt: self._toggle_code(gg, c, checked, lbl))
            cl.addWidget(grid_wrap)
            name_edit.textChanged.connect(
                lambda text, gg=g: gg.__setitem__("name", str(text or "").strip()))
            btn_del.clicked.connect(lambda _checked=False, gg=g: self._remove_group(gg))
            self.list_lay.addWidget(card)
        self.list_lay.addStretch(1)

    def _toggle_code(self, group: dict, code: str, checked: bool, count_label: QLabel) -> None:
        codes = list(group.get("codes") or [])
        if checked:
            if code not in codes:
                codes.append(code)
        else:
            codes = [c for c in codes if c != code]
        group["codes"] = codes
        if count_label is not None:
            count_label.setText(f"{len(codes)} 只")

    def _remove_group(self, group: dict) -> None:
        self._groups = [g for g in self._groups if g is not group]
        self._rebuild()

    def _add_group(self) -> None:
        n = len(self._groups) + 1
        used_keys = {str(g.get("key") or "") for g in self._groups}
        key = f"group_{n}"
        while key in used_keys:
            n += 1
            key = f"group_{n}"
        self._groups.append({
            "key": key,
            "name": f"自定义分组 {n}",
            "codes": [],
            "color_token": TREND_GROUP_COLORS[(n - 1) % len(TREND_GROUP_COLORS)],
            "dash": TREND_GROUP_DASHES[(n - 1) % len(TREND_GROUP_DASHES)],
        })
        self._rebuild()

    def _reset(self) -> None:
        self._groups = default_trend_groups()
        self._rebuild()

    def _save(self) -> None:
        clean = normalize_trend_groups(self._groups)
        if not clean:
            QMessageBox.warning(self, "分组为空", "至少保留一个分组。")
            return
        if not save_trend_groups(clean):
            QMessageBox.warning(self, "保存失败", "写入 etf_flow_trend_groups.json 失败。")
            return
        self._saved = clean
        self.accept()

    def saved_groups(self) -> list[dict]:
        return copy.deepcopy(self._saved)
