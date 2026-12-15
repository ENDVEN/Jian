"""区间详情弹窗（2026-12-16 完全重做）。

视觉/交互对照 `design/2.28-range-detail/`：
- 大窗 + 自定义标题栏 + 可缩放（QSizeGrip）；
- 主图 = `RangePriceChart`（段起止日期直接标在图上、拖动选区手柄、自动预设保留）；
- 右侧预设 = `PresetPanel`（每类默认 2 条 + 「更多…」，单类最多 10 条 + 重新切块）；
- 组合模式 = `RangeCompPanel`（当前成分覆盖 + 缺口 + 调仓记录，点击行看详情）；
- 教学 = `GuideStrip` 顶部引导条 + `GuideOverlay`「？怎么用」（关闭 / 不再显示 + 二次确认）；
- 预览不改左栏；「应用区间」才 emit `interval_applied` 并关闭；取消/Esc 零副作用。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from PyQt6.QtCore import QEvent, QPoint, Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                             QSizeGrip, QStackedWidget, QVBoxLayout, QWidget)

from core.index_regimes import (IntervalPreset, index_close_from_lake, match_preset)
from core.portfolio_coverage import (build_coverage_rows, dated_change_events,
                                     missing_days, missing_ranges, normalize_changes)
from core.preferences import preferences
from data.sweep_archive import oos_key_of, strategy_fingerprint
from ui.widgets.styles import apply_ui_font
from ui.widgets.sweep_range_chart import RangePriceChart
from ui.widgets.sweep_range_comp_panel import RangeCompPanel
from ui.widgets.sweep_range_guide import GuideOverlay, GuideStrip
from ui.widgets.sweep_range_presets import PresetPanel
from ui.widgets.sweep_range_style import RANGE_QSS, dot_html, fmt_change_items

PREFS_KEY = "sweep_ui"
GUIDE_NEVER_KEY = "range_guide_never"
_KIND_SHORT = {"sideways>sideways": "震荡→震荡", "up>down": "上涨→下跌",
               "down>up": "下跌→上涨"}


class RangeDetailDialog(QDialog):
    """区间详情（新）。`page` = ParamSweepView（提供 lake/form/archive/组合上下文）。"""

    interval_applied = pyqtSignal(str, str, str, str)

    def __init__(self, page, parent=None):
        super().__init__(parent if parent is not None else page)
        self.page = page
        self._payload: dict | None = None
        self._closes = None
        self._presets: list[IntervalPreset] = []
        self._preview: tuple[str, str, str, str] = ("", "", "", "")
        self._applied: tuple[str, str, str, str] = ("", "", "", "")
        self._source_preset = None
        self._mode = "single"
        self._portfolio = None
        self._guide_min = False
        self._guide_never = self._load_guide_never()
        self._comp_loaded_for = None
        self._comp_base_rows: list[dict] = []
        self._comp_dates_map: dict = {}
        self._comp_calendar: list[str] = []
        self._comp_changes: list[dict] = []
        self._comp_selected: str | None = None
        self._drag_offset: QPoint | None = None
        self._status_msg = ""

        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self.setMinimumSize(960, 660)
        self.resize(1180, 820)
        self.setWindowTitle("区间详情")
        apply_ui_font(self)
        self.setStyleSheet(RANGE_QSS)
        self._build()
        self._sync_from_page()

    # ---------------- 偏好 ----------------
    @staticmethod
    def _load_guide_never() -> bool:
        try:
            state = preferences.get(PREFS_KEY) or {}
            return bool(state.get(GUIDE_NEVER_KEY))
        except Exception:  # noqa: BLE001
            return False

    def _save_guide_never(self) -> None:
        try:
            state = dict(preferences.get(PREFS_KEY) or {})
            state[GUIDE_NEVER_KEY] = True
            preferences.set(PREFS_KEY, state)
        except Exception:  # noqa: BLE001
            pass

    def _on_never(self) -> None:
        self._guide_never = True
        self._save_guide_never()
        self._update_guide_visibility()

    # ---------------- 构建 ----------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        self.window = QFrame()
        self.window.setObjectName("RangeWindow")
        outer.addWidget(self.window)
        root = QVBoxLayout(self.window)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.titlebar = QFrame()
        self.titlebar.setObjectName("TitleBar")
        self.titlebar.setFixedHeight(46)
        tl = QHBoxLayout(self.titlebar)
        tl.setContentsMargins(16, 0, 12, 0)
        tl.setSpacing(10)
        mark = QLabel("J")
        mark.setObjectName("BrandMark")
        mark.setFixedSize(28, 28)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tl.addWidget(mark)
        tb_title = QLabel("区间详情")
        tb_title.setObjectName("TbTitle")
        tl.addWidget(tb_title)
        tb_sub = QLabel("参数研究 · 市场阶段与组合成分")
        tb_sub.setObjectName("TbSub")
        tl.addWidget(tb_sub)
        self.lbl_mode_chip = QLabel("")
        self.lbl_mode_chip.setObjectName("Chip")
        tl.addSpacing(10)
        tl.addWidget(self.lbl_mode_chip)
        tl.addStretch(1)
        self.btn_help = QPushButton("？怎么用")
        self.btn_help.setObjectName("HelpBtn")
        self.btn_help.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_help.clicked.connect(self._show_help)
        tl.addWidget(self.btn_help)
        btn_close = QPushButton("✕")
        btn_close.setObjectName("CloseBtn")
        btn_close.setFixedSize(30, 26)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.reject)
        tl.addWidget(btn_close)
        root.addWidget(self.titlebar)
        self._install_drag(self.titlebar)

        # Hero
        hero = QWidget()
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(22, 12, 22, 6)
        hl.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(3)
        h1 = QLabel("选择研究区间")
        h1.setObjectName("HeroTitle")
        left.addWidget(h1)
        sub = QLabel("先看市场阶段，再定「样本内（调参）」与「样本外（验证）」；"
                     "可以点预设、点色带，也可以直接拖动边界手柄。")
        sub.setObjectName("HeroSub")
        sub.setWordWrap(True)
        left.addWidget(sub)
        hl.addLayout(left, 1)
        chips = QVBoxLayout()
        chips.setSpacing(4)
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.chip_data = QLabel("数据截至 —")
        self.chip_data.setObjectName("Chip")
        self.chip_index = QLabel("上证指数 sh000001")
        self.chip_index.setObjectName("Chip")
        row1.addWidget(self.chip_data)
        row1.addWidget(self.chip_index)
        chips.addLayout(row1)
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.chip_mode = QLabel("个股研究")
        self.chip_mode.setObjectName("ChipBlue")
        self.chip_applied = QLabel("当前区间")
        self.chip_applied.setObjectName("Chip")
        row2.addWidget(self.chip_mode)
        row2.addWidget(self.chip_applied)
        chips.addLayout(row2)
        hl.addLayout(chips)
        root.addWidget(hero)

        # 页签
        tabs = QWidget()
        tbl = QHBoxLayout(tabs)
        tbl.setContentsMargins(22, 0, 22, 0)
        tbl.setSpacing(4)
        self.btn_tab_range = QPushButton("区间选择")
        self.btn_tab_comp = QPushButton("组合成分")
        for b in (self.btn_tab_range, self.btn_tab_comp):
            b.setObjectName("Tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            tbl.addWidget(b)
        self.btn_tab_range.setChecked(True)
        self.btn_tab_range.clicked.connect(lambda: self._switch_tab(0))
        self.btn_tab_comp.clicked.connect(lambda: self._switch_tab(1))
        tbl.addStretch(1)
        hint = QLabel("切块来自本机上证指数日线 · 可重新切块")
        hint.setObjectName("Note")
        tbl.addWidget(hint)
        root.addWidget(tabs)

        # 引导条（区间 / 组合）
        self.guide_wrap = QWidget()
        gw = QVBoxLayout(self.guide_wrap)
        gw.setContentsMargins(22, 8, 22, 0)
        gw.setSpacing(6)
        self.guide = GuideStrip([
            ("1", "#2856d8", "<b>懒人用法：</b>右侧点一个预设，或直接点图上色带 → "
                             "这一段做样本内，紧随其后的段做样本外，不用自己填日期。"),
            ("2", "#b46a1f", "<b>自由调整：</b>拖蓝色手柄改样本内边界，拖橙色手柄改样本外边界；"
                             "也可 <b>Shift</b> + 点色带只设样本外。"),
            ("3", "#2f7b62", "<b>预览后应用：</b>点图/预设只预览；最后点右下角「应用区间」才写回左栏。"),
        ])
        self.guide_comp = GuideStrip([
            ("1", "#2856d8", "<b>横条：</b>每只当前成分一行，蓝色 = 本机日线覆盖范围；"
                             "红色斜纹 = 缺数据（缺口或区间内没有数据）。"),
            ("2", "#b46a1f", "<b>背景色：</b>蓝色竖带 = 样本内，橙色竖带 = 样本外；"
                             "要调整请回「区间选择」拖手柄。"),
            ("3", "#2f7b62", "<b>右侧与点击：</b>右侧是调仓记录；点击任意成分行可高亮并查看覆盖/缺口详情。"),
        ])
        gw.addWidget(self.guide)
        gw.addWidget(self.guide_comp)
        root.addWidget(self.guide_wrap)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_range_page())
        self.comp_panel = RangeCompPanel()
        self.comp_timeline = self.comp_panel.comp_timeline
        self.comp_detail = self.comp_panel.comp_detail
        self.chk_only_missing = self.comp_panel.chk_only_missing
        self.comp_panel.member_selected.connect(self._on_member_selected)
        self.comp_panel.only_missing_toggled.connect(self._refresh_comp_view)
        self.stack.addWidget(self.comp_panel)
        root.addWidget(self.stack, 1)

        footer = QFrame()
        footer.setObjectName("Footer")
        footer.setFixedHeight(58)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(22, 0, 12, 0)
        fl.setSpacing(8)
        self.lbl_foot_note = QLabel("预览不会修改左栏 · 点「应用区间」才生效 · "
                                    "覆盖已用过的验证区间时会提示使用次数")
        self.lbl_foot_note.setObjectName("FootNote")
        fl.addWidget(self.lbl_foot_note, 1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("GhostBtn")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        fl.addWidget(self.btn_cancel)
        self.btn_apply = QPushButton("应用区间")
        self.btn_apply.setObjectName("PrimaryBtn")
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.clicked.connect(self._apply)
        fl.addWidget(self.btn_apply)
        grip = QSizeGrip(footer)
        grip.setFixedSize(16, 16)
        grip.setToolTip("拖动右下角调整窗口大小")
        fl.addWidget(grip, 0, Qt.AlignmentFlag.AlignBottom)
        root.addWidget(footer)

        self.help_overlay = GuideOverlay(self, on_never=self._on_never)

    def _build_range_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(22, 10, 22, 8)
        lay.setSpacing(12)
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 10)
        cl.setSpacing(6)
        head = QHBoxLayout()
        hv = QVBoxLayout()
        hv.setSpacing(2)
        t = QLabel("上证指数 · 市场阶段")
        t.setObjectName("CardTitle")
        hv.addWidget(t)
        s = QLabel("色带 = 自动切块（绿涨 / 红跌 / 灰震荡）；拖动手柄调整内/外区间；每段直接标起止日期")
        s.setObjectName("CardSub")
        s.setWordWrap(True)
        hv.addWidget(s)
        head.addLayout(hv, 1)
        self.view_btns: dict[str, QPushButton] = {}
        for key, label in (("all", "全部"), ("5y", "近 5 年"), ("3y", "近 3 年"),
                           ("focus", "聚焦区间")):
            b = QPushButton(label)
            b.setObjectName("MiniBtn")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self._on_view(k))
            self.view_btns[key] = b
            head.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        cl.addLayout(head)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        for key, obj, title in (("is", "SelCardIs", "样本内 · 调参区间"),
                                ("oos", "SelCardOos", "样本外 · 验证区间")):
            box = QFrame()
            box.setObjectName(obj)
            bl = QHBoxLayout(box)
            bl.setContentsMargins(9, 6, 9, 6)
            bl.setSpacing(7)
            dot = QLabel("●")
            dot.setStyleSheet(f"color:{'#2856d8' if key == 'is' else '#b46a1f'};font-size:11px;")
            bl.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
            vb = QVBoxLayout()
            vb.setSpacing(0)
            tl = QLabel(title)
            tl.setObjectName("SelTitle")
            vb.addWidget(tl)
            dates = QLabel("—")
            dates.setObjectName("SelDates")
            vb.addWidget(dates)
            small = QLabel("—")
            small.setObjectName("SelSmall")
            vb.addWidget(small)
            bl.addLayout(vb, 1)
            setattr(self, f"lbl_{key}_dates", dates)
            setattr(self, f"lbl_{key}_days", small)
            bar.addWidget(box, 1)
        meta = QVBoxLayout()
        meta.setSpacing(1)
        meta_cap = QLabel("来源")
        meta_cap.setObjectName("MetaLabel")
        meta.addWidget(meta_cap)
        self.lbl_source = QLabel("—")
        self.lbl_source.setObjectName("MetaValue")
        meta.addWidget(self.lbl_source)
        self.lbl_pool = QLabel("")
        self.lbl_pool.setObjectName("MetaLabel")
        meta.addWidget(self.lbl_pool)
        bar.addLayout(meta)
        cl.addLayout(bar)
        self.lbl_used_warn = QLabel("")
        self.lbl_used_warn.setObjectName("WarnInline")
        self.lbl_used_warn.setWordWrap(True)
        self.lbl_used_warn.setVisible(False)
        cl.addWidget(self.lbl_used_warn)
        self.chart = RangePriceChart()
        self.chart.segment_picked.connect(self._on_segment_picked)
        self.chart.segment_oos_picked.connect(self._on_segment_oos)
        self.chart.selection_changed.connect(self._on_chart_drag)
        self.chart.selection_drag_finished.connect(self._on_drag_finished)
        self.chart.view_changed.connect(self._update_view_buttons)
        self.chart.notice.connect(self._set_status)
        cl.addWidget(self.chart, 1)
        legend = QLabel(
            f'{dot_html("#2f7b62", "单边上涨")}　{dot_html("#a5453d", "单边下跌")}　'
            f'{dot_html("#64748b", "震荡箱体")}　'
            f'<span style="color:#2856d8">■</span> 样本内（调参）　'
            f'<span style="color:#b46a1f">■</span> 样本外（验证）　'
            f'<span style="color:#2856d8">▮</span> 拖动边界　　'
            f'<span style="color:#9aa4b0">滚轮缩放 / 拖动平移</span>')
        legend.setObjectName("Legend")
        cl.addWidget(legend)
        lay.addWidget(card, 1)
        self.preset_panel = PresetPanel()
        self.preset_host = self.preset_panel.host
        self._expanded = self.preset_panel._expanded
        self.recut_label = self.preset_panel.recut_label
        self.btn_fetch_index = self.preset_panel.btn_fetch_index
        self.preset_panel.preset_picked.connect(self._pick_preset)
        self.preset_panel.recut_requested.connect(self._recut)
        self.preset_panel.fetch_index_requested.connect(self._fetch_index)
        lay.addWidget(self.preset_panel)
        return page

    def _install_drag(self, header: QWidget) -> None:
        header.setCursor(Qt.CursorShape.SizeAllCursor)
        for w in [header] + header.findChildren(QWidget):
            if isinstance(w, QPushButton):
                continue
            w.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.MouseButtonPress and \
                getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            return True
        if event.type() == QEvent.Type.MouseMove and self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            return True
        if event.type() == QEvent.Type.MouseButtonRelease:
            self._drag_offset = None
            return True
        return super().eventFilter(obj, event)

    # ---------------- 上下文 ----------------
    def _sync_from_page(self) -> None:
        page = self.page
        iv = None
        try:
            iv = page.form.interval()
            cur = (str(iv.is_start), str(iv.is_end), str(iv.oos_start), str(iv.oos_end))
        except Exception:  # noqa: BLE001
            cur = ("", "", "", "")
        self._applied = cur
        self._preview = cur
        self._source_preset = match_preset(self._presets, iv) if (self._presets and iv) else None
        self._mode = "portfolio" if self._pool_mode() else "single"
        self._portfolio = self._current_portfolio() if self._mode == "portfolio" else None
        self._comp_selected = None
        self._comp_loaded_for = None
        self.btn_tab_comp.setVisible(self._mode == "portfolio")
        if self._mode != "portfolio" and self.stack.currentIndex() == 1:
            self._switch_tab(0)
        self.chart.set_selection(iv if iv is not None else self._preview_obj())
        self.chart.focus_selection()
        self._status_msg = ""
        self.lbl_foot_note.setText("预览不会修改左栏 · 点「应用区间」才生效 · "
                                   "覆盖已用过的验证区间时会提示使用次数")
        self._update_all()

    def sync_from_page(self) -> None:
        self._sync_from_page()

    def open_from_page(self) -> None:
        self._sync_from_page()
        self.exec()

    def set_payload(self, payload, closes=None) -> None:
        self._payload = payload or {}
        self._closes = closes
        self._presets = self._presets_from_payload(self._payload)
        self.chart.set_payload(self._payload, closes)
        self._update_all()

    @staticmethod
    def _presets_from_payload(payload) -> list[IntervalPreset]:
        out = []
        for p in (payload or {}).get("presets") or []:
            if isinstance(p, dict) and p.get("is_start") and p.get("key") != "fold":
                out.append(IntervalPreset(p["key"], p["label"], p["is_start"], p["is_end"],
                                          p["oos_start"], p["oos_end"],
                                          bool(p.get("default"))))
        return out

    def _pool_mode(self) -> bool:
        try:
            return bool(self.page._pool_target.is_pool_mode())
        except Exception:  # noqa: BLE001
            return False

    def _current_portfolio(self):
        try:
            return self.page._pool_target.cmb_pool.currentData()
        except Exception:  # noqa: BLE001
            return None

    # ---------------- 引导 / 帮助 ----------------
    def _update_guide_visibility(self) -> None:
        is_comp = self.stack.currentIndex() == 1
        show = not self._guide_never
        self.guide_wrap.setVisible(show)
        self.guide.setVisible(show and not is_comp)
        self.guide_comp.setVisible(show and is_comp)
        if show:
            for g in (self.guide, self.guide_comp):
                g.set_minimized(self._guide_min)

    def _show_help(self) -> None:
        self.help_overlay.show_help()

    def _hide_help(self) -> None:
        self.help_overlay.hide_help()

    # ---------------- 选择与摘要 ----------------
    def preview_selection(self, dates, source: str | None = None) -> None:
        vals = tuple(str(x or "") for x in dates)
        if len(vals) != 4 or not all(vals):
            return
        self._preview = vals  # type: ignore[assignment]
        if source == "custom":
            self._source_preset = None
        elif source == "preset" or source is None:
            self._source_preset = match_preset(self._presets, self._preview_obj())
        self.chart.set_selection(self._preview_obj())
        self._update_selection_summary()
        self._rebuild_presets()
        self._update_guide_visibility()
        if self.stack.currentIndex() == 1:
            self._refresh_comp_view()

    def _preview_obj(self):
        from core.sweep_plan import StudyInterval
        return StudyInterval(*self._preview)

    def _on_segment_picked(self, is_s, is_e, oos_s, oos_e) -> None:
        self.preview_selection((is_s, is_e, oos_s, oos_e), source="custom")
        self._set_status(f"已预览：{is_s} ~ {is_e} 为样本内，紧随段为样本外")

    def _on_segment_oos(self, oos_s, oos_e) -> None:
        is_s, is_e = self._preview[0], self._preview[1]
        if str(oos_s) <= str(is_e):
            self._set_status("Shift+点只设样本外：请点样本内之后的段（样本外必须晚于样本内）")
            return
        self.preview_selection((is_s, is_e, oos_s, oos_e), source="custom")
        self._set_status(f"已预览：只把 {oos_s} ~ {oos_e} 设为样本外")

    def _on_chart_drag(self, is_s, is_e, oos_s, oos_e) -> None:
        self._preview = (is_s, is_e, oos_s, oos_e)
        self._source_preset = match_preset(self._presets, self._preview_obj())
        self._update_selection_summary()
        if self.stack.currentIndex() == 1:
            self._refresh_comp_view()

    def _on_drag_finished(self) -> None:
        self._rebuild_presets()
        self._set_status("已调整区间（预览）；点「应用区间」才写回左栏")

    def _set_status(self, text: str) -> None:
        self._status_msg = str(text or "")
        self.lbl_foot_note.setText(self._status_msg or
                                   "预览不会修改左栏 · 点「应用区间」才生效 · "
                                   "覆盖已用过的验证区间时会提示使用次数")

    def _used_count_for(self, oos_s: str, oos_e: str) -> int:
        try:
            spec = getattr(self.page, "_spec", None)
            archive = getattr(self.page, "_archive", None)
            if spec is None or archive is None:
                return 0
            key = oos_key_of(spec.symbol, strategy_fingerprint(spec), oos_s, oos_e)
            return int(archive.oos_usage(key))
        except Exception:  # noqa: BLE001
            return 0

    def _update_selection_summary(self) -> None:
        s = self._preview
        if not all(s):
            return
        is_s, is_e, oos_s, oos_e = s
        self.lbl_is_dates.setText(f"{is_s} → {is_e}")
        self.lbl_oos_dates.setText(f"{oos_s} → {oos_e}")
        self.lbl_is_days.setText(f"{self._days_between(is_s, is_e)} 个交易日 · 用来调参数")
        self.lbl_oos_days.setText(f"{self._days_between(oos_s, oos_e)} 个交易日 · 只用来验证一次")
        if self._source_preset is None:
            self._source_preset = match_preset(self._presets, self._preview_obj())
        if self._source_preset is not None:
            short = _KIND_SHORT.get(self._source_preset.key, "自动预设")
            self.lbl_source.setText(f"自动预设 · {short}")
        else:
            self.lbl_source.setText("自定义（点选 / 拖动）")
        self.lbl_pool.setText("组合模式 · 池化使用全部当前成分"
                              if self._mode == "portfolio" else "")
        used = self._used_count_for(oos_s, oos_e)
        if used > 0:
            self.lbl_used_warn.setText(
                f"⚠ 这个验证区间已被使用 {used} 次。可以继续应用；重跑样本外时仍会二次确认。")
            self.lbl_used_warn.setVisible(True)
        else:
            self.lbl_used_warn.setVisible(False)
        self.chip_applied.setText("当前区间" if self._preview == self._applied else "未应用（预览中）")
        self.chip_applied.setObjectName("Chip" if self._preview == self._applied else "ChipBlue")
        self.chip_applied.style().unpolish(self.chip_applied)
        self.chip_applied.style().polish(self.chip_applied)

    def _days_between(self, a: str, b: str) -> int:
        dates = self.chart._all_dates()
        if dates:
            return sum(1 for d in dates if a <= d <= b)
        try:
            da = datetime.strptime(a, "%Y-%m-%d").date()
            db = datetime.strptime(b, "%Y-%m-%d").date()
            return max(1, (db - da).days + 1)
        except ValueError:
            return 0

    def _update_all(self) -> None:
        p = self._portfolio if isinstance(self._portfolio, dict) else {}
        name = p.get("name") if self._mode == "portfolio" else "个股"
        self.lbl_mode_chip.setText(f"研究对象 · {name}")
        self.chip_mode.setText(
            f"组合研究 · {p.get('name') or '组合'}" if self._mode == "portfolio"
            else "个股研究 · 单标的")
        payload_end = (self._payload or {}).get("data_end") or ""
        if not payload_end and self._closes is not None and len(self._closes):
            payload_end = str(self._closes.index[-1])[:10]
        self.chip_data.setText(f"数据截至 {payload_end or '—'}")
        self._update_selection_summary()
        self._update_view_buttons()
        self._rebuild_presets()
        self._update_guide_visibility()
        self.comp_panel.update_meta(self._portfolio)
        if self.stack.currentIndex() == 1:
            self._refresh_comp_view()

    # ---------------- 预设面板 ----------------
    def _rebuild_presets(self) -> None:
        self.preset_panel.rebuild(self._presets, self._source_preset, self._used_count_for)

    def _pick_preset(self, p) -> None:
        if p is None:
            return
        self.preview_selection((p.is_start, p.is_end, p.oos_start, p.oos_end), source="preset")
        self._ensure_selection_visible()
        self._set_status(f"已预览预设：{p.is_start} ~ {p.is_end} 调 → "
                         f"{p.oos_start} ~ {p.oos_end} 验")

    def _ensure_selection_visible(self) -> None:
        vr = self.chart.view_range()
        if not vr or not all(self._preview):
            return
        lo, hi = vr
        try:
            a = datetime.strptime(self._preview[0], "%Y-%m-%d").date()
            b = datetime.strptime(self._preview[3], "%Y-%m-%d").date()
        except ValueError:
            return
        if a < lo or b > hi:
            self.chart.focus_selection()

    def _on_view(self, key: str) -> None:
        if key == "all":
            self.chart.view_all()
        elif key == "5y":
            self.chart.view_recent_years(5)
        elif key == "3y":
            self.chart.view_recent_years(3)
        else:
            self.chart.focus_selection()
        self._update_view_buttons()

    def _update_view_buttons(self) -> None:
        vr = self.chart.view_range()
        bounds = self.chart._bounds()
        checked = set()
        if vr and bounds:
            if vr[0] == bounds[0] and vr[1] == bounds[1]:
                checked.add("all")
            if vr[1] == bounds[1]:
                if vr[0] == bounds[1] - timedelta(days=5 * 365 + 1):
                    checked.add("5y")
                if vr[0] == bounds[1] - timedelta(days=3 * 365 + 1):
                    checked.add("3y")
            if all(self._preview):
                try:
                    a = datetime.strptime(self._preview[0], "%Y-%m-%d").date()
                    b = datetime.strptime(self._preview[3], "%Y-%m-%d").date()
                    span = max(30, (b - a).days)
                    pad = timedelta(days=max(30, int(span * 0.25)))
                    if vr[0] == a - pad and vr[1] == b + pad:
                        checked.add("focus")
                except ValueError:
                    pass
        for k, b in self.view_btns.items():
            b.setChecked(k in checked)

    def _recut(self) -> None:
        fn = getattr(self.page, "_rebuild_regimes", None)
        if callable(fn):
            fn()

    def _fetch_index(self) -> None:
        fn = getattr(self.page, "_fetch_index_then_recut", None)
        if callable(fn):
            fn()

    # ---------------- 组合成分 ----------------
    def _switch_tab(self, idx: int) -> None:
        if idx == 1 and self._mode != "portfolio":
            idx = 0
        self.stack.setCurrentIndex(idx)
        self.btn_tab_range.setChecked(idx == 0)
        self.btn_tab_comp.setChecked(idx == 1)
        self._update_guide_visibility()
        if idx == 1:
            self._load_comp_data()
            self._refresh_comp_view()
        else:
            self._update_view_buttons()

    def _load_comp_data(self, force: bool = False) -> None:
        if self._mode != "portfolio" or not isinstance(self._portfolio, dict):
            self._comp_base_rows = []
            self._comp_dates_map = {}
            self._comp_calendar = []
            self._comp_changes = []
            self._comp_loaded_for = None
            return
        members = [m for m in (self._portfolio.get("members") or []) if isinstance(m, dict)]
        key = (str(self._portfolio.get("id") or self._portfolio.get("name") or ""),
               tuple((str(m.get("symbol") or ""), m.get("weight")) for m in members))
        if not force and key == self._comp_loaded_for:
            return
        lake = getattr(self.page, "_lake", None)
        calendar: list[str] = []
        if self._closes is not None and len(self._closes):
            calendar = [str(d)[:10] for d in self._closes.index]
        elif lake is not None:
            try:
                s = index_close_from_lake(lake)
                if s is not None and len(s):
                    calendar = [str(d)[:10] for d in s.index]
            except Exception:  # noqa: BLE001
                calendar = []
        dates_map: dict[str, list[str]] = {}
        for m in members:
            sym = str(m.get("symbol") or "").strip()
            if not sym:
                continue
            ds: list[str] = []
            if lake is not None:
                try:
                    df = lake.load_daily(sym) if hasattr(lake, "load_daily") \
                        else lake.load_data("kline_daily", sym)
                    if df is not None and not getattr(df, "empty", True) and "date" in df.columns:
                        ds = sorted({str(x)[:10] for x in df["date"].dropna().tolist()})
                except Exception:  # noqa: BLE001
                    ds = []
            dates_map[sym] = ds
        if not calendar:
            calendar = sorted({d for ds in dates_map.values() for d in ds})
        self._comp_dates_map = dates_map
        self._comp_calendar = calendar
        self._comp_base_rows = build_coverage_rows(members, dates_map, calendar)
        self._comp_changes = normalize_changes(self._portfolio.get("changes") or [])
        self._comp_loaded_for = key
        self.comp_panel.set_records(self._comp_changes)

    def _refresh_comp_view(self, *_a) -> None:
        if self.stack.currentIndex() != 1:
            return
        if self._comp_loaded_for is None:
            self._load_comp_data()
        cal = self._comp_calendar
        vr = self.chart.view_range()
        v_lo, v_hi = (vr[0].isoformat(), vr[1].isoformat()) if vr else ("", "")
        cal_view = [d for d in cal if (not v_lo or v_lo <= d <= v_hi)] if cal else []
        if len(cal_view) < 2:
            cal_view = cal
        sel = self._preview if all(self._preview) else None

        def _in_view(a: str, b: str) -> bool:
            return not v_lo or not (b < v_lo or a > v_hi)

        rows = []
        for row in self._comp_base_rows:
            ds = self._comp_dates_map.get(row["symbol"]) or []
            r = dict(row)
            r["gaps"] = [g for g in (row.get("gaps") or ()) if _in_view(*g)]
            if sel:
                r["missing_is"] = missing_days(ds, cal, sel[0], sel[1])
                r["missing_oos"] = missing_days(ds, cal, sel[2], sel[3])
                r["missing_ranges_is"] = [x for x in missing_ranges(ds, cal, sel[0], sel[1])
                                          if _in_view(*x)]
                r["missing_ranges_oos"] = [x for x in missing_ranges(ds, cal, sel[2], sel[3])
                                           if _in_view(*x)]
            else:
                r.update(missing_is=0, missing_oos=0,
                         missing_ranges_is=[], missing_ranges_oos=[])
            rows.append(r)
        if self.comp_panel.only_missing():
            rows = [r for r in rows if (r.get("missing_is") or 0) + (r.get("missing_oos") or 0) > 0]
        events = []
        for c in dated_change_events(self._comp_changes):
            if v_lo and not (v_lo <= c["date"] <= v_hi):
                continue
            events.append({"date": c["date"], "at_iso": c["at_iso"],
                           "title": "从自选股组导入" if c.get("kind") == "import" else "编辑成分",
                           "items": fmt_change_items(c)})
        self.comp_panel.set_view(rows, cal_view, events, sel, self._comp_selected)
        sel_hint = (f"当前：内 {sel[0]} → {sel[1]} · 外 {sel[2]} → {sel[3]}"
                    if sel else "当前：未选择区间")
        self.comp_panel.set_legend(
            f'{dot_html("#9fb5e8", "本机日线覆盖")}　'
            f'<span style="color:#c76b5e">▨</span> 缺口 / 区间内缺数据　'
            f'<span style="color:#2856d8">■</span> 样本内　'
            f'<span style="color:#b46a1f">■</span> 样本外　　'
            f'<span style="color:#9aa4b0">{sel_hint}</span>')
        self._update_comp_detail()

    def _on_member_selected(self, symbol: str) -> None:
        sym = str(symbol or "")
        if not sym:
            return
        self._comp_selected = None if self._comp_selected == sym else sym
        self.comp_panel.set_selected(self._comp_selected)
        self._update_comp_detail()

    def _update_comp_detail(self) -> None:
        row = next((r for r in self._comp_base_rows
                    if r.get("symbol") == self._comp_selected), None)
        if row is None or not all(self._preview):
            self.comp_panel.set_detail("", False)
            return
        ds = self._comp_dates_map.get(row["symbol"]) or []
        cal = self._comp_calendar
        s = self._preview
        miss_is = missing_days(ds, cal, s[0], s[1])
        miss_oos = missing_days(ds, cal, s[2], s[3])
        gaps = "、".join(f"{a} ~ {b}" for a, b in (row.get("gaps") or ())) or "无"
        miss_txt = (f"样本内缺 {miss_is} 天 · 样本外缺 {miss_oos} 天"
                    if miss_is + miss_oos > 0 else "样本内 / 样本外数据完整")
        text = (f"已选中 <b>{row.get('name')}（{row.get('symbol')}）</b> · "
                f"权重 {float(row.get('weight') or 0):g}% · "
                f"本机日线 {row.get('start') or '无数据'} ~ {row.get('end') or '无数据'}"
                f"　{miss_txt}　缺口：{gaps}　"
                f"<span style='color:#2856d8'>点同一行可取消选中</span>")
        self.comp_panel.set_detail(text, True)

    # ---------------- 应用 / 关闭 ----------------
    def _apply(self) -> None:
        if not all(self._preview):
            self._set_status("当前区间不完整，无法应用")
            return
        self.interval_applied.emit(*self._preview)
        self.accept()

    def reject(self) -> None:
        if self.help_overlay.isVisible():
            self.help_overlay.hide_help()
            return
        super().reject()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.window().frameGeometry()
            self.move(geo.center().x() - self.width() // 2,
                      geo.center().y() - self.height() // 2)
        self.help_overlay.setGeometry(self.rect())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "help_overlay"):
            self.help_overlay.setGeometry(self.rect())


__all__ = ["RangeDetailDialog", "PREFS_KEY", "GUIDE_NEVER_KEY"]
