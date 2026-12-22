"""宽基 ETF 份额专题 · 视图规格注册表（★2.30 / ETF-FLOW-TOPIC P0；M2 2.36）。

页面只消费规格：新增一个页面/图表 = 注册一条规格 + builder，不改页面主干。
2026-12-16 用户拍板：M2 只保留 ② 资金走势 / ③ 资金结构（独立页签）；④ 估值量价、⑤ 历史研究整体移除。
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
    ViewSpec("overview", "概览", "overview", True,
             "暗线信号 + 明线四指标 + 明暗对照 + 三榜（放量/申购/明线资金）+ 快照"),
    ViewSpec("rescue", "救市监测", "rescue", True,
             "市场平均担保比例 · 自动压力区段 · 本地事件注记（只读）"),
    ViewSpec("trend", "资金走势", "trend", True, "归一化份额分组折线（分组可编辑）"),
    ViewSpec("cost", "成本跟踪", "cost", True,
             "全池统一波次轮次 · 成本/浮盈亏/出金行为（只读）"),
    ViewSpec("structure", "资金结构", "structure", True, "20日全景/净申赎/成交额"),
    ViewSpec("detail", "成分明细", "detail", True, "只读明细（核心/扩展/用户分组）"),
    ViewSpec("source", "数据来源", "source", True, "来源回执/口径说明"),
)


def visible_views() -> tuple[ViewSpec, ...]:
    return tuple(v for v in VIEW_SPECS if v.default_visible)


def view_spec(view_id: str) -> ViewSpec | None:
    key = str(view_id or "")
    return next((v for v in VIEW_SPECS if v.id == key), None)
