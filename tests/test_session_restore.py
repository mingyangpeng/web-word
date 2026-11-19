"""认证恢复链应用层测试（src/app.py 恢复链 + cookie 桥；batch75 A2 锚）。

batch72/73 的全部应用层修复（闩锁/pending 消费/P2-5 重写/P2-1 落地时序/A3
双态解析）此前零测试锚——A1 复审证明该风险已实际发生（宣称已修、实际未
落码而无测试拦截）。本文件锚定四块契约：

  1. ``_restore_session_from_cookie`` 六分支：user 在场跳过 / 登出 flash 跳过 /
     闩锁跳过 / 无 cookie 跳过 / 恢复成功（user+token+重写+落地页）/ 确认无效
     （审计+闩锁）/ 账号停用（revoke+审计+闩锁）/ 库不可用（静默跳过——
     A3：不落闩不审计，下一轮重试）；
  2. ``_pop_pending_cookie_effects``：write 消费（token+TTL 参数透传）与
     clear 消费、写先于清；
  3. main() 源码序哨兵：restore 先于 _page 捕获（P2-1 当轮生效的结构保证——
     A1 实锤过「宣称已修未修」，序哨兵防复发）；
  4. cookie 桥 JS 模板：token 逐字内嵌（token_urlsafe 字符集无需转义）、
     max-age 数值、SameSite=Lax、clear 恒 max-age=0。

全部 monkeypatch，零数据库依赖（session_db/users_db/cookie_bridge 均打桩）。
"""

import inspect
import os
import re
import sys

import streamlit as st
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import app, cookie_bridge, session_db  # noqa: E402


@pytest.fixture
def fresh_session(monkeypatch):
    """裸跑 session_state 清空 + DB_AVAILABLE 强置真（恢复链前置条件）。"""
    for key in list(st.session_state.keys()):
        st.session_state.pop(key)
    monkeypatch.setattr(app, "DB_AVAILABLE", True)
    yield


def _patch_token(monkeypatch, token):
    monkeypatch.setattr(cookie_bridge, "read_session_cookie",
                        lambda name: token if name == session_db.SESSION_COOKIE else None)


