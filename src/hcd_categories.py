"""范畴化释义 —— 大范畴/子范畴/义位三层体系（批次 127）。

设计口径（见 docs/dev/CATEGORY_REVIEW_PRINCIPLES.md）：
  * 大范畴 = 认知基本层次（跳/跑/走），是词典释义的上位词（genus）；
  * 子范畴 = 大范畴内部的运动图式细分（弹跳/腾空跃起/越障…），
    不另立平行大范畴；
  * 义位归属带层级（原型/梯度/边缘），区别特征来自下层编码属性；
  * 隐喻拓展义位（如 hop-S3）不纳入范畴化释义，单列排除。

与现有资产的关系：数据来自 ①/①-B/②（不重新编码）；释义文字复用
template_engine 的拼装规则，仅前置「上位范畴 + 子范畴」两段；⑥ 原页不动。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from src.mysql_db import get_db_cursor

logger = logging.getLogger(__name__)

CATEGORY_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS hcd_categories (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(64) NOT NULL COMMENT '大范畴名：跳/跑/走',
        genus_label VARCHAR(128) NULL COMMENT '上位范畴释义用语（中文）',
        genus_en VARCHAR(128) NULL COMMENT '上位范畴英文（如 self-motion）',
        schema_text TEXT NULL COMMENT '共享图式中文（研究者定稿）',
        schema_en TEXT NULL COMMENT '共享图式英文骨架（如 move forward by...）',
        prototype_sense_id INT NULL,
        sort_order INT NOT NULL DEFAULT 0,
        note VARCHAR(255) NULL,
        created_by INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uk_cat_name (name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""

SUBCATEGORY_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS hcd_subcategories (
        id INT AUTO_INCREMENT PRIMARY KEY,
        category_id INT NOT NULL,
        name VARCHAR(64) NOT NULL COMMENT '子范畴名：弹跳/腾空跃起/越障',
        schema_text TEXT NULL COMMENT '子范畴运动图式（研究者定）',
        sort_order INT NOT NULL DEFAULT 0,
        note VARCHAR(255) NULL,
        UNIQUE KEY uk_cat_sub (category_id, name),
        KEY idx_cat (category_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""

MEMBER_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS hcd_category_members (
        id INT AUTO_INCREMENT PRIMARY KEY,
        sense_id INT NOT NULL,
        category_id INT NOT NULL,
        subcategory_id INT NULL,
        tier VARCHAR(16) NULL COMMENT '原型/梯度/边缘',
        distinguishing TEXT NULL COMMENT '区别特征（中文）',
        distinguishing_en VARCHAR(256) NULL COMMENT '区别特征英文短语（平台拼预览用）',
        definition_ref TEXT NULL COMMENT '原型义位释义（研究者给定）',
        genus_text VARCHAR(128) NULL COMMENT '研究者定的上位范畴措辞（留空回退范畴默认）',
        include_in_definition TINYINT(1) NOT NULL DEFAULT 1,
        exclude_reason VARCHAR(255) NULL,
        revision_text TEXT NULL COMMENT '研究者定稿释义（空则用引擎草稿）',
        revised_by INT NULL,
        revised_at TIMESTAMP NULL,
        note VARCHAR(255) NULL,
        UNIQUE KEY uk_sense_cat (sense_id, category_id),
        KEY idx_cat_sub (category_id, subcategory_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""

TABLES = (CATEGORY_TABLE_SQL, SUBCATEGORY_TABLE_SQL, MEMBER_TABLE_SQL)


def register_tables() -> None:
    from src import mysql_db
    for sql in TABLES:
        name = sql.split("CREATE TABLE IF NOT EXISTS ")[1].split(" ")[0]
        if not any(f"CREATE TABLE IF NOT EXISTS {name} " in s
                   or f"CREATE TABLE IF NOT EXISTS {name} (" in s
                   for s in mysql_db.CREATE_TABLES_SQL):
            mysql_db.CREATE_TABLES_SQL.append(sql)


def ensure_tables() -> bool:
    """直接建表 + 轻量列迁移（供导入脚本在未重启应用时调用）。"""
    try:
        with get_db_cursor() as cur:
            for sql in TABLES:
                cur.execute(sql)
            cur.execute("""SELECT COLUMN_NAME FROM information_schema.COLUMNS
                           WHERE TABLE_SCHEMA=DATABASE()
                             AND TABLE_NAME='hcd_category_members'
                             AND COLUMN_NAME='genus_text'""")
            if not cur.fetchone():
                cur.execute("""ALTER TABLE hcd_category_members
                               ADD COLUMN genus_text VARCHAR(128) NULL
                               COMMENT '研究者定的上位范畴措辞' AFTER distinguishing""")
                logger.info("hcd_category_members.genus_text 迁移完成")
            for table, col, ddl in (
                ("hcd_categories", "genus_en",
                 "ALTER TABLE hcd_categories ADD COLUMN genus_en VARCHAR(128) NULL "
                 "COMMENT '上位范畴英文' AFTER genus_label"),
                ("hcd_categories", "schema_en",
                 "ALTER TABLE hcd_categories ADD COLUMN schema_en TEXT NULL "
                 "COMMENT '共享图式英文骨架' AFTER schema_text"),
                ("hcd_category_members", "distinguishing_en",
                 "ALTER TABLE hcd_category_members ADD COLUMN distinguishing_en "
                 "VARCHAR(256) NULL COMMENT '区别特征英文短语' AFTER distinguishing"),
                ("hcd_category_members", "definition_ref",
                 "ALTER TABLE hcd_category_members ADD COLUMN definition_ref TEXT NULL "
                 "COMMENT '原型义位释义' AFTER distinguishing_en"),
            ):
                cur.execute("""SELECT COLUMN_NAME FROM information_schema.COLUMNS
                               WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s
                                 AND COLUMN_NAME=%s""", (table, col))
                if not cur.fetchone():
                    cur.execute(ddl)
                    logger.info(f"{table}.{col} 迁移完成")
        return True
    except Exception as e:
        logger.error(f"ensure_tables failed: {e}")
        return False


def save_category(name: str, genus_label: str, schema_text: str,
                  prototype_sense_id: Optional[int], sort_order: int,
                  created_by: Optional[int] = None) -> Optional[int]:
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """INSERT INTO hcd_categories
                   (name, genus_label, schema_text, prototype_sense_id,
                    sort_order, created_by)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     genus_label=VALUES(genus_label),
                     schema_text=VALUES(schema_text),
                     prototype_sense_id=VALUES(prototype_sense_id),
                     sort_order=VALUES(sort_order)""",
                (name, genus_label, schema_text, prototype_sense_id,
                 sort_order, created_by))
            cur.execute("SELECT id FROM hcd_categories WHERE name=%s", (name,))
            row = cur.fetchone()
            return int(row["id"]) if row else None
    except Exception as e:
        logger.error(f"save_category failed: {e}")
        return None


def save_subcategory(category_id: int, name: str, schema_text: str,
                     sort_order: int = 0, note: str = "") -> Optional[int]:
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """INSERT INTO hcd_subcategories
                   (category_id, name, schema_text, sort_order, note)
                   VALUES (%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     schema_text=VALUES(schema_text),
                     sort_order=VALUES(sort_order), note=VALUES(note)""",
                (int(category_id), name, schema_text, int(sort_order), note))
            cur.execute(
                "SELECT id FROM hcd_subcategories WHERE category_id=%s AND name=%s",
                (int(category_id), name))
            row = cur.fetchone()
            return int(row["id"]) if row else None
    except Exception as e:
        logger.error(f"save_subcategory failed: {e}")
        return None


def save_member(sense_id: int, category_id: int,
                subcategory_id: Optional[int], tier: str,
                distinguishing: str, include: bool = True,
                exclude_reason: str = "", note: str = "",
                genus_text: Optional[str] = None) -> bool:
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """INSERT INTO hcd_category_members
                   (sense_id, category_id, subcategory_id, tier,
                    distinguishing, genus_text, include_in_definition,
                    exclude_reason, note)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     subcategory_id=VALUES(subcategory_id), tier=VALUES(tier),
                     distinguishing=VALUES(distinguishing),
                     genus_text=COALESCE(VALUES(genus_text), genus_text),
                     include_in_definition=VALUES(include_in_definition),
                     exclude_reason=VALUES(exclude_reason), note=VALUES(note)""",
                (int(sense_id), int(category_id), subcategory_id, tier,
                 distinguishing, genus_text, 1 if include else 0,
                 exclude_reason, note))
            return True
    except Exception as e:
        logger.error(f"save_member failed: {e}")
        return False


def list_categories() -> List[Dict[str, Any]]:
    try:
        with get_db_cursor() as cur:
            cur.execute("SELECT * FROM hcd_categories ORDER BY sort_order, id")
            return list(cur.fetchall())
    except Exception as e:
        logger.error(f"list_categories failed: {e}")
        return []


def list_subcategories(category_id: Optional[int] = None) -> List[Dict[str, Any]]:
    try:
        with get_db_cursor() as cur:
            if category_id:
                cur.execute(
                    "SELECT * FROM hcd_subcategories WHERE category_id=%s "
                    "ORDER BY sort_order, id", (int(category_id),))
            else:
                cur.execute("SELECT * FROM hcd_subcategories ORDER BY category_id, sort_order, id")
            return list(cur.fetchall())
    except Exception as e:
        logger.error(f"list_subcategories failed: {e}")
        return []


def list_members(category_id: Optional[int] = None,
                 include_only: bool = False) -> List[Dict[str, Any]]:
    try:
        with get_db_cursor() as cur:
            sql = ("SELECT m.*, s.verb, s.sense_index, s.sense_label, "
                   "s.definition, s.levin_class "
                   "FROM hcd_category_members m "
                   "JOIN hcd_senses s ON s.id=m.sense_id WHERE 1=1")
            args: List[Any] = []
            if category_id:
                sql += " AND m.category_id=%s"
                args.append(int(category_id))
            if include_only:
                sql += " AND m.include_in_definition=1"
            sql += (" ORDER BY m.category_id, m.subcategory_id, "
                    "FIELD(m.tier,'原型','梯度','边缘'), s.verb, "
                    "CAST(s.sense_index AS UNSIGNED)")
            cur.execute(sql, args)
            return list(cur.fetchall())
    except Exception as e:
        logger.error(f"list_members failed: {e}")
        return []


def save_genus(member_id: int, genus_text: str,
               revised_by: Optional[int]) -> bool:
    """研究者定上位范畴措辞（空串=回退范畴默认）。"""
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """UPDATE hcd_category_members
                   SET genus_text=%s, revised_by=COALESCE(%s, revised_by),
                       revised_at=NOW()
                   WHERE id=%s""",
                (genus_text or None, revised_by, int(member_id)))
            return int(cur.rowcount) > 0
    except Exception as e:
        logger.error(f"save_genus failed: {e}")
        return False


def save_revision(member_id: int, text: str,
                  revised_by: Optional[int]) -> bool:
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """UPDATE hcd_category_members
                   SET revision_text=%s, revised_by=%s, revised_at=NOW()
                   WHERE id=%s""", (text, revised_by, int(member_id)))
            return int(cur.rowcount) > 0
    except Exception as e:
        logger.error(f"save_revision failed: {e}")
        return False


def save_category_bilingual(category_id: int, genus_en: str, genus_zh: str,
                            schema_en: str, schema_zh: str) -> bool:
    """范畴级双语字段：上位范畴（分类层级）+ 共享图式（书卷骨架）。"""
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """UPDATE hcd_categories
                   SET genus_en=%s, genus_label=%s, schema_en=%s, schema_text=%s
                   WHERE id=%s""",
                (genus_en, genus_zh, schema_en, schema_zh, int(category_id)))
            return int(cur.rowcount) > 0
    except Exception as e:
        logger.error(f"save_category_bilingual failed: {e}")
        return False


def save_member_distinguishing(member_id: int, distinguishing_en: str,
                               distinguishing_zh: str,
                               definition_ref: Optional[str] = None) -> bool:
    """义位级：只填区别特征（英中短语）；原型另存 definition_ref。"""
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """UPDATE hcd_category_members
                   SET distinguishing_en=%s, distinguishing=%s,
                       definition_ref=COALESCE(%s, definition_ref)
                   WHERE id=%s""",
                (distinguishing_en, distinguishing_zh, definition_ref,
                 int(member_id)))
            return int(cur.rowcount) > 0
    except Exception as e:
        logger.error(f"save_member_distinguishing failed: {e}")
        return False


def compose_preview(schema_en: str, distinguishing_en: str) -> str:
    """属词（或共享图式）+ 区别特征 → 英文释义预览（研究者再手动改定稿）。

    两种口径自动判别：
      * 属词模式（schema 为单个动词，如 "run"）：
        run + "smooth steady steps, used of a horse"
        → "to run with smooth steady steps, used of a horse"
      * 长句模式（schema 含空格，如 "move forward by..."）：
        → "to move forward by ..., with smooth steady steps, used of a horse"
    """
    base = (schema_en or "").strip()
    if not base:
        return ""
    dist = (distinguishing_en or "").strip()
    neutral = not dist or dist in ("无额外限定，中性原型", "无额外限定",
                                   "none", "-")
    genus_mode = " " not in base and not base.startswith("to ")
    to_base = base if base.startswith("to ") else "to " + base
    if neutral:
        return to_base
    # 属词与区别特征同源（walk/walking、run/running）——视为无区别特征，
    # 避免 "to walk with walking" 这类冗余（2026-12-16 实测修复）
    if genus_mode:
        # 只省略「属词本身的变形」：walking / runs / walked / running
        core = dist.lower().strip().rstrip(".")
        stem = base.lower()
        variants = {
            stem, stem + "s", stem + "ing", stem + "ed",
            stem.rstrip("e") + "ing", stem.rstrip("e") + "ed",
        }
        # 短闭音节能双写辅音：run→running、hop→hopping
        if len(stem) >= 3 and stem[-1] not in "aeiou" \
                and stem[-2] in "aeiou" and stem[-3] not in "aeiou":
            variants.add(stem + stem[-1] + "ing")
            variants.add(stem + stem[-1] + "ed")
        if core in variants:
            return to_base
    if genus_mode:
        return f"{to_base} {dist}" if dist.lower().startswith("with ") \
               else f"{to_base} with {dist}"
    return f"{to_base}, {dist}" if dist.lower().startswith("with ") \
           else f"{to_base}, with {dist}"


def draft_definition(member: Dict[str, Any], category: Dict[str, Any],
                     sub: Optional[Dict[str, Any]] = None) -> str:
    """范畴化释义草稿：上位范畴 + 子范畴图式 + 区别特征 + 引擎通用部件。

    这里只用已确认的范畴文字与义位编码证据拼装，不做认知概括（图式由研究者定）。
    """
    genus = str(member.get("genus_text")
                or category.get("genus_label") or category.get("name") or "")
    sub_name = str((sub or {}).get("name") or "")
    sub_schema = str((sub or {}).get("schema_text") or "")
    tier = str(member.get("tier") or "")
    dist = str(member.get("distinguishing") or "")
    definition = str(member.get("definition") or "")
    parts = [f"【上位范畴：{genus}】"]
    if sub_name:
        parts.append(f"子范畴：{sub_name}")
    if sub_schema:
        parts.append(sub_schema)
    if dist:
        parts.append(f"区别特征：{dist}")
    if tier:
        parts.append(f"范畴层级：{tier}")
    parts.append(f"语料释义：{definition}")
    return "；".join(parts)
