---
status: active
topic: 离线数据包 / 数据底座（SD卡 · 换电式预置数据）
read_when: 要做“预置数据包 / 离线导入 / 数据分发 / 换机迁移 / 用户初始化提速”时
skip_if: 只是改某个页面展示或单个下载源
verified: 2026-12-17
---

# 离线数据包（SD卡 / 换电式）· 可行性与方案

> **触发（用户 2026-12-16）**：ETF 份额等新数据如果全靠本地手工导入很难；但全靠用户在线下载，软件内容越扩、初始化要下的东西越多，体验越来越差。用户提出“**SD卡化 / 电车换电化**”：软件方本地准备好历史数据，隔离并预留接口，后续上传到开源平台/仓库；用户下载软件本体后顺手下载数据包、导入即可，避免大部分风控与抓取不到的问题。
>
> **结论先行：可行，而且与现有架构很契合。** 现有数据湖已经是集中式、分区化、按 parquet 落盘、读取方统一走 `get_lake()`；导入数据包只需把文件放到现有分区路径，**核心/页面读取代码基本不用改**。主要工作不是重构，而是新建“数据包构建/校验/导入/状态”管线与 UI，并解决发布范围标注、托管、新鲜度与用户私有数据隔离问题。建议作为**主要功能方向**单独立项，先做 **DP0–DP3（约 6~10 人日）** 的“离线数据包导入”最小闭环。
>
> **用户 2026-12-16 逐条拍板**：① 托管暂只走 **GitHub Releases**（用户少，不搞复杂正式渠道）；② 包范围要**二次选择**：软件对可发布数据做细化标注，发包人自己勾选哪些能进包，先小范围测试再全量，避免把不可分发的数据带出去；③ 数据来源来者不拒，但**打包时必须备注来源说明**，需排除的源不打包；**导入只校验接口/完整性/未被篡改，不做合规检测**；④ 更新暂定**季度大更新**；⑤ 导入默认“缺则补 + 旧则更新”，另加**覆盖所选分区**选项；⑥ 首版**只做导入复制**；⑦ 首次启动空数据湖可弹**二选一**（导入离线包 / 在线下载），保留“以后再说”，且只告知用户去 GitHub Releases 下载、**不直接给网址**；⑧ 界面统一叫 **「离线数据包」**。
> **排期（用户 2026-12-16）**：先做 ETF-FLOW-TOPIC，DATA-PACK 后面再做。
>
> **实施状态（2026-12-17 · 2.39 + 2.40）**：DP0 / DP1 / DP2 **已完成并提交 2.39**；**导出界面**（数据管理页「📤 导出数据包」/ 导入弹窗「导出本机数据包…」→ `OfflinePackExportDialog` + `DataPackBuildWorker`）已提交 2.40（待验收）；DP3 仅剩**人工上传 GitHub Releases 并把条目补进 `data/packs/index.json`**（仓库内已留小索引骨架）。按 2026-12-17 方案评审落地的"注册表 + 存储适配器"扩展架构见 §8。

---

## 1. 为什么可行（现有架构事实）

| 事实 | 代码/实测 | 对数据包的意义 |
|---|---|---|
| 数据湖根目录统一 | `DataLakeManager.lake_root = USER_DATA_DIR/data_lake` | 包内文件按相同目录放进去即可，读取方无感 |
| 分区固定且清晰 | 11 个 zone：`kline_daily` / `kline_daily_raw` / `etf_daily` / `futures_daily` / `kline_min` / `index_daily` / `macro_eco` / `fin_report` / `valuation` / `sentiment` / `hot_topic` | 可按 zone 选择性导入/拆分/排除 |
| 读取入口集中 | `get_lake()` 单例；`load_data/save_data/delete_data/clear_zone/zone_stats/inventory` | 不需要改各页面/核心的读路径 |
| 列合约与质量审计已存在 | `data/contracts.py` `DatasetSpec`、`data/lake_schema.py` `ZoneSchema`、`data/quality.py`、`data_manager` 质量体检/修复/压实 | 可直接用于数据包 manifest 校验与质量回执 |
| 数据文件原子写已有范式 | `save_data` 临时文件 + `os.replace` | 导入也应 staging + 原子替换/逐文件替换 |
| 用户私有数据与行情数据分离 | 行情在 `data_lake/`；组合/策略/交易/标注/偏好/cookie 在 `USER_DATA_DIR` 其他文件 | 数据包**只允许包含公共市场数据**，禁止包含用户私有文件 |
| 当前体量可测 | 本机实测：约 **270.3 MB**（`kline_daily` 207.2 MB / 5545 文件、`kline_daily_raw` 51.7 MB、`futures_daily` 7.0 MB、`index_daily` 3.1 MB、`etf_daily` 0.5 MB、`fin_report` 0.5 MB 等） | 当前全量做包完全可分发；未来分区扩展后按需拆包 |
| 目前没有数据包能力 | 仅有函数库导出/导入、修复备份 `repair_backups`、手动 `SETUP.md` 迁移 | 属于新建能力，不撞现有模块 |

