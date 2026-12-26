# D19 · RAG 服务化：FastAPI 接口 + 异步入库消费者（W3 周三，2h）

- 日期：12/30 周三
- 用时：2h
- 改动：`src/api/rag_routes.py`、`src/api/main.py`、`src/rag/store.py`、`src/rag/ingest_document.py`、`src/rag/worker.py`、`sql/w3_schema.sql`
- 前置：D18 完成；`pgvector` 容器仍在跑

## Why（只读）

到今天为止，RAG 还是一条命令行脚本。接下来 Java 业务层只能通过 HTTP 调用它，并要把上传的 PDF 变成异步任务。今天补上 Python 侧的**服务边界**：

```
Java --HTTP--> FastAPI /rag/ask --> hybrid + rerank --> answer + sources
Java --RabbitMQ--> rag.ingest --> Python worker --> 解析/切片/embedding/入库
```

今天的两个关键点：

1. **读取路径**：把 `answer()` 暴露成带 Pydantic 入参/出参的 `/rag/ask`；Java 收到 Deep Chat 的请求后只需要转发 `{question}`。
2. **写入路径**：上传是长任务（解析 100 页 + embedding），不能占着 HTTP 请求等。Java 只负责保存文件和发消息，Python worker 慢慢消费。`documents.status` 是两边共享的事实。

> **不要今天把 Java 也写进来。** 先把 Python 侧可单独验证；明天的 Spring Boot 从干净状态起步。

## What（只读）

