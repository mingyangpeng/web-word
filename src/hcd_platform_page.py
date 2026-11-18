"""人机协同范畴化词典建模平台页面 —— 英语移动动词试点（d2）三步建模链路。

页面结构 = 需求七步的 tab 化（开发需求.docx，data/d2/开发需求.docx）：

  ① 义位导入与甄别 —— file_uploader 导入预处理 Excel（义位池 + 原型/边界），
     逐条甄别判定（保留 [+运动][+路径] 物理自移 / 标记剔除），生成有效义位清单；
     最小单元是义位 sense，不导入词目。只把保留义位送入②。
  ② 语义特征标注 —— 编码手册（18 项：P5+M9+C1 共 15 项进聚类，A1-A3 构式论元
     3 项仅核验、禁止参与聚类），双人平台内协同标注（不隔离），每条修改版本留痕。
  ③ 信度核验 —— 分层随机抽样批次（默认 50 条、seed 留档可复现），副标注者
     平台内补标，Krippendorff's α（复用 reliability.compute_alpha），α≥0.7 达标，
     达标后导出最终语义特征矩阵。
  ④-⑦ 聚类与图谱 / 图式与释义模板 / 辅助模块 / 复现材料导出 —— 建设中占位
     （步骤 4-7 属后续批次；实现时避免与 cluster_analysis 重名冲突）。

权限口径（页面可见 = NEW_ROLES 登录可见；页内纵深防御）：
  导入 sys_admin/dict_admin；甄别判定 editor+；特征编码 annotator+
  （第二标注人即 annotator 角色账号）；批次/信度/导出 reviewer+。
"""

import hashlib
import io
import logging
from datetime import date
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from src import hcd_db, ui_kit
from src.db_utils import current_user as _current_user
from src.design_system import HEADER_H1, HEADER_H3, get_badge_html
from src.guards import require_role_interactive
from src.hcd_import import (detect_kind, parse_coding_workbook,
                            parse_screening_workbook)
from src.i18n import t as _t
from src.users_db import NEW_ROLES, effective_six_roles, list_users

logger = logging.getLogger(__name__)

LOGO_PATH = Path(__file__).parent / "static" / "hcd_logo.png"

# 权限口径（六角色名，见模块 docstring）
_ADMIN_ROLES = {"sys_admin", "dict_admin"}
_EDITOR_PLUS = {"sys_admin", "dict_admin", "reviewer", "editor"}
_CODER_PLUS = set(NEW_ROLES) - {"viewer"}
_REVIEWER_PLUS = {"sys_admin", "dict_admin", "reviewer"}

_MEMBER_BADGE_COLORS = {"原型成员": "#2f855a", "边界成员": "#c05621"}

# 甄别工作台显示列（释义截断展示，完整内容在义位卡/导出里）
_SCREENING_DEF_MAX = 60


def _user_name_map() -> Dict[int, str]:
    """users.id → username（hcd_* 表不 join users，展示名一律页面层解析）。"""
    try:
        return {int(u["id"]): u["username"] for u in list_users()}
    except Exception:
        return {}


def _gate(allowed: set, action: str) -> Optional[Dict[str, Any]]:
    """交互面角色闸门（页面统一包装）：通过返回会话用户，拒绝渲染 ⛔ 错误。

    require_role_interactive 抛 PermissionError 时按 template_engine 先例
    转 st.error 而非让异常冒到页面顶层。
    """
    try:
        return require_role_interactive(_current_user(), allowed=allowed,
                                        action=action)
    except PermissionError as e:
        st.error(f"⛔ {e}")
        return None


def render_hcd_platform_page() -> None:
    """页面入口：登录门 → 页头（logo + 标题）→ 七步 tab。"""
    me = _current_user()
    if not me:
        st.warning(_t("请先登录后再使用协同建模平台。"))
        return
    roles = effective_six_roles(me)

    _render_header()

    if not hcd_db.ensure_hcd_tables():
        st.warning(_t(
            "数据库暂不可用——建模平台功能降级（只读渲染，不丢数据）。",
            "Database unavailable — the modeling platform runs in degraded "
            "read-only mode (no data loss).",
        ))

    stats = hcd_db.get_pool_stats()
    tabs = st.tabs([
        _t("① 义位导入与甄别", "① Sense Import & Screening"),
        _t("② 语义特征标注", "② Feature Coding"),
        _t("③ 信度核验", "③ Reliability Check"),
        _t("④ 聚类与图谱", "④ Clustering & Graphs"),
        _t("⑤ 图式与释义模板", "⑤ Schemas & Templates"),
        _t("⑥ 辅助模块", "⑥ Auxiliary Modules"),
        _t("⑦ 复现材料导出", "⑦ Replication Export"),
    ])
    with tabs[0]:
        _render_tab_screening(roles, stats)
    with tabs[1]:
        _render_tab_annotation(me, roles)
    with tabs[2]:
        _render_tab_reliability(me, roles)
    with tabs[3]:
        _render_placeholder(
            "步骤 4 · 语义分析（第 5 章）",
            "Gower 相异度矩阵 + UPGMA 层次聚类 → 谱系树交互切割（k=5 探索性）"
            "→ medoid 原型识别 → MDS 义位图谱 → G3 闸门人工复核 merge/split/keep。"
            "前置条件：③ 信度达标并锁定编码矩阵。")
    with tabs[4]:
        _render_placeholder(
            "步骤 5 · 共享事件图式 + 释义模板（第 6 章）",
            "锁定子簇的共享母图式提取 → 多维释义模板生成（母图式 + 可变参数槽）"
            "→ 人工修订定稿（AI 仅参考草稿）→ 与 OALD10 释义对照出论文表 2 案例。")
    with tabs[5]:
        _render_placeholder(
            "步骤 6 · 配套辅助模块（第 7 章）",
            "搜索释义界面（四要素分解释义/词簇图/例句演示）、语料数据集界面"
            "（Sketch-Engine enTenTen21 Word Sketch 搭配 → 四类意象图式重心得分，"
            "仅辅助证据不自动赋值）、语义检索与知识图谱辅助辨析。")
    with tabs[6]:
        _render_placeholder(
            "步骤 7 · 导出全部复现材料（论文补充材料）",
            "义位甄别清单 / 完整标注表 / Krippendorff's α 信度报告 / Gower 距离矩阵"
            "与聚类输出 / 子簇成员与典型性 / 图式与释义模板样例——整套试点产物备份。"
            "前三步产物可先经③导出特征矩阵，其余待步骤 4-6 完成后开放。")


