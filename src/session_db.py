"""用户会话持久化（batch64「记住我」）—— 不透明随机 token + 服务端会话表。

规范演进：多人标注系统设计规范 §6-5 曾定「MVP 不做 cookie 持久化」
（st.session_state 天性：F5/重开浏览器=新会话，登录态丢失）。batch64 按用户
决策升级为 opt-in「记住登录」——本模块是服务端侧唯一实现点，cookie 的读写
在页面层（src/app.py，同源 iframe JS 桥写、st.context.cookies 读）。

安全口径：
  * token = secrets.token_urlsafe(32)（≥256bit 不透明随机），库里只存
    SHA-256 hash —— 库泄露 ≠ 会话可重放；
  * resolve 只认 ``expires_at > NOW() AND revoked_at IS NULL``；
  * TTL 30 天（SESSION_TTL_DAYS）；登出双清（revoked_at 置位 + 清 cookie），
    防止 cookie 残留 = token 重放；
  * 改密路径调 revoke_all_for_user 轮换全部会话；
  * 全链 fail-open：表未建/库不可用一律返回 None/False，不阻断登录主链
    （cookie 不可用 = 退回旧的「刷新需重登」行为，不是故障）。
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta
from typing import Optional

from src.mysql_db import get_db_cursor

logger = logging.getLogger(__name__)

# cookie 名与 TTL（页面层读写 cookie 时同用这两个常量）
SESSION_COOKIE = "webword_session"
SESSION_TTL_DAYS = 30

_TABLES_ENSURED = False  # 进程级 DDL 哨兵（user_context_db 同机制先例）

SESSION_TABLE_SQL = """CREATE TABLE IF NOT EXISTS user_sessions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL COMMENT 'users.id',
    token_hash CHAR(64) NOT NULL COMMENT 'SHA-256(token_urlsafe(32))——库里不存明文',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    expires_at DATETIME NOT NULL,
    revoked_at DATETIME NULL COMMENT '登出/轮换置位；NULL=有效',
    UNIQUE KEY uq_user_sessions_token (token_hash),
    INDEX idx_user_sessions_user (user_id),
    INDEX idx_user_sessions_expiry (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def ensure_session_table() -> bool:
    """幂等自持建表（登录/恢复路径调用；失败 False 不抛——fail-open）。"""
    global _TABLES_ENSURED
    if _TABLES_ENSURED:
        return True
    try:
        with get_db_cursor() as cursor:
            cursor.execute(SESSION_TABLE_SQL)
        _TABLES_ENSURED = True
        return True
    except Exception as e:
        logger.error(f"ensure_session_table failed: {e}")
        return False


def _hash_token(token: str) -> str:
    """token 明文 → SHA-256 十六进制（64 字符，与 token_hash 列宽一致）。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(user_id: int,
                   days: int = SESSION_TTL_DAYS) -> Optional[str]:
    """为用户创建一条会话，返回**明文 token**（只此一次，库里只有 hash）。

    顺带清理过期会话（限速器 GC 同款挂载点；失败不影响主流程）。
    """
    if not isinstance(user_id, int) or user_id <= 0:
        return None
    try:
        token = secrets.token_urlsafe(32)
        with get_db_cursor() as cursor:
            # expires_at 由 SQL 侧 NOW() 生成（P1-1：Python datetime.now() 在
            # 容器=UTC、MySQL 会话时区=+08:00，两端墙钟错配会提前过期——
            # 统一以 SQL 时钟为单一事实源，负 days 即过去时刻，测试用）
            cursor.execute(
                """INSERT INTO user_sessions (user_id, token_hash, expires_at)
                   VALUES (%s, %s, DATE_ADD(NOW(), INTERVAL %s DAY))""",
                (user_id, _hash_token(token), int(days)),
            )
        purge_expired()
        return token
    except Exception as e:
        logger.error(f"create_session failed: {e}")
        return None


def resolve_session(token: str, sliding: bool = True) -> Optional[int]:
    """token → user_id（只认未过期且未撤销）；无效/失效返回 None。

    滑动续期（sliding=True 默认）：剩余有效期低于 TTL 一半时顺延一个 TTL
    ——活会话不被 30 天硬过期打断，死会话（超 TTL 未活动）自然过期被 GC。
    """
    if not token:
        return None
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT user_id, expires_at FROM user_sessions
                   WHERE token_hash = %s
                     AND expires_at > NOW() AND revoked_at IS NULL""",
                (_hash_token(token),),
            )
            row = cursor.fetchone()
            if not row:
                return None
            if sliding:
                # 阈值比较用 Python 墙钟差（时区偏移对 15 天阈-immaterial）；
                # 顺延量由 SQL 时钟生成（P1-1 单一事实源）
                remaining = row["expires_at"] - datetime.now()
                if remaining < timedelta(days=SESSION_TTL_DAYS // 2):
                    # SQL 侧顺延（时区单一事实源）；有效性条件防良性 TOCTOU
                    cursor.execute(
                        """UPDATE user_sessions
                           SET expires_at = DATE_ADD(NOW(), INTERVAL %s DAY)
                           WHERE token_hash = %s
                             AND revoked_at IS NULL AND expires_at > NOW()""",
                        (SESSION_TTL_DAYS, _hash_token(token)),
                    )
            return int(row["user_id"])
    except Exception as e:
        logger.debug(f"resolve_session failed: {e}")
        return None


def resolve_session_checked(token: str, sliding: bool = True) -> "tuple[Optional[int], bool]":
    """resolve_session 的双态版：(user_id|None, db_ok)。

    区分「确认无效」（None, db_ok=True）与「库不可用」（None, db_ok=False）
    ——batch75 A3：恢复链此前把 MySQL 瞬时故障也当无效 token 处理，一次抖动
    即落死闩 + 留「盗用重放」口径的误导审计；db_ok=False 时调用方应静默跳过
    本轮（下一轮重试），不落闩不审计。既有 resolve_session 语义不变（旧调用
    方继续把库故障视作无效，fail-open 兜底）。

    查询/滑动续期与 resolve_session 逐字同源（P1-1 SQL 时钟单一事实源），
    仅异常分类不同： OperationalError 等 → (None, False)。
    """
    if not token:
        return None, True
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT user_id, expires_at FROM user_sessions
                   WHERE token_hash = %s
                     AND expires_at > NOW() AND revoked_at IS NULL""",
                (_hash_token(token),),
            )
            row = cursor.fetchone()
            if not row:
                return None, True
            if sliding:
                remaining = row["expires_at"] - datetime.now()
                if remaining < timedelta(days=SESSION_TTL_DAYS // 2):
                    cursor.execute(
                        """UPDATE user_sessions
                           SET expires_at = DATE_ADD(NOW(), INTERVAL %s DAY)
                           WHERE token_hash = %s
                             AND revoked_at IS NULL AND expires_at > NOW()""",
                        (SESSION_TTL_DAYS, _hash_token(token)),
                    )
            return int(row["user_id"]), True
    except Exception as e:
        logger.debug(f"resolve_session_checked failed: {e}")
        return None, False


def revoke_session(token: str) -> bool:
    """撤销单条会话（登出；token 已失效也安全返回 True——幂等双清口径）。"""
    if not token:
        return False
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """UPDATE user_sessions SET revoked_at = NOW()
                   WHERE token_hash = %s AND revoked_at IS NULL""",
                (_hash_token(token),),
            )
        return True
    except Exception as e:
        logger.error(f"revoke_session failed: {e}")
        return False


def revoke_all_for_user(user_id: int,
                        except_token: Optional[str] = None) -> int:
    """撤销某用户全部有效会话（改密轮换/「登出其他设备」；返回撤销条数）。

    except_token：当前会话明文 token（其 hash 不撤销）——「登出其他设备」
    保留本机登录。
    """
    if not isinstance(user_id, int) or user_id <= 0:
        return 0
    keep_hash = _hash_token(except_token) if except_token else None
    try:
        with get_db_cursor() as cursor:
            if keep_hash:
                cursor.execute(
                    """UPDATE user_sessions SET revoked_at = NOW()
                       WHERE user_id = %s AND revoked_at IS NULL
                         AND token_hash != %s""",
                    (user_id, keep_hash),
                )
            else:
                cursor.execute(
                    """UPDATE user_sessions SET revoked_at = NOW()
                       WHERE user_id = %s AND revoked_at IS NULL""",
                    (user_id,),
                )
            return int(cursor.rowcount or 0)
    except Exception as e:
        logger.error(f"revoke_all_for_user failed: {e}")
        return 0


def purge_expired() -> int:
    """删除过期+已撤销会话（GC；返回清理条数，失败 0）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """DELETE FROM user_sessions
                   WHERE expires_at < NOW()
                      OR (revoked_at IS NOT NULL
                          AND revoked_at < NOW() - INTERVAL 7 DAY)""")
            return int(cursor.rowcount or 0)
    except Exception as e:
        logger.debug(f"purge_expired failed: {e}")
        return 0
