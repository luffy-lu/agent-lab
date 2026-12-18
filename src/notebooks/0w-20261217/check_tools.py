import asyncio

from src.api.main import chat_with_tools


async def main():
    for q in [
        "北京今天天气怎么样？",          # 会调工具
        "北京和上海今天天气怎么样？",    # 可能一次返回两个 tool_calls
        "1+1等于几？",                  # 不调工具，直接回答
    ]:
        print("Q:", q)
        print("A:", await chat_with_tools(q, verbose=True))
        print("-" * 40)


asyncio.run(main())
