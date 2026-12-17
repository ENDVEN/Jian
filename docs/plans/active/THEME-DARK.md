---
status: active
topic: 全局深色主题 / S2-3 外观与个性化（设计令牌化）
read_when: 要新增页面/组件配色、要做深色模式或改设置页外观时
skip_if: 只是改单个页面某处颜色且不涉及主题体系
verified: 2026-12-17
---

# 全局深色主题 / S2-3 外观与个性化 · 计划

> **立项（用户 2026-12-16）**：全局深色主题与 S2-3 一起立项，但**排在 DATA-PACK 之后**再动工；现阶段只做设计空间预留（浅/深 token），不做全局切换开关。
> **2026-12-17 进度**：DATA-PACK 核对无未完成代码尾巴（仅余人工上传 Releases）；**T1–T4 已提交 2.41（用户初步实机测试无具体问题）** —— 可扩展主题注册表、旧配色统一翻译层（QSS/富文本/调色板/自绘/图表）、设置页「界面主题（浅色/深色/跟随系统/自定义主题）」即时切换；详见 §6。

## 1. 现状与目标

- 当前全软件默认浅色（Porcelain & Cobalt），大量页面 QSS 仍硬编码颜色；直接切深色会导致表格/文字不可读。
- 2026-12-16 国家队跟踪样式稿（`design/2.30-etf-flow-ui/`）已定义一套**浅/深语义 token**（画布、卡片、边框、文字三级、强调、正负、警告、放量热区、轨道、表头/hover/选中/分组行、评分档位色），并实测关键文字对比度 ≥ 4.5:1。
- 目标：把颜色从页面/QSS 中抽到 `ui/theme.py`（`ThemeTokens` + `LIGHT` / `DARK`），所有新页面只消费 token；后续按页面逐步迁移旧页面；最后在设置页 S2-3 提供外观切换与持久化。

## 2. 范围

### 本期（已授权，随国家队跟踪 UI 重做落地）✅ 2026-12-16 已实现（工作区）
- 新增 `ui/theme.py`：`ThemeTokens` dataclass、`LIGHT` / `DARK` 两套完整 token、`theme_tokens()` / `set_theme()`（内存态，默认 light）。
- 国家队跟踪页与相关组件全部 token 化：`ui/widgets/etf_flow_parts.py`（QSS 生成/仪表/条/卡片）、`ui/widgets/etf_flow_table.py`（model/delegate/header）、`ui/views/etf_flow.py`、`ui/views/trading_system.py`、`ui/dialogs/etf_flow_pool.py`；不再写死 hex（仅强调色上白字/兜底黑）。
- 深色 token 同步定义并通过 `tests/unit/test_theme_tokens.py` 关键对比度断言（≥4.5）；页面提供 `apply_theme()` 预留接口；**不做**全局切换按钮、不做偏好持久化、不强制迁移其他页面。
- 设计 token 命名与 `design/2.30-etf-flow-ui/README.md` 保持一致，后续页面直接复用。
- **S2-3a 界面比例尺（2026-12-16 工作区）**：设置页「外观与个性化」新增 `界面缩放`（auto / 100% / 125% / 150% / 200%，`ui_scale` 偏好，重启生效）。走 `QT_SCALE_FACTOR` 全局等比缩放而非单改字号，字号/间距/控件几何同比；auto 仅在宽屏按 Windows 缩放补足 `RoundPreferFloor` 归整，小屏保持 1.0（守住 §10-16）。新增 `tests/unit/test_ui_scale.py` 断言。**同轮修回归**：1080p 手选 200% 会让窗口只剩任务栏图标 ⇒ 启动按屏幕可用 DIP 自动回落到 125%，并把无框窗显式居中进可用区。

### 后续（DATA-PACK 之后）
- **T1 新页面/新组件**：默认使用 `theme_tokens()`，禁止新增硬编码 hex。
- **T2 设置页 S2-3**：外观选项（浅色/深色/跟随系统，按 Qt 能力决定）、写入偏好、启动时应用。
- **T3 旧页面迁移**：按页面分批迁移 QSS/自绘颜色（行情、回测、组合、数据管理、设置等）；每批出浅/深截图并跑冒烟。
- **T4 收口**：主题切换下全量冒烟/截图回归；文档与设计索引更新。

