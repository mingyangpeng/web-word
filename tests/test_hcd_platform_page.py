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
"""

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import hcd_db, hcd_import, hcd_platform_page  # noqa: E402


def _matrix(members_spec):
    """测试矩阵构造：members_spec = [(sense_id, {code: value}), ...]。"""
    return {"members": [{"sense_id": sid, "features": dict(feats)}
                        for sid, feats in members_spec]}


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
            # ② 清单筛选 radio 带数量（batch84 ①）与三态范围 radio
            # （batch84 ②）随脚本执行渲染（AppTest 无 data_editor 元素
            # 类型——交互列以 clear_coding 沙箱锚 + 浏览器 E2E 兜底）
            radio_labels = " | ".join(str(r.value) for r in at.radio)
            assert "全部（2）" in radio_labels  # 清单筛选带数量（选中档）
            assert "仅看本人未标" in radio_labels  # 三态范围默认档
            # 未选中档在 radio.options（AppTest value 只含选中项）
            opts = [str(o) for r in at.radio
                    for o in (getattr(r, "options", None) or [])]
            joined = radio_labels + " | " + " | ".join(opts)
            assert "仅已标注（0）" in joined
            assert "仅未标注（2）" in joined
        finally:
            conn.cursor().execute(f"DROP DATABASE IF EXISTS {self.SMOKE_DB}")
            conn.close()


# ============================================
# batch88：① 义位池分表导出（保留/剔除/未处理/原始数据四页组）
# ============================================

class TestPoolExportSheetSplit:
    """分表口径纯函数锚（_pool_export_sheet_rows）。

    口径：保留 / 剔除按状态直切；未处理 = 保留但任何标注者（含 AI/演示）
    均未落码——与页面「已有人落码」metrics 同口径；剔除义位不进未处理。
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

    def test_three_way_split(self):
        rows = [self._row(1, "walk", "保留"), self._row(2, "run", "保留"),
                self._row(3, "abandon", "剔除")]
        split = hcd_platform_page._pool_export_sheet_rows(rows, {1})
        assert [r["ID"] for r in split["保留"]] == [1, 2]
        assert [r["ID"] for r in split["未处理"]] == [2]  # 保留且无人落码
        assert [r["ID"] for r in split["剔除"]] == [3]

    def test_rejected_never_counts_as_pending(self):
        # 剔除行即使无人落码也不进未处理（已裁定）
        rows = [self._row(3, "abandon", "剔除")]
        split = hcd_platform_page._pool_export_sheet_rows(rows, set())
        assert split["未处理"] == []
        assert len(split["剔除"]) == 1

    def test_all_coded_pending_empty(self):
        rows = [self._row(1, "walk", "保留")]
        split = hcd_platform_page._pool_export_sheet_rows(rows, {1})
        assert split["未处理"] == []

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
                            "双证据备注", "来源"}


class TestPoolExportXlsx:
    """xlsx 序列化锚：页序恒定 + 原始数据页整表镜像（openpyxl 直读——
    pandas 与 openpyxl 版本倾斜的降级路径，data_pages 同款）。"""

    ROWS = [{"id": 1, "verb": "walk", "levin_class": "51.1",
             "sense_index": "1", "sense_label": "步行义", "definition": "d",
             "example": "e", "status": "保留", "reject_reason": None,
             "membership": None, "membership_note": None,
             "dual_evidence_note": None, "source": "import"}]
    RAW = {"统计与甄别说明": [["", "标题行"], ["", "统计项", "数值"]]}

    def test_sheet_order_and_headers(self):
        from openpyxl import load_workbook
        data = hcd_platform_page._pool_export_xlsx(self.ROWS, set(), {})
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["保留", "剔除", "未处理"]
        hdr = next(wb["保留"].iter_rows(values_only=True))
        assert hdr[0] == "ID" and "剔除原因" in hdr

    def test_raw_sheets_mirror_verbatim(self):
        # 原始数据页：整表镜像含标题行，header=False 不加列名行
        from openpyxl import load_workbook
        data = hcd_platform_page._pool_export_xlsx(self.ROWS, set(), self.RAW)
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames[-1] == "统计与甄别说明"
        vals = list(wb["统计与甄别说明"].iter_rows(values_only=True))
        assert vals[0] == (None, "标题行", None)
        assert vals[1][1] == "统计项"

    def test_empty_pool_pages_still_render(self):
        # 空库降级：各分表页恒在场（空表有表头），原始数据页组缺省不出现
        from openpyxl import load_workbook
        data = hcd_platform_page._pool_export_xlsx([], set(), {})
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["保留", "剔除", "未处理"]


