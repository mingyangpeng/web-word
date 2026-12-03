"""人机协同范畴化词典建模平台（hcd）数据层 —— d2 英语移动动词试点的存储与查询。

表结构设计理由、导入口径与操作手册见 docs/dev/HCD_SCHEMA.md（表级设计的
单一说明文档；本文档只写数据链与纪律要点）。

数据链：data/d2/第二个部分…/语义特征标注编码表.xlsx + 第一个部分…/第二阶段义位甄别结果.xlsx
   → 平台「① 义位导入与甄别」页内 file_uploader 导入（src/hcd_import.py 解析，
     本模块落库；命令行形态 scripts/load_hcd_platform.py，两入口共用同一管道）
   → 「② 语义特征标注」工作台双人编码（hcd_feature_codings 按 coder 维度存）
   → 「③ 信度核验」抽样批次 + Krippendorff's α（复用 src/reliability.compute_alpha）
   → 「④ 聚类与图谱」Gower + 层次聚类/谱系树/MDS（src/hcd_cluster.py 消费本模块
     的编码矩阵，计算链复用 cluster_analysis 纯函数）→ 「⑥ 图式与释义模板」
     （src/hcd_template.py，复用 template_engine 纯函数与修订表）。

与既有 cs_*（category study，d1 跑范畴）的关系：**刻意分表**。d2 编码手册与
d1 的特征语义不同（P5：路径构型 vs 速度；M3 介质：步行/飞行/滑行滚动/涉水 vs
陆地/水/空气/其他），且 cs_sense_features 无 coder 维度、撑不起双人 IAA ——
两套研究工具不共键不共表，与 oald_senses / word_senses 分表的既定纪律同源。

表结构（12 张，register_tables 挂入 mysql_db.CREATE_TABLES_SQL；ensure 幂等自持）：

  hcd_senses           义位池：甄别结果落地（保留/剔除 + 剔除原因 + 原型/边界）
  hcd_feature_codings  编码表：sense × feature × coder 三维（双人各存一行组）
  hcd_coding_versions  版本留痕：每次保存插一行 19 项取值快照（含双证据备注）
  hcd_iaa_batches      抽样批次：分层随机抽样清单 + 主/副标注者
  hcd_iaa_runs         信度运行：一批次多次运行（修订 → 重检留痕）
  hcd_import_batches   导入台账：文件名/指纹/行数/报告
  hcd_cluster_runs     步骤 4 聚类运行：Gower+UPGMA 参数/版本/共表系数
  hcd_clusters         簇：序号/名称/规模 + G3 锁定闸（locked/locked_by）
  hcd_cluster_members  簇成员：tier 三分位 + 到 medoid 距离（保存时快照）
  hcd_subcluster_runs  二阶细分方案（batch120）：依附 (parent_run_id,
                       parent_cluster_id)，is_active 同父簇互斥取一
  hcd_subclusters      子簇：父簇内局部序号（展示 簇{父}.{子}）+ 锁定粒度下沉
  hcd_subcluster_members  子簇成员：tier + 到子簇 medoid 距离（保存时快照）

判定口径（重要）：重导入**不覆盖**已存在义位的 status / reject_reason ——
xlsx 是初判事实源，平台内的人工翻转判定优先于文件（导入只补元数据）。
"""

import hashlib
import json
import logging
import random
from typing import Any, Dict, List, Optional, Tuple

from src.db_utils import _escape_like  # LIKE 通配符转义（单一实现点）
from src.mysql_db import get_db_cursor

logger = logging.getLogger(__name__)

LOW_ALPHA_THRESHOLD = 0.7  # 信度达标线（与 reliability.LOW_ALPHA_THRESHOLD 同口径）

# 剔除原因类型（d2 统计与甄别说明 sheet 的五类口径）
HCD_REJECT_REASONS = [
    "非位移义",
    "隐喻与抽象位移",
    "客体位移(致使移动)",
    "原地自含运动",
    "语料复核剔除",
]

# 甄别状态三值（batch91）：未处理 = 该义位尚未经过人工处理确认——
# 不进标注池（list_senses(status="保留") 天然排除），确认后才落保留/剔除。
HCD_SENSE_STATUSES = ("未处理", "保留", "剔除")

# ============================================
# 编码手册常量（源自 d2 编码手册 sheet，判定标准/示例/易错点逐字收录）
# ============================================
# kind: value = 单选量级特征（radio）；dummy = 哑变量（checkbox，可多选）。
# value_type 供 Krippendorff's α 与后续 Gower 使用：有序量级（2/1/0）= ordinal，
# 二元/哑变量 = nominal（M1/M3 哑变量按二元变量处理，编码手册总则第 6 条）。

HCD_FEATURES: List[Dict[str, Any]] = [
    {
        "code": "P1", "label": "P1 源点凸显", "group": "路径 P",
        "kind": "value", "value_type": "nominal",
        "options": [(1, "1 = 强制凸显源点"), (0, "0 = 源点可选")],
        "standard": "1=动词语义强制凸显源点（离开义为语义核心，源点论元强制或高度常规）；"
                    "0=源点可选（动词本身不编码源点，需介词 from 补充）",
        "examples": "1：leave 离开义、depart、flee 逃离、bolt 逃奔；0：walk、run、wander",
        "pitfall": "源点凸显≠出现 from 短语；看动词词根是否编码[离开]。"
                   "scram=1（词根路径凸显），follow=0",
    },
    {
        "code": "P2", "label": "P2 终点凸显", "group": "路径 P",
        "kind": "value", "value_type": "nominal",
        "options": [(1, "1 = 强制凸显终点"), (0, "0 = 终点可选")],
        "standard": "1=动词语义强制凸显终点（抵达/进入/趋近为语义核心，终点论元强制或"
                    "高度常规）；0=终点可选",
        "examples": "1：arrive、enter、reach 类、come 趋近义；0：walk、amble、stroll",
        "pitfall": "come 到达义=1，come 方式移动义=0——同词不同义位分开判",
    },
    {
        "code": "P3", "label": "P3 事件有界性", "group": "路径 P",
        "kind": "value", "value_type": "nominal",
        "options": [(1, "1 = 有界达成"), (0, "0 = 无界持续")],
        "standard": "1=有界达成（事件有自然终点，达成即完结，可加 in X time）；"
                    "0=无界持续（可持续，可加 for X time）",
        "examples": "1：arrive、enter、plunge 俯冲、drop 坠落；0：walk、wander、prowl 徘徊",
        "pitfall": "方式动词多为 0；抵达/脱离类多为 1。jump 跳跃单次动作=1，dance 移动义=0",
    },
    {
        "code": "P4", "label": "P4 轴向方向", "group": "路径 P",
        "kind": "value", "value_type": "ordinal",
        "options": [(2, "2 = 上行"), (1, "1 = 下行"), (0, "0 = 无垂直轴向")],
        "standard": "2=上行（位移沿垂直轴向上）；1=下行；0=无垂直轴向（水平或方向中立）",
        "examples": "2：ascend、climb 爬升、rise；1：descend、drop、plunge、fall 坠落；"
                    "0：walk、run",
        "pitfall": "fall 跌倒义（原地失稳）与 fall 坠落义（垂直位移）分开判；前者已剔除不在表内",
    },
    {
        "code": "P5", "label": "P5 路径构型", "group": "路径 P",
        "kind": "value", "value_type": "ordinal",
        "options": [(2, "2 = 抵达/脱离"), (1, "1 = 趋近/穿行"), (0, "0 = 无界迂回/漫游")],
        "standard": "2=抵达/脱离（终点导向，路径有明确端点）；1=趋近/穿行（路径经过某处，"
                    "cross 类）；0=无界迂回/漫游（路径无确定端点）",
        "examples": "2：arrive、enter、leave、flee；1：cross、wade、travel 行进义；"
                    "0：wander、roam、meander、prowl",
        "pitfall": "本项是路径凸显 vs 方式凸显的核心分类项，直接决定聚类第一层",
    },
    {
        "code": "M1", "label": "M1 Figure 主体类型", "group": "主体 M1",
        "kind": "dummy", "value_type": "nominal",
        "subs": [
            ("M1a", "M1a 主体 = 人"),
            ("M1b", "M1b 主体 = 动物"),
            ("M1c", "M1c 主体 = 交通工具"),
            ("M1d", "M1d 主体 = 无生实体"),
        ],
        "standard": "按 OALD 释义+例句判断典型主体，可多选：a=人；b=动物；c=交通工具；"
                    "d=无生实体（含自然物）",
        "examples": "waddle=ab（人+企鹅/鸭）；taxi=c（飞机）；tumble=ad；gallop=b（马）为主",
        "pitfall": "典型主体而非可能主体；交通工具含飞机/船/车；乘具旅行义（ride 乘坐）"
                   "主体=人，介质另判",
    },
    {
        "code": "M2", "label": "M2 行进样态", "group": "方式 M2",
        "kind": "value", "value_type": "ordinal",
        "options": [(2, "2 = 急速费力"), (1, "1 = 匀速常态"), (0, "0 = 轻快松弛")],
        "standard": "2=急速费力（高速/用力/艰难）；1=匀速常态（中性速度）；"
                    "0=轻快松弛（悠闲/轻缓/无目的）",
        "examples": "2：rush、hurtle、tear、trudge（费力）；1：walk、travel；"
                    "0：amble、saunter、mosey、flit",
        "pitfall": "费力与急速同档（2）：trudge 沉重跋涉=2（费力）非 0；情态看释义中的"
                   "速度/力度词；词义是否专门凸显快慢另判 M4 运动速度",
    },
    {
        "code": "M3", "label": "M3 运动介质/形态", "group": "介质 M3",
        "kind": "dummy", "value_type": "nominal",
        "subs": [
            ("M3a", "M3a 介质 = 步行"),
            ("M3b", "M3b 介质 = 飞行"),
            ("M3c", "M3c 介质 = 滑行滚动"),
            ("M3d", "M3d 介质 = 涉水"),
        ],
        "standard": "a=步行（含爬/跛/踮等地面步态）；b=飞行（空气介质）；"
                    "c=滑行滚动（含冰/雪/水面滑行与轮子滚动）；d=涉水（水中推进）",
        "examples": "a：walk、tiptoe、crawl；b：fly、flit、glide 翱翔；"
                    "c：slide、ski、roll、taxi 滑行；d：swim、wade、paddle 划桨",
        "pitfall": "paddle 划桨行舟=d（水中），paddle 涉水玩水=d；sled/toboggan=c；"
                   "多介质并存（如 climb 步行+攀爬）可多选 a+c",
    },
    {
        "code": "M4", "label": "M4 运动速度", "group": "速度 M4",
        "kind": "value", "value_type": "ordinal",
        "options": [(2, "2 = 高速"), (1, "1 = 低速"), (0, "0 = 不凸显")],
        "standard": "速度凸显属性：刻画词义本身是否专门凸显快慢特征，不关心费不费力。"
                    "0=不凸显（词义不把快慢当重点，速度只是附带）；"
                    "1=低速（词义明确强调慢）；2=高速（词义明确强调快）",
        "examples": "0：walk、jog；1：creep、crawl（车流缓行）；2：dash、race",
        "pitfall": "只看词义本身是否凸显快慢，不看费力程度：trudge 费力但速度不凸显=0；"
                   "与 M2 行进样态（力度/样态）分开判",
    },
    {
        "code": "C1", "label": "C1 动因", "group": "动因 C",
        "kind": "value", "value_type": "ordinal",
        "options": [(2, "2 = 自主自发"), (1, "1 = 受迫逃离"), (0, "0 = 跟随依附")],
        "standard": "2=自主自发意愿（主体自主动移）；1=受迫逃离（外力/危险驱动）；"
                    "0=跟随依附（无自主路径，路径由跟随目标派生）",
        "examples": "2：walk、travel、journey；1：flee、escape、bolt、scram（快走开=受迫）；"
                    "0：follow、shadow、tail、track、pursue",
        "pitfall": "本项专门分离依附追踪子范畴；escort/accompany 伴随类=2（自主）但注意"
                   "其带客体；sleepwalk=特殊（无意识自主，建议 2 并备注）",
    },
    {
        "code": "A1", "label": "A1 终点 NP 强制", "group": "核验 A",
        "kind": "value", "value_type": "nominal",
        "options": [(1, "1 = 终点 NP 强制"), (0, "0 = 终点可选")],
        "standard": "仅核验列，不进聚类矩阵（规避循环论证——聚类完成后用于核验"
                    "句法行为）：1=终点论元强制（不可省略，*enter 不能裸用）；"
                    "0=终点可选",
        "examples": "1：enter、reach；0：walk（可裸用）",
        "pitfall": "与 P1/P2 交叉核验：词根路径凸显词 A2 应=0",
    },
    {
        "code": "A2", "label": "A2 路径必须 PP 实现", "group": "核验 A",
        "kind": "value", "value_type": "nominal",
        "options": [(1, "1 = 路径必须 PP 实现"), (0, "0 = 词根独立编码路径")],
        "standard": "仅核验列：1=路径义位必须依赖介词短语实现（动词本身不编码"
                    "路径方向）；0=动词词根可独立编码路径",
        "examples": "1：wander（依赖 around/about）；0：leave、enter（词根编码）",
        "pitfall": "与 P1/P2 交叉核验：词根路径凸显词 A2 应=0",
    },
    {
        "code": "A3", "label": "A3 主语 Figure 严格约束", "group": "核验 A",
        "kind": "value", "value_type": "nominal",
        "options": [(1, "1 = Figure 严格约束"), (0, "0 = 主体开放")],
        "standard": "仅核验列：1=主语有严格语义约束（如 waddle 限摇摆步态主体、"
                    "gallop 限马/四足）；0=主体开放",
        "examples": "1：gallop、waddle、tiptoe（限人足）；0：move、go、travel",
        "pitfall": "与 M1 交叉核验：A3=1 的词 M1 应较集中",
    },
]

