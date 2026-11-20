"""人机协同范畴化建模平台 —— d2 预处理 Excel 解析（纯函数，零 DB）。

职责：把 d2 两个 xlsx（第二阶段义位甄别结果 / 语义特征标注编码表）解析成
可直接落库的行清单，供「① 义位导入与甄别」页的上传器消费。

结构事实（2026-10 版 d2 文件实测）：
  * 首两行是空行 + 大标题，表头行 = 含「序号」单元格的行（自动定位，不写死 r4）；
  * 数据行判定 = 序号可解析为 int 且词目非空 —— 尾部「注：…」脚注行自动跳过；
  * 编码表的「原型/边界成员」值实测落在表头「标注者」列位（c28，作者列位偏移），
    解析按「值内容匹配（原型成员/边界成员开头）」而非表头列名，偏移免疫；
  * 编码表 290 个义位与保留义位清单自然键完全一致（已核对 0 差集）。

口径：解析层只做结构与取值校验（缺词目/重复键），不碰库；导入覆盖策略
（已存在行不覆盖判定状态）在 hcd_db.upsert_senses。
"""

import io
import re
from typing import Any, Dict, List, Optional

from openpyxl import load_workbook

_MEMBERSHIP_RE = re.compile(r"^(原型成员|边界成员)")


def _cell(v: Any) -> str:
    """单元格转干净字符串：None → ''，去首尾空白。"""
    if v is None:
        return ""
    return str(v).strip()


def _find_header(rows: List[tuple]) -> Optional[int]:
    """定位表头行（含「序号」单元格的首行；找不到返回 None）。"""
    for i, row in enumerate(rows):
        if any(_cell(c) == "序号" for c in row):
            return i
    return None


def _seq_col(rows: List[tuple], header_i: int) -> int:
    """「序号」列号（表头行内；找不到回落 0）。"""
    for j, cell in enumerate(rows[header_i]):
        if _cell(cell) == "序号":
            return j
    return 0


def _header_map(rows: List[tuple], header_i: int) -> Dict[str, int]:
    """表头文本 → 列号（同文本取首个；匹配用「包含」对长表头稳健）。"""
    mapping: Dict[str, int] = {}
    keys = ("词目", "Levin", "义项号", "义位标签", "释义", "典型例句", "剔除原因",
            "双证据备注", "标注者", "复核者")
    for j, cell in enumerate(rows[header_i]):
        text = _cell(cell)
        if not text:
            continue
        for key in keys:
            if key in text and key not in mapping:
                mapping[key] = j
    return mapping


def _iter_sense_rows(ws, header_i: int, seq_col: int, verb_col: int,
                     skipped: Optional[List[Dict[str, Any]]] = None):
    """yield (行号, 行元组)：序号为 int 且词目非空的数据行（跳过脚注/空行）。

    列位一律由表头映射传入（d2 文件 A 列为空、序号在 B 列、词目在 C 列，
    不写死 0/1）。脚注「注：…」行序号非整数 → 自动跳过。
    batch75 H11：词目非空但序号不可解析的行此前静默消失（不进清单也不进
    报告，台账 rows_total 对不上）——传入 skipped 列表时逐行记录
    {row, verb, seq}，由调用方进 warnings/预览。
    """
    for i, row in enumerate(ws.iter_rows(min_row=header_i + 2, values_only=True),
                            start=header_i + 2):
        verb = _cell(row[verb_col]) if row and len(row) > verb_col else ""
        if not verb:
            continue
        seq = _cell(row[seq_col]) if row and len(row) > seq_col else ""
        # 序号容错（review P2-8）：Excel 数值格 str 化会产生 "1.0" 式浮点串
        # ——只认 int/可无损转 int 的 float，其余（脚注「注：…」等文本）跳过
        try:
            int(seq)
        except ValueError:
            try:
                float_seq = float(seq)
            except ValueError:
                if skipped is not None:
                    skipped.append({"row": i, "verb": verb, "seq": seq})
                continue
            if not float_seq.is_integer():
                if skipped is not None:
                    skipped.append({"row": i, "verb": verb, "seq": seq})
                continue  # 非整浮点序号（异常数据）不进清单
        yield i, row


