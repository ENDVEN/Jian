---
status: done
topic: 函数总库导出/导入（函数 + 方案双 section、跨机迁移、严格校验、备份回滚）
read_when: 要改函数总库的导出、导入、迁移格式或导入安全校验时
skip_if: 只改函数编辑器的语法/展示，不动资产/方案文件
verified: 2026-12-15
---

# 函数总库导出/导入方案（函数 + 方案）

> **状态（2026-12-15）**：P0–P4 + P3b + Qt UI 重构已随 **2.23 / 2.24** 提交，**用户已验收通过**，从 `active/` 移入 `done/`。
> P5 可选签名/官方包认证未做（原计划即“如需要”）；P6 文档/冒烟/版本提交已完成。
>
> 目标：一个文件同时带走**函数资产**和**方案**；两者在文件内、校验上、导入时互相独立。
> 后续软件升级即使方案 schema 不兼容，用户仍能只导入函数。
> **可行性：可行，不需要联网/后端。** 主要工作量在双 section 校验、引用重映射和导入 UI。

## 0. 结论先行

1. 一个 `.jianlib.json`，内部两个独立 section：`sections.functions` + `sections.plans`。
2. 两个 section 各有自己的 `schema_version`、`integrity.sha256`、规模上限和导入结果；
   **不用一个整文件 checksum 把两者绑死**。
3. 方案 section 覆盖两类：
   - M1 回测策略（`backtest_strategies.json` 的 `strategies`）；
   - M2/M3 筛选方案（`scan_strategies.json` 的 `strategies`）。
4. 不导出回测 `results` 档案、行情、偏好；只导出“方案定义”。
5. 导入默认两 section 都预演、分开确认；函数 checksum/格式失败不阻止方案，反之亦然。
6. 方案引用的 `asset_id` 在导入函数后重映射；找不到函数时清空引用但**保留方案内联快照**。
7. 安全边界不变：
   - 严格 schema + 规模上限 + 只解析不执行，是防“bug 植入”的主边界；
   - SHA-256 只能发现损坏/被改，不能证明“谁生成”；
   - 代码签名只做官方包认证，不能证明内容安全。
8. 导出可勾选**密码加密**（AES-256-GCM + PBKDF2-HMAC-SHA256）：
   - 没有密码无法读取内容；
   - 忘记密码无法恢复；
   - 买家拿到密码后仍可解密并转卖，**不是 DRM，不能防复制**。

## 1. 现状

| 项 | 事实 |
|---|---|
| 函数库 | `data/formula_store.py` → `~/.jian_data/formula_library.json` |
| M1 策略 | `data/strategy_store.py` → `~/.jian_data/backtest_strategies.json`，含 `strategies` 与 `results` |
| M2/M3 方案 | `data/scan_strategy_store.py` → `~/.jian_data/scan_strategies.json` |
| 函数引用 | M1 顶层 `asset_id`；M2/M3 在 `config.asset_id`；另有内联函数快照 |
| 解析 | `core/formula` 的 `FormulaEngine.validate/parse`；不执行代码 |
| 现有导出 | 设置页有偏好导入导出，但函数/方案没有专用迁移包 |

## 2. 产品范围

### v1 做

- 函数总库工具栏增加「导出…」「导入…」；
- 导出时可选：
  - ☑ 函数（默认勾选）
  - ☑ 方案（默认勾选；含单股回测 + 筛选方案）
- 函数导出范围：全部 / 当前筛选结果 / 当前选中；方案可逐条勾选导出；
- 可选密码加密（至少 8 位 + 二次确认）；
- 导入预览分两张卡：函数 section、方案 section；各自显示条数、版本、checksum、非法条目、冲突；
- 两个 section 可独立导入：
  - 方案版本过高/全部非法 ⇒ 只跳过方案，函数仍可导入；
  - 函数 section 损坏 ⇒ 方案仍可导入（但引用会清空/降级，见 §5.3）；
- 导入前备份当前相关库；写失败恢复；
- 导入后刷新总库，显示两个 section 的结果和备份路径。

### v1 不做

- 不导出回测结果档案 `results`（用户已拍板：只带方案定义）；
- 不导出行情、偏好、扫描结果；
- 不做云同步、账号同步、自动上传；
- 函数范围与方案勾选互相独立：函数按范围，方案按列表逐条勾选；
- 密码加密只做文件级机密性，不做 DRM、授权/租约、防转卖；
- 不自动运行导入的函数/方案，不自动载入 `used_at` 最近项；
- 不把导入文件当可执行插件/脚本。