class TestExtractRawSheets:
    """extract_raw_sheets：d2 辅助 sheet 镜像（不碰库，合成 xlsx 即测）。"""

    @staticmethod
    def _make_xlsx(sheets):
        from openpyxl import Workbook
        wb = Workbook()
        wb.remove(wb.active)
        for name, rows in sheets.items():
            ws = wb.create_sheet(name)
            for r in rows:
                ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_aux_sheets_extracted_main_list_excluded(self):
        data = self._make_xlsx({
            "保留义位清单": [["序号"], ["1"]],
            "剔除义位清单": [["序号"]],
            "统计与甄别说明": [["", "统计项", "数值"]],
            "整词淘汰清单": [["", "序号", "词目"], ["", "1", "abandon"]],
        })
        raw = hcd_import.extract_raw_sheets(data)
        assert set(raw) == {"统计与甄别说明", "整词淘汰清单"}

    def test_unrelated_file_empty(self):
        data = self._make_xlsx({"随机表": [["a", "b"]]})
        assert hcd_import.extract_raw_sheets(data) == {}

    def test_corrupt_bytes_empty(self):
        assert hcd_import.extract_raw_sheets(b"not an xlsx") == {}

    def test_rows_padded_to_rect(self):
        data = self._make_xlsx({"整词淘汰清单": [["", "a", "b"], ["", "c"]]})
        raw = hcd_import.extract_raw_sheets(data)
        assert all(len(r) == 3 for r in raw["整词淘汰清单"])

    def test_real_d2_file_seven_sheets(self):
        # 真文件锚：d2 甄别结果 7 个辅助 sheet 全镜像、主清单两表不镜像
        path = (hcd_platform_page.Path(__file__).parent.parent
                / "data/d2/第一个部分-导入词表/第二阶段义位甄别结果.xlsx")
        if not path.exists():
            pytest.skip("d2 资料包不在仓库")
        raw = hcd_import.extract_raw_sheets(path.read_bytes())
        assert len(raw) == 7
        assert "统计与甄别说明" in raw and "义位归属标注明细" in raw
        assert all("义位清单" not in n for n in raw)


# ============================================
# batch89：② 标注表分表导出（全部/已标注/未标注三页组）
# ============================================

class TestAnnExportSheetSplit:
    """标注表三分口径锚（_ann_export_sheet_rows）。

    口径：已标注 = 任一 HCD_CODES 码落码（与清单 ✅ 一致，部分编码算已标）；
    未标注 = 从未落码；行构型与最终特征矩阵同列序。
    """

    @staticmethod
    def _row(i, feats=None):
        feats = feats or {}
        return {"id": i, "verb": f"v{i}", "levin_class": "51.1",
                "sense_index": "1", "sense_label": f"义{i}",
                "definition": "d", "example": "e", "status": "保留",
                "features": feats, "coding_note": None}

    def test_three_way_split(self):
        rows = [self._row(1, {"P1": 1}), self._row(2, {"A1": 0}),
                self._row(3)]
        split = hcd_platform_page._ann_export_sheet_rows(rows, "tester")
        assert [r["序号"] for r in split["已标注"]] == [1, 2]
        assert [r["序号"] for r in split["未标注"]] == [3]
        assert len(split["全部"]) == 3

    def test_partial_coding_counts_as_annotated(self):
        # 仅核验列 A1 落码也算已标（清单 ✅ 口径一致：任一特征落码）
        split = hcd_platform_page._ann_export_sheet_rows(
            [self._row(1, {"A3": 1})], "tester")
        assert len(split["已标注"]) == 1 and split["未标注"] == []

    def test_row_columns_match_matrix_export(self):
        from src.hcd_platform_page import _EXPORT_COLUMNS
        split = hcd_platform_page._ann_export_sheet_rows(
            [self._row(1, {"P1": 1})], "tester")
        out = split["全部"][0]
        assert set(out) == set(_EXPORT_COLUMNS) - {"原型/边界成员"}
        assert out["标注者"] == "tester"


class TestAnnExportXlsx:
    """xlsx 序列化锚：页序恒定 + 空库三页仍齐（openpyxl 直读）。"""

    def test_sheet_order(self):
        from openpyxl import load_workbook
        data = hcd_platform_page._ann_export_xlsx([], "tester")
        wb = load_workbook(io.BytesIO(data))
        assert wb.sheetnames == ["全部", "已标注", "未标注"]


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
