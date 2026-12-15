# core/preferences.py
"""
用户偏好持久化 (User Preferences Store)。

【设计定位】偏好属于"软件使用习惯"，不属于业务数据，
因此独立存放于 ~/.jian_data/preferences.json，与业务库 (jian_trades.db) 物理隔离。

【容错原则】任何读写失败 (文件缺失 / 内容损坏 / 权限不足) 都静默回落到默认值并记日志，
绝不允许一个偏好文件阻断主程序启动 —— 偏好永远是可有可无的"锦上添花"。

【时间精度 (time_precision)】本项目最重要的一个偏好项：
  - DATE_ONLY : 界面只呈现到"某一天"，适合波段 / 长线交易者
  - FILL_TIME : 呈现并使用真实成交时刻 (HH:MM:SS)，适合日内 / 高频交易者
  注意：它**只控制展示与排序粒度**，不改变任何盈亏数字，
  也不改变 trade_time 主锚点（永远纯日期）。因此用户随时可切换，无需重新导入。
"""
import json
import logging
import os

from config import settings

logger = logging.getLogger(__name__)

PREFERENCES_PATH = os.path.join(settings.USER_DATA_DIR, "preferences.json")

# 时间精度的两个合法取值
TIME_PRECISION_DATE = "DATE_ONLY"
TIME_PRECISION_FILL = "FILL_TIME"
TIME_PRECISION_OPTIONS = (TIME_PRECISION_DATE, TIME_PRECISION_FILL)

# 时间数据来源（写入 trade.time_source，保证"这个时刻是哪来的"永远可追溯）
TIME_SOURCE_DATE_ONLY = "DATE_ONLY"   # 交割单无时分，或用户选择忽略
TIME_SOURCE_STATEMENT = "STATEMENT"   # 交割单原生成交时间
TIME_SOURCE_MANUAL = "MANUAL"         # 用户手工补录

