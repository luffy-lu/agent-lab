# D12 · 检索：把问题变成 top-k 证据（W2 周三，2h）

- 日期：12/23 周三
- 用时：2h
- 改动：`src/rag/store.py`（加 `search()` 和 search 命令）
- 前置：D11 完成，`rag_chunks` 表里已有 `fixed` 数据

## Why（只读）

embedding 和 pgvector 本身不会回答问题。真正决定 RAG 质量的第一道关口是**检索**：

```
用户问题 → query 向量 → 在 pgvector 找最相近的 k 个 chunk → 交给后面的模型
```

如果正确的原文不在 top-k 里，后面的模型再聪明也没用——它只拿到了错的证据。今天先学会**看检索结果**：分数、页码、原文片段是不是对得上，而不是马上写一个更复杂的 Agent。

## What（只读）

1. **`<=>` 是余弦距离，不是相似度**。`distance = 1 - cosine_similarity`；越小越相似。输出里用 `1 - distance` 显示 similarity，便于阅读。
2. **查询侧用 `query_embed`**，文档侧用 `embed`。FastEmbed 会按模型要求处理查询/文档的 prefix；两侧必须配同一模型。
3. **top_k 是超参数**。k 太小漏证据，k 太大堆噪声、增加 token 成本。本周先用 5，周五的 Recall@5 也固定用 5。
4. **相似度高 ≠ 一定答得对**。对文档里没有答案的问题，向量也可能找出"看起来相近"的内容；所以后面还要有"资料不足就拒答"和评测。
5. **几百个 chunk 不需要向量索引**。精确扫描足够快，也更容易理解；HNSW/IVF 等索引等数据量上来再引入，别在 W2 调这个。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 4 章](https://datawhalechina.github.io/hello-agents/#/chapter4/第四章%20智能体经典范式构建) 的 4.2.1 ReAct 工作流程、4.2.4 特点与局限 | ReAct 和 RAG 分别在哪里使用模型？一个是"调用外部动作"，一个是"补充上下文"，差别是什么？ |
| 下午 | [pgvector README](https://github.com/pgvector/pgvector) 的 Querying / Indexing 概览（先只看概念） | 为什么 `ORDER BY embedding <=> ... LIMIT k` 就是 top-k？索引是在加速什么？ |

## How

### S1（25 分钟）给 `store.py` 加 `search()`

在 `src/rag/store.py` 中：

1. 顶部 import 改成：

```python
from src.rag.embed import embed_documents, embed_query
```

2. 在 `ingest()` 后面加：

```python
def search(query: str, top_k: int = 5, strategy: str = "fixed") -> list[dict]:
    query_vec = Vector(embed_query(query))
    sql = """
        SELECT chunk_id, page_start, page_end, content,
               1 - (embedding <=> %s) AS score
        FROM rag_chunks
        WHERE strategy = %s
        ORDER BY embedding <=> %s
        LIMIT %s
    """
    with connect() as conn:
        rows = conn.execute(sql, (query_vec, strategy, query_vec, top_k)).fetchall()
    return [
        {
            "chunk_id": row[0],
            "page_start": row[1],
            "page_end": row[2],
            "content": row[3],
            "score": float(row[4]),
        }
        for row in rows
    ]
```

注意 SQL 里有两个 `%s` 是同一份 query 向量：一个用于 SELECT 里显示相似度，一个用于 ORDER BY 排序；`strategy` 和 `top_k` 也各占一个 `%s`。

3. 把文件末尾的 `main()` 换成这版（让 `ingest` 和 `search` 都是子命令）：

```python
def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest")
    p_ingest.add_argument("--strategy", default="fixed")

    p_search = sub.add_parser("search")
    p_search.add_argument("query")
    p_search.add_argument("--strategy", default="fixed")
    p_search.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()

    if args.command == "ingest":
        ingest(args.strategy)
    else:
        hits = search(args.query, top_k=args.top_k, strategy=args.strategy)
        for rank, hit in enumerate(hits, start=1):
            snippet = " ".join(hit["content"].split())[:70]
            print(
                f"#{rank} score={hit['score']:.3f} "
                f"p.{hit['page_start']}-{hit['page_end']} | {snippet}"
            )


if __name__ == "__main__":
    main()
```

### S2（30 分钟）跑第一组检索，先看 top-1 是不是证据

选一个你**知道答案在 PDF 里哪儿**的问题，先试：

```bash
cd ~/ai/agent-lab
PYTHONPATH=. uv run python -m src.rag.store search "先用一个你确定文档里有的问题" --top-k 5
```

**预期**：输出 5 行，每行有 `score`、页码、片段。重点不是分数绝对值，而是：**排在前面的块是否确实包含回答该问题的原文**。

如果 top-1 就命中，再试一个"用你自己的话改写、不照抄原文关键词"的问题：

```bash
PYTHONPATH=. uv run python -m src.rag.store search "把上面的问题换一种说法" --top-k 5
```

> 挑选问题时先翻 PDF 目录或原页；不要凭印象认为文档里有。每次结果都记下 rank、页码和片段关键词。

### S3（25 分钟）看三个容易混淆的情况

用同一套 top-k=5 观察：

| 问题类型 | 例子（换成你 PDF 里的内容） | 看什么 |
|---|---|---|
| 原词题 | 问题里用了原文术语 | 通常 score 最高；确认页码对 |
| 改写题 | 同义改写、没有原文关键词 | 是否仍能召回同一页 |
| 文档里没有答案 | 问一个文档不会涉及的具体数字 | 仍会返回 5 条，且分数可能不低——**不要把它当"答对了"** |

把这三类结果各留一行在终端/日志里。**S3 判据**：你能说出至少一次"虽然 top-1 分数高，但它不是这个问题的证据"的情况，或者确认你的查询都有真实证据。

### S4（25 分钟）理解 top_k 和分数，不急着调参

把同一个问题分别用 `--top-k 1`、`3`、`5`、`10` 看一遍，记录：

- 正确答案在哪个 rank 出现；
- 多取一些块会带来哪些重复/无关内容；
- 分数是否集中在很窄的区间（比如 0.5–0.7）= 分数本身不能直接当"置信度"。

**不要现在改 `CHUNK_SIZE` 或换 embedding 模型**。周五会建立可重复的评测集；没有评测集之前，一切"感觉好多了"都不算数。

### S5（15 分钟）提交

```bash
git add -A
git commit -m "D12: add vector top-k retrieval"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.rag.store; print('ok')"
PYTHONPATH=. uv run python -m src.rag.store search "你确定文档里有的问题" --top-k 5
uv run pytest -q
```

## Done

- [ ] `store.py` 有 `search(query, top_k, strategy)`，返回 `chunk_id/page_start/page_end/content/score`
- [ ] `search` 命令连续两次能跑出 top-k
- [ ] 至少试过 1 个原词题 + 1 个改写题 + 1 个文档无答案的问题
- [ ] 能解释 `<=>` 是距离，输出里的 score 是 `1 - distance`
- [ ] 没有改 `CHUNK_SIZE` / 模型，先把基线留到周五
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `vector` 没有注册 / `cannot adapt type 'list'` | 每条连接在查询前 `register_vector(conn)`；查询向量用 `Vector(embed_query(query))` |
| `operator does not exist: vector <=> numeric[]` | 把 list 转成 `Vector(...)`，不要直接把 Python list 传给 SQL |
| `strategy` 参数顺序错 / 查不到行 | 检查 SQL 的四个 `%s` 顺序：query向量、strategy、query向量、top_k；再看 `SELECT strategy,count(*)` 是否有 `fixed` |
| 查询结果全是同一块 | `embed_query` 和 `embed_documents` 必须是同一模型；确认没有被其他版本覆盖，执行 `ingest` 重新写入同一向量空间 |
| 分数都很高，但答案不对 | 分数只表示语义接近，不表示"包含答案"；把 `chunk_id/content/page` 一起看，建立评测集后再判断 |
| 感觉慢 | 100 页左右（约几十到一两百块）不应慢；先确认没有重复摄入、没有对每个查询重新加载 embedding 模型 |
| 想清空重来 | `TRUNCATE rag_chunks;` 后重新 `ingest --strategy fixed`；这是可重复的基线 |
