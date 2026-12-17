# data/etf_benchmarks.py
"""场内 ETF/LOF → 跟踪指数基准映射（★2.42 / ETF-LOF P2）。

【口径】
  · **人工核对表**（不靠名称猜、不联网）：只收录能明确确认跟踪指数的常见场内基金；
  · 目标指数一律使用 `data.akshare_feed.INDEX_PRESETS` 的带市场前缀代码
    （`sh000300` / `sz399006` …），保证回测指数门控与组合基准下拉可直接复用；
  · **未收录 ⇒ 返回 None**（绝不猜/不乱配），UI 保持用户手选或默认基准；
  · 新增条目须人工核对后追加，并在 `tests/unit/test_etf_benchmarks.py` 的合法性
    断言（指数存在、代码/名称一致）下过测试。
"""
from __future__ import annotations

from data.asset_codes import normalize_code

__all__ = [
    "ETF_TRACKING_INDICES", "tracking_index_for", "benchmark_for",
    "common_tracking_index",
]

# 6 位基金代码 -> (带市场前缀的跟踪指数代码, 指数中文名)
ETF_TRACKING_INDICES: dict[str, tuple[str, str]] = {
    # —— 大盘宽基 ——
    "510050": ("sh000016", "上证50"),
    "510300": ("sh000300", "沪深300"),
    "510310": ("sh000300", "沪深300"),
    "510330": ("sh000300", "沪深300"),
    "159919": ("sh000300", "沪深300"),
    "510500": ("sh000905", "中证500"),
    "510510": ("sh000905", "中证500"),
    "159922": ("sh000905", "中证500"),
    "512100": ("sh000852", "中证1000"),
    "159845": ("sh000852", "中证1000"),
    "510180": ("sh000010", "上证180"),
    # —— 红利 / 深市 / 创业 / 科创 ——
    "510880": ("sh000015", "上证红利"),
    "515080": ("sh000922", "中证红利"),
    "515180": ("sh000922", "中证红利"),
    "159901": ("sz399330", "深证100"),
    "159915": ("sz399006", "创业板指"),
    "159949": ("sz399673", "创业板50"),
    "588000": ("sh000688", "科创50"),
    "588080": ("sh000688", "科创50"),
    # —— 行业 / 主题（仅收录跟踪指数在 INDEX_PRESETS 内且可确认的）——
    "512690": ("sz399987", "中证酒"),
    "161725": ("sz399997", "中证白酒"),      # 招商中证白酒指数(LOF)
    "512800": ("sz399986", "中证银行"),
    "512880": ("sz399975", "证券公司"),
    "512170": ("sz399989", "中证医疗"),
    "512660": ("sz399998", "中证军工"),
}


def tracking_index_for(symbol: str) -> dict | None:
    """场内基金代码 → `{"symbol": "sh000300", "code": "000300", "name": "沪深300"}`。

    支持 `510300` / `sh510300` / `sz159915` 写法；未收录/非基金 ⇒ None。
    """
    code = normalize_code(symbol)
    if not code:
        return None
    hit = ETF_TRACKING_INDICES.get(code)
    if not hit:
        return None
    idx_symbol, idx_name = hit
    return {"symbol": idx_symbol, "code": idx_symbol[2:], "name": idx_name}


def benchmark_for(symbol: str) -> dict | None:
    """场内基金代码 → 组合基准字典（`{"kind": "index", "code": ..., "name": ...}`）。"""
    hit = tracking_index_for(symbol)
    if hit is None:
        return None
    return {"kind": "index", "code": hit["code"], "name": hit["name"]}


def common_tracking_index(symbols) -> dict | None:
    """一组成分代码 → 唯一且共识的 ETF 跟踪指数；多只不同/无映射 ⇒ None（不猜）。"""
    seen: dict[str, dict] = {}
    for raw in symbols or ():
        hit = tracking_index_for(str(raw or "").strip())
        if hit is not None:
            seen[hit["code"]] = hit
    if len(seen) != 1:
        return None
    return next(iter(seen.values()))
