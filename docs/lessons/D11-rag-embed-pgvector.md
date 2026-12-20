# D11 · Embedding 与 pgvector：把切片变成可检索的向量（W2 周二，2h）

- 日期：12/22 周二
- 用时：2h
- 改动：`src/rag/embed.py`、`src/rag/store.py`、`pyproject.toml`、`uv.lock`
- 前置：D10 完成；Docker 的 `pgvector` 容器可用

## Why（只读）

关键词搜索只能匹配"字面"。用户问"怎样减少模型胡说"，文档里写的是"缓解大语言模型的幻觉"——没有共同关键词，但意思一样。

Embedding 把一段文本变成固定长度的数字向量（这里是 512 个数）。语义相近的文本，向量方向也接近。于是检索可以变成：

```
query 向量  ──比较余弦相似度──  chunk 向量
                           ↓
                      取最近的 top-k 块
```

pgvector 让 Postgres 能存这些向量、用 `<=>` 算余弦距离、按距离排序。它只是一个数据库扩展：**向量和原始文字、页码放在同一张表里**，检索时一起取回来。

> DeepSeek 的 Key 继续只负责"生成"；embedding 用本地的 `fastembed` + `BAAI/bge-small-zh-v1.5`（512 维、中文、约 90MB，不需要再申请一个 Key）。换 embedding 模型时，维度也会变，整张表必须重建——所以模型名要集中写在一个常量里。

## What（只读）

