---
status: reference
topic: 逐文件职责地图
read_when: 找某个文件是干什么的
skip_if: 已知文件位置
verified: 2026-12-15
---

# Jian 代码地图（`docs/reference/CODEMAP.md`）

> ⚠ **2026-12-15 核对：本册为 v6.x 手工版，已明显过期**（仍写 `APP_VERSION=1.28`、旧目录树、旧文件名；
> 未登记 `data/` 平台层 / ETF / 期货 / 财报 / 函数库导出 / 崩溃报告等新模块）。
> **逐文件清单以自动生成的 [`MODULE_INDEX.md`](MODULE_INDEX.md) 为准**（`scripts/gen_codemap.py` 生成，`check_docs.py` 校验）；
> 本文只作历史参考，不要按这里的路径/行数直接施工。
>
> **本册是什么**：`docs/RULES.md` §4 的**逐文件目录树**（每层每个文件干什么、纪律落在哪一行），
> v6.50 按 §10-14「先搬走，再写新内容」从主文件搬出 —— 它是**查阅型**内容（只在"我要改 X 在哪个
> 文件 / 这个公共件是干嘛的"时才需要），却占了主文件 ≈19% 的字符。
>
> **怎么用**：先看 `docs/RULES.md` §4 的**顶层骨架**判断"东西在哪一层"，再来这里定位到具体文件。
> **大文件红黑榜（≥400 行）与体积纪律仍留在 `docs/RULES.md` §4** —— 行数只存那一处。
>
> ⚠ 行数口径 = **非空行**；只有 ≥400 行的文件才标数字（v6.16 用户拍板）。
> ⚠ 本册随代码同步更新，**别在这里写"现状数字"以外的结论**（结论归 §5 / §10）。
> ⚠ **下面树里的行数是"历史值"，可能滞后 —— 一律以 `docs/RULES.md` §4 体积红榜为准**（§10-14：行数只存那一处）。

---

