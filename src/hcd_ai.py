"""人机协同建模平台 —— AI 预标注（先 AI 草稿、人工审核定稿）。

口径（需求步骤 2「先 AI 标注 人工审核，减少工作量」与步骤 5「AI 仅给出
参考草稿」同源）：AI 按 19 项编码手册对单个义位生成**建议编码**，写入
表单草稿供人工逐项审核/修改——**保存与署名永远由人工完成**（coder=标注人，
editor=操作人；版本快照含 ai_prefill 标记）。

实现：复用平台已配置的 LLM 供应商（src/llm_api.get_llm_client，DB 供应商/
智谱/OpenAI/DeepSeek 多通道），输出强制 JSON 并逐项校验取值域——任何解析/
校验失败 fail-open 返回 None（页面提示 AI 预填不可用，人工照常手填）。
"""

import json
import logging
from typing import Any, Dict, Optional

from src.hcd_db import HCD_CODES, HCD_FEATURES, _option_domain

logger = logging.getLogger(__name__)


def _build_prompt(sense_row: Dict[str, Any]) -> str:
    """编码手册 + 义位证据 → 预标注提示词（JSON 输出约束）。"""
    lines = ["你是词典学标注员。请根据编码手册，为下列英语移动动词义位"
             "给出 19 项语义特征的编码建议。", "",
             "【编码手册（判定标准/典型示例/易错点/取值域）】"]
    for feat in HCD_FEATURES:
        domain = "、".join(f"{v}={d}" for v, d in feat.get("options", [])) \
            if feat["kind"] == "value" \
            else "、".join(f"{s}：{l}" for s, l in feat["subs"])
        lines.append(f"- {feat['label']}｜取值域：{domain}｜"
                     f"判定标准：{feat['standard']}｜典型示例：{feat['examples']}"
                     f"｜易错点：{feat['pitfall']}")
    lines += ["", "【义位证据】",
              f"词目：{sense_row.get('verb')}",
              f"义项号：{sense_row.get('sense_index')}",
              f"义位标签：{sense_row.get('sense_label')}",
              f"Levin 类别：{sense_row.get('levin_class') or '—'}",
              f"OALD10 释义：{sense_row.get('definition') or '—'}",
              f"典型例句：{sense_row.get('example') or '—'}", "",
              "【输出要求】只输出一个 JSON 对象，键为特征码"
              "（P1..P5/M1a..M1d/M2/M3a..M3d/M4/C1/A1..A3 共 19 项），"
              "值为该特征取值域内的整数。不要输出任何其他文字。"]
    return "\n".join(lines)


def _parse_suggestion(content: str) -> Optional[Dict[str, int]]:
    """LLM 输出 → {code: value}（剥离代码围栏 + 逐项取值域校验）。"""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except (ValueError, TypeError) as e:
        logger.warning(f"AI 预标 JSON 解析失败: {e}")
        return None
    if not isinstance(data, dict):
        return None
    out: Dict[str, int] = {}
    for code, value in data.items():
        if code not in HCD_CODES:
            continue  # 多余键忽略
        try:
            v = int(value)
        except (TypeError, ValueError):
            continue
        if v in _option_domain(code):
            out[code] = v
    return out or None


def ai_precode_sense(sense_row: Dict[str, Any]) -> Optional[Dict[str, int]]:
    """单义位 AI 预标注：返回 {code: value}（≥1 项）或 None（fail-open）。

    失败路径（供应商未配置/调用失败/解析失败/全项非法）一律 None——
    页面提示后人工照常手填，绝不阻塞标注主流程。
    """
    from src.llm_api import get_llm_client, get_llm_model

    client, provider = get_llm_client()
    if not client:
        logger.info("AI 预标注：LLM 供应商未配置，跳过")
        return None
    prompt = _build_prompt(sense_row)
    try:
        response = client.chat.completions.create(
            model=get_llm_model(),
            messages=[
                {"role": "system",
                 "content": "你是基于运动事件类型学的词典学标注助手，"
                            "只输出 JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            timeout=120,
        )
        content = response.choices[0].message.content or ""
    except Exception as e:
        logger.error(f"AI 预标注调用失败: {e}")
        return None
    suggestion = _parse_suggestion(content)
    if not suggestion:
        logger.warning("AI 预标注：无合法建议项")
        return None
    logger.info(f"AI 预标注：{sense_row.get('verb')} 返回 "
                f"{len(suggestion)}/19 项合法建议")
    return suggestion
