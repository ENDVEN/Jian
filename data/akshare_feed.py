# data/akshare_feed.py
import pandas as pd
import logging
import os
import threading
import time
from datetime import datetime


class _LazyAkShare:
    """AkShare **按需导入**代理（★2.16 / ARCH-PERF P1-1）。

    顶层 `import akshare` 实测占启动 ~0.4s，而首屏不联网。这里只保留一个代理：
    第一次真正访问 `ak.xxx()` 时才 import；测试里的
    `patch.object(af.ak, "...")` / `af.ak = fake` 仍按原方式工作。
    """

    def __init__(self):
        object.__setattr__(self, "_module", None)
        object.__setattr__(self, "_lock", threading.Lock())

    def _load(self):
        module = object.__getattribute__(self, "_module")
        if module is None:
            with object.__getattribute__(self, "_lock"):
                module = object.__getattribute__(self, "_module")
                if module is None:
                    import akshare as module  # noqa: PLC0415
                    object.__setattr__(self, "_module", module)
        return module

    def __getattr__(self, name):
        return getattr(self._load(), name)

    def __setattr__(self, name, value):
        if name.startswith("_"):
            object.__setattr__(self, name, value)
        else:
            setattr(self._load(), name, value)

    def __delattr__(self, name):
        if name.startswith("_"):
            object.__delattr__(self, name)
        else:
            delattr(self._load(), name)

    def __dir__(self):
        return dir(self._load())

    def __bool__(self):
        return True

    def __repr__(self):
        return "<lazy akshare>"


ak = _LazyAkShare()

from core.utils import MINUTE_PERIODS, normalize_period
from data import em_market
from data.asset_codes import is_fund_code
from data.etf_adjust import compute_etf_qfq
from data.fundamentals import (normalize_fin_report, normalize_valuation,
                               report_date_arg)
from data.futures import (combine_futures_rosters, normalize_contract_roster,
                          normalize_main_roster, parse_future_symbol)
from data.quality import check_ohlcv

# ==========================================
# ★1.92：**「源报错」与「源没有这只票」必须分得开**
#   上层（`refresh_one`）只有分得开，才知道要不要退避重试：
#     · 报错（连不上 / TLS / 被 RST）⇒ 值得重试；
#     · 源正常返回但空表（退市 / 长期停牌 / 代码错）⇒ 重试 4 次只是白等 7 秒（全 A 几百只就是半小时）。
#   本函数把"最后一次取数到底有没有报错"记在**线程本地**（并发池各线程互不串），
#   由上层读完即清（`clear=True`），绝不跨标的残留。
# ==========================================
_TL = threading.local()

# ==========================================
# ★2.25：py_mini_racer / V8 的首次初始化不能并发
#   Python 3.14 + mini-racer 0.14.1 实测：5 个线程同时 `MiniRacer()` 会触发
#   `partition_address_space.cc Check failed` 原生崩溃（Windows 0x80000003）；
#   先在**单线程**里初始化一个上下文后，后续并发创建稳定。这里做一次性预热，
#   不把整个下载串行化。
# ==========================================
_JS_WARM_LOCK = threading.Lock()
_JS_WARMED = False


def ensure_js_engine() -> bool:
    """确保 V8 已在当前进程里完成首次初始化；失败只记日志，不拦业务。"""
    global _JS_WARMED
    if _JS_WARMED:
        return True
    with _JS_WARM_LOCK:
        if _JS_WARMED:
            return True
        try:
            from py_mini_racer import MiniRacer
            MiniRacer().eval("1")
            _JS_WARMED = True
            logging.info("py_mini_racer 已完成单线程预热")
            return True
        except Exception as e:  # noqa: BLE001 —— 没有该依赖时不影响普通取数
            logging.warning("py_mini_racer 预热失败: %s: %s", type(e).__name__, e)
            return False


def note_fetch_error(msg: str = "") -> None:
    """本线程记一次取数错误（空串 = 源正常返回）。"""
    _TL.err = str(msg or "")


def last_fetch_error(clear: bool = True) -> str:
    """本线程**最后一次**日线取数的错误文本；空串 = 源正常返回但没数据（或没出错）。"""
    err = str(getattr(_TL, "err", "") or "")
    if clear:
        _TL.err = ""
    return err

# ★v6.69：东财 `push2` 的**两条取数通道**（分页全市场列表 / 批量报价）已整块搬到
#   `data/em_market.py`（§11.7：本文件再长就该分文件），退避闸门在 `data/em_throttle.py`。
#   唯一变化是**规模**：企业版旧写法每次同步/扫描都会翻 ~56 页的全市场列表，
#   而新的批量报价**按标的取**（单只 1 个请求）⇒ 不再与行业分页互抢匿名额度（§11.5-100）。
#   下面两个常量保留为**别名**（旧调用点/文档/断言仍可引用，语义与 em_market 同源）。
INDUSTRY_PAGE_SIZE = em_market.EM_PAGE_SIZE
INDUSTRY_FS_A = em_market.EM_FS_A

# 系统内部统一的标准量价列名 (Canonical OHLCV Schema)
OHLCV_COLUMNS = ['date', 'open', 'high', 'low', 'close', 'volume']

# ★v1.39 / §7-E3：**落盘列白名单**（数据湖里"允许存在"的列，唯一出处）
# 【为什么要有它】v6.33 实测 + v1.39 复核实测（420 个日线文件）：`_normalize_ohlcv` 只 rename、
#   **不裁列** ⇒ 三类杂列进湖：① 新浪源透传 `turnover` / `outstanding_share`；
#   ② 东财兜底的中文列（`股票代码`/`成交额`/`振幅`/`涨跌幅`/`涨跌额`/`换手率`，1 个文件）；
#   ③ 期货列 `持仓量` / `动态结算价`（5 个文件）。
#   对照：**分钟路径有显式裁剪**（见 `fetch_a_share_minute` 的 `keep`），日线没有 ——
#   不对称就是漂移的开始（§9.1）。
# 【为什么白名单里必须有 amount / turnover / outstanding_share】**它们是下游的"受支持列"**：
#   `core/cross_section._BASE_COLUMNS` 恒读 `amount`，`columns_for()` 在启用换手率 / 流通市值
#   筛选时会读 `turnover` / `outstanding_share` —— 裁掉会让这两项筛选**当场全变「数据不足」**
#   （正是 §9.1 警告的"静默失效"）。§7-E3 拍板 P2：**保留**。
# 【为什么是 apply-if-present】各分区的列集合本来就不同（v1.39 实测：`index_daily` **无** `amount`、
#   `kline_min` 只有 6 列**无** `symbol`）⇒ 只"保留存在的白名单列"，**绝不 require**。
# 【本项明确不做】不给东财兜底源把 `成交额→amount` / `换手率→turnover` 做映射：东财 `换手率`
#   是**百分数**(0.93)、新浪 `turnover` 是**小数**(0.0093)，直接映射会把 **100× 口径**混进同一列
#   （§9-V 最怕的事故）；要做得先定单位换算 + 断言，属独立一环（§7-E3「不做」）。
DAILY_KEEP_COLUMNS = tuple(OHLCV_COLUMNS) + ('symbol', 'amount', 'turnover',
                                             'outstanding_share')

# 新浪/东财日线接口的中文列名统一映射 (兼容两个接口不同时期的列名)
KLINE_CN_RENAME = {
    '日期': 'date', '开盘': 'open', '收盘': 'close', '最高': 'high', '最低': 'low', '成交量': 'volume',
    '开盘价': 'open', '收盘价': 'close', '最高价': 'high', '最低价': 'low',
}

# ★2.15 / P4-4：期货专属列映射与白名单。不得把中文列映射塞进全局表 ——
#   股票路径仍明确"不认"这些透传列（§9.1）。
FUTURES_CN_RENAME = dict(KLINE_CN_RENAME, **{'持仓量': 'open_interest'})
FUTURES_EN_RENAME = {'hold': 'open_interest', 'settle': 'settlement'}
FUTURES_KEEP_COLUMNS = tuple(OHLCV_COLUMNS) + ('symbol', 'open_interest')

