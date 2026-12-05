"""①-B 细码 → 区别特征英文骨架短语（批次133）。

设计口径（见 docs/dev/CATEGORY_REVIEW_PRINCIPLES.md）：
  * 数据源是 ①-B 的 G/A/R/M/S 五轴细码，**不是通用 18/19 码**——
    后者颗粒度太粗（canter 与 gallop 几乎同码），生成不出有效区别特征。
  * 只生成码里有的骨架短语；质感词（smooth/steady 等）由研究者补——
    与「图式是认知概括，机器只统计」的既有原则一致。
  * 默认值（A:人/通用、M:中性、R:一般位移、S:独自）省略，
    避免每条都挂一堆"普通人、一般地、独自"。
  * 映射用关键词规则 + 兜底，覆盖 139 个 G 取值与全部 A/R/M/S 取值，
    不为低频孤码写死映射。
"""

from __future__ import annotations

from typing import Optional

from src.mysql_db import get_db_cursor

# 默认值：不生成短语
DEFAULTS = {
    "actor": {"A:人/通用"},
    "manner": {"M:中性"},
    "path": {"R:一般位移"},
    "social": {"S:独自"},
}

# G 步态关键词 → 英文骨架短语（按特异性排序，先匹配先命中）
GAIT_RULES = [
    # 步行域
    ("疾驰", "very fast, rapid strides"),
    ("竞速", "racing"),
    ("冲奔跑", "rushing forward"),
    ("奔跑", "running"),
    ("小跑", "steady trotting steps"),
    ("慢跑", "slow steady jogging steps"),
    ("碎步", "short quick steps"),
    ("大步", "long strides"),
    ("旅行远足", "walking over long distances"),
    ("艰难跋涉", "walking with difficulty over difficult terrain"),
    ("仪式队列", "in a ceremonial procession"),
    ("护送引导", "escorting or guiding another"),
    ("跟随追踪", "following or tracking a target"),
    ("转向迂回", "turning or winding"),
    ("突然逃离", "suddenly fleeing"),
    ("漫游", "wandering without a fixed destination"),
    ("漫步", "walking slowly and casually"),
    ("潜行", "moving stealthily"),
    ("爬行", "moving on hands and knees"),
    ("蹒跚", "with unsteady steps"),
    ("跛行", "limping"),
    ("踉跄", "staggering"),
    ("重步", "with heavy steps"),
    ("拖步", "dragging the feet"),
    ("昂首", "with head held high"),
    ("高抬步", "with high steps"),
    ("旋转", "turning in a circle"),
    ("摇摆", "swaying from side to side"),
    ("侧身", "moving sideways"),
    ("踮脚", "on tiptoe"),
    ("一般步行", "walking"),
    # 弹滑域
    ("弹跳反弹", "bouncing off a surface"),
    ("跃动", "springing or leaping"),
    ("惯性滑行", "gliding by inertia"),
    ("平稳滑行", "gliding smoothly"),
    ("失稳滑行", "gliding unsteadily"),
    ("滑板", "on a skateboard"),
    ("滑雪", "on skis"),
    ("雪橇", "on a sled"),
    ("滚动", "rolling"),
    ("翻滚", "tumbling"),
    ("旋转", "spinning"),
    # 垂直域
    ("攀爬", "climbing"),
    ("攀移", "climbing with effort"),
    ("上行", "moving upward"),
    ("下行", "moving downward"),
    ("坠落", "falling"),
    ("俯冲", "diving downward"),
    ("跃起", "springing upward"),
    ("坍塌", "collapsing downward"),
    # 水域域
    ("划桨", "propelled by paddling"),
    ("航行", "sailing"),
    ("游泳", "swimming"),
    ("漂浮", "floating or drifting"),
    ("涉水", "wading"),
    # 载具域
    ("自行车", "cycling"),
    ("驾驶", "driving a vehicle"),
    ("雪橇", "riding a sled"),
    ("骑马", "riding a horse"),
    ("飞机滑行", "taxiing"),
    # 空中域
    ("乘载具", "travelling by aircraft"),
    ("振翅", "flapping wings"),
    ("翱翔", "soaring"),
    ("滑翔", "gliding through the air"),
    ("轻掠", "skimming through the air"),
    ("飞行", "flying"),
    # 路径域
    ("离开", "leaving a place"),
    ("到达", "arriving at a destination"),
    ("追逐", "chasing a target"),
    ("引导", "leading another"),
    ("匆忙前往", "hurrying somewhere"),
    ("回旋", "moving in a circular path"),
    ("趋近", "approaching"),
    ("沿线路", "travelling along a route"),
    # 兜底
    ("一般", "moving"),
]

