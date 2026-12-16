"""全局主题令牌（★2.30 / THEME-DARK T0；S2-3 全局深色主题先预留设计空间）。

- 所有颜色只通过语义 token 引用，不在新页面/QSS/自绘控件里写死 hex；
- `LIGHT` / `DARK` 两套 token 与 `design/2.30-etf-flow-ui/README.md` 对齐；
- 当前默认浅色；本期不做全局切换 UI，`set_theme` 仅作内存态供测试/后续设置页使用；
- 纯 Python，不依赖 Qt（对比度测试可在 unit 层跑）。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

__all__ = ["ThemeTokens", "LIGHT", "DARK", "THEMES", "theme_tokens",
           "current_theme_name", "set_theme", "contrast_ratio", "relative_luminance"]


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    # 基础面与边框
    bg: str
    surface: str
    surface_alt: str
    border: str
    border_strong: str
    # 文字三级
    text: str
    text_secondary: str
    muted: str
    faint: str
    # 强调色
    accent: str
    accent_hover: str
    accent_soft: str
    accent_border: str
    # 语义色
    positive: str
    positive_soft: str
    positive_border: str
    negative: str
    negative_soft: str
    negative_border: str
    warning: str
    warning_soft: str
    warning_border: str
    # signal_v3 状态色：明确进/离用 positive/negative；以下仅用于疑似/常规
    watch_entry: str
    watch_entry_soft: str
    watch_entry_border: str
    watch_exit: str
    watch_exit_soft: str
    watch_exit_border: str
    normal_flow: str
    normal_soft: str
    normal_border: str
    # 放量热区：填充色与文字色分离（浅色 heat 对比度不足，文字用 heat_text）
    heat: str
    heat_text: str
    heat_soft: str
    heat_border: str
    # 图表/表格
    track: str
    table_head: str
    row_hover: str
    row_selected: str
    group_bg: str
    # 评分档位
    tone_idle: str
    tone_quiet: str
    tone_mild: str
    tone_strong: str
    tone_very: str
    # 图表系列（预留）
    chart_1: str
    chart_2: str
    chart_3: str
    chart_4: str

    def as_dict(self) -> dict:
        return asdict(self)


LIGHT = ThemeTokens(
    name="light",
    bg="#F4F6FA",
    surface="#FFFFFF",
    surface_alt="#F8FAFD",
    border="#E2E8F1",
    border_strong="#CBD5E3",
    text="#172033",
    text_secondary="#445066",
    muted="#5E6B7E",
    faint="#647185",
    accent="#2457D6",
    accent_hover="#1D48B8",
    accent_soft="#EAF1FF",
    accent_border="#C8D8FB",
    positive="#167A5B",
    positive_soft="#E8F5EF",
    positive_border="#B9E0D0",
    negative="#C0392B",
    negative_soft="#FCECEA",
    negative_border="#F2C4BF",
    warning="#965A00",
    warning_soft="#FFF5E0",
    warning_border="#F0D7A6",
    watch_entry="#0E7490",
    watch_entry_soft="#E6F4F7",
    watch_entry_border="#B5DDE6",
    watch_exit="#9A5B00",
    watch_exit_soft="#FFF5E0",
    watch_exit_border="#F0D7A6",
    normal_flow="#475569",
    normal_soft="#EEF2F7",
    normal_border="#D5DDE8",
    heat="#E8590C",
    heat_text="#B8420A",
    heat_soft="#FFF1E8",
    heat_border="#F6CDB6",
    track="#EDF1F7",
    table_head="#F7F9FC",
    row_hover="#F4F8FF",
    row_selected="#ECF3FF",
    group_bg="#F1F5FB",
    tone_idle="#8B96A8",
    tone_quiet="#4F78C7",
    tone_mild="#C9861A",
    tone_strong="#D9651A",
    tone_very="#C0392B",
    chart_1="#2457D6",
    chart_2="#0E9F8A",
    chart_3="#7C5CFC",
    chart_4="#E8590C",
)

DARK = ThemeTokens(
    name="dark",
    bg="#0D1117",
    surface="#151C26",
    surface_alt="#1A2330",
    border="#273446",
    border_strong="#3A4A61",
    text="#E8EEF7",
    text_secondary="#B9C6D8",
    muted="#8D9BB0",
    faint="#7F8EA4",
    accent="#6EA8FF",
    accent_hover="#8DBBFF",
    accent_soft="rgba(110,168,255,.14)",
    accent_border="rgba(110,168,255,.36)",
    positive="#3DDC97",
    positive_soft="rgba(61,220,151,.12)",
    positive_border="rgba(61,220,151,.34)",
    negative="#FF7A7A",
    negative_soft="rgba(255,122,122,.12)",
    negative_border="rgba(255,122,122,.34)",
    warning="#F5B942",
    warning_soft="rgba(245,185,66,.12)",
    warning_border="rgba(245,185,66,.34)",
    watch_entry="#4DD0E1",
    watch_entry_soft="rgba(77,208,225,.12)",
    watch_entry_border="rgba(77,208,225,.34)",
    watch_exit="#FBBF24",
    watch_exit_soft="rgba(251,191,36,.12)",
    watch_exit_border="rgba(251,191,36,.34)",
    normal_flow="#9AAEC7",
    normal_soft="rgba(154,174,199,.12)",
    normal_border="rgba(154,174,199,.30)",
    heat="#FF9A5C",
    heat_text="#FF9A5C",
    heat_soft="rgba(255,154,92,.14)",
    heat_border="rgba(255,154,92,.36)",
    track="#263345",
    table_head="#182230",
    row_hover="#1B2737",
    row_selected="#1D3050",
    group_bg="#182331",
    tone_idle="#8D9BB0",
    tone_quiet="#6EA8FF",
    tone_mild="#F5B942",
    tone_strong="#FF9A5C",
    tone_very="#FF7A7A",
    chart_1="#6EA8FF",
    chart_2="#3DD6C0",
    chart_3="#A78BFA",
    chart_4="#FF9A5C",
)

THEMES = {"light": LIGHT, "dark": DARK}
_current = "light"


def current_theme_name() -> str:
    return _current


def set_theme(name: str) -> ThemeTokens:
    global _current
    key = str(name or "").strip().lower()
    if key not in THEMES:
        raise ValueError(f"未知主题: {name}")
    _current = key
    return THEMES[key]


def theme_tokens(name: str | None = None) -> ThemeTokens:
    key = str(name).strip().lower() if name else _current
    return THEMES.get(key, LIGHT)


def relative_luminance(hex_color: str) -> float:
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"仅支持 #RRGGBB: {hex_color}")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

    def f(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)
