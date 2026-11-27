# data/roster_sync.py
"""花名册同步的**唯一入口**（app 内一键按钮 / 运维脚本共用 · ★1.70 / §11.5-125）。

【为什么必须收成一个门面】
  花名册（`market_symbols` = 全市场 A 股 + 期货的"代码→名称"对照表）是"**按名字搜标的**"的前提。
  新机器上它**天然是空的** ⇒ 行情工作台/回测页"按名字搜"全部落空。此前同步动作只存在于
  `scripts/sync_roster.py`（**命令行 = 新用户门槛**：他连该跑哪个脚本都不知道）。
  收进门面后：① 脚本 = 薄壳；② app 内可给"一键同步"（新用户第一次的出口）；
  ③ **数量安全闸只有一份** —— 半份名单覆盖整表会让名称大面积丢失且无法自愈（§9-G）。

【纪律】本模块是 data 层：不碰 Qt、不碰控件；UI 侧一律经 `ui/workers.RosterSyncWorker` 调它。
"""
from __future__ import annotations

import logging
import time

import pandas as pd

from core.database import DatabaseManager
from data.akshare_feed import AkShareFeed
from data.net_env import apply as _apply_net

logger = logging.getLogger(__name__)

# ★数量安全闸：A 股正常规模 4500~5500；低于此一律判"残缺名单"，**拒绝覆写**。
#   为什么不能只判"空"：官方三源里若只成功两家（例如上交所被拒），照样会拿残缺名单覆盖整表。
MIN_A_SHARE_ROWS = 3000
# 场内 ETF+LOF 实测约 2100 条；低于此判残缺，**只 UPSERT 也不拿残缺名单冲掉旧行**。
MIN_FUND_ROWS = 1500
# 期货主连实测 84 个；低于 30 判残缺。品种会新增，所以只设下限、不设上限、不做白名单。
MIN_FUTURE_MAIN_ROWS = 30


def merge_snapshot_symbols(df) -> int:
    """把当天全市场快照里的新代码增量并入花名册（不删旧；供日更自动发现新股）。"""
    try:
        from core.database import DatabaseManager
        return int(DatabaseManager().merge_market_roster(df))
    except Exception as e:  # noqa: BLE001 —— 名单增量失败不拖垮日更
        logger.warning("快照新股并入花名册失败: %s", e)
        return 0


def sync_fund_roster() -> dict:
    """拉取并**UPSERT**场内 ETF/LOF 名册 ⇒ 报告 dict（绝不抛）。

    与股票花名册分表：`fund_symbols`；只增改不删除，残缺名单不写库。
    """
    _apply_net()
    t0 = time.time()
    try:
        df = AkShareFeed.fetch_fund_roster()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"基金名单拉取异常：{type(e).__name__}: {e}",
                "elapsed": time.time() - t0, "etf": 0, "lof": 0, "fund_total": 0}
    total = 0 if df is None else len(df)
    if total < MIN_FUND_ROWS:
        return {"ok": False,
                "reason": f"基金名单只有 {total} 条（正常 2000+）⇒ 已中止入库，旧名册保持原样",
                "elapsed": time.time() - t0, "etf": 0, "lof": 0, "fund_total": total}
    n_etf = int((df["kind"] == "etf").sum()) if "kind" in df.columns else 0
    n_lof = int((df["kind"] == "lof").sum()) if "kind" in df.columns else 0
    try:
        DatabaseManager().update_fund_roster(df)
    except Exception as e:  # noqa: BLE001 —— 基金名册失败不拖垮股票名册
        return {"ok": False, "reason": f"基金名册入库失败：{type(e).__name__}: {e}",
                "elapsed": time.time() - t0,
                "etf": n_etf, "lof": n_lof, "fund_total": total}
    logger.info("场内基金名册已同步：ETF %d + LOF %d = %d 条", n_etf, n_lof, total)
    return {"ok": True, "reason": "", "elapsed": time.time() - t0,
            "etf": n_etf, "lof": n_lof, "fund_total": total}


