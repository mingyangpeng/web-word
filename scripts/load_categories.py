"""导入范畴化释义草案 v4（跳/跑/走大范畴 + 子范畴 + 义位归属）。

用法：docker exec -i -w /app web-word-app python3 - < scripts/load_categories.py
"""
from src import hcd_categories as cat
from src.mysql_db import get_db_cursor

if not cat.ensure_tables():
    raise SystemExit("建表失败")

# 大范畴（name, genus_label, schema, prototype sense_id by verb-Sn, sort）
SENSE_IDS = {}
with get_db_cursor() as cur:
    cur.execute("SELECT id, verb, sense_index FROM hcd_senses")
    for r in cur.fetchall():
        SENSE_IDS[f"{r['verb']}-S{r['sense_index']}"] = int(r["id"])

CATEGORIES = [
    ("跳", "跳跃类位移事件", "主体经腿部发力使身体离开地面或接触面并位移", "jump-S1", 1),
    ("跑", "奔跑类位移事件", "主体以快速交替步态在地面行进", "run-S1", 2),
    ("走", "行走类位移事件", "主体以交替迈步方式在地面行进，无腾空", "walk-S1", 3),
]
SUBS = {
    "跳": [
        ("弹跳", "反复弹离接触面后落回；单足/双足/交替构成区别", 1),
        ("腾空跃起", "下肢发力单次腾空，幅度可大可远", 2),
        ("越障", "单次腾空并越过障碍", 3),
    ],
}
# (verb-Sn, 大范畴, 子范畴 or None, tier, 区别特征, include, exclude_reason)
MEMBERS = [
    ("hop-S1", "跳", "弹跳", "原型", "单足反复弹跳", True, ""),
    ("hop-S2", "跳", "弹跳", "梯度", "双足同时弹跳", True, ""),
    ("skip-S1", "跳", "弹跳", "边缘", "每步轻跳、交替前进", True, ""),
    ("jump-S1", "跳", "腾空跃起", "原型", "下肢发力、单次腾空", True, ""),
    ("leap-S1", "跳", "腾空跃起", "梯度", "腾空幅度大或距离远", True, ""),
    ("leap-S2", "跳", "腾空跃起", "边缘", "突然快速跃动（M1b=1 保留）", True, ""),
    ("jump-S2", "跳", "越障", "梯度", "越过障碍", True, ""),
    ("jump-S3", "跳", "越障", "边缘", "突然跃起（M1b=1 保留）", True, ""),
    ("hop-S3", "跳", None, "", "跳虚化为快速前往", False, "隐喻拓展：不体现跳的运动图式，暂不范畴化释义"),
    ("run-S1", "跑", None, "原型", "快速交替行进并腾空", True, ""),
    ("run-S2", "跑", None, "梯度", "跑完特定距离", True, ""),
    ("run-S3", "跑", None, "梯度", "跑步运动", True, ""),
    ("dash-S1", "跑", None, "梯度", "快速奔向", True, ""),
    ("race-S3", "跑", None, "梯度", "高速移动", True, ""),
    ("gallop-S3", "跑", None, "梯度", "疾奔", True, ""),
    ("gallop-S1", "跑", None, "梯度", "马飞驰（参与者=马）", True, ""),
    ("gallop-S2", "跑", None, "梯度", "骑马飞驰", True, ""),
    ("run-S4", "跑", None, "梯度", "参赛跑", True, ""),
    ("speed-S1", "跑", None, "边缘", "极高速、方式弱化", True, ""),
    ("zoom-S1", "跑", None, "边缘", "极高速、方式弱化", True, ""),
    ("whiz-S1", "跑", None, "边缘", "极高速伴声响", True, ""),
    ("streak-S2", "跑", None, "边缘", "沿特定方向高速", True, ""),
    ("rocket-S2", "跑", None, "边缘", "极高速、方式弱化", True, ""),
    ("run-S9", "跑", None, "边缘", "沿线路运行，非典型跑", True, ""),
    ("walk-S1", "走", None, "原型", "常规交替迈步", True, ""),
    ("prance-S1", "走", None, "边缘", "昂首、炫耀式步态", True, ""),
    ("prance-S2", "走", None, "边缘", "高抬步", True, ""),
    ("waltz-S1", "走", None, "边缘", "旋转舞步（Levin 舞蹈类作上位注解）", True, ""),
    ("waltz-S2", "走", None, "边缘", "自信大摇大摆步态", True, ""),
]

cat_ids = {}
for name, genus, schema, proto_key, order in CATEGORIES:
    proto = SENSE_IDS.get(proto_key)
    cid = cat.save_category(name, genus, schema, proto, order)
    cat_ids[name] = cid
    print("category", name, cid)

sub_ids = {}
for cname, subs in SUBS.items():
    for sname, sschema, order in subs:
        sid = cat.save_subcategory(cat_ids[cname], sname, sschema, order)
        sub_ids[(cname, sname)] = sid
        print("subcategory", cname, sname, sid)

n = 0
for key, cname, sname, tier, dist, include, reason in MEMBERS:
    sid = SENSE_IDS.get(key)
    if not sid:
        print("WARN missing sense", key)
        continue
    sub_id = sub_ids.get((cname, sname)) if sname else None
    cat.save_member(sid, cat_ids[cname], sub_id, tier, dist,
                    include, reason)
    n += 1
print("members imported:", n)

for c in cat.list_categories():
    ms = cat.list_members(int(c["id"]))
    inc = sum(1 for m in ms if m["include_in_definition"])
    print(f"  {c['name']}: {len(ms)} members, {inc} included")
