"""人机协同范畴化词典建模平台页面 —— 英语移动动词试点（d2）七步建模链路。

页面结构 = 需求七步的 tab 化（开发需求.docx，data/d2/开发需求.docx）：

  ① 义位导入与甄别 —— file_uploader 导入预处理 Excel（义位池 + 原型/边界），
     逐条甄别判定（保留 [+运动][+路径] 物理自移 / 标记剔除），生成有效义位清单；
     最小单元是义位 sense，不导入词目。只把保留义位送入②。
  ② 语义特征标注 —— 编码手册（19 项：P5+M10+C1 共 16 项进聚类，A1-A3 构式论元
     3 项仅核验、禁止参与聚类），双人平台内协同标注（不隔离），每条修改版本留痕。
  ③ 信度核验 —— 分层随机抽样批次（默认 50 条、seed 留档可复现），副标注者
     平台内补标，Krippendorff's α（复用 reliability.compute_alpha），α≥0.7 达标，
     达标后导出最终语义特征矩阵。
  ④ 聚类与图谱 —— 步骤 4 已实装（batch64）：Gower+UPGMA 谱系树交互切割
     （k=5 探索性）→ medoid 三分位原型/次典型/边缘 → MDS 义位图谱 →
     G3 分立复核 merge/split/keep → 簇锁定（α 达标硬闸，锁定簇流入⑥）。
  ⑤ 语义检索、可视化与语料证据模块（原辅助模块 / 需求步骤 6）—— 口径说明卡
     + 以句搜义/知识图谱/语料数据集四页跳转 + 词目层语料证据，只作辅助核验，
     不进主建模链路产出。
  ⑥ 图式与释义模板 —— 步骤 5 已实装（batch65）：母图式提炼 + 范畴化模板 +
     人工修订留痕（template_revisions 复用，零新表），只消费已锁定簇。
  ⑦ 复现材料导出 —— 步骤 7 已实装（batch65）：甄别清单/标注表/α 报告/
     聚类输出/Gower 矩阵/子簇典型性/模板样例七件套（reviewer+）。

权限口径（页面可见 = NEW_ROLES 登录可见；页内纵深防御）：
  导入 sys_admin/dict_admin；甄别判定 editor+；特征编码 annotator+
  （第二标注人即 annotator 角色账号）；批次/信度/导出 reviewer+。
"""

import hashlib
import io
import json
import logging
from datetime import date, datetime
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from src import (hcd_ai, hcd_cluster, hcd_db, hcd_template,
                 hcd_typicality, ui_kit)
from src.mysql_db import (get_corpus_schema_evidence,  # 语料证据只读小段（辅助模块）
                          get_corpus_schema_scores, get_corpus_word_stats)
from src.cluster_analysis import (  # 纯渲染件复用（其 cs 取数不进 hcd 链路）
    RECUT_K_MAX,
    _render_tier_bars,  # noqa: PLC2701 —— 项目内复用，消费本模块产出的 ranking 形状
)
from src.db_utils import current_user as _current_user
from src.design_system import HEADER_H1, HEADER_H3, get_badge_html
from src.guards import require_role_interactive
from src.hcd_import import parse_coding_workbook, parse_screening_workbook
from src.i18n import t as _t
from src.users_db import NEW_ROLES, effective_six_roles, list_users

logger = logging.getLogger(__name__)

LOGO_PATH = Path(__file__).parent / "static" / "hcd_logo.png"

# 权限口径（六角色名，见模块 docstring）
_ADMIN_ROLES = {"sys_admin", "dict_admin"}
_EDITOR_PLUS = {"sys_admin", "dict_admin", "reviewer", "editor"}
_CODER_PLUS = set(NEW_ROLES) - {"viewer"}
_REVIEWER_PLUS = {"sys_admin", "dict_admin", "reviewer"}
# 模板修订角色（与 template_revision_db.CAN_REVISE_ROLES 同源对齐——P1-6）
_REVISE_ROLES = {"editor", "reviewer", "dict_admin"}

# 甄别工作台显示列（释义截断展示，完整内容在义位卡/导出里）
_SCREENING_DEF_MAX = 60
# 跨行批量编辑判定（expander 网格）屏蔽开关——置 True 可恢复备用通道
_SCREENING_BATCH_EDITOR_ENABLED = False

# batch91：义位池分表导出——页序（完整义位=全库全字段镜像 + 四张状态分表；
# 未处理=甄别状态未处理；待落码=保留但无人落码，原「未处理」页口径更名）
_POOL_EXPORT_SHEETS = ("完整义位", "保留", "剔除", "未处理", "待落码")


def _pool_export_row(r: Dict[str, Any]) -> Dict[str, Any]:
    """义位池导出统一行构型（四页共用；全字段不截断，含台账三列）。"""
    return {
        "ID": int(r["id"]), "词目": r["verb"],
        "Levin 类别": r["levin_class"] or "",
        "义项号": r["sense_index"], "义位标签": r["sense_label"],
        "OALD10 释义": r["definition"] or "",
        "OALD10 典型例句": r["example"] or "",
        "状态": r["status"], "剔除原因": r["reject_reason"] or "",
        "原型/边界成员": r["membership"] or "",
        "原型/边界说明": r["membership_note"] or "",
        "双证据备注": r["dual_evidence_note"] or "",
        "来源": r.get("source") or "",
        "导入批次": (f"#{int(r['import_batch_id'])}"
                    if r.get("import_batch_id") else ""),
        "创建时间": r.get("created_at") or "",
        "更新时间": r.get("updated_at") or "",
    }


def _pool_export_sheet_rows(
        senses: List[Dict[str, Any]],
        coded_any_ids: set) -> Dict[str, List[Dict[str, Any]]]:
    """按导出页切分义位池行集（纯函数，供沙箱测试锚定口径；batch91 五页）。

    完整义位 = 全库全行（含剔除行——单一事实源镜像）；保留 / 剔除 /
    未处理按状态直切（未处理 = 尚未人工处理确认）；待落码 = 保留但任何
    标注者（含 AI/演示）均未落码。各页保持 list_senses 的词目+义项号
    稳定排序。
    """
    retained = [r for r in senses if r["status"] == "保留"]
    rejected = [r for r in senses if r["status"] == "剔除"]
    unprocessed = [r for r in senses if r["status"] == "未处理"]
    pending = [r for r in retained if int(r["id"]) not in coded_any_ids]
    return {
        "完整义位": [_pool_export_row(r) for r in senses],
        "保留": [_pool_export_row(r) for r in retained],
        "剔除": [_pool_export_row(r) for r in rejected],
        "未处理": [_pool_export_row(r) for r in unprocessed],
        "待落码": [_pool_export_row(r) for r in pending],
    }


def _pool_export_xlsx(senses: List[Dict[str, Any]],
                      coded_any_ids: set) -> bytes:
    """义位池分表导出 xlsx 序列化（单文件四页，页序 = _POOL_EXPORT_SHEETS）。"""
    split = _pool_export_sheet_rows(senses, coded_any_ids)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name in _POOL_EXPORT_SHEETS:
            pd.DataFrame(split[name]).to_excel(
                writer, sheet_name=name, index=False)
    return buf.getvalue()


def _checklist_export_rows(
        rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """清单导出行构型（batch91 纯函数锚）：ID/义位/Levin/标注状态/AI 初始标注。

    入参 = 清单当前视图行（已按 全部/仅已标注/仅未标注 过滤）。标注状态按
    所选标注人的落码派生（与清单勾选框同口径，非手勾状态）；无 AI 初始
    标注显示 —。
    """
    return [{"ID": int(r["id"]), "义位": r["义位"], "Levin": r["Levin"],
             "标注状态": "已标注" if r["已标注"] else "未标注",
             "AI 初始标注": r["AI 初始标注"] or "—"} for r in rows]


def _checklist_export_xlsx(rows: List[Dict[str, Any]],
                           view_name: str) -> bytes:
    """清单当前视图导出 xlsx 序列化（单页，页名 = 视图名；空视图仍有表头）。"""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(
            _checklist_export_rows(rows),
            columns=["ID", "义位", "Levin", "标注状态", "AI 初始标注"],
        ).to_excel(writer, sheet_name=view_name, index=False)
    return buf.getvalue()


def _user_name_map() -> Dict[int, str]:
    """users.id → username（hcd_* 表不 join users，展示名一律页面层解析；
    演示标注者（coder_id=-1/-2）非真实账号，页面层命名）。"""
    demo = {**hcd_db.DEMO_CODER_NAMES, **hcd_db.AI_CODER_NAMES}
    try:
        demo.update({int(u["id"]): u["username"] for u in list_users()})
    except Exception:
        pass
    return demo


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


def _tab_index_from_query(value: Any, n_tabs: int) -> int:
    """URL hcd_tab → 页签索引（batch111 首次点击跳转修复；纯函数供锚）。

    Streamlit 1.57 的 ``query_params.get`` 在多值/重复键时返回 list（如
    ``['4']``），旧代码 ``int(list)`` 抛 TypeError → 落 except 取 default=0
    → 首次点击保存按钮触发 rerun 时页签被 default 拉回①。统一取值：list
    取首个元素再转 int，越界夹到 [0, n_tabs-1]，非法值兜 0。
    """
    try:
        if isinstance(value, (list, tuple)):
            value = value[0] if value else 0
        return min(max(int(value or 0), 0), max(n_tabs - 1, 0))
    except (TypeError, ValueError, IndexError):
        return 0


def _hcd_tab_labels() -> list:
    """七步页签标签（batch119：⑤/⑥ 对调后的单一事实源，供回归锚点）。"""
    return [
        _t("① 义位导入与甄别", "① Sense Import & Screening"),
        _t("② 语义特征标注", "② Feature Coding"),
        _t("③ 信度核验", "③ Reliability Check"),
        _t("④ 聚类与图谱", "④ Clustering & Graphs"),
        _t("⑤ 语义检索、可视化与语料证据模块",
           "⑤ Semantic Search, Visualization & Corpus Evidence"),
        _t("⑥ 图式与释义模板", "⑥ Schemas & Templates"),
        _t("⑦ 复现材料导出", "⑦ Replication Export"),
        _t("⑧ 范畴化释义", "⑧ Categorized Definitions"),
    ]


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
    # batch92 页签持久化：st.tabs（1.57）的选中态追踪须显式 on_change="rerun"
    # （默认 "ignore" 纯前端切换，服务端永远不知道当前页签）；key 的会话值
    # 是**活动页签标签**、default 接收标签。URL query param 存索引（语言无
    # 关）：刷新按索引取当前语言标签落回原页签；换语言后旧标签失配由
    # default（同一索引）兜回。切换即 rerun（各页签内容本就每轮全量渲染，
    # 只多一次往返）。
    _labels = _hcd_tab_labels()
    _default_tab = _tab_index_from_query(
        st.query_params.get("hcd_tab", 0), len(_labels))
    tabs = st.tabs(_labels, key="hcd_tab",
                   default=_labels[_default_tab],
                   on_change="rerun")
    try:
        _cur_label = st.session_state.get("hcd_tab")
        if _cur_label in _labels:
            _cur_idx = _labels.index(_cur_label)
            if str(_cur_idx) != st.query_params.get("hcd_tab"):
                st.query_params["hcd_tab"] = str(_cur_idx)
    except Exception:  # noqa: BLE001 —— 地址栏同步失败不影响功能
        pass
    with tabs[0]:
        _render_tab_screening(roles, stats)
    with tabs[1]:
        _render_tab_annotation(me, roles)
    with tabs[2]:
        _render_tab_reliability(me, roles)
    with tabs[3]:
        _render_tab_clustering(me, roles)
    with tabs[4]:
        _render_tab_auxiliary()
    with tabs[5]:
        _render_tab_templates(me, roles)
    with tabs[6]:
        _render_tab_replication(me, roles)
    with tabs[7]:
        _render_tab_categorized_definitions(me, roles)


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
            "英语移动动词试点（Levin 51 · 290 自移义位）：义位甄别 → 19 项语义特征"
            "标注 → Krippendorff's α 信度核验。最小单元是义位 sense，不是词目。",
            "English motion-verb pilot (Levin 51 · 290 self-motion senses): "
            "sense screening → 19 semantic features → Krippendorff's α reliability.",
        ))


# ============================================
# ① 义位导入与甄别
# ============================================

def _dummy_write_value(checked: bool, group_ever_coded: bool) -> Optional[int]:
    """哑变量单格写入裁定（batch75 H3；纯函数供回归锚）。

    勾选 → 1（判定为是，恒写）；未勾且组内曾自编码 → 0（显式裁定/纠偏，
    组内语境有效）；未勾且全组从未自编码 → None（未判读不写入——此前恒写
    0，双人各自未判的 0 对 0 会虚增逐特征 α、污染 G3 达标基线）。
    """
    if checked:
        return 1
    return 0 if group_ever_coded else None


def _render_tab_screening(roles: set, stats: Dict[str, int]) -> None:
    """metrics 行 + 导入段（管理员）+ 甄别工作台。"""
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric(_t("义位池总数", "Total senses"), stats["total"])
    m2.metric(_t("未处理", "Unprocessed"), stats["unprocessed"])
    m3.metric(_t("保留（有效义位清单）", "Retained"), stats["kept"])
    m4.metric(_t("剔除", "Rejected"), stats["rejected"])
    m5.metric(_t("已有人落码", "Coded (any coder)"), stats["coded"])
    # batch73 P2-7 页面侧收尾：构成分列（真实/AI 初始/演示）——演示数据
    # 不混入真实进度展示（coded=去重 sense 合计，三维按 coder 类别计数，
    # 一义位多类落码会同时计入多组，故只作构成展示不求和回写）
    if stats["coded"]:
        st.caption(_t(
            "落码构成：真实账号 {real} ｜ AI 初始标注 {ai} ｜ 演示 {demo}"
            "（按「义位×落码者」对计数：一义位可多类并存、合计不等于左侧"
            "「已有人落码」的去重义位数；演示数据不计入真实标注进度）",
            "Composition by (sense × coder) pairs: one sense may appear in "
            "several classes, so the sum need not equal the distinct-sense "
            "count above; demo codings excluded from real progress.",
        ).format(real=stats["coded_real"], ai=stats["coded_ai"],
                 demo=stats["coded_demo"]))

    if stats["total"] == 0:
        st.info(_t(
            "义位池为空：请管理员在下方导入 d2 预处理 Excel"
            "（第二阶段义位甄别结果.xlsx）。",
            "Sense pool is empty — an admin should import the d2 screening xlsx below.",
        ))

    _render_pool_export(roles, stats)

    if _ADMIN_ROLES & roles:
        _render_import_section()
    else:
        st.caption(_t("导入预处理 Excel 需 sys_admin / dict_admin 权限（当前账号不可见导入段操作）。"))

    st.markdown("---")
    _render_screening_workbench(roles)

    # ①-B seed 驱动编码属性归纳（批次 124：分域码本 + 全量重编码，折叠不扰主流程）
    st.markdown("---")
    _render_seed_codebook_section(roles)


def _render_seed_codebook_section(roles: set) -> None:
    """①-B：分域码本状态 + 全量重编码统计 + 逐条人工修订（AI 草稿可改）。"""
    from src import hcd_seed_codebook as sc
    with st.expander(_t("①-B 编码属性归纳（seed 驱动 · 分域码本）",
                        "①-B Seed-driven codebook"), expanded=False):
        book = sc.get_active_codebook()
        if not book:
            st.info(_t(
                "尚无生效分域码本——先用 ①-B 导入脚本落码本并重编码。",
                "No active seed codebook yet."))
            return
        b = book["payload"] or {}
        st.caption(_t(
            "生效码本 **{v}** · {n} 义位 · {d} 域（seed 抽小样本→AI列属性→人工改并→抽象通用码→全量重编码）。"
            "通用 18/19 码不变，此处为域内细码。",
            "Active codebook {v}: {n} senses, {d} domains.",
        ).format(v=book["version"], n=book["n_senses"],
                 d=len(b.get("domains") or {})))
        sts = sc.stats(int(book["id"]))
        c1, c2, c3 = st.columns(3)
        c1.metric(_t("已重编码", "Coded"), sts["n"])
        c2.metric(_t("人工修订", "Human-edited"), sts["human_n"])
        c3.metric(_t("覆盖域", "Domains"), sts["domains"])
        if sts["by_domain"]:
            st.bar_chart({r["domain"]: int(r["n"]) for r in sts["by_domain"]})
        if not (_REVIEWER_PLUS & roles):
            st.caption(_t("逐条修订需 reviewer 及以上权限。"))
            return
        rows = sc.list_codings(int(book["id"]), limit=1000)
        if not rows:
            st.info(_t("码本下暂无重编码结果。"))
            return
        st.markdown(f"<h3 style='{HEADER_H3}'>逐条人工修订（AI 草稿可改）</h3>",
                    unsafe_allow_html=True)
        dom_opts = sorted({str(r["domain"]) for r in rows
                           if r.get("domain")})
        pick = st.selectbox(
            _t("按义位定位", "Locate sense"),
            [int(r["sense_id"]) for r in rows],
            format_func=lambda sid: next(
                f"{r['verb']}-{r['sense_index']} {r['sense_label']}"
                for r in rows if int(r["sense_id"]) == sid),
            key="hcd_seed_pick")
        cur = next(r for r in rows if int(r["sense_id"]) == pick)
        st.caption(str(cur.get("definition") or ""))
        dcols = st.columns(6)
        vals = []
        fields = [
            ("域", "domain", dom_opts),
            ("步态 G", "gait_code", sorted({str(r["gait_code"]) for r in rows})),
            ("路径 R", "path_code", sorted({str(r["path_code"]) for r in rows})),
            ("情态 M", "manner_code", sorted({str(r["manner_code"]) for r in rows})),
            ("参与者 A", "actor_code", sorted({str(r["actor_code"]) for r in rows})),
            ("社会 S", "social_code", sorted({str(r["social_code"]) for r in rows})),
        ]
        for col, (label, key, opts) in zip(dcols, fields):
            current = str(cur.get(key) or "")
            choices = opts if current in opts else [current] + opts
            with col:
                vals.append(st.selectbox(
                    label, choices,
                    index=choices.index(current) if current in choices else 0,
                    key=f"hcd_seed_edit_{key}"))
        me = _current_user()
        if st.button(_t("保存修订", "Save revision"), key="hcd_seed_save"):
            if sc.update_coding(int(book["id"]), pick,
                                vals[0], vals[1], vals[2], vals[3], vals[4], vals[5],
                                int(me["id"]) if me else None):
                ui_kit.flash(_t("①-B 修订已保存（source=human）。"))
                st.rerun()
            else:
                st.error(_t("保存失败（数据库不可用？）。"))


def _render_pool_export(roles: set, stats: Dict[str, int]) -> None:
    """义位池分表导出（batch91：五页组）——完整义位（全库全字段镜像）/
    保留 / 剔除 / 未处理（甄别状态=未处理，尚未人工确认）/ 待落码
    （保留但尚无任何人落码，原「未处理」页口径更名，语义不变）。

    待落码口径：保留义位中尚无任何标注者落码的行（含 AI/演示落码——演示
    编码占位也算已处理，与页面「已有人落码」metrics 同口径）；剔除义位
    不进待落码（已裁定）。数据源=平台库（含平台内人工判定/翻转），非文件
    回放。
    """
    if stats["total"] == 0:
        return
    with st.expander(f"📤 {_t('义位池分表导出（xlsx）', 'Pool export by sheet')}",
                     expanded=False, on_change="rerun"):
        st.caption(_t(
            "单文件五页组：完整义位（全库全字段，含导入批次与时间戳）/ 保留 / "
            "剔除 / 未处理（尚未人工处理确认）/ 待落码（保留但尚无任何人落码，"
            "标注工作队列剩余）。数据取自平台库（含平台内人工判定），非文件回放。",
            "One xlsx: full pool (all fields) / retained / rejected / "
            "unprocessed (not yet human-confirmed) / to-code (retained but "
            "uncoded by anyone). Read from the platform DB.",
        ))
        rows = hcd_db.list_senses(limit=5000)
        if not rows:
            st.info(_t("义位池为空，无可导出数据。", "Empty pool."))
            return
        coded_any_ids = set(hcd_db.list_all_coded_sense_ids())
        data = _pool_export_xlsx(rows, coded_any_ids)
        split = _pool_export_sheet_rows(rows, coded_any_ids)
        st.download_button(
            _t("下载义位池分表导出（xlsx）", "Download pool export (xlsx)")
            + f"（完整 {len(split['完整义位'])} / 保留 {len(split['保留'])} / "
              f"剔除 {len(split['剔除'])} / 未处理 {len(split['未处理'])} / "
              f"待落码 {len(split['待落码'])}）",
            data=data,
            file_name=f"义位池分表导出_{date.today().isoformat()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml"
                 ".sheet",
            key="hcd_btn_export_pool")


def _render_import_section() -> None:
    """两个上传器：义位池（甄别结果）与编码表（原型/边界 + 备注）。"""
    with st.expander(f"📥 {_t('导入预处理 Excel（d2 资料包）', 'Import preprocessed Excel')}",
                     expanded=False, on_change="rerun"):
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
    s = plan["stats"]
    st.success(_t(
        "解析成功：保留 {kept} / 剔除 {rejected} / 文件内重复键 {dup}"
        " / 序号异常跳过 {skip}",
        "Parsed: kept {kept} / rejected {rejected} / dup keys {dup} / "
        "bad-seq skipped {skip}",
    ).format(kept=s["kept"], rejected=s["rejected"], dup=s["duplicates"],
             skip=s.get("skipped", 0)))
    for w in plan.get("warnings", []):
        st.warning(w)
    if plan["rejected_rows"]:
        st.warning(_t("存在缺义位标签的行（已排除）：", "Rows without sense label (skipped):"))
        st.dataframe(pd.DataFrame(plan["rejected_rows"]),
                     width='stretch', hide_index=True)
    if plan.get("duplicate_rows"):
        st.warning(_t("重复键明细（跨 sheet 同名义位——先见者胜出）：",
                      "Duplicate keys (first occurrence wins):"))
        st.dataframe(pd.DataFrame(plan["duplicate_rows"]),
                     width='stretch', hide_index=True)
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
            upfile.name, "screening", hashlib.sha256(data).hexdigest(),
            rows_total=(len(plan["senses"]) + len(plan["rejected_rows"])
                        + len(plan.get("skipped_rows", []))),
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
            st.dataframe(pd.DataFrame(missing), width='stretch',
                         hide_index=True)
        # 不清空 uploader（同上：widget 态后置赋值会抛异常；upsert 幂等）
        st.rerun()


def _screening_autosave_diff(
        edited_rows: List[Dict[str, Any]],
        snapshot: Dict[int, Dict[str, Optional[str]]],
) -> List[Tuple[int, str, Optional[str]]]:
    """data_editor 编辑与落库快照 diff（自动保存纯函数，可测）。

    规则与手动保存一致：手写非空 → 自定义原因优先；保留行原因恒空；
    剔除行缺原因（勾选手写皆空）→ 跳过（页面提示）。
    """
    changed: List[Tuple[int, str, Optional[str]]] = []
    for row in edited_rows:
        sid = int(row["id"])
        snap = snapshot.get(sid)
        if not snap:
            continue
        hand = str(row.get("hand") or "").strip()
        pick = row.get("pick") or None
        new_status = row.get("status") or snap["status"]
        new_reason = (hand[:128] or pick
                      or (snap["reason"] if new_status == snap["status"]
                          else None))
        if new_status == "保留":
            new_reason = None
        if new_status == "剔除" and not new_reason:
            continue  # 缺原因不落库（页面警示）
        if (new_status != snap["status"]
                or new_reason != (snap["reason"] or None)):
            changed.append((sid, new_status, new_reason))
    return changed


def _screening_editor_autosave() -> None:
    """data_editor on_change 回调：单元格提交即 diff 落库（自动保存）。

    上下文经 session_state 传入（渲染时落 hcd_scr_rows_snapshot /
    hcd_scr_active_key）；编辑值在回调时已更新至 session_state[key]。
    """
    key = st.session_state.get("hcd_scr_active_key")
    snapshot = st.session_state.get("hcd_scr_rows_snapshot")
    edited = st.session_state.get(key)
    if edited is None or snapshot is None:
        return
    rows = [{"id": int(r["id"]),
             "status": r.get("状态"),
             "pick": r.get("剔除原因（勾选）"),
             "hand": r.get("剔除原因（手写）")}
            for _, r in edited.iterrows()]
    changed = _screening_autosave_diff(rows, snapshot)
    ok = sum(1 for sid, status, reason in changed
             if hcd_db.update_sense_judgment(sid, status, reason))
    skipped = sum(1 for _, status, reason in changed
                  if status == "剔除" and not reason)
    if ok:
        msg = _t("已自动保存 {n} 条判定修改。", "Auto-saved {n} judgment change(s).").format(n=ok)
        if skipped:
            msg += _t("（{k} 条缺剔除原因未落库——补选原因后可再保存。）",
                      "({k} skipped: missing reason.)").format(k=skipped)
        ui_kit.flash(msg)
        for sid, status, reason in changed:
            snapshot[sid] = {"status": status, "reason": reason}
    st.session_state["hcd_scr_rows_snapshot"] = snapshot


