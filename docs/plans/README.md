---
status: active
topic: 计划总表（哪份方案书是"在途"、哪份已经完成）
read_when: 找"现在有哪几件事在办"或"某份方案书还算不算数"
skip_if: 只想改一个具体文件（直接看 CODEMAP / MODULE_INDEX）
verified: 2026-12-19
---

# 计划总表（唯一清单）

**规则**（已生效）：

1. `plans/active/` **只放未完成**的方案书；完成即 `git mv` 到 `plans/done/`（**不删**，历史要能查）。
2. 每份计划**头部必须带 `status:`**（模板见 `docs/_TEMPLATE.md`）。
3. 本表是唯一清单：新增计划先在表里加一行，再建文件。
4. "已完成"的判据（三条同时满足）：① 条目里没有未勾选项；② 软件里真的能用；③ 冒烟有对应断言。
5. **active 不等于"都在大改"**：状态列会标清"待验收 / 仅余尾巴 / 暂缓 / 未开工"，不要只看目录名。

---

## 一、在途（active · 九件，2026-12-19 核对）

| 计划 | 一句话 | 状态 / 已完成 | 剩余 / 待做 |
|---|---|---|---|
| [`active/ETF-FLOW-TOPIC.md`](active/ETF-FLOW-TOPIC.md) | 宽基 ETF 份额专题：内部使用 · 布局重构 · 可扩展地基 · 国家队跟踪（交易系统子分类） | **M1 + UI 重设计 + 历史回看 B/C + 批量历史回补（方案 B）+ signal_v4 已提交 2.35；M2 ② 资金走势 / ③ 资金结构已落 Qt；2026-12-22 概览「统一数据日 + 历史明线归档/东财代理 + 历史日期导向修复」已落工作区，待实机验收** | 交易系统一级导航 + 可排序子分类；国家队跟踪（概览 / 救市监测 / 资金走势 / 成本跟踪 / 资金结构 / 成分明细 / 数据来源）；QTableView+model+delegate；v2 高对比松烟·墨青浅/深 token；**signal_v4 两层模型**；**历史回看 + 批量回补**（§16/§20）；**M2 资金结构 20 日全景 + 资金走势**（§21）；**概览明暗双轨**（§22）；**统一数据日：所有面板同日期、份额待披露不借前一日、历史明线=本地快照归档/东财主力资金代理/仅量价、历史弹窗今天可直接查看、三榜固定口径（放量/资金申购/明线资金）**（§23）；**数据源缺口与替代口径登记（后续接入必读）**（§24）；④ 估值量价、⑤ 历史研究整体移除；数据源 §12、实施 §14–§24 |
| [`active/ETF-COST-TRACKING.md`](active/ETF-COST-TRACKING.md) | 国家队跟踪 · 成本跟踪（全池统一波次轮次 · 测算持仓成本 · 出金行为） | **样式稿已通过；默认阈值已确认（8%/30%/20 交易日；出金三种一起展示）；2.53 方案样式 + 2.54 P1 核心 + 2.55 成本页初版已提交（未 push）；2026-12-19 第二轮优化（工作区未提交）：净流出空态、阶段出金口径、置信度 v2、中证全指叠加、分区 v2 调整轮次** | 已实现：单 ETF 局部证据→共振置信度、全池轮次、净申赎份额单位法 NAV/VWAP、指数点/核心/宽区间、只读成员、历史出金阶段口径（建仓→出货）、当前浮盈位置、轮次分区 v2 存储、成本页（只读/懒加载）、调整轮次弹窗（缩放平移/全览/拖动分界/双击拆分/合并/轮次数量可变）、中证全指叠加开关、置信度 v2 四因子；unit 420/0、integration 3/0、ui_smoke 92/0；待实机验收与性能继续优化 |
| [`active/RESCUE-MONITOR.md`](active/RESCUE-MONITOR.md) | 国家队跟踪 · 救市监测（救市压力 / 外部事件触发层 · 市场平均担保比例） | **P0/P1/P2 已落工作区（2026-12-20 待实机验收/提交）：P0 数据源验证 + 样式 v3 已提交 2.57 `bc8e303`；P1 动态宽基池区段窗口服务 + 本地注记存储；P2 Qt 页签/自绘主图/区段表/注记面板/独立刷新 Worker；unit 437/0、integration 3/0、ui_smoke 96/0** | 东财两融账户统计可用（2012-09-27~2026-12-17，3452 行/有效 3382 行；首次 5.52s/增量 ~1 页；同花顺扶摇 183 篇无两融/担保接口）；`margin_daily` 分区/离线包登记；自动压力区段后 20 日全池净流入/成交额放大按当前动态池重算（缓存 key 含池签名/文件 mtime，池增删/停用/空池/缺数据测试覆盖）；公开事件注记独立 JSON（损坏降级/重复 id/同日多条/与自动区段互不影响）；Qt 真实数据对照截图 `design/2.57-rescue-monitor/qt-light-main.png`/`qt-dark-main.png`；剩余 P3 实机验收与提交推送 |
| [`active/DATA-PACK.md`](active/DATA-PACK.md) | 离线数据包 / 数据底座（SD卡 · 换电式预置数据）：预置历史数据包 + 导入/校验/隔离 | **DP0–DP2 已提交 2.39；导出 UI 已提交 2.40（待验收）· 2.49 本地 full 包已构建并 verify 通过（待人工上传 Releases）** | 登记表+存储适配器架构；`build/verify/plan/import/rollback/installed_status/verify_installed`；CLI `scripts/build_data_pack.py`；数据管理页「📦 离线数据包」+「📤 导出数据包」弹窗；首次启动空湖二选一；**2026-12-18 2.49 产物**：`~/.jian_data/exports/jian-market-2026Q4.jianpack`（14 资产/454.39MB/SHA256 `2f0c7256…a7b5`，含 `index_valuation`+`index_valuation_history` 190 只历史），待人工上传 GitHub Releases + 填 `data/packs/index.json`；详见 §8.4 |
| [`active/THEME-DARK.md`](active/THEME-DARK.md) | 全局深色主题 / S2-3 外观与个性化（设计令牌化） | **T0–T4 已提交 2.41（2026-12-17，用户初步实机测试无具体问题）** | `ui/theme.py` 可扩展主题注册表（`ThemeSpec`/`register_theme()`）+ 旧配色角色表/翻译；`ui/theme_runtime.py` QSS/富文本/调色板/自绘/图表全局即时换肤；设置页 `appearance.theme`（浅/深/跟随系统/自定义主题）；30+ 文件颜色迁移；unit 7 + ui_smoke 4 条；余逐页视觉走查（可选）与 S2-3 续项（强调色/涨跌配色/字体/密度） |
| [`active/ETF-LOF.md`](active/ETF-LOF.md) | 场内 ETF/LOF 接入：`etf_daily` 独立分区 · 基金代码路由 · 名册分表 · 本地等比前复权补跳空 · 不进 A 股扫描/广度 | **P1-1~P1-8 全部落地（2.13）；P1.5 下载可靠性 + P2 回测/参数研究/基准映射已完成落工作区（2.42，待实机验收）** | 待用户实机验收后移入 `done/`；可选扩表（基准映射新增条目需人工核对）；ETF 仍不进 A 股扫描/广度 |
| [`active/INDEX-VALUATION.md`](active/INDEX-VALUATION.md) | 指数股指大模块：交易系统子分类「指数估值」· 8 分类（含组合）主列表 · 指数详情（估值/ROE/业绩/信息/阶段涨幅/成分股行业穿透） | **2.43 主列表 / 2.44 阶段 A / 2.45 样式稿 / 2.46 S2 详情页 Qt / 2.47 阶段 B 个股自算 / 2.48 辅助凭据 / 2.49 阶段 C 试点+关联基金+多行业 / 2.50 分类切换提速+缓存向量化 / 2.51 S3 收尾双路径数据源+股息率底稿+PB校准 / 2.52 S3 收尾二批+异常清洗已提交并推送（待实机验收）** | 已实现：详情 6 标签 + 导出 PNG + 分位本地重算 + 后台按需补全 + 放大窗口整卡/自适应；阶段 B 本地个股自算 + `stock_valuation_self` + 自选/组合接入；**2.49**：阶段 C 指数自算试点；关联基金（四组+12h缓存+场内双击确认窗）；多行业（申万/中证/Wind）；成分股双击（加自选/看K线）、组合直达组合详情、自选 F10 占位；190 只指数历史全量回填 + full 离线包本地构建/校验通过；unit 379 / integration 3 / ui_smoke 89 全绿；**2.51 S3 收尾**：双路径数据源 + 股息率底稿 + PE/PB 总市值权重校准；**2.52**：主源切换状态机（20 日+人工确认+自动回退外部）+ 试点扩面（000300.SH + `--prepare`）+ 组合自算历史/分位 + 自算后台维护 worker + 历史异常值清洗（恒生科技 ROE 哨兵，`core/index_valuation_quality.py` + `--sanitize-cache`）；unit 409 / integration 3 / ui_smoke 91；**最低优先级/暂缓（对现有功能 0 影响，详见计划文末栏）**：000300 全量自算底稿补齐（暂不补，raw 47/300、分红 80/300；页面走外部源不受影响）、实际 20 交易日积累后人工确认切主源、组合分位积累、发布前旧全量冒烟、DP3 离线包上传（大版本再处理）、境外多源/自选 F10（暂不考虑） |
| [`active/DATA-PLATFORM.md`](active/DATA-PLATFORM.md) | 数据底层平台与下载提速：provider 抽象 / 日更批量快照 / 目录与调度 / 存储 benchmark / 资产扩展 | **主体完成**：P1/P2/P3、P4-1 ETF、P4-2 财报估值、P4-4 期货、P5 质量体检/修复/压实/只读审计 | P3-5 planner 启动灰度（用户拍板暂缓）；P4-3 港股（暂缓）；P4-5 分钟线（口径已定、待定保留期限/复权/范围）；P5 冷热分层（不做）；受控实机修复演练（等真实自动候选） |
| [`active/ARCH-PERF.md`](active/ARCH-PERF.md) | 架构与启动性能：P0 四件 + P1 惰性导入 + P2 测试分层 + 文档分卷 | **P0（2.03）/ P1（2.16）/ P2 测试分层（2.21）完成** | P2-3 目录归置（`models/`→`core/models/`、`samples/` 迁移、`widgets/` 按页分组）；P3 全市场扫描耗时（先计时再动） |
---

