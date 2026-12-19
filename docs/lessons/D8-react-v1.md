# D8 · 手写 ReAct 第一版（W1 周六，4h）

- 日期：12/19 周六
- 用时：4h
- 改动：`src/tools/builtin.py`、`src/tools/registry.py`、`src/agents/react.py`、`src/notebooks/0w-20261219/*`
- 前置：D6 完成（手写 Tool Calls）、D7 完成（pytest 能跑）

## Why（只读）

一个 Agent 的核心就一个 while 循环：

```
想（调模型）→ 做（执行工具）→ 看结果 → 再想 → … → 够了就回答
```

这就是 ReAct（Reason + Act）。你昨天手写的 Tool Calls 循环，本质已经是它了；今天只是把它抽成一个独立的 `run()`，加上步骤上限、trace 记录、系统提示，然后拿真实任务跑一遍。

**为什么要手写**：面试问"ReAct 原理"，能写出循环的人，比说"用过 LangGraph"的人高一个层次。而且明天用框架时，你能一眼看出框架帮你做了什么。

## What（只读）

1. **Agent loop 的 5 个要素**：system prompt、messages 历史、tools、工具执行器、最大步数。
2. **什么时候退出**：模型返回的 message 没有 `tool_calls` → 它认为可以回答了，此时退出并返回 `content`。
3. **`max_steps` 为什么必须有**：模型可能反复调同一个工具、或永远不给最终答案；没有上限就是死循环 + 烧钱。
4. **trace**：每一步的"调了什么工具、参数、结果"记录下来——这是调试 Agent 和面试演示的核心素材。
5. **工具失败不是异常**：把错误字符串回填给模型，让它决定重试或解释。

## How

### S1（30 分钟）先在纸上画循环

在 `docs/architecture/react-loop.md` 里画成 ASCII（手画拍照也行）：

```
user task
   │
   ▼
┌─────────────────────────────┐
│ call LLM(messages, tools)   │
└─────────────┬───────────────┘
              │
        tool_calls?
        ╱          ╲
      否            是
      │              │
   返回 content   逐个执行 run_tool
                     │
                  把 tool 结果 append 回 messages
                     │
                  回到 call LLM（step + 1，超 MAX_STEPS 退出）
```

**S1 判据**：能不看图说出"两个退出条件"（没有 tool_calls / 超过最大步数）。

### S2（45 分钟）给注册表加计算器工具

`src/tools/builtin.py` 追加：

```python
def calculator(expression: str) -> str:
    allowed = set("0123456789+-*/(). ")
    if not set(expression) <= allowed:
        return "错误：表达式只允许数字和 + - * / ( )"
    return str(eval(expression, {"__builtins__": {}}, {}))
```

`src/tools/registry.py`：

- import 加 `calculator`
- `TOOLS` 列表追加一个函数定义：

```python
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式。需要做算术运算时调用，参数是纯数字表达式。",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "例如：(37*89+12)/5",
                    }
                },
                "required": ["expression"],
            },
        },
    },
```

- `_HANDLERS` 改成：

```python
_HANDLERS = {"get_weather": get_weather, "calculator": calculator}
```

验证执行器：

```bash
uv run python -c "from src.tools.registry import run_tool; print(run_tool('calculator', '{\"expression\": \"(37*89+12)/5\"}'))"
# 661.0
```

**S2 判据**：`run_tool` 对未知工具、参数缺字段、非法字符都返回字符串而不是抛异常。

### S3（90 分钟）写 `src/agents/react.py`（先自己补全 TODO）

```python
import logging

from src.config import settings
from src.llm import client
from src.tools.registry import TOOLS, run_tool

logger = logging.getLogger("agent_lab")

SYSTEM_PROMPT = (
    "你是一个会使用工具的助手。需要工具时先调用工具，拿到工具结果后再回答；"
    "不要凭空猜测只有工具才能提供的数据。"
)

MAX_STEPS = 6


async def run(task: str, verbose: bool = True) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    trace = []

    for step in range(1, MAX_STEPS + 1):
        # TODO 1: 调模型，带 tools=TOOLS
        # TODO 2: 取 assistant message，并原样 append 到 messages
        # TODO 3: 没有 tool_calls → 返回 content（verbose 时打印）
        # TODO 4: 有 tool_calls → 逐个 run_tool，append tool 消息，trace 记录
        ...

    # TODO 5: 超过最大步数返回什么
```

**运行脚本** `src/notebooks/0w-20261219/run_react.py`：

```python
import asyncio

from src.agents.react import run


async def main():
    print(await run("计算 (37*89+12)/5", verbose=True))


asyncio.run(main())
```

```bash
PYTHONPATH=. uv run python src/notebooks/0w-20261219/run_react.py
```

**预期**（最终回答的措辞每次可能不同，重点看 trace）：

```
[step 1] call calculator({"expression": "(37*89+12)/5"}) -> 661.0
[step 2] 最终回答
661.0
```

