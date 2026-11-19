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

from src import hcd_platform_page  # noqa: E402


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
