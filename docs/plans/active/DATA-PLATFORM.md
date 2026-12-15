---
status: active
topic: 数据底层平台与下载提速（provider / 目录 / 调度 / 存储 / 资产扩展）
read_when: 要改数据湖、下载、取数接口，或新增 ETF/港股/期货/财报/分钟数据时
skip_if: 只改某个页面的展示或文案
verified: 2026-12-15
---

# 数据底层重构与下载提速方案 · ★2.22（P1/P2/P3 完成；P4-1/P4-2/P4-4 完成；P4-3/P4-5 待做；P5 收尾）

> **现状（2026-12-15 核对）**：主体已完成（P1/P2/P3、P4-1 ETF、P4-2 财报估值、P4-4 期货、P5 质量体检/修复/压实/只读审计）。
> **未完成**：P3-5 catalog 驱动启动检查（用户拍板暂缓）；P4-3 港股（暂缓）；P4-5 分钟线（口径已定、暂缓待定）；
> P5 冷热分层（不做，228MB 无收益）；受控实机修复演练（等真实自动候选）。因此保留在 `active/`。
>
> **用户 2026-11-04 明确**：现有下载链路是早期按 A 股日线设计的，面对港股 / ETF / 期货 /
> ROE·PE·PB·财报 / 分钟线会越来越乱；同时“5000 多只全 A 下载要 1 小时 20 分”不可接受。
> 本文是**架构方案 + 执行清单**，只做设计，不含代码改动；所有数字都来自本机实测（匿名档），
> 不靠估算。目标是**低耦合、高内聚**，不是把更多逻辑堆进 `sync_service.py`。

---

## 0. 结论摘要（先看四条）

1. **80 分钟不是调度参数的小问题**：单只新浪日线 2.2–3.2s；16 只并发 K=1/4/8 的吞吐分别是
   **0.34 / 0.95 / 1.04 只/秒**，加到 8 并发几乎不涨，5000 ÷ 1.04 ≈ **80 分钟**。
   ⇒ 继续加并发只会更接近限流边界，**必须换数据路径**。
2. **全市场当天快照可以 1 分钟内拿完**：东财 `clist` 56 页 / 5563 行实测 **52.4s**，
   106 行/秒，无冷却；单日快照 parquet 写入仅 **17ms**。日更应从“5000 次单只请求”改为
   “56 次分页 + 1 个日分区文件”。
3. **首次全量历史不再阻塞用户**：用户拍板“**打开可用，后台慢慢补**”。首屏只依赖启动与
   最近快照；全历史由后台低优先级队列补齐，UI 显示覆盖率，不要求用户等 80 分钟。
4. **存储不先入为主**：per-symbol / 日期分区 / 混合三种布局做**同数据集 benchmark**，
   按实测分数直接选优；开发期没有长期用户，**不为兼容旧数据而放弃更优结构**，
   迁移失败可回滚。

### 0.1 2026-11-05 现状修正（本版重写的原因）

- P0/P1/P2 **已提交**（2.05 / 2.06 / 2.07）；当前版本 **2.09**。
- 存储选型已落地：**A 混合**（symbol 历史 + 每日快照），不再是“待迁移”；
- 日更快照 **117s**；启动检查、backfill、正式覆盖率、统一读门面已接；
- 2.08 发生 bootstrap 复权污染，已修复并加质量闸门；东财/腾讯直连默认关闭；
- 2.09 补齐北交所/新股/滞后数据，花名册 4955 → 5577；
- 因此原 P3/P4 中“存储迁移、登录待实测、首次打开未做”等条目已过时，
  本版改为 **P3 catalog/planner/scheduler → P4 资产扩展**。

---

## 1. 已拍板口径（实现时不得再反复）

| 议题 | 决定 | 落地要求 |
|---|---|---|
| **登录态** | **匿名档 + 登录档两条都走** | 每条 provider 明确 `auth_mode` 能力；界面显示当前档位；**必须登录才能用的功能要硬提醒**，不许静默降级成“没数据” |
| **首次全量** | **打开可用，后台补全** | 启动/首屏不等待 5000 只全历史；先给最近快照/自选/当前标的；后台队列补历史并显示进度/覆盖率 |
| **存储迁移** | **benchmark 直接选优** | 不因“怕影响现有数据”而保留明显更差的布局；开发期可重建；保留回滚开关与旧读路径 |
| **候选源** | **允许引入并实测** | 腾讯 / 网易 / Baostock / 东财登录档等都可进 benchmark；先验证许可、稳定性、字段口径，再决定是否进生产 |
| **ETF 口径** | 货币 ETF 保留；复权失败退回不复权 + 标注 | 沿用 `ETF-LOF.md` §8，本方案不重复定义 |
| **不做** | 港股通 / 场外 QDII / 全市场分钟线默认下载 | 见 §9；分钟只做自选/当前标的按需 |

---

## 2. 实测边界（2026-11-04，本机匿名档）

| 路径 | 实测 | 说明 |
|---|---|---|
| 东财 `clist` 全市场快照 | **52.38s / 56 页 / 5563 行**，106 行/秒 | 无冷却；单页 100 行 |
| 东财 `ulist` 100 只 | **2.035s / 批** | 适合小池/自选，不是全市场最优 |
| 新浪单只日线 | **2.2–3.2s / 只** | `stock_zh_a_daily`，2024 起 |
| 新浪 16 只 K=1 | **47.71s**，0.34 只/秒 | 串行基线 |
| 新浪 16 只 K=4 | **16.92s**，0.95 只/秒 | 并发有收益，但开始受源侧约束 |
| 新浪 16 只 K=8 | **15.44s**，**1.04 只/秒** | 单只延迟升到 7.6s，吞吐不再涨 |
| 东财单只历史（匿名） | 0.58–0.67s，**RemoteDisconnected** | 匿名不可用；登录档需另测 |
| 2000 行 parquet（热/冷） | 写 4ms / 读 2ms；冷写 153ms | 单文件读写不是主瓶颈 |
| 5600 行单日快照 parquet | **写 17ms / 读 10ms** | 日期分区写入极便宜 |
| 当前策略 | `interval=0.6s`、默认 K=2 | 5000 只理论/实测均落在 50–80 分钟 |

**结论**：当前链路的瓶颈是“**请求粒度 + 源侧吞吐**”，不是 pandas、不是磁盘。
日更必须走批量快照；首次全量必须异步化或换 provider。

> 上表与链路是 **P1 前**的基线，保留作为“为什么改”的证据；P1 后已走
> 日快照 + 合并（见 §4.5 / §6 P1）。

### 2.1 P0 首轮实测（`scripts/bench_data.py`，2026-11-04）

**网络 provider（小样本，匿名档）**

| provider | 实测 | 备注 |
|---|---|---|
| 东财 `clist` | 2 页 p50 **525ms**，190 行/秒；56 页全市场 **52.4s / 5563 行** | 日更首选 |
| 东财 `ulist` | 100 只 **2.0s** | 小池/自选 |
| 新浪单只 K=1 | p50 **4.19s**，173 行/秒（8 只） | 单只历史慢 |
| 新浪单只 K=4 | p50 **3.68s**，186 行/秒（8 只） | 并发收益有限 |
| 腾讯历史 | K=1 p50 **0.59s**，868 行/秒；K=4 p50 1.25s | **可用**；单次 640 根上限 |
| 网易历史 | 3/3 **502 Bad Gateway** | 当前环境不可用，暂不进生产 |
| 东财单只历史 | 2/2 `RemoteDisconnected` | 匿名档不可用；登录档待测 |
| Baostock | 未安装 | 脚本可检测；待引入后实测 |