## 3. 约束

- 涨跌语义色沿用软件约定：**绿=正/涨，红=负/跌**；放量热区用暖橙 `--heat`，避免与红色下跌语义冲突。
- 填充色与文字色分离：浅色 `--heat`（#E8590C）在白色上对比度不足，文字必须用 `--heat-text`（#B8420A）；深色可同色。
- 颜色不是唯一编码：正负带 `+ / -` 符号、缺失用 `—`、时滞标「旧」、热区有图例。
- 深色模式不是简单反色：深色画布 `#0D1117`、卡片 `#151C26`、边框 `#273446`、文字 `#E8EEF7`、强调 `#6EA8FF`、正 `#3DDC97`、负 `#FF7A7A`；表格表头/hover/选中/分组行/轨道均有独立 token。
- 字体栈仍由主窗口统一注入；主题只改颜色，不改字体族。
- 现有 M1 数据/评分逻辑不变；仅 UI 重设计。

## 4. 估时（粗估）

- T0 本期（token 层 + 国家队跟踪页 token 化）：随 ETF-FLOW-TOPIC UI 重做一起完成。
- T2–T4 待 DATA-PACK 之后排期：约 6~10 人日（取决于旧页面迁移范围与设置页选项）。

## 5. 完成判据

- ① `ui/theme.py` 两套 token 完整、关键对比度有测试断言；
- ② 国家队跟踪页无硬编码颜色，浅/深 token 下均可读；
- ③ 后续新增页面只通过 token 取色；
- ④ S2-3 设置页与旧页面迁移按后续排期完成，切换主题后冒烟 0 失败。

---

## 6. T1–T4 实施记录（2026-12-17 · 已提交 2.41，用户初步实机测试无具体问题）

> 用户要求：从**整个系统层面**整体设计、调试，并**为后续特色主题预留接口**；本次完成主题体系 + 设置页切换 + 旧页面配色迁移 + 测试。

### 6.1 架构（五层）

| 层 | 文件 | 内容 |
|---|---|---|
| 令牌与注册表 | `ui/theme.py` | `ThemeTokens`（语义 token）；`ThemeSpec`（id/显示名/kind/tokens/`legacy_translate`/`legacy_overrides`/order）；`THEME_SPECS` / `THEMES` / `available_themes()` / `register_theme()` / `unregister_theme()` / `resolve_theme_name()`（`auto` 按系统深浅解析）；内置浅色（松烟，`legacy_translate=False` 保持历史外观恒等）与深色（墨青，`border` 调为 `#2A384A` 避免与旧文字色碰撞）。 |
| 旧配色翻译 | `ui/theme.py` | `LEGACY_ROLE_GROUPS` / `LEGACY_ROLE_MAP`：把历史硬编码 Porcelain & Cobalt 颜色（312 个）映射到**语义 token 角色**；`theme_color()` / `theme_qss()`：① 已是当前主题 token → 原样；② 是内置浅色 token 值 → 映射到当前主题同名字段（兼容浅色下构建的 token 化 QSS）；③ 旧色按角色表/主题单条覆盖翻译；④ 未收录颜色原样保留（不误伤用户数据颜色）；`qcolor()` 支持 `#RRGGBB` 与 `rgba(...)` token（pyqtgraph / QPainter 通用）。 |
| Qt 运行时 | `ui/theme_runtime.py`（新） | `install_theme_hooks()`：在 `QWidget.setStyleSheet` / `QLabel.setText` / `QWidget.setToolTip` 边界统一翻译并记住原始文本；`init_theme(app)`（启动）；`apply_theme(app[, name])`（**即时生效**）：设置主题 → 原生标题栏/菜单 `setColorScheme`（auto 交还系统并监听 `colorSchemeChanged`）→ 调色板 → pyqtgraph 配色 → 全量存活控件 QSS/富文本重刷 → token 化页面 `apply_theme()` → 图表就地重着色（背景/轴/标题/网格），不重建页面。 |
| 调色板与图表 | `ui/widgets/styles.py` / `ui/widgets/chart_style.py` / `main.py` | `apply_app_palette()` 改为主题驱动（浅色逐值与原值一致）；`chart_style` 新增 `chart_background()` / `theme_chart_bg()` / `apply_theme_palette()` / `apply_pyqtgraph_config()` / `refresh_charts_in_app()`，轴/网格/标题/叠层对比度按当前主题；`chart_host.setBackground('w')`、`draw_overlay`、`backtest_report`、`sweep_chart` 的 `'w'`/白底统一解析为当前主题底色；`main.py` 建窗前 `init_theme(app)`，启动占位改用 token + 开源字体栈（移除遗留专有字体名）。 |
| 自绘与设置 | 30+ `ui/**/*.py` / `ui/settings_registry.py` / `core/preferences.py` | `QColor("#旧色")` 等自绘/图表颜色改走 `theme_qcolor()/theme_color()`（扫掠图、区间图、组合时间轴、日历热力图、回测/复盘/收益图、表格前景色、标注颜色等）；富文本 HTML 由 `QLabel.setText` 钩子统一翻译；设置页新增 `appearance.theme`（`theme` 偏好，默认 `light`，`choices_fn` 动态列出内置 + 已注册自定义主题 + 跟随系统，`_AFTER_SET` 即时换肤）；`Item` 新增 `choices_fn` 动态枚举能力。 |

