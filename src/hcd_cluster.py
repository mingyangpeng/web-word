"""人机协同建模平台 —— 步骤 4 语义分析（Gower/UPGMA/谱系树/MDS/原型/G3 锁定）。

数据链：hcd_feature_codings（主标注者编码，16 聚类码齐全）→ load_hcd_matrix
   → gower_matrix（复用 cluster_analysis 纯函数）→ linkage（average=UPGMA）
   → dendro dict（键契约对齐 build_dendrogram_data，谱系树渲染可直接消费）
   → recut_clusters（k 滑块交互切割，复用）→ compute_hcd_typicality
     （medoid + 三分位原型/次典型/边缘）→ save_hcd_cluster_run（三表落库）
   → G3 分立复核（merge/split/keep）→ set_hcd_cluster_locked（锁定闸）。

与 cluster_analysis（d1/cs_* 体系）的关系：**只 import 纯函数**（gower_matrix/
linkage_from_distance_matrix/recut_clusters/medoid_index/assign_tiers/
classical_mds_coordinates/build_sense_graph_data/next_interactive_version），
不走其 cs_* 取数与 categories 表依赖——两套研究工具不共键的纪律同 hcd_db。
value_types/ranges 直接派生自 hcd_db.HCD_FEATURES（单一事实源），**不建
configs 范畴包**：hcd 在 motion 15 码上新增 M4 运动速度（共 16 列），建包会
进 CATEGORIES() 与 template_engine.resolve_pack 的重合度扫描（与既有包高度
重合 → 先扫到者赢的误配风险），hcd 直传参数即可。

页面闸门（hcd_platform_page tab④）：编码完整率 100% 硬闸（未齐提示去②补标）；
α 信度达标（hcd_db.batch_has_passed）为 G3 锁定的硬前置——未达标可探索计算
（明确警示「仅供内部探索」），锁定必须达标（需求口径：核验完毕的特征矩阵）。

二阶细分（batch120，层级嵌套范畴化）：一阶全局切割的高异质大类（如簇 1
数百义位）**单独提取、同框架二次聚类**——load_parent_cluster_matrix 从
已保存运行重建父簇子矩阵（同一标注者编码、同一 16 码、同一固定值域 Gower，
子集方阵与全局方阵对应子阵逐位一致）→ build_hcd_dendrogram/compute_hcd_
typicality/build_hcd_graph 直接复用（同一棵 UPGMA 数学）→ parent_cluster_
diagnostics（规模/离散度/常量 vs 活跃特征）与 silhouette_scan（k_sub 扫描
轮廓系数 + 链式效应预警 + 槽位收益）辅助选 k → syntax_crosstab（A1-A3
外部效度交叉检验，A 组仍不进聚类）→ save_hcd_subcluster_run 三表落库
（一阶三表零改动，方案依附 (parent_run_id, parent_cluster_id)，is_active
同父簇互斥）→ 子簇级 G3 锁定。方法学要点：直接复用原 Gower 子矩阵保持
两层绝对同口径；零方差常数特征只稀释距离绝对值不改树形/medoid/轮廓。
"""

import json
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from src import hcd_db
from src.cluster_analysis import (
    RECUT_K_DEFAULT,          # 需求 k=5 探索性切分默认值
    RECUT_K_MAX,              # 交互切割 k 上限（二阶扫描同口径沿用）
    build_sense_graph_data,
    cut_height_for,
    gower_matrix,
    linkage_from_distance_matrix,
    medoid_index,
    next_interactive_version,
    assign_tiers,
    recut_clusters,
)
from src.mysql_db import get_db_cursor

logger = logging.getLogger(__name__)

# 对外 API（页面经本模块调用纯函数转发——单一入口，cluster_analysis 的
# cs 取数不进 hcd 链路）
__all__ = [
    "ALGORITHM", "DEFAULT_K", "HAS_SCIPY",
    "load_hcd_matrix", "load_hcd_seed_matrix", "seed_codebook_groups",
    "SEED_CLUSTER_FEATURES", "SEED_FEATURE_LABELS",
    "build_hcd_dendrogram", "compute_hcd_typicality",
    "build_hcd_graph", "save_hcd_cluster_run", "list_hcd_cluster_runs",
    "latest_hcd_cluster_run", "get_hcd_cluster_run", "set_hcd_cluster_locked",
    "count_locked_clusters", "reassign_hcd_member", "split_hcd_member",
    "refresh_hcd_cluster_sizes", "delete_hcd_cluster_run",
    "recut_clusters", "gower_matrix",
    # 二阶细分（batch120：大类下挂子簇方案，一阶运行零改动）
    "SUB_VERSION_PREFIX", "load_parent_cluster_matrix",
    "parent_cluster_diagnostics", "silhouette_scores", "silhouette_scan",
    "syntax_crosstab", "save_hcd_subcluster_run",
    "list_hcd_subcluster_runs", "get_hcd_subcluster_run",
    "set_hcd_subcluster_locked", "count_locked_subclusters",
    "set_active_hcd_subcluster_run", "active_hcd_subcluster_run",
    "active_subrun_for_members", "subcluster_leaf_views",
    "delete_hcd_subcluster_run",
]

ALGORITHM = "Gower+average"
DEFAULT_K = RECUT_K_DEFAULT
GRAPH_EDGES_LIMIT = 100

try:  # cophenetic 共表相关系数（scipy 可选，与 cluster_analysis 同降级口径）
    from scipy.cluster.hierarchy import cophenet as _scipy_cophenet
    from scipy.spatial.distance import squareform as _scipy_squareform

    HAS_SCIPY = True
except ImportError:  # pragma: no cover —— 环境差异分支
    _scipy_cophenet = None
    _scipy_squareform = None
    HAS_SCIPY = False

# ============================================
# 取数与特征元数据（hcd_db 单一事实源）
# ============================================


def _clustering_value_types() -> Tuple[Dict[str, str], Dict[str, Tuple[float, float]]]:
    """16 个聚类码的 value_type 与 ordinal ranges（hcd_db.HCD_FEATURES 派生）。"""
    value_types: Dict[str, str] = {}
    ranges: Dict[str, Tuple[float, float]] = {}
    for feat in hcd_db.HCD_FEATURES:
        if feat["kind"] == "value":
            code = feat["code"]
            if code.startswith("A"):
                continue
            value_types[code] = feat["value_type"]
            if feat["value_type"] == "ordinal":
                vals = [v for v, _d in feat["options"]]
                ranges[code] = (float(min(vals)), float(max(vals)))
        else:
            for sub, _label in feat["subs"]:
                if sub.startswith("A"):
                    continue
                value_types[sub] = feat["value_type"]
    return value_types, ranges


# ①-B 分域细码：6 维名义变量（D 域 + G/R/M/A/S），作为 Gower 距离的新依据。
# 通用 18/19 码仍留在 members[].features，供 ⑥ 母图式/释义模板与导出消费——
# 「切到新码本」= 切换距离依据，不是抹掉通用码（批次 125）。
SEED_CLUSTER_FEATURES: Tuple[str, ...] = (
    "domain", "gait_code", "path_code", "manner_code", "actor_code",
    "social_code")
SEED_FEATURE_LABELS: Dict[str, str] = {
    "domain": "运动域 D", "gait_code": "步态 G", "path_code": "路径 R",
    "manner_code": "情态 M", "actor_code": "参与者 A", "social_code": "社会 S",
}


def _seed_value_types() -> Tuple[Dict[str, str], Dict[str, Tuple[float, float]]]:
    """6 维细码全为名义变量：Gower 中不一致记 1、一致记 0，无需值域。"""
    return {k: "nominal" for k in SEED_CLUSTER_FEATURES}, {}