# A 参与者 → 短语
ACTOR_RULES = [
    ("马", "used of a horse"),
    ("骑乘", "while riding"),
    ("群体", "of a group"),
    ("动物", "used of an animal"),
    ("儿童", "used of a child"),
    ("体弱", "of a frail subject"),
    ("受损", "of a damaged subject"),
]

# M 情态 → 短语
MANNER_RULES = [
    ("炫耀", "in a showy manner"),
    ("隐蔽", "stealthily"),
    ("艰难", "with difficulty"),
    ("旅行", "for travel"),
    ("匆忙", "in a hurry"),
    ("仪式", "in a ceremonial manner"),
    ("消遣", "for pleasure"),
    ("欢快", "cheerfully"),
    ("冲撞", "with impact"),
    ("竞赛", "in competition"),
    ("高速", "at high speed"),
    ("护送", "in escort"),
    ("舞蹈", "in a dancing manner"),
    ("逃离", "in flight"),
    ("引导", "in a guiding manner"),
    ("疲惫", "wearily"),
]

# R 路径 → 短语
PATH_RULES = [
    ("离开", "away from a source"),
    ("跟随目标", "following a target"),
    ("追逐目标", "chasing a target"),
    ("跟踪目标", "tracking a target"),
    ("护送陪同", "accompanying another"),
    ("无目的", "without a specific destination"),
    ("变向", "changing direction"),
    ("偏离", "deviating from a path"),
    ("抵达", "arriving at a goal"),
    ("曲折", "along a winding path"),
    ("迂回", "taking a roundabout route"),
    ("巡回", "making a circuit"),
    ("回返", "returning"),
    ("远离", "moving away"),
    ("沿路径", "along a path"),
    ("进入", "entering a place"),
    ("穿越", "crossing a place"),
    ("趋近", "approaching a goal"),
]

# S 社会结构 → 短语
SOCIAL_RULES = [
    ("目标导向", "goal-oriented"),
    ("伴随", "accompanied by others"),
    ("群体", "with a group"),
]


def _match(value: str, rules) -> str:
    for key, phrase in rules:
        if key in value:
            return phrase
    return ""


def distinguish_from_codes(sense_id: int) -> str:
    """读 ①-B 细码 → 拼英文骨架区别特征短语。

    只输出码里明确编码的属性；默认值省略。返回逗号连接的短语串，
    结构：步态短语 + 情态短语 + 参与者短语 + 路径短语 + 社会短语。
    """
    try:
        with get_db_cursor() as cur:
            cur.execute(
                """SELECT gait_code, manner_code, actor_code,
                          path_code, social_code
                   FROM hcd_seed_codings WHERE sense_id=%s
                   ORDER BY id DESC LIMIT 1""", (int(sense_id),))
            row = cur.fetchone()
    except Exception:
        return ""
    if not row:
        return ""
    parts = []
    gait = str(row.get("gait_code") or "")
    if gait:
        p = _match(gait, GAIT_RULES)
        if p:
            parts.append(p)
    manner = str(row.get("manner_code") or "")
    if manner and manner not in DEFAULTS["manner"]:
        p = _match(manner, MANNER_RULES)
        if p:
            parts.append(p)
    actor = str(row.get("actor_code") or "")
    if actor and actor not in DEFAULTS["actor"]:
        p = _match(actor, ACTOR_RULES)
        if p:
            parts.append(p)
    path = str(row.get("path_code") or "")
    if path and path not in DEFAULTS["path"]:
        p = _match(path, PATH_RULES)
        if p:
            parts.append(p)
    social = str(row.get("social_code") or "")
    if social and social not in DEFAULTS["social"]:
        p = _match(social, SOCIAL_RULES)
        if p:
            parts.append(p)
    # 去重（G 与 R 可能都编码"追逐/离开"等，避免重复短语）
    seen = set()
    unique = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    return ", ".join(unique)
