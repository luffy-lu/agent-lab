import json
import os

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from openai import OpenAI, AsyncOpenAI
from src.config import settings
from fastapi.responses import StreamingResponse

app = FastAPI(title="agent-lab")

class EchoMeta(BaseModel):
    """嵌套模型：验证 / 序列化会递归到这一层"""
    source: str = Field(default="web", min_length=1, max_length=32)
    tags: list[str] = Field(default_factory=list)


class EchoRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=200)
    meta: EchoMeta | None = None

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.text, "meta": req.meta}

app.mount("/static", StaticFiles(directory="static"), name="static")
# SecretStr 不能直接传给 OpenAI SDK：str(SecretStr) 是 "**********"
client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
)

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="用户问题")

class ChatResponse(BaseModel):
    reply: str

@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    try:
        resp = await client.chat.completions.create(
            model=settings.model,
            messages=[{"role": "user", "content": req.message}],
            # 思考模式默认开启，学 ReAct 阶段先关掉，输出更短更可控
            extra_body={"thinking": {"type": "disabled"}},
            temperature=settings.temperature
        )
        return ChatResponse(reply=resp.choices[0].message.content)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


async def _stream_chat(message: str):
    """SSE 生成器，GET / POST 两个入口共用"""
    stream = None
    try:
        stream = await client.chat.completions.create(
            model=settings.model,
            messages=[{"role": "user", "content": message}],
            stream=True,
            extra_body={"thinking": {"type": "disabled"}},
            temperature=settings.temperature
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content
            if delta:
                yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
    except Exception as e:
        yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
    finally:
        if stream is not None:
            await stream.close()      # 客户端断开也会走到这里


SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    return StreamingResponse(_stream_chat(req.message), media_type="text/event-stream", headers=SSE_HEADERS)


@app.get("/chat/stream")
async def chat_stream_get(q: str):
    """给浏览器 EventSource 用：它只支持 GET"""
    return StreamingResponse(_stream_chat(q), media_type="text/event-stream", headers=SSE_HEADERS)
