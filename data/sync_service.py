# data/sync_service.py
"""
行情同步服务 (Market Sync Service) —— 数据湖「增量维护」的统一门面 (v5.8)。

【为什么要有这一层】
  §9-H 记录的架构债：行情页（当时是 `ui/views/market.py`，**v6.12 已删除**、现为
  `ui/views/trading_desk.py`）与 `ui/views/backtest.py` 各自直接
  import `AkShareFeed` 拉数，"本地有没有 → 要不要拉 → 怎么合并 → 怎么落盘"这套流程
  在 UI 层形成了两份实现。本服务把这件事收敛成**唯一一份**，
  UI 只认本门面（§10-3 架构纪律：UI 绝不直接发网络请求 / 直接读写数据湖）。

【温柔抓取策略 · 防封 IP / 限速】
  用户明确要求：批量抓取必须温柔，不能让用户被封 IP 或触发限流。
  因此所有节流参数集中在 `ThrottlePolicy`，且在 UI 上可见可调：
    · 单线程串行 + 可调间隔（默认 0.6s）
    · 间隔随机抖动 ±jitter（打散"机器人固定频率"特征）
    · 失败指数退避重试（1s / 2s / 4s）
    · 连续失败熔断（默认 12 次即停，判定"疑似被限流"）
    · 本地已是最新的自动跳过（断点续传：中断后重跑不重复劳动）
      —— ★v1.40/§7-E5：「最新」以**真交易日历里最近一个已收盘定稿的交易日**为准
      （由调度层注入 `ThrottlePolicy.expected_latest`），而不是"日历日 == 今天"。
      否则周末 / 节假日 / 盘中会把全池都判成不新鲜，白跑一遍空增量（5400 只 ≈ 50 分钟）。
    · 单批上限保护（防止误触超大规模任务）

【本模块是纯 Python、零 Qt 依赖】
  这样它可被 UI 的 QThread、未来的 CLI 脚本或定时任务原样复用。
"""
from __future__ import annotations

import logging
import os
import random
import time
from dataclasses import dataclass
from datetime import date, datetime

import pandas as pd

from core.utils import MINUTE_DEPTH_DAYS, MINUTE_PERIODS, normalize_period
from data.fetch_messages import (abort_reason_text, failure_hint,
                                friendly_constituent_message, friendly_fetch_message)
from data.akshare_feed import (ADJUST_NONE, ADJUST_QFQ, DAILY_KEEP_COLUMNS,
                               AkShareFeed, last_fetch_error)
from data.asset_codes import is_fund_code
from data.futures import normalize_future_symbol, parse_future_symbol
from data.market_db import get_lake
# ★v6.72：代理指纹的**定义**已搬 `data/net_env.py`（`em_market` 传输层也要用，反向 import 会成环）；
#   这里只是把同一个对象再导出 ⇒ 老调用点与断言零改动。
from data.net_env import looks_like_proxy_error  # noqa: F401

logger = logging.getLogger(__name__)

# 数据湖分区
ZONE_KLINE = "kline_daily"
ZONE_INDEX = "index_daily"
# ★v6.13/P8 复权切换：**不复权**日线单独一个分区（两份数据无法互相推导，只能各存一份）
ZONE_KLINE_RAW = "kline_daily_raw"
# ★2.12 / ETF-LOF P1-4：场内 ETF/LOF 日线独立分区。
ZONE_ETF = "etf_daily"
# ★2.15 / P4-4：期货主连/合约独立分区，无复权。
ZONE_FUTURES = "futures_daily"
# ★2.13 / DATA-PLATFORM P4-2：财报按报告期、估值按 asof 日存。
ZONE_FIN_REPORT = "fin_report"
ZONE_VALUATION = "valuation"
# ★v6.21 / §7-B6 STEP 3（= §7 D3 分钟周期）：**分钟线分区**。
# 【为什么单独分区 + 按档位分键】分钟各档位的历史深度不同（实测 1m≈9 天 / 60m≈493 天），
# 同一标的的 1m 与 5m **无法互相推导** ⇒ 必须各存一份。
ZONE_MIN = "kline_min"
MINUTE_KEY_SEP = "@"

# 复权口径（从数据源层重新导出给 UI 用，见本文件头"UI 只认门面"的纪律）
# ⚠ ui/ 必须从这里 import，**禁止**直接 import data.akshare_feed（§9-H 红线）
__all__ = ["MarketSyncService", "ThrottlePolicy", "ADJUST_QFQ", "ADJUST_NONE",
           "ADJUST_CHOICES", "ADJUST_LABELS", "adjust_label", "zone_for_adjust",
           "ZONE_KLINE", "ZONE_KLINE_RAW", "ZONE_ETF", "ZONE_FUTURES",
           "ZONE_FIN_REPORT", "ZONE_VALUATION", "ZONE_INDEX", "ZONE_MIN",
           "estimate_seconds",
           "format_duration", "DEFAULT_DOWNLOAD_CONCURRENCY", "MAX_DOWNLOAD_CONCURRENCY",
           "short_fetch_reason", "friendly_fetch_message", "friendly_constituent_message",
           "looks_like_proxy_error", "abort_reason_text",
           "DEFAULT_MIN_DATE", "MINUTE_PERIODS", "MINUTE_DEPTH_DAYS",
           "minute_key", "split_minute_key",
           "DAILY_SETTLE_HHMM", "is_daily_bar_settled", "DAILY_ZONES"]


def minute_key(symbol: str, period: str) -> str:
    """`(标的, 分钟档位)` -> 数据湖文件名（键）。

    `DataLakeManager` 的"键"就是文件名，所以约定 `600519@5m`。
    ⚠ **页面/UI 只准调本函数**，别自己拼字符串（§11.5-19：跨模块的键必须有规范化入口，
    否则"切了 5m 却读了 1m 那份"这类串档不会报错、只会静默显示错数据）。
    """
    return f"{str(symbol or '').strip()}{MINUTE_KEY_SEP}{normalize_period(period)}"


def split_minute_key(key: str):
    """`600519@5m` -> `("600519", "5m")`；不是分钟键时返回 `(key, "")`。"""
    text = str(key or "")
    if MINUTE_KEY_SEP not in text:
        return text, ""
    symbol, _, period = text.rpartition(MINUTE_KEY_SEP)
    period_key = normalize_period(period)
    if period_key in MINUTE_PERIODS:
        return symbol, period_key
    return text, ""

ADJUST_CHOICES = (ADJUST_QFQ, ADJUST_NONE)
ADJUST_LABELS = {ADJUST_QFQ: "前复权", ADJUST_NONE: "不复权"}


def adjust_label(adjust: str) -> str:
    """复权口径的中文名（未知回落"前复权"，与全局默认一致）。"""
    return ADJUST_LABELS.get(str(adjust or ""), ADJUST_LABELS[ADJUST_QFQ])


def zone_for_adjust(adjust: str) -> str:
    """复权口径 -> 数据湖分区。

    **UI 只认这个函数，别自己拼字符串**（§11.5-19：跨模块的"键"必须有规范化入口，
    否则"切了不复权却读了前复权分区"这类串档不会报错、只会静默显示错数据）。
    """
    return ZONE_KLINE if str(adjust or "").strip().lower() == ADJUST_QFQ else ZONE_KLINE_RAW

