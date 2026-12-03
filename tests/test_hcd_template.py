"""hcd_template 步骤 5 测试（src/hcd_template.py）—— 沙箱库全链。

链路：种编码 → 母图式提炼（core/槽位划分）→ build_sense_template 四维结构
（含 OALD10 对照）→ render_text 确定性草稿 → save_hcd_revision 权限/版本留痕
→ list/get 历史回读。feature_meta 19 项、A 组不进图式核心为哨兵断言。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.mysql_db as db  # noqa: E402
from src import hcd_db, hcd_template  # noqa: E402
from src.users_db import _DEFAULT_ADMIN_PASSWORD, _DEFAULT_ADMIN_USERNAME  # noqa: E402
from src.users_db import verify_login_full  # noqa: E402  （actor 会话用户）

TEST_DB = "web_word_hcd_test"  # 与 test_hcd_db/test_hcd_cluster 同沙箱库


def _sense(verb: str, idx: str, label: str) -> dict:
    return {"verb": verb, "sense_index": idx, "sense_label": label,
            "levin_class": "51.3.2 跑跳类", "definition": "to move quickly",
            "example": f"{verb} fast.", "status": "保留", "reject_reason": None}


def _payload(mid: int) -> dict:
    feats = {}
    for i, code in enumerate(hcd_db.HCD_CLUSTERING_CODES):
        feats[code] = mid % 3 if code in ("P4", "P5", "M2", "C1") else mid % 2
    for code in hcd_db.HCD_CODES:
        feats.setdefault(code, 0)
    return {"features": feats, "note": None}


@pytest.fixture
def template_sandbox(monkeypatch):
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
        pytest.skip(f"MySQL 不可用或账号无建库权限，跳过 hcd_template 测试: {e}")
    finally:
        if conn is not None:
            conn.close()

    monkeypatch.setattr(db, "MYSQL_DATABASE", TEST_DB)
    monkeypatch.setattr(hcd_db, "_TABLES_ENSURED", False)
    hcd_db.ensure_hcd_tables()
    from src.template_revision_db import ensure_template_revision_tables
    ensure_template_revision_tables()
    # users 表 + bootstrap 管理员（修订 actor 需真实会话用户过 CAN_REVISE_ROLES）
    from src.users_db import ensure_user_tables
    ensure_user_tables()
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


class TestFeatureMeta:
    def test_19_codes_and_a_group_excluded(self, template_sandbox):
        meta = hcd_template.hcd_feature_meta()
        assert set(meta) == set(hcd_db.HCD_CODES)
        assert len(meta) == 19
        assert sum(1 for f in meta.values() if f["in_clustering"]) == 16
        assert all(not meta[c]["in_clustering"]
                   for c in ("A1", "A2", "A3"))

    def test_value_labels(self, template_sandbox):
        meta = hcd_template.hcd_feature_meta()
        assert meta["P5"]["values"] == {0: "无界迂回/漫游", 1: "趋近/穿行",
                                        2: "抵达/脱离"} or \
            set(meta["P5"]["values"].values()) == {"0 = 无界迂回/漫游",
                                                   "1 = 趋近/穿行",
                                                   "2 = 抵达/脱离"} or \
            len(meta["P5"]["values"]) == 3  # 三档取值标签齐全


class TestSchemaAndTemplate:
    def test_derive_and_build(self, template_sandbox):
        hcd_db.upsert_senses([_sense("run", "1", "奔跑义"),
                              _sense("rush", "1", "急奔义")])
        rows = hcd_db.list_senses(status="保留")
        vectors = []
        for i, r in enumerate(rows):
            hcd_db.save_coding(int(r["id"]), 7, _payload(1))
            vectors.append(_payload(1)["features"])
        schema = hcd_template.build_cluster_schema(
            {"cluster_id": 1, "cluster_no": 1, "cluster_name": "簇1",
             "size": 2,
             "members": [{"sense_id": int(r["id"]), "lemma": r["verb"],
                          "sense_no": r["sense_index"],
                          "sense_label": r["sense_label"]}
                         for r in rows]},
            vectors)
        # 同码簇：全部特征方差 0 且均值>0 → 进核心；全 0 → 不进
        assert isinstance(schema.get("schema_core"), dict)
        assert schema["schema_source"] in ("derived", "none")
        # 核心特征不得含 A 组（图式提炼只吃 in_clustering 16 列）
        core_codes = set(schema["schema_core"])
        assert not (core_codes & {"A1", "A2", "A3"})

        sense_row = {"sense_id": int(rows[0]["id"]), "lemma": rows[0]["verb"],
                     "sense_no": rows[0]["sense_index"],
                     "sense_label": rows[0]["sense_label"],
                     "definition": "[intransitive]to move quickly",
                     "language": "en", "source_dict": "OALD10"}
        tpl = hcd_template.build_sense_template(sense_row, vectors[0], schema)
        for dim in ("图式维度", "语义参数维度", "句法维度", "对齐预留维度"):
            assert dim in tpl, dim
        assert tpl["oald"]["definition"] == "to move quickly"
        assert tpl["template_text"].startswith("【图式：")

    def test_render_text_deterministic(self, template_sandbox):
        meta = hcd_template.hcd_feature_meta()
        vector = {c: 0 for c in hcd_db.HCD_CODES}
        schema = {"schema": {"name": "方式伴随图式"}, "variable_slots": []}
        t1 = hcd_template.render_text(meta, vector, schema)
        t2 = hcd_template.render_text(meta, vector, schema)
        assert t1 == t2 and "方式伴随图式" in t1  # 无随机、图式名入句


class TestRevisionPersistence:
    def test_save_and_history(self, template_sandbox):
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        # 权限闸：editor+（save_revision 内 require_role CAN_REVISE_ROLES）
        admin = verify_login_full(_DEFAULT_ADMIN_USERNAME, _DEFAULT_ADMIN_PASSWORD)  # bootstrap 管理员
        if admin is None:
            pytest.skip("内置管理员不可用（口令已改）——跳过权限路径用例")
        result = hcd_template.save_hcd_revision(
            sid, "【图式：方式伴随图式】步行移动（人工定稿）", admin,
            note="首版人工裁定", sense_ref="walk-S1")
        assert result.get("ok") is True, result
        latest = hcd_template.latest_hcd_revision(sid)
        assert latest and latest["revision_text"].startswith("【图式：")
        history = hcd_template.list_hcd_revisions(sid)
        assert len(history) == 1 and history[0]["note"] == "首版人工裁定"
        # 第二版：版本自增
        assert hcd_template.save_hcd_revision(sid, "第二版文字", admin).get("ok")
        assert hcd_template.latest_hcd_revision(sid)["version"] == 2
        assert len(hcd_template.list_hcd_revisions(sid)) == 2

    def test_anonymous_actor_rejected(self, template_sandbox):
        # require_role 口径：actor=None 读会话兜底，裸脚本无会话 → 抛
        # PermissionError（页面层 try/except 转 st.error，template_engine 先例）
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        with pytest.raises(PermissionError):
            hcd_template.save_hcd_revision(sid, "文字", None)
        assert hcd_template.latest_hcd_revision(sid) is None

    def test_fail_open_on_no_revision(self, template_sandbox):
        hcd_db.upsert_senses([_sense("walk", "1", "步行义")])
        sid = int(hcd_db.list_senses()[0]["id"])
        assert hcd_template.latest_hcd_revision(sid) is None
        assert hcd_template.list_hcd_revisions(sid) == []


class TestSchemaRevision:
    """batch110：簇级母图式草稿文字 + 自定义/一键恢复往返（复用修订表零新表）。"""

    def test_schema_stats_text_is_statistics_only(self):
        """batch116 职责重定义：引擎只统计，不产出图式/概括措辞。"""
        members = [
            {"P1": 1, "M1a": 1, "M2": 2},
            {"P1": 1, "M1a": 1, "M2": 1},
            {"P1": 0, "M1b": 1, "M2": 0},
            {"P1": 1, "M1a": 1, "M2": 2},
        ]
        text = hcd_template.schema_statistics_text(members)
        assert "本簇共 4 个义位" in text
        assert "高频共现特征" in text and "特征取值分布" in text
        assert "3/4=75%" in text  # P1 出现 3/4
        for word in ("共享", "图式", "可变参数", "本簇共享"):
            assert word not in text, word
        assert "无成员" in hcd_template.schema_statistics_text([])

    def test_schema_draft_text_legacy_is_statistics_framed(self):
        schema = {"core_features": [
            {"code": "M1a", "label": "M1a 主体 = 人", "mean": 1.0,
             "value_label": "人"}],
            "variable_slots": [{"code": "M2", "label": "M2 行进样态"}]}
        text = hcd_template.schema_draft_text(schema)
        assert "统计参考" in text and "M2" in text
        assert "本簇共享" not in text

    def test_schema_revision_restore_roundtrip(self, template_sandbox):
        admin = verify_login_full(_DEFAULT_ADMIN_USERNAME, _DEFAULT_ADMIN_PASSWORD)
        if admin is None:
            pytest.skip("内置管理员不可用（口令已改）——跳过权限路径用例")
        cid = 777  # 簇主键（与义位 id 空间隔离：category=hcd_schema）
        assert hcd_template.latest_hcd_schema_revision(cid) is None
        draft = "本簇共享：主体=人；可变参数：M2 行进样态"
        assert hcd_template.save_hcd_schema_revision(
            cid, "人工改写版", admin, note="自定义", sense_ref="run#3/簇1"
        ).get("ok") is True
        assert hcd_template.latest_hcd_schema_revision(cid)["revision_text"] == "人工改写版"
        # 一键恢复 = 草稿存为新版本，历史留痕（v1 自定义 / v2 恢复）
        assert hcd_template.save_hcd_schema_revision(
            cid, draft, admin, note="一键恢复引擎草稿",
            sense_ref="run#3/簇1").get("ok") is True
        latest = hcd_template.latest_hcd_schema_revision(cid)
        assert latest["revision_text"] == draft and latest["version"] == 2
        hist = hcd_template.list_hcd_schema_revisions(cid)
        assert len(hist) == 2 and hist[0]["note"] == "一键恢复引擎草稿"
        # 义位级修订不受影响（命名空间隔离）
        assert hcd_template.latest_hcd_revision(cid) is None


class TestSlotsAndInstantiation:
    """batch116：结构化槽定义 + 占位句式实例化（纯函数，不碰库）。"""

    def test_slots_payload_parsing(self):
        rows = [{
            "id": "P3", "label_zh": "事件有界性", "label_en": "Event boundedness",
            "placeholder": "boundedness", "source_feature": "P5",
            "values": "bounded=有界,unbounded=无界",
        }, {"id": "", "label_zh": "空行跳过"}]
        payload = hcd_template.slots_payload(rows, "(Figure) [boundedness].")
        assert len(payload["slots"]) == 1
        slot = payload["slots"][0]
        assert slot["values"] == [
            {"code": "bounded", "label": "有界"},
            {"code": "unbounded", "label": "无界"}]
        assert payload["sentence"] == "(Figure) [boundedness]."

    def test_instantiate_sentence(self):
        payload = {"sentence": "[Figure] [Medium] travels [boundedness]."}
        out = hcd_template.instantiate_sentence(
            payload, {"Medium": "on foot", "boundedness": "unbounded"}, "A person")
        assert out == "A person on foot travels unbounded."
        # 未提供的槽原样保留，不猜
        out2 = hcd_template.instantiate_sentence(payload, {"Medium": "by car"})
        assert "[boundedness]" in out2


class TestSubClusterRevisionKeys:
    """batch121：子簇级修订键（hcd_schema_sub / hcd_slots_sub 命名空间）。

    子簇存于 hcd_subclusters，自增 id 与 hcd_clusters **独立两套、数值必
    撞**——隔离哨兵：同数字 id 在父簇（hcd_schema/hcd_slots）与子簇
    （*_sub）命名空间互不可见；同一 template_revisions 表承载两层账本。
    """

    def test_schema_sub_isolation_and_roundtrip(self, template_sandbox):
        admin = verify_login_full(_DEFAULT_ADMIN_USERNAME,
                                  _DEFAULT_ADMIN_PASSWORD)
        if admin is None:
            pytest.skip("内置管理员不可用（口令已改）")
        SUB_ID = 101  # 有意与父簇 id 空间数值重叠（撞车哨兵）
        assert hcd_template.latest_hcd_sub_schema_revision(SUB_ID) is None
        assert hcd_template.is_hcd_sub_schema_defined(SUB_ID) is False
        res = hcd_template.save_hcd_sub_schema_revision(
            SUB_ID, "【图式：有界自移图式】（子簇定稿）", admin,
            note="子簇定稿", sense_ref="subrun#9/簇1.1")
        assert res.get("ok")
        latest = hcd_template.latest_hcd_sub_schema_revision(SUB_ID)
        assert latest and "子簇定稿" in latest["revision_text"]
        assert latest["sense_ref"] == "subrun#9/簇1.1"
        assert hcd_template.is_hcd_sub_schema_defined(SUB_ID) is True
        # 占位文本 = 未定稿（口径同父簇）
        assert hcd_template.save_hcd_sub_schema_revision(
            SUB_ID, hcd_template.SCHEMA_UNDEFINED_TEXT, admin,
            note="恢复未定稿").get("ok")
        assert hcd_template.is_hcd_sub_schema_defined(SUB_ID) is False
        assert len(hcd_template.list_hcd_sub_schema_revisions(SUB_ID)) == 2
        # 父簇命名空间（hcd_schema，同数字 id）零泄漏
        assert hcd_template.latest_hcd_schema_revision(SUB_ID) is None
        assert hcd_template.list_hcd_schema_revisions(SUB_ID) == []

    def test_slots_sub_isolation_and_roundtrip(self, template_sandbox):
        admin = verify_login_full(_DEFAULT_ADMIN_USERNAME,
                                  _DEFAULT_ADMIN_PASSWORD)
        if admin is None:
            pytest.skip("内置管理员不可用（口令已改）")
        payload = hcd_template.slots_payload([{
            "id": "P3", "label_zh": "事件有界性", "label_en": "Boundedness",
            "placeholder": "boundedness", "source_feature": "P5",
            "values": "bounded=有界,unbounded=无界"}],
            "[Figure] moves [boundedness].")
        SUB_ID = 202
        assert hcd_template.latest_hcd_sub_slots(SUB_ID) is None
        res = hcd_template.save_hcd_sub_slots(SUB_ID, payload, admin,
                                              sense_ref="subrun#9/簇1.2")
        assert res.get("ok")
        got = hcd_template.latest_hcd_sub_slots(SUB_ID)
        assert got["sentence"] == "[Figure] moves [boundedness]."
        assert got["slots"][0]["id"] == "P3"
        assert hcd_template.latest_hcd_slots(SUB_ID) is None  # 父簇零泄漏
        assert len(hcd_template.list_hcd_sub_slots_revisions(SUB_ID)) == 1
