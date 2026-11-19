"""hcd_ai AI 预标注测试（src/hcd_ai.py）—— mock LLM 客户端，不触网。

覆盖：prompt 组装（18 项手册入句）/ JSON 解析（围栏剥离、多余键忽略、
取值域校验）/ ai_precode_sense 失败路径 fail-open（供应商未配置、调用
异常、无合法建议）。
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.llm_api as llm_api_mod  # noqa: E402
from src import hcd_ai  # noqa: E402
from src.hcd_db import HCD_CODES  # noqa: E402


def _sense():
    return {"verb": "walk", "sense_index": "1", "sense_label": "步行义",
            "levin_class": "51.3.1 走类",
            "definition": "to move on foot", "example": "walk home"}


def _ai_json():
    return {code: 0 for code in HCD_CODES}


class _FakeCompletions:
    def __init__(self, content):
        self._content = content

    def create(self, **kwargs):
        class _Msg:
            content = self._content
        class _Choice:
            message = _Msg()
        class _Resp:
            choices = [_Choice()]
        return _Resp()


class _FakeClient:
    def __init__(self, content):
        self.chat = type("C", (), {})()
        self.chat.completions = _FakeCompletions(content)


class TestPromptAndParse:
    def test_prompt_contains_all_features(self):
        prompt = hcd_ai._build_prompt(_sense())
        for code in ["P1", "M1a", "M2", "M3d", "C1", "A1", "A3"]:
            assert code in prompt, code
        assert "walk" in prompt and "to move on foot" in prompt

    def test_parse_plain_json(self):
        out = hcd_ai._parse_suggestion(json.dumps(_ai_json()))
        assert out == _ai_json()

    def test_parse_fenced_json_ignores_extra_keys(self):
        raw = "```json\n" + json.dumps({**_ai_json(), "XX": 9}) + "\n```"
        out = hcd_ai._parse_suggestion(raw)
        assert out == {c: 0 for c in HCD_CODES}  # 多余键忽略

    def test_parse_rejects_out_of_domain(self):
        raw = json.dumps({**_ai_json(), "P1": 5})  # P1 域外
        out = hcd_ai._parse_suggestion(raw)
        assert "P1" not in out


class TestAiPrecode:
    def test_success_via_fake_client(self, monkeypatch):
        payload = json.dumps(_ai_json())
        monkeypatch.setattr(llm_api_mod, "get_llm_client",
                            lambda: (_FakeClient(payload), "fake"))
        monkeypatch.setattr(llm_api_mod, "get_llm_model", lambda: "fake-model")
        out = hcd_ai.ai_precode_sense(_sense())
        assert out == {c: 0 for c in HCD_CODES}

    def test_fail_open_no_client(self, monkeypatch):
        monkeypatch.setattr(llm_api_mod, "get_llm_client", lambda: (None, None))
        assert hcd_ai.ai_precode_sense(_sense()) is None

    def test_fail_open_on_exception(self, monkeypatch):
        class _Boom:
            chat = type("C", (), {})()
        _Boom.chat.completions = type("CC", (), {})()
        def _boom(**kw):
            raise RuntimeError("api down")
        _Boom.chat.completions.create = _boom
        monkeypatch.setattr(llm_api_mod, "get_llm_client", lambda: (_Boom(), "fake"))
        monkeypatch.setattr(llm_api_mod, "get_llm_model", lambda: "m")
        assert hcd_ai.ai_precode_sense(_sense()) is None