1. **`POST /rag/ask`**：请求 `{question}`，响应 `{answer, sources}`；source 至少包含 `n / doc_id / page_start / page_end / content / score`。
2. **队列消息只带 `document_id`**：文件路径约定为 `${UPLOAD_DIR}/${document_id}.pdf`；不要把二进制塞进 MQ。
3. **共享 schema**：`sql/w3_schema.sql` 一次建 `app_user`、`documents` 两张表；Java 和 Python 都用这张表的状态。
4. **消息消费者必须 ack**：处理成功/失败都 ack，防无限 redelivery；设 `prefetch_count=1`，避免一次拉太多。
5. **状态迁移**：`QUEUED → PROCESSING → READY`，异常则 `FAILED` 并把错误写进 `error`（截断）。
6. **不要把 W2 的 `ingest()` 拿来处理上传**：它会按 strategy 清空旧数据、且依赖本地 JSONL。上传要用 `replace_document_chunks(doc_id, ...)`，只替换这份文档的块。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 8 章](https://datawhalechina.github.io/hello-agents/#/chapter8/第八章%20记忆与检索) 的 8.2.3–8.2.5 | MemoryTool / MemoryManager 的职责怎么分？四种记忆类型分别放什么？ |
| 下午 | [RabbitMQ 官方 Work Queues 教程（Python）](https://www.rabbitmq.com/tutorials/tutorial-two-python) | 为什么消费者要做 ack？`prefetch_count=1` 解决什么？durable queue 保住的是什么？ |

## How

### S1（15 分钟）装 pika、落共享 schema

```bash
cd ~/ai/agent-lab
uv add pika
mkdir -p sql
```

新建 `sql/w3_schema.sql`：

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS app_user (
    id BIGSERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES app_user(id),
    filename TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED',
    pages INTEGER,
    chunk_count INTEGER,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

应用到现有 pgvector（W2 的 `rag_chunks` 不会被动到）：

```bash
docker exec -i pgvector psql -U postgres < sql/w3_schema.sql
docker exec pgvector psql -U postgres -c "\dt"
```

**预期**：能看到 `app_user`、`documents`、`rag_chunks` 等表。`CREATE EXTENSION` 可能提示 already exists，正常。

### S2（25 分钟）加 `/rag/ask` 路由

新建 `src/api/rag_routes.py`：

```python
"""暴露给 Java 业务层的内部 RAG 接口。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.rag.answer import answer

router = APIRouter(prefix="/rag", tags=["rag"])


class RagQuestion(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


class RagSource(BaseModel):
    n: int
    doc_id: str | None = None
    chunk_id: int | None = None
    page_start: int
    page_end: int
    content: str
    score: float | None = None


class RagAnswer(BaseModel):
    answer: str
    sources: list[RagSource]


@router.post("/ask", response_model=RagAnswer)
async def rag_ask(req: RagQuestion) -> RagAnswer:
    result = await answer(req.question, top_k=5)
    return RagAnswer(answer=result["answer"], sources=result["sources"])
```

在 `src/api/main.py` 里改两行：顶部 import，创建 `app` 后 include：

```python
from src.api.rag_routes import router as rag_router

app = FastAPI(title="agent-lab")
app.include_router(rag_router)
```

启动服务并调用（另开一个终端）：

```bash
PYTHONPATH=. uv run uvicorn src.api.main:app --port 8000
```

```bash
curl -s http://localhost:8000/rag/ask \
  -H 'content-type: application/json' \
  -d '{"question":"用你知道答案的问题"}' | uv run python -m json.tool
```

**预期**：HTTP 200；JSON 有 `answer` 和 `sources`。`sources` 每条至少有 `n / page_start / page_end / content`。这可能会多花一次 LLM 调用，用你熟悉的问题。

### S3（35 分钟）补上"替换单文档 chunks"和 ingestion 函数

在 `src/rag/store.py` 的 `search()` 后加（**不要用 W2 的 `ingest()`**）：

```python
def replace_document_chunks(doc_id: str, strategy: str, chunks: list[dict]) -> int:
    """用一份文档的 chunks 替换它在 rag_chunks 里的向量。"""
    if not chunks:
        raise ValueError("没有可入库的 chunks")
    ensure_schema()
    embeddings = embed_documents([c["content"] for c in chunks])
    rows = [
        (
            doc_id, strategy, c["chunk_id"],
            c["page_start"], c["page_end"], c["content"], Vector(vec),
        )
        for c, vec in zip(chunks, embeddings, strict=True)
    ]
    with connect() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM rag_chunks WHERE doc_id = %s", (doc_id,))
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO rag_chunks
                        (doc_id, strategy, chunk_id, page_start, page_end, content, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    rows,
                )
    return len(rows)
```

新建 `src/rag/ingest_document.py`：

```python
"""把上传目录中的一个 PDF 摄入当前生效的检索索引。"""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path

from src.rag.chunk import fixed_chunks, heading_chunks, semantic_chunks
from src.rag.load import load_pages
from src.rag.store import replace_document_chunks

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
STRATEGY = os.getenv("RAG_STRATEGY", "semantic")
CHUNKERS = {
    "fixed": fixed_chunks,
    "heading": heading_chunks,
    "semantic": semantic_chunks,
}


def ingest_document(doc_id: str) -> dict:
    pdf_path = UPLOAD_DIR / f"{doc_id}.pdf"
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF 不存在: {pdf_path}")
    pages = load_pages(pdf_path)
    if not pages:
        raise ValueError("PDF 没有可抽取的文字（可能是扫描件）")
    chunks = CHUNKERS[STRATEGY](pages, doc_id=doc_id)
    count = replace_document_chunks(doc_id, STRATEGY, [asdict(chunk) for chunk in chunks])
    return {"pages": len(pages), "chunks": count}
```

**手工冒烟一次**（不需要 RabbitMQ，验证函数本身能跑）：

```bash
mkdir -p uploads
# 选一个 UUID；把已有 PDF 复制成约定的文件名
DOC_ID=00000000-0000-0000-0000-000000000001
cp data/rag/source.pdf "uploads/$DOC_ID.pdf"
docker exec pgvector psql -U postgres -c \
  "INSERT INTO app_user (username,password_hash) VALUES ('worker-smoke','x') ON CONFLICT DO NOTHING;"
docker exec pgvector psql -U postgres -c \
  "INSERT INTO documents (id,user_id,filename,status) VALUES ('$DOC_ID', (SELECT id FROM app_user WHERE username='worker-smoke'), 'source.pdf', 'QUEUED');"
PYTHONPATH=. uv run python - <<PY
from src.rag.ingest_document import ingest_document
print(ingest_document("$DOC_ID"))
PY
```

**预期**：输出 `{'pages': 121, 'chunks': 444}`（你当前 semantic 的 chunk 数）。`documents` 里这时仍是 `QUEUED`，因为状态更新由 S4 的 worker 负责。这个手工测试在 D21 还会真实复用。

验证完清掉这次手工测试，避免 D21 又多一份重复上下文：

```bash
docker exec pgvector psql -U postgres -c \
  "DELETE FROM rag_chunks WHERE doc_id='00000000-0000-0000-0000-000000000001'; DELETE FROM documents WHERE id='00000000-0000-0000-0000-000000000001';"
```

### S4（30 分钟）写 worker 并验证它能消费

新建 `src/rag/worker.py`：

```python
"""RabbitMQ 消费者：接收 document_id，处理 PDF 并回写 documents 状态。"""

from __future__ import annotations

import json
import os

import pika
import psycopg

from src.rag.ingest_document import ingest_document
from src.rag.store import DB_URL

QUEUE = "rag.ingest"
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/%2F")


def set_status(document_id: str, status: str, *, pages: int | None = None,
               chunk_count: int | None = None, error: str | None = None) -> None:
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute(
            """
            UPDATE documents
            SET status = %s, pages = COALESCE(%s, pages),
                chunk_count = COALESCE(%s, chunk_count), error = %s,
                updated_at = now()
            WHERE id = %s::uuid
            """,
            (status, pages, chunk_count, error, document_id),
        )


def on_message(channel, method, properties, body) -> None:
    document_id = None
    try:
        document_id = json.loads(body)["document_id"]
        set_status(document_id, "PROCESSING")
        result = ingest_document(document_id)
        set_status(document_id, "READY", pages=result["pages"],
                   chunk_count=result["chunks"], error=None)
        print(f"READY {document_id}: {result}", flush=True)
    except Exception as exc:
        print(f"FAILED {document_id}: {exc}", flush=True)
        if document_id:
            set_status(document_id, "FAILED", error=str(exc)[:500])
    finally:
        channel.basic_ack(delivery_tag=method.delivery_tag)


def main() -> None:
    connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=QUEUE, on_message_callback=on_message)
    print("waiting for rag.ingest messages...", flush=True)
    channel.start_consuming()


if __name__ == "__main__":
    main()
```

启动一个本地 RabbitMQ（只用于开发和 D21 的 Java 联调；D22 会换成 compose 里的服务）：

```bash
docker run -d --name rabbitmq -p 5672:5672 -p 15672:15672 rabbitmq:4-management
docker logs --tail 20 rabbitmq
```

等日志出现 `Server startup complete` 后开一个终端跑 worker；看到 `waiting for rag.ingest messages...` 就说明连上了。先 Ctrl-C，D21 再发消息给它。也可以用浏览器打开 `http://localhost:15672`（guest / guest）看队列。

### S5（15 分钟）验证与提交

```bash
uv run python -c "import src.api.main, src.rag.worker; print('ok')"
git add -A
git commit -m "D19: expose RAG API and async ingestion worker"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "from src.api.main import app; print('routes ok')"
docker exec pgvector psql -U postgres -c "SELECT column_name, data_type FROM information_schema.columns WHERE table_name='documents';"
PYTHONPATH=. uv run python -m src.rag.answer "你确定 PDF 有答案的问题" --mode rerank
```

## Done

- [ ] `sql/w3_schema.sql` 已应用，`app_user` 和 `documents` 存在
- [ ] `POST /rag/ask` 返回 `answer + sources`
- [ ] `replace_document_chunks` 只替换一个 doc_id 的块，不动其他文档
- [ ] `ingest_document()` 能手工跑通一份 PDF
- [ ] `worker.py` 能连上 RabbitMQ，打印 waiting
- [ ] 知道为什么 HTTP 上传不能同步做完这 30 秒的 embedding/解析
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `psql: command not found` | 用 `docker exec -i pgvector psql ...`；或 `docker exec -i pgvector psql -U postgres -d postgres < sql/w3_schema.sql` |
| `/rag/ask` 返回 500 | 看 uvicorn 终端 traceback；最常见是 `answer()` 的 mode/strategy 参数或重排模型尚未加载 |
| `DETAIL: Key (id)=(...) already exists` | 手工测试的 UUID 之前建过；删掉那一行或换一个新 UUID |
| `ingest_document` 报文件不存在 | `uploads/<UUID>.pdf` 的文件名必须正好是 UUID；从仓库根目录运行，`UPLOAD_DIR` 默认是 `uploads` |
| worker 连不上 RabbitMQ | 等容器启动完整；`docker logs rabbitmq` 看 5672 是否报错；用 `RABBITMQ_URL` 指向正确地址 |
| worker 一直 waiting | 队列名两边必须都是 `rag.ingest`；查询 `docker exec rabbitmq rabbitmqctl list_queues` |
| Worker 重复处理消息 | 先检查是否在 ack 前异常退出；W3 允许重跑幂等（`replace_document_chunks` 会先删旧 doc 的块） |
| 想看 `documents` 状态 | `docker exec pgvector psql -U postgres -c "SELECT id,status,pages,chunk_count,error FROM documents;"` |
| 用到旧 `ingest()` 导致别的文档消失 | 上传路径只能调用 `replace_document_chunks(doc_id, ...)`；W2 的 `ingest()` 仍只用于离线源文档 |