HCD_CODES: List[str] = []
for _f in HCD_FEATURES:
    if _f["kind"] == "dummy":
        HCD_CODES.extend(code for code, _label in _f["subs"])
    else:
        HCD_CODES.append(_f["code"])

# 进聚类矩阵的 16 列（P5 + M10 + C1）；A1-A3 仅核验（需求文档口径：三列全部仅核验）
HCD_CLUSTERING_CODES = [c for c in HCD_CODES if not c.startswith("A")]
HCD_FEATURE_TYPE: Dict[str, str] = {}
for _f in HCD_FEATURES:
    for _code in ([c for c, _ in _f["subs"]] if _f["kind"] == "dummy" else [_f["code"]]):
        HCD_FEATURE_TYPE[_code] = _f["value_type"]

# 编码手册总则（标注页注意事项展示用）
HCD_CODEBOOK_PRINCIPLES = [
    "一义一编码：严格以义位为单位标注，多义动词不同义项分开（climb 4 义位 4 行）。"
    "不同标注者不得合并义项。",
    "双证据原则：先 OALD 释义+配例，再核 enTenTen21 抽样行；冲突时备注栏写明分歧，"
    "归边界案例。",
    "边界义位单独标记：原型/边界标签仅用于事后对照聚类结果，不进入特征向量。",
    "全程留档：标注条目、分歧备注、剔除记录统一存档，供两名标注者 IAA 一致性检验"
    "（Krippendorff's α）。",
    "聚类矩阵构成：P1-P5（5 列）+ M1a-d + M2 + M3a-d + M4（10 列）+ C1（1 列）= 16 列"
    "进入 Gower 距离；A1-A3 仅核验。",
    "M1/M3 哑变量多选时，Gower 距离按二元变量处理（1=共有该属性）。",
]

def _fill_dummy_zeros(features: Dict[str, Any],
                      all_groups: bool = False) -> Dict[str, Any]:
    """哑变量组已有任一子项落码时，未落码子项按 0（未选中）解读。

    batch94（M4 补标期发现）：存量编码存在只写 1 不写 0 的历史导入
    （同一义位 M1a=1，但 M1b/c/d 无行）。读面若不补全，页面把未选中项
    显示成「— 未标注」，步骤 4 完整率闸也误判为未完成。此处**只在读取时
    展开零值**，不写库、不改动任何已存编码/版本快照。
    """
    out = dict(features)
    for feat in HCD_FEATURES:
        if feat["kind"] != "dummy":
            continue
        subs = [code for code, _label in feat["subs"]]
        # 内置子项与自定义子项（如 M1e）同前缀，一并视为该组已落码；
        # 矩阵/闸门视角全零组也是合法判定（无介质），故无条件补 0
        if all_groups or any(code.startswith(feat["code"]) for code in out):
            for code in subs:
                out.setdefault(code, 0)
    return out


# ============================================
# 自定义特征扩展（batch89：编码手册 19 项不够时标注人可补录）
# ============================================
# 存 hcd_feature_options（单行 JSON）：{"subs": {"M1": [{"code","label",...}]}}
# ——哑变量组加子项（M1e 主体=机器人）与 radio 加档位（P4=3 斜向）统一落
# 这里；取值仍走 0/1/2（hcd_feature_codings.value TINYINT 不动），α/Gower
# 侧经 effective_hcd_feature_type 派生取值域即可参与，无需改列。

_OPTIONS_KEY = "hcd_feature_options_v1"


def _migrate_feature_code_width(cursor) -> None:
    """存量库 feature_code VARCHAR(8)→16（自定义子项码如 M1e/R1 同宽；幂等）。"""
    cursor.execute(
        """SELECT CHARACTER_MAXIMUM_LENGTH AS len FROM information_schema.columns
           WHERE table_schema = DATABASE() AND table_name = 'hcd_feature_codings'
             AND column_name = 'feature_code'""")
    row = cursor.fetchone()
    if row and int(row["len"] or 0) < 16:
        cursor.execute(
            "ALTER TABLE hcd_feature_codings MODIFY feature_code VARCHAR(16) NOT NULL")
        logger.info("hcd_feature_codings.feature_code 迁移 8→16（自定义特征码）")


# ============================================
# 建表 SQL（模块自持，register_tables 挂入 mysql_db.CREATE_TABLES_SQL）
# ============================================

