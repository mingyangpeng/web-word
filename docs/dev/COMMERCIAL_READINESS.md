# COMMERCIAL_READINESS.md —— 商业就绪清单（部署/运营前的检查与缺口账本）

> 2026-11-17 批次 62 夜班商业化盘点建立。目标：把「研究原型」与「可对外运营」
> 的差距显式化——每项标【已就绪】/【本轮完成】/【挂账】。接手者先读本文。

## 一、安全

| 项 | 状态 | 说明 |
|---|---|---|
| 登录口令存储 | 【已就绪】 | pbkdf2_sha256＋每用户随机盐（150000 迭代）；哈希不出数据层 |
| 登录暴力破解防护 | 【本轮完成】 | 同用户名 15 分钟窗口失败 ≥5 次锁定（进程级内存字典，`users_db._login_failures`）；锁定态返回与密码错同口径 None（防账号枚举）；成功清零；重启窗口重置（fail-open） |
| 账号枚举防护 | 【已就绪】 | 无此用户/密码错/已停用统一 None；哑元哈希等成本（防时序枚举） |
| 内置 admin 弱口令 | 【挂账·运营前必做】 | bootstrap 凭据 admin/admin123 是公开的（代码注释里写着）——上线前**必须改密**（改后 is_using_default_password 翻 False）；新机部署流程应把「首登改密」写进运维手册 |
| SQL 注入 | 【已就绪】 | 全仓参数化（占位符）审计通过（批次 52 review）；LIKE 通配符转义（data_pages） |
| XSS | 【已就绪】 | 用户生成内容渲染前 `_html_escape`；Streamlit 组件自带转义 |
| CSV 公式注入 | 【已就绪】 | 导出/预览统一走 `security.sanitize_csv_dataframe` |
- 会话超时【已闭环（批次 64，批次 72~75 加固）】："记住我"已落地——src/session_db.py 会话表（token 只存 SHA-256、TTL 30 天滑动续期、可撤销）+ cookie 同源桥 + 登出双清 + 改密轮换；HttpOnly 不可得（JS 写 cookie）由高熵不透明 token + 服务端撤销兜底；「登出其他设备」自服务入口已上（侧边栏）。批次 72~75 加固：恢复失败闩锁（拒绝不再逐轮重放审计）＋双态解析（MySQL 瞬时故障 ≠ 无效 token——库抖动不落闩不留误导审计，resolve_session_checked）＋恢复成功即重写 cookie max-age（活跃用户与 DB 滑动续期对齐）＋恢复落地当轮生效＋改密清 _remember_token＋应用层 15+6 测试锚（test_session_restore.py / test_session_db.py）
| CSRF | 【可接受】 | Streamlit websocket 协议自带 token；无自建 REST 写面 |
| API key 存储 | 【挂账·权衡项】 | llm_providers.api_key 明文入库（批次 11 管理决策：单机研究工具）；多人共库部署前应改加密列（Fernet＋.env 主密钥） |

## 二、滥用防护

| 项 | 状态 | 说明 |
|---|---|---|
| 匿名查询日配额 | 【本轮完成】 | 未登录用户 100 次/天（`ANON_DAILY_QUOTA` env 可调）——`search_verb` 入口拦截，60s 计数缓存；登录态不限 |
| 查询审计 | 【已就绪】 | usage_logs 逐笔落库（user_id 归因 FX-27）；匿名= NULL 不冒充 |
| 上传限制 | 【已就绪】 | 媒体上传白名单＋魔数嗅探＋50MB 上限（批次 8）；导入 20MB 解析上限 |
| 操作审计 | 【部分】 | settings_audit（工具运行层）/revert_log（导入）/module_plugins.enabled_by 有留痕；页面/功能开关（page_plugins）留痕已带 enabled_by/enabled_at；**已闭环（批次 62 夜班）**：login_audit 表持久化每次登录尝试（用户名/成败/原因）——限速器同层写入，审计故障 fail-open 不拦登录 |

## 三、部署与运维

| 项 | 状态 | 说明 |
|---|---|---|
| 一键部署 | 【已就绪】 | `./start` 八步幂等流（Docker 自愈/env 校验/端口预检/两段式启动/健康等待/61 表锚点） |
| 数据随仓分发 | 【已就绪】 | 部署快照 `./start snapshot`（新机 clone 即带业务数据） |
| 灾备 | 【已就绪】 | `./start backup`（保留 14 份）/`restore`（61 表锚点校验） |
| 公网暴露 | 【挂账·上线前必做】 | compose 映射 `0.0.0.0:8501`——公网部署须改 `127.0.0.1`＋前置 Nginx/Caddy TLS；HTTPS 终结在反代层 |
| 平台级开关 | 【本轮完成】 | 页面级 17 页＋功能级 8 项开关（users_admin「🧩 页面与功能开关」段）＋模块级五构件——商业化按租户裁剪功能的配置面已具备 |
| 多租户隔离 | 【挂账·远期】 | 当前单库单租户（所有用户共享数据）；SaaS 化需行级租户列或库级隔离——是架构级工程，非配置 |

## 四、合规与数据

| 项 | 状态 | 说明 |
|---|---|---|
| 用户数据删除 | 【已就绪】 | 停用≠删除（提交记录 FK 引用）——「删除用户」需求出现时做匿名化而非物理删 |
| 释义来源分级 | 【已就绪】 | OALD 审校/二手转写/AI 生成如实标注（来源徽章）——版权合规的产品化表达 |
| 语料授权 | 【挂账】 | enTenTen21（Sketch Engine）商用许可需单独确认；OALD 词条数据的商用授权在 G6 出版闸门（license_checked）已留痕 |
| 隐私 | 【基本】 | 收集项：用户名/显示名/查询词/反馈文本——无邮箱/手机号；上线前补隐私声明页 |

## 五、夜班（批次 62）完成的商业化项汇总

1. **登录失败限速**：15 分钟窗口 5 次失败锁定（`users_db` 内存限速器，verify_login/verify_login_full 双路生效）
2. **匿名查询日配额**：100 次/天（`ANON_DAILY_QUOTA` 可调），`mysql_db.anonymous_query_count_today`＋`search_verb` 入口闸
3. **页面与功能开关**：见 `src/page_plugins.py`（批次 62 主体提交）
4. 本清单建立

## 六、上线前必做（运营 checklist）

- [ ] 改内置 admin 密码（公开凭据）
- [ ] compose 端口改 `127.0.0.1` ＋ 反代 TLS
- [ ] `.env` 三键强度复核（MYSQL_ROOT_PASSWORD 等）
- [ ] 语料/词典数据商用许可确认（enTenTen21 / OALD）
- [ ] 隐私声明页
- [ ] 登录审计表（可选：失败尝试持久化，当前为进程内存）
- [ ] API key 加密列（多人共库时）
