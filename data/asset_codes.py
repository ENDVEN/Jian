# data/asset_codes.py
"""资产代码分类（★2.12 / ETF-LOF P1-1）。

只做**纯字符串判断**，不联网、不读写盘、不依赖 Qt。
`daily_zone_for()` 与后续 `akshare_feed.is_fund_code()` 共用这一处，
避免"基金前缀表"在两处各写一遍后漂移。
"""
from __future__ import annotations

__all__ = ["FUND_CODE_PREFIXES", "is_fund_code", "normalize_code"]


# 场内 ETF / LOF / 封闭式基金 / REITs 的 6 位代码前缀。
# A 股股票代码段：60/68（沪）、00/30（深）、43/83/87/88/92（北）；
# 下列前缀与股票段不重叠，因此可先按代码段做**保守**识别。
# ★2.42：补 53/55 —— 新浪 ETF 名册实测含 530xxx（上证180/580/50 等）与
#   551xxx（科创债 ETF）共 26 只；旧表白名单漏掉这两段 ⇒ 它们被当成「无数据」
#   永远下不下来（且不报错），已在 2026-12-17 实测 `fund_etf_hist_sina` 可取数。
FUND_CODE_PREFIXES = ("15", "16", "18", "50", "51", "52", "53", "55", "56", "58")


def normalize_code(symbol: str) -> str | None:
    """`sh510300` / `510300` → `510300`；不是 6 位数字 ⇒ None。"""
    code = str(symbol or "").strip().lower()
    if code[:2] in ("sh", "sz", "bj"):
        code = code[2:]
    return code if len(code) == 6 and code.isdigit() else None


def is_fund_code(symbol: str) -> bool:
    """6 位场内基金代码 ⇒ True；支持 `sh510300` / `sz159915` 前缀写法。"""
    code = normalize_code(symbol)
    return bool(code and code.startswith(FUND_CODE_PREFIXES))
