# ui/widgets/scan_layout.py
"""🌐 M2「全市场筛选」—— 版式装配（§7-B1/B2 主案 E 节 · 样板 A）

【版式分层（§10-14）】页签（沿用 `backtest_module` 壳）→ **L1 操作轴**（统计范围 · 基准日 · 复权，1 行）
→ **L2 摘要条**（配置 chips + 回执 + 主按钮 + 进度条，1 行）→ **L0 结果区**（吃满）
→ **L3 配置抽屉**（覆盖层，不动主区高度）—— **常驻 ≤3 行**。

【职责边界】只造控件、只排布局；**不存状态、不做取数**（状态全在页面，行为在
`scan_flow` / `scan_result`）。widgets 模块构造只收 `page`，方法内一律 `p = self.page`。

【复用与诚实注记】`EditPane` / `EditDrawer` / `ClickCatcher` 定义在 `ui/widgets/backtest_panes.py`
（1.22 定稿的样板 A 构件）—— 本文件直接 import，**择机上收 `custom_widgets`**
（本轮不动已验证文件，§7-G 纪律）。
"""
from __future__ import annotations

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                             QProgressBar, QSizePolicy, QTableWidget, QTableWidgetItem,
                             QTextEdit, QVBoxLayout, QWidget)

from data.akshare_feed import INDEX_PRESETS
from ui.widgets.backtest_panes import (CARD_QSS, ClickCatcher, EditDrawer, EditPane,
                                       number_spin)
from ui.widgets.summary_chip import build_chip, chip_qss   # ★1.64：chip 的**三页唯一来源**
from ui.widgets.scan_result import KPI_EMPTY_HTML   # ★1.64：小号 KPI 卡的空白态
from ui.widgets.styles import (KPI_CARD_QSS, SUMMARY_GHOST_QSS,  # ★1.64：三页同一张脸
                               SUMMARY_RUN_QSS)
from ui.widgets.custom_widgets import (COMBO_QSS, FLAT_QSS,
                                        SYNC_ACTION_LABEL, NoWheelComboBox,
                                        NoWheelDateEdit, TAB_QSS_OFF, TAB_QSS_ON,
                                        date_edit_qss, hint_icon, mini_label)
from ui.widgets.custom_widgets import mono_font_css   # ★v1.46 §10-15 开源等宽栈（唯一出口）
from ui.widgets.scan_result import STATUS_BG, STATUS_FG

__all__ = ['ScanLayout', 'ScanFormulaPane', 'ScanFilterPane',
           'KPI_KEYS', 'TABLE_COLUMNS', 'DAY_HINT']

# 抽屉几何（与 backtest.py 同款口径，§11.5-26）
DRAWER_MIN_WIDTH = 420
DRAWER_MAX_WIDTH = 560

# 结果表列（顺序即列序；首列 `#` = 随显示顺序重算的行号；★P2 涨幅/量/市值、★P5 估值、★P6 行业）
TABLE_COLUMNS = ('#', '代码', '名称', '行业', '收盘', '当日%', '当月%', '当年%',
                 '成交额(万)', '成交量(万手)', '换手率%',
                 '市盈率', '市净率', 'ROE%(报告期)', '总市值(亿)', '流通市值(亿)',
                 '状态', '说明')

# KPI 顺序（E 节：三态 + 有效样本 + 用时；**数据不足必须显式**，绝不并进"未命中"）
KPI_KEYS = ('hit', 'miss', 'insufficient', 'filtered', 'valid', 'elapsed')

DAY_HINT = '◀ ▷ 在扫描结果的交易日轴上移动；切日期**零成本**（读的是缓存矩阵，不重算）'

# 基准日可选的硬下限（再早的日期本地也没有日线，给了也扫不出东西；
# 上限由就绪度体检回传的「本地最新交易日」动态收紧，见 readiness_flow）
ASOF_MIN_YEAR = 2010


def _chip(text: str, tooltip: str = '', state: str = 'on') -> QPushButton:
    """摘要条胶囊 —— ★1.64 起**与 M1 同源**（`summary_chip.build_chip`，四态药丸）。

    ⚠ 旧版引的是 `custom_widgets.CHIP_QSS_ON`（**恒绿**）⇒ M2/M3 的 chip 与 M1 长得不是
      一回事（用户报的"三套设计语言"的病根之一）；恒绿本身还是**假状态**：所有 chip
      都像在报警。样式唯一来源 = `ui/widgets/summary_chip.py`。
    """
    return build_chip(text, tooltip, state)