def _render_screening_workbench(roles: set) -> None:
    """逐条义位甄别判定（batch90：表格单行点选 → 完整信息卡联动）。

    Streamlit 硬约束：可编辑表格（data_editor）不支持行点选事件，只读
    表格（dataframe）不支持单元格编辑——二者不能合体。故判定编辑分流：
    主路径 = 点选行 → 完整信息卡内逐行编辑保存；备用 = 跨行批量网格
    （原 batch70-cont④ 编辑器原样收纳进 expander，当前已屏蔽——
    _SCREENING_BATCH_EDITOR_ENABLED）。
    """
    st.markdown(
        f"<h3 style='{HEADER_H3}'>{_t('🔎 甄别工作台', '🔎 Screening Workbench')}</h3>",
        unsafe_allow_html=True)
    st.caption(_t("保留 [+运动][+路径] 实体自主物理自移义位；标记剔除致使移动义、"
                  "抽象义、隐喻义。「未处理」= 该义位尚未经人工处理确认。"
                  "点击表格任一行，下方显示该义位完整信息。",
                  "Retain self-motion senses; reject causative/abstract/"
                  "metaphoric. \"Unprocessed\" = not yet human-confirmed. "
                  "Click a row to inspect the full sense below."))
    can_edit = bool(_EDITOR_PLUS & roles)

    f1, f2, f3 = st.columns([1, 1.4, 1.4])
    with f1:
        sel_status = st.selectbox(
            _t("状态", "Status"),
            [_t("全部", "All")] + list(hcd_db.HCD_SENSE_STATUSES),
            help=_t("未处理 = 尚未人工处理确认；保留/剔除 = 已确认判定。",
                    "Unprocessed = not yet confirmed; retained/rejected = "
                    "confirmed."),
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

    # 单行点选视图（batch90 ①）：key 绑定过滤器组合——换过滤即换表，
    # 旧选中态随旧 key 丢弃（避免行集变化后选中行错位到别的义位）
    pick_key = f"hcd_scr_pick_{sel_status}_{sel_levin}_{kw or ''}"
    view_df = pd.DataFrame([{
        "id": r["id"],
        "词目": r["verb"],
        "Levin 类别": r["levin_class"] or "",
        "义项号": r["sense_index"],
        "义位标签": r["sense_label"],
        "释义": (r["definition"] or "")[:_SCREENING_DEF_MAX],
        "状态": r["status"],
        "剔除原因": r["reject_reason"] or "",
    } for r in rows])
    pick = st.dataframe(
        view_df, width='stretch', hide_index=True, key=pick_key,
        selection_mode="single-row", on_select="rerun")
    sel_rows = list(pick.selection.rows)
    if sel_rows:
        _render_sense_detail_card(rows[sel_rows[0]], can_edit)
    else:
        st.caption(_t(
            "👆 点击表格任一行，此处显示该义位完整信息"
            "（释义/例句/原型边界/双证据备注全字段）。",
            "Click a row above to inspect the full sense here."))

    if not can_edit:
        st.caption(_t("甄别判定修改需 editor 及以上权限（当前只读浏览）。"))
        return

    # 跨行批量编辑判定（备用通道）当前屏蔽：判定编辑仅走点选信息卡
    if _SCREENING_BATCH_EDITOR_ENABLED:
        _render_screening_batch_editor(rows, sel_status, sel_levin, kw)


def _render_sense_detail_card(full: Dict[str, Any], can_edit: bool) -> None:
    """选中义位完整信息卡（batch90 ②：点选联动；全字段不截断）。"""
    with st.container(border=True):
        badge_color = {"保留": "#2f855a", "剔除": "#c53030"}.get(
            full["status"], "#718096")  # 未处理 = 灰（尚未人工确认）
        st.markdown(
            f"**{full['verb']}（义项{full['sense_index']}）"
            f"{full['sense_label']}**　"
            + get_badge_html(full["status"], badge_color),
            unsafe_allow_html=True)
        st.caption(f"{_t('Levin 类别', 'Levin class')}："
                   f"{full['levin_class'] or '—'}"
                   + (f"　·　{_t('剔除原因', 'Reason')}："
                      f"{full['reject_reason']}"
                      if full["reject_reason"] else ""))
        if full.get("definition"):
            st.markdown(f"**{_t('OALD10 释义', 'Definition')}**："
                        f"{full['definition']}")
        if full.get("example"):
            st.markdown(f"**{_t('典型例句', 'Example')}**：*{full['example']}*")
        if full.get("membership"):
            member = full["membership"]
            if full.get("membership_note"):
                member += f"（{full['membership_note']}）"
            st.caption(f"{_t('原型/边界成员', 'Membership')}：{member}")
        if full.get("dual_evidence_note"):
            st.caption(f"{_t('双证据备注', 'Dual-evidence note')}："
                       f"{full['dual_evidence_note']}")
        if can_edit:
            _render_sense_judgment_editor(full)


def _render_sense_judgment_editor(full: Dict[str, Any]) -> None:
    """卡内逐行判定编辑（batch90 ②：状态 + 剔除原因双通道；即点即存）。

    状态三值（batch91）：保留/剔除为确认判定；「未处理」= 撤回人工确认，
    该义位退出标注池直至再次确认。原因双通道与批量网格同一口径：手写
    非空优先，其次勾选值；标记剔除须有原因（非剔除行原因由库侧恒清）。
    """
    sid = int(full["id"])
    status_opts = list(hcd_db.HCD_SENSE_STATUSES)
    c1, c2, c3 = st.columns([0.8, 1.4, 1.4])
    with c1:
        new_status = st.selectbox(
            _t("状态", "Status"), status_opts,
            index=(status_opts.index(full["status"])
                   if full["status"] in status_opts else 0),
            help=_t("未处理 = 尚未人工处理确认（撤回确认后该义位退出标注池）。",
                    "Unprocessed = not yet confirmed (excluded from coding "
                    "pool until confirmed)."),
            key=f"hcd_scr_card_status_{sid}")
    with c2:
        reason_opts = [""] + list(hcd_db.HCD_REJECT_REASONS)
        cur_reason = full["reject_reason"] or ""
        pick_reason = cur_reason if cur_reason in hcd_db.HCD_REJECT_REASONS \
            else ""
        card_reason = st.selectbox(
            _t("剔除原因（勾选）", "Rejection reason"), reason_opts,
            index=reason_opts.index(pick_reason),
            format_func=lambda v: v or _t("（未选）", "(none)"),
            key=f"hcd_scr_card_reason_{sid}")
    with c3:
        manual_default = cur_reason if cur_reason and not pick_reason else ""
        manual = st.text_input(
            _t("剔除原因（手写，优先）", "Custom reason (wins)"),
            value=manual_default, key=f"hcd_scr_card_manual_{sid}")
    if st.button(_t("保存该行判定", "Save this row"),
                 key=f"hcd_scr_card_save_{sid}", type="primary"):
        if _gate(_EDITOR_PLUS, "甄别判定修改") is None:
            return
        reason = manual.strip()[:128] or card_reason or None
        if new_status == "剔除" and not reason:
            st.warning(_t(
                "标记「剔除」须先勾选或手写剔除原因。", "A rejection reason "
                "is required to reject."))
        elif hcd_db.update_sense_judgment(sid, new_status, reason):
            ui_kit.flash(_t(
                "判定已保存：{v}（义项{i}）→ {s}。",
                "Saved: {v} (sense {i}) → {s}.").format(
                    v=full["verb"], i=full["sense_index"], s=new_status))
            st.rerun()
        else:
            st.error(_t("保存失败（数据库异常），请重试。", "Save failed (DB error)."))


def _render_screening_batch_editor(
        rows: List[Dict[str, Any]], sel_status: str, sel_levin: str,
        kw: str) -> None:
    """跨行批量判定编辑（batch90：原 batch70-cont④ 网格原样收纳进
    expander——点选视图成为主路径后，批量编辑降为备用通道）。
    当前由 _SCREENING_BATCH_EDITOR_ENABLED=False 屏蔽，不再渲染。"""
    with st.expander("✏️ " + _t("批量编辑判定（跨行勾选，单元格提交自动保存）",
                                "Batch judgment editing"), expanded=False, on_change="rerun"):
        df = pd.DataFrame([{
            "id": r["id"],
            "词目": r["verb"],
            "Levin 类别": r["levin_class"] or "",
            "义项号": r["sense_index"],
            "义位标签": r["sense_label"],
            "释义": (r["definition"] or "")[:_SCREENING_DEF_MAX],
            "状态": r["status"],
            "剔除原因（勾选）": r["reject_reason"] or "",
            "剔除原因（手写）": "",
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
            "剔除原因（勾选）": st.column_config.SelectboxColumn(
                options=reason_opts),
            "剔除原因（手写）": st.column_config.TextColumn(
                help="自定义原因——填写则优先于勾选值（五类之外的表述）"),
        }
        # 编辑记忆按（行位,列）存储，换过滤条件行集变化会把旧编辑套到别的行
        # —— key 绑定过滤器组合，换过滤即换编辑器（旧编辑态随旧 key 丢弃）
        editor_key = (f"hcd_scr_editor_{sel_status}_{sel_levin}_"
                      f"{kw or ''}_edit")
        # 自动保存上下文（on_change 回调 diff 落库；batch70-cont④）
        st.session_state["hcd_scr_active_key"] = editor_key
        st.session_state["hcd_scr_rows_snapshot"] = {
            int(r["id"]): {"status": r["status"],
                           "reason": r["reject_reason"] or None} for r in rows}
        edited = st.data_editor(
            df, width='stretch', hide_index=True, num_rows="fixed",
            column_config=colcfg, key=editor_key,
            on_change=_screening_editor_autosave)
        changed: List[Tuple[int, str, Optional[str]]] = []
        reject_missing_reason = 0
        for _, row in edited.iterrows():
            orig = next(r for r in rows if r["id"] == int(row["id"]))
            new_status = row["状态"]
            # 剔除原因双通道：手写非空 → 自定义原因优先；否则用勾选值
            handwritten = (str(row["剔除原因（手写）"]).strip()
                           if "剔除原因（手写）" in edited.columns else "")
            new_reason = handwritten[:128] or row["剔除原因（勾选）"] or None
            # 需求口径：标记剔除须写剔除原因类型（保留行原因恒空）
            if new_status == "剔除" and not new_reason:
                reject_missing_reason += 1
            if (new_status != orig["status"]
                    or new_reason != (orig["reject_reason"] or None)):
                changed.append((int(row["id"]), new_status, new_reason))
        if reject_missing_reason:
            st.warning(_t(
                "{n} 条改为「剔除」但未选剔除原因类型——补选后才能保存。",
                "{n} row(s) set to rejected without a reason — pick one to "
                "save.",
            ).format(n=reject_missing_reason))
        st.caption(_t(
            "剔除原因支持两种方式：五类下拉勾选，或「手写」自定义表述（填写则"
            "优先）；{n} 处待保存。",
            "Pick a standard reason or type a custom one; {n} pending "
            "change(s).",
        ).format(n=len(changed)))
        if st.button(_t("保存判定修改（单元格提交时已自动保存）",
                        "Save judgment changes"),
                     key="hcd_btn_save_judgment",
                     disabled=not changed or reject_missing_reason > 0):
            if _gate(_EDITOR_PLUS, "甄别判定修改") is None:
                return
            ok = sum(1 for sid, status, reason in changed
                     if hcd_db.update_sense_judgment(sid, status, reason))
            ui_kit.flash(_t("判定保存完成：{n} 条更新。",
                            "Saved {n} judgment(s).").format(n=ok))
            st.rerun()


# ============================================
# ② 语义特征标注
# ============================================

def _render_seed_coding_editor(sense: Dict[str, Any], me: Dict[str, Any],
                               roles: set) -> None:
    """② 内嵌 ①-B 分域细码：查看/人工修订域内细码（通用 18/19 码仍走上方表单）。

    两码并存、互不覆盖：上方 P/M/C/A 是通用上位码（全库可比），此处 D 域 +
    G/R/M/A/S 是 seed 流程归纳的域内细码（④ 聚类距离的新依据）。写入走
    hcd_seed_codebook.update_coding（source=human、updated_by 留痕）。
    """
    from src import hcd_seed_codebook as sc
    book = sc.get_active_codebook()
    if not book:
        return
    sid = int(sense["id"])
    with st.expander(_t("①-B 分域细码（seed 码本 · 域内细码，④ 聚类依据）",
                        "①-B Seed codes (domain-specific, drives step ④)"),
                     expanded=False, on_change="rerun"):
        st.caption(_t(
            "生效码本 **{v}**：上方仍是通用 18/19 码；此处为分域细码"
            "（D 域 + G/R/M/A/S 五维），两套码并存、互不覆盖。",
            "Active codebook {v}: legacy codes above, domain-specific codes here.",
        ).format(v=book["version"]))
        rows = sc.list_codings(int(book["id"]), limit=5000)
        cur = next((r for r in rows if int(r["sense_id"]) == sid), None)
        if cur is None:
            st.info(_t("该义位不在生效码本覆盖范围——回 ①-B 补码后再修订。"))
            return
        axes = (book.get("payload") or {}).get("axes") or {}

        def _opts(col_key: str, axis_key: str) -> list:
            axis_vals = [str(v) for v in (axes.get(axis_key) or [])]
            used = sorted({str(r.get(col_key) or "") for r in rows
                           if r.get(col_key)})
            return sorted(set(axis_vals) | set(used))

        fields = [
            ("域 D", "domain", sorted({str(r["domain"]) for r in rows
                                       if r.get("domain")})),
            ("步态 G", "gait_code", _opts("gait_code", "G")),
            ("路径 R", "path_code", _opts("path_code", "R")),
            ("情态 M", "manner_code", _opts("manner_code", "M")),
            ("参与者 A", "actor_code", _opts("actor_code", "A")),
            ("社会 S", "social_code", _opts("social_code", "S")),
        ]
        cols = st.columns(6)
        vals = []
        for col, (label, key, opts) in zip(cols, fields):
            current = str(cur.get(key) or "")
            choices = opts if current in opts else [current] + opts
            with col:
                vals.append(st.selectbox(
                    label, choices,
                    index=choices.index(current) if current in choices else 0,
                    key=f"hcd_seed_{key}_{sid}"))
        st.caption(_t("当前来源：{src} · 最近更新 {at}",
                      "Source: {src} · updated {at}").format(
            src=cur.get("source") or "—", at=cur.get("updated_at") or "—"))
        if not (_CODER_PLUS & roles):
            st.caption(_t("修订需 annotator 及以上权限（当前只读浏览）。"))
            return
        if st.button(_t("保存①-B细码修订", "Save seed-code revision"),
                     key=f"hcd_seed_save_{sid}"):
            if sc.update_coding(int(book["id"]), sid,
                                vals[0], vals[1], vals[2], vals[3],
                                vals[4], vals[5],
                                int(me["id"]) if me else None):
                ui_kit.flash(_t("①-B 细码已保存（source=human）。"))
                st.rerun()
            else:
                st.error(_t("保存失败（数据库不可用？）。"))


def _sense_option_label(s: Dict[str, Any]) -> str:
    return (f"{s['verb']}｜义项{s['sense_index']}｜{s['sense_label']}"
            f"（{s['levin_class'] or '—'}）")


def _sense_matches_query(sense: Dict[str, Any], query: str) -> bool:
    """② 词目查询：大小写不敏感地匹配词目或义位标签（两者任一命中即可）。"""
    q = (query or "").strip().lower()
    if not q:
        return True
    return (q in str(sense.get("verb") or "").lower()
            or q in str(sense.get("sense_label") or "").lower())


def _render_tab_annotation(me: Dict[str, Any], roles: set) -> None:
    """标注工作台：待标批次横幅 + 义位选择 + 19 项编码表单 + 进度。"""
    retained = hcd_db.list_senses(status="保留")
    if not retained:
        st.info(_t("保留义位清单为空——请先在「① 义位导入与甄别」导入。",
                   "No retained senses — import in tab ① first."))
        return

    _render_batch_banner(me)

    with st.expander(f"📖 {_t('编码手册总则（标注执行细则 · IAA 保障）', 'Codebook principles')}",
                     expanded=False, on_change="rerun"):
        for p in hcd_db.HCD_CODEBOOK_PRINCIPLES:
            st.markdown(f"- {p}")

    # 标注人上下文（batch71：多人标注切换——进度/清单/表单统一按该标注人）
    coder_users = [u for u in list_users()
                   if u.get("active")
                   and (effective_six_roles(u) & _CODER_PLUS)]
    coder_opts = [int(me["id"])] + [int(u["id"]) for u in coder_users
                                    if int(u["id"]) != int(me["id"])]
    coder_names = _user_name_map()
    # batch90：标签渲染时冻结（batch88 数据重灌后 AppTest 存取错位暴露）——
    # format_func 每次访问实时调 _t 的话，AppTest 渲染期构建的选项标签与
    # 访问期的语言态可能错位（'我（admin）' is not in list）；同一渲染轮内
    # 语言恒定，冻结即稳定
    coder_fmt = {}
    for cid in coder_opts:
        coder_fmt[cid] = (
            _t("我（{name}）", "Me ({name})").format(
                name=coder_names.get(cid, cid)) if cid == int(me["id"])
            else coder_names.get(cid, str(cid)))
    coder_id = st.selectbox(
        _t("标注人", "Annotator"),
        coder_opts,
        format_func=lambda cid: coder_fmt.get(cid, str(cid)),
        key="hcd_ann_coder")
    coding_as_other = coder_id != int(me["id"])
    if coding_as_other:
        st.caption(_t(
            "代录模式：本次查看/录入均归属「{name}」（保存时校验 editor+）。",
            "Recording on behalf of {name}.").format(
                name=coder_names.get(coder_id, coder_id)))

    coded_ids = set(hcd_db.get_coded_sense_ids(coder_id))
    st.caption(_t(
        "「{name}」已标 {done} / {total} 个保留义位。",
        "{name} has coded {done}/{total} retained senses.",
    ).format(name=coder_names.get(coder_id, coder_id),
             done=len(coded_ids), total=len(retained)))
    st.progress(min(len(coded_ids) / max(len(retained), 1), 1.0))

    # 已标注/未标注清单（batch71-cont：一眼看清进度、逐条定位；batch84：
    # 筛选带数量 + 标注状态列手动回退——✅→⬜ 清除当前编码，版本快照保留）
    _render_annotation_checklist(retained, coded_ids, coder_names,
                                 coder_id, coding_as_other, roles)

    # batch96：词目查询——直接定位指定词（已标/未标均可查，用于回改指定词）
    query = st.text_input(
        _t("🔍 词目查询（词目或义位标签，如 wander / 缓行）",
           "Search verb or sense label (e.g. wander)"),
        key="hcd_ann_query",
        placeholder=_t("留空显示全部已标/未标", "Leave blank for all"),
    )
    query_active = bool((query or "").strip())
    if query_active:
        st.caption(_t(
            "查询模式：已忽略「范围」筛选（已标义位也能直接定位）；"
            "清空查询即恢复范围筛选。",
            "Search mode: scope filter ignored so coded senses can be located; "
            "clear the query to restore it."))

    f1, f2 = st.columns(2)
    with f1:
        levin_opts = [_t("全部", "All")] + hcd_db.list_levin_classes()
        sel_levin = st.selectbox(_t("Levin 类别", "Levin class"), levin_opts,
                                 key="hcd_ann_levin")
    with f2:
        # batch84：仅看本人未标 checkbox → 三态切换（全部/仅已标/仅未标）
        scope_opts = [_t("全部", "All"),
                      _t("仅看本人已标", "Only coded by me"),
                      _t("仅看本人未标", "Only uncoded by me")]
        scope = st.radio(_t("范围", "Scope"), scope_opts, index=2,
                         horizontal=True, key="hcd_ann_scope")

    # 查询模式忽略已标/未标范围：否则默认「仅看本人未标」会让已标词搜不到
    if query_active:
        in_scope = lambda sid: True  # noqa: E731
    elif scope == scope_opts[1]:
        in_scope = lambda sid: sid in coded_ids  # noqa: E731 —— 闭包直读已标集
    elif scope == scope_opts[2]:
        in_scope = lambda sid: sid not in coded_ids  # noqa: E731
    else:
        in_scope = lambda sid: True  # noqa: E731
    candidates = [s for s in retained
                  if in_scope(int(s["id"]))
                  and _sense_matches_query(s, query)
                  and (sel_levin in (_t("全部", "All"),)
                       or s["levin_class"] == sel_levin)]
    if not candidates:
        st.success(_t("当前筛选下没有义位（调整「范围」/「Levin 类别」或清空查询）。",
                      "Nothing under current filters (adjust scope/class or clear search)."))
        return

    # batch86：选项改标签字符串——保存后自动前进需要以字符串写
    # session_state（dict 选项的值相等语义依赖内容比较，跨 rerun 不稳）；
    # 标签按自然键（词目-Sn 标签）在保留集内唯一
    cand_labels = [_sense_option_label(s) for s in candidates]
    # batch86 自动前进：消费上一轮保存落的待定标记——必须在选择器**实例化
    # 前**写 keyed session_state（实例化后写会抛 StreamlitAPIException）
    pending_advance = st.session_state.pop("_pending_ann_advance", None)
    if pending_advance and pending_advance in cand_labels:
        st.session_state["hcd_ann_sense"] = pending_advance
    # 防陈旧会话值：清单清除当前选中义位 / 范围筛选翻转 / 义位被剔除后，
    # keyed selectbox 的会话标签不在新选项里 → StreamlitAPIException——
    # 不在选项即弃置，让控件回退默认项
    if st.session_state.get("hcd_ann_sense") not in cand_labels:
        st.session_state.pop("hcd_ann_sense", None)
    sel_label = st.selectbox(
        _t("选择义位（最小单元 = 义位 sense）", "Pick a sense"),
        cand_labels, key="hcd_ann_sense")
    sel = candidates[cand_labels.index(sel_label)]
    sense = hcd_db.get_sense(int(sel["id"]))
    if not sense:
        st.error(_t("义位读取失败。", "Failed to load the sense."))
        return

    _render_sense_card(sense)
    if _CODER_PLUS & roles:
        _render_ai_prefill(sense, me)
        _render_coding_form(sense, me, roles, coder_id)
        _render_seed_coding_editor(sense, me, roles)
    else:
        st.caption(_t("特征编码保存需 annotator 及以上权限（当前只读浏览）。"))


def _next_uncoded_label(sid: int, coder_id: int,
                        levin: Optional[str]) -> Optional[str]:
    """保存后自动前进目标（batch86：不再跳回清单第 1 项）。

    按「Levin 筛选后的保留集」顺序取 sid 之后第一个未编码义位的选项标签；
    之后没有则从头绕回（循环工作流）；全部标完返回 None（保持当前选择，
    由调用方决定收尾提示）。纯查询无写入，沙箱可测。
    """
    retained = hcd_db.list_senses(status="保留")
    coded = set(hcd_db.get_coded_sense_ids(coder_id))
    order = [s for s in retained
             if not levin or levin in (_t("全部", "All"),)
             or s["levin_class"] == levin]
    uncoded = [s for s in order if int(s["id"]) not in coded]
    if not uncoded:
        return None
    ids = [int(s["id"]) for s in order]
    try:
        pos = ids.index(sid)
    except ValueError:
        return _sense_option_label(uncoded[0])
    after = [s for s in order[pos + 1:] if int(s["id"]) not in coded]
    if after:
        return _sense_option_label(after[0])
    return _sense_option_label(uncoded[0])  # 尾部绕回清单开头


def _render_annotation_checklist(
        retained: List[Dict[str, Any]], coded_ids: set,
        coder_names: Dict[int, str], coder_id: int,
        coding_as_other: bool, roles: set) -> None:
    """📋 已标注/未标注清单（batch71-cont；batch84 交互化；batch91 修复）。

    状态按所选标注人计（✅ 已标注 / ⬜ 未标注）＋AI 初始标注有无；筛选
    radio 每档带数量（batch91：计数走 format_func 展示层，选项本体恒定，
    选中视图不再随计数变化被重置）；编辑器 key 绑视图档位防行集漂移；
    底部只显示当前查看条数 + 当前视图导出 xlsx（纯函数锚）。batch84：
    标注状态列可手动切换——已标注行取消勾选＝清除该标注人对此义位的
    当前编码（版本快照保留，可回看/重录），义位即回到「仅看本人未标」
    工作队列；⬜→✅ 不开放（状态由编码数据派生，须走表单编码产生）。
    权限：本人 annotator+、代录 editor+；只读角色保持静态表。
    """
    with st.expander(_t("📋 已标注 / 未标注清单", "📋 Annotated / unannotated list"),
                      expanded=False, on_change="rerun"):
        n_all = len(retained)
        n_done = sum(1 for s in retained if int(s["id"]) in coded_ids)
        view_opts = [_t("全部", "All"), _t("仅已标注", "Annotated only"),
                     _t("仅未标注", "Unannotated only")]
        # batch91 bug 修复：计数经 format_func 注入展示层，选项本体恒定——
        # 此前计数嵌在选项字符串里，编码保存/清除/换标注人都会使计数变化 →
        # 会话选中值不在新选项里，Streamlit 1.57 静默重置回「全部」（仅未
        # 标注工作视图每次保存后都跳走）。format_func 只改展示不改状态，
        # 选中值跨计数变化保持。
        counts = (n_all, n_done, n_all - n_done)
        view_label = st.radio(
            _t("查看", "View"), view_opts,
            format_func=lambda o: f"{o}（{counts[view_opts.index(o)]}）",
            horizontal=True, key="hcd_chk_view")
        view_sel = view_opts.index(view_label)
        ai_ids = _ai_coded_ids()  # 循环外取一次（P1-5：避免 ~290 次/轮全量查询）
        rows = []
        for s in retained:
            sid = int(s["id"])
            done = sid in coded_ids
            rows.append({
                "id": sid,
                "义位": f"{s['verb']}-S{s['sense_index']} {s['sense_label']}",
                "Levin": s["levin_class"] or "",
                "已标注": done,
                "AI 初始标注": "有（待审核）" if sid in ai_ids else "—",
            })
        if view_sel == 1:
            rows = [r for r in rows if r["已标注"]]
        elif view_sel == 2:
            rows = [r for r in rows if not r["已标注"]]
        # batch91 修复：显式列构型——空视图（如新标注人「仅已标注（0）」、
        # 全部标完的「仅未标注」）此前 pd.DataFrame([]) 无列，列选择直接
        # KeyError → 页面弹异常框（用户实测「仅未标注界面一堆代码bug提示」）
        df = pd.DataFrame(
            rows,
            columns=["id", "义位", "Levin", "已标注", "AI 初始标注"])
        can_toggle = ((not coding_as_other and bool(_CODER_PLUS & roles))
                      or (coding_as_other and bool(_EDITOR_PLUS & roles)))
        if can_toggle:
            # batch91 bug 修复：key 绑视图档位——切视图即换编辑器，旧编辑态
            # 随旧 key 丢弃（data_editor 编辑按行位置记忆，换行集会错位套到
            # 别的义位——batch90 甄别工作台同款「行集漂移」修复，清单补齐）
            edited = st.data_editor(
                df,
                disabled=("id", "义位", "Levin", "AI 初始标注"),
                column_config={
                    "id": st.column_config.NumberColumn("ID"),
                    "已标注": st.column_config.CheckboxColumn(
                        _t("标注状态（勾=已标）", "Coded (checked)"),
                        help=_t(
                            "取消勾选＝清除该标注人对此义位的当前编码"
                            "（版本快照保留可回看），义位回到「仅看本人未标」"
                            "队列；确认后才生效。",
                            "Uncheck = clear this coder's codings for the "
                            "sense (version snapshots kept). Takes effect "
                            "after confirmation.")),
                },
                width='stretch', hide_index=True,
                key=f"hcd_chk_editor_{coder_id}_{view_sel}")
            done_before = {int(r["id"]): bool(r["已标注"]) for r in rows}
            to_clear = [int(er["id"]) for _, er in edited.iterrows()
                        if done_before.get(int(er["id"]))
                        and not bool(er["已标注"])]
            if to_clear:
                clear_set = set(to_clear)
                labels = [r["义位"] for r in rows if r["id"] in clear_set]
                coder_name = coder_names.get(coder_id, coder_id)
                st.warning(_t(
                    "将清除 {n} 个义位的编码（标注人：{coder}）：{labels}"
                    "——版本快照保留；确认后生效。",
                    "Will clear codings of {n} sense(s) for {coder}: "
                    "{labels} (version snapshots kept).",
                ).format(n=len(to_clear), coder=coder_name,
                         labels="、".join(labels)))
                if st.button(_t("确认清除所选编码", "Confirm clearing"),
                             type="primary",
                             key=f"hcd_chk_clear_{coder_id}"):
                    if coding_as_other and _gate(
                            _EDITOR_PLUS, "清除他人编码（代录回退）") is None:
                        return
                    n_ok = sum(1 for sid in to_clear
                               if hcd_db.clear_coding(sid, coder_id))
                    ui_kit.flash(_t(
                        "已清除 {n} 个义位的编码（标注人：{coder}）——"
                        "版本快照保留，可从「版本记录」回看重录。",
                        "Cleared {n} sense(s).").format(
                            n=n_ok, coder=coder_name))
                    st.rerun()
        else:
            st.dataframe(df.drop(columns=["id"]),
                         width='stretch', hide_index=True)
        # batch84：底部只显示当前查看的总条数（不再带全局已标/未标分解）
        st.caption(_t("共 {n} 条。", "{n} row(s).").format(n=len(df)))
        # batch91：清单当前视图导出（工作队列清单——ID/义位/Levin/标注状态/
        # AI 初始标注；batch92 应用户要求退役「标注表分表导出」，本导出为
        # ② 唯一导出入口）
        st.download_button(
            _t("导出当前清单（xlsx）", "Export current list (xlsx)")
            + f"（{view_opts[view_sel]} {len(rows)} 条）",
            data=_checklist_export_xlsx(rows, view_opts[view_sel]),
            file_name=(f"标注清单_{view_opts[view_sel]}_"
                       f"{date.today().isoformat()}.xlsx"),
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml"
                 ".sheet",
            key=f"hcd_btn_export_chklist_{coder_id}_{view_sel}")


def _ai_coded_ids() -> set:
    """AI 初始标注（coder=-3）已覆盖的义位 id 集（fail-open 空集）。"""
    try:
        return set(hcd_db.get_coded_sense_ids(hcd_db.AI_CODER_ID))
    except Exception:
        return set()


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
    """义位卡：释义/例句 + 双证据备注。

    原型/边界归属不在卡上展示（batch70-cont：甄别/编码阶段原型未知——
    该信息是聚类后典型性分析的产出，预填值仅存库与复现导出）。
    """
    title = escape(f"{sense['verb']}（义项{sense['sense_index']}）"
                   f"{sense['sense_label']}")
    st.markdown(f"<h3 style='{HEADER_H3}'>{title}</h3>",
                unsafe_allow_html=True)
    st.caption(f"{_t('Levin 类别', 'Levin class')}：{sense['levin_class'] or '—'}")
    if sense.get("definition"):
        st.markdown(f"**{_t('OALD10 释义', 'OALD10 definition')}**：{sense['definition']}")
    if sense.get("example"):
        st.markdown(f"**{_t('典型例句', 'Example')}**：*{sense['example']}*")
    if sense.get("dual_evidence_note"):
        st.caption(f"{_t('双证据备注', 'Dual-evidence note')}：{sense['dual_evidence_note']}")


def _render_ai_prefill(sense: Dict[str, Any], me: Dict[str, Any]) -> None:
    """🤖 AI 预填草稿（batch71：先 AI 标注、人工审核——减少工作量）。

    调用平台已配置的 LLM 供应商按编码手册生成 19 项建议编码，写入会话
    草稿（表单预选）；人工逐项审核/修改后保存，定稿署名标注人。AI 不可
    用/失败 fail-open 提示，不阻塞手填主流程。
    """
    sid = int(sense["id"])
    c1, _c2 = st.columns([1, 2])
    with c1:
        clicked = st.button("🤖 " + _t("AI 预填草稿", "AI prefill draft"),
                            key=f"hcd_btn_ai_{sid}",
                            help=_t("按编码手册对当前义位生成建议编码，"
                                    "载入表单供人工逐项审核。",
                                    "LLM suggests per codebook; you review."))
    if not clicked:
        return
    with st.spinner(_t("AI 正在按编码手册预标注……", "AI pre-coding…")):
        suggestion = hcd_ai.ai_precode_sense(sense)
    if not suggestion:
        st.warning(_t(
            "AI 预填不可用（供应商未配置/调用失败/无合法建议）——请照常手填。",
            "AI prefill unavailable — code manually."))
        return
    st.session_state[f"hcd_ai_draft_{sid}"] = suggestion
    filled = len(suggestion)
    ui_kit.flash(_t(
        "AI 草稿已生成（{filled}/19 项合法建议）——已载入下方表单，"
        "请逐项审核后保存。", "AI draft loaded ({filled}/19).").format(
            filled=filled))
    st.rerun()


def _custom_flat_entries(
        ext: Dict[str, Any]) -> List[Tuple[str, str, Dict[str, Any]]]:
    """自定义项扁平清单（batch91：渲染与删除共用同一构序——单一事实源）。

    序：哑变量子项先（subs 组序原样）、radio 档位后；元素 =
    (kind: "subs"/"options", 组/特征码, entry dict)。
    """
    return ([("subs", g, s) for g, ss in ext.get("subs", {}).items()
             for s in ss]
            + [("options", c, o) for c, oo in ext.get("options", {}).items()
               for o in oo])


def _delete_custom_option(index: int) -> None:
    """删除第 index 个自定义标注项（batch91 修复：🗑 按钮此前无接线纯摆设）。

    回调期不渲染组件（RV12-1）：按 _custom_flat_entries 与渲染期同一构序
    从库现查定位目标，按对象身份排除后覆盖写（同码同值重复项不误删相邻
    条）；成败经 flash 一次性提示，下一轮弹出。
    """
    ext = hcd_db.custom_feature_ext()
    entries = _custom_flat_entries(ext)
    if not (0 <= index < len(entries)):
        return
    kind, key, entry = entries[index]
    payload = {"subs": {k: list(v) for k, v in ext.get("subs", {}).items()},
               "options": {k: list(v) for k, v in ext.get("options", {}).items()}}
    payload[kind][key] = [x for x in payload[kind][key] if x is not entry]
    actor = _current_user()
    if hcd_db.save_custom_options(payload, int(actor["id"]) if actor else None):
        ui_kit.flash(_t("自定义标注项已删除——表单即时生效。",
                        "Custom option removed."))
    else:
        ui_kit.flash(_t("自定义项删除失败（数据库异常）——请重试。",
                        "Delete failed (DB error)."), level="error")


def _render_custom_option_editor(sid: int, coder_id: int,
                                 features_view: List[Dict[str, Any]]) -> None:
    """➕ 自定义特征补录（batch89：编码手册 19 项选项不全时添加标注）。

    两种补录（写 hcd_feature_options 单行 payload，全平台共享、即时生效）：
      * 哑变量组（M1/M3）加子项——如 M1e 主体=机器人，恒 0/1，保存走
        partial 通道（HCD_CODES 外码放行经 _custom_sub_codes）；
      * radio 特征加档位——如 P4=3 斜向，值并入 _option_domain 放行。

    权限闸：annotator+（与编码保存同闸，_CODER_PLUS）；自定义特征**不进**
    内置聚类矩阵（load_hcd_matrix 只取 HCD_CLUSTERING_CODES，天然排除），
    α 侧 per_feature 以库中实际 feature_code 计，自定义码按 nominal 参与
    （HCD_FEATURE_TYPE.get 兜底）。入口 expander 默认收起，不打扰主流程。
    """
    if _gate(_CODER_PLUS, "自定义特征补录") is None:
        return
    with st.expander("➕ " + _t("选项不全？添加自定义标注项",
                                "Add a custom coding option"), expanded=False, on_change="rerun"):
        st.caption(_t(
            "两种补录（全平台共享、即时生效于标注表单与导出）：哑变量组"
            "（M1/M3）加子项（恒 0/1），或单选特征加新档位（整数档）。自定义"
            "项不进内置聚类矩阵（16 列口径不变）；删除请编辑下方已加清单。",
            "Add a sub-item to a dummy group (M1/M3) or a new level to a "
            "radio feature. Custom options stay out of the built-in 16-col "
            "clustering matrix.",
        ))
        ext = hcd_db.custom_feature_ext()
        cur_subs = ext.get("subs", {})
        cur_opts = ext.get("options", {})

        group_labels = {f["code"]: f["label"] for f in features_view}
        # ── 表单：新增哑变量子项 ──
        c1, c2 = st.columns(2)
        with c1:
            add_sub_group = st.selectbox(
                _t("给哑变量组加子项", "Add sub-item to dummy group"),
                [g for g in ("M1", "M3")],
                format_func=lambda g: group_labels.get(g, g),
                key="hcd_cx_sub_group")
            add_sub_label = st.text_input(
                _t("子项标签（如 M1e 主体 = 机器人）",
                   "Sub-item label (e.g. M1e Figure = robot)"),
                key="hcd_cx_sub_label", max_chars=60)
        with c2:
            radio_codes = [f["code"] for f in features_view
                           if f["kind"] == "value"]
            add_opt_code = st.selectbox(
                _t("给单选特征加档位", "Add level to radio feature"),
                radio_codes,
                format_func=lambda c: group_labels.get(c, c),
                key="hcd_cx_opt_code")
            add_opt_value = st.number_input(
                _t("档位值（不与现有档位重复）", "Level value (must be new)"),
                min_value=0, max_value=9, step=1,
                key="hcd_cx_opt_value")
            add_opt_desc = st.text_input(
                _t("档位说明（如 3 = 斜向）", "Level description"),
                key="hcd_cx_opt_desc", max_chars=60)

        if st.button(_t("保存自定义项", "Save custom option"),
                     key="hcd_btn_cx_save", type="primary"):
            sub_label = add_sub_label.strip()
            opt_desc = add_opt_desc.strip()
            if not sub_label and not opt_desc:
                st.warning(_t(
                    "至少填一项：哑变量子项标签或档位说明。",
                    "Fill at least one: sub-item label or level description."))
                return
            payload = {"subs": {k: list(v) for k, v in cur_subs.items()},
                       "options": {k: list(v) for k, v in cur_opts.items()}}
            warned = False
            if sub_label:
                code = _custom_sub_code_next(add_sub_group, cur_subs)
                if code is None:
                    st.warning(f"⚠️ {add_sub_group} 组自定义子项已达上限"
                               f"（{add_sub_group}a-z 已用尽）")
                    warned = True
                else:
                    payload["subs"].setdefault(add_sub_group, []).append({
                        "code": code, "label": sub_label})
            if opt_desc:
                existing_vals = {
                    int(o.get("value"))
                    for o in cur_opts.get(add_opt_code, [])
                    if isinstance(o.get("value"), int)
                    and not isinstance(o.get("value"), bool)}
                base_vals = {v for v, _d in next(
                    (f["options"] for f in features_view
                     if f["code"] == add_opt_code), [])}
                val = int(add_opt_value)
                if val in base_vals or val in existing_vals:
                    st.warning(_t(
                        "档位值 {v} 与「{c}」现有档位重复——换一个值。",
                        "Level {v} duplicates an existing level of {c}.")
                        .format(v=val, c=add_opt_code))
                    warned = True
                else:
                    payload["options"].setdefault(add_opt_code, []).append({
                        "value": val, "desc": opt_desc})
            if not warned and hcd_db.save_custom_options(
                    payload, int(_current_user()["id"])):
                ui_kit.flash(_t(
                    "自定义标注项已添加——表单已生效（新子项/档位直接可选）。",
                    "Custom option saved — the form picks it up now."))
                st.rerun()

        # ── 已加清单 + 删除（batch91 接线：on_click 回调 _delete_custom_option，
        # 与渲染行共用 _custom_flat_entries 构序；entry 按对象身份排除）──
        entries = _custom_flat_entries(ext)
        rows = [{"组": g, "码": s["code"], "标签": s.get("label") or "",
                 "kind": "sub"}
                for kind, g, s in entries if kind == "subs"]
        rows += [{"组": c, "码": f"值 {o.get('value')}",
                  "标签": o.get("desc") or "", "kind": "opt"}
                 for kind, c, o in entries if kind == "options"]
        if rows:
            with st.expander(_t(f"已加自定义项（{len(rows)}）",
                                "Custom options"), expanded=False, on_change="rerun"):
                for i, r in enumerate(rows):
                    ca, cb = st.columns([3, 1])
                    ca.markdown(f"{r['组']}｜{r['码']}｜{r['标签']}")
                    cb.button("🗑", key=f"hcd_cx_del_{i}",
                              on_click=_delete_custom_option, args=(i,),
                              help=_t("删除该自定义项（即时生效）",
                                      "Remove this custom option"))
                st.dataframe(
                    pd.DataFrame([{k: r[k] for k in ("组", "码", "标签")}
                                  for r in rows]),
                    width='stretch', hide_index=True)


def _custom_sub_code_next(group: str,
                          cur_subs: Dict[str, Any]) -> Optional[str]:
    """下一可用自定义子项码（{group}e..z 顺延；内置子项占用也跳过）。

    内置 M1=M1a-d、M3=M3a-d；自定义从组内首个未占用字母顺延，用尽返回
    None。纯函数（输入现查结果），沙箱可测。
    """
    import string
    taken = set()
    for _g, subs in cur_subs.items():
        for s in subs:
            code = str(s.get("code") or "")
            if code.startswith(group):
                taken.add(code)
    for feat in hcd_db.HCD_FEATURES:
        if feat["kind"] == "dummy" and feat["code"] == group:
            taken.update(code for code, _lbl in feat["subs"])
    for ch in string.ascii_lowercase:
        code = f"{group}{ch}"
        if code not in taken:
            return code
    return None


def _render_coding_form(sense: Dict[str, Any], me: Dict[str, Any],
                        roles: set, coder_id: int) -> None:
    """特征赋值表单（batch71：AI 预填 + none 未标注选项 + 部分保存）。

    标注人（coder）由工作台顶层选择器统一传入（多人标注切换入口——③ 信度
    按 coder 维度比对）；代录（coder≠当前用户）需 editor+，操作人（editor）
    恒为当前登录用户——版本留痕同时记录二者。
    """
    sid = int(sense["id"])
    coding_as_other = coder_id != int(me["id"])

    current = hcd_db.get_coding(sid, coder_id)
    cur_feats: Dict[str, int] = current.get("features", {})
    # batch75 H3：自身已编码集（须在 AI 预填合并**之前**捕获——合并后 cur_feats
    # 含 AI 值，无法区分「自己判过」与「AI 预填带入」）
    self_coded: set = set(cur_feats.keys())
    # P0-1 修复：表单全部 widget key 含 coder_id——keyed widget 的 index/value
    # 只在首注册生效，切换标注人后同一义位若沿用旧 key，radio/checkbox/备注框
    # 仍显示上一标注人的值并可能被合并保存到新标注人名下（跨标注人污染）
    # 人工审核工作流（batch71：先 AI 标注、人工审核）——「AI 初始标注」(-3)
    # 的编码作为预填草稿载入：自身未编码的项直接预选 AI 值，自身已改的项
    # 以自身值优先；每个控件 help 附 AI 参照值。保存归当前标注人账号，
    # 与 AI 版并存（③ 按 coder 比对一致性）。
    ai_feats: Dict[str, int] = {}
    if coder_id != hcd_db.AI_CODER_ID:
        try:
            ai_feats = hcd_db.get_coding(sid, hcd_db.AI_CODER_ID).get(
                "features", {})
        except Exception:  # noqa: BLE001 —— AI 对照载入失败不阻塞手填
            ai_feats = {}
    ai_prefilled = [c for c in hcd_db.HCD_CODES
                    if c not in cur_feats and c in ai_feats]
    for c in ai_prefilled:
        cur_feats[c] = ai_feats[c]
    ai_draft = st.session_state.get(f"hcd_ai_draft_{sid}") or {}
    if ai_draft:
        for k, v in ai_draft.items():
            cur_feats[k] = v
        # P1-1：keyed widget 的 index 在首注册后不再生效——AI 草稿必须直接
        # 写 radio 的 session key 才能真正预选（随本轮渲染生效一次）
        for k, v in ai_draft.items():
            st.session_state[f"hcd_f_{k}_{sid}_{coder_id}"] = v
        st.session_state.pop(f"hcd_ai_draft_{sid}", None)
        st.caption(_t(
            "🤖 AI 预填草稿已载入——请逐项审核后保存（AI 仅参考，定稿人工裁定）。",
            "AI draft loaded — review then save."))
    values: Dict[str, int] = {}
    picked_any = False

    st.markdown("---")
    # batch89：内置编码手册 + 自定义扩展合成视图（哑变量组子项/ radio 档位
    # 追加渲染，取值域经 _option_domain 同步放行——HCD_FEATURES 本体不动）。
    # 补录入口放表单尾部（标注中途顺手加项），radio 的 help 自定义档位提示
    features_view = hcd_db.effective_hcd_features()
    for feat in features_view:
        code = feat["code"]
        help_text = (f"判定标准：{feat['standard']}\n\n典型示例：{feat['examples']}"
                     f"\n\n易错点：{feat['pitfall']}")
        if code in ai_feats and cur_feats.get(code) != ai_feats[code]:
            help_text += (f"\n\n⚠️ AI 初始标注为 {ai_feats[code]}"
                          f"（与当前值不同——重点核对）")
        if feat["kind"] == "value":
            opt_vals = [None] + [v for v, _d in feat["options"]]
            opt_desc = {v: d for v, d in feat["options"]}
            opt_desc[None] = "— 未标注"
            cur = cur_feats.get(code)
            idx = opt_vals.index(cur) if cur in opt_vals else 0  # 未标注在首位
            pick = st.radio(
                f"{feat['label']}", opt_vals,
                format_func=lambda v: opt_desc[v], index=idx,
                horizontal=True, help=help_text, key=f"hcd_f_{code}_{sid}_{coder_id}")
            if pick is not None:
                # 未标注（None）→ 不进本次保存（部分保存）；不得 continue——
                # 组尾 st.markdown("") 间距在循环尾部统一渲染，跳过会导致
                # 勾几个未标注就塌几段组距（用户实测间距跳动）
                values[code] = int(pick)
                picked_any = True
        else:  # dummy 组（M1/M3 哑变量）
            st.markdown(f"**{feat['label']}**")
            cols = st.columns(len(feat["subs"]))
            # batch75 H3：未判读的 0 不写入（此前恒写 0——双人各自未判的 0
            # 对 0 虚增逐特征 α、污染达标基线，且与 caption「未标注的项不写
            # 入」相悖）。组级「已判读」开关给全零组显式表态通道（全组从未
            # 编码时 unchecked 无法表达「判否」——先写 1 再撤的回归路径不可
            # 接受）；组曾自编码默认开（重编辑 unchecked=纠偏 0 语义不变），
            # AI 预填组默认关（全 0 组须人工拨开关确认，不静默批量转移）
            group_ever_coded = any(sub in self_coded
                                   for sub, _lbl in feat["subs"])
            judged = st.toggle(
                _t("✅ 本组已逐项判读（未勾选项记 0）",
                   "✅ Group judged (unchecked items = 0)"),
                value=group_ever_coded,
                key=f"hcd_jd_{feat['code']}_{sid}_{coder_id}",
                help=_t(
                    "判完请打开：勾=1、不勾=0。关闭时本组不写入本次保存"
                    "（未判读的 0 不虚增信度一致性）。",
                    "Turn on when judged: checked=1, unchecked=0. Off = "
                    "group not written by this save."))
            for col, (sub, sub_label) in zip(cols, feat["subs"]):
                with col:
                    checked = st.checkbox(
                        sub_label,
                        value=bool(cur_feats.get(sub, 0)),
                        key=f"hcd_f_{sub}_{sid}_{coder_id}")
                    v = _dummy_write_value(checked, judged)
                    if v is not None:
                        values[sub] = v
                        if checked:
                            picked_any = True
            st.caption(_t(f"可多选。判定标准：{feat['standard']}｜"
                          f"易错点：{feat['pitfall']}"))
        st.markdown("")

    note_default = current.get("note") or ""
    note = st.text_input(
        _t("双证据备注（OALD 与语料分歧写此）", "Dual-evidence note"),
        value=note_default, key=f"hcd_ann_note_{sid}_{coder_id}")

    # batch89：选项不全时的自定义补录入口（表单尾部——加子项/档位即时生效）
    _render_custom_option_editor(sid, coder_id, features_view)

    if ai_prefilled:
        st.caption(_t(
            f"🤖 已载入 AI 初始标注预填（{len(ai_prefilled)} 项）——请逐项审核"
            "修改后保存：保存归你（当前标注人）的账号，与「AI 初始标注」版"
            "并存，③ 信度自动比对两套编码。", "AI prefill loaded for review."))
    st.caption(_t(
        "「— 未标注」的项不写入本次保存（留待后续补标）；已编码项不受影响。"
        "勾选/填写任意一项即可点保存。",
        "Items left at — are not written by this save."))

    if st.button(_t("保存编码（覆盖更新 + 版本留痕）", "Save coding"),
                 key=f"hcd_btn_save_coding_{sid}_{coder_id}", type="primary",
                 disabled=not picked_any):
        if coding_as_other and _gate(
                _EDITOR_PLUS, "以他人身份录入编码（代录）") is None:
            return
        require_role_interactive(_current_user(), allowed=_CODER_PLUS,
                                 action="特征编码保存")
        payload = {"features": values, "note": note or None}
        if hcd_db.save_coding(sid, coder_id, payload,
                              editor_id=int(me["id"]), partial=True):
            used_ai = bool(ai_draft)
            ui_kit.flash(_t(
                "编码已保存（{verb} 义项{idx}）：{n} 项写入 + 版本快照留痕"
                "{ai}。",
                "Coding saved: {n} features + version snapshot.{ai}").format(
                    verb=sense["verb"], idx=sense["sense_index"],
                    n=len(values),
                    ai=_t("（AI 预填人工确认）", " (AI prefill confirmed)")
                    if used_ai else ""))
            st.session_state.pop(f"hcd_ai_draft_{sid}", None)
            # batch86：保存后自动前进到下一个未编码义位——此前该义位因
            # 「仅看本人未标」筛选掉出候选，keyed selectbox 重置到列表第 1 项
            # （用户实测「总是自动跳转到 1 里面」）
            next_label = _next_uncoded_label(
                sid, int(coder_id),
                st.session_state.get("hcd_ann_levin"))
            if next_label:
                # 只落待定标记——此处选择器已在本轮实例化，直接写其 keyed
                # session_state 会抛 StreamlitAPIException（用户实测截图）；
                # 下一轮在选择器实例化前消费（_render_tab_annotation 顶部）
                st.session_state["_pending_ann_advance"] = next_label
            st.rerun()
        else:
            st.error(_t("保存失败（数据库异常），请重试。", "Save failed (DB error)."))

    _render_coding_versions(sense, coder_id)


def _render_coding_versions(sense: Dict[str, Any],
                            coder_id: Optional[int] = None) -> None:
    """当前义位的版本留痕列表（编辑人名经 users 列表解析）。"""
    versions = hcd_db.list_coding_versions(int(sense["id"]),
                                           int(coder_id or 0))
    if not versions:
        return
    name_by_id = {int(u["id"]): u["username"] for u in list_users()}
    with st.expander(_t(f"版本记录（{len(versions)}）", "Version history"),
                      expanded=False, on_change="rerun"):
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
    # 演示数据（batch68：预编码链路演示——人工编码完成前全链可看可验收；
    # d1「程序预编码」同款先例，一键可清除，非研究数据）
    if _ADMIN_ROLES & roles:
        with st.expander("🎬 " + _t("生成/清除演示数据（预编码链路演示）",
                                    "Demo data"), expanded=False, on_change="rerun"):
            st.caption(_t(
                "按 Levin 类别确定性生成全部保留义位的演示编码（主/副两套，"
                "coder_id=-1/-2，**非研究数据**），并自动走完 ③批次+α → "
                "④聚类运行+锁定——供人工编码完成前全链演示与验收；"
                "「清除演示数据」一键归零，真实编码零触碰。",
                "Deterministic demo codings by Levin class; one-click cleanup."))
            c_demo1, c_demo2 = st.columns(2)
            with c_demo1:
                if st.button(_t("生成演示数据并走完全链", "Generate demo data"),
                             key="hcd_btn_demo_seed", type="primary"):
                    actor = _gate(_ADMIN_ROLES, "生成演示数据")
                    if actor is None:
                        return
                    seeded = hcd_db.seed_demo_codings()
                    # P1-5 幂等：演示批次已存在则复用（重复点击不再累积批次、
                    # 版本冲突不再崩页）
                    demo_batches = [b for b in hcd_db.list_iaa_batches()
                                    if int(b["coder_primary_id"])
                                    == hcd_db.DEMO_CODER_ID]
                    if demo_batches:
                        batch_id = int(demo_batches[0]["id"])
                    else:
                        batch_id = hcd_db.create_iaa_batch(
                            "演示批次（预编码）", 50, 2026,
                            hcd_db.DEMO_CODER_ID, hcd_db.DEMO_CODER_ID2,
                            created_by=int(actor["id"]))
                    alpha = (hcd_db.compute_batch_reliability(
                        int(batch_id), computed_by=int(actor["id"]))
                        if batch_id else {"ok": False})
                    run_id = None
                    matrix = hcd_cluster.load_hcd_matrix(hcd_db.DEMO_CODER_ID)
                    if matrix["ok"]:
                        dendro = hcd_cluster.build_hcd_dendrogram(matrix, k=5)
                        recut = hcd_cluster.recut_clusters(dendro, 5)
                        ranking = hcd_cluster.compute_hcd_typicality(dendro,
                                                                     recut)
                        # 已有演示运行则复用版本号（UNIQUE 幂等）
                        demo_runs = [r for r in hcd_cluster.list_hcd_cluster_runs()
                                     if int(r["coder_id"] or 0)
                                     == hcd_db.DEMO_CODER_ID]
                        run_id = hcd_cluster.save_hcd_cluster_run(
                            dendro, recut, ranking,
                            version=demo_runs[0]["version"] if demo_runs
                            else "演示-预编码",
                            created_by=int(actor["id"]),
                            coder_id=hcd_db.DEMO_CODER_ID)
                    # batch75 H7：锁定闸与手动路径同一契约（set_hcd_cluster_locked
                    # docstring「页面层先校验 batch_has_passed」）——演示 α 不达标
                    # 只生成运行不锁定（⑥ 只消费 locked 标志，绕闸即 G3 失守）
                    if run_id and (alpha or {}).get("passed"):
                        for c in (hcd_cluster.get_hcd_cluster_run(
                                run_id) or {}).get("clusters", []):
                            hcd_cluster.set_hcd_cluster_locked(
                                int(c["cluster_id"]), True,
                                locked_by=int(actor["id"]))
                    locked_note = _t("簇已锁定", "clusters locked") \
                        if (alpha or {}).get("passed") \
                        else _t("α 未达标——簇未锁定（仅演示运行）",
                                "alpha below gate — clusters not locked")
                    ui_kit.flash(_t(
                        "演示数据就绪：编码 {seeded} 条 ×2 套，批次 #{bid}（α={ov}），"
                        "聚类运行 {rid}（{locked}）——④⑥⑦ 现已可全链查看。",
                        "Demo data ready.").format(
                            seeded=seeded["seeded"], bid=batch_id,
                            ov=alpha.get("overall_alpha"),
                            rid=f"#{run_id}" if run_id else "（复用已有）",
                            locked=locked_note))
                    st.rerun()
            with c_demo2:
                if st.button(_t("清除演示数据", "Clear demo data"),
                             key="hcd_btn_demo_clear"):
                    if _gate(_ADMIN_ROLES, "清除演示数据") is None:
                        return
                    counts = hcd_db.clear_demo_data()
                    ui_kit.flash(_t(
                        "演示数据已清除：编码 {c} 行、批次 {b} 个、运行 {r} 个。",
                        "Demo data cleared.").format(
                            c=counts["codings"], b=counts["batches"],
                            r=counts["runs"]))
                    st.rerun()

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
                     expanded=False, on_change="rerun"):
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
    with st.expander(_t(f"历史运行（{len(runs)}）", "Run history"), expanded=False, on_change="rerun"):
        st.dataframe(pd.DataFrame([{
            "运行": f"#{r['id']}",
            _t("时间", "time"): r["computed_at"],
            _t("overall α", "overall α"): r["overall_alpha"],
            _t("达标", "passed"): _t("✅ 是", "✅ yes") if r["passed"]
            else _t("❌ 否", "❌ no"),
            _t("冲突条目", "conflicts"): len(r.get("conflicts") or []),
        } for r in runs]), width='stretch', hide_index=True)

    _render_matrix_export(batch, latest)


def _alpha_display_rows(per_feature: Dict[str, Any]) -> List[Dict[str, Any]]:
    """逐特征 α 展示行：内置 19 码恒定齐全 + 自定义码Append；不可算显示 —。

    历史运行（M4 新增前）per_feature 可能缺码——图表与表格按 HCD_CODES
    补 None，避免「整列消失/没有分数」的错觉。
    """
    codes = list(hcd_db.HCD_CODES)
    codes += sorted(c for c in per_feature if c not in hcd_db.HCD_CODES)
    rows = []
    for code in codes:
        raw = per_feature.get(code)
        alpha = None if raw is None else float(raw)
        rows.append({
            _t("特征", "Feature"): code,
            _t("α", "α"): None if alpha is None else round(alpha, 3),
            _t("判定", "Verdict"): (
                _t("不可算", "n/a") if alpha is None
                else _t("达标", "pass") if alpha >= hcd_db.LOW_ALPHA_THRESHOLD
                else _t("未达标", "below")),
        })
    return rows


def _conflict_export_rows(conflicts: List[Dict[str, Any]],
                          batch: Dict[str, Any],
                          name_map: Dict[int, str]) -> List[Dict[str, Any]]:
    """冲突表导出行：逐条列出义位/特征/双方取值（展示名由 name_map 解析）。"""
    primary = int(batch["coder_primary_id"])
    second = batch.get("coder_second_id")
    rows = []
    for c in conflicts:
        values = {int(k): v for k, v in (c.get("values") or {}).items()}
        rows.append({
            "sense_id": c.get("sense_id"),
            _t("词目", "verb"): c.get("verb"),
            _t("义位", "sense"): c.get("sense_label"),
            _t("特征", "feature"): c.get("code"),
            _t("主标注者", "primary"): name_map.get(primary, primary),
            _t("主标注者取值", "primary value"): values.get(primary),
            _t("副标注者", "second"): (
                name_map.get(int(second), second) if second is not None else "—"),
            _t("副标注者取值", "second value"): (
                values.get(int(second)) if second is not None else None),
        })
    return rows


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
    alpha_rows = _alpha_display_rows(per_feature)
    ordered = {r[_t("特征", "Feature")]: r[_t("α", "α")] for r in alpha_rows}
    _per_feature_chart(ordered)
    st.caption(_t("逐特征 α 数值表（负值与不可算项同样明文列出）。",
                  "Per-feature α table (negative and n/a values shown explicitly)."))
    st.dataframe(pd.DataFrame(alpha_rows), width='stretch', hide_index=True)

    conflicts = run.get("conflicts") or []
    st.markdown(
        f"<h3 style='{HEADER_H3}'>⚔️ {_t('冲突条目清单', 'Conflict List')}"
        f"（{len(conflicts)}）</h3>", unsafe_allow_html=True)
    if conflicts:
        export_rows = _conflict_export_rows(conflicts, batch, _user_name_map())
        st.dataframe(pd.DataFrame(export_rows), width='stretch', hide_index=True)
        buf = io.BytesIO()
        pd.DataFrame(export_rows).to_excel(buf, index=False, engine="openpyxl")
        st.download_button(
            _t("导出冲突表（xlsx）", "Export conflict table (xlsx)"),
            data=buf.getvalue(),
            file_name=f"HCD信度冲突表_批次{batch['id']}_{date.today().isoformat()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"hcd_conflict_export_{batch['id']}_{run.get('id')}",
        )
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
        # 负值 α 有效（低于随机一致），此前固定下界 -0.1 会把 C1/P4 等
        # 负分柱与标签裁掉，看起来像「没有分数」——按数据动态扩下界
        lower = min(-0.1, min(values, default=0.0) - 0.08)
        fig.update_layout(yaxis_range=[lower, 1.1],
                          yaxis_title="Krippendorff's α",
                          height=380, margin=dict(l=10, r=10, t=30, b=10))
        st.plotly_chart(fig, width='stretch')
    except ImportError:
        st.bar_chart(pd.Series(values, index=names))


# 编码表导出列序（与 d2 语义特征标注编码表.xlsx 原列序一致）
_EXPORT_COLUMNS = (
    ["序号", "词目", "Levin 类别", "OALD10 义项号", "义位标签",
     "OALD10 释义", "OALD10 典型例句"]
    + hcd_db.HCD_CODES
    + ["原型/边界成员", "双证据备注", "标注者"]
)


@st.cache_data(show_spinner=False)
def _matrix_rows_cached(coder_id: int, fingerprint: str) -> List[Dict[str, Any]]:
    """主标注者编码矩阵行缓存（键=编码内容指纹——计数不变但值被修订时
    仍会失效，P1-3：冲突修订工作流曾导出修订前数值）。"""
    return hcd_db.get_matrix_rows(coder_id)


def _matrix_content_fingerprint(coder_id: int) -> str:
    """编码内容指纹（逐义位特征值序列 sha256；bundle/矩阵导出缓存共用）。"""
    rows = hcd_db.get_matrix_rows(coder_id)
    payload = [[int(r["id"]), sorted((r.get("features") or {}).items())]
               for r in rows]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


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
    rows = _matrix_rows_cached(primary_id,
                               _matrix_content_fingerprint(primary_id))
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
        "矩阵口径：290 保留义位 × 19 编码列（P5+M10+C1 共 16 列进 Gower 矩阵，"
        "A1-A3 仅核验）；取主标注者编码；批次运行 #{run} 达标（α={ov}）。",
        "Matrix: retained senses × 19 columns; primary coder's coding.",
    ).format(run=latest_run["id"], ov=latest_run.get("overall_alpha")))


