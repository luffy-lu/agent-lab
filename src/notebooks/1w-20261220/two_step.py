import asyncio

from src.agents.react import run


async def main():
    print(await run("查一下北京今天的天气，并根据天气给我推荐一个活动", verbose=True))


asyncio.run(main())