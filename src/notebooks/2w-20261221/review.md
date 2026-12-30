# D10 复习：PDF 解析与固定切片

## 一、今天解决什么问题

RAG 的第一段是离线摄入：`source.pdf → pages.jsonl → chunks_*.jsonl`。今天只做前两步——把 PDF 变成逐页文本，再切成带页码的固定长度块，**先把基线跑通，不急着比较哪种切法最好**。

```text
离线：source.pdf --load.py--> pages.jsonl --chunk.py--> chunks_<strategy>.jsonl
在线：（D11 起）chunks → embedding → pgvector → top-k 检索
```

三个判断：

1. **离线摄入和在线查询是两套时间预算**：摄入可以慢、可以重跑，所以解析/切片写成可重复执行的命令，不在每次提问时重做；
2. **切块是检索的最小单位**：太大检索不准、上下文浪费，太小缺上下文答不全；
3. **元数据比文本更重要**：每块必须带 `page_start`/`page_end`，最后引用才能回到原文——没有页码，检索结果就是"无源之水"。

## 二、`pages.jsonl` 与 `chunks_<strategy>.jsonl` 约定

| 文件 | 粒度 | 每行一个 JSON | 关键字段 |
| --- | --- | --- | --- |
| `pages.jsonl` | 一页一行 | `{"page": 3, "text": "..."}` | `page` 是 **PDF 物理页序号**（PdfReader 的第 1、2、3… 页），不一定等于页面底部印刷的页码 |
| `chunks_<strategy>.jsonl` | 一个 chunk 一行 | `{"doc_id", "strategy", "chunk_id", "page_start", "page_end", "content"}` | `strategy` 进文件名，多套切分结果并存可 A/B |

`load.py` 的两条纪律：

```python
# 1. 空页（扫描页/图片页）直接跳过——page 可能不连续，这是正常的
text = clean_text(page.extract_text() or "")
if text:
    pages.append({"page": page_no, "text": text})

# 2. clean_text 逐行 strip + 去空行，防抽取文本里的散乱空白
```

JSONL 的好处：逐行读写可流式（边切边写、边读边 embed，不用整文件进内存）；出错定位到具体行；`<strategy>` 入文件名让 `chunks_fixed` / `chunks_heading` / `chunks_semantic` 共存，评估召回、调试 bad case 不用反复重切。切分产物还是**解耦的中间文件**——embedding 挂了、换模型、换向量库，都可以从 `chunks_*.jsonl` 重跑，不用重新解析 PDF。

## 三、页码元数据与 citation

`chunk.py` 里 fixed 窗口**可以跨页**，页码是这样算出来的：

```python
# 1. 先把所有页拼成一个长文本，同时记录每页在长文本里的字符区间
text = "\n\n".join(p["text"].strip() for p in pages)
offsets = [(cursor, cursor + len(block), page["page"]), ...]

# 2. 每切出一个窗口 [start, end)，找所有与它相交的页
hit_pages = [p for a, b, p in offsets if a < end and b > start]
Chunk(..., page_start=min(hit_pages), page_end=max(hit_pages), ...)
```

于是页码有两种形态，对应两种溯源约定：

| 约定 | 字段 | 适用 |
| --- | --- | --- |
| 跨页窗口 | `page_start` / `page_end`（如 p.3-4） | fixed 策略（本实现），引用时说明"跨 3–4 页" |
| 单页块 | 每 chunk 只属于一页 | heading/semantic 策略：先按页切、页内再切，chunk 继承该行的 `page` |

**S4 抽查不可省**：乱抽 3 块对照 PDF 原页——前 100 字是否可读、`page_start` 指向的物理页是否真包含这块开头、有没有整页没进 `pages.jsonl`。页码是物理页不是印刷页，记下这个区别，D13 的 `[n]` 引用会一直用它。

## 四、`CHUNK_SIZE` 与 `CHUNK_OVERLAP`（基线 400 / 80）

