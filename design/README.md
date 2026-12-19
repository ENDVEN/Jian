---
status: reference
topic: 设计样板索引（已落地 / 历史参考 / 待做）
read_when: 想查某个设计目录对应哪个功能、是否已实现
skip_if: 已知具体样板文件
verified: 2026-12-16
---

# design/ 设计样板索引

> 本目录是 HTML 交互样板（"先方案后动手"的方案件），**不参与 app 运行**。
> 历史样板正文保持原样（其中"待办/讨论稿"是当时状态）；**当前是否已落地以本索引与 `docs/STATUS.md` 为准**。

| 目录 | 主题 | 状态 | 说明 |
|---|---|---|---|
| [`1.22-backtest-ui/`](1.22-backtest-ui/) | 回测页四套交互模型（摘要条 + 遮罩抽屉） | ✅ 已落地（1.22） | 长期设计参考；§10-14 版式分层样板 |
| [`1.23-trading-desk-ui/`](1.23-trading-desk-ui/) | 行情工作台版式（顶栏两行 + 图标轨 + 可折左栏 + chips） | ✅ 已落地（1.23） | 现状见 `ui/widgets/desk_*` |
| [`1.24-desk-sidebar-ui/`](1.24-desk-sidebar-ui/) | 侧边栏重设计 + ROADMAP R1–R16 | ✅ 主体已落地（1.24 / 1.25 / 1.34 / 1.84） | `ROADMAP.md` 是历史讨论稿；R4 组合配置已在 1.84–1.91 落地 |
| [`1.27-scan-breadth-ui/`](1.27-scan-breadth-ui/) | M2 全市场筛选 / M3 广度统计 | ✅ 已落地（1.28–1.35） | README 为立项讨论稿，已被实测改写；现状以 `docs/RULES.md` §7-B1/B2 与代码为准 |
| [`1.37-backtest-history/`](1.37-backtest-history/) | 回测历史存档 | ✅ 已落地（1.37） | 运行历史子页 |
| [`1.43-bg-download/`](1.43-bg-download/) | 后台下载队列 / 底部下载条 / 队列面板 | ✅ 已落地（1.43） | `ui/download_hub.py` + `ui/download_jobs.py` |
| [`1.46-run-history-ui/`](1.46-run-history-ui/) | 运行历史重做（M1/M2/M3 分型） | ✅ 已落地（1.46） | `ui/views/backtest_history.py` + `ui/widgets/backtest_history_ui.py` |
| [`1.54-settings-page/`](1.54-settings-page/) | 设置页样板 | ✅ 基础已落地（1.54 / 1.73）；⏳ S2-3 / S2-6 未动工 | 账号/下载/默认/存储/关于已接；外观与深色主题、快捷键仍待做 |
| [`1.58-param-sweep/`](1.58-param-sweep/) | 参数研究初版样板 | ✅ 已落地（1.58–1.67）；🔄 视觉方向已被 2.26 取代 | 统计口径仍以 `docs/plans/done/SWEEP.md` 为准 |
| [`1.60-formula-hub/`](1.60-formula-hub/) | 函数总库 A 管理台 + 统一浮窗 | ✅ 已落地（1.60–1.63） | 模型说明见 `docs/plans/done/HUB.md` |
| [`1.64-m2m3-restyle/`](1.64-m2m3-restyle/) | M2/M3 视觉统一 | ✅ 已落地（1.64） | — |
| [`1.72-m3-multi-plan-ui/`](1.72-m3-multi-plan-ui/) | M3 多方案 / 事件对齐 / 关系量化卡 | ✅ 已落地（1.72–1.77） | 期 0–4 全部交付；见 `docs/plans/done/M3-MULTI.md` |
| [`1.84-portfolio/`](1.84-portfolio/) | 组合页样板（一级页面） | ✅ 已落地（1.84–1.91） | README §4 仍写"待办"为历史正文；口径真源 `docs/plans/done/PORTFOLIO.md` |
| [`2.23-library-export/`](2.23-library-export/) | 函数总库导出/导入重设计 | ✅ 已落地（2.23 / 2.24）· 用户已验收 | 最终方向 V3 视觉 + V2 居中窗口；见 `docs/plans/done/FORMULA-EXPORT.md` |
| [`2.26-param-sweep-redesign/`](2.26-param-sweep-redesign/) | 参数研究 UX 重构（研究结论台 V1） | ✅ 已落地（2.26）· 用户已验收 | 见 `docs/plans/done/SWEEP-UX.md`；V2 向导明确不做 |
| [`2.28-range-detail/`](2.28-range-detail/) | 区间详情重做（大图 + 拖动选区手柄 + 自动预设 + 组合成分时间轴 + 教学） | ✅ 已落地（2.28）· 用户实机验收通过 | 样式稿按反馈更新；见 `docs/plans/done/SWEEP-UX.md` §11 |
| [`2.30-etf-flow-ui/`](2.30-etf-flow-ui/) | 国家队跟踪界面重设计（浅/深色 token · 仪表 · 满宽榜 · 专业明细表） | ✅ 已按样式稿实现并提交 2.35（待实机验收） | 用户 2026-12-16 确认 6 项取舍；配色「松烟·墨青」、signal_v4 两层模型、历史批量回补/方案 B（见本目录 README §六–§八）；全局深色 S2-3 见 `docs/plans/active/THEME-DARK.md` |
| [`2.36-etf-flow-m2/`](2.36-etf-flow-m2/) | 国家队跟踪 M2 样式样例 v2（② 资金走势 / ③ 资金结构 20 日全景） | ✅ v2 已落 Qt（工作区，待实机验收） | ② 保留（归一化份额 + 可编辑分组构成）；③ 单独开页签（v2 强化对比度/数据引导/对齐）；④ 估值量价、⑤ 历史研究整体移除；打开 `m2-sample.html` 查看 |
| [`2.43-index-valuation/`](2.43-index-valuation/) | 交易系统子分类「指数估值」主列表（8 分类含组合 · 9 列 · 动态分位着色 · 热力/角标/星号/陈旧/缺值/口径弹窗 · 详情占位） | ✅ 样式稿已评审并通过；Qt 主列表 2.43 已提交（2026-12-17） | 对应 `docs/plans/active/INDEX-VALUATION.md`；打开 `index.html`（`?theme=dark`、`?cat=hy&sort=pb_pct/zuhe/zx/cl`、`?modal=1`）；实机对照 `qt-*.png` 与 README |
| [`2.45-index-valuation-detail/`](2.45-index-valuation-detail/) | 指数详情样式稿（6 标签：估值走势 / ROE / 指数业绩 / 估值信息 / 阶段涨幅 / 成分股行业穿透（仅申万，关联基金占位）；000811.CSI 真实样例数据） | ✅ 样式稿已评审拍板（11条）；Qt 详情页已提交 2.46（含放大窗口优化，待实机验收） | 拍板结果与 Qt 落地规格见 `docs/plans/active/INDEX-VALUATION.md` §3.6 与本目录 README；打开 `index.html`（`?theme=dark`、`?tab=...`、`?metric=pb|xilv|rp&rpmode=ratio`）；样式稿截图 `light-*.png`/`dark-valuation.png`，Qt 对照截图 `qt-*.png`（含全屏放大 `qt-light-valuation-fullscreen.png` / `qt-dark-roe-fullscreen.png`） |
| [`2.53-etf-cost-tracking/`](2.53-etf-cost-tracking/) | 国家队跟踪「成本跟踪」样式稿（全池统一波次轮次 · NAV/VWAP 双口径 · 核心/宽区间双轨 · 置信度 · 历史出金获利区间 · 成员只读 · 调整轮次边界弹窗） | ✅ **样式稿已评审通过（2026-12-19，用户确认无需改版）；方案+样式稿提交 2.53、P1 核心初版提交 2.54（未 push）；P1/P2/P3 Qt 初版已落工作区待实机验收（未提交）** | 对应 `docs/plans/active/ETF-COST-TRACKING.md`；打开 `index.html`（`?theme=dark`、`?expand=hs300`、`?dialog=boundary`）；HTML 预览图 `light-main.png` / `dark-main.png` / `light-expanded.png` / `light-boundary.png`；Qt 对照截图 `qt-light-main.png` / `qt-dark-main.png` / `qt-light-boundary.png`；样例数据仅作版式/口径参照，**样式稿为 UI 验收标准** |
| [`2.57-rescue-monitor/`](2.57-rescue-monitor/) | 国家队跟踪「救市监测」样式稿 v3 + Qt 实现对照（救市压力 / 外部事件触发层 · 市场平均担保比例 · 压力阈值色带 · 自动压力区段 · 动态池联动 · 可选注记） | ✅ **样式 v3 + P0/P1/P2 已完成（2026-12-20 工作区待实机验收）：P0 数据源验证/增量刷新/离线包（已提交 2.57 `bc8e303`）；P1 动态宽基池区段窗口服务 + 本地注记存储；P2 Qt 页签/自绘主图/区段表/注记面板/独立刷新 Worker；unit 437/0、ui_smoke 96/0** | 对应 `docs/plans/active/RESCUE-MONITOR.md`；HTML `index.html`（`?theme=dark`、`?range=5y|3y|1y|10y|all`、`?bench=0`、`?episodes=0`）；预览 `light-main.png`/`dark-main.png`（HTML）与 `qt-light-main.png`/`qt-dark-main.png`（Qt 真实数据对照）；页签位置：概览 / 救市监测 / 资金走势 / 成本跟踪 / 资金结构 / 成分明细 / 数据来源；阈值命名：高压力区 / 压力敏感区 / 观察区 / 缓冲区；主表自动压力区段（量化列随动态宽基池重算），公开事件仅可选本地注记 |

## 未完成的设计相关事项

- 设置页 **S2-3 外观与个性化 / 深色主题**：已立项（`docs/plans/active/THEME-DARK.md`，排在 DATA-PACK 之后）；现阶段通过 `design/2.30-etf-flow-ui/` 预留浅/深 token 与 `ui/theme.py` 设计空间。
- 设置页 **S2-6 快捷键与交互**：目前只读列出，未做编辑。
- 宽基 ETF 份额专题（`docs/plans/active/ETF-FLOW-TOPIC.md`）：样式稿见 [`2.30-etf-flow-ui/`](2.30-etf-flow-ui/)，设计语言已确认，已按样式稿重做 M1 页面（工作区，待实机验收）。
- `1.24-desk-sidebar-ui/ROADMAP.md` **第七节「我提议的后续改进」P1–P9**（今天涨跌的数据日期、口径变更提示、配方 MRU、删除分级、分组净值曲线、主图最小高、rail 缺失提示、参数范围、组合再平衡第二阶段）：当时明确“不挡开工、待用户挑”，**尚未逐条纳入计划**，建议开工前逐条确认取舍。
