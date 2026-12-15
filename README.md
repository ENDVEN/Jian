# Jian · 量化复盘与分析系统

> 桌面端（PyQt6）· 本地优先 · 数据不上云。期货交割单复盘 + A 股行情 / 回测 / 组合，一个程序里两条互不干扰的链路。

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](#安装与运行)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](#安装与运行)

---

## 截图

![行情工作台](docs/assets/market.png)

<sub>行情工作台：日线 / 分钟线 · 自选股分组 · 指标与公式叠加 · 画线与标注 · 数据体检</sub>

![组合](docs/assets/portfolio.png)

<sub>组合：净值曲线（5 档区间）· 持仓与分布 · 调仓记录（演示数据：三只权重股）</sub>

---

## 这是什么

| 链路 | 输入 | 你能看到什么 |
|---|---|---|
| **复盘**（只认期货） | 券商/期货公司导出的**交割单 Excel** | 交易流水、逐笔盈亏、资金曲线、月度热力图、深度复盘（K 线 + 买卖点 + 手绘标注） |
| **行情与回测**（只认 A 股，做多） | 公开行情源（可离线看已下载历史） | 日线/分钟 K 线、通达信方言公式回测、全市场筛选、广度统计、参数稳健性研究、**组合层级回测** |

两套数据各存各的：交易流水进 SQLite，行情进本地 Parquet 数据湖；**程序本体与用户数据物理隔离**（`~/.jian_data/`）。

---

## 功能一览

| 页面 | 能力 |
|---|---|
| **概览** | 资金曲线、年度日历热力图、账户摘要 |
| **记录** | 交割单导入、交易流水账、按品种/方向筛选 |
| **复盘** | 单笔交易回放、图表标注（32 种画线类型，按标的与周期保存） |
| **行情** | A 股 / ETF·LOF / 期货日线与分钟线、自选股与分组、指标叠加（MA/BOLL/MACD）、公式配方库 |
| **市场回测** | 单股公式回测 · 全市场筛选 · 广度统计 · 参数研究（含 walk-forward 与池化） |
| **组合** | 组合净值（5 档区间）、持仓表（含 PE/PB/ROE）、行业/市场分布、调仓记录（手动改成分 + 月末再平衡） |
| **函数总库** | 公式配方与方案管理、导出/导入（`.jianlib.json`，可选密码加密） |
| **数据管理** | 批量预下载、分区查看与清理、数据体检（缺口点名）、质量体检 / 修复预演 / 快照压实、财报与估值抓取 |

---

## 安装与运行

**系统要求：Windows 10 / 11（64 位）· Python 3.12+**。
（程序用到 Windows 的 Cookie / 代理读取接口，macOS / Linux 目前**未适配**；Python 3.12 是实测验证过的版本，更低版本未验证。）

```bash
git clone <repo-url> && cd Jian
pip install -r requirements.txt      # 依赖（全部精确锁定，可直接复现）
python main.py                       # 首次启动会在 ~/.jian_data/ 建数据目录
```

- 不下载行情也能用：导入交割单即可开始复盘。
- 行情需要联网下载一次（数据管理 → 批量预下载）；之后可离线浏览。
- 全部数据都在 `~/.jian_data/`，删掉该目录 = 清空软件数据（程序本身不受影响）。

---

## 数据来源与口径

- 行情：**AkShare**（A 股日线 **新浪主源 + 东财兜底**；期货新浪主力连续）。免费源，可能缺失或延迟。
- 价格口径：日线默认**前复权**（另存一份不复权）；分钟线只有真实成交价一种口径。
- 指标与回测：纯 Pandas 向量化 + 自研通达信方言 DSL；回测**只做多**、只含佣金、不含滑点。
- 从不用"今天的快照"冒充历史某天的值；缺数据一律标「数据不足」，不填 0。

---

## 免责声明

本项目仅供**学习与研究**，不构成任何投资建议。数据来自公开免费接口，可能存在缺失、延迟或错误；据此做出的任何决策与作者无关。

---

## 项目状态与反馈

- **1.0 里程碑已收官**（复盘 + 行情 / 回测 / 组合全链路可用），当前 **2.0**，后续按 **2.0x 递增**（2.01 / 2.02 …）；每条版本都有冒烟断言。
- 遇到问题或有需求：请到 [Issues](https://github.com/ENDVEN/Jian/issues) 提，附上 `~/.jian_data/logs/app.log` 里对应时间段的片段（**日志不含 Cookie 等凭据**）。
- 版本变更记录：`docs/history/recent.md`（最近几版）· `docs/history/changelog-1.md`（更早）。

---

## 许可证

**GNU General Public License v3.0**（全文见仓库根目录 [`LICENSE`](LICENSE)）。

Copyright (C) 2026 ENDVEN

- 你可以自由使用、修改、再分发；**再分发必须同样以 GPLv3 开源**，并保留版权与免责声明。
- 本项目使用 **PyQt6**（GPLv3 / 商业双许可），因此整体以 GPLv3 发布。
- 若你需要在闭源产品中使用，请自行购买 PyQt 商业授权并替换本项目相关依赖。

---

<details>
<summary>🤖 开发者 / AI 协作入口（点开）</summary>

- **当前状态与下一步（含已完成/待做/暂缓归类）** → [`docs/STATUS.md`](docs/STATUS.md)（唯一状态源；版本号本体在 `version.json`）
- **在办计划 / 已完成计划** → [`docs/plans/README.md`](docs/plans/README.md)（active 6 份：3 未开工/待排期 / 3 余尾巴或暂缓）
- **改哪个文件** → [`docs/reference/MODULE_INDEX.md`](docs/reference/MODULE_INDEX.md)（自动生成；`CODEMAP.md` 为过期手工版）
- **纪律与口径（必读两节，别通读）** → [`docs/RULES.md`](docs/RULES.md) §5 / §10
- **踩过的坑** → [`docs/playbook/INDEX.md`](docs/playbook/INDEX.md)（151 条 + 早期 1–70，先按关键词搜）
- **设计样板状态** → [`design/README.md`](design/README.md)

改完代码必跑（两条都要 0 失败）：

```bash
python -u tests/smoke_chart.py          # 内核：回测 / 公式 / 数据 / 下载
python -u tests/smoke_pages_overlay.py  # 页面：导航 / 接线 / 文案 / 纪律
```

> ⚠ 本机正在跑全市场下载时，"缓存命中"类断言会**假红**（数据湖文件 mtime 一直在变）——先停下载再跑。
> 📌 提交规矩：一律走 `py scripts/version_commit.py "短词组 短词组" [--push]`（自动 +0.01 并同步三处）；备注 ≤40 字；**未经作者同意不提交**。

</details>
