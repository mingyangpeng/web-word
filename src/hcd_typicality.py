"""④ 典型性排序 → 七步释义工作流的数据构建（纯函数，零随机零 LLM）。

需求来源：用户《需求.docx》——以 medoid 为原型基准，按三分位导出簇成员
特征矩阵（16 聚类特征 vs A1-A3 构式论元），归纳全员共享母图式，把非全员
特征做成可变参数槽，生成两层释义模板，用 A1-A3 做句法核验，标注原型梯度，
最后与 OALD 逐条对比。每一步的数据都在这里构造成行列，页面只负责渲染与导出。

科学口径：
  * medoid = argmin_i mean_{j≠i} Gower(i,j)，平局取最小下标（cluster_analysis.medoid_index）；
  * tier = 到 medoid 距离排名三分位，ceil(n/3) 原型 / ceil(n/3) 边缘，其余次典型
    （cluster_analysis.assign_tiers，平局按输入下标稳定切分）；
  * 母图式 = template_engine.derive_cluster_schema_from_members 同一规则：
    均值 0 且方差 0 → 不进模板；哑变量/二元均值 ≥ CORE_THRESHOLD → 核心，
    否则槽位；序数/名义方差 0 → 核心（共享取值），方差 > 0 → 槽位；
  * OALD 对比指标 = 词形归一后的 Jaccard 词集相似度 |A∩B|/|A∪B|（确定性，可复算）。
"""

import re
import statistics
from typing import Any, Dict, List, Optional, Sequence

from src import hcd_db, hcd_template
from src.template_engine import CORE_THRESHOLD

TIER_LABELS = {"prototype": "原型", "typical": "次典型", "periphery": "边缘"}
CLUSTERING_CODES = list(hcd_db.HCD_CLUSTERING_CODES)
VERIFY_CODES = [c for c in hcd_db.HCD_CODES if c.startswith("A")]


def _label(value: Any, meta: Dict[str, Dict[str, Any]], code: str) -> str:
    values = (meta.get(code) or {}).get("values") or {}
    try:
        return str(values.get(int(value), value))
    except (TypeError, ValueError):
        return str(value)


def _token_set(text: Optional[str]) -> set:
    return set(re.findall(r"[a-z]+", (text or "").lower()))


def member_context(cluster: Dict[str, Any],
                   vector_by_sense: Dict[int, Dict[str, int]],
                   sense_by_id: Dict[int, Dict[str, Any]],
                   coding_notes: Optional[Dict[int, Optional[str]]] = None
                   ) -> List[Dict[str, Any]]:
    """把簇成员快照 + 编码向量 + 义位行合成工作流统一上下文（按距离排序）。"""
    ordered = sorted(cluster.get("members") or [],
                     key=lambda m: (float(m.get("gower_to_medoid") or 0),
                                    int(m["sense_id"])))
    out = []
    for rank, m in enumerate(ordered, start=1):
        sid = int(m["sense_id"])
        s = sense_by_id.get(sid) or {}
        vec = dict(vector_by_sense.get(sid) or {})
        out.append({
            "sense_id": sid,
            "rank": rank,
            "verb": s.get("verb") or m.get("verb") or "",
            "sense_no": s.get("sense_index") or m.get("sense_no") or "",
            "sense_label": s.get("sense_label") or m.get("sense_label") or "",
            "definition": s.get("definition") or "",
            "tier": m.get("tier"),
            "tier_label": TIER_LABELS.get(m.get("tier"), str(m.get("tier"))),
            "gower_to_medoid": float(m.get("gower_to_medoid") or 0),
            "is_medoid": bool(m.get("is_medoid")),
            "vector": vec,
            "coding_note": (coding_notes or {}).get(sid),
        })
    return out


