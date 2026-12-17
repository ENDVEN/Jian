"""全局主题系统（★2.30 / THEME-DARK T0–T4）。

【分层】
  1. **令牌层**：`ThemeTokens`（语义 token：画布/卡片/边框/文字三级/强调/正负/状态/热区/表格/图表）
     与 `ThemeSpec`（主题元数据 + 令牌 + 旧配色翻译策略）。
  2. **注册表**：`THEME_SPECS` / `THEMES` / `register_theme()` / `unregister_theme()` /
     `available_themes()`。内置两套：「松烟·墨青」浅色（默认，保持历史外观不变）与深色。
     **后续新增特色主题只写一个模块 → 构造一份 `ThemeTokens` → `register_theme(ThemeSpec(...))`**，
     设置页选项、旧页面 QSS/自绘配色翻译、应用调色板、pyqtgraph 图表配色全部自动跟随，
     不需要改任何页面代码。
  3. **旧配色翻译层**：软件历史页面/控件里存在大量「Porcelain & Cobalt」时代的硬编码颜色
     （#1976D2 / #FFFFFF / #E5EAF0 …）。这里维护 `LEGACY_ROLE_MAP`：把旧颜色字面量映射到
     **语义 token 名**；在非浅色主题下 `theme_color()/theme_qss()` 统一把这些旧颜色翻译成
     当前主题的对应 token。内置浅色主题 `legacy_translate=False`（恒等，保证旧外观逐像素不变）。
     未来主题如需自定义某个旧颜色的去向，可在 `ThemeSpec(legacy_overrides=(("#123456", "accent"),))`
     里给单条覆盖（值可以是 token 名或具体颜色）。
  4. **Qt 运行时**：见 `ui/theme_runtime.py`（`setStyleSheet` 边界翻译、全局调色板、
     pyqtgraph 刷新、跟随系统切换）—— 本文件保持纯 Python，不依赖 Qt，便于 unit 层测试。

【内置配色「松烟·墨青」】
  中性色占大面积 + 单一品牌黛蓝 accent；方向用色系（松绿/朱砂），确定性用饱和度与实心/浅底描边区分；
  疑似进场=青瓷、疑似离场=灰玫、腾挪=鸢尾、常规=石板灰、中性=银灰。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace

__all__ = [
    "ThemeTokens", "LIGHT", "DARK", "THEMES", "ThemeSpec", "THEME_SPECS",
    "theme_tokens", "current_theme_name", "current_theme", "set_theme",
    "theme_spec", "available_themes", "register_theme", "unregister_theme",
    "resolve_theme_name", "is_dark_theme", "theme_color", "theme_qss", "qcolor",
    "contrast_ratio", "relative_luminance",
    "LEGACY_ROLE_MAP", "LEGACY_ROLE_GROUPS", "AUTO_THEME",
]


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
    bg="#EEF2F7",
    surface="#FFFFFF",
    surface_alt="#F5F8FC",
    border="#D5DEEB",
    border_strong="#B8C4D6",
    text="#0B1220",
    text_secondary="#2F3B4D",
    muted="#4B5A70",
    faint="#5F6F84",
    accent="#24458A",
    accent_hover="#1B3670",
    accent_soft="#E5ECF8",
    accent_border="#AFC2E4",
    on_accent="#FFFFFF",
    positive="#0B6B4B",
    positive_soft="#DDF3E9",
    positive_border="#8FD0B7",
    negative="#B42318",
    negative_soft="#FCE5E3",
    negative_border="#F0ABA4",
    warning="#8A5300",
    warning_soft="#FAF1DD",
    warning_border="#E8D2A6",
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
    heat="#C77A00",
    heat_text="#8A5300",
    heat_soft="#FAF1DD",
    heat_border="#E8D2A6",
    track="#E1E8F1",
    table_head="#F3F6FB",
    row_hover="#F4F8FE",
    row_selected="#E5ECF8",
    group_bg="#EEF3FA",
    tone_idle="#7A8799",
    tone_quiet="#58687C",
    tone_mild="#8A5300",
    tone_strong="#A8552E",
    tone_very="#B42318",
    chart_1="#25458A",
    chart_2="#0F7A82",
    chart_3="#5B4BC4",
    chart_4="#C77A00",
)

DARK = ThemeTokens(
    name="dark",
    bg="#0B1017",
    surface="#121A24",
    surface_alt="#182230",
    border="#2A384A",
    border_strong="#3A4A5F",
    text="#F1F5FA",
    text_secondary="#C3CEDD",
    muted="#96A4B8",
    faint="#8493A8",
    accent="#93ADE8",
    accent_hover="#ADC2F0",
    accent_soft="rgba(147,173,232,.16)",
    accent_border="rgba(147,173,232,.40)",
    on_accent="#0B1017",
    positive="#5FD0A6",
    positive_soft="rgba(95,208,166,.14)",
    positive_border="rgba(95,208,166,.38)",
    negative="#F08A84",
    negative_soft="rgba(240,138,132,.14)",
    negative_border="rgba(240,138,132,.38)",
    warning="#E0B85F",
    warning_soft="rgba(224,184,95,.14)",
    warning_border="rgba(224,184,95,.38)",
    watch_entry="#6FB9C2",
    watch_entry_soft="rgba(111,185,194,.14)",
    watch_entry_border="rgba(111,185,194,.38)",
    watch_exit="#D08E9B",
    watch_exit_soft="rgba(208,142,155,.14)",
    watch_exit_border="rgba(208,142,155,.38)",
    normal_flow="#9FB0C4",
    normal_soft="rgba(159,176,196,.14)",
    normal_border="rgba(159,176,196,.32)",
    turnover="#9C9EE8",
    turnover_soft="rgba(156,158,232,.14)",
    turnover_border="rgba(156,158,232,.38)",
    heat="#E8A45C",
    heat_text="#E8A45C",
    heat_soft="rgba(232,164,92,.14)",
    heat_border="rgba(232,164,92,.38)",
    track="#263345",
    table_head="#182230",
    row_hover="#1B2737",
    row_selected="#1D3050",
    group_bg="#182331",
    tone_idle="#8D9BB0",
    tone_quiet="#9FB0C4",
    tone_mild="#E0B85F",
    tone_strong="#E8A45C",
    tone_very="#F08A84",
    chart_1="#93ADE8",
    chart_2="#6FB9C2",
    chart_3="#9C9EE8",
    chart_4="#E8A45C",
)

THEMES = {"light": LIGHT, "dark": DARK}


# ==========================================
# 旧配色（Porcelain & Cobalt）→ 语义 token 角色表
# ==========================================
# 键 = 历史页面/QSS/自绘代码里写死的旧颜色（统一展开成 #RRGGBB 大写）；
# 值 = 当前主题 ThemeTokens 的字段名（或 `ThemeSpec.legacy_overrides` 给的具体颜色）。
# 说明：
#   · 内置浅色主题 legacy_translate=False ⇒ 这些映射不生效（旧界面颜色逐像素保持原样）；
#   · 其他主题 legacy_translate=True ⇒ theme_qss()/theme_color() 自动按此表翻译；
#   · 未收录的颜色保持原样（不会误伤用户自定义的图表线色等数据颜色）；
#   · 颜色如果已经是当前主题的某个 token 值，也保持原样（避免二次翻译 token 化组件）。
LEGACY_ROLE_GROUPS = {
    "surface": (
        "#FFFFFF",
    ),
    "surface_alt": (
        "#EEF1F5", "#EEF1F6", "#EFF3F8", "#F0F2F4", "#F0F2F5", "#F0F2F6",
        "#F0F3F7", "#F0F3F8", "#F1F4F9", "#F2F4F8", "#F2F5F9", "#F2F5FA",
        "#F2F5FB", "#F2F7FE", "#F3F7FF", "#F3F8FE", "#F4F6FA", "#F4F7FB",
        "#F4F8FF", "#F4F9FF", "#F5F5F5", "#F5F6F8", "#F5F7FA", "#F5F8FD",
        "#F5F8FF", "#F6F8FC", "#F6F9FF", "#F7F8FA", "#F7F9FC", "#F7FAFF",
        "#F7FBFF", "#F8FAFC", "#F8FAFD", "#FAFAFA", "#FAFBFC", "#FAFBFD",
        "#FAFCFF", "#FBFBF7", "#FBFCFE", "#FCFDFF", "#FDFDF9",
        "#FFFDF7",
    ),
    "row_hover": (
        "#EAF3FE", "#EDF2FF", "#EEF3FF", "#EEF4FB", "#EEF4FD", "#F1F7FF",
        "#F2F8FF",
    ),
    "accent_soft": (
        "#C6D6FB", "#C9D8FB", "#CFE3FF", "#D3DFF8", "#D6E1FB", "#D6E8FA",
        "#D6E8FF", "#D7E0F3", "#D7E2F2", "#D8E0EE", "#D8E2F8", "#E1E8F7",
        "#E3F2FD", "#E7EDFB", "#E8F1FB", "#E8F1FF", "#E8F2FE",
    ),
    "accent_border": (
        "#9EB5EA", "#9FB5E8", "#A9C7EA", "#AFC7E3", "#B6D4F7", "#B7D3F0",
        "#B8C6D8", "#B8C6DE", "#B8C9ED", "#B9C8E2", "#B9CFE6", "#BBDEFB",
        "#BFC9D8", "#C7D3E6", "#C9D2DE", "#C9D3E0", "#C9D6E5", "#CBD6E4",
        "#D1D9E6",
    ),
    "accent": (
        "#0D47A1", "#0D5BB5", "#1976D2", "#2856D8", "#90CAF9",
    ),
    "accent_hover": (
        "#1257A8", "#1565C0", "#3D6CE7",
    ),
    "positive": (
        "#1B5E20", "#1B7F3B", "#256B34", "#2E7D32", "#2F7B62", "#4CAF50",
        "#81C784",
    ),
    "positive_soft": (
        "#D6EEDA", "#DFF3E5", "#E8F5E9", "#EAF7EE", "#EDF7ED", "#F2FAF4",
    ),
    "positive_border": (
        "#A5D6A7", "#BFE3C8", "#C8E6C9",
    ),
    "negative": (
        "#9A3F37", "#A5453D", "#B3261E", "#B71C1C", "#C0493D", "#C62828",
        "#C76B5E", "#D32F2F", "#E53935", "#E57373", "#E58A7D", "#E9564F",
        "#F44336",
    ),
    "negative_soft": (
        "#F0DAD7", "#FBEFED", "#FDECEA", "#FFCDD2", "#FFEBEE",
    ),
    "negative_border": (
        "#E0A39A", "#E0BDB9", "#ECC9C5", "#EF9A9A", "#F5C6C0",
    ),
    "warning": (
        "#815A22", "#8A4B00", "#8A5A00", "#8A5A16", "#8D6E00", "#9A6B32",
        "#9F763B", "#A9752C", "#B07A2B", "#B08A5A", "#E65100", "#EF6C00",
        "#F57C00", "#FF6F00", "#FFB74D", "#FFD54F",
    ),
    "warning_soft": (
        "#FBE3D6", "#FBF5E8", "#FBF6EC", "#FFF3E0", "#FFF5E7", "#FFF8E1",
        "#FFFAF1", "#FFFDE7",
    ),
    "warning_border": (
        "#EADCC5", "#EADCC6", "#ECD3AE", "#ECD9B6", "#EFDFC6", "#F5D5A8",
        "#FFCC80", "#FFE082", "#FFE0B2", "#FFECB3",
    ),
    "heat": (
        "#FB8C00", "#FF9800",
    ),
    "heat_text": (
        "#B26A00", "#B46A1F",
    ),
    "turnover": (
        "#6A1B9A", "#7E57C2", "#9C27B0",
    ),
    "turnover_soft": (
        "#E6D6F5", "#FBF6FF",
    ),
    "chart_1": (
        "#1E88E5", "#2196F3",
    ),
    "chart_2": (
        "#00838F", "#00897B", "#00A38B", "#26A69A",
    ),
    "text": (
        "#000000", "#18202D", "#1A1A1A", "#1D2A3D", "#1E1E1E", "#1E2633",
        "#1F2430", "#1F2A37", "#20242C", "#212121", "#263238", "#263547",
        "#273445", "#2D2D2D", "#333333",
    ),
    "text_secondary": (
        "#26364B", "#2C3A4D", "#334052", "#334155", "#33475B", "#344257",
        "#354153", "#36465A", "#37474F", "#3A4150", "#3A4250", "#3A4352",
        "#3A4759", "#3B4759", "#3C4552", "#424242", "#424B5A", "#455A64",
        "#4A5568",
    ),
    "muted": (
        "#4C5868", "#4C5A70", "#4E6078", "#546E7A", "#5A6474", "#5A6577",
        "#5A6675", "#5B6472", "#5D6878", "#5E6B7D", "#5F6B7B", "#607D8B",
        "#616161", "#616B7A", "#64748B", "#697281", "#6B7280", "#6B7684",
        "#6C7685", "#757575", "#78909C", "#7A8392", "#7A8491", "#7A8596",
        "#7A8598", "#7C8999", "#7D8795", "#7E8998", "#8D6E63",
    ),
    "faint": (
        "#8A94A6", "#8B96A4", "#8C96A2", "#8C97A4", "#8D99A6", "#8E99A6",
        "#8F99A6", "#909BA8", "#90A4AE", "#919CA9", "#93A0B0", "#95A0AE",
        "#98A2AE", "#9AA3AE", "#9AA3B2", "#9AA4B0", "#9AA4B2", "#9AA5B1",
        "#9AA6B8", "#9E9E9E", "#A1887F",
    ),
    "border": (
        "#D9DEE8", "#D9E0EA", "#DCE3EC", "#DDE2EA", "#DDE3EC", "#DFE3EA",
        "#DFE5EF", "#DFE6EF", "#E0E0E0", "#E0E4EC", "#E1E3E6", "#E1E5EC",
        "#E3E7EF", "#E4E9F0", "#E6EAF0", "#E7EAF0", "#E7ECF3", "#E8ECF1",
        "#E8ECF2", "#E8EDF4", "#E9EDF3", "#EAEFF6", "#ECEEED", "#ECEEF3",
        "#EDF0F5", "#EDF1F6", "#EDF1F7", "#EDF2F8",
    ),
    "border_strong": (
        "#A7AEBE", "#B0B8C4", "#B0BEC5", "#B4BECB", "#B6BEC8", "#B6BEC9",
        "#B8C2D0", "#B8C3D4", "#BDBDBD", "#C3CAD4", "#C3CAD6", "#C9CFD9",
    ),
    "track": (
        "#D5DDE8", "#D8DEE8", "#EBEDF0", "#EDEDED", "#EEEEEE",
    ),
}

LEGACY_ROLE_MAP: dict[str, str] = {
    color: role for role, colors in LEGACY_ROLE_GROUPS.items() for color in colors
}


# ==========================================
# 主题规格与注册表（为后续特色主题预留接口）
# ==========================================
AUTO_THEME = "auto"


@dataclass(frozen=True)
class ThemeSpec:
    """一套可注册主题：元数据 + 令牌 + 旧配色翻译策略。

    新增主题示例（写在任意模块的 import 阶段即可）::

        from dataclasses import replace
        from ui.theme import DARK, ThemeSpec, register_theme

        MY = replace(DARK, name="midnight", accent="#7DD3FC", ...)
        register_theme(ThemeSpec(
            id="midnight", display_name="赛博午夜", kind="dark", tokens=MY,
            description="深蓝底 + 青色强调",
        ))

    - `kind`: "light" / "dark"（设置页「跟随系统」按它解析）；
    - `legacy_translate`: 是否把旧页面硬编码颜色按 `LEGACY_ROLE_MAP` 翻译成当前主题 token；
    - `legacy_overrides`: 单条旧颜色覆盖 `((旧色, "token名或颜色"), ...)`；
    - `order`: 设置页排序权重（小在前）。
    """

    id: str
    display_name: str
    kind: str
    tokens: ThemeTokens
    description: str = ""
    legacy_translate: bool = True
    legacy_overrides: tuple = ()
    order: int = 100
    builtin: bool = False


THEME_SPECS: dict[str, ThemeSpec] = {
    "light": ThemeSpec(
        id="light", display_name="浅色 · 松烟", kind="light", tokens=LIGHT,
        description="默认浅色（保持历史界面配色不变）",
        legacy_translate=False, order=10, builtin=True,
    ),
    "dark": ThemeSpec(
        id="dark", display_name="深色 · 墨青", kind="dark", tokens=DARK,
        description="深色画布 + 黛蓝强调（对比度已校准）",
        legacy_translate=True, order=20, builtin=True,
    ),
}

_current = "light"


def theme_tokens(name: str | None = None) -> ThemeTokens:
    key = str(name).strip().lower() if name else _current
    if key == AUTO_THEME:
        key = "light"
    spec = THEME_SPECS.get(key)
    return spec.tokens if spec is not None else LIGHT


def theme_spec(name: str | None = None) -> ThemeSpec:
    key = str(name).strip().lower() if name else _current
    if key == AUTO_THEME:
        key = "light"
    return THEME_SPECS.get(key, THEME_SPECS["light"])


def current_theme_name() -> str:
    return _current


def current_theme() -> ThemeSpec:
    return theme_spec(_current)


def is_dark_theme(name: str | None = None) -> bool:
    return theme_spec(name).kind == "dark"


def available_themes() -> tuple[ThemeSpec, ...]:
    """所有已注册主题（按 order → id 排序）—— 设置页/外部主题包的统一入口。"""
    return tuple(sorted(THEME_SPECS.values(), key=lambda s: (int(s.order), s.id)))


def register_theme(spec: ThemeSpec, *, replace: bool = False) -> ThemeSpec:
    """注册一套主题（供后续特色主题扩展；内置主题不可被静默覆盖）。

    - 未知字段/非法 id 直接抛 `ValueError`；
    - `replace=True` 时允许覆盖非内置主题（插件热重载用）；
    - `tokens.name` 自动同步为 `spec.id`。
    """
    if not isinstance(spec, ThemeSpec):
        raise ValueError("register_theme 需要 ThemeSpec")
    tid = str(spec.id or "").strip().lower()
    if not tid or any(ch.isspace() for ch in tid):
        raise ValueError(f"非法主题 id: {spec.id!r}")
    if tid == AUTO_THEME:
        raise ValueError("auto 是保留字，不能作为主题 id")
    kind = str(spec.kind or "light").strip().lower()
    if kind not in ("light", "dark"):
        kind = "dark" if kind == "dark" else "light"
    existing = THEME_SPECS.get(tid)
    if existing is not None:
        if existing.builtin or not replace:
            raise ValueError(f"主题已存在: {tid}")
    tokens = spec.tokens
    if tokens.name != tid:
        tokens = replace(tokens, name=tid)
    clean = ThemeSpec(
        id=tid, display_name=str(spec.display_name or tid), kind=kind,
        tokens=tokens, description=str(spec.description or ""),
        legacy_translate=bool(spec.legacy_translate),
        legacy_overrides=tuple(spec.legacy_overrides or ()),
        order=int(spec.order), builtin=bool(existing.builtin) if existing else False,
    )
    THEME_SPECS[tid] = clean
    THEMES[tid] = tokens
    return clean


def unregister_theme(theme_id: str) -> bool:
    """注销一个非内置主题（当前主题被注销时自动回落 light）。"""
    tid = str(theme_id or "").strip().lower()
    spec = THEME_SPECS.get(tid)
    if spec is None:
        return False
    if spec.builtin:
        raise ValueError(f"内置主题不可注销: {tid}")
    THEME_SPECS.pop(tid, None)
    THEMES.pop(tid, None)
    global _current
    if _current == tid:
        _current = "light"
    return True


def resolve_theme_name(name: str | None, system_dark: bool = False) -> str:
    """把偏好值（light / dark / auto / 自定义主题 id）解析成具体已注册主题 id。"""
    raw = str(name or "").strip().lower()
    if raw == AUTO_THEME:
        return "dark" if system_dark else "light"
    if raw in THEME_SPECS:
        return raw
    return "light"


def set_theme(name: str) -> ThemeTokens:
    """切换当前主题（内存态；立刻影响后续 theme_tokens()/theme_color()/theme_qss()）。"""
    global _current
    key = str(name or "").strip().lower()
    if key not in THEME_SPECS:
        raise ValueError(f"未知主题: {name}")
    _current = key
    return THEME_SPECS[key].tokens


# ==========================================
# 旧配色翻译（QSS 字符串 / 单个颜色字面量）
# ==========================================
_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b")
_NAMED_QSS_RE = re.compile(r"(?<![\w#-])(white|black)(?![\w-])", re.I)
_TOKEN_VALUE_CACHE: dict[int, set] = {}


def _token_values(spec: ThemeSpec) -> set:
    key = id(spec.tokens)
    vals = _TOKEN_VALUE_CACHE.get(key)
    if vals is None:
        vals = {str(v).strip().lower() for v in spec.tokens.as_dict().values()}
        _TOKEN_VALUE_CACHE[key] = vals
    return vals


def _normalize_hex(color: str) -> str | None:
    s = str(color or "").strip()
    if not s.startswith("#"):
        return None
    h = s[1:]
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return None
    try:
        int(h, 16)
    except ValueError:
        return None
    return "#" + h.upper()


def _resolve_role(role: str, spec: ThemeSpec) -> str | None:
    role = str(role or "").strip()
    if not role:
        return None
    tokens = spec.tokens
    if hasattr(tokens, role):
        return str(getattr(tokens, role))
    if role.startswith("#"):
        return role
    return None


def _overrides_map(spec: ThemeSpec) -> dict:
    out = {}
    for pair in spec.legacy_overrides or ():
        try:
            raw, target = pair
        except (TypeError, ValueError):
            continue
        key = _normalize_hex(raw) or (str(raw or "").strip().lower() if str(raw).strip().lower() in ("white", "black") else None)
        if key:
            out[key] = str(target)
    return out


_LIGHT_TOKEN_FIELDS: dict[str, str] = {}
for _fname, _fval in LIGHT.as_dict().items():
    if isinstance(_fval, str) and _fname != "name":
        _LIGHT_TOKEN_FIELDS.setdefault(str(_fval).strip().lower(), _fname)


def theme_color(color: str, name: str | None = None) -> str:
    """把单个旧颜色字面量翻译成当前主题颜色（浅色主题/未知颜色/已是 token 值 → 原样返回）。

    翻译顺序：
      1. 已是当前主题 token 值 → 原样保留（避免二次翻译 token 化组件）；
      2. 是内置浅色主题的某个 token 值 → 映射到当前主题同名字段
         （覆盖「浅色下构建、稍后切到深色」的 token 化 QSS）；
      3. 命中 `legacy_overrides` / `LEGACY_ROLE_MAP` → 对应语义 token；
      4. 未知颜色 → 原样返回（不误伤用户数据颜色）。
    """
    text = str(color or "")
    spec = theme_spec(name)
    if not spec.legacy_translate or not text:
        return text
    low = text.strip().lower()
    if low in _token_values(spec):
        return text
    if low in ("white", "black"):
        role = "surface" if low == "white" else "text"
        return _resolve_role(role, spec) or text
    key = _normalize_hex(text)
    if key is None:
        return text
    light_field = _LIGHT_TOKEN_FIELDS.get(key.lower())
    if light_field and hasattr(spec.tokens, light_field):
        return str(getattr(spec.tokens, light_field))
    overrides = _overrides_map(spec)
    target = overrides.get(key) or LEGACY_ROLE_MAP.get(key)
    if not target:
        return text
    resolved = _resolve_role(target, spec)
    return resolved if resolved else text


def theme_qss(qss: str, name: str | None = None) -> str:
    """把一段 QSS 里的旧颜色字面量翻译成当前主题颜色（浅色主题恒等返回）。"""
    if not qss:
        return qss
    spec = theme_spec(name)
    if not spec.legacy_translate:
        return qss
    text = str(qss)

    def _sub_hex(m: re.Match) -> str:
        return theme_color(m.group(0), spec.id)

    text = _HEX_RE.sub(_sub_hex, text)

    def _sub_named(m: re.Match) -> str:
        return theme_color(m.group(0), spec.id)

    return _NAMED_QSS_RE.sub(_sub_named, text)


_RGBA_TEXT_RE = re.compile(
    r"^rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)(?:\s*,\s*([0-9.]+))?\s*\)$",
    re.I,
)


def _qcolor_from_text(text: str):
    from PyQt6.QtGui import QColor  # noqa: PLC0415 —— 保持 theme.py 纯 Python 可单测

    raw = str(text or "").strip()
    m = _RGBA_TEXT_RE.match(raw)
    if m:
        r, g, b = (max(0, min(255, int(round(float(m.group(i)))))) for i in (1, 2, 3))
        alpha = 255
        if m.group(4) is not None:
            af = float(m.group(4))
            alpha = int(round(af * 255)) if af <= 1.0 else int(round(af))
        return QColor(r, g, b, max(0, min(255, alpha)))
    return QColor(raw)


def qcolor(value, name: str | None = None):
    """旧颜色字面量 → QColor（按当前主题翻译；支持 `#RRGGBB` 与 CSS `rgba(...)` token）。

    供自绘/图表代码用：pyqtgraph 的 `mkPen/mkBrush/TextItem` 与 Qt `QColor` 都不接受
    CSS `rgba(...)` 字符串，这里统一转成 `QColor`（含 alpha），深色主题的 soft/border token 也能用。
    """
    raw = str(value or "")
    return _qcolor_from_text(theme_color(raw, name) or raw)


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
