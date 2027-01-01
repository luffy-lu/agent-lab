# D11 复习：Embedding 与 pgvector 入库

## 一、今天解决什么问题

关键词搜索只能匹配字面：用户问"怎样减少模型胡说"，文档写的是"缓解大语言模型的幻觉"——没有共同关键词，但意思一样。今天把 D10 的 `chunks_*.jsonl` 变成**可按语义检索的向量**，存进 Postgres：

```text
离线：chunks_<strategy>.jsonl → embed_documents() → 512 维向量 → INSERT rag_chunks
在线：（D12 加 search）query → embed_query() → <=> 距离排序 → top-k
```

三个判断：

1. **embedding 是文本的语义坐标**：语义相近的文本向量方向接近；它只负责"把意思相近的放在附近"，不负责生成、不保证正确；
2. **pgvector 只是一个数据库扩展**：向量和原始文字、页码放同一张表，检索时一起取回来——不引入独立向量库；
3. **embedding 用本地模型**（fastembed + `BAAI/bge-small-zh-v1.5`，512 维、约 90MB）：DeepSeek 的 Key 只管生成，embedding 不再申请 Key。

## 二、embedding 调用：`embed.py` 封装层

```python
EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"   # 模型名集中在一个常量里
EMBEDDING_DIM = 512

@lru_cache(maxsize=1)
def get_model() -> TextEmbedding:            # 单例：重复调用不重新加载模型
    return TextEmbedding(model_name=EMBEDDING_MODEL)

def embed_documents(texts): ...              # 文档侧：get_model().embed(texts)
def embed_query(query): ...                  # 查询侧：get_model().query_embed(query)
```

| 要点 | 内容 |
| --- | --- |
| 两个入口必须配对 | `embed_documents` 编码文档、`embed_query` 编码查询（BGE 是非对称检索模型，查询侧带检索前缀、文档侧不带） |
| 混用的后果 | 不报错（维度都是 512）但向量空间错位——"苹果的坐标"和"橘子的坐标"算距离，召回悄悄变差，最难发现 |
| 模型常量 | 换模型 = 换维度 = **整张表重建**，所以模型名必须集中写在一处，不散落在调用点 |
| `lru_cache(1)` | 模型加载（首次约 90MB 下载 + 初始化）只发生一次，后续批量 embed 共享 |

D11 用临时手算 cosine 验证过"相关句分数 > 无关句分数"——`相关: 明显大于 无关`，看相对关系不看绝对值。

## 三、pgvector 表结构与"索引"现状

```sql
CREATE EXTENSION IF NOT EXISTS vector;        -- ensure_schema 第一步

CREATE TABLE IF NOT EXISTS rag_chunks (
    id BIGSERIAL PRIMARY KEY,
    doc_id TEXT NOT NULL,
    strategy TEXT NOT NULL,                   -- 多策略切片结果共存（D15 的 A/B）
    chunk_id INTEGER NOT NULL,
    page_start INTEGER NOT NULL,              -- D10 的页码元数据随向量入库
    page_end INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(512) NOT NULL,           -- 维度必须与 EMBEDDING_DIM 一致
    UNIQUE (doc_id, strategy, chunk_id)       -- 同文档同策略不重复
);
```

- 连接层两件事：`psycopg.connect(DB_URL)` + **`register_vector(conn)`**——不注册会报 `cannot adapt type 'list'`；插入用 `Vector(vec)` 而非裸 list；
- **W2 阶段刻意不建 HNSW/IVF 向量索引**：几百个 chunk 精确扫描（顺序算 `<=>`）足够快、更好理解；数据量上来再引入，别在本周调索引；
- `strategy` 列让 fixed/recursive/semantic 的向量**混存一张表**而口径不混——D12 查询时 `WHERE strategy` 就是为了这个；
- 表结构即契约：D19 的 W3 `w3_schema.sql` 里 `rag_chunks` 是"W2 旧表，不动"。

## 四、批量写入事务：为什么 DELETE + INSERT 必须同事务

`ingest(strategy)` 的核心（`store.py`）：

```python
embeddings = embed_documents([c["content"] for c in chunks])   # 先批量 embed
rows = [...zip(chunks, embeddings, strict=True)...]            # 再组行
with connect() as conn:
    with conn.transaction():                                   # ← 同一事务
        conn.execute("DELETE FROM rag_chunks WHERE strategy = %s", (strategy,))
        cur.executemany("INSERT INTO rag_chunks ...", rows)
```

**反例：先提交 DELETE、INSERT 才出错**（模型崩、网络断、维度不对）：

```python
conn.execute("DELETE ...")   # 已提交——该 strategy 的旧数据没了
cur.executemany("INSERT ...")  # 这里失败 → 表里空了，或只插了一半 = 半截数据
```

后果：该 strategy 检索**一条都查不到**（"知识库空了"），或半截数据更隐蔽——能跑但结果残缺。放进 `conn.transaction()` 后：

| 性质 | 效果 |
| --- | --- |
| 原子性 | DELETE 和 INSERT 要么都提交、要么都回滚——INSERT 中途失败连 DELETE 一起回滚，**旧数据还在，服务不中断** |
| 隔离性 | 提交前其他连接看不到"删了没插"的中间态 |
| 幂等重跑 | 整个"删旧 + 插新"是原子替换，脚本可反复执行，每次表里都是该 strategy 的**完整最新镜像** |

为什么先 DELETE 再 INSERT 而不是 UPSERT：数据来源是全量文件，重跑时新批次可能比旧批次**少** chunk（切分参数改了），`ON CONFLICT` 删不掉旧批次多出来的行；按 `WHERE strategy = %s` 全删再插才精确镜像，且只动当前 strategy、不影响其他策略。判据：**同一条 `ingest --strategy fixed` 连跑两次 `count(*)` 不变**。

## 五、distance operator：`<=>`

- pgvector 的 `<=>` 是**余弦距离**：`distance = 1 - cosine_similarity`，值域 `[0, 2]`（文本检索通常落在 `[0,1]`），**越小越相似**（0 = 完全同向）；
- 排序时按 `<=>` 升序 = 相似度降序；展示时包一层 `score = 1 - distance` 变成"越大越像"（D12 的 `search` SQL 就是这么写的）；
- **入库和查询必须同模型**：换 embedding 模型维度会变，整张 `rag_chunks` 必须 `DROP` 重建——这就是模型名集中管理的原因。

## 六、验证路径与边界

```text
S2：dim: 512（首次下载约 90MB 模型）
S4：ingest --strategy fixed → strategy=fixed chunks=105 elapsed≈4.2s
    连跑两次 count(*) 不变（幂等）；中途异常不留半批数据
Verify：import ok → SELECT count(*) → pytest -q → commit
```

- **今天只写入库**：`search()` 是 D12 的事；embedding 封装层今天定型，后面所有环节（检索、语义切块）都复用它；
- `RAG_DATABASE_URL` 环境变量可指到非默认端口（5433），连接串集中读 env 不写死；
- 模型缓存目录（`~/.cache/huggingface` 附近）不进 Git。

一句话：**`embed.py` 用单例模型区分文档/查询两个编码入口，`store.py` 把 512 维向量和页码元数据同表入库——DELETE+INSERT 同事务保证重跑原子幂等，`<=>` 余弦距离"越小越近"是 D12 top-k 排序的全部依据。**
