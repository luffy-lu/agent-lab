# D6 · 手写 Tool Calls 全流程（W1 周四，2h）

- 日期：12/17 周四
- 用时：2h
- 改动：`src/tools/builtin.py`、`src/tools/registry.py`、`src/api/main.py`、`src/notebooks/0w-20261217/*`
- 前置：D5 完成

## Why（只读）

**模型不会执行任何代码。** 它只是输出一段 JSON，说"我想调用 get_weather，参数是 {"city":"北京"}"。真正去执行、把结果拿回来、再喂给模型的，是你写的这段代码。

这就是 Tool Calls（Function Calling）。理解它的唯一方式，就是不用框架手写一遍全流程。明天手写 ReAct，就是把今天这个循环再包一层；后面所有 Agent 框架，都是今天这 60 行代码的装修版。

## What（只读）

完整链路有 4 步：

```
① 发请求，带 tools schema
② 模型返回 message.tool_calls（数组，可能多个）
③ 你本地执行函数，组装 {"role":"tool","tool_call_id":...,"content":...}
④ 把 assistant 的原始 message + 所有工具结果一起发回去，拿最终回答
```

**必须记住的三条规则**

1. `assistant` 的那条消息**必须原样放回 messages**（包含 `tool_calls`），否则第二次请求会报 `tool_call_id` 找不到
2. 工具消息的 `tool_call_id` 必须等于 `call.id`
3. `call.function.arguments` 是 **JSON 字符串**，要 `json.loads`

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [DeepSeek Chat Completions 参数表](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) | `temperature` / `top_p` / `max_tokens` 各控什么？为什么 ReAct 场景 temperature 要低？ |
| 下午 | Hello-Agents 第 2 章下半 | LLM Agent 相比前两代，多出来的能力是什么？ |

## How

### S1（25 分钟）先让模型"开口要工具"

写 `src/tools/builtin.py`：

```python
WEATHER = {
    "北京": "晴，18°C",
    "上海": "多云，22°C",
    "深圳": "阵雨，26°C",
}


def get_weather(city: str) -> str:
    return WEATHER.get(city, f"没有找到 {city} 的天气数据")
```

写 `src/tools/registry.py`：

```python
import json

from src.tools.builtin import get_weather

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市今天的天气。用户问到天气、气温、下雨、带伞时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "城市名称，例如：北京"}
                },
                "required": ["city"],
            },
        },
    }
]

_HANDLERS = {"get_weather": get_weather}


def run_tool(name: str, arguments: str) -> str:
    handler = _HANDLERS.get(name)
    if handler is None:
        return f"未知工具：{name}"
    try:
        return str(handler(**json.loads(arguments)))
    except Exception as e:
        return f"工具执行失败：{e}"
```

新建 `src/notebooks/0w-20261217/tool_calls_raw.py`：

```python
import asyncio

from src.config import settings
from src.llm import client
from src.tools.registry import TOOLS


async def main():
    resp = await client.chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": "北京今天天气怎么样？"}],
        tools=TOOLS,
        temperature=0,
        extra_body={"thinking": {"type": "disabled"}},
    )
    msg = resp.choices[0].message
    print("content:", msg.content)
    print("tool_calls:", msg.tool_calls)
    for call in msg.tool_calls or []:
        print("id=", call.id, "name=", call.function.name, "args=", call.function.arguments)


asyncio.run(main())
```

```bash
PYTHONPATH=. uv run python src/notebooks/0w-20261217/tool_calls_raw.py
```

**预期**：

```
content: None
tool_calls: [ChatCompletionMessageToolCall(id='call_...', function=Function(arguments='{"city": "北京"}', name='get_weather'), type='function')]
id= call_... name= get_weather args= {"city": "北京"}
```

**S1 判据**：你亲眼看到——`msg.content` 是 `None`，模型没有回答天气，只是"申请"调用工具。

### S2（30 分钟）本地执行 + 回填 + 第二次调用

把脚本改成完整两步：

```python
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
    messages.append(msg)                       # 关键：原样放回 assistant 消息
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
        extra_body={"thinking": {"type": "disabled"}},
    )
    print("最终回答:", resp2.choices[0].message.content)


asyncio.run(main())
```

**预期**：

```
执行: get_weather {"city": "北京"} -> 晴，18°C
最终回答: 北京今天晴，气温 18°C。
```

**S2 判据**：能说清"如果第二次请求不带 tools 会怎样"（模型可能仍能回答，但再需要工具时就断了）。

### S3（25 分钟）封装成循环，接进接口

`main.py` 顶部加：

```python
from src.tools.registry import TOOLS, run_tool
```

加函数：

```python
async def chat_with_tools(message: str, max_steps: int = 4, verbose: bool = False) -> str:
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
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
    return "超过最大步数，仍未得到最终回答"


@app.post("/chat/tools", response_model=ChatResponse)
async def chat_tools(req: ChatRequest):
    return ChatResponse(reply=await chat_with_tools(req.message))
```

**预期**：

```bash
curl -s -X POST http://127.0.0.1:8000/chat/tools \
  -H 'Content-Type: application/json' -d '{"message":"北京今天天气怎么样？"}'
# {"reply":"北京今天晴，气温 18°C。"}
```

### S4（20 分钟）测三个场景

新建 `src/notebooks/0w-20261217/check_tools.py`：

```python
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
```

```bash
PYTHONPATH=. uv run python src/notebooks/0w-20261217/check_tools.py
```

**预期**：第一条走"step 1 call get_weather → step 2 最终回答"；第三条 step 1 就直接有 content；第二条可能一次返回两个 tool_calls（并行调用），也可能分两次——都对。

### S5（10 分钟）提交

```bash
git add -A
git commit -m "D6: hand-written tool calls"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.api.main; print('ok')"
curl -s -X POST http://127.0.0.1:8000/chat/tools \
  -H 'Content-Type: application/json' -d '{"message":"上海今天天气怎么样？"}'
PYTHONPATH=. uv run python src/notebooks/0w-20261217/check_tools.py
```

## Done

- [ ] 能看到原始 `tool_calls`（`content` 为 None）
- [ ] 手工回填 `tool` 消息后，第二次请求得到自然语言回答
- [ ] `/chat/tools` 能自动完成"要工具 → 执行 → 回答"
- [ ] 多工具/无工具场景都能正常结束
- [ ] 能讲清三件事：模型不执行代码；`tool_call_id` 必须匹配；assistant 消息必须原样带回
- [ ] 循环有 `max_steps` 上限
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `tool_call_id` 找不到 / 报错缺 tool message | assistant 消息必须 `messages.append(msg)` 原样放回；每个 `tool` 消息带 `tool_call_id=call.id` |
| `json.loads` 报错 | `call.function.arguments` 是字符串；打印原值看模型给了什么 |
| 模型不调工具，直接编 | 工具 description 写清"什么时候该用"；system prompt 里要求"工具能给的数据不许编" |
| 工具函数里抛异常 | `run_tool` 已捕获并返回错误字符串；让模型看到错误再决定重试或说明 |
| 循环停不下来 | 必须有 `max_steps`；并在超过时返回明确提示 |
| `/chat/tools` 返回空 | `msg.content` 可能为空且还有 tool_calls，继续循环；只有没有 tool_calls 才返回 |
| 思考模式下 tool_calls 消息不完整 | 本课统一 `extra_body={"thinking": {"type": "disabled"}}`，避免额外字段问题 |
