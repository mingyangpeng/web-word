"""hcd_import 解析层测试（src/hcd_import.py）—— 纯函数零 DB。

两层：
  * 合成 xlsx（openpyxl 内存构建）：表头行定位 / 脚注跳过 / 剔除原因映射 /
    原型-边界括号拆分 / 重复键去重 / 类型识别 —— 本地与 CI 全跑；
  * 真实 d2 资料包（data/d2 存在时）：290/511 计数与键完全对齐 —— 资料在就
    跑（研究者改表后这里会第一时间红），资料不在 skip。
"""

import io
import os
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.hcd_import import (  # noqa: E402
    detect_kind,
    parse_coding_workbook,
    parse_screening_workbook,
)

ROOT = Path(__file__).resolve().parent.parent
D2_SCREENING = ROOT / "data" / "d2" / "第一个部分-导入词表" / "第二阶段义位甄别结果.xlsx"
D2_CODING = (ROOT / "data" / "d2" / "第二部分-语义特征编码表需要再提取一下"
             / "语义特征标注编码表.xlsx")


def _xlsx_bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _screening_wb(keep_rows, reject_rows) -> Workbook:
    """仿 d2 甄别结果结构：r2 标题、r4 表头（B 列起）、数据行、尾注脚注行。"""
    wb = Workbook()
    ws_keep = wb.active
    ws_keep.title = "保留义位清单"
    ws_keep.append([])
    ws_keep.append(["第二阶段义位甄别：保留义位清单"])
    ws_keep.append([])
    ws_keep.append([None, "序号", "词目", "Levin 类别", "OALD10 义项号",
                    "义位标签", "OALD10 释义", "OALD10 典型例句"])
    for i, r in enumerate(keep_rows, start=1):
        ws_keep.append([None, i, *r])
    ws_keep.append([None, "注：290 = 初判 293 − 语料复核剔除 3（合成测试脚注）"])

    ws_rej = wb.create_sheet("剔除义位清单")
    ws_rej.append([])
    ws_rej.append(["第二阶段义位甄别：剔除义位清单"])
    ws_rej.append([])
    ws_rej.append([None, "序号", "词目", "Levin 类别", "OALD10 义项号",
                   "义位标签", "OALD10 释义", "剔除原因类型"])
    for i, r in enumerate(reject_rows, start=1):
        ws_rej.append([None, i, *r])
    ws_rej.append([None, "注：语料复核剔除（红色）= 第二阶段初判保留、enTenTe"])
    return wb


