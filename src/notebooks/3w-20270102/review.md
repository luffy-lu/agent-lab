# D22 复习：Docker Compose 双服务编排

## 一、为什么把五进程写进 Compose

周五的环境靠"我记得要开哪几个终端"维持：pgvector、RabbitMQ、uvicorn、worker、Java——五个进程，缺一个就是某类玄学故障（worker 没起 → 永远 QUEUED；RabbitMQ 没起 → queue publish failed）。D22 把环境固化成 `compose.yaml`，别人和未来换电脑的你一条命令复现：

```bash
docker compose up -d --build   # 五个服务全起
docker compose ps              # 看健康状态
```

成功标准很克制：**开发/演示可用**——不做 TLS、不接云托管。但注意 compose 用的是**新数据卷**，W2 的 981 条 chunks 不会自动进来，验收从上传一份 PDF 开始；host 5432 的老 pgvector 别删。

## 二、服务名就是 DNS

容器间不写 `localhost`、不写 IP，写**服务名**：

```text
ai-api → http://ai-api:8000/rag/ask        （Java 调 AI 层）
java-api → amqp://rabbitmq:5672/%2F        （发消息）
worker → RABBITMQ_URL 指 rabbitmq；DB 指 postgres:5432
```

PG 连接五要素：**`postgres` / `postgres` / `postgres:5432` / 库名 `postgres`**（用户、密码、库名都是默认的 postgres，主机名是服务名）。compose 的 `postgres` 服务**没有 `ports:` 映射**——宿主机 `localhost:5432` 连的是 W2 的老 pgvector，两个库互相看不见；要操作 compose 的库用 `docker compose exec postgres psql -U postgres`。

## 三、depends_on 与 healthcheck

| 条件 | 语义 | 本项目用法 |
| --- | --- | --- |
| `service_healthy` | 等 healthcheck **通过**才启动下游 | 全部用它：`pg_isready`、`rabbitmq-diagnostics ping`、`urllib` 打 `/health` |
| `service_started` | 只等进程起来，不保证可用 | 没用 |

依赖链：`postgres/rabbitmq` healthy → `ai-api` healthy → `java-api`。为什么必须健康检查而不是 started：Java 启动即连库，PG 进程起来但还没接受连接时 Spring 会直接失败——healthcheck 把"可用"和"启动了"区分开，这就是那 5-10s 间隔 × 30 次重试的意义。

## 四、存储三件套：down 到底删什么

| 东西 | 位置 | `down` | `down -v` |
| --- | --- | --- | --- |
| 容器、网络 | — | 删除 | 删除 |
| `pgdata`（表、文档记录） | 命名卷 | **保留** | **删除** |
| `model_cache`（模型 0.6GB+） | 命名卷 | **保留** | 删除 |
| `./uploads` 的 PDF | bind mount | 保留 | **保留** |

**`down` ≠ 数据丢失**：容器是壳，持久化在命名卷里，下次 `up` 挂回去原样还在。日常收工 `docker compose down`；只有明确清库重来才 `-v`（代价：重新注册/上传/下模型）。bind mount 不受 `-v` 影响，清文件要手动删 `uploads/`。

## 五、构建与配置注入

**两个 Dockerfile**：根镜像（api/worker 共用）`python:3.12-slim` + `uv sync --frozen`，worker 靠 compose 换 command；`java-api/Dockerfile` **多阶段**——Maven 编译层只在构建时用，运行层只有 JRE + jar。`.dockerignore` 收窄上下文（`.venv`、`data`、`uploads`、`.env`、`java-api`——根构建用不到 Java 代码）。

**配置三条通道**：

```text
env_file: .env            → 整文件灌入（ai-api/ai-worker）
environment + ${...} 插值  → compose 读同目录 .env 替换（java-api 的 APP_JWT_SECRET）
${VAR:default}            → Spring application.properties 兜底
```

实测确认的两个细节：`.env` 会被 compose 自动读取用于 `${}` 插值（与 `env_file` 是两回事，java-api 不用 env_file 是刻意的——不把 DEEPSEEK_API_KEY 塞给 Java）；插值缺失得到**空字符串**，会让 Spring 的 `:default` 失效（变量"存在但为空"），所以 `.env` 必须真有值。Shell export 覆盖 `.env`；换密钥 = 旧 token 全部作废。

## 六、实测故障：加速器 502 与验收认知

**S4 真实故障**：`docker compose up --build` 三镜像全挂——最后一行 `hub-mirror.c.163.com ... 502 Bad Gateway`，网易加速器挂了，**构建根本没开始，与 Dockerfile 无关**。修复方法论：看报错最后一行的 URL → curl `/v2/` 探活 → 401 的走 token 换取 → **用真实要拉的四个镜像逐个验证 manifest**。实测 16 个候选，`docker.m.daocloud.io` 和 `docker.1ms.run` 四镜像全 200，写进 Docker Engine 的 `registry-mirrors`（多地址按序兜底）后重跑。

**验收两个认知**：上传只返回**一句 202 JSON**（`status=QUEUED, pages=null`）是设计行为——受理即回，轮询是手动的下一步，循环 `GET /api/documents/$DOC_ID` 直到 `READY`；compose 新库 0 chunks，问答前必须先上传等 READY。

## 七、位置与接口

```text
D21 五进程手动联调 → D22 Compose 一条命令复现（c1f6efe）→ D23 前端 + README 正式整理
README 已记两条命令（草稿），D23 收口
```

一句话：**服务名 DNS + service_healthy + 命名卷是 compose 的三块基石；`down` 留数据 `down -v` 才删、配置走 env_file/插值/默认值三通道、拉镜像 502 先查加速器并配两个活源——环境即代码，五终端变一条命令。**