def load_hcd_seed_matrix(legacy_matrix: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """把 ①-B 生效码本的 6 维细码挂到旧码矩阵上，供 Gower 聚类消费。

    members[].features 仍是通用 16 码（⑥ 模板/A 组核验/导出快照照旧）；
    members[].seed_features 才是本次 Gower 输入。ok 要求两侧编码都齐全，
    缺码义位直接剔除并计入 incomplete（页面按闸提示）。
    """
    out: Dict[str, Any] = dict(legacy_matrix or {})
    out["source"] = "seed"
    try:
        from src import hcd_seed_codebook as sc
        book = sc.get_active_codebook()
    except Exception as e:  # noqa: BLE001 —— 模块/库异常等同无码本
        logger.error(f"load_hcd_seed_matrix: codebook unavailable: {e}")
        book = None
    if not book:
        out.update({"ok": False, "reason": "no_codebook",
                    "members": [], "incomplete": len(out.get("members") or [])})
        return out
    try:
        from src import hcd_seed_codebook as sc
        rows = {int(r["sense_id"]): r for r in
                sc.list_codings(int(book["id"]), limit=5000)}
    except Exception as e:  # noqa: BLE001
        logger.error(f"load_hcd_seed_matrix: codings unavailable: {e}")
        rows = {}
    members: List[Dict[str, Any]] = []
    missing = 0
    for m in (out.get("members") or []):
        sid = int(m["sense_id"])
        r = rows.get(sid)
        if not r:
            missing += 1
            continue
        feats: Dict[str, str] = {}
        for k in SEED_CLUSTER_FEATURES:
            v = str(r.get(k) or "").strip()
            if not v:
                missing += 1
                break
            feats[k] = v
        else:
            m2 = dict(m)
            m2["seed_features"] = feats
            members.append(m2)
    value_types, ranges = _seed_value_types()
    out.update({
        "members": members, "value_types": value_types, "ranges": ranges,
        "codebook_version": book["version"],
        "codebook_id": int(book["id"]),
        "incomplete": missing,
        "reason": "" if not missing else "seed_incomplete",
        "ok": bool(members) and not missing
              and bool((legacy_matrix or {}).get("ok")),
    })
    return out


def load_hcd_matrix(coder_id: Optional[int] = None) -> Dict[str, Any]:
    """主标注者编码 → 聚类矩阵（完整率闸在返回值里，页面据此拦截）。

    Returns:
        {"ok": 完整率 100%（所有保留义位 16 码齐全）, "members": [...],
         "incomplete": 缺码义位数, "total": 保留义位数,
         "value_types": {...16 码}, "ranges": {ordinal 码: (min, max)}}；
        members 元素 {sense_id, verb, sense_no, sense_label, levin_class,
        features}——键名与 cluster_analysis 的 cs 成员 dict 对齐（sense_no
        即 hcd 的 sense_index），谱系树/MDS 渲染契约直接兼容。
    """
    rows = hcd_db.get_matrix_rows(coder_id) if coder_id else []
    value_types, ranges = _clustering_value_types()
    out: Dict[str, Any] = {"ok": False, "members": [], "incomplete": 0,
                           "total": 0, "value_types": value_types,
                           "ranges": ranges}
    if not rows:
        out["incomplete"] = out["total"] = len(hcd_db.list_senses(status="保留"))
        return out
    codes = hcd_db.HCD_CLUSTERING_CODES
    members: List[Dict[str, Any]] = []
    incomplete = 0
    for r in rows:
        feats_all = r.get("features") or {}
        feats = {c: feats_all[c] for c in codes if c in feats_all}
        if len(feats) != len(codes):
            incomplete += 1
            continue
        members.append({
            "sense_id": int(r["id"]),
            "verb": r["verb"],
            "sense_no": r["sense_index"],
            "sense_label": r["sense_label"],
            "levin_class": r.get("levin_class"),
            "features": feats,
        })
    members.sort(key=lambda m: (m["verb"], str(m["sense_no"]), m["sense_label"]))
    out["members"] = members
    out["incomplete"] = incomplete
    out["total"] = len(rows)
    out["ok"] = bool(members) and incomplete == 0
    return out


def build_hcd_dendrogram(matrix: Dict[str, Any], k: int = DEFAULT_K,
                         language: str = "en") -> Dict[str, Any]:
    """Gower 方阵 → average 联接 → dendro dict（键契约对齐 build_dendrogram_data）。

    k 为探索性切分参数（需求：k=5），写入 dendro 供渲染画参考线与保存进运行。
    scipy 缺失抛 ImportError（与 cluster_analysis 同降级口径，页面层拦截）。
    """
    members = matrix["members"]
    if len(members) < 2:
        return {}
    value_types = matrix["value_types"]
    ranges = matrix["ranges"]
    use_seed = matrix.get("source") == "seed"
    vectors = [(m.get("seed_features") if use_seed else None) or m["features"]
               for m in members]
    dist = gower_matrix(vectors, value_types, ranges)
    z = linkage_from_distance_matrix(dist, method="average")
    cophenetic = None
    if HAS_SCIPY:
        try:
            import numpy as np

            # 口径：cophenet(Z, cond) 双参返回 (系数, 共表距离向量)；
            # 对比基准是原 Gower 紧凑向量（squareform(方阵)）——
            # 上一版用 pdist(方阵) 是「方阵行间欧氏距离」，口径全错
            cond = _scipy_squareform(np.asarray(dist, dtype=float))
            _coph_c, coph_dists = _scipy_cophenet(
                np.asarray(z, dtype=float), cond)
            if len(coph_dists) and np.std(cond) > 0:
                cophenetic = float(np.corrcoef(cond, coph_dists)[0][1])
        except Exception as e:  # noqa: BLE001 —— 共表系数失败不阻断主链
            logger.debug(f"cophenetic 计算失败（忽略）: {e}")
    return {
        "labels": [f"{m['verb']}-S{m['sense_no']}" for m in members],
        "linkage": z,
        "distance_matrix": dist,
        "n_senses": len(members),
        "method": "average",
        "metric": "gower",
        "feature_source": matrix.get("source", "legacy"),
        "codebook_id": matrix.get("codebook_id"),
        "codebook_version": matrix.get("codebook_version"),
        "language": language,
        "k": int(k),
        "cut_height": cut_height_for(z, int(k)),
        "members": members,
        "cophenetic": cophenetic,
    }


def compute_hcd_typicality(dendro: Dict[str, Any], recut: Dict[str, Any],
                           prototype_share: float = 1 / 3,
                           periphery_share: float = 1 / 3,
                           ) -> List[Dict[str, Any]]:
    """每簇 medoid + 距离三分位 tier（输出形状对齐 _render_tier_bars 消费）。

    口径与 cluster_analysis.compute_medoid_ranking 一致：medoid = 簇内到其他
    成员平均 Gower 距离最小者（medoid_index，平局取下标最小），距离取预计算
    方阵子阵；tier = assign_tiers 三分位。返回按 cluster_no 排序的簇列表。
    """
    members_all = (dendro or {}).get("members") or []
    dist = (dendro or {}).get("distance_matrix")
    assignments = (recut or {}).get("assignments") or []
    if not members_all or dist is None or len(assignments) != len(members_all):
        return []
    ranking: List[Dict[str, Any]] = []
    for no in range(1, int(recut.get("n_clusters") or 0) + 1):
        idxs = [i for i, a in enumerate(assignments) if a == no]
        if not idxs:
            continue
        if len(idxs) == 1:
            med_idx = 0
        else:
            sub = [[dist[i][j] for j in idxs] for i in idxs]
            med_idx = medoid_index(sub)
        tiers = assign_tiers([dist[idxs[med_idx]][i] for i in idxs],
                             prototype_share, periphery_share)
        rows = []
        for j, i in enumerate(idxs):
            m = members_all[i]
            rows.append({
                "sense_id": m["sense_id"],
                "verb": m["verb"],
                "sense_no": m["sense_no"],
                "sense_label": m["sense_label"],
                # 双下标都要经 idxs 映射到全局：medoid 全局行 × 成员全局列
                "gower_to_medoid": float(dist[idxs[med_idx]][idxs[j]]),
                "tier": tiers[j],
                "is_medoid": j == med_idx,
            })
        rows.sort(key=lambda r: (r["gower_to_medoid"], r["sense_id"]))
        medoid = next(r for r in rows if r["is_medoid"])
        ranking.append({
            "cluster_no": no,
            "cluster_name": f"簇{no} · medoid {medoid['verb']}"
                            f"-S{medoid['sense_no']}",
            "size": len(rows),
            "medoid": {k_: medoid[k_] for k_ in
                       ("sense_id", "verb", "sense_no", "sense_label",
                        "gower_to_medoid", "tier")},
            "members": rows,
        })
    ranking.sort(key=lambda c: c["cluster_no"])
    return ranking


def build_hcd_graph(dendro: Dict[str, Any], recut: Dict[str, Any],
                    edge_limit: int = GRAPH_EDGES_LIMIT) -> Dict[str, Any]:
    """MDS 义位图谱数据（build_sense_graph_data 纯函数直转发）。"""
    return build_sense_graph_data(dendro, recut, edge_limit=edge_limit)


# ============================================
# 持久化：运行 / 簇 / 成员（含 G3 锁定与分立复核落库）
# ============================================

def save_hcd_cluster_run(dendro: Dict[str, Any], recut: Dict[str, Any],
                         ranking: List[Dict[str, Any]],
                         version: Optional[str] = None,
                         created_by: Optional[int] = None,
                         coder_id: Optional[int] = None) -> Optional[int]:
    """保存一次聚类运行为新版本（三表单事务；半途异常整体回滚）。

    tier / gower_to_medoid 为保存时快照（分立复核调整后以页面重算为准，
    快照供步骤 7 复现材料导出）。version 缺省按「交互-时间戳」去重生成
    （next_interactive_version 复用）。重复版本冲突返回 None（调用方提示）。
    """
    members_all = (dendro or {}).get("members") or []
    assignments = (recut or {}).get("assignments") or []
    if not members_all or len(assignments) != len(members_all):
        return None
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT version FROM hcd_cluster_runs WHERE language = 'en'")
            existing = [r["version"] for r in cursor.fetchall()]
            if version is None:
                version = next_interactive_version(existing)
            tier_by_sense = {r["sense_id"]: (r["tier"], r["gower_to_medoid"])
                             for cl in ranking for r in cl["members"]}
            cursor.execute(
                """INSERT INTO hcd_cluster_runs
                   (language, algorithm, params, cophenetic, n_senses,
                    coder_id, version, created_by)
                   VALUES ('en', %s, %s, %s, %s, %s, %s, %s)""",
                (ALGORITHM,
                 json.dumps({"k": recut.get("k"),
                             "method": dendro.get("method"),
                             "feature_source": dendro.get("feature_source", "legacy"),
                             "codebook_id": dendro.get("codebook_id"),
                             "codebook_version": dendro.get("codebook_version")},
                            ensure_ascii=False),
                 dendro.get("cophenetic"), len(members_all), coder_id,
                 version, created_by),
            )
            cursor.execute("SELECT LAST_INSERT_ID() AS id")
            run_id = int(cursor.fetchone()["id"])
            for no in range(1, int(recut.get("n_clusters") or 0) + 1):
                idxs = [i for i, a in enumerate(assignments) if a == no]
                if not idxs:
                    continue
                med = next((members_all[i] for i in idxs
                            if recut["clusters"][no - 1]["medoid"]
                            and members_all[i]["sense_id"]
                            == recut["clusters"][no - 1]["medoid"]["sense_id"]),
                           None)
                med_tag = (f" · medoid {med['verb']}-S{med['sense_no']}"
                           if med else "")
                cursor.execute(
                    """INSERT INTO hcd_clusters (run_id, cluster_no, name, size)
                       VALUES (%s, %s, %s, %s)""",
                    (run_id, no, f"簇{no}{med_tag}", len(idxs)),
                )
                cursor.execute("SELECT LAST_INSERT_ID() AS id")
                cluster_id = int(cursor.fetchone()["id"])
                for i in idxs:
                    sid = int(members_all[i]["sense_id"])
                    tier, gmd = tier_by_sense.get(sid, (None, None))
                    cursor.execute(
                        """INSERT INTO hcd_cluster_members
                           (cluster_id, sense_id, tier, gower_to_medoid)
                           VALUES (%s, %s, %s, %s)""",
                        (cluster_id, sid, tier, gmd),
                    )
        return run_id
    except Exception as e:
        logger.error(f"save_hcd_cluster_run failed: {e}")
        return None


def list_hcd_cluster_runs() -> List[Dict[str, Any]]:
    """运行列表（新在前；含簇数与锁定计数）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT r.id, r.language, r.algorithm, r.params, r.cophenetic,
                          r.n_senses, r.coder_id, r.version, r.created_by,
                          r.created_at,
                          (SELECT COUNT(*) FROM hcd_clusters c
                            WHERE c.run_id = r.id) AS n_clusters,
                          (SELECT COUNT(*) FROM hcd_clusters c
                            WHERE c.run_id = r.id AND c.locked = 1) AS n_locked
                   FROM hcd_cluster_runs r ORDER BY r.id DESC""")
            rows = list(cursor.fetchall())
        for r in rows:
            if isinstance(r.get("params"), str):
                try:
                    r["params"] = json.loads(r["params"])
                except (TypeError, ValueError):
                    pass
        return rows
    except Exception as e:
        logger.error(f"list_hcd_cluster_runs failed: {e}")
        return []