**结论**：技术上不是“要不要重写架构”，而是“在数据湖旁边加一层包管理与导入 UI”。数据包导入后，所有既有页面、回测、参数研究、组合、ETF 专题直接可用。

---

## 2. 目标形态（用户视角）

- **软件本体**：仍是开源仓库，体积小，克隆快。
- **离线数据包**：由维护者/发包人用本机数据湖构建，发布为版本化包（`.jianpack` 或 zip），包含**发包人勾选的、可发布的数据**。
- **用户**：下载软件 → 在「数据管理」里点「导入离线数据包」（或首次启动空数据湖时弹二选一引导）→ 校验 → 导入 → 立刻有历史数据；之后用现有在线增量更新补最新交易日。
- **隔离与扩展**：公共数据包与用户私有数据严格隔离；后续 ETF 份额/估值/财报/分钟线等新数据只需加入包清单，用户重新导入/增量即可。

> “SD卡/换电”作为内部比喻可以保留；用户界面统一叫 **「离线数据包」**（更直白），并说明“预置历史数据，装好即用”。

---

## 3. 方案设计

### 3.1 包格式（`.jianpack`，本质 zip）

```text
pack.jianpack (zip)
├─ manifest.json          # 包身份/版本/时间/兼容性/文件清单/校验和/覆盖区间/来源
├─ lake/
│  ├─ kline/daily/*.parquet
│  ├─ etf/daily/*.parquet
│  ├─ macro/index/*.parquet
│  └─ ...
├─ aux/                   # 可选：公共确定性缓存（如 index_regimes.json，后续再加）
├─ SOURCES.md             # 数据来源与口径说明
└─ LICENSE.txt            # 数据包许可/免责声明（与软件 GPLv3 分开）
```

`manifest.json` 关键字段：
- `pack_id` / `pack_version` / `generated_at` / `min_app_version` / `schema_version`；
- `pack_type`: `test`（小范围试打包）或 `full`（正式包）；
- `zones`: 每个 zone 的 `path / file_count / bytes / date_range / sha256(逐文件或分块) / publishable / sources / source_note`；
- `private_data: false`（硬性声明，导入器也按白名单 zone 校验）；
- `sources` / `license` / `notes`（打包时强制填写来源说明）；
- 未来可扩展 `base_pack_id` / `delta_from` / `parts`（分卷）字段。

### 3.2 核心模块与打包选择

- **可发布性标注（用户 2026-12-16 重点）**：
  - 新增发布策略登记（建议 `data/pack_policy.py` 或配置文件）：每个 zone/数据集（必要时按来源 provider）标注 `publishable = allowed / review / forbidden`、`source_note`、`license_note`、`risk_note`；
  - 默认 `forbidden` 与 `review` 不自动入包；`review` 需发包人显式勾选并二次确认；`forbidden` 永远不可勾选；
  - 打包界面/CLI 只列可发布项，逐项显示来源、文件数、大小、日期区间、发布状态，由发包人自己勾选；支持先做 `test` 包（只选少量 zone 或抽样标的/日期）小范围验证，再打 `full` 包；
  - 私有路径（`portfolios.json`、`preferences.json`、`*.db`、`em_cookie.json`、`sweep_results/`、`backtest_results/` 等）永远禁止入包，不受勾选影响；
  - 打包时必须为每个入包 zone 写 `source_note`（未填不允许生成包）。
