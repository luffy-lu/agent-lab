# D19 复习：RAG 服务化（FastAPI 接口 + 异步入库）

## 一、今天解决什么问题

到 D18 为止，RAG 是一条命令行脚本：人跑 `answer()`，看终端输出。W3 要做双服务架构，Java 业务层只能通过 HTTP 调用它，上传的 PDF 还必须变成异步任务。今天补的是 Python 侧的**服务边界**：

```text
Java --HTTP--> FastAPI /rag/ask --> hybrid + rerank --> answer + sources   ← 读
Java --RabbitMQ--> rag.ingest --> Python worker --> 解析/切片/embed/入库   ← 写
```

两个关键判断：

1. **读取是同步的**：一问一答秒级返回，直接包成 HTTP 接口；
2. **写入必须异步**：解析 100 页 + embedding 要 30 秒以上，占着 HTTP 请求会超时——Java 只负责存文件和发消息，Python worker 慢慢消费，`documents.status` 是两边共享的事实。

今天刻意**不写 Java**：先把 Python 侧单独验证干净，D20 的 Spring Boot 从干净状态起步，但契约（请求/响应 schema、消息格式、状态列）今天就冻结。

## 二、读路径：`/rag/ask`

| 组件 | 内容 |
| --- | --- |
| 位置 | `src/api/rag_routes.py`，`APIRouter(prefix="/rag")`，在 `main.py` 里 `include_router` |
| 入参 | `RagQuestion{question: 1..2000 字符}`，Pydantic 校验挡在业务前 |
| 出参 | `RagAnswer{answer, sources}`；每条 `RagSource` 含 `n / doc_id / chunk_id / page_start / page_end / content / score` |
| 实现 | `await answer(req.question, top_k=5)`——复用 D13-D18 全链路，默认 `mode=rerank`（D18 改的默认值） |

要点：**Java 收到 Deep Chat 的请求后只需转发 `{question}`**，不需要知道检索策略、重排模型、top_k——这些都封在 Python 侧。`sources` 是给前端引用展示用的，schema 即契约。

## 三、写路径：消息 + worker + 状态机

```text
Java 存 uploads/<doc_id>.pdf → 发消息 {document_id}（不塞二进制）
    → queue: rag.ingest（durable，prefetch_count=1）
    → worker.on_message:
         PROCESSING → ingest_document(doc_id) → READY / FAILED
         finally → basic_ack（成败都 ack）
    → Java 轮询 documents.status 展示
```

**四条纪律**（每条都对应一个坑）：

1. **消息只带 `document_id`**：文件路径约定 `UPLOAD_DIR/<id>.pdf`；二进制进 MQ 会撑爆消息体，且 MQ 不该当文件存储；
2. **共享 schema**：`sql/w3_schema.sql` 一次建 `app_user`、`documents` 两张表，W2 的 `rag_chunks` 不动——Java 和 Python 读写同一批状态列；
3. **成败都 ack**：`finally` 里 `basic_ack`，否则处理失败的消息会无限 redelivery；失败已落 `FAILED` 状态，重跑靠上层重发消息 + `replace` 幂等；
4. **`prefetch_count=1`**：一次只拉一条，避免 worker 一次囤一堆消息、并发跑多个 embedding 打爆资源。

状态迁移：

```text
QUEUED → PROCESSING → READY（pages/chunk_count 回写，error 清空）
                   └→ FAILED（error = str(exc)[:500] 截断）
```

## 四、最容易踩的坑：`ingest()` vs `replace_document_chunks()`

```text
W2 ingest():                DELETE ... WHERE strategy = %s   ← 清空同 strategy 所有文档
W3 replace_document_chunks: DELETE ... WHERE doc_id   = %s   ← 只动这一份文档
```

| | W2 `ingest()` | W3 `replace_document_chunks()` |
| --- | --- | --- |
| 数据来源 | 本地 JSONL（离线源文档） | `uploads/<doc_id>.pdf` |
| 删除范围 | 同 strategy 全部 | 仅该 doc_id |
| 用途 | 离线重建索引 | 上传摄入、失败重跑（**幂等**） |

把 `ingest()` 拿来处理上传，会**按 strategy 清掉所有旧文档**，且依赖本地 JSONL 而非上传文件。`replace_document_chunks` 先删本 doc 再插、同一事务——这就是"Worker 重复处理消息也安全"的底气。

`ingest_document(doc_id)` 本身只做四件事：文件存在性检查 → `load_pages`（空页 = 扫描件，抛错）→ `CHUNKERS[STRATEGY]` 切片 → `replace_document_chunks`，返回 `{pages, chunks}`。策略由 `RAG_STRATEGY` 环境变量定（默认 semantic），与 W2 评测口径一致。

## 五、验证路径（不依赖 MQ 的分层冒烟）

```text
1. schema：  psql \dt → app_user、documents、rag_chunks 共存
2. 读路径：  curl POST /rag/ask → 200 + answer/sources
3. 摄入手跑：ingest_document("<uuid>") → {'pages': 121, 'chunks': 444}
             （documents 仍是 QUEUED——状态归 worker 管，不归摄入函数管）
4. 消费者：  worker 连 RabbitMQ → 打印 waiting for rag.ingest messages...
5. 导入：    import src.api.main, src.rag.worker → ok → commit
```

第 3 步的意义：**把"摄入函数能跑"和"消息能消费"拆开验证**——手跑不经 MQ 就能发现路径/切片/入库的问题；D21 的 Java 联调会真实复用手跑的这套约定（UUID 文件名、`worker-smoke` 用户、QUEUED 记录）。手跑完要清理测试数据，避免 D21 多一份重复上下文。

## 六、边界与纪律

- **契约冻结**：`/rag/ask` 的 schema、`{document_id}` 消息格式、`documents.status` 状态列——D20-D23 全按这个走，改动要三处同步；
- **今天无鉴权、无流式**：`/rag/ask` 每题同步等完整 RAG，演示够用；鉴权是 D20 的事，SSE 可复用 `/chat/stream` 的现成模式；
- **失败不自动重试**：ack 掉的消息不会回来，`FAILED` 需要人工/上层重发；`error` 截断 500 字符只够看原因，完整 traceback 在 worker 终端；
- **单 worker 串行**：`prefetch_count=1` 是资源保护，不是吞吐方案；要并发先算 PG 和 embedding 模型的压力；
- **本地 RabbitMQ 只是开发用**：D22 会换成 compose 里的服务，`RABBITMQ_URL` 环境变量已预留。

一句话：**读路径用 Pydantic 契约把 `answer()` 封装给 Java，写路径用"消息只带 document_id + worker 回写 status + 成败都 ack"把 30 秒摄入挪出 HTTP；`replace_document_chunks` 按 doc_id 删是幂等的前提，`documents.status` 是两个服务之间唯一共享的事实。**
