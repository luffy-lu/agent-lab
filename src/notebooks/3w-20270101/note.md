# D21 笔记：Java 上传、MQ 异步入库与问答代理

## 一句话

Java 业务层和 Python AI 层今天真正接通：`POST /api/documents` 落盘+插行+发 MQ，worker 消费后回写 `READY`；`POST /api/chat` 把 Deep Chat 协议适配成 `/rag/ask`——三条 curl 走通"注册 → 上传 → 等 READY → 问答"，D23 只剩接页面。

## 全链路（两条流程）

```mermaid
flowchart TD
    subgraph up[上传：异步]
        A1["POST /api/documents<br/>multipart + Bearer token"] --> B1["校验：.pdf · ≤20MB · 非空"]
        B1 --> C1["落盘 uploads/&lt;uuid&gt;.pdf<br/>（文件名不信，用 UUID）"]
        C1 --> D1["INSERT documents → QUEUED"]
        D1 --> E1["RabbitMQ: {document_id}<br/>队列 rag.ingest (durable)"]
        E1 --> F1["Python worker<br/>PROCESSING → READY/FAILED"]
    end

    subgraph chat[问答：同步]
        A2["POST /api/chat<br/>DeepChat: {messages:[{role,text}]}"] --> B2["extractQuestion<br/>取最后一条 user.text"]
        B2 --> C2["RestClient → FastAPI /rag/ask<br/>app.ai-base-url"]
        C2 --> D2["适配 ChatReply(text, sources)<br/>text 尾部追加 来源：[n] p.xx–yy"]
    end

    F1 --> G[("documents 表<br/>状态共享")]
    A2 -.-> H["AuthFilter：/api/** 需 token<br/>setAttribute(username)"]
```

```text
上传：POST /api/documents → 校验 → 落盘 <uuid>.pdf → INSERT QUEUED
      → convertAndSend(rag.ingest, {document_id}) → worker 消费 → READY
问答：POST /api/chat → 最后一条 user 文本 → FastAPI /rag/ask
      → {answer, sources} → 适配成 {text, sources} 返给 Deep Chat
```

**责任划分（今天的核心）**：Java 决定**谁能上传、任务什么时候入队**；Python 只做**重活并回报状态**。关键不是"能调通一次"，而是责任清楚。

## 组件表

| 组件 | 位置 | 要点 |
|---|---|---|
| `RabbitConfig` | `config/` | 声明 durable 队列 `rag.ingest`——**必须和 Python worker 的 `QUEUE` 同名**，RabbitAdmin 自动声明 |
| `DocumentView` | `document/` | `record(id, filename, status, pages, chunkCount, error)`，对外的状态契约 |
| `DocumentService` | `document/` | 校验 → 落盘 → 插行 → 发消息；失败回写 `FAILED`；`get()` 按 `user_id` 过滤 |
| `DocumentController` | `document/` | 上传返回 **202 ACCEPTED**；`@RequestAttribute("username")` 来自 AuthFilter |
| `ChatDtos` | `chat/` | Deep Chat 协议 ↔ FastAPI 协议的两套 DTO；`Source` 用 `@JsonProperty("doc_id")` 对齐蛇形命名 |
| `ChatController` | `chat/` | `RestClient`（baseUrl=`app.ai-base-url`）；取最后一条 user 文本；异常 → 502 |

## 关键逻辑：上传的顺序和失败回滚

```text
1. 校验：非空 → .pdf 后缀（原文件名先取 basename，不信路径）→ ≤20MB
2. 落盘：uploads/<UUID>.pdf（文件名不能信，最终名由 Java 生成）
3. 插行：documents (id, user_id, filename, 'QUEUED')
4. 入队：rabbit.convertAndSend("rag.ingest", {"document_id":"<uuid>"})
   └─ 抛异常 → UPDATE status='FAILED', error='queue publish failed' → 500
```

**顺序纪律：先落盘、再入队**。反过来的话，worker 可能在文件写完前就消费消息，`ingest_document` 会 `FileNotFoundError`。消息最小化：队列里只有 `document_id`，不塞 PDF 二进制、不塞密码（D19 定下的约定，Java 侧今天兑现）。

`get()` 查询：`WHERE id = ? AND user_id = ?`——**资源所有权在 SQL 里**，别的用户查不到你的文档；查不到回 404，id 格式非法回 400。