# ==========================================
# ① ƒ 函数（多段公式；**最后一条变量语句**就是判定变量 —— core.cross_section.scan 的约定）
# ==========================================
class ScanFormulaPane(EditPane):
    def __init__(self, parent=None):
        super().__init__('fn', 'ƒ 筛选条件（可多段 · 共享变量池）', '#1976D2', 'ƒ 筛选条件', parent)
        # ★1.61 / §7-B16：函数总库浮窗入口（M2/M3 共用本窗格 ⇒ 一处改动两页都有）——
        #   只负责"从总库选函数回填"，粗筛阈值/范围/复权等配置一字不动（红线②）。
        self.btn_hub = QPushButton('ƒ 库')
        self.btn_hub.setStyleSheet(FLAT_QSS)
        self.btn_hub.setToolTip('从「函数总库」选一个函数回填到这里（非模态浮窗，随时可关）；'
                                '函数的管理与编辑在「ƒ 函数库」页')
        self.add_head(self.btn_hub)
        self.txt_formula = QTextEdit()
        self.txt_formula.setPlaceholderText(
            "例：\nDIFF := EMA(C,12) - EMA(C,26);\nDEA  := EMA(DIFF,9);\n"
            "COND := CROSS(DIFF, DEA) AND C > MA(C,20);")
        self.txt_formula.setMinimumHeight(150)
        self.txt_formula.setStyleSheet(
            "QTextEdit { " + mono_font_css() + " font-size: 12.5px; }")
        self.txt_formula.setToolTip(
            "可写多段 `变量 := 表达式;`；**最后一条变量**就是判定变量（也可在下方指定）。\n"
            "函数与「单股回测」「行情」叠加同一套引擎 —— 口径一致。")
        self.body_lay.addWidget(self.txt_formula)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(mini_label('参数'))
        self.txt_params = QLineEdit()
        self.txt_params.setPlaceholderText('N=20;M=60（可空）')
        self.txt_params.setStyleSheet(
            "QLineEdit { border:1px solid #E0E0E0; border-radius:8px; padding:5px 8px; }")
        row.addWidget(self.txt_params, 1)
        self.body_lay.addLayout(row)

        # ★1.70 / §11.5-126：**写完就能点的检测出口**（M2/M3 共用本窗格 ⇒ 一处改动两页都有）。
        #   【为什么必须有】此前 M2/M3 只有"点「▶ 开始扫描」之后才会发现的错误" —— 语法写错、
        #   没有可判定变量、参数没填…… 用户写完条件不知道下一步该干什么（与 M1 同一个体验缺口，
        #   用户 2026-10-11 实测报的就是这个）。
        #   【口径】**语法与可判定变量照抄内核同一道闸**（`core/cross_section.scan()` 编译段：
        #   `parse_program` + `output_names` 非空 + unsupported 只提示）；**缺参**用与 M1 同一个
        #   `probe_missing_parameters`（否则同一段函数"这里说能跑、那里说缺参"，§11.5-11）。
        #   ⚠ 绝不在这里另写一套"看起来像校验"的规则 —— 两套口径必然打架。
        check_row = QHBoxLayout()
        check_row.setSpacing(8)
        self.btn_check = QPushButton('🩺 检测条件')
        self.btn_check.setStyleSheet(FLAT_QSS)
        self.btn_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check.setToolTip('检查语法 / 列出可判定的变量（最后一条即默认判定变量）/ '
                                  '探测缺少的参数 / 指出本期不渲染的绘图函数\n'
                                  '与「▶ 开始扫描」用的是**同一道内核闸**：检测不过一定扫不动')
        self.btn_check.clicked.connect(self.check_formula)   # 自接线 ⇒ M2/M3 两页零改动
        check_row.addWidget(self.btn_check)
        self.lbl_check = QLabel('尚未检测 —— 写完条件点左边「🩺 检测条件」')
        self.lbl_check.setWordWrap(True)
        self.lbl_check.setStyleSheet('font-size: 11.5px; color: #8A94A6;')
        check_row.addWidget(self.lbl_check, 1)
        self.body_lay.addLayout(check_row)

    # ---------- 检测（唯一实现；M2/M3 共用本窗格）----------
    def check_formula(self) -> bool:
        """语法 + 可判定变量 + 缺参 —— **与真正扫描同一道闸**，写完就能点。

        :return: True = 现在可以扫（不代表一定命中）；False = 现在扫一定报错，回执已说清原因。
        """
        from core.formula.program import (FormulaProgramError, parse_program,
                                          probe_missing_parameters)
        from core.utils import parse_params_text, synthetic_bars

        text = self.txt_formula.toPlainText().strip()
        if not text:
            self._set_check(False, '❌ 筛选条件是空的 —— 先写一段「变量 := 表达式」的条件。')
            return False
        try:
            program = parse_program(text)
        except FormulaProgramError as e:
            self._set_check(False, f'❌ {e}')
            return False
        except Exception as e:                       # noqa: BLE001 —— 引擎异常也要给人话
            self._set_check(False, f'❌ {type(e).__name__}: {e}')
            return False
        names = list(getattr(program, 'output_names', None) or [])
        if not names:
            self._set_check(False, '❌ 没有可判定的变量 —— 请写成「变量名 := 表达式」'
                                   '（最后一条即默认判定变量）。')
            return False
        params = parse_params_text(self.txt_params.text())
        try:
            missing, _ = probe_missing_parameters([program], params, synthetic_bars(120))
        except FormulaProgramError as e:
            self._set_check(False, f'❌ {e}')
            return False
        if missing:
            self._set_check(False, f'❌ 缺少参数：{"、".join(sorted(missing))}'
                                   f' —— 在「参数」里填好再检测。')
            return False
        unsupported = list(getattr(program, 'unsupported', None) or [])
        msg = (f'✅ 检测通过 · 可判定变量：{"、".join(names)}'
               f'（最后一条「{names[-1]}」为默认判定变量）')
        if unsupported:
            msg += f'；本期不渲染的绘图函数已忽略：{"、".join(unsupported)}'
        self._set_check(True, msg)
        return True

    def _set_check(self, ok: bool, message: str) -> None:
        """检测回执（唯一出口）：正文里看得见 + 全文进 tooltip（长文案不截断，§10-10 不静默）。"""
        self.lbl_check.setText(message)
        self.lbl_check.setToolTip(message)
        self.lbl_check.setStyleSheet(
            f'font-size: 11.5px; color: {"#2E7D32" if ok else "#C62828"};')