1. **embedding 是文本的语义坐标**。它不能替代生成模型，也不能保证绝对正确；它只负责"把意思相近的文本放在附近"。
2. **入库和查询必须用同一个模型**。入库用 `embed_documents()`，查询用 `query_embed()`；混用不同模型或不同维度，结果没有意义。
3. **余弦相似度**：向量方向越接近越大。pgvector 的 `<=>` 是余弦**距离**：`distance = 1 - similarity`，所以 `distance` 越小越相似。
4. **ingest 必须幂等**。同一种 strategy 可以重跑：先删旧数据，再写新数据，不产生重复行。
5. **表结构**：`doc_id / strategy / chunk_id / page_start / page_end / content / embedding`。`(doc_id, strategy, chunk_id)` 唯一；`strategy` 让我们周五四套切片实验结果可共存。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 3 章](https://datawhalechina.github.io/hello-agents/#/chapter3/第三章%20大语言模型基础) 的 3.2.1、3.2.3、3.2.4 | prompt 用什么控制输出？模型名字变了以后，调用代码哪些部分应该不变？ |
| 下午 | [FastEmbed 支持的模型](https://qdrant.github.io/fastembed/examples/Supported_Models/) + [pgvector README](https://github.com/pgvector/pgvector) 的 "Vector Similarity" / "Querying" 两段 | `bge-small-zh-v1.5` 是几维？`<=>` 返回的是距离还是相似度？ |

## How

### S1（15 分钟）确认数据库和 vector 扩展在线

```bash
cd ~/ai/agent-lab
docker start pgvector 2>/dev/null || docker run -d --name pgvector \
  -e POSTGRES_PASSWORD=postgres -p 5432:5432 pgvector/pgvector:pg17
sleep 2
docker exec pgvector psql -U postgres -c "CREATE EXTENSION IF NOT EXISTS vector;"
docker exec pgvector psql -U postgres -c "SELECT extversion FROM pg_extension WHERE extname='vector';"
```

**预期**：最后一条能看到一个版本号（具体数字不重要）。

如果 `docker exec` 报 database starting up，等 5 秒再试。端口 5432 被占时用 5433 启动容器，并设置 `RAG_DATABASE_URL`（见"卡住时"）。

### S2（25 分钟）装依赖，先确认模型能出向量

```bash
uv add fastembed "psycopg[binary]" pgvector
uv run python - <<'PY'
from fastembed import TextEmbedding

model = TextEmbedding(model_name="BAAI/bge-small-zh-v1.5")
vec = next(iter(model.embed(["检索增强生成"])))
print("dim:", len(vec))
print("first 3:", vec[:3])
PY
```

**预期**：`dim: 512`。第一次运行会下载约 90MB 的模型文件（缓存到用户目录，之后不用再下）；国内网络如果卡住，见"卡住时"的镜像设置。

### S3（30 分钟）写 `src/rag/embed.py`

```python
"""Embedding 封装：入库用 embed，查询用 query_embed。"""

from __future__ import annotations

from functools import lru_cache

from fastembed import TextEmbedding

EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
EMBEDDING_DIM = 512


@lru_cache(maxsize=1)
def get_model() -> TextEmbedding:
    return TextEmbedding(model_name=EMBEDDING_MODEL)


def embed_documents(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    return [vec.tolist() for vec in get_model().embed(texts)]


def embed_query(query: str) -> list[float]:
    return next(iter(get_model().query_embed(query))).tolist()
```

验证"语义相近的分数更高"（这里临时写一个 `cosine`，明天会讲距离）：

```bash
uv run python - <<'PY'
from src.rag.embed import embed_documents, embed_query

def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb)

q = embed_query("怎样减少大语言模型胡编乱造？")
d = embed_documents([
    "检索增强生成可以缓解大语言模型的幻觉问题。",
    "今天北京天气晴朗，适合出门散步。",
])
print("相关:", round(cosine(q, d[0]), 3))
print("无关:", round(cosine(q, d[1]), 3))
PY
```

**预期**：`相关` 明显大于 `无关`。具体数字不固定，看相对关系。

**S3 判据**：`embed_documents` 返回 `list[list[float]]`，每条 512 维；`embed_query` 返回 512 维；同一句话重复调用不重新加载模型（`lru_cache`）。

### S4（35 分钟）写 `src/rag/store.py`：建表 + 入库

今天只写入库；明天的 D12 会往同一个文件里加 `search()`。

```python
"""把 chunks_<strategy>.jsonl 写入 pgvector。"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector

from src.rag.embed import embed_documents

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
DB_URL = os.getenv(
    "RAG_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/postgres",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rag_chunks (
    id BIGSERIAL PRIMARY KEY,
    doc_id TEXT NOT NULL,
    strategy TEXT NOT NULL,
    chunk_id INTEGER NOT NULL,
    page_start INTEGER NOT NULL,
    page_end INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(512) NOT NULL,
    UNIQUE (doc_id, strategy, chunk_id)
)
"""


def connect() -> psycopg.Connection:
    conn = psycopg.connect(DB_URL, autocommit=True)
    register_vector(conn)
    return conn


def ensure_schema() -> None:
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    with connect() as conn:
        conn.execute(SCHEMA_SQL)


def load_chunks(strategy: str) -> list[dict]:
    path = DATA_DIR / f"chunks_{strategy}.jsonl"
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def ingest(strategy: str = "fixed") -> int:
    chunks = load_chunks(strategy)
    ensure_schema()
    t0 = time.perf_counter()
    embeddings = embed_documents([c["content"] for c in chunks])
    rows = [
        (
            c["doc_id"], c["strategy"], c["chunk_id"],
            c["page_start"], c["page_end"], c["content"], Vector(vec),
        )
        for c, vec in zip(chunks, embeddings, strict=True)
    ]
    with connect() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM rag_chunks WHERE strategy = %s", (strategy,))
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO rag_chunks
                        (doc_id, strategy, chunk_id, page_start, page_end, content, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    rows,
                )
    print(f"strategy={strategy} chunks={len(rows)} elapsed={time.perf_counter() - t0:.1f}s")
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["ingest"])
    parser.add_argument("--strategy", default="fixed")
    args = parser.parse_args()
    if args.command == "ingest":
        ingest(args.strategy)


if __name__ == "__main__":
    main()
```

运行：

```bash
PYTHONPATH=. uv run python -m src.rag.store ingest --strategy fixed
```

**预期**（数字和耗时随 PDF 变化）：

```
strategy=fixed chunks=105 elapsed=4.2s
```

再查数据库：

```bash
docker exec pgvector psql -U postgres -c "SELECT strategy, count(*) FROM rag_chunks GROUP BY strategy;"
docker exec pgvector psql -U postgres -c "SELECT chunk_id, page_start, page_end, left(content, 25) FROM rag_chunks ORDER BY chunk_id LIMIT 3;"
```

**预期**：`fixed` 的行数等于 `chunks_fixed.jsonl` 的行数；`page_start` / `page_end` 和切块时一致。

**S4 判据**：同一条 `ingest --strategy fixed` 连续跑两次，`count(*)` 不变（幂等）；如果中途异常，表里不应留下半批数据。

### S5（15 分钟）提交

```bash
git add -A
git commit -m "D11: embed chunks and load pgvector"
```

> 第一次提交时不要把模型缓存目录（默认在 `~/.cache/huggingface` 附近）提交进仓库；它不属于项目。

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.rag.embed, src.rag.store; print('ok')"
docker exec pgvector psql -U postgres -c "SELECT count(*) AS chunks FROM rag_chunks;"
uv run pytest -q
```

## Done

- [ ] pgvector 容器在跑，`vector` 扩展可查到
- [ ] `fastembed` 能加载 `BAAI/bge-small-zh-v1.5`，向量维度是 512
- [ ] `src/rag/embed.py` 区分 `embed_documents` 和 `embed_query`
- [ ] `src/rag/store.py` 能建表并摄入 512 维向量
- [ ] 连续 ingest 两次，行数不重复
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `Cannot connect to the Docker daemon` | 先启动 Docker Desktop；`docker ps` 有输出再继续 |
| `connection refused` / `the database system is starting up` | `docker ps` 看容器状态；等 5 秒再执行命令 |
| 5432 被占 | 容器改 `-p 5433:5432`，运行前 `export RAG_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres` |
| `type "vector" does not exist` | S1 的 `CREATE EXTENSION vector` 没成功；容器要使用 `pgvector/pgvector` 镜像 |
| `cannot adapt type 'list'` / operator does not exist | 连接后要 `register_vector(conn)`，插入/查询用 `Vector([...])`，不要裸 list |
| `expected 512 dimensions` | 用了别的模型或表残留了其他维度；确认 `EMBEDDING_MODEL`，必要时 `DROP TABLE rag_chunks;` 后重建 |
| 第一次 embedding 卡住/下载失败 | 确认网络；可试 `export HF_ENDPOINT=https://hf-mirror.com` 再运行（可能仍慢，耐心或换网络） |
| `No module named psycopg` | `uv add "psycopg[binary]"`，注意引号；`pgvector` 另装 |
| `value too long for type character varying` | 本表的 `content` 是 `TEXT`，不需要限制长度；检查是不是复制代码时改掉了列类型 |
| 想清空重来 | `docker exec pgvector psql -U postgres -c "TRUNCATE rag_chunks;"`，然后重新 ingest |