**存储布局（5000 只 × 250 / 1000 天，合成数据）**

| 布局 | setup（250/1000 天） | 单只读 | 日更 | 横截面 | 文件数 |
|---|---|---|---|---|---|
| **A 混合** | 42.3s / 56.4s | **10.7ms / 7.8ms** | **26.6ms / 34.3ms** | 7.6ms / 4.4ms | 4971 |
| B 日期分区 | 5.2s / 17.1s | 146.8ms / **521.5ms** | 28.3ms / 44.5ms | 4.5ms / 4.1ms | 251/1001 |
| C 纯 symbol | 42.0s / 45.3s | 5.0ms / 4.0ms | **47.2s / 53.0s** | **19.2s / 17.5s** | 4969 |

> 结论：**C 的日更/横截面不可接受**；B 的单只读随历史长度线性恶化（1000 天已 521ms），
> 不满足“单股 <100ms”；**A 混合布局胜出**（setup 是一次性的，日更只写 1 个快照文件）。
> 该结论写入 §5.3，作为最终选型。

---

## 3. 现有链路与根因

当前路径：

```text
UI DownloadHub
  → SyncWorker（逐只循环）
    → MarketSyncService.refresh_one
      → lake.load_data(symbol)
      → AkShareFeed.fetch_a_share_daily（新浪单只，失败降级东财）
      → merge
      → lake.save_data(symbol)
```

| # | 根因 | 证据 |
|---|---|---|
| 1 | **用单只接口做全市场日更** | `data/sync_service.py:533` 每只 `_fetch`；`data/akshare_feed.py:548` 新浪单只 |
| 2 | **快照通道只做“恰好缺一天”的兜底** | `data/sync_service.py:518` `_try_apply_spot`；首次/全量/缺口 >1 天仍逐只 |
| 3 | **按 symbol 存储，日更 = 5000 次文件读写** | `data/market_db.py:25` 每个 zone 下 `symbol.parquet` |
| 4 | **没有 provider / asset 抽象** | `em_market.clist_page` 硬编码 `EM_FS_A`；`secid` 只认 A 股 |
| 5 | **全局一个节流器，通道互相抢额度** | `ThrottlePolicy.interval=0.6`；`RateGovernor` 全局 |
| 6 | **没有目录/清单，无法只补缺口** | 每轮都要 `load_data`/`stat` 才知道本地末日 |

> `data/lake_schema.py` 已有声明式 schema，但文件头自己写明“**没有生产代码读取**”；
> `fin_report` / `valuation` / `kline_min` 只有目录，没有写入管线。这不是“补一个下载函数”，
> 而是缺一层数据平台。

---

## 4. 目标架构（六层）

保持 `core / data / ui` 三层不变，在 `data/` 内长出平台层；UI 仍只经 `SyncService` 门面。

```text
UI (workers_download) → SyncService facade → Pipeline
  ├─ Planner      计划：bootstrap / daily / repair / minute
  ├─ Scheduler    调度：按 provider/channel 限流、优先级、重试、熔断
  ├─ Providers    适配：东财 / 新浪 / 腾讯 / 网易 / Baostock / ...
  ├─ Store        存储：符号历史 + 日期快照（或 benchmark 选出的布局）
  └─ Catalog      清单：dataset/asset/last_date/rows/source/schema_version
```

### 4.1 目录建议

```text
data/
  contracts.py          # AssetId / DatasetSpec / QualityReport / schema_version
  providers/
    base.py             # Provider 协议 + Capabilities + RatePolicy
    eastmoney.py        # clist / ulist / 单只 bars / 财报
    sina.py             # A 股日线 / 分钟 / 批量报价
    tencent.py          # 候选：批量快照 / 历史
    netease.py          # 候选：单只全历史 CSV
    baostock.py         # 候选：历史（需实测）
    registry.py         # dataset+market → provider 优先级与降级链
  catalog.py            # SQLite（stdlib）清单；不新增重型依赖
  store.py              # Store 接口 + 日期/符号分区实现
  planner.py            # 只生成缺口任务
  scheduler.py          # 按 provider/channel 的令牌桶与优先级
  pipeline.py           # 编排；幂等、断点、校验
  sync_service.py       # 保留现有 API，内部改走 pipeline
```

### 4.2 数据契约

不要把股票、ETF、期货、财报塞进同一张宽表。用 `DatasetSpec` 声明：

```text
AssetId(market=CN/HK, code, asset_type=stock/etf/index/future)
DatasetSpec(
  name=bar_daily / bar_minute / quote_snapshot / valuation_daily /
       fin_report / corporate_action / roster / calendar,
  primary_key=(asset, date[, period]),
  partition=date | symbol | month,
  required/optional columns,
  adjust=none/qfq,
  calendar=CN/HK,
  currency=CNY/HKD,
  schema_version
)
```

每行带 `source / fetched_at / asof / adjust / schema_version`；财报另带
`report_date / announce_date / statement_type`。以后加资产/数据集只注册，不改 UI 主逻辑。

### 4.3 Provider 能力表

```text
capabilities:
  bulk_snapshot       # 一次多只/全市场快照
  bulk_history        # 一次多只历史（若有）
  per_symbol_history  # 单只历史
  minute
  fundamentals
  max_batch
  rate_limit
  auth_required
```

编排器只问能力，不写 `if 股票/ETF/期货`。provider 失败返回
`QualityReport(provider, requested, returned, errors, latency, throttled)`，
不再用“空表 = 没数据”混淆网络失败与真没数据。

### 4.4 读门面

`MarketDataStore.history(symbol)` / `cross_section(date)` 是唯一读口：

- 历史文件与日快照在这里合并；
- M2/M3 不直接读目录，避免布局变化传染到页面；
- 旧 `MarketSyncService.status/refresh_one` 保留签名，内部改走新管线。

### 4.5 当前实现状态（2026-11-05，2.09）

| 能力 | 状态 | 边界 |
|---|---|---|
| 日更快照 + 本地合并 | ✅ 2.05/2.06 | 117s；A 股主路径 |
| 启动检查 + 自动 backfill | ✅ 2.06 | 只读 footer；低优先级队列 |
| 统一读门面 | ✅ 2.06（部分） | `history` / `cross_section` / `status` 已接 |
| 匿名/登录能力表 + registry | ✅ 2.07 | 能力表是静态登记，不是调度器 |
| 登录东财直连 | ✅ 实测；⚠ 默认关 | qfq 口径不等价；预算 300/日 |
| 新浪/腾讯备源 | ✅ | 腾讯默认关；北交所 `bj` 已修 |
| 新股/北交所覆盖 | ✅ 2.09 | 快照新股入册；349 北交所后置 |
| catalog / planner / scheduler | ✅ P3 完成（catalog/planner/scheduler/UI/预取） | P4 |
| 财报/ETF/期货 | ✅ 2.13–2.15 | 财报/估值、ETF、期货均已独立分区并接取数 |
| 港股/分钟 | ❌ | 港股暂缓；分钟只按需，P4-3/P4-5 待做 |