_HCD_OPTIONS_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS hcd_feature_options (
        id TINYINT UNSIGNED PRIMARY KEY DEFAULT 1 CHECK (id = 1),
        payload JSON NOT NULL COMMENT '{"subs": {"M1": [...]}, "options": {"P4": [...]}}',
        updated_by INT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""

HCD_TABLES_SQL = [
    """CREATE TABLE IF NOT EXISTS hcd_senses (
        id INT AUTO_INCREMENT PRIMARY KEY,
        verb VARCHAR(100) NOT NULL COMMENT '词目',
        levin_class VARCHAR(64) NULL COMMENT 'Levin 类别，如 51.1 固有定向运动',
        sense_index VARCHAR(16) NOT NULL DEFAULT '' COMMENT 'OALD10 义项号',
        sense_label VARCHAR(128) NOT NULL COMMENT '义位标签',
        definition TEXT NULL COMMENT 'OALD10 释义',
        example TEXT NULL COMMENT 'OALD10 典型例句',
        status VARCHAR(8) NOT NULL DEFAULT '未处理' COMMENT '未处理（尚未人工甄别确认）/ 保留 / 剔除',
        reject_reason VARCHAR(128) NULL COMMENT '剔除原因类型（五类勾选或手写自定义，仅剔除行）',
        membership VARCHAR(16) NULL COMMENT '原型成员 / 边界成员（编码表列）',
        membership_note VARCHAR(255) NULL COMMENT '原型/边界括号内说明',
        dual_evidence_note VARCHAR(500) NULL COMMENT '双证据备注（OALD 与语料分歧）',
        source VARCHAR(16) NOT NULL DEFAULT 'import' COMMENT 'import / manual',
        import_batch_id INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uq_hcd_senses (verb, sense_index, sense_label),
        INDEX idx_hcd_senses_status (status),
        INDEX idx_hcd_senses_verb (verb)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_feature_codings (
        id INT AUTO_INCREMENT PRIMARY KEY,
        sense_id INT NOT NULL,
        feature_code VARCHAR(8) NOT NULL COMMENT 'P1..P5/M1a..M1d/M2/M3a..M3d/M4/C1/A1..A3',
        value TINYINT NOT NULL DEFAULT 0 COMMENT '编码值 0/1/2',
        in_clustering TINYINT(1) NOT NULL DEFAULT 1
            COMMENT '是否进聚类矩阵（P/M/C=1，A 仅核验=0）',
        coder_id INT NOT NULL COMMENT '标注者 users.id',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uq_hcd_codings (sense_id, feature_code, coder_id),
        INDEX idx_hcd_codings_coder (coder_id),
        CONSTRAINT fk_hcd_codings_sense FOREIGN KEY (sense_id)
            REFERENCES hcd_senses(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_coding_versions (
        id INT AUTO_INCREMENT PRIMARY KEY,
        sense_id INT NOT NULL,
        coder_id INT NOT NULL COMMENT '编码归属人 users.id',
        payload JSON NULL COMMENT '{"features": {P1:0,...}, "note": 双证据备注}',
        editor_id INT NULL COMMENT '本次保存操作人（协同不隔离时可能与 coder 不同）',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_hcd_versions_sense (sense_id, coder_id),
        CONSTRAINT fk_hcd_versions_sense FOREIGN KEY (sense_id)
            REFERENCES hcd_senses(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_iaa_batches (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(128) NOT NULL COMMENT '批次名，如 论文试点抽样50',
        sample_size INT NOT NULL DEFAULT 50,
        seed INT NOT NULL DEFAULT 2026 COMMENT '分层随机抽样种子（可复现）',
        sense_ids JSON NOT NULL COMMENT '抽样义位 id 清单（升序）',
        coder_primary_id INT NOT NULL COMMENT '主标注者 users.id',
        coder_second_id INT NULL
            COMMENT '副标注者（NULL=首个在批次义位上落码的非主标注者自动绑定）',
        status VARCHAR(16) NOT NULL DEFAULT 'open' COMMENT 'open / completed',
        created_by INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_hcd_batches_status (status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_iaa_runs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        batch_id INT NOT NULL,
        overall_alpha DECIMAL(6,4) NULL COMMENT '逐特征 α 的均值（不可算的跳过）',
        per_feature JSON NULL COMMENT '{"P1":0.82,...}',
        conflicts JSON NULL COMMENT '[{sense_id, verb, sense_label, code, values}]',
        n_coders INT NOT NULL DEFAULT 0,
        n_units INT NOT NULL DEFAULT 0,
        passed TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'overall_alpha >= 0.7',
        computed_by INT NULL,
        computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_hcd_runs_batch (batch_id),
        CONSTRAINT fk_hcd_runs_batch FOREIGN KEY (batch_id)
            REFERENCES hcd_iaa_batches(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_import_batches (
        id INT AUTO_INCREMENT PRIMARY KEY,
        filename VARCHAR(255) NOT NULL,
        kind VARCHAR(16) NOT NULL COMMENT 'screening / coding',
        sha256 CHAR(64) NULL,
        rows_total INT NOT NULL DEFAULT 0,
        rows_ok INT NOT NULL DEFAULT 0,
        rows_rejected INT NOT NULL DEFAULT 0,
        detail JSON NULL COMMENT '导入报告（保留/剔除/更新/插入计数等）',
        imported_by INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    # --- 步骤 4 聚类（batch64）：Gower+UPGMA 运行 / 簇（含 G3 锁定）/ 成员 ---
    """CREATE TABLE IF NOT EXISTS hcd_cluster_runs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        language VARCHAR(8) NOT NULL DEFAULT 'en' COMMENT '试点 en',
        algorithm VARCHAR(64) NOT NULL DEFAULT 'Gower+average'
            COMMENT 'Gower 相异度 + average 联接（UPGMA）',
        params JSON NULL COMMENT '{"k": 5, "method": "average"} 等',
        cophenetic FLOAT NULL COMMENT '共表相关系数（树保真度）',
        n_senses INT NOT NULL DEFAULT 0,
        coder_id INT NULL COMMENT '编码矩阵来源标注者 users.id',
        version VARCHAR(64) NOT NULL DEFAULT '预编码'
            COMMENT '预编码 / 交互-时间戳（next_interactive_version 口径）',
        created_by INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_hcd_cluster_runs (language, version)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_clusters (
        id INT AUTO_INCREMENT PRIMARY KEY,
        run_id INT NOT NULL,
        cluster_no INT NOT NULL,
        name VARCHAR(255) NOT NULL COMMENT '簇名（medoid 摘要）',
        size INT NOT NULL DEFAULT 0,
        locked TINYINT(1) NOT NULL DEFAULT 0
            COMMENT 'G3 闸门：复核完成锁定（前置：批次 α 达标）',
        locked_by INT NULL,
        locked_at DATETIME NULL,
        note TEXT NULL COMMENT '类型学解读（人工填写）',
        UNIQUE KEY uq_hcd_clusters (run_id, cluster_no),
        CONSTRAINT fk_hcd_clusters_run FOREIGN KEY (run_id)
            REFERENCES hcd_cluster_runs(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_cluster_members (
        id INT AUTO_INCREMENT PRIMARY KEY,
        cluster_id INT NOT NULL,
        sense_id INT NOT NULL,
        tier VARCHAR(16) NULL COMMENT 'prototype / typical / periphery（保存时快照）',
        gower_to_medoid FLOAT NULL COMMENT '到簇 medoid 的 Gower 距离（保存时快照）',
        UNIQUE KEY uq_hcd_cluster_members (cluster_id, sense_id),
        INDEX idx_hcd_cluster_members_sense (sense_id),
        CONSTRAINT fk_hcd_cluster_members_cluster FOREIGN KEY (cluster_id)
            REFERENCES hcd_clusters(id) ON DELETE CASCADE,
        CONSTRAINT fk_hcd_cluster_members_sense FOREIGN KEY (sense_id)
            REFERENCES hcd_senses(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    # --- 步骤 4 二阶细分（batch120）：大类下挂子簇方案，一阶运行零改动 ---
    # 层级只增不改：细分方案依附 (parent_run_id, parent_cluster_id)，一阶
    # 三表（runs/clusters/members）结构与此处互不引用（子簇表只单向指向
    # 父表），层级深度由外键拓扑硬限两层（subcluster_runs 无自引用）。
    """CREATE TABLE IF NOT EXISTS hcd_subcluster_runs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        parent_run_id INT NOT NULL,
        parent_cluster_id INT NOT NULL,
        algorithm VARCHAR(64) NOT NULL DEFAULT 'Gower+average'
            COMMENT '与一阶同口径：Gower 相异度 + average 联接（UPGMA）',
        params JSON NULL COMMENT '{"k": ..., "method": ..., "level": "sub", "parent_cluster_no": ...}',
        cophenetic FLOAT NULL COMMENT '二阶树共表相关系数（子矩阵重算）',
        n_senses INT NOT NULL DEFAULT 0 COMMENT '父簇成员数（= 细分总义位数）',
        coder_id INT NULL COMMENT '编码矩阵来源标注者（沿用父运行）',
        version VARCHAR(64) NOT NULL DEFAULT '细分'
            COMMENT '细分-时间戳（next_interactive_version prefix=细分）',
        is_active TINYINT(1) NOT NULL DEFAULT 0
            COMMENT '父簇生效细分方案（同 (parent_run_id, parent_cluster_id) 互斥取一）',
        created_by INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_hcd_subcluster_runs (parent_run_id, parent_cluster_id, version),
        CONSTRAINT fk_hcd_subruns_prun FOREIGN KEY (parent_run_id)
            REFERENCES hcd_cluster_runs(id) ON DELETE CASCADE,
        CONSTRAINT fk_hcd_subruns_pcluster FOREIGN KEY (parent_cluster_id)
            REFERENCES hcd_clusters(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_subclusters (
        id INT AUTO_INCREMENT PRIMARY KEY,
        run_id INT NOT NULL COMMENT '所属细分方案 hcd_subcluster_runs.id',
        cluster_no INT NOT NULL COMMENT '父簇内局部序号 1..m（展示为 簇{父}.{此}）',
        name VARCHAR(255) NOT NULL COMMENT '子簇名（层级编号 + medoid 摘要）',
        size INT NOT NULL DEFAULT 0,
        locked TINYINT(1) NOT NULL DEFAULT 0
            COMMENT 'G3 锁定粒度下沉：已细分父簇以子簇为锁定/释义单元',
        locked_by INT NULL,
        locked_at DATETIME NULL,
        note TEXT NULL COMMENT '子类类型学解读（人工填写）',
        UNIQUE KEY uq_hcd_subclusters (run_id, cluster_no),
        CONSTRAINT fk_hcd_subclusters_run FOREIGN KEY (run_id)
            REFERENCES hcd_subcluster_runs(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    """CREATE TABLE IF NOT EXISTS hcd_subcluster_members (
        id INT AUTO_INCREMENT PRIMARY KEY,
        cluster_id INT NOT NULL COMMENT '所属子簇 hcd_subclusters.id',
        sense_id INT NOT NULL,
        tier VARCHAR(16) NULL COMMENT 'prototype / typical / periphery（保存时快照）',
        gower_to_medoid FLOAT NULL COMMENT '到子簇 medoid 的 Gower 距离（保存时快照）',
        UNIQUE KEY uq_hcd_subcluster_members (cluster_id, sense_id),
        INDEX idx_hcd_subcluster_members_sense (sense_id),
        CONSTRAINT fk_hcd_subcluster_members_cluster FOREIGN KEY (cluster_id)
            REFERENCES hcd_subclusters(id) ON DELETE CASCADE,
        CONSTRAINT fk_hcd_subcluster_members_sense FOREIGN KEY (sense_id)
            REFERENCES hcd_senses(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",

    # batch89：编码手册自定义扩展（单行表——全平台一份选项集）
    _HCD_OPTIONS_TABLE_SQL,
]


# 进程级哨兵：同一进程内 DDL 只跑一轮（每次渲染 9 条 CREATE IF NOT EXISTS
# 纯属浪费；module_plugins/user_context_db 的 _TABLES_ENSURED 同机制先例）
_TABLES_ENSURED = False


def ensure_hcd_tables() -> bool:
    """幂等自持建表（页面/导入首次使用前调用；失败返回 False 不抛——降级纪律）。"""
    global _TABLES_ENSURED
    if _TABLES_ENSURED:
        return True
    try:
        with get_db_cursor() as cursor:
            for sql in HCD_TABLES_SQL:
                cursor.execute(sql)
            _migrate_reject_reason_width(cursor)
            _migrate_feature_code_width(cursor)
        _TABLES_ENSURED = True
        return True
    except Exception as e:
        logger.error(f"ensure_hcd_tables failed: {e}")
        return False


def _migrate_reject_reason_width(cursor) -> None:
    """存量库 reject_reason 32→128（手写自定义原因可能超出 32 字；幂等）。"""
    cursor.execute(
        """SELECT CHARACTER_MAXIMUM_LENGTH AS len FROM information_schema.columns
           WHERE table_schema = DATABASE() AND table_name = 'hcd_senses'
             AND column_name = 'reject_reason'""")
    row = cursor.fetchone()
    if row and int(row["len"] or 0) < 128:
        cursor.execute(
            "ALTER TABLE hcd_senses MODIFY reject_reason VARCHAR(128) NULL")
        logger.info("hcd_senses.reject_reason 迁移 32→128（手写自定义原因）")


def register_tables() -> None:
    """把 9 张表注册进 mysql_db 的建表清单（init_database 前调用一次）。

    与 category_study.register_tables 同机制：建表 SQL 单一来源在本模块，
    mysql_db 反向 import 会成环，故由 init_database 显式调用本函数追加。
    """
    from src import mysql_db
    for sql in HCD_TABLES_SQL:
        table_name = sql.split("CREATE TABLE IF NOT EXISTS ")[1].split(" ")[0]
        existing = [s for s in mysql_db.CREATE_TABLES_SQL
                    if f"CREATE TABLE IF NOT EXISTS {table_name} " in s
                    or f"CREATE TABLE IF NOT EXISTS {table_name} (" in s]
        if not existing:
            mysql_db.CREATE_TABLES_SQL.append(sql)


# ============================================
# 义位池：导入落库与查询
# ============================================

def record_import_batch(filename: str, kind: str, sha256: Optional[str],
                        rows_total: int, rows_ok: int, rows_rejected: int,
                        detail: Optional[dict], imported_by: Optional[int]) -> Optional[int]:
    """登记一次导入台账（失败返回 None，不阻断导入主流程）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """INSERT INTO hcd_import_batches
                   (filename, kind, sha256, rows_total, rows_ok, rows_rejected,
                    detail, imported_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (filename[:255], kind, sha256, rows_total, rows_ok, rows_rejected,
                 json.dumps(detail, ensure_ascii=False) if detail else None,
                 imported_by),
            )
            cursor.execute("SELECT LAST_INSERT_ID() AS id")
            return int(cursor.fetchone()["id"])
    except Exception as e:
        logger.error(f"record_import_batch failed: {e}")
        return None


def upsert_senses(senses: List[Dict[str, Any]],
                  import_batch_id: Optional[int] = None) -> Dict[str, int]:
    """按自然键 (verb, sense_index, sense_label) upsert 义位池。

    判定口径：**新插入行**带文件里的 status / reject_reason（无判定来源
    默认「未处理」= 尚未人工确认，不进标注池）；**已存在行只更新
    元数据**（levin_class / definition / example / membership / 备注），不覆盖
    status —— 平台内的人工甄别翻转优先于文件初判（重导入安全）。

    Returns:
        {"inserted": n, "updated": n, "unchanged": n}（rowcount 口径：
        1=插入、2=有变更更新、0=无变更）。
    """
    counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    try:
        # 单事务整批落库：半途失败整体回滚，不留部分导入（与 save_coding
        # 同款 autocommit=False 配对；逐行 autocommit 会在中途异常时留半包）
        with get_db_cursor(autocommit=False) as cursor:
            for s in senses:
                cursor.execute(
                    """INSERT INTO hcd_senses
                       (verb, levin_class, sense_index, sense_label, definition,
                        example, status, reject_reason, membership, membership_note,
                        dual_evidence_note, source, import_batch_id)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'import', %s)
                       ON DUPLICATE KEY UPDATE
                         levin_class = VALUES(levin_class),
                         definition = VALUES(definition),
                         example = VALUES(example),
                         membership = VALUES(membership),
                         membership_note = VALUES(membership_note),
                         dual_evidence_note = VALUES(dual_evidence_note),
                         import_batch_id = VALUES(import_batch_id)""",
                    (s["verb"], s.get("levin_class"), s["sense_index"],
                     s["sense_label"], s.get("definition"), s.get("example"),
                     s.get("status", "未处理"), s.get("reject_reason"),
                     s.get("membership"), s.get("membership_note"),
                     s.get("dual_evidence_note"), import_batch_id),
                )
                rc = int(cursor.rowcount)
                if rc == 1:
                    counts["inserted"] += 1
                elif rc == 2:
                    counts["updated"] += 1
                else:
                    counts["unchanged"] += 1
        return counts
    except Exception as e:
        logger.error(f"upsert_senses failed: {e}")
        return None  # fail-open：调用方按 None 报错，与 record_import_batch 同口径


def count_iaa_runs() -> int:
    """全部信度运行条数（⑦ bundle 缓存失效信号；失败 0）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute("SELECT COUNT(*) AS n FROM hcd_iaa_runs")
            return int(cursor.fetchone()["n"] or 0)
    except Exception as e:
        logger.debug(f"count_iaa_runs failed: {e}")
        return 0


def get_pool_stats() -> Dict[str, int]:
    """义位池统计（页面 metrics 行；数据库不可用全 0 降级）。

    coded 拆三维（batch72 P2-7：演示/AI 编码不该混入真实进度）：
      coded_real = 真实账号（id>0）/ coded_ai = AI 初始标注（-3）/
      coded_demo = 演示（-1/-2）；coded = 三者合计（向后兼容键）。
    """
    stats = {"total": 0, "kept": 0, "rejected": 0, "unprocessed": 0, "coded": 0,
             "coded_real": 0, "coded_ai": 0, "coded_demo": 0}
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT status, COUNT(*) AS n FROM hcd_senses GROUP BY status""")
            for row in cursor.fetchall():
                stats["total"] += int(row["n"])
                if row["status"] == "保留":
                    stats["kept"] = int(row["n"])
                elif row["status"] == "剔除":
                    stats["rejected"] = int(row["n"])
                elif row["status"] == "未处理":
                    stats["unprocessed"] = int(row["n"])
            cursor.execute(
                """SELECT
                     SUM(CASE WHEN coder_id > 0 THEN 1 ELSE 0 END) AS real_n,
                     SUM(CASE WHEN coder_id = -3 THEN 1 ELSE 0 END) AS ai_n,
                     SUM(CASE WHEN coder_id IN (-1, -2) THEN 1 ELSE 0 END) AS demo_n,
                     COUNT(DISTINCT sense_id) AS total_n
                   FROM
                     (SELECT DISTINCT sense_id, coder_id
                      FROM hcd_feature_codings) t""")
            row = cursor.fetchone()
            stats["coded_real"] = int(row["real_n"] or 0)
            stats["coded_ai"] = int(row["ai_n"] or 0)
            stats["coded_demo"] = int(row["demo_n"] or 0)
            stats["coded"] = int(row["total_n"] or 0)
        return stats
    except Exception as e:
        logger.debug(f"get_pool_stats failed: {e}")
        return stats


def senses_state_fingerprint() -> str:
    """义位池状态指纹（⑦ bundle 缓存失效信号；batch75 H2/A4）。

    (总行数, 保留数, updated_at 最大值) 的 sha256 前 16 位——甄别判定翻转/
    元数据修订（update_sense_judgment / update_sense_metadata）都走 UPDATE，
    updated_at ON UPDATE CURRENT_TIMESTAMP 必变；行集增删变 count。库不可用
    返回 "0"（与无变化语义合并，缓存靠 ttl 兜底，fail-open 口径）。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT COUNT(*) AS n, COALESCE(SUM(status = '保留'), 0) AS kept,
                          COALESCE(MAX(updated_at), NOW()) AS last_touch
                   FROM hcd_senses""")
            row = cursor.fetchone()
            payload = f"{int(row['n'])}|{int(row['kept'])}|{row['last_touch']}"
            return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    except Exception as e:
        logger.debug(f"senses_state_fingerprint failed: {e}")
        return "0"


def list_senses(status: Optional[str] = None, levin: Optional[str] = None,
                keyword: Optional[str] = None,
                limit: int = 2000) -> List[Dict[str, Any]]:
    """义位池明细（甄别工作台；按词目+义项号稳定排序）。

    batch88：SELECT 补 import_batch_id / created_at / updated_at 三列——
    ① 页「义位池分表导出」原始数据页需全字段镜像；增量键对既有消费方
    （显式按键取列）无影响。
    """
    sql = ("SELECT id, verb, levin_class, sense_index, sense_label, definition, "
           "example, status, reject_reason, membership, membership_note, "
           "dual_evidence_note, source, import_batch_id, created_at, updated_at "
           "FROM hcd_senses WHERE 1=1")
    params: List[Any] = []
    if status:
        sql += " AND status = %s"
        params.append(status)
    if levin:
        sql += " AND levin_class = %s"
        params.append(levin)
    if keyword:
        # LIKE 通配符转义（db_utils 单一实现 + SQL 侧 ESCAPE '!'，防通配符注入）
        like_kw = f"%{_escape_like(keyword)}%"
        sql += (" AND (verb LIKE %s ESCAPE '!' OR sense_label LIKE %s ESCAPE '!')")
        params.extend([like_kw, like_kw])
    sql += " ORDER BY verb, sense_index, sense_label LIMIT %s"
    params.append(int(limit))
    try:
        with get_db_cursor() as cursor:
            cursor.execute(sql, params)
            return list(cursor.fetchall())
    except Exception as e:
        logger.error(f"list_senses failed: {e}")
        return []


def get_sense(sense_id: int) -> Optional[Dict[str, Any]]:
    """单条义位（标注工作台义位卡）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT id, verb, levin_class, sense_index, sense_label,
                          definition, example, status, reject_reason, membership,
                          membership_note, dual_evidence_note
                   FROM hcd_senses WHERE id = %s""",
                (int(sense_id),),
            )
            return cursor.fetchone()
    except Exception as e:
        logger.error(f"get_sense failed: {e}")
        return None


def list_all_coded_sense_ids() -> List[int]:
    """任意标注者（含 AI/演示）已落过编码的义位 id 清单（fail-open []）。

    batch88：① 页「义位池分表导出」未处理页口径——保留义位中尚无任何人
    落码的行即未处理（与 get_coded_sense_ids 的单人口径区分）。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT sense_id FROM hcd_feature_codings")
            return [int(r["sense_id"]) for r in cursor.fetchall()]
    except Exception as e:
        logger.debug(f"list_all_coded_sense_ids failed: {e}")
        return []


def get_senses_by_ids(ids: List[int]) -> List[Dict[str, Any]]:
    """按 id 批量取义位（批次覆盖统计用；保持入参顺序失败降级返回 []）。"""
    if not ids:
        return []
    try:
        with get_db_cursor() as cursor:
            placeholders = ",".join(["%s"] * len(ids))
            cursor.execute(
                f"""SELECT id, verb, levin_class, sense_index, sense_label,
                           definition, example, status, reject_reason,
                           membership, membership_note, dual_evidence_note
                    FROM hcd_senses WHERE id IN ({placeholders})""",
                [int(i) for i in ids],
            )
            return list(cursor.fetchall())
    except Exception as e:
        logger.error(f"get_senses_by_ids failed: {e}")
        return []


# ============================================
# 演示数据（batch68：预编码链路演示——d1「程序预编码」同款先例）
# ============================================
# 演示编码按 Levin 类别确定性生成（crc32 哈希 → 同类同簇），**非研究数据**：
# 只为让 ③信度/④聚类/⑥模板/⑦导出 在人工编码完成前可全链演示与验收；
# 一键可清除（clear_demo_data），与真实编码互不混淆（coder_id=-1/-2）。

DEMO_CODER_ID = -1      # 演示主标注者
DEMO_CODER_ID2 = -2     # 演示副标注者
DEMO_CODER_NAMES = {DEMO_CODER_ID: "演示标注者", DEMO_CODER_ID2: "演示副标注者"}
AI_CODER_ID = -3        # AI 初始标注（ZCode 按编码手册生成，待人工审核）
AI_CODER_NAMES = {AI_CODER_ID: "AI 初始标注"}


def _demo_feature_values(sense_row: Dict[str, Any]) -> Dict[str, int]:
    """按 Levin 类别确定性生成 19 项演示编码（同类同向量 → 同类聚成一簇）。"""
    import zlib

    base = zlib.crc32(str(sense_row.get("levin_class") or "").encode("utf-8"))
    values: Dict[str, int] = {}
    for feat in HCD_FEATURES:
        if feat["kind"] == "value":
            code = feat["code"]
            opts = [v for v, _d in feat["options"]]
            values[code] = opts[(base >> (ord(code[-1]) % 4)) % len(opts)]
        else:
            picked = (base >> 3) % len(feat["subs"])  # 组内选一主项
            for k, (sub, _label) in enumerate(feat["subs"]):
                values[sub] = 1 if k == picked else 0
    return values


def seed_demo_codings() -> Dict[str, int]:
    """生成全部保留义位的演示编码（主/副两套，副标注者带小幅扰动）。

    Returns:
        {"seeded": n, "skipped": 已有演示编码跳过数}——幂等（已有则跳过，
        不覆盖真实标注者的任何编码）。
    """
    seeded = skipped = 0
    for r in list_senses(status="保留"):
        sid = int(r["id"])
        base = _demo_feature_values(r)
        perturbed = dict(base)
        # 副标注者扰动：P4/P5/M2/M4/C1 各有 1/3 概率偏移一档（演示冲突）
        for code in ("P4", "P5", "M2", "M4", "C1"):
            shift = (zlib_salt(r) + ord(code[1])) % 3
            perturbed[code] = (perturbed[code] + (1 if shift == 0 else
                             (-1 if shift == 1 else 0))) % 3
        if (count_coded_senses(DEMO_CODER_ID, [sid])
                and count_coded_senses(DEMO_CODER_ID2, [sid])):
            skipped += 1
            continue
        save_coding(sid, DEMO_CODER_ID, {"features": base, "note": None})
        save_coding(sid, DEMO_CODER_ID2, {"features": perturbed, "note": None})
        seeded += 1
    return {"seeded": seeded, "skipped": skipped}


def zlib_salt(sense_row: Dict[str, Any]) -> int:
    """演示扰动盐（确定性；独立函数便于测试）。"""
    import zlib
    return zlib.crc32(f"{sense_row['verb']}-{sense_row['sense_index']}-p"
                      .encode("utf-8"))


def clear_demo_data() -> Dict[str, int]:
    """清除全部演示数据（演示编码 / 演示批次及其运行 / 演示聚类运行）。

    只动 coder_id=-1/-2 与演示批次（coder_primary_id=-1）——真实研究数据
    与 AI 初始标注（-3）零触碰。返回各类删除计数。
    """
    counts = {"codings": 0, "batches": 0, "runs": 0}
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "DELETE FROM hcd_feature_codings WHERE coder_id IN (-1, -2)")
            counts["codings"] = int(cursor.rowcount or 0)
            # P2-1：版本快照同条件清除（否则「一键归零」留残留、重复 seed 累积）
            cursor.execute(
                "DELETE FROM hcd_coding_versions WHERE coder_id IN (-1, -2)")
            counts["versions"] = int(cursor.rowcount or 0)
            cursor.execute(
                "DELETE FROM hcd_iaa_batches WHERE coder_primary_id = -1")
            counts["batches"] = int(cursor.rowcount or 0)
            cursor.execute("DELETE FROM hcd_cluster_runs WHERE coder_id = -1")
            counts["runs"] = int(cursor.rowcount or 0)
        return counts
    except Exception as e:
        logger.error(f"clear_demo_data failed: {e}")
        return counts


def list_levin_classes() -> List[str]:
    """Levin 类别去重清单（过滤器选项；失败返回 []）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT DISTINCT levin_class FROM hcd_senses
                   WHERE levin_class IS NOT NULL ORDER BY levin_class""")
            return [r["levin_class"] for r in cursor.fetchall() if r["levin_class"]]
    except Exception as e:
        logger.debug(f"list_levin_classes failed: {e}")
        return []


def update_sense_judgment(sense_id: int, status: str,
                          reject_reason: Optional[str]) -> bool:
    """甄别判定翻转（未处理/保留/剔除 + 剔除原因；非剔除行恒清原因）。

    「未处理」= 撤回人工确认（batch91）：判定错翻或待复核时把义位退回
    未处理态，退出标注池直至再次确认。
    """
    if status not in HCD_SENSE_STATUSES:
        return False
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """UPDATE hcd_senses SET status = %s, reject_reason = %s
                   WHERE id = %s""",
                (status, reject_reason if status == "剔除" else None, int(sense_id)),
            )
        return True
    except Exception as e:
        logger.error(f"update_sense_judgment failed: {e}")
        return False


def update_sense_metadata(verb: str, sense_index: str, sense_label: str,
                          membership: Optional[str],
                          membership_note: Optional[str],
                          dual_evidence_note: Optional[str]) -> bool:
    """按自然键更新编码表携带的元数据（原型/边界成员 + 双证据备注）。

    编码表导入专用：义位不在池中时返回 False（编码表是保留清单的投影，
    缺行说明池未导入或键不一致，由调用方在报告里列出，不静默插入）。

    rowcount 语义（users_db.set_role 同款坑）：MySQL 的 UPDATE 对「无值变更」
    的行 rowcount=0 —— 不能据此判「不在池」，rowcount=0 时补一条按自然键的
    存在性 SELECT 再定论。
    """
    key = (verb, sense_index, sense_label)
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """UPDATE hcd_senses
                   SET membership = %s, membership_note = %s,
                       dual_evidence_note = %s
                   WHERE verb = %s AND sense_index = %s AND sense_label = %s""",
                (membership, membership_note, dual_evidence_note, *key),
            )
            if int(cursor.rowcount) > 0:
                return True
            cursor.execute(
                """SELECT COUNT(*) AS n FROM hcd_senses
                   WHERE verb = %s AND sense_index = %s AND sense_label = %s""",
                key,
            )
            return int(cursor.fetchone()["n"] or 0) > 0
    except Exception as e:
        logger.error(f"update_sense_metadata failed: {e}")
        return False


# ============================================
# 特征编码：保存 / 查询 / 覆盖统计
# ============================================

def _validate_payload(payload: Dict[str, Any]) -> Optional[str]:
    """编码 payload 校验（data 层防线，页面另有交互约束）。

    payload 形如 {"features": {P1: 1, ...}, "note": "..."}；features 必须恰好
    覆盖 19 项，取值须落在该特征的编码手册选项域内（如 P1 只收 0/1，
    P4/P5/M2/M4/C1 收 0/1/2 —— 比笼统 0-2 更严，杜绝语义外取值）。
    batch89：取值域经 _option_domain 并入自定义扩展（自定义档位/子项放行），
    但**合法码集仍以 HCD_CODES 为准**——HCD_CODES 未含自定义码，全量保存
    （须 19 项齐全）不收自定义项；自定义项走 partial 通道（页面实际路径）。
    返回错误说明或 None。
    """
    allowed: Dict[str, tuple] = {}
    for feat in HCD_FEATURES:
        if feat["kind"] == "value":
            opts = tuple(v for v, _d in feat["options"])
            allowed[feat["code"]] = opts
        else:
            for code, _label in feat["subs"]:
                allowed[code] = (0, 1)
    features = payload.get("features")
    if not isinstance(features, dict):
        return "缺少 features 字段"
    for code in HCD_CODES:
        if code not in features:
            return f"缺少特征 {code}"
        v = features[code]
        if not isinstance(v, int) or isinstance(v, bool):
            return f"特征 {code} 取值非法: {v!r}"
        if v not in _option_domain(code):
            return f"特征 {code} 取值超出编码手册选项域: {v!r}"
    for code in features:
        if code not in HCD_CODES:
            return f"未知特征码 {code}"
    note = payload.get("note")
    if note is not None and not isinstance(note, str):
        return "note 须为字符串"
    return None


def save_coding(sense_id: int, coder_id: int, payload: Dict[str, Any],
                editor_id: Optional[int] = None,
                partial: bool = False) -> bool:
    """保存一条义位的编码（覆盖更新）+ 版本快照留痕。

    partial=False（默认）：payload 须覆盖全部 19 项（完整保存）。
    partial=True：features 可为子集（≥1 项）——已编码特征保留原值，仅
    upsert 提供的项；版本快照落**合并后**的全貌（batch71：勾一个即可保存，
    部分编码不覆盖既有值）。

    事务口径（autocommit=False）：upsert 与版本快照同事务，快照失败
    整体回滚 —— 「平台留存每一条修改版本记录」不留缺口。
    """
    if partial:
        features = payload.get("features")
        if not isinstance(features, dict) or not features:
            logger.warning("save_coding partial: 空 features")
            return False
        for code, v in features.items():
            if code not in HCD_CODES and code not in _custom_sub_codes() \
                    and not _is_custom_option_value(code, v):
                logger.warning(f"save_coding partial: 未知特征码 {code}")
                return False
            # batch75 H4：类型闸与全量通道（_validate_payload）同一纪律——
            # bool 借相等性（True==1）过闸会把 JSON true 落进版本快照
            if not isinstance(v, int) or isinstance(v, bool):
                logger.warning(f"save_coding partial: {code}={v!r} 取值类型非法")
                return False
            allowed = _option_domain(code)
            if v not in allowed:
                logger.warning(f"save_coding partial: {code}={v} 超出选项域")
                return False
        note = payload.get("note", None)
        if note is not None and not isinstance(note, str):
            logger.warning("save_coding partial: note 须为字符串")
            return False
        existing = get_coding(sense_id, coder_id)["features"]
        merged = dict(existing)
        merged.update(features)
        if "note" in payload:
            # batch75 H5：payload 带 note 键即显式表态——None（页面清空输入框
            # 时 note or None 落 None）= 清空备注；字符串 = 覆盖。此前 None 一律
            # 视为「保留原值」，备注一经写入无法删除。输入框预填旧值，未改动
            # = 原串重写，行为不变；无 note 键（脚本直调）= 保留旧值
            merged_note = note if note else None
        else:
            merged_note = get_coding_note(sense_id, coder_id)
        version_payload = {"features": merged, "note": merged_note,
                           "partial": True}
        codes_to_write = {code: int(v) for code, v in features.items()}
    else:
        err = _validate_payload(payload)
        if err:
            logger.warning(f"save_coding 校验失败 (sense={sense_id}): {err}")
            return False
        features = payload["features"]
        note = payload.get("note") or None
        version_payload = {"features": features, "note": note}
        codes_to_write = {code: int(features[code]) for code in HCD_CODES}
    try:
        with get_db_cursor(autocommit=False) as cursor:
            for code, value in codes_to_write.items():
                cursor.execute(
                    """INSERT INTO hcd_feature_codings
                       (sense_id, feature_code, value, in_clustering, coder_id)
                       VALUES (%s, %s, %s, %s, %s)
                       ON DUPLICATE KEY UPDATE value = VALUES(value),
                         in_clustering = VALUES(in_clustering)""",
                    (int(sense_id), code, value,
                     0 if code.startswith("A") else 1, int(coder_id)),
                )
            cursor.execute(
                """INSERT INTO hcd_coding_versions
                   (sense_id, coder_id, payload, editor_id)
                   VALUES (%s, %s, %s, %s)""",
                (int(sense_id), int(coder_id),
                 json.dumps(version_payload, ensure_ascii=False), editor_id),
            )
        return True
    except Exception as e:
        logger.error(f"save_coding failed (sense={sense_id}, coder={coder_id}): {e}")
        return False


def clear_coding(sense_id: int, coder_id: int) -> bool:
    """清除某标注人对某义位的当前编码（batch84：清单 ✅→⬜ 手动回退）。

    hcd_coding_versions 版本快照**保留**（历史可回看、可从版本重录）；
    重复清除幂等成功（行数 0 亦 True）；异常 False fail-closed。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "DELETE FROM hcd_feature_codings "
                "WHERE sense_id = %s AND coder_id = %s",
                (int(sense_id), int(coder_id)),
            )
        return True
    except Exception as e:
        logger.error(f"clear_coding failed (sense={sense_id}, coder={coder_id}): {e}")
        return False


def _option_domain(code: str) -> Tuple[int, ...]:
    """特征取值域（编码手册 options；哑变量 0/1）。

    batch89：并入 hcd_feature_options 自定义扩展——哑变量组自定义子项仍
    0/1；radio 自定义档位（整数）并入取值域。读表失败（表未建/库降级）
    只用内置域，fail-open。
    """
    for feat in HCD_FEATURES:
        if feat["kind"] == "value" and feat["code"] == code:
            base = tuple(v for v, _d in feat["options"])
            extra = tuple(int(o["value"]) for o in _load_custom_options()
                          .get("options", {}).get(code, [])
                          if isinstance(o.get("value"), int)
                          and not isinstance(o.get("value"), bool))
            return base + tuple(v for v in extra if v not in base)
        if feat["kind"] == "dummy":
            for sub, _label in feat["subs"]:
                if sub == code:
                    return (0, 1)
    if code in _custom_sub_codes():
        return (0, 1)  # 自定义哑变量子项恒 0/1
    return (0, 1, 2)


def _load_custom_options() -> Dict[str, Any]:
    """读 hcd_feature_options 单行 payload（fail-open 空结构）。

    payload 形如 {"subs": {"M1": [{"code": "M1e", "label": "M1e 主体 = 机器人",
    "standard": "...", "examples": "..."}]}, "options": {"P4": [{"value": 3,
    "desc": "3 = 斜向"}]}}。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute("SELECT payload FROM hcd_feature_options WHERE id = 1")
            row = cursor.fetchone()
            p = (row or {}).get("payload")
            p = json.loads(p) if isinstance(p, str) else (p or {})
            return p if isinstance(p, dict) else {}
    except Exception as e:
        logger.debug(f"load_custom_options failed: {e}")
        return {}


def save_custom_options(payload: Dict[str, Any],
                        updated_by: Optional[int]) -> bool:
    """覆盖写自定义扩展（调用方先校验；单行 upsert，事务自带）。"""
    try:
        with get_db_cursor(autocommit=False) as cursor:
            cursor.execute(
                """INSERT INTO hcd_feature_options (id, payload, updated_by)
                   VALUES (1, %s, %s)
                   ON DUPLICATE KEY UPDATE payload = VALUES(payload),
                     updated_by = VALUES(updated_by)""",
                (json.dumps(payload, ensure_ascii=False), updated_by),
            )
        return True
    except Exception as e:
        logger.error(f"save_custom_options failed: {e}")
        return False


def _custom_sub_codes() -> Dict[str, str]:
    """自定义哑变量子项 {code: label}（跨组合并；fail-open 空表）。"""
    out: Dict[str, str] = {}
    for _group, subs in _load_custom_options().get("subs", {}).items():
        for s in subs:
            code = str(s.get("code") or "").strip()
            if code:
                out[code] = str(s.get("label") or code)
    return out


def _is_custom_option_value(code: str, v: int) -> bool:
    """code 是自定义了档位的 radio 特征且 v 是自定义档位值（partial 闸用）。"""
    for o in _load_custom_options().get("options", {}).get(code, []):
        if isinstance(o.get("value"), int) and not isinstance(o.get("value"), bool) \
                and o["value"] == v:
            return True
    return False


def custom_feature_ext() -> Dict[str, Any]:
    """自定义扩展全量读面（页面渲染与导出共用；fail-open 空结构）。"""
    return _load_custom_options()


def effective_hcd_features() -> List[Dict[str, Any]]:
    """内置编码手册 + 自定义扩展合成视图（标注表单渲染单一事实源）。

    哑变量组：自定义子项追加进 subs（label 缺省取码名）；radio 特征：
    自定义档位追加进 options。**不改动 HCD_FEATURES 本体**（模块常量为
    内置口径的单一事实源，α/Gower 内置 16/19 列契约不变——自定义项是否
    进矩阵由 in_clustering 落库值决定，与内置 A 列同机制）。
    """
    ext = _load_custom_options()
    if not ext:
        return HCD_FEATURES
    merged: List[Dict[str, Any]] = []
    custom_subs = ext.get("subs", {})
    custom_opts = ext.get("options", {})
    for feat in HCD_FEATURES:
        f = dict(feat)
        if f["kind"] == "dummy" and f["code"] in custom_subs:
            f["subs"] = list(f["subs"]) + [
                (str(s["code"]),
                 str(s.get("label") or s["code"]))
                for s in custom_subs[f["code"]]
                if isinstance(s.get("code"), str) and s["code"]]
        elif f["kind"] == "value" and f["code"] in custom_opts:
            f["options"] = list(f["options"]) + [
                (int(o["value"]), str(o.get("desc") or str(o["value"])))
                for o in custom_opts[f["code"]]
                if isinstance(o.get("value"), int)
                and not isinstance(o.get("value"), bool)]
        merged.append(f)
    return merged


def get_coding_note(sense_id: int, coder_id: int) -> Optional[str]:
    """某 (义位, 标注者) 最新版本的备注（部分保存合并用）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT payload FROM hcd_coding_versions
                   WHERE sense_id = %s AND coder_id = %s
                   ORDER BY id DESC LIMIT 1""",
                (int(sense_id), int(coder_id)),
            )
            row = cursor.fetchone()
            if row and row.get("payload"):
                p = row["payload"]
                p = json.loads(p) if isinstance(p, str) else p
                return (p or {}).get("note")
            return None
    except Exception as e:
        logger.debug(f"get_coding_note failed: {e}")
        return None


def get_coding(sense_id: int, coder_id: int) -> Dict[str, Any]:
    """某标注者对某义位的当前编码 {"features": {...}, "note": str|None}。

    note 取自该 (sense, coder) 最新版本快照（版本表为编码级备注的存储位）。
    无编码返回空 features dict。
    """
    out: Dict[str, Any] = {"features": {}, "note": None}
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT feature_code, value FROM hcd_feature_codings
                   WHERE sense_id = %s AND coder_id = %s""",
                (int(sense_id), int(coder_id)),
            )
            for row in cursor.fetchall():
                out["features"][row["feature_code"]] = int(row["value"])
            cursor.execute(
                """SELECT payload FROM hcd_coding_versions
                   WHERE sense_id = %s AND coder_id = %s
                   ORDER BY id DESC LIMIT 1""",
                (int(sense_id), int(coder_id)),
            )
            row = cursor.fetchone()
            if row and row.get("payload"):
                try:
                    p = row["payload"]
                    p = json.loads(p) if isinstance(p, str) else p
                    out["note"] = p.get("note")
                except (TypeError, ValueError):
                    pass
        out["features"] = _fill_dummy_zeros(out["features"])
        return out
    except Exception as e:
        logger.error(f"get_coding failed: {e}")
        out["features"] = _fill_dummy_zeros(out["features"])
        return out


def list_coding_versions(sense_id: int, coder_id: int,
                         limit: int = 10) -> List[Dict[str, Any]]:
    """某 (义位, 标注者) 的版本快照（新版在前；payload 反序列化）。

    editor 只回 id 不 join users 表 —— 本模块自持 9 表（沙箱/新库无 users
    也能用），展示名由页面层经 users_db.list_users 解析。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT id, payload, created_at, editor_id
                   FROM hcd_coding_versions
                   WHERE sense_id = %s AND coder_id = %s
                   ORDER BY id DESC LIMIT %s""",
                (int(sense_id), int(coder_id), int(limit)),
            )
            rows = list(cursor.fetchall())
            for r in rows:
                if isinstance(r.get("payload"), str):
                    try:
                        r["payload"] = json.loads(r["payload"])
                    except (TypeError, ValueError):
                        pass
            return rows
    except Exception as e:
        logger.error(f"list_coding_versions failed: {e}")
        return []


def count_coded_senses(coder_id: Optional[int] = None,
                       sense_ids: Optional[List[int]] = None) -> int:
    """已编码义位数（可按标注者过滤、可限定在批次抽样清单内）。"""
    sql = "SELECT COUNT(DISTINCT sense_id) AS n FROM hcd_feature_codings WHERE 1=1"
    params: List[Any] = []
    if coder_id is not None:
        sql += " AND coder_id = %s"
        params.append(int(coder_id))
    if sense_ids:
        placeholders = ",".join(["%s"] * len(sense_ids))
        sql += f" AND sense_id IN ({placeholders})"
        params.extend(int(i) for i in sense_ids)
    try:
        with get_db_cursor() as cursor:
            cursor.execute(sql, params)
            return int(cursor.fetchone()["n"] or 0)
    except Exception as e:
        logger.debug(f"count_coded_senses failed: {e}")
        return 0


def get_coded_sense_ids(coder_id: int) -> List[int]:
    """某标注者已编码的**保留**义位 id 清单（标注台「仅看未标」/进度用）。

    batch75 H6：只统计 status='保留'——先标后剔的义位编码仍在库（甄别翻转
    不清编码），不过滤会出现「已标 291/290」的进度越界。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT DISTINCT fc.sense_id
                   FROM hcd_feature_codings fc
                   JOIN hcd_senses s ON s.id = fc.sense_id
                   WHERE fc.coder_id = %s AND s.status = '保留'""",
                (int(coder_id),),
            )
            return [int(r["sense_id"]) for r in cursor.fetchall()]
    except Exception as e:
        logger.debug(f"get_coded_sense_ids failed: {e}")
        return []