## 3. 文件格式（v1）

扩展名：`.jianlib.json`（UTF-8、可读、可审；不用 zip/二进制）。

```json
{
  "format": "jian.function-library",
  "bundle_schema": 1,
  "app_version": "<导出时 version.json 的版本>",
  "exported_at": "2026-11-30T12:00:00",
  "source": "local_export",
  "sections": {
    "functions": {
      "schema_version": 1,
      "items": [
        {
          "id": "a1b2c3d4",
          "name": "均线多头",
          "segments": [
            {"text": "MA(C, 5) > MA(C, 10)", "target": "main"}
          ],
          "params_text": "N=5",
          "source": "hub",
          "created_at": "2026-11-01 10:00:00",
          "updated_at": "2026-11-01 10:00:00"
        }
      ]
    },
    "plans": {
      "schema_version": 1,
      "items": [
        {
          "kind": "backtest",
          "id": "e5f6...",
          "name": "均线策略",
          "payload": {
            "asset_id": "a1b2c3d4",
            "segments": ["MA(C, 5) > MA(C, 10)"],
            "params_text": "N=5",
            "condition_buy": "C > MA(C, 5)",
            "condition_sell": "C < MA(C, 5)"
          }
        },
        {
          "kind": "scan",
          "id": "9a8b...",
          "name": "低估值筛选",
          "payload": {
            "config": {
              "asset_id": "a1b2c3d4",
              "formula": "MA(C, 5) > MA(C, 10)",
              "params": "N=5",
              "thresholds": {},
              "scope": "all",
              "index_code": "",
              "adjust": "qfq"
            }
          }
        }
      ]
    }
  },
  "integrity": {
    "algorithm": "sha256",
    "functions": "hex...",
    "plans": "hex..."
  }
}
```

加密包不改变上述明文 schema；外层是：

```json
{
  "format": "jian.function-library.encrypted",
  "encryption": {
    "schema_version": 1,
    "algorithm": "AES-256-GCM",
    "kdf": "PBKDF2-HMAC-SHA256",
    "iterations": 600000,
    "salt": "base64...",
    "nonce": "base64..."
  },
  "ciphertext": "base64..."
}
```

密码只用于派生密钥，不落盘、不进日志；密码错误和密文被改统一报“密码错误或文件已被修改”。

规则：

- `sections` 至少有一个；导出勾选哪些就出现哪些；
- 两个 section 的 item 字段都**拒绝未知字段**；
- `bundle_schema` / 各 `schema_version` 只能 `1`；更高版本逐 section 跳过，不拖累另一 section；
- `used_at` / `syntax_state` / 回测 `results` 不导出；
- 函数 item 的 `id` 不空、section 内不重复；名称 section 内不重复；
- 方案 item 必须有 `kind`，只允许 `backtest` / `scan`；
- 方案 `payload` 的字段按对应库现有保存 payload 做白名单；未知字段拒绝；
- 方案里的公式/参数/阈值只当数据，不执行；
- 名称、参数、公式段按纯文本处理；UI 不允许当富文本/HTML 渲染。

## 4. 校验与安全设计

### 4.1 分区校验

```text
文件层：大小、UTF-8、JSON 合法、重复 key、sections 至少一个
bundle 层：format / bundle_schema / 两个 section 的类型
section 层（各自独立）：
  schema_version
  字段白名单 / 规模上限
  section checksum
  语义校验（函数可解析；方案 payload 合法）
  冲突分析
落盘层（各自独立）：
  备份 → 原子写 → 回读 → 失败恢复
```

关键：

- **不计算跨 section 的总 checksum**；
- `integrity.functions` 只校验 functions；`integrity.plans` 只校验 plans；
- 任一 section 校验失败，只标记该 section 不可导入；
- 顶层 `format`/`bundle_schema` 坏了才整体拒绝（没有可解释的 section）。

### 4.2 规模上限

建议集中成常量：

```text
文件 ≤ 8 MiB
functions.items ≤ 2000
plans.items ≤ 2000
segments/item ≤ 32
segment 文本 ≤ 4000 字符
params_text ≤ 2000 字符
name ≤ 80 字符
plan payload JSON 深度 ≤ 8
plan payload 序列化 ≤ 256 KiB/条
```

