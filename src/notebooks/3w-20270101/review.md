# D21 复习：上传、MQ 异步入库与问答代理

## 一、今天接通了什么

D19 备好了两侧接口，D20 备好了鉴权，D21 把它们串成闭环——**三条 curl：注册/登录 → 上传 → 轮询 READY → 问答**：

```text
POST /api/documents (multipart, Bearer)
  → Java 保存 uploads/<uuid>.pdf → documents 插 QUEUED → MQ {"document_id"}
  → Python worker 解析/embed/入库 → PROCESSING → READY

POST /api/chat {"messages":[{"role":"user","text":"..."}]}
  → Java 取最后一条 user 文本 → FastAPI /rag/ask → {answer, sources}
  → Java 适配成 {"text":"...来源...", "sources":[...]}
```

责任划分是今天的核心概念：**Java 决定谁能上传、任务什么时候入队；Python 只做重活并回报状态**。不是"能调通一次"就完，而是每一步归谁清楚。

## 二、上传：四步顺序与三重校验

| 步 | 动作 | 纪律 |
| --- | --- | --- |
| 1 校验 | 非空 → `.pdf` 后缀 → ≤20MB | 原文件名只取 basename（防路径穿越），**不信客户端文件名** |
| 2 落盘 | `uploads/<UUID>.pdf` | 最终文件名由 Java 生成，与客户端给的无关 |
| 3 插行 | `documents(..., 'QUEUED')` | `user_id` 从 token 对应的 username 查出 |
| 4 入队 | `convertAndSend("rag.ingest", {"document_id"})` | 失败 → 回写 `FAILED, error='queue publish failed'` → 500 |

- **先落盘、再入队**：反过来 worker 可能先消费，`ingest_document` 直接 `FileNotFoundError`；
- **消息最小化**：只有 `document_id`，不塞二进制不塞密码（D19 的约定，Java 今天兑现）；
- 上传返回 **202**（已受理，不是 200 完成）——状态另走 `GET /api/documents/{id}`；
- 队列声明在 `RabbitConfig`：**durable + 名字必须与 Python worker 的 `QUEUE = "rag.ingest"` 完全一致**。

## 三、状态与所有权：Java 侧只读

```text
QUEUED（Java 插入）→ worker: PROCESSING → READY(pages≈121, chunkCount≈444)
                                       └→ FAILED(error + worker 终端日志)
```

`GET /api/documents/{id}` 的 SQL 是 `WHERE id = ? AND user_id = ?`——**资源所有权下推到查询条件**，别人的文档对你就是 404。状态写入方是 Python worker（D19），Java 除"入队失败自标 FAILED"外不碰状态列。这延续了 `documents.status` 是两边共享事实的设定。

## 四、问答：协议适配是 Java 的活

| 协议 | 请求 | 响应 |
| --- | --- | --- |
| Deep Chat（前端） | `{"messages":[{"role":"user","text":"..."}]}` | 只认 `text` 字段 |
| FastAPI（D19 冻结） | `{"question":"..."}` | `{"answer","sources"}` |
| Java 的活 | 从后往前找最后一条 `user.text` | 拼 `text = answer + "\n\n来源：\n[1] p.xx–yy"` |

三个设计点：

1. **适配层放 Java**，Python 不需要知道 Deep Chat 存在——协议变化只改一层；
2. **AI 调不通统一 502**（`AI service unavailable`），不把 Python 异常漏给前端；`RestClient.baseUrl` 来自 `app.ai-base-url`，不写死；
3. `Source` 用 `@JsonProperty("doc_id")` 对齐 Python 的蛇形命名，`@JsonIgnoreProperties(ignoreUnknown=true)` 容忍未来加字段——实测这批注解（`com.fasterxml.jackson.annotation`）在 Boot 4 下编译通过，真正有迁移面的是 Jackson 的 databind API，今天没直接碰。

## 五、三进程联调与共享点

```text
A: uvicorn src.api.main:app --port 8000      ← AI 层
B: python -m src.rag.worker                   ← 消费者（RabbitMQ 要在线）
C: UPLOAD_DIR="$PWD/uploads" java -jar ...    ← 必须在仓库根目录启动
```

三进程共享两样东西：**同一个 `UPLOAD_DIR`**（C 写、B 读——相对路径 `uploads` 只有从根目录启动才解析对）和**同一个 RabbitMQ + 队列名**；库里共享 `documents` 表。任何一环不一致，症状都表现为"202 但一直 QUEUED"或"一消费就 FAILED"。

**联调实测的坑**：登录取 token 报 `JSONDecodeError: ... char 0`——根因是 `curl -s` 把连接错误也静掉，`json.load` 收到空输入。口诀：**`-sS` 保留错误、先 `echo "$BODY"` 看原始响应再解析**；排查顺序 health → 端口占用 → 重编译 → 登录。

## 六、边界与纪律

- **重复上传同一份 PDF** 会生成新 doc_id，检索里出现重复内容——W3 容忍，去重留 W4；
- **READY 超过 1 分钟**常见于首次加载 embedding/rerank 模型，继续轮询即可；
- 上传字段名必须是 `file`（`curl -F file=@...`），只认 `.pdf`；
- 今天动的都是 Java 侧；W2 的 eval 题/gold、D19 的 FastAPI 契约都没碰；
- 完整链路的价值：**鉴权 → Java → Python → hybrid+rerank → LLM → 引用** 每一层今天都被一条 curl 穿过。

一句话：**上传按"校验→落盘→插行→入队"顺序走、所有权用 `user_id` 过滤下推到 SQL、问答在 Java 做 Deep Chat↔FastAPI 协议适配并把异常压成 502；三进程靠同一 `UPLOAD_DIR` 和同一队列名咬合，联调先看原始响应再解析 JSON。**