def list_coding_coders() -> List[int]:
    """已落过编码的标注者 id 清单（步骤 4 矩阵来源选择；失败 []）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT coder_id FROM hcd_feature_codings "
                "ORDER BY coder_id")
            return [int(r["coder_id"]) for r in cursor.fetchall()]
    except Exception as e:
        logger.debug(f"list_coding_coders failed: {e}")
        return []


# ============================================
# 分层抽样（纯函数，确定性）
# ============================================

def sample_senses(senses: List[Dict[str, Any]], size: int,
                  seed: int = 2026) -> List[int]:
    """按 Levin 类别分层随机抽取 size 个义位 id（round-robin 跨层均匀）。

    确定性：同输入 + 同 seed 恒同输出（random.Random(seed) 独立实例，
    组内 shuffle、跨层按类名字典序轮转）。抽样清单落库留档 → 论文可复现。
    """
    if size <= 0 or not senses:
        return []
    rng = random.Random(int(seed))
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for s in senses:
        groups.setdefault(str(s.get("levin_class") or "未分类"), []).append(s)
    names = sorted(groups)
    for name in names:
        group = groups[name]
        group.sort(key=lambda s: (str(s.get("verb") or ""),
                                  str(s.get("sense_index") or ""),
                                  str(s.get("sense_label") or "")))
        rng.shuffle(group)
    picked: List[Dict[str, Any]] = []
    while len(picked) < min(size, len(senses)):
        for name in names:
            if groups[name] and len(picked) < size:
                picked.append(groups[name].pop())
    return sorted(int(s["id"]) for s in picked)


# ============================================
# 抽样批次与信度运行
# ============================================

def create_iaa_batch(name: str, sample_size: int, seed: int,
                     coder_primary_id: int, coder_second_id: Optional[int],
                     created_by: Optional[int] = None) -> Optional[int]:
    """创建抽样批次：对当前保留义位做分层抽样并落库。失败返回 None。"""
    retained = list_senses(status="保留")
    ids = sample_senses(retained, int(sample_size), int(seed))
    if not ids:
        logger.warning("create_iaa_batch: 保留义位为空，无法抽样")
        return None
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """INSERT INTO hcd_iaa_batches
                   (name, sample_size, seed, sense_ids, coder_primary_id,
                    coder_second_id, created_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (name[:128], int(sample_size), int(seed),
                 json.dumps(ids), int(coder_primary_id),
                 int(coder_second_id) if coder_second_id else None, created_by),
            )
            cursor.execute("SELECT LAST_INSERT_ID() AS id")
            return int(cursor.fetchone()["id"])
    except Exception as e:
        logger.error(f"create_iaa_batch failed: {e}")
        return None


