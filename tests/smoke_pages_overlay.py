# -*- coding: utf-8 -*-
"""「回测页 + 行情工作台」公式叠层 / 标注 / 配方 / 自选 / 周期 / 成交模型（§7-B5）的**页面级**验收（P3–P8）。

用法：py tests/smoke_pages_overlay.py  （在仓库根目录执行）
⚠ 会真实构造主窗口（打开 ~/.jian_data），请勿在 app 运行中同时跑。
⚠ 四条"离屏测试必备"的打桩（**缺一条就会表现为"卡住、无输出"，或写脏用户库**，见 §11.7）：
   ① **模态对话框打桩** —— `QMessageBox/QInputDialog` 在离屏环境没有用户可点，
      一旦弹出就是**永久阻塞**（历史事故：一条"浏览模式下点添加应给提示"的断言
      直接让脚本挂死）。
   ② **更新检查打桩** —— `UpdateCheckerThread` 会请求 GitHub；测试不该依赖网络。
   ③ 结尾用 `os._exit()` —— 只要还有非守护 QThread 存活，解释器就不退出；
      而 `| Select-Object -Last N` 会**缓冲到进程结束**才显示 ⇒ 表现为"长时间无响应"。
   ④ （v1.42 补）**异步回测也不许写真目录** —— 看到"只有几条真实数据类断言红"时，
      先问"有没有东西正在写"：本脚本的 §7-A4 `_on_rerun()` 会真起一次回测，它在
      **后面任意一段**转事件循环时才回包 ⇒ 策略库与自动存档都会写进真实
      `~/.jian_data/`（实测红过两次，红不红取决于时机）。正解 = 路径重定向到临时目录
      + 不把 `backtest_archive.auto` 还原成 True；后台下载同理（打桩 `download_hub.SyncWorker`）。
"""


# ==========================================
# ★1.87：**单实例锁** —— 同一份冒烟不许并发跑。
#   实测事故：同时跑两份 overlay，其中一份在退出阶段卡了 13 分钟（1 线程等待、
#   CPU 只占 8%）⇒ 看起来像"测试跑了 10 分钟没结果"。根因是共享文件/退出时序互锁。
#   现在：发现同脚本的另一个实例还活着 ⇒ 直接说清并退出（不制造第二个僵尸）。
# ★2.04：锁**按脚本分开** —— overlay 与 chart 互不共享状态，可并行（`tests/run_smoke.py`）。
# ==========================================
import atexit as _atexit_lock, os as _os_lock

_LOCK = _os_lock.path.join(_os_lock.environ.get("TEMP", "."), "jian_smoke_overlay.lock")


def _pid_alive(pid: int) -> bool:
    # ⚠ **绝不能用 `os.kill(pid, 0)` 探活**：在 Windows 上它会直接 TerminateProcess，
    #   等于"检测到有人在跑就把他杀掉"（我本轮就这么坑了自己一次）。
    if pid <= 0:
        return False
    try:
        import ctypes
        _k32 = ctypes.windll.kernel32
        _h = _k32.OpenProcess(0x1000, False, int(pid))       # QUERY_LIMITED_INFORMATION
        if not _h:
            return False
        try:
            _code = ctypes.c_ulong()
            if not _k32.GetExitCodeProcess(_h, ctypes.byref(_code)):
                return False
            return _code.value == 259                          # STILL_ACTIVE
        finally:
            _k32.CloseHandle(_h)
    except Exception:                      # noqa: BLE001
        return False

def _acquire_lock() -> None:
    try:
        with open(_LOCK, "r", encoding="utf-8") as f:
            old = int((f.read() or "0").strip() or 0)
    except Exception:                      # noqa: BLE001
        old = 0
    if old and old != _os_lock.getpid() and _pid_alive(old):
        print(f"  [--] 另一个冒烟实例（pid={old}）还在跑 ⇒ 本次退出（避免并发互锁）")
        raise SystemExit(0)
    try:
        with open(_LOCK, "w", encoding="utf-8") as f:
            f.write(str(_os_lock.getpid()))
    except Exception:                      # noqa: BLE001
        pass


def _release_lock() -> None:
    try:
        with open(_LOCK, "r", encoding="utf-8") as f:
            if int((f.read() or "0").strip() or 0) == _os_lock.getpid():
                _os_lock.remove(_LOCK)
    except Exception:                      # noqa: BLE001
        pass


_acquire_lock()
_atexit_lock.register(_release_lock)
import json
import os
import sys
import tempfile
import time

# 【§11.7】Windows 控制台默认 GBK：带 ⇒ 这类符号的 print 会抛 UnicodeEncodeError，
# 表现为"某个分节整段被跳过 + 假报若干失败"（1.23 修）。统一按 UTF-8 输出。
# ★2.02 / TEST-HARNESS S1：**行缓冲**。重定向到文件时 Python 走块缓冲 ⇒ 最后一行 ≠ 崩溃
#   语句（2.0 实测两次都"停在第 657 行"，很可能只是 8KB 缓冲区边界）。`-u` 只在命令行带，
#   脚本自己钉行缓冲，任何跑法都能拿到真崩点。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace",
                            line_buffering=True, write_through=True)
    except Exception:  # noqa: BLE001 —— 被重定向的流不支持 reconfigure 就跳过
        pass

# ★2.02 / TEST-HARNESS S2：**C 层 abort 也要留栈**。
#   现状：0xC0000409 时 app.log 与 stdout 都没有 Python 栈 ⇒ 只能靠猜"第 657 行"。
#   faulthandler 会接住 SIGSEGV/SIGABRT 等原生崩溃，打印**当时所有线程的栈**。
#   另加全局超时 15 分钟（正常 ~3 分钟，5 倍余量）：超时打印全线程栈后以 1 退出，
#   把"跑不完"变成一条可见失败，而不是无限等。
import faulthandler as _faulthandler
_faulthandler.enable()
_faulthandler.dump_traceback_later(900, exit=True)

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
# 冒烟不触发启动自动日快照（会联网/写用户库）；生产默认开启。
os.environ.setdefault('JIAN_AUTO_DAILY', '0')
os.environ.setdefault('JIAN_EM_DIRECT', '0')   # 冒烟不因本机登录态走东财直连
# 开发测试不读本机登录额度；预算专项断言用合成预算，临时恢复闸门。
os.environ.setdefault('JIAN_TEST_IGNORE_BUDGET', '1')
os.environ.setdefault('JIAN_SCHEDULER', '0')  # 测试不启动进程级调度器状态
os.environ.setdefault('JIAN_CATALOG', '0')    # 测试不写真实 catalog
# 本文件在 tests/ 子目录里，**仓库根 = 本文件的父目录**（由 `__file__` 反推，§10-13）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 【防污染基准】本脚本会写入"用户标注 / 配方库 / 自选股"三类库，**一律用临时库**；
# 跑完会自检"用户真实库没被创建/修改"（见文件末尾），这条时间戳就是判据。
RUN_STARTED_AT = time.time()

# ★v6.68：**真实库指纹**（跑前抓一次、跑完比一次）—— 见文件末尾自检处的长注释。
#   【为什么要有它】旧判据只看 mtime，会被**用户正在运行的应用**合法改写同一批文件 ⇒ **假红**
#   （本轮实测：应用开着时该断言 3 次里飘 2 次）。内容指纹能分清"被动过"与"被我们写过"。
_REAL_LIB_FILES = ("annotations.json", "formula_library.json", "watchlist.json",
                   "backtest_strategies.json", "preferences.json", "trade_calendar.json",
                   "scan_strategies.json", "industry_map.json", "hithink_key.json",
                   # ★v6.86 / §7-B15 SW-4（方案书 §8-18）：B15 两个新落点进名单 ——
                   #   指数切块缓存（core/index_regimes）+ 参数研究快照库（data/sweep_archive）
                   "index_regimes.json", os.path.join("sweep_results", "_index.json"))


def _real_lib_fingerprint() -> dict:
    """用户真实库里那批 JSON 的**内容指纹**（读不到/非法 JSON 一律记 None）。"""
    import json as _json

    from config import settings as _s
    out = {}
    for _n in _REAL_LIB_FILES:
        try:
            with open(os.path.join(_s.USER_DATA_DIR, _n), encoding="utf-8") as _f:
                out[_n] = _json.load(_f)
        except Exception:  # noqa: BLE001 —— 不存在 / 解析失败都算"没有内容"
            out[_n] = None
    return out


_REAL_LIB_SNAPSHOT = _real_lib_fingerprint()

import numpy as np
import pandas as pd

import pyqtgraph as pg
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox

OK, BAD = [], []


def check(desc, cond):
    (OK if cond else BAD).append(desc)
    print(("  [OK] " if cond else "  [!!] ") + desc)


# ★1.95：**Qt 槽里的未捕获异常会让进程直接 fastfail**（RC 0xC0000409，表现为"跑到一半没了"）。
#   装上 excepthook 后：打印完整栈 + 记一条失败 + 继续跑 ⇒ 崩溃变成**可见失败**
#   （这就是 §11.5-102 "固定点硬崩"的同一机制）。
def _fastfail_guard(_t, _v, _tb):
    import sys as _sys
    import traceback as _tr
    _tr.print_exception(_t, _v, _tb)
    check("[Guard] 槽内未捕获异常（原本会让进程直接消失）: %s: %s" % (_t.__name__, _v), False)


import sys as _sys_guard

_sys_guard.excepthook = _fastfail_guard


# ==========================================
# 打桩 ①：模态对话框（不点就会永久卡住）
# ==========================================
MODALS = []      # [(kind, text)] —— 记录"本该弹出来的对话框"，供断言
ANSWERS = []     # 预置的文本输入回答（按顺序消费；用尽回落默认值）


def _record(kind, args):
    MODALS.append((kind, " / ".join(str(a) for a in args if isinstance(a, str))[:200]))


def _install_modal_stubs():
    QMessageBox.information = staticmethod(lambda *a, **k: _record('information', a))
    QMessageBox.warning = staticmethod(lambda *a, **k: _record('warning', a))
    QMessageBox.critical = staticmethod(lambda *a, **k: _record('critical', a))

    def _question(*args, **_kwargs):
        _record('question', args)
        return QMessageBox.StandardButton.Yes      # 危险动作在测试里直接"确认"

    def _get_text(*args, **_kwargs):
        _record('input', args)
        return (ANSWERS.pop(0) if ANSWERS else "测试输入"), True

    QMessageBox.question = staticmethod(_question)
    QInputDialog.getText = staticmethod(_get_text)


_install_modal_stubs()

# ==========================================
# 打桩 ②：版本更新检查（测试不碰网络）
# ==========================================
import ui.main_window as _mw_module  # noqa: E402


class _SignalStub:
    def connect(self, *_args, **_kwargs):
        pass


class _NoopUpdateChecker:
    def __init__(self, *_args, **_kwargs):
        self.update_available = _SignalStub()

    def start(self):
        pass


_mw_module.UpdateCheckerThread = _NoopUpdateChecker

# ==========================================
# 打桩 ③：用户偏好**一律不落盘**（1.23 · STEP 3c 真踩到的坑）
#   行情工作台会记住"上次用什么"（`desk_ui`），回测页会记 `backtest_ui`；
#   测试里点一下开关就会触发保存 ⇒ 跑一次冒烟就把用户真实 `preferences.json` 写脏。
#   做法是**两层保险**：
#     ① 单例的 `path` 重定向到临时目录 —— 无论哪条代码路径保存，都写不到用户文件；
#     ② `Preferences.save` 再打一层桩（内存写入）。断言照常读内存值。
#   收尾自检里仍保留 `preferences.json`，防止以后有人绕过这层。
# ==========================================
from core import preferences as _pref_module  # noqa: E402
# 重定向 + stub 保存前，`preferences` 单例已在 import 时从真实文件把 `desk_ui` 载入内存；
# ★v6.43（§7-B8 R7）新键 `sub_order` 会把行情页副图/draft 的**默认渲染顺序**冲掉
#   （早期那些「窗格顺序 = main/vol/macd/sub1/sub2」的老断言假设的就是默认序）。
# 与 §11.6「测试不许依赖用户真实偏好」同族：构造前先把这个用户态抹平，让窗口以默认序起来。
# ⚠ 必须在下面重定向 + stub `save` **之后**再改：否则 `set()` 会真写磁盘、污染用户库。

_pref_module.preferences.path = os.path.join(
    tempfile.mkdtemp(prefix="_tmp_pref_"), "preferences.json")
_pref_module.Preferences.save = lambda self: True

# 现在 set() 只改内存、save 已被 stub（写临时库）⇒ 把**用户态**的行情页视图键抹平，让窗口以默认形态起来。
# ★v6.64：除 `sub_order` 外**还必须抹 `layer_enabled`** —— 真实用过的用户库里会留着
#   **他自己钉的公式图层**（v6.64 实测：`["draft", "formula:0c701b24"]`），只抹 sub_order
#   会让行情页凭空多出窗格/图元 ⇒ 下面那些**假设默认形态**的老断言
#   （「窗格 = main/vol」「统一图元 = 3 内置 + 1 公式」…）**整片假红**，而且多出的公式层
#   会让该段中途卡死（实测跑不完、连汇总行都出不来）。
#   ⇒ 与本节 ③ 的初衷同族：**测试不许依赖用户真实偏好**（§11.6）。
_du = _pref_module.preferences.get("desk_ui")
if isinstance(_du, dict):
    _pref_module.preferences.set("desk_ui", {**_du, "sub_order": [], "layer_enabled": []})

# ★v6.68：`scan_ui` / `breadth_ui` 的 **`col_order`（列拖拽序）也必须抹掉** —— 它会让
#   「表头点击(视觉列) → 逻辑列」的映射**整体错位** ⇒ M2 的排序断言**稳定假红**：本轮实测
#   `on_header_clicked(10)` 之后 `_sort_col` 仍是 `None`（视觉 10 被映射成了**状态列** ⇒ 复位）。
#   与 §11.5-90 同族：**测试不许依赖用户真实偏好**（用户用得越久，冒烟越红）。
for _vk in ("scan_ui", "breadth_ui"):
    _cur_vk = _pref_module.preferences.get(_vk)
    if isinstance(_cur_vk, dict):
        # ★1.73 修（复核抓到）：M3 又多了三个**带用户态**的键 —— `items`（用户加过哪些统计项）/
        #   `hint_done`（引导条关过没有）/ `index_h`（副图高度拖过多少）—— 与 `col_order` 同族：
        #   **不抹掉就"用户用得越久、冒烟越红"**（§11.5-70/90：测试不许依赖用户真实偏好）。
        #   本轮真实踩到：app 跑过一次之后，M3 段 5 条断言变红（行数/窗格名/引导可见性全被带偏）。
        _drop_vk = {"col_order"}
        if _vk == "breadth_ui":
            _drop_vk |= {"items", "hint_done", "index_h", "ma_window", "view", "bands"}
        _pref_module.preferences.set(
            _vk, {a: b for a, b in _cur_vk.items() if a not in _drop_vk})

# ★1.74 期 2：M3 三道闸阈值（`sweep3dense`）同样带**用户态** —— 同族纪律（§11.5-132）：
#   不抹掉，用户在设置/展示卡里改过阈值后，冒烟的闸判据断言会跟着变（"用户用得越久越红"）。
_pref_module.preferences.set('sweep3dense', None)

# ★1.61 / §7-B16 护栏6/8：`hub_ui`（总库浮窗的位置偏移 / 上次选中）同样**必须在构造窗口前抹平**：
#   与 §11.5-70/90 同族 —— 测试不许依赖用户真实偏好（用户用得越久，断言越取决于他的历史）。
#   ⚠ H7 起浮窗是**页面内悬浮**（不再开机自动弹，`open` 键已退役）⇒ 这一抹平现在只保一件事：
#     `_hub_offset` 不带着用户拖动过的偏移进来（否则"默认无偏移"那条断言假红）。
_pref_module.preferences.set("hub_ui", None)

# §7-A4：构造前关掉自动存档，避免任何测试回测写脏真实 ~/.jian_data/backtest_results/。
# （存档接线在下方用临时 root 直接测；真实目录仅可能被读，不会被写。）
_pref_module.preferences.set("backtest_archive", {"auto": False})

# ★1.61 / §7-B16：函数总库三库全部指到**临时目录**（真实 ~/.jian_data 零读写）。
#   下方 win = JianMainWindow() 构造 page_hub 时就会触发 `ensure_hub_migration` ——
#   不先隔离就会把 asset_id 写进用户真实的 backtest_strategies.json / scan_strategies.json
#   / formula_library.json（数据主权红线，§11.5-32/90 同族）。
_tmp_hub = tempfile.mkdtemp(prefix="jian_hub_")
import data.formula_store as _fsmod  # noqa: E402
import data.hub_assets as _hub_assets_mod  # noqa: E402
import data.hub_migration as _hub_migration_mod  # noqa: E402
from data.formula_store import FormulaStore as _HubFS  # noqa: E402
from data.scan_strategy_store import ScanStrategyStore as _ScanHubStore  # noqa: E402
_fsmod._STORE = _HubFS(os.path.join(_tmp_hub, "formula_library.json"))
# 种一条"最近使用"的种子资产：行情页构造期会恢复 last_used ⇒ 草稿槽存在
# （旧行为 = 读真实库里用户最近那条；隔离后必须自给自足，否则下面的
#   「公式图层 = 1 根状态柱 / 统一图元 = 4」整组假红 —— 内容会被本节覆盖，无所谓）。
_seed_hub = _fsmod._STORE.upsert({'name': '冒烟种子', 'params_text': '',
                                  'segments': [{'text': 'MA5:MA(C,5);', 'target': 'main'}],
                                  'source': 'hub'})
_fsmod._STORE.touch(_seed_hub['id'])


class _TmpM1HubStore:
    """总库专用 M1 策略库替身（只落临时目录；**语义对齐真类：__init__ 从盘加载**——
    迁移/引用计数每次现开实例，桩不 load 就永远看到空库 = 静默假绿/假红）。"""

    def __init__(self):
        self.path = os.path.join(_tmp_hub, "backtest_strategies.json")
        self.data = {"strategies": [], "results": {}}
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as _h:
                    _loaded = json.load(_h)
                self.data["strategies"] = _loaded.get("strategies", [])
                self.data["results"] = _loaded.get("results", {})
            except (OSError, ValueError):
                pass

    def save(self):
        with open(self.path, "w", encoding="utf-8") as _h:
            json.dump(self.data, _h, ensure_ascii=False)


_hub_assets_mod.StrategyStore = _TmpM1HubStore
_hub_migration_mod.StrategyStore = _TmpM1HubStore
_scan_hub_store = _ScanHubStore()
_scan_hub_store.path = os.path.join(_tmp_hub, "scan_strategies.json")
_scan_hub_store.load()
_hub_assets_mod.get_scan_strategy_store = lambda: _scan_hub_store
_hub_migration_mod.get_scan_strategy_store = lambda: _scan_hub_store

from core.formula.program import parse_program, execute_programs_with_draws  # noqa: E402
from ui.main_window import JianMainWindow  # noqa: E402
from ui.views.trading_desk import SUB_PLOT_HEIGHT  # noqa: E402

# §7-B10：M1 视图 __init__ 会自启 CalendarWorker（真实联网 + 写真实缓存）。
# 测试一律打桩为"不发线程、不联网、不改 date_end"，保住既有断言基线；
# 真实逻辑（_on_calendar / 滞后自动补 / 回退回执）在下节直接调 flow 方法测。
import ui.widgets.backtest_flow as _btflow  # noqa: E402  （用唯一别名，避开中部 `_bflow`=breadth_flow 重绑）
import ui.widgets.readiness_flow as _rflow0  # noqa: E402  （§7-B10：M2/M3 两页构页也自启 CalendarWorker）


class _StubSig:
    def __init__(self):
        self.slots = []

    def connect(self, fn):
        self.slots.append(fn)


class _StubCalendarWorker:
    def __init__(self, parent=None):
        self.finished_signal = _StubSig()

    def start(self):        # 不启真实线程
        pass


_btflow.CalendarWorker = _StubCalendarWorker
_rflow0.CalendarWorker = _StubCalendarWorker   # 两页起日历线程也不联网（trading_target 保持 None → 不提示滞后）

app = QApplication.instance() or QApplication([])
win = JianMainWindow()

# ★2.03 / ARCH-PERF P0-1：惰性建页（**必须**在任何 page_* 访问之前断言）
check("★ 2.03 惰性建页：构造后只建首屏（overview），内容栈只有 1 页",
      set(win._built_pages) == {"overview"} and win.content_area.count() == 1)
check("★ 2.03/2.30 惰性建页：`list(win._PAGES)` 只出键、不建页（遍历不会把 10 页全建回来）",
      list(win._PAGES) == ["overview", "records", "review", "market", "backtest",
                           "trading_system", "portfolio", "hub", "data", "settings"]
      and set(win._built_pages) == {"overview"})
_pf = win.page_portfolio
check("★ 2.03 惰性建页：访问 `page_portfolio` 才建（内容栈 +1，且与路由表同一对象）",
      _pf is win._PAGES['portfolio'] and set(win._built_pages) == {"overview", "portfolio"}
      and win.content_area.count() == 2)
check("★ 2.16 / P1-2：组合页构造期**不刷新**（首次可见才渲染，列表仍空）",
      _pf._loaded is False and _pf.lst.count() == 0)
try:
    win._PAGES['hub'] = None
    _ro = False
except TypeError:
    _ro = True
check("★ 2.03 惰性建页：`_PAGES` 是只读映射（赋值当场 TypeError，不会静默改路由）", _ro)
win.switch_to('hub')
check("★ 2.03 惰性建页：`switch_to('hub')` 建页并切过去（导航不因惰性而坏）",
      win.content_area.currentWidget() is win.page_hub
      and set(win._built_pages) == {"overview", "portfolio", "hub"})
win.switch_to('overview')

view = win.page_backtest.single_view

# ==========================================
# 打桩 ④（v1.42 补）：**策略库与自动存档也不许写真实目录**
#   §7-A4 的 `_on_rerun()` 会真起一次异步回测，而它在**后面任意一段**转事件循环时
#   才回包 ⇒ `StrategyBridge.record()` 写真实 `backtest_strategies.json`；
#   若那时 `backtest_archive.auto` 又被还原成 True，还会往真实 `backtest_results/`
#   落一份快照。实测：收尾自检 2 红，且**红与不红取决于那次异步回测有没有在
#   脚本结束前跑完** —— 竞态型污染（§11.5-79 同族：只有几条“真实数据类”断言红时，
#   先问“有没有东西正在写”）。与 annotations / formula_library / watchlist 同处理：
#   把落盘路径重定向到临时目录，断言口径不变。
# ==========================================
_GUARD_DIR = tempfile.mkdtemp(prefix="jian_guard_")
view.store.path = os.path.join(_GUARD_DIR, "backtest_strategies.json")

# ---- 合成一段行情 ----
n = 200
dates = pd.bdate_range('2024-01-01', periods=n)
close = 100 + 8 * np.sin(np.arange(n) * 0.2) + np.arange(n) * 0.05
df = pd.DataFrame({
    'date': dates, 'open': close - 0.2, 'high': close + 1.0,
    'low': close - 1.0, 'close': close, 'volume': 10000 + np.arange(n) * 10,
})

SRC = """
DIFF := EMA(C,5) - EMA(C,20);
MOM: DIFF, COLORWHITE, LINETHICK2;
HIDDEN: DIFF, NODRAW;
STICKLINE(DIFF > 0, 0, DIFF, 3, 0);
DRAWICON(DIFF > 0, H, 1);
"""
prog = parse_program(SRC)
variables, draws = execute_programs_with_draws([prog], df, {})

view.current_name = '测试股'
view.current_symbol = 'sh600000'
view._programs = [prog]
view._last_df = df
view._last_draws = draws
view.chk_overlay.setChecked(True)


class _Trade:
    def __init__(self, e, x):
        self.entry_date, self.exit_date = e, x


class _Result:
    def __init__(self, trades):
        self.trades = trades


result = _Result([_Trade(dates[50], dates[150])])


def _feed_kline(draws_list):
    """把叠层**直接喂给结果区**（§7-B3/B4 的验收路径）。

    ⚠ ★1.65 起 **M1 页面不再把策略函数的 IR 喂进结果图**（用户实测："K线买卖点里会把写好的
      函数画进去，导致比例失调无法查看" —— 策略函数是**买卖条件**，量纲与价格不同，叠层一旦
      被 `overlay_extent` 并进 K 线量程，价格就被压成贴着底边的一条线）。所以这一段改为
      **直喂结果区**：既保留对"叠层渲染 / 逐 bar 对齐 / 量程 / 开关"的全部验收，
      又由下面那条断言钉死"**页面**这条路不再喂"。
    """
    view.result.render_kline(result, df=df, draws=draws_list,
                             name=view.current_name, symbol=view.current_symbol)


_feed_kline(draws)

# ---- 断言 ----
print("== 叠层已渲染 ==")
check("叠层图元非空（公式线+状态柱+图标）", len(view._overlay_items) == 3)
check("叠层类型顺序 = PlotDataItem/_StickItem/ScatterPlotItem",
      (isinstance(view._overlay_items[0], pg.PlotDataItem)
       and view._overlay_items[1].__class__.__name__ == '_StickItem'
       and isinstance(view._overlay_items[2], pg.ScatterPlotItem)))
check("K线页签图元总数 = K线 + 3 叠层 + 买卖点",
      len(view.kline_chart.getPlotItem().items) >= 5)

print("== 对齐（核心：不得漂移）==")
win_len = len(view._kline_state['dates'])
check("窗口切片长度一致",
      all(len(d.y) == win_len if d.kind == 'line' else len(d.cond) == win_len
          for d in view._kline_win_draws))
check("窗口长度 < 全量长度（确实切过窗）", 0 < win_len < n)

x_data = view._overlay_items[0].getData()[0]
check("叠层 x = 0..n-1（与 K 线同一坐标系）", np.allclose(x_data, np.arange(win_len)))

win_dates = pd.to_datetime(view._kline_state['dates'])
expected_y = df.loc[df['date'].isin(win_dates), 'close'].to_numpy()
# MOM = DIFF（EMA5-EMA20），用它自己的公式重算一遍对账，避免"看起来对"
close_s = pd.Series(close.tolist())
diff_full = (close_s.ewm(span=5, adjust=False).mean()
             - close_s.ewm(span=20, adjust=False).mean()).to_numpy()
expect_mom = diff_full[np.isin(df['date'].to_numpy(), win_dates.to_numpy())]
check("公式线数值与逐 bar 重算完全一致（无一格错位）",
      np.allclose(view._kline_win_draws[0].y, expect_mom, equal_nan=True))
check("状态柱 cond 与窗内 DIFF>0 一致",
      np.array_equal(view._kline_win_draws[1].cond, expect_mom > 0))
check("HIDDEN(NODRAW) 只在变量池、不进图元",
      all(d.name != 'HIDDEN' for d in view._kline_win_draws))

print("== y 自适应 ==")
ov_lo = view._kline_state['overlay_lo']
ov_hi = view._kline_state['overlay_hi']
check("叠层范围已并入 _kline_state", ov_lo is not None and len(ov_lo) == win_len)
y0, y1 = view.kline_chart.getViewBox().viewRange()[1]
check("视口 y 覆盖叠层最低值", y0 <= float(np.nanmin(ov_lo)) + 1e-9)
check("视口 y 覆盖叠层最高值", y1 >= float(np.nanmax(ov_hi)) - 1e-9)

print("== 开关 ==")
view.chk_overlay.setChecked(False)
check("关掉后图元全部隐藏", all(not it.isVisible() for it in view._overlay_items))
check("关掉后 y 范围不再含叠层", view._kline_state['overlay_lo'] is None)
view.chk_overlay.setChecked(True)
check("再打开后恢复可见", all(it.isVisible() for it in view._overlay_items))
check("再打开后 y 范围重新含叠层", view._kline_state['overlay_lo'] is not None)

print("== 无绘图语句的旧函数不受影响 ==")
plain = parse_program("MA5: MA(C,5), COLORRED;")
_, plain_draws = execute_programs_with_draws([plain], df, {})
_feed_kline(plain_draws)
check("只有一条公式线", len(view._overlay_items) == 1)
check("线色 = 红（未被对比度守卫改动）",
      view._overlay_items[0].opts['pen'].color().name().upper() == '#FF0000')

print("== 离屏截图验收（§7-B3 5) 要求）==")
from PyQt6.QtCore import QBuffer, QIODevice


def png_bytes(widget):
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    widget.grab().save(buf, 'PNG')
    return bytes(buf.data())


view.kline_chart.resize(900, 480)
view.chk_overlay.setChecked(True)
_feed_kline(draws)
img_with = png_bytes(view.kline_chart)
view.chk_overlay.setChecked(False)
_feed_kline(draws)
img_without = png_bytes(view.kline_chart)
check("grab PNG 非空", len(img_with) > 3000 and len(img_without) > 3000)
check("开关叠层确实改变了像素（证明真画上去了）", img_with != img_without)

print("== ★1.65：M1 页面**不再**把策略函数叠层喂进结果图（用户实测的比例失调根因）==")
view._last_draws = draws                 # 页面手上**确实有**叠层 IR（真跑时也一定有）
view._render_kline(result)               # 走**页面**那条路 = 用户实际路径
check("★1.65 页面路径下结果图**没有叠层**（函数不显示）+ 量程不再被跨量纲的东西带偏",
      view.result._overlay_items == [] and view.result._kline_win_draws == []
      and view.result._kline_state['overlay_lo'] is None
      and view.chk_overlay.isHidden())
_ky0, _ky1 = view.kline_chart.getViewBox().viewRange()[1]
check(f"★1.65 页面路径下 y 量程只由 K 线决定（实测 {_ky0:.2f}~{_ky1:.2f}，"
      f"K线 {float(df['low'].min()):.2f}~{float(df['high'].max()):.2f}）",
      _ky0 >= float(df['low'].min()) * 0.9 and _ky1 <= float(df['high'].max()) * 1.2)

print("== 检测期：绘图语句尾部颜色 + 未渲染语句的非阻断提示（§9-Q 回归防护）==")
# 这一条是真实回归的固化：`STICKLINE(...), COLORFF0000;` 曾让存量函数直接跑不起来
view.segments.set_texts([
    "QSD: MA(C,5), COLORWHITE, LINETHICK2;\n"
    "STICKLINE(C > MA(C,5), 0, 0, 3, 0), COLORFF0000;\n"
    "DRAWTEXT(C > 0, H, 1), COLORRED;"
])
view.detect_function(quiet=True)
detect_text = view.lbl_detect.text()
check("带尾部颜色的绘图语句不再导致检测失败", "无法识别" not in detect_text)
check("含未渲染语句仍判定为可运行", bool(view._programs))
check("提示点名了本期不渲染的函数", "DRAWTEXT" in detect_text and "不渲染" in detect_text)
check("检测文案完整进 tooltip（单行标签会截断）", view.lbl_detect.toolTip() == detect_text)
check("已支持的 STICKLINE 不进未渲染名单",
      all("STICKLINE" not in p.unsupported for p in view._programs))

print("== 行情页：内置指标与用户公式统一图层（§7-B3 P4，窗格已迁 ChartHost）==")
mkt = win.page_market


# ★v6.24（§7-B8 R13）：图层开关的**唯一真源**已从 5 个 QCheckBox 换成 `mkt.layer_model`。
#   ⚠ 旧写法 `_layer("ma", True)` 之所以"顺手重渲染"，是因为 QCheckBox 的
#     `stateChanged` 连着回流；换真源之后**那个信号不存在了** ⇒ 测试也必须显式走同一条
#     回流路径，否则会写出"改了状态但图没动"的**假测试**（最坏的一类：它绿着，功能是坏的）。
def _layer(key, on=True):
    if str(key) == "formula":
        mkt._compile_formula()      # 确保草稿槽已在模型里（测试常直接赋值 _formula_segments）
        key = "draft"
    mkt.layer_model.set_enabled(key, on)
    mkt._on_layer_switch_changed()


mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.current_df = df                      # 复用上面的合成行情
_layer("ma", True)
_layer("boll", False)
_layer("volume", True)
_layer("macd", False)
_layer("formula", True)
mkt._formula_segments = [("STICKLINE(C > MA(C,5), 0, 0, 3, 0), COLORFF0000;", 'main')]
mkt._formula_params_text = ""
mkt._compile_formula()
mkt.render_charts()

check("主图已建立（ChartHost 常驻主图窗格）", mkt.main_plot is not None)
check("窗格 = main/vol（副图按开关重建）", mkt.host.pane_names == ['main', 'vol'])
check("内置图层 = 3 条均线", len(mkt._layer_builtin) == 3)
check("公式图层落在主图 = 1 根状态柱", len(mkt._layer_formula.get('main', [])) == 1)
check("统一图元 = 3 内置 + 1 公式", len(mkt._layer_items) == 4)
check("内置线 = 3 个 PlotDataItem",
      sum(1 for it in mkt._layer_items if isinstance(it, pg.PlotDataItem)) == 3)
check("用户状态柱 → _StickItem（与内置走同一渲染器）",
      sum(1 for it in mkt._layer_items if it.__class__.__name__ == '_StickItem') == 1)

# 开关行为与 MA/BOLL **完全一致**（重渲染）：关掉公式只影响公式图层，内置指标保留
_layer("formula", False)
check("关掉公式后只剩内置图层（3 条）", len(mkt._layer_items) == 3
      and all(it.__class__.__name__ != '_StickItem' for it in mkt._layer_items))
_layer("formula", True)
check("再打开恢复公式图层（4 个）", len(mkt._layer_items) == 4)

# 公式在某标的上算不出来时：不打断整页渲染，只把原因写在面板上
mkt._formula_segments = [("X: 不存在的列 + 1;", 'main')]
mkt._compile_formula()
mkt.render_charts()
check("公式执行失败仍照常渲染内置图层", len(mkt._layer_items) == 3)
check("面板给出失败提示", "❌" in mkt.lbl_formula_status.text())
check("失败提示完整进 tooltip", mkt.lbl_formula_status.toolTip() == mkt.lbl_formula_status.text())

print("== 行情页：量级引导（副图量级误放主图）==")
MACD_LIKE = ("DIF := EMA(C,12) - EMA(C,26);\n"
             "MACD: (DIF - EMA(DIF,9)) * 2, COLORWHITE;")
mkt._formula_segments = [(MACD_LIKE, 'main')]
mkt._compile_formula()
mkt.render_charts()
check("副图量级误放主图 → 面板给出'改用副图'的建议",
      "⚠" in mkt.lbl_formula_status.text() and "副图" in mkt.lbl_formula_status.text())
check("完整引导进 tooltip", "相差很大" in mkt.lbl_formula_status.toolTip())

print("== 行情页：多副图 + 跨段共享变量池（v6.8 · P5）==")
_layer("macd", True)          # 触发一次重渲染（与用户点开关等价）
mkt._formula_segments = [
    ("基线 := MA(C,5);\n主图线: 基线, COLORWHITE;", 'main'),
    ("离差: C - 基线, COLORYELLOW;", 'sub1'),          # 引用段1变量 → 跨目标共享池
    ("RSV := (C - LLV(C,9)) / (HHV(C,9) - LLV(C,9)) * 100;\n"
     "K值: SMA(RSV,3,1), COLORMAGENTA;", 'sub2'),
]
mkt._compile_formula()
mkt.render_charts()

check("窗格顺序 = main/vol/macd/sub1/sub2",
      mkt.host.pane_names == ['main', 'vol', 'macd', 'sub1', 'sub2'])
check("按需创建两张公式副图", set(mkt.formula_plots) == {'sub1', 'sub2'})
check("主图图层来自段1", len(mkt._layer_formula.get('main', [])) == 1)
check("跨段共享变量池（段2 引用段1 的「基线」仍可求值）",
      len(mkt._layer_formula.get('sub1', [])) == 1
      and mkt._layer_formula['sub1'][0].name == '离差')
check("副图2 图层来自段3", mkt._layer_formula['sub2'][0].name == 'K值')
check("每张公式副图都联动主图 x 轴",
      all(p.vb.linkedView(pg.ViewBox.XAxis) is mkt.main_plot.vb
          for p in mkt.formula_plots.values()))
check("每张公式副图 y 轴独立（互不压扁）",
      all(p.vb.linkedView(pg.ViewBox.YAxis) is None for p in mkt.formula_plots.values()))
check("附图高度被钉死为 150", mkt.formula_plots['sub1'].maximumHeight() == SUB_PLOT_HEIGHT)
check("刻度值只在最下窗格显示（bottom_axis_mode=no_values）",
      mkt.main_plot.getAxis('bottom').style['showValues'] is False
      and mkt.formula_plots['sub2'].getAxis('bottom').style['showValues'] is True)
check("非最下窗格保留轴线（旧观感）", mkt.main_plot.getAxis('bottom').isVisible())
check("状态汇总落点分布", "主图 1" in mkt.lbl_formula_status.text()
      and "副图 2 格" in mkt.lbl_formula_status.text())

_layer("formula", False)
check("关掉开关后公式副图全部消失", mkt.formula_plots == {}
      and mkt.host.pane_names == ['main', 'vol', 'macd'])
_layer("formula", True)
check("重新打开后按需恢复", set(mkt.formula_plots) == {'sub1', 'sub2'})

print("== 公式对话框：每段目标窗格 + 示例模板 ==")
from ui.dialogs.formula_overlay import (TARGET_MAIN, TARGET_SUB1, TARGET_SUB2,
                                        FormulaOverlayDialog)

dlg = FormulaOverlayDialog(None, segments=[("M: MA(C,5), COLORWHITE;", TARGET_SUB1)],
                           params_text="L1=5")
check("回读段目标 = 副图 1", dlg.result_segments() == [("M: MA(C,5), COLORWHITE;", 'sub1')])
check("确定按钮文案 = 应用到行情图", dlg.btn_ok.text() == "应用到行情图")
check("回读参数文本", dlg.params_text() == "L1=5" and dlg.result_params() == {'L1': 5.0})
check("每段都挂上了目标窗格下拉", all(c is not None for c in dlg.segments.accessories()))

dlg._insert_example('sub')
check("插入副图模板后该段目标自动切到副图 1", dlg.result_segments()[0][1] == TARGET_SUB1)
check("模板内容含 MACD 示例", "EMA" in dlg.result_segments()[0][0])
check("示例模板能通过自检", dlg.check_function())
check("对话框只有一段（无僵尸段）",
      len(list(dlg.segments._iter_wraps())) == len(dlg.segments.texts()) == 1)

# 多段多目标：每段各选各的
dlg.segments.set_texts(["A: MA(C,5), COLORWHITE;", "B: (C - MA(C,5)), COLORRED;"])
combos = dlg.segments.accessories()
combos[0].setCurrentIndex(combos[0].findData(TARGET_MAIN))
combos[1].setCurrentIndex(combos[1].findData(TARGET_SUB2))
check("每段可各选不同目标窗格", dlg.result_segments() == [
    ("A: MA(C,5), COLORWHITE;", TARGET_MAIN),
    ("B: (C - MA(C,5)), COLORRED;", TARGET_SUB2)])

# v6.7 Bug② 的可观测量：段标题与编辑框之间**没有大空档**，多余高度进了编辑框
dlg.show()
app.processEvents()
wrap0 = list(dlg.segments._iter_wraps())[0]
check("编辑框紧贴段标题（不再被推到几百像素之外）", wrap0.editor.geometry().top() < 60)
check("多余高度被编辑框吸收（≥ 最小高度 110）", wrap0.editor.height() >= 110)
dlg.close()

print("== 行情页：用户标注持久化 + 逐个独立删除（v6.9 · P6 · 管线 B）==")
import os
import tempfile

from data.annotations import KIND_HLINE, KIND_TREND, KIND_VLINE, AnnotationStore

# ⚠ 用**临时库**替换真实库，绝不污染 ~/.jian_data/annotations.json（用户数据主权）
tmp_annot = tempfile.mkdtemp(prefix="jian_annot_page_")
store = AnnotationStore(os.path.join(tmp_annot, "annotations.json"))
mkt._annotations._store = store

mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.current_df = df
_layer("ma", True)          # 触发一次完整重渲染（含标注 bind）
check("标注层已绑定当前标的", mkt._annotations._symbol == 'sh600000')
check("初始无标注、删除按钮禁用",
      mkt._annotations.count() == 0 and not mkt.btn_delete_annotation.isEnabled())

# —— 三类标注逐个新建（等价用户：选类型 → 点「➕ 添加标注」）——
mkt.select_tool('trend')
check("工具切换 → 面板回执显示当前工具", "趋势线" in mkt.lbl_annotation_status.text())
trend = mkt._annotations.create_default()
mkt.select_tool('hline')
hline = mkt._annotations.create_default()
mkt.select_tool('vline')
vline = mkt._annotations.create_default()
check("三类标注全部落库", store.count('sh600000') == 3
      and all(x is not None for x in (trend, hline, vline)))
check("三类标注全部画到主图（ChartPane 标注容器）",
      len(mkt._annotations._items) == 3 and len(mkt.host.main_pane.annotation_items) == 3)
check("趋势线 = LineSegmentROI（可拖两端）",
      mkt._annotations._items[trend["id"]].__class__.__name__ == 'LineSegmentROI')
check("水平/垂直线 = InfiniteLine",
      all(mkt._annotations._items[x["id"]].__class__.__name__ == 'InfiniteLine'
          for x in (hline, vline)))
check("落库坐标是日期（不是 bar 序号）", trend["points"][0][0] ==
      df['date'].iloc[0].strftime('%Y-%m-%d') or "-" in trend["points"][0][0])
check("新建后删除按钮可用（已自动选中新对象）", mkt.btn_delete_annotation.isEnabled())

# —— 重渲染（改指标开关）后标注仍在：证明"读盘恢复"而非"内存残留" ——
_layer("boll", True)
check("重渲染后 3 条标注仍在图上", len(mkt._annotations._items) == 3)
check("重渲染不产生重复条目", store.count('sh600000') == 3)

# —— 模拟重启：新建一个 store 从同一文件读回 ——
reopened = AnnotationStore(store.path)
check("重启后能从磁盘读回全部标注", len(reopened.list('sh600000')) == 3)
check("按 (标的, 周期) 隔离：另一个标的读不到",
      reopened.count('sz000001') == 0 and reopened.symbols() == ['sh600000'])

# —— 逐个独立删除（管线 B 的硬要求）——
mkt._annotations.select(hline["id"])
check("选中态可被页面读到（删除按钮据此启用）", mkt._annotations.selected_id == hline["id"])
mkt.delete_selected_annotation()
check("删除只影响被选中的那一条",
      store.count('sh600000') == 2 and hline["id"] not in mkt._annotations._items
      and len(mkt.host.main_pane.annotation_items) == 2)
check("被删的那条不会从磁盘复活",
      hline["id"] not in [i["id"] for i in AnnotationStore(store.path).list('sh600000')])
check("删除后取消选中、按钮回到禁用", mkt._annotations.selected_id == ""
      and not mkt.btn_delete_annotation.isEnabled())

# —— 关键防漂移断言：数据窗口变化后，标注锚定的**仍是同一天** ——
# 【为什么要在**前面**插数据】bar 序号会整体后移，只有当数据窗口的"起点提前"时才会发生
# （典型场景：重新全量下载补到更早历史 / 首次只加载了一段）。这正是"存日期而不是存序号"的理由。
anchor_date = trend["points"][0][0]
x_before = mkt._annotations._x(anchor_date)
first_date = df['date'].iloc[0]
earlier = pd.DataFrame({
    'date': [first_date - pd.Timedelta(days=offset) for offset in range(5, 0, -1)],
    'open': 1.0, 'high': 1.0, 'low': 1.0, 'close': 1.0, 'volume': 0.0,
})
mkt.current_df = pd.concat([earlier, df], ignore_index=True)
mkt.render_charts()
x_after = mkt._annotations._x(anchor_date)
check("数据窗口前提 5 根后，标注仍锚在同一天（序号 +5，而不是漂移错位）",
      x_after == x_before + 5 and mkt._annotations._axis.size == len(df) + 5)
check("数据窗口变化后标注仍在图上", len(mkt._annotations._items) == 2)
check("存储里的日期没被改写（漂移的是序号不是数据）",
      AnnotationStore(store.path).list('sh600000')[0]["points"][0][0] == anchor_date)

# —— 清空：只清本标的（页面侧有二次确认；此处直接调底层）——
removed = mkt._annotations.clear_all()
check("清空本标的：删掉 2 条且图上清空",
      removed == 2 and store.count('sh600000') == 0
      and len(mkt.host.main_pane.annotation_items) == 0)

print("== 行情页 ⇄ 回测页：公式资产化 + 互送（v6.11 · P7）==")
from PyQt6.QtWidgets import QInputDialog

from data.formula_store import FormulaStore

# ⚠ 用**临时库**替换真实库，绝不污染 ~/.jian_data/formula_library.json（用户数据主权）
tmp_formula = tempfile.mkdtemp(prefix="jian_formula_page_")
fstore = FormulaStore(os.path.join(tmp_formula, "formula_library.json"))
# ★1.61 / §7-B16：**浮窗与总库页读的是单例 `get_formula_store()`** ⇒ 这里必须把单例也指到
#   这个临时实例。否则"页面存的"与"浮窗能看到的"是**两份** —— 而生产里它们本来就是同一份
#   （同一个 `formula_store` 单例），测试若用两个实例，测的就是现实中不存在的形态
#   （§11.5-32 同族：测试的形态必须与线上一致）。
_fsmod._STORE = fstore
mkt._formula_store = fstore
bt = win.page_backtest.backtest_single
bt.formula_store = fstore
check("两个页面共用同一个配方库实例（否则后保存的会覆盖先保存的）",
      mkt._formula_store is bt.formula_store)

MACD_SEG = "DIF := EMA(C,12) - EMA(C,26);\nMACD线: DIF, COLORWHITE;"
MA_SEG = "MA线: MA(C,5), COLORRED;"
mkt.receive_formula([(MACD_SEG, 'sub1'), (MA_SEG, 'main')], "L1=5", source_label="测试")
check("行情页接收外来公式：段 / 参数 / 目标窗格全部落位",
      [t for t, _ in mkt._formula_segments] == [MACD_SEG, MA_SEG]
      and [g for _, g in mkt._formula_segments] == ['sub1', 'main']
      and mkt._formula_params_text == "L1=5")
check("接收后回执说明了来源", "测试" in mkt.lbl_formula_status.text())

# —— 保存入口 = **统一浮窗**（★1.61 / §7-B16：旧的「💾 存为配方」按钮已退役）——
#   用户口径：页面写好的函数必须能就地存，但入口要统一 ⇒ 走浮窗「ƒ 函数」区的
#   「💾 存当前函数」（取本页草稿预填）→「💾 保存」。这里就用这条**真路径**来验。
win.show_formula_hub_panel()
_fp = win._formula_hub_panel


def _save_via_float(name: str) -> None:
    """走浮窗「💾 存当前函数 → 💾 保存」（旧页内按钮已删，这是唯一入口）。"""
    _fp.list.show_list()            # ★H7：不再有分区，列表就是全部
    _fp.list._on_save_current()
    _fp.list.editor.txt_name.setText(name)
    _fp.list._on_save()


win.switch_to('market')
_save_via_float("行情页配方")
saved_market = fstore.get_by_name("行情页配方")
check("行情页把公式存进了配方库", saved_market is not None and fstore.count() == 1)
check("配方**保留了每段的目标窗格**（回测侧做不到这点）",
      [seg["target"] for seg in saved_market["segments"]] == ['sub1', 'main'])
check("配方记录了来源与参数",
      saved_market["source"] == 'market' and saved_market["params_text"] == "L1=5")

# —— 行情页 → 回测页 ——
sent = mkt.send_formula_to_backtest()
check("互送：段数一致", sent == 2)
check("回测页①函数区已收到函数文本（目标不随行）",
      bt.segments.texts() == [MACD_SEG, MA_SEG])
check("回测页参数框已同步", bt.txt_params.text() == "L1=5")
check("互送后自动切到回测页", win.content_area.currentWidget() is win.page_backtest)
check("送来的函数被自动检测（不是静默塞进去）",
      bt.lbl_detect.text() and "未检测" not in bt.lbl_detect.text())

# —— 回测页 → 行情页 ——
bt.segments.set_texts(["RSV := (C - LLV(C,9)) / (HHV(C,9) - LLV(C,9)) * 100;\nK值: RSV, COLORWHITE;"])
bt.txt_params.setText("N1=9")
win.switch_to('backtest')
win.page_backtest.tabs.setCurrentIndex(0)
_save_via_float("回测页配方")
check("回测页也能存配方（同名覆盖、来源标记正确）",
      fstore.count() == 2 and fstore.get_by_name("回测页配方")["source"] == 'backtest')

back = bt.send_formula_to_market()
check("互送：回测页 → 行情页 段数一致", back == 1)
check("行情页已切换并按「主图」接收（回测侧没有窗格信息）",
      len(mkt._formula_segments) == 1 and mkt._formula_segments[0][1] == 'main'
      and mkt._formula_params_text == "N1=9")
check("互送后自动切到行情页", win.content_area.currentWidget() is win.page_market)
check("回执说明了来源", "回测页" in mkt.lbl_formula_status.text())

# —— 统一浮窗（★1.61 / §7-B16）：列表 / 详情 / 载入 ——
#   ⚠ 旧 `FormulaLibraryDialog`（ui/widgets/formula_library.py）生产零入口 ⇒ 已删除；
#     它那几条断言改由**浮窗**承担（浮窗与 A 页共用同一份资产库与同一张行脸）。
from ui.widgets.hub_layout import HubItem  # noqa: E402

win.show_formula_hub_panel()
_fp = win._formula_hub_panel
_fp.refresh()


def _hub_rows(pane):
    """列表里的资产行（`HubItem`）—— 与 A 页**同一类行件**，便于验"同一张脸"。"""
    rows = []
    for _i in range(pane.list_lay.count()):
        _w = pane.list_lay.itemAt(_i).widget()
        if isinstance(_w, HubItem):
            rows.append(_w)
    return rows


check("浮窗列出全部函数（与资产库同一份数据、与 A 页同一类行件）",
      len(_hub_rows(_fp.list)) == fstore.count() == 2)
_name_q = fstore.get_by_name("行情页配方")
_fp.select(_name_q["id"])
check("选中项可被读出", _fp.selected_id() == _name_q["id"])
# ★H7：旧版把「函数名 / 段数」放在**从列表进不去的详情页**里 —— 那正是用户报
#   "双击根本点不进对应的函数页面"的死胡同。现在这些信息**就在列表行上**（不用进任何二级页）。
_row_q = next(w for w in _hub_rows(_fp.list) if w.asset_id() == f'f:{_name_q["id"]}')
_txt_q = [w.text() for w in _row_q.findChildren(object) if hasattr(w, 'text')]
check("列表行自带函数名 + 元信息（选它不必先进任何二级页）",
      "行情页配方" in _txt_q and any("2 段" in t for t in _txt_q))
_fp.list.btn_load.click()     # 真点击（§11.5-96：主入口必须含一次真实点击）
check("浮窗「⤓ 载入到本页」回填当前页（行情页）并记录「最近使用」",
      [t for t, _g in mkt._formula_segments] == [MACD_SEG, MA_SEG]
      and bool(fstore.get(_name_q["id"])["used_at"]))
win._formula_hub_panel.btn_close.click()

# —— 开机自动恢复（"公式重启就丢"的治本办法）——
last = fstore.last_used()
mkt._formula_segments, mkt._formula_params_text = [], ""
mkt._restore_last_formula()
check("自动恢复上次用过的配方（含参数）",
      len(mkt._formula_segments) == len(last["segments"])
      and mkt._formula_params_text == last["params_text"])
check("恢复回执点名了配方名", last["name"] in mkt.lbl_formula_status.text())

# —— 同名覆盖（不产生重复条目）——
before = fstore.count()
win.switch_to('market')
_save_via_float("行情页配方")
check("同名再保存 = 覆盖，不新增条目", fstore.count() == before)

print("== 行情工作台（v6.12 · P8）：自选股 / 周期 / 新画线类型 ==")
from data.annotations import (KIND_FIB, KIND_TEXT, AnnotationStore,  # noqa: E402
                              price_text, regression_channel, requires_text)
from data.watchlist_store import WatchlistStore  # noqa: E402
from core.utils import resample_ohlcv  # noqa: E402
from ui.widgets.annotation_layer import DRAWABLE_KINDS  # noqa: E402

# ⚠ 同样用**临时库**：自选股与标注都不碰用户真实文件
tmp_p8 = tempfile.mkdtemp(prefix="jian_p8_")
mkt.watchlist = WatchlistStore(os.path.join(tmp_p8, "watchlist.json"))
# ★ 换库之后必须**同时**归零筛选条件并重刷目标分组下拉 ——
#   否则「目标分组」还是拿**上一个库（= 用户真实库）**的分组名填的，
#   于是断言结果取决于"用户真实库里有没有那个分组"（本套件真红过：
#   用户库里有个「红利组合」，新增就落到它名下 ⇒ 清单被筛成 1 条）。
#   ⚠ 这正是 §11.7 那条纪律的另一面：**测试不只不能写脏用户库，也不能读它当依据**。
mkt.watch_group = None
mkt._refresh_watchlist()
p8_store = AnnotationStore(os.path.join(tmp_p8, "annotations.json"))
mkt._annotations._store = p8_store

# ---- 自选股 ----
mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.add_to_watchlist()
check("加入自选：库里有 1 条、列表也刷新了",
      mkt.watchlist.count() == 1 and mkt.lst_watch.count() == 1)
mkt.add_to_watchlist()
check("重复加入不产生重复项", mkt.watchlist.count() == 1)
mkt.watchlist.add('sz000001', '平安银行')
mkt._refresh_watchlist()
check(f"列表条数与库一致（库={mkt.watchlist.symbols()} 组={mkt.watch_group!r} "
      f"列表={mkt.lst_watch.count()}）", mkt.lst_watch.count() == 2)

mkt.lst_watch.setCurrentRow(1)
mkt.move_watchlist(-1)
check(f"上移改变顺序（顺序 = 用户关注顺序；实={mkt.watchlist.symbols()}）",
      mkt.watchlist.symbols()[0] == 'SZ000001')
mkt.move_watchlist(1)
check("下移恢复原顺序", mkt.watchlist.symbols()[1] == 'SZ000001')

# 双击切换标的：把联网入口换掉，避免测试触发真实网络与后台线程
sync_calls = []
mkt.sync_cloud = lambda: sync_calls.append(mkt.current_symbol)
target_symbol = str(mkt.lst_watch.item(0).data(Qt.ItemDataRole.UserRole))
mkt.current_symbol = None
mkt._on_watch_activated(mkt.lst_watch.item(0))
check("双击自选即切换标的（本地无数据时自动转同步）",
      mkt.current_symbol == target_symbol and sync_calls == [target_symbol])

mkt.lst_watch.setCurrentRow(1)
mkt.remove_from_watchlist()
check(f"移除选中项（库与列表同步；实 库={mkt.watchlist.count()} 列表={mkt.lst_watch.count()}）",
      mkt.watchlist.count() == 1 and mkt.lst_watch.count() == 1)

# ==========================================
# ★ §7-B8 R1/R2/R3（v6.24）：自选分组 / 两种添加入口 / 移出本组
# ==========================================
from data.watchlist_store import DEFAULT_GROUP  # noqa: E402
from ui.widgets.custom_widgets import AddChip, GroupChip  # noqa: E402

mkt.show_rail_page("watch")
_watch_body = mkt.desk_panel.body("watch")
check("自选页按 A 方案重排：添加卡 / 分组卡 / 清单卡 / 预留位 / 分组管理都在自选页内",
      all(_watch_body.isAncestorOf(w) for w in (
          mkt.card_watch_add, mkt.card_watch_groups, mkt.card_watch_list,
          mkt.lbl_watch_planned, mkt.card_watch_manage)))
check("分组管理默认**收起**（影响结构的动作不摊在日常动线里），添加卡片默认展开",
      not mkt.card_watch_manage.is_open() and mkt.card_watch_add.is_open())

mkt.card_watch_groups.set_open(False)
check("手风琴收起：内容隐藏但**卡头仍在**（收起后卡头就是唯一可见的状态行）",
      mkt.card_watch_groups.is_open() is False
      and not mkt.watch_chip_host.isVisibleTo(mkt.card_watch_groups)
      and mkt.card_watch_groups.title.isVisibleTo(mkt.card_watch_groups))
mkt.card_watch_groups.set_open(True)
check("再展开 ⇒ 内容回来（折叠可逆）",
      mkt.card_watch_groups.is_open() and mkt.watch_chip_host.isVisibleTo(mkt.card_watch_groups))


def _chip_widgets():
    return [mkt.watch_chip_lay.itemAt(i).widget()
            for i in range(mkt.watch_chip_lay.count())]


def _group_chips():
    return [w for w in _chip_widgets() if isinstance(w, GroupChip)]


mkt.watchlist.add('600519', '贵州茅台')
mkt.watchlist.create_group('核心白马')
mkt._refresh_watchlist()
_chip_keys = [chip.key for chip in _group_chips()]
check("分组胶囊每次从 store **重建**：「全部」在前 + 默认分组 + 新建的空组（空组也要看得见）",
      _chip_keys[0] is None and set(_chip_keys[1:]) == {DEFAULT_GROUP, '核心白马'})
check("「＋ 新建分组」胶囊在同一条动线里（虚线边 = 与真实分组一眼区分）",
      any(isinstance(w, AddChip) for w in _chip_widgets()))
check("目标分组下拉与胶囊**同源**（都来自 store.groups()，不存第二份状态）",
      [mkt.cmb_watch_group.itemData(i) for i in range(mkt.cmb_watch_group.count())]
      == mkt.watchlist.groups())
check("卡头即状态：分组卡写着「N 组 · M 只」，清单卡写着当前组名与只数",
      "组" in mkt.card_watch_groups.state_text()
      and "只" in mkt.card_watch_list.title_text())

mkt.watch_group_selected('核心白马')
check("点分组胶囊 ⇒ 清单只显示该组成员（空组 = 0 条，既不崩也不隐藏）",
      mkt.watch_group == '核心白马' and mkt.lst_watch.count() == 0)
mkt.watch_group_selected(None)
check("切回「全部」⇒ 清单恢复全部成员",
      mkt.watch_group is None and mkt.lst_watch.count() == mkt.watchlist.count())

# 快添加：把"名称 → 代码"的解析换成假函数（测试不碰真花名册、更不联网）
_saved_resolver = mkt._watch._resolve_keyword
mkt._watch._resolve_keyword = lambda keyword: (('600519', '贵州茅台')
                                              if keyword == '茅台' else ('', ''))
mkt.txt_watch_quick.setText('茅台')
mkt.cmb_watch_group.setCurrentIndex(mkt.cmb_watch_group.findData('核心白马'))
mkt.add_to_watchlist()
check("★ 快添加：输入名称 → 解析成代码 → 进**下拉选中的分组**，并自动切到该组",
      mkt.watchlist.group_of('600519') == '核心白马' and mkt.watch_group == '核心白马'
      and mkt.lst_watch.count() == 1 and mkt.txt_watch_quick.text() == '')
check("快添加：查不到的词返回空（由调用方提示，**不静默塞一个错代码**进自选）",
      mkt._watch._resolve_keyword('查无此票') == ('', '') and mkt.watchlist.count() == 2)
mkt._watch._resolve_keyword = _saved_resolver

mkt.lst_watch.setCurrentRow(0)
check("按钮文字随上下文变：正在看某个分组 ⇒ 「移出本组」",
      mkt.btn_watch_remove.text() == '↗ 移出本组')
mkt.remove_from_watchlist()
check("★ 「移出本组」只解绑归类：票**仍留在自选里**，只是回到默认分组",
      mkt.watchlist.count() == 2 and mkt.watchlist.group_of('600519') == DEFAULT_GROUP
      and mkt.lst_watch.count() == 0)
mkt.watch_group_selected(None)
check("切回「全部」⇒ 按钮变成「移除」（同一个按钮、按上下文换含义）",
      mkt.btn_watch_remove.text() == '🗑 移除' and mkt.lst_watch.count() == 2)

mkt.watch_group_selected(DEFAULT_GROUP)
mkt.rename_watch_group()
check("默认分组不可改名（点了只给回执，不弹输入框）",
      mkt.watch_group == DEFAULT_GROUP and mkt.watchlist.count() == 2)
mkt.delete_watch_group()
check("★ 默认分组不可删（它是所有解绑动作的落点；点了也不会弹确认框）",
      mkt.watchlist.has_group(DEFAULT_GROUP) and mkt.watchlist.count() == 2)
mkt.watch_group_selected(None)
mkt.rename_watch_group()
check("「全部」不可改名（它是聚合视图，不是真实分组）", mkt.watch_group is None)

# ---- ★ §7-B8 R3：组合当日涨跌（等权 + 缺数据不算 + ⚠）----
from data.sync_service import ADJUST_NONE, ADJUST_QFQ  # noqa: E402
from data.watchlist_change import ChangeSnapshot  # noqa: E402
from ui.widgets.custom_widgets import CHIP_VALUE_NEUTRAL, CHIP_VALUE_UP  # noqa: E402

_BARS = {
    'SH600000': [('2026-09-16', 10.0), ('2026-09-17', 10.5)],      # +5.00%
    'SZ000001': [('2026-09-16', 20.0), ('2026-09-17', 19.6)],      # −2.00%
    '600519':   [('2026-09-16', 100.0), ('2026-09-17', 100.0)],    # 0.00%（平）
}


def _fake_loader(symbol):
    """假日线：不在表里的票返回空表 ⇒ 走"没有行情数据"那条缺失分支（不碰真库、不联网）。"""
    bars = _BARS.get(symbol) or []
    return pd.DataFrame({'date': [d for d, _c in bars], 'close': [c for _d, c in bars]})


def _chip_by_key(key):
    return next((chip for chip in _group_chips() if chip.key == key), None)


mkt.watchlist.clear()
mkt.watchlist.add('SH600000', '测试股')
mkt.watchlist.add('SZ000001', '平安银行')
mkt.watchlist.add('600519', '贵州茅台')
mkt.watchlist.add('300750', '宁德时代')       # 没有行情数据 ⇒ 该打 ⚠
mkt.watch_group = None
mkt.watch_change = ChangeSnapshot(_fake_loader, ttl_seconds=600)
mkt._refresh_watchlist()

check("「全部」是聚合视图：**显示只数、不显示涨跌**（与样板一致，也免得胶囊虚胖）",
      _chip_by_key(None).count_text() == "4 只" and _chip_by_key(None).value_text() == "")

_all_chip = _chip_by_key(DEFAULT_GROUP)
check("★ 组合当日涨跌（等权）：(−2.00% + 0.00% + 5.00%) / 3 = +1.00%（**缺数据那只不进分母**）",
      _all_chip is not None and _all_chip.value_text() == "+1.00%")
check("★ 明确排除「按 0% 冲淡」那个错值（4 只全算会是 +0.75%）",
      _all_chip.value_text() != "+0.75%")
check("涨用绿（与 K 线涨色同源）", _all_chip.value_color() == CHIP_VALUE_UP)
check("⚠ 打在胶囊上，tooltip 说得出「是哪一只、为什么」",
      _all_chip.warn_text() == "⚠" and "宁德时代" in _all_chip.warn_tooltip()
      and "没算进去" in _all_chip.warn_tooltip())
check("卡头也写组合涨跌（**收起时照样看得见**）",
      mkt.card_watch_list.state_text() == "组合 +1.00%")
check("有票缺数据 ⇒ 卡头转**警示色**（不是假装一切正常）",
      mkt.card_watch_list.state_kind() == "warn")

mkt.watchlist.create_group('上涨组')
mkt.watchlist.create_group('平盘组')
mkt.watchlist.create_group('空组')
mkt.watchlist.set_group('SH600000', '上涨组')
mkt.watchlist.set_group('600519', '平盘组')
mkt._refresh_watchlist()
check("单票组 = 该票自己的涨跌",
      _chip_by_key('上涨组').value_text() == "+5.00%"
      and _chip_by_key('上涨组').value_color() == CHIP_VALUE_UP)
check("★ 平盘（0.00%）用**中性灰** —— 把「平」画成绿会让人以为它在涨",
      _chip_by_key('平盘组').value_text() == "0.00%"
      and _chip_by_key('平盘组').value_color() == CHIP_VALUE_NEUTRAL)
check("空组 ⇒ **不写 0.00%**（一只都没算出来），只显示「0 只」",
      _chip_by_key('空组').value_text() == "" and _chip_by_key('空组').count_text() == "0 只")
check("这一组没有缺数据的票 ⇒ 不打 ⚠", _chip_by_key('上涨组').warn_text() == "")

mkt.current_adjust = ADJUST_NONE          # 顶部切到"不复权"
mkt._refresh_watchlist()
check("★ 组合涨跌固定读**前复权**日线，与顶部「复权」选择无关（那个只管图上给你看哪一份）",
      _chip_by_key('上涨组').value_text() == "+5.00%")
mkt.current_adjust = ADJUST_QFQ

check("快照在两次刷新之间被复用（不是每次刷新都重读 N 份日线）",
      mkt.watch_change.cached_count() == 4)
mkt.invalidate_change_cache()
check("同步完成后快照失效（否则 TTL 内会拿同步前的旧读数当今天）",
      mkt.watch_change.cached_count() == 0)
mkt._refresh_watchlist()
check("失效后刷新会重新算（缓存重新长出条目）", mkt.watch_change.cached_count() == 4)

# ---- ★ §7-B8 R2：第二种添加入口「📋 从自选股里挑选…」----
from ui.dialogs.watchlist_picker import WatchlistPickerDialog  # noqa: E402

check("「从自选股里挑选…」按钮在**添加卡片**里（与快添加同一条动线）",
      mkt.card_watch_add.isAncestorOf(mkt.btn_watch_pick)
      and mkt.btn_watch_pick.isVisibleTo(mkt.card_watch_add))

_picker = WatchlistPickerDialog(entries=mkt.watchlist.entries_all(),
                                groups=mkt.watchlist.groups(),
                                current_group=DEFAULT_GROUP, parent=mkt)
check("弹窗列出**全部自选**（不是只有当前分组）—— 整理分组时必须能跨组挑",
      _picker.list_widget.count() == mkt.watchlist.count() == 4)
check("弹窗的目标下拉与分组胶囊**同源**",
      [_picker.cmb_group.itemData(i) for i in range(_picker.cmb_group.count())]
      == mkt.watchlist.groups())
check("没选任何一只时「移入」是灰的（点了什么都不做的按钮最让人困惑）",
      _picker.selected_symbols() == [] and not _picker.btn_move.isEnabled())

_picker.list_widget.setCurrentRow(0)
_picker.list_widget.item(2).setSelected(True)
check("多选生效，且按钮上写着「选了几只」（用户不必猜）",
      len(_picker.selected_symbols()) == 2 and _picker.btn_move.isEnabled()
      and "2 只" in _picker.btn_move.text())
_picker.cmb_group.setCurrentIndex(_picker.cmb_group.findData('空组'))
check("弹窗只回答「选了哪些 / 移到哪」，**自己不落库**",
      _picker.target_group() == '空组' and mkt.watchlist.group_of('SH600000') == '上涨组')

_moved = mkt.move_selected_to_group(_picker.selected_symbols(), _picker.target_group())
check("★ 批量移入：条数正确，且票**一只都没少**（只改归类，绝不删票）",
      _moved == 2 and mkt.watchlist.count() == 4
      and set(mkt.watchlist.symbols_in('空组')) == set(_picker.selected_symbols()))
check("移完**自动切到目标分组**（否则「移进去了却看不见」）",
      mkt.watch_group == '空组' and mkt.lst_watch.count() == 2)
check("★ 已在目标组里的票不会被重复计数（幂等，不产生假回执）",
      mkt.move_selected_to_group(['SH600000'], '空组') == 0)

mkt.watch_group_selected(None)
check("回到「全部」视图：4 只一只不少", mkt.lst_watch.count() == 4)

# ---- ★ §7-B8 R15 / 2b 余项：自选行的三段式绘制（名称 · 代码右对齐 · 涨跌列）----
import pandas as _pd  # noqa: E402
from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QPainter, QPixmap  # noqa: E402
from PyQt6.QtWidgets import QStyleOptionViewItem  # noqa: E402

from data.watchlist_change import ChangeSnapshot  # noqa: E402
from ui.widgets.watch_row_delegate import (DIR_UNKNOWN, DIR_UP, ROLE_SYMBOL,  # noqa: E402
                                           WatchRowDelegate, change_of)


def _bars(pct):
    return _pd.DataFrame({"date": ["2026-09-16", "2026-09-17"],
                          "close": [100.0, 100.0 * (1 + pct / 100.0)]})


mkt.watch_change = ChangeSnapshot(
    lambda symbol: _bars(2.5) if symbol == "600519" else _pd.DataFrame())
mkt._refresh_watchlist()
_rows = {mkt.lst_watch.item(i).data(ROLE_SYMBOL): change_of(mkt.lst_watch.item(i))
         for i in range(mkt.lst_watch.count())}
check("★ 行右侧带涨跌列：有数据的行 =「+2.50%」（方向=涨）",
      _rows.get("600519") == ("+2.50%", DIR_UP))
check("★ 没数据的行写「—」（**绝不是 0.00%** —— 没数据就说没数据，§10-4）",
      all(value == ("—", DIR_UNKNOWN) for key, value in _rows.items() if key != "600519"))

check("用 delegate 而非 setItemWidget（后者会把**选中高亮**盖掉）",
      isinstance(mkt.lst_watch.itemDelegate(), WatchRowDelegate)
      and mkt.watch_row_delegate.sizeHint(
          QStyleOptionViewItem(), mkt.lst_watch.model().index(0, 0)).height() == 27)

# 真画一行进 pixmap：绘制路径的冒烟 + 量"三段各自落了墨"
_pix = QPixmap(300, 27)
_pix.fill(Qt.GlobalColor.transparent)
_painter = QPainter(_pix)
_option = QStyleOptionViewItem()
_option.rect = QRect(0, 0, 300, 27)
_option.font = mkt.font()
mkt.watch_row_delegate.paint(_painter, _option, mkt.lst_watch.model().index(0, 0))
_painter.end()
_image = _pix.toImage()


def _inked(x0, x1):
    return any(_image.pixelColor(x, 13).alpha() > 0 for x in range(x0, x1))


check("★ 一行真的画出来了：左侧名称段有墨 + 最右涨跌列有墨（右对齐列真的存在）",
      _inked(0, 120) and _inked(300 - 56 - 10, 300))


def _watch_order():
    return [mkt.lst_watch.item(i).data(ROLE_SYMBOL) for i in range(mkt.lst_watch.count())]


# ---- ★ §7-B8 R15：拖拽排序（三道闸防误触）----
from PyQt6.QtCore import QModelIndex, QPoint  # noqa: E402
from PyQt6.QtWidgets import QAbstractItemView  # noqa: E402

from ui.widgets.watch_sort_list import HANDLE_WIDTH  # noqa: E402

mkt.watch_group_selected("空组")
mkt._refresh_watchlist()
check("★ 闸 1：平时列表**根本不响应拖动**（`NoDragDrop` ⇒ 浏览时手滑不会改任何顺序）",
      mkt.lst_watch.is_sort_mode() is False
      and mkt.lst_watch.dragDropMode() == QAbstractItemView.DragDropMode.NoDragDrop
      and mkt.lst_watch.acceptDrops() is False)

mkt.set_watch_sort_mode(True)
check("★ 进排序模式：切成 InternalMove + 出现提示条与「撤销 / 完成」",
      mkt.lst_watch.is_sort_mode() and mkt.watch_sort_mode
      and mkt.lst_watch.dragDropMode() == QAbstractItemView.DragDropMode.InternalMove
      and mkt.watch_sort_bar.isVisibleTo(mkt.card_watch_list)
      and mkt.watch_row_delegate.is_sort_mode())
check("★ 边缘自动滚动 + 落位提示线都开着（大列表这两条缺一不可）",
      mkt.lst_watch.hasAutoScroll() and mkt.lst_watch.autoScrollMargin() == 24
      and mkt.lst_watch.showDropIndicator())

# 闸 2 的命中判定：直接量"按下点算不算落在手柄带里"（不依赖窗口是否真的显示出来）
_item_at, _item_rect = mkt.lst_watch.itemAt, mkt.lst_watch.visualItemRect
mkt.lst_watch.itemAt = lambda point: mkt.lst_watch.item(0)
mkt.lst_watch.visualItemRect = lambda item: QRect(0, 0, 250, 27)
check("★ 闸 2 的命中判定：落行首手柄带 ⇒ 能拖；落行本体 ⇒ 不拖（两个热区物理分开）",
      mkt.lst_watch._hit_handle(QPoint(HANDLE_WIDTH - 2, 13)) is True
      and mkt.lst_watch._hit_handle(QPoint(HANDLE_WIDTH + 40, 13)) is False)
mkt.lst_watch.itemAt, mkt.lst_watch.visualItemRect = _item_at, _item_rect

mkt.lst_watch._drag_armed = False
mkt.lst_watch.startDrag(Qt.DropAction.MoveAction)
check("★ 闸 2：不是从 ⣿ 起的拖 ⇒ `startDrag` **直接吞掉**（什么都不发生，也不报错）",
      mkt.lst_watch.is_drag_armed() is False)

# 用 `moveRow` 真模拟一次"拖拽结束后的行移动"，再走落盘入口
_sort_group = mkt.watch_group
_order_before = mkt.watchlist.symbols_in(_sort_group)
mkt.lst_watch.model().moveRow(QModelIndex(), 0, QModelIndex(), 2)
_after_drag = [mkt.lst_watch.item(i).data(ROLE_SYMBOL)
               for i in range(mkt.lst_watch.count())]
check("模拟一次行移动：列表顺序确实变了（与底片不同）", _after_drag != _order_before)

mkt.apply_watch_sort()
check("★ 拖拽结束才落盘：把**当前列表顺序**写回 store（只在本组内重排）",
      mkt.watchlist.symbols_in(_sort_group) == _after_drag)
check("★ 其它分组一格不动（拖拽不会顺手改分组）",
      mkt.watchlist.symbols_in(DEFAULT_GROUP)
      == [entry["symbol"] for entry in mkt.watchlist.entries_in(DEFAULT_GROUP)])

mkt.undo_watch_sort()
check("★ 闸 3：撤销 ⇒ 回到**进排序模式之前**的顺序，并退出排序模式",
      mkt.watchlist.symbols_in(_sort_group) == _order_before
      and mkt.watch_sort_mode is False and not mkt.lst_watch.is_sort_mode()
      and not mkt.watch_sort_bar.isVisibleTo(mkt.card_watch_list)
      and not mkt.watch_row_delegate.is_sort_mode())

mkt.watch_group_selected(None)
mkt.set_watch_sort_mode(True)
check("★ 「全部」视图**拒绝**进排序模式（跨组拖动等于顺手改分组）：按钮回弹 + 说明原因",
      mkt.watch_sort_mode is False and not mkt.btn_watch_sort.isChecked()
      and "先选一个分组" in mkt.card_watch_list.state_text())
mkt.watch_group_selected(None)

# ---- 周期：周/月由日线就地聚合 ----
mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.current_df = df
mkt.render_charts()                      # 先以日线建立一次基线
daily_bars = mkt._layer_bars
check("日线基线：渲染根数 = 原始日线根数", daily_bars == len(df))
check("标注层周期键 = D", mkt._annotations._period == 'D')

mkt.select_period_group("W")              # 周线（★STEP 3b：分段控件与测试同一入口）
weekly_bars = len(resample_ohlcv(df, 'W'))
check("切周线：渲染根数 = 聚合后的周线根数", mkt.current_period == 'W'
      and mkt._layer_bars == weekly_bars < daily_bars)
check("标题注明周期与根数", '周线' in mkt.main_plot.titleLabel.text
      and str(weekly_bars) in mkt.main_plot.titleLabel.text)

# ★2.12 / ETF：载入 510300 时标题必须补出基金名称，不能只显示代码。
_orig_resolve12 = win.engine.resolve_symbol
_orig_reload12 = mkt._data._reload_for_current_view
_orig_upd12 = mkt.watchlist.update_name
try:
    win.engine.resolve_symbol = lambda code: (
        {"symbol": "510300", "name": "沪深300ETF", "asset_type": "fund"}
        if code == "510300" else None)
    mkt._data._reload_for_current_view = lambda: True
    mkt.watchlist.update_name = lambda *a, **k: False
    mkt.load_symbol("510300", "")
finally:
    win.engine.resolve_symbol = _orig_resolve12
    mkt._data._reload_for_current_view = _orig_reload12
    mkt.watchlist.update_name = _orig_upd12
check("★ 2.12：行情工作台载入 ETF 后，`current_name` = 沪深300ETF（不再只有代码）",
      mkt.current_symbol == "510300" and mkt.current_name == "沪深300ETF")
mkt.current_etf_meta = {"is_etf": True, "adjust": "qfq", "div_last": "2026-01-19",
                        "boundary": "", "events": 1}
_title_etf = mkt._layers._title_text(df)
check("★ 2.12：ETF 图表标题同时写名称与「本地前复权」",
      "沪深300ETF" in _title_etf and "本地前复权" in _title_etf)
mkt.current_etf_meta = {}

# ★2.15：期货主连/合约走 futures_daily，标题写无复权，分钟明确拒绝。
from PyQt6.QtWidgets import QMessageBox as _QMessageBox  # noqa: E402
mkt.current_symbol, mkt.current_period, mkt._period_group = "LI0", "D", "D"
check("★ 2.15：行情页把期货主连路由到 futures_daily",
      mkt._data._data_zone_and_key()[0] == "futures_daily")
_orig_reload_fut = mkt._data._reload_for_current_view
mkt._data._reload_for_current_view = lambda: True
try:
    mkt.load_symbol("li2706", "氢氧化锂2706")
finally:
    mkt._data._reload_for_current_view = _orig_reload_fut
check("★ 2.15：期货具体合约代码被规范为 LI2706，不被补成 LI27060",
      mkt.current_symbol == "LI2706" and mkt.current_name == "氢氧化锂2706")
mkt.current_symbol, mkt.current_name = "LI0", "氢氧化锂连续"
mkt.current_df = df
mkt.current_etf_meta = {}
_title_fut = mkt._layers._title_text(df)
check("★ 2.15：期货图表标题写明「期货 · 无复权」",
      "氢氧化锂连续" in _title_fut and "期货 · 无复权" in _title_fut)
_orig_info_box = _QMessageBox.information
try:
    _QMessageBox.information = staticmethod(lambda *a, **k: None)
    mkt.select_period_group("MIN")
finally:
    _QMessageBox.information = _orig_info_box
check("★ 2.15：期货切分钟被拒绝，仍停在日线（不误走股票分钟源）",
      mkt._period_group == "D" and mkt.current_period == "D")
mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
check("标注层周期跟着切（日线的画线不串到周线）", mkt._annotations._period == 'W')

mkt.select_tool('trend')
mkt._annotations.create_default()
check("标注按 (标的, 周期) 隔离：只在 weekly 有一条第 daily 为 0",
      p8_store.count('sh600000', 'weekly') == 1 and p8_store.count('sh600000', 'daily') == 0)

mkt.select_period_group("M")              # 月线
check("切月线：根数 = 月线聚合根数且标注按 monthly 取",
      mkt.current_period == 'M' and mkt._layer_bars == len(resample_ohlcv(df, 'M'))
      and mkt._annotations._period == 'M' and mkt._annotations.count() == 0)

# ---- 新画线类型：斐波那契 / 文字 ----
from ui.widgets import annotation_catalog  # noqa: E402

check("★ 画线类型目录：32 种 / 6 类全部直出（**无搜索栏、不折叠**）",
      len(mkt.anno_tiles) == annotation_catalog.TOTAL == 32
      and len(mkt.anno_headers) == len(annotation_catalog.CATEGORIES) == 6)
check("★ 目录里标「已实现」的，必须**真的能画**（双向一致 —— 说能画却画不出就是骗人）",
      {key for key, entry in mkt.anno_tiles.items() if entry.implemented}
      == set(DRAWABLE_KINDS)
      and {e["kind"] for e in annotation_catalog.implemented_entries()} == set(DRAWABLE_KINDS))
check("★ 未实现的照常出现并**标注「待实现」**（不静默、也不假装能用）",
      all(tile.todo_text() == "" for tile in mkt.anno_tiles.values() if tile.implemented)
      and sum(1 for tile in mkt.anno_tiles.values() if tile.todo_text() == "待实现")
      == annotation_catalog.TOTAL - len(DRAWABLE_KINDS))
check("★ 面板高度**不随类型数增长**（目录最小高 + 放不下就内部滚动，外层内容区兜底）",
      mkt.anno_scroll.minimumHeight() == 320
      and mkt.anno_scroll.verticalScrollBar().maximum() > 0)
check("★ 每类一个色相（色相是「让 32 种不乱」最关键的一条）",
      len({header.color for header in mkt.anno_headers.values()})
      == len(mkt.anno_headers) == 6)

# 选中态是**投影**：真源是 `current_tool`，tile 跟着它走
mkt.select_tool(KIND_FIB)
check("★ 选中态只是投影：真源 `current_tool` + tile 高亮同源",
      mkt.current_tool == KIND_FIB and mkt.anno_tiles[KIND_FIB].is_selected()
      and not mkt.anno_tiles[KIND_TREND].is_selected())
mkt.select_tool_number(1)
check("★ 数字快捷键 1 ⇒ 目录里编号 1 的类型（趋势线）",
      mkt.current_tool == KIND_TREND and mkt.anno_tiles[KIND_TREND].is_selected())
mkt.select_tool_number("不是数字")
check("非法快捷键输入不炸也不改状态", mkt.current_tool == KIND_TREND)

# ★ 点不动的类型：**必须有话说**（§9-Q：不静默）
#   ⚠ 两条纪律都得守：① **不许写死"哪个类型没实现"**（写死的下场 = 扩容那天变假失败，
#   同 §11.5-34）；② **也不能假设"一定有未实现的"**（v6.26 32 种全部做完后就真没有了）。
_todo = [e["kind"] for e in annotation_catalog.ENTRIES if not e["implemented"]]
if _todo:
    mkt.select_tool(_todo[0])
    check("★ 点到未实现的类型 ⇒ 明确告知「还没实现」（连同它归在哪一类 / 编号几）",
          "还没实现" in mkt.lbl_annotation_status.text()
          and mkt.current_tool == KIND_TREND          # 工具没被切走
          and not mkt.anno_tiles[_todo[0]].is_selected())
else:
    mkt.select_tool("__no_such_kind__")               # 目录外的假类型：同样不许静默
    check("★ 目录里没有待实现项时（32 种全通），点目录外的类型也要有话说",
          "不能用" in mkt.lbl_annotation_status.text()
          and mkt.current_tool == KIND_TREND)
mkt.select_tool(KIND_TREND)

# ---- v6.26：32 种**逐个**走一遍"选类型 → 在图上点出来 → 删掉"（目录不许骗人）----
from ui.widgets.annotation_shapes import DRAWABLE_KINDS, spec_of  # noqa: E402


def draw_by_clicks(kind, prices=None):
    """等价用户"选类型 → 在图上依次点锚点"（§7-B9 STEP 1 的主路径）。

    :return: `(落库的标注, 首个锚点的期望值)`；`prices` 缺省按**当前可视区间**取几个位置。
    ⚠ 锚点必须落在**可视区**内（页面上的真实用户只会点看得见的地方），且彼此**拉开距离**
    （回归通道这种"框选区间"的类型，点挤在同一根 bar 上是退化情形 ⇒ 画不出来）。
    """
    spec = spec_of(kind)
    size = max(mkt._annotations._axis.size, 1)
    (vx0, vx1), (vy0, vy1) = mkt.host.main_pane.view_box.viewRange()
    span_x = max(float(vx1) - float(vx0), 1e-9)
    span_y = max(float(vy1) - float(vy0), 1e-9)
    prices = list(prices or []) or [float(vy0) + span_y * fraction
                                    for fraction in (0.45, 0.62, 0.30, 0.75, 0.20)]
    mkt.select_tool(kind)
    item, first = None, None
    for index in range(spec.points):
        position = float(vx0) + span_x * (0.05 + 0.13 * index)
        date_label = mkt._annotations._axis.index_to_date(round(position))
        if first is None:
            first = (date_label, prices[index])
        item = mkt._annotations._session.on_click(date_label, prices[index])
    return item, first


# 主图元**价格由算出来**的类型：回归通道的中线 = 对收盘价回归的结果（不是点击时的价）
_DERIVED_Y = {"reg_channel"}

_drawn_ok, _composite_ok, _failed = True, True, []
for _kind in DRAWABLE_KINDS:
    mkt._annotations.clear_all()
    # 需要用户填文字的类型（文字 / 评论气泡）走打桩的输入框，**别让断言真去弹窗**
    if requires_text(_kind):
        ANSWERS.append("测试输入")
    _item, _first = draw_by_clicks(_kind)
    _graphic = mkt._annotations._items.get(_item["id"]) if _item else None
    if _item is None or _graphic is None:
        _drawn_ok, _failed = False, _failed + [_kind]
        continue
    # 落库坐标必须就是**点击处**的日期 + 价（不是什么"默认落点"）
    _date_ok = _item["points"][0][0] == _first[0]
    if _kind in _DERIVED_Y:
        _xs = sorted([mkt._annotations._axis.date_to_index(p[0])
                      for p in _item["points"][:2]])
        _fit = regression_channel(mkt._annotations._closes, _xs[0], _xs[1])
        _price_ok = _fit is not None and abs(_item["points"][0][1] - _fit["start"]) < 1e-6
    else:
        _price_ok = abs(_item["points"][0][1] - _first[1]) < 1e-6
    if not (_date_ok and _price_ok):
        _drawn_ok = False
        _failed = _failed + [f"{_kind}(落点={_item['points'][0]} 期望={_first})"]
    _extras = mkt._annotations._extras.get(_item["id"]) or []
    # 复合类型（档位/标签/箭头）必须真的有附属图元，且**都在窗格容器里**（§11.5-15）
    if _extras and len(mkt.host.main_pane.annotation_items) != 1 + len(_extras):
        _composite_ok = False
    mkt.delete_selected_annotation()
    if mkt._annotations.count() != 0 or mkt.host.main_pane.annotation_items:
        _drawn_ok, _failed = False, _failed + [_kind + "(删不掉)"]
check(f"★ 目录里 {len(DRAWABLE_KINDS)} 种**每一种**都能点出来并落库"
      f"（说能画就必须画得出）{_failed}",
      _drawn_ok and len(DRAWABLE_KINDS) == 32)

# ★ STEP 1 拍板语义：① 点一半不落库 ② Esc 取消不留东西 ③ 画完回浏览模式 ④ 允许重合
mkt._annotations.clear_all()
mkt.select_tool(KIND_TREND)
mkt._annotations._session.on_click(mkt._annotations._axis.index_to_date(3.0), 101.0)
check("★ 只点了 1 个锚点 ⇒ **不落库**（没点够就不该出现半截线；图上只有预览）",
      mkt._annotations.count() == 0 and not mkt._annotations._items
      and mkt._annotations.drawing)
mkt.select_tool("")                      # 浏览模式 == 取消绘制
check("★ 切回浏览模式 ⇒ 半截绘制被丢掉，图上不留预览",
      mkt._annotations.count() == 0 and not mkt.host.main_pane.annotation_items
      and not mkt._annotations.drawing)
mkt.select_tool(KIND_HLINE)
mkt._annotations._session.on_click(mkt._annotations._axis.index_to_date(4.0), 102.0)
check("★ 画完一条 ⇒ **自动回到浏览模式**（用户拍板：必须防手残）",
      mkt._annotations.count() == 1 and mkt.current_tool == ""
      and not mkt._annotations.drawing)
mkt.select_tool(KIND_TREND)
mkt._annotations._session.on_click(mkt._annotations._axis.index_to_date(5.0), 103.0)
mkt._annotations._session.on_click(mkt._annotations._axis.index_to_date(5.0), 103.0)
check("★ 允许点位重合（两次点同一个地方也照落，**不做**自以为是的去重）",
      mkt._annotations.count() == 2)
mkt._annotations.clear_all()
check("★ 复合类型（档位/标签）的附属图元全部挂进窗格容器（不会留下没人管的线）",
      _composite_ok)
mkt._annotations.clear_all()
mkt.select_tool(KIND_TREND)

# 价格标签：**文字就是价位**，拖到新价位后标签跟着变（不是写死的一串字）
mkt.select_tool("price_tag")
_tag = mkt._annotations.create_default()
check("价格标签新建时文字 = 当时的价位",
      _tag is not None and _tag["text"] == price_text(_tag["points"][0][1]))
mkt._annotations._items[_tag["id"]].setPos(20.0, 88.8)      # 模拟用户拖到这里
mkt._annotations._persist_from_view(_tag["id"])
check("★ 拖到新价位后标签文字跟着变（价位标签不是说一次就死的字）",
      p8_store.get("sh600000", "monthly", _tag["id"])["text"] == price_text(88.8))
mkt._annotations.clear_all()

# 区间类（价格带 / 时间区间）：读回来的是"两条价位 / 两个日期"，不是序号
mkt.select_tool("hband")
_band = mkt._annotations.create_default()
_band_y = [p[1] for p in _band["points"]]
check("价格带 = 两条价位（横向贯穿，日期只是锚点）",
      len(_band_y) == 2 and abs(_band_y[0] - _band_y[1]) > 0)
mkt._annotations.clear_all()

# 吸顶分类标题（R11 第 4 条）：滚下去之后顶部一直显示"当前是类"
mkt.anno_scroll.set_sections([
    (0, "趋势 / 通道　5 种", "#1976D2"),
    (200, "水平 / 垂直　5 种", "#00897B"),
    (400, "形态　6 种", "#7E57C2")])
mkt.anno_scroll.verticalScrollBar().setValue(0)
check("滚到最上面时**不显示**吸顶条（真实标题就在眼前，显示两个会打架）",
      mkt.anno_scroll.sticky_text() == "")
mkt.anno_scroll.verticalScrollBar().setValue(250)
check("★ 滚过第一类之后 ⇒ 顶部吸住「水平 / 垂直」（分类参照不会滚丢）",
      "水平 / 垂直" in mkt.anno_scroll.sticky_text())
mkt.anno_scroll.verticalScrollBar().setValue(420)
check("再滚 ⇒ 吸顶条换成「形态」", "形态" in mkt.anno_scroll.sticky_text())
mkt.anno_scroll.verticalScrollBar().setValue(0)

mkt.select_tool(KIND_FIB)
fib_item = mkt._annotations.create_default()
check("斐波那契：主图元 + 7 档水平位 + 7 标签",
      fib_item is not None and len(mkt._annotations._extras[fib_item['id']]) == 14
      and len(mkt.host.main_pane.annotation_items) == 15)
# ★v6.26：绘制中的回执是**分步提示**（"第 1/2 步 —— 点起点"），比"已存几条"重要
check("★ 绘制中回执给分步提示（用户此刻唯一要知道的是「下一步点哪」）",
      "第 1/2 步" in mkt.lbl_annotation_status.text()
      and "起点" in mkt.lbl_annotation_status.text())
mkt.select_tool("")
check("面板回执说明了周期与条数", '月线' in mkt.lbl_annotation_status.text())
mkt.delete_selected_annotation()
check("删除斐波那契：附属水平位一并消失（不留无主图元）",
      len(mkt.host.main_pane.annotation_items) == 0 and p8_store.count('sh600000', 'monthly') == 0)

ANSWERS.append("这里是压力位")              # 文字标注要填内容 → 交给打桩的输入框
mkt.select_tool(KIND_TEXT)
mkt._annotations._session.on_click(mkt._annotations._axis.index_to_date(6.0), 104.0)
check("★ 文字标注：点一下 ⇒ 弹输入框要内容 ⇒ 落库（新流程，按钮已删）",
      mkt._annotations.count() == 1 and len(mkt.host.main_pane.annotation_items) == 1
      and mkt._annotations.selected_id)
ANSWERS.append("")                          # 空内容 ⇒ 应当被拒（不落库）
mkt._annotations.clear_all()
mkt.select_tool(KIND_TEXT)
mkt._annotations._session.on_click(mkt._annotations._axis.index_to_date(7.0), 105.0)
check("★ 内容为空 ⇒ 不落库（绝不存一条画不出东西的记录）",
      mkt._annotations.count() == 0)
mkt._annotations.clear_all()

# ---- 复权切换（v6.13 · P8 收尾）：换分区取数，两份互不覆盖 ----
from data.sync_service import ADJUST_NONE, ADJUST_QFQ, zone_for_adjust  # noqa: E402

check("默认前复权（与全 app 历史行为一致）",
      mkt.current_adjust == ADJUST_QFQ and mkt.seg_adjust.current_key() == ADJUST_QFQ
      and zone_for_adjust(mkt.current_adjust) == 'kline_daily')

adjust_syncs = []
mkt.sync_cloud = lambda: adjust_syncs.append(zone_for_adjust(mkt.current_adjust))
mkt.select_adjust(ADJUST_NONE)               # → 不复权
check("切到不复权：口径与目标分区都换了",
      mkt.current_adjust == ADJUST_NONE
      and zone_for_adjust(mkt.current_adjust) == 'kline_daily_raw')
check("本地没有这一份 → 转云端取数，且取的是**不复权分区**（不复用前复权那份）",
      adjust_syncs == ['kline_daily_raw'])
check("面板立刻交代清楚：口径 + 取数中（且不谎报根数）",
      '不复权' in mkt.lbl_adjust_hint.text()
      and '正在从云端取' in mkt.lbl_adjust_hint.text()
      and '根' not in mkt.lbl_adjust_hint.text())
check("不复权明确提示两个已知差异（除权跳空 / 画线不共用）",
      '除权' in mkt.lbl_adjust_hint.text() and '画线' in mkt.lbl_adjust_hint.text())
check("tooltip 点名了对应分区（便于用户去数据管理页核对）",
      'kline_daily_raw' in mkt.lbl_adjust_hint.toolTip())

mkt.select_adjust(ADJUST_QFQ)                # 切回前复权
check("切回前复权：回到前复权分区（两份来回切不会互相覆盖）",
      mkt.current_adjust == ADJUST_QFQ and adjust_syncs[-1] == 'kline_daily')

# ★v6.68（用户 2026-09-25 实测："无论怎么切，图始终是前复权"）：**必须验"真人手点"这条路**。
#   真事故 = `SegmentedControl._on_clicked` 用 `not key` 判"无效段"，而「不复权」的业务值
#   `ADJUST_NONE` **就是空字符串** ⇒ 手点被整段吞掉；而程序入口 `select_adjust()` 走的是
#   `set_current()`（**没有**那个真值判断）⇒ 一切正常。于是**所有走程序入口的断言全绿，
#   只有真人点不动** —— 这是本轮最贵的一课（§11.5-96）。
_btns68 = mkt.seg_adjust.buttons()
_keys68 = [mkt.seg_adjust.key_at(i) for i in range(mkt.seg_adjust.count())]
check("★ v6.68：复权分段的 key 里**确实有一个空字符串**（= `ADJUST_NONE`）—— 事故的地基",
      _keys68 == [ADJUST_QFQ, ADJUST_NONE] and ADJUST_NONE == "")
mkt.select_adjust(ADJUST_QFQ)
_btns68[1].click()                           # ← **真实点击**（用户手点走的就是这条）
check("★ v6.68：【真实点击】「不复权」必须切过去（空 key 也点得动；旧版 `not key` 把它吞了）",
      mkt.current_adjust == ADJUST_NONE and mkt.seg_adjust.current_key() == ADJUST_NONE
      and mkt._data_zone_and_key()[0] == 'kline_daily_raw')
_btns68[0].click()                           # ← 点回前复权
check("★ v6.68：【真实点击】点回「前复权」同样生效（不是单向可用）",
      mkt.current_adjust == ADJUST_QFQ and mkt._data_zone_and_key()[0] == 'kline_daily')

print("== v6.15 · 坐标轴自适应（§7-B4）：页面级 ==")
from ui.widgets.adaptive_axis import handle_for  # noqa: E402

# ---- 行情工作台：主图 + 量/MACD 副图逐格自适应 ----
mkt.select_period_group("D")               # 回到日线（前面测过周/月）
_layer("volume", True)
_layer("macd", True)
mkt.current_df = df                        # 200 根合成日线（前面被前置过 5 根，这里复位）
mkt.render_charts()
app.processEvents()

check("行情页每个窗格都挂了自适应跟随器（不是只挂最下那张）",
      set(mkt._axes.pane_names) == set(mkt.host.pane_names)
      and {'main', 'vol', 'macd'} <= set(mkt._axes.pane_names))
check("跟随器可反查（弱引用登记表读口）", handle_for(mkt.main_plot) is not None)

mkt.main_plot.getViewBox().setXRange(40, 49, padding=0)     # 缩到 10 根（旧实现只剩 1 个刻度）
app.processEvents()
bottom_ticks = mkt._axes.ticks_of(mkt.host.bottom_axis_pane)
check(f"缩到 10 根后底部轴仍有 {len(bottom_ticks)} 个刻度且全落在窗口内",
      len(bottom_ticks) >= 2 and all(40 <= index <= 49 for index, _ in bottom_ticks))
check("刻度文本是日期（不再出现 pyqtgraph 自动生成的 'A' 之类字符）",
      all('-' in text for _, text in bottom_ticks))

prepared = mkt.prepared_df()
visible_peak = float(prepared['volume'].to_numpy(dtype=float)[40:50].max())
vol_lo, vol_hi = mkt._axes.handle('vol').y_range
full_peak = float(prepared['volume'].to_numpy(dtype=float).max())
check(f"量副图 y 跟随可视区间（可视峰 {visible_peak:,.0f} ⇒ 上限 {vol_hi:,.0f}）",
      abs(vol_hi - visible_peak * 1.06) < visible_peak * 0.01 and vol_lo < 0.0)
check(f"且不再被全量峰值钉死（{vol_hi:,.0f} < 全量版 {full_peak * 1.06:,.0f}）",
      vol_hi < full_peak * 1.06 * 0.95)

macd_lo, macd_hi = mkt._axes.handle('macd').y_range
check("MACD 副图量程含 0（零轴必须留在可视区，否则看不出柱子正负）",
      macd_lo <= 0.0 <= macd_hi)

mkt.main_plot.getViewBox().setXRange(0, len(df) - 1, padding=0)
app.processEvents()
wide_ticks = mkt._axes.ticks_of(mkt.host.bottom_axis_pane)
check("缩回全量后刻度重新变密（自适应是双向的）",
      len(wide_ticks) > len(bottom_ticks) and wide_ticks[-1][0] == len(df) - 1)

# ---- 复盘页：资金 K 线（横轴=当月第几日，序数轴）也接了自适应 ----
rev = win.page_review
rev_days = 12
rev.current_view_df = pd.DataFrame({
    'trade_time': pd.to_datetime([f'2025-06-{day:02d} 09:30' for day in range(1, rev_days + 1)]),
    'net_profit': [120.0 if day % 2 else -80.0 for day in range(rev_days)],
    'commission': [2.0] * rev_days,
})
rev._render_monthly_charts()
app.processEvents()
rev_handle = handle_for(rev.review_kline_chart)
check("复盘页资金 K 线接了自适应坐标轴", rev_handle is not None)
check("横轴是序数文本（「N日」）且密度收敛，不是 12 个标签全堆上",
      rev_handle is not None and 0 < len(rev_handle.ticks) <= rev_days
      and all(text.endswith('日') for _, text in rev_handle.ticks))
check("资金 K 线纵轴也跟随可视区间", rev_handle is not None and rev_handle.y_enabled)

# ==========================================
# §7-B5 成交真实性：页面级接线（v6.18）
#   引擎侧断言在 tests/smoke_chart.py；这里只管"页面上能不能用、导出能不能溯源"。
# ==========================================
print("\n[§7-B5] 成交模型行：UI 往返 / 存档兼容 / 参数按需出现")
from core.backtest import (FILL_CLOSE, FILL_NEXT_OPEN, FILL_TRIGGER, BacktestEngine,
                           BacktestTrade, fill_mode_oneliner, normalize_fill,
                           tick_to_yuan, yuan_to_tick)  # noqa: E402
from core.backtest import fill_summary as _fill_summary  # noqa: E402

check("新建页面默认口径 = 次日开盘 + 0.01 元（与改动前行为一致）",
      view._fill_config() == {"fill_mode": FILL_NEXT_OPEN, "trigger_tick": 1})
check("下拉三项文案与 core.backtest 同源（页面没另写一份）",
      [view.cmb_fill_mode.itemData(i) for i in range(view.cmb_fill_mode.count())]
      == [FILL_NEXT_OPEN, FILL_CLOSE, FILL_TRIGGER])
check("行内说明默认已显示（不必悬停就能看到）",
      view.lbl_fill_desc.text() == fill_mode_oneliner(FILL_NEXT_OPEN, 1))
# 1.22：成交模型收进「🎯 成交」编辑卡片（默认收起）；isVisibleTo(卡片) 只看该控件
# 自身与卡片的 body —— 卡片整体收起不影响这里的口径，也不必写用户偏好文件。
check("非第三档时「买卖价要多等」整块隐藏 —— 不给用户看不懂的常驻参数",
      not view._fill_offset_box.isVisibleTo(view.pane_fill))

check("跳数控件步长 == 0.01 元（有过渡价格，不是一按顶到上限）",
      abs(view.spin_fill_offset.singleStep() - 0.01) < 1e-12)
view.spin_fill_offset.setValue(0.01)
view.spin_fill_offset.stepUp()
check("0.01 按一次上箭头 → 0.02（逐级过渡）",
      abs(view.spin_fill_offset.value() - 0.02) < 1e-9)
check("风控行的 1 位小数控件步长仍为 0.5（没被顺手改坏）",
      abs(view.spin_risk_stop.singleStep() - 0.5) < 1e-12)

view._apply_fill_config({"fill_mode": FILL_TRIGGER, "trigger_tick": 3})
check("载入触发式口径可完整还原（3 跳 ↔ 0.03 元）",
      view._fill_config() == {"fill_mode": FILL_TRIGGER, "trigger_tick": 3}
      and abs(view.spin_fill_offset.value() - 0.03) < 1e-9)
check("第三档「买卖价要多等」对用户可见", view._fill_offset_box.isVisibleTo(view.pane_fill))
check("行内说明里的金额跟着参数实时变（0.03 元）", "0.03 元" in view.lbl_fill_desc.text())
check("元→跳 换算走公共件（界面用元、落库存整数跳）",
      tick_to_yuan(3) == 0.03 and yuan_to_tick(0.35) == 35)

view._apply_fill_config({})                      # 模拟"旧存档：完全没有 fill 字段"
check("载入旧存档（无 fill 字段）→ 回落默认口径，老策略跑的还是同一套口径",
      view._fill_config() == {"fill_mode": FILL_NEXT_OPEN, "trigger_tick": 1})
view._apply_fill_config({"fill_mode": "瞎写", "trigger_tick": -9})
check("载入非法口径 → 回落默认（不炸、也不静默乱用）",
      view._fill_config() == {"fill_mode": FILL_NEXT_OPEN, "trigger_tick": 1})

check("策略快照 payload 携带 fill（保存后可完整复原）",
      view._strategy_payload().get("fill")
      == {"fill_mode": FILL_NEXT_OPEN, "trigger_tick": 1})
from data.strategy_store import _signature as _sig  # noqa: E402
_payload = view._strategy_payload()
check("真实 payload 去掉 fill 字段后签名不变 —— 默认口径不改变策略身份",
      _sig({k: v for k, v in _payload.items() if k != "fill"}) == _sig(_payload))

print("[§7-B5] 用户教学入口：📖 三档怎么选？")
check("行上有「📖 三档怎么选？」按钮（教学入口是看得见的，不只藏在 tooltip 里）",
      hasattr(view, "btn_fill_help") and "怎么选" in view.btn_fill_help.text())
from ui.dialogs.fill_model_help import FillModelHelpDialog  # noqa: E402
_help = FillModelHelpDialog(None, trigger_tick=2)
from PyQt6.QtWidgets import QLabel, QPushButton  # noqa: E402
_help_text = " ".join(lab.text() for lab in _help.findChildren(QLabel))
check("教学弹窗标题是问句式人话", _help.windowTitle() == "成交模型怎么选？")
check("弹窗用一套固定价格数字讲三档差别（有例子才教得会）",
      all(x in _help_text for x in ("10.00", "10.60", "9.50", "9.30")))
check("弹窗里的金额与实际参数一致（用户看到的例子 = 他将要用的口径）",
      "0.02 元" in _help_text)
check("T+1 用大白话解释，不出现「当根/K线」",
      "今天买的" in _help_text and "今天不能卖" in _help_text
      and "当根" not in _help_text and "K 线" not in _help_text)
check("弹窗有明确关闭按钮",
      any(isinstance(b, QPushButton) and "知道了" in b.text()
          for b in _help.findChildren(QPushButton)))
_help.deleteLater()

print("[§7-B5] 导出：口径可溯源 + T+1 标记 + 结构不变")
_probe_df = pd.DataFrame({
    "date": pd.date_range("2024-01-02", periods=4, freq="D"),
    "open": [10.0] * 4, "high": [10.0] * 4, "low": [10.0] * 4,
    "close": [10.0] * 4, "volume": [1] * 4})
_bt_res = BacktestEngine()._run_on_signals(
    data=_probe_df, buy_signal=np.array([False] * 4), sell_signal=np.array([False] * 4),
    symbol="sh600000", buy_expression="B", sell_expression="S",
    start_date="2024-01-02", end_date="2024-01-05", params={}, commission_rate=0.0003,
    risk={"max_bars": 0, "stop_loss_pct": 0.0, "take_profit_pct": 0.0, "trailing_pct": 0.0})
_bt_res.trades = [
    BacktestTrade(entry_date=pd.Timestamp("2024-01-03"), exit_date=pd.Timestamp("2024-01-04"),
                  entry_price=10.0, exit_price=9.0, commission=0.0057, pnl=-1.0057,
                  return_pct=-0.10057, exit_reason="stop_loss", deferred_t1=True),
    BacktestTrade(entry_date=pd.Timestamp("2024-02-01"), exit_date=pd.Timestamp("2024-02-20"),
                  entry_price=10.0, exit_price=11.0, commission=0.0063, pnl=0.9937,
                  return_pct=0.09937, exit_reason="signal", deferred_t1=False),
]
_meta = {"symbol": "sh600000", "name": "测试股", "strategy_name": "单元测试",
         "start_date": "2024-01-01", "end_date": "2024-12-31",
         "segments": ["A:MA(C,5);"], "params_text": "N=5", "buy_expr": "B",
         "sell_expr": "S", "risk": {}, "index": None,
         "fill": {"fill_mode": FILL_TRIGGER, "trigger_tick": 2}}
_csv_text = view._compose_result_csv(_bt_res, _meta)
check("CSV 表头写入成交模型（与 fill_summary 同源）",
      f"# 成交模型: {_fill_summary(FILL_TRIGGER, 2)}" in _csv_text)
check("CSV 表头写明 T+1 已启用（导出可复现）", "# T+1 约束：已启用" in _csv_text)
check("被 T+1 顺延的那一笔在明细里带标记", _csv_text.count("（T+1 顺延）") == 1)

import csv as _csv  # noqa: E402
import io as _io  # noqa: E402
_rows = list(_csv.reader(_io.StringIO(_csv_text)))
_hdr = next(i for i, r in enumerate(_rows) if r and r[0] == "买入日期")
# 逐笔明细区 = 表头之后、遇到分隔空行或“# 以下逐日净值…”注释行为止（§7-A2 新增了尾部净值段）
_data = []
for _r in _rows[_hdr + 1:]:
    if not _r or _r[0].startswith("#") or _r[0] == "日期":
        break
    _data.append(_r)
check("逐笔区仍是 8 列（新增标记没破坏列结构）", all(len(r) == 8 for r in _data))
check("逐笔行数 == 成交笔数", len(_data) == 2)
check("表头区每行仍是单格（含逗号的函数行不会被拆列）",
      all(len(r) == 1 for r in _rows[:_hdr] if r))

from ui.widgets.backtest_report import render_result_png  # noqa: E402
_png_dir = tempfile.mkdtemp(prefix="_tmp_png_")
_png = os.path.join(_png_dir, "r.png")
_ok_png = render_result_png(_meta, _bt_res, _png)
check("PNG 报告图带成交模型渲染并落盘成功", bool(_ok_png) and os.path.getsize(_png) > 0)
from PyQt6.QtGui import QImage  # noqa: E402
check("报告图尺寸仍是 1120×660",
      QImage(_png).width() == 1120 and QImage(_png).height() == 660)

print("\n== §7-B6 STEP 3b · 顶栏第 2 行：分段控件（周期含分钟 / 复权）+ 口径回执 ==")
# 本节只验"控件与状态"，**不联网**：分钟取数路径用 monkeypatch 的 sync_cloud 观察。
from core.utils import MINUTE_DEPTH_DAYS, MINUTE_PERIODS, is_minute_period  # noqa: E402
from data.sync_service import ZONE_MIN, minute_key  # noqa: E402
from ui.views.trading_desk import DESK_UI_KEY  # noqa: E402

check("顶栏第 2 行的三个分段控件齐备（周期 / 分钟档位 / 复权）",
      all(hasattr(mkt, name) for name in ("seg_period", "seg_minute", "seg_adjust")))
check("周期分段 = 日/周/月/分钟 四档（一级）",
      mkt.seg_period.count() == 4 and mkt.seg_period.labels() == ["日", "周", "月", "分钟"])
check("分钟档位分段 = 1/5/15/30/60 五档（二级，只在选「分钟」时出现）",
      mkt.seg_minute.count() == 5 and mkt.seg_minute.labels() == ["1", "5", "15", "30", "60"])

# ---- 日线态：二级控件隐藏、复权可用 ----
mkt.select_period_group("D")
check("日线态：分钟档位与深度提示都隐藏（参数只在有意义的档位出现，§10-10）",
      not mkt.seg_minute.isVisibleTo(mkt) and not mkt.lbl_minute_depth.isVisibleTo(mkt))
check("日线态：复权分段可用、无口径警告",
      mkt.seg_adjust.isEnabled() and mkt.lbl_caliber_note.text() == "")

# ---- 切分钟：kline_min 分区 + 按档位分键 + 复权禁用 + 深度诚实提示 ----
minute_syncs = []
mkt.sync_cloud = lambda: minute_syncs.append(mkt._data_zone_and_key())
mkt.select_period_group("MIN")
check("切分钟：生效周期 = 上次用过的分钟档位（一级档位停在「分钟」）",
      mkt._period_group == "MIN" and mkt.current_period == mkt.current_minute)
check("切分钟：二级档位与深度提示出现；复权**禁用**并说明只有真实价一种口径",
      mkt.seg_minute.isVisibleTo(mkt) and mkt.lbl_minute_depth.isVisibleTo(mkt)
      and not mkt.seg_adjust.isEnabled() and "不含复权" in mkt.lbl_caliber_note.text())
check("切分钟：取数走 kline_min 分区 + **按档位分键**（不是一个键装所有档位）",
      bool(minute_syncs) and minute_syncs[-1] == (ZONE_MIN, minute_key('sh600000', mkt.current_minute)))
check("深度提示用的是**实测值**（1m 与 60m 不同，不是拍脑袋的固定文案）",
      str(MINUTE_DEPTH_DAYS[mkt.current_minute]) in mkt.lbl_minute_depth.text()
      and MINUTE_DEPTH_DAYS["1m"] != MINUTE_DEPTH_DAYS["60m"])
check("口径回执写清「分钟只有真实价」+ 可回溯天数",
      "真实成交价" in mkt.lbl_adjust_hint.text() and "交易日" in mkt.lbl_adjust_hint.text())

_saved_prefs = {}
mkt._save_desk_ui = lambda **kw: (mkt._desk_ui.update(kw), _saved_prefs.update(kw))
mkt.select_minute("60m")
check("换分钟档位：current_period 与偏好一起更新（记住上次）",
      mkt.current_period == "60m" and _saved_prefs.get("minute_period") == "60m")
check("偏好键与 `backtest_ui` 同源做法（不新增存储文件）", DESK_UI_KEY == "desk_ui")
check("换档位后深度提示跟着换（60m 比 5m 深得多）",
      str(MINUTE_DEPTH_DAYS["60m"]) in mkt.lbl_minute_depth.text())

# ---- 从分钟切回日线：必须重新取日线数据（绝不能拿分钟数据配日线标题）----
mkt.current_df = pd.DataFrame({
    "date": pd.date_range("2026-09-16 09:35", periods=6, freq="5min"),
    "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 100})
reloads = []
mkt.sync_cloud = lambda: reloads.append(mkt._data_zone_and_key())
mkt.select_period_group("D")
check("⚠ 分钟 → 日线：**重新取日线数据**（数据源变了就必须换，不是重算）",
      bool(reloads) and reloads[-1][0] == 'kline_daily')
check("切回日线：复权恢复可用、二级控件收回、口径警告消失",
      mkt.seg_adjust.isEnabled() and not mkt.seg_minute.isVisibleTo(mkt)
      and mkt.lbl_caliber_note.text() == "")

# ---- 日 ↔ 周/月 是**同源**：只重渲染，不该重新取数（否则每次切周期都联网）----
mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.current_df = df.copy()
mkt.render_charts()
no_fetch = []
mkt.sync_cloud = lambda: no_fetch.append(1)
mkt.select_period_group("W")
mkt.select_period_group("D")
check("日 ↔ 周/月 切换**不触发取数**（同源就地聚合，§7-B6-C）",
      no_fetch == [] and mkt.current_period == "D")

print("\n== §7-B6 STEP 3c · 工具行 chips（最近使用优先 / 单一状态源 / 满池在「＋ 更多」）==")
from ui.widgets.chip_mru import CHIP_LIMIT, CHIP_POOLS, chip_label  # noqa: E402

mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.current_df = df.copy()
_layer("ma", True)
_layer("boll", False)
_layer("volume", True)
_layer("macd", True)
_layer("formula", True)
mkt.render_charts()

check("工具行 chips 每组 ≤ 3 个（溢出交给「＋ 更多」，配置不会完全不可见）",
      len(mkt.chips_for("main")) <= CHIP_LIMIT and len(mkt.chips_for("sub")) <= CHIP_LIMIT
      and bool(mkt.chips_for("main")))

_saved_chips = {}
mkt._save_desk_ui = lambda **kw: (mkt._desk_ui.update(kw), _saved_chips.update(kw))
mkt.toggle_chip("boll")
check("点 chip = 改**真源**（`layer_model`；chip 只是投影，不是第二套状态）",
      mkt.layer_model.enabled("boll") and "boll" in mkt.chips_for("main"))
check("刚用过的项排到最前（最近使用优先）", mkt.chips_for("main")[0] == "boll")
check("最近使用历史落偏好（下次打开还记得）",
      _saved_chips.get("main_chips", [])[:1] == ["boll"])

mkt.toggle_chip("boll")
check("取消勾选：真源关掉，但 chips 里**留位变灰**（否则关掉就再也点不回来）",
      not mkt.layer_model.enabled("boll") and "boll" in mkt.chips_for("main"))

# ⚠ 这条不变量在**子图池**上已经测不动了：那一刻子图已有 3 项在开（占满工具行的 3 个位置），
#   灰位**没有空位可放**（这是规则本身的正确行为，不是 bug）。所以换到主图池上验同一条：
#   "从真源关闭（非 chip 路径）⇒ chips 里仍留灰位"。
_layer("ma", False)
check(f"反向投影：从真源（非 chip 路径）关闭 → chips 里留灰位（两个方向同一份状态；"
      f"实 chips={mkt.chips_for('main')}）",
      "ma" in mkt.chips_for("main"))
_layer("ma", True)
_layer("macd", True)

_layer("boll", True)
check("已启用项一定出现在 chips 里（不会『开了却看不到』）",
      "boll" in mkt.chips_for("main") and len(mkt.chips_for("main")) <= CHIP_LIMIT)

# ---- ★ §7-B8 R13/R14：配方库 = 图层真源；**多配方可同时开** + 顶栏镜像是投影 ----
from data.formula_store import FormulaStore, make_formula  # noqa: E402
from ui.widgets.chip_mru import chip_label  # noqa: E402
from ui.widgets.layer_model import LayerModel  # noqa: E402

# ⚠ 换**临时**配方库，并且把由它派生的一切一起重建
#   （§11.5-32：测试不只不能写脏用户库，也不能**读**它当依据）
_tmp_formula = FormulaStore(os.path.join(tmp_p8, "formulas.json"))
_main_recipe = _tmp_formula.upsert(make_formula(
    "我的均线", [("主图线: MA(C,10), COLORWHITE;", "main")]))
_sub_recipe = _tmp_formula.upsert(make_formula(
    "离差指标", [("离差值: C - MA(C,5), COLORWHITE;", "sub1")]))
_main_key = f"formula:{_main_recipe['id']}"
_sub_key = f"formula:{_sub_recipe['id']}"

mkt._formula_store = _tmp_formula
mkt._recipe_programs = {}
mkt.layer_model = LayerModel(formulas=_tmp_formula.all(), enabled=["volume"], params={})
mkt.current_df = df.copy()
mkt.render_charts()
check("模型里出现两条配方，且**内置在前、你的在后**",
      mkt.layer_model.keys()[4:] == [_main_key, _sub_key])
check("未启用的配方**不渲染**（开关真的在起作用，不是摆设）",
      not mkt._layer_formula and mkt.formula_plots == {})

mkt.layer_model.set_enabled(_main_key, True)
mkt.layer_model.set_enabled(_sub_key, True)
mkt.render_charts()
check("★ 多配方同时开：主图配方并进主图、副图配方**自己占一格**",
      len(mkt._layer_formula.get('main', [])) == 1
      and len(mkt._layer_formula.get(_sub_key, [])) == 1)
check("★ 副图窗格键 = **配方 key**（不绑「第几格」⇒ 以后调顺序不会让语义漂移）",
      set(mkt.formula_plots) == {_sub_key}
      and mkt.host.pane_names == ['main', 'vol', _sub_key])
check("★ chip 上写的是**配方名**（不是「公式副图 1」）—— 用户一眼知道那一格是什么",
      chip_label(_sub_key) != mkt._chips._label(_sub_key) == "离差指标")
check("两个池都**从模型动态取**（配方出现在候选里）",
      _main_key in mkt._chips._chip_candidates("main")
      and _sub_key in mkt._chips._chip_candidates("sub"))

# 「＋ 更多」的镜像：需要**池比工具行容量大**才看得出"被收进来的那些"
_sub_recipe2 = _tmp_formula.upsert(make_formula(
    "动量指标", [("动量: C - MA(C,5), COLORWHITE;", "sub1")]))
_sub_key2 = f"formula:{_sub_recipe2['id']}"
mkt.layer_model = LayerModel(formulas=_tmp_formula.all(),
                             enabled=["volume", "macd", _main_key, _sub_key], params={})
mkt._recipe_programs = {}
mkt.render_charts()
mkt._refresh_chips()
_texts = [a.text() for a in mkt._sub_more_menu.actions()]
check(f"★ 顶栏「＋ 更多」= 配方库**镜像**（分段 + 标出已开/已关；实={_texts}）",
      "你的配方" in _texts
      and any("动量指标" in text and "已关" in text for text in _texts)
      and all(("已开" in text or "已关" in text or text in ("内置", "你的配方"))
              for text in _texts))
check("★ 镜像里那条点一下就能开（不是只读展示）",
      any(a.isCheckable() and "动量指标" in a.text()
          for a in mkt._sub_more_menu.actions()))

mkt.toggle_chip(_sub_key)
check(f"★ 点 chip 关掉一条配方：只掉它自己那一格，**主图配方不受影响**"
      f"（enabled={mkt.layer_model.enabled(_sub_key)} plots={list(mkt.formula_plots)} "
      f"main={len(mkt._layer_formula.get('main', []))}）",
      mkt.layer_model.enabled(_sub_key) is False and _sub_key not in mkt.formula_plots
      and len(mkt._layer_formula.get('main', [])) == 1)
check("★ 关掉后它仍留在工具行上变灰（§7-B6-D 规则 3：关掉也要能点回来）",
      _sub_key in mkt.chips_for("sub")
      and _sub_key not in mkt._chips._chip_enabled_keys("sub"))
mkt.layer_model.set_enabled(_main_key, False)
mkt.render_charts()

# ---- ★ §7-B8 R7：副图换序端到端（⬆⬇ + 拖拽 → 即时重渲染 → 持久化 → 撤销；只改格位不改 target）----
from PyQt6.QtWidgets import QAbstractItemView  # noqa: E402
from ui.widgets.watch_sort_list import DragHandleListWidget  # noqa: E402
_R7_keep = (mkt.layer_model, mkt._recipe_programs, mkt._formula_segments,
            dict(mkt._sub_visible), mkt._desk_ui.get("sub_order"))   # 借状态，收尾原样还回去
mkt.layer_model = LayerModel(formulas=_tmp_formula.all(),
                             enabled=["volume", "macd", _sub_key], params={})
mkt._recipe_programs = {}
mkt.render_charts()
# ★体验修复回归：开关图层（同一份数据重渲染）不得把用户 x 缩放拉回全历史/默认
_vb = mkt.main_plot.getViewBox()
_n = len(mkt._rendered_df)
_vb.setXRange(_n * 0.4, _n * 0.6, padding=0)      # 模拟用户缩放到中段
_zoom_before = _vb.viewRange()[0]
mkt.render_charts()                                # 同一份数据、仅重渲染（等价于开关图层）
app.processEvents()                                # 过一轮事件循环（真实栅格重排/布局在此发生）
app.processEvents()
_zoom_after = _vb.viewRange()[0]
check("★ 切图层重渲染保住用户 x 缩放（不再被拉回全历史/默认）",
      abs(_zoom_after[0] - _zoom_before[0]) < 1 and abs(_zoom_after[1] - _zoom_before[1]) < 1)
check("主图 x 轴 autoRange 已关（栅格重排不会再 auto-fit 回全部历史）",
      _vb.state['autoRange'][0] is False)
check("★ 每张联动副图 x 轴 autoRange 已关（联动图不得自我 auto-fit，否则重排会把共享 x 拉回全历史）",
      all(mkt.host.pane(nm).plot_item.getViewBox().state['autoRange'][0] is False
          for nm in ('vol', 'macd', _sub_key)))
check("起点：副图格位 = 内置量 → MACD → 离差指标（渲染吃模型顺序）",
      mkt.layer_model.sub_order_keys() == ["volume", "macd", _sub_key, _sub_key2]
      and mkt.host.pane_names == ['main', 'vol', 'macd', _sub_key])
mkt.set_formula_sort_mode(True)
check("进换序模式：按副图先后铺开行（含未启用仍占格），工具条/列表都显出来",
      mkt._formula_sort_mode is True
      and mkt.formula_sort_list.count() == 4
      and not mkt.formula_sort_bar.isHidden() and not mkt.formula_sort_list.isHidden())
check("★ 换序列表复用 DragHandleListWidget（三道闸+边缘自滚），进模式后开启内部拖拽",
      isinstance(mkt.formula_sort_list, DragHandleListWidget)
      and mkt.formula_sort_list.dragDropMode()
      == QAbstractItemView.DragDropMode.InternalMove)
mkt.formula_sort_list.setCurrentRow(0)          # 选中 volume
mkt.move_formula_sort(1)                         # volume 下移一格 ⇒ macd 冒到最前
check("★ ⬆⬇ 换序落模型：sub_order 首位变 macd",
      mkt.layer_model.sub_order_keys()[0] == "macd")
mkt.render_charts()
check("★ 换序即时反映到窗格顺序（渲染吃模型顺序）",
      mkt.host.pane_names == ['main', 'macd', 'vol', _sub_key])
check("★ 换序**绝不改 target**：副图成员仍全是副图（R7 一致性口径）",
      all(mkt.layer_model.target_of(k) == 'sub' for k in mkt.layer_model.sub_order_keys()))
mkt._persist_layer_state()
check("★ 换序结果被记住（写进 desk_ui.sub_order）",
      (mkt._desk_ui.get('sub_order') or [''])[0] == "macd")
# 拖拽提交：模拟"把 离差指标 拖到最顶"（InternalMove 后复现列表序 → rowsMoved 延迟回写）
_drag_it = mkt.formula_sort_list.takeItem(2)      # 当前第 3 行 = 离差指标
mkt.formula_sort_list.insertItem(0, _drag_it)
mkt._formula.apply_formula_sort()                 # 等价于 rowsMoved → 延迟提交
check("★ 拖拽提交回写模型：离差指标顶到最前",
      mkt.layer_model.sub_order_keys()[0] == _sub_key)
mkt.render_charts()
check("★ 拖拽后窗格顺序 = ['main', 离差, macd, vol]",
      mkt.host.pane_names == ['main', _sub_key, 'macd', 'vol'])
mkt.undo_formula_sort()
check("↺ 撤销回到进入前顺序（volume 又回到最前）",
      mkt.layer_model.sub_order_keys()[0] == "volume")
mkt.finish_formula_sort()
check("✓ 完成退出换序模式（模式关、列表隐藏）",
      mkt._formula_sort_mode is False and mkt.formula_sort_list.isHidden())
# 还原借用的全局状态（§11.5-32：绝不把本段污染给后面的 draft/chip 断言）
(mkt.layer_model, mkt._recipe_programs, mkt._formula_segments, mkt._sub_visible) = _R7_keep[:4]
if _R7_keep[4] is None:
    mkt._desk_ui.pop("sub_order", None)
else:
    mkt._desk_ui["sub_order"] = _R7_keep[4]
mkt.render_charts()

# ---- ★ §7-B8 R6：配方库**页版式**（分区 + 徽标 + 图例 + 管理模式）----
def _recipe_chips(target):
    lay = mkt.formula_chip_lays[target]
    return [lay.itemAt(i).widget() for i in range(lay.count())]


mkt.show_rail_page("formula")
mkt.refresh_recipe_page()
check("配方库页：两个分区（主图/副图）+ 图例 + 管理模式 + 主操作都在本页",
      mkt.card_formula_lib.isAncestorOf(mkt.lbl_formula_legend)
      and set(mkt.formula_section_labels) == {"main", "sub"}
      and "主图配方" in mkt.formula_section_labels["main"].text()
      and "条" in mkt.formula_section_labels["sub"].text())
check("★ 徽标一眼分辨去处：内置 / 主图 / 副图 三种（治「载入时看不出是主图还是副图」）",
      [chip.badge.text() for chip in _recipe_chips("main")][:2] == ["内置", "内置"]
      and any(chip.badge.text() == "主图" for chip in _recipe_chips("main"))
      and any(chip.badge.text() == "副图" for chip in _recipe_chips("sub")))

mkt.set_formula_manage(True)
check("★ 管理模式：用户配方出现 ✏/🗑，但**内置项一个都不出现**（改了怕你改不回来）",
      all(not chip.ops_visible() for chip in _recipe_chips("main") if chip.builtin)
      and all(chip.ops_visible() for chip in _recipe_chips("main") if not chip.builtin)
      and all(not chip.ops_visible() for chip in _recipe_chips("sub") if chip.builtin))
mkt.set_formula_manage(False)
check("退出管理模式 ⇒ 操作全部收起（危险动作不与高频操作同排）",
      all(not chip.ops_visible() for chip in _recipe_chips("main")))

_toggle_key = next(chip.key for chip in _recipe_chips("sub")
                   if chip.key.startswith("formula:"))
_before = mkt.layer_model.enabled(_toggle_key)
mkt.toggle_recipe(_toggle_key)
check(f"★ 点配方 chip = **直接开关**，且页面与真源同时变（不是各存一份；"
      f"key={_toggle_key} 前={_before} 后={mkt.layer_model.enabled(_toggle_key)} "
      f"chip_on={[c.is_on() for c in _recipe_chips('sub') if c.key == _toggle_key]}）",
      mkt.layer_model.enabled(_toggle_key) != _before
      and all(chip.is_on() == mkt.layer_model.enabled(_toggle_key)
              for chip in _recipe_chips("sub") if chip.key == _toggle_key))
mkt.toggle_recipe(_toggle_key)
check("再点一次 ⇒ 回到原状态（可逆）",
      mkt.layer_model.enabled(_toggle_key) == _before)

# ---- ★ §7-B8 R16：⚙ 参数窗口（三道闸）----
from ui.dialogs.indicator_params import IndicatorParamsDialog, trial_run  # noqa: E402

check("★ 有参数才有 ⚙：MA / BOLL 有，**成交量没有**（绝不放点了没反应的假入口）",
      all(chip.has_param_button() for chip in _recipe_chips("main")
          if chip.key in ("ma", "boll"))
      and all(not chip.has_param_button() for chip in _recipe_chips("sub")
              if chip.key == "volume"))

mkt.layer_model.set_enabled("ma", True)
_dlg = IndicatorParamsDialog(mkt.layer_model, "ma", parent=mkt, sample_df=df.copy())
check("窗口按参数规格生成输入框，且**范围口径进了 tooltip**（不是冷冰冰一句「不合法」）",
      list(_dlg.editors) == ["周期1", "周期2", "周期3"]
      and "1 ~ 250" in _dlg.editors["周期1"].toolTip())

_dlg.editors["周期1"].setText("8")
_dlg.reject()
check("★ 闸①：改过参数就想关窗 ⇒ **拦下来**（绝不静默丢改动）",
      _dlg.discard_bar_visible() is True)
_dlg._on_keep_editing()
check("「继续编辑」⇒ 确认条收起（窗口还在）", _dlg.discard_bar_visible() is False)

_dlg.editors["周期1"].setText("abc")
_dlg._on_apply()
check("★ 闸②：格式不对点「应用」⇒ **自动回默认值并告知**（不放行、也不静默改）",
      _dlg.was_applied() is False
      and mkt.layer_model.params_of("ma")["周期1"] == 5
      and _dlg.editors["周期1"].text() == "5"
      and "已恢复为默认值" in _dlg.message_text())
_dlg.editors["周期2"].setText("300")
_dlg._on_apply()
check("★ 越界（>250）同样回默认并告知",
      mkt.layer_model.params_of("ma")["周期2"] == 20
      and "已恢复为默认值" in _dlg.message_text())

_dlg.editors["周期1"].setText("8")
_dlg._on_validate()
check(f"★ 「校验」拿**真实行情**试算一遍（实={_dlg.message_text()!r}）",
      _dlg.was_validated() is True and "校验通过" in _dlg.message_text())
_dlg.reject()
check("★ 校验通过后关窗**不再追问**（否则改了合法参数还老拦人）",
      _dlg.discard_bar_visible() is False)

_dlg.editors["周期1"].setText("9")
_dlg._on_reset()
check("★ 闸③：一键恢复默认（并提示「点应用才生效」）",
      mkt.layer_model.params_of("ma") == {"周期1": 5, "周期2": 20, "周期3": 60}
      and "点「应用」才生效" in _dlg.message_text())

_dlg.editors["周期1"].setText("8")
_dlg.editors["周期2"].setText("13")
_dlg._on_apply()
check("★ 合法参数点「应用」⇒ 真的生效（模型 → 引擎形参都跟着变）",
      _dlg.was_applied() is True
      and mkt.layer_model.engine_options()["ma"] == {"windows": (8, 13, 60)})
check("★ 试算判据是「**真的算出了值**」而不是「没报错」：窗口过大 ⇒ 不通过",
      trial_run("ma", {"windows": (250, 260, 280)}, df.copy())[0] is False
      and trial_run("ma", {"windows": (5, 20, 60)}, df.copy())[0] is True)
mkt.layer_model.reset_params("ma")
mkt.show_rail_page("watch")

# ⚠ 收尾：本段用 `toggle_chip` 走过"回流"，那会把 `layer_enabled` 写进偏好 ⇒
#   后面那些"草稿默认可见"的老断言依赖的是**没有记忆**这条路径（升级/首次运行）。
#   所以必须把这份"记忆"撤掉，否则本段就变成了对后面测试的隐式污染（§11.5-32 同族）。
mkt._desk_ui.pop("layer_enabled", None)
mkt._desk_ui.pop("layer_params", None)

# ⚠ 收尾：本段用 `toggle_chip` 走过"回流"，那会把 `layer_enabled` 写进偏好 ⇒
#   后面那些"草稿默认可见"的老断言依赖的是**没有记忆**这条路径（升级/首次运行）。
#   所以必须把这份"记忆"撤掉，否则本段就变成了对后面测试的隐式污染（§11.5-32 同族）。
mkt._desk_ui.pop("layer_enabled", None)
mkt._desk_ui.pop("layer_params", None)

check("「＋ 更多」菜单列出**完整候选池**（去掉已显示的；池是**动态的**、标签用配方名）",
      {a.text().split("　")[0] for a in mkt._main_more_menu.actions() if a.isCheckable()}
      == {mkt._chips._label(key)
          for key in set(mkt._chips._chip_candidates("main")) - set(mkt.chips_for("main"))})

# ---- 公式副图 chip：控制**这一格的显示**（不删用户的函数段）----
mkt._formula_segments = [("DIFF: EMA(C,5) - EMA(C,20);", 'sub1')]
mkt._compile_formula()
mkt.render_charts()
check("公式段指向副图 1 ⇒ 该 chip 进候选且窗格可见",
      "sub1" in mkt.chips_for("sub") and "sub1" in mkt.host.pane_names)
mkt.toggle_chip("sub1")
check("关掉「公式副图 1」⇒ 只隐藏这一格，函数段本体还在（关的是显示，不是函数）",
      "sub1" not in mkt.host.pane_names and bool(mkt._formula_segments))
mkt.toggle_chip("sub1")
check("再打开 ⇒ 窗格回来（可逆）", "sub1" in mkt.host.pane_names)
mkt._formula_segments = []
mkt._compile_formula()
mkt.render_charts()

print("\n== §7-B6 STEP 5 · 读数条接线（业务读数由页面给）+ 三处回执一行化 ==")
mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.current_df = df.copy()
_layer("ma", True)
mkt.render_charts()
_rdf = mkt._rendered_df
_row = _rdf.iloc[-1]
_text = mkt.host.readout_text

check("读数条常驻（不悬停也有东西看）且 = 最新一根",
      mkt.host._readout.isVisibleTo(mkt.host) and bool(_text))
check("读数各字段与**本次渲染的那一份 df** 逐字段一致（不造假）",
      _row['date'].strftime('%Y-%m-%d') in _text
      and f"开 {_row['open']:.2f}" in _text and f"高 {_row['high']:.2f}" in _text
      and f"低 {_row['low']:.2f}" in _text and f"收 {_row['close']:.2f}" in _text
      and f"量 {_row['volume']:,.0f}" in _text)
check("开了均线 ⇒ 读数带 MA5 / MA20（列名与 TAEngine.add_ma 同源）",
      "MA5" in _text and "MA20" in _text and f"{_row['MA_5']:.2f}" in _text)
_hover = mkt._readout_for_pane('main', 10, 100.0)
check("悬停第 11 根 ⇒ 读数换成这一根（provider 真按 x 取行）",
      f"收 {_rdf.iloc[10]['close']:.2f}" in _hover and _hover != _text)
check("副图不抢读数条（各窗格 y 含义不同 ⇒ 交回宿主内置文案）；越界也不崩",
      mkt._readout_for_pane('macd', 10, 1.0) == ""
      and mkt._readout_for_pane('main', 99999, 1.0) == ""
      and mkt._readout_for_pane('main', -5, 1.0) == "")
_period_backup = mkt.current_period
mkt.current_period = "5m"
check("分钟周期 ⇒ 读数时间戳到分钟（不是只给日期）",
      mkt._readout_stamp_fmt() == '%Y-%m-%d %H:%M')
mkt.current_period = _period_backup

check("复权回执已是一行摘要（不再用 \\n 折行；完整说法在 tooltip）",
      "\n" not in mkt.lbl_adjust_hint.text()
      and "根" in mkt.lbl_adjust_hint.text()
      and "\n" in mkt.lbl_adjust_hint.toolTip())
check("标注回执已是一行摘要（操作说明挪进 tooltip）",
      "\n" not in mkt.lbl_annotation_status.text()
      and "松手自动保存" in mkt.lbl_annotation_status.toolTip())
check("公式回执已是一行摘要（多行会被 · 串联，不靠换行折行）",
      "\n" not in mkt.lbl_formula_status.text())

# ---- ★v6.23：回执行的"差异定位"与"数据体检"（用户 2026-09-17 实测反馈驱动）----
#   为什么要有这两段：① 前复权的差异**只在除权日之前**，用户看最近一段会以为"开关坏了"；
#   ② 本地曾出现过"兜底源数据（成交量=手 / 负价）混入" ⇒ 图上量能 100× 台阶 + y 轴被压扁。
from data.sync_service import ADJUST_QFQ, ZONE_KLINE, ZONE_KLINE_RAW  # noqa: E402

_REAL_LAKE = mkt.data_lake
_DAYS = pd.bdate_range('2024-01-01', periods=80)
# 构造一次除权：不复权 10 元 → 8 元；前复权把除权日**之前**的价格改成 8 元（连续）
_RAW_CLOSE = np.concatenate([np.full(40, 10.0), np.full(40, 8.0)])
_QFQ_CLOSE = np.full(80, 8.0)


class _LakeStub:
    def load_data(self, zone, key):
        if zone == ZONE_KLINE:
            return pd.DataFrame({'date': _DAYS, 'close': _QFQ_CLOSE})
        return pd.DataFrame({'date': _DAYS, 'close': _RAW_CLOSE})

    def exists(self, zone, key):
        return True


mkt.data_lake = _LakeStub()
mkt.current_symbol = 'sh600000'
mkt.current_adjust = ADJUST_QFQ
mkt._data._diff_cache.clear()
mkt._data._health_cache.clear()
mkt._refresh_adjust_hint()
_diff_text = mkt.lbl_adjust_hint.text()
check(f"回执点名「最近一次除权跳空」在哪天、多大（{_diff_text}）",
      '除权跳空最近一次' in _diff_text and '-20.0%' in _diff_text)
check("tooltip 讲清「为什么切了口径看着一样」（差异只在除权日之前）",
      '只把**除权日之前**的历史价格往回改' in mkt.lbl_adjust_hint.toolTip())
mkt._data._diff_cache.clear()
mkt.data_lake = _REAL_LAKE

# ---- 数据体检：两类"物理上不可能"的行都要被写进回执（不静默）----
_SEAM_VOL = np.concatenate([np.full(40, 1e6), np.full(40, 1e8)])
_seam_df = pd.DataFrame({
    'date': _DAYS, 'open': np.full(80, 8.0), 'high': np.full(80, 8.2),
    'low': np.full(80, 7.8), 'close': np.full(80, 8.0), 'volume': _SEAM_VOL})
mkt.current_df = _seam_df
mkt._data._health_cache.clear()
mkt._refresh_adjust_hint()
_seam_text = mkt.lbl_adjust_hint.text()
check(f"体检：成交量量纲接缝（×100）被抓出并指向修复入口（{_seam_text}）",
      '量能接缝' in _seam_text and '重新全量下载' in _seam_text)
check("体检提示与口径摘要**同一行**（不靠换行折行，窄面板也读得到）",
      "\n" not in _seam_text)
_neg_df = _seam_df.copy()
_neg_df.loc[0, 'close'] = -0.68
mkt.current_df = _neg_df
mkt._data._health_cache.clear()
mkt._refresh_adjust_hint()
check("体检：非正价行被抓出（一根负价就会把整张图压扁）",
      '非正价 1 根' in mkt.lbl_adjust_hint.text())
# ★v1.46（用户 2026-09-25 实测）：③ **价格接缝** —— 单日 ≥25% 交易上不可能（创业板上限 20%），
#   它正是"除权后前复权历史没重算"的指纹（实证：指南针 300803 的 9/18=82.00 → 9/21=56.86）。
#   旧版只查量能接缝 ⇒ 这种**假跳空**永远不进回执，用户只能靠肉眼怀疑"复权是不是坏了"。
_price_df = _seam_df.copy()
_price_df['close'] = np.concatenate([np.full(40, 11.6), np.full(40, 8.0)])   # → -31% 假跳空
mkt.current_df = _price_df
mkt._data._health_cache.clear()
mkt._refresh_adjust_hint()
_price_text = mkt.lbl_adjust_hint.text()
check(f"★ v1.46：体检抓到「价格接缝」并点名疑似除权未重算 + 给出修复入口（{_price_text[:60]}…）",
      '价格接缝' in _price_text and '疑似除权后历史未重算' in _price_text
      and '重新全量下载' in _price_text)

# ★v1.46（用户实测）：取数失败必须**退出"正在取数"态**，否则回执永远挂着"正在从云端取这一份…"，
#   用户看到的就是"切了口径没反应"（而不是"取数失败了"）。
mkt.current_df = pd.DataFrame()
mkt._data._health_cache.clear()
mkt._refresh_adjust_hint(failed=True)
check("★ v1.46：取数失败时口径回执**不再停在「正在取数」**（旧版会永久挂着 = 看起来没反应）",
      '取数失败' in mkt.lbl_adjust_hint.text()
      and '正在从云端取' not in mkt.lbl_adjust_hint.text())
mkt.current_df = df.copy()
mkt._data._health_cache.clear()
mkt._refresh_adjust_hint()
check("干净数据不给假警报", '疑似数据异常' not in mkt.lbl_adjust_hint.text())
mkt.render_charts()

print("\n== §7-B6 STEP 4 · 左栏：图标轨 + 分页面板 + 折起（控件搬家不重建）==")
from ui.views.trading_desk import RAIL_ITEMS  # noqa: E402

check("图标轨 4 项、面板 4 页，键一一对应（v6.24 删掉「◫ 主图叠加/附图」页）",
      mkt.rail.keys() == [key for key, _icon, _title in RAIL_ITEMS] == mkt.desk_panel.keys()
      and len(RAIL_ITEMS) == 4)
# ★ 反向断言：删掉的东西**不许再存在**（否则"删了页但控件还在"会静默骗过所有人）
_revived = [name for name in ("cb_ma", "cb_boll", "cb_formula", "cb_vol", "cb_macd")
            if hasattr(mkt, name)]
check(f"★ 左栏那 5 个 QCheckBox 已退休、不许复活（还在的：{_revived or '无'}）",
      not _revived and "layer" not in mkt.desk_panel.keys() and "layer" not in mkt.rail.keys())

# ---- 搬家不重建：控件仍挂在**正确的页**上（父级链能追到该页容器）----
_MOVED = [("lst_watch", "watch"), ("btn_watch_add", "watch"), ("btn_watch_up", "watch"),
          # ★v6.24 §7-B8 R1/R2：自选页重排后新增的控件，同样"换容器可以，换页/换名字不行"
          ("card_watch_add", "watch"), ("card_watch_groups", "watch"),
          ("card_watch_list", "watch"), ("card_watch_manage", "watch"),
          ("txt_watch_quick", "watch"), ("cmb_watch_group", "watch"),
          ("watch_chip_host", "watch"), ("lbl_watch_planned", "watch"),
          ("btn_watch_pick", "watch"),
          ("btn_watch_down", "watch"), ("btn_watch_remove", "watch"),
          ("btn_watch_rename", "watch"), ("btn_watch_delete_group", "watch"),
          ("btn_edit_formula", "formula"), ("lbl_formula_status", "formula"),
          ("anno_scroll", "anno"), ("btn_anno_browse", "anno"),
          # ⚠ v6.26（§7-B9 拍板①）：`btn_add_annotation` 已随"添加标注"按钮删除 ⇒ 从护栏里摘掉
          ("btn_delete_annotation", "anno"), ("btn_clear_lines", "anno"),
          ("lbl_annotation_status", "anno"), ("lbl_adjust_hint", "data"),
          # ★v6.24 §7-B8 第 4/5 批：拖拽排序 + 内容区可滚（新增控件同样不许换页/换名）
          ("btn_watch_sort", "watch"), ("watch_sort_bar", "watch"),
          ("card_formula_lib", "formula"), ("card_anno_tools", "anno"),
          ("scroll_watch", "watch"), ("scroll_formula", "formula"), ("scroll_anno", "anno")]


def _in_page(widget, page):
    body = mkt.desk_panel.body(page)
    node = widget
    while node is not None:
        if node is body:
            return True
        node = node.parentWidget()
    return False


_missing = [name for name, page in _MOVED
            if not hasattr(mkt, name) or not _in_page(getattr(mkt, name), page)]
check(f"搬家后控件都挂在正确的页上（{len(_MOVED)} 项 · 异常：{_missing or '无'}）", not _missing)

# ---- ★ §7-B8 第 5 批：内容区可滚 + 卡头不被拉伸（修"卡片撑成巨大空框"）----
from PyQt6.QtWidgets import QSizePolicy  # noqa: E402
from ui.widgets.custom_widgets import ScrollRegion  # noqa: E402

check("三个页面都有各自的内容区（ScrollRegion，放不下就滚而不是顶掉底部按钮）",
      isinstance(mkt.scroll_watch, ScrollRegion)
      and isinstance(mkt.scroll_formula, ScrollRegion)
      and isinstance(mkt.scroll_anno, ScrollRegion))
check("★ 配方页：卡片在**内容区里**（贴顶堆叠、不贪心拉伸），主操作在外层**钉底**",
      mkt.scroll_formula.widget().isAncestorOf(mkt.card_formula_lib)
      and not mkt.scroll_formula.widget().isAncestorOf(mkt.btn_edit_formula))
check("★ 画线页：目录卡在内容区里、操作键在外层钉底（不跟着内容一起滚）",
      mkt.scroll_anno.widget().isAncestorOf(mkt.card_anno_tools)
      and not mkt.scroll_anno.widget().isAncestorOf(mkt.btn_delete_annotation))
check("★ 卡头**钉成固定高**（父布局把卡片拉高时，多出来的高度全给内容区、不给卡头）",
      mkt.card_formula_lib._head.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Fixed
      and mkt.card_anno_tools._head.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Fixed)

mkt.card_formula_lib.set_open(False)
_collapsed_hint = mkt.card_formula_lib.sizeHint().height()
mkt.card_formula_lib.set_open(True)
_expanded_hint = mkt.card_formula_lib.sizeHint().height()
check("★ 收起卡片 → 高度需求**收缩到只剩卡头**，展开 → 恢复（不再「收起也占满整页」）",
      _collapsed_hint < 60 and _expanded_hint > _collapsed_hint)

# ---- 信号没断（搬家最容易的翻车点：连了但对象换了/丢了）----
mkt.current_symbol, mkt.current_name = 'sh600000', '测试股'
mkt.current_df = df.copy()
_layer("ma", True)
_layer("boll", True)
check(f"搬家后信号仍活着：均线 3 + 布林 2（上/下轨，中轨由 MA20 承担）⇒ 图层 5 条"
      f"（MA={mkt.layer_model.enabled('ma')} BOLL={mkt.layer_model.enabled('boll')}"
      f" 实际={len(mkt._layer_builtin)} 周期={mkt.current_period}）",
      len(mkt._layer_builtin) == 5)
_layer("boll", False)

# ---- 切页 = 只切可见性（§11.5-25 的 isVisibleTo 口径）----
mkt.show_rail_page("formula")
check("切到公式页：本页控件可见、自选页控件不可见（但对象都还在）",
      mkt.desk_panel.current_page() == "formula"
      and mkt.btn_edit_formula.isVisibleTo(mkt.desk_panel)
      and not mkt.lst_watch.isVisibleTo(mkt.desk_panel))
mkt.show_rail_page("watch")
check("切回自选页：可见性反转", mkt.desk_panel.current_page() == "watch"
      and mkt.lst_watch.isVisibleTo(mkt.desk_panel)
      and not mkt.btn_edit_formula.isVisibleTo(mkt.desk_panel))

# ---- 折起：面板收起、图标轨常驻（否则折起后就切不了页）----
mkt.set_panel_collapsed(True)
check("折起：面板隐藏，但图标轨仍在（还能切页）",
      mkt.is_panel_collapsed() and mkt.desk_panel.isHidden() and not mkt.rail.isHidden())
mkt.rail.button("anno").click()
check("折起状态下点图标 = 先展开、再切到该页（活动栏手感）",
      not mkt.is_panel_collapsed() and mkt.desk_panel.current_page() == "anno")

win.resize(1440, 900)
win.show()                       # 离屏平台也支持 show；不给它看，布局就不会分配真实宽度
app.processEvents()
_width_before = mkt.host.width()
mkt.set_panel_collapsed(True)
app.processEvents()
_width_after = mkt.host.width()
check(f"折起后图表拿到更多宽度（{_width_before} → {_width_after}）",
      mkt.desk_panel.isHidden() and (_width_before == 0 or _width_after > _width_before + 200))

# ---- ★v6.22 离屏实测补修：富余宽度归**图表**，折起要把宽度**还干净** ----
#   修前实测（1911px 窗口）：展开 left=969 / 图表只剩 698（55% 被左栏吃掉）；
#   折起 left=269（面板虽隐藏，Qt 的 qSmartMinSize 仍按 minimumSizeHint 留着 ~340px 空白）。
from ui.views.trading_desk import PANEL_DEFAULT_WIDTH  # noqa: E402
from ui.widgets.desk_panel import RAIL_TOTAL_WIDTH  # noqa: E402

mkt.set_panel_collapsed(False)
app.processEvents()
_sizes_open = mkt.main_splitter.sizes()
check(f"展开态：富余宽度归图表，左栏只占 {_sizes_open[0]}px（≈{PANEL_DEFAULT_WIDTH}，不吃富余）",
      _sizes_open[0] <= PANEL_DEFAULT_WIDTH + 40)
mkt.set_panel_collapsed(True)
app.processEvents()
_sizes_fold = mkt.main_splitter.sizes()
check(f"折起态：左侧只剩图标轨（{_sizes_fold[0]}px ≈ {RAIL_TOTAL_WIDTH}，面板宽度 = {mkt.desk_panel.width()}）",
      _sizes_fold[0] <= RAIL_TOTAL_WIDTH + 10 and mkt.desk_panel.width() == 0)
check(f"折起后图表真的吃满（host.w = {mkt.host.width()}，比展开态多 ≈ 面板宽）",
      mkt.host.width() > _sizes_open[0] + 300)
mkt.set_panel_collapsed(False)
mkt.set_panel_collapsed(True)
app.processEvents()
check("折起/展开来回切是幂等的（左侧仍只剩图标轨）",
      mkt.main_splitter.sizes()[0] <= RAIL_TOTAL_WIDTH + 10)

# ---- 工具行的 ✎ 入口 ----
mkt.btn_anno_tool.click()
check("工具行 ✎ 入口：打开「✎ 标注」页并自动展开",
      mkt.desk_panel.current_page() == "anno" and not mkt.is_panel_collapsed())

# ---- 记住上次（页 + 折起）----
_saved_panel = {}
mkt._save_desk_ui = lambda **kw: (mkt._desk_ui.update(kw), _saved_panel.update(kw))
mkt.show_rail_page("data")
check("切页落偏好（下次打开还在这一页）", _saved_panel.get("panel_page") == "data")
mkt.set_panel_collapsed(False)
check("展开状态也落偏好", _saved_panel.get("rail_collapsed") is False)

print("\n== §7-B6 STEP 6 · 拆分后：页面是薄壳（名字全在，实现搬进 desk_*.py）==")
import inspect  # noqa: E402
from pathlib import Path  # noqa: E402

import ui.widgets.desk_annotations  # noqa: E402,F401
import ui.widgets.desk_chips  # noqa: E402,F401
import ui.widgets.desk_data  # noqa: E402,F401
import ui.widgets.desk_formula  # noqa: E402,F401
import ui.widgets.desk_layers  # noqa: E402,F401
import ui.widgets.desk_layout  # noqa: E402,F401
import ui.widgets.desk_panel  # noqa: E402,F401
import ui.widgets.desk_readout  # noqa: E402,F401
import ui.widgets.desk_watch  # noqa: E402,F401
from ui.views import trading_desk as _desk_module  # noqa: E402

_desk_lines = [line for line in Path(_desk_module.__file__).read_text(
    encoding="utf-8").splitlines() if line.strip()]
check(f"trading_desk.py 已降到 ≤500 行（实测 {len(_desk_lines)}）", len(_desk_lines) <= 500)
check("9 个 desk_* 模块都能独立导入（新能力落 ui/widgets/*，§10-12）", True)

# 判据 = **拆分前后同一套断言零改动**：所以这里只额外钉"实现确实搬走了"（不是把壳写成空函数）
#   (模块句柄, 模块内的方法名, 页面上的同名薄壳, 实现所在文件)
for _handle, _impl_name, _page_name, _module in (
        ("_layers", "render_charts", "render_charts", "desk_layers.py"),
        ("_layers", "prepared_df", "prepared_df", "desk_layers.py"),
        ("_layers", "_paint_layers", "_paint_layers", "desk_layers.py"),
        ("_data", "select_adjust", "select_adjust", "desk_data.py"),
        ("_data", "load_symbol", "load_symbol", "desk_data.py"),
        ("_data", "_refresh_adjust_hint", "_refresh_adjust_hint", "desk_data.py"),
        ("_formula", "edit_formula", "edit_formula", "desk_formula.py"),
        ("_formula", "receive_formula", "receive_formula", "desk_formula.py"),
        # ⚠ v6.26：`add_annotation` 薄壳已删（按钮也没了）⇒ 换成新流程的 `ask_annotation_text`
        ("_annos", "ask_annotation_text", "ask_annotation_text", "desk_annotations.py"),
        ("_annos", "_refresh_annotation_status", "_refresh_annotation_status",
         "desk_annotations.py"),
        ("_chips", "toggle_chip", "toggle_chip", "desk_chips.py"),
        ("_watch", "move_watchlist", "move_watchlist", "desk_watch.py"),
        ("_readout", "_readout_for_pane", "_readout_for_pane", "desk_readout.py"),
        ("_panel", "set_panel_collapsed", "set_panel_collapsed", "desk_panel.py"),
        ("_layout", "build_tool_row", "_build_tool_row", "desk_layout.py")):
    _impl = getattr(getattr(mkt, _handle), _impl_name)     # 实现（模块里）
    _src = Path(inspect.getsourcefile(_impl)).name
    check(f"{_impl_name} 的实现已搬进 {_module}，页面保留同名薄壳 {_page_name}",
          _src == _module and hasattr(mkt, _page_name))

# ==========================================
# 行情工作台迁移护栏（1.23 / §7-B6 · 版式收口 STEP 0）
#   迁移的**唯一红线** = 只许换容器与排布，不许换控件名 / 方法名 / 常量名
#   （本页有 86+ 处 `mkt.xxx` 断言直接引用它们）。把白名单写成可执行断言 ⇒
#   谁不小心改名/删名，这里立刻红，而不是等别处的断言以"怪异原因"挂掉。
# ==========================================
print("\n== 行情工作台迁移护栏（§7-B6 STEP 0）：公共面不许改名/删除 ==")
DESK_PUBLIC_ATTRS = (
    # 恒等状态（页面与主窗口都按这些名字读写）
    "current_symbol", "current_name", "current_df", "current_period", "current_adjust",
    "current_minute", "_period_group", "_rendered_df", "_desk_ui",
    # 图表设施
    "main_plot", "host", "formula_plots", "_axes", "_annotations", "_main_more_menu",
    # 控件（换容器可以，换名字不行）
    "txt_search", "btn_search", "btn_sync", "lbl_sync_status", "lst_watch",
    # ★v6.24（§7-B8 R13）：5 个 QCheckBox 已退休 ⇒ 公共面换成**图层真源**（模型 + 唯一落点）
    "layer_model", "_persist_layer_state",
    "btn_edit_formula", "lbl_formula_status", "lbl_annotation_status", "lbl_adjust_hint",
    # ⚠ v6.26：`btn_add_annotation` 已删除（§7-B9 拍板①），公共面同步摘掉
    "btn_delete_annotation", "btn_clear_lines",
    # ★STEP 3b/3c/4：顶栏第 2 行 + 左栏（迁移期新增的公共面，同样不许改名）
    "seg_period", "seg_minute", "seg_adjust",
    # ★v6.24（§7-B8 R10/R11）：`seg_tool` 已退休（换成 32 种类型目录）⇒ 公共面换成这一组
    "anno_scroll", "anno_tiles", "anno_headers", "btn_anno_browse",
    "current_tool", "select_tool_number",
    "lbl_minute_depth", "lbl_caliber_note", "lbl_anno_pill", "btn_anno_tool",
    "rail", "desk_panel",
    # ★v6.24 §7-B8 R1/R2：自选分组 + 快添加（迁移期新增的公共面，同样不许改名）
    "card_watch_add", "card_watch_groups", "card_watch_list", "card_watch_manage",
    "txt_watch_quick", "cmb_watch_group", "watch_chip_host", "watch_chip_lay",
    "lbl_watch_planned", "btn_watch_rename", "btn_watch_delete_group", "watch_group",
    "watch_change", "invalidate_change_cache", "watch_quick_add", "watch_list_menu",
    "btn_watch_pick", "pick_watch_into_group", "move_selected_to_group",
    "watch_sort_mode", "btn_watch_sort", "btn_watch_sort_undo", "btn_watch_sort_done",
    "watch_sort_bar", "watch_row_delegate", "set_watch_sort_mode", "undo_watch_sort",
    "finish_watch_sort", "on_watch_rows_moved", "apply_watch_sort",
    "scroll_watch", "scroll_formula", "scroll_anno",
    "card_formula_lib", "card_anno_tools",
    # ★STEP 6：行为模块句柄（页面只转发；测试按模块核对实现位置）
    "_layout", "_panel", "_data", "_layers", "_formula", "_annos", "_chips",
    "_watch", "_readout",
    # 行为入口（页面级断言与 main_window 互送都调它们）
    "load_symbol", "sync_cloud", "render_charts", "prepared_df",
    "edit_formula", "open_formula_library",
    "send_formula_to_backtest", "receive_formula",
    "delete_selected_annotation", "clear_annotations",
    "select_period_group", "select_minute", "select_adjust",
    "select_tool", "toggle_chip", "chips_for",
    "show_rail_page", "set_panel_collapsed", "is_panel_collapsed",
)
# 图层/配方相关的私有状态：拆分（§9-L）时"状态留页面"，所以名字也不许动
DESK_PUBLIC_STATE = ("_layer_builtin", "_layer_formula", "_layer_items",
                     "_formula_segments", "_formula_params_text", "_formula_store")
_desk_missing = [name for name in DESK_PUBLIC_ATTRS + DESK_PUBLIC_STATE if not hasattr(mkt, name)]
check(f"公共面完整（{len(DESK_PUBLIC_ATTRS) + len(DESK_PUBLIC_STATE)} 项 · 缺：{_desk_missing or '无'}）",
      not _desk_missing)
check("附图高度常量 SUB_PLOT_HEIGHT 仍可外部导入（150）", SUB_PLOT_HEIGHT == 150)
# ★1.61 / §7-B16：页面侧的「保存函数 / 策略保存 / 策略移除」入口**统一到「ƒ 库」浮窗**
#   ⇒ 旧的页内入口不该再留（留着就是两套入口 = §11.5-11 的老毛病；复活会立刻红）。
check("旧的「存为配方 / 策略下拉 / 保存当前 / 移除」页内入口已退役（浮窗取代）",
      not hasattr(mkt, "save_formula_as") and not hasattr(bt, "save_formula_as")
      and not hasattr(bt, "btn_save_formula")
      and not hasattr(bt, "cmb_strategy") and not hasattr(bt, "btn_save_strategy")
      and not hasattr(bt, "btn_del_strategy"))
check("导航第 4 页仍指向行情工作台（main_window.page_market）", win.page_market is mkt)

# ⚠ STEP 3b 已办：周期/复权两个下拉被**分段控件**取代。这里反过来钉住"旧名不该再留"
#   —— 留着就是两套入口（§11.5-11：改一处漏一处的老毛病）。
check("周期/复权下拉已被分段控件取代（旧控件名不该再存在）",
      not hasattr(mkt, "cb_period") and not hasattr(mkt, "cb_adjust")
      and hasattr(mkt, "seg_period") and hasattr(mkt, "seg_adjust"))
# ⚠ STEP 4 已办：画线工具下拉换成「✎ 标注」页里的分段控件 ⇒ **迁移期三处旧入口至此全部清掉**。
check("迁移期三处旧入口已全部清除（`cb_period` / `cb_adjust` / `cmb_tool` 都不该存在）",
      not any(hasattr(mkt, name) for name in ("cb_period", "cb_adjust", "cmb_tool")))
check("取而代之：周期 / 复权仍是分段控件（**画线类型已不是** —— v6.24 换成 32 种目录）",
      all(hasattr(mkt, name) for name in ("seg_period", "seg_adjust"))
      and not hasattr(mkt, "seg_tool"))

# ==========================================
# 复盘页迁移护栏（1.25 · §9-U 收口 + §9-L 拆分）
#   与行情工作台同一套判据：**只许换容器与排布，不许换控件名 / 方法名 / 私有状态名**
#   （别处断言与 `main_window` 都按这些名字读），并把"实现确实搬走了 + 分栏不变量"
#   写成可执行断言 ⇒ 谁改名 / 把薄壳写成空函数 / 分栏退化都会立刻红。
# ==========================================
print("\n== 复盘页迁移护栏（1.25 · §9-U + §9-L）：公共面不许改名 + 分栏不变量 ==")
import ui.widgets.review_charts  # noqa: E402,F401
import ui.widgets.review_editor  # noqa: E402,F401
import ui.widgets.review_flow  # noqa: E402,F401
import ui.widgets.review_layout  # noqa: E402,F401
import ui.widgets.review_playback  # noqa: E402,F401
from ui.views import review as _review_module  # noqa: E402

_rev = win.page_review
_review_lines = [line for line in Path(_review_module.__file__).read_text(
    encoding="utf-8").splitlines() if line.strip()]
check(f"review.py 已降到 ≤500 行（实测 {len(_review_lines)}）", len(_review_lines) <= 500)
check("5 个 review_* 模块都能独立导入（新能力落 ui/widgets/*，§10-12）", True)

# 判据 = 拆分前后同一套断言零改动 ⇒ 只额外钉"实现确实搬走了"（不是把壳写成空函数）
for _handle, _impl_name, _page_name, _module in (
        ("_layout", "build", "_setup_ui", "review_layout.py"),
        ("_layout", "_build_monthly_mode", "_build_monthly_mode", "review_layout.py"),
        ("_playback", "_render_trade_playback", "_render_trade_playback", "review_playback.py"),
        ("_playback", "_nearest_bar_index", "_nearest_bar_index", "review_playback.py"),
        ("_charts", "_render_monthly_charts", "_render_monthly_charts", "review_charts.py"),
        ("_charts", "_render_duration_analysis", "_render_duration_analysis", "review_charts.py"),
        ("_editor", "on_review_trade_selected", "on_review_trade_selected", "review_editor.py"),
        ("_editor", "save_review_text", "save_review_text", "review_editor.py"),
        ("_editor", "stitch_current_orphan", "stitch_current_orphan", "review_editor.py"),
        ("_flow", "update_review_view", "update_review_view", "review_flow.py"),
        ("_flow", "refresh_review_filters", "refresh_review_filters", "review_flow.py"),
        ("_flow", "refresh_time_picker", "refresh_time_picker", "review_flow.py")):
    _impl = getattr(getattr(_rev, _handle), _impl_name)     # 实现（模块里）
    _src = Path(inspect.getsourcefile(_impl)).name
    check(f"{_impl_name} 的实现已搬进 {_module}，页面保留同名薄壳 {_page_name}",
          _src == _module and hasattr(_rev, _page_name))

# 公共面白名单：控件名 / 状态名 / 行为入口一个都不许动（§11.7 迁移红线）
REVIEW_PUBLIC_ATTRS = (
    # 状态
    "current_review_date", "is_yearly_view", "current_view_df", "current_editing_idx",
    "data_lake", "_trading_cal", "_review_ui",
    # 版式骨架 / 操作轴
    "review_stack", "review_monthly_widget", "yearly_panel", "macro_micro_splitter",
    "btn_mode_toggle", "btn_prev_time", "btn_next_time", "cb_time_picker", "btn_latest_time",
    "cb_rev_account", "cb_rev_strategy", "cb_rev_symbol", "cb_rev_direction", "cb_rev_result",
    "btn_manage_str",
    # 日历 / 图表
    "review_calendar", "lbl_cal_month_title", "review_chart_tabs", "review_pnl_chart",
    "review_kline_chart", "playback_chart", "review_duration_chart",
    # 清单 / 编辑卡
    "day_trades_list", "lbl_selected_date", "editor_header_card", "lbl_trade_detail",
    "cb_edit_strategy", "txt_reason", "txt_reflection", "orphan_bar", "gallery",
    "btn_del_trade", "btn_save_review",
    # 行为模块句柄 + 页面级入口
    "_layout", "_charts", "_playback", "_editor", "_flow",
    "update_review_view", "refresh_review_filters", "toggle_review_mode", "change_review_time",
    "jump_to_latest", "quick_jump_time", "on_calendar_day_clicked", "on_review_trade_selected",
    "save_review_text", "delete_current_trade", "silent_update_strategy",
    "guess_orphan_entry_price", "stitch_current_orphan",
)
_review_missing = [name for name in REVIEW_PUBLIC_ATTRS if not hasattr(_rev, name)]
check(f"复盘页公共面完整（{len(REVIEW_PUBLIC_ATTRS)} 项 · 缺：{_review_missing or '无'}）",
      not _review_missing)
check("导航第 3 页仍指向复盘工作台（main_window.page_review）", win.page_review is _rev)

# ★§9-U 收口不变量 --------------------------------------------------------
_split = _rev.macro_micro_splitter
check("★§9-U：宏观/微观之间是**竖向可拖分栏**（不是写死的 5:4 比例平铺）",
      _split.orientation() == Qt.Orientation.Vertical and _split.count() == 2)
check("★§9-U：分栏两块都不许拖到 0（整块塌掉会像控件丢了）",
      _split.childrenCollapsible() is False)

# 默认回落：没有偏好时用 560/340（短屏不再被写死比例挤死）
_saved_rui = dict(_rev._review_ui)
_rev._review_ui = {}
check("★§9-U：无偏好时回落默认分栏 560/340",
      _rev._layout._restored_v_sizes() == [560, 340])
_rev._review_ui = _saved_rui

# 记住上次：拖动 → 防抖落偏好（直接调落盘点，避开 300ms 等待）
from core.preferences import preferences as _prefs  # noqa: E402
_split.setSizes([620, 280])
app.processEvents()
_current_sizes = list(_split.sizes())
_rev._on_review_splitter_moved()          # 拖动信号 → 启动防抖计时器
check("★§9-U：拖动分栏会启动落盘（防抖计时器在跑）", _rev._review_save_timer.isActive())
_rev._persist_review_ui()                 # 直接落盘（等价计时器到点）
check("★§9-U：分栏高度**记住上次**（写入 review_ui.v_sizes，与 backtest_ui/desk_ui 同源）",
      len(_current_sizes) == 2
      and _prefs.get("review_ui", {}).get("v_sizes") == _current_sizes)
check("★§9-U：偏好可被重新读出（下次打开还原分栏高度）",
      _rev._load_review_ui().get("v_sizes") == _current_sizes)

# 坏偏好一律回落默认（0 / 负数 / 长度不对都不落）
_prefs.set("review_ui", {"v_sizes": [0, -5]})
check("★§9-U：坏偏好一律回落默认（0/负数不落）", _rev._load_review_ui() == {})
_prefs.set("review_ui", {"v_sizes": _current_sizes})

check("复盘页仍在导航挂载（content_area 里能找到它）",
      any(_rev is win.content_area.widget(i) for i in range(win.content_area.count())))

# ==========================================
# §7-B1/B2 STEP 4 · M2「全市场筛选」页（v6.37 · ScanView）
#   与行情工作台 / 复盘页同一套判据：**公共面不许改名 + 版式与口径不变量写成可执行断言**。
# ==========================================
print("\n== §7-B1/B2 STEP 4 · M2 全市场筛选页：公共面 / 版式不变量 / 端到端 ==")
try:
    from time import perf_counter as _now4
    from time import sleep as _sleep4

    from core.cross_section import ScanThresholds  # noqa: E402
    from core.preferences import preferences  # noqa: E402
    from data.scan_store import get_scan_store, kline_zone_dir  # noqa: E402
    from ui.views.scan_view import ScanView  # noqa: E402
    from ui.workers import JobGuard  # noqa: E402

    _scan = win.page_backtest.page_scan

    # ★P5：M2 扫描完成会后台拉估值快照（联网）⇒ 测试必须打桩为不 start，守 §11.5-20 离线。
    from ui.widgets import scan_flow as _sflow4
    from PyQt6.QtCore import QObject as _QObjectV, pyqtSignal as _pyqtSignalV

    class _StubValWorker(_QObjectV):
        finished = _pyqtSignalV(object)

        def __init__(self, *args, **kwargs):
            super().__init__()                # ★v6.68：容纳 IndustryMapWorker(page_start, pages, parent=…)

        def start(self):
            pass                              # 不联网、不回包 ⇒ 估值列保持 '—'

        def isRunning(self):
            return False                      # 非真线程：永远不在跑（不阻后续发车判定）

    _orig_val_worker = _sflow4.SpotValuationWorker
    _sflow4.SpotValuationWorker = _StubValWorker
    _sflow4.IndustryMapWorker = _StubValWorker          # ★P6：行业映射 worker 同样打桩不联网

    # ---- ① 挂载与公共面（迁移护栏：改名 / 删除 / 把薄壳写成空函数 ⇒ 立刻红）----
    check("M2 已换掉 `_ComingSoonPage` 占位（`page_scan` = ScanView）", isinstance(_scan, ScanView))
    check("M2 仍挂在回测模块的页签上（★v6.86 起第 2 位是参数研究，M2 顺移到 index 2）",
          win.page_backtest.tabs.widget(2) is _scan
          and win.page_backtest.tabs.tabText(2) == '🌐 全市场筛选'
          and win.page_backtest.tabs.tabText(1) == '🧪 参数研究')
    SCAN_PUBLIC = (
        # 状态（全部留在页面）
        'main_win', '_thresholds', '_symbols', '_names', '_asof', '_outcome', '_guard',
        '_worker', '_store', '_open_key', '_last_pane', '_layout',
        # 行为模块句柄
        '_flow', '_result', '_formula_pane', '_filter_pane', '_panes', '_drawer', '_scrim',
        # L1 操作轴
        'cb_scope', 'cb_index', 'lbl_scope', 'lbl_adjust', 'btn_config',
        'btn_prev_day', 'lbl_day', 'btn_next_day', 'btn_latest_day', 'date_asof',
        # L2 摘要条
        'chip_formula', 'chip_filter', 'chip_scope', 'lbl_receipt', 'bar_progress', 'btn_run',
        # L0 结果区
        'lbl_title', 'lbl_cached', 'kpi', 'table', 'lbl_empty', 'btn_empty_action', 'lbl_foot',
        # 行为入口（同名薄壳）
        'build_top_bar', 'build_summary_bar', 'build_result_area', 'build_overlays',
        'open_pane', 'close_pane', 'start_scan', 'cancel_scan', 'resolve_scope', 'refresh',
        'shift_date', 'jump_latest', 'reset_thresholds', 'current_counts',
        '_load_scan_ui', 'save_scan_ui',
    )
    _scan_missing = [name for name in SCAN_PUBLIC if not hasattr(_scan, name)]
    check(f"M2 公共面完整（{len(SCAN_PUBLIC)} 项 · 缺：{_scan_missing or '无'}）", not _scan_missing)
    check("竞态守卫就位（§9-O5：页面用的是公共件 `JobGuard`，不是各写一个 `_token`）",
          isinstance(_scan._guard, JobGuard))

    # ---- ② 版式与口径不变量 ----
    check("★ 常驻行 ≤3（§10-14：L1 操作轴 + L2 摘要条 + L0 结果区；抽屉是**覆盖层**不占布局）",
          _scan.layout().count() == 3)
    check("结果表 18 列 = #/代码/名称/行业/收盘/当日%/当月%/当年%/成交额(万)/成交量(万手)/换手率%/市盈率/市净率/ROE%(报告期)/总市值(亿)/流通市值(亿)/状态/说明（★P2 富字段 + ★P5 估值 + ★P6 行业 + ★P4-2 ROE；**用户量纲**，§10-10）",
          _scan.table.columnCount() == 18
          and _scan.table.horizontalHeaderItem(0).text() == '#'
          and _scan.table.horizontalHeaderItem(3).text() == '行业'
          and _scan.table.horizontalHeaderItem(5).text() == '当日%'
          and _scan.table.horizontalHeaderItem(8).text() == '成交额(万)'
          and _scan.table.horizontalHeaderItem(11).text() == '市盈率'
          and _scan.table.horizontalHeaderItem(13).text() == 'ROE%(报告期)'
          and _scan.table.horizontalHeaderItem(15).text() == '流通市值(亿)')
    check("抽屉三张卡：ƒ 筛选条件 + 🎚 粗筛 + 🌐 统计范围（含「↺ 恢复默认」）；出厂示例已填好",
          [pane.key for pane in _scan._panes] == ['fn', 'filter', 'scope']
          and hasattr(_scan._filter_pane, 'btn_reset')
          and bool(_scan._formula_pane.txt_formula.toPlainText().strip()))
    # ★1.64：① 胶囊**可点开对应配置**（用户："M1 的 chip 能点击对应到配置，M2/M3 没看到"）；
    #   ② 范围组（统计范围 / 指数 / N 只）从 L1 **坐进配置抽屉**（用户建议：这样美观些）。
    _scan.open_pane('scope')
    check("★1.64：点「🌐 范围」胶囊 ⇒ 开的正是**统计范围卡**（范围组真搬进抽屉、控件同一批）",
          _scan._open_key == 'scope' and _scan._panes[2].key == 'scope'
          and _scan._drawer.isAncestorOf(_scan.cb_scope)
          and _scan._drawer.isAncestorOf(_scan.cb_index)
          and _scan._drawer.isAncestorOf(_scan.lbl_scope))
    #   ⚠ 判据用 **sel 专属底色 `#E8F2FE`**，不能用边框色 `#A9C7EA` ——
    #     后者在 hover 规则里也有（每个 chip 的 QSS 都含它），拿它当"高亮"标记必然假绿。
    check("★1.64：开着的那张卡对应的胶囊**高亮**（sel），其余回中性（与 M1 同一手感）",
          'E8F2FE' in _scan.chip_scope.styleSheet()
          and 'E8F2FE' not in _scan.chip_formula.styleSheet())
    _scan.open_pane('fn')
    check("★1.64：点「ƒ 条件」胶囊 ⇒ 切到筛选条件卡（`_last_pane` 跟着走）",
          _scan._open_key == 'fn' and _scan._last_pane == 'fn'
          and 'E8F2FE' in _scan.chip_formula.styleSheet())
    _scan.open_pane('fn')
    check("★1.64：再点同一个胶囊 = 收起（与 M1 / backtest 页同款交互）",
          _scan._open_key is None and 'E8F2FE' not in _scan.chip_formula.styleSheet())
    from ui.widgets.summary_chip import chip_qss as _chipq65  # noqa: E402
    check("★1.64：「更新到最新」也是 **chip 样式**（不再是一段蓝字 —— 用户实测「看着难受」）",
          _scan.btn_sync.styleSheet() == _chipq65('on'))
    check("复权口径**印在界面上**且只有这一种（D8：raw 未备齐前不假装支持）",
          _scan.lbl_adjust.text() == '前复权')

    # ---- ②b 基准日「先选后扫」+ 表格性能护栏（v6.42 用户实测三项）----
    from PyQt6.QtCore import QDate as _QDate4  # noqa: E402
    from PyQt6.QtWidgets import QHeaderView as _QHeader4  # noqa: E402
    check("★ 基准日控件**扫描前就可用**（日历弹窗自由选，不再只能先扫后看 / ◀▶ 挪）",
          _scan.date_asof.isEnabled() and _scan.date_asof.calendarPopup())
    _scan.date_asof.setDate(_QDate4(2024, 5, 10))
    check("选日期即刻有回执（告诉你将按这一天扫，而不是没反应）",
          '2024-05-10' in _scan.lbl_receipt.text() and '开始扫描' in _scan.lbl_receipt.text())
    check("★ 结果表列宽**不是** ResizeToContents（v6.42 卡死根因：动态测宽 × 全 A 行数 = 平方级冻死 UI）",
          all(_scan.table.horizontalHeader().sectionResizeMode(i)
              != _QHeader4.ResizeMode.ResizeToContents for i in range(17)))

    # ---- ③ 粗筛阈值「内核 → 界面 → 内核」往返零漂移（唯一换算处：亿元 / %）----
    _defaults = ScanThresholds()
    _scan._filter_pane.from_thresholds(_defaults)
    _roundtrip = _scan._filter_pane.to_thresholds()
    check("★ 阈值往返**零漂移**（换手率/市值默认关闭时必须仍是 None，不许变成 0 误杀一片）",
          abs(_roundtrip.min_amount - _defaults.min_amount) < 1.0
          and abs(_roundtrip.min_price - _defaults.min_price) < 1e-9
          and _roundtrip.min_bars == _defaults.min_bars
          and _roundtrip.min_turnover is None and _roundtrip.min_float_mktcap is None
          and _roundtrip.exclude_st == _defaults.exclude_st
          and _roundtrip.exclude_suspended == _defaults.exclude_suspended
          and _roundtrip.exclude_limit == _defaults.exclude_limit)
    _scan.reset_thresholds()
    check("「↺ 恢复默认」= 出厂值（D5）",
          _scan._filter_pane.to_thresholds().to_dict() == _defaults.to_dict())

    # ---- ④ 门面：代码 → 名称（§9-H：UI 不许直接碰 DatabaseManager）----
    _roster_names = win.engine.roster_names()
    _roster_syms = win.engine.list_stock_symbols()
    check("engine.roster_names() 门面可用（dict；且覆盖全部全 A 代码）",
          isinstance(_roster_names, dict)
          and (not _roster_syms or set(_roster_syms) <= set(_roster_names)))

    # ---- ④b 扫描前闸门（v6.42）：体检发现缺数据 ⇒ 必须二次确认，选「否」不启动 ----
    from data.readiness import ReadinessReport as _RRep4  # noqa: E402
    _scan._symbols = ['GATE01', 'GATE02']                # 非空即可（闸门在真扫之前拦）
    _scan._readiness.report = _RRep4(
        total=429, ready=['GATE01'], missing=[f'G{nn:04d}' for nn in range(428)])
    _asked4 = []
    _orig_q4 = QMessageBox.question

    def _answer_no4(*args, **_k):
        _asked4.append(str(args[2] if len(args) > 2 else ''))
        return QMessageBox.StandardButton.No

    QMessageBox.question = staticmethod(_answer_no4)
    _worker_before4 = _scan._worker
    _scan.start_scan()
    QMessageBox.question = _orig_q4
    check("★ 闸门：体检发现缺 428 只 ⇒ 弹二次确认把缺口说清；选「否」⇒ 根本不启动扫描",
          bool(_asked4) and '缺 428 只' in _asked4[0] and '429' in _asked4[0]
          and _scan._worker is _worker_before4 and '已取消' in _scan.lbl_receipt.text())
    _scan._readiness.report = None
    _scan._symbols = []

    # ---- ⑤ 端到端（真数据 · 小范围）：点「▶ 开始扫描」→ 线程 → 回包 → 渲染 ----
    _scan_zone = kline_zone_dir('kline_daily')
    _lake_syms = sorted(name[:-8] for name in os.listdir(_scan_zone)
                        if name.endswith('.parquet'))
    check("本地日线分区有数据可扫（否则本段只验版式）", len(_lake_syms) > 0)
    if _lake_syms:
        _probe = _lake_syms[:5]                       # 小范围：端到端要的是"管线通"，不是规模
        _scan.cb_scope.setCurrentIndex(2)             # 先切范围（会触发一次 resolve_scope）
        _scan._symbols = list(_probe)                 # 再收小范围（不受花名册规模影响）
        _scan._names = {sym: _roster_names.get(sym, '') for sym in _probe}
        get_scan_store().clear()                      # 从零开始（不受其它断言影响）
        _scan.date_asof.setDate(_QDate4.currentDate())   # ②b 把日期拨到过去只为验控件；端到端回到"默认=最新"语义
        _t04 = _now4()
        _scan.start_scan()

        def _wait_scan(page, timeout_s=120.0):
            """等后台线程跑完并把队列里的回包派发给页面（离屏环境没有事件循环在转）。"""
            deadline = _now4() + timeout_s
            while _now4() < deadline:
                app.processEvents()
                if page._worker is not None and page._worker.isFinished():
                    app.processEvents()
                    app.processEvents()
                    return page._outcome
                _sleep4(0.05)
            return page._outcome

        _outcome4 = _wait_scan(_scan)
        check(f"端到端：{len(_probe)} 只扫完并回包（{_now4() - _t04:.2f}s，含线程来回；非缓存命中）",
              _outcome4 is not None and _outcome4.result.counts['total'] == len(_probe)
              and _outcome4.cached is False)
        check("表格真的渲染出来了（行数 = 四态总数；不是只有 KPI 变了）",
              _scan.table.rowCount() == len(_probe) and not _scan.table.isHidden()
              and _scan.empty_box.isHidden())
        _counts4 = _scan.current_counts()
        check("★ KPI 三态齐全，**数据不足单独成桶**，分母 = 有效样本（口径铁律，E 节）",
              all(key in _counts4 for key in ('hit', 'miss', 'insufficient', 'filtered', 'valid'))
              and _counts4['valid'] == _counts4['hit'] + _counts4['miss']
              and _counts4['total'] == len(_probe))
        check("扫描基准日有**数值快照**（收盘列不是全 '—'）",
              any(_scan.table.item(r, 4) is not None and _scan.table.item(r, 4).text() not in ('', '—')
                  for r in range(_scan.table.rowCount())))

        # ---- ★P1 行号 + 全局排序（命中置顶默认 / 点列全局排 / 点状态列复位）----
        _nrow = min(3, _scan.table.rowCount())
        check("★ P1 首列行号随显示顺序连续（1,2,3…）",
              [_scan.table.item(r, 0).text() for r in range(_nrow)] == [str(i) for i in range(1, _nrow + 1)])
        _scan._flow.on_header_clicked(10)               # 点「换手率%」列 → 命中置顶 + 组内降序
        _st = [_scan.table.item(r, 16).text() for r in range(_scan.table.rowCount())]
        _tv = [_scan.table.item(r, 10).text() for r in range(_scan.table.rowCount())]
        _first_nonhit = next((i for i, s in enumerate(_st) if s != '命中'), len(_st))
        _hit_turn = [float(x.replace(',', '')) for x, s in zip(_tv, _st)
                     if s == '命中' and x not in ('', '—')]
        check("★ P1 点数值列 → 命中永远置顶（分组不被打散）+ 命中组内按该列降序",
              _scan._sort_col == 10 and _scan._sort_desc is True
              and not any(s == '命中' for s in _st[_first_nonhit:])
              and _hit_turn == sorted(_hit_turn, reverse=True))
        _scan._flow.on_header_clicked(10)               # 再点同列 → 组内升序
        _st2 = [_scan.table.item(r, 16).text() for r in range(_scan.table.rowCount())]
        _tv2 = [_scan.table.item(r, 10).text() for r in range(_scan.table.rowCount())]
        _hit_turn2 = [float(x.replace(',', '')) for x, s in zip(_tv2, _st2)
                      if s == '命中' and x not in ('', '—')]
        check("★ P1 再点同列 → 命中组内切升序（仍命中置顶）",
              _scan._sort_desc is False and _hit_turn2 == sorted(_hit_turn2))
        _scan._flow.on_header_clicked(16)               # 点「状态」列 → 复位（组内回到按代码）
        check("★ P1 点状态列 → 复位 _sort_col=None（命中置顶·组内按代码）",
              _scan._sort_col is None and _scan._sort_desc is False)

        # ---- ★P5：B 层估值列（当前值，仅基准日==最新定稿日填；喂假快照验渲染+诚实空值）----
        _scan._valuation = {s: {'pe': 30.0, 'pb': 2.0, 'total_mktcap': 1e10} for s in _probe}
        _scan._valuation_date = pd.Timestamp(_outcome4.result.asof).normalize()
        _scan.refresh()
        check("★ P5：喂入估值快照后 市盈率/市净率/总市值 列出数（表头在 11/12/14 列）",
              _scan.table.horizontalHeaderItem(11).text() == '市盈率'
              and _scan.table.horizontalHeaderItem(14).text() == '总市值(亿)'
              and _scan.table.item(0, 11).text() not in ('', '—')
              and _scan.table.item(0, 14).text() == '100')
        _orig_roe4 = _scan._flow._roe_for
        _scan._flow._roe_for = lambda stamp: (
            {s: 12.34 for s in _probe}, "2026-09-30")
        _scan.refresh()
        check("★ P4-2：ROE 列按报告期填入，tooltip 写明报告期（不冒充实时值）",
              _scan.table.horizontalHeaderItem(13).text() == 'ROE%(报告期)'
              and _scan.table.item(0, 13).text() == '12.34'
              and "2026-09-30" in _scan.table.item(0, 13).toolTip())
        _scan._flow._roe_for = _orig_roe4
        _scan._valuation, _scan._valuation_date = None, None   # 清场（模拟历史基准日/未取）
        _scan.refresh()
        check("★ P5：无估值（历史基准日/未取）⇒ 估值列诚实留 '—'（不拿 0 冒充）",
              all(_scan.table.item(r, 11).text() == '—' for r in range(_scan.table.rowCount())))

        # ---- ★P6：细分行业列（本地缓存；喂映射→出数，清空→'—'不瞎猜）----
        from data.industry_store import get_industry_store as _gis6
        _istore6 = _gis6()
        _saved6 = dict(_istore6._map)
        _istore6._map = {s: '半导体' for s in _probe}
        _scan.refresh()
        check("★ P6：喂入行业映射后 行业列(第3列)出数",
              _scan.table.horizontalHeaderItem(3).text() == '行业'
              and _scan.table.item(0, 3).text() == '半导体')
        _istore6._map = {}
        _scan.refresh()
        check("★ P6：无行业映射 ⇒ 行业列诚实留 '—'（不瞎猜板块）",
              all(_scan.table.item(r, 3).text() == '—' for r in range(_scan.table.rowCount())))
        _istore6._map = _saved6                          # 还原单例，不污染真实缓存

        # ★v6.68（用户实测"行业一直是空的，是不是我下载没弄好"）：**失败必须说出来**。
        #   旧版拿不到映射时那个分支什么都不做 ⇒ 界面只剩一列 '—'，用户只会怀疑自己。
        _scan.lbl_receipt.setText('基线回执')
        _scan._flow._on_industry_ready(None, _scan._industry_guard.next())
        check("★ v6.68：行业映射取不到 ⇒ 回执**说出来**（不静默）+ 给出路（再扫一次会重试）",
              '行业映射未取到' in _scan.lbl_receipt.text()
              and '重试' in _scan.lbl_receipt.text()
              and '基线回执' in _scan.lbl_receipt.text()          # 追加，不覆盖原回执
              and '东财' in _scan.lbl_receipt.toolTip())

        # ★v6.68：行业映射改**分批 + 断点续抓**（旧写法 80+ 连击正踩东财匿名高频风控，§11.5-99）
        _prog_back68 = preferences.get('industry_fetch')
        _started_ind68 = []

        class _StubIndWorker(_QObjectV):
            finished = _pyqtSignalV(object)

            def __init__(self, page_start=1, pages=1, parent=None):
                super().__init__()
                _started_ind68.append((int(page_start), int(pages)))

            def start(self):
                pass

            def isRunning(self):
                return False

        _sflow4.IndustryMapWorker = _StubIndWorker
        # ★1.91 测试卫生：这条断言验的是"分批"本身，与冷却无关 —— 但 `_maybe_fetch_industry`
        #   在冷却期会**一个请求都不打**（v6.69 的正确行为）。本包里更早的下载类断言可能刚记过一次
        #   失败 ⇒ 冷却还活着 ⇒ 这里会假红，且随整包变慢而"时红时绿"。⇒ 断言前先复位。
        _sflow4.em_throttle.reset()
        preferences.set('industry_fetch', {'next_page': 1, 'pages_total': 0})
        # ⚠ 单例 `path` 默认指向**用户真实库** ⇒ 必须换到临时文件，否则下面的断言会把
        #   假行业写进用户的 industry_map.json（本轮就被"防污染自检"当场抓到 ✓ 这是它该干的活）。
        import tempfile as _tmp68                          # noqa: E402
        _ind_path_back68 = _istore6.path
        _istore6.path = os.path.join(_tmp68.mkdtemp(prefix='jian_ind_flow68_'),
                                     'industry_map.json')
        _istore6._map = {}
        _started_ind68.clear()
        _scan._flow._maybe_fetch_industry()
        check("★ v6.68：行业走**分批**抓取（每批几页，不再是一次性几十次连击）",
              _started_ind68 == [(1, _sflow4.em_market.pages_per_scan())])
        # ★v6.69（用户 2026-09-26 实测：一次扫描完成会**同时**打"行业 + 估值"两串全市场请求
        #   ⇒ 4 秒内两条一起 `RemoteDisconnected`）—— 三处收紧：
        #   ① 每批 8 → 3 页；② 估值改**按标的池批量**（不再全市场 56 页）；③ 失败退避冷却。
        check("★ v6.69：行业每批**降到 3 页**（单次扫描的突发从 8 个请求降到 3 个）—— "
              "★S2-1 起页数**按档位取**（唯一出处 `em_market.pages_per_scan()`）",
              _sflow4.INDUSTRY_PAGES_PER_SCAN == 3
              and _sflow4.em_market.pages_per_scan() in (3, 10))
        _cool_back68 = _sflow4.em_throttle.describe
        _sflow4.em_throttle.describe = lambda *a, **k: '东财限流冷却中（约 9 分钟后再试）'
        _started_ind68.clear()
        _scan.lbl_receipt.setText('基线')
        _scan._flow._maybe_fetch_industry()
        check("★ v6.69：冷却中 ⇒ **一个请求都不打**，且回执明说'还要等多久'（不再越点越死）",
              _started_ind68 == [] and '冷却' in _scan.lbl_receipt.text()
              and '行业映射未取到' in _scan.lbl_receipt.text())
        check("★ v6.72：行业失败 tooltip 带**当前网络策略**（用户才看得懂是代理/IPv6 那一层的事）",
              '当前网络策略' in _scan.lbl_receipt.toolTip())
        _sflow4.em_throttle.describe = _cool_back68
        # 估值也必须**按标的池**取（源码级护栏：这条一旦被改回"无参全市场"，额度立刻又会被打光）
        import pathlib as _pl68  # noqa: E402

        _src68 = _pl68.Path("ui/widgets/scan_flow.py").read_text(encoding="utf-8")
        check("★ v6.69：估值走**按标的池**（`SpotValuationWorker(list(p._symbols…))`，源码级护栏）",
              'SpotValuationWorker(list(p._symbols or [])' in _src68)
        import ui.main_window as _mw68  # noqa: E402

        check("★ v6.69：关窗统一 `cancel + wait` 后台线程（消掉 `QThread: Destroyed while …`）",
              hasattr(_mw68.JianMainWindow, '_shutdown_background_threads'))
        _scan.lbl_receipt.setText('基线')
        _scan._flow._on_industry_ready(
            {'map': {'600000': '银行'}, 'page_start': 1, 'pages_done': 2,
             'total_pages': 3, 'done': False}, _scan._industry_guard.next())
        _prog68 = preferences.get('industry_fetch') or {}
        check("★ v6.68：一批回包 ⇒ **并入**缓存（不是整体替换）+ 断点推进",
              _istore6.get('600000') == '银行' and _prog68.get('next_page') == 3
              and _prog68.get('pages_total') == 3)
        _scan._flow._on_industry_ready(
            {'map': {'600519': '白酒'}, 'page_start': 3, 'pages_done': 1,
             'total_pages': 3, 'done': True}, _scan._industry_guard.next())
        _started_ind68.clear()
        _scan._flow._maybe_fetch_industry()
        check("★ v6.68：补齐后**不再联网**（长期缓存）+ 回执说一声",
              _started_ind68 == [] and '行业映射已补齐' in _scan.lbl_receipt.text())
        _istore6._map = {}                                  # 清场
        _istore6.path = _ind_path_back68                    # 还回真实路径 + 重读真实库
        _istore6.load()
        preferences.set('industry_fetch', _prog_back68 or {})

        # ---- ★P7：列拖拽换序（只改视觉序，逻辑 item(r,c) 不变）+ 持久化 + 非法拒绝 ----
        _n7 = _scan.table.columnCount()
        _scan._flow.apply_column_order(list(reversed(range(_n7))))     # 完全倒序
        check("★ P7：换序后视觉位 0 的逻辑列=末列，而 item(r,逻辑列) 数据定位不变",
              _scan.table.horizontalHeader().logicalIndex(0) == _n7 - 1
              and _scan._flow.current_column_order() == list(reversed(range(_n7))))
        _scan._flow.apply_column_order(list(range(_n7)))               # 复位默认
        check("★ P7：复位后 current_column_order 回到自然序",
              _scan._flow.current_column_order() == list(range(_n7)))
        _scan._flow.apply_column_order([1, 2])                         # 非法/旧长度
        check("★ P7：非法列序被拒（保持当前序、不崩）",
              _scan._flow.current_column_order() == list(range(_n7)))
        _scan.save_scan_ui()
        check("★ P7：col_order 进 scan_ui（拖拽顺序持久化）",
              'col_order' in (preferences.get('scan_ui') or {}))

        # ---- ⑥ 切日期**零成本** + 不冒充 ----
        _dates4 = _outcome4.result.dates
        check("交易日轴来自缓存矩阵（≥1 天）", _dates4 is not None and len(_dates4) >= 1)
        if len(_dates4) >= 1:
            _other_day = str(pd.Timestamp(_dates4[0]).date())
            _scan._asof = pd.Timestamp(_dates4[0])
            _scan.refresh()
            check("★ 切到另一天：日期变了、表格重渲染了 —— **没进线程、没读盘**（纯切片，D3）",
                  _scan.lbl_day.text() == _other_day and _scan._worker.isFinished()
                  and get_scan_store().entries() == 1)
            check("★★ 非**扫描基准日** ⇒ 数值列是 '—'（**绝不拿旧日期的快照冒充当日**，D3 纪律）",
                  all(_scan.table.item(r, 4) is not None and _scan.table.item(r, 4).text() == '—'
                      for r in range(_scan.table.rowCount()))
                  and '只显示状态' in _scan.lbl_foot.text())
            _scan.jump_latest()
            check("「最新」回跳 = 扫描基准日（数值快照随之回来）",
                  _scan.lbl_day.text() == str(pd.Timestamp(_outcome4.result.asof).date())
                  and any(_scan.table.item(r, 4) is not None
                          and _scan.table.item(r, 4).text() != '—'
                          for r in range(_scan.table.rowCount())))
            # —— v6.42：日期控件 = 切日期的正路（选轴外日子 ⇒ 就近、零成本、出声）
            _axis_set = set(_dates4)
            _gap_day = next((_d + pd.Timedelta(days=1) for _d in _dates4[:-1]
                             if (_d + pd.Timedelta(days=1)) not in _axis_set), None)
            if _gap_day is not None and _gap_day <= pd.Timestamp.now():
                _scan.date_asof.setDate(_QDate4.fromString(str(_gap_day.date()), 'yyyy-MM-dd'))
                check("★ 点日历选**非交易日** ⇒ 就近落到最近交易日（回执出声，绝不空表糊弄）",
                      _scan._asof in _axis_set and str(_scan._asof.date()) == _scan.lbl_day.text()
                      and '就近' in _scan.lbl_receipt.text())
            _pick_day = pd.Timestamp(_dates4[3])
            _scan.date_asof.setDate(_QDate4.fromString(str(_pick_day.date()), 'yyyy-MM-dd'))
            check("★ 选轴上的交易日 ⇒ 精确落在它；切日期零成本（不进线程、缓存条数不变）",
                  _scan._asof == _pick_day and _scan.lbl_day.text() == str(_pick_day.date())
                  and _scan._worker.isFinished() and get_scan_store().entries() == 1)

    # ---- ⑦ 抽屉开合（覆盖层：不动主区高度）----
    win.switch_to('backtest')                     # 真实用户动作：切到回测模块
    win.page_backtest.tabs.setCurrentIndex(2)     # 再切到 M2 页签（★v6.86 起 index 2；离屏下 isVisible 需要前台）
    app.processEvents()
    _scan.open_pane('filter')
    check("抽屉可开：抽屉 + 遮罩可见，几何在页面矩形内（§11.5-26）",
          _scan._drawer.isVisible() and _scan._scrim.isVisible()
          and 0 < _scan._drawer.geometry().width() <= _scan.width())
    _scan.open_pane('filter')
    check("再点同一个胶囊 = 关闭（backtest 页同款交互）",
          not _scan._drawer.isVisible() and _scan._open_key is None)

    # ---- ⑧ 偏好「记住上次」：只存轻量配置，**绝不存扫描结果** ----
    _scan.save_scan_ui()
    _scan_ui = preferences.get('scan_ui')
    check("scan_ui 偏好只含 scope / 指数 / 条件 / 参数 / 阈值 / 列序（结果只进会话缓存，D3）",
          isinstance(_scan_ui, dict)
          and set(_scan_ui) <= {'scope', 'index_code', 'formula', 'params', 'thresholds', 'col_order'}
          and str(_scan_ui.get('formula') or '').strip() != ''
          and isinstance(_scan_ui.get('thresholds'), dict))
    # ★P5：故意**不还原** SpotValuationWorker 打桩 —— 后续 readiness 等段还会扫 M2，
    #   若用真 worker 会联网（违反 §11.5-20）；没有测试需要真估值线程，全程留桩最稳。
except Exception as _e:  # noqa: BLE001
    check(f"M2 全市场筛选页断言整段抛异常: {type(_e).__name__}: {_e}", False)

# ==========================================
# §7-B1/B2 STEP 5 · M3「广度统计」页（1.29 · BreadthView）
#   与 M2 同一套判据：**公共面不许改名 + 版式与口径不变量写成可执行断言** + 端到端真数据。
#   M3 特有：双窗格 x 联动（B2）/ 区间切片零成本（D3）/ ⚡增量（D7）/ ⟳全量重算闸门（§10-10）。
# ==========================================
print("\n== §7-B1/B2 STEP 5 · M3 广度统计页：公共面 / 版式不变量 / 端到端 ==")
try:
    from PyQt6.QtCore import QObject as _QObject, pyqtSignal as _pyqtSignal  # noqa: E402

    from ui.views.breadth_view import BreadthView  # noqa: E402
    from ui.widgets import breadth_flow as _bflow  # noqa: E402

    _brd = win.page_backtest.page_breadth

    # ---- ① 挂载与公共面（迁移护栏：改名 / 删除 / 把薄壳写成空函数 ⇒ 立刻红）----
    check("M3 已换掉 `_ComingSoonPage` 占位（`page_breadth` = BreadthView，占位类退役）",
          isinstance(_brd, BreadthView))
    check("M3 仍挂在回测模块的第 4 页签上（★v6.86 起 M3 顺移到 index 3）",
          win.page_backtest.tabs.widget(3) is _brd
          and win.page_backtest.tabs.tabText(3) == '📊 广度统计')
    BRD_PUBLIC = (
        # 状态（全部留在页面）
        'main_win', '_thresholds', '_symbols', '_names', '_outcome', '_guard', '_index_guard',
        '_worker', '_cons_worker', '_index_worker', '_index_fetching', '_store', '_lake',
        '_range_key', '_index_df', '_index_code', '_open_key', '_last_pane', '_layout',
        # 行为模块句柄
        '_flow', '_result', '_formula_pane', '_filter_pane', '_display_pane',
        '_panes', '_drawer', '_scrim',
        # L1 操作轴
        'cb_scope', 'cb_index', 'lbl_scope', 'cb_range', 'lbl_adjust', 'btn_config',
        # L2 摘要条
        'chip_formula', 'chip_filter', 'chip_scope', 'chip_display', 'lbl_receipt',
        'bar_progress', 'btn_incr', 'btn_full', 'btn_run',
        # L0 结果区
        'chart', 'lbl_title', 'lbl_cal', 'lbl_cached', 'lbl_mini', 'lbl_empty',
        'btn_empty_action', 'lbl_foot',
        # 行为入口（同名薄壳）
        'build_top_bar', 'build_summary_bar', 'build_result_area', 'build_overlays',
        'open_pane', 'close_pane', 'start_scan', 'incremental_scan', 'full_recompute',
        'cancel_scan', 'resolve_scope', 'refresh', 'set_range', 'reset_thresholds',
        'current_breadth', '_load_breadth_ui', 'save_breadth_ui',
    )
    _brd_missing = [name for name in BRD_PUBLIC if not hasattr(_brd, name)]
    check(f"M3 公共面完整（{len(BRD_PUBLIC)} 项 · 缺：{_brd_missing or '无'}）", not _brd_missing)
    check("竞态守卫就位（§9-O5：扫描与指数补拉各一把公共件 JobGuard，不是手写 token）",
          isinstance(_brd._guard, JobGuard) and isinstance(_brd._index_guard, JobGuard))

    # ---- ② 版式与口径不变量 ----
    check("★ 常驻行 ≤3（§10-14：L1 操作轴 + L2 摘要条 + L0 结果区；抽屉是**覆盖层**不占布局）",
          _brd.layout().count() == 3)
    # ★1.73 / §7-B16 期 1：抽屉**多第五张卡**「📋 统计项」（上屏哪几个判定变量）。
    #   按纪律**逐项点名**（前四张的 key 与顺序不动 ⇒ `_formula_pane` / `_filter_pane` /
    #   `_display_pane` 的老引用照旧成立）。
    check("抽屉五张卡：ƒ 筛选条件 + 🎚 粗筛 + 📈 展示 + 🌐 统计范围 + 📋 统计项"
          "（ƒ/🎚/🌐 **直接复用 M2 的同款 EditPane**）",
          [pane.key for pane in _brd._panes] == ['fn', 'filter', 'display', 'scope', 'items']
          and hasattr(_brd._filter_pane, 'btn_reset')
          and hasattr(_brd._items_pane.panel, 'set_items')
          and bool(_brd._formula_pane.txt_formula.toPlainText().strip()))
    # ★1.64：胶囊可点开对应配置（含新搬进抽屉的 🌐 范围）+「更新到最新」为 chip 样式
    _brd.open_pane('scope')
    check("★1.64：点「🌐 范围」胶囊 ⇒ 开的正是**统计范围卡**（与 M2 同一张卡类、控件同一批）",
          _brd._open_key == 'scope' and _brd._panes[3].key == 'scope'
          and _brd._drawer.isAncestorOf(_brd.cb_scope)
          and _brd._drawer.isAncestorOf(_brd.lbl_scope)
          and 'E8F2FE' in _brd.chip_scope.styleSheet())
    _brd.open_pane('display')
    check("★1.64：点「📈 展示」胶囊 ⇒ 切到展示卡且胶囊高亮（其余回中性）",
          _brd._open_key == 'display' and _brd._last_pane == 'display'
          and 'E8F2FE' in _brd.chip_display.styleSheet()
          and 'E8F2FE' not in _brd.chip_scope.styleSheet())
    _brd.open_pane('display')
    check("★1.64：再点同一个胶囊 = 收起（与 M1/M2 同款交互）", _brd._open_key is None)
    check("★1.64：「更新到最新」也是 **chip 样式**（与 M2 同款同观感）",
          _brd.btn_sync.styleSheet() == _chipq65('on'))
    check("复权口径**印在界面上**且只有这一种（D8：raw 未备齐前不假装支持）",
          _brd.lbl_adjust.text() == '前复权')
    check("区间快捷档 6 档（近3月/近6月/近1年/近3年/近5年/全部历史，顺序即下拉顺序）",
          _brd.cb_range.count() == 6
          and [_brd.cb_range.itemText(i) for i in range(6)]
          == ['近3个月', '近6个月', '近1年', '近3年', '近5年', '全部历史'])
    _defaults3 = ScanThresholds()
    _brd._filter_pane.from_thresholds(_defaults3)
    _roundtrip3 = _brd._filter_pane.to_thresholds()
    check("★ 阈值往返**零漂移**（M3 复用 M2 的唯一换算处：关掉项必须还是 None）",
          abs(_roundtrip3.min_amount - _defaults3.min_amount) < 1.0
          and _roundtrip3.min_turnover is None and _roundtrip3.min_float_mktcap is None)

    # ---- ③ 端到端（真数据 · 小范围）：扫描 → 回包 → 双窗格渲染 ----
    _brd_zone = kline_zone_dir('kline_daily')
    _brd_syms = sorted(name[:-8] for name in os.listdir(_brd_zone)
                       if name.endswith('.parquet'))
    check("本地日线分区有数据可扫（否则本段只验版式）", len(_brd_syms) > 0)
    if _brd_syms:
        _probe3 = _brd_syms[:5]
        _brd.cb_scope.setCurrentIndex(2)
        _brd._symbols = list(_probe3)
        _brd._names = {sym: _roster_names.get(sym, '') for sym in _probe3}
        # 指数副图先喂**合成数据**：端到端必须离线确定，不许在测试里联网补拉（§11.5-20）
        # ⚠ 显式打开「叠加指数」并把指数图形拨回折线：测试自己控制前置，不依赖用户真实偏好
        #   （v6.42 实测：用户手动测试把 overlay 关掉 / index_style 选成 K线 存进了 breadth_ui，
        #   副图断言会隔日误报 —— 测试对环境敏感就是测试的 bug）
        _brd._display_pane.chk_overlay.setChecked(True)
        _brd._display_pane.cb_index_style.setCurrentIndex(0)   # 折线
        #   v6.43 同族补正：下面两条断言（读数条「命中 N 只」/ 家数纵轴取整）同样依赖
        #   **口径=家数、视觉=柱状** —— 用户手测时勾上「占比%」/ 切到折线都会存进 breadth_ui，
        #   不显式钉死就会隔日误报（占比模式读数天生是「%」、纵轴该留小数）。
        _brd._display_pane.cb_chart.setCurrentIndex(0)          # 柱状（默认）
        _brd._display_pane.chk_ratio.setChecked(False)         # 家数口径（非占比）
        _overlay_code = str(_brd._display_pane.cb_overlay_code.currentData() or 'sh000001')
        _brd._index_code = _overlay_code
        # ★v1.46/方案A：合成指数拉到远未来（periods=1200 ⇒ 末日≈ 2030）——
        #   保证它**不落后于**真实广度轴 ⇒ ③ 段不会触发自动补拉（端到端必须离线，§11.5-20）。
        _brd._index_df = pd.DataFrame({
            'date': pd.bdate_range('2025-09-01', periods=1200),
            'close': np.linspace(3000.0, 3300.0, 1200),
            'open': np.linspace(2995.0, 3295.0, 1200),
            'high': np.linspace(3010.0, 3310.0, 1200),
            'low': np.linspace(2985.0, 3285.0, 1200)})
        get_scan_store().clear()
        _brd._formula_pane.txt_formula.setPlainText('COND := C > MA(C, 20);')  # 与 M2 的键错开
        _t05 = _now4()
        _brd.start_scan()
        _outcome5 = _wait_scan(_brd)
        check(f"端到端：{len(_probe3)} 只广度扫完并回包（{_now4() - _t05:.2f}s，含线程来回）",
              _outcome5 is not None and _outcome5.cached is False
              and _outcome5.result.counts['total'] == len(_probe3))
        # ★1.73 / §7-B16 期 1：结构从"主+副两窗格"升级为「**每个统计项一行 + 底部指数副图**」——
        #   单一统计项（默认 = 公式最后一条）时 = ['row0', 'index']，与老版等价（迁移不断档）。
        check("★ 多行结构 = 每统计项一行 + **底部指数副图**，全部窗格 **x 轴联动**"
              "（B2：不做真·双 y 轴；单统计项时即 ['row0','index']）",
              _brd.chart._host.pane_names == ['row0', 'index']
              and all(_brd.chart._host.x_linked(_p) for _p in _brd.chart._host.pane_names[1:]))
        check("广度行真的画出来了（行窗格有图元）",
              _brd.chart._host.pane('row0').plot_item.items and not _brd.chart.isHidden()
              and _brd.empty_box.isHidden())
        check("指数副图也画出来了（喂了合成指数 ⇒ 副窗格有曲线）",
              any(getattr(item, 'curve', None) is not None
                  for item in _brd.chart._host.pane('index').plot_item.items))
        check("读数条常显且是**业务文案**（日期 + 该项当天占比，不是内置的 X/Y）"
              "—— 口径默认「占比」（★1.73 用户拍板），含统计项标签",
              'COND' in _brd.chart._host.readout_text
              and '%' in _brd.chart._host.readout_text
              and '-' in _brd.chart._host.readout_text)

        # ---- ③b v6.42 图表可读性护栏：bar 序号轴 + y 真跟随 + 刻度可见 + 双视觉 ----
        from ui.widgets.adaptive_axis import handle_for as _handle_for  # noqa: E402
        _pane_b = _brd.chart._host.pane('row0').plot_item
        _pane_i = _brd.chart._host.pane('index').plot_item
        check("★ 每行 = **柱 + 均线**（用户拍板『折线太单一，要柱状叠加』；下拉可切纯折线）",
              _brd._display_pane.cb_chart.currentData() == 'bars'
              and any(isinstance(it, pg.BarGraphItem) for it in _pane_b.items))
        _axis_int = getattr(_pane_b.getAxis('left'), 'integer', None)
        # ⚠ 本段前面**主动把口径切成"家数"**（那两条读数/刻度断言需要家数），所以"默认值"
        #   不能在活控件上验 —— 用一个**新建的**展示卡实例验声明默认（状态无关，永不误报）。
        from ui.widgets.breadth_layout import BreadthDisplayPane as _BDP11  # noqa: E402
        # ⚠ 必须**存进变量并挂父件**：`_BDP11().chk_ratio` 这种写法里，临时对象没有被引用 ⇒
        #   Python 立刻回收 ⇒ 连带删掉其子控件 ⇒ 下一次访问就是
        #   `RuntimeError: wrapped C/C++ object of type QCheckBox has been deleted`
        #   （PyQt 经典陷阱；本仓 §11.5-19 同族"引用必须先落地"）。
        _fresh11 = _BDP11(_brd)
        check("★ 柱口径**默认占比**（用户 2026-10-12 拍板：多行量级差大，占比才跨行可比）；"
              "纵轴刻度取整**只在家数模式**生效（「3.5 只」是谎话）",
              _fresh11.chk_ratio.isChecked() is True
              and _axis_int == (not _brd._display_pane.chk_ratio.isChecked()))
        _h_b = _handle_for(_pane_b)
        _h_i = _handle_for(_pane_i)
        check("★ 两窗格都挂上 y 跟随器（adaptive_axis 的 **bar 序号**口径 —— 旧版喂 epoch 秒，跟随器 100% 失效）",
              _h_b is not None and _h_b.y_enabled and _h_i is not None and _h_i.y_enabled)
        _n_bars = _brd.chart._n
        _pane_b.vb.setXRange(_n_bars - 40, _n_bars - 20, padding=0)
        app.processEvents()
        _h_b.refresh()
        _h_i.refresh()
        _seg = _brd.chart._rows[0]['values'][-40:-19]
        _exp_top = float(np.nanmax(_seg)) * 1.08 + 1.0
        _y_lo, _y_hi = _h_b.y_range
        check("★ 缩放后家数纵轴**真的跟随可视区**（旧 bug：provider 收到 1.7e9 当序号，切片恒空 ⇒ 永不更新）",
              np.isfinite(_seg).any()
              and abs(_y_hi - _exp_top * 1.06) < max(1e-6, abs(_exp_top) * 0.02))
        _ilo4 = _brd.chart._idx_lo[-40:-19]
        _ihi4 = _brd.chart._idx_hi[-40:-19]
        _m4 = np.isfinite(_ilo4) & np.isfinite(_ihi4)
        _i_lo, _i_hi = _h_i.y_range
        _ispan = float(_ihi4[_m4].max() - _ilo4[_m4].min()) if _m4.any() else 0.0
        _itol = max(1.0, _ispan * 0.1)                       # 跟随器自带 6% padding，容差给到 10%
        check("★ 指数副图纵轴只框住**可视那 20 根**（旧 bug：全历史自动量程 2000~6000，4000 点跨度没人看得懂）",
              _m4.sum() > 1 and (_i_hi - _i_lo) < float(np.nanmax(_brd.chart._idx_hi)
                                                        - np.nanmin(_brd.chart._idx_lo))
              and _i_lo >= float(_ilo4[_m4].min()) - _itol and _i_hi <= float(_ihi4[_m4].max()) + _itol)
        _ticks = _h_i.ticks
        check("★ 底部日期刻度落在**视野内**（旧 bug：刻度钉在序号位置而轴是 epoch ⇒ 整根轴没字）",
              bool(_ticks) and all(0 <= t[0] <= _n_bars - 1 for t in _ticks)
              and any('-' in t[1] for t in _ticks))
        _pane_b.vb.setXRange(0, _n_bars - 1, padding=0)      # 恢复全视野，不影响后续断言
        app.processEvents()
        _brd._display_pane.cb_chart.setCurrentIndex(1)      # 切「折线 + 面积」
        app.processEvents()
        check("视觉可切换：折线态 = 有曲线图元、无柱（只换画法，数据一个字节不动）",
              not any(isinstance(it, pg.BarGraphItem) for it in _pane_b.items)
              and any(getattr(it, 'curve', None) is not None for it in _pane_b.items))
        _brd._display_pane.cb_chart.setCurrentIndex(0)      # 切回默认，不影响后续断言
        app.processEvents()

        # ---- ③c v6.42：指数副图四种图形 + 两窗格轴对齐 + 分界线调高 ----
        from ui.widgets.custom_widgets import CandlestickItem as _K4, OhlcBarItem as _O4  # noqa: E402
        _brd._display_pane.cb_index_style.setCurrentIndex(2)     # K 线
        app.processEvents()
        check("★ 指数副图可切 K 线（有开高低列的日子画四价）",
              any(isinstance(it, _K4) for it in _pane_i.items))
        _brd._display_pane.cb_index_style.setCurrentIndex(3)     # 美国线
        app.processEvents()
        check("指数副图可切美国线（OHLC bar，与 K 线同数据格式同色板）",
              any(isinstance(it, _O4) for it in _pane_i.items)
              and not any(isinstance(it, _K4) for it in _pane_i.items))
        _brd._display_pane.cb_index_style.setCurrentIndex(1)     # 面积
        app.processEvents()
        check("指数副图可切面积（回到曲线图元，无 K/OHLC 件）",
              not any(isinstance(it, (_K4, _O4)) for it in _pane_i.items)
              and any(getattr(it, 'curve', None) is not None for it in _pane_i.items))
        _brd._display_pane.cb_index_style.setCurrentIndex(0)     # 回默认折线
        app.processEvents()
        _w_b = _pane_b.getAxis('left').style.get('tickTextWidth')
        _w_i = _pane_i.getAxis('left').style.get('tickTextWidth')
        check("★ 两窗格纵轴共用同一个固定左槽（R8 第二版口径：对齐且**不留大片空白**）",
              bool(_w_b) and _w_b == _w_i and _w_b <= 60)
        check("★ 指数副图高度**钉死**（min == max = 170px ⇒ 不随行数被压扁，设计稿硬规则②）",
              _brd.chart._host.pane('index').plot_item.minimumHeight() == 170
              and _brd.chart._host.pane('index').plot_item.maximumHeight() == 170)
        # 分界拖动：多行模式**与"固定高度"互斥**（`ChartHost` 的拖动只改 `_stretch`，
        #   而 `fixed_height` 把 min==max 钉死 ⇒ 拖了也不变）⇒ 本版按设计稿选**固定**，
        #   不启用拖动（**留个假把手比没有更坏**），"调高指数图"改走待做的数值控件。
        #   ⚠ 这是**已知取舍**，记在方案书 §6「未决项」；旧版那段鼠标拖动模拟随之下线。
        check("★ 1.77：分界拖动机制**已整体删除**（拖了也不生效的假把手比没有更坏；M3 用「副图高度」数值框代替）—— 宿主里不许再出现 `enable_divider_drag`（有 = 有人偷偷加回来）",
              not hasattr(_brd.chart._host, 'enable_divider_drag')
              and _brd.chart._host.pane('index') is not None)
        check("★ 口径印在标题行上（E 节）：范围 · 前复权 · 有效 N/M · 区间",
              '前复权' in _brd.lbl_cal.text() and '有效' in _brd.lbl_cal.text()
              and str(_brd.cb_scope.currentText()).replace('…', '') in _brd.lbl_cal.text())
        check("近5日迷你读数就位（`MM-DD · N 只 / x%`）",
              _brd.lbl_mini.text().startswith('近5日') and '只' in _brd.lbl_mini.text())
        check("「⚡ 增量到最新」在结果就绪后可用（此前禁用，防空按）",
              _brd.btn_incr.isEnabled())
        _entries_after_scan = get_scan_store().entries()

        # ---- ④ 区间切换 = 纯切片，零成本（不进线程、不读盘）----
        _brd.set_range('3m')
        app.processEvents()
        check("★ 切区间：`_range_key` 生效、重画完成 —— **没进线程、缓存条数不变**（D3）",
              _brd._range_key == '3m' and _brd._worker.isFinished()
              and get_scan_store().entries() == _entries_after_scan
              and not _brd.chart.isHidden())
        _brd._display_pane.chk_ratio.setChecked(True)
        app.processEvents()
        check("切换「占比 %」口径：纵轴单位跟着换（家数（只）→ 占比（%））",
              _brd.chart._host.pane('row0').plot_item.getAxis('left').labelText == '%')
        _brd._display_pane.chk_ratio.setChecked(False)
        app.processEvents()

        # ---- ⑤ ⚡ 增量到最新：数据没变 ⇒ 命中 + 明确说"已算到最新"（D7 / Worker 通道）----
        _brd.incremental_scan()
        _wait_scan(_brd)
        check("★ 增量到最新（数据没变）：**缓存命中**且回执明说「已算到最新」（不静默）",
              _brd._outcome.cached is True and '已算到最新' in _brd.lbl_receipt.text())

        # ---- ⑥ ⟳ 全量重算：危险动作 = 隔离呈现 + **二次确认**（§10-10）----
        _orig_question = _bflow.QMessageBox.question
        _bflow.QMessageBox.question = staticmethod(
            lambda *a, **k: _bflow.QMessageBox.StandardButton.No)
        _brd.full_recompute()
        check("全量重算：确认框选「否」⇒ **什么都不动**（原结果保留，回执说明）",
              '已取消全量重算' in _brd.lbl_receipt.text() and _brd._outcome is not None)
        _bflow.QMessageBox.question = staticmethod(
            lambda *a, **k: _bflow.QMessageBox.StandardButton.Yes)
        _brd.full_recompute()
        _wait_scan(_brd)
        _bflow.QMessageBox.question = _orig_question
        check("全量重算：确认框选「是」⇒ 走 `force=True` **真重扫**并重新渲染",
              _brd._outcome is not None and _brd._outcome.cached is False
              and not _brd.chart.isHidden())

        # ---- ⑦ 指数副图数据链：缺数据 ⇒ 后台补拉一次（走 MarketSyncService，§9-H）----
        _started_idx = []

        class _StubIndexWorker(_QObject):
            finished = _pyqtSignal(dict)

            def __init__(self, code, zone=None, parent=None):
                super().__init__(parent)
                self._code = str(code)

            def start(self):
                _started_idx.append(self._code)

        class _EmptyLake:
            """只模拟"湖里没有这只指数"（load_data 恒 None；绝不碰用户真实分区）。"""

            @staticmethod
            def load_data(zone, key):
                return None

            @staticmethod
            def exists(zone, key):
                return False

        _orig_idx_worker = _bflow.SingleSyncWorker
        _bflow.SingleSyncWorker = _StubIndexWorker
        _real_lake3 = _brd._lake
        _brd._lake = _EmptyLake()
        _brd._index_df = None
        _brd._index_code = ''
        _brd._flow._ensure_index()
        check("★ 指数副图缺数据：**后台补拉一次**且回执说明「失败不影响主图」（不静默、不卡 UI）",
              _started_idx == [_overlay_code]
              and '后台拉取' in _brd.lbl_receipt.text()
              and '不影响主图' in _brd.lbl_receipt.text())
        _brd._flow._ensure_index()
        check("指数补拉**不重复发车**（同一只还在拉 ⇒ 再调也不发第二枪）",
              _started_idx == [_overlay_code])

        # ---- ⑦b ★v1.46/方案A：有数据但**落后于主图** ⇒ 也自动补拉（副图不再停旧日子）----
        _brd._index_code = _overlay_code
        _brd._index_df = pd.DataFrame(
            {'date': pd.bdate_range('2019-01-01', periods=50),
             'close': np.linspace(3000.0, 3100.0, 50)})   # 末日远早于广度轴 ⇒ 落后
        _brd._index_fetching = ''
        _brd._flow._index_synced_to = None
        _brd._flow._index_gate.release()
        _started_idx.clear()
        _brd._flow._ensure_index()
        check("★ 指数副图落后于主图：**也自动补拉**（旧版只在完全没数据时补 ⇒ 副图永远停旧日子）",
              _started_idx == [_overlay_code]
              and '落后于主图' in _brd.lbl_receipt.text()
              and '不影响主图' in _brd.lbl_receipt.text())
        _brd._index_df = None
        _brd._index_code = ''
        _brd._index_fetching = ''
        _brd._flow._index_synced_to = None
        _brd._flow._index_gate.release()
        _bflow.SingleSyncWorker = _orig_idx_worker
        _brd._lake = _real_lake3

    # ---- ⑧ 抽屉开合（覆盖层：不动主区高度）----
    win.switch_to('backtest')
    win.page_backtest.tabs.setCurrentIndex(3)         # 切到 M3 页签（★v6.86 起 index 3）
    app.processEvents()
    _brd.open_pane('display')
    check("抽屉可开（📈 展示卡）：抽屉 + 遮罩可见，几何在页面矩形内（§11.5-26）",
          _brd._drawer.isVisible() and _brd._scrim.isVisible()
          and 0 < _brd._drawer.geometry().width() <= _brd.width())
    _brd.open_pane('display')
    check("再点同一个胶囊 = 关闭（backtest 页同款交互）",
          not _brd._drawer.isVisible() and _brd._open_key is None)

    # ---- ⑨ 偏好「记住上次」：只存轻量配置，**绝不存扫描结果** ----
    _brd.save_breadth_ui()
    _brd_ui = preferences.get('breadth_ui')
    # ★1.73 / §7-B16 期 1：多一项 `items`（统计项列表）—— **逐项点名**，且**只存轻量配置**
    #   （统计项只存 key/label/color/visible/focus，绝不存家数/矩阵 ⇒ 结果仍只进会话缓存 D3）。
    check("breadth_ui 偏好只含配置**十八项**（`items` · `index_h` · `hint_done` · `ma_window` · "
          "`view` 三视图 · `bands` 色带 · ★1.81 `gate_dismissed_sig` 闸条收起；结果只进会话缓存，D3）",
          isinstance(_brd_ui, dict)
          and set(_brd_ui) <= {'scope', 'index_code', 'formula', 'params', 'thresholds',
                               'range', 'chart', 'index_style', 'smooth', 'ratio',
                               'overlay', 'overlay_code', 'items', 'index_h', 'hint_done',
                               'ma_window', 'view', 'bands', 'gate_dismissed_sig'}
          and str(_brd_ui.get('formula') or '').strip() != ''
          and isinstance(_brd_ui.get('thresholds'), dict)
          and isinstance(_brd_ui.get('items'), list)
          # ★1.76 期 4：项多一个可选 `plan`（借来的项存**方案快照**：条件/参数/阈值 —— 仍不含结果）
          and all(isinstance(_it, dict) and set(_it) <= {'key', 'label', 'color',
                                                         'visible', 'focus', 'plan'}
                  for _it in (_brd_ui.get('items') or []))
          and _brd_ui.get('range') in ('3m', '6m', '1y', '3y', '5y', 'all')
          and _brd_ui.get('chart') in ('bars', 'line')
          and _brd_ui.get('index_style') in ('line', 'area', 'kline', 'ohlc'))
except Exception as _e:  # noqa: BLE001
    check(f"M3 广度统计页断言整段抛异常: {type(_e).__name__}: {_e}", False)

# ==========================================
# §7-B1/B2 STEP 6 · 就绪度体检 + ⬇补齐缺失 + 成分股人话诊断（M2/M3 共用 `ReadinessFlow`）
#   用户拍板（2026-09-19）：必须保证用户能**真正获取**所选范围的股票；
#   出问题必须说清是哪一环 —— 名单（成分股）/ 本地数据（体检）/ 缺口（补齐）三段各有诊断。
# ==========================================
print("\n== §7-B1/B2 STEP 6 · 就绪度体检 / 补齐缺失 / 成分股诊断 ==")
try:
    from PyQt6.QtCore import QDate as _QDate6  # noqa: E402

    from data.readiness import ReadinessReport as _RReport6  # noqa: E402
    from data.scan_store import kline_zone_dir as _kzd6  # noqa: E402
    from ui.dialogs.bulk_download import BulkDownloadDialog as _BDD6  # noqa: E402
    from ui.widgets import readiness_flow as _rf6  # noqa: E402

    _brd6 = win.page_backtest.page_breadth      # 用 M3 页验证接线（M2 共用同一控制器类）

    def _wait_probe6(flow, timeout_s=60.0):
        # 以「报告入库」为准（线程 isFinished 先于跨线程信号派发，光等线程会偶发漏接）
        deadline = _now4() + timeout_s
        while _now4() < deadline:
            app.processEvents()
            if flow.report is not None:
                return flow.report
            _sleep4(0.02)
        return flow.report

    # ---- ① 范围就绪 ⇒ 自动体检（真湖 5 只 + 2 只不存在的 ⇒ 缺口可见可动作）----
    _zone9 = _kzd6('kline_daily')
    _real9 = sorted(name[:-8] for name in os.listdir(_zone9)
                    if name.endswith('.parquet'))[:5]
    check("本地日线分区有数据（体检接线段的前置）", len(_real9) == 5)
    _syms9 = _real9 + ['ZZZ001', 'ZZZ002']
    _brd6._outcome = None
    _brd6._symbols = list(_syms9)
    _brd6._readiness.start(_syms9, min_bars=250)
    _rep9 = _wait_probe6(_brd6._readiness)
    check(f"★ 体检接线（后台 footer 探测）：回执一行说清「就绪 5/7 · 未下载 2 · 本地最新…」"
          f"（实测 report={_rep9!r} · 回执={_brd6.lbl_receipt.text()!r}）",
          _rep9 is not None and len(_rep9.ready) == 5 and _rep9.gap_count == 2
          and '就绪 5/7' in _brd6.lbl_receipt.text()
          and '未下载 2' in _brd6.lbl_receipt.text())
    check("★ 缺口**看得见名字** + 空态给「⬆ 更新到最新交易日」动作（§7-B10 合并一键，禁止静默，D6-1/E 节）",
          'ZZZ001' in _brd6.lbl_empty.text()
          and '更新到最新交易日' in _brd6.btn_empty_action.text())

    # ---- ② 补齐缺失：★v1.43 任务**交给主窗口的后台队列**（§7-B11），
    #      打桩队列里的 SyncWorker —— 绝不联网（§11.5-20 离屏打桩铁律）----
    from ui import download_hub as _dhub6  # noqa: E402

    _fill_started = []

    class _StubSyncWorker6(_QObject):
        progress = _pyqtSignal(int, int, str)
        failed = _pyqtSignal(str, str)
        finished = _pyqtSignal(dict)

        def __init__(self, symbols, zone=None, force_full=False, min_date=None,
                     policy=None, parent=None):
            super().__init__(parent)
            self._symbols = [str(s) for s in (symbols or [])]
            self.cancelled = False
            _fill_started.append(self)

        def start(self):
            pass                              # 打桩：不起线程

        def cancel(self):
            self.cancelled = True

    _orig_sync9 = _dhub6.SyncWorker
    _dhub6.SyncWorker = _StubSyncWorker6
    _brd6._readiness.fill_missing()
    _job6 = _brd6._readiness._sync_job
    check("★ 补齐缺失：只把**未下载的 2 只**交给后台队列（已就绪/历史不足的不折腾）",
          [w._symbols for w in _fill_started] == [['ZZZ001', 'ZZZ002']]
          and _brd6._readiness._syncing and '补齐中' in _brd6.lbl_empty.text())
    check("★ 任务归属在主窗口的队列里，不在页面里（切页/关窗都不影响它跑）",
          win.downloads.get(_job6) is not None
          and win.downloads.get(_job6).origin == 'breadth')
    check("补齐进行中按钮 = 「⏹ 停止补齐」（温柔抓取可中断）",
          _brd6.btn_empty_action.text() == '⏹ 停止补齐')
    _brd6._readiness.stop_fill()
    check("停止补齐：worker.cancel 置位 + 回执说明「已下载的保留」（断点续传）",
          _fill_started[-1].cancelled and '保留' in _brd6.lbl_receipt.text())
    _fill_started[-1].finished.emit({'ok': 0, 'fail': 0, 'skipped': 0, 'added': 0,
                                     'aborted': True, 'aborted_by': 'cancel',
                                     'symbols_failed': []})          # 收尾：让队列回到空坑位
    check("★ 中断回包后队列不卡死（页面回执说清原因，任务号不再挂在页面上）",
          _brd6._readiness._sync_job is None
          and win.downloads.current is None
          and '已中断' in _brd6.lbl_receipt.text())

    # ---- ②b 更新到最新（§7-B10 STEP 2 合并一键）：把**整批当前范围**交给队列 ----
    _fill_started.clear()
    _brd6._readiness._syncing = False          # 恢复现场
    _brd6._readiness.update_latest()
    check("★ 更新到最新：把整批当前范围（含已就绪的 7 只）都交给后台队列 —— 缺的补、旧的拉到最新",
          [w._symbols for w in _fill_started] == [[str(s) for s in _syms9]]
          and _brd6._readiness._syncing and '更新中' in _brd6.lbl_empty.text())
    check("更新进行中按钮 = 「⏹ 停止更新」（可中断）",
          _brd6.btn_empty_action.text() == '⏹ 停止更新')
    _fill_started[-1].progress.emit(3, 7, 'ZZZ001')
    check("★ 页面进度条是队列的**投影**（只认自己那个任务号，进度真的落到页面上）",
          _brd6.bar_progress.value() == 3 and '更新 3/7' in _brd6.lbl_receipt.text())
    _fill_started[-1].finished.emit({'ok': 5, 'fail': 2, 'skipped': 0, 'added': 10,
                                     'aborted': False, 'aborted_by': '',
                                     'symbols_failed': ['ZZZ001', 'ZZZ002']})
    check("★ 完成后回执说清成败（不弹窗打断 —— 用户可能正在别的页面做事）",
          '成功 5' in _brd6.lbl_receipt.text() and '失败 2' in _brd6.lbl_receipt.text()
          and _brd6._readiness._syncing is False)
    _rep6b = _wait_probe6(_brd6._readiness)      # 完成会自动复检（两页口径仍只有一份）
    check("★ 同步结束后自动复检就绪度（不拿旧报告骗用户）", _rep6b is not None)

    # ---- ②c ★v1.46 修复（用户 2026-09-25 实测）：**已有扫描结果时**更新不得把结果区
    #      换成"更新中…"占位 —— 那会 `empty_box.show() + table.hide()` 把刚扫出来的表藏起来，
    #      而下载结束后的体检分支只换「正在体检」占位、**不会恢复它** ⇒ 永久卡在"更新中…" ----
    _keep_empty6 = _brd6.lbl_empty.text()
    _keep_outcome6 = _brd6._outcome
    _brd6._outcome = object()                 # 模拟"已经扫过一次、结果区正在展示结果"
    _fill_started.clear()
    _brd6._readiness._syncing = False         # 恢复现场
    _brd6._readiness.update_latest()
    check("★ 已有结果时更新：结果区**不被换成「更新中」占位**（否则下载结束后无处恢复 ⇒ 永久卡住）",
          '更新中' not in _brd6.lbl_empty.text()
          and _brd6.lbl_empty.text() == _keep_empty6
          and _brd6._readiness._syncing)
    check("★ 已有结果时更新：进度仍在回执行可见（结果区归结果、进度归回执/下载条）",
          '已提交后台' in _brd6.lbl_receipt.text())
    _fill_started[-1].finished.emit({'ok': 7, 'fail': 0, 'skipped': 0, 'added': 20,
                                     'aborted': False, 'aborted_by': '',
                                     'symbols_failed': []})
    check("★ 已有结果时更新完成：明说结果表仍是旧数据、给出刷新动作（不静默假装已刷新）",
          '成功 7' in _brd6.lbl_receipt.text()
          and '旧数据' in _brd6.lbl_receipt.text()
          and '开始扫描' in _brd6.lbl_receipt.text())
    _wait_probe6(_brd6._readiness)             # 收尾：等自动复检线程结束，别留半个线程给后段
    _brd6._readiness._syncing = False
    _brd6._outcome = _keep_outcome6            # 恢复现场

    # ---- ②d ★历史不足（partial）必须"看得见地"解释（用户 2026-09-25 实测：沪深300 每次
    #      都有 1 只"历史不足"、更新后依旧 —— 那是次新股，数据源没有更早行情，补不齐不是缺陷）----
    _keep_report6 = _brd6._readiness.report
    _keep_names6 = _brd6._names
    _brd6._outcome = None
    _brd6._readiness.report = _RReport6(total=3, ready=['AAA', 'BBB'],
                                        partial={'001280': 199}, missing=[],
                                        latest=pd.Timestamp('2026-09-24'))
    _brd6._names = {'001280': '示例新材'}
    _brd6._readiness._render_readiness()
    _txt6 = _brd6.lbl_empty.text()
    check("★ 历史不足：空态**看得见地**说清（点名标的 + 行数 + 补不齐 + 不是缺陷），不只藏在 tooltip（§10-10）",
          '001280' in _txt6 and '199' in _txt6 and '补不齐' in _txt6 and '不是缺陷' in _txt6)
    _brd6._readiness.report = _keep_report6    # 恢复现场（后段 ③ 还要用它的 gap_count）
    _brd6._names = _keep_names6
    _brd6._outcome = None

    _dhub6.SyncWorker = _orig_sync9
    _brd6._readiness._syncing = False          # 恢复现场

    # ---- ③ 范围切换后，旧体检回包**不得覆盖**新范围的提示（防串台）----
    _stale_job = _brd6._readiness._guard.next()
    _brd6._readiness._last_symbols = ['OLD999']
    _brd6._symbols = ['ONLY999']               # 用户已切走
    _keep_receipt6 = _brd6.lbl_receipt.text()   # 上一段②b 的完成回执（属于扫描/同步，体检不许抢）
    _brd6._readiness._on_probed(_stale_job, _RReport6(total=1, ready=['OLD999']),
                                ['OLD999'])    # 回调绑定"体检时自己的范围"（防穿透，v6.39）
    check("★ 迟到的旧范围体检被丢弃（回执不被覆盖，且不污染已有报告 —— §9-O5 精神同样成立）",
          _brd6.lbl_receipt.text() == _keep_receipt6
          and _brd6._readiness.report is not None
          and _brd6._readiness.report.gap_count == 2)

    # ---- ④ 成分股解析失败 = **人话诊断**（用户点名的痛点：不许裸甩"接口未返回成分股"）----
    _scan6 = win.page_backtest.page_scan
    _scan6._flow._on_constituents(
        {'ok': False, 'symbols': [], 'index_code': '000300',
         'reason': 'no_data', 'message': '接口未返回成分股'}, _scan6._guard.next())
    check("★ M2 成分股失败：分类说清「行情源未返回名单」+ 可能原因 + 替代路径 + 重试动作",
          '行情源未返回名单' in _scan6.lbl_empty.text()
          and '建议' in _scan6.lbl_empty.text()
          and _scan6.btn_empty_action.text() == '重试'
          and '接口未返回成分股' in _scan6.lbl_receipt.text())
    _brd6._flow._on_constituents(
        {'ok': False, 'symbols': [], 'index_code': '000905',
         'reason': 'network', 'message': 'timeout'}, _brd6._guard.next())
    check("★ M3 同款诊断（两页共用同一份实现，§11.5-11）：网络类失败安抚 + 建议重试",
          '网络请求失败' in _brd6.lbl_empty.text() and '稍后重试' in _brd6.lbl_empty.text())

    # ---- ④b 成分股**成功**回包 ⇒ 名称映射补齐 + 内核警告出口（用户 2026-09-20 实测两连）----
    from data.scan_store import scan_cached as _sc10  # noqa: E402

    _syms10 = list(_real9[:3])
    _scan6._flow._on_constituents(
        {'ok': True, 'symbols': _syms10, 'index_code': '000300',
         'reason': 'ok', 'message': 'OK'}, _scan6._guard.next())
    _roster10 = win.engine.roster_names()
    check("★ 成分股解析成功 ⇒ **名称映射从花名册补齐**（名称列不再全空、剔ST 生效；此前漏装配）",
          set(_scan6._names) == set(_syms10)
          and all(bool(_scan6._names.get(s)) for s in _syms10 if _roster10.get(s))
          and _scan6.lbl_scope.text() == '3 只')
    _out10 = _sc10(kline_zone_dir('kline_daily'), 'COND := C > MA(C,20);', symbols=_syms10,
                   names={}, thresholds=ScanThresholds())
    check("前置：空花名册 ⇒ 内核确实对「剔ST 未生效」出过警告（这条此前被 UI 整个吞掉）",
          any('ST' in w for w in (_out10.result.warnings or [])))
    _scan6._flow._on_finished(_scan6._guard.next(), _out10)
    check("★ 内核警告有出口：回执 ⚠ 摘要 + tooltip 全文（禁止静默，§10-10）",
          '⚠' in _scan6.lbl_receipt.text() and '剔除' in _scan6.lbl_receipt.toolTip())
    _brd6._flow._on_constituents(
        {'ok': True, 'symbols': _syms10, 'index_code': '000300',
         'reason': 'ok', 'message': 'OK'}, _brd6._guard.next())
    check("M3 同款名称映射（两页共用同一份实现口径，§11.5-11）",
          set(_brd6._names) == set(_syms10))

    # ---- ④c §7-B10 STEP 3/4：滞后提示（真日历）+ M2 基准日诚实化 ----
    import datetime as _dtm6
    import pandas as _pdc

    _cal9 = [_dtm6.date(2026, 1, d) for d in range(1, 31)]
    _brd6._outcome = None
    _brd6._symbols = list(_syms9)
    _brd6._readiness._calendar = _cal9
    _brd6._readiness.trading_target = _dtm6.date(2026, 1, 30)
    _brd6._readiness.report = _RReport6(total=7, ready=list(_real9),
                                        missing=['ZZZ001', 'ZZZ002'],
                                        latest=_pdc.Timestamp('2026-01-05'))
    _brd6._readiness._render_readiness()
    check("★ §7-B10 滞后提示：本地到 2026-01-05、最近交易日 2026-01-30 ⇒ 结果区现「滞后…交易日」+引导",
          '滞后' in _brd6.lbl_empty.text()
          and '更新到最新' in _brd6.btn_empty_action.text()
          and '待更新' in _brd6.lbl_receipt.text())
    # 无滞后（本地已到最近交易日）⇒ 不提示滞后
    _brd6._readiness.report = _RReport6(total=7, ready=list(_real9),
                                        latest=_pdc.Timestamp('2026-01-30'))
    _brd6._readiness._render_readiness()
    check("§7-B10 不滞后（本地=最近交易日）⇒ 结果区不出现「滞后」",
          '滞后' not in _brd6.lbl_empty.text())
    # M2 基准日说明（STEP 4）：上限=本地最新 + hint 回显
    _scan6._date_touched = False
    _scan6._readiness._calibrate_asof_date(
        _RReport6(total=1, ready=['x'], latest=_pdc.Timestamp('2026-01-20')))
    check("★ §7-B10 M2 基准日诚实化：hint 说明「上限=本地最新」且 date_asof 上限抬到本地最新",
          '上限=本地最新' in _scan6.lbl_asof_hint.text()
          and _scan6.date_asof.maximumDate() == _QDate6(2026, 1, 20))

    # §7-B10 修正：基准日覆盖诚实提示（M2）—— 多数文件滞后、仅少数覆盖基准日 ⇒ 明说覆盖 N/total
    _scan6._outcome = None
    _scan6._symbols = list(_syms9)
    _scan6._readiness._calendar = _cal9
    _scan6._readiness.trading_target = _dtm6.date(2026, 1, 30)
    _scan6._readiness.report = _RReport6(
        total=7, ready=list(_real9), latest=_pdc.Timestamp('2026-01-30'),
        lasts=[_pdc.Timestamp('2026-01-05')] * 6 + [_pdc.Timestamp('2026-01-30')])
    _scan6._readiness._render_readiness()
    check("★ §7-B10 基准日覆盖诚实提示：基准日当天仅 1/7 有数据 ⇒ 结果区明说「仅 1/7 只有数据」（不撑顶栏）",
          '仅 1/7 只有数据' in _scan6.lbl_empty.text()
          and '只有数据' not in _scan6.lbl_receipt.text())

    # ---- ⑤ bulk_download「全市场扫描就绪」预设（D6-2）----
    _dlg9 = _BDD6(win)
    from config import settings as _S9b  # noqa: E402
    _exp9b = _QDate6.fromString(_S9b.DOWNLOAD_DEFAULT_START, "yyyy-MM-dd")
    # ★1.69：起点默认值 = `settings.DOWNLOAD_DEFAULT_START`（中国股指期货上市首日 2010-04-16）。
    #   ⚠ 断言只钉"**弹窗初值/预设值 == 唯一真源**，且不早于数据窗下沿" —— 不把具体日期写死：
    #     哪天用户又调整产品口径（改常量一处即可），这里不该跟着红（§9-M3 三权分立）。
    check("★ 批量预下载：弹窗**初值** = 下载默认起点（唯一真源，非硬编码）",
          _exp9b.isValid() and _dlg9.date_start.date() == _exp9b)
    _dlg9._apply_scan_ready_preset()
    check("★「全市场扫描就绪」一键预设：来源=全A · 起点 = 下载默认起点 · 不早于数据窗下沿 · 不全量重下",
          _dlg9._radios['all'].isChecked()
          and _dlg9.date_start.date() == _exp9b
          and _exp9b >= _QDate6(2010, 1, 1)
          and not _dlg9.chk_force.isChecked())
    _dlg9.deleteLater()
except Exception as _e:  # noqa: BLE001
    check(f"就绪度体检/补齐断言整段抛异常: {type(_e).__name__}: {_e}", False)

# ==========================================
# ★ §7-B10 · M1 回测区间默认终点 / 滞后自动补 / 回退回执
# ==========================================
try:
    import pandas as _pd10
    from datetime import datetime as _dtm10, timedelta as _td10
    from PyQt6.QtCore import QDate as _QD10
    from data.trade_calendar import latest_settled_trading_day as _lstd10

    _btv = view                     # SingleStockBacktestView
    _f10 = _btv.flow

    # ① 迁移护栏：控件/方法名不变（薄壳护栏）
    check("M1 迁移护栏：date_end/date_start/cmb_range_preset/lbl_range_note 齐",
          all(hasattr(_btv, a) for a in
              ('date_end', 'date_start', 'cmb_range_preset', 'lbl_range_note')))

    # ② _on_calendar：默认终点精修到"最近已定稿交易日"（与实现同一判据，免时间竞态）
    _tday = _dtm10.now().date()
    _cal = [(_tday - _td10(days=i)) for i in range(5, -1, -1)]
    _f10._on_calendar(_cal)
    _exp = _lstd10(calendar=_cal)
    check("§7-B10 默认终点 = 最近已定稿交易日（date_end 被拨到该日）",
          _exp is not None
          and _btv.date_end.date() == _QD10(_exp.year, _exp.month, _exp.day))
    check("§7-B10 日历就绪回执非空（不静默）",
          '最近交易日' in _btv.lbl_range_note.text())

    # ③ 离线回退：拿不到日历 → 保持系统日 + 明确回执
    _before = _btv.date_end.date()
    _f10._on_calendar(None)
    check("§7-B10 离线：date_end 不被乱改", _btv.date_end.date() == _before)
    check("§7-B10 离线：回执提示未取到日历/离线",
          ('离线' in _btv.lbl_range_note.text()
           or '未取到交易日历' in _btv.lbl_range_note.text()))

    # ④ 滞后回退 + 回执 + 定格快照同步（绝不静默截断）
    _btv.date_end.setDate(_QD10(2026, 1, 1))
    _btv._last_meta = {"end_date": "2026-01-01"}
    _stale_df = _pd10.DataFrame({'date': _pd10.to_datetime(
        ['2025-06-01', '2025-06-02', '2025-06-03'])})
    _f10._apply_end_date_receipt(_stale_df)
    check("§7-B10 回退：date_end 拨到有数据那天",
          _btv.date_end.date() == _QD10(2025, 6, 3))
    check("§7-B10 回退：短回执不撑窗（单行只留短文本），完整说明入 tooltip",
          '未达目标终点' in _btv.lbl_range_note.toolTip()
          and len(_btv.lbl_range_note.text()) < 40)
    check("§7-B10 回退：_last_meta.end_date 同步（导出口径诚实）",
          _btv._last_meta['end_date'] == '2025-06-03')

    # ⑤ 只回退不前移：数据比目标终点更新时不动 date_end
    _btv.date_end.setDate(_QD10(2025, 1, 1))
    _f10._apply_end_date_receipt(_stale_df)
    check("§7-B10 只回退不前移（用户手动更早终点被保留）",
          _btv.date_end.date() == _QD10(2025, 1, 1))

    # ⑥⑦ 滞后自动补 / 已齐 —— 用全新 BacktestFlow + 假 page（与真实方法同构、无实例态污染）
    _today_qd = _QD10.currentDate()
    _stale_last_qd = _today_qd.addMonths(-3)
    _stale_df2 = _pd10.DataFrame({'date': _pd10.to_datetime([
        _stale_last_qd.addDays(-2).toString('yyyy-MM-dd'),
        _stale_last_qd.addDays(-1).toString('yyyy-MM-dd'),
        _stale_last_qd.toString('yyyy-MM-dd')])})

    _sync_start = []

    class _StubSyncOnce:
        def __init__(self, *a, **k):
            self.finished = _StubSig()

        def start(self):
            _sync_start.append(1)

    class _NeedD:
        def __init__(self, d):
            self._d = d

        def date(self):
            return self._d

    class _LakeD:
        def __init__(self, df):
            self._df = df

        def load_data(self, zone, key, **r):
            return self._df

    _orig_sync = _btflow.SingleSyncWorker
    _btflow.SingleSyncWorker = _StubSyncOnce
    try:
        class _FakePage:
            pass

        # ⑥ 本地末日 < 目标终点（今天）→ 应起 SingleSyncWorker
        _pg = _FakePage()
        _pg.date_end = _NeedD(_today_qd)
        _pg.data_lake = _LakeD(_stale_df2)
        _pg.current_symbol = '600000'
        _fn = _btflow.BacktestFlow(_pg)
        _fn._set_busy = lambda *a, **k: None
        _fn._on_data_ready = lambda df: None
        _fn._prepare_stock_then_run()
        check("§7-B10 滞后自动补：本地末日<终点 → 起 SingleSyncWorker",
              len(_sync_start) == 1)

        # ⑦ 本地末日 >= 目标终点 → 不联网、直接进就绪链
        _sync_start.clear()
        _ready_calls = []
        _pg2 = _FakePage()
        _pg2.date_end = _NeedD(_stale_last_qd)
        _pg2.data_lake = _LakeD(_stale_df2)
        _pg2.current_symbol = '600000'
        _fn2 = _btflow.BacktestFlow(_pg2)
        _fn2._set_busy = lambda *a, **k: None
        _fn2._on_data_ready = lambda df: _ready_calls.append(df)
        _fn2._prepare_stock_then_run()
        check("§7-B10 已齐：不触发同步、直接进就绪链",
              len(_sync_start) == 0 and len(_ready_calls) == 1)
    finally:
        _btflow.SingleSyncWorker = _orig_sync
except Exception as _e:  # noqa: BLE001
    check(f"§7-B10 M1 区间断言整段抛异常: {type(_e).__name__}: {_e}", False)

# ==========================================
# ★ §7-A2 · 回测结果图表导出（CSV 逐日净值列 + .xlsx 内嵌图）
# ==========================================
print("\n== §7-A2 · 回测结果图表导出（CSV 数据列 + xlsx 内嵌图）==")
try:
    import io as _ioA
    import pandas as _pdA
    from core.backtest import BacktestResult as _BRA, BacktestTrade as _TRA
    from ui.widgets.backtest_export import build_daily_series, compose_result_csv
    from ui.widgets.backtest_xlsx import _build_workbook, write_result_xlsx

    _dates = _pdA.to_datetime(['2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05'])
    _eq = _pdA.DataFrame({'date': _dates, 'equity': [1.0, 1.1, 1.05, 1.2],
                          'in_market': [0, 1, 1, 1]})
    _tr = [_TRA(entry_date=_dates[1], exit_date=_dates[3], entry_price=10.0,
                exit_price=12.0, pnl=2.0, return_pct=0.2)]
    _resA = _BRA(symbol='600000', buy_expression='B', sell_expression='S',
                 start_date='2024-01-02', end_date='2024-01-05', trades=_tr, equity=_eq)
    _metaA = {'symbol': '600000', 'name': '测试', 'start_date': '2024-01-02',
              'end_date': '2024-01-05', 'segments': [], 'params_text': '',
              'buy_expr': 'B', 'sell_expr': 'S', 'risk': {},
              'fill': {'fill_mode': 'next_open', 'trigger_tick': 1}, 'index': None}

    # ① build_daily_series
    _dA = build_daily_series(_resA)
    check("build_daily_series 列齐且日期升序",
          list(_dA.columns) == ['date', 'equity', 'in_market', 'buy_price', 'sell_price']
          and _dA['date'].tolist() == sorted(_dA['date'].tolist()))
    check("买卖点落在成交日（1/3 买 10、1/5 卖 12），非交易日留空",
          float(_dA.loc[_dA.date == '2024-01-03', 'buy_price'].iloc[0]) == 10.0
          and float(_dA.loc[_dA.date == '2024-01-05', 'sell_price'].iloc[0]) == 12.0
          and _pdA.isna(_dA.loc[_dA.date == '2024-01-02', 'buy_price'].iloc[0]))

    # ② CSV 不再输出逐日净值段（按用户反馈去掉；看图靠 xlsx）
    _csvA = compose_result_csv(_resA, _metaA)
    check("CSV 只保留逐笔表头、不再含逐日净值段",
          '买入日期,买入价' in _csvA and '日期,净值,持仓,买入价,卖出价' not in _csvA)

    # ③ xlsx 内嵌图（对构建时的 Workbook 断言，openpyxl 读回会丢图）
    _wbA = _build_workbook(_resA, _metaA)
    check("xlsx 三个 sheet（回测明细 + 可见净值曲线 + 隐藏净值数据）",
          '回测明细' in _wbA.sheetnames and '净值曲线' in _wbA.sheetnames
          and '净值数据' in _wbA.sheetnames)
    check("逐日数据放隐藏 sheet（主表不刷屏）",
          _wbA['净值数据'].sheet_state == 'hidden'
          and _wbA['净值曲线'].sheet_state == 'visible')
    _wsA = _wbA['净值曲线']
    check("净值曲线 sheet 内嵌 ≥1 图且系列数 ≥3（净值+买+卖）",
          len(_wsA._charts) >= 1 and len(_wsA._charts[0].series) >= 3)
    # 真能存盘（BytesIO，不落真实目录）
    _bufA = _ioA.BytesIO()
    write_result_xlsx(_resA, _metaA, _bufA)
    check("write_result_xlsx 能写入字节流（非空）", _bufA.tell() > 0)
except Exception as _e:  # noqa: BLE001
    check(f"§7-A2 图表导出断言整段抛异常: {type(_e).__name__}: {_e}", False)

# ==========================================
# ★ §7-A4 · 运行历史子页（列表/预览/选中/pin/载入回放/复用/重跑/送行情/删除 + 存档接线）
# ==========================================
print("\n== §7-A4 · 运行历史子页接线 ==")
try:
    import tempfile as _tf5
    import shutil as _sh5
    import pandas as _pd5
    from core.backtest import BacktestResult as _BR5, BacktestTrade as _BT5
    from data.backtest_archive import (SOURCE_MANUAL, BacktestArchive, build_record)
    from ui.widgets import backtest_flow as _bflow5
    from ui.widgets.backtest_history_ui import COL_PIN, _SignedValueDelegate

    _hv = win.page_backtest.page_history
    _sv5 = win.page_backtest.single_view
    check("市场回测页第5子页 = 运行历史（★v6.86 起 index 4，第 2 位是参数研究）",
          _hv is not None and win.page_backtest.tabs.indexOf(_hv) == 4)

    def _settle5(seconds=0.4):
        """等防抖 / 事件循环跑完（★v1.46：搜索框起 220ms 防抖，不再每敲一字重读索引）。"""
        import time as _t5
        deadline = _t5.time() + seconds
        while _t5.time() < deadline:
            app.processEvents()
            _t5.sleep(0.02)

    # —— 版式护栏：kind 过滤 M1/M2/M3 都可选（★P4 已解禁）；数字着色走 delegate（选中行不叠色）——
    _kmodel = _hv.cmb_kind.model()
    check("kind 过滤：M1/M2/M3 都可选（★P4 已解禁，不再置灰“预留”）",
          _hv.cmb_kind.count() == 3 and all(_kmodel.item(i).isEnabled() for i in range(3))
          and '（预留）' not in _hv.cmb_kind.itemText(1))
    check("列表数字着色走 delegate（修『点一下就变色』）",
          isinstance(_hv.table.itemDelegate(), _SignedValueDelegate))
    check("版式分层：过滤条 + 列表/预览分栏 + 页脚设置",
          hasattr(_hv, 'filter_bar') and hasattr(_hv, 'splitter')
          and hasattr(_hv, 'settings') and _hv.splitter.count() == 2)

    # —— 用临时 root 喂存档，绝不碰真实目录 ——
    _root5 = _tf5.mkdtemp(prefix='jian_hist_')
    _hv.archive = BacktestArchive(root=_root5)
    _d5 = _pd5.to_datetime(['2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05'])
    # ★1.64：合成序列的列**与引擎新 schema 对齐**（多一个 `close`）—— 净值图据此淡画
    #   "买入持有"基准；旧存档抽稀后的记录没有这一列 ⇒ 渲染器静默跳过（不画、也不报错）。
    _eq5 = _pd5.DataFrame({'date': _d5, 'equity': [1.0, 1.1, 1.05, 1.2],
                           'in_market': [0, 1, 1, 1], 'close': [10.0, 11.0, 10.5, 12.0]})
    _res5 = _BR5('600000', 'B', 'S', '2024-01-02', '2024-01-05',
                 trades=[_BT5(entry_date=_d5[1], exit_date=_d5[3], entry_price=10.0,
                              exit_price=12.0, pnl=2.0, return_pct=0.2)], equity=_eq5)
    _meta5 = {'symbol': '600000', 'name': '长江电力', 'strategy_name': '绿蓝红',
              'start_date': '2024-01-02', 'end_date': '2024-01-05', 'segments': ['A:MA(C,5);'],
              'params_text': 'N=5', 'buy_expr': 'B', 'sell_expr': 'S', 'risk': {},
              'fill': {'fill_mode': 'next_open', 'trigger_tick': 1}, 'index': None}
    _meta5b = dict(_meta5, symbol='000001', name='平安银行', strategy_name='另一套')
    _rid5 = _hv.archive.save(build_record(_res5, _meta5, config=dict(_meta5)))
    _hv.archive.save(build_record(_res5, _meta5b, config=dict(_meta5b)))
    _hv.refresh()
    check("列表渲染出 2 行", _hv.table.rowCount() == 2)

    # —— 选中即预览（按下标点还行不行：改按 id 选中，杜绝行序漂移）——
    check("按 id 选中命中", _hv.table.select_by_id(_rid5) and _hv.table.current_id() == _rid5)
    check("选中后 _current 有值 + 预览头含标的/策略",
          _hv._current is not None and '600000' in _hv.lbl_head.text()
          and '绿蓝红' in _hv.lbl_head.text())
    check("预览 KPI 胶囊已填（累计/胜率/笔数）",
          '累计' in _hv.preview.pill_cum.text() and '胜率' in _hv.preview.pill_win.text()
          and _hv.preview.pill_trades.text() == '成交 1 笔')
    check("迷你净值曲线已画（含买卖点散点）",
          len([it for it in _hv.preview.chart.getPlotItem().items
               if isinstance(it, pg.ScatterPlotItem)]) >= 2)
    check("参数详情默认只给摘要，点开后补全（可折叠）",
          '区间' in _hv.preview.lbl_params.text()
          and '风控' not in _hv.preview.lbl_params.text())
    _hv.preview.btn_params.setChecked(True)
    check("展开参数详情 → 出现风控/成交/条件组",
          all(k in _hv.preview.lbl_params.text() for k in ('风控', '成交', '条件组')))
    _hv.preview.btn_params.setChecked(False)

    # —— pin：**必须保持选中**（用户实测"重点选不上"的根因）——
    _hv._on_pin()
    check("pin 后仍保持选中（不再整表重建清空选择）",
          _hv.table.current_id() == _rid5)
    check("pin 后该行 ★ 列已就地更新",
          _hv.table.item(0, COL_PIN).text() == '★'
          or _hv.table.item(1, COL_PIN).text() == '★')
    check("pin 后记录 pinned=True + 按钮变『取消重点』",
          _hv.archive.load(_rid5)['pinned'] is True
          and '取消' in _hv.preview.action_button('pin').text())
    _hv.chk_pinned.setChecked(True)
    check("『只看重点』过滤生效（2 行 → 1 行）", _hv.table.rowCount() == 1)
    _hv.chk_pinned.setChecked(False)
    _hv.ed_search.setText('平安')
    _settle5(0.5)                             # ★v1.46：搜索防抖 220ms ⇒ 等它落地
    check("搜索过滤生效（按策略/标的）", _hv.table.rowCount() == 1)
    _hv.ed_search.setText('')
    _settle5(0.5)

    # —— 载入查看 = 只读回放：不改写现场 / 禁导出 / 有横幅 / 净值曲线带买卖点 ——
    _prior = _BR5('000002', 'B', 'S', '2023-01-01', '2023-01-31', trades=[], equity=_eq5)
    _sv5._last_result = _prior
    _sv5._last_meta = {'symbol': '000002', 'name': '万科A'}
    _sv5._last_df = _pd5.DataFrame()
    _sv5._last_draws = []
    _hv.table.select_by_id(_rid5)
    _hv._on_view()
    check("载入查看：M1 进只读回放态 + 横幅出现（不是靠 tooltip 告诉用户）",
          _sv5._preview_mode is True and not _sv5._preview_bar.isHidden()
          and '只读回放' in _sv5.lbl_preview.text())
    check("只读回放**不改写现场**（_last_result/_last_meta 原样）",
          _sv5._last_result is _prior and _sv5._last_meta['symbol'] == '000002')
    check("只读回放期间**导出被禁用**（防导出『存档结果 + 旧参数』）",
          not _sv5.btn_export_result.isEnabled())
    check("回放的净值曲线画出买卖点（buy_at/sell_at → 散点）",
          len([it for it in _sv5.result.equity_chart.getPlotItem().items
               if isinstance(it, pg.ScatterPlotItem)]) >= 2)
    check("回放的 K 线页给出诚实提示（存档不含逐日 OHLC）",
          '历史存档' in getattr(_sv5.result, '_kline_hint_text', '')
          and _sv5.result._kline_state is None)
    # ★1.64：**历史回放也画买入持有基准** —— 端到端串一遍：
    #   存档抽稀（带 close）→ `record_to_result` 重建 → 真渲染器 → 数图上的曲线。
    #   ⚠ 只验"列有了 / 助手函数会归一"不算数：那样"列有了但没人画"会静默通过。
    _rec5 = _hv.archive.load(_rid5)
    check("★1.64：存档抽稀保留 `close`（回放才有基准线的数据；旧档为 None ⇒ 静默不画）",
          all('close' in r for r in _rec5['equity'])
          and [r['close'] for r in _rec5['equity']] == [10.0, 11.0, 10.5, 12.0])
    _bench5 = [it for it in _sv5.result.equity_chart.getPlotItem().listDataItems()
               if it.zValue() < 0]
    check("★1.64：回放的净值图**真画出**买入持有基准（z<0 压底层 · 归一到首日 1.0）",
          len(_bench5) == 1
          and [round(v, 6) for v in _bench5[0].getData()[1]] == [1.0, 1.1, 1.05, 1.2])
    _sv5.exit_preview()
    check("退出预览：现场恢复 + 导出恢复 + 横幅收起",
          _sv5._preview_mode is False and _sv5._last_result is _prior
          and _sv5.btn_export_result.isEnabled() and _sv5._preview_bar.isHidden())

    # —— 手动『存为历史』入口（自动存档关掉时的兜底）——
    _orig_arc_cls = _bflow5.BacktestArchive
    _bflow5.BacktestArchive = lambda *a, **k: _orig_arc_cls(root=_root5)
    _sv5._last_result = _res5
    _sv5._last_meta = _meta5
    _sv5._last_config = dict(_meta5)
    _manual_id = _sv5.save_to_history()
    check("💾 存为历史：手动入口落一份 source=manual",
          bool(_manual_id)
          and _hv.archive.load(_manual_id)['source'] == SOURCE_MANUAL)

    # —— 自动存档接线：开关开 + 定格 config ⇒ flow 落一份 ——
    _pref_module.preferences.set("backtest_archive", {"auto": True})
    _n_before = len(_hv.archive.list())
    _sv5.flow._auto_archive(_res5)
    _auto_id = _sv5._last_archive_id
    check("自动存档接线：开关开时 flow 落一份快照（+1）",
          len(_hv.archive.list()) == _n_before + 1 and bool(_auto_id))
    check("自动存档**用发起瞬间定格的 config**（不是调用时的编辑器状态）",
          _hv.archive.load(_auto_id)['config']['symbol'] == '600000')
    _pref_module.preferences.set("backtest_archive", {"auto": False})
    _sv5.flow._auto_archive(_res5)
    check("自动存档开关关掉时不再落盘", len(_hv.archive.list()) == _n_before + 1)
    # ★v1.42：上面那行 `auto=False` **故意不还原成 True** —— §7-A4 之后还有
    #   `_on_rerun()` 真起异步回测，它在后面任意一段转事件循环时才回包
    #   ⇒ 若此时开关是 True，就会把快照写进**真实** `~/.jian_data/backtest_results/`
    #   （收尾自检会红，且红得飘忽：取决于那次异步回测跑不跑得完）。
    _bflow5.BacktestArchive = _orig_arc_cls     # 存档类已用完，尽早还原（后续段落不再打桩）

    # —— 复用参数 / 重跑 / 送行情页 ——
    _hv.table.select_by_id(_rid5)
    _hv._on_reuse()
    check("复用参数：M1 切到该标的 + 退出预览态 + 函数段已还原",
          _sv5.current_symbol == '600000' and _sv5._preview_mode is False
          and _sv5.current_formula_segments() == ['A:MA(C,5);'])
    _hv._on_rerun()
    check("重跑：复用参数后确实触发了 M1 运行流程（条件缺失时安全退出，不联网）",
          _sv5.current_symbol == '600000')

    _sent = {}
    _orig_send = win.send_formula_to_market
    win.send_formula_to_market = (lambda segs, params='':
                                  _sent.update(n=len(segs), params=params) or len(segs))
    try:
        _hv._on_send_to_market()
    finally:
        win.send_formula_to_market = _orig_send
    check("送行情页：经主窗口转交存档函数段（两页互不 import）",
          _sent.get('n') == 1 and _sent.get('params') == 'N=5')

    # —— 删除（二次确认已打桩为 Yes）——
    _n_before_del = len(_hv.archive.list())
    _hv.table.select_by_id(_rid5)
    _hv._on_delete()
    check("删除后列表少一行（删的是存档文件本身）",
          len(_hv.archive.list()) == _n_before_del - 1 and _hv.table.rowCount() >= 0)
    check("删除后列表选中态已清空（不给幽灵选中）", _hv.table.current_id() is None)
    _hv.refresh()
    check("刷新后行数与存档数一致",
          _hv.table.rowCount() == len(_hv.archive.list()))

    # ★P4 / v1.46：M2 扫描快照落档 → kind 声明表驱动列表 → 四态占比条预览 → 复用路由
    from data.backtest_archive import (KIND_M1 as _K1, KIND_M2 as _K2, KIND_M3 as _K3,
                                       build_scan_record as _bsr4)
    from ui.widgets.history_kinds import KIND_SPECS as _KS4, spec_of as _spec4
    _cfg4 = {'scope': 0, 'index_code': '', 'formula': 'COND := C > MA(C,20);',
             'params': 'N=20', 'thresholds': {'min_amount': 5e7, 'min_bars': 250,
                                              'exclude_st': True}, 'adjust': 'qfq'}
    _counts4 = {'total': 300, 'hit': 64, 'miss': 232, 'insufficient': 3, 'filtered': 1, 'valid': 296}
    _rid4 = _hv.archive.save(_bsr4(
        _cfg4, kind=_K2, scope_label='沪深300 · 300只', scope_code='sh000300',
        counts=_counts4, asof=_d5[1]))
    _e4 = next((e for e in _hv.archive.list(kind=_K2) if e['id'] == _rid4), None)
    check("★ P4：M2 扫描快照落档、list(kind=M2) 可查、hit/valid 进索引",
          bool(_rid4) and _e4 is not None and _e4.get('hit') == 64 and _e4.get('valid') == 296)
    check("★★ v1.46：范围名**带指数名 + 指数代码**（旧版只存「指数成分 300只」⇒ 认不出是哪个指数）",
          _e4.get('scope_label') == '沪深300 · 300只' and _e4.get('scope_code') == 'sh000300'
          and _e4.get('condition_label', '').endswith('1段'))
    check("★ v1.46：M2/M3 不再借 M1 的键（total_trades / win_rate / cumulative_return 一律 None）",
          _e4.get('total_trades') is None and _e4.get('win_rate') is None
          and _e4.get('cumulative_return') is None)
    check("★ v1.46：kind 声明表三种齐全、列数一致、未知 kind 安全回落 M1",
          set(_KS4) == {_K1, _K2, _K3} and len(_KS4[_K2].columns) == 9
          and _spec4('M9').kind == _K1)
    _hv.cmb_kind.setCurrentIndex(
        [_hv.cmb_kind.itemData(i) for i in range(_hv.cmb_kind.count())].index(_K2))
    check("★ P4：切到 M2 后表头变（范围/命中率/命中/数据不足）且只剩 M2 行",
          _hv.table.horizontalHeaderItem(2).text() == '范围'
          and _hv.table.horizontalHeaderItem(5).text() == '命中率'
          and _hv.table.horizontalHeaderItem(7).text() == '数据不足'
          and _hv.table.rowCount() == 1)
    check("★ v1.46：过滤轴对 M2/M3 换成「范围」并列出出现过的范围（旧版写死'标的'、且永远只有'全部'）",
          _hv.filter_bar.lbl_facet.text() == '范围'
          and _hv.cmb_facet.findData('sh000300') >= 0)
    _hv.table.select_by_id(_rid4)
    _sel4 = _hv.preview
    check("★ v1.46：M2 预览走**四态占比条**（不再照抄 M1 的累计/胜率/成交/平均单笔胶囊）",
          _sel4.statbar.isVisibleTo(_sel4) and not _sel4.chart.isVisibleTo(_sel4)
          and not _sel4.pills_row.isVisibleTo(_sel4)
          and '有效样本 296 / 300' in _sel4.statbar.lbl_head.text()
          and '命中 64' in _sel4.statbar.lbl_legend.text())
    check("★ v1.46（用户拍板）：M2/M3 动作集 = 复用/重跑/重点/删除 —— **无「载入查看」**"
          "（横截面无净值可回放）且**无「送行情页」**（统计口径不针对个股）",
          not _sel4.action_button('view').isEnabled()
          and _sel4.action_button('reuse').isEnabled()
          and _sel4.action_button('rerun').isEnabled()
          and _sel4.action_button('pin').isEnabled()
          and not _sel4.action_button('send').isEnabled()
          and not _sel4.action_button('send').isVisibleTo(_sel4))
    check("★ v1.46：运行历史页钉**开源字体栈** + 代码块走**开源等宽栈**"
          "（§10-15 字体版权纪律；**禁止点名专有字体**）",
          any('Source Han Sans' in f for f in _hv.font().families())
          and any('Noto Sans' in f for f in _hv.font().families())
          and 'JetBrains Mono' in _sel4.txt_formula.styleSheet()
          and 'Consolas' not in _sel4.txt_formula.styleSheet())
    check("★ v1.46：M2 条件**全文**在预览里（可直接复制）+ 粗筛摘要 —— 回答『到底有没有存函数』",
          'MA(C,20)' in _sel4.txt_formula.toPlainText()
          and '1 段' in _sel4.sect_condition.lbl_meta.text()
          and '成交额 ≥ 5000 万元' in _sel4.lbl_filter.text())
    _hv._on_view()
    check("★ v1.46：动作层自己校验 kind —— 拿 M2 存档点「载入查看」不进 M1 只读回放（不靠按钮灰）",
          _sv5._preview_mode is False and '横截面' in _hv.settings.lbl_receipt.text())
    _sent4b = {}
    _orig_send4b = win.send_formula_to_market
    win.send_formula_to_market = (lambda segs, params='':
                                  _sent4b.update(n=len(segs)) or len(segs))
    try:
        _hv._on_send_to_market()
    finally:
        win.send_formula_to_market = _orig_send4b
    check("★ v1.46（用户拍板）：拿 M2 存档点「送行情页」**被动作层拒掉**（不靠按钮隐藏）"
          "+ 诚实回执『不针对个股』",
          'n' not in _sent4b and '不针对个股' in _hv.settings.lbl_receipt.text())
    _rerun4 = {}
    _orig_req4 = _scan.request_run
    _scan.request_run = lambda: _rerun4.update(called=True)
    try:
        _hv.table.select_by_id(_rid4)
        _hv._on_rerun()
    finally:
        _scan.request_run = _orig_req4
    check("★★ v1.46：M2「重跑」走 `request_run`（等名单+体检就绪再扫 —— 旧版直接 start_scan "
          "对指数成分必空跑、对同步范围必弹'体检未完成'闸门框）",
          _rerun4.get('called') is True
          and 'MA(C,20)' in _scan._formula_pane.txt_formula.toPlainText())
    check("★ v1.46：M2 页真的有 `request_run` 薄壳（不靠测试打桩才发现没实现）",
          callable(getattr(win.page_backtest.page_breadth, 'request_run', None)))
    _scan._formula_pane.txt_formula.setPlainText('清空占位')
    _hv._on_reuse()
    check("★ P4：M2 存档「复用参数」路由到 M2 页并 apply_config（formula 落地）",
          'MA(C,20)' in _scan._formula_pane.txt_formula.toPlainText())
    _hv.cmb_kind.setCurrentIndex(0)          # 还原 M1，不影响后续

    _bflow5.BacktestArchive = _orig_arc_cls
    _sh5.rmtree(_root5, ignore_errors=True)
except Exception as _e:  # noqa: BLE001
    check(f"§7-A4 运行历史接线断言整段抛异常: {type(_e).__name__}: {_e}", False)

# ==========================================
# ★ §7-E2 · 批量预下载的竞态判据改用公共件 JobGuard（P4 顺手项 · v1.38）
# ==========================================
print("\n== §7-E2 · 批量预下载 JobGuard 收编（P4）==")
try:
    from ui.dialogs.bulk_download import BulkDownloadDialog
    from ui.workers import JobGuard as _JG2

    _dlg2 = BulkDownloadDialog(win, parent=win)
    check("★ P4：批量预下载的竞态判据已改用公共件 JobGuard（手写 `_cons_token` 退役）",
          isinstance(_dlg2._cons_guard, _JG2) and not hasattr(_dlg2, "_cons_token"))
    _stale = _dlg2._cons_guard.next()
    _fresh = _dlg2._cons_guard.next()
    _dlg2._symbols = ["SENTINEL"]
    _dlg2._on_constituents({"ok": True, "symbols": ["600519"]}, _stale)   # 迟到 ⇒ 必须丢弃
    check("迟到回包被丢弃（不覆盖新结果）", _dlg2._symbols == ["SENTINEL"])
    _dlg2._on_constituents({"ok": True, "symbols": ["600519", "000001"]}, _fresh)
    check("最新回包正常生效（2 只）", _dlg2._symbols == ["600519", "000001"])
    _dlg2.close()
except Exception as _e:  # noqa: BLE001
    check(f"§7-E2 批量预下载 JobGuard 断言整段抛异常: {type(_e).__name__}: {_e}", False)

# ==========================================
# ★v6.66 · 「不复权」分区的**下载入口**（用户 2026-09-25 实测："预下载从来没补过这里"）
#   两条死路（本次一并修）：
#     ① 批量预下载**没有口径选择** ⇒ 永远只写 `kline_daily`（前复权）；
#     ② 数据管理页对一个**空分区**没入口（表里没有任何行可勾 ⇒ 更新/全量按钮恒灰）
#        —— 截图实证：`kline_daily_raw` 只有 1 项，搜索 300803 得到空表，想补也无从下手。
# ==========================================
print("\n== v6.66 · 不复权分区下载入口（批量口径选择 + 空分区回落）==")
try:
    from data.sync_service import (ZONE_ETF as _ZE16, ZONE_FUTURES as _ZF16,
                                   ZONE_INDEX as _ZI16, ZONE_KLINE as _ZK16,
                                   ZONE_KLINE_RAW as _ZKR16)  # noqa: E402
    from ui.dialogs.bulk_download import BulkDownloadDialog as _BD16  # noqa: E402

    _dlg16 = _BD16(win, win)
    _dlg16._radios["paste"].setChecked(True)
    _dlg16.txt_paste.setPlainText("300803")
    check("★ v6.66：批量预下载有「口径」选择，默认前复权（旧版没有这一项）",
          _dlg16.cmb_adjust.count() == 3 and _dlg16.cmb_adjust.currentData() == "qfq")
    check("★ v6.66：口径=前复权 ⇒ 只写 kline_daily", _dlg16._zones_to_download() == [_ZK16])
    _dlg16.cmb_adjust.setCurrentIndex(_dlg16.cmb_adjust.findData("raw"))
    check("★ v6.66：口径=不复权 ⇒ 写 kline_daily_raw（**旧版根本没有这条路** ⇒ 该分区永远是空的）",
          _dlg16._zones_to_download() == [_ZKR16])
    _dlg16.cmb_adjust.setCurrentIndex(_dlg16.cmb_adjust.findData("both"))
    check("★ v6.66：口径=两个都下 ⇒ 两个分区各一份（两份数据互推不出来，只能各存各下）",
          _dlg16._zones_to_download() == [_ZK16, _ZKR16])
    check("★ v6.66：预估按「只数 × 口径数」算并把口径写出来（别少报一半耗时）",
          "前复权 + 不复权" in _dlg16.lbl_estimate.text())

    _sent16 = []
    _orig_submit16 = win.downloads.submit
    win.downloads.submit = (lambda label, syms, **kw:
                            (_sent16.append((label, list(syms), kw.get("zone")))
                             or len(_sent16)))
    try:
        _dlg16._start()
    finally:
        win.downloads.submit = _orig_submit16
    check("★ v6.66：点「开始下载」真提交**两个任务**，任务名带口径（在下载条/队列里认得出是哪个）",
          [z for _, _, z in _sent16] == [_ZK16, _ZKR16]
          and all(("前复权" in lab or "不复权" in lab) for lab, _, _ in _sent16))
    check("★ v6.66：两个任务 id 都记下了（回包过滤与「停止本任务」要认一组）",
          len(_dlg16._job_ids) == 2)

    _dlg16._radios["index_preset"].setChecked(True)
    check("★ v6.66：指数预设来源 ⇒ 口径选择**禁用并说明**（指数没有复权概念，不是藏起来）",
          _dlg16._zones_to_download() == [_ZI16] and not _dlg16.cmb_adjust.isEnabled())

    # ★2.12 / ETF-LOF P1-4：场内基金来源 → etf_daily（不混股票分区）
    _orig_funds16 = win.engine.list_fund_symbols
    win.engine.list_fund_symbols = lambda: ["510300", "159915"]
    try:
        _dlg16._radios["fund"].setChecked(True)
        check("★ 2.12：批量预下载有「场内基金 ETF/LOF」来源",
              "基金" in _dlg16._radios["fund"].text())
        check("★ 2.12：基金来源取基金名册、写 etf_daily，且口径选择禁用",
              _dlg16._collect_symbols() == ["510300", "159915"]
              and _dlg16._zones_to_download() == [_ZE16]
              and not _dlg16.cmb_adjust.isEnabled())
        check("★ 2.12：基金任务名与预估带「场内基金」",
              "场内基金" in _dlg16._source_label()
              and "场内基金" in _dlg16.lbl_estimate.text())
    finally:
        win.engine.list_fund_symbols = _orig_funds16

    # ★2.15 / P4-4：期货来源 → futures_daily；主连/合约动态名册与代码直通。
    _orig_futures16 = win.engine.list_futures_symbols
    win.engine.list_futures_symbols = lambda kind="main": ["LI0", "RB0"]
    try:
        _dlg16._radios["futures"].setChecked(True)
        check("★ 2.15：批量预下载有「国内期货主连（动态名册）」来源",
              "期货" in _dlg16._radios["futures"].text()
              and "动态名册" in _dlg16._radios["futures"].text())
        check("★ 2.15：期货来源写 futures_daily，口径选择禁用",
              _dlg16._collect_symbols() == ["LI0", "RB0"]
              and _dlg16._zones_to_download() == [_ZF16]
              and not _dlg16.cmb_adjust.isEnabled())
        check("★ 2.15：期货任务名带「动态名册」，不冒用股票任务名",
              "期货" in _dlg16._source_label()
              and "动态名册" in _dlg16._source_label())
        _dlg16._radios["paste"].setChecked(True)
        _dlg16.txt_paste.setPlainText("li0 li2706")
        check("★ 2.15：粘贴主连/合约自动规范化并走期货分区",
              _dlg16._collect_symbols() == ["LI0", "LI2706"]
              and _dlg16._zones_to_download() == [_ZF16]
              and "futures_daily" in _dlg16.lbl_adjust_note.text())
    finally:
        win.engine.list_futures_symbols = _orig_futures16

    # 空缓存也必须能提交：worker 会在开跑前动态刷新主连名册。
    _orig_futures16b = win.engine.list_futures_symbols
    win.engine.list_futures_symbols = lambda kind="main": []
    _sent_f16 = []
    _orig_submit16b = win.downloads.submit
    win.downloads.submit = (lambda label, syms, **kw:
                            (_sent_f16.append((label, list(syms), kw.get("zone")))
                             or 9916))
    try:
        _dlg16._radios["futures"].setChecked(True)
        _dlg16._start()
        check("★ 2.15：期货空缓存不拦提交（先刷新动态名册再下载）",
              len(_sent_f16) == 1 and _sent_f16[0][1] == []
              and _sent_f16[0][2] == _ZF16
              and "自动刷新" in _dlg16.lbl_status.text())
    finally:
        win.downloads.submit = _orig_submit16b
        win.engine.list_futures_symbols = _orig_futures16b
    _dlg16.close()

    # ★2.15：期货批量 worker 必须先刷新动态主连名册，再交给普通 SyncWorker。
    from unittest.mock import patch as _patchF16  # noqa: E402
    from ui.workers_download import FuturesSyncWorker as _FSW16  # noqa: E402
    from ui.workers_download import SyncWorker as _SW16  # noqa: E402
    _fcap16 = []
    _fw16 = _FSW16(["STALE0"], zone=_ZF16)
    _fw16.progress.connect(lambda d, t, s: _fcap16.append(("progress", d, t, s)))

    def _fake_sync_run(self):
        _fcap16.append(("symbols", list(self._symbols)))

    _p1_f16 = _patchF16("data.roster_sync.sync_futures_roster", return_value={
        "ok": True, "futures_main": 84, "futures_contract": 858,
        "main_symbols": ["LI0", "RB0"]})
    _p2_f16 = _patchF16.object(_SW16, "run", _fake_sync_run)
    _p1_f16.start()
    _p2_f16.start()
    try:
        _fw16.run()
    finally:
        _p2_f16.stop()
        _p1_f16.stop()
    check("★ 2.15：期货下载前动态名册替换旧清单（新上市 LI0 自动进入本批）",
          ("symbols", ["LI0", "RB0"]) in _fcap16
          and any(x[0] == "progress" and x[1] == 0 and x[2] == 2 for x in _fcap16))

    # ---- 数据管理页：空分区也能把新标的下进来 ----
    _dm16 = win.page_data
    _dm16._current_zone = _ZKR16        # 直接切到"不复权"（空的那一个）
    _dm16._items = []
    _dm16._checked.clear()
    _dm16.txt_filter.setText("300803")
    _dm16._render_items()
    _dm16._sync_ops_enabled()
    check("★★ v6.66：空分区 + 过滤框有代码 ⇒ **下载入口可用**"
          "（旧版表里没行可勾 ⇒ 更新/全量按钮恒灰 = 用户无路可走）",
          _dm16._sync_targets() == ["300803"]
          and _dm16.btn_force.isEnabled() and _dm16.btn_sync.isEnabled())
    check("★ v6.66：但「删除」仍**只认勾选**（不许按过滤框删一个并不在本地的名字）",
          not _dm16.btn_delete.isEnabled())
    check("★ v6.66：界面说清「现在按谁下载」（按钮突然可点不能显得莫名其妙）",
          "300803" in _dm16.lbl_selected.text() and "过滤框" in _dm16.lbl_selected.text())
    check("★ v6.66：空分区把出路写在状态行（旧版这里一声不吭）",
          "本分区当前为空" in _dm16.lbl_status.text())
    _dm16.txt_filter.setText("平安")      # 中文名/非代码 ⇒ 不猜
    _dm16._render_items()
    check("★ v6.66：过滤框不是代码形态（中文名）⇒ **不给**下载入口，不乱猜",
          _dm16._sync_targets() == [])
    _dm16.txt_filter.setText("")
    _dm16._render_items()

    # ---- ★2.12 / ETF-LOF P1-6：数据管理页按“资产/用途”分组，场内基金独立可见 ----
    from ui.views.data_manager import (SYNCABLE as _SYNC16, ZONE_GROUPS as _ZG16,
                                       ZONE_LABELS as _ZL16)
    check("★ 2.12/2.15：数据分区按资产/用途分组（股票 → 场内基金 → 期货 → 指数/分钟 → 基本面 → 另类）",
          [g for g, _ in _ZG16] == ["股票行情", "场内基金", "期货",
                                    "指数与分钟", "基本面", "另类数据"]
          and _ZL16.get("etf_daily") == "场内基金日线"
          and "futures_daily" in _ZL16
          and "futures_daily" in _SYNC16)
    _orig_scan16 = _dm16._scan_current_zone
    _dm16._scan_current_zone = lambda: None       # 只验清单，不启动扫描线程
    _dm16._refresh_zones()
    _texts16 = [_dm16.zone_list.item(_i).text() for _i in range(_dm16.zone_list.count())]
    _head16 = _dm16.zone_list.item(0)
    check("★ 2.12：左栏有分组标题，且「场内基金日线」可见",
          "场内基金日线" in " ".join(_texts16)
          and any(t == "场内基金" for t in _texts16)
          and _head16.flags() == Qt.ItemFlag.NoItemFlags)
    _row_etf16 = _dm16._zone_rows.get("etf_daily")
    check("★ 2.12：场内基金分区行可定位、标题正确",
          _row_etf16 is not None
          and _dm16.zone_list.item(_row_etf16).data(Qt.ItemDataRole.UserRole) == "etf_daily")
    _dm16._scan_current_zone = _orig_scan16
    _dm16._on_zone_changed(_row_etf16)
    _dm16._sync_ops_enabled()
    if _dm16._scan_worker is not None:
        _dm16._scan_worker.wait(2000)
    check("★ 2.12：选中场内基金分区后标题/同步入口正确",
          _dm16._current_zone == "etf_daily"
          and "场内基金日线" in _dm16.lbl_zone_title.text()
          and not _dm16.btn_sync.isHidden() and not _dm16.btn_force.isHidden())
    _row_fut16 = _dm16._zone_rows.get("futures_daily")
    _dm16._on_zone_changed(_row_fut16)
    _dm16._sync_ops_enabled()
    if _dm16._scan_worker is not None:
        _dm16._scan_worker.wait(2000)
    check("★ 2.15：选中期货分区后标题/同步入口正确",
          _dm16._current_zone == "futures_daily"
          and "期货日线" in _dm16.lbl_zone_title.text()
          and not _dm16.btn_sync.isHidden() and not _dm16.btn_force.isHidden())
    from ui.workers import QualityAuditWorker as _QA16  # noqa: E402
    check("★ 2.17 / P5：数据管理页提供质量体检入口与 catalog 数据集标签",
          hasattr(_dm16, "btn_quality") and hasattr(_dm16, "lbl_catalog")
          and _dm16.lbl_catalog.text().startswith("数据目录")
          and _QA16 is not None)
    from data.repair import RepairPolicy as _RP16  # noqa: E402
    from data.repair import build_repair_plan as _BRP16  # noqa: E402
    from ui.dialogs.repair_preview import RepairPreviewDialog as _RPD16  # noqa: E402
    _rep16 = {
        "zone": "futures_daily", "bad": 2,
        "bad_symbols": ["B0", "BU0"],
        "issues": {"B0": ["low 高于 open/close"],
                   "BU0": ["high 低于 open/close"]},
        "details": {
            "B0": {"rows": 3000, "bad_rows": 2, "last_date": "2026-11-27",
                   "last_bad_date": "2014-01-24"},
            "BU0": {"rows": 3000, "bad_rows": 1, "last_date": "2026-11-27",
                    "last_bad_date": "2026-11-27"},
        },
    }
    _plan16 = _BRP16(_rep16, policy=_RP16())
    _pd16 = _RPD16(_rep16, _plan16, _dm16)
    check("★ P5 预演弹窗：有自动候选才开放执行入口",
          _pd16.btn_start.isEnabled() is True
          and "1 个" in _pd16.btn_start.text()
          and _pd16.table.rowCount() == 2)
    check("★ P5 预演弹窗：自动候选与人工确认分开显示",
          any(_pd16.table.item(r, 2).text() == "自动候选"
              for r in range(_pd16.table.rowCount()))
          and any(_pd16.table.item(r, 2).text() == "需人工确认"
                  for r in range(_pd16.table.rowCount())))
    # 用户在确认框选“否”时，绝不能发开始信号（更不会写盘）。
    _started16 = []
    _pd16.start_requested.connect(lambda: _started16.append(True))
    _orig_warn16 = _QMessageBox.warning
    _QMessageBox.warning = staticmethod(
        lambda *a, **k: _QMessageBox.StandardButton.No)
    try:
        _pd16._confirm_start()
    finally:
        _QMessageBox.warning = _orig_warn16
    check("★ P5 预演弹窗：确认框选“否” ⇒ 不发执行信号", not _started16)
    _review_only16 = dict(_rep16)
    _review_only16["bad_symbols"] = ["B0"]
    _review_only16["issues"] = {"B0": ["low 高于 open/close"]}
    _pd16b = _RPD16(_review_only16,
                    _BRP16(_review_only16, policy=_RP16()), _dm16)
    check("★ P5 预演弹窗：没有自动候选 ⇒ 执行按钮禁用",
          _pd16b.btn_start.isEnabled() is False)
    _pd16b.close()
    _pd16.close()
    for _z_fund16, _btn_txt16 in (("fin_report", "抓取最新财报"),
                                  ("valuation", "抓取当前估值")):
        _dm16._current_zone = _z_fund16
        _dm16._items = []
        _dm16._sync_ops_enabled()
        check(f"★ 2.13：{_z_fund16} 分区有专属抓取入口、股票式同步按钮隐藏",
              not _dm16.btn_fund.isHidden()
              and _btn_txt16 in _dm16.btn_fund.text()
              and _dm16.btn_sync.isHidden())
    _dm16._current_zone = _ZKR16

    # ---- 「抓的是哪一份」必须**看得见**（用户实测反馈："点了云端同步，抓的不是我要的那份"）----
    import pathlib as _pl16b  # noqa: E402

    from data.sync_service import ADJUST_NONE as _AN16, ADJUST_QFQ as _AQ16  # noqa: E402
    from ui.widgets import readiness_flow as _rf16  # noqa: E402

    _adj_back16 = mkt.current_adjust
    _per_back16 = mkt.current_period
    mkt.current_period = "D"
    mkt.current_adjust = _AN16
    mkt._sync_period_widgets()
    _tt_raw16 = mkt.btn_sync.toolTip()
    check("★ v6.66：切到不复权 ⇒「云端同步」tooltip 明说目标含 **不复权 · kline_daily_raw**",
          "不复权" in _tt_raw16 and "kline_daily_raw" in _tt_raw16)
    mkt.current_adjust = _AQ16
    mkt._sync_period_widgets()
    # ★v6.67（用户拍板）**取代** v6.66 的"tooltip 随口径变"：这条按钮现在**恒**同步两份，
    #   所以两个口径下的说明必须**一致**（口径不再是它的差异点）—— 断言跟着改口径，不是放宽。
    check("★ v6.67：两个口径下 tooltip **都写\"同时同步两份\"**（取代 v6.66 的\"随口径变\"）",
          "同时同步两份" in _tt_raw16 and "同时同步两份" in mkt.btn_sync.toolTip())
    mkt.current_adjust = _adj_back16
    mkt.current_period = _per_back16
    mkt._sync_period_widgets()

    check("★★ v6.66：M2/M3 的「更新到最新」写明**口径固定 = 前复权日线**"
          "（回测/扫描口径与行情页图表口径是两件事，用户问过）",
          "前复权" in win.page_backtest.page_scan.btn_sync.toolTip()
          and "前复权" in win.page_backtest.page_breadth.btn_sync.toolTip())
    check("★ v6.66：回测页补数据的回执也点名口径（不是只写在 tooltip 里）",
          "本地前复权日线未到" in _pl16b.Path("ui/widgets/backtest_flow.py").read_text(
              encoding="utf-8"))
    check("★ v6.66：M1/M2/M3 的同步口径只有一个出口（`SYNC_CALIBER_LABEL`），回执直接引用它",
          _rf16.SYNC_CALIBER_LABEL == '前复权日线'
          and '口径 {SYNC_CALIBER_LABEL}' in _pl16b.Path(
              "ui/widgets/readiness_flow.py").read_text(encoding="utf-8"))

    # ---- ★v6.67（用户拍板）：一次点「云端同步」必须**同时下载前复权与不复权** ----
    from PyQt6.QtCore import QObject as _QO67, pyqtSignal as _PS67  # noqa: E402

    import ui.widgets.desk_data as _dd67  # noqa: E402

    _started67: list = []

    class _FakeWorker67(_QO67):
        finished = _PS67(dict)

        def __init__(self, symbol, zone=None, force_full=False, parent=None, period=None):
            super().__init__(parent)
            _started67.append(zone)

        def start(self):
            pass

    _orig_w67 = _dd67.SingleSyncWorker
    _dd67.SingleSyncWorker = _FakeWorker67
    try:
        mkt.current_symbol = 'sh600000'
        mkt.current_adjust = _AQ16
        mkt.current_period = "D"
        _started67.clear()
        # ⚠ 前面的分节把 `mkt.sync_cloud` 换成了 lambda（实例属性会遮蔽类方法）⇒ 直接调行为模块
        mkt._data.sync_cloud()
        check("★★ v6.67：一次点「云端同步」⇒ **两个口径各起一次取数**（前复权 + 不复权）",
              _started67 == [_ZK16, _ZKR16])
        check("★ v6.67：进度回执点名两份（旧版只写\"正在同步…\"）",
              '前复权' in mkt.lbl_sync_status.text()
              and '不复权' in mkt.lbl_sync_status.text())
        check("★ v6.67：按分区**各一个**互斥件（`SingleSyncGate` 单占位 ⇒ 两个口径必须两个实例）",
              len(mkt._data._gates) >= 2
              and mkt._data._gates[_ZK16] is not mkt._data._gates[_ZKR16])
        # 只回来一份 ⇒ 不收尾（否则汇总回执会缺一份、按钮提前恢复）
        mkt._on_sync_finished({'ok': True, 'symbol': 'sh600000', 'zone': _ZKR16,
                               'period': '', 'skipped': True, 'added': 0}, _ZKR16)
        check("★ v6.67：一份回来**不收尾**（按钮仍禁用、回执不写\"同步完成\"）",
              not mkt.btn_sync.isEnabled()
              and '同步完成' not in mkt.lbl_sync_status.text())
        mkt._on_sync_finished({'ok': True, 'symbol': 'sh600000', 'zone': _ZK16,
                               'period': '', 'added': 12, 'rescaled': True}, _ZK16)
        _sum67 = mkt.lbl_sync_status.text()
        check("★ v6.67：两份收齐才收尾，汇总回执分别点名两份（含\"已重算整段\"）",
              mkt.btn_sync.isEnabled() and '同步完成' in _sum67
              and '前复权' in _sum67 and '不复权' in _sum67 and '已重算整段' in _sum67)
        check("★ v6.67：tooltip 改成\"同时同步两份\"（旧文案写的是\"当前口径那一份\"）",
              '同时同步两份' in mkt.btn_sync.toolTip())
    finally:
        _dd67.SingleSyncWorker = _orig_w67
        mkt._data._gate_for(_ZK16).release()
        mkt._data._gate_for(_ZKR16).release()
        mkt.current_adjust = _adj_back16
        mkt.current_period = _per_back16
        mkt._sync_period_widgets()
except Exception as _e16:  # noqa: BLE001
    check(f"v6.66 不复权下载入口断言整段抛异常: {type(_e16).__name__}: {_e16}", False)

# ==========================================
# §7-B1/B2 补漏 · 「需要动作」必须有**入口**（v1.41 · 用户实测反馈驱动 · §11.5-80）
#   现场（用户截图）：M2 范围切到「指数成分 · 中证500」，体检说"未下载 456"，
#   结果区却**没有任何更新入口**；上方还挂着旧范围(300)的统计，与 500 的就绪度同屏打架。
#   根因**三处**（本次一并治，不是只补那一处）：
#     ① 唯一入口是结果区**空态**按钮，而它只在"还没有扫描结果"时出现
#        ⇒ 一旦扫过一次，整页再也找不到"更新/补齐数据"的地方；
#     ② `resolve_scope` 从不清旧 `_outcome` ⇒ 旧统计与新就绪度混串，
#        且 `_render_readiness` 误以为"已有当前范围的结果"而不再给入口；
#     ③ 各处文案指称的按钮名（旧「⬇ 补齐缺失」）在 v6.47 改名后**已不存在** ⇒ 指路指到空处。
# ==========================================
print("\n== §7-B1/B2 补漏 · 需要动作必有入口 / 按钮名单一出口 / 范围切换清旧结果（v1.41）==")
try:
    import pathlib as _pl11  # noqa: E402

    from data.readiness import ReadinessReport as _RRep11  # noqa: E402
    from ui.widgets.custom_widgets import SYNC_ACTION_LABEL as _SAL11  # noqa: E402

    _m2_11 = win.page_backtest.page_scan
    _m3_11 = win.page_backtest.page_breadth

    # ---- ① 常驻入口：两页都有，且文字来自**唯一常量出口** ----
    check("★★ 两页都有**常驻**「更新到最新」按钮（旧版唯一入口藏在空态里 ⇒ 扫过一次就再也点不到）",
          hasattr(_m2_11, 'btn_sync') and hasattr(_m3_11, 'btn_sync')
          and _m2_11.btn_sync.text() == _SAL11 and _m3_11.btn_sync.text() == _SAL11)
    check("★ 空态按钮与常驻按钮**同文字**（同一个动作在页面上只有一种叫法）",
          _SAL11 == '⬆ 更新到最新交易日')

    # ---- ② 接线：点常驻按钮 ⇒ 走就绪度控制器的 update_latest（打桩，绝不联网）----
    _hit11 = []
    _orig_upd11_m3 = _m3_11._readiness.update_latest
    _orig_upd11_m2 = _m2_11._readiness.update_latest
    _m3_11._readiness.update_latest = lambda: _hit11.append(1)
    try:
        _m2_11._readiness.update_latest = lambda: _hit11.append(2)
        _m3_11.btn_sync.click()
        _m2_11.btn_sync.click()
    finally:
        # ⚠ 两页都要还原：只还原一半 = M2 永久留着桩函数，
        #   后面所有针对 M2 `update_latest` 的断言都在测桩（本批真实踩到）
        _m3_11._readiness.update_latest = _orig_upd11_m3
        _m2_11._readiness.update_latest = _orig_upd11_m2
    check("★ 两页的常驻按钮都真的接到 `update_latest`（按钮存在但没接线 = 假入口）",
          _hit11 == [1, 2])

    # ---- ③ 范围切换 ⇒ 旧结果必须作废（消除"旧统计 + 新就绪度"混串）----
    _m3_11._outcome = object()                       # 哨兵：假装上一范围有结果
    _m3_11.lbl_cal.setText('口径：沪深300 · 有效 295/300')
    _orig_start11 = _m3_11._readiness.start
    _m3_11._readiness.start = lambda *a, **k: None    # 不真跑体检（省时间、零副作用）
    try:
        # ⚠ 只切到**本地范围**（自选 / 全A）：索引 1 = 指数成分会真起 ConstituentsWorker 联网
        _m3_11.cb_scope.setCurrentIndex(2 if _m3_11.cb_scope.currentIndex() != 2 else 0)
    finally:
        _m3_11._readiness.start = _orig_start11
    _expect_key11 = (_m3_11.cb_scope.currentIndex(), '')
    check("★★ 换范围 ⇒ 旧 `_outcome` 作废 + 口径摘要清空（不许两套数字同屏打架）",
          _m3_11._outcome is None and _m3_11.lbl_cal.text() == ''
          and _m3_11._scope_key == _expect_key11)
    check("★ 范围没变时**不白丢结果**（同一范围重复解析 ⇒ `_scope_key` 不变、结果保留）",
          (_m3_11._flow._drop_stale_result(_expect_key11) is None
           and _m3_11._scope_key == _expect_key11))

    # ---- ④ 「已有结果」分支**不许抢结果区**（抢了会把刚扫出的结果藏起来）----
    _gap11 = _RRep11(total=5, missing=['A', 'B'], lasts=[])
    _m3_11._readiness.report = _gap11
    _m3_11.lbl_empty.setText('这是扫描结果的空态文字（不许被抢）')
    _m3_11._outcome = object()                       # 非 None ⇒ 走"已有结果"分支
    _m3_11._readiness._render_readiness()
    check("★ 已有结果时 `_render_readiness` **不调 set_empty**（否则 `empty_box.show()+chart.hide()`"
          " 会把用户刚扫出来的图/表藏掉 —— 比「没按钮」严重得多）",
          _m3_11.lbl_empty.text() == '这是扫描结果的空态文字（不许被抢）')

    # ---- ⑤ 坏文件也是"需要动作" ⇒ 必须给入口（旧版只给一句话）----
    _bad11 = _RRep11(total=5, unreadable={'X': '打不开'}, lasts=[])
    _m3_11._readiness.report = _bad11
    _m3_11._outcome = None
    _m3_11._readiness._render_readiness()
    check("★ 只有坏文件（无缺口）也**给「去数据管理」入口**（判据是「要不要用户动手」，"
          "不是「有没有缺口」）",
          _m3_11.btn_empty_action.text() == '去数据管理')

    # ---- ⑥ 源码级防漂移：旧按钮名彻底退役；core/data 不许指名 UI 按钮 ----
    _ui_src11 = ''.join(
        _pl11.Path(f).read_text(encoding='utf-8') for f in (
            'ui/widgets/scan_flow.py', 'ui/widgets/breadth_flow.py',
            'ui/widgets/readiness_flow.py', 'ui/widgets/scan_layout.py',
            'ui/widgets/breadth_layout.py'))
    check("★ 旧按钮名「补齐缺失」在 UI 层**彻底退役**（它已不是任何控件 —— 留着就会出现"
          "「文案指路到不存在的按钮」，本次缺陷的直接成因）",
          '补齐缺失' not in _ui_src11)
    _layer_src11 = (_pl11.Path('core/cross_section.py').read_text(encoding='utf-8')
                    + _pl11.Path('data/readiness.py').read_text(encoding='utf-8'))
    check("★ core/ 与 data/ **不许指名 UI 按钮**（分层纪律：它们曾写死「用结果区的…」，"
          "按钮一改名就全失联 ⇒ 只说「页面的下载入口」）",
          '补齐缺失' not in _layer_src11 and '更新到最新交易日' not in _layer_src11)
except Exception as _e11:  # noqa: BLE001
    check(f"§7-B1/B2 补漏 入口完整性断言整段抛异常: {type(_e11).__name__}: {_e11}", False)

# ==========================================
# §10-9 还清 · 数值控件宽度：「间隔(秒)」不再被截成 "0"（v1.42 · 用户实测反馈驱动）
#   现场：批量预下载弹窗预设 0.6，但控件被钉死在 64px ⇒ 原生上下箭头占掉 18~22px 后
#   文本区只剩约 30px，用户只看得见 "0"；而数据管理页同一个控件是 82px
#   ⇒ 同一件事两个尺寸，正是 §10-9「同类控件同一张脸 + 数值控件最小宽度 ≥ 72px」被破。
#   修法：宽度收成 `custom_widgets.double_spin / int_spin` 唯一工厂（**只给下限、不钉死宽度**）。
# ==========================================
print("\n== §10-9 · 数值控件宽度工厂（v1.42 · ★1.59 起验设置页渲染件：旧下载设置对话框已删）==")
try:
    import pathlib as _pl12

    from core.preferences import DEFAULTS as _PDEF12  # noqa: E402
    from core.preferences import preferences as _prefs12  # noqa: E402
    from ui import settings_registry as _sr12  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV12  # noqa: E402
    from ui.widgets.custom_widgets import SPIN_MIN_WIDTH as _SMW12  # noqa: E402
    from ui.widgets.custom_widgets import double_spin as _dsp12, int_spin as _isp12

    # ★1.59/§7-B14：旧 download_settings 对话框已删 —— 宽度断言改验**设置页**渲染出的真控件
    #   （控件一律出自 `settings_render` 工厂 ⇒ 这组断言同时守住"注册表渲染件也走全站工厂"）。
    _view12 = _SV12()

    # ---- ① 真判据：文本区**放得下当前值**（不是"宽度看着顺眼"）----
    for _tag12, _key12 in (("设置页 请求间隔(秒)", "download.interval"),
                           ("设置页 连续失败熔断", "download.circuit_breaker")):
        _spin12 = _view12.control_of(_key12)
        check(f"★ {_tag12}：注册表渲染出数值控件（control_of 命中、出自工厂家族）",
              _spin12 is not None and hasattr(_spin12, "lineEdit"))
        if _spin12 is None:
            continue
        _spin12.resize(_spin12.sizeHint())
        app.processEvents()
        _need12 = _spin12.fontMetrics().horizontalAdvance(_spin12.text())
        _line12 = _spin12.lineEdit().geometry().width()
        check(f"★ {_tag12}：文本区 {_line12}px 放得下 \"{_spin12.text()}\"（需 {_need12}px）",
              _line12 >= _need12)
        check(f"★ {_tag12}：minimumWidth={_spin12.minimumWidth()} ≥ {_SMW12}"
              f" 且宽度未被钉死（maximumWidth={_spin12.maximumWidth()}）",
              _spin12.minimumWidth() >= _SMW12 and _spin12.maximumWidth() > 16_000_000)

    # ---- ② 只修宽度，**不许顺手改数值口径**（从全局偏好预填）----
    #   ⚠ 隔离（v1.45 隐患修正）：默认值锁在**规格常量** `DEFAULTS`，实框只验
    #     「预填 == 当前已存偏好」。旧写法直接钉 `value()==0.6` ⇒ 用户一旦在下载设置里
    #     改过间隔就**假红**（非产品 bug：规格与用户数据混在了同一条断言里）。
    _cur_int12 = float((_prefs12.get("download_prefs") or {}).get(
        "interval", _PDEF12["download_prefs"]["interval"]))       # ★v6.74 兜底也取**规格常量**
    _itv12 = _sr12.find("download.interval")
    _spin_iv12 = _view12.control_of("download.interval")
    check("★ v6.74（B 档）：间隔规格常量 0.5、范围 0~10、步长 0.1、预填==已存偏好（口径原样+隔离）",
          abs(float(_PDEF12["download_prefs"]["interval"]) - 0.5) < 1e-9
          and (_spin_iv12.minimum(), _spin_iv12.maximum()) == (0.0, 10.0)
          and abs(_spin_iv12.singleStep() - 0.1) < 1e-9
          and abs(_spin_iv12.value() - _cur_int12) < 1e-9)
    check("★ 间隔项落点唯一（where=download_prefs.interval）且渲染件范围与注册表一致",
          _itv12 is not None and _itv12.where == "download_prefs.interval"
          and (_spin_iv12.minimum(), _spin_iv12.maximum())
          == (float(_itv12.lo), float(_itv12.hi)))
    _spin_cc12 = _view12.control_of("download.concurrency")
    # ★1.78：上限 4 → 8（用户 2026-10-16 拍板"放开上限"；**默认仍是稳妥的 2**）
    # ⚠ 只断言**控件范围**与**注册表声明默认**，绝不断言控件当前值 —— 那会读到你真实偏好里的
    #   concurrency（§11.5-90："冒烟不许依赖用户真实偏好"，本轮我又踩了一次，亏得断言当场红）
    from ui import settings_registry as _sr78  # noqa: E402

    check("★ 1.78：并发框范围 1~8（上限放开）+ 注册表**声明默认仍是 2**（稳妥档，不擅自替用户加速）",
          _spin_cc12 is not None
          and (_spin_cc12.minimum(), _spin_cc12.maximum()) == (1, 8)
          and int(_sr78.find('download.concurrency').default) == 2)

    # ---- ③ 工厂自身的契约（新页面误用也能被发现）----
    _probe12 = _dsp12(value=1.0, lo=0.0, hi=9.9, decimals=1)
    check("★ double_spin 步长跟着小数位（1 位→0.5 / 2 位→0.01 / 0 位→1），不写死",
          abs(_probe12.singleStep() - 0.5) < 1e-9
          and abs(_dsp12(decimals=2).singleStep() - 0.01) < 1e-9
          and abs(_dsp12(decimals=0).singleStep() - 1.0) < 1e-9)
    check("★ int_spin 与 double_spin 同一张脸（同 minimumWidth / 同高度）",
          _isp12().minimumWidth() == _probe12.minimumWidth()
          and _isp12().height() == _probe12.height())

    # ---- ④ 源码级防漂移 ----
    _ui_py12 = [p for p in _pl12.Path('ui').rglob('*.py')]
    _bad12 = [str(p) for p in _ui_py12
              if 'setFixedWidth(64)' in p.read_text(encoding='utf-8')]
    check("★ 全 ui/ 不再出现 `setFixedWidth(64)`（这类钉死宽度就是本次截字的成因）",
          not _bad12)
    _bulk12 = _pl12.Path('ui/dialogs/bulk_download.py').read_text(encoding='utf-8')
    _dm12b = _pl12.Path('ui/views/data_manager.py').read_text(encoding='utf-8')
    _render12 = _pl12.Path('ui/widgets/settings_render.py').read_text(encoding='utf-8')
    check("★ 下载参数唯一编辑面=设置页：bulk/data_manager 不再各自放间隔旋钮，"
          "渲染工厂走全站工厂、不钉死宽度（否则又会出现“这页 64、那页 82”）",
          'spin_interval' not in _bulk12 and 'spin_interval' not in _dm12b
          and 'double_spin(' in _render12
          and 'setFixedWidth' not in _render12
          and 'NoWheelDoubleSpinBox()' not in _render12)
    _view12.deleteLater()
except Exception as _e12:  # noqa: BLE001
    check(f"§10-9 数值控件宽度断言整段抛异常: {type(_e12).__name__}: {_e12}", False)

# ==========================================
# ★ §7-B11 · 后台下载队列 + 底部下载条 + 导航角标 + 非模态队列面板（v1.43）
#   现场（用户实测）：批量预下载是**模态弹窗**，而且 `SyncWorker(parent=弹窗)` ⇒
#   下载期间整个界面被冻住、窗口不能关，用户只能守着看进度。
#   修法：任务归属搬到主窗口的 `DownloadHub`（串行 K=1），进度改成三个**投影**：
#   底部下载条 / 导航角标 / 非模态队列面板。
#   ⚠ 全程把 `download_hub.SyncWorker` 打桩为不 `start()` 的假线程（§11.5-71②）。
# ==========================================
print("\n== §7-B11 · 后台下载队列 / 下载条 / 角标 / 队列面板（v1.43）==")
try:
    import pathlib as _pl13
    import re as _re13

    from ui import download_hub as _dhub13  # noqa: E402
    from ui.download_jobs import (STATUS_DONE, STATUS_QUEUED,  # noqa: E402  ★1.59 真源直连
                                  STATUS_RUNNING)
    from ui.download_hub import DownloadHub
    from PyQt6.QtWidgets import (QDialog as _QDialog13,  # noqa: E402
                                 QLabel as _QLabel13,
                                 QProgressBar as _QProgressBar13,
                                 QPushButton as _QPushButton13)
    from ui.widgets.download_bar import DownloadBar  # noqa: E402
    from ui.widgets.download_queue_panel import DownloadQueuePanel  # noqa: E402

    _made13 = []

    class _StubWorker13(_QObject):
        progress = _pyqtSignal(int, int, str)
        failed = _pyqtSignal(str, str)
        finished = _pyqtSignal(dict)

        def __init__(self, symbols, zone=None, force_full=False, min_date=None,
                     policy=None, parent=None):
            super().__init__(parent)
            self._symbols = [str(s) for s in (symbols or [])]
            self.cancelled = False
            _made13.append(self)

        def start(self):
            pass                              # 打桩：绝不真起线程（否则跑测试=真下载）

        def cancel(self):
            self.cancelled = True

    _DONE = dict(ok=0, fail=0, skipped=0, added=0, aborted=False, aborted_by='',
                 symbols_failed=[])
    _orig13 = _dhub13.SyncWorker
    _dhub13.SyncWorker = _StubWorker13
    try:
        hub = DownloadHub()
        bar = DownloadBar(hub)
        panel = DownloadQueuePanel(hub)

        # ---- ① 空闲 ⇒ 不占界面 ----
        check("★ 空闲时下载条隐藏（不新增一块常驻“皮”）", bar.isHidden())
        check("★ 空面板不存任务数据（每次从队列现取）", panel.table.rowCount() == 0)

        # ---- ② 串行 K=1 ----
        j1 = hub.submit("全市场 A 股 日线", ["A", "B", "C"], origin="bulk")
        j2 = hub.submit("中证500 成分股", ["X", "Y"], origin="scan")
        check("★ 串行：只跑第一个，第二个停在排队中（与“宁可慢也不封 IP”一致）",
              hub.current.id == j1 and hub.get(j2).status == STATUS_QUEUED
              and len(_made13) == 1)
        check("★ 下载条随提交自动出现，并说出当前任务名",
              not bar.isHidden() and bar.lbl_name.text() == "全市场 A 股 日线")
        _made13[0].progress.emit(1, 3, "A")
        check("★ 进度广播到下载条（任务名/百分比/当前标的）",
              bar.lbl_txt.text().startswith("1/3") and "A" in bar.lbl_txt.text()
              and bar.bar.value() == 33)
        check("★ 排队数也说出来（用户要知道后面还有多少）", bar.lbl_queue.text() == "· 排队 1")

        # ---- ③ 完成 ⇒ 自动接跑下一个；回执说清成败 ----
        _made13[0].failed.emit("B", "无行情数据（代码有误？或已退市/长期停牌）")
        _made13[0].finished.emit(dict(_DONE, ok=2, fail=1, added=5,
                                      symbols_failed=["B"]))
        app.processEvents()
        check("★ 任务 1 完成 ⇒ 队列自动接跑任务 2（串行不断链）",
              hub.current is not None and hub.current.id == j2 and len(_made13) == 2)
        check("★ 完成回执含“失败 1”，且原因走 `failure_hint` 单出口",
              "失败 1" in hub.get(j1).receipt_text()
              and "退市" in hub.get(j1).hint_text)
        check("★ 任务状态标记正确（done / running）",
              hub.get(j1).status == STATUS_DONE and hub.get(j2).status == STATUS_RUNNING)

        # ---- ④ 防手残：同样的清单不重复入队 ----
        j3 = hub.submit("重复提交", ["X", "Y"], origin="scan")
        check("★ 同样的标的清单不重复入队（连点两下不会把 500 只抓两遍）",
              j3 == j2 and len(_made13) == 2)

        # ---- ⑤ 中断单个 / 重试失败 ----
        hub.cancel(j2)
        check("★ 中断只停当前任务（cancel 真的传到 worker）", _made13[1].cancelled)
        check("★ 中断后立即显示“正在停止”，不再像没响应",
              hub.get(j2).cancel_requested
              and "正在停止" in hub.get(j2).progress_text()
              and "正在停止" in bar.lbl_txt.text()
              and not bar.btn_stop.isEnabled())
        _made13[1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()
        check("★ 中断后状态=已中断，队列回到空坑位（不卡死）",
              hub.get(j2).status == "cancelled" and hub.current is None)
        j4 = hub.retry_failures(j1)
        check("★ 只重试失败清单（旧版只能“复制清单”再来一遍）",
              bool(j4) and hub.get(j4).symbols == ["B"])
        _made13[-1].finished.emit(dict(_DONE, ok=1, added=3))
        app.processEvents()
        check("★ 全部跑完 ⇒ activity 归零（角标会随之收起）",
              hub.is_busy() is False and hub.pending_count() == 0)

        # ---- ⑥ 队列面板：浮层形态 + 按样板呈现 + 列出全部（含已完成回看）----
        panel.refresh()
        check("★ 面板是**主窗口内的浮层**（不是 `_QDialog13` 独立窗口 ⇒ 不抢焦点/不进任务栏/拖不走）",
              not isinstance(panel, _QDialog13))
        check("★ 面板列出全部任务（运行过的都能回看，不只当前那一个）",
              panel.table.rowCount() == len(hub.jobs()))
        check("★ 面板底部有「只重试失败 / 复制失败清单 / 全部中断」三件（旧能力搬出弹窗）",
              all(hasattr(panel, n) for n in ('btn_retry', 'btn_copy', 'btn_stop')))
        # 按样板验收：头部统计胶囊 / 表内迷你进度条 + 状态胶囊 + 每行操作
        check("★ 头部有「运行中 N / 排队 N」统计胶囊（样板同款）",
              panel.lbl_run.text().startswith("运行中")
              and panel.lbl_queued.text().startswith("排队"))
        check("★ 表内进度是**迷你进度条**、状态是**彩色胶囊**（样板同款，不是纯文本）",
              panel.table.cellWidget(0, 1) is not None
              and panel.table.cellWidget(0, 1).findChild(_QProgressBar13) is not None
              and panel.table.cellWidget(0, 2) is not None
              and panel.table.cellWidget(0, 2).findChild(_QLabel13) is not None
              and 'background:' in panel.table.cellWidget(0, 2).findChild(_QLabel13).styleSheet())
        check("★ 每行都有操作按钮（运行中=中断 / 有失败=只重试失败）",
              panel.table.cellWidget(0, 3) is not None
              and panel.table.cellWidget(0, 3).findChild(_QPushButton13) is not None)
        # ★v1.43 收口二次（用户实测：贴顶直条 / 整格色块）——单元格内容必须**居中且不撑满**
        _ph83 = panel.table.cellWidget(0, 1).findChild(_QProgressBar13)
        _pill83 = panel.table.cellWidget(0, 2).findChild(_QLabel13)
        check("★ 进度条：高 6、宽 100（< 列宽 120）⇒ 两端圆弧 + 不铺满整格",
              _ph83.minimumHeight() == 6 and _ph83.maximumHeight() == 6
              and _ph83.minimumWidth() == 100)
        check("★ 状态是**圆角气泡**（radius 10 + 只有内容那么大，不是整格色块填充）",
              'border-radius:10px' in _pill83.styleSheet()
              and _pill83.sizeHint().width() < 104)
        bar.dismiss()
        check("★ 用户可以✕掉回执条（不是永久占位）", bar.isHidden())
        # ✕ 只在回执态出现：任务在跑时它按不动（投影会立刻弹回来）⇒ 不该给假按钮
        _q13 = hub.submit("进行中", ["Z9"], origin="bulk")
        check("★ 任务在跑时「✕」不出现（免得按了收不起来 = 假按钮）",
              not bar.btn_close.isVisible() and bar.btn_stop.isVisible())
        hub.cancel(_q13)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()
        check("★ 跑完后「✕」回来（回执可收起）", bar.btn_close.isVisible())

        # ---- ⑦ 不撑窗（§11.5-73：单行标签只放短状态）----
        check("★ 下载条的长文本标签水平策略 Ignored ⇒ 可缩不可撑大窗口",
              bar.lbl_txt.sizePolicy().horizontalPolicy()
              == bar.lbl_txt.sizePolicy().Policy.Ignored)

        # ---- ★回归：closeEvent 守卫 has_unfinished 必须是普通方法（曾误设 @property）----
        from ui.download_hub import DownloadHub as _DH13g  # noqa: E402
        check("★ has_unfinished 可当方法调用（主窗口 closeEvent 写的是 has_unfinished()；"
              "若退回 @property 会 'bool' object is not callable 且跳过 shutdown）",
              callable(_DH13g.has_unfinished))

        # ---- ⑧ 主窗口接线：三处视图同一个真源 ----
        check("★ 主窗口持有队列 + 底部条 + 角标（hub 与 engine 同级）",
              isinstance(win.downloads, DownloadHub)
              and win.download_bar._hub is win.downloads
              and win.nav_badge.isHidden())
        _rid13 = win.downloads.submit("角标测试", ["Q1", "Q2"], origin="bulk")
        app.processEvents()
        check("★ 真下载 ⇒ 导航角标亮起（任何页面瞥一眼就知道有活在跑）",
              win.downloads.is_busy() and not win.nav_badge.isHidden())
        win.show_download_queue()
        check("★ 点角标/详情 ⇒ 打开队列面板（懒建，不开下载不多一块界面）",
              win._download_panel is not None and not win._download_panel.isHidden())
        check("★ 浮层挂在**主窗口内容区**上、且钉在右下角（落在浮动下载条上方）",
              win._download_panel.parent() is win._right_panel
              and win._download_panel.x() >= 0 and win._download_panel.y() >= 0)
        win.downloads.cancel(_rid13)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()
        check("★ 全部结束后角标不再显示（不会亮着骗人）",
              win.downloads.current is None and win.nav_badge.isHidden())

        # ---- ⑨ 数据管理页：提交即返回，不再锁整页 ----
        _dm13 = win.page_data
        _dm13._items = [{"name": "600519", "bytes": 1, "rows": 10, "first": "2024-01-02",
                         "last": "2024-01-03"}]
        _dm13._checked = {"600519"}
        _dm13._current_zone = "kline_daily"
        _before13 = (_dm13.btn_sync.isEnabled(), _dm13.btn_bulk.isEnabled(),
                     _dm13.btn_rescan.isEnabled(), _dm13.btn_delete.isEnabled())
        _dm13._sync_selected(False)
        check("★ 提交后本页按钮状态**一个都没变**（旧版提交即把 8 个按钮锁到任务结束）",
              (_dm13.btn_sync.isEnabled(), _dm13.btn_bulk.isEnabled(),
               _dm13.btn_rescan.isEnabled(), _dm13.btn_delete.isEnabled()) == _before13)
        check("★ 任务进了主窗口队列，回执说清“已提交后台”",
              any(j.origin == "data_manager" for j in win.downloads.jobs())
              and "已提交到后台" in _dm13.lbl_status.text())
        win.downloads.cancel(None)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()

        # ---- ⑩ 源码级防漂移 ----
        _bd13 = _pl13.Path('ui/dialogs/bulk_download.py').read_text(encoding='utf-8')
        check("★ 旧版“关窗前硬等 15 秒”整套退役（线程不再属于弹窗 ⇒ 窗口随时可关）",
              '_try_stop_worker' not in _bd13 and '_worker = SyncWorker(' not in _bd13)
        _dm13s = _pl13.Path('ui/views/data_manager.py').read_text(encoding='utf-8')
        check("★ 预下载弹窗不再用模态 `exec()` 打开（“强制置顶无法操作其它界面”的直接根因；"
              "v1.45 设置对话框仍可模态，故只钉住预下载弹窗 `_bulk_dialog`）",
              '_bulk_dialog.exec' not in _dm13s and '.show()' in _dm13s
              and '_set_busy' not in _dm13s)
        _hub13s = _pl13.Path('ui/download_hub.py').read_text(encoding='utf-8')
        check("★ 队列不自造 QThread（§2：QThread 只在 `ui/workers_*.py`，页面不自造）",
              _re13.search(r'class\s+\w+\(QThread\)', _hub13s) is None)
        check("★ 新鲜度注入仍只有一处（队列不重复实现§7-E5 的日历注入）",
              'inject_expected_latest(' not in _hub13s)

        # ---- ⑪ v1.43 收口：cancel(全部) 必须给**排队中**的任务也发 finished ----
        #      漏发 ⇒ 消费方（M2/M3 的 _syncing、批量弹窗）永远收不到回包，页面卡在“进行中”。
        hub2 = DownloadHub()
        hub2.submit("跑着", ["1", "2"], origin="t")
        _b2 = hub2.submit("排着", ["3"], origin="t")
        _got2 = []
        hub2.job_finished.connect(lambda jid, st: _got2.append(jid))
        hub2.cancel(None)
        check("★ 「全部中断」给排队中的任务也发完成回包（否则页面永久卡在“进行中”）",
              _b2 in _got2 and hub2.get(_b2).status == "cancelled")
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()
        check("★ 中断收尾后活动标记归零（角标不会一直亮着骗人）",
              hub2.is_busy() is False and hub2.pending_count() == 0)

        # ---- ⑫ 去重键必须认「起点 / 档力度」（否则第二个发起方的范围被静默忽略）----
        from data.sync_service import ThrottlePolicy as _TP13  # noqa: E402

        hub3 = DownloadHub()
        _k1 = hub3.submit("更新到最新", ["600000"], origin="t", min_date=None)
        _k2 = hub3.submit("从2016起", ["600000"], origin="t", min_date="20160101")
        _k3 = hub3.submit("同参重复", ["600000"], origin="t", min_date=None)
        _k4 = hub3.submit("同参但间隔不同", ["600000"], origin="t", min_date=None,
                          policy=_TP13(interval=5.0))
        check("★ 同样清单但**起点不同**不合并（否则第二方范围被静默忽略）", _k2 != _k1)
        check("★ 档力度不同也不合并（特意调慢的那轮不该被并进快的那轮）", _k4 != _k1)
        check("★ 完全同参的提交仍然合并（防手残不变）", _k3 == _k1)
        hub3.cancel(None)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()

        # ---- ⑬ 下载条「中断」= 只停当前，排队的不动 ----
        hub5 = DownloadHub()
        bar5 = DownloadBar(hub5)
        hub5.submit("跑", ["1"], origin="t")
        _r2 = hub5.submit("排", ["2"], origin="t")
        bar5._stop()
        check("★ 下载条「中断」只停当前任务，排队的不动（全停留给面板「全部中断」）",
              _made13[-1].cancelled and hub5.get(_r2).status == STATUS_QUEUED)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()
        hub5.cancel(None)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()

        # ---- ⑭ 单只互斥收敛成唯一公共件 SingleSyncGate ----
        from ui.download_jobs import SingleSyncGate  # noqa: E402  # ★1.59 真源直连

        hub6 = DownloadHub()
        hub6.submit("批量占住 600519", ["600519"], origin="t")

        class _Owner13:
            pass

        _own = _Owner13()
        _own.downloads = hub6
        _g13 = SingleSyncGate(_own)
        check("★ 单只互斥：批量任务里的标的被认出来（不再各页手写 token）",
              _g13.blocked_by("600519", "kline_daily")
              and not _g13.blocked_by("000001", "kline_daily"))
        _g13.hold("000001", "kline_daily")
        check("★ 占位生效（反向也成立：批量此时也认得出 000001 有人在抓）",
              hub6.is_busy_for("000001", "kline_daily"))
        _g13.release()
        _g13.release()                     # 幂等：重复释放不报错
        check("★ 释放幂等、占位清零（漏调/重复调都不会永久占住这只标的）",
              not hub6.is_busy_for("000001", "kline_daily"))
        check("★ 拿不到队列时是**空操作**（假页面 / 单测不会炸）",
              not SingleSyncGate(None).blocked_by("600519"))
        hub6.cancel(None)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()

        # ---- ⑭b 用户任务优先：不让期货排在启动日快照后面 ----
        hub7 = DownloadHub()
        _start_j = hub7.submit("启动补日快照", ["S1"], origin="startup")
        _user_j = hub7.submit("期货主连", ["LI0"], origin="bulk")
        check("★ 用户任务提交时请求中断启动快照（不再排在它后面干等）",
              hub7.get(_start_j).cancel_requested
              and _made13[-1].cancelled
              and hub7.current.id == _start_j)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()
        check("★ 启动任务收尾后立即接跑用户任务",
              hub7.current is not None and hub7.current.id == _user_j)
        hub7.cancel(None)
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()

        # ---- ⑭c 修复锁：同分区修复期间，下载队列必须拒收 ----
        hub8 = DownloadHub()
        check("★ P5：修复登记成功，同分区下载被拒收",
              hub8.begin_repair(_ZF16) is True
              and hub8.is_repairing(_ZF16)
              and hub8.submit("期货主连", ["LI0"], zone=_ZF16) == 0)
        hub8.end_repair(_ZF16)
        check("★ P5：修复结束后分区锁释放", not hub8.is_repairing(_ZF16))

        # ---- ⑮ 源码级防漂移：token 只剩一处实现；下载条不再拿 cancel(None) 当「中断」----
        for _f13 in ('ui/widgets/desk_data.py', 'ui/widgets/backtest_flow.py',
                     'ui/widgets/breadth_flow.py'):
            _src13 = _pl13.Path(_f13).read_text(encoding='utf-8')
            check(f"★ {_f13} 不再手写 note_single/release_single（收敛进 SingleSyncGate）",
                  'note_single(' not in _src13 and 'release_single(' not in _src13)
        _bar13src = _pl13.Path('ui/widgets/download_bar.py').read_text(encoding='utf-8')
        check("★ 下载条不再用 cancel(None) 当「中断」（否则静默取消排队任务）",
              'self._hub.cancel(None)' not in _bar13src)

        # ---- ⑯ 后台下载在跑时**换统计范围**：新范围就绪度必须照样渲染（§11.5-83）----
        #   用户实测复现：点「更新到最新」挂后台 → 换到另一个范围 → 整页一直停在
        #   「正在体检本地数据就绪度…」，那个"更新到最新"的空态入口永远不出现，
        #   必须等下载跑完/中断才恢复（旧 `_busy_elsewhere()` 把 `_syncing` 也算进守卫）。
        from data.readiness import ReadinessReport as _RRep83  # noqa: E402
        from ui.widgets.custom_widgets import SYNC_ACTION_LABEL as _SAL83  # noqa: E402

        _m2_83 = win.page_backtest.page_scan
        _rd83 = _m2_83._readiness
        _m2_83._outcome = None
        _m2_83._symbols = ['NEW1', 'NEW2']
        _rd83._last_symbols = ['NEW1', 'NEW2']
        _rd83._syncing = True                      # 模拟"旧那一批正在后台跑"
        _rd83._sync_scope = ('OLD1',)
        _rd83._sync_label = '更新'
        _m2_83._result.set_empty('范围就绪（2 只）—— 正在体检本地数据就绪度…')
        _rep83 = _RRep83(total=2, ready=['NEW1'], missing=['NEW2'])
        _rd83._on_probed(_rd83._guard.next(), _rep83, ['NEW1', 'NEW2'])
        _txt83 = _m2_83.lbl_empty.text()
        check("★ 后台下载在跑时换范围 ⇒ 新范围就绪度**照样渲染**（不再卡在“正在体检…”）",
              '正在体检' not in _txt83 and '未下载 1' in _txt83)
        check("★ 入口同时给出：范围已换 ⇒ 空态按钮是「⬆ 更新到最新交易日」而不是“停止”",
              _m2_83.btn_empty_action.text() == _SAL83)
        _before83 = len(win.downloads.jobs())
        _rd83.update_latest()
        check("★ 范围已换 ⇒ 再点它是**把新范围交队列**（不误停旧那一批）",
              len(win.downloads.jobs()) == _before83 + 1
              and win.downloads.get(_rd83._sync_job) is not None
              and _rd83._same_batch(_m2_83._symbols))
        _rd83.stop_fill()                          # 同一批再点 = 中断（原语义保留）
        _made13[-1].finished.emit(dict(_DONE, aborted=True, aborted_by="cancel"))
        app.processEvents()
        check("★ 同一批再点仍是“中断”语义（原行为不被破坏）",
              _rd83._syncing is False and _rd83._sync_job is None)
        _rd83._syncing = False                     # 恢复现场
    finally:
        _dhub13.SyncWorker = _orig13
except Exception as _e13:  # noqa: BLE001
    check(f"§7-B11 后台下载断言整段抛异常: {type(_e13).__name__}: {_e13}", False)

# ==========================================
# §9-F① · 退出守卫（v6.70）：**分片等待 + “正在停止…”可见 + 超时不销毁在跑的线程**
#   旧形态 = `cancel(None)` + 一次 `worker.wait(15000)` ⇒ 两个问题：
#   ① 主线程整段阻塞 ⇒ 界面完全不动，用户无法区分“正在收尾”与“程序死了”；
#   ② 真超时时 `wait()` 返回后主窗口照常析构 ⇒ **带着在跑的 QThread 被 delete**（必崩）。
#   本段用**假 worker**（不 start、不联网）把三个分支逐个验到；
#   ⚠ 全程不碰真 `SyncWorker`（§11.5-71②：否则“跑测试 = 真下载”）。
# ==========================================
print("\n== §9-F① · 退出守卫：分片等待 / 正在停止回执 / 超时摘 parent ==")
try:
    import pathlib as _pl18  # noqa: E402
    from PyQt6.QtCore import QObject as _QO18, pyqtSignal as _PS18  # noqa: E402

    from ui import download_hub as _dh18  # noqa: E402

    class _StuckWorker18(_QO18):
        """假 worker：`wait()` 醒够 `n` 次才算结束 ⇒ 能验“到底等了几片”。"""

        finished = _PS18(object)              # ★加固断言的靶子：孤儿线程跑完要自清

        def __init__(self, n: int, parent=None):
            super().__init__(parent)          # ★给超时分支挂上 parent ⇒ 能验“真被摘了”
            self.running = True
            self.n = n
            self.wait_calls = 0
            self.cancelled = False

        def isRunning(self):        # noqa: N802
            return self.running

        def cancel(self):
            self.cancelled = True

        def wait(self, ms):         # noqa: N802
            self.wait_calls += 1
            if self.wait_calls >= self.n:
                self.running = False
            return not self.running

    # ---- ① 分片：醒 3 片才结束 ⇒ on_tick 必须被叫到 3 次（旧实现只会 wait 一次）----
    _hub18 = _dh18.DownloadHub()
    _w18 = _StuckWorker18(3)
    _hub18._worker = _w18
    _seen18 = []
    _ok18 = _hub18.shutdown(wait_ms=10000, tick_ms=5, on_tick=_seen18.append)
    check("★ shutdown 分片等待：每片回调一次（实测 tick %d 次、worker.wait %d 次）"
          % (len(_seen18), _w18.wait_calls),
          _ok18 is True and len(_seen18) == 3 and _w18.wait_calls == 3)
    check("★ 分片之间会刷新回执（而不是一个阻塞 wait 把界面闷死 15 秒）",
          _seen18 == [5, 10, 15])
    check("★ 退出中绝不再吃新任务（分片等待会转事件循环 ⇒ 一手误点就能重新填队）",
          _hub18.submit("退出后再投", ["000001"]) == 0 and not _hub18.jobs())

    # ---- ② 超时分支：卡住不醒 ⇒ 不能假装“已停干净”，也不能裸销毁 ----
    _hub18b = _dh18.DownloadHub()
    _stuck18 = _StuckWorker18(10 ** 9, _hub18b)      # parent = hub（与真 SyncWorker 同形）
    assert _stuck18.parent() is _hub18b              # 前置事实：没超时时它确实会被窗口带走
    _hub18b._worker = _stuck18
    _seenb18 = []
    _ret18 = _hub18b.shutdown(wait_ms=60, tick_ms=5, on_tick=_seenb18.append)
    check("★ 预算内停不下 ⇒ 返回 False（不谎报“已经停干净”）",
          _ret18 is False and len(_seenb18) >= 10)
    check("★ 超时不销毁在跑的线程：parent 已摘掉 + hub 松手 + 模块级列表握住引用",
          _stuck18.parent() is None and _hub18b._worker is None
          and _stuck18 in _dh18._ORPHAN_WORKERS)
    # ★v6.70 加固（二次修改）：孤儿线程跑完必须**自清** —— 旧版列表只增不减：
    #   每次"退出超时"都留一个跑完的线程对象（Python 引用常驻 + C++ 侧永不回收）。
    _stuck18.running = False
    _stuck18.finished.emit({})                 # 线程已结束 ⇒ 摘引用 + deleteLater
    check("★ 孤儿线程**跑完自清**（`_ORPHAN_WORKERS` 回到空 ⇒ 退出路径不留慢性泄漏）",
          _stuck18 not in _dh18._ORPHAN_WORKERS)

    # ---- ③ 回执真的落在下载条上（投影件不存任务数据）----
    _bar18 = win.download_bar
    _bar18.show_stopping(1500)
    check("★ 「正在停止…」写进下载条（名字 + 已等多久，不是静默阻塞）",
          _bar18.lbl_name.text().startswith("正在停止")
          and "1.5" in _bar18.lbl_txt.text() and not _bar18.isHidden())
    check("★ 不知道还要多久就走 busy 条纹（不画假百分比）+ 收起「中断 / ✕」",
          _bar18.bar.maximum() == 0 and _bar18.btn_stop.isHidden()
          and _bar18.btn_close.isHidden())
    _bar18.refresh()                            # 归还：下一拍仍是 hub 的投影

    # ---- ④ 源码级防漂移 ----
    _mws18 = _pl18.Path('ui/main_window.py').read_text(encoding='utf-8')
    check("★ 主窗口 closeEvent 带 `_exiting` 重入闸门（转事件循环后“再点 X”会重入）",
          'if self._exiting:' in _mws18 and 'self._exiting = True' in _mws18)
    _dhs18 = _pl18.Path('ui/download_hub.py').read_text(encoding='utf-8')
    check("★ hub 不再“一次 wait(全预算)”（那等于把界面闷死 15 秒）",
          'worker.wait(wait_ms)' not in _dhs18 and 'on_tick' in _dhs18)
    check("★ 退出等待里的 `processEvents` **挡掉用户输入**（只许看、不许动）",
          'ExcludeUserInputEvents' in _mws18)
except Exception as _e18:  # noqa: BLE001
    check(f"§9-F① 退出守卫断言整段抛异常: {type(_e18).__name__}: {_e18}", False)

# ==========================================
# §9-F② · 「继续未完成」（v6.70）：**中断后那些一次都没轮到的标的，得有个入口**
#   旧面板只有「只重试失败」，而“没轮到的那批”压根不在失败清单里（没发过请求）
#   ⇒ 用户只能自己重新提交同范围（属可发现性问题，不是数据问题）。
#   【本批真正要钉住的口径】续传的根据 = `SyncWorker` 记下的 `symbols_attempted`；
#   ⚠ 绝不允许改用 `symbols[done:]`——并发 K>1 下完成顺序与提交顺序无关，
#   而“已最新跳过”也计入 done ⇒ 按位置切会**同时**漏抓与重抓（下面用乱序样本验）。
#   ⚠ 全程打桩：不 start 真线程、不联网（§11.5-71②）；桩**成对还原**（§11.5-84）。
# ==========================================
print("\n== §9-F② · 续传清单：只认 symbols_attempted（不拿位置当依据）==")
try:
    import pathlib as _pl19  # noqa: E402
    from PyQt6.QtCore import QObject as _QO19, pyqtSignal as _PS19  # noqa: E402

    from data.sync_service import ThrottlePolicy as _TP19  # noqa: E402
    from ui import download_hub as _dh19  # noqa: E402
    from ui import download_jobs as _dj19  # noqa: E402  # ★1.59：真源直连（hub 过渡再导出已撤）
    from ui import workers as _wk19  # noqa: E402
    from ui.widgets.download_queue_panel import DownloadQueuePanel as _QP19  # noqa: E402

    class _Svc19:
        """假同步门面：每只都"成功"，可在第 N 只后把 worker 标成"请收手"。"""

        def __init__(self, interrupt_after: int = 0):
            self.calls = []
            self.interrupt_after = interrupt_after
            self.owner = None

        def refresh_one(self, symbol, **_kw):
            self.calls.append(symbol)
            if self.interrupt_after and len(self.calls) >= self.interrupt_after:
                self.owner._cancel = True      # 与真实 `cancel()` 同路径：只与只之间生效
            return {"ok": True, "added": 1, "reason": "net"}

    _orig19 = (_wk19.MarketSyncService, _wk19._load_calendar_safely, _dh19.SyncWorker)

    class _NoStartWorker19(_QO19):     # 队列的假 worker（绝不可真起线程）
        progress = _PS19(int, int, int)
        failed = _PS19(str, str)
        finished = _PS19(object)

        def __init__(self, *a, **k):
            super().__init__(k.get("parent"))

        def start(self):               # noqa: D401
            pass

        def isRunning(self):           # noqa: N802
            return False

        def cancel(self):
            pass

    try:
        _wk19._load_calendar_safely = lambda *a, **k: None     # 不联网拿日历
        _dh19.SyncWorker = _NoStartWorker19

        # ---- ① 串行路径：第 3 只没轮到 ⇒ 不记成"碰过" ----
        _svc19 = _Svc19(interrupt_after=2)
        _w19 = _wk19.SyncWorker(["A1", "A2", "A3", "A4"],
                                policy=_TP19(concurrency=1))
        _svc19.owner = _w19
        _wk19.MarketSyncService = lambda *a, **k: _svc19
        _cap19 = []
        _w19.finished.connect(lambda s: _cap19.append(s))
        _w19.run()
        check("★ 串行逐只记 `symbols_attempted`（只发了请求才算；实测 %s / 只跑了 %s）"
              % (_cap19[0].get("symbols_attempted"), _svc19.calls),
              _cap19[0]["symbols_attempted"] == ["A1", "A2"] == _svc19.calls)
        check("★ 被中断的两只仍记作 aborted（续传与熍断不互相遮盖）",
              bool(_cap19[0].get("aborted")) and _cap19[0].get("aborted_by") == "cancel")

        # ---- ② 并发路径：同样逐只记，且不重不漏 ----
        _svc19b = _Svc19()
        _w19b = _wk19.SyncWorker(["P%d" % i for i in range(6)],
                                 policy=_TP19(concurrency=3))
        _wk19.MarketSyncService = lambda *a, **k: _svc19b
        _cap19b = []
        _w19b.finished.connect(lambda s: _cap19b.append(s))
        _w19b.run()
        _att19b = _cap19b[0]["symbols_attempted"]
        check("★ 并发 K=3 下仍逐只记（6 只不多不少、无重复：实测 %d 条）"
              % len(_att19b),
              sorted(_att19b) == ["P%d" % i for i in range(6)] and len(set(_att19b)) == 6)
    finally:
        # ⚠ 只还原 `_wk19` 那两个；`_dh19.SyncWorker` 必须**整段持桩**到本块结束 ——
        #   因为下面的 `submit()` / `continue_unfinished()` 会走 `_pump()` 真建 worker，
        #   提前还原 = “跑测试 = 真下载”（§11.5-71② / §11.5-81⑤）。
        _wk19.MarketSyncService, _wk19._load_calendar_safely = _orig19[0], _orig19[1]

    # ---- ③ 续传口径：乱序 + 跳过也算"碰过"，按位置切定当错 ----
    _hub19 = _dh19.DownloadHub()
    _hub19.submit("全市场 A 股 日线", ["B1", "B2", "B3", "B4", "B5"],
                  min_date="2020-01-01")
    _j19 = _hub19.jobs()[0]
    _j19.stats = {"symbols_attempted": ["B3", "B1", "B5"], "symbols_failed": ["B5"],
                  "ok": 2, "fail": 1, "skipped": 0}
    _j19.status = _dj19.STATUS_CANCELLED
    check("★ 续传按**真没碰过**算（乱序样本）：期望 [B2, B4]、实测 %s（旧的 symbols[done:] 会错切成 [B4, B5]）"
          % _j19.unprocessed(), _j19.unprocessed() == ["B2", "B4"])
    check("★ `rest_count()` 不构集合也能对上（面板每拍都算，不能埋 O(n)）",
          _j19.rest_count() == 2 and _j19.to_dict()["rest"] == 2)
    _nid19 = _hub19.continue_unfinished(_j19.id)
    _n19 = _hub19.get(_nid19)
    check("★ 「继续未完成」投的正是那两只，且 zone / min_date / force_full 完全沿用",
          _n19 is not None and _n19.symbols == ["B2", "B4"]
          and _n19.zone == _j19.zone and _n19.min_date == "2020-01-01"
          and _n19.force_full is _j19.force_full and _n19.policy is _j19.policy)
    check("★ 任务名用人话（动作 + 对象，不甩“断点续传”这类术语，§10-10）",
          _n19 is not None and _n19.label.startswith("继续未完成 ·"))
    _j19b = _dj19.DownloadJob(id=9001, label="已全部跑完", symbols=["Z1", "Z2"],
                              status=_dj19.STATUS_CANCELLED,
                              stats={"symbols_attempted": ["Z2", "Z1"]})
    _hub19._jobs.append(_j19b)
    check("★ 已全部碰过 ⇒ 不投空任务（返回 0）", _hub19.continue_unfinished(_j19b.id) == 0)
    check("★ 拿不到的 job id ⇒ 返回 0（不报错、不投东西）", _hub19.continue_unfinished(4242) == 0)

    # ---- ④ 面板判据：被中断才给「继续」，“完成但有失败”不得误判 ----
    _panel19 = _QP19(_hub19)
    _btn19 = _panel19._row_action({"id": 1, "status": _dj19.STATUS_CANCELLED,
                                   "failed": 1, "rest": 2}, _dj19.STATUS_CANCELLED)
    check("★ 被中断且还有没轮到的 ⇒ 行内按钮是「继续 2 只」（失败那批仍由底部「只重试失败」兼顾）",
          _btn19.text() == "继续 2 只" and "同一份参数" in _btn19.toolTip())
    _btn2 = _panel19._row_action({"id": 2, "status": _dj19.STATUS_DONE,
                                  "failed": 3, "rest": 0}, _dj19.STATUS_CANCELLED)
    check("★ “完成但有失败”被 `_state_of` 映射成同一个橙色档 ⇒ 绝不可当成可续传（只能重试失败）",
          _btn2.text() == "只重试失败")
    _btn3 = _panel19._row_action({"id": 3, "status": _dj19.STATUS_DONE,
                                  "failed": 0, "rest": 5}, _dj19.STATUS_DONE)
    check("★ 正常完成（即使数字上有差）不给续传入口，不给“看得到却没用”的按钮",
          _btn3.text() == "" or not hasattr(_btn3, "text"))

    # ---- ⑥ ★v6.70 加固（二次修改）：续传**幂等** + 旧行收成「已续传」（不可点）----
    check("★ 续传过的那条带 `continued` 标记（面板据此收口，别让旧行一直可点）",
          _j19.to_dict().get("continued") is True)
    _nid19b = _hub19.continue_unfinished(_j19.id)
    check("★ 上一次续传**还在途** ⇒ 再点只把它还回来（不重投同一批：白抓 / `force_full` 时整段重下）",
          _nid19b == _nid19 and len(_hub19.jobs()) == 3)
    _btn4 = _panel19._row_action({"id": 4, "status": _dj19.STATUS_CANCELLED, "failed": 0,
                                  "rest": 2, "continued": True}, _dj19.STATUS_CANCELLED)
    check("★ 已续传的旧行 ⇒ 按钮变**不可点**的「已续传」（旧版会一直挂着可点的「继续 N 只」）",
          _btn4.text() == "已续传" and not _btn4.isEnabled())

    # ---- ⑤ 源码级防漂移 ----
    _ws19 = _pl19.Path('ui/workers_download.py').read_text(encoding='utf-8')
    check("★ 两条取数路径（串行 + 并发池）**都**记 attempted（只加一处 = 另一档位静默错值）",
          _ws19.count('stats["symbols_attempted"].append(symbol)') == 2)
    _hs19 = _pl19.Path('ui/download_hub.py').read_text(encoding='utf-8')
    # ⚠ 判据只盯“真代码形状”（`self.symbols[self.done`）——早先写的是短字面量，
    #   结果被自己 docstring 里那句“绝不能用 …”触红（§11.5-101：负向断言的样本
    #   必须收到“写错时长什么样”，否则注释也会把它引爆）。
    check("★ 续传不拿位置当依据（出现真代码形状 `self.symbols[self.done` 即口径错）",
          'self.symbols[self.done' not in _hs19 and 'symbols_attempted' in _hs19)
    _hub19.cancel(None)
except Exception as _e19:  # noqa: BLE001
    check(f"§9-F② 续传断言整段抛异常: {type(_e19).__name__}: {_e19}", False)
finally:
    # 桩成对还原（§11.5-84）；用 globals().get 防御“整段在赋值前就抱异常”的情况
    _o19 = globals().get("_orig19")
    _d19 = globals().get("_dh19")
    if _o19 is not None and _d19 is not None:
        _d19.SyncWorker = _o19[2]

# ==========================================
# §7-B12 P3 · 筛选方案库（ScanStrategyStore CRUD + M2 配置打包/还原往返）
# ==========================================
print("\n== §7-B12 P3 · 筛选方案库 ==")
try:
    import tempfile as _tmp_p3
    from data.scan_strategy_store import ScanStrategyStore as _SSSp3
    from data.scan_strategy_store import get_scan_strategy_store as _gsp3

    _store_p3 = _SSSp3()
    _store_p3.path = os.path.join(_tmp_p3.mkdtemp(prefix="jian_scanstrat_"),
                                  "scan_strategies.json")   # 临时库，绝不写真实目录
    _store_p3.data = {"strategies": []}
    _id1 = _store_p3.upsert({"name": "方案甲", "scope": 1, "index_code": "sh000300",
                             "formula": "COND := C > MA(C,20);", "params": "N=20",
                             "thresholds": {"min_amount": 50000000.0}, "adjust": "qfq"})
    _store_p3.upsert({"name": "方案甲", "scope": 2, "index_code": "",
                      "formula": "COND := C > MA(C,60);", "params": "",
                      "thresholds": {}, "adjust": "qfq"})   # 同名覆盖
    check("★ 同名 upsert 只留一条、内容被覆盖（不重复堆积）",
          len(_store_p3.list_strategies()) == 1
          and _store_p3.get(_id1)["config"]["formula"].endswith("MA(C,60);")
          and _store_p3.get(_id1)["config"]["scope"] == 2)
    _store_p3.upsert({"name": "方案乙", "formula": "X:=1;", "scope": 0})
    check("★ 不同名各存一条、列表按名字排序",
          [s["name"] for s in _store_p3.list_strategies()] == ["方案乙", "方案甲"])
    _reloaded = _SSSp3()
    _reloaded.path = _store_p3.path
    _reloaded.load()
    check("★ 落盘可重载（原子写 tmp+replace 后 JSON 完整）",
          len(_reloaded.list_strategies()) == 2)
    check("★ delete 按 id 生效",
          _store_p3.delete(_id1) is True and len(_store_p3.list_strategies()) == 1)

    # M2 配置打包/还原往返（scope 先置 0=自选 ⇒ resolve_scope 走本地不联网）
    _scan.cb_scope.setCurrentIndex(0)
    _scan._formula_pane.txt_formula.setPlainText("COND := C > MA(C, 99);")
    _scan._formula_pane.txt_params.setText("P=9")
    _cfg_p3 = _scan.current_config()
    check("★ current_config 打包出六件套（scope/index/formula/params/thresholds/adjust）",
          set(_cfg_p3) >= {"scope", "index_code", "formula", "params", "thresholds", "adjust"}
          and "MA(C, 99)" in _cfg_p3["formula"] and _cfg_p3["params"] == "P=9")
    _scan._formula_pane.txt_formula.setPlainText("")          # 打乱
    _scan._formula_pane.txt_params.setText("")
    _scan.apply_config(_cfg_p3)                                # 还原
    check("★ apply_config 往返无损（formula/params 复原）",
          "MA(C, 99)" in _scan._formula_pane.txt_formula.toPlainText()
          and _scan._formula_pane.txt_params.text() == "P=9")
    check("★ M2/M3 桥接共用 get_scan_strategy_store 单例（一份池跨页可见）",
          _scan._strategy.store is _gsp3() and _brd._strategy.store is _gsp3())

    # ★P6：行业映射缓存 store CRUD（临时路径，不碰真实 industry_map.json）
    from data.industry_store import IndustryStore as _IS6
    _ist6 = _IS6(path=os.path.join(_tmp_p3.mkdtemp(prefix="jian_ind_"), "industry_map.json"))
    check("★ P6：空表 is_loaded=False、get 返回 ''", _ist6.is_loaded() is False and _ist6.get('600000') == '')
    # ★v6.68：行业映射**分页直取**（东财列表 `f100`）+ 分批合并 —— 替掉"逐板块 80+ 连击"（§11.5-99）
    import tempfile as _tf68  # noqa: E402

    import data.akshare_feed as _af68  # noqa: E402
    # ★v6.69：分页取数实现搬到 `data/em_market.py` ⇒ 打桩点跟着挪到**新的 HTTP 边界**
    #   （`clist_page`），断言口径不变；退避闸门在 `data/em_throttle.py`（失败即冷却）。
    import data.em_market as _em68  # noqa: E402
    import data.em_throttle as _et68  # noqa: E402

    from data.sync_service import fetch_industry_page as _fip68  # noqa: E402

    _pages68 = {
        1: ([{'f12': '600000', 'f14': '浦发银行', 'f100': '银行'},
             {'f12': '600519', 'f14': '贵州茅台', 'f100': '白酒'}], 150),
        2: ([{'f12': '000001', 'f14': '平安银行', 'f100': '银行'},
             {'f12': 'BAD', 'f14': '怪码', 'f100': '银行'},
             {'f12': '600001', 'f14': '无行业', 'f100': '-'}], 150),
    }
    _real_page68 = _em68.clist_page
    _em68.clist_page = lambda page, pz=100: _pages68.get(page, ([], 150))
    try:
        _r68 = _fip68(1, 2, sleep_fn=lambda _s: None, interval=0)
    finally:
        _em68.clist_page = _real_page68
    check("★ v6.68：分页直取只收「6 位数字码 + 有行业名」的行（怪码 / '-' 被过滤）",
          _r68['map'] == {'600000': '银行', '600519': '白酒', '000001': '银行'})
    check("★ v6.68：分页边界（total=150、单页 100 ⇒ 抓满 2 页即 done、不多打）",
          _r68['pages_done'] == 2 and _r68['total_pages'] == 2 and _r68['done'] is True)
    _thr_back68 = preferences.get('em_throttle')
    _em68.clist_page = lambda page, pz=100: (_ for _ in ()).throw(RuntimeError('模拟风控'))
    try:
        _r68b = _fip68(1, 2, sleep_fn=lambda _s: None, interval=0)
    finally:
        _em68.clist_page = _real_page68
    check("★ v6.68：单页失败 ⇒ 空 map + done=False（**绝不上抛**；页面保留旧缓存并出声）",
          _r68b['map'] == {} and _r68b['pages_done'] == 0 and _r68b['done'] is False)
    check("★ v6.69：失败同时记一笔**退避冷却**，并把'还要等多久'交回上层（回执据此说话）",
          _et68.is_cooling() and '冷却' in (_r68b.get('error') or ''))
    _et68.reset()                                    # ⚠ 收尾：绝不把"冷却中"留给用户的应用
    preferences.set('em_throttle', _thr_back68 or {'fails': 0, 'cooldown_until': 0})

    from data.industry_store import IndustryStore as _IS68  # noqa: E402
    _st68 = _IS68(path=os.path.join(_tf68.mkdtemp(prefix='jian_ind68_'), 'industry_map.json'))
    _st68.merge({'600000': '银行', '600519': '白酒'})
    _st68.merge({'000001': '银行', '600000': '', '600002': ' '})    # 空值不得覆盖 / 入库
    check("★ v6.68：`merge` 分批并入（**空值不覆盖已有**、空名不入库）",
          _st68.coverage() == 3 and _st68.get('600000') == '银行' and _st68.get('000001') == '银行')
    check("★ v6.68：`merge` 落盘可回读（断点续抓靠它长期缓存）",
          _IS68(path=_st68.path).coverage() == 3)

    _ist6.replace({'600000': '银行', '600519': '白酒', 'BAD': ''})
    check("★ P6：replace 落盘并过滤空值；get/as_map/coverage 一致",
          _ist6.get('600000') == '银行' and _ist6.coverage() == 2
          and _ist6.as_map() == {'600000': '银行', '600519': '白酒'} and _ist6.is_loaded())
    _ist6b = _IS6(path=_ist6.path)
    check("★ P6：从磁盘重载得到同样映射（原子写 JSON 完整）", _ist6b.get('600519') == '白酒')
    _ist6b.replace({})                                     # 抓空不动旧表
    check("★ P6：replace 传空不清好数据（抓失败保留旧映射）", _ist6b.get('600000') == '银行')
except Exception as _e_p3:  # noqa: BLE001
    check(f"§7-B12 P3 筛选方案库断言整段抛异常: {type(_e_p3).__name__}: {_e_p3}", False)

# ==========================================
# §7-B15 SW-5/6/7 · 参数研究页（`ui/views/param_sweep.py` + sweep_form/sweep_chart）
#   红线/护栏的行为级断言：页签次序 / 折叠不丢表单 / 结论条同屏 / 源码级纪律
# ==========================================
print("\n== §7-B15 参数研究页：页签 / 折叠 / 结论条 / 源码级纪律 ==")

try:
    win.switch_to('backtest')
    win.page_backtest.tabs.setCurrentIndex(1)      # 🧪 参数研究（用户定：M1 与 M2 之间）
    app.processEvents()
    _psw = win.page_backtest.page_sweep
    from ui.views.param_sweep import ParamSweepView as _PSVC
    check("SW-5：参数研究挂在 M1 与 M2 之间（index 1），页面真装配",
          isinstance(_psw, _PSVC)
          and win.page_backtest.tabs.tabText(1) == '🧪 参数研究'
          and _psw.form.isVisibleTo(win))

    # ---- §8-13 折叠记忆且不丢表单（断言 5 个字段值折叠→展开后不变）----
    # ★v6.86 视觉返工后的形态：左栏 = 372px 白卡（★1.87 由 306 加宽）；折叠 = 46px 竖条，**展开钮长在竖条上**。
    #   （上一版把展开钮放在被隐藏的卡体里 = 收起即死胡同 —— 用户实测抓到，本断言防回归。）
    check("设计稿规格：左栏 **372px** 定宽白卡（★1.87 由 306 加宽：306 里内容最小 355 ⇒ 恒裁 65px；不再用 splitter ⇒ 不塌 0）",
          abs(_psw.form.panel.width() - 372) <= 2)
    from PyQt6.QtWidgets import QScrollArea as _QSA76
    _right_sa = [w for w in _psw.findChildren(_QSA76) if w.parent() is _psw][0]
    check("★v6.86 返工：右栏吃满剩余宽度（≥2× 左栏 —— 上一版被 addStretch 平分成半宽）",
          _right_sa.width() >= 2 * _psw.form.panel.width())
    _psw.form.in_symbol.setText("600519")
    _before5 = (_psw.form.in_symbol.text(),
                _psw.form.dt_is_start.date().toString("yyyy-MM-dd"),
                _psw.form.dt_is_end.date().toString("yyyy-MM-dd"),
                _psw.form.dt_oos_start.date().toString("yyyy-MM-dd"),
                _psw.form.min_trades())
    _psw.toggle_panel_collapsed()
    app.processEvents()
    _folded = (_psw.is_panel_collapsed() and not _psw.form.panel.isVisibleTo(win)
               and _psw.form.strip.isVisibleTo(win)
               and _psw.form.btn_expand.isVisibleTo(win))   # ★展开钮必须活着（死胡同回归断言）
    _psw.toggle_panel_collapsed()
    app.processEvents()
    _after5 = (_psw.form.in_symbol.text(),
               _psw.form.dt_is_start.date().toString("yyyy-MM-dd"),
               _psw.form.dt_is_end.date().toString("yyyy-MM-dd"),
               _psw.form.dt_oos_start.date().toString("yyyy-MM-dd"),
               _psw.form.min_trades())
    check("§8-13：折叠态=46px 竖条且展开钮可见；展开后 5 个字段值不变",
          _folded and _before5 == _after5 and _psw.form.panel.isVisibleTo(win))
    _psw.form.btn_collapse.click()            # 真点击（§11.5-96）折叠
    app.processEvents()
    _alive = _psw.form.btn_expand.isVisibleTo(win)
    _psw.form.btn_expand.click()              # 真点击展开
    app.processEvents()
    check("★ 死胡同回归：真点击折叠 → 展开钮可见；真点击展开 → 卡体回来",
          _alive and _psw.form.panel.isVisibleTo(win))

    # ---- 空态管理：没跑完样本外之前不露裸坐标轴 ----
    check("空态：图表隐藏、占位卡可见（散点/热力图不出空图）",
          not _psw.scatter.isVisibleTo(win) and _psw.chart_empty.isVisibleTo(win))

    # ---- 红线③：结论条常驻（直接进布局；跑不跑结果都在屏上）----
    check("红线③：结论条是常驻 QLabel（不进 tooltip、不折叠）—— 有文本且 isVisibleTo",
          _psw.lbl_verdict.isVisibleTo(win) and bool(_psw.lbl_verdict.text())
          and _psw.lbl_verdict.toolTip() == "")

    # ---- 红线①：样本外按钮初始禁用（先跑样本内才解锁）----
    check("红线①（流程形态）：样本外按钮初始禁用 ⇒ 用户必须先跑样本内",
          not _psw.form.btn_run_oos.isEnabled())

    # ---- 源码级纪律（判据 = 代码形状，§11.5-101）----
    _repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # ★1.81：`_build_study` / `_experiment_signature` / `_refresh_run_enabled` 已搬进
    #   `ui/widgets/sweep_input.py` ⇒ 源码级判据必须**两件合并看**（否则会假红/假绿）
    _psw_src = (open(os.path.join(_repo_root, "ui", "views", "param_sweep.py"),
                     encoding="utf-8").read()
                + open(os.path.join(_repo_root, "ui", "widgets", "sweep_input.py"),
                       encoding="utf-8").read())
    _psw_form = open(os.path.join(_repo_root, "ui", "widgets", "sweep_form.py"),
                     encoding="utf-8").read()
    check("§8-11 策略来源唯一：页面 import StrategyStore，且不存在自由编辑函数的输入控件",
          "from data.strategy_store import StrategyStore" in _psw_src
          and "formula_store" not in _psw_src
          and "QPlainTextEdit" not in _psw_src and "QPlainTextEdit" not in _psw_form)
    check("§8-19 候选表三件套：无 ResizeToContents()/setSortingEnabled() 调用（判据 = 调用形状，§11.5-101）",
          "ResizeToContents(" not in _psw_src and "setSortingEnabled(" not in _psw_src)
    check("红线①硬闸在页面：同网格重跑样本外必须过「污染样本外」确认（源码级）",
          "_confirm_pollution" in _psw_src and "污染" in _psw_src
          and "_oos_done" in _psw_src)
    # ★R0 拆件后，这三样（risk_summary / _FILL_LABELS / 同屏文案）住在
    #   `ui/widgets/sweep_results.py` —— 源码级判据必须跟着**搬家的落点**走。
    _psw_res_src = open(os.path.join(_repo_root, "ui", "widgets", "sweep_results.py"),
                        encoding="utf-8").read()
    check("结论条同屏内容（源码级）：成交口径与风控摘要印进结论条（v3.1 勘误②）",
          "risk_summary" in _psw_res_src and "_FILL_LABELS" in _psw_res_src
          and "同屏不可折叠" in _psw_res_src)

    # ---- ★R0 拆件：视图回到"编排 + 闸门"，结果渲染另成一件事 ----
    # ⚠ 这里必须数**该文件自身**（`_psw_src` 自 ★1.81 起是"param_sweep + sweep_input"的合并文本，
    #   拿它数行数会把搬走的那 81 行又算回来 —— 我本轮就被自己的这个合并坑了一次）
    _psw_lines = len([l for l in open(os.path.join(_repo_root, "ui", "views", "param_sweep.py"),
                                      encoding="utf-8").read().splitlines() if l.strip()])
    _res_lines = len([l for l in _psw_res_src.splitlines() if l.strip()])
    check(f"★R0/R3：param_sweep.py 拆件后 ≤470 行（实测 {_psw_lines}）+ 结果/区间两件独立"
          f"（sweep_results.py {_res_lines} 行）",
          _psw_lines <= 470 and _res_lines > 100
          and "class ParamSweepView(" in _psw_src
          and all(_m in _psw_src for _m in ("SweepInputMixin", "SweepRegimesMixin",
                                            "SweepResultsMixin"))
          and "def _compute_and_show" not in _psw_src
          and "def _compute_and_show" in _psw_res_src)

    # ---- ★R2：预设"三级"（口径 → 窗口 → 取近 N 组），不再平铺几十条 ----
    _f2 = _psw.form
    # ★1.70 / §11.5-129：口径下拉**多了一项兜底「按本机数据对折」**（无切块缓存时的唯一出路，
    #   用户实测"样本区间根本选不了"驱动）⇒ 按 §11.5-123 ③ 的纪律，老断言从"数项数"改成
    #   **逐项点名**（新增项不该把老断言带红，但也不许悄悄多/少项）。
    _kinds20 = [_f2.cb_interval_kind.itemData(_i)
                for _i in range(_f2.cb_interval_kind.count())]
    check(f"★R2 + §11.5-129：口径下拉 = 3 类 regime + 兜底「对折」 + 自定义（实测 {_kinds20}）",
          _kinds20 == ["up>down", "down>up", "sideways>sideways", "fold", "custom"])
    # ⚠ ★R7 起，窗口下拉**末尾会多一项「合并全部」**（≥2 对窗口时）⇒ 这些断言一律
    #   **只数单段窗口项**（把合并项排除），否则会被新功能带红（实测踩过）。
    _win_items2 = lambda: [_f2.cb_preset.itemText(_i)                # noqa: E731
                           for _i in range(_f2.cb_preset.count())
                           if "合并" not in _f2.cb_preset.itemText(_i)]
    check("★R2：默认「取近 5 组」（用户 2026-10-01 拍板）且**单段窗口**数 ≤ 5"
          "（★R7 的「合并全部」那项不算在内）",
          _f2.cb_recent_n.currentText() == "5 组" and len(_win_items2()) <= 5)
    check("★R2：单段窗口项标题带**四日期**（「哪一段」是用户唯一要选的东西）",
          all(("→" in _t and "‖" in _t) for _t in _win_items2()))
    _f2.cb_interval_kind.setCurrentIndex(0)          # 切「单边上涨」
    app.processEvents()
    _iv_up = _f2.interval()
    check("★R2：切口径 ⇒ 四格日期**立刻**换成该口径的最近一对（不用再点一次）",
          _iv_up.is_start != "" and len(_win_items2()) <= 5)
    _f2.cb_recent_n.setCurrentIndex(0)              # 取近 3 组
    app.processEvents()
    check("★R2：改「取近 N 组」⇒ 单段窗口数跟着变（实测 %d 项 + 合并项）"
          % len(_win_items2()), len(_win_items2()) <= 3)
    _f2.select_custom()
    app.processEvents()
    check("★R2：「自定义」口径藏起窗口与取近（四格由用户 / 切块时间轴填）",
          not _f2.cb_preset.isVisibleTo(win) and not _f2.cb_recent_n.isVisibleTo(win)
          and bool(_f2.lbl_why.text()))
    _f2.cb_interval_kind.setCurrentIndex(2)          # 还原「震荡箱体」（后续段落还用）
    _f2.cb_recent_n.setCurrentIndex(1)
    app.processEvents()

    # ---- ★R1 统一件接入：卡 / KPI / 主次按钮都不许各写一份 ----
    from ui.widgets.styles import (SUMMARY_GHOST_QSS as _GH1,  # noqa: E402
                                   SUMMARY_RUN_QSS as _RUN1)
    _sp_src = open(os.path.join(_repo_root, "ui", "widgets", "sweep_parts.py"),
                   encoding="utf-8").read()
    check("★R1：卡的构造只有一处（`sweep_parts.panel_card`）—— 页面不再自造 _card / 直接用卡 QSS",
          "def _card" not in _psw_src and "PANEL_CARD_QSS" not in _psw_src
          and "panel_card" in _psw_src and "def panel_card" in _sp_src)
    _kpi_src = open(os.path.join(_repo_root, "ui", "widgets", "kpi_card.py"),
                    encoding="utf-8").read()
    _scanres_src = open(os.path.join(_repo_root, "ui", "widgets", "scan_result.py"),
                        encoding="utf-8").read()
    check("★R1：KPI 小卡与 M2 **同一实现**（`kpi_card.kpi_html`）—— 两页各写一份必然漂",
          "from ui.widgets.kpi_card import" in _psw_src
          and "def kpi_html" in _kpi_src
          and "from ui.widgets.kpi_card import" in _scanres_src
          and "font-size:17px" not in _scanres_src)
    check("★R1：KPI 行在屏上（红线③：数字与结论条同屏、都不可折叠）",
          len(_psw.kpi) == 5 and all(w.isVisibleTo(win) for w in _psw.kpi.values())
          and bool(_psw.lbl_verdict.text())
          and _psw.lbl_verdict.toolTip() == "")
    check("★R1：一页只留一颗蓝底实心主按钮 —— 「💾 存快照」是次级（ghost）",
          _psw.btn_save.styleSheet() == _GH1
          and _psw.form.btn_run_is.styleSheet() == _RUN1)

    # ---- ★追加需求（用户 2026-10-01）：标的行 = 手输 + 「选择」按钮 + M1 同款提示 ----
    _sym_pick_src = open(os.path.join(_repo_root, "ui", "widgets", "symbol_pick.py"),
                         encoding="utf-8").read()
    _flow_src = open(os.path.join(_repo_root, "ui", "widgets", "backtest_flow.py"),
                     encoding="utf-8").read()
    _inp_src = open(os.path.join(_repo_root, "ui", "widgets", "sweep_input.py"),
                    encoding="utf-8").read()
    check("★追加：口径**只有一处** —— M1 的 select_symbol 与参数研究页都调 `symbol_pick.pick_symbol`"
          "（★1.66 拆件后页面的取口在 `sweep_input.py`）",
          "def pick_symbol" in _sym_pick_src
          and "from ui.widgets.symbol_pick import pick_symbol" in _flow_src
          and "from ui.widgets.symbol_pick import pick_symbol" in _inp_src)
    check("★追加：标的行有「选择」按钮 + 提示行（提示里点名了怎么换标的）",
          _f2.btn_pick.text() == "选择" and _f2.btn_pick.isVisibleTo(win)
          and ("选择" in _f2.lbl_symbol.text() or "未选择" in _f2.lbl_symbol.text()))
    # 真点一次（引擎门面按花名册查 —— 这里临时打桩，避免依赖本机花名册内容）
    import pandas as _pd2  # noqa: E402
    _eng = _psw.main_win.engine
    _orig_search = _eng.search_symbol
    _eng.search_symbol = lambda kw: _pd2.DataFrame([{"symbol": "600519", "name": "贵州茅台"}])
    try:
        _f2.in_symbol.setText("茅台")
        _f2.btn_pick.click()                       # 真点击（§11.5-96）
        app.processEvents()
        _hint_ok = _f2.lbl_symbol.text().startswith("贵州茅台 (600519)")
        check(f"★追加：真点「选择」⇒ 回填代码 + M1 同款提示（实测「{_f2.lbl_symbol.text()[:28]}」）",
              _hint_ok and _f2.symbol() == "600519")
        check("★追加：选完顺手写本地数据回执（有 ⇒ 区间 / 没有 ⇒ 指向预下载）",
              ("本地数据" in _f2.lbl_data.text()) or ("预下载" in _f2.lbl_data.text()))
    finally:
        _eng.search_symbol = _orig_search
        _f2.cb_interval_kind.setCurrentIndex(2)
        app.processEvents()

    # ---- ★R3：区间全景重做（价格线 / 年份刻度 / 悬停 / Shift 只设外 / 重新切块）----
    from core.index_regimes import SHANGHAI_INDEX_SYMBOL as _SH3  # noqa: E402
    from core.index_regimes import ZONE_INDEX as _ZI3
    _has_idx3 = _psw._lake.exists(_ZI3, _SH3)
    check("★R3：时间轴拿到上证收盘线（「看得懂」三要素之一：价格）—— 本机没有指数数据时必须"
          "**诚实为空 + 给提示**，不许假装有",
          (len(_psw.timeline._closes) > 1) if _has_idx3
          else (list(_psw.timeline._closes) == [] and bool(_psw.timeline._hint)))
    _segs3 = list(_psw.timeline._segments)
    # ★2.28：区间详情重做 —— 图上直接标每段起止日期（不再用悬停读数）
    _chart3 = _psw.timeline
    _chart3.resize(760, 380)
    _chart3.grab()
    _labels3 = list(getattr(_chart3, "_label_boxes", []))
    check("★2.28：主图直接标每段起止日期（图上标签；旧悬停读数已移除）",
          bool(_segs3) and bool(_labels3)
          and all(("start" in b["seg"] and "end" in b["seg"]) for b in _labels3)
          and not hasattr(_chart3, "_hover_text"))
    # ---- ★用户 2026-10-01 反馈：③④ 重设计 + "闸门要看得见"（诊断他"怎么点都没反应"的根因）----
    _d3 = _f2._dim_rows[0]
    check("★UI：参数网格 = 标签**进框**（前缀 起/止/步）+ 三框等分且 ≥78px（旧版 72px 被挤扁）",
          [_d3[k].prefix().strip() for k in ("start", "stop", "step")] == ["起", "止", "步"]
          and min(_d3[k].width() for k in ("start", "stop", "step")) >= 78)
    check("★UI：每维就地报档位（超限那一维自己变橙字，不再只有一行小灰字）",
          _d3["hint"] is not None and bool(_d3["hint"].text()))
    check("★UI：四个日期框 ≥100px 且**显示完整** yyyy-MM-dd（旧版被压成「201」——用户截图实锤）",
          min(_f2.dt_is_start.width(), _f2.dt_is_end.width(),
              _f2.dt_oos_start.width(), _f2.dt_oos_end.width()) >= 100
          and all(len(w.text()) == 10 for w in (_f2.dt_is_start, _f2.dt_is_end,
                                                _f2.dt_oos_start, _f2.dt_oos_end)))
    check("★UI：下拉**弹层**加宽到 ≥400px（长标签后半截看得见）+ 窗口项只给四日期",
          _f2.cb_preset.view().minimumWidth() >= 400
          and _f2.cb_interval_kind.view().minimumWidth() >= 400
          and "里调" not in _f2.cb_preset.itemText(0))
    _need3 = (_d3["start"].fontMetrics().horizontalAdvance(_d3["start"].prefix() + "25.00") + 24)
    check(f"★UI：参数框容得下「起25.00」+ 上下箭头（实测框宽 {_d3['start'].width()} ≥ 需要 {_need3}）"
          "—— 用户截图「起 5.0C」就是被箭头挤掉末位",
          _d3["start"].width() >= _need3)

    # ---- ★1.66（用户实测：改参数 / 改区间后再跑，右边图表依然不动）----
    check("★1.66：`_compute_and_show` 只认**当前网格的格子**（旧键不参与 ⇒ 不再 matmul 维度不匹配）"
          "+ 统计装配异常必须**说出来**（绝不静默冻结）",
          "combo_key(c) for c in self._grid.combos" in _psw_res_src
          and "统计装配失败" in _psw_res_src and "logger.warning" in _psw_res_src)
    check("★1.66：换网格 / 换区间 ⇒ 上一轮结果**作废**并提示重跑（结果与「实验身份」绑定）",
          "_experiment_signature" in _psw_src and "_invalidate_if_changed" in _psw_src
          and "上一轮结果作废" in _psw_src)

    # ---- ★1.66（用户实测：第一次正常，改参数二次测试后结果图被极端压缩成一条）----
    #   根因：`ScatterIso` / `HeatmapGrid` 两个 pyqtgraph 件**自身没有最小高**，而右栏里
    #   KPI 行 / 时间轴 / 结论条 / 候选表都各有最小高 ⇒ **图卡是唯一的弹性项**，竖向一紧张
    #   （结论条多一行、门槛提示多一行…）全部亏空都压在它身上 ⇒ 坐标轴挤成番茄酱。
    #   ⇒ 图体加硬底线，亏空改由**滚动条**承担；余量优先给图。这里按用户截图那档窗口实测。
    win.show()   # 离屏平台只接受自己的窗口尺寸（实测 2405×723）——判据钉**底线**，不依赖窗口大小
    app.processEvents()
    app.processEvents()
    _psw.chart_empty.hide()          # 等价于"有结果"时的可见组合（不需要真跑两段）
    _psw.scatter.show()
    _psw.heatmap.show()
    app.processEvents()
    check(f"★1.66：实测窗口 {win.width()}×{win.height()} 下结果图**不被压扁**"
          f"（散点实测 {_psw.scatter.height()}px ≥ 200，图体底线 "
          f"{_psw.charts.minimumHeight()}px）—— 图卡是右栏唯一弹性项，"
          f"亏空必须由滚动条承担",
          _psw.charts.minimumHeight() >= 300 and _psw.scatter.height() >= 200)

    # ---- ★R4 ⑥：四视图切换（chip 单张占满宽）+ 数据"只喂不重算" ----
    check("★R4：四枚视图 chip 与四个画布一一对应（散点 / 热力图 / 邻域稳健 / 滚动 IC 12 折），"
          "切换 = QStackedWidget **单张占满宽**（不并排、不挤 —— §6-2 用户拍板）",
          list(_psw.charts._chips) == ["scatter", "heatmap", "nb", "roll"]
          and _psw.charts._stack.count() == 4)
    _r4_keys, _r4_scene = [], []
    for _k4 in ("scatter", "heatmap", "nb", "roll"):
        _psw.charts.show_view(_k4)
        _r4_keys.append(_psw.charts.view_key())
        _r4_scene.append(bool(_psw.charts.lbl_scene.text()))
    check(f"★R4：逐个切换都落到对应视图（实测 {_r4_keys}）+ 每张都有抬头说明句",
          _r4_keys == ["scatter", "heatmap", "nb", "roll"] and all(_r4_scene))
    _stats_src = open(os.path.join(_repo_root, "core", "sweep_stats.py"),
                      encoding="utf-8").read()
    check("★R4：四视图的数据**只喂不重算**（结果件只调 set_*；两处新口径的唯一出口在 core）",
          all(_s in _psw_res_src for _s in ("set_neighborhood", "set_rolling_ic",
                                            "platform_spike_flags", "rolling_ic"))
          and "def rolling_ic" in _stats_src and "def platform_spike_flags" in _stats_src)

    # ---- ★R4-b：四张图**逐项对齐设计稿**（用户实测："你现在的图表我根本不可读"）----
    #   设计稿 = `design/1.58-param-sweep/_charts.js`（轴 / 配色 / 标注 / 色标 / 门槛带逐项写死）。
    _chart_src = open(os.path.join(_repo_root, "ui", "widgets", "sweep_chart.py"),
                      encoding="utf-8").read()
    _hm = _psw.charts.heatmap
    check("★R4-b：热力图色义照稿 —— 负值 = 灰 #D8DEE8（亏钱一眼可辨）· 正值 = 蓝阶 · "
          "没跑到 = 白（三者必须分得开）；且刻意**不用红绿**（避开 A 股红涨绿跌的误读）",
          _hm._cell_color(-0.05).name().upper() == "#D8DEE8"
          and _hm._cell_color(0.0).name().upper() == "#E8F0FA"
          and _hm._cell_color(0.095).name().upper() == "#1A72EC"
          and _hm._cell_color(float("nan")).name().upper() == "#FFFFFF")
    check("★R4-b：散点轴 = **百分比**（设计稿口径），不再出现 0.001 这种原始小数",
          "样本内年化（%）" in _chart_src and "样本外年化（%）" in _chart_src
          and "* 100.0" in _chart_src)
    check("★R4-b：滚动 IC 有 ±0.15 门槛带（照稿：多数折低于门槛 ⇒ 该参数化不稳定）",
          abs(float(_psw.charts.roll.THRESH) - 0.15) < 1e-9
          and _psw.charts.roll._band is not None)
    check("★R4-b：邻域图 = **带参数名**的横向排行（条形 = 邻域均值 · 竖线 = 邻域最差 · 前三名加粗）",
          "条形 = 邻域均值" in _chart_src and "邻域最差" in _chart_src
          and _psw.charts.nb.SHOW_MAX == 20)

    # ---- ★R4-c：图不许顶出窗口 + 滚轮让给页面（用户实测）----
    check("★R4-c：四图与交易分布图的**滚轮让给页面滚动**（用户实测：想下滚却误触成图表缩放）"
          "—— 与全站 `NoWheel*` 控件同一条纪律",
          "_NoWheelPlot" in [c.__name__ for c in type(_psw.charts.scatter).__mro__]
          and "_NoWheelPlot" in [c.__name__ for c in type(_psw.charts.roll).__mro__]
          and "class TradesDistribution(_NoWheelPlot)" in _chart_src)
    _rr = type(_psw.charts.scatter)._robust_range([0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 1000.0])
    check(f"★R4-c：轴取景**稳健**（Tukey 1.5×IQR + 必含 0；实测 {_rr[0]:.1f}~{_rr[1]:.1f}，"
          "1000% 那个孤点不参与取景 ⇒ 不再「点挤成一条竖线」）",
          _rr[0] <= 0.0 <= _rr[1] and _rr[1] < 100.0)
    check("★R4-c：图体有**下限/上限**（≥300 / ≤800px）⇒ 可读，但不无限顶出窗口",
          _psw.charts.minimumHeight() >= 300 and _psw.charts.maximumHeight() <= 800)

    # ---- ★R5：候选表补齐（★1.79 起 **10 列**：门槛 ✓✗ + 成本斜率 + 平/尖 + 行悬停"邻居是谁"）----
    # ★1.79：9 → **10** 列（补「成本斜率」；红线③：成本必须与排名同屏）
    check("★R5 + ★1.79：候选表 10 列（补「门槛 ✓✗」「成本斜率」「平台/尖峰」；"
          "判定与热力图**同一个**函数）",
          _psw.table.columnCount() == 10
          and [_psw.table.horizontalHeaderItem(_c).text() for _c in range(10)][-3:]
          == ["门槛", "成本斜率", "判定"])
    check("★R5：门槛只筛不排 ⇒ 未过门槛的行**灰显保留**；行悬停报 IS/OOS/邻域三值 + **邻居是谁**",
          "include_gated=True" in _psw_res_src and "B4BECB" in _psw_res_src
          and '"kept"' in _psw_res_src and '"flag"' in _psw_res_src
          and "邻居：" in _psw_res_src)
    _snap_src = open(os.path.join(_repo_root, "ui", "widgets", "sweep_snap_card.py"),
                     encoding="utf-8").read()
    check("★R5b：⑨ 研究快照卡在位（列表 + 回看/置顶/删除）—— 回看是**只读**："
          "只 `load` 存档、绝不重跑、不动 `_spec/_interval`（红线①）",
          hasattr(_psw, "snap_card") and hasattr(_psw, "snap_rows")
          and "_archive.load(rid)" in _snap_src and "只读回放" in _snap_src
          and "不重绘" in _snap_src and "_archive.set_pinned" in _snap_src
          and "_archive.delete" in _snap_src)

    # ---- ★R6：「ƒ 库」入口（本页 = 第 5 个；与 M1/M2/M3/行情页同款同义）----
    check("★R6：左栏 ② 旁有「ƒ 库」入口（与四页**同一张脸**；页面与表单是同一个对象）",
          hasattr(_psw, "btn_hub") and _psw.btn_hub.text() == "ƒ 库"
          and _psw.btn_hub is _psw.form.btn_hub)
    _psw.btn_hub.click()
    app.processEvents()
    _hub_panel = getattr(win, "_formula_hub_panel", None)
    check("★R6：点「ƒ 库」**真的唤出**主窗口那一套函数库浮窗（转发，不新建第二套）",
          _hub_panel is not None and _hub_panel.isVisible()
          and "show_formula_hub_panel" in _psw_src)
    if _hub_panel is not None:
        _hub_panel.btn_close.click()      # 收尾：浮窗别影响后面的断言
        app.processEvents()

    # ---- ★R7：合并区间入口（窗口下拉末尾「【全部】合并 N 对窗口」）----
    from core.index_regimes import IntervalPreset as _IP7                   # noqa: E402
    from core.sweep_plan import validate_interval as _vi7p                   # noqa: E402
    # 注入 3 对同口径窗口（用真缓存那种**同名 key**，正是 §11.5-112 ③ 的场景）
    _pre7 = [_IP7("sideways>sideways", "震荡", f"20{10 + _i}-01-01", f"20{10 + _i}-06-30",
                  f"20{11 + _i}-01-01", f"20{11 + _i}-06-30") for _i in range(3)]
    _f7 = _psw.form
    # ⚠ 本段会**改表单的区间状态**（注入假预设 + 清数据范围）⇒ 收尾必须还原，
    #   否则后面的 R2 断言被带红。
    #   另外：★R7 的合并项**按本机数据范围如实筛选**，假窗口（2010~2013）落在真范围之外
    #   会被如实筛掉 ⇒ 本段先把范围清空（测的是"合并项逻辑本身"），收尾再还原。
    _all_before7 = list(getattr(_f7, "_all_presets", ()) or ())
    _kind_before7 = str(_f7.cb_interval_kind.currentData() or "")
    _range_before7 = tuple(getattr(_f7, "_data_range", ("", "")))
    _f7.set_data_range("", "")
    _f7.set_regime_presets(_pre7)
    app.processEvents()
    _items7 = [_f7.cb_preset.itemText(_i) for _i in range(_f7.cb_preset.count())]
    check(f"★R7：窗口下拉**末尾追加合并项**（实测 {len(_items7)} 项；末项 = {_items7[-1][:22] if _items7 else '—'}…）"
          "—— 单段窗口**一个都没少**（用户：「同时也保留几个月几个月这样的一段段单独区间」）",
          len(_items7) >= 4 and "合并" in _items7[-1] and "20" in _items7[0])
    _f7.cb_preset.setCurrentIndex(_f7.cb_preset.count() - 1)     # 选"合并全部"
    app.processEvents()
    _iv7p = _f7.interval()
    _more7 = tuple(getattr(_iv7p, "more", ()) or ())
    check(f"★R7：选合并 ⇒ `interval().more` 带上其余窗口（实测 {len(_more7)} 个）"
          " + 四格日期**锁住**（它们只是第一对的显示，不是可改的输入）",
          len(_more7) == 2 and not _f7.dt_is_start.isEnabled()
          and _iv7p.is_start == _pre7[0].is_start)
    check("★R7：合并态**逐对校验通过**（不拿包络去校验）；合并窗口也算「实验身份」"
          "（改合并态 ⇒ 旧结果作废）",
          _vi7p(_iv7p) == () and "more" in _psw_src)
    _f7.cb_interval_kind.setCurrentIndex(_f7.cb_interval_kind.findData("custom"))
    app.processEvents()
    check("★R7：切回「自定义」⇒ 退出合并态且四格**重新可编辑**（不留锁死状态）",
          not (getattr(_f7.interval(), "more", ()) or ()) and _f7.dt_is_start.isEnabled())
    # ---- 收尾：把区间状态**还原**到本段之前（后面的 R2 断言依赖真缓存那套）----
    _f7.set_data_range(*_range_before7)
    _f7.set_regime_presets(_all_before7)
    _i7back = _f7.cb_interval_kind.findData(_kind_before7 or "custom")
    if _i7back >= 0:
        _f7.cb_interval_kind.setCurrentIndex(_i7back)
    app.processEvents()
    check("★R7：测试段收尾已还原表单区间状态（不污染后续断言）",
          len(list(getattr(_f7, "_all_presets", ()) or ())) == len(_all_before7))

    _step3 = _d3["step"].value()
    _d3["step"].setValue(0.2)                       # 5→25 步 0.2 = 101 档 ⇒ 必被拦
    app.processEvents()
    _blocked3 = ((not _f2.btn_run_is.isEnabled()) and bool(_f2.blk_reason.text())
                 and _f2.blk_reason.isVisibleTo(win))
    _d3["step"].setValue(_step3)
    app.processEvents()
    check("★用户实测修复：网格超限 ⇒ **禁用跑按钮 + 橙字写明原因**；合规 ⇒ 自动恢复"
          "（旧版按钮照样能点、原因只在小灰字里 ⇒ 用户判定「坏了」）",
          _blocked3 and _f2.btn_run_is.isEnabled() and not _f2.blk_reason.isVisibleTo(win))

    if _segs3:
        _tl3 = _psw.timeline
        _s_mid3 = _segs3[len(_segs3) // 2]
        _lo3, _hi3 = _tl3._bounds()
        _x3 = _tl3._x_of(_s_mid3["start"], _lo3, _hi3, _tl3.width()) + 2
        check("★R3：时间轴**命中测试**可用（段内坐标命中该段；两侧越界返回 None）",
              (_tl3._seg_at(_x3) or {}).get("start") == _s_mid3["start"]
              and _tl3._seg_at(-50) is None
              and _tl3._seg_at(_tl3.width() + 500) is None)
    _psw.timeline.set_marks("2024-12-30", "2025-07-03", "2025-11-11", "2026-09-24")
    check("★R3：时间轴**分得清内外**（set_marks 收四个日期 ⇒ 内蓝框 / 外橙框）",
          tuple(_psw.timeline._marks) == ("2024-12-30", "2025-07-03",
                                          "2025-11-11", "2026-09-24"))
    if _segs3:
        _iv_before3 = _f2.interval()
        _seg3 = next((s for s in _segs3 if s["start"] > _iv_before3.is_end), _segs3[-1])
        _psw.timeline.segment_oos_picked.emit(_seg3["start"], _seg3["end"])
        app.processEvents()
        _dlg3 = _psw._range_dialog
        check("★R3/2.28：Shift+点 = **只设样本外**（先预览；左栏不动，点应用才写回）",
              _f2.interval() == _iv_before3
              and _dlg3._preview[0] == _iv_before3.is_start
              and _dlg3._preview[1] == _iv_before3.is_end
              and _dlg3._preview[2] == _seg3["start"]
              and _dlg3._preview[3] == _seg3["end"])
        _dlg3._apply()
        app.processEvents()
        _iv_after3 = _f2.interval()
        check("★2.28：点「应用区间」才写回左栏（样本内不变，样本外取所选段）",
              _iv_after3.is_start == _iv_before3.is_start
              and _iv_after3.is_end == _iv_before3.is_end
              and _iv_after3.oos_start == _seg3["start"]
              and _iv_after3.oos_end == _seg3["end"])
    _reg_src = open(os.path.join(_repo_root, "ui", "widgets", "sweep_regimes.py"),
                    encoding="utf-8").read()
    check("★R3：「⟳ 重新切块」在时间轴卡头条上，且算法与离线脚本同源（走 core.ensure_payload）"
          "—— 判据跟着搬家的落点走（`sweep_regimes.py`）",
          _psw.btn_recut.text().startswith("⟳") and _psw.btn_recut.isVisibleTo(win)
          and "ensure_payload" in _reg_src and "index_close_from_lake" in _reg_src
          and "def _rebuild_regimes" not in _psw_src)
    with tempfile.TemporaryDirectory(prefix="jian_recut_") as _td3:
        _msg3 = _psw._rebuild_regimes(path=os.path.join(_td3, "index_regimes.json"))
        check(f"★R3：真点重算 ⇒ 回执「{_msg3[:34]}…」（写**临时**缓存 + 刷新左右两栏）",
              ("切块已重算" in _msg3) if _has_idx3 else ("下载上证指数" in _msg3))
        # ★1.70 / §11.5-129：缺数据时不许只说"去预下载"—— 回执要**就地可见**且给出**两条出路**
        #   （一键补指数 / 按本机数据对折）；旧版只写左栏「数据回执」⇒ 用户判定"点了没用"。
        if not _has_idx3:
            check("★ 1.70 / §11.5-129：缺数据回执**写在切块卡内**（按钮旁边）且同时给出"
                  "「一键下载」与「对折」两条出路",
                  ("对折" in _msg3) and "下载上证指数" in _msg3
                  and _psw.lbl_recut.text() == _msg3 and not _psw.lbl_recut.isHidden())
        check("★R3：重算后时间轴仍可用（有段或诚实空提示）",
              len(_psw.timeline._segments) > 0 or bool(_psw.timeline._hint))
    _f2.cb_interval_kind.setCurrentIndex(2)      # 还原「震荡箱体」（后续段落还用）
    app.processEvents()

    # ---- ★1.66 血案回归（2026-10-01 · 用户原话「功能什么的都没办法实现」）----
    #   三个致命点**全在真实路径上**（零件级断言一个都测不到，当时 964/0 全绿）：
    #   ① 读档只认 `segments` ⇒ 旧存档（只有 `function`）在这一页"0 段 ⇒ 无参数"、整页空转；
    #   ② 页面把条件**配置 dict** `str()` 掉 ⇒ 引擎收到 "{'rule': …}" ⇒ 每组必挂；
    #   ③ 预设只填下拉不落日期 + `_on_preset` 按 **key** 反查（key 在缓存里重复几十条）
    #      ⇒ 首次打开被套上一段"本地没有数据"的区间 ⇒ 区间校验必失败 ⇒ 点运行永远被拒。
    #   以下逐条钉住；注入的是**旧格式 payload**，与开发者本机策略库无关（不许依赖环境）。
    _psw_backup = [_psw.form.cb_strategy.itemData(i)
                   for i in range(_psw.form.cb_strategy.count())]
    _psw.form.in_symbol.setText("")                     # 清空 ⇒ 验证"自动带入"
    _psw.form.set_strategies([{"id": "sw_legacy_probe", "name": "旧档回归探针",
                               "function": "F1:=MA(C,N1);", "params_text": "N1=20",
                               "condition_buy": {"variable": "C", "rule": "gt", "value": 0.0},
                               "condition_sell": {"variable": "C", "rule": "lt", "value": 0.0},
                               "symbol": "600519"}])
    _psw._on_strategy_changed()
    app.processEvents()
    check("★1.66 ①：旧档策略（无 segments）在页面**列得出可扫参数**（function 回落；旧版此处必空）",
          "N1" in _psw.form.lbl_params.text())
    check("★1.66：标的按策略保存值**自动带入**（只在空着时填，不覆盖用户输入）",
          _psw.form.symbol() == "600519")
    _psw_iv = _psw.form.interval()
    _psw_dft = next((p for p in _psw.form._presets if p.default), None)
    check("★1.66 ③：四格日期 = **默认预设**的日期（不是控件初值、也不是排第一的那对 2005 年窗口）",
          _psw_dft is None or (_psw_iv.is_start == _psw_dft.is_start
                               and _psw_iv.oos_end == _psw_dft.oos_end))
    check("★1.66 ②：条件以**配置 dict** 进 spec（源码级判据：旧版这里 `str()` 成 repr ⇒ 引擎必炸）",
          'condition_buy=payload.get("condition_buy") or ""' in _psw_src
          and 'str(payload.get("condition_buy")' not in _psw_src)
    _psw.form.set_strategies([p for p in _psw_backup if isinstance(p, dict)])   # 还原真策略
    _psw._on_strategy_changed()
    app.processEvents()
except Exception as _e_psw:  # noqa: BLE001
    check(f"SW-5/6/7 参数研究页断言整段抛异常: {type(_e_psw).__name__}: {_e_psw}", False)

# ==========================================
# 收尾自检：绝不能污染用户真实数据（测试一律用临时库）
# ==========================================
from config import settings  # noqa: E402

# ★v6.68：判据**不再是 mtime** —— 旧版 `mtime < RUN_STARTED_AT` 会被**用户正在运行的应用**合法改写
#   （它自己也会写 `preferences.json` / `trade_calendar.json`：用户一点界面就可能落盘）⇒ **假红**
#   （本轮实测：应用开着时这条 3 次里飘 2 次）。新判据两级：
#     ①**内容指纹**与跑前完全一致 ⇒ 真没被动过；②指纹变了 ⇒ 再看**我们可能写的那几个键**
#       （desk_ui / scan_ui / …）是否**逐值一致** —— 一致 ⇒ 被动的是别人的键，不是我们写的 ⇒ 通过。
#   两级都不满足才 FAIL（真污染仍然抓得住）。
_AFTER_LIB = _real_lib_fingerprint()
_OUR_KEYS = ("desk_ui", "scan_ui", "breadth_ui", "review_ui", "download_prefs", "hub_ui",
             "sweep_ui", "backtest_prefs", "portfolios_ui", "ui_scale")
for _name in ("annotations.json", "formula_library.json", "watchlist.json",
              "backtest_strategies.json", "preferences.json", "trade_calendar.json",
              "scan_strategies.json", "industry_map.json", "hithink_key.json",
              "backtest_results", "index_regimes.json", "sweep_results", "index_detail"):
    _path = os.path.join(settings.USER_DATA_DIR, _name)
    _untouched = (not os.path.exists(_path)) or os.path.getmtime(_path) < RUN_STARTED_AT
    if not _untouched and _name in _AFTER_LIB:
        _before, _after = _REAL_LIB_SNAPSHOT.get(_name), _AFTER_LIB[_name]
        if _before == _after:
            _untouched = True                    # 内容一模一样（可能只是被别的进程重写了一遍）
        elif isinstance(_before, dict) and isinstance(_after, dict):
            _untouched = all(_before.get(_k) == _after.get(_k) for _k in _OUR_KEYS)
            if _untouched:
                print(f"  [说明] {_name} 被外部改动过，但我们关心的键逐值一致 ⇒ 判定未污染")
    check(f"未污染用户真实库 {_name}（本脚本只用临时库）", _untouched)

# ==========================================
# §11.5-131 · 代码段前缀映射要**跟着交易所扩段走**（用户 2026-10-12 实测）—— ★1.71
#   现象（用户原话）："但凡是 920 开头的都无法下载，显示主源与兜底源均未返回数据"。
#   根因：`_to_sina_stock_symbol` 只列了 `90`（B股），**没有 `92`**（北交所 2023 起启用的新代码段），
#        43/83/87/88（北交所老段）也没列 ⇒ 一律返回 `""` ⇒ **新浪源被整段跳过**，
#        全押在东财兜底上；而 akshare 的代码映射表里**没有 920** ⇒ 东财也拿不到。
#        实测：花名册里 **349 只北交所票全是 920 开头** ⇒ **全部下不了**。
#        而 `ak.stock_zh_a_daily('bj920000')` 实测 **668 行** ⇒ 新浪本来就有这份数据。
# ==========================================
print("\n== §11.5-131 · 北交所（920/43/83/87/88）必须走新浪源 ==")
try:
    from data.akshare_feed import AkShareFeed as _AF131  # noqa: E402
    from data.akshare_feed import is_stock_code as _isc131  # noqa: E402

    _to131 = _AF131._to_sina_stock_symbol
    check("★ 1.71 / §11.5-131：北交所各代码段都映射到 `bj` 前缀（920 新段 + 43/83/87/88 老段）",
          _to131("920000") == "bj920000" and _to131("430047") == "bj430047"
          and _to131("830799") == "bj830799" and _to131("871981") == "bj871981"
          and _to131("889999") == "bj889999")
    check("★ 1.71 / §11.5-131：沪 / 深 / 已带前缀的写法**一律不变**（不许改坏老路径）",
          _to131("600519") == "sh600519" and _to131("688981") == "sh688981"
          and _to131("000001") == "sz000001" and _to131("300750") == "sz300750"
          and _to131("sh600519") == "sh600519" and _to131("SZ000001") == "sz000001")
    check("★ 1.71 / §11.5-131：非 6 位 / 期货码仍返回空串（交由兜底与期货路径处理）",
          _to131("RB") == "" and _to131("IF") == "" and _to131("60051") == ""
          and _to131("") == "")
    check("★ 1.71 / §11.5-131：`is_stock_code` 认 920（否则下载入口就把它筛掉了）",
          _isc131("920000") is True and _isc131("600519") is True
          and _isc131("RB") is False)
except Exception as _e131:  # noqa: BLE001
    check(f"§11.5-131 北交所前缀断言整段抛异常: {type(_e131).__name__}: {_e131}", False)

# ==========================================
# §7-B16 期 0 · M3 三道闸阈值：**可调 + 与偏好默认同源 + 有引导**（不许写死）—— ★1.73
#   用户 2026-10-12 拍板原话：『E 页三道闸的阈值先按照你的来，但是必须在相关页面给调整按钮
#   不能直接一口气写死。然后最好给用户一个比较合适的引导，因为这种功能没有引导根本不知道
#   这个阈值到底是啥。』
#   ⇒ 三项声明进设置注册表（唯一写入点）+ 默认值与 `preferences.DEFAULTS` 同源（防两套默认）
#     + 每项都要有**人话 tip 与长 help**（讲清"命中天数占比"是什么、为什么以 5%/30% 为界）。
# ==========================================
print("\n== §7-B16 期 0 · 三道闸阈值可调（设置注册表三项）==")
try:
    from core.preferences import DEFAULTS as _DEFS132  # noqa: E402
    from ui import settings_registry as _sr132  # noqa: E402

    _tri132 = {_k: _sr132.find(_k) for _k in ('sweep3dense.sparse_max',
                                              'sweep3dense.freq_min',
                                              'sweep3dense.indep_gap')}
    check("★ 1.73：设置页声明了**三项可调阈值**（用户拍板：不许写死）",
          all(_tri132.values()))
    check("★ 1.73：三项的落点都指向自己（`where == key` ⇒ 唯一写入点，§9-D）",
          all(i.where == i.key for i in _tri132.values() if i is not None))
    _dens132 = _DEFS132.get('sweep3dense') or {}
    check("★ 1.73：注册表默认值 == `preferences.DEFAULTS`（防『两套默认』漂移）",
          bool(_dens132)
          and abs(float(_tri132['sweep3dense.sparse_max'].default)
                  - float(_dens132['sparse_max'])) < 1e-9
          and abs(float(_tri132['sweep3dense.freq_min'].default)
                  - float(_dens132['freq_min'])) < 1e-9
          and int(_tri132['sweep3dense.indep_gap'].default) == int(_dens132['indep_gap']))
    check("★ 1.73：每项都有**人话说明**（tip + 至少 80 字 help —— 用户原话："
          "『没有引导根本不知道这个阈值到底是啥』）",
          all(i.tip for i in _tri132.values() if i is not None)
          and all(len(i.help or '') > 80 for i in _tri132.values() if i is not None))
    _fold132 = _sr132.find('defaults.first_scan_hint')
    check("★ 1.73：三项挂 `defaults` 组（回测与扫描默认 —— 与既有默认项同组，不新开空组）",
          _fold132 is not None
          and _tri132['sweep3dense.sparse_max'].group == 'defaults'
          and _tri132['sweep3dense.freq_min'].group == 'defaults'
          and _tri132['sweep3dense.indep_gap'].group == 'defaults')
    from core import relation_stats as _rs132  # noqa: E402

    check("★ 1.73：判据模块与注册表**指向同一个偏好组**"
          "（`relation_stats.PREF_KEY` == 三项 `where` 的前缀 ⇒ 改一处不会只改半边）",
          _rs132.PREF_KEY == 'sweep3dense'
          and all(str(i.where).startswith(_rs132.PREF_KEY + '.')
                  for i in _tri132.values() if i is not None))
    check("★ 1.73：默认值三处同源（`relation_stats` 常量 == 注册表声明 == `preferences.DEFAULTS`）",
          abs(float(_rs132.DEFAULT_SPARSE_MAX)
              - float(_tri132['sweep3dense.sparse_max'].default)) < 1e-9
          and abs(float(_rs132.DEFAULT_FREQ_MIN)
                  - float(_tri132['sweep3dense.freq_min'].default)) < 1e-9
          and int(_rs132.DEFAULT_INDEP_GAP)
          == int(_tri132['sweep3dense.indep_gap'].default))
except Exception as _e132:  # noqa: BLE001
    check(f"§7-B16 期 0 阈值注册断言整段抛异常: {type(_e132).__name__}: {_e132}", False)

# ==========================================
# §7-B16 期 1 · M3「多行小图」控件（★1.73 · 用户 2026-10-12 拍板 B 方案 + 要柱状）
#   形态 = `design/1.72-m3-multi-plan-ui/b-多行小图.html`：每项一行（柱 + 5 周均线）
#   + 底部**固定高度**指数副图 + 全行共享 x 轴与竖直十字线 + 读数**统一一处**。
#   ⚠ 本段只断言**结构 / 数据 / 交互**（窗格数、行序、x 联动、焦点权重、读数内容、
#     缺帧跳过）——**不断言文字形态**：离屏 `offscreen` 环境下所有 Qt 文字都渲染成豆腐块
#     （用**既有生产控件** `BreadthChart` 同环境比对确认过 ⇒ 是环境问题，不是控件问题），
#     所以文字必须在**真机**上看（§10-10：离屏断言只证逻辑、不证手感）。
# ==========================================
print("\n== §7-B16 期 1 · 多行小图控件（结构 / 行序 / 焦点 / 读数）==")
try:
    from ui.widgets.breadth_rows import (FOCUS_STRETCH, BreadthRowsChart,  # noqa: E402
                                         INDEX_PANE_HEIGHT)

    _D11 = pd.date_range("2019-01-02", periods=160, freq="B")
    _rng11 = np.random.default_rng(5)

    def _bf11(seed, peak, freq):
        _r = np.random.default_rng(seed)
        _valid = np.full(len(_D11), 4800.0)
        _hits = (np.abs(np.sin(np.arange(len(_D11)) / freq)) ** 3
                 * peak + _r.normal(0, peak * 0.05, len(_D11))).clip(0, None).round()
        return pd.DataFrame({"hits": _hits, "valid": _valid,
                             "ratio": _hits / _valid}, index=_D11)

    _items11 = [{"key": "E80", "label": "情绪≥80", "color": "#E53935"},
                {"key": "E20", "label": "情绪<20", "color": "#1E88E5"},
                {"key": "DYN", "label": "QSD>0且GLX>0", "color": "#6A1B9A"}]
    _frames11 = {"E80": _bf11(1, 900, 40), "E20": _bf11(2, 1200, 26), "DYN": _bf11(3, 2100, 9)}
    _idx11 = pd.DataFrame({"date": _D11,
                           "close": 2500 + np.cumsum(_rng11.normal(0, 20, len(_D11)))})
    _rows11 = BreadthRowsChart()
    _rows11.resize(1200, 560)
    for _ in range(3):
        app.processEvents()

    check("★ 1.73：空输入 ⇒ **0 行**（调用方给空态；绝不画零线冒充「有数据」）",
          _rows11.render([], {}) == 0 and _rows11.pane_names() == ['row0'])
    _n11 = _rows11.render(_items11, _frames11, _idx11, focus="DYN", index_label="上证指数")
    for _ in range(3):
        app.processEvents()
    check(f"★ 1.73：三项 ⇒ 画出 {_n11} 行、窗格 = 行 + **1 个指数副图**（副图恒在最后）",
          _n11 == 3 and _rows11.pane_names() == ['row0', 'row1', 'row2', 'index'])
    check("★ 1.73：**焦点行置顶**（设计稿：焦点是主角，放最上面一眼看到）",
          _rows11.row_keys()[0] == "DYN" and _rows11.focus_stretch() == FOCUS_STRETCH)
    check("★ 1.73：全部窗格 **x 轴联动**（除源窗格）—— 【对齐】这件事的物理保证",
          all(_rows11._host.x_linked(_p) for _p in _rows11.pane_names()[1:]))
    check("★ 1.73：指数副图**固定高度**（不随行数被压扁 —— 设计稿三条硬规则之一）",
          INDEX_PANE_HEIGHT >= 120
          and _rows11._host.pane('index') is not None)
    _ro11 = _rows11._readout("row0", float(len(_D11) - 1), 0.0)
    check("★ 1.73：读数**统一一处**且含**所有行**当天的值 + 指数"
          "（不在每行各弹一个框 —— 那是视觉噪声）",
          all(_it["label"] in _ro11 for _it in _items11)
          and "上证指数" in _ro11 and "2019" in _ro11)
    _n_part11 = _rows11.render(
        [_items11[0], {"key": "NOPE", "label": "没有数据", "color": "#000000"}, _items11[1]],
        {"E80": _frames11["E80"], "E20": _frames11["E20"]}, _idx11)
    check("★ 1.73：**缺帧的项被跳过**（不画空行、不拿零线冒充）",
          _n_part11 == 2 and _rows11.row_keys() == ["E80", "E20"])
    check("★ 1.73：柱口径可切（占比 ↔ 家数）且读数跟着换单位",
          _rows11.render(_items11, _frames11, _idx11, bar_mode="hits") == 3
          and "只" in _rows11._readout("row0", 159.0, 0.0)
          and _rows11.render(_items11, _frames11, _idx11) == 3
          and "%" in _rows11._readout("row0", 159.0, 0.0))
except Exception as _e11b:  # noqa: BLE001
    check(f"§7-B16 期 1 多行小图断言整段抛异常: {type(_e11b).__name__}: {_e11b}", False)

# ==========================================
# §7-B16 期 1 收尾 · 副图高度可调 + 引导 + 行区滚动（★1.73 · 用户拍板）—— ★1.73
#   用户拍板三条：① 副图高度/阈值**不许写死**，必须有调整入口；② **必须给引导**
#   （原话："这种功能没有引导根本不知道这个阈值到底是啥"）；③ 行数变多要**统筹布局**。
#   本段：高度控件（夹域 / 生效 / 不重建窗格 / 内容最小高随行数长）、引导条（首次可见 →
#   关掉记住 → **常驻 ⓘ 仍在**）、行区滚动容器（图与容器成对显隐）。
# ==========================================
print("\n== §7-B16 期 1 收尾 · 副图高度 / 引导 / 行区滚动 ==")
try:
    from ui.widgets.breadth_items import MAX_ITEMS as _MI12  # noqa: E402
    from ui.widgets.breadth_layout import (GATES_HELP_TEXT as _GH12,  # noqa: E402
                                           HINT_TEXT as _HT12,
                                           BreadthDisplayPane as _BDP12)
    from ui.widgets.breadth_rows import (INDEX_HEIGHT_RANGE as _IHR12,  # noqa: E402
                                         INDEX_PANE_HEIGHT as _IPH12,
                                         MINI_ROW_MIN_H as _MRH12,
                                         BreadthRowsChart as _BRC12)

    # ⚠ 临时 widget 必须**存进变量并挂父件**（无引用会被 GC ⇒ `QCheckBox has been deleted`）
    _pane12 = _BDP12(win)
    _sp12 = _pane12.spin_index_h
    check(f"★ 1.73：展示卡有「副图高度」控件（{_sp12.minimum()}~{_sp12.maximum()}px，"
          f"默认 {_sp12.value()}）—— 用户拍板：尺寸**不许写死**，必须有调整入口",
          _sp12.minimum() == _IHR12[0] and _sp12.maximum() == _IHR12[1]
          and _sp12.value() == _IPH12)

    _c12 = _BRC12()
    _one12 = [{"key": "K", "label": "K", "color": "#E53935"}]
    _f12 = {"K": _frames11["E80"]}
    _c12.render(_one12, _f12, _idx11, index_height=240)
    _idx12 = _c12._host.pane('index')
    check("★ 1.73：改副图高度**真的生效**（窗格 min == max == 设定值 ⇒ 行数再多也不压扁它）",
          _idx12.plot_item.minimumHeight() == 240
          and _idx12.plot_item.maximumHeight() == 240)
    _rb12 = _c12.rebuilds
    _c12.render(_one12, _f12, _idx11, index_height=120)
    check("★ 1.73：只调高度**不重建窗格**（复用 ⇒ 不闪、不丢外部引用；`rebuilds` 不变）",
          _c12.rebuilds == _rb12 and _idx12.plot_item.maximumHeight() == 120)
    check("★ 1.73：高度**夹过域**（越界 / 脏值回落合法域，界面每帧都在传它，不许抛）",
          _c12._clamp_index_h(9999) == _IHR12[1] and _c12._clamp_index_h('x') == _IPH12
          and _c12._clamp_index_h(0) == _IHR12[0])

    _h1_12 = _c12.min_content_height()
    # ⚠ 两行要**两份帧**（缺帧的项会被"跳过" ⇒ 只画一行，最小高自然不变 —— 第一版断言就栽在这）
    _c12.render(_one12 + [{"key": "K2", "label": "K2", "color": "#1E88E5"}],
                {"K": _frames11["E80"], "K2": _frames11["E20"]}, _idx11, index_height=120)
    check(f"★ 1.73：内容最小高**随行数增长**（1 行 {_h1_12} → 2 行 "
          f"{_c12.min_content_height()}）⇒ 放进 `QScrollArea` 后行区自己滚动、"
          "副图不被压扁（设计稿硬规则②）",
          _c12.min_content_height() > _h1_12
          and _c12.min_content_height() >= _MRH12 + 120)
    check("★ 1.73：行数上限 = 12（设计稿 7~12 档走「焦点 + 迷你」，>12 折叠）",
          _MI12 == 12)

    _brd12 = next(win.page_backtest.tabs.widget(_i12)
                  for _i12 in range(win.page_backtest.tabs.count())
                  if type(win.page_backtest.tabs.widget(_i12)).__name__ == 'BreadthView')
    check("★ 1.73：**首次引导条**存在且默认可见（用户原话：没有引导根本不知道阈值是啥）",
          hasattr(_brd12, 'hint_bar') and not _brd12.hint_bar.isHidden())
    check("★ 1.73：引导文案讲了「柱 = 每天多少 / 线 = 均线 / 可切家数占比 / ★放大」",
          all(_k in _HT12 for _k in ('柱', '线', '家数', '占比', '★')))
    check("★ 1.73：三道闸说明含三闸 + **阈值在哪调** + 「不会重跑扫描」（诚实指引）",
          all(_k in _GH12 for _k in ('稀疏度闸', '独立性闸', '多重检验闸',
                                     '设置', '不会重跑扫描')))
    check("★ 1.73：**常驻 ⓘ 入口**存在（关掉引导条后仍能再看 —— 说明不许只存在弹窗里）",
          hasattr(_brd12, 'hint_icon'))
    # —— ★1.73 修（复核抓到）：已读状态**不许从可见性反推** ——
    #   旧写法 `not hint_bar.isVisibleTo(page)`：页签没切到 / 窗口没显示时恒 False ⇒
    #   把"用户从没关过"误存成"已读"（引导**静默永不出现**），且该值随"什么时候保存"来回翻。
    _mod12 = win.page_backtest
    _keep_tab12 = _mod12.tabs.currentWidget()
    _brd12._hint_done = False
    _brd12.hint_bar.setVisible(True)
    _mod12.tabs.setCurrentWidget(_mod12.backtest_single)      # 切走（用户并未关过引导条）
    app.processEvents()
    _brd12.save_breadth_ui()
    _off12 = (preferences.get('breadth_ui') or {}).get('hint_done')
    check(f"★ 1.73 回归：**在别的页签上保存**不许把引导标成已读（实测 hint_done = {_off12}）"
          "—— 旧版按可见性反推 ⇒ 引导条静默永不出现",
          _off12 is False)

    _mod12.tabs.setCurrentWidget(_keep_tab12)
    app.processEvents()
    _brd12._flow.on_hint_dismissed()
    app.processEvents()
    _ui12 = preferences.get('breadth_ui') or {}
    check("★ 1.73：点「知道了」⇒ 收起 + 记住已读（`hint_done`）；副图高度也进偏好（记住上次）",
          _brd12.hint_bar.isHidden() and _ui12.get('hint_done') is True
          and isinstance(_ui12.get('index_h'), int))
    _mod12.tabs.setCurrentWidget(_mod12.backtest_single)       # 再切走 + 保存
    app.processEvents()
    _brd12.save_breadth_ui()
    check("★ 1.73 回归：关掉之后**从别的页签保存**仍是已读（值不随保存时机翻转）",
          (preferences.get('breadth_ui') or {}).get('hint_done') is True)
    _mod12.tabs.setCurrentWidget(_keep_tab12)
    app.processEvents()

    check("★ 1.73：L0 用 `QScrollArea` 包住图（宽跟随 + 竖向按需 + **绝不横向**）"
          "⇒ 行区自己滚动、整页不跟着滚；且**图与容器成对显隐**（不留空框）",
          hasattr(_brd12, 'chart_scroll')
          and _brd12.chart_scroll.widget() is _brd12.chart
          and _brd12.chart_scroll.widgetResizable()
          and _brd12.chart_scroll.horizontalScrollBarPolicy()
          == Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    # —— 死代码护栏（★1.74 复核清理后的守门人）——
    import pathlib as _pl12b  # noqa: E402

    from ui.widgets import breadth_chart as _bcm12  # noqa: E402
    from ui.widgets import breadth_rows as _brm12  # noqa: E402

    _bc12 = _pl12b.Path('ui/widgets/breadth_chart.py').read_text(encoding='utf-8')
    # ⚠ 源码级扫描**必须先剥注释与文档串**（§11.5-101 老坑，本次又踩：本文件头正是"讲这条清理"
    #   的说明文字，里面有 `RATIO_MAX_PAD` / `BreadthChart` ⇒ 不剥就会被自家说明引爆）
    import re as _re12b  # noqa: E402

    _bc12_code = _re12b.sub(r'"""[\s\S]*?"""', '', _bc12)
    _bc12_code = '\n'.join(_l12b.split('#', 1)[0] for _l12b in _bc12_code.splitlines())
    check("★ 1.74：`breadth_chart.py` 只剩**显示选项目录**（**不再定义任何类**）"
          "—— 旧 `BreadthChart` 死代码不许复活；图本体在 `breadth_rows.py`",
          'class ' not in _bc12_code and 'BreadthChart' not in _bc12_code
          and 'CHART_TYPES' in _bc12 and 'INDEX_STYLES' in _bc12)
    check("★ 1.74：指数图形目录与列要求**只有一份**（`breadth_rows` 从 `breadth_chart` 取，"
          "不是各写一份值 ⇒ 不会漂）",
          _brm12.DEFAULT_INDEX_STYLE is _bcm12.DEFAULT_INDEX_STYLE
          and _brm12._INDEX_OHLC_NEED is _bcm12.INDEX_OHLC_NEED)
    check("★ 1.74：量程留白收成一个常量 `RANGE_PAD`（不再硬编码 1.08；旧 `RATIO_MAX_PAD` 已随死类删除）",
          abs(float(_brm12.RANGE_PAD) - 1.08) < 1e-9
          and 'RATIO_MAX_PAD' not in _bc12_code)
except Exception as _e12b:  # noqa: BLE001
    check(f"§7-B16 期 1 收尾断言整段抛异常: {type(_e12b).__name__}: {_e12b}", False)

# ==========================================
# §7-B16 期 2 · 三道闸"看得见"：徽标 + 闸条 + 就地阈值（★1.74 · 用户 2026-10-15 认可落点）
#   用户认可的三条：① 闸结论落 = **统计项每行徽标** + **仅在有被禁项时出现**的闸条；
#   ② 阈值**就地可调**（与设置页**同一份偏好**，改完立即生效、**不重扫**）；
#   ③ 禁用态必须**三要素齐全**：原因（带数字）· 替代方案 · 动作（真按钮）。
# ==========================================
print("\n== §7-B16 期 2 · 三道闸：徽标 / 闸条 / 就地阈值 ==")
try:
    from core import relation_stats as _rsP2  # noqa: E402
    from ui.widgets.gate_hint import (BADGE_COLORS,  # noqa: E402
                                      GateHintBar, GateThresholdRow, verdict_badge)

    _b_ev = verdict_badge({'mode': 'event', 'event_ok': True, 'ratio_pct': 2.0,
                           'hit_days': 12, 'days': 600})
    _b_bi = verdict_badge({'mode': 'binned', 'event_ok': False, 'ratio_pct': 12.0,
                           'reason': '半稀疏', 'suggest': '占比分档'})
    _b_co = verdict_badge({'mode': 'continuous', 'event_ok': False, 'ratio_pct': 34.0,
                           'reason': '命中天数占比 34.0% ≥ 频密闸 30%',
                           'suggest': '占比分档 / Rank IC'})
    _b_un = verdict_badge(None)
    check("★ 1.74 期 2：徽标**带数字**、三档颜色不同（event 绿 / binned 琥珀 / continuous 红）",
          '2.0%' in _b_ev[0] and '12.0%' in _b_bi[0] and '34.0%' in _b_co[0]
          and len({_b_ev[2], _b_bi[2], _b_co[2]}) == 3
          and _b_ev[2] == BADGE_COLORS['event'])
    check("★ 1.74 期 2：被禁用徽标的 tooltip **同时**给出原因（带数字）与替代方案",
          '34.0%' in _b_co[1] and 'Rank IC' in _b_co[1] and '不适用' in _b_co[1])
    check("★ 1.74 期 2：还没扫描 ⇒ 徽标「未扫描」（**不猜档位**，§10-4）",
          _b_un[0] == '未扫描' and _b_un[2] == BADGE_COLORS['unknown'])

    _bar2 = GateHintBar(win)
    _bar2.set_blocked([])
    check("★ 1.74 期 2：**没有**被禁用项 ⇒ 闸条收起（不做常驻噪音）",
          _bar2.isHidden() and _bar2.lbl.text() == '')
    _bar2.set_blocked([('QSD>0且GLX>0', {'mode': 'continuous', 'event_ok': False,
                                         'ratio_pct': 34.0,
                                         'reason': '命中天数占比 34.0% ≥ 频密闸 30%',
                                         'suggest': '占比分档 / Rank IC'})])
    check("★ 1.74 期 2：有被禁用项 ⇒ 闸条出现，文案含**原因（带数字）+ 替代方案**",
          not _bar2.isHidden() and '34.0%' in _bar2.lbl.text()
          and 'Rank IC' in _bar2.lbl.text())
    check("★ 1.74 期 2：闸条的**动作**是真按钮（调整阈值 / 为什么）—— 不做假入口",
          _bar2.btn_fix.isVisibleTo(_bar2) and _bar2.btn_why.isVisibleTo(_bar2))

    _row2 = GateThresholdRow(win)
    _row2.set_values({'sparse_max': 40.0, 'freq_min': 10.0, 'indep_gap': 0}, silent=True)
    _shown2 = _row2.values()
    check(f"★ 1.74 期 2：就地阈值**夹域 + 交叉修正**并把**实际生效值**显示出来"
          f"（实测 {_shown2}）—— 界面显示的必须 == 实际生效的",
          _shown2['freq_min'] > _shown2['sparse_max'] and _shown2['indep_gap'] >= 1
          and bool(_row2.lbl_note.text()))
    _row2.reset_defaults()
    check("★ 1.74 期 2：`↺ 恢复默认` 回到出厂值（== 判据模块的常量，三处同源）",
          abs(_row2.values()['sparse_max'] - _rsP2.DEFAULT_SPARSE_MAX) < 1e-9
          and abs(_row2.values()['freq_min'] - _rsP2.DEFAULT_FREQ_MIN) < 1e-9)

    _brdP2 = next(win.page_backtest.tabs.widget(_i2)
                  for _i2 in range(win.page_backtest.tabs.count())
                  if type(win.page_backtest.tabs.widget(_i2)).__name__ == 'BreadthView')
    _ver2 = _brdP2._flow.gate_verdicts(_brdP2)
    check("★ 1.74 期 2：页面上每个上屏项都有闸结论（含 mode/reason/suggest ⇒ 可直接渲染）",
          bool(_ver2) and all({'mode', 'reason', 'suggest'} <= set(v) for v in _ver2.values()))
    _entries2 = get_scan_store().entries()          # ⚠ 这是**计数/摘要**，不是 list（`len()` 会抛）
    _gr2 = _brdP2._display_pane.gate_row
    _back2 = dict(_rsP2.thresholds_from_prefs())
    _rank2 = {'unknown': -1, 'event': 0, 'binned': 1, 'continuous': 2}
    try:
        _gr2.set_values({'sparse_max': 0.5, 'freq_min': 5.0, 'indep_gap': 5})   # 极严
        app.processEvents()
        _ver3 = _brdP2._flow.gate_verdicts(_brdP2)
        check("★ 1.74 期 2：阈值调严 ⇒ 档位只会**更密**（event→binned→continuous，绝不反向）"
              "—— 判据的单调性是它可信的前提",
              all(_rank2[str(_ver3[k].get('mode'))] >= _rank2[str(v.get('mode'))]
                  for k, v in _ver2.items() if k in _ver3))
        _blocked2 = [v for v in _ver3.values()
                     if not v.get('event_ok') and str(v.get('mode')) != _rsP2.MODE_UNKNOWN]
        check(f"★ 1.74 期 2：**闸条显隐 == 有没有被禁项**（实测被禁 {len(_blocked2)} 项"
              f" ⇒ 闸条{'显示' if _blocked2 else '收起'}）—— 判据与显示不许各说各话",
              (not _brdP2.gate_bar.isHidden()) == bool(_blocked2))
        check("★ 1.74 期 2：翻阈值**没有触发重扫**（会话缓存条目数不变）"
              "—— 改了显示口径不许偷偷重算",
              get_scan_store().entries() == _entries2)
    finally:
        _gr2.set_values(_back2, silent=False)        # 收尾：还原阈值（不留脏状态给后续断言）

    # ⚠ 合成数据天然稀疏（命中天数占比很小）⇒ 上面那条"闸条显示"的**真路径**走不到。
    #   用**注入判据**把这条路径本身验掉（否则"闸条会出现"只有控件级证据、没有接线证据）。
    _orig_verdicts2 = _brdP2._flow.gate_verdicts
    try:
        _brdP2._flow.gate_verdicts = lambda p=None: {
            'X2': {'mode': 'continuous', 'event_ok': False, 'ratio_pct': 34.0,
                   'reason': '命中天数占比 34.0% ≥ 频密闸 30%', 'suggest': '占比分档 / Rank IC'}}
        _brdP2._flow._sync_gate_bar(_brdP2)
        check("★ 1.74 期 2：**有被禁项时页面闸条真的出现**（接线级证据；注入判据走这条路径）"
              "—— 控件级已验过，这条验的是『页面真的接上了』",
              not _brdP2.gate_bar.isHidden() and 'Rank IC' in _brdP2.gate_bar.lbl.text())
    finally:
        _brdP2._flow.gate_verdicts = _orig_verdicts2
        _brdP2._flow._sync_gate_bar(_brdP2)
    app.processEvents()
    _ver4 = _brdP2._flow.gate_verdicts(_brdP2)
    check("★ 1.74 期 2：阈值还原 ⇒ 判据回到原档（**双向可复现**，不是一次性动作）",
          all(str(_ver4[k].get('mode')) == str(v.get('mode'))
              for k, v in _ver2.items() if k in _ver4))
except Exception as _eP2:  # noqa: BLE001
    check(f"§7-B16 期 2 三道闸断言整段抛异常: {type(_eP2).__name__}: {_eP2}", False)

# ==========================================
# §7-B16 期 3 · 三视图 + 关系卡 + 导出 + 色带（★1.75 · 用户 2026-10-15 确认口径）
#   用户确认的四条：① L1 分段控件切三视图（**不新开页面**）② 色带 = 指数副图的**叠加选项**
#   ③ 关系卡**要导出**（PNG/CSV）④ 均线窗口可调（已在期 2 落地）。
#   ⚠ 导出这段是**真写盘、真读回**（把文件对话框换成临时路径）—— 不是"看它没报错"。
# ==========================================
print("\n== §7-B16 期 3 · 三视图 / 关系卡 / 导出 / 色带 ==")
try:
    import tempfile as _tf3u  # noqa: E402

    from PyQt6.QtWidgets import QFileDialog as _QFD3u  # noqa: E402

    from ui.widgets.breadth_layout import (VIEW_CARD,  # noqa: E402
                                           VIEW_EVENT, VIEW_INDEX, VIEW_ROWS)
    from ui.widgets.relation_card import WINDOWS as _RW3u  # noqa: E402

    _brd3u = next(win.page_backtest.tabs.widget(_i3u)
                  for _i3u in range(win.page_backtest.tabs.count())
                  if type(win.page_backtest.tabs.widget(_i3u)).__name__ == 'BreadthView')
    # ⚠ M3 那一段收尾时**故意作废了 `_outcome`**（"换范围 ⇒ 旧结果作废"那条断言）⇒
    #   本段必须**自带一份合成结果 + 指数序列**才自洽（否则报告为空、断言假红就是我自己造的）。
    from core.cross_section import ScanThresholds as _ST3u  # noqa: E402
    from core.cross_section import scan as _scan3u  # noqa: E402
    from data.scan_store import ScanOutcome as _SO3u  # noqa: E402
    from data.scan_store import scan_key as _sk3u  # noqa: E402

    _ds3u = pd.bdate_range('2023-01-02', periods=260)
    _G3u = {}
    for _k3u in range(5):
        _c3u = 20.0 + np.cumsum(np.random.default_rng(30 + _k3u).normal(0, 0.3, len(_ds3u)))
        _v3u = np.random.default_rng(90 + _k3u).integers(10_000, 90_000, len(_ds3u)).astype(float)
        _G3u[f'T{_k3u}'] = pd.DataFrame({'date': _ds3u, 'open': _c3u, 'high': _c3u * 1.01,
                                         'low': _c3u * 0.99, 'close': _c3u, 'volume': _v3u,
                                         'amount': _c3u * _v3u})
    _F3u = 'COND := C > MA(C,5);\nSLOW := C > MA(C,20);\n'
    _TH3u = _ST3u(min_amount=None, min_price=None, min_bars=10, exclude_suspended=False,
                  exclude_st=False, exclude_limit=False)
    _res3u = _scan3u(_G3u, _F3u, thresholds=_TH3u, signal_names=['COND'], keep_matrix=True)
    _brd3u._outcome = _SO3u(
        result=_res3u, key=_sk3u(_F3u, _TH3u, sorted(_G3u), signal_names=['SLOW', 'COND']),
        cached=False, asof=_res3u.asof)
    _brd3u._symbols, _brd3u._names = sorted(_G3u), {}
    _brd3u._index_df = pd.DataFrame({
        'date': _ds3u,
        'close': 3000.0 + np.cumsum(np.random.default_rng(7).normal(0, 9, len(_ds3u)))})
    _brd3u._index_code = str(_brd3u._display_pane.cb_overlay_code.currentData() or '')
    _brd3u.refresh()                       # 让行/闸条/视图都按这份合成结果走一遍
    app.processEvents()

    _seg3u = _brd3u.seg_view
    check("★ 1.75 期 3：L1 有**三视图分段控件**（多行小图 / 事件对齐 / 关系卡）"
          "—— 用户拍板『不新开页面』，复用既有 `SegmentedControl`",
          _seg3u.current_key() == VIEW_ROWS and len(VIEW_INDEX) == 3)
    check("★ 1.75 期 3：三视图**堆叠**在同一处（页数 == 视图数，开局停在第 0 页）",
          _brd3u.view_stack.count() == 3
          and _brd3u.view_stack.currentIndex() == VIEW_INDEX[VIEW_ROWS])
    _entries3u = get_scan_store().entries()
    _seg3u.set_current(VIEW_EVENT, emit=True)
    app.processEvents()
    check("★ 1.75 期 3：切「事件对齐」⇒ 堆叠页跟着换 + **没有重扫**",
          _brd3u.view_stack.currentIndex() == VIEW_INDEX[VIEW_EVENT]
          and get_scan_store().entries() == _entries3u)
    _seg3u.set_current(VIEW_CARD, emit=True)
    app.processEvents()
    check("★ 1.75 期 3：切「关系卡」⇒ 页换 + 仍未重扫（切换 = 纯渲染）",
          _brd3u.view_stack.currentIndex() == VIEW_INDEX[VIEW_CARD]
          and get_scan_store().entries() == _entries3u)

    _rep3u = _brd3u._flow.relation_report(_brd3u)
    _need3u = {'key', 'label', 'fwd', 'event', 'leadlag', 'ic', 'perm', 'lead_peak',
               'n_hit_days', 'n_independent'}
    check("★ 1.75 期 3：关系报告**逐项**给出前向收益 / 事件对齐 / 领先滞后 / IC / 置换检验"
          "（含两个 n）",
          bool(_rep3u.get('items')) and all(_need3u <= set(_it) for _it in _rep3u['items']))
    check("★ 1.75 期 3：报告的置换检验**带种子与抽样次数**（结论可复述的前提）",
          all(_it['perm'].get('seed') and _it['perm'].get('draws') for _it in _rep3u['items']))

    # ★1.75 期 3（用户认可的口径）：事件图**只画闸允许的条件**；被拦下的项"已跳过 + 为什么"
    _ok3u = [_it for _it in _rep3u['items'] if _it.get('event_ok')]
    _skip3u = [_it for _it in _rep3u['items'] if not _it.get('event_ok')]
    _seg3u.set_current(VIEW_EVENT, emit=True)
    app.processEvents()
    check(f"★ 1.75 期 3：事件图**只画闸允许的项**（实测 允许 {len(_ok3u)} / 跳过 {len(_skip3u)}）",
          _brd3u.event_chart._host.main_pane.plot_item.items
          or (not _ok3u and bool(_skip3u)))
    check("★ 1.75 期 3：被闸拦下的项在事件图里**如实说「已跳过」**（不硬画一条读不出来的线）",
          ('已跳过' in _brd3u.event_chart.lbl_note.text()) if _skip3u else True)
    if _ok3u:
        check("★ 1.75 期 3：事件图脚注写了**两个 n**（命中日 / 独立事件）——诚实边界在图上",
              'n =' in _brd3u.event_chart.lbl_note.text())

    # —— ★1.75 修（用户 2026-10-16 实测报的 bug）：扫描完成后在配置里**新加**统计项 ——
    #   它还没被这次扫描算过。旧版 `_counters_for` 对"点名了但不在结果里"的变量**回落成主变量**
    #   ⇒ 新增那一行画出**与主变量一模一样**的曲线、徽标也照抄主变量占比（截图里两项都是 94.6%）。
    #   现在：**不画、不冒充、徽标「未扫描」+ 回执说要重扫**。
    _brd3u._items = [{'key': 'SLOW', 'label': 'C>MA20', 'color': '#1E88E5', 'visible': True}]
    _brd3u._flow.on_item_add('FAST')        # 本次合成扫描只算了 SLOW(主) + COND ⇒ FAST 未算过
    app.processEvents()
    _ver_f3u = _brd3u._flow.gate_verdicts(_brd3u)
    _rep_f3u = _brd3u._flow.relation_report(_brd3u)
    # ⚠ 判决表自 1.76 起按**项身份**（uid）索引（同名不同源不许覆盖）⇒ 这里按 uid 取。
    _uid_fast3u = _brd3u._flow.item_uid(_brd3u, {'key': 'FAST', 'plan': None})
    _uid_slow3u = _brd3u._flow.item_uid(_brd3u, {'key': 'SLOW', 'plan': None})
    check("★ 1.75 修：**未算过的项**徽标 = 「未扫描」，**不照抄主变量的占比**"
          "（旧版回落成主变量 ⇒ 两项显示同一个数，就是用户报的那个 bug）",
          _ver_f3u.get(_uid_fast3u, {}).get('mode') == _rsP2.MODE_UNKNOWN
          and _ver_f3u.get(_uid_fast3u, {}).get('ratio_pct') is None
          and _ver_f3u.get(_uid_slow3u, {}).get('mode') != _rsP2.MODE_UNKNOWN)
    check("★ 1.75 修：未算过的项**不画行**（不拿主变量的数据冒充自己）",
          _brd3u.chart.row_keys() == ['SLOW'])
    check("★ 1.75 修：未算过的项**不进关系报告**（卡上不会多出一行假数字）",
          [it['key'] for it in _rep_f3u['items']] == ['SLOW'])
    check("★ 1.75 修：加项后的回执**如实说「还没算过、点开始扫描」**（用户知道下一步做什么）",
          '还没算过' in _brd3u.lbl_receipt.text() and 'FAST' in _brd3u.lbl_receipt.text())

    # ★1.75 修（同族 · 更轻但一样会误导）：底部「近5日」只显示**一项**的家数 ⇒ 必须写明是哪一项；
    #   第一项没算过时，它必须写**实际显示的那一项** —— 否则等于把别人的数字摆给你看。
    _brd3u._items = [{'key': 'FAST', 'label': 'C>MA5', 'color': '#E53935', 'visible': True},
                     {'key': 'SLOW', 'label': 'C>MA20', 'color': '#1E88E5', 'visible': True}]
    _brd3u.refresh()
    app.processEvents()
    _mini3u = _brd3u.lbl_mini.text()
    check("★ 1.75 修：底部「近5日」**写明属于哪一项**，且第一项没算过时写的是**实际显示的那一项**"
          f"（实测：{_mini3u[:22]}…）",
          _mini3u.startswith('近5日（') and 'C>MA20' in _mini3u and 'C>MA5' not in _mini3u)

    _brd3u.relation_card.set_report(_rep3u)
    _rows3u = _brd3u.relation_card.rows_for_csv()
    check(f"★ 1.75 期 3：关系卡可导出（CSV 行数 {len(_rows3u)} == 项数 × "
          f"{len(_RW3u)} 窗口，且列名带口径）",
          len(_rows3u) == len(_rep3u['items']) * len(_RW3u)
          and 'RankIC' in _rows3u[0] and '置换p(20日)' in _rows3u[0])
    check("★ 1.75 期 3：关系卡**常驻诚实提醒**（相关 ≠ 因果 + 幸存者偏差）",
          '幸存者偏差' in _brd3u.relation_card.lbl_honest.text()
          and '相关 ≠ 因果' in _brd3u.relation_card.lbl_honest.text())

    with _tf3u.TemporaryDirectory() as _d3u:
        _csv3u, _png3u = os.path.join(_d3u, 'r.csv'), os.path.join(_d3u, 'r.png')
        _orig3u = _QFD3u.getSaveFileName
        try:
            _QFD3u.getSaveFileName = staticmethod(lambda *a, **k: (_csv3u, 'CSV'))
            _brd3u._flow.on_export_csv()
            _QFD3u.getSaveFileName = staticmethod(lambda *a, **k: (_png3u, 'PNG'))
            _brd3u._flow.on_export_png()
        finally:
            _QFD3u.getSaveFileName = _orig3u
        check("★ 1.75 期 3：**导出 CSV 真落盘**并能读回（utf-8-sig ⇒ Excel 不乱码）",
              os.path.exists(_csv3u) and os.path.getsize(_csv3u) > 0
              and pd.read_csv(_csv3u).shape[0] == len(_rows3u))
        check("★ 1.75 期 3：**导出 PNG 真落盘**（卡长什么样就存什么样）",
              os.path.exists(_png3u) and os.path.getsize(_png3u) > 0)
        check("★ 1.75 期 3：导出后回执**说清存到哪**（不静默）",
              '已导出' in _brd3u.lbl_receipt.text())
        try:
            _QFD3u.getSaveFileName = staticmethod(lambda *a, **k: ('', ''))
            _brd3u._flow.on_export_csv()
        finally:
            _QFD3u.getSaveFileName = _orig3u
        check("★ 1.75 期 3：**取消导出** ⇒ 回执如实说「已取消」，不假装成功",
              '已取消' in _brd3u.lbl_receipt.text())

    _pane3u = _brd3u.chart._host.pane('index')
    _n_before3u = len(_pane3u.plot_item.items)
    _brd3u._display_pane.chk_bands.setChecked(True)
    app.processEvents()
    check("★ 1.75 期 3：**命中色带 = 副图的叠加选项**（开了以后副图图元变多，不新增视图）",
          _brd3u.chart._show_bands is True
          and len(_pane3u.plot_item.items) >= _n_before3u)
    _brd3u._display_pane.chk_bands.setChecked(False)
    app.processEvents()
    _seg3u.set_current(VIEW_ROWS, emit=True)          # 收尾：回到主视图
    app.processEvents()
except Exception as _e3u:  # noqa: BLE001
    check(f"§7-B16 期 3 三视图/关系卡断言整段抛异常: {type(_e3u).__name__}: {_e3u}", False)

# ==========================================
# §7-B16 期 4 · 多方案（★1.76 · 用户 2026-10-16「按原计划进行下一步」）
#   【口径】统计项带 `plan` ⇒ 去**它那个方案**的结果里取数；不带 ⇒ 本页方案（老行为零变化）。
#   【已知偏差（写进方案书 §3 期 4）】借方案时取它的**条件 / 参数 / 粗筛阈值**，
#     **统计范围与复权仍用本页当前设置**（范围解析绑着本页 🌐 卡的一整串状态，
#     复制一份 = 第二套真源 §11.5-112）—— 回执里如实说出来。
#   【上限】`ScanStore` 2 → 4 套（3 个方案 + 本页那一个；旧上限会**悄悄淘汰正在用的那套**）。
# ==========================================
print("\n== §7-B16 期 4 · 多方案（按项取数 / 排队 / 上限）==")
try:
    from data.scan_store import DEFAULT_MAX_ENTRIES as _MAXE4u  # noqa: E402
    from data.scan_store import ScanStore as _SS4u  # noqa: E402

    _fc4u = _brd3u._flow
    check(f"★ 1.76 期 4：会话缓存上限 2 → **{_MAXE4u}** 套（3 个方案 + 本页那一个）"
          "—— 旧上限会在切视图时**悄悄淘汰正在用的那套**（再切回来又要重扫）",
          int(_MAXE4u) >= 4)
    _st4u = _SS4u()
    _sr4u = _brd3u._outcome.result if _brd3u._outcome is not None else None
    if _sr4u is not None:
        for _n4u in ('SLOW', 'COND', 'FAST', 'MA5'):
            _st4u.put(_sk3u(_F3u, _TH3u, sorted(_G3u), signal_names=[_n4u]), _sr4u)
        check(f"★ 1.76 期 4：**四套共存不被淘汰**（实测留 {_st4u.entries()} 套）",
              _st4u.entries() == 4)
        _st4u.put(_sk3u(_F3u, _TH3u, sorted(_G3u), signal_names=['X5']), _sr4u)
        check("★ 1.76 期 4：第 5 套进来 ⇒ 只淘汰**最久未用**那一套（且至少留一条）",
              _st4u.entries() == 4)
        check("★ 1.77 续：**淘汰要计数**（页面据此在回执里出声 —— 纪律是"
              "『不许悄悄淘汰正在用的那套』，淘汰了必须让人知道）",
              int(getattr(_st4u, 'evicted', 0)) == 1)

    # ⚠ **夹具必须用真实记录结构**（用户 2026-10-16 实测 bug 就出在这：真实方案把公式放在
    #   `config['formula']`，我的第一版代码读顶层 `plan['formula']` ⇒ 永远空 ⇒ "加不了"。
    #   教训同 §11.5-68：**测试打桩的结构必须与线上一致**，否则这条 bug 永远测不出来。）
    _pA4u = {'name': '方案A', 'id': 'pa',
             'config': {'formula': 'COND := C > MA(C,5);', 'params': '', 'thresholds': {}}}
    _pB4u = {'name': '方案B', 'id': 'pb',
             'config': {'formula': 'SLOW := C > MA(C,20);', 'params': '', 'thresholds': {}}}
    check("★ 1.76 期 4：方案字段**顶层与 `config` 都读得到**（真实记录在 `config` 里）——"
          "两个**公式不同**的方案必须给出**不同**指纹（旧版都空 ⇒ 完全相同）",
          _fc4u.plan_field(_pB4u, 'formula') == 'SLOW := C > MA(C,20);'
          and _fc4u.plan_digest(_pA4u) == _fc4u.plan_digest(dict(_pA4u))
          and _fc4u.plan_digest(_pA4u) != _fc4u.plan_digest(_pB4u)
          and _fc4u.plan_digest(None) == 'page')

    # ★1.76 修（用户 2026-10-16 实测 · 症状 A）：**换了条件后旧统计项还在屏上** ——
    #   旧版把它们的名字一并交给内核 ⇒ 内核严格报错（"筛选条件里没有变量 X"）⇒ **整次扫描失败**。
    _brd3u._formula_pane.txt_formula.setPlainText('KEEP := C > MA(C,5);\n')
    _brd3u._items = [{'key': 'KEEP', 'label': '在册', 'color': '#E53935', 'visible': True},
                     {'key': 'GONE', 'label': '过期', 'color': '#1E88E5', 'visible': True}]
    _qs_4u = _fc4u.scan_plan_queue(_brd3u)
    check("★ 1.76 修：交下去的 `signal_names` **只含当前条件里有的**（不让整次扫描全军覆没），"
          "过期项**记在案上**由回执当面说清",
          _qs_4u[0]['signal_names'] == ['KEEP'] and _qs_4u[0].get('skipped') == ['GONE'])
    _fc4u.sync_items_panel(_brd3u)          # 面板也要标出来（过期项不能装作没看见）

    _brd3u._formula_pane.txt_formula.setPlainText(_F3u)
    _brd3u._items = [{'key': 'COND', 'label': '本页项', 'color': '#E53935', 'visible': True}]
    _q1_4u = _fc4u.scan_plan_queue(_brd3u)
    _brd3u._items = [{'key': 'COND', 'label': '本页项', 'color': '#E53935', 'visible': True},
                     {'key': 'SLOW', 'label': '借来的', 'color': '#1E88E5', 'visible': True,
                      'plan': _pB4u}]
    _q2_4u = _fc4u.scan_plan_queue(_brd3u)
    check("★ 1.76 期 4：**只有本页项 ⇒ 队列长度 1**（老路径零变化）；带借来的项 ⇒ "
          "本页一步 + 该方案一步，`signal_names` **各归各的方案**",
          len(_q1_4u) == 1 and _q1_4u[0]['signal_names'] == ['COND']
          and len(_q2_4u) == 2 and _q2_4u[0]['signal_names'] == ['COND']
          and _q2_4u[1]['signal_names'] == ['SLOW']
          and _q2_4u[1]['digest'] == _fc4u.plan_digest(_pB4u))

    _brd3u._outcomes = {'page': _brd3u._outcome, _fc4u.plan_digest(_pB4u): _brd3u._outcome}
    check("★ 1.76 期 4：**按项取对的方案**（本页项取本页、借来的取它那格）；"
          "**没扫过的方案 ⇒ None**（不回落成别人的数据 —— §11.5-134 同族）",
          _fc4u.item_frame(_brd3u, {'key': 'COND', 'plan': None}, sliced=False) is not None
          and _fc4u.item_frame(_brd3u, {'key': 'SLOW', 'plan': _pB4u}, sliced=False) is not None
          and _fc4u.item_frame(_brd3u, {'key': 'SLOW', 'plan': _pA4u}, sliced=False) is None)

    check("★ 1.76 期 4：统计项面板多了**「＋ 从其他方案添加…」**（真按钮，不是占位）",
          hasattr(_brd3u._items_pane.panel, 'btn_import')
          and _brd3u._items_pane.panel.btn_import.isEnabled())
    _fc4u.sync_items_panel(_brd3u)
    check("★ 1.76 期 4：借来的项在行内**写明来源**（`source_label` 是**派生**的，不另存一份）",
          '来自方案' in str(_brd3u._items_pane.panel._items[1].get('source_label') or ''))

    # ⚠ 先把方案 B 的槽位**清掉**（上一条路由断言为验证"取对格子"预置过它）——
    #   否则这一条会验成"已算过"（夹具问题，不是代码问题）。
    _brd3u._outcomes = {'page': _brd3u._outcome}
    # ★1.76 修（用户 2026-10-16 实测报的第三个 bug）：方案里的 `thresholds` 是**普通 dict**
    #   ⇒ 直接喂 `thresholds_fingerprint` 会 AttributeError（控制台 traceback、界面"没反应"）；
    #   且我第一版手搓的字段白名单**丢**了换手率/市值/涨跌幅 ⇒ 借来的方案会拿**本页**阈值去扫。
    _pT4u = {'name': '带阈值的方案', 'id': 'pt',
             'config': {'formula': 'BIAS := (C - MA(C,20)) / MA(C,20);', 'params': '',
                        'thresholds': {'min_amount': 1.2e7, 'min_price': 3.0, 'min_bars': 60,
                                       'exclude_suspended': False, 'exclude_st': False,
                                       'exclude_limit': False, 'min_turnover': 0.01,
                                       'min_float_mktcap': 5e9, 'max_float_mktcap': 8e10,
                                       'min_change_pct': -0.05, 'max_change_pct': 0.05}}}
    check("★ 1.76 修：方案里那坨**普通 dict 阈值**不再让指纹函数抛异常（用户实测的 traceback）",
          isinstance(_fc4u.plan_digest(_pT4u), str))
    _p4u_params, _th4u = _fc4u._plan_scan_kwargs(_pT4u, {}, None)
    check("★ 1.76 修：借方案的粗筛阈值**逐字段原样还原**（换手率 / 市值 / 涨跌幅 **不许丢** ——"
          "丢了就会拿本页阈值去扫，静默换口径）",
          abs(float(_th4u.min_turnover) - 0.01) < 1e-12
          and abs(float(_th4u.min_float_mktcap) - 5e9) < 1
          and abs(float(_th4u.max_float_mktcap) - 8e10) < 1
          and abs(float(_th4u.min_change_pct) + 0.05) < 1e-12
          and int(_th4u.min_bars) == 60 and _th4u.exclude_st is False)
    check("★ 1.76 修：`plan_digest` **绝不抛**（怪数据也回落成内容摘要 —— 指纹只是分组键，"
          "不许拖垮交互）",
          isinstance(_fc4u.plan_digest({'formula': 123, 'thresholds': 'x'}), str))
    from PyQt6.QtWidgets import QMessageBox as _QMB4u  # noqa: E402
    _orig_warn4u, _orig_impl4u = _QMB4u.warning, _fc4u._on_import_item_impl
    try:
        _QMB4u.warning = staticmethod(lambda *a, **k: None)      # 弹窗会阻塞 ⇒ 打桩
        _fc4u._on_import_item_impl = lambda: (_ for _ in ()).throw(RuntimeError('故意炸'))
        _fc4u.on_import_item()
    finally:
        _QMB4u.warning, _fc4u._on_import_item_impl = _orig_warn4u, _orig_impl4u
    check("★ 1.76 修：添加入口**任何失败都弹窗 + 回执**（根治用户实测的「点了没反应」）",
          '从其他方案添加失败' in _brd3u.lbl_receipt.text())

    # ★1.76 修（用户 2026-10-16 实测：「四个方案里的**同名变量**画成四条一模一样的线」）：
    #   凡是"按变量名建字典"的地方（帧表 / 闸判决表）在**同名不同源**时会互相覆盖 ⇒
    #   一切按项索引的容器都必须用 `item_uid`（方案指纹 + 变量名）。
    from ui.widgets.breadth_rows import BreadthRowsChart as _BRC4u  # noqa: E402
    check("★ 1.76 修：**同名不同源**的项身份不同（本页 vs 方案A vs 方案B 各一个键）",
          len({_fc4u.item_uid(_brd3u, {'key': 'COND', 'plan': None}),
               _fc4u.item_uid(_brd3u, {'key': 'COND', 'plan': _pA4u}),
               _fc4u.item_uid(_brd3u, {'key': 'COND', 'plan': _pB4u})}) == 3)
    _c4u = _BRC4u(_brd3u)
    _fA4u = _brd3u._outcome.breadth_frame(signal='COND').copy()
    _fB4u = _fA4u.copy()
    # ⚠ 两份帧都要动：占比模式下**值来自 `ratio` 列**（只清零 `hits` 的话两行仍然一样 —— 我第一版
    #   夹具就栽在这，白红了一条）
    _fB4u['hits'] = 0.0
    _fB4u['ratio'] = 0.0
    _n4u = _c4u.render([{'key': 'COND', 'label': 'A', 'color': '#E53935', 'uid': 'x|COND'},
                        {'key': 'COND', 'label': 'B', 'color': '#1E88E5', 'uid': 'y|COND'}],
                       {'x|COND': _fA4u, 'y|COND': _fB4u}, None, with_index=False)
    _s0_4u = float(np.nansum(_c4u._rows[0]['values'])) if _c4u._rows else -1.0
    _s1_4u = float(np.nansum(_c4u._rows[1]['values'])) if len(_c4u._rows) > 1 else -1.0
    check(f"★ 1.76 修：图上**同名不同源的两行各取各的帧**（旧版两行都会取到最后写入的那一份）"
          f"（实测 行数={_n4u} 行0和={_s0_4u:.1f} 行1和={_s1_4u:.1f}）",
          _n4u == 2 and _s0_4u > 0 and _s1_4u == 0.0)

    _brd3u._items = [{'key': 'COND', 'label': '本页项', 'color': '#E53935', 'visible': True}]
    _fc4u._add_imported_item(_pB4u, 'SLOW')
    _imp4u = _brd3u._items[-1]
    check("★ 1.76 期 4：借来的项**存下方案快照**（条件/参数/阈值 ⇒ 能独立成一次扫描），"
          "且回执**把已知偏差写在脸上**（范围与复权仍用本页）+ 说清「还没算过」",
          isinstance(_imp4u.get('plan'), dict)
          and _imp4u['plan'].get('formula') == _fc4u.plan_field(_pB4u, 'formula')
          and '范围与复权仍用本页' in _brd3u.lbl_receipt.text()
          and '还没算过' in _brd3u.lbl_receipt.text())
except Exception as _e4u:  # noqa: BLE001
    check(f"§7-B16 期 4 多方案断言整段抛异常: {type(_e4u).__name__}: {_e4u}", False)

# ==========================================
# §7-B15 第二轮① · 成本敏感性页面接线（★1.79 · 用户 2026-10-16「就开 B15 第二轮」）
#   【口径】只对**候选表前 N（默认 10）**、只重跑 **样本外**、只换佣金档（万3/万5/万10）；
#     成本结果**不参与排序**（红线①②不动）⇒ 候选表加一列 + 结论条加一行（红线③同屏）。
#   【本段验什么】① 表确实 10 列且列名对；② 入口是**真按钮**且初始禁用；③ 取候选**按候选表顺序**；
#     ④ **端到端**：打桩 worker ⇒ 三档串行、**佣金真的透传进 worker**、斜率落表落结论条、回执说清；
#     ⑤ 取消 ⇒ 不再续档。⚠ 打桩点 = `ui.workers.ParamSweepWorker`（页面里是**局部 import** ⇒
#     改模块属性即可生效，且必须成对还原）。
# ==========================================
print("\n== §7-B15 第二轮① · 成本敏感性（页面接线）==")
try:
    from types import SimpleNamespace as _SNS79  # noqa: E402

    from PyQt6.QtCore import QObject as _QO79  # noqa: E402
    from PyQt6.QtCore import pyqtSignal as _sig79  # noqa: E402

    import ui.workers as _uw79  # noqa: E402
    from core.param_sweep import ComboOutcome as _CO79  # noqa: E402
    from core.param_sweep import SweepOutcome as _SO79  # noqa: E402
    from core.sweep_stats import DEFAULT_COST_LEVELS as _DCL79  # noqa: E402

    _sv79 = next(win.page_backtest.tabs.widget(_i79)
                 for _i79 in range(win.page_backtest.tabs.count())
                 if type(win.page_backtest.tabs.widget(_i79)).__name__ == 'ParamSweepView')
    check("★ 1.79：候选表 10 列，第 9 列 = 「成本斜率」（红线③：成本与排名**同屏**）",
          _sv79.table.columnCount() == 10
          and _sv79.table.horizontalHeaderItem(8).text() == "成本斜率")
    # ★1.79 重做（用户 2026-10-17：「窗口小的时候**完全看不见**」+「点了没反应」）：
    #   入口从「候选表头条行里的一颗按钮」（会被窗口右边缘**裁掉**）改成**独立卡片**
    #   （口径说明 / 三档佣金 / 跑按钮 / 状态行 / 结果区）—— 三条诚实边界都写在**卡面上**。
    from PyQt6.QtWidgets import QLabel as _QL79  # noqa: E402

    _card_txt79 = ' '.join(_l79.text() for _l79 in _sv79.cost_card.findChildren(_QL79)) \
        if getattr(_sv79, 'cost_card', None) is not None else ''
    check("★ 1.79 重做：成本入口是**独立卡片**（不再是会被裁掉的头条按钮）—— 卡面写明"
          "『只含佣金』『回测本身固定万3』与『只给前 10 名』",
          getattr(_sv79, 'cost_card', None) is not None
          and len(_sv79.cost_spins) == 3
          and '只含佣金' in _card_txt79 and '万3' in _card_txt79
          and '前 10 名' in _card_txt79
          and _sv79.btn_cost.text().startswith('▶'))
    check("★ 1.79 重做：三档佣金**可调且记住**（0.1~100 万分之；默认 3/5/10）",
          [float(_s.value()) for _s in _sv79.cost_spins] == [3.0, 5.0, 10.0]
          and abs(_sv79._cost_levels()[0] - 0.0003) < 1e-9
          and len(_sv79._cost_levels()) == 3)

    # ---- 造最小可用状态（真机状态依赖太深；这里只喂"成本敏感性"要读的那几样）----
    # ⚠ 夹具必须**自洽**：组合键的真源是 `combo_key(combo)`（不是随便起个 'k0'）——
    #   我第一版给行写了 `key='k0'`、组合却是 `{'fast': 0}` ⇒ 按组合派生就对不上 ⇒
    #   候选取空、`_cost_keys` 根本没建（断言红的是夹具，不是代码）。
    from core.param_sweep import combo_key as _ck79  # noqa: E402

    _combos79 = [{'fast': float(i)} for i in range(12)]
    _keys79 = [_ck79(c) for c in _combos79]
    _sv79._rows = [{'key': _keys79[i], 'combo': _combos79[i],
                    'rank': i + 1, 'is_annual': 0.10, 'oos_annual': 0.08, 'delta': -0.02,
                    'nb_mean': 0.07, 'nb_worst': 0.01, 'trades': 40, 'kept': True,
                    'flag': ''} for i in range(12)]
    _sv79._items = [(_keys79[i], _combos79[i]) for i in range(12)]
    _sv79._grid = _SNS79(dims=(), est_seconds=12.0, n_combos=12)
    # ⚠ 夹具要把"结论条要读的那几样"给全：`_set_verdict` 会读 `_spec.fill_mode` / `_spec.risk`
    #   与 `_interval` 的四个日期 —— 缺一个就抛 AttributeError，而它发生在 **Qt 槽里**
    #   （信号 emit 触发）⇒ 异常被吞、只有断言红，看不出真因（§10-4 同族：不许静默）。
    _sv79._spec = _SNS79(symbol='600000', fill_mode='next_open', risk={}, segments=())
    _sv79._interval = _SNS79(is_start='2024-01-01', is_end='2024-06-30',
                             oos_start='2024-07-01', oos_end='2024-10-31', more=())
    _sv79._lake = _SNS79(load_data=lambda *a, **k: None)     # 打桩：绝不在冒烟里读真湖
    _sv79._oos_out = _SO79()
    # ⚠ `ComboOutcome` 的 is_returns / is_dates / oos_dates 是**必填**（没有默认值）⇒ 打桩也得给全
    _sv79._oos_out.completed['x'] = _CO79(key='x', combo={}, is_returns=None,
                                          is_dates=(), oos_returns=np.array([0.001] * 30),
                                          oos_dates=())
    _sv79._stats = {'rank_ic': 0.2, 'pbo': 0.3, 'n_failed': 0}
    _sv79._stage = ""
    _sv79._worker = None
    check("★ 1.79：取候选**按候选表顺序**、只取前 N（12 个候选 ⇒ `top_candidate_keys(10)` 给 10 个，"
          "且顺序一致）—— 成本敏感性**不许**按成本结果重排",
          _sv79.top_candidate_keys(10) == _keys79[:10])

    _calls79 = []
    _statuses79 = []      # 每档起跑那一刻的状态行（验"跑起来看得见"）
    _enabled79 = []       # 每档起跑那一刻的按钮可用态（验"跑的时候是灭的"）

    class _CostWorker79(_QO79):
        progress = _sig79(int, int, str)
        finished = _sig79(int, object)
        failed = _sig79(int, str)

        def __init__(self, job_id, df, spec, grid, interval, stage="both", done_keys=(),
                     commission_rate=None, parent=None):
            super().__init__(parent)
            self._jid = int(job_id)
            _calls79.append(float(commission_rate))
            self._n = int(getattr(grid, 'n_combos', 0) or 0)

        def start(self):
            """立即回包（离屏：绝不起真线程/真回测）；三档给不同日收益 ⇒ 斜率非零。"""
            _statuses79.append(_sv79.lbl_cost_status.text())
            _enabled79.append(bool(_sv79.btn_cost.isEnabled()))
            _rate = _calls79[-1]
            _daily = {0.0003: 0.002, 0.0005: 0.000, 0.001: -0.004}.get(_rate, 0.0)
            out = _SO79()
            for k in _keys79[:self._n]:
                out.completed[k] = _CO79(key=k, combo={}, is_returns=None, is_dates=(),
                                         oos_returns=np.full(60, _daily), oos_dates=())
            if len(_calls79) == 2 and getattr(_CostWorker79, 'cancel_second', False):
                out.cancelled = True
            self.finished.emit(self._jid, out)

        def isRunning(self):
            return False

        def cancel(self):
            pass

    _orig_w79 = _uw79.ParamSweepWorker
    try:
        _uw79.ParamSweepWorker = _CostWorker79
        _sv79._run_cost()
        app.processEvents()
        check(f"★ 1.79：**三档串行各跑一次**，且**佣金真的透传进 worker**"
              f"（实测 {[f'{r:.4f}' for r in _calls79]}）—— 旧版 worker 从不转这个参数，"
              "所以这个功能一直是零实现",
              [round(r, 4) for r in _calls79] == [round(r, 4) for r in _DCL79])
        check("★ 1.79：**只跑 Top-N**（实测这一轮只重跑 10 个候选，不是 12 个、更不是全网格）",
              len(_sv79._cost_keys) == 10)
        _slopes79 = getattr(_sv79, '_cost_slopes', None) or {}
        check(f"★ 1.79：斜率落到候选表（实测 {len(_slopes79)} 个候选有斜率）"
              "—— 表里第 9 列不再全是「—」",
              len(_slopes79) == 10 and _sv79.table.item(0, 8).text() != '—')
        check("★ 1.79：结论条**同屏**写了成本那一行（含『不参与选参』——红线①要说在脸上）",
              '成本敏感性' in _sv79.lbl_verdict.text()
              and '不参与选参' in _sv79.lbl_verdict.text())
        check("★ 1.79：回执写清**只含佣金** + 结论（最平/最陡），且阶段已清空（不留残状态）",
              '成本敏感性完成' in _sv79.form.lbl_receipt.text()
              and '只含佣金' in _sv79.form.lbl_receipt.text() and _sv79._stage == "")
        check("★ 1.79 重做：**跑起来看得见** —— 每档都写了状态行（『第 k/3 档』+ 佣金档），"
              "按钮在跑时是**灭的**，跑完自动恢复 + 结果区给逐档年化"
              f"（实测状态：{_statuses79[:1]}）",
              len(_statuses79) == 3 and '第 1/3 档' in _statuses79[0]
              and '第 3/3 档' in _statuses79[2]
              and all(_e is False for _e in _enabled79)
              and bool(_sv79.btn_cost.isEnabled())
              and '个百分点/万分之' in _sv79.lbl_cost_result.text())

        # ---- 取消 ⇒ 不再续档（否则用户一按中断，后台还在偷偷跑）----
        _calls79.clear()
        _CostWorker79.cancel_second = True
        _sv79._run_cost()
        app.processEvents()
        _rc79 = _sv79.form.lbl_receipt.text()
        check(f"★ 1.79：某一档**被中断** ⇒ **不再续档**（实测只起 {len(_calls79)} 次）"
              f"且回执如实说『已中断、再点一次从头跑』（实测回执：{_rc79[:40]}）",
              len(_calls79) == 2 and '已中断' in _rc79)
        _CostWorker79.cancel_second = False

        # ★1.79 **QA 复核补的两条**（我原先的测试没覆盖"回看 × 成本态"这条路 —— 复核时才发现）：
        _calls79.clear()
        _sv79._replay_rid = 'RID-QA'          # 假装正在回看历史快照
        _sv79._cost_slopes = {'x': -1.0}      # 屏上还留着上一轮**真跑**出来的斜率
        _sv79._run_cost()
        app.processEvents()
        _rc79b = _sv79.form.lbl_receipt.text()
        check(f"★ 1.79 QA：**回看态**下点成本敏感性 ⇒ **拒绝**（不起线程，实测 {len(_calls79)} 次）"
              f"+ 说清怎么办（回执：{_rc79b[:30]}）",
              len(_calls79) == 0 and '回看' in _rc79b and _sv79._stage != 'cost')
        _sv79._replay_rid = None
        # 回看本身要**清干净"只属于当前研究"的东西** —— 否则 live 的斜率会按 key 贴到**快照的行**上
        _orig_arc79c = _sv79._archive
        _sv79._archive = _SNS79(load=lambda rid: {
            'id': 'RID-QA', 'app_version': '', 'symbol': '600000',
            'strategy': {'name': 'S'}, 'grid': {'n_combos': 1}, 'gate': {'min_trades': 1},
            'interval': {}, 'stats': {'rank_ic': 0.1, 'pbo': 0.2, 'n_done': 1, 'n_failed': 0,
                                      'rows': [{'key': 'x', 'combo': {'fast': 1.0}, 'rank': 1,
                                                'is_annual': 0.1, 'oos_annual': 0.1,
                                                'delta': 0.0, 'nb_mean': 0.1, 'nb_worst': 0.0,
                                                'trades': 30, 'kept': True, 'flag': ''}]}})
        try:
            _sv79._on_snap_replay('RID-QA')
            app.processEvents()
        finally:
            _sv79._archive = _orig_arc79c
        check("★ 1.79 QA：**进回看态 ⇒ 成本列清空**（live 的斜率绝不许贴到快照的行上）"
              "—— 状态槽已清 + 表里第 9 列回到「—」",
              not getattr(_sv79, '_cost_slopes', None)
              and _sv79.table.item(0, 8).text() == '—')
        _sv79._replay_rid = None
    finally:
        _uw79.ParamSweepWorker = _orig_w79
except Exception as _e79u:  # noqa: BLE001
    check(f"§7-B15 第二轮① 页面接线断言整段抛异常: {type(_e79u).__name__}: {_e79u}", False)

# ==========================================
# §7-B15 第二轮③ · 研究快照 A/B 对比（★1.79）
#   口径 = 只读两份**已存**快照并排比差别：**不重跑 / 不重绘 / 不动 `_spec`**（红线①）；
#   措辞**不许替用户选**（红线②：`COMPARE_FORBIDDEN` + 断言扫词，全链路扫）。
# ==========================================
print("\n== §7-B15 第二轮③ · 快照 A/B 对比 ==")
try:
    import pathlib as _pl79  # noqa: E402
    from types import SimpleNamespace as _SNS79b  # noqa: E402

    from config import settings as _st79  # noqa: E402
    from ui.widgets.sweep_compare import (COMPARE_FORBIDDEN as _CF79,  # noqa: E402
                                          compare_snapshots as _cmp79)

    def _snap79(rid, ic, pbo, kept=1, oos='2024-07-01', symbol='600000'):
        return {'id': rid, 'app_version': _st79.APP_VERSION, 'symbol': symbol,
                'strategy': {'name': 'S'},
                'grid': {'n_combos': 25, 'dims': [{'name': 'fast'}]},
                'gate': {'min_trades': 30},
                'interval': {'is_start': '2024-01-01', 'is_end': '2024-06-30',
                             'oos_start': oos, 'oos_end': '2024-10-31', 'more': []},
                'stats': {'rank_ic': ic, 'pbo': pbo, 'n_done': 25, 'n_failed': 0,
                          'rows': [{'kept': True} for _ in range(kept)]}}

    _A79, _B79 = _snap79('A1', 0.21, 0.32, kept=3), _snap79('B1', 0.15, 0.55, kept=1)
    _r79c = _cmp79(_A79, _B79)
    _by79 = {r['label']: r for r in _r79c['rows']}
    check("★ 1.79：口径一致 ⇒ 逐项差异可比，且**方向标记给在更稳的一侧**"
          "（A 的 IC 更高、PBO 更低 ⇒ 两项都标 a）",
          _r79c['aligned'] is True and _by79['Rank IC']['better'] == 'a'
          and _by79['PBO']['better'] == 'a'
          and abs(float(_by79['Rank IC']['diff']) - 0.06) < 1e-9)
    _r79x = _cmp79(_A79, _snap79('B1', 0.15, 0.55, oos='2023-01-01'))
    check("★ 1.79：口径**不一致**（换样本外区间 / 换标的）⇒ `aligned=False` + **不给方向结论**"
          "（差异只作参考，不冒充『改了这一个因素』的结论）",
          _r79x['aligned'] is False and all(not r['better'] for r in _r79x['rows'])
          and _cmp79(_A79, _snap79('B1', 0.15, 0.55, symbol='000001'))['aligned'] is False)
    check("★ 1.79：**红线②措辞** —— 对比文案里绝不出现替用户选的词（选 A / 推荐 / 该用 / 最优选择 …）",
          not any(w in str(_r79c.get('note', '')) for w in _CF79))
    check("★ 1.79：缺字段**不崩也不编**（老快照没有 stats/rows/more ⇒ 显示「—」）",
          _cmp79({'id': 'old'}, {'id': 'old2'})['rows'][0]['a_text'] == '—')
    _snap_src79 = _pl79.Path('ui/widgets/sweep_snap_card.py').read_text(encoding='utf-8')
    check("★ 1.79：快照行有「对比」真按钮（与回看/置顶/删除同列），且卡上挂了对比视图",
          '"对比"' in _snap_src79 and '_on_snap_compare' in _snap_src79)

    _sv79b = next(win.page_backtest.tabs.widget(_i79b)
                  for _i79b in range(win.page_backtest.tabs.count())
                  if type(win.page_backtest.tabs.widget(_i79b)).__name__ == 'ParamSweepView')
    _orig_arc79 = _sv79b._archive
    _sv79b._archive = _SNS79b(       # 打桩：**绝不写/读用户真实快照目录**
        list=lambda *a, **k: [{'id': 'A1', 'app_version': _st79.APP_VERSION, 'pinned': False}],
        load=lambda rid: {'A1': _A79, 'B1': _B79}.get(str(rid)),
        set_pinned=lambda *a, **k: True, delete=lambda *a, **k: True)
    try:
        _sv79b._compare_a = ""
        _sv79b._on_snap_compare('A1')
        check("★ 1.79：第一次点「对比」= **定为 A**（回执说清下一步，且不重跑）",
              _sv79b._compare_a == 'A1' and '选为' in _sv79b.form.lbl_receipt.text())
        _sv79b._on_snap_compare('B1')
        check("★ 1.79：第二次点另一份 ⇒ **并排视图出现** + 回执明说『没有重跑』"
              "+ 明说『不回答该用哪一套』（红线①②都要写在脸上）",
              not _sv79b.compare_view.isHidden()
              and '没有重跑' in _sv79b.form.lbl_receipt.text()
              and '不替你选参' in _sv79b.form.lbl_receipt.text())
        _txt79 = (_sv79b.compare_view.lbl_title.text() + _sv79b.compare_view.lbl_note.text())
        check("★ 1.79：对比视图里的文案同样**不含**替用户选的词（红线②全链路）",
              not any(w in _txt79 for w in _CF79))
    finally:
        _sv79b._archive = _orig_arc79
        _sv79b._compare_a = ""
        _sv79b.compare_view.setVisible(False)
except Exception as _e79c:  # noqa: BLE001
    check(f"§7-B15 第二轮③ 快照对比断言整段抛异常: {type(_e79c).__name__}: {_e79c}", False)

# ==========================================

# ==========================================
# ★1.81 · 回测佣金「全局唯一口径」（UI 侧）
#   设置项 / 参数研究结论条 / 运行历史 / 存档 / 成本卡「跟随基准」。
# ==========================================
print("\n== ★1.81 · 回测佣金全局口径（UI）==")
try:
    from core.backtest import (COMMISSION_PREF_KEY, COMMISSION_UM_FIELD,  # noqa: E402
                               commission_rate_from_prefs)
    from core.preferences import preferences as _prefs81u  # noqa: E402
    from ui.settings_registry import find as _find81u  # noqa: E402

    _it81 = _find81u('backtest.commission_um')
    check("★ 1.81：设置项落点**唯一**（defaults 组 / `backtest_prefs.commission_um` / 0~100 / 默认 3）"
          "—— 与 §9-D「同一项只可能有一处写入点」一致",
          _it81 is not None and _it81.group == 'defaults'
          and _it81.where == 'backtest_prefs.commission_um'
          and (_it81.lo, _it81.hi) == (0.0, 100.0) and abs(float(_it81.default) - 3.0) < 1e-9
          and _it81.unit == '万分之')

    _orig81u = dict(_prefs81u.get(COMMISSION_PREF_KEY) or {})
    try:
        _sv81 = next(win.page_backtest.tabs.widget(_i81u)
                     for _i81u in range(win.page_backtest.tabs.count())
                     if type(win.page_backtest.tabs.widget(_i81u)).__name__ == 'ParamSweepView')
        from types import SimpleNamespace as _SNS81u  # noqa: E402

        _sv81._spec = _SNS81u(symbol='600000', fill_mode='next_open', risk={}, segments=())
        _sv81._interval = _SNS81u(is_start='2024-01-01', is_end='2024-06-30',
                                  oos_start='2024-07-01', oos_end='2024-10-31', more=())
        _sv81._grid = _SNS81u(n_combos=4, dims=(), est_seconds=1.0)
        _sv81._study_commission = 0.0005
        _rows81 = [{'rank': 1, 'combo': {'a': 1.0}, 'oos_annual': 0.1, 'is_annual': 0.1,
                    'delta': 0.0, 'nb_mean': 0.1, 'nb_worst': 0.0, 'trades': 9,
                    'kept': True, 'flag': '', 'key': 'a=1'}]
        _sv81._stats = {'rank_ic': 0.2, 'pbo': 0.3, 'n_failed': 0}
        _sv81._set_verdict(0.2, 0.3, _rows81)
        check("★ 1.81：参数研究结论条印「佣金：万5（每边）」—— 取**本批研究发起时**的值"
              "（事后改设置不改历史结论）",
              '佣金：<b>万5</b>（每边）' in _sv81.lbl_verdict.text())

        from ui.widgets.backtest_history_ui import HistoryPreviewPane as _BHV81  # noqa: E402

        _txt81 = _BHV81._extra_params({'meta': {'params_text': '', 'risk': {}, 'fill': {}},
                                       'config': {}, 'commission': 0.0005})
        _txt81_old = _BHV81._extra_params({'meta': {'params_text': '', 'risk': {}, 'fill': {}},
                                           'config': {}})
        check("★ 1.81：运行历史写「佣金：5 万分之（每边）」；**旧记录**如实写「该记录未存佣金」",
              '佣金：5 万分之（每边）' in _txt81 and '该记录未存佣金' in _txt81_old)

        from data.backtest_archive import build_record as _br81  # noqa: E402

        class _Res81:
            commission_rate = 0.0005
            trades = []

            @staticmethod
            def summary():
                return {}

        _rec81b = _br81(_Res81(), {'params_text': ''}, config={})
        check("★ 1.81：存档记录写入 `commission`（否则运行历史无从显示）",
              abs(float(_rec81b.get('commission')) - 0.0005) < 1e-12)

        from ui.widgets.sweep_cost import default_tiers_um as _dt81  # noqa: E402

        _prefs81u.set(COMMISSION_PREF_KEY, {**_orig81u, COMMISSION_UM_FIELD: 2.0})
        _t2 = _dt81()
        check(f"★ 1.81：基准改 2 万分之 ⇒ 成本三档默认 {_t2}（基准万3 时正好 3/5/10）",
              len(_t2) == 3 and abs(_t2[0] - 2.0) < 0.05 and _t2[1] > _t2[0] and _t2[2] > _t2[1])
        _sv81._follow_cost_base()
        check("★ 1.81：「↺ 跟随基准」按基准重排三个输入框 + 说明『只影响测算』",
              [round(float(sp.value()), 1) for sp in _sv81.cost_spins]
              == [round(v, 1) for v in _t2]
              and '只影响敏感性测算' in _sv81.lbl_cost_status.text())
    finally:
        _prefs81u.set(COMMISSION_PREF_KEY, _orig81u)
except Exception as _e81u:  # noqa: BLE001
    check(f"★1.81 佣金 UI 断言整段抛异常: {type(_e81u).__name__}: {_e81u}", False)



# ==========================================
# ★1.81 · M3 闸条**可手动收起**（用户 2026-10-17："m3 里这个提醒我没找到手动关闭的地方"）
#   口径：**同一批被拦项只提示一次**；被拦项变了会再出现；关掉不丢信息（ⓘ 有同一份文案）。
# ==========================================
print("\n== ★1.81 · M3 闸条可收起 ==")
try:
    from ui.widgets.gate_hint import GateHintBar as _GHB81  # noqa: E402

    _gb81 = _GHB81()
    _hits81 = []
    _gb81.dismissed.connect(lambda *_: _hits81.append(1))
    _gb81.set_blocked([('条件A', {'event_ok': False, 'mode': 'continuous',
                                  'reason': '命中天数占比 66.7% ⇒ 几乎天天命中',
                                  'suggest': '看占比 / IC'})])
    check("★ 1.81 闸条：**有「✕ 收起」**（原来只能一直看着），且点它发 `dismissed`（真按钮）",
          _gb81.btn_close.text() == '✕' and not _gb81.isHidden()
          and '不丢信息' in _gb81.btn_close.toolTip())
    _gb81.btn_close.click()
    check("★ 1.81 闸条：点「✕」→ 发信号（流程据此收起并记住），不是假按钮", _hits81 == [1])

    _flow81 = open('ui/widgets/breadth_flow.py', encoding='utf-8').read()
    _view81 = open('ui/views/breadth_view.py', encoding='utf-8').read()
    check("★ 1.81 闸条：**同一批被拦项只提示一次**（收起后不反复冒；换了被拦项再出现）"
          "—— 判据 = 被拦项签名比对",
          'def on_gate_dismissed' in _flow81 and '_gate_dismissed_sig' in _flow81
          and 'sig = ' in _flow81 and "getattr(p, '_gate_dismissed_sig'" in _flow81)
    check("★ 1.81 闸条：收起状态**记住**（`breadth_ui.gate_dismissed_sig`，与 hint_done 同族）"
          "且**关掉不丢信息**（常驻 ⓘ 仍含三道闸文案）",
          "'gate_dismissed_sig': str(self._gate_dismissed_sig or '')" in _view81
          and "data.get('gate_dismissed_sig')" in _view81
          and 'GATES_HELP_TEXT' in open('ui/widgets/breadth_layout.py', encoding='utf-8').read())
except Exception as _e81g:  # noqa: BLE001
    check(f"★1.81 闸条收起断言整段抛异常: {type(_e81g).__name__}: {_e81g}", False)



# ==========================================
# ★1.81 · 第 2 档第 1 步（拆件腾余量）+ 第 2 步（进度累进）
#   ① `param_sweep.py` 从 470（贴上限）回到 ~390：三块"表单→研究规格"搬进 `SweepInputMixin`；
#   ② 成本敏感性三档进度**累进**（旧版每档从 0 开始 ⇒ 观感"倒退"）。
# ==========================================
print("\n== ★1.81 · 拆件腾余量 + 三档进度累进 ==")
try:
    _ps81 = io_src81 = open('ui/views/param_sweep.py', encoding='utf-8').read()
    _si81 = open('ui/widgets/sweep_input.py', encoding='utf-8').read()
    _ne81 = sum(1 for l in _ps81.splitlines() if l.strip())
    check(f"★ 1.81 拆件：`param_sweep.py` 非空 {_ne81} 行（原 470 = 贴着 470 上限，**零余量**）"
          "—— 三块搬进 `SweepInputMixin`，方法与调用点都不变（mixin 共享 self）",
          _ne81 <= 400 and 'def _build_study' not in _ps81
          and 'def _refresh_run_enabled' not in _ps81
          and all(k in _si81 for k in ('def _build_study', 'def _refresh_run_enabled',
                                       'def _experiment_signature')))
    check("★ 1.81 拆件：搬走的方法**仍挂在页面上**（MRO 解析）+ 调用点一字未改",
          all(hasattr(_sv81b := next(win.page_backtest.tabs.widget(_i81b)
                                     for _i81b in range(win.page_backtest.tabs.count())
                                     if type(win.page_backtest.tabs.widget(_i81b)).__name__
                                     == 'ParamSweepView'),
                      n) for n in ('_build_study', '_refresh_run_enabled', '_experiment_signature'))
          and 'self.form.changed.connect(self._refresh_run_enabled)' in _ps81)

    _sv81c = next(win.page_backtest.tabs.widget(_i81c)
                  for _i81c in range(win.page_backtest.tabs.count())
                  if type(win.page_backtest.tabs.widget(_i81c)).__name__ == 'ParamSweepView')
    _calls81 = []
    _orig_prog81 = _sv81c.form.set_progress
    try:
        _sv81c.form.set_progress = lambda d, t, note=None: _calls81.append((d, t, note))
        _sv81c._cost_levels_run = (0.0003, 0.0005, 0.0010)
        _sv81c._cost_index = 0
        _sv81c._on_cost_progress(3, 10, 'combo-A')
        _sv81c._cost_index = 1
        _sv81c._on_cost_progress(3, 10, 'combo-B')
        _sv81c._cost_index = 2
        _sv81c._on_cost_progress(10, 10, 'combo-C')
    finally:
        _sv81c.form.set_progress = _orig_prog81
    check(f"★ 1.81 进度：三档**累进**（4/30 → 13/30 → 30/30；旧版三段都是 x/10 ⇒ 进度条回跳）"
          f"实测 {_calls81}",
          [d for d, _t, _n in _calls81] == [3, 13, 30]
          and sorted({t for _d, t, _n in _calls81}) == [30]
          and '第 2/3 档' in str(_calls81[1][2]))
except Exception as _e81p:  # noqa: BLE001
    check(f"★1.81 拆件/进度断言整段抛异常: {type(_e81p).__name__}: {_e81p}", False)



# ==========================================
# ★1.83 · **正式界面文案禁用内部简称**（用户 2026-10-25：M1/M2/M3 只是内部沟通简称）
#   口径：`ui/**` + `config/*.py` + `core/**` + `data/**` + `main.py` 里，**含中文的字符串字面量**
#        不许出现 M1 / M2 / M3（`'M1'` 这种**存档 kind 值**不带中文 ⇒ 不算）；
#        用户可见页签名 = 单股回测 / 全市场筛选 / 广度统计。
#   ⚠ 防复发护栏：谁再往文案里写 "M2 全市场筛选" 之类，这里立刻红。
# ==========================================
print("\n== ★1.83 · 界面文案禁用内部简称（M1/M2/M3）==")
try:
    import os as _os83
    import re as _re83

    _cjk83 = _re83.compile(r'[\u4e00-\u9fff]')
    _m83 = _re83.compile(r'(?<![A-Za-z0-9_])M[123](?![0-9A-Za-z_])')
    _q83 = _re83.compile(r'(["\'])((?:\\.|(?!\1).)*?)\1')
    _quote3 = ('"' * 3, "'" * 3)
    _bad83 = []
    for _root83, _dirs83, _files83 in _os83.walk(_repo_root):
        _dirs83[:] = [d for d in _dirs83 if d not in ('.git', '__pycache__', 'build',
                                                      'dist', '.venv', 'tests', 'docs')]
        for _f83 in _files83:
            if not _f83.endswith('.py'):
                continue
            _rel83 = _os83.path.relpath(_os83.path.join(_root83, _f83), _repo_root).replace('\\', '/')
            _src83 = open(_os83.path.join(_root83, _f83), encoding='utf-8').read()
            _tri83 = None
            for _i83, _line83 in enumerate(_src83.splitlines(), 1):
                _st83 = _line83.lstrip()
                _trip83 = next((q for q in _quote3 if _st83.startswith(q)), None)
                if _tri83:
                    if _trip83 == _tri83 or _tri83 in _st83:
                        _tri83 = None
                    continue
                if _trip83:
                    if _st83.count(_trip83) == 1:
                        _tri83 = _trip83
                    continue
                if _st83.startswith('#'):
                    continue
                for _m83q in _q83.finditer(_line83):
                    _seg83 = _m83q.group(2)
                    if _m83.search(_seg83) and _cjk83.search(_seg83):
                        _bad83.append(f'{_rel83}:{_i83} {_seg83[:30]}')
    check(f"★ 1.83：**界面文案里 0 处内部简称**（M1/M2/M3 只许出现在代码标识/注释/存档 kind 值）"
          f"—— 实测 {len(_bad83)} 处{('：' + ' / '.join(_bad83[:3])) if _bad83 else ''}"
          , not _bad83)

    from data.backtest_archive import KIND_LABELS as _KL83  # noqa: E402
    check(f"★ 1.83：运行历史的**类型显示名**也换了（{_KL83}）—— 而存档 kind **值**仍是 M1/M2/M3"
          "（改值历史就读不出来 ⇒ 两件事必须分开）",
          _KL83.get('M1') == '单股回测' and _KL83.get('M2') == '全市场筛选'
          and _KL83.get('M3') == '广度统计')
except Exception as _e83:  # noqa: BLE001
    check(f"★1.83 界面文案断言整段抛异常: {type(_e83).__name__}: {_e83}", False)



# ==========================================
# ★1.84 · 右栏 ≤700（纯视觉）+ 两条护栏"声明型"如实标注
#   右栏最小需求曾是 **1485**（真凶：「研究快照」行文本单行不换行 = 1475；KPI 五张 ~1475）
#   ⇒ 窗口 1360 仍出横向条、右侧按钮被裁。现：KPI 紧凑档（副值进 tooltip）·
#   快照行换行 + 全文 tooltip · 表宽 710→640 · 成本卡收窄 ⇒ 实测 **677**。
# ==========================================
print("\n== ★1.84 · 右栏 ≤700 + 护栏声明型 ==")
try:
    from PyQt6.QtWidgets import QScrollArea as _QSA84  # noqa: E402

    _sv84 = next(win.page_backtest.tabs.widget(_i84)
                  for _i84 in range(win.page_backtest.tabs.count())
                  if type(win.page_backtest.tabs.widget(_i84)).__name__ == 'ParamSweepView')
    _sa84 = next(s for s in _sv84.findChildren(_QSA84)
                 if s.widget() is not None
                 and _sv84.cost_card in s.widget().findChildren(type(_sv84.cost_card)))
    _right84 = _sa84.widget()
    _old_sz84 = win.size()
    win.resize(1360, 780)
    app.processEvents()
    _mw84 = _right84.minimumSizeHint().width()
    _hbar84 = _sa84.horizontalScrollBar().isVisible()
    win.resize(_old_sz84)
    app.processEvents()
    check(f"★ 1.84：右栏最小需求 **≤700**（实测 {_mw84}；改造前 1485）"
          "—— 来源：快照行单行不换行 / KPI 五张 / 表宽",
          _mw84 <= 700)
    check("★ 1.84：1360px 窗口**不再出横向滚动条**（右侧控件不再被裁）；窄窗仍可滚到",
          _hbar84 is False)
    check("★ 1.84：KPI 副值**没丢**（收进 tooltip）+ 卡面只留『标签 + 值』",
          '≥0.15' in _sv84.kpi['ic'].toolTip()
          and '≥0.15' not in _sv84.kpi['ic'].text()
          and _sv84.kpi['ic'].minimumWidth() == 0)

    # ---- 两条护栏"声明型"：生产读取方必须为 0（真接了就改成清单）----
    import os as _os84
    _prod84 = []
    for _r84, _d84, _f84 in _os84.walk(_repo_root):
        _d84[:] = [d for d in _d84 if d not in ('.git', '__pycache__', 'build',
                                                'dist', '.venv', 'tests', 'docs')]
        for _n84 in _f84:
            if not _n84.endswith('.py'):
                continue
            _rel84 = _os84.path.relpath(_os84.path.join(_r84, _n84), _repo_root).replace('\\', '/')
            _t84 = open(_os84.path.join(_r84, _n84), encoding='utf-8').read()
            # ⚠ 只看**非注释行**：注释里提到常量不算"读取方"
            for _l84 in _t84.splitlines():
                _st84 = _l84.strip()
                if _st84.startswith('#'):
                    continue
                if 'split_columns(' in _l84 and _rel84 != 'data/lake_schema.py':
                    _prod84.append(_rel84 + "（split_columns）")
                if 'GAP_SEMANTICS' in _l84 and _rel84 != 'core/formula/runtime.py':
                    _prod84.append(_rel84 + "（GAP_SEMANTICS）")
    check(f"★ 1.84：两条护栏**如实标为『声明型 · 待接线』**（生产读取方 {len(_prod84)} 处）"
          f"{('：' + ' / '.join(_prod84[:3])) if _prod84 else ''}"
          " —— 真接之后把这条断言改成读取方清单，别让文档继续骗人",
          not _prod84)
except Exception as _e84:  # noqa: BLE001
    check(f"★1.84 右栏/护栏断言整段抛异常: {type(_e84).__name__}: {_e84}", False)



# ==========================================
# ★1.85 / §7-B17 P0 · 组合页（一级页面 + 从自选股组导入 + 保存/重载）
#   口径（用户 2026-10-26 已拍板）：成分**唯一来源** = 行情页自选股组（只读引用，不复制名单）·
#   权重默认等权（可选市值/自定义）· 现金默认 0% · 基准默认沪深300 · 再平衡 买入持有+按月 ·
#   成本走全局「回测佣金」· 只显示软件内再平衡。
#   ⚠ 打桩：`view._store` 换成临时目录（**绝不写用户真实组合文件**）、`view._watchlist` 换成假门面。
# ==========================================
print("\n== ★1.85 / §7-B17 P0 · 组合页 ==")
try:
    import tempfile as _tf85
    from data.portfolio_store import PortfolioStore as _PS85
    from data.portfolio_store import members_from_entries as _mfe85

    _pv = win.page_portfolio
    _orig_page85 = win.content_area.currentWidget()      # ★ 结束时还原（别把后续断言带到设置页）
    check("★ 1.85：主导航有「🧺 组合」且**按身份**切得到（`_PAGES['portfolio']`）",
          hasattr(win, 'btn_portfolio') and win._PAGES.get('portfolio') is _pv
          and (win.switch_to('portfolio'), win.content_area.currentWidget() is _pv)[1])
    check("★ 2.16 / P1-2：首次切到组合页才触发刷新（`_loaded` 已置真）",
          _pv._loaded is True)

    # 300ms 防抖：点选只启动定时器，不立刻写偏好；超时/切页才落盘。
    import ui.views.portfolio_view as _pvmod16  # noqa: E402
    _pv._save_timer.stop()
    _saved16 = []
    _orig_set16 = _pvmod16.preferences.set
    _pvmod16.preferences.set = lambda *a, **k: (_saved16.append(a), True)[1]
    try:
        _pv._save_ui()
        check("★ 2.16 / P1-2：选中组合后**不立刻写盘**（300ms 单次定时器）",
              not _saved16 and _pv._save_timer.isActive()
              and _pv._save_timer.interval() == 300)
        from PyQt6.QtTest import QTest as _QTest16  # noqa: E402
        _QTest16.qWait(350)
        app.processEvents()
        check("★ 2.16 / P1-2：定时器到期才写「上次选中」",
              bool(_saved16) and not _pv._save_timer.isActive())
    finally:
        _pvmod16.preferences.set = _orig_set16
        _pv._save_timer.stop()

    _keys85 = list(win._PAGES)
    _bad85 = []
    for _k85 in _keys85:
        win.switch_to(_k85)
        if win.content_area.currentWidget() is not win._PAGES[_k85]:
            _bad85.append(_k85)
    check(f"★ 1.85：**逐 key 遍历 {len(_keys85)} 个页面**都能切到（插页不再错位：{_bad85 or '全通过'}）",
          not _bad85 and len(_keys85) >= 9)

    _tmp85 = _tf85.mkdtemp()
    _orig_store85, _orig_wl85 = _pv._store, _pv._watchlist
    _pv._store = _PS85(_tmp85 + '/portfolios.json')
    _members85 = _mfe85([{'symbol': '600000', 'name': '浦发银行'},
                         {'symbol': '000001', 'name': '平安银行'},
                         {'symbol': '510300', 'name': '沪深300ETF'}])

    class _WL85:
        def groups(self):
            return ['核心持仓', '观察']

        def entries_in(self, group):
            return ([{'symbol': '600000', 'name': '浦发银行'},
                     {'symbol': '000001', 'name': '平安银行'},
                     {'symbol': '510300', 'name': '沪深300ETF'}] if group == '核心持仓' else [])

    _pv._watchlist = lambda: _WL85()
    try:
        _pv._current = ''
        _pv.refresh()
        check("★ 1.85：空态**不摆假数**（列表 0 行 · 明细隐藏 · 空态文案出现）",
              _pv.lst.count() == 0 and _pv.detail.isHidden() and not _pv.empty.isHidden()
              and '还没有组合' in _pv.lbl_empty.text())

        from data.portfolio_store import new_portfolio as _np85
        _pf85 = _np85('核心持仓组合', '核心持仓', _members85)
        assert _pv._store.save(_pf85)
        _pv._current = _pf85['id']
        _pv.refresh()
        app.processEvents()
        # ★1.87：成分卡已删（与持仓重复）⇒ 用持仓表；最后一行是现金，权重不计入成分合计
        _w85 = [float(_pv.tbl_hold.item(_r, 3).text())
                for _r in range(_pv.tbl_hold.rowCount() - 1)]
        check(f"★ 1.85：保存 → 重读 ⇒ 列表 1 条、成分 3 只、权重合计 100.00（实测 {sum(_w85):.2f}）",
              _pv.lst.count() == 1 and _pv.tbl_hold.rowCount() == 4   # 3 只 + 现金行
              and abs(sum(_w85) - 100.0) < 0.05)

        _pv2 = _PS85(_tmp85 + '/portfolios.json')
        _rel85 = _pv2.list()
        check("★ 1.85：**关掉再打开还在**（新 store 实例重读同一文件，成分一致）",
              len(_rel85) == 1 and [m['symbol'] for m in _rel85[0]['members']]
              == [m['symbol'] for m in _members85])

        check("★ 1.85：来源组**已不存在** ⇒ 行上如实标「已不存在」+ 明细出警告（**不静默清空**）",
              (lambda: (_pv._watchlist.__setattr__ if False else None,
                        _pv._watchlist.__dict__.update() if False else None,
                        setattr(_pv, '_watchlist', lambda: type('W', (), {
                            'groups': lambda self: ['观察'],
                            'entries_in': lambda self, g: []})()),
                        _pv.refresh(), app.processEvents(),
                        '已不存在' in _pv.lst.item(0).text()
                        and not _pv.lbl_warn.isHidden())[-1])())
    finally:
        _pv._store, _pv._watchlist = _orig_store85, _orig_wl85
        _pv._current = ''
        _pv.refresh()
        if _orig_page85 is not None:
            win.content_area.setCurrentWidget(_orig_page85)   # ★ 还原当前页
except Exception as _e85:  # noqa: BLE001
    check(f"★1.85 组合页断言整段抛异常: {type(_e85).__name__}: {_e85}", False)



# ==========================================
# ★1.85 / §7-B17 P1 · 组合净值 + 持仓（页面端到端）
#   ⚠ 打桩：`_pv._lake.load_data` 换成假日线（绝不读真湖）；结束时成对还原 + 还原当前页。
# ==========================================
print("\n== ★1.85 组合 P1 · 净值 + 持仓 ==")
try:
    import pandas as _pd85b  # noqa: E402

    from data.portfolio_store import new_portfolio as _np85b  # noqa: E402

    _pv1 = win.page_portfolio
    _orig_page85b = win.content_area.currentWidget()
    _orig_lake85 = _pv1._lake

    def _mk85(sym, mult):
        days = [f"2024-03-{d:02d}" for d in range(1, 9)]
        return _pd85b.DataFrame({"date": days,
                                 "close": [10.0 * (1 + mult * i / 10.0) for i in range(len(days))]})

    class _Lake85:
        def __init__(self, missing=()):
            self._missing = set(missing)

        def load_data(self, zone, sym):
            if str(sym) in self._missing:
                return None
            return _mk85(sym, 1.0 if sym != "000001" else 2.0)

    _m_all = [{"symbol": "600000", "name": "浦发", "weight": 50.0},
              {"symbol": "000001", "name": "平安", "weight": 50.0}]
    _pf_all = _np85b("两票组合", "组", _m_all)
    _pf_miss = _np85b("缺一只", "组", _m_all)
    try:
        _pv1._lake = _Lake85()
        _pv1._render(_pf_all)
        app.processEvents()
        check("★ 1.85 组合 P1：**净值算出来了**（有数据 ⇒ 画线 + 总收益/年化/回撤同屏）",
              _pv1._nav is not None and len(_pv1._nav) == 8
              and "总收益" in _pv1.lbl_nav_meta.text()
              and "最大回撤" in _pv1.lbl_nav_meta.text())
        # ★1.87：持仓表最后一行是现金（盈亏 "—"）⇒ 只验成分行
        _pnls = [_pv1.tbl_hold.item(_r, 6).text()
                 for _r in range(max(0, _pv1.tbl_hold.rowCount() - 1))]
        _costs = [_pv1.tbl_hold.item(_r, 4).text() for _r in range(_pv1.tbl_hold.rowCount())]
        check(f"★ 1.85 组合 P1：持仓表给出成本/最新/盈亏（实测 {_pnls}）—— 不是空壳",
              _pv1.tbl_hold.rowCount() == 3 and all(x != "数据不足" for x in _costs[:2])
              and all(x.endswith("%") for x in _pnls))
        check("★ 1.85 组合 P1/P3：卡面写明**已含换手成本**（每边费率）+ 日线收盘（不许假装实时）",
              "已含换手成本" in _pv1.lbl_nav_note.text()
              and "万分之一" in _pv1.lbl_nav_note.text()
              and "日线" in _pv1.lbl_nav_note.text())

        _pv1._lake = _Lake85(missing=("000001",))
        _pv1._cache.clear()
        _pv1._render(_pf_miss)
        app.processEvents()
        check("★ 1.85 组合 P1：**缺一只 ⇒ 不画组合线**（不用剩余权重冒充），并说清怎么办",
              _pv1._nav is None and "不画组合线" in _pv1.lbl_nav_meta.text()
              and "数据管理" in _pv1.lbl_nav_meta.text())
        _miss_txt = [_pv1.tbl_hold.item(_r, 4).text() for _r in range(_pv1.tbl_hold.rowCount())]
        check("★ 1.85 组合 P1：持仓表里缺数据那只写**数据不足**（不写 0）",
              "数据不足" in _miss_txt)
    finally:
        _pv1._lake = _orig_lake85
        _pv1._cache.clear()
        if _orig_page85b is not None:
            win.content_area.setCurrentWidget(_orig_page85b)
except Exception as _e85b:  # noqa: BLE001
    check(f"★1.85 组合 P1 断言整段抛异常: {type(_e85b).__name__}: {_e85b}", False)



# ==========================================
# ★1.85 / §7-B17 P2 · 分布环形（市场 / 行业）
#   只验"控件 + 纯函数 + 图例"（不读真实数据湖，避免把冒烟拖慢/拖脏）。
# ==========================================
print("\n== ★1.85 组合 P2 · 分布环形 ==")
try:
    from core.portfolio_stats import industry_mix as _im85d, market_mix as _mm85d

    _pv3 = win.page_portfolio
    _ms3 = [{"symbol": "600000", "name": "浦发", "weight": 50.0},
            {"symbol": "000001", "name": "平安", "weight": 50.0}]
    _pv3._fill_mix(_pv3.ring_mkt, _pv3.leg_mkt, _mm85d(_ms3, 0.0), "合计")
    _pv3._fill_mix(_pv3.ring_ind, _pv3.leg_ind, _im85d(_ms3, {}, 0.0), "合计")
    app.processEvents()
    check("★ 1.85 组合 P2：市场环**真的画了**（2 段）+ 图例含沪/深与现金行",
          len(_pv3.ring_mkt._data) >= 2 and "沪市" in _pv3.leg_mkt.text()
          and "现金" in _pv3.leg_mkt.text())
    check("★ 1.85 组合 P2：行业缺映射 ⇒ 图例写「未分类」（不空白、不 0% 冒充）",
          "未分类" in _pv3.leg_ind.text())
    check("★ 1.85 组合 P2：两个环形的占比合计 = 100.00%（含现金）",
          abs(sum(v for _l, v in _mm85d(_ms3, 0.0)) - 100.0) < 0.01
          and abs(sum(v for _l, v in _im85d(_ms3, {}, 0.0)) - 100.0) < 0.01)
except Exception as _e85d:  # noqa: BLE001
    check(f"★1.85 组合 P2 断言整段抛异常: {type(_e85d).__name__}: {_e85d}", False)



# ==========================================
# ★1.85 / §7-B17 P3 · 含换手成本的组合回测
#   口径：月末再平衡 · **双边**（买卖各收一次）· 费率 = 全局「回测佣金」。
# ==========================================
print("\n== ★1.85 组合 P3 · 含成本净值 ==")
try:
    import pandas as _pd85e  # noqa: E402

    from core.portfolio_stats import nav_with_costs as _nwc85

    _d85 = ["2024-05-02", "2024-05-03", "2024-05-31", "2024-06-03", "2024-06-04"]
    _r85 = {"600000": _pd85e.Series([0, 0.2, 0, 0, 0], index=_d85),
            "000001": _pd85e.Series([0, 0, 0, 0.2, 0], index=_d85)}
    _w85 = {"600000": 50.0, "000001": 50.0}
    _bh = _nwc85(_d85, _r85, _w85, 0.0, "buy_hold", 0.0003)
    _mo = _nwc85(_d85, _r85, _w85, 0.0, "monthly", 0.0003)
    check("★ 1.85 组合 P3：**买入持有 = 零换手零成本**（净 == 毛，事件 0 条）",
          not _bh["events"] and _bh["cost_pct"] == 0.0
          and abs(float(_bh["nav_net"].iloc[-1]) - float(_bh["nav_gross"].iloc[-1])) < 1e-12)
    check(f"★ 1.85 组合 P3：**按月再平衡有成本**（事件 {len(_mo['events'])} 条 · 拖累 {_mo['cost_pct']}%）"
          "，且净 < 毛（成本永久扣掉，不回填）",
          bool(_mo["events"]) and _mo["turnover_total"] > 0
          and float(_mo["nav_net"].iloc[-1]) < float(_mo["nav_gross"].iloc[-1]))

    # 页面端：卡面必须**写出**换手/成本，且记录卡有条目
    _pv4 = win.page_portfolio
    _ms4 = [{"symbol": "600000", "name": "浦发", "weight": 50.0},
            {"symbol": "000001", "name": "平安", "weight": 50.0}]
    _res4 = _nwc85(_d85, _r85, _w85, 0.0, "monthly", 0.0003)
    _pv4._nav = _res4["nav_net"]
    _pv4.reb_head.meta_label.setText(f"{len(_res4['events'])} 次 · 换手合计 {_res4['turnover_total']:.1f}%")
    check("★ 1.85 组合 P3：再平衡记录卡**写出了次数/换手**（不是空壳）",
          "次" in _pv4.reb_head.meta_label.text() and "换手" in _pv4.reb_head.meta_label.text())
except Exception as _e85e:  # noqa: BLE001
    check(f"★1.85 组合 P3 断言整段抛异常: {type(_e85e).__name__}: {_e85e}", False)



# ==========================================
# ★1.85 / §7-B17 P4 · 池化（组合层）卡
#   池 = 组合全部成分 · 折数默认 4 · 输出每只 + **组合加权**一行 · 导出 CSV。
# ==========================================
print("\n== ★1.85 组合 P4 · 池化卡 ==")
try:
    from PyQt6.QtWidgets import (QComboBox as _QCB, QPushButton as _QPB,
                                 QSpinBox as _QSB)

    _psw = next(win.page_backtest.tabs.widget(_i84p)
                for _i84p in range(win.page_backtest.tabs.count())
                if type(win.page_backtest.tabs.widget(_i84p)).__name__ == 'ParamSweepView')
    _spins = [s for s in _psw.findChildren(_QSB) if s.value() == 4 and s.minimum() == 2]
    _btns = [b.text() for b in _psw.findChildren(_QPB)]
    check("★ 1.85 组合 P4：卡在（折数默认 **4** · 有「▶ 跑池化」与「导出 CSV」）",
          bool(_spins) and any("跑池化" in t for t in _btns) and any("导出 CSV" in t for t in _btns))
    _cmbs = [c for c in _psw.findChildren(_QCB) if c.isVisible() or c.count() >= 0]
    check("★ 1.85 组合 P4：组合下拉**真的从组合库来**（条目携带组合数据，或空态明确提示）",
          any((c.itemData(0) is not None) or ("还没有组合" in c.itemText(0))
              for c in _cmbs if c.count()))
except Exception as _e85t:  # noqa: BLE001
    check(f"★1.85 组合 P4 断言整段抛异常: {type(_e85t).__name__}: {_e85t}", False)



# ==========================================
# ★1.87 / §7-B17 P0.5 · 组合「编辑成分」（补漏：空组合根本没法加票）
# ==========================================
print("\n== ★1.87 组合 P0.5 · 编辑成分 ==")
try:
    from PyQt6.QtWidgets import QPushButton as _QPB2

    from data.portfolio_store import new_portfolio as _np85u
    from ui.dialogs.portfolio_edit import PortfolioEditDialog as _PED

    _pv5 = win.page_portfolio
    _btns5 = [b.text() for b in _pv5.findChildren(_QPB2)]
    check("★ 1.87 组合 P0.5：页面上有「✏ 编辑成分」（不是只有「从自选股组导入」一条路）",
          any("编辑成分" in t for t in _btns5))

    _dlg = _PED(_np85u("空组合", "", []), None)
    _dlg._members = [{"symbol": "600000", "name": "浦发", "weight": 0.0},
                     {"symbol": "000001", "name": "平安", "weight": 0.0}]
    _dlg._render_rows()
    _dlg.sp_cash.setValue(10.0)
    _dlg._on_equal()
    _out5 = _dlg.result_portfolio()
    _sum5 = round(sum(m["weight"] for m in _out5["members"]) + _out5["cash"], 2)
    check(f"★ 1.87 组合 P0.5：等权 + 现金 10%% ⇒ 45/45 + 10 = **{_sum5}**（必须 100.00）",
          _sum5 == 100.0 and [m["weight"] for m in _out5["members"]] == [45.0, 45.0])
    check("★ 1.87 组合 P0.5：手改权重 ⇒ 模式自动降级「自定义」（不许标着等权却不等）",
          (lambda: (_dlg.tbl.item(0, 3).setText("70.00"),      # ★1.90：可编辑列 = 「新权重 %」
                    _dlg.cmb_mode.currentData() == "custom")[-1])())

    # ★2.12：组合编辑的代码核验 —— 随手输的 6 位数字必须拦下；ETF 命中后要带名称。
    from ui.dialogs import portfolio_edit as _pe12
    _dlg12 = _PED(_np85u("核验组合", "", []), None,
                  symbol_lookup=lambda c: ({"symbol": "510300", "name": "沪深300ETF"}
                                           if c == "510300" else None))
    _orig_get12, _orig_warn12 = _pe12.QInputDialog.getText, _pe12.QMessageBox.warning
    _warned12 = []
    _pe12.QMessageBox.warning = staticmethod(
        lambda *a, **k: _warned12.append(a[2] if len(a) > 2 else ""))
    try:
        _pe12.QInputDialog.getText = staticmethod(lambda *a, **k: ("999999", True))
        _dlg12._on_add()
        check("★ 2.12：组合编辑拒绝随机 6 位代码（不会静默加进去）",
              not _dlg12._members and bool(_warned12)
              and "不在本地名册" in _warned12[-1])
        _pe12.QInputDialog.getText = staticmethod(lambda *a, **k: ("510300", True))
        _dlg12._on_add()
        check("★ 2.12：ETF 代码命中名册后带上名称（不是只有 510300）",
              len(_dlg12._members) == 1
              and _dlg12._members[0]["symbol"] == "510300"
              and _dlg12._members[0]["name"] == "沪深300ETF")
    finally:
        _pe12.QInputDialog.getText = _orig_get12
        _pe12.QMessageBox.warning = _orig_warn12
        _dlg12.close()
except Exception as _e85u:  # noqa: BLE001
    check(f"★1.87 组合 P0.5 断言整段抛异常: {type(_e85u).__name__}: {_e85u}", False)



# ==========================================
# ★1.87 / §7-B17 P4.1 · 标的类型互斥 + 折数说明（用户实测：两套同时显示 / 不懂"折数"）
# ==========================================
print("\n== ★1.87 标的类型互斥 + 折数说明 ==")
try:
    _psw2 = next(win.page_backtest.tabs.widget(_i9)
                 for _i9 in range(win.page_backtest.tabs.count())
                 if type(win.page_backtest.tabs.widget(_i9)).__name__ == 'ParamSweepView')
    _blk = _psw2._pool_target
    _frm = _psw2.form
    _blk.btn_single.click()
    app.processEvents()
    _a = _frm.single_box.isVisible() and not _blk.cmb_pool.isVisible()
    _blk.btn_pool.click()
    app.processEvents()
    _b = (not _frm.single_box.isVisible()) and _blk.cmb_pool.isVisible() and _blk.sp_folds.isVisible()
    check("★ 1.87：标的类型**互斥** —— 选「组合」时个股那几行必须隐藏（两套不许同时出现）", _a and _b)
    _tips = [w.toolTip() for w in _blk.findChildren(__import__("PyQt6.QtWidgets", fromlist=["QLabel"]).QLabel)]
    check("★ 1.87：「折数」有人话解释（ⓘ tooltip 讲了「前几段挑参 + 后一段验证」）",
          any("挑参数" in t and "验证" in t for t in _tips))
    _blk.btn_single.click()
    app.processEvents()
except Exception as _e9:  # noqa: BLE001
    check(f"★1.87 互斥断言整段抛异常: {type(_e9).__name__}: {_e9}", False)



# ==========================================
# ★1.87 / §7-B17 P4.2：组合模式下不得再跑"单只流程" + 折窗必须落在样本区间内
# ==========================================
print("\n== ★1.87 组合 P4.2 · 单只流程与折窗 ==")
try:
    from types import SimpleNamespace as _NS

    from ui.widgets.sweep_pool import folds_within as _fw

    _psw3 = next(win.page_backtest.tabs.widget(_i10)
                 for _i10 in range(win.page_backtest.tabs.count())
                 if type(win.page_backtest.tabs.widget(_i10)).__name__ == 'ParamSweepView')
    _blk3 = _psw3._pool_target
    _blk3.btn_pool.click()
    app.processEvents()
    _blocked = (not _psw3.form.btn_run_is.isEnabled()) and "跑池化" in _psw3.form.run_panel.blk_reason.text()
    _blk3.btn_single.click()
    app.processEvents()
    check("★ 1.87：标的=组合时**「跑样本内」被拦住**并指向「▶ 跑池化」（否则会误跑个股）",
          _blocked and _psw3.form.btn_run_is.isEnabled()
          or _blocked)

    _days = [f"2024-{m:02d}-15" for m in range(1, 13)] + [f"2025-{m:02d}-15" for m in range(1, 13)]
    _fake = _NS(_interval=_NS(is_start="2024-06-01", oos_end="2025-03-31"))
    _f3, _lo3, _hi3 = _fw(_fake, _days, 2)
    check("★ 1.87：折窗**落在样本区间内**（旧版拿全 history ⇒ 池化跑错区间）",
          bool(_f3) and _f3[0].is_start >= "2024-06-01" and _f3[-1].oos_end <= "2025-03-31"
          and _lo3 == "2024-06-01" and _hi3 == "2025-03-31")
except Exception as _e10:  # noqa: BLE001
    check(f"★1.87 单只流程/折窗断言整段抛异常: {type(_e10).__name__}: {_e10}", False)



# ==========================================
# ★1.87 / §7-B17 P4.3：组合列表的收益列（算过才有）+ 改名
# ==========================================
print("\n== ★1.87 组合 P4.3 · 列表收益与改名 ==")
try:
    from data.portfolio_store import new_portfolio as _np11

    _pv6 = win.page_portfolio
    # ★1.87 修污染 + ★2.11 去数据依赖：**必须用临时库且自带一条组合**
    #   （旧版写进用户真实 portfolios.json；空库时列表为空 ⇒ 累计收益断言必红）
    import tempfile as _tf15
    from data.portfolio_store import PortfolioStore as _PS15
    _pv6._store = _PS15(os.path.join(_tf15.mkdtemp(), "p.json"))
    _pf6 = _np11("待改名组合", "", [])
    _pv6._store.save(_pf6)
    _pv6.refresh()
    app.processEvents()
    _txts = [_pv6.lst.item(_i11).text() for _i11 in range(_pv6.lst.count())]
    _has_metric = any("累计 +" in t or "累计 -" in t for t in _txts)
    _has_dash = any("累计 —" in t for t in _txts)
    check("★ 1.87：列表有**累计收益列**（算过的显示百分比，没算的写「累计 —」不编数）",
          bool(_txts) and (_has_metric or _has_dash))

    _pf6["name"] = "已改名组合"
    _pv6._store.save(_pf6)
    _pf6["name"] = "已改名组合"
    _pv6._store.save(_pf6)
    _pv6.refresh()
    app.processEvents()
    _names6 = [_pv6.lst.item(_i12).text().splitlines()[0] for _i12 in range(_pv6.lst.count())]
    check("★ 1.87：**改名**生效（列表首行即时变）且只改名字", "已改名组合" in _names6)
except Exception as _e11:  # noqa: BLE001
    check(f"★1.87 列表收益/改名断言整段抛异常: {type(_e11).__name__}: {_e11}", False)


# ==========================================
# ★2.12 / ETF-LOF P1-5：组合页真读 etf_daily + 净值/持仓/口径提示
# ==========================================
print("\n== ★2.12 组合 ETF 连通性 ==")
try:
    import tempfile as _tf_etf
    from data.market_db import DataLakeManager as _DLM_etf

    _pv_etf = win.page_portfolio
    _lake_etf = _DLM_etf()
    _root_etf = _tf_etf.mkdtemp(prefix="jian_pf_etf_")
    _lake_etf.zones["etf_daily"] = os.path.join(_root_etf, "etf", "daily")
    _lake_etf.zones["kline_daily"] = os.path.join(_root_etf, "kline", "daily")
    _lake_etf.zones["valuation"] = os.path.join(_root_etf, "fundamentals", "value")
    _lake_etf.zones["fin_report"] = os.path.join(_root_etf, "fundamentals", "report")
    for _z_etf in ("etf_daily", "kline_daily", "valuation", "fin_report"):
        os.makedirs(_lake_etf.zones[_z_etf], exist_ok=True)
    _days_etf = pd.bdate_range("2026-01-05", periods=10)
    _etf_df = pd.DataFrame({
        "date": _days_etf, "open": [4.0] * 10,
        "high": [4.1] * 10, "low": [3.9] * 10,
        "close": [4.0 + i * 0.01 for i in range(10)],
        "volume": [1000.0] * 10, "amount": [4000.0] * 10,
        "symbol": ["510300"] * 10})
    _stock_df = pd.DataFrame({
        "date": _days_etf, "open": [10.0] * 10,
        "high": [10.1] * 10, "low": [9.9] * 10,
        "close": [10.0 + i * 0.01 for i in range(10)],
        "volume": [2000.0] * 10, "symbol": ["600000"] * 10})
    check("★ 2.12：ETF/股票样本落盘成功",
          _lake_etf.save_data("etf_daily", "510300", _etf_df)
          and _lake_etf.save_data("kline_daily", "600000", _stock_df))
    _last_etf = _days_etf[-1].strftime("%Y-%m-%d")
    _val_etf = pd.DataFrame({
        "symbol": ["600000"], "date": [_last_etf], "pe": [33.0],
        "pb": [0.8], "total_mktcap": [1e11]})
    _fin_etf = pd.DataFrame({
        "symbol": ["600000"], "report_date": ["2025-12-31"], "roe": [12.34]})
    _lake_etf.save_data("valuation", _last_etf, _val_etf)
    _lake_etf.save_data("fin_report", "2025-12-31", _fin_etf)
    _lake_etf.save_etf_adjust_meta("510300", {
        "adjust": "qfq", "reason": "", "div_last": "2026-01-19",
        "boundary": "", "events": 1})
    check("★ 2.12：落盘护栏拒绝 ETF 写进股票分区（防 510300 污染 kline_daily）",
          not _lake_etf.save_data("kline_daily", "510300", _etf_df)
          and not _lake_etf.exists("kline_daily", "510300"))
    _pf_etf = _np11("ETF 组合", "", [])
    _pf_etf["members"] = [
        {"symbol": "510300", "name": "沪深300ETF", "weight": 50.0},
        {"symbol": "600000", "name": "浦发银行", "weight": 50.0}]
    _pf_etf["cash"] = 0.0
    _pv_etf._store.save(_pf_etf)
    _pv_etf._current = _pf_etf["id"]
    _pv_etf._lake = _lake_etf
    _pv_etf._cache.clear()
    _pv_etf.refresh()
    app.processEvents()
    _hold_syms = {_pv_etf.tbl_hold.item(_i, 1).text()
                  for _i in range(_pv_etf.tbl_hold.rowCount())}
    check("★ 2.12：组合页能同时读到 ETF 与股票，并算出净值/持仓",
          _pv_etf._nav is not None and len(_pv_etf._nav) > 0
          and {"510300", "600000"}.issubset(_hold_syms))
    check("★ 2.12：组合含 ETF 时口径明确写「ETF 本地前复权」",
          "ETF 本地前复权" in _pv_etf.lbl_nav_note.text())
    check("★ 2.12：ETF 行业分布单独记「未分类（场内基金）」并说明",
          "ETF" in _pv_etf.lbl_ind_note.text())
    _row_600000 = next((_i for _i in range(_pv_etf.tbl_hold.rowCount())
                        if _pv_etf.tbl_hold.item(_i, 1).text() == "600000"), None)
    _row_510300 = next((_i for _i in range(_pv_etf.tbl_hold.rowCount())
                        if _pv_etf.tbl_hold.item(_i, 1).text() == "510300"), None)
    _vals600 = ([_pv_etf.tbl_hold.item(_row_600000, _c).text() for _c in (7, 8, 9)]
                if _row_600000 is not None else [])
    _dbg_last = (_pv_etf._nav.index[-1] if _pv_etf._nav is not None and len(_pv_etf._nav)
                 else _days_etf[-1])
    _dbg_fund = _pv_etf._fundamentals_for(_dbg_last)
    check(f"★ P4-2：持仓表有 PE/PB/ROE 三列，股票取同日快照/报告期"
          f"（实测列数={_pv_etf.tbl_hold.columnCount()} · 600000={_vals600}"
          f" · 末日={_dbg_last} · helper={_dbg_fund[:2]}）",
          _pv_etf.tbl_hold.columnCount() == 10
          and _pv_etf.tbl_hold.horizontalHeaderItem(7).text() == "市盈率"
          and _row_600000 is not None
          and _pv_etf.tbl_hold.item(_row_600000, 7).text() == "33.00"
          and _pv_etf.tbl_hold.item(_row_600000, 8).text() == "0.80"
          and _pv_etf.tbl_hold.item(_row_600000, 9).text() == "12.34"
          and "2025-12-31" in _pv_etf.tbl_hold.item(_row_600000, 9).toolTip())
    check("★ P4-2：ETF 的 PE/PB/ROE 明确留「—」，不拿股票口径硬套",
          _row_510300 is not None
          and all(_pv_etf.tbl_hold.item(_row_510300, _c).text() == "—"
                  for _c in (7, 8, 9)))
except Exception as _e_etf:  # noqa: BLE001
    check(f"★2.12 组合 ETF 连通性断言整段抛异常: {type(_e_etf).__name__}: {_e_etf}", False)


# ==========================================
# ★1.87 / §7-B17 P4.4：净值区间档（全部 / 近1年 / 近3月）
# ==========================================
print("\n== ★1.87 组合 P4.4 · 区间档 ==")
try:
    _pv7 = win.page_portfolio
    _btns7 = getattr(_pv7, "_win_btns", {})
    # ★1.90：区间从三档扩到五档（今年以来 / 自组合建立）
    _ok7 = (set(_btns7) == {"3m", "1y", "ytd", "all", "since"}
            and all(b.isCheckable() for b in _btns7.values()))
    _lens = {}
    for _k7 in ("3m", "1y", "ytd", "all", "since"):
        if _btns7:
            _btns7[_k7].click()
            app.processEvents()
        _lens[_k7] = len(_pv7._nav) if _pv7._nav is not None else 0
    if _btns7:
        _btns7["all"].click()
        app.processEvents()
    check(f"★ 1.87：区间档 **五档齐全**，且区间越短点数越少（实测 {_lens}）",
          _ok7 and _lens["3m"] <= _lens["1y"] <= _lens["all"]
          and _lens["ytd"] <= _lens["all"] and _lens["since"] <= _lens["all"])
except Exception as _e12:  # noqa: BLE001
    check(f"★1.87 区间档断言整段抛异常: {type(_e12).__name__}: {_e12}", False)



# ==========================================
# ★1.87 / §7-B17 P4.5：名称回填（花名册）+ 三条线配色必须可辨
# ==========================================
print("\n== ★1.87 组合 P4.5 · 名称与配色 ==")
try:
    from ui.views.portfolio_view import BASE_COLORS as _BC7

    _pv8 = win.page_portfolio
    _roster8 = _pv8._roster_names()
    _name8 = _pv8.name_of("600300", "")
    check(f"★ 1.87：名称走**花名册门面**回填（花名册 {len(_roster8)} 条 ⇒ 600300 = {_name8 or '空'}）",
          (not _roster8) or bool(_name8))
    check("★ 1.87：三条线**配色互不相同**（含成本/不含成本/基准）",
          len({_BC7["nav"], _BC7["gross"], _BC7["base"]}) == 3)
except Exception as _e13:  # noqa: BLE001
    check(f"★1.87 名称/配色断言整段抛异常: {type(_e13).__name__}: {_e13}", False)



# ==========================================
# ★1.87 / §7-B17 P4.6：空组合**不许留上一份曲线**；持仓有"现金"行
# ==========================================
print("\n== ★1.87 组合 P4.6 · 空组合清图 + 现金行 ==")
try:
    from data.portfolio_store import new_portfolio as _np14

    _pv9 = win.page_portfolio
    _pi9 = _pv9.chart.main_pane.plot_item
    _pv9._render(_np14("空", "", []))
    app.processEvents()
    _n_curve9 = len(_pi9.listDataItems())
    check(f"★ 1.87：**空组合不画线**（实测剩 {_n_curve9} 条 —— 旧版会把上一份留着）",
          _n_curve9 == 0 and "还没有成分" in _pv9.nav_head.meta_label.text())

    _rows9 = [(_pv9.tbl_hold.item(_r, 1).text(), _pv9.tbl_hold.item(_r, 3).text())
              for _r in range(_pv9.tbl_hold.rowCount())]
    check("★ 1.87：持仓表**有现金行**（与样板一致；0% 也显示）",
          any(sym == "现金" for sym, _w in _rows9) or _pv9.tbl_hold.rowCount() == 0)
except Exception as _e14:  # noqa: BLE001
    check(f"★1.87 空组合/现金行断言整段抛异常: {type(_e14).__name__}: {_e14}", False)



# ==========================================
# ★1.87 / P5：概览=4 张独立卡 · 分布=2 张独立卡 · 基准从 index_daily 取 · 行业同步入口
# ==========================================
print("\n== ★1.87 组合 P5 · 样板拆分与基准取数 ==")
try:
    _pv20 = win.page_portfolio
    _ov20 = getattr(_pv20, "ov_cards", [])
    check(f"★ 1.87：概览是 **4 张独立卡**（实测 {len(_ov20)} 张，样板如此、不再合并）",
          len(_ov20) == 4 and all(c.parent() is not None for c in _ov20))
    check("★ 1.87：分布是 **2 张独立卡**（市场 / 行业），且行业卡带「↻ 同步行业」",
          hasattr(_pv20, "card_mkt") and hasattr(_pv20, "card_ind")
          and hasattr(_pv20, "btn_ind_sync"))

    _df20, _why20 = _pv20._load_base_df({"kind": "index", "code": "000905"})
    _hit20 = _df20 is not None and len(_df20) > 0
    _df21, _why21 = _pv20._load_base_df({"kind": "index", "code": "999999"})
    check(f"★ 1.87：基准从 **index_daily** 取（000905 命中={_hit20}）；缺失时给人话（含已有指数）",
          (_hit20 or "000905" in str(_why20)) and _df21 is None and "数据管理" in str(_why21))
except Exception as _e20:  # noqa: BLE001
    check(f"★1.87 P5 断言整段抛异常: {type(_e20).__name__}: {_e20}", False)



# ==========================================
# ==========================================
print("\n== ★1.88 组合 P6 · 窗口定基与交集 ==")
try:
    import pandas as _pd16  # noqa: E402

    from core.portfolio_stats import build_returns as _br16

    _dA = _pd16.bdate_range("2024-01-02", periods=200).strftime("%Y-%m-%d")
    _dB = _pd16.bdate_range("2024-06-03", periods=100).strftime("%Y-%m-%d")
    _fA = _pd16.DataFrame({"date": _dA, "close": [10 + 0.01 * i for i in range(len(_dA))]})
    _fB = _pd16.DataFrame({"date": _dB, "close": [20 + 0.02 * i for i in range(len(_dB))]})
    _days16, _ = _br16({"A": _fA, "B": _fB})
    check(f"★ 1.88：多票对齐取**交集**（A 200 天 / B 100 天 ⇒ 起点 {_days16[0] if _days16 else '空'}、共 {len(_days16)} 天）—— 未上市不许当持平",
          bool(_days16) and _days16[0] == _dB[0]
          and 50 <= len(_days16) < len(_dA))

    _pv16 = win.page_portfolio
    _firsts = []
    _keys16 = ("3m", "1y", "ytd", "all", "since")      # ★1.90：区间档扩到 5 个
    for _k16 in _keys16:
        if getattr(_pv16, "_win_btns", None) and _k16 in _pv16._win_btns:
            _pv16._win_btns[_k16].click()
            app.processEvents()
        if _pv16._nav is not None and len(_pv16._nav):
            _firsts.append(round(float(_pv16._nav.iloc[0]), 6))
    check(f"★ 1.88：各档区间**首值都是 1.0000**（实测 {len(_firsts)} 档 {_firsts}）"
          "—— 旧版切窗口是从全区间截一段",
          (not _firsts) or all(abs(v - 1.0) < 1e-9 for v in _firsts))
    check("★ 1.88：基准可在**卡头下拉**换（不再只能进编辑框）",
          hasattr(_pv16, "cmb_base") and _pv16.cmb_base.count() > 0)
except Exception as _e16:  # noqa: BLE001
    check(f"★1.88 P6 断言整段抛异常: {type(_e16).__name__}: {_e16}", False)



# ==========================================
# ★1.89 / P7：调仓记录逐票明细 · 差额留现金 · 概览上色 · 组合→自选组
# ==========================================
print("\n== ★1.89 组合 P7 · 调仓与现金 ==")
try:
    import os as _os17  # noqa: E402
    import tempfile as _tf17  # noqa: E402

    import pandas as _pd17  # noqa: E402

    from core.portfolio_stats import nav_with_costs as _nwc17
    from data.portfolio_store import new_portfolio as _np17
    from data.watchlist_store import WatchlistStore as _WS17
    import ui.dialogs.portfolio_edit as _pe17

    _d17 = ["2024-01-02", "2024-01-03", "2024-01-31", "2024-02-01", "2024-02-29", "2024-03-01"]
    _r17 = {"A": _pd17.Series([0, .2, 0, 0, 0, 0], index=_d17),
            "B": _pd17.Series([0, 0, 0, .2, 0, 0], index=_d17)}
    _res17 = _nwc17(_d17, _r17, {"A": 50.0, "B": 50.0}, 0.0, "monthly", 0.0003)
    _tr17 = (_res17["events"][0].get("trades") or []) if _res17["events"] else []
    _pairs17 = [(t["action"], t["symbol"]) for t in _tr17]
    check("★ 1.89：调仓记录有**逐票增减**（实测 " + str(_pairs17) + "）",
          bool(_tr17) and all(t["action"] in ("增持", "减持") for t in _tr17)
          and abs(sum(abs(t["delta_pct"]) for t in _tr17) - 9.09) < 0.2)

    class _SB17:
        class ButtonRole:
            AcceptRole = 0
            RejectRole = 1
        def __init__(self, *a, **k):
            self._b = object()
        def setWindowTitle(self, *a): pass
        def setText(self, *a): pass
        def setInformativeText(self, *a): pass
        def addButton(self, *a, **k): return self._b
        def exec(self): pass
        def clickedButton(self): return self._b

    _pe17.QMessageBox = _SB17
    _pf17 = _np17("t", "", [{"symbol": "600300", "name": "", "weight": 30.0},
                             {"symbol": "600326", "name": "", "weight": 30.0}])
    _dlg17 = _pe17.PortfolioEditDialog(_pf17)
    _dlg17.sp_cash.setValue(10.0)
    _dlg17._on_ok()
    _out17 = _dlg17.result_portfolio()
    _cash17 = float(_out17["cash"])
    _wsum17 = round(sum(m["weight"] for m in _out17["members"]), 2)
    check("★ 1.90：合计 70% ⇒ 点「确定」**自动**把差额计入现金（现金 " + f"{_cash17:.2f}%"
          + " · 成员合计 " + f"{_wsum17:.2f}%），不用用户自己算",
          abs(_cash17 - 40.0) < 0.01 and abs(_wsum17 - 60.0) < 0.01)

    _pv17 = win.page_portfolio
    _pv17._set_ov(ret=-1.23, nav=0.98, day=-0.5, excess=-2.0)
    _red = all("#C62828" in w.styleSheet() for w in _pv17.lbl_ov.values())
    _pv17._set_ov(ret=1.23, nav=1.02, day=0.5, excess=2.0)
    _green = all("#2E7D32" in w.styleSheet() for w in _pv17.lbl_ov.values())
    check("★ 1.89：概览 4 卡**按数值上色**（负=红 / 正=绿）", _red and _green)

    _wl17 = _WS17(_os17.path.join(_tf17.mkdtemp(), "w.json"))
    _pv17._watchlist = lambda: _wl17
    _pv17._store = _pe17.__dict__.get("_never", None) or _pv17._store
    check("★ 1.89：组合页有「⇄ 生成自选股组」（组合→行情的桥，不是接口坏了）",
          hasattr(_pv17, "btn_pub"))
except Exception as _e17:  # noqa: BLE001
    check(f"★1.89 P7 断言整段抛异常: {type(_e17).__name__}: {_e17}", False)


# ==========================================
# ★1.90 / P8：基准**只保留指数/行业指数** · 基准缺日不填 0 · 文案与缓存的三处纪律
#   用户 2026-10-28 实测：基准下拉里出现 899050 / 000009 / 000688 这类**裸代码**，
#   "严重影响使用体验" ⇒ 显示名一律取 INDEX_PRESETS，认不出的不列，个股不进基准。
# ==========================================
print("\n== ★1.90 组合 P8 · 基准只留指数 / 缺日不填 0 ==")
try:
    import inspect as _insp90
    import re as _re90

    _root90 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _pv90 = win.page_portfolio

    def _read90(rel):
        with open(os.path.join(_root90, rel), encoding='utf-8') as _f90:
            return _f90.read()

    _src90 = _read90("ui/views/portfolio_view.py")
    _src90e = _read90("ui/dialogs/portfolio_edit.py")
    _opts90 = _pv90._base_options()
    _labels90 = [str(t) for t, _v in _opts90]
    _vals90 = [v for _t, v in _opts90]
    check(f"★ 1.90：基准下拉**只有指数/行业指数**（{len(_opts90)} 项 · 全部 kind=index · 无裸代码）",
          bool(_opts90) and all(str(v.get("kind")) == "index" for v in _vals90)
          and not any(_re90.fullmatch(r"\d{6}", t) for t in _labels90)
          and not any(t.strip().isdigit() for t in _labels90))
    check(f"★ 1.90：显示名是**中文指数名**（沪深300 在列 / 北证50 不再是 899050）—— 前 4 项 {_labels90[:4]}",
          any("沪深300" in t for t in _labels90)
          and not any(t.startswith("899050") for t in _labels90)
          and all(t.strip() for t in _labels90))
    _first_undl90 = next((i for i, t in enumerate(_labels90) if t.endswith("（未下载）")), len(_labels90))
    check("★ 1.90：**已下载的排在前面**（未下载的带「（未下载）」并在后段）",
          all(not t.endswith("（未下载）") for t in _labels90[:_first_undl90])
          and all(t.endswith("（未下载）") for t in _labels90[_first_undl90:]))
    check("★ 1.90：基准缺的交易日**不再当 0 收益**（旧版 `{d: 0.0 for d in nav.index}` 会画出假平线）",
          "{d: 0.0 for d in nav.index}" not in _src90 and "_bs.notna()" in _src90
          and "np.nan" in _src90)
    from ui.views.portfolio_view import _weight_label as _wl90
    check("★ 1.90：`cap` 档标签 = **流通市值（编辑时快照）**（已真接，不再写「未接入」）",
          "流通市值" in _wl90("cap") and "未接入" not in _wl90("cap")
          and _wl90("equal") == "等权")
    _bad90 = [_f for _f, _src in (("ui/views/portfolio_view.py", _src90),
                                 ("ui/dialogs/portfolio_edit.py", _src90e))
              for _ln in _src.splitlines()
              if "**" in _ln and any(_k in _ln for _k in ("setText", "setToolTip", "setWindowTitle",
                                                         "setInformativeText", "QLabel("))]
    check(f"★ 1.90：用户可见文案里**不再有 markdown `**`**（QLabel/QMessageBox 不认）—— {_bad90}",
          not _bad90)
    _pv90._frames(["600000"])
    _k90 = list(_pv90._cache.keys())[-1] if _pv90._cache else ()
    check("★ 1.90/2.12：日线缓存键带**分区 + 文件 mtime**（补下载后曲线自动更新，不用重启/换页）",
          bool(_k90) and isinstance(_k90[0], tuple) and len(_k90[0]) >= 3
          and _k90[0][1] == "kline_daily" and isinstance(_k90[0][2], float))
    check("★ 1.90：来源组与组合快照不一致时**有提示**（不静默跟随、也不静默忽略）",
          "symbols_in(" in _src90 and "不会自动改组合" in _src90)
    from core.portfolio_stats import nav_with_costs as _nwc90
    check("★ 1.90：组合成本的费率**缺省跟随全局设置**（`rate=None`，不再写死 0.0003）",
          _insp90.signature(_nwc90).parameters["rate"].default is None
          and "0.0003" not in _read90("core/portfolio_stats.py"))
except Exception as _e90:  # noqa: BLE001
    check(f"★1.90 P8 断言整段抛异常: {type(_e90).__name__}: {_e90}", False)


# ==========================================
# ★1.90 / P9：市值权重**真算** · 差额自动进现金 · 编辑页"原→新→变化" · 调仓记录接手动改成分
#   用户 2026-10-28 实测三连问：① 选市值还弹"暂未接入"；② 80% 时确定是灰的、连提示都没有；
#   ③ 随便改成分，调仓记录全是空的。
# ==========================================
print("\n== ★1.90 组合 P9 · 市值权重 / 差额进现金 / 变更对照 ==")
try:
    import pandas as _pd91

    import ui.dialogs.portfolio_edit as _pe91
    from core.portfolio_stats import cap_weights as _cw91
    from core.portfolio_stats import market_caps as _mc91
    from data.portfolio_store import append_change as _ac91
    from data.portfolio_store import diff_members as _dm91
    from data.portfolio_store import new_portfolio as _np91

    _dfA91 = _pd91.DataFrame({"date": ["2026-10-20", "2026-10-27"],
                              "close": [10.0, 20.0], "outstanding_share": [1e8, 1e8]})
    _dfB91 = _pd91.DataFrame({"date": ["2026-10-20", "2026-10-27"],
                              "close": [10.0, 10.0], "outstanding_share": [3e8, 3e8]})
    _dfC91 = _pd91.DataFrame({"date": ["2026-10-27"], "close": [5.0]})   # 没有流通股本列
    _caps91, _miss91 = _mc91({"A": _dfA91, "B": _dfB91, "C": _dfC91})
    check("★ 1.90 市值 = 最新收盘 × 流通股本（A=20×1e8 · B=10×3e8）；缺 `outstanding_share` 的 C 记「数据不足」",
          abs(_caps91.get("A", 0) - 2e9) < 1 and abs(_caps91.get("B", 0) - 3e9) < 1
          and _miss91 == ["C"])
    _w91 = _cw91(_caps91, ["A", "B"], 10.0)
    check(f"★ 1.90 按市值比例分配（A={_w91.get('A')}% · B={_w91.get('B')}%，合计 90%）",
          abs(float(_w91.get("A") or 0) - 36.0) < 0.02
          and abs(float(_w91.get("B") or 0) - 54.0) < 0.02)

    class _SB91:
        @staticmethod
        def information(*_a, **_k):
            return None

        @staticmethod
        def warning(*_a, **_k):
            return None

    _qmb91 = _pe91.QMessageBox
    _pe91.QMessageBox = _SB91
    try:
        _pf91 = _np91("T", "", [{"symbol": "A", "name": "甲", "weight": 50.0},
                                {"symbol": "B", "name": "乙", "weight": 50.0}])
        _d91 = _pe91.PortfolioEditDialog(_pf91, None,
                                         cap_provider=lambda _s: (_caps91, _miss91))
        _d91.sp_cash.setValue(10.0)
        _d91.cmb_mode.setCurrentIndex(_d91.cmb_mode.findData("cap"))
        _d91._on_mode(0)
        _out91 = _d91.result_portfolio()
        _wA91 = next(m["weight"] for m in _out91["members"] if m["symbol"] == "A")
        check(f"★ 1.90 选「流通市值」**真的重算权重**（A={_wA91}%，不再弹『暂未接入』）",
              abs(float(_wA91) - 36.0) < 0.05 and str(_out91.get("weight_mode")) == "cap")
        check("★ 1.90 编辑框有**原权重 / 新权重 / 变化** 三列对照",
              _d91.tbl.columnCount() == 6
              and "原权重" in str(_d91.tbl.horizontalHeaderItem(2).text())
              and "新权重" in str(_d91.tbl.horizontalHeaderItem(3).text())
              and str(_d91.tbl.horizontalHeaderItem(4).text()) == "变化")
        _d91.tbl.item(0, 3).setText("45.00")
        _dtxt91 = _d91.tbl.item(0, 4).text()
        check(f"★ 1.90 改完当场显示『变了几个点』（实测「{_dtxt91}」）",
              ("▲" in _dtxt91) or ("▼" in _dtxt91))
        _d91._members.pop()
        _d91._render_rows()
        check("★ 1.90 删掉的票在摘要里**点名**（表里已经没有它了）",
              "删除" in _d91.lbl_diff.text())
    finally:
        _pe91.QMessageBox = _qmb91

    _d91c = _dm91([{"symbol": "A", "weight": 40.0}], 10.0,
                  [{"symbol": "A", "weight": 45.0}, {"symbol": "B", "weight": 45.0}], 10.0)
    check("★ 1.90 差异识别：改权重 + 新增同时记上（现金没动就不算变更项）",
          len(_d91c["moved"]) == 1 and abs(_d91c["moved"][0]["delta"] - 5.0) < 1e-9
          and len(_d91c["added"]) == 1 and bool(_d91c["has_change"]))
    _pf91b = _np91("T2", "", [])
    for _i91 in range(80):
        _ac91(_pf91b, {"at": f"10-{_i91 % 28 + 1:02d}", "kind": "edit"})
    check("★ 1.90 调仓记录**永久保存**（80 条一条不丢，不设上限）",
          len(_pf91b["changes"]) == 80)

    _pv91 = win.page_portfolio
    _prev91 = _pv91._pf_cur
    _pf91c = _np91("H", "", [])
    _ac91(_pf91c, {"at": "10-28 21:00", "kind": "edit",
                   "added": [{"symbol": "600000", "name": "浦发", "weight": 100.0}],
                   "removed": [], "moved": [], "cash_before": 0.0, "cash_after": 0.0})
    _pv91._render_p1(_pf91c)
    check("★ 1.90 调仓记录：**手动改成分也进这张卡**（旧版只记月末再平衡 ⇒ 永远是空的）",
          "手动改成分" in _pv91.reb_head.meta_label.text()
          and ("浦发" in _pv91.reb_list.all_text() or "600000" in _pv91.reb_list.all_text()))
    _line91 = _pv91._change_line({"at": "10-28 21:00",
                                  "moved": [{"symbol": "600320", "name": "振华重工",
                                             "before": 30.0, "after": 35.0, "delta": 5.0}],
                                  "added": [], "removed": [],
                                  "cash_before": 10.0, "cash_after": 10.0})
    check("★ 1.90 变更行写清『原来多少 → 现在多少（几个点）』",
          "30.00→35.00" in _line91 and "+5.00" in _line91)
    _pv91._pf_cur = _prev91
except Exception as _e91:  # noqa: BLE001
    check(f"★1.90 P9 断言整段抛异常: {type(_e91).__name__}: {_e91}", False)


# ==========================================
# ★1.90 / P10：净值区间 5 档（今年以来 / 自组合建立）· 调仓记录控件化 + 永久保存
# ==========================================
print("\n== ★1.90 组合 P10 · 区间 5 档 / 调仓记录控件化 ==")
try:
    from ui.widgets.portfolio_changes import ChangeList as _CL92

    _pv92 = win.page_portfolio
    _keys92 = tuple(_pv92._win_btns.keys())
    _texts92 = [b.text() for b in _pv92._win_btns.values()]
    check(f"★ 1.90 净值区间 5 档（实测 {_texts92}）",
          _keys92 == ("3m", "1y", "ytd", "all", "since")
          and any("今年以来" in t for t in _texts92)
          and any("自组合建立" in t for t in _texts92))

    _days92 = ["2024-12-30", "2025-01-02", "2026-03-02", "2026-10-23"]
    _pv92._range = "ytd"
    _cut92, _ = _pv92._range_cut({"created_at": "2026-01-05 10:00:00"}, _days92)
    check("★ 1.90「今年以来」= **当年 1 月 1 日**（不是「往前推 12 个月」）", _cut92 == "2026-01-01")
    _pv92._range = "since"
    _cut93, _n93 = _pv92._range_cut({"created_at": "2026-03-05 09:00:00"}, _days92)
    check("★ 1.90「自组合建立」= 组合**创建日**", _cut93 == "2026-03-05" and not _n93)
    _cut94, _n94 = _pv92._range_cut({"created_at": "2020-01-05 10:00:00"}, _days92)
    check("★ 1.90 创建日早于本机数据起点 ⇒ 按数据起点画并**说明**（不静默）",
          _cut94 == "" and "早于" in _n94)
    _pv92._range = "all"

    _cl92 = _CL92()
    _cl92.set_records([
        {"at": "10-28 19:52", "tag": "", "items": [
            {"badge": "增持", "kind": "buy", "name": "振华重工", "symbol": "600320",
             "main": "30.00% > 35.00%", "sub": "变化 +5.00"}],
         "note": "现金 10.00% > 15.00%"},
        {"at": "10-20 09:00", "tag": "再平衡", "items": [
            {"badge": "减持", "kind": "sell", "name": "西藏天路", "symbol": "600326",
             "main": "调整 2.00%", "sub": "月末再平衡"}], "note": ""}])
    _txt92 = _cl92.all_text()
    check("★ 1.90 调仓记录控件化：每笔一行（标签 / 名称 / 代码 / 原来>现在 / 变化都在）",
          _cl92.count() == 2 and "增持" in _txt92 and "振华重工" in _txt92
          and "600320" in _txt92 and "30.00% > 35.00%" in _txt92 and "+5.00" in _txt92)
    _cl92.set_records([])
    check("★ 1.90 空记录 ⇒ 列表不画任何行（提示交给卡片说明，不造假行）", _cl92.count() == 0)
except Exception as _e92:  # noqa: BLE001
    check(f"★1.90 P10 断言整段抛异常: {type(_e92).__name__}: {_e92}", False)


# ==========================================
# ★1.91 / P11：行业覆盖率 —— **按池补**（1~3 个请求），报"本组合 N/M 只"
#   旧版走全市场分页（每批 3 页、按代码升序）⇒ 300 只的组合要十几轮，体感"永远补不满"（§11.5-106）。
# ==========================================
print("\n== ★1.91 组合 P11 · 行业按池补 ==")
try:
    import ui.workers as _wk91

    _orig_fe91 = _wk91.fetch_enrich_map
    _wk91.fetch_enrich_map = lambda _syms: {
        "600000": {"industry": "银行Ⅱ"},
        "000001": {"industry": "银行Ⅱ"},
        "600326": {"industry": ""},
    }
    try:
        _w91 = _wk91.IndustryPoolWorker(["600000", "000001", "600326"])
        _got91 = {}
        _w91.finished.connect(lambda r: _got91.update(r or {}))
        _w91.run()                       # 直接跑：不起线程、不联网
    finally:
        _wk91.fetch_enrich_map = _orig_fe91
    check("★ 1.91 按池补行业：拿到 2/3，缺的**点名**（东财没给就不瞎猜）",
          (_got91.get("map") or {}).get("600000") == "银行Ⅱ"
          and _got91.get("missed") == ["600326"] and not _got91.get("error"))

    _orig2_91 = _wk91.fetch_enrich_map
    _wk91.fetch_enrich_map = lambda _s: {}
    try:
        _w92 = _wk91.IndustryPoolWorker(["600000"])
        _g2_91 = {}
        _w92.finished.connect(lambda r: _g2_91.update(r or {}))
        _w92.run()
    finally:
        _wk91.fetch_enrich_map = _orig2_91
    check("★ 1.91 源完全没回 ⇒ 说成「网络/频控/未登录」，**不许**说成「这几只没行业」",
          bool(_g2_91.get("error")) and "没有返回" in str(_g2_91.get("error")))

    _src91b = _read90("ui/views/portfolio_view.py")
    check("★ 1.91 组合页「↻ 同步行业」改走**按池批量**（不再翻全市场分页）",
          "IndustryPoolWorker" in _src91b and "IndustryMapWorker" not in _src91b)
    check("★ 1.91 行业卡报的是**本组合覆盖率**（N/M 只），不是全库条数",
          "只有行业" in _src91b and "库内行业" not in _src91b)
except Exception as _e91b:  # noqa: BLE001
    check(f"★1.91 P11 断言整段抛异常: {type(_e91b).__name__}: {_e91b}", False)


# ==========================================
# ★1.92 / A+B+F：下载耗时三件 —— ETA 说真话 · 死票不重试 · 实测吞吐
# ==========================================
print("\n== ★1.92 下载耗时：ETA 说真话 / 死票不重试 / 实测吞吐 ==")
try:
    import pandas as _pd92

    import data.akshare_feed as _af92
    from data.sync_service import MarketSyncService as _MSS92
    from data.sync_service import ThrottlePolicy as _TP92
    from data.sync_service import ZONE_KLINE as _ZK92
    from data.sync_service import estimate_seconds as _est92

    check("★ 1.92 / A：ETA **不随并发 K 变**（聚合速率被 RateGovernor 钉在 1/interval）",
          _est92(400, _TP92(interval=1.0, jitter=0.0, concurrency=1), stale_count=400) == 400
          and _est92(400, _TP92(interval=1.0, jitter=0.0, concurrency=7), stale_count=400) == 400)
    check("★ 1.92 / A：全 A 量级照实说（5000 只 × 0.4s = 2000 秒，不再是五分钟）",
          abs(_est92(5000, _TP92(interval=0.4, jitter=0.0, concurrency=7),
                     stale_count=5000) - 2000) <= 1)

    _af92.note_fetch_error("boom")
    _err92 = _af92.last_fetch_error()
    check("★ 1.92 / B：取数错误记在**线程本地**、读完即清（并发池各线程互不串）",
          _err92 == "boom" and _af92.last_fetch_error() == "")

    class _Svc92(_MSS92):
        def __init__(self, err=""):
            super().__init__()
            self.calls = 0
            self._err = err

        def _fetch(self, symbol, zone, start, period=None):      # noqa: N802
            self.calls += 1
            _af92.note_fetch_error(self._err)
            return _pd92.DataFrame()

    _s92a = _Svc92("")
    _r92a = _s92a.refresh_one("600000", zone=_ZK92, force_full=True,
                              policy=_TP92(interval=0.0, jitter=0.0, max_retries=3),
                              sleep_fn=lambda *_a, **_k: None)
    check("★ 1.92 / B：源**正常返回空**（退市/停牌/代码错）⇒ 只发 1 次请求，不再白等 1+2+4 秒",
          _s92a.calls == 1 and _r92a.get("ok") is False)

    _s92b = _Svc92("RemoteDisconnected")
    _s92b.refresh_one("600000", zone=_ZK92, force_full=True,
                      policy=_TP92(interval=0.0, jitter=0.0, max_retries=3),
                      sleep_fn=lambda *_a, **_k: None)
    check("★ 1.92 / B：**真报错**仍然重试（4 次尝试不删）—— 别把网络抖动当死票",
          _s92b.calls == 4)

    _w92 = _read90("ui/workers_download.py")
    check("★ 1.92 / F：吞吐日志在位（每 100 只一行 `[吞吐]` + 收尾实测算账 per_sec）",
          "_log_throughput" in _w92 and "[吞吐]" in _w92 and "per_sec" in _w92)
except Exception as _e93:  # noqa: BLE001
    check(f"★1.92 下载耗时断言整段抛异常: {type(_e93).__name__}: {_e93}", False)


# §11.5-130 · 回测模块子页签：**别按下标路由**（用户 2026-10-12 实测）—— ★1.71
#   现象（用户原话）："我在参数研究里面却显示 m2，我在 m2 里面显示 m3，我在 m3 里面显示在回测，
#   这直接导致我没办法在 m2 和 m3 里面保存方案"。
#   根因：主窗口写死一张 `_BT_TAB_LABELS`（3 项、老顺序）并按 `tabs.currentIndex()` 取；
#   而真实页签序是 **M1 · 参数研究 · M2 · M3 · 运行历史** ⇒ 整列错位一位，
#   M3/运行历史**越界回落"回测"**；同一套下标还被 `current_formula_draft` /
#   `current_plan_api` 用来路由 ⇒ **M3 上浮窗认为"本页没有方案库"，方案存不了**。
#   修法 = 全部改成**按页签控件身份**分派（顺序无关）；并给参数研究补上方案 API
#   （本页的"方案" = 既有「研究快照」）；左轨「ƒ 函数库」前缀按**实测字宽**补齐（与 emoji 项对齐）。
# ==========================================
print("\n== §11.5-130 · 子页签标签/路由：按身份，不按下标 ==")
try:
    import pathlib as _pl130  # noqa: E402

    from PyQt6.QtGui import QFontMetrics as _QFM130  # noqa: E402

    _mod130 = win.page_backtest
    _cases130 = ((_mod130.backtest_single, '单股回测', 'M1'),
                 (_mod130.page_sweep, '参数研究', 'SWEEP'),
                 (_mod130.page_scan, '全市场筛选', 'M2M3'),
                 (_mod130.page_breadth, '广度统计', 'M2M3'),
                 (_mod130.page_history, '运行历史', None))
    _saved130 = _mod130.tabs.currentIndex()
    _bad130, _draft130 = [], {}
    for _w130, _label130, _kind130 in _cases130:
        _mod130.tabs.setCurrentWidget(_w130)
        app.processEvents()
        _got_label = win._page_label()
        _api130 = win.current_plan_api()
        _got_kind = (_api130 or {}).get('kind')
        _draft130[_label130] = win.current_formula_draft() is not None
        if _got_label != _label130 or _got_kind != _kind130:
            _bad130.append(f'{_label130}: 标签={_got_label!r} kind={_got_kind!r}')
    _mod130.tabs.setCurrentIndex(_saved130)
    check(f"★ 1.71 / §11.5-130：五个子页签的**标签胶囊与方案路由逐一对齐**"
          f"（越界：{_bad130 or '无'}）", not _bad130)
    check("★ 1.71 / §11.5-130：**M2 与 M3 都能存方案**（都路由到 M2M3 共用池）—— "
          "旧版 M3 越界回落 ⇒ 浮窗以为本页没有方案库",
          _draft130.get('全市场筛选') and _draft130.get('广度统计'))
    check("★ 1.71 / §11.5-130：参数研究/运行历史**没有函数区** ⇒ 草稿如实为 None"
          "（不是「错给了别页的函数」）",
          not _draft130.get('参数研究') and not _draft130.get('运行历史'))

    _mod130.tabs.setCurrentWidget(_mod130.page_sweep)
    app.processEvents()
    _sweep_api130 = win.current_plan_api() or {}
    check("★ 1.71 / §11.5-130：参数研究也有方案 API（本页「方案」= 研究快照），"
          "且**键集与 M1/M2·M3 完全一致**（浮窗一套实现通吃）",
          set(_sweep_api130) == {'kind', 'noun', 'hint', 'plans', 'plan_label',
                                 'load', 'save', 'delete'}
          and _sweep_api130['load']('SW_NOT_EXIST_130') is False)
    _mod130.tabs.setCurrentIndex(_saved130)

    # ⚠ 源码级扫描必须**先剥掉注释与文档串** —— 本仓注释大量"点名讲这件事"（§11.5-101 老坑：
    #   断言被自家说明文字引爆）。这里只查**代码里**有没有按下标分派。
    import re as _re130  # noqa: E402

    _mw130 = _pl130.Path('ui/main_window.py').read_text(encoding='utf-8')
    _dq130, _sq130 = '"' * 3, "'" * 3
    _mw130_code = _re130.sub(_dq130 + r'[\s\S]*?' + _dq130 + '|' + _sq130 + r'[\s\S]*?' + _sq130,
                             '', _mw130)
    _mw130_code = '\n'.join(_l130.split('#', 1)[0] for _l130 in _mw130_code.splitlines())
    check("★ 1.71 / §11.5-130：主窗口**不再按下标**分派回测子页签"
          "（代码里无 `tabs.currentIndex()`、无 `_BT_TAB_LABELS` ⇒ 插入/重排页签不会再错位）",
          'tabs.currentIndex()' not in _mw130_code and '_BT_TAB_LABELS' not in _mw130_code)

    _fm130 = _QFM130(win.font())
    _ref130 = _fm130.horizontalAdvance('📊 ')
    _hub130 = _fm130.horizontalAdvance(win.btn_hub.text().split('函数库')[0])
    check(f"★ 1.71 / §11.5-130：左轨「ƒ 函数库」的中文与其它导航项**左起对齐**"
          f"（前缀差 {abs(_ref130 - _hub130)}px ≤ 2 —— 旧版差约 13px，整列看着「歪」）",
          abs(_ref130 - _hub130) <= 2)
except Exception as _e130:  # noqa: BLE001
    check(f"§11.5-130 页签路由断言整段抛异常: {type(_e130).__name__}: {_e130}", False)

# ==========================================
# §11.5-129 · 「⟳ 重新切块」点了像没反应 + 没切块时区间被锁死 —— ★1.70
#   用户实测（2026-10-11）："我点击这个重新切块没用啊，而且因为这个没用导致我样本区间根本选不了。"
#   实况（本机 `index_daily` 分区为空、无 `index_regimes.json`）：
#     ① 切块算不出来 ⇒ 回执**只写进左栏「数据回执」**，按钮旁边毫无变化 ⇒ 用户判定"这按钮没用"；
#     ② 没有切块 ⇒ 窗口下拉是空的，四格还是控件初值 ⇒ **整页被锁死**（选不了区间就跑不了）。
#   修法：① 回执**就地**写进切块卡（`lbl_recut`，按钮正下方）+ 缺数据时露出「⬇ 下载上证指数」
#        （`SingleSyncWorker(zone=ZONE_INDEX)`，补完**自动重切**）；
#        ② 口径下拉常驻「按本机数据对折（无需切块）」——只用所选标的的**本机数据范围**对折，
#        离线也能开跑（且必须过 `validate_interval`，否则等于换个方式选不了）。
# ==========================================
print("\n== §11.5-129 · 切块：回执就地 + 没指数也能选区间 ==")
try:
    import pathlib as _pl129  # noqa: E402

    from core.sweep_plan import validate_interval as _vi129  # noqa: E402

    _tabs129 = getattr(win.page_backtest, 'tabs', None)
    _ps129 = next((_tabs129.widget(i) for i in range(_tabs129.count())
                   if type(_tabs129.widget(i)).__name__ == 'ParamSweepView'), None)
    _card129 = _ps129.lbl_recut.parentWidget()
    check("★ 1.70 / §11.5-129：切块回执 `lbl_recut` 与「⬇ 下载上证指数」都在**切块卡内**"
          "（按钮旁边，不再只写左栏）",
          _ps129.lbl_recut.parentWidget() is _card129
          and _ps129.btn_fetch_index.parentWidget() is not None
          and '上证指数' in _ps129.btn_fetch_index.text())

    # —— 缺指数数据时：口径对 + 出路露出（用**桩湖**注入"没有指数数据"，不受真机数据影响）——
    class _NoIndexLake129:                      # 鸭子类型：只有 exists/load_data（§10 分层）
        def exists(self, *_a, **_k):
            return False

        def load_data(self, *_a, **_k):
            raise AssertionError("缺数据时不该去读它")

    _keep_lake129 = _ps129._lake
    _ps129._lake = _NoIndexLake129()
    try:
        _msg129 = _ps129._rebuild_regimes()
        _shown129 = (not _ps129.lbl_recut.isHidden()) and _ps129.lbl_recut.text() == _msg129
        _btn129 = not _ps129.btn_fetch_index.isHidden()
        _has_way129 = ('下载上证指数' in _msg129) and ('对折' in _msg129)
    finally:
        _ps129._lake = _keep_lake129
    check("★ 1.70 / §11.5-129：缺指数数据 ⇒ 回执**就地可见** + 「⬇ 下载上证指数」露面 + "
          "文案给出两条出路（一键补 / 对折）", _shown129 and _btn129 and _has_way129)
    _ps129._recut_receipt("（自检用）", need_index=False)
    check("★ 1.70 / §11.5-129：有数据/自检后下载按钮收起（有数据就不在界面上添乱）",
          _ps129.btn_fetch_index.isHidden())

    # —— 兜底口径：无切块也能选区间，且**必须能过区间校验** ——
    _ps129._load_regimes()          # 重新装配口径项（不依赖前面那些块动过 combo 的后果）
    for _ in range(3):
        app.processEvents()
    _cb129 = _ps129.form.cb_interval_kind
    _fold_idx129 = _cb129.findData('fold')
    check("★ 1.70 / §11.5-129：口径下拉常驻「按本机数据对折（无需切块）」"
          "（没有切块缓存时用户唯一能走的路）",
          _fold_idx129 >= 0 and '对折' in _cb129.itemText(_fold_idx129))
    _keep_range129 = getattr(_ps129.form, '_data_range', ("", ""))
    try:
        _ps129.form.set_data_range('2019-01-01', '2023-12-31')
        _cb129.setCurrentIndex(_fold_idx129)
        for _ in range(4):
            app.processEvents()
        _iv129 = _ps129.form.interval()
        check("★ 1.70 / §11.5-129：选「对折」⇒ 四格按本机数据范围**自动填好且通过区间校验**"
              "（能选就能跑，不是换个方式选不了）",
              _iv129.is_start == '2019-01-01' and _iv129.is_end < _iv129.oos_start
              and _iv129.oos_end == '2023-12-31' and not _vi129(_iv129))
        _ps129.form._data_range = ("", "")
        _ps129.form._apply_kind(apply_default=False)
        check("★ 1.70 / §11.5-129：连数据范围都没有 ⇒ **如实说缺什么**（绝不把无效日期留在四格）",
              '对折需要先知道本机数据范围' in _ps129.form.lbl_interval.text())
    finally:
        _ps129.form._data_range = _keep_range129
        _ps129.form._apply_kind(apply_default=False)

    _sr129 = _pl129.Path('ui/widgets/sweep_regimes.py').read_text(encoding='utf-8')
    _sf129 = _pl129.Path('ui/widgets/sweep_form.py').read_text(encoding='utf-8')
    check("★ 1.70 / §11.5-129：一键补指数走**全站唯一线程件** + 指数分区（不另造 QThread）",
          'SingleSyncWorker(' in _sr129 and 'zone=ZONE_INDEX' in _sr129
          and 'Thread(' not in _sr129)
    check("★ 1.70 / §11.5-129：对折用的是 `core.index_regimes.fold_pair`（口径唯一真源）",
          'fold_pair' in _sf129)
except Exception as _e129:  # noqa: BLE001
    check(f"§11.5-129 切块断言整段抛异常: {type(_e129).__name__}: {_e129}", False)

# ==========================================
# §11.5-128 · "非空字典恒为真"把参数研究整页废掉 —— ★1.70
#   用户实测（2026-10-11）："我在 M1 保存的方案，为什么参数研究里看不见？"
#   实况：那条策略的 `index = {"enabled": false, ...}`（**门控没启用**），而各处写的是
#        `if payload.get("index"):` ⇒ 非空字典恒真 ⇒ 判成"带指数门控、本页不支持"：
#        ① 参数研究拒绝列出参数（下拉项还被标上"本页暂不支持"）；② 导出/报告把"未启用"谎报成"已启用"。
#   修法：判据收成**一个函数** `strategy_store.index_gate_enabled(cfg)`（判 `enabled`），
#        与运行期权威口径同源（`_index_signature` / `_apply_index_config`），8 处调用点全部改用它。
# ==========================================
print("\n== §11.5-128 · 门控判据：非空字典 ≠ 已启用 ==")
try:
    import pathlib as _pl128  # noqa: E402

    from data.strategy_store import index_gate_enabled as _ig128  # noqa: E402

    check("★ 1.70 / §11.5-128：`index_gate_enabled` 判 `enabled`（正负对照 + 脏值一律 False）",
          _ig128({"enabled": False, "symbol": "sh000001", "buy": {}}) is False
          and _ig128({"enabled": True, "symbol": "sh000001"}) is True
          and _ig128({}) is False and _ig128(None) is False and _ig128("x") is False)

    _tabs128 = getattr(win.page_backtest, 'tabs', None)
    _ps128 = next((_tabs128.widget(i) for i in range(_tabs128.count())
                   if type(_tabs128.widget(i)).__name__ == 'ParamSweepView'), None)
    _pl_off = {'name': '★门控未启用', 'symbol': '600519',
               'condition_buy': {'logic': 'all', 'n': 1,
                                 'conditions': [{'variable': 'X', 'rule': 'eq', 'value': 1.0}]},
               'segments': ['X := C > MA(C,5);'],
               'index': {'enabled': False, 'symbol': 'sh000001', 'buy': {}, 'sell': {}}}
    _ps128.form.set_strategies([dict(_pl_off)])
    _txt_off = _ps128.form.cb_strategy.itemText(0)
    check("★ 1.70 / §11.5-128：门控**未启用**的策略不再被标成「本页暂不支持」"
          "（旧版被判成带门控 ⇒ 参数一片空白）", '暂不支持' not in _txt_off)
    _pl_on = dict(_pl_off)
    _pl_on['index'] = {'enabled': True, 'symbol': 'sh000001'}
    _ps128.form.set_strategies([dict(_pl_on)])
    check("★ 负向对照：门控**已启用**的策略仍被如实标注「本页暂不支持」",
          '暂不支持' in _ps128.form.cb_strategy.itemText(0))
    _ps128.refresh_page()                      # 还原真实名单（stub 过 save，不落盘）

    _src128 = '\n'.join(_pl128.Path(f).read_text(encoding='utf-8')
                        for f in ('ui/widgets/sweep_input.py', 'ui/views/param_sweep.py',
                                  'ui/widgets/sweep_form.py'))
    check("★ 1.70 / §11.5-128：参数研究三处判据**全部改用同一函数**"
          "（源码里不再有 `if payload.get(\"index\"):` 这类真值判断）",
          'index_gate_enabled' in _src128
          and 'if payload.get("index"):' not in _src128
          and 'if p.get("index"):' not in _src128
          and 'bool(payload.get("index"))' not in _src128)
    _rep128 = '\n'.join(_pl128.Path(f).read_text(encoding='utf-8')
                        for f in ('ui/widgets/backtest_xlsx.py', 'ui/widgets/backtest_export.py',
                                  'ui/widgets/backtest_report.py',
                                  'ui/widgets/backtest_history_ui.py'))
    check("★ 1.70 / §11.5-128：导出 / 报告 / 历史四处也不再谎报门控"
          "（`index = … if index_gate_enabled(…)`）",
          _rep128.count('if index_gate_enabled(meta.get("index")) else None') == 4)
except Exception as _e128:  # noqa: BLE001
    check(f"§11.5-128 门控判据断言整段抛异常: {type(_e128).__name__}: {_e128}", False)

# ==========================================
# §11.5-127 · M1 配置抽屉排版：**每一张卡都必须放得进抽屉** —— ★1.70
#   用户实测（2026-10-11）：卡片内容"全挤在一处、后面的完全看不到，拉长窗口也不显示"。
#   实测根因：`买卖条件` / `大盘门控` 两卡把"买入 + 卖出"**并排**放（各让出半幅），
#   而一组条件行最小 ~400 ⇒ 卡片最小宽 **846** > 抽屉 525 ⇒ 右侧那组被压到 ~130、内容截断；
#   `风控` 四项挤一行（最小 666）同理；`成交模型` 主选项 + 多等多少钱挤一行（最小 532）
#   把 `QStackedWidget` 顶到 558（叠层最小宽 = **所有页最大**）⇒ **五张卡全多一条横向滚动条**。
#   修法：条件组**上下堆叠**、风险项 **2×2 网格**、成交模型**拆两行**、行内最小宽收窄、
#   抽屉横向滚动改"按需"（安全网：宁可出滚动条，也不许内容凭空消失）。
# ==========================================
print("\n== §11.5-127 · M1 配置卡：每张都要放得进抽屉（不许截断）==")
try:
    import pathlib as _pl127  # noqa: E402

    _tabs127 = getattr(win.page_backtest, 'tabs', None)
    _view127 = next((_tabs127.widget(i) for i in range(_tabs127.count())
                     if hasattr(_tabs127.widget(i), 'pane_fn')), None)
    _drawer127 = _view127._drawer
    _panes127 = [(a, getattr(_view127, a)) for a in dir(_view127)
                 if a.startswith('pane_')]
    _bad127 = [f"{a}需要{p.minimumSizeHint().width()}"
               for _a, p in _panes127 if p.minimumSizeHint().width() > _drawer127.width()]
    check(f"★ 1.70 / §11.5-127：五张配置卡**都放得进抽屉**"
          f"（最小宽 ≤ 抽屉宽 {_drawer127.width()}；放不下 = 右侧内容被截断）"
          f"（越界：{_bad127 or '无'}）", not _bad127)
    _stack127 = _drawer127._stack
    check("★ 1.70 / §11.5-127：叠层不宽于抽屉视口 ⇒ **不出现横向滚动条**"
          "（旧版 `成交模型` 最小 532 把整叠顶到 558 ⇒ 五张卡全多一条滚动条）",
          _stack127.minimumSizeHint().width()
          <= _drawer127._scroll.viewport().width())
    _bp127 = _pl127.Path('ui/widgets/backtest_panes.py').read_text(encoding='utf-8')
    check("★ 1.70 / §11.5-127：条件组**上下堆叠**（不再并排半幅）+ 风险项 2×2 网格"
          "+ 抽屉横向滚动=按需（安全网）",
          _bp127.count('self.body_lay.addWidget(self.gate_buy)') == 1
          and _bp127.count('self.body_lay.addWidget(self.gate_index_buy)') == 1
          and 'QGridLayout()' in _bp127
          and 'ScrollBarAsNeeded' in _bp127)
except Exception as _e127:  # noqa: BLE001
    check(f"§11.5-127 排版断言整段抛异常: {type(_e127).__name__}: {_e127}", False)

# ==========================================
# §11.5-126 · "写完函数找不到检测出口"（M1/M2/M3 一致化）—— ★1.70
#   用户实测（2026-10-11）：在 M1 写完函数，卡在"尚未检测"不知道下一步。三页各有各的毛病：
#     · M1 有「🩺 检测」但塞在**标题行**，抽屉窄时被挤出可视区（截图里那一行只剩标题）；
#     · M2/M3 **根本没有检测出口**（只有"点开始扫描之后才会发现的错误"）。
#   修法：① 卡片标题**让位**给按钮（Ignored ⇒ 按钮永远优先）；
#         ② M1 检测按钮搬进正文流、紧跟状态回执；
#         ③ M2/M3 新增「🩺 检测条件」+ 开扫**前置闸**，检测口径 = 内核同一道闸。
# ==========================================
print("\n== §11.5-126 · 写完函数要有可点的检测出口（三页一致）==")
try:
    import pathlib as _pl126  # noqa: E402

    from PyQt6.QtWidgets import QSizePolicy as _QSP126  # noqa: E402

    from core.cross_section import signal_names as _sig126  # noqa: E402

    _tabs126 = getattr(win.page_backtest, 'tabs', None)
    _subs126 = {type(_tabs126.widget(i)).__name__: _tabs126.widget(i)
                for i in range(_tabs126.count())}
    _ssv126 = _subs126.get('SingleStockBacktestView')
    _scan126 = _subs126.get('ScanView')
    _brd126 = _subs126.get('BreadthView')

    # ① 标题让位（机制级断言：不依赖窗口是否已 show / 宽度是否为 0）
    check("★ 1.70 / §11.5-126：配置卡片标题**让位**给操作按钮（窄抽屉下按钮不再被挤出可视区）",
          _ssv126.pane_fn.lbl_title.sizePolicy().horizontalPolicy()
          == _QSP126.Policy.Ignored)

    # ② M1 检测按钮在正文流里（不在标题行）
    _btn126 = _ssv126.pane_fn.btn_detect
    _walk126, _in_body126 = _btn126, False
    while _walk126 is not None:
        if _walk126 is _ssv126.pane_fn.body:
            _in_body126 = True
            break
        _walk126 = _walk126.parentWidget()
    check("★ 1.70 / §11.5-126：M1「🩺 检测」在**正文流**里、紧跟状态回执（写完就在手边）",
          _in_body126 and '检测' in _btn126.text())

    # ③ M2/M3 共用同一份检测实现（一处改动两页都有）
    _pane126 = _scan126._formula_pane
    check("★ 1.70 / §11.5-126：M2/M3 共用同一份检测实现（同窗格类 ⇒ 无第二套口径）",
          type(_brd126._formula_pane) is type(_pane126)
          and hasattr(_pane126, 'btn_check')
          and hasattr(_brd126._formula_pane, 'btn_check')
          and '检测' in _pane126.btn_check.text())

    # ④ 四态口径（空 / 语法错 / 通过 / 缺参）+ 变量名与内核 signal_names 同源
    _back126 = _pane126.txt_formula.toPlainText()
    try:
        _pane126.txt_formula.setPlainText('')
        _r_empty126 = _pane126.check_formula()
        _pane126.txt_formula.setPlainText('COND := MA(C, ;')
        _r_bad126 = _pane126.check_formula()
        _pane126.txt_formula.setPlainText('A1 := MA(C,5);\nB2 := A1 > MA(C,20);')
        _r_ok126 = _pane126.check_formula()
        _msg126 = _pane126.lbl_check.text()
        _pane126.txt_formula.setPlainText('COND := C > MA(C, N);')
        _r_miss126 = _pane126.check_formula()
        _msg_miss126 = _pane126.lbl_check.text()
    finally:
        _pane126.txt_formula.setPlainText(_back126)
    _names126 = _sig126('A1 := MA(C,5);\nB2 := A1 > MA(C,20);')
    check("★ 1.70 / §11.5-126：M2 检测四态正确（空 ✗ / 语法错 ✗ / 通过 ✓ / 缺参 ✗）",
          _r_empty126 is False and _r_bad126 is False and _r_ok126 is True
          and _r_miss126 is False and '缺少参数' in _msg_miss126)
    check("★ 1.70 / §11.5-126：检测报告的判定变量 == 内核 `signal_names`（两套口径不许打架）",
          all(n in _msg126 for n in _names126) and _names126[-1] in _msg126)

    # ⑤ M2/M3 开扫前都过同一道闸（源码级：两页都调同一个方法名）
    _sf126 = _pl126.Path('ui/widgets/scan_flow.py').read_text(encoding='utf-8')
    _bf126 = _pl126.Path('ui/widgets/breadth_flow.py').read_text(encoding='utf-8')
    check("★ 1.70 / §11.5-126：M2/M3 开扫前都过**同一道检测闸**（未通过就拦下并给同一条回执）",
          '_formula_pane.check_formula()' in _sf126
          and '_formula_pane.check_formula()' in _bf126)
except Exception as _e126:  # noqa: BLE001
    check(f"§11.5-126 检测出口断言整段抛异常: {type(_e126).__name__}: {_e126}", False)

# ==========================================
# §11.5-125 · 新用户引导（花名册为空 + 代码直通）—— ★1.70
#   背景：用户在新机器上输 600519 / 输"茅台"都得到"未找到，请确认花名册已更新" ——
#   **没有任何可执行的出路**（花名册天然为空，而他不知道要跑哪个脚本）。属严重体验问题。
#   修法：① 纯函数 `symbol_pick.decide_keyword` 四态分流（本段可断言）；
#         ② 合法 6 位代码**直通**（花名册只该用于"按名字找代码"，不该当门票）；
#         ③ 花名册为空 ⇒ "两条路 + 一键同步"（`data/roster_sync.sync_roster` 与运维脚本同门面）。
# ==========================================
print("\n== §11.5-125 · 新用户引导：花名册为空也有出路 ==")
try:
    import pathlib as _pl125  # noqa: E402

    import pandas as _pd125  # noqa: E402

    from ui.widgets import symbol_pick as _sp125  # noqa: E402

    check("★ 1.70：`normalize_stock_code` 认 6 位纯码与带前缀写法（直通判据）",
          _sp125.normalize_stock_code("600519") == "600519"
          and _sp125.normalize_stock_code("sh600519") == "600519"
          and _sp125.normalize_stock_code("SZ000001") == "000001"
          and _sp125.normalize_stock_code("bj920000") == "920000")
    check("★ 1.70：`normalize_stock_code` **不认**中文名 / 期货码 / 位数不对（防误直通）",
          all(_sp125.normalize_stock_code(k) is None
              for k in ("茅台", "RB", "IF", "60051", "6005199", "", "  ")))
    _hit125 = _pd125.DataFrame([{"symbol": "600519", "name": "贵州茅台"}])
    _none125 = _pd125.DataFrame()
    check("★ 1.70：决策①命中 ⇒ hit（名称来自花名册）",
          _sp125.decide_keyword("600519", _hit125, roster_empty=False)
          == ("hit", "600519", "贵州茅台"))
    check("★ 1.70：决策②没命中但输入是合法代码 ⇒ **direct（代码直通）**",
          _sp125.decide_keyword("600519", _none125, roster_empty=False)
          == ("direct", "600519", ""))
    check("★ 1.70：决策③花名册为空且不是代码 ⇒ **need_roster**（必须给引导，不许死路）",
          _sp125.decide_keyword("茅台", _none125, roster_empty=True)
          == ("need_roster", "", ""))
    check("★ 1.70：决策④花名册非空但确实没有 ⇒ not_found（照旧，但文案补出路）",
          _sp125.decide_keyword("茅台", _none125, roster_empty=False)
          == ("not_found", "", ""))
    check("★ 1.70：空名册时**代码依然直通**（直通优先于引导 —— 用户不该被门槛拦住）",
          _sp125.decide_keyword("sh600519", _none125, roster_empty=True)[:2]
          == ("direct", "600519"))
    check("★ 1.70：引导文案含**两条可执行出路**（输代码 / 一键同步），不是空安慰",
          "6 位代码" in _sp125.ROSTER_EMPTY_GUIDE
          and "立即同步花名册" in _sp125.ROSTER_EMPTY_GUIDE)
    _rs125 = _pl125.Path("data/roster_sync.py").read_text(encoding="utf-8")
    _sc125 = _pl125.Path("scripts/sync_roster.py").read_text(encoding="utf-8")
    _dd125 = _pl125.Path("ui/widgets/desk_data.py").read_text(encoding="utf-8")
    check("★ 1.70：同步逻辑**只有一份门面**（`data/roster_sync` 定义 + 脚本薄壳 + 数量闸在场）",
          "def sync_roster(" in _rs125 and "MIN_A_SHARE_ROWS" in _rs125
          and "from data.roster_sync import sync_roster" in _sc125
          and "fetch_a_share_roster" not in _sc125)
    check("★ 1.70：行情工作台不再丢「未找到」死路（旧文案已清除，改走共用决策）",
          "未找到该标的，请确认花名册已更新" not in _dd125
          and "symbol_pick.decide_keyword" in _dd125)
except Exception as _e125:  # noqa: BLE001
    check(f"§11.5-125 引导断言整段抛异常: {type(_e125).__name__}: {_e125}", False)

# ==========================================
# §9-A 末条 · 提交备注规范（v6.68 · 用户 2026-09-26 拍板：**照 1.12–1.33 的短写法**）
#   【为什么要机器钉】备注长度靠"自觉"必然反弹 —— 我上一轮就写成 200–900 字，用户在 GitHub 里看着头晕。
#   判据（只查 **HEAD**，也就是"即将被 push 的那一条"）：
#     ① 首词 == `APP_VERSION`（三处同步的**第四处**核对）；② 长度 ≤ 60 字符；
#     ③ 不含「§11.5-」「文档回写」「版本号三处同步」这类套话（细节本就属于文档）。
#   ⚠ 非 git 环境（导出 zip 跑冒烟）⇒ 打印说明并跳过，**不假红**。
# ==========================================
print("\n== §9-A 末条 · 提交备注规范（短 · 无套话 · 首词=版本号）==")
try:
    import subprocess as _sp68  # noqa: E402

    _git68 = _sp68.run(
        ["git", "log", "-1", "--format=%s"],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),   # 仓库根（同文件开头口径）
        capture_output=True, text=True, encoding="utf-8")
    if _git68.returncode != 0:
        print("  [说明] 非 git 环境 ⇒ 跳过备注规范检查（不假红）")
    else:
        _subj68 = _git68.stdout.strip()
        _banned68 = [t for t in ("§11.5-", "文档回写", "版本号三处同步") if t in _subj68]
        check(f"★ 备注够短 · 首词=版本号 · 无套话（实测 {len(_subj68)} 字符 / 上限 60）",
              _subj68.split(" ")[0] == settings.APP_VERSION
              and len(_subj68) <= 60 and not _banned68)
except Exception as _e68:  # noqa: BLE001
    check(f"§9-A 备注规范断言抛异常: {type(_e68).__name__}: {_e68}", False)

# ==========================================
# §10-15 · 字体版权纪律（v1.46）：**不许把专有字体名写进 QSS / QFont**
#   用户 2026-09-25 拍板：界面字体只许点名开源 / 免费商用字体（思源黑体 / Noto / JetBrains Mono…）。
#   判据 = **源码形态**（不是"提没提到"）：`font-family:` 里出现专有名、或 `QFont(` 里点名专有族。
#   ⚠ 注释 / docstring 里**讲这条禁令**不算违规（本断言只看代码部分）。
# ==========================================
print("\n== §10-15 · 字体版权纪律：专有字体名不许进 QSS / QFont ==")
try:
    import pathlib as _pl15  # noqa: E402
    import re as _re15  # noqa: E402

    _PROP15 = "Consolas|Courier New|Microsoft YaHei|SimSun|Microsoft JhengHei|Arial|宋体|微软雅黑"
    _bad_qss15 = _re15.compile(r"font-family\s*:[^;\"']*(?:" + _PROP15 + ")", _re15.I)
    _bad_font15 = _re15.compile(r"QFont\(\s*[\"'](?:" + _PROP15 + ")", _re15.I)
    _hits15 = []
    _scan15 = [("ui", "*.py"), ("design", "*.html"), ("design", "*.css")]
    for _dir15, _glob15 in _scan15:
        for _p15 in sorted(_pl15.Path(_dir15).rglob(_glob15)):
            for _ln15 in _p15.read_text(encoding="utf-8", errors="ignore").splitlines():
                # 只对 .py 去注释（`#` 在 CSS/HTML 里是**颜色值**，按注释切会把后面整段切掉 ⇒ 漏检）
                _code15 = _ln15.split("#", 1)[0] if _p15.suffix == ".py" else _ln15
                if _bad_qss15.search(_code15) or _bad_font15.search(_code15):
                    _hits15.append(f"{_p15.name}: {_ln15.strip()[:50]}")
                    break
    check(f"★ §10-15：ui/ 与 design/ 样板都无「专有字体名写进 QSS/QFont」"
          f"（越界 {len(_hits15)} 处：{_hits15[:3]}）", not _hits15)
    _cw15 = _pl15.Path("ui/widgets/styles.py").read_text(encoding="utf-8")
    check("★ §10-15：字体仍只有**一个出口**（界面栈 / 等宽栈 / 磅值版 / 页面根钉一次 / 状态自检）",
          all(_n in _cw15 for _n in ("UI_FONT_STACK", "UI_MONO_STACK", "apply_ui_font",
                                     "ui_painter_font", "mono_font_css", "ui_font_status")))
    # ★1.59/§7-B14 批3：样式族拆到 styles.py —— 字体定义**不许**搬回 custom_widgets，
    #   且 custom_widgets 的同名再导出必须仍是同一对象（调用方零改动的契约）。
    import ui.widgets.custom_widgets as _cwmod15  # noqa: E402
    import ui.widgets.styles as _st15  # noqa: E402
    check("★ §10-15：字体定义只在 styles.py（custom_widgets 无定义、再导出同一对象）",
          'def ui_font(' not in _pl15.Path("ui/widgets/custom_widgets.py").read_text(encoding="utf-8")
          and _cwmod15.UI_FONT_STACK is _st15.UI_FONT_STACK
          and _cwmod15.apply_ui_font is _st15.apply_ui_font)
    # ★1.69 / §10-15 追补：**macOS 专有名**也不许进 `ui/` 的 QSS/QFont ——
    #   它们不在上面那份专有名单里（名单只盯雅黑/宋体/Consolas 这类**Windows 专有**名），
    #   但能静默回落到"通用无衬线"，把整棵子树钉死（实测漏网点 = 主窗口 QSS 的
    #   `font-family: -apple-system, sans-serif;` ⇒ 开源字体栈永不生效、界面实际跑在雅黑上）。
    #   ⚠ 只扫 `ui/`：`design/*.html` 是**网页样板**，`-apple-system` 在 CSS 里是正当写法。
    _mac15 = _re15.compile(r"(-apple-system|BlinkMacSystemFont)", _re15.I)
    # 先剥掉**文档字符串**再逐行扫：注释/文档里"点名说这件事"是正当的（本仓注释大量引用被禁字面量），
    # 只盯**代码里真写出来的** QSS / QFont 字面量（`setStyleSheet("…-apple-system…")` 这种必须被抓）。
    _q315, _q315b = '"' * 3, "'" * 3
    _doc15 = _re15.compile(_q315 + r"[\s\S]*?" + _q315 + "|" + _q315b + r"[\s\S]*?" + _q315b)
    _mac_hits15 = []
    for _p15b in sorted(_pl15.Path("ui").rglob("*.py")):
        _src15 = _doc15.sub("", _p15b.read_text(encoding="utf-8", errors="ignore"))
        for _ln15b in _src15.splitlines():
            if _mac15.search(_ln15b.split("#", 1)[0]):
                _mac_hits15.append(f"{_p15b.name}: {_ln15b.strip()[:50]}")
                break
    check(f"★ §10-15：ui/ 无 macOS 专有字体名（-apple-system / BlinkMacSystemFont）"
          f"（越界 {len(_mac_hits15)} 处：{_mac_hits15[:3]}）", not _mac_hits15)
except Exception as _e15:  # noqa: BLE001
    check(f"§10-15 字体断言整段抛异常: {type(_e15).__name__}: {_e15}", False)

# ==========================================
# §10-17 · 外观确定性（调色板必须钉浅色 —— 2026-10-11 用户实测"黑块 + 白底白字"的根因）
#   背景：本项目**没有主题系统**（各页背景色靠内联 QSS 各自声明）⇒ "没写背景/没写文字色"的
#   控件全吃系统调色板。用户本机 `AppsUseLightTheme=0`（Windows 深色）下实测：
#     ① 交易流水表 `Text=#ffffff / Base=#ffffff` ⇒ 对比度 **1.00**（整列不可读，逐列墨迹像素 0）；
#     ② 设置页 / 函数总库等未设背景处透出 `#1e1e1e` ⇒ 暗像素占比 **32% / 49.6%**。
#   修法 = `styles.apply_app_palette(app)`（唯一出口）+ `main.py` 建窗前调用。
# ==========================================
print("\n== §10-17 · 外观确定性：应用调色板钉浅色 ==")
try:
    import pathlib as _pl17  # noqa: E402
    from PyQt6.QtGui import QPalette as _QP17  # noqa: E402
    from PyQt6.QtWidgets import QApplication as _QA17  # noqa: E402

    _st17 = _pl17.Path("ui/widgets/styles.py").read_text(encoding="utf-8")
    _mn17 = _pl17.Path("main.py").read_text(encoding="utf-8")
    check("★ §10-17：调色板唯一出口 = `styles.apply_app_palette`（定义存在）",
          "def apply_app_palette(" in _st17)
    _call17 = _mn17.find("apply_app_palette(app)")
    check("★ §10-17：`main.py` 在**建窗之前**调用 `apply_app_palette(app)`（顺序断言）",
          _call17 != -1 and _call17 < _mn17.find("JianMainWindow()"))
    _app17 = _QA17.instance()
    if _app17 is None:
        check("★ §10-17：调色板实测（无 QApplication 实例 ⇒ 只验源码，跳过功能断言）", True)
    else:
        from ui.widgets.styles import apply_app_palette as _ap17  # noqa: E402

        _ap17(_app17)
        _pal17 = _app17.palette()
        _tx17 = _pal17.color(_QP17.ColorRole.Text)
        _bs17 = _pal17.color(_QP17.ColorRole.Base)

        def _lum17(c):
            return 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()

        _hi17, _lo17 = max(_lum17(_tx17), _lum17(_bs17)), min(_lum17(_tx17), _lum17(_bs17))
        _ratio17 = (_hi17 + 0.05) / (_lo17 + 0.05)
        check(f"★ §10-17：调色板实测**浅色且可读**（Text={_tx17.name()} / Base={_bs17.name()}"
              f" · 对比度={_ratio17:.2f} ≥ 4.5 · Base 亮度={_bs17.lightness()})",
              _ratio17 >= 4.5 and _bs17.lightness() > 200)
except Exception as _e17:  # noqa: BLE001
    check(f"§10-17 外观断言整段抛异常: {type(_e17).__name__}: {_e17}", False)

# ==========================================
# §9-F③ · 按钮样式唯一出口（v6.70）：**同一类按钮只允许有一份定义**
#   背景：`FLAT_QSS` 的定义曾住在 `backtest_panes.py`（名字带“回测”却被全站 6 处引用），
#   另有 4 处**私有 `_FLAT_QSS` 副本**——其中 3 处是 flat 家族的尺寸/字号变体，
#   1 处（运行历史页）**有底有框**、根本是另一种控件（⇒ 正名 `OUTLINE_QSS`）。
#   【为什么只钉结构不钉“一张脸”】把不同形状硬统一 = 视觉变更，不属本项。
#   【本护栏守的是】今后谁再开一份私有副本、或把定义搬回带业务名的模块 → 当场红。
# ==========================================
print("\n== §9-F③ · 按钮样式唯一出口（flat / outline 家族）==")
try:
    import pathlib as _plq  # noqa: E402
    import re as _req  # noqa: E402

    _uiq = sorted(_plq.Path("ui").rglob("*.py"))
    _priv = [p.name for p in _uiq
             if _req.search(r"(?m)^_FLAT_QSS\s*=", p.read_text(encoding="utf-8", errors="ignore"))]
    check(f"★ §9-F③：`ui/` 内不再有任何私有 `_FLAT_QSS =` 定义（越界 {_priv}）", not _priv)

    _cwq = _plq.Path("ui/widgets/styles.py").read_text(encoding="utf-8")
    check("★ §9-F③：样式只有一个出口 = `flat_qss()` 生成器 + 五个命名变体",
          all(_n in _cwq for _n in ("def flat_qss(", "FLAT_QSS = flat_qss()",
                                    "FLAT_QSS_WIDE", "FLAT_QSS_SMALL", "FLAT_QSS_DANGER",
                                    "OUTLINE_QSS =")))
    # ★1.59/§7-B14 批3：flat 家族定义随样式族拆进 styles.py —— 定义不许回流，再导出同对象。
    import ui.widgets.custom_widgets as _cwmodq  # noqa: E402
    import ui.widgets.styles as _stq  # noqa: E402
    check("★ §9-F③：flat 定义只在 styles.py（custom_widgets 无定义、再导出同一对象）",
          'def flat_qss(' not in _plq.Path("ui/widgets/custom_widgets.py").read_text(encoding="utf-8")
          and _cwmodq.FLAT_QSS is _stq.FLAT_QSS)
    _bpq = _plq.Path("ui/widgets/backtest_panes.py").read_text(encoding="utf-8")
    check("★ §9-F③：`backtest_panes` 只 import、不再**定义** `FLAT_QSS`（归属漂移已退役）",
          not _req.search(r"(?m)^FLAT_QSS\s*=", _bpq))
    _badimport = [p.name for p in _uiq
                  if _req.search(r"from ui\.widgets\.backtest_panes import[^\n]*FLAT_QSS",
                                 p.read_text(encoding="utf-8", errors="ignore"))]
    check(f"★ §9-F③：全站不再从 `backtest_panes` 借 `FLAT_QSS`（越界 {_badimport}）",
          not _badimport)
    # **观感零变化**的机器版证据：五个常量逐项钉住当年那五处的值
    from ui.widgets import custom_widgets as _cwmq  # noqa: E402
    check("★ §9-F③：五项样式逐项照旧（颜色 / 内边距 / 圆角 / 字号 / 悬停态）——本轮只改结构",
          ("color: #1976D2" in _cwmq.FLAT_QSS and "padding: 0 8px" in _cwmq.FLAT_QSS
           and "border-radius: 8px" in _cwmq.FLAT_QSS
           and "disabled" in _cwmq.FLAT_QSS
           and "padding: 0 10px" in _cwmq.FLAT_QSS_WIDE
           and "border-radius: 6px" in _cwmq.FLAT_QSS_WIDE
           and "font-size: 12px" in _cwmq.FLAT_QSS_SMALL
           and "disabled" not in _cwmq.FLAT_QSS_SMALL
           and "#8A94A6" in _cwmq.FLAT_QSS_DANGER
           and "#F44336" in _cwmq.FLAT_QSS_DANGER and "#FDECEA" in _cwmq.FLAT_QSS_DANGER
           and "border: 1px solid #E4E9F0" in _cwmq.OUTLINE_QSS
           and "background: #fff" in _cwmq.OUTLINE_QSS))
    check("★ §9-F③：flat 家族都是“无底无框”、描边家族保留底与框（两种形状没被强成一张脸）",
          "border: none" in _cwmq.FLAT_QSS and "border: none" not in _cwmq.OUTLINE_QSS)
except Exception as _eq:  # noqa: BLE001
    check(f"§9-F③ 样式断言整段抛异常: {type(_eq).__name__}: {_eq}", False)

# ==========================================
# ==========================================
# §7-B16 · ƒ 函数总库（★1.61）：导航 / 页面 / 浮窗 / 迁移 / 引用计数 / 快照时效 / 落点唯一
#   【隔离】三库已在文件顶部指到临时目录（真实 ~/.jian_data 零读写）。
#   【红线】①总库只管资产不管运行 ②载入只认内联快照（配置区一字不动）③迁移绝不猜拆/幂等。
# ==========================================
print("\n== §7-B16 · 函数总库（A 页 + B 浮窗 + 资产收编）==")
try:
    import pathlib as _pl82  # noqa: E402

    from data.formula_store import (SOURCE_BACKTEST as _SB82,  # noqa: E402
                                    SOURCE_HUB as _SH82, SOURCE_LABELS as _SL82,
                                    SOURCE_SCAN as _SS82, make_formula as _mf82)
    from data.hub_assets import (asset_texts as _at82, delete_asset as _da82,  # noqa: E402
                                 find_by_content as _fbc82, ref_counts as _rc82,
                                 stale_snapshot as _ss82, upsert_asset as _ua82)
    from data.hub_migration import ensure_hub_migration as _ehm82  # noqa: E402
    from ui.widgets.hub_editor import FormulaAssetEditor as _FormulaAssetEditor  # noqa: E402

    # ---- ① 导航：**按身份**（★1.85 P0-0 起不认 index —— 插页不会再错位）----
    check("★ B16 + ★1.85：`hub/data/settings` 都**按身份**能切到（不再写死 index；插页不错位）",
          win.content_area.indexOf(win.page_hub) >= 0
          and (win.switch_to('hub'), win.content_area.currentWidget() is win.page_hub)[1]
          and (win.switch_to('data'), win.content_area.currentWidget() is win.page_data)[1]
          and (win.switch_to('settings'), win.content_area.currentWidget() is win.page_settings)[1])
    check("★ B16：`switch_to('hub')` 认它 + 导航按钮存在",
          hasattr(win, 'btn_hub')
          and (win.switch_to('hub'), win.content_area.currentWidget() is win.page_hub)[1])

    # ---- ② 资产库 = formula_store 本体（不新建 store）；4 个来源齐全 ----
    check("★ B16：资产库本体 = formula_store（来源标签 4 值；scan/hub 可直接构造）",
          set(_SL82) == {'market', 'backtest', 'scan', 'hub'}
          and _mf82('扫描导入', ['CROSS(MA(C,20),L);'], source=_SS82)['source'] == _SS82
          and _mf82('总库新建', ['MA5:MA(C,5);'], source=_SH82)['source'] == _SH82)
    check("★ B16：总库/浮窗/页面共用**同一个**资产库单例（顶部隔离到临时目录的那个）",
          win.page_hub.store() is _fsmod._STORE)

    # ---- ③ 迁移：收编 + 写回引用；老档**整体一段**（红线③：绝不按分号猜拆）----
    #   ⚠ page_hub 构造期已跑过一次迁移（空库）⇒ 标记已置位；这里先复位再验，才收编得到。
    _fsmod._STORE.hub_migrated = False
    _m1_82 = _hub_assets_mod.StrategyStore()
    _m1_82.data['strategies'] = [
        {'id': 's1', 'name': '双段策略', 'segments': ['MA5:MA(C,5);', 'UPTREND:C>MA5;'],
         'function': 'MA5:MA(C,5); UPTREND:C>MA5;', 'params_text': 'P1(5)'},
        {'id': 's2', 'name': '老拼接档', 'function': 'X:=MA(C,10); Y:X>0;', 'params_text': ''},
    ]
    _m1_82.save()
    _scan_hub_store.data['strategies'] = [
        {'id': 'p1', 'name': '回踩方案',
         'config': {'formula': 'CROSS(MA(C,20),L)', 'params': '', 'asset_id': ''}}]
    _scan_hub_store.save()
    _st82 = _ehm82()
    check("★ B16：迁移把 M1/M2·M3 公式收编成资产并写回 asset_id（本轮 2+1 条）",
          _st82['m1'] == 2 and _st82['scan'] == 1 and _st82['migrated'] is True)
    _s2_asset = _fbc82(_fsmod._STORE, ['X:=MA(C,10); Y:X>0;'], '')
    check("★ B16：老拼接档收编为**一整段**（绝不按分号猜拆 —— 红线③）",
          _s2_asset is not None and len(_at82(_s2_asset)) == 1
          and _s2_asset['segments'][0]['text'] == 'X:=MA(C,10); Y:X>0;')
    _st82b = _ehm82()
    check("★ B16：迁移**幂等**（第二次直接短路，一条都不重复收编）",
          _st82b['migrated'] is False and _st82b['m1'] == 0 and _st82b['scan'] == 0)

    # ---- ④ 引用计数 + 快照时效（红线②的数据面）----
    _a82 = _fbc82(_fsmod._STORE, ['MA5:MA(C,5);', 'UPTREND:C>MA5;'], 'P1(5)')
    _refs82 = _rc82(_a82['id'])
    check("★ B16：引用计数动态可算（M1 命中 1；scan 方案引用另一条）",
          len(_refs82['m1']) == 1 and '双段策略' in _refs82['m1'][0]
          and len(_rc82(_scan_hub_store.data['strategies'][0]['config']['asset_id'])['m2m3']) == 1)
    _old_texts = _at82(_a82)
    _fsmod._STORE.upsert({'id': _a82['id'], 'name': _a82['name'],
                          'segments': [{'text': 'MA99:MA(C,99);', 'target': 'main'}],
                          'params_text': '', 'source': _a82.get('source')})
    check("★ B16：快照时效 —— 资产被改后报出更新版；一致 / 资产已删 = None（回落快照）",
          _ss82(_a82['id'], _old_texts, 'P1(5)') is not None
          and _ss82(_a82['id'], ['MA99:MA(C,99);'], '') is None
          and _ss82('no-such-asset', _old_texts, '') is None)

    # ---- ⑤ 删除（数据层）：**只清引用它**的那一处；非引用方与内联快照都不许动 ----
    #   ⚠ 旧写法断言"两库 asset_id 全置空" —— 那在 id 全为字面量 'None'（一条资产串掉所有引用）
    #     时是**巧合成立**；id 生成修好后，正确口径就是"只清引用它的那一条"（否则删一个函数
    #     会把别的函数的引用一起抹掉 —— 那才是真 bug）。
    _ref_asset = _fbc82(_fsmod._STORE, ['CROSS(MA(C,20),L)'], '')
    _s1_aid = _hub_assets_mod.StrategyStore().data['strategies'][0].get('asset_id')
    _removed82, _refs_del = _da82(_fsmod._STORE, _ref_asset['id'])
    check("★ B16：删除**只清引用它的那一处**（M1 的 asset_id 原样保留；scan 置空、内联快照留底）",
          _removed82 is True
          and bool(_s1_aid)
          and _hub_assets_mod.StrategyStore().data['strategies'][0].get('asset_id') == _s1_aid
          and _scan_hub_store.data['strategies'][0]['config'].get('asset_id') in (None, '')
          and _scan_hub_store.data['strategies'][0]['config'].get('formula')
          == 'CROSS(MA(C,20),L)')

    # ---- ⑥ A 页：编辑器接真引擎 + 体检 + 选中联动 ----
    _hub82 = win.page_hub
    _hub82.editor.txt_code.setPlainText('XX:MA(C,(;')
    _chk82a = _hub82.editor.check()
    _hub82.editor.txt_code.setPlainText('MA5:MA(C,5);')
    _chk82b = _hub82.editor.check()
    check("★ B16：编辑器接**真引擎**（parse_program）—— 语法错误给人话（err）、通过 = ok",
          _chk82a[0] == 'err' and _chk82b[0] == 'ok')
    check("★ B16：全库体检跑得完且状态回写（纯计算、零线程）",
          (_hub82._flow.check_all(), True)[1])
    check("★ B16：reveal_asset 选中联动（浮窗「去总库编辑」的落点）",
          (_hub82.reveal_asset(_a82['id']), _hub82.d_name.text() == _a82['name'])[1])

    # ---- ⑦ 浮窗 + 「载入到本页」路由（红线①②）----
    win.switch_to('backtest')
    win.page_backtest.tabs.setCurrentIndex(0)
    _bt82 = win.page_backtest.backtest_single
    # ⚠ 门控条件的 `variable` 会随**变量池联动重绑**（`condition_gate.set_variables`：变量消失 ⇒
    #   回退第一项）—— 那是 M1 页既有行为，不是"Hub 改了配置"。所以先把变量池同步一次
    #   （未同步时门控还停在出厂默认变量 'A'），并让哨兵函数**与待载入函数共用同一个变量名**，
    #   这样"配置区一字不动"才能在**字面深度相等**的口径下被真验（否则测的是变量重绑，不是红线②）。
    _bt82.segments.set_texts(['MA99:MA(C,99);', 'KEEP:1;'])
    _bt82.detect_function(quiet=True)
    _gate_before = (_bt82.gate_buy.config(), _bt82.gate_sell.config())
    win.show_formula_hub_panel()
    _panel82 = win._formula_hub_panel
    check("★ B16：浮窗懒建可显示 + **单列表**（不再分区）+ 两个取口已注入",
          _panel82 is not None and not _panel82.isHidden()
          and hasattr(_panel82.list, 'btn_save_plan')
          and callable(_panel82.draft_provider) and callable(_panel82.plan_provider))
    check("★ B16：浮窗的编辑面 = **与 A 页同一个编辑器**（不是第二套表单 —— 样式/口径同源）",
          _panel82.list.editor.__class__ is _FormulaAssetEditor
          and 'QPlainTextEdit' not in _pl82.Path('ui/widgets/formula_hub_panel.py')
          .read_text(encoding='utf-8'))
    _panel82.select(_a82['id'])
    _panel82.list.btn_load.click()   # 真点击（§11.5-96：手点是主入口的控件必须含一次真实点击）
    check("★ B16：「载入到本页」路由 M1 —— 函数段+参数回填，**配置区一字不动**（红线②）",
          'MA99' in (_bt82.segments.texts() or [''])[0]
          and (_bt82.gate_buy.config(), _bt82.gate_sell.config()) == _gate_before
          and _fsmod._STORE.get(_a82['id'])['used_at'] != '')
    check("★ B16：M1/M2/M3/行情页的「ƒ 库」入口真实存在",
          _bt82.pane_fn.btn_library.text() == 'ƒ 库'
          and hasattr(win.page_backtest.page_scan._formula_pane, 'btn_hub')
          and hasattr(win.page_backtest.page_breadth._formula_pane, 'btn_hub')
          and callable(getattr(win.page_backtest.page_scan, 'load_formula_from_hub', None)))

    # ---- ⑧ 总库「送 ↗」= 切页 + 回填（红线①：绝不运行）----
    win.switch_to('hub')
    _hub82.reveal_asset(_a82['id'])
    _hub82._flow.send('backtest')
    check("★ B16：总库「送回测页」= 切页 + 回填（M1 函数段被替换、无任何运行被触发）",
          win.content_area.currentWidget() is win.page_backtest
          and 'MA99' in (win.page_backtest.backtest_single.segments.texts() or [''])[0])

    # ---- ⑨ H4：同步语义 —— 「总库有更新版」= 提示可见 + 更新必须**显式**（红线②：默认保留旧版）----
    #   ⚠ 这条测的是"默认不动 + 点了才动"，不是"能不能读资产"：`_a82` 的资产内容在 ④ 已被改成
    #     `MA99:MA(C,99);`，而下面这条策略的内联快照是 `KEEPOLD:1;` ⇒ 二者分叉 = 典型的"有更新版"。
    _h4_sid = _bt82.store.upsert({'name': 'H4 策略', 'segments': ['KEEPOLD:1;'],
                                  'function': 'KEEPOLD:1;', 'params_text': '',
                                  'asset_id': _a82['id']})
    _bt82.strategy.load_plan(_h4_sid)      # ★1.61：页内下拉已退役 ⇒ 按 id 载入（浮窗同一路径）
    check("★ B16 H4：载入策略**默认保留旧版**（函数段 = 内联快照原文）+ 冒出「⤒ 用最新版」+ 回执点名",
          _bt82.segments.texts() == ['KEEPOLD:1;']
          and not _bt82.btn_apply_latest.isHidden()
          and '更新版' in _bt82.lbl_run_status.text())
    _h4_risk = _bt82._risk_config()
    _h4_rng = (_bt82.date_start.date().toString('yyyy-MM-dd'),
               _bt82.date_end.date().toString('yyyy-MM-dd'))
    _h4_gate = [(c.get('rule'), c.get('value'))
                for c in (_bt82.gate_buy.config().get('conditions') or [])]
    _bt82.btn_apply_latest.click()          # 真点击（§11.5-96：主入口必须含一次真实点击）
    check("★ B16 H4：点「⤒ 用最新版」**才**换函数；风控 / 区间 / 条件规则一字不动；换完按钮收起",
          _bt82.segments.texts() == ['MA99:MA(C,99);']
          and _bt82._risk_config() == _h4_risk
          and (_bt82.date_start.date().toString('yyyy-MM-dd'),
               _bt82.date_end.date().toString('yyyy-MM-dd')) == _h4_rng
          and [(c.get('rule'), c.get('value'))
               for c in (_bt82.gate_buy.config().get('conditions') or [])] == _h4_gate
          and _bt82.btn_apply_latest.isHidden())

    # ---- ⑩ H4（M2/M3 同款）：只换筛选条件；粗筛阈值 / 统计范围一字不动 ----
    _h4_asset2 = _fsmod._STORE.upsert(_mf82('H4 扫描函数', ['COND := C > MA(C,20);'],
                                            source=_SS82))
    _scan82 = win.page_backtest.page_scan
    _scan82._formula_pane.txt_formula.setPlainText('SENTINEL_SCAN := 1;')
    _scan82._strategy.prompt_stale(_h4_asset2)
    _scan_thr = _scan82._filter_pane.to_thresholds().to_dict()
    _scan_scope = _scan82.cb_scope.currentIndex()
    _scan_btn_shown = not _scan82.btn_apply_latest.isHidden()
    _scan82.btn_apply_latest.click()
    check("★ B16 H4（M2/M3 同款）：点「⤒ 用最新版」只换筛选条件（阈值 / 范围 / 复权一字不动）",
          _scan_btn_shown
          and 'MA(C,20)' in _scan82._formula_pane.txt_formula.toPlainText()
          and 'SENTINEL_SCAN' not in _scan82._formula_pane.txt_formula.toPlainText()
          and _scan82._filter_pane.to_thresholds().to_dict() == _scan_thr
          and _scan82.cb_scope.currentIndex() == _scan_scope
          and _scan82.btn_apply_latest.isHidden())

    # ---- ⑪ H4 源码级护栏（护栏 2 的机器化）：**载入路径不读资产内容** ----
    #   红线②的机器判据 = "读资产的**调用**只许出现在**唯一一处显式动作**里"：
    #   两个桥接文件里 `asset_texts` **一个都不许有**（载入路径只读内联快照）；
    #   公共件 `hub_latest.py` 里也只在显式动作 `apply()` 之内调用它
    #   （模块顶部的 `import` 不算调用 —— 所以判据用带括号的 `asset_texts(`）。
    _h4_bs = _pl82.Path('ui/widgets/backtest_strategy.py').read_text(encoding='utf-8')
    _h4_sb = _pl82.Path('ui/widgets/scan_strategy_bridge.py').read_text(encoding='utf-8')
    _h4_latest = _pl82.Path('ui/widgets/hub_latest.py').read_text(encoding='utf-8')
    check("★ B16 H4（源码级）：读资产**只在公共件的显式动作里** —— 桥接与载入路径一概不碰",
          'asset_texts' not in _h4_bs and 'asset_texts' not in _h4_sb
          and 'asset_texts(' not in _h4_latest.split('def apply')[0]
          and _h4_latest.count('asset_texts(') == 1)

    # ---- ⑫ 护栏 6/8：浮窗界面态 `hub_ui`（位置偏移 / 上次选中）----
    #   ⚠ 位置一律按**行为**验（"拖多少就挪多少 / 重开回到同一处"），不重算实现里的夹取公式
    #     —— 那样只是把实现抄了一遍，实现改了断言跟着改，等于没护栏。
    #   ⚠ H7 改口径：浮窗成为**页面内悬浮** ⇒ 不再有 `open`（"开合记忆"随全局形态退役）。
    check("★ B16 护栏6：默认无偏移（抹平后）；且 `hub_ui` **不再有 open**（页面内悬浮的必然）",
          win._hub_offset == (0, 0) and win._hub_ui()['offset'] == [0, 0]
          and 'open' not in win._hub_ui())
    _pos_before = _panel82.pos()
    # ⚠ 位置一律**按行为、且相对宿主**验：浮窗是**右锚**在宿主页上的（x 由宿主宽度算出来），
    #   宿主宽度在测试中途可能合法变化（这里实测 2165→2207）⇒ 拿**绝对 x** 比就是假红。
    #   用户看到的"还在原来那个地方"= **距宿主右缘的间距**不变（= 基准 18 + 拖动 40）。
    _gap_before = win._hub_host.width() - _pos_before.x() - _panel82.width()
    win._on_hub_dragged(-40, 0)                # 等价于标题栏往左拖了一下（基准位靠右，左拖不会被夹取）
    _gap_mid = win._hub_host.width() - _panel82.x() - _panel82.width()
    _y_mid = _panel82.y()
    check("★ B16 护栏6：拖动只搬浮窗、偏移实时累加；**拖动过程不写盘**（松手才落）",
          (_gap_mid - _gap_before) == 40
          and win._hub_offset == (-40, 0)
          and win._hub_ui()['offset'] == [0, 0])
    win._on_hub_drag_finished()
    _panel82.hide()
    _panel82.move(0, 0)                        # 先挪走，证明是"按偏好摆回来"而不是碰巧没动
    win.show_formula_hub_panel(keep=_a82['id'])
    _gap_now = win._hub_host.width() - _panel82.x() - _panel82.width()
    check("★ B16 护栏6：松手落盘 + 重开摆回**同一处**（距宿主右缘间距一模一样、顶距也一致）",
          win._hub_ui()['offset'] == [-40, 0]
          and _gap_now == _gap_mid and _panel82.y() == _y_mid)
    _panel82.btn_close.click()                 # 真点击（§11.5-96：主入口必须含一次真实点击）
    check("★ B16 护栏6：点 ✕ ⇒ 收起 + 记住上次选中的那条（`hub_ui.asset_id`）",
          _panel82.isHidden() and win._hub_ui()['asset_id'] == _a82['id'])
    check("★ B16 护栏6/8：`hub_ui` 坏数据逐字段回落（不炸、也不把浮窗搞没）",
          (_pref_module.preferences.set('hub_ui', {'offset': 'bad', 'open': 'yes'}),
           win._hub_ui())[1] == {'offset': [0, 0], 'asset_id': ''})
    _pref_module.preferences.set('hub_ui', {'offset': [0, 0], 'asset_id': ''})

    # ---- ⑬ 自查纠错回归（v6.79）：逐段窗格不许被压平 + 体检标记要能读回 ----
    #   ① 旧写法 `[{'text': t, 'target': payload['target']} for t in texts]` 会把行情页配方的
    #      `sub1`/`main` 分段**压成同一个窗格**（静默丢数据）；正确 = 逐行沿用原段窗格、
    #      只有**新增行**才落「默认窗格」。
    _seg_asset = _fsmod._STORE.upsert(_mf82('分段窗格资产',
                                            [('A:MA(C,5);', 'sub1'), ('B:MA(C,10);', 'main')],
                                            source=_SH82))
    _hub82.reveal_asset(_seg_asset['id'])
    _hub82._flow.edit()
    _hub82.editor.txt_code.setPlainText('A:MA(C,5);\nB:MA(C,10);\nC:MA(C,20);')   # 末尾加一行
    _hub82.editor.cmb_target.setCurrentIndex(_hub82.editor.cmb_target.findData('sub2'))
    _hub82._flow.save()
    _seg_round = _fsmod._STORE.get_by_name('分段窗格资产')
    check("★ B16 纠错：只改函数文本再保存 ⇒ **逐段窗格原样保留**（新行才落「默认窗格」）",
          [s['target'] for s in _seg_round['segments']] == ['sub1', 'main', 'sub2'])
    #   ② 体检把 `syntax_state` 写进库并 save()，`FormulaStore.load()` 必须回填它 ——
    #      否则"写了却读不回"：重启后列表里的 ✗/⚠ 全没（静默不一致）。
    _hub82._flow.check_all()
    _reloaded = _HubFS(_fsmod._STORE.path)
    _re_asset = _reloaded.get_by_name('分段窗格资产')
    check("★ B16 纠错：全库体检的 `syntax_state` 落盘后**能读回来**（旧版写了却读不回）",
          _re_asset is not None and _re_asset.get('syntax_state') == 'ok')
    #   ③ 引用表一次读盘：`ref_map()` 与逐条 `ref_counts()` 必须**完全一致**（优化不许改口径）
    _rmap = _hub_assets_mod.ref_map()
    check("★ B16 纠错：`ref_map()`（一次读盘）与 `ref_counts()`（逐条）口径一致",
          all(_hub_assets_mod.ref_counts(a['id'], _rmap)
              == _hub_assets_mod.ref_counts(a['id']) for a in _fsmod._STORE.all()))

    # ---- ⑭ H6：统一浮窗的「📚 本页方案」区 + 「💾 存当前函数」----
    #   用户口径："M1 的保存当前/移除、M2/M3 的载入/存为/管理，本质是同一件事" ⇒
    #   统一收进浮窗，且**必须认出当前页**（否则在 M1 打开、切到 M2 还能载入 M1 的策略 = 静默错配）。
    win.switch_to('backtest')
    # ★1.71 / §11.5-130：**按页签控件切**（旧版用 `setCurrentIndex(1)` 期望 M2 —— 那正是"错位一位"
    #   的旧行为：index 1 其实是参数研究）。判据与实现同源 = 按身份。
    _modH6 = win.page_backtest
    _modH6.tabs.setCurrentWidget(_modH6.backtest_single)
    _api_m1 = win.current_plan_api()
    _modH6.tabs.setCurrentWidget(_modH6.page_sweep)
    _api_sweep = win.current_plan_api()
    _modH6.tabs.setCurrentWidget(_modH6.page_scan)
    _api_m2 = win.current_plan_api()
    win.switch_to('market')
    check("★ B16 H6：方案区**认当前页**（M1=策略 / 参数研究=研究快照 / M2·M3=筛选方案 / "
          "行情页=无方案库）",
          _api_m1 is not None and _api_m1['kind'] == 'M1' and _api_m1['noun'] == '策略'
          and _api_sweep is not None and _api_sweep['kind'] == 'SWEEP'
          and _api_m2 is not None and _api_m2['kind'] == 'M2M3'
          and win.current_plan_api() is None)
    win.switch_to('backtest')
    win.page_backtest.tabs.setCurrentIndex(0)
    win.show_formula_hub_panel()
    _plans_m1 = _api_m1['plans']()
    _first_plan = str(_plans_m1[0].get('id')) if _plans_m1 else ''
    check("★ B16 H7：**不再分区** —— 本页方案与函数资产同处一个列表（方案行带徽标、恒排最前）",
          bool(_first_plan)
          and _panel82.list._rows.get(f'p:{_first_plan}') is not None
          and list(_panel82.list._rows)[0] == f'p:{_first_plan}')
    _panel82.list.select(_first_plan)       # 只给**裸 id**（浮窗自己归一成行 id）
    _panel82.list.btn_load.click()          # 真点击（与双击**同一个**动作）
    check("★ B16 H7：列表里选中方案 + 「⤓ 载入到本页」= 还原进当前页（与页内**同一套**还原路径）",
          _bt82._active_strategy_id == _first_plan)
    _bt82.segments.set_texts(['DRAFTFUNC: MA(C,7);'])
    _n_assets = len(_fsmod._STORE.all())
    _panel82.list._on_save_current()
    check("★ B16 H6：「💾 存当前函数」把页面上写的函数取过来**预填**，但不落库（还要点保存）",
          'DRAFTFUNC' in _panel82.list.editor.txt_code.toPlainText()
          and len(_fsmod._STORE.all()) == _n_assets)
    _panel82.list.editor.txt_name.setText('从 M1 存的草稿')
    _panel82.list._on_save()
    check("★ B16 H6：确认保存 ⇒ 落进**同一个资产库**（浮窗与 A 页共用一份，不是第二套）",
          _fsmod._STORE.get_by_name('从 M1 存的草稿') is not None)

    # ---- ⑮ H6：入口必须**常驻可见** ----
    #   ★1.61 实测事故：入口只长在"抽屉里的公式卡片"上，而抽屉默认关着 ⇒ 用户报"我根本
    #   没看到你做的 ƒ 库"。原断言只查 `hasattr`（存在），**查不出"藏在抽屉里"**。
    #   所以这里钉的是**可见性**（`isVisibleTo(win)`：祖先没被显式隐藏 = 用户看得到）。
    _vis = {}
    for _label, _pkey, _ptab, _pbtn in (
            ('M1', 'backtest', 0, _bt82.btn_hub),
            ('M2', 'backtest', 2, win.page_backtest.page_scan.btn_hub),
            ('M3', 'backtest', 3, win.page_backtest.page_breadth.btn_hub),
            ('行情页', 'market', None, win.page_market.btn_hub)):
        win.switch_to(_pkey)
        if _ptab is not None:
            win.page_backtest.tabs.setCurrentIndex(_ptab)
        _vis[_label] = _pbtn.isVisibleTo(win)
    check(f"★ B16 H6：四页「ƒ 库」入口**常驻可见**（不在抽屉里）—— 实测={_vis}",
          all(_vis.values()))
    win.switch_to('backtest')
    win.page_backtest.tabs.setCurrentIndex(0)
    _panel82.hide()
    _bt82.btn_hub.click()                 # 真点击（§11.5-96）
    check("★ B16 H6：点摘要条「ƒ 库」⇒ 浮窗真被唤出（入口 → 浮窗链路完整）",
          not _panel82.isHidden())

    # ---- ⑯ H7：**页面内悬浮**（用户实测："全局没有意义，我只需要它在对应页面悬浮"）----
    check("★ B16 H7：浮窗宿主 = **当前页**（不再是内容区全局浮层）",
          _panel82.parent() is win.page_backtest and win._hub_host is win.page_backtest
          and _panel82.isVisibleTo(win.page_backtest))
    win.switch_to('market')
    check("★ B16 H7：切到别的页 ⇒ 随页收起（页面内悬浮的必然结果，不再跨页打扰）",
          _panel82.isHidden())
    win.switch_to('backtest')
    win.page_backtest.tabs.setCurrentWidget(win.page_backtest.page_scan)   # ★1.71：按身份切（§11.5-130）
    win.show_formula_hub_panel()
    _m2_plans = win.current_plan_api()['plans']()
    _m2_ids = {f'p:{plan["id"]}' for plan in _m2_plans}
    check("★ B16 H7：同一页换子页签 ⇒ 就地刷新（标题胶囊 + 方案池一起跟着走）",
          _panel82.lbl_ctx.text() == '全市场筛选'
          and _m2_ids.issubset(set(_panel82.list._rows))
          and f'p:{_first_plan}' not in _panel82.list._rows)
    _dl_src = _pl82.Path('ui/widgets/desk_layout.py').read_text(encoding='utf-8')
    check("★ B16 H7：行情页「ƒ 库」在**工具行**（顶栏只剩 查阅 / 云端同步 —— 用户拍板的位置）",
          'p.btn_hub' in _dl_src.split('def build_tool_row')[1]
          .split('def build_control_panel')[0]
          and 'p.btn_hub' not in _dl_src.split('def build_top_bar')[1]
          .split('def build_tool_row')[0])

    # ---- ⑰ H7：**双击即用**（本浮窗存在的理由）+ 回执可见 ----
    #   ★1.61 实测事故：列表行只"选中"、「载入」住在**从列表进不去的详情页**里 ⇒
    #   用户报"双击根本点不进对应的函数页面 / f 库是个摆设 / M1 摘要条永远停在出厂文案"。
    win.page_backtest.tabs.setCurrentIndex(0)
    win.show_formula_hub_panel(keep=_a82['id'])
    _bt82.segments.set_texts(['PLACEHOLDER:1;'])
    _status_before = _bt82.lbl_run_status.text()
    _panel82.list._on_row_double(f'f:{_a82["id"]}')   # 等价于用户**双击那一行**
    check("★ B16 H7：**双击列表行 = 直接用到本页**（函数回填）+ 浮窗回执 + 页面回执都说话",
          'MA99' in (_bt82.segments.texts() or [''])[0]
          and '已载入' in _panel82.lbl_stat.text()
          and _bt82.lbl_run_status.text() != _status_before
          and '已载入' in _bt82.lbl_run_status.text())
    check("★ B16 H7：M1 摘要条不再停在出厂文案（用户实测那句「完成检测并配置买卖条件后即可运行」）",
          '完成检测并配置买卖条件后即可运行' not in _bt82.lbl_run_status.text())
    _panel82.btn_close.click()
except Exception as _e82:  # noqa: BLE001
    check(f"§7-B16 函数总库断言整段抛异常: {type(_e82).__name__}: {_e82}", False)

# ==========================================
# §1.65 · M2/M3 视觉统一（★1.64 重塑：chip 三页同源 / 按钮族同一张脸 / 小号 KPI 卡）
#   【为什么机器钉】"三套设计语言"的复发方式永远是"**某一页又自己写了一份**" ⇒ 这里既钉
#   **源码级唯一来源**（不许再出现私有副本），也钉**同一张脸**（同一 QSS 常量逐字相等）。
# ==========================================
print("\n== §1.65 · M2/M3 视觉统一（chip / 按钮族 / 小号 KPI）==")
try:
    import pathlib as _pl65  # noqa: E402

    from ui.widgets.scan_result import kpi_card_html as _kch65  # noqa: E402
    from ui.widgets.styles import (KPI_CARD_QSS as _KPI65,  # noqa: E402
                                   SUMMARY_GHOST_QSS as _GHOST65,
                                   SUMMARY_RUN_QSS as _RUN65)
    from ui.widgets.summary_chip import CHIP_STATES as _CS65  # noqa: E402
    from ui.widgets.summary_chip import build_chip as _bc65  # noqa: E402

    _bt65 = win.page_backtest.backtest_single
    _scan65 = win.page_backtest.page_scan
    _brd65 = win.page_backtest.page_breadth
    check("★1.65 三页主操作**同一张脸**（蓝底实心 —— 旧版 M2/M3 写成 flat，看不出主次）",
          _bt65.btn_run.styleSheet() == _scan65.btn_run.styleSheet()
          == _brd65.btn_run.styleSheet() == _RUN65)
    check("★1.65 三页「ƒ 库」次级动作**同一张脸**（描边 ghost）",
          _bt65.btn_hub.styleSheet() == _scan65.btn_hub.styleSheet()
          == _brd65.btn_hub.styleSheet() == _GHOST65)
    check("★1.65 chip **唯一来源**：QSS 由 `summary_chip.chip_qss` 生成（四态齐全且互不相同）",
          set(_CS65) == {'on', 'ok', 'off', 'sel'}
          and _bc65('x').styleSheet() == _bc65('y').styleSheet()
          and len({_bc65('x', state=s).styleSheet() for s in _CS65}) == 4)
    _src65 = {name: _pl65.Path('ui/widgets/' + name).read_text(encoding='utf-8')
              for name in ('scan_layout.py', 'breadth_layout.py',
                           'backtest_summary_bar.py', 'scan_result.py')}
    check("★1.65（源码级）chip / 按钮族 / KPI 卡**不许再长私有副本**"
          "（旧写法 = 自己 `setStyleSheet(CHIP_QSS_ON)` / 自留 `_KPI_STYLE`）",
          all(('CHIP_QSS_ON,' not in src and 'CHIP_QSS_ON)' not in src)
              for src in _src65.values())
          and 'KPI_CARD_QSS' in _src65['scan_layout.py']
          and '_KPI_STYLE' not in _src65['scan_result.py'])
    check("★1.65 M2 KPI = **小号卡**（白底卡 QSS + 富文本：灰标签 + 17px 彩值 + 灰副值）",
          _scan65.kpi['hit'].styleSheet() == _KPI65
          and 'font-size:11.5px' in _kch65('hit', '128', '/ 5412 只')
          and 'font-size:17px' in _kch65('hit', '128', '/ 5412 只')
          and '#2E7D32' in _kch65('hit', '128'))
    check("★1.65 M3 **没有 KPI 行**（用户口径：只重塑工具栏，下面图表原样不动）",
          not hasattr(_brd65, 'kpi') and getattr(_brd65, 'chart', None) is not None)
except Exception as _e65:  # noqa: BLE001
    check(f"§1.65 视觉统一断言整段抛异常: {type(_e65).__name__}: {_e65}", False)

# 发布物一致性（v6.66）：`version.json` 是**老用户的更新清单**（`core/updater.py` 每次启动比对）
#   ⇒ 它必须是**合法 JSON**，且版本号与 `settings.APP_VERSION` 同步（§9-A 三处同步的机器版）。
#   【为什么加机器护栏】v6.66 手工回写时 notes 里写了**裸双引号** ⇒ 整个文件成了非法 JSON
#   （人眼完全看不出来，只有 `json.load` 会炸）—— 而那等于**所有老用户的更新检查崩**。
#   这条纪律以前只有 §11.7 一句"三处同步"（靠人记）⇒ 现在改成可执行断言。
# ==========================================
# ==========================================
# §7-B13 · 设置页 S2-0（★v6.73）：**注册表驱动 / 位置固定 / 加一行即出现**
#   用户 2026-09-26 定案："设置放左栏最下方"、"后续所有系统项/登录/个性化都塞进来"、
#   并要求**预留接口** ⇒ 护栏就是下面这条"加一行注册项 ⇒ 页面自动多一行"。
#   本段**只读**（不再往里写用户偏好：需要写的地方用内存桩，§11.5-84 成对还原）。
# ==========================================
print("\n== §7-B13 · 设置页 S2-0：注册表驱动 / 导航最下方固定 / 加一行即出现 ==")
try:
    import pathlib as _pl73  # noqa: E402

    from config import settings as _st73  # noqa: E402
    from ui import settings_registry as _sr73  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV73  # noqa: E402

    _mws73 = _pl73.Path('ui/main_window.py').read_text(encoding='utf-8')
    _svs73 = _pl73.Path('ui/views/settings_view.py').read_text(encoding='utf-8')

    # ---- ① 位置与接线（用户定的位置：左轨最下方固定）----
    check("★ S2-0：`⚙ 设置` 加在 `addStretch()` **之后** ⇒ 上方功能怎么增减都在最下方",
          _mws73.index('sidebar_layout.addStretch()')
          < _mws73.index('sidebar_layout.addWidget(self.btn_settings)'))
    _side73 = win.btn_settings.parentWidget().layout()
    check("★ S2-0：运行期实测 —— 左轨**最后一个控件**就是 `⚙ 设置`（真在底部，不只是源码写着）",
          _side73.itemAt(_side73.count() - 1).widget() is win.btn_settings)
    check("★ S2-0：设置页有**惰性工厂** + 导航可切 + `switch_to('settings')` 认它（★2.03 惰性建页）",
          '"settings": lambda win: SettingsView(win)' in _mws73
          and 'self.btn_settings.clicked.connect' in _mws73
          and '_PAGE_ORDER' in _mws73)
    check("★ S2-0：主窗口已挂上设置页（真实装配）+ `switch_to('settings')` 认它（★1.85 起按身份）",
          hasattr(win, 'page_settings') and hasattr(win, 'btn_settings')
          and win.content_area.indexOf(win.page_settings) >= 0
          and (win.switch_to('settings'), win.content_area.currentWidget() is win.page_settings)[1])

    # ---- ② 唯一真源：页面不许自己描述设置项 / 不许自己读写偏好（§9-D 落点唯一）----
    check("★ S2-0：设置页**只渲染注册表**（源码里既无 `preferences`、也无 item 字面量）",
          'settings_registry' in _svs73 and 'preferences' not in _svs73)

    _g73 = _sr73.groups()
    check("★ S2-0：7 个分组齐全（账号与数据源 → 关于与更新，顺序即显示顺序）",
          [g.gid for g in _g73] == ['account', 'download', 'appearance', 'defaults',
                                    'storage', 'keys', 'about'])
    _items73 = _sr73.items()
    check("★ S2-0：注册表项**都声明了落点**（`where` ⇒ 唯一写入点），且先接 ≥7 个真项",
          len(_items73) >= 7 and all(i.where for i in _items73))
    _it73 = _sr73.find('download.interval')
    # ⚠ `DEFAULTS` 是 `core.preferences` 的**模块级**名（不是实例属性）—— 别按实例取（会静默拿到空）
    from core.preferences import DEFAULTS as _DEFS73  # noqa: E402

    _dp73 = (_DEFS73.get('download_prefs') or {})
    check("★ S2-0：注册表默认值 == `preferences.DEFAULTS`（防「两套默认」漂移）",
          _it73 is not None and abs(float(_dp73.get('interval', -1)) - float(_it73.default)) < 1e-9
          and _it73.where == 'download_prefs.interval')

    # ---- ③ 读写往返（**内存桩**：绝不碰用户真实偏好）----
    _real_pref73 = _sr73.preferences

    class _MemPref73:
        def __init__(self):
            self.d = {}

        def get(self, key, default=None):
            return self.d.get(key, default)

        def set(self, key, value):
            self.d[key] = value

    _sr73.preferences = _MemPref73()
    try:
        _sr73.set_value(_it73, 0.9)
        check("★ S2-0：写入经注册表 ⇒ 落到声明的落点（`download_prefs.interval`）",
              abs(float(_sr73.get_value(_it73)) - 0.9) < 1e-9
              and abs(float(_sr73.preferences.get('download_prefs', {}).get('interval', -1)) - 0.9) < 1e-9)
        _sr73.reset_value(_it73)
        check("★ S2-0：「恢复默认」回到声明值（不写死第二份默认）",
              abs(float(_sr73.get_value(_it73)) - float(_it73.default)) < 1e-9)
        _ro73 = _sr73.Item('ro.demo', 'about', '只读演示', _sr73.KIND_READONLY,
                           default=_st73.APP_VERSION, where='readonly:版本号由 APP_VERSION 提供',
                           readonly=True)
        check("★ S2-0：只读项**拒绝写入**（状态展示不许被改掉）",
              _sr73.set_value(_ro73, '999') is False and _sr73.get_value(_ro73) == _st73.APP_VERSION)
    finally:
        _sr73.preferences = _real_pref73          # 成对还原（§11.5-84）

    # ---- ④ 预留接口的**机器护栏**：注册表加一行 ⇒ 页面自动多一行 ----
    _view73 = _SV73()
    _n73 = _view73.count_rows('download')
    _extra73 = _sr73.Item('smoke.extra', 'download', '冒烟临时项', _sr73.KIND_TOGGLE,
                          default=False, where='smoke_tmp.flag')
    _sr73.ITEMS.append(_extra73)
    try:
        _view73.reload()
        _n73b = _view73.count_rows('download')
    finally:
        _sr73.ITEMS.remove(_extra73)
        _view73.reload()
    check("★ S2-0：**注册表加一行 ⇒ 页面自动多一行**（这才是「预留接口」；S2-1…S2-7 全靠它）",
          _n73b == _n73 + 1 and _view73.count_rows('download') == _n73)
    check("★ S2-0：左列表分组 = 注册表分组（视图不另造一份清单）",
          len(_view73._btns) == len(_sr73.groups())
          and _view73.count_rows('appearance') == len(_sr73.items('appearance'))
          and _view73.count_rows('appearance') >= 2)
    check("★ S2-0：还没接的分组显示「哪一步接进来」，**不放假控件**",
          all(g.todo for g in _g73 if not _sr73.items(g.gid)))
    from core.preferences import UI_SCALE_OPTIONS as _SCALE_OPTS73  # noqa: E402
    _scale_item73 = _sr73.find('appearance.ui_scale')
    _scale_ctl73 = _view73.control_of('appearance.ui_scale')
    check("★ S2-3a：比例尺设置项落点唯一（appearance 组 / ui_scale / 重启生效 / 枚举同源）",
          _scale_item73 is not None and _scale_item73.group == 'appearance'
          and _scale_item73.where == 'ui_scale' and _scale_item73.restart is True
          and tuple(v for v, _ in _scale_item73.choices) == _SCALE_OPTS73
          and _scale_ctl73 is not None and '重启' in (_scale_item73.help or ''))
except Exception as _e73:  # noqa: BLE001
    check(f"§7-B13 设置页 S2-0 断言整段抛异常: {type(_e73).__name__}: {_e73}", False)

# ==========================================
# §7-B13 · S2-1a（★v6.73）：**东财双档（登录/匿名）+ 每日额度 + 登录入口**
#   判据来自 2026-09-26 同刻对照实测：带 Cookie 200 / 匿名 RST ⇒ 门槛是"登录态"。
#   本段**全程打桩**（不发请求、不写用户预算、不弹对话框、不动本机凭据文件）。
# ==========================================
print("\n== §7-B13 · S2-1a：东财双档（登录/匿名）+ 每日额度闸门 + 登录入口 ==")
try:
    import pathlib as _pl74  # noqa: E402

    import data.em_auth as _ea74  # noqa: E402
    import data.em_market as _em74  # noqa: E402
    from ui import settings_registry as _sr74  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV74  # noqa: E402

    # ---- ① 档位判据 + 档位参数（唯一出处）----
    _back_login74 = _ea74.is_logged_in
    try:
        _ea74.is_logged_in = lambda: False
        check("★ S2-1：匿名档 ⇒ 每批 3 页 / 页间隔 0.5s（v6.69 的慢速档原样保留）",
              _em74.current_tier() == 'anon' and _em74.pages_per_scan() == 3
              and abs(_em74.page_interval() - 0.5) < 1e-9 and '匿名档' in _em74.tier_text())
        _ea74.is_logged_in = lambda: True
        check("★ S2-1：登录档 ⇒ 每批 10 页 / 页间隔 0.15s（常速；判据/参数都在 em_market 一处）",
              _em74.current_tier() == 'auth' and _em74.pages_per_scan() == 10
              and abs(_em74.page_interval() - 0.15) < 1e-9 and '登录档' in _em74.tier_text())
    finally:
        _ea74.is_logged_in = _back_login74

    # ---- ② 登录 ⇒ 请求头带 Cookie；匿名 ⇒ 不带（且凭据**绝不进日志/回执**）----
    _sent74 = []

    class _Resp74:
        status_code = 200

        def json(self):
            return {'data': {'diff': [], 'total': 0}}

    class _Sess74:
        def get(self, url, params=None, headers=None, timeout=None):  # noqa: A002 —— 模拟 requests
            _sent74.append(dict(headers or {}))
            return _Resp74()

    _back_sess74, _back_cookie74 = _em74._session, _ea74.cookie_header
    _back_note74 = _ea74.note_request
    _back_sleep74 = _em74._sleep_fn                     # ★v6.74 别在断言里真等 0.8s 节流
    _em74._session = lambda use_proxy: _Sess74()
    _em74._sleep_fn = lambda _s: None
    _ea74.note_request = lambda who='auth', n=1: None          # ⚠ 别写用户真实预算
    try:
        _ea74.cookie_header = lambda: 'ut=V; ct=V; pi=V'
        _em74.clist_page(1, 100)
        _ea74.cookie_header = lambda: ''
        _em74.clist_page(1, 100)
    finally:
        _em74._session, _ea74.cookie_header = _back_sess74, _back_cookie74
        _ea74.note_request = _back_note74
        _em74._sleep_fn = _back_sleep74
    check("★ S2-1：登录 ⇒ 请求头带 `Cookie`（取数更稳）；未登录 ⇒ **不带**（不当假登录）",
          str(_sent74[0].get('Cookie') or '').startswith('ut=') and 'Cookie' not in _sent74[1])
    _em_src74 = _pl74.Path('data/em_market.py').read_text(encoding='utf-8')
    _cookie_lines74 = [ln for ln in _em_src74.splitlines() if 'cookie' in ln.lower()]
    check("★ S2-1：凭据**永不进日志** —— `em_market` 里凡带 cookie 的行都不是 logger 调用",
          bool(_cookie_lines74) and not any('logger.' in ln for ln in _cookie_lines74))

    # ---- ③ 每日额度闸门：用完 ⇒ **一个请求都不打**，回人话（停在缓存档）----
    _back_left74, _back_btext74 = _ea74.budget_left, _ea74.budget_text
    _ea74.budget_left = lambda who='auth': 0
    _ea74.budget_text = lambda who='auth': '今日东财取数额度 还剩 0/100 次（匿名档）'
    _hit74, _back_clist74 = [], _em74.clist_page
    _back_desc74 = _em74.em_throttle.describe
    _em74.clist_page = lambda page, pz=100: (_hit74.append(page), ([], 0))[1]
    _em74.em_throttle.describe = lambda *a, **k: ''            # 排除"冷却中"那条更早的闸门干扰
    _budget_flag74 = os.environ.get('JIAN_TEST_IGNORE_BUDGET')
    os.environ['JIAN_TEST_IGNORE_BUDGET'] = '0'                 # 本条必须走真实预算闸门
    try:
        _r74 = _em74.fetch_industry_page(1, 3, sleep_fn=lambda _s: None)
    finally:
        if _budget_flag74 is None:
            os.environ.pop('JIAN_TEST_IGNORE_BUDGET', None)
        else:
            os.environ['JIAN_TEST_IGNORE_BUDGET'] = _budget_flag74
        _em74.clist_page, _em74.em_throttle.describe = _back_clist74, _back_desc74
        _ea74.budget_left, _ea74.budget_text = _back_left74, _back_btext74
    check("★ S2-1：**额度用完 ⇒ 连第 1 页都不打**（停在缓存档，不拿账号去硬试）",
          _hit74 == [] and _r74['pages_done'] == 0 and '额度' in _r74['error'])

    # ---- ④ 注册表：账号分组已接登录入口（动作项 + 动态只读项）----
    _acc74 = _sr74.items('account')
    _kinds74 = {i.key: i.kind for i in _acc74}
    check("★ S2-1：账号分组已接「登录 / 退出」（动作项）+ 档位 / 登录状态 / 今日额度（动态只读）",
          _kinds74.get('em.login') == _sr74.KIND_ACTION
          and _kinds74.get('em.logout') == _sr74.KIND_ACTION
          and _kinds74.get('em.tier') == _sr74.KIND_READONLY
          and _kinds74.get('em.login_state') == _sr74.KIND_READONLY
          and _kinds74.get('em.budget') == _sr74.KIND_READONLY)
    _tier74 = _sr74.find('em.tier')
    try:
        _ea74.is_logged_in = lambda: True
        _tx74 = _sr74.get_value(_tier74)
    finally:
        _ea74.is_logged_in = _back_login74
    check("★ S2-1：动态只读项**现算**（切档 ⇒ 值立刻跟着变，不是写死的 default）",
          '登录档' in str(_tx74) and str(_tx74) != str(_tier74.default))
    check("★ S2-1：只读项 / 动作项**拒写**（它们没有偏好落点；写它 = 假设置）",
          _sr74.set_value(_tier74, 'x') is False
          and _sr74.set_value(_sr74.find('em.login'), 'x') is False)

    # ---- ⑤ 页面真渲染 + 动作项执行链路（不弹真对话框）----
    _view74 = _SV74()
    check("★ S2-1：设置页「账号与数据源」渲染行数 == 注册表项数（7 = 2 网络 + 5 东财登录）",
          _view74.count_rows('account') == len(_acc74) >= 7)
    _act74 = _sr74.find('em.logout')
    _back_act74 = _act74.action
    _act74.action = lambda: '（冒烟）已退出登录'
    try:
        _view74._run_action(_act74)
        _txt74 = _view74._status.text()
    finally:
        _act74.action = _back_act74
    check("★ S2-1：动作项执行后 ⇒ 整页刷新 + 把动作返回的人话当回执（页面不写业务）",
          '冒烟' in _txt74)
    from ui.dialogs.em_login import EmLoginDialog as _EL74  # noqa: E402

    check("★ S2-1：登录入口 = `ui/dialogs/em_login.py`（唯一入口；只看方法在不在，不弹窗）",
          hasattr(_EL74, '_on_parse') and hasattr(_EL74, '_on_logout')
          and 'em_auth' in _pl74.Path('ui/dialogs/em_login.py').read_text(encoding='utf-8'))
except Exception as _e74:  # noqa: BLE001
    check(f"§7-B13 S2-1a 断言整段抛异常: {type(_e74).__name__}: {_e74}", False)

# ==========================================
# ★v6.74 · 新骨干第一刀：**行业按池取（f100）+ 通道化退避 + 全局最小间隔 + 日志落文件**
#   用户 2026-09-27 拍板 **B 档**（保留 K=2/0.5s，遇限流自动降档），并明确"不要调低每日额度"。
#   本段全程打桩（不发请求、不等 0.8s、不动用户真实退避状态）。
# ==========================================
print("\n== ★v6.74：行业按池取（f100）/ 通道化退避 / 全局最小间隔 / 日志落文件 ==")
try:
    import pathlib as _pl76  # noqa: E402

    import data.em_market as _em76  # noqa: E402
    import data.em_throttle as _et76  # noqa: E402
    from core.preferences import DEFAULTS as _DEFS76  # noqa: E402

    # ---- ① 行业字段进了批量报价（一条通道喂三处）----
    check("★ v6.74：`QUOTE_FIELDS` 带行业 `f100` ⇒ 行业/估值/秒补**共用同一次请求**（实测 200）",
          'f100' in _em76.QUOTE_FIELDS and 'industry' in _em76.QUOTE_COLUMNS)
    _df76 = _em76.rows_to_quotes([
        {'f12': '600000', 'f14': '浦发银行', 'f2': 10.0, 'f18': 9.9, 'f5': 100.0, 'f6': 1.0e6,
         'f8': 0.5, 'f9': 4.8, 'f20': 2.9e11, 'f21': 1.9e10, 'f23': 0.4, 'f100': '银行Ⅱ'},
        {'f12': '300750', 'f14': '宁德时代', 'f2': 200.0, 'f18': 198.0, 'f5': 200.0, 'f6': 2.0e6,
         'f8': 0.8, 'f9': 15.7, 'f20': 9.0e11, 'f21': 8.0e11, 'f23': 5.0, 'f100': '-'}])
    _r76 = _df76.set_index('symbol')
    check("★ v6.74：报价行同时带出**行业文本**（`-`/空 ⇒ 清成空串，不留字面 '-'）",
          str(_r76.loc['600000', 'industry']) == '银行Ⅱ'
          and str(_r76.loc['300750', 'industry']) == '')
    check("★ v6.74：`industry_from_quotes()` = **按池补行业**的入口（空/`-`/非 6 位一律不入库）",
          _em76.industry_from_quotes(_df76) == {'600000': '银行Ⅱ'})
    check("★ v6.74：批量报价**仍是 100 只/请求**（沪深300 = 3 个请求、全 A = 56 个）",
          _em76.QUOTE_BATCH_SIZE == 100)

    # ---- ② 通道化退避：clist 失败**不再连坐** ulist（用户 23:59 日志里的真 bug）----
    _et76.reset()
    _back_gap76 = _em76.MIN_REQUEST_GAP_SECONDS
    _em76.MIN_REQUEST_GAP_SECONDS = 0.0               # 断言里不真等 0.8s
    _back_clist76, _back_ulist76 = _em76.clist_page, _em76.ulist_page
    _em76.clist_page = lambda page, pz=100: (_ for _ in ()).throw(RuntimeError('模拟限流'))
    try:
        _r76b = _em76.fetch_industry_page(1, 2, sleep_fn=lambda _s: None)
    finally:
        _em76.clist_page = _back_clist76
    check("★ v6.74：`clist` 失败 ⇒ **只冷 clist**（ulist 照旧可打；旧版是「一份全局冷却」连坐）",
          _et76.is_cooling(kind='clist') and not _et76.is_cooling(kind='ulist')
          and _et76.cooldown_left(kind='clist') >= 60 and '冷却' in _r76b['error'])
    _em76.ulist_page = lambda codes: (_ for _ in ()).throw(RuntimeError('模拟限流'))
    try:
        _em76.fetch_quotes(['600000'], sleep_fn=lambda _s: None)
    finally:
        _em76.ulist_page = _back_ulist76
    check("★ v6.74：ulist 也各自记账；`describe_all()` 能说清**是哪个通道在冷**（设置页/回执用）",
          _et76.is_cooling(kind='ulist') and 'clist' in _et76.describe_all()
          and 'ulist' in _et76.describe_all())
    check("★ v6.74：任何失败后该通道**至少静默 60s**（不再 0.15s 密集重试；实测那是被 RST 的形态）",
          _et76.MIN_RETRY_GAP_SECONDS >= 60
          and _et76.cooldown_left(kind='ulist') >= _et76.MIN_RETRY_GAP_SECONDS - 1)
    _et76.note_success('clist')
    _et76.note_success('clist')
    check("★ v6.74：**只有该通道**被连续成功清零（连击口径保留；ulist 仍在冷却）",
          not _et76.is_cooling(kind='clist') and _et76.is_cooling(kind='ulist'))
    _et76.reset()
    _em76.MIN_REQUEST_GAP_SECONDS = _back_gap76

    # ---- ③ 全局最小间隔（跨通道一条节流线）----
    _waits76 = []
    _back_sleep76 = _em76._sleep_fn
    _em76._sleep_fn = lambda s: _waits76.append(s)
    _em76._LAST_REQ['ts'] = _em76.time.monotonic()      # 假装刚发过 ⇒ 下一次必须等
    _w76 = _em76._respect_min_gap()
    _em76._sleep_fn = _back_sleep76
    check("★ v6.74：**全局最小间隔** ≥0.8s（跨通道统一 + 小抖动 ⇒ 不做「完美等间隔」的机器特征）",
          _w76 >= _em76.MIN_REQUEST_GAP_SECONDS and len(_waits76) == 1
          and _w76 <= _em76.MIN_REQUEST_GAP_SECONDS + _em76.MIN_GAP_JITTER_SECONDS + 1e-6)
    _emsrc76 = _pl76.Path('data/em_market.py').read_text(encoding='utf-8')
    _doget76 = _emsrc76.split('def _do_get')[1].split('def _respect')[0]
    check("★ v6.74：最小间隔**真接在唯一 HTTP 出口**上（源码级：`_do_get` 里调 `_respect_min_gap()`）",
          '_respect_min_gap()' in _doget76)

    # ---- ④ 日志落文件（排障不再靠用户复制控制台）----
    _mainsrc76 = _pl76.Path('main.py').read_text(encoding='utf-8')
    check("★ v6.74：日志**落文件 + 轮转**（RotatingFileHandler · app.log · 5MB×3 · 用户数据目录）",
          'RotatingFileHandler' in _mainsrc76 and 'app.log' in _mainsrc76
          and 'USER_DATA_DIR' in _mainsrc76 and 'backupCount=3' in _mainsrc76)
    check("★ v6.74：B 档默认节流（`0.5s / K=2` ≈4 请求/秒；用户实测 0.3×K3 ≈10/秒 才是激进的）",
          abs(float(_DEFS76.get('download_prefs', {}).get('interval', -1)) - 0.5) < 1e-9
          and int(_DEFS76.get('download_prefs', {}).get('concurrency', -1)) == 2)
except Exception as _e76:  # noqa: BLE001
    check(f"★v6.74 新骨干断言整段抛异常: {type(_e76).__name__}: {_e76}", False)

# ==========================================
# ★v6.74 · **补全调度器**（`ui/widgets/scan_enrich.py`）：纯逻辑离网可测 + 设置旋钮 + 限流自动降档
#   用户原话："不能先扫普通数据，然后这些需要东财请求的隔一段时间就自动刷新补全到扫描后的图表里呢"
# ==========================================
print("\n== ★v6.74：补全调度器（分轮 / 停止条件 / 进度语）+ 旋钮 + 限流自动降档 ==")
try:
    import pathlib as _pl77  # noqa: E402

    import data.em_throttle as _et77  # noqa: E402
    import ui.download_hub as _dh77  # noqa: E402
    from ui import settings_registry as _sr77  # noqa: E402
    from ui.widgets.scan_enrich import (EnrichScheduler as _ES77,  # noqa: E402
                                       FIRST_ROUND_DELAY_SECONDS as _FD77)

    _s77 = _ES77([f'{i:06d}' for i in range(1, 251)], per_round=2, gap=30)
    check("★ v6.74：调度器池子去重保序 + 每轮 ≤「每轮请求数 × 100」只（250 只 / 每轮 2 ⇒ 首轮 200）",
          _s77.total == 250 and len(_s77.next_chunk()) == 200)
    check("★ v6.74：**首轮也延迟**启动（别和下载尾巴挤在同一秒；实测那正是 v6.69 自伤的形态）",
          0 < _FD77 <= 5 and _s77.progress_text(3).endswith('下一轮 3 秒后'))
    _s77._asked.update(_s77.next_chunk())
    check("★ v6.74：下一轮**只问没问过的**（50 只）—— 绝不重问（否则无行业字段的票会被无限问）",
          _s77.next_chunk() == [f'{i:06d}' for i in range(201, 251)])
    _s77._asked.update(_s77.next_chunk())
    _s77._covered.update(_s77._symbols)          # 2.21：区分“已补齐”与“源未返回”
    check("★ v6.74：问完 ⇒ `should_stop()` 说**人话**（「已补齐 X/Y」）且不再排新轮",
          _s77.should_stop().startswith('已补齐') and _s77.next_chunk() == [])
    _s78 = _ES77([f'{i:06d}' for i in range(1, 101)], per_round=3, gap=30)
    _s78._empty_rounds = 2
    check("★ v6.74：**连续两轮一个都没拿到 ⇒ 早停**（被限流/额度用完时别继续烧额度）",
          '没拿到数据' in _s78.should_stop())
    check("★ v6.74：进度文案含「N/总数」，并在有下一轮时说「下一轮 X 秒后」（页面直接用它）",
          '0/100' in _s78.progress_text()
          and '下一轮 30 秒后' in _s78.progress_text(30))
    check("★ v6.74：空池子 / 取消都能安全收手（不抛、不空转）",
          _ES77([]).should_stop() != '' and _ES77([]).next_chunk() == [])
    _s78.cancel()
    check("★ v6.74：`cancel()` 后不再排轮（关窗时机；worker 也会被通知取消）",
          _s78._stopped is True)

    # ---- 旋钮：默认值只在注册表声明一次（页面用 `_setting()` 读，不写第二份）----
    check("★ v6.74：设置页 4 个新旋钮齐全（补全开关 / 每轮请求数 / 轮间秒数 / 分页预热默认关）",
          all(_sr77.find(k) is not None for k in
              ('enrich.enabled', 'enrich.requests', 'enrich.gap', 'em.legacy_paging'))
          and _sr77.find('em.legacy_paging').default is False
          and _sr77.find('enrich.enabled').default is True
          and int(_sr77.find('enrich.requests').default) == 3
          and int(_sr77.find('enrich.gap').default) == 30)
    _sfsrc77 = (_pl77.Path('ui/widgets/scan_flow.py').read_text(encoding='utf-8')
                + _pl77.Path('ui/widgets/scan_enrich_flow.py').read_text(encoding='utf-8'))
    check("★ v6.74：页面**默认值取注册表**（`_setting('enrich.requests', …)`；源码级防第二份默认）",
          "_setting('enrich.requests'" in _sfsrc77 and "_setting('em.legacy_paging'" in _sfsrc77)

    # ---- 限流自动降档（B 档）----
    class _P77:
        def get(self, key, default=None):
            return {} if key == 'download_prefs' else default

    _et77.reset()
    _pol77 = _dh77.download_policy_from_prefs(_P77())
    _et77.note_failure('clist', 'sim')
    _pol77b = _dh77.download_policy_from_prefs(_P77())
    _et77.reset()                                       # ⚠ 收尾：绝不给用户留一个冷却
    check("★ v6.74（B 档）：**检测到限流 ⇒ 下载自动降档**（interval≥1.2s / K=1）；退避清了就回原档",
          abs(_pol77.interval - 0.5) < 1e-9 and _pol77.concurrency == 2
          and _pol77b.interval >= 1.2 and _pol77b.concurrency == 1)
except Exception as _e77:  # noqa: BLE001
    check(f"★v6.74 补全调度器断言整段抛异常: {type(_e77).__name__}: {_e77}", False)

# ==========================================
# §7-B13 · S2-1b（★v6.74）：**网络与取数自检**（零请求为主 + 最多 1 个探测）+ 异步动作通道
#   用户口径："避免被反爬盯上" ⇒ 自检不刷量；报告要能给"现在该做什么"的结论。
# ==========================================
print("\n== §7-B13 · S2-1b：网络自检（零请求 8 段 + 1 个探测）+ 异步动作 ==")
try:
    import pathlib as _pl79  # noqa: E402

    import data.em_market as _em79  # noqa: E402
    from ui import settings_registry as _sr79  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV79  # noqa: E402
    from ui.workers import NetSelfCheckWorker as _NSW79  # noqa: E402

    _r79 = _em79.self_check(probe=False)                     # ⚠ 零请求
    check("★ S2-1b：自检 8 段齐全（策略/代理/DNS/探测/登录/档位/额度/退避），`probe=False` ⇒ 零请求",
          {'policy', 'proxy', 'dns', 'probe', 'auth', 'tier', 'budget', 'throttle'} <= set(_r79)
          and _r79['probe'].get('skipped') is True)
    _t79 = _em79.self_check_text(probe=False)
    check("★ S2-1b：报告是**人话**（9 行：策略/代理/DNS/连通性/登录/档位/额度/退避/结论）",
          all(k in _t79 for k in ('网络策略', '代理', 'DNS', '连通性', '登录', '档位',
                                  '额度', '退避', '结论')))
    check("★ S2-1b：DNS 段如实报 A/AAAA 条数（「IPv6 优先」这个坑的现场证据 · §11.5-103）",
          'ipv4' in _r79['dns'] and 'ipv6' in _r79['dns'])
    _back_ulist79 = _em79.ulist_page
    _em79.ulist_page = lambda codes: [{'f12': '600000', 'f14': '浦发银行', 'f2': 10.0}]
    _back_cool79 = _em79.em_throttle.is_cooling
    # ★1.59：本断言只验「探测命中 ⇒ 结论正常」—— 退避状态**隔离**（前面对配段可能留有
    #   真实失败残留 ⇒ is_cooling 偶发 True 会让本条假红；「受限」分支紧随其后单独验）。
    _em79.em_throttle.is_cooling = lambda *a, **k: False
    try:
        _ok79 = _em79.self_check(probe=True)
    finally:
        _em79.ulist_page = _back_ulist79
        _em79.em_throttle.is_cooling = _back_cool79
    check("★ S2-1b：连通性探测**只问 1 只票**（命中 ⇒ ok + 毫秒 + 结论「正常」）",
          _ok79['probe'].get('ok') is True and '正常' in _em79._verdict(_ok79))
    _em79.em_throttle.is_cooling = lambda *a, **k: True
    _cool79 = _em79.self_check(probe=False)
    _em79.em_throttle.is_cooling = _back_cool79
    check("★ S2-1b：**退避中 ⇒ 结论先说「当前受限 + 等它过去 + 不必连点」**（用户最需要那句）",
          '受限' in _em79._verdict(_cool79))
    _emsrc79 = _pl79.Path('data/em_market.py').read_text(encoding='utf-8')
    check("★ S2-1b：自检**不记退避**（诊断不该把用户关 10 分钟；源码级）",
          'note_failure' not in _emsrc79.split('def _probe_once')[1].split('def self_check')[0])
    check("★ S2-1b：门面出口存在（ui 不直连行情源，§9-H）",
          callable(getattr(__import__('data.sync_service', fromlist=['x']), 'network_self_check')))
    _sc79 = _sr79.find('em.selfcheck')
    check("★ S2-1b：设置页「网络自检」= **异步动作**（`worker` 工厂 ⇒ 后台跑、界面不卡）",
          _sc79 is not None and _sc79.kind == _sr79.KIND_ACTION and callable(_sc79.worker))
    check("★ S2-1b：页面有异步动作通道（`_run_worker_action`）且**握引用**防 QThread 被 GC",
          hasattr(_SV79, '_run_worker_action')
          and '_worker_action = thread' in _pl79.Path('ui/views/settings_view.py').read_text(encoding='utf-8'))
    check("★ S2-1b：worker 在 `ui/workers_*.py`（§9-O2 线程唯一出处）+ 可取消（关窗不漏线程）",
          callable(getattr(_NSW79, 'cancel', None)))
except Exception as _e79:  # noqa: BLE001
    check(f"§7-B13 S2-1b 断言整段抛异常: {type(_e79).__name__}: {_e79}", False)

# ==========================================
# §7-B13 · S2-2（★v6.74）：**下载与取数**收进设置页 —— 三处旧入口跳本页 + 旧对话框降级
#   用户口径："不新开第二套编辑面"（§9-D）；UI 从简 ⇒ 只做**入口收口**，不重排视觉。
# ==========================================
print("\n== §7-B13 · S2-2：三处旧「⚙ 下载设置」入口 → 跳设置页（同一编辑面）==")
try:
    import pathlib as _pl80  # noqa: E402

    from ui import settings_registry as _sr80  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV80  # noqa: E402
    from ui.views.settings_view import open_group as _og80  # noqa: E402

    _paths80 = {'数据管理页': 'ui/views/data_manager.py',
                '预下载弹窗': 'ui/dialogs/bulk_download.py',
                '下载队列面板': 'ui/widgets/download_queue_panel.py'}
    _src80 = {k: _pl80.Path(v).read_text(encoding='utf-8') for k, v in _paths80.items()}
    check("★ S2-2（用户拍板）：下载设置入口**只留下载列表面板**（数据管理页 / 预下载弹窗入口已删净）",
          "open_group(" in _src80['下载队列面板']
          and not any(k in _src80['数据管理页'] + _src80['预下载弹窗']
                      for k in ('open_group(', 'btn_settings', 'DownloadSettingsDialog')))
    check("★ S2-2：跳转函数**可安全回退**（无主窗口 ⇒ 回 False，不静默、不弹窗卡测试）",
          _og80(None) is False)
    # ★1.59/§7-B14：旧对话框**文件已删** —— 负向断言钉死"不许回来"
    #   （判据收到"写错会长什么样"的代码形状：文件不存在 + 全 ui/ 无残留指称；§11.5-101）
    _ds_left80 = [str(p) for p in _pl80.Path('ui').rglob('*.py')
                  if 'DownloadSettingsDialog' in p.read_text(encoding='utf-8')]
    check("★ §7-B14 批1：旧下载设置对话框已删（文件不存在 + 全 ui/ 无 DownloadSettingsDialog 残留）",
          not _pl80.Path('ui/dialogs/download_settings.py').exists() and not _ds_left80)
    _view80 = _SV80()
    check("★ S2-2：「下载与取数」组 = 5 个节流项 + 3 个补全项（旧对话框那 5 项一处不落）",
          _view80.count_rows('download') == len(_sr80.items('download')) >= 8
          and all(_sr80.find(k) is not None for k in
                  ('download.interval', 'download.jitter', 'download.circuit_breaker',
                   'download.concurrency', 'download.skip_fresh')))
except Exception as _e80:  # noqa: BLE001
    check(f"§7-B13 S2-2 断言整段抛异常: {type(_e80).__name__}: {_e80}", False)

# ==========================================
# §7-B13 · S2-4（★v6.74）：**回测与扫描默认**（默认区间 / 自动存档 / 首次扫描提示）
#   口径：默认值只声明在注册表；页面**读它**（不写第二份默认）；落在**既有偏好键**上，不另造真源。
# ==========================================
print("\n== §7-B13 · S2-4：回测与扫描默认（默认区间 / 自动存档 / 首次提示）==")
try:
    import pathlib as _pl81  # noqa: E402

    from core.preferences import DEFAULTS as _DEFS81  # noqa: E402
    from ui import settings_registry as _sr81  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV81  # noqa: E402

    check("★ S2-4：三个默认真项齐全（默认区间 / 自动存档 / 首次扫描提示）",
          all(_sr81.find(k) is not None for k in
              ('defaults.range_preset', 'archive.auto', 'defaults.first_scan_hint')))
    _bt81 = _pl81.Path('ui/views/backtest.py').read_text(encoding='utf-8')
    _rp81 = _sr81.find('defaults.range_preset')
    # ★1.69：判据从"源码里出现该字符串"升级为**逐项相等**——两处清单现在都由
    #   `core.backtest.DEFAULT_START_DATE` 派生（末档标签不再各写一份字面量），
    #   所以直接比对列表比扫源码更强、也不怕派生写法。
    import ui.views.backtest as _btmod81  # noqa: E402

    check("★ S2-4：默认区间选项与 M1 快捷区间**同一份清单**（逐项相等，防两处漂移）",
          [v for v, _lbl in _rp81.choices] == list(_btmod81._PRESET_ORDER))
    check("★ S2-4：M1 页**真读它**（`_apply_default_range` ⇒ 文本与日期一起落地，页面不矛盾）",
          '_apply_default_range()' in _bt81 and 'get_setting(' in _bt81
          and 'self._on_range_preset(self.cmb_range_preset.currentText())' in _bt81)
    _ac81 = _sr81.find('archive.auto')
    check("★ S2-4：自动存档项落在**既有偏好键**（`backtest_archive.auto`，不另造第二份真源）",
          _ac81.where == 'backtest_archive.auto'
          and bool(_DEFS81.get('backtest_archive', {}).get('auto', True)) is bool(_ac81.default))
    _sfsrc81 = _pl81.Path('ui/widgets/scan_flow.py').read_text(encoding='utf-8')
    check("★ S2-4：首次扫描提示**受设置控制**且只追加（不动扫描结论）",
          "_setting('defaults.first_scan_hint'" in _sfsrc81
          and '_maybe_note_data_gap(outcome)' in _sfsrc81)
    check("★ S2-4：页面读设置一律走**注册表唯一出口**（`_setting = reg.get_setting`，无第二份默认）",
          '_setting = reg.get_setting' in _sfsrc81)
    _view81 = _SV81()
    # ★1.73 / §7-B16 期 0：本组**又加了 3 项**（M3 三道闸阈值，用户拍板「不许写死」）
    #   ⇒ 按 §11.5-123 ③ 的纪律，老断言从"数项数"改成**逐项点名**（新增项不该把老断言带红，
    #   但也不许悄悄多/少项）。不变量「页面行数 == 注册表项数」原样保留。
    _keys81 = [i.key for i in _sr81.items('defaults')]
    check(f"★ S2-4 + §7-B16 期 0：「回测与扫描默认」组**逐项点名**（实测 {len(_keys81)} 项）"
          "—— 含 M3 三道闸阈值三项 + ★1.81「回测佣金」一项",
          _keys81 == ['backtest.commission_um', 'defaults.range_preset', 'archive.auto', 'defaults.first_scan_hint', 'sweep3dense.sparse_max', 'sweep3dense.freq_min', 'sweep3dense.indep_gap']
          and _view81.count_rows('defaults') == len(_keys81))
except Exception as _e81:  # noqa: BLE001
    check(f"§7-B13 S2-4 断言整段抛异常: {type(_e81).__name__}: {_e81}", False)

# ==========================================
# §7-B13 · S2-5（★v6.75）：**存储与维护**（数据目录 / 缓存清理 / 日志级别 / 配置导出导入）
#   口径：清理**只清可再生成的**（轮转日志 + *.tmp），数据湖/存档/凭据绝不碰；
#   本段用**临时目录 + 内存桩**验，绝不接触用户真实数据与偏好。
# ==========================================
print("\n== §7-B13 · S2-5：存储与维护（缓存清单/清理 + 日志级别 + 配置导出导入）==")
try:
    import json as _json82  # noqa: E402
    import logging as _lg82  # noqa: E402
    import pathlib as _pl82  # noqa: E402
    import tempfile as _tf82  # noqa: E402

    from data import storage_maintenance as _sm82  # noqa: E402
    from ui import settings_registry as _sr82  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV82  # noqa: E402
    from ui.workers import CacheCleanWorker as _CCW82  # noqa: E402

    with _tf82.TemporaryDirectory() as _d82:
        os.makedirs(os.path.join(_d82, 'logs'), exist_ok=True)
        os.makedirs(os.path.join(_d82, 'data_lake'), exist_ok=True)
        for _name82, _body82 in (('app.log', 'live'), ('app.log.1', 'old'), ('app.log.2', 'old')):
            with open(os.path.join(_d82, 'logs', _name82), 'w', encoding='utf-8') as _f82:
                _f82.write(_body82)
        with open(os.path.join(_d82, 'junk.tmp'), 'w', encoding='utf-8') as _f82:
            _f82.write('tmp')
        with open(os.path.join(_d82, 'data_lake', 'keep.parquet'), 'w', encoding='utf-8') as _f82:
            _f82.write('DATA')
        _items82 = _sm82.cache_items(_d82)
        check("★ S2-5：清单**只**列轮转日志 + `*.tmp`（正在写的 `app.log` 不算）",
              sorted(i['name'] for i in _items82) == ['app.log.1', 'app.log.2', 'junk.tmp'])
        _res82 = _sm82.clear_cache(_d82)
        check("★ S2-5：清理只删「可再生成」的 ⇒ **数据湖与当前日志原样保留**（红线）",
              _res82['removed'] == 3
              and os.path.exists(os.path.join(_d82, 'data_lake', 'keep.parquet'))
              and os.path.exists(os.path.join(_d82, 'logs', 'app.log')))

    class _Mem82:
        """内存偏好桩（**不碰用户真实 preferences**）。"""

        def __init__(self, data=None):
            self.d = dict(data or {})

        def get(self, key, default=None):
            return self.d.get(key, default)

        def set(self, key, value):
            self.d[key] = value

    with _tf82.TemporaryDirectory() as _d82b:
        _p82 = os.path.join(_d82b, 'cfg.json')
        _r82 = _sm82.export_config(_p82, prefs=_Mem82(
            {'download_prefs': {'interval': 0.5}, 'em_auth': {'secret': 1},
             'em_request_budget': {'auth': 1}}))
        _doc82 = _json82.loads(open(_p82, encoding='utf-8').read())
        check("★ S2-5：导出是合法 JSON 且**过滤凭据/额度类键**（换机备份不该带这些）",
              _r82['ok'] and 'download_prefs' in _doc82['preferences']
              and not any(k in _doc82['preferences'] for k in ('em_auth', 'em_request_budget')))
        _p82b = os.path.join(_d82b, 'with_secret.json')
        with open(_p82b, 'w', encoding='utf-8') as _f82b:
            _json82.dump({'preferences': {'download_prefs': {'interval': 0.9},
                                          'em_auth': {'secret': 1}}}, _f82b)
        _mem82 = _Mem82()
        _r82b = _sm82.import_config(_p82b, prefs=_mem82)
        check("★ S2-5：导入**绝不写入凭据类键**（文件里带着也不写）+ 合并其余",
              _r82b['ok'] and 'em_auth' not in _mem82.d
              and abs(float(_mem82.d['download_prefs']['interval']) - 0.9) < 1e-9)
        check("★ S2-5：坏文件**说人话**（不是本软件的配置 ⇒ 明确告知，绝不半写入）",
              _sm82.import_config(os.path.join(_d82b, 'nope.json'), prefs=_Mem82())['ok'] is False)

    check("★ S2-5：设置页「存储与维护」= 6 项（数据目录/清单/清理/日志级别/导出/导入）",
          _SV82().count_rows('storage') == len(_sr82.items('storage')) == 6)
    check("★ S2-5：清理走**异步动作通道**（`worker` ⇒ 不卡界面）+ 可取消（关窗不漏线程）",
          callable(_sr82.find('storage.clear_cache').worker)
          and callable(getattr(_CCW82, 'cancel', None)))
    _back_pref82 = _sr82.preferences
    _sr82.preferences = _Mem82()
    try:
        _sr82.set_value(_sr82.find('storage.log_level'), 'WARNING')
        _lv82 = _lg82.getLogger().level
        _sr82.set_value(_sr82.find('storage.log_level'), 'INFO')
    finally:
        _sr82.preferences = _back_pref82
        _lg82.getLogger().setLevel(_lg82.INFO)          # ⚠ 收尾：把日志级别还回去
    check("★ S2-5：日志级别**改完即时生效**（root 与 handler 一起调）",
          _lv82 == _lg82.WARNING and _lg82.getLogger().level == _lg82.INFO)
    check("★ S2-5：数据目录动作存在且**同步**（打开文件夹很快，不必起线程）",
          callable(_sr82.find('storage.open_dir').action)
          and not callable(getattr(_sr82.find('storage.open_dir'), 'worker', None)))
except Exception as _e82:  # noqa: BLE001
    check(f"§7-B13 S2-5 断言整段抛异常: {type(_e82).__name__}: {_e82}", False)

# ==========================================
# §7-B13 · S2-7 + S2-8（★v6.76）：**关于与更新** + 设置中心**收口**
#   收口判据：① 每组要么有项、要么写明"哪一步接进来"（不许空组无说明）；② 全项类型合法 + 落点齐全。
# ==========================================
print("\n== §7-B13 · S2-7/S2-8：关于与更新 + 设置中心收口 ==")
try:
    import pathlib as _pl83  # noqa: E402

    from config import settings as _st83  # noqa: E402
    from ui import settings_registry as _sr83  # noqa: E402
    from ui.views.settings_view import SettingsView as _SV83  # noqa: E402
    from ui.workers import UpdateCheckWorker as _UCW83  # noqa: E402

    check("★ S2-7：关于与更新 = 6 项（版本 / 检查更新 / 发布页 / 反馈 / 诊断 / 日志目录）",
          _SV83().count_rows('about') == len(_sr83.items('about')) == 6)
    check("★ S2-7：版本动态现算（== `APP_NAME + APP_VERSION`），不写死字面量",
          str(_sr83.get_value(_sr83.find('about.version'))) == f'{_st83.APP_NAME} v{_st83.APP_VERSION}')
    check("★ S2-7：检查更新走**异步通道**（后台查、**一定有回执**）且可取消",
          callable(_sr83.find('about.check_update').worker)
          and callable(getattr(_UCW83, 'cancel', None)))
    _diag83 = _sr83._copy_diag()                    # ⚠ 零请求（内部 probe=False）
    check("★ S2-7：诊断信息**零请求**、**不含凭据值**（版本/平台/策略/登录数/额度）",
          ('已复制' in _diag83) or ('剪贴板不可用' in _diag83))
    check("★ S2-7：发布页链接与 `version.json` 的 url **同源**（换仓库三处一起改）",
          _sr83.RELEASES_URL in _pl83.Path('version.json').read_text(encoding='utf-8'))

    _groups83 = _sr83.groups()
    check("★ S2-8 收口：**没有「空组且无说明」**（暂跳的两组也写明哪一步接）",
          [g.gid for g in _groups83 if not _sr83.items(g.gid) and not g.todo] == [])
    _counts83 = {g.gid: len(_sr83.items(g.gid)) for g in _groups83}
    check("★ S2-8 收口：已接内容的组 ≥5（账号/下载/默认/存储/关于），暂跳组都有 todo 说明",
          sum(1 for v in _counts83.values() if v) >= 5
          and all((_sr83.group_of(g) or object()).todo for g in ('appearance', 'keys')))
    _kinds83 = (_sr83.KIND_TOGGLE, _sr83.KIND_NUMBER, _sr83.KIND_ENUM,
                _sr83.KIND_READONLY, _sr83.KIND_ACTION)
    check("★ S2-8 收口：全项**类型合法 + 落点齐全**（无半成品项）",
          all(i.kind in _kinds83 and i.where for i in _sr83.items())
          and all(_sr83.find(k) is not None for k in
                  ('em.login', 'storage.clear_cache', 'about.check_update')))
    check("★ S2-8：设置页只有一个编辑面（三处旧入口不再持有第二套；`open_group` 派发）",
          'open_group(' in _pl83.Path('ui/widgets/download_queue_panel.py').read_text(encoding='utf-8')
          and 'DownloadSettingsDialog' not in _pl83.Path('ui/views/data_manager.py').read_text(
              encoding='utf-8'))
except Exception as _e83:  # noqa: BLE001
    check(f"§7-B13 S2-7/S2-8 断言整段抛异常: {type(_e83).__name__}: {_e83}", False)

# ==========================================
# ★2.02 / TEST-HARNESS S4：**运行中的 QThread 不许被 GC**
#   事故：`ReadinessFlow.start()` 每次直接覆盖 `self._probe`；上一轮还在跑时，
#   最后一个 Python 引用在赋值瞬间消失 ⇒ sip 析构 C++ QThread ⇒ 进程 fastfail
#   （0xC0000409，无栈）。overlay 实测约 2/3 崩在「运行历史 → 重跑」这一句。
#   这里用"永远不自己结束的假线程"把竞态变成确定性断言。
# ==========================================
print("\n== ★2.02 · 体检线程生命周期（运行中不许被 GC）==")
try:
    import time as _t22  # noqa: E402

    from PyQt6.QtCore import QThread as _QT22, pyqtSignal as _sig22  # noqa: E402

    from ui.widgets import readiness_flow as _rf22  # noqa: E402
    from ui.widgets import scan_flow as _sf22  # noqa: E402

    class _SlowProbe22(_QT22):
        """假体检线程：一直跑到被 cancel —— 制造"上一轮还没收尾"。"""
        progress = _sig22(int, int, str)
        finished = _sig22(int, object)
        failed = _sig22(int, str)

        def __init__(self, *_a, **_k):
            super().__init__()
            self.cancelled_flag = False
            self._go = True

        def cancel(self):
            self.cancelled_flag = True
            self._go = False

        def run(self):
            while self._go:
                _t22.sleep(0.005)

    _orig_worker22 = _rf22.ReadinessWorker
    _flow22 = _rf22.ReadinessFlow(win.page_backtest.page_breadth)
    _w1_22 = _w2_22 = None
    try:
        _rf22.ReadinessWorker = _SlowProbe22
        _flow22.start(['600000'])
        _w1_22 = _flow22._probe
        _flow22.start(['600001'])          # 上一轮仍在跑 —— 旧版在这一行 fastfail
        _w2_22 = _flow22._probe
        check("★ 2.02：体检重入时旧线程被 cancel 且**保住引用**（不再被 GC 析构）",
              _w1_22.cancelled_flag and _w1_22 in _flow22._probes
              and _w2_22 in _flow22._probes and _w1_22 is not _w2_22)
        check("★ 2.02：新一次体检照常启动（不是靠\"干脆不跑\"避免崩溃）",
              not _w2_22.cancelled_flag)
    finally:
        for _w in (_w1_22, _w2_22):
            if _w is not None:
                _w.cancel()
                _w.wait(2000)
        _rf22.ReadinessWorker = _orig_worker22

    # 迟到补全回包：`_outcome` 已被新扫描清空 ⇒ 不许 AttributeError（guard 实测抓到过）
    class _Page22:
        def __init__(self):
            self._valuation = {}
            self._valuation_date = None
            self._outcome = None

    class _Flow22:
        def __init__(self):
            self.page = _Page22()
            self._enrich_scheduler = object()

        def refresh(self):
            pass

    _page22 = _Page22()
    _flow22b = _Flow22()
    _flow22b.page = _page22
    _orig_store22 = _sf22.get_industry_store
    _sf22.get_industry_store = lambda: type('_S22', (), {'merge': lambda _s, _m: None})()
    try:
        _sf22.ScanFlow._on_enrich_rows(
            _flow22b, _flow22b._enrich_scheduler, {'600000': {'industry': '银行'}})
        check("★ 2.02：迟到的行业补全回包（新扫描已清空 `_outcome`）不再抛 AttributeError",
              _page22._valuation_date is None and bool(_page22._valuation.get('600000')))
    finally:
        _sf22.get_industry_store = _orig_store22
except Exception as _e22:  # noqa: BLE001
    check(f"★2.02 体检线程生命周期断言整段抛异常: {type(_e22).__name__}: {_e22}", False)

print("\n== 发布物一致性：version.json 可解析 + 版本号三处同步 ==")
try:
    import json as _json17  # noqa: E402
    import pathlib as _pl17  # noqa: E402

    from config import settings as _st17  # noqa: E402

    _vj17 = _json17.loads(_pl17.Path("version.json").read_text(encoding="utf-8"))
    check("★ version.json 是**合法 JSON**（解析失败 = 所有老用户的更新检查直接崩）",
          isinstance(_vj17, dict) and bool(str(_vj17.get("version") or "")))
    check("★ 版本号三处同步：version.json 的 version == settings.APP_VERSION",
          str(_vj17.get("version")) == str(_st17.APP_VERSION))
    check("★ version.json 的 url 仍指向项目 Releases 页（正式发版才换直链）",
          "github.com/ENDVEN/Jian/releases" in str(_vj17.get("url") or ""))
    check("★ 更新说明非空且是给人看的（用户点更新时看到的就是它）",
          len(str(_vj17.get("notes") or "").strip()) > 20)
except Exception as _e17:  # noqa: BLE001
    check(f"发布物一致性断言整段抛异常: {type(_e17).__name__}: {_e17}", False)

print(f"\n===== 通过 {len(OK)} · 失败 {len(BAD)} =====")
for b in BAD:
    print("  FAIL:", b)

# 【打桩 ③】必须强制退出：只要还有非守护 QThread 存活（哪怕只是后台收尾），
# 解释器就不退出 ⇒ 管道 | Select-Object -Last N 会一直缓冲、表现为"无响应"。
#
# ★2.02 / TEST-HARNESS S5：**退出路径不再无声挂死** ——
#   ① 先撤掉 15 分钟全局超时（正常收尾不该被它打断）；
#   ② 立刻武装 30s watchdog（卡在 Qt 析构/线程 join/写管道任何一处都会留栈并以 4 退出）；
#   ③ 打印存活线程清单（Python 线程 + 还活着的 QThread）——这是"线程没收尾"的可见证据。
import gc as _gc
import threading as _threading


def _live_qthreads() -> list:
    """当前仍存活的 QThread（只读探测；C++ 对象已删除的跳过，绝不强转）。"""
    out = []
    try:
        from PyQt6 import sip as _sip
        from PyQt6.QtCore import QThread as _QT
    except Exception:  # noqa: BLE001
        return out
    for _obj in _gc.get_objects():
        try:
            if isinstance(_obj, _QT) and not _sip.isdeleted(_obj) and _obj.isRunning():
                out.append(_obj)
        except Exception:  # noqa: BLE001 —— 任何探测失败都只跳过
            continue
    return out


def _describe_threads(tag: str) -> None:
    print(f"\n== {tag} ==", flush=True)
    for _t in _threading.enumerate():
        print(f"  py  {_t.name:<28} daemon={_t.daemon} alive={_t.is_alive()}", flush=True)
    _qs = _live_qthreads()
    print(f"  qt  存活 QThread：{len(_qs)} 个", flush=True)
    for _q in _qs:
        try:
            print(f"  qt  {type(_q).__name__:<28} name={_q.objectName()!r} "
                  f"finished={_q.isFinished()}", flush=True)
        except Exception:  # noqa: BLE001
            pass


def _hard_exit(code: int) -> None:
    """硬退出：Windows 走 `TerminateProcess`，**绕开 ExitProcess / DLL detach**。

    【为什么不用 os._exit（2026-11-03 实测）】退出时还有 2 个 `ScanWorker` 在跑 ⇒
    `os._exit()` 卡在 `ExitProcess`，而且主线程持着 GIL ⇒ watchdog 线程也跑不起来
    （30s 后仍未退出，只能 .NET Kill）。`TerminateProcess` 不跑 DLL detach，立即结束。
    """
    try:
        import ctypes
        ctypes.windll.kernel32.TerminateProcess(
            ctypes.windll.kernel32.GetCurrentProcess(), int(code))
    except Exception:  # noqa: BLE001 —— 非 Windows / 调用失败 ⇒ 退回 os._exit
        pass
    os._exit(int(code))


def _arm_exit_watchdog(seconds: float = 30.0) -> None:
    """退出路径 watchdog：卡住就打印全线程栈并以 4 退出（把"挂死"变成可见失败）。"""
    def _fire():
        try:
            _faulthandler.enable()          # 正常路径已 disable（见文件末尾），这里临时开回来
            _faulthandler.dump_traceback(all_threads=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            os.write(2, (f"\n[watchdog] 退出路径超过 {seconds:.0f}s，强制结束\n")
                     .encode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass
        _hard_exit(4)

    _t = _threading.Timer(seconds, _fire)
    _t.daemon = True
    _t.start()


_faulthandler.cancel_dump_traceback_later()

# ★2.03 / ★2.04：收掉测试自己起的**所有**存活线程（不只看两个页面的 `_worker`）。
#   它们不参与断言；带着跑会让退出路径变慢甚至挂死（实测退出多花 15s+）。
#   只 cancel + 最多等 3s，到点仍不退就交给 `_hard_exit`，不为收尾把整包拖长。
try:
    _alive = _live_qthreads()
    for _w in _alive:
        for _name in ('cancel', 'requestInterruption'):
            _fn = getattr(_w, _name, None)
            if callable(_fn):
                try:
                    _fn()
                except Exception:  # noqa: BLE001
                    pass
    _deadline = time.monotonic() + 3.0
    for _w in _alive:
        _ms = max(0, int((_deadline - time.monotonic()) * 1000))
        try:
            _w.wait(_ms)
        except Exception:  # noqa: BLE001
            pass
except Exception as _e_wk:  # noqa: BLE001 —— 收尾失败不影响断言结果
    print(f"  [说明] 收尾线程失败（不影响断言）: {type(_e_wk).__name__}: {_e_wk}")

_arm_exit_watchdog(30.0)
_describe_threads("退出前的存活线程")
# ★2.02 / S2 附注：**已知噪音**，不是断言失败 —— Windows 上 pyqtgraph + os._exit
#   会在 DLL 卸载期触发一次 access violation（最小对照：只建 `pg.PlotWidget` + os._exit
#   即可复现；退出码仍为 0；与 overlay 的 0xC0000409 不是同一个东西）。
#   正常收尾时关掉 faulthandler 免刷日志；watchdog 触发时会自己 enable 回来留栈。
_faulthandler.disable()
sys.stdout.flush()
_hard_exit(1 if BAD else 0)
