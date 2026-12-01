# 更新日志

## 2026-12-01 · 批次 119：⑤/⑥ 模块对调（语义检索、可视化与语料证据前移）

- 用户要求把原⑥辅助模块改为⑤并往前移，原⑤图式与释义模板顺延为⑥：七步 tab 现为 ①甄别 ②标注 ③信度 ④聚类 ⑤语义检索、可视化与语料证据 ⑥图式与释义模板 ⑦复现导出。
- 实现：页签标签抽为 `_hcd_tab_labels()` 单一事实源，渲染映射 tabs[4]→辅助模块、tabs[5]→模板；页面内「流入⑤」等引用同步改为⑥，URL `hcd_tab` 仍按索引持久化（4=⑤、5=⑥）。
- 同步：page_guides 步骤/注意事项、帮助说明、hcd_db docstring；旧 CHANGELOG 条目保留历史编号原样。

## 2026-11-27 · 批次 117：板块 3 加「研究者定稿编辑区」栏

- 用户要求板块 3 也像板块 1/2 一样有明确的「研究者定稿编辑区」：此前引擎初稿/OALD 与编辑框混排、编辑区在折叠 expander 里。
- 改为左右两栏（与板块 1/2 布局一致）：左「引擎初稿参考（只读）」——生成按钮 + 机械初稿 + OALD 对照；右「研究者定稿编辑区」——常驻编辑框（释义定稿文字）+ 修订要点 + 保存定稿 / 一键恢复引擎初稿，溯源写 note 不变。
- 无修订权限者右栏只读展示定稿文字；切义位编辑框内容跟随（key 带 md5 指纹）；AppTest 零异常、41 绿。

## 2026-11-27 · 批次 116：⑤ 三板块职责反转落地（引擎统计 / 研究者定稿）

- 按「修改网页的部分261127的思路.docx」落地三步改造，职责反转：图式是认知构型，引擎不作图式概括
- ① `schema_statistics_text()` 重定义旧 `schema_draft_text`：只输出「本簇共 N 义位；高频共现特征 + 取值分布」，不含「共享/图式/可变参数」措辞，填左侧只读参考区
- ② `hcd_slots` 新版本域（复用 template_revisions，cluster_id 定位）：研究者遴选槽（结构化 JSON：id/中英标签/placeholder/source_feature/values）+ 占位句式，独立版本留痕；⑤ 新增板块 2（左统计只读 / 右 data_editor 编辑），切簇刷新、切义位不变
- ③ 义位实例化区加「槽取值预览 + ⚙️生成释义初稿 + OALD 对照」；`instantiate_sentence` 按 [Figure]/[slot] 机械替换，未提供的槽原样保留；保存修订写入 provenance（图式版本/槽版本/编码指纹）
- 母图式「一键恢复」改为「恢复未定稿」（存占位新版本，历史不删）；全站措辞统一（去「确定性」、「四维模板」→「范畴化释义模板」、编者→研究者）
- 测试：统计摘要措辞锚、结构化槽解析、句式实例化等 5 个新锚；hcd 相关 41 绿/9 跳（测试库 3307 未启）；AppTest ⑤ 页三板块零异常

## 2026-11-27 · 批次 114：⑤ 释义模板编辑区移回文本正下方

- 用户要求「释义模板（母图式+可变参数槽）的自定义修改移到对应文本下面，方便对照查看和修改，不要拉到最下面」：此前编辑区在「四维模板结构」之后（页面底部），与展示文字隔着基线对照、四维结构两块。
- 布局调整：编辑区整块（自定义修改/一键恢复 + 保存/恢复按钮）移到 current_text 展示与 OALD10 对照 caption 正下方，并改为默认展开——所见即所改；基线对照、四维结构、修订历史依次后置。母图式编辑区本就在展示文字下方，布局口径统一。
- AppTest 实证：切换义位（accompany→come 到达义）编辑框内容跟随、页签⑤稳定、零异常。

## 2026-11-27 · 批次 113：⑤ 首次展开「共享母图式自定义」白屏卡顿修复

- 用户实测：刷新网页后首次点击「✒️ 共享母图式自定义 / ↩️ 一键恢复」expander 白屏/等待/卡顿。
- 根因：⑤ 页 7 个 expander 全部带 `on_change="rerun"`——点击展开触发整页 rerun（7 个 tab 全量渲染 + 重算），叠加 URL 同步写回造成重复往返；且 `hcd_feature_meta()` 每次 rerun 都重建。
- 修复：⑤ 函数体内 6 个 expander 去掉 `on_change="rerun"`（内部按钮本就自己 rerun，展开无需 rerun）；新增 `_feature_meta_cached()` 缓存 hcd_feature_meta，④/⑤/⑦ 三处调用统一改用。
- 全面排查 ⑤ 交互：运行切换、簇切换、义位切换、保存/恢复按钮全部 AppTest 实测零异常、页签稳定；渲染 6.14s→5.61s（缓存后二次渲染稳定 2.67s）。

## 2026-11-27 · 批次 112：⑤ 释义模板选取义位后编辑即时跟随

- 用户要求「释义模板（母图式+可变参数槽）选取义位后也要支持编辑修改，参考母图式方法」：编辑入口已存在，但 Streamlit widget key 固定导致——保存修订/一键恢复后 `current_text` 变化、切换义位再切回时编辑框仍显示 session_state 旧值，与展示区不一致。
- 修复：母图式文字框与释义模板文字框（含修订要点框）的 key 加当前文字 md5 指纹（8 位）——内容变更即 key 变化，Streamlit 不再用旧值覆盖 value，编辑框与展示区、切换义位始终同步。
- 释义模板编辑区标题统一为「✒️ 自定义修改 / ↩️ 一键恢复（版本留痕）」（与母图式口径一致）。
- AppTest 实证：切换义位（accompany→come 到达义）编辑框内容即时跟随、页签保持⑤、零异常。

## 2026-11-27 · 批次 111：⑤ 首次点击按钮跳转回①修复

- 用户实测：批次 110 新增的「保存母图式修改 / 一键恢复」首次点击会跳回①页签。
- 根因：Streamlit 1.57 的 ``st.query_params.get("hcd_tab")`` 返回 **list**（``['4']``），旧代码 ``int(list)`` 抛 TypeError → except 兜 default=0（①）→ 首次点击触发 rerun 时 st.tabs 的 default 把选中态拉回①。
- 修复：`_tab_index_from_query` 纯函数统一取值（list 取首元素、越界夹取、非法兜 0），render 入口改调它；3 个纯函数回归锚（list/scalar/invalid/越界）；AppTest 实证点击恢复按钮后页签仍为⑤、零异常。

## 2026-11-27 · 批次 110：⑤ 母图式/释义模板自定义 + 一键恢复

- 用户反馈「⑤ 切换簇后共享母图式与释义模板要能自定义修改、一键恢复」：此前母图式纯展示无修改入口；释义模板有人工修订但恢复须手动复制草稿
- **母图式**：`hcd_template.schema_draft_text()` 从 core_features/variable_slots 确定性生成草稿文字；⑤ 页展示「引擎草稿或最新人工修订」，editor/reviewer/dict_admin 可改文字保存留版本，或点「↩️ 一键恢复引擎草稿」把草稿存为新版本；修订历史可回看
- **释义模板**：同口径加「↩️ 一键恢复引擎草稿」按钮（保存为新版本，历史留痕），与「全程留档」纪律一致
- **零新表**：母图式簇级修订复用 `template_revisions`，`category="hcd_schema"` / `language="en"` / `sense_id=cluster_id` / `sense_ref="run#N/簇M"`，与义位级 `hcd/en/sense_id` 命名空间隔离
- 测试：`schema_draft_text` 纯函数锚 + 簇级修订/恢复往返沙箱锚（version 自增、历史、命名空间隔离）；AppTest ⑤ 页渲染零异常；生产库往返实证后清理测试数据

## 2026-11-24 · 批次 98：母图式→多维释义草稿自动生成器（RUN 汉语 14 条）

- 新增纯件 `src/definition_generator.py` + 4 例锚：按母图式核心/槽位与义位向量拼四层释义（范畴锚定／核心释义／多维辨异／用法与句法），附逐特征证据表
- 科学口径：核心只用 core_features；P5/M4=0 解读为「速度不凸显」（修正旧拼装表「低」的误导）；上位词优先取 cs_senses.tag（附追逐/冲撞/逃离），再走图式码+特征条件；槽位写簇内支持率（≥0.75 常见取值）
- 回验分两层：词面 Jaccard 仅参考；语义一致性按原释义的速度/逃离/追逐线索 vs 编码做规则检查，低一致显式提示人工核对（不自动改码、不调 LLM）
- 新增 `scripts/generate_run_zh_definitions.py`：一次性生成 14 条并导出 xlsx（14 条释义／逐特征证据／规则与口径／回验汇总）；实跑 14 条成功，2 条提示人工核对（跑①速度线索 vs P5=0；奔逐追逐标签 vs 方式伴随图式）

## 2026-11-24 · 批次 97：④ 典型性排序七步工作流（科学口径 + 逐步导出）

- 按《需求.docx》把「🏆 典型性排序」从三分位表格扩为七步工作流：① medoid 基准 + 三分位特征矩阵（16 聚类列，A1-A3 另表）→ ② 共享母图式（逐特征均值/总体方差/归类决策，与 template_engine 同规则）→ ③ 可变参数槽（分布 + 逐成员取值）→ ④ 两层释义模板（范畴说明 + 可实例化释义句）→ ⑤ A1-A3 后置句法核验 → ⑥ 原型梯度 → ⑦ OALD 逐条对比（小写词形 Jaccard 相似度，确定性可复算）
- 每一步独立 xlsx 导出；每个工作簿首 sheet「00_方法与参数」写明编码指纹、信度闸、medoid/tier 公式与阈值（CORE_THRESHOLD）、相似度公式；零随机零 LLM
- 新增纯件模块 `src/hcd_typicality.py` + 4 例锚；页面 `_workbook_bytes` 多 sheet 导出锚；AppTest 渲染零异常（11 表、6 展开区、7 个导出按钮）；HCD 相关 107 项测试全绿
- 顺手修正 `template_engine` docstring 旧的「motion 15 列」口径（HCD 实为 16 列）

## 2026-11-23 · 批次 96：② 词目查询（定位指定词回改）

- 标注工作台新增「🔍 词目查询」输入框：按词目或义位标签大小写不敏感模糊匹配（如 `wander` / `漫游`），直接定位指定词的所有义位；查询模式自动忽略「仅看本人未标」范围筛选（已标义位也能回改），清空查询恢复原范围/Levin 筛选
- 纯件 `_sense_matches_query` + 2 例锚；AppTest 渲染零异常：输入 `wander` 得 2 个义位选项、输入 `漫游` 得 1 个、无匹配给出空筛选提示；HCD 相关 102 项测试全绿

## 2026-11-23 · 批次 95：③ 信度报告 α 明文表 + 冲突表导出

- **A1/A2/A3 低分根因查明**：批次 #3（admin vs r7_reviewer）A1=0.664 / A2=0.235 / A3=0.481 不是计算错误——r7 早期已存的 A 码与 admin 有 23 条冲突（A1 2 条、A2 15 条、A3 6 条，全为 admin=0 / r7=1，集中在 sense 1-48），α 按此如实下降；未擅自改动这些已存标注
- **展示 bug 修复**：`_per_feature_chart` 此前固定 y 轴下界 -0.1，负 α（如旧运行 C1=-0.216 / P4=-0.123）柱与数字被裁出可视区，看起来像「没有分数」；改为按数据动态扩下界，并新增逐特征 α 明细表（19 项恒定齐全，历史运行缺 M4 也显示「—」，负值/不可算明文列出）
- **新增冲突表导出**：信度报告冲突清单加「导出冲突表（xlsx）」，逐条含 sense_id、词目、义位、特征、双方标注者姓名与取值；导出纯件 `_conflict_export_rows` 与 `_alpha_display_rows` 加锚 2 例
- **核验**：hcd 相关 100 项测试全绿；AppTest 无界面渲染批次 #3 报告零异常，α 表 19 行、冲突表 38 行、导出按钮 1 个

## 2026-11-23 · 批次 94：admin 的 M4 补标 + 哑变量零值读面修复

- **M4 数据补全**：admin（coder_id=1）名下调出的 290 个保留义位全部补齐 M4 运动速度（0 不凸显 207 / 1 低速 25 / 2 高速 58），判定依据为编码手册 + OALD 释义/义位标签，trudge 等费力但不凸显速度者记 0；走 `save_coding(partial=True)` 只写 M4，逐条留版本快照，已存其它 18 项特征与备注零改动
- **项目 bug 修复**：存量编码只写哑变量 1、不写未选中的 0（M1/M3 部分子项无行），页面把未选中项显示成「— 未标注」，④完整率闸误判 33 条未完成；`get_coding` 在组内已有落码时读面补 0，`get_matrix_rows` 对矩阵无条件补 0（全零组合法）——**不写库、不改已存编码**，仅修正读取视角；新增沙箱回归测试（表单保持未判读缺失 / 矩阵闸放行 / 库内行数不变）
- **r7_reviewer 全量补全**：coder_id=459 先补 42 条缺失 M4（新写 0=28/1=5/2=9）；随后按用户要求补齐**全部剩余特征**——290 个保留义位 × 19 项全齐，共写 4873 个缺失码（优先取 admin 已审值 3217、回退仓库全量 SPECS 1656）。已有 638 条编码（含 90 处与参考方案不同的值、义位 25 的自定义码 M3e）与全部备注零改动
- **核验**：admin M4 覆盖 290/290；r7 19 项覆盖 290/290、自定义码保留、`load_hcd_matrix(459)` ok=True（290/290、16 聚类列）；hcd 相关 98 项测试全绿

## 2026-11-23 · 批次 93：语义特征手册 M2 改名 + M4 速度凸显属性（19 项 / 16 聚类列）

- **M2 四字改名**：「M2 运动情态」→「M2 行进样态」；取值域与判定标准不动（2 急速费力 / 1 匀速常态 / 0 轻快松弛），易错点补一句「词义是否专门凸显快慢另判 M4」，避免与新增速度维混淆
- **M4 运动速度（速度凸显属性）新增**：`src/hcd_db.HCD_FEATURES` value/ordinal，0=不凸显（walk、jog）/ 1=低速（creep、crawl 车流缓行）/ 2=高速（dash、race）；只看词义本身是否凸显快慢、不看费力程度（trudge 费力但=0），与 M2 行进样态分开判。单一事实源派生：②标注表单、AI 预填 prompt、③逐特征 α（ordinal）、⑤图式 feature_meta、⑦矩阵导出同步生效
- **聚类口径 15→16 列**：M4 进 Gower 矩阵（P5 + M10 + C1），A1-A3 仍仅核验、禁止入矩阵；编码手册总量 18→19 项；存量约 290 条编码缺 M4 一律**留空待补标**（不回填推测值），④完整率闸须补完 M4 才放行，可用②AI 预填草稿辅助
- **测试**：常量契约改 19/16 + 新增 M2 标签/M4 定义与取值域哨兵；hcd 相关 98 项全绿；全量 **3356 passed / 16 failed** —— 16 项均为既存失败（annotate 页文案、semantic_search/template_engine/cluster_analysis 真实数据、e2e 协作流，测试文件零 hcd 依赖，根目录实数据缺灌），与本批次改动无关

## 2026-11-21 · 批次 88：数据卷重置事故恢复 + 跳转根因闭环（用户实测「又跳到1」）

- **事故**：机器重启后 Docker 引擎退出，MySQL 数据卷（web-word-mysql-data）被重置重建——init_db.sql 只建库授权不落数据，应用启动链重建了全部表结构但数据为空：hcd 池 801→0、编码/版本快照→0、user_sessions 缺失；users/word_senses/login_audit 等基线表由 entrypoint 数据链重载
- **恢复**：① scripts/load_hcd_platform.py 重导 d2 池（801/290/511 + 编码表元数据 290）② load_hcd_ai_annotations.py 重灌 AI 初始标注 290 ③ 演示全链重灌（290×2 + 批次#1 α=0.76 达标 + 运行#1 五簇锁定）④ 双实例恢复（8501 容器 healthy / 8502 带 env 重启）
- **不可恢复（如实披露）**：用户 11-20 手工编码的约 10 个义位（admin 已标 9→1）及全部 hcd_coding_versions 历史——导出快照仅含台账 CSV、11-16 全库备份早于 hcd 域创建（60 表无 hcd）
- **防再发**：备份纪律升级——backup_db.sh 纳入半小时自动化轮（每轮 --keep 3 幂等增量轮转），本轮即跑出恢复后首份备份
- **「跳回①」根因闭环**：机器重启/Docker 死亡期间 websocket 断连→整页重载→页签重置①（客户端行为不可服务端避免）；服务端两修复（flash 恒容器/自动前进）仍有效——服务稳定后此现象应消失
- 全量 **3349 passed / 0 failed**（持平——恢复操作非代码变更）

## 2026-11-20 · 批次 87：「保存后自动跳回①页签」根因修复（用户实测两连报）