def methodology_rows(cluster: Dict[str, Any], coder_name: str,
                     matrix_fingerprint: str, alpha_status: str) -> List[Dict[str, Any]]:
    """步骤 0：把口径、参数、闸状态写成可导出的审计行。"""
    med = cluster.get("medoid") or {}
    n = int(cluster.get("size") or len(cluster.get("members") or []))
    return [
        {"项目": "工作流", "值": "medoid 基准 → 三分位 → 母图式 → 参数槽 → 两层模板 → A 核验 → 梯度 → OALD 对比", "依据": "需求.docx 七步"},
        {"项目": "随机性/模型调用", "值": "无随机、无 LLM；全部为确定性规则计算", "依据": "需求科学口径"},
        {"项目": "聚类来源", "值": f"标注者 {coder_name}；编码指纹 {matrix_fingerprint}", "依据": "hcd_cluster.load_hcd_matrix"},
        {"项目": "信度闸状态", "值": alpha_status, "依据": "③ 信度核验 latest run"},
        {"项目": "簇", "值": cluster.get("cluster_name") or "", "依据": "hcd_cluster.compute_hcd_typicality"},
        {"项目": "簇规模 n", "值": n, "依据": "成员快照"},
        {"项目": "medoid", "值": f"{med.get('verb')}-S{med.get('sense_no')}", "依据": "argmin 其余成员平均 Gower 距离；平局取最小下标"},
        {"项目": "tier 切分", "值": f"原型 ceil(n/3) / 边缘 ceil(n/3) / 其余次典型；平局按 sense_id 稳定排序", "依据": "cluster_analysis.assign_tiers"},
        {"项目": "聚类特征", "值": "、".join(CLUSTERING_CODES) + f"（{len(CLUSTERING_CODES)} 项）", "依据": "HCD_CLUSTERING_CODES"},
        {"项目": "句法核验列", "值": "、".join(VERIFY_CODES) + "（不进聚类矩阵/母图式）", "依据": "编码手册 A 组仅核验"},
        {"项目": "母图式阈值", "值": f"CORE_THRESHOLD={CORE_THRESHOLD}", "依据": "template_engine.derive_cluster_schema_from_members"},
        {"项目": "OALD 对比指标", "值": "Jaccard(a,b)=|a∩b|/|a∪b|，a/b 为小写词形集合", "依据": "确定性词集相似度"},
    ]


