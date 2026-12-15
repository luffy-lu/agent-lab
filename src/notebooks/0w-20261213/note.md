# SSE 骨架逐层拆解

```
DeepSeek 流式响应  →  async for chunk  →  yield "data: ...\n\n"  →  StreamingResponse  →  浏览器 EventSource/fetch
   (HTTP chunk)         (SDK 解包)          (SSE 帧格式化)         (HTTP chunked 转发)       (逐帧 onmessage)
```

## 1. 为什么路由里要包一层 `gen()`

FastAPI 的路由函数**不能直接是 `async def` 生成器**——`async def chat_stream(...): yield ...` 会被 FastAPI 当成普通函数执行并尝试序列化返回值。正确姿势是：

- 路由函数**同步返回**一个 `StreamingResponse` 对象
- 把生成器作为参数**传进去**，由 Starlette 在响应阶段异步迭代它

```python
async def gen():           # 真正的生产者
    yield ...

return StreamingResponse(gen(), ...)   # 路由快速返回，流式发生在响应阶段
```

这就是"骨架"里内外两层函数的原因。

## 2. `StreamingResponse` 做了什么

Starlette 的 `StreamingResponse` 做三件事：

1. 发送响应头（`Transfer-Encoding: chunked`、`Content-Type: text/event-stream`）
2. **边迭代 `gen()` 边把每个 yield 的字符串刷给客户端**，不攒全量
3. 客户端断开时对生成器调用 `aclose()`（触发 `GeneratorExit`，可在此清理上游连接）

它不关心内容是 SSE 还是别的——**SSE 语义全靠你自己拼的字符串**。

## 3. `media_type="text/event-stream"`

这是 SSE 的 MIME 类型，告诉浏览器这是事件流。**但它只是标签，不负责格式**——真正让浏览器/`EventSource` 认得出的是 payload 里的 `data: ...\n\n`。

实际生产中还需要配合响应头（示例骨架里省略了）：

```python
headers={
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",   # 关键：绕过 Nginx 缓冲，否则流式变成"卡几秒后全量弹出"
}
```

## 4. `async for chunk in stream` —— 上游流

`client.chat.completions.create(..., stream=True)` 返回一个**异步可迭代对象**，每次 `async for` 得到一个 `ChatCompletionChunk`。它不是"一次拿一个字"，而是按 LLM 推理的 token 分批（一个 chunk 可能含 1 个或多个 token，也可能是空 delta）。

## 5. `delta = chunk.choices[0].delta.content` 与空值判断

```python
if delta:          # 跳过 None / ""
    yield ...
```

第一个 chunk 通常只有 `role: "assistant"`（`content=None`），最后一个 chunk 只有 `finish_reason`。**这些非内容帧必须过滤**，否则前端会收到一堆空 `data: {"delta": null}`。

用 `if delta:` 同时挡掉了 `None` 和 `""`，是最简洁的写法。

## 6. SSE 帧格式：两个必须记住的字符

```
data: {"delta": "你"}\n\n
```

- **`data: ` 前缀**（冒号后有空格）——SSE 协议规定的字段名
- **`\n\n` 双换行**——帧分隔符，**缺一个都会导致浏览器把多条消息合并或解析失败**

`json.dumps(..., ensure_ascii=False)` 的作用：中文不转义成 `\u4f60`，payload 可读且体积小。

## 7. `data: [DONE]\n\n` —— 结束标记

这是 **OpenAI 兼容流**的约定（DeepSeek 沿用），不是 SSE 标准。`EventSource` 本身不会因为收到 `[DONE]` 就关闭连接——**需要前端显式 `eventSource.close()`**，否则连接会被服务端主动关闭后才断。作为骨架，这个标记让前端有个明确的"结束信号"可以监听。

## 8. 最容易踩的四个坑

| 坑 | 现象 | 修法 |
|---|---|---|
| 缺 `\n\n` | 浏览器一直收不到消息 | 严格拼 `\n\n` |
| 缺 `X-Accel-Buffering: no` | 流式"卡住→全量弹出" | 加响应头 |
| 未处理上游异常 | 生成器抛错 → 整个响应 500 而非优雅收尾 | `try/except` 在 `gen()` 内 `yield {"error": ...}` |
| 未处理客户端断开 | 上游连接泄漏、白烧 token | `finally` 或响应 `background` 里 `await stream.close()` |

## 9. 一个更稳的增强版骨架

```python
async def gen():
    stream = None
    try:
        stream = await client.chat.completions.create(..., stream=True)
        async for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
    except Exception as e:
        yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
    finally:
        if stream is not None:
            await stream.close()      # 客户端断开也会走到这里
```

**关键新增**：`finally + stream.close()` 保证无论正常结束还是客户端取消，上游 DeepSeek 连接都被释放。

## 10. 前端怎么接

```js
// EventSource 只支持 GET，POST 要用 fetch + ReadableStream
const resp = await fetch("/chat/stream", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ message: "你好" }),
});
const reader = resp.body.getReader();
const decoder = new TextDecoder();
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  // 按 \n\n 拆帧，去掉 "data: " 前缀后 JSON.parse
}
```

这就是整条链路：**LLM chunk → SSE 帧 → HTTP chunked → 前端手动拆帧**。骨架精简到极致，但每一行都承担不可省略的职责。