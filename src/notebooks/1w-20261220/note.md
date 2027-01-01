# D9 笔记：ReAct 加固与两步任务验证

## 一句话

D8 的 ReAct 只是"能跑"；D9 给它加上**四个兜底**（错误字符串、超时、空结果、重复调用）、第三个工具 `lookup_activity` 和**两步任务**（查天气→推荐活动）做端到端验证，再从零验证 README——W1 的"最小可演示 Agent"就此成立。

## 加固后的 ReAct 循环（Mermaid）

```mermaid
flowchart TD
    A["user task<br/>messages = [system, user]"] --> B["call LLM(messages, tools=TOOLS)<br/>temperature=0, thinking=disabled"]
    B --> C{"msg.tool_calls?"}
    C -- 否 --> D["return content<br/>退出条件一"]
    C -- 是 --> E["signature = (name, args)<br/>== last_signature?"]
    E -- 是 --> F["return 检测到重复调用（同样的工具和参数），已停止"]
    E -- 否 --> G["asyncio.wait_for<br/>(to_thread(run_tool), timeout=10s)"]
    G -- TimeoutError --> H["result = 工具执行超时（10s）"]
    G -- 正常 --> I{"result 为空?"}
    I -- 是 --> J["result = （工具返回空结果）"]
    I -- 否 --> K["trace.append(step/tool/args/result)<br/>verbose 打印 [step n] call ..."]
    H --> K
    J --> K
    K --> L["append tool 消息回 messages"]
    L --> M{"step < MAX_STEPS=6?"}
    M -- 是 --> B
    M -- 否 --> N["return 达到最大步数 6 仍未完成，请缩小任务<br/>退出条件二"]
```

## 加固后的循环（纯文本）

```
【想】call LLM(messages, tools=TOOLS) → msg
        │
        ├─ 没有 tool_calls → return content（退出一）
        │
【防重】signature=(工具名, 参数) == 上一次 signature？
        → 是 → return "检测到重复调用…已停止"（不烧 token）
        │
【做】  wait_for(to_thread(run_tool, name, args), timeout=10s)
        ├─ 超时 → result = "工具执行超时（10s）"
        ├─ 空   → result = "（工具返回空结果）"
        ├─ 出错 → result = registry 的错误字符串（D8 就有）
        └─ 正常 → result
【记】  trace.append({step, tool, args, result})；verbose 打印
【回】  append {"role":"tool", "tool_call_id":..., "content": result}
        → step+1 回到【想】；超过 6 步 → return "达到最大步数…请缩小任务"（退出二）
```

## 关键代码：四个兜底（`src/agents/react.py`）

```python
MAX_STEPS = 6
TOOL_TIMEOUT = 10

# 兜底① 重复调用：只和【上一次】比，相同即停
signature = (call.function.name, call.function.arguments)
if signature == last_signature:
    return "检测到重复调用（同样的工具和参数），已停止。"
last_signature = signature

# 兜底② 超时：同步工具丢线程，10 秒封顶
try:
    result = await asyncio.wait_for(
        asyncio.to_thread(run_tool, call.function.name, call.function.arguments),
        timeout=TOOL_TIMEOUT,
    )
except asyncio.TimeoutError:
    result = f"工具执行超时（{TOOL_TIMEOUT}s）"

# 兜底③ 空结果：替换成人话，不让空字符串进 messages
if not str(result).strip():
    result = "（工具返回空结果）"

# 兜底④（D8 已有）registry 对未知工具/坏参数返回错误字符串，不抛异常
```

四个兜底的共同点：**全部把异常/坏情况降级成字符串**，`run()` 对调用方永远返回一个 `str`，循环不会被工具侧炸掉。

## 新工具与两步任务

`data/activities.csv`（本地数据工具的数据源）：

```csv
weather,activity
晴,去公园散步或骑行
多云,城市漫步
阵雨,室内展览或看电影
雪,室内温泉
```

