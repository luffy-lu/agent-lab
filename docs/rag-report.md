# RAG 切分策略实验报告

## 实验配置

- PDF：source.pdf，121 页
- embedding：BAAI/bge-small-zh-v1.5，512 维
- fixed：CHUNK_SIZE=400，CHUNK_OVERLAP=80，top_k=5
- eval：25 题（20 可回答 + 5 无答案），gold page = PDF 物理页（已冻结，不改题不改 gold）
- 指标：题目级 Recall@5（top-5 命中任一 gold page）的题数 / 20

## 当前基线（fixed，D14 同一数字）

- Recall@5 = **0.750（15/20）**
- chunk 数 = **326**，平均块长 = **399.6 字**
- by_type：fact 4/7（0.571）｜ paraphrase 5/7（0.714）｜ multi_hop 6/6（1.000，沾一页即命中，有水分）
- 5 个 MISS：q01 / q03 / q04 / q11（模型名被第 4 章截胡）、q10（gold=[71]，top5 含 69-70，差 1 页 near-miss）
