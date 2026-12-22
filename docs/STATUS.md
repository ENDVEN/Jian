---
status: active
topic: 项目当前状态（版本 / 在途 / 下一步 / 已知债）
read_when: 每次开工的第一读；回答"现在什么状态、下一步做什么"
skip_if: 已经在做具体某个文件的改动（那时只需本文件的"在途任务"一条）
verified: 2026-12-22
---

# STATUS · 当前状态（唯一状态源）

> 本文件是 **L1**：读完 `README.md` 再读这里，就够回答"现在到哪了、下一步干什么"。
> 版本号本体只有一个真源：`version.json`（+ commit 首词）。本文件不再抄第二份。

---

## 1. 版本与提交

| 项 | 值 |
|---|---|
| 版本 | **2.63**（`version.json` / `config/settings.py` / commit 首词 三处一致） |
| HEAD | 本版提交（`git log -1`）· `2.63 UI 冒烟 定时器清理 跨测试崩溃` |
| 推送 | ⬜ 本版已提交、待推送 |
| 工作区 | ✅ 无未提交改动（**2.63 已提交、待推送**：修复 UI 冒烟跨测试崩溃——`test_download_resilience.test_queue_panel_coalesces_progress_refresh` 遗留 120ms 单次定时器/临时 lambda 在后续测试 `processEvents()` 时触发已回收对象并让 PyQt abort；测试结束强制 stop/disconnect/deleteLater，面板信号改绑 QObject 方法 `_on_job_finished`；前序 2.62：CI 静态检查防回归；2.61：国家队跟踪 统一数据日 历史明线 三榜拆分）；历史留档（**2.55 已提交（未 push）：成本跟踪 页面 初版；非最终定档，存在待修问题，后续继续优化**）：`core/etf_cost_metrics.py` 增加单 ETF 局部证据→组内/全池共振置信度（`apply_cost_confidence`/`COST_CONFIDENCE_RULES`；局部明确封顶 0.80、组内 +0.08/全池 +0.10、share_only 只进观察/宽区间）、轮次边界置信度四因子、核心/宽成本与区间、`apply_round_overrides`；新增 `data/etf_flow_cost_service.py`（只读本地、上下文/结果缓存、指数点位历史+2组归一化 fallback、上一轮出货净流出/回流、出金三种展示、as-of 不泄漏未来）+ `etf_flow_round_overrides.json` 存储；新增成本页组件 `ui/widgets/etf_cost_parts.py` 与边界弹窗 `ui/dialogs/etf_flow_round_editor.py`，`etf_flow_specs.py` 页签顺序改为 `概览/资金走势/成本跟踪/资金结构/成分明细/数据来源`，`ui/views/etf_flow.py` 集成只读成本页（成本页隐藏编辑池、无成员编辑入口、懒加载）与调整轮次弹窗；Qt 对照截图 `design/2.53-etf-cost-tracking/qt-light-main.png` / `qt-dark-main.png` / `qt-light-boundary.png`；验证：unit **417 / 0**（+8）、integration **3 / 0**、ui_smoke 离屏 **92 / 0**（+1）；真实数据 12 轮/当前轮 2026-07-03 起/9 次拆分自动调整/指数点位 9 组历史源 + 2 组 fallback；成本服务首次 4.2s、缓存 0.001s、轮次切换 ~1.1s（待后续优化）。**2026-12-19 实机反馈优化（已随 2.55 提交）**：轮次时间轴日期叠字/乱码修复（两行裁剪+短年月）；轮次条下新增全池累计净流入日线窗口（点击轮次聚焦、滚轮缩放、拖动平移、双击回焦、选中轮色带+视图外方向提示+底部全览条）；精简页面文案/KPI 脚注/说明行；成员展开页改纯 QWidget 行布局（无嵌套滚动、全部铺开）并按样式稿调色；Qt 截图已更新。**2.54 已提交（未 push）：P0 原型 + P1 核心初版，默认值 8%/30%/20 交易日与出金三种展示已确认；2.53 已提交（未 push）：方案+样式稿；2.52 已推送**。 |
| 未提交优化 | 无（**2.63 已提交、待推送**：修复 UI 冒烟跨测试崩溃——CI 失败堆栈定位到 `test_etf_flow_ui.py` 的 `app.processEvents()` 触发了 `test_download_resilience.py` 残留 lambda：`test_queue_panel_coalesces_progress_refresh` 启动的 120ms 单次 `_progress_timer` 与临时 lambda 在用例结束后继续存活，落入后续测试事件循环且 panel/hub 已被 GC → 未捕获异常让 PyQt abort；已在该测试 `finally` 停表/解绑/disconnect/deleteLater，并将 `DownloadQueuePanel` 的 `hub.job_finished` lambda 改为 QObject 方法槽 `_on_job_finished`；全量 UI 冒烟在 Python 3.12 + `-u -X faulthandler` 下 **100 / 0**。前序 2.62 已提交：CI 静态检查防回归；2.61：2026-12-22 第二轮国家队跟踪——统一数据日 + 历史明线归档/东财代理 + 历史日期导向修复 + 三榜固定口径；数据源缺口与替代口径登记见 `plans/active/ETF-FLOW-TOPIC.md` §24）。历史记录：国家队跟踪概览「统一数据日」+ 三榜固定口径（放量榜 / 资金申购排行榜[原资金流向排行榜，始终份额净申购暗线] / 独立明线资金排行榜[主动净买入，历史缺失用东财代理并标非外盘−内盘]）——所有面板/四指标卡/双轨/榜单/快照/明细统一按同一数据日 D（最新=日线/份额/行情任一有数据的最近日，今天份额未披露仍看今天；历史只向前回退到最近可查看日，不因份额 T+1 跳回前一日）；份额待披露/未齐显示待披露/未齐并暂不评分，不借前一交易日；历史明线：每次刷新把腾讯行情快照按日归档本地（真实外盘−内盘，此后历史可用）+ 抓东财历史资金流（主力=超大单+大单，近约 121 交易日）作代理并明确标注非外盘−内盘 + 更早日期本地日线自算量价；明细新增「主力净流入·代(亿)」列；历史弹窗选择今天/最新数据日可直接查看（按钮「查看最新」、不标回补、不跳前一日），「回到最新」与选择最新数据日等价，待披露日提供「查看最近份额确认日 →」；同花顺资金流/高频/ETF净流接口实测仅端内不开放、无外盘内盘字段；实测 12-22 最新页成交额 654.71 亿/放量 1.28×/主动净买入 +100.98 亿/涨跌 -1.60%（份额待披露），12-21 历史页份额异动 +125.9 亿/放量 0.66× + 东财主力代理 +2.13 亿；详见 `plans/active/ETF-FLOW-TOPIC.md` §23。前序：2026-12-22 第一轮概览「明暗双轨」（§22）；2.60 数据源备源/自算扩面/本地备份；2.59 阶段 A 共享 parquet 缓存 + `pool_daily_flow` 向量化 + 成本/轮次热点优化 + `refresh_page` 仅重算当前页签，阶段 B `CostPageLoadWorker`/`RescuePageLoadWorker` 后台加载；质量批次 1/2 共用基准 mtime/LRU/回执缓存；成本跟踪第二轮/第三轮（净流出空态、出金阶段口径、置信度 v2、中证全指叠加、分区 v2 调整轮次、日线 ROE 风格、切页提速、CI 移除 QGraphicsOpacityEffect）；救市监测 P1/P2（动态池/两融分区/注记/页面） |
| 当前工作区 | **2.63 已提交待推送（UI 冒烟 定时器清理 跨测试崩溃修复）**：修复 2.62 后 CI UI 冒烟失败（`test_download_resilience` 遗留 120ms `_progress_timer` + lambda 落入后续测试 `processEvents()` 触发已回收对象）；历史留档（2.62 已提交）：CI 静态检查防回归（`gen_codemap` 只收 git 可见 .py、`version_commit` 提交前预检、UI 离屏插件显式绑定）；2.61：国家队跟踪统一数据日/历史明线归档与代理/三榜固定口径（`plans/active/ETF-FLOW-TOPIC.md` §22–§24）；更早（2.60）：D2 蛋卷备源（实测匹配 40/190，部分覆盖合并保留旧快照不混源）、D1 指数详情刷新失败回退旧缓存、D4 断源演练单测、离线包复用为本地备份（新增 `local_backup` 类别：个股/指数/组合自算历史 + 成分/基金缓存，随附孤立主源状态/维护回执；本机实测可导出 40 文件/约 0.9MB）、D3 本地自算扩面与断源持续积累（已有自算历史指数自动续收、刷新失败仍用本地底稿记录自算、联网补数步骤独立容错）；下一步待讨论：源站新增指数自适应补充、备源历史/更全覆盖。历史留档（已随 2.58 提交）：**2026-12-20 救市监测 P1/P2（2.57 已提交 `bc8e303`）**：P1 服务 `pool_flow_series`/`enrich_episode_windows`/`submit_table_episodes` + 缓存 key 纳池签名/两融/ETF/注记 mtime + 本地注记存储 `data/rescue_notes_store.py`（损坏降级/备份/重复 id 不丢条目）+ 9 条单测；P2 Qt 页签「救市监测」（概览后/走势前）+ `ui/widgets/etf_rescue_parts.py`（Hero 语义色统计/阈值条、自绘主图 4 档色带+自动区段阴影+中证全指可选右轴+悬停含融资余额、自动区段表、注记面板/对话框）+ `RescueRefreshWorker` + 独立刷新/后台增量刷新 + `apply_theme`/`refresh_page`/`refresh_on_show` 签名同步；Qt 真实数据截图 `design/2.57-rescue-monitor/qt-*.png`（池 24 只、最新 254.36%/观察区、段表 6 段）；验证：unit **437 / 0**、integration **3 / 0**、ui_smoke **96 / 0** |
| 最近三版 | **2.63** UI冒烟 定时器清理 跨测试崩溃修复 · **2.62** CI 静态检查 防回归 提交预检 · **2.61** 国家队跟踪 统一数据日 历史明线 三榜拆分 |