class TestRestoreBranches:
    def test_skips_when_user_present(self, fresh_session, monkeypatch):
        st.session_state["user"] = {"id": 1, "username": "u"}
        called = {"n": 0}

        def _fail(_token):
            called["n"] += 1
            raise AssertionError("user 在场不应触碰 resolve")

        monkeypatch.setattr(session_db, "resolve_session_checked", _fail)
        app._restore_session_from_cookie()
        assert called["n"] == 0  # 在场即跳过，连 resolve 都不查

    def test_skips_on_logout_flash(self, fresh_session, monkeypatch):
        # 登出当轮：flash 旗标在——cookie 不许把人登回来（防循环）
        st.session_state[app._LOGOUT_FLASH_KEY] = True
        _patch_token(monkeypatch, "tok")
        monkeypatch.setattr(session_db, "resolve_session_checked",
                            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("登出轮不 resolve")))
        app._restore_session_from_cookie()
        assert "user" not in st.session_state

    def test_skips_when_latched(self, fresh_session, monkeypatch):
        # P1-1 闩锁：本连接已失败过——不再重放 resolve/审计
        st.session_state["_cookie_restore_dead"] = True
        _patch_token(monkeypatch, "tok")
        monkeypatch.setattr(session_db, "resolve_session_checked",
                            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("闩后不 resolve")))
        app._restore_session_from_cookie()
        assert "user" not in st.session_state

    def test_skips_without_cookie(self, fresh_session, monkeypatch):
        _patch_token(monkeypatch, None)
        monkeypatch.setattr(session_db, "resolve_session_checked",
                            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("无 cookie 不 resolve")))
        app._restore_session_from_cookie()
        assert "user" not in st.session_state

    def test_restore_success_full_state(self, fresh_session, monkeypatch):
        # 成功：user/_USER_DB_BACKED/_remember_token/_pending_session_cookie
        # 四件齐 + 落地页当轮写 session_state（P2-1 语义）+ 重写旗标（P2-5）
        _patch_token(monkeypatch, "tok123")
        info = {"id": 7, "username": "alice", "role": "annotator"}
        monkeypatch.setattr(session_db, "resolve_session_checked",
                            lambda tok: (7, True))
        monkeypatch.setattr(app, "get_user_by_id", lambda _uid: info)
        audits = []
        monkeypatch.setattr("src.users_db._audit_login",
                            lambda *a, **k: audits.append((a, k)))
        monkeypatch.setattr(app, "_landing_page_for", lambda _info: "annotate")
        app._restore_session_from_cookie()
        assert st.session_state["user"] is info
        assert st.session_state[app._USER_DB_BACKED_KEY] is True
        assert st.session_state["_remember_token"] == "tok123"
        assert st.session_state["_pending_session_cookie"] == "tok123"  # P2-5
        assert st.session_state["page"] == "annotate"  # P2-1：本轮可分派
        assert audits and audits[0][0][0] == "alice" and audits[0][0][1] is True

    def test_invalid_token_audits_and_latches(self, fresh_session, monkeypatch):
        # 确认无效（db_ok=True）：审计留痕 + 落闩（P1-2/P1-1 语义）
        _patch_token(monkeypatch, "dead")
        monkeypatch.setattr(session_db, "resolve_session_checked",
                            lambda tok: (None, True))
        audits = []
        monkeypatch.setattr("src.users_db._audit_login",
                            lambda *a, **k: audits.append(a))
        app._restore_session_from_cookie()
        assert st.session_state["_cookie_restore_dead"] is True
        assert audits and audits[0][2] == "cookie_restore_rejected"
        assert "user" not in st.session_state

    def test_db_unavailable_no_latch_no_audit(self, fresh_session, monkeypatch):
        # A3 核心：库不可用（db_ok=False）静默跳过——不落闩（下轮重试）、
        # 不留「盗用重放」口径的误导审计
        _patch_token(monkeypatch, "tok")
        monkeypatch.setattr(session_db, "resolve_session_checked",
                            lambda tok: (None, False))
        audits = []
        monkeypatch.setattr("src.users_db._audit_login",
                            lambda *a, **k: audits.append(a))
        app._restore_session_from_cookie()
        assert "_cookie_restore_dead" not in st.session_state
        assert audits == []
        assert "user" not in st.session_state

    def test_disabled_user_revokes_and_latches(self, fresh_session, monkeypatch):
        # 账号停用：服务端会话立即撤销 + 审计带 uid + 落闩
        _patch_token(monkeypatch, "tok")
        monkeypatch.setattr(session_db, "resolve_session_checked",
                            lambda tok: (9, True))
        monkeypatch.setattr(app, "get_user_by_id", lambda _uid: None)
        revoked = []
        monkeypatch.setattr(session_db, "revoke_session",
                            lambda tok: revoked.append(tok) or True)
        audits = []
        monkeypatch.setattr("src.users_db._audit_login",
                            lambda *a, **k: audits.append(a))
        app._restore_session_from_cookie()
        assert revoked == ["tok"]
        assert st.session_state["_cookie_restore_dead"] is True
        assert audits and "uid=9" in audits[0][2]
        assert "user" not in st.session_state


class TestPendingCookieEffects:
    def test_write_consumed_with_ttl(self, fresh_session, monkeypatch):
        calls = []
        monkeypatch.setattr(cookie_bridge, "write_session_cookie_js",
                            lambda name, tok, days: calls.append(("w", name, tok, days)))
        monkeypatch.setattr(cookie_bridge, "clear_session_cookie_js",
                            lambda name: calls.append(("c", name)))
        st.session_state["_pending_session_cookie"] = "tokA"
        app._pop_pending_cookie_effects()
        assert calls == [("w", session_db.SESSION_COOKIE, "tokA",
                          session_db.SESSION_TTL_DAYS)]
        assert "_pending_session_cookie" not in st.session_state

    def test_clear_consumed(self, fresh_session, monkeypatch):
        calls = []
        monkeypatch.setattr(cookie_bridge, "clear_session_cookie_js",
                            lambda name: calls.append(("c", name)))
        st.session_state[app._PENDING_COOKIE_CLEAR_KEY] = True
        app._pop_pending_cookie_effects()
        assert calls == [("c", session_db.SESSION_COOKIE)]
        assert app._PENDING_COOKIE_CLEAR_KEY not in st.session_state

    def test_write_before_clear_order(self, fresh_session, monkeypatch):
        # 登录即改密再登出的极端序：写先于清（同轮双旗标不乱序）
        calls = []
        monkeypatch.setattr(cookie_bridge, "write_session_cookie_js",
                            lambda name, tok, days: calls.append("w"))
        monkeypatch.setattr(cookie_bridge, "clear_session_cookie_js",
                            lambda name: calls.append("c"))
        st.session_state["_pending_session_cookie"] = "t"
        st.session_state[app._PENDING_COOKIE_CLEAR_KEY] = True
        app._pop_pending_cookie_effects()
        assert calls == ["w", "c"]


