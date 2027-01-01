# 手写 Tool Calls：tools 字段 → tool_calls → 回填 role="tool"

## 一句话

模型不会执行任何代码，它只是输出一段 JSON"申请"调用工具——D6 不用框架手写全流程四步：请求带 `tools` schema、响应拿 `message.tool_calls`、本地执行后回填 `role="tool"` 消息、连同 assistant 原消息再发一次拿最终回答。

## 完整链路四步（必须记住的三条规则）

```text
① 发请求，带 tools schema（告诉模型有哪些工具、参数长什么样）
② 模型返回 message.tool_calls（数组，可能多个；content 常为 None）
③ 你本地执行函数，组装 {"role":"tool","tool_call_id":...,"content":...}
④ 把 assistant 的原始 message + 所有工具结果一起发回去，拿最终回答
```

三条规则（每条对应一个报错）：

| 规则 | 违反时的后果 |
|---|---|
| `assistant` 消息**必须原样放回** messages（含 `tool_calls`） | 第二次请求报 `tool_call_id` 找不到 |
| 工具消息的 `tool_call_id` 必须等于 `call.id` | 同上——API 靠它配对请求与结果 |
| `call.function.arguments` 是 **JSON 字符串** | 直接当 dict 用会 `TypeError`；要 `json.loads` |

## 流程图（Mermaid）

```mermaid
flowchart TD
    subgraph s1[第一次请求 S1]
        A["POST /chat/tools {message}<br/>chat_with_tools(max_steps=4)"]
        B["create(messages, tools=TOOLS,<br/>temperature=0, thinking=disabled)"]
        C["msg = resp.choices[0].message"]
        D["messages.append(msg) ← 原样放回"]
    end

    E{"msg.tool_calls 为空?"}
    F["返回 msg.content ← 最终回答<br/>（content 为空也返回）"]
    G["for call in msg.tool_calls:<br/>args = call.function.arguments（JSON 字符串）<br/>result = run_tool(name, args)<br/>  └ _HANDLERS 查函数 → json.loads(args) → **kwargs 执行<br/>  └ 未知工具/异常 → 返回错误字符串，不抛出"]
    H["messages.append({role: tool,<br/>tool_call_id: call.id, content: result})"]

    A --> B --> C --> D --> E
    E -- 是（模型认为可以答了）--> F
    E -- 否 --> G --> H
    H --> B
    B -. 循环中 .-> E

    I["超过 max_steps=4<br/>返回「超过最大步数，仍未得到最终回答」"]
    E -. 4 轮都没结束 .-> I
```

## 流程图（纯文本）

```
POST /chat/tools {message}
    → chat_with_tools(message, max_steps=4):
         messages = [user]
         for step in 1..4:
             create(messages, tools=TOOLS, temperature=0)
             msg = choices[0].message
             messages.append(msg)                    ← ④ 的前半：原样放回
             if not msg.tool_calls:                  ← 模型认为可以答了
                 return msg.content or ""
             for call in msg.tool_calls:             ← 可能多个（并行调用）
                 result = run_tool(call.function.name, call.function.arguments)
                 messages.append({role: tool, tool_call_id: call.id, content: result})
         return "超过最大步数，仍未得到最终回答"
```

## 节点功能表

| 文件 / 节点 | 作用 | 输入 → 输出 |
|---|---|---|
| `src/tools/builtin.py` | 工具的**真实实现**：`get_weather` 查字典；`calculator` 白名单字符后 `eval`；`lookup_activity` 读 `data/activities.csv` | 参数 → 字符串结果 |
| `TOOLS`（`registry.py`） | **给模型看的 JSON schema**：name/description/parameters，description 写"什么时候该用" | 声明 → 请求里的 `tools` 字段 |
| `_HANDLERS` | 工具名 → 函数的映射表 | name → callable |
| `run_tool(name, arguments)` | 本地执行器：查表 → `json.loads` → `**kwargs`；未知/异常都返回**错误字符串** | (name, JSON 字符串) → 结果字符串 |
| `tool_calls_raw.py` | S1/S2 对照脚本：先看原始 `tool_calls`，再手工跑完两步回填 | 问题 → 打印 call/id/args + 最终回答 |
| `chat_with_tools()` | S3 封装：步数上限 + 退出判断的循环 | message → 最终回答字符串 |
| `/chat/tools` 路由 | `ChatResponse{reply}`，复用 `chat_with_tools` | `{message}` → `{reply}` |
| `check_tools.py` | S4 三场景：单工具 / 可能双 tool_calls / 不调工具 | 3 个问题 → 逐条打印 trace |

## 关键代码：本地执行 + 回填（`tool_calls_raw.py`）

```python
msg = resp.choices[0].message
messages.append(msg)                       # 关键：原样放回 assistant 消息（含 tool_calls）
for call in msg.tool_calls or []:
    args = call.function.arguments
    result = run_tool(call.function.name, args)
    print("执行:", call.function.name, args, "->", result)
    messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

resp2 = await client.chat.completions.create(
    model=settings.model, messages=messages, tools=TOOLS, temperature=0,
    extra_body={"thinking": {"type": "disabled"}},
)
print("最终回答:", resp2.choices[0].message.content)
```

