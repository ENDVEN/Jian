# ui/widgets/hub_flow.py
"""ƒ 函数总库的**行为层**（★1.61 / §7-B16 · H2；约定同 scan_flow：状态在页面，行为在这）。

【红线（方案书 §1）】① 总库只管资产不管运行 —— "送 ↗"只切页+回填，绝不触发运行；
  ② 资产删除分级（§10-10）：无引用 = 红色二次确认；有引用 = 键入「删除」+ 引用清单；
  ③ 编辑落点唯一 —— 保存走 `formula_store.upsert`（同名覆盖 = 用户直觉），保存前先过真引擎。
"""
from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtWidgets import (QFileDialog, QInputDialog, QLabel, QLineEdit,
                             QMessageBox)

from data import hub_assets
from data.formula_store import SOURCE_LABELS, get_formula_store
from data.hub_migration import ensure_hub_migration
from data.library_crypto import CryptoError, decrypt_bundle, encrypt_bundle, is_encrypted
from data.library_io import (apply_import, build_current_bundle, collect_library,
                             write_bundle_file)
from data.library_transfer import TransferError, parse_bundle, plan_import
from data.scan_strategy_store import get_scan_strategy_store
from data.strategy_store import StrategyStore
from ui.dialogs.formula_overlay import TARGET_CHOICES
from ui.dialogs.library_transfer import LibraryExportDialog, LibraryImportDialog
from ui.widgets.hub_layout import (HubItem, build_asset_row, build_plain_row,
                                   build_segment_card)

_SRC_FILTER = {  # 来源筛选值 → (资产 source 值, 空态文案)
    'all': None, 'market': 'market', 'backtest': 'backtest', 'scan': 'scan', 'hub': 'hub',
}


def save_editor_asset(store, editor, default_source: str = 'hub') -> tuple[dict | None, str]:
    """**编辑器 → 资产**（唯一实现：总库 A 页与浮窗共用）。

    【为什么必须是函数而不是各写一遍】"先过真引擎、err 拦下、逐段窗格、同名覆盖保留来源"
    这几条一旦在浮窗里被写成第二份，两边就会漂（§11.5-11）。

    :param default_source: **新建**资产的来源（覆盖已有资产时一律保留它原来的来源）。
        浮窗「💾 存当前函数」会把**当前页**的来源带进来（行情页=market / M1=backtest / M2M3=scan），
        否则"在行情页存的公式"会被记成"总库新建"，来源筛选里就找不到了。
    :return: `(资产, 一行补充说明)`；失败 = `(None, 给人看的原因)`
    """
    payload = editor.to_payload()
    if payload is None:
        return None, '⚠ 名称和函数段都不能是空的'
    state, msg = editor.check()
    editor.show_check(state, msg)
    if state == 'err':
        return None, '⚠ 语法未通过 —— 先看检测结果'
    existing = store.get_by_name(payload['name'])
    targets = list(payload['targets'])
    # ⚠ **逐段**带窗格（由编辑器给出）—— 全塞同一个 target 会把行情页配方的
    #   `sub1`/`main` 分段压成同一个（静默丢数据，§11.5-110）。
    segments = [{'text': t, 'target': g} for t, g in zip(payload['texts'], targets)]
    saved = store.upsert({'name': payload['name'], 'segments': segments,
                          'params_text': payload['params_text'],
                          'source': (existing.get('source') if existing is not None
                                     else (default_source or 'hub'))})
    note = ''
    if len(set(targets)) > 1:
        note = '；逐段窗格：' + ' / '.join(TARGET_LABELS.get(g, g) for g in targets)
    return saved, note


TARGET_LABELS = {value: label for label, value in TARGET_CHOICES}