## 关键逻辑：问答的协议适配

```text
Deep Chat 发：{"messages":[{"role":"user","text":"..."}]}   ← 它只认 text
Java 取：    从后往前找第一条 role=user 的 text（strip 后非空）
Java 调：    POST {app.ai-base-url}/rag/ask {"question": "..."}   ← D19 冻结的契约
Python 回：  {"answer": "...", "sources": [...]}
Java 返回：  {"text": "答案\n\n来源：\n[1] p.xx–yy", "sources": [...]}
             ↑ text 尾部拼来源页码，这是给 Deep Chat 展示用的
```

- **协议适配放在 Java**，不污染 Python API——Python 只认识 `{question}`/`{answer}`；
- AI 调不通（连接拒绝/超时/空响应）统一 **502 `AI service unavailable`**，不把 Python 的 traceback 漏给前端；
- `sources` 空就不追加"来源"段，`text` 为空回空串。

## 状态机（复用 D19，Java 只读）

```text
Java 插入 QUEUED → worker 收消息 PROCESSING → READY(pages≈121, chunkCount≈444)
                                            └→ FAILED(error 字段 + worker 终端)
```

Java 不改状态（除入队失败自标 FAILED），轮询接口 `GET /api/documents/{id}` 按当前用户返回四态、页数、chunk 数、错误。

## S4 三进程联调

```text
终端 A：PYTHONPATH=. uv run uvicorn src.api.main:app --port 8000
终端 B：PYTHONPATH=. uv run python -m src.rag.worker        （RabbitMQ 必须已起）
终端 C：UPLOAD_DIR="$PWD/uploads" java -jar java-api/target/...jar   ← 必须在仓库根目录
```

三个进程共享两样东西：**同一个 `UPLOAD_DIR`**（Java 落盘、worker 读盘）、**同一个 RabbitMQ + 队列名**。库里共享 `documents` 表。

## 联调踩过的坑：`curl -s` 吞错 → JSONDecodeError

登录取 token 时报 `json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)`——**不是 JSON 解析问题，是 curl 一个字节都没输出**：`-s` 会把 `Failed to connect` 之类的连接错误一起静掉，空输入喂给 `json.load` 就是 char 0。

```bash
# 坏：出错时 curl 静默 → Python 收到空输入
TOKEN=$(curl -s ... | uv run python -c 'import json,sys; print(json.load(sys.stdin)["token"])')

# 好：-sS 保留错误信息；先看 BODY 再解析
BODY=$(curl -sS ... ); echo "$BODY"
TOKEN=$(echo "$BODY" | uv run python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
```

排查顺序：`curl /api/health` 没输出 → Java 没起/端口被占（`lsof -i :8080`）→ 重编译（S3 改完必须 `./mvnw -q -DskipTests package`）→ 再登录。

## 常见故障速查（来自课程 + 实测）

| 现象 | 原因 |
|---|---|
| 上传 202 但一直 QUEUED | worker 没起 / 连的不是同一个 RabbitMQ |
| 队列有消息但 FAILED | `uploads/<uuid>.pdf` 在 worker 视角不存在——启动目录或 `UPLOAD_DIR` 不一致 |
| 上传 500 "queue publish failed" | RabbitMQ 没开或队列未声明 |
| `/api/chat` 502 | FastAPI 不在 8000（查 `app.ai-base-url`），或 rerank 超时 |
| 无 token 访问 401 | AuthFilter 正常工作（D20 补的那块） |
| 登录 JSONDecodeError | 见上节——先看 curl 原始输出 |

## 位置与接口

```text
D19 冻结契约（/rag/ask、{document_id}、documents.status）
    ↓
D20 鉴权骨架（token + Filter）
    ↓ 今天兑现
D21 上传 + MQ 联调 + 问答代理（1cbc8ae）← 三 curl 闭环
    ↓ 剩页面
D22 compose 统一编排 → D23 前端 Deep Chat 接入
```

一句话：**上传按"落盘 → 插行 → 入队"的顺序走，消息只带 document_id；问答在 Java 做 Deep Chat ↔ FastAPI 的协议适配（只认 text、异常压成 502）；资源所有权下推到 SQL 的 `user_id` 过滤——`curl -s` 会吞掉连接错误，联调时先看原始响应再解析 JSON。**
