---
status: active
topic: 项目当前状态（版本 / 在途 / 下一步 / 已知债）
read_when: 每次开工的第一读；回答"现在什么状态、下一步做什么"
skip_if: 已经在做具体某个文件的改动（那时只需本文件的"在途任务"一条）
verified: 2026-12-10
---

# STATUS · 当前状态（唯一状态源）

> 本文件是 **L1**：读完 `README.md` 再读这里，就够回答"现在到哪了、下一步干什么"。
> 版本号本体只有一个真源：`version.json`（+ commit 首词）。本文件不再抄第二份。

---

## 1. 版本与提交

| 项 | 值 |
|---|---|
| 版本 | **2.26**（`version.json` / `config/settings.py` / commit 首词 三处一致） |
| HEAD | 本版提交（`git log -1`）· `2.26 参数研究UX重构` |
| 推送 | ⬜ **已提交、待推送**（按用户要求不 push） |
| 工作区 | ✅ 干净（2.26 提交后） |
| 最近三版 | `2.26` 参数研究 UX 重构 · `2.25` V8 启动崩溃修复 · `2.24` 函数库 UI 重构 / 方案上下文 |

---

## 2. 冒烟基线（最近一次全绿，2026-12-09 · 2.26）

| 命令 | 结果 |
|---|---|
| `python -u tests/smoke_chart.py` | **1080 / 0** |
| `python -u tests/smoke_pages_overlay.py` | **1290 / 0** |
| `py tests/run_smoke.py`（并行） | **25–42s**（实测 33.7 / 37.8 / 40.0 / 41.4s），两份均 0 失败 |
| `py -m unittest discover -s tests/unit -q` | **225 / 0**（纯数据层，不依赖 Qt；日期 / roster / 契约 / 缓存键 / ETF / 财报估值 / 期货 / 惰性导入与数据湖单例 / 下载中断状态 / 质量审计 / 修复计划与备份闸门 / session 回滚 / 快照压实 / 除权审计 / ETF 事件审计 / A股事件覆盖/全历史告警+非分红公司行为 / 函数库迁移包/IO/加密/方案子集 / V8 单飞预热 / 组合 / merge_tail / 指标与净额 / 风险与格式化 / 日快照） |
| `py -m unittest discover -s tests/integration -t . -v` | **3 / 0**（临时种子湖 → 读门面 → 期货独立分区 → 质量审计） |
| `py -m unittest discover -s tests/ui_smoke -t . -v` | **23 / 0**（DeskData 路由 + 组合页 ETF 连接 + 扫描串行化 + 迁移窗口/加密/方案勾选 + 总库方案上下文 + 窗口拖拽/缩放 + 参数研究 UX / 响应式图表） |
| `py tests/ui_smoke/smoke_boot.py` | **8 / 0**（离屏启动 / 惰性建页 / 组合页首次可见 / 崩溃报告 / 修复 Worker 执行） |
| `.github/workflows/ci.yml` | `static` + `unit` + `integration` + `ui_smoke` 四个 job；unit 不联网、不读用户目录、不装 Qt；ui_smoke 用 `tests/seed_data.py` |

> ⚠ **已知假红**：本机有下载在跑时（数据湖 parquet 的 mtime 每几秒变），两条"缓存命中"断言必红（§11.5-79）。**先停下载再跑**。
> ✅ **fastfail 已收口**（2026-11-03）：根因 = `ReadinessFlow.start()` 覆盖 `self._probe` 时旧 `ReadinessWorker` 仍在运行 ⇒ 引用归零 ⇒ QThread 析构 ⇒ `0xC0000409`。修法见 `plans/active/TEST-HARNESS.md` §4；连跑 10/10 通过。
> ✅ **退出挂死已复现并收口**（2026-11-03）：退出时仍有 **2 个 `ScanWorker`**；`os._exit` 卡在 `ExitProcess`、主线程持 GIL（watchdog 也跑不起来）⇒ 冒烟改 `TerminateProcess` 硬退出；带 2 个存活线程仍 **57s 正常返回**。线程来源另立。

---

## 3. 在途任务（active，七件）