def latest_hcd_cluster_run() -> Optional[Dict[str, Any]]:
    """最新运行（None=尚无）。"""
    runs = list_hcd_cluster_runs()
    return runs[0] if runs else None


def get_hcd_cluster_run(run_id: int) -> Optional[Dict[str, Any]]:
    """单运行全量（run 行 + clusters + members 含 tier 快照）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT * FROM hcd_cluster_runs WHERE id = %s", (int(run_id),))
            run = cursor.fetchone()
            if not run:
                return None
            cursor.execute(
                """SELECT c.id AS cluster_id, c.cluster_no, c.name, c.size,
                          c.locked, c.locked_by, c.locked_at, c.note
                   FROM hcd_clusters c WHERE c.run_id = %s
                   ORDER BY c.cluster_no""",
                (int(run_id),),
            )
            clusters = list(cursor.fetchall())
            if clusters:
                ids = [int(c["cluster_id"]) for c in clusters]
                placeholders = ",".join(["%s"] * len(ids))
                cursor.execute(
                    f"""SELECT m.cluster_id, m.sense_id, m.tier,
                               m.gower_to_medoid,
                               s.verb, s.sense_index, s.sense_label
                        FROM hcd_cluster_members m
                        JOIN hcd_senses s ON m.sense_id = s.id
                        WHERE m.cluster_id IN ({placeholders})
                        ORDER BY s.verb, s.sense_index""",
                    ids,
                )
                members = list(cursor.fetchall())
                by_cluster: Dict[int, List[Dict[str, Any]]] = {}
                for m in members:
                    by_cluster.setdefault(int(m["cluster_id"]), []).append(m)
            else:
                by_cluster = {}
            for c in clusters:
                c["members"] = by_cluster.get(int(c["cluster_id"]), [])
            run["clusters"] = clusters
            return run
    except Exception as e:
        logger.error(f"get_hcd_cluster_run failed: {e}")
        return None


def set_hcd_cluster_locked(cluster_id: int, locked: bool,
                           locked_by: Optional[int] = None) -> bool:
    """G3 锁定/解锁（页面层先校验 batch_has_passed；数据层不做信度判断）。"""
    try:
        with get_db_cursor() as cursor:
            if locked:
                cursor.execute(
                    """UPDATE hcd_clusters
                       SET locked = 1, locked_by = %s, locked_at = NOW()
                       WHERE id = %s""",
                    (locked_by, int(cluster_id)),
                )
            else:
                cursor.execute(
                    """UPDATE hcd_clusters
                       SET locked = 0, locked_by = NULL, locked_at = NULL
                       WHERE id = %s""",
                    (int(cluster_id),),
                )
            return int(cursor.rowcount) > 0
    except Exception as e:
        logger.error(f"set_hcd_cluster_locked failed: {e}")
        return False


def count_locked_clusters(run_id: int) -> int:
    """运行内已锁定簇数（页面徽章）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS n FROM hcd_clusters "
                "WHERE run_id = %s AND locked = 1",
                (int(run_id),),
            )
            return int(cursor.fetchone()["n"] or 0)
    except Exception as e:
        logger.debug(f"count_locked_clusters failed: {e}")
        return 0


