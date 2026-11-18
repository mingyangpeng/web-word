"""hcd_cluster 步骤 4 语义分析测试（src/hcd_cluster.py）—— 沙箱库全链。

链路：save_coding 种编码 → load_hcd_matrix 完整率闸 → build_hcd_dendrogram
（Gower+UPGMA 形状契约）→ recut → typicality → save_hcd_cluster_run 三表落库
→ list/get → reassign（merge）/ split / 锁定。scipy 缺失时计算类用例 skip。
"""

import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.mysql_db as db  # noqa: E402
from src import hcd_cluster, hcd_db  # noqa: E402

TEST_DB = "web_word_hcd_test"


def _prepare_matrix(cluster_sandbox, n=8):
    """种编码 + 建矩阵 + 聚类三件套（TestClusterCompute/Bundle 共用）。"""
    hcd_db.ensure_hcd_tables()
    _seed_coding(cluster_sandbox, n=n)
    matrix = hcd_cluster.load_hcd_matrix(7)
    assert matrix["ok"] is True
    dendro = hcd_cluster.build_hcd_dendrogram(matrix, k=3)
    assert dendro and dendro.get("linkage")
    recut = hcd_cluster.recut_clusters(dendro, 3)
    assert recut and recut.get("n_clusters") == 2
    ranking = hcd_cluster.compute_hcd_typicality(dendro, recut)
    return matrix, dendro, recut, ranking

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


def _coding_payload(variant: int = 0) -> dict:
    """确定性编码 payload（variant 控制簇间差异，簇内相同 → 聚类可预期）。"""
    feats = {}
    for i, code in enumerate(hcd_db.HCD_CLUSTERING_CODES):
        feats[code] = (variant + i) % 3 if code in ("P4", "P5", "M2", "C1") \
            else (variant % 2)
    for code in hcd_db.HCD_CODES:
        if code not in feats:
            feats[code] = 0
    return {"features": feats, "note": None}