- `data/data_pack.py`（纯逻辑，零 Qt）：
  - `build_pack(lake, zones, out_path, ...)`：维护者/发包人构建用（扫描、算 sha256/区间、校验发布策略与来源说明、写 manifest、打包）；
  - `verify_pack(path)`：校验 zip 结构、manifest、哈希、必需列（`lake_schema`/`contracts`）、`min_app_version`、禁止私有文件；**不做数据合规/许可检测**（用户 2026-12-16 拍板：导入只校验接口与完整性）；
  - `plan_import(pack, target_lake)`：对比本地文件，给出 `new / update / skip / keep_local` 计划（默认：缺则补、旧则更新、**不删除用户自有文件**）；另提供“覆盖所选分区”计划；
  - `import_pack(pack, ..., progress_cb)`：校验 → staging 解压 → 逐文件/逐 zone 原子替换 → 写状态；失败可回滚；默认合并不删用户自有文件，“覆盖所选分区”需显式选择并确认；
  - `installed_status()`：读 `USER_DATA_DIR/data_pack_state.json`（已装包版本/时间/文件数/覆盖区间）。
- `scripts/build_data_pack.py`：命令行构建包（支持 `--list-zones` 显示发布状态、`--zones` 勾选、`--pack-type test|full`、`--out`、`--split-size` 分卷）。
- `DataLakeManager`：**不改读取接口**；最多加 `pack_status()` 便捷方法；保留未来 `DATA_LAKE_DIR` 环境变量/外部包路径接口（首版不做外置盘挂载）。
- UI：`ui/views/data_manager.py` 新增「离线数据包」卡片/弹窗：
  - 显示已安装包版本/日期/覆盖区间/大小；「导入数据包」「校验完整性」「查看包内容」；
  - 导入前预览（将新增/更新多少文件、占用磁盘、是否覆盖本地更新文件），用户确认；提供「覆盖所选分区」选项；
  - 后台任务走 `DownloadHub` / `ui/workers*.py` 家族，UI 不自建 QThread；
  - **首次启动空数据湖**：弹二选一「导入离线数据包（推荐） / 在线下载」，并保留「以后再说」（后续仍可在数据管理页进入）；弹窗告知用户“离线数据包可在项目 GitHub Releases 页面下载”，**不直接显示网址**；
  - 界面统一命名 **「离线数据包」**。
- 状态文件：`USER_DATA_DIR/data_pack_state.json`（公共包安装状态，不含用户隐私）。

### 3.3 导入流程（默认策略）

1. 选择 `.jianpack` → `verify_pack`（校验 manifest/哈希/列合约/`min_app_version`/禁止私有文件；**不做合规/许可检测**）；
2. 计算磁盘空间（包大小 + 解压大小 + 可选备份）与 `plan_import` 摘要；
3. 用户确认：默认“缺则补 + 旧则更新，不删除用户自有”；另提供「覆盖所选分区」选项（显式选择 + 二次确认）；
4. 后台解压到临时 staging 目录 → 逐文件校验 → 原子替换到目标 zone；
5. 写 `data_pack_state.json` + 回执（导入文件数/跳过数/失败数/耗时/包版本/数据截至日）；
6. 导入完成后刷新数据管理/相关页面缓存（`data_version`/mtime 失效机制已有）。

**硬边界**：数据包只允许白名单 zone 目录；导入器拒绝 manifest 含 `portfolios.json`、`preferences.json`、`*.db`（用户私有）、`em_cookie.json`、`sweep_results/`、`backtest_results/` 等私有路径。
**导入校验边界（用户 2026-12-16 拍板）**：只校验数据接口/格式/完整性/未被篡改；不做来源合规审查（合规责任前移到打包勾选与来源标注）。

### 3.4 托管与分发（用户 2026-12-16 拍板：暂只走 GitHub Releases）