---

## 2. 冒烟基线（2026-12-17 实测 · 2.44 工作区）

| 命令 | 结果 |
|---|---|
| `python -u tests/smoke_chart.py` | **1080 / 0** |
| `python -u tests/smoke_pages_overlay.py` | **1291 / 1**（唯一失败为真实数据湖 `000004.parquet` 仅 4.9KB 导致的本机就绪度环境断言；其余全过） |
| `py tests/run_smoke.py`（并行） | chart **1080 / 0**；overlay 同上环境相关 1 失败 |
| `py -m unittest discover -s tests/unit -q` | **304 / 0**（新增主题系统 7 条：注册表/内置保护/auto/自定义主题+动态设置选项/浅色恒等/深色旧色翻译/token 二次翻译与用户色保留；另有离线数据包 8 条、主题 token、signal_v4、S2-3a 等） |
| `py -m unittest discover -s tests/integration -t . -v` | **3 / 0**（临时种子湖 → 读门面 → 期货独立分区 → 质量审计） |
| `py -m unittest discover -s tests/ui_smoke -t . -v` | **55 / 0**（新增主题 UI 4 条：QSS/富文本实时切换与恢复、设置页切主题落偏好、未来主题注册并应用、auto 跟随系统；另有离线数据包 UI 7 条等） |
| `py tests/ui_smoke/smoke_boot.py` | **8 / 0**（离屏启动 / 惰性建页 / 组合页首次可见 / 崩溃报告 / 修复 Worker 执行） |
| `.github/workflows/ci.yml` | `static` + `unit` + `integration` + `ui_smoke` 四个 job；unit 不联网、不读用户目录、不装 Qt；ui_smoke 用 `tests/seed_data.py` |