def parse_screening_workbook(data: bytes) -> Dict[str, Any]:
    """第二阶段义位甄别结果.xlsx → 义位池行清单。

    Returns:
        {"ok", "error", "senses": [{verb, levin_class, sense_index, sense_label,
         definition, example, status, reject_reason}], "stats": {kept, rejected,
         duplicates}, "rejected_rows": [{row, reason}]}
    """
    out: Dict[str, Any] = {"ok": False, "error": None, "senses": [],
                           "stats": {"kept": 0, "rejected": 0, "duplicates": 0,
                                     "skipped": 0},
                           "rejected_rows": [], "duplicate_rows": [],
                           "skipped_rows": [], "warnings": []}
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        out["error"] = f"文件无法解析（需要 .xlsx）: {e}"
        return out

    sheet_status = [("保留义位清单", "保留"), ("剔除义位清单", "剔除")]
    seen_keys: Dict[tuple, tuple] = {}  # key → (sheet 名, status)——重复键报来源
    try:
        matched = 0
        for frag, status in sheet_status:
            name = next((n for n in wb.sheetnames if frag in n), None)
            if name is None:
                continue
            matched += 1
            ws = wb[name]
            rows = list(ws.iter_rows(values_only=True))
            header_i = _find_header(rows)
            if header_i is None:
                out["error"] = f"sheet「{name}」找不到表头行（含「序号」的行）"
                return out
            colmap = _header_map(rows, header_i)
            if "词目" not in colmap or "义位标签" not in colmap:
                out["error"] = f"sheet「{name}」表头缺少 词目/义位标签 列"
                return out
            skipped: List[Dict[str, Any]] = []
            for i, row in _iter_sense_rows(ws, header_i, _seq_col(rows, header_i),
                                           colmap["词目"], skipped=skipped):
                verb = _cell(row[colmap["词目"]])
                label = _cell(row[colmap["义位标签"]]) if "义位标签" in colmap else ""
                sense_index = (_cell(row[colmap["义项号"]])
                               if "义项号" in colmap else "")
                definition = (_cell(row[colmap["释义"]])
                              if "释义" in colmap else "")
                example = (_cell(row[colmap["典型例句"]])
                           if "典型例句" in colmap else "")
                levin = _cell(row[colmap["Levin"]]) if "Levin" in colmap else ""
                reject_reason = (_cell(row[colmap["剔除原因"]])
                                 if status == "剔除" and "剔除原因" in colmap else None)
                if not label:
                    out["rejected_rows"].append(
                        {"row": i, "sheet": name,
                         "reason": f"义位标签为空（{verb}）"})
                    continue
                key = (verb, sense_index, label)
                if key in seen_keys:
                    out["stats"]["duplicates"] += 1
                    src_sheet, src_status = seen_keys[key]
                    # batch75 H11：跨 sheet 重复键报来源与两侧状态（同名义位
                    # 同列两表且状态相反时，导入结果取决于 sheet 顺序——
                    # 必须可见而非静默先见者赢）
                    out["warnings"].append(
                        f"行 {i}（{name}）：{verb}/{sense_index or '—'}/{label} "
                        f"与「{src_sheet}」重复 —— 已去重，取先见者"
                        f"（{src_status}）")
                    out["duplicate_rows"].append(
                        {"row": i, "sheet": name, "verb": verb,
                         "sense_index": sense_index, "sense_label": label,
                         "status": status,
                         "duplicate_of_sheet": src_sheet,
                         "duplicate_of_status": src_status})
                    continue
                seen_keys[key] = (name, status)
                out["senses"].append({
                    "verb": verb, "levin_class": levin or None,
                    "sense_index": sense_index, "sense_label": label,
                    "definition": definition or None,
                    "example": example or None,
                    "status": status, "reject_reason": reject_reason or None,
                })
            # batch75 H11：词目非空但序号不可解析的行不再静默消失——
            # 计入 stats.skipped 并逐行告警（台账 rows_total 口径随之补齐）
            out["skipped_rows"].extend(skipped)
            out["stats"]["skipped"] += len(skipped)
            for r in skipped:
                out["warnings"].append(
                    f"行 {r['row']}（{name}）：词目「{r['verb']}」序号不可解析"
                    f"（{r['seq']!r}）—— 已跳过，不计入义位池")
        if matched == 0:
            out["error"] = ("未找到「保留义位清单 / 剔除义位清单」sheet —— "
                            "请上传第二阶段义位甄别结果.xlsx")
            return out
    finally:
        wb.close()

    out["stats"]["kept"] = sum(1 for s in out["senses"] if s["status"] == "保留")
    out["stats"]["rejected"] = sum(1 for s in out["senses"] if s["status"] == "剔除")
    out["ok"] = True
    return out