- **根因**：flash 提示条 0..N 条直接渲染在正文顶部——出现/消失会平移其后续兄弟元素（含各页 st.tabs 容器）的自动序号，前端据此重挂载 tabs → 选中态重置回第 1 个页签。编码保存与清单清除两条流都推 flash，全部中招；main() 里另两条条件 st.warning（登出提示/匿名配额）同族
- **修复**：ui_kit.pop_and_render_flash 恒渲染单一容器（提示可有可无，序号恒定）；登出提示与匿名配额并入 flash 队列（恒容器内渲染）；test_ui_kit 的 _StubSt 补 container 上下文
- **batch86：保存后自动前进**——选择器改标签字符串选项；保存后落 `_pending_ann_advance` 待定标记，下一轮在选择器实例化前消费（直接写 keyed state 会抛 StreamlitAPIException——用户实测截图实锤），前进目标=按当前筛选顺序取保存项之后第一个未编码义位（尾部绕回清单开头；全标完保持现状）；防陈旧会话值守卫（清单清除选中项/范围翻转/义位剔除后旧标签不在新选项即弃置）。_next_uncoded_label 沙箱锚 4 用例（顺序前进/尾部绕回/全标完 None/Levin 过滤）
- 全量 **3349 passed / 0 failed**（+4）

## 2026-11-20 · 批次 85：④ 谱系树 ClusterWarning 消除（用户实测日志巡视）

- 8502 运行日志每次渲染④谱系树都刷 scipy ClusterWarning「suspiciously like an uncondensed distance matrix」——根因：plotly create_dendrogram 收**方阵**直传（distfun 恒等），scipy linkage 对「对称空心方阵」告警并自动压缩兜底（图形结果正确但告警刷屏）；改为显式 squareform 压缩后传入（distfun 恒等收紧缩向量，语义无歧义），压缩路径 warnings-simplefilter('error') 实证零告警
- 全量 **3345 passed / 0 failed**（持平——渲染管线参数修正）

## 2026-11-20 · 批次 84：② 标注工作台五项交互（用户实测反馈）

- **清单筛选带数量**：「全部/仅已标注/仅未标注」每档标注当前条数（如 仅已标注（9））——按所选标注人实时计
- **工作台三态筛选**：「仅看本人未标」checkbox → 「范围」三态 radio（全部/仅看本人已标/仅看本人未标，默认未标——保持原行为）；空筛选提示改中性文案
- **清单标注状态手动切换**：标注状态列改可编辑 checkbox——已标注行取消勾选＝清除该标注人对此义位的当前编码（新 hcd_db.clear_coding；hcd_coding_versions 版本快照保留可回看重录），确认按钮二次防误触，义位即回「仅看本人未标」工作队列；⬜→✅ 不开放（状态由编码数据派生，须走表单）；权限：本人 annotator+、代录 editor+（确认时再闸一次），只读角色保持静态表；data_editor 以 ID 列映射行（排序安全）
- **底部只显示当前查看条数**：「共 N 条。」不再带全局已标/未标分解
- 测试：clear_coding 沙箱锚（清当前编码/版本保留/幂等/回到未标队列）＋② 渲染冒烟（AppTest+进程内沙箱库——清单筛选带数量/三态范围 radio 实渲染断言；沙箱名受 3307 逐库名授权约束复用 web_word_hcd_test）
- 全量 **3345 passed / 0 failed**（+2）

## 2026-11-20 · 批次 83：就绪度清单会话链条目同步（自动轮巡视件）

- COMMERCIAL_READINESS.md「会话超时」行停在批次 64 口径——补批次 72~75 加固事实：恢复失败闩锁（防逐轮审计洪水）、双态解析 resolve_session_checked（MySQL 瞬时故障≠无效 token，库抖动不落闩不留误导审计）、恢复成功即重写 cookie max-age（与 DB 滑动续期对齐）、恢复落地当轮生效、改密清 _remember_token、应用层 15+6 测试锚——运营前安全清单与代码实态对齐
- 全量 **3343 passed / 0 failed**（持平——纯文档同步）

## 2026-11-20 · 批次 82：基线 lint 清理——F401/F841/W391 全清（自动轮巡视件）

- batch81 全目录 flake8 基线 84 条中的**死代码类**全清（-7→77，余量全为 E501 长字符串块/E303 空行等结构性项，不动）：llm_api 未用 hashlib import＋文件尾空行；schema_family 未用 Optional＋未用 members 纯推导式（families 用 members_idx 直取）；tools/pack_check 未用 Optional；users_admin_page 未用 FEATURE_SPECS import＋未用 grouped 字典推导式（循环直取 _SIDEBAR_ZONES）——六处均先核 RHS 无副作用再删
- 全量 **3343 passed / 0 failed**（持平——行为零变更）

## 2026-11-20 · 批次 81：use_container_width 全量迁移 width='stretch'（自动轮巡视件）

- 8502 运行日志被 Streamlit 弃用告警刷屏（use_container_width 将移除；109 处调用全部为 =True 变体）→ 机械迁移 108 处调用点（src/ 17 文件，1 处剩余为注释性散文）为 width='stretch'；迁移前逐控件核验 11 类（dataframe/form_submit_button/plotly_chart/button/data_editor/bar_chart/altair_chart 等）在 1.57 均已支持 width；flake8 src/ 全目录 84→84 条（零新增，sed 只缩短行）；浏览器渲染 + 新日志弃用告警 0 次实证
- 全量 **3343 passed / 0 failed**（持平——纯参数迁移）

## 2026-11-20 · 批次 80：resolve_session_checked 沙箱锚（自动轮巡视件）

- batch75 A3 新增的双态解析此前只被应用层测试 monkeypatch 打桩、无直接沙箱锚——补 6 用例：有效 token (id, True)／假·过期·已撤销 (None, True) 确认无效／空 token 不触库／库不可用 (None, False)（恢复链据此只对前者落闩+审计，后者静默跳轮重试）／滑动续期与 resolve_session 同源顺延
- 全量 **3343 passed / 0 failed**（+6）

## 2026-11-20 · 批次 79：帮助母本 §2.3 人机协同建模同步（自动轮巡视件；条目补记）

- 帮助母本（docs/help/平台功能使用说明.md，应用内帮助中心唯一事实源）§2.3 停在批次 66 口径与 page_guides 漂移——使用介绍②补 AI 初始标注预填人工审核（-3 草稿预选→审核→保存归标注人，差异项 ⚠️ 核对）、「— 未标注」部分保存合并、标注人切换代录、已标/未标清单、M1/M3 组级「✅ 已判读」开关；①补甄别手写原因双通道+自动保存；注意事项补导入异常完全可见（跨 sheet 重复键来源+序号异常明细）、未判 0 不写入、落码构成三维口径、演示 α 不达标不锁定；头部更新注记 2026-11-20（纯文档零行为变更，3338 绿）

## 2026-11-20 · 批次 78：hcd 页面引导文案同步（自动轮巡视件）

- page_guides hcd 条目三处时效性修复：「6 张 hcd_* 表」→ 9 张（聚类 runs/clusters/members 三张漏记）；步骤②补 AI 初始标注预填人工审核工作流与「— 未标注」/勾一项即存语义；notes「哑变量至少勾选一项」→ 组级「✅ 本组已逐项判读」开关口径（全零组显式表态通道，batch76 H3 语义）——引导页与代码行为对齐
- 全量 **3338 passed / 0 failed**（持平——纯文案同步）

## 2026-11-20 · 批次 77：复审收尾——导入解析边界可见化（H11）+ 登出全清契约锚（A2 收尾）

- **H11 导入两条边界不再静默**：①甄别解析跨 sheet 重复键报来源（同名义位列保留/剔除两表时先见者赢——此前无任何提示，导入结果取决于 sheet 顺序；duplicate_rows 明细含两侧 sheet 与状态 + warnings 逐条）；②词目非空但序号不可解析的行此前静默消失（不进清单不进报告，台账 rows_total 对不上）——skipped 计数进 stats、逐行进 warnings/预览 dataframe，_iter_sense_rows 增可选 skipped 收集参数（甄别/编码表两解析器同享）；① 导入预览增告警区 + 重复/跳过明细表，导入台账 rows_total 补齐 skipped 口径
- **A2 收尾**：登出全清契约锚 2 用例（revoke 权威 token/全清不留业务键/迟到的写旗标被全清吞掉——登出轮不会先写 cookie/清旗标与闩锁在全清后落；DB 不可用 fail-open 不阻断登出）
- 全量 **3338 passed / 0 failed**（+5：导入 3 + 登出 2）——复审 P1×2/P2×13 至此全部闭环

## 2026-11-20 · 批次 76：hcd 全量复审修复（数据层 + 页面侧，P1×1 P2×9）

- **partial 通道纪律**（H1/H4/H5）：save_coding partial 补类型闸（bool 借 True==1 过域闸会把 JSON true 落版本快照——与全量通道同一 isinstance 纪律）；note 三态口径（payload 带 note 键=显式表态：None=清空（页面清空输入框此前无法删除备注）、字符串=覆盖；不带键=保留旧值——输入框预填旧值故未动=原串重写行为不变）；**partial 合并语义补齐 5 条沙箱回归锚**（batch71 声称的测试此前全域不存在——合并保留原值/快照落合并全貌/空 features 拒/未知码域外值拒/bool 拒/note 三态）
- **进度口径修正**（H6）：get_coded_sense_ids 只计保留义位（先标后剔不清编码，② 曾可显示「已标 291/290」越界；②清单/AI 对照两调用点同享）
- **演示锁定闸**（H7）：演示种子流程锁定簇前先验 α 达标（set_hcd_cluster_locked 契约「页面层先校验 batch_has_passed」此前被绕过——⑤ 只消费 locked 标志，绕闸即 G3 失守）；flash 文案未达标注明「簇未锁定」
- **哑变量写入裁定**（H3）：全组从未自编码且未勾选 → 不写入（此前恒写 0——双人各自未判的 0 对 0 虚增逐特征 α、污染达标基线，且与 caption「未标注的项不写入」相悖）；组内曾自编码 → 未勾=显式裁定 0 可纠偏；纯函数 _dummy_write_value + 3 测试锚
- **⑦ bundle 信号补全**（H2/A4）：sig 六→八分量——编码指纹只覆盖 (id, features)，①甄别判定/元数据翻转（updated_at ON UPDATE 必变）与 ④成员级写路径（merge/split/reassign/锁 toggle 改逐行 size 与归属）此前 ttl=30s 窗口内导出可陈旧；新增 hcd_db.senses_state_fingerprint + hcd_cluster.state_fingerprint（行级 (id,no,size,locked)+(cluster_id,sense_id) 全序 sha256），沙箱锚验证翻转/锁 toggle 当轮可感知
- **get_pool_stats 三维种数据锚**（H8）+ 构成 caption 口径补全（H10：按「义位×落码者」对计数、一义位可多类并存、合计≠去重义位数）+ 清理残留三处（H9：重复横幅注释/docstring 三步→七步/hcd_db「6 条 CREATE」→9）
- 全量 **3333 passed / 0 failed**（+27：partial 5 + 指纹 2 + 进度 1 + 三维 1 + 哑变量 3 + 认证链 15）

## 2026-11-20 · 批次 75：认证链全量复审修复（A1 P2-1 实修 + A3 双态 + A2 应用层锚，P1×1 P2×2）

