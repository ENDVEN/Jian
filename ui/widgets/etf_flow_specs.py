"""宽基 ETF 份额专题 · 视图规格注册表（★2.30 / ETF-FLOW-TOPIC P0）。

页面只消费规格：新增一个页面/图表 = 注册一条规格 + builder，不改页面主干。
M1 只默认展示 ① 概览 / ⑥ 明细 / ⑦ 数据来源；②-⑤ 已登记但默认隐藏，后续启用。
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["ViewSpec", "ChartSpec", "PanelSpec", "VIEW_SPECS",
           "visible_views", "view_spec"]


@dataclass(frozen=True)
class ViewSpec:
    id: str
    title: str
    builder: str
    default_visible: bool = True
    note: str = ""


@dataclass(frozen=True)
class ChartSpec:
    kind: str
    axes: tuple = ()
    series: tuple = ()
    legend_policy: str = "toggle"
    exportable: bool = False


@dataclass(frozen=True)
class PanelSpec:
    id: str
    title: str
    slot: str
    required_metrics: tuple = ()
    default_visible: bool = True


VIEW_SPECS = (
    ViewSpec("overview", "① 概览", "overview", True, "评分 + 四指标 + 双榜 + 快照"),
    ViewSpec("detail", "⑥ 明细", "detail", True, "只读明细（核心/扩展/用户分组）"),
    ViewSpec("source", "⑦ 数据来源", "source", True, "来源回执/口径说明"),
    ViewSpec("trend", "② 资金走势", "trend", False, "后续：归一化/绝对值走势"),
    ViewSpec("structure", "③ 资金结构", "structure", False, "后续：20日全景/净申赎/成交额"),
    ViewSpec("valuation", "④ 估值量价", "valuation", False, "后续：估值分位/量价"),
    ViewSpec("history", "⑤ 历史研究", "history", False, "后续：长周期/评分回溯"),
)


def visible_views() -> tuple[ViewSpec, ...]:
    return tuple(v for v in VIEW_SPECS if v.default_visible)


def view_spec(view_id: str) -> ViewSpec | None:
    key = str(view_id or "")
    return next((v for v in VIEW_SPECS if v.id == key), None)