**当前不是“缺一个下载函数”**：取数、快照、备源都有了；缺的是**目录、计划、调度**
这三层，把“脚本能做”变成“每天自动知道该做什么”。

---

## 5. 存储 benchmark（先测后选）

### 5.1 候选布局

| 方案 | 结构 | 优点 | 风险 |
|---|---|---|---|
| **A. 混合（推荐先测）** | 历史 `symbol.parquet` + 当日 `date.parquet` | 单股查询快；日更只写 1 个文件 | 读要合并两处；需 catalog 指针 |
| **B. 日期分区** | `market/cn/date=YYYY-MM-DD/part.parquet` | 全市场日更/横截面最好 | 单股历史要扫多文件；需列裁剪/索引 |
| **C. 符号分区** | 当前结构 + catalog + 批量追加 | 改动最小 | 日更仍 5000 次写；冷缓存可到 10 分钟 |

### 5.2 Benchmark 工作负载

用合成数据（不依赖用户库）：

- 规模：5000 只 × 250 / 1000 / 4000 个交易日；
- 操作：
  1. 追加一个交易日（全市场）；
  2. 读单只全历史；
  3. 读某日全市场截面；
  4. 500 只自选批量读；
  5. 全市场 250 日扫描；
  6. 冷缓存 / 热缓存各一遍；
- 指标：p50/p95 延迟、文件数、磁盘占用、写入原子性、迁移耗时；
- 评分：按 UI 实际权重（单股读、日更、横截面、磁盘）加权，**直接选总分最高**。

### 5.3 决策（2026-11-04 P0 实测后定稿）

**选 A 混合布局**：

- 5000×250：A 单只读 **10.7ms**、日更 **26.6ms**；B 单只读 **146.8ms**、日更 28.3ms；
- 5000×1000：A 单只读 **7.8ms**、日更 **34.3ms**；B 单只读 **521.5ms**、日更 44.5ms；
- C 纯 symbol 的日更 **47–53s**、横截面 **17–19s**，直接淘汰；
- A 的代价是 setup 42–56s（一次性）和约 5000 个文件；换来的单股历史读与日更都最好。

落地要求：

- 历史仍按 symbol；每天新增一个 `bar_daily_snapshot/YYYY-MM-DD.parquet`（含全市场）；
- `MarketDataStore` 统一做“历史 + 快照”合并读，页面不感知布局；
- catalog 用 SQLite（stdlib）；查询引擎先 pyarrow dataset；DuckDB 仅在后续证明必要时引入；
- 迁移在开发期执行，旧文件保留一个版本做回滚；确认后清理。

---

## 6. 下载提速路线

### P0 · 基准与埋点（1–2 天，不改行为）

- 新增 `scripts/bench_data.py`：provider 矩阵 × 并发梯度（1/2/4/8/16）× 样本量（20/100/500）；
- 路径：东财 `clist` / `ulist`、新浪单只、东财单只（匿名/登录）、腾讯 / 网易 / Baostock；
- 记录 p50/p95、错误率、限流、字段完整性、单只/批量；
- 给现有 `refresh_one` 加阶段计时：HTTP / 解析 / 合并 / 落盘；
- 输出 JSON + Markdown 到临时目录，不写用户库。

**验收**：能在 1 小时内重复跑出同一张边界表；能回答“某接口在 K=8 时是否真的到顶”。

### P1 · 日更批量快照（3–5 天，最大收益）

- 全市场日更走 `clist` 56 页 → 一个日分区（或混合布局的 snapshot）；
- 只对“快照缺的票 / 新股 / 缺口 >1 天 / 除权漂移”走单只；
- `MarketDataStore` 统一读历史 + 快照；
- 首次打开：先读本地/快照；没有就后台拉最近一天，**不阻塞首屏**；
- 目标：**5000 只日更 <2 分钟**；单股按需 <5s；
- 用 100 只样本做新旧路径逐位对比；feature flag 可回滚。

#### P1 已落地（2.05 / 2.06，已提交）

已实现：

- `data/daily_store.py`：日快照原子写/读、`merge_row`（同日以新行覆盖、去掉 `prev_close/name/pe/pb` 等快照专属列）；
- `data/em_market.py::fetch_market_quotes`：`clist` 56 页全市场快照（实测 52s）；
- `MarketSyncService.fetch_market_snapshot`：只读门面；
- `DailySnapshotWorker`：>=3000 只用 `clist`，500–2999 用 `ulist`，<500 仍走旧 `SyncWorker`；
  - 快照先落盘；本地恰好缺一天且昨收一致才直接追加；
  - 缺口/除权/缺昨收 ⇒ 该只退回 `refresh_one`，不抄错价；
  - 逐只合并进度照常上报，支持取消。
- `DownloadHub`：`kline_daily` 且非全量、>=500 只走日快照 worker；
  设 `JIAN_BULK_DAILY=0` 可整体回退旧 `SyncWorker`（回滚开关）；
- unit 新增 4 条 `daily_store` 测试（49/0）。
- `data/backfill.py`：把 `ReadinessReport` 转成 `BackfillPlan`（missing → partial → unreadable，
  可分批、可算覆盖率）；`DownloadHub.submit_backfill()` 作为**低优先级**队列通道 ——
  有普通下载任务时绝不抢跑。
- 日快照完成后，`DailySnapshotWorker.stats["symbols_empty"]` 自动投给 backfill 队列；
  `JIAN_AUTO_BACKFILL=0` 可关闭（与 `JIAN_BULK_DAILY=0` 同族回滚开关）。
- 首次启动：主窗口延迟 1.5s 检查；本地全空 ⇒ 直接日快照；有旧数据 ⇒
  `StartupCheckWorker` 只读体检后决定：只缺一天 ⇒ 快照，缺口更大 ⇒ 低优先级 backfill。
  花名册 >=500 只、队列空闲才动作；`JIAN_AUTO_DAILY=0` 关闭（冒烟默认关闭）。
- 数据管理页覆盖率先给文件计数，再由 `ReadinessWorker`（只读 parquet footer、不联网）
  补正式三态（就绪/历史不足/未下载）；不阻塞页面。
- `data/market_store.py`：统一读门面；`history()` 合并最新快照（合并中断时可兜底），
  `cross_section()` 读日快照；`MarketSyncService.status()` 已改走该门面。

**P1 首轮实测（2026-11-05，临时目录，不写用户库）**：

- 全市场 `clist` 拉取 **50.8s / 5563 行**；本地合并 **66.3s / 5220 只**；合计 **117.1s**，
  进入 <2 分钟目标（贴边，16 路本地合并；8 路时 71.2s）。
- 343 只快照无行（停牌/退市/无正价）归 `skipped` + `symbols_missing`，不再算失败。
- 100 只新旧路径逐位对比：新快照合并 vs 旧 `refresh_one(spot_bar=...)`，
  `date/open/high/low/close/volume/amount` **全部一致**。