```text
Jian/                    # 【v6.14 文件归置】根目录只留"门面"：入口 / 发布物 / 文档 / 忽略表
├── main.py              #     唯一启动入口：建数据目录、pg 抗锯齿、装配 MainWindow
├── requirements.txt     #     PyQt6 / pyqtgraph / pandas / numpy / pyarrow / akshare / openpyxl
├── version.json         #     ⚠ 发布物：`settings.UPDATE_CHECK_URL` 直链指向**仓库根的这个文件**
│                        #      → **禁止移动/改名**（挪走 = 自动更新静默失效）；须与 APP_VERSION 同步(§9-A)
├── docs/RULES.md        #     本文件（唯一权威记忆，**故意**留在根目录：打开仓库第一眼就要看见）
├── .gitignore           #     忽略 __pycache__ / screenshots / *.db / samples/* / 实例* 等隐私
├── scripts/             # 【运维脚本：只给人手动敲命令，**不进 app import 图**】
│   ├── sync_roster.py   #     ★1.70 花名册同步**薄壳**（逻辑在 `data/roster_sync.py`，与 app 内一键同步同一门面）
│   └── analyze_index_regimes.py  # §7-B15 SW-2 上证切块离线脚本（只读 index_daily/sh000001，
│                       #     切块+配对 → 打印 + 写缓存；⚠ DataLakeManager 文件名**不含 .parquet**）
├── tests/               # 【验收脚本：同上，独立入口】⚠ 一律用 `__file__` 反推仓库根，**禁止写死相对路径**
│   ├── smoke_chart.py   # 图表架构 + 控件/口径/标注/配方/周期(含**分钟**档位)/自选/复权/拖动/坐标轴
│   │                    #        + **§7-B1/B2 横截面内核（三态 / 粗筛 / 广度分母 / 缓存矩阵）**
│   │                    #        + **会话缓存（键六样 / 数据版本失效 / 切日期零成本 / 配额）**
│   │                    #        + **工具行 chips 规则（§7-B6 STEP 3c）**
│   │                    #        + **成交真实性(§7-B5)** + **§7-B8 R7/R8（副图换序 / 纵轴固定左槽）**
│   │                    #        + **§7-B8 R1 自选分组（分类语义 / 删组不删股）**
│   │                    #        + **v6.43 轴外基准日就近落位 / 缺文件诚实化 / 成分股选列回归钉**
│   │                    #        + §9-V 数据源护栏（非正价 / 量纲接缝）断言（**条数见 `docs/RULES.md` §11.7**）
│   │                    #       `py tests/smoke_chart.py`（在仓库根执行）
│   │                    #       ⚠ 两脚本开头**自设 UTF-8 stdout**（v6.21）—— Windows GBK 控制台
│   │                    #        下带 `↔`/`⇒` 的 print 会抛 UnicodeEncodeError，表现为
│   │                    #        "整段分节被跳过 + 假报失败"（修前 328/3、修后 356/0）
│   └── smoke_pages_overlay.py # 回测页/工作台/**复盘页**叠层 + 标注 + 互送 + 自选/周期(含**分钟**)/
│                        #       复权/坐标轴 + 顶栏分段控件/chips + 图标轨/分页面板/折起
│                        #       （§7-B6 STEP 3b/3c/4）+ 成交模型行/教学弹窗/导出口径**页面级**验收（**条数见 §11.7**）
│                        #       + **M2/M3 护栏（v6.43：y 真跟随/刻度可见/先选后扫/闸门/分界线拖动模拟）**
│                        #       + **「行情工作台 / 复盘页 / M2 / M3 迁移护栏」**（公共面改名/删除、把薄壳写成
│                        #         空函数、**§9-U 分栏退化 / 不落偏好**，立刻红）
│                        #       ⚠ 会真建主窗口（开用户库），勿与 app 同时跑；末尾含"用户真实库未被写"自检
├── samples/             # 【私有样例：是数据不是代码】`.gitignore` 里 `samples/*` 整体忽略
│   ├── README.md        #     本目录规则说明（**唯一入库文件**）
│   └── 实例函数*.txt / 实例交割单*.xlsx   # 用户私有公式与交割单（**禁止入库**，见 §10-6）
├── design/              # 【设计样板：HTML 交互原型，**不参与 app 运行**，只作长期设计参考】
│   ├── 1.22-backtest-ui/     # 回测页 4 套样板（用户拍板 A ⇒ 摘要条 + 遮罩抽屉）
│   ├── 1.23-trading-desk-ui/ # 行情工作台 4 套样板 + 汇总页（用户拍板 **A 骨架 + 现状配色**，见 §7-B6）
│   ├── 1.24-desk-sidebar-ui/ # 侧边栏 4 套样板（用户拍板 A 手风琴，见 §7-B8）
│   ├── 1.27-scan-breadth-ui/ # ★M2/M3（§7-B1/B2 主案）：README 方案 + index 总览 +
│   │                         #   m2 全市场筛选 / m3 广度统计 两个可点原型（含状态演示）
│   └── 1.46-run-history-ui/  # ★§7-B12 P8：🗂 运行历史重做样板（M1/M2/M3 三套分型；
│                             #   可交互 index.html：切 kind / 拖"窗口宽度"看动作行换行）
├── docs/                # 【文档归档：给"未来的我"读；app 不 import，人看】（v6.32 分层重构新增）
│   ├── docs/history/README.md       # 时间线：版本叙事（v5.1→v6.32）+ §8 完整 changelog（**历史数字冻结**）
│   ├── docs/playbook/INDEX.md      # §11.5「最容易踩的坑」全量清单（**编号不变**）
│   ├── docs/archive/README.md       # 已完结的 6 份主案（§7-B3…B9）+ 旧审计发现（§9 版本子节）+ §11.6 历史块
│   ├── docs/plans/done/SWEEP.md    # §7-B15 参数稳健性研究 · 实现级方案书（设计 v3 已定案）
│   └── docs/plans/done/CLEANUP.md       # ★1.59 新增：§7-B14 大扫除台账（触发判据 / 清单 / 分批与证据）
├── config/
│   └── settings.py      #     全局常量：APP_NAME、APP_VERSION（跟随 git，当前见 version.json）、颜色、
│                        #      INITIAL_CAPITAL=1e6、USER_DATA_DIR=~/.jian_data、UPDATE_CHECK_URL
├── models/
│   └── trade.py         #     TradeRecord dataclass —— 全链路唯一闭环交易契约（字段见 §5.1）
├── core/                # 【纯计算层：零 UI 零网络】
│   ├── engine.py        #     DataEngine 中央门面：UI唯一数据入口，编排解析→落库→报告；
│   │                    #      reload/clear/delete/stitch/coverage + search_symbol/list_stock_symbols
│   ├── database.py      # 435行 DatabaseManager：trades+open_legs+import_coverage+coverage_gaps
│   │                    #      +market_symbols 五表 DAO；INSERT OR IGNORE；旧库自动迁移(备份/加列)
│   ├── indicators.py    #     TAEngine：MA(5/20/60)/BOLL/MACD 向量化注册表
│   ├── analyzer.py      #     TradeAnalyzer：净额口径统计(raw_report) + 持仓时长三级口径聚合
│   ├── backtest.py      # 495行 ⚠ BacktestEngine/BacktestTrade/BacktestResult：LONG-only 单股回测；
│   │                    #      条件为真即触发 + 阶段B风控离场器(risk参数/exit_reason)
│   │                    #      + ★v6.17 成交时点模型(三档) + T+1 硬约束 + 触发式委托（§7-B5）
│   │                    #      + 离场原因 标签/配色/risk_summary/fill_summary 共享常量（v5.15 上收于此）
│   │                    #      + ★v6.17 用户指引文案同源件：FILL_MODE_LABELS / FILL_MODE_ONELINERS
│   │                    #        / fill_mode_oneliner / tick_to_yuan / yuan_to_tick
│   ├── cross_section.py # 564行 ⚠ M2 横截面 / M3 广度**纯计算内核**（§7-B1/B2 · STEP 1 已落地）：
│   │                    #      四态(命中/未命中/**数据不足**/被粗筛剔除) + 粗筛漏斗(D5 全阈值)
│   │                    #      + 逐日广度(日期→整数索引 + 一次 np.bincount) + uint8 缓存矩阵
│   │                    #      ⚠ 与 M1 **同口径**：prepare_frame ≡ BacktestEngine 的数据准备
│   │                    #        （`smoke_chart` 有**源码级**断言钉住：改一处漏一处立刻红）
│   │                    #      ⚠ 新建即越 400 线（§4 已登记）：**新增优先另起模块**
│   ├── sweep_plan.py    #     §7-B15 SW-0 参数扫描**网格纯计算**：SweepDimension/GridPlan
│   │                    #      + make_dimension（起/止/步长→档位，round 防浮点尾巴）
│   │                    #      + build_grid（**运行前唯一闸门**：≤2维/每维≤15档/组合≤2000 ⇒ 拒绝+建议）
│   │                    #      + estimate_seconds（3000根≈55ms 线性缩放）+ StudyInterval/validate_interval
│   │                    #      （起止有序 / **共一天也算重叠=泄漏** / 数据范围四边界）
│   │                    #      + neighborhood_indices（邻域表**含自身**，与 combos 同序 → sweep_stats 用）
│   ├── index_regimes.py #     §7-B15 SW-2 上证指数**切块**（零 Qt 零网络）：classify_regimes
│   │                    #      （滚动窗口涨跌幅三态 + min_len 毛刺丢弃，参数全进缓存 ⇒ §8-14 可复现）
│   │                    #      + build_regime_pairs（同状态相邻两次 / 牛→紧随的熊 / 熊→紧随的牛，
│   │                    #      默认 = 最近 震荡→震荡）+ fold_pair/year_pair + 缓存
│   │                    #      `~/.jian_data/index_regimes.json`（**路径可注入**，冒烟重定向 tmp）
│   ├── sweep_stats.py   #     §7-B15 SW-1 **统计唯一真源**（方案书 §8-1 源码级钉死）：annual_returns
│   │                    #      （复利年化 244，归零 ⇒ -1 地板）+ rank_ic（**全网格** Spearman，§8-15）
│   │                    #      + candidate_order（键 = 邻域均值↓,OOS↓,|Δ|↑ **不含 IS**）+ apply_gate
│   │                    #      （**只筛不排**）+ pbo_cscv（冠军只在 A 段选，§8-16）+ study_key_stats
│   │                    #      ⚠ **只吃收益矩阵**，不收 BacktestResult / 不 import core.backtest（冒烟钉住）
│   ├── param_sweep.py   #     §7-B15 SW-3 **编排层**（零 Qt）：run_sweep —— 复用 M1 唯一管线
│   │                    #      （execute_programs 合并变量列 → BacktestEngine.run；engine.run **不传 params**
│   │                    #      与 M1 同形）+ fill/risk 全参透传（§8-17 逐位一致有断言）+ 两段独立回测
│   │                    #      + 逐日收益收集 + 交易日轴对齐守卫 + 可中断可续跑（combo_key 记账）
│   │                    #      + build_matrix/split_indices（→ sweep_stats 的输入形状）
│   │                    #      ⚠ 指数门控策略直接拒绝（MVP 诚实范围收缩）
│   ├── formula/         #     通达信 DSL 共 6 文件（详见 §5.2 / §7-B3）
│   │   ├── __init__.py  #     FormulaEngine 门面：validate/parse/evaluate/signal
│   │   ├── tokens.py    #     词法
│   │   ├── parser.py    #     递归下降 → AST（优先级 NOT > 比较 > AND > OR）
│   │   ├── runtime.py   #     EvalContext + FUNCTIONS(16)/ARITY 注册表
│   │   ├── draw.py      #     ★P1 绘图 IR：COLOR_TABLE + DrawSpec/DrawData(hollow) + 属性校验
│   │   │                #      + DEFERRED_DRAW_FUNCTIONS（已知未渲染→不阻断，§9-Q-2）
│   │   └── program.py   #     ★P1 整段程序：ASSIGN/OUTPUT/DRAW 三个 kind（+ hidden(NODRAW) 子态，
│   │                    #      旧 SKIP 已彻底移除 —— 文档旧措辞"4 态"指此四种产出形态）
│   │                    #      + _split_draw_attrs（先摘属性尾巴再解析，§9-Q-1）
│   │                    #      + execute_programs / execute_programs_with_draws
│   │                    #      + execute_programs_with_draws_grouped★v6.8（draws 按段分组，多副图用）
│   │                    #      + probe_missing_parameters★v6.6（缺参探测，回测页/行情页共用）
│   ├── utils.py         #     无副作用纯函数：品种去根/诚实时间/持仓秒/交易日跨度/格式化/align_by_date
│   │                    #      + v6.6 跨页共用件：parse_params_text / synthetic_bars（哑行情，仅自检用）
│   │                    #      + ★v6.9 record_net_amount：净额 = 平仓盈亏 − 手续费的**唯一取值口径**
│   │                    #      + ★v6.12 resample_ohlcv / normalize_period / period_label（日→周/月，纯本地）
│   ├── preferences.py   #     Preferences 单例：~/.jian_data/preferences.json
│   │                    #      键：time_precision / backtest_ui（1.22 回测页卡片展开状态，记住上次）
│   └── updater.py       #     UpdateCheckerThread(QThread)：远端 version.json 异步比对，静默失败
├── data/                # 【数据获取/存储层】
│   ├── sweep_archive.py #     §7-B15 SW-4 参数研究**快照存档**（照抄 backtest_archive 范式）：
│   │                    #      SweepArchive(root 可注入/save/list/load/set_pinned/delete)
│   │                    #      + build_snapshot（策略**整体内联**+网格+区间+门槛+APP_VERSION）
│   │                    #      + segment_matrix（S=12 段收益）+ Top-N 逐日 + top_candidate_rows
│   │                    #      + **OOS 诚实计数器** oos_usage（同标的/策略/样本外窗跨研究累计）
│   ├── scan_store.py    # M2/M3 **会话内存缓存**（§7-B1/B2 STEP 2）：只缓存结果矩阵
│   │                    #      （≈22 MB/全市场，不缓存价量宽表）；键 = 公式 + **粗筛** + 标的域
│   │                    #      + 复权 + **数据版本** ⇒ 数据一变自动失效；`asof` 不进键
│   │                    #      ⇒ **切日期 / 换统计窗口零成本**；**全程不落盘**（无防污染负担）
│   │                    #      + ★v6.38 **⚡增量**（STEP 5 / D7）：`find_base()` 找「同配置、
│   │                    #        旧数据版本」条目 + `merge_tail()` 尾段续接 —— **历史一天都不动**；
│   │                    #        touch（无新交易日）沿用原矩阵、标的集合变了诚实退化全量（`note` 回执）
│   ├── readiness.py     # ★v6.39 就绪度体检（§7-B1/B2 STEP 6 / D6-1）：**只读 parquet footer**
│   │                    #      （行数 + date 统计，实测 0.66 ms/只 ⇒ 全市场 ≈3.6 s）—— 不读数据行、
│   │                    #      零 UI 零网络零写入；四分类 ready/partial/missing/unreadable
│   │                    #      （**坏文件进问题清单，绝不静默跳过**）+ `latest` 本地最新日期 +
│   │                    #      `summary_line()` 一行人话 + `gap_preview()` 缺口点名
│   ├── data_feed.py     # CFMMC 解析**编排层**：成交/持仓页签解析 + 多文件合并 + 解析器注册表；
│   │                    #      1.26 拆分后公共名**再导出** ⇒ 旧 import 口径零改动（§4 历史条目）
│   ├── feed_cells.py    # 单元格/工作表工具层：清洗·转换·列名别名表·页签定位读取（纯函数）
│   ├── feed_fifo.py     # Fill/OpenLeg/MonthlySummary + FIFO 配对引擎（孤儿分配·总额守恒）
│   ├── feed_report.py   # 结算月报页签解析（资金勾稽，缺字段回落 0 不抛异常）
│   ├── feed_months.py   # 月份推断（成交日期众数）+ 资金链对账（漏月检测用）
│   ├── akshare_feed.py  #     AkShareFeed：A股新浪/东财兜底、期货主连、指数日线(阶段C)、花名册、清洗路由
│   │                    #      + ★v6.13 ADJUST_QFQ/NONE：**两个源必须同一个 adjust**（降级不许静默换口径）
│   │                    #      ⚠ 供 UI 引用的仅限纯函数：is_stock_code/is_index_symbol/INDEX_PRESETS(29项)
│   ├── market_db.py     #     DataLakeManager：parquet 分区存取(exists/save/load/get_latest_date)
│   │                    #      + ★v6.13 新增 kline_daily_raw 分区（不复权，与前复权**各存一份**）
│   │                    #      + v5.8 清点删除(delete_data/clear_zone/list_zone/inventory 只读footer/zone_stats)
│   ├── sync_service.py  #     MarketSyncService(v5.8)：行情同步唯一门面 = 增量合并去重 + 温柔抓取
│   │                    #      + ★v6.46 §7-B10 日线收盘定稿守卫（is_daily_bar_settled / _drop_unsettled_tail）
│   ├── trade_calendar.py #    ★v6.46 §7-B10 交易日历获取件：load_or_fetch（当日 JSON 缓存+失败回退）/
│   │                    #      latest_settled_trading_day（日历∩定稿判据）；纯 Python 零 Qt，网络交 CalendarWorker
│   ├── backtest_archive.py #  ★v1.37 §7-A4 回测历史存档：BacktestArchive（不可变快照+轻量索引，
│   │                    #      save/list/load/pin/delete/滞动淘汰/uuid 防注入）+ build_record/record_to_result
│   │                    #      + ★v1.46：build_scan_record 改**显式分组**（scope/condition/counts
│   │                    #        + day/range_start，不再借 M1 的 total_trades/win_rate）；
│   │                    #        `_entry_of` 规范化索引项（三种 kind 同形）；`filter_options()`
│   │                    #        取代 M1-only 的 symbols()；`_evict` 分组按 scope
│   │                    #      + ★v6.13 zone_for_adjust / ADJUST_* / adjust_label（复权口径的**唯一规范化入口**）
│   │                    #      ThrottlePolicy(间隔/抖动/重试/熔断/断点续传)；纯 Python 零 Qt 依赖
│   │                    #      + friendly_fetch_message / short_fetch_reason / friendly_constituent_message
│   │                    #      + ★v6.10 fetch_index_constituents（联网抓取唯一入口，§9-H 红线）
│   ├── strategy_store.py#     StrategyStore：回测策略 JSON CRUD + 每标的 metrics 档案(同股对比)
│   ├── formula_store.py #     ★v6.11/P7 公式配方库 → **★v6.79/§7-B16 升格为「函数资产库本体」**
│   │                    #      （KIND 无关的"函数段+参数+每段目标窗格"资产化；**不新建 store**）
│   │                    #      + 按 name upsert / touch+last_used(开机自动恢复) / 与 strategy_store 同源；
│   │                    #      + 来源 `source` 四值 market/backtest/**scan**/**hub** + `hub_migration` 迁移标记；
│   │                    #      + get_formula_store() 单例（页面/浮窗/总库共用，防"后保存覆盖先保存"）
│   ├── hub_assets.py    #     ★v6.79/§7-B16 总库**数据层助手**（零 Qt，横跨资产库 ⇄ M1 ⇄ M2M3）：
│   │                    #      find_by_content(内容命中，绝不按名猜) / upsert_asset(收编；同名不同内容
│   │                    #      ⇒ 后缀 ` ·M1`/` ·扫描` **绝不覆盖用户手存配方**) / ref_counts(引用计数，
│   │                    #      **动态算不落盘**) / stale_snapshot(快照时效 ⇒ 红线②) / delete_asset(只清
│   │                    #      **引用它**的那一处，引用方内联快照原样保留)
│   ├── hub_migration.py #     ★v6.79/§7-B16 一次性资产收编（幂等；`main.py` 启动 + 总库/浮窗兜底）：
│   │                    #      **三铁律** = 老档只有 `function` ⇒ **整体一段绝不按分号猜拆** /
│   │                    #      只增 `asset_id` 不删不改任何字段、坏条目跳过自己 / 跑 N 次 = 跑 1 次
│   ├── annotations.py   #     ★v6.10/P6 用户标注：KIND_*（trend/hline/vline/**fib**/**text**）
│   │                    #      + `(标的,周期,id)` 原子写 CRUD + DateAxis（日期↔bar序号映射，防漂移）
│   │                    #      + ★v6.12 period_key（周期键规范化：任何写法→daily/weekly/monthly）
│   │                    #      + FIB_RATIOS / fib_levels（档位是语义常量，渲染与导出同源）；零 Qt
│   └── watchlist_store.py#     ★v6.12/P8 自选股：增删/上下移/名称刷新 + 坏数据与重复项容忍
│                        #      （⚠ 与"花名册 market_symbols"是两回事：那是全市场名单）
└── ui/                  # 【表现层：只做展示，禁 SQL/爬虫】(见 §3)
    ├── main_window.py   #     JianMainWindow：6页装配 + 弹窗调度 + render_all_data + CSV导出 + 漏月告警
    │                    #      + ★v6.11/P7 配方互送传话筒（send_formula_to_backtest/market + switch_to）
    │                    #      + ★v1.43/§7-B11 **后台下载**：持有 `self.downloads`(DownloadHub) 与底部
    │                    #        `download_bar`、导航角标 `nav_badge`（角标是按钮子件 ⇒ 事件不冒泡，
    │                    #        btn_data 与角标**都要**装 eventFilter）、`show_download_queue()` 懒建面板、
    │                    #        `closeEvent` 退出守卫（队列非空 ⇒ 确认 + ★v6.71 `hub.shutdown(on_tick=…)`
    │                    #        **分片**等线程真结束；`_exiting` 重入闸门 + `_paint_stopping()` 刷
    │                    #        下载条上的「正在停止…」；超时则 hub 里摘 parent 兜底，§9-F①）
    ├── download_hub.py  # ★v1.43/§7-B11 **全局后台下载队列**（`QObject` 调度件，**不自造 QThread**，
    │                    #      只编排 `ui.workers.SyncWorker`）：`submit`（**串行 K=1**、同样清单去重）/
    │                    #      `cancel(单个或全部)` / `retry_failures` / **★v6.71 `continue_unfinished`**
    │                    #      （按“真没碰过”的清单续传，§9-F②）/ `snapshot`；信号 `jobs_changed/`
    │                    #      `job_progress/job_failed/job_finished/activity_changed` =
    │                    #      **进度唯一真源**（页面与弹窗只做投影）；★v6.70 `_ORPHAN_WORKERS` =
    │                    #      退出超时的 worker 挂处（摘 parent 后由模块级列表握住引用，防崩）。
    │                    #      ⚠ **★v6.71 / §4 拆件**：`DownloadJob`、任务状态常量、`hub_of`、
    │                    #      `SingleSyncGate` 已搬去下面的 `download_jobs.py`；
    │                    #      **★1.59：hub 的过渡 re-export 已撤 ⇒ 外部一律直连 `ui.download_jobs`**；
    │                    #      本文件只剩“排队 + 串行执行 + 广播”
    │                    #      + `is_busy_for` / `last_finished` / `_settle_activity`（取消后也要收角标）；
    │                    #      任务快照与回执文案仍只走 `abort_reason_text` + `failure_hint`
    ├── download_jobs.py # ★**v6.71 新增**（§4 体积债：从 `download_hub.py` 拆出，**纯搬家零行为改动**）：
    │                    #      任务状态常量与中文标签（唯一一套，别处不许再写状态字面量）+
    │                    #      `DownloadJob`（不可变参数 / 可变进度 / **回执文案唯一出口** /
    │                    #      `attempted()`、`rest_count()`=O(1) 标签用、`unprocessed()`=续传清单）+
    │                    #      `hub_of`（页面取队列的统一入口，拿不到 ⇒ None ⇒ 自然降级）+
    │                    #      `SingleSyncGate`（单只同步互斥的**唯一实现**：`blocked_by()` 问一句 /
    │                    #      `hold()` 幂等占位 / `release()` 可重复释放；四个调用点：`desk_data` /
    │                    #      `backtest_flow`（指数+个股两个 gate）/ `breadth_flow`）
    ├── workers.py       #     全 app 唯一的 QThread 定义处(v5.13)：ScanWorker(扫湖)/
    │                    #      SyncWorker(批量)/SingleSyncWorker(单只)/BacktestRunWorker(回测)/
    │                    #      ConstituentsWorker(成分股)/FuturesImportWorker(交割单)/
    │                    #      CrossSectionWorker(M2/M3：分块+进度+取消+job_id 回包)
    │                    #      + **JobGuard 竞态守卫**（只接受最新一次任务的回包，§9-O5）
    ├── widgets/         # ★1.59 新增 styles.py(**全站 QSS / 字体栈唯一定义处**：SPINBOX_QSS /
