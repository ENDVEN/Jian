"""宽基 ETF 份额专题 · 单一 FilterState（★2.30 / ETF-FLOW-TOPIC P0）。

所有面板共用一份筛选状态；可序列化到用户偏好，供后续 ②-⑤ 页共用。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

__all__ = ["EtfFlowFilterState", "DEFAULT_FLOW_CALIBER", "DEFAULT_SIGNAL_VERSION",
           "SIGNAL_VERSIONS", "DEFAULT_LOOKBACK_DAYS"]

DEFAULT_FLOW_CALIBER = "share_subscription"
DEFAULT_SIGNAL_VERSION = "signal_v4"
SIGNAL_VERSIONS = ("signal_v1", "signal_v2", "signal_v3", "signal_v4")
# ★2.31 / 历史回看 B：首次刷新默认拉长约 6 个月（≈120 个交易日）
DEFAULT_LOOKBACK_DAYS = 120


@dataclass
class EtfFlowFilterState:
    start_date: str = ""
    end_date: str = ""
    codes: tuple[str, ...] = ()
    pool_groups: tuple[str, ...] = ("core", "extended", "user")
    flow_caliber: str = DEFAULT_FLOW_CALIBER
    signal_version: str = DEFAULT_SIGNAL_VERSION
    lookback_days: int = DEFAULT_LOOKBACK_DAYS

    def normalized(self) -> "EtfFlowFilterState":
        groups = tuple(g for g in self.pool_groups
                       if g in ("core", "extended", "user")) or ("core", "extended", "user")
        codes = tuple(str(c).strip() for c in self.codes if str(c).strip())
        try:
            lookback = int(self.lookback_days)
        except (TypeError, ValueError):
            lookback = DEFAULT_LOOKBACK_DAYS
        lookback = max(20, min(250, lookback))
        caliber = str(self.flow_caliber or DEFAULT_FLOW_CALIBER)
        if caliber not in ("share_subscription",):
            caliber = DEFAULT_FLOW_CALIBER
        version = str(self.signal_version or DEFAULT_SIGNAL_VERSION)
        if version not in SIGNAL_VERSIONS:
            version = DEFAULT_SIGNAL_VERSION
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
        # 旧规则 v1/v2/v3 在偏好中迁移到 v4（两层模型：七态门控 + 连续强度）
        raw_version = str(raw.get("signal_version") or DEFAULT_SIGNAL_VERSION)
        if raw_version in ("signal_v1", "signal_v2", "signal_v3"):
            raw_version = DEFAULT_SIGNAL_VERSION
        lb = raw.get("lookback_days", DEFAULT_LOOKBACK_DAYS)
        # 旧默认 45 天迁移到新默认 120 天（历史回看 B）
        try:
            if int(lb) == 45:
                lb = DEFAULT_LOOKBACK_DAYS
        except (TypeError, ValueError):
            lb = DEFAULT_LOOKBACK_DAYS
        return cls(
            start_date=str(raw.get("start_date") or ""),
            end_date=str(raw.get("end_date") or ""),
            codes=tuple(raw.get("codes") or ()),
            pool_groups=tuple(raw.get("pool_groups") or ("core", "extended", "user")),
            flow_caliber=str(raw.get("flow_caliber") or DEFAULT_FLOW_CALIBER),
            signal_version=(raw_version
                            if raw_version in SIGNAL_VERSIONS
                            else DEFAULT_SIGNAL_VERSION),
            lookback_days=lb,
        ).normalized()
