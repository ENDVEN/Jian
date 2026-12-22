"""宽基 ETF 份额专题 · 外部数据源适配器（★2.30 / ETF-FLOW-TOPIC P1）。

实测来源（2026-12-16）：
  · 上交所官方份额（按日期）  query.sse.com.cn commonQuery.do
  · 深交所官方份额（按区间）  www.szse.cn/api/report/ShowReport CATALOGID=scsj_fund_jjgm
  · 东财历史净值              api.fund.eastmoney.com/f10/lsjz（每页 20 行）
  · 东财历史资金流（明线代理） push2his.eastmoney.com fflow/daykline（近约 120 交易日，超大单+大单）
  · 腾讯行情快照              外盘/内盘 + 最新价 + 成交额/涨跌（仅最新交易日；可落本地历史）
  · 新浪 ETF 日线             复用现有 AkShareFeed.fetch_etf_daily_adjusted

数据源缺口与替代口径登记（后续接入必读）：docs/plans/active/ETF-FLOW-TOPIC.md §24
（历史外盘−内盘无公开源；当前用本地快照归档 + 东财主力资金代理 + 日线量价兜底）。

纯解析函数独立导出，便于单测；不依赖 Qt。
"""
from __future__ import annotations

import io
import logging
import re
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import pandas as pd
import requests

logger = logging.getLogger(__name__)

__all__ = [
    "EtfFlowCancelled", "parse_sse_payload", "parse_szse_frame",
    "parse_nav_payload", "parse_tencent_quotes", "parse_eastmoney_fflow",
    "fetch_sse_shares", "fetch_szse_shares", "fetch_etf_nav",
    "fetch_tencent_quotes", "fetch_eastmoney_fflow",
    "fetch_etf_daily_adjusted",
]

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
_SSE_URL = "https://query.sse.com.cn/commonQuery.do"
_SZSE_URL = "https://www.szse.cn/api/report/ShowReport"
_NAV_URL = "https://api.fund.eastmoney.com/f10/lsjz"
_TENCENT_URL = "https://qt.gtimg.cn/q="
_EM_FFLOW_URL = "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get"


class EtfFlowCancelled(Exception):
    """刷新被用户取消（只在步骤之间检查，不硬杀线程）。"""


def _check_cancel(cancel_cb) -> None:
    if callable(cancel_cb) and cancel_cb():
        raise EtfFlowCancelled("已取消刷新")


def _session() -> requests.Session:
    # 实测本机系统代理会让东财 push2 失败；这些公开源直连稳定，显式绕过代理。
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"User-Agent": _UA})
    return s


