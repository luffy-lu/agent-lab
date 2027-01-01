# D2 检测题（FastAPI 打通 DeepSeek：非流式 + SSE）

建议先合上笔记作答，再对照答案。

## 1. D2 打通的最小闭环是什么？FastAPI 三件套指哪三样？

```text
浏览器 → FastAPI → DeepSeek → 流式返回 → 浏览器
```

| 三件套 | 写法 | 作用 |
|---|---|---|
| 路由 | `@app.get` / `@app.post` | 声明端点；`uv run uvicorn src.api.main:app --reload --port 8000` 启动 |
| 请求模型 | `class ChatRequest(BaseModel)` | Pydantic 校验入参，非法请求挡在业务前 |
| 自动文档 | 打开 `/docs` | Swagger UI，Try it out 直接试 `/health`、`/echo`、`/chat` |

模型侧约定：OpenAI 兼容协议 `client.chat.completions.create(model, messages, ...)`，模型名 **`deepseek-flash`**（`deepseek-chat` 已于 2026-07-24 弃用）；学 ReAct 阶段用 `extra_body={"thinking": {"type": "disabled"}}` 关思考模式，输出更短更好调。

一句话：**路由收请求、BaseModel 验参数、/docs 给文档——闭环的两端是浏览器和 DeepSeek，中间就是这三件套加一个 `create()` 调用。**

## 2. `/chat` 和 `/chat/stream` 的本质区别？各自的出参形态？

| | `POST /chat`（非流式） | `POST /chat/stream`（SSE） |
|---|---|---|
| 返回时机 | 模型**攒完全量**才返回 | 每个 delta 生成即刷出 |
| 出参 | `ChatResponse{reply}`，JSON 一行 | `text/event-stream`，多行 `data: ...` |
| `response_model` | 有，schema 校验响应 | 无——流式响应不是单个 JSON |
| 用户体验 | 等一会儿一次出 | 打字效果 |
| 实现 | `await create(...)` 后取 `choices[0].message.content` | `create(..., stream=True)` + `async for chunk` + `yield` |

`ChatRequest` 的校验：`message: str = Field(..., min_length=1, max_length=2000)`——空串和超长在进模型之前就被 422 挡下。`/chat` 里异常统一 `raise HTTPException(500, str(e))`。

一句话：**非流式等全量、流式逐帧 yield——一个返回 JSON 对象，一个返回 `text/event-stream` 事件流。**

## 3. SSE 一帧长什么样？`[DONE]` 是什么来头？

```text
data: {"delta": "你"}\n\n
```

两个必须记住的字符：**`data: ` 前缀**（冒号后有空格，SSE 协议规定的字段名）和 **`\n\n` 双换行**（帧分隔符）——缺任何一个，浏览器都会把多条消息合并或直接解析失败。

- `json.dumps({'delta': delta}, ensure_ascii=False)`：中文保持原样，不转成 ASCII 转义；
- `media_type="text/event-stream"` 只是 MIME **标签**，真正让浏览器认出事件流的是 payload 里的 `data: ...\n\n`；
- **`data: [DONE]` 不是 SSE 标准**，是 OpenAI 兼容流的约定（DeepSeek 沿用）——`EventSource` 不会因它自动关闭，前端要在 `onmessage` 里判断 `e.data === '[DONE]'` 后手动 `es.close()`。

一句话：**帧协议就两处细节——`data: ` 加 `\n\n`；`[DONE]` 是约定不是标准，关不关连接得前端自己动手。**

## 4. 为什么 `/chat/stream` 要有 GET 和 POST 两个入口？帧逻辑写在哪？

**`EventSource` 只能发 GET**（参数拼在查询串 `?q=...`），而 API 风格上我们希望保留 POST + JSON body 的入口（`curl`、脚本用）。解法是两个路由**共用同一个 `_stream_chat` 生成器**：

```python
@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    return StreamingResponse(_stream_chat(req.message), media_type="text/event-stream", headers=SSE_HEADERS)

@app.get("/chat/stream")
async def chat_stream_get(q: str):          # 给浏览器 EventSource 用
    return StreamingResponse(_stream_chat(q), media_type="text/event-stream", headers=SSE_HEADERS)
```

前端两种接法：

```js
// GET：EventSource（测试页 static/chat.html 的写法）
es = new EventSource('/chat/stream?q=' + encodeURIComponent(q));
es.onmessage = e => { if (e.data === '[DONE]') { es.close(); return; } out += JSON.parse(e.data).delta; };
es.onerror = () => es.close();              // 不关会无限重连

// POST：EventSource 不支持，用 fetch + ReadableStream 手动拆帧
const resp = await fetch('/chat/stream', { method: 'POST', body: JSON.stringify({ message }) });
const reader = resp.body.getReader();       // 按 \n\n 拆帧，去掉 "data: " 前缀再 JSON.parse
```

一句话：**EventSource 只认 GET，所以 GET/POST 双入口共用一个生成器——帧格式只写一处，换客户端不换协议。**

## 5. 流式"卡住后全量弹出"和"整个500"分别怎么修？`StreamingResponse` 到底做了什么？

| 现象 | 根因 | 修法 |
|---|---|---|
| 浏览器一直收不到 / 终端一次性出现 | 缺 `\n\n`；或终端 `curl` 自己缓冲 | 严格拼双换行；`curl -N` |
| 流式"卡几秒 → 全量弹出" | Nginx 等代理缓冲 | 响应头 `X-Accel-Buffering: no`（配合 `Cache-Control: no-cache`，即 `SSE_HEADERS`） |
| 上游一抛错整个响应 500 | 生成器没兜异常 | `try/except` 里 `yield f"data: {json.dumps({'error': ...})}\n\n"` 优雅收尾 |
| 客户端断开后上游还挂着 | 没释放流 | `finally: await stream.close()`（客户端断开也会走到） |
| `chunk.choices[0]` → `IndexError` | 收尾 chunk 没有 choices | `if not chunk.choices: continue` |

`StreamingResponse` 只做三件事：发响应头（`Transfer-Encoding: chunked` + `text/event-stream`）、**边迭代生成器边把每个 yield 的字符串刷给客户端**、客户端断开时对生成器调 `aclose()`。它不关心内容是不是 SSE——**SSE 语义全靠生成器里手工拼的字符串**；同理，路由函数不能直接是 `async def` 生成器，要**同步返回** `StreamingResponse(gen(), ...)` 这个对象，让 Starlette 在响应阶段去迭代它。

一句话：**格式靠手拼、搬运靠 StreamingResponse、防缓冲靠响应头、防泄漏靠 finally close——四个职责各归各位，流式才稳。**
