#!/usr/bin/env python
"""离线数据包构建 CLI（DATA-PACK DP1）。

示例：
  py scripts/build_data_pack.py --list
  py scripts/build_data_pack.py --assets kline_daily,etf_daily,etf_share_daily \\
      --pack-type test --limit-symbols 20 --out dist/test-pack.jianpack
  py scripts/build_data_pack.py --assets all --pack-type full --force

纪律：只读登记表里的公共资产；`private`/`derived` 与用户私有文件永远不打包。
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from data import pack_adapters as ad  # noqa: E402
from data.data_pack import PackError, asset_bytes_sum, build_pack  # noqa: E402
from data.pack_registry import (  # noqa: E402
    ASSETS, PackRegistryError, asset_for, default_asset_keys, packable_assets,
)


def _print_assets(roots: ad.PackRoots) -> int:
    print(f"{'key':20s} {'category':13s} {'storage':15s} {'publish':9s} "
          f"{'默认':4s} {'本地文件':>8s} {'体积':>10s}  名称")
    print("-" * 100)
    for key, a in ASSETS.items():
        units = ad.iter_local_units(a, roots)
        data = [u for u in units if u.kind == "data"]
        size = 0
        for u in units:
            try:
                size += os.path.getsize(u.abs_path)
            except OSError:
                pass
        print(f"{key:20s} {a.category:13s} {a.storage:15s} {a.publishable:9s} "
              f"{'是' if a.default_include else '否':4s} {len(data):8d} "
              f"{size / (1024 * 1024):9.2f}M  {a.display_name}")
    print("\n默认会打包（allowed + 默认勾选）：", ", ".join(default_asset_keys()))
    print("可打包资产（allowed/review）：", ", ".join(packable_assets().keys()))
    return 0


def _parse_notes(items) -> dict:
    out = {}
    for item in items or []:
        text = str(item or "")
        if "=" not in text:
            raise PackError(f"--source-note 需要 KEY=说明 形式: {text!r}")
        key, note = text.split("=", 1)
        out[key.strip()] = note.strip()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="构建 Jian 离线数据包（.jianpack）")
    ap.add_argument("--list", "--list-assets", dest="list_assets", action="store_true",
                    help="列出登记表资产与本地文件情况")
    ap.add_argument("--assets", default="",
                    help="逗号分隔资产 key；all=所有可打包资产；不填=默认勾选集合")
    ap.add_argument("--pack-type", choices=("full", "test"), default="full")
    ap.add_argument("--pack-id", default="jian-market")
    ap.add_argument("--pack-version", default="")
    ap.add_argument("--out", default="", help="输出 .jianpack 路径（默认 dist/…）")
    ap.add_argument("--symbols", default="", help="test 包抽样：逗号分隔标的文件主名")
    ap.add_argument("--limit-symbols", type=int, default=0,
                    help="test 包抽样：每个资产只取前 N 个主文件（按文件名排序）")
    ap.add_argument("--source-note", action="append", default=[],
                    help="覆盖某资产来源说明：KEY=说明（可重复）")
    ap.add_argument("--user-data-dir", default="",
                    help="本机用户数据目录（默认 ~/.jian_data；测试/演练用）")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    args = ap.parse_args(argv)

    roots = (ad.PackRoots.for_user(args.user_data_dir) if args.user_data_dir
             else ad.PackRoots.default())
    if args.list_assets:
        return _print_assets(roots)

    if args.assets.strip().lower() == "all":
        keys = list(packable_assets().keys())
    elif args.assets.strip():
        keys = [k.strip() for k in args.assets.replace("，", ",").split(",") if k.strip()]
    else:
        keys = None
    try:
        if keys:
            keys = [asset_for(k).key if k in ASSETS else k for k in keys]
        notes = _parse_notes(args.source_note)
    except (PackRegistryError, PackError) as e:
        print(f"[FAIL] {e}", file=sys.stderr)
        return 2
    version = args.pack_version.strip() or None
    from datetime import date
    out = args.out.strip() or os.path.join(
        ROOT, "dist", f"{args.pack_id}-{version or date.today().strftime('%Y%m%d')}.jianpack")
    try:
        manifest = build_pack(
            out, asset_keys=keys, roots=roots, pack_type=args.pack_type,
            pack_id=args.pack_id, pack_version=version,
            symbols=args.symbols or None, limit_symbols=args.limit_symbols,
            source_notes=notes, overwrite=args.force,
        )
    except PackError as e:
        print(f"[FAIL] {e}", file=sys.stderr)
        return 2
    print(f"[OK] 数据包已生成: {os.path.abspath(out)}")
    print(f"     包 ID/版本: {manifest['pack_id']} / {manifest['pack_version']} "
          f"({manifest['pack_type']}) · 数据截至 {manifest['data_cutoff'] or '—'}")
    print(f"     资产 {len(manifest['assets'])} 个 · 文件 "
          f"{sum(a['file_count'] for a in manifest['assets'].values())} 个 · "
          f"体积 {asset_bytes_sum(manifest['assets']) / (1024 * 1024):.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