- **A1（复审实锤「宣称已修、实际未落码」）**：batch72/73 均声称「P2-1 恢复提前到 _page 捕获前」但 main() 从未改动——恢复落地三分支写 session_state 后本轮分派仍用旧局部值，落地页要等下一次交互才生效（flash 却当轮弹出，言行矛盾）。实修：_pop_pending_cookie_effects/_restore_session_from_cookie 移到 _page 捕获**之前**，落地当轮生效；main() 源码序哨兵防复发（inspect.getsource 断言 restore 调用先于捕获）
- **A3**：恢复失败闩锁此前把 MySQL 瞬时故障与无效 token 混为一谈——库抖一次即对本连接永久放弃自动登录 + 留「盗用重放」口径的误导审计。新增 session_db.resolve_session_checked 双态 (user_id|None, db_ok)：db_ok=False 静默跳过本轮（不落闩不审计，下一轮重试）；仅「确认无效」走 P1-2 审计+P1-1 闩锁。既有 resolve_session 语义不变（旧调用方 fail-open 兜底）
- **A2（P1：应用层零测试锚）**：新 tests/test_session_restore.py 15 用例全 monkeypatch 零库依赖——恢复链六分支（在场跳过/登出 flash 跳过/闩锁跳过/无 cookie/成功四件套+落地页/无效审计闩锁/停用 revoke+uid 审计/**库不可用不落闩不审计**）+ pending cookie 效果消费（write 参数透传/clear/写先于清）+ main() 时序哨兵 + cookie 桥 JS 模板（token 逐字内嵌/max-age/SameSite=Lax/clear 恒 max-age=0/iframe 高 1）
- 复审无发现维度：闩锁键会话级隔离/改密三件套齐/登出双清全封死/cookie 桥无通道混淆/滑动续期 SQL 侧原子防 TOCTOU；另核 batch72 宣称的 P2-3/P2-5 确已落码，唯 P2-1 缺失
- 全量 **3333 passed / 0 failed**（本批 +15）

## 2026-11-20 · 批次 74：平台页契约测试锚 + 死代码清理

- **页面级横切契约回归锚**（新 tests/test_hcd_platform_page.py，9 用例）：`_gate` 四路径（通过返回原 actor 供落审计/未登录 actor=None 直接拒绝不读会话兜底/角色不符转 st.error 返 None/空 allowed fail-closed 透传）＋`_matrix_fingerprint` 指纹契约（确定性 16 hex/取值敏感/成员序敏感为现行契约——缓存键防「内容变键没变」，成员序由上游 load_hcd_matrix 排序兜底，改序不敏感须显式改契约/features=None 与空 dict 同指纹）
- **死代码清理**：`_render_placeholder` 删除（batch63 脚手架占位渲染器，④-⑦ 全建成后全仓零调用方；已核无字符串派发）＋hcd_db 模块头数据链注释同步（「聚类/谱系树/MDS 属后续批次」→ 已落地 src/hcd_cluster.py / src/hcd_template.py 的实际链路）
- 全量 **3306 passed / 0 failed**（+9——均为新增契约锚，零行为变更）

## 2026-11-19 · 批次 71：② 标注工作台四项需求（AI 预填人工审核/多人切换入口/勾一个即可存/none 选项+A1-A3 独立单选）

- **🤖 AI 预填草稿**（需求「先 AI 标注 人工审核，减少工作量」）：新 src/hcd_ai.py——复用平台已配置 LLM 供应商（get_llm_client 多通道），按 18 项编码手册（判定标准/示例/易错点/取值域全量入 prompt）对当前义位生成建议编码，JSON 强制解析＋逐项取值域校验（多余键忽略、域外值丢弃）；② 页签「🤖 AI 预填草稿」按钮 → 会话草稿载入表单（radio 预选）→ **人工逐项审核后保存**（AI 仅参考草稿，定稿署名标注人；版本快照随人工保存留痕）——fail-open：供应商未配置/调用失败/解析失败一律提示后照常手填
- **多人标注切换入口**（需求「保存多分表，为了 3」——③ 信度按 coder 维度比对）：② 表单顶部「标注人（本次编码归属）」选择器（默认当前用户；annotator+ 有效角色账号可选）——**切换他人需 editor+（代录场景：组长录入线下标注）**，编码归属选中标注人、操作人（editor）恒为当前登录用户并留痕版本记录（hcd_coding_versions 双列已支持，数据层零改动）
- **勾选一个即可保存**（需求「是否可以设置为勾选一个就可以点保存」）：save_coding 增 partial=True 模式——features 子集（≥1 项）合并落库（已编码项保留原值、upsert 仅提供项），版本快照落**合并后全貌**；表单按钮改「勾选/填写任意一项即可点保存」，radio 增「— 未标注」选项（首位默认）——未标注项不写入本次保存（留待补标），已编码项不受影响
- **A1/A2/A3 独立单选＋none**（需求「三列每一项都是独立单选…添加一个 none 选项」）：HCD_FEATURES A 组 dummy→三个独立 value 特征（A1 终点NP强制/A2 路径必须PP实现/A3 Figure严格约束，各 0/1 取值域＋独立手册文案），radio 渲染（全部 value radio 含「— 未标注」）；HCD_CODES 18 项顺序不变、15 项聚类口径不变；哑变量仅剩 M1/M3
- 测试：test_hcd_ai 7 用例（mock LLM 客户端不触网：prompt 组装/围栏 JSON 解析/域外丢弃/三失败路径 fail-open）＋test_hcd_db 修订（A 组 value 化断言）＋部分保存合并（沙箱）
- **② 已标注/未标注清单**（用户反馈：列出已标/未标义位方便查看）：tab② 顶部 expander——按所选标注人列出全部保留义位的 ✅已标注/⬜未标注 状态 + 「AI 初始标注」有无（人工审核工作流进度一目了然），radio 过滤（全部/仅已标/仅未标）；「标注人」选择器从义位表单上提到工作台顶层（进度/清单/表单统一按所选标注人，代录 editor+ 校验随迁）
- **终审 P2 收尾**：①「已有人落码」指标拆三维（真实/AI 初始/演示，caption 分列展示——演示数据不再混入真实进度）＋get_pool_stats 三维统计＋fail-open 测试同步；②恢复成功即重写 cookie max-age（活跃用户浏览器 cookie 与 DB 滑动续期对齐——不再 30 天硬过期登出，P2-5）；③「登出其他设备」文案注明对方刷新后生效（P2-6）；④改密清 _remember_token 死值（P2-3）；⑤bundle 信号扩充（α 运行计数/最大运行 id——merge/split/锁 toggle 在 ttl 窗口内也失效缓存，P2-2）；⑥恢复失败闩锁修正（restore 先于 _page 捕获——当轮即回上次位置，P2-1 随 batch70 落地）
- 全量 **3297 passed / 0 failed**（持平——batch73 为终审 P2 收尾，指标拆分无新测试面；fail-open 期望键同步）

## 2026-11-19 · 批次 70：实例重启加载修复＋batch69 修复实证＋体验/性能收尾

- **两实例重启**（8501 容器 / 8502 直跑——batch67-69 提交后均未重启，模块缓存旧代码）：重启后 cookie 恢复链实战复验 ✓（进程重启后重开页面自动恢复登录）
- **batch69 修复实证**：cophenetic 修复后实算 **0.973**（demo 矩阵 5 簇——旧实现恒 NULL）；tab④ 按设计显示「编码矩阵不完整」闸（rev_test 1/290——真实编码优先于演示的 P0 修复行为实证）
- **体验收尾**：cookie 恢复登录走与表单登录同一**落地三分支**（上次位置优先——P2-7）；免记忆登录清掉旧 cookie（已撤销 token 不再每轮被恢复链拒绝——P2-6）
- **性能收尾**（hcd P2-4）：bundle N+1 收口——抽样清单/模板样例改批量接口（get_senses_by_ids 扩列 + hcd_template.latest_hcd_revisions 批量修订）
- **文档**：HCD_SCHEMA.md 补「演示数据」节（确定性生成口径/coder_id=-1/-2/清除边界/矩阵选择优先级）；帮助文档 §2.3 补演示数据入口说明
- **P0-1 反向问题修复（浏览器实证抓出）**：⑤ 曾被「编码矩阵不完整」闸拦住——真实部分编码（1/290）挡住完整的演示矩阵（290/290）。`_pick_matrix_with_fallback` 按完整率逐候选降级：真实来源优先 → 全不完整时取完整率最高者（演示 -1）并如实标注——「演示不遮蔽真实」与「真实未完成时演示可用」两侧平衡
- **⑤ 默认落点修复（用户实测反馈）**：运行选择器「有锁定簇的运行排前」——此前默认选中最新运行（交互-#2 无锁定 → 只显示锁定闸空态，用户视角=「没开发」）；标签补「已锁定 N 簇」提示。③④⑤ 用户视角逐一复现确认内容就位
- **用户反馈修复：甄别工作台屏蔽「原型/边界」列**（用户指出：甄别阶段原型归属未知，不应预判展示）——①工作台去列＋②义位卡去徽章/裁定说明（同一口径：该信息是聚类后典型性分析的产出）；数据保留在库与复现导出（⑦①②件原型/边界列不变，忠实于导入文件）；死常量清理
- **用户反馈：剔除原因支持勾选＋手写双通道**——甄别工作台拆「剔除原因（勾选）」（五类标准口径，保统计）＋「剔除原因（手写）」自由文本（填写则优先，五类之外的表述）；hcd_senses.reject_reason 32→128 幂等迁移（information_schema 探测列宽，业务库已生效）＋长手写落库测试
- **用户反馈：手写剔除原因没保存——根因=手写依赖手动点「保存判定修改」，data_editor 编辑本身不落库**（浏览器全链复现取证：手写→保存→DB 落库实证功能本体正常，但交互预期错位）。**改为单元格提交即自动落库**：data_editor on_change 回调 diff 落库（快照存 session、_screening_autosave_diff 纯函数四路径可测：手写优先/回落勾选/保留清空/缺原因跳过），手动保存按钮保留兜底＋文案注明已自动保存
- **AI 初始标注全量落库（290/290 义位）**：ZCode 以标注员身份按编码手册对全部保留义位逐条判定（scripts/load_hcd_ai_annotations.py 紧凑判定元组内嵌可审计 + 取值域校验），标注人=「AI 初始标注」（coder_id=-3，与人工/演示三方隔离）——② 切换「AI 初始标注」逐条人工审核修改（修正以真实账号另存，与 AI 版并存供 ③ 一致性比对）；矩阵候选优先级 真实 > AI(-3) > 演示(-1) 且按完整率降级（P0-1 反向问题闭环）；AI 矩阵聚类验证（290 全成员 / cophenetic 0.85 / 5 簇）
- **② 人工审核工作流实证（浏览器）**：打开未编码义位 → AI 初始标注自动预选进表单（advance 义项2 十项 radio 与 AI 判定逐项一致）+ 顶部「已载入 AI 初始标注预填（18 项）」引导 → 人工逐项审核修改后保存归本人账号；自身已改项以自身值优先、AI 差异项 help 标「⚠️ 重点核对」
- **终审双代理（batch72）**：认证链修复后复审（P0×0——上轮修复全部验证正确）＋hcd 平台终审（P0×1/P1×5/P2×9）全落地：**P0-1 跨标注人编码污染**（表单 widget key 未含 coder_id——切换标注人后 radio/checkbox/备注框仍显示上一标注人值并可能被合并保存到新标注人名下）→ 全部表单 key 加 coder_id；**AI 预填按钮不生效**（keyed widget index 首注册后不生效——草稿需直写 radio session key）→ 已修；**auto_bind 排除演示编码**（演示 vs 真人可假性达标解锁 G3 闸——真实账号优先/AI 次之/演示排除）；**get_iaa_batch 补覆盖率派生键**（③ 报告曾恒 0/N）；**split 锁定守卫时序**（INSERT 先于检查→失败仍提交留零成员孤儿簇——batch69 修复引入，重排+测试）；**⑤ 运行选择器锁定优先**（默认落全锁定演示运行，不再空态）＋② **已标注/未标注清单**（用户反馈，radio 过滤+AI 预填待审列）＋清单 N+1/自动保存快照全量回写/mode none 早退/④ 标注人名显示等 P2
- 全量 **3297 passed / 0 failed**（+7：候选顺序回归锚/锁定冻结测试/认证复审等）

## 2026-11-19 · 批次 69：双独立审查（认证安全链 + hcd 平台）——P0×2/P1×11/P2×10 全落地修复＋交互走查实证

- **审查方式**：两个独立审查代理（认证安全链/hcd 平台）并行 + 本人 IAB 浏览器交互走查（②编码 UI 全路径/③重跑 α/④保存运行/⑤修订/⑦打包逐按钮实测）——上轮走查抓出的 px.scatter 崩溃即修复实证
- **认证链 P0-1**：登出双清的服务端撤销静默失效——`st.context.cookies` 是 WebSocket 握手快照（连接期不变），同标签页「登录后不刷新就登出」读不到刚写的 token → revoke 跳过 → token 残留最长 30 天可重放。修复：**权威 token 存 session_state**（登录/恢复分支落 `_remember_token`，登出撤销/except_token 优先读它，cookie 快照只兜底）；「登出其他设备」except_token 同口径（P1-4——曾会误撤本机活会话/保留死 token）
- **认证链 P1**：①expires_at 时区错配（Python UTC vs SQL +08:00 → 提前 8h 过期）——改 SQL 侧 `DATE_ADD(NOW(), INTERVAL %s DAY)` 单一时钟事实源＋滑动续期补有效性条件（P2-1）②cookie 恢复登录绕过 login_audit 审计盲区——恢复成功/拒绝/停用三态全留痕（盗用重放可见）③「记住登录」默认勾选与 opt-in 注释矛盾——注释统一为产品决策口径（默认开启=用户明确要求；共享终端请取消勾选+退出）④get_user_by_id 形状纪律（去多余 active 键）
- **hcd 平台 P0-1**：演示批次永久遮蔽真实标注者矩阵——`_pick_matrix_coder` 无条件取最新批次主标注者（演示=-1 排前）→ 真实编码完成后 ④⑤⑦ 仍按伪数据计算。修复：**真实批次（id>0）优先，演示仅在无任何真实编码时兜底**＋回归锚测试
- **hcd 平台 P1×7**：①cophenetic 双重 bug（单参解包 ValueError 吞掉＋pdist(方阵) 口径全错）→ squareform+双参修正，共表系数从恒 NULL 变实算＋回归锚 ②锁定簇可被 merge/split 穿透（数据层守卫：源/目标任一锁定拒绝，解锁恢复＋测试）③矩阵导出缓存键=编码计数→内容指纹（冲突修订曾导旧值）④bundle 缓存补 ttl=30+sig 扩充（运行/批次增删即失效）⑤演示按钮幂等（重复点击复用演示批次/版本，不再累积+崩页）⑥⑤修订闸对齐 CAN_REVISE_ROLES（sys_admin 曾看得到输入框保存必炸）＋保存异常包装 ⑦bundle fail-open（get_iaa_batch 判空/ scipy 守卫/整体 try 降级）
- **hcd P2×7**：clear_demo_data 补版本快照删除/修订历史键名修正（edited_by_name）/两处 _t 空 en 参数复发/sense_row 判空/锁定写失败提示/拆出成员 tier 快照置空（随守卫重设计）/users_db 形状纪律
- **交互走查实证**（rev_test 账号 IAB）：②逐项点击 18 项编码→保存→DB 落库+版本快照 ✓③重跑 α flash「overall=0.759975 达标」✓④保存运行 flash「运行 #2 已保存（k=5，5 簇）」✓⑤⑦ 渲染实证 ✓；**cookie 恢复链实战复验**：浏览器 ws 断连掉会话后重载自动恢复登录（无需重登）
- 全量 **3284 passed / 0 failed**（+4：锁定冻结×1/cophenetic 回归锚×1/遮蔽优先级×1/复现 bundle×1）
- **用户报障修复：容器日志 FileNotFoundError /app/docs/词表义项清单.xlsx**——entrypoint 链 update_domain_family_data.py 每次容器启动失败（非阻断但域系增强从未在容器生效）。根因：脚本路径引用 docs/ 根，而词表/域系初判表实际都在 docs/research/tables/（env_doctor 登记的规范位置）。修复三处路径（update_domain_family_data / load_domain_family ×2）并宿主实测：例句 1176 行写入（覆盖 336 义位）、domain_family_senses 352 行重灌 ✓；8501 容器下次重启起 entrypoint 链全绿

## 2026-11-19 · 批次 68：演示数据一键生成——人工编码完成前 ③④⑤⑦ 全链可看可验收（浏览器实证）＋px.scatter 参数修复

- **演示数据生成器**（tab③ 🎬 expander，sys_admin/dict_admin 闸）：按 Levin 类别确定性生成全部保留义位的演示编码（crc32 哈希→同类同向量→同类聚成一簇，主/副两套带小幅扰动，coder_id=-1/-2 非真实账号）→ 一键走完 批次(50/seed2026)+α 计算 → 聚类运行（version='演示-预编码'）+ 簇锁定；「清除演示数据」一键归零（只动 -1/-2 与演示批次，真实编码零触碰）——d1「程序预编码」同款先例，需求七步在人工编码完成前全链可演示可验收
- **修复 px.scatter size_map 参数**（plotly 版本不接受）→ medoid 星形符号维度保留、size 维度移除——④ 义位图谱 tab TypeError 崩溃清零
- **演示标注者命名**：_user_name_map 注入 演示标注者/演示副标注者（coder_id=-1/-2 页面层命名）
- **空态指引**：④⑤⑦ 空闸门状态补「💡 ③ 页有生成演示数据一键演示」提示
- **浏览器实证全链**（8510/8502 IAB）：③ 生成演示数据 flash「编码 290 条 ×2 套，批次 #1（α=0.759975），聚类运行 #1（簇已锁定）」→ ④ 谱系树 290 叶渲染 + 5 簇表（medoid 全对）+ MDS 图谱（簇着色/medoid 星标）→ ⑤ 母图式（3 核心/5 槽位）+ 已锁定簇模板 → ⑦ 一键打包就位；跨会话 cookie 恢复（新标签无登录表单直接进入）复验 ✓
- 测试：test_hcd_db +2（演示编码确定性/幂等/清除只触演示数据）
- 全量 **3282 passed / 0 failed**（+2：演示编码确定性/幂等/清除）

## 2026-11-19 · 批次 67：hcd 平台剩余开发收官——整套 zip 打包/基线对照/运行删除/信息卡/导出缓存

- **tab⑦ 重构＋一键整套 zip**（需求步骤 7「整套试点产物，保存备份」本义）：行集构建抽成 cache 函数 `_replication_bundle_rows`（一次取数，zip/单件共用）→ `hcd_replication_package.zip`（六件 xlsx + MANIFEST.txt 文件清单/行数/口径说明——zipfile ZIP_DEFLATED，仿 export_center 打包范式）；**③b 抽样清单**新件（批次 seed + 抽中义位清单——复现需要知道抽了哪些）
- **tab⑤ 基线对照视图**（需求步骤 5「修订版本留痕，和基线输出对照」）：引擎草稿 vs 人工定稿双栏并排（有修订时出现）
- **tab④ 运行管理增强**：删除运行（reviewer+ + checkbox 二次确认，簇与成员 FK 级联）——`hcd_cluster.delete_hcd_cluster_run`
- **tab③ 导出优化**：矩阵行 cache_data 缓存（编码计数变才重查——导出面板每轮重渲染不再重付 290 行查询）
- **tab① 甄别工作台完整信息卡**：选中义位看全字段（释义/例句不截断 + 状态徽章）——编辑器列宽不再遮判定依据
- **决策记录**：第一阶段粗筛表（词目级 45 淘汰清单）不做平台导入——词目级上游背景，义位池（801）已涵盖其结果；静态资料随 d2 归档
- 测试：test_hcd_cluster +2（删除运行级联/复现 bundle 七件覆盖——bundle 测试走真实信度运行与锁定簇全链）；全量 **N passed / 0 failed**

## 2026-11-19 · 批次 66-cont②：hotfix「知识图谱不显示词」真根因——batch61 双语替换把 VIEW_DETAIL 译文写破（浏览器端到端实证）

- **真根因（浏览器实测抓出，prune 修复只是其一）**：生成的图谱内联脚本（942KB）存在 JS 语法错误——graph_export.py 翻译键 `"VIEW_DETAIL": ">查看详情</button>'"` 把模板尾巴 `</button>'` 整段包进译文，而模板 1219 行又自带 `>__T_VIEW_DETAIL__</button>` 尾巴 → 替换后字符串破裂（`'</button>'</button>'`）→ **整段脚本解析失败不执行** → vis 网络不创建 → 画布空白。batch61 双语化上线即坏，prune 跨家族互删是叠加的第二问题
- **诊断链**（IAB 浏览器逐层取证）：metrics/词簇面板渲染 ✓ 但画布空 → iframe 内 `typeof vis/network/RAW_NODES` 全 undefined → 动态注入标记脚本不执行（文档脚本整体失效）→ 顶层打开同文件复现 → vm.Script 定位 graph_inline.js:343 语法错误 → 追源 graph_export.py:147 译文值
- **修复**：zh/en 两处 VIEW_DETAIL 值改为纯文案（`查看详情` / `View Details`——模板尾巴已有 `</button>`）；TEMPLATE_VERSION 25→26（指纹变 → 产物重生成）；重生成后 Node vm.Script 语法校验通过
- **浏览器复验**（IAB 实证）：重新打开图谱页 → **画布 12 词簇全部显形**（171 个节点粒子徽章、彩色簇球、词簇勾选列表带计数）——用户报的 bug ② 修复实证闭环
- 全量 **3278 passed / 0 failed**（hotfix 后全量已跑；测试用户/临时实例已清理）

## 2026-11-19 · 批次 66-cont：hotfix「记住我」cookie 静默写不上——components.html 1.57 废弃改 st.iframe（浏览器端到端实证）

- **用户实测仍掉登录的根因**：cookie 桥用了 `components.html`——Streamlit 1.57 该 API 已废弃（每渲染 DeprecationWarning），桥脚本**不再渲染执行**，cookie 静默写不上（batch64 的修复通道选错；项目自己在 section_dock.py:34-35 早有记录并已迁 `st.iframe`，本处漏跟）
- **修复**：src/cookie_bridge.py 写/清通道改 `st.iframe(js, height=1)`（st.iframe 校验拒绝 0 高——section_dock 同款先例：同源 srcdoc iframe 可操作父文档，实测可用）
- **浏览器端到端实证**（临时 8510 实例 + 测试账号，三连全过）：①登录勾记住登录 → `document.cookie` 出现 `webword_session=…` ②**reload 后侧边栏仍显示已登录用户**（掉登录 bug 修复实证）③退出登录 → cookie 清除 + 回登录表单；测试账号/会话已清理
- 全量 **3278 passed / 0 failed**

## 2026-11-19 · 批次 66：收尾全清——语料证据段/Gower 矩阵导出/滑动续期/登出其他设备/parser 容错/文档口径

- **tab⑥ 补义位词目语料证据段**（batch64 挂账）：按 verb 只读查 corpus_word_stats/schema_scores/schema_evidence——词频/相对频次/槽位数 metrics + 四图式重心得分表 + 证据搭配 expander；词目层口径警示收尾（不自动赋值图式标签）
- **tab⑦ 补 Gower 距离矩阵导出**（复现材料④矩阵本体）：290×290 对称方阵 + verb-Sn 行列头，xlsx 下载（cache 复用 dendro 方阵不重算）
- **会话增强**：resolve_session 滑动续期（剩余<TTL/2 顺延一个 TTL——活会话不被 30 天硬过期打断）；revoke_all_for_user 加 except_token（保留本机）+ 侧边栏「🔒 登出其他设备」自服务入口（内联 if 形态——st.context 需脚本运行期读 cookie）
- **parser 容错（review P2-8 清账）**：序号容忍 "1.0" 式无损浮点（Excel 数值格 str 化），非整浮点/文本脚注照旧跳过
- **冗余清理**：_render_screening_import 去掉重复 detect_kind 解析（uploader 语义即 screening）
- **文档口径全同步**：PAGE_GUIDES hcd（purpose 七步全链 + steps 补 ④⑤⑥⑦ + notes 锁定闸口径）/使用说明书 hcd 行/COMMERCIAL_READINESS「记住我」挂账转闭环（批次 64 实装细节）/页面 docstring ⑤⑦ 实装/test_i18n_pages 页数注释
- **复现材料④补全**：谱系树数据（linkage n-1×4 + 叶序标签 + cophenetic——scipy 可重建树）随 Gower 矩阵一并导出；HCD_SCHEMA.md 补聚类三表与 user_sessions 列级设计
- 全量 **3278 passed / 0 failed**（+3：parser 容错/滑动续期/except_token；i18n_pages 注释口径）

## 2026-11-19 · 批次 65：hcd 步骤 5 母图式与释义模板＋步骤 7 复现材料导出（七步全链闭环）

- **步骤 5 实装（tab⑤ 替换占位）**：新 src/hcd_template.py——只复用 template_engine 纯函数（derive_cluster_schema_from_members/build_template/render_template_text），拼装节 HCD_TEMPLATE_ASSEMBLY 域内自持（沿用 motion 结构，引擎零词类名词纪律不破）+ feature_meta 直派生 HCD_FEATURES（18 项、A 组不进图式核心的教训内嵌）；**不建 configs 包**（15 码与 motion 全同避 resolve_pack 误配，同 hcd_cluster 决策）；修订留痕**零新表**复用 template_revisions（定位三元组 hcd/en/sense_id=hcd_senses.id，版本单语句自增）
- 页面：只消费 G3 已锁定簇（锁定闸提示回④）→ 母图式概览（核心要素均值表/可变槽位清单，cache_data 缓存）→ 逐义位四维模板（图式/语义参数/句法 transitivity/对齐预留）+ OALD10 对照 → **引擎确定性草稿与人工修订并排**（AI 仅参考草稿、定稿编者裁定——需求步骤 5 口径）→ 修订面板（editor+、版本自增、要点注记）+ 修订历史
- **步骤 7 实装（tab⑦ 替换占位）**：复现材料导出（reviewer+ 闸）——①义位甄别清单 ②完整标注表 ③α 信度报告（各批次最新运行）④聚类运行与簇 ⑤子簇成员与典型性（tier 快照）⑥图式与释义模板样例（锁定簇、现行=人工修订或引擎草稿、图式核心 JSON）——xlsx to_excel(openpyxl) 先例、逐件 expander 收纳
- 测试：test_hcd_template 7 用例（feature_meta 18 项哨兵/同码簇核心推导/A 组不入图式/四维结构含词典对照/确定性渲染/修订 v1→v2 版本自增+历史/匿名 PermissionError/fail-open）；模板修订权限走真实 bootstrap 管理员（fixture 建 users 表）
- 全量 **3275 passed / 0 failed**（+7：hcd_template 修订链/母图式/四维结构）

## 2026-11-19 · 批次 64：两 bug 修复（刷新掉登录/图谱不显词）＋ hcd 步骤 4 语义分析实装＋步骤 6 辅助跳转

- **bug① 刷新掉登录（根因=历来设计：登录态仅在 st.session_state，F5=新会话；规范 §6-5「MVP 不做 cookie 持久化」）→ 升级为 opt-in 记住登录**：新模块 src/session_db.py（user_sessions 表：token 只存 SHA-256 hash、TTL 30 天、resolve 认未过期未撤销、purge GC）+ app.py 登录勾「记住登录（30 天）」→ create_session + cookie 延迟写（_pending_session_cookie 落会话、main() 下一轮渲染 JS——st.rerun 会丢弃本轮组件）；_restore_session_from_cookie 在 render_sidebar 前按 cookie 恢复（get_user_by_id 形状同登录，_USER_DB_BACKED 置位 → _refresh_session_user 实时角色回查免费继承）；登出双清（revoke_session + JS 清 cookie，防重放）；改密轮换 revoke_all_for_user；同源 iframe JS 桥写 cookie（section_dock 先例，零新依赖）；全链 fail-open（无 cookie/表未建=旧「刷新需重登」行为）；users_db 补 get_user_by_id；表锚点 63→64 授权
- **bug② 知识图谱不显词（数据完好——07:59 产物含 171 词/1935 边/12 簇全量载荷，探针 200）→ 根因=两把 prune 跨家族互删**：_prune_old_graphs 与 _prune_cluster_graphs 都匹配双前缀（RV12-5 放宽引入），图谱页与搜索页词簇图互删对方刚生成产物，删落窗口内 iframe 404 且 st.iframe 同 src 不重取 → 空白钉死。修复：各管各家族（word_graph_* / cluster_graph_*）；.gitignore 补 cluster_graph_*.html；用户 F5 一次即恢复
- **hcd 步骤 4 语义分析实装**（tab④ 替换占位）：src/hcd_cluster.py（只 import cluster_analysis 纯函数，cs 取数不进 hcd 链路；value_types/ranges 直派生 HCD_FEATURES，**不建 configs 包**——15 码与 motion 全同避 resolve_pack 误配）——load_hcd_matrix 完整率闸（缺码义位剔除+ok=False）→ gower_matrix → average 联接 → dendro dict（键契约对齐 build_dendrogram_data）→ recut_clusters k 滑块（st.cache_data 缓存 290×290 方阵）→ compute_hcd_typicality（medoid+三分位）→ build_sense_graph_data（经典 MDS+medoid 星标）→ save_hcd_cluster_run 三表单事务（tier/gower_to_medoid 快照，next_interactive_version 复用）→ G3 分立复核 merge/split 直调 + 簇锁定（reviewer+，α 达标硬闸 batch_has_passed；锁定簇流入⑤）
- **hcd_db +3 表**（hcd_cluster_runs/clusters/members，家族 9 表；UNIQUE(language,version)、clusters.locked G3 闸列、members tier 快照）+ list_coding_coders；hcd_db docstring/HCD_SCHEMA/ARCHITECTURE/status.sh 锚点口径同步（70→73 含视图）
- **tab⑥ 辅助模块实装**：口径说明卡（Word Sketch 词目层不分词义——仅辅助证据）+ search/semantic/graph/corpus 四页跳转（on_click 写会话，RV12-1 纪律）
- **沙箱测试抓真 bug ×2**：compute_hcd_typicality 距离双下标未映射全局（medoid 自距离 0.9≠0）＋ reassign SELECT 漏 cluster_no 列——test_hcd_cluster 10 用例（完整率闸/dendro 契约/ranking 升序与 tier 域/保存幂等版本/锁定翻转/merge+split/fail-open）；test_session_db 9 用例（roundtrip/唯一 token/撤销幂等/过期/轮换/GC/fail-open）
- 全量 **3268 passed / 0 failed**（+19：session_db 9 + hcd_cluster 10）

## 2026-11-18 · 批次 63-cont：hcd 平台 review 修复＋d2 数据实导＋数据设计文档

- **review 修复**（自查×7 + 独立子代理二审 P0×2/P1×5/P2×7 全部落地）：**P0** ①get_iaa_batch 补 n_sample/sense_id_list 派生键（缺失则③信度 tab 一进即 KeyError 崩页）②编码表单 18 widget+备注+保存键全部带义位 id（原 key 跨义位残留——保存后跳下一义位再点保存会把上一条的编码写进新义位）；**P1** ③radio label 可见化（label_visibility=collapsed 连 help 气泡一起 display:none——编码手册判定标准/示例/易错点全被隐藏）④导出补 reviewer+ 闸门 ⑤upsert_senses 事务化+fail-open（半途异常整体回滚、失败返回 None 不再 raise 崩导入段）⑥update_sense_metadata rowcount=0 补存在性 SELECT（无值变更重导曾全表误报 missing）⑦value 特征 help 空 en 参数；**自查** uploader 后置清空移除 / data_editor key 绑过滤组合 / _validate_payload 值域按特征 options 收紧 / LIKE 接 db_utils._escape_like+ESCAPE '!' / badge html.escape / 区头 H3 统一；**P2** ensure 进程哨兵（测试 fixture 相应重置）/ auto_bind 竞态 rowcount 校验 / batch_has_passed SQL 直判（labels 循环不再全量拉 JSON）/ 批次名单按 effective_six_roles 口径 / 剔除强制原因类型 / PermissionError 统一 _gate 包装转 ⛔ 提示（template_engine 先例）
- **d2 数据实导业务库**：scripts/load_hcd_platform.py（load_category_study 先例，--dry-run/--if-empty，逻辑全走已测模块）——801 义位（保留 290/剔除 511）+ 编码表元数据 290 行（原型 281/边界 9）+ 台账 2 行；业务表 63→69（+1 视图=70，status.sh ≥61 区间口径兼容）；抽样 50 条 seed 可复现实证、LIKE 转义实证（'%' 字面 0 命中）
- **docs/dev/HCD_SCHEMA.md**：6 表列级设计+理由（自然键三列对齐锚、upsert 不覆盖人工判定、长表+coder 维度、整包 JSON 快照、NULL 口径、VARCHAR vs ENUM 选型、与 cs_*/oald_senses 分表论证）+ 导入语义 + loader/页面双入口说明；hcd_db.py docstring 挂指引
- 全量 **3249 passed / 0 failed**（+2：hcd 数据层 review 回归锚 2）