### 6.2 后续主题扩展接口（已预留）

- **新增主题**：任意模块构造 `ThemeTokens`（通常 `dataclasses.replace(DARK, name=..., accent=...)`）→ `register_theme(ThemeSpec(id=..., display_name=..., kind="dark", tokens=..., legacy_translate=True, legacy_overrides=(("#旧色", "token名或颜色"),), order=...))`；设置页下拉自动出现、旧页面 QSS/富文本/自绘/调色板/图表全部自动跟随，**无需改页面代码**；内置主题不可被覆盖/注销，`auto` 为保留字。
- **尚未做的外观续项**（后续 S2-3）：强调色独立选择、涨跌配色方案、字体族/字号、界面密度等，可在 `appearance` 组继续加项并复用 `ThemeTokens`；主题若要支持独立字体可另加 token 层（当前按 §3 约束只改颜色不改字体族）。

### 6.3 测试与验证（2026-12-17 工作区实测）

- unit：**304 / 0**（新增 `tests/unit/test_theme_system.py` 7 条：注册表/内置保护/auto 解析/自定义主题+设置项动态选项/浅色恒等/深色翻译/token 二次翻译与用户色保留/角色表与深色可读对比度）。
- ui_smoke：**55 / 0**（新增 `tests/ui_smoke/test_theme_ui.py` 4 条：QSS+富文本实时切换并恢复、设置页控件切主题并落偏好、未来主题注册后自动出现并可应用、auto 跟随系统）；`smoke_boot` **8 / 0**；`integration` **3 / 0**。
- 旧全量冒烟：`smoke_chart` **1080 / 0**；`smoke_pages_overlay` **1291 / 1**（唯一失败仍为已记录的本机 `000004.parquet` 环境断言；外观断言更新为 appearance 行数随注册表）。
- 离屏实机演练：深色启动下 10 页全部构造并切换无异常；浅→深→浅多次**实时切换**（含全部页面与 pyqtgraph 图表重着色）无异常；`check_docs.py` 通过，`MODULE_INDEX.md` 已重生成。

### 6.4 已知边界

- 旧页面 QSS 字符串仍以“浅色模板”形式写在代码里（这是 keep-light-identity 的选择），进入控件前统一由 `theme_qss()` 翻译；新页面/新组件按 T1 规范直接消费 `theme_tokens()`。
- 用户自定义的图表/标注数据颜色未收录到旧色表时保持原样（不强制改写数据颜色）；浅色主题保持逐像素原外观。
- 部分极低频仅启动构建一次的 pyqtgraph 数据项颜色（如 MACD 柱/个别图例序列色）属于数据语义色，切换主题后仍可读但不强制改色相；轴/标题/背景/网格会即时重着色。
- 主题切换需重建或重新进入才会刷新的极端自定义控件未逐一枚举；实测 10 页 + 弹窗/图表均通过。
