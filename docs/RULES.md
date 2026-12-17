---
status: reference
topic: 开发规范（法典）：数据契约 / 铁律 / 协作指令
read_when: 要守纪律或查口径时
skip_if: 只想看"现在什么状态"（去 STATUS）
verified: 2026-12-16
---

# Jian — 开发规范与上下文记忆 (文档 v6.88)

> 🧭 **接手先读（2026-11-02）**：**根目录** `README.md` 是**产品页**（给访客看）；**开发者 / AI 的入口 = `docs/AGENTS.md`**
> （约 60 行：路由 + 五条硬规定 + 别做什么），再读 `docs/STATUS.md`（约 4.6k 字符：版本 / 在途 / 下一步 / 已知债）。
> 两者合计 ≈7k，足够回答"现在什么版本 / 下一步做什么"；**本文件只留必须遵守的纪律**，别通读（≈88k）。
> 计划书分流见 `docs/plans/README.md`（2026-12-16：active 6 份 = ETF-FLOW-TOPIC · DATA-PACK · THEME-DARK · ETF-LOF · DATA-PLATFORM · ARCH-PERF；TEST-HARNESS / FORMULA-EXPORT / SWEEP-UX 已移入 done）。
> D2 的 6 处 RULES 漂移已于 2026-11-03 修完；当前状态以 `docs/STATUS.md` 为准，本文件只保留快照。

> **本文档是"给未来的你看"的权威记忆**，但它现在**分册**了 —— 目的是让**本文件能被一次读完**
> （v6.32 前它是 297k 字符，而单次读取上限只有 100k ⇒ 物理上读不完，只能检索 ⇒ 遗漏 + 误信旧数字，
> 已经真实造成过一次版本号事故）。**本文件只放"现在是什么 / 必须遵守什么 / 下一步做什么"；
> 历史与操作手册按下表去 `docs/` 取。**
> ⚠ **v6.70 第六次超线**（99.8k → 搬走 28k → **71.9k**）：按同一条纪律把 **§11.4 全表**搬去
> `docs/reference/CODEMAP.md`、把 **§11.5-71…100 的条目本体**搬去 `docs/playbook/INDEX.md`、把 **§8 陈旧三版长行**
> 搬去 `docs/history/README.md`「§8 补遗」。**v6.71 写了代码但没写长本文档**。**⚠ v6.88 第七次超线**（1.63–1.67 期间无人量过，实测 **106.7k** ⇒ 搬 B15 过程块 / B16 主案全文 → `docs/archive/README.md`「一」、§11.6 v6.79 块 → ARCHIVE「三」、§11.5-113…123 本体 → PLAYBOOK，回到 **≈93k**）。
> **下次再加内容前先量字符**（见 §11.7 末条）。**"能不能一次读完"是唯一判据 —— 量，别猜。**

## ⭐ 当前状态快照（每次开工先读这一段）

| 项 | 值 |
|---|---|
| APP 版本 | **`2.43`**（三处同步 §9-A）。**版本详情不抄在这里** —— 见 `docs/STATUS.md` §1 与 `docs/history/recent.md`。 |
| 上一版记录（滚动） | **2.42** ETF下载可靠性 回测接入 基准映射 代码补齐 · 更早见 `docs/history/recent.md`。 |
| 文档版本 | **v6.88** 之后未再单独立版；文档纪律见 §10-14（唯一硬指标：本文件 < 100,000 字符）。 |
| 最近三版 | **2.43** 指数估值主列表 自选ETF适配 页签版式修复 · **2.42** ETF下载可靠性 回测接入 基准映射 代码补齐 · 更早见 `docs/history/recent.md`。 |
| **当前主线** | **以 `docs/STATUS.md` §4 为准**（本快照不抄顺序）。2026-12-16：国家队跟踪 M1 + UI 重设计 + 历史回看 B/C + 批量历史回补（方案 B）+ signal_v4 已提交 2.35；M2 ② 资金走势 / ③ 资金结构已落 Qt（工作区，待实机验收）；④ 估值量价、⑤ 历史研究整体移除（后续另议）；下一步 = 实机验收 + DATA-PACK（ETF 之后）+ ETF 回测/参数研究接入（P2 遗漏项）。 |
| **断点** | **v2.43 已提交、待推送（2026-12-17）= 指数估值主列表 自选ETF适配 页签版式修复。A 股审计保持只读，不落事件表/factor 表、不改 qfq。真实数据未写盘。分钟线暂缓。**下一步** = 2.35 实机验收 + M2 口径/样式讨论 + 离线数据包排期。 |
| ⏭ 最高优先级（并行） | **宽基 ETF 份额专题 P0（待答 §9 五问）**；**ETF 回测/参数研究接入**（`kline_daily` 硬编码改 `load_daily`）；B17 组合/行业覆盖后续；全市场只做渐进续抓，不硬打 56 页。真实自动候选出现后再补一次受控单文件演练。 |
| 已知/备忘 | 样板底部指数状态栏**不做** · 卡片右上数字角标**不做**（用户 2026-10-27）· `portfolio_view.py` 纯显示件已拆 `ui/widgets/portfolio_parts.py`，`_build` / `_render_p1` 仍待拆（行数见 CODEMAP）· **市值权重 = 编辑时快照**（不是逐日重算；改完点「确定」才落盘）。 |
| 待决 | **用户 2026-10-28 / 2026-11-03：不许私自提交** —— 版本号与提交时机由用户拍板。 |
| ⏸ 另拍 | 下载偏快档（放宽到 K>3 或降 interval）仍待实测后另拍 → 见 §7-B11 与 §11.6 顶部。 |

### 📚 文档地图（先看这里，再定点检索）

| 想知道 | 去哪 |
|---|---|
| 现在什么版本 / 下一步做什么 | **本快照**（含「断点」与「⏸ 另拍」两行）+ §7 活条目 + §11.6 顶部 |
| 项目定位 / 技术栈 / 页面全景 | §1 · §2 · §3 |
| **哪个文件干什么（逐文件地图）** | ★ **`docs/reference/CODEMAP.md`**（本文件 §4 只留顶层骨架） |
| **大文件红黑榜（≥400 行）/ 体积纪律** | §4（**行数只存这一处**） |
| **数据契约 / 铁律 / 既定口径（改代码前必读）** | §5 |
| 已完成能力清单 | §6 · §6.5 |
| **换机 / 迁移环境** | ★ **`docs/reference/SETUP.md`**（clone + 数据目录逐项说明 + 验证清单 + 预检记录） |
| 未完成项 / **活的主案** | §7（**已完结主案 → `docs/archive/README.md`「一」**） |
| **我该遵守什么（不可妥协）** | §10 |
| 我要改 X，该动哪个文件 | §11.4（**一句话版**）→ 全表在 ★ **`docs/reference/CODEMAP.md`**「我要改 X」 |
| **最容易踩的坑（全量）** | **`docs/playbook/INDEX.md`**（本文件 §11.5 = 编号索引 + **57–70 条目本体**；**1–56 本体 → `docs/archive/README.md`「三·补」**；**71 起全文在 PLAYBOOK**） |
| 收工前自检 | §11.7 |
| 什么时候改了什么（时间线） | `docs/history/README.md`（版本叙事 + §8 changelog） |
| 某个旧决定"当年为什么这么定" | `docs/archive/README.md`（已完成主案 + 旧审计发现 + §11.6 历史块） |

### ⚖ 三条防漂移纪律（v6.32 立 · 比拆分更重要）

1. **同一事实只存一处**：**版本号 → 只在 §9-A**；**断言数 → 只在 §11.7**；**行数 → 只在 §4 红榜**。
   别处一律写「见 §X」，**不再复制数字**（这是本文件此前最大的漂移源：同一数字十几处重复）。
2. **现状与历史分离**：`docs/` 里的历史行**数字冻结**（**永不回改**）；本文件现状行必须带「当前」或日期。
3. **每条待办带状态**：`[x]` 已完成 / `[~]` 进行中 / `[ ]` 未开始；**已完成的不再回改正文**。

状态图例：`[x]` 完成 · `[~]` 部分/半成品 · `[ ]` 未开始/占位。

---

## 1. 项目定位

- **项目名:** Jian（专业量化交易复盘与分析系统），桌面端（PyQt6）。
- **产品形态:** 期货交割单驱动的**复盘主链路**（交易流水/深度复盘/资金表现）
  + **股票行情浏览与市场回测**（扬长避短，见 §5.3-C）。
- **铁三角理念:** ① 代码高内聚低耦合（SRP，严禁大而全的模块）；
  ② 程序本体与用户数据**物理隔离**（数据主权）；③ 操作**绝对幂等/防呆/防手残**。

## 2. 技术栈与关键设施（与代码现状对齐）

| 层 | 选型 | 落点 |
|---|---|---|
| UI | PyQt6 | `ui/`（全部组件继承自 PyQt6，非 PySide6） |
| 图表 | pyqtgraph + 自研 `CandlestickItem` | `ui/widgets/custom_widgets.py`；全局强制抗锯齿（`main.py`） |
| 行情源 | AkShare：A股日线 **新浪主源 + 东财兜底**；期货 `futures_main_sina` 主连 | `data/akshare_feed.py` |
| 指标 | 纯 Pandas 向量化 `TAEngine`（MA/BOLL/MACD） | `core/indicators.py` |
| 公式 | 通达信方言 DSL：词法/语法/运行时/整段程序 | `core/formula/*` |
| 业务库 | SQLite，`INSERT OR IGNORE` 幂等 + MD5 确定性主键 | `core/database.py` |
| 时序湖 | pyarrow Parquet 分区数据湖（DataLake） | `data/market_db.py` |
| 偏好/策略库 | JSON 原子写（tmp + os.replace） | `core/preferences.py`、`data/strategy_store.py` |
| 并发 | 耗时 I/O 一律 QThread Worker | ✅ v5.13 已收口：**`ui/workers.py` 门面 + `ui/workers_*.py` 领域件**是全 app **唯一的 QThread 定义处**（scan / download / backtest / sync / imports / core / throttle；★2.04 拆分，旧导入路径不变）+ 公共件 **`JobGuard`（竞态守卫）**，页面与弹窗一律不自造线程类。**v1.43 补**：批量下载的**调度件** = `ui/download_hub.py`（`QObject`，只编排 `SyncWorker`、**不自造线程类**，见 §7-B11）。**唯一例外**：`core/updater.py` 的 `UpdateCheckerThread` 属 core 层（版本检测不是 UI 职责），不搬进 ui/ |

**用户数据目录（物理隔离，勿在仓库存业务数据）:** `~/.jian_data/`
（`jian_trades.db`、`preferences.json`、`backtest_strategies.json`、`annotations.json`(v6.10 用户标注)、
`formula_library.json`(v6.11 公式配方)、`watchlist.json`(v6.12 自选股)、`data_lake/`、`screenshots/`）。

## 3. 产品全景：10 页导航 + 弹窗（已实现 UI 总览；2026-12-16 核对）
> **内部简称对照（★1.83）**：`M1` = 单股回测 · `M2` = 全市场筛选 · `M3` = 广度统计。
> **仅限内部沟通 / 代码 / 文档**；**正式界面文案一律用页签名**（§10-18，冒烟有"0 处"扫描）。


导航路由极简（`ui/main_window.py` 仅做组件装配与事件分发，不含业务逻辑；v1.43 起还持有**后台下载队列** `self.downloads`）：

| 导航页 | 类（文件） | 完成度 | 能力摘要 |
|---|---|---|---|
| 📊 资金与表现 | `DashboardView` | [x] | **17 项**净额口径 KPI 网格（v5.12 实测，非 18 项，见 §9-O9）+ **每日净额日历热力图(53×7, 可切年份)** + 净值曲线 + 单笔净额分布直方图 |
| 📝 交易流水 | `RecordsView` | [x] | 11 列明细表、五维过滤器、孤儿黄条、CSV 全量导出、时间精度切换 |
| 💡 深度复盘 | `ReviewView` | [x] | 月/年双模态、月历热力图、累计盈亏/交易回放/资金K线/持仓时长四页签、孤儿手工补录、截图画廊 |
| 📈 行情工作台 | `TradingDeskView`（`ui/views/trading_desk.py`，P8 新页；旧 `market.py` 已删） | [x] | 代码查询、数据湖优先+联网兜底、K线+MA/BOLL+量+MACD、**🧮 自定义公式叠加**(与内置指标同一图层协议；**每段可选主图/副图 1/2/3**，多副图按需创建)、**跨窗格十字光标**、**自选股**(增删/排序/双击切换)、**周期 日·周·月**(日线就地聚合)、**复权 前复权/不复权**(两份数据各存一个分区且可单独同步/删除，v6.13)、**画线 32 种**(目录 32 种/6 类全部可画：趋势·水平垂直·形态·斐波分割·时间测量·文字标记；**在图上点出来**——选类型后依次点锚点、橡皮筋预览、画完自动回浏览模式，Esc/右键取消；按 `(标的,周期)` 持久化 + **逐个独立删除**)、**公式配方库**(💾 存为配方 / 📚 配方库 / 📤 送去做回测，开机自动恢复)、**坐标轴自适应**(v6.15/§7-B4：横轴刻度随缩放重算、**逐窗格**纵轴跟随可视区间)、**周期 日·周·月 + 分钟 1/5/15/30/60**(v6.21/§7 D3：分钟独立取数、**只有真实价一种口径**、时长提示到分钟) |
| 📐 市场回测 | `BacktestModule` | [~] | M1 单股回测完整（含 **📚 配方库 / 💾 存为配方 / 📤 送到行情页**，v6.11/P7）；M2 全市场筛选完整（v6.37/STEP 4；**v6.43：基准日先选后扫（日历自由选，默认=本地最新交易日，轴外就近落位）+ 缺数据扫描前二次确认闸门 + 无文件标的逐只诚实记「数据不足」**）；M3 广度统计完整（**v6.38/STEP 5**：广度家数（柱状/折线双视觉，默认柱状+MA5 趋势线）+ 指数副图 x 联动（**v6.43：折线/面积/K线/美国线四图形 + 按日对齐只画当前区间 + 两窗格轴对齐 + 分界把手拖动调高**）+ **⚡只补新交易日**（增量续算，历史一天不动）+ **⟳全量重算**二次确认 + 区间切片零成本；见 §7-B1/B2 主案 **B2 / B3 / D7**） |
| 🧭 交易系统 | `TradingSystemView`（`ui/views/trading_system.py`） | [~] | 一级大类（与交易流水/深度复盘/市场回测同级）；子分类可拖拽 + 管理弹窗排序（偏好持久化）；当前子分类「国家队跟踪」M1 已实现（① 概览 / ⑥ 只读明细 / ⑦ 数据来源；评分 v1 / 池可编辑 / 后台刷新）；后续继续加子分类 |
| 📊 组合 | `PortfolioView`（`ui/views/portfolio_view.py`） | [x] | 一级页面；净值 5 档区间 + 基准（只列指数）；持仓表 7 列 + PE/PB/ROE；市场/行业环形；调仓记录（手动改成分 + 月末再平衡，永久保存）；权重（等权/市值/自定义）+ 现金；组合层级回测与池化 |
| ƒ 函数总库 | `FormulaHubView`（`ui/views/formula_hub.py`） | [x] | 函数/方案统一资产库（H0–H7 收官）；全部/函数/方案分段；导出/导入 `.jianlib.json`（双 section、校验、备份回滚、可选密码加密）；页面内统一浮窗 |
| ⚙ 设置 | `SettingsView`（`ui/views/settings_view.py` + `ui/settings_registry.py`） | [~] | 账号与数据源（东财登录/额度/网络自检）、下载与取数、回测与扫描默认、存储与维护、关于与更新已接；S2-3 外观/深色主题、S2-6 快捷键未动工；S2-5 数据目录迁移不做 |
| 🗄 数据管理 | `DataManagerView` | [x] | 数据湖 12 分区清单(行数/日期范围/体积/更新时间；其中 ETF 份额分区由专题内部维护)、搜索过滤、勾选删除、清空分区(隔离+键入确认)、「更新到最新」「重新全量下载」（v1.43：**提交给后台队列，不再锁整页**）、批量预下载、质量体检 / 修复预演 / 快照压实、财报/估值抓取 |

| 弹窗 | 文件 | 完成度 | 摘要 |
|---|---|---|---|
| 期货交割单导入 | `dialogs/import_futures.py` | [x] | QThread 后台解析；inserted/ignored 防重报告；孤儿提醒；时间精度强选 |
| 手工录入 | `dialogs/manual_entry.py` | [x] | 账户仅真实列表+可新建；开仓时间选填(勾选才生效)；LONG/SHORT |
| 账户/策略管理 | `dialogs/list_manager.py` | [x] | 通用删除列表（带危险确认） |
| 批量预下载 | `dialogs/bulk_download.py` | [x] | 来源：指数预设(29)/指数成分股/粘贴代码列表/全市场A股；参数：起点/间隔/抖动/熔断/跳过已最新；**v1.43/§7-B11：非模态 + 任务交后台队列**（旧版模态冻屏、线程挂在弹窗上 ⇒ 下载期间整个界面不能动），进度是队列的投影；失败清单可复制；**⚡「全市场扫描就绪」一键预设**（全A · 2016起 · 跳过已最新，D6-2） |

---

## 4. 目录结构与代码地图（**逐文件地图已拆出 → `docs/reference/CODEMAP.md`**；此处只留顶层骨架 + 体积纪律）

> **v6.50 搬家说明**（§10-14「先搬走，再写新内容」）：逐文件树是**查阅型**内容，却占了本文件
> ≈19% 字符、把"现状 / 铁律 / 下一步"挤到读不完的边缘。现在：
> **① 逐文件地图 → `docs/reference/CODEMAP.md`**（每层每个文件干什么）；**② 本文件只留顶层骨架**；
> **③ 大文件红黑榜（≥400 行）与体积纪律仍在下面** —— 行数永远只存这一处（§10-14 纪律①）。

```text
Jian/                    # 根目录只留"门面"（§10-13 白名单）
├── main.py              #   唯一启动入口：建数据目录、pg 抗锯齿、装配 MainWindow
├── requirements.txt     #   唯一依赖清单（全部精确锁定：7 直接 + 28 传递）
├── version.json         #   ⚠ 发布物：UPDATE_CHECK_URL 直链指向**此文件** → 禁止移动/改名（§9-A）
├── docs/RULES.md        #   本文件（唯一权威记忆，**故意**留在根：第一眼要看见）
├── .gitignore           #   忽略 __pycache__ / screenshots / *.db / samples/* / 实例* 等隐私
├── config/              #   全局常量（APP_VERSION / 颜色 / USER_DATA_DIR / 更新直链）
├── models/              #   数据契约（TradeRecord —— 全链路唯一闭环交易契约）
├── core/                # 【纯计算层：零 UI 零网络】引擎门面 / 解析落库 / 指标 / 公式 DSL / 回测内核
├── data/                # 【数据获取/存储层】行情源 / 数据湖 / 同步门面 / 交易日历 / 各类 *_store
├── ui/                  # 【表现层：只做展示，禁 SQL/爬虫】views / widgets / dialogs / workers*.py(唯一 QThread 处)
├── scripts/             # 【只给人手动敲命令，不进 app import 图】（sync_roster.py）
├── tests/               # 【人工运行的验收脚本】smoke_chart.py / smoke_pages_overlay.py
├── design/              # 【HTML 交互样板："先方案后动手"的方案件，app 不 import】v1.43 正式登记（§10-13）
├── samples/             # 【私有样例：是数据不是代码，.gitignore 整体忽略】
└── docs/                # 【给"未来的我"读的归档，app 不 import】
    ├── docs/history/README.md  #     时间线 + §8 完整 changelog（历史数字冻结）
    ├── docs/playbook/INDEX.md #     §11.5「最容易踩的坑」全量清单（编号不变）
    ├── docs/archive/README.md  #     已完成主案规格 + 旧审计发现 + §11.6 历史块
    └── docs/reference/CODEMAP.md  #     ★ 逐文件地图（本文件 §4 的详细版）
```

→ **要看"某个文件到底是干什么的、纪律钉在哪"**：`docs/reference/CODEMAP.md`

**体积红黑榜（★1.59 全量重测；2026-12-15 复核 top 8 见下）· 口径与纪律：**
- **2026-12-15 实测 ≥800 非空行**：`ui/views/portfolio_view.py` 1651 · `ui/widgets/sweep_chart.py` 1109 · `ui/main_window.py` 1108 · `data/akshare_feed.py` 1021 · `ui/widgets/breadth_flow.py` 979 · `ui/views/data_manager.py` 973 · `data/sync_service.py` 943 · `ui/views/backtest.py` 876（其余下方条目为历史值，现测以 `scripts/gen_codemap.py` / `MODULE_INDEX.md` 为准）。
- **只给 ≥400 行的文件标行数（v6.16 用户拍板）**：行数的唯一用途是"提醒哪个文件快膨胀到
  不该再堆功能"，逐个文件维护精确数字只会定期返工（v6.15 那批实测已有 10+ 处对不上）。
  **<400 行的文件在 §4 一律不标数字**；要看体积请现测（口径 = **非空行**）。
