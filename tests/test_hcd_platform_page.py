"""hcd_platform_page 页面级横切契约测试（src/hcd_platform_page.py）。

只测**纯逻辑件**（渲染函数不走 AppTest）：
  * ``_gate`` —— 全部 tab 交互操作共用的角色闸门包装（require_role_interactive
    的 PermissionError → st.error 转译契约；四条路径：通过/未登录/角色不符/
    空 allowed fail-closed）；
  * ``_matrix_fingerprint`` —— 母图式缓存键的指纹契约（确定性/取值敏感性/
    成员序敏感性——缓存键由调用方 run_id 前缀 + 上游排序兜底，序敏感是
    现行契约，锚定以防无意变更）。

无数据库依赖（闸门纯会话计算 + 指纹纯哈希），裸模块导入即测。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import hcd_db, hcd_platform_page  # noqa: E402


def _matrix(members_spec):
    """测试矩阵构造：members_spec = [(sense_id, {code: value}), ...]。"""
    return {"members": [{"sense_id": sid, "features": dict(feats)}
                        for sid, feats in members_spec]}


class TestGate:
    """角色闸门包装：require_role_interactive 异常 → st.error → None。"""

    def test_pass_returns_actor_for_audit(self, monkeypatch):
        # 通过：返回传入的会话用户 dict（调用方取 user id 落审计）
        user = {"id": 7, "username": "tester", "role": "admin"}
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: user)
        assert hcd_platform_page._gate({"sys_admin"}, "测试动作") is user

    def test_not_logged_in_rejected(self, monkeypatch):
        # 未登录（actor=None）：交互面语义直接拒绝，不读会话兜底
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: None)
        assert hcd_platform_page._gate({"sys_admin"}, "测试动作") is None

    def test_role_mismatch_rejected(self, monkeypatch):
        # 角色不满足：viewer 无 sys_admin → None（不抛，转 st.error）
        user = {"id": 7, "username": "tester", "role": "viewer"}
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: user)
        assert hcd_platform_page._gate({"sys_admin"}, "测试动作") is None

    def test_empty_allowed_fail_closed(self, monkeypatch):
        # 空 allowed：即使 admin 也拒绝（require_role fail-closed 契约透传）
        user = {"id": 7, "username": "tester", "role": "admin"}
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: user)
        assert hcd_platform_page._gate(set(), "测试动作") is None


class TestMatrixFingerprint:
    """母图式缓存键指纹：确定性 + 取值敏感 + 成员序敏感（现行契约）。"""

    def test_deterministic_16hex(self):
        m = _matrix([(1, {"P1": 1, "M2": 0}), (2, {"P1": 2, "M2": 1})])
        fp1 = hcd_platform_page._matrix_fingerprint(m)
        fp2 = hcd_platform_page._matrix_fingerprint(m)
        assert fp1 == fp2 and len(fp1) == 16
        int(fp1, 16)  # 十六进制可解析

    def test_feature_value_change_changes_fp(self):
        m1 = _matrix([(1, {"P1": 1}), (2, {"P1": 1})])
        m2 = _matrix([(1, {"P1": 2}), (2, {"P1": 1})])
        assert hcd_platform_page._matrix_fingerprint(m1) != \
            hcd_platform_page._matrix_fingerprint(m2)

    def test_member_order_changes_fp(self):
        # 序敏感是现行契约（缓存键防的是「内容变了键没变」；成员序由上游
        # load_hcd_matrix 排序保证稳定——若未来改成序不敏感须显式改契约）
        m1 = _matrix([(1, {"P1": 1}), (2, {"P1": 1})])
        m2 = _matrix([(2, {"P1": 1}), (1, {"P1": 1})])
        assert hcd_platform_page._matrix_fingerprint(m1) != \
            hcd_platform_page._matrix_fingerprint(m2)

    def test_features_none_treated_as_empty(self):
        # features=None（DB NULL 行）不炸、与空 dict 同指纹
        m_none = {"members": [{"sense_id": 1, "features": None}]}
        m_empty = {"members": [{"sense_id": 1, "features": {}}]}
        assert hcd_platform_page._matrix_fingerprint(m_none) == \
            hcd_platform_page._matrix_fingerprint(m_empty)


@pytest.mark.parametrize("name", ["_render_placeholder"])
def test_dead_placeholder_removed(name):
    """batch74 清理：七步全建后 scaffold 占位渲染器已删（防复活哨兵）。"""
    assert not hasattr(hcd_platform_page, name)


class TestDummyWriteValue:
    """H3 哑变量写入裁定（batch75）：未判读的 0 不进 α/矩阵。"""

    def test_checked_writes_one(self):
        assert hcd_platform_page._dummy_write_value(True, False) == 1
        assert hcd_platform_page._dummy_write_value(True, True) == 1

    def test_uncoded_group_unchecked_skips(self):
        # 全组从未自编码：未勾=未判读 → None（不写入）
        assert hcd_platform_page._dummy_write_value(False, False) is None

    def test_coded_group_unchecked_writes_zero(self):
        # 组内曾自编码：未勾=显式裁定/纠偏 0（可撤销此前勾选）
        assert hcd_platform_page._dummy_write_value(False, True) == 0


class TestTab2RenderSmoke:
    """batch84 ② 渲染冒烟（AppTest + 沙箱库进程内同源——池/用户/清单全链
    只读渲染，不点任何写按钮；不依赖业务库与 3306/3307 环境差异）。"""

    # 沙箱名受 3307 授权清单约束（逐库名授权）——复用 hcd 沙箱既有授权名
    SMOKE_DB = "web_word_hcd_test"

    def test_interactive_checklist_renders(self, monkeypatch):
        import pymysql

        from src import mysql_db as db
        from src.users_db import (_DEFAULT_ADMIN_PASSWORD,  # noqa: E402
                                  _DEFAULT_ADMIN_USERNAME,
                                  ensure_user_tables, verify_login_full)
        try:
            conn = pymysql.connect(
                host=db.MYSQL_HOST, port=db.MYSQL_PORT,
                user=db.MYSQL_USER, password=db.MYSQL_PASSWORD,
                charset=db.MYSQL_CHARSET,
                cursorclass=pymysql.cursors.DictCursor, connect_timeout=3,
                autocommit=True)
            cur = conn.cursor()
            cur.execute(f"DROP DATABASE IF EXISTS {self.SMOKE_DB}")
            cur.execute(f"CREATE DATABASE {self.SMOKE_DB} CHARACTER SET "
                        f"utf8mb4 COLLATE utf8mb4_unicode_ci")
        except pymysql.err.OperationalError as e:
            pytest.skip(f"MySQL 不可用，跳过 AppTest 渲染冒烟: {e}")
        try:
            monkeypatch.setattr(db, "MYSQL_DATABASE", self.SMOKE_DB)
            monkeypatch.setattr(hcd_db, "_TABLES_ENSURED", False)
            hcd_db.ensure_hcd_tables()
            ensure_user_tables()
            hcd_db.upsert_senses([
                {"verb": "amble", "sense_index": "1", "sense_label": "缓行义",
                 "levin_class": "51.3.2 跑跳类", "definition": "def",
                 "example": "ex", "status": "保留", "reject_reason": None},
                {"verb": "walk", "sense_index": "1", "sense_label": "步行义",
                 "levin_class": "51.3.2 跑跳类", "definition": "def",
                 "example": "ex", "status": "保留", "reject_reason": None}])
            admin = verify_login_full(_DEFAULT_ADMIN_USERNAME,
                                      _DEFAULT_ADMIN_PASSWORD)
            if admin is None:
                pytest.skip("内置管理员不可用（口令已改）")
            from tests.helpers import _new_at
            at = _new_at()
            at.session_state["user"] = admin
            at.session_state["page"] = "hcd"
            at.run()
            assert not at.exception, at.exception
            # ② 清单筛选 radio 带数量（batch84 ①）与三态范围 radio
            # （batch84 ②）随脚本执行渲染（AppTest 无 data_editor 元素
            # 类型——交互列以 clear_coding 沙箱锚 + 浏览器 E2E 兜底）
            radio_labels = " | ".join(str(r.value) for r in at.radio)
            assert "全部（2）" in radio_labels  # 清单筛选带数量（选中档）
            assert "仅看本人未标" in radio_labels  # 三态范围默认档
            # 未选中档在 radio.options（AppTest value 只含选中项）
            opts = [str(o) for r in at.radio
                    for o in (getattr(r, "options", None) or [])]
            joined = radio_labels + " | " + " | ".join(opts)
            assert "仅已标注（0）" in joined
            assert "仅未标注（2）" in joined
        finally:
            conn.cursor().execute(f"DROP DATABASE IF EXISTS {self.SMOKE_DB}")
            conn.close()