# ★v1.45 / §7-B11 后续：**全市场当日快照**（spot_em）→ 系统标准列的映射与裁剪。
# 【单位归一是本路径的命门】§9-V / §7-E3 最怕的 100× 事故：
#   · 成交量：东财 spot = **手** → 落库前 ×`EM_VOLUME_UNIT` 成「股」（与历史日线同分区一致）；
#   · 换手率：东财 spot = **百分数**(0.93) → ÷100 成**小数**(0.0093)（对齐新浪 `turnover`）；
#   · 成交额：元 → `amount`；流通市值：元 → `outstanding_share`（换手率/市值筛选下游所需）；
#   · 最新价：收盘后 == 当天 `close`（spot 是**不复权**真实价，qfq 最新一根本就等于真实价，
#     故**只追加当天这一根**自洽；⚠ 绝不用于回填历史复权段）。
# 快照无"哪一天"列 ⇒ 本映射**不含 date**（"该算哪天"由上层用真交易日历决定）。
SPOT_DAILY_RENAME = {
    '代码': 'symbol', '今开': 'open', '最高': 'high', '最低': 'low', '最新价': 'close',
    '成交量': 'volume', '成交额': 'amount', '换手率': 'turnover', '流通市值': 'outstanding_share',
    # ★v6.67：**昨收** —— 只当"今天有没有除权/除息"的**闸门**用（见 sync_service._try_apply_spot）：
    #   除权日的"昨收"是**除权调整后**的昨收（行情商的通行约定，否则当日涨跌幅会显示成 -30%），
    #   所以"快照昨收 != 本地最后一根收盘" ⇒ 今天发生除权 ⇒ **spot 秒补必须让路**。
    #   ⚠ 它**不在** `DAILY_KEEP_COLUMNS` 里 ⇒ 永远不会被写进数据湖（只是判据，不是数据）。
    '昨收': 'prev_close',
}
SPOT_DAILY_KEEP = ('symbol', 'open', 'high', 'low', 'close', 'volume', 'amount',
                   'turnover', 'outstanding_share', 'prev_close')

# ★P5 / §7-B12：全市场**当前估值快照**（供 M2 结果表 B 层列）——与日线秒补同一 spot_em 接口，
#   但只取非价量的估值字段，**绝不进 kline_daily**（那不是 bar）。都是"当前值"，上层仅在
#   基准日==数据最新交易日时才用，否则显 '—'（诚实口径，§5.3 / 三态铁律同源）。
SPOT_VALUATION_RENAME = {'代码': 'symbol', '市盈率-动态': 'pe', '市净率': 'pb', '总市值': 'total_mktcap'}
SPOT_VALUATION_KEEP = ('symbol', 'pe', 'pb', 'total_mktcap')

# ★v6.74：**按标的批量补全**（行业 + 估值）—— 扫描后"补全调度器"用；一次请求喂两列。
#   【为什么不再走"全市场 56 页分页"】实测（2026-09-27）`ulist` 能同时返回 `f100`（行业）与估值字段
#     ⇒ 沪深300 只要 **3 个请求**、全 A 只要 **56 个**；而分页要 56 页、且按代码序补齐时
#     小池子（沪深300/中证500）里的沪市票"永远轮不到"，命中率极低（用户实测 <30/300）。
ENRICH_KEEP = ('symbol', 'industry', 'pe', 'pb', 'total_mktcap')

# 东财接口超时上限 (秒)：作为兜底源时不允许无限期挂起
EM_TIMEOUT_SECONDS = 15

# ★v6.23：东财 `stock_zh_a_hist` 的「成交量」单位是**手**（1 手 = 100 股），新浪是**股**。
# 【为什么必须统一】两个源混进同一个分区就会出现 100× 的量能台阶（实据：本机 300750 的
#   历史 2018-07-20..2026-04-30 是"手"、2026-05-06 之后是"股"，量柱在接缝处突变 ×159 ——
#   用户看到的就是"大面积显示错误"）。单位是两个接口的**已知事实**，不是猜。
EM_VOLUME_UNIT = 100

# OHLC 里必须存在的价格列（缺一即该行不可用）
_PRICE_COLUMNS = ('open', 'high', 'low', 'close')


def em_volume_to_shares(df: pd.DataFrame) -> pd.DataFrame:
    """东财兜底源的「成交量」由**手**换算成**股**（`×EM_VOLUME_UNIT`），列名不变。

    单独抽成纯函数（而不是塞在请求里）：① 便于断言"换算只做一次、列缺失时不崩"；
    ② 让"单位统一"这件事在源码里有一个**唯一可搜索的落点**（§10-9 单一来源）。
    """
    if df is None or df.empty or '成交量' not in df.columns:
        return df
    out = df.copy()
    out['成交量'] = pd.to_numeric(out['成交量'], errors='coerce') * EM_VOLUME_UNIT
    return out


def drop_unusable_price_rows(df: pd.DataFrame, label: str = "") -> pd.DataFrame:
    """丢掉**价格不可用**的行（非正价 / 缺价），并**出声**记录（v6.23 物理护栏）。

    【为什么要有它】实据：300750 的本地历史里出现过 `open=-4.03 / close=-0.68`（历史遗留
    口径的产物）。一根负价会把主图 y 轴拽到负数区、**整张图被压扁** —— 用户描述为
    "大面积显示错误"。这类行在任何口径下都无意义，所以入口处直接拦掉。

    ⚠ **不静默**：丢弃行数写进 logger.warning，并把前几个日期打在日志里（§10-4）。
    """
    cols = [c for c in _PRICE_COLUMNS if c in df.columns]
    if not cols:
        return df
    prices = df[cols]
    bad = prices.isna().any(axis=1) | (prices <= 0).any(axis=1)
    count = int(bad.sum())
    if not count:
        return df
    stamp = ""
    if "date" in df.columns:
        try:
            stamp = " 日期示例: " + ", ".join(
                pd.to_datetime(df.loc[bad, "date"]).dt.strftime("%Y-%m-%d").head(5).tolist())
        except Exception:  # noqa: BLE001 —— 仅日志，失败不影响主流程
            stamp = ""
    logging.warning(f"[数据护栏] {label or '未知标的'} 丢弃非正价/缺价行 {count} 行"
                    f"（价格 ≤ 0 或缺失时该行无意义，绝不进数据湖）。{stamp}")
    return df.loc[~bad]

# ==========================================
# 复权口径（v6.13 · P8 复权切换）
# ==========================================
# 取值直接照抄 akshare 的 `adjust` 参数（新浪/东财两家一致），**不要自己造枚举**：
#   ADJUST_QFQ  "qfq" 前复权 —— 全 app 历史默认行为，随除权整体漂移；
#   ADJUST_NONE ""    不复权 —— 保留真实历史成交价（看历史缺口/缺口回补用）。
# ⚠ UI 层**不要**从这里 import（§9-H：ui/ 不得出现 AkShareFeed/本模块依赖）——
#    请用 `data/sync_service.py` 里重新导出的 ADJUST_* 与 `zone_for_adjust()`。
ADJUST_QFQ = "qfq"
ADJUST_NONE = ""

# 常用大盘/行业指数预设 (供 UI 下拉 + 名称展示；symbol 即新浪指数接口代码)。
# 分组仅供可读性；顺序即下拉展示顺序。已按真实接口逐一代测确认可用 (2026-09)。
INDEX_PRESETS = {
    # —— 大盘核心 ——
    "sh000001": "上证指数",
    "sz399001": "深证成指",
    "sh000300": "沪深300",
    "sh000905": "中证500",
    "sh000852": "中证1000",
    "sh000906": "中证800",
    # —— 大盘风格/红利 ——
    "sh000016": "上证50",
    "sh000010": "上证180",
    "sh000009": "上证380",
    "sh000015": "上证红利",
    "sh000922": "中证红利",
    # —— 科创 / 创业 / 成长 ——
    "sh000688": "科创50",
    "sh000698": "科创100",
    "sz399006": "创业板指",
    "sz399673": "创业板50",
    "sz399608": "科技100",
    "sz399005": "中小板指",
    "sz399330": "深证100",
    # —— 热门行业 / 主题 ——
    "sz399997": "中证白酒",
    "sz399987": "中证酒",
    "sz399986": "中证银行",
    "sz399975": "证券公司",
    "sz399989": "中证医疗",
    "sz399396": "国证食品饮料",
    "sz399998": "中证军工",
    "sz399995": "中证基建",
    "sh000928": "中证能源",
    "sh000936": "中证电信",
    # —— 北交所 ——
    "bj899050": "北证50",
}


def is_index_symbol(symbol: str) -> bool:
    """粗判是否为新浪指数代码形态：市场前缀(sh/sz/bj) + 6 位数字"""
    sym = str(symbol or "").strip().lower()
    return len(sym) == 8 and sym[:2] in ("sh", "sz", "bj") and sym[2:].isdigit()


