"""session_db 会话持久化测试（src/session_db.py）—— 沙箱库 + 纯函数两层。

batch64「记住我」的服务端会话层：token 明文只回一次、库里仅 SHA-256 hash、
resolve 只认未过期未撤销、revoke 幂等、改密轮换 revoke_all、GC 清过期。

沙箱库 web_word_session_test（test_users_db 同手法：monkeypatch
db.MYSQL_DATABASE，池按键隔离，跑完 DROP）；无库环境 skip，CI 全绿。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.mysql_db as db  # noqa: E402
from src import session_db  # noqa: E402

TEST_DB = "web_word_session_test"
# 滑动续期锚用：TTL 一半（剩余恰低于阈值 → 触发顺延）
SESSION_HALF_DAYS = session_db.SESSION_TTL_DAYS // 2


@pytest.fixture
def session_sandbox(monkeypatch):
    """建空沙箱库并让 mysql_db 指向它（跑完 DROP；ensure 哨兵按沙箱重置）。"""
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
        pytest.skip(f"MySQL 不可用或账号无建库权限，跳过 session 集成测试: {e}")
    finally:
        if conn is not None:
            conn.close()

    monkeypatch.setattr(db, "MYSQL_DATABASE", TEST_DB)
    # ensure 哨兵按沙箱重置（同 test_hcd_db：切库后哨兵不清会导致缺表）
    monkeypatch.setattr(session_db, "_TABLES_ENSURED", False)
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


class TestSessionLifecycle:
    """建会话 → 解析 → 撤销 / 过期 / 轮换 / GC 全生命周期。"""

    def test_create_resolve_roundtrip(self, session_sandbox):
        assert session_db.ensure_session_table() is True
        token = session_db.create_session(7)
        assert token, "create_session 必须返回明文 token（仅此一次）"
        # token 明文不入库：库里查不到明文串
        with db.get_db_cursor() as cur:
            cur.execute("SELECT token_hash FROM user_sessions")
            hashes = [r["token_hash"] for r in cur.fetchall()]
        assert all(token != h for h in hashes)
        assert len(hashes[0]) == 64  # sha256 十六进制
        assert session_db.resolve_session(token) == 7
        # 假 token / 空 token 一律 None
        assert session_db.resolve_session("forged-token") is None
        assert session_db.resolve_session("") is None
        assert session_db.resolve_session(None) is None  # type: ignore[arg-type]

    def test_unique_tokens(self, session_sandbox):
        session_db.ensure_session_table()
        tokens = {session_db.create_session(7) for _ in range(5)}
        assert len(tokens) == 5 and None not in tokens

    def test_revoke_blocks_resolve(self, session_sandbox):
        session_db.ensure_session_table()
        token = session_db.create_session(7)
        assert session_db.resolve_session(token) == 7
        assert session_db.revoke_session(token) is True
        assert session_db.resolve_session(token) is None
        # 幂等：重复撤销仍 True（登出双清安全口径）
        assert session_db.revoke_session(token) is True

    def test_expired_token_not_resolvable(self, session_sandbox):
        session_db.ensure_session_table()
        # 负 TTL → expires_at 在过去
        token = session_db.create_session(7, days=-1)
        assert token is not None
        assert session_db.resolve_session(token) is None

    def test_revoke_all_for_user(self, session_sandbox):
        session_db.ensure_session_table()
        tokens = [session_db.create_session(7) for _ in range(3)]
        other = session_db.create_session(8)
        assert session_db.revoke_all_for_user(7) == 3
        assert all(session_db.resolve_session(t) is None for t in tokens)
        assert session_db.resolve_session(other) == 8  # 其他用户不受影响
        assert session_db.revoke_all_for_user(0) == 0   # 非法 id 拒绝

    def test_purge_expired(self, session_sandbox):
        session_db.ensure_session_table()
        token = session_db.create_session(7)
        # 直接 INSERT 过期行（create_session 自带 GC，负 TTL 行会被自己的
        # 创建流程即时清掉——绕开它才能测 purge 本体）
        with db.get_db_cursor() as cur:
            cur.execute(
                "INSERT INTO user_sessions (user_id, token_hash, expires_at) "
                "VALUES (7, SHA2('expired-row', 256), NOW() - INTERVAL 1 DAY)"
            )
            cur.execute(
                "INSERT INTO user_sessions (user_id, token_hash, expires_at) "
                "VALUES (8, SHA2('revoked', 256), NOW() + INTERVAL 1 DAY)"
            )
            cur.execute(
                "UPDATE user_sessions SET revoked_at = NOW() - INTERVAL 10 DAY "
                "WHERE token_hash = SHA2('revoked', 256)"
            )
        # 清 1 过期 + 1 撤销超 7 天；有效会话留下
        assert session_db.purge_expired() >= 2
        assert session_db.resolve_session(token) == 7

    def test_sliding_renewal_extends_expiry(self, session_sandbox):
        """剩余 < TTL/2 的活会话在 resolve 时顺延一个 TTL（滑动续期）。"""
        session_db.ensure_session_table()
        token = session_db.create_session(7, days=5)  # 剩余 5 天 < 15 天半程
        with db.get_db_cursor() as cur:
            cur.execute(
                "SELECT expires_at FROM user_sessions WHERE user_id=7")
            before = cur.fetchone()["expires_at"]
        assert session_db.resolve_session(token) == 7
        with db.get_db_cursor() as cur:
            cur.execute(
                "SELECT expires_at FROM user_sessions WHERE user_id=7")
            after = cur.fetchone()["expires_at"]
        assert after > before, "resolve 应顺延临期会话"
        # 新签会话（剩余 ≥ TTL/2）resolve 不动 expires_at
        token_fresh = session_db.create_session(8, days=30)
        with db.get_db_cursor() as cur:
            cur.execute("SELECT expires_at FROM user_sessions WHERE user_id=8")
            b8 = cur.fetchone()["expires_at"]
        assert session_db.resolve_session(token_fresh) == 8
        with db.get_db_cursor() as cur:
            cur.execute("SELECT expires_at FROM user_sessions WHERE user_id=8")
            a8 = cur.fetchone()["expires_at"]
        assert a8 == b8

    def test_revoke_all_except_current(self, session_sandbox):
        """「登出其他设备」：except_token 保留本机会话，其余全撤。"""
        session_db.ensure_session_table()
        keep = session_db.create_session(7)
        other1 = session_db.create_session(7)
        other2 = session_db.create_session(7)
        assert session_db.revoke_all_for_user(7, except_token=keep) == 2
        assert session_db.resolve_session(keep) == 7
        assert session_db.resolve_session(other1) is None
        assert session_db.resolve_session(other2) is None

    def test_invalid_user_id_rejected(self, session_sandbox):
        session_db.ensure_session_table()
        assert session_db.create_session(0) is None
        assert session_db.create_session(-1) is None
        assert session_db.create_session(None) is None  # type: ignore[arg-type]


class TestFailOpen:
    """降级纪律：表未建/库不可用一律安全默认，不阻断登录主链。"""

    def test_reads_fail_open(self, session_sandbox, monkeypatch):
        def _boom(*a, **k):
            raise RuntimeError("db unavailable")
        monkeypatch.setattr(session_db, "get_db_cursor", _boom)
        assert session_db.resolve_session("t") is None
        assert session_db.purge_expired() == 0
        assert session_db.revoke_all_for_user(7) == 0

    def test_writes_fail_open(self, session_sandbox, monkeypatch):
        def _boom(*a, **k):
            raise RuntimeError("db unavailable")
        monkeypatch.setattr(session_db, "get_db_cursor", _boom)
        assert session_db.create_session(7) is None
        assert session_db.revoke_session("t") is False
        # 表未建时（哨兵重置 + 直连坏库）ensure 返回 False 不抛
        monkeypatch.setattr(session_db, "_TABLES_ENSURED", False)
        assert session_db.ensure_session_table() is False


class TestResolveSessionChecked:
    """resolve_session_checked 双态契约（batch75 A3）：区分「确认无效」与
    「库不可用」——恢复链据此只对前者落闩/审计，后者静默跳轮重试。"""

    def test_valid_token_returns_id_and_db_ok(self, session_sandbox):
        session_db.ensure_session_table()
        token = session_db.create_session(7)
        assert session_db.resolve_session_checked(token) == (7, True)

    def test_invalid_token_confirmed(self, session_sandbox):
        # 假 token / 过期 / 已撤销：db_ok=True（确认无效，可落闩+审计）
        session_db.ensure_session_table()
        assert session_db.resolve_session_checked("forged-token") == (None, True)
        tok = session_db.create_session(7, days=-1)  # 过期
        assert session_db.resolve_session_checked(tok) == (None, True)
        tok2 = session_db.create_session(7)
        session_db.revoke_session(tok2)
        assert session_db.resolve_session_checked(tok2) == (None, True)

    def test_empty_token_confirmed_invalid(self, session_sandbox):
        # 空 token 不触库即确认无效（None, True）
        assert session_db.resolve_session_checked("") == (None, True)
        assert session_db.resolve_session_checked(None) == (None, True)

    def test_db_unavailable_returns_db_ok_false(self, session_sandbox, monkeypatch):
        # 库不可用：(None, False)——恢复链不落闩不审计，下一轮重试
        session_db.ensure_session_table()
        token = session_db.create_session(7)

        def _boom(*a, **k):
            raise RuntimeError("db down")

        monkeypatch.setattr(session_db, "get_db_cursor", _boom)
        assert session_db.resolve_session_checked(token) == (None, False)

    def test_sliding_parity_with_resolve(self, session_sandbox):
        # 滑动续期与 resolve_session 同源：临期会话经 checked 解析后 expires_at
        # 同样顺延（与既有 test_sliding_renewal_extends_expiry 同款 SQL 时钟口径）
        session_db.ensure_session_table()
        token = session_db.create_session(7, days=SESSION_HALF_DAYS)
        with db.get_db_cursor() as cur:
            cur.execute("SELECT expires_at FROM user_sessions WHERE token_hash=%s",
                        (session_db._hash_token(token),))
            before = cur.fetchone()["expires_at"]
        uid, ok = session_db.resolve_session_checked(token)
        assert (uid, ok) == (7, True)
        with db.get_db_cursor() as cur:
            cur.execute("SELECT expires_at FROM user_sessions WHERE token_hash=%s",
                        (session_db._hash_token(token),))
            after = cur.fetchone()["expires_at"]
        assert after > before  # 剩余 < TTL/2 → 顺延一个 TTL
