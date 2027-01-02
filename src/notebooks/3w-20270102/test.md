# D22 检测题（Docker Compose 双服务）

建议先合上笔记作答，再对照答案。

## 1. 五个服务分别是什么？`postgres:5432` 的账号、密码、库名是多少？

| 服务 | 作用 | 健康检查 |
|---|---|---|
| `postgres` | pgvector 新卷（`pgdata`），init 挂 `w3_schema.sql` | `pg_isready` |
| `rabbitmq` | 4-management，占宿主 5672/15672 | `rabbitmq-diagnostics ping` |
| `ai-api` | FastAPI，`:8000` | 打 `/health` |
| `ai-worker` | pika 消费者，换 command 跑 `src.rag.worker` | 无（依赖前两个） |
| `java-api` | Spring Boot，`:8080` | 无（依赖前三个 healthy） |

PG 连接：**用户 `postgres`、密码 `postgres`、库名 `postgres`、地址 `postgres:5432`**——`POSTGRES_PASSWORD` 显式写了，用户/库名没设走镜像默认值，主机名是服务名（不是 IP）。注意该服务**没有 `ports:` 映射**，宿主机 `localhost:5432` 连的是 W2 老 pgvector，是另一个库；操作 compose 的库用 `docker compose exec postgres psql -U postgres`。

一句话：**三个 postgres 全是默认值 + 服务名 DNS；宿主 5432 和 compose 的库是两回事，老数据别删、新库从上传开始。**

## 2. `docker compose down` 会删掉数据库内容吗？什么时候才会丢数据？

不会。`down` 删除的是**容器和网络**，持久化数据在**命名卷**里：

```text
down：    容器删、网络删；pgdata / model_cache 卷保留；./uploads 保留
down -v：连命名卷一起删 → PG 数据、模型全没；uploads 仍是 bind mount，保留
```

- `pgdata` 挂在 `/var/lib/postgresql/data`，表和文档记录都在里面——`down` 后再 `up`，同一卷挂回去，数据原样还在；
- `down -v` 的代价：重新注册、重新上传、重下 0.6GB+ reranker（`w3_schema.sql` 只在新卷首次启动时执行，卷没了会重建）；
- 想连上传的 PDF 一起清，得手动删 `uploads/` 目录。

一句话：**容器是壳、卷才是数据——`down` 是收工不是清库，`-v` 才是清库，bind mount 连 `-v` 都动不了。**

## 3. `service_healthy` 和 `service_started` 差在哪？本项目为什么全用前者？

| 条件 | 等什么 |
|---|---|
| `service_started` | 进程起来了——**不保证能连、能用** |
| `service_healthy` | healthcheck **通过**——真正在监听/可查询 |

本项目全是 `service_healthy`，因为下游启动即依赖上游可用：Java 启动就连库，若 PG 进程起来但还没 accept 连接，Spring 直接启动失败；`ai-api` 若还没跑起来 `/health`，java-api 调 `/rag/ask` 就是 502。healthcheck 参数（`pg_isready`、`rabbitmq-diagnostics ping`、`urllib` 打 `/health`，5-10s 间隔 × 30 次重试）把"可用"和"启动了"区分开，第一次启动等得久是正常代价。

一句话：**started 管进程、healthy 管能力；启动即连库/即调用的架构必须用 healthy，否则是竞态故障。**

## 4. 配置是怎么进容器的？`${APP_JWT_SECRET}` 能拿到 `.env` 吗，插值缺失会怎样？

三条通道：

```text
1. env_file: .env          → 整文件注入（ai-api/ai-worker）
2. environment: ${VAR} 插值 → compose 自动读【与 compose.yaml 同目录】的 .env 替换（java-api）
3. ${VAR:default}          → Spring application.properties 兜底
```

- **能**：`${APP_JWT_SECRET}` 就是从 `.env` 插值的（与 `env_file` 是两条机制；java-api 不用 env_file 是刻意的，避免把 `DEEPSEEK_API_KEY` 塞给 Java）；
- **插值缺失 ≠ Spring 默认值**：缺失时容器拿到**空字符串**，"存在但为空"会让 `${APP_JWT_SECRET:dev-only-...}` 的默认值失效——签名变成空密钥。所以 `.env` 必须真有值；
- 两个附带纪律：shell 里 `export` 同名变量**覆盖** `.env`；改 `.env` 后重启 java-api，且换密钥 = 旧 token 全部验签失败。

一句话：**env_file 灌整文件、`${}` 靠同目录 .env 插值、默认值只兜"变量不存在"——空字符串是三种配置里最隐蔽的坑。**

## 5. `docker compose up --build` 报 `hub-mirror.c.163.com 502`，怎么诊断和修复？

**诊断**：看报错最后一行的 URL——`502 Bad Gateway from hub-mirror.c.163.com` 说明卡在**拉基础镜像**（daemon 配的网易加速器挂了），三个 `load metadata 30.1s 超时` 是同一根因；**构建根本没开始，与 Dockerfile/compose 无关**，不需要清理任何东西。

**修复方法论**（可复用）：

```text
1. 看最后一行是谁的 URL → 定位到加速器
2. curl <mirror>/v2/ 探活：200/401 = 在线，502/000 = 死
3. 返回 401 的走 token 换取再测 manifest（401 ≠ 失败，是要求认证）
4. 用真实要拉的镜像逐个验证（python:3.12-slim、maven:3.9-...、eclipse-temurin:21-jre）
5. Docker Desktop → Settings → Docker Engine 换 registry-mirrors（配两个活的按序兜底）
6. docker pull 验证后重跑 docker compose up -d --build
```

实测 16 个候选，`docker.m.daocloud.io`、`docker.1ms.run` 四镜像全 200；163/1panel/南大等全灭。教训：**公共加速器会死，配两个互为备份；区分"构建失败"和"拉镜像失败"**——后者一行 502 就能看出来。

一句话：**502 的 URL 直指加速器，构建还没开始；探活要用真实镜像走完整 token 流程，修好 registry-mirrors 再重跑，什么都不用清理。**

## 6. S5 上传只返回一句 JSON、轮询要手动跑——为什么？

上传返回**一行 202** 是设计行为：`{"id":"...","status":"QUEUED","pages":null,...}`——`POST /api/documents` 只做"校验 → 落盘 → 插行 → 入队"，毫秒级完成就回，几十秒的解析/embedding 在后台；`pages/chunkCount` 此时是 `null`，等 worker 回写。**它永远不会在响应里等 READY**。

轮询是独立的下一步，要手动执行（或用循环）：

```bash
for i in $(seq 1 40); do
  RESP=$(curl -s "http://localhost:8080/api/documents/$DOC_ID" -H "Authorization: Bearer $TOKEN")
  echo "[$i] $RESP"; echo "$RESP" | grep -q '"READY"\|"FAILED"' && break; sleep 3
done
```

预期 `QUEUED → PROCESSING → READY`（`pages≈121, chunkCount≈444`）。卡住定位：停在 QUEUED → `docker compose logs ai-worker`（worker 没起/没连 MQ）；FAILED → 看 `error` 字段 + worker 日志（`UPLOAD_DIR` 不一致、模型下载失败）；状态无输出 → `$DOC_ID` 没提取到，先 `echo "$RESP"` 看上传回执（D21 的教训：`curl -s` 会吞连接错误）。

一句话：**202 是受理不是完成，轮询是手动的下一步——QUEUED 卡住查 worker，FAILED 查 error，无输出先看原始响应。**