def _coding_wb(rows) -> Workbook:
    """仿 d2 编码表结构：r4 表头（特征 18 列）+ 数据行 + 尾部总则脚注。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "语义特征标注编码表"
    ws.append([])
    ws.append(["语义特征标注编码表（290 义位 × 18 编码列）"])
    ws.append([])
    feature_headers = [
        "P1 源点凸显", "P2 终点凸显", "P3 事件有界性", "P4 轴向方向",
        "P5 路径构型", "M1a 主体=人", "M1b 主体=动物", "M1c 主体=交通工具",
        "M1d 主体=无生实体", "M2 运动情态", "M3a 介质=步行", "M3b 介质=飞行",
        "M3c 介质=滑行滚动", "M3d 介质=涉水", "C1 动因",
        "A1 终点NP强制", "A2 路径必须PP实现", "A3 主语Figure严格约束",
    ]
    ws.append([None, "序号", "词目", "Levin 类别", "OALD10 义项号", "义位标签",
               "OALD10 释义", "OALD10 典型例句", *feature_headers,
               "原型/边界成员", "双证据备注（OALD与语料分歧写此）", "标注者", "复核者"])
    for i, r in enumerate(rows, start=1):
        # 12 列元数据 + 18 空特征 + c28 位放成员判定（d2 实测列位偏移口径）
        ws.append([None, i, r["verb"], r.get("levin", ""), r["sense_index"],
                   r["sense_label"], r.get("def", ""), r.get("ex", ""),
                   *([None] * 18), None, None,
                   r.get("membership", ""), None])
    ws.append([None, "一义一编码：严格以义位为单位，多义动词不同义项分开标注"])
    return wb


class TestScreeningParsing:
    """甄别结果解析：表头定位 / 脚注跳过 / 状态与原因映射 / 去重。"""

    def test_basic_counts_and_fields(self):
        wb = _screening_wb(
            keep_rows=[["arrive", "51.1 固有定向运动", "1", "到达义",
                        "to get to a place", "I'll wait until they arrive."],
                       ["amble", "51.3.2 跑跳类", "1", "缓行义",
                        "to walk at a slow relaxed speed", "We ambled down."]],
            reject_rows=[["abandon", "51.2 离开类", "1", "离开抛弃(人)",
                          "to leave somebody", "非位移义"],
                         ["advance", "51.1 固有定向运动", "3", "价格上涨义",
                          "price advance", "隐喻与抽象位移"]],
        )
        out = parse_screening_workbook(_xlsx_bytes(wb))
        assert out["ok"] is True and out["error"] is None
        assert out["stats"]["kept"] == 2
        assert out["stats"]["rejected"] == 2
        assert out["stats"]["duplicates"] == 0
        assert out["rejected_rows"] == []
        arrive = next(s for s in out["senses"] if s["verb"] == "arrive")
        assert arrive["status"] == "保留"
        assert arrive["levin_class"] == "51.1 固有定向运动"
        assert arrive["sense_index"] == "1"
        assert arrive["definition"] == "to get to a place"
        adv = next(s for s in out["senses"] if s["verb"] == "advance")
        assert adv["status"] == "剔除"
        assert adv["reject_reason"] == "隐喻与抽象位移"

    def test_footer_and_empty_rows_skipped(self):
        wb = _screening_wb(
            keep_rows=[["walk", "51.3.1 走类", "1", "步行义", "", ""]],
            reject_rows=[],
        )
        out = parse_screening_workbook(_xlsx_bytes(wb))
        verbs = [s["verb"] for s in out["senses"]]
        assert verbs == ["walk"]  # 脚注「注：…」行不进清单

    def test_duplicate_key_deduped_with_report(self):
        wb = _screening_wb(
            keep_rows=[["walk", "51.3.1 走类", "1", "步行义", "", ""],
                       ["walk", "51.3.1 走类", "1", "步行义", "", ""]],
            reject_rows=[],
        )
        out = parse_screening_workbook(_xlsx_bytes(wb))
        assert out["stats"]["duplicates"] == 1
        assert out["stats"]["kept"] == 1

    def test_float_seq_tolerated_and_bad_seq_skipped(self):
        """review P2-8：Excel 数值格 str 化产生 "1.0" 式序号——容忍无损浮点，
        非整浮点/文本脚注照旧跳过。"""
        wb = _screening_wb(
            keep_rows=[["walk", "51.3.1 走类", "1", "步行义", "", ""],
                       ["run", "51.3.2 跑跳类", "2", "奔跑义", "", ""]],
            reject_rows=[["sit", "51.6 排斥驱赶类", "1", "坐定义位", "", "非位移义"]],
        )
        ws = wb["保留义位清单"]
        # 把 run 行的序号改成 "2.0"（openpyxl 写回字符串——模拟数值格 str 化）
        for r in range(5, ws.max_row + 1):
            if ws.cell(row=r, column=3).value == "run":
                ws.cell(row=r, column=2, value="2.0")
        out = parse_screening_workbook(_xlsx_bytes(wb))
        verbs = {s["verb"] for s in out["senses"]}
        assert "run" in verbs, "浮点序号行应被容忍进清单"
        assert "walk" in verbs
        # 非整浮点（1.5）序号照旧跳过：追加一行 ghost 验证
        ws.append([None, "1.5", "ghost", "51.1 固有定向运动", "9",
                   "异常序号义", "", ""])
        out = parse_screening_workbook(_xlsx_bytes(wb))
        assert all(s["verb"] != "ghost" for s in out["senses"])
        assert "run" in {s["verb"] for s in out["senses"]}  # 2.0 行仍进

    def test_missing_label_row_reported(self):
        wb = _screening_wb(
            keep_rows=[["walk", "51.3.1 走类", "1", "", "", ""],  # 标签空
                       ["run", "51.3.2 跑跳类", "1", "奔跑义", "", ""]],
            reject_rows=[],
        )
        out = parse_screening_workbook(_xlsx_bytes(wb))
        assert out["stats"]["kept"] == 1
        assert len(out["rejected_rows"]) == 1
        assert "walk" in out["rejected_rows"][0]["reason"]

    def test_non_xlsx_rejected_cleanly(self):
        out = parse_screening_workbook(b"not an xlsx")
        assert out["ok"] is False
        assert out["error"]


class TestCodingParsing:
    """编码表解析：成员判定（列位偏移免疫）+ 特征已填值告警。"""

    def test_membership_split_and_offset_immunity(self):
        wb = _coding_wb([
            {"verb": "accompany", "sense_index": "1", "sense_label": "随行陪伴义",
             "membership": "原型成员（待编码确认）"},
            {"verb": "balloon", "sense_index": "3", "sense_label": "乘气球旅行义",
             "membership": "边界成员（语料 0 命中，证据链不足）"},
        ])
        out = parse_coding_workbook(_xlsx_bytes(wb))
        assert out["ok"] is True
        assert out["stats"]["total"] == 2
        assert out["stats"]["prototype"] == 1
        assert out["stats"]["boundary"] == 1
        proto = out["rows"][0]
        assert proto["membership"] == "原型成员"
        assert proto["membership_note"] == "待编码确认"
        bound = out["rows"][1]
        assert bound["membership"] == "边界成员"
        assert bound["membership_note"] == "语料 0 命中，证据链不足"

    def test_filled_feature_cells_warned_not_imported(self):
        wb = _coding_wb([
            {"verb": "walk", "sense_index": "1", "sense_label": "步行义",
             "membership": "原型成员（待编码确认）"},
        ])
        ws = wb["语义特征标注编码表"]
        # 动态定位数据行（append([]) 不建空行，行号随内容浮动）：
        # 特征首列 = I 列（P1），1-based column 9
        data_row = next(r for r in range(1, ws.max_row + 1)
                        if ws.cell(row=r, column=3).value == "walk")
        ws.cell(row=data_row, column=9, value=1)
        out = parse_coding_workbook(_xlsx_bytes(wb))
        assert out["stats"]["filled_feature_cells"] == 1
        assert any("特征值" in w for w in out["warnings"])
        assert out["rows"][0].get("dual_evidence_note") is None

    def test_footer_rows_skipped(self):
        wb = _coding_wb([
            {"verb": "walk", "sense_index": "1", "sense_label": "步行义",
             "membership": "原型成员（待编码确认）"},
        ])
        out = parse_coding_workbook(_xlsx_bytes(wb))
        assert out["stats"]["total"] == 1  # 尾部总则脚注行不进清单


class TestKindDetection:
    def test_screening_kind(self):
        wb = _screening_wb(keep_rows=[], reject_rows=[])
        assert detect_kind(_xlsx_bytes(wb)) == "screening"

    def test_coding_kind(self):
        wb = _coding_wb([])
        assert detect_kind(_xlsx_bytes(wb)) == "coding"

    def test_unknown_kind(self):
        wb = Workbook()
        wb.active.title = "随便什么表"
        assert detect_kind(_xlsx_bytes(wb)) is None
        assert detect_kind(b"junk") is None


# ============================================
# 真实 d2 资料包集成校验（资料在就跑——研究者改表后第一时间报警）
# ============================================

@pytest.mark.skipif(not D2_SCREENING.exists(),
                    reason="data/d2 甄别结果 xlsx 不在（资料包未随仓库）")
class TestRealD2Screening:
    def test_counts_match_paper_numbers(self):
        out = parse_screening_workbook(D2_SCREENING.read_bytes())
        assert out["ok"], out["error"]
        assert out["stats"]["kept"] == 290
        assert out["stats"]["rejected"] == 511
        assert out["stats"]["duplicates"] == 0
        assert out["rejected_rows"] == []
        # 剔除原因五类口径（d2 统计 sheet：399/59/29/21/3）
        reasons: dict = {}
        for s in out["senses"]:
            if s["status"] == "剔除":
                reasons[s["reject_reason"]] = reasons.get(s["reject_reason"], 0) + 1
        assert reasons.get("非位移义") == 399
        assert reasons.get("隐喻与抽象位移") == 59
        assert reasons.get("客体位移(致使移动)") == 29
        assert reasons.get("原地自含运动") == 21
        assert reasons.get("语料复核剔除") == 3


@pytest.mark.skipif(not D2_CODING.exists(),
                    reason="data/d2 编码表 xlsx 不在（资料包未随仓库）")
class TestRealD2Coding:
    def test_membership_counts_and_key_join_with_retained(self):
        coding = parse_coding_workbook(D2_CODING.read_bytes())
        assert coding["ok"], coding["error"]
        assert coding["stats"]["total"] == 290
        assert coding["stats"]["prototype"] == 281
        assert coding["stats"]["boundary"] == 9
        assert coding["stats"]["filled_feature_cells"] == 0, \
            "编码表出现已填特征值——特征值应由平台②双人标注产生，导入口径需复核"
        screening = parse_screening_workbook(D2_SCREENING.read_bytes())
        keep_keys = {(s["verb"], s["sense_index"], s["sense_label"])
                     for s in screening["senses"] if s["status"] == "保留"}
        code_keys = {(r["verb"], r["sense_index"], r["sense_label"])
                     for r in coding["rows"]}
        assert keep_keys == code_keys, \
            f"保留清单与编码表键漂移: only_keep={keep_keys - code_keys} " \
            f"only_code={code_keys - keep_keys}"


# ============================================
# batch75 H11：跨 sheet 重复键报来源 + 序号异常行不静默消失
# ============================================

class TestScreeningH11Edges:
    def test_cross_sheet_duplicate_reports_source(self):
        # 同一义位（verb/序号/标签）同时列在保留与剔除两 sheet：先见者（保留）
        # 胜出，但 duplicate_rows/warnings 必须指明来源 sheet 与两侧状态
        dup = ["amble", "51.3.2 跑跳类", "1", "缓行义", "to walk slowly", ""]
        wb = _screening_wb(
            keep_rows=[["arrive", "51.1", "1", "到达义", "def", "ex"], dup],
            reject_rows=[dup])
        out = parse_screening_workbook(_xlsx_bytes(wb))
        assert out["ok"] and out["stats"]["duplicates"] == 1
        assert len(out["senses"]) == 2  # arrive + amble（保留先见）
        d = out["duplicate_rows"][0]
        assert d["verb"] == "amble" and d["status"] == "剔除"
        assert d["duplicate_of_sheet"] == "保留义位清单"
        assert d["duplicate_of_status"] == "保留"
        assert any("与「保留义位清单」重复" in w for w in out["warnings"])

    def test_bad_seq_row_recorded_not_silent(self):
        # 词目非空但序号不可解析：此前静默消失——现进 skipped_rows/stats/
        # warnings（脚注行词目为空不受影响，仍结构性跳过）
        wb = _screening_wb(
            keep_rows=[["arrive", "51.1", "1", "到达义", "def", "ex"]],
            reject_rows=[])
        ws = wb["保留义位清单"]
        ws.append([None, "缺序号!", "phantom", "51.9", "9", "幽灵义",
                   "def", "ex"])
        out = parse_screening_workbook(_xlsx_bytes(wb))
        assert out["ok"]
        assert out["stats"]["skipped"] == 1
        assert out["skipped_rows"][0]["verb"] == "phantom"
        assert all(s["verb"] != "phantom" for s in out["senses"])
        assert any("序号不可解析" in w for w in out["warnings"])

    def test_coding_bad_seq_warned(self):
        rows = [{"verb": "arrive", "sense_index": "1", "sense_label": "到达义",
                 "membership": "原型成员"}]
        wb = _coding_wb(rows)
        ws = wb["语义特征标注编码表"]
        ws.append([None, "x", "phantom", "", "9", "幽灵义", "", "",
                   *([None] * 18), None, None, "", None])
        out = parse_coding_workbook(_xlsx_bytes(wb))
        assert out["ok"] and out["stats"]["skipped"] == 1
        assert all(r["verb"] != "phantom" for r in out["rows"])
        assert any("序号不可解析" in w for w in out["warnings"])