def state_fingerprint() -> str:
    """簇表全量状态指纹（⑦ bundle 缓存失效信号；batch75 H2/A4）。

    覆盖 merge（成员移簇）/split（新簇+成员迁移）/reassign/锁 toggle 全部
    成员级写路径：簇元信息 (id, cluster_no, size, locked) 逐行 + 成员
    (cluster_id, sense_id) 全序拼接的 sha256 前 16 位——reassign 不改簇数/
    总成员数但改逐行 size 与成员归属，行级拼接可感知。库不可用返回 "0"
    （缓存靠 ttl 兜底，fail-open 口径同 hcd_db.senses_state_fingerprint）。
    """
    try:
        import hashlib

        parts: List[str] = []
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT id, cluster_no, size, locked FROM hcd_clusters
                   ORDER BY id""")
            for r in cursor.fetchall():
                parts.append("|".join(str(int(r[k]))
                                      for k in ("id", "cluster_no", "size",
                                                "locked")))
            cursor.execute(
                """SELECT cluster_id, sense_id FROM hcd_cluster_members
                   ORDER BY cluster_id, sense_id""")
            parts.extend(f"{int(r['cluster_id'])}:{int(r['sense_id'])}"
                         for r in cursor.fetchall())
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]
    except Exception as e:
        logger.debug(f"state_fingerprint failed: {e}")
        return "0"


def _locked_ids_in_run(cursor, run_id: int) -> set:
    """运行内已锁定簇 id 集（G3 冻结守卫共用）。"""
    cursor.execute(
        "SELECT id FROM hcd_clusters WHERE run_id = %s AND locked = 1",
        (int(run_id),))
    return {int(r["id"]) for r in cursor.fetchall()}


def reassign_hcd_member(sense_id: int, run_id: int,
                        target_cluster_no: int) -> bool:
    """G3 merge：把成员移入同运行另一簇（幂等；成员已在目标簇则 False）。

    P1-2 守卫：源簇或目标簇任一为**已锁定** → False（G3 冻结语义不可穿透）。
    """
    try:
        with get_db_cursor(autocommit=False) as cursor:
            locked = _locked_ids_in_run(cursor, run_id)
            cursor.execute(
                """SELECT id, cluster_no FROM hcd_clusters WHERE run_id = %s
                   ORDER BY cluster_no""",
                (int(run_id),),
            )
            clusters = {int(r["cluster_no"]): int(r["id"])
                        for r in cursor.fetchall()}
            if int(target_cluster_no) not in clusters:
                return False
            target_id = clusters[int(target_cluster_no)]
            cursor.execute(
                """SELECT m.id, m.cluster_id FROM hcd_cluster_members m
                   JOIN hcd_clusters c ON m.cluster_id = c.id
                   WHERE m.sense_id = %s AND c.run_id = %s""",
                (int(sense_id), int(run_id)),
            )
            row = cursor.fetchone()
            if (not row or int(row["cluster_id"]) == target_id
                    or int(row["cluster_id"]) in locked
                    or target_id in locked):
                return False  # 锁定簇成员不可并出/并入（G3 冻结）
            cursor.execute("DELETE FROM hcd_cluster_members WHERE id = %s",
                           (int(row["id"]),))
            cursor.execute(
                """INSERT INTO hcd_cluster_members (cluster_id, sense_id)
                   VALUES (%s, %s)""",
                (target_id, int(sense_id)),
            )
        return True
    except Exception as e:
        logger.error(f"reassign_hcd_member failed: {e}")
        return False


def split_hcd_member(sense_id: int, run_id: int) -> Optional[int]:
    """G3 split：把成员拆出为单例簇（返回新簇号；失败 None）。

    P1-2 守卫：成员所在簇已锁定 → None（G3 冻结不可穿透）。
    """
    try:
        with get_db_cursor(autocommit=False) as cursor:
            locked = _locked_ids_in_run(cursor, run_id)
            # P1-4：成员查找＋锁定检查先于新簇 INSERT——守卫 return 时
            # autocommit=False 事务照常提交，INSERT 在前会留下零成员孤儿簇
            cursor.execute(
                """SELECT m.id, m.cluster_id FROM hcd_cluster_members m
                   JOIN hcd_clusters c ON m.cluster_id = c.id
                   WHERE m.sense_id = %s AND c.run_id = %s""",
                (int(sense_id), int(run_id)),
            )
            old = cursor.fetchone()
            if old and int(old["cluster_id"]) in locked:
                return None  # 锁定簇成员不可拆出
            cursor.execute(
                "SELECT MAX(cluster_no) AS mx FROM hcd_clusters WHERE run_id = %s",
                (int(run_id),),
            )
            next_no = int(cursor.fetchone()["mx"] or 0) + 1
            cursor.execute(
                """INSERT INTO hcd_clusters (run_id, cluster_no, name, size)
                   VALUES (%s, %s, %s, 1)""",
                (int(run_id), next_no,
                 f"簇{next_no}（split 单例）"),
            )
            cursor.execute("SELECT LAST_INSERT_ID() AS id")
            new_cluster_id = int(cursor.fetchone()["id"])
            if old:
                cursor.execute("DELETE FROM hcd_cluster_members WHERE id = %s",
                               (int(old["id"]),))
            cursor.execute(
                """INSERT INTO hcd_cluster_members (cluster_id, sense_id)
                   VALUES (%s, %s)""",
                (new_cluster_id, int(sense_id)),
            )
        return next_no
    except Exception as e:
        logger.error(f"split_hcd_member failed: {e}")
        return None


def delete_hcd_cluster_run(run_id: int) -> bool:
    """删除一次聚类运行（clusters/members 随 FK CASCADE；reviewer+ 页面闸前置）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute("DELETE FROM hcd_cluster_runs WHERE id = %s",
                           (int(run_id),))
            return int(cursor.rowcount) > 0
    except Exception as e:
        logger.error(f"delete_hcd_cluster_run failed: {e}")
        return False


