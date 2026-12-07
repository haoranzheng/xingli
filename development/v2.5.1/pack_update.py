#!/usr/bin/env python3
# coding: utf-8
"""Author-side packer; requires Python 3.8+, no dependencies."""
import argparse
from pathlib import Path
import hashlib
from local_update_core import build_package

def main():
    parser = argparse.ArgumentParser(description="制作星黎本地 MOD 更新包")
    parser.add_argument("source", type=Path, help="仅包含各目标 MOD 文件夹的源目录")
    parser.add_argument("output", type=Path, help="新建 ZIP 输出路径")
    parser.add_argument("--version", required=True)
    parser.add_argument("--profile", type=Path, help="已验收的作者 MO2 Profile，包含四个原生 TXT")
    parser.add_argument("--plan", type=Path, help="作者版本化更新计划 JSON")
    parser.add_argument("--baseline", type=Path, help="已验收的旧版 MOD 目录快照")
    args = parser.parse_args()
    if args.plan:
        from versioned_pack import build_versioned
        path = build_versioned(args.source, args.output, args.version, args.plan,
                               baseline=args.baseline, profile=args.profile)
    else:
        if args.baseline:
            parser.error("--baseline 必须与 --plan 一起使用")
        path = build_package(args.source, args.output, args.version, profile=args.profile)
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    print("PACKAGE:", path)
    print("SHA256:", h.hexdigest())

if __name__ == "__main__":
    main()
