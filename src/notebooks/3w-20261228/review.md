# D17 复习：混合检索（BM25 + 向量 + RRF）

## 一、为什么是混合检索（不是再加一个模型）

W2 的错误分析（D16）定位了根因：**向量检索的词汇鸿沟**——问题用词和原文对不上时（改写太远、描述性指代），embedding 召回区分度不足；而模型名/数字/缩写这类**字面必须精确**的信号，BM25 按 TF-IDF 正好专抓。

所以 W3 第一件事是结构改造：两个召回器各取 top-20，RRF 融合出 top-5。**用同一套 25 题验证归因**——错误分析的假设必须能被独立实验支持，否则只是故事。

## 二、结果（strategy=semantic 冻结，k=5）

```text
mode     Recall@5     fact    paraphrase   multi_hop   来源
vector   0.800 (16)   5/7     5/7          6/6         eval_semantic.json
bm25     0.950 (19)   6/7     7/7          6/6         eval_bm25_semantic.json
hybrid   0.950 (19)   6/7     7/7          6/6         eval_hybrid_semantic.json
```

逐题走向（只有 4 题动过）：

| id | vector | bm25 | hybrid | 说明 |
| --- | --- | --- | --- | --- |
| q03 CLIP 图文对 | MISS | HIT | HIT | BM25 救回（"图文对"字面） |
| q10 量化定义 | MISS | HIT | HIT | BM25 救回（"8 位/浮点数"字面） |
| q11 ChatGPT 出品方 | MISS | HIT | HIT | BM25 救回（"2022 年底/操作系统"字面） |
| q04 KOSMOS-1 参数 | MISS | MISS | MISS | 三种全灭，D18 接 |

- bm25 ⊇ vector（没丢向量的 16 个 hit）；hybrid 与 bm25 **逐题完全一致**。

## 三、实现四件套（能指出代码在哪）

| 组件 | 文件 | 要点 |
| --- | --- | --- |
| BM25 | `hybrid.py` | `jieba.lcut_for_search` 分词 + `TOKEN_RE` 过滤；`BM25Okapi`；score ≤ 0 丢弃 |
| RRF | `hybrid.py::rrf_fuse` | `score = Σ 1/(k+rank)`，k=60；**只看名次不看原始分**（两种分数不可比） |
| 去重键 | `rrf_fuse` | `(doc_id, chunk_id)`——多文档后 `chunk_id` 各自从 0 开始，单用必冲突；所以 `store.search()` 先加 `doc_id` |
| 统一入口 | `retriever.py` | `retrieve(mode)` 分发 vector/bm25/hybrid/rerank；`eval.py --mode` 同一把尺子 |

宽进严出：`candidate_k=20` × 2 路 → RRF → top-5；**D18 rerank 在这 40 个候选上做严出**，接口今天已留。

## 四、三个关键读数

### 1. BM25 +3 题 = 错误分析归因被验证

救回的 q03/q10/q11 正是 D16 归因"改写太远 + 相似主题干扰"的三题；paraphrase 5/7 → 7/7。**归因（D16）→ 干预（D17）→ 同一把尺子验证**，这条链是实验方法的完整闭环。

### 2. hybrid == bm25：打平不是混合失效，是本套题的性质

- 混合不是"一定更高"的数学定理；本套题 BM25 单独就是严格超集，RRF 没有"分歧"可融合，打平是**结构保险**（防 BM25 丢向量题——本套题没发生）。
- 对外只能说："BM25 和 hybrid 都 0.950，混合价值是兜底，本套题未观察到 1+1>2"。
- **越界表述**："混合把召回提升了 15 个点"——那是 BM25 的功劳，且是单次运行、20 条题、0.05/题的样本。

### 3. q04 全灭 = 字面匹配的极限，D18 的入口

"KOSMOS-1" 在第 4 章清单里多次出现（IDF 摊薄），"参数量"全文高频——BM25 召回了"提到它的块"，分不出"它的参数定义段"（答案在 p.37-38，bm25 top5 全没沾）。名字密度问题要靠 **rerank**：cross-encoder 看 query-chunk 逐字交互。**D18 的第一件事就是拿 q04 当验收集。**

## 五、纪律

- 只动 `mode`：strategy 冻结 semantic、top_k=5、eval 题/gold 未碰（commit 只含 6 个代码文件）
- 数字各有来源文件与时间戳（22:10 / 22:19），vector 沿用 `eval_semantic.json` 不覆盖 W2 baseline
- 0.950 是 Recall@5 不是回答准确率；q04 的 MISS 分析是 D18 的输入

## 六、位置与接口

```text
D16 收口（词汇鸿沟归因）→ D17 混合检索（0.800→0.950 验证）→ D18 rerank（q04 在这接）
                                                    ↓
                                    D19-D23：Python 检索服务 + Java + 前端
```

一句话：**BM25 抓字面救回 3 题验证了 D16 的归因；hybrid 与 bm25 打平说明混合是保险不是收益；q04 的名字密度问题留给 rerank——每一步都有上一步的证据作输入。**
