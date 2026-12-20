"""成本跟踪纯计算单测（★2.53 / ETF-COST-TRACKING P0-P1；全部离线合成数据）。"""
from __future__ import annotations

import unittest

import pandas as pd

from core.etf_cost_metrics import (
    COST_ROUND_RULES, apply_cost_confidence, apply_round_overrides,
    compute_exit_behavior, compute_round_cost,
    detect_pool_rounds, exit_position_vs_history, pool_daily_flow,
    prepare_etf_flow_frame, rounds_from_partition,
)


def _dates(n: int = 90) -> list[str]:
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2025-01-01", periods=n)]


class EtfCostMetricsTest(unittest.TestCase):
    def test_prepare_frame_split_and_fallback(self):
        dates = _dates(4)
        # d1 初始；d2 份额 2 倍/净值 0.5（拆分）；d3 真实净申购；d4 nav 缺失走 close fallback
        frame = pd.DataFrame({
            "date": dates,
            "shares": [1.0e10, 2.0e10, 2.1e10, 2.1e10],
            "nav": [2.0, 1.0, 1.1, None],
            "close": [2.0, 1.0, 1.1, 1.25],
            "amount": [1.0e8, 2.0e8, 2.2e8, 2.44e8],
            "volume": [5.0e7, 1.0e8, 1.1e8, 2.0e8],
        })
        out = prepare_etf_flow_frame(frame, code="510300", index="沪深300")
        self.assertEqual(len(out), 4)
        self.assertTrue(bool(out.loc[1, "split_day"]))
        self.assertAlmostEqual(float(out.loc[1, "split_factor"]), 2.0)
        # 拆分日净申购必须为 0（不能被当成巨额流入/流出）
        self.assertAlmostEqual(float(out.loc[1, "net_sub_yi"]), 0.0)
        self.assertAlmostEqual(float(out.loc[2, "net_sub_yi"]), 11.0)
        self.assertTrue(bool(out.loc[3, "nav_fallback"]))
        self.assertAlmostEqual(float(out.loc[3, "nav_used"]), 1.25)
        self.assertAlmostEqual(float(out.loc[2, "vwap"]), 2.0)
        self.assertAlmostEqual(float(out.loc[3, "vwap"]), 1.22)

    def test_pool_daily_flow_and_round_merge(self):
        dates = _dates(80)
        aum = 1000.0
        cum = []
        # 0->400 (day20) ->300 (day25，回撤 100 = 25% 不关闭) ->600 (day40)
        # ->100 (day55，回撤 500 ≥30% 且 ≥20 日 ⇒ 轮次关闭) ->500（active）
        for i in range(80):
            if i <= 20:
                v = 400.0 * i / 20.0
            elif i <= 25:
                v = 400.0 - 100.0 * (i - 20) / 5.0
            elif i <= 40:
                v = 300.0 + 300.0 * (i - 25) / 15.0
            elif i <= 55:
                v = 600.0 - 500.0 * (i - 40) / 15.0
            elif i <= 70:
                v = 100.0 + 400.0 * (i - 55) / 15.0
            else:
                v = 500.0
            cum.append(v)
        daily = pd.DataFrame({
            "date": dates, "cum_yi": cum,
            "net_sub_yi": pd.Series(cum).diff().fillna(0.0),
            "aum_yi": aum,
        })
        out = detect_pool_rounds(daily, {"round_threshold_pct": 8.0,
                                         "close_ratio": 0.30,
                                         "min_round_days": 20})
        self.assertEqual(out["rule_version"], "etf_cost_rules_v1")
        rounds = out["rounds"]
        self.assertEqual(len(rounds), 2)
        first = rounds[0]
        self.assertTrue(first["completed"])
        self.assertEqual(first["start"], dates[0])
        # 20→25 的 100 亿回撤不足 30% ⇒ 合并；轮次峰值取后续更高峰 day40
        self.assertEqual(first["peak"], dates[40])
        self.assertEqual(first["end"], dates[55])
        self.assertEqual(first["status"], "completed")
        # 合并后 accum = 峰值 600；dist = 600-100 = 500（不是把 20→25 的 100 当轮次）
        self.assertAlmostEqual(first["accum_yi"], 600.0)
        self.assertAlmostEqual(first["dist_yi"], 500.0)
        self.assertAlmostEqual(first["close_ratio_actual"], 500.0 / 600.0, places=3)
        active = rounds[1]
        self.assertFalse(active["completed"])
        self.assertEqual(active["start"], dates[55])
        self.assertEqual(active["status"], "active")
        # 默认规则来自 2018+ 长历史原型
        self.assertEqual(COST_ROUND_RULES["round_threshold_pct"], 8.0)
        self.assertEqual(COST_ROUND_RULES["close_ratio"], 0.30)
        # pool_daily_flow 聚合不填 0 伪造缺失
        p = pool_daily_flow(pd.DataFrame([
            {"date": dates[0], "code": "A", "index": "沪深300", "net_sub_yi": 2.0, "aum_yi": 100.0},
            {"date": dates[0], "code": "B", "index": "中证500", "net_sub_yi": -1.0, "aum_yi": 50.0},
            {"date": dates[1], "code": "A", "index": "沪深300", "net_sub_yi": None, "aum_yi": 100.0},
        ]))
        self.assertEqual(len(p), 2)
        self.assertAlmostEqual(float(p.loc[0, "net_sub_yi"]), 1.0)
        self.assertTrue(pd.isna(p.loc[1, "net_sub_yi"]))
        self.assertAlmostEqual(float(p.loc[0, "cum_yi"]), 1.0)
        self.assertAlmostEqual(float(p.loc[1, "cum_yi"]), 1.0)   # 缺失不改变累计

    def test_round_cost_nav_vwap_and_members(self):
        dates = _dates(5)
        # ETF A：d2 +0.5 亿份@2.0 = 1 亿；d3 +0.4 亿份@2.5 = 1 亿；d4 平；最新 nav 2.4
        a = pd.DataFrame({
            "date": dates, "code": "510300", "index": "沪深300",
            "name": "沪深300ETF华泰柏瑞", "shares": [1.0e9, 1.0e9, 1.05e9, 1.09e9, 1.09e9],
            "nav": [2.0, 2.0, 2.0, 2.5, 2.4],
            "amount": [2.0e8, 2.0e8, 2.05e8, 2.55e8, 2.45e8],
            "volume": [1.0e8, 1.0e8, 1.0e8, 1.0e8, 1.0e8],
        })
        b = pd.DataFrame({
            "date": dates, "code": "510310", "index": "沪深300",
            "name": "沪深300ETF易方达", "shares": [5.0e8] * 5,
            "nav": [3.0] * 5, "amount": [3.0e8] * 5, "volume": [1.0e8] * 5,
        })
        etf_df = pd.concat([
            prepare_etf_flow_frame(a),
            prepare_etf_flow_frame(b),
        ], ignore_index=True)
        rec = {"start": dates[2], "end": dates[4], "completed": False,
               "status": "active", "index": 2, "peak": dates[3]}
        got = compute_round_cost(etf_df, rec)
        self.assertTrue(got["ok"])
        self.assertAlmostEqual(got["net_inflow_yi"], 2.0)
        self.assertAlmostEqual(got["positive_inflow_yi"], 2.0)
        self.assertAlmostEqual(got["current_value_nav_yi"], 2.16)
        self.assertAlmostEqual(got["pnl_nav_yi"], 0.16)
        self.assertAlmostEqual(got["cost_dev_nav"], 0.08)
        # VWAP：units=1/2.05 + 1/2.55；最新 vwap=2.45
        exp_vw = (1.0 / 2.05 + 1.0 / 2.55) * 2.45
        self.assertAlmostEqual(got["current_value_vwap_yi"], exp_vw, places=3)
        self.assertAlmostEqual(got["cost_dev_vwap"], exp_vw / 2.0 - 1.0, places=4)
        self.assertEqual(len(got["groups"]), 1)
        g = got["groups"][0]
        self.assertEqual(g["index_name"], "沪深300")
        self.assertEqual(g["members_total"], 2)
        self.assertEqual(g["members_active"], 1)
        self.assertEqual(g["active_member_codes"], ["510300"])
        etf_a = next(x for x in got["etfs"] if x["code"] == "510300")
        self.assertAlmostEqual(etf_a["cost_nav"], 2.25)
        self.assertAlmostEqual(etf_a["cost_vwap"], 2.30)
        self.assertTrue(etf_a["active"])
        etf_b = next(x for x in got["etfs"] if x["code"] == "510310")
        self.assertFalse(etf_b["active"])
        # as-of 历史截断：只看到 d2 时，不能使用 d3/d4 数据
        rec_cut = {"start": dates[2], "end": dates[3], "completed": True}
        cut = compute_round_cost(etf_df, rec_cut, as_of=dates[2])
        self.assertEqual(cut["end"], dates[2])
        self.assertAlmostEqual(cut["net_inflow_yi"], 1.0)
        self.assertAlmostEqual(cut["current_value_nav_yi"], 1.0)

    def test_exit_behavior_and_position(self):
        dates = _dates(4)
        a = pd.DataFrame({
            "date": dates, "code": "510300", "index": "沪深300",
            "name": "沪深300ETF华泰柏瑞",
            "shares": [1.0e9, 1.0e9, 1.05e9, 1.05e9],
            "nav": [2.0, 2.0, 2.0, 2.4],
            "amount": [2.0e8, 2.0e8, 2.05e8, 2.45e8],
            "volume": [1.0e8] * 4,
        })
        # d2 正流入 1 亿；d3 负流出：份额由 1.05e9 减到 1.0e9（-0.5e8×2.4=-12 亿？）
        # 用更真实的份额变化：1.05e9 -> 1.0416667e9 约 -1 亿；这里直接构造
        a.loc[3, "shares"] = 1.05e9 - (1.0e8 / 2.4)
        etf_df = prepare_etf_flow_frame(a)
        rec = {"start": dates[2], "end": dates[3], "completed": True,
               "status": "completed", "index": 1}
        beh = compute_exit_behavior([rec], etf_df)
        self.assertEqual(beh["n_rounds"], 1)
        self.assertEqual(beh["usable_rounds"], 1)
        self.assertAlmostEqual(beh["median"], 2.4 / 2.0 - 1.0, places=4)
        self.assertAlmostEqual(beh["amount_weighted"], 2.4 / 2.0 - 1.0, places=4)
        self.assertAlmostEqual(beh["vwap_median"], 2.45 / 2.05 - 1.0, places=4)
        self.assertEqual(beh["per_round"][0]["n_etf"], 1)
        # 无配对进出 → 不伪造 0
        empty = compute_exit_behavior([rec], etf_df.assign(net_sub_yi=0.0))
        self.assertEqual(empty["usable_rounds"], 0)
        self.assertIsNone(empty["median"])
        pos = exit_position_vs_history(0.0, beh)
        self.assertEqual(pos["zone"], "尚未接近历史出金区")
        self.assertEqual(pos["sample_n"], 1)
        pos2 = exit_position_vs_history(0.25, beh)
        self.assertEqual(pos2["zone"], "已高于历史出金中位")
        self.assertEqual(pos2["percentile"], 100.0)

    def _conf_frame(self, codes_indexes, explicit_day=20, days=25):
        dates = _dates(days)
        rows = []
        for code, idx in codes_indexes:
            for i, d in enumerate(dates):
                amt = 10.0e8
                net = 0.0
                if i == explicit_day:
                    amt = 25.0e8
                    net = 10.0  # 亿元 → f=0.40、v≈2.5
                rows.append({
                    "date": d, "code": code, "index": idx, "name": code,
                    "net_sub_yi": net, "nav_used": 2.0, "amount": amt,
                    "split_day": False, "nav_fallback": False,
                    "vwap_fallback": False, "aum_yi": 20.0,
                })
        return pd.DataFrame(rows)

    def test_local_evidence_and_share_only_not_swallowed(self):
        # 池内只有 1 只 ETF 且只有它局部大买：不能被池中性吞掉
        df = self._conf_frame([("510300", "沪深300")])
        conf_df = apply_cost_confidence(df)
        out = conf_df.loc[conf_df["date"] == _dates(25)[20]].iloc[0]
        self.assertEqual(out["conf_label"], "局部异动")
        self.assertEqual(out["conf_kind"], "local")
        self.assertGreaterEqual(float(out["conf"]), 0.70)
        self.assertLessEqual(float(out["conf"]), 0.80 + 1e-6)   # 局部封顶
        self.assertFalse(bool(out["conf_group_res"]))
        self.assertFalse(bool(out["conf_pool_res"]))
        # share_only（份额大增但未放量）只进观察，不进核心
        dates = _dates(24)
        base = pd.DataFrame({
            "date": dates, "code": "510300", "index": "沪深300", "name": "A",
            "net_sub_yi": 0.0, "nav_used": 2.0, "amount": 10.0e8,
            "split_day": False, "nav_fallback": False, "vwap_fallback": False,
            "aum_yi": 20.0,
        })
        sp = pd.DataFrame([{
            "date": _dates(25)[-1], "code": "510300", "index": "沪深300",
            "name": "A", "net_sub_yi": 15.0, "nav_used": 2.5,
            "amount": 10.0e8, "split_day": False, "nav_fallback": False,
            "vwap_fallback": False, "aum_yi": 20.0,
        }])
        got = apply_cost_confidence(pd.concat([base, sp], ignore_index=True))
        last = got.iloc[-1]
        self.assertEqual(last["conf_label"], "份额异动待确认")
        self.assertEqual(last["conf_kind"], "low")
        self.assertLess(float(last["conf"]), 0.70)
        # 拆分日 quality=0 → conf=0（不把异常事件算成核心）
        fd = self._conf_frame([("510310", "沪深300")])
        fd.loc[fd["date"] == _dates(25)[20], "split_day"] = True
        fd2 = apply_cost_confidence(fd)
        self.assertAlmostEqual(float(fd2.loc[fd2["date"] == _dates(25)[20], "conf"].iloc[0]), 0.0)

    def test_group_pool_resonance_boost_and_overrides(self):
        # 同组 2 只 + 另一组 1 只同日局部明确 → 组内/全池共振加成
        df = self._conf_frame([
            ("510300", "沪深300"), ("510310", "沪深300"), ("159915", "创业板指"),
        ])
        out = apply_cost_confidence(df)
        day20 = out[out["date"] == _dates(25)[20]]
        first = day20.loc[day20["code"] == "510300"].iloc[0]
        self.assertTrue(bool(first["conf_group_res"]))
        self.assertTrue(bool(first["conf_pool_res"]))
        self.assertEqual(first["conf_label"], "全池确认")
        self.assertGreater(float(first["conf"]), 0.85)
        # 手动覆盖：改第 2 轮起点/终点，同步前一轮终点；非法倒序忽略
        rounds = [
            {"index": 1, "start": "2025-01-01", "end": "2025-02-01", "completed": True},
            {"index": 2, "start": "2025-02-01", "end": "2025-03-01", "completed": False},
        ]
        got = apply_round_overrides(rounds, [{"round_index": 2, "start": "2025-01-15",
                                              "end": "2025-02-25"}])
        self.assertEqual(got[0]["end"], "2025-01-15")
        self.assertEqual(got[1]["start"], "2025-01-15")
        self.assertEqual(got[1]["end"], "2025-02-25")
        self.assertTrue(got[0]["manual"])
        bad = apply_round_overrides(rounds, [{"round_index": 2, "start": "2025-04-01",
                                              "end": "2025-03-01"}])
        self.assertEqual(bad[1]["start"], "2025-02-01")
        self.assertFalse(bad[1].get("manual", False))

    def test_rounds_from_partition_variable_count(self):
        dates = _dates(60)
        daily = pd.DataFrame({
            "date": dates,
            "net_sub_yi": [10.0 if 10 <= i <= 20 else (-8.0 if 30 <= i <= 40 else 0.5)
                           for i in range(60)],
            "aum_yi": [1000.0] * 60,
        })
        daily["cum_yi"] = daily["net_sub_yi"].cumsum()
        part = [
            {"start": dates[0], "end": dates[20]},
            {"start": dates[20], "end": dates[40]},
            {"start": dates[40], "end": dates[59]},
        ]
        out = rounds_from_partition(daily, part)
        rounds = out["rounds"]
        self.assertEqual(len(rounds), 3)
        self.assertEqual([r["index"] for r in rounds], [1, 2, 3])
        self.assertEqual(rounds[0]["start"], dates[0])
        self.assertEqual(rounds[0]["end"], dates[20])
        self.assertTrue(rounds[0]["completed"])
        self.assertTrue(rounds[1]["completed"])
        self.assertEqual(rounds[1]["start"], dates[20])
        self.assertFalse(rounds[2]["completed"])
        self.assertEqual(rounds[2]["status"], "active")
        self.assertTrue(rounds[0]["manual"])
        self.assertEqual(rounds[0]["peak"], dates[20])
        self.assertIn("boundary_confidence", rounds[0])
        self.assertEqual(set(rounds[0]["boundary_factors"]),
                         {"flow_strength", "breadth", "participation", "data_quality"})
        # 有间隙的两段也规整为连续覆盖（轮次数可变、无叠加）
        merged = rounds_from_partition(daily, [
            {"start": dates[0], "end": dates[25]},
            {"start": dates[45], "end": dates[59]},
        ])["rounds"]
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[1]["start"], dates[25])
        self.assertFalse(merged[1]["completed"])
        self.assertEqual(merged[1]["end"], dates[59])
        # 单段即全区间进行中
        single = rounds_from_partition(daily, [{"start": dates[0], "end": dates[59]}])["rounds"]
        self.assertEqual(len(single), 1)
        self.assertEqual(single[0]["status"], "active")

    def test_round_confidence_v2_and_phase_exit(self):
        dates = _dates(7)
        shares = [1.0e9, 1.25e9, 1.4e9, 1.4e9, 1.3e9, 1.2e9, 1.2e9]
        nav = [2.0, 2.0, 2.2, 2.2, 2.6, 2.8, 2.8]
        frame = pd.DataFrame({
            "date": dates, "code": "510300", "index": "沪深300", "name": "沪深300ETF",
            "shares": shares, "nav": nav, "close": nav,
            "amount": [2.0e8] * 7, "volume": [1.0e8] * 7,
        })
        etf_df = prepare_etf_flow_frame(frame)
        etf_df = apply_cost_confidence(etf_df, pool_daily_flow(etf_df))
        rec = {"index": 1, "start": dates[1], "end": dates[6], "peak": dates[3],
               "completed": True, "status": "completed",
               "accum_yi": 8.3, "dist_yi": 5.4}
        got = compute_round_cost(etf_df, rec)
        self.assertTrue(got["ok"])
        self.assertEqual(set(got["conf_factors"]),
                         {"scale", "breadth", "persistence", "quality"})
        self.assertGreaterEqual(got["conf_score"], 60)
        # 出金收益按阶段：建仓阶段正流入均价 → 出货阶段负流出均价
        beh = compute_exit_behavior([rec], etf_df)
        self.assertEqual(beh["usable_rounds"], 1)
        entry = (5.0 * 2.0 + 3.3 * 2.2) / 8.3
        exit_ = (2.6 * 2.6 + 2.8 * 2.8) / 5.4
        self.assertAlmostEqual(beh["median"], exit_ / entry - 1.0, places=4)
        self.assertGreater(beh["median"], 0.25)
        self.assertEqual(beh["per_round"][0]["peak"], dates[3])