- JSON 解析用 `object_pairs_hook` 拒绝重复 key；
- 单条解析失败只记录为“非法条目”；
- 每个 section 默认 **all-or-nothing**：有非法条目就不导入该 section；
- 用户显式勾选“跳过非法条目”才允许该 section 部分导入（仍先备份）；
- 捕获 `RecursionError`、`MemoryError`（在规模上限内）和解析异常，不甩 traceback；
- 导入只 `FormulaEngine.validate/parse`，不 `evaluate`；
- 不根据文件内容拼路径、URL、命令。

### 4.3 校验和

- canonical payload = 该 section 对象去掉自身 `integrity` 后的 canonical JSON；
- `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)` → SHA-256；
- 两个 digest 分别放在 `integrity.functions` / `integrity.plans`；
- 导入时按 section 重算；不匹配只废该 section；
- 校验和只防损坏/无意修改；恶意修改者可重算，不能当签名。

### 4.4 密码加密（可选）

- 算法：AES-256-GCM；KDF：PBKDF2-HMAC-SHA256，随机 salt 16B、nonce 12B、迭代 600,000；
- 密码至少 8 位，导出时二次确认；密码不写入包、不写日志、不保存；
- 加密后再写文件；导入时先解密，再走普通 bundle 校验；
- 错误密码/密文篡改统一失败，不泄露“密码是否正确”以外的信息；
- 忘记密码无法恢复；加密不是 DRM，买家解密后仍可转卖。

### 4.5 方案兼容性

- 每个 section 独立 `schema_version`；
- 方案 section 版本高于当前支持 ⇒ 显示“方案版本过高，已跳过；函数仍可导入”；
- 单条 `kind` 不支持 ⇒ 列入该 section 非法条目，不阻止函数；
- 方案字段缺失/类型错 ⇒ 该条非法；是否整 section 跳过由用户选择；
- 不允许旧版方案静默套用新版默认值而改变行为。

### 4.6 签名（可选，后续）

- 官方包才考虑离线私钥签名 + 客户端内置公钥验签；
- UI 三态：`官方签名有效` / `未签名` / `签名无效（拒绝）`；
- 不内置共享 HMAC 密钥（可提取，假安全）；
- 签名只证明“谁签的”，不证明公式/方案运行安全。

## 5. 导入流程

```text
选择文件
→ 若为加密包：输入密码 → AES-GCM 解密（失败即停）
→ 文件/JSON/bundle 校验
→ 分别校验 functions / plans（版本、checksum、schema、规模、语义）
→ 分别分析冲突
→ 预览两张卡（可导入/非法/冲突/新增/跳过）
→ 用户分别勾选要导入的 section
→ 备份当前相关库
→ 先函数（生成 id 映射）→ 再方案（重映射 asset_id）
→ 各 section 原子写 + 回读
→ 单 section 失败只恢复该 section
→ 刷新总库
```

### 5.1 分区独立性

- 函数成功、方案失败：函数保留；方案恢复旧库/不写；
- 方案成功、函数失败：方案可导入，但 `asset_id` 找不到对应函数 ⇒ 清引用、保留内联快照；
- 函数 section 版本过高：跳过函数；方案仍可导入，但同样清引用；
- 方案 section 版本过高：只导入函数；
- **不因为一个 section 失败回滚另一个已成功的 section**。

### 5.2 冲突策略

两个 section 默认都是 **只新增，不覆盖**：

| 情况 | 默认 |
|---|---|
| 同 id + 同内容 | 跳过（幂等） |
| 同 id + 不同内容 | 生成新 id，名称加「·导入」后缀 |
| 不同 id + 同名 | 生成新 id，名称加「·导入」后缀 |
| 目标库为空 | 可保留原 id（便于引用体系迁移） |

不提供默认“全部覆盖”；覆盖必须单独二次确认并备份。

### 5.3 引用重映射

- 导出时保留函数 `id` 和方案的 `asset_id`；
- 导入函数后建立 `old_id -> new_id` 映射：
  - 同 id 同内容 ⇒ 原 id；
  - 冲突重命名 ⇒ 新 id；
- 方案导入时按映射改写：
  - M1：顶层 `asset_id`；
  - M2/M3：`config.asset_id`；
- 映射不到函数 ⇒ **删除 `asset_id`，保留方案内联 `segments`/`function` 快照**；方案仍可载入，只是失去“同步最新函数”的关联；
- 预览必须显示“将有多少方案失去函数关联”。

### 5.4 备份与恢复