def refresh_hcd_cluster_sizes(run_id: int) -> bool:
    """按成员表回填各簇 size（merge/split 后同步）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """UPDATE hcd_clusters c
                   SET size = (SELECT COUNT(*) FROM hcd_cluster_members m
                               WHERE m.cluster_id = c.id)
                   WHERE c.run_id = %s""",
                (int(run_id),),
            )
        return True
    except Exception as e:
        logger.error(f"refresh_hcd_cluster_sizes failed: {e}")
        return False


# ============================================
# 二阶细分（batch120）：大类下挂子簇方案，一阶运行零改动
# ============================================
# 方法论（层级嵌套范畴化）：
#   * 一阶运行/簇/成员**只读**——细分不回写父表，方案依附
#     (parent_run_id, parent_cluster_id) 另存三张 subcluster 表；
#   * 度量与联接与一阶**同口径**：同一标注者编码、同一 16 聚类码、同一
#     固定值域 Gower、同一 average（UPGMA）——子集方阵与全局方阵对应
#     子阵逐位一致，两层结果可比（常数特征稀释只影响距离绝对值，不改
#     树形/medoid/轮廓系数，诊断区并行报告活跃特征数）；
#   * k 上限沿用 RECUT_K_MAX（recut_clusters 硬闸），层级深度由表拓扑
#     硬限两层（subcluster_runs 无自引用）。

SUB_VERSION_PREFIX = "细分"   # 子运行版本前缀（「细分-时间戳」，探索性方案）
_A_CODES = tuple(c for c in hcd_db.HCD_CODES if c.startswith("A"))


def seed_codebook_groups(use_all: bool = False) -> Dict[str, Any]:
    """①-B 码本的确定性切分：按域内细码的联合取值精确分组（非距离聚类）。

    Gower/UPGMA 对名义变量有链式效应（一阶 k=5 仍可出现大簇）；码本联合
    分组是新码本的直接产物，论文中「最大组 8 条」即出自此口径。默认用
    D+G+R+M 四维（与 seed 试跑一致），use_all=True 再加 A/S 五维细码。
    """
    from src import hcd_seed_codebook as sc
    book = sc.get_active_codebook()
    if not book:
        return {"ok": False, "reason": "no_codebook", "groups": []}
    keys = SEED_CLUSTER_FEATURES if use_all else SEED_CLUSTER_FEATURES[:4]
    retained = {int(s["id"]): s for s in hcd_db.list_senses(status="保留")}
    buckets: Dict[Tuple[str, ...], List[int]] = {}
    for r in sc.list_codings(int(book["id"]), limit=5000):
        sid = int(r["sense_id"])
        if sid not in retained:
            continue
        code = tuple(str(r.get(k) or "").strip() or "∅" for k in keys)
        buckets.setdefault(code, []).append(sid)
    groups: List[Dict[str, Any]] = []
    for code, sids in buckets.items():
        members = [{
            "sense_id": sid, "verb": retained[sid]["verb"],
            "sense_no": retained[sid]["sense_index"],
            "sense_label": retained[sid]["sense_label"],
            "definition": retained[sid].get("definition") or "",
        } for sid in sorted(sids)]
        groups.append({
            "codes": dict(zip(keys, code)), "code_tuple": code,
            "label": " / ".join(code), "size": len(sids), "members": members,
        })
    groups.sort(key=lambda g: (-g["size"], g["label"]))
    return {
        "ok": bool(groups), "groups": groups, "keys": keys,
        "version": book["version"], "n_groups": len(groups),
        "n_senses": sum(g["size"] for g in groups),
        "max_size": max((g["size"] for g in groups), default=0),
    }


def load_parent_cluster_matrix(run_id: int, cluster_id: int) -> Dict[str, Any]:
    """已保存一阶运行的父簇成员 → 子聚类矩阵（同一标注者编码，零重编码）。

    取数路径：hcd_cluster_runs.coder_id → hcd_db.get_matrix_rows（与一阶
    load_hcd_matrix 同一取数函数，16 聚类码齐全性同闸）→ 只保留
    hcd_cluster_members 中该簇的 sense_id。A1-A3 不进 Gower，单独以
    a_features 附带（二阶细分后 A 组句法外部效度交叉表用）。

    Returns:
        形状同 load_hcd_matrix，另含 parent_run_id / parent_cluster_id /
        parent_cluster_no / parent_run_size / coder_id / a_features；
        ok=False 时 reason ∈ {"run_not_found", "cluster_not_found",
        "no_coder", "no_members", "incomplete"}（页面按原因提示）。
    """
    out: Dict[str, Any] = {"ok": False, "reason": "", "members": [],
                           "incomplete": 0, "total": 0, "a_features": {}}
    try:
        with get_db_cursor() as cursor:
            cursor.execute("SELECT * FROM hcd_cluster_runs WHERE id = %s",
                           (int(run_id),))
            run = cursor.fetchone()
            if not run:
                out["reason"] = "run_not_found"
                return out
            cursor.execute(
                "SELECT * FROM hcd_clusters WHERE id = %s AND run_id = %s",
                (int(cluster_id), int(run_id)))
            cluster = cursor.fetchone()
            if not cluster:
                out["reason"] = "cluster_not_found"
                return out
            cursor.execute(
                "SELECT sense_id FROM hcd_cluster_members WHERE cluster_id = %s",
                (int(cluster_id),))
            member_ids = [int(r["sense_id"]) for r in cursor.fetchall()]
    except Exception as e:
        logger.error(f"load_parent_cluster_matrix failed: {e}")
        out["reason"] = "db_error"
        return out
    coder_id = run.get("coder_id")
    if not coder_id:
        out["reason"] = "no_coder"
        return out
    if not member_ids:
        out["reason"] = "no_members"
        return out
    rows = {int(r["id"]): r for r in hcd_db.get_matrix_rows(int(coder_id))}
    value_types, ranges = _clustering_value_types()
    codes = hcd_db.HCD_CLUSTERING_CODES
    members: List[Dict[str, Any]] = []
    a_features: Dict[int, Dict[str, int]] = {}
    missing: List[int] = []
    for sid in member_ids:
        r = rows.get(sid)
        feats_all = (r or {}).get("features") or {}
        feats = {c: feats_all[c] for c in codes if c in feats_all}
        if r is None or len(feats) != len(codes):
            missing.append(sid)
            continue
        members.append({
            "sense_id": sid,
            "verb": r["verb"],
            "sense_no": r["sense_index"],
            "sense_label": r["sense_label"],
            "levin_class": r.get("levin_class"),
            "features": feats,
        })
        a_features[sid] = {c: int(feats_all.get(c, 0) or 0) for c in _A_CODES}
    members.sort(key=lambda m: (m["verb"], str(m["sense_no"]),
                                m["sense_label"]))
    feature_source = "legacy"
    params = run.get("params")
    if isinstance(params, str):
        try:
            params = json.loads(params)
        except (TypeError, ValueError):
            params = {}
    params = params or {}
    if params.get("feature_source") == "seed" and params.get("codebook_id"):
        # 一阶运行用 ①-B 细码建的树 → 二阶细分必须同一距离依据，两层可比。
        try:
            from src import hcd_seed_codebook as sc
            seed_rows = {int(r["sense_id"]): r for r in
                         sc.list_codings(int(params["codebook_id"]), limit=5000)}
        except Exception as e:  # noqa: BLE001
            logger.error(f"load_parent_cluster_matrix seed codings failed: {e}")
            seed_rows = {}
        seed_members: List[Dict[str, Any]] = []
        for m in members:
            sid = int(m["sense_id"])
            r = seed_rows.get(sid)
            if not r:
                continue
            feats: Dict[str, str] = {}
            for k in SEED_CLUSTER_FEATURES:
                v = str(r.get(k) or "").strip()
                if not v:
                    break
                feats[k] = v
            if len(feats) == len(SEED_CLUSTER_FEATURES):
                m2 = dict(m)
                m2["seed_features"] = feats
                seed_members.append(m2)
        members = seed_members
        value_types, ranges = _seed_value_types()
        missing = [sid for sid in member_ids
                   if sid not in {int(m["sense_id"]) for m in members}]
        feature_source = "seed"
    out.update({
        "members": members, "incomplete": len(missing),
        "total": len(member_ids), "value_types": value_types,
        "ranges": ranges, "a_features": a_features,
        "source": feature_source,
        "parent_run_id": int(run_id), "parent_cluster_id": int(cluster_id),
        "parent_cluster_no": int(cluster["cluster_no"]),
        "parent_run_size": int(run.get("n_senses") or 0),
        "coder_id": int(coder_id),
        "ok": bool(members) and not missing,
        "reason": "" if (members and not missing) else "incomplete",
    })
    return out


def parent_cluster_diagnostics(matrix: Dict[str, Any]) -> Dict[str, Any]:
    """父簇异质性诊断（细分触发判据，纯函数；<2 成员返回 {}）。

    维度（论文「为什么细分该簇」的证据链）：
      * 规模：n 与占一阶全运行比例 share（parent_run_size 为分母）；
      * 几何离散度：簇内两两 Gower 均值 mean_within 与直径 diameter
        （常数特征稀释口径下绝对值偏小，仅作同簇相对比较）；
      * 特征分解：16 聚类码逐列总体方差——方差 0 = 上位共性 constant_codes
        （全簇同值，不制造内部分化），方差>0 = 内部分化 active_codes
        （细分将由这些特征驱动）。
    """
    members = (matrix or {}).get("members") or []
    dist = (matrix or {}).get("distance_matrix")
    n = len(members)
    if n < 2:
        return {}
    if dist is None:
        # 诊断可在建树前调用（矩阵阶段）：按需现算 Gower 方阵（纯函数，无副作用）
        value_types = matrix["value_types"]
        ranges = matrix["ranges"]
        dist = gower_matrix([m["features"] for m in members], value_types,
                            ranges)
    arr = np.asarray(dist, dtype=float)
    iu = np.triu_indices(n, k=1)
    pair = arr[iu]
    codes = list(hcd_db.HCD_CLUSTERING_CODES)
    constant: List[str] = []
    active: List[str] = []
    for code in codes:
        vals = np.array([float(m["features"].get(code, 0) or 0)
                         for m in members])
        (constant if float(np.var(vals)) == 0.0 else active).append(code)
    total = int(matrix.get("parent_run_size") or 0)
    return {
        "n": n,
        "share": (n / total) if total else None,
        "mean_within": float(np.mean(pair)),
        "diameter": float(np.max(pair)),
        "constant_codes": constant,
        "active_codes": active,
        "n_active": len(active),
    }


def silhouette_scores(dist: Sequence[Sequence[float]],
                      assignments: Sequence[int]) -> List[float]:
    """逐点轮廓系数（预计算方阵 + 纯 numpy，零 sklearn；单成员簇记 0）。

    s(i) = (b - a) / max(a, b)：a = 到同簇其余成员平均距离，b = 到最近
    他簇的平均距离（sklearn 同口径）。二阶用法：只在父簇子方阵内计算——
    衡量「子簇间相对分离度」，不含对其他一阶大类的 b（一阶轮廓系数不能
    用于判定大类内部异质性，见 silhouette_scan 页面说明）。
    """
    n = len(assignments)
    if n < 2 or dist is None or len(dist) != n:
        return []
    arr = np.asarray(dist, dtype=float)
    labels = np.asarray([int(a) for a in assignments])
    uniq = sorted(set(labels.tolist()))
    scores: List[float] = []
    for i in range(n):
        same = labels == labels[i]
        same[i] = False
        n_same = int(same.sum())
        if n_same == 0 or len(uniq) < 2:
            scores.append(0.0)
            continue
        a = float(arr[i, same].mean())
        b = min(float(arr[i, labels == u].mean()) for u in uniq if u != labels[i])
        denom = max(a, b)
        scores.append(0.0 if denom == 0 else (b - a) / denom)
    return scores


def silhouette_scan(dendro: Dict[str, Any], k_min: int = 2,
                    k_max: Optional[int] = None) -> List[Dict[str, Any]]:
    """k_sub 扫描诊断表（辅助选 k，人机协同裁决；scipy 缺失/数据不足 → []）。

    每行（k 递增）：
      * mean_sil / min_sil   平均与最小轮廓系数（silhouette_scores，子方阵）；
      * min_size / max_share 最小子簇规模与最大子簇占比（UPGMA 链式效应
        预警：max_share 接近 1 说明只剥出孤岛、主体未拆开）；
      * cut_height           切成 k 簇的参考高度（cut_height_for）；
      * height_gap           与切成 k+1 簇高度的跃迁（长枝断裂越明显，
        该 k 越接近自然类数）；
      * avg_slots            各子簇可变槽位数均值（方差>0 的 16 聚类码计
        数均值——词典学收益曲线：k 增大槽位收敛，找「统计合理 + 模板
        最简」平衡点）。
    """
    if not HAS_SCIPY or not dendro or not dendro.get("linkage"):
        return []
    z = dendro["linkage"]
    n = len(z) + 1
    dist = dendro.get("distance_matrix")
    members = dendro.get("members") or []
    if dist is None or len(members) != n:
        return []
    hi = int(k_max) if k_max else RECUT_K_MAX
    k_max_eff = max(k_min, min(hi, n - 1))
    codes = list(hcd_db.HCD_CLUSTERING_CODES)
    rows: List[Dict[str, Any]] = []
    for k in range(int(k_min), k_max_eff + 1):
        recut = recut_clusters(dendro, k)
        if not recut or recut.get("n_clusters", 0) < 2:
            continue
        scores = silhouette_scores(dist, recut["assignments"])
        sizes = [int(c["size"]) for c in recut["clusters"]]
        slot_counts = []
        for cl in recut["clusters"]:
            idxs = [i for i, a in enumerate(recut["assignments"])
                    if a == cl["cluster_no"]]
            n_active = 0
            for code in codes:
                vals = [float(members[i]["features"].get(code, 0) or 0)
                        for i in idxs]
                if np.var(np.array(vals)) > 0:
                    n_active += 1
            slot_counts.append(n_active)
        cut = cut_height_for(z, k)
        row = z[n - k - 1] if n - k - 1 >= 0 else None
        gap = None
        if cut is not None and row is not None and k < n - 1:
            gap = float(cut) - float(row[2])
        rows.append({
            "k": k,
            "mean_sil": round(float(np.mean(scores)), 4) if scores else None,
            "min_sil": round(float(np.min(scores)), 4) if scores else None,
            "min_size": min(sizes) if sizes else 0,
            "max_share": round(max(sizes) / n, 3) if sizes else None,
            "cut_height": round(float(cut), 4) if cut is not None else None,
            "height_gap": round(gap, 4) if gap is not None else None,
            "avg_slots": round(float(np.mean(slot_counts)), 2),
        })
    return rows


def syntax_crosstab(matrix: Dict[str, Any], recut: Dict[str, Any],
                    parent_cluster_no: int) -> Dict[str, Any]:
    """子簇 × A1-A3 句法交叉分布（外部效度检验；A 组从不进聚类矩阵）。

    二阶细分的子簇由语义特征切出——若它们在**未参与聚类的** A1（终点 NP
    强制）/A2（路径须 PP 实现）/A3（主语 Figure 严格约束）上也呈现分化，
    即子簇结构的外部句法效度证据。scipy 可用时附 2×k 列联表卡方检验
    （期望频数过小时 χ² 近似失真，页面如实注明仅供参照）。

    Returns:
        {"rows": [子簇逐行 A 取值计数/占比], "tests": [逐 A 码卡方摘要]}。
    """
    members = (matrix or {}).get("members") or []
    a_features = (matrix or {}).get("a_features") or {}
    assignments = (recut or {}).get("assignments") or []
    if not members or len(assignments) != len(members):
        return {"rows": [], "tests": []}
    rows: List[Dict[str, Any]] = []
    tables: Dict[str, List[List[int]]] = {c: [] for c in _A_CODES}
    labels = sorted(set(int(a) for a in assignments))
    for no in labels:
        idxs = [i for i, a in enumerate(assignments) if int(a) == no]
        row: Dict[str, Any] = {
            "子簇": f"簇{parent_cluster_no}.{no}",
            "规模": len(idxs),
        }
        for code in _A_CODES:
            vals = [int((a_features.get(members[i]["sense_id"]) or {})
                        .get(code, 0) or 0) for i in idxs]
            n1 = sum(1 for v in vals if v == 1)
            row[f"{code}=1"] = n1
            row[f"{code}=1 占比"] = round(n1 / len(idxs), 3) if idxs else None
            tables[code].append([len(idxs) - n1, n1])
        rows.append(row)
    tests: List[Dict[str, Any]] = []
    try:
        from scipy.stats import chi2_contingency

        for code in _A_CODES:
            table = tables[code]
            if len(table) < 2:
                continue
            try:
                chi, p, dof, _exp = chi2_contingency(table)
            except ValueError:
                continue  # 全列恒同（零边际）等退化表：如实跳过
            tests.append({"特征码": code, "卡方": round(float(chi), 4),
                          "自由度": int(dof), "p 值": round(float(p), 4)})
    except ImportError:
        pass  # scipy 缺失：仅分布表，无检验（与谱系树同降级口径）
    return {"rows": rows, "tests": tests}


def save_hcd_subcluster_run(dendro: Dict[str, Any], recut: Dict[str, Any],
                            ranking: List[Dict[str, Any]],
                            parent_run_id: int, parent_cluster_id: int,
                            parent_cluster_no: int,
                            version: Optional[str] = None,
                            created_by: Optional[int] = None,
                            coder_id: Optional[int] = None,
                            set_active: bool = False) -> Optional[int]:
    """保存一次二阶细分为新方案（三表单事务；一阶三表零改动）。

    tier / gower_to_medoid 为保存时快照（口径同 save_hcd_cluster_run）；
    子簇名 = 「簇{parent_cluster_no}.{no} · medoid …」（层级编号展示口径）。
    set_active=True 时同父簇既有方案先全部下线（同 (parent_run_id,
    parent_cluster_id) 互斥取一）；版本冲突（UNIQUE 三元组）返回 None。
    """
    members_all = (dendro or {}).get("members") or []
    assignments = (recut or {}).get("assignments") or []
    if not members_all or len(assignments) != len(members_all):
        return None
    try:
        with get_db_cursor(autocommit=False) as cursor:
            if version is None:
                cursor.execute(
                    """SELECT version FROM hcd_subcluster_runs
                       WHERE parent_run_id = %s AND parent_cluster_id = %s""",
                    (int(parent_run_id), int(parent_cluster_id)))
                existing = [r["version"] for r in cursor.fetchall()]
                version = next_interactive_version(existing,
                                                   prefix=SUB_VERSION_PREFIX)
            if set_active:
                cursor.execute(
                    """UPDATE hcd_subcluster_runs SET is_active = 0
                       WHERE parent_run_id = %s AND parent_cluster_id = %s
                         AND is_active = 1""",
                    (int(parent_run_id), int(parent_cluster_id)))
            cursor.execute(
                """INSERT INTO hcd_subcluster_runs
                   (parent_run_id, parent_cluster_id, algorithm, params,
                    cophenetic, n_senses, coder_id, version, is_active,
                    created_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (int(parent_run_id), int(parent_cluster_id), ALGORITHM,
                 json.dumps({"k": recut.get("k"),
                             "method": dendro.get("method"),
                             "level": "sub",
                             "parent_cluster_no": int(parent_cluster_no)},
                            ensure_ascii=False),
                 dendro.get("cophenetic"), len(members_all), coder_id,
                 version, 1 if set_active else 0, created_by),
            )
            cursor.execute("SELECT LAST_INSERT_ID() AS id")
            run_id = int(cursor.fetchone()["id"])
            tier_by_sense = {r["sense_id"]: (r["tier"], r["gower_to_medoid"])
                             for cl in ranking for r in cl["members"]}
            for no in range(1, int(recut.get("n_clusters") or 0) + 1):
                idxs = [i for i, a in enumerate(assignments) if a == no]
                if not idxs:
                    continue
                med = next((members_all[i] for i in idxs
                            if recut["clusters"][no - 1]["medoid"]
                            and members_all[i]["sense_id"]
                            == recut["clusters"][no - 1]["medoid"]["sense_id"]),
                           None)
                med_tag = (f" · medoid {med['verb']}-S{med['sense_no']}"
                           if med else "")
                cursor.execute(
                    """INSERT INTO hcd_subclusters (run_id, cluster_no, name, size)
                       VALUES (%s, %s, %s, %s)""",
                    (run_id, no, f"簇{int(parent_cluster_no)}.{no}{med_tag}",
                     len(idxs)),
                )
                cursor.execute("SELECT LAST_INSERT_ID() AS id")
                cluster_id = int(cursor.fetchone()["id"])
                for i in idxs:
                    sid = int(members_all[i]["sense_id"])
                    tier, gmd = tier_by_sense.get(sid, (None, None))
                    cursor.execute(
                        """INSERT INTO hcd_subcluster_members
                           (cluster_id, sense_id, tier, gower_to_medoid)
                           VALUES (%s, %s, %s, %s)""",
                        (cluster_id, sid, tier, gmd),
                    )
        return run_id
    except Exception as e:
        logger.error(f"save_hcd_subcluster_run failed: {e}")
        return None