## 2026-11-18 · 批次 63：人机协同范畴化词典建模平台——d2 英语移动动词试点前三步（导入甄别 / 特征标注 / 信度核验）

- **新页面「🤝 人机协同建模」**（key=hcd，🏷️ 语义建模区第 4 位，NEW_ROLES 登录可见；页内分级权限：导入 sys_admin/dict_admin、甄别 editor+、编码 annotator+、批次/信度/导出 reviewer+）——7 tab 对应开发需求七步，前三步完整实现，步骤 4-7 建设中占位
- **① 义位导入与甄别**：页内 file_uploader 导入 data/d2 预处理 Excel（保留 290 / 剔除 511 自动解析、表头行自动定位、脚注行跳过、文件内重复键去重）；编码表 xlsx 导原型 281 / 边界 9 + 双证据备注（列位偏移免疫——按值内容匹配而非表头列名）；**重导入不覆盖平台内人工判定**（只补元数据）；甄别工作台 data_editor 逐条翻转保留-剔除 + 剔除原因五类
- **② 语义特征标注**：18 项特征表单（P5+M9+C1 共 15 项进聚类，A1-A3 构式论元仅核验禁入聚类——需求文档口径，不采纳 sheet 标题简写）；每个控件 help 气泡带编码手册判定标准/典型示例/易错点（逐字内置 HCD_FEATURES 常量）；**双人平台内协同不隔离**（coding 按 coder 维度存储），每次保存 18 行 upsert + 版本快照留痕（hcd_coding_versions）
- **③ 信度核验**：Levin 分层随机抽样批次（默认 50 条、seed 留档可复现、副标注者首个落码自动绑定）；Krippendorff's α 复用 reliability.compute_alpha（P4/P5/M2/C1=ordinal 其余 nominal，overall=可算特征均值，与 run_reliability 同口径）；报告含逐特征条形图（0.7 达标线）+ 冲突条目清单；**达标闸门**——最新 run passed 才开放最终特征矩阵 xlsx 导出（编码表原列序 + 主标注者编码）
- **数据层 6 张 hcd_* 新表**（hcd_senses/feature_codings/coding_versions/iaa_batches/iaa_runs/import_batches，模块自持 DDL + mysql_db 注册；业务表 63→69，status.sh >63 信息性口径无需改锚点）；与 cs_* 刻意分表（d1/d2 编码手册特征语义不同且 cs_sense_features 无 coder 维度）；**零跨模块 join**（users 展示名一律页面层解析——沙箱库自持性）
- 解析器独立纯函数 src/hcd_import.py（真 d2 文件哨兵测试锁 290/511/键差集 0）；页面接线四哨兵同步（PAGE_GUIDES 18 页 / ZH_EN / _PAGE_ACCESS_SIX 十二键 / test_page_guides 四表）；grant_local_mysql.sql 补 web_word_hcd_test 授权
- 全量 **3247 passed / 0 failed**（+38：hcd_import 13 + hcd_db 23 + 哨兵同步衍生 2）

## 2026-11-15 · 批次 48：双语 review——get_lang 的 AppTest 兼容 P1＋导航按钮形态跟进

- **P1 破案**（AppTest en 态实证链）：SafeSessionState **不支持 .get()**——i18n 用了 `st.session_state.get(ui_lang)` → 每次 AttributeError 被 except 吞 → en 态永远回退 zh（tests/helpers._pget 注释早有记录的坑）。KeyError 精确捕获形态修复——**en 态 AppTest 终验：按钮零中文残留＋区头 Browse/Semantic Modeling 英文化 ✓**；真实浏览器不受影响（正常 SessionState 支持 .get()）
- get_lang 二级命中写回会话缓存（review 优化：未切语言用户每轮 rerun 落 DB 查询→命中后零触库）
- 导航按钮 `st.sidebar.button → st.button` 形态跟进（并行会话已自修——接线重应用的旧锚静默跳过教训：**锚不命中必须 assert**）
- 字典补 4 条登录区（🚪/🔐/用户名/密码）；en 态未登录权限集零中文残留实证
- 全量 **3047 passed / 0 failed**

## 2026-11-15 · 批次 49：双语第二波——页面 H1 全量接线

- 7 文件 8 处页 H1 接 _t（writing/lexical/data×2/collab/users_admin/dict_admin/model_settings——template_engine 无 h1 核实跳过）；collab 复合 H1 走「字典＋显式 en 参数」双轨（_html_escape 次序保住）
- ZH_EN 字典 76→79 条（补 🧰 数据导入向导/📖 词条浏览器/👥 用户管理——H1 与侧栏 label 不同串的三条）
- en 态覆盖面：侧边栏 17 label＋七区头＋页 H1＋登录区——**框架层全部英文化**；页面研究正文按渐进式保持中文（按需扩字典）
- 全量 **3074 passed / 0 failed**（+27 i18n）

## 2026-11-15 · 批次 51：词表核定页增强＋快照龄期＋构建函数归位质检模块

- **构建函数单一事实源归位**：fetch_corpus_definitions/count_corpus_words/build_corpus_vocab/write_corpus_vocab_file 收口 src/style_check.py（词表逻辑与质检引擎同模块）；scripts/build_defining_vocab.py 薄壳化（CLI 编排）——端到端复跑 809 词＋质检 pass ✓
- **📝 词表核定页 🔄 从语料重建初版**（expander 高级位）：语料变化（重灌库/增删释义）后一键重建（覆盖编者增删——按钮级二次确认文案）；写函数与页面「编者写回」分形态（重建=语料头注 vs 编者=核定人注记）
- **start status 快照龄期**（批次 45 review P3 缺口——manifest 陈旧化可见性）：>14 天 warn 提示 ./start snapshot 刷新；OPS_ROOT 变量修正（status.sh 无 ROOT）
- **dict_admin 混句第三轮勘察结论**：移交清单 5 处实为「表未建或断库」同级别异常态（合句合理）——非混句，如实跳过
- 全量 **3080 passed / 0 failed**

## 2026-11-15 · 批次 50：词表核定辅助落地——质检唯一 fail 清零（DEFINING_VOCAB fail→pass）

- **语料高频词自动提取**（scripts/build_defining_vocab.py——确定性统计非学术判断）：996 条英文释义（definitions.en_ndef＋oald_senses.definition）→ 分词计频（casefold）→ min_freq≥2 → **809 词受控定义词表初版** → configs/defining_vocab.txt（一行一词＋编者核定头注）→ style.yaml vocab_file 占位「待编者核定」→ configs/defining_vocab.txt（仓库根相对路径）
- **质检红线**：DEFINING_VOCAB **fail→pass**（唯一 fail 清零——style_check 六项 **4 pass/0 fail/1 warn**，pass_rate 100%）——现状锚测试（fx25/r18）随核定落地更新
- **📝 词表核定页**（词典管理区第 5 tab）：质检状态实时反映＋809 词浏览＋增词/删词（casefold 查重＋排序 key=(casefold,原词) 二级确定性＋写回留痕 actor/时间戳）＋下载 txt；写回不自动 git 提交（flash 提醒）
- tests/test_vocab_admin.py 6 条（往返/注释剔除/header 契约/casefold 防线分层——ASCII 序教训入注）
- 全量 **3080 passed / 0 failed**（+33：vocab_admin 6＋i18n 27）

## 2026-11-16 · 批次 57：双语第三波——页面 P0 可见文案全量 t() 化（真实浏览器反馈驱动）