> 2026-12-17 工作区（2.43 + 2.44 均已提交，待验收）：unit **340 / 0** · integration **3 / 0** · ui_smoke **76 / 0**；阶段 A 数据底座已提交：① 打开即用 + 后台自动更新（启动/收盘后检查 + 失败有限重试，页面不再必须点更新）；② 快照 sidecar 元数据与失败可追溯（刷新失败保留旧缓存并标 `更新失败·沿用缓存`）；③ 本地历史每日幂等追加 + 参考站历史接口分批回填脚本（单只 000811 实测 2428 行/4 指标约 6s）；④ ProviderChain 多源框架；⑤ UI 来源/状态 chip + 非阻塞状态条（不再弹窗）；⑥ 离线包登记 `index_valuation` + `index_valuation_history`；⑦ 真实 Provider 刷新 190 只约 9.7s、落盘 188 只有效指数历史。阶段 B/C（本地个股 PE/PB 自算、国内校验/备源切换）待 S2 后按批准口径实施。

> 2026-12-17 2.46 已提交（S2 详情页 Qt，待实机验收）：unit **357 / 0**（+17 详情纯计算/服务/分位对齐）、integration **3 / 0**、ui_smoke **82 / 0**（+6 详情页；放大窗口断言已扩充）；旧冒烟 chart **1080 / 0**、overlay **1291 / 2**（既有本机数据水位 `000004` + `param_sweep.py` 402 行基线，非本轮引入）；`scripts/check_docs.py` 全过；对照截图 `design/2.45-index-valuation-detail/qt-*.png`（10 张，按样式稿样例 000811.CSI 渲染，含放大窗口 2 张）。

> 2026-12-18 2.47 已提交（阶段 B 个股估值自算，待实机验收/未 push）：unit **367 / 0**（+10 个股自算纯计算/服务/对账/自选组合接入）、integration **3 / 0**、ui_smoke **83 / 0**（+1 自选/组合自算 UI 展示）；旧冒烟 chart **1080 / 0**、overlay **1291 / 2**（同为既有本机数据水位 + `param_sweep.py` 基线）；真实自选+组合 9 只已补齐 6 季财报与不复权日线并落自算历史；对账 2026-11-26：PB 中位相对误差 0.10% / P90 0.38%（9/9 validated），外部快照 PE 为东财动态 PE（非 TTM）仅作参考。

> 2026-12-18 2.48 已提交（开发/可选辅助凭据入口，普通用户无需配置；待用户最终验收/未 push）：unit **373 / 0**（+6 同花顺凭据存储）、ui_smoke **85 / 0**（+2 设置入口/对话框）、integration **3 / 0**；overlay **1292 / 2**（既有基线）；同花顺仅开发验证/可选校对，不作为产品运行依赖。

> 2026-12-18 2.49 已提交（阶段 C 指数自算试点 + 关联基金/多行业 + 双击交互，待用户实机验收/未 push）：unit **379 / 0**（+6 阶段 C 自算/对账/试点记录 + 关联基金数据层/缓存/多行业等）、integration **3 / 0**、ui_smoke **89 / 0**（+关联基金标签与双击、组合页定位、多行业切换、成分股确认窗等）；旧冒烟 chart **1080 / 0**、overlay **1292 / 2**（既有基线）；离线 full 包已本地构建+校验通过（待人工上传 Releases）。

> 2026-12-18 2.51 已提交（指数估值 S3 收尾，已过用户 2 轮实机测试/未 push）：双路径数据源（常规巨潮分红 + 可选同花顺 API：估值快照 TTM 对账 / 除权除息优先源）；`data/hithink_feed.py`、`core/dividend.py`、`data/dividends.py` + 新分区 `dividend_event`；个股自算接入近 12 月股息率；指数自算 PE/PB 改用总市值权重校准（000811 20 日诊断 PE 中位 0.15%、PB 1.09%、ROE 0.94pp、股息率 0.036pp；19 validated/1 pending/0 mismatch）；真实 9 只自选/组合池 THS 基准 9/9 validated（PE 中位 0.32%、PB 0.59%）；unit **396 / 0**（+17）、integration **3 / 0**、ui_smoke 离屏 **89 / 0**；主源仍外部（实际 20 交易日积累继续）。

> 2026-12-19 2.52 已提交并推送 origin/main（指数估值 S3 收尾二批 + 历史异常清洗，待后续实机验收）：主源切换状态机（人工确认 + 自动回退外部 + 主表自算覆盖/来源标签）、阶段 C 扩面（`PILOT_CODES` 加 000300.SH + `--prepare` 批量补数；000300 真机小批量实测 11s）、组合自算历史与 ≥20 日分位（`portfolio_valuation_self` 分区）、自算后台维护服务/Worker/主窗口自动调度（`SelfCalcMaintenanceWorker`、`JIAN_AUTO_SELF_CALC`、限额与取消）、历史异常值清洗（恒生科技 2023-05-02 ROE -287920% 上游哨兵：三层拦截 + `--sanitize-cache`，本机 15 只受影响写回干净缓存）；unit **409 / 0**、integration **3 / 0**、ui_smoke 离屏 **91 / 0**；000300 自算试点补齐暂缓（raw 47/300、分红 80/300，对现有功能 0 影响）、实际 20 日积累/DP3/境外/F10 已记入 `plans/active/INDEX-VALUATION.md` 最低优先级/暂缓栏；主源仍外部。

> 2026-12-19 2.53 已提交（未 push，方案+样式）：国家队跟踪「成本跟踪（测算持仓成本）」方案与样式稿；用户已确认样式稿无需改版；下一步先跑 2018+ 长历史原型数据校准默认参数，再开始 P1+ 开发。

> 2026-12-19 成本跟踪第二轮（工作区待验收）：unit **420 / 0**（+3）、integration **3 / 0**、ui_smoke **92 / 0**（+成本页基准开关/弹窗缩放拆分合并/拖动分界/v2 保存断言）；旧 overlay 全量本次运行 180s 超时且为既有 2 项失败（数据水位 `000004`、`param_sweep.py` 402 行基线），非本轮引入。
>
> ⚠ **已知假红**：本机有下载在跑时（数据湖 parquet 的 mtime 每几秒变），两条"缓存命中"断言必红（§11.5-79）。**先停下载再跑**。
> ✅ **fastfail 已收口**（2026-11-03）：根因 = `ReadinessFlow.start()` 覆盖 `self._probe` 时旧 `ReadinessWorker` 仍在运行 ⇒ 引用归零 ⇒ QThread 析构 ⇒ `0xC0000409`。修法见 `plans/done/TEST-HARNESS.md` §4；连跑 10/10 通过。
> ✅ **退出挂死已复现并收口**（2026-11-03 / 2.22）：退出时仍有 **2 个 `ScanWorker`**；`os._exit` 卡在 `ExitProcess`、主线程持 GIL（watchdog 也跑不起来）⇒ 冒烟改 `TerminateProcess` 硬退出；2 个 `ScanWorker` 来源已定位并修复（数据管理页切区覆盖旧线程），overlay/chart 退出均 QThread 0 个。

