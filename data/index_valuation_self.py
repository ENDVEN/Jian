"""国内指数自算与逐日对账（★2.49 / INDEX-VALUATION 阶段 C 试点）。

【职责】
  · 只读本地成分股缓存（`~/.jian_data/index_detail/constituents/<code>.json`）与本地个股
    数据（`fin_report` + `kline_daily_raw`，经 `StockValuationService`）；
  · 按成分权重聚合指数 PE/PB/ROE（可选股息率），把当日快照幂等写入
    `index_valuation_self` 分区（从启用日按日积累，同步调用不联网）；
  · 与外部历史底稿（`index_valuation_history`）逐日对账，输出误差与切换门槛；
  · 提供 `diagnostic` 模式（静态当前权重回溯最近 N 个交易日，仅用于试点校验公式/覆盖，
    **不计入**连续 20 交易日主源切换积累，也不写入产品自算历史）。
【纪律】不自动切主源；主源切换必须“连续 ≥20 个交易日 validated + 人工确认”
  （`confirm_switch(confirm=True)` / 脚本 `--confirm-switch`），外部历史底稿继续作为校验与
  回退基准；已切自算主源后若校验异常自动回退外部（`<code>.primary.json` 状态 sidecar，原子写）；
  所有缺失写 None，不填 0。试点 `PILOT_CODES=("000811.CSI","000300.SH")`，可用环境变量
  `JIAN_INDEX_SELF_PILOTS` 覆盖；覆盖不足不写入自算历史，避免半成品污染积累。
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime

import pandas as pd

from core.index_valuation import as_float
from core.index_valuation_self import (
    INDEX_SELF_COLUMNS, MIN_SWITCH_DAYS, MIN_WEIGHT_COVERAGE_PCT,
    PRIMARY_EXTERNAL, PRIMARY_SELF, SELF_INDEX_SOURCE,
    aggregate_index_valuation, apply_audit_to_primary_state,
    apply_manual_confirm, apply_manual_revert, compare_index_snapshot,
    constituent_six_code, default_primary_state, normalize_primary_state,
    primary_source_label, summarize_index_audit, switch_decision,
)
from data.asset_codes import normalize_code
from data.index_valuation_detail import IndexValuationDetailService
from data.index_valuation_history import load_history as load_external_history
from data.market_db import get_lake
from data.stock_valuation_service import StockValuationService

logger = logging.getLogger(__name__)

__all__ = [
    "ZONE_INDEX_VALUATION_SELF", "SELF_INDEX_COLUMNS", "SELF_HISTORY_COLUMNS",
    "PILOT_CODES", "pilot_codes", "self_history_codes", "read_primary_state",
    "write_primary_state", "IndexValuationSelfService",
]

ZONE_INDEX_VALUATION_SELF = "index_valuation_self"
SELF_HISTORY_COLUMNS = list(INDEX_SELF_COLUMNS)
SELF_INDEX_COLUMNS = tuple(INDEX_SELF_COLUMNS)
# 阶段 C 试点：000811.CSI（细分有色，已有实际积累）+ 000300.SH（沪深300 宽基代表）。
# 可用环境变量 `JIAN_INDEX_SELF_PILOTS`（逗号分隔）临时覆盖；无本地成分缓存/底稿时自动跳过。
PILOT_CODES = ("000811.CSI", "000300.SH")


def pilot_codes(codes=None) -> list[str]:
    if codes is not None:
        out = [str(c or "").strip() for c in codes]
        return [c for c in out if c]
    env = str(os.environ.get("JIAN_INDEX_SELF_PILOTS") or "").strip()
    if env:
        return [c.strip() for c in env.replace("，", ",").split(",") if c.strip()]
    return list(PILOT_CODES)


def self_history_codes(lake=None) -> list[str]:
    """本地已开始积累自算历史的指数代码（★2.61 D3 自算扩面）。

    只按本地 `index_valuation_self` 分区内已有 `.parquet` 文件发现，不联网、不猜代码；
    用于让任何已启用的自算指数（不限于固定试点列表）持续自动积累，以及离线候选发现。
    """
    lake = lake if lake is not None else get_lake()
    try:
        folder = lake.folder_of(ZONE_INDEX_VALUATION_SELF)
        names = os.listdir(folder)
    except (OSError, AttributeError):
        return []
    out = []
    for name in sorted(names):
        if not name.lower().endswith(".parquet"):
            continue
        if name.startswith(".") or name.lower().endswith(".tmp"):
            continue
        stem = name[:-len(".parquet")]
        if stem and stem not in out:
            out.append(stem)
    return out


def _state_path(lake, code: str) -> str:
    safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_"
                   for ch in str(code or "").strip())
    return os.path.join(lake.folder_of(ZONE_INDEX_VALUATION_SELF),
                        f"{safe}.primary.json")


def read_primary_state(lake, code: str) -> dict:
    """读指数主源状态 sidecar（缺失/坏文件 ⇒ 默认外部主源；只读不联网）。"""
    code = str(code or "").strip()
    if lake is None or not code:
        return default_primary_state(code)
    try:
        with open(_state_path(lake, code), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = None
    return normalize_primary_state(data, code=code)


def write_primary_state(lake, code: str, state: dict) -> bool:
    code = str(code or "").strip()
    if lake is None or not code:
        return False
    st = normalize_primary_state(state, code=code)
    st["code"] = code
    path = _state_path(lake, code)
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".primary_", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(st, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return True
    except OSError as exc:
        logger.warning("写入指数主源状态失败 [%s]: %s", code, exc)
        return False


def _clean_date(value) -> str:
    return str(value or "").strip()[:10]


class IndexValuationSelfService:
    def __init__(self, lake=None, now_fn=None, *, stock_service=None,
                 detail_service=None):
        self._lake = lake
        self._now_fn = now_fn
        self._stock = stock_service or StockValuationService(
            lake=self._lake, now_fn=now_fn)
        self._detail = detail_service or IndexValuationDetailService(lake=self._lake)
        self._shares_cache: dict[tuple, dict[str, float]] = {}

    def _lake_obj(self):
        return self._lake if self._lake is not None else get_lake()

    def _now_str(self) -> str:
        try:
            now = self._now_fn() if callable(self._now_fn) else datetime.now()
        except Exception:  # noqa: BLE001
            now = datetime.now()
        return now.strftime("%Y-%m-%d %H:%M:%S")

    # ---------------- 成分 / 自算历史 ----------------
    def load_constituents(self, code: str) -> list[dict]:
        payload = self._detail.load_constituents(str(code or "").strip(), refresh=False)
        return list((payload or {}).get("stocks") or [])

    @staticmethod
    def _shares_from_constituent(c: dict) -> float | None:
        """成分缓存里的总市值文本（如 `6715亿`）÷ 现价 → 近似总股本（常规路径兜底）。"""
        text = str(c.get("scale") or "").strip().replace(",", "")
        price = as_float(c.get("price"))
        if not text or price is None or price <= 0:
            return None
        import re  # noqa: PLC0415
        m = re.search(r"([0-9]+(?:\.[0-9]+)?)", text)
        if not m:
            return None
        num = as_float(m.group(1))
        if num is None or num <= 0:
            return None
        if "万亿" in text:
            yuan = num * 1e12
        elif "亿" in text:
            yuan = num * 1e8
        elif "万" in text:
            yuan = num * 1e4
        else:
            yuan = num
        return yuan / float(price)

    def total_shares_for(self, constituents: list[dict]) -> dict[str, float]:
        """推导成分总股本（6 位代码）：优先本地 `valuation` 快照 ÷ 同日不复权收盘，
        缺失项再用成分缓存 `scale ÷ price` 近似兜底（只读本地、不联网）。

        聚合层仅在全部成分都有正的总股本时使用总市值权重；否则回退成分权重。
        """
        lake = self._lake_obj()
        raw_rows = [c for c in (constituents or []) if isinstance(c, dict)]
        codes = []
        for c in raw_rows:
            code = constituent_six_code(c.get("code") or c.get("symbol"))
            if code and code not in codes:
                codes.append(code)
        if not codes:
            return {}
        try:
            keys = sorted(lake.list_zone("valuation"))
        except Exception:  # noqa: BLE001
            keys = []
        day = keys[-1] if keys else ""
        try:
            mtime = float(lake.file_mtime("valuation", day)) if day else 0.0
        except Exception:  # noqa: BLE001
            mtime = 0.0
        ck = (day, mtime, tuple(codes))
        hit = self._shares_cache.get(ck)
        if hit is not None:
            return dict(hit)
        shares: dict[str, float] = {}
        if day:
            try:
                val = lake.load_data("valuation", day)
            except Exception:  # noqa: BLE001
                val = None
            if (val is not None and not getattr(val, "empty", True)
                    and "symbol" in val.columns and "total_mktcap" in val.columns):
                mcap: dict[str, float] = {}
                for rec in val.to_dict("records"):
                    sym = normalize_code(rec.get("symbol"))
                    mc = as_float(rec.get("total_mktcap"))
                    if sym and mc is not None and mc > 0:
                        mcap[sym] = float(mc)
                for code in codes:
                    mc = mcap.get(code)
                    if not mc:
                        continue
                    try:
                        pdate, px = self._stock.price_on(code, day)
                    except Exception:  # noqa: BLE001
                        continue
                    if pdate == day and px is not None and px > 0:
                        shares[code] = mc / float(px)
        if len(shares) < len(codes):
            for c in raw_rows:
                code = constituent_six_code(c.get("code") or c.get("symbol"))
                if not code or code in shares:
                    continue
                approx = self._shares_from_constituent(c)
                if approx is not None and approx > 0:
                    shares[code] = approx
        self._shares_cache[ck] = dict(shares)
        if len(self._shares_cache) > 16:
            self._shares_cache.clear()
            self._shares_cache[ck] = dict(shares)
        return shares

    def load_history(self, code: str) -> pd.DataFrame:
        code = str(code or "").strip()
        if not code:
            return pd.DataFrame(columns=SELF_HISTORY_COLUMNS)
        try:
            df = self._lake_obj().load_data(ZONE_INDEX_VALUATION_SELF, code)
        except Exception:  # noqa: BLE001
            df = None
        if df is None or df.empty or "date" not in df.columns:
            return pd.DataFrame(columns=SELF_HISTORY_COLUMNS)
        out = df.copy()
        out["date"] = out["date"].astype(str).str.slice(0, 10)
        for col in SELF_HISTORY_COLUMNS:
            if col not in out.columns:
                out[col] = None
        out = out[SELF_HISTORY_COLUMNS]
        out = out[out["date"].str.len() == 10]
        out = out.drop_duplicates("date", keep="last").sort_values("date")
        return out.reset_index(drop=True)

    # ---------------- 单日自算 ----------------
    def _resolve_asof(self, constituents: list[dict], asof=None) -> str:
        day = _clean_date(asof)
        if day:
            return day
        latest = ""
        for c in constituents or []:
            code = constituent_six_code(c.get("code") or c.get("symbol"))
            if not code:
                continue
            try:
                pdate, _close = self._stock.price_on(code, None)
            except Exception:  # noqa: BLE001
                continue
            if pdate and pdate > latest:
                latest = pdate
        return latest or datetime.now().strftime("%Y-%m-%d")

    def compute_snapshot(self, code: str, asof=None, *,
                         constituents: list[dict] | None = None) -> dict:
        code = str(code or "").strip()
        rows = constituents if constituents is not None else self.load_constituents(code)
        if not rows:
            out = aggregate_index_valuation([], {}, date=_clean_date(asof),
                                            fetched_at=self._now_str())
            out["code"] = code
            out["reason"] = "成分股缓存缺失（需先补全成分股）"
            return out
        day = self._resolve_asof(rows, asof)
        results: dict[str, dict] = {}
        reports = self._stock._report_index()
        for c in rows:
            sym = constituent_six_code(c.get("code") or c.get("symbol"))
            if not sym:
                continue
            try:
                res = self._stock.calc_symbol(
                    sym, day, reports=reports.get(sym, []), record=False)
            except Exception as exc:  # noqa: BLE001
                logger.debug("指数自算：个股 %s 失败: %s", sym, exc)
                res = None
            if isinstance(res, dict):
                # 指数 ROE 口径：用个股 TTM ROE = EPS_TTM ÷ 最新每股净资产（整体法近似），
                # 与参考站指数 ROE 对齐；分母 <=0 或缺失时回落个股最新报告期 ROE。
                eps_ttm = as_float(res.get("eps_ttm"))
                bps = as_float(res.get("net_assets_ps"))
                if eps_ttm is not None and bps is not None and bps > 0:
                    res = dict(res)
                    res["roe"] = eps_ttm / bps
                results[sym] = res
        total_shares = self.total_shares_for(rows)
        out = aggregate_index_valuation(rows, results, date=day,
                                        fetched_at=self._now_str(),
                                        total_shares=total_shares)
        out["code"] = code
        return out

    # ---------------- 自算历史写入（幂等） ----------------
    @staticmethod
    def _row_payload(snap: dict) -> dict:
        rec = {c: snap.get(c) for c in SELF_HISTORY_COLUMNS}
        rec["date"] = _clean_date(snap.get("date"))
        rec["source"] = SELF_INDEX_SOURCE
        if not rec.get("fetched_at"):
            rec["fetched_at"] = ""
        return rec

    @staticmethod
    def _same_row(prev: pd.Series, rec: dict) -> bool:
        if str(prev.get("weight_basis") or "") != str(rec.get("weight_basis") or ""):
            return False
        check = ("pe", "pb", "xilv", "roe", "constituent_count", "stock_count",
                 "pe_count", "pb_count", "roe_count", "xilv_count",
                 "pe_weight_pct", "pb_weight_pct", "roe_weight_pct",
                 "xilv_weight_pct", "covered_weight_pct")
        for col in check:
            a, b = as_float(prev.get(col)), as_float(rec.get(col))
            if a is None and b is None:
                continue
            if a is None or b is None:
                return False
            if abs(a - b) > 1e-6:
                return False
        return True

    def record_snapshot(self, code: str, asof=None, snapshot: dict | None = None) -> dict:
        code = str(code or "").strip()
        snap = dict(snapshot or self.compute_snapshot(code, asof))
        day = _clean_date(snap.get("date"))
        if not code or len(day) != 10:
            return {"status": "empty", "row": snap, "reason": "缺少代码或日期"}
        if not any(snap.get(k) is not None for k in ("pe", "pb", "roe", "xilv")):
            return {"status": "empty", "row": snap,
                    "reason": str(snap.get("reason") or "无可用自算指标")}
        rec = self._row_payload(snap)
        old = self.load_history(code)
        status = "added"
        if len(old):
            same = old[old["date"] == day]
            if len(same):
                if self._same_row(same.iloc[-1], rec):
                    return {"status": "skipped", "row": rec}
                status = "updated"
                old = old[old["date"] != day]
        new = pd.DataFrame([rec], columns=SELF_HISTORY_COLUMNS)
        merged = pd.concat([old, new], ignore_index=True) if len(old) else new.copy()
        merged = merged[SELF_HISTORY_COLUMNS].sort_values("date").reset_index(drop=True)
        try:
            ok = self._lake_obj().save_data(ZONE_INDEX_VALUATION_SELF, code, merged)
        except Exception as exc:  # noqa: BLE001
            logger.warning("写入指数自算历史失败 [%s]: %s", code, exc)
            return {"status": "error", "row": rec, "reason": str(exc)}
        return {"status": status if ok else "error", "row": rec}

    def record_pilot_snapshots(self, codes=None, asof=None) -> dict:
        """每日刷新后为试点指数幂等记录自算快照并更新对账/主源状态（无缓存/覆盖不足则跳过）。

        ★2.61 D3 自算扩面：未显式指定 codes 时，在试点列表之外自动纳入本地**已有自算历史**
        的指数，保证已启用的自算指数持续积累、不因固定试点名单而停更；显式 codes 仍严格
        按传入列表执行（脚本/测试行为不变）。
        """
        out: dict[str, str] = {}
        code_list = pilot_codes(codes)
        if codes is None:
            for extra in self_history_codes(self._lake_obj()):
                if extra and extra not in code_list:
                    code_list.append(extra)
        for code in code_list:
            code = str(code or "").strip()
            if not code:
                continue
            try:
                if not self.load_constituents(code):
                    out[code] = "no_constituents"
                    continue
                snap = self.compute_snapshot(code, asof)
                if not any(snap.get(k) is not None for k in ("pe", "pb", "roe", "xilv")):
                    out[code] = "empty"
                    continue
                cov = as_float(snap.get("covered_weight_pct"))
                if cov is None or cov < MIN_WEIGHT_COVERAGE_PCT:
                    # 成分数据覆盖不足不写入自算历史（避免把半成品 pending 混进积累；
                    # 补齐数据后再开始正式积累；切换门槛只认 validated 日）
                    out[code] = "low_coverage"
                    continue
                res = self.record_snapshot(code, asof, snap)
                self.audit(code, asof=asof, record=False)
                out[code] = str(res.get("status") or "empty")
            except Exception as exc:  # noqa: BLE001
                logger.warning("试点指数自算记录失败 [%s]: %s", code, exc)
                out[code] = "error"
        return out

    # ---------------- 主源切换状态（连续 20 日 + 人工确认 + 自动回退） ----------------
    def load_primary_state(self, code: str) -> dict:
        return read_primary_state(self._lake_obj(), code)

    def save_primary_state(self, code: str, state: dict) -> bool:
        return write_primary_state(self._lake_obj(), str(code or "").strip(), state)

    def primary_status(self, code: str) -> dict:
        """当前主源状态 + 最近自算行 + 人话标签（只读本地）。"""
        code = str(code or "").strip()
        st = self.load_primary_state(code)
        hist = self.load_history(code)
        latest = hist.iloc[-1].to_dict() if len(hist) else {}
        return {
            "code": code,
            "primary_source": str(st.get("primary_source") or PRIMARY_EXTERNAL),
            "label": primary_source_label(st),
            "fallback": bool(st.get("fallback")),
            "state": st,
            "latest_date": str(latest.get("date") or ""),
            "latest": latest,
        }

    def update_primary_state(self, code: str, summary: dict,
                             records: list[dict]) -> dict:
        code = str(code or "").strip()
        old = self.load_primary_state(code)
        new = apply_audit_to_primary_state(
            old, summary, records, now=self._now_str(), code=code)
        if new != old:
            self.save_primary_state(code, new)
        return new

    def confirm_switch(self, code: str, *, confirm: bool = False, asof=None,
                       min_days: int = MIN_SWITCH_DAYS) -> dict:
        """人工确认将主源切到本地自算：仅当连续 ≥min_days 个交易日 validated 且达标。

        `confirm=True` 必须由显式人工动作传入；本方法绝不会在后台自动调用。
        """
        code = str(code or "").strip()
        cur = self.load_primary_state(code)
        if not confirm:
            return {"ok": False, "code": code, "primary_state": cur,
                    "reason": "切换主源需要人工确认（confirm=True）；不会自动切换"}
        if str(cur.get("primary_source") or "") == PRIMARY_SELF:
            return {"ok": True, "code": code, "primary_state": cur,
                    "already": True, "reason": "当前主源已是本地自算"}
        rep = self.audit(code, asof=asof, record=True, min_days=min_days)
        summary = rep.get("summary") or {}
        records = rep.get("records") or []
        switch_date = ""
        if records:
            switch_date = str(records[-1].get("date") or "")[:10]
        cur_after = self.load_primary_state(code)
        ok, st, reason = apply_manual_confirm(
            cur_after, summary, now=self._now_str(), code=code,
            switch_date=switch_date or str(rep.get("asof") or ""))
        if not ok:
            return {"ok": False, "code": code, "primary_state": st,
                    "summary": summary, "reason": reason}
        self.save_primary_state(code, st)
        return {"ok": True, "code": code, "primary_state": st,
                "summary": summary, "switch_date": st.get("switch_date") or "",
                "reason": "已人工确认切换为本地自算主源（外部转每日校验/兜底）"}

    def revert_primary(self, code: str, reason: str = "用户手动回退外部源") -> dict:
        """人工回退外部源（随时可用；记录切换历史）。"""
        code = str(code or "").strip()
        st = apply_manual_revert(self.load_primary_state(code),
                                 now=self._now_str(), reason=reason)
        self.save_primary_state(code, st)
        return {"ok": True, "code": code, "primary_state": st,
                "label": primary_source_label(st),
                "reason": reason}

    # ---------------- 对账（实际积累 / 诊断回溯） ----------------
    def _external_by_date(self, code: str) -> dict[str, dict]:
        try:
            df = load_external_history(self._lake_obj(), code)
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取外部指数历史失败 [%s]: %s", code, exc)
            df = None
        out: dict[str, dict] = {}
        if df is None or df.empty or "date" not in df.columns:
            return out
        for rec in df.to_dict("records"):
            day = _clean_date(rec.get("date"))
            if len(day) == 10:
                out[day] = dict(rec)
        return out

    def _compare_rows(self, calc_rows: pd.DataFrame | list[dict],
                      ref_by_date: dict[str, dict], *,
                      diagnostic: bool = False) -> list[dict]:
        records = []
        rows = (calc_rows.to_dict("records") if isinstance(calc_rows, pd.DataFrame)
                else list(calc_rows or []))
        for calc in rows:
            day = _clean_date(calc.get("date"))
            ref = ref_by_date.get(day)
            if not ref:
                continue
            cmp = compare_index_snapshot(calc, ref)
            cmp["diagnostic"] = bool(diagnostic)
            records.append(cmp)
        records.sort(key=lambda r: str(r.get("date") or ""))
        return records

    def audit(self, code: str, *, asof=None, lookback_days: int = 0,
              record: bool = True, min_days: int = MIN_SWITCH_DAYS) -> dict:
        """对账。

        - `lookback_days=0`：读取/记录实际每日自算历史并与外部底稿逐日对账（可计入切换门槛）；
        - `lookback_days>0`：用**当前成分权重**回溯最近 N 个交易日做诊断校验（不计入门槛、
          不写入产品自算历史；明确标注 `diagnostic=True`）。
        """
        code = str(code or "").strip()
        ref_by_date = self._external_by_date(code)
        diagnostic = int(lookback_days or 0) > 0
        record_result = None
        if diagnostic:
            n = max(1, int(lookback_days))
            end = _clean_date(asof) or (max(ref_by_date) if ref_by_date else "")
            dates = sorted(d for d in ref_by_date if (not end or d <= end))[-n:]
            constituents = self.load_constituents(code)
            calc_rows = []
            for day in dates:
                snap = self.compute_snapshot(code, day, constituents=constituents)
                calc_rows.append(snap)
            records = self._compare_rows(calc_rows, ref_by_date, diagnostic=True)
        else:
            if record:
                record_result = self.record_snapshot(code, asof)
            hist = self.load_history(code)
            records = self._compare_rows(hist, ref_by_date, diagnostic=False)
        summary = summarize_index_audit(records, min_days=min_days)
        if diagnostic:
            summary["switch_ready"] = False
            summary["manual_confirmation_required"] = True
            summary.setdefault("warnings", []).append(
                "diagnostic_static_weights：静态当前权重回溯仅用于试点校验，不计入连续交易日门槛")
            decision = switch_decision(summary)
            decision["ready"] = False
            decision["recommended_primary_source"] = "external"
            decision["reason"] = "诊断回溯不计入主源切换门槛；保持外部源为主，等待实际每日积累"
            primary_state = None
        else:
            primary_state = self.update_primary_state(code, summary, records)
            decision = switch_decision(summary, primary_state)
        return {
            "code": code,
            "asof": _clean_date(asof),
            "diagnostic": diagnostic,
            "lookback_days": int(lookback_days or 0),
            "record_result": record_result,
            "external_days": len(ref_by_date),
            "record_count": len(records),
            "records": records,
            "summary": summary,
            "switch_decision": decision,
            "primary_state": primary_state,
            "primary_source_label": (primary_source_label(primary_state)
                                     if primary_state is not None else ""),
        }
