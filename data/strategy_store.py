# data/strategy_store.py
"""
回测策略本地持久化 (JSON, 位于用户数据目录，物理隔离不随代码分发)。

保存内容：函数源码 + 参数文本 + 买入/卖出条件 + 区间 + 备注。
同时维护轻量“回测档案”：每次用某策略在某个标的上跑出结果就记录最新指标，
用于页面内「策略对比」快速判断该股票更适合哪套策略。
"""
import json
import os
import time
import uuid

from config import settings
# v6.17：成交时点模型的口径常量与归一化函数**只有一份**，在 core/backtest.py；
# 这里只做"是否偏离默认口径"的签名判定，禁止就地再写一套默认值。
# （data → core 的纯常量引用与 data/data_feed.py → core.preferences 同源，无副作用。）
from core.backtest import DEFAULT_TRIGGER_TICK, FILL_NEXT_OPEN, normalize_fill

_STRATEGY_FILE = "backtest_strategies.json"


class StrategyStore:
    def __init__(self, path: str = None):
        self.path = path or os.path.join(settings.USER_DATA_DIR, _STRATEGY_FILE)
        self.data = {"strategies": [], "results": {}}
        self.load()

    # ---------------- 读写 ----------------
    def load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    loaded = json.load(f)
                self.data["strategies"] = loaded.get("strategies", [])
                self.data["results"] = loaded.get("results", {})
            except (OSError, ValueError) as e:
                print(f"策略库读取失败: {e}")
        else:
            self.data = {"strategies": [], "results": {}}

    def save(self) -> bool:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            return True
        except OSError as e:
            print(f"策略库写入失败: {e}")
            return False

    # ---------------- 策略 CRUD ----------------
    def list_strategies(self):
        return sorted(self.data["strategies"], key=lambda s: str(s.get("name", "")))

    def get(self, strategy_id: str):
        for item in self.data["strategies"]:
            if item.get("id") == strategy_id:
                return item
        return None

    def upsert(self, payload: dict) -> str:
        """新建或按同名更新，返回策略 id。payload 不含 id/时间戳字段"""
        name = str(payload.get("name", "")).strip()
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        for item in self.data["strategies"]:
            if str(item.get("name", "")).strip() == name:
                item.update(payload)
                item["id"] = item.get("id") or uuid.uuid4().hex
                item["updated_at"] = now
                self.save()
                return item["id"]
        strategy = {"id": uuid.uuid4().hex, "created_at": now, "updated_at": now}
        strategy.update(payload)
        self.data["strategies"].append(strategy)
        self.save()
        return strategy["id"]

    def import_items(self, items: list[dict]) -> bool:
        """批量导入已校验的 M1 方案；保留已有 results，不在这里做安全校验。"""
        for item in items or []:
            payload = dict(item.get("payload") or {})
            record = {
                "id": item.get("id"),
                "name": item.get("name"),
                "created_at": item.get("created_at") or "",
                "updated_at": item.get("updated_at") or "",
            }
            record.update(payload)
            self.data["strategies"].append(record)
        return self.save()

    def delete(self, strategy_id: str) -> bool:
        before = len(self.data["strategies"])
        self.data["strategies"] = [s for s in self.data["strategies"] if s.get("id") != strategy_id]
        self.data["results"].pop(strategy_id, None)
        removed = len(self.data["strategies"]) < before
        if removed:
            self.save()
        return removed

    def find_same(self, payload: dict) -> str | None:
        """按 (函数+参数+买卖条件) 找已保存策略，供回测后自动关联"""
        signature = _signature(payload)
        for item in self.data["strategies"]:
            if _signature(item) == signature:
                return item.get("id")
        return None

    # ---------------- 回测档案 (按策略+标的) ----------------
    def record_result(self, strategy_id: str, symbol: str, metrics: dict):
        bucket = self.data["results"].setdefault(strategy_id, {})
        bucket[symbol] = {
            "recorded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            **{k: metrics.get(k) for k in ("total_trades", "win_rate", "cumulative_return", "avg_return_pct")},
        }
        self.save()

    def metrics_snapshot(self, symbol: str) -> list[dict]:
        """返回 [{strategy, symbol 指标}]，用于策略对比"""
        snapshot = []
        for strategy in self.list_strategies():
            bucket = self.data["results"].get(strategy.get("id"), {})
            row = bucket.get(symbol)
            if row:
                snapshot.append({"strategy": strategy, "metrics": row})
        return snapshot