def is_stock_code(symbol: str) -> bool:
    """智能识别市场归属：纯 6 位数字为 A 股，含字母为期货。

    【为什么是模块级函数】它是纯判断、无副作用、不联网，
    UI 层可以安全直接引用（与 is_index_symbol 同一手法），
    而**任何真正的抓取**都必须经 data/sync_service.MarketSyncService（§9-H）。
    """
    return str(symbol).strip().isdigit()


def normalize_cons_code(code: str) -> str:
    """成分股接口的代码规范化：`sh000300` / `SZ399006` / `000300` → **6 位纯数字**。

    【为什么必须有这一步】本项目并存**两套指数代码约定**：指数**日线**接口要
    带市场前缀（`sh000300`，见 `fetch_index_daily` / `INDEX_PRESETS`），而成分股
    三个候选接口（`index_stock_cons*`）只要 **6 位纯数字** —— M2/M3 的指数下拉
    复用了 `INDEX_PRESETS` 的带前缀键，直接透传会让三个接口**全部失败**
    （2026-09-20 用户实测抓到：选沪深300 每次都"接口未返回成分股"，而裸码正常）。
    规范化收在**行情源边界**这一处（§11.5-19：跨模块共享的键必须有规范化函数），
    调用方（M2 / M3 / 批量预下载）零改动。
    """
    text = str(code or "").strip().lower()
    if is_index_symbol(text):
        return text[2:]
    return text