**P1 收尾说明**：读写门面已接（`history` 快照兜底 / `cross_section` 只读日快照）；
历史反扫、分钟/财报读门面留给 P4。P1 已随 2.05/2.06 提交，进入 P2。

> ★2.09 追加：全市场日更已补北交所后置、快照名单外新股增量入册、花名册
> 4955 → 5577；详见 §4.5 与 §6 P2 后审计。P1 的“只覆盖东财全 A”已不是最终口径。

### P2 · 登录双通道与 provider 扩展（已完成；2.07 + 2.08/2.09 修复）

#### P2 已落地（2026-11-05，2.07；2.08/2.09 修正数据与覆盖）

- `data/provider_caps.py`：匿名/登录能力表（快照 / 报价 / 新浪历史 / 东财兜底 /
  行业分页 / 财报 / 其他资产），**只写实测或明确未接入**；
- `data/provider_registry.py`：Eastmoney / Sina / Tencent / NetEase / Baostock
  的数据集、认证、批量能力与实测状态（腾讯 limited、网易 unavailable、Baostock 未安装）；
- 设置页账号组新增“当前档位能做什么”，登录状态追加“东财单只历史受限（快照/新浪历史仍可用）”；
  长表放在 tooltip，不把限制藏起来；
- `data/sina_market.py`：新浪批量报价（100 只/批，GBK）；小池日快照在
  东财失败时显式启用备源（`allow_fallback=True`），默认关闭保持旧路径。
  全市场快照失败时也可按花名册回退（`fallback_symbols`）。
- `data/tencent_market.py` + `data/provider_router.py`：近年/增量在 Sina 失败后
  走腾讯 640 根备源（volume 手→股，amount 缺列）；全历史仍走 Sina/东财，避免分页 7 倍请求。
- `scripts/bootstrap_history.py` + `data/bootstrap_once.py`：一次性授权 arm/consume，
  只对脚本请求 `allow_over_budget=True`，不占日常 300 次预算；
  2026-11-05 实跑 4955 只：统计到 **4605 成功 / 343.8s**（12.5–14.3 只/s），
  失败为 `920xxx` 北交所（东财直连不支持；本地原有完整文件未覆盖），预算仍 96/300。
  ⚠ 这次 bootstrap 用东财加法前复权污染了历史；**2.08 已用新浪全部重拉修复**，
  当前 `bootstrap_history` 默认 `--source sina`，不再把这段“成功”当作最终数据口径。
- `data/em_history.py`：登录档东财 `push2his` 直连（带 Cookie、预算记账）；
  实测（2026-11-05，22 条凭据）：20 只短历史 K=1/4/8/16 = 17.4 / 5.78 / 3.07 / 1.93s，
  100 只 2010 起全历史 K=16 = **7.06s / 0 错误**。
  **约束**：登录日预算 300 次；5000 只一次性全历史不可行，当前只接“近年/增量”，
  全量 bootstrap 是否临时提额需用户拍板，绝不静默绕过风控。

- `auth_mode=anon/logged_in`；能力表分别记录；
- 匿名档：保守限速，明确哪些功能不可用；
- 登录档：用现有 `em_auth` Cookie；仍设上限；
- UI：设置页显示“当前匿名/登录”“登录后才可用”的硬提示；
- 把腾讯/网易/Baostock 的实测结果纳入 registry，按 dataset 选主源+备源。

#### 数据事故与修复（2026-11-05，P2 后）

**现象**：用户发现 M3 广度统计图与 P2 前不同。

**根因**：不是广度代码（`cross_section` / `breadth_*` / `market_db` 未改）。
`scripts/bootstrap_history.py --overwrite` 用东财 `fqt=1` **加法前复权**覆盖了
4605 个新浪**比例前复权**历史文件；两者除权日不同，抽样 `000001` 日收益率差异
最高 32%，且 228 个文件出现**负收盘价**（如 `600519` 2010 年 -188.89）。

**修复**：
- 先用新浪重拉 228 个负价文件（93.2s，0 失败）；
- 再把全部非北交所文件按新浪重拉（后台完成）；验收 **5172 文件 / 0 个非正收盘价**，
  抽样 `000001/600519/600000` 与新浪逐值完全一致；
- `data/quality.py` 增加 OHLC 质量闸门；`em_history` 拒收负价/重复日期；
- `bootstrap_history` 默认 `--source sina`；`--source em` 仅作实测；
- `JIAN_EM_DIRECT` 默认 0、`JIAN_TENCENT_HISTORY` 默认 0，避免不同复权口径
  再次拼进新浪历史；需显式 opt-in 并先做一致性校验；
- `scripts/repair_history.py` 可重复审计/修复（`--dry-run` / 默认坏文件 / `--all`）。

**结论**：这是**数据污染**，不是广度算法 bug；修复后需用户重跑一次广度扫描
（旧结果/缓存仍是污染数据算出的，不会自动变）。

#### 2026-11-05 日更覆盖审计

- 快照 `2026-11-05.parquet` 5219 行；100 只随机样本与新浪逐字段一致（量的尾差为源侧取整）。
- 花名册 4955 只中 4597 只已更新且历史最后一根与快照一致；349 只北交所不在
  东财 `clist`，9 只其他票无快照（多数停牌）。
- 已补：北交所 349 只、快照名单外新股 408 只（另 213 只有旧文件）、
  214 只快照有行但历史滞后的标的中的 213 只；花名册增量到 5577。
- 残留：`689009`（CDR，源无历史）与 `301139`（源无历史，且有停牌缺口）；
  不伪造当根，保留待换源。
- 日更已改：全市场快照出现的新股会**增量入册并合并当天一根**；北交所走
  新浪批量报价后置；`sina_market` 的 `920/43/83/87/88` 前缀修正为 `bj`。

### P3 · 目录 + 规划器 + 调度器（**下一步**，约 2 周）

目标：从“用户点一下/脚本跑一次”变成“软件每天知道该补什么、先补谁、补到哪”。

#### P3-0 测试隔离基线（已落地，0.5 天）

- 当前 chart 有 4 条红项来自本机登录预算 0/300 + 代理/节流测试态互相污染，
  不是数据代码回归；**P3 开工前先把测试环境与真实偏好/预算隔离**；
- 冒烟统一 `JIAN_TEST_IGNORE_BUDGET=1`、`JIAN_AUTO_DAILY=0`、
  `JIAN_BULK_DAILY=0`（仅测试进程），并补一条“预算耗尽仍能跑桩”的回归；
  预算专项断言会局部恢复真实闸门，不把“额度用完”的测试也豁免掉。
- 验收：chart/overlay 在本机预算耗尽时仍全绿（实测 **1080/0 · 1244/0**）。

#### P3-1 契约 + Catalog（已落地，1–2 天）

- `data/contracts.py`：`AssetId(market, code, type)`、`DatasetSpec`、`QualityReport`、
  `schema_version`；明确 `adjust=raw/qfq`，**不再让 provider 自己决定复权口径**。
- `data/catalog.py`（SQLite stdlib）：记录 `dataset / asset / last_date / rows /
  source / adjust / schema_version / updated_at`；首次启动扫描一次现有 5580 个文件，
  之后写入时增量更新，禁止每次全量 stat。
