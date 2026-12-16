"""宽基 ETF 份额专题 · 数据契约（★2.30 / ETF-FLOW-TOPIC P0）。

只做声明：默认池、分组、provider 协议；不取数、不依赖 Qt。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

__all__ = [
    "POOL_GROUPS", "GROUP_LABELS", "DEFAULT_POOL", "default_pool",
    "normalize_pool", "is_fund_symbol", "EtfShareProvider",
    "SHARE_PROVIDERS", "SIGNAL_BANDS", "HISTORY_EARLIEST_DATE",
    "TREND_GROUP_COLORS", "TREND_GROUP_DASHES",
    "DEFAULT_TREND_GROUPS", "default_trend_groups",
    "normalize_trend_groups",
]

# 历史回看 C：日历下限（实测沪深交易所份额 2018 年起可查；更早日期由回补失败提示兜底）
HISTORY_EARLIEST_DATE = "2018-01-02"

POOL_GROUPS = ("core", "extended", "user")
GROUP_LABELS = {"core": "核心关注", "extended": "扩展观察", "user": "用户自选"}

# 2026-12-16 用户拍板：默认种子沿用参考站 20 核心 + 4 扩展观察；池必须可编辑。
# 字段：代码 / 名称 / 跟踪指数 / 分组
_DEFAULT_ROWS = (
    ("510300", "沪深300ETF华泰柏瑞", "沪深300", "core"),
    ("510310", "沪深300ETF易方达", "沪深300", "core"),
    ("510050", "上证50ETF华夏", "上证50", "core"),
    ("510330", "沪深300ETF华夏", "沪深300", "core"),
    ("159919", "沪深300ETF嘉实", "沪深300", "core"),
    ("512100", "中证1000ETF南方", "中证1000", "core"),
    ("588080", "科创50ETF易方达", "科创50", "core"),
    ("159915", "创业板ETF易方达", "创业板指", "core"),
    ("510500", "中证500ETF南方", "中证500", "core"),
    ("159845", "中证1000ETF华夏", "中证1000", "core"),
    ("560010", "中证1000ETF广发", "中证1000", "core"),
    ("510180", "上证180ETF华安", "上证180", "core"),
    ("159629", "中证1000ETF富国", "中证1000", "core"),
    ("510230", "金融ETF国泰", "上证180金融", "core"),
    ("159922", "中证500ETF嘉实", "中证500", "core"),
    ("512500", "中证500ETF华夏", "中证500", "core"),
    ("515800", "中证800ETF汇添富", "中证800", "core"),
    ("159952", "创业板ETF广发", "创业板指", "core"),
    ("588050", "科创50ETF工银", "科创50", "core"),
    ("159901", "深证100ETF易方达", "深证100", "core"),
    ("588000", "科创50ETF华夏", "科创50", "extended"),
    ("512050", "A500ETF华夏", "中证A500", "extended"),
    ("159338", "中证A500ETF国泰", "中证A500", "extended"),
    ("159339", "A500ETF银华", "中证A500", "extended"),
)

DEFAULT_POOL = tuple(
    {"symbol": c, "name": n, "index": i, "group": g, "enabled": True}
    for c, n, i, g in _DEFAULT_ROWS
)

SIGNAL_BANDS = (
    (0, 19, "无动作", "idle"),
    (20, 39, "平静", "quiet"),
    (40, 59, "小幅异动", "mild"),
    (60, 79, "明显动向", "strong"),
    (80, 100, "强信号", "very_strong"),
)

# 资金走势分组（M2 ②）：默认 4 组，但分组构成必须用户可编辑/可增删，预留变更缺口。
TREND_GROUP_COLORS = ("chart_1", "chart_2", "chart_3", "chart_4")
TREND_GROUP_DASHES = ("solid", "dash", "dot", "dashdot", "dashdotdot")
DEFAULT_TREND_GROUPS = (
    {"key": "hs300", "name": "沪深300合计", "codes": ["510300", "510310", "510330", "159919"],
     "color_token": "chart_1", "dash": "solid"},
    {"key": "zz500", "name": "中证500合计", "codes": ["510500", "159922", "512500"],
     "color_token": "chart_2", "dash": "dash"},
    {"key": "cyb", "name": "创业板指", "codes": ["159915"],
     "color_token": "chart_3", "dash": "dot"},
    {"key": "kc50", "name": "科创50", "codes": ["588080", "588050"],
     "color_token": "chart_4", "dash": "dashdot"},
)


def default_trend_groups() -> list[dict]:
    return [{**g, "codes": list(g["codes"])} for g in DEFAULT_TREND_GROUPS]


def normalize_trend_groups(entries) -> list[dict]:
    """清洗资金走势分组配置：保留顺序、过滤非法代码、补齐颜色/线型；允许空列表。"""
    if isinstance(entries, dict):
        entries = entries.get("groups")
    if not isinstance(entries, list):
        return default_trend_groups()
    out: list[dict] = []
    seen: set[str] = set()
    for idx, raw in enumerate(entries):
        if not isinstance(raw, dict):
            continue
        codes: list[str] = []
        for c in raw.get("codes") or []:
            sym = str(c or "").strip()
            if is_fund_symbol(sym) and sym not in codes:
                codes.append(sym)
        key = str(raw.get("key") or f"group_{idx + 1}").strip() or f"group_{idx + 1}"
        while key in seen:
            key = f"{key}_{idx + 1}"
        seen.add(key)
        name = str(raw.get("name") or f"分组 {idx + 1}").strip() or f"分组 {idx + 1}"
        color_token = str(raw.get("color_token") or "").strip()
        if color_token not in TREND_GROUP_COLORS:
            color_token = TREND_GROUP_COLORS[idx % len(TREND_GROUP_COLORS)]
        dash = str(raw.get("dash") or "").strip().lower()
        if dash not in TREND_GROUP_DASHES:
            dash = TREND_GROUP_DASHES[idx % len(TREND_GROUP_DASHES)]
        out.append({
            "key": key,
            "name": name,
            "codes": codes,
            "color_token": color_token,
            "dash": dash,
        })
    return out


def is_fund_symbol(symbol: str) -> bool:
    s = str(symbol or "").strip()
    return len(s) == 6 and s.isdigit() and s[0] in "156"


def default_pool() -> list[dict]:
    return [dict(x) for x in DEFAULT_POOL]


def normalize_pool(entries) -> list[dict]:
    """清洗池配置：只留 6 位场内基金代码；去重；分组/启用字段回落。"""
    out: list[dict] = []
    seen: set[str] = set()
    for raw in entries or []:
        if isinstance(raw, dict):
            sym = str(raw.get("symbol") or "").strip()
            name = str(raw.get("name") or "").strip()
            index = str(raw.get("index") or "").strip()
            group = str(raw.get("group") or "user").strip()
            enabled = bool(raw.get("enabled", True))
        else:
            continue
        if not is_fund_symbol(sym) or sym in seen:
            continue
        seen.add(sym)
        if group not in POOL_GROUPS:
            group = "user"
        out.append({
            "symbol": sym,
            "name": name or sym,
            "index": index or "—",
            "group": group,
            "enabled": enabled,
        })
    return out


@dataclass(frozen=True)
class EtfShareProviderSpec:
    name: str
    exchange: str
    datasets: tuple
    note: str = ""


@runtime_checkable
class EtfShareProvider(Protocol):
    """份额 provider 协议（P0 声明；实现可在后续按需拆分/替换）。"""

    name: str
    datasets: tuple

    def fetch_shares(self, codes, start_date: str, end_date: str) -> dict: ...


SHARE_PROVIDERS = (
    EtfShareProviderSpec("sse_official", "SSE", ("etf_share_daily",),
                         "上交所官方份额（按日期查询）"),
    EtfShareProviderSpec("szse_official", "SZSE", ("etf_share_daily",),
                         "深交所官方份额（90 天分块）"),
)
