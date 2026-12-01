# 人机协同范畴化建模平台 —— 数据库表设计与导入口径（hcd_*）

> 对象：批次 63 起新增的 `hcd_*` 表族（现 9 张——6 张建模表 + 批次 64 步骤 4 的 3 张聚类表 hcd_cluster_runs/clusters/members；DDL 单一事实源 `src/hcd_db.py`）。
> 本文回答三个问题：**表为什么这么建、导入时发生什么、哪些数据刻意不走导入**。
> 用法速查见 §5；需求背景见 `data/d2/开发需求.docx`。

## 0. 总览：导入到底写哪些表

| 表 | 导入时角色 | 写入方式 |
|---|---|---|
| `hcd_senses` | **导入主表**（义位池） | 甄别结果 xlsx → upsert；编码表 xlsx → 仅 UPDATE 元数据 |
| `hcd_import_batches` | 导入台账 | 每次导入一行（sha256 + 报告 JSON） |
| `hcd_feature_codings` | **导入不写** | 特征值唯一写入口 = 平台②标注 |
| `hcd_coding_versions` | **导入不写** | 同上（版本留痕） |
| `hcd_iaa_batches` / `hcd_iaa_runs` | **导入不写** | 平台③抽样/信度计算时产生 |

**第一个设计决策：xlsx 只灌「甄别结果」，特征值不走导入。**
理由：d2 编码表 18 列特征当前全空（待标注），且双人 IAA 要求每个值带
`coder_id` + 版本快照——文件没有这两个维度，Excel 直灌特征值会绕过版本表，
造成「有值无史」。编码表 xlsx 里已填特征值会被解析器计数并在导入时**拒绝**
（scripts 端 fail、页面端 warning），防止历史成品矩阵静默混入。

## 1. `hcd_senses`（义位池，导入主表）

| 列 | 类型 | 理由 |
|---|---|---|
| `id` | INT AUTO_INCREMENT PK | 代理主键；编码/批次引用它而非三列复合自然键 |
| `verb` | VARCHAR(100) | 词目（长度上限对齐 cs_lexemes.lemma / definitions 口径） |
| `levin_class` | VARCHAR(64) NULL | 存展示串（"51.1 固有定向运动"，实测含 "；" 连接的跨类值）不拆 code 列：当前唯一消费是分层抽样的**等值分组**，拆数字列属过度设计；将来数值排序再派生生成列 |
| `sense_index` | VARCHAR(16) DEFAULT '' | 义项号存字符串不存 INT：须与 d2 原表**逐字一致**作对齐键，防御非纯数字形态 |
| `sense_label` | VARCHAR(128) | 义位标签——研究单元的人读主标识 |
| `definition` / `example` | TEXT NULL | OALD10 释义/例句；不设 VARCHAR 上限（最长释义 200+ 字符，TEXT 零成本） |
| `status` | VARCHAR(8) DEFAULT '保留' | 保留/剔除二态。VARCHAR 不用 ENUM：甄别口径可能加「边缘」态（cs_senses 即四态），ENUM 改型要 ALTER |
| `reject_reason` | VARCHAR(32) NULL | 五类剔除原因存字符串不建字典表（论文固定口径、无关联数据）。**NULL 口径：保留行恒 NULL** |
| `membership` / `membership_note` | VARCHAR(16)/(255) NULL | 原型/边界**拆两列不拼接**：导出要分列还原、徽章只要主标签；note 装括号内裁定语 |
| `dual_evidence_note` | VARCHAR(500) NULL | 双证据分歧备注（编码表 c27） |
| `source` | VARCHAR(16) DEFAULT 'import' | import/manual：区分文件导入与将来手工补录 |
| `import_batch_id` | INT NULL | 溯源导入台账（manual 行 NULL=无批次，不用 0 冒充） |
| `created_at` / `updated_at` | TIMESTAMP | updated_at ON UPDATE 给甄别翻转留时间线 |
| UNIQUE `uq_hcd_senses (verb, sense_index, sense_label)` | | **核心决策**：三列自然键 = 与 d2 三个 xlsx 的对齐锚（实测 0 差集 0 重复），upsert 幂等全靠它。不另造 sense_code：标签本身是人读的研究单元名，再造编码=第二套真相 |
| `idx_status` / `idx_verb` | | 覆盖工作台两条主查询路径（默认过滤保留 + 词目搜索） |