def confirm_and_delete_asset(parent, store, asset_id: str, say) -> bool:
    """带**分级确认**的删除（§10-10）：无引用 = 二次确认；有引用 = 键入「删除」+ 列引用清单。

    **唯一实现** —— 总库 A 页与浮窗都调它。两套确认 = 迟早有一处忘了要"键入删除"，
    而那正是防手残的最后一道闸。
    :return: 是否真的删掉了
    """
    asset = store.get(asset_id)
    if asset is None:
        return False
    refs = hub_assets.ref_counts(asset_id)
    m1, m2m3 = refs['m1'], refs['m2m3']
    if m1 or m2m3:
        lines = (['单股回测策略 ' + '、'.join(f'「{x}」' for x in m1)] if m1 else []) \
              + (['筛选与广度方案 ' + '、'.join(f'「{x}」' for x in m2m3)] if m2m3 else [])
        typed, ok = QInputDialog.getText(
            parent, '删除被引用的函数',
            f"⚠ 「{asset.get('name')}」正被 {' 和 '.join(lines)} 引用。\n\n"
            "删除后这些方案仍用各自保存时的旧版函数（不受影响），"
            "但会失去与总库的关联。\n\n请键入「删除」确认：")
        if not ok or (typed or '').strip() != '删除':
            say('已取消删除')
            return False
    else:
        reply = QMessageBox.question(
            parent, '删除函数',
            f"确定删除「{asset.get('name')}」？\n它没有被任何方案引用，删除后不可恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return False
    removed, _refs = hub_assets.delete_asset(store, asset_id)
    say('✅ 已删除' if removed else '⚠ 删除失败（见日志）')
    return removed


class HubFlow:
    """总库行为：刷新 / 选中 / 编辑 / 保存 / 删除 / 复制 / 全库体检 / 送 ↗。"""

    def __init__(self, page):
        self.p = page
        self._selected_id = ''
        self._selected_key = ''
        self._selected_plan: dict | None = None
        self._editing = False
        # ★1.61 / §7-B16：引用表（一次读盘的结果，见 `hub_assets.ref_map`）。
        #   列表每条都要引用数 ⇒ 绝不能在循环里逐条 `ref_counts()`（那是每敲一个字读盘几十次）。
        self._refs: dict = {}

    @property
    def selected_key(self) -> str:
        return self._selected_key

    # ---------------- 数据 ----------------
    def store(self):
        return get_formula_store()

    def _assets(self) -> list[dict]:
        """按筛选 + 排序给出当前应显示的资产（**口径在 `hub_assets.query`，与浮窗共用**）。"""
        return hub_assets.query(self.store(), _SRC_FILTER.get(self.p.filter_src, None),
                                self.p.filter_text, self.p.sort_key, self._refs)

    @staticmethod
    def _plan_key(plan: dict) -> str:
        return f"plan:{plan.get('kind')}:{plan.get('id')}"

    def _all_plans(self) -> list[dict]:
        """读取 M1 / M2·M3 方案（只做展示与导出，不在总库里运行）。"""
        from data.library_transfer import plan_item_from_record
        try:
            from data.strategy_store import StrategyStore
            from data.scan_strategy_store import get_scan_strategy_store
        except Exception:  # noqa: BLE001
            return []
        out: list[dict] = []
        try:
            for record in StrategyStore().data.get("strategies", []):
                try:
                    out.append(plan_item_from_record("backtest", record))
                except Exception:  # noqa: BLE001 —— 坏方案不拖垮总库列表
                    continue
            for record in get_scan_strategy_store().data.get("strategies", []):
                try:
                    out.append(plan_item_from_record("scan", record))
                except Exception:  # noqa: BLE001
                    continue
        except Exception:  # noqa: BLE001
            return out
        return out

    def _plans(self) -> list[dict]:
        """按当前 tab / 来源 / 搜索过滤方案；这就是“当前筛选方案”的上下文。"""
        if self.p.hub_tab == 'function':
            return []
        src = self.p.filter_src
        plans = self._all_plans()
        if src == 'backtest':
            plans = [x for x in plans if x.get('kind') == 'backtest']
        elif src == 'scan':
            plans = [x for x in plans if x.get('kind') == 'scan']
        elif src in ('market', 'hub'):
            plans = []
        q = str(self.p.filter_text or '').strip().lower()
        if q:
            plans = [x for x in plans
                     if q in str(x.get('name') or '').lower()
                     or q in str(x.get('kind') or '').lower()]
        return plans

    def _update_tabs(self, n_functions: int, n_plans: int) -> None:
        self.p.btn_tab_all.setText(f'全部 {n_functions + n_plans}')
        self.p.btn_tab_function.setText(f'函数 {n_functions}')
        self.p.btn_tab_plan.setText(f'方案 {n_plans}')

    def _plan_meta(self, plan: dict) -> str:
        kind = '单股回测' if plan.get('kind') == 'backtest' else '筛选方案'
        payload = plan.get('payload') or {}
        if plan.get('kind') == 'backtest':
            segs = payload.get('segments') or []
            n_cond = len((payload.get('condition_buy') or {}).get('conditions') or [])
            n_cond += len((payload.get('condition_sell') or {}).get('conditions') or [])
            ref = str(payload.get('asset_id') or '')
            ref_name = self.store().get(ref).get('name') if ref and self.store().get(ref) else '内联函数'
            return f"{kind} · {len(segs)} 段 · {n_cond} 个条件 · 引用「{ref_name}」"
        cfg = payload.get('config') or {}
        formula = str(cfg.get('formula') or '').strip()
        n_th = len(cfg.get('thresholds') or {})
        ref = str(cfg.get('asset_id') or '')
        ref_name = self.store().get(ref).get('name') if ref and self.store().get(ref) else '内联函数'
        return f"{kind} · {len(formula)} 字条件 · {n_th} 项阈值 · 引用「{ref_name}」"

    # ---------------- 列表 / 详情 ----------------
    def refresh(self, keep: str = None) -> None:
        """重建列表 + 详情（迁移兜底：幂等，已迁移 = 纯读）。"""
        ensure_hub_migration()
        self._refs = hub_assets.ref_map()      # 一次读盘（列表 + 排序 + 详情共用这一张表）
        assets = self._assets() if self.p.hub_tab in ('all', 'function') else []
        plans = self._plans() if self.p.hub_tab in ('all', 'plan') else []
        function_keys = {f"function:{a['id']}" for a in assets}
        plan_keys = {self._plan_key(x) for x in plans}
        selected = str(keep or self._selected_key or '')
        if selected and not selected.startswith(('function:', 'plan:')):
            selected = f"function:{selected}"
        if selected not in function_keys | plan_keys:
            if assets:
                selected = f"function:{assets[0]['id']}"
            elif plans:
                selected = self._plan_key(plans[0])
            else:
                selected = ''
        self._selected_key = selected
        self._selected_id = selected[9:] if selected.startswith('function:') else ''
        self._selected_plan = next(
            (x for x in plans if self._plan_key(x) == selected), None)
        self._rebuild_list(assets, plans)
        self._render_detail()
        n_all_f = len(self.store().all())
        n_all_p = len(self._all_plans())
        self._update_tabs(n_all_f, n_all_p)
        self.p.lbl_stat.setText(
            f'共 {n_all_f} 个函数 / {n_all_p} 个方案 · 当前显示 {len(assets) + len(plans)} 项')

    def _rebuild_list(self, assets: list[dict], plans: list[dict]) -> None:
        lay = self.p.list_lay
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not assets and not plans:
            text = ('没有匹配的方案 —— 去回测或筛选页保存一个方案。'
                    if self.p.hub_tab == 'plan'
                    else '没有匹配的函数 —— 点「＋ 新建函数」，或去行情/回测页把现成的存进来。')
            empty = QLabel(text)
            empty.setWordWrap(True)
            empty.setStyleSheet("font-size:12px; color:#8A94A6; padding:6px 2px;")
            lay.addWidget(empty)
        for asset in assets:
            lay.addWidget(self._build_item(asset))
        for plan in plans:
            lay.addWidget(self._build_plan_item(plan))
        lay.addStretch()

    def _build_item(self, asset: dict) -> HubItem:
        """一行资产 —— **画法在 `hub_layout.build_asset_row`**（与浮窗列表同一张脸）。"""
        refs = hub_assets.ref_counts(asset['id'], self._refs)
        n_refs = len(refs['m1']) + len(refs['m2m3'])
        return build_asset_row(
            asset, n_refs, self.select, f"function:{asset['id']}" == self._selected_key,
            row_id=f"function:{asset['id']}")

    def _build_plan_item(self, plan: dict) -> HubItem:
        kind = '单股回测' if plan.get('kind') == 'backtest' else '筛选方案'
        return build_plain_row(
            self._plan_key(plan), str(plan.get('name') or '未命名方案'),
            self._plan_meta(plan), self.select,
            self._plan_key(plan) == self._selected_key, badge=kind)

    def select(self, key: str) -> None:
        if key.startswith('plan:'):
            self._selected_key = key
            self._selected_id = ''
            self._selected_plan = next(
                (x for x in self._all_plans() if self._plan_key(x) == key), None)
        else:
            self._selected_key = key if key.startswith('function:') else f"function:{key}"
            self._selected_id = self._selected_key[9:]
            self._selected_plan = None
        self._editing = False
        self.p.show_detail()
        self.refresh(keep=self._selected_key)

    def _render_detail(self) -> None:
        if self._selected_plan is not None:
            self._render_plan_detail(self._selected_plan)
            return
        self._restore_function_actions()
        asset = self.store().get(self._selected_id)
        if asset is None:
            self.p.d_name.setText('—')
            self.p.d_meta.setText('还没有任何函数 —— 点左侧「＋ 新建函数」。')
            self.p.d_segs_title.setText('函数段（每段目标窗格在标签上）')
            self.p.d_segs_clear()
            self.p.d_refs.setText('')
            self.p.d_src.setText('')
            self.p.d_state.setText('')
            return
        self.p.d_name.setText(str(asset.get('name') or '未命名'))
        self.p.d_src.setText(f"<span style='background:#EEF1F6; color:#616B7A;"
                             f"border-radius:8px; padding:1px 8px;'>"
                             f"{SOURCE_LABELS.get(asset.get('source'), '—')}</span>")
        self.p.d_state.setText('')
        segs = asset.get('segments') or []
        self.p.d_meta.setText(
            f"{len(segs)} 段 · 参数：{asset.get('params_text') or '—'} · "
            f"最近使用：{asset.get('used_at') or '—（从未载入）'} · 更新于：{asset.get('updated_at') or '—'}")
        self.p.d_segs_clear()
        for i, seg in enumerate(segs):
            self.p.d_segs_add(build_segment_card(
                i, str(seg.get('text') or ''),
                self.p.target_label(str(seg.get('target') or 'main'))))
        refs = hub_assets.ref_counts(asset['id'], self._refs)
        m1, m2m3 = refs['m1'], refs['m2m3']
        if m1 or m2m3:
            lines = (['单股回测策略：' + '、'.join(f'「{x}」' for x in m1)] if m1 else []) \
                  + (['筛选与广度方案：' + '、'.join(f'「{x}」' for x in m2m3)] if m2m3 else [])
            self.p.d_refs.setText('被引用（只读；删除前会先提示）—— ' + '；'.join(lines))
        else:
            self.p.d_refs.setText('被引用（只读）：暂无 —— 独立的自由函数，删除只需二次确认。')

    def _restore_function_actions(self) -> None:
        for button in (self.p.btn_edit, self.p.btn_send_market,
                       self.p.btn_send_backtest, self.p.btn_send_scan,
                       self.p.btn_copy, self.p.btn_delete):
            button.setVisible(True)
        self.p.d_state.setText('')

    def _render_plan_detail(self, plan: dict) -> None:
        """方案展示态：只读；编辑/运行仍在各自页面，不在这里做。"""
        for button in (self.p.btn_edit, self.p.btn_send_market,
                       self.p.btn_send_backtest, self.p.btn_send_scan,
                       self.p.btn_copy, self.p.btn_delete):
            button.setVisible(False)
        kind = '单股回测' if plan.get('kind') == 'backtest' else '筛选方案'
        payload = plan.get('payload') or {}
        self.p.d_name.setText(str(plan.get('name') or '未命名方案'))
        self.p.d_src.setText(
            f"<span style='background:#FBF5E8; color:#9F763B;"
            f"border-radius:8px; padding:1px 8px;'>{kind}</span>")
        self.p.d_state.setText('只读')
        self.p.d_meta.setText(self._plan_meta(plan))
        self.p.d_segs_title.setText('方案内容（只读；编辑去对应功能页）')
        self.p.d_segs_clear()
        if plan.get('kind') == 'backtest':
            function = str(payload.get('function') or '')
            if function:
                self.p.d_segs_add(build_segment_card(
                    0, function, '内联函数快照'))
            self.p.d_segs_add(build_segment_card(
                1, str(payload.get('start_date') or '—') + ' ~ '
                   + str(payload.get('end_date') or '—'), '回测区间'))
        else:
            cfg = payload.get('config') or {}
            formula = str(cfg.get('formula') or '—')
            self.p.d_segs_add(build_segment_card(
                0, formula, '筛选条件'))
            self.p.d_segs_add(build_segment_card(
                1, f"阈值 {len(cfg.get('thresholds') or {})} 项 · 范围 {cfg.get('scope', '—')}",
                '扫描配置'))
        self.p.d_refs.setText(
            '这是方案定义。总库只负责查看与导出；运行、编辑请去「单股回测」或'
            '「全市场筛选」页。导出时方案与函数仍在两个独立 section。')

    # ---------------- 编辑 / 保存 ----------------
    def new_asset(self) -> None:
        self._selected_id = ''
        self._selected_key = ''
        self._selected_plan = None
        self.p._on_tab('function')
        self._editing = True
        self.p.editor.new_asset()
        self.p.show_editor()

    def edit(self) -> None:
        asset = self.store().get(self._selected_id)
        if asset is None or self._selected_plan is not None:
            return
        self._editing = True
        self.p.editor.load_asset(asset)
        self.p.show_editor()

    def cancel_edit(self) -> None:
        self._editing = False
        self.p.show_detail()
        self.refresh(keep=self._selected_key)

    def save(self) -> None:
        """保存（同名覆盖 = 用户直觉）；**先过真引擎**，err 拦下、warn 放行并点名。

        ⚠ 落库实现只有一份 = 模块级 `save_editor_asset()`（浮窗的「💾 保存」也调它）。
        """
        saved, note = save_editor_asset(self.store(), self.p.editor)
        if saved is None:
            self.p.say(note)
            return
        self._selected_id = saved['id']
        self._editing = False
        self.p.show_detail()
        self.refresh(keep=f"function:{saved['id']}")  # 先刷新（顺带重算 `_refs`），再取引用数
        refs = hub_assets.ref_counts(saved['id'], self._refs)
        n_refs = len(refs['m1']) + len(refs['m2m3'])
        extra = (f'；{n_refs} 个方案引用它，仍用各自保存时的旧版（载入时会提示更新）'
                 if n_refs else '')
        self.p.say(f'✅ 已保存到函数库「{saved["name"]}」{extra}{note}')

    # ---------------- 删除 / 复制 / 体检 ----------------
    def delete(self) -> None:
        """删除（分级确认在 `confirm_and_delete_asset`，与浮窗共用）。"""
        if self._selected_plan is not None:
            self.p.say('方案请在对应功能页管理；总库只负责查看与导出。')
            return
        if confirm_and_delete_asset(self.p, self.store(), self._selected_id, self.p.say):
            self._selected_id = ''
            self._selected_key = ''
            self.refresh()

    def copy(self) -> None:
        import copy as _copy
        if self._selected_plan is not None:
            self.p.say('方案请在对应功能页复制；总库只负责查看与导出。')
            return
        asset = self.store().get(self._selected_id)
        if asset is None:
            return
        clone = _copy.deepcopy(asset)
        clone['id'] = ''
        clone['name'] = f"{asset.get('name')} 副本"
        clone['used_at'] = ''
        saved = self.store().upsert(clone)
        self._selected_id = saved['id']
        self._selected_key = f"function:{saved['id']}"
        self.refresh(keep=self._selected_key)
        self.p.say(f'✅ 已复制为「{saved["name"]}」')

    def check_all(self) -> None:
        """全库体检：逐条跑真引擎（纯计算毫秒级；实测变慢再议异步 —— 不许顺手加线程）。"""
        from core.formula.program import parse_program
        store = self.store()
        n_err = n_warn = 0
        for asset in store.all():
            text = '\n'.join(hub_assets.asset_texts(asset))
            state = ''
            if not text.strip():
                state = 'err'
            else:
                try:
                    program = parse_program(text)
                    state = 'warn' if program.unsupported_count else 'ok'
                except Exception:                       # noqa: BLE001 —— 编译失败 = err
                    state = 'err'
            asset['syntax_state'] = state
            n_err += state == 'err'
            n_warn += state == 'warn'
        store.save()
        self.refresh(keep=self._selected_key)
        self.p.say(f'🩺 全库体检完成：{len(store.all())} 个函数，'
                   f'{n_err} 个语法错误、{n_warn} 个非阻断提示'
                   + ('—— 列表已标 ✗/⚠' if (n_err or n_warn) else ''))

    # ---------------- 导出 / 导入（P2）----------------
    def export_library(self) -> None:
        """选择 section/范围/密码 → 构建文件；**不直接 json.dump**（走 library_io）。"""
        try:
            functions, plans = collect_library()
            visible_functions = (self._assets()
                                 if self.p.hub_tab in ('all', 'function') else [])
            visible_plans = (self._plans()
                             if self.p.hub_tab in ('all', 'plan') else [])
        except Exception as e:  # noqa: BLE001
            self.p.say(f'⚠ 读取函数/方案失败：{type(e).__name__}: {e}')
            return
        selected_plan = self._selected_plan
        selected_asset = self.store().get(self._selected_id)
        selected_label = (str(selected_plan.get('name') or '') if selected_plan
                          else str(selected_asset.get('name') or '') if selected_asset
                          else '')
        selected_kind = 'plan' if selected_plan else ('function' if selected_asset else '')
        selected_plan_key = self._selected_key if selected_plan else ''
        dlg = LibraryExportDialog(
            self.p, len(functions), len(visible_functions), selected_label, plans,
            filtered_plan_keys={self._plan_key(x) for x in visible_plans},
            selected_plan_key=selected_plan_key,
            selected_kind=selected_kind)
        if not dlg.exec():
            return
        include_functions, include_plans, scope, plan_ids, password = dlg.selection()
        path, _ = QFileDialog.getSaveFileName(
            self.p, '导出函数库',
            f'jian_library_{time.strftime("%Y%m%d")}.jianlib.json',
            'Jian 函数库 (*.jianlib.json);;JSON (*.json)')
        if not path:
            return
        function_ids = None
        if include_functions and scope == 'filtered':
            function_ids = [str(a.get('id')) for a in visible_functions]
        elif include_functions and scope == 'selected':
            if selected_kind == 'function' and self._selected_id:
                function_ids = [self._selected_id]
            else:
                function_ids = []
        try:
            bundle = build_current_bundle(
                include_functions=include_functions,
                include_plans=include_plans,
                app_version='', exported_at='', function_ids=function_ids,
                plan_ids=plan_ids if include_plans else None)
            if password:
                bundle = encrypt_bundle(bundle, password)
            write_bundle_file(path, bundle)
        except (TransferError, CryptoError, OSError, ValueError) as e:
            self.p.say(f'⚠ 导出失败：{e}')
            return
        n_f = (len(function_ids) if include_functions and function_ids is not None
               else len(functions) if include_functions else 0)
        n_p = len(plan_ids) if include_plans else 0
        extra = '（密码加密）' if password else ''
        self.p.say(f'✅ 已导出函数 {n_f} 条、方案 {n_p} 条{extra} → {path}')

    def import_library(self) -> None:
        """选文件 → 必要时解密 → 预览 → 用户确认 → 备份后分区导入。"""
        path, _ = QFileDialog.getOpenFileName(
            self.p, '导入函数库', '', 'Jian 函数库 (*.jianlib.json);;JSON (*.json)')
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
        except OSError as e:
            QMessageBox.warning(self.p, '无法导入', f'文件无法读取：{e}')
            return
        if is_encrypted(raw):
            password, ok = QInputDialog.getText(
                self.p, '加密函数库', '请输入导出时设置的密码：',
                QLineEdit.EchoMode.Password)
            if not ok:
                return
            try:
                raw = decrypt_bundle(raw, password)
            except CryptoError as e:
                QMessageBox.warning(self.p, '无法解密', str(e))
                return
        report = parse_bundle(raw)
        if not report.envelope_ok:
            QMessageBox.warning(self.p, '无法导入', report.error or '文件不是有效的函数库包')
            return
        try:
            existing_functions, existing_plans = collect_library()
            plan = plan_import(report, existing_functions=existing_functions,
                               existing_plans=existing_plans)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self.p, '无法导入', f'{type(e).__name__}: {e}')
            return
        dlg = LibraryImportDialog(self.p, report, plan)
        if not dlg.exec():
            return
        include_functions, include_plans = dlg.selection()
        if not include_functions and not include_plans:
            return
        applied = apply_import(
            plan, include_functions=include_functions,
            include_plans=include_plans,
            formula_store=self.store(),
            strategy_store=StrategyStore(),
            scan_store=get_scan_strategy_store())
        self.refresh()
        if applied.errors:
            self.p.say('⚠ 导入未完全成功：' + '；'.join(applied.errors)
                       + (f'；备份：{applied.backup_dir}' if applied.backup_dir else ''))
            return
        self.p.say(f'✅ 导入完成：函数 {applied.functions_imported} 条、'
                   f'方案 {applied.plans_imported} 条；备份：{applied.backup_dir}')

    # ---------------- 送 ↗（只切页+回填，绝不运行）----------------
    def send(self, target: str) -> None:
        if self._selected_plan is not None:
            self.p.say('方案请去对应功能页运行；总库只负责查看与导出。')
            return
        asset = self.store().get(self._selected_id)
        if asset is None:
            return
        n = self.p.main_win.send_asset_to_page(asset, target)
        self.p.say(f'✅ 已切到{self.p.page_label(target)}并载入「{asset.get("name")}」（{n} 段）'
                   if n else '⚠ 目标页不在可载入状态 —— 先切到行情 / 回测 / 扫描页')
