# D9 · ReAct 收口（W1 周日，4h）

- 日期：12/20 周日
- 用时：4h
- 改动：`data/activities.csv`、`src/tools/*`、`src/agents/react.py`、README
- 前置：D8 完成

## Why（只读）

D8 的 ReAct 只能算"能跑"。一个能拿去演示、能扛住模型抽风的版本，还需要：

- **第二个工具**（现在已经有 weather 和 calculator，今天按原计划再加一个本地数据工具，任务升级成两步）
- **兜底**：工具超时、返回空、模型重复调同一个工具、超过最大步数
- **可读的 trace**（面试演示的核心）
- **README 能让人一把跑起来**

今天做完，W1 的"最小可演示 Agent"就成立了。下周开始做 RAG，这个 ReAct 循环会直接变成 RAG 之上的一层。

## What（只读）

1. **多步任务**：先 `get_weather` 得到天气，再把结果交给 `lookup_activity` 选活动 → 模型串联两个工具。
2. **四个兜底**：
   - 未知工具 / 参数错误 → registry 返回错误字符串
   - 工具超时 → `asyncio.wait_for(..., timeout=10)` + `to_thread`
   - 空结果 → 替换成"工具返回空结果"
   - 重复调用同一工具同一参数 → 直接停
3. **最大步数**：超过就返回明确文案，而不是继续烧 token。
4. **trace**：step / tool / args / result。

## How

### S1（30 分钟）重跑 D8，确认基线

```bash
cd ~/ai/agent-lab
uv run pytest -q
PYTHONPATH=. uv run python src/notebooks/0w-20261219/run_react.py
```

**预期**：测试全绿；ReAct 输出 `[step 1] call calculator...` → `[step 2] 最终回答`。

### S2（45 分钟）加第三个工具：本地 CSV 活动推荐

新建 `data/activities.csv`：

```csv
weather,activity
晴,去公园散步或骑行
多云,城市漫步
阵雨,室内展览或看电影
雪,室内温泉
```

`src/tools/builtin.py` 追加：

```python
import csv
from pathlib import Path

_ACTIVITY_FILE = Path(__file__).resolve().parents[2] / "data" / "activities.csv"


def lookup_activity(weather: str) -> str:
    with _ACTIVITY_FILE.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["weather"] in weather:
                return row["activity"]
    return "没有对应的活动建议"
```

`src/tools/registry.py` 增加：

```python
from src.tools.builtin import calculator, get_weather, lookup_activity
```

`TOOLS` 追加：

```python
    {
        "type": "function",
        "function": {
            "name": "lookup_activity",
            "description": "根据天气状况推荐一个活动。拿到天气结果后调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "weather": {
                        "type": "string",
                        "description": "天气状况，例如：晴、多云、阵雨",
                    }
                },
                "required": ["weather"],
            },
        },
    },
```

`_HANDLERS` 加上 `"lookup_activity": lookup_activity`。

新建 `src/notebooks/0w-20261220/two_step.py`：

```python
import asyncio

from src.agents.react import run


async def main():
    print(await run("查一下北京今天的天气，并根据天气给我推荐一个活动", verbose=True))


asyncio.run(main())
```

**预期**（顺序可能略有不同，但工具链应为 weather → lookup_activity）：

```
[step 1] call get_weather({"city": "北京"}) -> 晴，18°C
[step 2] call lookup_activity({"weather": "晴"}) -> 去公园散步或骑行
[step 3] 最终回答
北京今天晴，气温 18°C，适合去公园散步或骑行。
```

**S2 判据**：trace 里至少出现**两次不同工具**的调用。

### S3（60 分钟）加四个兜底

把 `src/agents/react.py` 的 `run` 升级成下面这版（新增 `asyncio`、`TOOL_TIMEOUT`、重复调用检查、超时、空结果）：

