# 测试分层（★2.21 收口）

| 层 | 目录 | 命令 | 约束 |
|---|---|---|---|
| unit | `tests/unit/` | `python -m unittest discover -s tests/unit -q` | 纯函数/内核；不依赖 Qt、不读用户目录、不联网 |
| integration | `tests/integration/` | `python -m unittest discover -s tests/integration -t . -v` | 临时种子湖；跨模块但不碰网络/真实用户数据 |
| ui_smoke | `tests/ui_smoke/` | `python -m unittest discover -s tests/ui_smoke -t . -v` + `python tests/ui_smoke/smoke_boot.py` | 离屏 Qt；独立测试模块 + 启动子集；不读真实用户目录 |
| legacy full smoke | `tests/smoke_*.py` | `python tests/run_smoke.py` | **只做发布前全量回归**；读本机数据湖，不再逐条搬进 ui_smoke |

## 分层边界

- **unit 不出现 PyQt**：Qt 相关测试必须在 `ui_smoke/`；
- **integration 不出现 Qt/网络**：只验临时数据湖和跨模块门面；
- **ui_smoke 不读真实用户目录**：统一用 `tests/seed_data.py` 或临时目录；
- **旧 16k 行冒烟不再是待拆债务**：保留为发布前全量回归，CI 不跑。

## CI 数据种子

`tests/seed_data.py` 是 integration / ui_smoke 的**唯一**种子入口：

- 在临时目录生成 24 根股票日线、ETF、期货、估值快照、财报；
- 不读写 `~/.jian_data`；
- 不发起网络请求；
- 切换 `settings.USER_DATA_DIR` 时，`get_lake()` 会按目录自动换湖。

CI 任务：

- `unit`：最小依赖，**224 条**，不装 PyQt、不 skip；
- `integration`：种子湖跨模块测试；
- `ui_smoke`：完整依赖；独立 Qt 测试 **18 条** + 离屏启动子集 **8 条**。

旧的两份全量冒烟只保留为发布前本地回归，不再继续拆分搬迁。
