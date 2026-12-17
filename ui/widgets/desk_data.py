# ui/widgets/desk_data.py
"""行情取数与口径（周期 / 复权 / 分钟档位）（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6）。

【职责】回答两个问题并落到数据上：
  ① **该读哪一份**（分区 + 键）—— `_data_zone_and_key` 是**全页唯一入口**，别处禁止自己拼字符串
     （防串档 · §11.5-19）；
  ② **取不到怎么办** —— 湖命中即渲染；没有就转后台 `SingleSyncWorker`（UI 不发网络，§10-3）。

【三种"换视图"的代价不同】
  · 日 ↔ 周/月：**同源**（都是日线就地聚合）⇒ 只重渲染，不重新取数；
  · 进出分钟 / 换分钟档位：数据源与键都不同 ⇒ 必须重新取数（`kline_min` 分区）；
  · 日线 ↔ 不复权：**两份独立数据** ⇒ 重新取数（所以画线不会跟着走，回执要讲清楚）。

【竞态防护（§9-O5）】拉取期间用户可能切了标的/周期/复权 —— 过期结果一律丢弃
（判据 = 标的 + 分区 + 档位**三者同时吻合**）。

【约定】状态留页面：`current_symbol/current_name/current_df/current_period/current_minute/
current_adjust/_period_group/data_lake` 与控件回执，本模块只承载行为。
"""
import pandas as pd
from PyQt6.QtWidgets import QMessageBox

from core.utils import (MINUTE_DEPTH_DAYS, MINUTE_PERIODS, is_minute_period,
                        normalize_period, period_label)
from data.asset_codes import is_fund_code
from data.etf_adjust import etf_adjust_reason_text
from data.futures import is_future_code, normalize_future_symbol, parse_future_symbol
from data.sync_service import (ADJUST_QFQ, ZONE_ETF, ZONE_FUTURES, ZONE_KLINE,
                               ZONE_KLINE_RAW, ZONE_MIN, adjust_label,
                               friendly_fetch_message, minute_key, zone_for_adjust)
from ui.download_jobs import SingleSyncGate, hub_of   # ★1.59/2.11：真源直连（不再经 hub 再导出）
from ui.widgets import symbol_pick            # ★1.70 / §11.5-125：查标的的**唯一口径**（含代码直通）
from ui.workers import SingleSyncWorker

# 一级周期档位：日/周/月/**分钟**（选"分钟"才出现二级档位 —— 参数只在有意义的档位出现，§10-10）
PERIOD_GROUP_MIN = "MIN"
PERIOD_GROUPS = (("D", "日"), ("W", "周"), ("M", "月"), (PERIOD_GROUP_MIN, "分钟"))
# 二级：分钟档位（各自独立取数；深度见 core.utils.MINUTE_DEPTH_DAYS 的实测值）
MINUTE_SEGMENTS = tuple((key, key[:-1]) for key in MINUTE_PERIODS)   # ("5m","5")…
# 老的 `PERIOD_CHOICES` 保留为"由日线聚合的三档"（`_build_control_panel` 已不再用它）
PERIOD_CHOICES = ("D", "W", "M")


