# D9 复习：ReAct 加固与两步任务验证

## 一、今天解决什么问题

D8 的 ReAct 只能算"能跑"：单步计算、无兜底、没验证过别人能不能跑。一个能拿去演示、能扛住模型抽风的版本还缺四样——**第二个串联工具、四个兜底、可读 trace、README 一把跑起来**。D9 补齐后，W1 的"最小可演示 Agent"成立；下周开始做 RAG，这个循环会变成 RAG 之上的一层。

## 二、两步任务：模型要会"接龙"

新增第三个工具 `lookup_activity`（读 `data/activities.csv`：晴→去公园散步或骑行、多云→城市漫步、阵雨→室内展览或看电影、雪→室内温泉），任务升级成两步：

```text
two_step.py: run("查一下北京今天的天气，并根据天气给我推荐一个活动", verbose=True)

[step 1] call get_weather({"city": "北京"}) -> 晴，18°C
[step 2] call lookup_activity({"weather": "晴"}) -> 去公园散步或骑行
[step 3] 最终回答：北京今天晴，气温 18°C，适合去公园散步或骑行。
```

**判据：trace 里出现两次不同工具的调用**——第 2 步的参数 `晴` 来自第 1 步的结果，这就是"多步串联"，D8 的单步任务验证不了它。`lookup_activity` 内部用 `row["weather"] in weather` 子串匹配，找不到返回"没有对应的活动建议"（也是字符串，不抛异常）。

## 三、四个兜底（全部降级成字符串）

| # | 坏情况 | 拦在哪 | 结果字符串 |
|---|---|---|---|
| ① | 未知工具 / 参数缺字段 / 非法字符 | `run_tool`（registry，D8 就有） | `未知工具：xxx`、`错误：表达式只允许数字和 + - * / ( )` |
| ② | 工具超时 | `asyncio.wait_for(to_thread(run_tool), timeout=10)` | `工具执行超时（10s）` |
| ③ | 工具返回空 | `if not str(result).strip()` | `（工具返回空结果）` |
| ④ | 同一工具同一参数连续调 | `signature == last_signature`（只比上一次） | `检测到重复调用（同样的工具和参数），已停止。` |

外加**最大步数**：`MAX_STEPS = 6` 耗尽 → `达到最大步数 6 仍未完成，请缩小任务。`（不是抛异常）。

设计不变量：`run()` 对调用方**永远返回一个 `str`**——工具侧的任何幺蛾子都以字符串形式回到 messages 里，由模型消化。重复检测只防"原地打转"：交替调 A、B、A 不算重复，同工具不同参数连续调也拦不住；超时靠 `to_thread`，但 Python 无法真正取消已在跑的线程，`wait_for` 只是不再等它。

## 四、trace 与可读性

每步记 `{step, tool, args, result}`，`verbose=True` 打印 `[step n] call name(args) -> result`。D9 收口版把 trace 留在 `run` 内部（局部变量），全局 `last_trace` 方案的三行代码被注释——避开"同进程并发互相覆盖"的问题，代价是外部想拿 trace 只能靠打印（或以后改成返回值/传入 `trace_out`）。注意本目录 `run_react.py`（D8 S4 产物）读 `react.last_trace`，与当前代码状态不匹配，跑它前要解开注释。

trace 的两个用途不变：**调试**（超步数时先看 trace 是不是参数错导致工具反复回错误）和**演示**（1 分钟录屏：输入任务 → step 1/2/3 → 最终回答，存 `demo/react-demo.mp4`）。

## 五、交付与验证路径

```text
1. 基线：   重跑 D8 run_react.py + uv run pytest -q → 全绿
2. 两步：   two_step.py → trace 两次不同工具
3. 兜底①④：run_tool 未知工具 / 坏表达式 → 错误字符串
4. 步数：   临时 MAX_STEPS=1 跑两步任务 → "达到最大步数 1…"（测完改回 6）
5. README： git commit 后 clone 到新目录，.env.example→.env、uv sync、pytest、uvicorn
           → /health、/docs、/static/chat.html 全通
6. 总验收： W1 九项清单做到 7 项即进 W2（RAG）
```

README 至少要有：项目一句话、环境要求、安装步骤、`.env` 配置、启动命令、接口列表（`/chat`、`/chat/stream`、`/extract`、`/chat/tools`、`/batch`）、测试命令、ReAct 运行命令。**"从零验证"要先 commit 再 clone**，否则 clone 出来的是旧代码。

## 六、边界与纪律

- 兜底②③④不一定能自然触发——能对着代码**指出分支、讲清触发条件**即可，不必强行造故障；
- 工具错误、超时、空结果、重复、超步数，五种失败**全部以字符串收场**，没有一条会抛出 `run()`；
- 全局 `last_trace` 只适合单人本地调试；接接口时改返回值或 `trace_out`；
- `lookup_activity` 的 `parents[2]` 定位仓库根 + `encoding="utf-8"`，挪目录/漏编码都会炸；
- 演示视频可不进 git（放 `demo/` 并 gitignore），README 写清存放位置。

一句话：**D9 的加固哲学是"一切坏情况降级为字符串"——四个兜底加 max_steps 让循环只可能以三种方式体面结束（回答、重复停、超步停），两步任务则证明模型真的会把工具结果接龙下去。**
