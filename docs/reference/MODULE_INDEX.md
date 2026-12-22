---
status: reference
topic: 逐文件清单（自动生成，勿手改）
read_when: 想知道"哪个文件干什么"（先看这里，再看 CODEMAP）
skip_if: 已知文件位置
verified: auto
---

# 模块清单（自动生成）

> 由 `scripts/gen_codemap.py` 生成；**只写"文件干什么"**，设计理由在 `CODEMAP.md` / `docs/RULES.md`。
> 改了文件就重跑：`py scripts/gen_codemap.py`；校验：`py scripts/gen_codemap.py --check`。

| 文件 | 一句话 | 顶层符号 | 行数 |
|---|---|---|---|
| `config/__init__.py` | — | 0 | 0 |
| `config/settings.py` | — | 0 | 333 |
| `core/__init__.py` | — | 0 | 0 |
| `core/analyzer.py` | — | 1 | 110 |
| `core/backtest.py` | 单股事件模式回测引擎 (A股仅做多 LONG)。 | 14 | 558 |
| `core/conditions.py` | 买卖条件配置 → DSL 表达式（**唯一真源**，§7-B15 SW-3 补）。 | 4 | 90 |
| `core/cross_section.py` | M2 全市场横截面筛选 / M3 广度统计 —— 纯计算内核（§7-B1/B2 主案 · D2 / D5） | 15 | 661 |
| `core/database.py` | — | 1 | 636 |
| `core/dividend.py` | 分红送转事件规范化（★2.51 / INDEX-VALUATION S3）。 | 7 | 117 |
| `core/engine.py` | — | 1 | 301 |
| `core/etf_cost_metrics.py` | 宽基 ETF 份额专题 · 成本跟踪纯计算（★2.53 / ETF-COST-TRACKING P0-P1 初始）。 | 24 | 1400 |
| `core/etf_flow_metrics.py` | 宽基 ETF 份额专题 · 指标与自研评分（★2.30 / ETF-FLOW-TOPIC P0/P2；v4 两层模型）。 | 33 | 2107 |
| `core/etf_flow_state.py` | 宽基 ETF 份额专题 · 单一 FilterState（★2.30 / ETF-FLOW-TOPIC P0）。 | 1 | 73 |
| `core/formula/__init__.py` | 通达信(优先)/Pine 兼容 公式引擎。 | 3 | 41 |
| `core/formula/draw.py` | 公式绘图的契约层（IR）—— 引擎侧唯一「绘图语义」定义处（§7-B3 B① · P1）。 | 6 | 143 |
| `core/formula/parser.py` | 通达信(兼容类 Pine)公式方言的 语法分析器 (Parser)。 | 10 | 180 |
| `core/formula/program.py` | 通达信式「整段函数」解析与执行 (多语句 + 绘图指令 → 绘图 IR)。 | 21 | 359 |
| `core/formula/runtime.py` | 通达信公式方言的 运行时函数库 与 求值上下文 (EvalContext)。 | 12 | 323 |
| `core/formula/tokens.py` | 通达信(兼容类 Pine)公式方言的 词法分析器 (Lexer)。 | 3 | 69 |
| `core/index_regimes.py` | 参数稳健性研究（§7-B15）· 上证指数切块（SW-2）。 | 21 | 293 |
| `core/index_valuation.py` | 指数估值纯计算（★2.43 / INDEX-VALUATION）。 | 24 | 279 |
| `core/index_valuation_detail.py` | 指数详情页纯计算（★2.46 / INDEX-VALUATION S2）。 | 37 | 774 |
| `core/index_valuation_quality.py` | 指数估值历史/快照 · 异常值清洗（★2.52 / INDEX-VALUATION S3 收尾）。 | 3 | 115 |
| `core/index_valuation_self.py` | 指数估值自算 · 纯计算与对账判定（★2.49 / INDEX-VALUATION 阶段 C 试点）。 | 18 | 553 |
| `core/indicators.py` | — | 1 | 71 |
| `core/param_sweep.py` | 参数稳健性研究（§7-B15）· 编排层（SW-3）。 | 10 | 277 |
| `core/portfolio_coverage.py` | 组合成分覆盖时间轴 —— **纯计算**（零 Qt、零 IO）。 | 7 | 129 |
| `core/portfolio_stats.py` | 🧺 组合的**统计内核**（★1.85 / §7-B17 **P1**）—— 纯计算，零 Qt、零 IO。 | 15 | 301 |
| `core/portfolio_sweep.py` | 组合层级的**池化研究**（★1.85 / §7-B17 **P4**）—— 纯计算，零 Qt、零 IO。 | 6 | 131 |
| `core/preferences.py` | 用户偏好持久化 (User Preferences Store)。 | 6 | 252 |
| `core/relation_stats.py` | ★1.73 / §7-B16 期 0：把 M3「与指数的关系」这件事的**判据与切分**收成纯函数。 | 13 | 381 |
| `core/rescue_metrics.py` | 救市监测 · 纯计算（市场平均担保比例 / 阈值状态 / 趋势 / 参考事件对照）。 | 8 | 324 |
| `core/scan_filters.py` | 扫描阈值 / 帧准备 / 读数人话（★2.04 / P2 拆件）。 | 5 | 109 |
| `core/stock_valuation.py` | 本地个股估值自算纯计算（★2.47 / INDEX-VALUATION 阶段 B）。 | 11 | 343 |
| `core/sweep_plan.py` | 参数稳健性研究（§7-B15）· 网格纯计算（SW-0）。 | 9 | 228 |
| `core/sweep_stats.py` | 参数稳健性研究（§7-B15）· 统计唯一真源（SW-1）。 | 15 | 257 |
| `core/updater.py` | — | 1 | 57 |
| `core/utils.py` | 通用无副作用工具函数集合 (Pure Helpers)。 | 24 | 369 |
| `data/__init__.py` | — | 0 | 0 |
| `data/akshare_feed.py` | — | 10 | 1090 |
| `data/annotations.py` | 用户手绘标注：对象模型 + 持久化 CRUD（§7-B3 ④ · P6）。 | 19 | 524 |
| `data/asset_codes.py` | 资产代码分类（★2.12 / ETF-LOF P1-1）。 | 2 | 25 |
| `data/backfill.py` | 历史补全计划（★2.05 / DATA-PLATFORM P1）。 | 4 | 122 |
| `data/backtest_archive.py` | 回测结果历史存档 (v1.37 / §7-A4) —— 每次回测落一份**不可变快照**。 | 9 | 556 |
| `data/bootstrap_once.py` | 一次性全历史 bootstrap 授权（★2.06 / DATA-PLATFORM P2）。 | 8 | 67 |
| `data/catalog.py` | 数据目录（★2.09 / DATA-PLATFORM P3-1）。 | 3 | 175 |
| `data/compaction.py` | P5 快照压实（只处理 `snapshots/bar_daily` 中转/审计层）。 | 7 | 111 |
| `data/contracts.py` | 数据平台契约（★2.09 / DATA-PLATFORM P3-1）。 | 4 | 111 |
| `data/corporate_action.py` | P5 除权除息审计（只读）。 | 4 | 111 |
| `data/daily_store.py` | 日快照中转（★2.05 / DATA-PLATFORM P1）。 | 7 | 122 |
| `data/data_feed.py` | 交易账单解析层 (Bill Parsing Layer)。 | 9 | 365 |
| `data/data_pack.py` | 离线数据包核心管线入口（DATA-PACK DP1 · 纯逻辑，零 Qt、零网络）。 | 2 | 105 |
| `data/dividends.py` | A 股分红送转事件底稿（★2.51 / INDEX-VALUATION S3）。 | 11 | 351 |
| `data/em_auth.py` | 东财**登录态凭据**的唯一出口（★v6.73）—— 存储、有效性判据、Cookie 头、每日预算。 | 17 | 206 |
| `data/em_history.py` | 东财单只历史直连（登录档，★2.06 / DATA-PLATFORM P2）。 | 2 | 85 |
| `data/em_market.py` | 东财 `push2` 的**两条取数通道**（★v6.69）—— 全仓库唯一的东财行情明细出口。 | 31 | 599 |
| `data/em_throttle.py` | 东财取数的**退避闸门**（★v6.69 起；★v6.74 改为**按通道**）—— 全仓库唯一出处。 | 16 | 169 |
| `data/etf_action_audit.py` | P5 ETF 除权事件只读审计。 | 5 | 134 |
| `data/etf_adjust.py` | 场内 ETF/LOF 的**本地等比前复权**（★2.12 / ETF-LOF P1-7）。 | 9 | 160 |
| `data/etf_benchmarks.py` | 场内 ETF/LOF → 跟踪指数基准映射（★2.42 / ETF-LOF P2）。 | 3 | 75 |
| `data/etf_flow_common.py` | 交易系统专题共用小工具（★2.59 质量批次 1）。 | 2 | 50 |
| `data/etf_flow_contracts.py` | 宽基 ETF 份额专题 · 数据契约（★2.30 / ETF-FLOW-TOPIC P0）。 | 7 | 156 |
| `data/etf_flow_cost_service.py` | 国家队跟踪 · 成本跟踪数据服务（★2.53 / ETF-COST-TRACKING P2）。 | 23 | 664 |
| `data/etf_flow_feed.py` | 宽基 ETF 份额专题 · 外部数据源适配器（★2.30 / ETF-FLOW-TOPIC P1）。 | 18 | 458 |
| `data/etf_flow_service.py` | 宽基 ETF 份额专题 · 刷新编排与缓存读取（★2.30 / ETF-FLOW-TOPIC P1）。 | 20 | 1017 |
| `data/etf_flow_store.py` | 宽基 ETF 份额专题 · 本地配置与来源回执（★2.30 / ETF-FLOW-TOPIC P1）。 | 20 | 218 |
| `data/feed_cells.py` | 交割单解析的**单元格 / 工作表工具层**（1.25 自 `data/data_feed.py` 拆出 · §9-L）。 | 12 | 208 |
| `data/feed_fifo.py` | 交割单解析的**数据模型 + FIFO 配对引擎**（1.25 自 `data/data_feed.py` 拆出 · §9-L）。 | 7 | 218 |
| `data/feed_months.py` | 交割单的**月份推断与资金链对账**（1.25 自 `data/data_feed.py` 拆出 · §9-L）。 | 3 | 63 |
| `data/feed_report.py` | 交割单的**结算月报页签解析**（1.25 自 `data/data_feed.py` 拆出 · §9-L）。 | 2 | 56 |
| `data/fetch_messages.py` | 取数失败的**人话文案唯一出口**（★2.04 / P2 拆件）。 | 4 | 101 |
| `data/formula_store.py` | 公式配方库（函数资产化）—— §7-B3 P7。 | 8 | 268 |
| `data/fundamentals.py` | 财报 / 每日估值的**纯数据整形**（★2.13 / DATA-PLATFORM P4-2）。 | 6 | 92 |
| `data/futures.py` | 国内期货代码与动态名册的**纯函数**（★2.15 / DATA-PLATFORM P4-4）。 | 8 | 124 |
| `data/hithink_credentials.py` | 同花顺金融数据 API Key 凭据出口（★2.48）—— 本机加密存储 + 环境变量兼容。 | 15 | 206 |
| `data/hithink_feed.py` | 同花顺金融数据 API（扶摇）可选数据源客户端（★2.51 / INDEX-VALUATION S3）。 | 6 | 239 |
| `data/hub_assets.py` | ƒ 函数总库的**数据层助手**（★1.61 / §7-B16 · 实现方案书 `docs/plans/done/HUB.md`）。 | 10 | 190 |
| `data/hub_migration.py` | ƒ 函数总库的**一次性资产收编**（★1.61 / §7-B16 · H1 · 方案书 `docs/plans/done/HUB.md` §3）。 | 4 | 97 |
| `data/index_registry.py` | 指数估值注册表（★2.43 / INDEX-VALUATION P0）。 | 4 | 244 |
| `data/index_valuation_backup.py` | 指数估值备源 Provider（蛋卷指数估值公开接口，★2.60 / 数据源多样化 D2）。 | 7 | 190 |
| `data/index_valuation_detail.py` | 指数详情数据服务（★2.46 / INDEX-VALUATION S2）。 | 12 | 567 |
| `data/index_valuation_feed.py` | 指数估值快照取数（★2.43 / INDEX-VALUATION P0）。 | 12 | 364 |
| `data/index_valuation_history.py` | 指数估值本地历史（★2.44 / INDEX-VALUATION 阶段 A）。 | 12 | 340 |
| `data/index_valuation_self.py` | 国内指数自算与逐日对账（★2.49 / INDEX-VALUATION 阶段 C 试点）。 | 7 | 547 |
| `data/index_valuation_service.py` | 指数估值服务门面（★2.43 / 2.44 阶段 A）：取数、快照+历史、状态与分类行。 | 11 | 970 |
| `data/industry_store.py` | M2 结果表「细分行业」本地缓存 (JSON，位于用户数据目录，物理隔离不随代码分发)。 | 2 | 79 |
| `data/lake_cache.py` | 交易系统专题共享的 Parquet 读取缓存（★2.59 / 交易系统性能阶段 A）。 | 4 | 61 |
| `data/lake_schema.py` | 数据湖**列合约**（★1.78 · §9.1 收口：让"湖里有哪些列算数"由**一处**说了算）。 | 3 | 156 |
| `data/library_crypto.py` | 函数库迁移包的可选密码加密（AES-256-GCM + PBKDF2-HMAC-SHA256）。 | 7 | 120 |
| `data/library_io.py` | 函数总库迁移包的 IO/落盘层（P2）：读取、备份、批量写入。 | 10 | 157 |
| `data/library_transfer.py` | 函数总库迁移包的**纯逻辑层**（P1 · 零 Qt / 零 IO）。 | 32 | 568 |
| `data/margin_feed.py` | 救市监测 · 两融账户统计外部数据源适配器（P0 验证，2026-12-19）。 | 10 | 401 |
| `data/market_db.py` | — | 3 | 313 |
| `data/market_store.py` | 统一读门面（★2.05 / DATA-PLATFORM P1）。 | 1 | 50 |
| `data/net_env.py` | 行情取数的**网络环境策略**（★v6.72）—— **地址族**与**代理指纹**两件事的唯一出处。 | 11 | 175 |
| `data/pack_adapters.py` | 离线数据包 · 存储适配器（DATA-PACK DP1）。 | 16 | 281 |
| `data/pack_build.py` | 离线数据包 · 构建（DATA-PACK DP1 拆件）。 | 4 | 282 |
| `data/pack_common.py` | 离线数据包 · 公共类型与小工具（DATA-PACK DP1 拆件）。 | 17 | 161 |
| `data/pack_import.py` | 离线数据包 · 导入执行/备份回滚（DATA-PACK DP1 拆件）。 | 5 | 267 |
| `data/pack_plan.py` | 离线数据包 · 导入计划（DATA-PACK DP1 拆件）。 | 3 | 198 |
| `data/pack_registry.py` | 离线数据包 · 数据资产登记表（DATA-PACK DP1 · 单一真源）。 | 6 | 342 |
| `data/pack_state.py` | 离线数据包 · 安装状态 / 备份目录 / 原子落盘（DATA-PACK DP1）。 | 12 | 165 |
| `data/pack_verify.py` | 离线数据包 · 校验（DATA-PACK DP1 拆件）。 | 5 | 372 |
| `data/planner.py` | 数据补全计划器（★2.09 / DATA-PLATFORM P3-2）。 | 4 | 126 |
| `data/portfolio_store.py` | 🧺 组合的**存储层**（★1.85 / §7-B17 P0）。 | 7 | 221 |
| `data/portfolio_valuation_self.py` | 组合本地自算估值历史与分位（★2.52 / INDEX-VALUATION S3 收尾）。 | 2 | 125 |
| `data/provider_caps.py` | 匿名 / 登录能力表（★2.06 / DATA-PLATFORM P2）。 | 5 | 57 |
| `data/provider_registry.py` | Provider 能力注册表（★2.06 / DATA-PLATFORM P2）。 | 2 | 47 |
| `data/provider_router.py` | 历史取数 provider 顺序（★2.06 / DATA-PLATFORM P2）。 | 3 | 33 |
| `data/quality.py` | 日线数据质量闸门（★2.07 修复 bootstrap 污染）。 | 3 | 149 |
| `data/readiness.py` | 就绪度体检（§7-B1/B2 主案 D6-1 · v6.39）—— 扫描之前，先告诉用户 | 6 | 228 |
| `data/repair.py` | P5 数据修复的**纯后端**：计划、闸门、备份、原子替换、回滚。 | 17 | 399 |
| `data/rescue_monitor_service.py` | 救市监测数据服务（P0/P1；只读本地缓存 + 显式刷新走 margin_feed）。 | 12 | 376 |
| `data/rescue_notes_store.py` | 救市监测 · 公开事件可选本地注记存储（独立 JSON，不与自动压力区段混存）。 | 18 | 246 |
| `data/roster_sync.py` | 花名册同步的**唯一入口**（app 内一键按钮 / 运维脚本共用 · ★1.70 / §11.5-125）。 | 4 | 140 |
| `data/scan_store.py` | M2 / M3 的**会话内存缓存**（§7-B1/B2 主案 D3 · v6.35） | 14 | 406 |
| `data/scan_strategy_store.py` | M2/M3「筛选方案」本地持久化 (JSON，位于用户数据目录，物理隔离不随代码分发)。 | 2 | 104 |
| `data/scheduler.py` | 按 provider/channel 的调度器内核（★2.09 / DATA-PLATFORM P3-3）。 | 5 | 226 |
| `data/self_calc_maintenance.py` | 指数/个股估值自算 · 补数据与后台维护（★2.52 / INDEX-VALUATION S3 收尾）。 | 6 | 477 |
| `data/sina_history.py` | 新浪 A 股日线原始接口（容错直取）—— 下载可靠性修复。 | 8 | 236 |
| `data/sina_market.py` | 新浪批量报价（★2.06 / DATA-PLATFORM P2 备源）。 | 5 | 95 |
| `data/stock_action_audit.py` | P5 A 股除权事件只读审计（巨潮事件源）。 | 11 | 385 |
| `data/stock_valuation_service.py` | 本地个股估值自算服务（★2.47 / INDEX-VALUATION 阶段 B）。 | 3 | 508 |
| `data/storage_maintenance.py` | 存储与维护（★v6.75 · §7-B13 · **S2-5**）—— 数据目录 / 缓存清理 / 配置导出导入的**唯一实现处**。 | 9 | 143 |
| `data/strategy_store.py` | 回测策略本地持久化 (JSON, 位于用户数据目录，物理隔离不随代码分发)。 | 8 | 198 |
| `data/sweep_archive.py` | 参数研究快照存档（§7-B15 SW-4）· 照抄 `data/backtest_archive.py` 范式。 | 6 | 281 |
| `data/sync_service.py` | 行情同步服务 (Market Sync Service) —— 数据湖「增量维护」的统一门面 (v5.8)。 | 20 | 986 |
| `data/tencent_market.py` | 腾讯历史日线备源（★2.06 / DATA-PLATFORM P2）。 | 5 | 87 |
| `data/trade_calendar.py` | A 股交易日历获取件（v6.45 / §7-B10 · 用户拍板引入真交易日历）。 | 9 | 134 |
| `data/watchlist_change.py` | 自选分组的「组合当日涨跌」（§7-B8 R3）—— **零 Qt**：纯函数 + 一层带 TTL 的快照缓存。 | 7 | 155 |
| `data/watchlist_store.py` | 自选股（Watchlist）—— 用户关心的标的清单，JSON 原子写（§7-B3 P8）。 | 5 | 340 |
| `main.py` | — | 5 | 181 |
| `models/__init__.py` | — | 0 | 0 |
| `models/trade.py` | — | 1 | 103 |
| `scripts/analyze_index_regimes.py` | 上证指数切块 · 离线脚本（§7-B15 SW-2 · 方案书 §11 决议 3）。 | 1 | 73 |
| `scripts/audit_corporate_actions.py` | P5 除权除息只读审计（不联网、不写盘）。 | 1 | 47 |
| `scripts/audit_etf_actions.py` | ETF 除权事件只读试点（不写盘、不联网落库）。 | 1 | 62 |
| `scripts/audit_index_self_valuation.py` | 指数估值自算对账工具（★2.49 / INDEX-VALUATION 阶段 C 试点）。 | 2 | 144 |
| `scripts/audit_stock_actions.py` | A 股除权事件只读审计（巨潮源，不写盘）。 | 1 | 99 |
| `scripts/backfill_index_valuation_history.py` | 指数估值历史回填工具（★2.44 / INDEX-VALUATION 阶段 A · 手动分批运行）。 | 1 | 66 |
| `scripts/backfill_stock_valuation.py` | 个股自算估值数据补齐与对账工具（★2.47 / INDEX-VALUATION 阶段 B）。 | 3 | 173 |
| `scripts/bench_data.py` | 数据下载 / 存储布局基准（★2.05 / DATA-PLATFORM P0）。 | 19 | 460 |
| `scripts/bootstrap_history.py` | 一次性全历史 bootstrap（★2.06 / DATA-PLATFORM P2）。 | 1 | 147 |
| `scripts/build_data_pack.py` | 离线数据包构建 CLI（DATA-PACK DP1）。 | 3 | 108 |
| `scripts/check_docs.py` | 文档契约自检（秒级、不依赖 Qt）：写完/搬完文档跑一次。 | 9 | 100 |
| `scripts/compact_snapshots.py` | P5 快照压实入口（默认只预演）。 | 1 | 53 |
| `scripts/gen_codemap.py` | 生成 `docs/reference/MODULE_INDEX.md`：**每个 .py 一行**（路径 · 一句话 · 公共符号 · 行数）。 | 5 | 128 |
| `scripts/probe_startup.py` | 启动耗时探针（★2.03 / ARCH-PERF P0-5）—— **同一把尺子**，不参与运行。 | 1 | 63 |
| `scripts/repair_data.py` | P5 数据修复入口（默认只预演，不写盘）。 | 1 | 106 |
| `scripts/repair_history.py` | 旧版日线修复脚本（已退役）。 | 1 | 103 |
| `scripts/sync_roster.py` | — | 2 | 48 |
| `scripts/version_commit.py` | 版本号自动递增提交：py scripts/version_commit.py "短词组 短词组" [--push]。 | 9 | 181 |
| `tests/__init__.py` | — | 0 | 0 |
| `tests/integration/__init__.py` | — | 0 | 0 |
| `tests/integration/test_data_pipeline.py` | Integration 层：真实数据湖 + 同步门面 + 多模块，但**不碰网络、不碰用户目录**。 | 2 | 65 |
| `tests/run_smoke.py` | 一键跑两份冒烟（默认**并行**）+ 分段耗时 + 紧凑汇总（★2.04 / B1 测试提速）。 | 6 | 247 |
| `tests/seed_data.py` | 确定性测试数据种子（CI integration / ui_smoke 共用）。 | 4 | 87 |
| `tests/smoke_chart.py` | — | 14 | 5856 |
| `tests/smoke_pages_overlay.py` | 「回测页 + 行情工作台」公式叠层 / 标注 / 配方 / 自选 / 周期 / 成交模型（§7-B5）的**页面级**验收（P3–P8）。 | 35 | 9365 |
| `tests/ui_smoke/__init__.py` | — | 0 | 0 |
| `tests/ui_smoke/smoke_boot.py` | UI smoke 子集：离屏启动主窗口 + 惰性建页 + 组合页首次可见。 | 1 | 143 |
| `tests/ui_smoke/test_desk_routes.py` | — | 1 | 14 |
| `tests/ui_smoke/test_download_resilience.py` | — | 5 | 270 |
| `tests/ui_smoke/test_enrich_scheduler.py` | — | 1 | 21 |
| `tests/ui_smoke/test_etf_flow_ui.py` | ETF-FLOW-TOPIC M1 UI 冒烟：交易系统子分类排序、国家队跟踪页、池编辑。 | 3 | 1133 |
| `tests/ui_smoke/test_etf_p2.py` | ETF-LOF P2 冒烟（★2.42）：回测/参数研究统一读口 + 基准映射接线。 | 7 | 205 |
| `tests/ui_smoke/test_hithink_settings_ui.py` | 设置页 · 同花顺金融数据 API Key 配置入口 UI 冒烟（★2.48）。 | 1 | 87 |
| `tests/ui_smoke/test_hub_context.py` | — | 3 | 51 |
| `tests/ui_smoke/test_index_valuation_detail_ui.py` | 指数详情页 · UI 冒烟（★2.46 / INDEX-VALUATION S2）。 | 5 | 704 |
| `tests/ui_smoke/test_index_valuation_ui.py` | 指数估值 · 交易系统子分类主列表 UI 冒烟（★2.43）。 | 3 | 427 |
| `tests/ui_smoke/test_industry_pool_worker.py` | — | 1 | 20 |
| `tests/ui_smoke/test_library_transfer_ui.py` | — | 4 | 102 |
| `tests/ui_smoke/test_offline_pack_ui.py` | — | 2 | 236 |
| `tests/ui_smoke/test_portfolio_etf.py` | — | 2 | 68 |
| `tests/ui_smoke/test_rescue_ui.py` | 救市监测页 UI 冒烟：页签顺序、Hero/主图/区段表/注记、动态池联动、主题与刷新 Worker。 | 3 | 316 |
| `tests/ui_smoke/test_scan_queue.py` | — | 2 | 49 |
| `tests/ui_smoke/test_self_calc_maintenance_ui.py` | 自算后台维护 Worker 冒烟（★2.52 / INDEX-VALUATION S3 收尾）。 | 2 | 64 |
| `tests/ui_smoke/test_sweep_ux.py` | — | 1 | 238 |
| `tests/ui_smoke/test_theme_ui.py` | 主题运行时 UI 冒烟（★THEME-DARK T1–T4）：QSS/富文本翻译、设置页切换、可扩展主题。 | 2 | 118 |
| `tests/ui_smoke/test_watchlist_etf.py` | 自选股（Watchlist）ETF 适配测试（★2.43）。 | 5 | 115 |
| `tests/unit/test_akshare_js_warmup.py` | — | 2 | 46 |
| `tests/unit/test_arch_perf.py` | — | 2 | 39 |
| `tests/unit/test_backfill.py` | — | 2 | 68 |
| `tests/unit/test_bootstrap_history.py` | — | 1 | 20 |
| `tests/unit/test_bootstrap_once.py` | — | 1 | 33 |
| `tests/unit/test_ci_guard.py` | CI 静态检查护栏：MODULE_INDEX 生成器只收 git 可见 .py，不收录 .gitignore 临时脚本。 | 2 | 49 |
| `tests/unit/test_compaction.py` | — | 1 | 47 |
| `tests/unit/test_contracts_catalog.py` | — | 4 | 161 |
| `tests/unit/test_core_math_and_store.py` | 指标 / 净额 / 参数文本 / 组合成分 diff 的纯函数测试（★2.04 / B1 第四层）。 | 4 | 105 |
| `tests/unit/test_core_p0.py` | 纯函数单元测试（★2.04 / B1 测试分层第一层）。 | 4 | 91 |
| `tests/unit/test_corporate_action.py` | — | 2 | 43 |
| `tests/unit/test_daily_store.py` | — | 1 | 73 |
| `tests/unit/test_data_pack.py` | — | 4 | 287 |
| `tests/unit/test_data_pack_local_backup.py` | 离线数据包 · 本地备份资产（自算历史 + 指数详情缓存）导出/导入单测（★2.60）。 | 3 | 139 |
| `tests/unit/test_db_isolation.py` | — | 1 | 51 |
| `tests/unit/test_dividends.py` | 分红送转底稿（常规巨潮 + 可选同花顺）纯计算 / 服务单测（★2.51 S3）。 | 4 | 185 |
| `tests/unit/test_download_jobs.py` | — | 1 | 22 |
| `tests/unit/test_download_resilience.py` | — | 4 | 80 |
| `tests/unit/test_em_history.py` | — | 1 | 23 |
| `tests/unit/test_em_market.py` | — | 1 | 24 |
| `tests/unit/test_etf_action_audit.py` | — | 3 | 38 |
| `tests/unit/test_etf_adjust.py` | — | 3 | 61 |
| `tests/unit/test_etf_benchmarks.py` | ETF/LOF → 跟踪指数基准映射单测（★2.42 / ETF-LOF P2）。 | 1 | 37 |
| `tests/unit/test_etf_cost_metrics.py` | 成本跟踪纯计算单测（★2.53 / ETF-COST-TRACKING P0-P1；全部离线合成数据）。 | 4 | 408 |
| `tests/unit/test_etf_feed.py` | — | 3 | 311 |
| `tests/unit/test_etf_flow_common.py` | 交易系统共用工具单测（★2.59 质量批次 1：基准读取与 mtime 工具）。 | 1 | 50 |
| `tests/unit/test_etf_flow_cost_service.py` | 成本跟踪数据服务 / 轮次覆盖存储单测（★2.53 / ETF-COST-TRACKING P2；离线合成数据）。 | 1 | 220 |
| `tests/unit/test_etf_flow_metrics.py` | ETF-FLOW-TOPIC M1 纯逻辑单测：池/存储/指标/评分/概览/解析/刷新编排。 | 8 | 1362 |
| `tests/unit/test_fund_roster.py` | — | 3 | 108 |
| `tests/unit/test_fundamentals.py` | — | 2 | 77 |
| `tests/unit/test_futures.py` | — | 7 | 182 |
| `tests/unit/test_hithink_credentials.py` | 同花顺 API Key 本机凭据存储单测（★2.48）。 | 1 | 103 |
| `tests/unit/test_hithink_feed.py` | 同花顺可选 API 客户端单测（★2.51 S3；全部离线打桩）。 | 4 | 140 |
| `tests/unit/test_index_valuation.py` | 指数估值 · 纯计算 / 注册表 / 快照 Provider / 服务（★2.43）。 | 8 | 644 |
| `tests/unit/test_index_valuation_detail.py` | 指数详情 · 纯计算 / 数据服务 / 主列表分位对齐单测（★2.46）。 | 8 | 687 |
| `tests/unit/test_index_valuation_quality.py` | 指数估值历史异常值清洗单测（★2.52；恒生科技 2023-05-02 ROE 哨兵问题）。 | 2 | 180 |
| `tests/unit/test_index_valuation_resilience.py` | 指数估值数据源多样化与断源演练单测（★2.60 / D2 备源 + D4 断源）。 | 6 | 304 |
| `tests/unit/test_index_valuation_self.py` | 国内指数自算与逐日对账（阶段 C 试点）纯计算 / 服务单测（★2.49）。 | 3 | 561 |
| `tests/unit/test_lake_cache.py` | 共享 parquet 读取缓存单测（★2.59 / 交易系统性能阶段 A）。 | 1 | 53 |
| `tests/unit/test_library_crypto.py` | — | 2 | 38 |
| `tests/unit/test_library_io.py` | — | 5 | 119 |
| `tests/unit/test_library_transfer.py` | — | 5 | 148 |
| `tests/unit/test_margin_feed.py` | 救市监测 P0（两融账户统计数据源验证 / 纯指标 / 缓存）单测；离线合成数据。 | 2 | 273 |
| `tests/unit/test_market_store.py` | — | 1 | 75 |
| `tests/unit/test_planner.py` | — | 2 | 46 |
| `tests/unit/test_portfolio_and_merge.py` | 组合统计 / 横截面增量续接的纯函数测试（★2.04 / B1 第三层）。 | 7 | 112 |
| `tests/unit/test_portfolio_valuation_self.py` | 组合自算估值历史与分位单测（★2.52 / INDEX-VALUATION S3 收尾）。 | 1 | 85 |
| `tests/unit/test_provider_caps.py` | — | 2 | 35 |
| `tests/unit/test_quality.py` | — | 3 | 51 |
| `tests/unit/test_range_detail_logic.py` | 区间详情重构 · 纯逻辑单测（预设上限/匹配 + 组合覆盖/缺失 + 调仓时间戳）。 | 4 | 93 |
| `tests/unit/test_repair.py` | — | 4 | 231 |
| `tests/unit/test_rescue_service_p1.py` | 救市监测 P1 单测：动态宽基池联动 / 区段窗口指标 / 本地注记存储与冲突安全（离线合成）。 | 3 | 258 |
| `tests/unit/test_scan_and_texts.py` | 缓存键 / 数据版本 / 批量耗时文案 / 交易日定稿的纯函数测试（★2.04 / B1 第二层）。 | 3 | 102 |
| `tests/unit/test_scheduler.py` | — | 1 | 82 |
| `tests/unit/test_scheduler_gate.py` | — | 1 | 19 |
| `tests/unit/test_self_calc_maintenance.py` | 自算补数据维护服务单测（★2.52 / INDEX-VALUATION S3 收尾；全部离线打桩）。 | 6 | 256 |
| `tests/unit/test_sina_history.py` | — | 2 | 98 |
| `tests/unit/test_sina_market.py` | — | 1 | 54 |
| `tests/unit/test_stock_action_audit.py` | — | 2 | 187 |
| `tests/unit/test_stock_valuation.py` | 本地个股估值自算（阶段 B）纯计算 / 数据服务 / 自选组合接入单测（★2.47）。 | 3 | 444 |
| `tests/unit/test_tencent_market.py` | — | 1 | 27 |
| `tests/unit/test_theme_system.py` | 主题系统单测（★THEME-DARK T1–T4）：注册表 / 可扩展主题 / 旧配色翻译。 | 2 | 119 |
| `tests/unit/test_theme_tokens.py` | 主题 token 单测：浅/深两套齐全，关键文字对比度达标（★2.30 / THEME-DARK T0）。 | 1 | 49 |
| `tests/unit/test_ui_scale.py` | S2-3a · 界面比例尺的纯逻辑测试（不依赖 Qt / 不写用户偏好）。 | 1 | 41 |
| `ui/__init__.py` | — | 0 | 0 |
| `ui/crash_reporter.py` | 崩溃报告：把“软件突然没了”变成可复制的诊断文件。 | 3 | 235 |
| `ui/dialogs/__init__.py` | — | 0 | 0 |
| `ui/dialogs/bulk_download.py` | 批量预下载弹窗 (v5.8 · §7-A3)。 | 2 | 591 |
| `ui/dialogs/em_login.py` | 东财登录（**粘贴凭据**）对话框（★v6.73 / §7-B13 · S2-1）—— **唯一的登录入口**。 | 2 | 128 |
| `ui/dialogs/etf_flow_backfill.py` | 国家队跟踪 · 批量回补历史弹窗（★2.35 / ETF-FLOW-TOPIC §19 后续）。 | 3 | 373 |
| `ui/dialogs/etf_flow_history.py` | 国家队跟踪 · 历史回看日历弹窗（★2.31 / ETF-FLOW-TOPIC §16，含 C 按需回补）。 | 2 | 285 |
| `ui/dialogs/etf_flow_pool.py` | 宽基 ETF 份额专题 · 编辑 ETF 池弹窗（★2.30 / ETF-FLOW-TOPIC）。 | 2 | 166 |
| `ui/dialogs/etf_flow_round_editor.py` | 成本跟踪 · 调整轮次边界弹窗（★2.53 / 2026-12-19 底层与交互重写）。 | 2 | 1031 |
| `ui/dialogs/etf_flow_trend_groups.py` | 国家队跟踪 · 资金走势分组编辑弹窗（M2 ②）。 | 2 | 206 |
| `ui/dialogs/fill_model_help.py` | 「成交模型怎么选？」用户教学弹窗 (v6.17 · §7-B5)。 | 1 | 139 |
| `ui/dialogs/formula_overlay.py` | 行情页「公式叠加」编辑器（§7-B3 P4/P5 · v6.8 支持多副图）。 | 2 | 259 |
| `ui/dialogs/hithink_key.py` | 同花顺金融数据 API Key 配置对话框（★2.48）—— 设置页「账号与数据源」唯一入口。 | 2 | 138 |
| `ui/dialogs/import_futures.py` | — | 1 | 171 |
| `ui/dialogs/indicator_params.py` | `⚙` 指标参数窗口（v6.24 · §7-B8 R16）—— **内置项与用户配方共用同一个组件**。 | 2 | 240 |
| `ui/dialogs/library_transfer.py` | 函数总库导出/导入窗口（V3 Porcelain & Cobalt + V2 居中窗口）。 | 4 | 700 |
| `ui/dialogs/list_manager.py` | — | 1 | 43 |
| `ui/dialogs/manual_entry.py` | — | 1 | 181 |
| `ui/dialogs/offline_pack.py` | 离线数据包弹窗（DATA-PACK DP2）—— 导入预览/合并/覆盖/校验/回执 + 首次启动引导。 | 1 | 396 |
| `ui/dialogs/offline_pack_export.py` | 离线数据包 · 导出本机数据弹窗（DATA-PACK DP3）。 | 1 | 350 |
| `ui/dialogs/offline_pack_first.py` | 首次启动（空数据湖）二选一引导弹窗（DATA-PACK DP2）。 | 1 | 56 |
| `ui/dialogs/portfolio_edit.py` | 🧺 组合「编辑成分」对话框（★1.87 补漏：**手工增删改成分**）。 | 1 | 508 |
| `ui/dialogs/repair_preview.py` | 数据修复预演弹窗（P5 · 只读 UI）。 | 1 | 237 |
| `ui/dialogs/security_actions.py` | 标的双击操作确认对话框（★2.49）：加入自选 / 查看K线图（成分股与未来关联 ETF/LOF 共用）。 | 2 | 75 |
| `ui/dialogs/watchlist_picker.py` | 从自选股里挑选 → 批量移入某个分组（§7-B8 R2 的**第二种添加入口**）。 | 1 | 98 |
| `ui/download_hub.py` | 全局后台下载调度器 (v1.43 · §7-B11) —— 把"下载任务"的归属从**弹窗**搬到**主窗口**。 | 3 | 586 |
| `ui/download_jobs.py` | 下载任务的"数据与判据"件（★v6.70 / §4 体积债：从 `ui/download_hub.py` 拆出）。 | 3 | 183 |
| `ui/main_window.py` | — | 2 | 1306 |
| `ui/settings_registry.py` | 设置项的**唯一真源**（★v6.73 / §7-B13 · S2 路径表 **S2-0**）。 | 44 | 671 |
| `ui/theme.py` | 全局主题系统（★2.30 / THEME-DARK T0–T4）。 | 22 | 608 |
| `ui/theme_runtime.py` | 主题运行时（★THEME-DARK T1–T4）：把 `ui.theme` 的令牌落到 Qt 应用。 | 11 | 246 |
| `ui/views/__init__.py` | — | 0 | 0 |
| `ui/views/backtest.py` | 📐 市场回测 视图 —— 策略工作台（UI 1.22 = 「样板 A」：摘要条 + 右侧遮罩抽屉 + 结果吃满）。 | 2 | 876 |
| `ui/views/backtest_history.py` | 🗂 运行历史（§7-A4 · v1.37 立 · **v1.46 按样板重做**）—— 市场回测页第 4 个子页。 | 1 | 272 |
| `ui/views/backtest_module.py` | 📐 市场回测 —— 模块容器（子页全部上线）： | 1 | 66 |
| `ui/views/breadth_view.py` | 📊 M3「广度统计」—— 页面本体（§7-B1/B2 主案 STEP 5）。 | 1 | 330 |
| `ui/views/dashboard.py` | — | 1 | 247 |
| `ui/views/data_manager.py` | 🗄 数据管理 (v5.8 · §7-A3；v5.10 UX 加固；v5.11 勾选重设计) | 2 | 1037 |
| `ui/views/etf_flow.py` | 国家队跟踪（宽基 ETF 份额专题）· 页面（★2.30 / 按 design/2.30-etf-flow-ui 重设计）。 | 4 | 3316 |
| `ui/views/formula_hub.py` | ƒ 函数总库 —— 页面本体（★1.61 / §7-B16 · 方案书 `docs/plans/done/HUB.md`）。 | 1 | 131 |
| `ui/views/index_detail.py` | 指数估值 · 指数详情页（★2.46 / INDEX-VALUATION S2）。 | 2 | 633 |
| `ui/views/index_valuation.py` | 指数估值（★2.43 / INDEX-VALUATION）· 交易系统子分类主列表。 | 1 | 559 |
| `ui/views/param_sweep.py` | 🧪 参数研究 —— 页面装配（§7-B15 SW-5/6/7 · 薄壳 · ★v6.86 视觉返工版）。 | 1 | 402 |
| `ui/views/portfolio_view.py` | 🧺 组合页（★1.85 / §7-B17 · **P0 已交付 + P1 净值/持仓**）。 | 2 | 1678 |
| `ui/views/records.py` | — | 1 | 347 |
| `ui/views/review.py` | 🧭 复盘工作台（ReviewView）—— §9-U 版式收口 + §9-L 拆分（1.25）。 | 1 | 173 |
| `ui/views/scan_view.py` | 🌐 M2「全市场筛选」—— 页面本体（§7-B1/B2 主案 STEP 4）。 | 1 | 216 |
| `ui/views/settings_view.py` | ⚙ 设置页（★v6.73 / §7-B13 · 主案 **S2「系统设置双栏」** · 本文件 = 路径表 **S2-0** 的壳）。 | 2 | 272 |
| `ui/views/trading_desk.py` | 📈 行情工作台（Trading Desk）—— §7-B3 **P8 行情页整体重做** + §7-B6 **1.23 版式收口**。 | 1 | 498 |
| `ui/views/trading_system.py` | 交易系统（一级页面）· 可排序子分类容器（★2.30 / ETF-FLOW-TOPIC）。 | 4 | 271 |
| `ui/widgets/__init__.py` | — | 0 | 0 |
| `ui/widgets/adaptive_axis.py` | 坐标轴自适应公共件（§7-B4 · 全 App 唯一的"刻度/量程"来源）。 | 17 | 396 |
| `ui/widgets/annotation_catalog.py` | 画线类型的**目录**（v6.24 · §7-B8 R10/R11）—— **零 Qt、纯数据**。 | 7 | 118 |
| `ui/widgets/annotation_decos.py` | 画线类型的**附属图元**（v6.25 · §7-B8 R11）—— 档位 / 标签 / 箭头头这类"衍生画法"。 | 20 | 343 |
| `ui/widgets/annotation_draw_session.py` | 「在图上点出来」的**绘制会话**（v6.26 · §7-B9 STEP 1）—— 纯交互状态机，零业务。 | 1 | 138 |
| `ui/widgets/annotation_icons.py` | 画线类型的**图标绘制**（v6.24 · §7-B8 R10）—— 纯矢量、**不引入任何图片资源**。 | 3 | 133 |
| `ui/widgets/annotation_items.py` | 标注的**可复用图元小件**（v6.25 · §7-B8 R11）—— 与具体画线类型**无关**的底层零件。 | 14 | 262 |
| `ui/widgets/annotation_layer.py` | 用户标注交互层（§7-B3 ④ · P6）—— 画线 / 选中 / **逐个独立删除**。 | 1 | 614 |
| `ui/widgets/annotation_layouts.py` | 画线类型的**落点 / 回读 / 规范化**（v6.29 · §4 体积铁律的拆分，非新能力）。 | 36 | 360 |
| `ui/widgets/annotation_shapes.py` | 画线类型的**图元规格表**（v6.25 · §7-B8 R11「30+ 类型」落地）。 | 23 | 299 |
| `ui/widgets/annotation_tiles.py` | 画线类型目录的**可视件**（v6.24 · §7-B8 R10/R11）。 | 4 | 175 |
| `ui/widgets/backtest_export.py` | 📐 回测结果导出（1.22 · 自 `ui/views/backtest.py` 拆出，§9-L 体积债）。 | 6 | 159 |
| `ui/widgets/backtest_flow.py` | 📐 回测「运行流程」（1.22 自 `ui/views/backtest.py` 拆出 · §9-L 第二批后半）。 | 2 | 462 |
| `ui/widgets/backtest_history_ui.py` | 🗂 运行历史「版式 + 渲染」（§7-A4 · v1.37 立 · **v1.46 按样板重做**）。 | 9 | 665 |
| `ui/widgets/backtest_panes.py` | 📐 回测页「编辑卡片 + 配置抽屉」（1.22 · 样板 A 的 L3 层 · §9-L 拆分）。 | 9 | 460 |
| `ui/widgets/backtest_preview.py` | 回测页的**只读回放 / 复用参数 / 手动存档**（★2.04 / P2 拆件）。 | 1 | 101 |
| `ui/widgets/backtest_report.py` | 回测结果报告图 —— 单页 PNG「一图看懂」(v5.15 · §7-A2)。 | 6 | 242 |
| `ui/widgets/backtest_result.py` | 📐 回测「结果区」（L0 主角 · 1.22 自 `ui/views/backtest.py` 拆出 · §9-L 第二批）。 | 2 | 494 |
| `ui/widgets/backtest_strategy.py` | 📐 回测「策略库桥接」（1.22 自 `ui/views/backtest.py` 拆出 · §9-L 第二批后半）。 | 1 | 266 |
| `ui/widgets/backtest_summary_bar.py` | 📐 回测页「配置摘要条」（1.22 · 样板 A · 渐进披露的 L2 层）。 | 1 | 128 |
| `ui/widgets/backtest_xlsx.py` | 📊 回测结果导出为 .xlsx（§7-A2 · v1.36）—— 用 openpyxl **内嵌真正的图表**。 | 6 | 136 |
| `ui/widgets/breadth_chart.py` | 📊 M3 图表的**显示选项目录**（★1.73 起：图本体已搬到 `ui/widgets/breadth_rows.py`）。 | 0 | 25 |
| `ui/widgets/breadth_flow.py` | 📊 M3「广度统计」—— 运行流程（范围解析 / 扫描 / ⚡增量 / ⟳全量重算 / 区间切片 / 指数链）。 | 1 | 979 |
| `ui/widgets/breadth_items.py` | 📋 M3「统计项」面板：一行一个**判定变量**（★1.73 / §7-B16 期 1）。 | 2 | 190 |
| `ui/widgets/breadth_layout.py` | 📊 M3「广度统计」—— 版式装配（§7-B1/B2 主案 E 节 · 样板 A，与 M2 `scan_layout` 同款） | 5 | 490 |
| `ui/widgets/breadth_plan_flow.py` | M3「多方案」流程（★1.77 从 `breadth_flow` 拆出 · RULES §4 拆件候选①）。 | 1 | 303 |
| `ui/widgets/breadth_relation_flow.py` | M3「与指数的关系」视图流程（★1.77 从 `breadth_flow` 拆出 · 拆件候选①）。 | 1 | 184 |
| `ui/widgets/breadth_result.py` | 📊 M3「广度统计」—— 结果区状态（空态 / 忙碌态；L0 的图表本体在 `breadth_rows.BreadthRowsChart`）。 | 1 | 58 |
| `ui/widgets/breadth_rows.py` | 📊 M3「多统计项」：**多行小图**（每项一行：柱 + 5 周均线）+ 底部固定指数副图（★1.73 / §7-B16 期 1）。 | 2 | 421 |
| `ui/widgets/calendar_heatmap.py` | GitHub 风格「每日净额日历热力图」(Dashboard · C1)。 | 1 | 261 |
| `ui/widgets/chart_host.py` | 图表宿主「多窗格」（§7-B3 B② · P2）。 | 2 | 448 |
| `ui/widgets/chart_layers.py` | 「图层协议」的公共件（§7-B3 D4 · v6.7）。 | 3 | 77 |
| `ui/widgets/chart_pane.py` | 图表宿主的「单个窗格」最小抽象（§7-B3 B② · P0）。 | 1 | 107 |
| `ui/widgets/chart_style.py` | 图表外观与常用绘制的唯一收敛点 (v5.12 · §9-O7)。 | 18 | 334 |
| `ui/widgets/chip_mru.py` | 工具行 chips 的「最近使用优先」解析（v6.21 · §7-B6 STEP 3c）—— **纯函数、零 Qt、零状态**。 | 6 | 85 |
| `ui/widgets/condition_gate.py` | ② 买卖「条件组 Gate」控件 (v2) —— 支持多条件积木行 + 满足计数。 | 2 | 289 |
| `ui/widgets/custom_widgets.py` | — | 24 | 781 |
| `ui/widgets/desk_annotations.py` | ✎ 用户标注（画线）行为（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6）。 | 1 | 152 |
| `ui/widgets/desk_chips.py` | 工具行 chips（"最近使用优先"）（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6）。 | 1 | 228 |
| `ui/widgets/desk_data.py` | 行情取数与口径（周期 / 复权 / 分钟档位）（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6）。 | 1 | 794 |
| `ui/widgets/desk_formula.py` | ƒ 用户公式：编辑 / 编译 / 资产化 / 互送（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6）。 | 1 | 409 |
| `ui/widgets/desk_layers.py` | 行情工作台的"渲染装配"：显示用行情 + 统一图层 + 自适应坐标轴（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6）。 | 1 | 357 |
| `ui/widgets/desk_layout.py` | 行情工作台的**版式装配**：顶栏两行 + 左栏（图标轨 + 四页）（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6）。 | 3 | 625 |
| `ui/widgets/desk_panel.py` | 行情工作台的「图标轨 + 分页面板」（v6.21 · §7-B6 STEP 4）—— **纯容器、零业务**。 | 3 | 220 |
| `ui/widgets/desk_readout.py` | 读数条的业务翻译（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 5/6）。 | 1 | 80 |
| `ui/widgets/desk_watch.py` | ★ 自选股（1.23 自 `ui/views/trading_desk.py` 拆出 · §7-B6 STEP 6；v6.24 加分组 · §7-B8 R1/R2）。 | 1 | 523 |
| `ui/widgets/download_bar.py` | 主窗口底部的**下载状态条** (v1.43 · §7-B11) —— 后台下载时的唯一全局可见出口。 | 1 | 232 |
| `ui/widgets/download_queue_panel.py` | 下载队列面板 (v1.43 · §7-B11) —— **主窗口内的浮层**，不是独立窗口。 | 4 | 340 |
| `ui/widgets/draw_overlay.py` | 公式叠层的**唯一渲染器**（§7-B3 B③ · P3）。 | 4 | 239 |
| `ui/widgets/etf_cost_parts.py` | 国家队跟踪 · 成本跟踪页组件（★2.53 / design/2.53-etf-cost-tracking）。 | 18 | 1363 |
| `ui/widgets/etf_flow_m2.py` | 国家队跟踪 M2 组件：摘要卡 / 双向强度条 / 归一化份额折线图 / 可点选图例。 | 7 | 442 |
| `ui/widgets/etf_flow_parts.py` | 宽基 ETF 份额专题 · 视觉组件与 token 化 QSS（★2.30 / ETF-FLOW-TOPIC + THEME-DARK T0）。 | 16 | 751 |
| `ui/widgets/etf_flow_specs.py` | 宽基 ETF 份额专题 · 视图规格注册表（★2.30 / ETF-FLOW-TOPIC P0；M2 2.36）。 | 5 | 46 |
| `ui/widgets/etf_flow_table.py` | 宽基 ETF 份额专题 · 专业明细表（QTableView + QAbstractTableModel + Delegate）。 | 9 | 621 |
| `ui/widgets/etf_rescue_parts.py` | 救市监测页组件（★2.57 / RESCUE-MONITOR，对齐 design/2.57-rescue-monitor/index.html v3）。 | 15 | 983 |
| `ui/widgets/formula_hub_panel.py` | ƒ 函数总库的**统一浮窗**（★1.61 / §7-B16 · H7「用户实测后重做」）。 | 2 | 160 |
| `ui/widgets/function_segments.py` | ① 多函数段编辑器 (阶段A) —— 把单段粘贴升级为「多段共享变量池」。 | 1 | 156 |
| `ui/widgets/gate_hint.py` | 🚦 三道闸的**"看得见"部件**（★1.74 / §7-B16 期 2）。 | 3 | 224 |
| `ui/widgets/history_kinds.py` | 「🗂 运行历史」的 kind **声明式注册表**（§7-A4 · v1.46 重做）。 | 18 | 134 |
| `ui/widgets/history_parts.py` | 运行历史页的**纯显示小件**（★2.04 / P2 拆件）。 | 3 | 171 |
| `ui/widgets/hub_editor.py` | ƒ 函数总库的**编辑器**（★1.61 / §7-B16 · H2 · 方案书 `docs/plans/done/HUB.md`）。 | 1 | 165 |
| `ui/widgets/hub_float_list.py` | 浮窗里的**统一列表**：本页方案 + 函数资产（★1.61 / §7-B16 · H7「用户实测后重做交互」）。 | 1 | 387 |
| `ui/widgets/hub_flow.py` | ƒ 函数总库的**行为层**（★1.61 / §7-B16 · H2；约定同 scan_flow：状态在页面，行为在这）。 | 3 | 538 |
| `ui/widgets/hub_latest.py` | 「总库有更新版」的**提示 + 显式更新**（★1.61 / §7-B16 H4 · 两处桥接共用一份口径）。 | 1 | 81 |
| `ui/widgets/hub_layout.py` | ƒ 函数总库的**版式装配**（★1.61 / §7-B16 · H2 · 设计稿 = `design/1.60-formula-hub/a-双栏管理台`）。 | 7 | 347 |
| `ui/widgets/index_detail_charts.py` | 指数详情页自绘图表（★2.46 / INDEX-VALUATION S2）。 | 13 | 633 |
| `ui/widgets/index_detail_data_panes.py` | 指数详情 · 数据类标签页（★2.46 / INDEX-VALUATION S2）。 | 5 | 424 |
| `ui/widgets/index_detail_metric_panes.py` | 指数详情 · 图表类标签页（★2.46 / INDEX-VALUATION S2）。 | 6 | 633 |
| `ui/widgets/index_detail_parts.py` | 指数详情页视觉组件与 token 化 QSS（★2.46 / INDEX-VALUATION S2）。 | 9 | 529 |
| `ui/widgets/index_detail_tables.py` | 指数详情页数据表（★2.46 / INDEX-VALUATION S2）。 | 5 | 253 |
| `ui/widgets/index_val_parts.py` | 指数估值 · 视觉组件与 token 化 QSS（★2.43 / INDEX-VALUATION）。 | 11 | 475 |
| `ui/widgets/index_val_table.py` | 指数估值 · 主表（QTableView + QAbstractTableModel + Delegate，★2.43）。 | 8 | 653 |
| `ui/widgets/indicator_panes.py` | 行情页「内置副图」的内容构建（v6.8 从当时的 `ui/views/market.py` 搬出，SRP）。 | 2 | 38 |
| `ui/widgets/kpi_card.py` | 小号 KPI 卡的**唯一实现**（★R1：从 `scan_result` 抽出来，给参数研究页共用）。 | 3 | 49 |
| `ui/widgets/layer_model.py` | 配方库 / 图层的**单一真源**（v6.24 · §7-B8 R13/R5）—— **零 Qt、纯数据 + 纯规则**。 | 4 | 337 |
| `ui/widgets/offline_pack_parts.py` | 离线数据包弹窗的纯展示件（DATA-PACK DP2）—— 不碰文件/线程，方便单测与复用。 | 13 | 165 |
| `ui/widgets/portfolio_changes.py` | 🧺 组合「调仓记录」的**列表渲染件**（★1.90 从富文本改成控件，用户 2026-10-28： | 4 | 189 |
| `ui/widgets/portfolio_parts.py` | 🧺 组合页的**零件**（★1.90 从 `ui/views/portfolio_view.py` 拆出：那页已 1391 行）。 | 4 | 107 |
| `ui/widgets/readiness_flow.py` | 「就绪度体检 + 补齐数据」的**两页共用控制器**（§7-B1/B2 主案 D6 · v6.39）。 | 5 | 531 |
| `ui/widgets/relation_card.py` | 🧮 M3「与指数的关系」量化卡（★1.75 / §7-B16 期 3 · 设计稿 D 页右半）。 | 1 | 227 |
| `ui/widgets/relation_chart.py` | 🔗 M3「与指数的关系」两张小图（★1.75 / §7-B16 期 3）。 | 4 | 150 |
| `ui/widgets/review_charts.py` | 复盘页的**图表渲染（日历 / 月度 / 持仓时长）**（1.25 自 `ui/views/review.py` 拆出 · §9-L）。 | 1 | 251 |
| `ui/widgets/review_editor.py` | 复盘页的**当日清单 + 编辑卡 + 孤儿单缝合**（1.25 自 `ui/views/review.py` 拆出 · §9-L）。 | 1 | 311 |
| `ui/widgets/review_flow.py` | 复盘页的**筛选 + 时间导航 + 视图刷新**（1.25 自 `ui/views/review.py` 拆出 · §9-L）。 | 1 | 197 |
| `ui/widgets/review_layout.py` | 复盘页的**版式装配**（1.25 自 `ui/views/review.py` 拆出 · §9-L 拆分 + §9-U 收口）。 | 1 | 310 |
| `ui/widgets/review_playback.py` | 复盘页的**交易回放渲染**（1.25 自 `ui/views/review.py` 拆出 · §9-L）。 | 1 | 246 |
| `ui/widgets/scan_enrich.py` | 扫描后**分批补全**行业/估值（★v6.74 · §7-B13）—— 用户 2026-09-27 拍板。 | 2 | 166 |
| `ui/widgets/scan_enrich_flow.py` | 扫描后的**行业 / 估值补全调度**（★2.04 / P2 拆件）。 | 1 | 183 |
| `ui/widgets/scan_flow.py` | 🌐 M2「全市场筛选」—— 运行流程（范围解析 / 后台线程 / 进度回执 / 切日期 / 跳行情）。 | 3 | 746 |
| `ui/widgets/scan_layout.py` | 🌐 M2「全市场筛选」—— 版式装配（§7-B1/B2 主案 E 节 · 样板 A） | 5 | 519 |
| `ui/widgets/scan_result.py` | 🌐 M2「全市场筛选」—— 结果渲染（KPI 行 + 结果表 + 空态）。 | 4 | 292 |
| `ui/widgets/scan_strategy_bridge.py` | M2/M3「筛选方案」载入 / 存为 / 管理 桥接（§7-B12 P3）。 | 1 | 160 |
| `ui/widgets/screenshot_gallery.py` | — | 1 | 172 |
| `ui/widgets/settings_render.py` | 设置项**控件工厂**（★v6.73 / §7-B13 · S2-0）—— "类型 → 控件" 的**唯一映射**。 | 6 | 80 |
| `ui/widgets/styles.py` | 全站**样式唯一定义处**（★1.59 / §7-B14 批3 自 `custom_widgets.py` 原样搬出）。 | 12 | 489 |
| `ui/widgets/summary_chip.py` | 摘要条胶囊（chip）的**唯一样式来源**（★1.64 · M2/M3 视觉重塑 STEP 1）。 | 3 | 41 |
| `ui/widgets/sweep_chart.py` | 参数稳健性研究（§7-B15）· 图表区（SW-6）。 | 9 | 916 |
| `ui/widgets/sweep_comp_timeline.py` | 区间详情 · 组合成分时间轴（2026-12-16）。 | 2 | 252 |
| `ui/widgets/sweep_compare.py` | 🧪 参数研究 —— **研究快照 A/B 对比**（★1.79 / §7-B15 第二轮③ · 用户 2026-10-16「就开 B15 第二轮」）。 | 5 | 152 |
| `ui/widgets/sweep_cost.py` | 🧪 参数研究 —— **成交成本与成本敏感性**（★1.79 / §7-B15 第二轮① · 用户 2026-10-17 重做）。 | 4 | 341 |
| `ui/widgets/sweep_form.py` | 参数稳健性研究（§7-B15）· 左栏研究设置面板（SW-5）。 | 1 | 649 |
| `ui/widgets/sweep_input.py` | 🧪 参数研究 —— **输入侧**（★1.66 拆件：页面刷新 + 策略/标的联动）。 | 1 | 204 |
| `ui/widgets/sweep_parts.py` | 🧪 参数研究 —— **表单构件原语**（★R2 拆件）。 | 9 | 100 |
| `ui/widgets/sweep_pool.py` | 池化（组合层）—— **设置进「研究设置」，结果进结果区**（★1.87 重做）。 | 7 | 321 |
| `ui/widgets/sweep_range_chart.py` | 区间详情 · 大图控件（2026-12-16 重做）。 | 2 | 628 |
| `ui/widgets/sweep_range_comp_panel.py` | 区间详情 · 组合成分页（2026-12-16）。 | 1 | 160 |
| `ui/widgets/sweep_range_dialog.py` | 区间详情弹窗（2026-12-16 完全重做）。 | 1 | 775 |
| `ui/widgets/sweep_range_guide.py` | 区间详情 · 教学引导（顶部引导条 + 「？怎么用」浮层，2026-12-16）。 | 3 | 169 |
| `ui/widgets/sweep_range_presets.py` | 区间详情 · 右侧自动切块预设面板（2026-12-16）。 | 1 | 144 |
| `ui/widgets/sweep_range_style.py` | 区间详情重做 · 样式与小组件（2026-12-16）。 | 4 | 147 |
| `ui/widgets/sweep_regimes.py` | 参数研究 —— **切块与区间**（2026-12-16 重做接线）。 | 1 | 120 |
| `ui/widgets/sweep_results.py` | 🧪 参数研究 —— **结果装配与渲染**（★R0 拆件；原 `ui/views/param_sweep.py` 的"统计装配 + 展示 + 存快照"）。 | 1 | 374 |
| `ui/widgets/sweep_run_form.py` | 🧪 参数研究 —— **运行面板**（★R2 拆件；左栏第 ⑤ 步「交易次数门槛」+ 第 ⑥ 步「运行」）。 | 1 | 113 |
| `ui/widgets/sweep_snap_card.py` | 🧪 参数研究 —— ⑨ **研究快照卡**（★R5b · 设计稿 p2 的 `#p2-hist`）。 | 2 | 294 |
| `ui/widgets/sweep_ui.py` | 参数研究的轻量 UI 编排件（2026-12-09；2026-12-16 区间详情重做接线）。 | 3 | 78 |
| `ui/widgets/symbol_pick.py` | 选标的的**共用件**（★用户 2026-10-01 追加需求：*"标的要像 M1 一样 —— 手输 + 额外一个「选择」按钮， | 6 | 175 |
| `ui/widgets/watch_row_delegate.py` | 自选清单的**行绘制**（v6.24 · §7-B8 R15 / 2b 余项）：`名称 · 代码（右对齐）· 涨跌列`。 | 3 | 116 |
| `ui/widgets/watch_sort_list.py` | 自选清单的**拖拽排序列表**（v6.24 · §7-B8 R15）—— 用"三道闸"防误触。 | 1 | 70 |
| `ui/widgets/yearly_review.py` | — | 1 | 126 |
| `ui/workers.py` | 全 app 的 QThread 门面（★2.04 / P2 拆件后只做再导出）。 | 0 | 71 |
| `ui/workers_backtest.py` | 回测 / 参数扫描 / 组合池化类 QThread（★2.04 / P2 拆件）。 | 3 | 152 |
| `ui/workers_core.py` | 任务竞态守卫（★2.04 / P2 拆件）。 | 1 | 34 |
| `ui/workers_download.py` | 批量下载 / 网络自检 / 缓存清理 / 更新检查类 QThread（★2.04 / P2 拆件）。 | 7 | 648 |
| `ui/workers_etf_flow.py` | 宽基 ETF 份额专题 · 后台刷新线程（★2.30 / ETF-FLOW-TOPIC M1）。 | 6 | 140 |
| `ui/workers_imports.py` | 期货交割单解析 worker（★2.04 / P2 拆件）。 | 1 | 28 |
| `ui/workers_index.py` | 指数估值 · 后台刷新线程（★2.43 / INDEX-VALUATION）。 | 3 | 80 |
| `ui/workers_pack.py` | 离线数据包后台任务（DATA-PACK DP2/DP3）—— QThread 只允许出现在 ui/workers*.py。 | 4 | 140 |
| `ui/workers_repair.py` | 数据修复 Worker（P5）。线程只做调度，闸门/备份/替换全在 data/repair.py。 | 1 | 34 |
| `ui/workers_scan.py` | 扫描 / 成分股 / 就绪度 / 日历类 QThread（★2.04 / P2 拆件）。 | 8 | 241 |
| `ui/workers_sync.py` | 同步类小 worker（★2.04 / P2 拆件）。 | 7 | 187 |
| `ui/workers_throttle.py` | 下载节流 / 交易日历注入的**无 Qt 辅助件**（★2.04 / P2 拆件）。 | 4 | 98 |

> 共 425 个 .py 文件。
