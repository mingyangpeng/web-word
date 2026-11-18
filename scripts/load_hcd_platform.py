#!/usr/bin/env python3
"""把 d2/ 英语移动动词试点的两个 xlsx 灌入 MySQL 的人机协同建模平台 6 表（hcd_*）。

数据链：
  d2/第一个部分-导入词表/第二阶段义位甄别结果.xlsx
      → hcd_senses（保留 290 / 剔除 511，自然键 upsert，**不覆盖平台内人工判定**）
  d2/第二部分-语义特征编码表需要再提取一下/语义特征标注编码表.xlsx
      → hcd_senses 元数据更新（原型 281 / 边界 9 + 双证据备注，UPDATE-only）

与平台页面的关系：页面「① 义位导入与甄别」是同一能力的交互形态（file_uploader）；
本脚本是同一管道的命令行形态——解析/落库全走已测的 src/hcd_import.py 与
src/hcd_db.py，脚本只做编排。两条入口共用同一 upsert 语义与导入台账。

口径（详见 docs/dev/HCD_SCHEMA.md）：
  * 特征编码值**不经本脚本导入**——特征值由平台「② 语义特征标注」双人标注
    产生（带 coder_id + 版本留痕）；编码表 xlsx 里特征列应为空（非空会告警）。
  * 重导入安全：已存在义位只更新元数据，status/reject_reason 不被文件覆盖。

用法：
    MYSQL_HOST=127.0.0.1 python3 scripts/load_hcd_platform.py            # 导入（幂等）
    MYSQL_HOST=127.0.0.1 python3 scripts/load_hcd_platform.py --dry-run  # 只解析预览，不触库
    MYSQL_HOST=127.0.0.1 python3 scripts/load_hcd_platform.py --if-empty # 仅空池时导入
"""

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import hcd_db  # noqa: E402
from src.hcd_import import parse_coding_workbook, parse_screening_workbook  # noqa: E402

D2_DIR = ROOT / "data" / "d2"
SCREENING_XLSX = D2_DIR / "第一个部分-导入词表" / "第二阶段义位甄别结果.xlsx"
CODING_XLSX = (D2_DIR / "第二部分-语义特征编码表需要再提取一下"
               / "语义特征标注编码表.xlsx")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fail(message: str) -> None:
    print(f"❌ {message}")
    sys.exit(1)


def load_screening(dry_run: bool, imported_by: int | None) -> None:
    """甄别结果 xlsx → hcd_senses（upsert）+ 导入台账。"""
    if not SCREENING_XLSX.exists():
        _fail(f"找不到甄别结果文件: {SCREENING_XLSX}")
    plan = parse_screening_workbook(SCREENING_XLSX.read_bytes())
    if not plan["ok"]:
        _fail(f"甄别结果解析失败: {plan['error']}")
    s = plan["stats"]
    print(f"📋 甄别结果解析：保留 {s['kept']} / 剔除 {s['rejected']} / "
          f"文件内重复键 {s['duplicates']} / 缺标签行 {len(plan['rejected_rows'])}")
    if dry_run:
        print("🛘 --dry-run：不触库。前 3 行样例：")
        for row in plan["senses"][:3]:
            print(f"   {row['verb']} 义项{row['sense_index']} {row['sense_label']}"
                  f" [{row['status']}] {row['reject_reason'] or ''}")
        return

    counts = hcd_db.upsert_senses(plan["senses"])
    if counts is None:
        _fail("义位池导入失败（数据库异常，事务已整体回滚，未写入任何行）")
    batch_id = hcd_db.record_import_batch(
        SCREENING_XLSX.name, "screening", _sha256(SCREENING_XLSX),
        rows_total=len(plan["senses"]) + len(plan["rejected_rows"]),
        rows_ok=len(plan["senses"]), rows_rejected=len(plan["rejected_rows"]),
        detail={"stats": s, "counts": counts}, imported_by=imported_by)
    print(f"✅ 义位池导入完成：新增 {counts['inserted']} / 元数据更新 "
          f"{counts['updated']} / 无变更 {counts['unchanged']}（导入批次 #{batch_id}）")


def load_coding_meta(dry_run: bool, imported_by: int | None) -> None:
    """编码表 xlsx → hcd_senses 元数据（原型/边界 + 双证据备注，UPDATE-only）。"""
    if not CODING_XLSX.exists():
        _fail(f"找不到编码表文件: {CODING_XLSX}")
    plan = parse_coding_workbook(CODING_XLSX.read_bytes())
    if not plan["ok"]:
        _fail(f"编码表解析失败: {plan['error']}")
    s = plan["stats"]
    print(f"📋 编码表解析：{s['total']} 个义位（原型 {s['prototype']} / "
          f"边界 {s['boundary']} / 已填特征值 {s['filled_feature_cells']}）")
    for w in plan["warnings"]:
        print(f"   ⚠️ {w}")
    if dry_run:
        print("🛘 --dry-run：不触库。")
        return
    if s["filled_feature_cells"]:
        _fail("编码表内已有特征值——特征值必须经平台②双人标注产生（留痕+归属），"
              "本脚本不导入。如确属历史成品矩阵，另行研究导入口径。")

    matched, missing = 0, []
    for row in plan["rows"]:
        if hcd_db.update_sense_metadata(
                row["verb"], row["sense_index"], row["sense_label"],
                row["membership"], row["membership_note"],
                row["dual_evidence_note"]):
            matched += 1
        else:
            missing.append(row)
    hcd_db.record_import_batch(
        CODING_XLSX.name, "coding", _sha256(CODING_XLSX),
        rows_total=len(plan["rows"]), rows_ok=matched,
        rows_rejected=len(missing), detail={"stats": s, "missing": missing[:20]},
        imported_by=imported_by)
    print(f"✅ 编码表元数据导入完成：更新 {matched} 行；不在池中 {len(missing)} 条"
          f"（先跑本脚本第一步再重试）")
    for row in missing[:10]:
        print(f"   ⚠️ 不在池中: {row['verb']} 义项{row['sense_index']} "
              f"{row['sense_label']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true",
                        help="只解析预览，不写库")
    parser.add_argument("--if-empty", action="store_true",
                        help="仅义位池为空时导入（已有数据则跳过）")
    parser.add_argument("--imported-by", type=int, default=None,
                        help="导入操作人 users.id（台账归属；缺省 NULL=系统作业）")
    args = parser.parse_args()

    if not args.dry_run:
        if not hcd_db.ensure_hcd_tables():
            _fail("数据库不可用或建表失败（检查 MYSQL_HOST/PORT 指向）")
        if args.if_empty and hcd_db.get_pool_stats()["total"] > 0:
            print("⏭️ 义位池非空（--if-empty）：跳过导入。")
            return

    load_screening(args.dry_run, args.imported_by)
    load_coding_meta(args.dry_run, args.imported_by)

    if not args.dry_run:
        stats = hcd_db.get_pool_stats()
        print(f"📊 义位池现状：总数 {stats['total']} / 保留 {stats['kept']} / "
              f"剔除 {stats['rejected']} / 已有人落码 {stats['coded']}")


if __name__ == "__main__":
    main()
