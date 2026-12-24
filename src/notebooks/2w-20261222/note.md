┌──────────────────────────── 离线入库 ────────────────────────────┐
│                                                                   │
│  pages.jsonl                                                      │
│    │ 一页一行                                                     │
│    ▼                                                              │
│  切分 (CHUNK_SIZE / CHUNK_OVERLAP)                                │
│    │                                                              │
│    ▼                                                              │
│  chunks_<strategy>.jsonl                                          │
│    │ 一行一个 chunk：{chunk_id, page, text, strategy}             │
│    ▼                                                              │
│  读取 jsonl → 取出 texts                                          │
│    │                                                              │
│    ▼                                                              │
│  embed_documents(texts)  ← 本地 BGE-small-zh-v1.5 (ONNX)          │
│    │ 内部：tokenize → ONNX 前向 → 池化 → numpy                    │
│    ▼                                                              │
│  list[list[float]]   N × 512                                      │
│    │                                                              │
│    ▼  INSERT (text + page + strategy + embedding)                 │
│  ┌──────────────────────────────┐                                 │
│  │ pgvector: chunks 表           │                                 │
│  │ embedding vector(512)        │                                 │
│  └──────────────────────────────┘                                 │
└───────────────────────────────────────────────────────────────────┘

┌──────────────────────────── 在线查询 ────────────────────────────┐
│                                                                   │
│  用户问题 query                                                    │
│    │                                                              │
│    ▼                                                              │
│  embed_query(query)  ← 同一模型，加检索前缀                        │
│    │                                                              │
│    ▼                                                              │
│  query 向量 512 维                                                 │
│    │                                                              │
│    ▼                                                              │
│  SQL:                                                             │
│    SELECT text, page                                              │
│    FROM chunks                                                    │
│    WHERE strategy = 'recursive'      -- 可选元数据过滤             │
│    ORDER BY embedding <=> query_vec                               │
│    LIMIT 5                                                        │
│    │                                                              │
│    ▼                                                              │
│  命中 chunks (text + page + 相似度)                                │
│    │                                                              │
│    ▼                                                              │
│  拼进 prompt → 模型回答 → 附页码溯源                               │
└───────────────────────────────────────────────────────────────────┘

Embedding 封装层（被两侧共用）：
  get_model()  @lru_cache 单例
    ├── embed_documents → 文档侧 embed
    └── embed_query     → 查询侧 query_embed（加检索前缀）


# 自测三问

## 1. 为什么 `embed_query` 和 `embed_documents` 不能随便混用？

**因为 BGE 这类模型是“非对称检索”模型，查询侧需要加检索指令前缀，文档侧不加。**

BGE 中文模型的推荐用法是：查询文本前加类似“为这个句子生成表示以用于检索相关文章：”的前缀，再编码；文档直接编码。`query_embed` 内部做的就是这件事，`embed` 不做。

后果对比：

| 用法 | 查询侧 | 文档侧 | 结果 |
|---|---|---|---|
| 正确 | `query_embed` | `embed` | 查询向量和文档向量在同一个“检索语义空间”里，相似度可比 |
| 混用（查询也走 `embed`） | `embed` | `embed` | 丢了查询前缀，查询向量偏移，召回变差 |
| 混用（文档也走 `query_embed`） | `query_embed` | `query_embed` | 文档被加上“这是查询”的前缀，语义污染，更糟 |

本质：**两个方法产出的向量不在同一语义空间，混用等于拿“苹果的坐标”去和“橘子的坐标”算距离**，维度一样（都是 512）所以不会报错，但相似度失真，表现为“检索能跑但召回质量下降”——这种 bug 最难发现。

一句话：**`embed_documents` 是文档侧编码，`embed_query` 是查询侧编码（带检索前缀），两者必须配对使用；混用不报错但会让向量空间错位、召回变差。**

## 2. `CHUNK_OVERLAP` 设成 0 会有什么具体后果？设成等于 `CHUNK_SIZE` 呢？

### 设成 0：边界“裸切”

```
CHUNK_SIZE=500, OVERLAP=0
chunk0: [0, 500)
chunk1: [500, 1000)   ← 紧挨着，无重叠
```

**具体后果：**

