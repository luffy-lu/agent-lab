# D8 检测题（手写 ReAct）

建议先合上笔记作答，再对照答案。

## 1. Agent loop 的 5 个要素是什么？把循环画出来。

5 个要素：**system prompt、messages 历史、tools、工具执行器、最大步数**。

```text
user task → messages = [system, user]
   │
   ▼
call LLM(messages, tools=TOOLS)
   │
tool_calls?
   ├─ 否 → 返回 content（退出条件一）
   └─ 是 → 逐个 run_tool → append tool 消息 + trace
              → 回到 call LLM（step+1，超过 MAX_STEPS 走退出条件二）
```

本仓库落点：`SYSTEM_PROMPT` / `messages` 列表 / `TOOLS`（registry）/ `run_tool` / `MAX_STEPS = 6`。

一句话：**5 个要素缺一不可——prompt 定行为、messages 记上下文、tools 给能力、执行器落地、max_steps 护盘。**

## 2. ReAct 循环的两个退出条件是什么？为什么 max_steps 必不可少？

1. **模型返回的 message 没有 `tool_calls`** → 它认为可以回答了，`return msg.content or ""`；
2. **步数超过 `MAX_STEPS`（6）** → 返回 `达到最大步数 6 仍未完成，请缩小任务。`，不抛异常。

`max_steps` 必须有：模型可能反复调同一个工具、或永远不给最终答案——没有上限就是**死循环 + 烧钱**。它是资源护栏，还把"任务太复杂"变成一句可读的失败提示，而不是无限转圈。

一句话：**没 tool_calls 是"想好了"，超步数是"不陪了"——两个出口一个靠模型自觉，一个靠代码兜底。**

## 3. trace 记什么？`last_trace` 方案有哪两个坑？

每执行一次工具记一条：`{"step": 第几步, "tool": 工具名, "args": 参数, "result": 结果}`。`verbose=True` 时同步打印 `[step 1] call calculator(...) -> 661.0`。它是调试 Agent 和面试演示的核心素材。

两个坑：

1. 必须写 `react.last_trace`，**不能** `from src.agents.react import last_trace`——`run` 内部把模块变量重新绑定到新列表，`from` 导入拿到的是旧列表（永远空）；
2. 全局变量只适合单人本地调试，同进程并发跑两个 `run()` 会互相覆盖；接接口时要改成传入 `trace_out` 或当返回值。

另注意：当前 `react.py` 中 `last_trace` 三行代码处于注释状态，本目录 `run_react.py` 直接读 `react.last_trace` 会拿不到，需先解开注释。

一句话：**trace 是 Agent 的黑匣子——按模块属性访问、警惕全局变量的并发覆盖。**

## 4. 工具执行失败时为什么不抛异常？错误怎么进到模型那里？

因为工具报错是**运行时正常分支**（名字叫错、参数写错天天发生），不是程序缺陷。抛异常会把整个循环炸掉，用户只看到 traceback；回填字符串则把"出错"变成模型可读的上下文，由它决定重试还是向用户解释——这正是 Agent 比普通脚本强的地方。

流程：`run_tool()` 对未知工具、缺参数、非法字符**都返回 str**（如 `未知工具：xxx`、`错误：表达式只允许数字和 + - * / ( )`）→ `messages.append({"role": "tool", "tool_call_id": ..., "content": result})` → 下一轮调模型时模型看到错误，自己修正。

一句话：**错误不是异常，是喂给模型的下一条消息——回填字符串，模型才会自救。**

## 5. `run_react.py` 跑"计算 (37*89+12)/5"的预期 trace 是什么？怎么判断成功？

预期（措辞每次可能不同，重点看 trace）：

```text
[step 1] call calculator({"expression": "(37*89+12)/5"}) -> 661.0
[step 2] 最终回答
661.0
```

对应记录：`{'step': 1, 'tool': 'calculator', 'args': '{"expression": "(37*89+12)/5"}', 'result': '661.0'}`。

成功判据：**step 1 调用了 `calculator` 并拿到 661.0，step 2 有最终回答且数值正确**。`content` 里附带的计算过程、Markdown、署名都是模型生成的，不算循环出错——想让它只给数字，就在 `SYSTEM_PROMPT` 里加"只输出最终答案"。

一句话：**判据看 trace 不看措辞——工具调对了、数值对了，就是跑通了。**
