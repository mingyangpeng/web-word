"""记住我会话的 cookie 读写桥（batch64）—— 独立小件，app.py 只留薄逻辑。

为什么独立成模块：app.py 有源级哨兵禁用 ``components.html``（test_search_bar
的搜索栏 JS 注入回归锁——历史上搜索栏曾用 components.html 注入 JS、后改
sticky CSS 方案，哨兵防它复活）。本模块是**另一种用途**（0 高 cookie 桥），
放独立文件让哨兵继续只盯 app.py，两种用途互不混淆。

机制（三段）：
  * 读：``st.context.cookies``（Streamlit 1.37+；AppTest/裸模式 fail-open 返
    None —— cookie 不可用 = 退回旧的「刷新需重登」行为，不是故障）；
  * 写/清：``components.html`` 0 高 iframe + 同源 JS 写 ``parent.document.cookie``
    （section_dock 操作父文档同款机制，零新依赖）。写必须延迟到 rerun 之后
    的下一轮渲染——st.rerun 会丢弃当前轮未展示的组件，JS 放 main() 顶部渲染
    才真正执行（app.py _pop_pending_cookie_effects 消费）。

安全口径（与 src/session_db.py 同源）：token 为 token_urlsafe 字符集
（[A-Za-z0-9_-]），无需转义；SameSite=Lax + Path=/；Secure 待反代 TLS
（COMMERCIAL_READINESS 挂账）；HttpOnly 不可得（JS 写）——由高熵不透明
token + 服务端撤销（session_db.revoke）兜底，文档如实标注该折衷。
"""

import logging
from typing import Optional

import streamlit as st

logger = logging.getLogger(__name__)


def read_session_cookie(name: str) -> Optional[str]:
    """读浏览器会话 cookie；无 runtime context（AppTest/裸跑）返回 None。"""
    try:
        cookies = st.context.cookies
        raw = cookies.get(name) if cookies else None
        return str(raw) if raw else None
    except Exception:  # noqa: BLE001 —— context 不可用静默（fail-open）
        return None


def write_session_cookie_js(name: str, token: str, days: int) -> None:
    """同源 srcdoc iframe 写 cookie（max-age=days 天；仅 token_urlsafe 字符集）。

    注入通道必须用 ``st.iframe`` 而非 ``components.html``——Streamlit 1.57
    实测 components.html 已废弃（每渲染打 DeprecationWarning），**桥脚本
    不再渲染执行**，cookie 静默写不上（batch64 上线后用户实测「刷新仍掉
    登录」的根因）。section_dock.py:34-35 同款先例：st.iframe 同源 srcdoc
    iframe 可操作父文档；height=1 而非 0（st.iframe 校验拒绝 0）。
    """
    max_age = int(days) * 86400
    js = (f"<script>parent.document.cookie = "
          f"'{name}={token}; path=/; max-age={max_age}; SameSite=Lax';</script>")
    st.iframe(js, height=1)


def clear_session_cookie_js(name: str) -> None:
    """同源 srcdoc iframe 清 cookie（max-age=0；登出双清的浏览器侧）。"""
    js = (f"<script>parent.document.cookie = "
          f"'{name}=; path=/; max-age=0; SameSite=Lax';</script>")
    st.iframe(js, height=1)
