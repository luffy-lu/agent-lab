# D4 · async 与并发（W1 周二，2h）

- 日期：12/15 周二
- 用时：2h
- 改动：`src/llm.py`、`src/api/main.py`
- 前置：D3 完成

## Why（只读）

调用一次模型要几秒——这几秒里服务器什么都不做。如果 10 个请求同时进来，同步代码会排队等，第 10 个用户要等 30 秒。

Agent 场景这个问题更严重：一个任务要调 5 次模型、3 次工具，全是网络 I/O。**必须让"等待"重叠起来，这就是 async 的意义。**

顺带一提：D2 的 SSE 用的是同步 client，现在要改成真正的 async——这也是为什么 D4 必须放在 SSE 之后。

## What（只读）

1. **`async def` / `await`**：在 `await` 处让出控制权，事件循环去跑别的协程。
2. **单线程事件循环**：同一时刻只有一个协程在跑；**一个同步阻塞调用会卡住所有请求**。
3. **`AsyncOpenAI`**：异步版客户端，配合 `await` 和 `async for`。
4. **`asyncio.gather`**：并发跑多个协程，等全部完成（等价于 `CompletableFuture.allOf`）。
5. **`asyncio.to_thread`**：把同步阻塞函数丢到线程池，避免卡住事件循环。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | FastAPI Tutorial：Request Body / Query 参数校验 / Response Model | 为什么要定义 Response Model？和直接返回 dict 差在哪？ |
| 下午 | Hello-Agents 第 1 章下半 | Agent 和 Workflow 的分界线在哪？ |

## How

### S1（20 分钟）把 client 换成 `AsyncOpenAI`

`src/llm.py`：

```python
from openai import AsyncOpenAI

from src.config import settings

client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
    timeout=settings.timeout,
)
```

`main.py`：

```python
@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    resp = await client.chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": req.message}],
        temperature=settings.temperature,
        extra_body={"thinking": {"type": "disabled"}},
    )
    return ChatResponse(reply=resp.choices[0].message.content)
```

SSE 生成器也一起改：

```python
async def _stream_chat(message: str):
    stream = await client.chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": message}],
        stream=True,
        temperature=settings.temperature,
        extra_body={"thinking": {"type": "disabled"}},
    )
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta.content
        if delta:
            yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    return StreamingResponse(_stream_chat(req.message), media_type="text/event-stream")


@app.get("/chat/stream")
async def chat_stream_get(q: str):
    return StreamingResponse(_stream_chat(q), media_type="text/event-stream")
```

**预期**：`uv run python -c "import src.api.main; print('ok')"` 通过；`/chat` 与 SSE 行为不变。

> 三个藏坑：`create` 要 `await`；`stream` 要用 `async for`；同步 client 不能用 `await`。

### S2（25 分钟）`/batch`：并发跑 5 个 prompt

```python
import asyncio
import time

class BatchRequest(BaseModel):
    prompts: list[str] = Field(..., min_length=1, max_length=5)


async def _ask(prompt: str) -> str:
    resp = await client.chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": prompt}],
        temperature=settings.temperature,
        extra_body={"thinking": {"type": "disabled"}},
    )
    return resp.choices[0].message.content or ""


@app.post("/batch")
async def batch(req: BatchRequest):
    t0 = time.perf_counter()
    results = await asyncio.gather(*(_ask(p) for p in req.prompts))
    return {"elapsed_seconds": round(time.perf_counter() - t0, 2), "results": results}
```

测试：

```bash
curl -s -X POST http://127.0.0.1:8000/batch \
  -H 'Content-Type: application/json' \
  -d '{"prompts":["只回复数字1","只回复数字2","只回复数字3","只回复数字4","只回复数字5"]}'
```

**预期**：`elapsed_seconds` 接近**一次**调用的耗时（而不是 5 倍）；`results` 是 5 个回答。

> 想对比串行：把 `asyncio.gather` 换成 `for p in req.prompts: await _ask(p)`，再看时间。

### S3（15 分钟）理解"阻塞"：`time.sleep` vs `await asyncio.sleep`

加两个测试接口：

```python
@app.get("/block")
async def block():
    time.sleep(2)          # 同步阻塞：卡住整个事件循环
    return {"mode": "block"}


@app.get("/nonblock")
async def nonblock():
    await asyncio.sleep(2) # 异步等待：让出事件循环
    return {"mode": "nonblock"}
```

同时开两个终端，各 `curl` 一次 `/block`：第二个请求会等到第一个结束才返回（总耗时约 4 秒）。换成 `/nonblock`：总耗时约 2 秒。

**结论**：在 `async def` 里调用任何同步阻塞代码（`requests.get`、`time.sleep`、本地重文件读写）都是事故。要么换异步库，要么 `await asyncio.to_thread(同步函数)`。

### S4（15 分钟）验证与收尾

```bash
git add -A
git commit -m "D4: async client + gather"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.api.main; print('ok')"
curl -s http://127.0.0.1:8000/health
curl -s -X POST http://127.0.0.1:8000/chat -H 'Content-Type: application/json' -d '{"message":"只回复：收到"}'
curl -s -N -X POST http://127.0.0.1:8000/chat/stream -H 'Content-Type: application/json' -d '{"message":"用一句话介绍 FastAPI"}'
curl -s -X POST http://127.0.0.1:8000/batch -H 'Content-Type: application/json' -d '{"prompts":["只回复1","只回复2","只回复3"]}'
```

## Done

- [ ] 全局客户端是 `AsyncOpenAI`，所有调用都带 `await`
- [ ] SSE 用 `async for`，接口和生成器都是 `async def`
- [ ] `/batch` 的 `elapsed_seconds` 明显小于串行（约 1 次调用耗时）
- [ ] 能说清：为什么 `time.sleep` 在 `async def` 里是事故
- [ ] 能说清：`gather` 和"for 循环里 await"的差别
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `'coroutine' object has no attribute 'choices'` | 忘了 `await` |
| `TypeError: object ... can't be used in 'await' expression` | 还在用同步 `OpenAI`，改 `AsyncOpenAI` |
| SSE 报错但 `/chat` 正常 | 生成器里漏了 `await` 或用了 `for` 而不是 `async for` |
| `/batch` 时间和串行一样 | 用了 `for ... await`，没用 `gather` |
| `RuntimeError: Event loop is closed`（测试里） | `TestClient(app)` 要写成 `with TestClient(app) as c:` |
| 并发下偶发 429 / 限速 | 对模型 API 做并发上限（`asyncio.Semaphore`），这是后面的事，先记录 |
