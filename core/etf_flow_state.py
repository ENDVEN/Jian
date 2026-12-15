"""宽基 ETF 份额专题 · 单一 FilterState（★2.30 / ETF-FLOW-TOPIC P0）。

所有面板共用一份筛选状态；可序列化到用户偏好，供后续 ②-⑤ 页共用。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

__all__ = ["EtfFlowFilterState", "DEFAULT_FLOW_CALIBER", "DEFAULT_SIGNAL_VERSION"]

DEFAULT_FLOW_CALIBER = "share_subscription"
DEFAULT_SIGNAL_VERSION = "signal_v1"


@dataclass
class EtfFlowFilterState:
    start_date: str = ""
    end_date: str = ""
    codes: tuple[str, ...] = ()
    pool_groups: tuple[str, ...] = ("core", "extended", "user")
    flow_caliber: str = DEFAULT_FLOW_CALIBER
    signal_version: str = DEFAULT_SIGNAL_VERSION
    lookback_days: int = 45

    def normalized(self) -> "EtfFlowFilterState":
        groups = tuple(g for g in self.pool_groups
                       if g in ("core", "extended", "user")) or ("core", "extended", "user")
        codes = tuple(str(c).strip() for c in self.codes if str(c).strip())
        try:
            lookback = int(self.lookback_days)
        except (TypeError, ValueError):
            lookback = 45
        lookback = max(20, min(250, lookback))
        caliber = str(self.flow_caliber or DEFAULT_FLOW_CALIBER)
        if caliber not in ("share_subscription",):
            caliber = DEFAULT_FLOW_CALIBER
        version = str(self.signal_version or DEFAULT_SIGNAL_VERSION)
        return EtfFlowFilterState(
            start_date=str(self.start_date or "")[:10],
            end_date=str(self.end_date or "")[:10],
            codes=codes,
            pool_groups=groups,
            flow_caliber=caliber,
            signal_version=version,
            lookback_days=lookback,
        )

    def to_dict(self) -> dict:
        return asdict(self.normalized())

    @classmethod
    def from_dict(cls, raw) -> "EtfFlowFilterState":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            start_date=str(raw.get("start_date") or ""),
            end_date=str(raw.get("end_date") or ""),
            codes=tuple(raw.get("codes") or ()),
            pool_groups=tuple(raw.get("pool_groups") or ("core", "extended", "user")),
            flow_caliber=str(raw.get("flow_caliber") or DEFAULT_FLOW_CALIBER),
            signal_version=str(raw.get("signal_version") or DEFAULT_SIGNAL_VERSION),
            lookback_days=raw.get("lookback_days", 45),
        ).normalized()
