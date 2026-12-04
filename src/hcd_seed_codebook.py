"""①-B seed 驱动编码属性归纳 —— 分域码本 + 全量重编码（批次 124）。

设计口径（与 docs/dev/HCD_SCHEMA.md 的通用 18/19 码并行，不覆盖）：
  * 通用上位码 P/M/C/A 保持不动，负责全库可比；
  * 本模块存「分域子码本」：先判运动域 D01-D07，再在域内用
    G(步态)/R(路径)/M(情态)/A(参与者)/S(社会) 五维细码区分；
  * 码本版本整包 JSON 存 hcd_seed_codebooks；义位重编码结果存
    hcd_seed_codings（source=ai / human，人工列优先）。

流程：seed 抽样 → AI 列属性草稿 → 人工改/删/并 → 抽象码本 → 冻结生效
      → 全量按码本重编码 → ②/③/④ 下游消费。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from src.mysql_db import get_db_cursor

logger = logging.getLogger(__name__)

CODEBOOK_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS hcd_seed_codebooks (
        id INT AUTO_INCREMENT PRIMARY KEY,
        version VARCHAR(64) NOT NULL COMMENT '码本版本，如 seed-20261204',
        payload JSON NOT NULL COMMENT '{"domains": {...}, "axes": {...}, "notes": ...}',
        n_senses INT NOT NULL DEFAULT 0,
        is_active TINYINT(1) NOT NULL DEFAULT 0,
        created_by INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uk_version (version)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""

CODINGS_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS hcd_seed_codings (
        id INT AUTO_INCREMENT PRIMARY KEY,
        sense_id INT NOT NULL,
        codebook_id INT NOT NULL,
        domain VARCHAR(32) NOT NULL COMMENT 'D01..D07',
        gait_code VARCHAR(64) NULL,
        path_code VARCHAR(64) NULL,
        manner_code VARCHAR(64) NULL,
        actor_code VARCHAR(64) NULL,
        social_code VARCHAR(64) NULL,
        source VARCHAR(8) NOT NULL DEFAULT 'ai' COMMENT 'ai / human',
        note VARCHAR(255) NULL,
        updated_by INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uk_sense_book (sense_id, codebook_id),
        KEY idx_domain (domain)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""

TABLES = (CODEBOOK_TABLE_SQL, CODINGS_TABLE_SQL)


def register_tables() -> None:
    """追加建表 SQL 到 mysql_db 的建表清单（与 hcd_db.register_tables 同机制）。"""
    from src import mysql_db
    for sql in TABLES:
        name = sql.split("CREATE TABLE IF NOT EXISTS ")[1].split(" ")[0]
        exists = any(
            f"CREATE TABLE IF NOT EXISTS {name} " in s
            or f"CREATE TABLE IF NOT EXISTS {name} (" in s
            for s in mysql_db.CREATE_TABLES_SQL)
        if not exists:
            mysql_db.CREATE_TABLES_SQL.append(sql)


def save_codebook(version: str, payload: Dict[str, Any], n_senses: int,
                  created_by: Optional[int] = None,
                  activate: bool = True) -> Optional[int]:
    """整包保存码本版本；activate=True 时把其它版本全部取消生效。"""
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """INSERT INTO hcd_seed_codebooks
                   (version, payload, n_senses, is_active, created_by)
                   VALUES (%s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE
                     payload = VALUES(payload), n_senses = VALUES(n_senses),
                     is_active = VALUES(is_active)""",
                (version, json.dumps(payload, ensure_ascii=False), int(n_senses),
                 1 if activate else 0, created_by))
            cur.execute("SELECT id FROM hcd_seed_codebooks WHERE version = %s",
                        (version,))
            row = cur.fetchone()
            cid = int(row["id"]) if row else None
            if activate and cid:
                cur.execute(
                    "UPDATE hcd_seed_codebooks SET is_active = 0 WHERE id <> %s",
                    (cid,))
            return cid
    except Exception as e:
        logger.error(f"save_codebook failed: {e}")
        return None


def get_active_codebook() -> Optional[Dict[str, Any]]:
    try:
        with get_db_cursor() as cur:
            cur.execute(
                "SELECT id, version, payload, n_senses, created_at "
                "FROM hcd_seed_codebooks WHERE is_active = 1 "
                "ORDER BY id DESC LIMIT 1")
            row = cur.fetchone()
            if not row:
                return None
            p = row.get("payload")
            if isinstance(p, str):
                try:
                    p = json.loads(p)
                except (TypeError, ValueError):
                    p = {}
            return {"id": int(row["id"]), "version": row["version"],
                    "payload": p or {}, "n_senses": int(row["n_senses"]),
                    "created_at": row["created_at"]}
    except Exception as e:
        logger.error(f"get_active_codebook failed: {e}")
        return None


def upsert_codings(codebook_id: int, rows: List[Dict[str, Any]],
                   updated_by: Optional[int] = None) -> int:
    """批量写入/更新重编码结果（ai 建议 + human 定稿，human 非空即优先）。"""
    n = 0
    try:
        with get_db_cursor() as cur:
            for r in rows:
                h_gait = (r.get("human_gait") or "").strip()
                h_path = (r.get("human_path") or "").strip()
                h_manner = (r.get("human_manner") or "").strip()
                h_actor = (r.get("human_actor") or "").strip()
                h_social = (r.get("human_social") or "").strip()
                human = any((h_gait, h_path, h_manner, h_actor, h_social))
                cur.execute(
                    """INSERT INTO hcd_seed_codings
                       (sense_id, codebook_id, domain, gait_code, path_code,
                        manner_code, actor_code, social_code, source, note, updated_by)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON DUPLICATE KEY UPDATE
                         domain = VALUES(domain), gait_code = VALUES(gait_code),
                         path_code = VALUES(path_code), manner_code = VALUES(manner_code),
                         actor_code = VALUES(actor_code), social_code = VALUES(social_code),
                         source = VALUES(source), note = VALUES(note),
                         updated_by = VALUES(updated_by)""",
                    (int(r["sense_id"]), int(codebook_id),
                     (r.get("human_domain") or "")[:32] or r.get("domain", ""),
                     h_gait or r.get("new_gait_AI", ""),
                     h_path or r.get("new_path_AI", ""),
                     h_manner or r.get("new_manner_AI", ""),
                     h_actor or r.get("new_actor_AI", ""),
                     h_social or r.get("new_social_AI", ""),
                     "human" if human else "ai", (r.get("note") or "")[:255],
                     updated_by))
                n += 1
        return n
    except Exception as e:
        logger.error(f"upsert_codings failed: {e}")
        return 0


def list_codings(codebook_id: int, domain: Optional[str] = None,
                 limit: int = 500) -> List[Dict[str, Any]]:
    try:
        with get_db_cursor() as cur:
            sql = ("SELECT c.*, s.verb, s.sense_index, s.sense_label, s.definition "
                   "FROM hcd_seed_codings c JOIN hcd_senses s ON s.id=c.sense_id "
                   "WHERE c.codebook_id = %s")
            args: List[Any] = [int(codebook_id)]
            if domain:
                sql += " AND c.domain = %s"
                args.append(domain)
            sql += " ORDER BY s.verb, CAST(s.sense_index AS UNSIGNED) LIMIT %s"
            args.append(int(limit))
            cur.execute(sql, args)
            return list(cur.fetchall())
    except Exception as e:
        logger.error(f"list_codings failed: {e}")
        return []


def update_coding(codebook_id: int, sense_id: int, domain: str,
                  gait: str, path: str, manner: str, actor: str, social: str,
                  updated_by: Optional[int] = None) -> bool:
    """人工逐条修订（source 置 human）。"""
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """UPDATE hcd_seed_codings SET domain=%s, gait_code=%s,
                     path_code=%s, manner_code=%s, actor_code=%s, social_code=%s,
                     source='human', updated_by=%s
                   WHERE sense_id=%s AND codebook_id=%s""",
                (domain, gait, path, manner, actor, social, updated_by,
                 int(sense_id), int(codebook_id)))
            return int(cur.rowcount) > 0
    except Exception as e:
        logger.error(f"update_coding failed: {e}")
        return False


def stats(codebook_id: int) -> Dict[str, Any]:
    try:
        with get_db_cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) n, SUM(source='human') human_n, "
                "COUNT(DISTINCT domain) domains "
                "FROM hcd_seed_codings WHERE codebook_id=%s", (int(codebook_id),))
            r = cur.fetchone() or {}
            cur.execute(
                "SELECT domain, COUNT(*) n FROM hcd_seed_codings "
                "WHERE codebook_id=%s GROUP BY domain ORDER BY n DESC",
                (int(codebook_id),))
            by_domain = list(cur.fetchall())
            cur.execute(
                "SELECT gait_code, COUNT(*) n FROM hcd_seed_codings "
                "WHERE codebook_id=%s GROUP BY gait_code ORDER BY n DESC",
                (int(codebook_id),))
            by_gait = list(cur.fetchall())
            return {"n": int(r.get("n") or 0),
                    "human_n": int(r.get("human_n") or 0),
                    "domains": int(r.get("domains") or 0),
                    "by_domain": by_domain, "by_gait": by_gait}
    except Exception as e:
        logger.error(f"stats failed: {e}")
        return {"n": 0, "human_n": 0, "domains": 0,
                "by_domain": [], "by_gait": []}
