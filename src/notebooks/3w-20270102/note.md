# D22 笔记：Docker Compose 一命令起双服务

## 一句话

把周五要开五个终端的本地环境（pgvector、RabbitMQ、Python API、worker、Java）写进 `compose.yaml`：一条 `docker compose up -d --build` 全部拉起，数据留命名卷、模型留缓存卷——只求开发/演示可用，不假装生产。

## 五个服务与网络拓扑

```mermaid
flowchart LR
    subgraph compose[compose 默认网络：服务名即 DNS]
        P[("postgres<br/>pgvector:pg17<br/>卷 pgdata")]
        R[("rabbitmq:4-management<br/>5672/15672")]
        A["ai-api :8000<br/>uvicorn"]
        W["ai-worker<br/>pika 消费者"]
        J["java-api :8080<br/>Spring Boot"]
    end
    J -->|"http://ai-api:8000/rag/ask"| A
    J -->|"amqp://rabbitmq:5672"| R
    W --> R
    A --> P
    W --> P
    J --> P
    J & A & W -.共享 bind mount.-> U[("./uploads")]
    A & W -.共享命名卷.-> M[("model_cache")]
```

| 服务 | 镜像/构建 | 关键配置 |
|---|---|---|
| `postgres` | `pgvector/pgvector:pg17` | `POSTGRES_PASSWORD=postgres`；`w3_schema.sql` 挂到 `docker-entrypoint-initdb.d/`（**只在新卷首次启动执行**）；无 `ports:`——宿主机 5432 连不到它 |
| `rabbitmq` | `rabbitmq:4-management` | 占宿主 5672/15672（D19 的本地容器要先删） |
| `ai-api` | 根 `Dockerfile` | `env_file: .env`；`UPLOAD_DIR=/uploads`；healthcheck 打 `/health` |
| `ai-worker` | 同一镜像，换 command | `RABBITMQ_URL` 指服务名；`RAG_STRATEGY=semantic` |
| `java-api` | `java-api/Dockerfile` | `AI_BASE_URL=http://ai-api:8000`；`APP_JWT_SECRET=${APP_JWT_SECRET}` 插值 |

**连接串里的 `postgres` 是主机名**：用户名/密码/库名都是 `postgres/postgres/postgres`，端口 5432——`ai-api`/`ai-worker` 用 `postgresql://postgres:postgres@postgres:5432/postgres`，Java 用 `jdbc:postgresql://postgres:5432/postgres`（账号密码走 application.properties 默认值）。

## 依赖关系：两种 depends_on 条件

```text
service_healthy：等 healthcheck 通过才启动下游
  postgres ← pg_isready；rabbitmq ← rabbitmq-diagnostics ping；ai-api ← /health
service_started：只等进程起来，不保证可用（今天没用它）
```

顺序链：`postgres/rabbitmq` healthy → `ai-api` healthy → `java-api` 启动。`ai-worker` 依赖前两个。这就是为什么第一次启动要等——每个 healthcheck 有 5-10s 间隔 × 30 次重试的余量。

## 两种存储：命名卷 vs bind mount

| | 命名卷 `pgdata`、`model_cache` | bind mount `./uploads` |
|---|---|---|
| 存哪 | Docker 管理的卷目录 | 仓库里的 `uploads/` |
| 装什么 | PG 数据文件、fastembed/reranker 模型 | 上传的 PDF（Java 写、worker 读） |
| `docker compose down` | **保留** | 保留 |
| `docker compose down -v` | **删除**（数据/模型没了） | 保留（bind mount 不受 `-v` 影响） |

**`down` 不等于清空**：容器是无状态的壳，删了可重建；持久化全在卷里。日常收工就用 `docker compose down`，只有明确要清库重来才加 `-v`（代价：重新注册、上传、重下 0.6GB 模型）。宿主机 `uploads/` 里的 PDF 任何一种 down 都删不掉。

## 两个 Dockerfile：多阶段与构建上下文

