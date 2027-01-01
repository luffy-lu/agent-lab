# D2 复习：FastAPI 打通 DeepSeek（非流式 + SSE）

## 一、今天打通的最小闭环

**浏览器 → FastAPI → DeepSeek → 流式返回 → 浏览器**——这个闭环通了，后面无非是往中间塞 RAG、工具、Agent。今天的主角是 **SSE（Server-Sent Events）**：服务端把结果切成小块一小块推给浏览器，用户看到"打字效果"。

| 三件套 | 写法 | 作用 |
| --- | --- | --- |
| 路由 | `@app.get` / `@app.post` | 声明端点；`uv run uvicorn src.api.main:app --reload --port 8000` 启动 |
| 请求模型 | `class ChatRequest(BaseModel)` | Pydantic 校验入参（`message: str = Field(..., min_length=1, max_length=2000)`），非法请求挡在业务前 |
| 自动文档 | 打开 `/docs` | Swagger UI，点 Try it out 就能试 `/health`、`/echo`、`/chat` |

模型侧：`src/llm.py` 用 OpenAI SDK 连 DeepSeek（`base_url` + `.env` 里的 Key），模型名 **`deepseek-flash`**（旧名 `deepseek-chat` 已于 2026-07-24 弃用）；思考模式默认开启，学 ReAct 阶段统一用 `extra_body={"thinking": {"type": "disabled"}}` 关掉，输出更短更可控。

## 二、非流式 `/chat`：一问一答

```python
@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    resp = await client.chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": req.message}],
        extra_body={"thinking": {"type": "disabled"}},
    )
    return ChatResponse(reply=resp.choices[0].message.content)
    # 当前仓库版还套了 try/except，异常统一 raise HTTPException(500, str(e))
```

要点：入参 `ChatRequest`、出参 `ChatResponse{reply}`，`response_model` 让 OpenAPI 文档和响应序列化都按 schema 走；整个回复攒完才返回——**没有打字效果，用户要等全量**。这就是它和 `/chat/stream` 的本质区别。

## 三、流式 `/chat/stream`：`_stream_chat` 生成器

```python
async def _stream_chat(message: str):
    """SSE 生成器，GET / POST 两个入口共用"""
    stream = None
    try:
        stream = await client.chat.completions.create(
            model=settings.model,
            messages=[{"role": "user", "content": message}],
            stream=True,                                  # 关键：返回异步可迭代对象
            extra_body={"thinking": {"type": "disabled"}},
        )
        async for chunk in stream:
            if not chunk.choices:                         # 收尾 chunk 可能没有 choices
                continue
            delta = chunk.choices[0].delta.content
            if delta:                                     # 跳过 None / ""
                yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
    except Exception as e:
        yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
    finally:
        if stream is not None:
            await stream.close()                          # 客户端断开也走到这里
```

四道过滤/收尾，每道都有对应的真实报错：

| 语句 | 挡住什么 | 缺了会怎样 |
| --- | --- | --- |
| `if not chunk.choices: continue` | 收尾 chunk 无 choices | `chunk.choices[0]` → `IndexError` |
| `if delta:` | 首帧只有 `role`（`content=None`）、空串 | 前端收到一堆 `data: {"delta": null}` |
| `yield "data: [DONE]\n\n"` | 给前端明确结束信号 | 前端不知道何时收尾 |
| `finally: await stream.close()` | 客户端断开 / 异常 | 上游连接泄漏、白烧 token |

路由侧把生成器**传给** `StreamingResponse`：`return StreamingResponse(_stream_chat(req.message), media_type="text/event-stream", headers=SSE_HEADERS)`，其中 `SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}`（防代理缓冲）。

`StreamingResponse` 干三件事：发响应头（`Transfer-Encoding: chunked` + `Content-Type: text/event-stream`）、边迭代边刷给客户端（不攒全量）、客户端断开时对生成器调 `aclose()`。它**不关心内容是不是 SSE**——帧语义全靠上面手工拼的字符串。

## 四、SSE 帧格式：两个必须记住的字符

```text
data: {"delta": "你"}\n\n
 ↑冒号后有空格      ↑双换行是帧分隔符
```

- **`data: ` 前缀（冒号后有空格）+ `\n\n` 双换行**：SSE 规定的字段名与帧分隔符——缺任何一个，浏览器都会把多条消息合并或直接解析失败；
- `json.dumps(..., ensure_ascii=False)`：中文保持原样、不转成 ASCII 转义（默认 `ensure_ascii=True` 会把每个汉字转成 6 字符的转义序列），可读且体积小；
- `media_type="text/event-stream"` 只是**标签**，告诉浏览器这是事件流——真正让 `EventSource` 认得出的是 payload 里的 `data: ...\n\n`；
- `data: [DONE]` 是 **OpenAI 兼容流的约定**（DeepSeek 沿用），**不是 SSE 标准**，`EventSource` 不会因它自动关闭，前端要显式 `eventSource.close()`。

## 五、EventSource 只能 GET → 两个入口共用一个生成器

GET 版路由（POST 版同理，入参换成 `ChatRequest`）：

```python
@app.get("/chat/stream")
async def chat_stream_get(q: str):   # 给浏览器 EventSource 用：它只支持 GET
    return StreamingResponse(_stream_chat(q), media_type="text/event-stream", headers=SSE_HEADERS)
```

| 客户端 | 方法 | 接法 |
| --- | --- | --- |
| 浏览器 `EventSource` | **只能 GET**（查询串带 `?q=`） | `es.onmessage` 收帧，`e.data === '[DONE]'` 时 `es.close()`，`onerror` 里也要 `close()` 防无限重连 |
| `curl` / 脚本 | POST 也行 | `curl -s -N ... /chat/stream -d '{"message":...}'`——**`-N` 关掉 curl 自己的缓冲**，否则攒满才输出 |
| 自定义前端 | POST 需要 body | `fetch` + `resp.body.getReader()` + `TextDecoder`，按 `\n\n` 拆帧、去掉 `data: ` 前缀再 `JSON.parse` |

两个入口（GET 收 `q`、POST 收 `ChatRequest`）**复用同一个 `_stream_chat`**——帧格式只写一处。测试页 `static/chat.html` 挂在 `/static`（`StaticFiles(directory="static")` 在 import 时检查目录，**目录不存在 app 直接起不来**）。

## 六、坑位速查（上面没覆盖的）

| 坑 | 现象 | 修法 |
| --- | --- | --- |
| 缺 `X-Accel-Buffering: no` | 流式"卡几秒→全量弹出"（Nginx 缓冲） | 加响应头 `SSE_HEADERS` |
| 终端 `data:` 一次性出现 | curl 自己在缓冲 | 加 `-N`；确认 `stream=True` |
| 页面 404 | `static/` 目录不存在或文件名不对 | 先建目录，StaticFiles import 时就检查 |
| `EventSource` 不断重连 | 出错后没关 | `onerror = () => es.close()` |
| 报 `ModuleNotFoundError: fastapi` | 命令没走虚拟环境 | 前面加 `uv run` |

一句话：**`/chat` 攒全量、`/chat/stream` 边生成边发——SSE 的全部协议就是 `data: ...\n\n` 这一行字符串，`StreamingResponse` 只负责搬运，GET/POST 两个入口靠共用 `_stream_chat` 保证帧格式只写一处。**