**导入语义（upsert 而非清库重灌）**：`ON DUPLICATE KEY UPDATE` 只更新元数据
（levin_class/definition/example/membership/note/import_batch_id），
**不碰 status/reject_reason**——xlsx 是初判事实源，人工甄别翻转发生在导入之后，
研究者改表重传不能冲掉平台内判定。rowcount 1/2/0 区分 inserted/updated/unchanged
进导入报告。编码表 xlsx 走 UPDATE-only 路径（`update_sense_metadata`）：
键不在池中 = 池未导入或漂移 → 列 warning 不静默插入。

## 2. `hcd_import_batches`（导入台账）

`filename / kind(screening|coding) / sha256 CHAR(64) / rows_total / rows_ok /
rows_rejected / detail JSON / imported_by / created_at`

- 对齐 `dict_admin_db.import_batches` 台账先例；`sha256` 留证防「同文件反复导入」说不清；
- `detail JSON` 落解析报告：解析是纯函数，**报告不可从池表反推**（被去重掉的键、
  missing 清单只存在于报告）。

## 3. 为什么不 FK 挂 `oald_senses.id`

d2 义位是研究者自己的切分体系（义位标签是主标识），与主库 OALD 切分不同源。
强共键会把两套体系搅乱——项目对 `oald_senses`/`word_senses` 分表的既定教训
（mysql_db v6 迁移注释、category_study docstring 同款论证）。跨域关联走
`(verb, sense_index)` 字符串松匹配。

## 4. 编码/信度域（导入不写，但设计一并说明）

### `hcd_feature_codings`（长表）
`sense_id FK(CASCADE) + feature_code VARCHAR(8) + value TINYINT +
in_clustering TINYINT(1) + coder_id INT`，UNIQUE `(sense_id, feature_code, coder_id)`

- **长表不宽列**：加特征零改表（category_study 同款论证）；d2 源宽表 290×18
  在平台②按内置手册 19 项（含新增 M4 运动速度，源 xlsx 无此列）转 19 行写入；
- `value TINYINT 0/1/2` 对齐编码手册取值域；`in_clustering` 冗余落列（A*=0）：
  查询「进聚类的 16 列」不必每次按前缀判断；
- UNIQUE 三列 = 覆盖更新语义（save_coding upsert，一人一义位一特征恒一行）；
- 值域校验双层：data 层 `_validate_payload` 按每特征 options 域收紧
  （P1 只收 0/1，P4/P5/M2/M4/C1 收 0/1/2），页面控件另有交互约束。

### `hcd_coding_versions`（版本留痕）
`sense_id + coder_id + payload JSON + editor_id`。**整包快照**而非逐特征 diff 行：
19 项一次保存是原子动作，快照可整体回放，相邻快照即 diff——对应需求
「平台留存每一条修改版本记录」。双证据备注（sense 级、per coder）寄存在
payload.note，由最新快照读出，不另建表。

### `hcd_iaa_batches` / `hcd_iaa_runs`
- 批次：`name / sample_size / seed / sense_ids JSON / coder_primary_id /
  coder_second_id（NULL=首个落码的非主标注者自动绑定）/ status`；
- 运行：`overall_alpha / per_feature JSON / conflicts JSON / passed / computed_by`；
- JSON 落库的理由：抽样清单与逐特征 α 是批次级**不可变产物**，JSON 足以复现
  论文数字；不建 sense↔batch 关系表（清单无单条增删需求）。一批次多次运行
  （修订→重检）天然留痕。

## 4b. 步骤 4 聚类三表（批次 64）与 user_sessions（记住我）

### `hcd_cluster_runs` / `hcd_clusters` / `hcd_cluster_members`

- runs：`language/algorithm('Gower+average')/params JSON{k,method}/cophenetic/
  n_senses/coder_id/version UNIQUE(language,version)/created_by`——版本
  「预编码 / 交互-时间戳」追加式共存（next_interactive_version 复用）；
- clusters：`run_id FK/cluster_no/name/size/locked/locked_by/locked_at/note`，
  UNIQUE(run_id, cluster_no)——**locked 是 G3 闸门属性**（α 达标为页面层硬
  前置），锁定簇流入步骤 5；
- members：`cluster_id FK/sense_id FK/tier(prototype|typical|periphery 快照)/
  gower_to_medoid`，UNIQUE(cluster_id, sense_id)——快照供步骤 7 导出，
  分立复核调整后页面按方阵重算，不依赖快照新鲜度。