预期轨迹：`content: None` → `执行: get_weather {"city": "北京"} -> 晴，18°C` → `最终回答: 北京今天晴，气温 18°C。`——**`content` 为 `None` 是亲眼所见的证据：模型没回答，只是申请调工具。**

## 关键代码：执行器不抛异常（`run_tool`）

```python
def run_tool(name: str, arguments: str) -> str:
    handler = _HANDLERS.get(name)
    if handler is None:
        return f"未知工具：{name}"
    try:
        return str(handler(**json.loads(arguments)))
    except Exception as e:
        return f"工具执行失败：{e}"
```

设计要点：**工具失败不是异常，是回填给模型的一条消息**——错误字符串让模型看到失败原因，自己决定重试或向用户解释；若在这里抛出，整个循环直接崩掉，模型连"改口"的机会都没有。

## 关键代码：带步数上限的循环（`chat_with_tools`）

```python
async def chat_with_tools(message: str, max_steps: int = 4, verbose: bool = True) -> str:
    messages = [{"role": "user", "content": message}]
    for step in range(1, max_steps + 1):
        resp = await client.chat.completions.create(
            model=settings.model, messages=messages, tools=TOOLS,
            temperature=0, extra_body={"thinking": {"type": "disabled"}})
        msg = resp.choices[0].message
        messages.append(msg)
        if not msg.tool_calls:
            return msg.content or ""        # 唯一正常出口
        for call in msg.tool_calls:
            result = run_tool(call.function.name, call.function.arguments)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
    return "超过最大步数，仍未得到最终回答"   # 兜底出口
```

两个出口缺一不可：**没有 `tool_calls` 才返回**（`content` 可能为空但仍要继续循环）；**`max_steps` 兜底**（模型可能反复调同一工具永远不给答案，没有上限 = 死循环 + 烧钱）。

## messages 里的四种角色

| role | 谁写入 | 关键字段 |
|---|---|---|
| `system` | 你 | 工具使用纪律（"工具能给的数据不许编"） |
| `user` | 你 | 初始问题 |
| `assistant` | **模型** | 可能同时有 `content` 和 `tool_calls`——必须原样 `append` |
| `tool` | **你** | `tool_call_id` 必须等于对应 `call.id`，`content` 是执行结果字符串 |

## 与 D5 的关系（机制同构）

| | D5 结构化输出 | D6 Tool Calls |
|---|---|---|
| 模型输出 | 一个 JSON 对象（content） | `message.tool_calls` 数组（content 常为 None） |
| 你做的事 | `json.loads` + Pydantic 校验 | `json.loads(arguments)` + 本地执行 |
| 失败处理 | 把错误回填给模型重试一次 | 把错误字符串作为 tool 消息回填 |
| schema 位置 | prompt 里写死字段名 | `tools=TOOLS` 结构化声明 |

**D5 的"解析 JSON + 错误回填"就是 D6 的彩排**——D6 只是把 schema 挪进 `tools` 字段、把回填角色固定成 `role="tool"` 并用 `tool_call_id` 配对。理解它的方式就是不用框架手写一遍：明天手写 ReAct，就是把这个循环再包一层，后面所有 Agent 框架都是这几十行代码的装修版。

## 局限 / 坑

1. **模型不执行代码**：它只说"我想调 get_weather"，执行是 `run_tool` 的事——把它想成"模型在写一张待办清单"；
2. **第二次请求也要带 `tools`**：不带的话模型可能仍能回答已有的天气，但再需要工具时就断了；
3. **`tool_call_id` 找不到** = assistant 消息没原样放回，或 tool 消息 id 抄错——排查看 messages 四条规则；
4. **工具描述决定调不调**：description 要写清"什么时候该用"；模型不调工具直接编，先查 description 和 system prompt；
5. **`max_steps=4` 是纪律不是性能**：超限返回明确提示，不静默截断；`temperature=0` + `thinking=disabled` 是 D4 起的默认纪律；
6. **注册器是活文件**：D6 时 `TOOLS` 只有 `get_weather`，D8 加 `calculator`、D9 加 `lookup_activity`（天气 → 活动两步链）——加工具 = schema + `_HANDLERS` + builtin 函数三处同步。

## 位置与接口

```text
D5 结构化输出（解析 JSON + 错误回填）
        ↓ 同一套机制，换 schema
D6 Tool Calls（今天）：
    tools=TOOLS → tool_calls → run_tool → role=tool 回填 → 二轮请求
    · 原始两步   tool_calls_raw.py
    · 三场景     check_tools.py
    · 接口       POST /chat/tools {message} → {reply}
        ↓ 循环加 trace / system prompt
D7 pytest 复习 → D8 ReAct v1（chat_with_tools 再包一层）
```

一句话：**Tool Calls 全流程就是"声明 tools → 读 tool_calls → 本地执行 → 用 tool_call_id 回填"四步，assistant 原消息必须原样放回、arguments 必须 loads、循环必须有 max_steps——模型只出清单，跑腿的永远是你。**