# ==========================================
# ② 🎚 粗筛漏斗（D5：内置默认 + 全部可调 + 「↺ 恢复默认」；单位走用户量纲 §10-10）
# ==========================================
class ScanFilterPane(EditPane):
    """粗筛阈值 ↔ 控件的**唯一换算处**（界面用 亿元 / %，内核用 元 / 小数）。"""

    def __init__(self, parent=None):
        super().__init__('filter', '🎚 粗筛漏斗（先便宜筛，再精算）', '#E65100', '🎚 粗筛', parent)

        def _row(label: str, tip: str, spin: QDoubleSpinBox, suffix: str = ''):
            lay = QHBoxLayout()
            lay.setSpacing(6)
            lay.addWidget(mini_label(label))
            lay.addWidget(spin)
            if suffix:
                lay.addWidget(QLabel(suffix))
            lay.addStretch()
            hint = hint_icon(tip)
            lay.addWidget(hint)
            self.body_lay.addLayout(lay)
            return spin

        self.spin_amount = number_spin('成交额下限（元）。0 = 关掉这一项', 0.0, 0.0, 1e6, 2)
        self.spin_price = number_spin('收盘价下限（元）。0 = 关掉这一项', 0.0, 0.0, 1e5, 2)
        self.spin_bars = number_spin('有效数据至少多少个交易日（新上市股记「数据不足」）。0 = 关掉', 0.0,
                                     0.0, 5000, 0)
        self.spin_turnover = number_spin('换手率下限（%）。0 = 关掉这一项', 0.0, 0.0, 100.0, 2)
        self.spin_mktcap = number_spin('流通市值下限（亿元）。0 = 关掉这一项', 0.0, 0.0, 1e5, 1)

        _row('成交额 ≥', '当日成交额下限（元）。设 0 = 不启用', self.spin_amount, '亿元')
        _row('价格 ≥', '收盘价下限（元）。设 0 = 不启用', self.spin_price, '元')
        _row('上市 ≥', '有效数据 ≥ 多少个交易日（不足记「数据不足」，不是"未命中"）',
             self.spin_bars, '个交易日')
        _row('换手率 ≥', '当日换手率下限（%）。⚠ 东财兜底源没有该列 ⇒ 那些股记「数据不足」，绝不当 0',
             self.spin_turnover, '%')
        _row('流通市值 ≥', '收盘 × 流通股本。⚠ 同上，缺列记「数据不足」', self.spin_mktcap, '亿元')

        check_row = QHBoxLayout()
        check_row.setSpacing(10)
        self.chk_suspended = QCheckBox('剔除停牌（量 = 0）')
        self.chk_st = QCheckBox('剔除 ST / 退市（按当前名称）')
        self.chk_limit = QCheckBox('剔除一字板（高 = 低）')
        for chk, tip in ((self.chk_suspended, '停牌日该股没有可判定数据 ⇒ 记「数据不足」'),
                         (self.chk_st, '只能按**当前**名称过滤，历史 ST 不可追溯（界面如实标注）'),
                         (self.chk_limit, '一字板当天无法成交，剔除')):
            chk.setToolTip(tip)
            check_row.addWidget(chk)
        check_row.addStretch()
        self.body_lay.addLayout(check_row)

        foot = QHBoxLayout()
        foot.addStretch()
        self.btn_reset = QPushButton('↺ 恢复默认')
        self.btn_reset.setStyleSheet(FLAT_QSS)
        self.btn_reset.setToolTip('恢复主案 D5 的内置默认（成交额 5000 万 / 价格 2 元 / 上市 250 日 / '
                                  '非停牌 / 剔 ST / 剔一字板；换手率与市值默认关闭）')
        foot.addWidget(self.btn_reset)
        self.body_lay.addLayout(foot)

    # ---------- 阈值 ⇄ 控件（唯一换算处） ----------
    def from_thresholds(self, th) -> None:
        """内核小数口径 → 界面用户量纲（亿元 / %）。"""
        self.spin_amount.setValue((th.min_amount or 0.0) / 1e8)
        self.spin_price.setValue(float(th.min_price or 0.0))
        self.spin_bars.setValue(float(th.min_bars or 0))
        self.spin_turnover.setValue((th.min_turnover or 0.0) * 100.0)
        self.spin_mktcap.setValue((th.min_float_mktcap or 0.0) / 1e8)
        self.chk_suspended.setChecked(bool(th.exclude_suspended))
        self.chk_st.setChecked(bool(th.exclude_st))
        self.chk_limit.setChecked(bool(th.exclude_limit))

    def to_thresholds(self):
        """界面用户量纲 → 内核小数口径。**0 = 关掉这一项**（D5：关掉即不参与漏斗）。"""
        from core.cross_section import ScanThresholds
        return ScanThresholds(
            min_amount=(self.spin_amount.value() * 1e8) or None,
            min_price=self.spin_price.value() or None,
            min_bars=int(self.spin_bars.value()) or None,
            exclude_suspended=self.chk_suspended.isChecked(),
            exclude_st=self.chk_st.isChecked(),
            exclude_limit=self.chk_limit.isChecked(),
            min_turnover=(self.spin_turnover.value() / 100.0) or None,
            min_float_mktcap=(self.spin_mktcap.value() * 1e8) or None,
        )