| 任务 | 方案书 | 状态 | 一句话 |
|---|---|---|---|
| **数据底层平台与下载提速** | `docs/plans/active/DATA-PLATFORM.md` | **P1/P2/P3 完成**；**P4-1/P4-2/P4-4 完成**（2.15） | 全市场日更 **117s** · 财报按报告期 · 估值按 asof 快照 · 期货动态名册 942 条 |
| **场内基金 ETF/LOF 接入** | `docs/plans/active/ETF-LOF.md` | ✅ **P1-1~P1-8 全部落地**（2.13 已提交） | 只做场内 ETF/LOF；`etf_daily` 独立分区；用新浪分红表**本地等比前复权**补跳空；不进 A 股扫描/广度 |
| **架构与性能（启动）优化** | `docs/plans/active/ARCH-PERF.md` | **P0 已完成**（2.03）· **P1 已完成（2.16）** · **P2 测试分层已收口（2.21）** | 构造 3.6s→0.27s；已建页面 9→1；启动探针 **1.53–1.75s**；unit 225 / integration 3 / ui_smoke 23+8 |
| **测试基建** | `docs/plans/active/TEST-HARNESS.md` | **已收口（2.22）** | fastfail 10/10 绿；挂死改硬退出；2 个 ScanWorker 来源已定位并修复；overlay/chart 退出均 QThread 0 |
| **函数总库导出/导入** | `docs/plans/active/FORMULA-EXPORT.md` | **P0–P4 + P3b 已落地（工作区）** | 双 section、三库备份/分区恢复、函数/方案上下文、方案勾选、AES-GCM 加密；Qt UI 按 V3 视觉 + 居中窗口重构，修计数一致性并加拖拽/缩放 |
| **参数研究 UX 重构** | `docs/plans/active/SWEEP-UX.md` | **P0–P4 基本落地（工作区）** | 结论卡大标题、左栏无横向滚动、四图独立卡片/可用宽度自适应/手动覆盖、热力图悬停读数、散点滚轮缩放、个股隐藏池化、Top 5、成本加宽/自动展开、组合摘要、全局标题栏；overlay 已绿 |
| **宽基 ETF 份额专题** | `docs/plans/active/ETF-FLOW-TOPIC.md` | **计划已登记（2026-12-10）** | 内部使用；不备案/不发布/不打赏；六页信息架构；provider / 指标 / 视图注册表先打地基 |

---

## 4. 当前状态与下一步（按顺序，别跳）

### 已完成（历史基线）
- **测试基建 S1–S6**（2.02）：fastfail 根因修复 + 挂死改硬退出；2 个 ScanWorker 来源已在 2.21 定位并修复。
- **启动优化 P0 四件**（2.03）：惰性建页 / roster 向量化 / 日历批量 / footer LRU + `probe_startup.py`；
  实测 3.6s → 0.27s、9 → 1 页、真机探针 **2.145s**。
- **测试提速 + 工程拆件**（2.04）：`tests/unit` + `tests/run_smoke.py` 并行 + CI `unit` job；
  `workers.py` 拆为门面 + 7 个领域件，旧导入路径不变。
- **数据底层 P0/P1/P2**（2.05–2.07）：benchmark、日更批量快照、双通道、一次性 bootstrap 已接；
  全市场日更 **117s**，100 只新旧路径逐位一致。
- **数据修复**（2.08）：bootstrap 东财加法前复权污染已按新浪重拉；OHLC 质量闸门/repair 脚本已接；
  东财/腾讯直连默认关闭。
