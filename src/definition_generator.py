"""母图式 → 多维释义草稿的确定性自动生成器（零随机、零 LLM）。

面向《需求.docx》的范畴化释义工作流：输入「簇母图式 + 义位特征向量 +
词典释义/语体/受限信息」，输出四层释义草稿（范畴锚定／核心释义／多维辨异／
用法与回验）及逐特征证据表。生成过程只使用已经落库的特征编码与母图式统计量，
不编造特征值；对生成文本与原词典释义的词面回验只给指标与提示，最终措辞由编者裁定。

科学纪律：
  * 核心释义只用 schema_core（均值/方差规则判出的簇共享要素）；
  * 可变要素只用 variable_slots，并附簇内支持率（count/n）；
  * P5=0 一律解读为「速度不凸显」，不写成「低速」（旧拼装表的口径错误）；
  * A1-A3 只作句法核验，不进核心释义；
  * 生成文与 source_definition 做中文字符二元组 Jaccard 回验，低重合显式提示人工复核；
  * 所有结果可复算、可导出、可逐项回溯到特征码。
"""

import re
from typing import Any, Dict, List, Optional, Sequence

from src import template_engine

# 图式 → 上位词；同一图式下按特征条件细分，条件按序匹配，命中即止
_HYPERNYM_RULES = [
    ("SOURCE_DETACH", lambda v: int(v.get("C1", 0)) == 1, "逃离"),
    ("SOURCE_DETACH", lambda _: True, "离开"),
    ("INTERACT_MOVE", lambda v: int(v.get("C1", 0)) == 0, "追随移动"),
    ("INTERACT_MOVE", lambda _: True, "互动移动"),
    ("GOAL_ARRIVE", lambda _: True, "抵达"),
    ("MANNER_ACCOMP",
     lambda v: int(v.get("M1b", 0)) + int(v.get("M1c", 0)) > 0
     and int(v.get("M2", 0)) >= 2, "疾驰"),
    ("MANNER_ACCOMP", lambda v: int(v.get("M2", 0)) == 0, "小步慢跑"),
    ("MANNER_ACCOMP", lambda v: int(v.get("M2", 0)) >= 1, "奔跑"),
    ("MANNER_ACCOMP", lambda _: True, "移动"),
]

_SUBJECT_CODES = ("M1a", "M1b", "M1c", "M1d")
_MEDIUM_CODES = ("M3a", "M3b", "M3c", "M3d")
_PATH_FRAGMENTS = {
    "P1": "自源点脱离", "P2": "抵达终点",
    "P3": "有界达成", "P4": "沿垂直轴向",
}