def _render_header() -> None:
    """页头：语义网络 + 词典 + 协同标注 logo（d2 需求参考图）+ H1 标题。"""
    head_l, head_r = st.columns([0.09, 0.91])
    with head_l:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), width=72)
    with head_r:
        title = _t("人机协同范畴化词典建模平台",
                   "Human-Machine Collaborative Categorization "
                   "Dictionary Modeling Platform")
        st.markdown(
            f"<h1 style='{HEADER_H1}'>🤝 {title}</h1>",
            unsafe_allow_html=True,
        )
        st.caption(_t(
            "英语移动动词试点（Levin 51 · 290 自移义位）：义位甄别 → 18 项语义特征"
            "标注 → Krippendorff's α 信度核验。最小单元是义位 sense，不是词目。",
            "English motion-verb pilot (Levin 51 · 290 self-motion senses): "
            "sense screening → 18 semantic features → Krippendorff's α reliability.",
        ))


def _render_placeholder(title: str, desc: str) -> None:
    """步骤 4-7 建设中占位（后续批次再接 i18n——渐进式口径）。"""
    st.markdown(f"<h3 style='{HEADER_H3}'>🚧 {title}</h3>",
                unsafe_allow_html=True)
    st.info(_t("该步骤属于后续批次（本次先完成前三步）。", "Planned for a later batch."))
    st.caption(desc)


# ============================================
# ① 义位导入与甄别
# ============================================

def _render_tab_screening(roles: set, stats: Dict[str, int]) -> None:
    """metrics 行 + 导入段（管理员）+ 甄别工作台。"""
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(_t("义位池总数", "Total senses"), stats["total"])
    m2.metric(_t("保留（有效义位清单）", "Retained"), stats["kept"])
    m3.metric(_t("剔除", "Rejected"), stats["rejected"])
    m4.metric(_t("已有人落码", "Coded (any coder)"), stats["coded"])

    if stats["total"] == 0:
        st.info(_t(
            "义位池为空：请管理员在下方导入 d2 预处理 Excel"
            "（第二阶段义位甄别结果.xlsx）。",
            "Sense pool is empty — an admin should import the d2 screening xlsx below.",
        ))

    if _ADMIN_ROLES & roles:
        _render_import_section()
    else:
        st.caption(_t("导入预处理 Excel 需 sys_admin / dict_admin 权限（当前账号不可见导入段操作）。"))

    st.markdown("---")
    _render_screening_workbench(roles)


def _render_import_section() -> None:
    """两个上传器：义位池（甄别结果）与编码表（原型/边界 + 备注）。"""
    with st.expander(f"📥 {_t('导入预处理 Excel（d2 资料包）', 'Import preprocessed Excel')}",
                     expanded=False):
        st.caption(_t(
            "判定口径：重导入不覆盖已存在义位的保留/剔除状态（平台内人工判定优先"
            "于文件初判）；只补元数据。最小单元是义位 sense。",
            "Re-import never overwrites manual judgments — metadata only.",
        ))

        up1 = st.file_uploader(
            _t("第二阶段义位甄别结果.xlsx（保留义位清单 + 剔除义位清单）",
               "Stage-2 screening result xlsx"),
            type=["xlsx"], key="hcd_up_screening")
        if up1 is not None:
            _render_screening_import(up1)

        st.markdown("")
        up2 = st.file_uploader(
            _t("语义特征标注编码表.xlsx（原型/边界成员 + 双证据备注）",
               "Coding sheet xlsx (membership + dual-evidence notes)"),
            type=["xlsx"], key="hcd_up_coding")
        if up2 is not None:
            _render_coding_import(up2)