---

## 3. 计划归类（active / done · 2026-12-15 核对）

### 3.1 在途（active · 九件）

| 计划 | 状态 | 已完成 | 剩余 / 待做 |
|---|---|---|---|
| [`active/ETF-FLOW-TOPIC.md`](plans/active/ETF-FLOW-TOPIC.md) | **M1 + UI 重设计 + 历史回看 B/C + 批量历史回补（方案 B）+ signal_v4 两层评分已提交 2.35；M2 ② 资金走势 / ③ 资金结构已落 Qt（工作区，待实机验收）** | 交易系统一级导航 + 可排序子分类；国家队跟踪页（仪表/四指标卡/满宽双榜/核心池速览前 6；`QTableView+model+delegate` 明细；来源卡片）；P0/P1 + 刷新/回补 worker + 合并写份额保留旧历史；**松烟·墨青配色（v2 高对比 token）**；**历史回看 B/C + 批量历史回补（方案 B）**；**signal_v4 两层模型**；**M2 资金结构 20 日全景（独立页签）+ 资金走势（归一化分组折线、分组可编辑持久化）** | 实机验收；④ 估值量价、⑤ 历史研究已整体移除（后续另议）；全局深色 S2-3 排在 DATA-PACK 后 |
| [`active/ETF-COST-TRACKING.md`](plans/active/ETF-COST-TRACKING.md) | **样式稿已通过；默认阈值已确认（8%/30%/20 交易日；出金三种一起展示）；2.53 方案样式 + 2.54 P1 核心 + 2.55 P1/P2/P3 成本页初版已提交（未 push）；2026-12-19 第二轮优化工作区未提交，待实机验收** | 完成：局部证据/共振置信度、全池轮次、净申赎份额单位法 NAV/VWAP、指数点/核心/宽区间、成员只读、历史出金阶段口径、当前浮盈位置、轮次覆盖 v2 分区存储、成本页（页签顺序/只读/懒加载）、调整轮次弹窗（缩放平移/全览/拖动分界/双击拆分/合并/轮次数量可变）、中证全指叠加开关、置信度 v2、深浅 token 与 Qt 对照截图；unit 420/0、integration 3/0、ui_smoke 92/0 | 下一步：用户实机验收第二轮 UI/交互与置信度/出金口径（性能：首次 ~4.6s、切轮 ~0.6s 仍可继续优化）；确认后再提交推送 |
| [`active/RESCUE-MONITOR.md`](plans/active/RESCUE-MONITOR.md) | **P0 数据源验证 + 样式 v3 已提交 2.57（`bc8e303`）；P1/P2 已落工作区（2026-12-20 待实机验收/提交）** | 东财两融账户统计（2012-09-27~2026-12-17，3452 行/有效 3382 行；首次 5.52s/增量 ~1 页）；`margin_daily` 分区 + 增量 feed + 自动压力区段（新命名）+ 离线包登记 + 本地可选注记（独立 JSON，损坏降级/备份/冲突安全）+ 动态宽基池区段窗口（池签名/mtime 缓存失效）+ Qt 救市页（Hero 语义色/阈值条、自绘主图/区段表/注记面板/折叠说明、独立刷新 Worker）；Qt 对照截图 `design/2.57-rescue-monitor/qt-*.png`；unit 437/0、integration 3/0、ui_smoke 96/0 | P3 用户实机验收（重点验收动态池变更后的联动与注记/自动区段显示），确认后提交推送 |
| [`active/DATA-PACK.md`](plans/active/DATA-PACK.md) | **DP0–DP2 已提交 2.39；导出 UI 已提交 2.40（待验收）· DP3 待上传 Releases** | 登记表+适配器扩展架构（`pack_registry`/`pack_adapters`/`pack_build`/`pack_verify`/`pack_plan`/`pack_import`/`pack_state`/`data_pack`）；`scripts/build_data_pack.py`；数据管理页「📦 离线数据包」弹窗（预览/合并/覆盖/备份回滚/校验完整性/状态）；首次启动空湖二选一（`JIAN_PACK_PROMPT=0` 可关）；DP0 真机实测：275.07MB / 6410 文件，构建 6s、校验 1.92s、导入 15.96s；unit 8 条 + ui_smoke 7 条；导出界面（`ui/dialogs/offline_pack_export.py` + `DataPackBuildWorker`）已补齐，full/test 抽样/可取消/回执 SHA256 | 人工：用界面或 CLI 产出正式包 → 上传 GitHub Releases → 补 `data/packs/index.json`；DP4 待定（分卷/增量包/外部盘挂载/行级合并） |
| [`active/THEME-DARK.md`](plans/active/THEME-DARK.md) | **T0–T4 已提交 2.41（2026-12-17，用户初步实机测试无具体问题）** | `ui/theme.py` token+`ThemeSpec` 注册表+旧配色翻译表；`ui/theme_runtime.py` QSS/富文本钩子+调色板+pyqtgraph 即时换肤；设置页 `appearance.theme`（浅色/深色/跟随系统/自定义主题）；30+ 文件自绘/图表/弹窗颜色迁移；unit 7 + ui_smoke 4 条测试 | 实机逐页视觉走查（可选）；S2-3 续项：强调色/涨跌配色/字体/密度（可选） |
| [`active/ETF-LOF.md`](plans/active/ETF-LOF.md) | **P1 + P1.5 + P2 已完成（2.42 已提交，待实机验收）** | P1-1~P1-8（2.13）：`etf_daily` 分区/路由/名册/下载/组合/数据管理/本地等比前复权；行情工作台 ETF 已支持；P1.5：量额闸门放宽+少数行保留、质量失败 `data_quality` 不重试不熔断、ETF 恢复 `skip_fresh`、基金自动分流、53/55 代码段补齐、东财冷却只降档东财任务、粘贴纯基金直走 `etf_daily`；P2：回测/参数研究/池化统一 `load_daily`、`etf_benchmarks` 人工核对基准表接入回测指数门控与组合基准推荐 | 实机验收后移入 `done/`；ETF 仍不进 A 股扫描/广度；基准表可选人工扩充 |
| [`active/INDEX-VALUATION.md`](plans/active/INDEX-VALUATION.md) | **已拍板 · 2.43 主列表 · 2.44 阶段 A · 2.45 样式稿 · 2.46 S2 详情页 Qt · 2.47 阶段 B 个股自算 · 2.48 辅助凭据 · 2.49 阶段 C 试点/关联基金/多行业 · 2.50 分类切换提速/缓存向量化 · 2.51 S3 收尾双路径数据源/股息率底稿/PB校准已提交（待推送）** | 交易系统子分类「指数估值」（与国家队跟踪同级、默认第2、可排序）；8 分类=参考站前 7 类（190只指数/201分类项）+「组合」；主列表 Qt（动态分位着色跟随排序列、荐PB/星号/热力/陈旧/不适用、口径弹窗、搜索）；阶段 A：快照 meta/失败沿用缓存、自动更新到期与有限重试（打开即用）、本地历史每日追加+10年回填脚本、ProviderChain、状态 chip/非阻塞状态条、离线包新增快照+历史资产；S2 详情页 Qt：6 标签 + 导出 PNG + 分位本地历史重算（超差回退快照）+ 后台按需补全 + 放大窗口优化；阶段 B：`core/stock_valuation.py` + `data/stock_valuation_service.py` 本地个股 PE(TTM)/PB(LF)/ROE/股息率自算、`stock_valuation_self` 历史、常规巨潮/可选同花顺分红底稿、THS TTM 基准对账、自选/组合行接入；补齐脚本 `scripts/backfill_stock_valuation.py`；**2.51**：同花顺可选客户端 `data/hithink_feed.py`、分红底稿分区 `dividend_event`、指数 PE/PB 总市值权重校准（000811 20 日诊断 PE 0.15%/PB 1.09%/ROE 0.94pp/股息率 0.036pp） | 实机验收 S2 详情页与阶段 B/C 自算；之后按批准口径实施阶段 C 主源切换（国内连续 20 交易日校验+人工确认；境外保持外部+缓存+多源）与剩余项（组合分位历史/境外多源评估） |
| [`active/DATA-PLATFORM.md`](plans/active/DATA-PLATFORM.md) | **主体完成，余项暂缓/待演练** | P1/P2/P3；P4-1 ETF、P4-2 财报估值、P4-4 期货；P5 质量体检 / 修复工作流 / 快照压实 / 只读审计 | P3-5 planner 启动灰度（用户拍板暂缓）；P4-3 港股（暂缓）；P4-5 分钟线（口径已定、待定保留期限/复权/范围）；P5 冷热分层（不做）；受控实机修复演练（等真实自动候选） |
| [`active/ARCH-PERF.md`](plans/active/ARCH-PERF.md) | **P0/P1/P2 测试分层完成** | 启动优化（2.03/2.16）；测试分层 225 / 3 / 23+8 与 CI 四 job（2.21） | P2-3 目录归置（`models/`→`core/models/`、`samples/` 迁移、`widgets/` 按页分组）；P3 全市场扫描耗时（先计时再动） |
### 3.2 已完成（done · 8 份）