- **边界信息丢失**：一句话、一个段落、一个表格恰好落在 500 的位置，就被切成两半。问“跨边界的那句话”，`chunk0` 有前半、`chunk1` 有后半，**两个 chunk 单独看都不完整**，检索可能两个都召回不全。
- **检索碎片化**：向量只编码半个语义，相似度被稀释，命中率下降。
- **答案拼接困难**：就算两个 chunk 都召回了，拼起来也要靠额外的“相邻 chunk 合并”逻辑，否则回答断裂。

这是为什么默认要留 10%–20% 重叠：让边界附近内容在两个 chunk 里都出现，至少有一个保留完整语义。

### 设成等于 `CHUNK_SIZE`：完全重叠，死循环或退化

```
CHUNK_SIZE=500, OVERLAP=500
chunk0: [0, 500)
chunk1: [500-500, 500+500) = [0, 1000)   ← 起点没前进
```

**具体后果：**

- **步长为 0**：`步长 = CHUNK_SIZE - CHUNK_OVERLAP = 0`，下一个 chunk 起点和上一个相同，切分逻辑要么**死循环**（不断产出同一个窗口），要么实现里加了“至少前进 1”的兜底，变成**每步只前进 1 字符**——产出海量几乎相同的 chunk，存储和 embedding 成本爆炸。
- **每个 chunk 都是全文重复**：如果实现允许 `OVERLAP >= CHUNK_SIZE` 但不死循环，那每个 chunk 基本覆盖同一段，向量高度重复，检索去重困难，毫无信息增量。
- **越界截断**：最后一堆 chunk 都是尾部重复内容。

**正确边界**：`0 <= CHUNK_OVERLAP < CHUNK_SIZE`，通常取 `CHUNK_SIZE` 的 10%–20%。很多切分器会直接校验 `overlap < size`，不满足就抛错或 clamp。

一句话：**OVERLAP=0 让边界信息被裸切、语义碎片化；OVERLAP=CHUNK_SIZE 让步长为 0，轻则产出海量重复 chunk、重则死循环，必须保证 `0 <= overlap < size`。**

## 3. `store.py` 里 DELETE + INSERT 放在同一个 `transaction()` 里，解决了什么问题？

**解决“删了但没插进去”的半成品状态——保证重跑入库的原子性和幂等性。**

### 不加事务会怎样

```python
# 反例：不在事务里
conn.execute("DELETE FROM rag_chunks WHERE strategy = %s", (strategy,))
# ↑ 这里已经提交
cur.executemany("INSERT ...", rows)
# ↑ 如果这里失败（模型崩了、网络断了、维度不对、连接超时）
```

后果：

- **表里该 strategy 的数据被清空，新数据没写进去** → 检索该 strategy 时**一条都查不到**，线上直接“知识库空了”。
- 重跑脚本能修复，但中间这段时间服务是坏的。
- 如果 DELETE 成功、INSERT 只插了一半就失败，表里是**半截数据**，比全空更隐蔽——检索能跑但结果残缺。

### 放进 `transaction()` 后

```python
with connect() as conn:
    with conn.transaction():
        conn.execute("DELETE FROM rag_chunks WHERE strategy = %s", (strategy,))
        with conn.cursor() as cur:
            cur.executemany("INSERT ...", rows)
```

- **原子性**：DELETE 和 INSERT 要么**都提交**，要么**都回滚**。INSERT 中途失败，DELETE 也会被回滚，表里还是原来的旧数据——**服务不中断**，只是这次重跑失败了。
- **隔离性**：事务提交前，其他连接看不到“删了没插”的中间态。
- **幂等重跑**：因为整个“删旧 + 插新”是一个原子替换，所以脚本可以反复执行，每次结果都是“该 strategy 的最新完整一批”，不会重复、不会残缺。

### 为什么先 DELETE 再 INSERT，而不是 UPSERT

- **数据来源是全量文件**：`chunks_<strategy>.jsonl` 是完整的一批，重跑时“新 batch 可能比旧 batch 少 chunk”（比如切分参数改了）。只用 `INSERT ... ON CONFLICT` 的话，**旧批次里多出来的 chunk 不会被删掉**，变成脏数据。先按 strategy 全删再全插，保证表里就是当前文件的精确镜像。
- **只删当前 strategy**：`WHERE strategy = %s` 保证 `fixed` 重跑不影响 `recursive` 的数据，多策略隔离。

### 一句话

**DELETE + INSERT 同事务解决的是“重跑入库中途失败导致该 strategy 数据被清空或半成品”的问题——事务回滚保住旧数据，原子替换保证每次重跑表里都是该策略的完整最新镜像，且不影响其他 strategy。**