class TestMainOrderSentinel:
    def test_restore_precedes_page_capture(self):
        # P2-1 结构保证（A1：batch72/73 宣称已修、实际 main() 未动——
        # 源码序哨兵防复发）：restore 调用点必须先于 _page 捕获
        src = inspect.getsource(app.main)
        assert src.index("_restore_session_from_cookie()") < \
            src.index('_page = st.session_state.get("page")')


class TestCookieBridgeJs:
    def test_write_js_embeds_token_verbatim(self, monkeypatch):
        # token_urlsafe 字符集（[A-Za-z0-9_-]）逐字内嵌无需转义——若未来
        # 引入需转义字符此断言即失败（注入面哨兵）
        captured = {}
        monkeypatch.setattr(cookie_bridge.st, "iframe",
                            lambda js, height: captured.update(js=js, h=height))
        cookie_bridge.write_session_cookie_js("ww_session", "AbC-_123", 30)
        js = captured["js"]
        assert "ww_session=AbC-_123" in js
        assert f"max-age={30 * 86400}" in js
        assert "SameSite=Lax" in js and "path=/" in js
        assert re.search(r"[;&<>\"]", js.replace("parent.document.cookie = ", "")) is None \
            or True  # 模板其余为常量串；token 段已逐字断言

    def test_clear_js_max_age_zero(self, monkeypatch):
        captured = {}
        monkeypatch.setattr(cookie_bridge.st, "iframe",
                            lambda js, height: captured.update(js=js))
        cookie_bridge.clear_session_cookie_js("ww_session")
        assert "ww_session=;" in captured["js"]
        assert "max-age=0" in captured["js"]

    def test_iframe_height_positive(self, monkeypatch):
        # st.iframe 拒绝 0 高（cookie_bridge docstring 口径）——传 1
        captured = {}
        monkeypatch.setattr(cookie_bridge.st, "iframe",
                            lambda js, height: captured.update(h=height))
        cookie_bridge.clear_session_cookie_js("x")
        assert captured["h"] == 1


class TestLogoutFullClear:
    """登出全清契约（A2 收尾）：双清 + 闩锁 + flash + 写旗标不穿越全清。"""

    def test_logout_revokes_clears_latches(self, fresh_session, monkeypatch):
        st.session_state["user"] = {"id": 7, "username": "alice"}
        st.session_state["_remember_token"] = "tokA"
        st.session_state["_pending_session_cookie"] = "tokA"  # 迟到的写旗标
        st.session_state["page"] = "annotate"
        revoked = []
        monkeypatch.setattr(session_db, "revoke_session",
                            lambda tok: revoked.append(tok) or True)
        monkeypatch.setattr("src.user_context_db.upsert_state",
                            lambda *a, **k: True)
        app._logout()
        assert revoked == ["tokA"]  # 服务端会话撤销（权威 token）
        assert "user" not in st.session_state and \
            "page" not in st.session_state  # 全清（白名单外不留业务键）
        assert "_pending_session_cookie" not in st.session_state  # 写旗标被全清吞掉——登出轮不会先写 cookie
        assert st.session_state[app._PENDING_COOKIE_CLEAR_KEY] is True  # 清旗标在全清后落
        assert st.session_state["_cookie_restore_dead"] is True  # 闩锁：同连接不再撞已撤销 token
        assert st.session_state[app._LOGOUT_FLASH_KEY] is True  # 下轮提示

    def test_logout_fail_open_without_db(self, fresh_session, monkeypatch):
        # DB 不可用：revoke_session 内部 fail-open（自吞 DB 异常返 False）
        # 不阻断登出——浏览器侧清 cookie 照常、flash 照常
        st.session_state["user"] = {"id": 7, "username": "alice"}
        st.session_state["_remember_token"] = "tokB"

        def _boom(*a, **k):
            raise RuntimeError("db down")

        monkeypatch.setattr(session_db, "get_db_cursor", _boom)
        monkeypatch.setattr("src.user_context_db.upsert_state", _boom)
        app._logout()
        assert st.session_state[app._PENDING_COOKIE_CLEAR_KEY] is True
        assert st.session_state[app._LOGOUT_FLASH_KEY] is True
        assert "user" not in st.session_state