class AkShareFeed:
    """
    数据源接入层 (Data Fetcher)。
    专职负责从 AkShare 免费拉取各类金融数据，并清洗成系统统一的标准格式。

    【架构纪律】本类是唯一允许感知 AkShare 接口细节的地方，
    上层 UI 只需调用 fetch_daily_auto()，由本类负责路由到股票或期货接口。
    """

    # ==========================================
    # 花名册 (Roster)
    # ==========================================
    @staticmethod
    def fetch_futures_roster(include_contracts: bool = True) -> pd.DataFrame:
        """**动态**期货名册：新浪当前主连 + 东财当前具体合约。

        不维护品种白名单 —— 交易所新上市的品种（如氢氧化锂 LI0）只要源里出现，
        下一轮同步就会自动入册。主连源失败直接回空表（上层安全闸拒绝覆写旧库）；
        合约源失败只少合约，不影响已拿到的主连。
        """
        try:
            main_raw = ak.futures_display_main_sina()
            main = normalize_main_roster(main_raw)
        except Exception as e:  # noqa: BLE001
            logging.warning("期货主连名册拉取失败: %s", e)
            return pd.DataFrame(columns=["symbol", "name", "root", "exchange", "kind"])
        if not include_contracts:
            return main
        try:
            contract_raw = ak.futures_hist_table_em()
            contracts = normalize_contract_roster(contract_raw)
        except Exception as e:  # noqa: BLE001
            logging.warning("期货合约名册拉取失败（仅保留主连）: %s", e)
            contracts = pd.DataFrame()
        return combine_futures_rosters(main, contracts)

    @staticmethod
    def fetch_a_share_roster() -> pd.DataFrame:
        """拉取 A 股全市场代码与名称对照表。

        ★1.70 / §11.5-124（同族②）：**改走交易所官方名单**（沪 / 深 / 北各 1 个请求），
          不再用东财 `stock_zh_a_spot_em()` —— 后者内部是 `pz=100` **逐页翻的 ~56 页突发**，
          实测会把东财**匿名额度**自己打光（§11.5-100）。用户 2026-10-11 实测：连跑两次都
          `RemoteDisconnected('Remote end closed connection without response')` ⇒ **花名册长期为空**
          ⇒ 行情工作台"查谁都查不到"（还以为是 app 坏了）。
          官方源不吃东财额度、本身也是权威名单（沪 1702 + 深 2904 + 北 349 ≈ 4955 只）。
        ⚠ 三个源**逐个容错**（任一失败只少一家市场，不整体失败），但**数量不够就转兜底**——
          绝不用"只剩半份名单"去覆盖数据库（与 `scripts/sync_roster.py` 的安全闸同一条纪律，§9-G）。
        """
        logging.info("开始拉取 A股全市场名册（交易所官方源优先）...")
        frames = []
        for tag, fn_name, code_col, name_col in (
                ("上交所", "stock_info_sh_name_code", "证券代码", "证券简称"),
                ("深交所", "stock_info_sz_name_code", "A股代码", "A股简称"),
                ("北交所", "stock_info_bj_name_code", "证券代码", "证券简称")):
            try:
                df = getattr(ak, fn_name)()
                if df is None or df.empty:
                    logging.warning(f"{tag}官方名单为空（跳过该市场）")
                    continue
                d = df[[code_col, name_col]].copy()
                d.columns = ['symbol', 'name']
                d['symbol'] = d['symbol'].astype(str).str.strip().str.zfill(6)
                d = d[d['symbol'].str.match(r'^\d{6}$')]
                logging.info(f"{tag}官方名单: {len(d)} 只")
                frames.append(d)
            except Exception as e:                          # noqa: BLE001
                logging.warning(f"{tag}官方名单拉取失败（跳过该市场）: {e}")
        if frames:
            out = pd.concat(frames, ignore_index=True).drop_duplicates('symbol')
            if len(out) >= 3000:
                return out
            logging.warning(f"官方名单只凑到 {len(out)} 只（阈值 3000）⇒ 转兜底源")
        # 兜底：东财全市场快照（历史源；额度被拒时同样会失败 ⇒ 返回空表，安全闸会拦住覆写）
        try:
            logging.info("官方名单不足 ⇒ 兜底走东财全市场快照...")
            df = ak.stock_zh_a_spot_em()
            if df.empty: return pd.DataFrame()
            df = df.rename(columns={'代码': 'symbol', '名称': 'name'})[['symbol', 'name']]
            return df[df['symbol'].str.match(r'^\d{6}$')]
        except Exception as e:
            logging.error(f"拉取花名册失败: {str(e)}")
            return pd.DataFrame()

    @staticmethod
    def fetch_fund_roster() -> pd.DataFrame:
        """拉取场内 ETF/LOF 名单 ⇒ `[symbol, name, kind]`。

        - 源：新浪 `fund_etf_category_sina('ETF基金'/'LOF基金')`；
        - 代码去 `sh/sz` 前缀，统一 6 位；
        - `kind` 只记 `etf` / `lof`，给后续下载入口和组合页区分；
        - 任一分类失败只少一类，不整体失败；两类都空才返回空表。
        """
        frames = []
        for kind, label in (("etf", "ETF基金"), ("lof", "LOF基金")):
            try:
                df = ak.fund_etf_category_sina(symbol=label)
            except Exception as e:                  # noqa: BLE001
                logging.warning("%s名单拉取失败（跳过）: %s", label, e)
                continue
            if df is None or df.empty:
                logging.warning("%s名单为空（跳过）", label)
                continue
            if "代码" not in df.columns or "名称" not in df.columns:
                logging.warning("%s名单缺 代码/名称 列（跳过）", label)
                continue
            part = df[["代码", "名称"]].copy()
            part.columns = ["symbol", "name"]
            part["symbol"] = (part["symbol"].astype(str).str.strip().str.lower()
                              .str.replace(r"^(sh|sz|bj)", "", regex=True)
                              .str.zfill(6))
            part = part[part["symbol"].str.match(r"^\d{6}$")]
            part["name"] = part["name"].astype(str).str.strip()
            part["kind"] = kind
            frames.append(part)
        if not frames:
            return pd.DataFrame(columns=["symbol", "name", "kind"])
        out = pd.concat(frames, ignore_index=True).drop_duplicates(
            "symbol", keep="last").reset_index(drop=True)
        logging.info("场内基金名单：ETF %d + LOF %d = %d 条",
                     int((out["kind"] == "etf").sum()),
                     int((out["kind"] == "lof").sum()), len(out))
        return out

    @staticmethod
    def fetch_fin_report(report_date) -> pd.DataFrame:
        """按**报告期**批量拉东财业绩报表（`stock_yjbb_em`）→ 标准财报列。

        只做一次全市场请求（接口内部约 12 页）；失败返回空表并写错误回执。
        不下沉到逐只股票请求，避免 5000 次额度消耗。
        """
        note_fetch_error("")
        try:
            arg = report_date_arg(report_date)
            df = ak.stock_yjbb_em(date=arg)
        except Exception as e:                  # noqa: BLE001
            logging.warning("财报批量拉取失败 [%s]: %s", report_date, e)
            note_fetch_error(f"财报源: {e}")
            return pd.DataFrame()
        if df is None or df.empty:
            return pd.DataFrame()
        out = normalize_fin_report(df, report_date)
        if out.empty:
            note_fetch_error("财报源返回空表（报告期可能尚未披露）")
        return out

    @staticmethod
    def fetch_valuation_snapshot(symbols, asof=None) -> pd.DataFrame:
        """当前估值快照（PE/PB/总市值）→ 标准列；`date` 固定为 asof，不补历史。"""
        ts = pd.Timestamp(asof) if asof is not None else pd.Timestamp.today()
        raw = AkShareFeed.fetch_market_spot_valuation(symbols)
        return normalize_valuation(raw, ts)

    @staticmethod
    def fetch_market_spot_daily(symbols=None) -> pd.DataFrame:
        """★v6.69 / §7-B11 后续：**按标的**批量取"当天"日线快照（供秒补当天这一根）。

        【为什么改】旧写法 = `ak.stock_zh_a_spot_em()` —— 它内部 `pz=100` + **逐页翻**，
          **本身就是一串 ~56 页的隐藏突发**；而它与行业分页**同时开火**（一次扫描完成起两串）
          ⇒ 把东财**匿名额度**自己打光（§11.5-100，用户实测两条 4 秒内一起失败）。
          新写法走 `em_market.fetch_quotes()`：**一次可带 100 只** ⇒ 单只同步 = **1 个请求**、
          几百只池子 = 2~3 个请求（东财 `ulist.np/get` 实测字段齐全）。
        :param symbols: 标的清单；**None/空 ⇒ 回空表**（本通道不做"全市场一把抓"；
                        调用方据此诚实回退逐只真拉，绝不因快照挂了而中断整批）
        返回标准列 `SPOT_DAILY_KEEP`（**不含 date**，"该算哪天"由上层用真交易日历决定）；
        成交量已×`EM_VOLUME_UNIT`换算成股、换手率已÷100 归一为小数，非正价/缺价行已剔除。
        ⚠ 本方只做"取数 + 单位归一"这一件事；能否落库/落到哪个分区/定稿与否全在上层。
        """
        df = em_market.fetch_quotes(symbols)
        if df is None or df.empty:
            return pd.DataFrame(columns=list(SPOT_DAILY_KEEP))
        out = df[[c for c in SPOT_DAILY_KEEP if c in df.columns]].copy()
        if out.empty:                                    # 一个受支持列都没映上 ⇒ 诚实回空
            return pd.DataFrame(columns=list(SPOT_DAILY_KEEP))
        out = drop_unusable_price_rows(out, "spot批量报价")   # 同一道物理护栏
        return out.reset_index(drop=True)

    @staticmethod
    def fetch_market_spot_valuation(symbols=None) -> pd.DataFrame:
        """★v6.69：**按标的**批量取当前估值（市盈率-动态/市净率/总市值），供 M2 B 层列。

        返回列 `SPOT_VALUATION_KEEP`（symbol + pe + pb + total_mktcap，元）。**这是"当前值"、
        不是历史** ⇒ 上层只在基准日==数据最新交易日时才用，否则 '—'。
        `symbols` 为空 ⇒ 回空表（不联网）；失败（网络/接口变更）⇒ 回**空表**（上层诚实留空）。
        ⚠ 不进 kline_daily（非价量 bar）。
        """
        df = em_market.fetch_quotes(symbols)
        if df is None or df.empty:
            return pd.DataFrame(columns=list(SPOT_VALUATION_KEEP))
        out = df[[c for c in SPOT_VALUATION_KEEP if c in df.columns]].copy()
        if 'symbol' not in out.columns or out.empty:
            return pd.DataFrame(columns=list(SPOT_VALUATION_KEEP))
        return out.reset_index(drop=True)

    @staticmethod
    def fetch_market_enrich(symbols=None) -> pd.DataFrame:
        """★v6.74：**按标的批量**取「行业 + 估值」—— 扫描后补全调度器的唯一取数入口。

        【为什么单列一个方法（不复用估值那个）】语义不同：估值是"当前值"（只在基准日 == 最新交易日
          才用），行业是相对稳定的分类字段；而补全调度器要的是"**一次把两列都补齐**"。
        列 = `ENRICH_KEEP`（symbol + industry + pe + pb + total_mktcap）；单位已在 `em_market` 归一。
        失败（网络/接口变更/额度）⇒ 回**空表**（上层保留 '—' 并继续下一轮，绝不上抛）。
        """
        df = em_market.fetch_quotes(symbols)
        if df is None or df.empty:
            return pd.DataFrame(columns=list(ENRICH_KEEP))
        out = df[[c for c in ENRICH_KEEP if c in df.columns]].copy()
        if 'symbol' not in out.columns or out.empty:
            return pd.DataFrame(columns=list(ENRICH_KEEP))
        return out.reset_index(drop=True)

    @staticmethod
    def fetch_industry_map() -> dict:
        """★P6：抓全市场「代码→细分行业」映射（东财行业板块成分，~80+ 次请求，一次性）。

        返回 `{symbol: 板块名}`。任一板块失败 ⇒ 跳过该板块（不毁整表）；全失败回 `{}`。
        ⚠ 成本高 ⇒ 上层缓存进 `industry_map.json`、后台刷新，**扫描时只读缓存不联网**。
        """
        try:
            boards = ak.stock_board_industry_name_em()
        except Exception as e:  # noqa: BLE001
            logging.warning(f"行业板块列表拉取失败: {e}")
            return {}
        if boards is None or boards.empty or '板块名称' not in boards.columns:
            return {}
        out: dict = {}
        for name in boards['板块名称'].astype(str).tolist():
            try:
                cons = ak.stock_board_industry_cons_em(symbol=name)
            except Exception as e:  # noqa: BLE001 —— 单板块失败不影响其余
                logging.warning(f"行业成分拉取失败[{name}]: {e}")
                continue
            if cons is None or cons.empty or '代码' not in cons.columns:
                continue
            for code in cons['代码'].astype(str).tolist():
                code = code.strip()
                if len(code) == 6 and code.isdigit():
                    out[code] = name
        return out

    # ==========================================
    # ★v6.68：全市场「代码→行业」**分页直取**（替代上面的 80+ 连击）
    #   ★v6.69：实现整块搬到 `data/em_market.py`（本文件只留门面）—— 同一份退避闸门
    #   （`data/em_throttle.py`）管住"分页通道"与"批量报价通道"，别再各写一套。
    # ==========================================
    @staticmethod
    def fetch_industry_page(page_start: int = 1, pages: int = 1, **kwargs) -> dict:
        """全市场「代码→所属行业」**分页直取**（东财 `clist` 的 `f100`）—— 转发 `data/em_market`。

        **契约不变**（老调用点/断言无需改）：分批（`pages`）、页间隔、单页失败**不上抛**，
        返回 `{"map", "page_start", "pages_done", "total_pages", "done", "error"}`；
        `kwargs` 可传 `sleep_fn` / `interval` / `should_stop`（关窗取消用）。
        """
        return em_market.fetch_industry_page(page_start, pages, **kwargs)

    # ==========================================
    # 交易日历 (Trading Calendar)  v6.45 / §7-B10
    # ==========================================
    @staticmethod
    def fetch_trade_calendar() -> pd.DataFrame:
        """拉取 A 股全历史交易日历（新浪源），清洗成单列 `date`（升序 datetime）。

        只负责"接口细节 + 清洗"这一件事；缓存 / 回退 / 判定在 `data/trade_calendar.py`。
        ⚠ 异常一律**向上抛**（不在这里吞），由调用方决定回退（拿不到日历≠网络故障都算失败）。
        """
        logging.info("开始从云端拉取交易日历...")
        df = ak.tool_trade_date_hist_sina()
        if df is None or df.empty:
            return pd.DataFrame(columns=['date'])
        col = 'trade_date' if 'trade_date' in df.columns else df.columns[0]
        out = pd.DataFrame({'date': pd.to_datetime(df[col], errors='coerce')}).dropna()
        return out.sort_values('date').reset_index(drop=True)

    # ==========================================
    # 日线行情 (Daily K-Line)
    # ==========================================
    @staticmethod
    def _normalize_ohlcv(df: pd.DataFrame, rename_map: dict, symbol_value: str,
                         keep_columns=None) -> pd.DataFrame:
        """
        【统一清洗管道】将任意来源的脏数据规整为系统标准格式。
        - 重命名列名 -> 统一英文
        - 日期转 datetime 并剔除无法解析的行
        - 价格与成交量强制转数值
        - ★v1.39/§7-E3 **裁列**：只留 `DAILY_KEEP_COLUMNS` 里存在的列（把源透传的杂列挡在湖外）
        - 打上标的标签
        """
        df = df.rename(columns=rename_map)
        df['date'] = pd.to_datetime(df['date'], errors='coerce')
        df = df.dropna(subset=['date'])

        for col in tuple(OHLCV_COLUMNS[1:]) + ('amount', 'open_interest'):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')

        df['symbol'] = symbol_value
        # ★v1.39/§7-E3 落盘前**裁列**（唯一白名单）：对齐分钟路径的做法，让"湖里的列集合"
        # 从"各源碰运气"变成"一处说了算"。⚠ apply-if-present（只减不增）——
        # `index_daily` 无 amount、`kline_min` 无 symbol 都是**正常**的，绝不 require。
        # ⚠ 位置在 `symbol` 赋值**之后**：白名单含 symbol，所以日线类分区照常带上它；
        #   而分钟路径接下来还会用 OHLCV_COLUMNS 再裁一次（symbol 被去掉）⇒ **分钟行为不变**。
        keep = DAILY_KEEP_COLUMNS if keep_columns is None else tuple(keep_columns)
        df = df[[c for c in keep if c in df.columns]]
        # ★v6.23 物理护栏：非正价 / 缺价的行一律不进数据湖（否则一根负价会把整张图压扁）
        df = drop_unusable_price_rows(df, symbol_value)
        return df.reset_index(drop=True)

    @staticmethod
    def fetch_futures_daily(symbol: str, start_date: str = None,
                            end_date: str = None) -> pd.DataFrame:
        """期货日线：品种根/主连 → 新浪主力连续；具体合约 → 新浪单合约。

        代码先规范化，**绝不无条件拼 0**：`RB0` 仍是 `RB0`，`RB2605` 保持具体合约。
        期货无复权；`open_interest`（持仓量）按期货专属白名单保留。
        """
        parsed = parse_future_symbol(symbol)
        if parsed is None:
            return pd.DataFrame()
        key = parsed["main"] if parsed["kind"] == "root" else parsed["symbol"]
        logging.info("开始拉取期货日线 %s（%s）...", key, parsed["kind"])
        note_fetch_error("")
        try:
            if parsed["kind"] == "contract":
                raw = ak.futures_zh_daily_sina(symbol=key)
                out = AkShareFeed._normalize_ohlcv(
                    raw, FUTURES_EN_RENAME, key, keep_columns=FUTURES_KEEP_COLUMNS)
                if start_date:
                    start = pd.Timestamp(start_date)
                    out = out[out["date"] >= start]
                if end_date:
                    end = pd.Timestamp(end_date)
                    out = out[out["date"] <= end]
                return out.reset_index(drop=True)
            raw = ak.futures_main_sina(
                symbol=key,
                start_date=str(start_date or "19900101"),
                end_date=str(end_date or "22220101"))
            return AkShareFeed._normalize_ohlcv(
                raw, FUTURES_CN_RENAME, key, keep_columns=FUTURES_KEEP_COLUMNS)
        except Exception as e:  # noqa: BLE001
            logging.error("拉取期货数据失败 [%s]: %s", key, e)
            note_fetch_error(f"期货源: {e}")
            return pd.DataFrame()

    @staticmethod
    def _to_sina_stock_symbol(symbol: str) -> str:
        """
        把 6 位 A股代码转换成新浪接口要求的带市场前缀代码。
        - "600519" -> "sh600519" (沪市: 60/68/90 开头)
        - "000001" -> "sz000001" (深市: 00/30/20 开头)
        - 已是 "sh/sz/bj" 前缀的代码原样返回
        - 无法识别的市场返回 "" (交由东财兜底源处理)
        """
        sym = str(symbol).strip()
        if sym[:2].lower() in ('sh', 'sz', 'bj'):
            return sym.lower()
        if not sym.isdigit() or len(sym) != 6:
            return ""
        if sym.startswith(('60', '68', '90', '50', '51', '53', '55', '56', '58', '52')):
            return f"sh{sym}"
        if sym.startswith(('00', '30', '20', '15', '16', '18', '12')):
            return f"sz{sym}"
        # ★1.70 / §11.5-131：**北交所**（老代码段 43/83/87/88；**2023 起启用的新代码段 92**）。
        #   旧版一条北交所都没列 ⇒ 这里返回 "" ⇒ **新浪源被整段跳过**，全押在东财兜底上；
        #   而 akshare 的代码映射表里**没有 920** ⇒ 东财也拿不到。实测（用户 2026-10-12 下载全 A）：
        #   花名册里 **349 只北交所票全是 920 开头**，**全部**报"主源与兜底源均未返回数据"。
        #   实测 `ak.stock_zh_a_daily('bj920000')` = **668 行** ⇒ 新浪本来就有这份数据，只是没去要。
        if sym.startswith(('43', '83', '87', '88', '92')):
            return f"bj{sym}"
        return ""

    @staticmethod
    def _fetch_a_share_via_em(symbol: str, start_date: str, end_date: str,
                              adjust: str = ADJUST_QFQ) -> pd.DataFrame:
        """东财日线 (兜底源)：兼容北交所等新浪未覆盖的标的。

        ★v6.23：出口处把「成交量」从**手**换算成**股**（见 `EM_VOLUME_UNIT`）——
        否则同一分区里会同时存在两种单位，量能副图出现 100× 台阶。
        """
        try:
            df = ak.stock_zh_a_hist(
                symbol=symbol, period="daily", start_date=start_date,
                end_date=end_date, adjust=adjust or "", timeout=EM_TIMEOUT_SECONDS,
            )
            if df is not None and not df.empty and '成交量' in df.columns:
                df = em_volume_to_shares(df)
                logging.info(f"东财兜底源成交量已由「手」换算为「股」(×{EM_VOLUME_UNIT}) [{symbol}]")
            return df if df is not None else pd.DataFrame()
        except Exception as e:
            logging.warning(f"A股日线东财源失败 [{symbol}]: {e}")
            return pd.DataFrame()

    @staticmethod
    def fetch_a_share_daily(symbol: str, start_date: str = "20100101", end_date: str = None,
                            adjust: str = ADJUST_QFQ) -> pd.DataFrame:
        """
        拉取 A 股历史日线数据。

        【数据源路由】主源 = 新浪 (stock_zh_a_daily)，与期货主力接口同源，
        在国内多数网络环境（含受限代理）均可直达；
        新浪失败时自动降级到东财 (stock_zh_a_hist)。
        ⚠ ★1.70 / §11.5-131：**北交所也算"新浪覆盖的市场"**（老段 43/83/87/88 + 新段 92，
          实测 `bj920000` 有 668 行）—— 旧注释写"北交所走东财兜底"是**过时的**，
          而东财的代码映射里没有 920 ⇒ 那句话等于"北交所全下不了"。
        **两个源都按同一个 `adjust` 取值拉取** —— 复权口径必须整条链路一致，
        否则"主源失败降级"会静默换一种复权（这是最阴的数据事故）。

        :param adjust: `ADJUST_QFQ` 前复权（默认，全 app 既有行为）/
                       `ADJUST_NONE` 不复权（P8 新增，存 `kline_daily_raw` 分区）。
        """
        if not end_date: end_date = datetime.now().strftime("%Y%m%d")
        logging.info(f"开始拉取 A股 {symbol} 日线数据 (adjust={adjust or 'none'})...")
        ensure_js_engine()                       # ★2.25：新浪接口内会创建 MiniRacer
        note_fetch_error("")                     # ★1.92：每只票单独记，不跨标的残留

        # 1) 主源：新浪 (需带市场前缀)
        #   ⚠ ★1.70 / §11.5-124：**别在这里补 `timeout=`** —— `ak.stock_zh_a_daily` 的签名里没有
        #     这个参数（内部 6 处 `requests.get` 全裸奔），传了只会被 TypeError 吃掉、看着像修了。
        #     本路径的超时由**进程级 socket 默认超时**兜住：`data/net_env.apply()`（默认 20s）。
        #     实证：2026-10-11 用户实测就是卡在这一行的 TLS 握手，永久阻塞 ⇒ 点中断无效。
        from data.provider_router import history_order
        _order = history_order(start_date)

        sina_symbol = AkShareFeed._to_sina_stock_symbol(symbol)
        sina_error = ""
        if sina_symbol:
            sina_network_fail = False
            try:
                df = ak.stock_zh_a_daily(symbol=sina_symbol, start_date=start_date,
                                         end_date=end_date, adjust=adjust or "")
                if df is not None and not df.empty:
                    return AkShareFeed._normalize_ohlcv(df, KLINE_CN_RENAME, symbol)
            except Exception as e:
                # ⚠ 不要把异常对象 `e` 存进外层变量：traceback 会连帧里的
                #   akshare `js_code = MiniRacer()` 一起攥住不释放（事件循环线程泄漏）。
                #   这里只需要一个"是不是网络类失败"的布尔判据。
                sina_network_fail = isinstance(e, OSError)
                logging.warning(f"A股日线新浪源失败 [{sina_symbol}]: {e}")
                sina_error = f"新浪源: {e}"
            # ★2.38 下载可靠性：akshare 的 stock_zh_a_daily 在 amount.js 返回 (null) 时抛
            #   "No value to decode"（停牌 / 退市 / CDR 等），但 klc_kl.js 的 OHLCV+成交额是齐的。
            #   非网络类失败（解码/数据类异常，或静默回空）⇒ 走同源容错直取：
            #   口径与 akshare 一致；股本/换手是可选列，缺了留空不填 0；
            #   拿到数据 ⇒ 正常返回；源端正常返回空（区间内没有数据）⇒ 不是报错，按 no_data 处理。
            #   ⚠ 真网络失败（OSError / requests 异常）不重打一遍同源，保留错误交上层重试。
            if not sina_network_fail:
                try:
                    from data.sina_history import fetch_daily as _sina_daily
                    lenient = _sina_daily(sina_symbol, start_date, end_date,
                                          adjust=adjust or "")
                    if lenient is not None and not lenient.empty:
                        note_fetch_error("")
                        return AkShareFeed._normalize_ohlcv(lenient, KLINE_CN_RENAME, symbol)
                    sina_error = ""       # 源端正常空响（退市/区间无数据）≠ 网络错误
                except Exception as e:  # noqa: BLE001 —— 容错源也失败 ⇒ 仍按真报错交给上层
                    logging.warning(f"A股日线新浪容错源失败 [{sina_symbol}]: {e}")
                    sina_error = sina_error or f"新浪源: {e}"
            if sina_error:
                note_fetch_error(sina_error)   # ★1.92：真报错 ⇒ 上层值得重试

        # 2) 近年/增量：登录档东财直连（带 Cookie；受每日预算保护）
        #    默认关：东财 qfq 是加法复权，与新浪比例前复权不同；开启前必须先做一致性校验。
        if ("tencent" in _order and os.environ.get("JIAN_EM_DIRECT", "0") == "1"):
            try:
                from data.em_history import fetch_daily as _em_direct
                em_hit = _em_direct(symbol, start_date, end_date, adjust=adjust)
                if em_hit is not None and not em_hit.empty:
                    note_fetch_error("")
                    return AkShareFeed._normalize_ohlcv(em_hit, KLINE_CN_RENAME, symbol)
            except Exception as e:  # noqa: BLE001 —— 直连失败继续降级
                logging.info("东财直连历史失败 [%s]: %s", symbol, e)

        # 3) 近年/增量：腾讯 640 根备源（全历史不适用；volume 手→股）
        #    默认关：腾讯 qfq 与新浪比例前复权仍有差异（实测 000001 约 5%），
        #    直接拼进新浪历史会污染复权口径；需显式 opt-in 并自行校验。
        if ("tencent" in _order
                and os.environ.get("JIAN_TENCENT_HISTORY", "0") == "1"):
            try:
                from data.tencent_market import fetch_daily as _tencent_daily
                tc_df = _tencent_daily(symbol, start_date, end_date, adjust=adjust)
                if tc_df is not None and not tc_df.empty:
                    note_fetch_error("")
                    return AkShareFeed._normalize_ohlcv(tc_df, KLINE_CN_RENAME, symbol)
            except Exception as e:  # noqa: BLE001 —— 备源失败继续走东财
                logging.info("腾讯日线备源失败 [%s]: %s", symbol, e)

        # 4) 兜底：东财 (覆盖北交所与新浪暂未支持的标的)
        em_df = AkShareFeed._fetch_a_share_via_em(symbol, start_date, end_date, adjust=adjust)
        if not em_df.empty:
            note_fetch_error("")                   # 兜底成功 ⇒ 清掉主源那笔错误
            return AkShareFeed._normalize_ohlcv(em_df, KLINE_CN_RENAME, symbol)

        if sina_error:
            logging.error(f"A股日线拉取失败: {symbol} (主源与兜底源均未返回数据): "
                          f"{str(sina_error)[:160]}")
        else:
            logging.info(f"A股日线无数据: {symbol}（源端正常返回空：退市/停牌/区间内无数据）")
        # ⚠ 这里**不动** error：两源都"正常返回空" ⇒ 保持空串（= 真的没有这只票），
        #   上层据此**不重试**；只有真的抛过错才留下错误文本。
        return pd.DataFrame()

    @staticmethod
    def _etf_volume_amount_ok(df: pd.DataFrame, symbol: str,
                              tol: float = 0.05) -> bool:
        """校验 ETF 日线的量价单位是否自洽；不通过 ⇒ 拒写（防 100× 单位事故）。

        ★2.42 / ETF-LOF P1.5（用户 2026-12-17 拍板 + 同日二次收口）：
        `close × volume` **不是**成交额的等式：`amount = Σ(逐笔价×量) = VWAP × volume`，
        `|close×volume/amount − 1| = |close/VWAP − 1|`。在高振幅日（振幅 ≥7%，
        收盘落在最高/最低附近），close 与全天均价 VWAP 天然可差 5%~8% —— 这是
        **数学上必然的正常现象**，全市场大跌/大涨日几乎每只长历史 ETF 都会命中，
        不是源数据错误、更不是单位事故。旧版把它按行判 5% 且保留时仍逐只打
        WARNING ⇒ 下载时几乎每只 ETF 都刷一条“少数行不匹配”，纯属噪声。

        新判据只拦**真正的单位/口径级错误**，正常波动静默通过：
          ① 整体尺度：`median(|close×volume/amount − 1|) > tol`
             （真实原始数据中位数通常 0.2%~0.8%；100× / 手↔股 / 元↔万元错会到 90%+）；
          ② 局部单位错（有 low/high 时）：`VWAP = amount / volume` 必须落在当日
             `[low, high]`（1% 容差）—— 单位错会让 VWAP 偏离 100×/0.01× 而越界；
             越界行占比 > 20% ⇒ 拒写。没有 low/high 的旧式窄表回落到 `bad_ratio > 20%`。
        少数正常高振幅行**静默保留**（不再逐只 WARNING）；只有拒写才记一条 WARNING。
        ⚠ 本判据只用于**落盘前的原始（未复权）日线**；落盘后的 qfq 只缩放 OHLC，
          `amount/volume` 保持原值，不能再拿它做量额比对。
        """
        if df is None or df.empty or "amount" not in df.columns:
            return True                       # amount 是可选列，没有就不做这项判据
        close = pd.to_numeric(df["close"], errors="coerce")
        volume = pd.to_numeric(df["volume"], errors="coerce")
        amount = pd.to_numeric(df["amount"], errors="coerce")
        calc = close * volume
        mask = calc.notna() & amount.notna() & (calc > 0) & (amount > 0)
        if not mask.any():
            return True
        rel = (calc[mask] - amount[mask]).abs() / amount[mask]
        bad = rel > float(tol)
        median_rel = float(rel.median())
        # 量额整体尺度错：与是否有单行超 tol 无关，先判这一条
        if median_rel > float(tol):
            logging.warning(
                "ETF 成交量/成交额整体不匹配 [%s]: 中位偏差 %.1f%%（拒写）",
                symbol, median_rel * 100)
            return False
        # VWAP 硬约束（数学恒成立：全天成交均价必在最低~最高价之间）
        vwap_out_ratio = None
        if "low" in df.columns and "high" in df.columns:
            low = pd.to_numeric(df["low"], errors="coerce")
            high = pd.to_numeric(df["high"], errors="coerce")
            vmask = (amount.notna() & volume.notna() & (amount > 0) & (volume > 0)
                     & low.notna() & high.notna() & (low > 0) & (high > 0))
            if vmask.any():
                vwap = amount[vmask] / volume[vmask]
                inside = ((vwap >= low[vmask] * 0.99)
                          & (vwap <= high[vmask] * 1.01))
                vwap_out_ratio = float((~inside).mean())
        if vwap_out_ratio is not None:
            if vwap_out_ratio > 0.20:
                logging.warning(
                    "ETF 成交量/成交额整体不匹配 [%s]: VWAP 越出当日高低价区间 %.0f%% 行"
                    "（中位 close×volume 偏差 %.1f%%；拒写）",
                    symbol, vwap_out_ratio * 100, median_rel * 100)
                return False
            return True
        # 兼容无 low/high 的窄表：只保留「局部单位错」占比兜底
        bad_ratio = float(bad.mean())
        if bad_ratio > 0.20:
            logging.warning(
                "ETF 成交量/成交额整体不匹配 [%s]: %d/%d 行超 %.0f%%（拒写）",
                symbol, int(bad.sum()), int(mask.sum()), tol * 100)
            return False
        return True

    @staticmethod
    def fetch_etf_daily(symbol: str, start_date: str = None,
                        end_date: str = None) -> pd.DataFrame:
        """拉取场内 ETF/LOF 日线（新浪 `fund_etf_hist_sina`，不复权源）。

        - 先按基金代码识别，**绝不走 `stock_zh_a_daily`**（那是 510300 画不出来的根因）；
        - 裁掉 `postVol/postAmt`；`volume` 已是**股**，不乘 100；
        - `date` 过滤、OHLCV 质量闸门、`close×volume≈amount` 单位闸门均通过才返回；
        - 失败返回空表并写 `note_fetch_error`，上层按既有网络/质量失败口径处理。
        """
        note_fetch_error("")
        if not is_fund_code(symbol):
            logging.warning("非场内基金代码，拒绝走 ETF 日线接口: %s", symbol)
            return pd.DataFrame()
        sina_symbol = AkShareFeed._to_sina_stock_symbol(symbol)
        if not sina_symbol:
            logging.warning("ETF 代码无法映射市场前缀: %s", symbol)
            return pd.DataFrame()
        try:
            ensure_js_engine()                  # ★2.25/2.42：ETF 批量路径同样先单线程预热 V8
            df = ak.fund_etf_hist_sina(symbol=sina_symbol)
        except Exception as e:                  # noqa: BLE001 —— 网络异常绝不外泄
            logging.warning("ETF 日线拉取失败 [%s]: %s", sina_symbol, e)
            note_fetch_error(f"ETF源: {e}")
            return pd.DataFrame()
        if df is None or df.empty:
            return pd.DataFrame()

        out = AkShareFeed._normalize_ohlcv(df, {}, symbol)
        if out.empty:
            return pd.DataFrame()
        if start_date:
            start_ts = pd.to_datetime(start_date, errors="coerce")
            if pd.notna(start_ts):
                out = out[out["date"] >= start_ts]
        if end_date:
            end_ts = pd.to_datetime(end_date, errors="coerce")
            if pd.notna(end_ts):
                out = out[out["date"] <= end_ts]
        if out.empty:
            return pd.DataFrame()

        problems = check_ohlcv(out)
        if problems:
            logging.warning("ETF 日线质量拒收 [%s]: %s", symbol, "；".join(problems))
            note_fetch_error("ETF质量: " + "；".join(problems))
            return pd.DataFrame()
        if not AkShareFeed._etf_volume_amount_ok(out, symbol):
            note_fetch_error("ETF成交量与成交额不匹配（疑似单位错误）")
            return pd.DataFrame()
        return out.reset_index(drop=True)

    @staticmethod
    def fetch_cninfo_dividends(symbol: str) -> pd.DataFrame:
        """巨潮资讯个股历史分红送配（A 股事件只读源）。

        返回原始中文字段；调用方负责列名/单位归一。网络失败抛异常，由审计层
        单只记失败，不影响整批。
        """
        return ak.stock_dividend_cninfo(symbol=str(symbol).strip())

    @staticmethod
    def fetch_cninfo_share_changes(symbol: str, start_date: str = "19900101",
                                   end_date: str = "20261231") -> pd.DataFrame:
        """巨潮资讯个股股本变动（股改/送转/增发/配股上市等，只读源）。"""
        return ak.stock_share_change_cninfo(
            symbol=str(symbol).strip(), start_date=start_date, end_date=end_date)

    @staticmethod
    def fetch_cninfo_allotments(symbol: str, start_date: str = "19900101",
                                end_date: str = "20261231") -> pd.DataFrame:
        """巨潮资讯个股配股实施方案（除权基准日/比例/价格，只读源）。"""
        return ak.stock_allotment_cninfo(
            symbol=str(symbol).strip(), start_date=start_date, end_date=end_date)

    @staticmethod
    def fetch_etf_dividends(symbol: str) -> pd.DataFrame:
        """拉取 ETF/LOF 累计分红表 ⇒ `[date, cumdiv]`；**网络失败抛异常**。

        调用方 `fetch_etf_daily_adjusted()` 必须把异常转成「不复权 + 标注」，
        绝不能把"分红表拿不到"伪装成"没有分红"。
        """
        if not is_fund_code(symbol):
            return pd.DataFrame(columns=["date", "cumdiv"])
        sina_symbol = AkShareFeed._to_sina_stock_symbol(symbol)
        if not sina_symbol:
            return pd.DataFrame(columns=["date", "cumdiv"])
        ensure_js_engine()
        df = ak.fund_etf_dividend_sina(symbol=sina_symbol)
        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "cumdiv"])
        if "日期" not in df.columns or "累计分红" not in df.columns:
            raise ValueError("ETF 分红表缺 日期/累计分红 列")
        out = df[["日期", "累计分红"]].copy()
        out.columns = ["date", "cumdiv"]
        out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
        out["cumdiv"] = pd.to_numeric(out["cumdiv"], errors="coerce")
        out = out.dropna(subset=["date", "cumdiv"]).sort_values("date")
        return out.drop_duplicates("date", keep="last").reset_index(drop=True)

    @staticmethod
    def fetch_etf_daily_adjusted(symbol: str) -> pd.DataFrame:
        """ETF 日线 + 本地等比前复权；结果 DataFrame.attrs 带 `etf_adjust` 元数据。

        - 分红表网络失败/闸门不通过 ⇒ 返回**原始不复权** + `adjust=raw` + 原因；
        - 闸门通过 ⇒ 返回前复权价 + `adjust=qfq` + `div_last/boundary`；
        - 没有分红事件 ⇒ 价格等同不复权，但 `adjust=qfq, reason=no_dividends`。
        """
        raw = AkShareFeed.fetch_etf_daily(symbol)
        if raw.empty:
            return raw
        try:
            divs = AkShareFeed.fetch_etf_dividends(symbol)
        except Exception as e:                  # noqa: BLE001 —— 分红表失败必须退回原始价
            logging.warning("ETF 分红表拉取失败 [%s]: %s", symbol, e)
            out = raw.copy()
            out.attrs["etf_adjust"] = {
                "adjust": "raw", "reason": "dividend_fetch_failed",
                "detail": str(e), "div_last": "", "boundary": "", "events": 0}
            return out
        out, meta = compute_etf_qfq(raw, divs)
        out.attrs["etf_adjust"] = meta
        return out

    @staticmethod
    def fetch_daily_auto(symbol: str, start_date: str = None, end_date: str = None,
                         adjust: str = ADJUST_QFQ) -> pd.DataFrame:
        """
        【智能路由】根据代码形态自动选择数据源。
        场内基金 (510300/159915) -> ETF 接口；A 股 (600519) -> A股接口；
        含字母 (RB) -> 期货主力接口。

        :param start_date: 增量拉取起点 (YYYYMMDD)。A股/ETF支持；期货主力接口不支持，
                           传入时会被忽略（仍返回全量），由上层统一做合并去重。
        :param adjust: 仅对 A 股有效（ETF 源本身不复权，期货无复权概念）。
        """
        ensure_js_engine()                       # ★2.25：ETF/期货/新浪日线都可能走 V8
        if is_fund_code(symbol):
            return AkShareFeed.fetch_etf_daily(symbol, start_date=start_date,
                                               end_date=end_date)
        if is_stock_code(symbol):
            return AkShareFeed.fetch_a_share_daily(symbol, start_date=start_date,
                                                   end_date=end_date, adjust=adjust)
        return AkShareFeed.fetch_futures_daily(symbol, start_date=start_date,
                                               end_date=end_date)

    # ==========================================
    # 分钟线 (v6.21 · §7-B6 STEP 3 / §7 D3)
    # ==========================================
    # 【立项前实测结论 · 2026-09-16 探针（临时脚本，跑完即删）】
    #   ① 新浪 `stock_zh_a_minute` 可用，**固定回吐最近 1970 根**（实测 600519）：
    #        1m ≈ 9 个交易日 / 5m ≈ 42 / 15m ≈ 124 / 30m ≈ 247 / 60m ≈ 493
    #      ⇒ 各档位**历史深度不同**，所以分钟档位**各自独立取数、绝不本地聚合**
    #        （把 1m 聚合成 5m 只会把历史从 42 天缩到 9 天）。
    #   ② 东财 `stock_zh_a_hist_min_em` 在本机被代理拦截（ProxyError）⇒ **不接入**：
    #        未验证的降级路径等于埋雷 —— 与 §9-H 同源纪律一致（宁可少一条路，
    #        也不要一条从没跑通的路）。
    #   ③ `adjust` 参数**实测不生效**（前复权 vs 不复权逐根比对 1970 根差异 = 0）
    #      ⇒ 分钟**只有一种口径 = 真实成交价（不含复权）**。UI 必须明说这一点，
    #        绝不能把它伪装成"前复权的分钟线"（§5.3 口径唯一直说）。
    MINUTE_FETCH_LIMIT = 1970

    @staticmethod
    def fetch_a_share_minute(symbol: str, period: str = "5m") -> pd.DataFrame:
        """拉取 A 股分钟线（新浪源 · **不复权口径**，见本节头实测结论）。

        :param period: 分钟档位 `1m/5m/15m/30m/60m`（用 `core.utils.normalize_period` 归一）
        :return: 标准列 `date/open/high/low/close/volume`（`date` 含时分秒）；失败/非股票返回空表
        """
        period_key = normalize_period(period)
        if period_key not in MINUTE_PERIODS:
            logging.warning(f"非分钟周期被拒绝: {period}")
            return pd.DataFrame()
        sina_symbol = AkShareFeed._to_sina_stock_symbol(symbol)
        if not sina_symbol:
            logging.warning(f"分钟线仅支持 A 股代码（无法识别的市场）: {symbol}")
            return pd.DataFrame()
        try:
            # 新浪的 period 参数是**纯数字**（"5"），且只认 adjust 语义之外的原始价
            df = ak.stock_zh_a_minute(symbol=sina_symbol, period=period_key[:-1], adjust="")
        except Exception as e:  # noqa: BLE001 —— 网络异常绝不外泄到 UI
            logging.warning(f"A股分钟线拉取失败 [{symbol} {period_key}]: {e}")
            return pd.DataFrame()
        if df is None or df.empty:
            return pd.DataFrame()

        out = AkShareFeed._normalize_ohlcv(df, {"day": "date"}, symbol)
        # 新浪返回的 volume/amount 是字符串，`_normalize_ohlcv` 已按 OHLCV_COLUMNS 转数值；
        # 这里只保留标准六列 + 口算不清的冗余列一律丢掉（分钟表越小越好）。
        keep = [c for c in OHLCV_COLUMNS if c in out.columns]
        return out[keep].tail(AkShareFeed.MINUTE_FETCH_LIMIT).reset_index(drop=True)

    # ==========================================
    # 指数成分股 (批量预下载用)
    # ==========================================
    @staticmethod
    def fetch_index_constituents(code: str) -> pd.DataFrame:
        """
        拉取指数成分股代码列表（如 000300 沪深300 / 000905 中证500）。

        【代码规范】入参**兼容两种形态**（`sh000300` / `000300`），内部先经
        `normalize_cons_code` 归一成 akshare 要的 6 位纯数字 —— M2/M3 的指数下拉
        用的是 `INDEX_PRESETS` 的带前缀键（2026-09-20 用户实测：不规范化时三个
        候选接口全部失败，表现为"接口未返回成分股"）。

        【候选顺序 = 可信度排序（v6.42，用户实测驱动）】
        ① `index_stock_cons_csindex`（**中证指数官网**）：权威名单、给满 300/500 只，
           带「日期」快照列 ⇒ 诚实上报"名单是哪天的"；
        ② `index_stock_cons`（同花顺快照）：实测**缺斤短两**（沪深300→288 / 中证500→429），
           降为兜底；③ 新浪再兜底。旧顺序把同花顺排第 1 ⇒ "有效只数比指数名义少一截"
           的谜团根因就在这。

        【返回】`symbol` 列 + `snapshot_date` 列（官网「日期」/同花顺「纳入日期」的
        最大值；拿不到就留空串 —— 诚实，不猜）。

        【容错】akshare 的成分股接口历史上换过多次名字，这里按优先级逐个试，
        任一成功即返回；全部失败返回空 DF，由上层提示用户改用其它来源，
        绝不抛异常打断批量任务。
        """
        code = normalize_cons_code(code)
        if not (len(code) == 6 and code.isdigit()):
            logging.error(f"指数成分股代码格式不对: {code!r}"
                          f"（应为 6 位数字，如 000300；兼容 sh000300 形态）")
            return pd.DataFrame()

        candidates = (
            ("index_stock_cons_csindex", {"symbol": code}),
            ("index_stock_cons", {"symbol": code}),
            ("index_stock_cons_sina", {"symbol": code}),
        )
        for func_name, kwargs in candidates:
            func = getattr(ak, func_name, None)
            if func is None:
                continue
            try:
                df = func(**kwargs)
                if df is None or df.empty:
                    continue
                # ★ 选列必须精确（v6.42 回归教训）：官网 csindex 的 df 里也有「指数代码」列，
                #   旧逻辑"第一个含'代码'的列"会命中它 ⇒ 把指数自己当成唯一成分
                #   （用户实测：选沪深300 ⇒ "名单 1 只 · 缺 000300"）。
                #   先按权威列名精确找，再退"含代码但不含指数"的列 —— 绝不拿指数码当名单。
                col = next((c for c in df.columns
                            if str(c).strip() in ("成分券代码", "品种代码", "构成代码", "代码")),
                           None)
                if col is None:
                    col = next((c for c in df.columns
                                if "代码" in str(c) and "指数" not in str(c)), None)
                if col is None:
                    continue
                symbols = (df[col].astype(str).str.strip()
                           .str.extract(r"(\d{6})", expand=False).dropna().unique().tolist())
                if symbols:
                    symbols = sorted(set(symbols))
                    # 快照日期：官网「日期」/ 同花顺「纳入日期」—— 哪个列名在就用哪个
                    snap = ""
                    date_col = next((c for c in df.columns
                                     if str(c).strip() in ("日期", "纳入日期")), None)
                    if date_col is not None:
                        try:
                            vals = pd.to_datetime(df[date_col], errors="coerce").dropna()
                            if len(vals):
                                snap = str(vals.max().date())
                        except (TypeError, ValueError):  # noqa: BLE001 —— 日期列坏不连累名单
                            snap = ""
                    logging.info(f"指数成分股 [{code}] 来自 {func_name}: "
                                 f"{len(symbols)} 只，快照 {snap or '未知'}")
                    return pd.DataFrame({"symbol": symbols,
                                         "snapshot_date": [snap] * len(symbols)})
            except Exception as e:  # noqa: BLE001
                logging.warning(f"指数成分股接口 {func_name} 失败 [{code}]: {e}")
        logging.error(f"指数成分股拉取失败: {code} (所有候选接口均不可用)")
        return pd.DataFrame()

    # ==========================================
    # 大盘指数日线 (Index Daily) 阶段C
    # ==========================================
    @staticmethod
    def fetch_index_daily(symbol: str, min_date: str = "20050101") -> pd.DataFrame:
        """
        拉取大盘/板块指数历史日线 (新浪源 stock_zh_index_daily)。

        :param symbol: 新浪指数代码，必须带市场前缀，如 "sh000001"(上证) / "sz399001"(深成)
        :param min_date: 裁剪早于该日的数据 (格式 YYYYMMDD)，降低存储与回测开销。
                         注意：仅做截断不减未来，指数数据自 1990 年起全量可得。
        """
        sym = str(symbol or "").strip().lower()
        if not is_index_symbol(sym):
            logging.error(f"指数代码格式错误: {symbol} (需形如 sh000001 / sz399001)")
            return pd.DataFrame()
        logging.info(f"开始拉取指数 {sym} 日线数据...")
        try:
            df = ak.stock_zh_index_daily(symbol=sym)
            if df is None or df.empty:
                return pd.DataFrame()
            # 新浪指数接口已返回标准英文列 date/open/high/low/close/volume；
            # 统一走清洗管道：日期强转 + 数值强转 + 打标 (无中文列需重命名)
            df = AkShareFeed._normalize_ohlcv(df, {}, sym)
            try:
                cutoff = pd.Timestamp(min_date)
                df = df[df['date'] >= cutoff]
            except Exception:
                pass
            return df.reset_index(drop=True)
        except Exception as e:
            logging.error(f"拉取指数日线失败 [{sym}]: {e}")
            return pd.DataFrame()
