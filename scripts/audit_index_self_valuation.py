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
    ap.add_argument("--dividend-source", default="auto",
                    choices=("auto", "cninfo", "hithink"),
                    help="分红底稿来源：auto / cninfo / hithink")
    ap.add_argument("--force-dividends", action="store_true",
                    help="忽略 24h 缓存有效期，强制重拉分红事件")
    ap.add_argument("--out", default="", help="完整报告 JSON 输出路径（可选）")
    args = ap.parse_args(argv)

    codes = [c.strip() for c in args.code.replace("，", ",").split(",") if c.strip()]
    svc = IndexValuationSelfService()
    if args.refresh_dividends:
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