| 计划 | 内容 | 完成版本 |
|---|---|---|
| [`done/PORTFOLIO.md`](plans/done/PORTFOLIO.md) | 组合页 P0–P4（净值 / 持仓 / 分布 / 调仓记录 / 口径） | 1.84–1.91 |
| [`done/SWEEP.md`](plans/done/SWEEP.md) | 参数稳健性研究 MVP + R0–R7 + 池化 | 1.58–1.67 |
| [`done/HUB.md`](plans/done/HUB.md) | 函数总库 H0–H7（A 管理台 + 统一浮窗） | 1.60–1.63 |
| [`done/M3-MULTI.md`](plans/done/M3-MULTI.md) | M3 多统计项 + 事件对齐 + 关系量化（期 0–4） | 1.72–1.77 |
| [`done/CLEANUP.md`](plans/done/CLEANUP.md) | B14 第一轮大扫除台账 | 1.59 |
| [`done/TEST-HARNESS.md`](plans/done/TEST-HARNESS.md) | 测试基建 fastfail / 退出挂死收口（2026-12-15 由 active 移入） | 2.02 / 2.22 |
| [`done/FORMULA-EXPORT.md`](plans/done/FORMULA-EXPORT.md) | 函数总库导出/导入（双 section / 加密 / Qt UI 重构，2026-12-15 用户验收通过） | 2.23 / 2.24 |
| [`done/SWEEP-UX.md`](plans/done/SWEEP-UX.md) | 参数研究 UX 重构（结论台/模式分离/区间详情重做/组合成分时间轴/教学引导，2026-12-16 用户实机验收通过） | 2.26 / 2.28 |

---

## 4. 已完成 / 待做 / 暂缓（按能力域归类）

### 4.1 已完成（截至 2.27）

- **复盘链路**：交割单导入 + FIFO 缝合 + 交易流水 + 深度复盘 + 图表标注（32 种画线全部可画，按标的/周期保存）；1.0 里程碑收官（2.0）。
- **行情工作台**：A 股 / ETF·LOF / 期货日线与分钟线（1/5/15/30/60）、日周月、前复权/不复权、公式叠加、自选股分组、画线、配方库。
- **回测 / 筛选 / 广度**：M1 单股回测（成交时点 + T+1 + 风控）、M2 全市场筛选、M3 广度统计（多方案 + 事件对齐 + 关系量化）、运行历史存档。
- **参数研究**：MVP + 翻新 R0–R7 + 池化 + 成本敏感性 + UX 重构（1.58–1.67、2.26）。
- **组合**：一级页面、净值 5 档、持仓/分布/调仓记录、权重（等权/市值/自定义）、现金、基准只列指数、PE/PB/ROE 列、行业按池补。
- **函数总库**：H0–H7 收官；导出/导入双 section、加密、方案勾选、Qt UI 重构（2.23 / 2.24）。
- **数据平台**：日更批量快照 117s、catalog / planner / scheduler、匿名/登录双通道与备源、ETF/财报估值/期货独立分区、质量体检 / 修复工作流 / 快照压实 / 除权只读审计（2.05–2.22）。
- **性能与稳定性**：启动 3.6s→1.53–1.75s、akshare 惰性导入、`get_lake()` 单例、V8 启动崩溃修复（2.25）、崩溃报告器（2.17）。
- **测试与工程**：unit / integration / ui_smoke / smoke_boot 四层；CI 四 job；版本脚本 `scripts/version_commit.py`（2.27）；文档分层与 GPLv3 开源准备（1.94）。