def segments_of(payload: dict) -> tuple[str, ...]:
    """策略存档 → 函数段文本（**兼容旧档的唯一出口**）。

    旧档（`segments` 字段出现之前保存的策略）只有 `function`（各段以分号 / 换行连接），
    M1 载入一直有这条回落（`ui/widgets/backtest_strategy.apply_payload`）；但别的读档方
    （§7-B15 参数研究）当初**只读 `segments`** ⇒ 旧策略在那边"看起来没有函数" ⇒
    参数探测为空 ⇒ 页面整个空转（2026-10-01 实测事故："功能什么的都没办法实现"）。
    ⇒ 回落口径收到这里一处，读档方一律调它（§11.5-11：同类防护不许各写一份）。
    """
    payload = payload or {}
    segs = tuple(str(s).strip() for s in (payload.get("segments") or [])
                 if str(s or "").strip())
    if segs:
        return segs
    text = str(payload.get("function") or "").strip()
    return (text,) if text else ()


def _signature(payload: dict) -> str:
    return "|".join([
        str(payload.get("function", "")).strip(),
        str(payload.get("params_text", "")).strip(),
        str(payload.get("condition_buy", "")).strip(),
        str(payload.get("condition_sell", "")).strip(),
        # 阶段B：风控参数也是策略配置的一部分，不同风控视为不同策略签名；
        # 但“全 0 = 未启用风控”与旧存档(无 risk 字段)等价，故归并为空串以兼容。
        _risk_signature(payload.get("risk")),
        # 阶段C：指数 regime 门控计入签名；未启用(或缺失)与旧存档等价。
        _index_signature(payload.get("index")),
        # v6.17：成交时点模型计入签名；**默认口径(next_open + 1跳)与旧存档等价**，
        # 归并为空串 —— 这样"改动前保存的策略"不会被误判成另一套策略。
        _fill_signature(payload.get("fill")),
    ])


def _fill_signature(fill) -> str:
    """成交时点模型：默认口径(次日开盘 / 1 跳)或缺失 -> ''；非默认 -> 稳定化文本"""
    if not isinstance(fill, dict):
        return ""
    conf = normalize_fill(fill.get("fill_mode"), fill.get("trigger_tick"))
    if conf["fill_mode"] == FILL_NEXT_OPEN and conf["trigger_tick"] == DEFAULT_TRIGGER_TICK:
        return ""
    return f"{conf['fill_mode']}|{conf['trigger_tick']}"


def _risk_signature(risk) -> str:
    """风控全关(或缺失) -> ''；任一启用 -> 稳定化 dict 文本"""
    if not isinstance(risk, dict):
        return ""
    try:
        values = [float(risk.get(k, 0) or 0)
                  for k in ("max_bars", "stop_loss_pct", "take_profit_pct", "trailing_pct")]
    except (TypeError, ValueError):
        return ""
    if all(v == 0 for v in values):
        return ""
    return "|".join(repr(v) for v in values)


def index_gate_enabled(cfg) -> bool:
    """策略快照里的**指数门控是否真的启用** —— 唯一口径（★1.70 修）。

    【为什么必须是函数】旧代码各处写 `if payload.get("index"):`，而**非空字典恒为真** ⇒
      一条"门控面板填过、但开关没打开"的策略（`{"enabled": false, ...}`）被误判成"带门控"：
        · **参数研究直接拒绝列出参数**（用户实测 2026-10-11："我在 M1 保存的方案，在参数研究里看不见"）；
        · 导出 CSV/XLSX/报告把"未启用"**谎报成"已启用"**（§10-4 诚实性）。
    权威判据与运行期**同一处**：`_index_signature`（未启用与旧存档等价）与
    `ui/widgets/backtest_strategy._apply_index_config`（缺失/非法一律回落关闭）都用 `enabled`。
    """
    return bool(isinstance(cfg, dict) and cfg.get("enabled"))


def _index_signature(index) -> str:
    """指数门控未启用(或缺失) -> ''；启用 -> symbol + 买卖条件稳定化文本"""
    if not isinstance(index, dict) or not index.get("enabled"):
        return ""
    symbol = str(index.get("symbol", "") or "").strip()
    buy = index.get("buy") or {}
    sell = index.get("sell") or {}
    # 未配置任何有效条件行的门控不参与签名
    buy_str = _gate_text(buy)
    sell_str = _gate_text(sell)
    if not symbol or (not buy_str and not sell_str):
        return ""
    return f"{symbol}|{buy_str}|{sell_str}"


def _gate_text(cfg: dict) -> str:
    """把 ConditionGate.config 展成稳定文本；无有效条件行为空"""
    if not isinstance(cfg, dict):
        return ""
    conditions = cfg.get("conditions") or []
    if not conditions:
        return ""
    rows = "|".join(
        f"{c.get('variable')}{c.get('rule')}{c.get('value', '')}"
        for c in conditions)
    return f"{cfg.get('logic')}n{cfg.get('n')}:{rows}"
