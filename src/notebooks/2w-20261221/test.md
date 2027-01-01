# D10 检测题（PDF 解析与固定切片）

建议先合上笔记作答，再对照答案。

## 1. `pages.jsonl` 和 `chunks_<strategy>.jsonl` 各是什么粒度？关键字段有哪些？

```text
pages.jsonl                 chunks_<strategy>.jsonl
一页一行                     一个 chunk 一行
{"page": 3, "text": "..."}   {"doc_id", "strategy", "chunk_id",
                              "page_start", "page_end", "content"}
```

- **`pages.jsonl`**：`load.py` 用 pypdf 逐页 `extract_text()`，`clean_text()` 逐行去空白，**空页直接跳过**——所以 `page` 从 1 起但可能不连续，这是正常的；
- **`chunks_<strategy>.jsonl`**：一行一个 chunk、字段全、`chunk_id` 从 0 递增；`strategy` 写进文件名（`chunks_fixed.jsonl` / `chunks_heading.jsonl` / `chunks_semantic.jsonl`），同一份 pages 可产多套切分结果并存，评估和调 bad case 不用反复重切。

JSONL 一行一个 JSON 的工程价值：逐行流式读写（边切边写、边读边 embed，不整文件进内存）、出错能定位到具体行、切分产物是解耦中间件——换 embedding 模型或向量库都从它重跑，不用重新解析 PDF。

一句话：**pages 是"一页一行"的原始文本，chunks 是"一块一行、带页码元数据"的检索最小单位，strategy 入文件名是为了多方案可对比。**

## 2. 页码元数据怎么算出来的？它和 citation 是什么关系？

fixed 窗口允许跨页，页码靠**字符区间相交**算出：

```python
# 1. 拼接所有页为长文本，记录每页的字符区间 offsets = [(a, b, page), ...]
# 2. 窗口 [start, end) 与哪些页相交：
hit_pages = [p for a, b, p in offsets if a < end and b > start]
page_start, page_end = min(hit_pages), max(hit_pages)
```

两种溯源约定：

| 约定 | 字段 | 策略 |
| --- | --- | --- |
| 跨页块 | `page_start`/`page_end`（如 p.3-4），引用时说明"跨 3–4 页" | fixed（本实现） |
| 单页块 | 每块只属一页，继承所在行的 `page` | heading/semantic（先按页切、页内再切） |

与 citation 的关系：**检索命中后告诉用户"这句话出自第几页"、点回原文，是 RAG 可信度的关键**。所以 S4 必须抽查：`page_start` 指向的 PDF 物理页确实包含这块开头。注意页码是 **PdfReader 的物理页序号**，不是页面底部印刷的页码——D13 的 `[n]` 引用、D14 评测都以它为准。

一句话：**页码从字符区间相交推出，page_start/page_end 让每条检索结果都能回到原文——物理页序号是全链路引用的唯一口径。**

## 3. `CHUNK_SIZE` 和 `CHUNK_OVERLAP` 各控制什么？基线为什么取 400 / 80？

| 参数 | 含义 | 本仓库基线 |
| --- | --- | --- |
| `CHUNK_SIZE` | 每块目标最大长度（字符），超过就切 | `400` |
| `CHUNK_OVERLAP` | 相邻块重叠，下一块往回多取多少 | `80`（约 20%） |

- **SIZE 太大**：一个向量混多主题、检索稀释、prompt 贵；**太小**：语义切碎、召回碎片化；
- **OVERLAP=0**：切点落句子中间，跨边界的那句话两块各持一半，单独看都不完整；**OVERLAP=SIZE**：步长 `SIZE-OVERLAP=0`，死循环或产出海量重复块——所以 `_slice_text` 开头校验 `size > overlap`，合法区间 `0 <= overlap < size`，通常取 SIZE 的 10%–20%。

滑窗示例（400/80）：chunk1 `[0,400)` → chunk2 `[320,720)` → chunk3 `[640,1040)`，相邻共享 80 字。

**纪律**：400/80 是今天故意定死的基线——没有评测集（D14）之前不调参，D15 才拿同一套评测统一对比切分策略。

一句话：**SIZE 控检索粒度、OVERLAP 保边界语义，400/80 是可对照的基线，调参要等评测集，不许边做边调。**

## 4. PDF 解析会踩哪些坑？扫描件怎么处理？

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `extract_text()` 返回空 | 扫描件/图片 PDF 没有文字层 | 本周不做 OCR，换一份文字可选中的 PDF |
| 提示 `cryptography>=3.1 is required` | 空密码 AES 加密的 PDF | `uv add cryptography` 后重试 |
| 页数 ≠ PDF 总页数 | `load_pages()` 跳过无文字页 | 正常；引用用 chunk 自带的 `page_start/page_end` |
| 抽取文本带散乱空白 | PDF 排版还原的伪影 | `clean_text()` 逐行 strip、去空行 |

流程纪律：S1 先抽两页看 200 字确认有可读中文，**能跑 ≠ 抽对**——S4 还要乱抽 3 块对照原页。解析质量决定上限：今天喂进去的是乱码，后面 embedding、检索、生成全部白做。

一句话：**先验证文字层可抽取、再抽查页码对得上；扫描件不 OCR 直接换文档，解析质量是整条 RAG 链路的上限。**

## 5. fixed 切片的主循环怎么走？它故意保留了什么缺陷？

```python
while start < len(text):
    end = min(start + size, len(text))          # 窗口右端，末块截断
    content = text[start:end].strip()
    if content:
        hit_pages = [p for a, b, p in offsets if a < end and b > start]
        chunks.append(Chunk(doc_id, "fixed", len(chunks),
                            min(hit_pages), max(hit_pages), content))
    if end == len(text):
        break
    start = end - overlap                        # 每步前进 size - overlap
```

要点：所有页用 `\n\n` 拼成一个长文本后**无视页边界**地滑窗；`Chunk` 六字段随块生成；输出 `chunks_fixed.jsonl`。

故意保留的两个缺陷（基线的意义）：

1. **窗口会跨页**——`page_start`/`page_end` 变成范围，引用要说明跨页；
2. **会在句子中间切断**——固定窗口不感知语义边界。

D15 用同一套评测集把它和 `heading_chunks`（页内标题边界）、`semantic_chunks`（相邻句 embedding 相似度 < 0.55 切块）对比——**基线的价值是"可对照"，不是"最好"**。

一句话：**fixed 是"拼接长文本 + 400/80 滑窗 + 字符区间反推页码"的最简实现，跨页和碎句是留给 D15 对照的故意缺陷，不是没做完。**
