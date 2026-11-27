# 测试分层（★2.16）

| 层 | 目录 | 命令 | 约束 |
|---|---|---|---|
| unit | `tests/unit/` | `python -m unittest discover -s tests/unit -q` | 纯函数/内核；不读用户目录、不联网 |
| integration | `tests/integration/` | `python -m unittest discover -s tests/integration -t . -v` | 临时种子湖；跨模块但不碰网络/真实用户数据 |
| ui_smoke | `tests/ui_smoke/` | `python tests/ui_smoke/smoke_boot.py` | 离屏 Qt；CI 只跑启动子集，不跑 16k 行全量冒烟 |
| legacy full smoke | `tests/smoke_*.py` | `python tests/run_smoke.py` | 发布前本地必跑；仍读本机数据湖 |

## CI 数据种子

`tests/seed_data.py` 是 integration / ui_smoke 的**唯一**种子入口：

- 在临时目录生成 24 根股票日线、ETF、期货、估值快照、财报；
- 不读写 `~/.jian_data`；
- 不发起网络请求；
- 切换 `settings.USER_DATA_DIR` 时，`get_lake()` 会按目录自动换湖。

CI 任务：

- `unit`：最小依赖，163 条；
- `integration`：种子湖跨模块测试；
- `ui_smoke`：安装完整依赖，离屏启动主窗口并验证惰性建页/组合页首次可见。

旧的两份全量冒烟仍保留在 `tests/` 根目录，等后续按测试段搬迁到 `ui_smoke/`；在此之前
不要把 CI 的轻量 ui_smoke 与本地全量冒烟混为一谈。