### 4.2 下一步（按顺序，别跳）

1. **宽基 ETF 份额专题（国家队跟踪）**：**M1 + UI 重设计 + 历史回看 B/C + 批量历史回补（方案 B）+ signal_v4 两层评分已提交 2.35；M2 ② 资金走势 / ③ 资金结构已落 Qt（工作区，待实机验收）**；页签顺序：概览 / 资金走势 / 资金结构 / 成分明细 / 数据来源；**资金结构**：20 日全景（4 摘要卡 + 20 行逐日表，行内条/箭头/红绿强度条/占比高亮）；**资金走势**：3 摘要卡 + 归一化份额分组折线 + 图例点选 + 悬停读数 + 编辑分组（落 `etf_flow_trend_groups.json`）；**④ 估值量价、⑤ 历史研究已整体移除**；详见 `plans/active/ETF-FLOW-TOPIC.md` §14–§21。下一步：实机验收 + DATA-PACK 排期。
2. **离线数据包（SD卡/换电式）**：**DP0–DP2 已提交 2.39；导出界面已提交 2.40（待验收）**；核心=资产登记表+适配器（新增数据源/类型只需登记）；UI=数据管理页「📦 离线数据包」/「📤 导出数据包」+ 首次启动空湖二选一；DP3 仅余人工上传 GitHub Releases 并更新 `data/packs/index.json`；详见 `plans/active/DATA-PACK.md` §8。
3. **全局深色主题 / S2-3 外观与个性化**：**T0–T4 已提交 2.41（2026-12-17，用户初步实机测试无具体问题）**；`ui/theme.py` token 注册表（预留 `register_theme()` 特色主题接口）+ `ui/theme_runtime.py` 全局即时换肤（QSS/富文本/调色板/自绘/图表）+ 设置页「界面主题」（浅色/深色/跟随系统/自定义主题）+ 旧色翻译表；剩余可选择做的逐页视觉走查与 S2-3 续项（强调色/涨跌配色/字体/密度）；详见 `plans/active/THEME-DARK.md` §6。
4. **ETF 回测 / 参数研究接入（ETF-LOF P2，已提交 2.42 待验收）**：`backtest_flow` / `sweep_input` / `sweep_cost` / `sweep_pool` / `param_sweep` / `workers_backtest` / `review_*` 统一走 `load_daily`；`data/etf_benchmarks.py` 人工核对 ETF→跟踪指数表接入回测指数门控与组合基准推荐；下载可靠性（P1.5）同步收尾。
5. **组合行业覆盖 B17**：组合页只走按池补行业；全市场只做渐进续抓，不硬打 56 页；当前行业缓存约 1670/5169 ≈32%。
6. **分钟线 P4-5**：只做 5/15/30/60 分钟（不做 1 分钟）；只允许自选/指定范围按需下载；等保留期限/复权口径/下载范围讨论清楚再排期。
7. **受控实机修复演练**：等真实自动候选出现后做一次单文件修复演练（当前真实数据未写盘）。
8. **设置页剩余**：S2-6 快捷键（只读列出，未动工）；S2-3 已并入 `THEME-DARK.md`（排在 DATA-PACK 之后）。
9. **指数估值大模块（交易系统子分类，2026-12-17 已拍板）**：2.43 主列表已提交；2.44 阶段 A 数据底座已提交（待验收）；2.45 样式稿与拍板记录已提交；2.46 S2 详情页 Qt 已提交（待实机验收）；**2.47 阶段 B 本地个股 PE/PB/ROE 自算 + 对账 + 自选/组合接入已提交**；**2.48 开发/可选辅助凭据入口已提交（普通用户无需配置，产品不依赖）**；**2.49 阶段 C 试点 + 关联基金/多行业 + 双击交互已提交（待实机验收，未 push）**：阶段 C 试点 `000811.CSI` 实际 1 日自算 + 20 日静态权重诊断（PE 中位 1.38%、ROE 0.94pp、PB 4.91% 待校准、xilv 缺底稿，主源仍外部）；关联基金四组 + 12h 缓存 + 场内双击；多行业申万/中证/Wind；成分股双击（加自选/看K线）、组合直达详情、自选 F10 占位；190 只指数外部历史全量回填完成 + full 离线包本地构建/校验（待人工上传 Releases）；后续：PB 口径校准 / 股息率底稿 / 实际 20 交易日积累 / DP3 上传 / 境外多源；详见 `plans/active/INDEX-VALUATION.md`。

> ✅ **用户已验收**：函数库导出/导入（2.23 / 2.24）、V8 启动崩溃修复（2.25）、参数研究 UX 与区间详情重构（2.26 / 2.28，已移入 `plans/done/`）。

### 4.3 暂缓 / 不做 / 远期

| 项 | 处置 | 依据 |
|---|---|---|
| 港股 P4-3（`hk_daily` / 港历 / 港币 / 汇率） | **暂缓**，不排入当前执行 | 用户明确暂缓 |
| 港股通 / 场外 QDII | **不做** | ETF-LOF 方案边界（只做场内 ETF/LOF） |
| 冷热分层 | **不做** | 数据量约 228MB，无收益（DATA-PLATFORM 收尾） |
| S2-5 数据目录迁移 | **不做** | 2026-11-03 拍板 |
| B12「修回历史」一键修复 | **不做** | 2026-11-03 拍板 |
| 多组合对比 | 用户未提，不排期 | B17 剩余 |
| P3-5 catalog 驱动启动检查 / planner 灰度 | **暂缓**（保持现状） | 用户拍板保持现状 |
| D1 Python 脚本沙箱（AST 白名单） | 远期，接入点预留在 `core/formula` | RULES §7-D |
| D2 期货侧回测（做空 / 期货） | 远期 | RULES §7-D |
| D4 时点成分股（point-in-time） | 结案/暂缓：数据源实测不可得，保留诚实提示 | RULES §7-D4 / §7-E4 |