def list_hcd_subcluster_runs(parent_run_id: Optional[int] = None,
                             parent_cluster_id: Optional[int] = None,
                             ) -> List[Dict[str, Any]]:
    """细分方案列表（新在前；含子簇数/锁定数/生效标记/父簇号）。"""
    sql = """SELECT r.id, r.parent_run_id, r.parent_cluster_id, r.algorithm,
                    r.params, r.cophenetic, r.n_senses, r.coder_id, r.version,
                    r.is_active, r.created_by, r.created_at,
                    pc.cluster_no AS parent_cluster_no,
                    (SELECT COUNT(*) FROM hcd_subclusters c
                      WHERE c.run_id = r.id) AS n_clusters,
                    (SELECT COUNT(*) FROM hcd_subclusters c
                      WHERE c.run_id = r.id AND c.locked = 1) AS n_locked
             FROM hcd_subcluster_runs r
             JOIN hcd_clusters pc ON pc.id = r.parent_cluster_id"""
    conds: List[str] = []
    args: List[Any] = []
    if parent_run_id is not None:
        conds.append("r.parent_run_id = %s")
        args.append(int(parent_run_id))
    if parent_cluster_id is not None:
        conds.append("r.parent_cluster_id = %s")
        args.append(int(parent_cluster_id))
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY r.id DESC"
    try:
        with get_db_cursor() as cursor:
            cursor.execute(sql, args)
            rows = list(cursor.fetchall())
        for r in rows:
            if isinstance(r.get("params"), str):
                try:
                    r["params"] = json.loads(r["params"])
                except (TypeError, ValueError):
                    pass
        return rows
    except Exception as e:
        logger.error(f"list_hcd_subcluster_runs failed: {e}")
        return []


