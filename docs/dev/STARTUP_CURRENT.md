# 当前项目启动方式（2026-12-15 实测确认）

## 一句话

**标准启动 = Docker 容器路线**：`./start`（前提：Colima 已起）。
访问 `http://127.0.0.1:8501`。**不使用本机系统 MySQL**。

---

## 一、当前实际状态（2026-12-15 10:23）

| 项 | 状态 |
|---|---|
| Colima | 运行中（macOS Virtualization.Framework，aarch64） |
| `web-word-app` | healthy，端口 8501 |
| `web-word-mysql` | healthy，127.0.0.1:3306 |
| 页面健康 | 200 |
| 本机系统 MySQL | **已停止**（`state = not running`） |
| 应用连接的库 | 容器内部 hostname `mysql`，即容器 MySQL |
| 标注数据 | feature_codings 16122 / members 290 / senses 801 |

---

## 二、日常启动（服务已停时）

### 情况 A：Colima 没 running（最常见，隔夜后）

```bash
export PATH=/Users/nancy/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
colima start          # 约 20 秒
cd /Users/nancy/web-word
./start                # 自检＋起容器＋健康确认
```

**关键**：必须把 `~/.local/bin` 放在 PATH 最前——那里是 lima 2.3.0。
系统 `/usr/local/bin/colima` 是 v0.9.1，与 lima 2.3.0 版本检查不兼容，
直接跑会报 "lima not found"（实为版本误判）。今天已用上面的 PATH 实测通过。

启动后 Colima 会把宿主代理写回容器 daemon.json（192.168.5.2:7890），
`./start` 会自动清空；若手动启动容器后发现网络异常，检查：
```bash
colima ssh -- sudo cat /etc/docker/daemon.json   # 应无 proxy 字段
```

### 情况 B：Colima 已 running、容器停了

```bash
cd /Users/nancy/web-word && ./start
```

### 情况 C：都已运行

无需操作。检查用 `./start status`。

---

## 三、为什么不再用"本机裸跑"

2026-12-15 曾尝试本机裸跑（系统 MySQL `/usr/local/mysql`，
`venv/bin/python -m streamlit run src/app.py`），发现两套 MySQL 数据独立：

- **本机系统 MySQL**：只有义位骨架 801 条，所有标注表为 0
- **容器 MySQL**：完整标注数据（feature_codings 16122、iaa_runs 22、
  seed_codings 290、categories 11、members 290）

用户决定弃用本机库，只保留容器库。本机 mysqld 已停止，数据目录
`/usr/local/mysql/data` 保留作回滚备份（未物理删除）。

**开机自启遗留**：`/Library/LaunchDaemons/com.oracle.oss.mysql.mysqld.plist`
仍在，禁不掉（需 sudo）。重启 Mac 后它可能自启抢占 3306，届时手动执行：
```bash
sudo launchctl bootout system/com.oracle.oss.mysql.mysqld
```

---

## 四、常用命令

```bash
./start status              # 巡检（容器/健康/数据库拓扑）
./start logs web            # 看 web 日志
./start stop                # 停容器（数据卷保留）
./start snapshot            # 固化当前业务库为部署快照（入库）
./start backup              # 灾备备份
./start doctor              # 体检
```

**快照注意**：`./start snapshot` 必须确认连的是**容器** MySQL。
2026-12-15 曾误从本机空库导出（manifest 写 `source=local-mysql-3306`、
标注表 INSERT 全 0），造成"数据丢失"假象。正确的 manifest 应写
`source=container-mysql-3306`。

---

## 五、代码与数据同步

- 容器 bind mount 宿主代码目录，改代码后 `docker compose restart web` 生效（约 3 秒）
- 业务库在容器卷 `web-word-mysql-data`，与本机 MySQL 完全隔离
- 部署快照 `data/deploy-snapshot/web_word_db.sql.gz` 随 git 入库，
  新机 clone 后 `./start` 自动恢复（前提：manifest tables=84、source=container）

---

## 六、口径修正（README 已过时）

README 第 74–75 行仍写"61 表""宿主 3307 仅测试库"，实测应为：
- 业务库 **84 表**（2026-12-15），容器 MySQL 端口 3306
- 宿主系统 MySQL 已停用，不再是测试库口径
- 本文件以实测为准