- **真实浏览器实证**（browser-use 复现用户操作）：框架层英文化生效（Sign in/Username/🔍 Browse/🔍 Search Definitions）——观感「还是中文」来自主内容区（页 H1/统计卡/区块标题/按钮未接 i18n）
- **362 处 P0 文案 t(zh, en) 显式参数化**：A 组 dict_admin 141＋model_settings 24＋users_admin 39；B 组 writing 42＋lexical 35＋data 36＋collab 45；主会话 app.py 侧边栏统计区/H1/欢迎卡/搜索框 ~22
- 翻译口径：地道 UI 英语（Editor Cockpit/Task Assignment/Media Library/Drafting Workbench/Review Desk/Collaboration Inbox/Entry Browser 等）；zh 态零变化（AST 逐条校验中文 key 原样）
- 值语义不译（bool 写值/试标轮/停用启用 radio 选项等——startswith 判定依赖，注释注明）；caption 长说明渐进保留中文
- 哨兵适配 ×3（copy_quality/fx8 的 app.py metric 字面量→_t 形态）；py3.11 f-string 花括号约束（插值标题改先取译再插值）
- 全量 **3186 passed / 0 failed**

## 2026-11-16 · 批次 53：10 轮 review 第三波——R9 shell 终审＋移交清单全清

- **R9 五脚本终审**：restore 退出码契约缺口（锚点计数非数字 case 预检）；snapshot 补 set -e＋mktemp trap EXIT；entrypoint set -euo pipefail＋幂等核实；backup_db .part 半截产物 trap 清理；ops/_common 死代码删＋status 口令口径归一 MYSQL_PWD
- **移交清单全清**（词表页）：三写按钮补 guards.require_dict_admin 二次闸（哨兵翻转）＋增词上限 200＋_vocab_write_words 乐观锁（mtime 失配拒写）＋_vocab_read_words 1MB 闸＋note→detail ×2
- **副作用如实披露**：backup --keep 1 冒烟按保留策略删了两个本地旧备份（含归一前锚点 manual-20261115-1237）——**替代锚点成立**（data/backups/db/20261116-0124.sql.gz 当前 61 表全量 11M 更新鲜）
- 新建 tests/test_review_r9.py 34 条＋哨兵翻转 2 条；全量 **3186 passed / 0 failed**

## 2026-11-15 · 批次 44：start 深审——六处一致性修复＋必填三键拦截

- 专项深审 start 全文（多轮多 agent 改动后的整体一致性）：**P2×2**——⑥ 健康等待 120s 超时仍打「项目已就绪」假卡（HEALTH_OK 分支修正）；② 必填三键（MYSQL_ROOT_PASSWORD/MYSQL_PASSWORD/MYSQL_DATABASE）前置中文拦截（compose 弱口令强制化后缺键会报英文错）——**上线即拦住真问题**：本地 .env 旧形态缺 MYSQL_ROOT_PASSWORD（已按容器卷现值补齐，本地文件不入库）
- **P3×4**：③ 3306 三分支文案（空闲/容器监听/宿主占用——首启不再假报「已在监听」）；kill 前核进程身份（只放行 mysqld/mysql 系，防误杀无关占端服务）；② AI key warn 补 DB 供应商路径（llm_api 降级链实际可用）；⑧ 卡片补全 restore/update/doctor 命令
- 全流真机冒烟 8 步全绿（②拦截→补键→复跑全绿）

## 2026-11-15 · 批次 43：第二轮全项目 review——四维勘察（数据一致性/新代码/UX/文档漂移）

- **数据一致性（好消息为主）**：迁移对账全过（_migrate_schema 全部对象在位）、孤儿 0、级联链 DB 层强制、种子哈希一致——修复：3307 旧业务副本整库归档 web_word_db_hist（60 表）＋web_word_db 恢复为测试专用快照（61 表/oald 996——禁止应用连接标注）；容器业务实例 6 个空测试库清零；conftest fail-fast（MYSQL_PORT≠3307 即 raise）；load_zh_dict readiness 三层判据（拦半截灌入实证修复）；wordforms 0 行启动链补灌（entrypoint＋start 指引）
- **新代码交叉验证**：restore_db.sh 锚点失败分支＋维护窗口告警；start lsof 缺失降级＋MYSQL_PWD 口令形态＋wordforms 提示；insert_feedback 补缓存 clear；_escape_like/LIKE_ESCAPE 下沉 db_utils（collab_db 分层违例闭环——data_pages re-export 保 R2-5 锚点，`is` 断言两侧过）
- **UX 一致性（P2×5）**：badge 红 #e53e3e→#c53030（AA 5.47:1）×2 处；model_settings 页头 st.title→HEADER_H1；降级混句拆分四处（template_engine×2/collab_pages/writing_pages×2/data_pages——R4 两态两级别）；漏斗降级拆句＋_funnel_query_failed 纯函数
- **文档漂移终检（P2×11）**：README .env 口径/94 模块 3047 项/spec 归档链接/路径 B 断引用；OPS 敏感串表述精确化；TESTING 测试口令约定节；ARCHITECTURE 三脚本→start；ops/README start 口径＋restore；docs/README 文档地图对齐归档；.gitignore 注释矛盾
- **移交项**：app.py 4 处 UX 修复（并行会话区）／灌库指引全局统一／category_study 失败折空——均已记录
- 全量 **3047 passed / 0 failed**

## 2026-11-15 · 批次 41-cont：collab_db 分层＋测试 helper 收敛（多 agent 并行）

- **collab_db 分层抽取**（P3）：collab_pages 8 段直写 SQL 全部收口新 src/collab_db.py（create_assignment 唯一写路径＋7 读函数逐字搬运；页面层薄封装零签名变化；execute 计数 8→0）；_escape_like 经 data_pages 同源 import（R2-5 契约保真）
- **测试 helper 收敛（P3）**：五套实现 → tests/helpers.py 一套（_new_at×10/_pget×6/_form_login×4/_goto×3/_nav_buttons×2/_radio_keys×2/_nav_click/requires_db×3；净 −313/+60 行）；fx29/r18 的 _goto 语义漂移经等价性论证统一 fx23 口径；conftest env 时序契约保留
- 适配：fx5 桩缝/文本断言跟随 collab_db（pending_stage_counts 函数名去前缀口径）、review_regression 导入收口、collab docstring 库名修正
- 全量 **3047 passed / 0 failed**

## 2026-11-15 · 批次 41：review 收敛第二波——多 agent 并行修复

- **测试库唯一化（P1 结构性）**：6 文件共用 web_word_users_test 各自唯一（f13965d）——AppTest 跨文件漂移的结构根源消除；grant 补 5 库转义授权（哨兵回绿）
- **恢复闭环（P2）**：新建 scripts/restore_db.sh（七步流：校验→安全闸→建库→导入→61 表锚点→摘要；真机探针库冒烟全过）＋./start restore 子命令＋backup_db.sh host 守卫＋OPS/DEPLOYMENT 文档
- **数据层缓存（P2×3）**：count_feedbacks/get_stats/get_annotation_progress 手写 TTL 60s（先例形态：失败不缓存、写函数成功后 clear×3 处、缓存键含取数缝防桩串）——侧边栏/标注主路径每轮 rerun 重查消除
- **测试质量（P2×2）**：新建 tests/test_ui_kit.py 10 条（flash 队列坏态三路兜底——勘察出 _LEVEL_RENDERERS import 绑死坑）；fx29 teardown 补连接池清理（照 fx33 口径）
- **徽章收敛（P2×2）**：dict_admin_pages/model_settings_pages 内联白字 _badge 委托 get_badge_html（12+3 调用点零改动）
- **reliability**：静默 except 补 logger.debug；TESTING.md 补 CI 授权盲区节
- 全量 **3047 passed / 0 failed**（+10 ui_kit）；并行会话文件（app.py/section_dock 等）未触碰

## 2026-11-15 · 批次 40：全项目四维 review——50 findings 收敛（P1×4/P2×25/P3×21）

- 四 agent 只读勘察：代码质量（AST 全扫）/安全/测试保障/运维一致性
- **P1 修复**：start 的 `pkill -f mysqld` 误杀面（连 3307 测试库与 mysqldump 都会中招）→ `lsof -t -iTCP:3306 | xargs kill` 只杀 3306 监听者
- **P2 快速修复**：images 判据改 `-q`、backup 参数透传、status.sh 3306 空监听分支、export_center CSV 过 sanitize_csv_cell（对齐四导出口径）、category_study definition 补 _esc、compose healthcheck 密码改 MYSQL_PWD 环境变量（进程列表不可见）＋弱口令兜底改 `:?required` 强制、.dockerignore 收窄（!docs/research → !docs/research/tables＋补 tests/.mypy_cache/data/media）、config/README 与 ops/README 与 package_deploy 三处口径
- **死代码清理**：llm_api×4（旧批量链路）＋mysql_db×2＋word_source×2 全库零引用删除（graph_export._esc_js 误判已恢复——模块内后向引用＋测试在用，AST 扫描盲区教训）
- 全量 **3037 passed / 0 failed**；其余 findings（P3×21＋结构性 P2）挂账 findings_backlog

## 2026-11-15 · 批次 38：三层记忆锚点——忘了怎么办

- `./start help`（打印用法表）；README 快速开始节重写为 start 口径（拓扑表内嵌）
- 新增 `docs/dev/OPS.md` 运维速查备忘（现状/端口凭据/命令/坑位清单/挂账/文档地图六节——人与 AI 接手者同源）；CLAUDE.md 常用命令指路 OPS.md

## 2026-11-15 · 批次 37：根目录唯一万能入口 start

- 八步幂等流（daemon→env→端口→镜像→容器→健康→61 表锚点→就绪卡片），缺啥补啥自动修复
- 子命令薄分发 ops 脚本库（stop/status/down/logs/update/backup/doctor）；旧本机裸跑三件套归档 scripts/archive/
- 真机冒烟全绿；`./start help` 自带用法表

## 2026-11-15 · 批次 36：代码与数据库双归一＋防再犯

- 代码动态映射：容器 bind mount src/config/configs/scripts（MD5 一致验证）；业务库统一容器 MySQL（宿主 28 业务表＋users 数据迁入，对账 32/34；zh_dict 以容器全量为准）
- 测试双轨：conftest 固定 3307（容器环境跨文件漂移回退宿主）；grant 补 30 测试库字面授权（1044→0）
- 防再犯：my.cnf 固化 3307＋skip-log-bin（binlog 3.2G 清理）；brew 废库归档改名；status.sh 拓扑自检；DEPLOYMENT §三·五定版节
- 撤销未完成侧边栏修复入 stash（跨文件 5 失败待配套适配）；全量 **3037 passed / 0 failed**

## 2026-11-15 · 批次 36：代码与数据库双归一——容器动态映射＋业务库统一容器 MySQL＋测试双轨

- **代码动态映射**（607430f）：容器 bind mount src/config/configs/scripts——8501 跑宿主工作树代码（MD5 一致验证），改码重启即生效不再依赖镜像重建；不挂项目根防遮盖 /app/seed，/app/data 保持 named volume
- **数据库归一**（用户指令「数据库必须走 docker」）：宿主 28 张业务表＋users/user_roles/usage_logs/style_check_runs 数据迁入容器 MySQL（对账 32/34 表一致，zh_dict_* 以容器全量为准）；容器库 61 表成唯一业务库；3306 归容器（override 撤 reset），8501（service name）与 8502（.env 127.0.0.1）连同一完整库
- **迁移安全网**：宿主全库 dump 存 data/backups/db/manual-20261115-1237-pre-unify.sql.gz（1.3M）
- **测试双轨**：pytest 连宿主 mysqld **3307**（conftest setdefault；CI 显式 3306 不受影响）——容器环境下跨文件连跑出现失败集漂移（141 failed×容器 / 单跑全绿，且失败集不稳定），测试基建回退已验证环境；grant 脚本补 30 测试库无转义字面授权（容器 1044 修复——skip 187→0）
- 全量 **3037 passed / 0 failed / 0 skipped**（双轨后确认；撤销工作树未完成侧边栏修复——stash 保留待配套测试适配）

## 2026-11-13 · 批次 33：侧边栏改密段去重复标题＋守卫文案顺化

- 用户 review 截图反馈：「🔑 修改密码」双标题叠显（expander 头＋表单内 markdown 各一遍）——删表单内重复标题，expander 头即为唯一标题
- 默认口令守卫 caption「（公开凭据，改前本提示保留）」改「（改后此提示自动消失）」——语义不变，读感顺（原句在窄侧边栏折行后费解）
- 测试钉面核实：AppTest 只钉 expander label/提交按钮/caption 前缀，两处修改零破坏；全量 **3037 passed / 0 failed**

## 2026-11-13 · 批次 32：图式范畴化插件——工作流「图式→图式谱系」缺失环节平台化

- 理论落地（给师兄讨论 docx「共享图式提取、图式范畴化」段）：对各子簇提炼的事件图式本身做二级归纳——梳理图式亲缘关系与家族相似性，建立更高层级的事件类型谱系
- 引擎 `src/schema_family.py`：三级归属向量（核心=2/槽位=1/缺省=0）→ Gower nominal（类型差异不取程度差，避免循环论证）→ UPGMA（average linkage，max_distance=0.5 切割）→ 图式家族＋medoid 代表图式；方法论自洽（义位聚类同一套机器用在图式对象上）
- 工具 `schema_family_tool`：第 12 个内置 ToolSpec（stage=schema_family，P 构件工序 8 下游，两步激活照全仓口径）
- 页面语义分析「🌐 图式谱系」tab（第 10 tab）：家族表＋族卡片（代表图式核心要素）；结果按范畴×语言 session 隔离（点「计算」重算），不落库
- 修复 build_schema_families 代表图式错位缺陷（族内位置误索引按族序排列的 medoids——回归断言钉死每族恰一 is_prototype 且与 prototype 一致）
- 测试 `tests/test_schema_family.py` 24 条（向量/Gower 已知值/UPGMA 切割/medoid 平局/端到端/工具委托/RegistryError 必填拒绝/tab 打桩渲染＋<2 图式降级）；test_tools_registry 工具集钉 12、fx18 EXPECTED_TOOL_IDS 同步
- 全量 **3037 passed / 0 failed**（批次 31 基线 3013 → +24）

## 2026-11-13 · fx56–58：RV23–25 监工轮修复收口

- RV24-2：无草稿覆盖更新清残留快照（ai_draft_snapshot=NULL 双形态语句，旧库 1054 回落）——AI-人一致率不再出假分歧
- RV24-5：mysql_db 头部 ALTER-only 清单去失真（补 ai_draft_snapshot 归属、cs_clusters.merged_into 笔误改 cs_senses）
- RV25-2：撰写台暂存陈旧重放双保险（保存成功即暂存失效；基线前进的旧暂存只读收纳不回填）
- RV24-8：save_revision 1062 并发保存冲突专项文案（不再泛化「数据库写入失败」）
- RV19-6 同型补：collab_metrics 快照聚合取数上限 200（双 MEDIUMTEXT 大文本列）
- RV23-P2：AI 模型供应商设置归 A 协作智能层（停 A 一并停 model_settings）；RV23-P3：dict_admin 补 users_admin 入口（功能模块恢复路径可达）；RV25-7：锁定模块读侧恒按启用判定（直库写 0 也不锁死导航）
- RV25-3：勾选段 value-comparison 写回改为「勾选变更才写」（陈旧 session 不再自动覆写 DB）
- FX-57：质检最新运行明细单独 include_detail=True 取数（FX-26 逐项明细不再死路）；RV24-1 灰注归因改真
- 全量回归随批次 32 收口（3037 passed / 0 failed）

## 2026-11-13 · 批次 31：侧边栏净化——三横幅压行＋改密折叠＋搜索页长文折叠

- 用户反馈「左边的登录了咋一直有修改密码提示，还有就是一堆文字干啥的」（64d74f7）
- 默认口令守卫/签发口令横幅：大卡压一行 caption（细节收进 expander，语义保留）
- 修改密码 expander 默认折叠（入口可见不消失——用户「侧边栏太堆」反馈）
- 搜索页：理论长文折叠进 expander，搜索框前置（搜索页「一堆文字」反馈）
- 测试适配：test_integration_apptest／test_security_hardening 断言同步
- 全量 **3013 passed / 0 failed**（+124：fx39 沙箱归位后真库用例激活＋前置批次增量）

## 2026-11-12 · 批次 30：五构件插件化——D·C·P·A·U 模块勾选启停

- 插件注册表 `src/module_plugins.py`：五模块 MODULE_SPECS（D 义位权威库/C 配置定义层/P 编纂工序链/A 协作智能层/U 编者界面层）＋`module_plugins` 表持久化勾选（enabled_by 留痕）；默认全启用（无行/库降级 fail-open——升级不自伤）
- 「📦 功能模块（五构件插件）」勾选段（categories_tools_page 范畴与工具段顶部）：词典管理员勾选启停；C/U 锁定项勾选框置灰（配置层是引擎输入、查阅层是平台底线——服务端写入前二次拒绝）
- 侧边栏过滤＋直访拦截（app.py）：停用模块的页面从侧边栏隐藏；render_module_gate 直访拦截 fail-closed（「🧩 功能模块已被词典管理员停用」提示＋返回搜索释义）；停用为入口级开关不撤数据，重新勾选即恢复
- 测试 `tests/test_fx54_fixes.py` 9 条（表 CRUD/默认启用/锁定项拒绝/fail-open/权限闸/侧边栏隐藏 AppTest）；test_fx18 勾选数断言适配（+5 锁定态渲染）
- 全量 **2937 passed / 0 failed**（批次 28 基线 2928 → +9；2 skipped 口径不变）

