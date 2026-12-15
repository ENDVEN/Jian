"""参数研究 —— **切块与区间**（2026-12-16 重做接线）。

【职责】只管"切块/预设的装载 + 重新切块 + 补指数"，**不再**在页面里造时间轴卡：
  · 时间轴/大图/组合成分/教学浮层全部住 `ui/widgets/sweep_range_dialog.py`；
  · 本件通过 `self._range_dialog.set_payload(payload, closes)` 把数据推给弹窗；
  · 兼容：`self.timeline` 仍指向弹窗大图（旧断言/`sweep_results` 的 `set_marks` 仍可用）。

【口径】切块算法与配对全在 `core.index_regimes`（与离线脚本 `scripts/analyze_index_regimes.py`
同一份）；本件只做"喂序列 / 取 payload / 落缓存 / 回填控件 / 说人话"（§10-4）。
"""
from __future__ import annotations

from core.index_regimes import (SHANGHAI_INDEX_SYMBOL, ZONE_INDEX, IntervalPreset,
                                ensure_payload, index_close_from_lake,
                                kind_entries, load_cache)
from data.sync_service import friendly_fetch_message
from ui.workers import SingleSyncWorker      # ★1.70：一键补指数走全站唯一的线程件

__all__ = ["SweepRegimesMixin", "FOLD_KIND"]

# ★1.70 / §11.5-129：**"没有切块"时的兜底口径** —— 用户实测（2026-10-11）：
#   本机从没下过上证指数 ⇒ 切块算不出来 ⇒ **窗口下拉是空的**，四个日期格还是控件初值
#   ⇒ 用户原话"样本区间根本选不了"（整页被锁死）。本兜底**不需要任何指数数据**，
#   只用"所选标的本机数据的日期范围"对折：前半段调参、后半段验证 —— 离线也能开跑。
FOLD_KIND = "fold"
_FOLD_ENTRY = {
    "kind": FOLD_KIND,
    "label": "按本机数据对折（无需切块）",
    "why": "把所选标的本机数据的日期范围按中点拆两半：前半段调参、后半段验证。"
           "不走切块缓存 ⇒ 没有上证指数数据时也能开始。",
}


