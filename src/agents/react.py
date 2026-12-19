import logging

from src.config import settings
from src.llm import client
from src.tools.registry import TOOLS, run_tool

logger = logging.getLogger("agent_lab")
last_trace: list[dict] = []

SYSTEM_PROMPT = (
    "你是一个会使用工具的助手。需要工具时先调用工具，拿到工具结果后再回答；"
    "不要凭空猜测只有工具才能提供的数据。"
)

MAX_STEPS = 6


async def run(task: str, verbose: bool = True) -> str:
    global last_trace
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    trace = []
    last_trace = trace

    for step in range(1, MAX_STEPS + 1):
        # TODO 1: 调模型，带 tools=TOOLS
        resp = await client.chat.completions.create(
            model=settings.model,
            messages=messages,
            tools=TOOLS,
            temperature=0,
            extra_body={"thinking":{"type":"disabled"}}
        )
        # TODO 2: 取 assistant message，并原样 append 到 messages
        msg = resp.choices[0].message
        messages.append(msg)
        # TODO 3: 没有 tool_calls → 返回 content（verbose 时打印）
        if not msg.tool_calls:
            if verbose:
                print(f"[step{step}] 最终回答")
            return msg.content or ""
        # TODO 4: 有 tool_calls → 逐个 run_tool，append tool 消息，trace 记录
        for call in msg.tool_calls:
            result = run_tool(call.function.name, call.function.arguments)
            trace.append({
                "step":step,
                "tool":call.function.name,
                "args":call.function.arguments,
                "result":result,
            })
            if verbose:
                print(f"[step {step}] call {call.function.name}({call.function.arguments}) -> {result}")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
    # TODO 5: 超过最大步数返回什么
    return f"达到最大步数 {MAX_STEPS} 仍未完成，请缩小任务。"