def parse_coding_workbook(data: bytes) -> Dict[str, Any]:
    """语义特征标注编码表.xlsx → 原型/边界成员 + 双证据备注行清单。

    特征编码列当前为空（290 义位待标注）：已填值时**不导入**（特征值经平台②
    双人标注产生），仅计数并给 warning。

    Returns:
        {"ok", "error", "rows": [{verb, sense_index, sense_label, membership,
         membership_note, dual_evidence_note}], "stats": {total, prototype,
         boundary, filled_feature_cells}, "warnings": []}
    """
    out: Dict[str, Any] = {"ok": False, "error": None, "rows": [],
                           "stats": {"total": 0, "prototype": 0, "boundary": 0,
                                     "filled_feature_cells": 0},
                           "warnings": []}
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        out["error"] = f"文件无法解析（需要 .xlsx）: {e}"
        return out
    try:
        name = next((n for n in wb.sheetnames if "语义特征标注编码表" in n), None)
        if name is None:
            out["error"] = ("未找到「语义特征标注编码表」sheet —— "
                            "请上传语义特征标注编码表.xlsx")
            return out
        ws = wb[name]
        rows = list(ws.iter_rows(values_only=True))
        header_i = _find_header(rows)
        if header_i is None:
            out["error"] = "找不到表头行（含「序号」的行）"
            return out
        colmap = _header_map(rows, header_i)
        if "词目" not in colmap or "义位标签" not in colmap:
            out["error"] = "表头缺少 词目/义位标签 列"
            return out
        seq_col = _seq_col(rows, header_i)
        verb_col = colmap["词目"]

        # 特征列区间：表头里 P*/M*/C*/A* 开头的连续列（用于统计已填值个数）
        feature_cols = [j for j, c in enumerate(rows[header_i])
                        if _cell(c)[:1] in ("P", "M", "C", "A")
                        and len(_cell(c)) <= 40 and _cell(c) != ""]
        skipped: List[Dict[str, Any]] = []
        for i, row in _iter_sense_rows(ws, header_i, seq_col, verb_col,
                                       skipped=skipped):
            label = _cell(row[colmap["义位标签"]])
            sense_index = _cell(row[colmap["义项号"]]) if "义项号" in colmap else ""
            if not label:
                out["warnings"].append(f"第 {i} 行义位标签为空，跳过")
                continue
            verb = _cell(row[verb_col])
            # 原型/边界值列位偏移免疫：从双证据备注列起向右扫，
            # 首个「原型成员/边界成员」开头的单元格即成员判定
            membership = membership_note = ""
            scan_from = colmap.get("双证据备注",
                                   colmap.get("标注者",
                                              max(colmap.values()) + 1))
            for j in range(scan_from, min(len(row), scan_from + 6)):
                text = _cell(row[j])
                m = _MEMBERSHIP_RE.match(text)
                if m:
                    membership = m.group(1)
                    paren = re.search(r"（(.+?)）", text)
                    membership_note = paren.group(1) if paren else ""
                    break
            dual = ""
            if "双证据备注" in colmap:
                dual = _cell(row[colmap["双证据备注"]])
            out["rows"].append({
                "verb": verb, "sense_index": sense_index, "sense_label": label,
                "membership": membership or None,
                "membership_note": membership_note or None,
                "dual_evidence_note": dual or None,
            })
            if membership == "原型成员":
                out["stats"]["prototype"] += 1
            elif membership == "边界成员":
                out["stats"]["boundary"] += 1
        out["stats"]["total"] = len(out["rows"])
        # batch75 H11：序号不可解析的异常行计数进 stats + warnings（脚注行
        # 词目为空，不在此列；只收词目非空的真异常）
        out["stats"]["skipped"] = len(skipped)
        for r in skipped:
            out["warnings"].append(
                f"行 {r['row']}：词目「{r['verb']}」序号不可解析"
                f"（{r['seq']!r}）—— 已跳过")
        filled = 0
        for _i, row in _iter_sense_rows(ws, header_i, seq_col, verb_col):
            filled += sum(1 for j in feature_cols
                          if j < len(row) and row[j] not in (None, ""))
        out["stats"]["filled_feature_cells"] = filled
        if filled:
            out["warnings"].append(
                f"编码表内已有 {filled} 个特征值 —— 本次导入只取原型/边界成员与"
                "备注，特征值请在平台「② 语义特征标注」双人标注产生")
    finally:
        wb.close()
    out["ok"] = True
    return out


