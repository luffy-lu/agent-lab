# D19 检测题（RAG 服务化）

建议先合上笔记作答，再对照答案。

## 1. D19 的两条服务路径分别是什么？为什么读同步、写异步？

```text
读（同步）：Java --HTTP POST /rag/ask {question}--> FastAPI --> answer()（hybrid+rerank+生成）
                                                          --> {answer, sources}

写（异步）：Java 存 uploads/<doc_id>.pdf --消息 {document_id}--> rag.ingest 队列
                                                          --> Python worker 摄入
                                                          --> 回写 documents.status
           Java 轮询 status 展示进度
```

**读同步**：一问一答秒级返回，HTTP 天然匹配；Java 只需转发 `{question}`，检索策略/重排/top_k 全封在 Python 侧。

**写异步**：解析 100 页 + embedding 要 30 秒以上，同步占着 HTTP 请求会超时（网关通常 30s 断连）；且失败重试时同步方案要重传文件，异步只需重发消息。所以 Java 只负责存文件 + 发消息，Python worker 慢慢消费，`documents.status` 是两边共享的事实。

一句话：**读是秒级请求-响应，写是分钟级任务——任务就该进队列，不该占着连接等。**

## 2. 队列消息里放什么？`documents.status` 的状态机怎么走？

消息**只带 `document_id`**，文件路径约定 `UPLOAD_DIR/<doc_id>.pdf`。不塞二进制：MQ 不当文件存储、大消息撑爆 broker，路径约定让消息保持几十字节。

状态机：

```text
QUEUED（Java 建记录时的默认值）
  → PROCESSING（worker 收到消息，ingest 执行中）
      → READY   成功：pages/chunk_count 回写，error 清空
      → FAILED  失败：error = str(exc)[:500] 截断
```

每次 UPDATE 都带 `updated_at = now()`。**Python 只写状态、Java 只读状态**——`documents.status` 是两个服务之间唯一共享的事实，`w3_schema.sql` 一次建 `app_user` + `documents` 两张表，W2 的 `rag_chunks` 不动。

一句话：**消息给 ID、状态给进度；QUEUED→PROCESSING→READY/FAILED 四态就是前后端的全部协议。**

## 3. 为什么 worker 成败都要 ack？`prefetch_count=1` 解决什么？

`basic_ack` 放在 `finally` 里，成功失败都执行：

- **不 ack 的后果**：处理中抛异常 → 消息回队 → 重新投递 → 再抛……无限 redelivery，一个坏 PDF 能把 worker 打成死循环；
- **失败也 ack 的代价**：消息被丢弃，不会自动重试——所以失败必须先落 `FAILED` 状态（error 截断 500 字符），重跑靠上层重发消息，靠 `replace_document_chunks` 的幂等兜底。

`prefetch_count=1`：RabbitMQ 默认会一次推给消费者一大堆消息；一次只拉一条意味着**同一时刻只处理一份 PDF**——embedding 吃资源，囤积并发会打爆模型和 PG。它是资源保护，不是吞吐方案。

一句话：**ack 防死循环、状态机承载失败信息、prefetch=1 限并发——三条都是"消费侧纪律"。**

## 4. `ingest()` 和 `replace_document_chunks()` 差在哪？用错会怎样？

```text
W2 ingest():                DELETE ... WHERE strategy = %s   ← 按策略清空
W3 replace_document_chunks: DELETE ... WHERE doc_id   = %s   ← 按文档替换
```

| | W2 `ingest()` | W3 `replace_document_chunks()` |
|---|---|---|
| 数据来源 | 本地 JSONL（离线源文档） | `uploads/<doc_id>.pdf` |
| 删除范围 | **同 strategy 的所有文档** | 仅该 doc_id |
| 用途 | 离线重建索引 | 上传摄入、失败重跑 |
| 幂等 | 重跑=全量重建 | 重跑=只刷这一份，先删后插同事务 |

用错的后果：把 `ingest()` 接到上传流程，**一份新 PDF 上传会清掉所有旧文档的向量**，而且它读的是本地 JSONL 不是上传文件——两重错误。上传路径只能调 `replace_document_chunks(doc_id, ...)`；`ingest()` 继续只用于离线源文档重建。

一句话：**`strategy` 删是"重建索引"，`doc_id` 删是"替换单文档"——上传必须用后者，这是幂等重跑的前提。**

## 5. `ingest_document()` 内部四步是什么？D19 的验证为什么分层做？

四步（`src/rag/ingest_document.py`）：

```text
1. 存在性：UPLOAD_DIR/<doc_id>.pdf 不存在 → FileNotFoundError
2. 抽文字：load_pages()，空页（扫描件）→ ValueError
3. 切片：CHUNKERS[STRATEGY]（默认 semantic，RAG_STRATEGY 可切）
4. 入库：replace_document_chunks() → 返回 {pages, chunks}
```

分层冒烟（每层只测一件事，出错能定位）：

| 层 | 验证 | 通过标志 |
|---|---|---|
| schema | `psql \dt` | `app_user`、`documents`、`rag_chunks` 共存 |
| 读路径 | `curl POST /rag/ask` | 200 + `answer`/`sources` |
| 摄入（不经 MQ） | 手跑 `ingest_document("<uuid>")` | `{'pages': 121, 'chunks': 444}`，status 仍 QUEUED |
| 消费者 | 跑 `worker.py` | 打印 `waiting for rag.ingest messages...` |
| 导入 | `import src.api.main, src.rag.worker` | ok → commit `f5d5a3c` |

手跑那层的意义：**把"摄入函数能跑"和"消息能消费"拆开**——不经 RabbitMQ 就能发现路径/切片/入库的 bug；且手跑后 status 仍是 QUEUED，因为状态更新是 worker 的职责，不是摄入函数的职责。D21 的 Java 联调会真实复用这套约定（UUID 文件名、QUEUED 记录），所以测完要清理测试数据。

一句话：**四步摄入各自能抛错、五层验证各测一段——契约（/rag/ask schema、document_id 消息、status 列）今天冻结，D20 起 Java 按契约接入。**