### `user_sessions`（批次 64「记住我」，src/session_db.py）

`user_id/token_hash CHAR(64) UNIQUE(=SHA-256(token),库里不存明文)/expires_at/
revoked_at`——resolve 只认未过期未撤销 + 滑动续期（剩余<TTL/2 顺延一程）；
登出双清（revoked_at + JS 清 cookie）防重放；改密 revoke_all 轮换；
「登出其他设备」revoke_all(except_token=本机)。

## 4c. 演示数据（批次 68，src/hcd_db.py）

`seed_demo_codings()` 按 **Levin 类别确定性生成**（crc32 哈希 → 同类同向量 →
同类聚成一簇）全部保留义位的演示编码，主/副两套（coder_id=**-1/-2**，非真实
账号、无 FK 约束），副标注者带小幅扰动（α≈0.76 演示达标）。用途：人工编码
完成前让 ③信度/④聚类/⑥模板/⑦导出 **全链可演示可验收**——d1「程序预编码」
同款先例，**非研究数据**。

`clear_demo_data()` 一键归零：只删 coder_id∈{-1,-2} 的编码与版本快照、
coder_primary_id=-1 的批次、coder_id=-1 的聚类运行——**真实研究数据零触碰**。

矩阵选择口径（`_pick_matrix_with_fallback`）：**真实来源（批次主标注者
id>0 / 真实落码者）优先 → AI 初始标注（-3）→ 演示（-1）**，并按完整率逐
候选降级——任何来源都不会遮蔽更完整的另一来源（真实部分编码 1/290 时
自动落到完整的 AI 矩阵并如实标注；真实编码完成后自动切回真实来源）。

### `AI 初始标注`（coder_id=-3，批次 70-cont，scripts/load_hcd_ai_annotations.py）

ZCode（LLM）按编码手册对全部 290 个保留义位逐条判定的初始编码——判定依据：
义位标签 + OALD10 释义 + 典型例句 + Levin 类别；逐条判定以紧凑元组内嵌脚本
（可审计），经 `_option_domain` 取值域校验后落库。**性质：待人工审核的
初始草稿**——② 切换标注人到「AI 初始标注」逐条审核/修改，人工修正后以
真实账号另存（与 AI 版并存供 ③ 一致性比对）；AI 版永不遮蔽真实编码。

## 5. 导入操作

两条入口共用同一管道（解析 `src/hcd_import.py` + 落库 `src/hcd_db.py`）：

```bash
# 命令行（脚本只编排，逻辑全在已测模块）
MYSQL_HOST=127.0.0.1 python3 scripts/load_hcd_platform.py            # 幂等导入
MYSQL_HOST=127.0.0.1 python3 scripts/load_hcd_platform.py --dry-run  # 只解析预览
MYSQL_HOST=127.0.0.1 python3 scripts/load_hcd_platform.py --if-empty # 仅空池导入

# 页面：「🤝 人机协同建模」① 义位导入与甄别（sys_admin/dict_admin），
# file_uploader 按 sheet 名自动识别两类文件，预览→确认导入。
```

2026-11-18 业务库实导结果：801 义位（保留 290 / 剔除 511）+ 编码表元数据
290 行（原型 281 / 边界 9），台账按次留痕，业务表 63→69（+1 视图，status.sh
≥61 区间口径无需改）。幂等回归实证：重跑脚本报 inserted 0 / metadata-updated 290
（import_batch_id 随批变化）/ unchanged 511，编码表重导 matched 290（UPDATE
rowcount=0 由存在性 SELECT 兜底，不误报 missing）。

## 6. 横向约定

- 全表 InnoDB + utf8mb4_unicode_ci（与全库一致）；`hcd_` 前缀隔离研究域；
- 模块自持 DDL + `register_tables()` 挂 `mysql_db.CREATE_TABLES_SQL`
  （照 category_study 机制，沙箱/新库可独立建表）；
- **零跨模块 join**：hcd_* 不 join users/oald_senses——展示名（标注者、
  编辑人）由页面层经 `users_db.list_users` 解析，沙箱库只需本模块表族即可跑全链；
- fail-open：读面失败返回 []/None/安全默认，写面失败 False/None，不抛到页面层。

测试锚：`tests/test_hcd_import.py`（含真 d2 文件哨兵：290/511/键差集 0）、
`tests/test_hcd_db.py`（沙箱库 `web_word_hcd_test` 全链）。