# ★v1.44 / §7-B11 后续：真实批量下载的**默认并发档**。
# ★v6.74（用户 2026-09-27 拍板 **B 档**）：3 → **2** —— 用户自己的配置是 `0.3s × K=3`（≈**10 请求/秒**），
#   实测那正是被东财限流的形态；B 档收敛到 ≈4 请求/秒，遇限流再自动降到 K=1 / 1.2s。
#   ⚠ 与 `core/preferences.DEFAULTS['download_prefs']`（0.5s / K=2）**必须一致**（唯一真源）。
# 【为什么是 3、而不是各线程各睡 interval】提速**不靠加大请求率**（那才是封 IP 的根源），
#   而是靠"等待与网络往返重叠"：并发池共享**一把全局节流阀**（见 ui/workers.RateGovernor），
#   聚合请求发起间隔仍 == `ThrottlePolicy.interval`，只是把每只的 fetch 往返藏进别的等待里。
#   → 相同请求率下约 2× 提速，封 IP 风险与今日串行**基本持平**。
# ⚠ ★1.78（用户 2026-10-16 拍板"放开上限"）：上限 **K<=8**（旧为 4）——**默认仍是 2**：
#   默认档是"多数人一直用着"的那档，保持 v6.74 定的 B 档（0.5s × K2 ≈4 请求/秒）；
#   上限只影响**愿意冒险**的人（设置页「下载与取数」可调，文案已写明风险）。
#   两道安全网仍在：① 检测到东财限流 ⇒ **自动降到 1.2s / K=1**（`download_policy_from_prefs`）；
#   ② 调回 1 == 完全退回旧串行（零风险回滚开关）。
MAX_DOWNLOAD_CONCURRENCY = 8
# 每条请求的**网络地板**（秒）：ETA 估算用（`interval` 为 0 的激进档也不能算出"0 秒"）。
MIN_PER_REQUEST_SECONDS = 0.25
# ⚠ 这是**下载队列**（DownloadHub.submit）用的档位；`ThrottlePolicy.concurrency` 字段默认仍是 1
#   （裸构造 / 单测 / 直接起 SyncWorker 一律串行，确定性不变）。
DEFAULT_DOWNLOAD_CONCURRENCY = 2

# 【数据起点】个股/指数的默认拉取起点 = 2010-01-01（全历史）。
# 注意：它与"回测评估窗"(core/backtest.DEFAULT_START_DATE=2016) 是两回事 ——
# 数据窗只管"库里有多少历史"，评估窗只管"从哪天开始算收益"。
# 用 2010 是为了兼容市场行情页的既有行为：该页云端同步历史上就是 2010 起，
# 若收窄会让用户曾经能看到的更早 K 线凭空消失（数据主权/不静默缩水的红线）。
DEFAULT_MIN_DATE = "20100101"

# ==========================================
# 日线收盘定稿守卫 (v6.45 / §7-B10 STEP 0-1 · 单一真源)
# ==========================================
# 【为什么】盘中同步会把"今天那根未完成 bar"写进日线库，而 `_is_fresh` 只比到"天"、
# 增量起点又是 last+1 永不回补 ⇒ 半根 bar 一旦落库再也刷不掉，污染收盘口径的回测/扫描
# （成交额 / 换手 / 收盘类判定全错且界面看不出）。判据**只此一处**，M1/M2/M3 一律复用。
# 默认 15:05（A 股 15:00 收 + 5 分钟缓冲）；做成常量可配。
DAILY_SETTLE_HHMM = 1505

# 受定稿守卫约束的日线类分区（分钟 `kline_min` 本就是盘中语义，不裁）
DAILY_ZONES = (ZONE_KLINE, ZONE_KLINE_RAW, ZONE_ETF, ZONE_INDEX)

# ★v1.46（2026-09-25 用户实测复权异常）：**前复权（qfq）增量拉取的重叠窗口**（自然日）。
# 【为什么必须有】前复权的历史价**随每次除权整体漂移** ⇒ 若只从"本地末日 + 1 天"追加新行，
#   库里就留下"旧行是旧口径、新行是新口径"的**混合序列**：图上出现**假跳空**，而且两份
#   口径看起来一模一样（用户实测：指南针 300803 本地 9/18=82.00（旧口径）× 9/21=56.86
#   （新口径），而源端 qfq 其实连续 56.55 → 56.86）。
#   带重叠窗口后：**同一天用新口径覆盖旧口径**，并给 `_qfq_factor_drifted` 提供判据样本
#   ⇒ 复权因子变了就能当场发现并整段重算（见 `refresh_one` 第 3 步）。
QFQ_OVERLAP_DAYS = 10