| 参数 | 含义 | 本仓库取值 |
| --- | --- | --- |
| `CHUNK_SIZE` | 每个 chunk 的目标最大长度（字符），超过就切 | `400` |
| `CHUNK_OVERLAP` | 相邻 chunk 重叠的长度，下一个 chunk 往回多取多少 | `80`（约 20%） |

权衡：

- **SIZE 太大**：一个向量混多个主题，检索被稀释，塞 prompt 贵还易超上下文；**太小**：语义切碎，召回碎片化。典型几百字符/token。
- **OVERLAP 太小或 0**：切点落在句子中间，跨边界的那句话两个 chunk 各持一半，单独看都不完整；**太大**：chunk 间大量重复，存储和 embedding 成本上升、检索结果去重麻烦。
- **步长 = SIZE - OVERLAP**，必须 `0 <= overlap < size`——`_slice_text` 开头就校验，不满足抛 `ValueError`（overlap = size 会死循环或产出海量重复块）。

滑动窗口（SIZE=400, OVERLAP=80）：chunk1 `[0,400)` → chunk2 `[320,720)` → chunk3 `[640,1040)`，相邻共享 80 字符，边界不"裸切"。

**纪律：今天记下基线 400/80，不要边做边调参**——D14 建评测集之前，一切"感觉好多了"都不算数；D15 才统一对比切分策略。

## 五、fixed 切片的实现要点与故意保留的缺陷

```python
# chunk.py 主循环（strategy=fixed）
while start < len(text):
    end = min(start + size, len(text))
    content = text[start:end].strip()
    if content:
        hit_pages = [...]  # 见第三节
        chunks.append(Chunk(doc_id, "fixed", len(chunks), page_start, page_end, content))
    if end == len(text):
        break
    start = end - overlap      # 每步前进 size - overlap
```

- `Chunk` 是 dataclass，六个字段：`doc_id / strategy / chunk_id / page_start / page_end / content`；`chunk_id` 从 0 递增；
- 输出路径 `data/rag/chunks_<strategy>.jsonl`，`main()` 用 `argparse` 收 strategy（当天只有 `fixed`，后来扩到 `heading`/`semantic` 走 `build_chunks()` 分发）；
- **fixed 的两个故意缺陷**：窗口会跨页、会在句子中间切断——这是基线，D15 拿它和按标题、语义切分用同一套评测集比较；
- 扫描版 PDF 没有文字层，`extract_text()` 返回空，本周不做 OCR，直接换一份文字可选中的 PDF；
- 生成物（`source.pdf`、`pages.jsonl`、`chunks_*.jsonl`）进 `.gitignore`——可重建、体积大；但 `eval/rag_eval.jsonl` 评测集必须进 Git，它是资产。

## 六、验证路径与边界

```text
S2 判据：pages.jsonl 每行有 page + text，page 从 1 起（空页跳过可不连续）
S3 判据：每块六字段齐全、chunk_id 递增、相邻块约 80 字重叠、跨页块页码范围正确
抽查：  3 块对照 PDF 原页；gitignore 覆盖生成物；commit "D10: parse PDF and build fixed chunks"
```

- **今天不碰 embedding、不碰数据库**：切分产物是纯文本中间件，D11 才入库；
- **不调参、不比策略**：基线的意义是"可对照"，评测集（D14）建立前不改 `CHUNK_SIZE`；
- 页数 ≠ PDF 总页数是正常的（空页被跳过），引用永远用 chunk 自己的 `page_start`/`page_end`。

一句话：**`load.py` 把 PDF 变成带物理页码的 `pages.jsonl`，`chunk.py` 用 400/80 滑窗切成带 `page_start/page_end` 的 `chunks_<strategy>.jsonl`——页码元数据是 D13 引用的源头，固定窗口的跨页与碎句是留给 D15 对照的故意基线。**