- **业务文件 ≥400 行（★v1.46 现测 = 本轮动过的文件；其余仍是 v1.45 的数。涨落史不抄在这里，
  只存"现在多长 + 再长怎么拆"；顺序大致降序）**：
  `tests/smoke_pages_overlay.py` **8415**（冒烟：内核/页面）>
  `tests/smoke_chart.py` **5677**（冒烟：内核/页面）>
  `ui/views/portfolio_view.py` **1405**（★1.90 拆出 `PfCard`/`RingChart`/配色 → `ui/widgets/portfolio_parts.py`；★1.90 调仓记录的**列表控件**与**整形**又拆出 `ui/widgets/portfolio_changes.py`（`ChangeList` + `build_records`，<400 不标数字）；**仍越线三倍** —— 下一步拆 `_build`(~350) 的"三栏版式"与 `_render_p1`(~250) 的"净值装配"各成伴生件）>
  `ui/views/backtest.py` **990**（★2.04 已把"预览回放态"拆到 `ui/widgets/backtest_preview.py`；★v6.79 加 H4「总库有更新版」接线；★v6.80 H6 删掉策略下拉/保存当前/移除与「存为配方」⇒ 回落，再加**摘要条「ƒ 库」入口**）>
  ⚠ `ui/widgets/custom_widgets.py` **781**（★1.59 / §7-B14 批3：**样式族已拆出**
    `ui/widgets/styles.py` **496**（非空 —— ★用户 2026-10-01 UI 反馈新增 `WARN_HINT_QSS` 后**过 400** ⇒ **再加常量先按域拆**：候选 `styles_chart.py`（图表）/ `styles_form.py`（表单））—— QSS 常量 / QSS 生成器 / 字体栈定义只此一处，
    本文件保留控件与工厂并对公开名做同名再导出（零 noqa）；再长按"图表控件 / 布局容器"继续拆）>
  ⚠ `ui/widgets/backtest_history_ui.py` **757**（★2.04 已把 `ScanStatBar` / `SectionCard` /
    `MiniEquityChart` 拆到 `history_parts.py`；★v1.46 重做：四态占比条 + 条件代码块 + 换行动作行 +
    净值图外套 `chart_card`；再长优先拆预览/表格）>
  ⚠ `core/cross_section.py` **756**（★2.04 已把阈值/帧准备/读数拆到 `core/scan_filters.py`；
    粗筛掩码与 scan_io 仍在原文件；新增优先另起模块）>
  ⚠ `ui/widgets/desk_layout.py` **625**（★v6.80：顶部工具行加「ƒ 库」入口；再长拆出配方页 `build_formula_page`）>
  ⚠ `ui/widgets/annotation_layer.py` **612**（场景 I/O 可再拆进 `annotation_draw_session.py`）>
  ⚠ `data/sync_service.py` **899**（★2.04 已把失败文案拆出 `data/fetch_messages.py`；v1.40 日历新鲜度 + v1.44/1.45 spot 秒补 +
    v1.47 复权自愈 + v6.67 除权闸门 + **v6.68 `fetch_industry_page` 门面**；再长把"失败分类与人话文案"
    抽成 `data/fetch_messages.py`）>
  ⚠ `ui/widgets/chart_host.py` **447**（★1.77 删掉整块"分界拖动"机制后从 585 降下来 —— 那机制 M3 早已不用，
    是**孤儿**：无人调用的机制会腐化，且"拖了也不生效的假把手"比没有更坏；护栏 = 冒烟断言宿主里不许再出现
    `enable_divider_drag` / `_drag_pairs` / `_divider`。仍是宿主级可复用件（§9-U），再长按职责拆）>
  ⚠ `data/annotations.py` **524**（**再加新类型前**先把 kind 常量表拆成 `data/annotation_kinds.py`）>
  ⚠ `ui/views/data_manager.py` **537**（**已破 500**；v1.43 交队列未净减、v1.45 删独立间隔旋钮换⚙入口、
    **v6.71 §9-F③ 删私有 `_FLAT_QSS` 副本⇒净减 2**；再长拆"分区清单 / 同步操作条"两件）>
  ⚠ **新** `ui/main_window.py` **812**（★v6.71 越线 + ★v6.73 S2-0 加导航入口与设置页 + ★v6.79 §7-B16
    加 **ƒ 函数库页 + 总库浮窗属主**（`show/hide` + `hub_ui` 位置/开合记忆 + 拖动累加 + `_restore_hub_ui`）/ 载入路由 /
    ★v6.80 H6 **两个取口** `current_formula_draft()` + `current_plan_api()` + 页面切换重刷方案区；
    退出守卫 `_exiting` / `_paint_stopping`（**`ExcludeUserInputEvents`**）/ `_wait_downloads_to_stop` + 关窗收线程；
    本文件定位就是"只做装配与分发"，**已明显越线** ⇒ 下一步把【导航按钮轨 + 角标 + 事件过滤】抽成
    `ui/desk_nav_rail.py`、把【两个浮层（下载/总库）的属主与位置记忆】抽成 `ui/float_layers.py`）>
  ⚠ **新** `ui/widgets/scan_layout.py` **518**（★v6.79 实测**新越线**；★v6.80 H6 删方案库三颗 ⇒ 回落，
    又加摘要条「ƒ 库」⇒ 回到 411 —— **再加东西先拆**：候选 = "顶栏 / 摘要条 / 结果区"三段各自成件，
    或把两个 `EditPane` 子类挪出去）>
  ⚠ **新** `ui/widgets/breadth_flow.py` **979**（★1.77 **已执行拆件候选①**：多方案 + 关系报告整块搬走 ⇒ 原来的 1388 行降到 953；新件 `ui/widgets/breadth_plan_flow.py`（多方案：`plan_field`/`plan_digest`/`item_uid`/`item_frame`/`scan_plan_queue`/`on_import_item` + `_RANGE_OFFSET`）与 `ui/widgets/breadth_relation_flow.py`（三视图/关系报告/导出）；两者都是 **mixin**（`BreadthFlow(Mixin…, Mixin…)`）⇒ 调用点与断言**零改动**）（★1.73 期 1 起**越线**、★1.74/1.75/1.76/1.77 **四轮连涨**
    —— **已远超红线，再动先拆**）：逐统计项取帧与切片 + 统计项增删改 + 三道闸判据与闸条同步 +
    ★1.76 **三视图与关系报告**（`current_view` / `relation_report` / `_refresh_views` / 两个导出）+
    ★1.77 **多方案**（`plan_field` / `plan_digest` / `item_uid` / `item_frame` / `outcome_for` /
    `scan_plan_queue` / `_run_queued_plan` / `_queue_step` / `on_import_item`）+ 引导条与三道闸说明 +
    副图高度 + ⚡增量 / ⟳重算 / 指数补拉链同居。**拆分候选（按该拆的先后）** = ① **多方案 + 关系报告**
    整块（`item_uid` / `item_frame` / `outcome_for` / `scan_plan_queue` / `_run_queued_plan` /
    `relation_report` / `_refresh_views` / `on_export_*`）→ `ui/widgets/breadth_plan_flow.py`；
    ② **统计项 + 三道闸**整块（`_after_items_changed` / `on_item_*` / `gate_verdicts` / `_sync_gate_bar` /
    `on_thresholds_changed`）→ `ui/widgets/breadth_items_flow.py`；③ "引导与说明"
    （`on_hint_dismissed` / `show_gates_help`）→ `ui/widgets/breadth_hint.py`）>
  ⚠ **新** `ui/widgets/breadth_layout.py` **490**（★1.73 期 1 起**越线**、★1.75 期 2、★1.76 期 3 再涨；
    ★1.77 期 4 **未动它**）：抽屉**第五张卡**「📋 统计项」+ 首次引导条 + **闸条** + **三视图堆叠**
    （`QStackedWidget` + L1 分段控件）+ 行区 `QScrollArea` + 副图高度 / 均线窗口 / 三道闸阈值行；
    候选 = 把"引导条 + 闸条 + 三视图堆叠与分段控件 + 判定口径文案"抽成 `ui/widgets/breadth_hint.py`，
    或把 `BreadthItemsPane` 按"卡片"挪出去）>
  ✅ **★1.77 拆件新建（都 <400）**：`ui/widgets/breadth_plan_flow.py` · `ui/widgets/breadth_relation_flow.py`（见上条；拆件纪律：**只搬代码不改行为**、mixin 保持 MRO、搬走的方法仍靠 `self` 协作）>
  ✅ **★1.76 新建且 <400**：`ui/widgets/relation_chart.py`（事件对齐图 + 领先滞后图）·
    `ui/widgets/relation_card.py`（量化卡 + CSV 行 + 导出按钮）· ⚠ `core/relation_stats.py`
    （**离 400 只差 19 行** ⇒ **下次加函数先拆**：候选 = 把第 6 节"与指数的关系"整块挪
    `core/relation_metrics.py`）>
  ⚠ **★1.77 新越线（刚过线，趁早拆）**：`ui/widgets/breadth_rows.py` **421**（多行小图 + 四指数图形 +
    色带 + `min_content_height`；候选 = 把"指数副图四图形"抽 `ui/widgets/index_pane.py`）·
    `data/scan_store.py` **406**（键五样 + 会话缓存 + 增量续接 + ⚡合并；候选 = 把"增量续接 / 合并"
    抽 `data/scan_merge.py`）>
  ⚠ **新** `ui/main_window.py` 实测 **796**（★1.72 起：回测子页签路由**改按控件身份**（`_bt_tab_name`
    + 四处取口）+ 导航前缀按实测字宽对齐 ⇒ 从 706 再涨；拆件方向不变：`desk_nav_rail` / `float_layers`）>
  ⚠ **新** `ui/views/param_sweep.py`（★v6.86 / §7-B15 越线且视觉返工后更重：薄壳+编排+统计装配同居；
    **再动先拆** —— 候选 = "统计装配与结果渲染（_compute_and_show/_show_heatmap/_fill_table/_save_snapshot）
    → `ui/widgets/sweep_results.py`"，视图回到纯装配）
  ⚠ `ui/widgets/sweep_form.py` **630**（★R2 已把 ⑤门槛 + ⑥运行 + 构件原语拆出去 ⇒ 从 488 回落；仍在 400 上 —— **再动先拆**：候选 = "③ 网格编辑 / ④ 口径与窗口"两段各自成件）>
  ✅ **B15 新建件台账**（<400 的**不标数字**；**`sweep_chart` 976 已越线 ⇒ 见上方红榜，别再当"小件"看**）：`core/sweep_plan.py` · `core/sweep_stats.py` 150 · `core/index_regimes.py` 254 ·
    `core/param_sweep.py` 232 · `data/sweep_archive.py` 281 · `core/conditions.py` 90（★1.66 新建：**条件配置 → DSL 唯一真源**，UI / data 两侧共用）·
    `ui/widgets/sweep_chart.py` **976**（已越线，见红榜；再往里加图前先按"绘制 / 交互 / 几何"拆） · ★R0/R2 新建：`ui/widgets/sweep_results.py`（结果装配与渲染；★1.79 把成本逻辑挪去 `sweep_cost`）· ★1.79 新建：`ui/widgets/sweep_cost.py`（成交成本卡：口径 + 三档佣金 + 进度 + 逐档结果）· `ui/widgets/sweep_compare.py`（快照 A/B 对比，只读）· `ui/widgets/sweep_run_form.py` 98（⑤⑥ 运行面板）· `ui/widgets/sweep_parts.py` 93 · `ui/widgets/symbol_pick.py` 41（选标的共用件）· **★1.66 新建**：`ui/widgets/sweep_input.py` 96（输入侧：页面刷新 + 策略/标的联动）· **★R3 新建**：`ui/widgets/sweep_regimes.py` 106（切块与区间：时间轴卡 + 预设组织 + 重新切块）（表单构件原语）（非空行，2026-10-01 实测）
  ★**设置类四件**：`ui/settings_registry.py` **567**（设置项唯一真源；支持**动态只读** `value_fn`
    与**动作项** `action`）· `ui/views/settings_view.py` · `ui/widgets/settings_render.py`
    （类型→控件工厂，五类）· `ui/dialogs/em_login.py`（登录唯一入口）
    —— **新设置一律进这四件，别在页面里手写**
  ⚠ `data/em_market.py` **496**（双档取数 + 每日额度闸门 + 全局最小间隔 + S2-1b 自检；
    **再加通道先分文件**——候选：`em_selfcheck.py`）
  ⚠ `data/akshare_feed.py` **665** / `data/sync_service.py` **899**（都是老越线；**再加门面函数先想分件**）
  ⚠ `ui/widgets/scan_flow.py` **763**（★2.04 已把补全调度拆到 `scan_enrich_flow.py`；★v6.74 补全调度接线后越线：**再加流程先拆**——
    候选拆法 = "范围解析 / 补全调度 / 回执文案" 三件）
  ★**新** `ui/widgets/scan_enrich.py`（扫描后按轮补全：分轮 / 停止条件 / 渐进刷新）
    —— **补全类改动一律进它**（别再往 `scan_flow` 里堆）
  ⚠ `ui/views/trading_desk.py` **498**（★v1.43 纠偏：旧写"345 已退出 400 线"是 1.23 的数，
    1.24/1.34 之后重新越线；再长继续往 `desk_*.py` 外搬）>
  `core/backtest.py` **558** > `data/akshare_feed.py` **665**（★v6.69 **东财取数整块搬出** ⇒ 回落，只留日线/
    花名册/成分股门面）> `data/em_market.py` **496**（东财两通道 + ★v6.72 **传输层**：IPv4/代理降级/失败分类）>
  `data/em_throttle.py`（失败退避：★v6.74 **按通道分桶** + 失败后至少静默 60s
    + ★v6.72 代理类固定冷却 / 抗抖动连击 + `describe_all()`）>
  ★**新** `data/net_env.py`（网络策略唯一出口：地址族限定 IPv4 + 代理指纹 + 可回退开关）>
  ✅ `ui/workers.py` **58** 行门面 + 领域件：`workers_scan` 213 · `workers_download` 398 · `workers_sync` 198 · `workers_backtest` 177 · `workers_imports` 39 · `workers_core` 43 · `workers_throttle` 122（★2.04 拆分；★v1.45 越线 + ★v6.69 三个后台 worker 加 `cancel()`
    + **★v6.71 §9-F② `SyncWorker` 两路径各记一行 `symbols_attempted`**
    + ★v6.74 S2-1b `NetSelfCheckWorker`（网络自检，**可取消**）；
    **仍是全 app 唯一 QThread 处**；新增 worker 按领域放对应 `workers_*.py`，不要再回填门面）>
  ⚠ `ui/download_hub.py` **429**（★1.59 / §7-B14 批2：过渡**再导出已撤** —— 外部一律直连
    `ui/download_jobs`（DownloadJob / 状态常量 / SingleSyncGate / hub_of），hub 本体只留
    "排队 + 串行执行 + 广播" + 孤儿自清 / 续传幂等；**重回红榜，勿再往里堆**）>
  ⚠ `ui/widgets/breadth_flow.py`（行数见 §4）（★v1.46 纠偏：§7-B12 之后长期未测；收口时与
    `scan_flow` 一起把"范围解析→体检接线→重跑等待"收进 `ReadinessFlow`）>
  ⚠ `ui/widgets/scan_flow.py` **763**（★2.04 拆出 `scan_enrich_flow.py`；★v1.46 纠偏 + ★v6.69 行业每批 3 页/退避守卫/失败回执收口；
    再长把"行业与估值两条后台抓取"抽成 `ui/widgets/scan_sources.py`）>
  ⚠ `ui/widgets/desk_watch.py` **486** > ⚠ `ui/widgets/backtest_result.py` **492** >
  ⚠ `ui/dialogs/bulk_download.py` **523**（v1.43 交队列后不再持有线程；v1.45 删四个旋钮后回落；
    **v1.66 加「复权口径」= 一个分区一个任务**；再长拆"来源区 / 口径与参数区"两件）>
  ⚠ `ui/widgets/desk_data.py` **585**（★v1.47 价格接缝 + ★v6.66 回执带口径 + ★v6.67 一次同步两个口径
    （`SYNC_ZONES`/`_gate_for`）；再长把"体检判据"抽成 `ui/widgets/desk_health.py`）>
  `core/database.py` **435** > ⚠ `data/backtest_archive.py` **556**（★v1.46：scan 记录显式分组 +
    `filter_options` + 淘汰按范围分组；再长把 `build_*` 拆 `archive_build.py`）>
  ⚠ `ui/widgets/desk_formula.py` **409** >
  ⚠ `ui/widgets/backtest_panes.py` **460**（★v1.43 纠偏：旧写"395 在线内"已越线；★v6.80 H6 删「存为配方」）>
  ⚠ **新** `ui/widgets/desk_formula.py` **409**（★v6.80 实测**新越线**：公式编辑/编译/资产化/互送 + 本批新增
    `current_formula_draft()` 并删掉 `save_formula_as`；**再加东西先拆** —— 候选 = "公式编辑/编译" 与
    "配方页渲染" 两件）>
  ⚠ `ui/widgets/backtest_flow.py` **436**（再长把"存档接线"抽成伴生件）>
  ⚠ `ui/widgets/readiness_flow.py` **512**（★v1.46：历史不足可见说明 +更新不覆盖结果区
    +`scope_snapshot/mark_archived` +体检结束回调；★v6.66：+`SYNC_CALIBER_LABEL` 口径进回执；
    再长按「体检渲染 / 下载编排」拆）。
  ✅ 未越线但曾经很长的：`ui/widgets/annotation_shapes.py` 296（v6.29 拆出 `annotation_layouts.py`）、
  `adaptive_axis.py` 396。
- **验收脚本不参与"业务文件瘦身"**：`tests/smoke_chart.py`、`tests/smoke_pages_overlay.py`
  （**它们不是业务文件，别为了让数字好看去拆**；断言数见 §11.7）。
- ✅ **历史拆分叙事（`backtest.py` 1697→787 / §9-U + §9-L 收官 / v6.6–v6.15 行数涨落）
  → 已搬 `docs/archive/README.md`「四、§4 体积红黑榜·历史条目」**（v6.35）。
  ⚠ 那批里"`ui/views/` 全部回到 400 线内"是 1.26 的结论，**现已过期**（看上面现测）；
  **仍然成立的纪律**：**新能力一律落到 `ui/widgets/*` 或 `data/*_store`**（§10-12）。
- ✅ **v1.43 新建的三个下载件（v1.45 现测）**：`download_bar.py` 123 / `download_queue_panel.py` 304
  仍 <400 不标数字；**`ui/download_hub.py` 已越线（430，见上）**——新能力另起模块、不往弹窗与页面里堆。
`data/portfolio_store.py` · `ui/views/portfolio_view.py` · `core/portfolio_stats.py`（★1.85 组合 P0/P1 新建，<400 不标数字）
- ✅ **v1.46 新建的小件（均 <400，不标数字）**：`ui/widgets/history_kinds.py`（kind 声明式注册表，
  132 行）、`ui/views/backtest_history.py`（薄壳，267）；样板目录 `design/1.46-run-history-ui/`。
- ✅ **v6.79 / §7-B16 新建的小件（均 <400，不标数字 —— 行数请现测；§4 只给 ≥400 的标数字）**：
  `data/hub_assets.py`（内容命中 / 引用计数 `ref_map` / 快照时效 / 删引用，**零 Qt**）·
  `data/hub_migration.py`（一次性收编，幂等）· `ui/views/formula_hub.py`（A 页薄壳）·
  `ui/widgets/hub_layout.py`（版式 + **列表行唯一画法 `build_asset_row`/`asset_row_meta`**）·
  `hub_flow.py`（行为 + **保存/删除的唯一实现**）· `hub_editor.py`（编辑面，A 页与浮窗**共用同一个**）·
  `hub_latest.py`（**H4 公共件**：两处桥接共用）· `hub_float_list.py`（★H7 **浮窗的统一列表**：
本页方案 + 函数资产并在一处、行带类型徽标、**双击即用**；原名 `hub_float_fn.py` 已退役）·
  `formula_hub_panel.py`（统一浮窗壳：两区分段 + 「📚 本页方案」区 + 拖动/开合）。
  **★v6.79 删除**：`ui/widgets/formula_library.py`（旧配方库对话框，生产零入口）。
  ⚠ **补栏纪律**：再长先拆 `hub_flow`（列表 / 详情 / 编辑 / 体检 四块各自成件）。

---

## 5. 数据契约、铁律与关键口径（改代码前必读，防回归）

### 5.1 TradeRecord 字段语义（`models/trade.py` 为准）

| 字段 | 类型 | 语义/约束 |
|---|---|---|
| `trade_time` | datetime | **唯一主时间锚点** = 平仓/盈亏实现日，恒为纯日期 00:00:00，禁止自动填充时分 |
| `account` / `symbol` / `direction` | str | 账户；合约代码；LONG/SHORT（方向四象限由买卖动作推导，不单独存） |
| `lots` | int | 手数 |
| `net_profit` / `commission` | float | 平仓盈亏(毛) / 手续费；**净额 = net_profit − commission** |
| `internal_id` | str | MD5(账户_单号_交易日期_数量) 确定性哈希；FIFO 切片追加 `#索引` 盐防撞 —— 幂等基石 |
| `trade_id` | str | 展示用 `M_{uuid8大写}` |
| `entry_time` | datetime? | 开仓腿真实时刻（可空；孤儿/纯日期为 None，绝不填 0） |
| `entry_price`/`exit_price` | float? | 开/平仓价（待缝合孤儿 entry_price=None，UI 显示 —） |
| `entry_fill_time`/`exit_fill_time` | str | 原生成交时刻 `HH:MM:SS`（原始数据，完整入库） |
| `time_source` | str | DATE_ONLY / STATEMENT / MANUAL（时刻来源可追溯） |
| `multiplier` | float | 合约乘数：由 `成交额/(价×手数)` 反推（IF=300/IM=200），非近整数则 0 |
| `is_orphan` | int | 1=开仓腿缺失待缝合（CFMMC 专属概念，手工录入不卷入） |
| `strategy_tag`/`entry_reason`/`reflection`/`screenshot_paths` | str | 复盘语义字段；截图路径以 `;` 拼接 |

**DB 附表（`core/database.py`）:**
`trades`（主表）、`open_legs`（未平开仓腿，跨月延续，全量覆写幂等）、
`import_coverage` + `coverage_gaps`（月度资金勾稽 + 用户确认跳过月）、`market_symbols`（花名册）。
**数据湖 zones（`market_db.py`，v1.43 现测共 9 个）:** `kline_daily`、`kline_daily_raw`(v6.13 不复权)、
`kline_min`、`index_daily`、`macro_eco`、`fin_report`、`valuation`、`sentiment`、`hot_topic`。

### 5.2 通达信公式引擎（`core/formula/`）

- 分层：`tokens`(词法) → `parser`(递归下降→AST) → `runtime`(函数求值) → `program`(整段程序)
  → **`draw`**(绘图 IR 契约，v6.2/P1 新增：`COLOR_TABLE` + `DrawSpec`/`DrawData` + 属性校验)。
- 门面 `FormulaEngine`：`validate/parse/evaluate/signal`；报错分 `FormulaCompileError`/`FormulaEvalError`。
- 内置函数（16 个）：MA EMA SMA REF HHV LLV COUNT SUM IF EVERY CROSS BARSLAST ABS MAX MIN
  **COUNT_TRUE**；多输出内置 MACD(DIF/DEA/HIST,×2) 与 KDJ(K/D/J)；列别名 C/O/H/L/V；
  `=`/`<>` 走容差近似。
  - **`COUNT_TRUE(条件1, 条件2, ...)`**：逐日统计 N 个条件同时成立的数量（变参 1~99）。
    它是「条件组 Gate · 至少 N 个满足」的翻译目标：表达式恒定一行，任意条件数都不爆炸。
    （等效：`>=1` 即 OR，`>=条件总数` 即 AND。）