def _to_date_str(v) -> str:
    if v is None:
        return ""
    try:
        if hasattr(v, "strftime"):
            return v.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        pass
    s = str(v).strip()
    if re.match(r"^\d{8}$", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s[:10]


def _to_float(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:  # NaN
        return None
    return x


# ---------------- 纯解析 ----------------
def parse_sse_payload(payload, codes) -> dict[str, float]:
    want = {str(c) for c in codes}
    out: dict[str, float] = {}
    try:
        rows = payload.get("result") or []
    except Exception:  # noqa: BLE001
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("SEC_CODE") or "").strip()
        if code not in want:
            continue
        vol = _to_float(row.get("TOT_VOL"))
        if vol is not None:
            out[code] = vol * 10000.0  # 上交所原始单位为万份
    return out


def parse_szse_frame(df, codes) -> dict[str, float]:
    want = {str(c) for c in codes}
    out: dict[str, float] = {}
    if df is None or getattr(df, "empty", True):
        return out
    cols = {str(c): c for c in df.columns}
    code_col = cols.get("基金代码")
    share_col = cols.get("基金规模(份)") or cols.get("基金份额")
    if code_col is None or share_col is None:
        return out
    for _, row in df.iterrows():
        code = str(row.get(code_col) or "").strip()
        if code in want:
            val = _to_float(row.get(share_col))
            if val is not None:
                out[code] = val
    return out


def parse_nav_payload(payload) -> dict[str, float]:
    out: dict[str, float] = {}
    try:
        rows = (payload.get("Data") or {}).get("LSJZList") or []
    except Exception:  # noqa: BLE001
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        d = _to_date_str(row.get("FSRQ"))
        nav = _to_float(row.get("DWJZ"))
        if d and nav is not None and nav > 0:
            out[d] = nav
    return out


def parse_tencent_quotes(text: str) -> dict[str, dict]:
    """解析 `qt.gtimg.cn/q=` 返回。

    字段：3=现价、4=昨收、5=今开、6=成交量(手)、7/8=外盘/内盘(手)、
    33/34=最高/最低、35=现价/成交量/成交额(元)、37=成交额(万元)。
    仅解析实际存在且合理的字段；缺失字段保持 None，不造数。
    """
    out: dict[str, dict] = {}
    for line in str(text or "").split(";"):
        if "=" not in line:
            continue
        raw = line.split("=", 1)[1].strip().strip('"')
        f = raw.split("~")
        if len(f) < 10:
            continue
        code = str(f[2]).strip()
        if not re.match(r"^\d{6}$", code):
            continue
        price = _to_float(f[3])
        outer = _to_float(f[7])
        inner = _to_float(f[8])
        if price is None or outer is None or inner is None or price <= 0:
            continue
        ts = ""
        for cell in f[9:45]:
            if re.match(r"^\d{14}$", str(cell).strip()):
                ts = str(cell).strip()
                break
        trade_date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 else ""
        prev_close = _to_float(f[4])
        open_price = _to_float(f[5])
        volume = _to_float(f[6])
        pct = None
        if prev_close and prev_close > 0:
            pct = round((price / prev_close - 1.0) * 100.0, 4)
        high = _to_float(f[33]) if len(f) > 34 else None
        low = _to_float(f[34]) if len(f) > 35 else None
        amount = None
        if len(f) > 35 and "/" in str(f[35]):
            parts = str(f[35]).split("/")
            if len(parts) >= 3:
                cand = _to_float(parts[2])
                if cand is not None and cand > 0:
                    amount = cand
        if amount is None and len(f) > 37:
            wan = _to_float(f[37])
            if wan is not None and wan > 0:
                amount = wan * 1e4
        amplitude_pct = None
        if high is not None and low is not None and high >= low and prev_close and prev_close > 0:
            amplitude_pct = round((high - low) / prev_close * 100.0, 4)
        out[code] = {
            "name": str(f[1] or code),
            "price": price,
            "outer": outer,
            "inner": inner,
            "active_net_buy_yi": round((outer - inner) * 100.0 * price / 1e8, 4),
            "ts": ts,
            "trade_date": trade_date,
            "prev_close": prev_close,
            "open": open_price,
            "volume": volume,
            "pct": pct,
            "high": high,
            "low": low,
            "amplitude_pct": amplitude_pct,
            "amount": amount,
            "amount_yi": (round(amount / 1e8, 6) if amount is not None else None),
        }
    return out


# ---------------- 抓取 ----------------
def fetch_sse_shares(dates, codes, progress_cb=None, cancel_cb=None):
    """按交易日抓上交所份额；返回 ({date: {code: shares}}, errors)。"""
    want = [str(c) for c in codes if str(c).startswith(("5", "6"))]
    data: dict[str, dict[str, float]] = {}
    errors: list[str] = []
    if not want:
        return data, errors
    s = _session()
    dates = [_to_date_str(d) for d in (dates or []) if _to_date_str(d)]
    for i, d in enumerate(dates):
        _check_cancel(cancel_cb)
        if progress_cb:
            progress_cb(i + 1, len(dates), f"上交所份额 {d}")
        params = {
            "isPagination": "true", "pageHelp.pageSize": "10000",
            "pageHelp.pageNo": "1", "pageHelp.beginPage": "1",
            "pageHelp.cacheSize": "1", "pageHelp.endPage": "1",
            "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
            "STAT_DATE": d,
        }
        ok = False
        last_err = ""
        for _attempt in range(3):
            try:
                r = s.get(_SSE_URL, params=params, timeout=15,
                          headers={"Referer": "https://www.sse.com.cn/"})
                r.raise_for_status()
                parsed = parse_sse_payload(r.json(), want)
                if parsed:
                    data[d] = parsed
                ok = True
                break
            except Exception as e:  # noqa: BLE001
                last_err = f"{type(e).__name__}: {str(e)[:80]}"
                time.sleep(0.3)
        if not ok:
            errors.append(f"SSE {d}: {last_err}")
    return data, errors


def fetch_szse_shares(start_date: str, end_date: str, codes,
                      progress_cb=None, cancel_cb=None):
    """深交所官方份额按 90 天分块；返回 ({date: {code: shares}}, errors)。"""
    want = [str(c) for c in codes if not str(c).startswith(("5", "6"))]
    data: dict[str, dict[str, float]] = {}
    errors: list[str] = []
    if not want:
        return data, errors
    try:
        start = datetime.strptime(_to_date_str(start_date), "%Y-%m-%d").date()
        end = datetime.strptime(_to_date_str(end_date), "%Y-%m-%d").date()
    except ValueError:
        return data, ["SZSE: 日期格式错误"]
    if end < start:
        return data, []
    s = _session()
    chunks = []
    cur = start
    while cur <= end:
        ce = min(end, cur + timedelta(days=89))
        chunks.append((cur, ce))
        cur = ce + timedelta(days=1)
    for i, (a, b) in enumerate(chunks):
        _check_cancel(cancel_cb)
        if progress_cb:
            progress_cb(i + 1, len(chunks), f"深交所份额 {a}~{b}")
        params = {
            "CATALOGID": "scsj_fund_jjgm", "SHOWTYPE": "xlsx",
            "TABKEY": "tab1", "jjlb": "ETF", "random": "0.123456",
            "txtStart": a.strftime("%Y-%m-%d"), "txtEnd": b.strftime("%Y-%m-%d"),
        }
        last_err = ""
        ok = False
        for _attempt in range(3):
            try:
                r = s.get(_SZSE_URL, params=params, timeout=30,
                          headers={"Referer": "https://www.szse.cn/"})
                r.raise_for_status()
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    df = pd.read_excel(io.BytesIO(r.content), dtype={"基金代码": str})
                if len(df) > 1 and str(df.iloc[0, 0])[:2] == "20":
                    date_col = df.columns[0]
                    dates = df[date_col].map(_to_date_str)
                    for d, grp in df.groupby(dates):
                        if d:
                            parsed = parse_szse_frame(grp, want)
                            if parsed:
                                data.setdefault(str(d), {}).update(parsed)
                ok = True
                break
            except Exception as e:  # noqa: BLE001
                last_err = f"{type(e).__name__}: {str(e)[:80]}"
                time.sleep(0.3)
        if not ok:
            errors.append(f"SZSE {a}~{b}: {last_err}")
    return data, errors


def _fetch_nav_one(code: str, start_date: str, end_date: str,
                   cancel_cb=None) -> tuple[dict, str]:
    s = _session()
    h = {"Referer": f"https://fundf10.eastmoney.com/jjjz_{code}.html"}
    out: dict[str, float] = {}
    # 长区间历史回补按块调用；单块 <=180 天约 7 页。上限给足，防旧 40 页（约3年）截断。
    for page in range(1, 120):
        _check_cancel(cancel_cb)
        try:
            r = s.get(_NAV_URL, params={
                "fundCode": code, "pageIndex": str(page), "pageSize": "20",
                "startDate": start_date, "endDate": end_date,
                "_": int(time.time() * 1000),
            }, headers=h, timeout=15)
            r.raise_for_status()
            j = r.json()
        except Exception as e:  # noqa: BLE001
            return out, f"NAV {code} p{page}: {type(e).__name__}: {str(e)[:60]}"
        rows = (j.get("Data") or {}).get("LSJZList") or []
        out.update(parse_nav_payload(j))
        if len(rows) < 20:
            break
    return out, ""


def fetch_etf_nav(codes, start_date: str, end_date: str,
                  progress_cb=None, cancel_cb=None):
    """并发抓东财历史净值；返回 ({code: {date: nav}}, errors)。"""
    codes = [str(c) for c in codes if str(c).strip()]
    data: dict[str, dict[str, float]] = {}
    errors: list[str] = []
    if not codes:
        return data, errors
    _check_cancel(cancel_cb)
    start = _to_date_str(start_date)
    end = _to_date_str(end_date)
    done = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(_fetch_nav_one, c, start, end, cancel_cb): c for c in codes}
        for fut in as_completed(futs):
            if cancel_cb and cancel_cb():
                for f in futs:
                    f.cancel()
                raise EtfFlowCancelled("已取消历史净值")
            c = futs[fut]
            try:
                vals, err = fut.result()
            except EtfFlowCancelled:
                for f in futs:
                    f.cancel()
                raise
            except Exception as e:  # noqa: BLE001
                vals, err = {}, f"NAV {c}: {type(e).__name__}: {str(e)[:60]}"
            if vals:
                data[c] = vals
            if err:
                errors.append(err)
            done += 1
            if progress_cb:
                progress_cb(done, len(codes), f"历史净值 {c}")
    return data, errors