- **ETF/LOF P1-1~P1-8**（2.13）：分区/schema/路由/取数/名册/下载/组合/数据管理/本地前复权，全部落地。
- **财报/估值 P4-2**（2.14）：数据层/数据管理入口/M2/组合展示；登录后估值实测 5849 只、财报 5823 只。
- **期货 P4-4**（2.15）：`futures_daily` 独立分区；主连/具体合约分开；动态名册（新浪主连 + 东财合约）不维护品种白名单；氢氧化锂 `LI0` / `LI2706` 实测可下载。
- **启动优化 P1**（2.16）：`akshare` 首次访问才导入；组合页首次可见才刷新 + `_save_ui` 300ms 防抖；`get_lake()` 数据湖单例。真机探针 **2.015s → 1.53–1.75s**。
- **测试分层首段**（2.17）：`tests/seed_data.py` 统一临时种子；新增 `tests/integration/` 与 `tests/ui_smoke/`；CI 增加 integration / ui_smoke 两个 job。
- **下载中断与崩溃定位**（2.17）：用户任务可让启动快照让位；中断立即显示“正在停止”；worker 延迟到 `isRunning()` 为假再回收；新增 `ui/crash_reporter.py`（Python/线程/原生崩溃报告 + 可复制窗口）。
- **P5 首片**（2.18）：数据管理页新增「质量体检」（非正价/重复日期/OHLC 矛盾/坏文件，只读不修复）；新增当前分区的 catalog 覆盖/来源/最新日期视图。
- **P5 修复工作流**（2.18）：预演 → 质量/体量/日期闸门 → 备份 → 原子替换 → 复检 → catalog；新增 `data/repair.py` 与 `scripts/repair_data.py`，CLI 默认 dry-run。
- **P5 修复预演 + 执行接线**（2.18）：数据管理页「🛠 修复预演…」+ `ui/dialogs/repair_preview.py`；有自动候选才开放「开始修复」，二次确认后由 `RepairWorker` 执行，显示进度，同分区批量下载被 `DownloadHub` 拒收。
- **P5 受控演练**（2.18）：真实股票/ETF/指数/期货筛查后没有“自动候选”（期货 20 个均为历史孤立异常），所以**没有对真实数据写盘**；临时湖 + 假服务验证 Worker 的“执行 → 备份 → 回读”。
- **P5 快照压实**（2.18）：新增 `data/compaction.py` + `scripts/compact_snapshots.py`；默认 dry-run，只把旧 `snapshots/bar_daily` 移到 `compaction_backups/<session>/`，不直接删；真实环境 1 个快照，预演 0 个待移走。
- **P5 corporate_action 设计与只读审计**（2.19）：实测 504 对 qfq/raw 中 raw 滞后、比率跳变 72–536 次，已拍板**不能用 qfq/raw 反推**；新增 `data/corporate_action.py` + `scripts/audit_corporate_actions.py`，输出覆盖/跳变/ETF meta，零写盘、零联网。
- **东财 A 股分红送配试跑**（2.19 结论）：600000/601398 与巨潮逐日一致；300750 漏 2025-01-24 特别分红、2024-04-30 金额不一致；000001/000002 仅远古日期有差异。结论：**东财 A 股暂不作为事件真源，A 股待定；先只做 ETF**。
- **ETF 事件审计试点**（2.19）：`data/etf_action_audit.py` + `scripts/audit_etf_actions.py`；510050 18 个事件 / 5288 个共同行、510300 14 个事件 / 3523 个共同行，重建 qfq 与本地 qfq **max_abs_diff=0**。证明 ETF 本地复权链路自洽。
- **A 股巨潮只读审计**（2.20 收口）：`data/stock_action_audit.py` + `scripts/audit_stock_actions.py`；20 只样本 20/20 成功，513 个事件；raw 仅覆盖 2016 年起，202/513 个事件可验证，5 个事件在 raw 之后。只读，不落事件表、不改 qfq。
- **A 股单只全历史审计**（2.20 收口）：`--full --symbols` 可按上市日拉取 raw/qfq + 巨潮分红 + 股本变动 + 配股方案；600000（1999 起，26 分红事件 / 76 公司行为）状态为 `attributed_only`，000001（1991 起，29 分红事件 / 67 公司行为）状态为 `data_quality_warning`；**没有 A 股样本达到 `verified`**。
- **非分红公司行为源已接入**：`stock_share_change_cninfo` 解释股权分置/送转/增发，`stock_allotment_cninfo` 解释配股；早期低价 qfq 舍入与单日反转坏价分别单独归类。只做审计，不生成/改写 qfq。
- **状态语义已拆分**：`coverage_ok`（只覆盖统计）/ `attributed_only`（归因但因子未全验证）/ `data_quality_warning`（精度或坏价）/ `factor_mismatch` / `unresolved` / `verified`（仅完全对齐且无告警）。
- **CI 修正**（2.20）：unit job 无 PyQt 时不再 ImportError；2.21 进一步把 Qt 测试迁出 unit。
- **A 股审计最终边界**：只读审计，不落 `corporate_action`、不建 factor 表、不生成/改写 qfq；A 股没有 `verified` 样本。
- **测试分层收口**（2.21）：unit 纯数据 **196 条**（不装 Qt、不 skip）；Qt 测试迁入 `ui_smoke`（独立 7 条 + 启动 8 条）；旧 16k 行冒烟只保留发布前全量回归，不再算待拆债务。
- **TEST-HARNESS ScanWorker**（2.22）：定位为数据管理页切区时覆盖旧 `_scan_worker`；已串行化 + `cancel()` + 关窗清 pending。overlay 1290/0、chart 1080/0，退出均 **QThread 0 个**。
- **P5 session 回滚**（2.22）：`rollback_session()` + `repair_data.py --rollback SESSION`；默认预演，`--apply --yes` 才恢复；备份先过质量检查，当前文件行数变化则阻断。
- **P5 收尾边界**：冷热分层暂不做（228MB 无收益）；除权因子表保持只读审计、不落表；真实修复演练等自动候选。
- **B17 行业覆盖修复**（2.22）：实测登录档第 1 页正常、第 11 页起 `ProxyError → 直连 RemoteDisconnected`；已修“分页失败丢整批 + 断点不前进”和“部分回包把整块票标记已问”。
  - 分页失败：保留本批已抓页并推进断点，剩余页单独报错；
  - 按标的补全：只标记实际返回的票，缺失票重试两次后再停；
  - 组合页：部分回包不再误报成“东财没给”；行业缓存当前 **1670/5169 ≈32%**，不是 5.8%。

