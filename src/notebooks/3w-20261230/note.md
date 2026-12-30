# RAG 服务化：FastAPI 接口 + 异步入库消费者

## 一句话

把 RAG 从命令行脚本变成 Java 业务层可用的两个服务边界：读取走 `POST /rag/ask` 同步返回 `{answer, sources}`；写入走 RabbitMQ `rag.ingest` 队列，Python worker 异步消费、按 `documents.status` 回写进度。

## 服务全景（两条路径）

```text
读取路径（同步，秒级）：
Java --HTTP POST /rag/ask--> FastAPI --> answer()（hybrid + rerank + 生成）
                                       --> {answer, sources}

写入路径（异步，30 秒级）：
Java 保存 uploads/<doc_id>.pdf
Java --RabbitMQ 消息 {document_id}--> rag.ingest 队列
Python worker 消费 --> ingest_document()（解析 → 切片 → embedding → 入库）
                   --> UPDATE documents SET status=READY / FAILED
Java 轮询 documents.status --> 前端展示
```

## 流程图（Mermaid）

```mermaid
flowchart TD
    subgraph read[读取路径 同步]
        A1["Java/前端<br/>POST /rag/ask {question}"] --> B1["RagQuestion 校验<br/>1..2000 字符"]
        B1 --> C1["await answer(question, top_k=5)<br/>hybrid 召回 → rerank → LLM 生成"]
        C1 --> D1["RagAnswer{answer, sources}<br/>每条 source: n/doc_id/page_start/page_end/content/score"]
    end

    subgraph write[写入路径 异步]
        A2["Java 保存文件<br/>uploads/&lt;doc_id&gt;.pdf"] --> B2["发 MQ 消息<br/>只带 document_id"]
        B2 --> C2["queue: rag.ingest (durable)<br/>prefetch_count=1"]
        C2 --> D2["worker.on_message<br/>status=PROCESSING"]
        D2 --> E2["ingest_document(doc_id)<br/>load_pages → chunk → replace_document_chunks"]
        E2{"抛异常?"}
        E2 -- 否 --> F2["status=READY<br/>pages/chunk_count 回写"]
        E2 -- 是 --> G2["status=FAILED<br/>error=str(exc)[:500]"]
        F2 --> H2["finally: basic_ack<br/>成败都 ack，防无限 redelivery"]
        G2 --> H2
    end

    subgraph db[共享 schema w3_schema.sql]
        T1[("app_user")]
        T2[("documents<br/>status: QUEUED→PROCESSING→READY/FAILED")]
        T3[("rag_chunks<br/>W2 旧表，不动")]
    end

    D2 -. 状态回写 .-> T2
    E2 -. 只替换本 doc 的块 .-> T3
```

## 流程图（纯文本）

```
【读】Java → POST /rag/ask {question}
        → RagQuestion 校验 → answer(top_k=5) → RagAnswer{answer, sources} → Java

【写】Java 存 uploads/<doc_id>.pdf → 发消息 {document_id}（不塞二进制）
        → worker 收到：
             set_status(PROCESSING)
             ingest_document(doc_id)
               ├─ 文件不存在 / 扫描件无文字 → 抛异常
               └─ replace_document_chunks(doc_id, ...)  ← 只删本 doc 的旧块再插
             成功 → set_status(READY, pages, chunk_count)
             失败 → set_status(FAILED, error[:500])
             finally → basic_ack（成败都 ack）
        → Java 查 documents.status 展示进度
```

## 节点功能表

| 节点 | 作用 | 输入 → 输出 |
|---|---|---|
| `rag_routes.py` | `/rag` 前缀的 APIRouter，Pydantic 入参/出参 | `{question}` → `{answer, sources}` |
| `RagQuestion` | 请求校验：1..2000 字符 | 原始 dict → 合法入参 |
| `RagAnswer` / `RagSource` | 响应契约：Java 只依赖这个 schema | `answer()` 结果 → 规范化 JSON |
| `answer(question, top_k=5)` | D13-D18 的完整链路（默认 mode=rerank） | question → `{answer, sources}` |
| `w3_schema.sql` | 一次建 `app_user` + `documents` 两张表 | SQL → 两边共享的事实 |
| `replace_document_chunks` | **只替换一个 doc_id 的块**（先 DELETE 本 doc 再 INSERT） | doc_id + chunks → 入库条数 |
| `ingest_document()` | 单文档摄入：存在性/空页检查 → 切片 → 入库 | doc_id → `{pages, chunks}` |
| `worker.py` | pika 消费者：状态机回写 + ack | MQ body → `documents.status` |
| `set_status()` | COALESCE 更新状态列，`updated_at=now()` | (id, status, ...) → UPDATE |
| MQ 消息 | **只带 `document_id`**，路径约定 `UPLOAD_DIR/<id>.pdf` | 消息 → 文件定位 |

## 关键代码：状态机与 ack

