# D11 检测题（Embedding 与 pgvector 入库）

建议先合上笔记作答，再对照答案。

## 1. `embed_documents` 和 `embed_query` 为什么要分开？混用会怎样？

BGE 这类模型是**非对称检索**模型：查询侧加检索指令前缀（"为这个句子生成表示以用于检索相关文章："），文档侧不加。`embed.py` 因此提供两个入口：

```python
get_model()                 # @lru_cache 单例，模型只加载一次
├── embed_documents(texts)  # 文档侧 get_model().embed(texts)
└── embed_query(query)      # 查询侧 get_model().query_embed(query)
```

| 用法 | 结果 |
| --- | --- |
| 正确：query 走 `embed_query`、文档走 `embed_documents` | 两侧向量在同一"检索语义空间"，相似度可比 |
| 查询也走 `embed` | 丢查询前缀，查询向量偏移，召回变差 |
| 文档也走 `query_embed` | 文档被污染成"查询语义"，更糟 |

混用**不报错**——维度都是 512，SQL 照跑——但相似度失真，表现为"检索能跑但召回质量下降"，这类 bug 最难发现。本质是拿"苹果的坐标"和"橘子的坐标"算距离。

一句话：**文档侧 `embed`、查询侧 `query_embed` 必须配对；混用不报错但向量空间错位，召回悄悄变差。**

## 2. `rag_chunks` 表怎么建起来的？为什么现在不建 HNSW 索引？

`ensure_schema()` 两步：

```sql
CREATE EXTENSION IF NOT EXISTS vector;          -- ① pgvector 是 PG 扩展，先启用
CREATE TABLE IF NOT EXISTS rag_chunks (         -- ② 建表
    id BIGSERIAL PRIMARY KEY,
    doc_id TEXT NOT NULL, strategy TEXT NOT NULL,
    chunk_id INTEGER NOT NULL,
    page_start INTEGER NOT NULL, page_end INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(512) NOT NULL,             -- 维度必须 = EMBEDDING_DIM
    UNIQUE (doc_id, strategy, chunk_id)         -- 同文档同策略不重复行
);
```

连接层两个易错点：每条连接要 **`register_vector(conn)`**（否则 `cannot adapt type 'list'`）；插入用 **`Vector(vec)`** 而非裸 Python list。

**不建索引的原因**：W2 只有一两百个 chunk，顺序精确扫描 `<=>` 足够快、语义直白；HNSW/IVF 是"数据量上来再引入"的加速手段，本周调它既无收益又添复杂度。`strategy` 列则让多套切片的向量混存一张表而口径可隔离——D12 的 `WHERE strategy` 依赖它。

一句话：**先 `CREATE EXTENSION vector` 再建 512 维表，连接必 `register_vector`；几百条数据精确扫描就够，HNSW 等量大再说。**

## 3. 为什么 DELETE + INSERT 必须在同一个 `transaction()` 里？反例的坑是什么？

```python
# 反例：先提交、再出错
conn.execute("DELETE FROM rag_chunks WHERE strategy = %s", ...)  # 已提交：旧数据没了
cur.executemany("INSERT ...", rows)   # 这里失败（模型崩/网络断/维度不对）
```

后果分两档，都比"这次重跑失败"严重：

- **全空**：该 strategy 检索一条都查不到——线上"知识库空了"；
- **半截**：DELETE 成功、INSERT 只插了一半——能跑但结果残缺，比全空更隐蔽。

放进 `with conn.transaction()` 后，DELETE 和 INSERT **要么都提交、要么都回滚**：INSERT 中途失败连 DELETE 一起回滚，表里还是旧数据，服务不中断；且提交前其他连接看不到"删了没插"的中间态。

为什么不用 UPSERT（`ON CONFLICT`）：数据来源是**全量文件**，重跑时新批次可能比旧批次少 chunk（切分参数改了）——UPSERT 删不掉旧批次多出来的行，变成脏数据。按 `WHERE strategy` 全删再全插，表里才是当前文件的**精确镜像**，且只动当前 strategy、不影响其他策略。

一句话：**同事务让"删旧+插新"原子化——回滚保住旧数据，全删再插保证精确镜像，先提交再失败就是"知识库空了/半截数据"。**

## 4. `<=>` 是什么算子？`score` 和它什么关系？

pgvector 的 `<=>` 是**余弦距离**算子：

```text
distance = 1 - cosine_similarity     ← 这就是 <=> 的定义
越小越相似（0 = 完全同向），值域理论 [0, 2]，文本检索通常落 [0, 1]
```

| `<=>` 距离 | `1 - 距离` 的 score | 含义 |
| --- | --- | --- |
| 0.0 | 1.0 | 完全同向 |
| 0.3 | 0.7 | 比较相关 |
| 0.39 | 0.61 | 弱相关/字面沾边 |

排序用 `<=>` 升序（天然"最相似在最前"）；展示层包一层 `score = 1 - distance` 变成"越大越像"（D12 `search` 的 `1 - (embedding <=> %s) AS score` 就是这个换算，**只影响显示不影响排序**）。

另一条纪律：**入库和查询必须同一个模型**——换模型 = 换维度 = 整张表 `DROP` 重建，所以 `EMBEDDING_MODEL` 集中在一个常量里。

一句话：**`<=>` 是余弦距离、越小越近，score = 1 - 距离只是人性化换算；模型一换整表重建，距离语义才成立。**

## 5. `ingest(strategy)` 的完整流程是什么？怎么判它幂等？

```text
1. load_chunks(strategy)      读 chunks_<strategy>.jsonl（一行一个 chunk）
2. ensure_schema()            CREATE EXTENSION + CREATE TABLE IF NOT EXISTS
3. embed_documents(contents)  批量出 512 维向量（一次前向，非逐条）
4. 组 rows：zip(chunks, embeddings, strict=True) + Vector(vec)
   ← strict=True：向量数和 chunk 数对不上直接抛错，防错位入库
5. 同一事务：DELETE WHERE strategy=%s → executemany INSERT
6. 打印 chunks 数和耗时，返回 len(rows)
```

幂等判据：**同一条 `ingest --strategy fixed` 连续跑两次，`SELECT count(*)` 不变**——因为每次都是"删光该 strategy 再全量重插"，不产生重复行；`UNIQUE (doc_id, strategy, chunk_id)` 是第二道保险。中途异常时事务回滚，表里不留半批数据。

边界：`ingest` 按 `strategy` 删，只适合**离线全量重建**；上传单文档的替换场景要用 D19 的 `replace_document_chunks`（按 `doc_id` 删）——用错会清掉其他文档的向量。

一句话：**读文件→批量 embed→同事务删插，连跑两次行数不变就是幂等；strict 校验防错位，strategy 删与 doc_id 删各有适用场景。**