def _num_or_none(v):
    """安全转 float；None/NaN/非数 → None（估值缺值诚实留空，不拿 0 冒充）。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def network_self_check(probe: bool = True) -> str:
    """★v6.74 / S2-1b：**网络与取数自检**（人话报告）—— 门面（§9-H：`ui/` 不直连行情源）。

    `probe=False` ⇒ 零请求（只读本机状态）；`probe=True` ⇒ 额外 1 个 `ulist`（1 只票）。
    """
    from data import em_market
    return em_market.self_check_text(probe=probe)


def fetch_enrich_map(symbols) -> dict:
    """★v6.74：**按标的批量补全**「行业 + 估值」→ `{symbol: {'industry','pe','pb','total_mktcap'}}`。

    走门面（§9-H：`ui/` 不直连行情源）—— 扫描后的**补全调度器只调它一个**。
    一次请求覆盖 100 只（行业与估值同一次拿到）；失败/空 ⇒ 回 `{}`（上层保留 '—'、绝不阻断）。
    """
    df = AkShareFeed.fetch_market_enrich(symbols)
    if df is None or df.empty or 'symbol' not in df.columns:
        return {}
    out = {}
    for rec in df.to_dict('records'):
        sym = str(rec.get('symbol') or '').strip()
        if sym:
            out[sym] = {k: rec.get(k) for k in ('industry', 'pe', 'pb', 'total_mktcap')}
    return out


def spot_valuation_map(symbols=None) -> dict:
    """★P5：**按标的**批量取当前估值 → `{symbol: {pe, pb, total_mktcap}}`（供 M2 B 层列）。

    走本门面（§9-H：任何联网抓取必须经此，ui/ 不出现 AkShareFeed 符号）。
    ★v6.69：`symbols` = 本次要看的标的池 —— **一次批量报价即可覆盖**（100 只/请求）；
    旧写法是无参全市场快照（`ak.stock_zh_a_spot_em` 内部翻 ~56 页）⇒ 与行业分页互抢匿名额度。
    `symbols` 为空 ⇒ 不联网、回 `{}`（上层诚实留 '—'）。**当前值**，只在基准日==最新交易日才用。
    """
    df = AkShareFeed.fetch_market_spot_valuation(symbols)
    if df is None or df.empty or 'symbol' not in df.columns:
        return {}
    out: dict = {}
    for row in df.itertuples(index=False):
        sym = str(getattr(row, 'symbol', '') or '')
        if not sym:
            continue
        out[sym] = {'pe': _num_or_none(getattr(row, 'pe', None)),
                    'pb': _num_or_none(getattr(row, 'pb', None)),
                    'total_mktcap': _num_or_none(getattr(row, 'total_mktcap', None))}
    return out


def fetch_industry_map() -> dict:
    """★P6（**旧**）：全市场「代码→细分行业」映射门面 —— 逐板块取成分（~80+ 连击）。

    ⚠ ★v6.68 起**不再被主流程使用**（保留仅为兼容/对照）：它正是踩中东财"匿名高频风控"的写法。
    新写法 = `fetch_industry_page()`（同一份数据的**分页直取**，见下）。
    """
    return AkShareFeed.fetch_industry_map()


def fetch_industry_page(page_start: int = 1, pages: int = 1, **kwargs) -> dict:
    """★v6.68：全市场「代码→行业」**分页直取**门面（§9-H：ui 不直连行情源）。

    走东财 `push2 clist` 的 `f100`＝所属行业（与"全市场快照 / 估值"**同源同端点**），
    **每批只抓几页** + 页间隔 ⇒ 分次摊平，不撞"匿名高频"风控（§11.5-99）。
    返回 `{"map", "page_start", "pages_done", "total_pages", "done", "error"}`；
    失败时保留失败前已抓到的页，`error` 只说明剩余页失败（绝不上抛）。
    """
    return AkShareFeed.fetch_industry_page(page_start, pages, **kwargs)


def is_daily_bar_settled(bar_date, now=None, settle_hhmm: int = DAILY_SETTLE_HHMM) -> bool:
    """某根日线 bar 是否已"收盘定稿"（纯函数 · 零 Qt · 零网络）。

    - `bar_date < 今天`  → 恒 True（历史/昨日的日线早已定稿）；
    - `bar_date == 今天` → 仅当 `now >= 今天 settle_hhmm`（默认 15:05）才 True；
    - `bar_date > 今天`  → False（未来日绝不算定稿）。

    :param bar_date: `date` / `datetime` / `pd.Timestamp` / 可被 pandas 解析的日期串
    :param now:      判定时刻（默认 `datetime.now()`；测试可注入假 now）
    """
    now = now or datetime.now()
    try:
        d = pd.Timestamp(bar_date).date()
    except (ValueError, TypeError):  # noqa: BLE001 —— 解析不了即视为未定稿（保守不写）
        return False
    today = now.date()
    if d < today:
        return True
    if d > today:
        return False
    settle = now.replace(hour=settle_hhmm // 100, minute=settle_hhmm % 100,
                         second=0, microsecond=0)
    return now >= settle


def _drop_unsettled_tail(df: pd.DataFrame, now=None,
                         settle_hhmm: int = DAILY_SETTLE_HHMM) -> pd.DataFrame:
    """落盘前裁掉"今天且未定稿"的那一根日线（历史/昨日/盘后当天一律保留）。

    幂等：已定稿或不含今天行时原样返回；无 `date` 列 / 空表原样返回。
    """
    if df is None or df.empty or "date" not in df.columns:
        return df
    now = now or datetime.now()
    today = now.date()
    try:
        dates = pd.to_datetime(df["date"], errors="coerce").dt.date
    except (TypeError, ValueError):  # noqa: BLE001
        return df
    if not (dates == today).any():          # 不含今天 ⇒ 无需判定，直接返回
        return df
    if is_daily_bar_settled(today, now, settle_hhmm):
        return df                            # 今天已定稿 ⇒ 保留当天根
    keep = dates != today
    return df[keep].reset_index(drop=True)


@dataclass
class ThrottlePolicy:
    """温柔抓取策略（防封 IP / 限速）。

    默认值的取舍：宁可慢一点，也不要把用户 IP 搞封 —— 全市场 5000 只按默认
    0.6s 间隔约需 50 分钟，这是"知情且可接受"的代价，UI 会提前把预计耗时显示出来。
    """

    interval: float = 0.6        # 串行：每只请求前的等待秒数；并发：**全局**请求发起最小间隔（节流阀聚合口径，见下 concurrency）
    jitter: float = 0.3          # 间隔随机抖动比例（0.3 = ±30%）
    # ★v1.44 / §7-B11 后续：批内并发度。**默认 1 = 完全等价旧串行**（裸构造 / 单测 /
    #   直接起 SyncWorker 一律走这条，确定性逐字节不变，也是零风险回滚开关）。
    #   真实下载队列会把它升到 `DEFAULT_DOWNLOAD_CONCURRENCY`；>1 时 `SyncWorker` 才建池，
    #   并由**共享的全局节流阀**（`ui/workers.RateGovernor`）保证聚合发起间隔仍 == interval。
    concurrency: int = 1
    max_retries: int = 3         # 单只最多重试次数（不含首次）
    backoff_base: float = 1.0    # 指数退避基数：1s → 2s → 4s
    circuit_breaker: int = 12    # 连续失败达到该数即熔断（**任意原因**）
    # ★v1.38 / §7-E2：**代理类失败单独用更小的阈值**（见下）。
    # 【为什么不能共用 12】12 连败是给"偶发网络抖动"留的余量；而本机代理瞬断时
    #   失败率是 100%（§9.3 实测：一轮里**每一只**都报 ProxyError），
    #   12 次 = 白等十几次超时（每次都好几秒）。用户该做的动作是"立刻去查代理"，
    #   不是"等一等" ⇒ 这种失败率必须**提前停手并直说原因**。
    proxy_circuit_breaker: int = 3
    skip_fresh: bool = True      # 本地已是最新的直接跳过（断点续传）
    # 【回退判据（**仅在拿不到日历时**用）= 0】只有"末日 == 今天"才算最新。
    # 不能放宽到 1：否则"昨天收盘后已同步"的标的在今天的收盘后窗口会被误跳过，
    # 永远滞后一天拿不到当日 bar（A 股日线 bar 当天收盘后才发布）。
    fresh_within_days: int = 0
    # ★v1.40 / §7-E5：**注入式"该到哪天"** = 最近一个**已收盘定稿**的交易日（`datetime.date`）。
    # 【为什么必须有】上面那条判据比的是**日历日**，而"今天"不一定是交易日 ——
    #   周末 / 法定节假日 / 盘中（< 15:05 定稿）时"末日 == 今天"永不成立 ⇒
    #   **全池每一只都判为"不新鲜"**，逐只发一次注定返空的请求：
    #   5400 只 × 0.6s ≈ 50 分钟，换来**零变化**（§7-E5 实测复核）。
    #   更刺眼的是：这些场景下 M1/M2/M3 的滞后提示**早已用真交易日历**正确判定"已最新"，
    #   于是"UI 说已最新、下载层却跑满 50 分钟"—— 两把尺子打架，用户看到的就是体验落差。
    # 【为什么是"注入"而不是在这里自己算】`data/trade_calendar` 已依赖本模块
    #   （它 import `is_daily_bar_settled`），本模块反向 import 会**成环**；
    #   且日历**每批只该取一次**（冷缓存时含一次网络），绝不能每只标的都取。
    #   ⇒ 由已持有日历的调度层（`ui/workers.SyncWorker`）注入。
    # 【`None` 的语义】完全回落到 `fresh_within_days` 那套旧判据 ⇒ **零行为变化**（可安全回滚）。
    expected_latest: date | None = None
    max_symbols: int = 20000     # 单批上限保护

    def sleep(self, sleep_fn=time.sleep):
        """按策略等待一次（带抖动）。interval<=0 时不等待"""
        if self.interval <= 0:
            return
        base = self.interval
        if self.jitter:
            base *= random.uniform(1 - self.jitter, 1 + self.jitter)
        sleep_fn(max(0.0, base))


def _catalog_record(symbol, zone, merged, source: str = "sync") -> None:
    """单只落盘后增量更新 catalog；失败只记日志，绝不影响行情保存。"""
    _catalog_dataset = {ZONE_KLINE: "bar_daily", ZONE_ETF: "etf_daily",
                        ZONE_FUTURES: "futures_daily"}.get(zone)
    if _catalog_dataset is None or os.environ.get("JIAN_CATALOG", "1") == "0":
        return
    try:
        from data.catalog import Catalog
        last = None
        if merged is not None and "date" in merged.columns and len(merged):
            last = pd.to_datetime(merged["date"], errors="coerce").max()
            last = "" if pd.isna(last) else last.strftime("%Y-%m-%d")
        Catalog().record(_catalog_dataset, symbol, last_date=last,
                         rows=0 if merged is None else len(merged),
                         source=source,
                         asset_type="etf" if zone == ZONE_ETF else "stock")
    except Exception as e:  # noqa: BLE001
        logger.info("catalog 记录失败 [%s]: %s", symbol, e)


class MarketSyncService:
    """行情同步门面：状态查询 + 增量/全量刷新 + 合并去重落盘 + 名册类查询。

    对外 API:
        status(symbol, zone)          -> {cached, last_date}
        refresh_one(symbol, zone, ...) -> {ok, symbol, rows, added, skipped, message, ...}
        fetch_index_constituents(code) -> {ok, symbols, reason, message}   # v6.9 收编
    """

    def __init__(self):
        self.lake = get_lake()

    # ==========================================
    # 名册类查询（成分股等"名单"，非行情序列）
    # ==========================================
    def fetch_index_constituents(self, index_code: str, policy: ThrottlePolicy = None,
                                 sleep_fn=time.sleep) -> dict:
        """抓取指数成分股名单 —— **联网抓取的唯一入口**（§9-H 红线）。

        【为什么必须收编到这里】成分股不是时间序列（不落数据湖），但它同样是
        **联网抓取**。§9-H 划的红线是"任何联网抓取必须经本门面"—— 若 UI 线程
        自己 `import AkShareFeed` 发请求，就重演了当初 kline 直连的老问题
        （§9-T4-①：`ConstituentsWorker` 曾直接调行情源）。
        收编之后 `ui/` 全层**不再出现 `AkShareFeed` 符号**，且有源码级断言守门。

        :return: {"ok": bool, "symbols": [str], "index_code": str,
                  "reason": "ok"/"no_data"/"network"/"error", "message": str,
                  "count": int, "snapshot_date": str}   # v6.42：只数与快照日供 UI 诚实上报
        """
        index_code = str(index_code or "").strip()
        result = {"ok": False, "symbols": [], "index_code": index_code,
                  "reason": "", "message": "", "count": 0, "snapshot_date": ""}
        if not index_code:
            result["message"] = "未指定指数代码"
            return result

        policy = policy or ThrottlePolicy()
        try:
            # 与行情同步共用同一套温柔节流：名单接口也不破例猛拉
            policy.sleep(sleep_fn)
            df = AkShareFeed.fetch_index_constituents(index_code)
        except Exception as e:  # noqa: BLE001 —— 网络层异常绝不外泄到 UI
            logger.warning(f"指数成分股解析异常 [{index_code}]: {e}")
            result["reason"] = _classify_error(e)
            result["message"] = str(e)
            return result

        symbols = []
        snapshot_date = ""
        if df is not None and not df.empty and "symbol" in df.columns:
            symbols = [str(s).strip() for s in df["symbol"].dropna().tolist() if str(s).strip()]
            if "snapshot_date" in df.columns:
                vals = [str(v).strip() for v in df["snapshot_date"].tolist() if str(v).strip()]
                snapshot_date = max(vals) if vals else ""
        if not symbols:
            # 行情源"没有这个指数的名单"与"网络挂了"是两回事，必须区分（§10-10）
            result.update(reason="no_data", message="接口未返回成分股")
            return result

        result.update(ok=True, symbols=symbols, reason="ok", message="OK",
                      count=len(symbols), snapshot_date=snapshot_date)
        return result

    # ==========================================
    # ★v1.45 / §7-B11 后续：全市场当日快照（秒补“只差当天”的批量入口）
    # ==========================================
    def fetch_spot_snapshot(self, symbols=None, allow_fallback: bool = False) -> dict:
        """**按标的**批量取当天日线快照 → `{symbol: {open,high,low,close,volume,amount,turnover,outstanding_share,prev_close}}`。

        联网唯一出口（§9-H）：内部只调 `AkShareFeed.fetch_market_spot_daily(symbols)`（单位已在该层归一）。
        ★v6.69：**只抓清单里的标的**（100 只/请求）—— 旧写法是"全市场 56 页"，与行业分页同时开火
        ⇒ 把东财匿名额度自己打光（§11.5-100）。`symbols` 为空 ⇒ 不联网、回 `{}`。
        失败/空 ⇒ 回 `{}`（调用方据此诚实回退逐只，**绝不因快照挂了而报错中断整批**）。
        ★2.06 / P2：`allow_fallback=True` 时东财空/失败后走新浪批量报价备源
        （当前报价，不含 PE/PB/换手；只给日快照用）。默认关闭，保持旧路径确定性。
        """
        want = [str(s).strip() for s in (symbols or []) if str(s).strip()]
        if not want:
            return {}
        df = AkShareFeed.fetch_market_spot_daily(want)
        if (df is None or df.empty or 'symbol' not in df.columns) and allow_fallback:
            try:
                from data.sina_market import fetch_batch_quotes
                df = fetch_batch_quotes(want)
            except Exception as e:  # noqa: BLE001 —— 备源失败仍按空表回
                logger.info("新浪批量报价备源失败: %s", e)
                df = pd.DataFrame()
        if df is None or df.empty or 'symbol' not in df.columns:
            return {}
        out = {}
        for rec in df.to_dict('records'):
            sym = str(rec.get('symbol') or '').strip()
            if sym:
                out[sym] = rec
        return out

    def fetch_market_snapshot(self, pz: int = 100, should_stop=None,
                              fallback_symbols=None) -> pd.DataFrame:
        """全市场当前日快照（东财 `clist` 56 页；只读、不落库）。

        ★2.05 / DATA-PLATFORM P1：日更的批量入口。实测 5563 行约 52s（匿名档）。
        失败返回已拿到的部分；空表表示一个都没拿到。日期由调用方用真交易日历赋。
        ★2.06 / P2：东财空/失败且给了花名册时，走新浪批量报价备源（只当前价，
        无 PE/PB/换手；够日快照用，不冒充完整报价）。
        """
        from data import em_market
        df = em_market.fetch_market_quotes(pz=pz, should_stop=should_stop)
        if (df is not None and not df.empty) or not fallback_symbols:
            return df
        try:
            from data.sina_market import fetch_batch_quotes
            return fetch_batch_quotes(fallback_symbols, should_stop=should_stop)
        except Exception as e:  # noqa: BLE001 —— 备源失败仍按空表回
            logger.info("全市场快照新浪备源失败: %s", e)
            return pd.DataFrame()

    # ==========================================
    # 状态查询
    # ==========================================
    def status(self, symbol: str, zone: str = ZONE_KLINE, period: str = None) -> dict:
        """本地缓存状态（供管理页 / 回测页判断是否需要联网）。

        :param period: 仅 `zone=ZONE_MIN` 用（分钟按档位各存一份，见 `minute_key`）
        """
        symbol = str(symbol or "").strip()
        key = minute_key(symbol, period) if zone == ZONE_MIN else symbol
        if zone == ZONE_KLINE and symbol:
            # ★2.05：状态也走统一读门面 —— 快照已落地但尚未合并时仍算“有数据”
            from data.market_store import MarketDataStore
            data = MarketDataStore(self.lake).history(symbol, zone)
            cached = not data.empty
            last_date = ""
            if cached and "date" in data.columns:
                last = pd.to_datetime(data["date"], errors="coerce").max()
                if pd.notna(last):
                    last_date = last.strftime("%Y%m%d")
            return {
                "symbol": symbol,
                "zone": zone,
                "key": key,
                "period": "",
                "cached": cached,
                "last_date": last_date,
            }
        cached = bool(symbol) and self.lake.exists(zone, key)
        return {
            "symbol": symbol,
            "zone": zone,
            "key": key,
            "period": normalize_period(period) if zone == ZONE_MIN else "",
            "cached": cached,
            "last_date": self.lake.get_latest_date(zone, key) if cached else "",
        }

    # ==========================================
    # 单只刷新
    # ==========================================
    def refresh_one(self, symbol: str, zone: str = ZONE_KLINE, force_full: bool = False,
                    min_date: str = None, policy: ThrottlePolicy = None,
                    sleep_fn=time.sleep, period: str = None,
                    spot_bar=None, spot_prev=None) -> dict:
        """
        把单个标的同步到最新（或强制全量重拉）。

        :param force_full: True = 忽略本地已有数据，从 min_date 全量重拉。
                           用于修正"前复权历史价格漂移"——增量永远修不回历史，
                           所以这个开关必须保留（UI 上叫「重新全量下载」）。
        :param min_date:   首次拉取的起点 (YYYYMMDD)，默认 DEFAULT_MIN_DATE = **2010-01-01**。
                           ⚠ 注意别写成 2016：2016 是"回测评估窗"
                           (core/backtest.DEFAULT_START_DATE)，不是"数据窗"。
                           数据窗必须保持 2010（个股全历史），写成 2016 会让用户
                           曾经能看到的 2010~2016 K 线凭空消失（§9-M3 回归，勿犯）。
        :return: {ok, symbol, zone, rows, added, skipped, first, last, message}
        """
        symbol = str(symbol or "").strip()
        policy = policy or ThrottlePolicy()
        # ★2.42 / ETF-LOF P1.5（用户 2026-12-17 拍板）：基金代码自动分流。
        #   粘贴代码/自选/M2-M3/数据管理错选股票分区时，若代码是场内基金（is_fund_code），
        #   取数与落盘统一改走 etf_daily —— 不再触发 save_data 的「禁写股票分区」护栏
        #   而被当成普通失败计入连续失败熔断；续传/重试同口径。落盘护栏本身保留。
        if zone in (ZONE_KLINE, ZONE_KLINE_RAW) and is_fund_code(symbol):
            zone = ZONE_ETF
        if zone == ZONE_FUTURES:
            parsed = parse_future_symbol(symbol)
            if parsed is None:
                return {
                    "ok": False, "symbol": symbol, "zone": zone, "key": symbol,
                    "period": "", "rows": 0, "added": 0, "skipped": False,
                    "reason": "bad_symbol", "first": None, "last": None,
                    "message": f"无效期货代码：{symbol}（示例 RB0 / RB2605）",
                    "rescaled": False,
                }
            symbol = normalize_future_symbol(symbol)
        # reason 供 UI 决定"怎么安抚用户"：
        #   "ok"/"fresh"/"no_new"  = 成功或视为成功；
        #   "proxy"                = **疑似本机代理问题**（v1.38/§7-E2：Requests 的
        #                            ProxyError 也是 OSError 子类，必须**先于** network 判定）
        #                            → 提示去查代理软件，而不是"稍后重试"；
        #   "network"              = 网络类异常（断网/超时/被限流）→ 提示稍后重试；
        #   "no_data"              = 两源都返回空 → 最可能是代码有误 / 已退市 / 长期停牌；
        #   "error"                = 其它异常。
        period_key = normalize_period(period) if zone == ZONE_MIN else ""
        # 分钟按档位各存一份 ⇒ 湖里的键 = `600519@5m`；而 `result["symbol"]` 仍回**纯标的**
        # （页面用它做竞态守卫，§9-O5 —— 页面不需要知道键的存在）。
        key = minute_key(symbol, period_key) if zone == ZONE_MIN else symbol
        result = {
            "ok": False, "symbol": symbol, "zone": zone, "key": key, "period": period_key,
            "rows": 0, "added": 0,
            "skipped": False, "reason": "", "first": None, "last": None, "message": "",
            "rescaled": False,      # ★v1.46：本次是否因"检测到除权"而整段重算了前复权历史
        }
        if not symbol:
            result["message"] = "标的为空"
            return result

        # ---- 1) 本地现状 ----
        old = pd.DataFrame() if force_full else self.lake.load_data(zone, key)
        old_rows = 0 if old.empty else len(old)
        start_date = min_date or DEFAULT_MIN_DATE
        local_last = None                     # ★v1.45：本地末日（供 spot 秒补判定）

        if not old.empty and "date" in old.columns:
            try:
                last = pd.to_datetime(old["date"], errors="coerce").max()
                if pd.notna(last):
                    local_last = last
                    # ⚠ 分钟**不做"已最新就跳过"**：它的"最新"精确到分钟（盘中每分钟都在变），
                    # 而 `_is_fresh` 只比到"天" ⇒ 盘中会把 10:00 的旧快照当成"已是今天=最新"。
                    # 分钟快照单只约 5 秒，宁可每次都真拉一次（用户点同步就是要最新）。
                    # ETF（★2.42 / P1.5）：恢复「已最新跳过」——本地末日 ≥ 最近已定稿交易日
                    #   且未选强制全量时直接跳过（不再每轮 2100 只全量重下+重算）；要刷新
                    #   分红/前复权因子由「重新全量下载」(force_full=True) 强制重拉。
                    # 期货有夜盘且交易日归属不能套 A 股日历；主动同步一律重取合并。
                    if zone not in (ZONE_MIN, ZONE_FUTURES) and not force_full \
                            and self._is_fresh(last, policy.fresh_within_days,
                                               policy.expected_latest) \
                            and policy.skip_fresh:
                        result.update(ok=True, skipped=True, rows=old_rows,
                                      first=self._first_day(old), last=last.strftime("%Y-%m-%d"),
                                      reason="fresh", message="本地已是最新，已跳过")
                        return result
                    # 增量起点 = 本地末日 **减去重叠窗口**（★v1.46 修正：旧版只从"末日+1"拉，
                    # 看似省流量，实则让前复权的历史永远修不回来 —— 见 `QFQ_OVERLAP_DAYS`）。
                    start_date = (last - pd.Timedelta(days=QFQ_OVERLAP_DAYS)).strftime("%Y%m%d")
            except Exception as e:  # noqa: BLE001
                logger.debug(f"本地末日解析失败 [{symbol}]: {e}")

        # ---- 1.5) ★v1.45 / §7-B11 后续：spot 秒补"只差当天这一根"（来自 1 次全市场快照）----
        # 仅当本地恰好只缺 `policy.expected_latest` 这一根（末日 == `spot_prev`）才追加；
        # 缺口 > 1 交易日 / 首次 / 非 qfq 日线分区 ⇒ 绝不拿 spot 造假（会留洞），自动退回网络增量。
        spot_out = self._try_apply_spot(old, local_last, symbol, zone, key,
                                        policy, spot_bar, spot_prev, result)
        if spot_out is not None:
            return spot_out

        # ---- 2) 拉取（温柔节流 + 指数退避重试）----
        # 增量模式（本地已有数据）下的"空返回"通常意味着：周末 / 节假日 / 当日 bar 尚未发布。
        # 那不是失败，不该重试、更不该计入熔断 —— 直接按"已最新"返回。
        # ⚠ 分钟：新浪固定回吐"最近 1970 根"整段快照 ⇒ 永远按"首次拉取"语义对待
        # （空返回 = 真失败，保留退避重试 + 熔断计数），绝不把网络故障美化成"已是最新"。
        # ETF 的“增量”没有意义：源端永远回全量，且必须全量重算前复权。
        incremental = (not force_full and not old.empty
                       and zone not in (ZONE_MIN, ZONE_ETF, ZONE_FUTURES))

        policy.sleep(sleep_fn)
        new = pd.DataFrame()
        etf_meta = {}
        last_err = "未返回数据"
        last_reason = ""
        _src_err = ""
        attempts = 1 if incremental else (policy.max_retries + 1)
        for attempt in range(attempts):
            try:
                new = self._fetch(symbol, zone, start_date, period_key)
                if zone == ZONE_ETF and not new.empty:
                    etf_meta = dict(getattr(new, "attrs", {}).get("etf_adjust") or {})
            except Exception as e:  # noqa: BLE001 —— 网络层异常绝不外泄到 UI
                new = pd.DataFrame()
                etf_meta = {}
                last_err = str(e)
                last_reason = _classify_error(e)
            # ★1.92 / B：读一次"数据源到底有没有报错"（读完即清，绝不跨标的残留）
            try:
                _src_err = last_fetch_error()
            except Exception:                  # noqa: BLE001
                _src_err = ""
            if not new.empty:
                break
            if _src_err and not last_reason:
                last_reason = _classify_error(_src_err)
                last_err = _src_err
            # ★1.92 / B：**源正常返回空表 = 这只票真的没有**（退市 / 长期停牌 / 代码错）⇒ **不重试**。
            #   旧版一律重试 `max_retries+1` 次（退避 1+2+4 秒）⇒ 全 A 里几百只死票白等十几分钟；
            #   用户 2026-10-29 的原话："从零和补全一样慢，到底哪里慢" —— 这是尾巴上的大头之一。
            if not _src_err and not last_reason:
                logger.debug("源正常返回但无数据（不重试，省退避时间）: %s", symbol)
                break
            # ★2.42 / P1.5：确定性数据质量问题（质量/量额闸门拒收）重试不会变好，
            #   1 次即止；也不计入连续失败熔断（worker 按 reason 分流）。
            if last_reason == "data_quality":
                break
            if attempt < attempts - 1:
                sleep_fn(policy.backoff_base * (2 ** attempt))

        if new.empty:
            # ★2.38 修复：源层把异常吞掉时只留了线程本地的 `last_fetch_error()`，
            #   `last_reason` 仍是空串 —— 旧版直接落成 reason="no_data"（真网络/代理错误
            #   被伪装成"退市/无数据"，既误导 UI 也让熔断/批处理判断失真）。这里先归类。
            if _src_err and not last_reason:
                last_reason = _classify_error(_src_err)
                last_err = _src_err
            if incremental and not last_reason:
                # 只有"源正常返回空"才是空增量（休市/未发布）；有报错必须如实失败
                old_last = self._last_day(old) or ""
                result.update(ok=True, skipped=True, rows=old_rows,
                              first=self._first_day(old), last=old_last,
                              reason="no_new",
                              message="增量区间无新数据（休市 / 当日未开盘；"
                                      "若长期如此，该股可能已退市或长期停牌）")
                return result
            result["reason"] = last_reason or "no_data"
            result["message"] = last_err if last_reason else (
                "源端正常返回空（代码有误 / 已退市 / 长期停牌 / 区间内无数据）")
            return result

        # ---- 3) 合并去重（新数据优先，便于顺带修正前复权漂移）----
        # ★v1.46 自愈（用户 2026-09-25 实测）：前复权分区**一旦发生除权，整段历史都要重算**。
        #   重叠窗口里只要有一天与源端对不上，就说明**复权因子变了** ⇒ 当场升级为**整段重拉**
        #   （一次请求），否则只覆盖重叠段会留下"更早的行还是旧口径"的半截错误。
        #   只在 qfq 分区判定：`kline_daily_raw`（不复权）与指数都不存在"因子漂移"这回事。
        rescaled = False
        if incremental and zone == ZONE_KLINE and self._qfq_factor_drifted(old, new):
            logger.info(f"检测到复权因子变化（除权/除息），整段重算前复权历史: {symbol}")
            full = pd.DataFrame()
            try:
                policy.sleep(sleep_fn)
                full = self._fetch(symbol, zone, min_date or DEFAULT_MIN_DATE, period_key)
            except Exception as e:  # noqa: BLE001 —— 网络层异常绝不外泄到 UI
                logger.warning(f"前复权整段重算失败 [{symbol}]: {e}")
            if not full.empty:
                new, merged, rescaled = full, full, True
            else:
                merged = self._merge(old, new)   # 退化：至少把重叠段修对（整段下次再试）
        elif zone == ZONE_ETF:
            # ETF 源每次回全量且已在本地算好等比前复权：整段替换，避免「旧前复权行
            # + 新前复权行」混用但 meta 被新值覆盖的静默口径漂移（P1.5 顺带收口）。
            merged = new
        else:
            merged = new if (force_full or old.empty) else self._merge(old, new)

        # ---- 3.5) 定稿守卫（§7-B10 STEP 1）：日线类分区落盘前裁掉"今天未定稿"那根 ----
        # ⚠ v1.40/§7-E5 后这是**第二道防线**（第一条是"日历感知的新鲜度判据"）：
        #   · 有日历时（`expected_latest` 非 None）盘中根本不会走到这里 —— 末日已 >= 上一交易日
        #     ⇒ 直接 `fresh` 跳过，连请求都不发；
        #   · 无日历时（None，回落旧判据）盘中会拉到今天半根 bar，仍由这里裁掉。
        # 两条路径的**自洽终点一致**：盘后本地末日=上一交易日 ⇒ 不跳过 ⇒ 起点=昨天+1=今天
        # ⇒ 拉到完整当天并落库（无需改增量起点语义）。
        if zone in DAILY_ZONES:
            merged = _drop_unsettled_tail(merged)

        # ---- 4) 落盘 ----
        if not self.lake.save_data(zone, key, merged):
            result["message"] = "落盘失败"
            return result
        if zone == ZONE_ETF and etf_meta:
            self.lake.save_etf_adjust_meta(symbol, etf_meta)
        _catalog_record(symbol, zone, merged, source="sync")

        result.update(
            ok=True, rows=len(merged), added=max(0, len(merged) - old_rows),
            first=self._first_day(merged), last=self._last_day(merged),
            reason="ok", rescaled=rescaled,
            message=("OK（检测到除权/除息，已重算整段前复权历史）" if rescaled else "OK"),
        )
        return result

    def fetch_for_repair(self, symbol: str, zone: str,
                         min_date: str = None) -> pd.DataFrame:
        """只取数、不落盘：供 `data.repair` 的质量闸门先校验再替换。

        与 `refresh_one(force_full=True)` 的区别：这里**绝不 save_data**；
        修复服务负责备份、闸门和原子替换。仅支持 OHLCV 日线分区。
        """
        if zone not in (ZONE_KLINE, ZONE_KLINE_RAW, ZONE_ETF,
                        ZONE_FUTURES, ZONE_INDEX):
            return pd.DataFrame()
        key = str(symbol or "").strip()
        if zone == ZONE_FUTURES:
            key = normalize_future_symbol(key) or ""
            if not key:
                return pd.DataFrame()
        return self._fetch(key, zone, min_date or DEFAULT_MIN_DATE)

    def refresh_fin_report(self, report_date) -> dict:
        """按报告期抓取全市场财报 → `fin_report/<YYYY-MM-DD>.parquet`。"""
        result = {"ok": False, "zone": ZONE_FIN_REPORT, "key": "", "rows": 0,
                  "reason": "", "message": ""}
        try:
            key = pd.Timestamp(report_date).strftime("%Y-%m-%d")
        except Exception:
            result.update(reason="bad_date", message=f"无效报告期: {report_date!r}")
            return result
        df = AkShareFeed.fetch_fin_report(key)
        if df is None or df.empty:
            result.update(reason="no_data", message="该报告期没有可用财报数据")
            return result
        if not self.lake.save_data(ZONE_FIN_REPORT, key, df):
            result.update(reason="save_failed", message="财报落盘失败")
            return result
        result.update(ok=True, key=key, rows=len(df), reason="ok",
                      message=f"已写入 {len(df)} 只（报告期 {key}）")
        return result

    def refresh_valuation_daily(self, symbols, asof=None) -> dict:
        """抓取**当前** PE/PB/总市值 → `valuation/<asof>.parquet`（不补历史）。"""
        result = {"ok": False, "zone": ZONE_VALUATION, "key": "", "rows": 0,
                  "reason": "", "message": ""}
        want = [str(s).strip() for s in (symbols or []) if str(s).strip()]
        if not want:
            result.update(reason="no_symbols", message="没有标的清单，无法抓取估值")
            return result
        key = pd.Timestamp(asof).strftime("%Y-%m-%d") if asof is not None \
            else datetime.now().strftime("%Y-%m-%d")
        df = AkShareFeed.fetch_valuation_snapshot(want, asof=key)
        if df is None or df.empty:
            result.update(reason="no_data", message="估值源没有返回数据（可能被限流/未登录）")
            return result
        if not self.lake.save_data(ZONE_VALUATION, key, df):
            result.update(reason="save_failed", message="估值落盘失败")
            return result
        result.update(ok=True, key=key, rows=len(df), reason="ok",
                      message=f"已写入 {len(df)} 只（{key} 当前估值快照）")
        return result

    @staticmethod
    def _spot_prev_close_ok(old: pd.DataFrame, spot_bar: dict,
                            tol: float = 1e-3) -> bool:
        """快照"昨收"与本地最后一根收盘是否一致 —— **"今天有没有除权/除息"的现场判据**（只此一处）。

        【为什么用它】除权日的"昨收"是**除权调整后**的昨收（行情商通行约定，否则当日涨跌幅会显示
          成除权造成的 -30% 假跌）。所以：
            · 相等（≤ `tol` 相对差）⇒ 今天没除权 ⇒ 秒补当天这一根**自洽**；
            · 不等（> `tol`）⇒ 今天除权/除息 ⇒ 前复权因子变了、历史需要整段重算 ⇒ **秒补必须让路**；
            · 判据缺失（快照没带昨收 / 非数值 / 本地非正价）⇒ 返回 False（**宁可多跑一次真请求**，
              也不抄近路 —— 正确性优先于省流量）。
        【为什么是 0.1%】同源同口径下"没除权"时两者应当**完全相等**（分价位），0.1% 已很宽松；
          而最小的除权/除息（小额分红）也在这之上，所以不会漏。
        """
        try:
            _raw = (spot_bar or {}).get("prev_close")
            if _raw is None:
                return False
            prev_close = float(_raw)
            if "close" not in old.columns:
                return False
            closes = pd.to_numeric(old["close"], errors="coerce").dropna()
            if closes.empty:
                return False
            last_close = float(closes.iloc[-1])
            if not (prev_close > 0 and last_close > 0):
                return False
            return abs(prev_close - last_close) / last_close <= tol
        except Exception as e:  # noqa: BLE001 —— 判据坏了就当"没有判据"，拒绝抄近路
            logger.debug(f"昨收判据失败: {e}")
            return False

    @staticmethod
    def _qfq_factor_drifted(old: pd.DataFrame, new: pd.DataFrame,
                            tol: float = 0.005) -> bool:
        """**重叠日期**上价格对不上 ⇒ 前复权的复权因子变了（除权/除息）。**只此一处判据**。

        · 只比 `close`、只在**两边都有的日期**上比（没有重叠 ⇒ 无从判断，返回 False 走普通合并）；
        · 容差 0.5%：正常行情下同一天的价格不会变，>0.5% 的差异只可能来自"复权重算"或"源端修订"，
          两者都该整段重拉（多一次请求，换来数据正确 —— 静默错值比慢一点严重得多）。
        """
        try:
            if old is None or new is None or old.empty or new.empty:
                return False
            need = {"date", "close"}
            if not need.issubset(old.columns) or not need.issubset(new.columns):
                return False
            left = pd.DataFrame({"date": pd.to_datetime(old["date"], errors="coerce"),
                                 "close": pd.to_numeric(old["close"], errors="coerce")})
            right = pd.DataFrame({"date": pd.to_datetime(new["date"], errors="coerce"),
                                  "close": pd.to_numeric(new["close"], errors="coerce")})
            both = left.merge(right, on="date", how="inner",
                              suffixes=("_old", "_new")).dropna()
            if both.empty:
                return False
            base = both["close_old"].abs().replace(0, pd.NA)
            rel = ((both["close_new"] - both["close_old"]).abs() / base)
            peak = rel.max()
            return bool(pd.notna(peak) and float(peak) > tol)
        except Exception as e:  # noqa: BLE001 —— 判据坏了不能拖垮同步
            logger.debug(f"复权漂移判据失败: {e}")
            return False

    # ==========================================
    # 内部实现
    # ==========================================
    def _try_apply_spot(self, old, local_last, symbol, zone, key, policy,
                        spot_bar, spot_prev, result):
        """★v1.45 / §7-B11 后续：若本地“只差 `expected_latest` 这一根”，用全市场快照的当天行秒补。

        命中即落库并返回 result（`reason="spot"`）；任何一条不满足 ⇒ 返回 None（交网络增量）。
        【为什么这么窄】spot 只有“当天”一根，多日缺口/首次用了会留洞——那必须逐只真拉。
        【复权自洽】qfq 最新一根 == 真实价，追加当天不漂移；但 spot **绝不**当历史复权修正通道。
        ★v6.67（用户 2026-09-25 实测："当天转赠/分红的股票，M1/M2/M3 更新到最新后拿到的都是不复权"）：
          **除权/除息闸门** —— 本函数是 `refresh_one` 主路径之外的**旁路**（命中即 return），
          所以它**绕过**了主路径第 3 步的"复权因子漂移 ⇒ 整段重拉"（v1.47 刚加的自愈）。
          而除权当天恰好就是"本地末日 == 上一交易日"这个 spot 最容易命中的形态 ⇒ 只追加当天那根、
          **历史仍按旧因子缩放** ⇒ 图上/回测里看到的就是"不复权"的样子。判据见 `_spot_prev_close_ok`
          （零额外请求）：快照"昨收" vs 本地最后一根收盘 —— 不等即今天除权，让路给网络增量
          （带重叠窗口 ⇒ 漂移判据命中 ⇒ 整段重算）。
        """
        if spot_bar is None or policy is None or spot_prev is None:
            return None
        if zone != ZONE_KLINE or policy.expected_latest is None:
            return None
        if old is None or old.empty or local_last is None:
            return None                        # 首次/无历史 ⇒ 交逐只真拉多年历史
        try:
            if (pd.Timestamp(local_last).normalize().date()
                    != pd.Timestamp(spot_prev).normalize().date()):
                return None                    # 缺口 > 1 交易日 ⇒ 绝不造假（会留洞）
        except (ValueError, TypeError):
            return None
        if not self._spot_prev_close_ok(old, spot_bar):
            return None                        # ★v6.67：今天除权/除息（或判据缺失）⇒ 秒补让路
        try:
            row = {k: v for k, v in dict(spot_bar).items() if k in DAILY_KEEP_COLUMNS}
            row['date'] = pd.Timestamp(policy.expected_latest).normalize()
            row['symbol'] = symbol
            new = pd.DataFrame([row])
        except Exception:  # noqa: BLE001 —— 造行失败即退化网络路径
            return None
        merged = self._merge(old, new)
        merged = _drop_unsettled_tail(merged)      # 二次防线（spot 本应定稿）
        if merged is None or merged.empty or not self.lake.save_data(zone, key, merged):
            return None
        _catalog_record(symbol, zone, merged, source="spot")
        result.update(ok=True, rows=len(merged),
                      added=max(0, len(merged) - len(old)),
                      first=self._first_day(merged), last=self._last_day(merged),
                      reason="spot", message="OK（当天行来自全市场快照秒补）")
        return result

    @staticmethod
    def _fetch(symbol: str, zone: str, start_date: str, period: str = None) -> pd.DataFrame:
        if zone == ZONE_MIN:
            # 分钟：新浪接口**不吃 start_date**（固定回吐最近 1970 根），
            # 所以"增量"在分钟上退化为"整段快照 + 合并去重"（见 refresh_one 的 _merge）。
            return AkShareFeed.fetch_a_share_minute(symbol, period=period or "5m")
        if zone == ZONE_INDEX:
            return AkShareFeed.fetch_index_daily(symbol, min_date=start_date or DEFAULT_MIN_DATE)
        if zone == ZONE_ETF:
            # ETF 源只有不复权价；这里返回本地等比前复权结果，attrs 带 div_last/闸门原因。
            return AkShareFeed.fetch_etf_daily_adjusted(symbol)
        if zone == ZONE_FUTURES:
            return AkShareFeed.fetch_futures_daily(symbol, start_date=start_date)
        if zone == ZONE_KLINE_RAW:
            # 复权切换（v6.13）：同一套源、换一个 adjust；期货无复权概念，参数被忽略
            return AkShareFeed.fetch_daily_auto(symbol, start_date=start_date,
                                                adjust=ADJUST_NONE)
        if zone == ZONE_KLINE:
            return AkShareFeed.fetch_daily_auto(symbol, start_date=start_date,
                                                adjust=ADJUST_QFQ)
        return pd.DataFrame()

    @staticmethod
    def _merge(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
        """旧 + 新 合并去重（同日以新数据为准），按日期升序。

        【为什么要 keep='last'】A 股是前复权数据，同一天的历史价格可能已被修正。
        让新数据覆盖旧数据，等于"每次增量顺带把重叠区间刷新一遍"。
        """
        both = pd.concat([old, new], ignore_index=True)
        both["date"] = pd.to_datetime(both["date"], errors="coerce")
        both = both.dropna(subset=["date"])
        both = both.drop_duplicates(subset=["date"], keep="last")
        return both.sort_values("date").reset_index(drop=True)

    @staticmethod
    def _is_fresh(last_date, within_days: int, expected_latest=None) -> bool:
        """本地末日是否已"新鲜到不用再拉"。

        ★v1.40/§7-E5：`expected_latest`（最近一个**已收盘定稿**的交易日）给定时，
        改判 `last >= expected_latest` —— 这才是"该到哪天"的**唯一真源**，
        与 M1/M2/M3 的滞后提示**同一把尺子**（`data.trade_calendar.latest_settled_trading_day`）。
        未给定时保持**旧语义**（`(今天 - last).days <= within_days`），零行为变化。

        【为什么"大于等于"也要算新鲜】本地末日可能**超过** expected（例如用户手动
        「重新全量下载」拉到过更近的 bar、或日历缓存落后）—— 那更不该拦。
        """
        try:
            last = pd.to_datetime(last_date)
            if pd.isna(last):
                return False
            if expected_latest is not None:
                exp = pd.to_datetime(expected_latest)
                if pd.isna(exp):
                    return False
                return last.normalize() >= exp.normalize()
            return (pd.Timestamp.today().normalize() - last.normalize()).days <= within_days
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _first_day(df: pd.DataFrame):
        try:
            value = pd.to_datetime(df["date"], errors="coerce").min()
            return None if pd.isna(value) else value.strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _last_day(df: pd.DataFrame):
        try:
            value = pd.to_datetime(df["date"], errors="coerce").max()
            return None if pd.isna(value) else value.strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            return None


def estimate_seconds(count: int, policy: ThrottlePolicy, stale_count: int = None,
                     requests_per_symbol: int = 1) -> int:
    """粗略预估批量任务耗时（秒），仅供 UI 提示，不保证精确。

    `requests_per_symbol`：每只实际发出的请求数（ETF/LOF = 日线 + 分红表 ≈ 2；A 股 = 1）。

    ★v1.40/§7-E5：`stale_count`（**真正会发请求**的只数）给定时按它算 ——
    已新鲜的一只不发请求、零耗时。旧版一律按 `count` 算，于是哪怕该干的是 0 件，
    界面也永远显示"约 50 分钟"（**等于把用户劝退**，§7-E5 实测复核）。
    未给定时保持旧语义：结果视为**上限**（调用方应据此说"最多约…"）。

    ★1.92 修正（用户 2026-10-29 实测："全 A 从零与补全耗时几乎一样，都是三十多分钟，到底哪里慢"）：
    ① **不许除以并发 K**（v1.78 那条已作废）：聚合请求率由 `RateGovernor` 钉死在 `1/interval`
       ⇒ 总时长 ≈ `N × interval`，K 只影响"尾巴"。旧公式在 K=7 时把 34.5 分钟算成 5.7 分钟，
       弹窗写"最多约 6 分钟"，用户按它安排时间 ⇒ 必然觉得"怎么这么慢"。
    ② **给每条请求留网络地板**：`interval=0`（激进档）时旧版算出 0 秒 ⇒ 说"约 0 秒"等于骗人；
       每条请求至少 `~0.25s` 的网络往返 + 解析，故取下限。
    ⚠ 仍是**粗略**：不含重试/熔断/限流降档的影响（那些只会更慢）⇒ 界面文案一律用"约"。
    真要贴近实测，看 `ui/workers` 的 `[吞吐]` 日志（每 100 只记一次实测只/秒）。
    """
    n = count if stale_count is None else max(0, int(stale_count))
    per = max(float(getattr(policy, "interval", 0.0) or 0.0), MIN_PER_REQUEST_SECONDS) \
        * (1 + float(getattr(policy, "jitter", 0.0) or 0.0) / 2)
    # ★1.92 / A（用户 2026-10-29 实测："全A从零和补全耗时几乎一样，30 多分钟"）：
    #   **不许再除以并发 K**。聚合请求率由 `ui.workers.RateGovernor` 钉死在 1/interval
    #   （`_next = start + duration` ⇒ 全局串行排槽），K 只把"单只往返"藏进别人的等待里，
    #   收益上限约 2×、且只在该延迟 > interval×K 时才体现。
    #   旧公式 `n / k * per` 在 K=7 时把 34.5 分钟算成 5.7 分钟 —— 弹窗写"最多约 6 分钟"，
    #   用户按它安排时间，必然觉得"下载如此之慢"。宁可说得保守，也不许再骗一次。
    return int(n * max(1, int(requests_per_symbol or 1)) * per + 0.999)


def format_duration(seconds) -> str:
    """把预估秒数说成人话（`45 秒` / `12 分钟` / `1.5 小时`）—— **唯一出口**。

    ★v1.40/§7-E5：批量弹窗与 M2/M3 的二次确认都要说"大概多久"。
    别在 UI 里各写一遍（§11.5：跨模块的**展示口径**同样必须有单一出口，
    否则同一件事在两个页面会显示成两种说法）。
    """
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f"{seconds} 秒"
    minutes = seconds / 60
    if minutes < 60:
        return f"{minutes:.0f} 分钟"
    return f"{minutes / 60:.1f} 小时"


# ==========================================
# 失败原因分类与"人话"文案
# ==========================================
# 常见网络类错误关键词（akshare 会层层抛出 requests/httpx/urllib 的异常）
_NET_HINTS = (
    "timeout", "timed out", "time out", "connection", "connect", "socket",
    "network", "urlopen", "http error", "ssl", "read timed", "proxy",
    "max retries", "name resolution", "11001", "10060", "remote end",
)

# ★v1.38 / §7-E2（**v6.72 起定义在 `data/net_env.py`**）：本机代理问题的指纹
#   `looks_like_proxy_error()` 与 `PROXY_HINTS` 都搬去了网络策略模块（见文件顶部 re-export）。
#   搬家的原因：`data/em_market.py`（东财分页/批量报价的传输层）也必须用同一份判据，
#   而依赖方向是 sync_service → akshare_feed → em_market ⇒ 反向 import 会成环。
#   ⚠ 判据本身一个字没改，**仍与 `_NET_HINTS` 分开**：`ProxyError` 也是 `OSError` 子类，
#   `_classify_error` 必须先看代理指纹再看 isinstance（顺序别调换）。


def _error_text(value) -> str:
    """异常 / 文本 -> 小写文本（分类判据的唯一取值方式，避免各处各写一遍格式化）"""
    if isinstance(value, BaseException):
        return f"{type(value).__name__}: {value}".lower()
    return str(value or "").lower()


# ★2.42 / ETF-LOF P1.5：确定性数据质量问题（源端返回了数据，但质量/量额闸门拒收）。
#   与网络/限流失败不同：重试不会变好，也不应计入连续失败熔断（worker 按 reason 分流）。
_DATA_QUALITY_HINTS = (
    "etf质量:",
    "etf成交量与成交额不匹配",
)


def _classify_error(error: Exception) -> str:
    """异常/错误文本 -> "proxy" / "network" / "data_quality" / "error"。

    ⚠⚠ **判定顺序是有讲究的，别随手调换**：
      `requests.exceptions.ProxyError` 继承自 `requests.exceptions.ConnectionError`
      → `RequestException` → `IOError`(**就是内建 OSError**)。
      所以若先走 `isinstance(error, (..., OSError))`，代理失败会被**先归成 network**
      —— 这正是 §9.3 里"文案归类没错、但用户看不出该去查代理"的真实成因。
      ⇒ **必须先看文本指纹，再退回 isinstance**。
    """
    text = _error_text(error)
    if looks_like_proxy_error(text):
        return "proxy"
    if any(hint in text for hint in _DATA_QUALITY_HINTS):
        return "data_quality"
    if isinstance(error, (ConnectionError, TimeoutError, OSError)):
        return "network"
    return "network" if any(hint in text for hint in _NET_HINTS) else "error"


def short_fetch_reason(result: dict) -> str:
    """给批量任务的失败清单用：一句话说清这只要怎么归类"""
    reason = (result or {}).get("reason")
    if reason == "proxy":
        return "疑似本机代理问题（请检查代理软件是否在运行）"
    if reason == "network":
        return "网络请求失败（断网 / 超时 / 被限流）"
    if reason == "data_quality":
        msg = str((result or {}).get("message", "") or "").strip()
        return f"数据质量未通过（源端数据异常，非网络问题）{('：' + msg) if msg else ''}"
    if reason == "no_data":
        return "无行情数据（代码有误？或已退市 / 长期停牌）"
    return str((result or {}).get("message", "") or "未知原因")