def _render_screening_import(upfile: Any) -> None:
    """甄别结果 xlsx：解析预览 → 确认导入。"""
    data = upfile.getvalue()
    plan = parse_screening_workbook(data)
    if not plan["ok"]:
        st.error(plan["error"] or _t("解析失败", "Parse failed"))
        return
    kind = detect_kind(data)
    s = plan["stats"]
    st.success(_t(
        "解析成功：保留 {kept} / 剔除 {rejected} / 文件内重复键 {dup}（已去重）",
        "Parsed: kept {kept} / rejected {rejected} / dup keys {dup}",
    ).format(kept=s["kept"], rejected=s["rejected"], dup=s["duplicates"]))
    if plan["rejected_rows"]:
        st.warning(_t("存在缺义位标签的行（已排除）：", "Rows without sense label (skipped):"))
        st.dataframe(pd.DataFrame(plan["rejected_rows"]),
                     use_container_width=True, hide_index=True)
    if st.button(_t("确认导入义位池", "Confirm import"), key="hcd_btn_import_screening",
                 type="primary"):
        if _gate(_ADMIN_ROLES, "导入义位池") is None:
            return
        me = _current_user()
        counts = hcd_db.upsert_senses(plan["senses"])
        if counts is None:
            st.error(_t("导入失败（数据库异常），未写入任何行。", "Import failed (DB error)."))
            return
        batch_id = hcd_db.record_import_batch(
            upfile.name, kind or "screening", hashlib.sha256(data).hexdigest(),
            rows_total=len(plan["senses"]) + len(plan["rejected_rows"]),
            rows_ok=len(plan["senses"]), rows_rejected=len(plan["rejected_rows"]),
            detail={"stats": s, "counts": counts}, imported_by=me["id"])
        ui_kit.flash(_t(
            "义位池导入完成：新增 {ins}，元数据更新 {upd}（已存在行的判定状态不被覆盖）。"
            "导入批次 #{bid}",
            "Imported: {ins} new, {upd} metadata-updated (judgments untouched). Batch #{bid}",
        ).format(ins=counts["inserted"], upd=counts["updated"], bid=batch_id))
        # 不清空 uploader：widget 实例化后再改 session_state 会抛
        # StreamlitAPIException；文件留在上传器无害（upsert 幂等，重复确认
        # 只是 rowcount=0 的台账行）
        st.rerun()


def _render_coding_import(upfile: Any) -> None:
    """编码表 xlsx：解析预览 → 确认导入（只更新原型/边界 + 备注）。"""
    data = upfile.getvalue()
    plan = parse_coding_workbook(data)
    if not plan["ok"]:
        st.error(plan["error"] or _t("解析失败", "Parse failed"))
        return
    s = plan["stats"]
    st.success(_t(
        "解析成功：{total} 个义位（原型 {proto} / 边界 {bound}）",
        "Parsed: {total} senses (prototype {proto} / boundary {bound})",
    ).format(total=s["total"], proto=s["prototype"], bound=s["boundary"]))
    for w in plan["warnings"]:
        st.warning(w)
    if st.button(_t("确认导入原型/边界与备注", "Confirm membership & notes import"),
                 key="hcd_btn_import_coding", type="primary"):
        if _gate(_ADMIN_ROLES, "导入编码表元数据") is None:
            return
        me = _current_user()
        matched, missing = 0, []
        for row in plan["rows"]:
            if hcd_db.update_sense_metadata(
                    row["verb"], row["sense_index"], row["sense_label"],
                    row["membership"], row["membership_note"],
                    row["dual_evidence_note"]):
                matched += 1
            else:
                missing.append(row)
        hcd_db.record_import_batch(
            upfile.name, "coding", hashlib.sha256(data).hexdigest(),
            rows_total=len(plan["rows"]), rows_ok=matched,
            rows_rejected=len(missing),
            detail={"stats": s, "missing": missing[:20]}, imported_by=me["id"])
        ui_kit.flash(_t(
            "编码表元数据导入完成：更新 {n} 行（原型/边界 + 双证据备注）。",
            "Metadata imported: {n} rows updated.",
        ).format(n=matched))
        if missing:
            st.warning(_t(
                "以下义位不在义位池（先导入甄别结果 xlsx 再来）：",
                "Senses not in the pool (import the screening xlsx first):"))
            st.dataframe(pd.DataFrame(missing), use_container_width=True,
                         hide_index=True)
        # 不清空 uploader（同上：widget 态后置赋值会抛异常；upsert 幂等）
        st.rerun()