def fetch_tencent_quotes(codes) -> dict[str, dict]:
    """腾讯行情快照（外盘/内盘/最新价/成交额/涨跌）；仅最新交易日。"""
    want = [str(c) for c in codes if re.match(r"^\d{6}$", str(c))]
    if not want:
        return {}
    q = ",".join(("sh" if c[0] in "56" else "sz") + c for c in want)
    s = _session()
    r = s.get(_TENCENT_URL + q, headers={"Referer": "https://finance.qq.com/"}, timeout=15)
    r.raise_for_status()
    return parse_tencent_quotes(r.text)


def parse_eastmoney_fflow(payload) -> dict[str, dict]:
    """解析东财 `fflow/daykline/get` 日线资金流。

    klines 列（fields2=f51..f65）：日期、主力净额、小单净额、中单净额、大单净额、
    超大单净额、主力占比、小单占比、中单占比、大单占比、超大单占比、收盘价、涨跌幅。
    金额统一换算为亿元（保留 4 位），占比保留百分数数值；无效行忽略，不造数。
    """
    out: dict[str, dict] = {}
    if not isinstance(payload, dict):
        return out
    data = payload.get("data")
    if not isinstance(data, dict):
        return out
    klines = data.get("klines")
    if not isinstance(klines, list):
        return out

    def _yi(v):
        x = _to_float(v)
        return round(x / 1e8, 4) if x is not None else None

    for raw in klines:
        parts = str(raw or "").split(",")
        if len(parts) < 13:
            continue
        d = _to_date_str(parts[0])
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            continue
        if _to_float(parts[1]) is None:
            continue
        out[d] = {
            "date": d,
            "main_net_yi": _yi(parts[1]),
            "small_net_yi": _yi(parts[2]),
            "medium_net_yi": _yi(parts[3]),
            "large_net_yi": _yi(parts[4]),
            "super_large_net_yi": _yi(parts[5]),
            "main_ratio": _to_float(parts[6]),
            "small_ratio": _to_float(parts[7]),
            "medium_ratio": _to_float(parts[8]),
            "large_ratio": _to_float(parts[9]),
            "super_large_ratio": _to_float(parts[10]),
            "close": _to_float(parts[11]),
            "pct": _to_float(parts[12]),
        }
    return out


