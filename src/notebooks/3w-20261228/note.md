# D17 笔记：混合检索（BM25 + 向量 + RRF）

## 一、实验设计

W2 只用向量检索：擅长"意思相近"，漏"字面必须精确"的东西（模型名、数字、缩写、专有名词）。BM25 相反——按词频（TF）、稀有度（IDF）、文档长度归一化打分，专抓词面信号。D16 错误分析已定位 q03/q11 是词汇鸿沟，今天用同一套 25 题验证。

```text
                 ┌─ vector top-20 ──┐
question ────────┤                  ├─ RRF 融合 → top-5 → （D18）rerank
                 └─ BM25  top-20 ──┘

只动一个变量：mode ∈ {vector, bm25, hybrid}
冻结项：strategy="semantic"（W2 胜者）、top_k=5、25 题 eval、gold 不改
```

产物：`src/rag/hybrid.py`（BM25 + RRF）、`src/rag/retriever.py`（统一入口）、`eval.py --mode`、`store.search()` 加 `doc_id`。

## 二、实现要点

### BM25（`hybrid.py`）

- `jieba.lcut_for_search` 分词 + `TOKEN_RE` 过滤空格标点（中文没空格，分词器选择是实验变量的一部分，分数不可跨语料比）
- `rank_bm25.BM25Okapi`，几百块的语料每次查询重建 corpus，可接受
- 分数 ≤ 0 的块直接丢弃

### RRF（`rrf_fuse`）

```text
score = Σ 1 / (k + rank)，k = 60，rank 从 1 起
```

- **只看名次不看原始分**——BM25 分数和余弦相似度没有可比性，不硬换算成同一把尺子
- 去重键是 `(doc_id, chunk_id)`：多文档后每个文档的 `chunk_id` 都从 0 开始，只用 `chunk_id` 必冲突（所以 S2 先让 `store.search()` 返回 `doc_id`）

### 宽进严出

- `candidate_k=20`：向量和 BM25 各取 20，融合后只留 top-5
- 今天 hybrid 的 top-5 就是终点；**D18 rerank 在这 40 个候选（去重后）上做"严出"**——接口今天留好

### 统一入口（`retriever.py`）

- `retrieve(query, top_k, strategy, mode)` 按 mode 分发 vector / bm25 / hybrid / rerank
- `eval.py` 只依赖 `retrieve`，加 `--mode` 后三种检索同一把尺子；输出 `eval_{mode}_{strategy}.json`（vector 沿用 `eval_semantic.json`，不覆盖 W2 baseline）

## 三、结果（同 strategy=semantic，k=5，25 题）

| mode | Recall@5 | 命中 | fact | paraphrase | multi_hop | 来源文件 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| vector | 0.800 | 16/20 | 5/7 | 5/7 | 6/6 | `eval_semantic.json`（22:10 重跑确认） |
| bm25 | **0.950** | 19/20 | 6/7 | **7/7** | 6/6 | `eval_bm25_semantic.json` |
| hybrid | **0.950** | 19/20 | 6/7 | **7/7** | 6/6 | `eval_hybrid_semantic.json` |

### 逐题走向（关键）

```text
id     vector   bm25   hybrid
q03    MISS     HIT    HIT      ← BM25 救回（CLIP 4 亿图文对，字面）
q04    MISS     MISS   MISS     ← 三种全灭（KOSMOS-1 参数量）
q10    MISS     HIT    HIT      ← BM25 救回（量化定义，字面）
q11    MISS     HIT    HIT      ← BM25 救回（2022 年底/OpenAI，字面）
其余 16 题                          三种全 HIT
```

- **bm25 没丢 vector 的任何一个 hit**（vector 的 16 个 ⊂ bm25 的 19 个）
- **hybrid 与 bm25 逐题完全一致**（对称差为空）

## 四、关键读数

### 1. BM25 +3 题，验证了 D16 的词汇鸿沟假设

q03/q10/q11 正是 D16 错误分析里归因"改写太远 + 相似主题干扰"的三题：问题用词和原文对不上时向量召回失效，而 "图文对"、"8 位/浮点数"、"2022 年底/操作系统" 这些字面 BM25 一抓一个准。paraphrase 5/7 → 7/7 全靠这个。**错误分析的归因被独立实验验证，这是 W2 → W3 最重要的衔接。**

### 2. hybrid == bm25：混合没加分，但这是本套题的性质，不是混合失效

- D17 文档原话："混合不是'一定更高'的数学定理"。本套题上 BM25 单独就是严格超集，RRF 没有可融合的"分歧"可利用——打平是**结构上的保险**（防 BM25 丢向量的题，本套题没发生），不是收益。
- 对外表述：**"BM25 和 hybrid 都到 0.950；混合的价值是结构兜底，本套题未观察到 1+1>2"**。不许说"混合检索把召回率提升了 15 个点"——那是 BM25 的功劳，且是单次运行、20 条题。

### 3. q04 仍全灭：字面匹配也有极限

bm25 top5 = 55, 54, 7, 47, 70-71，没有答案所在的 37-38。"KOSMOS-1" 在第 4 章模型清单里出现多次（IDF 被摊薄），"参数量" 更是全文高频——BM25 把"提到 KOSMOS-1 的块"都召回了，但分不出"哪块是它的参数定义"。这正是 **D18 rerank 的活**：cross-encoder 看 query-chunk 逐字交互，判断"问的是这个模型的参数量"而不是"这个名字的清单段"。

## 五、纪律

- 只动 `mode` 一个变量；strategy 冻结为 semantic、eval 题/gold 未碰（`git show` 确认只改了 6 个文件，无 eval/rag_eval.jsonl）
- 三个数字各有来源文件，时间戳 12/28 22:10（vector/bm25）、22:19（hybrid）
- 0.950 是 **Recall@5（证据召回率）**，不是回答准确率；q04 的 MISS 要接着做错误分析（D18 输入）

## 六、D17 在全链路的位置

```text
D10 解析 → D11 入库 → D12 检索 → D13 生成引用 → D14 评测 → D15 切分 → D16 收口
                                                                    ↓
        W3：D17 混合检索 ← 今天（0.800 → 0.950，BM25 验证词汇鸿沟）
              D18 rerank ← q04 在这接（字面匹配的极限）
              D19-D23 服务化（Python 检索服务 + Java + 前端）
```

一句话：**BM25 抓字面救回 3 题（0.800 → 0.950），hybrid 与 bm25 打平说明混合是保险不是收益；q04 的"名字密度"问题留给 rerank。**
