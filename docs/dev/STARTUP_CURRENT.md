# 项目启动与开发环境说明（双人开发版）

> 最后更新：2026-12-15 10:28（实测）
> 适用：macOS arm64 + Docker(Colima) 容器路线
> **两人开发、环境不同，请严格按本文核对版本与 PATH。**

---

## 0. 一句话

**标准启动 = Docker 容器**：`./start` → 访问 `http://127.0.0.1:8501`。
**代码跑在容器，数据库跑在容器，不用本机 MySQL。**

---

## 1. 系统版本（开发机 A，实测）

| 项 | 版本/值 |
|---|---|
| macOS | 27.2.1（Build 26B131） |
| 架构 | arm64（aarch64） |
| Docker Client | 27.3.1（build ce12230） |
| Docker Server | 28.4.0 |
| Docker Compose | v5.8.1 |
| 运行 VM | Colima（macOS Virtualization.Framework，virtiofs） |
| Git | `git@github.com:mingyangpeng/web-word.git`，分支 `gsd/phase-01-verb-tool` |

**开发机 B**：版本可能不同。只要满足"Docker + Compose 可用 + 有一套能工作的
Colima/lima"，按第 2 节核对后即可启动；版本差异导致问题时用第 2 节 PATH 矩阵排查。

---

## 2. ⚠️ 最重要的坑：Colima/lima 多版本与 PATH

本机同时存在**三套** colima/lima，默认 PATH 指向的那套是坏的。实测矩阵：

| PATH 顺序 | colima 来源 | 结果 |
|---|---|---|
| 默认（`/opt/homebrew/bin` 优先） | colima 0.10.3 | ❌ `lima not found` |
| `/usr/local/bin` 优先 | colima v0.9.1 | ❌ `error retrieving current runtime: empty value` |
| **`~/.local/bin` 优先（正确）** | 认出 limactl 2.3.0 | ✅ `colima is running ... runtime: docker` |

**结论**：任何 colima 命令前必须先把 `~/.local/bin` 放到 PATH 最前：

```bash
export PATH=/Users/nancy/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
```

本机文件分布（供另一台机器对照排查）：

- `~/.local/bin/limactl` = 2.3.0（今天能跑起来的关键）
- `/opt/homebrew/bin/colima` = 0.10.3（默认，不可用）
- `/usr/local/bin/colima` = v0.9.1（单用也坏）
- `/opt/homebrew/bin/limactl` → Cellar lima 2.3.1（与 0.10.3 组合不工作）

**另一台机器**：若报 `lima not found` 或 `runtime: empty value`，先执行上面
的 PATH 再 `colima status`。若仍失败，确认 `~/.local/bin/limactl` 存在，
或统一装一套匹配的 colima+lima，避免多版本共存。

---

## 3. 代码启动（应用 / Web 服务）

### 3.1 标准启动

```bash
# 第 0 步：修 PATH（每次新开终端都要）
export PATH=/Users/nancy/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin

# 第 1 步：Colima 没起时（隔夜/重启后常见）
colima start                      # 约 20 秒；已 run 则跳过

# 第 2 步：起项目容器（幂等）
cd /Users/nancy/web-word
./start                           # 自检 → 缺啥补啥 → 起容器 → 健康确认
```

访问 `http://127.0.0.1:8501`。

### 3.2 代码改动的生效方式

容器 **bind mount 宿主代码目录**——跑的就是当前工作区代码：

```bash
docker compose restart web        # 改码后约 3 秒生效，无需重建镜像
```

### 3.3 常用运维命令

```bash
./start status                    # 巡检：容器 + 健康端点 + 数据库拓扑
./start logs web                  # web 日志（mysql/all 亦可，--tail N）
./start stop                      # 停容器（数据卷保留）
./start doctor                    # 体检（部分项属旧口径，仅参考）
```

### 3.4 启动后 Colima 的代理坑

Colima 每次启动把宿主代理写回容器 daemon.json（`192.168.5.2:7890`），
`./start` 会自动清空。若手动起容器后网络异常：

```bash
colima ssh -- sudo cat /etc/docker/daemon.json    # 应无 proxy 字段
```

---

