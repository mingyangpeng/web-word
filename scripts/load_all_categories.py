"""导入全库 290 条范畴体系 v2（替换旧 29 条草案）。

用法：docker exec -i -w /app web-word-app python3 - < scripts/load_all_categories.py
数据源：data/trial/full_290_categories_v2.xlsx（研究者审定的范畴表）
"""
from collections import defaultdict

from src import hcd_categories as cat
from src.mysql_db import get_db_cursor

if not cat.ensure_tables():
    raise SystemExit("建表失败")

# 大范畴定义：(名称, genus_label, schema_text, 原型 sense key, sort)
CATEGORIES = [
    ("走", "行走类位移事件", "主体以交替迈步方式行进，无腾空；速度/距离/目的/隐蔽性由编码标注", "walk-S1", 1),
    ("跑", "奔跑类位移事件", "主体以快速交替步态在地面行进", "run-S1", 2),
    ("跳", "跳跃/弹滑类位移事件", "主体经腿部发力腾起或沿接触面反弹滑行", "jump-S1", 3),
    ("追逐", "追及类位移事件", "主体以追及目标为图式的位移", "chase-S1", 4),
    ("伴随引导", "伴随类位移事件", "主体与另一主体同行或引导其行进", "accompany-S1", 5),
    ("到离", "到离类位移事件", "主体脱离源点或趋近抵达终点", "leave-S1", 6),
    ("路径行进", "路径行进事件", "主体沿源-路-终点一般位移", "go-S1", 7),
    ("载具行进", "载具位移事件", "主体借助载具位移（载具类型由编码标注）", "ride-S1", 8),
    ("垂直升降", "垂直位移事件", "主体沿垂直轴上行或下行", "climb-S1", 9),
    ("水域行进", "水域位移事件", "主体在水中以推进方式位移", "swim-S1", 11),
    ("飞行", "空中位移事件", "主体在空中位移", "fly-S1", 12),
]

# 子范畴定义：(大范畴, 子范畴, 图式)
SUBS = [
    ("走", "漫步漫游", "平稳交替迈步行进（次要属性由编码标注）"),
    ("走", "样式化步态", "带姿态/节奏/队列的行进"),
    ("走", "转向迂回", "改变方向或徘徊"),
    ("走", "跛行蹒跚", "步态不稳/失衡"),
    ("走", "爬重步", "贴地或沉重步伐"),
    ("走", "突窜", "突然快速冲向/离开"),
    ("到离", "离开", "脱离源点"),
    ("到离", "到达", "趋近并抵达终点"),
    ("垂直升降", "上行", "沿垂直轴向上"),
    ("垂直升降", "下行", "沿垂直轴向下"),
    ("跳", "弹跳", "接触面反弹腾起"),
    ("跳", "滚动滑行", "沿面滚动或滑行"),
    ("水域行进", "游泳", "肢体划水前进"),
    ("水域行进", "划桨", "以桨推进"),
    ("水域行进", "航行", "驱动船只行进"),
    ("水域行进", "漂浮", "随水漂浮移动"),
    ("水域行进", "涉水", "水中步行"),
]

# 从 xlsx 读 290 条归属
import openpyxl
xlsx = "/app/data/trial/full_290_categories_v2.xlsx"
wb = openpyxl.load_workbook(xlsx)
ws = wb.active
assignments = []
for row in ws.iter_rows(min_row=2, values_only=True):
    cat_name, sub, schema, sense_key, source, status = row[:6]
    cat_name = str(cat_name)
    if cat_name == "弹跳滚滑":
        cat_name = "跳"
    assignments.append((cat_name, str(sub or ""), str(schema or ""),
                        str(sense_key), str(status or "")))

# sense_id 映射
sense_ids = {}
with get_db_cursor() as cur:
    cur.execute("SELECT id, verb, sense_index FROM hcd_senses")
    for r in cur.fetchall():
        sense_ids[f"{r['verb']}-S{r['sense_index']}"] = int(r["id"])

# 先清空旧归属（保留定稿文本者不动 revision，仅重写归属）
with get_db_cursor() as cur:
    cur.execute("DELETE FROM hcd_category_members")
    cur.execute("DELETE FROM hcd_subcategories")
    cur.execute("DELETE FROM hcd_categories")
print("cleared old categories")

cat_ids = {}
for name, genus, schema, proto_key, order in CATEGORIES:
    proto = sense_ids.get(proto_key)
    cid = cat.save_category(name, genus, schema, proto, order)
    cat_ids[name] = cid
    print("category", name, cid, "proto", proto_key, proto)

sub_ids = {}
for cname, sname, schema in SUBS:
    sid = cat.save_subcategory(cat_ids[cname], sname, schema, len(sub_ids))
    sub_ids[(cname, sname)] = sid
print("subcategories", len(sub_ids))

n = 0
skipped = []
for cname, sub, schema, key, status in assignments:
    sid = sense_ids.get(key)
    if not sid:
        skipped.append(key)
        continue
    sub_id = sub_ids.get((cname, sub)) if sub and sub != "(无)" else None
    # 层级判定：原型 = 该范畴原型；其余梯度（数据集未逐条定 tier）
    tier = "原型" if any(c[0] == cname and c[3] == key for c in CATEGORIES) else "梯度"
    cat.save_member(sid, cat_ids[cname], sub_id, tier, schema,
                    True, "", f"来源={status}")
    n += 1
print("members imported:", n, "skipped:", skipped)

for c in cat.list_categories():
    ms = cat.list_members(int(c["id"]))
    inc = sum(1 for m in ms if m["include_in_definition"])
    print(f"  {c['name']}: {len(ms)} members, {inc} included")
