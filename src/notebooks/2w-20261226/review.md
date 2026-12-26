# D15 复习：切分策略对比实验（fixed / heading / semantic）

## 一、实验纪律（做对比前先记住）

- **公平比较**：同一 embedding（BGE-small-zh 512 维）、同一 top_k=5、同一 25 题冻结评测集
- **一次只动一个变量**：chunk size、embedding 模型、top_k 全部不动，只换切分策略
- **只有 fixed 是基线**（0.750，D14 测得）；不反复调阈值直到分数最高——那是对 25 道题过拟合，且说不清原因
- **成本也要记**：ingest 时间、chunk 数、平均块长，不能只看分数

## 二、三种切法在切什么

| 策略 | 切分依据 | 产物规模 | 关键实现 |
| --- | --- | ---: | --- |
| fixed | 固定 400 字符窗口，overlap 80 | 326 块 / 399.6 字 | 跨页用 offsets 区间算 `page_start/end` |
| heading | 页内标题行（`第X章`、`一、`、`（一）`、`1.1`） | 386 块 / 311 字 | 标题跟随正文；超长小节内再 400/80 窗切；无标题页退回窗切 |
| semantic | 相邻句余弦相似度 `< 0.55` 或超 400 字 | 444 块 / 235.4 字 | 拆句 → 同模型编码 → 手写 `cosine` 判边界 |

三个共性：都带完整 metadata（`doc_id/strategy/chunk_id/page_start/page_end`），入库走同一 `store.ingest`，按 `strategy` 隔离可 A/B。

heading 的标题识别是双保险：正则命中 **且** 行长 ≤ 50 **且** 不以句读结尾——防止正文里像标题的短行误切。semantic 的 `0.55` 是超参数不是真理，跑一次定论。

## 三、结果与逐题归因

```text
策略        chunk 数  平均块长  Recall@5         fact    para    multi
fixed       326      399.6    0.750 (15/20)    4/7     5/7     6/6
heading     386      311.0    0.750 (15/20)    4/7     5/7     6/6
semantic    444      235.4    0.800 (16/20)    5/7     5/7     6/6
```

| id | gold | fixed | heading | semantic | 走向 |
| --- | --- | --- | --- | --- | --- |
| q01 GPT-3 参数量 | [7] | MISS | MISS | hit | semantic 救回 |
| q03 CLIP 图文对 | [30] | MISS | MISS | MISS | 全灭 |
| q04 KOSMOS-1 参数量 | [38] | MISS | MISS | MISS | 全灭 |
| q10 量化定义 | [71] | MISS（差 1 页） | hit | MISS | heading 按节救回 |
| q11 ChatGPT 出品方 | [6] | MISS | MISS | MISS | 全灭 |
| q12 RLHF 缩写 | [89] | hit | MISS（只回 p91） | hit | heading 反而拆丢 |

## 四、四个关键读数

### 1. semantic 最好，且好在对的地方

0.800 全靠 fact 提升（0.571 → 0.714）。定义性内容（q01 GPT-3 参数、q10 量化）正是被 fixed 窗切腰斩的场景——句子级边界让"定义段"完整进一块，向量不再被稀释。paraphrase/multi_hop 不变，说明它解决的是**块完整性**，不是语义改写能力。

### 2. heading 总分持平但换了一批错——总分相同 ≠ 能力相同

- 救回 q10：按节聚拢后"量化"的定义和列表在同块里，页码覆盖 gold
- 拆丢 q12：同一节"三阶段/RLHF"被标题边界切成两段，检索只回了 p91 的奖励模型块，定义所在的 p89 掉出 top-5（fixed 时 p89 在 top-5 里）

**结论**：比策略不能只对总分，要对逐题走向。heading 和 fixed 的 0.750 背后是两套不同的错误集合。

### 3. 模型名题（q03/q04/q11）三种全灭——根因不在切分

q11 的 gold 是 p6（ChatGPT 首次出现处），但第 4 章 p43–45"典型大模型平台"名字密度极高，三种切法都把 top-5 喂给了第 4 章。q03/q04 同理（第 4 章开源模型清单）。**词面重叠的分布问题，不是块边界问题**——切分怎么调都救不了，出路在 rerank（cross-encoder 看 query-chunk 交互）或查询改写（W3）。

### 4. 成本递增 + 多跳指标失效

326 → 386 → 444 块：嵌入/存储/拼 prompt 的条数都在涨，semantic 还多付句子编码的计算。而 multi_hop 三种全 6/6——指标"沾一页即命中"对多跳毫无区分度，`by_type` 只能当线索。

## 五、纪律细节（评测集的正确用法）

- **gold 冻结**：q10 的 near-miss（top5 含 69-70，gold=71）不改 gold，记为分析线索——测完改标注等于改答案
- 三个 `eval_*.json` 都留档（进 `.gitignore`，可重建）；对照表草稿抄进 `docs/rag-report.md`
- MISS 二分法：先核对 gold 写错没有，再看 retrieved 分布判断"真漏"——本次 6 个 MISS 全部人工核对过 gold 无误

## 六、D15 在全链路的位置

```text
D10 解析 → D11 入库 → D12 检索 → D13 生成引用 → D14 评测尺子 → D15 切分实验 ← 今天
                                                              D16 收尾（报告+演示）
W3：rerank / 混合检索 / 接项目 ← 模型名题的出路在这里
```

一句话：**semantic 以 +1 题胜出（fact +1）但成本最高；heading 持平换错说明总分不可比单一维度；模型名截胡是检索分布问题，切分无解，留给 rerank。**
