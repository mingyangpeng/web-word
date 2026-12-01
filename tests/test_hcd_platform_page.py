"""hcd_platform_page 页面级横切契约测试（src/hcd_platform_page.py）。

只测**纯逻辑件**（渲染函数不走 AppTest）：
  * ``_gate`` —— 全部 tab 交互操作共用的角色闸门包装（require_role_interactive
    的 PermissionError → st.error 转译契约；四条路径：通过/未登录/角色不符/
    空 allowed fail-closed）；
  * ``_matrix_fingerprint`` —— 母图式缓存键的指纹契约（确定性/取值敏感性/
    成员序敏感性——缓存键由调用方 run_id 前缀 + 上游排序兜底，序敏感是
    现行契约，锚定以防无意变更）。

无数据库依赖（闸门纯会话计算 + 指纹纯哈希），裸模块导入即测。

batch88 追加：① 义位池分表导出纯件锚（_pool_export_sheet_rows 三分口径 /
_pool_export_xlsx 页序与原始数据镜像 / extract_raw_sheets 辅助 sheet 镜像）
——同不碰库；真 d2 文件锚缺文件自动 skip。
batch90 追加：导出页组改「完整义位/保留/剔除/未处理」（全库镜像+三状态
分表，d2 镜像退役）；工作台表格改单行点选 → 完整信息卡联动（card 编辑
走库沙箱不点按钮，渲染由全页冒烟覆盖）。
batch91 追加：甄别状态补「未处理」（尚未人工处理确认）——导出页组改
五页「完整义位/保留/剔除/未处理/待落码」（未处理=状态直切，待落码=
原「未处理」页落码队列口径更名）。
batch91 追加：② 清单当前视图导出纯件锚（_checklist_export_rows /
_checklist_export_xlsx）；清单 radio 计数改 format_func 展示层、编辑器
key 绑视图档位（渲染级，冒烟覆盖不落库）。
batch119 追加：七步 tab ⑤/⑥ 对调（⑤ 语义检索、可视化与语料证据模块 /
⑥ 图式与释义模板）的标签顺序与渲染映射锚，AppTest 冒烟加真实 tab 标签断言。
"""

import io
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import hcd_db, hcd_platform_page  # noqa: E402
from src.i18n import t as _t  # noqa: E402


def _matrix(members_spec):
    """测试矩阵构造：members_spec = [(sense_id, {code: value}), ...]。"""
    return {"members": [{"sense_id": sid, "features": dict(feats)}
                        for sid, feats in members_spec]}


class TestTabIndexFromQuery:
    """batch111：URL 页签索引兼容 Streamlit 1.57 的 list 取值（首次点击跳转）。"""

    def test_list_value_keeps_tab(self):
        # Streamlit 1.57 query_params.get 返回 ['4']——必须取 4 而非落 0（=①）
        assert hcd_platform_page._tab_index_from_query(["4"], 7) == 4
        assert hcd_platform_page._tab_index_from_query(["0"], 7) == 0

    def test_scalar_and_invalid(self):
        assert hcd_platform_page._tab_index_from_query("5", 7) == 5
        assert hcd_platform_page._tab_index_from_query(2, 7) == 2
        assert hcd_platform_page._tab_index_from_query(None, 7) == 0
        assert hcd_platform_page._tab_index_from_query("abc", 7) == 0
        assert hcd_platform_page._tab_index_from_query([], 7) == 0

    def test_clamp_out_of_range(self):
        assert hcd_platform_page._tab_index_from_query("99", 7) == 6
        assert hcd_platform_page._tab_index_from_query("-3", 7) == 0


class TestHcdTabOrder:
    """batch119：⑤/⑥ 模块对调（语义检索前移、模板顺延）的纯逻辑锚。"""

    def test_label_order_swapped(self):
        labels = hcd_platform_page._hcd_tab_labels()
        assert len(labels) == 7
        assert "⑤ 语义检索、可视化与语料证据模块" in labels[4]
        assert "⑥ 图式与释义模板" in labels[5]
        assert "图式与释义模板" not in labels[4]
        assert "辅助模块" not in labels[4]

    def test_render_dispatch_swapped(self):
        # 渲染映射也要对调（仅改标签不算完成）：tabs[4]=辅助、tabs[5]=模板
        src = Path(hcd_platform_page.__file__).read_text(encoding="utf-8")
        block = src[src.index("    with tabs[4]:"):src.index("    with tabs[6]:")]
        tab4, tab5 = block.split("    with tabs[5]:", 1)
        assert "_render_tab_auxiliary()" in tab4
        assert "_render_tab_templates(me, roles)" in tab5


