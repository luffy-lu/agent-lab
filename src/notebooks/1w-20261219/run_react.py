import asyncio

import src.agents.react as react


async def main():
    reply = await react.run("计算 (37*89+12)/5", verbose=False)
    print("reply:", reply)
    for row in react.last_trace:
        print(row)


asyncio.run(main())