- **不要把几百 MB~GB 的 parquet 直接 commit 进 git 仓库**：会永久膨胀历史、拖慢 clone、触碰 GitHub 单文件 100MB/仓库体积限制；Git LFS 也不适合做公开下载带宽。
- 托管：**GitHub Releases Assets**（单文件上限 2GB，超出用分卷 `parts`）；暂不做对象存储/CDN/国内镜像。
- 仓库只存一个**小索引** `data/packs/index.json`（包版本、Release 资产名/URL、sha256、大小、数据截至日、最低软件版本、`pack_type`），便于程序检查与文档引用；用户从 Releases 页面下载后导入。
- **新鲜度**：包 = **历史基线快照**，暂定 **季度大更新**；用户导入后，最新几天仍走现有在线增量更新（快照 + 增量），manifest/UI 明确显示“数据截至日”。
- **来源与发布范围**：打包时必须为每个入包 zone 写来源说明；`publishable=forbidden` 的源绝不入包；`review` 需发包人显式勾选确认；软件 GPLv3 与数据包许可分开声明，不捆绑承诺数据准确性。

---

## 4. 分期实施

| 阶段 | 内容 | 验收 | 估时 |
|---|---|---|---:|
| **DP0 可行性 spike** | 用当前数据湖（约 270MB）构建一个测试包，测压缩后大小/耗时；导入到临时 `USER_DATA_DIR`，跑 unit/integration/ui_smoke/冒烟 | 导入后数据湖可被现有读取方正常读取；失败可回滚 | 0.5~1 人日 |
| **DP1 核心工具 + 发布策略** | `data/data_pack.py` + `data/pack_policy.py` + `scripts/build_data_pack.py`：可发布性标注/来源说明、manifest、sha256、verify、plan/import、默认合并 + 覆盖所选分区、状态文件、白名单隔离 | unit 覆盖发布策略过滤/来源必填/构建/校验/篡改/合并与覆盖/私有文件拒绝 | 2~3.5 人日 |
| **DP2 UI 接入** | 数据管理页「离线数据包」卡片/导入弹窗/预览/进度/回执/完整性校验/覆盖所选分区；首次启动空数据湖二选一（含“以后再说”，提示去 GitHub Releases 但不给网址）；后台 worker | ui_smoke 覆盖导入假包、默认合并、覆盖分区、状态显示、取消/失败回执、首次启动引导 | 2.5~3.5 人日 |
| **DP3 发布与文档** | 构建脚本产出 test/full 包；上传到 GitHub Releases；`data/packs/index.json`；`SETUP.md`/`STATUS.md`/`RULES.md` 更新；来源/许可说明 | 新用户按文档可完成“装软件→下载包→导入→使用” | 1~2 人日 |
| **DP4 后续（按需）** | 增量包/分卷、外部 SD/U 盘只读挂载、包自动更新提示、来源元数据自动采集 | 另立子计划 | 待定 |

**合计**：DP0–DP3 约 **6~10 人日**（不含数据许可确认与上传带宽等待）。
**排期**：用户 2026-12-16 明确先做 ETF-FLOW-TOPIC，DATA-PACK 后面再做。

---

## 5. 风险与需要拍板

### 5.1 主要风险