---

## 5. 本次核对发现的遗漏与已修文档漂移（2026-12-15）

| 项 | 核对结果 | 处理 |
|---|---|---|
| 已完成计划仍挂 active | `TEST-HARNESS`（2.22）、`FORMULA-EXPORT`（2026-12-15 验收）、`SWEEP-UX`（2.28 验收）已收口；`ETF-LOF` P1 完成但 P2 延申未做；`DATA-PLATFORM` / `ARCH-PERF` 仅余尾巴 | `TEST-HARNESS` / `FORMULA-EXPORT` / `SWEEP-UX` 移入 `done/`；其余在 `plans/README.md` 与 §3 标清状态与剩余项 |
| **ETF 回测/参数研究缺口** | 行情工作台支持 ETF，但 `backtest_flow.py` / `sweep_input.py` / `sweep_cost.py` / `sweep_pool.py` / `ui/views/param_sweep.py` 仍硬编码 `kline_daily`；ETF 基准映射未做 | 列为待做 §4.2-3；ETF-LOF 计划补现状说明 |
| **设置页未接入项** | S2-6 快捷键（只读列出）未在 STATUS 下一步出现；S2-3 外观/深色主题需先定范围 | 已补入 §4.2-7 / §4.3 |
| **远期项遗漏** | D1 Python 沙箱、D2 期货侧回测、D4 时点成分股只在 RULES §7-D | 已归入 §4.3 |
| **计划内待确认项** | SWEEP-UX 区间详情重构已随 2.28 验收并移入 done；ETF-FLOW-TOPIC §9 五问 | 已在 §3.1 与 §4.2 标为待确认/待做 |
| 推送状态写"待推送" | 实际 `HEAD == origin/main == 10be927` | §1 已更正为已推送 |
| `history/recent.md` 缺 2.27、标题范围停在 1.90–1.93 | `recent.md` 实际已写到 2.26；2.27 未记 | 已补 ★2.27 段；`history/README.md` 索引范围改为 1.90–2.27 |
| README / AGENTS 写 playbook 149 条 | `playbook/INDEX.md` 已有 150、151 条 | 已改为 151 条（另含早期 1–70） |
| RULES 写 active 4 份 / 6 页导航 / 数据湖 8 分区 | 实际 active 4 份（整理前 7 份）/ 导航 9 页 / 数据湖 11 个分区 | 已更新 RULES 快照、§3、§11.3 |
| 代码行数 / 文档体量数字过期 | 见 §6 实测 | 已更新 AGENTS / STATUS |
| `CODEMAP.md` 手工版严重过期 | 仍写 APP_VERSION=1.28、旧目录树、旧文件名；未登记 data 平台 / ETF / 期货 / 财报 / 导出等新模块 | 顶部加显著提示：逐文件清单以自动生成的 `MODULE_INDEX.md` 为准 |
| `design/` 无索引，部分 README 仍写"待办" | 例如 `1.84-portfolio/README.md` §4 仍列 P0–P4 待办（实际已落地）；`1.72` 是历史讨论稿 | 新增 `design/README.md` 状态索引（已落地 / 历史参考 / 待做），不改历史样板正文 |
| 设计提议未纳入计划 | `design/1.24-desk-sidebar-ui/ROADMAP.md` 第七节 P1–P9 为当时提议的后续改进，未逐条进计划 | 已在 `design/README.md` 标注"待逐条确认取舍" |
| 冒烟基线日期/数字 | 2026-12-15 实测全绿 | §2 已更新 |

> 仍未决、需要你拍板的：① 国家队跟踪 M2（② 资金走势 / ③ 资金结构）实机验收结果；② DATA-PACK §5.2 剩余小项（发布标注粒度、覆盖前备份、test 包抽样等，排期在 ETF 之后）；③ B13 S2-3 外观/深色主题范围；④ ETF 基准映射是否纳入下一轮。

---

## 6. 已知债（带数字，2026-12-15 实测）

| 类别 | 事实 | 影响 |
|---|---|---|
| 测试形态 | `tests/` 57 个 py 文件 **20.0k 非空行**（其中 2 个旧冒烟脚本 16.4k）+ **unit 267 / integration 3 / ui_smoke 36+8**；无 pytest。`tests/run_smoke.py` 并行 **约 35–45s** | 日常 ~40s；CI 已接四层；旧冒烟只做发布前全量回归 |
| 视图层 | `ui/` 157 文件 **46.1k 非空行**；`widgets/` **108 个文件平铺**（新增区间详情 7 件 + ETF 份额专题 3 件）；≥800 行文件 **8 个**：`portfolio_view.py` 1651 · `sweep_chart.py` 993（删旧时间轴后）· `main_window.py` 1119 · `akshare_feed.py` 1021 · `breadth_flow.py` 979 · `data_manager.py` 973 · `sync_service.py` 943 · `backtest.py` 876；新件 `sweep_range_dialog.py` 775 / `sweep_range_chart.py` 626 / `etf_flow.py` ~720 / `etf_flow_table.py` ~500 / `etf_flow_history.py` ~270 | 改动要读多处；新件按域拆分（chart/comp/dialog/presets/guide/style + etf_flow parts/specs/table/views/workers/history + theme） |
| 数据/内核规模 | `data/` 63 文件 13.5k 非空行 · `core/` 28 文件 7.2k（新增 `portfolio_coverage.py` / `etf_flow_metrics.py` / `etf_flow_state.py`）· `scripts/` 14 文件 1.6k · `config/` 333 行 · `models/` 103 行 | 数据湖 12 分区（新增 `etf_share_daily`）；`ui/theme.py` 浅/深 token |
| 启动 | P1 后真机探针 **1.53–1.75s**（P0 基线 2.145s / 旧基线 4.05s）；构造 **≈0.14s**、已建页 **1/9** | 首次切到组合页才渲染（一次性成本已移出启动） |
| 文档 | `docs/` 36 个 md **约 878k 字符**（RULES **87,702 字符 / <100k** · ARCHIVE 约 245k · HISTORY 约 195k · PLAYBOOK 约 95k · plans 约 150k · reference 约 92k）；`design/` 8 个 md 约 35k | 见 §7 |
| 目录 | `models/`（103 行）与 core 并列；`samples/` 是用户样例数据；`widgets/` 108 个文件平铺；`CODEMAP.md` 手工版过期 | 归类瑕疵，不影响功能；逐文件以 `MODULE_INDEX.md` 为准 |

