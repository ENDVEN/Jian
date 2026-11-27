# data/futures.py
"""国内期货代码与动态名册的**纯函数**（★2.15 / DATA-PLATFORM P4-4）。

期货品种会随交易所上市而增加（如 2026-11 的氢氧化锂 `LI0` / `LI2706`），
因此这里不维护任何品种白名单：

- 代码规则只判断 `<字母根><0|3~4位月份>`；
- 主连/合约名册由新浪当前主连表与东财合约表动态生成；
- 新增品种只要能出现在源里，就会自动进入名册并可下载。
"""
from __future__ import annotations

import re

import pandas as pd

__all__ = [
    "EM_EXCHANGE_MAP", "normalize_future_symbol", "parse_future_symbol",
    "is_future_code", "normalize_main_roster", "normalize_contract_roster",
    "combine_futures_rosters",
]

# 字母根 1~2 位；后缀为空=品种，0=主力连续，3/4 位=具体合约。
# 刻意不接受 1/2/5/6 位数字：sh600000 / sh510300 这类股票写法不能误判成期货；
# 也不接受 3 位字母，避免把 "ETF" 这类搜索词误当品种根。
_FUTURE_RE = re.compile(r"^([A-Z]{1,2})(0|[0-9]{3,4})?$")

# 东财 `futures_hist_table_em` 的市场简称 → 内部交易所码。
# 这里登记的是**交易所**（数量固定且远少于品种），不是品种白名单。
EM_EXCHANGE_MAP = {
    "上期所": "shfe", "上海期货交易所": "shfe",
    "大商所": "dce", "大连商品交易所": "dce",
    "郑商所": "czce", "郑州商品交易所": "czce",
    "中金所": "cffex", "中国金融期货交易所": "cffex",
    "广期所": "gfex", "广州期货交易所": "gfex",
    "能源中心": "ine", "上海国际能源交易中心": "ine",
}


def parse_future_symbol(symbol: str) -> dict | None:
    """解析期货代码；股票/ETF/指数代码一律返回 None。

    返回 `{symbol, root, kind, main}`：
      - `RB`     → kind=root，symbol=RB，main=RB0；
      - `RB0`    → kind=main，symbol=RB0；
      - `RB2605` → kind=contract，symbol=RB2605（保留具体月份，不加 0）。
    """
    code = str(symbol or "").strip().upper()
    match = _FUTURE_RE.match(code)
    if match is None:
        return None
    root = match.group(1)
    suffix = match.group(2) or ""
    if suffix == "":
        kind = "root"
    elif suffix == "0":
        kind = "main"
    else:
        kind = "contract"
    return {"symbol": code, "root": root, "kind": kind, "main": f"{root}0"}


def normalize_future_symbol(symbol: str, prefer_main: bool = True) -> str | None:
    """规范期货代码；品种根默认补成主连（`RB` → `RB0`）。"""
    parsed = parse_future_symbol(symbol)
    if parsed is None:
        return None
    if prefer_main and parsed["kind"] == "root":
        return parsed["main"]
    return parsed["symbol"]


def is_future_code(symbol: str) -> bool:
    """是否期货主连/具体合约（支持品种根写法）。"""
    return parse_future_symbol(symbol) is not None


def _empty_roster() -> pd.DataFrame:
    return pd.DataFrame(columns=["symbol", "name", "root", "exchange", "kind"])


def _clean_name(value) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def normalize_main_roster(df: pd.DataFrame) -> pd.DataFrame:
    """新浪当前主连清单 → 标准名册；源里出现什么品种就收什么，不做白名单。"""
    if df is None or df.empty or "symbol" not in df.columns:
        return _empty_roster()
    rows = []
    for row in df.itertuples(index=False):
        parsed = parse_future_symbol(getattr(row, "symbol", ""))
        if parsed is None or parsed["kind"] != "main":
            continue
        rows.append({
            "symbol": parsed["symbol"],
            "name": _clean_name(getattr(row, "name", "")),
            "root": parsed["root"],
            "exchange": _clean_name(getattr(row, "exchange", "")).lower(),
            "kind": "main",
        })
    if not rows:
        return _empty_roster()
    return (pd.DataFrame(rows).drop_duplicates("symbol", keep="last")
            .sort_values("symbol").reset_index(drop=True))


def normalize_contract_roster(df: pd.DataFrame) -> pd.DataFrame:
    """东财当前合约表 → 标准名册；只收具体月份合约，主连/次主连别名不收。"""
    if df is None or df.empty:
        return _empty_roster()
    cols = set(df.columns)
    if not {"市场简称", "合约中文代码", "合约代码"}.issubset(cols):
        return _empty_roster()
    rows = []
    for row in df.itertuples(index=False):
        parsed = parse_future_symbol(getattr(row, "合约代码", ""))
        if parsed is None or parsed["kind"] != "contract":
            continue
        market = _clean_name(getattr(row, "市场简称", ""))
        rows.append({
            "symbol": parsed["symbol"],
            "name": _clean_name(getattr(row, "合约中文代码", "")),
            "root": parsed["root"],
            "exchange": EM_EXCHANGE_MAP.get(market, market),
            "kind": "contract",
        })
    if not rows:
        return _empty_roster()
    return (pd.DataFrame(rows).drop_duplicates("symbol", keep="last")
            .sort_values("symbol").reset_index(drop=True))


def combine_futures_rosters(main: pd.DataFrame, contracts: pd.DataFrame) -> pd.DataFrame:
    """主连在前、合约在后；同一 symbol 只留第一条（主连优先）。"""
    frames = [df for df in (main, contracts)
              if df is not None and not df.empty]
    if not frames:
        return _empty_roster()
    out = pd.concat(frames, ignore_index=True)
    return out.drop_duplicates("symbol", keep="first").reset_index(drop=True)