- 数据管理页的覆盖率、最后更新、来源改为读 catalog；`probe_readiness` 只做抽样校验。
- 实测：5580 个日线 footer 扫描 **4.6s**（单事务批量写），catalog 记录
  **13,363,450 行 / 最后日 2026-11-05**；unit **89/0**。
- **已接**：日线写入与日快照批量写 catalog、数据管理页显示 catalog 覆盖汇总；
  catalog 驱动的启动检查按用户拍板暂缓，生产仍走旧 `plan_startup`。

#### P3-2 Planner（已落地，1–2 天）

- `data/planner.py`：输入 catalog + 交易日历 + 花名册，输出可执行任务：
  - `bootstrap`：无历史/新股全历史；
  - `daily`：只缺当天 → 日快照；
  - `repair`：缺口 >1 天、坏文件、非正价、单位异常；
  - `minute`：只按用户当前/自选按需。
- 现有 `data/backfill.py` 的 `plan_startup` 作为输入之一，不重复造；
- **新股规则移入 planner**：快照有、花名册无 → 入册 + 当天一根 + 后台全历史；
- 北交所/停牌/退市作为“无快照”分类，不混进失败。
- **已落地**：`data/planner.py` 输出按 action 分组的任务；`min_rows=250`，只有 1 行的新股/残缺文件进 bootstrap；
  真实 catalog + 4960 花名册 + 5219 快照试跑：**daily 1 / repair 12 / bootstrap 540**，已就绪 5032。
- planner 未接生产启动检查；按用户拍板保持现状，后续用 `JIAN_PLANNER=1` 灰度。

**P3-3 已落地（内核）**：`data/scheduler.py`；独立 channel 的并发/最小间隔/冷却、
优先级（user > watchlist > startup > backfill > prefetch）、代理 300s/限流指数退避、
连续两次成功清零、p95 驱动的自适应并发。unit 覆盖 6 条；HTTP 通道与 `DownloadHub` 队列已在 2.11 接入，
planner 驱动仍按用户拍板暂缓。

#### P3-3 Scheduler（内核已落地；执行接线并入 P3-4）

- `data/scheduler.py`：东财 `clist` / `ulist` / 行业 / 单只历史 / 新浪 / 腾讯各走独立桶；
- 优先级：**用户当前操作 > 自选/组合 > 启动补当天 > 后台 bootstrap > 预取**；
- 自适应并发：按 p95/错误率升降温；连续失败熔断；成功恢复；
- 预算：登录 300/日、匿名 100/日继续生效，调度器不得绕过；
- 回滚：`JIAN_SCHEDULER=0` 回退当前 `DownloadHub` 队列。

#### P3-4 盘后预取 + Scheduler 接线 + Catalog UI（已完成）

- 收盘后 15:10 触发日快照体检；catalog 驱动的 repair/backfill 按用户拍板暂缓；
- 启动检查仍走旧 `plan_startup`；catalog 对比 + planner 驱动留待灰度；
- 数据管理页显示：`dataset / 覆盖 / 最后更新 / 来源 / 失败数`；
  **已落地**：覆盖率结果后面追加 `catalog covered/total · last_date`；
- **已落地**：主窗口收盘后 15:10 起每 5 分钟检查一次，当天只投一次；
  `JIAN_AUTO_DAILY=0` 仍可关闭；
- **已接**：`em_market._http_get`、`sina_market`、`tencent_market` 三个 HTTP 边界都进 scheduler；
  ★2.11 优先级单一真源 = `data/scheduler.PRIORITY`：`DownloadHub` 队列按 用户(10) > 普通(15) >
  自选/启动(20/30) > backfill(40) 排序；`JIAN_SCHEDULER=0` 回滚为纯 FIFO（含队列）。
- **边界**：`DownloadHub` 仍是一次只跑一个 job；scheduler 管通道级并发，不是多 job 并行。
- 目标：连续 5 个交易日，用户不点下载，打开即最新。

**P3 验收**

- 5 个交易日无人工全量下载；
- 日更 p95 <2 分钟；启动检查 <1s；
- 新股/北交所/停牌分类可解释；
- 任一 provider 故障不拖垮其他通道；
- unit + chart + overlay 全绿，catalog 可重建。

### P4 · 资产与数据集扩展（P3 后，2–3 周）

#### P4-1 ETF/LOF（先做，复用 ETF-LOF.md）

- 独立 `etf_daily` 分区；基金代码路由；名册分表；
- 本地等比前复权；失败退回不复权 + 标注；
- 不进 A 股扫描/广度，避免分母污染。

#### P4-2 财报 / ROE / PE / PB

- 按**报告期批量**拉取（东财 datacenter），不按股票逐个；
- 独立 `fin_report` / `valuation_daily`；带 `report_date / announce_date`；
- PE/PB 是“当前值”，只在与最新交易日一致时展示；历史估值不伪造。

**P4-2 数据层已落地（2.13 后续工作区）**：`data/fundamentals.py` 纯整形 + 报告期推导；
`AkShareFeed.fetch_fin_report()` 按报告期拉全市场；`MarketSyncService.refresh_fin_report()` /
`refresh_valuation_daily()` 写 `fin_report/<report_date>.parquet` / `valuation/<asof>.parquet`；
数据管理页提供「抓取最新财报…」「抓取当前估值」入口。
**M2 + 组合展示层已接**：M2 新增 `ROE%(报告期)` 列（tooltip 写明报告期），并优先读取本地
`valuation/<asof>.parquet`；缺失才走原来的后台上网。组合持仓表追加 PE/PB/ROE 三列：
估值只认组合末日同日快照，ROE 取报告期 ≤ 组合末日的最近一期；ETF/缺失一律 `—`。

#### P4-3 港股 / P4-4 期货

- 港股：`hk_daily` 独立；港历、港币、汇率字段；不混 A 股（**暂缓，用户未排入当前执行**）；
- **期货（已完成）**：`futures_daily` 独立；主连与具体合约分开；无复权；动态名册不硬编码品种；
- 期货先接只读行情，不进入 A 股横截面。

#### P4-5 分钟线

- **用户 2026-11-27 拍板**：只做 **5 / 15 / 30 / 60 分钟**，**不做 1 分钟**（数据量过大）；
- 只允许用户**选择性下载**：自选股或指定范围，不默认全市场；
- 按日期分区；保留期限、复权口径、下载范围仍待讨论；
- 先验收读取延迟与磁盘占用，再定排期。

**P4 验收**

- 每类资产有独立 dataset + 独立覆盖率；
- 不混分区、不混复权、不混币种；
- 100 只样本逐位对比；ETF 复权失败有标注；
- 财报/估值按报告期可追溯。

### P5 · 质量与运维（与 P3/P4 并行，约 1 周）

- schema/单位/复权口径校验；非正价、重复日期、缺口检测；
- `corporate_action` 除权因子表 + 版本；不再把 qfq 当原始数据存；
- 修复任务、快照压实、冷热分层；
- 数据管理页显示每个 dataset 的覆盖/来源/最后更新；
- 质量闸门已起步：`data/quality.py`、`scripts/repair_history.py`，P5 只做扩展。

#### P5 修复工作流设计（2026-11-27 设计 · 后端已按默认值实现，UI 待接）