| 风险 | 说明 | 对策 |
|---|---|---|
| **数据再分发许可** | 公开行情/ETF 份额/估值等来源条款不一，打包公开分发可能有限制 | **打包前细化标注 + 发包人勾选**：`allowed / review / forbidden`；`forbidden` 永不入包；`review` 需显式确认；每个入包 zone 强制写来源说明；先 `test` 包小范围验证再 `full`；导入端只校验接口/完整性/未篡改，不做合规检测（用户 2026-12-16 拍板） |
| 托管体积/下载速度 | 当前 270MB；未来可能 GB 级；GitHub 国内下载慢 | 暂只走 GitHub Releases Assets；单文件 >2GB 自动分卷 `parts`；仓库只放 manifest/index；暂不做镜像（用户拍板） |
| 新鲜度/版本漂移 | 包是历史快照；schema 升级后旧包可能不兼容 | manifest 带 `schema_version`/`min_app_version`；导入校验；快照 + 在线增量；**季度大更新**（用户拍板） |
| 覆盖用户数据 | 用户可能已在线下载了更新数据 | 默认“缺则补 + 旧则更新”，不删除用户自有文件；另提供「覆盖所选分区」选项（显式选择 + 二次确认）；导入前给差异摘要 |
| 私有数据泄漏 | 误把用户组合/策略/交易/凭据打进包 | 白名单 zone + 打包/导入双重拒绝私有路径；manifest `private_data=false`；测试断言 |
| Windows 文件锁/中断 | 导入时文件被占用/断电 | staging + 原子替换；失败回滚；后台任务可取消；磁盘空间预检 |
| 体量失控 | 什么都塞一个包 | 发包人勾选 zone + `test/full` 类型；按需拆包；新数据先走独立包 |

### 5.2 已拍板（用户 2026-12-16）与仍待确认的小项

**已拍板：**
1. 托管渠道：暂只走 **GitHub Releases**，不做对象存储/CDN/镜像。
2. 包范围：**发包人二次选择**；软件对可发布数据细化标注，勾选入包；先小范围测试再全量；不可分发源排除。
3. 来源与导入：打包必须备注来源说明；导入只校验接口/完整性/未被篡改，**不做合规检测**。
4. 更新策略：**季度大更新**（历史基线 + 在线增量更新最新交易日）。
5. 导入合并：默认“缺则补 + 旧则更新，不删用户自有文件”，另加**覆盖所选分区**选项。
6. 首版：只做**导入复制**，外置 SD/U 盘挂载后置。
7. 首次启动空数据湖：弹**二选一**（导入离线数据包 / 在线下载），保留「以后再说」；提示去 GitHub Releases 下载但**不直接给网址**。
8. 界面名称：**「离线数据包」**。

**仍待确认的小项（已按 2026-12-17 方案评审拍板落地）：**
1. 可发布性标注粒度 → **按数据集（资产 `AssetDef`）级**；注册表预留 provider 维度，真出现混合源不同政策时再拆数据集。
2. 发布策略维护 → **写在代码登记表 `data/pack_registry.py`（git 审核）**；发包人只能勾选 `allowed/review` 并补充来源说明，不能改 `forbidden`。
3. `test` 包抽样 → **资产子集 + `--limit-symbols N` / `--symbols` 按文件抽样**；日期范围重写 parquet 留 DP4。
4. 「覆盖所选分区」备份 → **强制备份被替换/移除的文件**到 `data_pack_backups/`，保留最近 3 份，失败自动回滚；默认合并只备份被覆盖的单个文件。
5. 首次启动「以后再说」 → **持久记住**（`data_pack_state.json: empty_prompt_dismissed`），数据湖仍为空时不反复弹；数据管理页保有入口。
6. 来源说明粒度 → **资产级必填 `source_note` + `sources` 列表**；有逐文件来源列的（`fin_report.source` / `valuation.source` / `etf_share_daily.shares_source,nav_source`）自动保留在文件内，其余由注册表默认 + CLI `--source-note KEY=说明` 声明。

---

## 6. 与 ETF-FLOW-TOPIC 的关系

- **排期（用户 2026-12-16）**：先做 ETF-FLOW-TOPIC，DATA-PACK 后面再做。
- ETF-FLOW-TOPIC 先用外部 provider（含 0.5~1 天数据源验证 spike）；DATA-PACK 后续解决现有行情数据的离线分发。
- 长期协同：ETF 份额/估值/财报等新数据集落进同一数据湖分区后，可纳入数据包可发布清单（经发包人勾选与来源说明）；用户导入数据包即可获得，无需为每个专题单独做初始化。

---

## 7. 完成判据

