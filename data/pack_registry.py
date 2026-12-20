# data/pack_registry.py
"""离线数据包 · 数据资产登记表（DATA-PACK DP1 · 单一真源）。

【为什么要"登记表"而不是按 zone 写死打包逻辑】
离线数据包不是"复制 data_lake 目录"：数据湖里有可分发行情、公共参考缓存、
可重建的派生缓存，以及用户私有文件（组合/偏好/凭据/回测结果）。
后续还会有更多数据源与数据类型（JSON 文档、按日期分区的 parquet、未来 SQLite 等）。
⇒ 所有可打包对象先在这里登记为 `AssetDef`（白名单）：
  · 打包器/校验器/导入器/UI 只认登记表，不再各自写死 zone 名；
  · 新增数据类型 = 加一条 `AssetDef`（+ 必要时在 `pack_adapters.py` 加一个存储适配器）；
  · `private` / `derived` 不在 packable 白名单里，manifest 里即使伪造也会被拒绝；
  · `publishable`（allowed / review / forbidden）与 `source_note` 由代码登记、git 审核，
    打包人只能勾选并补充来源备注，不能把 forbidden 改成可发布。
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "PACK_FORMAT", "PACK_SCHEMA", "STATE_SCHEMA", "PACK_SUFFIX",
    "AssetDef", "ASSETS", "KNOWN_EXCLUDED", "PACKABLE_CATEGORIES",
    "asset_for", "packable_assets", "default_asset_keys", "resolve_asset_keys",
    "PackRegistryError",
]

PACK_FORMAT = "jian.data-pack"
PACK_SCHEMA = 1
STATE_SCHEMA = 1
PACK_SUFFIX = ".jianpack"

PUBLIC_CATEGORIES = ("public_market", "public_ref")
# ★2.60：本地备份资产（自算历史/本地详情缓存）复用同一离线包导出/导入；
# 不在默认全量包内（需在导出界面显式勾选，publishable=review），不混入公开发布资产。
PACKABLE_CATEGORIES = PUBLIC_CATEGORIES + ("local_backup",)
STORAGES = ("parquet_symbol", "parquet_date", "parquet_flat", "json_doc", "json_dir")
MERGE_POLICIES = ("by_coverage", "by_date", "keep_local")


class PackRegistryError(ValueError):
    """登记表/选择不合规（未知资产、私有资产、禁止发布等）。"""


@dataclass(frozen=True)
class AssetDef:
    """一个可打包/可导入的数据资产（逻辑单位 = 一个数据集，而不是目录）。"""
    key: str                       # 稳定逻辑 ID（manifest 里只写它）
    display_name: str
    category: str                  # public_market / public_ref
    storage: str                   # parquet_symbol / parquet_date / parquet_flat / json_doc
    source_root: str               # lake（data_lake 下） / user（USER_DATA_DIR 下）
    rel_path: str                  # lake: 相对 data_lake 的目录；user: 相对 USER_DATA_DIR 的文件路径
    zone: str = ""                 # 数据湖分区名（绑 lake_schema / DataLakeManager）
    dataset: str = ""              # contracts.DATASETS 数据集名（无 zone 合约时用）
    sidecars: tuple = ()           # 与主 parquet 成对搬运的后缀（如 .meta.json）
    extras: tuple = ()             # 目录内随附文件通配（如 *.primary.json / 固定文件名）
    schema_version: int = 1        # 该资产 manifest 结构版本（只增可选列）
    publishable: str = "review"    # allowed / review / forbidden
    default_include: bool = False  # 默认打包选择是否勾选
    sources: tuple = ()            # 来源列表（展示与 manifest）
    source_note: str = ""          # 来源/口径说明（入包必须非空）
    license_note: str = ""
    merge_policy: str = "keep_local"   # by_coverage / by_date / keep_local
    date_col: str = "date"         # parquet 日期列（取 footer min/max 用）
    pack_group: str = "core"       # core / addon（打包预设分组，展示用）


_ASSETS = (
    AssetDef(
        "kline_daily", "股票日线（前复权）", "public_market", "parquet_symbol",
        "lake", "kline/daily", zone="kline_daily", dataset="bar_daily",
        publishable="allowed", default_include=True,
        sources=("新浪财经日线（主源）", "东方财富（兜底/备源）"),
        source_note="A股日线前复权（主源新浪财经，东财兜底）；列合约见 bar_daily。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "kline_daily_raw", "股票日线（不复权）", "public_market", "parquet_symbol",
        "lake", "kline/daily_raw", zone="kline_daily_raw", dataset="bar_daily",
        publishable="allowed", default_include=True,
        sources=("新浪财经日线（主源）", "东方财富（兜底/备源）"),
        source_note="A股日线不复权（与 kline_daily 同源、独立分区）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "etf_daily", "场内基金日线", "public_market", "parquet_symbol",
        "lake", "etf/daily", zone="etf_daily", dataset="etf_daily",
        sidecars=(".meta.json",),
        publishable="allowed", default_include=True,
        sources=("新浪财经场内基金日线", "本地等比前复权元数据"),
        source_note="场内 ETF/LOF 日线；`<symbol>.meta.json` 与 parquet 成对搬运。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "etf_share_daily", "ETF 份额与净值", "public_market", "parquet_symbol",
        "lake", "etf/share_daily", zone="etf_share_daily", dataset="etf_share_daily",
        publishable="allowed", default_include=True,
        sources=("上海证券交易所", "深圳证券交易所", "东方财富净值"),
        source_note="宽基 ETF 份额与净值事实；逐文件来源见文件内 shares_source/nav_source。",
        license_note="仅作研究交流，按交易所/数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "futures_daily", "期货日线", "public_market", "parquet_symbol",
        "lake", "futures/daily", zone="futures_daily", dataset="futures_daily",
        publishable="allowed", default_include=True,
        sources=("新浪财经期货",),
        source_note="国内期货主连/合约日线（无复权；含持仓量 open_interest）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "index_daily", "大盘/行业指数日线", "public_market", "parquet_symbol",
        "lake", "macro/index", zone="index_daily",
        publishable="allowed", default_include=True,
        sources=("新浪财经指数",),
        source_note="大盘/行业指数日线（带市场前缀代码，如 sh000001）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "index_valuation", "指数估值快照", "public_ref", "parquet_flat",
        "lake", "index/valuation", zone="index_valuation",
        sidecars=(".meta.json",),
        publishable="review", default_include=True, pack_group="addon",
        sources=("参考站公开接口",),
        source_note="指数估值最新快照（190 只指数当前 PE/PB/股息率/ROE/分位）；"
                    "snapshot.meta.json 记录最近成功/失败尝试与来源声明；导入默认保留本地。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="keep_local", date_col="update_time",
    ),
    AssetDef(
        "index_valuation_history", "指数估值历史", "public_ref", "parquet_symbol",
        "lake", "index/valuation_history", zone="index_valuation_history",
        publishable="review", default_include=True, pack_group="addon",
        sources=("参考站公开接口（历史回填）", "每日快照追加"),
        source_note="指数估值按日历史（date/pe/pb/xilv/roe/close/source/fetched_at；"
                    "roe 为小数口径；逐文件来源见 source/fetched_at）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage", date_col="date",
    ),
    AssetDef(
        "kline_min", "股票分钟线", "public_market", "parquet_symbol",
        "lake", "kline/minute", zone="kline_min",
        publishable="allowed", default_include=False, pack_group="addon",
        sources=("新浪财经分钟线",),
        source_note="股票分钟线（仅保留当前本地已有范围；体积增长快，默认不勾选）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "fin_report", "财务报表", "public_market", "parquet_date",
        "lake", "fundamentals/report", zone="fin_report", dataset="fin_report",
        publishable="allowed", default_include=True, date_col="report_date",
        sources=("东方财富财报数据",),
        source_note="A股财务报表（按报告期分文件；逐行来源见 source 列）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_date",
    ),
    AssetDef(
        "valuation", "每日估值", "public_market", "parquet_date",
        "lake", "fundamentals/value", zone="valuation", dataset="valuation_daily",
        publishable="allowed", default_include=True,
        sources=("东方财富估值数据",),
        source_note="每日估值（PE/PB/总市值；逐行来源见 source 列）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_date",
    ),
    AssetDef(
        "dividend_event", "分红送转事件", "public_market", "parquet_symbol",
        "lake", "fundamentals/dividends", zone="dividend_event",
        sidecars=(".meta.json",),
        publishable="review", default_include=False, pack_group="addon",
        sources=("巨潮资讯（常规）", "同花顺API（可选增强）"),
        source_note="A 股分红送转事件（每股现金分红/送股/转增，按除权除息日落盘）；"
                    "逐行来源见 source 列；同花顺可选路径获取的数据打包前请按来源说明复核。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage", date_col="ex_date",
    ),
    AssetDef(
        "macro_eco", "宏观经济", "public_market", "parquet_symbol",
        "lake", "macro/economy", zone="macro_eco",
        publishable="allowed", default_include=True,
        sources=("公开宏观经济数据",),
        source_note="宏观经济指标（CPI、货币供应量、社融等；当前本地可能为空）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "margin_daily", "两融账户统计（平均维持担保比例）", "public_market", "parquet_symbol",
        "lake", "macro/margin", zone="margin_daily", dataset="margin_daily",
        publishable="allowed", default_include=True, pack_group="addon",
        sources=("东方财富数据中心 · 融资融券账户统计（两融账户信息）",),
        source_note="市场级两融账户统计（date/avg_guarantee_ratio 等；A_SHARE.parquet 单文件；"
                    "历史数据不随每日更新改变，适合纳入离线包；平均维持担保比例为账户平均口径，"
                    "缺失不填补）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "sentiment", "市场情绪", "public_market", "parquet_symbol",
        "lake", "alternative/sent", zone="sentiment",
        publishable="allowed", default_include=True,
        sources=("公开市场情绪数据",),
        source_note="市场情绪/资金流向等另类数据（当前本地可能为空）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "hot_topic", "热门题材", "public_market", "parquet_symbol",
        "lake", "alternative/hot", zone="hot_topic",
        publishable="allowed", default_include=True,
        sources=("东方财富/同花顺热度榜",),
        source_note="热门题材/热度榜数据（当前本地可能为空）。",
        license_note="仅作研究交流，按原始数据源条款使用。",
        merge_policy="by_coverage",
    ),
    AssetDef(
        "trade_calendar", "A股交易日历", "public_ref", "json_doc",
        "user", "trade_calendar.json",
        publishable="allowed", default_include=True,
        sources=("新浪财经交易日历",),
        source_note="A股交易日历缓存（公开数据）；本地已有不同版本时默认保留本地。",
        license_note="公开日历数据，按来源条款使用。",
        merge_policy="keep_local",
    ),
    AssetDef(
        "industry_map", "股票行业映射", "public_ref", "json_doc",
        "user", "industry_map.json",
        publishable="allowed", default_include=True,
        sources=("东方财富行业板块",),
        source_note="股票→行业映射缓存（公开数据）；本地已有不同版本时默认保留本地。",
        license_note="公开映射数据，按来源条款使用。",
        merge_policy="keep_local",
    ),
    # ---------------- 本地备份（复用同一离线包，仅显式勾选；不进入默认全量包） ----------------
    AssetDef(
        "stock_valuation_self", "个股自算估值历史（本地备份）", "local_backup",
        "parquet_symbol", "lake", "fundamentals/self_valuation",
        zone="stock_valuation_self",
        publishable="review", default_include=False, pack_group="backup",
        sources=("本地自算（财报 + 日线 + 分红底稿）",),
        source_note="本地个股 PE(TTM)/PB(LF)/ROE/股息率自算历史（从启用日起逐日积累）；"
                    "用于本机备份/迁移，非公开发布数据；合并导入按覆盖期比较。",
        license_note="本地自算派生数据，仅供本机备份迁移。",
        merge_policy="by_coverage", date_col="date",
    ),
    AssetDef(
        "index_valuation_self", "指数自算估值历史与主源状态（本地备份）", "local_backup",
        "parquet_symbol", "lake", "index/valuation_self",
        zone="index_valuation_self",
        sidecars=(".meta.json", ".primary.json"),
        extras=("*.primary.json", "maintenance.meta.json"),
        publishable="review", default_include=False, pack_group="backup",
        sources=("本地自算（成分股 + 财报 + 分红底稿）",),
        source_note="国内指数本地自算历史（从启用日逐日积累）与主源状态 sidecar"
                    "（<code>.primary.json，人工确认/回退记录）；用于本机备份/迁移。",
        license_note="本地自算派生数据，仅供本机备份迁移。",
        merge_policy="by_coverage", date_col="date",
    ),
    AssetDef(
        "portfolio_valuation_self", "组合自算估值历史（本地备份）", "local_backup",
        "parquet_symbol", "lake", "fundamentals/portfolio_self_valuation",
        zone="portfolio_valuation_self",
        publishable="review", default_include=False, pack_group="backup",
        sources=("本地自算聚合",),
        source_note="组合自身 PE/PB/ROE/股息率自算历史（从启用日逐日积累）；"
                    "用于本机备份/迁移，不足 20 日分位显示「—」。",
        license_note="本地自算派生数据，仅供本机备份迁移。",
        merge_policy="by_coverage", date_col="date",
    ),
    AssetDef(
        "index_detail_constituents", "指数成分股与行业缓存（本地备份）", "local_backup",
        "json_dir", "user", "index_detail/constituents",
        publishable="review", default_include=False, pack_group="backup",
        sources=("参考站公开接口（本地缓存）",),
        source_note="指数详情页成分股/多行业体系（申万/中证/Wind）本地 JSON 缓存；"
                    "用于本机备份/迁移，源站断开时可离线查看已缓存详情。",
        license_note="本地缓存数据，仅供本机备份迁移。",
        merge_policy="keep_local",
    ),
    AssetDef(
        "index_detail_funds", "指数关联基金缓存（本地备份）", "local_backup",
        "json_dir", "user", "index_detail/funds",
        publishable="review", default_include=False, pack_group="backup",
        sources=("参考站公开接口（本地缓存）",),
        source_note="指数详情页关联基金（热门/全部/场内/场外）本地 JSON 缓存；"
                    "用于本机备份/迁移。",
        license_note="本地缓存数据，仅供本机备份迁移。",
        merge_policy="keep_local",
    ),
)

ASSETS: dict[str, AssetDef] = {a.key: a for a in _ASSETS}

# 公开说明用：这些是数据湖/用户目录里**明确不打包**的常见项（真正的拦阻靠白名单）
KNOWN_EXCLUDED = {
    "catalog.sqlite": "derived：可由数据湖重建",
    "snapshots/bar_daily": "derived：日快照中转/审计层",
    "index_regimes.json": "derived：指数切块缓存",
    "etf_flow_pool.json": "private：用户可编辑 ETF 池",
    "etf_flow_trend_groups.json": "private：用户可编辑趋势分组",
    "etf_flow_quotes.json": "derived：最新行情快照",
    "etf_flow_sources.json": "derived：来源回执",
    "preferences.json": "private：用户偏好",
    "portfolios.json": "private：用户组合",
    "jian_trades.db": "private：交易数据库",
    "em_cookie.json": "private：登录凭据",
    "hithink_key.json": "private：同花顺金融数据 API Key",
    "formula_library.json": "private：函数总库",
    "watchlist.json": "private：自选股",
    "annotations.json": "private：图表标注",
    "backtest_results": "private：回测结果存档",
    "sweep_results": "private：参数研究结果",
    "repair_backups": "private：本地修复备份",
}


def asset_for(key: str) -> AssetDef:
    k = str(key or "").strip()
    if k not in ASSETS:
        raise PackRegistryError(f"未登记的数据资产: {k!r}")
    return ASSETS[k]


def packable_assets() -> dict[str, AssetDef]:
    return {k: a for k, a in ASSETS.items()
            if a.category in PACKABLE_CATEGORIES and a.publishable != "forbidden"}


def default_asset_keys() -> list[str]:
    return [k for k, a in packable_assets().items()
            if a.publishable == "allowed" and a.default_include]


def resolve_asset_keys(keys=None) -> list[str]:
    """校验并规整所选资产 key；None ⇒ 默认勾选集合。

    - 不在登记表 / 非公共类别 / forbidden ⇒ 报错；
    - review ⇒ 只允许在**显式** keys 里出现（默认集合已排除）；由打包人二次确认。
    """
    if keys is None:
        return default_asset_keys()
    if isinstance(keys, str):
        keys = [s.strip() for s in keys.replace("，", ",").split(",") if s.strip()]
    out: list[str] = []
    for raw in keys:
        k = str(raw or "").strip()
        if not k:
            continue
        if k not in ASSETS:
            raise PackRegistryError(f"未登记的数据资产: {k!r}")
        a = ASSETS[k]
        if a.category not in PACKABLE_CATEGORIES:
            raise PackRegistryError(f"资产 {k} 不是可打包数据（category={a.category}）")
        if a.publishable == "forbidden":
            raise PackRegistryError(f"资产 {k} 标记为禁止发布（forbidden）")
        if k not in out:
            out.append(k)
    if not out:
        raise PackRegistryError("没有选择任何可打包的数据资产")
    return out