> 模型可能答 `661`、`661.0`，也可能附上"计算过程"、Markdown 加粗，甚至自加一行署名——这些都是 `msg.content` 的内容，不是循环出错。判据是：step 1 调用了 `calculator` 并拿到 661.0，step 2 有最终回答且数值正确。想让它只给数字，就在 `SYSTEM_PROMPT` 里加"最后只输出最终答案，不要解释、不要 Markdown、不要署名"。

> 参考实现放在本节末尾，**先自己写 30 分钟再看**。

### S4（30 分钟）看 trace，理解每一步

让 `run` 在 `verbose=False` 时也把 trace 存下来。两种做法任选：

- 简单：`run` 直接 `return` 前 `logger.info("trace=%s", trace)`，或在函数里返回 `(reply, trace)`
- 推荐：给模块加一个 `last_trace: list`（后面接口要展示"思考过程"会用到）

**S4 判据**：你能对着 trace 说出"第 1 步模型为什么选 calculator，而不是直接给答案"。

**S4 参考实现（`last_trace` 方案）**

模块顶部加一个全局变量：

```python
last_trace: list[dict] = []
```

`run` 里加了 `global`，并在建好本地 `trace` 之后把全局变量指向它：

```python
async def run(task: str, verbose: bool = True) -> str:
    global last_trace
    messages = [...]
    trace = []
    last_trace = trace      # 之后 trace.append 的内容，外部都能看到
```

测试：

```python
import asyncio

import src.agents.react as react


async def main():
    reply = await react.run("计算 (37*89+12)/5", verbose=False)
    print("reply:", reply)
    for row in react.last_trace:
        print(row)


asyncio.run(main())
```

**预期**：

```
reply: 661
{'step': 1, 'tool': 'calculator', 'args': '{"expression": "(37*89+12)/5"}', 'result': '661.0'}
```

注意要写 `react.last_trace`，不要 `from src.agents.react import last_trace`：`run` 会把模块里的 `last_trace` **重新绑定**到一个新列表，`from ... import` 拿到的是旧列表。

> 并发提醒：全局 `last_trace` 只适合单人本地调试；同一进程同时跑两个 `run()` 会互相覆盖。后面接接口时改成每次调用传一个 `trace_out` 列表，或把结果作为返回值。

### S5（30 分钟）提交

```bash
git add -A
git commit -m "D8: hand-written ReAct loop"
```

---

## 参考实现（卡住 30 分钟后再看）

```python
    for step in range(1, MAX_STEPS + 1):
        resp = await client.chat.completions.create(
            model=settings.model,
            messages=messages,
            tools=TOOLS,
            temperature=0,
            extra_body={"thinking": {"type": "disabled"}},
        )
        msg = resp.choices[0].message
        messages.append(msg)
        if not msg.tool_calls:
            if verbose:
                print(f"[step {step}] 最终回答")
            return msg.content or ""
        for call in msg.tool_calls:
            result = run_tool(call.function.name, call.function.arguments)
            trace.append({
                "step": step,
                "tool": call.function.name,
                "args": call.function.arguments,
                "result": result,
            })
            if verbose:
                print(f"[step {step}] call {call.function.name}({call.function.arguments}) -> {result}")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    return f"达到最大步数 {MAX_STEPS} 仍未完成，请缩小任务。"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.api.main; print('ok')"
uv run pytest -q
PYTHONPATH=. uv run python src/notebooks/0w-20261219/run_react.py
```

## Done

- [ ] 纸上/文档里有循环图，能说出两个退出条件
- [ ] `calculator` 工具可用，非法字符返回错误字符串而不是抛异常
- [ ] `react.py` 的循环能完成"模型 → 工具 → 模型 → 回答"
- [ ] 看到 `[step 1] call calculator` 和 `[step 2] 最终回答`
- [ ] trace 有记录（step / tool / args / result）
- [ ] 有 `MAX_STEPS` 上限
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| 模型直接给答案，不调工具 | 工具 description 要写"什么时候该用"；system prompt 强调"需要计算就调 calculator"；temperature=0 |
| `msg.tool_calls` 是 None 但回答不对 | 正常——模型选择直接答。加"请用工具计算"的提示，或换更明确的描述 |
| 循环到 MAX_STEPS 还没答 | 看 trace：是不是参数错导致工具反复返回错误；把错误回喂模型后要求它修正 |
| 最终回答多出"计算过程"、Markdown 或署名 | 这是模型生成的 `msg.content`，不是循环或工具的输出 | 正常；要约束就在 `SYSTEM_PROMPT` 里明确"只输出最终答案，不要解释/署名" |
| 数学算错 | 检查 `eval` 结果；表达式里有中文/符号会返回错误字符串 |
| 数学工具安全隐患 | 这里只允许数字和四则运算字符；生产环境不要用 `eval`，用 AST 解析或安全计算库 |
| `ModuleNotFoundError: src` | 用 `PYTHONPATH=.` 运行脚本，或在仓库根目录用 `uv run` |