def base_material_rows(context: Sequence[Dict[str, Any]],
                       feature_meta: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """步骤 1：三分位成员清单 + 16 聚类特征 + A1-A3 分列 + 备注。"""
    rows = []
    for m in context:
        row: Dict[str, Any] = {
            "排名": m["rank"],
            "层级": m["tier_label"],
            "到 medoid 距离": round(m["gower_to_medoid"], 4),
            "是否 medoid": "是" if m["is_medoid"] else "否",
            "sense_id": m["sense_id"],
            "词目": m["verb"],
            "义项号": m["sense_no"],
            "义位标签": m["sense_label"],
        }
        row.update({code: m["vector"].get(code) for code in CLUSTERING_CODES})
        row.update({code: m["vector"].get(code) for code in VERIFY_CODES})
        row["双证据备注"] = m.get("coding_note") or ""
        rows.append(row)
    return rows


def feature_stats_rows(context: Sequence[Dict[str, Any]],
                       feature_meta: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """步骤 2/3 的统计底表：逐特征均值/总体方差/归类决策（与引擎同规则）。"""
    n = len(context)
    rows = []
    for code in hcd_db.HCD_CODES:
        meta = feature_meta.get(code) or {}
        if code in VERIFY_CODES:
            rows.append({
                "特征码": code, "特征": meta.get("label") or code,
                "类别": "句法核验", "均值": None, "总体方差": None,
                "决策": "不参与母图式", "判定规则": "A 组仅后置核验句法行为",
            })
            continue
        vals = [int(m["vector"].get(code, 0) or 0) for m in context]
        mean = statistics.fmean(vals) if vals else 0.0
        var = statistics.pvariance(vals) if n > 1 else 0.0
        if mean == 0 and var == 0:
            decision, rule = "不取", "均值=0 且方差=0 → 与本簇无关"
        elif meta.get("value_type") == "binary":
            decision = "共享核心" if mean >= CORE_THRESHOLD else "可变槽位"
            rule = f"binary 均值 {'≥' if mean >= CORE_THRESHOLD else '<'} {CORE_THRESHOLD}"
        elif var == 0:
            decision, rule = "共享核心", "序数/名义方差=0 → 全员同值"
        else:
            decision, rule = "可变槽位", "序数/名义方差>0 → 簇内取值有差异"
        rows.append({
            "特征码": code, "特征": meta.get("label") or code,
            "类别": "语义特征", "均值": round(mean, 4), "总体方差": round(var, 4),
            "决策": decision, "判定规则": rule,
        })
    return rows


def schema_export_rows(schema: Dict[str, Any],
                       feature_meta: Dict[str, Dict[str, Any]]
                       ) -> Dict[str, List[Dict[str, Any]]]:
    """步骤 2/3：核心要素、槽位分布、逐成员槽位取值三张表。"""
    core = [{
        "特征码": f["code"], "核心特征": f["label"],
        "簇内均值": f["mean"],
        "共享取值": f.get("value_label") or "",
    } for f in (schema.get("core_features") or [])]
    slots = []
    for s in schema.get("variable_slots") or []:
        for d in s.get("distribution") or []:
            slots.append({
                "特征码": s["code"], "参数槽": s["label"],
                "取值": d["value"], "取值标签": d["label"],
                "成员数": d["count"], "占比": d["ratio"],
            })
    return {"core": core, "slots": slots}


def slot_member_rows(context: Sequence[Dict[str, Any]], schema: Dict[str, Any],
                     feature_meta: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    codes = [s["code"] for s in schema.get("variable_slots") or []]
    rows = []
    for m in context:
        row = {"词目": m["verb"], "义项号": m["sense_no"],
               "层级": m["tier_label"]}
        row.update({c: _label(m["vector"].get(c), feature_meta, c) for c in codes})
        rows.append(row)
    return rows


def template_instance_rows(context: Sequence[Dict[str, Any]],
                           schema: Dict[str, Any],
                           feature_meta: Dict[str, Dict[str, Any]]
                           ) -> List[Dict[str, Any]]:
    """步骤 4/7：两层模板（范畴说明 + 可实例化释义句）逐成员数据。"""
    category = {
        "母图式名": (schema.get("schema") or {}).get("name") or "",
        "母图式定义": (schema.get("schema") or {}).get("definition") or "",
        "核心特征": "、".join(f["label"] for f in schema.get("core_features") or []),
        "可变槽位": "、".join(s["label"] for s in schema.get("variable_slots") or []),
    }
    rows = []
    for m in context:
        tpl = hcd_template.build_sense_template(
            {"sense_id": m["sense_id"], "lemma": m["verb"],
             "sense_no": m["sense_no"], "sense_label": m["sense_label"],
             "definition": m["definition"], "language": "en",
             "source_dict": "OALD10"},
            m["vector"], schema, feature_meta)
        params = [p for p in tpl["语义参数维度"] if p["role"] == "variable"]
        oald = (tpl.get("oald") or {}).get("definition") or ""
        engine = tpl.get("template_text") or ""
        a, b = _token_set(engine), _token_set(oald)
        union = a | b
        rows.append({
            **category,
            "词目": m["verb"], "义项号": m["sense_no"], "义位标签": m["sense_label"],
            "层级": m["tier_label"],
            "槽位取值": "；".join(f"{p['label']}={p['value_label']}" for p in params),
            "可实例化释义句（引擎草稿）": engine,
            "OALD10 释义": oald,
            "OALD 词数": len(b), "模板词数": len(a),
            "Jaccard 词集相似度": round(len(a & b) / len(union), 4) if union else 0.0,
        })
    return rows


def syntax_rows(context: Sequence[Dict[str, Any]],
                feature_meta: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """步骤 5：A1-A3 逐成员取值 + 句法核验提示（不进聚类/母图式）。"""
    rows = []
    for m in context:
        row = {"词目": m["verb"], "义项号": m["sense_no"],
               "义位标签": m["sense_label"], "层级": m["tier_label"]}
        for code in VERIFY_CODES:
            row[f"{code} 取值"] = _label(m["vector"].get(code), feature_meta, code)
        row["核验提示"] = (
            "A1=终点 NP 强制 / A2=路径须 PP 实现 / A3=主语 Figure 严格约束；"
            "若槽位组合句法不成立，回②修订后重跑聚类")
        rows.append(row)
    return rows


def gradient_rows(context: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """步骤 6：原型梯度标注（与 tier 快照同源，可单独导出）。"""
    return [{
        "排名": m["rank"], "词目": m["verb"], "义项号": m["sense_no"],
        "义位标签": m["sense_label"], "原型梯度": m["tier_label"],
        "是否 medoid": "是" if m["is_medoid"] else "否",
        "到 medoid 距离": round(m["gower_to_medoid"], 4),
    } for m in context]


def oald_comparison_rows(template_rows: Sequence[Dict[str, Any]]
                         ) -> List[Dict[str, Any]]:
    """步骤 7：范畴化释义 vs OALD 逐条独立释义（含确定性相似度指标）。"""
    return [{
        "词目": r["词目"], "义项号": r["义项号"], "层级": r["层级"],
        "范畴化释义（同框架）": r["可实例化释义句（引擎草稿）"],
        "OALD 独立释义": r["OALD10 释义"],
        "Jaccard 词集相似度": r["Jaccard 词集相似度"],
        "口径差异": "统一框架显性呈现共性/参数差异/原型梯度；OALD 为孤立释义",
    } for r in template_rows]
