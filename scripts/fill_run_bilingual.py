"""按研究者给定口径填写「跑」范畴三块字段 + 成员区别特征（批次131）。

1 上位范畴：self-motion / 自移运动
2 共享图式：move forward by moving legs quickly, faster than walking /
            依靠双腿快速交替向前移动，速度快于步行
3 原型 run-S1：释义 + 区别特征（中性原型）
其余梯度成员：只填区别特征英文短语；平台用「共享图式 + 区别特征」拼预览。
"""
from src import hcd_categories as cat
from src.mysql_db import get_db_cursor

GENUS_EN = "self-motion"
GENUS_ZH = "自移运动"
SCHEMA_EN = "move forward by moving legs quickly, faster than walking"
SCHEMA_ZH = "依靠双腿快速交替向前移动，速度快于步行"
PROTO_DEF = ("(intransitive) to move on your legs faster than walking, "
             "with quick steps.")
PROTO_DIST_EN = "无额外限定，中性原型"
PROTO_DIST_ZH = "无额外限定，中性原型"

if not cat.ensure_tables():
    raise SystemExit("建表失败")

with get_db_cursor() as cur:
    cur.execute("SELECT id FROM hcd_categories WHERE name='跑'")
    row = cur.fetchone()
    if not row:
        raise SystemExit("无「跑」范畴")
    cid = int(row["id"])

ok = cat.save_category_bilingual(cid, GENUS_EN, GENUS_ZH, SCHEMA_EN, SCHEMA_ZH)
print("category bilingual:", ok, "schema_en:", SCHEMA_EN)

# 义位级区别特征（英文短语）+ 中文备注；键 = verb-Sn
DIST = {
    "run-S1": (PROTO_DIST_EN, PROTO_DIST_ZH, PROTO_DEF),
    "canter-S1": ("smooth steady steps, used of a horse", "平稳小跑，用于马"),
    "gallop-S1": ("fast galloping strides, used of a horse", "马飞驰步态"),
    "gallop-S2": ("riding a horse at a gallop", "骑马飞驰"),
    "gallop-S3": ("running very quickly", "快速奔跑"),
    "jog-S1": ("slow steady running for exercise", "慢跑锻炼"),
    "lope-S1": ("long easy strides", "大步放松地跑"),
    "trot-S1": ("fast moderate pace, used of a horse", "马小跑"),
    "trot-S3": ("short quick steps", "碎步快跑"),
    "mince-S2": ("short delicate quick steps", "小步碎跑"),
    "race-S1": ("competing in a race", "竞速参赛"),
    "race-S3": ("moving very fast", "高速移动"),
    "dash-S1": ("sudden quick running", "突然疾奔"),
    "charge-S7": ("rushing forward aggressively", "冲锋向前"),
    "charge-S8": ("rushing forward aggressively", "冲锋向前"),
    "hurtle-S1": ("moving fast with force", "猛烈飞冲"),
    "tear-S6": ("moving very fast and urgently", "急冲"),
    "rush-S1": ("moving quickly and urgently", "匆忙冲"),
    "fly-S7": ("moving very fast", "极速移动"),
    "speed-S1": ("moving along quickly", "快速行进"),
    "streak-S2": ("moving fast in a particular direction", "沿特定方向疾驰"),
    "whiz-S1": ("moving very fast with a high sound", "呼啸疾驰"),
    "zoom-S1": ("moving very fast", "极速移动"),
    "rocket-S2": ("moving very fast like a rocket", "火箭般疾驰"),
    "run-S2": ("covering a particular distance by running", "跑完特定距离"),
    "run-S3": ("running as a sport", "跑步运动"),
    "run-S4": ("taking part in a race", "参加赛跑"),
    "run-S6": ("hurrying from place to place", "四处奔忙"),
    "run-S9": ("travelling along a particular route", "沿线路运行"),
    "run-S16": ("moving quickly in a particular direction", "快速冲向某方向"),
    "scamper-S1": ("running lightly and quickly with short steps", "轻快碎步跑"),
    "scurry-S1": ("running with quick short steps", "急促碎步跑"),
    "scuttle-S1": ("running with quick short steps, often bent low", "低身急促碎步"),
}

with get_db_cursor() as cur:
    cur.execute("""SELECT m.id, s.verb, s.sense_index
                   FROM hcd_category_members m
                   JOIN hcd_senses s ON s.id=m.sense_id
                   WHERE m.category_id=%s""", (cid,))
    members = cur.fetchall()

n = 0
for m in members:
    key = f"{m['verb']}-S{m['sense_index']}"
    if key not in DIST:
        print("WARN 未区别特征:", key)
        continue
    vals = DIST[key]
    en, zh = vals[0], vals[1]
    ref = vals[2] if len(vals) > 2 else None
    cat.save_member_distinguishing(int(m["id"]), en, zh, ref)
    n += 1
print("members filled:", n)

# 打印三行预览验证
for key in ("run-S1", "canter-S1", "gallop-S1"):
    print(key, "→", cat.compose_preview(
        SCHEMA_EN, DIST.get(key, ("", ""))[0]))
