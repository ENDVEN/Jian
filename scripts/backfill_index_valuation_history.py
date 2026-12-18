"""指数估值历史回填工具（★2.44 / INDEX-VALUATION 阶段 A · 手动分批运行）。

用途：用参考站历史接口（`/index-valuation/history`）把 190 只指数的 10 年
PE/PB/股息率/ROE/收盘价回填到本地 `index_valuation_history` 分区，作为历史底稿；
之后每日刷新只追加当天一行，外部源短期/长期故障时历史与分位仍在本机。

用法（仓库根目录，默认使用真实用户数据目录 ~/.jian_data）：
    python scripts/backfill_index_valuation_history.py --limit 20
    python scripts/backfill_index_valuation_history.py --codes 000811.CSI,000300.SH
    python scripts/backfill_index_valuation_history.py --limit 20 --offset 20
单只约 4 次请求（约 5~7 秒）；全量 190 只约 20 分钟，建议按 20~30 只分批跑，
跑完一批后可用离线数据包导出/备份。不修改代码/不触碰组合/自选数据。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from data import index_registry  # noqa: E402
from data.index_valuation_history import sanitize_history_cache  # noqa: E402
from data.index_valuation_service import IndexValuationService  # noqa: E402
from data.market_db import get_lake  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="回填指数估值本地历史（阶段 A）")
    parser.add_argument("--limit", type=int, default=20, help="本次最多回填多少只（默认 20）")
    parser.add_argument("--offset", type=int, default=0, help="从注册表第几只开始（默认 0）")
    parser.add_argument("--codes", default="", help="指定代码，逗号分隔（优先于 limit/offset）")
    parser.add_argument("--metrics", default="pe,pb,xilv,roe",
                        help="回填指标，逗号分隔（默认 pe,pb,xilv,roe）")
    parser.add_argument("--years", type=int, default=10, help="历史年数（默认 10）")
    parser.add_argument("--sanitize-cache", action="store_true",
                        help="只清洗本地已有历史文件的极端异常值（不联网），可配合 --codes 指定指数")
    args = parser.parse_args(argv)

    if args.codes.strip():
        codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    else:
        all_codes = [r["code"] for r in index_registry.all_indices()]
        start = max(0, int(args.offset))
        codes = all_codes[start:start + max(1, int(args.limit))]
    if args.sanitize_cache:
        target = codes if args.codes.strip() else None
        res = sanitize_history_cache(get_lake(), codes=target)
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
        return 0 if (res.get("codes", 0) >= 0) else 1
    metrics = tuple(m.strip() for m in args.metrics.split(",") if m.strip()) or ("pe",)

    svc = IndexValuationService()
    t0 = time.time()
    last_report = [0.0]

    def _progress(done: int, total: int, code: str):
        now = time.time()
        if done == total or now - last_report[0] >= 2.0:
            last_report[0] = now
            print(f"[{done}/{total}] {code}  ({now - t0:.1f}s)", flush=True)

    res = svc.backfill_history(codes=codes, metrics=metrics,
                               years=max(1, int(args.years)), progress=_progress)
    print(json.dumps({k: v for k, v in res.items() if k != "failures"},
                     ensure_ascii=False))
    if res.get("failures"):
        print(f"失败 {len(res['failures'])} 项（前 5 条）：", flush=True)
        for item in res["failures"][:5]:
            print("  ", item, flush=True)
    return 0 if res.get("ok_codes", 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