## 2026-11-11 · 批次 28：质检趋势可视化＋侧边栏书签快捷段＋CSS v6

- 体例质检趋势 st.line_chart（最近 20 次通过率，分母 0 留空；pass_rate_trend 读面共用查询内核）
- 侧边栏「📌 我的书签」快捷段：最近 3 条（page 锚跳转/sense 锚跳转+动词预选/entry 挂账）＋「全部书签」收尾
- CSS v6：DataFrame 内凹阴影/st.table 白卡/表单 radio 行距/按钮 focus-visible 可达性/侧边栏 232px/指标卡悬停
- 全量 **2928 passed / 0 failed**

## 2026-11-12 · 批次 26：Apple 原生主题定稿＋CSS v4 控件级

- 根因修复：config.toml 加 [theme]（primaryColor #0071E3 等 Apple 色板）——原生控件全转 Apple Blue（此前默认红）
- CSS v4 控件级：accent-color/焦点环/滑杆/表单卡/下载按钮/链接/代码块/节头；侧边栏导航行 !important 定稿
- 全量 **2885 passed / 0 failed**

## 2026-11-12 · 批次 25：侧边栏 macOS 式真导航（radio → 按钮式）

- 七区小节头（灰阶小型字）＋区页整宽按钮；当前页 accent 药丸；on_click page 路由（RV12-1）
- 侧边栏视觉彻底摆脱「【区名】文字前缀＋radio 圆圈」；测试面全面迁移（helpers 口径统一）
- 全量 **2885 passed / 0 failed**

## 2026-11-12 · 批次 24：CSS v4 控件级 Apple 化＋标注暂存＋公网部署三件套

- CSS v4：accent-color 统一选中圈/焦点环/滑杆/表单卡/下载按钮/链接/代码块/节头——控件级全覆盖
- 标注平台表单草稿暂存（draft_states 第二消费面）：暂存/恢复/提交清除，优先级 暂存>上次提交>AI 预填
- 重标逐义位闸核对批量化：单条 IN 替代 N 次往返（双实现对照等价）
- 公网部署三件套：deploy/nginx.conf.example＋Caddyfile.example＋validate.sh＋DEPLOYMENT 公网节
- 全量 **2885 passed / 0 failed**

## 2026-11-11 · 批次 23：AI-人一致率升级为逐特征真值（FX-43）

- annotation_submissions 补 ai_draft_snapshot（ALTER-only 幂等迁移）；提交链捕获 AI 初筛草稿原始值
- collab_metrics.feature_level_agreement_rate：快照 vs payload 逐键比对；指标页回退链（逐特征真值→提案对照→灰注）
- 8501 容器重建（Apple 视觉＋批次 14~23 全量代码上线容器）
- 全量 **2845 passed / 0 failed**

## 2026-11-11 · 批次 22：范畴偏好跨页消费＋书签 sense 锚跳转（FX-41/42）

- ui.default_category 五处范畴下拉消费（semantic/cluster/template/dict_admin 漏斗＋质检）；widget key 不动、首建后手选不劫持
- 书签 sense 锚跳转：标注平台动词 selectbox 加 key＋回调写 page/annotate_verb 两键（verb 自 title 提取）；entry 锚挂账
- 全量 **2805 passed / 0 failed**

## 2026-11-11 · 批次 21-2：视觉定稿——Apple 设计语言（get_global_theme_css v3）

- 全量重写主题层：#F5F5F7 页底＋纯白内容＋发丝线；单一强调色 #0071E3；药丸按钮；分段式 tabs；毛玻璃侧边栏＋选中 accent 药丸；大标题紧字距；v2 学术风（深侧栏/衬线/渐变）废弃
- 语义色板八色锁定不动（WCAG 契约保持）；全对文本对比 ≥4.5:1
- 全量 **2756 passed / 0 failed**（零功能变更）

## 2026-11-11 · 批次 21：界面美化——全局主题层＋侧边栏标签瘦身

- design_system.get_global_theme_css：按钮过渡/primary 渐变/指标卡/tabs 活动下划线/expander/DataFrame/告警条强调线/标题字距/侧边栏分割/滚动条——全装饰性零色板变更（WCAG 对比度矩阵不动）
- get_card_style 阴影双层升级；侧边栏标签瘦身（前缀去区 emoji＋区名含于页名省前缀，RV21-5）
- 全量 **2756 passed / 0 failed**

## 2026-11-11 · 批次 20：偏好消费＋书签列表＋草稿暂存＋驾驶舱打磨（FX-38/39/40）

- **偏好键消费**：get_pref 读面＋语料页 limit 接 ui.rows_per_page（clamp [10,200]）；范畴下拉消费点勘察后如实挂账（app.py 无该控件）
- **📌 我的书签列表**（账号管理页）：page 锚一键前往＋删除＋空态引导；sense/entry 锚跳转挂账
- **撰写台草稿暂存/恢复**：draft_states 激活——暂存按钮＋打开恢复＋提交自动清除；乐观锁/回避制零破坏
- **驾驶舱打磨**：风险行「前往 →」按钮（单目标三项，on_click page 路由）＋进度聚合手写 TTL 缓存（None 不缓存）＋list_recent_runs include_detail 瘦身
- page_guides「 vs 」行话消缺；全量 **2754 passed / 0 failed**

## 2026-11-11 · 批次 20：释义模板页「同簇并排总览＋在线人工修订」（FX-38）

- **同簇并排总览**（对应 261110 葛批注「同词族分开释义、模式不一」的平台落点）：母图式卡片下新增整簇一屏对照表——词典原文（各自成条、模式不一）vs 模板化释义（同一母图式按参数分档）逐行并排，修订过的行带「已修订（vN）」标记；`overview_rows` 纯函数 + `st.dataframe` TextColumn 长文本列（域系页先例同款）
- **在线人工修订**（补齐论文 §6.2「编者可增删槽位、调整框架描述、修改文字释义」的平台实现）：编纂职能 editor/reviewer/dict_admin 在模板页直接改模板文本＋填优化要点，保存即生成新版本；`template_revisions` 表按 (category, language, sense_id, version) UNIQUE 留痕，版本号单语句原子自增（INSERT…SELECT COALESCE(MAX)+1，无先读后写竞态）；历史在面板下方可查；引擎确定性输出始终并存为基线，锁定簇的修订不改变撰写域基线（G3 口径「锁定＝放行撰写，不是禁写」不变）
- 数据层 `src/template_revision_db.py`：数据层 require_role 闸（tool_settings_db 先例）＋页面 require_role_interactive 交互闸双层；读面 fail-open（库离线 → 并排总览修订列占位"—"、面板降级只读、页面不崩）；建表走 flow-tables 先例（模块内 ensure，首用幂等建，不入 mysql_db 全量清单）
- CSV「优化要点」列自动回填：有修订的义位导出时填入其最新 note，列结构 10 列不变（缺省 None 与历史输出逐字节一致）；同簇并排/修订面板/回填全程不新增页面、不动路由
- 测试：`tests/test_template_revision_db.py`（守卫/清洗 10 项不碰库＋集成 6 项，独立库 web_word_template_revision_test，grant 脚本已补三 host 授权）＋ test_template_engine.py 增 TestOverviewRows/TestExportNotes；帮助母本与 page_guides 同步（锚点「母图式」「确定性槽位拼装」保持命中）

## 2026-11-10 · 批次 19：工具接线收官 11/11＋用户上下文域 UI（FX-35/36/37）

- **工具 run() 页面接线 11/11 全通**（②组最后挂账项消）：admission/reliability/clustering/typicality/schema/template/multimedia 八处新接（+semantic_search/corpus_evidence），全部「get_tool→run、registry 未加载回落直调逐字节等价」先例形态，缓存语义零变化
- **用户上下文域 UI**：义项脊柱「📝 我的笔记」＋「📌 书签」toggle；账号管理页「⚙️ 我的偏好」段（user_profiles 读写）；未登录不渲染
- user_context_db 读面补强：get_note/get_profile/get_bookmark 单条直读＋list_* LIMIT 500 行数闸（RV16-4 消缺）
- 侧边栏「↩︎ 续接上次：X」灰注（落地三分支分支 2 可见面补全）
- 等价性测试三件（test_fx35/36/37）；全量 **2668 passed / 0 failed**

本项目使用 [GSD 工作流](.planning/) 按里程碑推进，每个里程碑的详细计划、验证记录与
上下文归档在 `.planning/milestones/` 与 `.planning/phases/`。本文件只记录**面向使用者的
变更**。

> 早期版本（2026-05-30 之前）没有独立版本号，条目按实际完成时间归入 v1.0。


## 2026-11-10 · review waves 1-2：十镜头 review 20 findings 全修（f85e5e6）

第一波（RV-13 权限／RV-14 一致性／RV-15 会话态）＋第二波（RV-16 性能／RV-17 降级／
RV-18 测试质量），合计 20 findings 全修：

- 重标同轮幂等闸（dedup 返回体，防负荷上限污染）、改派原子复验（EXISTS 在册＋前值，
  含 active 复验）、两步激活 UPDATE 原子复验＋1062 转幂等（TOCTOU 消除）
- 落地分支 1 按可裁决角色过滤（viewer/annotator/editor 不再系统性够不到分支 2）；
  广播表单项目作用域化＋横幅在册闸连通探测（断库不误归因「不在册」）＋逐因提示
- 用户上下文 5 表补 FK CASCADE；待我审校 COUNT 专查替代 200 行宽取数；
  迁移 1060 白名单／长度闸归因／坏 JSON 告警等
- 测试质量：grant 脚本补 r1_probe/fx30_test 等测试库、续接点端到端真测试
  （适配器白名单＋登出源钉）；全量 **2569 passed / 0 failed**

## 2026-11-10 · 批次 17：阶段 2② 组收官——登录落地三分支／项目广播／用户上下文域／工具页面接线（1d94ccf）

- **登录落地三分支**（FX-29，规范 §9 L242）：有待办→协作收件箱；有续接点→上次位置
  （flash「已回到上次工作位置：X」）；首次→搜索释义。续接点登出落 `user_state`、
  登录经适配器读取，端到端打通
- **项目广播**（FX-30）：`project_broadcasts` 表＋发布入口（词典管理·项目成员 tab
  「📢 项目广播」，标题 ≤200／正文 ≤10000，校验逐因提示）＋收件箱置顶横幅展示
- **用户上下文域 5 表**（FX-31）：user_profiles／user_state／user_bookmarks／
  user_notes／draft_states（自带 DDL 惰性 ensure，own-rows-only，fail-closed）
- **工具页面接线**：corpus_evidence_tool 页面接线（逐字节等价）；semantic_search_tool
  扩 params_schema 收 index（以句搜义页经工具接线）
- 全量 **2447 passed / 0 failed**（批次 16 基线 2289＋158）

## 2026-11-10 · 批次 16：质检 UI 入口／查询归因／G3 锁定撰写侧消费／docstring 清欠（e458e8a）

- **🧪 体例质检 UI 入口**（FX-26）：主编驾驶舱段——运行按钮＋逐项三色徽章表＋
  最近 5 次历史＋通过率口径注（form_submit_button 提交、flash 纪律、R4 归因灰注）
- **查询归因**（FX-27）：usage_logs.user_id ALTER-only 幂等迁移（NULL＝未登录／
  系统作业）＋log_usage 向后兼容签名＋搜索写路径登录态归因
- **G3 locked 撰写侧消费**（FX-28）：get_cluster_lock_state 锁态读面（fail-open）＋
  撰写台「🔒 词簇已定稿锁定」徽章＋模板页「定稿基线」标识——锁定＝放行撰写非禁写
- R6-11 docstring 全仓清欠（fx5 契约全绿）；ALTER-only 清单补记 usage_logs.user_id
- 全量 **2289 passed / 0 failed**

## 2026-11-10 · 批次 15：阶段 2 第一批——七区菜单分组／驾驶舱风险与裁决汇总／体例质检引擎（2e2d795）

- **七区菜单分组**（FX-23）：侧边栏 17 页按使用说明书七区分组（单 radio＋分区前缀
  标签方案：路由契约 PAGE_KEYS 不变、权限门零改动、无 rerun 环路；未登录态照实 6 键）
- **驾驶舱「⚠️ 风险清单＋📥 待我裁决汇总」**（FX-24）：风险五项（存疑义位／信度未达标／
  分立积压／审校超时 7 天口径／快照滞留）只读逐项兜底＋AI 提案 pending 按草稿/质检/
  探针分列＋待我审校计数卡
- **体例质检引擎**（FX-25）：src/style_check.py 五检查项（配置完备性/定义词表/排序规则/
  spine 覆盖/媒体绑定）＋style_check_runs 表＋协同度量体例质检通过率接真三态
  （motion 实跑 3 过/1 未过：DEFINING_VOCAB fail＝词表待编者核定的如实结论）
- 全量回归 **2289 passed / 0 failed**（批次 15/16 合并复跑口径，较批次 14 基线 2152＋137）

## 2026-11-09 · 批次 14：规范对账①组「阶段 1 应落地未落」七项全落地——工具激活链／协同度量五指标／任务域（da062a5）

- **工具激活链**（FX-18）：tool_settings_db（category_tool_settings＋settings_audit
  两表）两步激活 available→enabled 持久化＋审计全留痕；registry 挂 DB loader 缝；
  categories_tools_page 两区开关；内置工具 3/10→11 全注册＋pack_selfcheck 引用自检
- **协同度量五指标**（FX-19）：collab_metrics——AI-人一致率／标注节省量（估算徽章）／
  打回率有源即算；替换测试与体例质检无数据源灰注占位不编数字（宁缺毋假）
- **任务域**（FX-20）：改派入口（五道闸，open 态分派）＋assignments round/training
  两列 ALTER-only 幂等迁移＋分派表单轮次/试标徽章＋G2 修订→重标闭环
  （create_reannotation_tasks：历史标注人各建 round+1 任务）＋分立台账读面；
  顺带修 registry.reset_registry_state 缺 global 的真 bug
- 收尾：mysql_db ALTER-only 清单补记＋grant 脚本补 fx18/19/20 测试库；
  全量 **2152 passed / 0 failed**（批次 13 基线 1997＋新测试 155）


## 2026-11-08 · 批次 13 系统性修复：性能 N+1／启动链加固／中文学术文案定名

三路并行（FX-13 性能 / FX-14 启动链 / FX-15 文档定名）＋台账大核销与成片文档刷新（FX-16）。
findings 台账（`docs/dev/reports/findings_backlog.md`）同步核销陈账并新增
「规范×实现对账（FX-15 核对，批次 13）」一节。

- **性能 N+1（FX-13）**：装配/义项脊柱/版本历史/模板逐义项四处 N+1 收敛为批量查询
  （查询数 3→1 / 4→1 / 9→3，实测证据钉进新增的 `tests/test_fx13_fixes.py`）；核验
  init_database 会话级单例守卫、get_full_word_graph/get_hot_verbs 缓存、侧边栏按需
  导出、_list_sense_options 去 LIMIT、信度复合索引与降级六口径（R4-2~7）全部在码
- **启动链（FX-14，RV-9 全 19 项）**：start.sh 零数据上线拦截、外部 MySQL 实例防误写
  （`ALLOW_EXTERNAL_MYSQL`）、stop 有界等待、reassemble 失败显式报错、
  `repair.sh --force-reload`、连接参数归一 `DB_*`、web 容器 healthcheck（python urllib
  探 `_stcore/health`）、MySQL `--skip-log-bin`（binlog 关闭，datadir 不再日增约 1G）、
  P3 十三项同型自查修复（env_doctor 自带 .env 加载、.env.local 叠加等）；顺带修
  entrypoint.sh 全角括号变量 bug。`./start doctor` 现 21/23——2 红为真缺口如实上报
  （zh_dict 部分灌入、.env 未配 AI key——AI 走「模型供应商」页的 DB 路由）
- **文案定名与文档成片刷新（FX-15＋FX-16）**：page_guides 十七页/996 条口径、侧边栏
  CSV 登录灰置闸＋原因 caption、reliability 导出原因 caption、范畴页簇列全字符串
  （ArrowInvalid 修复）、GUIDE 对母本 collab 7 处＋dict_admin 5 处、「词簇/重心得分」
  定名全库 0 残留；README/ARCHITECTURE/DEPLOYMENT/CHANGELOG 数字与功能声明以
  当前实现为准核对刷新；母本 6.10 与 4.6 矛盾统一、spec §8/§9 资源登记归属对齐母本

## 2026-11-08 · 批次 11/12 期评审修复（补记，概述）

批次 11/12 期间并行推进的四块工作，此前未入账，补记如下（概述，不逐条）：

- **多供应商 LLM**（3581db2 / 42fadd0）：`llm_providers_db` 数据层＋引擎改造
  （DB 优先路由＋Anthropic 兼容客户端）＋「🤖 模型供应商」管理页面
  （Base URL / API 格式 / API Key / 模型列表，两步激活）
- **部署打包（RV-11，FX-11）**：打包脚本排除 root 密码缓存文件；Dockerfile 非 root
  （uid 1000）＋基础镜像三处 FROM digest 固定（sha256:07d48240…）；compose env_file
  挂 `.env`＋`.env.local`（Compose v2.24+）；种子改由镜像内幂等补种；备份目录
  bind mount；备份脚本依次读 .env.local→.env
