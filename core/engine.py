# core/engine.py
import pandas as pd
from models.trade import TradeRecord
from core.database import DatabaseManager
from data.data_feed import (
    detect_coverage_gaps,
    legs_from_payload,
    parse_cfmmc_files,
)
from config import settings
from data.asset_codes import normalize_code
from data.futures import normalize_future_symbol, parse_future_symbol


class DataEngine:
    """
    中央数据引擎 (内存状态 + DB 报告的协调者)。

    【架构纪律】本类是对 UI 层暴露的唯一数据门面：
    UI 不直接触碰 SQL，引擎负责把数据库事实反馈成清晰的布尔/统计结果。
    """
    def __init__(self):
        self.db = DatabaseManager()
        self.df = pd.DataFrame()
        self.strategies = [settings.DEFAULT_STRATEGY]
        
        self.reload_data()

    def reload_data(self):
        """全量重载业务数据，并按交易时间重建连续索引 (UI 依赖该索引定位记录)"""
        self.df = self.db.load_all_trades()
        self.strategies = [settings.DEFAULT_STRATEGY]
        if self.df.empty:
            return

        self.df = self.df.sort_values(by='trade_time').reset_index(drop=True)
        
        discovered = self.df['strategy_tag'].dropna().unique().tolist()
        self.strategies += [
            st for st in discovered 
            if st != settings.DEFAULT_STRATEGY and st not in self.strategies
        ]

    def add_trades(self, trades: list[TradeRecord]) -> dict:
        """接收新数据并交由 DB 处理，返回插入统计报告"""
        if not trades: 
            return {'total': 0, 'inserted': 0, 'ignored': 0}
            
        stats_report = self.db.insert_trades(trades)
        
        # 只有在真正有新增数据时，才触发耗时的全体数据重载
        if stats_report['inserted'] > 0:
            self.reload_data()
            
        return stats_report

    # ==========================================
    # CFMMC 交割单导入全流程 (Import Pipeline)
    # ==========================================
    def parse_cfmmc(self, file_paths) -> dict:
        """
        解析交割单（耗时步骤，请放在 QThread 中执行）。

        会自动载入历史上未平仓的持仓腿一并参与 FIFO，
        因此分月导入时上月末的仓位能无缝延续到本月。
        """
        payload = self.db.load_open_legs()
        initial_legs = legs_from_payload(payload.to_dict('records')) if not payload.empty else []
        return parse_cfmmc_files(file_paths, initial_legs)

    def commit_cfmmc(self, result: dict) -> dict:
        """
        把解析结果落库（轻量步骤，在 UI 主线程执行以避免多线程写库）：
          防重入库 → 结转最新持仓 → 月度覆盖登记 → 漏月检测

        【架构纪律】UI 层只调用 parse_cfmmc / commit_cfmmc，绝不直接触碰 SQL。
        【顺序无关】文件在解析阶段已按全局时间重新排序，
        因此"分月多次导入"与"一次性导入"的结果完全一致。
        """
        stats = self.add_trades(result['trades'])

        # 结转本次导入结束后的最新未平持仓（按账户分组全量覆写，天然幂等）
        by_account: dict[str, list] = {}
        for leg in result['open_legs']:
            by_account.setdefault(leg['account'], []).append(leg)
        for account, legs in by_account.items():
            self.db.replace_open_legs(account, legs)

        # 登记月度覆盖，供漏月检测使用
        for item in result['coverage']:
            self.db.upsert_coverage(item)

        gaps = detect_coverage_gaps(result['coverage'], self.db.load_gaps())

        return {'stats': stats, 'report': result['report'], 'gaps': gaps}

    # ==========================================
    # 花名册门面 (Roster Facade)
    # 【纪律】UI 一律经 DataEngine 检索标的，不许直接碰 DatabaseManager (§9-H)
    # ==========================================
    def search_symbol(self, keyword: str) -> pd.DataFrame:
        """模糊检索代码 / 名称，返回 [symbol, name]"""
        return self.db.search_symbol(keyword)

    def list_stock_symbols(self) -> list[str]:
        """全量 A 股代码列表（纯 6 位数字），供"全市场预下载"使用。

        花名册为空时返回空列表 —— 上层必须据此提示用户先跑 scripts/sync_roster.py，
        绝不能拿空列表去发起批量下载。
        """
        try:
            df = self.db.load_roster()
        except Exception:
            return []
        if df is None or df.empty or 'symbol' not in df.columns:
            return []
        return sorted({
            str(s).strip() for s in df['symbol'].dropna()
            if str(s).strip().isdigit() and len(str(s).strip()) == 6
        })

    def roster_names(self) -> dict:
        """全量 `代码 → 名称` 映射（供扫描 / 批量展示结果行用）。

        ⚠ UI 不许直接碰 DatabaseManager（§9-H）—— 要名字就走这个门面。
        花名册为空 / 读不出来 ⇒ 返回空 dict（上层按"没名字"展示，**绝不抛**）。
        """
        try:
            df = self.db.load_roster()
        except Exception:  # noqa: BLE001
            return {}
        if df is None or df.empty or 'symbol' not in df.columns:
            return {}
        # ★2.03 / ARCH-PERF P0-2：**向量化**（旧版 `iterrows` 每次取名字都全表遍历，
        #   启动期实测 15,055 次）。语义：symbol 去空白后非空才入表；name 缺/NaN ⇒ ''。
        sym = df['symbol'].astype('string').str.strip()
        if 'name' in df.columns:
            name = df['name'].astype('string').fillna('').str.strip()
        else:
            name = pd.Series('', index=df.index, dtype='string')
        mask = sym.notna() & sym.ne('')
        # ★2.30：花名册重复行时**非空名称优先**（空名称不再覆盖已有名字）
        tmp = pd.DataFrame({"symbol": sym[mask].to_numpy(),
                            "name": name[mask].to_numpy()})
        tmp["_empty"] = tmp["name"].eq("").astype(int)
        tmp = tmp.sort_values("_empty", kind="stable").drop_duplicates(
            "symbol", keep="first")
        return dict(zip(tmp["symbol"].tolist(), tmp["name"].tolist()))

    def list_fund_symbols(self) -> list[str]:
        """全量场内基金代码（6 位），供批量下载/组合入口使用。"""
        try:
            df = self.db.load_fund_roster()
        except Exception:  # noqa: BLE001
            return []
        if df is None or df.empty or 'symbol' not in df.columns:
            return []
        return sorted({
            str(s).strip() for s in df['symbol'].dropna()
            if str(s).strip().isdigit() and len(str(s).strip()) == 6
        })

    def fund_names(self) -> dict:
        """全量 `基金代码 → 名称` 映射；读不出来回空 dict。"""
        try:
            df = self.db.load_fund_roster()
        except Exception:  # noqa: BLE001
            return {}
        if df is None or df.empty or 'symbol' not in df.columns:
            return {}
        sym = df['symbol'].astype('string').str.strip()
        if 'name' in df.columns:
            name = df['name'].astype('string').fillna('').str.strip()
        else:
            name = pd.Series('', index=df.index, dtype='string')
        mask = sym.notna() & sym.ne('')
        tmp = pd.DataFrame({"symbol": sym[mask].to_numpy(),
                            "name": name[mask].to_numpy()})
        tmp["_empty"] = tmp["name"].eq("").astype(int)
        tmp = tmp.sort_values("_empty", kind="stable").drop_duplicates(
            "symbol", keep="first")
        return dict(zip(tmp["symbol"].tolist(), tmp["name"].tolist()))

    def search_fund_symbol(self, keyword: str) -> pd.DataFrame:
        """基金代码/名称检索；与股票检索分离，避免混入全 A 名单。"""
        return self.db.search_fund_symbol(keyword)

    def list_futures_symbols(self, kind: str = "main") -> list[str]:
        """期货代码列表（默认只主连）；供批量下载与行情页使用。"""
        try:
            df = self.db.load_futures_roster()
        except Exception:  # noqa: BLE001
            return []
        if df is None or df.empty or "symbol" not in df.columns:
            return []
        want = str(kind or "").strip().lower()
        if want and "kind" in df.columns:
            df = df[df["kind"].astype(str).str.lower() == want]
        return sorted({str(s).strip().upper() for s in df["symbol"].dropna()
                       if parse_future_symbol(s) is not None})

    def future_names(self) -> dict:
        """期货 `代码 → 名称` 映射；读不出来回空 dict。"""
        try:
            df = self.db.load_futures_roster()
        except Exception:  # noqa: BLE001
            return {}
        if df is None or df.empty or "symbol" not in df.columns:
            return {}
        sym = df["symbol"].astype("string").str.strip().str.upper()
        name = (df["name"].astype("string").fillna("").str.strip()
                if "name" in df.columns else pd.Series("", index=df.index, dtype="string"))
        mask = sym.notna() & sym.ne("")
        return dict(zip(sym[mask].tolist(), name[mask].tolist()))

    def search_futures_symbol(self, keyword: str) -> pd.DataFrame:
        """期货主连/合约检索；主连优先。"""
        return self.db.search_futures_symbol(keyword)

    def resolve_symbol(self, keyword: str) -> dict | None:
        """按**精确代码**或名称解析股票/场内基金 ⇒ `{symbol,name,asset_type,kind}`。

        代码必须命中 `market_symbols` 或 `fund_symbols`，否则返回 None ——
        组合编辑用它拦住"随便输一个 6 位数字就能加"的假代码。
        名称检索仍先股票、后基金，返回第一条。
        """
        def _name(row) -> str:
            value = row.get("name")
            return "" if pd.isna(value) else str(value).strip()

        kw = str(keyword or "").strip()
        if not kw:
            return None
        code = normalize_code(kw)
        if code is not None:
            for loader, asset_type in ((self.db.load_roster, "stock"),
                                       (self.db.load_fund_roster, "fund")):
                try:
                    df = loader()
                except Exception:                    # noqa: BLE001
                    continue
                if df is None or df.empty or "symbol" not in df.columns:
                    continue
                hit = df[df["symbol"].astype(str).str.strip() == code]
                if hit.empty:
                    continue
                row = hit.iloc[0]
                kind = ""
                if "kind" in hit.columns:
                    kind = "" if pd.isna(row.get("kind")) else str(row.get("kind")).strip()
                return {"symbol": code, "name": _name(row),
                        "asset_type": asset_type, "kind": kind}
            return None

        future_code = normalize_future_symbol(kw)
        if future_code is not None:
            try:
                fdf = self.db.load_futures_roster()
            except Exception:                        # noqa: BLE001
                fdf = None
            if fdf is not None and not fdf.empty and "symbol" in fdf.columns:
                hit = fdf[fdf["symbol"].astype(str).str.upper() == future_code]
                if not hit.empty:
                    row = hit.iloc[0]
                    kind = "" if pd.isna(row.get("kind")) else str(row.get("kind")).strip()
                    return {"symbol": future_code, "name": _name(row),
                            "asset_type": "future", "kind": kind}

        for finder, asset_type in ((self.search_symbol, "stock"),
                                   (self.search_fund_symbol, "fund"),
                                   (self.search_futures_symbol, "future")):
            try:
                hits = finder(kw)
            except Exception:                        # noqa: BLE001
                hits = None
            if hits is not None and not hits.empty:
                row = hits.iloc[0]
                kind = ""
                if "kind" in hits.columns:
                    kind = "" if pd.isna(row.get("kind")) else str(row.get("kind")).strip()
                return {"symbol": str(row.get("symbol") or "").strip(),
                        "name": _name(row), "asset_type": asset_type, "kind": kind}
        return None

    def confirm_coverage_gap(self, account: str, month: str):
        """用户确认某月为"有意跳过"，此后不再重复提醒"""
        self.db.add_gap(account, month)

    def get_orphans(self) -> pd.DataFrame:
        """当前所有待缝合的孤儿单（开仓腿缺失的平仓记录）"""
        return self.db.load_orphans()

    def stitch_orphan_trade(self, internal_id: str, entry_price: float,
                            entry_time=None, entry_fill_time: str = "",
                            extra_commission: float = 0.0) -> bool:
        """手工补录开仓信息，把孤儿单缝合为完整闭环交易"""
        changed = self.db.stitch_orphan(
            internal_id, entry_price, entry_time, entry_fill_time, extra_commission
        )
        if changed > 0:
            self.reload_data()
        return changed > 0

    # ==========================================
    # 删除 / 更新操作
    # 均以数据库受影响行数为准返回布尔结果，供 UI 做精确反馈
    # ==========================================
    def clear_account(self, acc_name: str) -> bool:
        """清空某账户全部流水，返回是否确有数据被删除"""
        deleted = self.db.delete_account(acc_name)
        self.reload_data()
        return deleted > 0

    def delete_strategy(self, st_name: str) -> bool:
        """删除某策略 (其下记录回落为默认策略)，返回是否确有记录被改写"""
        changed = self.db.clear_strategy(st_name, settings.DEFAULT_STRATEGY)
        self.reload_data()
        return changed > 0

    def delete_trade(self, idx: int) -> bool:
        """按当前 DataFrame 行索引删除单笔记录"""
        if self.df.empty or idx not in self.df.index:
            return False
        
        # 通过 internal_id 定位删除，杜绝索引漂移误删
        internal_id = self.df.at[idx, 'internal_id']
        deleted = self.db.delete_trade(internal_id)
        self.reload_data()
        return deleted > 0
        
    def update_trade_strategy(self, idx: int, new_st: str):
        """修改某笔记录的策略分类"""
        if self.df.empty or idx not in self.df.index:
            return
        
        internal_id = self.df.at[idx, 'internal_id']
        self.db.update_strategy(internal_id, new_st)
        self.reload_data()

    def update_trade_review(self, idx: int, reason: str, reflection: str, paths: str):
        """保存某笔记录的复盘文字与截图路径"""
        if self.df.empty or idx not in self.df.index:
            return
        
        internal_id = self.df.at[idx, 'internal_id']
        self.db.update_review(internal_id, reason, reflection, paths)
        self.reload_data()