```python
import asyncio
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
TOOL_TIMEOUT = 10


async def run(task: str, verbose: bool = True) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    trace = []
    last_signature = None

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
            signature = (call.function.name, call.function.arguments)
            if signature == last_signature:
                return "检测到重复调用（同样的工具和参数），已停止。"
            last_signature = signature

            try:
                result = await asyncio.wait_for(
                    asyncio.to_thread(run_tool, call.function.name, call.function.arguments),
                    timeout=TOOL_TIMEOUT,
                )
            except asyncio.TimeoutError:
                result = f"工具执行超时（{TOOL_TIMEOUT}s）"

            if not str(result).strip():
                result = "（工具返回空结果）"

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

**验证兜底**：

```bash
# 未知工具
uv run python -c "from src.tools.registry import run_tool; print(run_tool('no_such_tool','{}'))"
# 未知工具：no_such_tool

# 非法表达式
uv run python -c "from src.tools.registry import run_tool; print(run_tool('calculator','{\"expression\":\"abc\"}'))"
# 错误：表达式只允许数字和 + - * / ( )
```

测最大步数：临时把 `MAX_STEPS` 改成 1，跑两步任务：

```bash
PYTHONPATH=. uv run python src/notebooks/0w-20261220/two_step.py
# 达到最大步数 1 仍未完成，请缩小任务。
```

测完改回 6。

**S3 判据**：四个兜底在代码里各有一个分支，能一一指出来。重复调用和超时不一定能自然触发，能讲清触发条件即可。

### S4（30 分钟）录 1 分钟演示

录屏内容：输入任务 → 终端出现 step 1 / step 2 / step 3 的 trace → 最终回答。保存在 `demo/react-demo.mp4`（视频较大，可以不提交 git，或放 README 的外链）。

### S5（30 分钟）从零验证 README

先提交，否则 clone 出来的是旧代码：

```bash
cd ~/ai
cd agent-lab && git add -A && git commit -m "D9: ReAct hardening + README"
cd ~/ai
git clone ~/ai/agent-lab agent-lab-check
cd agent-lab-check
cp .env.example .env      # 填 Key
uv sync
uv run pytest -q
uv run uvicorn src.api.main:app --port 8010
```

另开终端验证 `/health`、`/docs`、`/static/chat.html`。

**README 至少要有**：项目一句话介绍、环境要求、安装步骤、`.env` 配置、启动命令、接口列表（`/chat`、`/chat/stream`、`/extract`、`/chat/tools`、`/batch`）、测试命令、ReAct 运行命令。

### S6（30 分钟）终验

```bash
cd ~/ai/agent-lab
git status          # 应该干净（或只剩未提交的临时文件）
git log --oneline -3
```

## Verify（W0–W1 总验收，打勾）

- [ ] 新机器照 README 30 分钟内能跑起来
- [ ] `/chat/stream` 浏览器能看流式打字
- [ ] `/extract` 5 段脏数据至少 4 个 200（失败率 < 20%）
- [ ] `/chat/tools` 能自动调工具查天气
- [ ] 手写 ReAct 能完成**需要两步工具调用**的任务
- [ ] trace 能打印成人类可读格式
- [ ] `uv run pytest` 全绿（≥ 9 个测试）
- [ ] `docs/日志.md` 有记录，`docs/周复盘.md` 有一份
- [ ] 能脱稿讲清：ReAct 循环 · Function Calling 原理 · 为什么必须有最大步数

**9 项里做到 7 项即可进入 W2（RAG）**，不用完美。

## Done

- [ ] 三步任务 trace 里有两次不同工具调用
- [ ] 四个兜底分支存在且能讲清
- [ ] `MAX_STEPS` 生效（用 1 验证过）
- [ ] 1 分钟演示视频录好
- [ ] README 从零验证通过
- [ ] 总验收至少 7 项
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `lookup_activity` 找不到文件 | 用 `Path(__file__).resolve().parents[2]` 定位仓库根；确认 `data/activities.csv` 位置 |
| 重复调用检测误杀 | 只在上一次（last_signature）相同时停止；不同工具交替不算 |
| 超时后线程还在跑 | `to_thread` 无法真正取消线程——这是 Python 的限制，记下来，面试可讲 |
| CSV 中文乱码 | `open(..., encoding="utf-8")` |
| clone 后跑不起来 | 确认 `.env` 是从 `.env.example` 复制并填了 Key；确认不在子目录跑 `uv` |
| 视频太大不想提交 | 放 `demo/` 并加进 `.gitignore`，README 里写存放位置 |