**目标**：把质量体检发现的问题变成**可预演、可取消、可回滚**的修复任务；默认不自动修、不删除旧文件。

**范围**

- 只做 OHLCV 日线：`kline_daily` / `kline_daily_raw` / `etf_daily` / `futures_daily` / `index_daily`；
- 不做分钟线（P4-5 尚未定稿）；
- 财报/估值等非 OHLCV 分区只做 schema 检查，修复留到后续；
- 不做“全市场静默重拉”；每次必须由用户选定范围。

**现状约束（已核实）**

- `DataLakeManager.save_data()` 是临时文件 + `os.replace` 原子替换，但**没有备份**；替换后旧文件不可恢复。
- `MarketSyncService.refresh_one(force_full=True)` 会从 2010 全量重拉并直接覆盖；网络失败时旧文件保留，但**新数据落盘前没有统一质量闸门**。
- `scripts/repair_history.py` 只修 qfq 股票、绕过 `MarketSyncService`、不写 catalog、没有备份/回滚/分区参数，不能直接扩展成全资产修复。
- catalog 的 `record/record_many` 可在修复成功后同步元数据。

**流水线**

```text
质量体检
  → 生成 RepairPlan（只列候选，不写盘）
  → 预演（坏文件数 / 问题分布 / 网络请求量 / 预计耗时）
  → 用户确认范围
  → 分区写锁（禁止同分区下载/扫描写入）
  → 新数据全量拉取（内存）
  → 质量闸门 + 体量/日期覆盖闸门
  → 备份旧文件 + 原子替换
  → 落盘后复检 + catalog 更新
  → 报告（成功/拒绝/失败/取消）
  → 可撤销本次 session
```

**问题分类与动作**

| 问题 | 默认动作 | 说明 |
|---|---|---|
| 空文件/无法读取/缺 OHLC 列 | 重拉 | 先按坏文件处理；新数据必须通过检查 |
| OHLC 非正、high/low 矛盾 | 重拉 | 不做“只删坏行”的静默改写 |
| date 重复/无法解析 | 重拉 | 保留源端追溯，不在本地猜日期 |
| 行数明显少于旧文件 | 拒绝并提示 | 防止源端返回半截历史覆盖长历史 |
| 日期范围变短/末日倒退 | 拒绝并提示 | 需显式“强制覆盖”二次确认 |
| 缺口（交易日缺失） | 只告警 | 缺口可能来自停牌/退市；先不自动补 |
| 已最新/只是历史不足 | 不修 | 这是覆盖问题，不是坏数据 |
| ETF 复权 meta 缺失 | 重拉并重算 | 走 `fetch_etf_daily_adjusted`，不手改 meta |
| 期货主连/合约 | 重拉 | 无复权；代码规范化后再写 `futures_daily` |

**安全闸门（硬规则）**

1. 新表必须先通过 `check_ohlcv()`；不通过 ⇒ **不写盘，旧文件原样保留**。
2. 旧文件存在且此前可读时：
   - `new_rows >= old_rows * 90%`（可按分区配置）；
   - `new_first <= old_first`（允许相同）；
   - `new_last >= old_last`；
   - 任一不满足 ⇒ 当前标的标记 `blocked`，不覆盖。
3. 旧文件本身就是坏文件时，允许新文件更短，但仍要求非空、通过 `check_ohlcv`；报告中明确“旧文件已坏”。
4. ETF 必须带复权 meta；期货必须先规范化主连/合约；不得把股票/基金/期货互写分区。
5. 写盘失败或落盘后复检失败 ⇒ 立即从备份恢复当前文件；不把错误写进 catalog。
6. 修复任务与同分区下载/扫描互斥；不同分区可以串行排队，不做并发写。

**备份 / 回滚**

```text
<USER_DATA_DIR>/repair_backups/<session_id>/
  manifest.json
  kline_daily/600000.parquet
  etf_daily/510300.parquet
```

- 只备份**本次可能替换**的文件；
- 优先同盘硬链接，失败回退复制；
- `manifest.json` 记：时间、分区、标的、旧行数/首末日、问题、结果、catalog 更新状态；
- 默认保留最近 5 个 session / 7 天 / 总大小上限 2GB，超限先删最旧；
- 支持按 session 回滚单个/全部；回滚后重新写 catalog，不静默改用户数据。

**执行入口**

- 核心：新增 `data/repair.py`（纯逻辑，零 Qt）：
  - `build_repair_plan(audit_report, inventory, policy)`；
  - `repair_one(...)`：拉取 → 校验 → 备份 → 原子写 → 复检 → catalog；
  - `rollback_session(...)`。
- `audit_zone` 需为修复计划补 `bad_symbols`（当前只回 `examples`）；报告不得只给样例，否则“全部坏文件”无法准确建计划。
- UI：数据管理页质量体检后出现「🛠 修复预演…」；弹窗列出候选、风险、备份/闸门规则；有自动候选才开放「开始修复」，并二次确认。
- Worker：新增 `RepairWorker`（`ui/workers_repair.py`），显示进度、支持协作取消；`DownloadHub.begin_repair/end_repair` 负责同分区下载互斥。
- CLI：统一走 `scripts/repair_data.py`：
  - `--zone` / `--symbols` / `--limit` / `--apply` / `--yes`；
  - 默认只预演，必须 `--apply --yes` 才写盘；
  - 旧 `scripts/repair_history.py` 已退役：只保留 `--dry-run` 只读检查，任何写盘请求直接拒绝，防止绕过安全闸门。

**状态机**

```text
planned → running → done
                  ↘ failed
                  ↘ cancelled
done/failed → rolled_back
```

单标的：`ok`（已修）/ `blocked`（闸门拒绝）/ `failed`（网络/落盘）/ `skipped`（无需修）/ `cancelled`。
取消只在当前标的完成后生效；已备份但未替换的文件不进入回滚清单。

**测试要求**

- 纯函数：问题分类、体量/日期闸门、备份清单与清理；
- 集成：坏文件 + 假数据源，验证“通过才替换 / 拒绝保留旧文件 / 失败可恢复”；
- 回滚：替换后按 session 恢复并校对 catalog；
- UI 冒烟：体检前修复按钮不可用；预演不写盘；确认后才提交；
- 回归：修复后质量体检变绿，行情页能正常读取。

**建议分阶段**

1. 先做纯计划器 + dry-run（零写盘）；
2. 再做 `repair_one` + 备份/回滚 + CLI；
3. 最后接数据管理页 Worker/弹窗；
4. 每阶段补测试，不把“修复”与“压实/删除”混在一个动作里。

**已拍板默认值（2026-11-27 用户确认）**

1. 备份保留：最近 **5 个 session / 7 天 / 2GB**，超限先删最旧；
2. 体量闸门：旧行数 ≥250 时新行数不得低于 **90%**；短历史不得少于旧行数 −5；
3. 默认修复范围：只自动修明确坏文件（空表/坏文件/缺列/非正价/OHLC 矛盾/重复日期）；缺口与历史不足只告警；
4. 全部坏文件单批上限：**200 只**，超过分批；
5. 回滚先做 CLI；UI 只显示“本次可回滚”，不提供一键撤销（后续再议）。

**额外保守规则（实测后加入）**