│                    #   combo·flat·outline·chip·segment·accord·recipe 全家族 / UI_FONT_STACK；
│                    #   custom_widgets 对其公开名做同名再导出)
│                    # custom_widgets.py(K线图元/NoWheel控件族/悬浮删除/数值控件工厂
    │                    #   + ★v1.42 **数值控件唯一工厂**：`SPIN_MIN_WIDTH=72` + `double_spin()/int_spin()`
    │                    #     （只给 minimumWidth、**绝不 setFixedWidth** —— 钉死宽度会把"0.6"截成"0"）
    │                    #   + ★v1.46 界面字体出口（§10-15 字体版权纪律）：**★1.59 起定义在 styles.py**：
    │                    #     `UI_FONT_STACK` / `UI_MONO_STACK` / `apply_ui_font()` / `ui_font_status()`
    │                    #     —— **禁止点名专有字体**（雅黑/宋体/Consolas）；**只"点菜"不"捆绑"**：
    │                    #     一款都没装 ⇒ 回落系统默认（不报错、不显方框）
    │                    #   + ★v1.43 `download_bar.py`（底部下载条：空闲 hide、长文案进 tooltip、
    │                    #     水平 Ignored 不撑窗 §11.5-73；文案全取 `DownloadJob`）与
    │                    #     `download_queue_panel.py`（**非模态**队列面板：任务表 + 只重试失败 /
    │                    #     复制失败清单 / 全部中断；不存任务数据，每次 `hub.snapshot()` 现取）
    │                    #   + ★v6.9 **复合控件完整 QSS 契约**：combo_qss()/date_edit_qss() 生成器
    │                    #     & 8 个具名常量 COMBO_QSS* / LINE_COMBO_QSS / DATEEDIT_QSS_WARN /
    │                    #     DIALOG_INPUT_QSS —— 全 app 唯一的控件样式来源，§10-9)
    │                    #   + ★v6.21/§7-B6 STEP 1 **表单构件与分段控件**：mini_label / hint_icon /
    │                    #     TAB_QSS_ON·OFF（自 `backtest_panes` 上收）+ segment_qss() /
    │                    #     segment_button_qss(position) / **SegmentedControl**（周期·复权用）
    │                    #     + STEP 3c chip 样式 CHIP_QSS_ON/OFF/CHIP_MORE_QSS)
    │                    #   / chip_mru.py(★v6.21/§7-B6 STEP 3c **工具行 chips 规则**（纯函数 72 行）：
    │                    #     候选池 / push_recent / normalize_recent / resolve_chips（已启用 ∪
    │                    #     最近前 3）/ hidden_keys（喂「＋ 更多」）)
    │                    #   / desk_*.py —— ★v6.22/§7-B6 STEP 6 **行情工作台拆出来的 9 个行为模块**
    │                    #     （统一约定：**状态留页面、行为搬模块 + 页面保留同名薄壳**；
    │                    #      页面 `ui/views/trading_desk.py` 1375 → **345**，只持状态与转发）：
    │                    #     · desk_layout.py(361：顶栏两行 + 左栏五页 + 图表区装配)
    │                    #     · desk_data.py(278：取数/周期/复权/分钟档位/口径回执)
    │                    #     · desk_layers.py(219：显示用行情 + 统一图层渲染 + 坐标轴 provider；
    │                    #         `SUB_PLOT_HEIGHT`/`DEFAULT_VISIBLE_BARS` 定义于此并由页面再导出)
    │                    #     · desk_panel.py(196：**图标轨 + 分页面板 + DeskPanelController**（切页/折起）；
    │                    #         IconRail 互斥图标轨 + DeskPanel 每页一个空容器；
    │                    #         与行情业务无关 ⇒ §9-U 其他页面收口可直接复用)
    │                    #     · desk_chips.py(161：工具行 chips 投影/回流，"最近使用优先")
    │                    #     · desk_formula.py(157：公式编辑/编译/资产化/互送)
    │                    #     · desk_annotations.py(128：画线工具交互 + 回执)
    │                    #     · desk_watch.py(67：自选股) · desk_readout.py(52：读数条文案)
    │                    #   / screenshot_gallery.py / yearly_review.py
    │                    #   / condition_gate.py(买卖条件组Gate)
    │                    #   / function_segments.py(多段函数编辑器，v6.8 支持每段附件控件)
    │                    #   / calendar_heatmap.py(Dashboard 每日净额日历热力图, C1)
    │                    #   / chart_style.py(★v5.13 收敛点 + v6.3 style_axis/CROSSHAIR + v6.4 对比度守卫
    │                    #        + v6.6 MA_SERIES/BOLL_LINE_COLOR —— 内置指标配色唯一来源)
    │                    #   / backtest_report.py(★v5.15 PNG 报告图渲染, 见 §7-A2)
    │                    #   / chart_pane.py(★P0 已建，v6.10 补 remove_annotation 与 add 成对)
    │                    #   / chart_host.py(★P2 已建，v6.8 承接行情页窗格)
    │                    #   / adaptive_axis.py(★v6.15/§7-B4 坐标轴自适应公共件：
    │                    #        compute_ticks/compute_text_ticks/slice_span（纯函数）
    │                    #        + attach_date_axis/follow_y/attach_all（信号挂接，幂等替换）
    │                    #        —— **全 app 唯一的刻度与量程来源**，禁止页面再手写 setTicks/setYRange)
    │                    #   / draw_overlay.py(★P3 已建，全 app 唯一叠层渲染器)
    │                    #   / indicator_panes.py(★v6.8 成交量/MACD 副图内容构建)
    │                    #   / chart_layers.py(★v6.7 图层公共件：内置指标→IR + 量级引导)
    │                    #   / annotation_items.py(★v6.25 **与类型无关**的图元小件：
    │                    #        `_ClickableText`(v6.13) + `_RegionBand`(v6.25，同样因"不发点击信号"
    │                    #        而必须子类) + 箭头头(角度按**场景坐标**算) + 档位虚线/标签
    │                    #        + `highlight()` 高亮唯一分发口（文字改字色/区间带改填充/其余改画笔）)
    │                    #   / annotation_decos.py(143 ★v6.25 **附属图元**：档位/标签/箭头/周期竖线/
    │                    #        测量文案 —— 都由主图元派生，主图元一动就按新锚点重建)
    │                    #   / annotation_shapes.py(296 ★v6.25 **画线类型规格表**：`ShapeSpec` 一种类型
    │                    #        一行 = 锚点数/画法/回读/默认落点/是否重建附属图元；`DRAWABLE_KINDS`
    │                    #        是"能画哪些"的**唯一事实来源**（与目录 `implemented` 双向断言）；
    │                    #        ★v6.29 §4 处置：`place_*`/`read_*`/上下文对象搬进
    │                    #        `annotation_layouts.py`（本文件 587 → 296，回到 400 线内）)
    │                    #   / annotation_layouts.py(360 ★v6.29 **落点 / 回读 / 规范化**：
    │                    #        `DrawCtx`/`PlaceCtx` 两个上下文 + `read_*`（图元→日期+价）+
    │                    #        `place_*`（新建默认锚点）+ 回归通道的 `reg_*`（拟合/夹边界/
    │                    #        规范化/贴回）；**只做坐标换算与算术**，不 import 规格表（防成环）)
    │                    #   / annotation_catalog.py(★v6.24 32 种目录：6 类/每类一色相/编号即快捷键；
    │                    #        v6.25 起 27 种 implemented=True，余 5 种仍标「待实现」但不静默)
    │                    #   / annotation_tiles.py(★v6.24 目录可视件：tile + 吸顶分类标题滚动区)
    │                    #   / annotation_draw_session.py(★v6.26/§7-B9 **绘制会话**（零业务）：
    │                    #        选类型 ⇒ 在图上依次点锚点 ⇒ 点够落库；橡皮筋预览**复用规格表**
    │                    #        （预览 == 落库后）；Esc/右键取消；**画完自动回浏览模式**（防手残）；
    │                    #        点到已有标注也算落点（绘制期临时让已有标注不吃鼠标）
    │                    #   / annotation_layer.py(★v6.10/P6 用户标注交互：画/选中/**逐个删除**；
    │                    #        v6.12 加 斐波那契(7 档附属图元随主图元同删) 与 文字(_ClickableText)；
    │                    #        v6.13 文字**可拖动**——pyqtgraph 覆写了 mouseMoveEvent 且不调父类，
    │                    #        故 ItemIsMovable 无效，必须自己实现 mousePress/Drag + 松手落盘；
    │                    #        ★v6.25 **不再认识任何具体画法**：只准备 `DrawCtx` 交给规格表；
    │                    #        ★v6.26 接管绘制会话的输入（场景点击/移动）+ `commit_draw` 落库
    │                    #        + "依赖视图"类型的缩放重算钩子（甘氏扇形/斐波弧，2% 节流）)
    │                    #   （★v6.79 已删 `formula_library.py` —— 旧配方库对话框生产零入口，
    │                    #     职责由「函数总库」浮窗 / A 页承担；详见下方 hub_*.py）
    │                    #   / backtest_panes.py(395 ★1.22 回测页五张编辑卡片：ƒ函数/⇄条件/📉大盘/🛡风控/
    │                    #        🎯成交（纯视图）+ **EditDrawer 右侧遮罩抽屉**（遮罩 + 页签 +
    │                    #        卡片堆叠）—— 样板 A 的 L3 层；含 mini_label/hint_icon/number_spin
    │                    #   / **scan_layout.py(327 M2 版式：L1 操作轴 / L2 摘要条 / L0 结果区 /
    │                    #        L3 抽屉两张卡「ƒ 筛选条件」「🎚 粗筛」（阈值⇄控件唯一换算处）)**
    │                    #   / **scan_flow.py(262 M2 运行流程：范围解析（自选/指数成分/全A）· 后台扫描
    │                    #        （CrossSectionWorker + JobGuard）· 进度回执 · **切日期零成本** · 跳行情)**
    │                    #   / **scan_result.py(137 M2 结果渲染：KPI 三态 + 有效样本 + 结果表 +
    │                    #        空态三选一动作；**非扫描基准日只显示状态，不拿旧快照冒充**)**
    │                    #        三个表单构件（全 app 唯一来源）。抽屉/遮罩与回测业务无关
    │                    #        ⇒ 其他页面可直接复用（§9-U）；**§7-B6 STEP 1 会把
    │                    #        mini_label/hint_icon + 页签 QSS 上收到 `custom_widgets.py`**
    │                    #        ✅ 已回到 400 线内（395，按 v6.16 口径不再标数字）)
    │                    #   / **breadth_*.py —— ★v6.38/§7-B1/B2 STEP 5 **M3 广度页拆出来的模块**
    │                    #     （同款约定：状态留页面、行为搬模块 + 页面保留同名薄壳）：
    │                    #     · breadth_layout.py：L1 操作轴 + L2 摘要条（**📋 统计项** 胶囊 + ⚡/⟳/▶）+
    │                    #         L0 结果区（**首次引导条 + 常驻 ⓘ** + 行区 `QScrollArea`）+ L3 抽屉**五张卡**
    │                    #         （ƒ/🎚/🌐 直接复用 `scan_layout` 同款；📈 展示 含**副图高度**；📋 统计项 为 ★1.73 新卡）
    │                    #     · breadth_flow.py：范围解析 / 扫描 / **⚡增量** / **⟳全量重算**（二次确认闸门）/
    │                    #         区间切片 / 指数补拉链（`_ensure_index`）/ ★1.73 **逐统计项取帧与切片** +
    │                    #         统计项增删改（add/remove/toggle/focus）+ 引导（`on_hint_dismissed`/`show_gates_help`）
    │                    # ★1.74 **三道闸**（`gate_verdicts` / `_sync_gate_bar` / `on_thresholds_changed`）
    │                    # ★1.76 **三视图与关系报告**（`current_view` / `relation_report` / `_refresh_views` / `on_export_png|csv`）
    │                    # ★1.77 **多方案**（`plan_field` / `plan_digest` / `item_uid` / `item_frame` / `outcome_for` /
    │                    # `scan_plan_queue` / `_run_queued_plan` / `on_import_item`）⇒ ⚠ **已拆**（见下两行）
    │                    #     · ★1.77 **breadth_plan_flow.py**（**mixin**，300）：多方案路由（`plan_field` / `plan_digest` / `item_uid` / `item_frame` / `outcome_for`）+ `scan_plan_queue` / `_run_queued_plan`（逐个补扫）+ 「＋ 从其他方案添加…」（`on_import_item`）
    │                    #     · ★1.77 **breadth_relation_flow.py**（**mixin**，182）：三视图切换（`current_view` / `on_view_changed` / `_refresh_views`）+ 关系报告（`relation_report`）+ 导出 PNG/CSV
    │                    #     · ★1.73 **breadth_rows.py**：**多行小图**（`BreadthRowsChart`）——
    │                    #         每统计项一行 = **柱（占比/家数）+ 5 周均线**；焦点行置顶 3 倍高；
    │                    #         底部指数副图**固定高度**（四图形：折线/面积/K线/美国线）；全行 x 联动 +
    │                    #         竖线贯穿 + 读数**统一一处**；`min_content_height()` 供行区滚动
    │                    #     · ★1.73 **breadth_items.py**：统计项面板（chip 列表 + 「＋ 添加」下拉 =
    │                    #         公式的可判定变量 + 👁/★/✕ + ★1.74 **三道闸徽标** + ★1.77「＋ **从其他方案添加…**」（只发请求，方案由流程问）+ 行内「来自方案：X」与「（不属于当前条件）」标记；**不持状态**，
    │                    #         真源在页面 `p._items`）
    │                    #     · ★1.76 **relation_chart.py**（150）：**事件对齐图**（每项一条均值路径 +
    │                    #         该项 ±1σ 漏斗带 + 0 处竖虚线；脚注写两个 n 与"样本不足"）·
    │                    #         **领先滞后图**（柱 + 峰值"领先/滞后 N 期"标注）
    │                    #     · ★1.76 **relation_card.py**（227）：**关系量化卡** —— ① 条件前向收益
    │                    #         （条件 vs 基线 + 差值染色）② 领先滞后图 ③ Rank IC（5/10/20 期）
    │                    #         ④ 置换检验 p；**常驻**"相关≠因果 + 幸存者偏差"；`rows_for_csv()`
    │                    #         = **屏幕上有什么就导什么**；导出按钮只发信号（落盘在 flow）
    │                    #     · ★1.75 **gate_hint.py**：三道闸"看得见"的三件 —— ① `verdict_badge`
    │                    #         （徽标：文案/颜色由判据给）② `GateHintBar`（结果区**闸条**：只在该页有
    │                    #         被禁项时出现；原因带数字 · 替代 · **真按钮**）③ `GateThresholdRow`
    │                    #         （`📈 展示` 卡里**就地可调**的三项阈值，写入走设置注册表 = 与设置页同源）
    │                    #     · breadth_chart.py：**只剩"显示选项目录"常量**（`CHART_TYPES`/`INDEX_STYLES`/
    │                    #         `DEFAULT_*`/`INDEX_COLOR`/`INDEX_OHLC_NEED`）——★1.73 图搬到 `breadth_rows.py`，
    │                    #         ★1.74 复核**已删掉旧 `BreadthChart` 整类**（含 `_BreadthTickAxis`/`RATIO_MAX_PAD`/
    │                    #         私有配色与重复的 `_INDEX_*`）；护栏 = 冒烟断言"本模块不许再定义任何类"
    │                    #     · breadth_result.py：空态/忙碌态（**图与滚动容器成对显隐**：`_show_chart`）)
    │                    #   / **readiness_flow.py(★v6.39 **就绪度体检 + 「⬆ 更新到最新交易日」的两页共用控制器**（D6：
    │                    #     「就绪度模型只有一份」）—— `start()` 后台体检 → 回执一行 + 缺口可见 →
    │                    #     `update_latest()` / `fill_missing()`（★v1.43：**提交给主窗口的下载队列**，
    │                    #     不再自持 SyncWorker；温柔抓取可中断 + >50 只二次确认）→ 复检；
    │                    #     页面进度条与回执 = **队列的投影**（只认自己那个 `job_id`）；
    │                    #     回调**绑定各自 scope**（旧范围迟到回包/进度一律丢弃，防覆盖新提示）；
    │                    #     `constituent_failure_text()` 成分股失败人话诊断唯一出口)
    │                    #   / **hub_*.py —— ★v6.79/§7-B16 **函数总库拆出来的 4 个模块**（同款约定：
    │                    #     状态留页面、行为搬模块；**只管资产不管运行** = 红线①）：
    │                    #     · hub_layout.py(251：双栏版式 = 左列表(318px) + 右「详情 ⇄ 编辑器」栈；
    │                    #         **只造容器 `self.root`、由页面 `addWidget` 挂进去** —— 别自己
    │                    #         再往页面上 `QLayout(page)`，§11.5-108 就是那次事故)
    │                    #     · hub_flow.py(257：刷新/筛选/选中/编辑/保存/删除分级/复制/全库体检/送 ↗)
    │                    #     · hub_editor.py(125：**全站唯一编辑面** —— 名称 + 函数段 + 默认窗格 +
    │                    #         参数 + `🔎 检测语法`（真引擎 `parse_program`，**不要求先填名称**）)
    │                    #     · formula_hub_panel.py(**统一浮窗 = 唯一非模态浮层范式** —— ★H7 起
    │                    #         **单列表**（不再分区）+ **页面内悬浮**（宿主 = 当前页，换页随页
    │                    #         收起）；标题栏可拖 + `hub_ui.offset` 位置记忆（`open` 已退役）)
    │                    #     · hub_float_list.py(★H7 **浮窗的统一列表**：本页方案 + 函数资产并在一处、
    │                    #         行带类型徽标、**双击即用**；列表 ⇄ 紧凑编辑两态 + 「💾 存当前函数」；
    │                    #         行画法/编辑器/保存/删除确认与 A 页**共用**。原名 hub_float_fn.py 已退役)
    │                    #     · hub_latest.py(H4 公共件「总库有更新版」的提示 + 显式更新；
    │                    #         **M1 与 M2·M3 共用一份**，`asset_texts` 的调用只许出现在它的
    │                    #         `apply()` 里 —— 源码级护栏钉死"载入路径不读资产内容")
    │                    #     · 列表行画法 = hub_layout.`build_asset_row` / `asset_row_meta`
    │                    #         （**A 页与浮窗共用一份** —— 样式分叉 = 用户看不出是同一个库）
    │                    #   / backtest_summary_bar.py(126 ★1.22 摘要条；★v6.79 多一个**默认隐藏**的
    │                    #       「⤒ 用最新版」= H4 显式更新动作，**不是新常驻行**)
    │                    #   / backtest_result.py(432 ★1.22 结果区（L0 主角）：KPI 四卡 + K线控制行 +
    │                    #        4 个结果页签（净值曲线 / K线买卖点+公式叠层 / 策略对比 / 成交明细）
    │                    #        + 全部图表渲染与日期轴·量程自适应；`_df`/`_draws` 由页面每次显式喂入
    │                    #        ⚠ 已越 400 线：再长就按「图表渲染 / KPI+表格」再切一刀)
    │                    #   / backtest_flow.py(304 ★1.22 运行流程：发起前校验+**发起瞬间定格参数快照** /
    │                    #        数据就绪链（先指数后个股，缺数据走 SingleSyncWorker）/ 在真实行情上求值
    │                    #        +拼指数门控列 / 交 BacktestRunWorker 算 / 结果落地 + 归档。**状态全留页面**)
    │                    #   / backtest_strategy.py(194 ★1.22 策略库桥接：快照打包·还原·存删·归档·对比；
    │                    #        同上，状态（store / _active_strategy_id / 各控件）留在页面)
    │                    #   / backtest_summary_bar.py(★1.22 配置摘要条：一行 chips = 当前配置状态 + 入口，
    │                    #        右端承载运行回执与「▶ 开始回测」—— 样板 A 的 L2 层)
    │                    #   / backtest_export.py(★1.22 结果导出：compose_result_csv 纯函数 +
    │                    #        build_daily_series(§7-A2 逐日净值+买卖点共同源) + CSV/PNG 入口)
    │                    #   / backtest_xlsx.py(★v1.36 §7-A2：openpyxl 内嵌净值曲线图+买卖点，
    │                    #        _build_workbook 与存盘解耦)
    │                    #   / **backtest_history_ui.py(★v1.46/§7-B12 P8 运行历史版式/渲染（重做**）：
    │                    #        过滤条 `HistoryFilterBar`(过滤轴标题随 kind：标的/范围) /
    │                    #        `HistoryTable`(**列由 `history_kinds` 声明表给**；按 id 选中；
    │                    #        数字着色走 `_SignedValueDelegate` —— 选中行不叠色；列宽策略 =
    │                    #        每 kind 只测一次宽 + stretch 列吃剩余) /
    │                    #        `MiniEquityChart`(M1 专用净值+买卖点散点；⚠ 方法名不能叫 `plot`；
    │                    #        ★v1.46 外套白底+浅边框+圆角卡 `chart_card`=样板 `.minichart`，
    │                    #        ⚠ 显隐要**连卡一起**，只隐藏 chart 会留空框) /
    │                    #        `ScanStatBar`(★新：M2/M3 专用**四态占比条** + 图例) /
    │                    #        `SectionCard`(★新：带标题小节，条件=深底等宽代码块 + 复制) /
    │                    #        `HistoryPreviewPane`(M1 胶囊+迷你图+参数 / M2·M3 占比条+条件全文；
    │                    #        **钉底动作行走 `FlowHost` 自动换行**、删除隔离到最右) /
    │                    #        `HistorySettingsBar`(自动存档开关 + 回执 + 上限只读))
    │                    #   / **history_kinds.py(★v1.46 新：kind 声明式注册表**：
    │                    #        `ColumnSpec`(标题/取值/对齐/着色/stretch) + `KindSpec`(列/过滤轴/
    │                    #        动作集)，`KIND_SPECS` 一行一种 kind ⇒ 列表·预览·动作层 `if kind` 归零；
    │                    #        ★v6.64：`_ACTIONS_SCAN` **既无「载入查看」也无「送行情页」**
    │                    #        —— 统计口径不针对个股，用户拍板撤销前者之外也撤后者)
    │                    #   / review_*.py —— ★1.26/§9-U+§9-L **复盘页拆出来的 5 个模块**
    │                    #     （同款约定：状态留页面、行为搬模块 + 页面保留同名薄壳）：
    │                    #     · review_layout.py(310：两行操作轴 + 宏观/微观**可拖竖向分栏** +
    │                    #         孤儿补录条 + 编辑卡；分栏高度记 `review_ui.v_sizes`)
    │                    #     · review_charts.py(244：日历热力图 / 月度净值+资金K线 / 持仓时长)
    │                    #     · review_playback.py(238：交易回放双点锚定 + 单点降级 + 数据缺口提示)
    │                    #     · review_editor.py(310：当日清单 / 详情头 / 复盘保存 / 孤儿缝合)
    │                    #     · review_flow.py(197：月年切换 / 五个筛选 / 时间跳转 / 视图刷新)
    ├── dialogs/         # import_futures / manual_entry / list_manager
    │                    #   / bulk_download(469 批量预下载：v6.10 成分股改走同步门面；
    │                    #     ★v1.43 **非模态 + 任务交 `main_win.downloads`**（旧版模态冻屏且
    │                    #     `SyncWorker(parent=弹窗)` ⇒ 关窗必须硬等；现在弹窗只是参数页 + 一个投影）
    │                    #   / formula_overlay.py(★v6.7 行情页公式编辑器：每段目标窗格+示例模板)
    │                    #   / fill_model_help.py(★v6.17 成交模型用户教学弹窗：三档口径 + T+1
    │                    #        用一套固定价格数字讲差别；**只读不写**，不改任何配置)
    └── views/           # dashboard / records
                         #   / review(✅ 1.26 · §9-U 收口 + §9-L 拆分收官：**1067 → 173**，
                        #        月/年双模态 + 交易回放 + 资金K线 + 截图画廊；
                        #        行为分居 5 个 `ui/widgets/review_*.py`，本文件只持状态 + 同名薄壳；
                        #        宏观(日历·图表)/微观(清单·编辑) 改为**可拖竖向分栏**并记住上次)
                         #   / trading_desk(**499** ★v6.12/P8 行情工作台——旧 market.py 661 已删除；
                         #        ✅ **1.23 版式收口收官（§7-B6 STEP 0–6）**：顶栏两行（周期/复权分段控件
                         #        + 分钟档位 + "最近使用优先" chips）+ 图标轨/五页分页面板/可折起
                         #        + 图表常驻读数条；**1375 → 345 → 499**（行为分居 `ui/widgets/desk_*.py`，
                         #        本文件只持状态 + 同名薄壳，既有断言零改动）)
                         #   / backtest_module + backtest(787 ✅ 1.22 拆分收官：编辑卡片+抽屉 / 摘要条 /
                         #         结果区 / 导出 / 运行流程 / 策略库 六块各归其位，本页只做装配与接线；
                         #         ★v1.37 §7-A4 又加：预览横幅(`_preview_bar`)/`exit_preview`/
                         #         `save_to_history`，并把「运行历史」接成第 4 子页)
                         #   / **backtest_history(★v1.46/§7-B12 P8 运行历史（重做）**——薄壳：
                         #         状态 + 接线 + **把 kind 声明表翻译成界面**；版式/渲染分居
                         #         `ui/widgets/backtest_history_ui.py`，kind 差异分居
                         #         `ui/widgets/history_kinds.py`，存档读写分居
                         #         `data/backtest_archive.py`；pin 走**就地更新一行**以保住选中；
                         #         ⚠ 三个动作入口（载入查看/送行情/重跑）**各自校验 kind**，
                         #         不依赖按钮灰（旧版只靠 `setEnabled(False)`）；搜索防抖 220ms）
                         #   / **scan_view(164 ★v6.37/§7-B1/B2 STEP 4：M2 全市场筛选页**——状态全在页面
                         #         + 同名薄壳；版式/流程/渲染分居 `ui/widgets/scan_layout|flow|result`)
                         #   / **breadth_view(197 ★v6.38/§7-B1/B2 STEP 5：M3 广度统计页**——状态全在页面
                         #         + 同名薄壳；版式/流程/空态/图表分居 `ui/widgets/breadth_layout|flow|
                         #         result|chart`；与 M2 共用内核 + 会话缓存，一个引擎两种视图)
                         #   / **formula_hub(115 ★v6.79/§7-B16：ƒ 函数总库 A 管理台页**——左轨第 6 项
                         #         （📐回测 与 🗄数据管理 之间）；状态全在页面 + 同名薄壳；
                         #         版式/行为/编辑器分居 `ui/widgets/hub_layout|flow|editor`；
                         #         「浮窗 / 三页载入 / 送到各页」的**路由统一在主窗口**
                         #         （`load_into_current` / `send_asset_to_page`），页面之间不互相 import)
                         #   / data_manager(506 🗄数据管理, v5.8；★v1.43 同步类动作一律**提交后台队列**，
                         #     不再 `_set_busy` 锁住整页按钮；完成时 `_on_hub_finished` 刷清单，
                         #     不在前台则记 `_pending_rescan` 等 `showEvent` 补刷)