# d2 甄别结果 xlsx 的辅助 sheet（原始数据导出页的镜像对象；名称包含匹配
# ——与 parse_screening_workbook 的 sheet 定位口径一致，防表名微调失配）
_RAW_SHEET_FRAGMENTS = (
    "统计与甄别说明", "enTenTen21核查计划", "整词语料复核",
    "义位归属标注明细", "语料核查统计", "弱路径率九词复核", "整词淘汰清单",
)


def extract_raw_sheets(data: bytes) -> Dict[str, List[List[str]]]:
    """d2 甄别结果 xlsx 的辅助 sheet 原样镜像（纯函数，零 DB）。

    batch88：① 页「义位池分表导出」原始数据页数据源——统计与甄别说明 /
    enTenTen21核查计划 / 整词淘汰清单等 7 个辅助 sheet 逐格字符串化镜像
    （数据行+标题行都保留，Excel 展示口径不丢上下文）；主清单两 sheet
    （保留/剔除义位清单）不镜像——它们已导入 hcd_senses，由平台侧分表页
    输出。文件无法解析或无匹配 sheet 返回 {}（调用方降级为空页+说明）。

    Returns:
        {sheet 名: [[单元格字符串, ...], ...]}——每个 sheet 全行镜像（空行
        保留原位，列数取该表最大列宽补齐空串）。
    """
    out: Dict[str, List[List[str]]] = {}
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        return out
    try:
        for name in wb.sheetnames:
            if not any(frag in name for frag in _RAW_SHEET_FRAGMENTS):
                continue
            ws = wb[name]
            rows: List[List[str]] = []
            for row in ws.iter_rows(values_only=True):
                cells = [_cell(c) for c in row]
                # 尾部全空列裁边（Excel 只读模式的 max_column 可能虚宽）
                while cells and not cells[-1]:
                    cells.pop()
                rows.append(cells)
            # 尾部全空行裁边
            while rows and not any(rows[-1]):
                rows.pop()
            if rows:
                out[name] = rows
    finally:
        wb.close()
    return _pad_rows(out)


def detect_kind(data: bytes) -> Optional[str]:
    """按 sheet 名自动识别文件类型：screening / coding / None（都不匹配）。"""
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True)
    except Exception:
        return None
    try:
        names = wb.sheetnames
    finally:
        wb.close()
    if any("保留义位清单" in n or "剔除义位清单" in n for n in names):
        return "screening"
    if any("语义特征标注编码表" in n for n in names):
        return "coding"
    return None


def _pad_rows(raw: Dict[str, List[List[str]]]) -> Dict[str, List[List[str]]]:
    """镜像行集列数补齐到同 sheet 内最大列宽（DataFrame 矩形化前置）。"""
    for name, rows in raw.items():
        width = max((len(r) for r in rows), default=0)
        for r in rows:
            r.extend([""] * (width - len(r)))
    return raw