def _render_screening_workbench(roles: set) -> None:
    """逐条义位甄别判定（过滤 + data_editor 批量保存）。"""
    st.markdown(
        f"<h3 style='{HEADER_H3}'>{_t('🔎 甄别工作台', '🔎 Screening Workbench')}</h3>",
        unsafe_allow_html=True)
    st.caption(_t("保留 [+运动][+路径] 实体自主物理自移义位；标记剔除致使移动义、"
                  "抽象义、隐喻义。",
                  "Retain self-motion senses; reject causative/abstract/metaphoric."))
    can_edit = bool(_EDITOR_PLUS & roles)

    f1, f2, f3 = st.columns([1, 1.4, 1.4])
    with f1:
        sel_status = st.selectbox(_t("状态", "Status"),
                                  [_t("全部", "All"), "保留", "剔除"],
                                  key="hcd_scr_status")
    with f2:
        levin_opts = [_t("全部", "All")] + hcd_db.list_levin_classes()
        sel_levin = st.selectbox(_t("Levin 类别", "Levin class"), levin_opts,
                                 key="hcd_scr_levin")
    with f3:
        kw = st.text_input(_t("词目/义位标签搜索", "Search verb/label"),
                           key="hcd_scr_kw")

    rows = hcd_db.list_senses(
        status=None if sel_status in (_t("全部", "All"),) else sel_status,
        levin=None if sel_levin in (_t("全部", "All"),) else sel_levin,
        keyword=kw or None)
    if not rows:
        st.info(_t("没有匹配的义位。", "No matching senses."))
        return

    df = pd.DataFrame([{
        "id": r["id"],
        "词目": r["verb"],
        "Levin 类别": r["levin_class"] or "",
        "义项号": r["sense_index"],
        "义位标签": r["sense_label"],
        "释义": (r["definition"] or "")[:_SCREENING_DEF_MAX],
        "状态": r["status"],
        "剔除原因": r["reject_reason"] or "",
        "原型/边界": r["membership"] or "",
    } for r in rows])
    status_opts = ["保留", "剔除"]
    reason_opts = list(hcd_db.HCD_REJECT_REASONS)
    colcfg = {
        "id": st.column_config.NumberColumn(disabled=True),
        "词目": st.column_config.TextColumn(disabled=True),
        "Levin 类别": st.column_config.TextColumn(disabled=True),
        "义项号": st.column_config.TextColumn(disabled=True),
        "义位标签": st.column_config.TextColumn(disabled=True),
        "释义": st.column_config.TextColumn(disabled=True),
        "状态": st.column_config.SelectboxColumn(options=status_opts,
                                                 required=True),
        "剔除原因": st.column_config.SelectboxColumn(options=reason_opts),
        "原型/边界": st.column_config.TextColumn(disabled=True),
    }

    if not can_edit:
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.caption(_t("甄别判定修改需 editor 及以上权限（当前只读）。"))
        return

    # 编辑记忆按（行位,列）存储，换过滤条件行集变化会把旧编辑套到别的行
    # —— key 绑定过滤器组合，换过滤即换编辑器（旧编辑态随旧 key 丢弃）
    editor_key = (f"hcd_scr_editor_{sel_status}_{sel_levin}_"
                  f"{kw or ''}_{'edit' if can_edit else 'ro'}")
    edited = st.data_editor(
        df, use_container_width=True, hide_index=True, num_rows="fixed",
        column_config=colcfg, key=editor_key)
    changed: List[Tuple[int, str, Optional[str]]] = []
    reject_missing_reason = 0
    for _, row in edited.iterrows():
        orig = next(r for r in rows if r["id"] == int(row["id"]))
        new_status = row["状态"]
        new_reason = row["剔除原因"] or None
        # 需求口径：标记剔除须写剔除原因类型（保留行原因恒空）
        if new_status == "剔除" and not new_reason:
            reject_missing_reason += 1
        if new_status != orig["status"] or new_reason != (orig["reject_reason"] or None):
            changed.append((int(row["id"]), new_status, new_reason))
    if reject_missing_reason:
        st.warning(_t(
            "{n} 条改为「剔除」但未选剔除原因类型——补选后才能保存。",
            "{n} row(s) set to rejected without a reason — pick one to save.",
        ).format(n=reject_missing_reason))
    st.caption(_t(
        "修改「状态 / 剔除原因」列后点保存；{n} 处待保存。",
        "Edit Status / Reason columns then save; {n} pending change(s).",
    ).format(n=len(changed)))
    if st.button(_t("保存判定修改", "Save judgment changes"),
                 key="hcd_btn_save_judgment",
                 disabled=not changed or reject_missing_reason > 0):
        if _gate(_EDITOR_PLUS, "甄别判定修改") is None:
            return
        ok = sum(1 for sid, status, reason in changed
                 if hcd_db.update_sense_judgment(sid, status, reason))
        ui_kit.flash(_t("判定保存完成：{n} 条更新。", "Saved {n} judgment(s).").format(n=ok))
        st.rerun()


# ============================================
# ② 语义特征标注
# ============================================

def _sense_option_label(s: Dict[str, Any]) -> str:
    return (f"{s['verb']}｜义项{s['sense_index']}｜{s['sense_label']}"
            f"（{s['levin_class'] or '—'}）")


def _render_tab_annotation(me: Dict[str, Any], roles: set) -> None:
    """标注工作台：待标批次横幅 + 义位选择 + 18 项编码表单 + 进度。"""
    retained = hcd_db.list_senses(status="保留")
    if not retained:
        st.info(_t("保留义位清单为空——请先在「① 义位导入与甄别」导入。",
                   "No retained senses — import in tab ① first."))
        return

    _render_batch_banner(me)

    with st.expander(f"📖 {_t('编码手册总则（标注执行细则 · IAA 保障）', 'Codebook principles')}",
                     expanded=False):
        for p in hcd_db.HCD_CODEBOOK_PRINCIPLES:
            st.markdown(f"- {p}")

    coded_ids = set(hcd_db.get_coded_sense_ids(me["id"]))
    st.caption(_t(
        "本人已标 {done} / {total} 个保留义位。",
        "You have coded {done}/{total} retained senses.",
    ).format(done=len(coded_ids), total=len(retained)))
    st.progress(min(len(coded_ids) / max(len(retained), 1), 1.0))

    f1, f2 = st.columns(2)
    with f1:
        levin_opts = [_t("全部", "All")] + hcd_db.list_levin_classes()
        sel_levin = st.selectbox(_t("Levin 类别", "Levin class"), levin_opts,
                                 key="hcd_ann_levin")
    with f2:
        only_uncoded = st.checkbox(_t("仅看本人未标", "Only uncoded by me"),
                                   value=True, key="hcd_ann_uncoded")

    candidates = [s for s in retained
                  if (not only_uncoded or int(s["id"]) not in coded_ids)
                  and (sel_levin in (_t("全部", "All"),)
                       or s["levin_class"] == sel_levin)]
    if not candidates:
        st.success(_t("当前筛选下没有待标义位（本人已全部标注）。✅",
                      "Nothing left to code under current filters. ✅"))
        return

    sel = st.selectbox(
        _t("选择义位（最小单元 = 义位 sense）", "Pick a sense"),
        candidates, format_func=_sense_option_label, key="hcd_ann_sense")
    sense = hcd_db.get_sense(int(sel["id"]))
    if not sense:
        st.error(_t("义位读取失败。", "Failed to load the sense."))
        return

    _render_sense_card(sense)
    if _CODER_PLUS & roles:
        _render_coding_form(sense, me)
    else:
        st.caption(_t("特征编码保存需 annotator 及以上权限（当前只读浏览）。"))


