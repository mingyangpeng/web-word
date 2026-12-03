"""人机协同建模平台 —— 步骤 5 共享事件母图式 + 多维释义模板。

与步骤 4 同一纪律：**只复用 template_engine 的纯函数**（母图式提炼/槽位
实例化/模板文字渲染），不走其 cs_* 取数与范畴包解析；拼装节（assembly）
与特征元数据（feature_meta）在 hcd 域内自持——feature_meta 直派生
hcd_db.HCD_FEATURES（单一事实源），拼装节为常量（hcd 在 motion 15 码上新增
M4 运动速度，共 16 列，段配置语义一致故逐字沿用其结构；不建 configs 包——
避免与既有包高度重合触发 resolve_pack 误配，同 hcd_cluster 的决策）。

定位三元组：template_revisions 表按 (category, language, sense_id) 索引，
hcd 用 ``category="hcd"``、``language="en"``、``sense_id=hcd_senses.id``——
该表无外键约束、定位即字符串三元组，**复用整张修订表零新表**（修订版本
单语句原子自增、历史全量留痕、最新版为现行）。

AI 口径（需求步骤 5：AI 仅给出参考草稿，所有定稿由编者人工裁定）：引擎
输出即确定性参考草稿（无随机无 LLM），人工修订经 template_revision_db
留痕，与草稿并排对照。
"""

import json
import logging
from typing import Any, Dict, List, Optional

from src import hcd_db
from src.template_engine import (
    build_template,
    derive_cluster_schema_from_members,
    render_template_text,
)
from src.template_revision_db import (
    get_latest_revision,
    get_latest_revisions,
    list_revisions,
    save_revision,
)

logger = logging.getLogger(__name__)

# template_revisions 定位三元组的 hcd 命名空间（与 motion 修订互不可见）
HCD_CATEGORY = "hcd"
HCD_LANGUAGE = "en"

# ============================================
# 拼装节（hcd 域内自持；结构沿用 motion 包 template_assembly——
# 特征码全同、段类型 text/codes/fragments/values/concat 由 template_engine
# 通用拼装规则消费，引擎零词类名词）
# ============================================

HCD_TEMPLATE_ASSEMBLY: Dict[str, Any] = {
    "header": "【图式：{schema}】",
    "main_joiner": "，",
    "slots_section": "；[可变槽位: {slots}]",
    "slots_joiner": "；",
    "slots_entry": "{label}={value}",
    "slots_empty": "无（全要素簇内共享）",
    "segments": [
        {"codes": ["M1a", "M1b", "M1c", "M1d"],
         "strip_prefix": "主体 = ", "joiner": "/", "suffix": "主体",
         "fallback": "主体不限"},
        {"fragments": {
            "P1": "自源点出发",
            "P2": "抵达终点",
            "P3": "有界达成",
            "P4": "沿垂直轴向",
        }, "split_parts": True},
        {"concat": [
            {"values": [{"code": "P5", "suffix": "构型"},
                        {"code": "M2"}], "joiner": "、",
             "prefix": "以", "suffix": "方式"},
            {"codes": ["M3a", "M3b", "M3c", "M3d"],
             "strip_prefix": "介质 = ", "first_only": True,
             "template": "在{value}介质中"},
            {"text": "移动"},
        ]},
        {"values": [{"code": "C1"}], "prefix": "动因"},
    ],
}


def hcd_feature_meta() -> Dict[str, Dict[str, Any]]:
    """HCD_FEATURES → feature_meta（template_engine 消费形状，_feature_meta 同构）。

    dummy 子项 values 用 {1: 值标签, 0: 非值标签}（模板文字/槽位展示用）。
    """
    meta: Dict[str, Dict[str, Any]] = {}
    for feat in hcd_db.HCD_FEATURES:
        if feat["kind"] == "value":
            codes = [(feat["code"], feat["label"], feat["options"])]
        else:
            codes = [(sub, sub_label, None) for sub, sub_label in feat["subs"]]
        for code, label, options in codes:
            if options:
                values = {int(v): str(d).split("=", 1)[-1].strip()
                          for v, d in options}
            else:
                values = {1: "是", 0: "否"}
            meta[code] = {
                "code": code,
                "label": label.split(" ", 1)[-1] if " " in label else label,
                "group": feat["group"],
                "value_type": feat["value_type"],
                "in_clustering": not code.startswith("A"),
                "values": values,
            }
    return meta