- 整段程序 **4 态**（v6.2 · P1）：`X:=...` 赋值、`X:...,COLOR...` 输出（属性**不再忽略** ——
  解析成 line/hidden 绘图规格，变量取值行为不变）、`STICKLINE/DRAWICON(...)` **绘图指令**
  （编译成 `DrawSpec`，求值产出 `DrawData`）；旧 `SKIP` 已移除。
- **属性尾巴要先摘掉再解析**（v6.5 · §9-Q-1）：`STICKLINE(...), COLORFF0000;` 是**合法写法**，
  顶层逗号之后的 `COLORFF0000` 是**绘制属性**、不属于表达式 —— 把整条语句直接送 `parse()`
  会让**存量已保存的函数当场报错**（真实事故）。
- **报错边界（v6.5 修订 v6.0 的"一律报错"）**：`STICKLINE/DRAWICON` 参数错 → 报错；
  已知但本期不实现的绘图函数（DRAWTEXT/DRAWBAND…）→ 登记 `kind='unsupported'` +
  **非阻断提示**（绝不 hard fail）；只有**完全不像函数调用**的语句才报错。
  绘图 IR 见 `draw.py`，纪律见 §11.5-14。
- 求值入口三枚（都走唯一的 `_run_programs` 循环，永不各写一遍）：`execute_programs`（只出变量，
  **行为与旧版逐位一致**，供检测/条件/指数门控）、`execute_programs_with_draws`（同一 EvalContext
  一遍同时出 `(变量, [DrawData])`，供渲染）、`execute_programs_with_draws_grouped`（v6.8：
  draws **按函数段分组**返回 —— 行情页"每段可选目标窗格"的引擎依据；
  ⚠ 各段仍共用一个变量池，**勿**按目标分组各跑一遍）。
- **多函数段共享执行（阶段A）**：`program.execute_programs(programs, df, params)` 让多段函数
  在【同一个 EvalContext】按序执行 ⇒ 共享变量池；后段可引用前段产出变量；同名后者覆盖，
  语义 = 各段文本以分号拼接成一段后执行，完全一致。`execute_program` 单段入口兼容保留。
- 缺参探测：UI 对全部函数段试运行，捕获"未定义的名称"→ 正则提取参数名 → 占位 5.0 复测
  （见 §7-B3）；`runtime._period` 对窗口类函数校验 `周期≥1`，非法给出友好错误而非裸抛。

### 5.3 产品决策与口径（禁止回归的既定结论）

- **A. 时间双轨制**：`trade_time` 永远纯日期；原生 `*_fill_time` 完整入库；
  用户「时间精度」偏好只控显示/排序（`preferences.time_precision`：DATE_ONLY/FILL_TIME），
  首次导入**强制选择**、流水页可随时切换。
