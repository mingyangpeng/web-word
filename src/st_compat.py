"""Streamlit 版本兼容层（batch122）——应用入口统一降级，调用点保持新版写法。

背景：代码基线按 Streamlit ≥1.57 编写（CI/Docker = Python 3.11 + 最新版），
而本机开发环境是 Python 3.9 —— 其可装的最高版为 Streamlit 1.50。版本差异
只集中在三个入口，故不逐个改写 40+ 处调用点，而是在入口做签名探测后降级：

  * st.expander / st.tabs 的 ``on_change`` / ``key``（1.57+ 新增）：旧版
    直接丢弃。展开块与页签内容本就每轮全量渲染，功能不变，只是少了
    「展开/切换即触发重跑」这一优化；st.tabs(default=<标签>) 1.50 已支持，
    原样透传。
  * st.iframe（1.58+ 新增）：URL → components.iframe，HTML 片段 →
    components.html（同源 iframe，与新版语义一致）。

在 ≥1.57 环境下三个签名均已存在，本模块不做任何事（零影响）。
"""

import inspect
from typing import Any, Callable, Optional

import streamlit as st


def _accepts(fn: Callable[..., Any], name: str) -> bool:
    """fn 的签名是否含参数 name（探测失败按「已支持」处理，不动新版）。"""
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True


def _drop(*names: str) -> Callable[..., Any]:
    """生成去掉指定关键字参数的透传装饰器（旧版不认识的参数一律剔除）。"""

    def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
        def inner(*args: Any, **kwargs: Any) -> Any:
            for name in names:
                kwargs.pop(name, None)
            return fn(*args, **kwargs)

        return inner

    return wrap


def _legacy_iframe(body: str, height: Optional[int] = None,
                   **kwargs: Any) -> Any:
    """st.iframe 的旧版等价物：URL 用 iframe 嵌入，HTML 片段用 srcdoc 嵌入。"""
    import streamlit.components.v1 as components

    text = str(body).lstrip()
    if text.startswith(("http://", "https://", "/")):
        return components.iframe(text, height=height, **kwargs)
    return components.html(text, height=height, **kwargs)


def apply() -> None:
    """按当前 Streamlit 版本打补丁（幂等；入口 import 后调用一次）。"""
    if not _accepts(st.expander, "on_change"):
        setattr(st, "expander", _drop("on_change", "key")(st.expander))
    if not _accepts(st.tabs, "on_change"):
        setattr(st, "tabs", _drop("on_change", "key")(st.tabs))
    if not hasattr(st, "iframe"):
        setattr(st, "iframe", _legacy_iframe)
