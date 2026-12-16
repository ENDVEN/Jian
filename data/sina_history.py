"""新浪 A 股日线原始接口（容错直取）—— 下载可靠性修复。

【为什么需要它】
`akshare.stock_zh_a_daily` 固定拉 3 个新浪接口：`klc_kl.js`（OHLCV+成交额）、
`amount.js`（流通股本）、`qfq.js`（前复权因子）。其中 `amount.js` 对停牌 / 退市 /
部分特殊标的会返回 `(null)`；akshare 用 `demjson.decode` 解析空串直接抛
`No value to decode` —— 把“源端没有这份可选数据”误报成网络错误：
  · 上层按“真报错”重试 4 次（白等退避）；
  · 计入连续失败熔断，全市场下载到退市股密集段必被熔断中断（用户实测 ~1/3 处）。
实际上 `klc_kl.js` 里 OHLCV 与成交额是全的；股本/换手只是可选列
（`data/lake_schema.py` 里登记为 optional），拿不到就留空（不填 0），不该整只失败。

【口径】与 akshare 的 `stock_zh_a_daily` 保持同一套接口与公式：
  · 前复权：`价格 / qfq_factor`（因子按 ffill），OHLC 四舍五入 2 位，再按日期区间切片；
  · 不复权：按日期区间切片、去掉 OHLC 四舍五入 2 位；
  · 股本/换手：`outstanding_share = amount × 10000`、`turnover = volume / outstanding_share`
    （`amount.js` 拿不到时这两列缺省，不补 0）；
  · 网络请求失败**上抛**（交调用方决定降级/重试）；源端正常返回空 ⇒ 返回空表。
纯解析函数独立导出（`parse_*`），可离线单测；不依赖 Qt。
"""
from __future__ import annotations

import json
import logging

import pandas as pd
import requests

logger = logging.getLogger(__name__)

__all__ = [
    "fetch_daily", "parse_hist_js", "parse_amount_js", "parse_qfq_js",
    "HIST_URL", "AMOUNT_URL", "QFQ_URL",
]

HIST_URL = "https://finance.sina.com.cn/realstock/company/{}/hisdata_klc2/klc_kl.js"
AMOUNT_URL = ("https://stock.finance.sina.com.cn/stock/api/jsonp.php/"
              "var%20KKE_ShareAmount_{}=/StockService.getAmountBySymbol?_=20&symbol={}")
QFQ_URL = "https://finance.sina.com.cn/realstock/company/{}/qfq.js"
_TIMEOUT = 15.0
_OHLC = ("open", "high", "low", "close")


def _json_between(text: str, open_ch: str, close_ch: str):
    """从 JS/JSONP 文本里截取 `open_ch ... close_ch` 并解析；不是合法 JSON ⇒ None。"""
    raw = str(text or "")
    i = raw.find(open_ch)
    j = raw.rfind(close_ch)
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(raw[i:j + 1])
    except (ValueError, TypeError):
        return None


def _ts(value) -> pd.Timestamp | None:
    """`YYYYMMDD` / `YYYY-MM-DD` → Timestamp；空/坏值 → None。"""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if len(text) == 8 and text.isdigit():
            return pd.Timestamp(f"{text[:4]}-{text[4:6]}-{text[6:]}")
        stamp = pd.Timestamp(text)
        return None if pd.isna(stamp) else stamp.normalize()
    except (ValueError, TypeError):
        return None


def _slice(df: pd.DataFrame, start_date=None, end_date=None) -> pd.DataFrame:
    """按显式日期区间过滤（两端都含）；比字符串切片对乱序索引更稳。"""
    if df is None or df.empty:
        return df
    start = _ts(start_date)
    end = _ts(end_date)
    out = df
    if start is not None:
        out = out[out.index >= start]
    if end is not None:
        out = out[out.index <= end]
    return out


def parse_hist_js(text: str, decoder=None) -> pd.DataFrame:
    """解析 `klc_kl.js` → 索引=DatetimeIndex，列=open/high/low/close/volume/amount。

    `decoder` 仅测试注入（默认走 py_mini_racer + akshare 的解码脚本）。
    源端返回空串 / 非史数据 ⇒ 空表（不抛）。
    """
    raw = str(text or "")
    if "=" not in raw:
        return pd.DataFrame()
    encoded = raw.split("=", 1)[1].split(";")[0].replace('"', "").strip()
    if not encoded:
        return pd.DataFrame()
    try:
        if decoder is not None:
            rows = decoder(encoded)
        else:
            from akshare.stock.stock_zh_a_sina import hk_js_decode  # noqa: PLC0415
            from py_mini_racer import MiniRacer  # noqa: PLC0415
            # 显式 with/close：不靠 GC 回收（每个 MiniRacer 会起一个 asyncio 事件循环线程）
            with MiniRacer() as js_code:
                js_code.eval(hk_js_decode)
                rows = js_code.call("d", encoded)
    except Exception as e:  # noqa: BLE001 —— 解不开按无数据处理（不把源端空响应当网络错）
        logger.debug("新浪史数据解码失败: %s: %s", type(e).__name__, e)
        return pd.DataFrame()
    if not isinstance(rows, list) or not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "date" not in df.columns:
        return pd.DataFrame()
    # 新浪返回的日期是带 UTC 标记的 ISO（如 2026-12-16T00:00:00.000Z）⇒ 先转 naive
    df.index = pd.to_datetime(df["date"], errors="coerce", utc=True).dt.tz_localize(None)
    df = df[df.index.notna()]
    if df.empty:
        return pd.DataFrame()
    df = df.drop(columns=["date"])
    for col in ("prevclose", "postVol", "postAmt"):
        if col in df.columns:
            df = df.drop(columns=[col])
    for col in ("open", "high", "low", "close", "volume", "amount"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def parse_amount_js(text: str) -> pd.DataFrame:
    """解析 `amount.js`（流通股本）→ 索引=DatetimeIndex，列 `outstanding_share`（份）。

    源端 `(null)` / 非数组 ⇒ 空表（这是可选列，缺了不是错误）。
    """
    arr = _json_between(text, "[", "]")
    if not isinstance(arr, list) or not arr:
        return pd.DataFrame()
    rows = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        d = _ts(item.get("date"))
        try:
            val = float(item.get("amount"))
        except (TypeError, ValueError):
            continue
        if d is None or val != val:
            continue
        rows.append({"date": d, "outstanding_share": val * 10000.0})
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=["date"], keep="last")
    df.index = df["date"]
    return df.drop(columns=["date"]).sort_index()