def _render_batch_banner(me: Dict[str, Any]) -> None:
    """开放批次的待标横幅（平台内协同、不隔离——第二人据此补标）。"""
    for b in hcd_db.list_iaa_batches():
        if b["status"] != "open" or not b["coder_second_id"]:
            continue
        involved = (int(b["coder_second_id"]) == int(me["id"]))
        if not involved:
            continue
        st.warning(_t(
            "📌 抽样批次「{name}」待补标：副标注者（你）已标 {done}/{size} —— "
            "请标注下列抽样义位（与主标注者独立编码）。",
            "📌 Batch \"{name}\" pending: you (second coder) coded {done}/{size}.",
        ).format(name=b["name"], done=b["second_coded"], size=b["n_sample"]))


def _render_sense_card(sense: Dict[str, Any]) -> None:
    """义位卡：徽章 + 释义/例句 + 双证据备注。"""
    badge = ""
    if sense.get("membership"):
        color = _MEMBER_BADGE_COLORS.get(sense["membership"], "#4a5568")
        # get_badge_html 契约：text 须已 HTML 转义（membership 来自 DB）
        badge = "　" + get_badge_html(escape(str(sense["membership"])), color)
    title = escape(f"{sense['verb']}（义项{sense['sense_index']}）"
                   f"{sense['sense_label']}")
    st.markdown(f"<h3 style='{HEADER_H3}'>{title}{badge}</h3>",
                unsafe_allow_html=True)
    st.caption(f"{_t('Levin 类别', 'Levin class')}：{sense['levin_class'] or '—'}")
    if sense.get("definition"):
        st.markdown(f"**{_t('OALD10 释义', 'OALD10 definition')}**：{sense['definition']}")
    if sense.get("example"):
        st.markdown(f"**{_t('典型例句', 'Example')}**：*{sense['example']}*")
    if sense.get("membership_note"):
        st.caption(f"{_t('成员裁定说明', 'Membership note')}：{sense['membership_note']}")
    if sense.get("dual_evidence_note"):
        st.caption(f"{_t('双证据备注', 'Dual-evidence note')}：{sense['dual_evidence_note']}")


def _render_coding_form(sense: Dict[str, Any], me: Dict[str, Any]) -> None:
    """18 项特征赋值表单（P/M/C 六组分区 + A 仅核验组），保存 + 版本留痕。"""
    current = hcd_db.get_coding(int(sense["id"]), int(me["id"]))
    cur_feats: Dict[str, int] = current.get("features", {})
    values: Dict[str, int] = {}
    missing: List[str] = []

    st.markdown("---")
    sid = int(sense["id"])
    for feat in hcd_db.HCD_FEATURES:
        code = feat["code"]
        # 手册长文案（判定标准/示例/易错点）走 help 气泡：不给显式 en 参数
        # ——空串在 en 态原样返回（i18n.t 的 en is not None 分支），按渐进式
        # 回落中文
        help_text = (f"判定标准：{feat['standard']}\n\n典型示例：{feat['examples']}"
                     f"\n\n易错点：{feat['pitfall']}")
        only_verify = (_t("（仅核验，不进聚类矩阵）", "(verification only)")
                       if code == "A" and feat["kind"] == "value" else "")
        if feat["kind"] == "value":
            opt_vals = [v for v, _d in feat["options"]]
            opt_desc = {v: d for v, d in feat["options"]}
            idx = opt_vals.index(cur_feats[code]) if code in cur_feats else None
            pick = st.radio(
                f"{feat['label']}{only_verify}", opt_vals,
                format_func=lambda v: opt_desc[v], index=idx,
                horizontal=True, help=help_text, key=f"hcd_f_{code}_{sid}")
            if pick is None:
                missing.append(code)
            else:
                values[code] = int(pick)
        else:  # dummy 组：组名 + 手册 caption（checkbox 各自带子标签）
            st.markdown(f"**{feat['label']}{only_verify}**")
            cols = st.columns(len(feat["subs"]))
            for col, (sub, sub_label) in zip(cols, feat["subs"]):
                with col:
                    checked = st.checkbox(
                        sub_label,
                        value=bool(cur_feats.get(sub, 0)),
                        key=f"hcd_f_{sub}_{sid}")
                    values[sub] = 1 if checked else 0
            st.caption(_t(f"可多选。判定标准：{feat['standard']}｜"
                          f"易错点：{feat['pitfall']}"))
        st.markdown("")

    if missing:
        st.info(_t(
            "尚有 {n} 项量级特征未选（{codes}）——全部赋值后才能保存。",
            "{n} graded feature(s) unselected ({codes}) — required before saving.",
        ).format(n=len(missing), codes=", ".join(missing)))

    note_default = current.get("note") or ""
    note = st.text_input(
        _t("双证据备注（OALD 与语料分歧写此）", "Dual-evidence note"),
        value=note_default, key=f"hcd_ann_note_{sid}")

    for group_name, codes in (("M1 主体", ["M1a", "M1b", "M1c", "M1d"]),
                              ("M3 介质", ["M3a", "M3b", "M3c", "M3d"])):
        if not any(values.get(c) for c in codes):
            st.info(_t(
                "{group} 至少勾选一项（典型主体/介质；全部不适用时请备注说明）。",
                "At least one checkbox required for {group}.",
            ).format(group=group_name))
            missing.append(group_name)

    if st.button(_t("保存编码（覆盖更新 + 版本留痕）", "Save coding"),
                 key=f"hcd_btn_save_coding_{sid}", type="primary",
                 disabled=bool(missing)):
        if _gate(_CODER_PLUS, "特征编码保存") is None:
            return
        payload = {"features": values, "note": note or None}
        if hcd_db.save_coding(int(sense["id"]), int(me["id"]), payload,
                              editor_id=int(me["id"])):
            ui_kit.flash(_t(
                "编码已保存（{verb} 义项{idx}）：18 项写入 + 版本快照留痕。",
                "Coding saved for {verb} sense {idx}: 18 features + version snapshot.",
            ).format(verb=sense["verb"], idx=sense["sense_index"]))
            st.rerun()
        else:
            st.error(_t("保存失败（数据库异常），请重试。", "Save failed (DB error)."))

    _render_coding_versions(sense, me)