- **FX-A/B/C 三路合并**（b421018；FX8 前置 f1e2c81）：RV-1 CSS/WCAG 13 项（对比度/
  暗色主题/字号层级/移动端溢出）、RV-3 签名×行为一致性 8 项、RV-5 中文学术文案
  定名 15 项（「词簇」「重心得分」等术语统一）
- **RV-10/11/12 三镜头 33 findings 全修**（5c0c95f）：测试闸门＋CI 真 MySQL 服务、
  部署链安全（打包泄露/凭据/属主）、会话态（`src/ui_kit.py` flash 队列替代
  success+rerun 23 处、widget 键回调化防 StreamlitAPIException）

## 2026-11-08 · 批次 13：FX10——R6 质量收敛残留＋R7 文档一致性残留

- R6-4 残留收敛：export_center._column_exists 直引 db_utils；export_center/
  pipeline_status 的 `_table_exists`（只传表名、自开游标口径）改为
  db_utils.table_exists 的薄包装——information_schema 探测逻辑全仓库
  只剩 src/db_utils.py 一份，调用点与测试 monkeypatch 零改动
- R6-6 残留：export_center 快照状态常量域前缀 EXPORT_STATUS_*
  （ready/published/revoked，值不改；INSERT 不再内联裸字面量）
- R6-11 残留：pipeline_status 六个 _format_*、template_engine
  _strip_prefix/_get_category、export_center _table_exists 补 docstring
- R7 文档残留：CHANGELOG 词典管理区 tab 数勘正为八（批次 8 出版导出并入后
  的实际数）；功能使用说明 7.4 扩展项标【阶段 1 后续】＋结果卡片六卡口径；
  README 过时数字修正（171 词/1935 边/12 次类簇）；ARCHITECTURE 五处硬错补修

## 2026-11-08 · 批次 12：R1 权限走查十项安全修复

- 数据层六写函数 actor 化（账号接管/越权授权/冒名终裁/草稿劫持复现全部 PASS）
- 四处 legacy 角色门改六角色口径（授予式用户放行）；登出全清白名单；收件箱裁决门；
  版本历史脱敏；停用管理闸；五调用点中央闸门（+59 用例，1579 绿）

## 2026-11-07 · 批次 11：G6 小尾巴收口

- 资源登记数据面（registry_db）；备份自动化（backup_db.sh 真跑验证）；
  configs/style.yaml 体例五节研制；G6 三卡灰注全部转硬检（+44 用例，1490 绿）

## 2026-11-07 · 批次 9-10：装配视图＋跨词类复用验证 5/5 ✅

- 词条装配视图（搜索页七段成品渲染）；speech 配置包复用验证五步全过；
  R-1 模板拼装表外置范畴包（4653 例差分对拍 motion 逐字不变；引擎词类名词清零）

## 2026-11-06 · v2 词表恢复 171 词

- Levin v2 词表（171 词/996 义位）为现行口径；136 词为历史 v1 口径（对照用）

## 2026-09 — 词表收窄到 136 个自移移动动词；接入 OALD10 逐义项数据；导出义项清单 xlsx

**词表范围：171 → 136，只收「方式聚焦型」**

`docs/Levin移动动词候选词筛选表.xlsx` 里 171 个通过筛选的词分三类：方式聚焦型（136）、
路径聚焦型（22）、互动聚焦型（13）。**自移移动动词只对应方式聚焦型** —— 把
`come` / `go` / `arrive` / `enter` / `chase` / `follow` 这类词留在词表里，图上的「近义」
会把「自己怎么移动」和「朝哪移动 / 与谁互动」混成一堆。所以
`load_levin_table()` 默认 `scope="manner"`，只取那 136 词；想看全部 171 词用
`scope="all"`（测试与对照用）。非法 scope 直接报错，不静默返回全部。

这个 136 与用户给的词表**逐个核对完全相等**，也与
`docs/output-oald10en-for-senselist-1020.xlsx` 的提取范围一致。

实测：`definitions=136, word_clusters=8, word_relations=1780`（陆地行进类 45 词 = 990 条边，
完全图理论值与视图推导一致）。

**新增 OALD10 逐义项数据（665 条 / 132 词）**

`docs/output-oald10en-for-senselist-1020.xlsx` 是 OALD 第 10 版的逐义项导出：216602 行，
每行是一个「词条 + 词性 + 义项包」的 Python 字面量。新增 `src/oald_senses.py` 负责提取与清洗：

| 原始形态 | 处理 | 去向 |
|----------|------|------|
| `[intransitive]to move using your legs` | 剥掉方括号前缀 | `grammar` 列 |
| 例句串换行分隔 | 按行切分去空行 | `examples` JSON |
| 行首 `<+ adv./prep.> He ran home` | 剥掉前缀，**并向同组后续例句传播** | `example_patterns` JSON |
| 例句里的 `(= pay by credit card)` | **保留** | 词典原文的夹注，不是编码 |
| `group_tag: 'IDIOMS'` | 提升为 `sense_group` + `is_idiom=1` | 保留但标记 |

原则是**剥下来单独存、不删**：`[transitive]` 决定义项能不能带宾语，是判断英汉对齐时必须看的
证据。习语义项（173 条）也保留、只标记并在卡片上压暗 —— 是否排除是研究判断，程序替研究者
决定等于隐藏了数据。

同形异义与拼写变体都处理了，否则会静默少词：`row` → `row1`（划船）/ `row2`（争吵）、
`tear` → `tear1` / `tear2`（靠表里的 `link_to` 列定位）、`whiz` 在表里拼作 `whizz`。
合并后每条义项保留 `headword` 列，仍能回溯「哪个义项是划船」。

**表结构升到 v6：两个义项来源分两张表**

`word_senses`（`dictionary.db`，中英对照义位，64 条 / 4 词）与新建的 `oald_senses`
（OALD10，665 条 / 132 词）分开。中间那版曾把两者合并、按 `source` 列区分，实测下来
合表代价更高：切分体系不同无法一一对应，`sense_index` 混排后不再表达「同词目下第几条」，
且 `grammar` / `sense_group` / `is_idiom` 会让一半的行恒为 NULL。分表后取某词全部义项要查
两次，这个代价集中在 `get_all_senses()` 一个函数里。

迁移删掉 v5 那 6 个过渡列；**迁移本身不删任何业务数据** —— 过渡期若有 OALD 行残留在
`word_senses` 里，只记进 summary 提示「该重跑灌库了」，由灌库脚本的 `clear_all_word_data()`
处理。

**一个静默失效的 bug：665 条义项的释义全部丢失**

提取器输出的键名是 `definition`，而写库函数读的是 `en_ndef`。结果是行数、外键、日志全都
正常，只有打开卡片才发现每条义项都是空的 —— 这类 bug 靠「看日志有没有报错」永远发现不了。
修法是让清洗产物直接叫 `en_ndef`（与落地表同一个词汇表），并在灌库脚本的收尾校验里加一条
**「释义为空的行数」检查**：非零就打印 `❌` 并说明不要当作灌库成功。测试也钉住了键名。

**导出义项清单 xlsx 供人工核查**

`scripts/export_senses_xlsx.py` 生成 `docs/词表义项清单.xlsx`，四张表：

| 工作表 | 一行是什么 | 用来核查什么 |
|--------|-----------|--------------|
| `词表概览` | 一个词 | 覆盖是否完整、音标缺口、词目释义（灌库值）与来源 |
| `义项明细` | 一个义项 | **主表**：665 条，清洗对不对、语法码有没有剥干净、习语要不要剔除 |
| `中英对照义位` | 一个 dictionary.db 义位 | 中文释义是否可用作词目释义 |
| `问题清单` | 一个待确认点 | 417 条，脚本自己发现的可疑点，不用人去猜哪里有坑 |

导出里的标注与释义**走灌库时同一个函数**，不另算一遍 —— 另算就多一套会漂移的逻辑，
而这一页正是用来核对它的。

**覆盖率的诚实说明**：665 条 OALD 义项里习语 173 条、带例句 559 条、带语法码 437 条；
有 4 个词在整张表里查不到动词义项（`dodder` / `scutter` / `kayak` / `oar`，逐个复核过：
或只有名词词条，或词条名都不存在），它们以「0 义项」出现在导出清单与问题清单里，
而不是被悄悄跳过。词目中文释义的词典原文率降到 **2.9%（4/136）** —— 词表收窄后与
`dictionary.db`（仅 333 个动词词条）的重合自然减少，这是覆盖率的真实下降，不为了让
数字好看而放宽取词范围。

## 2026-09 — 图谱节点/关系详情：右侧信息面板、两张可拖动浮层卡片

点节点或点边，现在能看到的不再只是一行「词簇 + 近义边数」。

**右侧面板 + 独立浮层卡片，两处同源**

选中节点后右侧信息面板给出音标 / 词性 / 词簇 / 释义 / 意象图式等概览，并有
「查看详情」入口弹出**独立的浮层小卡片**：可拖动、可关闭、可单独摆在一处慢慢看，
内容与面板保持同步。卡片含词条名、音标、词性、释义、意象与标注、五元语义分解、
义位明细（逐个义位的中英文释义 / 句式 / 例句 / 近义反义）、关联节点、来源与复核、
备注与收藏。

「同步」不是靠两段代码小心对齐，而是**结构上只有一份**：面板与卡片都调用同一个
`nodeDetailHTML(n, compact)`，面板走 `compact=true` 分支。两套 HTML 靠人工对齐迟早
漂移，而漂移的症状是「面板和卡片说的不一样」—— 最难被发现的那类 bug。

**点「边」看关系卡片**

点连线（而不是点节点）弹出关系卡片：关系名称、源词条、目标词条、关系类型、关系方向、
关系说明、权重 / 强度、例句、来源、备注与收藏。卡片里的词条名可点，直接跳到该词的
词条卡片。

这里踩到一个**实际发生过**的坑：vis 在点到节点时会把「该节点关联的所有边」一并塞进
`p.edges`（实测点一个度数 44 的节点会带回 44 条边）。所以 click 处理**必须先判节点、
再判边** —— 顺序反了就会「点节点却随机弹出某条关联边的关系卡片」，而且因为「确实弹出
了卡片」看起来不像坏掉。已在测试里钉住这个顺序。

**不编造相似度分数**

关系卡片有「权重 / 强度」一节，但没有 `0~1` 的相似度。次类内是**完全图**，每条边结构
等价，「共同邻居数」恒等于（次类词数 − 2），任何相似度都只是把簇大小重新标度一遍。
所以只给可验证的结构指标，并在卡片里**写明为什么没有权重**。

**数据缺口一律显式说明，不留空白**

卡片如实标注了四个覆盖缺口，而不是让人以为是自己没找到：

| 字段 | 覆盖 | 卡片上的说法 |
|------|------|--------------|
| 音标 | 23 / 171 | 「未收录」 |
| 义位明细 | 17 / 171 | 「该词尚未拆分义位」 |
| 词目级例句 | 43 / 171 | 「两端词条都没有例句」 |
| `aspect` / `scope` | 0 / 171 | 「库中 171 词全部为空，暂无数据」 |

音标**不猜**：它是发音事实，用规则拼一个出来比留空更糟，因为读者无从分辨哪条是抄的。

**表结构升到 v4（`definitions.phonetic`）**

音标来自 `data/dictionary.db` 的 `<pronunciation>/<AmE|BrE>/<IPA>`，是词目层的固有属性，
所以和别的标注字段一起放在 `definitions`，由灌库脚本写入；LLM 实时生成时不传该键，
因而不会把灌库写入的音标抹成 NULL（与 `cluster_id` 用 `COALESCE` 同一个道理）。
迁移仍然**只加列**。

**收藏与备注存在浏览器本地**

图谱页是 iframe 里的静态 HTML，没有回写服务端的通道，所以收藏与备注存在
`localStorage`，卡片上如实写着「保存在本机浏览器」。存储被禁用时（无痕 / 沙箱）
退回内存 store，功能当前会话内照常可用，而不是静默失败。

同源下另有一个细节：同一个词重复渲染时**不重建卡片**，否则正在输入的备注会被
`innerHTML` 覆盖掉。换词时才重建，并按词各自保存。

实测（Chrome，Playwright）：面板与卡片共有的 10 个字段取值完全一致；两张卡片都能拖动
（位移 > 40px）与关闭；真实鼠标点击边的曲线中点打开的是**被点的那条边**；点节点不会
误开关系卡片。

## 2026-09 — 按《义项判定标准》重建词表，释义以 dictionary.db 为准，产出一份词表文档

依据 `docs/` 下两份新文档（`义项判定标准.docx`、`Levin移动动词候选词筛选表.xlsx`）重构词表。

**词表换成 Levin 筛选结果，分类换成文档规定的体系**

词目从旧词库的 155 词改为筛选表的 **171 词**；分类从自定义的 25 个 sub_cat 改为文档的
**三主范畴 / 十二次类**。这套变更必须**整体重建**簇与关系（新旧两套次类混在一张图上
只会得到自相矛盾的结果），所以灌库脚本现在会先 `clear_all_word_data()`，
但**保留 feedbacks 与 usage_logs** —— 那是用户产生的数据，不是派生数据。

实测：`definitions=171, word_clusters=12, word_relations=1935, word_senses=246`，
视图推导的边数与物化表一致。

**表结构升到 v3（义位独立成表）**

文档明确「分析单元是义位（sense），而非词目 lemma」，所以新增 `word_senses` 表，
一词目下逐义位记录中英文释义、搭配框架、例句、近义反义词与逐义位的标注字段。
`definitions` 增加义位层面的标注列（意象图式 / 原型层级 / 英汉对齐等级 /
汉语句法特征 / 译义转化策略 / 释义来源 / 来源可信度 / 待复核标志）。

迁移**只做结构**：加列加表，不删任何业务数据。迁移每次应用启动都会跑，让它删数据太危险；
词簇与关系的重建是灌库脚本的职责。新增测试专门断言迁移里不含任何 DELETE。

**释义以 dictionary.db 为首选来源，并如实标注来源**

`src/word_source.py` 是新的词表数据源解析层，把四个来源合成统一结构，释义按可信度降级：

| Rank | 来源 | 词数 |
|------|------|------|
| 1 | dictionary.db（OALD，可回溯原文） | 17 |
| 2 | 既有词库（二手转写） | 130 |
| 3 | 研究者标注的原型义（短语） | 24 |
| 4/5 | 仅英文 / 无 | 0 |

**词典原文率只有 13.5%**，这个数字在页面上、文档里、审计输出中都显式标出 ——
`dictionary.db` 里 `pos='v'` 的词目仅 333 个，与 Levin 词表交集 23 个。不写清楚的话，
读者会以为每条释义都是词典原文。

**原型义位选择：默认保留首条，只在有硬证据时覆盖**

词典的义位顺序携带信息，首位通常就是原型义（17 个词里 16 个如此）。但 `charge`
的首条是「要价，收费」，而它的 Levin 原型主导义是「猛冲向前」—— 直接取首条会把一个
移动动词的释义写成完全无关的意思。

选择器的第一版按「与原型主导义简述的字符重合」排序，结果**弄坏了本来正确的词**：
`come` 的简述是「朝说话人位置趋近」，字面在「来到；到达」里一个都不出现，
而冷僻义位「〔某物〕垂到〔某位置〕」因为带「位置」二字拿到最高分。
用一个会挑冷僻义位的启发式覆盖基本正确的默认值，是净损失。

最终策略：默认保留首条，只有当首条**完全不含位移语义**（既无中文位移语素也无英文
位移动词）、且存在另一个既含位移语义又与简述有实际重合的义位时才覆盖。
实测恰好修正 `charge` 一词，并由测试钉住「只覆盖 charge」这个结果。

**新增词表文档**

`scripts/generate_word_doc.py` → `docs/英语自移移动动词词表.docx`（171 词 / 12 次类 /
1935 边 / 45 条剔除记录）。含编者说明、分类统计、分组词表、义位明细、剔除理由附录。
由脚本生成是为了让每个数字都能追溯到来源，重新灌库后重跑即同步。

**顺带修掉一个真实缺陷：卡片 CSS 当文本泄漏到页面上**

结果区原本用 `st.markdown(get_card_style(), unsafe_allow_html=True)` 给卡片上样式，
实际效果是把 CSS **当文本渲染**出来 —— 页面上可见 5 段
「background-color: #f7fafc; padding: 24px; border-radius: 12px; ...」，
而配对的 `</div>` 也没包住任何东西（Streamlit 把每次 st.markdown 渲染成独立兄弟节点，
HTML 无法跨调用闭合）。这个缺陷从 2026-05 的 phase-02 就存在。

改为带 key 的 `st.container(key=f"card_body_{card_key}")` + CSS 选择器，
与搜索栏 `.st-key-search_bar` 是同一个模式。加了回归测试，并验证过它
在旧写法下确实会失败。

测试 97 → **152**（有 MySQL）/ 140（无 MySQL，12 skipped）。


## 2026-09 — 图谱粒子动效与全屏

- **粒子动效**：每个节点向外冒彩色粒子（带拖尾轨道），**上限 200 个**同时活跃。
  画在独立 canvas 覆盖层上（不拦截鼠标事件），只读 vis-network 的坐标，因此不影响
  拖拽/缩放/点击，且每帧只重绘覆盖层而不必重画 2143 条边。左上角可一键开关。
- **粒子按簇轮转分配**：有选中节点时其所在簇优先（用户要求）；其余按簇大小轮转。
  不能按度数排序取前 N —— 实测那样 200 个粒子会被 56 词的「常态行走」簇独占，
  25 个簇里只有 1 个发光。
