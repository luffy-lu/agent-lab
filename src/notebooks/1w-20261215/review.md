# D4 复习：Async 客户端与并发（gather 与阻塞对照）

## 一、今天解决什么问题

调一次模型要几秒，这几秒里服务器什么都不做。同步代码下 10 个请求排队，第 10 个用户要等 30 秒。Agent 场景更极端：一个任务要调 5 次模型、3 次工具，全是网络 I/O——**必须让"等待"重叠起来，这就是 async 的意义**。

同时 D2 的 SSE 用的还是同步 client，今天一并改成真异步——所以 D4 必须排在 SSE 之后。改动落在 `src/llm.py` 和 `src/api/main.py`。

## 二、五条 What（概念清单）

| 概念 | 含义 |
| --- | --- |
| `async def` / `await` | 协程定义；在 `await` 处让出控制权，事件循环去跑别的协程 |
| 单线程事件循环 | 同一时刻只有一个协程在跑；**一个同步阻塞调用卡住所有请求** |
| `AsyncOpenAI` | 异步版客户端，配合 `await` 和 `async for` |
| `asyncio.gather` | 并发跑多个协程、等全部完成（等价于 `CompletableFuture.allOf`） |
| `asyncio.to_thread` | 把同步阻塞函数丢线程池，避免卡住事件循环 |

```python
# src/llm.py —— 全局客户端换成异步版，settings 参数与 D3 完全一致
client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
    timeout=settings.timeout,
)
```

三个藏坑：`create` 要 `await`；stream 要用 `async for`；**同步 client 不能用 `await`**。

## 三、`/batch`：gather 把 5 次调用压成 1 次的耗时

```python
@app.post("/batch")
async def batch(req: BatchRequest):
    t0 = time.perf_counter()
    results = await asyncio.gather(*(_ask(p) for p in req.prompts))
    return {"elapsed_seconds": round(time.perf_counter() - t0, 2), "results": results}
```

| | `for p: await _ask(p)` | `asyncio.gather(...)` |
| --- | --- | --- |
| 等待方式 | 一个等完再发下一个 | 全部同时在飞 |
| `elapsed_seconds` | ≈ 5 次之和 | ≈ **1 次**调用 |
| 代码痕迹 | `main.py` 注释掉的 `/batch1` | 现行 `/batch` |

验证：`POST /batch {"prompts":["只回复数字1",...5 个]}`，看 `elapsed_seconds` 是否接近一次调用；想看反例就换回 `for ... await` 再跑一遍。`prompts` 由 `Field(..., min_length=1, max_length=5)` 限 1..5 个。

## 四、`/block` vs `/nonblock`：阻塞的实证

```python
@app.get("/block")
async def block():
    time.sleep(2)           # 同步阻塞：卡住整个事件循环
    return {"mode": "block"}

@app.get("/nonblock")
async def nonblock():
    await asyncio.sleep(2)  # 异步等待：让出事件循环
    return {"mode": "nonblock"}
```

两个终端各 `curl` 一次：

| | `/block` | `/nonblock` |
| --- | --- | --- |
| 两个并发请求总耗时 | ≈ 4 秒（第二个等第一个结束） | ≈ 2 秒（同时进行） |
| 事件循环 | 被 `time.sleep` 占住 | 在 `await` 处让出 |
| 推广 | `async def` 里调 `requests.get`/重文件读写 = 事故 | 换异步库，或 `await asyncio.to_thread(...)` |

**结论**：`async def` 只是"允许让出"，不保证让出——里面混进任何同步阻塞调用，单线程事件循环就整体停摆。

## 五、SSE 的异步化

```python
async def _stream_chat(message: str):
    stream = await client.chat.completions.create(..., stream=True, ...)
    async for chunk in stream:              # 不是 for
        delta = chunk.choices[0].delta.content
        if delta:
            yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"
```

- 接口 `chat_stream`、生成器 `_stream_chat` 都必须是 `async def`；
- 生成器里漏 `await` 或用 `for`，SSE 会报错但 `/chat` 正常——这种"半坏"最难查，两个都要测；
- D19 后来的 `/rag/ask` 也是 `await answer(...)`，同一条纪律。

## 六、坑位速查

| 现象 | 原因 / 解决 |
| --- | --- |
| `'coroutine' object has no attribute 'choices'` | 忘了 `await` |
| `can't be used in 'await' expression` | 还在用同步 `OpenAI`，改 `AsyncOpenAI` |
| SSE 报错但 `/chat` 正常 | 生成器漏 `await`，或用了 `for` 而非 `async for` |
| `/batch` 时间和串行一样 | 写成了 `for ... await`，没用 `gather` |
| `Event loop is closed`（测试里） | `with TestClient(app) as c:`（D7 正面处理） |
| 并发下偶发 429 | 模型 API 限速 → `asyncio.Semaphore` 上限，本课先记录 |

一句话：**async 的本质是"等待重叠"——`await` 让出事件循环、`gather` 并发 N 个协程；`/block` 的 4 秒 vs `/nonblock` 的 2 秒是判据：`async def` 里只要混进一个同步阻塞调用，卡住的就是全部请求。**
