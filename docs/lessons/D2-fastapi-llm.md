# D2 · FastAPI 打通到模型（W0 周日，4h）

- 日期：12/13 周日
- 用时：4h
- 改动：`src/llm.py`、`src/api/main.py`、`static/chat.html`
- 前置：D1 完成（`uv` 能用、`.env` 有 Key）

## Why（只读）

后面所有 Agent 能力，最终都要通过一个 HTTP 接口暴露出去。今天要打通的最小闭环是：

```
浏览器 → FastAPI → DeepSeek → 流式返回 → 浏览器
```

这个闭环通了，后面无非是往中间塞 RAG、工具、Agent。今天最重要的是理解 **SSE（Server-Sent Events）**：服务端把结果切成小块，一小块一小块推给浏览器，所以用户能看到"打字效果"。

## What（只读）

1. **FastAPI 三件套**：路由（`@app.get`/`@app.post`）、请求模型（`BaseModel`）、自动文档（`/docs`）。
2. **OpenAI 兼容协议**：`client.chat.completions.create(model, messages, ...)`；DeepSeek 完全兼容这个协议。
3. **模型名**：现在用 `deepseek-flash`（旧名 `deepseek-chat` 已在 2026-07-24 弃用）。
4. **思考模式**：默认开启。学 ReAct 阶段先用 `extra_body={"thinking": {"type": "disabled"}}` 关掉，输出更短、更好调。
5. **SSE 格式**：每条消息是 `data: <内容>\n\n`；约定用 `data: [DONE]` 表示结束。
6. **EventSource 只能发 GET**，所以流式接口要准备一个 GET 版本给浏览器用。

## How

### S1（15 分钟）建 `src/llm.py`，把模型客户端封装起来

写 `src/llm.py`：

```python
import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
)
```

**预期**：`uv run python -c "from src.llm import client; print(type(client))"` 输出 `OpenAI` 类型。

> 这一步故意用了简陋的 `os.getenv`，D3 会换成 `pydantic-settings`。先跑通，再重构。

### S2（60 分钟）FastAPI 最小应用

写 `src/api/main.py`：

```python
from fastapi import FastAPI
from pydantic import BaseModel

from src.llm import client

app = FastAPI(title="agent-lab")

class EchoRequest(BaseModel):
    text: str

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.text}
```

启动：

```bash
cd ~/ai/agent-lab
uv run uvicorn src.api.main:app --reload --port 8000
```

打开 `http://127.0.0.1:8000/docs`，能看到 `/health` 和 `/echo`，点 Try it out 试一下。

**预期**：

```bash
curl -s http://127.0.0.1:8000/health                     # {"status":"ok"}
curl -s -X POST http://127.0.0.1:8000/echo \
  -H 'Content-Type: application/json' -d '{"text":"hi"}' # {"echo":"hi"}
```

### S3（60 分钟）`/chat`（非流式）与 `/chat/stream`（SSE）

在 `main.py` 里继续加：

```python
import json

from fastapi.responses import StreamingResponse

class ChatRequest(BaseModel):
    message: str

class ChatResponse(BaseModel):
    reply: str

@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    resp = client.chat.completions.create(
        model="deepseek-flash",
        messages=[{"role": "user", "content": req.message}],
        extra_body={"thinking": {"type": "disabled"}},
    )
    return ChatResponse(reply=resp.choices[0].message.content)


def _stream_chat(message: str):
    stream = client.chat.completions.create(
        model="deepseek-flash",
        messages=[{"role": "user", "content": message}],
        stream=True,
        extra_body={"thinking": {"type": "disabled"}},
    )
    for chunk in stream:
        if not chunk.choices:            # 收尾 chunk 可能没有 choices
            continue
        delta = chunk.choices[0].delta.content
        if delta:
            yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"


@app.post("/chat/stream")
def chat_stream(req: ChatRequest):
    return StreamingResponse(_stream_chat(req.message), media_type="text/event-stream")
```

**预期**（服务已启动）：