### 当前下一步
1. **宽基 ETF 份额专题**：计划已登记（2026-12-10）；先按 P0 打 provider / 指标 / 视图 / 状态地基，再动页面；
2. **参数研究 UX 重构**：P0–P4 基本落地并提交（2.26）；等用户实际窗口验收；
3. **V8 启动崩溃修复**：已提交（2.25）；等用户实际启动/下载验证；
4. **函数库导出/导入**：P1–P4 + P3b 已落地；Qt UI 已按 V3 视觉 + 居中窗口重构；等用户双机实测；
5. **B17 行业覆盖**：组合页只走按池补行业；全市场分页只做渐进续抓（不硬打 56 页，不承诺一次补满）；
6. **分钟线/港股**按之前口径暂缓；
7. 等真实自动候选后做一次单文件修复演练。

### 分钟线（P4-5）口径已澄清，暂缓实现
- 只做 **5 / 15 / 30 / 60 分钟**，**不做 1 分钟**（数据量过大）；
- 只允许用户**选择性下载**：自选股或指定范围，不做全市场默认下载；
- 先等下载范围/保留期限/复权口径讨论清楚，再排期。

### 之后
- **港股 P4-3**：用户明确暂缓，不排入当前执行；
- **B17 组合剩余**：行业覆盖率（`industry_map` 当前 **1670/5169 ≈32%**，剩余主要受东财全市场分页端点断连限制）· 多组合对比（用户未提）；
- **B13 外观/深色主题**：需先定范围；**S2-5 迁移 / B12「修回历史」已拍板不做**（2026-11-03）。

---

## 5. 已知债（带数字，别凭感觉）

| 类别 | 事实 | 影响 |
|---|---|---|
| 测试形态 | `tests/` 2 个脚本 **16.4k 行** + **unit 225 / integration 3 / ui_smoke 23+8**；无 pytest。`tests/run_smoke.py` 并行 **25–42s** | 日常 ~35s；CI 已接三层；旧冒烟只做发布前全量回归 |
| 视图层 | `ui/` 37,388 行（57%）· `widgets/` **94 个平铺** · ≥800 行文件 **11 个** | 改动要读多处 |
| 启动 | P1 后真机探针 **1.53–1.75s**（P0 基线 2.145s / 旧基线 4.05s）；构造 **≈0.14s**、已建页 **1/9** | 首次切到组合页才渲染（一次性成本已移出启动） |
| 文档 | 总计约 700k 字符（RULES **≈87.8k / <100k** · ARCHIVE 242k · HISTORY · PLAYBOOK · CODEMAP） | 见 §7 |
| 目录 | `models/`（103 行）与 core 并列；`samples/` 是用户样例数据 | 归类瑕疵，不影响功能 |

---

## 6. 环境前提（做验证前先确认）

- 用户数据目录 `~/.jian_data/`：`portfolios.json` / `preferences.json` / `data_lake/`（日线 5169 只）/ `logs/app.log`。
- **下载期间不要跑全量冒烟**（见 §2 假红）。
- 匿名访问东财会被整段 RST ⇒ 行业/估值类功能要登录东财（设置 → 账号）；新浪日线不受影响。