# ==========================================
# 装配器
# ==========================================
# ③ 🌐 统计范围（★1.64：从 L1 操作轴**搬进配置抽屉**）
# ==========================================
class ScanScopePane(EditPane):
    """🌐 统计范围卡（自选 / 指数成分 / 全 A + 只数）。

    【为什么搬家】用户实测口径："这组（统计范围 / 指数 / N 只）**建议直接坐进配置里面**，
    这样会稍微美观些；右边的日期按你设计的样式摆。" ⇒ 顶栏只留"选哪天 + 口径 + 配置入口"，
    范围这种**低频大件**进抽屉（与 M1 的"低频配置收进抽屉"是同一个道理，§10-14）。

    ⚠ 控件仍**同时挂在页面上**（`p.cb_scope` / `p.cb_index` / `p.lbl_scope` 属性名不变）——
      联动逻辑（`scan_flow.on_scope_changed`）与既有断言因此一行都不用改。
    """

    def __init__(self, page, parent=None):
        super().__init__('scope', '🌐 统计范围（自选 / 指数成分 / 全 A）', '#1976D2',
                         '🌐 范围', parent)
        p = page
        p.cb_scope = NoWheelComboBox()
        p.cb_scope.addItems(['我的自选', '指数成分…', '全 A 花名册'])
        p.cb_scope.setStyleSheet(COMBO_QSS)
        p.cb_scope.setToolTip('自选 / 指数成分 / 全 A。⚠ 先小范围跑通，再放开全 A（主案 G-STEP 4）')
        self.body_lay.addWidget(p.cb_scope)

        p.cb_index = NoWheelComboBox()
        for code, name in INDEX_PRESETS.items():
            p.cb_index.addItem(f'{name} {code}', code)
        p.cb_index.setStyleSheet(COMBO_QSS)
        p.cb_index.hide()
        p.cb_index.setToolTip('选一个指数，抓它的成分股（走 MarketSyncService，§9-H）')
        self.body_lay.addWidget(p.cb_index)

        p.lbl_scope = QLabel('')
        p.lbl_scope.setStyleSheet('font-size: 11.5px; color: #8A94A6;')
        self.body_lay.addWidget(p.lbl_scope)

        hint = QLabel('范围决定"分母"：命中 / 未命中 / 数据不足都以它为准；'
                      '改范围会重新体检本地数据是否就绪（未下载会先提示，不静默空跑）。')
        hint.setWordWrap(True)
        hint.setStyleSheet('font-size: 11px; color:#8A94A6;')
        self.body_lay.addWidget(hint)


