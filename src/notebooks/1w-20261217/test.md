# D6 检测题（Tool Calls 全流程）

建议先合上笔记作答，再对照答案。

## 1. Tool Calls 完整链路四步是什么？"模型不执行代码"体现在哪？

```text
① 发请求，带 tools schema（声明有哪些工具、参数结构）
② 模型返回 message.tool_calls（数组，可能多个；content 常为 None）
③ 你本地执行函数，组装 {"role":"tool","tool_call_id":...,"content":...}
④ assistant 原始 message + 所有工具结果一起发回 → 拿最终回答
```

"模型不执行代码"的直接证据：S1 里第一次响应的 **`msg.content` 是 `None`**——模型没有回答天气，只是"申请"调用 `get_weather`，参数是 JSON 字符串 `{"city": "北京"}`。真正去查字典的是你写的 `run_tool`。执行、回填、二轮请求，全是你的代码；框架只是把这个循环包起来卖。

一句话：**模型只出待办清单，跑腿、回填、再汇报都是你的事——`content=None` 就是它没动手的证据。**

## 2. 三条规则各防什么？违反第一条具体报什么错？

| 规则 | 防什么 |
|---|---|
| assistant 消息**原样放回** messages（含 `tool_calls`） | API 靠它知道"上次申请了哪次调用" |
| tool 消息 `tool_call_id` == `call.id` | 结果要配对回那次调用 |
| `call.function.arguments` 是 JSON **字符串** | 要 `json.loads` 才能 `**kwargs` |

违反第一条（没把 assistant 消息 append 回去）：第二次请求只带了 `role=tool` 消息，API 找不到对应的 `tool_call_id`，报 **`tool_call_id` 找不到 / 缺 tool message** 类错误。排查看 messages：四条消息 `user → assistant(含 tool_calls) → tool → ...` 顺序和字段是否齐全。

`tool_calls_raw.py` 里的回填就三行：`messages.append(msg)`（原样）、`run_tool(name, args)`、`messages.append({"role": "tool", "tool_call_id": call.id, "content": result})`。

一句话：**原消息是"申请单"、tool_call_id 是"取件码"、arguments 是"字符串化的参数"——三样对齐，API 才放行第二轮。**

## 3. 注册器三件套是什么？`run_tool` 为什么把异常变成字符串？

```text
builtin.py   真实函数            get_weather / calculator / lookup_activity
registry.py  TOOLS（给模型看的 schema） + _HANDLERS（名字→函数） + run_tool（执行器）
```

`run_tool` 的三段：`_HANDLERS.get(name)` 没有 → 返回 `"未知工具：name"`；有 → `json.loads(arguments)` → `handler(**args)`；任何异常 → 返回 `"工具执行失败：{e}"`。

**异常变字符串的理由**：错误也是回填给模型的一条消息——模型看到"表达式只允许数字和 + - * / ( )"这类原因，下一轮可以改参数重试或向用户解释。若在这里 `raise`，循环直接崩，模型连改口的机会都没有。同理 `calculator` 对非法字符也是返回错误字符串而不是抛异常。

加工具（D8/D9 就是这么加的）要**三处同步**：builtin 写函数、TOOLS 加 schema（description 写清何时调用）、`_HANDLERS` 加映射——少一处，模型看得见调不了，或调了查无此名。

一句话：**schema 给模型看、handler 给代码用、错误用字符串回填——注册器的三件套就是"声明与实现分离"。**

## 4. `chat_with_tools` 的两个出口是什么？为什么退出判断看 `tool_calls` 不看 `content`？

```text
出口 1（正常）：msg.tool_calls 为空 → return msg.content or ""
出口 2（兜底）：循环跑满 max_steps=4 → return "超过最大步数，仍未得到最终回答"
```

**看 `tool_calls` 不看 `content`**：模型可能 `content=None` 但带着 tool_calls——说明活还没干完，必须继续循环；反过来，`content` 有字且没有 `tool_calls` 才是"它认为可以答了"。只判 content 会在第一次调用时就提前返回空串。

`max_steps` 为什么必须有：模型可能反复调同一个工具、或永远不给最终答案——没有上限就是死循环 + 烧钱；超限要返回**明确提示**而不是静默截断。另外**每次请求都要带 `tools=TOOLS`**，否则模型再需要工具时就断了。

一句话：**没有 tool_calls 才是答完，跑满 4 步是兜底——两个出口，一个给模型，一个给你自己。**

## 5. `check_tools.py` 三个场景各验证什么？"北京和上海"为什么两种结果都对？

| 场景 | 验证 | 预期轨迹 |
|---|---|---|
| 北京今天天气怎么样 | 会调工具的主路径 | step 1 `call get_weather` → step 2 最终回答 |
| 北京和上海今天天气怎么样 | **多 tool_calls** | 一次返回两个调用（并行），或分两步各调一次——都对 |
| 1+1 等于几 | 不调工具直接答 | step 1 就有 content，循环立即退出 |

"两种结果都对"的原因：**一次返回几个 tool_calls 是模型的自由**（API 支持并行调用），代码按 `for call in msg.tool_calls` 遍历数组即可，不要写死"一次一个"。判据只看最终：两个城市天气都拿到、回答正确。

上一层的 `tool_calls_raw.py` 则验证更原始的东西：亲眼看到 `content=None` 和 `tool_calls` 结构（id / function.name / function.arguments），再手工回填跑通第二轮——**先看清单长什么样，再测循环怎么消化清单**。

一句话：**单工具测主链路、双城市测数组遍历、算术测提前退出——三个场景覆盖"调、多调、不调"全部分支，而并行几个是模型自由，代码只认数组。**
