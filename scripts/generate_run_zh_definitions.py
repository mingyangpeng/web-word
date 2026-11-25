#!/usr/bin/env python3
"""RUN 汉语侧 14 条保留义位：母图式 → 多维释义草稿自动生成 + xlsx 导出。

纯规则通道（零随机、零 LLM）：
  1. template_engine.derive_cluster_schemas('RUN','zh') 提炼 5 簇母图式；
  2. cs_sense_features 读 15 维聚类特征 + A1-A3；
  3. definition_generator.generate_batch 生成四层释义 + 证据 + 语义一致性回验；
  4. 导出 xlsx（14 条释义 / 逐特征证据 / 规则与口径 / 回验汇总）。

用法：MYSQL_HOST=127.0.0.1 python3 scripts/generate_run_zh_definitions.py
      [--output /path/to/out.xlsx]
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src import definition_generator as dg  # noqa: E402
from src import template_engine  # noqa: E402
from src.mysql_db import get_db_cursor  # noqa: E402

DEFAULT_OUTPUT = Path("/tmp/hcd_run_zh_definitions.xlsx")


def load_inputs():
    meta = template_engine._feature_meta(template_engine.resolve_pack("RUN"))
    schemas = template_engine.derive_cluster_schemas("RUN", "zh")
    with get_db_cursor() as c:
        c.execute(
            """SELECT s.id, l.lemma, s.sense_no, s.sense_label, s.definition,
                      s.subject_type, s.register, s.tag, m.cluster_id
               FROM cs_senses s
               JOIN cs_lexemes l ON l.id=s.lexeme_id
               LEFT JOIN cs_cluster_members m ON m.sense_id=s.id
               WHERE l.category_id=1 AND l.language='zh' AND s.status='保留'
               ORDER BY s.id"""
        )
        senses = [dict(r) for r in c.fetchall()]
        ids = [int(s["id"]) for s in senses]
        c.execute(
            "SELECT sense_id,feature_code,value FROM cs_sense_features "
            "WHERE sense_id IN (%s)" % ",".join(["%s"] * len(ids)), ids)
        vectors = {}
        for r in c.fetchall():
            vectors.setdefault(int(r["sense_id"]), {})[r["feature_code"]] = r["value"]
    for s in senses:
        s["cluster_no"] = next(
            (x["cluster_no"] for x in schemas
             if x.get("cluster_id") == s["cluster_id"]), None)
    return senses, vectors, schemas, meta


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    senses, vectors, schemas, meta = load_inputs()
    results = dg.generate_batch(senses, vectors, schemas, meta)

    definition_rows = []
    for s, r in zip(senses, results):
        definition_rows.append({
            "sense_id": s["id"], "词目": s["lemma"], "义项号": s["sense_no"],
            "母图式": r["layers"]["范畴锚定"],
            "上位词": r["hypernym"],
            "核心释义": r["layers"]["核心释义"],
            "多维辨异": r["layers"]["多维辨异"],
            "用法与句法": r["layers"]["用法与句法"],
            "回验": r["layers"]["回验"],
            "词典原释义": s["definition"] or "",
        })

    evidence_rows = []
    for s, r in zip(senses, results):
        for e in r["evidence"]:
            evidence_rows.append({"词目": s["lemma"], "义项号": s["sense_no"], **e})

    rule_rows = [
        {"规则": "母图式", "说明": "derive_cluster_schemas：均值=0且方差=0→不取；方差=0→共享核心；方差>0→可变槽位"},
        {"规则": "核心释义", "说明": "只消费 core_features；A1-A3 只作句法核验不进主句"},
        {"规则": "速度口径", "说明": "P5/M4=0 解读为「速度不凸显」，不写「低速」"},
        {"规则": "上位词", "说明": "优先用 cs_senses.tag（附追逐/冲撞/逃离），再按图式码+特征条件"},
        {"规则": "槽位支持率", "说明": "簇内 count/n；dominant≥0.75 标常见取值，否则分化取值"},
        {"规则": "回验", "说明": "词面 Jaccard 仅参考；语义一致性按释义速度/逃离/追逐线索与编码规则比对"},
        {"规则": "人工裁定", "说明": "引擎只产草稿，回验提示不自动改码；定稿走 template_revisions 版本留痕"},
    ]

    check_rows = [{
        "词目": s["lemma"], "义项号": s["sense_no"],
        "词面 Jaccard": r["overlap"],
        "语义一致性": "通过" if not r["warning"] else "需人工核对",
        "提示": r["warning"],
    } for s, r in zip(senses, results)]

    with pd.ExcelWriter(args.output, engine="openpyxl") as writer:
        pd.DataFrame(definition_rows).to_excel(
            writer, sheet_name="01_十四条释义", index=False)
        pd.DataFrame(evidence_rows).to_excel(
            writer, sheet_name="02_逐特征证据", index=False)
        pd.DataFrame(rule_rows).to_excel(
            writer, sheet_name="03_规则与口径", index=False)
        pd.DataFrame(check_rows).to_excel(
            writer, sheet_name="04_回验汇总", index=False)

    flagged = sum(1 for r in results if r["warning"])
    print(f"已生成 {len(results)} 条释义 → {args.output}")
    print(f"语义一致性需人工核对：{flagged} 条（详见 04_回验汇总）")


if __name__ == "__main__":
    main()