class TestGate:
    """角色闸门包装：require_role_interactive 异常 → st.error → None。"""

    def test_pass_returns_actor_for_audit(self, monkeypatch):
        # 通过：返回传入的会话用户 dict（调用方取 user id 落审计）
        user = {"id": 7, "username": "tester", "role": "admin"}
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: user)
        assert hcd_platform_page._gate({"sys_admin"}, "测试动作") is user

    def test_not_logged_in_rejected(self, monkeypatch):
        # 未登录（actor=None）：交互面语义直接拒绝，不读会话兜底
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: None)
        assert hcd_platform_page._gate({"sys_admin"}, "测试动作") is None

    def test_role_mismatch_rejected(self, monkeypatch):
        # 角色不满足：viewer 无 sys_admin → None（不抛，转 st.error）
        user = {"id": 7, "username": "tester", "role": "viewer"}
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: user)
        assert hcd_platform_page._gate({"sys_admin"}, "测试动作") is None

    def test_empty_allowed_fail_closed(self, monkeypatch):
        # 空 allowed：即使 admin 也拒绝（require_role fail-closed 契约透传）
        user = {"id": 7, "username": "tester", "role": "admin"}
        monkeypatch.setattr(hcd_platform_page, "_current_user", lambda: user)
        assert hcd_platform_page._gate(set(), "测试动作") is None


class TestMatrixFingerprint:
    """母图式缓存键指纹：确定性 + 取值敏感 + 成员序敏感（现行契约）。"""

    def test_deterministic_16hex(self):
        m = _matrix([(1, {"P1": 1, "M2": 0}), (2, {"P1": 2, "M2": 1})])
        fp1 = hcd_platform_page._matrix_fingerprint(m)
        fp2 = hcd_platform_page._matrix_fingerprint(m)
        assert fp1 == fp2 and len(fp1) == 16
        int(fp1, 16)  # 十六进制可解析

    def test_feature_value_change_changes_fp(self):
        m1 = _matrix([(1, {"P1": 1}), (2, {"P1": 1})])
        m2 = _matrix([(1, {"P1": 2}), (2, {"P1": 1})])
        assert hcd_platform_page._matrix_fingerprint(m1) != \
            hcd_platform_page._matrix_fingerprint(m2)

    def test_member_order_changes_fp(self):
        # 序敏感是现行契约（缓存键防的是「内容变了键没变」；成员序由上游
        # load_hcd_matrix 排序保证稳定——若未来改成序不敏感须显式改契约）
        m1 = _matrix([(1, {"P1": 1}), (2, {"P1": 1})])
        m2 = _matrix([(2, {"P1": 1}), (1, {"P1": 1})])
        assert hcd_platform_page._matrix_fingerprint(m1) != \
            hcd_platform_page._matrix_fingerprint(m2)

    def test_features_none_treated_as_empty(self):
        # features=None（DB NULL 行）不炸、与空 dict 同指纹
        m_none = {"members": [{"sense_id": 1, "features": None}]}
        m_empty = {"members": [{"sense_id": 1, "features": {}}]}
        assert hcd_platform_page._matrix_fingerprint(m_none) == \
            hcd_platform_page._matrix_fingerprint(m_empty)


@pytest.mark.parametrize("name", ["_render_placeholder"])
def test_dead_placeholder_removed(name):
    """batch74 清理：七步全建后 scaffold 占位渲染器已删（防复活哨兵）。"""
    assert not hasattr(hcd_platform_page, name)


class TestDummyWriteValue:
    """H3 哑变量写入裁定（batch75）：未判读的 0 不进 α/矩阵。"""

    def test_checked_writes_one(self):
        assert hcd_platform_page._dummy_write_value(True, False) == 1
        assert hcd_platform_page._dummy_write_value(True, True) == 1

    def test_uncoded_group_unchecked_skips(self):
        # 全组从未自编码：未勾=未判读 → None（不写入）
        assert hcd_platform_page._dummy_write_value(False, False) is None

    def test_coded_group_unchecked_writes_zero(self):
        # 组内曾自编码：未勾=显式裁定/纠偏 0（可撤销此前勾选）
        assert hcd_platform_page._dummy_write_value(False, True) == 0