## 4. 数据库启动与连接方式（⚠️ 双人开发最关键）

### 4.1 拓扑（唯一口径）

| 项 | 值 |
|---|---|
| 数据库 | **容器 MySQL 8.0**，容器名 `web-word-mysql`，卷 `web-word-mysql-data` |
| 容器内部 hostname | **`mysql`**（应用容器用这个连，不是 localhost！） |
| 宿主端口 | `127.0.0.1:3306`（仅宿主调试用） |
| 库名 | `web_word_db`（84 表） |
| 账号/密码 | 见 `.env` 的 `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_ROOT_PASSWORD` |
| 应用连接方式 | 容器内 `MYSQL_HOST=mysql` → docker 内部 DNS |

### 4.2 三种连接场景

**① 应用容器连库（自动）**：`docker-compose.yml` 注入 `MYSQL_HOST=mysql`，
应用读该变量连容器库。**不要改成 localhost**——那会连到容器自己。

**② 宿主调试连库**：

```bash
docker exec -it web-word-mysql mysql -u<MYSQL_USER> -p web_word_db
# 或宿主 MySQL 客户端连 127.0.0.1:3306（凭据取 .env）
```

**③ 本机系统 MySQL**：**已停用，不要使用**。数据目录 `/usr/local/mysql/data`
仅作回滚备份。它可能开机自启抢占 3306，届时：

```bash
sudo launchctl bootout system/com.oracle.oss.mysql.mysqld
```

> 2026-12-15 事故：从本机空库导出快照导致"标注数据丢失"假象。
> 教训：**所有操作确认连的是容器库**。

### 4.3 部署快照（数据入库，随 git 交付）

```bash
./start snapshot          # 从当前业务库导出 → data/deploy-snapshot/
```

**必须核对** `data/deploy-snapshot/manifest.txt`：
- `source=container-mysql-3306`（✅ 正确）
- `source=local-mysql-3306`（❌ 空库，标注表全 0）
- `tables=84`（当前锚点）

新机 clone 后 `./start` 检测到快照＋空库会自动恢复。

---

## 5. 端口一览

| 端口 | 服务 | 访问方式 |
|---|---|---|
| 8501 | Streamlit 应用（容器 `web-word-app`） | `http://127.0.0.1:8501` |
| 3306 | 容器 MySQL（127.0.0.1 绑定） | 宿主调试 / 容器内部用 `mysql:3306` |
| 33060 | MySQL X Protocol（容器内部） | 一般不用 |

注意：Mac 上若见 `ssh` 进程监听 8501，那是端口转发/隧道，容器 app 才是
真正服务；以 `curl http://127.0.0.1:8501/_stcore/health` 返回 200 为准。

---

## 6. 当前状态快照（2026-12-15 10:28）

| 项 | 状态 |
|---|---|
| Colima | running（PATH 修正后可见） |
| `web-word-app` | healthy，8501 |
| `web-word-mysql` | healthy，127.0.0.1:3306 |
| 页面健康 | 200 |
| 本机系统 MySQL | not running |
| 标注数据 | feature_codings 16122 / iaa_runs 22 / seed_codings 290 / categories 11 / members 290 / senses 801 |

---

## 7. 双人开发对照清单（另一台机器首次启动）

1. 核对系统：macOS + arm64（若 Intel，Docker 同样可用，PATH 坑可能不同）
2. 核对 Docker/Compose：`docker version` + `docker compose version`
3. 核对 Colima/lima：执行第 2 节 PATH 后 `colima status` 能识别 VM
4. clone 仓库 → 按 `.env.example` 建 `.env`（填数据库密码与 API Key）
5. `./start` → 等健康 → 访问 8501
6. 核对数据库：`docker exec web-word-mysql mysql -u<user> -p -e "SELECT COUNT(*) FROM web_word_db.hcd_feature_codings"` 应为 16122（若为空，快照恢复有问题）
7. 改码用 `docker compose restart web`；数据操作一律确认连容器库

---

## 8. 口径修正记录

README 旧文（批次 36）写"61 表、宿主 3307 测试库"已过时：
- 业务库现 **84 表**，唯一在容器 MySQL 3306
- 宿主系统 MySQL 已停用，不再是测试库