# 默认偏好：time_precision 留空，代表"尚未询问过用户"
DEFAULTS = {
    "time_precision": None,
    # 1.22（样板 A）：回测页界面状态 —— 低频配置默认**全部收起**（空间留给回测结果），
    # 展开状态"记住上次"（用户 2026-09-16 拍板）。
    #   {"pane": "fn"|"cond"|"index"|"risk"|"fill"|None, "last": "fn"}
    #   pane = 当前展开的编辑卡片；last = 最近用过的那张（「⚙ 编辑配置」的落点）
    "backtest_ui": None,
    # 1.23（§7-B6）：**行情工作台**界面状态 —— 与 backtest_ui 同源做法（记住上次）。
    #   {"minute_period": "5m",            # 上次用的分钟档位
    #    "main_chips": ["ma", ...],        # 工具行"最近使用"的主图叠加（MRU，前 3 可见）
    #    "sub_chips": ["volume", ...],     # 同上（副图）
    #    "rail_collapsed": False,          # 左栏是否折起
    #    "panel_page": "watch"}            # 上次停留的工具页
    "desk_ui": None,
    # 1.25（§9-U 收口）：**复盘页**界面状态 —— 宏观(日历+图表)/微观(清单+编辑)的
    # 竖向分栏高度。旧版是写死的 5:4 拉伸比，短屏上回放图被挤且无法让位；
    # 现在分栏可拖，并"记住上次"（与 backtest_ui / desk_ui 同源做法）。
    #   {"v_sizes": [560, 340]}
    "review_ui": None,
    # v6.37（§7-B1/B2 STEP 4）：**全市场筛选页**界面状态 —— 与 backtest_ui / desk_ui 同源做法。
    #   {"scope": 0|1|2,            # 统计范围：0=我的自选 1=指数成分 2=全 A 花名册
    #    "index_code": "000300",    # 上次用的指数（scope=1 时）
    #    "formula": "...",          # 上次的筛选条件（多段）
    #    "params": "N=20",          # 上次的公式参数
    #    "thresholds": {...}}       # 粗筛阈值（core.cross_section.ScanThresholds.to_dict()）
    #   ⚠ 只存轻量配置，**绝不存扫描结果**（结果只进会话缓存 data/scan_store，D3）。
    "scan_ui": None,
    # 1.29（§7-B1/B2 STEP 5）：**广度统计页（M3）**界面状态 —— 与 scan_ui 同源做法，多四样：
    #   {"range": "1y",             # 显示区间：3m/6m/1y/3y/5y/all（切区间 = 纯切片，零成本）
    #    "smooth": true,            # MA5 平滑
    #    "ratio": false,            # 占比口径（家数 ÷ 有效样本）
    #    "overlay": true,           # 指数副图
    #    "overlay_code": "sh000001"}# 副图指数（index_daily 分区；缺了自动补拉一次）
    #   ⚠ 同上：只存轻量配置，绝不存扫描结果。
    "breadth_ui": None,
    # v1.37（§7-A4）：**回测历史存档**设置 —— 自动存档开关（默认开）。
    #   {"auto": True}   # 每次回测成功出结果后自动落一份不可变快照
    #   ⚠ 只存开关；存档本体在 ~/.jian_data/backtest_results/（每份一个文件），不写进偏好。
    "backtest_archive": {"auto": True},
    # v1.45（§7-B11 后续 · 续）：**全局下载偏好** —— 批量下载节流参数的**唯一真源**。
    #   所有批量下载入口（数据管理 / 预下载弹窗 / M2/M3）均经 `DownloadHub.submit` 读这一份，
    #   “一处调、处处生效”（编辑面 = 设置页「下载与取数」组 · `ui/settings_registry.py`）。字段：
    #   {"interval": 0.6,      # 每请求发起间隔（秒）——串行：每只前等；并发：**全局**发起间隔
    #    "jitter": True,        # 随机抖动开关（±30%），打散固定频率特征
    #    "circuit_breaker": 12, # 连续失败多少次熍断（“疑似限流”）
    #    "skip_fresh": True,    # 本地已最新自动跳过（断点续传）
    #    "concurrency": 3}      # 批内并发度（1=纯串行的回滚开关；上限 4，与“宁可慢也不封 IP”一致）
    #   ⚠ force_full / 起点 / 分区是“每次任务”参数，**不进全局**。
    # ★v6.74（用户 2026-09-27 拍板 **B 档**）：默认节流从 `0.6s / K=3` 收成 **`0.5s / K=2`** ——
    #   用户实测自己的配置是 `0.3s × K=3` ≈ **10 请求/秒**（全应用最激进的一条，也是被东财限流时
    #   最先崩的）。B 档 ≈ 4 请求/秒；再遇限流会**自动降到 K=1 / 1.2s**（见 `data/em_throttle`）。
    "download_prefs": {"interval": 0.5, "jitter": True, "circuit_breaker": 12,
                       "skip_fresh": True, "concurrency": 2},
    # ★1.61（§7-B16 护栏6）：**函数总库浮窗**的界面状态 —— 与 backtest_ui / desk_ui 同源做法。
    #   {"offset": [dx, dy],   # 相对**宿主页**右上角基准位的拖动偏移（用户抓标题栏拖出来的）
    #    "asset_id": "..."}    # 上次选中的那条（再打开时接上）
    #   ⚠ H7 起浮窗是**页面内悬浮**（宿主 = 打开它的那个页面）⇒ 不再有 "open"：
    #     页面内的浮窗活不到下次启动，开机自动弹一块浮层只会在仪表盘上白占地方。
    #   ⚠ 只存界面态，绝不存函数内容（内容唯一真源永远是 formula_store）。
    "hub_ui": None,
    # ★v6.86 / §7-B15：参数研究页界面态（左栏折叠）—— 只存界面态
    "sweep_ui": None,
    # ★1.73 / §7-B16 期 0：**M3「多统计项 + 与指数关系量化」的三道闸阈值**
    #   （用户 2026-10-12 拍板：阈值可以按下面这套默认，但**必须能在界面调整、不许写死**）
    #   {"sparse_max": 5.0,    # 命中**天数**占比 < 它 ⇒ 像"事件" ⇒ 事件对齐图 / 色带可用
    #    "indep_gap": 5,       # 独立事件：与上一个被接受事件相隔 ≥ 这么多交易日才算新事件
    #    "freq_min": 30.0}     # ≥ 它 ⇒ 基本天天命中 = "状态" ⇒ 只能看占比 / IC / 回归
    #   ⚠ 口径 = 命中**天数**占比（不是家数占比）；判据唯一实现 = `core.relation_stats.gate_decision`
    #   ⚠ 合法域与交叉约束（频密闸 > 稀疏闸）在 `clamp_thresholds` 里夹，**修正必须如实回报**
    "sweep3dense": {"sparse_max": 5.0, "freq_min": 30.0, "indep_gap": 5},
    # ★2.30 / ETF-FLOW-TOPIC：交易系统子分类顺序 + 国家队跟踪界面态
    #   {"order": ["etf_flow", ...]}；用户可拖拽/管理排序
    "trading_system_ui": None,
    #   {"start_date": "", "end_date": "", "codes": [], "flow_caliber": "share_subscription",
    #    "signal_version": "signal_v1", "lookback_days": 45}
    "etf_flow_ui": None,
}


class Preferences:
    """轻量 key-value 偏好仓库，进程内共享同一份内存快照。"""

    def __init__(self, path: str = PREFERENCES_PATH):
        self.path = path
        self._data = dict(DEFAULTS)
        self.load()

    # ==========================================
    # 基础读写
    # ==========================================
    def load(self):
        """从磁盘加载偏好；文件缺失或损坏时静默回落默认值。"""
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self._data.update(loaded)
        except Exception as e:
            logger.warning(f"偏好文件读取失败，已回落默认值: {e}")
            self._data = dict(DEFAULTS)

    def save(self) -> bool:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            logger.warning(f"偏好文件写入失败: {e}")
            return False

    def get(self, key: str, default=None):
        return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value) -> bool:
        self._data[key] = value
        return self.save()

    # ==========================================
    # 语义化访问器 (Semantic Accessors)
    # ==========================================
    @property
    def time_precision(self):
        return self.get("time_precision")

    def needs_time_precision_choice(self) -> bool:
        """是否需要在首次导入时询问用户时间精度"""
        return self.get("time_precision") not in TIME_PRECISION_OPTIONS

    def set_time_precision(self, value: str) -> bool:
        if value not in TIME_PRECISION_OPTIONS:
            logger.warning(f"非法的时间精度取值: {value}")
            return False
        return self.set("time_precision", value)

    def use_fill_time(self) -> bool:
        """当前是否启用精确时分（未选择时按"仅日期"保守处理）"""
        return self.get("time_precision") == TIME_PRECISION_FILL


# 进程级单例：全程序共享同一份偏好快照
preferences = Preferences()
