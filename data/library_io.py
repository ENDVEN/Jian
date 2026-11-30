# data/library_io.py
"""函数总库迁移包的 IO/落盘层（P2）：读取、备份、批量写入。

安全校验在 `data/library_transfer.py`；本模块只接收**已生成的 ImportPlan**。
所有写操作先备份三库；单个 section 失败只恢复该 section。
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from config import settings
from data.formula_store import get_formula_store
from data.library_transfer import (BundleReport, ImportPlan, build_bundle,
                                   parse_bundle, plan_item_from_record)
from data.scan_strategy_store import ScanStrategyStore, get_scan_strategy_store
from data.strategy_store import StrategyStore

__all__ = [
    "LibraryPaths", "ApplyReport", "collect_library", "build_current_bundle",
    "write_bundle_file", "read_bundle_file", "backup_library", "apply_import",
]


@dataclass
class LibraryPaths:
    formula: Path
    backtest: Path
    scan: Path


@dataclass
class ApplyReport:
    backup_dir: str = ""
    functions_imported: int = 0
    plans_imported: int = 0
    restored: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _paths(formula_store=None, strategy_store=None, scan_store=None) -> LibraryPaths:
    formula_store = formula_store or get_formula_store()
    strategy_store = strategy_store or StrategyStore()
    scan_store = scan_store or get_scan_strategy_store()
    return LibraryPaths(Path(formula_store.path), Path(strategy_store.path),
                        Path(scan_store.path))


def collect_library(formula_store=None, strategy_store=None, scan_store=None,
                    function_ids=None, plan_ids=None):
    """收集当前三库的函数/方案；不写盘；可按函数/方案 id 子集导出。"""
    formula_store = formula_store or get_formula_store()
    strategy_store = strategy_store or StrategyStore()
    scan_store = scan_store or get_scan_strategy_store()
    allowed = set(function_ids) if function_ids is not None else None
    functions = [dict(item) for item in formula_store.all()
                 if allowed is None or str(item.get("id")) in allowed]
    plans = [plan_item_from_record("backtest", item)
             for item in strategy_store.data.get("strategies", [])]
    plans += [plan_item_from_record("scan", item)
              for item in scan_store.data.get("strategies", [])]
    if plan_ids is not None:
        allowed_plans = {(str(kind), str(pid)) for kind, pid in plan_ids}
        plans = [p for p in plans
                 if (str(p.get("kind")), str(p.get("id"))) in allowed_plans]
    return functions, plans


def build_current_bundle(*, include_functions: bool = True,
                         include_plans: bool = True,
                         app_version: str = "",
                         exported_at: str = "",
                         formula_store=None, strategy_store=None,
                         scan_store=None, function_ids=None,
                         plan_ids=None) -> dict:
    functions, plans = collect_library(formula_store, strategy_store, scan_store,
                                       function_ids=function_ids,
                                       plan_ids=plan_ids)
    return build_bundle(functions, plans, app_version=app_version or settings.APP_VERSION,
                        include_functions=include_functions,
                        include_plans=include_plans,
                        exported_at=exported_at or time.strftime("%Y-%m-%dT%H:%M:%S"))


def write_bundle_file(path: str | Path, bundle: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(bundle, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, target)


def read_bundle_file(path: str | Path) -> BundleReport:
    try:
        return parse_bundle(Path(path).read_bytes())
    except OSError as e:
        return BundleReport(False, f"文件无法读取: {type(e).__name__}: {e}")


def backup_library(root: str | Path = None, formula_store=None,
                   strategy_store=None, scan_store=None) -> Path:
    """备份三库 + manifest；返回备份目录。备份失败由调用方中止导入。"""
    base = Path(root) if root else Path(settings.USER_DATA_DIR) / "library_backups"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    session = base / stamp
    n = 1
    while session.exists():
        session = base / f"{stamp}_{n}"
        n += 1
    session.mkdir(parents=True, exist_ok=False)
    paths = _paths(formula_store, strategy_store, scan_store)
    manifest = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "files": {}}
    for key, source in (("formula", paths.formula),
                        ("backtest", paths.backtest),
                        ("scan", paths.scan)):
        if source.exists():
            target = session / source.name
            shutil.copy2(source, target)
            manifest["files"][key] = target.name
        else:
            manifest["files"][key] = ""
    (session / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return session


def _restore(target: Path, backup: Path) -> None:
    if backup.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup, target)
    elif target.exists():
        target.unlink()


def apply_import(plan: ImportPlan, *, include_functions: bool = True,
                 include_plans: bool = True, backup_root: str | Path = None,
                 formula_store=None, strategy_store=None,
                 scan_store=None) -> ApplyReport:
    """执行导入计划：先备份；函数/方案各自写，失败只恢复对应 section。"""
    formula_store = formula_store or get_formula_store()
    strategy_store = strategy_store or StrategyStore()
    scan_store = scan_store or get_scan_strategy_store()
    paths = _paths(formula_store, strategy_store, scan_store)
    report = ApplyReport()
    try:
        report.backup_dir = str(backup_library(
            backup_root, formula_store, strategy_store, scan_store))
    except Exception as e:  # noqa: BLE001 —— 没备份成功绝不写库
        report.errors.append(f"备份失败，未写库: {type(e).__name__}: {e}")
        return report
    session = Path(report.backup_dir)

    if include_functions and plan.functions:
        try:
            if not formula_store.import_items(plan.functions):
                raise OSError("函数库写入失败")
            report.functions_imported = len(plan.functions)
        except Exception as e:  # noqa: BLE001
            _restore(paths.formula, session / paths.formula.name)
            report.restored.append("functions")
            report.errors.append(f"函数导入失败: {type(e).__name__}: {e}")
            # 函数失败时方案引用无法保证，跳过方案，避免留下悬挂引用。
            return report

    if include_plans and plan.plans:
        try:
            m1 = [p for p in plan.plans if p.get("kind") == "backtest"]
            scan = [p for p in plan.plans if p.get("kind") == "scan"]
            if m1 and not strategy_store.import_items(m1):
                raise OSError("单股回测方案库写入失败")
            if scan and not scan_store.import_items(scan):
                raise OSError("筛选方案库写入失败")
            report.plans_imported = len(plan.plans)
        except Exception as e:  # noqa: BLE001
            _restore(paths.backtest, session / paths.backtest.name)
            _restore(paths.scan, session / paths.scan.name)
            report.restored.extend(["backtest", "scan"])
            report.errors.append(f"方案导入失败: {type(e).__name__}: {e}")
    return report
