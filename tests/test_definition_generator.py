"""定义自动生成器纯件测试（src/definition_generator.py）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import definition_generator as dg  # noqa: E402


META = {
    "M1a": {"label": "主体-人", "values": {0: "否", 1: "是"}},
    "M1b": {"label": "主体-动物", "values": {0: "否", 1: "是"}},
    "M2": {"label": "情态急促度", "values": {0: "轻缓", 1: "一般", 2: "急促"}},
    "P5": {"label": "速度", "values": {0: "不凸显", 1: "低", 2: "高"}},
    "M3a": {"label": "介质-陆地", "values": {0: "否", 1: "是"}},
    "C1": {"label": "动因", "values": {0: "无动因", 1: "受迫", 2: "自主"}},
    "A1": {"label": "终点 NP 强制", "values": {0: "否", 1: "是"}},
}

SCHEMA = {
    "cluster_no": 4,
    "cluster_name": "方式奔跑大类",
    "schema": {"code": "MANNER_ACCOMP", "name": "方式伴随图式"},
    "core_features": [
        {"code": "M1a", "label": "主体-人", "mean": 1.0, "value_label": "是"},
        {"code": "M2", "label": "情态急促度", "mean": 2.0, "value_label": "急促"},
    ],
    "variable_slots": [{
        "code": "P5", "label": "速度", "value_type": "ordinal",
        "distribution": [
            {"value": 0, "label": "不凸显", "count": 6, "ratio": 0.75},
            {"value": 2, "label": "高", "count": 2, "ratio": 0.25},
        ],
    }],
    "schema_core": {"M1a": 1.0, "M2": 2.0},
}


def test_core_sentence_uses_only_core_and_speed_zero_not_low():
    vec = {"M1a": 1, "M2": 2, "P5": 0, "M3a": 1, "C1": 2, "A1": 1}
    sentence = dg.core_sentence(SCHEMA, vec, META)
    assert "人主体" in sentence
    assert "急促样态" in sentence
    assert "高速凸显" not in sentence and "低速凸显" not in sentence
    assert "陆地" not in sentence  # M3a 非核心，不进主句
    assert "A1" not in sentence and "终点 NP" not in sentence


def test_slot_notes_carry_support_ratio():
    notes = dg.slot_notes(SCHEMA, {"P5": 0}, META)
    assert len(notes) == 1
    assert "速度" in notes[0] and "不凸显" in notes[0] and "75%" in notes[0]


def test_generate_layers_evidence_and_recheck():
    sense = {"id": 33, "lemma": "跑", "sense_no": "①",
             "definition": "两只脚迅速前进", "register": "通用",
             "subject_type": "人/动物", "tag": "无"}
    out = dg.generate(sense, {"M1a": 1, "M2": 2, "P5": 0, "A1": 0, "A2": 0, "A3": 0},
                      SCHEMA, META, cluster_tier="原型")
    assert out["hypernym"] == "奔跑"
    assert "方式伴随图式·原型" in out["layers"]["范畴锚定"]
    assert "语体" not in out["layers"]["用法与句法"]  # 通用 = 不标注
    assert "主体=人/动物" in out["layers"]["用法与句法"]
    assert any(r["特征码"] == "P5" and r["角色"] == "可变槽位"
               for r in out["evidence"])
    assert 0 <= out["overlap"] <= 1


def test_hypernym_rules_and_hardcoded_schema_fallback():
    assert dg.hypernym({"schema": {"code": "SOURCE_DETACH"}}, {"C1": 1}) == "逃离"
    assert dg.hypernym({"schema": {"code": "INTERACT_MOVE"}}, {"C1": 0}) == "追随移动"
    assert dg.hypernym({"schema": {"code": "OTHER"}}, {}) == "移动"