def parse_qfq_js(text: str) -> pd.DataFrame:
    """解析 `qfq.js` → 索引=DatetimeIndex，列 `qfq_factor`；坏/空 ⇒ 空表。"""
    obj = _json_between(text, "{", "}")
    rows = (obj or {}).get("data") if isinstance(obj, dict) else None
    if not isinstance(rows, list) or not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "d" not in df.columns or "f" not in df.columns:
        return pd.DataFrame()
    df = df.rename(columns={"d": "date", "f": "qfq_factor"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["qfq_factor"] = pd.to_numeric(df["qfq_factor"], errors="coerce")
    df = df.dropna(subset=["date", "qfq_factor"])
    if df.empty:
        return pd.DataFrame()
    df = df.drop_duplicates(subset=["date"], keep="last")
    df.index = df["date"]
    return df[["qfq_factor"]].sort_index()


def _get_text(url: str, timeout: float = _TIMEOUT) -> str:
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    return r.text


def fetch_daily(sina_symbol: str, start_date: str = None, end_date: str = None,
                adjust: str = "qfq", timeout: float = _TIMEOUT) -> pd.DataFrame:
    """直取新浪日线（容错版）。

    :param sina_symbol: 带市场前缀（sh600519 / sz000001 / bj920000）
    :param start_date/end_date: `YYYYMMDD`（区间两端都含）
    :param adjust: "qfq" 前复权 / "" 不复权
    :return: 标准列 DataFrame（含 date 列）；源端没有数据 → 空表；网络失败 → 抛异常。
    """
    sym = str(sina_symbol or "").strip().lower()
    if not sym:
        return pd.DataFrame()
    hist_text = _get_text(HIST_URL.format(sym), timeout=timeout)
    df = parse_hist_js(hist_text)
    if df.empty:
        return pd.DataFrame()
    if (start_date or end_date) and _slice(df, start_date, end_date).empty:
        # 史数据在区间内没有行（退市多年 / 区间早于上市等）⇒ 直接空表，
        # 不再白抓股本与前复权因子（省 2 个请求）
        return pd.DataFrame()

    # 可选列：流通股本/换手（amount.js 为 null 很常见 —— 缺列不补 0，不拖垮主数据）
    try:
        amt_text = _get_text(AMOUNT_URL.format(sym, sym), timeout=timeout)
        amt = parse_amount_js(amt_text)
        if not amt.empty:
            merged = pd.merge(df, amt, left_index=True, right_index=True, how="outer")
            merged.ffill(inplace=True)
            merged = merged.astype(float)
            if "volume" in merged.columns and "outstanding_share" in merged.columns:
                merged["turnover"] = merged["volume"] / merged["outstanding_share"]
            df = merged
    except Exception as e:  # noqa: BLE001 —— 可选数据拿不到就跳过（不影响 OHLCV）
        logger.debug("新浪股本接口不可用 [%s]: %s", sym, e)

    df = df.astype(float)
    if str(adjust or "") == "qfq":
        factor_text = _get_text(QFQ_URL.format(sym), timeout=timeout)
        factors = parse_qfq_js(factor_text)
        if factors.empty:
            # 合法 JSON 但 total=0/data=[] ⇒ 从未分红送配，前复权价 == 原价（不是错误）
            if isinstance(_json_between(factor_text, "{", "}"), dict):
                factors = pd.DataFrame({"qfq_factor": [1.0]},
                                       index=pd.DatetimeIndex(
                                           [pd.Timestamp("1900-01-01")], name="date"))
            else:
                raise ValueError(f"新浪前复权因子不可用 [{sym}]")
        out = pd.merge(df, factors, left_index=True, right_index=True, how="outer")
        out.ffill(inplace=True)
        out = out.astype(float)
        out.dropna(inplace=True)
        subset = [c for c in ("open", "high", "low", "close", "volume", "amount")
                  if c in out.columns]
        if subset:
            out.drop_duplicates(subset=subset, inplace=True)
        for col in _OHLC:
            if col in out.columns:
                out[col] = out[col] / out["qfq_factor"]
        out = out.drop(columns=["qfq_factor"])
        out = _slice(out, start_date, end_date)
        for col in _OHLC:
            if col in out.columns:
                out[col] = round(out[col], 2)
        out.dropna(inplace=True)
        out = out.sort_index().rename_axis("date").reset_index()
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
        return out.reset_index(drop=True)

    # 不复权
    out = _slice(df, start_date, end_date)
    subset = [c for c in ("open", "high", "low", "close", "volume", "amount")
              if c in out.columns]
    if subset:
        out = out.drop_duplicates(subset=subset)
    for col in _OHLC:
        if col in out.columns:
            out[col] = round(out[col], 2)
    out = out.dropna()
    out = out.drop_duplicates()
    out = out.sort_index().rename_axis("date").reset_index()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    return out.reset_index(drop=True)