def _render_coding_versions(sense: Dict[str, Any], me: Dict[str, Any]) -> None:
    """当前义位、当前标注者的版本留痕列表（编辑人名经 users 列表解析）。"""
    versions = hcd_db.list_coding_versions(int(sense["id"]), int(me["id"]))
    if not versions:
        return
    name_by_id = {int(u["id"]): u["username"] for u in list_users()}
    with st.expander(_t(f"版本记录（{len(versions)}）", "Version history"),
                      expanded=False):
        for v in versions:
            p = v.get("payload") or {}
            feats = p.get("features", {})
            brief = "，".join(
                f"{c}={feats[c]}" for c in hcd_db.HCD_CLUSTERING_CODES
                if c in feats)
            editor_id = v.get("editor_id")
            editor = name_by_id.get(int(editor_id), f"#{editor_id}") \
                if editor_id else "—"
            st.caption(f"#{v['id']} · {v['created_at']} · "
                       f"{_t('操作人', 'editor')} {editor} · "
                       f"{_t('聚类特征', 'clustering')} [{brief}]")


# ============================================
# ③ 信度核验
# ============================================

def _render_tab_reliability(me: Dict[str, Any], roles: set) -> None:
    """批次管理（reviewer+）+ 覆盖率 + 运行 α + 报告 + 导出闸门。"""
    can_manage = bool(_REVIEWER_PLUS & roles)
    if can_manage:
        _render_batch_creator(me)

    batches = hcd_db.list_iaa_batches()
    if not batches:
        st.info(_t(
            "暂无抽样批次——reviewer 及以上可创建（默认 50 条分层随机抽样，"
            "seed 留档可复现）。",
            "No batch yet — reviewer+ can create one (stratified random, default 50).",
        ))
        return

    names = _user_name_map()
    labels = {
        b["id"]: (f"#{b['id']} {b['name']}（样本 {b['n_sample']} · "
                  f"主标 {names.get(int(b['coder_primary_id']), b['coder_primary_id'])}"
                  + (f" · 副标 {names.get(int(b['coder_second_id']), b['coder_second_id'])}"
                     if b["coder_second_id"] else "")
                  + (" · " + _t("已达标", "passed") if hcd_db.batch_has_passed(b["id"]) else "")
                  + "）")
        for b in batches
    }
    sel_id = st.selectbox(_t("选择批次", "Select batch"), list(labels.keys()),
                          format_func=lambda k: labels[k], key="hcd_rel_batch")
    batch = hcd_db.get_iaa_batch(sel_id)
    if not batch:
        st.error(_t("批次读取失败。", "Failed to load the batch."))
        return

    _render_batch_report(batch, me, can_manage)