---

## 7. 文档迁移进度（D1–D3 全部完成）

| 批次 | 内容 | 状态 |
|---|---|---|
| **D1** | `README.md`（**产品页**，作者要求根目录少留文件）· `docs/AGENTS.md`（开发者/AI 入口）· 本文件（L1）· `docs/plans/README.md`（计划总表）· `docs/_TEMPLATE.md`（头部契约） | ✅ 已完成（2026-11-02 随 1.94 提交） |
| **D2a** | `RULES` 移入 `docs/RULES.md` + 全仓 76 处引用替换（README 链接按根相对写） | ✅ 已完成（2026-11-02） |
| **D2b** | 7 份方案书分流 `plans/active`（2）/ `plans/done`（5）+ 头部补 `status:` + 全仓 49 处引用 | ✅ 已完成（2026-11-02） |
| **D2c** | HISTORY / PLAYBOOK / ARCHIVE 分卷（4+5+5 册）+ 索引 + 全仓引用 | ✅ 已完成（2026-11-02，字数与条目守恒已核） |
| **D3** | RULES 瘦身（98.8k → **89.6k**）· `scripts/gen_codemap.py`（模块清单）· `scripts/check_docs.py`（5 项契约自检）· 20 份文档补 front-matter | ✅ 已完成（2026-11-02） |

**D2 的 6 处 RULES 漂移：✅ 2026-11-03 已修**（APP 版本 / 上一版 / 最近三版 / 主线指向 §4 / 行数改指 CODEMAP / 删掉已过期的"1.90 提交时机"；被并坏的第 18–19 行表格一并重整）。

---

## 8. 相关文档（按用途）

| 想知道 | 看 |
|---|---|
| 计划总表（active / done） | `docs/plans/README.md` |
| 逐文件职责 | `docs/reference/CODEMAP.md`（D2 后 → `docs/reference/CODEMAP.md`） |
| 踩过的坑（149 条） | `docs/playbook/INDEX.md`（D2 后 → `docs/playbook/INDEX.md`） |
| 换机 / 迁移 | `docs/reference/SETUP.md` |
| 当年为什么这么定 | `docs/history/README.md` / `docs/archive/README.md` |
| 全部纪律（红线细则） | `docs/RULES.md` §5 / §10 |
| 开发者 / AI 入口（路由 + 硬规定） | `docs/AGENTS.md` |

---

## 9. 开源准备（2026-11-02：License 与隐私已落地）

| 项 | 现状 | 要做 |
|---|---|---|
| **LICENSE** | ✅ **已定 GPLv3**（2026-11-02 作者拍板）：根目录 `LICENSE` = 完整 GPLv3 文本（35,147 字符，取自本机 PyQt6 附带文本逐字复制）；README 已有「许可证」一节 | 无（PyQt6 在 GPLv3 下合规）。将来若要闭源分发，需另购 PyQt 商业授权 |
| **samples/** | ✅ **真实数据已移出仓库**（→ 本机 `~/.jian_data/samples/`）；作者确认交割单是**真实交易记录**。**历史核对：仓库里只提交过 `samples/README.md`，4 个 xlsx 从未入库**（`git log --all --name-only -- samples` 实测）⇒ **无需重写历史** | ✅ 已完成：`.gitignore` 用 `samples/*` + `!samples/README.md`（整目录忽略 + 只放行说明） |
| **截图** | ✅ 已有 `docs/assets/market.png` / `portfolio.png`，README 两处引用均有效；`overview.png` 是历史上有意删除（空界面） | 无（新增截图仍放 `docs/assets/`，不塞根目录） |
| **隐私扫描** | `docs/` 中邮箱 / 手机 / 绝对路径命中 **0**；24 处 "cookie" 仅为说明文字 | 每次公开前重扫一遍（含 HISTORY/ARCHIVE 里的用户原话） |
| **根目录文件** | **6 个**：README / LICENSE / main.py / requirements.txt / version.json / .gitignore（`RULES.md` 已在 `docs/` 下） | 保持；新增文件一律先问"能不能放进 docs/" |
| **依赖清单** | ✅ 已合并为**单一** `requirements.txt`（35 项全 `==` 锁定；原 `requirements.lock.txt` 删除，SETUP 已改写为"一份文件"口径） | — |
