# ui/settings_registry.py
"""设置项的**唯一真源**（★v6.73 / §7-B13 · S2 路径表 **S2-0**）。

【为什么要有它】设置页的使命是"后续把**系统项 / 登录 / 个性化**全塞进来"。若每项都在页面里
  手写控件、各自读写偏好 ⇒ 两个必然恶果：① **加一项就要改页面**；② 极易出现"两处可改同一个值"
  （§9-D 漂移，本项目已经踩过：下载间隔曾散在三个入口各自一套）。
  ⇒ 本模块只做一件事：**用声明描述每一项**，页面**只渲染它**。**加设置 = 加一行**。
  护栏：`smoke_pages_overlay` 有"注册表加一行 ⇒ 页面自动多一行"的断言。

【落点口径（§9-D）】每项必须声明 `where`（`偏好键.子键` / `readonly:<原因>`）——
  读、写、恢复默认**一律经本模块**的 `get_value / set_value / reset_value`
  ⇒ **同一项只可能有一处写入点**。

【v1（S2-0）先接"真项"】下载节流 5 项（`download_prefs`）+ 网络 2 项（`net`）—— 都是**已在用**的
  偏好 ⇒ "改完即时生效"这句话现在就成立（网络两项写完会真的重新 `net_env.apply()`）。
  其余分组先只出标题 + `todo`（**不放假控件**，页面显示"后续步骤"）。
【扩展接口（给后续 S2-x 用）】加一个新类型 = 在 `settings_render` 加一个工厂；
  加一个新设置 = 往 `ITEMS` 加一条 `Item(...)`；需要"改完顺手做点什么" ⇒ 在 `_AFTER_SET` 里登记。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from core.backtest import DEFAULT_START_DATE   # ★1.69：末档「全部(…起)」与评估窗下沿同源
from core.preferences import UI_SCALE_OPTIONS, preferences

logger = logging.getLogger(__name__)

# 回测区间末档的**显示名**（由唯一真源派生，形如「全部(2010-04起)」）——
# ⚠ 与 `ui/views/backtest._PRESET_LABEL_ALL` 必须逐字符相同：冒烟断言两处清单**逐项相等**
#   （旧写法在两边各写一份 `全部(2016起)` 字面量，靠源码扫描兜底；★1.69 改成同源派生）。
_ALL_PRESET = f"全部({DEFAULT_START_DATE[:7]}起)"

# 控件类型（渲染层一一对应一个工厂，见 `ui/widgets/settings_render.py`）
KIND_TOGGLE = 'toggle'        # 开关
KIND_NUMBER = 'number'        # 数值（int/float 由 decimals 决定）
KIND_ENUM = 'enum'            # 枚举（下拉）
KIND_READONLY = 'readonly'    # 只读展示（状态 / 版本 / 交互一览）
# ↓ 预留（S2-1/S2-5 用；渲染层已留工厂位）
KIND_TEXT = 'text'
KIND_PATH = 'path'
KIND_ACTION = 'action'

# 作用域（S4"表格视图"与 tooltip 都用它）
SCOPE_GLOBAL = 'global'       # 一处调、处处生效
SCOPE_PAGE = 'page'           # 只影响某一页
SCOPE_TASK = 'task'           # 每次任务自己选（不进设置页，除只读展示）


@dataclass(frozen=True)
class Group:
    """一个分组 = S2 左侧列表的一行 = 右侧详情的一页。"""
    gid: str
    title: str
    lead: str = ''
    icon: str = ''
    todo: str = ''            # 还没接的分组：写清"哪一步接进来"（不放假控件）


@dataclass
class Item:
    """一个设置项 = 详情页里的一行。**除了这里，别处不许描述设置项。**"""
    key: str                                  # 唯一键（也用于断言定位）
    group: str                                # 所属分组 gid
    label: str                                # 界面标题
    kind: str = KIND_READONLY
    default: object = None                    # 默认值（"恢复默认"的判据）
    where: str = ''                           # 落点：`偏好键.子键` 或 `readonly:<原因>`
    tip: str = ''                             # 一行说明（详情行右侧）
    help: str = ''                            # 长帮助（tooltip，可多行）
    choices: tuple = ()                       # enum：((值, 显示名), ...)
    choices_fn: object = None                 # 动态 enum 选项：可调用 → ((值, 显示名), ...)
    lo: float = 0.0
    hi: float = 1e9
    step: float = 1.0
    decimals: int = 0                         # 0 ⇒ 整数
    restart: bool = False                     # 改完需重启？（界面要说清）
    unit: str = ''                            # 数值单位（"秒" / "次" / "路" / "页"）
    readonly: bool = False                    # 只读（状态展示用）
    # ★v6.73 S2-1：**动态只读**（状态类：当前档位 / 登录状态 / 今日额度）—— 每次渲染**现算**
    value_fn: object = None                   # 可调用 ⇒ 当前值（`None` 则用 default）
    # ★v6.73 S2-1：**动作项**（登录… / 退出登录 / 网络自检）—— 按钮点它，**返回值当回执**
    action: object = None                     # 可调用 ⇒ 执行后返回一句人话（可为 None）
    # ★v6.74 S2-1b：**异步动作**（自检 / 清理这类要几百毫秒~几秒的活）——
    #   可调用(`parent`) ⇒ 返回带 `finished(str)` 信号的 QThread；页面自己去起/收（绝不阻塞界面）
    worker: object = None


# ==========================================
# 分组（S2 左侧列表 · 顺序即显示顺序）
# ==========================================
GROUPS = (
    Group('account', '账号与数据源', '东财/同花顺凭据 · 登录档位 · 每日额度 · 地址族 · 代理策略', '🔑',
          todo='S2-1 接入：东财登录/退出（`data/em_auth` 已就绪）· 同花顺 API Key（`data/hithink_credentials`）· 今日额度 · 地址族 · 代理策略 · 网络自检'),
    Group('download', '下载与取数', '全局节流参数 —— 一处调、处处生效', '⬇'),
    Group('appearance', '外观与个性化', '主题 · 强调色 · 涨跌配色 · 字体 · 密度', '🎨',
          todo='S2-3 续（后续）：强调色/涨跌配色/字体/密度；自定义主题走 `ui.theme.register_theme()` 自动出现在主题选项里'),
    Group('defaults', '回测与扫描默认', '新任务的默认值（可被页面临时覆盖）', '📐'),
    Group('storage', '存储与维护', '数据目录 · 缓存 · 日志 · 配置备份', '🗄'),
    Group('keys', '快捷键与交互', '现有交互一览（v1 只读，不做假开关）', '⌨',
          todo='S2-6 接入：先只读列出现有键位（双击跳转 / 滚轮缩放 / 拖拽换序…），预留 `keybinding` 类型'),
    Group('about', '关于与更新', '版本 · 检查更新 · 反馈', 'ℹ'),
)

# ==========================================
# 动态状态 / 动作的**取数函数**（★v6.73 S2-1）
#   ⚠ 一律**惰性 import**（函数体内）：注册表是"声明层"，不该在导入期就把 data 层全拉起来
#     （否则任何 import 注册表的地方都连带拉起 pandas / requests）。
# ==========================================
def _tier_text() -> str:
    from data import em_market
    return em_market.tier_text()


def _login_text() -> str:
    from data import em_auth
    st = em_auth.status()
    if not st.get('logged_in'):
        base = (f"未登录（本机有 {st.get('count')} 条但不齐，缺登录三元组）"
                if st.get('present') else '未登录')
        return base + " · 东财单只历史受限（快照/新浪历史仍可用）"
    return (f"已登录 · {st.get('count')} 条凭据 · "
            f"{'已加密' if st.get('encrypted') else '⚠ 明文（DPAPI 不可用）'}"
            + (f" · 存于 {st.get('saved_at')}" if st.get('saved_at') else ''))


def _caps_text() -> str:
    from data import provider_caps
    return provider_caps.summary_line()


def _caps_help() -> str:
    from data import provider_caps
    return provider_caps.detail_text()


def _budget_text() -> str:
    from data import em_auth, em_market
    return em_auth.budget_text(em_market.current_tier())


def _open_login_dialog():
    """打开"粘贴凭据"对话框（唯一登录入口；**不做账号密码登录**）。"""
    from ui.dialogs.em_login import open_login_dialog
    return open_login_dialog()


def _do_logout():
    from data import em_auth, em_market
    em_auth.clear()
    return f"已退出登录 —— 现在走 {em_market.tier_text()}"


# ---- ★2.48：同花顺金融数据 API Key（本机凭据文件，不进仓库/离线包）----
def _hithink_key_text() -> str:
    from data import hithink_credentials as hc
    return hc.status_text()


def _hithink_key_help() -> str:
    from data import hithink_credentials as hc
    return hc.status_detail()


def _open_hithink_key_dialog():
    from ui.dialogs.hithink_key import open_key_dialog
    return open_key_dialog()


def _clear_hithink_key():
    from data import hithink_credentials as hc
    had = hc.clear()
    text = "已清除本机保存的同花顺 API Key" if had else "本机没有保存中的同花顺 API Key"
    if hc.env_present():
        text += "（环境变量 HITHINK_FINANCE_API_KEY 仍生效）"
    return text


def _self_check_worker(parent=None):
    """★v6.74 S2-1b：异步动作的**线程工厂**（页面只负责"起 + 收结果"，见 `settings_view`）。"""
    from ui.workers import NetSelfCheckWorker
    return NetSelfCheckWorker(parent=parent)


# ==========================================
# ★v6.75 S2-5：存储与维护的取数/动作
# ==========================================
def _open_data_dir():
    """打开数据目录（**同步动作**，快）—— 让用户看得见文件在哪。"""
    import os

    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices

    from config import settings
    path = settings.USER_DATA_DIR
    os.makedirs(path, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    return f"已在文件管理器打开数据目录：{path}"


def _cache_text():
    from data import storage_maintenance as sm
    return sm.cache_text()


def _cache_clean_worker(parent=None):
    from ui.workers import CacheCleanWorker
    return CacheCleanWorker(parent=parent)


def _export_config():
    """导出设置（**不含凭据**）—— 同步动作（写一个 JSON 很快）。"""
    from PyQt6.QtWidgets import QFileDialog

    from data import storage_maintenance as sm
    path, _f = QFileDialog.getSaveFileName(None, '导出设置（不含凭据）',
                                           sm.EXPORT_FILE_NAME, 'JSON (*.json)')
    if not path:
        return '已取消导出'
    return str(sm.export_config(path).get('text') or '')


def _import_config():
    """导入设置（合并；**跳过凭据类**）。"""
    from PyQt6.QtWidgets import QFileDialog

    from data import storage_maintenance as sm
    path, _f = QFileDialog.getOpenFileName(None, '导入设置（不含凭据）', '', 'JSON (*.json)')
    if not path:
        return '已取消导入'
    return str(sm.import_config(path).get('text') or '')


# ==========================================
# ★v6.76 S2-7：关于与更新
#   ⚠ 两个链接与 `version.json` 的 `url`（Releases 页）保持一致；换仓库时三处一起改。
# ==========================================
RELEASES_URL = 'https://github.com/ENDVEN/Jian/releases'
ISSUES_URL = 'https://github.com/ENDVEN/Jian/issues'


def _version_text():
    from config import settings
    return f"{settings.APP_NAME} v{settings.APP_VERSION}"


def _update_check_worker(parent=None):
    from ui.workers import UpdateCheckWorker
    return UpdateCheckWorker(parent=parent)


def _open_url(url: str) -> None:
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl(url))


def _open_releases():
    _open_url(RELEASES_URL)
    return f"已打开发布页（新版下载在这里）：{RELEASES_URL}"


def _open_issues():
    _open_url(ISSUES_URL)
    return f"已打开反馈页（问题/建议都收）：{ISSUES_URL}"


def _open_logs():
    import os

    from config import settings
    path = os.path.join(settings.USER_DATA_DIR, 'logs')
    os.makedirs(path, exist_ok=True)
    _open_url('file:///' + path.replace('\\', '/'))
    return f"已打开日志目录：{path}（排障时把 app.log 发我即可）"


def _copy_diag():
    """复制**诊断信息**到剪贴板（版本/平台/网络策略/登录/额度/退避）—— **零请求、无凭据值**。"""
    import platform

    from PyQt6.QtWidgets import QApplication

    from config import settings
    from data.sync_service import network_self_check
    lines = [f'{settings.APP_NAME} v{settings.APP_VERSION}',
             f'平台：{platform.platform()}',
             f'Python：{platform.python_version()}']
    try:
        lines.append(network_self_check(probe=False))     # ⚠ 零请求：复制诊断不该花额度
    except Exception as e:                                # noqa: BLE001
        lines.append(f'（自检报告不可用：{type(e).__name__}）')
    text = '\n'.join(lines)
    try:
        QApplication.clipboard().setText(text)
    except Exception as e:                                # noqa: BLE001
        return f'复制失败（剪贴板不可用）：{type(e).__name__}'
    return '诊断信息已复制到剪贴板（版本 / 平台 / 网络策略 / 登录 / 额度 / 退避；**不含任何凭据值**）'


def _apply_log_level(value) -> None:
    """★v6.75 S2-5：日志级别**改完立即生效**（root 与各 handler 一起调）。

    重启后由 `main._attach_log_file()` 读同一个偏好恢复（唯一真源 = `storage.log_level`）。
    """
    import logging as _logging
    level = getattr(_logging, str(value or 'INFO').upper(), _logging.INFO)
    root = _logging.getLogger()
    root.setLevel(level)
    for handler in root.handlers:
        try:
            handler.setLevel(level)
        except Exception:                                     # noqa: BLE001
            pass


def _theme_choices() -> tuple:
    """主题下拉选项：内置 light/dark + 跟随系统 + 所有已注册自定义主题（动态生成）。

    后续新增特色主题只需 `ui.theme.register_theme()`，这里自动出现。
    """
    try:
        from ui import theme
        out = []
        for spec in theme.available_themes():
            label = str(spec.display_name or spec.id)
            if spec.description:
                label = f"{label}（{spec.description}）"
            out.append((spec.id, label))
        out.append((theme.AUTO_THEME, '跟随系统（自动深浅）'))
        return tuple(out)
    except Exception:                                         # noqa: BLE001
        return (('light', '浅色'), ('dark', '深色'), ('auto', '跟随系统'))


def _apply_theme(value) -> None:
    """主题改完立即生效（唯一出口 = `ui.theme_runtime.apply_theme`；失败不阻断保存）。"""
    try:
        from ui import theme_runtime
        theme_runtime.apply_theme(None, str(value or 'light'))
    except Exception as e:                                    # noqa: BLE001
        logger.warning(f"主题应用失败（已保存，重启后生效）: {type(e).__name__}: {e}")


# ==========================================
# 设置项（v1：先接已在用的真项 ⇒ 改了立刻生效）
# ==========================================
_ITEMS_V1 = (
    Item('download.interval', 'download', '请求间隔', KIND_NUMBER, default=0.5,
         where='download_prefs.interval', lo=0.0, hi=10.0, step=0.1, decimals=1, unit='秒',
         tip='每次请求前的等待时间（并发时是全局发起节奏）。越慢越安全，建议不低于 0.4 秒。',
         help='对所有批量下载生效（数据管理 / 预下载 / 全市场筛选 / 广度统计）—— 唯一真源，改完立即对下一个任务生效。'),
    Item('download.jitter', 'download', '随机抖动', KIND_TOGGLE, default=True,
         where='download_prefs.jitter',
         tip='让间隔随机浮动 ±30%，打散"机器人固定频率"特征。',
         help='这是**好人设计**的一部分：固定频率是最容易被反爬系统识别的特征之一。'),
    Item('download.circuit_breaker', 'download', '连续失败熔断', KIND_NUMBER, default=12,
         where='download_prefs.circuit_breaker', lo=1, hi=999, step=1, unit='次',
         tip='连续失败达到该数即停手，避免把额度/账号往死里打。'),
    Item('download.concurrency', 'download', '并发', KIND_NUMBER, default=2,
         where='download_prefs.concurrency', lo=1, hi=8, step=1, unit='路',
         tip='1~8 路：并发只让**网络往返彼此重叠**提速，**聚合请求率仍由「请求间隔」决定**'
             '（所以调大它不会让"请求率"变高）。',
         help='★1.78 起上限 4 → **8**（你 2026-10-16 拍板"放开上限"）。两道安全网仍在：\n'
              '① 一旦检测到东财限流，下载会**自动降到 1.2 秒 / 1 路**并告诉你；\n'
              '② 调成 **1** = 完全串行（最保守，零风险回滚）。\n'
              '默认 2 是"稳妥档"（0.5 秒 × 2 ≈ 4 请求/秒）；想更快再自己往上调。'),
    Item('backtest.commission_um', 'defaults', '回测佣金', KIND_NUMBER, default=3.0,
         where='backtest_prefs.commission_um', lo=0.0, hi=100.0, step=0.5, decimals=1,
         unit='万分之',
         tip='每边收一次（买、卖各收）：引擎按 (买价+卖价)×费率 计。万3 = 3.0（默认）。',
         help='★1.81：这是**全站回测唯一的佣金口径** —— 单股回测、参数研究（含成本敏感性）'
              '都用它，改完对**下一次**回测生效（已跑完的结果不改）。\n'
              '⚠ 与「复盘/交割单」里的手续费**不是一回事**：那个是你券商实际收的（账本列）。\n'
              '设 0 = 免佣金（用来对照"策略本身的毛利"）。'),
    Item('download.skip_fresh', 'download', '跳过已最新', KIND_TOGGLE, default=True,
         where='download_prefs.skip_fresh',
         tip='本地已是最新的标的直接跳过（断点续传的基础）。'),
    # ---- ★v6.74：扫描后**补全调度器**（行业/估值：扫描先出结果，这两列后台慢慢补）----
    Item('enrich.enabled', 'download', '扫描后补全行业/估值', KIND_TOGGLE, default=True,
         where='enrich.enabled',
         tip='扫描**先出命中结果**，行业与估值在后台按轮补齐并刷新到表里（不拖慢扫描）。',
         help='为什么要后台补：这两列要向东财发请求，且**一次请求覆盖 100 只** ⇒\n'
              '沪深300 只需 3 个请求、全 A 约 56 个（不是"每只 1 个"）。\n'
              '关掉它 = 只剩扫描本身，两列会一直显示 \'—\'。'),
    Item('enrich.requests', 'download', '补全：每轮请求数', KIND_NUMBER, default=3,
         where='enrich.requests', lo=1, hi=10, step=1, unit='个',
         tip='每轮最多发几个请求（1 个 = 100 只）。越小越温柔，但补齐越慢。',
         help='轮内还受"全局最小间隔 ≥0.8 秒"约束 ⇒ 3 个请求 ≈ 2.4 秒发完。'),
    Item('enrich.gap', 'download', '补全：轮间间隔', KIND_NUMBER, default=30,
         where='enrich.gap', lo=5, hi=600, step=5, unit='秒',
         tip='两轮之间等多久（长休是"别把额度打进风控"的关键）。'),
    Item('em.legacy_paging', 'account', '全市场分页预热（旧通道）', KIND_TOGGLE, default=False,
         where='em.legacy_paging',
         tip='默认关闭：行业已改由「扫描后按池补全」（更快更准）。补全不可用时才会自动兜底走它。',
         help='旧通道 = 东财全市场列表 `clist` 分页（单页 100 行、全市场约 56 页），按**代码升序**补齐\n'
              '⇒ 沪深300/中证500 这类池子里的沪市票"永远轮不到"（用户实测命中 <30/300）。\n'
              '新通道 = `ulist` 按标的取（与估值同一次请求）⇒ 沪深300 = 3 个请求。'),
    Item('net.force_ipv4', 'account', '地址族限定 IPv4', KIND_TOGGLE, default=True,
         where='net.force_ipv4', restart=False,
         tip='国内行情源实测 IPv4 更稳（IPv6 端点不通）；关掉即回落系统默认。',
         help='实测（2026-09-26）：同一刻 IPv4 直连 200 · 0.18 秒，而 IPv6 连接即被断。\n'
              '关掉本项 = 恢复让系统自己选地址族（一般不推荐）。'),
    Item('net.proxy_mode', 'account', '代理策略', KIND_ENUM, default='auto',
         where='net.proxy_mode',
         choices=(('auto', '自动（代理报错时降级直连）'), ('direct', '直连（不用代理）'),
                  ('proxy', '只用系统代理（不降级）')),
         tip='必须走代理的网络选"只用系统代理"；默认"自动"只在代理报错时才降级一次。'),
    Item('net.timeout', 'account', '网络超时', KIND_NUMBER, default=20,
         where='net.timeout', lo=5, hi=120, step=1, unit='秒',
         tip='单次网络操作的**进程级**超时：对端"连上了却不回包"时，等这么久就判失败、换下一只。',
         help='★1.70 新增（用户实测"卡死 + 中断无效"驱动）：新浪日线接口**不接受 timeout 参数**，'
              '其内部 `requests` 默认**永不超时** ⇒ 一条半死连接就能把整批下载永久挂住。\n'
              '本项由 `data/net_env.apply()` 落两层：① **给 requests 注入默认超时**（主，'
              '不传 timeout 的调用全被套上；连 TLS 握手一起管）；② 进程级 socket 默认超时（兜非 requests 通道）。\n'
              '⚠ 实测提醒：**只设 socket 默认超时是没用的** —— requests/urllib3 会 `settimeout(None)` 覆盖它。\n'
              '调大 = 容忍更慢的源（坏连接也拖得更久）；调小 = 更早判失败（但慢源会被误判成失败）。'),
    # ---- ★THEME-DARK T2：全局主题（浅色 / 深色 / 跟随系统 / 已注册自定义主题）----
    Item('appearance.theme', 'appearance', '界面主题', KIND_ENUM, default='light',
         where='theme', restart=False,
         choices_fn=_theme_choices,
         tip='全站配色（含主界面、弹窗、表格与图表）；改完**立即生效**。',
         help='浅色（松烟）保持历史界面外观；深色（墨青）使用深色画布与高对比文字，'
              '自动翻译旧页面硬编码颜色与自绘图表；「跟随系统」随 Windows 深浅色自动切换。\n'
              '后续特色主题通过 `ui.theme.register_theme()` 注册后会自动出现在此下拉中。'),
    # ---- ★S2-3a：外观的第一枚真项 —— **全局比例尺**（不动页面 QSS，整体等比缩放）----
    Item('appearance.ui_scale', 'appearance', '界面缩放', KIND_ENUM, default='auto',
         where='ui_scale', restart=True,
         choices=tuple((v, {'auto': '自动（宽屏跟随系统缩放）', '1.0': '100%（不变）',
                            '1.25': '125%', '1.5': '150%', '2.0': '200%'}[v])
                       for v in UI_SCALE_OPTIONS),
         tip='全界面统一放大字号、间距与控件尺寸；改完**重启软件**生效。',
         help='这是**全局比例尺**，不是单独把字号拉大 —— 字号、卡片、表格行高、按钮内边距一起'
              '按同一系数放大，原有版式比例不变。\n'
              '「自动」：1080p 保持原样；4K 且 Windows 缩放 150% 时补足到 150%（原来的'
              ' RoundPreferFloor 会把 150% 归到 100%，所以字显得小）；200% 不重复放大。\n'
              '4K 但系统缩放是 100% 时，手动选 150% 即可看到效果；1080p 建议保持 100%/自动。\n'
              '★小屏保护：1080p 若手动选 150%/200%，启动时会**自动回落到 125%**（窗口最小 1180×700 '
              '装不下更大的倍率，否则会只留在任务栏里）；偏好本身不改，换到 4K 后仍按你选的生效。\n'
              'Qt 的 DPR 只在启动时读取 ⇒ **必须重启软件**；运行中只改偏好，不会立刻重排。'),
    # ---- ★v6.73 S2-1：东财登录（凭据只落本机、加密保存；**日志/界面永不回显值**）----
    # ---- ★v6.76 S2-7：关于与更新（版本 / 检查更新 / 发布页 / 反馈 / 诊断 / 日志目录）----
    Item('about.version', 'about', '当前版本', KIND_READONLY, default='—',
         where='readonly:config.settings.APP_VERSION（版本号唯一出处）',
         readonly=True, value_fn=_version_text,
         tip='版本号在 `config/settings.py`、`version.json`、git 提交首词三处同步（§9-A）。'),
    Item('about.check_update', 'about', '检查更新', KIND_ACTION, default='检查更新',
         where='action:ui/workers.UpdateCheckWorker（读 UPDATE_CHECK_URL 比对）',
         worker=_update_check_worker,
         tip='启动时是静默检查；这里手动查一次，**一定有回执**（已是最新也是一个答案）。'),
    Item('about.releases', 'about', '打开发布页', KIND_ACTION, default='打开发布页',
         where='action:QDesktopServices（GitHub Releases）',
         action=_open_releases,
         tip='新版安装包与更新说明都在这页。'),
    Item('about.feedback', 'about', '反馈问题/建议', KIND_ACTION, default='打开反馈页',
         where='action:QDesktopServices（GitHub Issues）',
         action=_open_issues,
         tip='遇到问题先点「复制诊断信息」，连同描述一起贴上去 —— 我更容易定位。'),
    Item('about.copy_diag', 'about', '复制诊断信息', KIND_ACTION, default='复制到剪贴板',
         where='action:ui/settings_registry._copy_diag（版本 / 平台 / 自检报告；零请求）',
         action=_copy_diag,
         tip='把"环境 + 网络策略 + 登录/额度/退避"一把复制，**不含任何凭据值**。'),
    Item('about.open_logs', 'about', '打开日志目录', KIND_ACTION, default='打开日志文件夹',
         where='action:USER_DATA_DIR/logs（app.log 轮转 5MB×3）',
         action=_open_logs,
         tip='排障时把 app.log 发我；也可在「存储与维护」里调日志级别为 DEBUG 再复现。'),

    # ---- ★v6.75 S2-5：存储与维护（数据目录 / 缓存清理 / 日志级别 / 配置导出导入）----
    Item('storage.open_dir', 'storage', '数据目录', KIND_ACTION, default='打开文件夹',
         where='action:config.settings.USER_DATA_DIR（系统文件管理器打开）',
         action=_open_data_dir,
         tip='数据湖 / 回测存档 / 截图 / 偏好 / 凭据都在这一个目录里。',
         help='程序与数据**物理隔离**：软件更新/重装不碰这里。\n'
              '⚠ 删这里的文件等于删数据（凭据文件删了就要重新登录）。'),
    Item('storage.cache_info', 'storage', '可清理内容', KIND_READONLY, default='—',
         where='readonly:data/storage_maintenance.cache_text（**只列清单，不删**）',
         readonly=True, value_fn=_cache_text,
         tip='只统计**可再生成**的东西：轮转日志 + 残留临时文件（数据湖/存档/凭据一律不算）。'),
    Item('storage.clear_cache', 'storage', '清理缓存', KIND_ACTION, default='立即清理',
         where='action:data/storage_maintenance.clear_cache（只删轮转日志与 *.tmp）',
         worker=_cache_clean_worker,
         tip='删掉轮转日志与残留临时文件；**数据湖 / 回测存档 / 登录凭据一律不动**。',
         help='为什么只清这些：那些才是"删了能再生成、且删了不心疼"的东西。\n'
              '要删数据请去「🗄 数据管理」（那里有分区级删除与键入确认）。'),
    Item('storage.log_level', 'storage', '日志级别', KIND_ENUM, default='INFO',
         where='storage.log_level',
         choices=(('INFO', 'INFO（默认，只记关键信息）'),
                  ('DEBUG', 'DEBUG（排障用，日志会變多）'),
                  ('WARNING', 'WARNING（只记警告与错误）')),
         tip='改完**立即生效**；日志落在 ~/.jian_data/logs/app.log（轮转 5MB×3）。',
         help='遇到"抓不到数/界面异常"想让我排障时，切成 DEBUG 再复现一次，\n'
              '然后把 app.log 发我（或直接说"看日志"）。'),
    Item('storage.export_config', 'storage', '导出设置', KIND_ACTION, default='导出为文件…',
         where='action:data/storage_maintenance.export_config（JSON，**不含凭据**）',
         action=_export_config,
         tip='把设置导出成一份 JSON（换机/备份用）；凭据**从不导出**。'),
    Item('storage.import_config', 'storage', '导入设置', KIND_ACTION, default='从文件导入…',
         where='action:data/storage_maintenance.import_config（合并；跳过凭据类）',
         action=_import_config,
         tip='从导出的 JSON 合并回来（不删你现有的键；凭据类键会被跳过）。'),

    Item('em.tier', 'account', '当前档位', KIND_READONLY, default='—',
         where='readonly:data/em_market.current_tier（登录档 = 常速 / 匿名档 = 慢速分批）',
         readonly=True, value_fn=_tier_text,
         tip='登录后页间隔更短、每批补更多页；不登录也照常能用，只是更慢。',
         help='判据（2026-09-26 同一刻对照实测）：带 Cookie 200 + 真实数据，匿名同刻被 RST\n'
              '⇒ 门槛是「登录态」，不是无差别封 IP。登录档也**绝不做全市场高频轮询**。'),
    Item('em.login_state', 'account', '登录状态', KIND_READONLY, default='—',
         where='readonly:data/em_auth.status（只报条数与名字，**绝不回显凭据值**）',
         readonly=True, value_fn=_login_text,
         tip='凭据只存本机（首选用 Windows DPAPI 加密）；随时可"退出登录"清除。'),
    Item('em.caps', 'account', '当前档位能做什么', KIND_READONLY, default='—',
         where='readonly:data/provider_caps（匿名/登录能力表）',
         readonly=True, value_fn=_caps_text,
         tip='匿名不会让软件不可用；东财单只历史兜底受限，主源新浪仍可用。',
         help=_caps_help()),
    Item('em.budget', 'account', '今日取数额度', KIND_READONLY, default='—',
         where='readonly:data/em_auth.budget_text（防「狂点把账号打进风控」）',
         readonly=True, value_fn=_budget_text,
         tip='额度用完会「停在缓存档」（已抓到的数据照常读），第二天自动恢复。'),
    Item('em.login', 'account', '登录东财', KIND_ACTION, default='登录 / 粘贴凭据…',
         where='action:data/em_auth.parse_pasted + save（原子写 ~/.jian_data/em_cookie.json）',
         action=_open_login_dialog,
         tip='粘贴浏览器里的东财 Cookie（**不用账号密码**，软件不存密码）。',
         help='为什么要登录：东财对**匿名高频**请求有频次窗（会整段拒绝）——\n'
              '登录后取数明显更稳（实测匿名被拒时登录仍 200）。\n'
              '怎么拿：浏览器登录东财 → F12 → Network → 任一请求的 Cookie，整段复制粘贴即可。'),
    Item('em.logout', 'account', '退出登录', KIND_ACTION, default='退出登录',
         where='action:data/em_auth.clear（删本机凭据 + 回到匿名慢速档）',
         action=_do_logout,
         tip='清除本机保存的凭据（不影响你浏览器里的登录状态）。'),
    # ---- ★v6.74 S2-4：回测与扫描默认（新任务的默认值；页内临时改只影响本次）----
    Item('defaults.range_preset', 'defaults', '默认回测区间', KIND_ENUM, default='近3个月',
         where='defaults.range_preset',
         choices=(('近3个月', '近3个月'), ('近6个月', '近6个月'), ('近1年', '近1年'),
                  ('近3年', '近3年'), ('近5年', '近5年'),
                  (_ALL_PRESET, f'全部（{DEFAULT_START_DATE[:7]} 起）')),
         tip='新打开「回测」页时的默认区间；页内随时可改（只影响那一次）。',
         help='选项与 `ui/views/backtest.py` 的快捷区间**同一份清单**'
              '（两处都由 `core/backtest.DEFAULT_START_DATE` 派生，冒烟断言逐项相等）。\n'
              f'评估窗最早到 {DEFAULT_START_DATE}（= 中国股指期货上市首日），所以没有更早的档；'
              '想更早的历史请去「数据管理 → 批量预下载」调早起点。'),
    Item('archive.auto', 'defaults', '自动存档回测/扫描结果', KIND_TOGGLE, default=True,
         where='backtest_archive.auto',
         tip='每次回测/扫描成功后自动落一份不可变快照（可在「运行历史」里查看/复用/删除）。',
         help='关掉后仍可在结果区手动「💾 存为历史快照」；已存的不会被删。'),
    Item('defaults.first_scan_hint', 'defaults', '首次扫描提示', KIND_TOGGLE, default=True,
         where='defaults.first_scan_hint',
         tip='扫描结果里若有很多标的「数据不足」，回执会提示"建议先预下载"。',),
    # ---- ★1.73 / §7-B16 期 0：M3「三道闸」阈值 —— **可调，不许写死**（用户 2026-10-12 拍板）----
    #   口径 = 命中**天数**占比（有命中的交易日 / 全部交易日），**不是**命中家数占比。
    #   判据唯一实现 = `core.relation_stats.gate_decision`；本处只声明"能改"与"怎么解释"，
    #   相关页面（M3 的选图规则页 / 事件图 / 色带）会有**就地入口**并复用同一份阈值。
    Item('sweep3dense.sparse_max', 'defaults', '广度统计 · 稀疏闸：事件图适用上限', KIND_NUMBER,
         default=5.0, where='sweep3dense.sparse_max', lo=0.5, hi=50, step=0.5, decimals=1,
         unit='%',
         tip='命中**天数**占比低于它 ⇒ 这个条件够稀疏，适合做「事件对齐图 / K 线色带」。',
         help='什么叫"命中天数占比"：一段历史里**有多少比例的交易日出过信号**\n'
              '（例：约 2400 个交易日里，其中 120 天有信号 ⇒ 占比 5%）。\n'
              '⚠ 分母是**交易日数**，不是命中家数 —— "某天有 1500 只命中"也只是**一天**。\n'
              '为什么以 5% 为界：够稀疏才谈得上"事件"（每次命中 ≈ 一个独立观测）；\n'
              '天天命中就属于"状态"，事件对齐图会因事件互相重叠而失真。\n'
              '**这是经验起点，不是定律** —— 不同条件差别很大，随时可改；改完立即生效、不用重扫。'),
    Item('sweep3dense.freq_min', 'defaults', '广度统计 · 频密闸：改用占比 / IC 的下限', KIND_NUMBER,
         default=30.0, where='sweep3dense.freq_min', lo=5, hi=99, step=1, unit='%',
         tip='命中天数占比 ≥ 它 ⇒ 基本天天命中（是"状态"不是"事件"）⇒ 事件图自动禁用并给替代。',
         help='到这一档，命中日几乎连成片：色带会铺满整张 K 线，对齐图里每次"命中前刚好也在命中"，\n'
              '什么也读不出来。此时软件会改给你看：**占比分 5 档 × 前向收益** + Rank IC\n'
              '（n 按交易日数算，不按命中家数算）。\n'
              '典型参考：趋势类条件（如"QSD>0 且 GLX>0"）常年在 30% 以上；\n'
              '极端条件（如"市场情绪 ≥80"）通常只有 2%~3%。\n'
              '⚠ 本项必须**严格大于**上面的稀疏闸，否则中间那一档会消失（软件会自动抬高并明说）。'),
    Item('sweep3dense.indep_gap', 'defaults', '广度统计 · 独立事件：最小间隔', KIND_NUMBER,
         default=5, where='sweep3dense.indep_gap', lo=1, hi=60, step=1, unit='个交易日',
         tip='连续命中要塌成"一个事件"：与上一个被接受的命中相隔 ≥ 它才算新的独立事件。',
         help='为什么需要它：一段行情会**连续命中几十天**，按天计数会让 n 虚高\n'
              '（"命中家数不是事件数"是同一个错误：同一天全市场同向涨跌 ⇒ 伪重复）。\n'
              '界面上会同时给两个 n（全部命中日 / 独立事件）；只有两个口径下结论方向一致，\n'
              '才敢说"稳健"。边界口径：相隔**恰好等于**本值时**算独立**（`>=`）。'),

    Item('em.selfcheck', 'account', '网络自检', KIND_ACTION, default='开始自检',
         where='action:data/em_market.self_check（策略 / 代理 / DNS / 登录 / 额度 / 退避 + 1 个探测）',
         worker=_self_check_worker,
         tip='一次看清「现在为什么取不到数」：网络策略 · 代理 · DNS · 登录 · 档位额度 · 退避 + 连通性。',
         help='**只发 1 个请求**（问 1 只票）—— 自检不刷量（避免被反爬盯上），其余全是读本机状态。\n'
              '报告同时写进日志（~/.jian_data/logs/app.log），便于事后复盘。\n'
              '多行报告看状态行；鼠标悬停在状态行上可看全文并复制。'),
    # ---- ★2.48：同花顺金融数据 API Key（设置页配置入口；本机加密保存）----
    Item('hithink.key_state', 'account', '同花顺数据源（可选）', KIND_READONLY, default='—',
         where='readonly:data/hithink_credentials.status（只报是否配置/来源/加密，绝不回显 Key）',
         readonly=True, value_fn=_hithink_key_text,
         tip='开发辅助/可选数据源：普通用户无需配置；离线包与本地自算不依赖它。',
         help=_hithink_key_help()),
    Item('hithink.key', 'account', '配置同花顺 API Key（开发/可选）', KIND_ACTION, default='配置 API Key…',
         where='action:ui/dialogs/hithink_key.open_key_dialog（原子写 ~/.jian_data/hithink_key.json）',
         action=_open_hithink_key_dialog,
         tip='仅开发验证/可选校对用；粘贴同花顺金融数据管理页签发的 API Key（掩码输入、只存本机、优先 DPAPI 加密）。',
         help='普通用户无需配置：离线包、本地自算与已上线功能均不依赖此 Key。\n'
              '申请/管理页：https://fuyao.aicubes.cn/admin/\n'
              'Key 存 ~/.jian_data/hithink_key.json（不进仓库、不进离线包、不随配置导出）；\n'
              '环境变量 HITHINK_FINANCE_API_KEY 若存在则优先；界面/日志永不回显 Key 值。'),
    Item('hithink.clear', 'account', '清除同花顺 Key', KIND_ACTION, default='清除本机 Key',
         where='action:data/hithink_credentials.clear（删除 ~/.jian_data/hithink_key.json）',
         action=_clear_hithink_key,
         tip='删除本机保存的辅助 Key（环境变量不受影响）；不影响已在本地的数据。'),
)

ITEMS = list(_ITEMS_V1)

# 【改完顺手要做的事】登记在这里 ⇒ 页面只管写值，"生效"由真源负责（页面不写业务）
_AFTER_SET = {
    'net.force_ipv4': lambda _v: _apply_net(),
    'net.proxy_mode': lambda _v: _apply_net(),
    'net.timeout': lambda _v: _apply_net(),                  # ★1.70：改完即时生效（进程级超时）
    'storage.log_level': lambda v: _apply_log_level(v),      # ★v6.75 S2-5：改完即时生效
    'appearance.theme': lambda v: _apply_theme(v),           # ★THEME-DARK T2：立即换肤
}


def _apply_net() -> None:
    """网络类设置改完立即生效（唯一出口在 `data/net_env.py`）。"""
    try:
        from data import net_env
        net_env.apply()
    except Exception as e:                                    # noqa: BLE001 —— 生效失败不该阻断保存
        logger.warning(f"网络策略应用失败（已保存，重启后生效）: {type(e).__name__}: {e}")


# ==========================================
# 查询
# ==========================================
def groups() -> tuple:
    return GROUPS


def items(group: str = None) -> list:
    """按分组取项（`None` ⇒ 全部）。**保持声明顺序**。"""
    if group is None:
        return list(ITEMS)
    return [i for i in ITEMS if i.group == group]


def find(key: str):
    for i in ITEMS:
        if i.key == key:
            return i
    return None


def get_setting(key: str, fallback=None):
    """★v6.74：按**设置项键**取当前值（页面读默认值一律走它）。

    【为什么要它】默认值只在注册表声明一次 ⇒ 页面不许写第二份默认（§9-D 唯一真源）；
      取不到/坏了 ⇒ 回落 `fallback`（绝不因一个设置项坏掉而拦页面）。
    """
    item = find(key)
    if item is None:
        return fallback
    try:
        return get_value(item)
    except Exception as e:                                    # noqa: BLE001
        logger.warning(f"读设置项失败({key}): {type(e).__name__}: {e}")
        return fallback


def group_of(gid: str):
    for g in GROUPS:
        if g.gid == gid:
            return g
    return None


def _split_where(where: str) -> tuple:
    if '.' in where:
        k, sub = where.split('.', 1)
        return k, sub
    return where, None


def is_passive(item: Item) -> bool:
    """**不可写**的项：只读展示 / 动作按钮（它们没有"偏好落点"，别当设置去写）。"""
    return (bool(item.readonly) or item.kind == KIND_ACTION
            or str(item.where).startswith(('readonly', 'action')))


def describe_where(item: Item) -> str:
    """落点的人话（S4 表格视图的"来源"列 / tooltip 用）—— 便于排障时知道它落在哪。"""
    where = str(item.where)
    if item.kind == KIND_ACTION or where.startswith(('action', 'readonly')):
        return where.split(':', 1)[-1] or '只读'
    return f"preferences[{where}]"


# ==========================================
# 读写（唯一写入点：别处在页面上直接改偏好）
# ==========================================
def get_value(item: Item):
    """当前值（类型与声明一致；坏值回落默认）。

    ★v6.73 S2-1：动态状态项（`value_fn`）⇒ **现算**（当前档位 / 登录状态 / 今日额度）；
      算不动就回落 `default` —— 界面宁可显示占位，也不许因一个探针坏掉而崩页。
    """
    if is_passive(item):
        if callable(item.value_fn):
            try:
                return item.value_fn()
            except Exception as e:                        # noqa: BLE001
                logger.warning(f"动态设置值计算失败({item.key}): {type(e).__name__}: {e}")
                return item.default
        return item.default
    key, sub = _split_where(item.where)
    try:
        raw = preferences.get(key)
    except Exception:                                        # noqa: BLE001
        return item.default
    if sub is None:
        val = raw if raw is not None else item.default
    else:
        val = (raw or {}).get(sub, item.default) if isinstance(raw, dict) else item.default
    return _coerce(item, val)


def _coerce(item: Item, value):
    try:
        if item.kind == KIND_TOGGLE:
            return bool(value)
        if item.kind == KIND_NUMBER:
            return float(value) if item.decimals else int(value)
    except (TypeError, ValueError):
        return item.default
    return value


def set_value(item: Item, value) -> bool:
    """写一项（**唯一写入点**）⇒ 落偏好并触发登记过的"即时生效"钩子。"""
    if is_passive(item):
        logger.warning(f"设置项 {item.key} 是只读的，忽略写入")
        return False
    key, sub = _split_where(item.where)
    new = _coerce(item, value)
    try:
        if sub is None:
            preferences.set(key, new)
        else:
            cur = preferences.get(key)
            data = dict(cur) if isinstance(cur, dict) else {}
            data[sub] = new
            preferences.set(key, data)
    except Exception as e:                                    # noqa: BLE001
        logger.warning(f"设置写入失败({item.key}): {type(e).__name__}: {e}")
        return False
    hook = _AFTER_SET.get(item.key)
    if hook is not None:
        hook(new)
    return True


def reset_value(item: Item) -> bool:
    """恢复默认（= 把该项写回声明里的 `default`）。"""
    return set_value(item, item.default)


def item_choices(item: Item) -> tuple:
    """枚举项的当前可选值（静态 `choices` 或动态 `choices_fn()` 唯一取口）。"""
    fn = getattr(item, 'choices_fn', None)
    if callable(fn):
        try:
            return tuple(fn())
        except Exception as e:                                # noqa: BLE001
            logger.warning(f"动态选项失败({item.key}): {type(e).__name__}: {e}")
    return tuple(item.choices or ())


def value_text(item: Item) -> str:
    """当前值的**人话**（只读项/状态行用）。"""
    val = get_value(item)
    if item.kind == KIND_TOGGLE:
        return '开' if val else '关'
    if item.kind == KIND_ENUM:
        for v, label in item_choices(item):
            if v == val:
                return str(label)
        return str(val)
    if item.kind == KIND_NUMBER:
        num = f"{float(val):.{item.decimals}f}" if item.decimals else f"{int(val)}"
        return f"{num} {item.unit}".strip()
    return str(val)
