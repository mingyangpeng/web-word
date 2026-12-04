#!/usr/bin/env python3
"""①-B 分域码本 + 全量重编码导入。

用法：
    python3 scripts/load_seed_codebook.py \
        data/trial/seed_codebook_290_FINAL.csv \
        --version seed-20261204 --activate

CSV 需含列：sense_id, human_domain, new_*_AI, human_* 等（见 data/trial 下草稿）。
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import hcd_seed_codebook as sc  # noqa: E402
from src.mysql_db import init_database  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_path")
    ap.add_argument("--version", default="seed-20261204")
    ap.add_argument("--activate", action="store_true", default=True)
    args = ap.parse_args()

    if not init_database():
        print("✗ 数据库初始化失败")
        return 1

    with open(args.csv_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        print("✗ CSV 为空")
        return 1

    domains = sorted({(r.get("human_domain") or "").strip()
                      for r in rows if (r.get("human_domain") or "").strip()})
    axes = {}
    for axis in ("gait", "path", "manner", "actor", "social"):
        key = {"gait": "新步态细码 G", "path": "新路径关系 R",
               "manner": "新情态动因 M", "actor": "典型参与者 A",
               "social": "社会结构 S"}[axis]
        vals = sorted({(r.get("human_" + axis) or r.get("new_" + axis + "_AI") or "").strip()
                       for r in rows if (r.get("human_" + axis) or
                                         r.get("new_" + axis + "_AI") or "").strip()})
        axes[key] = vals
    payload = {
        "method": "seed 驱动自下而上：抽小样本→AI列属性→人工改并→抽象通用码→全量重编码",
        "domains": domains,
        "axes": axes,
        "source_csv": os.path.basename(args.csv_path),
        "seed_note": "通用 18/19 码不变；本码本为域内细码，不覆盖 hcd_feature_codings",
    }
    cid = sc.save_codebook(args.version, payload, len(rows),
                           activate=args.activate)
    if not cid:
        print("✗ 码本保存失败")
        return 1
    n = sc.upsert_codings(cid, rows, updated_by=None)
    sts = sc.stats(cid)
    print(f"✓ 码本 #{cid} {args.version}：{len(domains)} 域 / {len(rows)} 义位")
    print(f"✓ 重编码写入 {n} 行，人工修订 {sts['human_n']} 行")
    print("  分域：" + "，".join(f"{d['domain']}={d['n']}" for d in sts["by_domain"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