def get_hcd_subcluster_run(run_id: int) -> Optional[Dict[str, Any]]:
    """单细分方案全量（run 行 + 父簇号/父版本 + 子簇 + 成员 tier 快照）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT r.*, pc.cluster_no AS parent_cluster_no,
                          pr.version AS parent_version
                   FROM hcd_subcluster_runs r
                   JOIN hcd_clusters pc ON pc.id = r.parent_cluster_id
                   JOIN hcd_cluster_runs pr ON pr.id = r.parent_run_id
                   WHERE r.id = %s""",
                (int(run_id),))
            run = cursor.fetchone()
            if not run:
                return None
            cursor.execute(
                """SELECT c.id AS cluster_id, c.cluster_no, c.name, c.size,
                          c.locked, c.locked_by, c.locked_at, c.note
                   FROM hcd_subclusters c WHERE c.run_id = %s
                   ORDER BY c.cluster_no""",
                (int(run_id),))
            clusters = list(cursor.fetchall())
            if clusters:
                ids = [int(c["cluster_id"]) for c in clusters]
                placeholders = ",".join(["%s"] * len(ids))
                cursor.execute(
                    f"""SELECT m.cluster_id, m.sense_id, m.tier,
                               m.gower_to_medoid,
                               s.verb, s.sense_index, s.sense_label
                        FROM hcd_subcluster_members m
                        JOIN hcd_senses s ON m.sense_id = s.id
                        WHERE m.cluster_id IN ({placeholders})
                        ORDER BY s.verb, s.sense_index""",
                    ids)
                members = list(cursor.fetchall())
                by_cluster: Dict[int, List[Dict[str, Any]]] = {}
                for m in members:
                    by_cluster.setdefault(int(m["cluster_id"]), []).append(m)
            else:
                by_cluster = {}
            for c in clusters:
                c["members"] = by_cluster.get(int(c["cluster_id"]), [])
            run["clusters"] = clusters
            return run
    except Exception as e:
        logger.error(f"get_hcd_subcluster_run failed: {e}")
        return None