# ============================================
# ④ 语义分析（步骤 4：Gower/UPGMA/谱系树/MDS/原型/G3 锁定）
# ============================================

def _matrix_coder_candidates(me: Dict[str, Any]) -> List[int]:
    """矩阵来源候选（有序去重）：真实批次主标注者（最新在前）→ 其他真实
    落码者 → 当前用户 → 演示标注者（-1，仅在有演示编码时兜底）。"""
    candidates: List[int] = []
    batches = hcd_db.list_iaa_batches()
    for b in batches:
        pid = int(b.get("coder_primary_id") or 0)
        if pid > 0 and pid not in candidates:
            candidates.append(pid)
    coders = hcd_db.list_coding_coders()
    if int(me["id"]) in coders and int(me["id"]) not in candidates:
        candidates.append(int(me["id"]))
    for c in coders:
        if c > 0 and c not in candidates:
            candidates.append(c)
    # AI 初始标注（-3）优先于演示（-1）：AI 初始标注是待人工审核的真实
    # 建议编码；演示（crc32）仅是链路演示数据
    for special in (hcd_db.AI_CODER_ID, hcd_db.DEMO_CODER_ID):
        if special in coders and special not in candidates:
            candidates.append(special)
    return candidates


def _pick_matrix_with_fallback(
        me: Dict[str, Any]) -> Tuple[Optional[int], Optional[Dict[str, Any]], str]:
    """按完整率逐候选降级选矩阵（P0-1 反向问题修复）。

    真实来源（部分编码）会挡住完整的演示矩阵——逐候选试 load_hcd_matrix，
    取第一个 ok=True 的来源；全部不完整时取**完整率最高**者（页面据此显示
    闸提示，探索模式）。

    Returns:
        (coder_id, matrix, mode)：mode ∈ {"ok", "incomplete", "none"}。
    """
    best: Tuple[Optional[int], Optional[Dict[str, Any]], str] = (
        None, None, "none")
    best_ratio = -1.0
    for coder in _matrix_coder_candidates(me):
        matrix = hcd_cluster.load_hcd_matrix(coder)
        total = matrix.get("total") or 0
        done = total - (matrix.get("incomplete") or 0)
        ratio = done / total if total else 0.0
        if matrix.get("ok"):
            return coder, matrix, "ok"
        if ratio > best_ratio:
            best_ratio = ratio
            best = (coder, matrix, "incomplete")
    return best