- ① 发包人可在打包界面/CLI 看到可发布数据标注并勾选，填写来源说明后生成 `.jianpack`（test/full），通过校验；
- ② 用户可在数据管理页选择包 → 看到差异摘要 → 默认合并或选择覆盖分区 → 导入成功 → 现有页面能读到导入数据；
- ③ 导入只校验接口/完整性/未篡改，不触碰任何用户私有文件，失败可回滚，重复导入幂等/可跳过；
- ④ 首次启动空数据湖弹出二选一且可「以后再说」，提示 GitHub Releases 但不直接给网址；
- ⑤ 仓库不包含大体积数据文件，仅有 `index.json` 与文档；
- ⑥ 相关 unit / integration / ui_smoke 有断言且 0 失败；`check_docs.py` 通过；
- ⑦ 完成后本文件 `git mv` 到 `docs/plans/done/`。

---

## 8. 实施记录（2026-12-17 · DP0–DP2 已落地）

### 8.1 模块结构（"资产登记表 + 存储适配器 + 包管线"）

| 文件 | 职责 |
|---|---|
| `data/pack_registry.py` | 可打包资产登记表（`AssetDef` 白名单）：`kline_daily` / `kline_daily_raw` / `etf_daily`(+`.meta.json`) / `etf_share_daily` / `futures_daily` / `index_daily` / `kline_min` / `fin_report` / `valuation` / `macro_eco` / `sentiment` / `hot_topic` / `trade_calendar` / `industry_map`；含 `publishable` / `default_include` / `sources` / `source_note` / `merge_policy`；`KNOWN_EXCLUDED` 登记明确不打包的派生/私有项 |
| `data/pack_adapters.py` | `PackRoots` + 存储适配：`parquet_symbol` / `parquet_date` / `json_doc` 枚举（自动跳过 `.tmp`/隐藏文件、成对带 `.meta.json`）、footer 日期范围、列合约校验、安全目标路径映射 |
| `data/pack_common.py` | 公共类型（`PackError`/`PackCancelled`/`VerifyReport`/`PlanItem`/`ImportPlan`）与常量/小工具 |
| `data/pack_build.py` | `build_pack`：读登记表资产 → 校验/抽样 → 写 manifest + SOURCES.md + LICENSE.txt + zip（parquet `ZIP_STORED`）；临时文件 + `os.replace` 原子落盘 |
| `data/pack_verify.py` | `verify_pack`：zip 安全（路径穿越/重复/体积上限）、manifest 严格校验、逐文件 sha256/字节数、parquet 列合约/footer、JSON 校验、未知资产跳过不阻断、私有/未登记文件拒绝、`min_app_version` 闸门 |
| `data/pack_plan.py` | `plan_import`：默认合并按 `(max_date, min_date, rows)` 判定 `new/update/same/keep_local`；日期分区按文件名；JSON 默认保留本地；sidecar 随主文件；覆盖模式先备份再整区替换 |
| `data/pack_import.py` | `import_pack` / `inspect_pack`：staging 临时文件 + 哈希复核 + `os.replace`；失败/取消回滚日志；强制备份 + 旧备份保留 3 份；写状态与安装清单副本；磁盘空间预检 |
| `data/pack_state.py` | `data_pack_state.json` / `data_pack_installed/<id>/manifest.json` / `data_pack_backups/` 原子读写与清理 |
| `data/data_pack.py` | 统一门面（原有 import 路径不变）+ `verify_installed` / `lake_is_empty` |
| `scripts/build_data_pack.py` | 构建 CLI：`--list` / `--assets`（含 `all`）/ `--pack-type` / `--limit-symbols` / `--symbols` / `--source-note KEY=...` / `--out` / `--user-data-dir` / `--force` |
| `ui/workers_pack.py` + `ui/workers.py` | `DataPackInspectWorker` / `DataPackImportWorker`（可取消回滚）/ `DataPackVerifyInstalledWorker` / `DataPackBuildWorker`（构建导出，可取消清理临时文件并计算输出 SHA256） |
| `ui/dialogs/offline_pack.py` + `_first.py` + `ui/widgets/offline_pack_parts.py` | 「离线数据包」导入弹窗（状态卡/选择包/资产勾选/合并 or 覆盖/预览/进度/回执/校验完整性/导出入口）+ 首次启动二选一引导（不显示网址） |
| `ui/dialogs/offline_pack_export.py` | 「导出离线数据包」弹窗：勾选本地有数据的公共资产（默认勾选见登记表，空资产不可选）、full/test 类型、test 每资产前 N 个主文件或按标的抽样、输出路径（默认 `USER_DATA_DIR/exports/jian-market-<日期>.jianpack`）、后台构建进度/取消、回执含路径/体积/资产数/SHA256 与「打开所在文件夹」 |
| `ui/views/data_manager.py` + `ui/main_window.py` | 数据管理页「📦 离线数据包」+「📤 导出数据包」入口；启动空数据湖引导（`JIAN_AUTO_DAILY=0` 或 `JIAN_PACK_PROMPT=0` 可关） |