class SweepRegimesMixin:
    """区间侧方法集（宿主 = `ui.views.param_sweep.ParamSweepView`）。"""

    # ================= 切块 / 预设的装载 =================
    @staticmethod
    def _entries_for(presets) -> list[dict]:
        """口径下拉条目 = 三类 regime（`core.kind_entries` 组织）+ **兜底「按本机数据对折」**。

        ★1.70 / §11.5-129：为什么"对折"要**常驻**而不是只在空缓存时加 —— 三种 regime 口径都
        依赖切块缓存，而缓存必须有上证指数日线才能算；新机器/没下过指数的机器上它是空的
        ⇒ 窗口下拉空、四格还是控件初值 ⇒ 用户"样本区间根本选不了"（整页锁死）。
        "对折"只用**所选标的本机数据的日期范围**，离线可用 ⇒ 给用户一条**总能走的路**。
        """
        return kind_entries(presets) + [dict(_FOLD_ENTRY)]

    def _push_payload(self, payload, closes) -> None:
        """把切块数据推给新区间详情弹窗（兼容旧 `timeline` 别名）。"""
        dlg = getattr(self, "_range_dialog", None)
        if dlg is not None:
            dlg.set_payload(payload, closes)
            return
        timeline = getattr(self, "timeline", None)
        if timeline is not None:
            timeline.set_payload(payload, closes)

    def _load_regimes(self) -> None:
        payload = load_cache()
        presets = self._payload_presets(payload)
        # ★R2：口径条（单边上涨 / 单边下跌 / 震荡箱体 + 各自最近一对 + why）由 core 组织
        #   —— "下拉怎么分组"是数据语义，不许在 UI 里重写一份（§10：口径唯一真源）。
        self.form.set_regime_presets(presets, self._entries_for(presets))
        # ★R3：时间轴要**价格线**（"看得懂"的第一要素）—— 取口与离线脚本共用
        self._push_payload(payload, index_close_from_lake(self._lake))

    @staticmethod
    def _payload_presets(payload: dict | None) -> list[IntervalPreset]:
        """缓存 payload → 预设对象列表（**原样**，不拼标签、不塞"自定义"）。"""
        return [IntervalPreset(p["key"], p["label"], p["is_start"], p["is_end"],
                               p["oos_start"], p["oos_end"], bool(p.get("default")))
                for p in ((payload or {}).get("presets") or [])
                if isinstance(p, dict) and p.get("is_start") and p.get("key") != "fold"]

    def _rebuild_regimes(self, path: str | None = None) -> str:
        """★R3 ·「⟳ 重新切块」：按本机上证日线重算切块 + 配对 + 落缓存 + 刷新（左栏 + 弹窗）。

        :param path: 缓存落点（**冒烟注入临时目录**用；None = 用户数据目录）
        :return: 一句话回执（同时写进弹窗预设卡与左栏数据回执 —— 用户能复述、断言能读）
        """
        s = index_close_from_lake(self._lake)
        if s is None or not len(s):
            msg = (f"数据湖里没有上证指数日线（{ZONE_INDEX}/{SHANGHAI_INDEX_SYMBOL}）—— "
                   "点右边「⬇ 下载上证指数」一键补上（补完会自动重切）；"
                   "或把口径改成「按本机数据对折」，不需要指数数据也能开始。")
            return self._recut_receipt(msg, need_index=True)
        payload, _hit = ensure_payload(s, path=path, force=True)
        presets = self._payload_presets(payload)
        self.form.set_regime_presets(presets, self._entries_for(presets))
        self._push_payload(payload, s)
        msg = (f"切块已重算：{len(payload['segments'])} 段 · {len(payload['presets'])} 对预设"
               f"（数据到 {payload['data_end']}）")
        return self._recut_receipt(msg, need_index=False)

    # ---------- 卡内回执 + 一键补指数（★1.70 / §11.5-129）----------
    def _recut_receipt(self, msg: str, *, need_index: bool) -> str:
        """回执写在预设卡内（按钮下方），并决定「⬇ 下载上证指数」露不露面。返回 msg。"""
        lbl = getattr(self, "lbl_recut", None)
        if lbl is not None:
            lbl.setText(msg)
            lbl.setToolTip(msg)
            lbl.setVisible(True)
            lbl.setStyleSheet("font-size:11.5px; padding:0 2px; color: "
                              + ("#C62828" if need_index else "#2E7D32"))
        self.form.set_data_receipt(msg)              # 左栏那份照旧（别处会看它）
        btn = getattr(self, "btn_fetch_index", None)
        if btn is not None:
            btn.setVisible(bool(need_index))
        return msg

    def _fetch_index_then_recut(self) -> None:
        """★1.70：一键补上证指数日线 ⇒ **补完自动重切**（把"缺数据"从死路变成一步可解）。"""
        worker = getattr(self, "_index_worker", None)
        if worker is not None and worker.isRunning():
            return                                     # 防重复点击（同一只不并发拉）
        self._recut_receipt(f"正在下载上证指数日线（{SHANGHAI_INDEX_SYMBOL}）…",
                            need_index=True)
        btn = getattr(self, "btn_fetch_index", None)
        if btn is not None:
            btn.setEnabled(False)
        self._index_worker = SingleSyncWorker(SHANGHAI_INDEX_SYMBOL, zone=ZONE_INDEX,
                                              parent=self)
        self._index_worker.finished.connect(self._on_index_fetched)
        self._index_worker.start()

    def _on_index_fetched(self, result: dict) -> None:
        """下载回包：成功 ⇒ **自动重切**；失败 ⇒ 说人话 + 保留下载按钮（可重试）。"""
        btn = getattr(self, "btn_fetch_index", None)
        if btn is not None:
            btn.setEnabled(True)
        if not (result or {}).get("ok"):
            reason = friendly_fetch_message(SHANGHAI_INDEX_SYMBOL, result or {})
            self._recut_receipt(f"上证指数下载没成功：{reason} —— 可再点一次重试，"
                                "或到 🗄 数据管理 用「指数预设」批量补", need_index=True)
            return
        self._rebuild_regimes()                        # 补完就地重切（用户不用再点一次）