def _render_batch_creator(me: Dict[str, Any]) -> None:
    """创建抽样批次表单。"""
    with st.expander(f"➕ {_t('创建抽样批次（Levin 分层随机）', 'Create sampling batch')}",
                     expanded=False):
        st.caption(_t(
            "抽样规模建议 50 条（≈17%，每 Levin 亚类至少 2 条；Krippendorff 试点"
            "底线约 30、发表级建议 50+）。seed 固定可复现，抽样清单落库留档。",
            "Recommended sample size 50 (stratified by Levin class; seed recorded).",
        ))
        c1, c2 = st.columns(2)
        with c1:
            name = st.text_input(_t("批次名", "Batch name"),
                                 value=_t("论文试点抽样50", "Pilot sample 50"),
                                 key="hcd_bat_name")
            size = st.number_input(_t("抽样条数", "Sample size"), min_value=10,
                                   max_value=200, value=50, step=5,
                                   key="hcd_bat_size")
        with c2:
            seed = st.number_input(_t("随机种子", "Random seed"), min_value=1,
                                   max_value=999999, value=2026,
                                   key="hcd_bat_seed")
            # 有效六角色口径（users_roles 叠加授权 + legacy admin 折算都不漏），
            # 与页内 _CODER_PLUS 同源——只按 legacy role 过滤会漏叠加授权账号
            _allowed = _CODER_PLUS
            users = [u for u in list_users()
                     if u.get("active")
                     and (effective_six_roles(u) & _allowed)]
            if not users:
                st.error(_t("用户表不可用或无标注角色账号。", "No annotator accounts."))
                return

            def _user_label(u: Dict[str, Any]) -> str:
                return f"{u['username']}（{u['display_name']}）"

            def _second_label(u: Optional[Dict[str, Any]]) -> str:
                return (_t("自动绑定", "auto-bind") if u is None
                        else _user_label(u))

            second_options: List[Optional[Dict[str, Any]]] = [None] + list(users)
            primary = st.selectbox(_t("主标注者", "Primary coder"), users,
                                   format_func=_user_label, key="hcd_bat_primary")
            second = st.selectbox(
                _t("副标注者（可空 = 首个补标者自动绑定）", "Second coder (optional)"),
                second_options, format_func=_second_label, key="hcd_bat_second")

        if st.button(_t("创建批次并抽样", "Create batch & sample"),
                     key="hcd_btn_create_batch", type="primary"):
            actor = _gate(_REVIEWER_PLUS, "创建抽样批次")
            if actor is None:
                return
            batch_id = hcd_db.create_iaa_batch(
                name, int(size), int(seed), int(primary["id"]),
                int(second["id"]) if second else None,
                created_by=int(actor["id"]))
            if batch_id:
                ui_kit.flash(_t(
                    "批次 #{id} 创建完成：分层抽样 {n} 条（seed={seed}）。",
                    "Batch #{id} created: {n} senses sampled (seed={seed}).",
                ).format(id=batch_id, n=size, seed=seed))
                st.rerun()
            else:
                st.error(_t("创建失败（保留义位为空或数据库异常）。", "Create failed."))


def _render_batch_report(batch: Dict[str, Any], me: Dict[str, Any],
                         can_manage: bool) -> None:
    """批次覆盖率 + 运行按钮 + α 报告 + 历史运行 + 导出。"""
    m1, m2, m3 = st.columns(3)
    m1.metric(_t("抽样样本", "Sample"), batch["n_sample"])
    m2.metric(_t("主标注者已标", "Primary coded"),
              f"{batch.get('primary_coded', 0)}/{batch['n_sample']}",
              delta=None)
    m3.metric(_t("副标注者已标", "Second coded"),
              f"{batch.get('second_coded', 0)}/{batch['n_sample']}")
    if not batch["coder_second_id"]:
        st.caption(_t(
            "副标注者未绑定：任何非主标注者账号在②里标注批次内义位即自动绑定。",
            "Second coder auto-binds on first coding by a non-primary account.",
        ))

    if can_manage:
        if st.button(_t("运行信度计算（Krippendorff's α）", "Run reliability"),
                     key=f"hcd_btn_run_{batch['id']}", type="primary"):
            result = hcd_db.compute_batch_reliability(int(batch["id"]),
                                                      computed_by=int(me["id"]))
            if result.get("ok"):
                ui_kit.flash(_t(
                    "α 计算完成：overall={ov}（{passed}）。",
                    "α computed: overall={ov} ({passed}).",
                ).format(ov=result["overall_alpha"],
                         passed=_t("达标", "passed") if result["passed"]
                         else _t("未达标", "below threshold")))
                st.rerun()
            else:
                st.error(result.get("error") or _t("计算失败。", "Computation failed."))

    runs = hcd_db.list_iaa_runs(int(batch["id"]))
    if not runs:
        st.info(_t("尚未运行信度计算。", "No reliability run yet."))
        return
    latest = runs[0]
    _render_alpha_report(latest, batch)
    with st.expander(_t(f"历史运行（{len(runs)}）", "Run history"), expanded=False):
        st.dataframe(pd.DataFrame([{
            "运行": f"#{r['id']}",
            _t("时间", "time"): r["computed_at"],
            _t("overall α", "overall α"): r["overall_alpha"],
            _t("达标", "passed"): _t("✅ 是", "✅ yes") if r["passed"]
            else _t("❌ 否", "❌ no"),
            _t("冲突条目", "conflicts"): len(r.get("conflicts") or []),
        } for r in runs]), use_container_width=True, hide_index=True)

    _render_matrix_export(batch, latest)


def _render_alpha_report(run: Dict[str, Any], batch: Dict[str, Any]) -> None:
    """α 报告：overall 徽章 + 逐特征条形图（0.7 达标线）+ 冲突清单。"""
    overall = run.get("overall_alpha")
    passed = bool(run.get("passed"))
    color = "#2f855a" if passed else "#c53030"
    st.markdown(
        f"**{_t('整体信度', 'Overall α')}**　"
        + get_badge_html(
            f"overall α = {'—' if overall is None else f'{overall:.3f}'}"
            f"（{_t('达标', 'passed') if passed else _t('未达标', 'below')}）",
            color)
    )
    st.caption(_t(
        "达标线 α ≥ 0.7；overall = 各特征可算 α 的均值（与平台信度报告同口径）。"
        "未达标：回看冲突义位 → 修订特征定义/重新标注 → 再次运行。",
        "Threshold α ≥ 0.7; overall = mean of computable per-feature α.",
    ))

    per_feature = run.get("per_feature") or {}
    if per_feature:
        _per_feature_chart(per_feature)

    conflicts = run.get("conflicts") or []
    st.markdown(
        f"<h3 style='{HEADER_H3}'>⚔️ {_t('冲突条目清单', 'Conflict List')}"
        f"（{len(conflicts)}）</h3>", unsafe_allow_html=True)
    if conflicts:
        st.dataframe(pd.DataFrame([{
            _t("词目", "verb"): c.get("verb"),
            _t("义位", "sense"): c.get("sense_label"),
            _t("特征", "feature"): c.get("code"),
            _t("双方取值", "values"): " vs ".join(
                f"{k}={v}" for k, v in (c.get("values") or {}).items()),
        } for c in conflicts]), use_container_width=True, hide_index=True)
    else:
        st.success(_t("无冲突条目（两套编码完全一致或尚无成对数据）。",
                      "No conflicts."))


