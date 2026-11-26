# ui/views/scan_view.py
"""🌐 M2「全市场筛选」—— 页面本体（§7-B1/B2 主案 STEP 4）。

选某一天，让整段函数跑遍统计范围，筛出满足条件的股票列表。
**一个引擎，两种视图**：M2 = 某日纵向取行（本页）/ M3 = 跨标的按日求和（广度，后续 STEP）。

【约定（1.22 / 1.23 / 1.26 同款）】**状态全在页面，行为搬模块 + 同名薄壳**：
  · 状态字段都在这里（`_thresholds` / `_symbols` / `_names` / `_asof` / `_outcome` /
    `_guard` / `_worker` / `_open_key` / `_store`）；
  · 版式装配 → `ui/widgets/scan_layout.py`，运行流程 → `scan_flow.py`，结果渲染 → `scan_result.py`；
  · widgets 模块只读写 `p.X`，**不自己存副本**；
  · 成功判据 = 同一套断言零改动（迁移护栏会钉住本页的公共面）。
"""
from __future__ import annotations

from PyQt6.QtWidgets import QVBoxLayout, QWidget

from core.cross_section import ScanThresholds
from core.preferences import preferences
from data.formula_store import SOURCE_SCAN
from data.scan_store import get_scan_store
from ui.widgets.readiness_flow import ReadinessFlow
from ui.widgets.scan_flow import SCAN_UI_KEY, ScanFlow
from ui.widgets.scan_layout import (DRAWER_MAX_WIDTH, DRAWER_MIN_WIDTH, ScanLayout)
from ui.widgets.scan_result import ScanResult
from ui.widgets.scan_strategy_bridge import ScanStrategyBridge
from ui.workers import JobGuard

# 出厂示例：与主案 B2/P3 用的同一句（用户一进来就有可跑的东西，而不是一个空框）
DEFAULT_FORMULA = ("DIFF := EMA(C,12) - EMA(C,26);\n"
                   "DEA  := EMA(DIFF,9);\n"
                   "COND := CROSS(DIFF, DEA) AND C > MA(C,20);")