```


## 我要改 X，该动哪个文件（v6.70 从 `docs/RULES.md` §11.4 搬入 · 全表，含纪律与断言位置）

> `docs/RULES.md` §11.4 只留「一句话版」速查；**要改哪、纪律钉在哪、哪个断言守着**看这张全表。
> 逐文件「谁干什么」见本文件上面的目录树。

---

| 想改的东西 | 落点 |
|---|---|
| 加一个统计指标 | `core/analyzer.py`（加 key）→ `ui/views/dashboard.py`（加一行 `metric_keys`） |
| 改交割单解析/缝合规则 | `data/data_feed.py`（纯函数，改完务必验"分批导入 ≡ 一次性导入"） |
| 加一个公式函数 | `core/formula/runtime.py`：`FUNCTIONS` 注册 + `ARITY` 声明元数 |
| 改回测撮合/风控 | `core/backtest.py`（`_run_on_signals` 是纯函数，好测） |
| 改**成交时点 / T+1 / 条件单触发** | **`core/backtest.py` 一处**（v6.17 · §7-B5）：三档常量 `FILL_*` + `FILL_MODE_LABELS` + `normalize_fill` + `fill_summary`；T+1 闸门、`max_bars` 顺延、**同根不重建仓**都在 `_run_on_signals` 内。UI 行 = `ui/views/backtest.py` 的「🎯 成交模型」（`_fill_config`/`_apply_fill_config`）。⚠ **别在页面里重算口径**，也别绕过 `normalize_fill` 自己拼默认值 |
| 改**成交模型的用户可见文案**（含术语翻译） | ① 下拉/行内说明 = **`core.backtest.FILL_MODE_LABELS` + `fill_mode_oneliner`**（唯一来源，页面不许另写）；② 留档文案 = `fill_summary`（写进 CSV/PNG）；③ **教学弹窗** = `ui/dialogs/fill_model_help.py`。⚠ 界面文案**不许**出现"跳 / 当根 / K线 / 条件单"当唯一解释（§10-10 / §11.5-22），术语只能进 tooltip 与弹窗 |
| 加一个技术指标（画图用，非公式） | `core/indicators.py`：`REGISTRY` + `OUTPUTS` |
| 加一个数据湖 zone | `data/market_db.py` 的 `self.zones` 字典 |
| 加一个用户偏好 | `core/preferences.py`：`DEFAULTS` 加 key 即可 |
| 改数值控件外观 | `ui/widgets/styles.py` 的 `SPINBOX_QSS`（**唯一可改点**，勿就地写 QSS，§10-9；`custom_widgets` 同名再导出） |
| 改数值控件**宽度/步长**（截字、箭头热区） | **`custom_widgets.SPIN_MIN_WIDTH` + `double_spin()` / `int_spin()` 唯一工厂**（v1.42/§10-9）：只给 `minimumWidth`、**绝不 `setFixedWidth`**（钉死宽度会把"0.6"截成"0"，真实事故）。步长跟小数位自适应；要特殊步长用 `step=` 参数，**不要回退到就地钉宽度**；有源码级断言盯着 `setFixedWidth(64)` |
| 改**界面字体 / 字号 / 等宽（代码块）字体** | **`ui/widgets/styles.py` 一处**（v1.46/1.47 上收 · **★1.59 拆到 styles** · **§10-15 字体版权纪律**）：`UI_FONT_STACK` / `UI_MONO_STACK` / `apply_ui_font(widget)` / `ui_painter_font(pt)` / `mono_font_css()` / `ui_font_status()`。**禁止**在页面 QSS 或 `QFont` 里写字体族字面量，**尤其禁止专有字体名**（雅黑 / 宋体 / Consolas / Arial）；本机实际用上哪一款看启动日志（有源码级断言扫全 `ui/` 守门） |
| 改**后台下载 / 队列 / 进度呈现**（v1.43/§7-B11） | 任务与调度 = **`ui/download_hub.py`（唯一真源）**：串行 K=1、去重入队（键含 `min_date`/档力度）、`cancel/retry_failures`、**`continue_unfinished`（★v6.71 续传真没碰过的那批）**、退出 `shutdown(on_tick=…)`；**任务的形状与文案 = `ui/download_jobs.py`（★v6.71 拆出）**；底部条 = `ui/widgets/download_bar.py`；队列面板 = `ui/widgets/download_queue_panel.py`（非模态）；主窗口接线 = `main_window.py` 的 `self.downloads` / `show_download_queue()` / `closeEvent`。**⚠ 弹窗与页面不得自己持有 `SyncWorker`**（进度一律订阅 `job_progress/job_finished` 做投影）；**⚠ 测前必须把 `download_hub.SyncWorker` 打桩为不 `start()`**（否则跑测试=真下载，写脏数据湖并撞 §11.5-79） |
| 改**单只同步与批量下载的互斥**（v1.43 收口） | **`ui/download_jobs.py` 的 `SingleSyncGate`（唯一实现，别再手写 `note_single/release_single`；★v6.71 从 hub 拆出；★1.59 起 hub 不再再导出 ⇒ **直连本模块**）**：`blocked_by(sym, zone)` 问一句 → `hold(sym, zone)` 占位（幂等）→ `release()` 释放（可重复调）。四个调用点：`desk_data.py` / `backtest_flow.py`（指数 + 个股两个 gate）/ `breadth_flow.py`。⚠ 漏释放 = 该标的**永久**被判"有人在抓"（界面上看不出原因），`smoke_pages_overlay` 有源码级断言钉住"只有 hub 里能出现 `note_single(`" |
| 改回测区间档位 | `ui/views/backtest.py` 的 `_PRESET_ORDER` + `_date_from_preset`（含 2016 下沿） |
| 改 Dashboard 日历热力图 | `ui/widgets/calendar_heatmap.py`（纯手绘控件）+ `dashboard.py` 的 `_prepare_calendar` / `_render_calendar` |
| 增删/清理数据湖缓存 | 原语在 `data/market_db.py`；页面在 `ui/views/data_manager.py`（⚠ 删完要 `_rescan` 刷新） |
| 改行情同步/抓取节流 | `data/sync_service.py`（增量合并 + `ThrottlePolicy` 都在这里，**勿在 UI 里另起炉灶**） |
| 改**失败原因分类 / 失败文案** | **`data/sync_service.py` 一处**（v1.38/§7-E2）：`_classify_error`（⚠ **先判 `looks_like_proxy_error` 文本指纹、再退回 isinstance** —— `requests.ProxyError` 也是 `OSError` 子类）+ `short_fetch_reason` / `friendly_fetch_message` / `friendly_constituent_message` 三出口 + `abort_reason_text`（批量中断原因，**三消费方共用**）。⚠ 文案里**不许写死本机端口/proxy 术语当唯一解释**（§10-10），有断言钉着 |
| 改**代理全灭时的停手时机** | `ThrottlePolicy.proxy_circuit_breaker`（默认 **3**，与通用 `circuit_breaker=12` 分开，v1.38/§7-E2）+ `ui/workers.py: SyncWorker.run` 的 `consecutive_proxy` 计数与 `aborted_by` 回传 |
| 改**数据湖里允许存在哪些列** | ★1.78 起**两处配套**：**声明** = `data/lake_schema.py`（列合约：required/optional/forbidden + `KNOWN_UNSUPPORTED`；下游唯一入口 `split_columns()`）· **落盘白名单** = `data/akshare_feed.py: DAILY_KEEP_COLUMNS`（两者有**交叉一致断言**，改一处必看另一处）（v1.39/§7-E3）—— `_normalize_ohlcv` 末尾 apply-if-present 裁列。⚠ **要加列先想清楚**：下游要读的列必须在这里登记，否则 **M2/M3 的相应筛选会静默失效**（`smoke_chart` 有"白名单 ⊇ 内核所需列"的交叉断言钉着）；⚠ 各分区列集合本来就不同（`index_daily` 无 `amount`、`kline_min` 无 `symbol`）⇒ 只能"只减不增"，**别 require** |
| 改日线收盘定稿判据 | **`data/sync_service.py` 一处**（v6.46 / §7-B10）：`DAILY_SETTLE_HHMM` + `is_daily_bar_settled`（纯函数）+ `_drop_unsettled_tail`（`refresh_one` 落盘前对 `DAILY_ZONES` 裁尾）。M1/M2/M3 一律复用，**别在页面另写一套“今天算不算数”** |
| 改“最近交易日”/交易日历 | **`data/trade_calendar.py`（v6.46 / §7-B10）**：`load_or_fetch`（当日 JSON 缓存 `~/.jian_data/trade_calendar.json` + 失败回退）/ `latest_settled_trading_day`（日历 ∩ 定稿判据）。接口细节在 `data/akshare_feed.py:fetch_trade_calendar`；UI 取数只走 `ui/workers.py:CalendarWorker` |
| 改 M1 回测区间默认终点/滞后补 | `ui/views/backtest.py`（`date_end` 默认 + `lbl_range_note` 回执行 + 构页时 `flow.start_calendar_fetch()`）+ `ui/widgets/backtest_flow.py`（`_on_calendar` 精修默认终点 / `_prepare_stock_then_run` 滞后自动补 / `_apply_end_date_receipt` 补不到回退+回执）。⚠ **控件名 `date_end`/`date_start`/`cmb_range_preset` 不能改**（迁移护栏）；状态仍留在页面 |
| 给页面加后台任务 | `ui/workers.py` —— 全 app 唯一 QThread 定义处（Scan/Sync/SingleSync/BacktestRun/Constituents/FuturesImport/**CrossSection / Readiness / Calendar 九个 Worker**），**禁止页面自造线程类**（§9-O2）。⚠ **"发起新任务 ⇒ 旧回包作废"一律用公共件 `JobGuard`**（`next()` 取号 / `accept(id)` 判定），别再各写一个 `_token` 计数器（§9-O5 / §11.5-11） |
| 改版本号 | **三处同批同步（§9-A v6.16 新纪律）**：git commit message 首词 · `config/settings.py` 的 `APP_VERSION` · 仓库根 `version.json`。取值 = 上次 push 的版本 **+0.01**（形如 `1.20` → `1.21`）。**备注写法照 1.12–1.33**（首词 + 2–4 个短词组、≤40 字、禁套话，§9-A 末条 / §11.5-97） |
| 回测页 UI / 版式 | `ui/views/backtest.py`（**787 行**，1.22 拆分收官）。**版式 = 样板 A**：工具栏行 → 摘要条 → 区间行 → **配置抽屉（覆盖层）** → 结果区。**加新的配置项一律「摘要条 chip + 抽屉内一张卡片」，不许在结果区上方新起常驻行、不许用"就地展开"**（§10-14）；卡片与抽屉改 `backtest_panes.py`，摘要条改 `backtest_summary_bar.py`，结果区改 `backtest_result.py`，导出改 `backtest_export.py` |
| 回测页「运行流程」 | `ui/widgets/backtest_flow.py`（`BacktestFlow`）：选标的 / 数据就绪链 / 求值 / 后台计算 / 结果落地。⚠ **状态全在页面**（`_pending_*` / `_last_*` / 线程句柄），改它别在模块里存状态 |
| 回测页「策略库」 | `ui/widgets/backtest_strategy.py`（`StrategyBridge`）：快照打包 / 还原 / 存删 / 归档 / 对比；`store` 与 `_active_strategy_id` 仍在页面 |
| 回测页「抽屉开合/记忆」 | `_open_pane(key)`（None = 关闭）+ `_layout_overlay()`（覆盖层几何，`resizeEvent` 重算）+ `preferences` 键 `backtest_ui`（`{"pane":..., "last":...}`）；`_refresh_summary()` 是"控件状态 → 胶囊文案"的唯一汇总点 |
| 行情工作台页面 UI / 公式叠加 / 自选 / 周期 / 画线工具栏 | `ui/views/trading_desk.py`（⚠ **898 行，P8 新页；旧 `market.py` 已删除，别再"找回"它**）+ 编辑器 `ui/dialogs/formula_overlay.py` |
| 自选股（增删/排序/名称） | `data/watchlist_store.py` —— 顺序 = 用户关注顺序；`update_name()` 在花名册刷新后同步名称（旧名不当真相）。⚠ 与"花名册 `market_symbols`（全市场）"是两回事 |
| **花名册（全市场代码↔名称）同步** | **`data/roster_sync.sync_roster()` = 唯一门面**（交易所官方源 + **数量安全闸** `<3000` 拒绝覆写；与运维脚本同门面）；`scripts/sync_roster.py` = 薄壳；app 内一键 = `ui/workers.RosterSyncWorker` + 行情页空态引导（§11.5-125）；改标的搜索/直通口径 = `ui/widgets/symbol_pick.py`（**纯函数 `decide_keyword` 四态**，各页共用） |
| 行情周期（日/周/月） | `core/utils.resample_ohlcv`（纯本地聚合，列名与日线一致 ⇒ 下游零改动）。**纪律：指标必须在聚合之后算**，否则"周线 MA5"会变成"日线 MA5 被抽样" |
| 行情复权（前复权/不复权） | **`data/sync_service.zone_for_adjust(adjust)`** → 分区（`kline_daily` / `kline_daily_raw`）+ `ADJUST_QFQ/NONE` + `adjust_label`。**页面禁止自己拼分区名**（§11.5-19）。⚠ 想加第三种口径（如后复权）= 加一个常量 + 一个分区，**不要**在原分区里加列 |
| 抓取时的复权口径 | `akshare_feed` 的 `adjust` 参数，必须**透传到新浪与东财两个源**（`fetch_a_share_daily` 内部两个分支都用同一个 `adjust`）—— 否则主源失败降级时会**静默换一种复权**，这是最阴的数据事故 |
| 让图元"跟着鼠标走"（pyqtgraph） | `ItemIsMovable` **不管用**：pyqtgraph 覆写了 `mouseMoveEvent` 且不调父类实现，Qt 内建移动逻辑根本不执行。必须自己实现 `mousePressEvent`（记起点）→ `mouseDragEvent`（按 `scenePos − buttonDownScenePos` 改坐标）→ **`isFinish()` 时才回调落盘**。参考 `annotation_layer._ClickableText` |
| **加 / 改一种画线类型**（★v6.25 改版） | ① `data/annotations.py`：加 `KIND_*` + `KIND_LABELS` + `REQUIRED_POINTS`（+ 若有序语义常量，像 `FIB_RATIOS`/`PERCENT_RATIOS` 一样放模型层）；② **`ui/widgets/annotation_shapes.py` 的 `SHAPES` 加一行 `ShapeSpec`**（画法 / 回读 / 默认落点 / 是否重建附属图元）—— **这是唯一必要条件**；③ 若需要附属图元（档位/标签/箭头），在 `annotation_decos.py` 加一个 `deco_*`；图元小件放 `annotation_items.py`；④ `annotation_catalog.py` 的 `implemented` 翻 True（**双向断言**钉着，漏改立刻红）；⑤ ⚠ **`annotation_layer.py` 不用改**（它不认识具体画法）；⑥ 附属图元由层统一登记 `_extras`，随主图元一起删 |
| 标注的"周期键" | `data/annotations.period_key()`（任何写法 → `daily`/`weekly`/`monthly`）；页面只管传 `'D'/'W'/'M'`。**别绕过它直接拼字符串**（§11.5-19） |
| 内置指标 → 绘图 IR / "该放主图还是副图" | **`ui/widgets/chart_layers.py`**（v6.7）：`builtin_indicator_layers()` / `layer_value_range()` / `scale_mismatch_hint()`。**别在页面里自己算**（页面只留开关与窗格编排） |
| 多段函数编辑器（含"段"的增删） | **`ui/widgets/function_segments.py`** —— 回测页与行情页公式编辑器**共用**；⚠ 改它前请读 §11.5-15（删控件必须 `setParent(None)`；容器给多余高度时必须有可伸缩子控件） |
| 复盘页 UI | `ui/views/review.py`（**173 行**，1.26 拆分后只做装配与转发）；行为落 `ui/widgets/review_*.py`：`review_layout`(版式/可拖竖分栏) / `review_charts`(日历·月度·时长) / `review_playback`(交易回放) / `review_editor`(清单·编辑·孤儿缝合) / `review_flow`(筛选·导航·视图刷新) |
| M2/M3 新子页 | **均已落地**：M2 = `ui/views/scan_view.py`（164 行）+ `ui/widgets/scan_layout|flow|result.py`（★v6.86 起**第 3 页签**）；M3 = `ui/views/breadth_view.py`（197 行）+ `ui/widgets/breadth_layout|flow|result|chart.py`（★第 4 页签）。**共用** `core/cross_section` / `data/scan_store`（含 ⚡增量）/ `ui/workers.CrossSectionWorker` · ★1.83 **子页签名 = 单股回测 / 全市场筛选 / 广度统计**（禁用内部简称 M1/M2/M3；**kind 值** `'M1'` 等是落盘数据，**不许改**；冒烟有 0 处扫描护栏） |
| 🧪 参数研究页（B15 MVP） | 页面 = **`ui/views/param_sweep.py`**（**583 行**⚠ §4 已登记拆法；子页签 index 1，M1/M2 之间——用户定）。左栏表单 = `ui/widgets/sweep_form.py`（**394 行**：306px 定宽白卡 + 46px 折叠竖条 + 步号徽标，★v6.86 视觉返工后形态）；图表 = `ui/widgets/sweep_chart.py`（时间轴/散点/热力图/分布 + 图例 chips）；编排（两段流程 / 红线①确认闸 / 统计装配 / 存快照）在页面。**依赖**：`core/sweep_plan`（网格闸门）→ `core/param_sweep`（逐组回测）→ `core/sweep_stats`（IC/邻域/PBO 唯一真源）→ `data/sweep_archive`（快照 + OOS 计数器）；切块 = `core/index_regimes` + 缓存 `index_regimes.json`。**改统计口径 → `core/sweep_stats` 一处**；改网格护栏 → `sweep_plan`；worker = `ui/workers.ParamSweepWorker`（stage 两段式） · ★1.79 **成交成本卡 = `ui/widgets/sweep_cost.py`**（300：口径 + **三档佣金可调且记住** + 「▶ 跑成本敏感性」（跑时按钮灭、状态行报"第 k/3 档"）+ 逐档年化结果区；成本逻辑 `_run_cost` / `_on_cost_finished` / `set_cost_sensitivity` / `top_candidate_keys` 也在这） · ★1.79 **快照 A/B 对比 = `ui/widgets/sweep_compare.py`**（152：`compare_snapshots` 纯函数 + 并排视图；**只读**不重跑；禁词 `COMPARE_FORBIDDEN` 守红线②） · ★1.81 **回测佣金唯一口径** = `core/backtest.commission_rate_from_prefs()`（设置项 `backtest.commission_um`，`where=backtest_prefs.commission_um`；M1 摘要条 / 参数研究结论条 / 运行历史 / 存档 `commission` 字段 / 成本卡三档默认全走它） · ★1.82 **三档进度累进**（`sweep_cost._on_cost_progress`，分母=档数×每档组数） · `param_sweep` **470→387**：`_build_study` / `_experiment_signature` / `_refresh_run_enabled` 已搬 `sweep_input.py`（源码级断言要看两件） |
| M3 广度页（折线 / 指数副图 / 增量 / 重算） | 页面 = `ui/views/breadth_view.py`（状态 + 同名薄壳）。**版式** `breadth_layout.py`（ƒ/🎚 两卡**直接复用 `scan_layout`**；`BreadthDisplayPane` = 平滑/占比/指数）；**流程** `breadth_flow.py`（`_start_worker` 统一入口：`force` / `incremental` 两开关；`_ensure_index` 指数补拉链）；**图表** ★1.73 起 = `breadth_rows.py`（`BreadthRowsChart`：**每统计项一行**（柱 + 均线）+ 底部指数副图 + ★1.76 三视图（多行小图 / 事件对齐 / 关系卡）+ ★1.77 色带；`breadth_chart.py` 只剩"显示选项目录"常量 —— **别在页面手写 addPlot/setTicks**）。**⚡增量的矩阵续接在 `data/scan_store.py`**（`find_base` + `merge_tail`），改它必跑 `smoke_chart` 的「STEP 5」段 · ★1.82 **闸条可手动收起**（`gate_hint.GateHintBar.btn_close` = ✕ → `dismissed` 信号 → `breadth_flow.on_gate_dismissed`；记忆 = `breadth_ui.gate_dismissed_sig`，被拦项变了/消失后再出现会重提） |
| 🧺 **组合页**（★1.84 立项 · ★1.85 **P0+P1 已落地** · 一级页面） | 规格 = **`docs/plans/done/PORTFOLIO.md`**：页面 `ui/views/portfolio_view.py`（待建）· 存储 `data/portfolio_store.py` · 统计 `core/portfolio_stats.py` · **成分来源 = 行情页自选股组（只读复用）** · 图表走 `chart_host` · 佣金走 1.81 全局口径 · B15 池化改为"选组合" · ★1.85 P0 实建：`data/portfolio_store.py`（原子写/只存组名引用）· `ui/views/portfolio_view.py`（列表/空态/导入/保存重载；净值与持仓留 P1）· `main_window` 主导航改**按身份路由**（`_PAGES` + `switch_to`） · ★1.85 **P1**：`core/portfolio_stats.py`（加权净值/月度再平衡/回撤/年化，纯函数）· 净值卡（`ChartHost`，组合 vs 基准）· 持仓表（成本=基期收盘）· **缺一只就不画线**（不用剩余权重冒充） |
| 就绪度体检 / 更新到最新（M2/M3 共用） | 内核 = **`data/readiness.py`**（`probe_readiness` 只读 footer 四分类 + `latest` + `summary_line`/`gap_preview`/`detail_text` + **v6.47 `format_stale`** 滞后文案；**别在页面另写“有没有数据”的判断**）；线程 = `ui/workers.py:ReadinessWorker`（第 8 个）/ `CalendarWorker`（第 9 个，滞后判据）；编排 = **`ui/widgets/readiness_flow.py:ReadinessFlow`**（两页共用：自动体检、**v6.47 一键「⬆ 更新到最新」`update_latest` 与“补齐缺失”合并（整批当前范围增量，共用 `_launch_sync`；`fill_missing` 保留但退位次级）**、`start_calendar_fetch` 挂日历→`trading_target`、滞后用 `trading_days_between`、M2 `_calibrate_asof_date` 抬升上限+`lbl_asof_hint` 回显、**回调绑定各自 scope** —— 改它必跑 `smoke_pages_overlay` 的「STEP 6」段）；成分股失败文案唯一出口 = `constituent_failure_text()`；「全市场扫描就绪」预设 = `bulk_download._apply_scan_ready_preset` |
| 全市场筛选页（M2） | `ui/views/scan_view.py`（状态 + 同名薄壳）。**版式** `scan_layout.py`（阈值⇄控件的**唯一换算处**在 `ScanFilterPane`，界面亿元/% ⇄ 内核元/小数）；**流程** `scan_flow.py`（范围解析 / 后台扫描 / 切日期零成本）；**渲染** `scan_result.py`（KPI 三态 + 结果表） |
| 改摘要条 chip / 摘要条动作按钮（★1.64 收编） | **chip = `ui/widgets/summary_chip.py`**（`CHIP_STATES` / `chip_qss()` / `build_chip()` / `set_chip_state()` —— 唯一来源）；**主操作 = `styles.SUMMARY_RUN_QSS`**、**次级 = `styles.SUMMARY_GHOST_QSS`**。⚠ M1/M2/M3 **一律引用**：不许再在页面里 `setStyleSheet(CHIP_QSS_ON)`（恒绿假状态）或自写一份蓝色实心按钮（`smoke_pages_overlay` §1.65 有**源码级**断言钉住）。行情页工具行那族 chip（`desk_chips` + MRU 规则）**不在收编范围**（形状用途不同） |
| M2/M3 的**配置抽屉与摘要条胶囊**（★1.64） | 抽屉卡 = `ScanFormulaPane`(fn) / `ScanFilterPane`(filter) / `BreadthDisplayPane`(display) / **`ScanScopePane`(scope，「🌐 统计范围」，M2/M3 **共用同一张卡类**)**；胶囊点开 = `p.open_pane(key)`（再点同一个 = 收起），**高亮**由 `scan_flow.sync_chip_states()` / `breadth_flow.sync_chip_states()` 写（页面 `open_pane` 调用）。⚠ 范围组（统计范围 / 指数 / N 只）**从 L1 搬进了抽屉**，但控件仍是**页面属性**（`p.cb_scope` / `p.cb_index` / `p.lbl_scope`）—— 联动逻辑与断言**不许改属性名** |
| 🧪 参数研究**翻新 R0–R7**（★1.66/1.67 收官） | **结案记 = `docs/archive/README.md`「一、§7-B15 翻新 R0–R7」**（R0 拆件 `sweep_results.py` → R1 统一件 `kpi_card.py`/`sweep_parts.py` → R2 左栏三级预设 → R3 时间轴重做 `sweep_regimes.py` → R4 四视图 → R5 候选表+快照卡 → R6「ƒ 库」入口 → R7 合并区间）。⚠ 功能口径仍在 `docs/plans/done/SWEEP.md`（本件只管"做到什么样/怎么做"） |
| 买卖条件**配置 → DSL 表达式**（★1.66） | **唯一真源 = `core/conditions.py`**（纯计算，零 Qt / 零 IO）：`build_condition_expression`（规则→算子，原长在 `ui/widgets/condition_gate.py`）/`row_expression`/`gate_expression`（组逻辑 all/any/atleast）/`gate_rows`。**两种形状都认**：新 `{logic,n,conditions:[…]}` 与旧单条件 `{variable,rule,value}`；已是表达式字符串则原样透传。⚠ 凡"从存档读条件再跑回测"的地方（§7-B15 参数研究）**必须**调它 —— 旧版把配置 dict 直递 `BacktestEngine.run` ⇒ `KeyError: 0` / `无法识别的字符 '{'`，**每组必挂**（页面还先 `str()` 了一道）。界面 `ConditionGate.expression()` 已改为调本件（不留第二份映射，§11.5-11） |
| 结果区「K线买卖点」的**公式叠层**（★1.65） | ⚠ **M1 不喂策略函数的绘图 IR**：`ui/views/backtest.py::_render_result` / `_render_kline` 一律 `draws=[]`。理由 = **跨量纲**：策略函数是买卖条件，其 IR（`STICKLINE` 状态柱）用的是函数自己的量纲，一旦被 `overlay_extent` 并进 K 线 y 量程就把价格压成一条线（用户实测"比例失调无法查看" ⇒ "请让这个函数不要显示"）。**公式叠层归行情页**（那里才是看函数的地方）；结果区自身能力保留（`backtest_result._paint_overlays`），**没有叠层时「显示公式叠层」开关自动隐藏**。冒烟改为**直喂** `view.result.render_kline(..., draws=...)` 保住 §7-B3/B4 验收，另加"页面不再喂"的断言 |
| M2 结果区 KPI（★1.64） | **盒子** = `styles.KPI_CARD_QSS`（白底小卡）；**文案与值色** = `scan_result.kpi_card_html()`（富文本：灰标签 + 17px 彩值 + 灰副值，一个 QLabel 搞定）+ `_KPI_SPEC`（只留值色与提示）。⚠ **M3 没有 KPI 行**（用户口径：只重塑工具栏，结果区原样） |
| 改图表轴样式 / 净值曲线绘制 | **`ui/widgets/chart_style.py`（唯一来源，v5.13）** —— `apply_pokorny_style`（PlotWidget/PlotItem 都兼容）+ `plot_equity_curve` + ★1.64 `plot_benchmark_curve`（**买入持有基准**：归一到首日 1.0、`z=-10` 压最底层、色 = `BENCHMARK_COLOR` 背景级灰蓝）；业务页面**禁止就地写轴样式** |
| 净值曲线后面的"淡股价线"（★1.64） | 数据面 = `core/backtest` 净值序列第 4 列 `close`（原样收盘价，**归一化属画图口径**）⇒ 现场图直接有；**历史回放**靠 `data/backtest_archive` 的 `sample_equity()` 抽稀时存 `close` + `record_to_result()` 重建该列（旧档为 None ⇒ 渲染器 `if 'close' in eq.columns` 静默跳过）。⚠ 归一化只许在这里做一次，**不许**在页面里给两条线各配一套纵轴 |
| 给图表加"公式叠层"（STICKLINE/公式线/状态柱/DRAWICON） | **两条路都唯一**：引擎语义改 `core/formula/draw.py`；画图改 `ui/widgets/draw_overlay.py` 的 `OverlayPainter`（**入参 = `ChartPane`**，§7-B3）。宿主只做三件事：切窗口（`slice_draws`）、喂 x、扩 y（`overlay_extent`）。**禁止任何页面自己读函数文本再画** |
| 叠层颜色看不清 / 与背景撞色 | **`ui/widgets/chart_style.py` 的 `ensure_contrast()`**（唯一裁决点）。通达信公式按黑底写，本软件是白底 —— 白字黄字必须自动压暗；**不要**在页面里手改颜色 |
| 加"窗格 / 副图 / 主图-副图联动" | **`ui/widgets/chart_host.py`**（P2 已完成；v6.8 起行情页窗格也由它编排）+ 最小 `chart_pane.py`；x 联动/底部轴策略/日期轴/十字光标/钉死高度都在这；**禁止在业务页面自己 `addPlot` 拼窗格**（§10-12） |
| 行情页"成交量 / MACD"副图内容 | **`ui/widgets/indicator_panes.py`**（v6.8）：`fill_volume_pane` / `fill_macd_pane` —— 只往给定 PlotItem 画图元，不建窗格 |
| 改轴外观 / 换轴后重新着色 | **`ui/widgets/chart_style.py` 的 `style_axis()`**（v6.3 抽出，唯一来源）—— 图表宿主切换 `DateAxisItem` 后**必须**调用，否则新轴会退回 Qt 默认黑粗线 |
| 求值时把 draws **按函数段分组** | `core/formula/program.execute_programs_with_draws_grouped`（v6.8）—— 多副图的引擎侧依据；**各段仍共用一个变量池**，勿按目标分组各跑一遍 |
| 加"用户手绘标注"（趋势线/水平线/斐波那契/文字） | ✅ **P6 已完成（v6.10）**：模型+持久化 = `data/annotations.py`（JSON 先 / DB 可迁，API 按 `(标的,周期,id)`）；交互 = `ui/widgets/annotation_layer.py`。**加一种新标注类型** = ① `annotations.py` 加 `KIND_*` + `REQUIRED_POINTS` 条目；② `annotation_layer.py` 的 `_draw_item`/`_points_from_graphic` 各加一个分支；③ 行情页工具下拉加一项。**禁止在页面里自己 new ROII/InfiniteLine** |
| 用户标注"存哪、怎么存" | **`data/annotations.py`**：`~/.jian_data/annotations.json`（原子写）。**坐标一律存日期字符串**（不是 bar 序号）—— 否则数据窗口一变就整体漂移（§11.5-18 同级纪律：公共件入参按最脏情况防御） |
| 联网抓名单/成分股 | **`MarketSyncService.fetch_index_constituents()`**（v6.10 收编）—— **UI 层禁止 import `AkShareFeed`**（§9-H 红线，`tests/smoke_chart.py` 有源码级断言守门） |
| 存/载"公式配方"（函数段 + 参数 + 每段目标窗格） | **`data/formula_store.py`**（★v6.79 = **函数资产库本体**）：`get_formula_store()`（**单例**，页面/浮窗/总库共用）+ `make_formula/normalize_segments/segments_as_tuples/segments_as_texts`。⚠ 任何新页面要存公式，**必须用这个单例**，别自己 `FormulaStore()`（会互相覆盖）；⚠ **别绕开 `make_formula` 直接 `upsert({...})` 不带 `id`** —— 那会把 `id` 变成字符串 `'None'` 让所有资产串号（§11.5-109，已修但别再造这种调用形态） |
| 行情页 ⇄ 回测页 互送函数 | **`ui/main_window.py`**：`send_formula_to_backtest()` / `send_formula_to_market()` / `switch_to()` —— **两个页面禁止互相 import**，一律经主窗口转交（§3 的"装配与事件分发"职责） |
| **函数总库（ƒ 函数库页 / 浮窗 / 更新动作）** | ★v6.79/§7-B16：资产库本体 = **`data/formula_store.py`**（扩展而非新建）；数据助手 = **`data/hub_assets.py`**（`find_by_content` 内容命中 / `upsert_asset` 收编 / `ref_counts` 引用计数 / `stale_snapshot` 时效 / `delete_asset` 删引用）；一次性收编 = **`data/hub_migration.py`**（幂等；老档**整体一段**绝不按分号猜拆）；A 页 = `ui/views/formula_hub.py` + `ui/widgets/hub_layout\|flow\|editor.py`；B 浮窗 = `ui/widgets/formula_hub_panel.py`；路由 = `ui/main_window.py`（`show_formula_hub_panel` / `load_into_current` / `send_asset_to_page` / `_load_hub_ui_state` / `_hub_say`）；★H7 浮窗**页面内悬浮**（`_hub_host` + `_on_page_changed` 随页收起） |
| 函数 / 方案**入口**（M1 · M2·M3 · 行情页） | **一律是「ƒ 库」按钮 → 统一浮窗**（`main_win.show_formula_hub_panel()`）。★v6.79 H6 起**页面侧只剩这一个入口**：M1 的策略下拉/保存当前/移除、M1 的「💾 存为配方」、M2/M3 的「📚 载入/💾 存为/管理」、行情页的「💾 存为配方…」、`formula_library.py` **全部已删**（`smoke_pages_overlay` 有**负向断言**钉"复活即红"）。⚠ 载入只回填**函数段 + 参数**，条件/风控/门控/成交/阈值/范围 **一字不动**（红线②） |
| 「ƒ 库」按钮**该摆在哪**（踩过坑） | **必须常驻可见**：M1 = 摘要条右侧动作簇（`backtest_summary_bar.btn_hub` → `sig_formula_hub`）· M2/M3 = 摘要条（`scan_layout`/`breadth_layout` 的 `p.btn_hub`）· 行情页 = **L2 工具行右端末位**（`desk_layout.build_tool_row` 的 `p.btn_hub`；★H7 从 L1 顶栏搬下来 —— 用户："不该跟查询 / 云端同步并排，优先级没这么高"）。⚠ **别只放抽屉里的编辑卡片**（`pane_fn.btn_library` / `_formula_pane.btn_hub`）—— 抽屉默认关着 ⇒ 用户"根本看不到入口"（★1.61 实测事故）。抽屉里那两颗**保留**（抽屉是遮罩会盖住摘要条），两处走**同一个方法**。冒烟 ⑮ 用 `isVisibleTo(win)` 钉四页可见性（**"存在"≠"看得见"**），⑯ 钉行情页那颗在**工具行**（源码判据） |
| 浮窗里的**本页方案**（策略 / 筛选方案） | ★H7 起**与函数资产同一个列表**（方案行带「📚 方案」徽标、恒排最前；行 id 前缀 `p:` / `f:` 防撞号）—— 不再有独立的「📚 本页方案」区。路由 = `main_window.current_plan_api()`（**认当前页**：M1 = `backtest_single.strategy`，M2/M3 = `page_scan/_breadth._strategy`，其它页 = None）；页面/子页签一变就地刷新（`_on_page_changed`）。三个动作直接复用桥接的 `load_plan` / `save` / `delete_plan` —— **页面侧不另写一套** |
| 浮窗的「💾 存当前函数」 / 「📚 存为方案」 | 草稿取口 = `main_window.current_formula_draft()`（四页各有一份**只读** `current_formula_draft()`）；落在 `hub_float_list.begin_save_current()`（**预填不落库**，还要点「💾 保存」）。「存为方案」按页面能力**显隐**（无方案库的页不显示）。⚠ 来源 `source` 由草稿带进 `save_editor_asset(default_source=...)` —— 在行情页存的公式不该被记成"总库新建" |
| 浮窗的**载入**（双击 / 「⤓ 载入到本页」） | ★H7：**双击 = 用起来**（函数 ⇒ `sig_load` → 主窗口 `load_into_current`；方案 ⇒ `api['load']`），按钮与之同一动作。⚠ 用户实测事故：旧版把这一切藏在**从列表进不去的详情页**里 ⇒ 浮窗成摆设。**载入必须写可见回执**：浮窗一行（`panel.say`）+ **页面自己那行**（M1 `lbl_run_status` / M2·M3 `lbl_receipt` / 行情页 `_set_formula_status`）—— "点了没反应"与"没成功"必须分得清 |
| "总库有更新版"提示 / 显式更新 | 判定 = `data/hub_assets.stale_snapshot()`；共用件 = **`ui/widgets/hub_latest.LatestFunctionPrompt`**（M1 与 M2·M3 各持一个实例，只传 5 个参数：主语 / 被换的东西 / 没动的东西 / 回填函数 / 回执控件）⇒ 两处桥接只剩同名薄壳 `prompt_stale` / `stale_tip` / `apply_latest_function`。⚠ **默认保留旧版**（红线②）；护栏 = 源码级断言"读资产的**调用**只出现在 `hub_latest.apply()` 里、两个桥接文件里一个都没有" |
| 浮窗位置 / 开合记忆 | 偏好键 **`hub_ui`**（`{"offset": [dx,dy], "open": bool, "asset_id": str}`，唯一真源 = `core.preferences.DEFAULTS`）；主窗口 `_hub_ui` / `_save_hub_ui` / `_place_hub_panel` / `_restore_hub_ui` 读写；拖动入口 = `formula_hub_panel._DragHeader`。⚠ 偏移会被 `_place_hub_panel` **夹回内容区**（不许飞走）；点 ✕ ⇒ `open=False` ⇒ 下次不弹（**自我纠正**） |
| 载入外来公式后 | 页面侧必须做两件事：① **自动检测**（`detect_function(quiet=True)` / `_compile_formula()`），不能静默塞进去；② 回执说清**来源**（"已从回测页载入 N 段"） |
| 在行情页显示用户函数（像 MA/BOLL） | ✅ **P4 已完成**：编辑器 `ui/dialogs/formula_overlay.py`；图层 = 行情工作台 `ui/views/trading_desk.py` 的 `_formula_layers()` + **`ui/widgets/chart_layers.py` 的 `builtin_indicator_layers()`**（内置指标）→ **同一个 `OverlayPainter`**。加新内置指标 = 在 `builtin_indicator_layers()` 多产一个 `DrawData`，**不要另开绘制分支**（D4） |
| 改内置指标（MA/BOLL）配色 | **`ui/widgets/chart_style.py` 的 `MA_SERIES` / `BOLL_LINE_COLOR`**（v6.6 起唯一来源，原在 market.py） |
| 改"函数参数"输入格式 / 缺参探测口径 | **`core/utils.parse_params_text`** + **`core/formula/program.probe_missing_parameters`**（v6.6 起两页共用**同一份**，别在页面里重写正则或探测循环 —— 否则同一函数会"这页能跑那页缺参"） |
| 改行情页"云端同步"行为 | 行情工作台 `ui/views/trading_desk.py` 的 `sync_cloud`（v5.13 起默认增量：本地有数据=增量、没数据=全量；全量重下在「🗄 数据管理」页） |
| 改回测结果导出 | CSV：**`ui/widgets/backtest_export.py`** 的 `compose_result_csv`（参数快照+逐笔，**不写逐日净值**；页面留同名转发）+ `build_daily_series`（逐日净值+买卖点共同源，供 xlsx）；**xlsx（内嵌净值曲线图+买卖点，openpyxl）：`ui/widgets/backtest_xlsx.py`**（可见「净值曲线」只放图 + 隐藏「净值数据」放逐日行；`_build_workbook` 与存盘解耦）；PNG 报告图：**`ui/widgets/backtest_report.py`**（离屏 grab）；标签/配色/风控文案只改 **`core/backtest.py`**（三处同源）。⚠ CSV 纯文本不能内嵌图，“看图”靠 xlsx/PNG |
| 改回测历史存档 | 存储 = **`data/backtest_archive.py`**（`BacktestArchive` save/list/load/set_pinned/delete + `_evict` 滞动淘汰 + uuid 文件名防注入 + 单文件≤2MB；不可变快照 + `_index.json` 轻量索引，**读路径不写盘**；`sample_equity` **端点保底 + 并入成交日**）；**版式/渲染 = `ui/widgets/backtest_history_ui.py`**（`HistoryFilterBar`/`HistoryTable`/`MiniEquityChart`/`HistoryPreviewPane`/`HistorySettingsBar`）；**页面薄壳 = `ui/views/backtest_history.py`**（市场回测页第4子页，列表+预览+载入查看/复用/重跑/**送行情页 —— 仅 M1**（M2/M3 是统计口径、不针对个股，v1.46 P8 按用户拍板撤销；`_on_send_to_market` 动作层仍自校验 kind）/★/删）；接线在 `backtest_flow._auto_archive`/`archive_now`（存 `build_record(result, _last_meta, config=_frozen_config(), source=)`，`_last_config` 在 `start_backtest` **发起瞬间定格**）；M1 视图 `show_archived`（只读回放：现场保存/恢复 + 预览期禁导出 + `_preview_bar`）/`exit_preview`/`load_archive_config`/`save_to_history`（导出菜单「💾 存为历史快照」）；结果区 `_render_equity` 见 `buy_at`/`sell_at` 列即画买卖点散点；开关键 `backtest_archive.auto`。⚠ 新增写用户目录文件→防污染自检名单已含 `backtest_results` |
| 判断"这笔是赚还是亏"（任何着色/正负号/标记色） | **`core/utils.record_net_amount(record)`**（v6.9）—— 净额 = 平仓盈亏 − 手续费的**唯一取值口径**。**禁止**再手写 `net_profit > 0` 或 `net_profit - commission`（§5.3-B / §9-P1） |
| 改下拉/日期等复合控件的外观 | **`ui/widgets/styles.py`**（★1.59 起）：用生成器 `combo_qss()` / `date_edit_qss()` 造新变体，或直接引用 8 个具名常量（`COMBO_QSS` / `COMBO_QSS_SMALL` / `COMBO_QSS_ACCENT` / `COMBO_QSS_EDIT` / `COMBO_QSS_EDIT_OK` / `LINE_COMBO_QSS` / `DATEEDIT_QSS_WARN` / `DIALOG_INPUT_QSS`）。**业务页面禁止就地 setStyleSheet**，且 `::drop-down` 与 `::down-arrow` 必须成对（v6.9：否则箭头消失，§10-9） |
| **给图表加自适应坐标轴**（刻度随缩放变密/换格式、纵轴跟随可视区间） | **`ui/widgets/adaptive_axis.py`（§7-B4 · v6.15）一处**：`attach_date_axis(pane, dates / texts, y_provider=…)`、`follow_y(pane, provider)`、`attach_all(host, dates, providers_by_pane)`。页面只写 `provider(i0, i1) -> (lo, hi)`（回答"这个窗格在可视区间内数值范围是多少"）。**禁止再手写 `setTicks` / `setYRange`**；日期格式梯子只在该文件的 `choose_date_format`（将来分钟线只改这里） |