```text
根 Dockerfile（ai-api / ai-worker 共用）：
  python:3.12-slim → apt libgomp1 → pip install uv
  → COPY pyproject/uv.lock → uv sync --frozen --no-dev --no-install-project
  → COPY src, static → uvicorn（API）/ python -m src.rag.worker（worker 换 command）

java-api/Dockerfile（多阶段）：
  阶段1 maven:3.9-eclipse-temurin-21：COPY pom → COPY src → mvn package（下载依赖在这层）
  阶段2 eclipse-temurin:21-jre：只 COPY 打好的 jar → java -jar（运行镜像无 Maven）
```

`.dockerignore` 的作用是**收窄构建上下文**：`.venv`、`data`、`uploads`、`java-api`、`.env` 都排除——注意 `java-api` 被排除是因为根镜像用不到它，两个构建上下文各用各的 ignore（根的排除 `java-api`，Java 构建走 `./java-api` 目录）。

## 配置注入的三条通道

```text
1. env_file: .env        → 整个 .env 灌进容器（ai-api/ai-worker：DB 密钥、HF 端点…）
2. environment: 段 + ${} 插值 → compose 自己读同目录 .env 做替换（java-api 的 APP_JWT_SECRET）
3. service 默认值        → application.properties 的 ${VAR:default} 兜底
```

实测确认的细节：**`${APP_JWT_SECRET}` 能拿到 `.env` 的值**（compose 自动读 compose.yaml 同目录的 `.env`，与 `env_file` 是两条机制）；但**插值缺失时是空字符串，不是 Spring 的 `:default`**——容器里"存在但为空"的变量会让 Spring 默认值失效，所以 `.env` 里必须真的有这个值。Shell 里 export 同名变量会覆盖 `.env`；改 `.env` 后要重启 java-api，且旧 token 因换钥全部失效。

## 实测：加速器 502 事故（S4 的真实故障）

```text
症状：docker compose up -d --build 三个镜像全挂
      load metadata 30.1s 超时 + hub-mirror.c.163.com 502 Bad Gateway
根因：daemon 配的网易加速器挂了——拉镜像失败，构建根本没开始
```

排查/修复过程（可复用的方法论）：**先看最后一行的 URL 是谁**（`hub-mirror.c.163.com` → 加速器问题，与 Dockerfile 无关）→ 逐个候选实测：curl `/v2/` 探活 → 对返回 401 的走 token 换取再 HEAD manifest → **用真正要拉的四个镜像验证**（`python:3.12-slim`、`maven:3.9-eclipse-temurin-21`、`eclipse-temurin:21-jre`、`alpine`）。结论：

| 加速器 | 结果 |
|---|---|
| `docker.m.daocloud.io` | ✅ 四镜像全 200（主力） |
| `docker.1ms.run` | ✅ 四镜像全 200（备用） |
| 163 / 1panel / 南大 / unsee / proxy.net 等 10 个 | ❌ 502/403/404/超时 |

修法：Docker Desktop → Settings → Docker Engine，把 `registry-mirrors` 换成两个活的（多地址按序兜底），重启后 `docker pull` 验证再重跑 S4。教训：**公共加速器会死，配两个互为备份；诊断时区分"构建失败"和"拉镜像失败"**——后者一行 502 就能看出。

## 验收闭环（S5）与轮询

```text
curl /api/health → register/login 取 TOKEN
→ POST /api/documents（202 一行 JSON，status=QUEUED，pages=null）
→ 手动/循环 GET /api/documents/$DOC_ID 直到 READY（pages≈121, chunkCount≈444）
→ POST /api/chat → {text, sources}
```

两个认知（本会话实测确认）：**上传只返回一句是设计行为**——202 受理即回，轮询是独立的下一步，不会自动发生；**compose 是新库**——`pgdata` 新卷里 0 条 chunks，验收从上传 PDF 开始，W2 host 5432 的 981 条不进来（那台 pgvector 别删）。

## 位置与接口

```text
D21 本地五进程联调（靠"我记得开哪几个终端"）
    ↓
D22 Compose（今天）：一条命令复现环境，数据/模型留卷   ← c1f6efe
    ↓ README 已记两条命令（草稿）
D23 前端 Deep Chat 接入 + README 正式整理收口
```

一句话：**compose 用"服务名 DNS + service_healthy + 命名卷"把五进程环境固化成一个文件——`down` 留数据、`down -v` 才清空；配置走 env_file/插值/默认值三条通道；拉镜像失败先看 502 的 URL，加速器配两个活的互为备份。**