# ==========================================
class ScanLayout:
    """M2 页的版式装配（只造控件 / 排布局；行为在 `scan_flow`，渲染在 `scan_result`）。"""

    def __init__(self, page):
        self.page = page

    # ---------- L1 操作轴 ----------
    def build_top_bar(self) -> QHBoxLayout:
        """★1.64：只留"选哪天 + 口径 + 配置入口"（范围那组已搬进 🌐 统计范围卡）。"""
        p = self.page
        lay = QHBoxLayout()
        lay.setSpacing(8)

        lay.addWidget(mini_label('基准日'))
        # —— 先选后扫（用户 2026-09-21 拍板）：日期必须**扫描前就能自由选**
        #   （日历弹窗 + 直接键入），不能只靠 ◀▶ 在结果轴上挪；默认落在本地最新
        #   交易日（就绪度体检回包后自动校准，见 readiness_flow）。
        p.date_asof = NoWheelDateEdit()
        p.date_asof.setCalendarPopup(True)
        p.date_asof.setDisplayFormat('yyyy-MM-dd')
        p.date_asof.setMinimumDate(QDate(ASOF_MIN_YEAR, 1, 1))
        p.date_asof.setMaximumDate(QDate.currentDate())
        p.date_asof.setDate(QDate.currentDate())
        p.date_asof.setStyleSheet(date_edit_qss())
        p.date_asof.setToolTip('先选日期再点「▶ 开始扫描」——扫描就按这一天取截面；\n'
                               '选到周末/节假日会**就近落到最近的交易日**（回执会说明）。\n'
                               '扫完后也可以改：切日期读的是缓存矩阵，零成本不重算。')
        lay.addWidget(p.date_asof)

        # 基准日诚实化（§7-B10 STEP 4）：上限=本地最新（防选了扫不出），要更近先“更新到最新”
        p.lbl_asof_hint = QLabel('')
        p.lbl_asof_hint.setStyleSheet('font-size: 11px; color: #8A94A6;')
        p.lbl_asof_hint.setToolTip('基准日只能选到本地已有数据的最新交易日；若需更近的日子，'
                                   '先点空态的「⬆ 更新到最新交易日」把数据拉齐，上限会自动抬升。')
        lay.addWidget(p.lbl_asof_hint)

        p.btn_prev_day = QPushButton('◀')
        p.btn_next_day = QPushButton('▶')
        p.btn_latest_day = QPushButton('最新')
        for btn in (p.btn_prev_day, p.btn_next_day, p.btn_latest_day):
            btn.setStyleSheet(FLAT_QSS)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        p.btn_prev_day.setToolTip(DAY_HINT)
        p.btn_next_day.setToolTip(DAY_HINT)
        p.btn_latest_day.setToolTip('跳到扫描结果里最新的交易日（同样零成本）')
        p.lbl_day = QLabel('—')
        p.lbl_day.setStyleSheet('font-size: 13px; font-weight: bold; color: #1F2430;')
        lay.addWidget(p.btn_prev_day)
        lay.addWidget(p.lbl_day)
        lay.addWidget(p.btn_next_day)
        lay.addWidget(p.btn_latest_day)

        p.lbl_adjust = QLabel('前复权')
        p.lbl_adjust.setStyleSheet(
            'font-size: 11.5px; color: #1976D2; border:1px solid #BBDEFB;'
            'border-radius:8px; padding:3px 8px;')
        p.lbl_adjust.setToolTip('本轮只用前复权一种口径（与「单股回测」同口径）。\n'
                                '不复权分区尚未备齐 —— 备齐前不在界面上假装支持（主案 D8）。')
        lay.addWidget(p.lbl_adjust)

        # ★1.64：口径与日期在左、配置入口在右（用户："右边的日期…按你设计的样式摆放" ⇒ 本条
        #   操作轴的排布照 `design/1.64-m2m3-restyle/a-m2-全市场筛选.html` 的 L1）。
        lay.addStretch()
        p.btn_config = QPushButton('⚙ 配置')
        p.btn_config.setStyleSheet(FLAT_QSS)
        p.btn_config.setCursor(Qt.CursorShape.PointingHandCursor)
        p.btn_config.setToolTip('打开配置抽屉（筛选条件 / 粗筛 / 统计范围 —— 也可以直接点摘要条上的胶囊）')
        lay.addWidget(p.btn_config)
        return lay

    # ---------- L2 摘要条 ----------
    def build_summary_bar(self) -> QHBoxLayout:
        p = self.page
        lay = QHBoxLayout()
        lay.setSpacing(6)

        p.chip_formula = _chip('ƒ 条件 —', '当前筛选条件')
        p.chip_filter = _chip('🎚 粗筛 —', '粗筛阈值')
        p.chip_scope = _chip('🌐 范围 —', '统计范围（标的域与只数）')
        # ★1.64：胶囊**可点开对应配置** —— 与 M1 摘要条同一个手感：点开、再点收起、开着的那张高亮。
        #   用户实测："M1 里面的 chip 都是可以点击然后对应到配置里相应功能的，M2/M3 没看到这部分"。
        for chip, key in ((p.chip_formula, 'fn'), (p.chip_filter, 'filter'),
                          (p.chip_scope, 'scope')):
            chip.setToolTip(chip.toolTip() + ' —— 点击打开这张配置卡（再点收起）')
            chip.clicked.connect(lambda _=False, k=key: p.open_pane(k))
            lay.addWidget(chip)

        # ★1.61 / §7-B16：旧「📚 载入 / 💾 存为 / 管理」已退役 —— 统一收进「ƒ 库」浮窗的
        #   「📚 本页方案」区。用户口径：M1 的策略库与 M2/M3 的方案库**本质是同一件事**，
        #   却各占一排按钮 ⇒ 用户根本认不出背后是同一个库；现在同一个入口、同一张行脸。
        lay.addStretch()

        p.lbl_receipt = QLabel('还没有扫描过 —— 选好范围与条件后点「▶ 开始扫描」')
        p.lbl_receipt.setStyleSheet('font-size: 11.5px; color: #8A94A6;')
        # 窄屏不撑窗：水平方向 Ignored ⇒ 长文本不会抬高窗口最小宽度（详情走 tooltip / 结果区）
        p.lbl_receipt.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(p.lbl_receipt, 1)

        # ★1.61 / §7-B16 H6：**函数总库入口**（常驻可见）—— 设计稿 B 把三页入口定在**摘要条**上。
        #   此前它只长在"抽屉里的公式卡片"上，而抽屉默认关着 ⇒ 用户**根本看不到入口**
        #   （★1.61 实测：`_formula_pane.btn_hub.isVisible()` 为 False）。抽屉里那个保留：
        #   抽屉是遮罩，打开时会盖住摘要条，写条件时就近取库还得靠它。
        p.btn_hub = QPushButton('ƒ 库')
        p.btn_hub.setStyleSheet(SUMMARY_GHOST_QSS)      # ★1.64：与 M1 的次级动作同一张脸
        p.btn_hub.setCursor(Qt.CursorShape.PointingHandCursor)
        p.btn_hub.setToolTip('打开「ƒ 函数总库」浮窗：选一个函数载入到本页，'
                             '或把本页正在写的条件存进总库（管理与编辑在左轨「ƒ 函数库」页）')
        lay.addWidget(p.btn_hub)

        # ★1.61 / §7-B16 H4：「⤒ 用最新版」**默认隐藏** —— 只有"载入的方案其函数在总库已有
        #   新版本"时才出现（`ScanStrategyBridge.prompt_stale` 显隐）。它是 L4 附属级动作，
        #   不是新常驻行（§10-14）。不点它 ⇒ 方案里的函数保持原样（红线②，默认动作）。
        p.btn_apply_latest = QPushButton('⤒ 用最新版')
        p.btn_apply_latest.setStyleSheet(FLAT_QSS)
        p.btn_apply_latest.setCursor(Qt.CursorShape.PointingHandCursor)
        p.btn_apply_latest.setToolTip('把总库里这条函数的最新版本取过来替换筛选条件；'
                                      '粗筛阈值 / 统计范围 / 复权口径等配置一字不动。')
        p.btn_apply_latest.hide()
        lay.addWidget(p.btn_apply_latest)

        p.bar_progress = QProgressBar()
        p.bar_progress.setRange(0, 1)
        p.bar_progress.setValue(0)
        p.bar_progress.setTextVisible(False)
        p.bar_progress.setFixedWidth(120)
        p.bar_progress.hide()
        lay.addWidget(p.bar_progress)

        # ★v1.41 / §11.5-80：**常驻**「更新到最新」入口。
        # 【为什么必须常驻】旧版唯一的"补数据"入口是结果区的空态按钮，而它只在
        #   `_outcome is None`（还没有扫描结果）时出现 ⇒ **一旦扫过一次，整页就再也
        #   找不到"更新/补齐数据"的地方**（用户实测：范围切到中证500、体检说未下载 456，
        #   页面上没有任何入口）。入口不该依赖结果区的显示状态。
        #   文字与空态按钮、以及各处**指称它的文案**同源（`SYNC_ACTION_LABEL`）。
        p.btn_sync = QPushButton(SYNC_ACTION_LABEL)
        # ★1.64：做成 **chip 样式**（用户实测："单独一段字看着比较难受"）——
        #   它本来就是个"一键动作"，与摘要条上的胶囊同族才对；flat 蓝字在摘要条里像一段说明文字。
        p.btn_sync.setStyleSheet(chip_qss('on'))
        p.btn_sync.setCursor(Qt.CursorShape.PointingHandCursor)
        p.btn_sync.setToolTip(
            '把当前范围的数据补齐/更新到**最近一个已收盘定稿的交易日**\n'
            '（当日日线 15:05 后才定稿；此前不拉，避免半截数据入库）。\n'
            '已是最新的标的会**自动跳过、不发请求** —— 周末 / 节假日 / 盘中几乎瞬时完成。\n'
            '只补未下载的少数几只时，点它也够了（与旧版的"补齐"入口是同一个动作）。\n\n'
            '⚠ 口径固定 = **前复权**日线（`kline_daily`）：筛选/回测都以"连续价格"为前提，'
            '不复权在除权日会跳空、会把指标与命中判定带偏。'
            '行情页当前选的是哪个口径**与本按钮无关**；不复权那份在「🗄 数据管理」单独维护。')
        lay.addWidget(p.btn_sync)

        p.btn_run = QPushButton('▶ 开始扫描')
        p.btn_run.setCursor(Qt.CursorShape.PointingHandCursor)
        # ★1.64：主操作用**与 M1 同一枚**（蓝底实心）—— 旧版是自定义的一份，
        #   三页并排时看不出"哪个是主按钮"（正是"三套设计语言"之一）。
        p.btn_run.setStyleSheet(SUMMARY_RUN_QSS)
        p.btn_run.setToolTip('按当前条件与范围取截面（跑完把命中清单铺到下方）')
        lay.addWidget(p.btn_run)
        return lay

    # ---------- L0 结果区 ----------
    def build_result_area(self) -> QFrame:
        p = self.page
        card = QFrame()
        card.setStyleSheet(CARD_QSS)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(8)

        # —— 标题行：口径必须印在标题上（E 节）——
        head = QHBoxLayout()
        head.setSpacing(8)
        p.lbl_title = QLabel('某一天的全市场筛选')
        p.lbl_title.setStyleSheet('font-size: 14px; font-weight: bold; color: #1F2430;')
        head.addWidget(p.lbl_title)
        head.addStretch()
        p.lbl_cached = QLabel('')
        p.lbl_cached.setStyleSheet('font-size: 11px; color: #8A94A6;')
        head.addWidget(p.lbl_cached)
        lay.addLayout(head)

        # ★1.64：卡片头下加 1px 分隔（与样板 / M1 的卡片头同款）—— 让"标题行"与内容分开一档，
        #   不再是一片糊在一起的白。
        _sep = QFrame()
        _sep.setFixedHeight(1)
        _sep.setStyleSheet('background:#F2F5F9;')
        lay.addWidget(_sep)

        # —— KPI 行：**小号 KPI 卡**（★1.64 · 用户口径：这一页主角是命中清单 ⇒ KPI 当配角，
        #    白底小卡 + 标签与值同行、值 17px；不再是一排彩色药丸 —— 既轻，也不抢清单的眼）——
        kpis = QHBoxLayout()
        kpis.setSpacing(8)
        p.kpi = {}
        for key in KPI_KEYS:
            pill = QLabel(KPI_EMPTY_HTML)
            pill.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            pill.setStyleSheet(KPI_CARD_QSS)
            pill.setToolTip('还没有结果')
            p.kpi[key] = pill
            kpis.addWidget(pill, 1)          # 等宽：6 枚并排铺满，不挤成一堆
        lay.addLayout(kpis)

        # —— 结果表（只读 + 单选；双击 → 行情工作台，E 节"不另做看图器"）——
        p.table = QTableWidget()
        p.table.setColumnCount(len(TABLE_COLUMNS))
        p.table.setHorizontalHeaderLabels(TABLE_COLUMNS)
        p.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        p.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        p.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        p.table.setAlternatingRowColors(True)
        p.table.verticalHeader().setVisible(False)
        header = p.table.horizontalHeader()
        # ⚠ 列宽模式用 Interactive（可手动拖）而**不是 ResizeToContents**：后者是动态测宽，
        #   每插一格都全表重测 —— 全 A 5000+ 行直接把 UI 线程冻死（v6.42 卡死根因）。
        #   宽度由 `scan_result._render_table` 填完数据后**一次性** resizeColumnsToContents 算出。
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)   # # 行号（窄）
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)   # 代码
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)       # 名称（吃剩余宽）
        for col in range(3, len(TABLE_COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        # ★P7 / §7-B12：表头可拖拽换列序（**只改视觉顺序，逻辑列序不变** ⇒ item(r,逻辑列) 仍成立）。
        #   拖完由 scan_flow 把 visual→logical 顺序存进 scan_ui，下次启动恢复。
        header.setSectionsMovable(True)
        p.table.setStyleSheet(
            "QTableWidget { gridline-color:#EEF1F5; font-size:12px; }"
            "QHeaderView::section { background:#F7F9FC; border:none;"
            " padding:4px 6px; font-weight:bold; color:#5A6474; }")
        lay.addWidget(p.table, 1)

        # —— 空态（三种空态都给下一步动作，E 节"禁止静默"）——
        empty = QWidget()
        empty_lay = QVBoxLayout(empty)
        empty_lay.setContentsMargins(8, 26, 8, 26)
        empty_lay.setSpacing(10)
        p.lbl_empty = QLabel('还没有可展示的结果')
        p.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        p.lbl_empty.setStyleSheet('font-size: 13px; color:#8A94A6;')
        p.lbl_empty.setWordWrap(True)
        empty_lay.addWidget(p.lbl_empty)
        p.row_empty_action = QHBoxLayout()
        p.row_empty_action.addStretch()
        p.btn_empty_action = QPushButton('')
        p.btn_empty_action.setStyleSheet(
            "QPushButton { background:#E8F1FF; color:#1976D2; font-weight:bold;"
            " padding:6px 14px; border-radius:8px; border:none; }"
            "QPushButton:hover { background:#D6E8FF; }")
        p.btn_empty_action.hide()
        p.row_empty_action.addWidget(p.btn_empty_action)
        p.row_empty_action.addStretch()
        empty_lay.addLayout(p.row_empty_action)
        p.empty_box = empty
        lay.addWidget(empty, 1)
        p.table.hide()

        # —— 口径脚注 ——
        p.lbl_foot = QLabel('口径：统计范围 · 前复权 · 粗筛后精算 · **数据不足不计入命中**'
                            ' · 双击任意一行 → 行情工作台打开该股')
        p.lbl_foot.setStyleSheet('font-size: 11px; color:#B4BECB;')
        lay.addWidget(p.lbl_foot)
        return card

    # ---------- L3 配置抽屉（覆盖层；必须**最后**创建 —— 堆叠顺序 = 创建顺序）----------
    def build_overlays(self) -> None:
        p = self.page
        # ★1.64：多一张「🌐 统计范围」卡（从 L1 搬进来）—— 顺序 = 抽屉里的先后，
        #   前两张的**下标不动**（`_formula_pane` / `_filter_pane` 的既有引用全都不用改）。
        p._panes = [ScanFormulaPane(), ScanFilterPane(), ScanScopePane(p)]
        p._formula_pane = p._panes[0]
        p._filter_pane = p._panes[1]
        p._scrim = ClickCatcher(p)
        p._scrim.setStyleSheet('QFrame { background: rgba(15, 22, 34, 0.28); }')
        p._scrim.hide()
        p._drawer = EditDrawer(p._panes, p)
        p._drawer.hide()
