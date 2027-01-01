# D4 笔记：Async 客户端与并发（AsyncOpenAI、gather、阻塞 vs 让出）

## 一句话

调一次模型要几秒，同步代码会让 10 个请求排队；D4 把客户端换成 `AsyncOpenAI`、所有调用改 `await`，用 `asyncio.gather` 把多个等待**重叠**起来（`/batch` 的耗时 ≈ 一次调用），再用 `/block` vs `/nonblock` 实证：`async def` 里一个 `time.sleep` 会卡死整个事件循环。

## 为什么需要 async

```text
Agent 一个任务 = 调 5 次模型 + 3 次工具，全是网络 I/O（等服务器，不占 CPU）
同步：请求1 等 3s → 请求2 等 3s → ... → 第 10 个用户等 30s（排队）
异步：所有请求的"等待"重叠 → 总耗时 ≈ 最慢的那次
D2 的 SSE 用的还是同步 client —— 所以 D4 必须放在 SSE 之后
```

## 流程图（Mermaid）

```mermaid
flowchart TD
    subgraph sync[同步世界（D3 及以前）]
        S1["OpenAI(client)"] --> S2["resp = client.chat...create(...)"]
        S2 --> S3["阻塞几秒<br/>事件循环/线程被占住"]
        S3 --> S4["下一个请求才能被处理"]
    end

    subgraph async[异步世界（D4）]
        A1["AsyncOpenAI(client)"] --> A2["resp = await client.chat...create(...)"]
        A2 --> A3["await 处让出事件循环<br/>事件循环去跑别的协程"]
        A3 --> A4["I/O 完成后被唤醒<br/>继续往下走"]
    end

    subgraph batch[/batch：5 个 prompt]
        B1["POST /batch {prompts: 1..5 个}"] --> B2["await asyncio.gather(_ask(p1), ..., _ask(p5))<br/>5 个请求同时在飞"]
        B2 --> B3["返回 elapsed_seconds ≈1 次调用<br/>+ results 5 个回答"]
    end

    subgraph block[对照实验：/block vs /nonblock]
        C1["GET /block：time.sleep(2)<br/>同步阻塞"] --> C2["两个并发 curl ≈ 4 秒<br/>第二个等第一个"]
        C3["GET /nonblock：await asyncio.sleep(2)<br/>让出事件循环"] --> C4["两个并发 curl ≈ 2 秒<br/>同时进行"]
    end
```

## 流程图（纯文本）

```
【客户端】src/llm.py：OpenAI → AsyncOpenAI（api_key 仍走 get_secret_value）

【单请求】async def chat(req)：
     resp = await client.chat.completions.create(...)   ← 不写 await → 'coroutine' object has no attribute 'choices'
     return ChatResponse(reply=resp.choices[0].message.content)

【SSE】async def _stream_chat(...)：
     stream = await client.chat...create(stream=True)
     async for chunk in stream:                         ← 不是 for；同步 client 不能 await
         yield data: {delta}
     yield "data: [DONE]\n\n"

【并发】POST /batch：
     t0 = time.perf_counter()
     results = await asyncio.gather(*(_ask(p) for p in req.prompts))
     return {elapsed_seconds, results}                  ← 对照：for p: await _ask(p) 就是串行

【阻塞对照】GET /block  → time.sleep(2)        → 卡事件循环，两 curl ≈ 4s
            GET /nonblock → await asyncio.sleep(2) → 让出，两 curl ≈ 2s
```

## 节点功能表

| 节点 | 作用 | 要点 |
|---|---|---|
| `src/llm.py` | 全局 `AsyncOpenAI` client | D3 的 settings 参数不变，只换异步客户端 |
| `async def` / `await` | 协程定义 / 在 `await` 处让出控制权 | 同一时刻只有一个协程在跑（单线程事件循环） |
| `_ask(prompt)` | 单个 prompt 的异步调用 | `await create(...)`，返回 `content or ""` |
| `POST /batch` | `asyncio.gather` 并发 1..5 个 prompt | `elapsed_seconds ≈ 一次调用`，不是 5 倍 |
| `POST /block` | `time.sleep(2)` 同步阻塞 | **async def 里的事故**：卡住所有请求 |
| `GET /nonblock` | `await asyncio.sleep(2)` | 让出事件循环，别人能插进来跑 |
| `_stream_chat` | SSE 生成器 | `await create(stream=True)` + `async for` |
| `asyncio.to_thread` | 同步阻塞函数丢线程池 | 与"换异步库"并列的两条出路（本课预留） |

## 关键代码：gather 并发（`/batch`）

```python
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

| | `for p: await _ask(p)`（串行） | `asyncio.gather(...)`（并发） |
|---|---|---|
| 等待方式 | 一个等完再发下一个 | 5 个同时在飞 |
| `elapsed_seconds` | ≈ 5 次调用之和 | ≈ **1 次**调用 |
| 类比 | Java 顺序调用 | `CompletableFuture.allOf` |
| 代码里的痕迹 | 注释掉的 `/batch1` 就是这个版本 | 现行 `/batch` |

`main.py` 里留着注释版 `/batch1`（`for` 循环逐个 `await`）——两版对照跑一次，`elapsed_seconds` 的差距就是 gather 的全部意义。

## 关键代码：阻塞 vs 让出（`/block` vs `/nonblock`）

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

| | `/block`（`time.sleep`） | `/nonblock`（`await asyncio.sleep`） |
|---|---|---|
| 两个并发 curl 总耗时 | ≈ 4 秒（第二个等第一个） | ≈ 2 秒（同时进行） |
| 事件循环 | 被占住，**所有**请求停摆 | 让出，其他协程继续跑 |
| 结论 | `async def` 里调同步阻塞 = 事故 | 异步等待才是 async 的本意 |

**结论**：在 `async def` 里出现 `requests.get`、`time.sleep`、本地重文件读写都是事故。两条出路：换异步库，或 `await asyncio.to_thread(同步函数)` 丢线程池。

## 局限 / 坑

1. **三个藏坑**：`create` 忘 `await` → `'coroutine' object has no attribute 'choices'`；SSE 里用 `for` 而非 `async for` → 报错；还在用同步 `OpenAI` → `can't be used in 'await' expression`；
2. **`/batch` 时间和串行一样**：说明写成了 `for ... await`，没用 `gather`；
3. **测试里 `Event loop is closed`**：`TestClient(app)` 必须写成 `with TestClient(app) as c:`，保证同一个事件循环（D7 会正面处理）；
4. **并发上限未做**：多请求可能撞模型 API 的 429，解法是 `asyncio.Semaphore`——本课只记录，不实现；
5. **单线程 ≠ 慢**：async 解决的是"I/O 等待重叠"，不是 CPU 并行；CPU 密集任务依然要进程池。

## 位置与接口

```text
D3 settings（SecretStr）+ BaseModel 校验
        ↓
D4 今天：AsyncOpenAI + await + gather
  · /chat、/chat/stream 全 async
  · /batch   → asyncio.gather 并发
  · /block vs /nonblock → 阻塞 vs 让出的实证
        ↓ 等待已可重叠
D5 结构化输出：抽取也走 async client（extract_resume 里全 await）
```

一句话：**async 的全部意义是让"等待"重叠——`await` 处让出事件循环、`gather` 把 N 次调用压成 1 次的耗时；`/block` vs `/nonblock` 的 4 秒 vs 2 秒证明：`async def` 里混进一个同步阻塞调用，卡住的是所有请求。**
