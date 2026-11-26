# ui/widgets/scan_flow.py
"""🌐 M2「全市场筛选」—— 运行流程（范围解析 / 后台线程 / 进度回执 / 切日期 / 跳行情）。

【为什么这里只有"调度"】读盘、掩码、求值在 `core/cross_section`（纯计算），
缓存在 `data/scan_store`（纯内存），线程在 `ui/workers.py`（§9-O2）——
本模块只做"把用户的动作接到那条管线上"，并负责**回执的一行人话化**（§10-10）。

【竞态守卫】所有异步回包（扫描 / 成分股解析）一律过 `JobGuard.accept(job_id)`，
迟到的旧回包**直接丢弃**（§9-O5）—— 否则"快速连续操作"会出现旧结果覆盖新结果。

【切日期为什么零成本】一次扫描的矩阵本来就是**全日期**的（`asof` 不参与求值，D2/D3），
所以切日期只调 `outcome.status_on(date)` / `counts_on(date)`（纯切片），
**不进线程、不读盘、不求值**。⚠ 代价（D3 的使用纪律）：
切日期后**只显示状态**，数值快照与"为什么"明细只在扫描基准日有效 —— 不许拿旧的冒充新的。
"""
from __future__ import annotations

import logging

import pandas as pd
from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import QMessageBox

from core.cross_section import ScanThresholds
from core.preferences import preferences
from core.utils import parse_params_text
# 兼容旧打桩点：测试/旧代码会从 `scan_flow.em_throttle` / `em_market` 取门面
from data import em_market, em_throttle, net_env  # noqa: F401
from ui import settings_registry as reg             # ★v6.74：设置项默认值取注册表（唯一真源）
from ui.widgets.scan_enrich_flow import ScanEnrichMixin
from data.backtest_archive import KIND_M2, SOURCE_AUTO, BacktestArchive, build_scan_record
from data.industry_store import get_industry_store
from data.market_db import DataLakeManager
from data.scan_store import kline_zone_dir
from data.sync_service import MarketSyncService
from data.watchlist_store import WatchlistStore
from ui.widgets.custom_widgets import SYNC_ACTION_LABEL
from ui.widgets.summary_chip import set_chip_state   # ★1.64：胶囊高亮（三页同一份 chip）
from ui.widgets.readiness_flow import (constituent_failure_text,
                                       constituent_snapshot_text, mark_archived,
                                       scope_snapshot)
from ui.workers import (ConstituentsWorker, CrossSectionWorker,
                        JobGuard, SpotValuationWorker)

__all__ = ['ScanFlow', 'SCAN_UI_KEY']

# ★v6.68：行业映射**分批**抓取 —— 东财对"匿名高频"请求有频次窗（连打几十次会整段拒绝、约 30 分钟
#   自恢复，§11.5-99），而全市场行业要 ~56 页（单页 100 行）⇒ **每批只抓几页**、分几次扫描摊平。
# ★v6.69：**8 → 3**（用户实测：8 页/次仍会在一次扫描里连打 8 个请求，正好撞上"行业 + 估值"
#   同时开火的那段时间；降到 3 页后单次突发只剩 3 个请求，且全市场 ~56 页 ≈ 19 次扫描补齐，
#   补齐后长期缓存、零请求）。配合 `em_throttle` 的失败冷却，不再"越点越死"。
# ★v6.73 S2-1：页数**不再写死** —— 按档位取（登录档 10 页 / 匿名档 3 页），唯一出处 =
#   `data/em_market.py` 的 `pages_per_scan()`（双档判据与每日取数额度也在那里）。
#   保留本常量作为**匿名档默认值**（旧文档/旧断言仍可引用，语义与 `em_market` 同源）。
INDUSTRY_PAGES_PER_SCAN = 3                # 匿名档每次扫描最多补抓页数（1 页 = 100 只）

logger = logging.getLogger(__name__)


# ★v6.74：读设置项一律走注册表的唯一出口（默认值只声明一次，页面不许写第二份，§9-D）
_setting = reg.get_setting


SCAN_UI_KEY = 'scan_ui'          # 页面偏好键（core/preferences.DEFAULTS 里登记）


def _stamp_of(qdate: QDate) -> pd.Timestamp:
    """QDate → pd.Timestamp（午夜，与内核日期轴同口径）。"""
    return pd.Timestamp(qdate.toString('yyyy-MM-dd'))


def _nearest_on_axis(dates, stamp: pd.Timestamp):
    """轴外日期就近落位（与内核 scan() 的落位规则一致：平手取前一日）。

    轴上的日子原样返回；没轴返回 None（调用方自己兜底）。"""
    if dates is None or len(dates) == 0:
        return None
    stamp = pd.Timestamp(stamp)
    idx = int(dates.searchsorted(stamp))
    if idx < len(dates) and dates[idx] == stamp:
        return stamp
    cand = [c for c in (idx - 1, idx) if 0 <= c < len(dates)]
    if not cand:
        return None
    near = min(cand, key=lambda c: abs((dates[c] - stamp).days))
    return pd.Timestamp(dates[near])


