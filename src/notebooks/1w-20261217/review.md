# D6 复习：手写 Tool Calls 全流程

## 一、今天解决什么问题

**模型不会执行任何代码。** 它只是输出一段 JSON："我想调用 get_weather，参数是 `{"city":"北京"}`"——真正去执行、把结果拿回来、再喂给模型的，是你写的代码。这就是 Tool Calls（Function Calling）。

D6 不用框架手写完整链路，因为**后面所有 Agent 框架都是这几十行代码的装修版**；明天手写 ReAct，就是把这个循环再包一层。

```text
① 发请求，带 tools schema
② 模型返回 message.tool_calls（数组，可能多个；content 常为 None）
③ 你本地执行函数，组装 {"role":"tool","tool_call_id":...,"content":...}
④ assistant 原始 message + 所有工具结果一起发回去 → 最终回答
```

## 二、必须记住的三条规则

| 规则 | 违反的后果 |
|---|---|
| `assistant` 消息**必须原样放回** messages（包含 `tool_calls`） | 第二次请求报 `tool_call_id` 找不到 |
| 工具消息的 `tool_call_id` 必须等于 `call.id` | API 无法把结果配对回那次调用 |
| `call.function.arguments` 是 **JSON 字符串** | 当 dict 用直接错；必须 `json.loads` |

messages 里四种角色各归其位：`system`（工具纪律）、`user`（问题）、`assistant`（**模型写的，原样 append**）、`tool`（**你写的，带 `tool_call_id`**）。

## 三、注册器：schema 与实现分离

```text
builtin.py   get_weather / calculator / lookup_activity   ← 真实函数（Python 实现）
registry.py  TOOLS = [schema...]                          ← 给模型看的 JSON 声明
             _HANDLERS = {name: fn}                       ← 名字 → 函数
             run_tool(name, arguments)                    ← json.loads → 查表 → 执行
```

`run_tool` 的三条设计：

1. **`json.loads(arguments)`**——参数是字符串不是 dict；
2. **未知工具返回 `"未知工具：name"`**，不抛异常；
3. **执行异常返回 `"工具执行失败：{e}"`**——**工具失败不是异常，是回填给模型的一条消息**，让模型看到错误再决定重试或解释；在这里抛出会把整个循环崩掉。

description 要写清"什么时候该用"（`get_weather` 写了"问到天气、气温、下雨、带伞时调用"）——**模型调不调工具，一半取决于这段话**。

注意：`TOOLS` 是活文件——D6 只有 `get_weather`，D8 加 `calculator`、D9 加 `lookup_activity`（天气 → 活动两步链）。加工具要三处同步：schema、`_HANDLERS`、builtin 函数。

## 四、循环：两个出口缺一不可

`chat_with_tools(message, max_steps=4, verbose=True)`：

```text
for step in 1..max_steps:
    create(messages, tools=TOOLS) → msg
    messages.append(msg)                    ← 原样放回
    if not msg.tool_calls:                  ← 出口 1：模型认为可以答了
        return msg.content or ""
    for call in msg.tool_calls:             ← 可能多个（并行调用）
        result = run_tool(name, arguments)
        messages.append({role: tool, tool_call_id: call.id, content: result})
return "超过最大步数，仍未得到最终回答"       ← 出口 2：兜底
```

- **退出判断看 `tool_calls` 不看 `content`**：`content` 可能为空但还有活没干完，继续循环；只有没有 `tool_calls` 才是"答完了"；
- **`max_steps=4` 是纪律**：模型可能反复调同一个工具、永远不给最终答案——没有上限 = 死循环 + 烧钱；
- **第二次请求也要带 `tools`**：否则模型再需要工具时就断了；
- 统一 `temperature=0` + `extra_body={"thinking": {"type": "disabled"}}`（D4 起的默认纪律）。

## 五、验证：原始两步 vs 三场景循环

| 脚本 | 层次 | 看什么 |
|---|---|---|
| `tool_calls_raw.py` | 单层、手工两步 | 第一次：`content is None` + `tool_calls` 结构（id/name/arguments）；回填后第二次：自然语言回答 |
| `check_tools.py` | 接口层、自动循环 | 三场景：单工具（step1 call → step2 答）；北京+上海（**可能一次两个 tool_calls**，分两次也对）；`1+1`（step1 直接有 content，不调工具） |

`/chat/tools` 的接口契约：`{message}` → `{reply}`，复用 `chat_with_tools`——和 D5 的 `/extract` 一样，Pydantic 封两端。

## 六、与 D5 的关系和边界

| | D5 结构化输出 | D6 Tool Calls |
|---|---|---|
| 模型输出 | content 里的一个 JSON | `tool_calls` 数组（content 常为 None） |
| 你做的事 | `json.loads` + Pydantic | `json.loads(arguments)` + 本地执行 |
| 失败回填 | user 消息附错误，重试 1 次 | `role="tool"` 消息附错误字符串，下一轮模型自己决定 |
| schema | prompt 里写死字段名 | `tools=TOOLS` 结构化声明 |

边界：`check_tools` 里"北京和上海"一次返回两个还是分两次都对——**并行调用是模型的自由**，代码按数组遍历即可，不要写死"一次一个"。

一句话：**Tool Calls 的本质是"模型出清单、你跑腿"——tools 声明、tool_calls 读取、本地执行、tool_call_id 回填四步闭环，assistant 原消息放回、arguments 必须 loads、max_steps 兜底三条纪律守住，Agent 框架不过是在这个循环上加 trace 和装修。**
