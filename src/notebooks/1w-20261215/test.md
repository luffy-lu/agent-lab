# D4 检测题（Async 客户端与并发）

建议先合上笔记作答，再对照答案。

## 1. `src/llm.py` 换成了什么客户端？忘了 `await` 会报什么错？

换成 `AsyncOpenAI`（D3 的 settings 参数原样保留）：

```python
from openai import AsyncOpenAI
from src.config import settings

client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
    timeout=settings.timeout,
)
```

调用处必须 `resp = await client.chat.completions.create(...)`。忘了 `await`，`resp` 就是个协程对象，取 `resp.choices` 会报：

```text
'coroutine' object has no attribute 'choices'
```

反向的坑：如果还在用同步 `OpenAI` 却写 `await client...create(...)`，会报 `TypeError: object ... can't be used in 'await' expression`。**判据很简单：客户端是 `AsyncOpenAI` 则必须 `await`，是 `OpenAI` 则不能 `await`。**

一句话：**异步客户端配 `await`、同步客户端不配——两两搭配错一个，错误信息都会指向"类型不匹配"。**

## 2. `asyncio.gather` 和"for 循环里逐个 await"差在哪？`/batch` 怎么验证？

| | `for p in prompts: await _ask(p)` | `await asyncio.gather(*(_ask(p) for p in prompts))` |
|---|---|---|
| 执行 | 第 1 个完成才发第 2 个 | 所有请求同时在飞 |
| 5 个 prompt 总耗时 | ≈ 5 次调用之和 | ≈ **1 次**调用 |
| 类比 | 顺序调用 | `CompletableFuture.allOf` |

`main.py` 里两个版本都在：现行 `/batch` 用 gather，注释掉的 `/batch1` 就是串行版。验证：

```bash
curl -s -X POST http://127.0.0.1:8000/batch -H 'Content-Type: application/json' \
  -d '{"prompts":["只回复数字1","只回复数字2","只回复数字3"]}'
# 看 elapsed_seconds：接近一次调用 = gather 生效；接近三倍 = 写成了 for-await
```

`prompts` 由 `Field(..., min_length=1, max_length=5)` 限制为 1..5 个。

一句话：**`gather` 重叠等待、`for-await` 串行等待——`elapsed_seconds` 约等于一次调用就是并发生效的铁证。**

## 3. `/block` 和 `/nonblock` 分别做了什么？两个并发 curl 各要几秒？

```python
@app.get("/block")
async def block():
    time.sleep(2)            # 同步阻塞：占住事件循环
    return {"mode": "block"}

@app.get("/nonblock")
async def nonblock():
    await asyncio.sleep(2)   # 异步等待：让出事件循环
    return {"mode": "nonblock"}
```

| | `/block` | `/nonblock` |
|---|---|---|
| 两 curl 并发总耗时 | ≈ **4 秒**（第二个等第一个） | ≈ **2 秒**（同时进行） |
| 事件循环 | 被 `time.sleep` 整体卡住 | 在 `await` 处让出给别人跑 |
| 结论 | `async def` 里的同步阻塞 = 事故 | 异步等待才是本意 |

这组对照说明：**`async def` 只是允许让出，不保证让出**——里面混进 `requests.get`、`time.sleep`、重文件读写，单线程事件循环就全体停摆。出路两条：换异步库，或 `await asyncio.to_thread(同步函数)`。

一句话：**4 秒 vs 2 秒的差别就是"占住循环"和"让出循环"——阻塞的是一个函数，停摆的是所有请求。**

## 4. SSE 流式接口有哪三个异步藏坑？各报什么错？

```python
stream = await client.chat.completions.create(..., stream=True)   # ① create 要 await
async for chunk in stream:                                        # ② 要 async for，不是 for
    ...
```

| 坑 | 现象 |
|---|---|
| `create` 漏 `await` | `'coroutine' object has no attribute 'choices'` |
| 生成器用 `for` 而非 `async for` | SSE 报错（`/chat` 却正常——半坏最难查） |
| 还在用同步 `OpenAI` | `can't be used in 'await' expression` |

另外接口 `chat_stream` 和生成器 `_stream_chat` 都必须是 `async def`；D19 的 `/rag/ask` 里 `await answer(...)` 是同一条纪律。测试时 SSE（`curl -N .../chat/stream`）和普通 `/chat` 要各测一遍，别只测一个。

一句话：**await 的对象、迭代的方式、客户端的同步性——三者必须配套，错一个就"半坏"。**

## 5. 为什么 Agent 场景特别需要 async？目前留了什么未解决的问题？

一个 Agent 任务要调 5 次模型 + 3 次工具，**全是网络 I/O**（等服务器返回，不占 CPU）。同步实现下这些等待只能串行叠加；async 让每次 `await` 处让出事件循环，把所有等待重叠——这正是 `/batch` 把 5 次调用压到约 1 次耗时的原理。D2 的 SSE 是同步 client，D4 换 `AsyncOpenAI` 才让流式和并发都成立。

未解决（本课记录、后续处理）：

```text
1. 并发上限：多请求可能撞模型 API 429 → asyncio.Semaphore（还没实现）
2. 测试里的 Event loop is closed → TestClient 必须 with（D7 处理）
3. async 只重叠 I/O 等待，不并行 CPU —— CPU 密集任务仍需进程池
```

一句话：**async 为"全是等待"的 Agent 调用而生——等待重叠是收益，429 限速和测试事件循环是留给 D7 之后的账。**