def _per_feature_chart(per_feature: dict) -> None:
    """逐特征 α 条形图（<0.7 红 / ≥0.7 绿 + 0.7 虚线；无 plotly 退 st.bar_chart）。"""
    names = list(per_feature.keys())
    values = [0.0 if v is None else float(v) for v in per_feature.values()]
    try:
        import plotly.graph_objects as go

        colors = ["#c53030" if (per_feature[n] is None
                                or per_feature[n] < hcd_db.LOW_ALPHA_THRESHOLD)
                  else "#2f855a" for n in names]
        fig = go.Figure(go.Bar(
            x=names, y=values, marker_color=colors,
            text=[("—" if per_feature[n] is None else f"{per_feature[n]:.3f}")
                  for n in names],
            textposition="outside",
        ))
        fig.add_hline(y=hcd_db.LOW_ALPHA_THRESHOLD, line_dash="dash",
                      line_color="#c05621",
                      annotation_text=f"{hcd_db.LOW_ALPHA_THRESHOLD} "
                                      f"{_t('达标线', 'threshold')}")
        fig.update_layout(yaxis_range=[-0.1, 1.1],
                          yaxis_title="Krippendorff's α",
                          height=380, margin=dict(l=10, r=10, t=30, b=10))
        st.plotly_chart(fig, use_container_width=True)
    except ImportError:
        st.bar_chart(pd.Series(values, index=names))


# 编码表导出列序（与 d2 语义特征标注编码表.xlsx 原列序一致）
_EXPORT_COLUMNS = (
    ["序号", "词目", "Levin 类别", "OALD10 义项号", "义位标签",
     "OALD10 释义", "OALD10 典型例句"]
    + hcd_db.HCD_CODES
    + ["原型/边界成员", "双证据备注", "标注者"]
)


def _render_matrix_export(batch: Dict[str, Any], latest_run: Dict[str, Any]) -> None:
    """导出最终英语语义特征矩阵（达标闸门：最新运行 passed 才开放）。"""
    st.markdown(
        f"<h3 style='{HEADER_H3}'>📤 {_t('导出最终语义特征矩阵', 'Export Final Feature Matrix')}</h3>",
        unsafe_allow_html=True)
    if _gate(_REVIEWER_PLUS, "导出最终特征矩阵") is None:
        return
    passed = bool(latest_run.get("passed"))
    primary_id = int(batch["coder_primary_id"])
    primary_name = _user_name_map().get(primary_id, str(primary_id))
    if not passed:
        st.caption(_t(
            "导出闸门：批次最新运行 α 未达标（或未运行）——修订冲突后再运行，"
            "达标后此处开放下载。",
            "Export gated: latest run below threshold — revise conflicts and rerun.",
        ))
        return
    rows = hcd_db.get_matrix_rows(primary_id)
    if not rows:
        st.warning(_t("矩阵行读取失败或义位池为空。", "No matrix rows."))
        return
    incomplete = [r for r in rows
                  if any(c not in (r.get("features") or {})
                         for c in hcd_db.HCD_CODES)]
    if incomplete:
        st.warning(_t(
            "{n} 个保留义位尚无主标注者完整编码（导出矩阵中这些特征留空）。",
            "{n} retained senses lack complete coding by the primary coder.",
        ).format(n=len(incomplete)))

    buf = io.BytesIO()
    out_rows = []
    for i, r in enumerate(rows, start=1):
        feats = r.get("features") or {}
        member = r.get("membership") or ""
        if member and r.get("membership_note"):
            member = f"{member}（{r['membership_note']}）"
        out_rows.append({
            "序号": i, "词目": r["verb"], "Levin 类别": r["levin_class"] or "",
            "OALD10 义项号": r["sense_index"], "义位标签": r["sense_label"],
            "OALD10 释义": r["definition"] or "",
            "OALD10 典型例句": r["example"] or "",
            **{c: feats.get(c) for c in hcd_db.HCD_CODES},
            "原型/边界成员": member,
            "双证据备注": r.get("coding_note") or "",
            "标注者": primary_name,
        })
    pd.DataFrame(out_rows, columns=_EXPORT_COLUMNS).to_excel(
        buf, index=False, engine="openpyxl")
    st.download_button(
        _t("下载最终英语语义特征矩阵（xlsx）", "Download final feature matrix (xlsx)"),
        data=buf.getvalue(),
        file_name=f"英语移动动词语义特征矩阵_{date.today().isoformat()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="hcd_btn_export_matrix")
    st.caption(_t(
        "矩阵口径：290 保留义位 × 18 编码列（P5+M9+C1 共 15 列进 Gower 矩阵，"
        "A1-A3 仅核验）；取主标注者编码；批次运行 #{run} 达标（α={ov}）。",
        "Matrix: retained senses × 18 columns; primary coder's coding.",
    ).format(run=latest_run["id"], ov=latest_run.get("overall_alpha")))