@st.cache_data(show_spinner=False, max_entries=8)
def _build_dendro_cached(matrix: Dict[str, Any], k: int) -> Dict[str, Any]:
    """谱系树计算缓存（Gower 方阵 290×290 不随每次 rerun 重算）。"""
    return hcd_cluster.build_hcd_dendrogram(matrix, k=k)


def _render_hcd_dendrogram(dendro: Dict[str, Any]) -> None:
    """🌳 谱系树（plotly create_dendrogram + k 切分参考线；hcd 精简版）。"""
    import numpy as np

    from plotly.figure_factory import create_dendrogram

    k = dendro.get("k")
    cut = dendro.get("cut_height")
    # batch85：显式 squareform 压缩后再传 plotly——此前方阵直传靠 scipy
    # 对「对称空心方阵」的自动压缩兜底，每次渲染刷 ClusterWarning
    # （uncondensed distance matrix）；distfun 恒等收紧缩向量即无歧义
    from scipy.spatial.distance import squareform

    cond = squareform(np.asarray(dendro["distance_matrix"], dtype=float))
    fig = create_dendrogram(
        cond,
        distfun=lambda x: np.asarray(x),
        linkagefun=_hcd_linkage_fun,
        labels=dendro["labels"],
        color_threshold=cut,
    )
    if cut is not None:
        fig.add_hline(y=cut, line_dash="dash", line_color="#c53030",
                      annotation_text=f"k={k} 探索性切分参考线",
                      annotation_position="top right")
    fig.update_layout(height=560, margin=dict(l=10, r=10, t=40, b=10),
                      xaxis=dict(tickfont=dict(size=9)), plot_bgcolor="#ffffff")
    st.plotly_chart(fig, width='stretch')
    coph = dendro.get("cophenetic")
    coph_note = (f"cophenetic 共表相关系数 {coph:.3f}（越高树越保真两两距离）。"
                 if coph else "")
    st.caption(_t(
        f"方法：Gower 相异度（binary/nominal 不一致记 1，ordinal 归一差值）"
        f"+ average 联接（UPGMA），共 {dendro['n_senses']} 个义位、"
        f"{len(dendro['linkage'])} 次合并。{coph_note}层次树支持任意高度切割，"
        f"k=5 是论文试点的探索性解，不是唯一正确答案。"))


def _hcd_linkage_fun(condensed):
    """plotly linkagefun 回调：紧凑距离向量 → average 联接（复用纯函数）。"""
    from scipy.cluster.hierarchy import linkage as _scipy_linkage

    return _scipy_linkage(condensed, method="average")


def _render_hcd_graph(graph: Dict[str, Any]) -> None:
    """🕸️ 义位图谱（经典 MDS 前两轴散点：簇着色 + medoid 星标大标记）。"""
    import plotly.express as px

    if not graph or not graph.get("nodes"):
        st.warning(_t("图谱数据不足（成员少于 2 个）。"))
        return
    nodes = graph["nodes"]
    df = pd.DataFrame([{
        "x": n["x"], "y": n["y"], "簇": f"簇{n['cluster_no']}",
        "义位": n["label"], "medoid": bool(n.get("is_medoid")),
        "sense_id": n.get("sense_id"),
    } for n in nodes])
    fig = px.scatter(df, x="x", y="y", color="簇", text="义位",
                     symbol="medoid",
                     symbol_map={True: "star", False: "circle"},
                     hover_data={"x": ":.3f", "y": ":.3f", "sense_id": True},
                     template="plotly_white")
    fig.update_traces(textposition="top center", textfont_size=9)
    fig.update_layout(height=560, margin=dict(l=10, r=10, t=30, b=10))
    st.plotly_chart(fig, width='stretch')
    st.caption(_t(
        f"经典 MDS（Torgerson）前两主轴，解释率 "
        f"{float(graph.get('explained') or 0) * 100:.1f}%——两维投影不保证 "
        f"「原型几何居中」，以 medoid 星标呈现；边=簇内两两 Gower 距离"
        f"（前 {len(graph.get('edges') or [])} 条，明细见运行导出）。"))


def _workbook_bytes(sheets: Dict[str, List[Dict[str, Any]]]) -> bytes:
    """多 sheet xlsx 字节流（每步导出共用；sheet 名截到 Excel 31 字符）。"""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name, rows in sheets.items():
            pd.DataFrame(rows).to_excel(
                writer, sheet_name=str(name)[:31], index=False)
    return buf.getvalue()


