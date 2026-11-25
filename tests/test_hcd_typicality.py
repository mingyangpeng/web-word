"""④ 典型性七步工作流纯件测试（src/hcd_typicality.py）。

不碰数据库：用合成 medoid/成员/向量锚定科学口径与导出列结构。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import hcd_typicality as ht  # noqa: E402
from src.hcd_template import hcd_feature_meta  # noqa: E402


def _ctx():
    return [
        {"sense_id": 1, "rank": 1, "verb": "trundle", "sense_no": "1",
         "sense_label": "滚动行进义", "tier": "prototype", "tier_label": "原型",
         "gower_to_medoid": 0.0, "is_medoid": True, "coding_note": "备注A",
         "definition": "to move on wheels",
         "vector": {"P1": 0, "P2": 0, "P3": 0, "P4": 0, "P5": 1,
                    "M1a": 0, "M1b": 0, "M1c": 1, "M1d": 0,
                    "M2": 2, "M3a": 0, "M3b": 0, "M3c": 1, "M3d": 0,
                    "M4": 0, "C1": 2, "A1": 0, "A2": 0, "A3": 0}},
        {"sense_id": 2, "rank": 2, "verb": "drift", "sense_no": "1",
         "sense_label": "漂移义", "tier": "periphery", "tier_label": "边缘",
         "gower_to_medoid": 0.6, "is_medoid": False, "coding_note": None,
         "definition": "to move slowly in water",
         "vector": {"P1": 0, "P2": 0, "P3": 0, "P4": 0, "P5": 0,
                    "M1a": 0, "M1b": 0, "M1c": 1, "M1d": 0,
                    "M2": 2, "M3a": 0, "M3b": 0, "M3c": 0, "M3d": 1,
                    "M4": 2, "C1": 2, "A1": 1, "A2": 0, "A3": 0}},
    ]


def test_base_material_separates_clustering_and_verify_codes():
    rows = ht.base_material_rows(_ctx(), hcd_feature_meta())
    assert len(rows) == 2
    row = rows[0]
    assert row["层级"] == "原型" and row["是否 medoid"] == "是"
    assert all(code in row for code in ht.CLUSTERING_CODES)
    assert all(code in row for code in ht.VERIFY_CODES)
    assert len(ht.CLUSTERING_CODES) == 16 and ht.VERIFY_CODES == ["A1", "A2", "A3"]
    assert row["P5"] == 1 and row["A1"] == 0
    assert row["双证据备注"] == "备注A"


def test_feature_stats_follow_engine_rules():
    rows = {r["特征码"]: r for r in ht.feature_stats_rows(
        _ctx(), hcd_feature_meta())}
    # 全员同值 M2=2 → 共享核心；M4 0 vs 2 → 可变槽位
    assert rows["M2"]["决策"] == "共享核心"
    assert rows["M4"]["决策"] == "可变槽位"
    assert rows["M4"]["总体方差"] == 1.0
    # A 组仅核验，不进母图式
    assert rows["A1"]["决策"] == "不参与母图式"
    assert rows["A1"]["均值"] is None


def test_methodology_and_gradient_rows_carry_audit_params():
    cluster = {"cluster_name": "簇3 · medoid trundle-S1", "size": 2,
               "medoid": {"verb": "trundle", "sense_no": "1"},
               "members": [{"sense_id": 1, "tier": "prototype",
                            "gower_to_medoid": 0.0, "is_medoid": True,
                            "verb": "trundle", "sense_no": "1"},
                           {"sense_id": 2, "tier": "periphery",
                            "gower_to_medoid": 0.6, "is_medoid": False,
                            "verb": "drift", "sense_no": "1"}]}
    meta = ht.methodology_rows(cluster, "admin", "abc123", "达标")
    keys = [r["项目"] for r in meta]
    assert "簇规模 n" in keys and "medoid" in keys and "tier 切分" in keys
    assert "母图式阈值" in keys and "OALD 对比指标" in keys
    assert any("abc123" in str(r["值"]) for r in meta)
    grad = ht.gradient_rows(_ctx())
    assert [r["原型梯度"] for r in grad] == ["原型", "边缘"]


def test_oald_jaccard_is_deterministic():
    rows = ht.oald_comparison_rows([{
        "词目": "walk", "义项号": "1", "层级": "原型",
        "可实例化释义句（引擎草稿）": "move along on foot",
        "OALD10 释义": "move along on foot",
        "Jaccard 词集相似度": 0.9,
    }])
    # 纯搬运指标（相似度由 template_instance_rows 计算）；同文=1 由词集逻辑锚
    a, b = ht._token_set("move along on foot"), ht._token_set("move along on foot")
    assert rows[0]["Jaccard 词集相似度"] == 0.9
    assert len(a & b) / len(a | b) == 1.0
    assert ht._token_set("Move Along!") == {"move", "along"}
