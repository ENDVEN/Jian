"""全局主题令牌（★2.30 / THEME-DARK T0；S2-3 全局深色主题先预留设计空间）。

- 所有颜色只通过语义 token 引用，不在新页面/QSS/自绘控件里写死 hex；
- `LIGHT` / `DARK` 两套 token；当前配色「松烟·墨青」：
  中性色占大面积 + 单一品牌黛蓝 accent；
  方向用色系（松绿/朱砂），确定性用饱和度与实心/浅底描边区分；
  疑似进场=青瓷、疑似离场=灰玫、腾挪=鸢尾、常规=石板灰、中性=银灰；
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
    # 强调色（品牌黛蓝）
    accent: str
    accent_hover: str
    accent_soft: str
    accent_border: str
    on_accent: str
    # 语义色：明确进/离
    positive: str
    positive_soft: str
    positive_border: str
    negative: str
    negative_soft: str
    negative_border: str
    warning: str
    warning_soft: str
    warning_border: str
    # 七态状态色（v3/v4 共用）：明确进/离用 positive/negative；以下用于疑似/常规/腾挪
    watch_entry: str
    watch_entry_soft: str
    watch_entry_border: str
    watch_exit: str
    watch_exit_soft: str
    watch_exit_border: str
    normal_flow: str
    normal_soft: str
    normal_border: str
    turnover: str
    turnover_soft: str
    turnover_border: str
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
    # 评分档位（旧规则 v1/v2 兼容）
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
    bg="#F3F5F8",
    surface="#FFFFFF",
    surface_alt="#F7F9FB",
    border="#E2E7EF",
    border_strong="#C8D1DE",
    text="#16202E",
    text_secondary="#445064",
    muted="#5E6B7E",
    faint="#647082",
    accent="#2F4B8F",
    accent_hover="#253D77",
    accent_soft="#E9EEF7",
    accent_border="#C6D3E8",
    on_accent="#FFFFFF",
    positive="#1E6B52",
    positive_soft="#E7F2ED",
    positive_border="#B6D6C8",
    negative="#B4403A",
    negative_soft="#F9EAE8",
    negative_border="#EBC3BF",
    warning="#8F6200",
    warning_soft="#FAF4E5",
    warning_border="#E8D8B4",
    watch_entry="#2F6F79",
    watch_entry_soft="#E6F1F3",
    watch_entry_border="#B6D5DA",
    watch_exit="#9E4F5F",
    watch_exit_soft="#F7EAED",
    watch_exit_border="#E4C5CC",
    normal_flow="#58687C",
    normal_soft="#EEF1F5",
    normal_border="#D2D9E3",
    turnover="#5458B8",
    turnover_soft="#ECECF9",
    turnover_border="#C8CAEE",
    heat="#D08A1C",
    heat_text="#96590A",
    heat_soft="#FBF3E4",
    heat_border="#ECD8B3",
    track="#E9EEF4",
    table_head="#F7F9FB",
    row_hover="#F4F8FD",
    row_selected="#EAF1FB",
    group_bg="#F1F5FA",
    tone_idle="#8B95A5",
    tone_quiet="#58687C",
    tone_mild="#8F6200",
    tone_strong="#A8552E",
    tone_very="#B4403A",
    chart_1="#2F4B8F",
    chart_2="#2F6F79",
    chart_3="#5458B8",
    chart_4="#D08A1C",
)

DARK = ThemeTokens(
    name="dark",
    bg="#0E131A",
    surface="#151C26",
    surface_alt="#1B2431",
    border="#2A3646",
    border_strong="#3B4A5F",
    text="#E9EEF5",
    text_secondary="#B7C3D3",
    muted="#8C99AB",
    faint="#7D8A9C",
    accent="#8FA8E0",
    accent_hover="#A9BDEA",
    accent_soft="rgba(143,168,224,.14)",
    accent_border="rgba(143,168,224,.36)",
    on_accent="#0E131A",
    positive="#5CC49B",
    positive_soft="rgba(92,196,155,.12)",
    positive_border="rgba(92,196,155,.34)",
    negative="#E58A84",
    negative_soft="rgba(229,138,132,.12)",
    negative_border="rgba(229,138,132,.34)",
    warning="#DDB45F",
    warning_soft="rgba(221,180,95,.12)",
    warning_border="rgba(221,180,95,.34)",
    watch_entry="#6FB9C2",
    watch_entry_soft="rgba(111,185,194,.12)",
    watch_entry_border="rgba(111,185,194,.34)",
    watch_exit="#D08E9B",
    watch_exit_soft="rgba(208,142,155,.12)",
    watch_exit_border="rgba(208,142,155,.34)",
    normal_flow="#9FB0C4",
    normal_soft="rgba(159,176,196,.12)",
    normal_border="rgba(159,176,196,.30)",
    turnover="#9C9EE8",
    turnover_soft="rgba(156,158,232,.12)",
    turnover_border="rgba(156,158,232,.34)",
    heat="#E8A45C",
    heat_text="#E8A45C",
    heat_soft="rgba(232,164,92,.14)",
    heat_border="rgba(232,164,92,.36)",
    track="#263345",
    table_head="#182230",
    row_hover="#1B2737",
    row_selected="#1D3050",
    group_bg="#182331",
    tone_idle="#8D9BB0",
    tone_quiet="#9FB0C4",
    tone_mild="#DDB45F",
    tone_strong="#E8A45C",
    tone_very="#E58A84",
    chart_1="#8FA8E0",
    chart_2="#6FB9C2",
    chart_3="#9C9EE8",
    chart_4="#E8A45C",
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