def _fetch_em_fflow_one(code: str, cancel_cb=None) -> tuple[dict, str]:
    _check_cancel(cancel_cb)
    secid = ("1." if code[0] in "56" else "0.") + code
    params = {
        "lmt": "0", "klt": "101", "secid": secid,
        "fields1": "f1,f2,f3,f7",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
    }
    last_err = ""
    for _attempt in range(2):
        _check_cancel(cancel_cb)
        try:
            s = _session()
            r = s.get(_EM_FFLOW_URL, params=params, timeout=15,
                      headers={"Referer": "https://quote.eastmoney.com/"})
            r.raise_for_status()
            rows = parse_eastmoney_fflow(r.json())
            if not rows:
                last_err = "空数据"
                continue
            return rows, ""
        except EtfFlowCancelled:
            raise
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {str(e)[:80]}"
            time.sleep(0.2)
    return {}, f"EM flow {code}: {last_err}"


def fetch_eastmoney_fflow(codes, progress_cb=None, cancel_cb=None):
    """并发抓东财历史资金流（近约 120 交易日）；返回 ({code: {date: rec}}, errors)。"""
    want = [str(c) for c in codes if re.match(r"^\d{6}$", str(c))]
    data: dict[str, dict[str, dict]] = {}
    errors: list[str] = []
    if not want:
        return data, errors
    _check_cancel(cancel_cb)
    done = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(_fetch_em_fflow_one, c, cancel_cb): c for c in want}
        for fut in as_completed(futs):
            if cancel_cb and cancel_cb():
                for f in futs:
                    f.cancel()
                raise EtfFlowCancelled("已取消历史资金流")
            c = futs[fut]
            try:
                rows, err = fut.result()
            except EtfFlowCancelled:
                for f in futs:
                    f.cancel()
                raise
            except Exception as e:  # noqa: BLE001
                rows, err = {}, f"EM flow {c}: {type(e).__name__}: {str(e)[:60]}"
            if rows:
                data[c] = rows
            if err:
                errors.append(err)
            done += 1
            if progress_cb:
                progress_cb(done, len(want), f"历史资金流 {c}")
    return data, errors


def fetch_etf_daily_adjusted(symbol: str) -> pd.DataFrame:
    """复用现有新浪 ETF 日线 + 本地等比前复权（懒导入 AkShare）。"""
    from data.akshare_feed import AkShareFeed  # noqa: PLC0415 —— 启动不加载 AkShare
    return AkShareFeed.fetch_etf_daily_adjusted(str(symbol))