```bash
curl -s -X POST http://127.0.0.1:8000/chat \
  -H 'Content-Type: application/json' -d '{"message":"只回复两个字：收到"}'
# {"reply":"收到"}

curl -s -N -X POST http://127.0.0.1:8000/chat/stream \
  -H 'Content-Type: application/json' -d '{"message":"用一句话介绍 FastAPI"}'
# 一行一行地出现 data: {"delta": "..."}，最后 data: [DONE]
```

> 说明：这一步用的是**同步** client + 同步生成器。FastAPI 会把同步生成器放到线程池里跑，所以不阻塞服务。D4 会把它改成真正的 async。

### S4（60 分钟）GET 版本 + 浏览器测试页

因为 `EventSource` 只能 GET，加一个 GET 入口（复用同一个 `_stream_chat`）：

```python
@app.get("/chat/stream")
def chat_stream_get(q: str):
    return StreamingResponse(_stream_chat(q), media_type="text/event-stream")
```

同时挂载静态目录（**要确保 `static/` 目录存在，否则 app 起不来**）：

```python
from fastapi.staticfiles import StaticFiles

app.mount("/static", StaticFiles(directory="static"), name="static")
```

写 `static/chat.html`：

```html
<!doctype html>
<meta charset="utf-8">
<title>EventSource 测试</title>
<h3>EventSource 流式测试</h3>
<input id="q" size="50" value="用一句话介绍 FastAPI">
<button onclick="go()">发送</button>
<pre id="out" style="border:1px solid #ddd;padding:12px;min-height:120px;white-space:pre-wrap"></pre>
<script>
let es;
function go() {
  const out = document.getElementById('out');
  out.textContent = '';
  if (es) es.close();
  es = new EventSource('/chat/stream?q=' + encodeURIComponent(document.getElementById('q').value));
  es.onmessage = e => {
    if (e.data === '[DONE]') { es.close(); return; }
    const d = JSON.parse(e.data);
    out.textContent += d.delta;
  };
  es.onerror = () => es.close();
}
</script>
```

打开 `http://127.0.0.1:8000/static/chat.html`，点发送，看到字一个个出来。

**预期**：浏览器里出现打字效果；`EventSource` 不会无限重连（因为收到 `[DONE]` 后我们手动 close 了）。

### S5（30 分钟）收尾

```bash
git add -A
git commit -m "D2: FastAPI + DeepSeek 流式接口"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.api.main; print('ok')"
curl -s http://127.0.0.1:8000/health
curl -s -X POST http://127.0.0.1:8000/chat -H 'Content-Type: application/json' -d '{"message":"只回复：收到"}'
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/static/chat.html
```

期望：`ok`、`{"status":"ok"}`、`{"reply":...}`、`200`。

## Done

- [ ] `/health`、`/echo`、`/docs` 可用
- [ ] `/chat` 返回模型回复
- [ ] `/chat/stream`（POST）`curl` 能逐行看到 `data:`，最后是 `[DONE]`
- [ ] 浏览器测试页能看打字效果
- [ ] 能说清 `StreamingResponse` 和 `media_type="text/event-stream"` 各自做什么
- [ ] 能说清为什么 `EventSource` 只能 GET
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `OpenAIError: The api_key client option must be set` | `.env` 没被加载或没填 Key；确认在仓库根目录启动 |
| 报模型名不存在 | 用 `deepseek-flash`；`deepseek-chat` 已弃用 |
| `data:` 一直不来，最后一次性出现 | 确认 `stream=True`；确认用的是流式接口；终端的 `curl` 要加 `-N` |
| `chunk.choices[0]` 报 `IndexError` | 加 `if not chunk.choices: continue` |
| 页面 404 | `static/` 目录不存在或文件名不是 `chat.html`；StaticFiles 在 import 时会检查目录 |
| 页面不更新 | 浏览器缓存；强刷；确认 `[DONE]` 那行真的到了（收到才 close） |
| `EventSource` 报错后不断重连 | 检查 `onerror` 里有没有 `close()` |
| 同时在子目录里跑了 `uv init` | 删掉子目录的 `pyproject.toml` 和 `src/<子包>/`，只留根目录一套 |
