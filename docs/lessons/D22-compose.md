# D22 · Docker Compose：一命令起双服务 + PostgreSQL + RabbitMQ（W3 周六，4h）

- 日期：1/2 周六
- 用时：4h
- 改动：`Dockerfile`、`.dockerignore`、`java-api/Dockerfile`、`compose.yaml`、`.env.example`、`.gitignore`
- 前置：D21 的本地三进程联调已通；W2 的 `pgvector` 容器还在 5432（不要删它）

## Why（只读）

到周五，你本地要同时开：Python API、Python worker、Java、RabbitMQ、pgvector，一共五个进程/容器，靠"我记得要开哪几个终端"维持。周末把环境写进 Compose，别人（和未来换电脑的你）才能一条命令复现。

W3 的 Compose 只做 **开发/演示可用**，不假装生产：不做 TLS、不做限流、不接云托管。成功标准是：

```
docker compose up -d --build
→ 在 http://localhost:8080 登录/上传/等 READY/问答
```

> 注意：Compose 会有一个**新的 Postgres 数据卷**，不会自动包含你 W2 的 981 条 chunks；这个环境要从上传一份 PDF 开始验收。W2 的 host 5432 pgvector 数据还在，不要删。

## What（只读）

1. **五个服务**：`postgres`（pgvector）、`rabbitmq`、`ai-api`、`ai-worker`、`java-api`。前端页面 D23 直接放进 Java 的静态资源，不需要第六个容器。
2. **服务名就是 DNS**：同一 network 里用 `postgres`、`rabbitmq`、`ai-api`，不再写 localhost。
3. **`depends_on` 的两种条件**：`service_healthy` 等健康检查；`service_started` 只等情况，不保证可用。用 `pg_isready`、`rabbitmq-diagnostics`、`/health` 做 healthcheck。
4. **命名卷**：`pgdata`、`model_cache`；`./uploads` 是 bind mount，Java 和 worker 共享同一份文件。容器删了，模型和数据库不会每次都重下/丢。
5. **初始化 SQL**：`sql/w3_schema.sql` 挂到 Postgres 的 `/docker-entrypoint-initdb.d/`，**只有新卷第一次启动才执行**。
6. **多阶段构建**：Python 镜像构建时 `uv sync --frozen --no-dev --no-install-project`；Java 用 Maven 镜像编译、JRE 镜像运行。`.dockerignore` 会把 `.venv`、`data/`、`uploads/`、`java-api/` 排除出 Python 构建上下文。

## How

### S1（20 分钟）先清场，再加 ignore

先停掉本地的 Java、uvicorn、worker（各自的终端 Ctrl-C），并移除 D19 的本地 RabbitMQ（Compose 要占 5672/15672）：

```bash
docker rm -f rabbitmq 2>/dev/null || true
docker ps --format '{{.Names}} {{.Ports}}'
```

**预期**：端口 8080 / 8000 / 5672 / 15672 不再被本地容器占着；`pgvector`（5432）保留。`pgvector` 没有被 Compose 的 postgres 映射到宿主机，所以不冲突。

在仓库根目录 `.gitignore` 追加：

```gitignore
# W3
uploads/
java-api/target/
```

新建 `.dockerignore`：

```text
.git
.venv
__pycache__
*.pyc
.env
data
uploads
docs
eval
java-api
scripts
.pytest_cache
```

### S2（45 分钟）写两个 Dockerfile 和 `.env.example`

仓库根目录 `Dockerfile`（Python API 和 worker 共用一个镜像）：

```dockerfile
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY static ./static

EXPOSE 8000
CMD [".venv/bin/uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

`java-api/Dockerfile`：

```dockerfile
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build

COPY pom.xml ./
COPY src ./src
RUN mvn -q -DskipTests package

FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /build/target/*.jar app.jar

EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
```

在 `.env.example` 的末尾追加（**不要写真实密钥**）：

```dotenv
# W3：Docker Compose / 鉴权
APP_JWT_SECRET=change-me-to-a-long-random-string
HF_ENDPOINT=https://hf-mirror.com
```

你本机已有 `.env` 的话，也在里面加一个 `APP_JWT_SECRET`（换成长随机串）。

### S3（50 分钟）写 `compose.yaml`

```yaml
name: agent-lab

services:
  postgres:
    image: pgvector/pgvector:pg17
    environment:
      POSTGRES_PASSWORD: postgres
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./sql/w3_schema.sql:/docker-entrypoint-initdb.d/001-w3.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 5s
      timeout: 3s
      retries: 30

  rabbitmq:
    image: rabbitmq:4-management
    ports:
      - "5672:5672"
      - "15672:15672"
    healthcheck:
      test: ["CMD", "rabbitmq-diagnostics", "-q", "ping"]
      interval: 10s
      timeout: 5s
      retries: 20

  ai-api:
    build: .
    env_file: .env
    environment:
      RAG_DATABASE_URL: postgresql://postgres:postgres@postgres:5432/postgres
      UPLOAD_DIR: /uploads
      FASTEMBED_CACHE_PATH: /models
      HF_ENDPOINT: ${HF_ENDPOINT:-https://hf-mirror.com}
    volumes:
      - ./uploads:/uploads
      - model_cache:/models
    ports:
      - "8000:8000"
    depends_on:
      postgres:
        condition: service_healthy
    healthcheck:
      test: ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://localhost:8000/health')\""]
      interval: 10s
      timeout: 5s
      retries: 30

  ai-worker:
    build: .
    command: [".venv/bin/python", "-m", "src.rag.worker"]
    env_file: .env
    environment:
      RAG_DATABASE_URL: postgresql://postgres:postgres@postgres:5432/postgres
      RABBITMQ_URL: amqp://guest:guest@rabbitmq:5672/%2F
      UPLOAD_DIR: /uploads
      RAG_STRATEGY: semantic
      FASTEMBED_CACHE_PATH: /models
      HF_ENDPOINT: ${HF_ENDPOINT:-https://hf-mirror.com}
    volumes:
      - ./uploads:/uploads
      - model_cache:/models
    depends_on:
      postgres:
        condition: service_healthy
      rabbitmq:
        condition: service_healthy

  java-api:
    build: ./java-api
    environment:
      SPRING_DATASOURCE_URL: jdbc:postgresql://postgres:5432/postgres
      RABBITMQ_HOST: rabbitmq
      AI_BASE_URL: http://ai-api:8000
      UPLOAD_DIR: /uploads
      APP_JWT_SECRET: ${APP_JWT_SECRET:-dev-only-secret-change-me-32chars}
    volumes:
      - ./uploads:/uploads
    ports:
      - "8080:8080"
    depends_on:
      postgres:
        condition: service_healthy
      rabbitmq:
        condition: service_healthy
      ai-api:
        condition: service_healthy

volumes:
  pgdata:
  model_cache:
```

先不构建，只验证语法与解析结果：

```bash
docker compose config > /tmp/agentlab-compose.yml
grep -n 'services:\|postgres:\|rabbitmq:\|ai-api:\|ai-worker:\|java-api:' /tmp/agentlab-compose.yml
```

**预期**：exit 0，能看到五个服务。若提示 `.env` 缺失，确认仓库根有 `.env`（D0 起就在，不要把它提交）。

### S4（55 分钟）构建并启动

```bash
docker compose up -d --build
docker compose ps
```

**第一次会比较久**：Python 装依赖 + 下载 fastembed 模型（90MB）+ reranker（约 0.57GB，首次查询/摄入时下载），Java 用 Maven 下载依赖。可以另开终端看进度：

```bash
docker compose logs -f --tail 50 ai-api ai-worker java-api
```

**预期**：`postgres`、`rabbitmq`、`ai-api` 最终 healthy；`ai-worker`、`java-api` state up。若 `ai-api` 一直 healthcheck 不通过，先用 `docker compose logs ai-api | tail -100` 看启动异常（通常是 `uv sync` 失败或 `src.api.main` import 出错）。

检查表：

```bash
docker compose exec postgres psql -U postgres -c "\dt"
docker compose exec postgres psql -U postgres -c "SELECT count(*) AS chunks FROM rag_chunks;"
# 预期 0（新的 compose 数据卷，W2 的 host 5432 数据不会自动进来）
```

### S5（40 分钟）在 Compose 环境里跑一遍闭环

```bash
curl -s http://localhost:8080/api/health
# {"status":"ok"}
```

注册或登录（用户名/密码自己定）：

```bash
curl -s -X POST http://localhost:8080/api/auth/register \
  -H 'content-type: application/json' \
  -d '{"username":"demo","password":"demo123"}'
TOKEN=$(curl -s -X POST http://localhost:8080/api/auth/login \
  -H 'content-type: application/json' \
  -d '{"username":"demo","password":"demo123"}' \
  | uv run python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
```

上传：

```bash
RESP=$(curl -s -X POST http://localhost:8080/api/documents \
  -H "Authorization: Bearer $TOKEN" -F file=@data/rag/source.pdf)
echo "$RESP"
DOC_ID=$(echo "$RESP" | uv run python -c 'import json,sys; print(json.load(sys.stdin)["id"])')
```

轮询直到 READY，然后问答：

```bash
curl -s "http://localhost:8080/api/documents/$DOC_ID" -H "Authorization: Bearer $TOKEN"
curl -s -X POST http://localhost:8080/api/chat \
  -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","text":"用你知道 PDF 有答案的问题"}]}' \
  | uv run python -m json.tool
```

**预期**：状态从 `QUEUED` → `PROCESSING` → `READY`；问答 JSON 有 `text` 和 `sources`。首次运行会在容器里下载模型，请耐心等，不要以为卡死。

如果状态 `FAILED`，看三个地方：

```bash
docker compose logs --tail 100 ai-worker
docker compose exec postgres psql -U postgres -c "SELECT id,status,error FROM documents ORDER BY created_at DESC LIMIT 3;"
docker compose exec rabbitmq rabbitmqctl list_queues name messages
```

### S6（30 分钟）收口、记录命令、提交

```bash
docker compose down
# 注意：默认保留 pgdata/model_cache 卷；不要随手加 -v
git add -A
git commit -m "D22: docker compose for dual services"
```

把下面两条记进 README 草稿（D23 正式整理）：

```bash
docker compose up -d --build
docker compose ps
```

> `.env` 不提交；Compose 里的默认值只用于本地。需要重新上传时，在 `http://localhost:8080` 的 curl 流程上传，不用传 Google Drive。

## Verify

```bash
cd ~/ai/agent-lab
docker compose config >/dev/null && echo compose-ok
docker compose ps
docker compose exec postgres psql -U postgres -c "SELECT extname FROM pg_extension WHERE extname='vector';"
docker compose exec rabbitmq rabbitmqctl list_queues name messages
curl -s http://localhost:8080/api/health
```

## Done

- [ ] 本地 RabbitMQ 旧容器已停；8080/8000/5672 不冲突
- [ ] `.dockerignore` 没有把 `src/`、`static/` 排除进镜像
- [ ] `docker compose config` 能解析五个服务
- [ ] `docker compose up -d --build` 后 `postgres`、`rabbitmq`、`ai-api` healthy
- [ ] Compose 的新库里自动有 `app_user`、`documents`、`rag_chunks`
- [ ] 在 Compose 环境里注册 → 上传 → READY → 问答跑通
- [ ] 没有把 `.env`、`uploads/`、`target/` 加入 Git
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `Bind for 0.0.0.0:5672 failed` | D19 的 rabbitmq 还占着；`docker rm -f rabbitmq`；8080/8000 被本地进程占也先 Ctrl-C |
| `docker compose up` 卡在 build | 看构建输出；Python 镜像要 `uv sync`，Java 要 Maven 下载。首次慢正常，不要重复 Ctrl-C 破坏缓存 |
| `ai-api` 一直 unhealthy | `docker compose logs ai-api` 看 import/uv sync 错误；检查 `pyproject.toml` 里新依赖是否已 `uv add` 并写入 lock |
| `postgres` 起来但没有表 | init 脚本只在**新卷**第一次启动时执行；`docker compose down -v` 会清掉整个卷，确认没有需要保留的数据再执行，或者手动 `docker compose exec -T postgres psql -U postgres < sql/w3_schema.sql` |
| 容器里 `fastembed` 下载超时 | 检查 compose 的 `HF_ENDPOINT` 是否为镜像地址；首次下载 0.57GB reranker 需要时间；用 `docker compose logs ai-worker` 看进度 |
| `db` 里已有重复的旧 doc | Compose 是新库，理论为空；如果重启后重复上传同一 PDF，会出现重复 doc_id，这是 W3 已知限制 |
| `/api/chat` 返回 502 "AI service unavailable" | `ai-api` 还没 healthy、或 Java 的 `AI_BASE_URL` 不是 `http://ai-api:8000`；看 `docker compose ps` 和 `docker compose logs java-api ai-api` |
| 想清理全部环境 | `docker compose down` 停服务（保留卷）；只有确定不要数据时才 `docker compose down -v` |
