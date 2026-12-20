import asyncio

from src.config import settings
from src.llm import client
from src.tools.registry import TOOLS, run_tool


async def main():
    messages = [{"role": "user", "content": "北京今天天气怎么样？"}]

    resp = await client.chat.completions.create(
        model=settings.model,
        messages=messages,
        tools=TOOLS,
        temperature=0,
        extra_body={"thinking": {"type": "disabled"}},
    )
    msg = resp.choices[0].message
    messages.append(msg)
    for call in msg.tool_calls or []:
        args = call.function.arguments
        result = run_tool(call.function.name, args)
        print("执行:", call.function.name, args, "->", result)
        messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    resp2 = await client.chat.completions.create(
        model=settings.model,
        messages=messages,
        tools=TOOLS,
        temperature=0,
        extra_body={"thinking":{"type": "disabled"}},
    )
    print("最终回答:", resp2.choices[0].message.content)


asyncio.run(main())