### 8.2 DP0 实测（本机真实数据湖 → 临时目录，未写用户库）

- 全量包：10 个资产 / **6410 个文件** / **275.07 MB**（zip 276.1 MB），构建 **6s**；
- `verify_pack`：通过、0 错误，**1.92s**；
- `import_pack`（默认合并到临时 USER_DATA_DIR）：新增 6410、**15.96s**，`verify_installed` 全部通过；
- 读回样本 `000001.parquet` 4047 行、末日 2026-12-16（既有读取方无感）；ETF `510300.meta.json` 成对到达；私有文件未出现。
- 残留 `.tmp` 自动排除；`trade_calendar.json` / `industry_map.json` 作为 `aux/` 公共参考资产可选入包。

### 8.3 验收记录

- `tests/unit/test_data_pack.py`：8 条（构建/校验/篡改/私有拒绝/合并语义/覆盖备份/导入取消回滚/已安装校验/版本闸门/构建取消清理）；
- `tests/ui_smoke/test_offline_pack_ui.py`：7 条（预览→导入→校验完整流程、覆盖模式确认取消、首次启动文案无网址、首次启动逻辑/记住不再弹/导入分支、导入弹窗导出入口、导出界面 full/test 抽样、接线源码级检查）；
- 回归：unit 297/0、integration 3/0、ui_smoke 51/0、smoke_chart 1080/0、smoke_pages_overlay 1291/1（唯一失败仍为本机 `000004.parquet` 环境断言）。

### 8.4 DP3 余项（人工）

1. 产出正式包：**界面**打开「🗄 数据管理 → 📤 导出数据包」（或离线数据包弹窗「导出本机数据包…」）→ 选资产/输出路径（默认 `USER_DATA_DIR/exports/`）→「开始导出」，回执复制 SHA256；或 **CLI** 用 `py scripts/build_data_pack.py --pack-type full --pack-id jian-market --pack-version 2026Q4 --out <path>`（test 包可用 `--limit-symbols`/`--symbols`）；
2. 上传 GitHub Releases 资产；
3. 把包条目（`pack_id/pack_version/pack_type/released_at/data_cutoff/min_app_version/asset_name/url/sha256/bytes`）补进 `data/packs/index.json`；
4. 用户按 `docs/reference/SETUP.md` §7 的「离线数据包」步骤导入使用。

**2026-12-18 2.49 本地正式包已构建（待人工上传）**：
- 命令：`py scripts/build_data_pack.py --assets all --pack-type full --pack-id jian-market --pack-version 2026Q4 --out ~/.jian_data/exports/jian-market-2026Q4.jianpack --force`
  （显式 `--assets all` 才包含 `review` 级 `index_valuation` 与 `index_valuation_history`；默认导出集合按策略不含 review 资产）；
- 资产 14 个 / 文件 11,128 个 / 454.39 MB（字节数 **478,306,730**）· 数据截至 **2026-12-17**；
- SHA256：`2f0c72565ea7f550b50facdf74875298dab54e57c84cfa2c8382620e6f02a7b5`；
- `verify_pack`：通过（0 error / 0 warning）；
- 本地产物：`C:\Users\Administrator\.jian_data\exports\jian-market-2026Q4.jianpack`（未入仓库；GitHub Releases 上传与 `data/packs/index.json` 条目需人工完成后再填 URL）。