class TestTab2RenderSmoke:
    """batch84 ② 渲染冒烟（AppTest + 沙箱库进程内同源——池/用户/清单全链
    只读渲染，不点任何写按钮；不依赖业务库与 3306/3307 环境差异）。"""

    # 沙箱名受 3307 授权清单约束（逐库名授权）——复用 hcd 沙箱既有授权名
    SMOKE_DB = "web_word_hcd_test"

    def test_interactive_checklist_renders(self, monkeypatch):
        import pymysql

        from src import mysql_db as db
        from src.users_db import (_DEFAULT_ADMIN_PASSWORD,  # noqa: E402
                                  _DEFAULT_ADMIN_USERNAME,
                                  ensure_user_tables, verify_login_full)
        try:
            conn = pymysql.connect(
                host=db.MYSQL_HOST, port=db.MYSQL_PORT,
                user=db.MYSQL_USER, password=db.MYSQL_PASSWORD,
                charset=db.MYSQL_CHARSET,
                cursorclass=pymysql.cursors.DictCursor, connect_timeout=3,
                autocommit=True)
            cur = conn.cursor()
            cur.execute(f"DROP DATABASE IF EXISTS {self.SMOKE_DB}")
            cur.execute(f"CREATE DATABASE {self.SMOKE_DB} CHARACTER SET "
                        f"utf8mb4 COLLATE utf8mb4_unicode_ci")
        except pymysql.err.OperationalError as e:
            pytest.skip(f"MySQL 不可用，跳过 AppTest 渲染冒烟: {e}")
        try:
            monkeypatch.setattr(db, "MYSQL_DATABASE", self.SMOKE_DB)
            monkeypatch.setattr(hcd_db, "_TABLES_ENSURED", False)
            hcd_db.ensure_hcd_tables()
            ensure_user_tables()
            hcd_db.upsert_senses([
                {"verb": "amble", "sense_index": "1", "sense_label": "缓行义",
                 "levin_class": "51.3.2 跑跳类", "definition": "def",
                 "example": "ex", "status": "保留", "reject_reason": None},
                {"verb": "walk", "sense_index": "1", "sense_label": "步行义",
                 "levin_class": "51.3.2 跑跳类", "definition": "def",
                 "example": "ex", "status": "保留", "reject_reason": None}])
            admin = verify_login_full(_DEFAULT_ADMIN_USERNAME,
                                      _DEFAULT_ADMIN_PASSWORD)
            if admin is None:
                pytest.skip("内置管理员不可用（口令已改）")
            from tests.helpers import _new_at
            at = _new_at()
            at.session_state["user"] = admin
            at.session_state["page"] = "hcd"
            at.run()
            assert not at.exception, at.exception
            # batch119：真实渲染出的七 tab 顺序锚（⑤ 辅助证据 / ⑥ 模板）
            tab_labels = [str(t.label) for t in at.tabs]
            assert len(tab_labels) == 7
            assert "⑤ 语义检索、可视化与语料证据模块" in tab_labels[4]
            assert "⑥ 图式与释义模板" in tab_labels[5]
            # ② 清单筛选 radio（batch84 ①；batch91 改固定选项 + format_func
            # 计数——value 不再嵌计数，选中视图不随编码保存/清除被重置）与
            # 三态范围 radio（batch84 ②）随脚本执行渲染（AppTest 无
            # data_editor 元素类型——交互列以 clear_coding 沙箱锚 + 浏览器
            # E2E 兜底；format_func 计数展示不进 AppTest value）
            radio_labels = " | ".join(str(r.value) for r in at.radio)
            assert "仅看本人未标" in radio_labels  # 三态范围默认档
            chk = [r for r in at.radio
                   if any(str(o).startswith("仅未标注") for o in
                          (getattr(r, "options", None) or []))]
            assert len(chk) == 1, "清单筛选 radio 恰一个（选项含 仅未标注…）"
            # AppTest options = format_func 展示层（计数注入），value = 选项
            # 本体（batch91 契约：状态不含计数 → 选中视图不随计数变化被重置）
            assert [str(o) for o in chk[0].options] == [
                "全部（2）", "仅已标注（0）", "仅未标注（2）"]
            assert str(chk[0].value) == "全部"
        finally:
            conn.cursor().execute(f"DROP DATABASE IF EXISTS {self.SMOKE_DB}")
            conn.close()


