这是 RAG / 文档入库流水线里的常见约定：`pages.jsonl` 是“一页一行”的原始文本，`chunks_<strategy>.jsonl` 是“一个 chunk 一行、附带来源元数据”的切分产物。分两块说。

## 一、切成 `chunks_<strategy>.jsonl` 且带页码元数据的优点

**1. 溯源（citation）**
每条 chunk 带 `page` 字段，检索命中后能告诉用户“这句话出自第几页”。回答里附页码、点回原文，是 RAG 可信度的关键。只存整段文本、不存页码，检索结果就是“无源之水”。

**2. 一行一个 chunk，天然适配流式处理**
JSONL 逐行读写，可以边切边写、边读边 embed，不用把整个文件 load 进内存。出错时定位到具体某一行，也方便。

**3. `<strategy>` 入文件名，便于对比**
`chunks_fixed.jsonl`、`chunks_recursive.jsonl`、`chunks_semantic.jsonl` 并存，同一份 `pages.jsonl` 产多套切分结果。评估哪种策略召回好、调试 bad case 时不用反复重切，直接 A/B。

**4. 元数据跟着 chunk 走，入库后不丢**
典型一行长这样：

```json
{"chunk_id": "p3-c2", "page": 3, "text": "...", "strategy": "recursive", "start_char": 420, "end_char": 880}
```

`page` 用于溯源，`chunk_id` 用于去重/引用，`start_char/end_char` 用于精确定位原文。向量库里把这些作为 metadata 存，检索时能一起返回。

**5. 切分与入库解耦**
切分产物是中间文件，embedding 挂了、换模型、换向量库，都可以从 `chunks_*.jsonl` 重跑，不用重新解析 PDF、重新切。也方便人工抽查 chunk 质量。

**6. 评估与调试**
算 recall@k、看命中 chunk 是否跨页断裂、统计每页 chunk 数分布，都直接在这个 jsonl 上做。

## 二、`CHUNK_SIZE` 和 `CHUNK_OVERLAP`

| 参数 | 含义 | 单位取决于实现 |
|---|---|---|
| `CHUNK_SIZE` | **每个 chunk 的目标最大长度**，超过就切 | 常见是字符数、token 数或词数，看切分器约定 |
| `CHUNK_OVERLAP` | **相邻 chunk 之间重叠的长度**，即下一个 chunk 往回多取多少 | 与 `CHUNK_SIZE` 同单位，通常取 `CHUNK_SIZE` 的 10%–20% |

**`CHUNK_SIZE` 的权衡**

- 太大：一个 chunk 塞太多内容，检索向量被稀释、命中不精准，塞进 prompt 也贵、还容易超上下文。
- 太小：语义被切碎，单条 chunk 信息不足，召回碎片化，需要多召回几条才能拼出完整答案。
- 典型值：几百 token（如 300–800），按文档类型调。

**`CHUNK_OVERLAP` 的作用**

防止切分点正好落在句子/段落中间，把关键信息切两半。重叠让边界附近的内容在两个 chunk 里都出现，检索时至少有一个 chunk 保留完整语义。

- 太小或为 0：边界信息丢失，问“跨边界的那句话”可能两个 chunk 都召回不全。
- 太大：chunk 间大量重复，存储和 embedding 成本上升，检索结果重复度高、去重麻烦。

**一个具体例子**

`CHUNK_SIZE=500`、`CHUNK_OVERLAP=100`（字符）：

- chunk1：字符 `[0, 500)`
- chunk2：字符 `[400, 900)`（往回重叠 100）
- chunk3：字符 `[800, 1300)`

相邻 chunk 共享 100 字符，边界处不会“裸切”。

## 三、和页码元数据的关系

注意一个细节：**chunk 可能跨页**。如果按固定大小切，一个 chunk 可能同时包含第 3 页末尾和第 4 页开头。这时页码元数据要么记 `page_start`/`page_end`，要么约定**先按页切、页内再切**，保证每个 chunk 只属于一页——后者更简单，也和你“从 `pages.jsonl` 切”的流程一致：每行是一页，页内切 chunk，每条 chunk 继承该行的 `page`。如果允许跨页，就要处理 `page` 变成范围的问题，溯源时也得说明“跨 3–4 页”。

一句话：`CHUNK_SIZE` 控粒度、`CHUNK_OVERLAP` 保边界语义；`chunks_<strategy>.jsonl` + 页码元数据让检索结果**可溯源、可评估、可换策略重跑**。