# D18 复习：Rerank 与引用评测

## 一、为什么还要 rerank

D17 后 Recall@5 = 0.950，广度有了，但 top-5 里仍可能有"看起来相关、其实答不了这题"的块（q04 的名字清单段）。两层结构：

```text
粗排（快）：向量 + BM25 召回 30 候选（D17 的 hybrid，candidate_k 放大到 30）
    ↓
精排（慢但准）：cross-encoder 逐对读「问题 + 候选块」重新打分
    ↓
top-5 → LLM 生成带 [n] 引用
```

- **bi-encoder**（embedding）：问题和文档各自编码再比向量——快，但彼此没"对话"；
- **cross-encoder**（reranker）：问题和候选拼一起进模型算相关性——N 个候选 N 次推理，贵，所以只对少量候选做；
- 关键限制：**rerank 只能重排池内的块**。文档记录 `candidates=10/20` 时仍 0.950，`30` 才到 1.000——候选池是效果的一部分，不是模型单独决定的。

## 二、实现要点

| 组件 | 位置 | 要点 |
| --- | --- | --- |
| reranker | `rerank.py` | `BAAI/bge-reranker-v2-m3-int8`（约 0.57GB），`lru_cache(maxsize=1)` 单例，避免每题重建 |
| 精排 | `rerank_hits()` | 分数降序取 top_k；**cross-encoder 分数不是概率**，同 query 内只用来排序 |
| 链路 | `rerank_search()` | `hybrid_search(top_k=30, candidate_k=30)` → rerank → top-5 |
| 统一入口 | `retriever.py` | `mode="rerank"` 分支；`answer()` 默认 `mode="rerank"`，CLI/评测/API 同一条路径 |
| 评测 | `eval.py --mode` | 四 mode 同一把尺子，输出 `eval_{mode}_{strategy}.json` |

## 三、结果与三层口径

```text
检索 Recall@5（evidence in top-5）
  vector 0.800 → bm25 0.950 → hybrid 0.950 → rerank 1.000 (20/20)
  rerank 分题型：fact 7/7、paraphrase 7/7、multi_hop 6/6

生成引用（citation_rerank_semantic.json，errors=0）
  with_citation       20/20   ← 格式：有 [n] 且 sources 非空
  cited_gold_hits     19/20   ← 引用页 ∩ gold_pages 非空
  citation_page_hit_rate 0.950
```

**三层口径必须分开（D18 的核心概念）**：

| 层 | 指标 | 测什么 | 测不到什么 |
| --- | --- | --- | --- |
| 检索 | Recall@5 | 正确原文进没进 top-5 | 生成有没有用上 |
| 生成-自动 | citation_page_hit_rate | 引用页落没落到 gold | 结论是否被引用段支持 |
| 生成-人工 | 抽检支持/不支持 | 引用句是否真被原文支持 | 不是统计结果，不能叫"准确率" |

**关键案例 q04**（唯一 citation MISS，也是端到端最深的教训）：检索侧 rerank top-5 **含答案块 p.37-38（第 2 名）**，Recall 判 hit；生成端却回答"没有足够信息"，只引用了 [1] p.54（KOSMOS-2）、[4] p.55——**证据在池子里，模型没用上**（混淆 KOSMOS-1/2 或没注意到）。

→ 所以 1.000（检索）和 0.950（引用页）的差不是矛盾，是**两把尺子**；引用页 0.950 也还不是"回答正确率"。

## 四、引用评测脚本（`eval_citation.py`）的判定链

```text
逐题 await answer(question, mode, strategy)
  ├─ 异常 → errors++，记 error，continue（仍计入分母 n）
  ├─ cited_pages = 被 [n] 引用的 source 的 page_start..page_end 展开
  ├─ citation_present = 文本有 \[\d+\] 且 sources 非空
  └─ hit = cited_pages ∩ gold_pages ≠ ∅
汇总：citation_page_hit_rate = hits / n（n 含 error 题，保守值）
```

- 与 `eval.py` 的区别：检索侧只看 `retrieve()` 的 top-k；本脚本走完整链路（检索 + rerank + LLM 生成），多出 `with_citation`、`errors`；
- `answer().sources` 已按 `[n]` 过滤（`cited_sources()` 解析文本编号）——残留局限是**块级范围展开**（引用 p.30-31 的块时两页都算）和"`[n]` 存在 ≠ 结论被支持"。

## 五、纪律

- **记录配置**：`bge-reranker-v2-m3-int8`、`candidates=30`、`top_k=5`、`strategy=semantic`——换模型/参数后要重测，1.000 不是永久结论；
- **20 题小样本**：1.000 (20/20) 与 0.950 只差 2 题的量级波动空间，不宣称"全面超越"；
- **引用页命中率不冒充回答准确率**，人工抽检结果不写成自动指标；
- 本轮动了 `answer.py` 默认 mode（vector→rerank），W2 的 eval 题/gold 仍未碰。

## 六、位置与接口

```text
D16 归因（词汇鸿沟）→ D17 混合检索（0.950）→ D18 rerank + 引用评测（1.000 / 0.950）← 今天
                                                                    ↓
                                        D19 起：检索服务化（Python API + Java + 前端）
                                        引用抽检的"支持/不支持"口径继续用于 W3 演示
```

一句话：**rerank 用 cross-encoder 把候选池排序做到 1.000（候选 30 是前提），引用评测把口径拆成"检索召回 / 引用页命中 / 人工支持"三层——q04 证明证据在池里 ≠ 模型用上，端到端每一层都要单独量。**
