"""hcd_cluster 二阶细分测试（src/hcd_cluster.py batch120）—— 沙箱库全链。

链路：两级结构化编码种子（3 大簇 × 每簇 2 子对）→ 一阶 save_hcd_cluster_run
→ load_parent_cluster_matrix（子矩阵重建闸）→ parent_cluster_diagnostics /
silhouette_scores / silhouette_scan（纯函数契约）→ build_hcd_dendrogram（复用）
→ save_hcd_subcluster_run 三表落库 → list/get/active/lock/delete（持久化）
→ syntax_crosstab（A1-A3 外部效度）→ subcluster_leaf_views（七步工作流形状）。
scipy 缺失时计算类用例 skip。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.mysql_db as db  # noqa: E402
from src import hcd_cluster, hcd_db  # noqa: E402

TEST_DB = "web_word_hcd_sub_test"

try:
    import scipy  # noqa: F401
    HAS_SCIPY = True
except ImportError:
    HAS_SCIPY = False


def _sense(verb: str, idx: str, label: str,
           levin: str = "51.3.2 跑跳类") -> dict:
    return {"verb": verb, "sense_index": idx, "sense_label": label,
            "levin_class": levin, "definition": f"{verb} def",
            "example": f"{verb} ex.", "status": "保留", "reject_reason": None}


def _coding_payload(i: int) -> dict:
    """两级结构化编码：group = i%3（一阶分化，P1/P2/P3），sub = (i//3)%2
    （二阶分化，P5）。组内同 sub 成员向量全同（距离 0），组间 ≥2 码不一致
    ——UPGMA 先组内合并成对、再组成大簇，一阶 k=3 恰得 3 大簇、其二阶
    k_sub=2 恰得 2 子簇。A1 = i%2 与 sub 完全相关（外部效度检验可预期）。"""
    group = i % 3
    sub = (i // 3) % 2
    feats = {}
    for code in hcd_db.HCD_CLUSTERING_CODES:
        if code == "P1":
            feats[code] = 1 if group == 0 else 0
        elif code == "P2":
            feats[code] = 1 if group == 1 else 0
        elif code == "P3":
            feats[code] = 1 if group == 2 else 0
        elif code == "P5":
            feats[code] = sub
        else:
            feats[code] = 0
    for code in hcd_db.HCD_CODES:
        if code not in feats:
            feats[code] = 1 if (code == "A1" and i % 2) else 0
    return {"features": feats, "note": None}


def _seed_coding(hcd_sandbox, coder_id: int = 7, n: int = 12) -> list:
    """种 n 个义位 × 两级结构编码（_coding_payload 控制簇结构）。"""
    senses = [_sense(f"v{i}", "1", f"义{i}") for i in range(n)]
    hcd_db.upsert_senses(senses)
    rows = hcd_db.list_senses(status="保留")
    for i, r in enumerate(rows):
        assert hcd_db.save_coding(int(r["id"]), coder_id, _coding_payload(i))
    return rows


@pytest.fixture
def sub_sandbox(monkeypatch):
    """复用 test_hcd_cluster 同款沙箱（独立库名，互不残留）。"""
    import pymysql

    conn = None
    try:
        conn = pymysql.connect(
            host=db.MYSQL_HOST, port=db.MYSQL_PORT,
            user=db.MYSQL_USER, password=db.MYSQL_PASSWORD,
            charset=db.MYSQL_CHARSET,
            cursorclass=pymysql.cursors.DictCursor, connect_timeout=3,
        )
        cur = conn.cursor()
        cur.execute(f"DROP DATABASE IF EXISTS {TEST_DB}")
        cur.execute(f"CREATE DATABASE {TEST_DB} CHARACTER SET utf8mb4 "
                    f"COLLATE utf8mb4_unicode_ci")
    except pymysql.err.OperationalError as e:
        pytest.skip(f"MySQL 不可用或账号无建库权限，跳过 hcd_subcluster 测试: {e}")
    finally:
        if conn is not None:
            conn.close()

    monkeypatch.setattr(db, "MYSQL_DATABASE", TEST_DB)
    monkeypatch.setattr(hcd_db, "_TABLES_ENSURED", False)
    yield
    conn = pymysql.connect(
        host=db.MYSQL_HOST, port=db.MYSQL_PORT,
        user=db.MYSQL_USER, password=db.MYSQL_PASSWORD,
        charset=db.MYSQL_CHARSET,
        cursorclass=pymysql.cursors.DictCursor, connect_timeout=3,
        autocommit=True,
    )
    conn.cursor().execute(f"DROP DATABASE IF EXISTS {TEST_DB}")
    conn.close()


def _prepare_parent_run(sub_sandbox, n=12):
    """种两级编码 + 一阶运行（k=3）→（rows, run_id, 最大簇 cluster 行）。"""
    hcd_db.ensure_hcd_tables()
    _seed_coding(sub_sandbox, n=n)
    matrix = hcd_cluster.load_hcd_matrix(7)
    assert matrix["ok"] is True
    dendro = hcd_cluster.build_hcd_dendrogram(matrix, k=3)
    assert dendro and dendro.get("linkage")
    recut = hcd_cluster.recut_clusters(dendro, 3)
    assert recut and recut.get("n_clusters") >= 2
    ranking = hcd_cluster.compute_hcd_typicality(dendro, recut)
    run_id = hcd_cluster.save_hcd_cluster_run(dendro, recut, ranking,
                                              coder_id=7, created_by=1)
    assert run_id
    run = hcd_cluster.get_hcd_cluster_run(run_id)
    # 取一个规模 ≥4 的簇做二阶细分对象（种子里每大簇恰 4 个义位）
    cluster = next(c for c in run["clusters"] if c["size"] >= 4)
    return matrix, run_id, cluster


@pytest.mark.skipif(not HAS_SCIPY, reason="scipy 未安装")
class TestSubRunPersistence:
    """二阶细分全链：矩阵重建 → 计算复用 → 三表落库 → 生效/锁定/删除。"""

    def test_full_chain(self, sub_sandbox):
        matrix, run_id, cluster = _prepare_parent_run(sub_sandbox)
        cluster_id = int(cluster["cluster_id"])
        pno = int(cluster["cluster_no"])
        parent_member_ids = sorted(int(m["sense_id"])
                                   for m in cluster["members"])

        # ① 子矩阵重建：成员一致、A1-A3 附带、父簇元信息齐全
        subm = hcd_cluster.load_parent_cluster_matrix(run_id, cluster_id)
        assert subm["ok"] is True
        assert sorted(int(m["sense_id"]) for m in subm["members"]) \
            == parent_member_ids
        assert subm["parent_cluster_no"] == pno
        assert subm["parent_run_size"] == matrix["total"]
        assert subm["coder_id"] == 7
        sid0 = subm["members"][0]["sense_id"]
        assert set(subm["a_features"][sid0]) == {"A1", "A2", "A3"}
        # 度量同口径：子集方阵与一阶全局方阵对应子阵逐位一致
        g_full = matrix and hcd_cluster.gower_matrix(
            [m["features"] for m in matrix["members"]],
            matrix["value_types"], matrix["ranges"])
        idx = {int(m["sense_id"]): i for i, m in enumerate(matrix["members"])}
        # 子矩阵成员序（按 verb）→ 全局方阵行号，两矩阵同 sense 同对齐
        pos = [idx[int(m["sense_id"])] for m in subm["members"]]
        g_sub = hcd_cluster.gower_matrix(
            [m["features"] for m in subm["members"]],
            subm["value_types"], subm["ranges"])
        for a in range(len(pos)):
            for b in range(len(pos)):
                assert g_sub[a][b] == pytest.approx(
                    g_full[pos[a]][pos[b]], abs=1e-12)

        # ② 诊断：组内 P1-P4 全常量、P5 是唯一分化特征
        diag = hcd_cluster.parent_cluster_diagnostics(subm)
        assert diag["n"] == 4
        assert diag["active_codes"] == ["P5"]
        assert "P1" in diag["constant_codes"]
        assert diag["mean_within"] > 0

        # ③ 二阶聚类复用（build_hcd_dendrogram 同一函数）+ k 扫描
        sub_dendro = hcd_cluster.build_hcd_dendrogram(subm, k=2)
        assert sub_dendro and sub_dendro.get("linkage")
        assert sub_dendro["n_senses"] == 4
        recut = hcd_cluster.recut_clusters(sub_dendro, 2)
        assert recut and recut["n_clusters"] == 2
        ranking = hcd_cluster.compute_hcd_typicality(sub_dendro, recut)
        assert len(ranking) == 2
        scan = hcd_cluster.silhouette_scan(sub_dendro)
        assert scan and scan[0]["k"] == 2
        assert -1.0 <= scan[0]["mean_sil"] <= 1.0
        assert scan[0]["min_size"] == 2

        # ④ 三表落库 + 读取回环 + 生效互斥
        sub_id = hcd_cluster.save_hcd_subcluster_run(
            sub_dendro, recut, ranking, parent_run_id=run_id,
            parent_cluster_id=cluster_id, parent_cluster_no=pno,
            created_by=1, coder_id=7, set_active=True)
        assert sub_id
        sub_runs = hcd_cluster.list_hcd_subcluster_runs(run_id, cluster_id)
        assert len(sub_runs) == 1
        assert sub_runs[0]["is_active"] == 1
        assert sub_runs[0]["params"]["level"] == "sub"
        assert sub_runs[0]["params"]["parent_cluster_no"] == pno
        assert sub_runs[0]["n_clusters"] == 2
        sub = hcd_cluster.get_hcd_subcluster_run(sub_id)
        assert sub["parent_cluster_no"] == pno
        assert len(sub["clusters"]) == 2
        for c in sub["clusters"]:
            assert c["name"].startswith(f"簇{pno}.")
            assert c["size"] == 2
            assert len(c["members"]) == 2
            assert all(m["tier"] for m in c["members"])
            medoids = [m for m in c["members"]
                       if float(m["gower_to_medoid"] or 0) == 0.0]
            # 种子里每子簇两成员向量全同（距离 0）→ 快照可能两行都为 0，
            # 但至少 medoid 自身行必为 0
            assert len(medoids) >= 1

        # ⑤ 版本冲突（UNIQUE 父簇三元组）不覆盖既有行
        dup = hcd_cluster.save_hcd_subcluster_run(
            sub_dendro, recut, ranking, parent_run_id=run_id,
            parent_cluster_id=cluster_id, parent_cluster_no=pno,
            version=sub["version"], coder_id=7)
        assert dup is None

        # ⑥ 生效互斥：新方案设生效 → 旧方案自动下线；再切回
        sub_id2 = hcd_cluster.save_hcd_subcluster_run(
            sub_dendro, recut, ranking, parent_run_id=run_id,
            parent_cluster_id=cluster_id, parent_cluster_no=pno,
            created_by=1, coder_id=7, set_active=True)
        assert sub_id2 and sub_id2 != sub_id
        act = hcd_cluster.active_hcd_subcluster_run(run_id, cluster_id)
        assert act["id"] == sub_id2
        assert hcd_cluster.set_active_hcd_subcluster_run(sub_id, True)
        assert hcd_cluster.active_hcd_subcluster_run(
            run_id, cluster_id)["id"] == sub_id

        # ⑦ 成员集合精确匹配（典型性 tab 叶子消费入口）
        hit = hcd_cluster.active_subrun_for_members(parent_member_ids)
        assert hit and hit["sub_run_id"] == sub_id
        assert hit["parent_cluster_no"] == pno
        assert len(hit["subclusters"]) == 2
        assert hcd_cluster.active_subrun_for_members(
            parent_member_ids[:-1]) is None

        # ⑧ 子簇 G3 锁定（粒度下沉）
        target_id = int(sub["clusters"][0]["cluster_id"])
        assert hcd_cluster.set_hcd_subcluster_locked(target_id, True,
                                                     locked_by=1)
        assert hcd_cluster.count_locked_subclusters(sub_id) == 1
        assert hcd_cluster.set_hcd_subcluster_locked(target_id, False)
        assert hcd_cluster.count_locked_subclusters(sub_id) == 0

        # ⑨ 叶子视图（七步工作流形状）
        views = hcd_cluster.subcluster_leaf_views(
            hcd_cluster.get_hcd_subcluster_run(sub_id))
        assert len(views) == 2
        for v in views:
            assert v["cluster_name"].startswith(f"簇{pno}.")
            assert v["size"] == 2 == len(v["members"])
            assert v["medoid"]["verb"].startswith("v")
            flagged = [m for m in v["members"] if m["is_medoid"]]
            assert len(flagged) == 1
            assert flagged[0]["sense_id"] == v["medoid"]["sense_id"]
        # tier 快照保留在叶子成员上
        assert all(m["tier"] in ("prototype", "typical", "periphery")
                   for v in views for m in v["members"])

        # ⑩ A1-A3 外部效度交叉表：种子里 A1 与子簇完全相关
        ct = hcd_cluster.syntax_crosstab(subm, recut, pno)
        assert len(ct["rows"]) == 2
        shares = sorted(r["A1=1 占比"] for r in ct["rows"])
        assert shares == [0.0, 1.0]
        if ct["tests"]:
            # A2/A3 全零边际（退化列联表）被如实跳过，仅 A1 有变异可检
            assert {t["特征码"] for t in ct["tests"]} == {"A1"}

        # ⑪ 删除级联（父表零影响）
        assert hcd_cluster.delete_hcd_subcluster_run(sub_id2)
        assert hcd_cluster.delete_hcd_subcluster_run(sub_id)
        assert hcd_cluster.list_hcd_subcluster_runs(run_id, cluster_id) == []
        assert hcd_cluster.get_hcd_cluster_run(run_id)["id"] == run_id

    def test_matrix_rebuild_gates(self, sub_sandbox):
        """缺码 / 不存在 id 的闸：reason 如实、不猜。"""
        matrix, run_id, cluster = _prepare_parent_run(sub_sandbox)
        assert hcd_cluster.load_parent_cluster_matrix(99999, 1)["reason"] \
            == "run_not_found"
        assert hcd_cluster.load_parent_cluster_matrix(
            run_id, 99999)["reason"] == "cluster_not_found"
        # 删一条聚类码编码 → 该成员缺码 → ok=False + incomplete 计数
        sid = int(cluster["members"][0]["sense_id"])
        with db.get_db_cursor() as cur:
            cur.execute("DELETE FROM hcd_feature_codings "
                        "WHERE sense_id=%s AND feature_code='P1'", (sid,))
        subm = hcd_cluster.load_parent_cluster_matrix(
            run_id, int(cluster["cluster_id"]))
        assert subm["ok"] is False
        assert subm["reason"] == "incomplete"
        assert subm["incomplete"] == 1


class TestPureFunctions:
    """纯函数契约（不依赖库）：silhouette_scores / scan / leaf_views 退化形。"""

    def test_silhouette_toy_well_separated(self):
        dist = [[0.0, 0.1, 0.9, 1.0],
                [0.1, 0.0, 1.0, 0.9],
                [0.9, 1.0, 0.0, 0.1],
                [1.0, 0.9, 0.1, 0.0]]
        scores = hcd_cluster.silhouette_scores(dist, [1, 1, 2, 2])
        assert len(scores) == 4
        assert all(s > 0.85 for s in scores)

    def test_silhouette_edge_cases(self):
        assert hcd_cluster.silhouette_scores([[0.0]], [1]) == []
        assert hcd_cluster.silhouette_scores([[0.0, 0.5], [0.5, 0.0]],
                                             [1, 1]) == [0.0, 0.0]
        # 形状不齐不猜
        assert hcd_cluster.silhouette_scores(
            [[0.0, 0.5], [0.5, 0.0]], [1]) == []

    def test_scan_requires_scipy_and_shape(self):
        # scipy 缺失 → 空表（降级口径）；有 scipy 且缺 linkage/方阵 → 也空
        assert hcd_cluster.silhouette_scan({}) == []
        assert hcd_cluster.silhouette_scan({"linkage": [[0, 1, 0.1, 2]]}) == []

    def test_crosstab_guards(self):
        assert hcd_cluster.syntax_crosstab({}, {}, 1) == {"rows": [], "tests": []}
        assert hcd_cluster.syntax_crosstab({"members": [1, 2, 3]},
                                           {"assignments": [1, 2]}, 1
                                           ) == {"rows": [], "tests": []}

    def test_leaf_views_empty(self):
        assert hcd_cluster.subcluster_leaf_views({}) == []
        assert hcd_cluster.subcluster_leaf_views({"clusters": [
            {"cluster_id": 1, "cluster_no": 1, "name": "簇1.1", "size": 0,
             "members": []}]}) == []