def _reference_pool_daily_flow(etf_df) -> pd.DataFrame:
    """旧版逐日循环实现（行为刻画基准，仅测试用；不得在业务代码里调用）。"""
    if etf_df is None or len(etf_df) == 0:
        return pd.DataFrame(columns=[
            "date", "net_sub_yi", "aum_yi", "n_valid", "n_pos", "n_neg",
            "n_groups", "n_groups_pos", "n_groups_neg", "n_groups_total", "cum_yi"])
    df = pd.DataFrame(etf_df).copy()
    if "date" not in df.columns:
        return pd.DataFrame()
    df["date"] = df["date"].map(lambda v: str(v or "").strip().replace("/", "-")[:10])
    if "net_sub_yi" not in df.columns or "aum_yi" not in df.columns:
        return pd.DataFrame()
    rows = []
    for date, g in df.groupby("date", sort=True):
        flow = pd.to_numeric(g["net_sub_yi"], errors="coerce")
        valid = flow.notna()
        aum_vals = pd.to_numeric(g["aum_yi"], errors="coerce").dropna()
        if "index" in g.columns:
            pos_groups = g.loc[valid & (flow > 0), "index"].nunique()
            neg_groups = g.loc[valid & (flow < 0), "index"].nunique()
            total_groups = g.loc[valid, "index"].nunique()
        else:
            pos_groups = neg_groups = total_groups = 0
        rows.append({
            "date": str(date)[:10],
            "net_sub_yi": float(flow[valid].sum()) if valid.any() else None,
            "aum_yi": float(aum_vals.sum()) if len(aum_vals) else None,
            "n_valid": int(valid.sum()),
            "n_pos": int((flow > 0).sum()),
            "n_neg": int((flow < 0).sum()),
            "n_groups": int(pos_groups),
            "n_groups_pos": int(pos_groups),
            "n_groups_neg": int(neg_groups),
            "n_groups_total": int(total_groups),
        })
    out = pd.DataFrame(rows)
    if len(out):
        out["cum_yi"] = out["net_sub_yi"].fillna(0.0).cumsum()
    return out