- 备份目录：`~/.jian_data/library_backups/<YYYYMMDD_HHMMSS>/`；
- 包含：
  - `formula_library.json`
  - `backtest_strategies.json`
  - `scan_strategies.json`
  - `manifest.json`（两个 section 的校验结果、导入条数、备份时间）
- 只导入函数时也备份方案文件（成本低，便于整包回滚）；
- 不自动删除旧备份；保留策略另定；
- 单 section 写失败/回读失败：只从备份恢复该 section；
- 成功后显示备份路径，不自动清理。

## 6. UI 设计

- 函数总库工具栏：`导出…` / `导入…`；
- **UI 设计样板（用户已拍板，Qt 已按此重构）**：`design/2.23-library-export/v3-final-window.html` = V3 Porcelain & Cobalt 的视觉元素 + V2 的居中窗口，不再用右侧抽屉；用户总览见 `index.html`。Qt 窗口已加标题区拖拽 + 右下角缩放；范围/摘要/方案 section 计数统一口径。
- 导出对话框：
  - ☑ 函数（N 条）
  - ☑ 方案（单股回测 N 条 / 筛选方案 N 条）
  - 函数范围：全部 / 当前筛选结果 / 当前选中
  - 方案列表：逐条勾选（单股回测 / 筛选方案）
  - ☐ 使用密码加密（至少 8 位 + 二次确认）
  - 默认全选；至少选一个；
  - 文件名 `jian_library_<date>.jianlib.json`。
- 导入预览：
  - 两张卡：函数 section / 方案 section；
  - 每张卡显示：版本、条数、checksum、非法条目、冲突、是否可导入；
  - 函数卡默认勾选；
  - 方案卡仅在“版本可支持且至少一条可导入”时默认勾选；
  - 方案版本过高时明确写“方案跳过，不影响函数”；
  - “未签名”明确写成人话；
  - 取消不写盘；确认后备份+写入。
- 错误文案：说“不是本软件的函数库文件 / 函数版本过高 / 方案版本过高 / 第 N 条公式无法解析 / checksum 不一致”，不甩 traceback。

## 7. 实现落点

| 层 | 文件 | 职责 |
|---|---|---|
| 纯编解码/校验 | `data/library_transfer.py` | bundle 格式、双 section canonical/checksum、schema/规模、冲突、引用重映射、导入计划；零 Qt/零 IO |
| 加密 | `data/library_crypto.py` | AES-256-GCM + PBKDF2；密码错误/篡改统一失败 |
| IO/备份 | `data/library_io.py` | 收集、文件读写、三库备份、分区写入/恢复 |
| 函数存储 | `data/formula_store.py` | 批量导入入口；保持原子写 |
| 方案存储 | `data/strategy_store.py` / `data/scan_strategy_store.py` | 批量导入入口；不改变现有单条 CRUD |
| UI | `ui/views/formula_hub.py` + `ui/widgets/hub_flow.py` + `ui/dialogs/library_transfer.py` | 工具栏、范围/密码、双 section 预览、确认 |
| 测试 | `tests/unit/test_library_transfer.py` / `test_library_io.py` / `test_library_crypto.py` + `tests/ui_smoke/test_library_transfer_ui.py` | 纯逻辑/IO/加密/UI 分层 |
| 文档 | 本文件 + `docs/STATUS.md` | 完成后收口 |

原则：

- 编解码不依赖 Qt；
- UI 不直接 `json.load` 用户文件；
- 导入写盘只经各 store，不另开写路径；
- 不修改现有三个库的文件格式；
- 方案 section 的 payload 白名单以对应 UI 保存 payload 为准，不另造一套字段。

## 8. 测试与验收

### 单元（纯逻辑）

- 双 section 正常导出 → 两个 checksum 可分别复算；
- 改 functions 一个字符 → functions 失败、plans 仍通过；
- 改 plans 一个字符 → plans 失败、functions 仍通过；
- 方案 `schema_version` 过高 → 只跳过 plans；
- 函数 section 版本过高 → 只跳过 functions；
- 未知字段/重复 key/超规模 → 对应 section 拒绝；
- 公式语法错误 → 对应 section 非法；
- 方案 `kind` 未知/payload 非法 → 该条非法；
- 同 id/同名冲突 → 正确导入计划；
- 函数 id 重映射 → 方案 `asset_id` 正确改写；
- 找不到函数 → 清 `asset_id`、保留内联快照；
- `used_at` / `results` 不进入导出；
- 空 section/空文件 → 明确结果；
- 加密往返一致；错误密码/密文篡改失败；短密码拒绝；
- 当前筛选/选中函数子集导出与所选 id 一致。

