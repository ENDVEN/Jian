"""国家队跟踪（宽基 ETF 份额专题）· 首期页面（★2.30）。

首期只做：① 概览（评分 + 四指标 + 双榜 + 快照）、⑥ 只读明细、⑦ 数据来源；
② 走势 / ③ 资金结构 / ④ 估值量价 / ⑤ 历史研究（含评分回溯）后续继续。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout,
                             QHeaderView, QLabel, QPushButton, QScrollArea,
                             QSizePolicy, QTabWidget, QTableWidget,
                             QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from core.etf_flow_metrics import SIGNAL_V1
from core.etf_flow_state import EtfFlowFilterState
from core.preferences import preferences
from data.etf_flow_service import load_pool_overview_and_meta
from data.etf_flow_store import load_pool
from ui.dialogs.etf_flow_pool import PoolEditDialog
from ui.widgets.etf_flow_parts import (ETF_FLOW_QSS, TONE_COLORS, MetricCard,
                                       RankList, SignalGauge, make_chip)
from ui.widgets.etf_flow_specs import visible_views
from ui.workers import EtfFlowRefreshWorker

__all__ = ["EtfFlowView", "UI_PREFS_KEY"]

UI_PREFS_KEY = "etf_flow_ui"
_TONE_SOFT = {
    "idle": ("#F1F3F6", "#8A94A6", "#E2E8F0"),
    "quiet": ("#EEF3FB", "#4A6FA5", "#CBD9F0"),
    "mild": ("#FFF8E1", "#8A5A16", "#FFE082"),
    "strong": ("#FFF1E6", "#B45309", "#F5C28A"),
    "very_strong": ("#FDECEA", "#B71C1C", "#F5C6C0"),
}
_SOURCE_ORDER = ("pool", "sse_share", "szse_share", "eastmoney_nav",
                 "sina_daily", "tencent_quote")
_STATUS_CN = {"ok": "正常", "partial": "部分", "error": "失败",
              "skipped": "跳过"}


def _fmt_num(v, digits: int = 1, unit: str = "", signed: bool = False) -> str:
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    sign = "+" if (signed and x > 0) else ""
    txt = f"{sign}{x:,.{digits}f}"
    return f"{txt}{unit}"


def _fmt_pct(v, digits: int = 2) -> str:
    if v is None:
        return "—"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    return f"{x:+.{digits}f}%"


class EtfFlowView(QWidget):
    def __init__(self, main_win=None):
        super().__init__()
        self.main_win = main_win
        self.setObjectName("EtfFlowPage")
        self.setStyleSheet(ETF_FLOW_QSS)
        self.state = EtfFlowFilterState.from_dict(preferences.get(UI_PREFS_KEY))
        self._pool: list[dict] = []
        self._overview: dict = {}
        self._receipts: dict = {}
        self._worker: EtfFlowRefreshWorker | None = None
        self._build()
        self.refresh_page()

    # ---------------- UI ----------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 8, 4)
        root.setSpacing(8)

        head = QHBoxLayout()
        hv = QVBoxLayout()
        hv.setSpacing(2)
        title = QLabel("国家队跟踪")
        title.setObjectName("EtfTitle")
        hv.addWidget(title)
        sub = QLabel("用宽基 ETF 的量价异动与真实份额净申购，推测「国家队」今天有没有上班"
                     "（推测标签，非官方持仓；涨跌配色沿用本软件约定）")
        sub.setObjectName("EtfSub")
        sub.setWordWrap(True)
        hv.addWidget(sub)
        head.addLayout(hv, 1)
        self.btn_pool = QPushButton("编辑池")
        self.btn_pool.setObjectName("EtfGhostBtn")
        self.btn_pool.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pool.clicked.connect(self.edit_pool)
        head.addWidget(self.btn_pool, 0, Qt.AlignmentFlag.AlignTop)
        self.btn_refresh = QPushButton("刷新数据")
        self.btn_refresh.setObjectName("EtfPrimaryBtn")
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.clicked.connect(self.start_refresh)
        head.addWidget(self.btn_refresh, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        chips = QHBoxLayout()
        chips.setSpacing(6)
        self.chip_date = make_chip("数据截至 —", "blue")
        self.chip_pool = make_chip("池 — 只")
        self.chip_cov = make_chip("覆盖 —")
        self.chip_rule = make_chip(f"评分 {SIGNAL_V1['version']}")
        self.chip_src = make_chip("尚未刷新")
        for c in (self.chip_date, self.chip_pool, self.chip_cov,
                  self.chip_rule, self.chip_src):
            chips.addWidget(c)
        chips.addStretch(1)
        self.lbl_refresh_status = QLabel("")
        self.lbl_refresh_status.setObjectName("EtfNote")
        chips.addWidget(self.lbl_refresh_status)
        root.addLayout(chips)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("EtfTabs")
        self.tabs.setDocumentMode(True)
        builders = {
            "overview": self._build_overview_tab,
            "detail": self._build_detail_tab,
            "source": self._build_source_tab,
        }
        for spec in visible_views():
            fn = builders.get(spec.builder)
            if fn is not None:
                self.tabs.addTab(fn(), spec.title)
        root.addWidget(self.tabs, 1)

    def _card(self, title: str, meta: str = "") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("EtfCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        head = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("EtfCardTitle")
        head.addWidget(t)
        head.addStretch(1)
        if meta:
            m = QLabel(meta)
            m.setObjectName("EtfCardMeta")
            head.addWidget(m)
        lay.addLayout(head)
        return card, lay

    def _build_overview_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("EtfScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("EtfScrollBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(2, 2, 4, 4)
        lay.setSpacing(8)

        hero = QFrame()
        hero.setObjectName("EtfHero")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(16)
        self.gauge = SignalGauge()
        hl.addWidget(self.gauge, 0, Qt.AlignmentFlag.AlignVCenter)
        rv = QVBoxLayout()
        rv.setSpacing(5)
        tag_row = QHBoxLayout()
        self.lbl_verdict_tag = QLabel("数据不足")
        self.lbl_verdict_tag.setObjectName("EtfVerdictTag")
        tag_row.addWidget(self.lbl_verdict_tag)
        self.lbl_signal_note = QLabel("推测 · 非官方持仓 · 规则 signal_v1")
        self.lbl_signal_note.setObjectName("EtfNote")
        tag_row.addWidget(self.lbl_signal_note)
        tag_row.addStretch(1)
        rv.addLayout(tag_row)
        self.lbl_verdict = QLabel("—")
        self.lbl_verdict.setObjectName("EtfVerdict")
        rv.addWidget(self.lbl_verdict)
        self.lbl_desc = QLabel("")
        self.lbl_desc.setObjectName("EtfDesc")
        self.lbl_desc.setWordWrap(True)
        rv.addWidget(self.lbl_desc)
        self.lbl_components = QLabel("")
        self.lbl_components.setObjectName("EtfNote")
        self.lbl_components.setWordWrap(True)
        rv.addWidget(self.lbl_components)
        hl.addLayout(rv, 1)
        lay.addWidget(hero)

        mrow = QHBoxLayout()
        mrow.setSpacing(8)
        self.card_amount = MetricCard("合计成交额")
        self.card_ratio = MetricCard("放量倍数")
        self.card_active = MetricCard("主动净买入（可选）")
        self.card_pct = MetricCard("池内加权涨跌")
        for c in (self.card_amount, self.card_ratio, self.card_active, self.card_pct):
            mrow.addWidget(c, 1)
        lay.addLayout(mrow)

        rrow = QHBoxLayout()
        rrow.setSpacing(8)
        self.rank_volume = RankList("放量排行榜", "成交额 / 前20日均额")
        self.rank_volume.setToolTip("点击条目查看明细")
        self.rank_volume.row_clicked.connect(self._jump_to_detail)
        self.rank_flow = RankList("资金流向排行榜", "份额净申购（亿元）· 正值=净申购")
        self.rank_flow.setToolTip("主口径：份额净申购 = Δ份额 × 净值；主动净买入仅作可选确认")
        self.rank_flow.row_clicked.connect(self._jump_to_detail)
        rrow.addWidget(self.rank_volume, 1)
        rrow.addWidget(self.rank_flow, 1)
        lay.addLayout(rrow)

        snap_card, snap_lay = self._card("最新交易日快照", "核心池前 10（按成交额）")
        self.snap_table = QTableWidget(0, 6)
        self.snap_table.setObjectName("EtfTable")
        self.snap_table.setHorizontalHeaderLabels(
            ["ETF", "成交额(亿)", "较20日均", "份额净申购(亿)", "涨跌", "数据日期"])
        self.snap_table.verticalHeader().setVisible(False)
        self.snap_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.snap_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.snap_table.setAlternatingRowColors(True)
        sh = self.snap_table.horizontalHeader()
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, 6):
            sh.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.snap_table.setFixedHeight(280)
        snap_lay.addWidget(self.snap_table)
        btn_all = QPushButton("查看全部明细 →")
        btn_all.setObjectName("EtfGhostBtn")
        btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_all.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        snap_lay.addWidget(btn_all, 0, Qt.AlignmentFlag.AlignRight)
        lay.addWidget(snap_card)

        self.lbl_notes = QLabel("")
        self.lbl_notes.setObjectName("EtfNote")
        self.lbl_notes.setWordWrap(True)
        lay.addWidget(self.lbl_notes)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _build_detail_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(6)
        hint = QLabel("只读明细：核心关注 / 扩展观察 / 用户自选分组；"
                      "缺失字段显示 —，不补 0；后续再加筛选/导出/排序。")
        hint.setObjectName("EtfNote")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.tree = QTreeWidget()
        self.tree.setObjectName("EtfTree")
        self.tree.setColumnCount(10)
        self.tree.setHeaderLabels([
            "ETF", "跟踪指数", "规模(亿)", "成交额(亿)", "较20日均",
            "主动净买入(亿)", "涨跌", "份额(亿份)", "份额净申购(亿)", "数据日期",
        ])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hh = self.tree.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, 10):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.tree, 1)
        return w

    def _build_source_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(6)
        self.lbl_source_summary = QLabel("")
        self.lbl_source_summary.setObjectName("EtfDesc")
        self.lbl_source_summary.setWordWrap(True)
        lay.addWidget(self.lbl_source_summary)
        self.src_table = QTableWidget(0, 6)
        self.src_table.setObjectName("EtfTable")
        self.src_table.setHorizontalHeaderLabels(
            ["数据源", "状态", "数据截至", "行数", "更新时间", "说明 / 错误"])
        self.src_table.verticalHeader().setVisible(False)
        self.src_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.src_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        sh = self.src_table.horizontalHeader()
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.src_table, 1)
        note = QLabel(
            "口径：份额净申购 = (期末份额−期初份额) × 净值；缺净值时退回收盘价并在明细中标注。"
            "上交所份额按交易日查询；深交所份额按 90 天分块，存在 T+1 发布时滞，"
            "概览按共同可得日计算。主动净买入 = (外盘−内盘)×100份×现价，仅最新交易日可得，"
            "只作可选确认项，不进主评分。")
        note.setObjectName("EtfNote")
        note.setWordWrap(True)
        lay.addWidget(note)
        return w

    # ---------------- 数据加载 / 渲染 ----------------
    def refresh_page(self) -> None:
        try:
            meta = load_pool_overview_and_meta(state=self.state)
        except Exception as exc:  # noqa: BLE001
            meta = {"pool": load_pool(), "overview": {"ok": False, "reason": str(exc)},
                    "receipts": {}}
        self._pool = list(meta.get("pool") or [])
        self._overview = dict(meta.get("overview") or {})
        self._receipts = dict(meta.get("receipts") or {})
        self._render()

    def _render(self) -> None:
        ov = self._overview
        sig = ov.get("signal") or {}
        sm = ov.get("summary") or {}
        target = str(ov.get("target_date") or "")
        self.chip_date.setText(f"数据截至 {target or '—'}")
        enabled_n = sum(1 for e in self._pool if e.get("enabled", True))
        self.chip_pool.setText(f"池 {enabled_n} 只")
        cov = sm.get("coverage")
        self.chip_cov.setText(
            f"核心覆盖 {int(round((cov or 0) * 100))}%（{sm.get('core_valid', 0)}/{sm.get('core_total', 0)}）"
            if sm.get("core_total") else "覆盖 —")
        self.chip_rule.setText(f"评分 {SIGNAL_V1['version']}")
        updated = str(self._receipts.get("updated_at") or "")
        self.chip_src.setText(f"来源更新 {updated[:16]}" if updated else "尚未刷新")

        # Hero
        score = sig.get("score")
        tone = sig.get("tone") or "idle"
        self.gauge.set_data(score, tone)
        tag_bg, tag_fg, tag_bd = _TONE_SOFT.get(tone, _TONE_SOFT["idle"])
        self.lbl_verdict_tag.setText(str(sig.get("verdict") or "数据不足"))
        self.lbl_verdict_tag.setStyleSheet(
            f"background:{tag_bg}; color:{tag_fg}; border:1px solid {tag_bd};"
            " border-radius:10px; padding:3px 10px; font-size:12px; font-weight:700;")
        self.lbl_verdict.setText(
            f"信号强度 {score:.1f}/100" if score is not None else "数据不足")
        self.lbl_desc.setText(str(sig.get("desc") or ov.get("reason") or "尚未抓取数据"))
        comp = sig.get("components") or {}
        if comp:
            txt = (f"分项贡献：V 放量 {comp.get('V', 0):.0f} · F 当日净申购 {comp.get('F', 0):.0f} · "
                   f"P 持续广度 {comp.get('P', 0):.0f} · C 逆势承接 {comp.get('C', 0):.0f}"
                   f"（权重 20/30/30/20；规则 {sig.get('rule_version', SIGNAL_V1['version'])}）")
            if sig.get("bonus"):
                txt += f" · 共振加成 +{float(sig['bonus']):.1f}"
            if sig.get("caps"):
                txt += " · 封顶：" + "/".join(str(x) for x in sig["caps"])
            self.lbl_components.setText(txt)
        else:
            self.lbl_components.setText("分项：数据不足，暂不评分")

        # 四指标卡
        total = sm.get("total_amount_yi")
        avg20 = sm.get("avg20_amount_yi")
        ratio = sm.get("volume_ratio")
        self.card_amount.set_data(
            _fmt_num(total, 1, " 亿"),
            f"20日均 {_fmt_num(avg20, 0, ' 亿')}" if avg20 is not None else "20日均 —",
            bar_ratio=(min(1.0, (total or 0) / (avg20 * 2)) if avg20 else None),
            color="#1976D2")
        self.card_ratio.set_data(
            f"{ratio:.2f}×" if ratio is not None else "—",
            "1.8× 以上视为强信号",
            bar_ratio=(min(1.0, (ratio or 0) / 3.0) if ratio is not None else None),
            color=("#D97706" if (ratio is not None and ratio >= 1.8) else "#1976D2"))
        active = sm.get("active_net_buy_yi")
        self.card_active.set_data(
            _fmt_num(active, 1, " 亿", signed=True),
            "外盘−内盘推算 · 仅最新日可选",
            bar_ratio=(min(1.0, abs(active) / 80.0) if active is not None else None),
            color=("#2E7D32" if (active is not None and active > 0)
                   else ("#C62828" if (active is not None and active < 0) else None)))
        wpct = sm.get("weighted_pct")
        self.card_pct.set_data(
            _fmt_pct(wpct, 2) if wpct is not None else "—",
            "规模加权（份额×收盘价）",
            bar_ratio=(min(1.0, abs(wpct) / 5.0) if wpct is not None else None),
            color=("#2E7D32" if (wpct is not None and wpct >= 0)
                   else ("#C62828" if wpct is not None else None)))

        # 双榜
        self.rank_volume.set_rows(
            ov.get("rank_volume") or [],
            formatter=lambda v: f"{v:.2f}×", hot=1.8,
            empty_text="暂无放量数据（先刷新）")
        self.rank_flow.set_rows(
            ov.get("rank_flow") or [],
            formatter=lambda v: f"{v:+.2f}亿", diverging=True,
            empty_text="暂无份额净申购数据（先刷新）")

        # 快照
        self._render_snapshot(ov.get("items") or [])
        # 明细
        self._render_detail(ov.get("items") or [])
        # 来源
        self._render_sources(ov)
        notes = ov.get("notes") or []
        self.lbl_notes.setText("　".join(str(n) for n in notes))

    def _render_snapshot(self, items: list[dict]) -> None:
        core = [it for it in items if it.get("group") == "core" and it.get("amount_yi") is not None]
        core.sort(key=lambda x: x.get("amount_yi") or 0, reverse=True)
        rows = core[:10]
        self.snap_table.clearSpans()
        self.snap_table.setRowCount(len(rows))
        for r, it in enumerate(rows):
            vals = [
                f"{it.get('name')}（{it.get('symbol')}）",
                _fmt_num(it.get("amount_yi"), 1),
                f"{it.get('volume_ratio'):.2f}×" if it.get("volume_ratio") is not None else "—",
                _fmt_num(it.get("net_subscription_yi"), 1, signed=True),
                _fmt_pct(it.get("pct"), 2),
                str(it.get("share_date") or it.get("data_date") or "—")
                + ("（旧）" if it.get("stale") else ""),
            ]
            for c, txt in enumerate(vals):
                cell = QTableWidgetItem(txt)
                if c >= 1:
                    cell.setTextAlignment(int(Qt.AlignmentFlag.AlignRight |
                                              Qt.AlignmentFlag.AlignVCenter))
                self.snap_table.setItem(r, c, cell)
        if not rows:
            self.snap_table.setRowCount(1)
            cell = QTableWidgetItem("暂无快照数据，点击右上角「刷新数据」")
            self.snap_table.setSpan(0, 0, 1, 6)
            self.snap_table.setItem(0, 0, cell)

    def _render_detail(self, items: list[dict]) -> None:
        self.tree.clear()
        groups = (("core", "核心关注"), ("extended", "扩展观察"), ("user", "用户自选"))
        by_group: dict[str, list[dict]] = {g: [] for g, _ in groups}
        for it in items:
            g = str(it.get("group") or "user")
            by_group.setdefault(g, []).append(it)
        for g, label in groups:
            rows = by_group.get(g) or []
            if not rows and g != "core":
                continue
            top = QTreeWidgetItem([f"{label}（{len(rows)} 只）"])
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.tree.addTopLevelItem(top)
            for it in rows:
                values = [
                    f"{it.get('name')}（{it.get('symbol')}）",
                    str(it.get("index") or "—"),
                    _fmt_num(it.get("mktcap_yi"), 1),
                    _fmt_num(it.get("amount_yi"), 1),
                    f"{it.get('volume_ratio'):.2f}×" if it.get("volume_ratio") is not None else "—",
                    _fmt_num(it.get("active_net_buy_yi"), 1, signed=True),
                    _fmt_pct(it.get("pct"), 2),
                    _fmt_num(it.get("shares_yi"), 2),
                    _fmt_num(it.get("net_subscription_yi"), 2, signed=True),
                    str(it.get("share_date") or it.get("data_date") or "—")
                    + ("（旧）" if it.get("stale") else ""),
                ]
                child = QTreeWidgetItem(values)
                tip = []
                if it.get("missing"):
                    tip.append("缺失：" + "、".join(it["missing"]))
                if it.get("nav_source") == "close_fallback":
                    tip.append("净值缺失，已用收盘价计算并标注")
                if it.get("latest_share_date") and it.get("stale"):
                    tip.append(f"最新份额日期：{it.get('latest_share_date')}")
                if tip:
                    for c in range(self.tree.columnCount()):
                        child.setToolTip(c, "；".join(tip))
                for c in range(1, self.tree.columnCount()):
                    child.setTextAlignment(c, int(Qt.AlignmentFlag.AlignRight |
                                                  Qt.AlignmentFlag.AlignVCenter))
                top.addChild(child)
            top.setExpanded(True)

    def _render_sources(self, ov: dict) -> None:
        receipts = self._receipts or {}
        updated = str(receipts.get("updated_at") or "尚未刷新")
        target = str(ov.get("target_date") or "—")
        pool_n = sum(1 for e in self._pool if e.get("enabled", True))
        self.lbl_source_summary.setText(
            f"最近刷新：{updated}　·　当前池 {pool_n} 只　·　概览数据截至 {target}　·　"
            f"评分规则 {SIGNAL_V1['version']}（推测，不构成投资建议）")
        rows = []
        for key in _SOURCE_ORDER:
            r = receipts.get(key)
            if isinstance(r, dict):
                rows.append(r)
        self.src_table.clearSpans()
        self.src_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            status = str(r.get("status") or "—")
            detail = str(r.get("error") or r.get("note") or "")
            vals = [
                str(r.get("name") or "—"),
                _STATUS_CN.get(status, status),
                str(r.get("data_date") or "—"),
                str(r.get("rows") if r.get("rows") is not None else "—"),
                str(r.get("updated_at") or "—")[:19],
                detail,
            ]
            for c, txt in enumerate(vals):
                cell = QTableWidgetItem(txt)
                if c in (2, 3, 4):
                    cell.setTextAlignment(int(Qt.AlignmentFlag.AlignRight |
                                              Qt.AlignmentFlag.AlignVCenter))
                self.src_table.setItem(i, c, cell)
        if not rows:
            self.src_table.setRowCount(1)
            self.src_table.setSpan(0, 0, 1, 6)
            self.src_table.setItem(0, 0, QTableWidgetItem("尚未刷新；点击右上角「刷新数据」抓取。"))

    # ---------------- 交互 ----------------
    def _jump_to_detail(self, symbol: str) -> None:
        self.tabs.setCurrentIndex(1)
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                child = top.child(j)
                if f"（{symbol}）" in child.text(0):
                    self.tree.setCurrentItem(child)
                    self.tree.scrollToItem(child)
                    return

    def edit_pool(self) -> None:
        dlg = PoolEditDialog(self._pool or load_pool(), parent=self)
        if dlg.exec():
            self._pool = dlg.saved_entries()
            self.refresh_page()
            self.lbl_refresh_status.setText("池已更新；新增标的如无缓存请点「刷新数据」")

    def start_refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("刷新中…")
        self.lbl_refresh_status.setText("正在刷新数据…")
        self._worker = EtfFlowRefreshWorker(
            pool=self._pool or load_pool(),
            lookback=self.state.lookback_days,
            parent=self,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        self.lbl_refresh_status.setText(f"刷新中 {done}/{total} · {msg}")

    def _on_finished(self, res: dict) -> None:
        self._worker = None
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("刷新数据")
        self.refresh_page()
        self.lbl_refresh_status.setText(
            f"已刷新：份额 {res.get('share_ok', 0)}/{res.get('codes', 0)} 只 · "
            f"净值 {res.get('nav_ok', 0)} 只 · 行情 {res.get('quotes', 0)} 只")

    def _on_failed(self, reason: str) -> None:
        self._worker = None
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("刷新数据")
        self.lbl_refresh_status.setText(f"刷新失败：{reason}")

    def cancel_refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(3000)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.cancel_refresh()
        super().closeEvent(event)

    def shutdown(self) -> None:
        self.cancel_refresh()
