"""救市监测 · 两融账户统计外部数据源适配器（P0 验证，2026-12-19）。

实测来源（2026-12-19）：
  · 东方财富数据中心 · 融资融券账户统计 · 两融账户信息
    https://data.eastmoney.com/rzrq/zhtjday.html
    API: datacenter-web.eastmoney.com/api/data/v1/get
         reportName=RPTA_WEB_MARGIN_DAILYTRADE
  · 实测覆盖：2012-09-27 ~ 2026-12-17（3452 行；平均维持担保比例有效 3382 行；
    2014/2015 共 70 行该字段缺失，保持缺失、不填补）
  · 字段口径：`AVG_GUARANTEE_RATIO` 为东方财富披露的「平均维持担保比例」（%），
    是账户/投资者口径的平均值，**不能**用 `担保物总价值 ÷ 融资余额` 重算；
    金额类字段单位为亿元（以东财页面为准）。

【同花顺可选路径核对（2026-12-20）】遍历 `https://fuyao.aicubes.cn/docs` 全部 183 个
文档页，未发现两融账户统计 / 市场平均维持担保比例接口（只在新闻时间线里出现“两融”字样）；
暂以东财为唯一结构化源；后续若同花顺新增接口可在此模块加可选 provider（同源校验后再切换）。

纯解析/合并函数独立导出，便于单测；不依赖 Qt；失败不覆盖已有缓存；
刷新支持增量：已有缓存时只抓取覆盖到旧最新日期的页（通常 1 页 ~1.5s）再按日对齐合并。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import logging
import re
import time

import pandas as pd
import requests

logger = logging.getLogger(__name__)

__all__ = [
    "MARGIN_ZONE", "MARGIN_SYMBOL", "MARGIN_SOURCE", "MARGIN_API_URL",
    "MARGIN_REPORT_NAME", "MARGIN_COLUMNS", "MARGIN_SOURCE_INFO",
    "parse_margin_account_rows", "normalize_margin_frame",
    "merge_margin_frames", "fetch_margin_account",
    "load_margin_cache", "refresh_margin_cache",
]

MARGIN_ZONE = "margin_daily"
MARGIN_SYMBOL = "A_SHARE"
MARGIN_SOURCE = "eastmoney_margin_account"
MARGIN_API_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
MARGIN_REPORT_NAME = "RPTA_WEB_MARGIN_DAILYTRADE"
MARGIN_PAGE_SIZE = 500
MARGIN_MAX_PAGES = 40
MARGIN_SOURCE_INFO = {
    "provider": "东方财富数据中心 · 融资融券账户统计（两融账户信息）",
    "url": "https://data.eastmoney.com/rzrq/zhtjday.html",
    "api": MARGIN_API_URL,
    "report": MARGIN_REPORT_NAME,
    "ratio_field": "AVG_GUARANTEE_RATIO（平均维持担保比例，%）",
    "units": "金额类字段：亿元；比例字段：%",
    "lag_note": "两融账户统计通常 T+1 更新，实际以数据源发布为准",
    "frequency": "交易日",
}

MARGIN_COLUMNS = [
    "date",
    "fin_balance",
    "loan_balance",
    "fin_buy_amt",
    "loan_sell_amt",
    "security_org_num",
    "operatedept_num",
    "personal_investor_num",
    "org_investor_num",
    "trading_investor_num",
    "marginliab_investor_num",
    "total_guarantee",
    "avg_guarantee_ratio",
    "source",
    "fetched_at",
]

_FIELD_MAP = {
    "STATISTICS_DATE": "date",
    "FIN_BALANCE": "fin_balance",
    "LOAN_BALANCE": "loan_balance",
    "FIN_BUY_AMT": "fin_buy_amt",
    "LOAN_SELL_AMT": "loan_sell_amt",
    "SECURITY_ORG_NUM": "security_org_num",
    "OPERATEDEPT_NUM": "operatedept_num",
    "PERSONAL_INVESTOR_NUM": "personal_investor_num",
    "ORG_INVESTOR_NUM": "org_investor_num",
    "INVESTOR_NUM": "trading_investor_num",
    "MARGINLIAB_INVESTOR_NUM": "marginliab_investor_num",
    "TOTAL_GUARANTEE": "total_guarantee",
    "AVG_GUARANTEE_RATIO": "avg_guarantee_ratio",
}

_NUMERIC_COLUMNS = [c for c in MARGIN_COLUMNS
                    if c not in ("date", "source", "fetched_at")]

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def _session() -> requests.Session:
    # 与 etf_flow_feed 一致：公开源直连稳定，避免本机系统代理干扰。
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
    if s.lower() in ("nan", "nat", "none", "null", ""):
        return ""
    s = s[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return ""
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        return ""
    return s


def _to_float(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:  # NaN
        return None
    return x


def _empty_margin_frame() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in MARGIN_COLUMNS})


def parse_margin_account_rows(rows, fetched_at: str = "") -> pd.DataFrame:
    """纯解析：东方财富原始行（存 dict 列表）→ 标准化英文列 + 单位/来源。"""
    if not rows:
        return _empty_margin_frame()
    out: list[dict] = []
    stamp = fetched_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        # 同时兼容中文列（akshare）与东财原始大写键
        rec: dict = {}
        for key, col in _FIELD_MAP.items():
            if key in raw:
                rec[col] = raw.get(key)
        cn_map = {
            "日期": "date", "融资余额": "fin_balance", "融券余额": "loan_balance",
            "融资买入额": "fin_buy_amt", "融券卖出额": "loan_sell_amt",
            "证券公司数量": "security_org_num", "营业部数量": "operatedept_num",
            "个人投资者数量": "personal_investor_num",
            "机构投资者数量": "org_investor_num",
            "参与交易的投资者数量": "trading_investor_num",
            "有融资融券负债的投资者数量": "marginliab_investor_num",
            "担保物总价值": "total_guarantee",
            "平均维持担保比例": "avg_guarantee_ratio",
        }
        for key, col in cn_map.items():
            if col not in rec and key in raw:
                rec[col] = raw.get(key)
        date = _to_date_str(rec.get("date"))
        if not date:
            continue
        item = {"date": date}
        for col in _NUMERIC_COLUMNS:
            item[col] = _to_float(rec.get(col))
        item["source"] = MARGIN_SOURCE
        item["fetched_at"] = stamp
        out.append(item)
    if not out:
        return _empty_margin_frame()
    return normalize_margin_frame(pd.DataFrame(out))


def normalize_margin_frame(df) -> pd.DataFrame:
    """规整列/类型/日期/排序/去重（保留缺失，不填 0）。"""
    if df is None or len(df) == 0:
        return _empty_margin_frame()
    out = pd.DataFrame(df).copy()
    rename = {
        "日期": "date", "融资余额": "fin_balance", "融券余额": "loan_balance",
        "融资买入额": "fin_buy_amt", "融券卖出额": "loan_sell_amt",
        "证券公司数量": "security_org_num", "营业部数量": "operatedept_num",
        "个人投资者数量": "personal_investor_num",
        "机构投资者数量": "org_investor_num",
        "参与交易的投资者数量": "trading_investor_num",
        "有融资融券负债的投资者数量": "marginliab_investor_num",
        "担保物总价值": "total_guarantee",
        "平均维持担保比例": "avg_guarantee_ratio",
    }
    out = out.rename(columns={k: v for k, v in rename.items() if k in out.columns})
    if "date" not in out.columns:
        raise ValueError("margin frame 缺少 date 列")
    out["date"] = out["date"].map(_to_date_str)
    out = out.loc[out["date"] != ""].copy()
    for col in MARGIN_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA
    out = out[MARGIN_COLUMNS]
    for col in _NUMERIC_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out["source"] = out["source"].fillna(MARGIN_SOURCE).astype(str)
    out["fetched_at"] = out["fetched_at"].fillna("").astype(str)
    out = out.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    return out


def merge_margin_frames(existing, fetched) -> pd.DataFrame:
    """合并旧缓存与新抓取：按日期去重，缺失字段沿用旧值，不丢历史。

    新行覆盖旧行同日非空字段；若新行某字段为空/NaN 而旧行有值，则保留旧值。
    """
    old = normalize_margin_frame(existing)
    new = normalize_margin_frame(fetched)
    if len(old) == 0:
        return new.reset_index(drop=True)
    if len(new) == 0:
        return old.reset_index(drop=True)
    old_recs = old.to_dict("records")
    new_recs = new.to_dict("records")
    old_by = {str(r.get("date")): r for r in old_recs}
    new_by = {str(r.get("date")): r for r in new_recs}
    merged_rows: list[dict] = []
    for d in sorted(set(old_by) | set(new_by)):
        o = old_by.get(d)
        n = new_by.get(d)
        if o is None:
            merged_rows.append(dict(n))
            continue
        if n is None:
            merged_rows.append(dict(o))
            continue
        n_ratio = _to_float(n.get("avg_guarantee_ratio"))
        base, fallback = (n, o) if n_ratio is not None else (o, n)
        rec: dict = {}
        for col in MARGIN_COLUMNS:
            if col in ("date",):
                rec[col] = d
                continue
            val = base.get(col)
            if (val is None or (isinstance(val, float) and val != val)
                    or (isinstance(val, str) and not val)
                    or val is pd.NA):
                fb = fallback.get(col)
                if fb is not None and not (isinstance(fb, float) and fb != fb) \
                        and not (isinstance(fb, str) and not fb) and fb is not pd.NA:
                    val = fb
            rec[col] = val
        merged_rows.append(rec)
    merged = pd.DataFrame(merged_rows, columns=MARGIN_COLUMNS)
    for col in _NUMERIC_COLUMNS:
        merged[col] = pd.to_numeric(merged[col], errors="coerce")
    merged["source"] = merged["source"].fillna(MARGIN_SOURCE).astype(str)
    merged["fetched_at"] = merged["fetched_at"].fillna("").astype(str)
    return merged.sort_values("date").reset_index(drop=True)


def fetch_margin_account(session: requests.Session | None = None,
                         timeout: float = 15.0,
                         max_pages: int = MARGIN_MAX_PAGES,
                         workers: int = 4,
                         page_size: int = MARGIN_PAGE_SIZE,
                         stop_before: str = "") -> pd.DataFrame:
    """抓取两融账户统计（东财公开接口；全量多页并发，增量到旧最新日期为止）。

    :param stop_before: 已有缓存的最新日期（YYYY-MM-DD）；非空时按最新在前逐页抓取，
        某页最旧日期 <= 该日期即停止（通常只需 1 页），用于增量对齐合并。
    返回标准化 DataFrame；不写盘、不吞异常。
    """
    base_params = {
        "reportName": MARGIN_REPORT_NAME,
        "columns": "ALL",
        "pageNumber": "1",
        "pageSize": str(page_size),
        "sortColumns": "STATISTICS_DATE",
        "sortTypes": "-1",
        "p": "1",
        "pageNo": "1",
        "pageNum": "1",
    }

    def _get_page(page: int, sess: requests.Session) -> list[dict]:
        params = dict(base_params)
        params.update({"pageNumber": str(page), "p": str(page),
                       "pageNo": str(page), "pageNum": str(page)})
        r = sess.get(MARGIN_API_URL, params=params, timeout=timeout)
        r.raise_for_status()
        payload = r.json()
        result = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(result, dict):
            raise RuntimeError(f"两融接口返回异常（page={page}）")
        data = result.get("data")
        if data is None:
            return []
        return list(data)

    own_session = session is None
    sess = session or _session()
    try:
        # 先取第 1 页拿到总页数
        first_r = sess.get(MARGIN_API_URL, params=base_params, timeout=timeout)
        first_r.raise_for_status()
        payload = first_r.json()
        result = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(result, dict):
            raise RuntimeError("两融接口返回异常（page=1）")
        pages = int(result.get("pages") or 0)
        rows: list[dict] = list(result.get("data") or [])
        if pages <= 0:
            return parse_margin_account_rows(rows)
        pages = min(max(pages, 1), max(1, int(max_pages)))

        def _oldest_date(batch: list[dict]) -> str:
            dates = [_to_date_str(x.get("STATISTICS_DATE") or x.get("date")
                                  if isinstance(x, dict) else "")
                     for x in (batch or [])]
            dates = [d for d in dates if d]
            return min(dates) if dates else ""

        stop = str(stop_before or "")[:10]
        if stop and pages > 1 and _oldest_date(rows) and _oldest_date(rows) <= stop:
            return parse_margin_account_rows(rows)
        if pages > 1:
            if stop:
                # 增量：顺序向后翻页直到覆盖旧缓存最新日期（极少需要多页）
                for p in range(2, pages + 1):
                    batch = _get_page(p, sess)
                    rows.extend(batch)
                    od = _oldest_date(batch)
                    if not batch or (od and od <= stop):
                        break
            elif workers <= 1:
                for p in range(2, pages + 1):
                    rows.extend(_get_page(p, sess))
            else:
                # 每线程独立 session，避免 requests.Session 并发共享
                def _work(page: int) -> list[dict]:
                    worker_sess = _session() if own_session else sess
                    try:
                        return _get_page(page, worker_sess)
                    finally:
                        if own_session and worker_sess is not sess:
                            worker_sess.close()

                page_rows: dict[int, list[dict]] = {}
                with ThreadPoolExecutor(max_workers=max(1, min(workers, pages - 1))) as pool:
                    futs = {pool.submit(_work, p): p for p in range(2, pages + 1)}
                    for fut in as_completed(futs):
                        page = futs[fut]
                        page_rows[page] = fut.result()
                for p in range(2, pages + 1):
                    rows.extend(page_rows.get(p, []))
        return parse_margin_account_rows(rows)
    finally:
        if own_session:
            sess.close()


def load_margin_cache(lake=None) -> pd.DataFrame:
    """读取本地缓存的两融账户统计（只读，不联网）；无缓存返回空表。"""
    if lake is None:
        from data.market_db import get_lake
        lake = get_lake()
    try:
        raw = lake.load_data(MARGIN_ZONE, MARGIN_SYMBOL)
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取两融缓存失败：%s", exc)
        raw = None
    if raw is None or len(raw) == 0:
        return _empty_margin_frame()
    return normalize_margin_frame(raw)


def refresh_margin_cache(lake=None, session=None, fetcher=None,
                         timeout: float = 15.0,
                         workers: int = 4,
                         fetched_at: str = "") -> dict:
    """抓取最新两融账户统计 → 合并已有缓存 → 原子落盘。

    :param fetcher: 可注入的抓取函数（测试用；默认 `fetch_margin_account`）
    :return: `{ok, rows, added, latest_date, latest_ratio, fetched_at, reason}`
    """
    if lake is None:
        from data.market_db import get_lake
        lake = get_lake()
    t0 = time.perf_counter()
    stamp = fetched_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing = load_margin_cache(lake)
    old_max = str(existing["date"].max()) if len(existing) else ""
    try:
        if fetcher is not None:
            fresh = normalize_margin_frame(fetcher())
        else:
            fresh = fetch_margin_account(session=session, timeout=timeout,
                                         workers=workers,
                                         stop_before=old_max)
    except Exception as exc:  # noqa: BLE001
        logger.warning("两融账户统计抓取失败：%s", exc)
        return {"ok": False, "rows": 0, "added": 0, "latest_date": "",
                "latest_ratio": None, "fetched_at": stamp,
                "reason": f"抓取失败：{exc}", "elapsed": round(time.perf_counter() - t0, 2)}
    if fresh is None or len(fresh) == 0:
        return {"ok": False, "rows": 0, "added": 0, "latest_date": "",
                "latest_ratio": None, "fetched_at": stamp,
                "reason": "接口未返回有效两融数据", "elapsed": round(time.perf_counter() - t0, 2)}
    if fetched_at:
        fresh = fresh.copy()
        fresh["fetched_at"] = stamp
    merged = merge_margin_frames(existing, fresh)
    if len(merged) == 0:
        return {"ok": False, "rows": 0, "added": 0, "latest_date": "",
                "latest_ratio": None, "fetched_at": stamp,
                "reason": "合并后无有效数据", "elapsed": round(time.perf_counter() - t0, 2)}
    if not lake.save_data(MARGIN_ZONE, MARGIN_SYMBOL, merged):
        return {"ok": False, "rows": 0, "added": 0, "latest_date": "",
                "latest_ratio": None, "fetched_at": stamp,
                "reason": "两融缓存落盘失败", "elapsed": round(time.perf_counter() - t0, 2)}
    latest = merged.iloc[-1]
    ratio = _to_float(latest.get("avg_guarantee_ratio"))
    added = int(len(merged) - len(existing)) if old_max else int(len(merged))
    return {
        "ok": True,
        "rows": int(len(merged)),
        "added": added,
        "latest_date": str(latest.get("date") or ""),
        "latest_ratio": ratio,
        "fetched_at": stamp,
        "reason": "",
        "elapsed": round(time.perf_counter() - t0, 2),
    }
