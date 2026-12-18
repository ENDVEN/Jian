"""指数估值自算对账工具（★2.49 / INDEX-VALUATION 阶段 C 试点）。

用法（仓库根目录；默认使用真实用户数据目录 ~/.jian_data）：
    # 记录今日自算快照并审计“实际每日积累”（初始通常只有 1 日，pending）
    py scripts/audit_index_self_valuation.py --code 000811.CSI
    # 试点诊断：用当前成分权重回溯最近 20 个交易日，检查公式/数据覆盖（不计入切换门槛）
    py scripts/audit_index_self_valuation.py --code 000811.CSI --lookback-days 20 --out report.json

说明：
  · 需要本地已有该指数成分股缓存（~/.jian_data/index_detail/constituents/<code>.json）；
  · 自算历史落 `index_valuation_self`（derived，从启用日按日积累），与外部历史底稿
    `index_valuation_history` 分开存储，不混源；
  · `--lookback-days` 是静态当前权重回溯诊断，**不写入**自算历史、不计入“连续 20 交易日”
    主源切换门槛；主源切换仍需实际每日积累 + 人工确认。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from data.dividends import DividendService  # noqa: E402
from data.index_valuation_self import IndexValuationSelfService  # noqa: E402


def _brief(report: dict) -> dict:
    summ = report.get("summary") or {}
    pst = report.get("primary_state") or {}
    return {
        "code": report.get("code"),
        "diagnostic": report.get("diagnostic"),
        "lookback_days": report.get("lookback_days"),
        "asof": report.get("asof"),
        "record_result": (report.get("record_result") or {}).get("status"),
        "external_days": report.get("external_days"),
        "record_count": report.get("record_count"),
        "counts": summ.get("counts"),
        "pe": summ.get("pe"),
        "pb": summ.get("pb"),
        "roe_pp": summ.get("roe_pp"),
        "xilv_pp": summ.get("xilv_pp"),
        "trailing_validated_days": summ.get("trailing_validated_days"),
        "switch_ready": summ.get("switch_ready"),
        "primary_source": pst.get("primary_source"),
        "primary_source_label": report.get("primary_source_label"),
        "switch_date": pst.get("switch_date"),
        "fallback": pst.get("fallback"),
        "fallback_reason": pst.get("fallback_reason"),
        "warnings": summ.get("warnings"),
        "switch_decision": report.get("switch_decision"),
        "sample_records": (report.get("records") or [])[-3:],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="指数估值自算对账（阶段 C 试点）")
    ap.add_argument("--code", default="000811.CSI",
                    help="指数代码（逗号分隔可多个；默认 000811.CSI）")
    ap.add_argument("--asof", default="", help="截止/对账日期 YYYY-MM-DD（默认最新）")
    ap.add_argument("--lookback-days", type=int, default=0,
                    help="静态当前权重回溯最近 N 个交易日诊断（不计入切换门槛）")
    ap.add_argument("--min-days", type=int, default=20, help="主源切换最少连续交易日")
    ap.add_argument("--no-record", action="store_true",
                    help="非诊断模式只读审计，不写入当日自算历史")
    ap.add_argument("--refresh-dividends", action="store_true",
                    help="先刷新涉及成分股的分红底稿（常规巨潮；配置同花顺 Key 时优先同花顺）")
    ap.add_argument("--prepare", action="store_true",
                    help="先自动补齐该指数自算输入：成分股缓存(缺失/过期)/最近6季财报/raw日线/分红底稿（联网）")
    ap.add_argument("--prepare-max-raw", type=int, default=0,
                    help="--prepare 时本次最多补多少只 raw 日线（0=不限；首次大指数建议分批）")
    ap.add_argument("--prepare-max-dividends", type=int, default=0,
                    help="--prepare 时本次最多刷新多少只分红底稿（0=不限）")
    ap.add_argument("--prepare-max-reports", type=int, default=0,
                    help="--prepare 时本次最多补多少个缺失财报季度（0=不限）")
    ap.add_argument("--dividend-source", default="auto",
                    choices=("auto", "cninfo", "hithink"),
                    help="分红底稿来源：auto / cninfo / hithink")
    ap.add_argument("--force-dividends", action="store_true",
                    help="忽略 24h 缓存有效期，强制重拉分红事件")
    ap.add_argument("--confirm-switch", action="store_true",
                    help="人工确认：满足连续达标门槛后把该指数主源切为本地自算（外部转校验/兜底）")
    ap.add_argument("--revert-switch", action="store_true",
                    help="人工回退：把该指数主源切回外部源（并记录切换历史）")
    ap.add_argument("--out", default="", help="完整报告 JSON 输出路径（可选）")
    args = ap.parse_args(argv)

    codes = [c.strip() for c in args.code.replace("，", ",").split(",") if c.strip()]
    svc = IndexValuationSelfService()
    prepared = False
    if args.prepare and codes:
        from data.self_calc_maintenance import SelfCalcMaintenanceService
        maint = SelfCalcMaintenanceService(dividend_prefer=args.dividend_source)
        prep = maint.run(
            codes=codes, fetch_constituents=True, fetch_reports=True,
            fetch_raw=True, refresh_dividends=True,
            force=args.force_dividends,
            max_raw=max(0, int(args.prepare_max_raw)),
            max_dividends=max(0, int(args.prepare_max_dividends)),
            max_reports=max(0, int(args.prepare_max_reports)),
            record_stock_history=False, record_pilot=False, update_meta=False)
        prepared = True
        print(json.dumps({"prepare": prep}, ensure_ascii=False, indent=2,
                         default=str))
    if args.refresh_dividends and not prepared:
        all_const: list[str] = []
        for code in codes:
            for c in svc.load_constituents(code):
                sym = str(c.get("code") or c.get("symbol") or "").strip()
                if sym and sym not in all_const:
                    all_const.append(sym)
        if all_const:
            div_svc = DividendService(prefer=args.dividend_source)
            res = div_svc.refresh_symbols(all_const, force=args.force_dividends)
            print(json.dumps({
                "dividends": res.get("counts"),
                "by_source": res.get("by_source"),
                "failed_samples": [r for r in (res.get("results") or [])
                                   if not r.get("ok") and not r.get("skipped")][:5],
            }, ensure_ascii=False, indent=2))
    reports = []
    for code in codes:
        if args.revert_switch:
            rev = svc.revert_primary(code, reason="用户通过脚本人工回退外部源")
            print(json.dumps({"revert_switch": rev}, ensure_ascii=False, indent=2))
        if args.confirm_switch:
            cres = svc.confirm_switch(
                code, confirm=True, asof=args.asof or None,
                min_days=max(1, int(args.min_days)))
            if not cres.get("ok") and "primary_state" in cres:
                cres = dict(cres, primary_state={
                    k: v for k, v in (cres.get("primary_state") or {}).items()
                    if k != "history"})
            print(json.dumps({"confirm_switch": cres}, ensure_ascii=False,
                             indent=2, default=str))
        rep = svc.audit(code, asof=args.asof or None,
                        lookback_days=max(0, int(args.lookback_days)),
                        record=not args.no_record,
                        min_days=max(1, int(args.min_days)))
        reports.append(rep)
        print(json.dumps(_brief(rep), ensure_ascii=False, indent=2))
    if args.out:
        parent = os.path.dirname(os.path.abspath(args.out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump({"reports": reports}, fh, ensure_ascii=False, indent=2, default=str)
    return 0 if any((r.get("summary") or {}).get("total") for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
