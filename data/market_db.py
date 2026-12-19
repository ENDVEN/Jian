# data/market_db.py
import os
import logging
import threading
from datetime import datetime

import pandas as pd
import pyarrow.parquet as pq

from config import settings
from data.asset_codes import is_fund_code
from data.etf_adjust import (delete_etf_adjust_meta, read_etf_adjust_meta,
                             write_etf_adjust_meta)
from data.futures import is_future_code

logger = logging.getLogger(__name__)

class DataLakeManager:
    """
    工业级数据湖管家 (Enterprise Data Lake Manager)。
    采用“分区治理”理念，完美应对未来无限量、多维度的金融数据扩容需求。
    """
    def __init__(self):
        # 湖区根目录
        self.lake_root = os.path.join(settings.USER_DATA_DIR, "data_lake")
        
        # ==========================================
        # 核心架构：预先规划的未来无限扩容数据区 (Zones)
        # ==========================================
        self.zones = {
            # 1. 核心量价区 (Time-Series)
            "kline_daily": os.path.join(self.lake_root, "kline", "daily"),       # 股票/期货日线 (前复权)
            # ★v6.13/P8 复权切换：同一批标的的**不复权**日线单独一个分区。
            # 【为什么另存分区而不是加一列】前复权数据会随除权**整体漂移**、不复权不会，
            # 两者永远无法互相推导；放同一个文件里就只能"二选一覆盖"（切一次复权重下一遍全历史）。
            # 分区隔离还能让用户在「数据管理」里单独查看/删除其中一份（数据主权）。
            "kline_daily_raw": os.path.join(self.lake_root, "kline", "daily_raw"),
            # ★2.12 / ETF-LOF P1-1：场内 ETF/LOF 独立分区（不复用股票日线）。
            "etf_daily": os.path.join(self.lake_root, "etf", "daily"),
            # ★2.30 / ETF-FLOW-TOPIC P0：ETF 份额与净值事实（与价格口径分开）。
            "etf_share_daily": os.path.join(self.lake_root, "etf", "share_daily"),
            # ★2.15 / P4-4：期货主连/具体合约独立分区，无复权，不混 A 股。
            "futures_daily": os.path.join(self.lake_root, "futures", "daily"),
            "kline_min": os.path.join(self.lake_root, "kline", "minute"),        # 未来预留：高频分时
            
            # 2. 宏观与指数区 (Macro & Indexes)
            "index_daily": os.path.join(self.lake_root, "macro", "index"),       # 宽基指数、申万行业指数
            # ★2.43 / INDEX-VALUATION：指数估值快照（当前 190 只指数，单文件 snapshot）
            "index_valuation": os.path.join(self.lake_root, "index", "valuation"),
            # ★2.44 / 阶段 A：指数估值本地历史（每只指数一份 parquet，按日追加）
            "index_valuation_history": os.path.join(self.lake_root, "index", "valuation_history"),
            "macro_eco": os.path.join(self.lake_root, "macro", "economy"),       # 宏观经济(CPI, M2, 社融等)
            # ★2.57 / RESCUE-MONITOR P0：两融账户统计（市场平均维持担保比例，单文件市场级时序）
            "margin_daily": os.path.join(self.lake_root, "macro", "margin"),
            
            # 3. 财务与基本面区 (Fundamentals)
            "fin_report": os.path.join(self.lake_root, "fundamentals", "report"),# 财报(资产负债表, 利润表, 现金流表)
            "valuation": os.path.join(self.lake_root, "fundamentals", "value"),  # 每日估值(PE, PB, PS, 股息率)
            # ★2.51 / INDEX-VALUATION S3：A 股分红送转事件底稿（常规巨潮 / 可选同花顺）
            "dividend_event": os.path.join(self.lake_root, "fundamentals", "dividends"),
            # ★2.52 / INDEX-VALUATION S3 收尾：组合本地自算估值历史（从启用日起按日积累）
            "portfolio_valuation_self": os.path.join(
                self.lake_root, "fundamentals", "portfolio_self_valuation"),
            # ★2.47 / INDEX-VALUATION 阶段 B：本地个股自算估值历史（从启用日起按日积累）
            "stock_valuation_self": os.path.join(self.lake_root, "fundamentals", "self_valuation"),
            # ★2.49 / INDEX-VALUATION 阶段 C：国内指数本地自算历史（从启用日按日积累）
            "index_valuation_self": os.path.join(self.lake_root, "index", "valuation_self"),
            
            # 4. 另类特色数据区 (Alternative)
            "sentiment": os.path.join(self.lake_root, "alternative", "sent"),    # 市场情绪、资金流向、龙虎榜
            "hot_topic": os.path.join(self.lake_root, "alternative", "hot")      # 东方财富/同花顺热度榜
        }
        
        # 启动时自动建立所有湖区的基础设施
        for path in self.zones.values():
            os.makedirs(path, exist_ok=True)

    def _get_filepath(self, zone: str, filename: str) -> str:
        """精准路由到指定的存储湖区"""
        if zone not in self.zones:
            raise ValueError(f"架构错误：未注册的存储区 '{zone}'。请先在 init 中规划！")
        return os.path.join(self.zones[zone], f"{filename}.parquet")

    @staticmethod
    def daily_zone_for(symbol: str, asset_type: str = "") -> str:
        """日线分区**唯一路由**：股票 → `kline_daily`，场内基金 → `etf_daily`。

        `asset_type` 显式给出时以它为准（"etf"/"fund"/"lof"）；为空才按代码段判断。
        这样数据管理/下载入口可先用名单确认资产类型，不靠猜。
        """
        kind = str(asset_type or "").strip().lower()
        if kind in ("etf", "fund", "lof") or (not kind and is_fund_code(symbol)):
            return "etf_daily"
        if kind in ("future", "futures") or (not kind and is_future_code(symbol)):
            return "futures_daily"
        return "kline_daily"

    def load_daily(self, symbol: str, asset_type: str = "") -> pd.DataFrame:
        """按资产类型读日线（股票 / 场内基金 / 期货各走独立分区）—— 统一读口。"""
        return self.load_data(self.daily_zone_for(symbol, asset_type), symbol)

    def etf_adjust_meta(self, symbol: str) -> dict:
        """读某只 ETF 的前复权元数据（缺失/坏文件 ⇒ 空 dict）。"""
        return read_etf_adjust_meta(self.zones["etf_daily"], symbol)

    def save_etf_adjust_meta(self, symbol: str, meta: dict) -> bool:
        """原子写 ETF 前复权元数据；失败不影响行情文件。"""
        return write_etf_adjust_meta(self.zones["etf_daily"], symbol, meta)

    def save_data(self, zone: str, filename: str, df: pd.DataFrame) -> bool:
        """
        通用极速落盘接口（★2.11：**同目录临时文件 + os.replace 原子替换**）。
        例如：save_data("kline_daily", "600519", df)
             save_data("valuation", "600519", df)

        旧版直接覆盖目标文件，进程被强杀/断电会留下半截 parquet，
        而 load_data 读失败静默回空表 ⇒ 用户历史被当"没有"。
        """
        if df is None or df.empty:
            return False
        # ★2.12 / P1-8 护栏：场内基金绝不允许再写进股票日线分区。
        #   旧云端同步曾把 510300 同时写进 kline_daily 与 kline_daily_raw，
        #   会污染股票清点/扫描；这里在落盘唯一入口直接拒绝。
        if zone in ("kline_daily", "kline_daily_raw") and is_fund_code(filename):
            logger.error("拒绝将场内基金写入股票分区 [%s/%s]；请走 etf_daily", zone, filename)
            return False
        # ★2.15 / P4-4：期货（含主连/合约）同样不得污染股票分区。
        if zone in ("kline_daily", "kline_daily_raw") and is_future_code(filename):
            logger.error("拒绝将期货写入股票分区 [%s/%s]；请走 futures_daily", zone, filename)
            return False
        if zone == "futures_daily" and not is_future_code(filename):
            logger.error("拒绝将非期货代码写入期货分区 [%s/%s]", zone, filename)
            return False

        import tempfile
        filepath = self._get_filepath(zone, filename)
        # 必须同目录：Windows 跨盘符 os.replace 会失败；后缀用 .tmp，
        # 避免 list_zone/inventory/scan_store.data_version 把临时文件当成正式标的。
        fd, tmp = tempfile.mkstemp(prefix=f".{filename}_", suffix=".tmp",
                                   dir=os.path.dirname(filepath))
        os.close(fd)
        try:
            df.to_parquet(tmp, engine='pyarrow', index=False)
            os.replace(tmp, filepath)
            return True
        except Exception as e:
            logger.error(f"数据湖落盘失败 [{zone}/{filename}]: {e}")
            return False
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def file_mtime(self, zone: str, filename: str) -> float:
        """某分区文件的最后修改时间（秒）；不存在 / 未注册分区 ⇒ `0.0`。

        ★1.90：给"**按文件新鲜度失效**"的页面缓存用（组合页补下载日线后必须自动生效，
        否则用户回来看还是旧曲线，以为下载没成功）。只 stat、不读数据行。
        """
        try:
            return float(os.path.getmtime(self._get_filepath(zone, filename)))
        except Exception:                     # noqa: BLE001 —— 未注册/不存在都当"没有"
            return 0.0

    def load_data(self, zone: str, filename: str) -> pd.DataFrame:
        """通用极速加载接口"""
        filepath = self._get_filepath(zone, filename)
        if not os.path.exists(filepath):
            return pd.DataFrame()
            
        try:
            return pd.read_parquet(filepath, engine='pyarrow')
        except Exception as e:
            logger.error(f"数据湖读取失败 [{zone}/{filename}]: {e}")
            return pd.DataFrame()

    def exists(self, zone: str, filename: str) -> bool:
        """
        轻量级存在性探针。
        【性能要点】仅做文件系统检查，绝不触碰 Parquet 实体，
        避免在“判断是否需要联网”时把整个历史文件读进内存。
        """
        return os.path.exists(self._get_filepath(zone, filename))

    def get_latest_date(self, zone: str, filename: str, date_col: str = 'date') -> str:
        """智能增量探测：获取某份数据最近的更新日期"""
        df = self.load_data(zone, filename)
        if df.empty or date_col not in df.columns:
            return "20100101" # 默认从十年前开始拉取
        return pd.to_datetime(df[date_col]).max().strftime("%Y%m%d")

    # ==========================================
    # 清点 / 删除 (v5.8 · §7-A3 数据管理页)
    # ==========================================
    def folder_of(self, zone: str) -> str:
        """该分区在磁盘上的真实目录（供管理页显示路径用）"""
        return self._get_filepath(zone, "").rsplit(os.sep, 1)[0]

    def list_zone(self, zone: str) -> list[str]:
        """列出该分区已缓存的标的名（不含 .parquet 后缀）"""
        folder = self.folder_of(zone)
        if not os.path.isdir(folder):
            return []
        return sorted(
            os.path.splitext(name)[0]
            for name in os.listdir(folder)
            if name.lower().endswith(".parquet")
        )

    def delete_data(self, zone: str, filename: str) -> bool:
        """
        删除单个标的的缓存。

        【Windows 注意】若该文件正被读取（句柄未释放）会抛 PermissionError，
        这里统一捕获为 False 并记日志 —— 上层按"可能被占用"提示用户，
        绝不让一个删除动作把整个管理页搞崩。
        """
        path = self._get_filepath(zone, filename)
        if not os.path.exists(path):
            return False
        try:
            os.remove(path)
            if zone == "etf_daily":
                delete_etf_adjust_meta(self.zones["etf_daily"], filename)
            return True
        except PermissionError:
            logger.error(f"数据湖删除失败（文件被占用）[{zone}/{filename}]")
            return False
        except OSError as e:
            logger.error(f"数据湖删除失败 [{zone}/{filename}]: {e}")
            return False

    def clear_zone(self, zone: str) -> tuple[int, int]:
        """清空整个分区，返回 (成功删除数, 总数)"""
        names = self.list_zone(zone)
        ok = sum(1 for name in names if self.delete_data(zone, name))
        if zone == "etf_daily":
            # 清空时连孤儿 meta 一起收掉（delete_data 已按标的删过一遍）
            folder = self.folder_of(zone)
            try:
                for name in os.listdir(folder):
                    if name.endswith(".meta.json"):
                        os.remove(os.path.join(folder, name))
            except OSError:
                pass
        return ok, len(names)

    def inventory(self, zone: str, with_dates: bool = True) -> list[dict]:
        """
        清点某个分区：每个标的的行数 / 日期范围 / 体积 / 修改时间。

        【性能要点】行数与日期范围一律从 parquet footer 的元数据与列统计里取，
        **不把数据读进内存** —— 全市场 5000+ 个文件也能在秒级扫完。
        """
        folder = self.folder_of(zone)
        items: list[dict] = []
        if not os.path.isdir(folder):
            return items

        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".parquet"):
                continue
            path = os.path.join(folder, name)
            try:
                stat = os.stat(path)
            except OSError:
                continue
            rows, first, last = (0, None, None)
            if with_dates:
                rows, first, last = self._peek(path)
            items.append({
                "name": os.path.splitext(name)[0],
                "rows": rows,
                "first_date": first,
                "last_date": last,
                "bytes": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
        return items

    def zone_stats(self) -> dict:
        """各分区的 (条目数, 字节数) 汇总，供左侧清单显示"""
        stats = {}
        for zone in self.zones:
            folder = self.folder_of(zone)
            count = total = 0
            if os.path.isdir(folder):
                for name in os.listdir(folder):
                    if not name.lower().endswith(".parquet"):
                        continue
                    try:
                        total += os.path.getsize(os.path.join(folder, name))
                        count += 1
                    except OSError:
                        continue
            stats[zone] = {"count": count, "bytes": total}
        return stats

    # ---------------- 内部工具 ----------------
    @staticmethod
    def _peek(path: str) -> tuple[int, str | None, str | None]:
        """只读 parquet footer 取 (行数, 首日, 末日)；任何异常都安全降级为 (0,None,None)"""
        try:
            pf = pq.ParquetFile(path)
            meta = pf.metadata
            rows = meta.num_rows
            names = list(pf.schema_arrow.names)
            if "date" not in names or meta.num_row_groups == 0:
                return rows, None, None

            idx = names.index("date")
            first_rg = meta.row_group(0).column(idx).statistics
            last_rg = meta.row_group(meta.num_row_groups - 1).column(idx).statistics
            first = first_rg.min if (first_rg is not None and first_rg.has_min_max) else None
            last = last_rg.max if (last_rg is not None and last_rg.has_min_max) else None
            return rows, _fmt_day(first), _fmt_day(last)
        except Exception as e:  # noqa: BLE001 —— 清点绝不能因单个坏文件中断
            logger.debug(f"数据湖清点失败，已跳过 [{path}]: {e}")
            return 0, None, None


def _fmt_day(value) -> str | None:
    """把 parquet 统计里的日期值规整成 YYYY-MM-DD；失败返回 None"""
    if value is None:
        return None
    try:
        return pd.to_datetime(value).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return None


# ★2.16 / ARCH-PERF P1-3：数据湖进程内单例。
# 旧版每个页面/服务都 `DataLakeManager()`：每次都重建 12 个路径并 `makedirs`
# （启动构造热点之一）。按 `USER_DATA_DIR` 记住实例；测试切换用户目录时自动重建，
# 不会把临时目录的湖泄漏到下一组测试。
_LAKE = None
_LAKE_ROOT = None
_LAKE_LOCK = threading.Lock()


def get_lake() -> DataLakeManager:
    """取进程级数据湖单例（按用户数据目录隔离，线程安全）。"""
    global _LAKE, _LAKE_ROOT
    root = str(settings.USER_DATA_DIR)
    lake = _LAKE
    if lake is not None and _LAKE_ROOT == root:
        return lake
    with _LAKE_LOCK:
        if _LAKE is None or _LAKE_ROOT != root:
            _LAKE = DataLakeManager()
            _LAKE_ROOT = root
        return _LAKE