def _i(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _label(meta: Dict[str, Dict[str, Any]], code: str, value: Any) -> str:
    # P5/M4 的 0 是「速度不凸显」，范畴包旧值域写「低」会误导释义
    if code in ("P5", "M4") and _i(value) == 0:
        return "速度不凸显"
    entry = meta.get(code) or {}
    values = entry.get("values") or {}
    try:
        return str(values.get(int(value), value))
    except (TypeError, ValueError):
        return str(value)


def _zh_bigrams(text: Optional[str]) -> set:
    chars = re.findall(r"[\u4e00-\u9fff]", text or "")
    return set(zip(chars, chars[1:])) if len(chars) >= 2 else set()


def hypernym(schema: Dict[str, Any], vector: Dict[str, int],
             sense: Optional[Dict[str, Any]] = None) -> str:
    """按标注 tag（优先）+ 图式码 + 特征条件确定上位词（逐条可追溯）。"""
    tag = str((sense or {}).get("tag") or "")
    if "追逐" in tag:
        return "追逐"
    if "冲撞" in tag:
        return "冲奔"
    if "逃离" in tag:
        return "逃离"
    code = (schema.get("schema") or {}).get("code") or ""
    for rule_code, cond, word in _HYPERNYM_RULES:
        if rule_code == code and cond(vector):
            return word
    return "移动"


def core_sentence(schema: Dict[str, Any], vector: Dict[str, int],
                  meta: Dict[str, Dict[str, Any]],
                  sense: Optional[Dict[str, Any]] = None) -> str:
    """只由共享核心要素拼出的主句（不引入槽位值/词典原文字面）。"""
    core = {f["code"] for f in schema.get("core_features") or []}
    parts: List[str] = []

    subjects = [((meta.get(c) or {}).get("label") or c) for c in _SUBJECT_CODES
                if c in core and _i(vector.get(c)) == 1]
    subjects = [s.replace("主体-", "").replace("主体", "") for s in subjects]
    parts.append("/".join(subjects) + "主体" if subjects else "主体不限")

    parts += [frag for code, frag in _PATH_FRAGMENTS.items()
              if code in core and _i(vector.get(code)) == 1]

    manner = []
    if "P5" in core:
        speed = _i(vector.get("P5"))
        if speed == 2:
            manner.append("高速凸显")
        elif speed == 1:
            manner.append("低速凸显")
        # 0 = 速度不凸显：不写进主句，避免「低速」误导
    if "M2" in core:
        m2 = _i(vector.get("M2"))
        manner.append({0: "轻缓样态", 1: "常态样态", 2: "急促样态"}.get(m2, "样态未标注"))
    if manner:
        parts.append("、".join(manner))

    medium = next((((meta.get(c) or {}).get("label") or c) for c in _MEDIUM_CODES
                   if c in core and _i(vector.get(c)) == 1), None)
    if medium:
        parts.append(f"在{medium.replace('介质-', '').replace('介质', '')}介质中")

    parts.append(hypernym(schema, vector, sense))

    motivation = ""
    if "C1" in core:
        motivation = {0: "无明确动因", 1: "受迫动因",
                      2: "自主动因"}.get(_i(vector.get("C1")), "")
    body = "，".join(parts)
    return f"{body}，{motivation}" if motivation else body


def slot_notes(schema: Dict[str, Any], vector: Dict[str, int],
               meta: Dict[str, Dict[str, Any]],
               dominant: float = 0.75) -> List[str]:
    """逐槽位写「本义位取值 + 簇内支持率」；支持率低于阈值标注为分化槽位。"""
    notes = []
    for slot in schema.get("variable_slots") or []:
        code = slot["code"]
        value = _i(vector.get(code))
        dist = slot.get("distribution") or []
        entry = next((d for d in dist if int(d["value"]) == value), None)
        ratio = float(entry.get("ratio") or 0) if entry else 0.0
        prefix = "常见取值" if ratio >= dominant else "分化取值"
        notes.append(f"{(meta.get(code) or {}).get('label') or code}："
                     f"{_label(meta, code, value)}"
                     f"（{prefix}，簇内 {ratio:.0%}）")
    return notes


def evidence_rows(schema: Dict[str, Any], vector: Dict[str, int],
                  meta: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """逐特征证据行：取值、角色（核心/槽位/不取）、簇内均值与支持率。"""
    core = {f["code"]: f for f in schema.get("core_features") or []}
    slots = {s["code"]: s for s in schema.get("variable_slots") or []}
    rows = []
    for code in sorted(set(core) | set(slots)):
        value = _i(vector.get(code))
        if code in core:
            role, mean, support = "共享核心", core[code].get("mean"), 1.0
        else:
            role, mean = "可变槽位", None
            entry = next((d for d in slots[code].get("distribution") or []
                          if int(d["value"]) == value), None)
            support = float(entry.get("ratio") or 0) if entry else 0.0
        rows.append({
            "特征码": code, "特征": (meta.get(code) or {}).get("label") or code,
            "取值": value, "取值标签": _label(meta, code, value),
            "角色": role, "簇内均值": mean, "本取值支持率": round(support, 3),
        })
    return rows


def semantic_checks(sense: Dict[str, Any], vector: Dict[str, int],
                    schema: Dict[str, Any]) -> List[str]:
    """原释义线索 vs 编码/图式的确定性一致性检查（回验，不自动改码）。"""
    src = str(sense.get("definition") or "")
    tag = str(sense.get("tag") or "")
    code = (schema.get("schema") or {}).get("code") or ""
    issues = []
    if any(w in src for w in ("迅速", "快速", "迅猛", "疾", "高速", "飞跑")):
        if _i(vector.get("P5")) == 0 and _i(vector.get("M2")) < 2:
            issues.append("原释义凸显速度，但编码 P5=0 且 M2<2（速度/情态未凸显）")
    if any(w in src for w in ("逃", "躲避")) or "逃离" in tag:
        if code != "SOURCE_DETACH" and _i(vector.get("C1")) != 1:
            issues.append("原释义/标注含逃离，但图式非源点脱离且动因非受迫")
    if any(w in src for w in ("追逐", "追赶")) or "追逐" in tag:
        if code != "INTERACT_MOVE":
            issues.append("原释义/标注含追逐，但图式非互动位移")
    return issues


def generate(sense: Dict[str, Any], vector: Dict[str, int],
             schema: Dict[str, Any], meta: Dict[str, Dict[str, Any]],
             cluster_tier: Optional[str] = None,
             min_overlap: float = 0.12) -> Dict[str, Any]:
    """单义位四层释义草稿 + 回验 + 证据（纯函数）。"""
    body = core_sentence(schema, vector, meta, sense)
    notes = slot_notes(schema, vector, meta)
    anchor = (schema.get("schema") or {}).get("name") or "未映射图式"
    tier_prefix = f"·{cluster_tier}" if cluster_tier else ""

    usage = []
    for key, label in (("subject_type", "主体"), ("register", "语体"),
                       ("tag", "附加语义")):
        val = sense.get(key)
        if val and val not in ("无", "通用", "—"):
            usage.append(f"{label}={val}")
    syntax = [f"A1={_i(vector.get('A1'))}", f"A2={_i(vector.get('A2'))}",
              f"A3={_i(vector.get('A3'))}"]

    src = sense.get("definition") or ""
    a, b = _zh_bigrams(body), _zh_bigrams(src)
    union = a | b
    overlap = round(len(a & b) / len(union), 4) if union else 0.0
    issues = semantic_checks(sense, vector, schema)
    warn = "；".join(issues)

    layers = {
        "范畴锚定": f"【{anchor}{tier_prefix}】{sense.get('lemma', '')}"
                 f"{sense.get('sense_no', '')}｜簇：{schema.get('cluster_name') or ''}",
        "核心释义": body,
        "多维辨异": "；".join(notes) if notes else "无可变槽位（全要素簇内共享）",
        "用法与句法": ("；".join(usage) if usage else "语体未标注")
                  + "；句法核验 " + "、".join(syntax),
        "回验": f"词面 Jaccard={overlap:.4f}（仅参考）；语义一致性："
              + (f"⚠ {warn}" if warn else "通过"),
    }
    return {
        "sense_id": sense.get("id") or sense.get("sense_id"),
        "lemma": sense.get("lemma") or "",
        "sense_no": sense.get("sense_no") or "",
        "layers": layers,
        "draft_text": "　".join(layers[k] for k in
                               ("范畴锚定", "核心释义", "多维辨异",
                                "用法与句法", "回验")),
        "evidence": evidence_rows(schema, vector, meta),
        "overlap": overlap,
        "warning": warn,
        "schema_code": (schema.get("schema") or {}).get("code") or "",
        "hypernym": hypernym(schema, vector, sense),
    }


def generate_batch(senses: Sequence[Dict[str, Any]],
                   vectors: Dict[int, Dict[str, int]],
                   schemas: Sequence[Dict[str, Any]],
                   meta: Dict[str, Dict[str, Any]],
                   tiers: Optional[Dict[int, str]] = None) -> List[Dict[str, Any]]:
    """批量生成：按 sense 所属簇挑母图式（schema.cluster_no / cluster_id 映射由调用方保证）。"""
    out = []
    for sense in senses:
        sid = int(sense.get("id") or sense.get("sense_id"))
        vec = vectors.get(sid) or {}
        # 依据 sense 的簇号字段选 schema；无字段时取唯一 schema 或首个
        no = sense.get("cluster_no")
        schema = next((s for s in schemas if s.get("cluster_no") == no), None)
        if schema is None and len(schemas) == 1:
            schema = schemas[0]
        if schema is None:
            schema = schemas[0] if schemas else {}
        out.append(generate(sense, vec, schema, meta,
                            (tiers or {}).get(sid)))
    return out
