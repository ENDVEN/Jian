# 指数估值 · 主列表样式稿与实机对照（2.43）

> 交易系统子分类「指数估值」的 HTML 样式稿 + 实机 Qt 主列表对照。
> 对应计划：`docs/plans/active/INDEX-VALUATION.md`。
> 验收顺序：样式稿评审（**已通过并二次修订**）→ 主列表（**已落 Qt，详情页仅占位窗口，待评审/实机验收**）→ 之后单独开详情页内容。

## 怎么看

HTML 样式稿（自包含，无外网依赖）：直接用浏览器打开 `index.html`

- 右上角「切换深色」或 URL `?theme=dark`：浅/深色预览；
- 分类页签：`精选 / 自选 / 规模 / 行业 / 策略 / 主题 / 境外 / 组合`；
- 搜索框按名称/代码过滤；点击表头切换排序：
  - 默认 `PE分位(近10年)` 升序，**PE分位着色**；
  - 点 `最新PE / PE分位`：PE分位着色（低绿→高红）；
  - 点 `最新PB / PB分位`：PB分位着色（PE分位回归普通文字）；
  - 点 `股息率 / 股息率分位`：股息率分位反向着色（高分位=便宜→绿，低分位→红）；
  - 点 `ROE / 今年收益`：清除分位着色；
- 右上 `? 口径说明` 打开说明弹窗；
- URL 直达：`?cat=hy&sort=pb_pct`（行业按 PB分位排序并着色）、`?cat=zuhe`（组合）、`?cat=zx`（自选）、`?cat=cl`（策略，含估值不适用/陈旧行）、`?modal=1`（打开弹窗）。

实机截图（Qt 主列表已按样式稿落地，用参考站 2026-12-17 快照喂本地缓存后渲染）：

| 文件 | 内容 |
|---|---|
| `qt-light-main.png` / `qt-dark-main.png` | 实机浅/深色主列表（精选，默认 PE分位着色） |
| `qt-light-pb.png` | 实机行业页点击 PB分位 → 动态着色切换（PE分位回归普通文字） |
| `qt-light-zuhe.png` | 实机组合页（仅列表 + 今年收益，估值列 `—`） |
| `qt-light-zx.png` | 实机自选页（复用自选列表，仅列表 + 今年收益） |
| `qt-light-detail-placeholder.png` | 实机详情占位窗口（点击行进入，`← 返回指数估值`） |
| `qt-light-help.png` | 实机口径说明弹窗 |

HTML 样式稿截图：`light-main.png`、`dark-main.png`、`light-pb.png`、`light-cl.png`、`light-zuhe.png`、`light-zx.png`、`light-help.png`。

> 顶部「设计样式稿 · 2.43」预览条只用于原型切换主题与说明，不属于最终 Qt 页面。

## 二次反馈落实（2026-12-17）

1. **涨跌色保持软件现有**：沿用 `ui/theme.py` 的 `positive`=涨绿、`negative`=跌红（区别于参考站涨红跌绿），Qt 实机与样式稿一致。
2. **等级按主指标统一**：`荐PB` 行按 PB 分位判定等级（细分有色列表/详情都显示「中性」），不再出现列表按 PE、详情按 PB 的分裂。
3. **分位着色动态跟随当前排序列**：如上看法；共识仍是「越便宜越绿、越贵越红」。Qt 实机 `color_anchor_for_sort` 实现并已有测试钉住。
4. **默认排序**：仍按 `PE分位(近10年)` 升序（与参考站一致）。
5. **组合**：当前只展示组合名 + 今年收益（按成分权重+现金的本地日线加权计算；缺数据如实 `—`），PE/PB/股息率/ROE/分位 `—`；个股 PE/PB 本地自算 + 组合估值接口列为后续独立任务。
6. **自选**：与组合同处境，复用 `WatchlistStore`；当前只展示自选列表 + 今年收益，估值列 `—`；估值接口后续单独建设。

## Qt 实机落点（工作区，未提交）

- `data/index_registry.py`：190 只指数静态注册表 + 8 类顺序 + 荐PB/荐股息归属；
- `data/index_valuation_feed.py`：Provider（6 类快照接口）+ 规范化 + 序列化；
- `data/index_valuation_service.py`：快照缓存/刷新/分类行 + 自选/组合仅今年收益；
- `core/index_valuation.py`：分档/主指标/动态着色/排序/格式化/今年收益计算；
- `ui/widgets/index_val_parts.py` / `index_val_table.py`：QSS、胶囊、状态 chips、搜索框、口径弹窗、空占位页、主表 Model/Delegate/Header/View；
- `ui/views/index_valuation.py` + `ui/workers_index.py`：页面、详情占位 `QStackedWidget`、后台刷新；
- `ui/views/trading_system.py`：注册「指数估值」（与「国家队跟踪」同级、默认第 2、可排序）；
- 测试：`tests/unit/test_index_valuation.py`（13 条）、`tests/ui_smoke/test_index_valuation_ui.py`（5 条）等。

## 还原度说明

- Qt 主列表逐项对照样式稿：页头两行布局（标题/中性副标题 + 状态 chips + 按钮）、8 个胶囊名称+数量（active accent 实底）、224×32 向量放大镜搜索框、卡片内 toolbar + 自绘表头（排序列 accent + ▲/▼）+ 行高 62 三行名称区 + 数值右对齐/热力淡底 + 图例/脚注；
- 颜色全部读 `ui/theme.py` token，浅/深色自动跟随；主题切换 `apply_theme()` 重建 QSS/图例/自绘控件；
- 与样式稿的小差异：实机表格卡片撑满可用高度（组合/自选等少量行时下方留白在卡片内），非样式缺陷；如需改为“内容高度卡片 + 页面滚动”可再调。

## 下一步

你评审实机主列表（可点 `⟳ 更新数据` 抓真实快照；实测约 10s）与 `qt-*.png` 对照后，指出还原度/交互微调项；主列表拍板后按计划 S2 单独开详情页内容（估值走势 / 估值信息 / 指数业绩 / 阶段涨幅 / ROE / 成分股行业穿透，含关联基金；盈利预测/相关性/分时不做的保持不做）。