class DeskData:
    """取数/同步/周期/复权（页面持状态，本类持行为）。"""

    # 数据体检判据（★v6.23）
    HEALTH_SEAM_RATIO = 50.0     # 接缝后 20 根中位量 / 前 20 根 ≥ 50 倍（或 ≤1/50）视为量纲接缝
    HEALTH_SEAM_WINDOW = 20
    HEALTH_MIN_BARS = 60         # 太短的数据不做体检（免得噪声当结论）
    # ★v1.46：**价格接缝**判据 —— 单日收盘涨跌 ≥ 25% 在交易上不可能（创业板/科创板上限 20%、
    #   主板 10%，ST 5%）⇒ 命中只可能是"除权后前复权历史没重算"或源端异常跳变。
    HEALTH_PRICE_SEAM_RATIO = 0.25

    # ★v6.67（用户拍板）：**「云端同步」一次点齐两个口径** —— "必须同时下载前复权与不复权的数据"。
    #   两份数据**互推不出来**（前复权随除权整体漂移、不复权不动）⇒ 只同步一份，另一口径永远空着。
    SYNC_ZONES = (ZONE_KLINE, ZONE_KLINE_RAW)
    SYNC_ZONE_LABELS = {ZONE_KLINE: "前复权", ZONE_KLINE_RAW: "不复权",
                        ZONE_ETF: "场内基金（本地前复权）",
                        ZONE_FUTURES: "期货（无复权）",
                        ZONE_MIN: "分钟（真实成交价）"}

    def __init__(self, page):
        self.page = page
        # 派生缓存（**可随时丢弃**，不是业务状态）：回执里的两段"体检结论"按标的算一次就够
        self._diff_cache: dict = {}
        self._health_cache: dict = {}
        # ★v1.43 / §7-B11：单只同步与后台队列的互斥占位（唯一公共件，别再手写 token）。
        # ★v6.67：**按分区各一个实例** —— `SingleSyncGate` 是**单占位**设计（`hold()` 会先释放旧的），
        #   而"一次点齐前复权 + 不复权"必须**同时**占住两个分区（与 `backtest_flow` 的
        #   指数 / 个股两个 gate 同一手法）。`self._gate` = 前复权那一份（兼容旧引用）。
        self._gates: dict = {ZONE_KLINE: SingleSyncGate(page)}
        self._gate = self._gates[ZONE_KLINE]

    def _gate_for(self, zone: str) -> SingleSyncGate:
        """按分区取互斥占位件（惰性创建；`ZONE_KLINE` 那份就是 `self._gate`）。"""
        gate = self._gates.get(zone)
        if gate is None:
            gate = self._gates[zone] = SingleSyncGate(self.page)
        return gate

    # ==========================================
    # 查询（UI 不发网络：统一走 SingleSyncWorker → MarketSyncService）
    # ==========================================
    def search_and_load(self):
        """搜索并加载；★1.70 / §11.5-125：**直通 + 明确出口**，不再丢一句"未找到"就完事。

        三态分流（判据 = `symbol_pick.decide_keyword` 纯函数，与回测/参数研究**同一口径**）：
          · 命中 / 代码直通 ⇒ 直接打开；
          · 花名册为空且输入又不是代码 ⇒ 给"两条路 + 一键同步"，同步成功后**自动重试一次**；
          · 花名册非空但没这只 ⇒ 照旧"未找到"，但补一句"可换 6 位代码试试"。
        """
        p = self.page
        keyword = p.txt_search.text().strip()
        if not keyword:
            return
        try:
            eng = p.main_win.engine
            # 期货先查独立名册：旧 A 股表里曾混入过 RB 这类根代码，不能让它们抢命中。
            result = (eng.search_futures_symbol(keyword)
                      if callable(getattr(eng, "search_futures_symbol", None))
                      else pd.DataFrame())
            if result is None or result.empty:
                result = eng.search_symbol(keyword)   # 经门面取数，UI 不碰 DAO
            if (result is None or result.empty) and callable(
                    getattr(eng, "search_fund_symbol", None)):
                # ★2.43：场内基金（ETF/LOF）同样可按名称/代码搜索，与选标的共用口径
                result = eng.search_fund_symbol(keyword)
        except Exception as e:                                  # noqa: BLE001 —— 查询失败也要给出路
            QMessageBox.warning(p, "查询失败",
                                f"查花名册时出错：{e}\n\n可直接输 6 位代码（如 600519）。")
            return
        state, symbol, name = symbol_pick.decide_keyword(
            keyword, result, roster_empty=symbol_pick.roster_empty(p))
        # 期货主连/合约允许“代码直通”：新上市品种即使本地名册还没同步，
        # 合法代码也能打开并走后台取数（名称由下次名册刷新补齐）。
        _direct_future = normalize_future_symbol(keyword)
        if _direct_future and state in ("need_roster", "not_found"):
            p.load_symbol(_direct_future, _direct_future)
            return
        if state == "need_roster":
            QMessageBox.information(p, "花名册是空的（要先同步一次）",
                                    symbol_pick.ROSTER_EMPTY_GUIDE)
            if symbol_pick.offer_roster_sync(p):
                self.search_and_load()          # 同步好就地重试，省用户再敲一次
            return
        if state == "not_found":
            QMessageBox.warning(p, "未找到",
                                f"花名册里没有 '{keyword}'。\n\n"
                                "试试 6 位代码（如 600519），或核对名称是否写全。")
            return
        # `hit` / `direct` 都要落进页面：直通时 name 可能是空 ⇒ 交给 load_symbol
        # 用股票/基金名册补名称（ETF 不能只显示 510300）。
        p.load_symbol(symbol, name or "")

    # ==========================================
    # 取数：分区/键的**唯一入口**（防串档 · §11.5-19）
    # ==========================================
    def _data_zone_and_key(self):
        """当前视图该读**哪个分区、哪个键** —— 全页唯一入口，别处禁止自己拼字符串。

        · 日/周/月 → 分区由**复权口径**决定（`zone_for_adjust`），键 = 标的代码；
        · 分钟 → 分区固定 `kline_min`，键 = `minute_key(标的, 档位)`；分钟与复权无关
          （它只有一种口径 = 真实成交价）。
        """
        p = self.page
        if is_future_code(p.current_symbol):
            # 期货主连/合约只有 futures_daily 一份，无复权；绝不落股票分区。
            return ZONE_FUTURES, str(p.current_symbol or "")
        if is_minute_period(p.current_period):
            return ZONE_MIN, minute_key(p.current_symbol or "", p.current_period)
        if is_fund_code(p.current_symbol):
            # ETF 只有 etf_daily 一份（本地前复权）；绝不能再落到 kline_daily。
            return ZONE_ETF, str(p.current_symbol or "")
        return zone_for_adjust(p.current_adjust), str(p.current_symbol or "")

    def _loaded_is_minute(self) -> bool:
        """`current_df` 里装的是不是分钟数据 —— **按数据自身判断，不靠记状态**。

        页面可能被外部直接赋值 `current_df`（换壳 / 测试），"我记得我加载过什么"这种状态
        在这种路径上会失真；看数据的实际形状永远是真的。
        """
        p = self.page
        df = p.current_df
        if df is None or len(df) == 0 or "date" not in df.columns:
            return False
        try:
            stamps = pd.to_datetime(df["date"], errors="coerce").dropna()
        except Exception:  # noqa: BLE001
            return False
        if stamps.empty:
            return False
        return bool((stamps.dt.hour != 0).any() or (stamps.dt.minute != 0).any())

    def _reload_for_current_view(self) -> bool:
        """按**当前 (周期, 复权)** 重新取数：湖命中即渲染；没有就联网（后台）。

        :return: True = 本地命中并已渲染；False = 已转后台同步（见 `_on_sync_finished`）
        """
        p = self.page
        if not p.current_symbol:
            p.current_df = pd.DataFrame()
            p.render_charts()
            p._refresh_adjust_hint()
            return False
        if is_fund_code(p.current_symbol):
            try:
                _meta = p.data_lake.etf_adjust_meta(p.current_symbol) or {}
            except Exception:                  # noqa: BLE001
                _meta = {}
            if not _meta:
                _meta = {"adjust": "raw", "reason": "not_synced"}
            _meta["is_etf"] = True
            p.current_etf_meta = _meta
        self._sync_period_widgets()      # ETF/股票切换时同步禁用/恢复复权控件
        zone, key = self._data_zone_and_key()
        if p.data_lake.exists(zone, key):
            df = p.data_lake.load_data(zone, key)
            if not df.empty:
                p.current_df = df
                p.render_charts()
                p._refresh_adjust_hint(loaded_from_lake=True)
                return True
        # 换数据源时**先把旧数据丢掉**：宁可先显示空图，也绝不出现"分钟的数据配日线的标题"
        p.current_df = pd.DataFrame()
        p.render_charts()
        p.sync_cloud()      # 本地没这一份 → 转后台取数
        p._refresh_adjust_hint(pending=True)
        return False

    def load_symbol(self, symbol: str, name: str = "") -> bool:
        """载入某标的：**数据湖优先**，没有才联网。

        :return: True = 本地命中并已渲染；False = 转后台联网同步（见 `_on_sync_finished`）。
        """
        p = self.page
        _future_code = normalize_future_symbol(symbol)
        if _future_code:
            symbol = _future_code
            if is_minute_period(p.current_period):
                p.current_period = "D"
                p._period_group = "D"
                p.seg_period.set_current("D")
        p.current_symbol = str(symbol)
        p.current_etf_meta = {}
        if is_fund_code(p.current_symbol):
            try:
                _meta = p.data_lake.etf_adjust_meta(p.current_symbol) or {}
            except Exception:                  # noqa: BLE001
                _meta = {}
            if not _meta:
                _meta = {"adjust": "raw", "reason": "not_synced"}
            _meta["is_etf"] = True
            p.current_etf_meta = _meta
        _name = str(name or "").strip()
        if not _name or _name == p.current_symbol:
            _name = str(p.watchlist.display_name(p.current_symbol) or "").strip()
        if not _name or _name == p.current_symbol:
            # ★2.12：ETF 没有进入自选/花名册时，标题不能只剩代码。
            try:
                eng = getattr(getattr(p, "main_win", None), "engine", None)
                resolved = eng.resolve_symbol(p.current_symbol) if eng is not None else None
                if resolved:
                    _name = str(resolved.get("name") or "").strip()
            except Exception:                  # noqa: BLE001 —— 名称补不上也不阻断行情
                _name = ""
        p.current_name = _name or p.current_symbol
        # 顺手把自选里的名称刷新为花名册里的最新名称（旧名不当真相）
        if p.watchlist.update_name(p.current_symbol, p.current_name):
            p._refresh_watchlist()
        return self._reload_for_current_view()

    def sync_cloud(self):
        """把当前标的同步到最新 —— ★v6.67：**一次点齐两个口径**（前复权 + 不复权）。

        【为什么改】用户拍板："这个按钮必须要求按下后同时下载前复权与不复权的数据"。
          两份数据**互推不出来**（前复权随除权整体漂移、不复权不动）⇒ 只同步当前那一份，
          用户切到另一口径时永远是空的、只能现取。
        【分钟视图】分钟只有一种口径（真实成交价）⇒ 目标退化为 `kline_min` 一个。
        【为什么名字不叫 force_sync】它**不是**强制全量（§9-O4 的历史教训）：
          全量重下统一放在「🗄 数据管理」页，避免误触把 2010 起的整段重下一遍。
        【互斥】每个分区**各自**问一句队列、各自占位（`SingleSyncGate` 是单占位设计 ⇒
          两个口径必须用两个实例，见 `_gate_for`）。
        """
        p = self.page
        if not p.current_symbol:
            QMessageBox.information(p, "提示", "请先搜索并选中一个标的，再进行云端同步。")
            return
        symbol = p.current_symbol
        if is_future_code(symbol):
            zones = [ZONE_FUTURES]
        elif is_minute_period(p.current_period):
            zones = [ZONE_MIN]
        elif is_fund_code(symbol):
            zones = [ZONE_ETF]
        else:
            zones = list(self.SYNC_ZONES)
        hub = hub_of(p)
        # ★2.11（用户实测）：批量任务正在抓其中一档时，旧版会把那一档**静默过滤掉**
        # ⇒ 点一次只抓到另一档（典型：全市场 qfq 日更在跑，点云端同步只来 raw）。
        # 现在两档都改走 DownloadHub 的 user 优先级任务，串行执行（绝不并发写同一 parquet）。
        bulk_busy = [z for z in zones if hub is not None and hub.is_busy_bulk(symbol, z)]
        if bulk_busy:
            labels = "、".join(self.SYNC_ZONE_LABELS.get(z, z) for z in zones)
            submitted = []
            for zone in zones:
                # 已有**单只**在跑的那份不重复投递；它会自己走 _on_sync_finished 回执
                if hub.is_busy_single(symbol, zone):
                    continue
                jid = hub.submit(
                    f"云端同步 · {symbol} · {self.SYNC_ZONE_LABELS.get(zone, zone)}",
                    [symbol], zone=zone, origin="user")
                if jid and jid not in submitted:
                    submitted.append(jid)
            if not submitted:
                p.lbl_sync_status.setText("该标的正在同步中，稍后再试")
                return
            queued = tuple(getattr(p, "_sync_queued_jobs", ()) or ())
            p._sync_queued_jobs = queued + tuple(j for j in submitted if j not in queued)
            if not getattr(p, "_sync_queue_hooked", False):
                hub.job_finished.connect(self._on_queued_sync_finished)
                p._sync_queue_hooked = True
            p.btn_sync.setEnabled(True)
            p.lbl_sync_status.setText(f"已加入后台队列：{labels}（完成后自动刷新）")
            return

        # 无批量在途：维持原来的双 worker 直连（秒级、回包直接喂当页）
        targets = [z for z in zones if not self._gate_for(z).blocked_by(symbol, z)]
        p.btn_sync.setEnabled(False)
        if not targets:
            p.btn_sync.setEnabled(True)
            p.lbl_sync_status.setText("该标的正在同步中，稍后再试")
            return
        p.lbl_sync_status.setText(
            "正在同步 " + "、".join(self.SYNC_ZONE_LABELS.get(z, z) for z in targets) + " …")
        period = p.current_period if is_minute_period(p.current_period) else None
        # 本批状态留在页面（本模块只承载行为）：收齐才收尾
        # ★2.11：每批一个 generation + 每次 hold 的 token —— 旧回包既不能计入新批，
        #   也不能释放新批的占位；否则快速切标的/复权时会并发写同一个 parquet。
        gen = int(getattr(p, "_sync_gen", 0) or 0) + 1
        p._sync_gen = gen
        p._sync_zones = tuple(targets)
        p._sync_done = {}
        p._sync_seen = 0
        p.fetch_threads = []
        for zone in targets:
            worker = SingleSyncWorker(symbol, zone=zone, force_full=False,
                                      parent=p, period=period)
            token = self._gate_for(zone).hold(symbol, zone)
            worker.finished.connect(
                lambda res, _z=zone, _g=gen, _t=token: self._on_sync_finished(res, _z, _g, _t))
            worker.finished.connect(worker.deleteLater)   # 结束后再删，绝不删运行中的 QThread
            p.fetch_threads.append(worker)
        for worker in p.fetch_threads:
            worker.start()

    def _on_sync_finished(self, result: dict, zone_done: str = "",
                          gen=None, token=None):
        """**单个口径**的取数回包 —— ★v6.67：一次同步会来两次，收齐才收尾。

        【竞态防护 ★2.11】generation 不同 = 上一批迟到回包 ⇒ 不计入本批、只释放自己的 token；
          token 不同 = 占位已被新一批接管 ⇒ 旧回包无权释放。无参调用仍兼容旧测试桩。
        """
        p = self.page
        symbol = str(result.get("symbol", p.current_symbol) or p.current_symbol)
        done_zone = str(result.get("zone") or zone_done or "")
        if gen is not None and gen != int(getattr(p, "_sync_gen", 0) or 0):
            if token is not None and done_zone:
                self._gate_for(done_zone).release(token)
            return
        batch = tuple(getattr(p, "_sync_zones", ()) or ())
        p._sync_seen = int(getattr(p, "_sync_seen", 0) or 0) + 1
        if p._sync_seen >= max(1, len(batch)):
            p.btn_sync.setEnabled(True)
        if symbol != p.current_symbol or done_zone not in batch:
            if done_zone:
                self._gate_for(done_zone).release(token)  # 幂等：防占位泄漏
            return
        self._gate_for(done_zone).release(token)
        done = getattr(p, "_sync_done", None)
        if done is None:
            done = p._sync_done = {}
        done[done_zone] = dict(result or {})
        if len(done) < len(batch):
            return                                       # 还有一份在路上

        # ---- 汇总回执（两份各一段，失败也点名是哪一份）----
        parts, failed = [], []
        for zone in batch:
            res = done.get(zone) or {}
            label = self.SYNC_ZONE_LABELS.get(zone, zone)
            if not res.get("ok"):
                failed.append((label, zone, res))
                parts.append(f"{label} ✗")
            elif res.get("rescaled"):
                # ★v1.46：检测到除权 ⇒ 本次不是普通增量，而是**整段历史已重算**，必须说出来
                parts.append(f"{label} 已重算整段（除权）")
            elif res.get("skipped"):
                parts.append(f"{label} 已最新")
            else:
                added = int(res.get("added", 0) or 0)
                parts.append(f"{label} +{added} 行" if added else f"{label} 已更新")
        p.lbl_sync_status.setText("同步完成：" + " · ".join(parts))

        zone_now, key_now = self._data_zone_and_key()
        if zone_now in batch and (done.get(zone_now) or {}).get("ok"):
            df = p.data_lake.load_data(zone_now, key_now)
            if df.empty:
                p._refresh_adjust_hint(failed=True)
                QMessageBox.critical(p, "错误", f"{symbol} 行情拉取失败（未取得数据）。")
                return
            p.current_df = df
            p.render_charts()
            p._refresh_adjust_hint(loaded_from_lake=True)
            # ★v6.24（§7-B8 R3）：这一只的数据刚更新过 ⇒ 组合涨跌快照必须失效，
            #   否则缓存 TTL 内会拿"同步前的旧读数"当今天（见 data/watchlist_change）
            invalidate = getattr(p, "invalidate_change_cache", None)
            if callable(invalidate):
                invalidate()
            return
        if failed:
            # 失败必须**退出"正在取数"态**（★v1.46），并优先为**当前口径**指名原因
            p._refresh_adjust_hint(failed=True)
            label, _zone, res = next((f for f in failed if f[1] == zone_now), failed[0])
            QMessageBox.warning(p, "行情同步失败",
                                f"{label}：" + friendly_fetch_message(symbol, res))

    def _on_queued_sync_finished(self, job_id: int, stats: dict):
        """云端同步走下载队列时的回执：两档都跑完再刷新当前视图（★2.11）。"""
        p = self.page
        queued = tuple(getattr(p, "_sync_queued_jobs", ()) or ())
        if job_id not in queued:
            return
        p._sync_queued_jobs = tuple(j for j in queued if j != job_id)
        if (stats or {}).get("aborted"):
            p.lbl_sync_status.setText("云端同步已取消（本地数据未动）")
            return
        hub = hub_of(p)
        job = hub.get(job_id) if hub is not None else None
        label = str(getattr(job, "label", "") or "云端同步")
        fail = int((stats or {}).get("fail", 0) or 0)
        p.lbl_sync_status.setText(
            f"云端同步完成：{label}（{fail} 只失败）" if fail else f"云端同步完成：{label}")
        if not p._sync_queued_jobs and not fail:
            self._reload_for_current_view()

    # ==========================================
    # 周期（★STEP 3b：一级档位 + 分钟二级档位；UI 与测试走**同一个入口**）
    # ==========================================
    def select_period_group(self, group: str) -> None:
        """切一级周期档位（`D/W/M/MIN`）—— 分段控件与测试**同一入口**，避免测试绕过信号。"""
        p = self.page
        group = str(group or "D")
        if group not in dict(PERIOD_GROUPS):
            return
        if group == p._period_group:
            p.seg_period.set_current(group)     # 幂等：只把控件对齐，不重复干活
            return
        if not p.seg_period.set_current(group):
            return
        self._apply_period_group(group)

    def _on_period_group_clicked(self, group: str) -> None:
        self._apply_period_group(str(group))

    def _apply_period_group(self, group: str) -> None:
        """把一级档位落到实处：改状态 → 同步控件 → **按需**重新取数。

        【为什么不是每次都重取】日 ↔ 周/月 是**同源**（都是日线数据就地聚合）⇒ 只重渲染；
        只有"进出分钟"（数据源不同）或"换分钟档位"（键不同）才需要重新取数。
        """
        p = self.page
        if is_future_code(p.current_symbol) and group == PERIOD_GROUP_MIN:
            QMessageBox.information(
                p, "期货暂只接日线",
                "本轮期货只接入日线（日/周/月由日线聚合）；分钟线仍只对股票按需取数。")
            p.seg_period.set_current(p._period_group if p._period_group != PERIOD_GROUP_MIN
                                     else "D")
            return
        p._period_group = group
        p.current_period = p.current_minute if group == PERIOD_GROUP_MIN else group
        self._sync_period_widgets()
        if group == PERIOD_GROUP_MIN or self._loaded_is_minute():
            self._reload_for_current_view()
        else:
            p.render_charts()

    def select_minute(self, period: str) -> None:
        """切分钟档位（各档位独立取数，见 `MINUTE_DEPTH_DAYS` 的实测深度）。"""
        p = self.page
        if is_future_code(p.current_symbol):
            p.seg_period.set_current("D")
            return
        period = normalize_period(period)
        if period not in MINUTE_PERIODS or period == p.current_minute:
            p.seg_minute.set_current(p.current_minute)
            return
        if not p.seg_minute.set_current(period):
            return
        self._apply_minute(period)

    def _on_minute_clicked(self, period: str) -> None:
        self._apply_minute(str(period))

    def _apply_minute(self, period: str) -> None:
        p = self.page
        p.current_minute = normalize_period(period)
        p.current_period = p.current_minute
        p._save_desk_ui(minute_period=p.current_minute)
        self._sync_period_widgets()
        self._reload_for_current_view()

    def _sync_period_widgets(self) -> None:
        """把周期/复权控件的可见性与可用性对齐状态（**控件外观只是状态的投影**，§7-B6-D-6）。"""
        p = self.page
        minute_mode = (p._period_group == PERIOD_GROUP_MIN)
        for widget in (p.lbl_minute_unit, p.seg_minute, p.lbl_minute_depth):
            widget.setVisible(minute_mode)
        if minute_mode:
            p.lbl_minute_depth.setText(
                f"约可回溯 {MINUTE_DEPTH_DAYS.get(p.current_minute, 0)} 个交易日"
                f"（新浪源上限 1970 根）")
        # 分钟 / ETF / 期货都只有一份口径 ⇒ 复权禁用 + 说明（不隐藏，避免误以为在生效）
        fund_mode = is_fund_code(p.current_symbol)
        future_mode = is_future_code(p.current_symbol)
        p.seg_adjust.setEnabled(not minute_mode and not fund_mode and not future_mode)
        if minute_mode:
            _tip = "分钟数据只有一种口径（真实成交价，不含复权），所以切到分钟时本控件不可用。"
        elif future_mode:
            _tip = "期货无复权概念；主连与具体合约都只有一份 futures_daily。"
        elif fund_mode:
            _em = getattr(p, "current_etf_meta", {}) or {}
            _tip = ("场内基金只有一份本地口径：" +
                    ("本地前复权。" if _em.get("adjust") == "qfq"
                     else "不复权（前复权闸门未通过）。"))
        else:
            _tip = ("**前复权**（默认）：看长期趋势 / 算指标用它；**不复权**：看当年的真实价位。\n"
                    "两份数据**各存一个分区**，来回切换不覆盖、也不会重复下载。")
        p.seg_adjust.setToolTip(_tip)
        p.lbl_caliber_note.setText("分钟：真实成交价口径（不含复权）" if minute_mode else "")
        # ★v6.67（用户拍板）：本按钮**一次点齐两份**（前复权 + 不复权）—— tooltip 必须说清，
        #   否则用户还会以为"只抓我当前看的那一份"（v6.66 的旧文案正是那么写的）。
        if minute_mode:
            _targets_note = "分钟只有一种口径（真实成交价）⇒ 本次只同步当前这一档。"
        elif future_mode:
            _targets_note = "期货无复权 ⇒ 本次只同步 futures_daily（主连或当前合约）。"
        else:
            _targets_note = ("⚠ 本次会**同时同步两份**：前复权（`kline_daily`）+ "
                             "不复权（`kline_daily_raw`）—— 两份互推不出来，一次点齐省得来回切。")
        p.btn_sync.setToolTip(
            "本地有数据 → 只补缺失的最新几天（快）；本地没数据 → 直接整段抓取。\n\n"
            + _targets_note + "\n"
            "（除权/除息当天，前复权那份会自动**整段重算**，并在回执里说明。）\n\n"
            "需要「丢弃本地重新整段下载」时，请到「🗄 数据管理」页用「重新全量下载」。")

    # ==========================================
    # 复权（v6.13 · P8 收尾）
    # ==========================================
    def select_adjust(self, adjust: str) -> None:
        """切复权口径（分段控件与测试**同一入口**）。"""
        p = self.page
        if is_fund_code(p.current_symbol) or is_future_code(p.current_symbol):
            # ETF/期货都只有一份本地口径，股票式复权切换无意义。
            p.current_adjust = ADJUST_QFQ
            p.seg_adjust.set_current(ADJUST_QFQ)
            return
        adjust = ADJUST_QFQ if adjust is None else str(adjust)
        if adjust == p.current_adjust:
            p.seg_adjust.set_current(adjust)
            return
        if not p.seg_adjust.set_current(adjust):
            return
        self._apply_adjust(adjust)

    def _on_adjust_clicked(self, adjust: str) -> None:
        self._apply_adjust(str(adjust))

    def _apply_adjust(self, adjust: str) -> None:
        """切换复权口径：换分区重新载入（本地没有就自动联网同步）。

        ⚠ 不复权与前复权是**两份独立数据**，所以这里不是"重算"，而是**重新取数**；
        也因此**画线不会跟着走**（不复权的价格坐标跟前复权完全不同，
        硬搬过去会画在莫名其妙的位置）—— 面板会明确提示这一点。
        """
        p = self.page
        if is_fund_code(p.current_symbol) or is_future_code(p.current_symbol):
            return
        p.current_adjust = adjust
        if p._annotations is not None:       # 构造期可能还没挂好（本函数先于 _build_chart_area）
            p._annotations.clear_view()       # 先清掉旧口径的线，避免"挂在错误价位"上闪一下
        self._sync_period_widgets()
        if not p.current_symbol:
            self._refresh_adjust_hint()
            return
        self._reload_for_current_view()

    def _adjust_warning(self) -> str:
        """不复权的两个已知差异（前复权时为空串）。文案只在这里写一份，两处回执共用。"""
        if self.page.current_adjust == ADJUST_QFQ:
            return ""
        return "⚠ 不复权按真实价显示：指标/收益会含除权跳空；画线也不与前复权共用"

    def _adjust_warning_short(self) -> str:
        """回执行的**一行版**警示（完整说法在 tooltip 里，见 `_adjust_warning`）。"""
        return ("" if self.page.current_adjust == ADJUST_QFQ
                else "⚠ 含除权跳空，画线不共用")

    def _refresh_adjust_hint(self, loaded_from_lake: bool = False, pending: bool = False,
                             failed: bool = False):
        """数据口径回执：现在看的是哪一份、有哪些已知差异、在不在取数。

        :param pending: True = 刚切过去、正在联网取这一份（不显示根数，避免报旧口径的行数）
        :param failed:  True = 刚才那次取数**失败了**（见 `_on_sync_finished`）——
                        必须退出"正在取数"态，否则回执永远在撒谎
        """
        p = self.page
        rows = len(p.current_df) if p.current_df is not None else 0

        # ---- 期货：只有一份 futures_daily，主连/合约分开存，无复权 ----
        if is_future_code(p.current_symbol):
            zone, key = self._data_zone_and_key()
            parsed = parse_future_symbol(p.current_symbol) or {}
            label = "期货主力连续" if parsed.get("kind") == "main" else "期货合约"
            if failed:
                text = f"{label} · 取数失败（可再同步一次重试）"
            elif pending:
                text = f"{label} · 正在从云端取这一份…"
            elif rows:
                text = f"{label} · {rows} 根 · 无复权"
            else:
                text = f"{label} · 无复权"
            p.lbl_adjust_hint.setText(text)
            p.lbl_adjust_hint.setToolTip(
                f"数据湖分区：{zone}（键 {key}）\n"
                f"品种根：{parsed.get('root') or '—'}；"
                f"类型：{parsed.get('kind') or '—'}\n"
                "期货无复权；主连与具体合约各存一份，不与股票分区混写。\n"
                "日/周/月由日线聚合；分钟线本轮未接期货。")
            return

        # ---- 分钟：口径不是"复权"，而是**真实成交价**（实测 adjust 不生效）----
        if is_minute_period(p.current_period):
            zone, key = self._data_zone_and_key()
            depth = MINUTE_DEPTH_DAYS.get(normalize_period(p.current_period), 0)
            label = period_label(p.current_period)
            # 深度是**档位的已知事实**（实测表），不是"数据加载出来后才知道的东西"
            # ⇒ 无论有没有数据、在不在取数都写明，用户一眼知道这个档位能看多远。
            # ★STEP 5：**一行摘要**（窄面板不再折行），完整说明进 tooltip。
            if failed:
                text = f"{label} · 取数失败（本地还没有这一档）"
            elif pending:
                text = f"{label} · 正在从云端取这一档…（约 {depth} 个交易日 · 真实成交价）"
            elif rows:
                text = f"{label} · {rows} 根（约 {depth} 个交易日）· 真实成交价"
            else:
                text = f"{label}（约 {depth} 个交易日）· 真实成交价"
            health = self._data_health_note()          # ★v6.23 数据体检（不静默）
            if health:
                text += f" · {health}"
            p.lbl_adjust_hint.setText(text)
            p.lbl_adjust_hint.setToolTip(
                f"数据湖分区：{zone}（键 {key}，按档位各存一份）\n"
                f"该档位可回溯约 {depth} 个交易日（数据源上限 1970 根）。\n"
                "**分钟数据只有一种口径：真实成交价（不含复权）** —— "
                "实测新浪分钟源的 adjust 参数不生效，所以不假装有'前复权分钟'。\n"
                + (f"（本次本地命中：{zone}/{key}）\n" if loaded_from_lake else "")
                + "「🗄 数据管理」页可单独查看/删除这一份；分钟不接批量预下载（避免高频轰炸）。")
            return

        # ---- ETF：只有 etf_daily 一份，口径由本地前复权元数据决定 ----
        if is_fund_code(p.current_symbol):
            zone, key = self._data_zone_and_key()
            _em = getattr(p, "current_etf_meta", {}) or {}
            if _em.get("adjust") == "qfq":
                label = "本地前复权"
                _bd = str(_em.get("boundary") or "")
                if _bd:
                    label += f"（{_bd} 之前不复权）"
            else:
                label = "不复权（" + etf_adjust_reason_text(
                    str(_em.get("reason") or "")) + "）"
            if failed:
                text = f"{label} · 取数失败（可再同步一次重试）"
            elif pending:
                text = f"{label} · 正在从云端取这一份…"
            elif rows:
                text = f"{label} · {rows} 根"
            else:
                text = label
            p.lbl_adjust_hint.setText(text)
            p.lbl_adjust_hint.setToolTip(
                f"数据湖分区：{zone}（键 {key}）\n"
                f"复权口径：{label}\n"
                f"分红最后事件日：{_em.get('div_last') or '—'}；"
                f"分界日：{_em.get('boundary') or '—'}\n"
                "场内基金只有这一份；不会与股票的前复权/不复权分区混写。")
            return

        zone = zone_for_adjust(p.current_adjust)
        label = adjust_label(p.current_adjust)
        # ★STEP 5：一行摘要 = 口径 + 根数（+ 已知差异的短版）；完整说法在 tooltip
        if failed:
            # ★v1.46：失败要**说出来**，不能停在"正在取"（否则就是"切了口径没反应"）。
            # ⚠ 不在这里点名按钮（§11.5-80：文案指称的按钮名一旦改名就失联）——说"重试"即可。
            text = f"{label} · 取数失败（本地还没有这一份，可再同步一次重试）"
        elif pending:
            text = f"{label} · 正在从云端取这一份…"
        elif rows:
            text = f"{label} · {rows} 根"
        else:
            text = f"{label}"
        short = self._adjust_warning_short()
        if short:
            text += f" · {short}"
        # ★v6.23（用户 2026-09-17 反馈）：把"差异在哪一天"和"数据有没有毛病"都写进行内摘要
        for note in (self._adjust_diff_note(), self._data_health_note()):
            if note:
                text += f" · {note}"
        p.lbl_adjust_hint.setText(text)
        p.lbl_adjust_hint.setToolTip(
            f"数据湖分区：{zone}\n"
            + (f"本次本地命中：{zone}\n" if loaded_from_lake else "")
            + (f"{self._adjust_warning()}\n" if self._adjust_warning() else "")
            + "【为什么切了口径看着一样】前复权以**最新价**为锚，只把**除权日之前**的历史价格"
              "往回改 —— 除权日之后两份**逐根完全相同**。所以只看最近一段会觉得'两个口径没差别'，"
              "往回拖到除权日之前就能看到差异（行内摘要会给出最近一次跳空的日期）。\n"
            + "「🗄 数据管理」页可单独查看/删除这一份（另一份不受影响）。")

    # ==========================================
    # 数据体检（★v6.23）：**不静默** —— 把"这份数据有毛病"直接写进回执
    # ==========================================
    def _adjust_diff_note(self) -> str:
        """两份数据（前复权 / 不复权）的**差异定位**：最近一次跳空在哪天、多大。

        【要解决的困惑】前复权的差异**只在除权日之前**（除权日之后两份逐根相同），
        用户看最近一段会以为"复权开关没用"（2026-09-17 实测反馈）。
        【诚实】只做两份数据的**事实比对**（不猜除权原因、不说"分红/送股"）；另一份本地
        还没有时返回空串（这时回执行本来就会写"正在从云端取"）。
        【成本】按 symbol 缓存，只算一次（比 ~4000 行，毫秒级）。
        """
        p = self.page
        symbol = str(p.current_symbol or "")
        if not symbol:
            return ""
        if symbol in self._diff_cache:
            return self._diff_cache[symbol]
        note = ""
        try:
            qfq = p.data_lake.load_data(ZONE_KLINE, symbol)
            raw = p.data_lake.load_data(ZONE_KLINE_RAW, symbol)
            if qfq.empty or raw.empty:
                # ★v1.46（用户 2026-09-25 实测）：另一份口径**本地还没有** ⇒ 必须说清
                #   "差异暂时比不了"，否则用户切来切去只会看到"两个口径一模一样"
                #   （前复权在除权日之后本来就跟不复权逐根相同，见 `_refresh_adjust_hint` 的说明）。
                other = "不复权" if qfq.empty else "前复权"
                note = f"（{other}那份本地尚未下载，切过去会现取，差异暂时比不了）"
            elif not qfq.empty and not raw.empty:
                left = qfq[["date", "close"]].rename(columns={"close": "qfq"})
                right = raw[["date", "close"]].rename(columns={"close": "raw"})
                both = pd.merge(left, right, on="date", how="inner").dropna()
                both = both[both["raw"] > 0].reset_index(drop=True)
                if len(both) >= 2:
                    ratio = both["qfq"] / both["raw"]
                    # 两份的**比例**发生变化的那一天 = 除权日（比例在事件前后各自恒定）
                    changed = ratio.pct_change().abs() > 0.001
                    hits = both.index[changed]
                    if len(hits):
                        i = int(hits[-1])                       # 最近一次
                        jump = float(both.loc[i, "raw"] / both.loc[i - 1, "raw"] - 1)
                        note = (f"⚠ 除权跳空最近一次 {str(both.loc[i, 'date'])[:10]}"
                                f"（{jump:+.1%}）")
        except Exception:  # noqa: BLE001 —— 回执绝不能因为比对失败而崩
            note = ""
        self._diff_cache[symbol] = note
        return note

    def _data_health_note(self) -> str:
        """数据体检：这份数据里有没有**物理上不可能**的东西。

        两条判据都**精确**（不靠猜）：
          ① **非正价行**（价格 ≤ 0）—— 任何口径下都无意义，一根就能把主图 y 轴拽到负数区、
             整张图被压扁（实据：300750 的 2018-06 段 `open=-4.03 / close=-0.68`）；
          ② **成交量量纲接缝** —— 以某天为界，后 20 根**中位量** ≥ 前 20 根的 50 倍
             （实据：300750 的「手 / 股」接缝 ×159）。用中位数比对而不是单根，
             是为了把"复牌 / 涨停放量"这类**单日**跳变排除掉（它们会回落到同一基线）。
        命中就点名"走「🗄 数据管理 → 重新全量下载」"——那是唯一能修回历史的手段
        （增量永远只补最新几天，§9-M3 的数据窗纪律）。
        """
        p = self.page
        df = p.current_df
        if df is None or len(df) < self.HEALTH_MIN_BARS or "close" not in df.columns:
            return ""
        key = (str(p.current_symbol or ""), str(p.current_adjust), len(df))
        if key in self._health_cache:
            return self._health_cache[key]

        issues: list = []
        price_cols = [c for c in ("open", "high", "low", "close") if c in df.columns]
        if price_cols:
            bad = int((pd.to_numeric(df[price_cols].stack(), errors="coerce")
                       .unstack() <= 0).any(axis=1).sum())
            if bad:
                issues.append(f"非正价 {bad} 根")
        if "volume" in df.columns:
            volume = pd.to_numeric(df["volume"], errors="coerce").astype(float)
            seam = self._volume_seam(volume)
            if seam is not None:
                index, ratio = seam
                issues.append(f"量能接缝 {self._row_stamp(df, index)}（×{ratio:.0f}）")
        # ★v1.46（用户 2026-09-25 实测）：③ **价格接缝** —— 单日 ≥25% 的跳变交易上不可能，
        #   而它正是"除权后前复权历史没重算"的指纹（实证：指南针 300803 的 9/18 → 9/21）。
        #   旧版只查量能接缝 ⇒ 这种"假跳空"永远不进回执，用户只能靠肉眼怀疑"复权是不是坏了"。
        if "close" in df.columns:
            seam = self._price_seam(df)
            if seam is not None:
                index, ratio = seam
                issues.append(f"价格接缝 {self._row_stamp(df, index)}"
                              f"（{ratio:+.1%}，疑似除权后历史未重算）")
        note = ("⚠ 疑似数据异常：" + "、".join(issues)
                + " · 建议「🗄 数据管理 → 重新全量下载」修回历史") if issues else ""
        self._health_cache[key] = note
        return note

    @staticmethod
    def _row_stamp(df, index: int) -> str:
        """把行号翻成日期串（拿不到日期就说第几根）—— 体检文案两处共用（§11.5-11 同源）。"""
        try:
            return str(pd.to_datetime(df["date"].iloc[index]))[:10]
        except Exception:  # noqa: BLE001
            return f"第 {index} 根"

    def _price_seam(self, df):
        """找"价格接缝"：**单日收盘涨跌 ≥ 25%**（`HEALTH_PRICE_SEAM_RATIO`）。

        交易上不可能（创业板/科创板上限 20%、主板 10%）⇒ 命中即说明这份历史里有**没重算的
        除权缺口**（或源端异常跳变）。返回 `(行号, 幅度)`，找不到返回 None。

        ⚠ 用"最大单日幅度"而不是滚动中位数：除权只跳**一天**（这与量能接缝的判据正相反）。
        """
        try:
            close = pd.to_numeric(df["close"], errors="coerce").astype(float)
        except Exception:  # noqa: BLE001
            return None
        if len(close) < 2:
            return None
        prev = close.shift(1)
        values = (close / prev - 1).abs().to_numpy(dtype=float)
        best_i, best = -1, 0.0
        for i, v in enumerate(values):
            if v == v and v > best:          # `v == v` 用来排除 NaN（不为此引入 numpy 依赖）
                best_i, best = i, float(v)
        if best_i < 0 or best < self.HEALTH_PRICE_SEAM_RATIO:
            return None
        return best_i, best

    def _volume_seam(self, volume):
        """找"成交量量纲接缝"。

        以 i 为界：`median(volume[i:i+w]) / median(volume[i-w:i])` ≥ 50（或 ≤ 1/50）。
        返回 `(接缝处的行号, 倍数)`，找不到返回 None。
        """
        w = self.HEALTH_SEAM_WINDOW
        n = len(volume)
        if n < w * 2:
            return None
        rolling = volume.rolling(w).median()
        for i in range(w, n - w + 1):
            before = rolling.iloc[i - 1]
            after = rolling.iloc[i + w - 1]
            if pd.isna(before) or pd.isna(after) or before <= 0 or after <= 0:
                continue
            ratio = float(after / before)
            if ratio >= self.HEALTH_SEAM_RATIO or ratio <= 1.0 / self.HEALTH_SEAM_RATIO:
                return i, ratio
        return None