def _render_tab_clustering(me: Dict[str, Any], roles: set) -> None:
    """步骤 4：谱系树/典型性/义位图谱/分立复核与锁定（闸门：编码完整率）。"""
    if not hcd_cluster.HAS_SCIPY:
        st.warning(_t("scipy 未安装，语义分析不可用（pip install scipy）。"))
        return
    coder_id, legacy_matrix, mode = _pick_matrix_with_fallback(me)

    # 批次125：切到 ①-B 分域细码——6 维名义变量替换 Gower 距离依据，
    # 通用 18/19 码仍留在 members[].features 供 ⑥ 模板/导出；旧源保留作对照。
    src_choice = st.radio(
        _t("聚类特征源", "Clustering feature source"),
        ["seed", "legacy"],
        format_func=lambda v: (
            _t("①-B 分域细码（6 维名义 · 推荐）", "①-B seed codes (6 nominal)")
            if v == "seed" else
            _t("旧通用码（16 项）", "Legacy 16 codes")),
        horizontal=True, key="hcd_cluster_feature_source")
    matrix = legacy_matrix
    if src_choice == "seed":
        matrix = hcd_cluster.load_hcd_seed_matrix(legacy_matrix)
        if matrix.get("reason") == "no_codebook":
            st.info(_t(
                "尚无生效 ①-B 码本——请先在「① 义位导入与甄别」页展开"
                "「①-B 编码属性归纳」导入并回填；或切回旧通用码。"))
            return
        if not matrix.get("ok") and (matrix.get("incomplete") or 0):
            mode = "incomplete"
    if mode == "none":
        st.info(_t("尚无任何编码——先在「② 语义特征标注」完成编码，"
                   "再回来做聚类。"))
        st.caption(_t(
            "💡 想先看完整链路效果？「③ 信度核验」页有「🎬 生成演示数据」一键"
            "预编码演示（可清除）。"))
        return
    if mode == "incomplete":
        done = matrix["total"] - matrix["incomplete"]
        feat_desc = (_t("①-B 6 维分域细码", "6 seed codes") if src_choice == "seed"
                     else _t("16 项聚类特征", "16 clustering codes"))
        st.warning(_t(
            "编码矩阵不完整：{done}/{total} 个保留义位的 {feat} 齐全"
            "（缺 {miss}）——回「②」补标后回来。聚类按标注者 {coder} 的编码计算。",
            "Coding matrix incomplete: {done}/{total} complete on {feat} "
            "({miss} missing).",
        ).format(done=done, total=matrix["total"], feat=feat_desc,
                 miss=matrix["incomplete"],
                 coder=_user_name_map().get(coder_id, str(coder_id))))
        return

    # 信度口径横幅：α 达标是 G3 锁定的硬前置（计算/探索不拦）
    batches = hcd_db.list_iaa_batches()
    passed = any(hcd_db.batch_has_passed(b["id"]) for b in batches)
    if not batches:
        st.info(_t("尚无信度批次——计算结果仅供内部探索；G3 锁定前须在「③」"
                   "完成抽样信度核验（α≥0.7）。"))
    elif not passed:
        st.warning(_t("信度批次均未达标（α<0.7）——以下结果仅供内部探索，"
                      "G3 锁定与论文用矩阵须以达标批次为准。"))

    names = _user_name_map()
    if src_choice == "seed":
        st.caption(_t(
            "聚类按 ①-B 生效码本 {v} 的 6 维分域细码计算（名义变量 Gower · "
            "average/UPGMA）；义位特征快照仍保留通用 18/19 码供 ⑥ 释义模板与导出。",
            "Matrix from ①-B codebook {v} (6 nominal codes; legacy codes kept).",
        ).format(v=matrix.get("codebook_version") or "—"))
    else:
        st.caption(_t(
            "聚类按 {coder} 的编码矩阵计算（Gower 相异度 · 16 项聚类特征，"
            "A1-A3 仅核验不进矩阵）。", "Matrix from coder {coder}.",
        ).format(coder=names.get(int(coder_id), str(coder_id))))

    dendro = _build_dendro_cached(matrix, hcd_cluster.DEFAULT_K)
    if not dendro or not dendro.get("linkage"):
        st.warning(_t("可聚类成员不足（<2 个）——编码数据异常，请检查②。"))
        return

    sub = st.tabs(["🌳 谱系树与切割", "🏆 典型性排序", "🕸️ 义位图谱",
                   "🧬 分立复核与锁定", "🗂️ 运行管理", "🧩 大类细分",
                   "🔑 码本组合分组"])

    with sub[0]:
        k_max = max(2, min(RECUT_K_MAX, dendro["n_senses"]))
        k_choice = st.slider(
            _t("切割簇数 k"), 2, k_max, hcd_cluster.DEFAULT_K, key="hcd_recut_k",
            help=_t("scipy fcluster(maxclust) 对当前谱系树重切（需求探索性解 "
                    "k=5）；拖动滑块只做轻量切分，不重算 Gower。"))
        _render_hcd_dendrogram(dendro)
        recut = hcd_cluster.recut_clusters(dendro, k_choice)
        if not recut:
            st.warning(f"k={k_choice} 无法重切。")
        else:
            rows = [{"簇": c["cluster_no"], "规模": c["size"],
                     "medoid": c["medoid"]["verb"] + f"-S{c['medoid']['sense_no']}"
                     if c["medoid"] else "—"}
                    for c in recut["clusters"]]
            st.dataframe(pd.DataFrame(rows), width='stretch',
                         hide_index=True)
            if _gate(_REVIEWER_PLUS, "保存聚类运行") is not None:
                if st.button(_t("保存为新运行版本", "Save as new run version"),
                             key="hcd_btn_save_run", type="primary"):
                    ranking = hcd_cluster.compute_hcd_typicality(dendro, recut)
                    run_id = hcd_cluster.save_hcd_cluster_run(
                        dendro, recut, ranking, created_by=int(me["id"]),
                        coder_id=int(coder_id))
                    if run_id:
                        ui_kit.flash(_t(
                            "聚类运行 #{id} 已保存（k={k}，{n} 簇）。",
                            "Run #{id} saved (k={k}, {n} clusters).",
                        ).format(id=run_id, k=recut["k"],
                                 n=recut["n_clusters"]))
                        st.rerun()
                    else:
                        st.error(_t("保存失败（版本冲突或数据库异常）。"))

    with sub[1]:
        recut2 = hcd_cluster.recut_clusters(
            dendro, st.slider(_t("分组簇数 k（典型性）"), 2, k_max,
                              hcd_cluster.DEFAULT_K, key="hcd_tier_k"))
        ranking = hcd_cluster.compute_hcd_typicality(dendro, recut2)
        if not ranking:
            st.warning(_t("典型性数据不足。"))
        else:
            st.caption(_t(
                "medoid=簇内到其他成员平均 Gower 距离最小者；tier 按到 medoid "
                "距离排名三分位（原型 ceil(n/3) / 次典型余量 / 边缘 ceil(n/3)，"
                "平局按 sense_id 稳定切分）。下列七步数据均可单独导出。"))
            st.dataframe(pd.DataFrame([{
                "簇": c["cluster_no"], "规模": c["size"],
                "medoid": (f"{c['medoid']['verb']}-S{c['medoid']['sense_no']}"
                           if c["medoid"] else "—"),
                "原型/次典型/边缘": "/".join(
                    str(sum(1 for m in c["members"]
                            if m["tier"] == t))
                    for t in ("prototype", "typical", "periphery")),
            } for c in ranking]), width='stretch', hide_index=True)

            sel_no = st.selectbox(
                _t("选择簇（七步工作流）", "Select cluster (7-step workflow)"),
                [c["cluster_no"] for c in ranking],
                format_func=lambda no: next(
                    c["cluster_name"] for c in ranking
                    if c["cluster_no"] == no),
                key="hcd_typicality_cluster")
            cl = next(c for c in ranking if c["cluster_no"] == sel_no)
            # 生效细分消费（batch120）：父簇已启用生效子簇方案时提供工作粒度
            # 选择——叶子子簇（簇1.1…）跑同一套七步工作流，上位视角仍看父簇
            cl, key_prefix, unit_tag = _resolve_typicality_unit(
                cl, f"typ_{sel_no}", f"簇{sel_no}")
            med = cl["medoid"] or {}
            vector_by_sense = {int(m["sense_id"]): m["features"]
                               for m in matrix["members"]}
            notes = {int(m["sense_id"]): m.get("coding_note")
                     for m in matrix["members"]}
            sense_by_id = {}
            for m in cl["members"]:
                srow = hcd_db.get_sense(int(m["sense_id"]))
                if srow:
                    sense_by_id[int(m["sense_id"])] = srow
            ctx = hcd_typicality.member_context(
                cl, vector_by_sense, sense_by_id, notes)
            feature_meta = _feature_meta_cached()
            cluster_meta = {
                "cluster_id": cl.get("cluster_id"),
                "cluster_no": cl["cluster_no"],
                "cluster_name": cl["cluster_name"],
                "size": cl["size"],
                "members": [{"sense_id": m["sense_id"], "lemma": m["verb"],
                             "sense_no": m["sense_no"],
                             "sense_label": m["sense_label"]}
                            for m in cl["members"]],
            }
            schema = _build_cluster_schema_cached(
                f"{key_prefix}_{_matrix_fingerprint(matrix)}",
                cluster_meta,
                [vector_by_sense[int(m["sense_id"])] for m in cl["members"]
                 if int(m["sense_id"]) in vector_by_sense],
                feature_meta)
            alpha_status = (_t("达标 α≥0.7", "passed α≥0.7") if passed
                            else _t("未达标/未运行", "below / not run"))
            method_rows = hcd_typicality.methodology_rows(
                cl, names.get(int(coder_id), str(coder_id)),
                _matrix_fingerprint(matrix), alpha_status)
            m1, m2, m3 = st.columns(3)
            m1.metric(_t("簇规模", "Cluster size"), cl["size"])
            m2.metric(_t("medoid", "medoid"),
                      f"{med.get('verb')}-S{med.get('sense_no')}")
            m3.metric(_t("共享核心/可变槽位", "Core / slots"),
                      f"{len(schema.get('core_features') or [])}/"
                      f"{len(schema.get('variable_slots') or [])}")
            _render_tier_bars(cl)

            # ① 基础材料：三分位矩阵（16 聚类特征 + A 组分列）
            with st.expander(_t("① 基础材料：medoid 与三分位特征矩阵",
                                "① Base material: medoid & tertile matrix"),
                             expanded=True, on_change="rerun"):
                base_rows = hcd_typicality.base_material_rows(ctx, feature_meta)
                st.dataframe(pd.DataFrame(base_rows), width='stretch',
                             hide_index=True)
                st.download_button(
                    _t("导出① 基础材料（xlsx）", "Export step 1 (xlsx)"),
                    data=_workbook_bytes({
                        "00_方法与参数": method_rows,
                        "01_簇成员清单": [{k: r[k] for k in
                                       ("排名", "层级", "到 medoid 距离",
                                        "是否 medoid", "sense_id", "词目",
                                        "义项号", "义位标签")} for r in base_rows],
                        "02_聚类特征矩阵16": base_rows,
                        "03_A组句法核验": [{k: r[k] for k in
                                        ("sense_id", "词目", "义项号",
                                         "A1", "A2", "A3", "双证据备注")}
                                       for r in base_rows],
                    }),
                    file_name=f"HCD步骤1_{unit_tag}_基础材料.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"hcd_step1_export_{key_prefix}_{_matrix_fingerprint(matrix)}")
                st.caption(_t(
                    "02 表仅 16 项进聚类特征（P5+M10+C1）；A1-A3 单列在 03 表，"
                    "不参与聚类与母图式归纳。", "16 clustering codes; A1-A3 separate."))

            # ②③ 母图式 / 参数槽：统计底表 + 核心 + 分布
            with st.expander(_t("②③ 共享母图式与可变参数槽",
                                "②③ Shared schema & variable slots"),
                             expanded=False, on_change="rerun"):
                stats_rows = hcd_typicality.feature_stats_rows(ctx, feature_meta)
                se = hcd_typicality.schema_export_rows(schema, feature_meta)
                st.caption(_t(
                    "确定性规则：均值=0 且方差=0 → 不取；哑变量/二元均值≥"
                    f"{hcd_typicality.CORE_THRESHOLD} → 共享核心，否则可变槽位；"
                    "序数/名义方差=0 → 共享取值，方差>0 → 可变槽位。",
                    "Deterministic schema rules."))
                st.dataframe(pd.DataFrame(stats_rows), width='stretch',
                             hide_index=True)
                st.caption(_t("共享核心要素", "Core features"))
                st.dataframe(pd.DataFrame(se["core"]), width='stretch',
                             hide_index=True)
                st.caption(_t("可变槽位取值分布", "Variable slot distributions"))
                st.dataframe(pd.DataFrame(se["slots"]), width='stretch',
                             hide_index=True)
                for step_no, sname in ((2, "母图式"), (3, "参数槽")):
                    st.download_button(
                        _t(f"导出{step_no} {sname}（xlsx）",
                           f"Export step {step_no} (xlsx)"),
                        data=_workbook_bytes({
                            "00_方法与参数": method_rows,
                            "01_逐特征统计与决策": stats_rows,
                            "02_共享核心": se["core"],
                            "03_槽位分布": se["slots"],
                            "04_逐成员槽位取值": hcd_typicality.slot_member_rows(
                                ctx, schema, feature_meta),
                        }),
                        file_name=f"HCD步骤{step_no}_{unit_tag}_{sname}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"hcd_step{step_no}_export_{key_prefix}_{_matrix_fingerprint(matrix)}")

            # ④ 两层释义模板
            with st.expander(_t("④ 两层释义模板：范畴说明 + 可实例化释义句",
                                "④ Two-layer template"), expanded=False,
                             on_change="rerun"):
                tpl_rows = hcd_typicality.template_instance_rows(
                    ctx, schema, feature_meta)
                st.caption(_t(
                    "引擎只给参考草稿，定稿须研究者裁定（版本留痕在「⑥ 图式"
                    "与释义模板」保存）。此处导出全体成员的槽位实例化结果。",
                    "Engine drafts only; researchers finalize in tab ⑥."))
                st.dataframe(pd.DataFrame([{
                    "词目": r["词目"], "层级": r["层级"],
                    "槽位取值": r["槽位取值"],
                    "释义句（草稿）": r["可实例化释义句（引擎草稿）"],
                    "OALD10": r["OALD10 释义"],
                    "Jaccard": r["Jaccard 词集相似度"],
                } for r in tpl_rows]), width='stretch', hide_index=True)
                st.download_button(
                    _t("导出④ 两层模板（xlsx）", "Export step 4 (xlsx)"),
                    data=_workbook_bytes({
                        "00_方法与参数": method_rows,
                        "01_范畴总说明": tpl_rows,
                        "02_可实例化释义句": tpl_rows,
                    }),
                    file_name=f"HCD步骤4_{unit_tag}_两层模板.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"hcd_step4_export_{key_prefix}_{_matrix_fingerprint(matrix)}")

            # ⑤ A1-A3 句法核验
            with st.expander(_t("⑤ A1-A3 句法核验（后置，不进聚类）",
                                "⑤ A1-A3 syntax check"), expanded=False,
                             on_change="rerun"):
                syn_rows = hcd_typicality.syntax_rows(ctx, feature_meta)
                st.dataframe(pd.DataFrame(syn_rows), width='stretch',
                             hide_index=True)
                st.download_button(
                    _t("导出⑤ 句法核验（xlsx）", "Export step 5 (xlsx)"),
                    data=_workbook_bytes({
                        "00_方法与参数": method_rows,
                        "01_A1-A3逐成员": syn_rows,
                    }),
                    file_name=f"HCD步骤5_{unit_tag}_句法核验.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"hcd_step5_export_{key_prefix}_{_matrix_fingerprint(matrix)}")

            # ⑥ 原型梯度
            with st.expander(_t("⑥ 原型梯度标注", "⑥ Prototype gradient"),
                             expanded=False, on_change="rerun"):
                grad_rows = hcd_typicality.gradient_rows(ctx)
                st.dataframe(pd.DataFrame(grad_rows), width='stretch',
                             hide_index=True)
                st.download_button(
                    _t("导出⑥ 原型梯度（xlsx）", "Export step 6 (xlsx)"),
                    data=_workbook_bytes({
                        "00_方法与参数": method_rows,
                        "01_原型梯度": grad_rows,
                    }),
                    file_name=f"HCD步骤6_{unit_tag}_原型梯度.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"hcd_step6_export_{key_prefix}_{_matrix_fingerprint(matrix)}")

            # ⑦ OALD 对比
            with st.expander(_t("⑦ 范畴化释义 vs OALD 逐条对比",
                                "⑦ Comparison with OALD"), expanded=False,
                             on_change="rerun"):
                cmp_rows = hcd_typicality.oald_comparison_rows(tpl_rows)
                st.dataframe(pd.DataFrame(cmp_rows), width='stretch',
                             hide_index=True)
                st.download_button(
                    _t("导出⑦ OALD 对比（xlsx）", "Export step 7 (xlsx)"),
                    data=_workbook_bytes({
                        "00_方法与参数": method_rows,
                        "01_逐条对比": cmp_rows,
                    }),
                    file_name=f"HCD步骤7_{unit_tag}_OALD对比.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"hcd_step7_export_{key_prefix}_{_matrix_fingerprint(matrix)}")

    with sub[2]:
        recut3 = hcd_cluster.recut_clusters(
            dendro, st.slider(_t("分组簇数 k（图谱）"), 2, k_max,
                              hcd_cluster.DEFAULT_K, key="hcd_graph_k"))
        graph = hcd_cluster.build_hcd_graph(dendro, recut3)
        _render_hcd_graph(graph)

    with sub[3]:
        _render_hcd_division(me, roles)

    with sub[4]:
        runs = hcd_cluster.list_hcd_cluster_runs()
        if not runs:
            st.info(_t("尚无已保存运行——在「谱系树与切割」调好 k 后保存。"))
        else:
            st.dataframe(pd.DataFrame([{
                "运行": f"#{r['id']}", "版本": r["version"],
                "算法": r["algorithm"], "义位数": r["n_senses"],
                "簇数": r["n_clusters"], "已锁定": r["n_locked"],
                "时间": r["created_at"],
            } for r in runs]), width='stretch', hide_index=True)
            if _REVIEWER_PLUS & roles:
                st.markdown("---")
                del_id = st.selectbox(_t("删除运行（级联删簇与成员）",
                                         "Delete run"), [r["id"] for r in runs],
                                      format_func=lambda rid: f"#{rid} "
                                      f"{next((r['version'] for r in runs if r['id'] == rid), '')}",
                                      key="hcd_del_run")
                confirm = st.checkbox(_t("确认删除（不可恢复，簇与成员一并删除）",
                                         "Confirm deletion"),
                                      key="hcd_del_confirm")
                if st.button(_t("删除所选运行", "Delete selected run"),
                             key="hcd_btn_del_run",
                             disabled=not confirm, type="primary"):
                    if _gate(_REVIEWER_PLUS, "删除聚类运行") is None:
                        return
                    if hcd_cluster.delete_hcd_cluster_run(int(del_id)):
                        ui_kit.flash(_t("运行 #{id} 已删除（簇与成员级联清除）。",
                                        ).format(id=del_id))
                        st.rerun()
                    else:
                        st.error(_t("删除失败（数据库异常）。"))

    with sub[5]:
        _render_tab_subclustering(me, roles, matrix, passed, names,
                                  int(coder_id) if coder_id else None)

    with sub[6]:
        st.caption(_t(
            "①-B 码本的确定性切分：按域内细码联合取值精确分组（不走 Gower/UPGMA，"
            "无链式效应）。默认 D+G+R+M 四维——即论文 seed 试跑的"
            "「173 组 / 最大 8 条」口径；可切到含 A/S 的六维。"))
        use_all = st.toggle(_t("用全六维（D+G+R+M+A/S）", "Use all six codes"),
                            value=False, key="hcd_seed_group_all")
        multi_only = st.toggle(
            _t("仅看多成员组（隐藏单义位组）", "Multi-member groups only"),
            value=True, key="hcd_seed_group_multi_only")
        grp = hcd_cluster.seed_codebook_groups(use_all=use_all)
        if not grp.get("ok"):
            st.info(_t("尚无生效 ①-B 码本——请先在「① 义位导入与甄别」页"
                       "导入/回填后再来。"))
        else:
            # 默认隐藏单义位组：112/173 组为独行义位，作为可分性证据有效，
            # 但对编者逐组对照无信息量；开关关闭时仍可看全量。
            shown = [x for x in grp["groups"]
                     if not multi_only or x["size"] >= 2]
            gc1, gc2, gc3 = st.columns(3)
            gc1.metric(_t("显示组数", "Groups shown"), len(shown))
            gc2.metric(_t("最大组规模", "Largest group"), grp["max_size"])
            gc3.metric(_t("覆盖义位", "Senses covered"),
                       sum(x["size"] for x in shown))
            st.caption(_t(
                "共 {total} 组 / {all} 义位；单义位组 {single} 组已隐藏"
                "（关闭开关可看全量）。", "Total {total} groups / {all} senses; "
                "{single} single-member groups hidden.",
            ).format(total=grp["n_groups"], all=grp["n_senses"],
                     single=sum(1 for x in grp["groups"] if x["size"] < 2))
                if multi_only else _t("当前显示全部 {total} 组。",
                                      "Showing all {total} groups.").format(
                    total=grp["n_groups"]))
            g_labels = {
                "domain": _t("域 D", "Domain D"),
                "gait_code": _t("步态 G", "Gait G"),
                "path_code": _t("路径 R", "Path R"),
                "manner_code": _t("情态 M", "Manner M"),
                "actor_code": _t("参与者 A", "Actor A"),
                "social_code": _t("社会 S", "Social S"),
            }
            st.caption(_t("生效码本 {v} · 分组维度 {keys}",
                          "Codebook {v} · keys {keys}").format(
                v=grp["version"],
                keys=" + ".join(g_labels[k] for k in grp["keys"])))
            st.dataframe(pd.DataFrame([{
                _t("组", "Group"): i,
                _t("规模", "Size"): g["size"],
                **{g_labels[k]: g["codes"][k] for k in grp["keys"]},
                _t("代表义位", "Representative"):
                    f"{g['members'][0]['verb']}-S{g['members'][0]['sense_no']}",
            } for i, g in enumerate(shown, start=1)]),
                width="stretch", hide_index=True)
            with st.expander(_t("展开查看每组全部义位", "All members per group"),
                             expanded=False):
                for i, g in enumerate(shown, start=1):
                    st.markdown(f"**{_t('组', 'Group')}{i}（{g['size']}）**："
                                + "、".join(
                                    f"{m['verb']}-S{m['sense_no']}"
                                    for m in g["members"]))
            export_rows = []
            for i, g in enumerate(shown, start=1):
                for m in g["members"]:
                    export_rows.append({
                        _t("组号", "Group"): i,
                        _t("组规模", "Group size"): g["size"],
                        **{g_labels[k]: g["codes"][k] for k in grp["keys"]},
                        _t("义位ID", "Sense ID"): m["sense_id"],
                        _t("词目", "Verb"): m["verb"],
                        _t("义项号", "Sense no."): m["sense_no"],
                        _t("义位标签", "Sense label"): m["sense_label"],
                        _t("释义", "Definition"): m["definition"],
                    })
            st.download_button(
                _t("导出码本组合分组（xlsx）", "Export seed groups (xlsx)"),
                data=_xlsx_bytes(_t("码本组合分组", "Seed codebook groups"),
                                 export_rows),
                file_name="hcd_seed_groups.xlsx")


# ============================================
# ④/🧩 大类细分（batch120）：二阶聚类工作台 + 生效子簇叶子消费
# ============================================


@st.cache_data(show_spinner=False, ttl=15, max_entries=8)
def _load_sub_matrix_cached(run_id: int, cluster_id: int) -> Dict[str, Any]:
    """父簇子矩阵缓存（短 ttl：分立复核 merge/split 调整后快速失效）。"""
    return hcd_cluster.load_parent_cluster_matrix(run_id, cluster_id)


@st.cache_data(show_spinner=False, max_entries=16)
def _build_sub_dendro_cached(matrix: Dict[str, Any], k: int) -> Dict[str, Any]:
    """二阶谱系树缓存（子矩阵 Gower 方阵不随 rerun 重算，与一阶同策略）。"""
    return hcd_cluster.build_hcd_dendrogram(matrix, k=k)


@st.cache_data(show_spinner=False, max_entries=8)
def _parent_diag_cached(run_id: int, cluster_id: int) -> Dict[str, Any]:
    """父簇异质性诊断缓存（诊断内部现算 Gower 方阵，O(n²) 不随 rerun 重复）。"""
    return hcd_cluster.parent_cluster_diagnostics(
        _load_sub_matrix_cached(run_id, cluster_id))


@st.cache_data(show_spinner=False, max_entries=8)
def _sub_scan_cached(run_id: int, cluster_id: int) -> List[Dict[str, Any]]:
    """k_sub 扫描缓存（基于缓存的二阶树，逐 k recut+轮廓 O(k·n²) 不重跑）。"""
    base = _build_sub_dendro_cached(_load_sub_matrix_cached(run_id, cluster_id),
                                    hcd_cluster.DEFAULT_K)
    return hcd_cluster.silhouette_scan(base)


@st.cache_data(show_spinner=False, ttl=15, max_entries=8)
def _active_scheme_cached(sense_ids: Tuple[int, ...]) -> Optional[Dict[str, Any]]:
    """生效细分方案匹配缓存（短 ttl：保存/切换生效后快速可见）。"""
    return hcd_cluster.active_subrun_for_members(list(sense_ids))


def _resolve_typicality_unit(cl: Dict[str, Any], key_prefix: str,
                             unit_tag: str) -> Tuple[Dict[str, Any], str, str]:
    """典型性 tab 工作粒度解析：父簇整体 / 生效子簇叶子（batch120）。

    选中簇的成员集合若精确命中某生效细分方案的父簇 → 渲染粒度选择；
    选叶子时返回 subcluster_leaf_views 形状的子簇视图（tier 取保存时
    快照——G3 定稿口径；medoid 按 gower_to_medoid=0 判定）。未启用细分
    时原样返回，key_prefix/unit_tag 不变（父簇行为零变化）。
    """
    live_ids = tuple(sorted(int(m["sense_id"]) for m in cl["members"]))
    scheme = _active_scheme_cached(live_ids)
    if not scheme:
        return cl, key_prefix, unit_tag
    sub_full = hcd_cluster.get_hcd_subcluster_run(scheme["sub_run_id"])
    leaf_views = hcd_cluster.subcluster_leaf_views(sub_full or {})
    if not leaf_views:
        return cl, key_prefix, unit_tag
    st.info(_t(
        "该簇已启用生效细分方案 #{rid}（{ver}，{n} 个子簇）——可选择按子簇"
        "（叶子工作单元）运行七步工作流；上位母图式仍看「父簇整体」。",
        "Active sub-scheme #{rid} ({ver}, {n} subclusters) — run the "
        "7-step workflow per subcluster if preferred.",
    ).format(rid=scheme["sub_run_id"], ver=scheme["version"],
             n=len(leaf_views)))
    granularity = st.radio(
        _t("工作粒度", "Working unit"),
        [_t("父簇整体（上位）", "Parent cluster"),
         _t("生效子簇（叶子单元）", "Active subclusters")],
        key="hcd_typ_granularity")
    if granularity == _t("父簇整体（上位）", "Parent cluster"):
        return cl, key_prefix, unit_tag
    leaf_no = st.selectbox(
        _t("选择子簇（叶子单元）", "Select subcluster"),
        [v["cluster_no"] for v in leaf_views],
        format_func=lambda no: next(v["cluster_name"] for v in leaf_views
                                    if v["cluster_no"] == no),
        key="hcd_typ_leaf")
    leaf = next(v for v in leaf_views if v["cluster_no"] == leaf_no)
    return (leaf, f"leaf_{scheme['sub_run_id']}_{leaf_no}",
            f"簇{scheme['parent_cluster_no']}.{leaf_no}")


def _render_tab_subclustering(me: Dict[str, Any], roles: set,
                              matrix: Dict[str, Any], alpha_passed: bool,
                              names: Dict[int, str],
                              coder_id: Optional[int]) -> None:
    """🧩 大类细分（二阶聚类）：诊断 → k_sub 扫描 → 二阶树/切割 → 典型性 →
    局部 MDS → A1-A3 外部效度 → 保存/生效 → 子簇锁定（一阶运行零改动）。"""
    runs = hcd_cluster.list_hcd_cluster_runs()
    if not runs:
        st.info(_t("尚无已保存一阶运行——先在「🌳 谱系树与切割」保存一次运行，"
                   "再对其中异质性高的大类做二阶细分。"))
        return
    st.caption(_t(
        "层级嵌套范畴化：一阶运行保持不动；选一个异质性高的父簇，在同一套 "
        "16 码 Gower+UPGMA 框架下二次聚类得到子簇（簇1.1、簇1.2…）。细分"
        "方案依附父簇另存（多方案共存、指定一个生效方案），锁定粒度下沉到"
        "子簇——父簇的成员/树/图谱/快照均不被修改。"))
    run_id = st.selectbox(
        _t("选择一阶运行", "Select level-1 run"), [r["id"] for r in runs],
        format_func=lambda rid: f"#{rid} "
        f"{next((r['version'] for r in runs if r['id'] == rid), '')}",
        key="hcd_sub_prun")
    run = hcd_cluster.get_hcd_cluster_run(int(run_id))
    if not run or not run.get("clusters"):
        st.warning(_t("运行数据读取失败。"))
        return
    clusters = run["clusters"]
    sub_runs_all = hcd_cluster.list_hcd_subcluster_runs(int(run_id))
    n_schemes: Dict[int, int] = {}
    active_of: Dict[int, int] = {}
    for r in sub_runs_all:
        cid = int(r["parent_cluster_id"])
        n_schemes[cid] = n_schemes.get(cid, 0) + 1
        if r.get("is_active"):
            active_of[cid] = int(r["id"])

    def _cl_label(cid: int) -> str:
        c = next((c for c in clusters if c["cluster_id"] == cid), None)
        if c is None:
            return f"#{cid}"
        extra = (f"，{n_schemes[cid]} 个细分方案" if cid in n_schemes else ""
                 ) + ("，已启用生效" if cid in active_of else "")
        return f"{c['name']}（{c['size']} 义位{extra}）"

    sel_id = st.selectbox(
        _t("选择父簇（细分对象，原簇不动）", "Select parent cluster"),
        [c["cluster_id"] for c in clusters],
        format_func=_cl_label, key="hcd_sub_pcluster")
    cluster = next(c for c in clusters if c["cluster_id"] == sel_id)
    pno = int(cluster["cluster_no"])

    subm = _load_sub_matrix_cached(int(run_id), int(sel_id))
    if not subm.get("ok"):
        msgs = {
            "run_not_found": "一阶运行不存在（已被删除？）。",
            "cluster_not_found": "父簇不存在（运行内容有变？）。",
            "no_coder": "该运行未记录编码标注者，无法重建编码矩阵。",
            "no_members": "父簇无成员。",
            "incomplete": "父簇成员编码不完整或已被修改——回「②」补标后重试，"
                          "或重新保存一阶运行。",
        }
        st.warning(_t(msgs.get(subm.get("reason") or "",
                               "父簇矩阵重建失败。")))
        if (subm.get("reason") or "") == "incomplete":
            st.caption(_t(
                f"缺码 {subm.get('incomplete', '?')}/{subm.get('total', '?')}。",
                f"Missing {subm.get('incomplete', '?')}/"
                f"{subm.get('total', '?')}."))
        return
    st.caption(_t(
        f"细分按标注者 {names.get(coder_id, str(coder_id))} 的编码子矩阵计算"
        "（与一阶同一 16 码、同一固定值域 Gower——子集方阵与全局方阵对应"
        "子阵逐位一致，两层可比；零方差常数特征只稀释距离绝对值，不改树形/"
        "medoid/轮廓系数）。"))

    # —— ① 父簇异质性诊断（细分触发判据，advisory 不硬闸）——
    diag = _parent_diag_cached(int(run_id), int(sel_id))
    if not diag:
        st.warning(_t("父簇成员不足（<2 个），无法二阶聚类。"))
        return
    st.markdown(f"<h3 style='{HEADER_H3}'>📐 父簇异质性诊断</h3>",
                unsafe_allow_html=True)
    share = diag.get("share")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(_t("规模 / 一阶占比", "Size / share"),
              f"{diag['n']}" + (f"（{share * 100:.0f}%）" if share else ""))
    m2.metric(_t("簇内平均 Gower", "Mean within"),
              f"{diag['mean_within']:.4f}")
    m3.metric(_t("直径（最大两两距离）", "Diameter"),
              f"{diag['diameter']:.4f}")
    m4.metric(_t("分化 / 常量特征", "Active / constant"),
              f"{diag['n_active']}/{len(diag['constant_codes'])}")
    st.caption(_t(
        f"上位共性（全簇同值，不制造内部分化）：{('、'.join(diag['constant_codes']) or '—')}"
        f"；内部分化特征（细分将由这些驱动）：{('、'.join(diag['active_codes']) or '—')}。"))
    # 槽位爆炸证据（词典学收敛度）：整个父簇的母图式核心 vs 槽位
    feature_meta = _feature_meta_cached()
    schema = _build_cluster_schema_cached(
        f"subdiag_{run_id}_{sel_id}_{_matrix_fingerprint(matrix)}",
        {"cluster_id": cluster["cluster_id"], "cluster_no": pno,
         "cluster_name": cluster["name"], "size": cluster["size"],
         "members": [{"sense_id": m["sense_id"], "lemma": m["verb"],
                      "sense_no": m["sense_no"],
                      "sense_label": m["sense_label"]}
                     for m in subm["members"]]},
        [m["features"] for m in subm["members"]], feature_meta)
    n_core = len(schema.get("core_features") or [])
    n_slot = len(schema.get("variable_slots") or [])
    suggest = (diag["n"] >= 40 or (share or 0) >= 0.4) and diag["n_active"] >= 1
    if suggest or n_slot > n_core:
        st.info(_t(
            "细分触发信号：规模偏大且存在内部分化特征"
            f"（母图式核心 {n_core} / 可变槽位 {n_slot}——槽位偏多说明统一"
            "母图式趋于空洞化）。以上为参考判据，是否细分由研究者裁决。",
            "Subdivision signals present (advisory)."))
    else:
        st.caption(_t(
            "当前判据未触发强细分信号（规模/分化特征/槽位收敛度），仍可探索"
            "性下切。"))

    # —— ② k_sub 扫描诊断 ——
    st.markdown(f"<h3 style='{HEADER_H3}'>🔎 k_sub 扫描诊断</h3>",
                unsafe_allow_html=True)
    scan = _sub_scan_cached(int(run_id), int(sel_id))
    best_k: Optional[int] = None
    if scan:
        best_row = max(scan, key=lambda r: (r["mean_sil"]
                                            if r["mean_sil"] is not None else -2))
        best_k = int(best_row["k"])
        st.dataframe(pd.DataFrame([{
            "k": r["k"],
            "平均轮廓系数": r["mean_sil"],
            "最小轮廓系数": r["min_sil"],
            "最小子簇": r["min_size"],
            "最大子簇占比": r["max_share"],
            "切割高度": r["cut_height"],
            "高度跃迁": r["height_gap"],
            "平均可变槽位": r["avg_slots"],
        } for r in scan]), width='stretch', hide_index=True)
        st.caption(_t(
            f"轮廓系数在子方阵内计算（衡量子簇间相对分离度）。参考 k={best_k}"
            "（平均轮廓最高）。最大子簇占比接近 1 = 链式效应只剥出孤岛、"
            "主体未拆开；平均可变槽位随 k 收敛 = 母图式更紧凑——找「统计"
            "合理 + 模板最简」平衡点，最终 k 由研究者裁决。"))
    else:
        st.caption(_t("k 扫描不可用（scipy 缺失或成员过少）。"))

    # —— ③ 二阶谱系树与切割 ——
    st.markdown(f"<h3 style='{HEADER_H3}'>🌳 二阶谱系树与切割（父簇 簇{pno}）</h3>",
                unsafe_allow_html=True)
    n_sub = len(subm["members"])
    k_sub_max = max(2, min(RECUT_K_MAX, n_sub))
    k_default = min(best_k, k_sub_max) if best_k else hcd_cluster.DEFAULT_K
    k_sub = st.slider(
        _t("二阶切割簇数 k_sub", "Sub-cluster k"), 2, k_sub_max,
        max(2, min(k_default, k_sub_max)), key="hcd_sub_k",
        help=_t("fcluster(maxclust) 对父簇子树重切；默认取扫描中平均轮廓"
                "最高的 k。层级深度限定两层（上位大类 → 基本层次子簇）。"))
    sub_dendro = _build_sub_dendro_cached(subm, k_sub)
    if not sub_dendro or not sub_dendro.get("linkage"):
        st.warning(_t("二阶树构建失败（成员不足或计算异常）。"))
        return
    _render_hcd_dendrogram(sub_dendro)
    recut = hcd_cluster.recut_clusters(sub_dendro, k_sub)
    if not recut:
        st.warning(f"k_sub={k_sub} 无法重切。")
        return
    ranking = hcd_cluster.compute_hcd_typicality(sub_dendro, recut)
    st.dataframe(pd.DataFrame([{
        "子簇": f"簇{pno}.{c['cluster_no']}",
        "规模": c["size"],
        "medoid": (f"{c['medoid']['verb']}-S{c['medoid']['sense_no']}"
                   if c["medoid"] else "—"),
        "原型/次典型/边缘": "/".join(
            str(sum(1 for m in c["members"] if m["tier"] == t))
            for t in ("prototype", "typical", "periphery")),
    } for c in ranking]), width='stretch', hide_index=True)

    # —— ④ 局部义位图谱（子矩阵独立 MDS：分化轴对准簇内结构）——
    graph = hcd_cluster.build_hcd_graph(sub_dendro, recut)
    _render_hcd_graph(graph)
    st.caption(_t(
        "局部 MDS 基于父簇子方阵独立重投影——前两轴自动对准簇内分化轴"
        "（而非一阶全局轴上被压成一团），解释率如实展示。"))

    # —— ⑤ A1-A3 句法外部效度交叉表（A 组从不进聚类矩阵）——
    with st.expander(_t("🔬 A1-A3 句法外部效度交叉表（后置核验）",
                        "🔬 A1-A3 syntax crosstab (external validity)"),
                     expanded=False, on_change="rerun"):
        ct = hcd_cluster.syntax_crosstab(subm, recut, pno)
        if ct.get("rows"):
            st.dataframe(pd.DataFrame(ct["rows"]), width='stretch',
                         hide_index=True)
        if ct.get("tests"):
            st.dataframe(pd.DataFrame(ct["tests"]), width='stretch',
                         hide_index=True)
        st.caption(_t(
            "子簇由语义特征切出——若在未参与聚类的 A1（终点 NP 强制）/"
            "A2（路径须 PP）/A3（Figure 严格约束）上也分化，即为子簇结构的"
            "外部句法效度证据。期望频数过小时 χ² 近似失真，p 值仅供参照。"))

    # —— 保存（reviewer+；一阶三表零改动）——
    if _gate(_REVIEWER_PLUS, "保存细分方案") is not None:
        set_active = st.checkbox(
            _t("保存并设为父簇生效细分方案", "Save & set active for parent"),
            key="hcd_sub_save_active",
            help=_t("生效方案供「🏆 典型性排序」的叶子工作单元与下游消费；"
                    "同一父簇同时只有一个生效方案。"))
        if st.button(_t("保存为细分方案", "Save sub-scheme"),
                     key="hcd_sub_btn_save", type="primary"):
            new_id = hcd_cluster.save_hcd_subcluster_run(
                sub_dendro, recut, ranking,
                parent_run_id=int(run_id), parent_cluster_id=int(sel_id),
                parent_cluster_no=pno, created_by=int(me["id"]),
                coder_id=subm.get("coder_id"), set_active=set_active)
            if new_id:
                _active_scheme_cached.clear()
                ui_kit.flash(_t(
                    "细分方案 #{id} 已保存（{n} 个子簇{act}）。",
                    "Sub-scheme #{id} saved ({n} subclusters{act}).",
                ).format(id=new_id, n=recut["n_clusters"],
                         act="，已设为生效" if set_active else ""))
                st.rerun()
            else:
                st.error(_t("保存失败（版本冲突或数据库异常）。"))

    # —— 已保存方案管理：生效切换 / 子簇锁定（G3 下沉）/ 删除 ——
    st.markdown("---")
    st.markdown(f"<h3 style='{HEADER_H3}'>🗂️ 已保存细分方案（父簇 簇{pno}）</h3>",
                unsafe_allow_html=True)
    sub_runs = hcd_cluster.list_hcd_subcluster_runs(int(run_id), int(sel_id))
    if not sub_runs:
        st.info(_t("尚无细分方案——上方调好 k_sub 后保存。"))
        return
    st.dataframe(pd.DataFrame([{
        "方案": f"#{r['id']}", "版本": r["version"],
        "k": (r.get("params") or {}).get("k"),
        "子簇数": r["n_clusters"], "已锁定": r["n_locked"],
        "生效": "★" if r.get("is_active") else "", "时间": r["created_at"],
    } for r in sub_runs]), width='stretch', hide_index=True)
    if not (_REVIEWER_PLUS & roles):
        st.caption(_t("生效切换 / 子簇锁定 / 删除需审校及以上角色。"))
        return
    mg_id = st.selectbox(
        _t("选择方案", "Select scheme"), [r["id"] for r in sub_runs],
        format_func=lambda rid: f"#{rid} " + next(
            (r["version"] + ("（生效）" if r.get("is_active") else "")
             for r in sub_runs if r["id"] == rid), ""),
        key="hcd_sub_mgmt_run")
    mg = next(r for r in sub_runs if r["id"] == mg_id)
    c1, c2 = st.columns(2)
    with c1:
        if st.button(_t("取消生效" if mg.get("is_active") else "设为生效方案",
                        "Deactivate" if mg.get("is_active") else "Set active"),
                     key="hcd_sub_btn_active"):
            if hcd_cluster.set_active_hcd_subcluster_run(
                    int(mg_id), active=not mg.get("is_active")):
                _active_scheme_cached.clear()
                ui_kit.flash(_t("方案 #{id} 已{state}。").format(
                    id=mg_id,
                    state="设为生效" if not mg.get("is_active") else "取消生效"))
                st.rerun()
            else:
                st.error(_t("生效状态写入失败（数据库异常），请重试。"))
    with c2:
        confirm = st.checkbox(_t("确认删除（子簇与成员一并删除，父簇不受影响）",
                                 "Confirm deletion"),
                              key="hcd_sub_del_confirm")
        if st.button(_t("删除所选方案", "Delete scheme"),
                     key="hcd_sub_btn_del", disabled=not confirm,
                     type="primary"):
            if hcd_cluster.delete_hcd_subcluster_run(int(mg_id)):
                _active_scheme_cached.clear()
                ui_kit.flash(_t("细分方案 #{id} 已删除（父簇不受影响）。"
                                ).format(id=mg_id))
                st.rerun()
            else:
                st.error(_t("删除失败（数据库异常）。"))
    # 子簇锁定（G3 粒度下沉；α 达标硬闸与一阶同口径）
    st.caption(_t(
        "子簇锁定（G3）：需存在 α≥0.7 达标批次（「③」）；已细分父簇以子簇"
        "为锁定/释义单元。", "Subcluster lock (G3) requires a passed α batch."))
    mg_full = hcd_cluster.get_hcd_subcluster_run(int(mg_id))
    scl = (mg_full or {}).get("clusters") or []
    if not scl:
        st.caption(_t("方案无子簇数据。"))
        return
    lk = st.selectbox(
        _t("选择子簇", "Select subcluster"),
        [c["cluster_id"] for c in scl],
        format_func=lambda cid: next(
            f"{c['name']}（{c['size']} 义位）" + ("🔒" if c["locked"] else "")
            for c in scl if c["cluster_id"] == cid),
        key=f"hcd_sub_lock_cluster_{mg_id}")
    target = next(c for c in scl if c["cluster_id"] == lk)
    lock_it = st.toggle(_t("锁定该子簇（G3 复核完成）", "Lock this subcluster"),
                        value=bool(target["locked"]),
                        disabled=not alpha_passed,
                        key=f"hcd_sub_lock_{mg_id}_{lk}")
    if lock_it != bool(target["locked"]):
        if hcd_cluster.set_hcd_subcluster_locked(
                int(lk), lock_it, locked_by=int(me["id"])):
            ui_kit.flash(_t("子簇 {name} 已{state}。").format(
                name=target["name"],
                state="锁定" if lock_it else "解锁"))
            st.rerun()
        else:
            st.error(_t("锁定状态写入失败（数据库异常），请重试。"))


def _render_hcd_division(me: Dict[str, Any], roles: set) -> None:
    """🧬 G3 分立复核（merge/split/keep）+ 簇锁定（硬闸：α 达标批次存在）。"""
    runs = hcd_cluster.list_hcd_cluster_runs()
    if not runs:
        st.info(_t("尚无已保存运行——先在「谱系树与切割」保存一次运行。"))
        return
    run_id = st.selectbox(_t("选择运行", "Select run"),
                          [r["id"] for r in runs],
                          format_func=lambda rid: f"#{rid} "
                          f"{next((r['version'] for r in runs if r['id'] == rid), '')}",
                          key="hcd_div_run")
    run = hcd_cluster.get_hcd_cluster_run(int(run_id))
    if not run or not run.get("clusters"):
        st.warning(_t("运行数据读取失败。"))
        return
    alpha_ok = any(hcd_db.batch_has_passed(b["id"]) for b in hcd_db.list_iaa_batches())
    clusters = run["clusters"]
    labels = {c["cluster_no"]: c["name"] for c in clusters}

    if not alpha_ok:
        st.warning(_t(
            "锁定闸门未开：需存在 α≥0.7 达标批次（「③」运行信度后回来自动解锁）"
            "——merge/split 调整不受限。",
            "Lock gate closed: a passed α batch is required."))
    locked_cnt = hcd_cluster.count_locked_clusters(int(run_id))
    st.caption(_t("已锁定 {n}/{m} 簇——锁定簇流入「⑥ 图式与释义模板」。",
                  "{n}/{m} clusters locked.").format(
                      n=locked_cnt, m=len(clusters)))

    can_edit = bool(_EDITOR_PLUS & roles)
    sel_no = st.selectbox(_t("选择簇", "Select cluster"),
                          list(labels.keys()),
                          format_func=lambda no: labels[no], key="hcd_div_cluster")
    cluster = next(c for c in clusters if c["cluster_no"] == sel_no)
    badge = ("　" + get_badge_html("🔒 已锁定", "#2f855a")) if cluster["locked"] else ""
    st.markdown(f"**{cluster['name']}**（{cluster['size']} 义位）{badge}")

    if can_edit:
        edited = st.data_editor(
            pd.DataFrame([{
                "sense_id": m["sense_id"],
                "义位": f"{m['verb']}-S{m['sense_index']} {m['sense_label']}",
                "tier": m["tier"] or "—",
                "操作": "保留",
                "目标簇": "",
            } for m in cluster["members"]]),
            width='stretch', hide_index=True,
            column_config={
                "sense_id": st.column_config.NumberColumn(disabled=True),
                "义位": st.column_config.TextColumn(disabled=True),
                "tier": st.column_config.TextColumn(disabled=True),
                "操作": st.column_config.SelectboxColumn(
                    options=["保留", "并入其他簇", "拆分为单例"], required=True),
                "目标簇": st.column_config.SelectboxColumn(
                    options=[f"簇{no}" for no in labels if no != sel_no]),
            },
            key=f"hcd_div_editor_{run_id}_{sel_no}")
        actions = [(int(r["sense_id"]), r["操作"], r["目标簇"])
                   for _, r in edited.iterrows() if r["操作"] != "保留"]
        if st.button(_t("应用调整（merge/split）", "Apply merge/split"),
                     key="hcd_btn_div_apply", disabled=not actions):
            if _gate(_EDITOR_PLUS, "分立复核调整") is None:
                return
            ok = fail = 0
            for sid, op, target in actions:
                if op == "并入其他簇":
                    target_no = int(str(target).replace("簇", "") or 0)
                    done = (hcd_cluster.reassign_hcd_member(
                        sid, int(run_id), target_no)
                        if target_no else False)
                else:  # 拆分为单例
                    done = hcd_cluster.split_hcd_member(sid, int(run_id)) is not None
                ok += 1 if done else 0
                fail += 0 if done else 1
            hcd_cluster.refresh_hcd_cluster_sizes(int(run_id))
            if fail:
                st.error(_t("部分调整失败（{fail} 条——目标簇重复/数据异常）。",
                            ).format(fail=fail))
            else:
                ui_kit.flash(_t("分立复核调整完成：{n} 条生效。",
                                ).format(n=ok))
            st.rerun()
    else:
        st.dataframe(pd.DataFrame([{
            "义位": f"{m['verb']}-S{m['sense_index']} {m['sense_label']}",
            "tier": m["tier"] or "—",
        } for m in cluster["members"]]), width='stretch',
            hide_index=True)

    # 簇锁定（reviewer+ + α 达标硬闸）
    if not (_REVIEWER_PLUS & roles):
        return
    st.markdown("---")
    lock_it = st.toggle(_t("锁定本簇（G3 复核完成）", "Lock this cluster"),
                        value=bool(cluster["locked"]),
                        key=f"hcd_lock_{run_id}_{sel_no}",
                        disabled=not alpha_ok)
    if lock_it != bool(cluster["locked"]):
        if hcd_cluster.set_hcd_cluster_locked(
                int(cluster["cluster_id"]), lock_it, locked_by=int(me["id"])):
            ui_kit.flash(_t("簇 {name} 已{state}。",
                            ).format(name=cluster["name"],
                                     state="锁定" if lock_it else "解锁"))
            st.rerun()
        else:
            st.error(_t("锁定状态写入失败（数据库异常），请重试。"))


# ============================================
# ⑤ 语义检索、可视化与语料证据模块（原辅助模块 / 需求步骤 6：演示面 + 跳转，不做主流程产出）
# ============================================

def _render_tab_auxiliary() -> None:
    """需求步骤 6 的辅助模块（batch119 起挂 ⑤）：口径说明 + 平台内跳转。"""
    st.info(_t(
        "本模块用于核验与论文截图演示，**不作为主建模链路的产出**：语料是"
        "词目层数据（Word Sketch 不分词义），只作为义位图式判定的辅助证据，"
        "最终图式以人工标注为准。",
        "Semantic search, visualization and corpus evidence are for demonstration "
        "only (lemma-level corpus "
        "data; final schemas are human-annotated)."))
    cards = [
        ("search", "🔍 搜索释义", "输入动词查看四要素结构化分解释义、词簇图、例句"),
        ("semantic", "💬 以句搜义", "一句话描述 → Gower 最近邻反查义位，辅助辨析"),
        ("graph", "🕸️ 知识图谱", "171 词力导向图（词簇/词间关系）辅助观察语义网络"),
        ("corpus", "📊 语料数据集", "enTenTen21 Word Sketch：词频/图式重心得分/逐槽搭配"),
    ]
    cols = st.columns(2)
    for col, (page_key, title, desc) in zip([cols[0], cols[1], cols[0], cols[1]], cards):
        with col:
            with st.container(border=True):
                st.markdown(f"**{title}**")
                st.caption(desc)
                st.button(_t("前往使用", "Open"), key=f"hcd_aux_{page_key}",
                          width='stretch',
                          on_click=lambda pk=page_key:
                          st.session_state.update(page=pk))

    # —— 义位词目的语料证据（batch66 补全：按 verb 只读查 corpus_*）——
    st.markdown(f"<h3 style='{HEADER_H3}'>📎 义位词目的语料证据（词目层）</h3>",
                unsafe_allow_html=True)
    verbs = sorted({r["verb"] for r in hcd_db.list_senses(status="保留")})
    if not verbs:
        st.caption(_t("义位池为空——先在①导入。"))
        return
    sel_verb = st.selectbox(_t("选择词目", "Select verb"), verbs,
                            key="hcd_aux_verb")
    stats = get_corpus_word_stats(sel_verb)
    if not stats:
        st.caption(_t(
            "该词目不在语料集（corpus_* 表按词目收录 171 词，非全部 181 词目）"
            "——完整数据见「📊 语料数据集」页。"))
        return
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(_t("词频", "Frequency"), f"{stats.get('freq'):,}")
    c2.metric(_t("相对频次", "Rel. freq"), round(stats.get("relfreq") or 0, 6))
    c3.metric(_t("槽位数", "Slots"), stats.get("slot_count"))
    c4.metric(_t("搭配词数", "Collocates"), stats.get("collocate_count"))
    st.caption(_t(f"候选图式（词目层判定）：{stats.get('candidate_schema') or '—'}"
                  f"　·　检索时间 {stats.get('retrieved_at')}"))
    scores = get_corpus_schema_scores(sel_verb)
    if scores:
        st.markdown(f"**{_t('四类意象图式重心得分', 'Schema prominence scores')}**")
        st.dataframe(pd.DataFrame([{
            "图式": r["schema_name"],
            "覆盖槽位": f"{r['slots_present']}/{r['slots_defined']}",
            "coverage": round(r["coverage"] or 0, 3),
            "logDice 均值": round(r["mean_logdice"] or 0, 2),
            "prominence": round(r["prominence_score"] or 0, 3),
            "排名": r["cand_rank"],
        } for r in scores]), width='stretch', hide_index=True)
    evidence = get_corpus_schema_evidence(sel_verb, top_n=3)
    if evidence:
        with st.expander(_t("图式证据搭配（每图式前 3 条）", "Collocation evidence"),
                         expanded=False, on_change="rerun"):
            st.dataframe(pd.DataFrame([{
                "图式": r["schema_name"], "排名": r["rank_no"],
                "搭配词": r["word"], "logDice": round(r["logdice"] or 0, 2),
                "槽位": r["slot"],
            } for r in evidence]), width='stretch', hide_index=True)
    st.caption(_t(
        "⚠️ 语料是词目层数据（无词义消歧）——只作义位图式判定的辅助证据，"
        "不能自动赋值图式标签，最终以人工标注为准（需求步骤 6 口径）。"))


# ============================================
# ⑥ 图式与释义模板（需求步骤 5：母图式提炼 + 槽位实例化 + 人工修订留痕；batch119 起挂 ⑥）
# ============================================

_HCD_TIER_LABELS = {"prototype": "原型", "typical": "次典型",
                    "periphery": "边缘"}


@st.cache_data(show_spinner=False)
def _feature_meta_cached() -> Dict[str, Dict[str, Any]]:
    """feature_meta 缓存（batch113：④/⑥/⑦ 每次 rerun 都重建，纯函数缓存掉）。"""
    return hcd_template.hcd_feature_meta()


def _matrix_fingerprint(matrix: Dict[str, Any]) -> str:
    """编码矩阵指纹（成员 id + 特征值序列 sha256；母图式缓存键）。"""
    payload = [[m["sense_id"], sorted((m["features"] or {}).items())]
               for m in matrix["members"]]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]


@st.cache_data(show_spinner=False)
def _build_cluster_schema_cached(cluster_key: str, cluster_meta: Dict[str, Any],
                                 member_vectors: List[Dict[str, int]],
                                 feature_meta: Dict[str, Dict[str, Any]],
                                 ) -> Dict[str, Any]:
    """母图式提炼缓存（同簇同编码 → 不随 rerun 重算）。"""
    return hcd_template.build_cluster_schema(cluster_meta, member_vectors,
                                             feature_meta)


def _render_tab_templates(me: Dict[str, Any], roles: set) -> None:
    """步骤 5：只消费 G3 已锁定簇——母图式 → 四维模板 → 人工修订留痕。"""
    runs = hcd_cluster.list_hcd_cluster_runs()
    if not runs:
        st.info(_t("尚无聚类运行——先在「④ 聚类与图谱」保存一次运行。"))
        st.caption(_t(
            "💡 想先看完整链路效果？「③ 信度核验」页有「🎬 生成演示数据」一键"
            "预编码演示（可清除）。"))
        return
    # 排序：有锁定簇的运行排前（⑥ 只消费锁定簇——默认落用户可直接用的
    # 运行，而非「锁定闸」空态；同组内新 id 在前）
    locked_cnt = {r["id"]: hcd_cluster.count_locked_clusters(int(r["id"]))
                  for r in runs}
    runs = sorted(runs, key=lambda r: (locked_cnt[r["id"]] > 0, r["id"]),
                  reverse=True)
    run_id = st.selectbox(
        _t("选择运行（已锁定簇的运行排前）", "Select run (locked-first)"),
        [r["id"] for r in runs],
        format_func=lambda rid: next(
            f"#{rid} {r['version']}"
            + (f" · 已锁定 {locked_cnt[rid]} 簇" if locked_cnt[rid] else "")
            for r in runs if r["id"] == rid),
        key="hcd_tpl_run")
    run = hcd_cluster.get_hcd_cluster_run(int(run_id))
    locked = [c for c in (run or {}).get("clusters", []) if c["locked"]]
    if not locked:
        st.warning(_t(
            "锁定闸：尚无已锁定簇——需求口径（步骤 5）只对「复核完成锁定」的"
            "语义子簇提取母图式。先到「④ 分立复核与锁定」完成复核并锁定。",
            "No locked clusters — complete G3 review in tab ④ first."))
        return

    coder_id, matrix, mode = _pick_matrix_with_fallback(me)
    if mode != "ok":
        st.warning(_t("编码矩阵不完整——回「②」补标后回来。"))
        return
    vector_by_sense = {m["sense_id"]: m["features"] for m in matrix["members"]}

    sel_no = st.selectbox(_t("选择已锁定簇", "Select locked cluster"),
                          [c["cluster_no"] for c in locked],
                          format_func=lambda no: next(
                              c["name"] for c in locked
                              if c["cluster_no"] == no),
                          key="hcd_tpl_cluster")
    cluster = next(c for c in locked if c["cluster_no"] == sel_no)
    # 生效细分消费（batch121）：释义工作单元下沉——可选「父簇整体」或已
    # 锁定的叶子子簇（G3 同闸：未锁定子簇不进 ⑥）
    sub_scheme = hcd_cluster.active_hcd_subcluster_run(
        int(run_id), int(cluster["cluster_id"]))
    sub_units: List[Dict[str, Any]] = []
    if sub_scheme:
        sub_units = [c for c in ((hcd_cluster.get_hcd_subcluster_run(
            int(sub_scheme["id"])) or {}).get("clusters") or [])
            if c.get("locked")]
        if not sub_units:
            st.info(_t(
                "该簇已启用生效细分方案 #{rid}（{n} 个子簇）——但子簇均未"
                "锁定（G3 闸）：先到「④ 🧩 大类细分」复核锁定子簇，再回"
                "此处按叶子工作。",
                "Active sub-scheme #{rid}: lock subclusters in tab ④ first.",
            ).format(rid=sub_scheme["id"],
                     n=sub_scheme.get("n_clusters") or 0))
    else:
        # batch123：方案存在但未设生效时给出可见提示（此前完全静默——
        # 用户保存细分后回 ⑥ 找不到子簇入口的排查教训）
        schemes = hcd_cluster.list_hcd_subcluster_runs(
            int(run_id), int(cluster["cluster_id"]))
        if schemes:
            st.info(_t(
                "该簇已有 {n} 个细分方案（{vers}）但均未设为生效——到「④ "
                "🧩 大类细分 → 已保存细分方案」点「设为生效方案」后，此处"
                "才会出现工作单元（子簇）选择。",
                "{n} sub-scheme(s) exist but none is active — set one "
                "active in tab ④.",
            ).format(n=len(schemes), vers="、".join(
                f"#{r['id']} {r['version']}" for r in schemes[:3])))
    sub_cluster: Optional[Dict[str, Any]] = None
    if sub_units:
        def _unit_label(oid: Optional[int]) -> str:
            if oid is None:
                return (f"{cluster['name']}"
                        f"{_t('（父簇整体 · 上位母图式）', ' (parent)')}")
            c = next(c for c in sub_units if int(c["cluster_id"]) == oid)
            return f"{c['name']}（{_t('叶子子簇', 'leaf')}，{c['size']} 义位）🔒"

        sub_sel = st.selectbox(
            _t("工作单元（释义粒度，随细分下沉）",
               "Working unit (definition granularity)"),
            [None] + [int(c["cluster_id"]) for c in sub_units],
            format_func=_unit_label,
            key=f"hcd_tpl_unit_{cluster['cluster_id']}")  # 随父簇隔离
        sub_cluster = next((c for c in sub_units
                            if int(c["cluster_id"]) == sub_sel), None)

    unit_row = sub_cluster or cluster
    members = [m for m in unit_row["members"]
               if int(m["sense_id"]) in vector_by_sense]
    if not members:
        st.warning(_t("该簇成员缺编码向量（数据异常）。"))
        return

    feature_meta = _feature_meta_cached()
    member_vectors = [vector_by_sense[int(m["sense_id"])] for m in members]
    if sub_cluster is not None:
        # 叶子子簇：修订键走 hcd_schema_sub / hcd_slots_sub 命名空间
        # （sense_id = hcd_subclusters.id，与父簇 id 空间隔离）
        rev_id = int(sub_cluster["cluster_id"])
        rev_key = f"s{rev_id}"
        cluster_key = (f"sub{int(sub_scheme['id'])}_{sub_cluster['cluster_no']}"
                       f"_{_matrix_fingerprint(matrix)}")
        unit_label = sub_cluster["name"]
        schema_ref = f"subrun#{int(sub_scheme['id'])}/{sub_cluster['name']}"
        (latest_schema_rev, schema_defined_fn, list_schema_revs,
         save_schema_rev, latest_slots_fn, list_slots_revs,
         save_slots_fn) = (
            hcd_template.latest_hcd_sub_schema_revision,
            hcd_template.is_hcd_sub_schema_defined,
            hcd_template.list_hcd_sub_schema_revisions,
            hcd_template.save_hcd_sub_schema_revision,
            hcd_template.latest_hcd_sub_slots,
            hcd_template.list_hcd_sub_slots_revisions,
            hcd_template.save_hcd_sub_slots)
    else:
        rev_id = int(cluster["cluster_id"])
        rev_key = f"p{rev_id}"
        cluster_key = f"{run_id}_{sel_no}_{_matrix_fingerprint(matrix)}"
        unit_label = cluster["name"]
        schema_ref = f"run#{run_id}/簇{sel_no}"
        (latest_schema_rev, schema_defined_fn, list_schema_revs,
         save_schema_rev, latest_slots_fn, list_slots_revs,
         save_slots_fn) = (
            hcd_template.latest_hcd_schema_revision,
            hcd_template.is_hcd_schema_defined,
            hcd_template.list_hcd_schema_revisions,
            hcd_template.save_hcd_schema_revision,
            hcd_template.latest_hcd_slots,
            hcd_template.list_hcd_slots_revisions,
            hcd_template.save_hcd_slots)
    cluster_meta = {
        "cluster_id": rev_id,
        "cluster_no": int(unit_row["cluster_no"]),
        "cluster_name": unit_label,
        "size": unit_row["size"],
        "members": [{"sense_id": int(m["sense_id"]), "lemma": m["verb"],
                     "sense_no": m["sense_index"],
                     "sense_label": m["sense_label"]} for m in members],
    }
    schema = _build_cluster_schema_cached(cluster_key, cluster_meta,
                                          member_vectors, feature_meta)

    # —— 板块 1：共享母图式（batch116 职责反转：左统计只读 / 右研究者定稿）——
    st.markdown(f"<h3 style='{HEADER_H3}'>🧭 板块 1 · 共享母图式：{unit_label}</h3>",
                unsafe_allow_html=True)
    sc_stat, sc_def = st.columns([1, 1])
    with sc_stat:
        st.caption(_t("引擎参考（只读，不可修改）", "Engine reference (read-only)"))
        st.info(hcd_template.schema_statistics_text(
            member_vectors, feature_meta), icon="📊")
        st.caption(_t(
            "纯统计：高频共现特征 + 取值分布。图式是认知构型，引擎不作概括。",
            "Statistics only; the engine does not formulate schemas."))
    with sc_def:
        schema_rev = latest_schema_rev(rev_id)
        defined = schema_defined_fn(rev_id)
        st.caption(_t("研究者定稿", "Researcher definition"))
        if not defined:
            st.warning(_t("尚未定稿——图式由研究者录入，引擎不代写。",
                          "Not defined yet — the researcher writes the schema."))
        schema_current = (schema_rev or {}).get("revision_text") or \
            hcd_template.SCHEMA_UNDEFINED_TEXT
        st.markdown(f"**{schema_current}**")
        if schema_rev:
            st.caption(_t("（v{v}）", "(v{v})").format(v=schema_rev["version"]))

    if bool(_REVISE_ROLES & roles):
        with st.expander(_t("✒️ 自定义修改 / ↩️ 恢复未定稿",
                            "✒️ Revise / ↩️ Mark undefined"), expanded=False):
            st.caption(_t(
                "录入图式名称 + 中英双语定义；保存即版本留痕。「恢复未定稿」"
                "存为占位新版本，历史不删。",
                "Write schema name + bilingual definition; versions kept."))
            schema_text = st.text_area(
                _t("图式名称 + 中英双语定义", "Schema name + bilingual definition"),
                value=schema_current, height=130,
                key=f"hcd_schema_text_{rev_key}_"
                    f"{hashlib.md5(schema_current.encode()).hexdigest()[:8]}")
            schema_note = st.text_input(
                _t("修订要点（可选）", "Revision note (optional)"),
                key=f"hcd_schema_note_{rev_key}")
            sc1, sc2 = st.columns(2)
            with sc1:
                if st.button(_t("保存母图式定稿", "Save schema definition"),
                             key=f"hcd_btn_schema_save_{rev_key}",
                             disabled=(schema_text == schema_current
                                       or not schema_text.strip()),
                             type="primary"):
                    try:
                        res = save_schema_rev(
                            rev_id, schema_text, me,
                            note=schema_note or None, sense_ref=schema_ref)
                    except PermissionError as e:
                        st.error(f"⛔ {e}")
                    else:
                        if res.get("ok"):
                            ui_kit.flash(_t("母图式定稿已保存（v{v}）。").format(
                                v=res.get("version")))
                            st.rerun()
                        else:
                            st.error(_t("未保存：") + str(res.get("reason")))
            with sc2:
                if st.button(_t("↩️ 恢复未定稿", "↩️ Mark undefined"),
                             key=f"hcd_btn_schema_restore_{rev_key}",
                             disabled=not defined):
                    try:
                        res = save_schema_rev(
                            rev_id, hcd_template.SCHEMA_UNDEFINED_TEXT, me,
                            note=_t("恢复未定稿", "marked undefined"),
                            sense_ref=schema_ref)
                    except PermissionError as e:
                        st.error(f"⛔ {e}")
                    else:
                        if res.get("ok"):
                            ui_kit.flash(_t("已恢复未定稿（v{v}）。").format(
                                v=res.get("version")))
                            st.rerun()
                        else:
                            st.error(_t("恢复未保存：") + str(res.get("reason")))
    schema_history = list_schema_revs(rev_id)
    if schema_history:
        with st.expander(_t(f"母图式修订历史（{len(schema_history)}）",
                            "Schema revision history"), expanded=False):
            st.dataframe(pd.DataFrame([{
                "版本": f"v{r['version']}", "时间": r.get("created_at"),
                "修订人": r.get("edited_by_name") or r.get("edited_by"),
                "要点": r.get("note") or "",
            } for r in schema_history]), width='stretch', hide_index=True)

    # —— 板块 2：可变参数槽 + 释义句式（batch116 职责反转）——
    st.markdown(f"<h3 style='{HEADER_H3}'>🧩 板块 2 · 可变参数槽 + 释义句式</h3>",
                unsafe_allow_html=True)
    slots_rev = latest_slots_fn(rev_id)
    slots_payload_current = slots_rev or {"slots": [], "sentence": ""}
    bs_stat, bs_def = st.columns([1, 1])
    with bs_stat:
        st.caption(_t("引擎参考（只读，供遴选槽）", "Engine reference (read-only)"))
        st.info(hcd_template.schema_statistics_text(
            member_vectors, feature_meta), icon="📊")
        st.caption(_t(
            "槽由研究者遴选，引擎不预设槽集合——上表只是取值分布素材。",
            "Slots are selected by the researcher; the engine only lists distributions."))
    with bs_def:
        st.caption(_t(
            "研究者定稿：逐槽写「码｜中英标签｜占位符｜来源特征｜取值集合」，"
            "再写占位句式（如 (Figure) [Medium] travels … [boundedness].）。",
            "Researcher definition: slot rows + placeholder sentence."))
        st.json(slots_payload_current, expanded=False)

    if bool(_REVISE_ROLES & roles):
        with st.expander(_t("✒️ 自定义修改 / ↩️ 恢复未定稿（槽与句式）",
                            "✒️ Revise slots / ↩️ Mark undefined"), expanded=False):
            st.caption(_t(
                "每行一个槽；取值集合用逗号分隔（如 bounded=有界,unbounded=无界）。"
                "占位符即句式里的 [xxx]。保存即版本留痕。",
                "One slot per row; values comma-separated; placeholder = [xxx]."))
            df_slots = pd.DataFrame(
                slots_payload_current.get("slots") or [],
                columns=["id", "label_zh", "label_en", "placeholder",
                         "source_feature", "values"])
            edited = st.data_editor(
                df_slots, num_rows="dynamic", width='stretch',
                hide_index=True, key=f"hcd_slots_editor_{rev_key}")
            sentence = st.text_input(
                _t("占位释义句式", "Placeholder sentence"),
                value=slots_payload_current.get("sentence") or "",
                key=f"hcd_slots_sentence_{rev_key}")
            sl1, sl2 = st.columns(2)
            with sl1:
                if st.button(_t("保存槽与句式定稿", "Save slots & sentence"),
                             key=f"hcd_btn_slots_save_{rev_key}", type="primary"):
                    rows = edited.to_dict("records") if hasattr(edited, "to_dict") else []
                    payload = hcd_template.slots_payload(rows, sentence)
                    if not payload["slots"] or not payload["sentence"]:
                        st.error(_t("至少填一个槽和占位句式。", "Need a slot and a sentence."))
                    else:
                        try:
                            res = save_slots_fn(
                                rev_id, payload, me,
                                note=_t("研究者定稿槽与句式", "researcher-defined"),
                                sense_ref=schema_ref)
                        except PermissionError as e:
                            st.error(f"⛔ {e}")
                        else:
                            if res.get("ok"):
                                ui_kit.flash(_t("槽与句式已保存（v{v}）。").format(
                                    v=res.get("version")))
                                st.rerun()
                            else:
                                st.error(_t("未保存：") + str(res.get("reason")))
            with sl2:
                if st.button(_t("↩️ 恢复未定稿（槽与句式）", "↩️ Mark undefined"),
                             key=f"hcd_btn_slots_clear_{rev_key}",
                             disabled=not slots_rev):
                    empty = hcd_template.slots_payload([], "")
                    try:
                        res = save_slots_fn(
                            rev_id, empty, me,
                            note=_t("恢复未定稿", "marked undefined"),
                            sense_ref=schema_ref)
                    except PermissionError as e:
                        st.error(f"⛔ {e}")
                    else:
                        if res.get("ok"):
                            ui_kit.flash(_t("槽与句式已恢复未定稿（v{v}）。").format(
                                v=res.get("version")))
                            st.rerun()
                        else:
                            st.error(_t("恢复未保存：") + str(res.get("reason")))
    slots_history = list_slots_revs(rev_id)
    if slots_history:
        with st.expander(_t(f"槽与句式修订历史（{len(slots_history)}）",
                            "Slots & sentence history"), expanded=False):
            st.dataframe(pd.DataFrame([{
                "版本": f"v{r['version']}", "时间": r.get("created_at"),
                "修订人": r.get("edited_by_name") or r.get("edited_by"),
                "要点": r.get("note") or "",
            } for r in slots_history]), width='stretch', hide_index=True)

    # —— 逐义位模板 + 人工修订 ——
    st.markdown(f"<h3 style='{HEADER_H3}'>📝 板块 3 · 义位释义实例化</h3>",
                unsafe_allow_html=True)
    st.caption(_t(
        "引擎只做机械填槽与统计参考，**所有定稿由研究者裁定**："
        "修改文字保存即版本留痕，历史与初稿并排可回看。",
        "The engine only maps slots; the researcher decides the final text."))
    sense_ids = [int(m["sense_id"]) for m in members]
    sel_sid = st.selectbox(
        _t("选择义位", "Select sense"), sense_ids,
        format_func=lambda sid: next(
            f"{m['verb']}-S{m['sense_index']} {m['sense_label']}"
            for m in members if int(m["sense_id"]) == sid),
        key=f"hcd_tpl_sense_{rev_key}")  # 随工作单元隔离（batch121）
    sense_row = hcd_db.get_sense(sel_sid)
    if not sense_row:
        st.warning(_t("义位读取失败（数据异常）。"))
        return
    vector = vector_by_sense.get(sel_sid, {})
    tpl = hcd_template.build_sense_template(
        {"sense_id": sel_sid, "lemma": sense_row["verb"],
         "sense_no": sense_row["sense_index"],
         "sense_label": sense_row["sense_label"],
         "definition": sense_row.get("definition"),
         "language": "en", "source_dict": "OALD10"},
        vector, schema, feature_meta)

    # —— 板块 3：槽取值预览 + 生成释义（batch116 职责反转）——
    st.caption(_t(
        "以下为该义位的 19 维标注与槽映射结果（只读，来自②标注）；"
        "引擎只做机械填槽，定稿仍由研究者裁定。",
        "Slot mapping preview (read-only); the researcher decides the final text."))
    slot_rows_preview = []
    slot_values: Dict[str, str] = {}
    for slot in slots_payload_current.get("slots") or []:
        src = slot.get("source_feature") or ""
        raw = vector.get(src) if src else None
        # 机械映射：编码值 → 槽取值标签（研究者定稿的 values 里找 code）
        mapped = "—"
        if raw is not None:
            for item in slot.get("values") or []:
                try:
                    if int(item.get("code")) == int(raw):
                        mapped = item.get("label") or str(raw)
                        break
                except (TypeError, ValueError):
                    if item.get("code") == str(raw):
                        mapped = item.get("label") or str(raw)
                        break
            else:
                mapped = str(raw)
        slot_values[slot["id"]] = mapped
        slot_rows_preview.append({
            "槽": slot["id"], "中英标签": (slot.get("label_zh") or "") + " / "
                                     + (slot.get("label_en") or ""),
            "来源特征": src or "人工填写", "编码值": raw if raw is not None else "—",
            "槽取值": mapped,
        })
    if slot_rows_preview:
        st.dataframe(pd.DataFrame(slot_rows_preview), width='stretch', hide_index=True)
    else:
        st.info(_t("簇模板尚未定稿槽——板块 2 定稿后此处显示映射。",
                   "No slots defined yet — define them in board 2."))
    # 左：引擎初稿参考（只读）　右：研究者定稿编辑区（与板块 1/2 布局一致）
    ref_col, def_col = st.columns([1, 1])
    with ref_col:
        st.caption(_t("引擎初稿参考（只读，机械填槽）", "Engine draft reference (read-only)"))
        if st.button(_t("⚙️ 生成释义初稿", "⚙️ Generate draft"),
                     key=f"hcd_btn_gen_{sel_sid}",
                     disabled=not slots_payload_current.get("sentence")):
            figure = (sense_row.get("definition") or "").split()[0] if \
                sense_row.get("definition") else ""
            generated = hcd_template.instantiate_sentence(
                slots_payload_current, slot_values, figure)
            if generated:
                st.session_state[f"hcd_generated_{sel_sid}"] = generated
                ui_kit.flash(_t("初稿已生成，见下方参考区。", "Draft generated."))
            else:
                st.error(_t("句式为空，无法生成。", "Empty sentence."))
        generated_text = st.session_state.get(f"hcd_generated_{sel_sid}")
        if generated_text:
            st.info(generated_text, icon="⚙️")
            st.caption(_t("（引擎机械初稿，非定稿）", "(engine draft, not final)"))
        else:
            st.caption(_t("点上方按钮生成初稿。", "Click Generate to see a draft."))
        st.caption(_t("OALD10 原文对照", "OALD10 original"))
        st.markdown(sense_row.get("definition") or "—")

    rev = hcd_template.latest_hcd_revision(sel_sid)
    current_text = (rev or {}).get("revision_text") or generated_text or tpl["template_text"]
    with def_col:
        st.caption(_t("研究者定稿编辑区", "Researcher final-definition editor"))
        if not rev:
            st.caption(_t("当前为引擎初稿——定稿由研究者裁定。",
                          "Currently the engine draft; the researcher decides."))
        else:
            st.caption(_t("（研究者修订 v{v}）", "(researcher v{v})").format(
                v=rev["version"]))
        # 闸与 template_revision_db.CAN_REVISE_ROLES 对齐
        if bool(_REVISE_ROLES & roles):
            # key 带当前文字指纹：修订/恢复后强制重建，编辑框即时跟随
            new_text = st.text_area(
                _t("释义定稿文字", "Definition final text"),
                value=current_text, height=140,
                key=f"hcd_tpl_text_{sel_sid}_"
                    f"{hashlib.md5(current_text.encode()).hexdigest()[:8]}")
            rev_note_input = st.text_input(
                _t("修订要点（可选）", "Revision note (optional)"),
                key=f"hcd_tpl_note_{sel_sid}_"
                    f"{hashlib.md5(current_text.encode()).hexdigest()[:8]}")
            sv1, sv2 = st.columns(2)
            with sv1:
                if st.button(_t("保存定稿", "Save definition"),
                             key=f"hcd_btn_tpl_save_{sel_sid}",
                             disabled=new_text == current_text or not new_text.strip(),
                             type="primary"):
                    schema_ver = (latest_schema_rev(rev_id)
                                  or {}).get("version", 0)
                    slots_ver = (slots_rev or {}).get("version", 0) if slots_rev else 0
                    coding_fp = hashlib.md5(json.dumps(
                        vector, sort_keys=True, default=str).encode()).hexdigest()[:8]
                    provenance = (f"[溯源 图式v{schema_ver}/槽v{slots_ver}/编码{coding_fp}] "
                                  f"{rev_note_input or ''}").strip()
                    try:
                        result = hcd_template.save_hcd_revision(
                            sel_sid, new_text, me, note=provenance,
                            sense_ref=f"{sense_row['verb']}-S{sense_row['sense_index']}")
                    except PermissionError as e:
                        st.error(f"⛔ {e}")
                        return
                    if result.get("ok"):
                        ui_kit.flash(_t("释义定稿已保存（v{v}）。").format(
                            v=result.get("version")))
                        st.rerun()
                    else:
                        st.error(_t("未保存：") + str(result.get("reason")))
            with sv2:
                if st.button(_t("↩️ 一键恢复引擎初稿", "↩️ Restore engine draft"),
                             key=f"hcd_btn_tpl_restore_{sel_sid}",
                             disabled=(not rev or current_text == generated_text)):
                    try:
                        result = hcd_template.save_hcd_revision(
                            sel_sid, generated_text or tpl["template_text"], me,
                            note=_t("一键恢复引擎初稿", "restored engine draft"),
                            sense_ref=f"{sense_row['verb']}-S{sense_row['sense_index']}")
                    except PermissionError as e:
                        st.error(f"⛔ {e}")
                        return
                    if result.get("ok"):
                        ui_kit.flash(_t("已恢复引擎初稿（v{v}）。").format(
                            v=result.get("version")))
                        st.rerun()
                    else:
                        st.error(_t("恢复未保存：") + str(result.get("reason")))
        else:
            st.markdown(f"**{current_text}**")

    # 基线对照（需求步骤 5：修订版本留痕，和基线输出对照）
    if rev:
        with st.expander(_t("⚖️ 初稿对照：引擎生成 vs 研究者定稿",
                            "⚖️ Baseline vs revised"), expanded=False):
            base_col, final_col = st.columns(2)
            with base_col:
                st.markdown(f"**{_t('基线（引擎草稿）', 'Baseline (engine draft)')}**")
                st.markdown(tpl["template_text"])
            with final_col:
                st.markdown(f"**{_t('定稿（研究者修订 v%s）' % rev['version'], 'Final')}**")
                st.markdown((rev or {}).get("revision_text") or "")

    with st.expander(_t("语义参数维度结构", "Four-dimension structure"),
                     expanded=False):
        st.markdown(f"**{_t('图式维度', 'Schema')}**："
                    f"{(tpl['图式维度'] or {}).get('name') or '—'}")
        st.dataframe(pd.DataFrame(tpl["语义参数维度"]),
                     width='stretch', hide_index=True)
        st.caption(_t("句法维度（A1/A2 仅核验，不进聚类）："
                      f"{tpl['句法维度']['transitivity']}"))
        st.caption(_t("OALD10 词典原文（拆语法码）：",
                      "OALD10 original: ") + str(tpl["oald"].get("definition")))

    history = hcd_template.list_hcd_revisions(sel_sid)
    if history:
        with st.expander(_t(f"修订历史（{len(history)}）", "Revision history"),
                          expanded=False):
            st.dataframe(pd.DataFrame([{
                "版本": f"v{r['version']}", "时间": r.get("created_at"),
                "修订人": r.get("edited_by_name") or r.get("edited_by"),
                "要点": r.get("note") or "",
            } for r in history]), width='stretch', hide_index=True)


# ============================================
# ⑦ 复现材料导出（步骤 7：论文补充材料整套备份）
# ============================================

@st.cache_data(show_spinner=False, ttl=30)
def _replication_bundle_rows(coder_id: int, sig: str) -> Dict[str, Any]:
    """复现材料行集（batch67 重构：一次取数构建全部件，zip/单件共用）。

    sig = 编码内容指纹 + 运行/批次计数（编码修订、运行增删、批次增删任一
    变化 → 键变；ttl=30 兜底时间维度——兑现 docstring 新鲜度口径，P1-4）。
    返回 {filename: {"title": str, "rows": [...], "bytes": ...}}；空件不出现。
    """
    bundle: Dict[str, Any] = {}
    names = _user_name_map()
    coder_name = names.get(int(coder_id), str(coder_id))

    # ① 甄别清单
    rows = hcd_db.list_senses(limit=5000)
    if rows:
        bundle["hcd_screening_list.xlsx"] = {"title": "① 义位甄别清单", "rows": [
            {"序号": i, "词目": r["verb"], "Levin": r["levin_class"] or "",
             "义项号": r["sense_index"], "义位标签": r["sense_label"],
             "释义": r["definition"] or "", "状态": r["status"],
             "剔除原因": r["reject_reason"] or "",
             "原型/边界": r["membership"] or "",
             "双证据备注": r["dual_evidence_note"] or ""}
            for i, r in enumerate(rows, start=1)]}

    # ② 完整标注表
    matrix_rows = hcd_db.get_matrix_rows(coder_id)
    if matrix_rows:
        bundle["hcd_full_coding.xlsx"] = {"title": "② 完整标注表", "rows": [
            {"序号": i, "词目": r["verb"], "Levin": r["levin_class"] or "",
             "义项号": r["sense_index"], "义位标签": r["sense_label"],
             "释义": r["definition"] or "",
             **{c: (r.get("features") or {}).get(c) for c in hcd_db.HCD_CODES},
             "标注者": coder_name}
            for i, r in enumerate(matrix_rows, start=1)]}

    # ③ α 信度报告 + ③b 抽样清单（复现需要知道抽了哪些义位）
    alpha_rows, sample_rows = [], []
    for b in hcd_db.list_iaa_batches():
        runs = hcd_db.list_iaa_runs(int(b["id"]))
        if runs:
            latest = runs[0]
            alpha_rows.append({
                "批次": f"#{b['id']} {b['name']}", "样本": b["n_sample"],
                "seed": b["seed"], "overall α": latest["overall_alpha"],
                "达标": "是" if latest["passed"] else "否",
                "冲突条目": len(latest.get("conflicts") or []),
                "时间": latest["computed_at"]})
        batch = hcd_db.get_iaa_batch(int(b["id"]))
        if not batch:
            continue  # P1-7：批次读取失败跳过（fail-open）
        # 批量取义位（P2-4：逐条 get_sense 的 N+1 收口）
        sample_senses = hcd_db.get_senses_by_ids(
            batch.get("sense_id_list", []))
        for s in sample_senses:
            sample_rows.append({
                "批次": f"#{b['id']} {b['name']}", "seed": b["seed"],
                "义位": f"{s['verb']}-S{s['sense_index']} {s['sense_label']}",
                "Levin": s["levin_class"] or "",
                "成员判定": s["membership"] or ""})
    if alpha_rows:
        bundle["hcd_reliability_report.xlsx"] = {
            "title": "③ Krippendorff's α 信度报告", "rows": alpha_rows}
    if sample_rows:
        bundle["hcd_iaa_samples.xlsx"] = {
            "title": "③b 抽样批次义位清单", "rows": sample_rows}

    # ④ 聚类输出 / ④b Gower 矩阵 / ④c 谱系树数据（最新运行）
    run = hcd_cluster.latest_hcd_cluster_run()
    run_full = None
    if run:
        run_full = hcd_cluster.get_hcd_cluster_run(int(run["id"]))
        bundle["hcd_cluster_runs.xlsx"] = {"title": "④ 聚类运行与簇", "rows": [
            {"运行": f"#{r['id']}", "版本": r["version"], "算法": r["algorithm"],
             "义位数": r["n_senses"], "簇数": r["n_clusters"],
             "cophenetic": r["cophenetic"], "时间": r["created_at"]}
            for r in hcd_cluster.list_hcd_cluster_runs()]}

    matrix_full = hcd_cluster.load_hcd_matrix(coder_id) if coder_id else None
    dendro_full = None
    if matrix_full and matrix_full["ok"] and hcd_cluster.HAS_SCIPY:
        dendro_full = _build_dendro_cached(matrix_full, hcd_cluster.DEFAULT_K)
    if dendro_full:
        link_rows = [{"合并序": i + 1, "簇1": round(r[0], 4),
                      "簇2": round(r[1], 4), "距离": round(r[2], 4),
                      "成员数": int(r[3])}
                     for i, r in enumerate(dendro_full.get("linkage") or [])]
        bundle["hcd_dendrogram_data.xlsx"] = {
            "title": "④c 谱系树数据（linkage + 标签）", "rows": link_rows + [
                {"合并序": "labels", "簇1": " | ".join(
                    dendro_full.get("labels") or []),
                 "cophenetic": dendro_full.get("cophenetic")}]}
        labels = dendro_full["labels"]
        dist_df = pd.DataFrame(
            [[round(float(v), 4) for v in row] for row in dendro_full["distance_matrix"]],
            index=labels, columns=labels)
        buf_m = io.BytesIO()
        dist_df.to_excel(buf_m, engine="openpyxl")
        bundle["hcd_gower_matrix.xlsx"] = {
            "title": "④b Gower 距离矩阵（对称方阵）", "bytes": buf_m.getvalue()}

    # ⑤ 子簇成员与典型性（最新运行，tier 快照）
    if run_full:
        member_rows = []
        for c in run_full.get("clusters", []):
            for m in c["members"]:
                member_rows.append({
                    "运行": f"#{run['id']}", "簇": c["cluster_no"],
                    "簇名": c["name"], "已锁定": "是" if c["locked"] else "否",
                    "义位": f"{m['verb']}-S{m['sense_index']} {m['sense_label']}",
                    "tier": _HCD_TIER_LABELS.get(m["tier"] or "", m["tier"] or "—"),
                    "到 medoid 距离": m["gower_to_medoid"]})
        if member_rows:
            bundle["hcd_cluster_members.xlsx"] = {
                "title": "⑤ 子簇成员与典型性", "rows": member_rows}

    # ⑥ 图式与释义模板样例（锁定簇；现行=人工修订或引擎草稿）
    if run_full and matrix_full and matrix_full["ok"]:
        vector_by_sense = {m["sense_id"]: m["features"]
                           for m in matrix_full["members"]}
        feature_meta = _feature_meta_cached()
        template_rows = []
        for c in run_full.get("clusters", []):
            if not c["locked"]:
                continue
            members = [m for m in c["members"]
                       if int(m["sense_id"]) in vector_by_sense]
            if not members:
                continue
            schema = hcd_template.build_cluster_schema(
                {"cluster_id": c["cluster_id"], "cluster_no": c["cluster_no"],
                 "cluster_name": c["name"], "size": c["size"],
                 "members": [{"sense_id": int(m["sense_id"]), "lemma": m["verb"],
                              "sense_no": m["sense_index"],
                              "sense_label": m["sense_label"]}
                             for m in members]},
                [vector_by_sense[int(m["sense_id"])] for m in members],
                feature_meta)
            # 批量取最新修订（P2-4：逐条 latest 的 N+1 收口）
            member_ids = [int(m["sense_id"]) for m in members]
            rev_map = hcd_template.latest_hcd_revisions(member_ids)
            sense_rows = {int(r["id"]): r for r in
                          hcd_db.get_senses_by_ids(member_ids)}
            for m in members:
                sid = int(m["sense_id"])
                vector = vector_by_sense[sid]
                rev = rev_map.get(sid)
                sense_row = sense_rows.get(sid)
                tpl = hcd_template.build_sense_template(
                    {"sense_id": sid, "lemma": m["verb"],
                     "sense_no": m["sense_index"], "sense_label": m["sense_label"],
                     "definition": (sense_row or {}).get("definition"),
                     "language": "en", "source_dict": "OALD10"},
                    vector, schema, feature_meta)
                template_rows.append({
                    "簇": c["cluster_no"], "簇名": c["name"],
                    "义位": f"{m['verb']}-S{m['sense_index']}",
                    "图式核心": json.dumps(
                        schema.get("schema_core") or {}, ensure_ascii=False),
                    "模板文字（现行）": (rev or {}).get("revision_text")
                    or tpl["template_text"],
                    "来源": f"人工修订 v{rev['version']}" if rev
                    else "引擎参考草稿",
                    "OALD10 原文": (sense_row or {}).get("definition") or ""})
        if template_rows:
            bundle["hcd_templates.xlsx"] = {
                "title": "⑥ 图式与释义模板样例", "rows": template_rows}
    return bundle


def _xlsx_bytes(filename: str, rows: List[Dict[str, Any]]) -> bytes:
    """xlsx 序列化（to_excel/openpyxl 先例）。"""
    buf = io.BytesIO()
    pd.DataFrame(rows).to_excel(buf, index=False, engine="openpyxl")
    return buf.getvalue()


def _render_tab_replication(me: Dict[str, Any], roles: set) -> None:
    """步骤 7：复现材料导出（单件逐一下载 + 一键整套 zip 备份）。"""
    if _gate(_REVIEWER_PLUS, "导出复现材料") is None:
        return
    coder_id, matrix, mode = _pick_matrix_with_fallback(me)
    if mode == "none":
        st.info(_t("平台尚无产物——先完成①导入/②标注/③信度/④聚类。"))
        st.caption(_t(
            "💡 想先看完整链路效果？「③ 信度核验」页有「🎬 生成演示数据」一键"
            "预编码演示（可清除）。"))
        return
    st.caption(_t(
        "整套试点产物备份（论文补充材料）：①义位甄别清单 ②完整标注表 "
        "③α 信度报告与抽样清单 ④Gower 矩阵/聚类输出/谱系树数据 "
        "⑤子簇成员与典型性 ⑥图式与释义模板样例。", "Replication package."))
    coded = hcd_db.count_coded_senses(coder_id) if coder_id else 0
    cluster_runs = hcd_cluster.list_hcd_cluster_runs()
    sig = "|".join((
        str(coded),
        str(len(cluster_runs)),
        str(max((int(r["id"]) for r in cluster_runs), default=0)),
        str(len(hcd_db.list_iaa_batches())),
        str(hcd_db.count_iaa_runs()),  # P2-2：α 运行增删也失效 bundle
        _matrix_content_fingerprint(coder_id) if coder_id else "0",
        # batch75 H2/A4：编码指纹只覆盖 (id, features)——导出内容还会被
        # ①甄别判定/元数据翻转（updated_at 必变）与 ④成员级写路径（merge/
        # split/reassign/锁 toggle，改逐行 size 与归属）改变，各加一个
        # 全量状态指纹分量，ttl 窗口内写路径变更当轮失效缓存
        hcd_db.senses_state_fingerprint(),
        hcd_cluster.state_fingerprint(),
    ))
    try:
        bundle = _replication_bundle_rows(int(coder_id), sig)
    except Exception as e:  # noqa: BLE001 —— P1-7：bundle 任一读失败降级不崩页
        st.error(_t("复现材料构建失败（数据库异常）：", "Bundle build failed: ")
                 + str(e))
        return
    if not bundle:
        st.info(_t("平台尚无产物——先完成①导入/②标注/③信度/④聚类。"))
        st.caption(_t(
            "💡 想先看完整链路效果？「③ 信度核验」页有「🎬 生成演示数据」一键"
            "预编码演示（可清除）。"))
        return

    # 一键整套 zip（含 MANIFEST.txt：文件清单/行数/时间戳——「保存备份」本义）
    import zipfile

    zip_buf = io.BytesIO()
    manifest = ["LexiSchema 人机协同建模平台 —— 复现材料打包",
                f"生成时间：{datetime.now().isoformat(timespec='seconds')}",
                f"编码来源标注者 id：{coder_id}", "", "文件清单："]
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname, item in bundle.items():
            data = item.get("bytes") or _xlsx_bytes(fname, item["rows"])
            zf.writestr(fname, data)
            manifest.append(f"- {fname}（{item['title']}，"
                            f"{item.get('rows') and len(item['rows']) or '矩阵'} 行）")
        manifest.append("")
        manifest.append("口径：16 项聚类特征进 Gower 矩阵，A1-A3 构式论元仅核验；"
                        "信度达标线 α≥0.7；抽样清单含 seed 可复现。")
        zf.writestr("MANIFEST.txt", "\n".join(manifest))
    with st.container(border=True):
        st.markdown(f"**📦 {_t('一键打包整套复现材料', 'Download full replication package')}**"
                    f"（{len(bundle)} 件 + MANIFEST.txt）")
        st.download_button(_t("下载整套 zip", "Download zip"),
                           data=zip_buf.getvalue(),
                           file_name="hcd_replication_package.zip",
                           mime="application/zip",
                           key="hcd_btn_export_zip", type="primary")

    for fname, item in bundle.items():
        if "bytes" in item:
            with st.expander(item["title"], expanded=False, on_change="rerun"):
                st.download_button(_t("下载", "Download"), data=item["bytes"],
                                   file_name=fname,
                                   mime="application/vnd.openxmlformats-"
                                        "officedocument.spreadsheetml.sheet",
                                   key=f"hcd_btn_export_{fname}")
        else:
            _xlsx_download(item["title"], fname, item["rows"])


def _xlsx_download(title: str, filename: str, rows: List[Dict[str, Any]]) -> None:
    """复现材料单件下载（to_excel/openpyxl 先例；逐件 expander 收纳）。"""
    with st.expander(title, expanded=False, on_change="rerun"):
        buf = io.BytesIO()
        pd.DataFrame(rows).to_excel(buf, index=False, engine="openpyxl")
        st.download_button(_t("下载", "Download") + f"（{len(rows)} 行）",
                           data=buf.getvalue(), file_name=filename,
                           mime="application/vnd.openxmlformats-officedocument"
                                ".spreadsheetml.sheet",
                           key=f"hcd_btn_export_{filename}")


# ============================================
# ⑧ 范畴化释义（批次127）：大范畴 → 子范畴 → 义位三层工作台
# ============================================


def _render_tab_categorized_definitions(me: Dict[str, Any], roles: set) -> None:
    """⑧ 范畴化释义：三块字段（上位范畴/共享图式/原型）+ 区别特征驱动预览。

    范畴级：上位范畴（英中）+ 共享图式（英中），所有成员共用；
    义位级：只填区别特征（英中短语），平台用「共享图式 + 区别特征」拼英文预览；
    研究者再手动改定稿释义。原型另存 definition_ref。
    """
    from src import hcd_categories as cat
    from src import hcd_feature_phrases as fphr

    cats = cat.list_categories()
    if not cats:
        st.info(_t("尚无范畴体系——请先运行 scripts/load_all_categories.py 导入。"))
        return
    all_members = cat.list_members()
    by_cat = {int(c["id"]): [m for m in all_members
                             if int(m["category_id"]) == int(c["id"])]
              for c in cats}
    subs = {int(c["id"]): cat.list_subcategories(int(c["id"])) for c in cats}

    with st.expander(_t("全库范畴规模一览", "Category sizes"), expanded=False):
        mc = st.columns(len(cats))
        for col, c in zip(mc, cats):
            col.metric(str(c["name"]), len(by_cat[int(c["id"])]))

    cat_names = [str(c["name"]) for c in cats]
    sel_cat = st.selectbox(_t("大范畴", "Major category"), cat_names,
                           key="hcd_cat_pick")
    cur = next(c for c in cats if str(c["name"]) == sel_cat)
    cid = int(cur["id"])
    members = by_cat[cid]
    cat_subs = subs[cid]
    sub_map = {int(s["id"]): s for s in cat_subs}
    included = [m for m in members if m["include_in_definition"]]

    # ============ 三块字段（范畴级）============
    st.markdown(f"<h3 style='{HEADER_H3}'>"
                f"{_t('范畴三块字段（共享 · 研究者定稿）', 'Category fields (shared)')}"
                f"</h3>", unsafe_allow_html=True)

    # 块1 上位范畴 + 块2 共享图式（英中）
    with st.container(border=True):
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**① {_t('上位范畴（分类层级）', 'Superordinate category')}**")
            genus_en = st.text_input("English", value=str(cur.get("genus_en") or ""),
                                     key=f"hcd_cat_genus_en_{cid}")
            genus_zh = st.text_input("中文", value=str(cur.get("genus_label") or ""),
                                     key=f"hcd_cat_genus_zh_{cid}")
        with c2:
            st.markdown(f"**② {_t('本范畴共享图式（书卷框 · 骨架）', 'Shared schema')}**")
            schema_en = st.text_area("English skeleton",
                                     value=str(cur.get("schema_en") or ""),
                                     height=68, key=f"hcd_cat_schema_en_{cid}")
            schema_zh = st.text_area("中文备注",
                                     value=str(cur.get("schema_text") or ""),
                                     height=68, key=f"hcd_cat_schema_zh_{cid}")
        if _CODER_PLUS & roles:
            if st.button(_t("保存范畴三块字段（①②）", "Save category fields"),
                         key="hcd_cat_save_cat"):
                if cat.save_category_bilingual(cid, genus_en.strip(),
                                               genus_zh.strip(),
                                               schema_en.strip(), schema_zh.strip()):
                    ui_kit.flash(_t("上位范畴与共享图式已保存。"))
                    st.rerun()
                else:
                    st.caption(_t("未发生变化或保存失败。"))

    # 块3 原型
    proto_id = cur.get("prototype_sense_id")
    proto = next((m for m in members
                  if int(m["sense_id"]) == int(proto_id)) if proto_id else None, None)
    with st.container(border=True):
        st.markdown(f"**③ {_t('原型', 'Prototype')}**")
        if proto:
            st.caption(f"**{proto['verb']}-S{proto['sense_index']}** "
                       f"{proto.get('sense_label') or ''}")
            st.caption(f"**{_t('释义', 'Definition')}**："
                       f"{proto.get('definition_ref') or proto.get('definition') or ''}")
            st.caption(f"**{_t('区别特征', 'Distinguishing')}**："
                       f"{proto.get('distinguishing') or ''}")
        else:
            st.caption(_t("未指定原型。"))

    # ============ 义位级：区别特征 + 预览 + 定稿 ============
    st.markdown(f"<h3 style='{HEADER_H3}'>"
                f"{_t('梯度成员 · 区别特征与释义预览', 'Gradient members · features & preview')}"
                f"</h3>", unsafe_allow_html=True)
    sub_opts = [_t("全部子范畴", "All subcategories")] + [
        str(s["name"]) for s in cat_subs]
    sel_sub = st.selectbox(_t("子范畴筛选", "Filter subcategory"), sub_opts,
                           key=f"hcd_cat_sub_filter_{cid}")
    pool = included
    if sel_sub != sub_opts[0]:
        pool = [m for m in included
                if str((sub_map.get(int(m["subcategory_id"])) or {}).get("name"))
                == sel_sub]

    left, right = st.columns([4, 5], gap="medium")
    with left:
        labels = [_sense_short(m) for m in pool]
        idx = st.selectbox(_t("选择义位", "Pick a sense"), range(len(labels)),
                           format_func=lambda i: labels[i],
                           key=f"hcd_cat_sense_idx_{cid}")
        sel = pool[idx]
        st.caption(_t("共 {n} 条；只填区别特征，右侧自动拼预览。",
                      "{n} senses; fill distinguishing only.").format(n=len(pool)))
        # 该义位区别特征编辑（英中）
        with st.container(border=True):
            st.markdown(f"**{_t('区别特征（短语）', 'Distinguishing feature (phrase)')}**")
            dist_en = st.text_input("English phrase",
                                    value=str(sel.get("distinguishing_en") or ""),
                                    key=f"hcd_cat_dist_en_{int(sel['id'])}")
            dist_zh = st.text_input("中文备注",
                                    value=str(sel.get("distinguishing") or ""),
                                    key=f"hcd_cat_dist_zh_{int(sel['id'])}")
            def _draft_from_codes():
                # 在 widget 实例化前写 session_state（Streamlit 规则）
                d = fphr.distinguish_from_codes(int(sel["sense_id"]))
                if d:
                    st.session_state[f"hcd_cat_dist_en_{int(sel['id'])}"] = d
                    st.session_state["hcd_cat_draft_msg"] = d

            st.button(_t("从编码生成草稿", "Draft from codes"),
                      key="hcd_cat_draft_codes", on_click=_draft_from_codes,
                      help=_t("从 ①-B 细码生成骨架短语；已有内容不覆盖",
                              "Draft skeleton from ①-B codes; no overwrite"))
            if st.session_state.pop("hcd_cat_draft_msg", None):
                ui_kit.flash(_t("已生成骨架（质感词请手补）。",
                                "Skeleton drafted; add nuance manually."))
            if _CODER_PLUS & roles:
                if st.button(_t("保存区别特征", "Save distinguishing"),
                             key="hcd_cat_save_dist"):
                    ref = str(sel.get("definition_ref") or "") or None
                    if cat.save_member_distinguishing(int(sel["id"]),
                                                      dist_en.strip(),
                                                      dist_zh.strip(), ref):
                        ui_kit.flash(_t("区别特征已保存。"))
                        st.rerun()
                    else:
                        st.error(_t("保存失败。"))

    with right:
        with st.container(border=True):
            st.markdown(f"**{_t('自动预览（属词 + 区别特征）', 'Auto preview (genus + feature)')}**")
            # 实时联动：用输入框当前值 dist_en，不等保存
            preview = cat.compose_preview(
                str(cur.get("schema_en") or ""), dist_en)
            st.info(preview or _t("（先填属词与区别特征）",
                                  "(fill genus and feature first)"))
            st.caption(_t("语料释义：{d}", "Corpus: {d}").format(
                d=str(sel.get("definition") or "")))
            st.caption(_t("改区别特征即实时更新预览；定稿框未手改时自动跟随，"
                          "手改后保留你的版本。",
                          "Preview updates live; final follows unless manually edited."))
            mid = int(sel["id"])
            final = str(sel.get("revision_text") or "")
            # session_state 联动：跟踪预览变化与定稿是否被手改
            prev_key = f"hcd_cat_prevpreview_{mid}"
            manual_key = f"hcd_cat_manual_{mid}"
            def_key = f"hcd_cat_def_{mid}"
            if prev_key not in st.session_state:
                st.session_state[prev_key] = preview
            if manual_key not in st.session_state:
                st.session_state[manual_key] = False
            if def_key not in st.session_state:
                st.session_state[def_key] = final or preview
            if (not st.session_state[manual_key]
                    and st.session_state[prev_key] != preview):
                st.session_state[def_key] = preview
                st.session_state[prev_key] = preview

            def _on_final_change():
                st.session_state[manual_key] = True

            if _CODER_PLUS & roles:
                text = st.text_area(_t("研究者定稿释义", "Final definition"),
                                    height=150, key=def_key,
                                    on_change=_on_final_change)
                if st.button(_t("保存定稿", "Save final"),
                             key="hcd_cat_save", type="primary"):
                    if cat.save_revision(mid, text,
                                         int(me["id"]) if me else None):
                        st.session_state[manual_key] = True
                        st.session_state[prev_key] = cat.compose_preview(
                            str(cur.get("schema_en") or ""), dist_en)
                        ui_kit.flash(_t("定稿释义已保存。"))
                        st.rerun()
                    else:
                        st.error(_t("保存失败（数据库不可用？）。"))
            else:
                st.caption(_t("定稿需 annotator 及以上权限。"))
                if final:
                    st.markdown(f"**{_t('研究者定稿', 'Final')}**：{final}")

    # 排除项
    excluded = [m for m in members if not m["include_in_definition"]]
    if excluded:
        with st.expander(_t("排除项（隐喻拓展）", "Excluded"), expanded=False):
            for m in excluded:
                st.caption(f"**{m['verb']}-S{m['sense_index']}** "
                           f"{m.get('exclude_reason') or ''}")

    # 导出
    st.markdown("---")
    export_rows = []
    for c in cats:
        ccid = int(c["id"])
        csubs = {int(s["id"]): s for s in subs[ccid]}
        for m in by_cat[ccid]:
            sub = csubs.get(int(m["subcategory_id"] or 0))
            export_rows.append({
                _t("大范畴", "Category"): c["name"],
                _t("上位范畴EN", "Genus EN"): c.get("genus_en") or "",
                _t("上位范畴中文", "Genus ZH"): c.get("genus_label") or "",
                _t("共享图式EN", "Schema EN"): c.get("schema_en") or "",
                _t("子范畴", "Subcategory"): (sub or {}).get("name") or "",
                _t("层级", "Tier"): m.get("tier") or "",
                _t("词目", "Verb"): m["verb"],
                _t("义项号", "Sense no."): m["sense_index"],
                _t("区别特征EN", "Distinguishing EN"):
                    m.get("distinguishing_en") or "",
                _t("区别特征中文", "Distinguishing ZH"):
                    m.get("distinguishing") or "",
                _t("自动预览", "Preview"): cat.compose_preview(
                    str(c.get("schema_en") or ""),
                    str(m.get("distinguishing_en") or "")),
                _t("语料释义", "Corpus definition"): m.get("definition") or "",
                _t("研究者定稿", "Final"): m.get("revision_text") or "",
            })
    st.download_button(
        _t("导出范畴化释义（xlsx）", "Export categorized definitions (xlsx)"),
        data=_xlsx_bytes(_t("范畴化释义", "Categorized definitions"), export_rows),
        file_name="hcd_categorized_definitions.xlsx")


def _sense_short(m: Dict[str, Any]) -> str:
    """义位在清单里的短标签。"""
    tier = str(m.get("tier") or "")
    tag = f" · {tier}" if tier else ""
    return f"{m['verb']}-S{m['sense_index']} {m.get('sense_label') or ''}{tag}"