### 集成（临时目录）

- 备份三库 + manifest 存在；
- 函数成功、方案失败 → 函数保留、方案恢复；
- 方案成功、函数失败 → 方案可导入但引用降级；
- 两 section 都成功 → 回读一致；
- 默认不覆盖已有同名资产/方案。

### UI 冒烟

- 预览前不写盘；
- 取消后三库不变；
- 方案 checksum 失败时，函数卡仍可确认；
- 函数 checksum 失败时，方案卡仍可确认；
- 方案版本过高文案显示“跳过，不影响函数”；
- 确认后刷新总库并显示备份路径；
- 坏 JSON/未知文件不崩溃、不弹 traceback。

### 验收口径

1. 两台电脑之间可迁移函数 + 方案；
2. 方案升级不兼容时，函数仍能独立导入；
3. 任一 section 被改坏，不影响另一 section；
4. 恶意/畸形 JSON 不写库、不执行代码、不崩溃；
5. 导入失败能恢复对应库；
6. 默认不覆盖用户已有资产/方案。

## 9. 分阶段

| 阶段 | 内容 | 验收 |
|---|---|---|
| P0 | 本计划 + 双 section 格式/兼容/威胁模型定稿 | 用户确认 |
| P1 | `data/library_transfer.py` 双 section 编解码/校验/冲突/引用映射 + 单测 | ✅ 已落地（工作区）：15 条单测 + 真实库内存构建通过 |
| P2 | 导出/导入 UI + 双 section 预览 + 备份/恢复（v1 全量导出） | ✅ 已落地（工作区）：工具栏/预览/备份/分区恢复；ui_smoke 绿 |
| P3 | 按当前筛选/选中的**函数**导出 | ✅ 已落地（工作区）：范围选择 + function_ids 子集 |
| P3b | 按勾选导出**方案**子集 | ✅ 已落地（工作区）：方案列表逐条勾选 + `(kind,id)` 过滤 |
| P4 | 可选密码加密（AES-256-GCM + PBKDF2） | ✅ 已落地（工作区）：往返/错密码/篡改测试 |
| P5 | 可选签名/官方包认证（如需要） | 明确“未签名/有效/无效”三态 |
| P6 | 文档收口 + 冒烟 + 版本提交 | 用户验收/双机实测 |

## 10. 风险与明确不做

- **风险：checksum 不是签名**。恶意修改者可重算；不要宣传成“防黑客”。
- **风险：方案兼容性**。旧方案可能需要字段迁移；不能静默套默认值改变行为。
- **风险：引用断链**。函数冲突重命名后，方案引用需重映射；找不到时清引用但保留快照。
- **风险：函数语法合法 ≠ 方案运行安全/结果正确**。导入只保证可解析、不执行、不自动运行。
- **风险：密码加密不是 DRM**。买家拿到密码后可解密、复制、转卖；不能承诺防转卖/授权控制。
- **风险：忘记密码无法恢复**。不保存密码、不设后门；导出前必须二次确认。
- **不做**：zip/二进制插件、自动执行、联网校验、云端同步、默认覆盖。
- **不做**：内置共享签名密钥（可提取，属于假安全）；不用自制加密算法。

## 11. 已拍板 / 待拍板

已拍板（2026-11-30）：

1. 函数 + 方案都导出/导入；
2. 合并到一个文件，但两个 section 数据、校验、导入互相独立；
3. 方案未来不兼容时，函数仍可导入；
4. 默认冲突策略“只新增，不覆盖，重名加 ·导入”；
5. v1 先 checksum + 严格校验，签名后置；
6. 扩展名 `.jianlib.json`；
7. 默认有非法条目就整体拒绝该 section，显式勾选才允许部分导入；
8. 方案只带定义，**不带 `results` 回测档案**；
9. 按当前筛选/选中的函数或方案导出**确认要做**：P3 做函数子集，P3b 做方案子集；
10. 导出可选密码加密；至少 8 位、二次确认；忘记密码不可恢复；
11. 明确加密不是 DRM：买家解密后仍可转卖，不能承诺防复制/授权控制。

实现顺序补充：

```text
v1：全量函数 + 全量方案 → 导入/预览/备份
P3：当前筛选/选中子集导出
P4：可选官方签名
```