# ============================================
# batch91：① 义位池分表导出（完整义位/保留/剔除/未处理/待落码 五页组）
# ============================================

class TestPoolExportSheetSplit:
    """分表口径纯函数锚（_pool_export_sheet_rows）。

    口径：保留 / 剔除 / 未处理按状态直切（未处理 = 尚未人工处理确认）；
    待落码 = 保留但任何标注者（含 AI/演示）均未落码——与页面
    「已有人落码」metrics 同口径；剔除/未处理义位不进待落码。
    """

    @staticmethod
    def _row(sid, verb, status):
        return {"id": sid, "verb": verb, "levin_class": "51.1",
                "sense_index": "1", "sense_label": f"{verb}义",
                "definition": f"{verb} def", "example": f"{verb} ex.",
                "status": status, "reject_reason":
                    "非位移义" if status == "剔除" else None,
                "membership": None, "membership_note": None,
                "dual_evidence_note": None, "source": "import"}

    def test_five_way_split(self):
        rows = [self._row(1, "walk", "保留"), self._row(2, "run", "保留"),
                self._row(3, "abandon", "剔除"), self._row(4, "jump", "未处理")]
        split = hcd_platform_page._pool_export_sheet_rows(rows, {1})
        # 完整义位 = 全库镜像（含剔除/未处理行）；保留/剔除/未处理按状态直切
        assert [r["ID"] for r in split["完整义位"]] == [1, 2, 3, 4]
        assert [r["ID"] for r in split["保留"]] == [1, 2]
        assert [r["ID"] for r in split["剔除"]] == [3]
        assert [r["ID"] for r in split["未处理"]] == [4]  # 尚未人工确认
        assert [r["ID"] for r in split["待落码"]] == [2]  # 保留且无人落码

    def test_rejected_never_counts_as_pending(self):
        # 剔除行即使无人落码也不进待落码（已裁定），但仍在完整义位页
        rows = [self._row(3, "abandon", "剔除")]
        split = hcd_platform_page._pool_export_sheet_rows(rows, set())
        assert split["待落码"] == []
        assert split["未处理"] == []
        assert len(split["剔除"]) == 1
        assert len(split["完整义位"]) == 1

    def test_all_coded_pending_empty(self):
        rows = [self._row(1, "walk", "保留")]
        split = hcd_platform_page._pool_export_sheet_rows(rows, {1})
        assert split["待落码"] == []

    def test_unprocessed_excluded_from_tocode(self):
        # 未处理行即使无人落码也不进待落码（未确认 → 不在标注工作队列），
        # 但出现在完整义位与未处理页
        rows = [self._row(4, "jump", "未处理")]
        split = hcd_platform_page._pool_export_sheet_rows(rows, set())
        assert [r["ID"] for r in split["待落码"]] == []
        assert [r["ID"] for r in split["未处理"]] == [4]
        assert [r["ID"] for r in split["完整义位"]] == [4]

    def test_row_shape_full_fields(self):
        # 导出行全字段镜像（不截断释义/例句——甄别工作台显示列才截断）
        r = self._row(1, "walk", "保留")
        r["definition"] = "x" * 200
        out = hcd_platform_page._pool_export_row(r)
        assert len(out["OALD10 释义"]) == 200
        assert out["剔除原因"] == ""  # 保留行原因恒空
        assert set(out) == {"ID", "词目", "Levin 类别", "义项号", "义位标签",
                            "OALD10 释义", "OALD10 典型例句", "状态",
                            "剔除原因", "原型/边界成员", "原型/边界说明",
                            "双证据备注", "来源", "导入批次",
                            "创建时间", "更新时间"}

    def test_ledger_columns_rendered(self):
        # 台账三列（batch88 list_senses 增列）：批次号带 #、时间为空容错
        r = self._row(1, "walk", "保留")
        r["import_batch_id"] = 7
        r["created_at"] = "2026-11-21 08:00:00"
        out = hcd_platform_page._pool_export_row(r)
        assert out["导入批次"] == "#7"
        assert out["创建时间"] == "2026-11-21 08:00:00"
        assert out["更新时间"] == ""  # None → 空串
        assert hcd_platform_page._pool_export_row(self._row(2, "run",
                                                           "保留"))["导入批次"] == ""