## 二、已完成（done · 保留可查，**不该再被当活文档读**）

| 计划 | 一句话 | 为什么还能查 |
|---|---|---|
| [`done/PORTFOLIO.md`](done/PORTFOLIO.md) | 组合页 P0–P4（净值 / 持仓 / 分布 / 调仓记录 / 口径） | **口径真源**：权重、现金、再平衡的定义仍以此为准 |
| [`done/SWEEP.md`](done/SWEEP.md) | 参数稳健性研究（MVP + R0–R7 + 池化） | 参数研究的取数与折数口径 |
| [`done/HUB.md`](done/HUB.md) | 函数总库（A 管理台 + 统一浮窗） | 公式资产的模型说明 |
| [`done/M3-MULTI.md`](done/M3-MULTI.md) | M3 多统计项叠加 + 与指数关系量化（期 0–4 全部交付） | 结论仍有效（此前是孤儿文档，现已归位） |
| [`done/CLEANUP.md`](done/CLEANUP.md) | B14 第一轮大扫除台账（删了什么 / 凭什么） | 追溯"为什么这个文件没了" |
| [`done/TEST-HARNESS.md`](done/TEST-HARNESS.md) | 测试基建：overlay fastfail / 退出挂死根因排查与收口（2.22） | 线程收尾与冒烟硬退出的口径；2026-12-15 由 active 移入 |
| [`done/FORMULA-EXPORT.md`](done/FORMULA-EXPORT.md) | 函数总库导出/导入（双 section / 加密 / Qt UI 重构，2.23–2.24） | 用户 2026-12-15 验收通过；P5 可选签名未做 |
| [`done/SWEEP-UX.md`](done/SWEEP-UX.md) | 参数研究 UX 重构（研究结论台 + 区间详情重做 + 组合成分时间轴 + 教学引导，2.26 / 2.28） | 用户 2026-12-16 实机验收通过；V2 向导明确不做 |