- **B. 净额口径**：胜率/盈亏比/单笔极值/净值曲线/**盈亏筛选**一律用 `net_profit − commission`；
  毛利与手续费单列对照（实测净额胜率 45.2% vs 毛利 51.6%）。
  ✅ v5.13：流水页 / 复盘页的「仅盈利 / 仅亏损」筛选器已由毛利改净额（§9-O1 已修）。
  ✅ **v6.9：逐笔展示层也全部改净额**（§9-P1 收尾）—— 着色/正负号/标记色/高亮带方向
  一律经 **`core.utils.record_net_amount(record)`**（全站唯一取值口径，容忍
  Series/dict/TradeRecord + NaN），流水页盈亏列**列名改「净盈亏」并显示净额**
  （毛利 = 净额 + 右列手续费，Dashboard 仍单列毛利 KPI）。
  **至此"全站再无例外"首次真正成立**。新建任何"盈利/亏损"判定时，**必须**先调
  `record_net_amount()`，不要再手写 `net_profit - commission`（多处手写必然漂移）。
- **C. 范围聚焦**：**交易流水/深度复盘只做期货**（股票导入链路已整体删除）；
  股票仅保留「市场行情」「市场回测」侧的行情/回测能力。
- **D. 持仓时长三级口径（v1.3 回归）**：① 开仓带时分→精确计时；② 仅日期→本地交易日历
  `trading_day_count`（无行情回退自然日并标注）；③ 无开仓时间→显示 `—` 绝不猜。
  统计必须标注覆盖样本（covered/total，UI 放 tooltip）。
- **E. 买卖分类**：面向个人，不做投机/套保/套利；只留买入开仓/卖出开仓等四象限文案，
  由 `direction` 推导并在 UI 呈现。
- **F. 孤儿单四层防御（不阻断）**：① 持仓明细页签→下月期初腿；② open_legs 持久化 +
  **全局按(日期,时刻,序号)排序后只跑一次 FIFO ⇒ 分批导入≡一次性导入**；③ 资金链
  `上月结存↔客户权益` 对账 + 漏月告警（最早导入月豁免；用户可登记"确无交易"）；
  ④ `is_orphan=1` 显式标记 + 复盘页手工补录(开仓日期/价,来源 MANUAL)，补导早月自动缝合。
- **G. 交易回放双点锚定**：完整闭环(entry/exit 齐全)→开/平双虚线+价格点线+盈绿亏红高亮带；
  孤儿/老数据→诚实降级单点，标题标"开仓信息缺失"，绝不硬凑坐标。
- **H. 回测铁律**：A股单市场、LONG-only。**信号语义 = 条件布尔为真即触发**（"金叉"类瞬时信号由
  `CROSS` 规则制造；持续为真的条件会在离场后再次进场），收盘评估次日开盘成交；末根K线当日收盘强平
  （`force_close`）；**默认数据窗口 2016-01-01**（v5.6 由 2018 放宽，三处必须同源：
  `core/backtest.DEFAULT_START_DATE`、`ui/views/backtest.py` 的「全部(2016起)」预设、
  起始日期控件的 `setMinimumDate`）；通达信优先级最高（Python 沙箱=远期第二作者）。
  区间快捷档：近3个月 / 近6个月 / 近1年 / 近3年 / 近5年 / 全部(2016起)（顺序即下拉顺序）。
  阶段B 硬性风控（止损/止盈/移动止盈/最长持仓）**盘中触发当日即离场、优先于卖出信号**，
  `max_bars` 超时按当日收盘强平——口径详见 §6.5-B。
- **I. 防呆幂等**：DB 一律 `INSERT OR IGNORE`；任何导入必须向 UI 反馈 `inserted/ignored` 统计。

---

## 6. 已完成能力清单（**v6.37 起：逐模块全量核对已搬 `docs/archive/README.md`「六」**）

> **为什么搬走**：它本质是"**已完成**"的台账（§10-14 防漂移纪律③：**已完成的不再回改正文**），
> 且 13.4k 字符里大半是"当年怎么做的"叙事 —— 主文件逼近 100k 硬指标，按"先搬走，再写新内容"处理。
> **逐模块的 `[x]` 明细与验收数字**一律以归档为准；本文件只留**能力索引**（"这功能有没有" 30 秒能查到）。
> 新增能力：① 下表补一行要点；② 明细写 `docs/history/README.md` 的版本行（**别在这里长肉**）。

| 模块 | 能力要点（现状） | 代码位置 |
|---|---|---|
| 交易流水 · 账户 | 交割单导入（CFMMC 解析 / 期货分月）+ 覆盖度体检 + 孤儿腿缝合 | `data/data_feed.py` + `feed_*` · `core/engine.py` |
| 市场行情 | 股票/期货 · 日/周/月 + 分钟 1/5/15/30/60 · 前复权/不复权 · 自定义公式叠加 · 32 种画线 · 配方库 | `ui/views/trading_desk.py` + `ui/widgets/desk_*` |
| 市场回测 M1 | 单股 LONG-only · 三档成交时点 + T+1 硬约束 · 阶段 B 风控离场器 · 策略库 / 对比 | `core/backtest.py` · `ui/views/backtest.py` |
| 复盘 | 日历 · 月度 · 时长分析 + 交易回放（双锚点）+ 清单/编辑卡（§9-U 可拖分栏） | `ui/views/review.py` + `review_*` |
| **🗂 运行历史** | M1/M2/M3 三种快照（★v1.46 重做）：kind 声明式列/动作 · 范围名带指数 · M2/M3 走**四态占比条 + 条件全文可复制**（无净值图）· 载入回放(M1)/复用/重跑/送行情(M1)/重点/删除 · 搜索防抖 · 自动存档有回执 | `ui/views/backtest_history.py` + `ui/widgets/backtest_history_ui.py` + `history_kinds.py` · `data/backtest_archive.py` |
| 数据管理 | 分区清单（行数/范围/体积/更新时间）+ 勾选删除 + 增量/全量 + 批量预下载 | `ui/views/data_manager.py` |
| **全市场筛选 M2** | 某一天的全市场横截面筛选：三态 KPI + 结果表（双击跳行情，超 2000 行截断说实话）· 粗筛漏斗（含换手率/市值）· **基准日先选后扫（日历自由选 + 轴外就近落位，v6.43）** · 缺数据扫描前二次确认闸门（v6.43）· 切日期零成本 · **就绪度体检 + 「⬆ 更新到最新交易日」**（v6.39/1.35 合并一键；v1.43 交后台队列） | `ui/views/scan_view.py` + `ui/widgets/scan_*` + `readiness_flow`（v6.37/39/43） |
| **广度统计 M3** | 逐日"有多少只满足条件"：广度家数**柱状/折线双视觉**（默认柱状+MA5 趋势线，家数刻度取整）+ 指数副图 x 联动（**折线/面积/K线/美国线四图形，按日对齐只画当前区间，v6.43**）+ **两窗格轴对齐**（v6.43）；**分界把手拖动已于 ★1.78 删除**（"拖了不生效的假把手比没有更坏"）· **⚡只补新交易日**（增量续算，历史一天不动）· **⟳全量重算**（二次确认）· 区间切片零成本 · **就绪度体检 + 「⬆ 更新到最新交易日」**（v6.39/1.35 合并一键；v1.43 交后台队列） | `ui/views/breadth_view.py` + `ui/widgets/breadth_*` + `readiness_flow`（v6.38/39/43） |
| 基础设施 | parquet 分区数据湖 + SQLite + 偏好/配方/自选/标注（原子写）+ 自动更新检查 + **全局后台下载队列**（v1.43：串行 K=1、底部下载条 + 导航角标 + 非模态队列面板；**★v6.71：被中断的任务行内给「继续 N 只」（只补真没碰过的），关窗有「正在停止…」回执**） | `data/` · `core/` · `ui/download_hub.py` + `ui/download_jobs.py`（任务形状） |
| **§6.5 远期** | **组合级多标的引擎**（指数择时 → 全市场挑股 → 资金分配）—— 见归档「六」 | — |

## 7. Roadmap：未完成项（按优先级与依赖重新分类）

> **2026-12-15 归类**：本节保留历史主案口径；**未完成项现状以 `docs/STATUS.md` §4 为准**（已完成 / 待做 / 暂缓 / 远期已分栏）。
> 其中 B13 未动工 = S2-3 外观与深色主题、S2-6 快捷键；D1/D2/D4 为远期/暂缓；B17 组合 P0–P4 已落地，余行业覆盖与多组合对比（用户未提）。

### A 类 · 半成品闭环（**A1/A2/A3/A4 均已 ✅**，详情搬 `docs/archive/README.md`「一、§7-A」）
- **A1 [x] 行情涂鸦板持久化** → 已由 §7-B3/P6 吸收升级（`data/annotations.py` + `annotation_layer.py`，三类标注按 (标的,周期) 持久化、逐个独立删除）。
- **A2 [x] 回测结果导出** → v1.36 图表能力补齐：CSV 明细 / PNG 报告图 / xlsx 内嵌净值曲线+买卖点。
- **A3 [x] P0 数据管理页** → `DataLakeManager` + `ui/views/data_manager.py` + `bulk_download.py` + `sync_service.py`。
- **A4 [x] 回测结果历史存档** → v1.37 `data/backtest_archive.py`（不可变快照 + 滚动淘汰）+ 运行历史子页；schema 带 `kind` 预留 M2/M3（→ 现由 §7-B12 接入）。

### B 类 · 市场回测扩展（**规格已于 2026-09-19 定稿** —— 主案正文已收官，见 `docs/archive/README.md`「一、§7-B1/B2 主案规格」；下面的条目只留**现状与口径**）

> **正文（v6.37 前定稿的 B 类设计与交付记录）已搬 `docs/archive/README.md`「三·补 · 四」**
> （★1.79 · §10-14 第十一次超线处置：RULES 余量只剩 ~1.5k ⇒ **先搬走再写新内容**）。
> **现行只看三处**：① 入口与验收 = 本文快照「断点」行；② 实现级真源 = `docs/plans/done/SWEEP.md`
> （B15 参数研究）；③ 逐文件落点 = `docs/reference/CODEMAP.md`。B 类里**未做完的部分**
> （B13 设置中心等）各自独立成节，**没有**跟着搬。
### B11 · 后台下载（v1.43 已落地；v1.44 加后续性能档）仍现行、必须记住的 5 条口径
1. **任务归属在主窗口**：`ui/download_hub.py` 的 `DownloadHub` 由 `JianMainWindow` 持有
   （`main_win.downloads`，与 `engine` 同级）；**弹窗与页面不得自己持有 `SyncWorker`**。
   旧形态（模态弹窗 + `SyncWorker(parent=弹窗)`）已退役 —— 它同时造成"界面被冻"与"窗口不能关"。
2. **进度真源只有一份**：`job_progress/job_failed/job_finished` 广播，下载条、队列面板、
   M2/M3 页的回执与进度条**都是投影**（只认自己那个 `job_id`）；投影处不得自存任务数据。
3. **任务级串行 K=1、批内并发 K=3（v1.44）**：多个 job 仍串行（与"宁可慢也不封 IP"一致）；
   单个 job 内部由 `SyncWorker` 并发但带**全局节流阀**（聚合请求率不变，§7-B11 后续）。同样的清单不重复入队。
4. **失败不弹窗打断**：后台任务完成/失败只写回执（底部条 + 面板），原因文案单出口
   `sync_service.abort_reason_text` + `failure_hint`（v1.43 把弹窗/数据管理页各写一份的
   "常见原因"收成一处）；退出时队非空 ⇒ 一次确认 + `hub.shutdown()` **分片**等线程真结束
   （★v6.71 / §9-F①：每片刷「正在停止…」+ 转一拍循环；`_closing` 期间 `submit()` 拒收；
   超时则摘 parent + `_ORPHAN_WORKERS` 握住引用 ⇒ 绝不带着在跑的线程去销毁）。
5. **快照秒补只补当天（v1.44）**：`fetch_spot_snapshot` 只能给"当天"一根；`refresh_one` 仅当
   "本地末日 == 上一已定稿交易日"才用 spot 追加（缺口>1日/首次/非 qfq 日线均退回逐只）；
   盘中（未到 15:05）不开；单位归一（换手 ÷100 / 量×100）防 100×（§11.5-87）。

### §7-B12 主案规格 → **已收官（`1.46` / v6.64），全文在 `docs/archive/README.md`「一、§7-B12 主案规格」**
（v1.46 立项 · P1–P8 全落地 · 用户 2026-09-25 拍板）

**仍现行、必须记住的 5 条口径**：
1. **新库独立**：M2/M3 筛选方案走 `data/scan_strategy_store.py`（`scan_strategies.json`），**不许并进** `backtest_strategies.json`（边界干净、留重构空间）；细分行业映射同理独立（`data/industry_store.py`）。
2. **加列守性能铁律**：关更新 → 逐格填 → 一次性测宽 → 开更新；**禁 `ResizeToContents`**，tooltip 只给必要列（v6.42 卡死教训）。
3. **排序是展示层**：四态计数只走 `tally_status` 唯一口径；命中置顶 + 组内按列排、点状态列复位（**不用** `setSortingEnabled`）。
4. **数据三层不许混**：A 层（数据湖就地算，任意基准日都真）／B 层（当日快照，**仅基准日 == 最新定稿日才填**，否则 `—` 并注明"当前值"）／C 层（无源不做）。**绝不拿今日 PE 冒充历史某天**。
5. **kind 差异只许在声明表里**（`ui/widgets/history_kinds.py`：列 / 过滤轴 / 动作集，一行一种 kind，业务里不许再有 `if kind`）；⚠ **M2/M3 既无「载入查看」也无「送行情页」**（统计口径不针对个股，v6.64 用户拍板撤销）。
- **[x] 遗留（v6.65 已还）**：全仓专有字体名已清零（`Consolas`×5 / `Microsoft YaHei`×5 / `Arial`×4，共 14 处 ⇒ `mono_font_css()` / `ui_painter_font()`），并加**源码级断言**扫全 `ui/` 防回归。
- **[x] 不做（2026-11-03 拍板）**：给行情页加**一键「修回历史」**（= 对当前标的 `kline_daily` 走一次全量重拉）—— 现在只能靠体检点名 + 用户自己跑去「🗄 数据管理 → 重新全量下载」；数据污染（如 300803 的假跳空）是一次性事件、自动自愈只覆盖"下次新交易日同步"。

### B13 · ⚙ 设置中心（**主案立项 · `2026-09-26` 用户拍板做**）

> **状态（★1.83 更新）**：**S2-0/-1a/-1b/-2/-4/-5(除迁移)/-7/-8 已交付** ✅；
> **未动工**：S2-3 外观与个性化（需 `ui/theme.py` 令牌化，2–3 轮，**需用户先定范围**）· S2-6 快捷键（目前只读列出）· **S2-5 数据目录迁移：不做（2026-11-03 拍板）**。
> **设计正文（技术骨架 / 验收口径 / 各步细目）已搬 `docs/archive/README.md`「三·补 · 五」**（★1.83 · §10-14 第十二次超线处置：RULES 余量只剩 1,070 ⇒ **先搬走再写新内容**）。
### B14 · 🧹 系统级架构优化 / 垃圾清理 / 文件瘦身（**第一轮已执行 `1.59` · 2026-09-29** · `2026-09-26` 用户提出）
**为什么现在提**：功能在快速累积 ⇒ 已出现"**再导出壳 / 临时兼容层 / 旧对话框与新页面并存**"，
**再不动就会变成"改一处要读三处"**。用户要求**一次性写进纪律**，但**不许因此拖慢主线**。
**触发判据（任一满足即启动；先量后动）**：① §11.7 红榜（>400 行）文件 ≥ **8** 个；
② "再导出/兼容壳"（`# noqa: F401` 转出）≥ **10** 处；③ **有两套编辑面/两个真源**的设置项 ≥ **3** 个（§9-D 类漂移）；
④ 文档与实况漂移 ≥ **5** 处（§11.7 末条）。
**★第一轮执行记录（`1.59` · 2026-09-29）**：实测 ①30≥8 ✅ ②16≥10 ✅ ④≥5 ✅（③1<3 未触发）⇒ 五批全做：
批0 删根目录 `_tmp_real_probe2.py` + 旧 `screenshots/1.23-steps-5-6`；批1 删 `download_settings.py`（4 处冒烟断言迁移，
`SettingsView` 新增 `control_of()` 只读查询）；批2 过渡壳 16→**6**（余 = `data_feed` 门面 ×4 / `sync_service` 防环 /
`review_layout` 预留，**有意保留**）；批3 样式族拆 **`ui/widgets/styles.py`**（356 非空，`custom_widgets` 1072→759，
同名再导出零 noqa）；批4 文档对齐（本节 / §4 / §11.4 / §11.6 / §11.7 / CODEMAP / HISTORY）。
**台账与逐项证据 → `docs/plans/done/CLEANUP.md`**。遗留：红榜 P2 拆法未排期（登记不返工）。
**盘点口径（每轮固定四问）**：谁在用（AST / grep 引用计数）· 有没有**第二个真源** · 是不是**历史兼容层** · 删了谁会红。
**执行顺序（**纯删除、绝不顺手改行为**）**：冻结 → 量（出清单，**人审**）→ 分批删（**每批跑两份冒烟全绿**）→
台账 `docs/plans/done/CLEANUP.md`（删了什么 / 凭什么能删 / 证据）→ 文档回写。**每批只做 1 个主题**（防"大爆炸式改动"）。
**产出**：`docs/plans/done/CLEANUP.md`（第一份大扫除台账）+ §11.7 红线表复核 + `JIAN_CODEMAP` 与实况对齐。
**不做**：不为"好看"重构能跑的模块；不动数据湖格式与已冻结口径；不在同一批混入功能改动。

### B17 · 📊 组合（**一级页面 · 组合层级回测**；★1.84 立项 · 用户 2026-10-25 定为**最高优先级待办**）
**要做什么**：新增**与「市场行情」「市场回测」同级**的一级页面「📊 组合」（左栏第 7 项）；页面按用户截图（富途「组合」）的信息架构做；**组合的成分直接复用行情页「自选股」已写好的组**（不新建第二份名单）。
**为什么**（用户原话）："到时候你说的这个一只票到一批，我希望就是直接对接我圈定的组合，实现组合层级的回测" ⇒ B15「完整版」的"≤20 只小池"**不再手写名单**，改为**选一个组合**。
**规格与分期**：**唯一真源 = `docs/plans/done/PORTFOLIO.md`**（截图逐区块拆解 · 数据模型 · P0–P4 分期 · 验收 · 6 个开放问题）。
**分期摘要**：P0 骨架+自选股对接（1 轮）· P1 净值与持仓表（1 轮）· P2 分布/状态栏（0.5 轮）· P3 组合回测（1 轮）· P4 接 B15 池化（1 轮）。
**红线**：成分来源唯一（自选股组）· 只有日线收盘**不许假装实时** · 不出"推荐/最优组合"字样 · 成本只用全局「回测佣金」（不造第二套费率）· 组合回测沿用诚实边界（幸存者偏差/相关≠因果/只含佣金）。
**口径已拍板（2026-10-26）**：**等权默认 + 可选市值/自定义**（防"大票吃资金"）· **买入持有 + 按月** · **现金支持（默认 0%）** · **成本接全局「回测佣金」**（不新增费率）· **只显示软件内再平衡**（不接券商流水）。
**★1.91 行业口径**：组合页「↻ 同步行业」= **按当前组合成分批量取**（`sync_service.fetch_enrich_map` → `ulist`，100 只/请求 ⇒ 通常 1~3 个请求），**不再是全市场分页**（每批 3 页、按代码升序 ⇒ 300 只的组合要十几轮，§11.5-106）。报告口径 = **本组合 N/M 只**（库内总条数只作附注）；东财没给的票**点名不瞎猜**；**源一个都没回**时必须说"网络/频控/未登录"，不许说成"这几只没行业"；未登录东财先提示并给「去设置登录」出口（匿名档常被整段 RST）。
**★1.90 组合页交互口径（用户 2026-10-28）**：净值区间 = **近 3 月 / 近 1 年 / 今年以来 / 成立以来 / 自组合建立** 五档（都**在区间内重新定基 1.0000**；「成立以来」= 所有成分都有数据的第一天，「自组合建立」= 组合 `created_at`，若创建日早于数据起点则按起点画并在卡头写明）；**调仓记录永久保存**（`changes` 不截断，只有删组合才消失），渲染侧用 `ui/widgets/portfolio_changes.ChangeList`（限高可滚，**不靠删数据解决太长**）。
**♻ 基准口径改版（★1.90 · 用户 2026-10-28 实测拍板）**：下拉**只列指数 / 行业指数** —— 名称取 `data/akshare_feed.INDEX_PRESETS`（唯一真源）；**认不出名字的本地指数不列**（旧版会露出 `899050 / 000688` 裸代码，"严重影响使用体验"）；**个股不再作为基准**（历史存档里的个股/未知基准仍原样显示为「当前 · 不在指数预设内」，不静默替换）。**基准缺的交易日一律不画线、也不当 0 收益**（旧版填 0 ⇒ 假平线 + 超额收益失真）。
**P0 施工清单**：`docs/plans/done/PORTFOLIO.md` §十一（存储 → 页面壳 → 导航 → 自选股导入 → 偏好 → 5 条断言）；**宽度断点表** 见 §十 与本目录 `design/1.84-portfolio/README.md` §2。
**样式样板已出（★1.84）**：`design/1.84-portfolio/index.html`（自包含、可直接打开；本仓规矩"样板 = 验收标准"）⇒ **等用户对样式点头即开 P0**。

### C 类 · 体验升级（有明确规格；**C1 已完成（v5.7）**，其余未动工）
- **[x] C1 Dashboard GitHub 风格日历热力图**（v5.7 已完成）`ui/widgets/calendar_heatmap.py` +
  `ui/views/dashboard.py`：整年 53×7 网格（周一为首行），颜色 = **当日净额**
  （绿盈红亏，5 档分位），灰色 = 无交易/净额为 0；支持年份下拉切换（默认停在最近有数据年）、
  年度摘要（交易日数 / 盈利天数 / 亏损天数 / 年度净额）、悬停 tooltip（日期+净额+笔数）。
  **注意**：复盘页的「月历热力图」是另一个东西（单月 6×7、可点选交易），勿混淆、勿互相替换。

### D 类 · 远期（设计预留，暂不排期）
- **D1 [ ] Python 脚本沙箱（AST 白名单）第二作者模式**：接入点预留在 `core/formula`。
- **D2 [ ] 期货侧回测**：`BacktestEngine` 明确 LONG-only/A股，做空与期货为远期。
- **D3 [x] `kline_min` 高频分时数据湖 zone** —— ✅ **v6.21 落地（§7-B6 STEP 3a/3b）**：
  分区启用 + 按档位分键（`600519@5m`）+ 新浪分钟源（1m/5m/15m/30m/60m，
  实测深度 9/42/124/247/493 个交易日）+ 行情页一级/二级分段控件。
  ⚠ **不接批量预下载**（避免高频轰炸）；分钟只有**真实价一种口径**（实测 adjust 不生效）。
- **D4 [~] 时点成分股（point-in-time，治幸存者偏差）**（v6.43 登记 → **v6.54/§7-E4 闸门结案：数据源实测不可得**）：
  现在 M2/M3 的成分股范围永远是**当前快照** —— 扫历史基准日时用的是"今天的名单"
  ⇒ **幸存者偏差**（后来被调出/退市的弱势股不参与，结果系统性偏乐观）。
  **实测结论（v6.43）**：三个候选接口都**没有入选/剔除日期列**（官网只给当日快照+日期列，
  同花顺只给入选日期无退出日期且当前表只含在册股）⇒ 当前数据源做不出真时点。
  **已做的缓解**：名单带快照日期上界面；基准日早于快照 ⇒ 回执自动提示幸存者偏差（两页）。
  **将来做法（动工前先与用户对齐）**：接中证指数官网的历史调样公告（半年/季度公布调入调出），
  建 `~/.jian_data/constituent_history.json`（指数 → 按生效日排序的调入调出事件流），
  按基准日回放事件流得时点名单；花名册名称的"历史 ST 不可追溯"（D5 同款）一并解决不在本项范围。
  → **已按 §7-E4 过闸门并结案（v6.54 · 2026-09-23）**：
  **① akshare 侧无路** —— 5 个成分股接口（`index_stock_cons_csindex`/`index_stock_cons`/
  `index_stock_cons_sina`/`index_stock_cons_weight_csindex` + 申万两个）**签名里只有 `symbol`，
  没有任何日期参数**；**② 官网侧网络可达但无可用端点** —— `csindex.com.cn` 首页 200，
  但 5 个候选 REST 端点全 404（真实路径要从站点前端 JS 里挖），且历史调样是**公告 PDF/Excel**，
  即便找到也要自建解析器 + 长期维护；**③ 旁证**：现有快照接口的「日期」列 = **快照日**，
  无入选/退出日。
  ⇒ **根治暂不可得**（不是"没设计好"，是**外部数据源不存在**）：**不发版、不写 UI、不造假能力**，
  保留现有两处诚实提示。**复活路径见 §7-E4**（须先用浏览器抓官网真实端点，属"数天 + 长期维护"的投入）。

### §7-E 施工队列 → **已闭环，全文搬 `docs/archive/README.md`「一、§7-E 施工队列」**
> E1(1.37 提交推送)/E2(1.38 代理失败说人话+熔断提前)/E3(1.39 日线落盘列白名单)/E4(⛔ 时点成分股闸门不过·就地结案·零代码)/E5(1.40 下载层日历感知) 全部闭环；其后续性能档见 §7-B11 后续。关联账目 E2→§9.3、E3→§9.1、E4→§7-D4 均已回写。

---

### §7-B1/B2 主案规格 → **已收官，全文在 `docs/archive/README.md`「一、§7-B1/B2 主案规格」**
（v6.31 立项 · v6.37 STEP 4 = M2 页 · v6.38 STEP 5 = M3 页 · v6.39 STEP 6 = 联动收尾 · v6.43 STEP 6.5 = 体验修复轮）

**仍现行、必须记住的 4 条口径**（"当年怎么定/怎么测"去归档查）：
1. **三态铁律**：命中 / 未命中 / **数据不足** —— 数据不足**绝不用 0/False 冒充**，广度必须同时报"有效样本数"。
2. **一个引擎两种视图**：M2 = 某日纵向取列 · M3 = 跨标的按日求和；缓存只有一份
   （`data/scan_store.py` **会话内存**，键**六样**含**粗筛阈值**与**数据版本**，`asof` **不进键**）。
3. **复权单口径**：界面必须明示"本次扫描口径 = 前复权"；`kline_daily_raw` 没备齐前**不许假装支持**不复权。
4. **两页常驻 ≤3 行**、粗筛阈值收进抽屉、**非扫描基准日的数值列必须是 `—`**（绝不拿旧快照冒充当日）。
---
### §7-B10 主案规格 → **已收官（v6.47 / 1.35），全文在 `docs/archive/README.md`「一、§7-B10 主案规格」**
（v6.45 立项 · v6.46 M1 切片 · v6.47 M2/M3 收尾）

**仍现行、必须记住的 3 条口径**：
1. **定稿判据只有一处**：`data/sync_service.py` 的 `DAILY_SETTLE_HHMM`(默认 15:05) + `is_daily_bar_settled`
   （纯函数）；`refresh_one` 落盘前对日线类分区 `_drop_unsettled_tail`（**分钟分区不裁**）
   ⇒ 盘中那根半成品 bar **绝不进日线库**。
2. **"最近交易日"走真日历**：`data/trade_calendar.py`（当日 JSON 缓存 + 失败回退 + 全无则 None）；
   滞后提示 = `trading_days_between` + `format_stale`，**离线不提示数字、不许用 busday 虚报**。
3. **M2/M3 更新入口只有一个**：「⬆ 更新到最新」（= 原「补齐缺失」合并而来）；
   **就绪 ≠ 扫描**（就绪=历史行数够、扫描=基准日当天有行）⇒ `representative_latest` + `coverage_at` 诚实提示。
### B15 · 🧪 参数稳健性研究（**MVP 已落地（SW-0…SW-7 · 2026-10-01）· 待用户手验** · `2026-09-28` 定案）

**一句话**：M1「单股回测」的**延伸** —— 把"我调出来的这组参数到底靠不靠得住"变成一张**可看的统计页**，
而不是再点一次回测看条净值曲线。（**不是**"找最优参数"工具；红线②直接禁掉那个念头。）
**★实现级唯一真源 = `docs/plans/done/SWEEP.md`（v3.1）** —— 三条红线 / 口径表 / 流程 7 步 / 两栏布局与两图落位 /
落点 9+1 文件 / 护栏 19 条 / **施工路径表 §13（SW-0…SW-7）** / **勘误记录 §14** 全在那边；
本条目只留摘要，不重复（★v6.85 瘦身：细节唯一真源收归方案书）。
**摘要**：入口 = `📐 市场回测` 子页签**第 2 位**（用户定，勿改；M2/M3 是子签不是左轨按钮）；
三条红线 = **样本外只看一次** · **无"一键最优"** · **结论条同屏不可折叠**；
口径 5 轴 = OOS 水平 · **Rank IC**（**全网格一个数**、与门槛无关；<0.15 ⇒ 无预测力）· **邻域稳健**（平台 vs 尖峰）·
**PBO**（>0.5 ⇒ 抛硬币，红字警示）· 成本敏感性（Top-N）；排序键 = (邻域均值 ↓, OOS ↓, |Δ| ↑) **不含 IS**；门槛只筛不排（滑块 5~120 默认 30）。
**★v3.1 关键定案（2026-10-01 · 用户授权实现方代拍板，逐条理由 → 方案书 §14）**：扫描**存逐日收益**
（PBO / walk-forward IC 只重排不重跑；S 从焊死的 12 段降级为统计期参数）· CSCV 内指标**只用 A 段重算**
（`sweep_stats` 签名只收收益矩阵，物理上杜绝泄漏）· **策略真源 = `strategy_store`**（整体含条件/风控/成交口径，
**不是** `formula_store`）· fill/risk 随策略保存值并印进结论条 · IS/OOS 两段独立跑 · OOS 诚实计数器 · `sweep_form.py` 预登记。
**分期**：MVP（单标的·2 参数·散点+热力图·IC/PBO·结论条·落盘·左栏折叠·区间预设·门槛滑块）→ 池化（≤20 只）→ 全量。
**★收官态（2026-10-04 复核）**：MVP（SW-0…SW-7）+ 翻新 R0–R7 全部落地并推送（**1.66** = SW + R0–R5 + 真机四修 · **1.67** = R6「ƒ 库」入口 + R7 合并区间）；验收 = `smoke_chart` **990/0** · `smoke_pages_overlay` **990/0**（★1.80 实测：chart **1054/0** · overlay **1139/0** —— 上面两个 990 是当轮记录，别当现状）（干净 clone 复测一致）。**设计稿（唯一目录，勿再新建）**：`design/1.58-param-sweep/`（主方案 `p2-双栏可折叠.html`）；手验清单 = 方案书 §13 表尾；**翻新过程记录原文 → `docs/archive/README.md`「一、§7-B15 翻新 R0–R7」（含逐批表 + 四项拍板 + 过程日志）**；真机四修全文 = 方案书 §15；坑 → §11.5-112…123。

### B16 · ƒ 函数总库（**H0–H7 全部收官 ✅ · `1.60`–`1.63` 已推送** · `2026-09-29` 用户提出）

**一句话**：用户函数散在三处（行情配方库 / M1 策略 / M2·M3 方案）⇒ 收进**一个统一资产库**：`formula_store` 升格本体 +
启动一次性收编（`data/hub_migration.py`）+ 左轨 `ƒ 函数库` A 管理台页 + 页面内统一浮窗；**总库只管资产不管运行**
（图表叠加 / 回测运行 / 扫描执行仍在功能页，红线①）。
**选型定案（2026-09-29 用户三项拍板）**：① 样式 = **A+B 组合**（A 专页落位 📐回测 与 🗄数据管理 之间；M1/M2/M3/行情页
每页只留**一个「ƒ 库」入口**，页面侧旧入口全删 —— H6，含「存在≠看得见」教训：入口必须常驻可见，断言用 `isVisibleTo(win)`）；
② 数据模型 = **真源统一+引用**（页面存 `asset_id` + 内联快照，载入快照优先；"总库有更新版"⇒ 提示 + **默认隐藏**的
「⤒ 用最新版」，默认保留旧版 —— H4，红线②的落地形态）；③ **策略真源 = `strategy_store`**（函数段+条件+风控+成交口径
的整体，不是 formula_store；B15 同款口径）。
**仍现行口径**：浮窗 = `formula_hub_panel` 壳 + `hub_float_list` **统一列表**（本页方案带「📚 方案」徽标恒排最前、
**双击即用** —— H7；「ƒ 函数」「📚 本页方案」两区已并一）；浮窗**页面内悬浮**（宿主 = 打开它的页面，换页随页收起；
位置/上次选中记 `preferences.hub_ui`（offset + asset_id），✕ 关掉不再弹 = 自我纠正）；取口只在主窗口
（`current_formula_draft()` / `current_plan_api()`，页面/子页签一变就 `refresh_plans()` 防静默错配）；
保存/删除唯一实现 = `hub_flow.save_editor_asset`（带 `default_source`）/ `confirm_and_delete_asset`；
行唯一画法 = `build_asset_row`/`build_plain_row`；编辑器**"未动文本 ⇒ 原样回放原分段"**（§11.5-110）；
删除方案必过二次确认。
**落点**：A 页 = `ui/views/formula_hub.py` + `hub_layout/flow/editor/latest` 全家（§11.4 行）；方案书 = `docs/plans/done/HUB.md`；
设计稿 `design/1.60-formula-hub/`；**主案全文（H0–H7 逐批施工、两个真 bug §11.5-108/109、H4/护栏6/H6/H7 定案过程）
→ `docs/archive/README.md`「一、§7-B16」**。

---


## 8. 版本演进备忘（压缩 changelog）

> 📦 **完整 changelog（v1.0 → 现在）已归档 → `docs/history/README.md` §8。**
> 本文件只保留**最近三版**（"我刚做了什么"），更早的按需去归档查。

| 版本 | 一句话（**细节去 §11.6 顶部与 `docs/history/README.md` §8**） |
|---|---|
| **1.90** | 组合页收口：基准只留指数 · 市值权重 · 差额自动进现金 · 编辑页原/新/变化 · 区间 5 档 · 调仓记录控件化且永久保存 |
| **1.89** | 调仓记录逐票增减 · 差额留现金 · 概览按值上色 · 基准挪到区间行 · ⇄ 生成自选股组 |
| **1.88** | 多票对齐改交集 · 切窗口重新定基 1.0000 · 基准卡头下拉 · 卡片样式统一 |

> **1.65 及更早**（`1.65` M2M3视觉统一/范围进配置/结果图不画叠层 · `1.64` 净值买入持有基准 ·
> `1.63` H7 浮窗双击即用 · `1.62` 统一浮窗 · `1.60–1.61` 函数总库立项与方案 ·
> `1.55` 下载设置进设置页 · `1.54` 设置页 · `1.53` 东财取数收口/关窗收线程 …）
> → **`docs/history/README.md` §8 全表**。
>
> ⚠ **v6.70 本表回到"三行一句话"**：原先那三行（1.43 / 1.42 / 1.41）是 200–900 字长文，
> 与 §9-A「备注 ≤40 字」是同一条纪律的另一面 —— **细节属于归档，不属于这里**。
> 三行原文**已搬** `docs/history/README.md` 本节末尾「§8 补遗」（数字冻结，**内容那边更详细**）。
>
> 版本号纪律见 **§9-A**（唯一出处：commit 首词 + `settings.APP_VERSION` + `version.json`）。


## 9. 审计发现：文档 ↔ 代码不一致 / 技术债（本次 v5.0 核对产出）

- **A. ✅ 已修（v5.7）版本号滞后；🔁 编号体系于 v6.16 改版（用户拍板）**：
  `config/settings.py` 的 `APP_VERSION` 与 `version.json` 一度统一为 `1.4.0` / `1.4.1`
  —— 那是"回测总集"语义编号，与 git 提交里的 `1.07 … 1.20` **长期并行、互不同步**，**已废弃**。
  【★ v6.16 新纪律（2026-09-15 用户拍板）】**版本号统一跟随 git**：
  · 取值 = **最近一次 push 的 commit message 首词**（历史形如 `1.07`、`1.19`、`1.20`）；
  · **每次 push 递增 0.01**（1.21 → 1.22 → 1.23 …）：不跳号、不改三段式、不引入第四套编号；
  · ★ 2026-09-20 整合记录：未推送的 1.28–1.32 五批按用户要求重写为 **1.31（扫描模块代码）+ 1.32（文档与版本）**，
    1.28 / 1.29 / 1.30 三个号被消化（远端自 1.27 直达 1.31）；原五提交存于分支 `backup/1.28-1.32`；
  · ⚠ **逐版对应关系不在这里重复**（旧版把 1.23 以前的清单抄在此处，已滞后两次 ⇒ "唯一出处"失真）→
    去 `docs/history/README.md` §8 全表查；**当前值只看文件头「状态快照」**（每次开工刷新）；
  · 更早的 `1.4.x` 三段式编号体系**已废弃**（§9-A 首段）；
  · **三处必须同批同步**：① git commit message 首词；② `config/settings.py:APP_VERSION`；
    ③ 仓库根 `version.json`（它的 `version` 字段就是给老版本比对用的**远端清单**）；
  · 不同步的后果（`core/updater.py` 每次启动比对）：远端比本地新 ⇒ 老用户收到**误报**；比本地旧 ⇒
    新版本**永远不提示**；
  · ⚠ `version.json` 的 `url` 是"点『是』就打开"的页面（现状 = 项目 Releases 列表页：用户 2026-09-15
    决定**暂不制作 Release**，先占位；正式发版时换**具体版本的下载直链**）。
  · ★ **提交备注必须短（2026-09-26 用户拍板 · 照 1.12–1.33 的写法）**：首词 = 版本号，其后 **2–4 个短
    词组**（每词 2–8 字，如 `1.26 复盘页版式收口 页面拆分 解析层拆分`），
    **总长 ≤ 40 字**；**不写长句、不用标点、不写「含 §11.5-xx」「文档回写」「版本号三处同步」这类套话**
    **为什么**：备注是给人**扫一眼**的，"写得越细越好"是**错的** —— 文档负责细节、备注只留骨架。
    **机器护栏** = `smoke_pages_overlay` 末段读 HEAD 的 `%s`。坑 = **§11.5-97**。
- **B. zone 命名口径漂移**：历史规格曾规划 `market_index` / `scan_cache` 两 zone；
  实际 `market_db.py` zones 为 `index_daily`/`sentiment`/`hot_topic` 等（v1.43 现测 **9 个**，见 §5.1），且无 `scan_cache`。
  **以代码为准**，新增需求按现有 zone 命名体系扩展并回写本文档。
- **C. §4 文档树过时**：早前目录树缺 `sync_roster.py`、`core/formula/` 实际为 5 个 py；
  本文档 §4 已重绘为磁盘一致版。⚠ **v1.43 现测再纠一条**：根目录 `screenshots/` 又被建出来了
  （`1.23-steps5-6/` 下 7 张人眼核验截图），而本行曾写"v6.14 已删除"—— 它被 `.gitignore` 忽略
  （未进仓库），但按 §10-13"空目录即垃圾 / 正式截图目录永远是 `~/.jian_data/screenshots`"，
  要么删要么登记；**本次只如实记录，不代删用户文件**。
- **D. ~~`preferences.json` 目前唯一键为 `time_precision`~~（v1.43 纠偏：已长到 7 个键）**：
  `time_precision` + 各页"记住上次"的界面态 `backtest_ui` / `desk_ui` / `review_ui` / `scan_ui` /
  `breadth_ui` + 存档开关 `backtest_archive`。偏好系统骨架未变：**新增偏好直接 `DEFAULTS` 加 key**；
  ⚠ 但新加"自动落盘"类键必须同步冒烟脚本的偏好隔离（§11.5-70，否则跑一次测试就写脏用户库）。
- **E. 无显式代码债务**：全仓库扫描无 `TODO/FIXME/NotImplementedError`；所有"占位"
  均为 ComingSoon 页面或规格预留在注释/文档。（v5.5 复扫确认仍成立，唯一命中是
  `core/indicators.py` 注释里的 "add_xxx" 占位示例，非真实债务。）
- **F. v1.43 收口后留下的三笔 → ★v6.71 全部已还（用户指定本轮只做这三件 + §4 拆件）**：
  ① [x] **退出等待无反馈**（v6.71 已修）：`DownloadHub.shutdown()` 不再一次 `wait(15000)` 闷死主线程，
     改为**分片等待 + `on_tick`**（每片刷「正在停止…已等 N 秒」+ 转一拍事件循环）；
     `hub._closing` 一并置位 ⇒ 转循环期间 `submit()` 直接拒收（否则刚排空的队列会被一次误点重填）；
     `closeEvent` 加 `_exiting` 重入闸门（旧形态"物理上不可能重入"，现在会）。
     **超时按用户拍板走静默兜底**：摘 parent + 模块级 `_ORPHAN_WORKERS` 握住引用 + 一条 warning 日志
     ⇒ 把"必崩"降为"一条日志"（**不做**"继续等 / 强制退出"二选一的打扰式对话框）。
  ② [x] **中断后没有一键"继续未完成"**（v6.71 已修）：`SyncWorker` 两条取数路径（串行 + 并发池）
     都记 `stats["symbols_attempted"]` ⇒ `DownloadJob.unprocessed()` 能算出"真没碰过"的那批；
     `DownloadHub.continue_unfinished()` 沿用旧任务的 `zone`/`min_date`/`force_full`/`policy` 重投，
     队列面板在被中断那一行给「继续 N 只」。**口径铁律**：绝不允许改成"按 `done` 计数切前缀"
     （并发下完成顺序无关 + "已最新跳过"也计入 done ⇒ 同时漏抓与重抓）；有源码级护栏钉住。
  ③ [x] **`FLAT_QSS` 归属漂移**（v6.71 阶段一已还：只统一结构、**观感零变化**）：定义上收到
     `custom_widgets.flat_qss()` 生成器 + 四个命名变体（`FLAT_QSS` / `_WIDE` / `_SMALL` / `_DANGER`）
     与正名的 `OUTLINE_QSS`；`backtest_panes` 只 import 不再定义，5 处外部 import 改指唯一出口，
     4 处私有副本全部清零；护栏在 `smoke_pages_overlay`（私有定义 / 借道 import / 逐项观感值）。
     ⚠ **当年写"4 处配色已漂移"不准，本轮实测纠偏**：只有 `function_segments` 是**配色**不同
     （灰 `#8A94A6` 悬停转红 = 危险动作语言），`data_manager` 差的是**几何**（padding/圆角），
     而 `backtest_history_ui` 那份**有底有框**、压根不是 flat 家族（只是当年同名）⇒ 属"同名不同物"。
     ⏸ **阶段二（待拍板，均属视觉变更）**：灰字要不要统一成蓝；运行历史页自族的 `_PRIMARY_QSS` /
     `_DANGER_QSS` 要不要与 `backtest_panes` 的 `SEND_QSS`/`ACTION_QSS` 对齐成一套实体按钮。

### 9.1 数据湖列结构不一致 + 源透传列属"隐性依赖" ✅ **已收口（★1.78 · 2026-10-16）**

**事实（细节已搬 `docs/archive/README.md`「三·补 · 三」，主文件只留结论）**：日线 368 只实测列覆盖不齐（`amount` 362 · `turnover`/`outstanding_share` 各 362），还混入过期货列与东财中文列；根因 = `_normalize_ohlcv` 早先**只 rename 不裁列**（v1.39 已补落盘白名单）。**结论见下方「风险与纪律」+ ★1.78 收口**。

**风险与纪律**：
1. **禁止假设 schema 统一**：读数一律**按"列是否存在"裁剪**；缺列 ⇒ 走**三态「数据不足」**。
2. **`turnover` / `outstanding_share` 是"隐性依赖"**（不在 `OHLCV_COLUMNS` 常量里）⇒
   M2/M3 既然要用，就**必须先把它们显式登记为「受支持列」**，并加冒烟断言钉住"列存在"；
   否则将来任何一次列裁剪都会让**换手率过滤静默失效**（"静默"是本项目最忌讳的一类事故）。
3. **兜底源（东财）没有这两列** ⇒ 该股换手率 / 流通市值**一律记「数据不足」**（**绝不当 0**，否则会误杀一片）。
4. **~~可修的小债（择机）~~ ✅ v1.39/§7-E3 已修**：日线补上**落盘列白名单**（对齐分钟线做法）——
   白名单 = `data/akshare_feed.py: DAILY_KEEP_COLUMNS`（OHLCV + `symbol`/`amount`/`turnover`/`outstanding_share`），
   `_normalize_ohlcv` 末尾按 **apply-if-present** 裁列。
   **v1.39 实测（只读 footer，420 个日线文件）**：杂列只剩
   `持仓量`/`动态结算价`（期货，5 文件）+ 东财中文六列（1 文件）—— **全仓 0 引用 ⇒ 已可安全裁掉**；
   `kline_daily_raw` 1 文件、`index_daily` 29 文件（**无 `amount`**）、`kline_min` 3 文件（**只有 6 列、无 `symbol`**）
   ⇒ 这三处正是"**必须 apply-if-present**"的实证（require 就会砍坏）。
   ⚠ **存量 parquet 不动**（数据主权）：白名单只对新落盘生效；想瘦身用「重新全量下载」。
   ⚠ **本项收益不是省空间**（6 个文件而已）：是**消除"隐性依赖"**——从此"湖里的列集合"由**一处**说了算，
   下游要什么列就在白名单里登记（有 `smoke_chart` 的**交叉一致性断言**钉住）。
   仍**不做**：不给东财把 `成交额→amount` / `换手率→turnover` 做映射（单位分别是百分数/小数，
   直接映射会造成 100× 口径混入 —— §9-V）⇒ **登记为后续项**。

**★1.78 收口（列合约 · 用户 2026-10-16 授权我拍板）**：新增 **`data/lake_schema.py`** —— 每个分区的列分三类：`required`（缺 ⇒ 该标的三态**「数据不足」**）/ `optional`（缺 ⇒ 用它的那一项记**「数据不足」**，**绝不当 0**）/ `forbidden`（永不进湖）；另有 `KNOWN_UNSUPPORTED` 把期货列与东财中文列**登记为"明确不认"**（不映射 ⇒ 避开 100× 事故）。下游唯一入口 = `split_columns()`。**两条断言钉住**：① `required ∪ optional == akshare_feed.DAILY_KEEP_COLUMNS`（声明与落盘白名单**交叉一致**）；② `turnover`/`outstanding_share` **显式在 optional 里**（"隐性依赖"从此有名字、有断言）。
★1.78 收口见下方"收口"段：列合约 `data/lake_schema.py` + 交叉一致断言。

### 9.2 宽表 `shift` / `REF` / `CROSS` 的"跨空洞"语义分歧 ✅ **已定口径 (a)（★1.78 · 用户授权我拍板）**

**事实（细节已搬 `docs/archive/README.md`「三·补 · 三」）**：引擎逐只 vs 宽表向量化在**按标的自身日期集合**取行时 **0 差异**；只有按**全局日历** `shift(1)` 时才会跨过空洞（实测 000021 31 个空洞日 ⇒ 0.1% 边界不符）；"按位置截断"比对会产生 86–168 处**假差异**⇒ **先定对齐，再谈一致性**。

**纪律**：向量化档（STEP 7）**必须先择一，不许默默不同**：
- **(a) "按列跳 NaN" 做 shift** —— 与 M1"逐标的自身序列"口径一致；成本 ≈0.5–2 s/全市场（可接受）；或
- **(b) 显式声明"扫描以全局交易日历对齐"** 并在界面与文档登记该口径差异。

**★1.78 拍板 = (a)「按标的自身的交易日集合」**（依据"软件显示方式 + 用户体验"，三条理由）：
① **与显示一致**：K 线 / 多行小图的 x 轴是**日期**、缺数据的日子**图上就是空的**（现有铁律"缺失段留空
不插值"）；若公式按全局日历对齐，会出现"**图上明明有 K 线却算不出指标**"的断裂（REF/MA 变 NaN）；
② **与 M1 一致**：同一段公式在 M1 单股回测与 M2/M3 必须得**同一个结论**，否则用户会以为两个功能打架；
③ **与直觉/通达信一致**：`REF(C,1)` = 上一根**有数据的** K 线，而不是"日历前一天"。
**实现落点**：引擎现状**已是该语义**（`REF` = 在**该标的自己的 df** 上 `shift(n)`）⇒ 本轮不改编排，
只把它**写成契约 + 钉住**：`core/formula/runtime.GAP_SEMANTICS = 'per_symbol'` + 冒烟用
**"挖了一个空洞的合成序列"**证明（`REF(C,1)` 得 12.0 而非 NaN；`MA(C,2)` = (12+14)/2 = 13）。
⚠ **护栏**：将来做**宽表向量化档（STEP 7）绝不允许**对宽表直接 `shift(1)`（会跨过该标的的空洞，
实测 0.1% 边界不符）—— 必须 `groupby(symbol)` 或先按 symbol 分组再 shift。

**默认路线**：**只交付「引擎逐只」**（口径天然与 M1 一致、实现最简单），向量化留作可选性能档。

### 9.3 系统代理环境下行情拉取「批量全灭」（v6.42 诊断 · **v1.38/§7-E2 已修 ✅**）
> **全文已搬 `docs/archive/README.md`「二、v6.42 §9.3 诊断」**（v6.59 按 §10-14 硬指标搬走，编号不变）。
**仍现行、必须记住的两条**：
1. 凡「**批量同错 + `ProxyError` / `Unable to connect to proxy` 字样**」⇒ 先查本机代理（`requests.utils.getproxies()` + 代理进程状态），**别怀疑行情源、别加重试**；
2. 「补齐 / 更新」最容易撞上它（连续几十上百个请求、时间窗长）⇒ 已由 `ThrottlePolicy.proxy_circuit_breaker=3` 提前停手 + 三出口人话文案兜住（§7-E2）。

### 9.H 历史台账（**已归档 → `docs/archive/README.md`**）

> 下面这些按版本分节的审计发现**均已完结**（绝大多数标注"✅ 已修（vX.Y）"），
> 原文与编号**原样保留**在归档文件里；本文件只留 A–E（口径/纪律）与这条索引。
>
> ⚠ **其中仍有现行约束力的三条，必须记住**：
> 1. **§9-V 数据源护栏**：非正价 / 缺价行**丢弃并出声**；**降级到兜底源必须在出口统一量纲**
>    （东财=手、新浪=股，混用会让量能副图出现 100× 台阶）。可执行断言在 `smoke_chart`（见 §11.7）。
> 2. **§9-M 同步两大铁则**：`fresh_within_days=0`（末日==今天才算最新）+ **空增量 = 已最新不是失败**
>    —— 已固化进 **§11.5-8**。
> 3. **§9-O3 教训**：改常量前先看**代码本体**，再从代码反向修文档（`docstring` 会撒谎）。

- v5.5 全仓通读新增发现（F…L + U 版式 + V 数据源）
- v5.9 独立复查产出（M-1…M-4）· v5.10 UX 加固产出（N-1…N-5）· v5.12 全仓通读核对产出（O 系列）
- v6.5 事故记录（存量函数回归）· v6.7 用户实测反馈产出 · v6.8 全 App 坐标轴缺陷 · v6.9 第三次复查
- v6.14 全仓文件归置复查 · v6.24 施工产出（R7/R8 两处真实缺陷 + 三处新坑）
- v6.42 §9.3 系统代理「批量全灭」诊断（本文件只留三条判据，**全文在归档「二」**）
- §11.6 的 **v6.49–v6.58 刷新块 → 归档「三」**（v6.59 按 §10-14 搬走；§11.6 只留当前一块）

## 10. AI 协作最高指令（不可妥协）

1. **Michael Pokorny UI 准则**：任何新增图表元素必须"抗锯齿、去描边、单色高对比"。
2. **防阻塞底线**：涉及 Parquet 读取或网络拉取，一律封装 QThread 异步，UI 丝滑优先。
3. **架构纪律**：新功能先想落点——`core`(纯计算) / `data`(获取存储) / `ui`(展示)；
   **绝不在 ui 写 SQL 或爬虫**，UI 一律经 `DataEngine`/`StrategyStore` 等门面取数。
4. **幂等与诚实**：DB 插入保持 `INSERT OR IGNORE`；任何"看起来能填其实源里没有"的数据
   宁可显示 `—`/降级，**绝不虚构**（时间、价格、持仓一律适用）。
5. **全量输出兜底**：修改核心文件尽量给全量代码或明确插入锚点，防小白复制缩进灾难。
6. **隐私铁律**：用户私有公式/示例不得写入仓库、示例与占位；`.gitignore` 已忽略私密函数文件。
7. 完成一项功能后，**回写本文档 §6/§7** 的状态，保持记忆与磁盘一致。
8. **每次会话结束前**，把本次改动摘要追加进 §8 版本表 + §9 债务表（若有新发现），
   让下一次的"我"打开这份文档就能接上，不需要重新通读 6400 行代码。
9. **【控件一致性铁律 · v5.6 新增】同一类控件必须同一张脸，且点击热区必须 == 视觉区域**：
   - **复用优先**：数值输入一律用 `ui/widgets/custom_widgets.py` 的
     `NoWheelSpinBox` / `NoWheelDoubleSpinBox` / `NoWheelComboBox` / `NoWheelDateEdit`，
     样式一律引用该文件导出的常量（当前 `SPINBOX_QSS` = 空串 = 原生渲染）。
   - **禁止半截 QSS**（本条由真实 Bug 倒逼产生，务必牢记）：
     `QSpinBox` / `QDoubleSpinBox` / `QComboBox` / `QDateEdit` 都是 Qt **复合控件**。
     只给控件本体写 QSS（例 `QDoubleSpinBox { padding…; border-radius… }`）而**不写全
     子控件**（`::up-button` / `::down-button` / `::up-arrow` / `::down-arrow` /
     `::drop-down` / `::down-arrow` …），Qt 会用默认度量重绘子控件，必然导致
     **图标样式漂移** 与 **热区与视觉错位**（历史 Bug：风控行上箭头只有右半边能点，
     长期未解）。
     → 要美化就写**完整**的 QSS，且必须收敛到 `ui/widgets/styles.py` 统一导出
     （★1.59 拆出；`custom_widgets` 同名再导出兼容），由所有调用方共用，
     **绝不在业务页面就地 `setStyleSheet`**。
   - **尺寸要给足**：窄控件会挤压箭头/下拉按钮，同样造成热区异常；
     数值控件最小宽度不得小于 72px。
   - **新增任何输入控件后自检**：① 与同类控件图标是否一致？② 上下/下拉按钮整块是否
     都能点？③ 是否复用了统一常量而非就地写样式？④ **下拉/日历控件是否还看得见箭头？**
     （v6.9 实测：`QComboBox/QDateEdit/QDateTimeEdit` 一旦写了 `::drop-down` 而没写
     `::down-arrow`，Qt 走样式化绘制路径后**箭头完全不会被画出来** —— 必须**成对**写，
     或干脆只写本体。生成器 `custom_widgets.combo_qss()/date_edit_qss()` 已强制成对。）
10. **【按钮层级 + 文案铁律 · v5.10 新增】**：
   - **危险动作物理隔离**：会造成大范围/不可逆损失的操作（清空、批量删除）不能与
     日常高频按钮同排。低危=正常按钮；中危=同排但红色+二次确认；**高危=另找角落 + 低调呈现
     + 键入确认词**（如清空分区要求输入「清空」）。做得越费事，误操作率越低。
   - **面向用户说人话**：绝不在界面上甩内部术语（"增量更新 / 强制全量重拉 / 断点续传 /
     前复权 / 熔断"都不许直接当按钮名）。规则：动作动词 + 用户能猜到的对象（「更新到最新」
     「重新全量下载」），细节差异放 tooltip / 次要文案。
   - **【v6.17 追加 · 由用户实测反馈倒逼】术语不许当"唯一解释"，且必须有看得见的教学入口**：
     用户原话（针对第一版的"触发式条件单 / 触发跳数"）：**"用户完完全全都不知道……要么改文字表述，
     要么就要给用户一定的教育和指引才行"**。三条硬要求：
     ① **主说明用人话 + 具体数字**（把"1 跳"写成"0.01 元"、把"当根"写成"当天"、
       把"信号作废"写成"不买也不卖"）；
     ② **术语只允许出现在 tooltip / 教学弹窗里当"补充"**，**绝不能**是界面上唯一的说明；
     ③ **关键概念必须有"看得见的入口"**：行内常显说明（随选择实时变化）+ 问句式示例弹窗。
        ⚠ 只给 tooltip = 没有解释 —— 用户不会主动去悬停。
     参考实现：`core.backtest.fill_mode_oneliner` + `ui/dialogs/fill_model_help.py`（v6.17）。
     **自检动作**：新增任何"用户要填/要选"的参数，先问一句"用户看到这行字，知道自己该填什么吗"；
     答不上来 → 补行内说明 + 示例入口，**而不是加一行 tooltip 了事**。
   - **报错要"分类安抚"而非"统一吓唬"**：失败提示必须区分"网络/限流"与"数据本身没有
     （退市、停牌、代码错）"，后者明确告诉用户这不是他的错、且本地历史仍可用（§9-N5）。
11. **【统一绘图窗口 · v6.0 B3】凡"公式驱动的叠层"只能走一条底层管线**：
   引擎侧 = `core/formula/draw.py`（语句分类 + DrawSpec/DrawData IR + COLOR_TABLE），
   渲染侧 = `ui/widgets/draw_overlay.py`（唯一 `OverlayPainter`）。
   **任何页面（回测 K线、市场行情、未来新图）展示 STICKLINE/DRAWICON/公式线/状态柱，
   都禁止自己写绘图逻辑**；想改样式/语义 = 改引擎 IR 或 OverlayPainter 一处，
   杜绝"每个图表一对一地改"。底层契约见 `docs/archive/README.md`「一、§7-B3 主案规格」。
12. **【图表架构四层 + 两条管线 · v6.1 新增 · 总纲见 `docs/archive/README.md`「一、§7-B3」】**
   - **四层唯一落点**：① 引擎 IR = `core/formula/draw.py`；② 图表宿主 =
     `ui/widgets/chart_pane.py` / `chart_host.py`；③ 渲染器 = `ui/widgets/draw_overlay.py`；
     ④ 用户标注 = `data/annotations.py` + `ui/widgets/annotation_layer.py`。
     **新增任何图表能力，先归位到这四层之一，绝不新起一条并行管线。**
   - **两条管线不得混用**：**公式叠层（A）**随数据/参数**重算且不持久**；
     **用户标注（B）**持久化到 `(标的, 周期)` 且必须能**逐个独立删除**。
     二者只共用图表宿主这块舞台；禁止同一数据结构、禁止同一生命周期。
   - **渲染器入参是 `ChartPane` 不是 `PlotItem`**（P0 铁律）：防止"单图写死"——一旦写死，
     副图 / 行情页 / 复盘回放三处都要返工。
   - **内置指标（`core/indicators.py`）与用户公式在渲染层同一套"图层协议"**：
     都产出 `Series`/`DrawData` 交给同一 pane，禁止为"用户函数"单开特例分支。
   - **存储留退路**：标注先 JSON（原子写），但 `data/annotations.py` 对外 API 按
     `(symbol, period, id)` 抽象，将来迁 DB **只换实现、不动调用方**。
   - **P8 之前不得在旧页面继续堆功能**：新能力一律新建组件文件（§9-L 体积债）。
13. **【文件归置规范 · v6.14 新增】新文件先问"它是谁"，按角色入位 —— 根目录只留"门面"**：
   - **根目录白名单（只允许这 5 个文件 + 5 个层目录 + 5 个角色目录）**：
     `main.py`（唯一入口）、`requirements.txt`、`version.json`（发布物，直链指向此处 **禁止移动**）、
     `docs/RULES.md`（唯一权威记忆，**故意**放根：第一眼要看见）、`.gitignore`；
     层目录 `config/ models/ core/ data/ ui/`；角色目录 `scripts/ tests/ samples/ docs/ design/`
     （`design/` = HTML 交互样板，"先方案后动手"的方案件；**v1.43 正式登记** —— 它早就存在且被
     §7-B6/B8/B11 多处引用，却没进白名单 = 一次归置漏登）。**其它任何文件出现在根目录 = 归置错误。**
   - **三个角色目录的判据**（这是最容易搞混的一步，按"谁去调用它"分，不按它像什么分）：
     | 目录 | 判据 | 例子 |
     |---|---|---|
     | `scripts/` | **只给人手动敲命令**、不进 app 的 import 图 | `sync_roster.py`（花名册同步） |
     | `tests/` | 人工运行的**验收/冒烟**脚本 | `smoke_chart.py`、`smoke_pages_overlay.py` |
     | `samples/` | **是数据不是代码**、且属用户私有/隐私 | 实例函数 `.txt`、实例交割单 `.xlsx` |
    | `docs/` | **给"未来的我"读的文档归档**（非代码、非用户数据；app 不 import） | `docs/history/README.md` 时间线 / `docs/playbook/INDEX.md` 踩坑手册 / `docs/archive/README.md` 已完成主案与旧审计 / **`docs/reference/CODEMAP.md` 逐文件代码地图**（v6.50 增） |
   - **能被 app import 的，一律进四层**（`core` 纯计算 / `data` 获取存储 / `ui` 展示 /
     `config`+`models` 契约与设置），**不许**新起平级目录来放"某一类功能"（那会架空 §10-12 四层）。
   - **子目录脚本必须靠 `__file__` 反推仓库根**：
     `ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))`。
     历史事故预防：脚本从根目录挪进 `scripts/`/`tests/` 后，`sys.path[0]` 会从"仓库根"变成
     "该子目录"，于是 `from data.xxx import ...` 当场 ImportError —— **移动脚本必须同时改引导**。
   - **隐私铁律的落地方式（§10-6）**：私有样例统一收进 `samples/`，`.gitignore` 里
     `samples/*` + `!samples/README.md` 整目录忽略、只放行说明 —— 比"逐个文件名模式"可靠
     （后者漏一个模式就泄露）。**纵深防御**：`实例*` 等文件名模式保留不删。
   - **新增/移动文件后必须同批完成的三件事**：① 更新本节 §4 目录地图与行数；
     ② 若是可运行脚本，**在仓库根实测跑一遍**（`py tests/xxx.py`）；
     ③ 全文搜索旧路径引用（含**用户可见文案**，如"请先运行 `scripts/sync_roster.py`"、
     docstring、`.gitignore`）。
   - **临时产物不留仓**：会话期的一次性探针脚本、重定向输出（`_tmp_*.py` / `_a.txt`）
     用完**立即删除**；`.gitignore` 有 `_tmp_*` 兜底，但兜底不等于可以留。
   - **删文件要同一批 `git rm`**（例：P8 删 `ui/views/market.py` 后，别让它在 git 里长期挂着
     "已删除未提交"）；**空目录即垃圾**（例：v6.14 删掉根目录空壳 `screenshots/`，
     正式截图目录在 `~/.jian_data/screenshots`）。
   - 登记待办（**暂缓**，勿顺手做）：`ui/widgets/` 现有 17 个文件平铺（图表件 7 / 控件 3 /
    业务展示 4 / 公式 1），可再分 `ui/widgets/chart/` 子包 —— 但有 **51 处 import 点**、
    且会牵动 §7-B3 四层表的路径锚点，属"收益中/成本中"，**留待单独一轮**。

14. **【文档分层与防漂移 · v6.32 新增】`docs/RULES.md` 必须能被"一次读完"**：
   - **硬指标**：本文件 **< 100,000 字符**（≈ 单次读取上限）。**超过就是结构错误**：先搬走，再写新内容。
     （背景：v6.32 前它是 297k 字符 ⇒ 物理上读不完 ⇒ 只能检索 ⇒ **遗漏 + 误信旧数字**，已真实造成
     一次版本号事故。检索不是问题，"**现状与历史混在一起 + 同一数字十几处重复**"才是问题。
     ⚠ **v6.50 又超了一次**：`v6.32` 拆到 114k 后**没人再量**，一路长到 **118k** ⇒ 本轮按本条纪律搬走
     **45k**（逐文件地图 → `docs/reference/CODEMAP.md`、§7-B1/B2 + §7-B10 主案与 §11.6 历史块 → `docs/archive/README.md`）
     回到 **≈73k**；并新增 §11.7 末条「收工量字符数」把这条纪律变成**动作**，而不是愿望。
    ⚠ **v6.59 第三次超（实测 102.8k）**：v6.50 之后又长时间没人量 ⇒ 本轮再搬 **§9.3 诊断全文 +
    §11.6 的 v6.49–v6.58 刷新块**（约 4.5k，→ `docs/archive/README.md`「二」「三」），回到 **≈98.8k**。
    ⚠ **v1.46 第四次超（实测 102.4k）**：§7-B12 立项后又顶破 ⇒ 搬 **§7-E 施工队列全文 + §7-A 半成品闭环详情**
    （约 10.6k，→ `docs/archive/README.md`「一」），回到 **≈91.8k**。
    ⚠ **v6.64 第五次超（实测 101.4k）**：§7-B12 收官后又一次顶破 ⇒ 按同一条纪律把 **§7-B12 主案正文**
    （约 4k，→ `docs/archive/README.md`「一、§7-B12」）搬走、只留"仍现行 5 条口径"，回到 **≈99.5k**。
    ⚠ **v6.70 第六次超（实测 99.8k，但工具口径 101.3k ⇒ 已直接拒读）**：§7-B12 以后又逐版长肉 ⇒
    搬 **§11.4 全表**（15k，→ `docs/reference/CODEMAP.md`「我要改 X」）+ **§11.5-71…100 条目本体**（15k，→
    `docs/playbook/INDEX.md`「71 起」）+ **§8 陈旧三版长行**（5k，→ `docs/history/README.md`「§8 补遗」），
    主文件只留一句话版 / 一行索引 ⇒ 回到 **≈71.9k**（留出长肉空间）。
   ⚠ **v1.73 第八次超（实测 99.2k）**：B15/B16 之后又逐版长肉 ⇒ 按同一条纪律搬
   **§11.5-1…56 条目本体（50 条 / 2.4k）→ `docs/archive/README.md`「三·补 · §11.5 早期条目（v1.73 搬入）」**
   + **§11.6 旧更新块指针 17 块（3.7k）→ ARCHIVE「三·补 · §11.6 历史刷新块（v1.73 搬入）」**，
   主文件只留一行区间指针 ⇒ 回到 **≈93.4k**（重新拉开 ~6.6k 余量）。
   **本次判据升级（比数字更重要）**：搬之前先**读一遍要搬的内容** —— 原计划搬 §11.7 的两块"大清单"，
   读后才发现那是**活护栏**（"改了 X 就要跑 Y"），搬走等于拆安全网 ⇒ 改成搬"纯索引 / 历史指针"。
   **结论：能搬的判据不是"哪块最大"，而是"搬走后还有没有人需要在位读它"。**
    **教训升级**："< 100,000 字符"的真正判据是**能不能一次读完**，不是字数有没有踩线 —— 99.8k 就已经读不进了。
    **教训：每次收工留言都要顺手量一遍，别等破线才补救。**
    **结论：这条硬指标必须每次收工真的量一遍（§11.7 末条），"记得量"不算动作。**）
   - **本文件只放"现在是什么 / 必须遵守什么 / 下一步做什么"**；**时间线、旧审计、已完成主案、
     踩坑全量清单、**逐文件代码地图**一律放 `docs/`（`docs/history/README.md` / `docs/archive/README.md` / `docs/playbook/INDEX.md` / **`docs/reference/CODEMAP.md`**），
     **编号保持不变**（`§11.5-25`、`§7-B6` 这些引用照旧成立，只是全文在归档文件里）。
   - **同一事实只存一处**：**版本号 → 只在 §9-A**；**断言数 → 只在 §11.7**；**行数 → 只在 §4 红榜**。
     别处一律写「见 §X」，**不再复制数字** —— 这条治的是本项目最大的漂移源。
   - **历史行数字冻结**：`docs/` 里的旧行**永不回改**；本文件现状行必须带「当前」或日期。
   - **每次收工必做两件**：① 更新顶部「**当前状态快照**」的**断点**一行；
     ② 新的版本叙事/本批摘要写进 `docs/`（**只追加，不改旧行**）。

- **10-14 版式分层纪律（1.22 立 · 用户实测反馈驱动）**：页面的纵向空间按
  **「使用频率 × 视线停留时长」** 分配 —— 禁止"所有区块同一优先级平铺"
  （用户原话："函数段、条件段、大盘段占据了大量篇幅……加了什么功能都会压缩下方回测数据的体积"）。
  五层定义：
  - **L0 主角**（高频 · 长停留：结果 / 图表 / KPI）= 常驻并**吃满剩余高度**，**永不折叠**；
  - **L1 操作轴**（高频 · 短停留：标的 / 策略 / 区间 / 运行）= 常驻**一行**；
  - **L2 状态 + 入口**（低频但需随时确认：函数段数 / 条件组数 / 门控 / 风控 / 成交口径）
    = **一行 chips 摘要**（显示当前值 + 点击展开编辑）；
  - **L3 编辑区**（低频 · 配置时才看）= **右侧遮罩抽屉**（一次只显示一张卡片 + 抽屉内页签切换），
    **覆盖层、不进页面布局** ⇒ 打开配置时 L0 结果区的高度**一个像素都不变**；
    抽屉几何自己在 `resizeEvent` 里算（宽 = min(560, 页面宽 × 0.42)，高 = 整页高，§11.5-26）。
    ⚠ **禁止用"就地展开（手风琴）"替代抽屉**：用户 2026-09-16 实测拍板 ——
    "就地展开虽然直观但**不美观**"（把结果区挤矮 + 卡片撑满整页，视觉很散）。
  - **L4 附属**（K线开关 / 导出 / 教学入口）= 贴在 L0 头部的工具条。
  **硬约束**：给页面加任何新配置项，**默认落在 L2/L3**（摘要条 chip + 抽屉内一张卡片），
  **不许**在结果区上方新起常驻行；常驻的"皮"总量不得超过「工具栏 + 摘要条 + 区间行」三行。
  **依据与样板**：`design/1.22-backtest-ui/index.html`（四套交互模型对照 + 分层表 + 取舍分析，
  **已入库作为长期设计参考**）；抽屉组件可复用 = `ui/widgets/backtest_panes.py::EditDrawer`
  （遮罩 + 抽屉 + 页签，**与回测业务无关**，别的页面可直接搬）。

- **10-15 字体版权纪律（v1.46 立 · 用户 2026-09-25 拍板）**：界面字体**只许点名开源 / 免费商用**字体；
  **禁止**在 QSS / `QFont` 里写微软雅黑、宋体、Consolas 等**系统专有字体** ——
  即使用户本机装了、即使"只是引用个字体名"，**截图 / 分发 / 跨平台都可能构成商业侵权风险**。
  - **唯一出口 = `ui/widgets/styles.py`（★1.59 / §7-B14 批3 拆出；`custom_widgets` 同名再导出兼容）**：
    `UI_FONT_STACK`（界面栈）/ `UI_MONO_STACK`（等宽栈，代码块经 `mono_font_css()` 取）/
    `apply_ui_font(widget)`（在页面根钉一整棵子树）/
    `ui_painter_font(pt)`（**手绘 / 表格项**的磅值版：只换字体族，磅值语义不变 ⇒ 零版式漂移）/
    `ui_font_status()`（启动日志**实测报告**本机用上了哪一款）。业务页面**禁止**再写字体族字面量。
    ⚠ **`ui/` 与 `design/` 样板**都有源码级断言盯着"专有字体名不许进 QSS/QFont"（`smoke_pages_overlay` 末段）。
  - **只"点菜"、不"捆绑"**：不随包分发任何字体文件；只**请求**列表里第一个**系统已装**的字体，一款都没装
    ⇒ 回落系统默认（**不报错、不显方框**）。想让观感与设计样板一致，装「思源黑体 / Noto Sans CJK SC」（OFL）
    即可 **无需改代码**。
  - **为什么必须有这条**：本项目长期**没设过全局字体** ⇒ 走平台默认（Windows 中文回落宋体），同一页面在不同
    机器上观感不同 —— 用户实测点出"字体层面的设计没做到"，其后**自行撤销**"连字体一起照抄样板"的要求、
    改为"开源优先"（**结论：设计语言可以对齐，字体名必须干净**）。样板 `.minichart` 的**字重/字号/留白**照旧对齐。
  - ⚠ **v1.69 补正两处"说了没做"**：① `ui_font_status()` 旧版对**新造的 `QFont`** 取 `QFontInfo` ⇒
    测的是"字体栈**会**解析成谁"，**不是**"界面**实际**用了谁"（实测反例：日志报"Noto Sans SC（开源字体）"，
    而界面跑在**微软雅黑 UI** 上）⇒ 现改为**必须传 widget**（`QFontInfo(widget.font())`），启动日志挪到
    窗口构造**之后**；② 主窗口 QSS 里的 `font-family: -apple-system, sans-serif`（**macOS 专有名**，
    Windows 静默回落 ⇒ 把整棵子树钉死、开源栈永不生效）已删，字体改由 `apply_ui_font(self)` 在构造末尾钉一次。
    `smoke_pages_overlay` 增补一条只扫 `ui/` 的断言盯住 macOS 专有名（`design/*.html` 是网页样板，不受此限）。

- **10-16 显示缩放与窗口尺寸纪律（v1.69 立 · 用户 2026-10-11 实测驱动）**：本应用是"**一个窗口装 8 页**"的形态，
  而 Qt 里 `QStackedWidget` 的最小宽度 = **所有页里最宽的那页**（与你当前显示哪页**无关**）⇒ **单页版式会把整窗顶宽**。
  实测（2026-10-11 · 屏 2048x1280 + Windows **125% 缩放**）：市场回测页摘要条最小 **1391 DIP** ⇒ 内容区 1447 +
  左栏 200 ⇒ 整窗最小 **1653 DIP**，而该屏可用宽只有 **1638 DIP** ⇒ **窗口比屏幕还宽**：
  右侧内容被挤出屏外 + Qt 强制压缩布局（**弹窗文字被压成一列、分组框边框错位**）。
  - **必须做（两件，缺一不可）**：① `main.py` 建 `QApplication` **之前**调
    `QGuiApplication.setHighDpiScaleFactorRoundingPolicy(RoundPreferFloor)` —— 125% 归 1.0
    （可用宽 1638 → 2560 DIP），同时消掉分数倍率下 1px 边框的**错位/重影**；
    ② `JianMainWindow._clamp_to_screen()`（构造末尾）—— 解除"布局最小宽 ⇒ 窗口最小宽"的传递
    （`QLayout.SetNoConstraint`）+ 最小尺寸改用可缩下限（1180x700）并夹到屏幕内 + 初始尺寸 = 设计尺寸 ∩ 可用区域。
  - **判据（可断言）**：窗口**永远不得大于** `screen().availableGeometry()`；"界面按 100% 渲染、比 125% 视觉略小"
    是**有意取舍**（用户拍板：**能完整显示**优先于"看起来更大"）。
  - ⚠ **窄屏仍有页内截断**：可用宽 < 1653 DIP（如 1366×768）时，回测页摘要条（设计锁定的**单行**，§10-14）
    会横向截断 —— 那是"摘要条要不要可换行 / 可横向滚动"的**另一轮决策**，不在本条范围（别拿本条的"能开窗"当"能完整显示"）。
  - **★S2-3a 比例尺（工作区）**：设置页「外观与个性化 → 界面缩放」（偏好 `ui_scale`，**重启生效**）经 `main.py` 在 `QApplication` 之前写 `QT_SCALE_FACTOR`，让**字号 / 间距 / 控件几何同比放大**，而不是只拉字号（那会撑破固定高度的行与卡片）。`auto` 仅在物理宽 ≥2560 的屏幕上按 Windows 缩放补足上面 `RoundPreferFloor` 归掉的部分（150%→1.5，200% 不重复放大），小屏恒 1.0；手动档 1.0/1.25/1.5/2.0 供 4K 100% 时自行试。**★回归护栏**：手动档还要过"屏幕装得下"闸门（窗口最小 1180×700 DIP + 80 物理像素任务栏）—— 1080p 选 200% 会把可用 DIP 砍到 960×≈500，窗口只在任务栏却看不见 ⇒ 启动时自动回落到 125% 并写日志（偏好不改）；`_clamp_to_screen()` 同时把无框窗**显式居中**进可用区，不赌窗口管理器的位置记忆。判据在 `tests/unit/test_ui_scale.py` + `smoke_pages_overlay`（设置项落点 / 重启提示）。
  - **踩坑**：`pip` / `requirements.txt` 在 Windows 下按 **cp936** 解码 ⇒ 该文件**必须纯 ASCII**
    （中文注释的字节序列一旦不合法就 `UnicodeDecodeError`，连安装都起不来；中文说明一律放 `docs/reference/SETUP.md`）。

- **10-17 外观确定性纪律：调色板统一出口 + 主题体系（v1.69 立 · ★THEME-DARK 2.41 起扩展）**：
  当时**没有主题系统**（各页背景色靠**内联 QSS 各自声明**）⇒ 凡是"没写背景色 / 没写文字色"的地方全部吃系统调色板；
  用户本机 `HKCU:...\Themes\Personalize\AppsUseLightTheme = 0`（Windows 深色模式）实测两类硬伤：
 - ① **白底白字 ⇒ 整列不可读**：交易流水表内联 QSS 只有 `background-color: white` 没写文字色
   ⇒ 吃深色调色板 `Palette.Text = #ffffff` ⇒ 对比度 **1.00**（看着像"没数据"，其实看不见）；
 - ② **黑块**：未设背景的容器/分栏透出 `Palette.Window = #1e1e1e` ⇒ 设置页 32.0% / 函数总库 49.6% 暗像素。
 - **现在（THEME-DARK T2/T4）**：`ui/theme.py`（token + `ThemeSpec` 注册表 + 旧色翻译表）与
   `ui/theme_runtime.py`（`setStyleSheet`/`QLabel.setText`/`setToolTip` 边界统一翻译 + 全量重刷 + pyqtgraph 刷新）
   共同负责换肤；`main.py` 建窗**之前** `init_theme(app)` + `styles.apply_app_palette(app)`（唯一出口仍
   在 `styles.py`，内部按当前主题 token 着色，浅色逐值与旧版一致；原生标题栏/菜单由 runtime 的
   `setColorScheme` 同步，`auto` 交还系统）。默认 `theme=light` 仍钉死浅色不随系统漂移，用户显式选深色/auto
   才切换；**新组件只消费 `theme_tokens()` 或旧色表内颜色，禁止新写主题未收录的硬编码 hex**；
  - ⚠ **控件级禁改调色板**（唯一例外 = `backtest_history_ui` 的 delegate：按单元格语义改前景色，不碰全局）；
   新增页面**不要**再用"白底 + 默认文字色"这种半截配色 —— 缺什么色就显式写（或走 token）。
  - **举一反三（同时记住这几条同族症状）**：① **下拉列表 popup 是独立顶层窗口**，不吃父级 QSS
    （§11.5-117 日历弹层白底白字同源）⇒ 靠调色板保证可读；② 任何"离屏跑不出来、只能在用户机上看到"的
    外观缺陷，先问**系统深浅色 / 缩放 / 字体**这三件事（`offscreen` 后端**不读** Windows 深色调色板
    ⇒ 本仓离屏冒烟**默认看不到**本类问题，必须手动 `styleHints().setColorScheme(Dark)` 才能复现）。

---

- **10-18 正式界面文案禁用内部简称（★1.83 · 用户 2026-10-25 拍板）**
  `M1 / M2 / M3` 只是**内部沟通简称**，**不许**出现在任何用户可见文案里（页签名 / 标签 / tooltip / 帮助 / 回执 / 空态 / 报错）。
  **用户可见名称**：`M1` = **单股回测** · `M2` = **全市场筛选** · `M3` = **广度统计**（`参数研究` / `运行历史` 照旧）。
  **数据值不算文案**：存档 kind（`'M1'/'M2'/'M3'`）、代码标识、注释可保留原样（改值会让历史记录读不出来）；**显示名与值必须分开**。
  护栏 = 冒烟源码扫描（`ui/** + config + core + data + main.py` 的**含中文字面量**里 0 处）+ "显示名已换 / kind 值未换"断言。

## 11. 速查表：给"刚醒来的我"的 30 秒重启手册

> 以下内容是从 v5.5 全仓通读里提炼的**最高密度结论**。
> 如果你只有 30 秒，只看这一节；如果你要动刀，再按指引去翻对应章节。

### 11.1 一句话概括这个软件
一个**期货交割单驱动的复盘系统**（本地 SQLite + PyQt6 桌面端），
顺带挂了一个**A 股行情浏览 + 单股公式回测**的工作台。
两条链路几乎不交叉：**复盘链路只认期货，回测链路只认 A 股（且只能做多）**。

### 11.2 数据往哪流（记住这 4 跳就够了）
```
Excel(交割单) →data/data_feed.py 解析+FIFO缝合→ models/trade.py TradeRecord
             →core/engine.py DataEngine(唯一门面)→ core/database.py SQLite
             →core/analyzer.py 算指标 → ui/** 只负责画

AkShare →data/akshare_feed.py→ ~/.jian_data/data_lake/*.parquet (数据湖)
        →core/formula 通达信 DSL 求值 → core/backtest.py 单股回测 → ui/views/backtest.py
```
**UI 永远不许跳过 DataEngine 去碰 SQL**（v5.12 复核：§9-H 的 3 处违规**已全部修完**，
行情页 `trading_desk.py` / `backtest.py` 现在都走 `engine.search_symbol` + `SingleSyncWorker`，**保持住**）。

### 11.3 用户数据在哪（改代码时别把仓库当数据库）
| 内容 | 路径 |
|---|---|
| 业务库（流水/持仓腿/覆盖/名册 5 表） | `~/.jian_data/jian_trades.db` |
| 偏好（目前只有 `time_precision`） | `~/.jian_data/preferences.json` |
| 回测策略 + 每标的指标档案 | `~/.jian_data/backtest_strategies.json` |
| **用户手绘标注**（趋势线/水平线/垂直线，按 (标的,周期)） | `~/.jian_data/annotations.json`（v6.10） |
| **公式配方库**（函数段+参数+每段目标窗格） | `~/.jian_data/formula_library.json`（v6.11；⚠ 开机自动恢复"上次用过的"配方） |
| **自选股**（顺序 = 用户关注顺序） | `~/.jian_data/watchlist.json`（v6.12） |
| **行情日线（两份口径）** | `~/.jian_data/data_lake/kline/daily`（前复权）+ `.../daily_raw`（不复权，v6.13）—— 两份**互不覆盖**，「数据管理」可单独删 |
| 行情数据湖（12 个 zone，parquet：A股前复权/不复权、ETF 日线、ETF 份额、期货、分钟、指数、宏观、财报、估值、情绪、热点） | `~/.jian_data/data_lake/` |
| 组合 / 函数库备份 / 研究快照 / 回测存档 / 日志 | `portfolios.json` / `library_backups/` / `sweep_results/` / `backtest_results/` / `logs/` |
| 复盘截图 | `~/.jian_data/screenshots/` |
| **用户私有样例**（自研公式 txt / 真实交割单 xlsx） | `samples/`（**仓库内但被 `.gitignore` 整体忽略**：`samples/*` 只放行 README。⚠ 它**不是**运行数据 —— app 不读这里，删了不影响任何功能；只作"喂给 app 的输入样例"） |
| ~~仓库根目录 `screenshots/`~~ | **v6.14 已删除**（空壳历史遗留）；正式目录永远是 `~/.jian_data/screenshots` |
| ~~仓库根目录 `实例*.xlsx` / `实例函数.txt`~~ | **v6.14 已归置到 `samples/`**（用户隐私，`.gitignore` 整体忽略，勿提交勿被代码引用） |

### 11.4 我要改 X，该动哪个文件？

| 想改的东西 | 落点（**一句话版**；全表含纪律与断言位置 → `docs/reference/CODEMAP.md`「我要改 X，该动哪个文件」） |
|---|---|
| 加一个统计指标 | `core/analyzer.py`（加 key）→ `ui/views/dashboard.py`（加一行 `metric_keys`） |
| 改交割单解析 / FIFO 缝合 | `data/data_feed.py`（纯函数，改完务必验「分批导入 ≡ 一次性导入」） |
| 加一个公式函数 | `core/formula/runtime.py`：`FUNCTIONS` 注册 + `ARITY` 声明元数 |
| 改回测撮合 / 风控 / **成交时点与 T+1** | **`core/backtest.py` 一处**（`_run_on_signals` 是纯函数）；UI 行 = `ui/views/backtest.py`「🎯 成交模型」。⚠ 别在页面里重算口径 |
| 加技术指标（画图）/ 加数据湖 zone / 加用户偏好 | `core/indicators.py` `REGISTRY`+`OUTPUTS` ／ `data/market_db.py` `self.zones`（**另两处登记见 §11.7**）／ `core/preferences.py` `DEFAULTS` |
| QSS 样式 / 界面字体定义 | **`ui/widgets/styles.py` 唯一定义处**（★1.59 拆出）；控件本体与数值工厂 = `ui/widgets/custom_widgets.py`（禁就地 `setStyleSheet`、禁 `setFixedWidth`、禁专有字体名 §10-15） |
| 后台下载 / 队列 / 进度呈现 / 单只互斥 | **`ui/download_hub.py`（唯一真源）** + `SingleSyncGate`；⚠ 弹窗与页面不得自己持有 `SyncWorker`；测前打桩不 `start()` |
| 给页面加后台任务 | `ui/workers.py` 门面 + `ui/workers_*.py` 领域件（全 app 唯一 QThread 处）+ 公共件 `JobGuard`（禁各写 `_token`） |
| 行情同步 / 节流 / 定稿判据 | **`data/sync_service.py`**（`ThrottlePolicy` / `DAILY_SETTLE_HHMM`）；失败文案 → **`data/fetch_messages.py`**（`abort_reason_text` / `failure_hint` / 两个 friendly_*）；「最近交易日」→ `data/trade_calendar.py` |
| 图表样式 / 轴 / 自适应刻度 / 公式叠层 / 用户标注 | `chart_style.py`（唯一来源）· `adaptive_axis.py` · `core/formula/draw.py` + `draw_overlay.py` · `data/annotations.py` + `annotation_layer.py`（**四层不得新起并行管线**，§10-12） |
| 全市场筛选 M2 / 广度 M3 / 就绪度体检 | `ui/views/scan_view.py` + `scan_layout`/`scan_flow`/`scan_result` · `breadth_view.py` + `breadth_*` · 共用 `data/readiness.py` + `readiness_flow.py` + `core/cross_section.py` |
| 回测历史存档 / 运行历史页 | `data/backtest_archive.py`（存储）· `ui/widgets/backtest_history_ui.py`（渲染）· `history_kinds.py`（**kind 差异只许在声明表里**） |
| **函数总库 / 用户函数资产** | 资产库本体 = `data/formula_store.py` · 助手 = `data/hub_assets.py` · 一次性收编 = `data/hub_migration.py` · A 页 = `ui/views/formula_hub.py` + `ui/widgets/hub_layout/flow/editor.py` · 浮窗 = `formula_hub_panel.py`；**路由只有主窗口**（`load_into_current` / `send_asset_to_page`），页面之间不互相 import（全表 → CODEMAP） |
| 提交 / 改版本号 | **一律走** `py scripts/version_commit.py "短词组 短词组" [--push]`：自动 +0.01 并同步 commit 首词 / `config/settings.py:APP_VERSION` / `version.json`；备注 ≤40 字 |


### 11.5 最容易踩的坑（**索引在此 · 全文按段分布**）

> **全文入口（唯一）**：`docs/playbook/INDEX.md` —— 按编号查"在哪一册"，再去对应卷读正文。本索引只留一句话；**同一事实不写两遍**。
> ⚠ 本清单**持续累积、只增不减**；**编号永远不变**（`§11.5-25` 仍然叫 `§11.5-25`），搬家不改号（§10-14）。
> 用法：在下面索引里找到相关编号 → 去对应位置只读那一条（省 context，且不会漏）。
> **改动任何模块前，先扫一眼本期相关编号。**
> ⚠ **实际存放三段（v6.70 现况，别再搞错）**：
> · **1–56** → 全文在 `docs/archive/README.md`「三、§11.5 早期条目（v1.73 搬入）」（编号原样保留，引用照旧成立）；
> · **57–70** → **条目本体就写在下面索引里**（编号即条目，写得较全）—— 去 PLAYBOOK 找是**找不到**的；**51–56 已随上条归档**；
> · **71 起** → 全文（或更详细版）在 `docs/playbook/INDEX.md`「§11.5 条目本体」，下面只留一行索引（**113–137 同**，RULES 里的长文副本已于 v6.88 删除）。
> **新条目照第三条**：全文写进 PLAYBOOK 该节末尾，这里补一行索引 —— **正文不要两边都写**（会漂）。

- **§11.5-1 … -56（共 56 条）** 【早期基础纪律：数据/口径/线程/样式/流程】→ **逐条全文已搬 `docs/archive/README.md`「三、§11.5 早期条目（v1.73 搬入）」**（编号原样保留，引用照旧成立；搬走原因：§10-14 —— 主文件只留"现在必须遵守什么"）。
- **11.5-57 … 11.5-70** 【v6.34 – v6.44 的坑：dataset 缺列补 NaN / 优化先量热点 / 缓存键少一样 / 取消要抛异常 /
  离屏 `isVisible()` 恒假 / 指数代码两套约定 / 异步回包状态装配 / `adaptive_axis` 契约 / 没文件的标的被静默跳过 /
  早退守卫吞占位文案 / 拖动要锁定参考系 / 选列靠含某字 = 定时炸弹 / `ResizeToContents` 平方级冻死 /
  新增"记住上次"键会泄入真实偏好】⇒ **本体已搬 `docs/archive/README.md`「三·补 · 一」（v1.76 第九次超线处置）**，
  编号不变、索引留在这里（要看细节去归档找同号条目）
- **11.5-71** 【v6.46 · §7-B10-M1】回测区间静默截断 / 构页自启 Worker 在冒烟里真联网 / 冒烟同名模块别名被重绑
- **11.5-72** 【v6.47 · §7-B10 M2/M3】滞后提示必须真日历非 busday · 一键合并后 `set_empty` 只有一个动作位 · 就绪度全局 max 会掩盖单只
- **11.5-73** 【v6.47 · 窄屏不撑窗】单行 `QLabel` 不塞长文本（`minimumSizeHint` 会顶大窗口最小宽度）+ 水平 `Ignored`
- **11.5-74** 【v6.48 · §7-A2 导出】CSV 物理上不能内嵌图 · 买卖点 y 用成交日净值 · openpyxl 读回丢图 · 逐日放隐藏 sheet
- **11.5-75** 【v6.49 · §7-A4 存档】读路径绝不写盘 · 淘汰键用 `time_ns` · 只读回放要保存现场 · 抽稀端点保底 · 着色别用 `setForeground` · `pg.plot` 是 `__getattr__` 转发
- **11.5-76** 【v1.38 · §7-E2】异常继承链 ⇒ 先判代理文本指纹再 isinstance · 代理单独熔断 = 3 · 诊断信息不进用户文案 · 中断文案做公共件
- **11.5-77** 【v1.39 · §7-E3】裁列白名单必须 apply-if-present（只减不增）· 白名单 ⊇ 内核所需列 + 交叉断言 · 涉及存量数据的推断必须实测
- **11.5-78** 【v1.40 · §7-E5】下载层与 UI 必须同一把尺子（交易日历）· 反向依赖成环 ⇒ 注入 · 新注入字段默认值须等价「什么都没变」· 预估也是体验 · 性能先量再改
- **11.5-79** 【v1.40 · 验收基线前提】有东西在写数据湖 ⇒ 三条真实分区断言必红；先用 worktree 拉基线对照再怀疑自己的改动
- **11.5-80** 【v1.41 · §7-B1/B2 补漏】「需要动作必有入口」：入口不依赖别的控件状态 · 按钮名与指称它的文案同源 · 切范围作废旧结果 · 别用空态 API 改结果区 · 举一反三按「现象类别」搜
- **11.5-81** 【v1.43 · §7-B11】「要跑几十分钟」的事别绑弹窗（模态 + `Worker(parent=弹窗)` 是同一错误的两面）· 进度真源唯一 · 后台失败别弹模态 · 新常驻皮默认隐藏 + Ignored
- **11.5-82** 【v1.43 收口】批量任务收尾出口必须唯一：取消也要发全回包 · 按钮语义与动作同义 · 幂等占位收公共件 · `shutdown()` 阻塞期信号投不到 · 「跑得通」分三层
- **11.5-83** 【v1.43 收口二次】「本页自己在跑的后台任务」不算「回执区被占用」—— 早退守卫会整份丢弃新范围回包；「再点一次 = 中断」必须只对同一批标的成立
- **11.5-84** 【v1.43 · 测试基建】打桩必须成对还原（`finally` 漏还原 ⇒ 此后所有断言其实在测桩且全绿）
- **11.5-85** 【v1.43 · 流程】`design/` 样板是验收标准不是示意图 —— 形态要逐条变成本批验收项
- **11.5-86** 【v1.44 · 并发】串行改并发：跨线程共享变量加锁 + 全局节流阀（锁内预约 / 锁外睡）·「每批只取一次」的件必须取一次传下去
- **11.5-87** 【v1.45 · 数据口径】东财 `spot_em` 写进 qfq 日线前先定单位换算（换手 / 量 = 100×）· 快照只补当天一根，绝不造历史
- **11.5-88** 【v1.46 · 体验】「临时占位」必须有能把它换回来的主人（写入点 + 清除点，判据用内容不用状态位）·「看不懂的数字」要点名解释
- **11.5-89** 【v1.46 · 结构】「形状不同」的东西别塞同一个壳 ⇒ 声明式注册表 · 别让两种语义共用同一批键 · 按状态显隐按钮不是守卫
- **11.5-90** 【v6.64 · 测试】冒烟偷读用户真实偏好 ⇒「用户用得越久，冒烟越红」；断言默认形态须在构造窗口前把偏好键在内存里抹平
- **11.5-91** 【v6.65 · 数据】前复权增量必须带重叠窗口 —— 复权因子一变整段历史都要重算；污染的历史要「看得见的体检 + 一次全量重下的出路」
- **11.5-92** 【v6.66 · 入口】「功能是好的」≠「用户能用上」：新增独立存储要回答「谁来写」+「空的时候怎么起步」；`str.isalnum()` 对中文为 True
- **11.5-93** 【v6.66 · 发布物】`version.json` 是老用户的更新契约 —— 写完必须 `json.load` 验一次，引号别裸写
- **11.5-94 / -95** 【v6.67】旁路绕过校验 · 冒烟与「用户正开着应用」共存 → 全文在 `docs/archive/README.md`「三、近期坑」
- **11.5-96** 【v6.68 · UI】组件用真值判断吞掉合法空串 key ⇒ 断言全绿、真人点不动；手点是主入口的控件必须含一次真实点击
- **11.5-97** 【v6.68 · 流程】提交备注 ≤40 字（机器护栏在 `smoke_pages_overlay` 末段）；同版本号多提交 = `git commit-tree` 重建链
- **11.5-98 / -99** 【v6.68 · 数据源】东财源评估已结案（匿名频次窗 ≈30 分钟自恢复 · `f100` = 所属行业 · 单页上限 100）→ 全文在 `docs/archive/README.md`「三、数据源坑」
- **11.5-100** 【v6.69 · 数据】同一端点多处「全市场各抓一遍」= 自己把额度打光；SDK 声称「1 次请求」必须落到源码；失败必须退避
- **11.5-101** 【v6.71 · 测试】源码级**负向断言**的样本会被自己的注释引爆：判据必须收到"写错时长什么样的代码形状"，不是概念字面量
- **11.5-102** 【v6.71 · 测试基建】`smoke_pages_overlay` 也会**硬崩（RC 0xC0000409）**且崩点固定在同一行 ⇒ 先 worktree 跑 HEAD 数频率再下结论；子进程捕获输出需 `-u`，否则缓冲区丢光看不到崩在哪
- **11.5-103** 【v6.72 · 网络】
- **11.5-104** 【v6.72 · 退避】"一成功就清零"会被**间歇故障**骗过（实测同一秒 `冷却→清零→再冷却`）⇒ 清零要**连续 N 次成功**
- **11.5-105** 【v6.73 · Git】**已推送的历史永不 `--amend`**：本轮我据"文档里写过它还在本地"就 amend，实际用户已推，当场分叉（`ahead 1/behind 1`）。判据只认 git：`git branch -vv`（ahead/behind）+ `git log --decorate -1`（有无 `origin/main` 标签）；**文档里的 push 状态行会静默过期，不许当证据**。已推送 ⇒ 只能"追加新提交 + 顺推版本号"
- **11.5-106** 【v6.74 · 数据】**"按代码升序补齐"会制造"什么都没抓到"的错觉**：行业分页按 `fid=f12` 补，前 10 页只覆盖 000/001/002…（深市最小代码），而沪深300 近一半是 6xxxxx ⇒ 用户实测命中 <30/300，误判成"抓取失败"。**判据**：讲覆盖率（`992/5560`）与"你这次的池子命中 N/M"，并**优先按用户关心的池子取**（`ulist` 按标的），别按全市场顺序。同时澄清：那次"不到 30"其实是**条件命中数**（`valid 296/300` ⇒ 数据是齐的）
- **11.5-107** 【v6.74 · 退避】**一份全局冷却 = 一个通道生病、全家停摆**：`clist` 分页失败后 7 秒，日志出现"批量报价跳过（东财限流冷却中）"—— 而实测**同一时段 `ulist` 仍 HTTP 200**。⇒ 退避/闸门必须**按失败者记账**（`em_throttle` 现按 `clist/ulist/hist` 分桶），并且**失败后至少静默 60s**（0.15s 密集重试正是被 RST 的形态）
- **11.5-108** 【v6.79 · Qt 布局】
- **11.5-109** 【v6.79 · 数据】**`str(None)` = `'None'` 是真值** ⇒ `str(x) or 兜底()` **永远拿不到兜底**：不带 id 直接 upsert 的资产会共用 id `'None'`（引用计数 / 快照时效 / 取件全串号）
- **11.5-110** 【v6.79 · 数据】**"一行 = 一段"的编辑器会静默改数据**：段的**文本本身可能含换行**（行情页 MACD 段就是两行）⇒ 一次"没动文本的保存"就把 1 段拆成 2 段 + 窗格错位；修法 = 记住"载入时的文本"，**未动则原样回放原分段**
  同一按钮不许两处 connect；306px 定宽面板禁横向滚动条（Ignored 策略收缩）；图例别画字形
- **11.5-111** 【v6.86 · UI】**折叠态必须自带展开出口**；定宽分栏别交给 QSplitter（真机塌 0）；
- **11.5-112** 【v6.86+ · §7-B15 真机四修】真实路径三道断点：读档少一条回落 / 条件配置 dict（被 str() 后）直递引擎 / 预设只填下拉且按 key 反查 —— 零件级冒烟全绿也测不到
- **11.5-113** 【★1.66 · §7-B15】"攒结果"必须带"实验身份"（网格+区间四日期）；Qt 槽里的异常 = 图表**静默冻结**
- **11.5-114** 【★1.66 · 全站竖向布局】**没有最小高的那个控件替你承担所有亏空** ⇒ 图表被压成一条
- **11.5-115** 【★R4 · §7-B15】同名维 `dict(zip)` ⇒ 25 格折叠成 5 组合键、矩阵与网格对不上
- **11.5-116** 【★R4-b · 全站图表】"照设计稿做"≠"凭理解重画"：轴/配色/标注/色标**逐项点名核对**
- **11.5-117** 【★R4-b】顶层弹层无样式继承（QCalendarWidget 白底白字）；pyqtgraph 散点不认 per-point `tip`
- **11.5-118** 【★R4-c · 图表容器三规矩】取景（Tukey 1.5×IQR + 必含 0）/ 图体上下限 / 滚轮让给页面
- **11.5-119** 【Python · 编译期查不出】新加的基类/混入必须定义在使用者之前（`compileall` 过 ≠ import 不炸）
- **11.5-120** 【★R4-d · 图表细节五条】"一堆格子"的判定**禁包围盒**（逐格描边）；压数据的字给白底
- **11.5-121** 【★R4-e · 图表文字】图内只留短标签 / 图外说明行分工；空态不许 `hide()`
- **11.5-122** 【★R5 · §7-B15】要显示什么就先写进索引；回放空表 ⇒ **加字段（rows）不换语义**
- **11.5-123** 【★R7 · §7-B15】合并 = 逐段**独立回测**后按日期拼接（≠拉包络）；选项按本机数据如实筛
- **11.5-124** 【★1.70 · 网络层】
- **11.5-125** 【★1.70 · 新用户引导】
- **11.5-126** 【★1.70 · 同族（"有校验 ≠ 有出口"）】
- **11.5-127** 【★1.70 · 窄容器排版】
- **11.5-128** 【★1.70 · "判字段别判容器"】
- **11.5-129** 【★1.70 · 同族】
- **11.5-130** 【★1.71 · "别按下标路由"】页签一插就全错位：写死的 `_BT_TAB_LABELS` + `tabs.currentIndex()` 被**四处**共用 ⇒ 参数研究显示 M2、M2 显示 M3、M3… → 全文见 docs/playbook/INDEX.md
- **11.5-131** 【★1.71 · "代码段映射要跟着交易所扩段走"】"920 开头的都下不了（主源与兜底源均未返回数据）"：前缀表只列 `90` 没列 `92`、北交所老段 43/83/87/88 一条没列 ⇒ 返回 `""`… → 全文见 docs/playbook/INDEX.md
- **11.5-132** 【★1.74 · "状态别从呈现反推"】引导条"是否已读"用 `not hint_bar.isVisibleTo(page)` 反推 ⇒ 页签没切到 / 窗口没显示时恒 False ⇒ 把"用户**从没关过**… → 全文见 docs/playbook/INDEX.md
- **11.5-133** 【★1.75 · "记号要跟着载体走" + "数值控件的类型"】**同一段文案在两种载体上不能混用同一套记号**：rich text 的 QLabel（文案里有 `<br>`/`<b>`）里写 `**加粗**`… → 全文见 docs/playbook/INDEX.md
- **11.5-134** 【★1.76 · "点名了却拿不到 ⇒ 不许回落成别的东西" + "数字必须能追到它属于谁"】**用户实测 bug（2026-10-16）**：扫描完成后在配置里**新加**统计项 —— 它还没被这次扫描算过 … → 全文见 docs/playbook/INDEX.md
- **11.5-135** 【★1.77 · 期 4「多方案」四连坑 —— **用户连报四次实测**】
- **11.5-136** 【★1.78 · §9 两条口径债收口 —— "隐性依赖"与"跨空洞"】
- **11.5-140** 【★1.83 · 界面文案去内部简称（M1/M2/M3）】
- **11.5-141** 【【★1.84 · **一个版本只提交一次**（用户 2026-10-26 当场指出："1.84 为什】
- **11.5-142** 【★1.84 · 测试坐标】
- **11.5-143** 【★1.85 · 组合 P0 三小坑】
- **11.5-144** 【★1.85 · 组合 P1 两坑】**① `ChartHost` 的查询面是 `property` 不是方法**：`main_pane` / `plot_item` 写成 `main_pane()` 直接 `TypeError: object is not callable`（我第一次、第二次各踩一次 ⇒ **读签名时注意 `@property`**）。**② 组合净值的"起点"不是"每只 1.0"**：权重会**归一到 1.0**（两只各 0.5），所以"翻倍 + 另一只翻倍"在买入持有下终点是 **2.0**、按月再平衡是 **2.25**；我先把期望值写成 4.0/4.5 ⇒ 断言红的是**我的算术**，不是代码。**规矩**：多标的净值断言先写清"起点/权重口径"，再写数。
- **11.5-145** 【★1.85 · 测试要跑得动】
**已提交但未推送** ⇒ `git reset --soft <父提交>` + 一次 `git commit` 合并（**已推送绝不动历史**）。
- **11.5-146** 【★1.90 · 组合 P8】
- **11.5-147 / -148 / -149** 【★1.90–1.92】**工具链 · 行业同步 · 下载耗时**（引号被规范化；行业按池补；**ETA 不许除以并发**· 死票不重试 · **下载在跑时缓存断言必红**）
- **11.5-139** 【★1.82 · 三件小活里的四条纪律】
- **11.5-138** 【★1.81 · **全局口径接通**五条铁律 —— 用户原话："佣金涉及的全部都要改，不要漏"】
- **11.5-137** 【★1.79 · B15 第二轮 UI 三坑：**"看得见"本身就是功能的一部分**】



### 11.6 当前"下一步做什么"的推荐顺序（历史刷新**倒序**排列：主清单之下**第一块就是最新**）

> **v6.88 清账轮块（迁移预检 + 文档清账 + 留守说明，2026-10-04，**已完成**）→ 全文已搬 `docs/archive/README.md`「三·补 · 二」（v1.76 第九次超线处置）**；
> **"换机怎么做"看 `docs/reference/SETUP.md`**；那批留下的"B15 第二轮收尾"线索已由 M3 升级接替，现行主清单看本文件快照「断点」+ §7-B15/B16。

> **v6.79（§7-B16 函数总库 H0–H4 落地 + H5 回写 + H6 统一浮窗 + H6 补·入口位置纠错）→ 详情已搬 `docs/archive/README.md`「三、v6.79 更新块」**；仍现行口径看上面 §7-B16 条目（收官态）。

> **旧更新块指针（17 块：v6.31 ~ v6.79 —— 主文件瘦身第六次 / 东财额度 / 下载入口 / 复权自愈 / 运行历史重做 / 统一浮窗 H6 / 统一下载设置 等）→ 逐块指针已搬 `docs/archive/README.md`「三、§11.6 历史刷新块（v1.73 搬入）」**；全过程与断言数见 `docs/history/README.md` §8。
### 11.7 收工前自检清单
- [ ] **测试分层跑对了吗？** 纯内核（`core/` / `data/`）先 `py -m unittest discover -s tests/unit -v`（秒级）；
      页面改动跑 `py tests/run_smoke.py`（并行 + 慢段 Top5）；**提交前两份冒烟都必须 0 失败**。
- [ ] 改动的模块状态（`[x]` / `[~]` / `[ ]`）在 §6 / §7 同步了吗？
- [ ] 有没有引入新的"UI 直连 SQL/爬虫"？（§9-H）
- [ ] 净额口径有没有被绕过？（§5.3-B）
- [ ] 虚构数据了吗？（时间 / 价格 / 持仓）
- [ ] 耗时 I/O 走 QThread 了吗？
- [ ] 新发现的技术债写进 §9（**仍在生效的**）或 §9.H 台账（**历史项 → `docs/archive/README.md`**）了吗？
      本次摘要写进 §8 的「最近三版」表 +（**只追加**）`docs/history/README.md` §8 全表了吗？
- [ ] **改动前扫过 `§11.5` 编号索引、去 `docs/playbook/INDEX.md` 读过本期相关坑了吗？**（别重犯血泪）
- [ ] **改了常量/数值，同文件与跨文件的 docstring / 注释同步改了吗？**（§9-O3、§11.5-10）
- [ ] **改了文件规模？** → 只有**越线（≥400 行）**的文件才需要在 §4 更新行数（v6.16 新口径：
      <400 行一律不标数字，**不必**为了行数返工）；越线了就在§4 标上并注意别再往里堆。
- [ ] **要 `--amend`／合并未推送提交了吗？→ 先证明它「没被推过」**（2026-09-26 血泪：以为
      `1.53` 还在本地，实际 `origin/main` 早已指向它，amend 一按就把**已发布的历史改写了**，
      本地与远端当场分叉）。判据只有 git 说才算：`git branch -vv`（看 ahead/behind）+
      `git log --decorate -1`（看有没有 `origin/main` 标签）——**两者任一显示已推送 ⇒ 永不 amend**，
      改为"追加新提交 + 按 §9-A 顺推版本号"。⚠ 文档里的 push 状态行**可能过期**，不许当证据用。
- [ ] **要 push 了吗？→ 版本号 +0.01，且三处同批同步**（v6.16 新纪律 · §9-A）：
      一律走 `py scripts/version_commit.py "短词组 短词组" --push`；脚本自动处理
      ① git commit message 首词（形如 `1.21`）；② `config/settings.py:APP_VERSION`；
      ③ 仓库根 `version.json`。⚠ 顺便确认 `version.json` 的 `url` 仍指向
      **项目 Releases 页**（正式发版时才需要换成具体版本的下载直链）。
- [ ] **备注够短吗？**（§9-A 末条 / §11.5-97 · 用户 2026-09-26 拍板）→ 照 **1.12–1.33** 的写法：
      首词版本号 + **2–4 个短词组**（每个 2–8 字），**总长 ≤ 40 字**，**不写长句、不用标点、不写
      「含 §11.5-xx」「文档回写」「版本号三处同步」这类套话**（细节属于 §11.6 / `JIAN_HISTORY`）。
      机器护栏在 `smoke_pages_overlay` 末段（读 HEAD 的 `%s`）。
- [ ] 同类防护（竞态守卫 / 口径 / 文案）是不是只改了一处、漏了另一处？（§11.5-11）
- [ ] **改了公式引擎 / 图表渲染 / 图层公共件 / 控件样式（含 `SegmentedControl`）/ **工具行 chips 规则（`chip_mru`）** / 标注模型 / 配方库 / 周期重采样（含**分钟档位**）/ 自选股 / 复权口径 / 图元拖动 / 坐标轴 / 图表宿主读数条（§7-B6）/ 回测成交口径（§7-B5）/ **数据源护栏（§9-V：非正价拦下 · 兜底源单位统一）** / **K 线图元画法（§9-V-3：一字板横档）** / **画线类型规格表 / 附属图元 / 图元小件 / 绘制会话 / 画线填充配色（`chart_style.annotation_fill`）**（即 `annotation_shapes` / `annotation_decos` / `annotation_items` / `annotation_draw_session` / `chart_style` 任一文件），跑过 `py tests/smoke_chart.py` 吗？**（**1080 项**，纯组件、离屏）
- [ ] **改了行情工作台页面（`trading_desk.py`）/ `ui/widgets/desk_*.py` 任一模块 / 回测页「成交模型」行 / 标注交互层 / **画线类型目录（新增类型、`implemented` 翻牌）**？** → 跑 `py tests/smoke_pages_overlay.py`（**1291 项**，含 **§7-B6 的「迁移护栏」+ 顶栏分段控件/分钟档位 + 工具行 chips + 图标轨/分页面板/折起（含**富余宽度归图表、折起后左侧只剩图标轨**两条不变量）+ 读数条 + **口径回执的"除权跳空定位 / 数据体检"**+ STEP 6 的"实现落在哪个 `desk_*.py`"**：公共面被改名、旧入口（`cb_period`/`cb_adjust`/`cmb_tool`）被复活、**把薄壳写成空函数**、**分栏比例退化**、**回执退回"不解释"**，都会立刻红）；
      并在其收尾的防污染自检名单里**加上任何新写的 `~/.jian_data/*.json`**（现在有 annotations /
      formula_library / watchlist / backtest_strategies / **preferences（1.23 起）** / **backtest_results（1.37 起）** /
      **scan_strategies（1.46 P3 起）** / **industry_map（1.46 P6 起）** 八个 / **index_regimes.json + sweep_results/_index.json（B15 起，§8-18）**）
- [ ] **改了复盘页（`ui/views/review.py`）/ `ui/widgets/review_*.py` 任一模块？** → 跑
      `py tests/smoke_pages_overlay.py`（**1291 项**，含 **「复盘页迁移护栏」+ §9-U 分栏不变量**：
      公共面被改名、**把薄壳写成空函数**、宏观/微观**分栏退化成写死的 5:4 平铺**、
      分栏高度不落 `review_ui.v_sizes`，都会立刻红）
- [ ] **改了全市场筛选页（`ui/views/scan_view.py`）/ `ui/widgets/scan_*.py` 任一模块？** → 跑
      `py tests/smoke_pages_overlay.py`（**1291 项**，含 **「M2 公共面护栏」+ 版式与口径不变量**）。
      ⚠ 六条最容易顺手改坏的：① **常驻行必须 ≤3**（粗筛阈值收在抽屉里，别往结果区上方加行）；
      ② **阈值"内核 ⇄ 界面"换算只许在 `ScanFilterPane` 一处**（界面亿元/% ⇄ 内核元/小数，
      换手率/市值**关闭时必须是 None**，变成 0 = 误杀一片）；
      ③ **非扫描基准日的数值列必须是 '—'**（缓存只存状态矩阵，D3 —— 拿旧快照冒充当日 = 静默错值）；
      ④ 复权口径必须**印在界面上**且只有前复权一种（D8）；
      ⑤ **基准日控件必须"扫描前就能用"且 asof 真传给内核**（v6.43 用户拍板：不许先扫后选；
        轴外日子由内核就近落位+回执出声，不许整轮"全市场数据不足"空跑）；
      ⑥ **缺数据闸门不许删**（`_confirm_scan_with_gaps`：体检有缺口/未完成 ⇒ 二次确认才能扫，
        选「否」不得启动任何线程；本地齐了不打扰）
- [ ] **改了广度统计页（`ui/views/breadth_view.py`）/ `ui/widgets/breadth_*.py` 任一模块？** → 跑
      `py tests/smoke_pages_overlay.py`（**1291 项**，含 **「M3 公共面护栏」+ 双窗格/区间/增量不变量**）。
      ⚠ 七条最容易顺手改坏的：① **常驻行必须 ≤3**（⚡/⟳ 收在摘要条，别往结果区上方加行）；
      ② **双窗格必须 x 联动**（`ChartHost` 编排，禁止页面自己 `addPlot` 拼副图，§10-12）；
      ③ **广度占比的分母 = 有效样本**（命中+未命中）—— 换成"全市场只数" = 系统性压低且看不出来；
      ④ **切区间 = 纯切片零成本**（不许在区间切换里进线程/读盘，D3）；
      ⑤ **全量重算必须过二次确认**（危险动作隔离，§10-10 —— 把确认框删了立刻红）；
      ⑥ **图表 x 必须是 bar 序号轴**（§11.5-64：喂 epoch 秒给 `attach_all` 会让 y 跟随静默失效；
        断言验的是"缩放后 y 数值范围真的跟随"，不是"挂了跟随器"）；
      ⑦ **双视觉 / 四图形 / 副图高度（分界拖动手已删，见 1.77）的开关只换画法不动数据**（柱状=BarGraphItem+MA5 主线、
        折线=旧形态；指数缺开高低列必须退折线而不是画假四价）
- [ ] **改了 ⚡ 增量续接（`data/scan_store.py` 的 `find_base` / `merge_tail`）吗？** → 跑
      `py tests/smoke_chart.py`（「STEP 5 · ⚡ 增量到最新」段）。⚠ 四条红线：
      ① **增量合并 == 全量重扫逐位一致**（合并悄悄改变结果 = 最阴的静默错值）；
      ② **历史一天都不动**（旧日期的矩阵/家数必须与首轮结果逐位相同，D7 用户契约）；
      ③ **touch（无新交易日）= 沿用原矩阵 + 回执明说**（不许静默重算，也不许假装增量了）；
      ④ **标的集合变了不许硬接矩阵**（行序不同硬接 = 错位污染，必须诚实退化全量）
- [ ] **改了就绪度体检 / 补齐缺失（`data/readiness.py` / `ui/widgets/readiness_flow.py` / `ReadinessWorker`）吗？** → 跑
      `py tests/smoke_chart.py`（「STEP 6 · 就绪度体检」段）+ `py tests/smoke_pages_overlay.py`
      （「STEP 6 · 体检/补齐/诊断」段）。⚠ 五条红线：
      ① **四分类不许并桶**：历史不足（partial）不是"未下载"（补不齐 ≠ 可补齐），坏文件必须进问题清单；
      ② **只读 footer**（不许为了体检去读数据行 —— 那会让"扫描前体检"变成第二场扫描）；
      ③ **体检回调必须绑定各自 scope**（旧范围的迟到进度/回包一律丢弃 —— 否则会覆盖新范围提示或扫描回执）；
      ④ **已有扫描结果后，体检不得写回执**（回执区属于扫描）；但**占位文案里的"正在体检"必须被更新**
        （v6.43 §11.5-66：早退守卫连文案一起跳过 = 永远挂着"正在体检…"骗人）；
      ⑤ **更新到最新与"补齐缺失"已合并为单入口**（v6.47）：`update_latest` 对整批当前范围跑增量（缺的补/旧的拉到最新/已新鲜自然 skip，`fill_missing` 退位次级保留）；滞后提示走真日历（`trading_days_between`/`format_stale`，**离线不提示、不许 busday 虚报**）；partial 如实解释不假装能修；成分股失败文案必须走
         `constituent_failure_text()`（**不许再裸甩"接口未返回成分股"**）
- [ ] **改了后台扫描线程（`CrossSectionWorker`）或竞态守卫（`JobGuard`）吗？** → 跑
      `py tests/smoke_chart.py`（「STEP 3 · CrossSectionWorker」+「STEP 5 · 增量 Worker 通道」段）。⚠ 三条红线：
      ① **取消必须抛 `ScanCancelled`、不许"返回部分结果"**（半成品矩阵的占比全错且看不出来）；
      ② **`job_id` 必须原样回包**（页面靠它丢弃迟到回包；改名或吞掉它 = 竞态守卫静默失效）；
      ③ 异常**绝不穿透 QThread**（要么 `finished(job, None)`、要么 `failed(job, msg)`，不许无回包）
- [ ] **改了会话缓存（`data/scan_store.py`）或它的键吗？** → 跑 `py tests/smoke_chart.py`
      （「STEP 2 · 会话缓存」段）。⚠ 三条红线：① **键里少一样 = 静默陈旧**（尤其**粗筛阈值**
      与**数据版本**）；② `asof` **不许**进键（进了就变成"每换一天重扫一次"，缓存白做）；
      ③ 本模块**不许写盘**（有源码级断言钉着 —— 它一旦落盘，防污染自检名单必须同步加）
- [ ] **改了横截面内核（`core/cross_section.py`）或它的阈值/三态口径吗？** → 跑
      `py tests/smoke_chart.py`（其中的「**§7-B1/B2 STEP 1 · 横截面内核**」段）。
      ⚠ 三条最容易被"顺手改坏"的：① **"数据不足"被算成"未命中"**（新上市 / 停牌 / 缺列 / 当日无行）；
      ② **M3 的分母被换成"全市场只数"**（占比立刻被系统性压低，而且**看不出来**）；
      ③ `prepare_frame` 与 M1（`core/backtest.py`）**口径分叉** —— 有**源码级**断言钉着，**别绕过它**
- [ ] **动了图表的刻度或量程吗？** → 一律走 `ui/widgets/adaptive_axis.py`（§7-B4），
      **禁止页面手写 `setTicks` / `setYRange`**；要改日期格式只改 `choose_date_format`；
      设了 y 范围又想断言它 → 必须 `setYRange(..., padding=0)`（§11.5-21：pyqtgraph 会偷加 padding）
- [ ] **新增或修改了任何"盈利 / 亏损"判定吗？**（着色、正负号、标记色、高亮带方向）
      必须走 `core.utils.record_net_amount(record)`，**不许**手写 `net_profit > 0`（§5.3-B / §9-P1）
- [ ] **改了 `QComboBox` / `QDateEdit` / `QDateTimeEdit` 的样式吗？**
      → 只能用 `custom_widgets` 的常量（`::drop-down` 与 `::down-arrow` 必须成对，否则箭头消失）；
      改完跑 `py tests/smoke_chart.py` 看**箭头像素断言**（§11.5-17）
- [ ] **改了回测页/工作台/复盘页的叠层、检测、图层开关、公式对话框、窗格编排、用户标注、配方库/互送、自选股/周期/复权、成交模型行，跑过 `py tests/smoke_pages_overlay.py` 吗？**（**1291 项**，页面级；标注与配方一律用**临时库**，脚本末尾还有"用户真实库未被写"的**防污染自检**（现含 `backtest_strategies.json`）；四条离屏打桩见 §11.5-20 与 §11.5-79（★第④条 v1.42 补：**异步回测与后台下载也不许写真目录** —— 看到"只有几条真实数据类断言红"先问"有没有东西正在写"），**别删**）
- [ ] **新加了"往用户数据目录写文件"的功能吗？** → ① 用 `tmp + os.replace` 原子写；② 给 `tests/smoke_pages_overlay.py` 的收尾自检加一行文件名（§11.7 上一条）；③ 单条坏数据必须**跳过自己**而不是拖垮整库；
      ④ ⚠ 若它会**自动落盘**（"记住上次"类偏好，如 `backtest_ui` / `desk_ui`）→ **必须在冒烟脚本里
      把偏好单例的 `path` 重定向到临时目录**（只给 `Preferences.save` 打桩**实测不够**，仍被写脏过一次），
      否则跑一次测试就把用户真实偏好写脏（STEP 3c 真踩到，已修 + 两次回滚）
- [ ] **新加了数据湖分区吗？** → 三处都要登记：`market_db.zones`（否则 `_get_filepath` 直接抛"未注册的存储区"）、`data_manager.ZONE_ORDER/ZONE_LABELS`（否则管理页看不到）、`SYNCABLE`（若能联网同步）。参考 v6.13 的 `kline_daily_raw`
- [ ] **新增了任何"用户要填 / 要选"的参数或档位吗？** → 四问：
      ① 文案里有没有**内部术语当唯一解释**？② 有没有**行内常显说明**（不是 tooltip）？
      ③ 关键概念有没有**示例弹窗**？④ 术语有没有换成**用户量纲**（"1 跳"→"0.01 元"、
      "当根"→"当天"）？参数是否只在**有意义的档位**才出现？
      （§10-10 追加条款 / §11.5-22；参考 `fill_mode_oneliner` + `ui/dialogs/fill_model_help.py`）
- [ ] **改了后台下载（`ui/download_hub.py` / `ui/widgets/download_bar.py` / `download_queue_panel.py`）或四个下载入口（`bulk_download` / `data_manager` / `readiness_flow` / `main_window.downloads`）吗？** → 跑 `py tests/smoke_pages_overlay.py`（**1291 项**，含「§7-B11 后台下载」段）。⚠ 四条红线：
  ① **测前必须把 `download_hub.SyncWorker` 打桩为不 `start()`**（否则跑测试 = 真下载，写脏数据湖并撞 §11.5-79）；
  ② **进度真源只能在 hub**，页面/弹窗/下载条都是投影（只认自己那个 `job_id`）；
  ③ **弹窗与页面不得自己持有 `SyncWorker`**（旧版 `_try_stop_worker` 已退役，有源码级断言盯着）；
  ④ **下载参数只此一处真源** `preferences.download_prefs`（经 `download_policy_from_prefs()`）：
     别再往任何页面加私有间隔/并发旋钮（1.45 已把旧旋钮全删）；任务级仍串行 K=1，
     批内并发经 `RateGovernor` 保证请求率不变；
  ⑤ **任何"把任务移出在途集合"的路径都要发 `job_finished`**（取消/淘汰/退出）—— 漏发 = 订阅方永久卡住（§11.5-82）；
  ⑥ **单只互斥只许用 `SingleSyncGate`**（四个调用点），别再手写 `note_single/release_single`（漏释放 = 永久占住该标的）；
  ⑦ **改完网络/线程类下载逻辑，除了两份冒烟，还要跑一次真线程探针**（真 `SyncWorker`，只打桩 `refresh_one` 与日历注入）—— 假线程测不出"收尾漏发"这类 bug（§11.5-82⑤）；
  ⑧ **续传清单只认 `symbols_attempted`**（= "真发过一次请求"，含已最新跳过）：
     改成"按 `done` 计数切前缀"在并发 K>1 下会**同时**漏抓与重抓（§9-F②，有源码级护栏）；
  ⑨ **关窗只能走 `hub.shutdown(on_tick=…)` 分片等**：不许退回一次 `wait(15000)`（界面静默闷死），
     也不许超时后带着在跑的线程销毁窗口（`_ORPHAN_WORKERS` 是最后兜底，**跑完必须自清**，§9-F①）。
     分片等待会转事件循环 ⇒ 回调里的 `processEvents` **必须带 `ExcludeUserInputEvents`**
     （退出路径上只许看、不许动）；续传必须**幂等**（`continued_to` 还在途就别重投）。
      ⚠ 因为 `DownloadJob` / 状态常量 / `SingleSyncGate` 已拆到 `ui/download_jobs.py`（v6.71），
      改这些字段去新文件；`download_hub` 里只留"排队 + 串行执行 + 广播"。
- [ ] **改了按钮样式 / 新增行内动作按钮吗？**（★v6.71 / §9-F③）→ 只许从
      **`ui/widgets/styles.py`** 取：`flat_qss()` 生成器与 `FLAT_QSS` / `FLAT_QSS_WIDE` / `FLAT_QSS_SMALL` /
      `FLAT_QSS_DANGER` / `OUTLINE_QSS`（`custom_widgets` 同名再导出可用但定义在 styles）；**不许再开私有 `_FLAT_QSS` 副本**（有源码级护栏扫全 `ui/`），
      也不许把不同形状（文字型 vs 描边型）强成一张脸 —— 那是视觉变更不是结构统一
- [ ] **改了数值控件（宽度/步长/样式）吗？** → 一律走 `custom_widgets.double_spin/int_spin` 工厂（v1.42），
      **不许 `setFixedWidth` 钉死宽度**（会把"0.6"截成"0"）；改完跑 `smoke_pages_overlay` 的「§10-9 宽度」段
      （它验"文本区放得下 0.6"+ 全 ui/ 无 `setFixedWidth(64)`）
- [ ] **动了字体 / 字号 / 代码块等宽字体吗？**（§10-15 字体版权纪律）→ **只能**经
      **`ui/widgets/styles.py`** 的 `UI_FONT_STACK` / `UI_MONO_STACK` / `apply_ui_font()` / `mono_font_css()`；
      **绝不许**在页面 QSS / `QFont` 里出现**专有字体名**（微软雅黑 / 宋体 / Consolas …）。
      想确认本机到底用上哪一款 → 看启动日志的 `ui_font_status()` 那行（**没装开源中文字体就回落系统默认**，
      这不算错，但也别假装对齐了样板）
- [ ] **让用户手动测一把了吗？** 离屏断言只能证明"逻辑通了"，**手感**（拖动跟不跟手、字会不会被遮、面板会不会截断）只有真跑一次才知道（§10-10）
- [ ] **新增了任何"联网抓取"吗？** 必须走 `MarketSyncService`（含成分股这类一次性名单查询）——
      **UI 层禁止 import `AkShareFeed`**，`tests/smoke_chart.py` 有源码级断言守门（§9-H / §9-T4-①）
- [ ] **动了文档或新增 `.py` 吗？** → `py scripts/check_docs.py` 必须 **5 项全 OK**（front-matter / 计划登记 / 链接 / RULES 体积 / MODULE_INDEX）；改了 `.py` 先跑 `py scripts/gen_codemap.py`。
- [ ] **新增/移动/删除了文件吗？** → 按 §10-13 归置：根目录白名单只放门面（`main.py`/`requirements.txt`/
      `version.json`/`docs/RULES.md`/`.gitignore` + 层目录 + `scripts|tests|samples`）；
      子目录脚本改 `__file__` 反推仓库根；同批更新 §4 目录地图 + 全文旧路径引用（含**用户可见文案**）；
      临时探针与输出**用完即删**；删文件同批 `git rm`
- [ ] **动了数据源/落盘护栏吗？（`data/akshare_feed.py` 的 `drop_unusable_price_rows` /
      `em_volume_to_shares`、`data/sync_service.py` 的取数分区）** → 跑 `py tests/smoke_chart.py`
      （**1080 项**：非正价行必须被拦下、兜底源成交量必须 ×100 成「股」、量纲接缝判据不许误报
      单日放量/不许漏报持续换单位）；⚠ **降级到兜底源时必须在出口统一量纲**（§9-V：单位不一致
      会让同一分区里同时存在"手/股"两种单位，量能副图出现 100× 台阶）
- [ ] **动了 K 线图元（`CandlestickItem`）或其它"图形绘制"吗？** → ⚠ 记住：**"数据对不对"与
      "看得见看不见"是两件事**（§9-V-3：一字板实体高度 0 ⇒ 老画法只剩 1px 横线，缩小时几乎
      看不见 = 用户报的"显示问题"）。改完除了跑 `smoke_chart` 的像素断言，**还要在最小缩放
      （150 根/屏）下人眼确认一次**：一字板/十字星这类"零高度实体"必须仍看得见
- [ ] **改了 `ui/widgets/function_segments.py` 吗？**（回测页与行情页**共用**）
      → 两个 smoke 都要跑，并按 §11.5-15 检查"子控件数 == 布局管理数"
- [ ] ⚠ **动了 `parse_program` 的接受/拒绝行为（尤其"警告升级为报错"），
      拿 `samples/实例函数.txt` 端到端跑过一遍吗？**（§9-Q-4 事故教训：用户存量函数不能被打断；
      验证用临时脚本，跑完即删 —— 用户私有公式不入仓库，§10-6）
- [ ] **收工时量过本文件字符数吗？**（§10-14 硬指标 **< 100,000** —— 这是"能被一次读完"的物理前提）
      → `py -c "import io;print(len(io.open('docs/RULES.md',encoding='utf-8').read()))"`
      **超了就先搬走再写新内容**，去向：逐文件细节 → `docs/reference/CODEMAP.md`；
      已收官主案 → `docs/archive/README.md`「一」；§11.6 历史块 → ARCHIVE「三」或 HISTORY §8；
      踩坑全量 → `docs/playbook/INDEX.md`。**别靠"多读几遍"硬扛**（v6.50 实测 118k 就是硬扛的代价）。