class ScanView(QWidget):
    """🌐 全市场筛选（M2）。挂载在 `backtest_module.tabs` 的第 2 个页签。"""

    hub_origin = "scan"      # v1.43：提交到后台下载队列时的发起方标识（回执只回给本页）

    def __init__(self, main_win):
        super().__init__()
        self.main_win = main_win

        # ---------------- 状态（全部在页面；widgets 模块只读写 p.X） ----------------
        self._thresholds = ScanThresholds()          # 粗筛阈值（唯一真源 = 抽屉里的控件）
        self._symbols: list = []
        self._names: dict = {}
        self._cons_meta = None                         # 成分股快照元信息 {name,count,snapshot_date}（非成分范围 = None）
        self._asof = None                            # 当前查看的基准日（None = 最新）
        self._date_touched = False                   # 用户动过基准日控件 ⇒ 体检回包不再改默认值
        self._outcome = None                         # ScanOutcome（含缓存矩阵）
        self._guard = JobGuard()                     # 竞态守卫（§9-O5）
        self._worker = None                          # CrossSectionWorker
        self._cons_worker = None                     # 指数成分解析（异步）
        self._store = get_scan_store()               # 会话内存缓存（D3，单例）
        self._open_key = None                        # 当前展开的抽屉卡片
        self._last_pane = 'fn'                       # 「⚙ 配置」的落点
        self._ui_restoring = False                   # 恢复偏好期间不回写
        self._sort_col = None                         # ★P1 结果表排序列（None = 默认命中置顶）
        self._sort_desc = False
        self._valuation = None                         # ★P5 全市场当前估值快照 {symbol:{pe,pb,total_mktcap}}
        self._valuation_date = None                    # 这份估值对应的基准日（= 数据最新交易日）
        self._valuation_worker = None                  # 后台估值拉取线程
        self._roe_cache = None                         # (报告期, {symbol: roe}) 懒读缓存
        self._valuation_guard = JobGuard()             # 估值回包竞态守卫（与扫描互不干扰）
        self._industry_worker = None                   # ★P6 后台行业映射拉取线程
        self._industry_guard = JobGuard()

        # ---------------- 装配 ----------------
        self._layout = ScanLayout(self)
        self._setup_ui()
        self._result = ScanResult(self)
        self._flow = ScanFlow(self)
        self._readiness = ReadinessFlow(self)        # 就绪度体检 + 更新到最新/滞后（D6/§7-B10，两页共用）
        # ★v1.46 / §7-B12 P3：筛选方案库桥接（载入/存为/管理；与 M3 共享一份方案池）
        self._strategy = ScanStrategyBridge(self)
        # ★1.61 / §7-B16：方案库的「载入 / 存为 / 管理」按钮**已退役** —— 统一入口 =
        #   「ƒ 库」浮窗的「📚 本页方案」区（`main_win.current_plan_api()` 路由到本页 `_strategy`）。
        # ★1.61 / §7-B16 H4：「⤒ 用最新版」= 显式动作（载入的方案其函数在总库有新版本时才出现）
        self.btn_apply_latest.clicked.connect(self._strategy.apply_latest_function)
        # ★1.61 / §7-B16：函数总库浮窗入口（H3）—— 只负责"选函数"，配置区一字不动
        self._formula_pane.btn_hub.clicked.connect(self._open_formula_hub)
        # ★1.61 / §7-B16 H6：**摘要条上那个**（常驻可见）—— 设计稿 B 定的入口位；
        #   抽屉里的那个只在抽屉打开时可见，两个按钮走同一个方法（无第二套实现）。
        self.btn_hub.clicked.connect(self._open_formula_hub)
        self._load_scan_ui()
        self._result.set_empty('还没有扫描结果 —— 选好统计范围与条件，点「▶ 开始扫描」。')
        self._readiness.start_calendar_fetch()       # 后台拉一次交易日历，喂滞后提示（§7-B10 STEP 3）

    # ==========================================
    # 装配（同名薄壳：实现都在 scan_layout）
    # ==========================================
    def _setup_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        lay.addLayout(self.build_top_bar())          # L1 操作轴（1 行）
        lay.addLayout(self.build_summary_bar())      # L2 摘要条（1 行）
        lay.addWidget(self.build_result_area(), 1)   # L0 结果区（吃满）
        self.build_overlays()                        # L3 抽屉（覆盖层，**必须最后建**）

    def build_top_bar(self):
        return self._layout.build_top_bar()

    def build_summary_bar(self):
        return self._layout.build_summary_bar()

    def build_result_area(self):
        return self._layout.build_result_area()

    def build_overlays(self):
        self._layout.build_overlays()
        self._drawer.sig_closed.connect(self.close_pane)
        self._scrim.clicked.connect(self.close_pane)
        self._drawer.sig_pane_changed.connect(self._on_pane_changed)

    # ==========================================
    # 抽屉（覆盖层；几何必须自己算，§11.5-26）
    # ==========================================
    def open_pane(self, key=None):
        """打开某张卡片；再点同一个 = 关闭（backtest 页同款交互）。"""
        if key is not None and self._open_key == key:
            key = None
        self._open_key = key
        if key is not None:
            self._last_pane = key
            self._drawer.show_pane(key)
            self._drawer.scroll_area.verticalScrollBar().setValue(0)
        self._layout_overlay()
        self._scrim.setVisible(key is not None)
        self._drawer.setVisible(key is not None)
        if key is not None:
            self._scrim.raise_()
            self._drawer.raise_()
        _flow = getattr(self, '_flow', None)
        if _flow is not None:
            _flow.sync_chip_states()     # ★1.64：胶囊高亮跟着抽屉走（与 M1 同一手感）

    def close_pane(self):
        self.open_pane(None)

    def _on_pane_changed(self, key: str):
        self._last_pane = str(key)

    def _layout_overlay(self):
        rect = self.rect()
        width = min(DRAWER_MAX_WIDTH, max(DRAWER_MIN_WIDTH, int(rect.width() * 0.42)))
        self._drawer.setGeometry(rect.width() - width, 0, width, rect.height())
        self._scrim.setGeometry(0, 0, rect.width(), rect.height())

    def resizeEvent(self, event):  # noqa: N802 —— Qt 命名
        super().resizeEvent(event)
        self._layout_overlay()

    # ==========================================
    # 行为薄壳（实现都在 scan_flow / scan_result；页面留同名入口供测试与互送）
    # ==========================================
    def start_scan(self):
        self._flow.on_run_clicked()

    def request_run(self):
        """★v1.46：供「🗂 运行历史 → ▶ 重跑」调用 —— 等名单/体检就绪后再开扫（不弹空跑）。"""
        self._flow.request_run()

    def cancel_scan(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()

    def resolve_scope(self):
        self._flow.resolve_scope()

    def refresh(self):
        """用缓存矩阵刷新当前基准日的结果（**切日期零成本**，D3）。"""
        self._flow.refresh()

    def shift_date(self, delta: int):
        self._flow.shift_date(delta)

    def jump_latest(self):
        self._flow.jump_latest()

    def reset_thresholds(self):
        self._flow.reset_thresholds()

    # ★P3 筛选方案库需要的两个接口（委托 flow；桥接只认这两个 + lbl_receipt）
    def current_config(self) -> dict:
        return self._flow.current_config()

    def apply_config(self, cfg: dict) -> None:
        self._flow.apply_config(cfg)

    def load_formula_from_hub(self, texts, params_text: str = "") -> int:
        """★1.61 / §7-B16：总库「载入到本页」—— 只回填函数与参数。

        ⚠ 红线②：粗筛阈值 / 统计范围 / 复权口径等配置**一字不动**（那些属于"方案"，不属于函数）。
        """
        clean = [str(x).strip() for x in (texts or []) if str(x or '').strip()]
        if not clean:
            return 0
        self._formula_pane.txt_formula.setPlainText(chr(10).join(clean))
        self._formula_pane.txt_params.setText(str(params_text or ''))
        # ★H7：可见回执 —— "载入了但页面一声不响"会被当成没成功（用户实测口径）
        self.lbl_receipt.setText(
            f'⤓ 已从函数库载入 {len(clean)} 段筛选条件（粗筛阈值 / 统计范围 / 复权口径一字未动）'
            '—— 点「▶ 开始扫描」按它取截面。')
        return len(clean)

    def _open_formula_hub(self) -> None:
        win = getattr(self.main_win, 'window', None)
        target = self.main_win.window() if callable(win) else self.main_win
        if hasattr(target, 'show_formula_hub_panel'):
            target.show_formula_hub_panel()

    def current_formula_draft(self) -> dict:
        """★1.61 / §7-B16：本页正在编辑的筛选条件草稿（浮窗「💾 保存当前函数」用）。

        ⚠ **只读**：不改本页任何状态（阈值 / 范围 / 复权一概不碰）。
        """
        texts = [ln.strip() for ln in
                 self._formula_pane.txt_formula.toPlainText().splitlines() if ln.strip()]
        return {'name_hint': '',
                'segments': [{'text': t, 'target': 'main'} for t in texts],
                'params_text': self._formula_pane.txt_params.text().strip(),
                'source': SOURCE_SCAN}

    def current_counts(self) -> dict:
        """当前基准日的四态计数（冒烟 / 上层用；口径与 scan 同源）。"""
        if self._outcome is None:
            return {}
        return self._outcome.counts_on(self._asof or self._outcome.asof)

    # ==========================================
    # 偏好（记住上次；坏数据逐字段回落，§9-D）
    # ==========================================
    def _load_scan_ui(self):
        """启动时恢复上次配置 —— 走与筛选方案载入**同一口径** `apply_config`（单一事实源）。"""
        raw = preferences.get(SCAN_UI_KEY)
        data = dict(raw) if isinstance(raw, dict) else {}
        if not str(data.get('formula') or '').strip():
            data['formula'] = DEFAULT_FORMULA      # 出厂示例（一进来就有可跑的东西）
        self._flow.apply_config(data)
        self._flow.apply_column_order(data.get('col_order'))   # ★P7 恢复列拖拽顺序

    def save_scan_ui(self, **_):
        """「记住上次」。⚠ 只存**轻量配置**，绝不存扫描结果（结果只进会话缓存，D3）。"""
        if getattr(self, '_ui_restoring', False):
            return
        preferences.set(SCAN_UI_KEY, {
            'scope': self.cb_scope.currentIndex(),
            'index_code': str(self.cb_index.currentData() or ''),
            'formula': self._formula_pane.txt_formula.toPlainText(),
            'params': self._formula_pane.txt_params.text(),
            'thresholds': self._filter_pane.to_thresholds().to_dict(),
            'col_order': self._flow.current_column_order(),   # ★P7 列拖拽顺序（visual→logical）
        })
