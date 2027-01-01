# D21 检测题（上传、MQ 异步入库与问答代理）

建议先合上笔记作答，再对照答案。

## 1. 上传接口的四步顺序是什么？为什么必须"先落盘、再入队"？

```text
1 校验：非空 → .pdf 后缀（basename 后判断，防路径穿越）→ ≤20MB
2 落盘：uploads/<UUID>.pdf（文件名不信客户端，Java 重新生成）
3 插行：documents (id, user_id, filename, 'QUEUED')
4 入队：convertAndSend("rag.ingest", {"document_id":"<uuid>"})
        └ 失败 → status='FAILED', error='queue publish failed' → 500
```

**顺序不能反**：入队在前的话，worker 可能在 `Files.copy` 完成前就消费了消息，`ingest_document` 会在 `UPLOAD_DIR/<id>.pdf` 上抛 `FileNotFoundError`，任务直接 FAILED。先落盘保证 worker 拿到消息时文件一定就绪。

消息最小化是另一半纪律：队列里只有 `document_id`——不塞 PDF 二进制（撑爆消息体）、不塞任何用户数据，worker 按 `UPLOAD_DIR/<id>.pdf` 约定自己找文件。

一句话：**落盘是入队的前提、UUID 是文件名的来源、消息只带 ID——顺序和内容两条纪律各防一类事故。**

## 2. 上传返回 202 而不是 200，状态却要另外查——设计是什么？

- **202 ACCEPTED** 语义是"已受理"，不是"已完成"：落盘+入队是毫秒级，真正的解析/embedding 要几十秒，接口不能等；
- 状态查询 `GET /api/documents/{id}` 返回 `QUEUED / PROCESSING / READY / FAILED` 四态 + `pages/chunkCount/error`，客户端轮询（S4 是 3 秒一次 ×10 轮）；
- **谁写状态**：Java 只在插入时写 `QUEUED`、入队失败自标 `FAILED`；`PROCESSING→READY/FAILED` 由 Python worker 写（D19 定的 `documents.status` 共享事实）；
- **谁能查**：SQL `WHERE id = ? AND user_id = ?`——资源所有权下推到查询条件，别人的文档一律 404，不需要在 Java 里另写权限判断。

一句话：**202 + 轮询是异步任务的标准接口形态，状态由 worker 写、所有权由 user_id 过滤——Java 只管受理和入队。**

## 3. `/api/chat` 做了哪两次协议适配？异常为什么压成 502？

```text
入：Deep Chat {"messages":[{"role":"user","text":"..."}]}
    → extractQuestion：从后往前找最后一条 role=user 且 text 非空（strip）
    → 调 FastAPI {"question": "..."}        ← D19 冻结的契约

出：FastAPI {"answer", "sources"}
    → text = answer + "\n\n来源：\n[1] p.xx–yy ..."（sources 非空才追加）
    → 返回 {"text", "sources"}              ← Deep Chat 只认 text
```

- **适配放 Java**：Python 不需要知道 Deep Chat 存在，前端协议变了只改这一层；
- **异常压成 502 `AI service unavailable`**：FastAPI 没起、rerank 超时、空响应都走这一个出口，`RestClient.baseUrl` 来自 `app.ai-base-url` 配置——不写死地址，也不把 Python 的 traceback 漏给前端；
- `@JsonIgnoreProperties(ignoreUnknown=true)` 让 `Source` 容忍 Python 未来加字段，`@JsonProperty("doc_id")` 对齐蛇形命名。

一句话：**Java 是协议翻译官——进翻译成 question、出翻译成 text、失败统一 502，两侧契约都不被污染。**

## 4. 三进程联调各自启动什么？它们靠哪两样东西咬合？

```text
A 终端：PYTHONPATH=. uv run uvicorn src.api.main:app --port 8000   （AI 层）
B 终端：PYTHONPATH=. uv run python -m src.rag.worker               （消费者）
C 终端：UPLOAD_DIR="$PWD/uploads" java -jar java-api/target/...jar  （业务层，根目录启动）
```

两处咬合点：

1. **同一个 `UPLOAD_DIR`**：C 落盘、B 读盘。C 必须从 `~/ai/agent-lab` 根目录启动，否则相对路径 `uploads` 解析到别处，worker 侧 `FileNotFoundError` → FAILED；
2. **同一个 RabbitMQ + 队列名**：`RabbitConfig.INGEST_QUEUE` 与 Python `QUEUE = "rag.ingest"` 必须完全一致且 durable。

库里还有第三处共享：`documents` 表（Java 插行/查询，worker 写状态）。故障定位口诀：**202 但一直 QUEUED → worker 没起或连错 MQ；一消费就 FAILED → 文件路径不一致**。

一句话：**A/B/C 三个进程靠 `UPLOAD_DIR` 和队列名两条约定咬合，加上共享的 documents 表——任何一处不一致都表现为"卡 QUEUED"或"秒 FAILED"。**

## 5. 登录取 token 报 `JSONDecodeError: Expecting value: line 1 column 1 (char 0)`，根因和修法？

**根因不是 JSON 解析，是输入为空**：char 0 就是"一个字节都没有"。`curl -s` 会把**连接错误也一起静掉**（`Failed to connect to localhost port 8080` 不会打印），Java 没起时 curl 输出空，管道喂给 `json.load` 就报这个错。

排查与修法：

```bash
# 1. 先确认 Java 活着（没输出 = 没起/端口不对）
curl -s http://localhost:8080/api/health

# 2. -sS 保留错误；先看原始响应再解析
BODY=$(curl -sS -X POST http://localhost:8080/api/auth/login \
  -H 'content-type: application/json' \
  -d '{"username":"demo","password":"demo123"}')
echo "$BODY"          # 成功应是 {"token":"..."}
TOKEN=$(echo "$BODY" | uv run python -c 'import json,sys; print(json.load(sys.stdin)["token"])')

# 3. health 通了还不对：lsof -i :8080 查旧进程；S3 改完代码必须重新
#    ./mvnw -q -DskipTests package 再启动
```

区分两种报错：**JSONDecodeError（char 0）= 空输入，查连接**；**KeyError: 'token' = 有 JSON 但没 token 字段**，看状态码——409 说明已注册直接登录，401 是密码错，500 查 `app_user` 表（D19 的 `w3_schema.sql` 是否应用到 Java 连的库）。

一句话：**char 0 是空输入不是坏 JSON——`-sS` 让 curl 把连接错误吐出来，health→端口→重编译三步定位，KeyError 和 JSONDecodeError 是两条不同的故障线。**