---

## 7. 环境前提（做验证前先确认）

- 用户数据目录 `~/.jian_data/`：`jian_trades.db` / `portfolios.json` / `preferences.json` / `watchlist.json` / `formula_library.json` / `backtest_strategies.json` / `scan_strategies.json` / `etf_flow_*.json` / `data_lake/`（12 个分区；日线 5169 只 + ETF 日线/份额 + 期货 + 财报/估值等）/ `logs/app.log` / `library_backups/`。
- **下载期间不要跑全量冒烟**（见 §2 假红）。
- 匿名访问东财会被整段 RST ⇒ 行业/估值类功能要登录东财（设置 → 账号）；新浪日线不受影响。

---

## 8. 文档迁移进度

| 批次 | 内容 | 状态 |
|---|---|---|
| **D1** | `README.md`（**产品页**，作者要求根目录少留文件）· `docs/AGENTS.md`（开发者/AI 入口）· 本文件（L1）· `docs/plans/README.md`（计划总表）· `docs/_TEMPLATE.md`（头部契约） | ✅ 已完成（2026-11-02 随 1.94 提交） |
| **D2a** | `RULES` 移入 `docs/RULES.md` + 全仓 76 处引用替换（README 链接按根相对写） | ✅ 已完成（2026-11-02） |
| **D2b** | 7 份方案书分流 `plans/active`（2）/ `plans/done`（5）+ 头部补 `status:` + 全仓 49 处引用 | ✅ 已完成（2026-11-02） |
| **D2c** | HISTORY / PLAYBOOK / ARCHIVE 分卷（4+5+5 册）+ 索引 + 全仓引用 | ✅ 已完成（2026-11-02，字数与条目守恒已核） |
| **D3** | RULES 瘦身（98.8k → **89.6k**）· `scripts/gen_codemap.py`（模块清单）· `scripts/check_docs.py`（5 项契约自检）· 20 份文档补 front-matter | ✅ 已完成（2026-11-02） |
| **D4** | 计划与文档归类（2026-12-15）：TEST-HARNESS → done；active 计划补现状/剩余；STATUS / plans / history / README / AGENTS / RULES / SETUP / CODEMAP 提示 / design 索引同步 | ✅ 已完成（待提交） |

**D2 的 6 处 RULES 漂移：✅ 2026-11-03 已修**（APP 版本 / 上一版 / 最近三版 / 主线指向 §4 / 行数改指 CODEMAP / 删掉已过期的"1.90 提交时机"；被并坏的第 18–19 行表格一并重整）。

---

## 9. 相关文档（按用途）

| 想知道 | 看 |
|---|---|
| 计划总表（active / done，含剩余项） | `docs/plans/README.md` |
| 逐文件职责（自动生成） | `docs/reference/MODULE_INDEX.md`（`scripts/gen_codemap.py`） |
| 逐文件职责（手工旧版） | `docs/reference/CODEMAP.md`（已标注过期） |
| 踩过的坑（151 条 + 早期 1–70） | `docs/playbook/INDEX.md` |
| 换机 / 迁移 | `docs/reference/SETUP.md` |
| 设计样板状态索引 | `design/README.md` |
| 当年为什么这么定 | `docs/history/README.md` / `docs/archive/README.md` |
| 全部纪律（红线细则） | `docs/RULES.md` §5 / §10 |
| 开发者 / AI 入口（路由 + 硬规定） | `docs/AGENTS.md` |

---

## 10. 开源准备（2026-11-02：License 与隐私已落地）

| 项 | 现状 | 要做 |
|---|---|---|
| **LICENSE** | ✅ **已定 GPLv3**（2026-11-02 作者拍板）：根目录 `LICENSE` = 完整 GPLv3 文本（35,147 字符，取自本机 PyQt6 附带文本逐字复制）；README 已有「许可证」一节 | 无（PyQt6 在 GPLv3 下合规）。将来若要闭源分发，需另购 PyQt 商业授权 |
| **samples/** | ✅ **真实数据已移出仓库**（→ 本机 `~/.jian_data/samples/`）；作者确认交割单是**真实交易记录**。**历史核对：仓库里只提交过 `samples/README.md`，4 个 xlsx 从未入库**（`git log --all --name-only -- samples` 实测）⇒ **无需重写历史** | ✅ 已完成：`.gitignore` 用 `samples/*` + `!samples/README.md`（整目录忽略 + 只放行说明） |
| **截图** | ✅ 已有 `docs/assets/market.png` / `portfolio.png`，README 两处引用均有效；`overview.png` 是历史上有意删除（空界面） | 无（新增截图仍放 `docs/assets/`，不塞根目录） |
| **隐私扫描** | `docs/` 中邮箱 / 手机 / 绝对路径命中 **0**；24 处 "cookie" 仅为说明文字 | 每次公开前重扫一遍（含 HISTORY/ARCHIVE 里的用户原话） |
| **根目录文件** | **6 个**：README / LICENSE / main.py / requirements.txt / version.json / .gitignore（`RULES.md` 已在 `docs/` 下） | 保持；新增文件一律先问"能不能放进 docs/" |
| **依赖清单** | ✅ 已合并为**单一** `requirements.txt`（35 项全 `==` 锁定；原 `requirements.lock.txt` 删除，SETUP 已改写为"一份文件"口径） | — |
