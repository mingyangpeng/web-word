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


def schema_draft_text(schema: Dict[str, Any]) -> str:
    """母图式引擎草稿文字（确定性、无 LLM；与释义模板同一「可恢复基线」）。

    输出形如「本簇共享 [主体=人/动物、以…方式]；可变参数：M2 行进样态、
    P5 路径构型。」——核心要素取 value_label/mean，槽位取 code+label。
    """
    core = schema.get("core_features") or []
    slots = schema.get("variable_slots") or []
    parts: List[str] = []
    if core:
        core_desc = "、".join(
            f"{f.get('label') or f.get('code')}"
            + (f"（{f.get('value_label')}）" if f.get("value_label") else "")
            for f in core)
        parts.append(f"本簇共享：{core_desc}")
    if slots:
        slot_desc = "、".join(
            f"{s.get('code')} {s.get('label') or ''}".strip() for s in slots)
        parts.append(f"可变参数：{slot_desc}")
    return "；".join(parts) if parts else "本簇无可提炼的共享语义要素。"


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