class PoolDailyFlowEquivalenceTest(unittest.TestCase):
    """★2.59：pool_daily_flow 向量化后与原逐日循环口径逐字段一致。"""

    def test_equals_reference_on_edge_cases(self):
        dates = _dates(4)
        frame = pd.DataFrame([
            {"date": dates[0], "code": "A", "index": "沪深300", "net_sub_yi": 2.0, "aum_yi": 100.0},
            {"date": dates[0], "code": "B", "index": "中证500", "net_sub_yi": -1.0, "aum_yi": 50.0},
            {"date": dates[0], "code": "C", "index": "沪深300", "net_sub_yi": 0.0, "aum_yi": None},
            {"date": dates[1], "code": "A", "index": "沪深300", "net_sub_yi": None, "aum_yi": 100.0},
            {"date": dates[1], "code": "B", "index": None, "net_sub_yi": None, "aum_yi": None},
            {"date": dates[2], "code": "A", "index": "沪深300", "net_sub_yi": -3.5, "aum_yi": 80.0},
            {"date": dates[2], "code": "B", "index": "中证500", "net_sub_yi": -0.5, "aum_yi": 55.0},
            {"date": dates[2], "code": "C", "index": "沪深300", "net_sub_yi": 4.5, "aum_yi": 20.0},
            {"date": dates[3], "code": "A", "index": "沪深300", "net_sub_yi": 0.0, "aum_yi": 0.0},
        ])
        exp = _reference_pool_daily_flow(frame)
        got = pool_daily_flow(frame)
        pd.testing.assert_frame_equal(got.reset_index(drop=True),
                                      exp.reset_index(drop=True),
                                      check_dtype=False, rtol=1e-9, atol=1e-12)
        self.assertEqual(list(got.columns), list(exp.columns))
        # 非标准日期写法（斜杠/带时间）同样规整
        alt = frame.copy()
        alt["date"] = alt["date"] + " 00:00:00"
        alt2 = alt.copy()
        alt2["date"] = alt2["date"].str.replace("-", "/")
        pd.testing.assert_frame_equal(
            pool_daily_flow(alt).reset_index(drop=True),
            pool_daily_flow(alt2).reset_index(drop=True), check_dtype=False)
        # 无 index 列：组数口径为 0
        no_idx = frame.drop(columns=["index"])
        pd.testing.assert_frame_equal(
            pool_daily_flow(no_idx).reset_index(drop=True),
            _reference_pool_daily_flow(no_idx).reset_index(drop=True),
            check_dtype=False, rtol=1e-9, atol=1e-12)
        self.assertTrue((pool_daily_flow(no_idx)[
            ["n_groups", "n_groups_pos", "n_groups_neg", "n_groups_total"]] == 0).all().all())
        # 空/缺列安全
        self.assertTrue(pool_daily_flow(None).empty)
        self.assertTrue(pool_daily_flow(frame.drop(columns=["aum_yi"])).empty)


if __name__ == "__main__":
    unittest.main()
