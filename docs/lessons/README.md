# 课程手册（固定格式版）

每天一节，编号 `Dn`，**按日期顺序连续编号**。每个工作日 2h（晚上 20:00–22:00），周末 4h。

## 固定模板（每节都长这样）

```
Why     为什么要学（只读，不写代码）
What    今天要掌握的最小概念集（只读）
通勤读   工作日专属：通勤时读的文档 + 自测问题
How     按 S1 → S2 → S3 顺序做（每步：做什么 / 代码 / 命令 / 预期输出）
Verify  验收命令，逐条跑
Done    打勾清单（没全勾不进下一节）
卡住时   常见报错的解法
```

## 使用规则

1. **一次只打开一节课**，不要往后翻。Why 和 What 只读不敲；通勤读部分在地铁上完成，不占晚上 2h。
2. **严格按 S1→S2→S3 顺序做**，每一步都有"预期输出"。对不上就停下排查，别往下走。
3. 代码必须自己敲（可以复制，但要逐行看懂）；遇到 TODO 先自己写 30 分钟。
4. 卡住先看文末"卡住时"；仍不行再问，问的时候说清楚：哪个 S、什么命令、什么报错。
5. 每节结束 commit：`git commit -m "Dn: 主题"`。
6. 每步标注了用时；超时就先跑通、后理解。

## 课程表（W0–W3：12/11 – 1/3）

| 编号 | 日期 | 主题 | 用时 | 课程文件 | 完成 |
|---|---|---|---|---|---|
| D0 | 12/11 周五 | 起跑准备（装工具、拿 Key、建仓库） | 30min | [D0-prep.md](./D0-prep.md) | ⬜ |
| D1 | 12/12 周六 | 环境与 Python 语法翻译 | 4h | [D1-env-python.md](./D1-env-python.md) | ⬜ |
| D2 | 12/13 周日 | FastAPI 打通到模型（流式 SSE） | 4h | [D2-fastapi-llm.md](./D2-fastapi-llm.md) | ⬜ |
| D3 | 12/14 周一 | Pydantic 与配置 | 2h | [D3-config-pydantic.md](./D3-config-pydantic.md) | ⬜ |
| D4 | 12/15 周二 | async 与并发 | 2h | [D4-async.md](./D4-async.md) | ⬜ |
| D5 | 12/16 周三 | 结构化输出（JSON mode + 校验 + 重试） | 2h | [D5-structured-output.md](./D5-structured-output.md) | ⬜ |
| D6 | 12/17 周四 | 手写 Tool Calls 全流程 | 2h | [D6-tool-calls.md](./D6-tool-calls.md) | ⬜ |
| D7 | 12/18 周五 | pytest 与周复盘 | 2h | [D7-pytest-review.md](./D7-pytest-review.md) | ⬜ |
| D8 | 12/19 周六 | 手写 ReAct 第一版 | 4h | [D8-react-v1.md](./D8-react-v1.md) | ⬜ |
| D9 | 12/20 周日 | ReAct 收口（工具、兜底、演示、README） | 4h | [D9-react-finish.md](./D9-react-finish.md) | ⬜ |
| D10 | 12/21 周一 | RAG 起手：PDF 解析与固定切片 | 2h | [D10-rag-parse-chunk.md](./D10-rag-parse-chunk.md) | ⬜ |
| D11 | 12/22 周二 | Embedding 与 pgvector：把切片变成向量 | 2h | [D11-rag-embed-pgvector.md](./D11-rag-embed-pgvector.md) | ⬜ |
| D12 | 12/23 周三 | 检索：把问题变成 top-k 证据 | 2h | [D12-rag-retrieve.md](./D12-rag-retrieve.md) | ⬜ |
| D13 | 12/24 周四 | 生成答案 + 引用编号 | 2h | [D13-rag-generate-citations.md](./D13-rag-generate-citations.md) | ⬜ |
| D14 | 12/25 周五 | 评测集与 Recall@5 | 2h | [D14-rag-eval-set.md](./D14-rag-eval-set.md) | ⬜ |
| D15 | 12/26 周六 | 切片策略对比实验（fixed / heading / semantic） | 4h | [D15-rag-chunk-experiments.md](./D15-rag-chunk-experiments.md) | ⬜ |
| D16 | 12/27 周日 | RAG 收口：对比表、错误分析与演示 | 4h | [D16-rag-wrap-up.md](./D16-rag-wrap-up.md) | ⬜ |
| D17 | 12/28 周一 | 混合检索：BM25 + 向量 + RRF | 2h | [D17-rag-hybrid.md](./D17-rag-hybrid.md) | ⬜ |
| D18 | 12/29 周二 | Rerank 与引用评测 | 2h | [D18-rag-rerank.md](./D18-rag-rerank.md) | ⬜ |
| D19 | 12/30 周三 | RAG 服务化：FastAPI 接口 + 异步入库消费者 | 2h | [D19-rag-service.md](./D19-rag-service.md) | ⬜ |
| D20 | 12/31 周四 | Java 业务层 1/2：Spring Boot、数据库、鉴权 | 2h | [D20-java-auth.md](./D20-java-auth.md) | ⬜ |
| D21 | 1/1 周五 | Java 业务层 2/2：上传、MQ 异步摄入、问答代理 | 2h | [D21-java-upload-mq.md](./D21-java-upload-mq.md) | ⬜ |
| D22 | 1/2 周六 | Docker Compose：双服务 + PostgreSQL + RabbitMQ | 4h | [D22-compose.md](./D22-compose.md) | ⬜ |
| D23 | 1/3 周日 | Deep Chat 前端、全链路验收与 W3 报告 | 4h | [D23-frontend-wrap-up.md](./D23-frontend-wrap-up.md) | ⬜ |

> 课程内容按逐日清单转换，编号只跟日历走，不跟学习进度走。
> W2（RAG）从 12/21 周一开始。W1 总验收至少做到 7 项即可开工；D9 的收尾项没满分不阻塞 D10，W3 前补上。
> W3（项目一 v1）从 12/28 周一开始，入口是 W2 的 eval 基线；D16 报告/周复盘没写完不阻塞 D17，W4 前补上。

## 一条贯穿全周的线

```
D1 环境/语法 → D2 HTTP+SSE → D3 配置+校验 → D4 异步 → D5 结构化输出
    → D6 工具调用 → D7 测试 → D8 ReAct 循环 → D9 兜底与收口
```

前六步都在为 D8 的 6 行循环服务：`调模型 → 有 tool_calls 就执行 → 结果回填 → 再调`。

## 一条贯穿 W2 的线

```
D10 解析 + 固定切片 → D11 embedding + pgvector → D12 top-k 检索
    → D13 带 [n] 引用的回答 → D14 25 题评测集 + Recall@5
    → D15 fixed / heading / semantic 切片对比 → D16 报告、错误分析、演示
```

每一步都留下能被下一步复用的产物：`pages.jsonl → chunks_*.jsonl → rag_chunks 表 → eval_*.json → rag-report.md`。

## 一条贯穿 W3 的线

```
D17 BM25+向量+RRF → D18 rerank+引用评测 → D19 FastAPI /rag/ask + worker
    → D20 Java 鉴权 → D21 Java 上传+MQ+聊天代理
    → D22 Docker Compose 双服务 → D23 Deep Chat 前端 + 全链路验收
```

W3 的入口是 W2 已冻结的 25 题 eval；出口是 `docker compose up -d --build` 后在浏览器完成“上传 → READY → 提问 → 看到引用”。
