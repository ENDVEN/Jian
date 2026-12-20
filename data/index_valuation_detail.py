"""指数详情数据服务（★2.46 / INDEX-VALUATION S2）。

【职责】UI 不直接读 parquet / 不直接调外部接口：
  · 本地历史（`index_valuation_history`）→ 叠加 10Y 国债收益率缓存（`macro_eco/cn_bond_10y`）
    → 交给 `core.index_valuation_detail` 算风险溢价/阶段/业绩/估值信息；
  · 成分股/申万行业分布：参考站公开接口 `/index-valuation/constituents`，
    按代码原子缓存到 `~/.jian_data/index_detail/constituents/<code>.json`（TTL 24h）；
  · 缺失/过期时后台按需补：历史回填（同账号 4 个指标）、10Y 收益率（akshare 懒导入）、成分股；
  · 全部失败只记录错误并保留旧缓存，不造假、不填 0；首期不请求关联基金接口。
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from datetime import datetime, timedelta

import pandas as pd

from config import settings
from core.index_valuation import as_float
from core.index_valuation_detail import (
    MIN_HISTORY_POINTS, join_bond_yield,
)
from data.index_valuation_backup import DanjuanIndexValuationProvider
from data.index_valuation_feed import (
    IndexValuationFetchError, ProviderChain, ReferenceIndexValuationProvider,
)
from data.index_valuation_history import (
    HISTORY_METRICS, backfill_history, load_history as load_history_raw,
)
from data.market_db import get_lake

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_MACRO_ECO", "BOND_10Y_NAME", "BOND_SOURCE", "BOND_COLUMNS",
    "CONSTITUENTS_COLUMNS", "CONSTITUENTS_TTL_HOURS",
    "FUNDS_GROUPS", "FUNDS_TTL_HOURS",
    "normalize_bond_yield", "normalize_constituents", "empty_constituents",
    "normalize_funds", "empty_funds", "fetch_cn_bond_yield",
    "IndexValuationDetailService",
]

ZONE_MACRO_ECO = "macro_eco"
BOND_10Y_NAME = "cn_bond_10y"
BOND_SOURCE = "akshare bond_zh_us_rate"
BOND_COLUMNS = ["date", "yield_10y", "source", "fetched_at"]
CONSTITUENTS_COLUMNS = ["code", "name", "weight_pct", "price", "change_pct",
                        "sw_industry", "scale"]
CONSTITUENTS_TTL_HOURS = 24
FUNDS_GROUPS = ("hot", "all", "etf", "cw_fund")
FUNDS_TTL_HOURS = 12
BOND_REFRESH_SECONDS = 3600
FAIL_COOLDOWN_SECONDS = 15 * 60


def _now_str(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def _pct_float(v) -> float | None:
    """兼容 '97.38%' / 97.38 / '97.38'；空值返回 None。"""
    if isinstance(v, str):
        v = v.strip().rstrip("%").strip()
    return as_float(v)


def _atomic_write_json(path: str, data: dict) -> bool:
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".constituents_", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return True
    except OSError as exc:
        logger.warning("写入指数成分股缓存失败：%s", exc)
        return False


# ---------------- 10Y 国债收益率 ----------------

def normalize_bond_yield(raw, fetched_at: str | None = None) -> pd.DataFrame:
    """akshare `bond_zh_us_rate`（中文列）或已规整表 → date/yield_10y/source/fetched_at。"""
    if raw is None or not isinstance(raw, pd.DataFrame) or len(raw) == 0:
        return pd.DataFrame(columns=BOND_COLUMNS)
    df = raw.copy()
    if "date" in df.columns and "yield_10y" in df.columns:
        date_col, y_col = "date", "yield_10y"
    else:
        date_col = next((c for c in df.columns if str(c).strip() in ("日期", "date")), None)
        y_col = next((c for c in df.columns
                      if "10年" in str(c) and "中国" in str(c) and "国债收益率" in str(c)), None)
        if y_col is None:
            y_col = next((c for c in df.columns
                          if "10年" in str(c) and "国债" in str(c) and "收益率" in str(c)), None)
        if date_col is None or y_col is None:
            return pd.DataFrame(columns=BOND_COLUMNS)
    stamp = str(fetched_at or _now_str())
    out = pd.DataFrame({
        "date": df[date_col].astype(str).str.strip().str.slice(0, 10),
        "yield_10y": pd.to_numeric(df[y_col], errors="coerce"),
    })
    if "source" in df.columns:
        out["source"] = df["source"].fillna(BOND_SOURCE).astype(str).replace("", BOND_SOURCE)
    else:
        out["source"] = BOND_SOURCE
    if "fetched_at" in df.columns:
        out["fetched_at"] = df["fetched_at"].fillna("").astype(str).replace("", stamp)
    else:
        out["fetched_at"] = stamp
    out = out[out["date"].str.len() == 10].dropna(subset=["yield_10y"])
    if len(out) == 0:
        return pd.DataFrame(columns=BOND_COLUMNS)
    out = out.sort_values("date").drop_duplicates("date", keep="last")
    return out[BOND_COLUMNS].reset_index(drop=True)


def fetch_cn_bond_yield(start_year_ago: int = 11) -> pd.DataFrame:
    """按需联网拉取中国 10 年期国债收益率（akshare 懒导入；调用方应在后台线程）。"""
    import akshare as ak  # noqa: PLC0415 —— 惰性导入（启动不拉 akshare）

    start = (datetime.now() - timedelta(days=365 * int(start_year_ago))).strftime("%Y%m%d")
    df = ak.bond_zh_us_rate(start_date=start)
    if df is None or len(df) == 0:
        raise RuntimeError("10 年期国债收益率接口返回为空")
    out = normalize_bond_yield(df, fetched_at=_now_str())
    if len(out) == 0:
        raise RuntimeError("10 年期国债收益率没有可用列（中国国债收益率10年）")
    return out


# ---------------- 成分股 / 申万行业分布 ----------------

def empty_constituents(code: str = "", fetched_at: str = "") -> dict:
    return {"ok": False, "code": str(code or ""), "fetched_at": str(fetched_at or ""),
            "source": "参考站公开接口", "industries": [], "stocks": []}


def _fund_six_code(value) -> str:
    from data.asset_codes import normalize_code  # noqa: PLC0415
    text = str(value or "").strip().upper()
    code = normalize_code(text)
    if code:
        return code
    base = text.split(".")[0]
    return base if len(base) == 6 and base.isdigit() else ""


def _fund_zf(value) -> float | None:
    if isinstance(value, str):
        text = value.strip().replace("%", "")
        if text in ("", "--", "-", "—"):
            return None
        value = text
    return as_float(value)


def empty_funds(code: str = "", fetched_at: str = "") -> dict:
    return {"ok": False, "code": str(code or ""), "fetched_at": str(fetched_at or ""),
            "source": "参考站公开接口", "count": 0,
            "groups": {g: [] for g in FUNDS_GROUPS}, "titles": {}}


def normalize_funds(raw, code: str = "", fetched_at: str = "") -> dict:
    """参考站 `/index-valuation/funds` → 四组统一结构。

    · 组：hot / all / etf / cw_fund（与参考站返回一致，不自行合并列表）；
    · `main_code` 为 A/C 份额合并标识（保留原值，供后续统一口径）；
    · `exchange=True` 仅用于场内 ETF/LOF（来自 etf 组或命中其代码），
      hot/all 中若同代码在 etf 组内也视为场内；场外（cw_fund / 其余）不提供双击操作；
    · 近1月收益率 `zf` 缺失（`--`）保持 None；规模 `scale_text` 保留原文本。
    """
    if not isinstance(raw, dict) or not raw:
        return empty_funds(code, fetched_at)
    code = str(code or raw.get("code") or "").strip()
    raw_groups = {}
    for g in FUNDS_GROUPS:
        block = raw.get(g) if isinstance(raw.get(g), dict) else {}
        lst = block.get("list") if isinstance(block.get("list"), list) else []
        raw_groups[g] = [it for it in lst if isinstance(it, dict)]
    etf_ids = set()
    for it in raw_groups["etf"]:
        for key in ("fund_code", "main_code"):
            fc = _fund_six_code(it.get(key))
            if fc:
                etf_ids.add(fc)
    groups = {}
    for g in FUNDS_GROUPS:
        rows = []
        seen = set()
        for it in raw_groups[g]:
            fc = _fund_six_code(it.get("fund_code"))
            if not fc or fc in seen:
                continue
            seen.add(fc)
            mc = _fund_six_code(it.get("main_code")) or fc
            if g == "etf":
                exchange = True
            elif g == "cw_fund":
                exchange = False
            else:
                exchange = (fc in etf_ids) or (mc in etf_ids)
            rows.append({
                "fund_code": fc, "fund_name": str(it.get("fund_name") or fc).strip(),
                "main_code": mc, "zf": _fund_zf(it.get("zf")),
                "scale_text": str(it.get("gm") or "").strip(),
                "exchange": bool(exchange), "group": g,
            })
        rows.sort(key=lambda r: (r["zf"] is None, -(r["zf"] or 0.0), r["fund_code"]))
        groups[g] = rows
    count = raw.get("sum")
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = len({r["fund_code"] for r in groups["all"]}) or max(
            (len(v) for v in groups.values()), default=0)
    titles = {g: (raw.get(g) or {}).get("titles") or [] for g in FUNDS_GROUPS
              if isinstance(raw.get(g), dict)}
    stamp = str(fetched_at or _now_str())
    return {"ok": any(groups.values()), "code": code, "fetched_at": stamp,
            "source": "参考站公开接口", "count": int(count or 0),
            "groups": groups, "titles": titles}


def normalize_constituents(raw, code: str = "", fetched_at: str = "") -> dict:
    """参考站 `/constituents` 回包 → 统一结构（占比降序；缺项 None/— 不填 0）。"""
    if not isinstance(raw, dict) or not raw:
        return empty_constituents(code, fetched_at)
    code = str(code or raw.get("code") or "").strip()
    gp = raw.get("gp") if isinstance(raw.get("gp"), dict) else {}
    raw_list = gp.get("list") if isinstance(gp.get("list"), list) else []
    stocks = []
    seen = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        scode = str(item.get("code") or "").strip()
        name = str(item.get("name") or "").strip() or scode
        if not scode and not name:
            continue
        key = scode or name
        if key in seen:
            continue
        seen.add(key)
        stocks.append({
            "code": scode, "name": name,
            "weight_pct": _pct_float(item.get("perect")),
            "price": as_float(item.get("price")),
            "change_pct": as_float(item.get("zdf")),
            "sw_industry": str(item.get("sw_category") or "").strip(),
            "scale": str(item.get("scale") or "").strip(),
        })
    stocks.sort(key=lambda r: (r.get("weight_pct") is None,
                               -(r.get("weight_pct") or 0.0), r.get("code") or ""))

    hy = raw.get("hy") if isinstance(raw.get("hy"), dict) else {}

    def _parse_series(block_key: str) -> list[dict]:
        block = hy.get(block_key) if isinstance(hy.get(block_key), dict) else {}
        series = block.get("series") if isinstance(block.get("series"), list) else []
        out = []
        for item in series:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            weight = _pct_float(item.get("data1"))
            if weight is None:
                weight = as_float(item.get("data"))
            out.append({"name": name, "weight_pct": weight})
        out.sort(key=lambda r: (r.get("weight_pct") is None,
                                -(r.get("weight_pct") or 0.0), r.get("name") or ""))
        return out

    industries_by_system = {
        "sw": _parse_series("sw_category"),
        "zz": _parse_series("zz_category"),
        "wind": _parse_series("wind_category"),
    }
    industries = industries_by_system["sw"]
    if not industries and stocks:
        # 兜底：接口未给行业序列时，用成分股权重按申万行业聚合（不猜行业，只用已有字段）
        agg: dict[str, float] = {}
        for s in stocks:
            ind = s.get("sw_industry") or ""
            w = s.get("weight_pct")
            if ind and w is not None:
                agg[ind] = agg.get(ind, 0.0) + float(w)
        industries = [{"name": k, "weight_pct": v} for k, v in agg.items()]
        industries.sort(key=lambda r: (r.get("weight_pct") is None,
                                       -(r.get("weight_pct") or 0.0),
                                       r.get("name") or ""))
        industries_by_system["sw"] = industries
    fetched_at = str(fetched_at or raw.get("fetched_at") or _now_str())
    return {
        "ok": bool(stocks or any(industries_by_system.values())), "code": code,
        "fetched_at": fetched_at, "source": "参考站公开接口",
        "industries": industries, "industries_by_system": industries_by_system,
        "stocks": stocks,
    }


class IndexValuationDetailService:
    def __init__(self, lake=None, provider=None, providers=None, now_fn=None,
                 bond_fetcher=None, cache_dir: str | None = None):
        self._lake = lake
        if providers is not None:
            self._provider = ProviderChain(providers)
        elif provider is not None:
            self._provider = provider
        else:
            self._provider = ProviderChain([
                ReferenceIndexValuationProvider(),
                DanjuanIndexValuationProvider(),
            ])
        self._now_fn = now_fn
        self._bond_fetcher = bond_fetcher
        self._cache_dir = cache_dir
        self._history_done: dict[str, float] = {}
        self._fail_until: dict[str, float] = {}

    def _now(self, now: datetime | None = None) -> datetime:
        if now is not None:
            return now
        if callable(self._now_fn):
            try:
                return self._now_fn()
            except Exception:  # noqa: BLE001
                pass
        return datetime.now()

    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    # ---------------- 缓存读写 ----------------
    def _constituents_path(self, code: str) -> str:
        base = self._cache_dir or os.path.join(
            str(settings.USER_DATA_DIR), "index_detail", "constituents")
        safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_"
                       for ch in str(code or "").strip())
        return os.path.join(base, f"{safe}.json")

    def _funds_path(self, code: str) -> str:
        base = (os.path.join(os.path.dirname(self._cache_dir), "funds")
                if self._cache_dir else
                os.path.join(str(settings.USER_DATA_DIR), "index_detail", "funds"))
        safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_"
                       for ch in str(code or "").strip())
        return os.path.join(base, f"{safe}.json")

    def load_bond_yield(self) -> pd.DataFrame:
        try:
            df = self._lake_obj().load_data(ZONE_MACRO_ECO, BOND_10Y_NAME)
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取 10Y 国债缓存失败：%s", exc)
            return pd.DataFrame(columns=BOND_COLUMNS)
        if df is None or len(df) == 0:
            return pd.DataFrame(columns=BOND_COLUMNS)
        out = normalize_bond_yield(df)
        if len(out) and "source" not in df.columns:
            out["source"] = BOND_SOURCE
        return out

    def fetch_bond_yield(self, now: datetime | None = None) -> pd.DataFrame:
        fetcher = self._bond_fetcher or fetch_cn_bond_yield
        stamp = _now_str(self._now(now))
        raw = fetcher()
        df = normalize_bond_yield(raw, fetched_at=stamp)
        if len(df) == 0:
            raise RuntimeError("10 年期国债收益率数据为空")
        if not self._lake_obj().save_data(ZONE_MACRO_ECO, BOND_10Y_NAME, df):
            raise RuntimeError("10 年期国债收益率缓存落盘失败")
        return df

    def _read_constituents_cache(self, code: str) -> dict | None:
        path = self._constituents_path(code)
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict) or payload.get("stocks") is None:
            return None
        payload.setdefault("ok", bool(payload.get("stocks")
                                     or payload.get("industries")))
        payload.setdefault("code", code)
        if not isinstance(payload.get("industries_by_system"), dict):
            payload["industries_by_system"] = {
                "sw": list(payload.get("industries") or []),
                "zz": [], "wind": [],
            }
        return payload

    def load_constituents(self, code: str, refresh: bool = False) -> dict:
        """读本地缓存（UI 同步调用，绝不联网）；`refresh=True` 才尝试联网刷新。

        ★2.60：联网刷新失败时保留并回退本地旧缓存（断源仍可看已缓存成分股），无缓存才空态。
        """
        code = str(code or "").strip()
        if not refresh:
            cached = self._read_constituents_cache(code)
            return cached if cached is not None else empty_constituents(code)
        try:
            return self.fetch_constituents(code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取成分股失败 [%s]（保留旧缓存）：%s", code, exc)
            cached = self._read_constituents_cache(code)
            return cached if cached is not None else empty_constituents(code)

    def fetch_constituents(self, code: str, now: datetime | None = None) -> dict:
        raw = self._provider.fetch_constituents(code)
        stamp = _now_str(self._now(now))
        data = normalize_constituents(raw, code=code, fetched_at=stamp)
        if not data.get("ok"):
            raise IndexValuationFetchError(f"成分股接口返回为空（{code}）")
        _atomic_write_json(self._constituents_path(code), data)
        return data

    def _read_funds_cache(self, code: str) -> dict | None:
        try:
            with open(self._funds_path(code), encoding="utf-8") as fh:
                payload = json.load(fh)
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict) or not isinstance(payload.get("groups"), dict):
            return None
        payload.setdefault("ok", any(payload["groups"].values()))
        payload.setdefault("code", code)
        payload.setdefault("count", 0)
        return payload

    def load_funds(self, code: str, refresh: bool = False) -> dict:
        """读关联基金缓存（UI 同步调用，绝不联网）；`refresh=True` 才尝试联网刷新。

        ★2.60：联网刷新失败时保留并回退本地旧缓存，无缓存才空态。
        """
        code = str(code or "").strip()
        if not refresh:
            cached = self._read_funds_cache(code)
            return cached if cached is not None else empty_funds(code)
        try:
            return self.fetch_funds(code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取关联基金失败 [%s]（保留旧缓存）：%s", code, exc)
            cached = self._read_funds_cache(code)
            return cached if cached is not None else empty_funds(code)

    def fetch_funds(self, code: str, now: datetime | None = None) -> dict:
        raw = self._provider.fetch_funds(code)
        stamp = _now_str(self._now(now))
        data = normalize_funds(raw, code=code, fetched_at=stamp)
        if not data.get("ok"):
            raise IndexValuationFetchError(f"关联基金接口返回为空（{code}）")
        _atomic_write_json(self._funds_path(code), data)
        return data

    def load_history(self, code: str) -> pd.DataFrame:
        """本地历史 + 10Y 国债收益率 → 含风险溢价差值/比值列（缺项留空）。"""
        hist = load_history_raw(self._lake_obj(), code)
        yields = self.load_bond_yield()
        return join_bond_yield(hist, yields)

    # ---------------- 缺失/过期判据 ----------------
    def history_status(self, code: str) -> dict:
        raw = load_history_raw(self._lake_obj(), str(code or ""))
        n = int(len(raw))
        close_valid = int(raw["close"].notna().sum()) if n else 0
        last_date = str(raw["date"].iloc[-1]) if n else ""
        needs = (n == 0) or (n < MIN_HISTORY_POINTS) or (close_valid < MIN_HISTORY_POINTS)
        return {"rows": n, "close_valid": close_valid, "last_date": last_date,
                "needs": needs}

    def yield_status(self, latest_date: str = "") -> dict:
        df = self.load_bond_yield()
        n = int(len(df))
        max_date = str(df["date"].iloc[-1]) if n else ""
        mtime = float(self._lake_obj().file_mtime(ZONE_MACRO_ECO, BOND_10Y_NAME) or 0.0)
        age = time.time() - mtime if mtime > 0 else 1e12
        needs = n == 0
        if not needs and latest_date and max_date < str(latest_date)[:10] \
                and age > BOND_REFRESH_SECONDS:
            needs = True
        return {"rows": n, "last_date": max_date, "age_seconds": age, "needs": needs}

    def constituents_status(self, code: str) -> dict:
        path = self._constituents_path(code)
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
            fetched = str(payload.get("fetched_at") or "")
            dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(fetched[:19], fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                age = time.time() - os.path.getmtime(path)
            else:
                age = (self._now() - dt).total_seconds()
            fresh = age <= CONSTITUENTS_TTL_HOURS * 3600
            # 旧缓存没有多行业分布（中证/Wind）⇒ 视为需刷新一次
            if not isinstance(payload.get("industries_by_system"), dict):
                fresh = False
            return {"exists": True, "fetched_at": fetched, "needs": not fresh}
        except (OSError, ValueError):
            return {"exists": False, "fetched_at": "", "needs": True}

    def funds_status(self, code: str) -> dict:
        path = self._funds_path(code)
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
            fetched = str(payload.get("fetched_at") or "")
            dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(fetched[:19], fmt)
                    break
                except ValueError:
                    continue
            age = (time.time() - os.path.getmtime(path) if dt is None
                   else (self._now() - dt).total_seconds())
            fresh = age <= FUNDS_TTL_HOURS * 3600
            return {"exists": True, "fetched_at": fetched, "needs": not fresh}
        except (OSError, ValueError):
            return {"exists": False, "fetched_at": "", "needs": True}

    def supports_funds(self) -> bool:
        """当前 Provider 是否支持关联基金（测试/简化 provider 可缺省）。"""
        provs = getattr(self._provider, "providers", None)
        if provs is not None:
            return any(callable(getattr(p, "fetch_funds", None)) for p in provs)
        return callable(getattr(self._provider, "fetch_funds", None))

    def needs_refresh(self, code: str) -> dict:
        hs = self.history_status(code)
        return {"history": hs["needs"],
                "bond": self.yield_status(hs["last_date"])["needs"],
                "constituents": self.constituents_status(code)["needs"],
                "funds": (self.funds_status(code)["needs"] and self.supports_funds())}

    # ---------------- 后台刷新（按缺失项抓取，单项失败不阻断其它） ----------------
    def _cooling(self, key: str, force: bool) -> bool:
        if force:
            return False
        until = self._fail_until.get(key, 0.0)
        return until > time.time()

    def _note_fail(self, key: str) -> None:
        self._fail_until[key] = time.time() + FAIL_COOLDOWN_SECONDS

    def refresh_detail(self, code: str, force: bool = False,
                       now: datetime | None = None) -> dict:
        code = str(code or "").strip()
        res = {"code": code, "history_fetched": False, "history_rows": 0,
               "history_ok": False, "bond_fetched": False,
               "constituents_fetched": False, "funds_fetched": False, "errors": []}
        if not code:
            res["errors"].append("缺少指数代码")
            return res
        hs = self.history_status(code)
        hkey = f"history:{code}"
        done_recent = (code in self._history_done
                       and time.time() - self._history_done[code] < FAIL_COOLDOWN_SECONDS)
        if (force or hs["needs"]) and not done_recent and not self._cooling(hkey, force):
            try:
                out = backfill_history(self._lake_obj(), self._provider, codes=[code],
                                       metrics=HISTORY_METRICS, years=10)
                res["history_ok"] = bool(out.get("ok_codes"))
                res["history_rows"] = int(out.get("rows") or 0)
                failures = out.get("failures") or []
                if failures:
                    first = failures[0]
                    res["errors"].append("历史接口部分失败：" + str(
                        first.get("error") if isinstance(first, dict) else first)[:100])
                if res["history_ok"]:
                    res["history_fetched"] = True
                    self._history_done[code] = time.time()
                else:
                    self._note_fail(hkey)
            except Exception as exc:  # noqa: BLE001
                self._note_fail(hkey)
                res["errors"].append(f"历史数据获取失败：{str(exc)[:120]}")
        hs2 = self.history_status(code)
        latest_date = hs2["last_date"] or hs["last_date"]
        bkey = "bond"
        if (force or self.yield_status(latest_date)["needs"]) \
                and not self._cooling(bkey, force):
            try:
                self.fetch_bond_yield(now=now)
                res["bond_fetched"] = True
            except Exception as exc:  # noqa: BLE001
                self._note_fail(bkey)
                res["errors"].append(f"10Y 国债收益率获取失败：{str(exc)[:120]}")
        ckey = f"constituents:{code}"
        if (force or self.constituents_status(code)["needs"]) \
                and not self._cooling(ckey, force):
            try:
                self.fetch_constituents(code, now=now)
                res["constituents_fetched"] = True
            except Exception as exc:  # noqa: BLE001
                self._note_fail(ckey)
                res["errors"].append(f"成分股获取失败：{str(exc)[:120]}")
        if self.supports_funds():
            fkey = f"funds:{code}"
            if (force or self.funds_status(code)["needs"]) \
                    and not self._cooling(fkey, force):
                try:
                    self.fetch_funds(code, now=now)
                    res["funds_fetched"] = True
                except Exception as exc:  # noqa: BLE001
                    self._note_fail(fkey)
                    res["errors"].append(f"关联基金获取失败：{str(exc)[:120]}")
        return res