class TestPoolExportXlsx:
    """xlsx 序列化锚：页序恒定 + 空库五页仍齐（openpyxl 直读——
    pandas 与 openpyxl 版本倾斜的降级路径，data_pages 同款）。"""

    ROWS = [{"id": 1, "verb": "walk", "levin_class": "51.1",
             "sense_index": "1", "sense_label": "步行义", "definition": "d",
             "example": "e", "status": "保留", "reject_reason": None,
             "membership": None, "membership_note": None,
             "dual_evidence_note": None, "source": "import"}]

    def test_sheet_order_and_headers(self):
        from openpyxl import load_workbook
        data = hcd_platform_page._pool_export_xlsx(self.ROWS, set())
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["完整义位", "保留", "剔除", "未处理", "待落码"]
        hdr = next(wb["保留"].iter_rows(values_only=True))
        assert hdr[0] == "ID" and "剔除原因" in hdr

    def test_empty_pool_pages_still_render(self):
        # 空库降级：五页恒在场（空表有表头）
        from openpyxl import load_workbook
        data = hcd_platform_page._pool_export_xlsx([], set())
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["完整义位", "保留", "剔除", "未处理", "待落码"]


# ============================================
# batch91：② 清单当前视图导出（纯函数锚）
# ============================================

class TestChecklistExport:
    """清单导出行构型锚（_checklist_export_rows / _checklist_export_xlsx）。

    入参 = 清单当前视图行（全部/仅已标注/仅未标注 过滤后）；标注状态按
    所选标注人落码派生（与勾选框同口径）。
    """

    ROWS = [{"id": 5, "义位": "walk-S1 步行义", "Levin": "51.1",
             "已标注": True, "AI 初始标注": "有（待审核）"},
            {"id": 6, "义位": "run-S2 奔跑义", "Levin": "",
             "已标注": False, "AI 初始标注": "—"}]

    def test_row_shape(self):
        out = hcd_platform_page._checklist_export_rows(self.ROWS)
        assert [r["ID"] for r in out] == [5, 6]
        assert out[0]["标注状态"] == "已标注"
        assert out[1]["标注状态"] == "未标注"
        assert out[1]["AI 初始标注"] == "—"
        assert set(out[0]) == {"ID", "义位", "Levin", "标注状态",
                               "AI 初始标注"}

    def test_xlsx_single_sheet_named_by_view(self):
        from openpyxl import load_workbook
        data = hcd_platform_page._checklist_export_xlsx(self.ROWS, "仅未标注")
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["仅未标注"]
        rows = list(wb["仅未标注"].iter_rows(values_only=True))
        assert rows[0][0] == "ID" and "标注状态" in rows[0]
        assert rows[1][0] == 5 and rows[1][3] == "已标注"

    def test_xlsx_empty_view_still_renders(self):
        from openpyxl import load_workbook
        data = hcd_platform_page._checklist_export_xlsx([], "仅已标注")
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["仅已标注"]


class TestCustomFlatEntries:
    """自定义项扁平构序锚（batch91：渲染行与删除回调共用的单一事实源）。"""

    EXT = {"subs": {"M1": [{"code": "M1e", "label": "主体=机器人"},
                           {"code": "M1f", "label": "主体=车"}]},
           "options": {"P4": [{"value": 3, "desc": "斜向"}]}}

    def test_order_subs_first_then_options(self):
        entries = hcd_platform_page._custom_flat_entries(self.EXT)
        assert [(k, key) for k, key, _e in entries] == [
            ("subs", "M1"), ("subs", "M1"), ("options", "P4")]
        assert entries[0][2]["code"] == "M1e"

    def test_empty_ext(self):
        assert hcd_platform_page._custom_flat_entries({}) == []


