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