def sync_futures_roster(include_contracts: bool = True) -> dict:
    """动态刷新期货主连/合约名册；返回报告 dict（**绝不抛**）。

    `main_symbols` 直接供批量下载使用 —— 每次下载前刷新，交易所新上的品种
    （例如氢氧化锂 LI0）无需改代码即可进入下载清单。
    """
    _apply_net()
    t0 = time.time()
    try:
        df = AkShareFeed.fetch_futures_roster(include_contracts=include_contracts)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"期货名单拉取异常：{type(e).__name__}: {e}",
                "elapsed": time.time() - t0, "futures": 0, "futures_main": 0,
                "futures_contract": 0, "main_symbols": []}
    total = 0 if df is None else len(df)
    main = df[df["kind"] == "main"] if df is not None and "kind" in df.columns else pd.DataFrame()
    n_main = len(main)
    n_contract = total - n_main
    if n_main < MIN_FUTURE_MAIN_ROWS:
        return {"ok": False,
                "reason": f"期货主连只有 {n_main} 个（正常 30+）⇒ 已中止入库，旧名册保持原样",
                "elapsed": time.time() - t0, "futures": total,
                "futures_main": n_main, "futures_contract": n_contract,
                "main_symbols": []}
    try:
        DatabaseManager().update_futures_roster(df)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"期货名册入库失败：{type(e).__name__}: {e}",
                "elapsed": time.time() - t0, "futures": total,
                "futures_main": n_main, "futures_contract": n_contract,
                "main_symbols": []}
    logger.info("期货名册已同步：主连 %d + 合约 %d = %d 条", n_main, n_contract, total)
    return {"ok": True, "reason": "", "elapsed": time.time() - t0,
            "futures": total, "futures_main": n_main,
            "futures_contract": n_contract,
            "main_symbols": sorted(main["symbol"].astype(str).str.upper().tolist())}


def sync_roster() -> dict:
    """拉取并**覆写**花名册 ⇒ 返回报告 dict（**绝不抛**；失败在 `ok=False` + `reason` 里说清）。

    报告字段：`ok` / `reason` / `elapsed` / `a_share` / `futures` / `total`。
    ⚠ `ok=False` ⇒ **数据库一个字节都没动**（调用方据此如实回执，绝不假装成功）。
    """
    _apply_net()                     # 网络策略（IPv4 优先 + requests 层硬超时）—— 脚本与按钮同一套
    t0 = time.time()
    df_a = AkShareFeed.fetch_a_share_roster()
    df_f = AkShareFeed.fetch_futures_roster()
    n_a = 0 if df_a is None else len(df_a)
    n_f = 0 if df_f is None else len(df_f)
    n_f_main = (int((df_f["kind"].astype(str) == "main").sum())
                if df_f is not None and "kind" in df_f.columns else 0)

    if n_a == 0 or n_f == 0:
        missing = "、".join(name for name, n in (("A股", n_a), ("期货", n_f)) if n == 0)
        return {"ok": False, "reason": f"{missing}名单为空（疑似断网或接口变更）"
                                       f"⇒ 已中止入库，既有花名册保持原样",
                "elapsed": time.time() - t0, "a_share": n_a, "futures": n_f, "total": 0}

    if n_a < MIN_A_SHARE_ROWS:
        return {"ok": False, "reason": f"A股名单只有 {n_a} 条（正常 4500+）"
                                       f"⇒ 判为残缺名单，已中止入库，既有花名册保持原样",
                "elapsed": time.time() - t0, "a_share": n_a, "futures": n_f, "total": 0}
    if n_f_main < MIN_FUTURE_MAIN_ROWS:
        return {"ok": False, "reason": f"期货主连只有 {n_f_main} 个（正常 30+）"
                                       f"⇒ 判为残缺名单，已中止入库，既有花名册保持原样",
                "elapsed": time.time() - t0, "a_share": n_a,
                "futures": n_f, "futures_main": n_f_main, "total": 0}

    # 股票与期货分表：A 股表不再混入期货，期货主连/合约独立保存。
    DatabaseManager().update_market_roster(df_a)
    DatabaseManager().update_futures_roster(df_f)
    total = n_a + n_f
    logger.info(f"花名册已同步：A股 {n_a} + 期货 {n_f}（主连 {n_f_main}）= {total} 条")

    # 基金名册是**附加成功项**：失败只记字段，不把股票花名册判失败。
    fund_rep = sync_fund_roster()
    if not fund_rep.get("ok"):
        logger.warning("场内基金名册同步失败（股票花名册不受影响）: %s",
                       fund_rep.get("reason"))
    return {"ok": True, "reason": "", "elapsed": time.time() - t0,
            "a_share": n_a, "futures": n_f, "futures_main": n_f_main,
            "futures_contract": max(0, n_f - n_f_main), "total": total,
            "fund_ok": bool(fund_rep.get("ok")),
            "etf": int(fund_rep.get("etf", 0) or 0),
            "lof": int(fund_rep.get("lof", 0) or 0),
            "fund_total": int(fund_rep.get("fund_total", 0) or 0),
            "fund_reason": str(fund_rep.get("reason") or "")}