def _parse_batch_sense_ids(batch: Dict[str, Any]) -> List[int]:
    raw = batch.get("sense_ids")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = []
    return [int(i) for i in (raw or [])]


def get_iaa_batch(batch_id: int) -> Optional[Dict[str, Any]]:
    """单批次明细（sense_ids 反序列化为 int 清单）。

    不 join users 表（本模块自持 9 表，沙箱/新库无 users 也可用）——
    标注者展示名由页面层经 users_db.list_users 解析。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT b.* FROM hcd_iaa_batches b WHERE b.id = %s",
                (int(batch_id),),
            )
            row = cursor.fetchone()
            if row:
                row["sense_id_list"] = _parse_batch_sense_ids(row)
                # 与 list_iaa_batches 对齐的派生键（页面两处取数口径一致，
                # 缺了会在③报告段 KeyError 崩页）
                row["n_sample"] = len(row["sense_id_list"])
                ids = row["sense_id_list"]
                row["primary_coded"] = count_coded_senses(
                    row["coder_primary_id"], ids)
                row["second_coded"] = (count_coded_senses(
                    row["coder_second_id"], ids)
                    if row["coder_second_id"] else 0)
            return row
    except Exception as e:
        logger.error(f"get_iaa_batch failed: {e}")
        return None


def list_iaa_batches() -> List[Dict[str, Any]]:
    """全部批次（含主/副标注者覆盖数；降级返回 []）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT b.id, b.name, b.sample_size, b.seed, b.sense_ids,
                          b.coder_primary_id, b.coder_second_id, b.status,
                          b.created_at, b.created_by
                   FROM hcd_iaa_batches b
                   ORDER BY b.id DESC""")
            rows = list(cursor.fetchall())
        for r in rows:
            ids = _parse_batch_sense_ids(r)
            r["sense_id_list"] = ids  # 与 get_iaa_batch 派生键口径一致
            r["n_sample"] = len(ids)
            r["primary_coded"] = count_coded_senses(r["coder_primary_id"], ids)
            if r["coder_second_id"]:
                r["second_coded"] = count_coded_senses(r["coder_second_id"], ids)
            else:
                r["second_coded"] = 0
        return rows
    except Exception as e:
        logger.error(f"list_iaa_batches failed: {e}")
        return []


def auto_bind_second_coder(batch_id: int, primary_id: int) -> Optional[int]:
    """副标注者自动绑定：批次义位上首个落码的非主标注者（NULL 时才绑定）。

    协同不隔离口径：第二人无需预先指定，登录平台在②里补标抽样义位即绑定。
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT coder_second_id FROM hcd_iaa_batches WHERE id = %s",
                (int(batch_id),),
            )
            row = cursor.fetchone()
            if not row or row["coder_second_id"] is not None:
                return row["coder_second_id"] if row else None
            # sense_ids 是 JSON 数组，SQL 侧 IN 不了 —— 应用层取批次清单再查
            batch = get_iaa_batch(batch_id)
            ids = batch["sense_id_list"] if batch else []
            if not ids:
                return None
            placeholders = ",".join(["%s"] * len(ids))
            cursor.execute(
                f"""SELECT DISTINCT coder_id FROM hcd_feature_codings
                    WHERE coder_id != %s AND sense_id IN ({placeholders})
                      AND (coder_id > 0 OR coder_id = -3)
                    ORDER BY coder_id DESC LIMIT 1""",
                [int(primary_id)] + ids,
            )
            cand = cursor.fetchone()
            if not cand:
                return None
            second = int(cand["coder_id"])
            cursor.execute(
                """UPDATE hcd_iaa_batches SET coder_second_id = %s
                   WHERE id = %s AND coder_second_id IS NULL""",
                (second, int(batch_id)),
            )
            # 守护条件（AND coder_second_id IS NULL）输掉并发竞争时 rowcount=0
            # —— 返回值必须以库里实际绑定的为准，不能拿候选值充数
            if int(cursor.rowcount) > 0:
                return second
            cursor.execute(
                "SELECT coder_second_id FROM hcd_iaa_batches WHERE id = %s",
                (int(batch_id),),
            )
            return cursor.fetchone()["coder_second_id"]
    except Exception as e:
        logger.error(f"auto_bind_second_coder failed: {e}")
        return None


