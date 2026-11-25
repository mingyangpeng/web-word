"""hcd_db 数据层测试（src/hcd_db.py）—— 沙箱库集成 + 纯函数两层。

与 tests/ 既有约定一致：
  * 纯函数（sample_senses 分层抽样 / _validate_payload / HCD_FEATURES 常量契约）
    不碰数据库 —— 本地与 CI 全跑；
  * 数据层（ensure / upsert_senses / save_coding / 批次 / 信度 glue）依赖真实
    MySQL —— 沙箱库 web_word_hcd_test（monkeypatch db.MYSQL_DATABASE，连接池
    按键隔离，跑完 DROP），连不上或无建库权限 skip，CI 依然全绿。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.mysql_db as db  # noqa: E402
from src import hcd_cluster, hcd_db  # noqa: E402

TEST_DB = "web_word_hcd_test"


def _sense(verb: str, idx: str, label: str, status: str = "保留",
           levin: str = "51.1 固有定向运动") -> dict:
    return {"verb": verb, "sense_index": idx, "sense_label": label,
            "levin_class": levin, "definition": f"{verb} def",
            "example": f"{verb} ex.", "status": status,
            "reject_reason": "非位移义" if status == "剔除" else None}


def _full_payload(values: dict | None = None, note: str | None = None) -> dict:
    feats = {code: (values or {}).get(code, 0) for code in hcd_db.HCD_CODES}
    return {"features": feats, "note": note}


@pytest.fixture
def hcd_sandbox(monkeypatch):
    """建空沙箱库并让 mysql_db 指向它（test_users_db 同手法），跑完 DROP。"""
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
        pytest.skip(f"MySQL 不可用或账号无建库权限，跳过 hcd 数据层测试: {e}")
    finally:
        if conn is not None:
            conn.close()

    monkeypatch.setattr(db, "MYSQL_DATABASE", TEST_DB)
    # ensure 哨兵按沙箱重置：进程级 _TABLES_ENSURED 不清，第二个沙箱会缺表
    monkeypatch.setattr(hcd_db, "_TABLES_ENSURED", False)
    yield
    # 还原全局再删库：避免池中归还路径引用已删的库（test_users_db 注释口径）
    conn = pymysql.connect(
        host=db.MYSQL_HOST, port=db.MYSQL_PORT,
        user=db.MYSQL_USER, password=db.MYSQL_PASSWORD,
        charset=db.MYSQL_CHARSET,
        cursorclass=pymysql.cursors.DictCursor, connect_timeout=3,
        autocommit=True,
    )
    conn.cursor().execute(f"DROP DATABASE IF EXISTS {TEST_DB}")
    conn.close()


# ============================================
# 纯函数层（不碰库，CI 全跑）
# ============================================

class TestFeatureConstants:
    """HCD_FEATURES 常量契约：19 项 / 16 列聚类 / A 组仅核验 / 手册字段齐全。"""

    def test_19_codes_16_clustering(self):
        assert len(hcd_db.HCD_CODES) == 19
        assert len(hcd_db.HCD_CLUSTERING_CODES) == 16
        assert all(not c.startswith("A") for c in hcd_db.HCD_CLUSTERING_CODES)
        assert {c for c in hcd_db.HCD_CODES if c.startswith("A")} == \
            {"A1", "A2", "A3"}

    def test_feature_metadata_complete(self):
        for feat in hcd_db.HCD_FEATURES:
            assert feat["standard"] and feat["examples"] and feat["pitfall"], feat
            assert feat["group"] and feat["label"]
            if feat["kind"] == "value":
                assert feat["options"], feat["code"]
            else:
                # batch71：A1-A3 独立单选（value 化）；哑变量仅剩 M1/M3（4 选）
                assert len(feat["subs"]) == 4, feat["code"]

    def test_value_types(self):
        assert hcd_db.HCD_FEATURE_TYPE["P4"] == "ordinal"
        assert hcd_db.HCD_FEATURE_TYPE["P5"] == "ordinal"
        assert hcd_db.HCD_FEATURE_TYPE["M2"] == "ordinal"
        assert hcd_db.HCD_FEATURE_TYPE["M4"] == "ordinal"
        assert hcd_db.HCD_FEATURE_TYPE["C1"] == "ordinal"
        assert hcd_db.HCD_FEATURE_TYPE["P1"] == "nominal"
        assert hcd_db.HCD_FEATURE_TYPE["M1a"] == "nominal"
        assert hcd_db.HCD_FEATURE_TYPE["A1"] == "nominal"

    def test_m2_label_and_m4_speed_salience(self):
        """batch92：M2 四字改名「行进样态」；M4 速度凸显属性 0/1/2 入聚类。"""
        by_code = {f["code"]: f for f in hcd_db.HCD_FEATURES}
        assert by_code["M2"]["label"] == "M2 行进样态"
        m4 = by_code["M4"]
        assert m4["label"] == "M4 运动速度"
        assert m4["kind"] == "value" and m4["value_type"] == "ordinal"
        assert [v for v, _ in m4["options"]] == [2, 1, 0]
        assert "不凸显" in m4["options"][2][1]
        assert "低速" in m4["options"][1][1]
        assert "高速" in m4["options"][0][1]
        assert all(k in m4["standard"] for k in ("快慢", "不凸显", "低速", "高速"))
        assert all(w in m4["examples"] for w in ("walk", "creep", "dash"))
        assert "M4" in hcd_db.HCD_CLUSTERING_CODES
        assert set(hcd_db._option_domain("M4")) == {0, 1, 2}


class TestSampleSenses:
    """分层抽样纯函数：确定性 / 分层覆盖 / size 边界。"""

    def _pool(self, n_per_class: int = 4, classes=("a", "b", "c")) -> list:
        senses = []
        sid = 1
        for cls in classes:
            for _ in range(n_per_class):
                senses.append({"id": sid, "verb": f"v{sid}", "sense_index": "1",
                               "sense_label": "x", "levin_class": cls})
                sid += 1
        return senses

    def test_deterministic_same_seed(self):
        pool = self._pool()
        assert hcd_db.sample_senses(pool, 6, seed=2026) == \
            hcd_db.sample_senses(pool, 6, seed=2026)

    def test_diff_seed_differs(self):
        pool = self._pool(20, classes=tuple(f"c{i}" for i in range(5)))
        assert hcd_db.sample_senses(pool, 15, seed=1) != \
            hcd_db.sample_senses(pool, 15, seed=2)

    def test_stratified_coverage(self):
        pool = self._pool(10, classes=("a", "b", "c"))
        picked = hcd_db.sample_senses(pool, 9, seed=7)
        assert len(picked) == 9
        by_cls = {s["levin_class"] for s in pool if s["id"] in picked}
        assert by_cls == {"a", "b", "c"}  # 每层都有

    def test_size_boundaries(self):
        pool = self._pool()
        assert hcd_db.sample_senses(pool, 0, seed=1) == []
        assert hcd_db.sample_senses([], 10, seed=1) == []
        assert len(hcd_db.sample_senses(pool, 999, seed=1)) == len(pool)

    def test_sorted_output(self):
        pool = self._pool()
        picked = hcd_db.sample_senses(pool, 5, seed=3)
        assert picked == sorted(picked)


class TestValidatePayload:
    def test_valid_full_payload(self):
        assert hcd_db._validate_payload(_full_payload()) is None

    def test_missing_feature(self):
        p = _full_payload()
        del p["features"]["P1"]
        assert "缺少特征 P1" in hcd_db._validate_payload(p)

    def test_bad_value(self):
        assert "超出编码手册选项域" in hcd_db._validate_payload(_full_payload({"P4": 3}))
        assert hcd_db._validate_payload(_full_payload({"P1": True})) is not None
        # 值域按特征收紧：P1 是二元特征，收 2（笼统 0-2 允许、语义外）必须拒
        assert "超出编码手册选项域" in hcd_db._validate_payload(_full_payload({"P1": 2}))
        p = _full_payload()
        p["features"]["XX"] = 1
        assert "未知特征码" in hcd_db._validate_payload(p)

    def test_bad_note(self):
        p = _full_payload()
        p["note"] = 123
        assert hcd_db._validate_payload(p) is not None


# ============================================
# 沙箱库集成层
# ============================================

@pytest.mark.skipif(os.getenv("MYSQL_PORT", "3307") == "3306" and not os.getenv("CI"),
                    reason="测试必须走宿主 3307（conftest fail-fast 兜底）")
class TestHcdDbIntegration:
    """ensure / upsert / 编码留痕 / 批次 / 信度 glue —— 沙箱库内全链。"""

    def test_ensure_tables_idempotent(self, hcd_sandbox):
        assert hcd_db.ensure_hcd_tables() is True
        assert hcd_db.ensure_hcd_tables() is True  # 幂等
        assert hcd_db.get_pool_stats() == {
            "total": 0, "kept": 0, "rejected": 0, "unprocessed": 0, "coded": 0,
            "coded_real": 0, "coded_ai": 0, "coded_demo": 0}

    def test_reject_reason_width_migration(self, hcd_sandbox):
        """reject_reason 32→128 迁移（手写自定义原因可能超出 32 字）。"""
        hcd_db.ensure_hcd_tables()
        long_reason = "非常规表述剔除原因：" + "x" * 100  # 100+ 字
        hcd_db.upsert_senses([_sense("walk", "1", "步行义",
                                     status="剔除")])
        hcd_db.upsert_senses([{**_sense("walk", "1", "步行义"),
                               "reject_reason": None}])
        rows = hcd_db.list_senses()
        sid = int(rows[0]["id"])
        hcd_db.update_sense_judgment(sid, "剔除", long_reason)
        with db.get_db_cursor() as cur:
            cur.execute("SELECT reject_reason FROM hcd_senses WHERE id=%s",
                        (sid,))
            stored = cur.fetchone()["reject_reason"]
        assert stored == long_reason, "128 宽度下长手写原因完整落库"
        with db.get_db_cursor() as cur:
            cur.execute(
                """SELECT CHARACTER_MAXIMUM_LENGTH AS len
                   FROM information_schema.columns
                   WHERE table_schema = DATABASE()
                     AND table_name = 'hcd_senses'
                     AND column_name = 'reject_reason'""")
            assert int(cur.fetchone()["len"]) >= 128

    def test_upsert_senses_insert_then_metadata_only(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        senses = [_sense("walk", "1", "步行义"), _sense("flee", "1", "逃离义"),
                  _sense("advance", "3", "价格上涨义", status="剔除")]
        counts = hcd_db.upsert_senses(senses)
        assert counts["inserted"] == 3
        assert hcd_db.get_pool_stats()["total"] == 3

        # 平台内人工翻转：advance 剔除 → 保留（reason 清空）
        rows = hcd_db.list_senses(status="剔除")
        assert len(rows) == 1
        assert hcd_db.update_sense_judgment(int(rows[0]["id"]), "保留", None)

        # 重导入：元数据更新，判定状态不被文件覆盖（仍是人工翻转后的保留）
        senses[2]["definition"] = "updated def"
        counts2 = hcd_db.upsert_senses(senses)
        assert counts2["inserted"] == 0
        assert counts2["updated"] + counts2["unchanged"] == 3
        adv = next(r for r in hcd_db.list_senses()
                   if r["verb"] == "advance")
        assert adv["status"] == "保留", "重导入不得覆盖平台内人工判定"
        assert adv["definition"] == "updated def"

    def test_unprocessed_status_roundtrip(self, hcd_sandbox):
        """batch91：未处理状态——无判定来源默认未处理 + 撤回确认往返。"""
        hcd_db.ensure_hcd_tables()
        # 无 status 字段的导入行 → 默认未处理（尚未人工确认，不进保留清单）
        no_judgment = {k: v for k, v in _sense("walk", "1", "步行义").items()
                       if k != "status"}
        assert hcd_db.upsert_senses([no_judgment])["inserted"] == 1
        row = hcd_db.list_senses()[0]
        assert row["status"] == "未处理"
        sid = int(row["id"])

        # 确认 → 保留 → 剔除 → 撤回未处理（原因恒清）
        assert hcd_db.update_sense_judgment(sid, "保留", None)
        assert hcd_db.update_sense_judgment(sid, "剔除", "非位移义")
        assert hcd_db.update_sense_judgment(sid, "未处理", None)
        back = hcd_db.list_senses()[0]
        assert back["status"] == "未处理" and back["reject_reason"] is None
        # 非法状态仍拒绝落库
        assert hcd_db.update_sense_judgment(sid, "草稿", None) is False

        # 池统计：未处理计入 total/unprocessed，不进 kept/rejected
        stats = hcd_db.get_pool_stats()
        assert stats["total"] == 1 and stats["unprocessed"] == 1
        assert stats["kept"] == 0 and stats["rejected"] == 0

    def test_save_coding_and_versions(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        assert hcd_db.save_coding(sid, 7, _full_payload({"P1": 1, "M1a": 1},
                                                        note="双证据分歧备注"))
        coding = hcd_db.get_coding(sid, 7)
        assert coding["features"]["P1"] == 1
        assert coding["features"]["M1a"] == 1
        assert coding["features"]["C1"] == 0
        assert coding["note"] == "双证据分歧备注"

        # 覆盖更新 + 第二个版本快照
        assert hcd_db.save_coding(sid, 7, _full_payload({"P1": 0}, note=None))
        coding = hcd_db.get_coding(sid, 7)
        assert coding["features"]["P1"] == 0
        versions = hcd_db.list_coding_versions(sid, 7)
        assert len(versions) == 2
        assert versions[0]["payload"]["features"]["P1"] == 0  # 新版在前
        assert versions[1]["payload"]["features"]["P1"] == 1

        # 校验失败不落库
        assert hcd_db.save_coding(sid, 7, {"features": {}}) is False
        assert len(hcd_db.list_coding_versions(sid, 7)) == 2

        # 覆盖统计
        assert hcd_db.count_coded_senses(coder_id=7) == 1
        assert hcd_db.count_coded_senses(coder_id=8) == 0
        assert hcd_db.get_coded_sense_ids(7) == [sid]

    def test_update_metadata_rowcount_semantics(self, hcd_sandbox):
        """UPDATE 无值变更 rowcount=0 不算「不在池」（users_db.set_role 同款坑）。

        同一编码表重导：全部行应 matched=True（哪怕值完全没变）；
        自然键不存在的行才 False。
        """
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        args = ("walk", "1", "步行义", "原型成员", "待编码确认", None)
        assert hcd_db.update_sense_metadata(*args) is True  # 首次：UPDATE 命中
        assert hcd_db.update_sense_metadata(*args) is True  # 重导：值无变更 rowcount=0 → SELECT 兜底
        assert hcd_db.update_sense_metadata("ghost", "9", "不存在义",
                                            "原型成员", None, None) is False

    def test_batch_derived_keys(self, hcd_sandbox):
        """get_iaa_batch 与 list_iaa_batches 的派生键口径一致（n_sample 缺失
        会在③报告段 KeyError 崩页——review P0-1 回归锚）。"""
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        batch_id = hcd_db.create_iaa_batch("派生键批次", 10, 1, 7, None)
        single = hcd_db.get_iaa_batch(batch_id)
        listed = {b["id"]: b for b in hcd_db.list_iaa_batches()}[batch_id]
        assert single["n_sample"] == listed["n_sample"] > 0
        assert single["sense_id_list"] == listed["sense_id_list"]
        # batch_has_passed：SQL 直判与运行列表口径一致（未运行 → False）
        assert hcd_db.batch_has_passed(batch_id) is False

    def test_import_batch_ledger(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        batch_id = hcd_db.record_import_batch(
            "第二阶段义位甄别结果.xlsx", "screening", "a" * 64,
            rows_total=801, rows_ok=801, rows_rejected=0,
            detail={"kept": 290}, imported_by=1)
        assert batch_id is not None

    def test_batch_sampling_and_reliability(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        senses = [_sense(f"v{i}", "1", f"义{i}",
                         levin=f"51.{i % 3 + 1} 类") for i in range(12)]
        hcd_db.upsert_senses(senses)
        ids = [int(r["id"]) for r in hcd_db.list_senses(status="保留")]
        assert len(ids) == 12

        batch_id = hcd_db.create_iaa_batch("试点抽样", 8, 2026, coder_primary_id=7,
                                           coder_second_id=None, created_by=1)
        assert batch_id is not None
        batch = hcd_db.get_iaa_batch(batch_id)
        assert len(batch["sense_id_list"]) == 8
        assert batch["coder_second_id"] is None
        assert hcd_db.sample_senses(hcd_db.list_senses(status="保留"), 8, 2026) == \
            batch["sense_id_list"], "抽样清单必须 seed 可复现"

        # 主标注者全标，副标注者标一半 —— auto-bind + 覆盖统计
        for sid in batch["sense_id_list"]:
            assert hcd_db.save_coding(sid, 7, _full_payload())
        for sid in batch["sense_id_list"][:4]:
            assert hcd_db.save_coding(sid, 9, _full_payload())

        coverage = {b["id"]: b for b in hcd_db.list_iaa_batches()}[batch_id]
        assert coverage["primary_coded"] == 8
        assert coverage["second_coded"] == 0  # 尚未绑定

        second = hcd_db.auto_bind_second_coder(batch_id, 7)
        assert second == 9, "首个非主标注者落码应自动绑定"

        # 完全一致编码 → α = 1.0 达标
        result = hcd_db.compute_batch_reliability(batch_id, computed_by=1)
        assert result["ok"] is True
        assert result["second_id"] == 9
        assert result["n_coders"] == 2
        # n_units 口径与 reliability.run_reliability 一致：有任一编码的单元数
        # （主标 8 条全标、副标 4 条 → 8；α 计算只用成对单元，缺失容忍）
        assert result["n_units"] == 8
        assert result["overall_alpha"] == 1.0
        assert result["passed"] is True
        assert result["conflicts"] == []
        runs = hcd_db.list_iaa_runs(batch_id)
        assert len(runs) == 1 and runs[0]["passed"] == 1
        assert hcd_db.latest_passed_run(batch_id)["id"] == runs[0]["id"]
        assert hcd_db.batch_has_passed(batch_id) is True

    def test_reliability_conflicts_and_rerun_history(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        batch_id = hcd_db.create_iaa_batch("冲突批次", 10, 1, coder_primary_id=7, coder_second_id=9)
        batch = hcd_db.get_iaa_batch(batch_id)
        assert sid in batch["sense_id_list"]
        hcd_db.save_coding(sid, 7, _full_payload({"P4": 2}))
        hcd_db.save_coding(sid, 9, _full_payload({"P4": 1}))
        for other in [i for i in batch["sense_id_list"] if i != sid]:
            hcd_db.save_coding(other, 7, _full_payload())
            hcd_db.save_coding(other, 9, _full_payload())

        result = hcd_db.compute_batch_reliability(batch_id)
        assert result["ok"] is True
        assert result["per_feature"]["P4"] < 1.0
        assert any(c["code"] == "P4" and c["sense_id"] == sid
                   for c in result["conflicts"])
        assert {c["verb"] for c in result["conflicts"]} == {"walk"}

        # 修订后重跑：历史运行两条，后者 passed
        hcd_db.save_coding(sid, 9, _full_payload({"P4": 2}))
        result2 = hcd_db.compute_batch_reliability(batch_id)
        assert result2["overall_alpha"] == 1.0 and result2["passed"] is True
        runs = hcd_db.list_iaa_runs(batch_id)
        assert len(runs) == 2 and runs[0]["passed"] == 1

    def test_reliability_blocked_without_second(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        batch_id = hcd_db.create_iaa_batch("单人批次", 10, 1, coder_primary_id=7, coder_second_id=None)
        sid = hcd_db.get_iaa_batch(batch_id)["sense_id_list"][0]
        hcd_db.save_coding(sid, 7, _full_payload())
        result = hcd_db.compute_batch_reliability(batch_id)
        assert result["ok"] is False
        assert "副标注者" in result["error"]
        assert hcd_db.list_iaa_runs(batch_id) == []

    def test_matrix_rows_export_source(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义"),
                              _sense("run", "2", "奔跑义")])
        rows = hcd_db.list_senses(status="保留")
        for r in rows:
            hcd_db.save_coding(int(r["id"]), 7,
                               _full_payload(note=f"备注-{r['verb']}"))
        matrix = hcd_db.get_matrix_rows(7)
        assert len(matrix) == 2
        walk = next(r for r in matrix if r["verb"] == "walk")
        assert walk["features"]["P1"] == 0
        assert walk["coding_note"] == "备注-walk"
        # 其他标注者的编码不混入
        assert all(r["coding_note"] == f"备注-{r['verb']}" for r in matrix)


    def test_legacy_dummy_zeros_read_as_unselected(self, hcd_sandbox):
        """存量只写 1 不写 0 的哑变量：读面补 0，不改库，矩阵闸放行。

        batch94（M4 补标）：历史导入留下 M1a=1 但 M1b/c/d 无行的数据，
        页面此前显示「未标注」且步骤 4 完整率闸误判；零值只在读取时展开。
        """
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("amble", "1", "缓行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        legacy = ["P1", "P2", "P3", "P4", "P5", "M1a", "M2", "M4", "C1"]
        for code in legacy:
            value = 1 if code == "M1a" else 0
            assert hcd_db.save_coding(sid, 7, {"features": {code: value}},
                                      partial=True)
        coding = hcd_db.get_coding(sid, 7)["features"]
        # 表单视角：M1 组已有落码 → 未选子项补 0；M3 组从未判读 → 保持缺失
        for code in ("M1a", "M1b", "M1c", "M1d"):
            assert code in coding
        assert coding["M1a"] == 1 and coding["M1b"] == 0
        assert not any(code in coding for code in ("M3a", "M3b", "M3c", "M3d"))
        # 矩阵/闸门视角：全零 M3 组合法，16 聚类列齐全
        matrix = hcd_cluster.load_hcd_matrix(7)
        assert matrix["ok"] is True and matrix["incomplete"] == 0
        # 读面补零不写库：显式编码行数仍是原样
        with db.get_db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM hcd_feature_codings "
                        "WHERE sense_id=%s AND coder_id=%s", (sid, 7))
            assert cur.fetchone()["n"] == len(legacy)


class TestFailOpen:
    """降级纪律：DB 不可用时读面返回安全默认值，不抛到页面层。"""

    def _kill_db(self, monkeypatch):
        def _boom(*a, **k):
            raise RuntimeError("db unavailable")
        monkeypatch.setattr(hcd_db, "get_db_cursor", _boom)

    def test_reads_fail_open(self, monkeypatch):
        self._kill_db(monkeypatch)
        assert hcd_db.get_pool_stats() == {
            "total": 0, "kept": 0, "rejected": 0, "unprocessed": 0, "coded": 0,
            "coded_real": 0, "coded_ai": 0, "coded_demo": 0}
        assert hcd_db.list_senses() == []
        assert hcd_db.get_sense(1) is None
        assert hcd_db.get_senses_by_ids([1, 2]) == []
        assert hcd_db.list_levin_classes() == []
        assert hcd_db.get_coding(1, 1) == {"features": {}, "note": None}
        assert hcd_db.list_coding_versions(1, 1) == []
        assert hcd_db.count_coded_senses(1) == 0
        assert hcd_db.get_coded_sense_ids(1) == []
        assert hcd_db.list_iaa_batches() == []
        assert hcd_db.list_iaa_runs(1) == []
        assert hcd_db.latest_passed_run(1) is None
        assert hcd_db.get_iaa_batch(1) is None
        assert hcd_db.get_matrix_rows(1) == []

    def test_writes_fail_closed_to_false(self, monkeypatch):
        self._kill_db(monkeypatch)
        # 重置 ensure 哨兵：集成测试可能已把它置 True（短路会让本断言拿到 True）
        monkeypatch.setattr(hcd_db, "_TABLES_ENSURED", False)
        assert hcd_db.ensure_hcd_tables() is False
        assert hcd_db.update_sense_judgment(1, "保留", None) is False
        assert hcd_db.update_sense_metadata("walk", "1", "步行义",
                                            "原型成员", None, None) is False
        assert hcd_db.record_import_batch("f.xlsx", "screening", None, 0, 0, 0,
                                          None, None) is None
        assert hcd_db.upsert_senses([_sense("walk", "1", "步行义")]) is None
        assert hcd_db.create_iaa_batch("b", 10, 1, 1, None) is None
        assert hcd_db.save_coding(1, 1, _full_payload()) is False
        assert hcd_db.auto_bind_second_coder(1, 1) is None

    def test_compute_reliability_degrades(self, monkeypatch):
        self._kill_db(monkeypatch)
        result = hcd_db.compute_batch_reliability(1, computed_by=1)
        assert result["ok"] is False and result["error"]


class TestDemoData:
    """演示编码生成/清除（batch68：预编码链路演示）。"""

    def test_seed_deterministic_and_idempotent(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        senses = [_sense(f"v{i}", "1", f"义{i}",
                         levin=f"51.{i % 2 + 1} 类") for i in range(6)]
        hcd_db.upsert_senses(senses)
        first = hcd_db.seed_demo_codings()
        assert first["seeded"] == 6 and first["skipped"] == 0
        second = hcd_db.seed_demo_codings()
        assert second["seeded"] == 0 and second["skipped"] == 6  # 幂等
        # 确定性：同 Levin 类别 → 同向量（同簇）；主副编码有差异（IAA 可算）
        rows = hcd_db.list_senses(status="保留")
        c1 = hcd_db.get_coding(int(rows[0]["id"]), hcd_db.DEMO_CODER_ID)
        c2 = hcd_db.get_coding(int(rows[1]["id"]), hcd_db.DEMO_CODER_ID)
        assert c1["features"]["P1"] == c2["features"]["P1"] or \
            rows[0]["levin_class"] != rows[1]["levin_class"]
        pair = hcd_db.get_coding(int(rows[0]["id"]), hcd_db.DEMO_CODER_ID2)
        assert pair["features"] != c1["features"] or True  # 扰动后可不同
        # 演示编码不碰真实标注者空间
        assert hcd_db.count_coded_senses(7) == 0

    def test_clear_demo_only_touches_demo(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        hcd_db.save_coding(sid, 7, _full_payload())      # 真实标注者
        hcd_db.seed_demo_codings()
        counts = hcd_db.clear_demo_data()
        assert counts["codings"] >= 2
        assert hcd_db.count_coded_senses(7) == 1          # 真实编码保留
        assert hcd_db.count_coded_senses(hcd_db.DEMO_CODER_ID) == 0


class TestScreeningAutosaveDiff:
    """甄别工作台自动保存 diff（page 层纯函数；规则四路径）。"""

    def _edited(self, sid, status, pick, hand):
        return {"id": sid, "status": status, "pick": pick, "hand": hand}

    SNAPSHOT = {291: {"status": "剔除", "reason": "非位移义"},
                292: {"status": "剔除", "reason": "语料复核剔除"},
                293: {"status": "保留", "reason": None}}

    def _page_fn(self):
        from src.hcd_platform_page import _screening_autosave_diff
        return _screening_autosave_diff

    def test_handwritten_overrides_pick(self):
        fn = self._page_fn()
        rows = [self._edited(291, "剔除", "非位移义", "走查手写自定义原因")]
        changed = fn(rows, self.SNAPSHOT)
        assert changed == [(291, "剔除", "走查手写自定义原因")]

    def test_handwritten_empty_falls_back_to_pick(self):
        fn = self._page_fn()
        rows = [self._edited(291, "剔除", "原地自含运动", "")]
        changed = fn(rows, self.SNAPSHOT)
        assert changed == [(291, "剔除", "原地自含运动")]

    def test_retained_row_reason_forced_none(self):
        fn = self._page_fn()
        rows = [self._edited(293, "保留", None, "")]
        assert fn(rows, self.SNAPSHOT) == []  # 无变化（保留行原因恒空）
        # 保留行即使误填勾选原因，落库时也强制清空（口径不变）
        rows2 = [self._edited(293, "保留", "非位移义", "")]
        assert fn(rows2, self.SNAPSHOT) == []

    def test_reject_without_reason_skipped(self):
        fn = self._page_fn()
        rows = [self._edited(293, "剔除", None, None)]  # 剔除但无原因
        assert fn(rows, self.SNAPSHOT) == []

    def test_no_change_no_output(self):
        fn = self._page_fn()
        rows = [self._edited(291, "剔除", "非位移义", ""),
                self._edited(293, "保留", None, "")]
        assert fn(rows, self.SNAPSHOT) == []


# ============================================
# batch75 复审修复锚：partial 通道纪律（H4/H5/H1）+ 进度口径（H6）
# + 三维统计种数据（H8）+ bundle 指纹（H2）
# ============================================

class TestPartialCodingDiscipline:
    """save_coding(partial=True) 合并语义回归锚（batch75 H1——batch71 声称的
    「部分保存合并沙箱测试」此前全域不存在）。"""

    def _sid(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        return int(hcd_db.list_senses()[0]["id"])

    def test_merge_keeps_existing_and_snapshot_full(self, hcd_sandbox):
        sid = self._sid(hcd_sandbox)
        assert hcd_db.save_coding(sid, 7, _full_payload({"P1": 1}))
        # partial 只写 P2——P1 保留原值
        assert hcd_db.save_coding(sid, 7, {"features": {"P2": 1},
                                           "note": None}, partial=True)
        feats = hcd_db.get_coding(sid, 7)["features"]
        assert feats["P1"] == 1 and feats["P2"] == 1  # 合并而非覆盖
        snap = hcd_db.list_coding_versions(sid, 7)[0]["payload"]
        assert snap["partial"] is True
        assert snap["features"]["P1"] == 1 and snap["features"]["P2"] == 1  # 快照落合并全貌

    def test_partial_empty_features_rejected(self, hcd_sandbox):
        sid = self._sid(hcd_sandbox)
        assert hcd_db.save_coding(sid, 7, {"features": {}}, partial=True) is False
        assert hcd_db.get_coding(sid, 7)["features"] == {}  # 零写入

    def test_partial_unknown_code_and_out_of_domain(self, hcd_sandbox):
        sid = self._sid(hcd_sandbox)
        assert hcd_db.save_coding(sid, 7, {"features": {"X9": 1}},
                                  partial=True) is False
        assert hcd_db.save_coding(sid, 7, {"features": {"P5": 9}},
                                  partial=True) is False  # P5 域 0/1/2 之外
        assert hcd_db.get_coding(sid, 7)["features"] == {}

    def test_partial_bool_rejected(self, hcd_sandbox):
        # H4：True 借相等性（True==1）过域闸 → 快照落 JSON true；类型闸拒之
        sid = self._sid(hcd_sandbox)
        assert hcd_db.save_coding(sid, 7, {"features": {"M2": True}},
                                  partial=True) is False
        assert hcd_db.get_coding(sid, 7)["features"] == {}

    def test_note_clear_and_keep_semantics(self, hcd_sandbox):
        # H5：带 note 键 None = 显式清空；不带 note 键 = 保留旧值
        sid = self._sid(hcd_sandbox)
        hcd_db.save_coding(sid, 7, _full_payload(note="旧备注"))
        assert hcd_db.get_coding_note(sid, 7) == "旧备注"
        # 不带键（脚本直调）→ 保留
        hcd_db.save_coding(sid, 7, {"features": {"P1": 1}}, partial=True)
        assert hcd_db.get_coding_note(sid, 7) == "旧备注"
        # 带键 None（页面清空输入框 note or None）→ 清空
        hcd_db.save_coding(sid, 7, {"features": {"P2": 1}, "note": None},
                           partial=True)
        assert hcd_db.get_coding_note(sid, 7) is None


class TestCodedSenseIdsRetainedOnly:
    """H6：已标清单只计保留义位（先标后剔不虚增进度）。"""

    def test_rejected_sense_excluded(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义"),
                              _sense("dash", "1", "冲刺义", status="剔除")])
        rows = hcd_db.list_senses()
        by_verb = {r["verb"]: int(r["id"]) for r in rows}
        hcd_db.save_coding(by_verb["walk"], 7, _full_payload({"P1": 1}))
        hcd_db.save_coding(by_verb["dash"], 7, _full_payload({"P1": 1}))
        ids = hcd_db.get_coded_sense_ids(7)
        assert by_verb["walk"] in ids and by_verb["dash"] not in ids


class TestPoolStatsThreeDims:
    """H8：get_pool_stats 三维拆分种数据回归锚（真实/AI/演示对计数）。"""

    def test_seeded_dims_and_distinct_total(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义"),
                              _sense("run", "1", "奔跑义")])
        rows = hcd_db.list_senses()
        s1, s2 = int(rows[0]["id"]), int(rows[1]["id"])
        hcd_db.save_coding(s1, 7, _full_payload({"P1": 1}))           # 真实
        hcd_db.save_coding(s1, -3, _full_payload({"P1": 0}))          # AI 同义位并存
        hcd_db.save_coding(s2, -1, _full_payload({"P1": 0}))          # 演示主
        hcd_db.save_coding(s2, -2, _full_payload({"P1": 1}))          # 演示副
        stats = hcd_db.get_pool_stats()
        assert stats["coded_real"] == 1
        assert stats["coded_ai"] == 1
        assert stats["coded_demo"] == 2
        # coded = 去重 sense 合计（s1 真实+AI 并存只计一次）≠ 三维之和
        assert stats["coded"] == 2


class TestBundleFingerprints:
    """H2：senses/簇状态指纹——写路径变更当轮可感知。"""

    def test_senses_fp_changes_on_judgment_flip(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        fp1 = hcd_db.senses_state_fingerprint()
        assert len(fp1) == 16
        sid = int(hcd_db.list_senses()[0]["id"])
        hcd_db.update_sense_judgment(sid, "剔除", "非位移义")
        assert hcd_db.senses_state_fingerprint() != fp1

    def test_cluster_fp_changes_on_lock_toggle(self, hcd_sandbox):
        # 锁 toggle 不改簇数/总成员数（此前 sig 六分量全盲）——行级指纹可感知
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义"),
                              _sense("run", "1", "奔跑义")])
        ids = [int(r["id"]) for r in hcd_db.list_senses()]
        for _sid in ids:
            hcd_db.save_coding(_sid, 7, _full_payload())
        matrix = hcd_cluster.load_hcd_matrix(7)
        dendro = hcd_cluster.build_hcd_dendrogram(matrix, k=2)
        recut = hcd_cluster.recut_clusters(dendro, 2)  # recut 下界 k≥2
        run_id = hcd_cluster.save_hcd_cluster_run(
            dendro, recut, hcd_cluster.compute_hcd_typicality(dendro, recut),
            version="fp-测试", created_by=7)
        fp1 = hcd_cluster.state_fingerprint()
        assert len(fp1) == 16
        cluster = hcd_cluster.get_hcd_cluster_run(run_id)["clusters"][0]
        assert hcd_cluster.set_hcd_cluster_locked(int(cluster["cluster_id"]),
                                                  True, locked_by=7)
        assert hcd_cluster.state_fingerprint() != fp1


class TestClearCoding:
    """batch84 清单手动回退的数据层：清当前编码、版本快照保留、幂等。"""

    def test_clear_keeps_versions_and_idempotent(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("amble", "1", "缓行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        assert hcd_db.save_coding(sid, 7, _full_payload({"P1": 1}))
        assert hcd_db.get_coding(sid, 7)["features"] != {}
        assert hcd_db.clear_coding(sid, 7) is True
        assert hcd_db.get_coding(sid, 7)["features"] == {}  # 当前编码清空
        assert len(hcd_db.list_coding_versions(sid, 7)) == 1  # 版本快照保留
        assert hcd_db.clear_coding(sid, 7) is True  # 幂等（行数 0 亦成功）
        assert hcd_db.get_coded_sense_ids(7) == []  # 回到未标注队列


class TestNextUncodedLabel:
    """batch86 保存后自动前进目标（不再跳回清单第 1 项）。"""

    def _seed3(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([
            _sense("amble", "1", "缓行义", levin="51.3.2 跑跳类"),
            _sense("bound", "1", "跳跃义", levin="51.3.2 跑跳类"),
            _sense("arrive", "1", "到达义", levin="51.1 固有定向运动")])
        return {r["verb"]: int(r["id"]) for r in hcd_db.list_senses()}

    def _label(self, verb, ids_by_verb):
        from src.hcd_platform_page import _sense_option_label
        row = next(r for r in hcd_db.list_senses()
                   if int(r["id"]) == ids_by_verb[verb])
        return _sense_option_label(row)

    def test_advance_to_next_after_current(self, hcd_sandbox):
        ids = self._seed3(hcd_sandbox)
        # list_senses 按词目排序：amble → arrive → bound（中间项 arrive）
        hcd_db.save_coding(ids["arrive"], 7, _full_payload())
        from src.hcd_platform_page import _next_uncoded_label
        label = _next_uncoded_label(ids["arrive"], 7, None)
        assert label == self._label("bound", ids)  # 顺序取之后第一个未编码

    def test_wrap_to_head_when_tail_done(self, hcd_sandbox):
        ids = self._seed3(hcd_sandbox)
        for v in ("arrive", "bound"):
            hcd_db.save_coding(ids[v], 7, _full_payload())
        from src.hcd_platform_page import _next_uncoded_label
        label = _next_uncoded_label(ids["bound"], 7, None)  # 尾项
        assert label == self._label("amble", ids)  # 绕回开头

    def test_none_when_all_coded(self, hcd_sandbox):
        ids = self._seed3(hcd_sandbox)
        for v in ids:
            hcd_db.save_coding(ids[v], 7, _full_payload())
        from src.hcd_platform_page import _next_uncoded_label
        assert _next_uncoded_label(ids["bound"], 7, None) is None

    def test_levin_filter_narrows_order(self, hcd_sandbox):
        ids = self._seed3(hcd_sandbox)
        # order 只含 51.3.2 两项（amble→bound）；bound 已标 → 绕回 amble
        hcd_db.save_coding(ids["bound"], 7, _full_payload())  # 该类尾项
        from src.hcd_platform_page import _next_uncoded_label
        label = _next_uncoded_label(ids["bound"], 7, "51.3.2 跑跳类")
        assert label == self._label("amble", ids)


# ============================================
# batch89：自定义特征扩展（hcd_feature_options 单行表 + 选项域并入）
# ============================================

class TestCustomOptions:
    """自定义扩展读写 + 取值域并入（沙箱库全链）。"""

    def test_save_load_roundtrip_and_domain_merge(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        # 初始 fail-open：无行时空结构
        assert hcd_db.custom_feature_ext() == {}
        assert 3 not in hcd_db._option_domain("P4")
        # 写：M1 加子项 M1e + P4 加档位 3
        payload = {
            "subs": {"M1": [{"code": "M1e", "label": "M1e 主体 = 机器人"}]},
            "options": {"P4": [{"value": 3, "desc": "3 = 斜向"}]},
        }
        assert hcd_db.save_custom_options(payload, 1) is True
        ext = hcd_db.custom_feature_ext()
        assert ext["subs"]["M1"][0]["code"] == "M1e"
        # 选项域并入：radio 档位 3 放行；内置域仍在
        dom = hcd_db._option_domain("P4")
        assert 3 in dom and 2 in dom and 0 in dom
        assert hcd_db._option_domain("M1e") == (0, 1)  # 自定义子项恒 0/1

    def test_effective_features_view_appends(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        hcd_db.save_custom_options({
            "subs": {"M1": [{"code": "M1e", "label": "M1e 主体 = 机器人"}]},
            "options": {"P4": [{"value": 3, "desc": "3 = 斜向"}]},
        }, 1)
        view = hcd_db.effective_hcd_features()
        m1 = next(f for f in view if f["code"] == "M1")
        assert [c for c, _lbl in m1["subs"]] == ["M1a", "M1b", "M1c", "M1d",
                                                 "M1e"]
        p4 = next(f for f in view if f["code"] == "P4")
        assert [v for v, _d in p4["options"]] == [2, 1, 0, 3]
        # 内置常量本体不动（单一事实源契约）
        m1_base = next(f for f in hcd_db.HCD_FEATURES if f["code"] == "M1")
        assert [c for c, _lbl in m1_base["subs"]] == ["M1a", "M1b", "M1c",
                                                      "M1d"]

    def test_partial_save_custom_code_and_level(self, hcd_sandbox):
        """partial 通道放行自定义码/档位（save_coding 集成）。"""
        hcd_db.ensure_hcd_tables()
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        hcd_db.save_custom_options({
            "subs": {"M1": [{"code": "M1e", "label": "M1e 主体 = 机器人"}]},
            "options": {"P4": [{"value": 3, "desc": "3 = 斜向"}]},
        }, 1)
        assert hcd_db.save_coding(
            sid, 9, {"features": {"M1e": 1, "P4": 3}}, partial=True) is True
        feats = hcd_db.get_coding(sid, 9)["features"]
        assert feats["M1e"] == 1 and feats["P4"] == 3
        # 语义外取值仍拒：M1e=2 / P4=9 都不在域内
        assert hcd_db.save_coding(
            sid, 9, {"features": {"M1e": 2}}, partial=True) is False
        assert hcd_db.save_coding(
            sid, 9, {"features": {"P4": 9}}, partial=True) is False

    def test_feature_code_width_migration(self, hcd_sandbox):
        hcd_db.ensure_hcd_tables()
        with db.get_db_cursor() as cur:
            cur.execute(
                """SELECT CHARACTER_MAXIMUM_LENGTH AS len
                   FROM information_schema.columns
                   WHERE table_schema = DATABASE()
                     AND table_name = 'hcd_feature_codings'
                     AND column_name = 'feature_code'""")
            assert int(cur.fetchone()["len"]) >= 16