def build_cluster_schema(cluster_meta: Dict[str, Any],
                         member_vectors: List[Dict[str, int]],
                         feature_meta: Optional[Dict[str, Dict[str, Any]]] = None,
                         ) -> Dict[str, Any]:
    """【母图式提炼·纯函数转发】簇成员特征矩阵 → 母图式草案。

    只提炼语义要素（in_clustering=true 的 P/M/C 16 列；A 组留给句法维度），
    划分规则确定性（binary 均值≥阈值 → 共享核心；方差>0 → 可变槽位），
    详见 derive_cluster_schema_from_members。
    """
    return derive_cluster_schema_from_members(
        cluster_meta, member_vectors, feature_meta or hcd_feature_meta())


def build_sense_template(sense_row: Dict[str, Any],
                         vector: Dict[str, int],
                         cluster_schema: Optional[Dict[str, Any]],
                         feature_meta: Optional[Dict[str, Dict[str, Any]]] = None,
                         ) -> Dict[str, Any]:
    """【槽位实例化·纯函数转发】义位 + 向量 + 母图式 → 四维模板（含词典对照）。"""
    meta = feature_meta or hcd_feature_meta()
    return build_template(sense_row, vector, cluster_schema, meta,
                          assembly=HCD_TEMPLATE_ASSEMBLY)


def render_text(feature_meta: Dict[str, Dict[str, Any]],
                vector: Dict[str, int],
                cluster_schema: Optional[Dict[str, Any]]) -> str:
    """模板文字（确定性草稿；render_template_text + hcd 拼装节，fail-closed）。"""
    return render_template_text(
        feature_meta, vector, (cluster_schema or {}).get("schema"),
        (cluster_schema or {}).get("variable_slots") or [],
        assembly=HCD_TEMPLATE_ASSEMBLY)


# ============================================
# 修订留痕（template_revision_db 转发；定位三元组 hcd/en/sense_id）
# ============================================

def save_hcd_revision(sense_id: int, revision_text: str, actor: Any,
                      note: Optional[str] = None,
                      sense_ref: Optional[str] = None) -> Dict[str, Any]:
    """保存人工修订（版本自增；actor 会话用户，权限在 template_revision_db）。"""
    return save_revision(HCD_CATEGORY, HCD_LANGUAGE, sense_id,
                         revision_text, actor, note=note, sense_ref=sense_ref)


def latest_hcd_revision(sense_id: int) -> Optional[Dict[str, Any]]:
    """单义位最新人工修订（无修订/库不可用 → None——回退引擎草稿）。"""
    return get_latest_revision(HCD_CATEGORY, HCD_LANGUAGE, sense_id)