def compute_batch_reliability(batch_id: int,
                              computed_by: Optional[int] = None) -> Dict[str, Any]:
    """对一批次运行 Krippendorff's α 并落库（复用 reliability.compute_alpha）。

    口径与 reliability.run_reliability 一致：逐特征按其 value_type 算 α
    （P4/P5/M2/M4/C1=ordinal，其余 nominal），overall = 可算特征 α 的均值；
    核验列 A1-A3 同样参与信度（in_clustering 是 Gower 列范围，不约束 IAA）。

    Returns:
        {ok, overall_alpha, per_feature, conflicts, n_coders, n_units, passed,
         second_id, error?}。副标注者未绑定/无编码时不落库。
    """
    result: Dict[str, Any] = {
        "ok": False, "overall_alpha": None, "per_feature": {},
        "conflicts": [], "n_coders": 0, "n_units": 0,
        "passed": False, "second_id": None,
    }
    batch = get_iaa_batch(batch_id)
    if not batch:
        result["error"] = "批次不存在"
        return result
    ids = batch["sense_id_list"]
    primary = int(batch["coder_primary_id"])
    second = batch["coder_second_id"]
    if second is None:
        second = auto_bind_second_coder(int(batch_id), primary)
    result["second_id"] = second
    if second is None:
        result["error"] = "副标注者尚未在抽样义位上落码（先在②语义特征标注补标）"
        return result

    # 读两套编码：sense_id → coder_id → {code: value}
    by_sense: Dict[int, Dict[int, Dict[str, int]]] = {}
    try:
        with get_db_cursor() as cursor:
            placeholders = ",".join(["%s"] * len(ids))
            cursor.execute(
                f"""SELECT sense_id, coder_id, feature_code, value
                    FROM hcd_feature_codings
                    WHERE coder_id IN (%s, %s) AND sense_id IN ({placeholders})""",
                [primary, second] + ids,
            )
            for row in cursor.fetchall():
                by_sense.setdefault(int(row["sense_id"]), {}).setdefault(
                    int(row["coder_id"]), {})[row["feature_code"]] = int(row["value"])
    except Exception as e:
        result["error"] = f"编码读取失败: {e}"
        return result

    # 惰性导入信度引擎（避免 hcd_db 顶层拖入 reliability 全链依赖）
    from src.reliability import compute_alpha

    per_feature: Dict[str, Optional[float]] = {}
    conflicts: List[Dict[str, Any]] = []
    senses = {int(s["id"]): s for s in get_senses_by_ids(ids)}
    for code in HCD_CODES:
        units: Dict[int, Dict[int, int]] = {}
        for sid, by_coder in by_sense.items():
            for coder, feats in by_coder.items():
                if code in feats:
                    units.setdefault(sid, {})[coder] = feats[code]
        per_feature[code] = compute_alpha(units, HCD_FEATURE_TYPE.get(code, "nominal"))
        for sid, values in units.items():
            if len(values) >= 2 and len(set(values.values())) > 1:
                s = senses.get(sid, {})
                conflicts.append({
                    "sense_id": sid,
                    "verb": s.get("verb"),
                    "sense_label": s.get("sense_label"),
                    "code": code,
                    "values": {str(c): v for c, v in sorted(values.items())},
                })

    computed = [a for a in per_feature.values() if a is not None]
    overall = round(sum(computed) / len(computed), 6) if computed else None
    result.update({
        "ok": True,
        "overall_alpha": overall,
        "per_feature": per_feature,
        "conflicts": conflicts,
        "n_coders": 2,
        "n_units": len(by_sense),
        "passed": overall is not None and overall >= LOW_ALPHA_THRESHOLD,
    })

    # 落库（失败不影响页面展示，仅少一条历史）
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """INSERT INTO hcd_iaa_runs
                   (batch_id, overall_alpha, per_feature, conflicts, n_coders,
                    n_units, passed, computed_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (int(batch_id), overall,
                 json.dumps(per_feature, ensure_ascii=False),
                 json.dumps(conflicts, ensure_ascii=False),
                 2, len(by_sense), 1 if result["passed"] else 0, computed_by),
            )
    except Exception as e:
        logger.error(f"record iaa run failed: {e}")
    return result


def list_iaa_runs(batch_id: int, limit: int = 20) -> List[Dict[str, Any]]:
    """批次的信度运行历史（新在前）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT id, overall_alpha, per_feature, conflicts, n_coders,
                          n_units, passed, computed_by, computed_at
                   FROM hcd_iaa_runs WHERE batch_id = %s
                   ORDER BY id DESC LIMIT %s""",
                (int(batch_id), int(limit)),
            )
            rows = list(cursor.fetchall())
        for r in rows:
            for key in ("per_feature", "conflicts"):
                if isinstance(r.get(key), str):
                    try:
                        r[key] = json.loads(r[key])
                    except (TypeError, ValueError):
                        pass
        return rows
    except Exception as e:
        logger.error(f"list_iaa_runs failed: {e}")
        return []


def batch_has_passed(batch_id: int) -> bool:
    """批次是否存在达标运行（SQL 直判，不拉整份 JSON——批次列表标签用）。"""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """SELECT id FROM hcd_iaa_runs
                   WHERE batch_id = %s AND passed = 1 LIMIT 1""",
                (int(batch_id),),
            )
            return cursor.fetchone() is not None
    except Exception as e:
        logger.debug(f"batch_has_passed failed: {e}")
        return False


def latest_passed_run(batch_id: int) -> Optional[Dict[str, Any]]:
    """批次最近一次达标运行（导出闸门；无则 None）。"""
    for run in list_iaa_runs(batch_id, limit=50):
        if run.get("passed"):
            return run
    return None


# ============================================
# 最终特征矩阵导出
# ============================================

def get_matrix_rows(coder_id: int) -> List[Dict[str, Any]]:
    """某标注者的完整编码矩阵行（保留义位 × 19 列宽表 + 元数据）。

    行序与编码表一致（词目 → 义项号）；未编码的特征缺省不出现，由页面导出时
    补 0 前先行提示未标完成。note（双证据备注）取最新版本快照。
    """
    rows = list_senses(status="保留")
    if not rows:
        return []
    ids = [int(r["id"]) for r in rows]
    notes: Dict[int, Optional[str]] = {}
    try:
        with get_db_cursor() as cursor:
            placeholders = ",".join(["%s"] * len(ids))
            cursor.execute(
                f"""SELECT sense_id, feature_code, value
                    FROM hcd_feature_codings
                    WHERE coder_id = %s AND sense_id IN ({placeholders})""",
                [int(coder_id)] + ids,
            )
            features: Dict[int, Dict[str, int]] = {}
            for row in cursor.fetchall():
                features.setdefault(int(row["sense_id"]), {})[
                    row["feature_code"]] = int(row["value"])
            cursor.execute(
                """SELECT v.sense_id, v.payload FROM hcd_coding_versions v
                    JOIN (SELECT sense_id, MAX(id) AS mid FROM hcd_coding_versions
                          WHERE coder_id = %s GROUP BY sense_id) latest
                    ON v.sense_id = latest.sense_id AND v.id = latest.mid""",
                (int(coder_id),),
            )
            for row in cursor.fetchall():
                p = row.get("payload")
                if isinstance(p, str):
                    try:
                        p = json.loads(p)
                    except (TypeError, ValueError):
                        p = {}
                if isinstance(p, dict):
                    notes[int(row["sense_id"])] = p.get("note")
        for r in rows:
            sid = int(r["id"])
            r["features"] = _fill_dummy_zeros(features.get(sid, {}),
                                              all_groups=True)
            r["coding_note"] = notes.get(sid)
        return rows
    except Exception as e:
        logger.error(f"get_matrix_rows failed: {e}")
        return []
