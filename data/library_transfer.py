# data/library_transfer.py
"""函数总库迁移包的**纯逻辑层**（P1 · 零 Qt / 零 IO）。

一个包 = `sections.functions` + `sections.plans`，两个 section 各自校验；
方案只带定义（M1 策略 / M2·M3 筛选方案），不带回测 results。
本模块只负责 build / inspect / plan_import，落盘与 UI 由调用方负责。
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from core.formula.program import FormulaProgramError, parse_program
from data.formula_store import SOURCE_LABELS, VALID_TARGETS

__all__ = [
    "BUNDLE_FORMAT", "BUNDLE_SCHEMA", "FUNCTIONS_SCHEMA", "PLANS_SCHEMA",
    "TransferError", "Issue", "SectionReport", "BundleReport", "ImportPlan",
    "canonical_json", "sha256_text", "section_digest", "build_bundle",
    "parse_bundle", "plan_import", "plan_item_from_record",
]

BUNDLE_FORMAT = "jian.function-library"
BUNDLE_SCHEMA = 1
FUNCTIONS_SCHEMA = 1
PLANS_SCHEMA = 1

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 2000
MAX_SEGMENTS = 32
MAX_SEGMENT_CHARS = 4000
MAX_PARAMS_CHARS = 2000
MAX_NAME_CHARS = 80
MAX_TEXT_CHARS = 256
MAX_PLAN_PAYLOAD_BYTES = 256 * 1024
MAX_PLAN_DEPTH = 8

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_PLAN_KINDS = ("backtest", "scan")
_FUNCTION_KEYS = {"id", "name", "segments", "params_text", "source",
                  "created_at", "updated_at"}
_PLAN_KEYS = {"kind", "id", "name", "payload", "created_at", "updated_at"}
_M1_KEYS = {"asset_id", "segments", "function", "params_text",
            "condition_buy", "condition_sell", "risk", "index", "fill",
            "start_date", "end_date", "symbol", "note"}
_SCAN_CONFIG_KEYS = {"scope", "index_code", "formula", "params",
                     "thresholds", "adjust", "asset_id"}
_TOP_KEYS = {"format", "bundle_schema", "app_version", "exported_at",
             "source", "sections", "integrity"}
_SECTION_KEYS = {"schema_version", "items"}
_INTEGRITY_KEYS = {"algorithm", "functions", "plans"}


class TransferError(ValueError):
    """导出/解析时不可继续的错误（调用方转成人话）。"""


@dataclass
class Issue:
    section: str
    code: str
    message: str
    index: int | None = None


@dataclass
class SectionReport:
    key: str
    present: bool = False
    schema_version: int = 0
    items: list[dict] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    checksum_ok: bool = False
    compatible: bool = True

    @property
    def ok(self) -> bool:
        return (self.present and self.compatible and self.checksum_ok
                and not self.issues)

    @property
    def can_preview(self) -> bool:
        """有可展示的内容即可预览；真正能否导入看 `ok` / 调用方的 partial 开关。"""
        return self.present and self.compatible


@dataclass
class BundleReport:
    envelope_ok: bool
    error: str = ""
    sections: dict[str, SectionReport] = field(default_factory=dict)
    raw: dict | None = None

    def section(self, key: str) -> SectionReport:
        return self.sections.get(key) or SectionReport(key)


@dataclass
class ImportPlan:
    functions: list[dict] = field(default_factory=list)
    plans: list[dict] = field(default_factory=list)
    skipped_functions: int = 0
    skipped_plans: int = 0
    id_map: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _reject_constant(value: str):
    raise TransferError(f"非法 JSON 常量: {value}")


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise TransferError(f"JSON 重复 key: {key}")
        out[key] = value
    return out


def canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as e:
        raise TransferError(f"无法规范化 JSON: {type(e).__name__}: {e}") from None


def sha256_text(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def section_digest(section: dict) -> str:
    if not isinstance(section, dict):
        raise TransferError("section 不是对象")
    body = {k: v for k, v in section.items() if k != "integrity"}
    return sha256_text(canonical_json(body))


def _text(value, *, limit: int = MAX_TEXT_CHARS) -> str:
    if not isinstance(value, str):
        raise TransferError("必须是字符串")
    value = value.strip()
    if len(value) > limit:
        raise TransferError(f"超过 {limit} 字符")
    if "\x00" in value:
        raise TransferError("含 NUL 字符")
    return value


def _name(value) -> str:
    value = _text(value, limit=MAX_NAME_CHARS)
    if not value:
        raise TransferError("名称不能为空")
    return value


def _identifier(value) -> str:
    value = str(value or "").strip()
    if not _ID_RE.match(value):
        raise TransferError("id 只允许 1–64 位字母/数字/下划线/连字符")
    return value


def _check_depth(value, depth: int = 0):
    if depth > MAX_PLAN_DEPTH:
        raise TransferError(f"嵌套超过 {MAX_PLAN_DEPTH} 层")
    if isinstance(value, dict):
        for key, item in value.items():
            _check_depth(key, depth + 1)
            _check_depth(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_depth(item, depth + 1)


def _check_plan_payload_size(payload: dict):
    _check_depth(payload)
    if len(canonical_json(payload).encode("utf-8")) > MAX_PLAN_PAYLOAD_BYTES:
        raise TransferError("方案 payload 超过大小上限")


def _parse_formula(texts: list[str], *, field_name: str = "函数"):
    joined = "\n".join(t for t in texts if str(t).strip())
    if not joined:
        raise TransferError(f"{field_name}为空")
    try:
        parse_program(joined)
    except FormulaProgramError as e:
        raise TransferError(f"{field_name}语法错误: {e}") from None
    except Exception as e:  # noqa: BLE001 —— 引擎异常也按不可解析处理
        raise TransferError(f"{field_name}无法解析: {type(e).__name__}: {e}") from None


def _clean_function(item: dict, index: int, *, for_export: bool = False) -> dict:
    if not isinstance(item, dict):
        raise TransferError(f"第 {index + 1} 条函数不是对象")
    allowed = _FUNCTION_KEYS | ({"used_at", "syntax_state"} if for_export else set())
    unknown = set(item) - allowed
    if unknown:
        raise TransferError(f"第 {index + 1} 条函数含未知字段: {sorted(unknown)}")
    return {
        "id": _identifier(item.get("id")),
        "name": _name(item.get("name")),
        "segments": normalize_export_segments(item.get("segments"), index),
        "params_text": _text(item.get("params_text", ""), limit=MAX_PARAMS_CHARS),
        "source": _source(item.get("source")),
        "created_at": _text(item.get("created_at", ""), limit=MAX_TEXT_CHARS),
        "updated_at": _text(item.get("updated_at", ""), limit=MAX_TEXT_CHARS),
    }


def _source(value) -> str:
    value = str(value or "").strip()
    return value if value in SOURCE_LABELS else "hub"


def normalize_export_segments(segments, index: int) -> list[dict]:
    if not isinstance(segments, (list, tuple)):
        raise TransferError(f"第 {index + 1} 条函数 segments 不是数组")
    if not 1 <= len(segments) <= MAX_SEGMENTS:
        raise TransferError(f"第 {index + 1} 条函数段数为 {len(segments)}，超出范围")
    out = []
    for seg in segments:
        if not isinstance(seg, dict):
            raise TransferError(f"第 {index + 1} 条函数段不是对象")
        if set(seg) - {"text", "target"}:
            raise TransferError(f"第 {index + 1} 条函数段含未知字段")
        text = _text(seg.get("text"), limit=MAX_SEGMENT_CHARS)
        target = str(seg.get("target") or "main")
        if not text:
            raise TransferError(f"第 {index + 1} 条函数段为空")
        if target not in VALID_TARGETS:
            raise TransferError(f"第 {index + 1} 条函数段 target 非法: {target}")
        out.append({"text": text, "target": target})
    return out


def _validate_function_item(item: dict, index: int) -> tuple[dict | None, list[str]]:
    problems = []
    try:
        cleaned = _clean_function(item, index)
    except TransferError as e:
        return None, [str(e)]
    try:
        _parse_formula([s["text"] for s in cleaned["segments"]])
    except TransferError as e:
        problems.append(str(e))
    return cleaned, problems


def _plan_payload(kind: str, payload) -> dict:
    if not isinstance(payload, dict):
        raise TransferError("payload 不是对象")
    _check_plan_payload_size(payload)
    if kind == "backtest":
        unknown = set(payload) - _M1_KEYS
        if unknown:
            raise TransferError(f"单股回测方案含未知字段: {sorted(unknown)}")
        segments = payload.get("segments")
        function = str(payload.get("function") or "").strip()
        texts = []
        if segments is not None:
            if not isinstance(segments, (list, tuple)) or len(segments) > MAX_SEGMENTS:
                raise TransferError("单股回测方案函数段非法")
            texts = [str(s).strip() for s in segments if str(s).strip()]
            if any(len(t) > MAX_SEGMENT_CHARS for t in texts):
                raise TransferError("单股回测方案函数段超长")
        elif function:
            texts = [function]
        if not texts:
            raise TransferError("单股回测方案缺少函数段")
        _parse_formula(texts, field_name="单股回测方案函数")
        for key in ("condition_buy", "condition_sell", "risk", "index", "fill"):
            if key in payload and payload[key] is not None and not isinstance(payload[key], dict):
                raise TransferError(f"单股回测方案 {key} 不是对象")
        for key in ("asset_id", "start_date", "end_date", "symbol", "note"):
            if payload.get(key) is not None and not isinstance(payload[key], str):
                raise TransferError(f"单股回测方案 {key} 不是字符串")
        return {
            "asset_id": str(payload.get("asset_id") or ""),
            "segments": texts[:MAX_SEGMENTS],
            "function": function[:MAX_SEGMENT_CHARS * MAX_SEGMENTS],
            "params_text": str(payload.get("params_text") or "")[:MAX_PARAMS_CHARS],
            "condition_buy": copy.deepcopy(payload.get("condition_buy") or {}),
            "condition_sell": copy.deepcopy(payload.get("condition_sell") or {}),
            "risk": copy.deepcopy(payload.get("risk") or {}),
            "index": copy.deepcopy(payload.get("index") or {}),
            "fill": copy.deepcopy(payload.get("fill") or {}),
            "start_date": str(payload.get("start_date") or ""),
            "end_date": str(payload.get("end_date") or ""),
            "symbol": str(payload.get("symbol") or ""),
            "note": str(payload.get("note") or "")[:MAX_TEXT_CHARS],
        }
    if kind == "scan":
        unknown = set(payload) - {"config"}
        if unknown:
            raise TransferError(f"扫描方案 payload 含未知字段: {sorted(unknown)}")
        config = payload.get("config")
        if not isinstance(config, dict):
            raise TransferError("扫描方案 config 不是对象")
        unknown = set(config) - _SCAN_CONFIG_KEYS
        if unknown:
            raise TransferError(f"扫描方案 config 含未知字段: {sorted(unknown)}")
        formula = config.get("formula")
        if not isinstance(formula, str) or not formula.strip():
            raise TransferError("扫描方案缺少 formula")
        _parse_formula([formula], field_name="扫描条件")
        return {"config": {
            "scope": config.get("scope", 0),
            "index_code": str(config.get("index_code") or ""),
            "formula": formula,
            "params": str(config.get("params") or "")[:MAX_PARAMS_CHARS],
            "thresholds": copy.deepcopy(config.get("thresholds") or {}),
            "adjust": str(config.get("adjust") or "qfq"),
            "asset_id": str(config.get("asset_id") or ""),
        }}
    raise TransferError(f"未知方案 kind: {kind}")


def _validate_plan_item(item: dict, index: int) -> tuple[dict | None, list[str]]:
    if not isinstance(item, dict):
        return None, [f"第 {index + 1} 条方案不是对象"]
    unknown = set(item) - _PLAN_KEYS
    if unknown:
        return None, [f"第 {index + 1} 条方案含未知字段: {sorted(unknown)}"]
    try:
        kind = str(item.get("kind") or "")
        if kind not in _PLAN_KINDS:
            raise TransferError(f"第 {index + 1} 条方案 kind 非法: {kind}")
        clean = {
            "kind": kind,
            "id": _identifier(item.get("id")),
            "name": _name(item.get("name")),
            "payload": _plan_payload(kind, item.get("payload")),
            "created_at": _text(item.get("created_at", ""), limit=MAX_TEXT_CHARS),
            "updated_at": _text(item.get("updated_at", ""), limit=MAX_TEXT_CHARS),
        }
        return clean, []
    except TransferError as e:
        return None, [str(e)]


def _section_report(key: str, section, integrity, expected_schema: int) -> SectionReport:
    report = SectionReport(key=key, present=True)
    if not isinstance(section, dict):
        report.compatible = False
        report.issues.append(Issue(key, "section_type", "section 不是对象"))
        return report
    unknown = set(section) - _SECTION_KEYS
    if unknown:
        report.compatible = False
        report.issues.append(Issue(key, "section_unknown", f"section 未知字段: {sorted(unknown)}"))
    version = section.get("schema_version")
    if not isinstance(version, int) or version < 1:
        report.compatible = False
        report.issues.append(Issue(key, "schema", "schema_version 非法"))
    else:
        report.schema_version = version
        if version > expected_schema:
            report.compatible = False
            report.issues.append(Issue(key, "schema_newer", "section 版本高于当前软件"))
    items = section.get("items")
    if not isinstance(items, list):
        report.compatible = False
        report.issues.append(Issue(key, "items", "items 不是数组"))
        items = []
    if len(items) > MAX_ITEMS:
        report.compatible = False
        report.issues.append(Issue(key, "too_many", f"items 超过 {MAX_ITEMS} 条"))
    digest = None
    if isinstance(integrity, dict):
        digest = integrity.get(key)
    if not isinstance(digest, str) or not digest:
        report.issues.append(Issue(key, "checksum_missing", "缺少 section checksum"))
    else:
        try:
            report.checksum_ok = hmac.compare_digest(section_digest(section), digest)
        except TransferError as e:
            report.issues.append(Issue(key, "checksum", str(e)))
        if not report.checksum_ok and not any(
                i.code == "checksum" for i in report.issues):
            report.issues.append(Issue(key, "checksum", "section checksum 不一致"))
    validator = _validate_function_item if key == "functions" else _validate_plan_item
    for index, item in enumerate(items):
        clean, problems = validator(item, index)
        for problem in problems:
            report.issues.append(Issue(key, "item", problem, index))
        if clean is not None:
            report.items.append(clean)
    return report


def plan_item_from_record(kind: str, record: dict) -> dict:
    """把 M1/M2·M3 store 记录转成迁移包里的方案 item（不读写盘）。

    M1 只取方案字段；`results` 永远不进入 payload。扫描方案只取 `config`。
    """
    if kind not in _PLAN_KINDS:
        raise TransferError(f"未知方案 kind: {kind}")
    if not isinstance(record, dict):
        raise TransferError("方案记录不是对象")
    item = {
        "kind": kind,
        "id": _identifier(record.get("id")),
        "name": _name(record.get("name")),
        "created_at": _text(record.get("created_at", ""), limit=MAX_TEXT_CHARS),
        "updated_at": _text(record.get("updated_at", ""), limit=MAX_TEXT_CHARS),
    }
    if kind == "backtest":
        payload = {key: copy.deepcopy(record[key])
                   for key in _M1_KEYS if key in record}
        item["payload"] = payload
    else:
        item["payload"] = {"config": copy.deepcopy(record.get("config") or {})}
    return item


def build_bundle(functions=None, plans=None, *, app_version: str = "",
                 include_functions: bool = True, include_plans: bool = True,
                 exported_at: str = "") -> dict:
    """构造迁移包；函数/方案各自清洗，失败抛 `TransferError`。"""
    sections: dict[str, dict] = {}
    if include_functions:
        items = [_clean_function(item, i, for_export=True)
                 for i, item in enumerate(functions or [])]
        if len(items) > MAX_ITEMS:
            raise TransferError(f"函数超过 {MAX_ITEMS} 条")
        sections["functions"] = {"schema_version": FUNCTIONS_SCHEMA, "items": items}
    if include_plans:
        items = []
        for i, item in enumerate(plans or []):
            clean, problems = _validate_plan_item(item, i)
            if problems or clean is None:
                raise TransferError("；".join(problems) or f"第 {i + 1} 条方案非法")
            items.append(clean)
        if len(items) > MAX_ITEMS:
            raise TransferError(f"方案超过 {MAX_ITEMS} 条")
        sections["plans"] = {"schema_version": PLANS_SCHEMA, "items": items}
    if not sections:
        raise TransferError("至少选择函数或方案")
    integrity = {"algorithm": "sha256"}
    for key, section in sections.items():
        integrity[key] = section_digest(section)
    return {
        "format": BUNDLE_FORMAT,
        "bundle_schema": BUNDLE_SCHEMA,
        "app_version": str(app_version or ""),
        "exported_at": str(exported_at or ""),
        "source": "local_export",
        "sections": sections,
        "integrity": integrity,
    }


def parse_bundle(raw) -> BundleReport:
    """解析并逐 section 校验；不抛异常，问题进 `BundleReport`。"""
    try:
        if isinstance(raw, (bytes, bytearray)):
            if len(raw) > MAX_FILE_BYTES:
                raise TransferError("文件超过大小上限")
            text = bytes(raw).decode("utf-8")
            payload = json.loads(text, object_pairs_hook=_no_duplicate_keys,
                                 parse_constant=_reject_constant)
        elif isinstance(raw, str):
            if len(raw.encode("utf-8")) > MAX_FILE_BYTES:
                raise TransferError("文件超过大小上限")
            payload = json.loads(raw, object_pairs_hook=_no_duplicate_keys,
                                 parse_constant=_reject_constant)
        elif isinstance(raw, dict):
            payload = copy.deepcopy(raw)
        else:
            raise TransferError("不是 JSON 对象/字符串/字节")
    except (TransferError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as e:
        return BundleReport(False, f"文件无法读取: {e}")
    if not isinstance(payload, dict):
        return BundleReport(False, "顶层不是对象")
    unknown = set(payload) - _TOP_KEYS
    if unknown:
        return BundleReport(False, f"顶层含未知字段: {sorted(unknown)}")
    if payload.get("format") != BUNDLE_FORMAT:
        return BundleReport(False, "不是本软件的函数库迁移包")
    if payload.get("bundle_schema") != BUNDLE_SCHEMA:
        return BundleReport(False, "迁移包版本不受支持")
    sections = payload.get("sections")
    if not isinstance(sections, dict) or not sections:
        return BundleReport(False, "缺少 sections")
    unknown = set(sections) - {"functions", "plans"}
    if unknown:
        return BundleReport(False, f"sections 含未知分区: {sorted(unknown)}")
    integrity = payload.get("integrity")
    if not isinstance(integrity, dict):
        return BundleReport(False, "缺少 integrity")
    unknown = set(integrity) - _INTEGRITY_KEYS
    if unknown:
        return BundleReport(False, f"integrity 含未知字段: {sorted(unknown)}")
    if integrity.get("algorithm") != "sha256":
        return BundleReport(False, "不支持的校验算法")
    report = BundleReport(True, raw=payload)
    if "functions" in sections:
        report.sections["functions"] = _section_report(
            "functions", sections["functions"], integrity, FUNCTIONS_SCHEMA)
    if "plans" in sections:
        report.sections["plans"] = _section_report(
            "plans", sections["plans"], integrity, PLANS_SCHEMA)
    return report


def _function_signature(item: dict) -> str:
    return canonical_json({"segments": item.get("segments") or [],
                           "params_text": item.get("params_text") or ""})


def _plan_signature(item: dict) -> str:
    return canonical_json({"kind": item.get("kind"),
                           "payload": item.get("payload") or {}})


def _unique_name(name: str, used: set[str]) -> str:
    base = f"{name} ·导入" if not name.endswith(" ·导入") else name
    candidate = base
    n = 2
    while candidate in used:
        candidate = f"{base}{n}"
        n += 1
    return candidate


def _new_id(used: set[str]) -> str:
    while True:
        value = uuid.uuid4().hex[:8]
        if value not in used:
            return value


def plan_import(report: BundleReport, existing_functions=None, existing_plans=None,
                *, include_functions: bool = True, include_plans: bool = True,
                allow_partial: bool = False) -> ImportPlan:
    """生成**不写盘**的导入计划；函数先映射 id，再重写方案引用。"""
    plan = ImportPlan()
    existing_functions = list(existing_functions or [])
    existing_plans = list(existing_plans or [])
    fsec = report.section("functions")
    psec = report.section("plans")
    if include_functions:
        if not fsec.present:
            plan.warnings.append("包内没有函数 section")
        elif not fsec.compatible or not fsec.checksum_ok or (fsec.issues and not allow_partial):
            plan.warnings.append("函数 section 校验未通过，已跳过")
        else:
            by_id = {str(x.get("id")): x for x in existing_functions}
            by_name = {str(x.get("name")): x for x in existing_functions}
            used_ids = set(by_id)
            used_names = set(by_name)
            for item in fsec.items:
                old_id = item["id"]
                old_name = item["name"]
                same_id = by_id.get(old_id)
                same_name = by_name.get(old_name)
                if same_id is not None and _function_signature(same_id) == _function_signature(item):
                    plan.skipped_functions += 1
                    plan.id_map[old_id] = old_id
                    continue
                if same_name is not None and _function_signature(same_name) == _function_signature(item):
                    plan.skipped_functions += 1
                    plan.id_map[old_id] = str(same_name.get("id"))
                    continue
                new_id = old_id
                if old_id in used_ids:
                    new_id = _new_id(used_ids)
                new_name = old_name
                if new_name in used_names:
                    new_name = _unique_name(old_name, used_names)
                item = copy.deepcopy(item)
                item["id"], item["name"] = new_id, new_name
                item["used_at"] = ""
                used_ids.add(new_id)
                used_names.add(new_name)
                by_id[new_id] = item
                by_name[new_name] = item
                plan.id_map[old_id] = new_id
                plan.functions.append(item)
    if include_plans:
        if not psec.present:
            plan.warnings.append("包内没有方案 section")
        elif not psec.compatible or not psec.checksum_ok or (psec.issues and not allow_partial):
            plan.warnings.append("方案 section 校验未通过，已跳过")
        else:
            used_ids = {str(x.get("id")) for x in existing_plans}
            used_names = {(str(x.get("kind")), str(x.get("name"))) for x in existing_plans}
            for item in psec.items:
                old_id = item["id"]
                key = (item["kind"], item["name"])
                same = next((x for x in existing_plans
                             if str(x.get("id")) == old_id), None)
                if same is not None and _plan_signature(same) == _plan_signature(item):
                    plan.skipped_plans += 1
                    continue
                if key in used_names:
                    same_name = next((x for x in existing_plans
                                      if (str(x.get("kind")), str(x.get("name"))) == key), None)
                    if same_name is not None and _plan_signature(same_name) == _plan_signature(item):
                        plan.skipped_plans += 1
                        continue
                new_id = old_id if old_id not in used_ids else _new_id(used_ids)
                new_name = item["name"]
                if key in used_names:
                    new_name = _unique_name(new_name, {str(x.get("name")) for x in existing_plans})
                item = copy.deepcopy(item)
                item["id"], item["name"] = new_id, new_name
                used_ids.add(new_id)
                used_names.add((item["kind"], new_name))
                _remap_plan_assets(item, plan.id_map, plan.warnings)
                plan.plans.append(item)
    return plan


def _remap_plan_assets(item: dict, id_map: dict, warnings: list[str]) -> None:
    payload = item.get("payload") or {}
    if item.get("kind") == "backtest":
        old = str(payload.get("asset_id") or "")
        if old:
            if old in id_map:
                payload["asset_id"] = id_map[old]
            else:
                payload.pop("asset_id", None)
                warnings.append(f"方案「{item.get('name')}」失去函数关联（函数未导入）")
    elif item.get("kind") == "scan":
        cfg = payload.get("config") or {}
        old = str(cfg.get("asset_id") or "")
        if old:
            if old in id_map:
                cfg["asset_id"] = id_map[old]
            else:
                cfg.pop("asset_id", None)
                warnings.append(f"方案「{item.get('name')}」失去函数关联（函数未导入）")
    item["payload"] = payload