```python
def on_message(channel, method, properties, body) -> None:
    document_id = None
    try:
        document_id = json.loads(body)["document_id"]
        set_status(document_id, "PROCESSING")
        result = ingest_document(document_id)
        set_status(document_id, "READY", pages=result["pages"],
                   chunk_count=result["chunks"], error=None)
    except Exception as exc:
        if document_id:
            set_status(document_id, "FAILED", error=str(exc)[:500])
    finally:
        channel.basic_ack(delivery_tag=method.delivery_tag)   # 成败都 ack
```

```python
# 消费端配置：durable 队列 + 一次只拉一条
channel.queue_declare(queue=QUEUE, durable=True)
channel.basic_qos(prefetch_count=1)
channel.basic_consume(queue=QUEUE, on_message_callback=on_message)
```

## 关键代码：替换 vs 清空（最容易踩的坑）

```python
# W2 的 ingest()：按 strategy 删——会把同 strategy 的【所有文档】清掉
conn.execute("DELETE FROM rag_chunks WHERE strategy = %s", (strategy,))

# W3 的 replace_document_chunks()：按 doc_id 删——只动这一份文档
conn.execute("DELETE FROM rag_chunks WHERE doc_id = %s", (doc_id,))
```

| | W2 `ingest()` | W3 `replace_document_chunks()` |
|---|---|---|
| 删除范围 | 同 strategy 全部 | 仅该 doc_id |
| 数据来源 | 本地 JSONL（离线源文档） | 上传目录 `uploads/<id>.pdf` |
| 用途 | 离线重建索引 | 上传摄入 / 失败重跑（幂等） |
| 事务 | DELETE + executemany 同事务 | 同左（半路失败不留半截数据） |

## 状态迁移

```text
QUEUED（Java 建记录并发消息时）
   │ worker 收到消息
   ▼
PROCESSING（ingest_document 执行中）
   ├─ 成功 → READY（pages、chunk_count 回写，error 清空）
   └─ 失败 → FAILED（error = str(exc)[:500] 截断）
```

- `documents.status` 是 **Java 和 Python 两边共享的事实**——Python 只写状态，Java 只读状态；
- 每次 UPDATE 带 `updated_at = now()`，前端可据此显示"处理中 30s"。

## 为什么写入必须异步

| | 同步 HTTP 做完上传 | 异步 MQ（本方案） |
|---|---|---|
| 耗时 | 解析 100 页 + embedding ≈ 30s+ | HTTP 立即返回，worker 慢慢跑 |
| 超时 | 网关/客户端 30s 超时即断 | 请求与任务解耦 |
| 失败重试 | 客户端重传文件 | 重发消息即可（`replace` 幂等） |
| 职责 | Java 要等、要扛长连接 | Java 只存文件 + 发消息 + 查状态 |

## 实测（D19 当天）

| 步骤 | 验证 | 结果 |
|---|---|---|
| schema | `docker exec pgvector psql ... \dt` | `app_user`、`documents` 与 `rag_chunks` 共存 |
| 读路径 | `curl POST /rag/ask` | 200，`answer + sources`（sources 含 n/page_start/page_end/content） |
| 摄入手跑 | `ingest_document("0000...0001")` 不经 MQ | `{'pages': 121, 'chunks': 444}`，`documents` 仍 `QUEUED`（状态归 worker 管） |
| 消费者 | worker 连本地 RabbitMQ | 打印 `waiting for rag.ingest messages...` |
| 导入 | `import src.api.main, src.rag.worker` | ok；commit `f5d5a3c` |

## 边界与局限

1. **今天不写 Java**：Python 侧先可单独验证，D20 的 Spring Boot 从干净状态起步——两条路径的契约（`/rag/ask` schema、`document_id` 消息、`documents.status`）今天已冻结；
2. **`/rag/ask` 无鉴权、无流式**：每题同步等一次完整 RAG（含 LLM），演示够用；鉴权是 D20，SSE 流式已有 `/chat/stream` 模式可复用；
3. **失败即 ack，无重试队列**：`FAILED` 落库后消息不 redelivery（防无限重试），人工/上层重发消息即可，靠 `replace_document_chunks` 幂等兜底；
4. **`prefetch_count=1` + 单 worker**：串行消费，一次一条——embedding 本身吃资源，多并发要先想清 PG/模型压力；
5. **`error` 截断 500 字符**：状态列存得下，完整 traceback 只在 worker 终端。

## 位置与接口

```text
D17 混合检索（0.950）→ D18 rerank + 引用评测（1.000 / 0.950）
        ↓
D19 服务化（今天）：/rag/ask 读路径 + rag.ingest 写路径 + 共享 schema
        ↓ 契约已冻结
D20 Spring Boot 接入（鉴权）→ D21 上传 + MQ 联调 → D22 compose → D23 前端
```

一句话：**读路径把 `answer()` 包成 Pydantic 契约给 Java 调，写路径用"消息只带 document_id + worker 回写 documents.status"把 30 秒的摄入挪出 HTTP；`replace_document_chunks` 按 doc_id 删是幂等重跑的前提，成败都 ack 是防无限 redelivery 的前提。**