---

## 三、长期参考（reference / history / archive / design，不是计划）

| 文件 | 性质 | 现状 |
|---|---|---|
| `docs/reference/CODEMAP.md` | 逐文件职责地图（手工版） | **已过期**（v6.x 口径）；逐文件清单以自动生成的 `MODULE_INDEX.md` 为准 |
| `docs/reference/MODULE_INDEX.md` | 模块索引 | 由 `scripts/gen_codemap.py` 生成，`check_docs.py` 校验 |
| `docs/reference/SETUP.md` | 换机迁移手册 | 保留 |
| `docs/playbook/INDEX.md` + `ui.md` / `data.md` / `process.md` / `legacy-1-70.md` | 踩坑手册分册 | 151 条 + 早期 1–70；D2c 已分卷 |
| `docs/history/README.md` + `recent.md` / `narrative.md` / `changelog-*.md` | 版本叙事 | `recent.md` 覆盖 1.90–2.27；历史数字冻结 |
| `docs/archive/README.md` + `1a/1b/2/3/4-*.md` | 旧主案正文 / 旧审计 | D2c 已分卷 |
| `design/README.md` | 设计样板索引 | 2026-12-15 新增：标注已落地 / 历史参考 / 待做 |

---

## 四、迁移进度

| 批次 | 内容 | 状态 |
|---|---|---|
| D2a | `RULES` → `docs/RULES.md` + 76 处引用 | ✅ 2026-11-02 |
| D2b | 7 份方案书分流 `active/` / `done/` + 补 `status:` 头 + 49 处引用 | ✅ 2026-11-02 |
| D2c | HISTORY / PLAYBOOK / ARCHIVE 分卷（内容手术，单独一轮） | ✅ 2026-11-02（见 `STATUS.md` §7） |
| D4 | 计划归类整理：TEST-HARNESS 移入 done；active 计划补现状/剩余；STATUS / README / AGENTS / RULES / history / design 索引同步 | ✅ 2026-12-15 |

**为什么已完成的不删**：纪律要求"历史数字冻结、永不回改"——删掉就再也说不清"当年为什么这么定"。
搬家只是把它从"每次都要扫"变成"要查才翻"。
