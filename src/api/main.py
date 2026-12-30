import json
import asyncio
import time
import logging
from src.llm import client
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from openai import OpenAI, AsyncOpenAI
from src.config import settings
from fastapi.responses import StreamingResponse
from src.tools.registry import TOOLS, run_tool
from src.api.rag_routes import router as rag_router

logger = logging.getLogger("agent_lab")

app = FastAPI(title="agent-lab")
app.include_router(rag_router)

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
# client = AsyncOpenAI(
#     api_key=settings.api_key.get_secret_value(),
#     base_url=settings.base_url,
#     timeout=settings.timeout,
# )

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

# @app.post("/batch1")
# async def batch(req: BatchRequest):
#     t0 = time.perf_counter()
#     results = []
#     for p in req.prompts:
#         try:
#             results.append(await _ask(p))
#         except Exception as e:
#             results.append({"error": str(e)})
#     return {"elapsed_seconds": round(time.perf_counter() - t0, 2), "results": results}

@app.get("/block")
async def block():
    time.sleep(2)          # 同步阻塞：卡住整个事件循环
    return {"mode": "block"}


@app.get("/nonblock")
async def nonblock():
    await asyncio.sleep(2) # 异步等待：让出事件循环
    return {"mode": "nonblock"}


class ResumeInfo(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    skills: list[str] = Field(default_factory=list)
    years: int = Field(..., ge=0, le=60)


class ExtractRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)


EXTRACT_SYSTEM = (
    "你是信息抽取器。只输出一个 JSON 对象，不要解释，不要 markdown 代码块。"
    "字段：name（字符串）、skills（字符串数组）、years（整数，工作年限）。"
)


async def extract_resume(text: str) -> ResumeInfo:
    messages = [
        {"role": "system", "content": EXTRACT_SYSTEM},
        {"role": "user", "content": text},
    ]
    for attempt in range(2):               # 0 = 首次，1 = 重试一次
        resp = await client.chat.completions.create(
            model=settings.model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0,
            extra_body={"thinking": {"type": "disabled"}},
        )
        content = resp.choices[0].message.content or ""
        try:
            return ResumeInfo.model_validate(json.loads(content))
        except (json.JSONDecodeError, ValidationError) as e:
            logger.warning("extract 第 %d 次输出不合法: %s", attempt + 1, e)
            if attempt == 1:
                raise HTTPException(status_code=502, detail=f"模型两次输出都不合法: {e}")
            messages.append({"role": "assistant", "content": content})
            messages.append({
                "role": "user",
                "content": f"你刚才的输出不合法：{e}。请只输出符合要求的 JSON。",
            })
    raise HTTPException(status_code=500, detail="unreachable")


@app.post("/extract", response_model=ResumeInfo)
async def extract(req: ExtractRequest):
    return await extract_resume(req.text)


async def chat_with_tools(message: str, max_steps: int = 4, verbose: bool = True) -> str:
    messages = [{"role": "user", "content": message}]
    for step in range(1, max_steps + 1):
        resp = await client.chat.completions.create(
            model=settings.model,
            messages=messages,
            tools=TOOLS,
            temperature=0,
            extra_body={"thinking": {"type": "disabled"}},
        )
        msg = resp.choices[0].message
        messages.append(msg)
        if verbose:
            print(f"[step {step}] content={msg.content!r}")
        if not msg.tool_calls:
            return msg.content or ""
        for call in msg.tool_calls:
            if verbose:
                print(f"[step {step}] call {call.function.name}({call.function.arguments})")
            result = run_tool(call.function.name, call.function.arguments)
            print(result)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
    return "超过最大步数，仍未得到最终回答"


@app.post("/chat/tools", response_model=ChatResponse)
async def chat_tools(req: ChatRequest):
    return ChatResponse(reply=await chat_with_tools(req.message))
