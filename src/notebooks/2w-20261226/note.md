# D15 笔记：切分策略对比实验（fixed / heading / semantic）

## 一、实验设计

```text
pages.jsonl（121 页）
  │
  ├── fixed_chunks()      固定 400/80 窗口，可跨页        → chunks_fixed.jsonl（326 块）
  ├── heading_chunks()    遇标题切，标题跟随正文            → chunks_heading.jsonl（386 块）
  └── semantic_chunks()   相邻句相似度 < 0.55 或超 400 字切 → chunks_semantic.jsonl（444 块）
  │
  ▼ 同一把尺子（不改题、不改 gold、不改 top_k=5、同一 embedding）
eval/rag_eval.jsonl（25 题冻结版）
  │
  ▼ eval.py --strategy <name> --k 5
data/rag/eval_<strategy>.json
```

公平比较三原则：**同一 embedding 模型、同一 top_k、同一 eval 集**；一次只动一个变量。

## 二、三策略实现要点

### heading

- `HEADING_RE` 识别页内标题行：`第X章/节`、`一、`、`（一）`、`1.1` 之类
- 标题识别双保险：正则命中 + 行长 ≤ 50 + 不以句读结尾（防止正文误判）
- 标题**跟随正文**拼进 content（检索命中时带上标题语义）；超长小节内再按 400/80 窗口切
- 无标题页退回固定窗口切

### semantic

- 先按 `SENTENCE_RE` 拆句 → **同一 BGE 模型编码每句话**（额外成本在这里）
- 相邻句余弦相似度 `< 0.55` 或累计超 400 字 → 开新块；`SEMANTIC_THRESHOLD=0.55` 是超参数不是真理
- 自己实现 `cosine()`（numpy → 手写点积/模长）；跨页句子合并时 `page_start/page_end` 取首尾句所在页

### 共同约束

- `CHUNK_SIZE=400 / CHUNK_OVERLAP=80`（semantic 的上限也是 400）
- 每块都带 `doc_id / strategy / chunk_id / page_start / page_end`，入库走同一 `store.ingest`

## 三、实验结果

| 策略 | chunk 数 | 平均块长 | Recall@5 | fact | paraphrase | multi_hop |
| --- | --- | --- | --- | --- | --- | --- |
| fixed | 326 | 399.6 | 0.750 (15/20) | 4/7 | 5/7 | 6/6 |
| heading | 386 | 311.0 | 0.750 (15/20) | 4/7 | 5/7 | 6/6 |
| **semantic** | **444** | **235.4** | **0.800 (16/20)** | **5/7** | **5/7** | **6/6** |

### MISS 对照（逐题）

| id | gold | fixed | heading | semantic | 走向 |
| --- | --- | --- | --- | --- | --- |
| q01 GPT-3 参数量 | [7] | MISS | MISS | **hit** | semantic 救回 |
| q03 CLIP 图文对 | [30] | MISS | MISS | MISS | 三种都没救 |
| q04 KOSMOS-1 参数量 | [38] | MISS | MISS | MISS | 三种都没救 |
| q10 量化定义 | [71] | MISS(69-70 差 1 页) | **hit** | MISS | heading 按节聚拢救回 |
| q11 ChatGPT 出品方 | [6] | MISS | MISS | MISS | 三种都没救 |
| q12 RLHF 缩写 | [89] | **hit** | MISS(只回 91) | **hit** | heading 反而拆丢了 |

## 四、读数结论

1. **semantic 整体最好**（0.800，fact 0.571→0.714）：定义性内容边界和句子边界对齐，"量化定义"这类被窗切腰斩的场景受益；q01 的定义段落也因句子级聚拢进了 top-5
2. **heading 总分持平但换了一批错**：q10 按节聚拢救回（定义和列表同节），但 q12 拆丢——同一节"三阶段/RLHF"的定义与后续内容被分到不同块，检索只回了 p91 的奖励模型块。**总分相同 ≠ 能力相同**
3. **模型名题（q03/q04/q11）三种切法全部失败**：根因不在切分——第 4 章模型名密度太高，词面重叠永远压过定义页。这留给 rerank/查询改写（W3），不是切分能解的
4. **成本递增**：326 → 386 → 444 块，平均块长 400 → 311 → 235。semantic 多了句子编码的开销；块越小信息越碎，拼 prompt 的条数也变多
5. **多跳 6/6 三种全满分**——指标宽松（沾一页即命中）导致区分度为零，别拿它说事

## 五、纪律回顾

- gold 冻结：q10 差 1 页的 near-miss **不改 gold**，记为分析线索
- 阈值不反复调：0.55 跑一次定论，不为 25 道题过拟合
- 三个 `eval_*.json` 都留档，报告草表抄进 `docs/rag-report.md`