def latest_hcd_revisions(sense_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """批量取最新人工修订（bundle 导出 N+1 收口；{sense_id: 行}）。"""
    return get_latest_revisions(HCD_CATEGORY, HCD_LANGUAGE, sense_ids)


def list_hcd_revisions(sense_id: int, limit: int = 20) -> List[Dict[str, Any]]:
    """修订历史（新在前；list_revisions 无 limit 参数，此处切片截断）。"""
    return list_revisions(HCD_CATEGORY, HCD_LANGUAGE, sense_id)[:limit]


# ============================================
# 共享母图式文字 + 簇级修订（batch110：⑤ 切换簇后可自定义/一键恢复）
# ============================================
# 母图式是「运行×簇」级对象，复用 template_revisions 整张表零新表：
#   category="hcd_schema" / language="en" / sense_id=cluster_id（簇主键唯一），
#   sense_ref="run#N/簇M" 供历史表人类可读。与义位级 hcd/en/sense_id 互不串。

HCD_SCHEMA_CATEGORY = "hcd_schema"
# 研究者未定稿的占位文本（一键恢复目标；非引擎生成、不含任何图式内容）
SCHEMA_UNDEFINED_TEXT = "（待研究者定稿）"


def schema_statistics_text(members: List[Dict[str, int]],
                           feature_meta: Optional[Dict[str, Dict[str, Any]]] = None,
                           top_n: int = 8) -> str:
    """簇级**统计摘要**文字（batch116 职责重定义；纯统计、无图式概括）。

    方法论底线：图式是认知构型，机器做不出——引擎只统计。本函数只读成员
    编码向量，输出「本簇共 N 义位；高频共现特征……；特征取值分布……」，
    **不产出任何「共享/图式/可变参数」等概括措辞**，填 ⑤ 板块 1/2 左侧
    只读参考区，标「引擎参考｜不可修改」。

    - members: [{code: value}, ...]（16 列聚类特征向量）；
    - feature_meta: 用于取中文标签（缺省 hcd_feature_meta()）；
    - 高频共现：取值非 0 的特征按出现比例降序取前 top_n；
    - 取值分布：每个高频特征列出各取值占比（>0 的取值）。
    """
    n = len(members)
    if n == 0:
        return "本簇无成员，无统计摘要。"
    meta = feature_meta or hcd_feature_meta()
    counts: Dict[str, Dict[int, int]] = {}
    for row in members:
        for code, value in row.items():
            try:
                iv = int(value)
            except (TypeError, ValueError):
                continue
            if iv == 0:
                continue
            counts.setdefault(code, {})[iv] = counts.setdefault(code, {}).get(iv, 0) + 1
    ranked = sorted(
        counts.items(),
        key=lambda kv: (-sum(kv[1].values()), kv[0]),
    )[:max(1, top_n)]
    if not ranked:
        return f"本簇共 {n} 个义位；16 项聚类特征全为 0，无高频共现特征。"
    cooc = "、".join(
        f"{meta.get(code, {}).get('label') or code}"
        f"（{sum(dist.values())}/{n}={sum(dist.values()) / n:.0%}）"
        for code, dist in ranked)
    dist_parts = []
    for code, dist in ranked:
        label = meta.get(code, {}).get("label") or code
        pieces = []
        for value, cnt in sorted(dist.items(), reverse=True):
            desc = ""
            for v, d in meta.get(code, {}).get("options", []) or []:
                if v == value:
                    desc = str(d).split("=", 1)[-1].strip()
                    break
            pieces.append(f"{value}={desc or '—'} {cnt}/{n}={cnt / n:.0%}")
        dist_parts.append(f"{label}: " + "；".join(pieces))
    return (f"本簇共 {n} 个义位；高频共现特征：{cooc}。"
            "特征取值分布：" + " | ".join(dist_parts) + "。")


def schema_draft_text(schema: Dict[str, Any]) -> str:
    """兼容旧入口（batch116 前）：转调统计摘要的旧式入参形式。

    新代码应直接调 schema_statistics_text(members, feature_meta)。此函数
    仅保留给历史调用与回退路径：从 schema 的 core_features/variable_slots
    反推一份**统计式**描述（不再产出图式措辞）。
    """
    core = schema.get("core_features") or []
    slots = schema.get("variable_slots") or []
    if not core and not slots:
        return "本簇无可统计的高频共现特征。"
    parts = [f"{f.get('label') or f.get('code')}（均值 {f.get('mean')}）" for f in core]
    parts += [f"{s.get('code')} {s.get('label') or ''}".strip() for s in slots]
    return "本簇高频共现特征（统计参考）：" + "、".join(parts) + "。"


def save_hcd_schema_revision(cluster_id: int, text: str, actor: Any,
                             note: Optional[str] = None,
                             sense_ref: Optional[str] = None) -> Dict[str, Any]:
    """母图式人工修订（簇级定位；版本自增留痕，权限同 template_revision_db）。"""
    return save_revision(HCD_SCHEMA_CATEGORY, HCD_LANGUAGE, cluster_id,
                         text, actor, note=note, sense_ref=sense_ref)


def latest_hcd_schema_revision(cluster_id: int) -> Optional[Dict[str, Any]]:
    """簇最新母图式修订（无/库降级 → None——回退引擎草稿）。"""
    return get_latest_revision(HCD_SCHEMA_CATEGORY, HCD_LANGUAGE, cluster_id)


def list_hcd_schema_revisions(cluster_id: int,
                              limit: int = 20) -> List[Dict[str, Any]]:
    """簇母图式修订历史（新在前）。"""
    return list_revisions(HCD_SCHEMA_CATEGORY, HCD_LANGUAGE, cluster_id)[:limit]


def is_hcd_schema_defined(cluster_id: int) -> bool:
    """簇是否已有研究者定稿（占位文本视为未定稿）。"""
    rev = latest_hcd_schema_revision(cluster_id)
    return bool(rev and (rev.get("revision_text") or "").strip()
                and rev["revision_text"].strip() != SCHEMA_UNDEFINED_TEXT)


# ============================================
# 簇级槽与释义句式（batch116：category=hcd_slots，结构化 JSON）
# ============================================

HCD_SLOTS_CATEGORY = "hcd_slots"


def save_hcd_slots(cluster_id: int, payload: Dict[str, Any], actor: Any,
                   note: Optional[str] = None,
                   sense_ref: Optional[str] = None) -> Dict[str, Any]:
    """保存簇级「可变参数槽 + 释义句式」结构化定义（版本留痕）。"""
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return save_revision(HCD_SLOTS_CATEGORY, HCD_LANGUAGE, cluster_id,
                         text, actor, note=note, sense_ref=sense_ref)


def latest_hcd_slots(cluster_id: int) -> Optional[Dict[str, Any]]:
    """簇最新槽与句式定义（返回解析后的 payload；无/库降级 → None）。"""
    rev = get_latest_revision(HCD_SLOTS_CATEGORY, HCD_LANGUAGE, cluster_id)
    if not rev:
        return None
    try:
        data = json.loads(rev.get("revision_text") or "")
        return data if isinstance(data, dict) else None
    except (TypeError, ValueError):
        return None


def list_hcd_slots_revisions(cluster_id: int,
                             limit: int = 20) -> List[Dict[str, Any]]:
    """簇槽与句式修订历史（新在前）。"""
    return list_revisions(HCD_SLOTS_CATEGORY, HCD_LANGUAGE, cluster_id)[:limit]


def slots_payload(rows: List[Dict[str, Any]], sentence: str) -> Dict[str, Any]:
    """表单行 → 结构化槽定义 payload（纯函数，供 UI 与测试共用）。

    rows 每行: {id, label_zh, label_en, placeholder, source_feature, values}
    values 为逗号分隔的字符串（如 "bounded=有界,unbounded=无界"）。
    """
    slots: List[Dict[str, Any]] = []
    for row in rows:
        if not str(row.get("id") or "").strip():
            continue
        raw_values = str(row.get("values") or "")
        values = []
        for piece in raw_values.split(","):
            part = piece.strip()
            if not part:
                continue
            if "=" in part:
                code, label = part.split("=", 1)
                values.append({"code": code.strip(), "label": label.strip()})
            else:
                values.append({"code": part, "label": part})
        slots.append({
            "id": str(row["id"]).strip(),
            "label_zh": str(row.get("label_zh") or "").strip(),
            "label_en": str(row.get("label_en") or "").strip(),
            "placeholder": str(row.get("placeholder") or "").strip(),
            "source_feature": str(row.get("source_feature") or "").strip(),
            "values": values,
        })
    return {"slots": slots, "sentence": str(sentence or "").strip()}


def instantiate_sentence(payload: Optional[Dict[str, Any]],
                         slot_values: Dict[str, str],
                         figure: str = "") -> str:
    """按研究者定稿的占位句式填槽生成释义初稿（纯函数，机械替换）。

    占位符：[Figure]（或 {Figure} 兼容旧式）用 figure；[slot_id] 用
    slot_values[slot_id]（大小写不敏感）；未提供的槽原样保留占位符（提示
    研究者补值）——不猜、不生成。
    """
    if not payload or not payload.get("sentence"):
        return ""
    text = str(payload["sentence"])
    text = text.replace("[Figure]", figure or "")
    text = text.replace("{Figure}", figure or "")
    for sid, val in slot_values.items():
        text = text.replace(f"[{sid}]", str(val))
        text = text.replace(f"[{sid.lower()}]", str(val))
        text = text.replace(f"[{sid.upper()}]", str(val))
    return text


# ============================================
# 子簇级修订键（batch121：⑥ 释义粒度下沉到叶子子簇）
# ============================================
# 细分方案的子簇存于 hcd_subclusters（自增 id 与 hcd_clusters **独立两套
# id 空间**，数值必撞）——沿用 template_revisions 定位三元组零新表的既定
# 做法，但 category 加 ``_sub`` 后缀隔离命名空间：hcd_schema_sub /
# hcd_slots_sub，sense_id = hcd_subclusters.id。父簇修订（hcd_schema /
# hcd_slots）与之互不可见，同一 template_revisions 表承载两层账本。
# sense_ref 建议形如 "subrun#N/簇1.1"，历史表人类可读。

HCD_SCHEMA_SUB_CATEGORY = "hcd_schema_sub"
HCD_SLOTS_SUB_CATEGORY = "hcd_slots_sub"


def save_hcd_sub_schema_revision(subcluster_id: int, text: str, actor: Any,
                                 note: Optional[str] = None,
                                 sense_ref: Optional[str] = None,
                                 ) -> Dict[str, Any]:
    """子簇母图式人工修订（hcd_schema_sub 命名空间；版本自增留痕）。"""
    return save_revision(HCD_SCHEMA_SUB_CATEGORY, HCD_LANGUAGE,
                         subcluster_id, text, actor, note=note,
                         sense_ref=sense_ref)


def latest_hcd_sub_schema_revision(
        subcluster_id: int) -> Optional[Dict[str, Any]]:
    """子簇最新母图式修订（无/库降级 → None——回退引擎草稿）。"""
    return get_latest_revision(HCD_SCHEMA_SUB_CATEGORY, HCD_LANGUAGE,
                               subcluster_id)


def list_hcd_sub_schema_revisions(subcluster_id: int,
                                  limit: int = 20) -> List[Dict[str, Any]]:
    """子簇母图式修订历史（新在前）。"""
    return list_revisions(HCD_SCHEMA_SUB_CATEGORY, HCD_LANGUAGE,
                          subcluster_id)[:limit]


def is_hcd_sub_schema_defined(subcluster_id: int) -> bool:
    """子簇是否已有研究者定稿（占位文本视为未定稿，口径同父簇）。"""
    rev = latest_hcd_sub_schema_revision(subcluster_id)
    return bool(rev and (rev.get("revision_text") or "").strip()
                and rev["revision_text"].strip() != SCHEMA_UNDEFINED_TEXT)


def save_hcd_sub_slots(subcluster_id: int, payload: Dict[str, Any],
                       actor: Any, note: Optional[str] = None,
                       sense_ref: Optional[str] = None) -> Dict[str, Any]:
    """保存子簇级「可变参数槽 + 释义句式」结构化定义（版本留痕）。"""
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return save_revision(HCD_SLOTS_SUB_CATEGORY, HCD_LANGUAGE,
                         subcluster_id, text, actor, note=note,
                         sense_ref=sense_ref)


def latest_hcd_sub_slots(subcluster_id: int) -> Optional[Dict[str, Any]]:
    """子簇最新槽与句式定义（解析后 payload；无/库降级 → None）。"""
    rev = get_latest_revision(HCD_SLOTS_SUB_CATEGORY, HCD_LANGUAGE,
                              subcluster_id)
    if not rev:
        return None
    try:
        data = json.loads(rev.get("revision_text") or "")
        return data if isinstance(data, dict) else None
    except (TypeError, ValueError):
        return None


def list_hcd_sub_slots_revisions(subcluster_id: int,
                                 limit: int = 20) -> List[Dict[str, Any]]:
    """子簇槽与句式修订历史（新在前）。"""
    return list_revisions(HCD_SLOTS_SUB_CATEGORY, HCD_LANGUAGE,
                          subcluster_id)[:limit]