def set_hcd_subcluster_locked(cluster_id: int, locked: bool,
                              locked_by: Optional[int] = None) -> bool:
    """子簇 G3 锁定/解锁（页面层先校验 α 达标；数据层不做信度判断）。"""
    try:
        with get_db_cursor() as cursor:
            if locked:
                cursor.execute(
                    """UPDATE hcd_subclusters
                       SET locked = 1, locked_by = %s, locked_at = NOW()
                       WHERE id = %s""",
                    (locked_by, int(cluster_id)))
            else:
                cursor.execute(
                    """UPDATE hcd_subclusters
                       SET locked = 0, locked_by = NULL, locked_at = NULL
                       WHERE id = %s""",
                    (int(cluster_id),))
            return int(cursor.rowcount) > 0
    except Exception as e:
        logger.error(f"set_hcd_subcluster_locked failed: {e}")
        return False


def count_locked_subclusters(run_id: int) -> int:
    """细分方案内已锁定子簇数（页面徽章）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS n FROM hcd_subclusters "
                "WHERE run_id = %s AND locked = 1",
                (int(run_id),))
            return int(cursor.fetchone()["n"] or 0)
    except Exception as e:
        logger.debug(f"count_locked_subclusters failed: {e}")
        return 0


def set_active_hcd_subcluster_run(run_id: int, active: bool = True) -> bool:
    """切换父簇生效细分方案（同 (parent_run_id, parent_cluster_id) 互斥）。"""
    try:
        with get_db_cursor(autocommit=False) as cursor:
            cursor.execute(
                "SELECT parent_run_id, parent_cluster_id, is_active "
                "FROM hcd_subcluster_runs WHERE id = %s", (int(run_id),))
            row = cursor.fetchone()
            if not row:
                return False
            if active:
                cursor.execute(
                    """UPDATE hcd_subcluster_runs SET is_active = 0
                       WHERE parent_run_id = %s AND parent_cluster_id = %s
                         AND is_active = 1""",
                    (int(row["parent_run_id"]),
                     int(row["parent_cluster_id"])))
                cursor.execute(
                    "UPDATE hcd_subcluster_runs SET is_active = 1 "
                    "WHERE id = %s", (int(run_id),))
            else:
                cursor.execute(
                    "UPDATE hcd_subcluster_runs SET is_active = 0 "
                    "WHERE id = %s", (int(run_id),))
        return True
    except Exception as e:
        logger.error(f"set_active_hcd_subcluster_run failed: {e}")
        return False


def active_hcd_subcluster_run(parent_run_id: int,
                              parent_cluster_id: int) -> Optional[Dict[str, Any]]:
    """父簇当前生效细分方案（None=未启用细分；仅概要，不含成员）。"""
    runs = list_hcd_subcluster_runs(parent_run_id, parent_cluster_id)
    for r in runs:
        if r.get("is_active"):
            return r
    return None


def active_subrun_for_members(sense_ids: Sequence[int]) -> Optional[Dict[str, Any]]:
    """按成员集合精确匹配生效细分方案（典型性 tab 叶子消费；None=无）。

    成员集与某生效方案父簇**完全一致**（排序后逐位相等）才算命中——
    一阶 merge/split 调整后成员集变动即视为失配（如实不猜，提示重新保存
    细分方案）。
    """
    want = sorted({int(s) for s in sense_ids})
    if not want:
        return None
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT r.id, r.parent_run_id, r.parent_cluster_id,
                          r.version, r.n_senses,
                          pc.cluster_no AS parent_cluster_no
                   FROM hcd_subcluster_runs r
                   JOIN hcd_clusters pc ON pc.id = r.parent_cluster_id
                   WHERE r.is_active = 1 ORDER BY r.id DESC""")
            for run in cursor.fetchall():
                cursor.execute(
                    "SELECT sense_id FROM hcd_cluster_members "
                    "WHERE cluster_id = %s",
                    (int(run["parent_cluster_id"]),))
                have = sorted(int(x["sense_id"]) for x in cursor.fetchall())
                if have == want:
                    cursor.execute(
                        """SELECT id, cluster_no, name, size, locked
                           FROM hcd_subclusters WHERE run_id = %s
                           ORDER BY cluster_no""",
                        (int(run["id"]),))
                    return {
                        "sub_run_id": int(run["id"]),
                        "parent_run_id": int(run["parent_run_id"]),
                        "parent_cluster_id": int(run["parent_cluster_id"]),
                        "parent_cluster_no": int(run["parent_cluster_no"]),
                        "version": run["version"],
                        "subclusters": [
                            {"cluster_id": int(c["id"]),
                             "cluster_no": int(c["cluster_no"]),
                             "name": c["name"], "size": int(c["size"]),
                             "locked": bool(c["locked"])}
                            for c in cursor.fetchall()],
                    }
    except Exception as e:
        logger.error(f"active_subrun_for_members failed: {e}")
    return None


def subcluster_leaf_views(sub: Dict[str, Any]) -> List[Dict[str, Any]]:
    """已保存子运行 → compute_hcd_typicality 形状的子簇视图（七步工作流直接消费）。

    成员按到 medoid 距离升序（平局按 sense_id——与 medoid_index 平局取
    最小下标同口径）；is_medoid 取该稳定序**首位**（medoid 到自身距离
    恒 0，保存口径下按 0 距离判定在向量全同的平局场景会标出多行）。
    tier 取保存时快照（G3 语义：锁定后以定稿清单为准，页面重算仅供参照）。
    """
    views: List[Dict[str, Any]] = []
    for c in sorted(sub.get("clusters") or [], key=lambda c: int(c["cluster_no"])):
        members = sorted(
            c.get("members") or [],
            key=lambda m: (float(m.get("gower_to_medoid") or 0.0),
                           int(m["sense_id"])))
        rows: List[Dict[str, Any]] = []
        for pos, m in enumerate(members):
            gmd = float(m.get("gower_to_medoid") or 0.0)
            rows.append({
                "sense_id": int(m["sense_id"]),
                "verb": m["verb"],
                "sense_no": m["sense_index"],
                "sense_label": m["sense_label"],
                "gower_to_medoid": gmd,
                "tier": m.get("tier"),
                "is_medoid": pos == 0,
            })
        if not rows:
            continue
        med = rows[0]
        views.append({
            "cluster_id": int(c["cluster_id"]),
            "cluster_no": int(c["cluster_no"]),
            "cluster_name": c["name"],
            "size": len(rows),
            "medoid": {k: med[k] for k in
                       ("sense_id", "verb", "sense_no", "sense_label",
                        "gower_to_medoid", "tier")},
            "members": rows,
        })
    return views


def delete_hcd_subcluster_run(run_id: int) -> bool:
    """删除细分方案（子簇/成员随 FK CASCADE；父表零影响）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute("DELETE FROM hcd_subcluster_runs WHERE id = %s",
                           (int(run_id),))
            return int(cursor.rowcount) > 0
    except Exception as e:
        logger.error(f"delete_hcd_subcluster_run failed: {e}")
        return False
