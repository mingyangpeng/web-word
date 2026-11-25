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
"""

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from src import hcd_db
from src.cluster_analysis import (
    RECUT_K_DEFAULT,          # 需求 k=5 探索性切分默认值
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
    "load_hcd_matrix", "build_hcd_dendrogram", "compute_hcd_typicality",
    "build_hcd_graph", "save_hcd_cluster_run", "list_hcd_cluster_runs",
    "latest_hcd_cluster_run", "get_hcd_cluster_run", "set_hcd_cluster_locked",
    "count_locked_clusters", "reassign_hcd_member", "split_hcd_member",
    "refresh_hcd_cluster_sizes", "delete_hcd_cluster_run",
    "recut_clusters", "gower_matrix",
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
    dist = gower_matrix([m["features"] for m in members], value_types, ranges)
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
                             "method": dendro.get("method")}, ensure_ascii=False),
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