class TestCustomSubCodeNext:
    """自定义子项码分配锚（_custom_sub_code_next 纯函数）。"""

    def test_first_free_letter_after_builtin(self):
        # 内置 M1 占 M1a-d → 首个自定义码 M1e
        assert hcd_platform_page._custom_sub_code_next("M1", {}) == "M1e"

    def test_skips_existing_custom(self):
        assert hcd_platform_page._custom_sub_code_next(
            "M1", {"M1": [{"code": "M1e"}]}) == "M1f"

    def test_exhausted_returns_none(self):
        subs = {"M1": [{"code": f"M1{c}"} for c in "efghijklmnopqrstuvwxyz"]}
        assert hcd_platform_page._custom_sub_code_next("M1", subs) is None

    def test_custom_code_within_db_column_width(self):
        # feature_code 已迁移 VARCHAR(16)；组前缀+1 字母 ≤ 3 字符
        code = hcd_platform_page._custom_sub_code_next("M1", {})
        assert len(code) <= 16


class TestWorkflowWorkbook:
    """④ 七步导出的多 sheet xlsx 纯件。"""

    def test_multisheet_bytes(self):
        from openpyxl import load_workbook

        data = hcd_platform_page._workbook_bytes({
            "00_方法与参数": [{"项目": "簇规模 n", "值": 2}],
            "01_成员": [{"词目": "trundle", "层级": "原型"}],
        })
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["00_方法与参数", "01_成员"]
        assert wb["01_成员"]["A2"].value == "trundle"
        assert wb["01_成员"]["B2"].value == "原型"


class TestSenseQuery:
    """② 词目查询纯件（batch96：大小写不敏感，词目/义位标签任一命中）。"""

    def test_blank_matches_all(self):
        sense = {"verb": "wander", "sense_label": "漫游义"}
        assert hcd_platform_page._sense_matches_query(sense, "")
        assert hcd_platform_page._sense_matches_query(sense, "   ")

    def test_verb_case_insensitive_and_label_match(self):
        sense = {"verb": "wander", "sense_label": "漫游义"}
        assert hcd_platform_page._sense_matches_query(sense, "WAN")
        assert hcd_platform_page._sense_matches_query(sense, "漫游")
        assert not hcd_platform_page._sense_matches_query(sense, "dash")


class TestReliabilityReportHelpers:
    """③ 信度报告：逐特征 α 恒定齐全 + 冲突表导出行（batch94 修复）。"""

    def test_alpha_rows_keep_all_codes_and_negative_values(self):
        rows = hcd_platform_page._alpha_display_rows({
            "A1": 0.664, "C1": -0.2158752515090543,
            "P4": -0.12329827811682637, "M1e": 0.4,
        })
        code_key = _t("特征", "Feature")
        alpha_key = _t("α", "α")
        verdict_key = _t("判定", "Verdict")
        codes = [r[code_key] for r in rows]
        assert codes[:len(hcd_db.HCD_CODES)] == hcd_db.HCD_CODES
        assert codes[-1] == "M1e"  # 自定义码 Append
        by_code = {r[code_key]: r for r in rows}
        # 历史运行缺 M4：明文 —，不让整列消失
        assert by_code["M4"][alpha_key] is None
        assert by_code["M4"][verdict_key] == _t("不可算", "n/a")
        # 负值 α 保留并显式判未达标（图表固定下界曾把负分裁掉）
        assert by_code["C1"][alpha_key] == -0.216
        assert by_code["C1"][verdict_key] == _t("未达标", "below")

    def test_conflict_export_rows_resolves_coder_names(self):
        conflicts = [{
            "sense_id": 1, "verb": "accompany", "sense_label": "随行陪伴义",
            "code": "A2", "values": {"1": 0, "459": 1},
        }]
        batch = {"id": 3, "coder_primary_id": 1, "coder_second_id": 459}
        rows = hcd_platform_page._conflict_export_rows(
            conflicts, batch, {1: "admin", 459: "r7_reviewer"})
        assert len(rows) == 1
        row = rows[0]
        assert row["sense_id"] == 1
        assert row[_t("主标注者", "primary")] == "admin"
        assert row[_t("主标注者取值", "primary value")] == 0
        assert row[_t("副标注者", "second")] == "r7_reviewer"
        assert row[_t("副标注者取值", "second value")] == 1