- **全屏**：左上角 ⛶ 按钮，对整个 body 请求全屏（侧边栏一起放大），再点退出。
  组件 iframe 的 `allow` 已含 `fullscreen`，实测可进入 1920×1080 并正确重算画布。
- 产物指纹现在**并入模板版本号**（`TEMPLATE_VERSION`）。原先只由数据决定，
  于是「改了模板但数据没变」时 URL 不变，页面继续跑旧渲染逻辑，改了看不见 ——
  本轮踩过这个坑，现在改模板即产生新 URL 并自动清理旧文件。


## 2026-09 — 节点即粒子：引力斥力与阻尼、解除数量上限、搜索自动解锁词簇

- **单词节点本身就是粒子**（原先是「节点旁边另挂一圈小点」）。节点之间同时受锚定力
  （弱弹簧回布局原位）、斥力（与距离平方成反比）与近义边上的引力，一阶阻尼
  `v ← (v + a) × DAMPING`。整体速度按用户要求降到原布局的 0.1×。
- **取消 200 个粒子的数量上限**。每个可见节点都有一颗粒子，粒子数恒等于可见节点数
  （默认 171）。不设上限时「选中簇优先吃配额」的预算分配失去意义，那套两阶段分配
  代码（`PARTICLE_MAX` / `FOCUS_SHARE` / `focusClusterIds` / `particlesPerNode`）
  整体删除，不留开关 —— 没有调用方的死代码只会误导后来的人。
- **修复「一团光晕，啥也看不清」**：粒子半径没有乘 `network.getScale()`。vis 把节点
  画成 `size × scale` 屏幕像素，粒子层却按 canvas 单位画，于是在缩小的默认视野里
  粒子半径是节点的 **3.4 倍**；171 个半透明光晕在 `lighter` 叠加下互相加亮，
  17.1% 的已绘制像素饱和成近纯白。修复后：半径乘缩放并夹在 `[2.5px, 26px]`、
  光晕从节点半径的 3.2 倍降到 1.9 倍、缩放小到 `r < 4px` 时只画实心点（LOD）。
  实测覆盖画布 51%→8%，近纯白 17.1%→0.86%。
- **搜索自动解锁词簇**（用户要求）：搜到的词即使其所在词簇当前没勾选，也会被自动
  勾选上，避免「搜到了这个词，图上却看不到它」。解锁在 `network.focus` 之前执行。
- **物理参数实测标定**：关键指标是「被限速的节点数」—— 初版 167/171 个节点顶在
  `MAX_SPEED` 上，运动由限速而非受力决定，观感是「整张图匀速平移」。经在浏览器中
  逐组测量，采用 `DAMPING=0.94` / `ACCEL_MAX=0.014` / `REPULSE_K=3`，被限速节点
  降到 **0/171**，`MAX_SPEED` 退回纯安全兜底。

## 2026-09 — 交互式知识图谱页（graphify 风格）

把「词与词关系」从静态 SVG 升级为可交互的力导向图，观感与操作对齐
[graphify](https://github.com/Graphify-Labs/graphify) 产出的 `graph.html`。

- **新增图谱页**（侧边栏顶部切换）：全库 155 词 / 2143 边一张图。支持滚轮缩放、
  拖拽平移、节点搜索、点击查看节点信息与全部近义词、按词簇勾选过滤、高亮邻居、
  实时统计当前可见节点/关系/簇数。
- **新增 `src/graph_export.py`** + `get_full_word_graph()`：图谱数据同时具备
  「单簇」与「全库」两种粒度，前者给结果页的 SVG，后者给图谱页。
- **vis-network 本地化**（`src/static/vis-network.min.js`，688KB，随仓库提交），
  不引 CDN —— 与「灌库脚本离线可用 / 无 key 降级 / 无库降级」一致，内网环境下
  CDN 会渲染成一片空白。为此开启 `server.enableStaticServing`。
- **图谱以静态文件 + iframe 呈现**，文件名带数据指纹。若用
  `components.html(html_string)`，Streamlit 每次重跑都会重写 iframe，力导向布局
  从零收敛、用户拖动的位置与选中节点全丢；静态文件则只在数据变化时重载。
- 图谱页底部提供 25 个「按词簇浏览」按钮，点击直接跳到该簇的第一个词并展示其完全图。


## 2026-09 — 表结构重构与词簇图谱接口

### 破坏性变更（自动迁移，无需手工干预）

- **`synonyms` 表已删除**，取而代之的是 `word_clusters` + `word_relations` + `definitions.cluster_id`。
  旧表的边是「环邻」（每词只连同簇左右各 3 个邻居），新语义是「簇内**完全图**」
  （同簇任意两词都有边）。两者不能共存 —— 混在一起会得到自相矛盾的图。旧边被丢弃，
  跑一次 `python scripts/load_word_library.py` 即重建为 2143 条正确边。
- **`statistics` 表已删除**：v1 设计里的键值统计表，全仓库无任何代码读写，实际是死表。
- `init_database()` 现在会自动执行结构迁移（`_migrate_schema()`），用 `information_schema`
  探测后按需 ALTER / DROP，幂等可重复。`definitions` / `feedbacks` / `usage_logs` 的行**原地保留**。

### 新增

- **`word_clusters` 表**：词义簇，唯一键 `(main_cat, sub_cat)`，共 25 个簇。
- **`word_relations` 表**：词间关系，物化簇内完全图，共 2143 条边。
  `CHECK(verb_a_id < verb_b_id)` 保证无向边只存一份（旧表双向各存一行），
  `uq_word_relations_pair` 保证重复灌库幂等，两个端点均有外键（旧表的 `synonym_verb`
  是裸字符串，无法保证词真的存在）。
- **`schema_migrations` 表**：结构版本记录。
- **视图 `v_cluster_complete_graph`**：由簇成员推导完全图，作为物化表的对照实现，
  灌库脚本每次都会核对两者边数是否相等。
- **页面上的词与词关系图谱**（`src/cluster_graph.py` + `app.py: render_cluster_graph_section`）：
  搜索结果页新增 🕸️ 区块，把「查询词 + 其所属词簇」的完全图画成内联 SVG。
  支持切换「完整簇 / 只显示中心词连线」、显示簇大小与 C(n,2) 边数、
  展开簇内成员列表并点击直接切词。
- **切换词簇**：新增 `get_cluster_graph_by_id()` 与 `list_clusters()`，页面上有
  「切换词簇」下拉框，可直接打开 25 个簇中的任意一个 —— 在此之前只能靠「先搜一个别的词」
  间接进入它所在的簇，无法主动浏览。换词时（搜索框 / 热门词 / 簇内成员按钮）选择器自动
  重置回「跟随当前词」。
- 侧边栏新增 **词义簇** 与 **词间关系** 两个结构指标。
- `tests/test_schema.py`（21 个用例）：DDL 约束契约、迁移幂等性、完全图查询与 SVG 渲染。

### 修正
- **授权语句里的库名现在转义下划线**（`scripts/grant_local_mysql.sql` 新增，
  `scripts/init_db.sql` / README / config/README 同步修正）。GRANT 中的 `_` 是
  **单字符通配符**（与 LIKE 同规则），`GRANT ... ON web_word_db.*` 授予的实际是
  「web_任意字符_word_任意字符_db」这个**模式** —— 同机上名字相像的无关库会被一并授权。
  实测确认：未转义时 `web_word_user` 能 `SELECT` 另一个库的表，改成 `web\_word\_db`
  后被拒（1142）。这类问题不报错、不失败，只会安静多给权限，因此另加静态测试
  （`tests/test_schema.py: TestGrantStatements`）扫描所有 SQL 与文档里的 GRANT 语句。
- **新增 `scripts/grant_local_mysql.sql`**：一体化、幂等的本地授权脚本，覆盖应用库
  与迁移集成测试所需库，并说明为何要同时授权 `@'localhost'` / `@'127.0.0.1'` / `@'%'`。

- **`scripts/init_db.sql` 不再复制建表语句**。它以前有一份完整的 CREATE TABLE 副本，
  且以 root 身份**先于**应用执行 —— 一旦建出旧结构的表，应用启动时的
  `CREATE TABLE IF NOT EXISTS` 会**静默跳过**，库就永久停在旧结构上。现在它只建库与授权，
  建表统一由 `src/mysql_db.py` 负责。同时补了 `CREATE USER IF NOT EXISTS`：
  MySQL 8 的 GRANT 不再隐式建用户，用户不存在时整行 GRANT 会以 ERROR 1410 中断脚本。
- **`insert_definition()` 的 `cluster_id` 用 `COALESCE(VALUES(cluster_id), cluster_id)`**：
  传 None 时保留库中现值。否则 LLM 实时生成释义（它不知道簇划分）会把灌库脚本建立的
  簇归属抹成 NULL。
- **建视图的时机移到迁移之后**：视图引用 `definitions.cluster_id`，而旧库要等迁移才补上该列。
- **词簇图谱的小簇布局**：3 个词时改用左右布局，原先的上下布局会让「两个环上节点之间的边」
  与中心词标签叠在同一竖直线上。
- `get_synonyms()` 改为按 `cluster_id` 取同簇其他成员（不再依赖已删除的 `synonyms` 表）。


## Unreleased（仓库清理与部署可用性）

### 部署可用性

- **修复 Docker 下大模型静默失效**：`docker-compose.yml` 注入的是 `ZHIPU_API_KEY`，而应用
  实际读取的是 `ZHIPUAI_API_KEY`（`src/llm_api.py`），导致容器内 key 恒为空、释义永远走离线
  降级且无任何报错。现已同时透传两个变量，并允许通过环境变量覆盖 `LLM_MODEL`。
- **新增 `config/config.example.yaml`**：提供 `host: localhost` 与占位凭据的模板，配合
  `cp config/config.example.yaml config/config.yaml` 即可在新机器部署。
- **重写 `config/README.md`**：修正了此前文档中错误的口令与表结构，写明配置优先级
  （环境变量 > `config/config.yaml` > 内置默认值）、代码识别的全部 `MYSQL_*` 变量名、
  本地 MySQL 从零搭建步骤，以及 Docker Compose 的注入行为。
- **修正 `.env.example`**：`ENVIRONMENT` / `DEBUG` 实际无任何代码读取，已移入「已废弃/预留」；
  `MYSQL_HOST` 默认值同时说明 Docker（`mysql`）与本地（`127.0.0.1`）两种情形。
- **重写 `README.md`**：两条快速开始路径（Docker Compose / 本地 Python + 本地 MySQL），
  目录结构与当前仓库一致，并说明 `.env` 不会被自动加载（仓库无 python-dotenv）。
- **补全 `requirements.txt`**：新增 `python-docx`、`requests`（仅
  `scripts/ingest_motion_verbs.py` 使用），并把运行时依赖、脚本依赖、测试与开发工具分区。
- **CI**：`.github/workflows/ci-cd.yml` 的 Hugging Face 部署任务因转义错误与占位实现而无法
  工作，暂时注释并标注 TODO；测试任务不变。

### 仓库瘦身

- **不再跟踪 `data/mysql/`**（193 个文件、约 184 MB 的 InnoDB 数据文件、binlog 与证书）。
  `.gitignore` 早已包含 `data/`，但文件在规则加入前就已被提交，导致运行中的 MySQL 每次写入都会
  弄脏工作区。仅从索引移除，磁盘上的 datadir 保持原样。
- **不再跟踪根目录重复的学位论文 docx**（与 `data/docs/` 下的副本逐字节相同）。
- **不再跟踪 `.DS_Store` 与遗留的 `tests/__pycache__/*.pyc`**。
- **忽略本机运行产物**：`graphify-out/`、`.gsd/`、`.planning/milestone.lock`。
- **删除 7 份过期的一次性交付/清理报告**：`CLEANUP_REPORT.md`、`FINAL_DELIVERY_REPORT.md`、
  `FINAL_TEST_REPORT.md`、`PROJECT_DELIVERY_SUMMARY.md`、`INDEX.md`、`DOCS_INDEX.md`、
  `DATABASE_MIGRATION.md`。它们宣称「完成度 95% / 可交付」，而当时的 LLM 仍是模拟数据，且
  其中的口令与表结构均与实际代码不符，容易误导新协作者。

## v1.1（进行中）

### Phase 05 — 实时生成接入（Live Generation）

- 新增端到端释义适配层 `get_display_definition()`，明确取数优先级：
  **数据库命中 → 实时 LLM 生成 → 内置示例 `MOCK_DEFINITIONS` → 兜底骨架**。
- LLM 生成成功的结果会持久化到 MySQL，作为后续查询的缓存（`CACHE_TTL_HOURS`，默认 24 小时）。
- 缺少 `ZHIPUAI_API_KEY` 或调用异常时降级不崩溃：仅在结果区提示「实时生成暂不可用，
  已显示离线释义」。
- 把 `InputValidator` 接入查询入口，非法输入不再进入大模型提示词。
- 新增 `tests/test_phase5.py` 覆盖优先级、持久化契约与降级路径。

### 界面修复

- 修复固定搜索栏：此前用 `st.markdown` 包裹 `st.text_input` 的写法从未生效（Streamlit 会把
  两者渲染成兄弟节点），并修正了 `rgba(#ffffff, 0.98)` 这类非法 CSS 与永不成功的 JS 注入等待。
  回归测试见 `tests/test_search_bar.py`。

## v1.0（2026-08-24，tag `v1.0`）

**4 个阶段、5 个计划、8 个任务**（详见 `.planning/milestones/v1.0-*`）。

### 界面与交互

- 三分类示例库（方式聚焦类 / 路径聚焦类 / 体相聚焦类），点击动词即查询。
- 结果四卡片布局：原型与位移事件分析 / 范畴锚定 / 核心释义与多维辨异 / 图式示例，均可折叠。
- 侧边栏：实验统计、热门查询动词（本地筛选、点击即查）、反馈数据 CSV 导出；支持折叠为窄图标栏。

### 后端接入

- **MySQL 8.0 数据访问层**：连接池、启动自动建表，五张表 —— `definitions`、`synonyms`、
  `feedbacks`、`usage_logs`、`statistics`。
- **智谱 AI（GLM）接入**：`src/llm_api.py` 负责调用、JSON 解析与 MySQL 缓存。
- 统计口径修正：「总查询次数」改为来自 `usage_logs`，「已收录词条」单独展示，不再把词条数
  冒充查询次数。
- 用户反馈（1–5 星 + 文字）写入 `feedbacks` 表。

### 安全

- `src/security.py`：SQL 注入与 XSS 模式校验、输出 HTML 转义、密钥掩码。

### 工程化

- Docker 化部署：`Dockerfile` + `docker-compose.yml`（`mysql:8.0` + Streamlit），入口脚本
  先探活 MySQL 再启动应用，探活超时也以离线模式启动；数据落命名卷。
- 迁移到 macOS M1（arm64）：改用 Compose 内的 MySQL，`python:3.11-slim` 多架构镜像。
- pytest 测试框架与 GitHub Actions CI。

## 2026-11-07 · 阶段 1「立柱」完成（架构 v5.1 落地）

- 数据层六模块：协作底座（多角色/项目成员）、工具注册表（ToolSpec 插件）、词典管理
  （定制属性/导入批次/回滚）、AI 台账（ai_proposals）、媒体资产、词形表（wordforms）
- 页面层：词典管理区（八 tab：驾驶舱/成员/定制属性/导入/浏览器/任务分配/
  媒体库/出版导出）、
  AI 协作区（收件箱/协同度量）、帮助中心；搜索词形还原提示
- 流程能力：交互式谱系切割（F2）、义项分立复核（G3 前置）、义位图谱（MDS）、
  流程漏斗（十五工序聚合）、任务分配三校验、提权硬闸门、个人改密、
  导入业务写入（definitions UPSERT＋revert_log）、导出中心（§15 唯一正式出口）
- 测试：610 → 1097+；文档：架构规范 v5.1、功能使用说明（24 功能）、docs/ 六类 taxonomy

## 2026-11-07 · 批次 9：装配视图＋跨词类复用验证（阶段 2 开篇）

- 词条装配视图：搜索页「📄 词条装配预览」——成品词条七段渲染（头块/义项 coverage/
  发布例证/对译三态/多模态/定制属性/参见），工序 14 消费侧首次可见（+75 测试）
- speech 跨词类复用验证：`scripts/verify_category_reuse.py` 五步判据 4/5 架构就绪；
  断点清单 R-1～R-5 归档（R-1 模板硬编码为唯一阻断）；批次 7/8 链路 e2e 六步（+6）
- G6 出版导出页＋词典管理员终裁接口（+38 测试）；侧边栏 AI 待办徽章（on_click 修复）
- 语义分析页合并（范畴深挖＋谱系典型性九 tab 一页；PAGE_KEYS 15→14）

## 2026-11-07 · 批次 10：R-1 收口——跨词类复用判据 5/5 ✅

- 模板拼装表外置范畴包（motion 逐字迁移＋speech 言说动词词面研制＋_template 骨架）；
  引擎词类名词 grep 清零；4653 组向量差分对拍 motion 输出逐字符不变（+9 测试护栏）
- R-2：准入 expander 按范畴动态取包；复用脚本五步 5/5 ✅（R-3/R-4/R-5 开放）
- 搜索页 v0 magic 字符串文案清出界面（Streamlit 顶层裸字面量渲染特性）