```python
def lookup_activity(weather: str) -> str:
    with _ACTIVITY_FILE.open(encoding="utf-8") as f:   # Path(__file__).resolve().parents[2] 定位仓库根
        for row in csv.DictReader(f):
            if row["weather"] in weather:               # 子串匹配：入参含"晴"即可命中
                return row["activity"]
    return "没有对应的活动建议"
```

端到端验证 `src/notebooks/1w-20261220/two_step.py`（9 行）：

```python
print(await run("查一下北京今天的天气，并根据天气给我推荐一个活动", verbose=True))
```

预期 trace（顺序可能不同，但必须串起两个不同工具）：

```text
[step 1] call get_weather({"city": "北京"}) -> 晴，18°C
[step 2] call lookup_activity({"weather": "晴"}) -> 去公园散步或骑行
[step 3] 最终回答
北京今天晴，气温 18°C，适合去公园散步或骑行。
```

**判据：trace 里出现两次不同工具的调用**（weather → activity 的信息串联）——这正是 D8 单步任务验证不了的"模型会把上一步结果当下一步参数"。

## D8 → D9 对比

| | D8 手写第一版 | D9 加固收口 |
|---|---|---|
| 工具 | `get_weather`、`calculator` | + `lookup_activity`（读 `data/activities.csv`） |
| 任务 | 单步：算 `(37*89+12)/5` | 两步：查北京天气 → 推荐活动 |
| 工具出错 | registry 返回错误字符串 | 不变（仍是第一道兜底） |
| 超时 | 无 | `wait_for + to_thread`，10s 封顶 |
| 空结果 | 不处理 | 替换为"（工具返回空结果）" |
| 重复调用 | 无 | 与上次 signature 相同即停 |
| 超步数 | 返回文案 | 不变（`MAX_STEPS=6`，文案明确） |
| trace | `last_trace` 全局方案 | `run` 内局部 + verbose 打印（全局行被注释） |
| 交付 | 循环能跑 + commit | + 1 分钟演示视频 + README 从零验证 + W1 总验收 |

## 验证清单（D9 当天）

| 步骤 | 验证 | 通过标志 |
|---|---|---|
| 基线 | 重跑 D8 `run_react.py` + `pytest -q` | 测试全绿，`[step 1] call calculator` → `[step 2] 最终回答` |
| 两步任务 | `two_step.py` | trace 两次不同工具（weather → activity） |
| 兜底①④ | `run_tool('no_such_tool','{}')`、坏表达式 | 返回错误字符串，不抛异常 |
| 兜底② | 临时 `MAX_STEPS=1` 跑两步任务 | `达到最大步数 1 仍未完成，请缩小任务。`（测完改回 6） |
| README | clone 到新目录，`.env.example` → `.env`，`uv sync` → pytest → uvicorn | `/health`、`/docs`、`/static/chat.html` 全通 |
| W1 总验收 | 9 项清单 | 做到 7 项即可进 W2（RAG） |

## 局限/坑

1. **超时杀不死线程**：`asyncio.to_thread` 无法真正取消已在跑的线程，`wait_for` 只是不再等它——Python 的限制，面试可主动讲；
2. **重复检测只比上一次**：交替调 A、B、A 不算重复（不会误杀），但"同工具不同参数连续调"也拦不住；它只防最笨的原地打转；
3. **空结果判断是 `strip()` 后为空**：返回 `"0"` 或 `"无"` 这类有内容的字符串不会触发兜底，模型拿到 `"无"` 得自己理解；
4. **`last_trace` 现状**：当前 `react.py` 中全局 `last_trace` 三行被注释，trace 只能靠 `verbose=True` 打印——`run_react.py` 若读 `react.last_trace` 会拿不到；
5. **CSV 匹配是子串包含**：`row["weather"] in weather`，入参"晴转多云"会命中"晴"那行；演示够用，生产要精确匹配；
6. **`lookup_activity` 靠 `parents[2]` 定位仓库根**：目录挪一层就找不到文件，`encoding="utf-8"` 必须写，否则中文乱码。

一句话：**D9 把"能跑的循环"加固成"能演示的 Agent"——四个兜底把一切坏情况降级成字符串，两步任务证明模型会串联工具，README 从零验证证明别人也能跑起来。**
