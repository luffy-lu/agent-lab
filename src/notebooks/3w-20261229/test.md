# D18 检测题（Rerank 与引用评测）

建议先合上笔记作答，再对照答案。

## 1. 四种 mode 的 Recall@5 各是多少？rerank 比 hybrid 多的 1 题靠什么拿到？

**vector 0.800（16/20）、bm25 0.950（19/20）、hybrid 0.950（19/20）、rerank 1.000（20/20）**，同 strategy=semantic、k=5、20 条可回答题。

rerank 的链路：`hybrid_search(top_k=30, candidate_k=30)` 召回 → cross-encoder（`bge-reranker-v2-m3-int8`）逐对读「问题 + 候选块」重打分 → top-5。

多出的 q04（KOSMOS-1 参数量）：hybrid 下答案块没进 top-5；rerank 把候选池放大到 30 后**答案块 p.37-38 进了池**，cross-encoder 识别出"这是参数定义段"而非"名字清单段"，排进 top-5。

**注意**：`candidates=10/20` 时文档记录仍是 0.950，30 才到 1.000——**候选池是效果的一部分**，rerank 只能重排池内的块，正确块不在池里它也无能为力。

一句话：**1.000 = 池子够深（30）× 精排够准（cross-encoder）；换候选数或模型都要重测。**

## 2. bi-encoder 和 cross-encoder 差在哪？为什么 rerank 只对 30 个候选做？

| | bi-encoder（embedding 检索） | cross-encoder（rerank） |
| --- | --- | --- |
| 编码方式 | 问题、文档**各自**编码成向量，最后算相似度 | 问题和候选**拼在一起**进模型，逐对算相关性 |
| 对话感 | 快，但彼此没"对话"，"意思相近"就召回 | 看得到逐字交互，能分辨"提到名字"和"回答问题" |
| 成本 | 一次编码，向量库可复用 | N 个候选 = N 次前向推理，慢 |

所以架构是**粗排广、精排窄**：向量+BM25 召回便宜，可以给 30；cross-encoder 贵，只对这 30 个打分，取 top-5。对全库做 rerank 是 O(库大小) 次推理，工程上不可行。

一句话：**bi-encoder 快而粗做召回，cross-encoder 准而贵做精排；成本结构决定"宽进严出"。**

## 3. 引用评测的三层口径分别是什么？各自的分母和局限？

| 层 | 指标 | 判定 | 局限 |
| --- | --- | --- | --- |
| 检索 | Recall@5 | top-5 任一 chunk 与 gold_pages 有交集 | 证据进池 ≠ 生成用上（q04） |
| 生成-自动 | citation_page_hit_rate = 19/20 | 被 `[n]` 引用的 source 页码范围 ∩ gold 非空 | 块范围展开可能高估；`[n]` 存在 ≠ 结论被支持 |
| 生成-人工 | 抽检"支持/不支持" | 引用段落是否真支持那句结论 | 小样本人工口径，**不能写成自动指标/准确率** |

评测脚本的细节：

- `citation_present = 文本有 \[\d+\] 且 sources 非空`——本轮 20/20，**只是格式合格**；
- `hit` 用**宽松 any**：多跳题只命中一页也算；
- 分母 `n=20` **含 errors 题**（异常题 continue 但仍计入），rate 是保守值——本轮 errors=0。

一句话：**三层分母不同、测的东西不同；1.000（检索）> 0.950（引用页）不是矛盾，是两把尺子，引用页命中还 ≠ 回答正确。**

## 4. q04 的端到端故事是什么？它一层层暴露了什么？

q04 = "KOSMOS-1 模型的参数量是多少"，gold=[38]（答案块 p.37-38，"16 亿参数量"）：

```text
D15 切分：  fixed/heading/semantic 全灭        ← 切分救不了（名字密度）
D17 混合：  bm25/hybrid 仍 MISS                ← 字面匹配也救不了（IDF 被摊薄）
D18 检索：  rerank top-5 含 p.37-38（第 2 名）  ← 池子够深 + 精排后 Recall hit
D18 生成：  回答"没有足够信息"，只引 p.54/55    ← 证据在池里，模型没用上
           （把 KOSMOS-2 的 1.6B 当成了参照，没注意 KOSMOS-1 的定义块）
```

四层各暴露一层问题：**切分→字面→排序→生成注意力**，前三层被 D15/D17/D18 逐步解决，最后一层是生成端行为——检索 hit 也拦不住它拒答。

这也解释了数字：Recall@5=1.000 但 citation_page_hit_rate=0.950，差的那 1 题就是 q04 的生成端。

一句话：**q04 是贯穿 W2-W3 的探针题：切分、字面、排序都试过，最后卡在生成端没用证据——端到端每层都要单独量。**

## 5. `eval_citation.py` 的判定链怎么走？为什么说 rate=0.950 是保守值？

```text
逐题 await answer(question, top_k, mode, strategy)   # 完整链路：检索+rerank+生成
  ├─ 抛异常 → errors++，detail 记 error，continue    # 不中断整体
  ├─ cited_pages = 被 [n] 引用 source 的 page_start..page_end 展开
  ├─ citation_present = r"\[\d+\]" 命中且 sources 非空
  └─ hit = set(cited_pages) ∩ set(gold_pages) ≠ ∅
汇总：with_citation、cited_gold_hits、
     citation_page_hit_rate = hits / n   # n = 全部可回答题，含 errors
落盘：citation_<mode>_<strategy>.json
```

**保守在两处**：

1. **分母含 errors**：跑挂的题计入 n、不计入 hits，拉低 rate——比"只算成功题"更严，看指标必须结合 errors（本轮 0）；
2. **cited_pages 是块范围展开**：`answer().sources` 已按 `[n]` 过滤（`cited_sources()` 做的），但一个 p.30-31 的被引 source 会把 30、31 两页都算进 cited——这一项反而**可能高估**。所以 0.950 同时受"保守分母"和"宽松页码"两个方向拉扯，**它是口径产物，不是精确概率**。

对比 `eval.py`：检索侧只调 `retrieve()`，不生成、不算引用；本脚本走 `answer()` 全链路，多出 `with_citation` 和 `errors`。

一句话：**rate = hits/含 error 分母 + 块级页码展开——先看 errors、再看 rate，它和 Recall@5、人工抽检是三个独立口径。**
