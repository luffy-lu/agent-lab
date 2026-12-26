```
rag_eval.jsonl          ← 人工标注的题 + 标准答案页码
    │
    ▼ load_eval
answerable 的题目
    │
    ▼ 对每道题：
    │   search(question, top_k=k, strategy=...)   ← 去 pgvector 检索
    │   hit_at_k(hits, gold_pages)                ← 命中了没
    │
    ▼ 汇总
按 type 分桶 + 总算 Recall@k
    │
    ▼
eval_<strategy>.json + 终端打印
```