- 只有历史孤立 OHLC 矛盾、且最后坏行早于最新日期、占比 <5% 的期货旧数据，
  默认标为“需人工确认”，不进入自动修复批次；用户显式 `--symbols` 指定才放行。
  原因：B0 等主连历史低流动性行属于源端旧数据，全量重拉也未必修得回，不能为几十行历史反复重写整份文件。

**实现状态**

- `data/repair.py`：计划/闸门/备份/替换/复检/单文件恢复/清理/**session 批量回滚**已实现；
- `scripts/repair_data.py`：默认 dry-run；`--apply --yes` 写盘；`--rollback SESSION [--apply --yes]` 回滚；
- 数据管理页：质量体检 → 修复预演 → 二次确认 → `RepairWorker` 执行；同分区下载在修复期间被拒收；
- P5 收尾边界：真实修复演练等自动候选；冷热分层暂不做；除权因子保持只读审计，不落表。

#### P5 corporate_action 设计（2026-11-27 · 只读审计优先，暂不写行情）

**实测现状**

- `kline_daily` **1373** 个 qfq 文件，`kline_daily_raw` **504** 个；两者交集 **504**；
- raw 文件大多截至 **2026-09-24**，qfq 截至 **2026-11-26** ⇒ raw 本身滞后；
- 抽样 qfq/raw 比率跳变：`000009` 211 次、`000021` 72 次、`000027` 536 次；
  这不等于除权次数，更多是两套数据的覆盖/来源差异；
- 当前没有 `corporate_action` 分区；ETF 只有 2 个文件，meta 也仅有 `events/div_last/boundary`，没有逐事件明细。

**硬结论**

**不能直接拿 qfq/raw 的比率反推除权因子。** raw 滞后且来源不一致，反推会把数据缺口/增量拼接误判成除权事件。

**目标结构**

```text
corporate_action/            # 事件真源，按 symbol 存
  <symbol>.parquet
    symbol, ex_date, action_type, cash_div, stock_div,
    rights_ratio, rights_price, announce_date, record_date,
    pay_date, factor, source, source_version, fetched_at

adjust_factor/               # 可选：事件级因子，不存全量日频因子
  <symbol>.parquet
    symbol, effective_date, factor, source_version, fetched_at
```

- `factor` 只记事件级乘数；日频序列在读取时按事件表计算，避免每日一份大表；
- `action_type` 至少区分分红、送股、转增、配股、拆分；
- `source_version` 必须进 catalog 与质量报告，便于追责；
- 不对现有 qfq 文件做原地改写；qfq 仍是当前读路径。

**候选数据源（2026-11-27 试跑）**

1. 交易所/官方披露（权威，仍可作为后续 A 股真源）；
2. **东财分红送配表：A 股暂不使用**。样本中 600000/601398 与巨潮逐日一致，但 300750 漏 2025-01-24 特别分红、2024-04-30 金额不一致；000001/000002 仅远古日期差异；
3. **ETF 先行**：`fund_etf_dividend_sina` 已确认 510050 18 条 / 510300 14 条，与现有 meta `events` 一致；ETF 事件表可先做；
4. qfq/raw 比率：**只做告警，不做真源**。

**只读审计（第一阶段）**

- `audit_corporate_actions`：
  - 统计每个 symbol 的 qfq/raw 覆盖差、日期缺口、比率跳变；
  - 标记“疑似除权但无事件记录”“有事件记录但价格无对应跳变”；
  - ETF 读取现有 meta，检查 `adjust=raw` 的原因；
- 全量只读，不建事件、不写 factor、不改行情；
- 输出 JSON/表格：覆盖、缺口、疑似事件数、失败原因。

**实施顺序（2026-11-27 调整）**

1. [x] `data/corporate_action.py`：事件 schema、normalizer、只读审计（零写盘）；
2. [x] 东财 A 股样本核对：发现特别分红缺口/金额差异 ⇒ **A 股暂不落表**；
3. [x] **ETF 先行**：用 `fund_etf_dividend_sina` + 原始日线，做只读事件构建器/审计；
   - 510050：18 事件 / 5288 共同行；510300：14 事件 / 3523 共同行；
   - 重建 qfq 与本地 qfq **max_abs_diff=0**，证明现有 ETF 复权链路自洽；
4. [x] ETF 通过后**决定只读，不建** `corporate_action/<symbol>.parquet`；
5. [x] A 股只读样本：巨潮 20/20 成功、513 事件；raw 覆盖内 202、raw 之后 5；
   - raw 仅 2016 起、qfq 从 2010 起 ⇒ 早期事件不可验证；**事件表不落盘**；
   - 新增单只全历史模式：600000/000001 可从上市日取 raw/qfq，事件全定位；
   - 600000 在 2006-05-12 的 30% 跳变由巨潮股本变动“股权分置”解释；000001 配股/送转由配股方案与股本变动解释；
   - 接入 `stock_share_change_cninfo` / `stock_allotment_cninfo`；低价 qfq 舍入、单日反转坏价单独归类；
   - 状态拆分：`coverage_ok` / `attributed_only` / `data_quality_warning` / `factor_mismatch` / `unresolved` / `verified`；
   - 600000=`attributed_only`，000001=`data_quality_warning`，没有 A 股 `verified`；仍只审计，不落事件表、不生成/改写 qfq。

**收口决定（2026-11-30 用户拍板）**

1. A 股保持只读审计；不建事件表、不建 factor 表、不改 qfq 读路径；
2. ETF 也只读审计，不落事件表；
3. 后续只有在出现明确需求且官方因子/公司行为源可验证时，才重新讨论落表；
4. 下一步转测试分层后续 / TEST-HARNESS 剩余。

---

## 7. 首次打开与后台补全（用户口径落地）

1. 启动只保证“**能用**”：主窗口 + 最近快照/自选/当前标的；不等待全市场历史。
2. 首屏数据优先级：
   - 本地已有 → 直接显示；
   - 本地没有 → 先取**最近一天批量快照**（约 1 分钟）或单只按需；
   - 全历史 → 后台队列，按自选/组合/扫描需求排序。
3. 后台补全：
   - 低优先级、可暂停、可断点；
   - 每完成一批更新 catalog 与 UI 覆盖率；
   - 用户可看到“已补 X/5000”，但不阻塞其他操作。
4. M2/M3 全市场历史扫描：
   - 覆盖不足时明确提示“正在补历史，当前只能扫已有 N 只”，不静默给错分母；
   - 覆盖达标后再允许全市场口径。

---

## 8. 登录 / 匿名双通道

| 项 | 匿名档 | 登录档 |
|---|---|---|
| 凭据 | 无 | `em_auth` 现有 Cookie |
| 能力 | 快照/新浪历史可用；东财单只受限 | 东财单只直连已实测（100 只全历史 7.06s） |
| 限速 | 100/日 | 300/日；直连预算保护 |
| UI | 显示“匿名档”；东财单只历史受限 | 显示“登录档”与预算；直连默认关，需显式开启 |
| 失败 | 不静默降级；说明“该功能需要登录” | 登录失效回匿名档并提示重新登录 |

> 两个档位都跑 benchmark，结果写进 registry；**不允许**“匿名失败后假装没数据”。
>
> ⚠ 2.08 事故后：东财 `fqt=1` 加法前复权 ≠ 新浪比例前复权；`JIAN_EM_DIRECT` /
> `JIAN_TENCENT_HISTORY` **默认 0**。登录直连只作为提速能力，不得直接覆盖历史；
> 要重新启用必须先过 `data/quality.py` + 新旧序列一致性校验。

---

## 9. 资产 / 数据集扩展表

| 数据集 | 分区建议 | 取数方式 | 备注 |
|---|---|---|---|
| A 股日线 | symbol 历史 + date 快照（**A 混合已落地**） | clist 快照 / 单只历史 / 北交所新浪后置 | 现有主链路；日更 117s |
| ETF/LOF 日线 | `etf_daily` 独立 | 新浪基金日线 + 分红表 | 货币 ETF 保留；复权失败退回不复权+标注 |
| 港股日线 | `hk_daily` 独立 | 东财/腾讯/新浪候选 | 港历、港币、汇率；不混 A 股 |
| 期货日线 | `futures_daily` 独立 | 新浪主力连续/单合约；名册=新浪主连+东财合约 | 无复权；主连/合约分开；品种动态发现 |
| 分钟线 | date + symbol | 新浪/东财候选 | 只按需；不全市场默认 |
| 每日估值 | date | 东财快照批量 | PE/PB/市值；按日一个文件 |
| 财报/ROE | report_date | 东财 datacenter 批量 | 按报告期，不按股票 |
| 名册/日历 | 单文件/小表 | 现有 roster/calendar | 单独 dataset，不混行情 |

---

## 10. 验收标准

| 项 | 目标 |
|---|---|
| 日更 5000 只 | p95 **<2 分钟**（不含用户网络异常） |
| 首次打开 | 主窗口可用 **<5s**；不等待全历史 |
| 单股按需 | 本地命中 <100ms；联网补齐 <5s |
| 后台补全 | 可暂停/续跑；UI 有覆盖率；不阻塞操作 |
| 存储 benchmark | 有可重复脚本 + 评分表 + 明确选型 |
| 数据一致性 | 新旧路径 100 只样本逐位对比；差异可解释 |
| 登录/匿名 | 两档均有实测表；登录专属功能有硬提示 |
| 回归 | unit + chart + overlay 0 失败；CI unit 绿 |
| 限流 | 连续 7 天不触发账号级封禁；错误率 <1% |

---

## 11. 风险与回滚

- **provider 变更/限流**：每个 dataset 至少两个 provider；失败回退不丢旧缓存。
- **登录态依赖**：登录档只作为加速/扩展，匿名档必须保留基本可用。
- **存储迁移**：开发期可重建；旧布局保留一个版本；catalog 记录 schema_version。
- **首次补全慢**：后台队列 + 明确进度；不把“未补完”说成“没数据”。
- **口径风险**：复权、单位、财报报告期必须进 DatasetSpec，不在各页面重算。

---

## 12. 执行清单

- [x] P0：`scripts/bench_data.py` + provider 矩阵 + 现有链路阶段计时
- [x] P0：存储三布局 benchmark（A/B/C）与评分表 → **选 A 混合**
- [x] P0 补：登录档东财直连实测（K=16 100 只全历史 7.06s）；腾讯 limited；网易 502；
      Baostock 仍未安装，留到 P4 前再评估
- [x] P1：日更批量快照 + 混合布局（快照 + 立即合并；全市场 117s；统一读门面已接）
- [x] P1：首次打开可用 + 后台补全队列 + 正式覆盖率体检（启动检查：空/只缺一天 → 快照；缺口更大 → backfill）
- [x] P1：100 只新旧路径逐位对比（临时目录，全部一致）+ `JIAN_BULK_DAILY=0` 回滚
- [x] P2：匿名/登录能力表 + 设置页提示；快照/近年历史/全市场快照备源已接；登录档已实测
      （全量 5000 受 300 次/日预算约束，提额待拍板）
- [x] P2：provider registry 已落地；Sina 报价 + 腾讯近年历史 + 东财登录直连已参与 fallback；
      全历史 planner 归入 P3
- [x] 2.08：bootstrap 复权污染修复 + 质量闸门 + 直连默认关
- [x] 2.09：北交所 349 / 新股 622 / 滞后 213 补齐；花名册 5577；日更新股入册
- [x] P3-0：测试隔离基线（预算/代理/节流态；chart/overlay 在 0 额度下仍绿）
- [x] P3-1：contracts + catalog（SQLite；dataset/asset/last_date/source/schema_version；5580 文件扫描 4.6s）
- [x] P3-2：planner（bootstrap/daily/repair/minute；新股/北交所规则入 planner）
- [x] P3-3：scheduler 内核（独立 channel、优先级、自适应、熔断；预算不绕过）
- [x] P3-4：Catalog UI + 盘后 15:10 检查 + scheduler（东财/Sina/Tencent）+ DownloadHub 优先级
- [ ] P3-5：catalog 驱动的启动检查（planner 灰度；用户拍板保持现状）
- [x] P4-1：ETF/LOF 独立 `etf_daily` + 本地等比前复权
- [x] P4-2：财报/ROE/PE/PB 数据层 + 数据管理入口 + M2/组合展示；登录后全市场估值实测 5849 只
- [ ] P4-3：港股独立 `hk_daily`（港历/港币/汇率）
- [x] P4-4：期货独立 `futures_daily`（主连/合约、无复权、动态名册；氢氧化锂 LI0/LI2706 实测）
- [ ] P4-5：分钟线只做自选/当前标的按需
- [ ] P5：质量校验扩展、修复任务、压实、数据管理页 dataset 视图
  - [x] 质量体检（非正价/重复日期/OHLC 矛盾/坏文件） + 数据管理页 catalog 数据集视图（2.17 首片）
  - [x] 修复后端：RepairPlan / 质量 + 体量 + 日期闸门 / 备份 / 原子替换 / 回滚 / dry-run CLI（工作区）
  - [x] 修复预演 UI：数据管理页「🛠 修复预演…」+ 只读弹窗
  - [x] 修复执行接线：二次确认 → `RepairWorker` → 进度/取消；`DownloadHub` 同分区下载互斥
  - [x] 快照压实后端/CLI：默认 dry-run，旧快照只移到 `compaction_backups`，不直接删
  - [x] corporate_action 设计：事件表 + 事件级 factor；明确禁止用 qfq/raw 反推
  - [x] corporate_action 只读审计：`data/corporate_action.py` + CLI；覆盖/跳变/ETF meta，零写盘
  - [x] 事件源核对与 A 股全历史只读审计收口（2.20；不落事件表、不改 qfq）
  - [ ] 冷热分层（数据量仅 228MB，暂不做） / 受控实机演练（等真实自动候选）

---

## 13. 附：本方案不解决的问题

- 不保证任何第三方接口永久可用；provider 会变，registry 必须可替换。
- 不做全市场分钟线默认下载（成本/额度不现实）。
- 不做港股通/场外 QDII（沿用既有边界）。
- 不把“历史全量”伪装成“实时”；后台补全期间 UI 必须显示覆盖率。
- 不在本方案里改 UI 视觉；只改数据层与必要的状态提示。