class ScanFlow(ScanEnrichMixin):
    """M2 页的运行流程（只读写 `p.X`，不存状态）。"""

    def __init__(self, page):
        self.page = page
        p = self.page
        p.cb_scope.currentIndexChanged.connect(self.on_scope_changed)
        p.cb_index.currentIndexChanged.connect(self.on_index_changed)
        p.btn_config.clicked.connect(self.open_config)
        p.btn_run.clicked.connect(self.on_run_clicked)
        # ★v1.41 / §11.5-80：常驻「更新到最新」入口 —— 晚绑定（点击时才取 `p._readiness`），
        # 避免依赖"构造顺序"（本页的就绪度控制器在视图里装配，晚于本类）。
        p.btn_sync.clicked.connect(lambda: p._readiness.update_latest())
        p.btn_prev_day.clicked.connect(lambda: self.shift_date(-1))
        p.btn_next_day.clicked.connect(lambda: self.shift_date(1))
        p.btn_latest_day.clicked.connect(self.jump_latest)
        p.date_asof.dateChanged.connect(self._on_date_changed)
        p.table.itemDoubleClicked.connect(self.on_row_double_clicked)
        p.table.horizontalHeader().sectionClicked.connect(self.on_header_clicked)   # ★P1 点表头排序
        p.table.horizontalHeader().sectionMoved.connect(self._on_section_moved)     # ★P7 拖拽换列序→持久化
        p._filter_pane.btn_reset.clicked.connect(self.reset_thresholds)
        # ★v1.46：历史页「重跑」用 —— 等名单 + 体检都就绪再自动开扫（见 request_run）
        self._pending_run = False
        self._probe_done = False

    # ==========================================
    # 范围（自选 / 指数成分 / 全 A）
    # ==========================================
    def on_scope_changed(self) -> None:
        p = self.page
        p.cb_index.setVisible(p.cb_scope.currentIndex() == 1)
        self.resolve_scope()

    def on_index_changed(self) -> None:
        if self.page.cb_scope.currentIndex() == 1:
            self.resolve_scope()

    def _drop_stale_result(self, scope_key) -> None:
        """范围变了 ⇒ 丢掉上一范围的扫描结果（★v1.41 / §11.5-80）。

        【为什么必须丢】旧版从不清 `_outcome`：用户把范围从沪深300 换成中证500 后，
        结果区上方仍挂着**沪深300 的统计**（命中 6 · 300 只 / 有效样本 295/300），
        而结果区里写的是**中证500 的就绪度**（未下载 456/500）—— **两套数字同屏打架**，
        用户不知道该信哪个（用户实测截图复现）。更隐蔽的后果：`_render_readiness`
        会因此以为"已有当前范围的结果"，走"回执不动"分支、**不再给下载入口**。
        判据用 `(范围选择, 指数代码)`：**同一范围**重新解析（例如成分股解析重试）不清 ——
        否则会把用户已经跑出来的结果白丢掉。
        """
        p = self.page
        if getattr(p, '_scope_key', None) == scope_key:
            return
        p._scope_key = scope_key
        p._outcome = None
        p._asof = None
        p._result.clear()

    def resolve_scope(self) -> None:
        """把"统计范围"落成 `{标的: 名称}`。自选 / 全A 同步；指数成分**异步**（§9-H：联网走门面）。

        名单落定后**自动触发一次就绪度体检**（D6-1：告诉用户"本地能真正拿到多少只"，
        缺口给「更新到最新」动作）—— 实现只在 `ReadinessFlow`，两页共用一份。
        """
        p = self.page
        p._names = {}
        choice = p.cb_scope.currentIndex()
        # ★v1.41：范围真的变了 ⇒ 旧结果作废（见 `_drop_stale_result` 的说明）
        self._drop_stale_result(
            (choice, str(p.cb_index.currentData() or '') if choice == 1 else ''))
        if choice == 0:                                   # 我的自选
            p._cons_meta = None                           # 非成分股范围 ⇒ 无快照语义
            p._symbols = list(WatchlistStore().symbols())
            p._names = dict(WatchlistStore().names_map())
            if not p._symbols:
                p._result.set_empty('自选清单是空的 —— 先去「行情工作台」加几只自选，再来扫描。',
                                    '去行情工作台', lambda: p.main_win.switch_to('market'))
            p.lbl_scope.setText(f'{len(p._symbols)} 只')
        elif choice == 1:                                 # 指数成分（异步）
            code = str(p.cb_index.currentData() or '')
            if not code:
                return
            p._symbols = []
            p.lbl_scope.setText('解析成分股中…')
            p._result.set_empty(
                f'正在解析 {p.cb_index.currentText()} 的成分股…\n'
                f'（名单接口较慢，实测约 8~15 秒；解析完会自动体检本地数据就绪度）')
            job = p._guard.next()
            p._cons_worker = ConstituentsWorker(code, p)
            p._cons_worker.finished_signal.connect(
                lambda result, token=job: self._on_constituents(result, token))
            p._cons_worker.start()
            return
        else:                                             # 全 A 花名册
            p._cons_meta = None
            p._symbols = list(p.main_win.engine.list_stock_symbols())
            p._names = dict(p.main_win.engine.roster_names())
            if not p._symbols:
                p._result.set_empty(
                    '花名册是空的 —— 请先跑 `py scripts/sync_roster.py` 同步全市场代码。',
                    '重试', self.resolve_scope)
            p.lbl_scope.setText(f'{len(p._symbols)} 只')
        self._refresh_chips()
        if p._symbols:
            p._result.set_empty(f'范围就绪（{len(p._symbols)} 只）—— 正在体检本地数据就绪度…')
            p._readiness.start(p._symbols,
                               min_bars=p._filter_pane.to_thresholds().min_bars)
        self._maybe_run_pending()          # ★v1.46：重跑等的是"名单 + 体检都就绪"

    def _on_constituents(self, result, token: int) -> None:
        p = self.page
        if not p._guard.accept(token):                    # 迟到的旧解析直接丢
            return
        payload = result or {}
        if not payload.get('ok'):
            # ★ 人话诊断（D6/§10-10）：不再裸甩"接口未返回成分股"—— 分类说清
            #   网络挂了 / 源未收录该指数 / 代码有误，并给出替代路径（两页同款）。
            friendly = constituent_failure_text(str(payload.get('index_code') or ''),
                                                payload)
            p._result.set_empty(friendly, '重试', self.resolve_scope)
            p.lbl_scope.setText('解析失败')
            p.lbl_receipt.setText('成分股解析失败 —— '
                                  + str(payload.get('message') or payload.get('reason') or '未知原因')[:80])
            p.lbl_receipt.setToolTip(friendly)
            return
        p._symbols = [str(s) for s in (payload.get('symbols') or [])]
        # ★ 快照元信息（v6.42）：成分股每季度调换 —— 必须记住"名单是哪天的"，
        #   扫描历史基准日时才能把"幸存者偏差"说给用户，而不是默默拿今天的名单算旧日子
        p._cons_meta = {'name': str(p.cb_index.currentText()),
                        'count': len(p._symbols),
                        'snapshot_date': str(payload.get('snapshot_date') or '')}
        snap_line = constituent_snapshot_text(p.cb_index.currentText(), payload)
        # ★ 名称映射必须在这里补齐（v6.41 修复）：成分股回包只给**代码**，而自选/全A 两个
        #   分支都各自装配了 `_names` —— 漏了它 ⇒ ①结果表名称列全空；②**更隐蔽**：
        #   花名册为空 ⇒ 内核的「剔除 ST / 退市」整轮失效（内核会出警告，UI 此前把警告吞了）。
        #   名称来源与全A 同源 = `DataEngine.roster_names()`（§9-H：UI 不碰 DatabaseManager）。
        _roster = p.main_win.engine.roster_names()
        p._names = {sym: str(_roster.get(sym) or '') for sym in p._symbols}
        p.lbl_scope.setText(f'{len(p._symbols)} 只')
        p.lbl_scope.setToolTip(snap_line)
        self._refresh_chips()
        p._result.set_empty(
            f'名单就绪（{p.cb_index.currentText()} · {snap_line}）'
            f'—— 正在体检本地数据就绪度…')
        p._readiness.start(p._symbols,
                           min_bars=p._filter_pane.to_thresholds().min_bars)
        self._maybe_run_pending()          # ★v1.46：成分股是异步解析的，重跑在此接着走

    def _refresh_chips(self) -> None:
        p = self.page
        scope = p.cb_scope.currentText().replace('…', '')
        p.chip_scope.setText(f'🌐 {scope} {len(p._symbols)} 只')

    def sync_chip_states(self) -> None:
        """★1.64：摘要条胶囊的**高亮**跟着抽屉走（开着的那张 = `sel`，其余 = `on`）。

        ⚠ 与 M1 同口径（`SummaryBar.set_active`）：点胶囊打开配置后，胶囊自己必须"亮着"，
          否则用户看不出"现在开的是哪一张"（点完等于没反馈）。由页面 `open_pane` 调用。
        """
        p = self.page
        for chip, key in ((p.chip_formula, 'fn'), (p.chip_filter, 'filter'),
                          (p.chip_scope, 'scope')):
            set_chip_state(chip, 'sel' if p._open_key == key else 'on')

    # ==========================================
    # 基准日选择器（先选后扫，v6.42）
    # ==========================================
    def _on_date_changed(self, qdate) -> None:
        """用户动日期控件（日历弹窗/键入/方向键）。

        没结果 ⇒ 只更新展示，扫描时再真的传；有结果 ⇒ 按**就近交易日**零成本重切。
        ⚠ 不把选择器**改回去**到落位日：键入过程中逐段发信号，强改会打断输入；
        真正生效的日子以 lbl_day / 回执为准（程序化移动才同步控件，见 _sync_date_edit）。
        """
        p = self.page
        p._date_touched = True
        stamp = _stamp_of(qdate)
        p.lbl_day.setText(str(stamp.date()))
        if p._outcome is None:
            p.lbl_receipt.setText(f'基准日 {stamp.date()} —— 点「▶ 开始扫描」按这一天取截面。')
            return
        dates = p._outcome.result.dates
        eff = _nearest_on_axis(dates, stamp) or stamp
        p._asof = eff
        self.refresh()
        if eff != stamp:
            p.lbl_receipt.setText(f'{stamp.date()} 不是本地交易日，已就近显示 {eff.date()}。')

    def _sync_date_edit(self, stamp) -> None:
        """程序化把控件拨到某天（不发 dateChanged，不跟用户抢输入）。"""
        p = self.page
        qd = QDate.fromString(str(pd.Timestamp(stamp).date()), 'yyyy-MM-dd')
        if not qd.isValid():
            return
        latest = pd.Timestamp(stamp)
        dates = p._outcome.result.dates if p._outcome is not None else None
        if dates is not None and len(dates):
            latest = max(latest, pd.Timestamp(dates[-1]))
        p.date_asof.blockSignals(True)
        try:
            if qd > p.date_asof.maximumDate():
                p.date_asof.setMaximumDate(qd)
            if latest > p.date_asof.maximumDate():
                p.date_asof.setMaximumDate(QDate.fromString(str(latest.date()), 'yyyy-MM-dd'))
            p.date_asof.setDate(qd)
        finally:
            p.date_asof.blockSignals(False)

    # ==========================================
    # 扫描前闸门：缺数据必须**告知 + 二次确认**（用户 2026-09-21 拍板：
    # 不许"名单 429 → 有效样本 27"这种不声不响的落差）
    # ==========================================
    def _confirm_scan_with_gaps(self) -> bool:
        """→ True = 可以继续扫。体检已知有缺口 / 体检还没完成 ⇒ 弹窗让用户拍板。"""
        p = self.page
        report = p._readiness.report if getattr(p, '_readiness', None) is not None else None
        if report is not None and report.gap_count == 0:
            return True                       # 本地齐了 ⇒ 不打扰（闸门只在**有问题时**出现）
        yes = QMessageBox.StandardButton.Yes
        if report is not None:
            answer = QMessageBox.question(
                p, '本地数据不完整',
                f'统计范围 {report.total} 只里，本地缺 {report.gap_count} 只的日线文件\n'
                f'（体检：{report.summary_line()}）\n\n'
                '缺的会被记成「数据不足」，命中/有效样本只基于现有数据算 ——\n'
                f'这种结果只能看局部，不能当全市场结论。建议先「{SYNC_ACTION_LABEL}」再扫。\n\n'
                '仍要现在就基于现有数据扫描吗？',
                yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != yes:
                p.lbl_receipt.setText(f'已取消 —— 点「{SYNC_ACTION_LABEL}」把缺的数据下载齐，'
                                      f'或再点「▶ 开始扫描」。')
                return False
            return True
        answer = QMessageBox.question(
            p, '就绪度体检还没完成',
            f'范围 {len(p._symbols)} 只的本地数据体检还没跑完，可能有一大半没下载。\n'
            '现在就扫（缺的会记「数据不足」并在回执出声），还是等体检完成？',
            yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != yes:
            p.lbl_receipt.setText('等就绪度体检完成后再扫 —— 体检结果会自己出现在这里。')
            return False
        return True

    # ==========================================
    # 扫描（后台线程 + 竞态守卫 + 进度回执）
    # ==========================================
    def on_run_clicked(self) -> None:
        p = self.page
        if p._worker is not None and p._worker.isRunning():
            p._worker.cancel()                            # 再点一次 = 取消（E 节：按钮态互换）
            p.lbl_receipt.setText('取消中…')
            return
        if not p._symbols:
            p.lbl_receipt.setText('范围是空的 —— 先选好统计范围。')
            return
        formula = p._formula_pane.txt_formula.toPlainText().strip()
        if not formula:
            p.lbl_receipt.setText('筛选条件是空的 —— 点「⚙ 配置」写一段条件。')
            return
        # ★1.70 / §11.5-126：**前置检测闸** —— 与 M1「未检测不让跑」同一口径。
        #   语法 / 可判定变量 / 缺参在这里就拦下（用的是与扫描**同一道内核闸**），
        #   别让用户等一轮扫描才发现写错（那正是"写完不知道下一步"的另一半）。
        if not p._formula_pane.check_formula():
            p.lbl_receipt.setText('筛选条件没通过检测 —— 看配置抽屉里「🩺 检测条件」旁边那行说明。')
            return
        p._thresholds = p._filter_pane.to_thresholds()
        problems = p._thresholds.problems()
        if problems:
            p.lbl_receipt.setText('配置有笔误：' + '；'.join(problems))
            return
        try:
            params = parse_params_text(p._formula_pane.txt_params.text())
        except Exception as e:  # noqa: BLE001
            p.lbl_receipt.setText(f'参数写法不对：{e}')
            return
        if not self._confirm_scan_with_gaps():
            return                            # 闸门拦下：什么都没发生（不留下半截状态）

        p._asof = None                                    # 结果出来后回填（= 控件所选日，轴外由内核就近落位）
        asof = _stamp_of(p.date_asof.date())              # 先选后扫：把用户选的基准日真的传下去
        p._result.set_busy('扫描中…（读盘 → 粗筛 → 逐标的求值）')
        p.btn_run.setText('✕ 取消扫描')
        p.bar_progress.show()
        p.bar_progress.setRange(0, 1)
        p.bar_progress.setValue(0)
        p.lbl_cached.setText('')
        p.lbl_receipt.setText('准备扫描…')
        p.save_scan_ui()

        job = p._guard.next()                             # 取号：迟到的旧回包会被丢弃（§9-O5）
        p._worker = CrossSectionWorker(
            job, kline_zone_dir('kline_daily'), formula, symbols=list(p._symbols),
            params=params, thresholds=p._thresholds, asof=asof,
            names=dict(p._names), snapshot_columns=('close', 'amount', 'turnover',
                                                     'volume', 'outstanding_share'),
            store=p._store)
        p._worker.progress.connect(self._on_progress)
        p._worker.finished.connect(self._on_finished)
        p._worker.failed.connect(self._on_failed)
        p._worker.start()

    # ==========================================
    # ★v1.46：历史页「重跑」—— 等名单 + 体检都就绪再自动开扫
    # ==========================================
    def request_run(self) -> None:
        """外部（运行历史页「▶ 重跑」）请求"复用参数后立刻扫一次"。

        【为什么不能直接 `start_scan()`】旧版是 `apply_config()` + `start_scan()` 连招，两头都坏：
          ① 「指数成分」范围是**异步**解析的，`p._symbols` 此刻还是空 ⇒ `on_run_clicked`
             早退（回执"范围是空的"），用户点了重跑什么都没发生；
          ② 同步范围虽能起跑，但 `resolve_scope` 刚把体检报告清空 ⇒ 必弹
             "就绪度体检还没完成"的闸门框（重跑不该被自己的体检拦下）。
        这里改成：置一个"待跑"标记，等**名单到位**且**体检结束**后由 `_maybe_run_pending()`
        接手；**闸门照常生效**（真缺数据时仍会二次确认 —— 不绕过安全阀）。
        """
        p = self.page
        self._pending_run = True
        self._probe_done = False
        p._readiness.on_probe_done = self._on_probe_done_for_run
        p.lbl_receipt.setText('已复用参数 —— 正在解析范围 / 体检本地数据，就绪后自动开始扫描…')
        self._maybe_run_pending()

    def _on_probe_done_for_run(self) -> None:
        self._probe_done = True
        self._maybe_run_pending()

    def _maybe_run_pending(self) -> None:
        """名单 + 体检都就绪 ⇒ 真正开跑；否则等下一次回调。"""
        if not self._pending_run:
            return
        p = self.page
        if not p._symbols:
            return                              # 成分股还在异步解析
        if p._readiness.report is None and not self._probe_done:
            return                              # 体检还没结束
        self._pending_run = False
        p._readiness.on_probe_done = None
        self.on_run_clicked()

    def _on_progress(self, done: int, total: int, note: str) -> None:
        p = self.page
        if total > 0:
            p.bar_progress.setRange(0, total)
            p.bar_progress.setValue(done)
            p.lbl_receipt.setText(f'扫描 {done}/{total} · {note}')
        else:
            p.lbl_receipt.setText(str(note))

    def _restore_buttons(self) -> None:
        p = self.page
        p.btn_run.setText('▶ 开始扫描')
        p.bar_progress.hide()

    def _on_finished(self, job_id: int, outcome) -> None:
        p = self.page
        if not p._guard.accept(job_id):                   # 竞态守卫：迟到回包丢弃
            return
        self._restore_buttons()
        if outcome is None:                               # 用户取消（内核明确不回半成品）
            p.lbl_receipt.setText('已取消 —— 没有留下任何半成品结果。')
            if p._outcome is not None:
                self.refresh()                            # 回到上一次的有效结果
            else:
                p._result.set_empty('已取消。')
            return
        p._outcome = outcome
        p._asof = outcome.asof
        self._sync_date_edit(outcome.asof)                # 控件跟上真正算的那天（含就近落位）
        seconds = outcome.elapsed_ms / 1000.0
        counts = outcome.counts_on(p._asof)
        text = (f"扫描 {counts.get('total', 0)} 只 · 命中 {counts.get('hit', 0)}"
                f" · 有效样本 {counts.get('valid', 0)} · 用时 {seconds:.2f} s"
                + ('（缓存命中，未重算）' if outcome.cached else ''))
        # ★ 内核警告必须有出口（v6.41）：内核对"剔除 ST 未生效"这类口径残缺**出过声**，
        #   但 UI 此前把 warnings 整个吞掉 —— 静默 ≠ 没发生（§10-10：禁止静默）。
        warns = list(getattr(outcome.result, 'warnings', None) or [])
        if warns and not outcome.cached:
            text += ' · ⚠ ' + warns[0] + ('' if len(warns) == 1 else f'（等 {len(warns)} 条）')
        # ★ 幸存者偏差提示（v6.42）：成分股是**当前快照**，基准日更早 ⇒ 名单不是那时的
        meta = getattr(p, '_cons_meta', None)
        if (meta and p.cb_scope.currentIndex() == 1 and meta.get('snapshot_date')
                and outcome.result.asof is not None
                and pd.Timestamp(outcome.result.asof)
                < pd.Timestamp(meta['snapshot_date'])):
            text += (f' · ⚠ 成分是 {meta["snapshot_date"]} 的当前名单，'
                     f'基准日更早 ⇒ 幸存者偏差（非时点名单）')
        tip = ('⚠ ' + '\n⚠ '.join(warns)) if warns else ''
        p.lbl_receipt.setText(text)
        p.lbl_receipt.setToolTip(tip)
        self._refresh_chips()
        self.refresh(resize=True)          # ★新扫描 ⇒ 重测一次列宽（排序/切日期不再重测）
        self._auto_archive(outcome)         # ★P4：非缓存的新扫描落一份 kind=M2 快照
        self._maybe_note_data_gap(outcome)  # ★v6.74 S2-4：数据不足很多 ⇒ 提示先预下载（设置可关）
        # ★v6.74（用户拍板）：**扫描先出结果，行业/估值在后台按轮补到表里**（见 scan_enrich）。
        #   两条旧路径降级为**兜底**：补全被关掉 / 池子为空时才走；
        #   分页通道（全市场 56 页）只在兜底或用户显式打开 `em.legacy_paging` 时才跑。
        _enriching = self._start_enrich(outcome)
        if not _enriching:
            self._maybe_fetch_valuation(outcome)   # ★P5：看的是最新交易日时，后台拉当前估值填 B 层列
        if (not _enriching) or bool(_setting('em.legacy_paging', False)):
            self._maybe_fetch_industry()           # ★P6：行业映射为空时后台抓一次（持久缓存）

    def _auto_archive(self, outcome) -> None:
        """扫描完成落一份 `kind=M2` 不可变快照（§7-B12 P4 · v1.46 重做）。

        受「每次回测 / 扫描自动存档」开关（`backtest_archive.auto`）控制；
        **缓存命中不重复落**（没新东西）；成功后补一行**可见回执**（旧版纯静默，
       用户根本不知道存了）；存档失败只记日志，**绝不拖挂扫描回执**（与 M1 同款容错）。
        """
        p = self.page
        if outcome is None or outcome.cached:
            return
        if not bool((preferences.get('backtest_archive') or {}).get('auto', True)):
            return
        try:
            counts = outcome.counts_on(outcome.asof)
            label, code = scope_snapshot(p, counts.get('total', 0))   # ★带指数名（旧版会丢）
            rid = BacktestArchive().save(build_scan_record(
                p.current_config(), kind=KIND_M2, scope_label=label, scope_code=code,
                counts=counts, asof=outcome.asof, source=SOURCE_AUTO))
            if rid:
                p._last_archive_id = rid
                mark_archived(p, label)
        except Exception as e:  # noqa: BLE001
            logger.warning('全市场筛选：自动存档失败（忽略）: %s', e)

    # ==========================================
    # ★P5 B 层估值（当前值：仅基准日==数据最新交易日才取/才显，否则 '—'）
    # ==========================================
    def _valuation_for(self, stamp):
        """当前查看日与已取估值对应日一致才回估值（否则 None ⇒ 那三列 '—'）。"""
        p = self.page
        if not p._valuation or p._valuation_date is None:
            return None
        return p._valuation if pd.Timestamp(stamp).normalize() == p._valuation_date else None

    def _roe_for(self, stamp):
        """读 <= 当前查看日的最近一期财报 ROE；返回 `(map, report_date)`。"""
        p = self.page
        try:
            lake = DataLakeManager()
            day = pd.Timestamp(stamp).strftime("%Y-%m-%d")
            dates = [d for d in lake.list_zone("fin_report") if str(d) <= day]
            if not dates:
                return {}, ""
            report = max(dates)
            cache = getattr(p, "_roe_cache", None)
            if cache and cache[0] == report:
                return cache[1], report
            df = lake.load_data("fin_report", report)
            if df is None or df.empty or "symbol" not in df.columns or "roe" not in df.columns:
                return {}, report
            out = {}
            for row in df[["symbol", "roe"]].itertuples(index=False):
                try:
                    if row.roe is not None and not pd.isna(row.roe):
                        out[str(row.symbol)] = float(row.roe)
                except (TypeError, ValueError):
                    continue
            p._roe_cache = (report, out)
            return out, report
        except Exception:                      # noqa: BLE001 —— 财报读不到不影响扫描
            return {}, ""

    def _maybe_note_data_gap(self, outcome) -> None:
        """★v6.74 S2-4：**首次扫描提示**（设置页可关）——很多标的「数据不足」时给下一步建议。

        【为什么要有它】"扫完发现一大半是「数据不足」"是新用户最常见的困惑：那通常意味着
          **本地还没下过这批票的历史**（首次扫描），而不是条件写错了。
        ⚠ 只**追加**一句到回执（不动扫描结论）；判据取 `counts.insufficient`（>20% 且 ≥5 只）。
        """
        if not bool(_setting('defaults.first_scan_hint', True)):
            return
        p = self.page
        counts = getattr(getattr(outcome, 'result', None), 'counts', None) or {}
        try:
            total = int(counts.get('total') or 0)
            bad = int(counts.get('insufficient') or 0)
        except (TypeError, ValueError):
            return
        if not total or bad < max(5, int(total * 0.2)):
            return
        p.lbl_receipt.setText(
            (p.lbl_receipt.text() or '')
            + f' · ⚠ {bad}/{total} 只「数据不足」（多为本地还没下过这些票的历史）—— '
              f'建议先到「🗄 数据管理」预下载，或在设置里调默认区间')

    def _maybe_fetch_valuation(self, outcome) -> None:
        """新扫描且看的就是数据最新交易日 ⇒ 后台拉一次全市场当前估值（非阻塞、不连累扫描）。"""
        p = self.page
        dates = getattr(outcome.result, 'dates', None)
        if dates is None or len(dates) == 0:
            return
        latest = pd.Timestamp(dates[-1]).normalize()
        if outcome.asof is None or pd.Timestamp(outcome.asof).normalize() != latest:
            p._valuation, p._valuation_date = None, None   # 历史基准日：不取、不显
            return
        if p._valuation_date == latest:                     # 这份最新日已取过，不重复请求
            return
        # ★P4-2：优先用数据管理页已抓的**同日**估值快照（周末/节假日也可复用）。
        try:
            _snap = DataLakeManager().load_data("valuation", latest.strftime("%Y-%m-%d"))
            if _snap is not None and not _snap.empty and "symbol" in _snap.columns:
                p._valuation = {
                    str(r.symbol): {"pe": getattr(r, "pe", None),
                                    "pb": getattr(r, "pb", None),
                                    "total_mktcap": getattr(r, "total_mktcap", None)}
                    for r in _snap.itertuples(index=False)
                }
                p._valuation_date = latest
                self.refresh()
                return
        except Exception:                                  # noqa: BLE001
            pass
        # 没有同日快照时，**只有行情基准日就是今天**才允许抓“当前值”；
        # 否则当前 PE/PB 是今天/未来的值，贴到历史基准日就是伪造历史。
        today = pd.Timestamp.today().normalize()
        if latest != today:
            p._valuation, p._valuation_date = None, None
            _note = (f" · ⚠ 当前估值是 {today.date()} 值，行情基准日 {latest.date()} "
                     f"不一致 ⇒ PE/PB 留 —")
            if "当前估值是" not in (p.lbl_receipt.text() or ""):
                p.lbl_receipt.setText((p.lbl_receipt.text() or "") + _note)
            return
        if p._valuation_worker is not None and p._valuation_worker.isRunning():
            return
        job = p._valuation_guard.next()
        # ★v6.69：**按标的池取**（一次批量报价覆盖 100 只）—— 旧版无参 = 全市场快照，
        #   东财内部要翻 ~56 页，与行业分页抢同一份匿名额度（§11.5-100）
        p._valuation_worker = SpotValuationWorker(list(p._symbols or []), parent=p)
        p._valuation_worker.finished.connect(
            lambda data, token=job: self._on_valuation_ready(data, token))
        p._valuation_worker.start()

    def _on_valuation_ready(self, data, token: int) -> None:
        """估值回包：过守卫后存下并重画（带上 B 层列）；None ⇒ 诚实留 '—'。"""
        p = self.page
        if not p._valuation_guard.accept(token):
            return                                          # 迟到的旧回包丢弃
        if data:
            p._valuation = data
            p._valuation_date = pd.Timestamp.today().normalize()   # 当前值只属于今天
            self.refresh()                                  # 重画带上估值（不重测列宽）

    # ★v6.74 补全调度 / 行业分批 / 补全回执 → `ui/widgets/scan_enrich_flow.py`
    #   （`ScanEnrichMixin`；本类只保留扫描主链）

    def _on_failed(self, job_id: int, reason: str) -> None:
        p = self.page
        if not p._guard.accept(job_id):
            return
        self._restore_buttons()
        p.lbl_receipt.setText('扫描失败 —— ' + reason[:120])
        p.lbl_receipt.setToolTip(reason)
        p._result.set_empty('扫描失败。常见原因：公式语法 / 函数名写错；分区读不出来。',
                            '查看原因', lambda: p.lbl_receipt.setToolTip(reason))

    # ==========================================
    # 结果刷新（含**切日期零成本**）
    # ==========================================
    def refresh(self, resize: bool = False) -> None:
        p = self.page
        outcome = p._outcome
        if outcome is None:
            return
        date = p._asof or outcome.asof
        stamp = pd.Timestamp(date)
        # 只有扫描基准日才有"数值/明细"；早退路径（整份名单无文件）的 asof 是 None，
        # 它产出的 status/detail **就是那天该展示的全部内容** ⇒ 同样按基准日处理（v6.42）
        same_day = (stamp == outcome.result.asof) or outcome.result.asof is None
        counts = outcome.counts_on(stamp)
        status = outcome.status_on(stamp)
        roe_map, roe_date = self._roe_for(stamp) if same_day else ({}, "")
        p._result.render(
            counts, status,
            detail=outcome.result.detail if same_day else None,
            snapshot=outcome.result.snapshot if same_day else None,
            names=p._names, elapsed_ms=outcome.elapsed_ms, cached=outcome.cached,
            date_label=str(stamp.date()), scope_label=p.cb_scope.currentText().replace('…', ''),
            valuation=self._valuation_for(stamp), industry=get_industry_store().as_map(),
            roe=roe_map, roe_date=roe_date, resize=resize)
        p.lbl_day.setText(str(stamp.date()))
        p.lbl_cached.setText('缓存命中（未重算）' if outcome.cached else '')
        p.lbl_day.setToolTip('在交易日轴上 ◀ ▶ 移动是**零成本**的（读缓存矩阵，D3）。\n'
                             '⚠ 只有扫描基准日才有当日数值与"为什么"明细。')

    def shift_date(self, delta: int) -> None:
        p = self.page
        if p._outcome is None or p._outcome.result.dates is None:
            p.lbl_receipt.setText('没有可切换的交易日轴 —— 范围内标的本地多半没有日线，'
                                  f'先「{SYNC_ACTION_LABEL}」再扫。')
            return
        dates = p._outcome.result.dates
        current = p._asof or p._outcome.result.asof
        stamp = pd.Timestamp(current)
        idx = int(dates.searchsorted(stamp))
        if idx >= len(dates) or dates[idx] != stamp:
            idx = max(0, min(idx, len(dates) - 1))        # 轴上没有的那天 ⇒ 就近落位
        target = int(min(max(idx + delta, 0), len(dates) - 1))
        if dates[target] == stamp:
            return
        p._asof = pd.Timestamp(dates[target])
        self.refresh()                                    # 纯切片，零成本
        self._sync_date_edit(p._asof)                     # 控件跟着 ◀▶ 走

    def jump_latest(self) -> None:
        p = self.page
        if p._outcome is None:
            return
        p._asof = pd.Timestamp(p._outcome.result.dates[-1])
        self.refresh()
        self._sync_date_edit(p._asof)

    # ==========================================
    # 配置 / 跳转
    # ==========================================
    def open_config(self) -> None:
        p = self.page
        p.open_pane(p._last_pane or 'fn')

    def reset_thresholds(self) -> None:
        p = self.page
        p._filter_pane.from_thresholds(ScanThresholds())   # 「↺ 恢复默认」（D5）
        p._thresholds = ScanThresholds()
        p.save_scan_ui()
        p.lbl_receipt.setText('已恢复默认粗筛 —— 点「▶ 开始扫描」生效。')

    # ==========================================
    # ★P3 配置打包 / 还原（供筛选方案库与偏好加载共用 —— 单一事实源）
    # ==========================================
    def current_config(self) -> dict:
        """把当前筛选配置打包成可持久化快照（与 scan_ui 偏好同形，另加 adjust）。"""
        p = self.page
        return {
            'scope': p.cb_scope.currentIndex(),
            'index_code': str(p.cb_index.currentData() or ''),
            'formula': p._formula_pane.txt_formula.toPlainText(),
            'params': p._formula_pane.txt_params.text(),
            'thresholds': p._filter_pane.to_thresholds().to_dict(),
            'adjust': 'qfq',
        }

    def apply_config(self, cfg: dict) -> None:
        """把一份配置快照整体还原进页面（缺字段逐个回落默认；与 `_load_scan_ui` 共用同一口径）。

        还原后手动触发一次 `resolve_scope`（范围/指数可能变了 ⇒ 重新解析名单与体检）。
        """
        cfg = cfg or {}
        p = self.page
        p._ui_restoring = True
        try:
            try:
                index = int(cfg.get('scope') or 0)
            except (TypeError, ValueError):
                index = 0
            p.cb_scope.setCurrentIndex(index if 0 <= index < p.cb_scope.count() else 0)
            p.cb_index.setVisible(p.cb_scope.currentIndex() == 1)
            code = str(cfg.get('index_code') or '')
            if code:
                idx = p.cb_index.findData(code)
                if idx >= 0:
                    p.cb_index.setCurrentIndex(idx)
            p._formula_pane.txt_formula.setPlainText(str(cfg.get('formula') or ''))
            p._formula_pane.txt_params.setText(str(cfg.get('params') or ''))
            thresholds = ScanThresholds.from_dict(cfg.get('thresholds'))
            p._thresholds = thresholds
            p._filter_pane.from_thresholds(thresholds)
        finally:
            p._ui_restoring = False
        p.resolve_scope()

    def on_header_clicked(self, col: int) -> None:
        """★P1 点表头 → 切换排序态后重画（排序是展示层，四态计数仍走 `tally_status` 唯一口径）。

        默认命中置顶；点数值/文本列 = 全局排序；点状态列 = 复位。未扫描（无结果）时不响应。
        ★P7：拖拽换列序后 visual≠logical，sectionClicked 传的是**视觉列号**，需转回逻辑列号。
        """
        p = self.page
        if p._outcome is None:
            return
        logical = p.table.horizontalHeader().logicalIndex(col)
        if p._result.toggle_sort(logical):
            self.refresh()

    # ==========================================
    # ★P7 列顺序拖拽自定义（visual→logical 持久化到 scan_ui）
    # ==========================================
    def current_column_order(self) -> list:
        """当前列视觉顺序（每个视觉位上的 logical 索引），供 scan_ui 持久化。"""
        header = self.page.table.horizontalHeader()
        return [header.logicalIndex(v) for v in range(self.page.table.columnCount())]

    def apply_column_order(self, order) -> None:
        """恢复列序（visual→logical）。非法/长度不符（旧档）→ 保持默认不动。"""
        p = self.page
        header = p.table.horizontalHeader()
        n = p.table.columnCount()
        if not order or len(order) != n or sorted(order) != list(range(n)):
            return
        p._restoring_order = True
        try:
            for visual, logical in enumerate(order):
                if header.logicalIndex(visual) != logical:
                    header.moveSection(header.visualIndex(logical), visual)
        finally:
            p._restoring_order = False

    def _on_section_moved(self, *_a) -> None:
        """拖拽换列序后持久化（加载期抑制，避免恢复时回写）。"""
        p = self.page
        if getattr(p, '_restoring_order', False):
            return
        p.save_scan_ui()

    def on_row_double_clicked(self, item) -> None:
        """双击结果行 → 行情工作台打开该股（E 节：**不另做看图器**）。

        ⚠ 首列 `#` 行号入表后，代码/名称列索引各 +1（代码=1、名称=2）。
        """
        p = self.page
        row = item.row()
        sym_item = p.table.item(row, 1)
        if sym_item is None:
            return
        symbol = str(sym_item.text())
        name = str(p.table.item(row, 2).text()) if p.table.item(row, 2) else ''
        if not symbol:
            return
        p.main_win.page_market.load_symbol(symbol, name)
        p.main_win.switch_to('market')
