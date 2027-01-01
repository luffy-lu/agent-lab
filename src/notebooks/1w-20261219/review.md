# D8 复习：手写 ReAct 第一版

## 一、今天解决什么问题

D6 手写了 Tool Calls、D7 让 pytest 能跑，但循环还散在脚本里。D8 把它抽成独立的 `src/agents/react.py`，补上三样东西：**步骤上限、trace 记录、system prompt**，再拿真实任务跑一遍。

ReAct = Reason + Act，核心就一个循环：

```text
想（调模型）→ 做（执行工具）→ 看结果 → 再想 → … → 够了就回答
```

为什么手写：面试问"ReAct 原理"，能写出循环的人比说"用过 LangGraph"的人高一个层次；D9 起用框架时，你能一眼看出框架替你做了什么。

## 二、Agent loop 的 5 个要素

| # | 要素 | 本仓库落点 |
|---|---|---|
| 1 | system prompt | `SYSTEM_PROMPT`：需要工具先调工具，不许凭空猜只有工具能给的数据 |
| 2 | messages 历史 | `[{system}, {user}]` 起步，assistant / tool 消息逐步 append，**原样**回传给模型 |
| 3 | tools | `TOOLS` JSON Schema 列表（`src/tools/registry.py`） |
| 4 | 工具执行器 | `run_tool(name, args)`：未知工具、缺参数、非法字符都返回字符串 |
| 5 | 最大步数 | `MAX_STEPS = 6`，`for step in range(1, MAX_STEPS + 1)` |

循环体每步四件事：调模型带 `tools=TOOLS`（`temperature=0`、关闭 thinking）→ 取 `resp.choices[0].message` 原样 append → 判断 `msg.tool_calls` → 有则逐个执行、回填 tool 消息、记 trace。

## 三、两个退出条件（S1 判据）

```text
                 tool_calls?
                ╱          ╲
              否            是
              │              │
        返回 content    逐个 run_tool → append tool 消息 → 回到调模型
       （退出条件一）          │ step+1，直到超过 MAX_STEPS
                             │
                  返回"达到最大步数 6 仍未完成…"（退出条件二）
```

1. **没有 `tool_calls`**：模型认为可以回答了 → `return msg.content or ""`；
2. **超过 `MAX_STEPS`**：循环耗尽 → 返回明确文案 `达到最大步数 {MAX_STEPS} 仍未完成，请缩小任务。`，**不是抛异常**。

`max_steps` 为什么必须有：模型可能反复调同一个工具、或永远不给最终答案——没有上限就是死循环 + 烧钱。步数是**资源护栏**，也把"任务太复杂"变成一句可读提示。

## 四、trace：调试与面试演示的核心素材

每执行一次工具记一条：

```python
trace.append({"step": step, "tool": call.function.name,
              "args": call.function.arguments, "result": result})
```

- `verbose=True` 时同步打印 `[step 1] call calculator({"expression": "(37*89+12)/5"}) -> 661.0`；
- 判据看 trace 而非措辞：step 1 调了 `calculator` 拿到 `661.0`、step 2 有最终回答且数值对——`content` 里多出的计算过程、Markdown、署名都是模型生成的，不是循环出错。

**`last_trace` 的两个坑**（D8 S4 方案）：

1. 要写 `react.last_trace`，不能 `from src.agents.react import last_trace`——`run` 会把模块里的变量**重新绑定**到新列表，`from` 拿到的是旧列表；
2. 全局变量只适合单人本地调试，同进程并发跑两个 `run()` 会互相覆盖（接接口时改成传入 `trace_out` 或当返回值）。

现状：当前 `react.py` 里 `last_trace` 相关三行处于**注释状态**（D9 收口版把 trace 变成 `run` 内局部变量、只靠 verbose 打印），本目录的 `run_react.py` 若还读 `react.last_trace`，需先把注释解开才能跑通。

## 五、工具失败回填字符串，不抛异常

```python
result = run_tool(call.function.name, call.function.arguments)   # 永远返回 str
messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
```

| 情况 | `run_tool` 返回 | 模型看到后可以 |
|---|---|---|
| 未知工具 | `未知工具：xxx` | 换个正确的名字重调 |
| 参数缺字段 / 非法字符 | `错误：表达式只允许数字和 + - * / ( )` | 改参数重试 |
| 正常 | 计算结果 `661.0` | 继续推理作答 |

设计原因：工具报错是**运行时正常分支**，不是程序缺陷。抛异常会把整个循环炸掉；回填字符串后由模型决定"重试还是向用户解释"——这正是 Agent 的价值。`calculator` 用 `set(expression) <= allowed` 挡非法字符，`eval` 只给 `{"__builtins__": {}}` 空命名空间（演示够用，生产要换 AST 解析）。

## 六、边界与纪律

- D8 只验证**单步任务**：`计算 (37*89+12)/5`，预期两步收工；多步工具串联是 D9 的事；
- `MAX_STEPS = 6` 硬编码在模块顶部，超限返回文案而非异常——`run()` 对调用方永远返回 `str`；
- 模型不调工具时"回答不对"是正常分支（`tool_calls` 为 None），修法是改工具 description / system prompt / 加"请用工具计算"，不是改循环；
- `ModuleNotFoundError: src` 用 `PYTHONPATH=.` 跑脚本，或在仓库根用 `uv run`。

一句话：**ReAct 就是一个带护栏的 while——5 个要素起步，"没有 tool_calls"和"超过 max_steps"两个出口，trace 记录每步，工具出错回填字符串让模型自己圆场。**