def _seed_coding(hcd_sandbox, coder_id: int = 7, n: int = 8) -> list:
    """种 n 个义位 × 2 种编码变体（前半 variant=0，后半 variant=1）。"""
    senses = [_sense(f"v{i}", "1", f"义{i}") for i in range(n)]
    hcd_db.upsert_senses(senses)
    rows = hcd_db.list_senses(status="保留")
    for i, r in enumerate(rows):
        assert hcd_db.save_coding(int(r["id"]), coder_id,
                                  _coding_payload(0 if i < n // 2 else 1))
    return rows


@pytest.fixture
def cluster_sandbox(monkeypatch):
    """复用 web_word_hcd_test 沙箱（与 test_hcd_db 同库不同测试文件——
    各自 DROP/CREATE 互不残留）；ensure 哨兵按沙箱重置。"""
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
        pytest.skip(f"MySQL 不可用或账号无建库权限，跳过 hcd_cluster 测试: {e}")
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


class TestLoadMatrix:
    """完整率闸：缺码义位被剔除出矩阵且 ok=False。"""

    def test_empty_pool(self, cluster_sandbox):
        hcd_db.ensure_hcd_tables()
        matrix = hcd_cluster.load_hcd_matrix(7)
        assert matrix["ok"] is False
        assert matrix["members"] == []

    def test_partial_coding_gated(self, cluster_sandbox):
        hcd_db.ensure_hcd_tables()
        _seed_coding(cluster_sandbox, n=8)
        # 删掉一个义位的一项聚类特征编码 → 不完整
        rows = hcd_db.list_senses(status="保留")
        sid = int(rows[0]["id"])
        with db.get_db_cursor() as cur:
            cur.execute("DELETE FROM hcd_feature_codings "
                        "WHERE sense_id=%s AND feature_code='P1'", (sid,))
        matrix = hcd_cluster.load_hcd_matrix(7)
        assert matrix["ok"] is False
        assert matrix["incomplete"] == 1
        assert matrix["total"] == 8
        assert len(matrix["members"]) == 7  # 缺码义位不进矩阵

    def test_value_types_fifteen_codes(self, cluster_sandbox):
        hcd_db.ensure_hcd_tables()
        _seed_coding(cluster_sandbox, n=4)
        matrix = hcd_cluster.load_hcd_matrix(7)
        assert matrix["ok"] is True
        assert len(matrix["value_types"]) == 15
        assert set(matrix["ranges"]) == {"P4", "P5", "M2", "C1"}
        assert matrix["ranges"]["P4"] == (0.0, 2.0)


@pytest.mark.skipif(not HAS_SCIPY, reason="scipy 缺失，跳过聚类计算用例")
class TestClusterCompute:
    """dendro/recut/ranking 形状契约 + 全链落库/复核/锁定。"""

    def _prepare(self, cluster_sandbox, n=8):
        return _prepare_matrix(cluster_sandbox, n=n)

    def test_dendro_contract(self, cluster_sandbox):
        matrix, dendro, recut, ranking = self._prepare(cluster_sandbox)
        # 键契约对齐 build_dendrogram_data（渲染/图谱消费方按此取键）
        for key in ("labels", "linkage", "distance_matrix", "n_senses",
                    "method", "metric", "k", "cut_height", "members",
                    "cophenetic"):
            assert key in dendro, key
        # P1-1 回归锚：cophenetic 必须算出（旧实现恒 None——解包/口径双 bug）
        if HAS_SCIPY:
            assert dendro["cophenetic"] is not None, \
                "cophenetic 恒 None——squareform/cophenet 口径回归"
            assert -1.0 <= dendro["cophenetic"] <= 1.0
        assert dendro["method"] == "average" and dendro["metric"] == "gower"
        assert dendro["n_senses"] == 8
        assert len(dendro["linkage"]) == 7
        assert len(dendro["labels"]) == 8
        # 相异度方阵对称、对角 0、取值 [0,1]
        dist = dendro["distance_matrix"]
        for i in range(8):
            assert dist[i][i] == 0
            for j in range(8):
                assert math.isclose(dist[i][j], dist[j][i], abs_tol=1e-9)
                assert 0 <= dist[i][j] <= 1
        # Gower 全 0 防线：两变体编码必须产生非零距离
        assert max(max(row) for row in dist) > 0

    def test_ranking_shape_and_tiers(self, cluster_sandbox):
        _, _, recut, ranking = self._prepare(cluster_sandbox)
        assert len(ranking) == 2
        total = 0
        for cl in ranking:
            assert cl["size"] == len(cl["members"])
            assert cl["size"] >= 1
            assert sum(1 for m in cl["members"] if m["is_medoid"]) == 1
            med = cl["medoid"]
            assert med["gower_to_medoid"] == 0.0  # medoid 到自身距离 0
            assert med["tier"] == "prototype"
            tiers = {m["tier"] for m in cl["members"]}
            assert tiers <= {"prototype", "typical", "periphery"}
            assert "prototype" in tiers
            dists = [m["gower_to_medoid"] for m in cl["members"]]
            assert dists == sorted(dists)  # 升序（medoid 在前）
            total += cl["size"]
        assert total == 8

    def test_save_and_get_run(self, cluster_sandbox):
        matrix, dendro, recut, ranking = self._prepare(cluster_sandbox)
        run_id = hcd_cluster.save_hcd_cluster_run(
            dendro, recut, ranking, created_by=1, coder_id=7)
        assert run_id is not None
        runs = hcd_cluster.list_hcd_cluster_runs()
        assert len(runs) == 1 and runs[0]["n_clusters"] == 2
        run = hcd_cluster.get_hcd_cluster_run(run_id)
        assert run["n_senses"] == 8
        assert sum(c["size"] for c in run["clusters"]) == 8
        members_with_tier = sum(
            1 for c in run["clusters"]
            for m in c["members"] if m["tier"] in
            ("prototype", "typical", "periphery"))
        assert members_with_tier == 8  # tier 快照全量落库
        # 幂等版本去重：同参再存产生「交互-时间戳」新版本（追加式共存）
        run_id2 = hcd_cluster.save_hcd_cluster_run(
            dendro, recut, ranking, created_by=1, coder_id=7)
        assert run_id2 not in (None, run_id)
        assert len(hcd_cluster.list_hcd_cluster_runs()) == 2

    def test_lock_gate_and_toggle(self, cluster_sandbox):
        matrix, dendro, recut, ranking = self._prepare(cluster_sandbox)
        run_id = hcd_cluster.save_hcd_cluster_run(dendro, recut, ranking)
        run = hcd_cluster.get_hcd_cluster_run(run_id)
        first = run["clusters"][0]
        # 未达标批次：锁定仍可翻转（α 达标闸在页面层；数据层只记录）
        assert hcd_cluster.set_hcd_cluster_locked(
            int(first["cluster_id"]), True, locked_by=1) is True
        assert hcd_cluster.count_locked_clusters(run_id) == 1
        assert hcd_cluster.get_hcd_cluster_run(run_id)["clusters"][0]["locked"] == 1
        assert hcd_cluster.set_hcd_cluster_locked(
            int(first["cluster_id"]), False) is True
        assert hcd_cluster.count_locked_clusters(run_id) == 0

    def test_delete_run_cascades(self, cluster_sandbox):
        """删除运行：簇与成员级联清除；其他运行不受影响。"""
        matrix, dendro, recut, ranking = self._prepare(cluster_sandbox)
        run1 = hcd_cluster.save_hcd_cluster_run(dendro, recut, ranking)
        run2 = hcd_cluster.save_hcd_cluster_run(dendro, recut, ranking)
        assert hcd_cluster.delete_hcd_cluster_run(run1) is True
        assert hcd_cluster.get_hcd_cluster_run(run1) is None
        remain = {r["id"] for r in hcd_cluster.list_hcd_cluster_runs()}
        assert run1 not in remain and run2 in remain
        # 级联：被删运行的成员行不存在
        with db.get_db_cursor() as cur:
            cur.execute(
                """SELECT COUNT(*) AS n FROM hcd_cluster_members m
                   JOIN hcd_clusters c ON m.cluster_id = c.id
                   WHERE c.run_id = %s""", (run1,))
            assert cur.fetchone()["n"] == 0
        # 重复删除 → False
        assert hcd_cluster.delete_hcd_cluster_run(run1) is False

    def test_locked_cluster_frozen(self, cluster_sandbox):
        """P1-2 回归锚：锁定簇成员不可并出/并入/拆出（G3 冻结语义）。"""
        matrix, dendro, recut, ranking = self._prepare(cluster_sandbox)
        run_id = hcd_cluster.save_hcd_cluster_run(dendro, recut, ranking)
        run = hcd_cluster.get_hcd_cluster_run(run_id)
        c1, c2 = run["clusters"][0], run["clusters"][1]
        sid = int(c1["members"][0]["sense_id"])
        assert hcd_cluster.set_hcd_cluster_locked(
            int(c1["cluster_id"]), True, locked_by=1) is True
        # 并出（拆出）被拒
        assert hcd_cluster.split_hcd_member(sid, run_id) is None
        # 并入锁定簇（目标=锁定簇）被拒
        assert hcd_cluster.reassign_hcd_member(
            int(c2["members"][0]["sense_id"]), run_id,
            c1["cluster_no"]) is False
        # 从锁定簇并出到开放簇被拒
        assert hcd_cluster.reassign_hcd_member(
            sid, run_id, c2["cluster_no"]) is False
        # 解锁后操作恢复
        hcd_cluster.set_hcd_cluster_locked(int(c1["cluster_id"]), False)
        assert hcd_cluster.reassign_hcd_member(
            sid, run_id, c2["cluster_no"]) is True

    def test_merge_and_split(self, cluster_sandbox):
        matrix, dendro, recut, ranking = self._prepare(cluster_sandbox)
        run_id = hcd_cluster.save_hcd_cluster_run(dendro, recut, ranking)
        run = hcd_cluster.get_hcd_cluster_run(run_id)
        src = run["clusters"][0]
        assert src["size"] >= 1
        sid = int(src["members"][0]["sense_id"])
        other_no = run["clusters"][1]["cluster_no"]
        # merge：移入其他簇
        assert hcd_cluster.reassign_hcd_member(sid, run_id, other_no) is True
        run = hcd_cluster.get_hcd_cluster_run(run_id)
        moved = next(c for c in run["clusters"]
                     if c["cluster_no"] == other_no)
        assert any(int(m["sense_id"]) == sid for m in moved["members"])
        # split：拆出为单例新簇
        new_no = hcd_cluster.split_hcd_member(sid, run_id)
        assert new_no is not None and new_no > max(c["cluster_no"]
                                                   for c in run["clusters"])
        run = hcd_cluster.get_hcd_cluster_run(run_id)
        new_cl = next(c for c in run["clusters"]
                      if c["cluster_no"] == new_no)
        assert new_cl["size"] == 1
        assert any(int(m["sense_id"]) == sid for m in new_cl["members"])
        # 不存在的目标簇 → False（数据层防线）
        assert hcd_cluster.reassign_hcd_member(sid, run_id, 999) is False


class TestFailOpen:
    """降级纪律：库不可用时读面 []/None、写面 None/False。"""

    def _kill_db(self, monkeypatch):
        def _boom(*a, **k):
            raise RuntimeError("db unavailable")
        monkeypatch.setattr(hcd_cluster, "get_db_cursor", _boom)

    def test_reads_fail_open(self, cluster_sandbox, monkeypatch):
        self._kill_db(monkeypatch)
        assert hcd_cluster.list_hcd_cluster_runs() == []
        assert hcd_cluster.latest_hcd_cluster_run() is None
        assert hcd_cluster.get_hcd_cluster_run(1) is None
        assert hcd_cluster.count_locked_clusters(1) == 0

    def test_writes_fail_open(self, cluster_sandbox, monkeypatch):
        self._kill_db(monkeypatch)
        assert hcd_cluster.save_hcd_cluster_run({}, {}, []) is None
        assert hcd_cluster.set_hcd_cluster_locked(1, True) is False
        assert hcd_cluster.reassign_hcd_member(1, 1, 2) is False
        assert hcd_cluster.split_hcd_member(1, 1) is None
        assert hcd_cluster.refresh_hcd_cluster_sizes(1) is False


class TestReplicationBundle:
    """复现材料 bundle（page 层缓存函数）的数据实质——沙箱全链种子后校验。"""

    def test_bundle_covers_seven_items(self, cluster_sandbox):
        hcd_db.ensure_hcd_tables()
        from src.template_revision_db import ensure_template_revision_tables
        ensure_template_revision_tables()
        matrix, dendro, recut, ranking = _prepare_matrix(cluster_sandbox)
        run_id = hcd_cluster.save_hcd_cluster_run(dendro, recut, ranking,
                                                  created_by=1, coder_id=7)
        # 锁定一簇 → ⑥ 模板件有内容
        run = hcd_cluster.get_hcd_cluster_run(run_id)
        first = run["clusters"][0]
        hcd_cluster.set_hcd_cluster_locked(int(first["cluster_id"]), True,
                                           locked_by=1)
        # 信度批次（③ 报告 + ③b 抽样清单）——需有运行记录才有报告件
        batch_id = hcd_db.create_iaa_batch("复现批次", 10, 2026, 7, None)
        batch = hcd_db.get_iaa_batch(batch_id)
        for sid in batch["sense_id_list"]:
            hcd_db.save_coding(sid, 9, _coding_payload(1))
        assert hcd_db.compute_batch_reliability(batch_id)["ok"] is True
        from src import hcd_platform_page

        bundle = hcd_platform_page._replication_bundle_rows(7, 1)
        expected = ["hcd_screening_list.xlsx", "hcd_full_coding.xlsx",
                    "hcd_reliability_report.xlsx", "hcd_iaa_samples.xlsx",
                    "hcd_cluster_runs.xlsx", "hcd_cluster_members.xlsx",
                    "hcd_templates.xlsx"]
        for fname in expected:
            assert fname in bundle, f"复现材料缺件: {fname}"
        # 抽样清单含批次 seed 与义位
        sample_rows = bundle["hcd_iaa_samples.xlsx"]["rows"]
        assert sample_rows and all("seed" in r for r in sample_rows)
        # ⑥ 模板行只来自锁定簇
        for r in bundle["hcd_templates.xlsx"]["rows"]:
            assert r["簇"] == first["cluster_no"]
        # ① 甄别清单覆盖全池（保留+剔除）
        assert len(bundle["hcd_screening_list.xlsx"]["rows"]) == 8


class TestPickMatrixCoder:
    """P0-1 回归锚：真实批次主标注者优先于演示标注者（-1 永不遮蔽真实编码）。"""

    def test_real_batch_preferred_over_demo(self, cluster_sandbox):
        hcd_db.ensure_hcd_tables()
        from src import hcd_platform_page

        me = {"id": 7, "username": "u7", "display_name": "u7"}
        # 场景：先建演示批次（coder=-1），真实标注者 7 编码后建真实批次
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        hcd_db.seed_demo_codings()
        hcd_db.create_iaa_batch("演示批次", 10, 2026, -1, None)
        # 无真实批次但有真实落码 → 真实落码者优先
        rows = hcd_db.list_senses(status="保留")
        hcd_db.save_coding(int(rows[0]["id"]), 7, _coding_payload(0))
        assert hcd_platform_page._pick_matrix_coder(me) == 7
        # 真实批次（主标注者=7）存在 → 优先于演示批次
        hcd_db.create_iaa_batch("真实批次", 10, 2026, 7, None)
        assert hcd_platform_page._pick_matrix_coder(me) == 7
        # 只有演示批次 + 无真实落码 → 才回落演示（-1）
        hcd_db.upsert_senses([_sense("temp9", "1", "临时义")])
        demo_only_me = {"id": 42, "username": "u42", "display_name": "u42"}
        hcd_db.save_coding(int(rows[0]["id"]), 9, _coding_payload(0))  # 非演示落码
        # 落码者含真实 id(7/9) → real 非空 → 返回 7（不再回落 -1）
        assert hcd_platform_page._pick_matrix_coder(demo_only_me) == 7
